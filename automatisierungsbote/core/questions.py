"""The bounded question of a model step and the strict reading of its answer.

A prompt template declares which of four kinds of question it asks, and with it the only answers it accepts:

- `Choice`: one value out of the allowed values, which come from a parameter of the rule or from a fact of the case,
  such as the account roles a rule allows or the numbers of the open invoices;
- `Classification`: one label out of a fixed set the template declares;
- `Extraction`: a fixed structure of typed fields, each with its bounds;
- `Record`: a tree of typed fields, nested objects and lists of objects, for an answer too large for a schema the
  provider takes as a grammar.

The model is asked to answer with one JSON object and nothing else. `read_answer` reads it strictly: the whole text is
the object (a single fenced code block around it is taken off), no key is missing or added, a choice or a label is
exactly one of the allowed values, and an extracted field has its type and lies within its bounds. A record is
described by an example of its shape in the instructions, not by a schema; its keys may be absent or null, which
reads as empty (a scalar adds no fact, a list is empty, an object has only empty values), and what is given is
checked as strictly as an extraction: no key it does not declare, every type and bound, every required value given.
Numbers are read as exact decimals. Anything else is no valid answer, with the problem as a code. A valid answer becomes facts of the
case under the name the rule gives it (`answer_as`): the value of a choice or a label as the fact `answer_as` of
the type code, each extracted field as the fact `<answer_as>.<field>` of its type; a record adds the scalar values
outside its lists as the facts `<answer_as>.<path>` of their types and each list, as read, as one fact
`<answer_as>.<path>` without a type, which conditions cannot test. An answer never widens what the
rule may do: it only selects within what the rule, its conditions and its checks allow.

A choice may declare `Evidence`: the answer then also names, as `evidence`, one of the facts the template sends as its
`source` and a `quote` of at most 200 characters, which the core finds literally in that fact as it was sent, or the
answer is no valid answer (`evidence_not_found`). A question may also send images, the pages of a document, along with
its text; it records of each its page, type and SHA-256, never the bytes.

A `Question` is what is asked: the template and its version, the facts sent, the rendered prompt, the allowed
answers, and the limits of the call the template declares: the output tokens the model may answer with and the
seconds it may take. Its canonical form (`Question.form`) holds the kind, the allowed answers and the limits; with the
template, its version and the facts sent it is part of the decision's canonical form, so that the record shows
exactly what was asked and within which limits."""

import base64
import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from automatisierungsbote.core.canonical import CanonicalError, decimal_text, freeze, plain
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.names import is_name

VALUE_LIMIT = 200
"""The longest allowed value, label or extracted text, in characters."""
VALUES_LIMIT = 200
"""The most allowed values or labels one question offers."""
ANSWER_LIMIT = 20000
"""The longest raw answer that is read at all, in characters."""
ANSWER_KEY = "answer"
"""The one key of the answer to a choice or a classification."""
FIELD_NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
"""The name of an extracted field: one plain word, without dots, so that `<answer_as>.<field>` is a plain name."""
MAX_TOKENS = 512
"""The output tokens a model may answer with, unless its template declares another limit."""
TIMEOUT_SECONDS = 30
"""The seconds a model may take to answer, unless its template declares another limit."""
MAX_TOKENS_LIMIT = 64000
"""The highest output limit a template may declare: room for a model that reasons before it answers and then writes
a large record, and still a bound on what one call may cost."""
TIMEOUT_LIMIT = 900
"""The highest time limit a template may declare, in seconds. The call runs inside the evaluation job, so the
timeout of the queue the job runs in must be at least as long."""
RECORD_ANSWER_LIMIT = 400000
"""The longest raw answer to a record that is read at all, in characters."""
ITEMS_LIMIT = 500
"""The most entries a list of a record may have, unless it declares fewer."""
DEPTH_LIMIT = 4
"""The deepest nesting of objects and lists in a record."""
MEMBERS_LIMIT = 400
"""The most fields, objects and lists a record declares in all."""
PLACEHOLDERS = frozenset({"null", "n/a", "-", "--", "not given", "not printed", "nicht angegeben"})
"""What a tolerant reading takes for "not stated" when a model writes it as a value, compared without regard to
case. Words that can be a real value, such as "none", "unknown" or "na", are not among them."""
REPAIRS_KEY = "repairs"
REPAIRED_KEY = "repaired"
EVIDENCE_KEY = "evidence"
SOURCE_KEY = "source"
QUOTE_KEY = "quote"
EVIDENCE_SOURCE = "evidence_source"
EVIDENCE_QUOTE = "evidence_quote"
EVIDENCE_QUOTE_LIMIT = 200
"""The most characters a quote of evidence has, counted after the whitespace of the quote is collapsed. Real quotes
of a model run to about this length when they are literal."""
EVIDENCE_QUOTE_MINIMUM = 3
"""The fewest characters a quote has, counted the same way: a shorter one proves nothing."""
EVIDENCE_SOURCES_LIMIT = 20
"""The most facts a choice may name as sources of evidence."""
IMAGES_LIMIT = 40
"""The most images one question sends."""
IMAGE_BYTES_LIMIT = 10 * 1024 * 1024
"""The most bytes one image has."""
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")
"""The media types of the images a question may send."""
WHITESPACE = re.compile(r"\s+")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FENCED = re.compile(r"```(?:json)?[ \t]*\n(?P<body>.*)\n[ \t]*```", re.DOTALL)
SURPLUS_CLOSING = re.compile(r"[\s}\]]*[}\]][\s}\]]*")
"""What a tolerant reading drops after a complete JSON value: closing braces and brackets, and blanks."""
SURPLUS_REPAIR = "surplus_closing"


class InvalidQuestion(ValueError):
	"""A declaration of a question or an answer that is not well formed."""


class QuestionKind(StrEnum):
	CHOICE = "choice"
	CLASSIFICATION = "classification"
	EXTRACTION = "extraction"
	RECORD = "record"


