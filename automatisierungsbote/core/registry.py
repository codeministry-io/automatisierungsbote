"""The registry the packs register into: triggers, fact providers, actions, checks, prompt templates and comparers.

A pack is a module with a function `register(registry)`. The core knows no pack and no domain; it only holds
what the packs register, under a name that is unique within its kind, and lists it in a fixed order, so that two
sites with the same packs see the same entries in the same order.

A pack declares an entry with `Registry.declare` and one of the declarations of this module (`Trigger`,
`FactProvider`, `Action`, `Check`, `PromptTemplate`, `Comparer`, `ContextBlock`); `Registry.register` is the lower level that holds a bare
callable. `build` checks at the end that the declarations refer to each other correctly."""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import ModuleType
from typing import Any

from automatisierungsbote.core.context import Setup, defaults
from automatisierungsbote.core.display import Reference
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.names import NAME, is_name
from automatisierungsbote.core.questions import (
	ANSWER_TYPES,
	MAX_TOKENS,
	MAX_TOKENS_LIMIT,
	TIMEOUT_LIMIT,
	TIMEOUT_SECONDS,
	Answer,
	Choice,
	Extraction,
	Image,
	Record,
	within_limits,
)
from automatisierungsbote.core.readings import Given
from automatisierungsbote.core.results import CheckResult, Comparison
from automatisierungsbote.core.setups import Request, guidance_slot

__all__ = [
	"MAX_READINGS",
	"NAME",
	"RULE_COMPANY",
	"Action",
	"Check",
	"Comparer",
	"ContextBlock",
	"DuplicateName",
	"Entry",
	"Fact",
	"FactProvider",
	"FactType",
	"Identity",
	"InvalidEntry",
	"Kind",
	"LinkFilter",
	"Parameter",
	"ParameterType",
	"PromptTemplate",
	"Reading",
	"Registry",
	"RegistryError",
	"Remedy",
	"Stage",
	"Then",
	"Trigger",
	"UnknownName",
	"build",
]

type Facts = Mapping[str, object]
"""The facts of one case, by key; a key that is missing is an unknown fact."""
type Parameters = Mapping[str, object]
"""The parameters a rule gives its action, as canonical values (see `canonical.py`)."""
type Preview = Mapping[str, object]
"""What an action would do, as canonical values; it is shown before anything is done and stored with the decision."""


class Kind(StrEnum):
	TRIGGER = "trigger"
	FACT_PROVIDER = "fact provider"
	ACTION = "action"
	CHECK = "check"
	PROMPT_TEMPLATE = "prompt template"
	COMPARER = "comparer"
	CONTEXT_BLOCK = "context block"


class ParameterType(StrEnum):
	"""What a parameter of an action holds, and so how a form edits it: a check is true or false, a number is exact, a
	list of lines is a list of strings, a text is one string, a link is the name of one document of the parameter's
	document type, and links are a list of distinct such names."""

	CHECK = "check"
	NUMBER = "number"
	LINES = "lines"
	TEXT = "text"
	LINK = "link"
	LINKS = "links"


LINK_TYPES = frozenset({ParameterType.LINK, ParameterType.LINKS})
"""The types of a parameter whose values name documents."""


COMPANIONS = ("digest", "kind", "problem")
"""What the facts that go with the fact of a file end in, after the key of that fact and an underscore: the SHA-256 of
its content, its kind, and why it is not known."""

RESERVED_PARAMETERS = frozenset({"rule", "cross_check"})
"""The parameters of a rule that are the engine's: `rule` it passes to every action itself (`evaluation.with_rule`),
and `cross_check` declares the rule a cross-check of a proposal (`rules.ModelStep.cross_check`); an action declares
no parameter of these names."""


class RegistryError(Exception):
	pass


class DuplicateName(RegistryError):
	pass


class UnknownName(RegistryError, LookupError):
	pass


class InvalidEntry(RegistryError, ValueError):
	pass


def _names(owner: str, label: str, values: object) -> tuple[str, ...]:
	"""A tuple of distinct plain names, from any iterable that is not a string."""
	if isinstance(values, str) or not isinstance(values, Iterable):
		raise InvalidEntry(f"the {label} of {owner} are not a list of names")
	names = tuple(values)
	for name in names:
		if not is_name(name):
			raise InvalidEntry(f"the {label} of {owner} contain {name!r}, which is not a valid name")
	if len(set(names)) != len(names):
		raise InvalidEntry(f"the {label} of {owner} name one entry twice")
	return names


def _check_name(kind: Kind, name: object) -> None:
	if not is_name(name):
		raise InvalidEntry(f"the name {name!r} of a {kind} is not a valid name")


def _check_callable(kind: Kind, name: str, label: str, target: object) -> None:
	if not callable(target):
		raise InvalidEntry(f"the {label} of the {kind} {name!r} is not callable")


def _check_optional_callable(kind: Kind, name: str, label: str, target: object) -> None:
	if target is not None:
		_check_callable(kind, name, label, target)


FIELD = re.compile(r"[a-z][a-z0-9_]*")
"""The name of a field of a document type, as the engine reads it and the sweep queries it."""


CHOOSABLE = frozenset({FactType.TEXT, FactType.CODE})
"""The types of a fact whose values a pack may list or name the document type of."""


def _is_text(value: object) -> bool:
	return isinstance(value, str) and bool(value.strip())


def _choices(owner: str, values: object) -> tuple[tuple[str, str], ...]:
	"""Distinct values, each written as it is compared, with its English label."""
	if isinstance(values, str) or not isinstance(values, Iterable):
		raise InvalidEntry(f"the choices of {owner} are not a list of values with labels")
	choices = []
	for item in values:
		if not isinstance(item, tuple | list) or len(item) != 2:
			raise InvalidEntry(f"a choice of {owner} is not a value with its label")
		value, label = item
		if not _is_text(value) or value != value.strip() or not _is_text(label):
			raise InvalidEntry(f"a choice of {owner} has no plain value or no label")
		choices.append((value, label))
	if len({value for value, _label in choices}) != len(choices):
		raise InvalidEntry(f"the choices of {owner} name one value twice")
	return tuple(choices)


@dataclass(frozen=True)
class Fact:
	"""One fact a rule may test: its key, its type and the English label the user interface translates.

	A text or code fact may say what its values are, so that a form offers them instead of a field to type into:
	`choices`, the closed set of its values with an English label each, such as the direction of a payment; or
	`document_type`, the document type whose names its values are, such as a Bank Account.

	A text or code fact without either may be `observed`: its values occur on the documents of the trigger, and the
	form of a condition offers those the documents of the rule's company show (`FactProvider.observe`,
	`observed.py`). Such a value is listed in full."""

	key: str
	type: FactType
	label: str
	choices: tuple[tuple[str, str], ...] = ()
	document_type: str | None = None
	observed: bool = False

	def __post_init__(self) -> None:
		if not is_name(self.key):
			raise InvalidEntry(f"the fact key {self.key!r} is not a valid name")
		try:
			object.__setattr__(self, "type", FactType(self.type))
		except ValueError:
			raise InvalidEntry(f"the fact {self.key!r} has the unknown type {self.type!r}") from None
		if not isinstance(self.label, str) or not self.label.strip():
			raise InvalidEntry(f"the fact {self.key!r} has no label")
		owner = f"the fact {self.key!r}"
		object.__setattr__(self, "choices", _choices(owner, self.choices))
		if self.document_type is not None and (not _is_text(self.document_type) or ":" in self.document_type):
			raise InvalidEntry(f"{owner} names no valid document type")
		if (self.choices or self.document_type is not None) and self.type not in CHOOSABLE:
			raise InvalidEntry(f"{owner} is no text or code and so has no choices and no document type")
		if self.choices and self.document_type is not None:
			raise InvalidEntry(f"{owner} has either choices or a document type")
		if not isinstance(self.observed, bool):
			raise InvalidEntry(f"{owner} says with True or False whether it is observed")
		if self.observed and (self.type not in CHOOSABLE or self.choices or self.document_type is not None):
			raise InvalidEntry(
				f"{owner} is observed, so it is a text or code without choices or document type"
			)

	def choice_label(self, value: object) -> str | None:
		"""The English label of one of the choices, or None."""
		return next((label for choice, label in self.choices if choice == value), None)


@dataclass(frozen=True)
class Identity:
	"""Which facts identify a case of a trigger, for a rule a person makes from a decision: `always` the facts a
	condition tests whenever they are known, such as the direction of a payment; `first_of` the facts of which the
	first known one is tested, such as the counterparty's IBAN, else its creditor id, else its name; `suggested` the
	facts that are only named to the person as a suggestion, such as a text that changes from case to case; and
	`name_from` the facts whose first known value names the rule's key, such as the counterparty's name. None of them
	is a fact that changes per document, such as an amount or a date."""

	always: tuple[str, ...] = ()
	first_of: tuple[str, ...] = ()
	suggested: tuple[str, ...] = ()
	name_from: tuple[str, ...] = ()

	def __post_init__(self) -> None:
		for label in ("always", "first_of", "suggested", "name_from"):
			object.__setattr__(self, label, _names("the identity of a case", label, getattr(self, label)))

	def facts(self) -> tuple[str, ...]:
		return tuple(dict.fromkeys((*self.always, *self.first_of, *self.suggested, *self.name_from)))