def _is_count(value: object, minimum: int) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def within_limits(max_tokens: object, timeout_seconds: object) -> bool:
	"""Whether the limits of a call are whole numbers from 1 up to `MAX_TOKENS_LIMIT` tokens and `TIMEOUT_LIMIT`
	seconds."""
	return (
		_is_count(max_tokens, 1)
		and _is_count(timeout_seconds, 1)
		and max_tokens <= MAX_TOKENS_LIMIT  # type: ignore[operator]
		and timeout_seconds <= TIMEOUT_LIMIT  # type: ignore[operator]
	)


def allowed_values(value: object) -> tuple[str, ...] | None:
	"""The allowed values of a choice as given by a parameter or a fact: a list of distinct texts, each without
	surrounding whitespace and at most `VALUE_LIMIT` characters, at most `VALUES_LIMIT` of them; None otherwise."""
	if isinstance(value, str) or not isinstance(value, list | tuple):
		return None
	values = tuple(value)
	if not 0 < len(values) <= VALUES_LIMIT or len(set(values)) != len(values):
		return None
	for item in values:
		if not isinstance(item, str) or not item or item != item.strip() or len(item) > VALUE_LIMIT:
			return None
	return values


@dataclass(frozen=True)
class Evidence:
	"""What a choice declares to have its answer proved from the text that was sent: `sources`, the names of the facts
	the template sends whose text the answer may quote, and `none`, the values of the choice that mean "none of them"
	and need no evidence. The answer then carries, besides the chosen value, the name of one of the sources and a quote
	of at most `EVIDENCE_QUOTE_LIMIT` characters, which the core finds literally in that fact as it was sent (see
	`read_answer`)."""

	sources: tuple[str, ...]
	none: tuple[str, ...] = ()

	def __post_init__(self) -> None:
		sources, none = self.sources, self.none
		if (
			isinstance(sources, str)
			or not isinstance(sources, list | tuple)
			or not 0 < len(sources) <= EVIDENCE_SOURCES_LIMIT
			or not all(is_name(item) for item in sources)
			or len(set(sources)) != len(sources)
		):
			raise InvalidQuestion(
				f"evidence names from 1 to {EVIDENCE_SOURCES_LIMIT} distinct facts as its sources"
			)
		if isinstance(none, str) or not isinstance(none, list | tuple):
			raise InvalidQuestion("the values of a choice that need no evidence are a list")
		if none and allowed_values(none) is None:
			raise InvalidQuestion(
				"the values that need no evidence are distinct texts without surrounding spaces"
			)
		object.__setattr__(self, "sources", tuple(sources))
		object.__setattr__(self, "none", tuple(none))

	def form(self) -> dict[str, object]:
		return {"sources": list(self.sources), "none": list(self.none), "quote_limit": EVIDENCE_QUOTE_LIMIT}


@dataclass(frozen=True)
class Choice:
	"""One value out of the allowed values, which a parameter of the rule or a fact of the case gives; exactly one
	of the two is named. A fact named here is one the template sends. `evidence`, when given, makes the answer carry
	the source and the quote that prove it, see `Evidence`."""

	parameter: str | None = None
	fact: str | None = None
	evidence: Evidence | None = None
	kind: ClassVar[QuestionKind] = QuestionKind.CHOICE

	def __post_init__(self) -> None:
		named = [name for name in (self.parameter, self.fact) if name is not None]
		if len(named) != 1 or not is_name(named[0]):
			raise InvalidQuestion("a choice takes its allowed values from one parameter or one fact, by name")
		if self.evidence is not None and not isinstance(self.evidence, Evidence):
			raise InvalidQuestion("the evidence of a choice is declared as Evidence")


@dataclass(frozen=True)
class Classification:
	"""One label out of a fixed set of at least two plain names."""

	labels: tuple[str, ...]
	kind: ClassVar[QuestionKind] = QuestionKind.CLASSIFICATION

	def __post_init__(self) -> None:
		if isinstance(self.labels, str) or not isinstance(self.labels, list | tuple):
			raise InvalidQuestion("the labels of a classification are a list of plain names")
		labels = tuple(self.labels)
		if (
			not 2 <= len(labels) <= VALUES_LIMIT
			or not all(is_name(label) for label in labels)
			or len(set(labels)) != len(labels)
		):
			raise InvalidQuestion("a classification has at least two distinct labels, each a plain name")
		object.__setattr__(self, "labels", labels)


@dataclass(frozen=True)
class Field:
	"""One field of an extraction: its name, its type, whether the answer must give it, and its bounds. A text or
	code is at most `max_length` characters; a number lies between `minimum` and `maximum` and has at most `places`
	decimal places; a date lies between `earliest` and `latest`. A bound that is None does not bound. A `lenient` text,
	in a tolerant record, takes a list of texts or numbers joined with commas and is cut to `max_length`, each recorded
	as a repair (`list_as_text`, `cut`), for a field whose content is a hint and whose loss of a tail harms nothing."""

	name: str
	type: FactType
	required: bool = True
	max_length: int = VALUE_LIMIT
	minimum: Decimal | None = None
	maximum: Decimal | None = None
	places: int | None = None
	earliest: date | None = None
	latest: date | None = None
	description: str = ""
	values: tuple[str, ...] | None = None
	lenient: bool = False

	def __post_init__(self) -> None:
		if not isinstance(self.name, str) or FIELD_NAME.fullmatch(self.name) is None:
			raise InvalidQuestion(f"the field {self.name!r} is not a plain word")
		if not isinstance(self.description, str):
			raise InvalidQuestion(f"the description of the field {self.name!r} is a text")
		try:
			object.__setattr__(self, "type", FactType(self.type))
		except ValueError:
			raise InvalidQuestion(f"the field {self.name!r} has the unknown type {self.type!r}") from None
		if not isinstance(self.required, bool) or not _is_count(self.max_length, 1):
			raise InvalidQuestion(
				f"the field {self.name!r} says whether it is required and how long it may be"
			)
		self._check_bounds()
		if not isinstance(self.lenient, bool) or (self.lenient and self.type != FactType.TEXT):
			raise InvalidQuestion(f"only a text field can be read leniently: {self.name!r}")
		if self.values is not None:
			if self.type not in (FactType.TEXT, FactType.CODE) or allowed_values(self.values) is None:
				raise InvalidQuestion(
					f"only a text or code field has values, a list of distinct texts: {self.name!r}"
				)
			object.__setattr__(self, "values", tuple(self.values))

	def _check_bounds(self) -> None:
		numbers = (self.minimum, self.maximum)
		dates = (self.earliest, self.latest)
		if self.type != FactType.NUMBER and (
			any(item is not None for item in numbers) or self.places is not None
		):
			raise InvalidQuestion(f"only a number field has a minimum, a maximum or places: {self.name!r}")
		if self.type != FactType.DATE and any(item is not None for item in dates):
			raise InvalidQuestion(f"only a date field has an earliest or a latest day: {self.name!r}")
		for bound in numbers:
			if bound is not None and not (isinstance(bound, Decimal) and bound.is_finite()):
				raise InvalidQuestion(f"the bounds of the field {self.name!r} are finite decimals")
		if self.places is not None and not _is_count(self.places, 0):
			raise InvalidQuestion(f"the places of the field {self.name!r} are a whole number from 0 up")
		for bound in dates:
			if bound is not None and (not isinstance(bound, date) or isinstance(bound, datetime)):
				raise InvalidQuestion(f"the bounds of the field {self.name!r} are dates")
		for low, high in (numbers, dates):
			if low is not None and high is not None and low > high:  # type: ignore[operator]
				raise InvalidQuestion(f"the field {self.name!r} has its lower bound above its upper bound")

	def form(self) -> dict[str, object]:
		"""The field as canonical values, with only the bounds it has."""
		bounds = {
			"max_length": self.max_length if self.type in (FactType.TEXT, FactType.CODE) else None,
			"minimum": self.minimum,
			"maximum": self.maximum,
			"places": self.places,
			"earliest": self.earliest,
			"latest": self.latest,
		}
		return (
			{"name": self.name, "type": str(self.type), "required": self.required}
			| {key: value for key, value in bounds.items() if value is not None}
			| ({"values": list(self.values)} if self.values is not None else {})
			| ({"lenient": True} if self.lenient else {})
			| _described(self.description)
		)


@dataclass(frozen=True)
class Extraction:
	"""A fixed structure of at least one typed field, each named once."""

	fields: tuple[Field, ...]
	kind: ClassVar[QuestionKind] = QuestionKind.EXTRACTION

	def __post_init__(self) -> None:
		if isinstance(self.fields, str) or not isinstance(self.fields, list | tuple):
			raise InvalidQuestion("the fields of an extraction are a list of fields")
		fields = tuple(self.fields)
		if not fields or not all(isinstance(item, Field) for item in fields):
			raise InvalidQuestion("an extraction has at least one field, and only fields")
		if len({item.name for item in fields}) != len(fields):
			raise InvalidQuestion("an extraction names each field once")
		object.__setattr__(self, "fields", fields)


def _described(description: str) -> dict[str, object]:
	return {"description": description} if description else {}


def _members(owner: str, fields: object) -> tuple[Member, ...]:
	if isinstance(fields, str) or not isinstance(fields, list | tuple):
		raise InvalidQuestion(f"the members of {owner} are a list")
	members = tuple(fields)
	if not members or not all(isinstance(item, Field | Group | Many) for item in members):
		raise InvalidQuestion(f"{owner} has at least one member, and only fields, objects and lists")
	if len({item.name for item in members}) != len(members):
		raise InvalidQuestion(f"{owner} names each member once")
	return members


def _check_container(name: object, description: object) -> None:
	if not isinstance(name, str) or FIELD_NAME.fullmatch(name) is None:
		raise InvalidQuestion(f"the name {name!r} is not a plain word")
	if not isinstance(description, str):
		raise InvalidQuestion(f"the description of {name!r} is a text")


@dataclass(frozen=True)
class Group:
	"""A nested object of a record: a plain name and its members. It may be absent or null, which reads as an object
	of empty values."""

	name: str
	fields: tuple[Member, ...]
	description: str = ""

	def __post_init__(self) -> None:
		_check_container(self.name, self.description)
		object.__setattr__(self, "fields", _members(f"the object {self.name!r}", self.fields))

	def form(self) -> dict[str, object]:
		return {
			"name": self.name,
			"type": "object",
			"fields": [item.form() for item in self.fields],
		} | _described(self.description)


@dataclass(frozen=True)
class Many:
	"""A list of objects of a record: a plain name, the members of each entry, and how many entries it may have, from
	`min_items` (0: it may be absent, null or empty) to `max_items`."""

	name: str
	fields: tuple[Member, ...]
	max_items: int = ITEMS_LIMIT
	min_items: int = 0
	description: str = ""

	def __post_init__(self) -> None:
		_check_container(self.name, self.description)
		object.__setattr__(self, "fields", _members(f"the list {self.name!r}", self.fields))
		if (
			not _is_count(self.max_items, 1)
			or self.max_items > ITEMS_LIMIT
			or not _is_count(self.min_items, 0)
			or self.min_items > self.max_items
		):
			raise InvalidQuestion(
				f"the list {self.name!r} has from 1 to {ITEMS_LIMIT} entries at most, and needs no more than that"
			)

	def form(self) -> dict[str, object]:
		return {
			"name": self.name,
			"type": "list",
			"max_items": self.max_items,
			"min_items": self.min_items,
			"fields": [item.form() for item in self.fields],
		} | _described(self.description)


type Member = Field | Group | Many


def _depth(members: tuple[Member, ...]) -> int:
	return max((1 + _depth(item.fields) for item in members if not isinstance(item, Field)), default=0)


def _count(members: tuple[Member, ...]) -> int:
	return sum(1 if isinstance(item, Field) else 1 + _count(item.fields) for item in members)