@dataclass(frozen=True)
class Trigger:
	"""Which document type and event start an evaluation, with a cheap filter on the document.

	`applies(document)` returns whether a document of that type is a case at all; it runs on every such event,
	so it reads only the document and asks nothing of the database. `company_field` and `date_field` name the
	fields of the document type that hold its company and its date: the engine evaluates a document only for a
	company that evaluates documents and only from the day the company's settings name.

	A document type without such fields, such as a File, has its company and its date computed: `company_of(document)`
	returns the company and `date_of(document)` the date, each instead of reading the field the trigger names. The
	sweep cannot query what is computed, so such a trigger names `missed(company, start)` too: it returns the query
	of the pack, built from `frappe.qb.from_(frappe.qb.DocType(document_type))` without a select, for the documents
	of the company dated from `start`; the engine adds to it the exclusion of the documents that have a decision or
	failed lately, and the filter and the scope are asked again for every document it finds. `missed` may also stand
	alone, to replace the query the sweep builds from the two fields.

	`reroute(facts)`, when given, says from the facts an evaluation of a document collected that the document belongs to
	another company than the one it was evaluated in: it returns that company, or None. The engine then evaluates the
	document again in that company, with the readings of the first evaluation where they still fit, and records only
	that decision. A document the pack routes this way is evaluated in the company `company_of` names first.

	`describe(facts)`, when given, returns the `display.DocumentView` of a document from the facts its decision
	stored: how a person reads it in the form and the list of decisions. Without it the document is shown as the
	table of its facts with their labels.

	`identity`, when given, says which facts identify a case (`Identity`), so that a person can make a rule from a
	decision; without it such a rule starts without conditions.

	`pending(values)`, when given with the fields it reads (`pending_fields`), says from those fields of a document
	whether it still waits for a person, such as a bank row that nothing has reconciled yet: a proposal about a
	document that no longer waits is not open. Without it a document waits as long as its proposal is open.

	`only_with_rule=True` makes a document a case only while a released rule of its company on the trigger is not off,
	for a trigger whose documents are of no interest otherwise, such as every invoice a company sends."""

	name: str
	document_type: str
	event: str
	applies: Callable[[Any], bool]
	company_field: str = "company"
	date_field: str = "posting_date"
	describe: Callable[[Facts], Any] | None = None
	identity: Identity | None = None
	pending: Callable[[Mapping[str, object]], bool] | None = None
	pending_fields: tuple[str, ...] = ()
	company_of: Callable[[Any], Any] | None = None
	date_of: Callable[[Any], Any] | None = None
	missed: Callable[[str, Any], Any] | None = None
	reroute: Callable[[Facts], str | None] | None = None
	only_with_rule: bool = False

	def company_in(self, document: Any) -> Any:
		"""The company of a document: computed, or read from the field the trigger names."""
		return self.company_of(document) if self.company_of else document.get(self.company_field)

	def date_in(self, document: Any) -> Any:
		"""The date of a document: computed, or read from the field the trigger names."""
		return self.date_of(document) if self.date_of else document.get(self.date_field)

	def __post_init__(self) -> None:
		_check_name(Kind.TRIGGER, self.name)
		if (
			not isinstance(self.document_type, str)
			or not self.document_type.strip()
			or ":" in self.document_type
		):
			raise InvalidEntry(f"the trigger {self.name!r} has no valid document type")
		if not is_name(self.event):
			raise InvalidEntry(f"the event {self.event!r} of the trigger {self.name!r} is not a valid name")
		_check_callable(Kind.TRIGGER, self.name, "filter", self.applies)
		if not isinstance(self.only_with_rule, bool):
			raise InvalidEntry(f"the trigger {self.name!r} does not say whether it needs a rule")
		for label in ("company_field", "date_field"):
			value = getattr(self, label)
			if not isinstance(value, str) or FIELD.fullmatch(value) is None:
				raise InvalidEntry(f"the {label} {value!r} of the trigger {self.name!r} is not a field name")
		_check_optional_callable(Kind.TRIGGER, self.name, "description", self.describe)
		if self.identity is not None and not isinstance(self.identity, Identity):
			raise InvalidEntry(f"the identity of the trigger {self.name!r} is not an identity")
		_check_optional_callable(Kind.TRIGGER, self.name, "test of a waiting document", self.pending)
		if isinstance(self.pending_fields, str) or not isinstance(self.pending_fields, Iterable):
			raise InvalidEntry(
				f"the pending fields of the trigger {self.name!r} are not a list of field names"
			)
		fields = tuple(self.pending_fields)
		if not all(isinstance(item, str) and FIELD.fullmatch(item) for item in fields):
			raise InvalidEntry(f"the pending fields of the trigger {self.name!r} are not field names")
		if bool(fields) != (self.pending is not None):
			raise InvalidEntry(
				f"the trigger {self.name!r} names the fields of its test of a waiting document with it"
			)
		object.__setattr__(self, "pending_fields", fields)
		_check_optional_callable(Kind.TRIGGER, self.name, "computation of the company", self.company_of)
		_check_optional_callable(Kind.TRIGGER, self.name, "routing to a company", self.reroute)
		_check_optional_callable(Kind.TRIGGER, self.name, "computation of the date", self.date_of)
		_check_optional_callable(Kind.TRIGGER, self.name, "query of the sweep", self.missed)
		if (self.company_of or self.date_of) and self.missed is None:
			raise InvalidEntry(
				f"the trigger {self.name!r} computes its company or its date and names no query of its sweep"
			)


@dataclass(frozen=True)
class FactProvider:
	"""A function from a document of the named triggers to its facts, with the facts it may return.

	`provide(document)` returns a mapping by fact key. A key it leaves out is unknown; `None` says that the value is
	known to be empty. A provider never guesses: a field the source might not fill is left out when it is empty.

	`observe(company, fact, limit)`, when given, offers the values of its observed facts (`Fact.observed`): it returns, as
	`observed.Seen`, the values of that fact on the latest documents of the company that the triggers evaluate, at
	most `limit` documents, read as `provide` reads them; it only reads.

	`with_proposal(document, proposed)`, when given, returns the same facts as `provide` for a case whose
	deterministic rules left a proposal (`outcome.Proposed`), so that the facts can take the proposal into account;
	the engine asks it, instead of `provide`, for the question of a cross-check."""

	name: str
	triggers: tuple[str, ...]
	facts: tuple[Fact, ...]
	provide: Callable[[Any], Facts]
	observe: Callable[[str, str, int], Iterable[Any]] | None = None
	with_proposal: Callable[[Any, Any], Facts] | None = None

	def __post_init__(self) -> None:
		_check_name(Kind.FACT_PROVIDER, self.name)
		owner = f"the fact provider {self.name!r}"
		object.__setattr__(self, "triggers", _names(owner, "triggers", self.triggers))
		if not self.triggers:
			raise InvalidEntry(f"{owner} names no trigger")
		if isinstance(self.facts, str) or not isinstance(self.facts, Iterable):
			raise InvalidEntry(f"the facts of {owner} are not a list of facts")
		facts = tuple(self.facts)
		if not facts or not all(isinstance(fact, Fact) for fact in facts):
			raise InvalidEntry(f"{owner} declares no facts, or something that is not a fact")
		_names(owner, "fact keys", (fact.key for fact in facts))
		object.__setattr__(self, "facts", facts)
		_check_callable(Kind.FACT_PROVIDER, self.name, "provide function", self.provide)
		_check_optional_callable(Kind.FACT_PROVIDER, self.name, "observe function", self.observe)
		_check_optional_callable(
			Kind.FACT_PROVIDER, self.name, "function with a proposal", self.with_proposal
		)

	def observes(self, key: str) -> bool:
		"""Whether the form may offer the values of a fact from the rows: the fact is observed and the provider has
		an observe function; without one its observed facts are provided as any other."""
		return self.observe is not None and any(fact.key == key and fact.observed for fact in self.facts)


class _RuleCompany:
	def __repr__(self) -> str:
		return "RULE_COMPANY"


RULE_COMPANY = _RuleCompany()
"""The company of the rule, as the value a filter of a link parameter compares with; the site puts it in."""

FILTER_OPERATORS = frozenset({"=", "!=", "in", "not in"})
LIST_OPERATORS = frozenset({"in", "not in"})


def _comparable(value: object) -> object:
	"""A value of a field as a filter compares it: a check as 0 or 1, and nothing as an empty text."""
	if isinstance(value, bool):
		return int(value)
	return "" if value is None else value