@dataclass(frozen=True)
class Record:
	"""A tree of typed fields, nested objects (`Group`) and lists of objects (`Many`), at most `DEPTH_LIMIT` levels
	deep and `MEMBERS_LIMIT` members in all. The provider refuses a large schema as a grammar, so a record is asked
	by an example of its shape in the instructions and checked strictly after reading. A key that is absent or null
	is empty; a field that is `required` must not be.

	`tolerant` reads the answer the way a model tends to give it, and records each repair (see `read_answer`): an
	unknown key is dropped, a number given for a text or code is taken as its exact text, a value outside the
	`values` of a closed field is empty, and a placeholder for a value is empty. Off, every one of these is no
	valid answer. Everything else stays strict either way."""

	fields: tuple[Member, ...]
	tolerant: bool = False
	kind: ClassVar[QuestionKind] = QuestionKind.RECORD

	def __post_init__(self) -> None:
		fields = _members("a record", self.fields)
		if _depth(fields) > DEPTH_LIMIT or _count(fields) > MEMBERS_LIMIT:
			raise InvalidQuestion(
				f"a record has at most {DEPTH_LIMIT} levels and {MEMBERS_LIMIT} members, objects and lists"
			)
		if not isinstance(self.tolerant, bool):
			raise InvalidQuestion("a record says whether it is read tolerantly")
		if self.tolerant and {item.name for item in fields} & {REPAIRS_KEY, REPAIRED_KEY}:
			raise InvalidQuestion(
				f"a tolerant record keeps the names {REPAIRS_KEY} and {REPAIRED_KEY} for itself"
			)
		object.__setattr__(self, "fields", fields)


type Answer = Choice | Classification | Extraction | Record
ANSWER_TYPES = (Choice, Classification, Extraction, Record)


def answer_fact_types(answer: Answer, answer_as: str) -> dict[str, FactType]:
	"""The facts a valid answer adds, by key, with their types. The lists of a record are facts too, but of no type
	a condition can test, so they are not named here; a tolerant record adds the number of its repairs, which
	conditions can test."""
	if isinstance(answer, Extraction):
		return {f"{answer_as}.{item.name}": item.type for item in answer.fields}
	if isinstance(answer, Record):
		types = _scalar_types(answer.fields, answer_as)
		return types | {f"{answer_as}.{REPAIRS_KEY}": FactType.NUMBER} if answer.tolerant else types
	types = {answer_as: FactType.CODE}
	if isinstance(answer, Choice) and answer.evidence is not None:
		types |= {
			f"{answer_as}.{EVIDENCE_SOURCE}": FactType.CODE,
			f"{answer_as}.{EVIDENCE_QUOTE}": FactType.TEXT,
		}
	return types


def _scalar_types(members: tuple[Member, ...], prefix: str) -> dict[str, FactType]:
	types: dict[str, FactType] = {}
	for item in members:
		if isinstance(item, Field):
			types[f"{prefix}.{item.name}"] = item.type
		elif isinstance(item, Group):
			types |= _scalar_types(item.fields, f"{prefix}.{item.name}")
	return types


@dataclass(frozen=True)
class Image:
	"""One page of a document as an image a question sends along with its text: the number of the page (from 1), the
	media type, and the bytes. The question records of an image its page, its type and the SHA-256 of its bytes, never
	the bytes."""

	page: int
	media_type: str
	data: bytes = field(repr=False)
	sha256: str = field(init=False)

	def __post_init__(self) -> None:
		if not _is_count(self.page, 1):
			raise InvalidQuestion("the page of an image is a whole number from 1 up")
		if self.media_type not in IMAGE_TYPES:
			raise InvalidQuestion(f"an image is one of {', '.join(IMAGE_TYPES)}")
		if not isinstance(self.data, bytes) or not 0 < len(self.data) <= IMAGE_BYTES_LIMIT:
			raise InvalidQuestion(f"the bytes of an image are from 1 to {IMAGE_BYTES_LIMIT} of them")
		object.__setattr__(self, "sha256", hashlib.sha256(self.data).hexdigest())

	def form(self) -> dict[str, object]:
		return {"page": self.page, "media_type": self.media_type, "sha256": self.sha256}

	def data_url(self) -> str:
		return f"data:{self.media_type};base64,{base64.b64encode(self.data).decode('ascii')}"


def _images(value: object) -> tuple[Image, ...] | None:
	"""The images as a tuple when they are at most `IMAGES_LIMIT` images of distinct pages; None otherwise."""
	if not isinstance(value, tuple) or not all(isinstance(item, Image) for item in value):
		return None
	if len(value) > IMAGES_LIMIT or len({item.page for item in value}) != len(value):
		return None
	return value


def images_of(
	source: Callable[[Mapping[str, object]], object] | None, sent: Mapping[str, object]
) -> tuple[Image, ...] | None:
	"""The images a template sends for the facts it sends: none without a declaration; None when the declaration
	fails or gives anything but at most `IMAGES_LIMIT` images of distinct pages. Never raises."""
	if source is None:
		return ()
	try:
		given = source(sent)
		return _images(tuple(given)) if isinstance(given, list | tuple) else None
	except Exception:
		return None