@dataclass(frozen=True)
class LinkFilter:
	"""A condition the document a link parameter names must meet: a field of its document type, a comparison, the
	value compared with, and the plain English words for what the parameter takes, such as "accounts that are no
	group", which the user interface translates and names when a document does not meet it.

	`=` and `!=` compare with one value: a text, a whole number, True or False (stored as 1 or 0, as the site stores a
	check), or `RULE_COMPANY`; `in` and `not in` with a list of texts."""

	field: str
	operator: str
	value: object
	requirement: str

	def __post_init__(self) -> None:
		if not isinstance(self.field, str) or FIELD.fullmatch(self.field) is None:
			raise InvalidEntry(f"the field {self.field!r} of a filter is not a field name")
		owner = f"the filter on {self.field!r}"
		if self.operator not in FILTER_OPERATORS:
			raise InvalidEntry(
				f"{owner} compares with {self.operator!r}, which is not one of =, !=, in, not in"
			)
		if self.operator in LIST_OPERATORS:
			if (
				isinstance(self.value, str)
				or not isinstance(self.value, Iterable)
				or not (values := tuple(self.value))
				or not all(isinstance(item, str) for item in values)
			):
				raise InvalidEntry(
					f"{owner} compares with a list of texts, and the list is empty or holds other values"
				)
			object.__setattr__(self, "value", values)
		elif self.value is not RULE_COMPANY and not isinstance(self.value, str | int):
			raise InvalidEntry(
				f"{owner} compares with a text, a whole number, True or False or the rule's company"
			)
		else:
			object.__setattr__(self, "value", _comparable(self.value))
		if not _is_text(self.requirement):
			raise InvalidEntry(f"{owner} does not say what the parameter takes")

	def holds(self, value: object, company: str | None) -> bool:
		"""Whether the value of the field of a document meets the filter, for a rule of the company; without a company
		a filter on it never holds."""
		expected = company if self.value is RULE_COMPANY else self.value
		if expected is None:
			return False
		actual = _comparable(value)
		match self.operator:
			case "=":
				return actual == expected
			case "!=":
				return actual != expected
			case "in":
				return actual in expected  # type: ignore[operator]
			case _:
				return actual not in expected  # type: ignore[operator]


@dataclass(frozen=True)
class Parameter:
	"""One parameter an action takes from the rule: its key, its type, the English label and help text the user
	interface translates, for a text the names of the placeholders `{name}` it may use with an English sentence of what
	each stands for (`placeholder_help`), and for a link or links the
	document type of the documents it names and the filters (`LinkFilter`) they must meet. A document that is
	disabled never fits a link; the site knows which document types can be disabled.

	A text may instead take its placeholders from the facts of the trigger of its rule (`trigger_facts`), which are
	known only with the rule, or name one such fact whose values are names of documents of a type
	(`fact_document_type`), such as the File a case holds; saving a rule checks both against the facts its trigger
	declares (`records.parameters.fact_problems`).

	`rule_only=True` keeps the parameter to the rule: a person who changes a proposal cannot give it another value for
	the one document, such as where something is sent. `untested=True`, for a parameter that names a fact, refuses a
	rule whose conditions test that fact or one that goes with it (`COMPANIONS`): a document whose fact is not known yet
	would then match no rule and be nowhere, where it should be a proposal that says what is missing."""

	key: str
	type: ParameterType
	label: str
	help: str = ""
	placeholders: tuple[str, ...] = ()
	document_type: str | None = None
	filters: tuple[LinkFilter, ...] = ()
	placeholder_help: tuple[tuple[str, str], ...] = ()
	trigger_facts: bool = False
	fact_document_type: str | None = None
	rule_only: bool = False
	untested: bool = False

	def __post_init__(self) -> None:
		if not isinstance(self.rule_only, bool) or not isinstance(self.untested, bool):
			raise InvalidEntry(f"the parameter {self.key!r} does not say who may set or test it")
		if self.untested and self.fact_document_type is None:
			raise InvalidEntry(f"the parameter {self.key!r} keeps a fact from being tested but names none")
		if not is_name(self.key) or self.key in RESERVED_PARAMETERS:
			raise InvalidEntry(f"the parameter key {self.key!r} is not a valid name or is reserved")
		try:
			object.__setattr__(self, "type", ParameterType(self.type))
		except ValueError:
			raise InvalidEntry(f"the parameter {self.key!r} has the unknown type {self.type!r}") from None
		if not isinstance(self.label, str) or not self.label.strip():
			raise InvalidEntry(f"the parameter {self.key!r} has no label")
		if not isinstance(self.help, str):
			raise InvalidEntry(f"the help of the parameter {self.key!r} is not a text")
		owner = f"the parameter {self.key!r}"
		object.__setattr__(self, "placeholders", _names(owner, "placeholders", self.placeholders))
		if self.placeholders and self.type is not ParameterType.TEXT:
			raise InvalidEntry(f"{owner} is no text and so has no placeholders")
		help_ = _choices(owner, self.placeholder_help)
		if not {name for name, _said in help_} <= set(self.placeholders):
			raise InvalidEntry(f"{owner} explains a placeholder it does not have")
		object.__setattr__(self, "placeholder_help", help_)
		if isinstance(self.filters, str) or not isinstance(self.filters, Iterable):
			raise InvalidEntry(f"the filters of {owner} are not a list of filters")
		filters = tuple(self.filters)
		if not all(isinstance(item, LinkFilter) for item in filters):
			raise InvalidEntry(f"{owner} declares something that is not a filter")
		object.__setattr__(self, "filters", filters)
		if self.type not in LINK_TYPES:
			if self.document_type is not None or filters:
				raise InvalidEntry(f"{owner} is no link and so has no document type and no filters")
		elif not _is_text(self.document_type) or ":" in self.document_type:  # type: ignore[operator]
			raise InvalidEntry(f"{owner} names no valid document type")
		if not isinstance(self.trigger_facts, bool):
			raise InvalidEntry(f"{owner} says with True or False whether it uses the facts of the trigger")
		named = self.fact_document_type is not None
		if named and (not _is_text(self.fact_document_type) or ":" in self.fact_document_type):  # type: ignore[operator]
			raise InvalidEntry(f"{owner} names no valid document type of a fact")
		if (self.trigger_facts or named) and self.type is not ParameterType.TEXT:
			raise InvalidEntry(f"{owner} is no text and so uses no fact of the trigger")
		if (self.trigger_facts or named) and self.placeholders:
			raise InvalidEntry(f"{owner} uses the facts of the trigger and so declares no placeholders")
		if self.trigger_facts and named:
			raise InvalidEntry(f"{owner} either names a fact or uses the facts as placeholders")

	def reference(self, name: str) -> Reference:
		"""A document this link parameter names, as a view shows it: with its title, and linked to it."""
		return Reference(name, ((self.document_type, "name"),), titled=True)  # type: ignore[arg-type]


@dataclass(frozen=True)
class ParameterSuggestion:
	"""A value a pack suggests for a parameter of a rule, such as an account the chart of accounts or earlier bookings
	point to, with why: a plain English sentence that the user interface translates, with `{0}`, `{1}` … filled from
	`detail`. A suggestion is only shown; the person confirms it, never the pack."""

	value: str
	why: str
	detail: tuple[object, ...] = ()

	def __post_init__(self) -> None:
		if not _is_text(self.value):
			raise InvalidEntry("a suggestion names no value")
		if not _is_text(self.why):
			raise InvalidEntry(f"the suggestion {self.value!r} does not say why")
		if not isinstance(self.detail, tuple):
			raise InvalidEntry(f"the detail of the suggestion {self.value!r} is not a tuple")


@dataclass(frozen=True)
class Draft:
	"""How an action works on a draft: a document that is not submitted yet, which a person can open, correct and
	submit, and which is the proposal itself.

	- `prepare(preview, existing)` makes the draft for the preview, or adds to the draft `existing` (a reference, or
	  None) that an earlier evaluation of the case made, and returns the reference `{"doctype", "name"}` of the
	  draft; it must leave a document with the docstatus 0 and never submit it.
	- `submit(reference)` submits the draft as it stands and returns the reference of the submitted document.
	- `discard(reference, reason)` removes a draft nobody changed, such as the files it holds, when its decision is
	  settled another way.

	The engine runs all three as the acting user of the company. It prepares in the modes Proposal and Automatic and
	never in Shadow, and submits only in the mode Automatic and only when every check passed; a person who opens the
	draft and submits it does so with the person's own rights."""

	prepare: Callable[[Preview, Any], Any]
	submit: Callable[[Any], Any]
	discard: Callable[[Any, str], Any]

	def __post_init__(self) -> None:
		for label in ("prepare", "submit", "discard"):
			if not callable(getattr(self, label)):
				raise InvalidEntry(f"the {label} function of a draft is not callable")