@dataclass(frozen=True)
class Question:
	"""What a model step asks: the template and its version, the facts sent (exactly those the template names, or
	what its redaction made of them), the rendered prompt, the allowed answers: the values of a choice or the
	labels of a classification in `allowed`, the fields of an extraction or the members of a record in `fields`; and the limits of the call:
	at most `max_tokens` output tokens within `timeout_seconds`."""

	template: str
	template_version: int
	kind: QuestionKind
	facts_sent: Mapping[str, object] = field(repr=False)
	prompt: str = field(repr=False)
	allowed: tuple[str, ...] = field(default=(), repr=False)
	fields: tuple[Member, ...] = ()
	max_tokens: int = MAX_TOKENS
	timeout_seconds: int = TIMEOUT_SECONDS
	tolerant: bool = False
	evidence: Evidence | None = None
	images: tuple[Image, ...] = field(default=(), repr=False)
	setup: Mapping[str, object] | None = field(default=None, repr=False)

	def __post_init__(self) -> None:
		if not is_name(self.template) or not _is_count(self.template_version, 1):
			raise InvalidQuestion("a question names its template and the template's version")
		if not within_limits(self.max_tokens, self.timeout_seconds):
			raise InvalidQuestion("the limits of a question are within the bounds of the core")
		object.__setattr__(self, "kind", QuestionKind(self.kind))
		if self.evidence is not None and (
			self.kind != QuestionKind.CHOICE or not isinstance(self.evidence, Evidence)
		):
			raise InvalidQuestion("only a choice has evidence")
		images = _images(self.images)
		if images is None:
			raise InvalidQuestion(f"a question sends at most {IMAGES_LIMIT} images, each page once")
		object.__setattr__(self, "images", images)
		if not isinstance(self.prompt, str) or not self.prompt.strip():
			raise InvalidQuestion("a question has a prompt")
		if not isinstance(self.facts_sent, Mapping):
			raise InvalidQuestion("the facts sent are a mapping")
		try:
			object.__setattr__(self, "facts_sent", freeze(self.facts_sent))
		except CanonicalError as error:
			raise InvalidQuestion(f"the facts sent have no canonical form: {error}") from None
		object.__setattr__(self, "tolerant", self.kind == QuestionKind.RECORD and bool(self.tolerant))
		if self.setup is not None:
			try:
				object.__setattr__(self, "setup", freeze(self.setup))
			except CanonicalError:
				raise InvalidQuestion("the setup a question was asked with has no canonical form") from None
			if not isinstance(self.setup, Mapping):
				raise InvalidQuestion("the setup a question was asked with is a mapping")
		if self.kind in (QuestionKind.EXTRACTION, QuestionKind.RECORD):
			(Extraction if self.kind == QuestionKind.EXTRACTION else Record)(self.fields)
			if self.allowed:
				raise InvalidQuestion("an extraction or a record allows fields, not values")
		else:
			if self.fields:
				raise InvalidQuestion("a choice or a classification allows values, not fields")
			values = allowed_values(self.allowed)
			if values is None:
				raise InvalidQuestion("a choice or a classification allows a list of distinct values")
			object.__setattr__(self, "allowed", values)

	def form(self) -> dict[str, object]:
		"""The kind, the allowed answers and the limits of the call as canonical values: what the decision records of
		the question beside the template, its version and the facts sent."""
		limits = {"max_tokens": self.max_tokens, "timeout_seconds": self.timeout_seconds}
		if self.images:
			limits = {"images": [item.form() for item in self.images]} | limits
		if self.setup is not None:
			limits = {"setup": plain(self.setup)} | limits
		if self.kind in (QuestionKind.EXTRACTION, QuestionKind.RECORD):
			tolerant = {"tolerant": True} if self.tolerant else {}
			return (
				{"kind": str(self.kind), "fields": [item.form() for item in self.fields]} | tolerant | limits
			)
		evidence = {"evidence": self.evidence.form()} if self.evidence is not None else {}
		return {"kind": str(self.kind), "allowed": list(self.allowed)} | evidence | limits

	@property
	def grammar(self) -> bool:
		"""Whether the answer may be asked as a JSON schema the provider compiles; a record is too large for one."""
		return self.kind != QuestionKind.RECORD

	def instructions(self) -> str:
		"""The fixed instructions of the core that come before the prompt of the template: how to answer, and what the
		images that follow the prompt are."""
		return "\n".join((self._answer_instructions(), *self._image_instructions()))

	def _image_instructions(self) -> tuple[str, ...]:
		if not self.images:
			return ()
		pages = ", ".join(str(item.page) for item in self.images)
		return (
			f"The user message ends with {len(self.images)} images, in this order: pages {pages} of one document.",
		)

	def _evidence_instructions(self, evidence: Evidence) -> str:
		sources = json.dumps(list(evidence.sources), ensure_ascii=False)
		text = (
			f'\nThe object has the second key "{EVIDENCE_KEY}": an object with the keys "{SOURCE_KEY}", one of '
			f'{sources}, and "{QUOTE_KEY}", a quote of at most {EVIDENCE_QUOTE_LIMIT} characters copied exactly, '
			"character for character, from the text of that source, which proves the value you chose."
		)
		if evidence.none:
			text += (
				f" For {json.dumps(list(evidence.none), ensure_ascii=False)} the value needs no evidence: "
				f'write null for "{EVIDENCE_KEY}".'
			)
		return text

	def _answer_instructions(self) -> str:
		start = "Answer the question below with exactly one JSON object and nothing else: no text before or after it."
		if self.kind == QuestionKind.RECORD:
			return "\n".join(
				(
					start,
					"The object has exactly these keys; a key inside an object or a list is written with its path:",
					*_describe_record(self.fields),
					"Return the object in the shape below. Every key of the shape is present: write null for a value "
					"the record does not state, and [] for a list without entries. Never guess a value. A list holds "
					"one object for each entry, each with all the keys of the example entry."
					+ (
						" Unknown keys are dropped, and a value outside the values of a closed key, or a placeholder "
						"for a value, counts as not stated."
						if self.tolerant
						else ""
					)
					+ " The shape:",
					json.dumps(_shape(self.fields), ensure_ascii=False),
				)
			)
		if self.kind == QuestionKind.EXTRACTION:
			lines = [f"- {_describe(item)}" for item in self.fields]
			return "\n".join(
				(
					start,
					"The object has exactly these keys:",
					*lines,
					"Write null for an optional key the record does not state. Never guess a value.",
				)
			)
		what = "values" if self.kind == QuestionKind.CHOICE else "labels"
		keys = "one key" if self.evidence is None else "key"
		text = (
			f'{start}\nThe object has the {keys} "{ANSWER_KEY}", whose value is exactly one of these {what}, '
			f"written as it is given: {json.dumps(list(self.allowed), ensure_ascii=False)}"
		)
		return text + self._evidence_instructions(self.evidence) if self.evidence is not None else text

	def messages(self) -> list[dict[str, object]]:
		"""The messages of the request in the common chat format: the instructions, then the prompt, followed by the
		images in the order of their pages when the question sends any."""
		content: object = self.prompt
		if self.images:
			content = [
				{"type": "text", "text": self.prompt},
				*({"type": "image_url", "image_url": {"url": item.data_url()}} for item in self.images),
			]
		return [{"role": "system", "content": self.instructions()}, {"role": "user", "content": content}]

	def json_schema(self) -> dict[str, object]:
		"""The JSON schema of the answer, for a model that takes a structured output. It holds the keys, the types and
		the allowed values only: providers differ in the keywords they take, a schema holds the bounds of a number as
		floats, and `read_answer` checks every bound exactly anyway. A record has none (see `grammar`)."""
		if self.kind == QuestionKind.RECORD:
			raise InvalidQuestion("a record is described by its instructions, not by a schema")
		if self.kind == QuestionKind.EXTRACTION:
			properties = {item.name: _schema(item) for item in self.fields}
			required = [item.name for item in self.fields]
		else:
			properties = {ANSWER_KEY: {"type": "string", "enum": list(self.allowed)}}
			required = [ANSWER_KEY]
			if self.evidence is not None:
				properties[EVIDENCE_KEY] = {
					"type": ["object", "null"],
					"properties": {
						SOURCE_KEY: {"type": "string", "enum": list(self.evidence.sources)},
						QUOTE_KEY: {"type": "string"},
					},
					"required": [SOURCE_KEY, QUOTE_KEY],
					"additionalProperties": False,
				}
				required.append(EVIDENCE_KEY)
		return {
			"type": "object",
			"properties": properties,
			"required": required,
			"additionalProperties": False,
		}