@dataclass(frozen=True)
class Action:
	"""What a rule does, in three steps.

	- `build(facts, parameters)` is pure and returns the preview: exactly what would be done, as canonical values.
	- `execute(preview)` does it and returns a reference to what it created.
	- `undo(reference, reason)` takes it back.

	`compared` says whether the shadow decisions of the action are compared with what was done: an action that only
	shows something on its proposal and never does anything has nothing a person's work could agree with, so it
	declares `compared=False`, and the engine never asks a comparer about its decisions.

	`draft`, when given, makes it an action that works on a draft (`Draft`): the engine prepares the draft instead of
	executing, in the modes Proposal and Automatic, and submits it only in the mode Automatic when every check
	passed. `execute` stays the one step that does both and is not called by the engine for such an action. A draft
	action is compared, because its shadow and proposal decisions earn the gate record from what a person submits.

	`parameters` declares the parameters the action takes, so that the form of a rule can edit them; a rule may
	still hold others, which the action ignores or reads on its own.

	`describe(preview)`, when given, returns the `display.ProposalView` of a preview: what a person reads as the
	proposal, its voucher and its reasons.

	`summary`, when given, is a plain English sentence that the user interface translates: what the action produces
	in general terms, such as the kind of voucher it posts and its lines, which the rule sheet shows; `title`, when
	given, is the plain English name a person picks the action by, which the user interface translates.

	`fallback=True` makes the action a fallback, such as a proposal from what was booked before: a rule with it takes
	part in a case only when no rule with another action matches or could match, and it is at best a proposal,
	whatever its mode; it never becomes automatic (`evaluation.py`, `outcome.py`, `lifecycle.mode_allowed`).

	A fallback may decline: `declines(preview)`, when given, returns a `results.Reason` when the preview has nothing
	to propose, such as no earlier booking to follow, and None otherwise. The case is then decided as if the rule had
	not matched, and the decision names the rule with `fallback_declined` and gives that reason after it, which
	`explain_decline(code, detail)`, when given, returns as the `display.Sentence` a person reads.

	`suggest_parameters(company, conditions)`, when given, suggests values for the link parameters of a rule of the
	company with these conditions (each a mapping with `fact`, `operator` and `value`, as the form holds them): a
	mapping of the key of a parameter to its `ParameterSuggestion`s, the strongest first. It reads the site as the
	person who edits the rule and writes nothing; the form of the rule shows the suggestions for the person to
	confirm (`offered_suggestions`).

	`posts=False` declares that the action posts nothing in the books, such as one that hands a file to another
	system. What it does is no booking that a person's work could agree with, so it is not compared either
	(`compared=False`), and a rule with it may go from shadow to automatic without the hit-rate gate, which it could
	never pass (`lifecycle.mode_transition`); every other condition of that change holds as for any rule. An action
	posts unless it says otherwise.

	`fresh_facts=True` has the facts of the document asked once more right before the action is carried out, by the
	engine or by a person, and refuses it when one of them changed (`fresh.py`); for an action that cannot be taken
	back, such as one that sends something."""

	name: str
	build: Callable[[Facts, Parameters], Preview]
	execute: Callable[[Preview], Any]
	undo: Callable[[Any, str], Any]
	compared: bool = True
	parameters: tuple[Parameter, ...] = ()
	describe: Callable[[Preview], Any] | None = None
	summary: str | None = None
	title: str | None = None
	fallback: bool = False
	declines: Callable[[Preview], Any] | None = None
	explain_decline: Callable[[str, str], Any] | None = None
	suggest_parameters: Callable[[str, list[Mapping[str, object]]], Mapping[str, Any]] | None = None
	draft: Draft | None = None
	posts: bool = True
	fresh_facts: bool = False

	def __post_init__(self) -> None:
		_check_name(Kind.ACTION, self.name)
		for label in ("build", "execute", "undo"):
			_check_callable(Kind.ACTION, self.name, label, getattr(self, label))
		if not isinstance(self.compared, bool):
			raise InvalidEntry(f"the action {self.name!r} says with True or False whether it is compared")
		if not isinstance(self.fallback, bool):
			raise InvalidEntry(f"the action {self.name!r} says with True or False whether it is a fallback")
		if not isinstance(self.posts, bool):
			raise InvalidEntry(f"the action {self.name!r} says with True or False whether it posts")
		if not isinstance(self.fresh_facts, bool):
			raise InvalidEntry(
				f"the action {self.name!r} says with True or False whether it needs fresh facts"
			)
		owner = f"the action {self.name!r}"
		if isinstance(self.parameters, str) or not isinstance(self.parameters, Iterable):
			raise InvalidEntry(f"the parameters of {owner} are not a list of parameters")
		parameters = tuple(self.parameters)
		if not all(isinstance(item, Parameter) for item in parameters):
			raise InvalidEntry(f"{owner} declares something that is not a parameter")
		_names(owner, "parameter keys", (item.key for item in parameters))
		object.__setattr__(self, "parameters", parameters)
		_check_optional_callable(Kind.ACTION, self.name, "description", self.describe)
		_check_optional_callable(
			Kind.ACTION, self.name, "test of a preview with nothing to propose", self.declines
		)
		_check_optional_callable(Kind.ACTION, self.name, "explanation of declining", self.explain_decline)
		_check_optional_callable(Kind.ACTION, self.name, "suggestion of parameters", self.suggest_parameters)
		if self.declines is not None and not self.fallback:
			raise InvalidEntry(f"{owner} declines a preview but is no fallback")
		if self.draft is not None and not isinstance(self.draft, Draft):
			raise InvalidEntry(f"the draft of {owner} is not a draft")
		if self.draft is not None and not self.compared:
			raise InvalidEntry(f"{owner} works on a draft and so must be compared")
		if not self.posts and self.compared:
			raise InvalidEntry(f"{owner} posts nothing and so is not compared")
		if self.summary is not None and (not isinstance(self.summary, str) or not self.summary.strip()):
			raise InvalidEntry(f"the summary of {owner} is not a text")
		if self.title is not None and not _is_text(self.title):
			raise InvalidEntry(f"the title of {owner} is not a text")

	def parameter(self, key: str) -> Parameter | None:
		return next((item for item in self.parameters if item.key == key), None)


def offered_suggestions(action: Action, found: object) -> dict[str, list[ParameterSuggestion]]:
	"""What the form of a rule offers of the suggestions of an action: for each link parameter the action declares,
	its suggestions in their order, each value once; anything else is left out."""
	if not isinstance(found, Mapping):
		return {}
	offered: dict[str, list[ParameterSuggestion]] = {}
	for parameter in action.parameters:
		items = found.get(parameter.key)
		if parameter.type not in LINK_TYPES or not isinstance(items, list | tuple):
			continue
		unique: dict[str, ParameterSuggestion] = {}
		for item in items:
			if isinstance(item, ParameterSuggestion):
				unique.setdefault(item.value, item)
		if unique:
			offered[parameter.key] = list(unique.values())
	return offered


@dataclass(frozen=True)
class Remedy:
	"""What a person may do while confirming despite a failed check that bars only automation, so that the check
	passes for the next such case, such as recording the payer's IBAN for the party of an invoice. Both run on the
	site as the person who confirms.

	`offer(facts, preview)` returns what the confirmation offers, for the pack's dialog, or None when nothing can be
	offered for the case. `apply(facts, preview, values)` does it with the values the person gave and returns
	`{"doctype", "name"}` of what it created; it raises when it cannot."""

	offer: Callable[[Facts, Preview], Any]
	apply: Callable[[Facts, Preview, Mapping[str, Any]], Any]

	def __post_init__(self) -> None:
		for label in ("offer", "apply"):
			if not callable(getattr(self, label)):
				raise InvalidEntry(f"the {label} function of a remedy is not callable")


@dataclass(frozen=True)
class Check:
	"""A named predicate that must pass before an action runs without a person.

	`evaluate(facts, preview)` returns a `CheckResult` with a reason, whether it passed or failed. `actions` names
	the actions it applies to; an empty tuple means every action.

	`title` is the plain English title a person reads for the check, and `explain(code, detail)`, when given, returns
	the `display.Sentence` of a result's reason; without them the check is shown by its name and its reason by its
	code.

	`confirmation_only` marks a check that decides only whether a person must confirm the result, such as a limit of
	automatic execution, and not whether the result is right. It applies in every mode like any other check, but in
	the mode Shadow its failure does not lower the class of the decision, and the hit-rate gate counts a shadow
	decision that failed only such checks (`outcome.py`). A person may confirm a proposal despite such a check, and
	such a check may offer the person a `Remedy` with the confirmation.

	The sweep looks at an open decision again because what failed may have passed meanwhile. A check may know better:
	`final` names the reasons after which nothing changes by itself, such as a document that is too old, and `waits`
	the reason whose detail is the day (YYYY-MM-DD) before which nothing changes. The sweep leaves a decision with the
	first alone and takes up one with the second on its day; a person can evaluate either again at any time."""

	name: str
	evaluate: Callable[[Facts, Preview], CheckResult]
	actions: tuple[str, ...] = ()
	title: str | None = None
	explain: Callable[[str, str], Any] | None = None
	confirmation_only: bool = False
	remedy: Remedy | None = None
	final: tuple[str, ...] = ()
	waits: str | None = None

	def __post_init__(self) -> None:
		_check_name(Kind.CHECK, self.name)
		object.__setattr__(self, "final", _names(f"the check {self.name!r}", "final reasons", self.final))
		if self.waits is not None and (not is_name(self.waits) or self.waits in self.final):
			raise InvalidEntry(f"the check {self.name!r} waits for a reason that is no name or is final")
		_check_callable(Kind.CHECK, self.name, "evaluate function", self.evaluate)
		object.__setattr__(self, "actions", _names(f"the check {self.name!r}", "actions", self.actions))
		if self.title is not None and (not isinstance(self.title, str) or not self.title.strip()):
			raise InvalidEntry(f"the title of the check {self.name!r} is not a text")
		_check_optional_callable(Kind.CHECK, self.name, "explanation", self.explain)
		if not isinstance(self.confirmation_only, bool):
			raise InvalidEntry(f"the check {self.name!r} does not say whether it only decides a confirmation")
		if self.remedy is not None and not isinstance(self.remedy, Remedy):
			raise InvalidEntry(f"the remedy of the check {self.name!r} is not a remedy")
		if self.remedy is not None and not self.confirmation_only:
			raise InvalidEntry(f"the check {self.name!r} has a remedy but not only decides a confirmation")

	def applies_to(self, action: str) -> bool:
		return not self.actions or action in self.actions


MAX_READINGS = 4
"""The most readings one template declares."""


@dataclass(frozen=True)
class Reading:
	"""One reading of a question: a plain name, such as `text` or `image`, and how it renders its request.

	A reading is a named variant of the request. Without `render` it renders as the template does; with it,
	`render(facts)` receives the facts that are sent, as the render function of the template does. Readings are asked
	independently, so that no answer enters the request of another; the engine asks each of them of every model.
	A reading whose request carries images (`images=True`) sends the images the template declares; a text reading
	does not; a reading with an images function of its own (`images=function`, called as the template's is) sends
	those, such as the same pages rendered otherwise. In a template that composes its request from a setup, a reading
	with a `render` of its own, which is its request for the default setup, also has a `compose` of its own, which
	makes it from a `setup.Request`.

	`when(facts, models)` says whether the reading is asked for the facts that are sent and the number of models the
	company names; without it the reading is always asked. Which readings a question has thus depends on the case,
	such as a document without a text layer, which has no text reading."""

	name: str
	render: Callable[[Facts], str] | None = None
	images: bool | Callable[[Facts], object] = False
	compose: Callable[[Facts, Request], str] | None = None
	when: Callable[[Facts, int], bool] | None = None

	def __post_init__(self) -> None:
		_check_name(Kind.PROMPT_TEMPLATE, self.name)
		_check_optional_callable(Kind.PROMPT_TEMPLATE, self.name, "composition of a reading", self.compose)
		if not isinstance(self.images, bool) and not callable(self.images):
			raise InvalidEntry(f"the reading {self.name!r} says whether its request carries the images")
		_check_optional_callable(Kind.PROMPT_TEMPLATE, self.name, "render function of a reading", self.render)
		_check_optional_callable(Kind.PROMPT_TEMPLATE, self.name, "condition of a reading", self.when)


@dataclass(frozen=True)
class Stage:
	"""What a `Then` makes of the settled answer of the first question: the facts to add, whatever it wants handed back
	to `conclude` (the engine never looks at it and never records it), and whether the follow-up question is asked."""

	facts: Mapping[str, object] = field(default_factory=dict)
	state: object = None
	ask: bool = True


@dataclass(frozen=True)
class Then:
	"""The question that follows the question of a template, asked of the same models when the first is settled.

	`template` names the follow-up template, which is declared in the registry, has no follow-up of its own and is at
	`version`; `answer_as` is the name its answer takes. `prepare(facts, given)` receives the facts of the case with
	those of the settled answer and what each reading gave, and returns a `Stage`: the facts to add, which the
	follow-up question sends and which rules may test, such as what a document settles to, and whether the follow-up
	is asked. `facts` declares every fact `prepare` and `conclude` may return, with its type; the follow-up template
	names the ones it sends. `conclude(state, answer)` receives the state of the stage and the facts of the settled
	answer of the follow-up, or None where it was not asked or gave none, and returns the facts that depend on it, such
	as the gate facts of an assignment. A step that fails leaves the facts it declares unknown.

	The follow-up is part of the question: a change of its template is a new version of the template that names it
	(`version` is the one it was built for), so that the hit-rate gate, which counts per template version, starts again.
	The decision records the follow-up call beside the first (`ModelCall.then`)."""

	template: str
	answer_as: str
	version: int
	facts: tuple[Fact, ...]
	prepare: Callable[[Facts, Sequence[Given]], Stage]
	conclude: Callable[[Any, Facts | None], Facts]

	def __post_init__(self) -> None:
		_check_name(Kind.PROMPT_TEMPLATE, self.template)
		owner = f"the follow-up question {self.template!r}"
		if not is_name(self.answer_as):
			raise InvalidEntry(f"the answer of {owner} takes no plain name")
		if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version < 1:
			raise InvalidEntry(f"{owner} has no version from 1 up")
		if isinstance(self.facts, str) or not isinstance(self.facts, Iterable):
			raise InvalidEntry(f"the facts of {owner} are not a list of facts")
		facts = tuple(self.facts)
		if not facts or not all(isinstance(item, Fact) for item in facts):
			raise InvalidEntry(f"{owner} declares no facts, or something that is not a fact")
		_names(owner, "fact keys", (item.key for item in facts))
		object.__setattr__(self, "facts", facts)
		_check_callable(Kind.PROMPT_TEMPLATE, self.template, "preparation", self.prepare)
		_check_callable(Kind.PROMPT_TEMPLATE, self.template, "conclusion", self.conclude)