def _describe_record(members: tuple[Member, ...], path: str = "", depth: int = 0) -> list[str]:
	lines: list[str] = []
	for item in members:
		where = f"{path}{item.name}"
		margin = "  " * depth
		if isinstance(item, Field):
			lines.append(f"{margin}- {_describe(item, where)}")
			continue
		if isinstance(item, Group):
			kind, below = "an object", f"{where}."
		else:
			kind = f"a list of at most {item.max_items} objects"
			if item.min_items:
				kind += f", at least {item.min_items}"
			below = f"{where}[]."
		note = f", {item.description}" if item.description else ""
		lines.append(f'{margin}- "{where}": {kind}{note}')
		lines += _describe_record(item.fields, below, depth + 1)
	return lines


def _shape(members: tuple[Member, ...]) -> dict[str, object]:
	shape: dict[str, object] = {}
	for item in members:
		if isinstance(item, Field):
			shape[item.name] = None
		elif isinstance(item, Group):
			shape[item.name] = _shape(item.fields)
		else:
			shape[item.name] = [_shape(item.fields)]
	return shape


def _describe(item: Field, name: str | None = None) -> str:
	parts = [f'"{name or item.name}": ', "required" if item.required else "optional"]
	if item.type in (FactType.TEXT, FactType.CODE):
		parts.append(f", a string of at most {item.max_length} characters")
	elif item.type == FactType.NUMBER:
		parts.append(", a JSON number")
		if item.places is not None:
			parts.append(f" with at most {item.places} decimal places")
		if item.minimum is not None:
			parts.append(f", at least {decimal_text(item.minimum)}")
		if item.maximum is not None:
			parts.append(f", at most {decimal_text(item.maximum)}")
	elif item.type == FactType.DATE:
		parts.append(", a date as a string YYYY-MM-DD")
		if item.earliest is not None:
			parts.append(f", not before {item.earliest.isoformat()}")
		if item.latest is not None:
			parts.append(f", not after {item.latest.isoformat()}")
	else:
		parts.append(", true or false")
	if item.values is not None:
		parts.append(f", one of {json.dumps(list(item.values), ensure_ascii=False)}")
	if item.description:
		parts.append(f": {item.description}")
	return "".join(parts)


_SCHEMA_TYPES = {
	FactType.TEXT: "string",
	FactType.CODE: "string",
	FactType.NUMBER: "number",
	FactType.DATE: "string",
	FactType.BOOLEAN: "boolean",
}


def _schema(item: Field) -> dict[str, object]:
	kind = _SCHEMA_TYPES[item.type]
	return {"type": kind if item.required else [kind, "null"]}


@dataclass(frozen=True)
class RawAnswer:
	"""What the adapter got from the model: the raw text (empty when there is none), the identity of the model, the
	duration in milliseconds, the reason code of a failure (empty when the model answered), and the tokens of the
	request and of the answer as the provider reported them (None where it reported none). An answer cut at
	the length limit or one that came after the timeout has a failure and keeps the text that came back, so that the
	decision records it; it is never read."""

	text: str = field(repr=False)
	model: str
	duration_ms: int
	failure: str = ""
	tokens_in: int | None = None
	tokens_out: int | None = None

	def __post_init__(self) -> None:
		if not isinstance(self.text, str) or not isinstance(self.model, str) or not self.model.strip():
			raise InvalidQuestion("a raw answer has its text and names the model")
		if not _is_count(self.duration_ms, 0):
			raise InvalidQuestion("the duration of a raw answer is a whole number of milliseconds from 0 up")
		if any(value is not None and not _is_count(value, 0) for value in (self.tokens_in, self.tokens_out)):
			raise InvalidQuestion("the tokens of a raw answer are whole numbers from 0 up, or not reported")
		if self.failure and not is_name(self.failure):
			raise InvalidQuestion("the failure of a raw answer is a plain code")


@dataclass(frozen=True)
class Reading:
	"""The answer as read: the facts it adds when it is valid, or None with the problem as a code."""

	facts: Mapping[str, object] | None
	problem: str = ""

	@property
	def valid(self) -> bool:
		return self.facts is not None