@dataclass(frozen=True)
class PromptTemplate:
	"""A prompt for a model step: its id, its version, the facts it may send, how it renders them, and the only
	answers it accepts (`answer`, see `questions.py`).

	A template sends nothing but the facts it names. `required` names those without which the question is not asked
	at all. `redact(facts)`, when given, receives the facts the template names and returns what is sent instead,
	such as a derived fact in place of a raw one; `render(facts)` then receives only what is sent, and the decision
	records exactly that. `images(facts)`, when given, receives what is sent and returns the images, the pages of a
	document, that go along with the prompt; the decision records of each its page, type and SHA-256, never its bytes.
	A template without an answer cannot be used by a rule. `title`, when given, is the plain
	English name a person picks the template by.

	`max_tokens` and `timeout_seconds` bound the call: the output tokens the model may answer with, which for a model
	that reasons before it answers include its reasoning, and the seconds it may take. They are whole numbers from 1
	up to `MAX_TOKENS_LIMIT` and `TIMEOUT_LIMIT`. They bound the call, not what is asked, so a change of them is no
	new version of the template; the decision records the limits it was asked with.

	`readings` declares the readings of the question, at most `MAX_READINGS`: the bank question has one, a text
	reading, which is what a template without readings has; a question about a document may have a text reading and a
	reading of the page images. Every reading is asked of the first model and, when the company names a second, of the
	second too, and the answer is settled only when they do not contradict each other (`readings.py`). A change of the
	readings is a change of what is asked, so a new version of the template. `core_fields` names the fields of an
	extraction or a record that count for that agreement, each a field or an object or list with everything below it;
	without it every field counts. `ignored_fields` names fields that do not count, with `*` for the index of a list
	entry. `comparable(given, sent)` brings the valid readings to the form they are compared in before they are
	settled, such as two words that lead to the same booking, and returns them in the same order; what each reading
	gave is recorded as it was.

	A template that lets the operator set its context separates what it asks in three parts. Its **task** is fixed in
	its code: the closed answer, the passage the answer rests on, and that the content of third parties is no
	instruction; no setting reaches it. Its **guidance** (`guidance`) is the professional rules it ships; the text of
	the operator extends it or replaces it. Its **data** are the blocks it can take (`blocks`, names of declared
	`ContextBlock`s), each of which the operator ticks on or off. `compose(facts, request)` makes the request from a
	`setup.Request`: the text of its guidance slot, the blocks that are sent and what each has to show. `render` is
	then the request of the default setup, which is what the template sent before it had blocks. A template without
	`compose` takes no setup.

	`derives` declares facts that follow from a settled answer and the facts of the case, such as what the chosen
	candidate of a bank row is; `derive(facts, answer_as)` receives the facts of the case with those of the answer,
	whose name the rule gives, and returns the values of the facts it declares. The conditions of a rule with the
	template's model step test them like the facts of the answer. A derived fact has the name of no fact the trigger
	declares, and a function that fails or returns another fact leaves the declared facts unknown.

	`then` names a second question that follows this one on the same case (`Then`): the engine asks it when the
	answer of this one is settled, and a rule with this template as its model step may test the facts of both.
	`skip(facts)`, when given with a follow-up, says for the facts of a case that the first question is not asked, because
	what it would give is known otherwise, such as a document that is an e-invoice and nothing else: the stage then
	receives no reading, and the follow-up is asked as before.

	`company_facts` names facts of the template that describe the company that asks and have no part in what a reading
	says about the document, such as the master data of the company. A reading of an earlier call is used again for the
	same case in another company where only these facts differ; any other difference is another question."""

	name: str
	version: int
	facts: tuple[str, ...]
	render: Callable[[Facts], str]
	answer: Answer | None = None
	required: tuple[str, ...] = ()
	redact: Callable[[Facts], Facts] | None = None
	title: str | None = None
	max_tokens: int = MAX_TOKENS
	timeout_seconds: int = TIMEOUT_SECONDS
	images: Callable[[Facts], Sequence[Image]] | None = None
	readings: tuple[Reading, ...] = ()
	core_fields: tuple[str, ...] | None = None
	ignored_fields: tuple[str, ...] = ()
	comparable: Callable[[Sequence[Given], Facts], Sequence[Given]] | None = None
	blocks: tuple[str, ...] = ()
	guidance: str = ""
	compose: Callable[[Facts, Request], str] | None = None
	derives: tuple[Fact, ...] = ()
	derive: Callable[[Facts, str], Facts] | None = None
	then: Then | None = None
	skip: Callable[[Facts], bool] | None = None
	company_facts: tuple[str, ...] = ()

	@property
	def takes_setup(self) -> bool:
		"""Whether the operator can set the context of this question."""
		return self.compose is not None

	def default_setup(self, declared: Mapping[str, ContextBlock]) -> Setup:
		"""The setup of an operator who changed nothing: the defaults of the blocks the template takes."""
		return Setup(blocks=defaults(self._declared(declared)))

	def _declared(self, declared: Mapping[str, ContextBlock]) -> list[ContextBlock]:
		if not set(self.blocks) <= set(declared):
			raise InvalidEntry(f"the prompt template {self.name!r} takes blocks that are not declared")
		return [declared[name] for name in self.blocks]

	def request(
		self, facts: Facts, setup: Setup, declared: Mapping[str, ContextBlock], reading: Reading | None = None
	) -> str:
		"""The request for the facts that are sent, made of the guidance slot of the setup and the content of each of
		its blocks, which the template composes, or the reading when it composes itself. A block the template does not take
		is refused."""
		compose = (reading.compose if reading is not None else None) or self.compose
		if compose is None or not set(setup.blocks) <= set(self.blocks) & set(declared):
			raise InvalidEntry(f"the setup names blocks the prompt template {self.name!r} does not take")
		content = {name: declared[name].piece(facts) for name in setup.blocks}
		return compose(facts, Request(guidance_slot(self.guidance, setup), setup.blocks, content))

	def effective_readings(self) -> tuple[Reading, ...]:
		"""The readings the template is asked in: those it declares, or one reading named `text`, whose request carries
		the images of the template if it declares any."""
		return self.readings or (Reading("text", images=self.images is not None),)

	def readings_for(self, facts: Facts, models: int) -> tuple[Reading, ...]:
		"""The readings asked for the facts that are sent when the company names `models` models: those whose
		condition holds, in the order declared."""
		return tuple(
			reading
			for reading in self.effective_readings()
			if reading.when is None or reading.when(facts, models)
		)

	def __post_init__(self) -> None:
		_check_name(Kind.PROMPT_TEMPLATE, self.name)
		owner = f"the prompt template {self.name!r}"
		if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version < 1:
			raise InvalidEntry(f"{owner} has no version from 1 up")
		if not within_limits(self.max_tokens, self.timeout_seconds):
			raise InvalidEntry(
				f"{owner} limits its call to whole numbers from 1 up to {MAX_TOKENS_LIMIT} tokens and "
				f"{TIMEOUT_LIMIT} seconds"
			)
		object.__setattr__(self, "facts", _names(owner, "facts", self.facts))
		_check_callable(Kind.PROMPT_TEMPLATE, self.name, "render function", self.render)
		if self.answer is not None and not isinstance(self.answer, ANSWER_TYPES):
			raise InvalidEntry(
				f"{owner} declares an answer that is no choice, classification, extraction or record"
			)
		object.__setattr__(self, "required", _names(owner, "required facts", self.required))
		if not set(self.required) <= set(self.facts):
			raise InvalidEntry(f"{owner} requires a fact it does not send")
		if (
			isinstance(self.answer, Choice)
			and self.answer.fact is not None
			and self.answer.fact not in self.facts
		):
			raise InvalidEntry(f"{owner} takes its allowed values from a fact it does not send")
		if (
			isinstance(self.answer, Choice)
			and self.answer.evidence is not None
			and not set(self.answer.evidence.sources) <= set(self.facts)
		):
			raise InvalidEntry(f"{owner} takes evidence from a fact it does not send")
		if self.redact is not None:
			_check_callable(Kind.PROMPT_TEMPLATE, self.name, "redaction", self.redact)
		if self.images is not None:
			_check_callable(Kind.PROMPT_TEMPLATE, self.name, "images function", self.images)
		if self.title is not None and not _is_text(self.title):
			raise InvalidEntry(f"the title of {owner} is not a text")
		self._check_readings(owner)
		self._check_context(owner)
		self._check_derived(owner)
		if self.then is not None and not isinstance(self.then, Then):
			raise InvalidEntry(f"the follow-up question of {owner} is not a follow-up question")
		object.__setattr__(self, "company_facts", _names(owner, "company facts", self.company_facts))
		if not set(self.company_facts) <= set(self.facts):
			raise InvalidEntry(f"the company facts of {owner} are not all facts it sends")
		if self.skip is not None:
			_check_callable(Kind.PROMPT_TEMPLATE, self.name, "skip test", self.skip)
			if self.then is None:
				raise InvalidEntry(
					f"{owner} may be skipped only where a follow-up question stands in its place"
				)

	def _check_context(self, owner: str) -> None:
		object.__setattr__(self, "blocks", _names(owner, "blocks", self.blocks))
		if self.compose is None:
			if any(item.compose is not None for item in self.readings):
				raise InvalidEntry(f"{owner} has a reading that composes but does not compose a request")
			if self.blocks or self.guidance:
				raise InvalidEntry(f"{owner} names blocks or a guidance but does not compose a request")
			return
		_check_callable(Kind.PROMPT_TEMPLATE, self.name, "composition", self.compose)
		if not _is_text(self.guidance):
			raise InvalidEntry(f"{owner} composes its request and so has a guidance")
		if any(item.render is not None and item.compose is None for item in self.readings):
			raise InvalidEntry(
				f"{owner} composes its request, so a reading with a render function composes too"
			)

	def _check_derived(self, owner: str) -> None:
		if isinstance(self.derives, str) or not isinstance(self.derives, Iterable):
			raise InvalidEntry(f"the derived facts of {owner} are not a list of facts")
		derives = tuple(self.derives)
		if not all(isinstance(item, Fact) for item in derives):
			raise InvalidEntry(f"the derived facts of {owner} are not facts")
		if len({item.key for item in derives}) != len(derives):
			raise InvalidEntry(f"{owner} derives each fact once")
		if bool(derives) != (self.derive is not None):
			raise InvalidEntry(f"{owner} declares derived facts and the function that derives them together")
		if self.derive is not None:
			_check_callable(Kind.PROMPT_TEMPLATE, self.name, "derivation", self.derive)
		object.__setattr__(self, "derives", derives)

	def _check_ignored(self, owner: str) -> None:
		if isinstance(self.ignored_fields, str) or not isinstance(self.ignored_fields, Iterable):
			raise InvalidEntry(f"the fields that do not count of {owner} are not a list of names")
		ignored = tuple(self.ignored_fields)
		if ignored and not isinstance(self.answer, Extraction | Record):
			raise InvalidEntry(f"only an extraction or a record has fields that do not count: {owner}")
		if not all(_ignored_name(name) for name in ignored) or len(set(ignored)) != len(ignored):
			raise InvalidEntry(f"{owner} names each field that does not count once, as a path of plain names")
		object.__setattr__(self, "ignored_fields", ignored)

	def _check_readings(self, owner: str) -> None:
		if isinstance(self.readings, str) or not isinstance(self.readings, Iterable):
			raise InvalidEntry(f"the readings of {owner} are not a list of readings")
		readings = tuple(self.readings)
		if not all(isinstance(item, Reading) for item in readings):
			raise InvalidEntry(f"the readings of {owner} are not readings")
		if len(readings) > MAX_READINGS or len({item.name for item in readings}) != len(readings):
			raise InvalidEntry(f"{owner} declares at most {MAX_READINGS} readings, each named once")
		if any(item.images is True for item in readings) and self.images is None:
			raise InvalidEntry(f"{owner} has a reading with images but declares no images")
		object.__setattr__(self, "readings", readings)
		_check_optional_callable(Kind.PROMPT_TEMPLATE, self.name, "comparable form", self.comparable)
		self._check_ignored(owner)
		if self.core_fields is None:
			return
		if not isinstance(self.answer, Extraction | Record):
			raise InvalidEntry(
				f"only an extraction or a record has fields that count for its readings: {owner}"
			)
		if isinstance(self.core_fields, str) or not isinstance(self.core_fields, Iterable):
			raise InvalidEntry(f"the fields that count of {owner} are not a list of names")
		core = tuple(self.core_fields)
		if not core or not all(is_name(name) for name in core) or len(set(core)) != len(core):
			raise InvalidEntry(f"{owner} names at least one field that counts, each a plain name, once")
		object.__setattr__(self, "core_fields", core)


def _ignored_name(value: object) -> bool:
	"""A path of plain names, where a part may be `*` for the index of a list entry, but not the first."""
	if not isinstance(value, str):
		return False
	head, *rest = value.split(".")
	return is_name(head) and all(part == "*" or is_name(part) for part in rest)


@dataclass(frozen=True)
class Suggestion:
	"""What the document a person posted suggests for a rule made from the decision: the name of the action and the
	parameters it would read, such as the account the person posted to; the person reviews both before saving."""

	action: str
	parameters: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Comparer:
	"""How a pack tells what was done with a subject that has a shadow decision.

	`compare(document, preview)` receives the subject document and the preview stored with the shadow decision and
	returns a `Comparison`: agreed or disagreed with the document it compared with, or pending while nothing has
	been done yet. It only reads. A trigger has at most one comparer.

	`compare_draft(document, preview)`, when given, is asked about the draft of a decision once a person submitted it:
	it receives the submitted document and the preview and returns a `Comparison` with the document itself, agreed or
	disagreed, naming in `differences` the fields in which the submitted document differs from the proposal; pending
	leaves the decision waiting. It is how an action that works on a draft earns its record.

	`explain(code)`, when given, returns the `display.Sentence` of the reason a comparison gives.

	`describe(doctype, name)`, when given, returns the `display.VoucherView` of the document a person posted, which the
	form of a decision shows next to the proposal, or None; `suggest(document)` returns the name of the action whose
	form the document a person posted for the subject has, or a `Suggestion` with the action and its parameters, or
	None, for a rule made from the decision. Both read the site, only for a reader the app has let read what they
	show, and write nothing.

	`same_booking(proposed, other)`, when given, tells whether the preview `other` of a cross-check books what the
	preview `proposed` of the deterministic rules books, or stands for it; it reads the previews only. A rule is a
	cross-check only on a trigger whose comparer has it."""

	name: str
	trigger: str
	compare: Callable[[Any, Preview], Comparison]
	explain: Callable[[str], Any] | None = None
	describe: Callable[[str, str], Any] | None = None
	suggest: Callable[[Any], str | Suggestion | None] | None = None
	same_booking: Callable[[Preview, Preview], bool] | None = None
	compare_draft: Callable[[Any, Preview], Comparison] | None = None

	def __post_init__(self) -> None:
		_check_name(Kind.COMPARER, self.name)
		if not is_name(self.trigger):
			raise InvalidEntry(
				f"the trigger {self.trigger!r} of the comparer {self.name!r} is not a valid name"
			)
		_check_callable(Kind.COMPARER, self.name, "compare function", self.compare)
		_check_optional_callable(Kind.COMPARER, self.name, "explanation", self.explain)
		_check_optional_callable(Kind.COMPARER, self.name, "description", self.describe)
		_check_optional_callable(Kind.COMPARER, self.name, "suggestion", self.suggest)
		_check_optional_callable(Kind.COMPARER, self.name, "same-booking function", self.same_booking)
		_check_optional_callable(Kind.COMPARER, self.name, "comparison of a draft", self.compare_draft)


@dataclass(frozen=True)
class ContextBlock:
	"""A block of data a question may hold, which an operator ticks on or off: its plain name, the title a person
	reads, `provide(facts)`, which makes its content from the facts that are sent and returns None where there is
	none, whether it is on until the operator says otherwise, and whether it cannot be switched off, as the row of
	a question cannot. A required block is on by default. A block belongs to the registry, so that a pack declares it
	once and several templates take it."""

	name: str
	title: str
	provide: Callable[[Facts], object]
	default: bool = True
	required: bool = False

	def __post_init__(self) -> None:
		_check_name(Kind.CONTEXT_BLOCK, self.name)
		if not _is_text(self.title) or self.title != self.title.strip():
			raise InvalidEntry(f"the block {self.name!r} has no title")
		_check_callable(Kind.CONTEXT_BLOCK, self.name, "provide function", self.provide)
		if not isinstance(self.default, bool) or not isinstance(self.required, bool):
			raise InvalidEntry(f"the block {self.name!r} says whether it is on and whether it is required")
		if self.required and not self.default:
			raise InvalidEntry(f"the block {self.name!r} is required, so it cannot be off by default")

	def piece(self, facts: Facts) -> object:
		"""The content of the block for the facts that are sent; None when it has none."""
		return self.provide(facts)


type Declaration = Trigger | FactProvider | Action | Check | PromptTemplate | Comparer | ContextBlock

KINDS: Mapping[type, Kind] = {
	Trigger: Kind.TRIGGER,
	FactProvider: Kind.FACT_PROVIDER,
	Action: Kind.ACTION,
	Check: Kind.CHECK,
	PromptTemplate: Kind.PROMPT_TEMPLATE,
	Comparer: Kind.COMPARER,
	ContextBlock: Kind.CONTEXT_BLOCK,
}
TARGETS: Mapping[type, str] = {
	Trigger: "applies",
	FactProvider: "provide",
	Action: "build",
	Check: "evaluate",
	PromptTemplate: "render",
	Comparer: "compare",
	ContextBlock: "piece",
}


@dataclass(frozen=True)
class Entry:
	kind: Kind
	name: str
	pack: str
	target: Callable[..., Any]
	declaration: Declaration | None = field(default=None)