def _invalid(problem: str) -> Reading:
	return Reading(None, problem)


class _NotJson(ValueError):
	pass


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
	keys = [key for key, _value in pairs]
	if len(set(keys)) != len(keys):
		raise _NotJson("a key comes twice")
	return dict(pairs)


def _refuse_constant(name: str) -> object:
	raise _NotJson(name)


def _body(text: str) -> str:
	stripped = text.strip()
	fenced = FENCED.fullmatch(stripped)
	return fenced["body"] if fenced else stripped


def _decoder() -> json.JSONDecoder:
	return json.JSONDecoder(parse_float=Decimal, parse_constant=_refuse_constant, object_pairs_hook=_unique)


def _parse(text: str) -> object:
	"""The JSON value of the whole text, with numbers as exact values; a fenced block around it is taken off."""
	return _decoder().decode(_body(text))


def _parse_surplus(text: str) -> object:
	"""The JSON value at the start of the text where only surplus closing braces or brackets follow it, as a model
	sometimes writes one too many; anything else after the value is no JSON."""
	body = _body(text)
	value, end = _decoder().raw_decode(body)
	if SURPLUS_CLOSING.fullmatch(body[end:]) is None:
		raise _NotJson("more than a value")
	return value


def read_answer(question: Question, text: object, answer_as: str) -> Reading:
	"""Reads a raw answer strictly against its question; never raises."""
	if not isinstance(text, str) or not text.strip():
		return _invalid("answer_empty")
	if len(text) > (RECORD_ANSWER_LIMIT if question.kind == QuestionKind.RECORD else ANSWER_LIMIT):
		return _invalid("answer_too_long")
	repairs: list[str] = []
	try:
		value = _parse(text)
	except ValueError, RecursionError:
		if not question.tolerant:
			return _invalid("answer_not_json")
		try:
			value = _parse_surplus(text)
		except ValueError, RecursionError:
			return _invalid("answer_not_json")
		repairs.append(SURPLUS_REPAIR)
	if not isinstance(value, dict):
		return _invalid("answer_not_an_object")
	if question.kind in (QuestionKind.EXTRACTION, QuestionKind.RECORD):
		try:
			if question.kind == QuestionKind.RECORD:
				return _read_record(question.fields, value, answer_as, question.tolerant, repairs)
			return _read_fields(question.fields, value, answer_as)  # type: ignore[arg-type]
		except CanonicalError:
			return _invalid("answer_not_exact")
	keys = {ANSWER_KEY} | ({EVIDENCE_KEY} if question.evidence is not None else set())
	if not {ANSWER_KEY} <= set(value) <= keys:
		return _invalid("answer_keys")
	chosen = value[ANSWER_KEY]
	if not isinstance(chosen, str) or chosen not in question.allowed:
		return _invalid("answer_not_allowed")
	facts: dict[str, object] = {answer_as: chosen}
	if question.evidence is not None:
		proved = _read_evidence(question.evidence, question.facts_sent, chosen, value.get(EVIDENCE_KEY))
		if isinstance(proved, str):
			return _invalid(proved)
		facts |= {f"{answer_as}.{key}": found for key, found in proved.items()}
	return Reading(freeze(facts))  # type: ignore[arg-type]


def collapse(text: str) -> str:
	"""The text with every run of whitespace made one space and the ends stripped: the only normalisation the
	comparison of a quote with its fact does."""
	return WHITESPACE.sub(" ", text).strip()


def _read_evidence(
	evidence: Evidence, sent: Mapping[str, object], chosen: str, given: object
) -> dict[str, str] | str:
	"""The facts of the evidence of a chosen value, or the problem as a code. A value declared as none needs none and
	takes none. Any other needs `{"source": <name>, "quote": <text>}`: the source is one the template offers, the
	quote has `EVIDENCE_QUOTE_MINIMUM` to `EVIDENCE_QUOTE_LIMIT` characters once its whitespace is collapsed, and
	the collapsed quote is literally contained in the collapsed text of that fact as it was sent. The comparison is
	exact: the case, the characters, the punctuation and the order are not changed. A source that is no text or was not
	sent has no quote in it."""
	if chosen in evidence.none:
		return "evidence_unexpected" if given is not None else {}
	if given is None:
		return "evidence_missing"
	if not isinstance(given, dict) or set(given) != {SOURCE_KEY, QUOTE_KEY}:
		return "evidence_invalid"
	source, quote = given[SOURCE_KEY], given[QUOTE_KEY]
	if not isinstance(source, str) or not isinstance(quote, str):
		return "evidence_invalid"
	quote = collapse(quote)
	if not EVIDENCE_QUOTE_MINIMUM <= len(quote) <= EVIDENCE_QUOTE_LIMIT:
		return "evidence_invalid"
	if source not in evidence.sources:
		return "evidence_source_not_allowed"
	text = sent.get(source)
	if not isinstance(text, str) or quote not in collapse(text):
		return "evidence_not_found"
	return {EVIDENCE_SOURCE: source, EVIDENCE_QUOTE: quote}


def _read_fields(fields: tuple[Field, ...], value: dict[str, object], answer_as: str) -> Reading:
	names = {item.name for item in fields}
	if not set(value) <= names:
		return _invalid("answer_keys")
	facts: dict[str, object] = {}
	for item in fields:
		given = value.get(item.name)
		if given is None:
			if item.required:
				return _invalid(f"field_missing.{item.name}")
			continue
		read = _read_field(item, given)
		if isinstance(read, Reading):
			return read
		facts[f"{answer_as}.{item.name}"] = read
	if not facts:
		return _invalid("answer_empty")
	return Reading(freeze(facts))  # type: ignore[arg-type]