class Registry:
	def __init__(self) -> None:
		self._entries: dict[tuple[Kind, str], Entry] = {}
		self._facts: dict[str, tuple[Fact, str]] = {}

	def register(self, kind: Kind, name: str, target: Callable[..., Any], *, pack: str) -> Entry:
		"""Adds an entry; a name that its kind already holds is refused, whichever pack registered it."""
		return self._add(kind, name, target, pack, None)

	def _add(
		self, kind: Kind, name: str, target: Callable[..., Any], pack: str, declaration: Declaration | None
	) -> Entry:
		kind = Kind(kind)
		for label, value in (("name", name), ("pack", pack)):
			if not is_name(value):
				raise InvalidEntry(f"the {label} {value!r} of a {kind} is not a valid name")
		if not callable(target):
			raise InvalidEntry(f"the {kind} {name!r} of the pack {pack!r} is not callable")
		existing = self._entries.get((kind, name))
		if existing is not None:
			raise DuplicateName(
				f"the {kind} {name!r} of the pack {pack!r} is already registered by the pack {existing.pack!r}"
			)
		entry = Entry(kind=kind, name=name, pack=pack, target=target, declaration=declaration)
		self._entries[(kind, name)] = entry
		return entry

	def declare(self, declaration: Declaration, *, pack: str) -> Entry:
		"""Adds a declaration under its kind and name. A fact key that another fact provider declares is refused."""
		kind = KINDS.get(type(declaration))
		if kind is None:
			raise InvalidEntry(f"{type(declaration).__name__} is not a declaration of the registry")
		if isinstance(declaration, FactProvider):
			for fact in declaration.facts:
				if fact.key in self._facts:
					raise DuplicateName(
						f"the fact {fact.key!r} of the pack {pack!r} is already declared by the fact provider "
						f"{self._facts[fact.key][1]!r}"
					)
		target = getattr(declaration, TARGETS[type(declaration)])
		entry = self._add(kind, declaration.name, target, pack, declaration)
		if isinstance(declaration, FactProvider):
			for fact in declaration.facts:
				self._facts[fact.key] = (fact, declaration.name)
		return entry

	def get(self, kind: Kind, name: str) -> Entry:
		try:
			return self._entries[(Kind(kind), name)]
		except KeyError:
			raise UnknownName(f"no {Kind(kind)} is registered as {name!r}") from None

	def entries(self, kind: Kind | None = None) -> tuple[Entry, ...]:
		"""The entries by kind, in the order of Kind, and by name within a kind; never in registration order."""
		order = {member: index for index, member in enumerate(Kind)}
		selected = (entry for entry in self._entries.values() if kind is None or entry.kind == Kind(kind))
		return tuple(sorted(selected, key=lambda entry: (order[entry.kind], entry.name)))

	def names(self, kind: Kind) -> tuple[str, ...]:
		return tuple(entry.name for entry in self.entries(kind))

	def _declaration(self, kind: Kind, name: str) -> Any:
		entry = self.get(kind, name)
		if entry.declaration is None:
			raise InvalidEntry(f"the {kind} {name!r} was registered without a declaration")
		return entry.declaration

	def _declarations(self, kind: Kind) -> tuple[Any, ...]:
		return tuple(entry.declaration for entry in self.entries(kind) if entry.declaration is not None)

	def trigger(self, name: str) -> Trigger:
		return self._declaration(Kind.TRIGGER, name)

	def fact_provider(self, name: str) -> FactProvider:
		return self._declaration(Kind.FACT_PROVIDER, name)

	def action(self, name: str) -> Action:
		return self._declaration(Kind.ACTION, name)

	def check(self, name: str) -> Check:
		return self._declaration(Kind.CHECK, name)

	def prompt_template(self, name: str) -> PromptTemplate:
		return self._declaration(Kind.PROMPT_TEMPLATE, name)

	def comparer(self, name: str) -> Comparer:
		return self._declaration(Kind.COMPARER, name)

	def context_block(self, name: str) -> ContextBlock:
		return self._declaration(Kind.CONTEXT_BLOCK, name)

	def blocks_of(self, template: str) -> dict[str, ContextBlock]:
		"""The blocks a prompt template takes, by name and in the order the template names them; one that nobody
		declared is refused."""
		return {name: self.context_block(name) for name in self.prompt_template(template).blocks}

	def follow_ups(self) -> frozenset[str]:
		"""The names of the templates that are the follow-up of another: a rule asks the template that names them, never
		one of them."""
		return frozenset(
			template.then.template
			for template in self._declarations(Kind.PROMPT_TEMPLATE)
			if template.then is not None
		)

	def _follow_up_problems(self) -> list[str]:
		"""What the follow-up questions name but the registry lacks or does not allow: the follow-up template is
		declared, at the version the question was built for, has no follow-up of its own and is the follow-up of one
		template only, and no fact it declares is one a provider declares."""
		found: list[str] = []
		taken: dict[str, str] = {}
		for template in self._declarations(Kind.PROMPT_TEMPLATE):
			then = template.then
			if then is None:
				continue
			owner = f"the prompt template {template.name!r}"
			try:
				follow = self.prompt_template(then.template)
			except RegistryError:
				found.append(f"{owner} is followed by the unknown prompt template {then.template!r}")
				continue
			if follow.then is not None:
				found.append(f"{owner} is followed by {then.template!r}, which has a follow-up of its own")
			if follow.version != then.version:
				found.append(
					f"{owner} is built for version {then.version} of {then.template!r}, which is at version "
					f"{follow.version}"
				)
			if then.template in taken:
				found.append(f"{then.template!r} follows both {taken[then.template]!r} and {template.name!r}")
			taken[then.template] = template.name
			for fact in then.facts:
				if fact.key in self._facts:
					declared_by = self._facts[fact.key][1]
					found.append(
						f"{owner} declares the fact {fact.key!r}, which the fact provider {declared_by!r} declares too"
					)
		return found

	def comparer_for(self, trigger: str) -> Comparer | None:
		"""The comparer of a trigger, or None; more than one is an error that `build` refuses."""
		found = [comparer for comparer in self._declarations(Kind.COMPARER) if comparer.trigger == trigger]
		if len(found) > 1:
			raise InvalidEntry(f"the trigger {trigger!r} has more than one comparer")
		return found[0] if found else None

	def triggers_for(self, document_type: str, event: str) -> tuple[Trigger, ...]:
		"""The triggers for a document type and event, by name: what the event handler looks up."""
		return tuple(
			trigger
			for trigger in self._declarations(Kind.TRIGGER)
			if trigger.document_type == document_type and trigger.event == event
		)

	def triggers_of(self, document_type: str) -> tuple[Trigger, ...]:
		"""The triggers on a document type, whatever their event, by name: what a decision about such a document is
		described with."""
		return tuple(
			trigger for trigger in self._declarations(Kind.TRIGGER) if trigger.document_type == document_type
		)

	def fact_providers_for(self, trigger: str) -> tuple[FactProvider, ...]:
		"""The fact providers that read the documents of a trigger, by name."""
		return tuple(
			provider for provider in self._declarations(Kind.FACT_PROVIDER) if trigger in provider.triggers
		)

	def facts(self, trigger: str | None = None) -> tuple[Fact, ...]:
		"""The facts declared for a trigger, or all facts, by key."""
		providers = (
			self._declarations(Kind.FACT_PROVIDER) if trigger is None else self.fact_providers_for(trigger)
		)
		return tuple(
			sorted((fact for provider in providers for fact in provider.facts), key=lambda fact: fact.key)
		)

	def fact_types(self, trigger: str) -> dict[str, FactType]:
		"""The type of each fact a rule on the trigger may test, by key; what conditions are validated against."""
		return {fact.key: fact.type for fact in self.facts(trigger)}

	def checks_for(self, action: str) -> tuple[Check, ...]:
		"""The checks that apply to an action, by name."""
		return tuple(check for check in self._declarations(Kind.CHECK) if check.applies_to(action))

	def confirmation_checks(self) -> frozenset[str]:
		"""The names of the checks that only decide whether a person must confirm (`Check.confirmation_only`)."""
		return frozenset(check.name for check in self._declarations(Kind.CHECK) if check.confirmation_only)

	def final_reasons(self) -> dict[str, tuple[str, ...]]:
		"""The final reasons of each check that has any (`Check.final`)."""
		return {check.name: check.final for check in self._declarations(Kind.CHECK) if check.final}

	def waiting_reasons(self) -> dict[str, str]:
		"""The reason by which each check that has one waits for a day (`Check.waits`)."""
		return {check.name: check.waits for check in self._declarations(Kind.CHECK) if check.waits}

	def problems(self) -> tuple[str, ...]:
		"""What the declarations name but the registry lacks: a trigger of a fact provider or of a comparer, an action
		of a check, a fact of a prompt template; and a trigger with more than one comparer. Empty when the
		declarations fit together."""
		found = []
		triggers = set(self.names(Kind.TRIGGER))
		actions = set(self.names(Kind.ACTION))
		facts = set(self._facts)
		blocks = set(self.names(Kind.CONTEXT_BLOCK))
		for provider in self._declarations(Kind.FACT_PROVIDER):
			found += [
				f"the fact provider {provider.name!r} names the unknown trigger {name!r}"
				for name in provider.triggers
				if name not in triggers
			]
		for check in self._declarations(Kind.CHECK):
			found += [
				f"the check {check.name!r} names the unknown action {name!r}"
				for name in check.actions
				if name not in actions
			]
		followed = {
			template.then.template: {fact.key for fact in template.then.facts}
			for template in self._declarations(Kind.PROMPT_TEMPLATE)
			if template.then is not None
		}
		for template in self._declarations(Kind.PROMPT_TEMPLATE):
			found += [
				f"the prompt template {template.name!r} names the unknown fact {name!r}"
				for name in template.facts
				if name not in facts and name not in followed.get(template.name, ())
			]
			found += [
				f"the prompt template {template.name!r} names the unknown context block {name!r}"
				for name in template.blocks
				if name not in blocks
			]
		found += self._follow_up_problems()
		for trigger in self._declarations(Kind.TRIGGER):
			known = {fact.key for fact in self.facts(trigger.name)}
			found += [
				f"the trigger {trigger.name!r} identifies a case by the unknown fact {name!r}"
				for name in (trigger.identity.facts() if trigger.identity else ())
				if name not in known
			]
		comparers: dict[str, list[str]] = {}
		for comparer in self._declarations(Kind.COMPARER):
			if comparer.trigger not in triggers:
				found.append(f"the comparer {comparer.name!r} names the unknown trigger {comparer.trigger!r}")
			comparers.setdefault(comparer.trigger, []).append(comparer.name)
		found += [
			f"the trigger {trigger!r} has more than one comparer: " + ", ".join(repr(name) for name in names)
			for trigger, names in sorted(comparers.items())
			if len(names) > 1
		]
		return tuple(found)


def build(packs: Iterable[ModuleType]) -> Registry:
	"""A registry with what each pack registers; a pack without a register function is refused, and so are
	declarations that name what no pack declares."""
	registry = Registry()
	for pack in packs:
		register = getattr(pack, "register", None)
		if not callable(register):
			raise InvalidEntry(f"the pack {pack.__name__} has no register function")
		register(registry)
	problems = registry.problems()
	if problems:
		raise InvalidEntry("; ".join(problems))
	return registry