def _read_field(item: Field, given: object, where: str = "") -> object:
	"""The value of one field, or the Reading that refuses it; `where` is the path the problem names, the name of
	the field unless it is given."""
	invalid = _invalid(f"field_invalid.{where or item.name}")
	outside = _invalid(f"field_out_of_bounds.{where or item.name}")
	if item.type in (FactType.TEXT, FactType.CODE):
		if not isinstance(given, str) or not given.strip():
			return invalid
		if len(given) > item.max_length or (item.values is not None and given not in item.values):
			return outside
		return given
	if item.type == FactType.NUMBER:
		if isinstance(given, bool) or not isinstance(given, int | Decimal):
			return invalid
		number = Decimal(given)
		places = -int(number.as_tuple().exponent)
		if item.places is not None and places > item.places:
			return outside
		if (item.minimum is not None and number < item.minimum) or (
			item.maximum is not None and number > item.maximum
		):
			return outside
		return number
	if item.type == FactType.DATE:
		if not isinstance(given, str) or ISO_DATE.fullmatch(given) is None:
			return invalid
		try:
			day = date.fromisoformat(given)
		except ValueError:
			return invalid
		if (item.earliest is not None and day < item.earliest) or (
			item.latest is not None and day > item.latest
		):
			return outside
		return day
	return given if isinstance(given, bool) else invalid


@dataclass
class _Walk:
	"""What reading a record collects: its facts and how many values or lists it gave."""

	answer_as: str
	tolerant: bool = False
	facts: dict[str, object] = field(default_factory=dict)
	given: int = 0
	repairs: list[str] = field(default_factory=list)


def _read_record(
	members: tuple[Member, ...],
	value: dict[str, object],
	answer_as: str,
	tolerant: bool,
	repairs: list[str] | None = None,
) -> Reading:
	walk = _Walk(answer_as, tolerant, repairs=list(repairs or ()))
	read = _read_object(members, value, "", walk, False)
	if isinstance(read, Reading):
		return read
	if not walk.given:
		return _invalid("answer_empty")
	if tolerant:
		walk.facts[f"{answer_as}.{REPAIRS_KEY}"] = Decimal(len(walk.repairs))
		walk.facts[f"{answer_as}.{REPAIRED_KEY}"] = walk.repairs
	return Reading(freeze(walk.facts))  # type: ignore[arg-type]


def _read_object(
	members: tuple[Member, ...], value: dict[str, object], path: str, walk: _Walk, listed: bool
) -> dict[str, object] | Reading:
	"""The object with every key of its members, empty ones None, or the Reading that refuses it."""
	unknown = [key for key in value if key not in {item.name for item in members}]
	if unknown and not walk.tolerant:
		return _invalid(f"answer_keys.{path}" if path else "answer_keys")
	walk.repairs += [f"dropped_key.{path}.{key}" if path else f"dropped_key.{key}" for key in unknown]
	read: dict[str, object] = {}
	for item in members:
		where = f"{path}.{item.name}" if path else item.name
		found = _read_member(item, value.get(item.name), where, walk, listed)
		if isinstance(found, Reading):
			return found
		read[item.name] = found
	return read


def _read_member(item: Member, given: object, where: str, walk: _Walk, listed: bool) -> object:
	if isinstance(item, Field):
		if walk.tolerant:
			given = _repaired(item, given, where, walk)
		if given is None or (isinstance(given, str) and not given.strip()):
			return _invalid(f"field_missing.{where}") if item.required else None
		found = _read_field(item, given, where)
		if isinstance(found, Reading):
			return found
		walk.given += 1
		if not listed:
			walk.facts[f"{walk.answer_as}.{where}"] = found
		return found
	if given is None:
		given = {} if isinstance(item, Group) else []
	if isinstance(item, Group):
		if not isinstance(given, dict):
			return _invalid(f"field_invalid.{where}")
		return _read_object(item.fields, given, where, walk, listed)
	return _read_list(item, given, where, walk, listed)


def _read_list(item: Many, given: object, where: str, walk: _Walk, listed: bool) -> object:
	if not isinstance(given, list):
		return _invalid(f"field_invalid.{where}")
	if len(given) > item.max_items:
		return _invalid(f"field_out_of_bounds.{where}")
	if len(given) < item.min_items:
		return _invalid(f"field_missing.{where}")
	entries: list[object] = []
	for index, entry in enumerate(given):
		if not isinstance(entry, dict):
			return _invalid(f"field_invalid.{where}.{index}")
		found = _read_object(item.fields, entry, f"{where}.{index}", walk, True)
		if isinstance(found, Reading):
			return found
		entries.append(found)
	walk.given += bool(entries)
	if not listed:
		walk.facts[f"{walk.answer_as}.{where}"] = entries
	return entries


def _is_word(part: object) -> bool:
	return isinstance(part, str) or (isinstance(part, int | Decimal) and not isinstance(part, bool))


def _word(part: object) -> str:
	return part.strip() if isinstance(part, str) else decimal_text(Decimal(part))  # type: ignore[arg-type]


def _repaired(item: Field, given: object, where: str, walk: _Walk) -> object:
	"""What a tolerant reading makes of a value before it is checked, each repair recorded with its path."""
	if item.type in (FactType.TEXT, FactType.CODE):
		if item.lenient and isinstance(given, list | tuple) and all(_is_word(part) for part in given):
			walk.repairs.append(f"list_as_text.{where}")
			given = ", ".join(_word(part) for part in given)
		if isinstance(given, int | Decimal) and not isinstance(given, bool):
			walk.repairs.append(f"number_as_text.{where}")
			given = decimal_text(Decimal(given))
		if isinstance(given, str):
			given = given.strip()
			if given.lower() in PLACEHOLDERS:
				walk.repairs.append(f"placeholder.{where}")
				return None
			if item.lenient and len(given) > item.max_length:
				walk.repairs.append(f"cut.{where}")
				given = given[: item.max_length].strip()
			if item.values is not None:
				match = {name.lower(): name for name in item.values}.get(given.lower())
				if match is None:
					walk.repairs.append(f"outside_list.{where}")
					return None
				return match
	return given
