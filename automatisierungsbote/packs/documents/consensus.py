"""The consensus of the readings of a document, pure: from the usable readings, and the e-invoice where the bundle has
one, the settled record of the document, or the reason it is not settled.

How this sits on the engine. The engine settles the answers of one template: `documents.structure` declares a text
reading and a reading of the page images, every one asked of every model, and `core_fields` names what has to agree
(`ENGINE_FIELDS`, the fields whose text the instruction fixes: the closed words, the ISO date and the currency). The
rest of the comparison is this module's, and it calls the engine's own function, `readings.settle`, for it: each
reading is first brought to a canonical form (`canonical`: amounts to the cent without sign, identifiers without
punctuation, units to their group, names without case, accents and punctuation, VAT rows in the order of their
rates), because the engine compares what it is given exactly, and the names of one party that contain one another
are made one. Silence, lists entry by entry and the first non-empty value of the settled answer are then the
engine's, not a copy of it. Where the engine finds a contradiction, so does the consensus, with the same detail.

What the consensus adds is what a booking needs and a single question does not know:

- A reading that fails its checks (`reading_checks`) is not usable. A reading that fails only the checks of its lines
  is used without them. A reading of a document that prints no VAT gives the totals it does not print: the net total
  is the gross total and the VAT total 0, which the consensus names among its `overrides` (`no_vat_printed`).
- Rule A: at least one text reading and one reading of the page images are usable and none contradicts another in
  `CORE_FIELDS`. A document without a text layer is read from its page images twice (`pages` and `pages_again` of
  one model, or `pages` of each of two models): each of these readings counts as a kind of its own, so both must be
  usable and give what one text and one pages reading must give, and the data source is `page_images`. A money or identity value (`STRICT_FIELDS`) that only one kind of reading gives is not confirmed,
  and a value a booking cannot do without (`REQUIRED_FIELDS`) that no reading gives is missing. An amount due or a
  debited account that only one kind gives is left out instead (`DROPPABLE`), and VAT rows that only one kind gives
  are taken where they reproduce the confirmed totals, each with an observation.
- An e-invoice is the data where there is one. What the page says differently is an observation, not an error,
  unless the page readings agree with each other and contradict the e-invoice in the number, the date or the totals
  (`xml_differs_from_page`). A printed direct-debit statement wins over the payment code of the e-invoice. Where the
  page was read only to be compared with the e-invoice (`cross_check`), readings that give no comparison are the
  observation `einvoice_cross_check_not_made`, never a hold.
- The lines are settled by themselves. Where totals and VAT breakdown are settled and the lines are not, the
  document is settled without lines, with the reason of the lines and one line per tax rate (`RateLine`) for a later
  draft that marks it.
- Several documents in one file, and a bundle with an XML that cannot be read, hold the document with their reason.

A representation is no contradiction: the lines are compared by amount and rate, a quantity and a price that give the
same net are one fact however the base quantity is written, and a line that one reading prints and another prints as
a charge in the totals block is the same fact. Nothing of a value is in an observation or a reason."""

import copy
import difflib
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from automatisierungsbote.core.questions import QuestionKind
from automatisierungsbote.core.readings import COMPARISONS, Given, Settlement, settle
from automatisierungsbote.packs.documents import fixed_rules, reading_checks, schema
from automatisierungsbote.packs.documents.reading_checks import Tolerances
from automatisierungsbote.packs.documents.schema import Kind, Leaf, Many

ANSWER_AS = "reading"
"""The name the engine gives the facts of a record answer: `reading.seller.name`, `reading.lines`."""
TEXT, PAGES = "text", "pages"
"""The names of the two readings of the structure template; a second model's reading adds `#2`."""
PAGES_AGAIN = "pages_again"
"""The second reading of the page images of a document without a text layer, of one model."""
PAIR = frozenset({TEXT, PAGES})
"""The kinds of reading a document needs both of: a text reading and a reading of the page images."""

XML_UNREADABLE = "xml_unreadable"
BUNDLE_TOO_LARGE = "bundle_too_large"
SEVERAL_DOCUMENTS = "several_documents_in_file"
XML_DIFFERS = "xml_differs_from_page"
XML_DIFFERS_FROM_TEXT = "xml_differs_from_text"
NO_READING = "no_reading"
READINGS_UNUSABLE = "readings_unusable"
READING_KIND_MISSING = "reading_kind_missing"
READINGS_DISAGREE = "readings_disagree"
CORE_FIELD_WEAK = "core_field_weak"
CORE_FIELD_MISSING = "core_field_missing"
SETTLED_CHECKS_FAILED = "settled_checks_failed"
LINES_MISSING = "lines_missing"
LINES_NOT_CONFIRMED = "lines_not_confirmed"
LINES_DISAGREE = "lines_disagree"
LINES_CHECKS_FAILED = "lines_checks_failed"
NO_RATE_LINES = "no_rate_lines"
REASONS = (
	XML_UNREADABLE,
	BUNDLE_TOO_LARGE,
	SEVERAL_DOCUMENTS,
	XML_DIFFERS,
	XML_DIFFERS_FROM_TEXT,
	NO_READING,
	READINGS_UNUSABLE,
	READING_KIND_MISSING,
	READINGS_DISAGREE,
	CORE_FIELD_WEAK,
	CORE_FIELD_MISSING,
	SETTLED_CHECKS_FAILED,
	LINES_MISSING,
	LINES_NOT_CONFIRMED,
	LINES_DISAGREE,
	LINES_CHECKS_FAILED,
	NO_RATE_LINES,
)
"""The reason codes of a consensus that is held, not settled or settled without lines; part of the public contract."""

PAGE_DIFFERS = "page_differs_from_xml"
MEANS_FROM_STATEMENT = "payment_means_from_statement"
CHARGE_IN_TOTALS = "charge_printed_in_totals"
ACCOUNT_UNCONFIRMED = "account_unconfirmed"
LINES_DROPPED = "reading_lines_dropped"
EMBEDDED_UNUSABLE = "embedded_xml_unusable"
VALUE_DROPPED = "unconfirmed_value_dropped"
ROWS_FROM_ONE_KIND = "vat_rows_from_one_kind"
CROSS_CHECK_NOT_MADE = "einvoice_cross_check_not_made"
"""The page of a document whose e-invoice is the data was read to compare it with the e-invoice, and the readings give
no comparison: the detail is the reason the readings alone would have (`no_reading`, `readings_unusable`,
`reading_kind_missing`, `readings_disagree`)."""
FURTHER_NOT_CONFIRMED = "several_documents_not_confirmed"
"""A reading of a cross-check says the file holds further documents, and the readings do not confirm it: they give no
comparison, or not all of them say so. The detail is the reading."""
SECOND_MODEL_MISSING = "second_model_reading_missing"
"""The second model of the company gave no usable reading of a kind in a cross-check, whose comparison then rests on
the readings there are. The detail names the kinds, and the reason of the engine where there is one."""
OBSERVATIONS = (
	PAGE_DIFFERS,
	MEANS_FROM_STATEMENT,
	CHARGE_IN_TOTALS,
	ACCOUNT_UNCONFIRMED,
	LINES_DROPPED,
	EMBEDDED_UNUSABLE,
	VALUE_DROPPED,
	ROWS_FROM_ONE_KIND,
	CROSS_CHECK_NOT_MADE,
	FURTHER_NOT_CONFIRMED,
	SECOND_MODEL_MISSING,
)
"""What a consensus records without it being an error."""

DIRECT_DEBIT = "direct_debit"
EINVOICE, READINGS = "einvoice", "readings"
PAGE_IMAGES = "page_images"
"""The data source of a document without a text layer, read from its page images alone."""
STATEMENT = "printed_statement"
NO_VAT_PRINTED = "no_vat_printed"
"""Where a total of a document that prints no VAT comes from when it is not printed: the net total is the gross total
and the VAT total is 0."""
FROM_GROSS = "worked_out_from_gross"
"""Where the totals and the VAT row of an invoice of a small amount come from that prints its gross total and its rate
alone (§ 33 UStDV): the VAT is the gross total less the gross total divided by one plus the rate, to the cent, and the
net total is the rest."""
DERIVED = ("totals.total_net", "totals.total_vat", "vat_breakdown")

CORE_FIELDS = (
	"document.type",
	"document.number",
	"document.issue_date",
	"document.currency",
	"document.preceding_invoice_number",
	"seller.name",
	"seller.vat_id",
	"seller.tax_number",
	"buyer.name",
	"buyer.vat_id",
	"addressee.kind",
	"payment.debited_iban",
	"payment.mandate_reference",
	"totals.total_net",
	"totals.total_vat",
	"totals.total_gross",
	"totals.amount_due",
	"vat_breakdown",
)
"""What a booking needs, apart from the lines: type, number, date, currency, the identity of the seller and the buyer,
the totals and the VAT breakdown. A field that is not here (a street, a reference, a note) never unsettles a
document."""
LINE_FIELDS = ("lines",)
VAT_VIEW = ("category", "rate", "taxable_amount", "tax_amount")
LINE_VIEW = ("quantity", "unit_net_price", "line_net_amount", "vat_rate")
"""The values of a VAT row and of a line that are compared; an exemption wording or an item name is no part of it."""
ENGINE_FIELDS = tuple(
	path
	for path in CORE_FIELDS
	if path in schema.LEAVES and schema.LEAVES[path].kind in (Kind.ENUM, Kind.DATE, Kind.CURRENCY)
)
"""What the template asks the engine to settle by itself: the core fields whose text the instruction fixes, so that two
readings that agree write them the same."""
STRICT_FIELDS = (
	"document.number",
	"document.issue_date",
	"seller.id",
	"totals.total_net",
	"totals.total_vat",
	"totals.total_gross",
	"totals.amount_due",
	"payment.debited_iban",
	"addressee.kind",
)
"""Money and identity: a value one reading gives is confirmed only when a text reading and a reading of the page
images give it. `seller.id` is the VAT ID or else the tax number."""
ALTERNATIVES = {"seller.id": ("seller.vat_id", "seller.tax_number")}
"""A value that is known by one of several fields: the VAT ID or else the tax number identifies the seller."""
PLAIN_FIELDS = (
	"document.type",
	"document.currency",
	"document.preceding_invoice_number",
	"seller.name",
	"buyer.name",
	"buyer.vat_id",
	"payment.mandate_reference",
)
"""Other core values: confirmed when two readings give them."""
REQUIRED_FIELDS = (
	"document.number",
	"document.issue_date",
	"totals.total_net",
	"totals.total_gross",
	"seller.name",
)
"""Values at least one reading must give."""
LISTS = ("vat_breakdown",)
"""Core lists: confirmed like a strict value."""
NUMBER = "document.number"
"""The number of an invoice of a small amount (`fixed_rules.small_amount`), which need print none (§ 33 UStDV): where no
reading gives it the document is settled without one, and one only one kind of reading gives is left out like a
`DROPPABLE` value; a check of the draft has a person confirm a document without a number."""
DROPPABLE = ("totals.amount_due", "payment.debited_iban")
"""Strict values nothing that is booked reads: one that only one kind of reading gives is left out of the settled
document with the observation `unconfirmed_value_dropped` instead of holding it."""
ROW_CHECKS = ("vat_sum_eq_total_vat", "vat_base_eq_total_net", "vat_base_x_rate")
"""What VAT rows that only one kind of reading gives must reproduce of the totals both kinds give, to be taken."""
DECIDING_CATEGORIES = (
	fixed_rules.REVERSE_CHARGE_CATEGORY,
	fixed_rules.INTRA_COMMUNITY_CATEGORY,
	fixed_rules.EXPORT_CATEGORY,
)
"""The categories of a VAT row by which the fixed rules decide the tax case; such a row, like one with the wording of an
exemption, is not taken from one kind of reading alone, unless it is the reverse charge the seat of the seller decides
(`_reverse_charge_of_the_seat`)."""
HOLD_FIELDS = (
	"document.number",
	"document.issue_date",
	"totals.total_net",
	"totals.total_vat",
	"totals.total_gross",
)
"""Where the page contradicting the e-invoice holds the document."""
LINE_CHECKS = ("lines_sum_eq_sum_of_line_net", "lines_sum_eq_total_net")
"""The checks that only the lines can make fail."""
NAME_FIELDS = ("seller.name", "buyer.name")
MIN_NAME_CONTAINED = 5
NAME_RATIO = 0.92
CENT = Decimal("0.01")
UNIT_ALIASES = {
	"stk": "C62",
	"stueck": "C62",
	"piece": "C62",
	"pieces": "C62",
	"pc": "C62",
	"pcs": "C62",
	"h87": "C62",
	"ea": "C62",
	"nar": "C62",
	"xpp": "C62",
	"std": "HUR",
	"h": "HUR",
	"hour": "HUR",
	"hours": "HUR",
}
"""Printed words and codes of a unit and the code of the group they belong to."""


class State(StrEnum):
	SETTLED = "settled"
	WITHOUT_LINES = "settled_without_lines"
	HELD = "held"
	NOT_SETTLED = "not_settled"


@dataclass(frozen=True)
class Reason:
	"""Why a document is held, not settled, or settled without its lines: a code of `REASONS` and what it is about
	(fields and readings, never values)."""

	code: str
	detail: str = ""


@dataclass(frozen=True)
class Observation:
	"""Something the consensus saw and did not take for an error: a code of `OBSERVATIONS`, the field it is about
	and the reading, or a short note."""

	code: str
	field: str = ""
	detail: str = ""


@dataclass(frozen=True)
class ReadingNote:
	"""What became of a reading: whether it was usable, why not (the codes of the core checks it failed, and
	`not_checkable.net_plus_vat_eq_gross` where its totals could not be compared), and whether it is used without its
	lines because only they failed."""

	label: str
	usable: bool
	failed: tuple[str, ...] = ()
	lines_dropped: bool = False


@dataclass(frozen=True)
class RateLine:
	"""A line of a draft made from the VAT breakdown, one per tax rate, for a document settled without its lines."""

	category: str
	rate: str
	net: str
	tax: str


@dataclass(frozen=True)
class Consensus:
	"""The outcome for one document. `structure` is the settled record (the structure of `schema.py`; its lines are
	empty when the document is settled without lines), None where the document is held or not settled. `reason` is
	why not, or why without lines. `data_source` says whether the e-invoice or the readings are the data,
	`einvoice_fields` which fields came from the e-invoice and `overrides` which came from elsewhere."""

	state: State
	structure: Mapping[str, object] | None = None
	reason: Reason | None = None
	readings: tuple[ReadingNote, ...] = ()
	observations: tuple[Observation, ...] = ()
	rate_lines: tuple[RateLine, ...] = ()
	data_source: str = ""
	einvoice_fields: tuple[str, ...] = ()
	overrides: Mapping[str, str] = field(default_factory=dict)
	further_documents: int = 0
	further: tuple[Mapping[str, str], ...] = ()

	@property
	def settled(self) -> bool:
		return self.state in (State.SETTLED, State.WITHOUT_LINES)

	@property
	def lines_settled(self) -> bool:
		return self.state == State.SETTLED

	@property
	def einvoice(self) -> bool:
		return self.data_source == EINVOICE


# --------------------------------------------------------------------------------------------- facts and structures


def facts_of(structure: Mapping[str, object]) -> dict[str, object]:
	"""The facts of a structure as the engine records a record answer: `reading.<path>` for each value that is given,
	and each list, whole."""
	found: dict[str, object] = {}

	def walk(value: object, path: str) -> None:
		if isinstance(value, Mapping):
			for key, child in value.items():
				walk(child, f"{path}.{key}")
		elif isinstance(value, list) or (isinstance(value, str) and value.strip()):
			found[path] = value

	walk(structure, ANSWER_AS)
	return found


def structure_of(facts: Mapping[str, object], answer_as: str = ANSWER_AS) -> dict[str, object]:
	"""The structure of the facts of a reading, completed; what is not part of the structure, such as the repairs of
	a tolerant answer, is dropped."""
	partial: dict[str, object] = {}
	prefix = f"{answer_as}."
	for key, value in facts.items():
		if not key.startswith(prefix):
			continue
		*parents, last = key[len(prefix) :].split(".")
		node = partial
		for part in parents:
			if not isinstance(node.get(part), dict):
				node[part] = {}
			node = node[part]  # type: ignore[assignment]
		node[last] = value
	return schema.complete(partial)


def given_of(label: str, structure: Mapping[str, object]) -> Given:
	"""A reading as the engine hands it over."""
	return Given(label, facts_of(schema.complete(structure)))


def kind_of(label: str) -> str:
	"""`text` or `pages`, from the label of a reading (`text`, `pages#2`)."""
	return label.split("#")[0]


# ------------------------------------------------------------------------------------------------ canonical forms


def _alphanumeric(text: str) -> str:
	return re.sub(r"[^0-9A-Za-z]", "", text)


def _plain_text(text: str) -> str:
	spelled = text.casefold().replace("ß", "ss")
	stripped = "".join(
		character
		for character in unicodedata.normalize("NFKD", spelled)
		if not unicodedata.combining(character)
	)
	return re.sub(r"[^0-9a-z]", "", stripped)


def _number(text: str, kind: Kind) -> str:
	found = reading_checks.amount(text)
	if found is None:
		return "?" + _plain_text(text)
	if kind == Kind.AMOUNT:
		return str(abs(found).quantize(CENT, rounding=ROUND_HALF_UP))
	return format(abs(found).normalize(), "f")


def canonical_value(kind: Kind, value: str) -> str:
	"""A value in the form in which two readings of it are compared; "" stays empty."""
	text = value.strip()
	if not text:
		return ""
	if kind in (Kind.AMOUNT, Kind.QUANTITY, Kind.RATE):
		return _number(text, kind)
	if kind in (Kind.ID, Kind.VAT_ID, Kind.IBAN, Kind.BIC):
		return _alphanumeric(text).upper()
	if kind == Kind.EMAIL:
		return text.lower().removeprefix("mailto:")
	if kind == Kind.PHONE:
		return re.sub(r"\D", "", text)
	if kind in (Kind.CURRENCY, Kind.COUNTRY):
		return text.upper()
	if kind == Kind.UNIT:
		alias = _plain_text(text)
		return UNIT_ALIASES.get(alias, alias.upper())
	if kind == Kind.ENUM:
		word = text.lower()
		return "standard" if word == "reduced" else word
	if kind == Kind.DATE:
		return text
	return _plain_text(text)


def _canonical_node(node: object, value: object) -> object:
	if isinstance(node, Leaf):
		return canonical_value(node.kind, str(value or ""))
	if isinstance(node, Many):
		return [_canonical_node(node.item, entry) for entry in value]  # type: ignore[attr-defined]
	return {key: _canonical_node(child, value[key]) for key, child in node.items()}  # type: ignore[attr-defined,index]


def canonical(structure: Mapping[str, object]) -> dict[str, object]:
	"""The structure in canonical form, value by value."""
	complete = schema.complete(structure)
	return {name: _canonical_node(node, complete[name]) for name, node in schema.SPEC.items()}


def _row_key(row: Mapping[str, str]) -> tuple[Decimal, str]:
	rate = reading_checks.amount(row["rate"])
	return (abs(rate) if rate is not None else Decimal("Infinity")), canonical_value(
		Kind.ENUM, row["category"]
	)


def _ordered(structure: Mapping[str, object]) -> dict[str, object]:
	"""The structure completed, its VAT rows in the order of their rates so that two readings pair them."""
	ordered = copy.deepcopy(schema.complete(structure))
	ordered["vat_breakdown"] = sorted(ordered["vat_breakdown"], key=_row_key)  # type: ignore[arg-type]
	return ordered


def _get(structure: Mapping[str, object], path: str) -> str:
	section, name = path.split(".")
	return str(structure[section][name])  # type: ignore[index]


def _core_view(
	canonical_structure: Mapping[str, object], lines: Sequence[Mapping[str, str]]
) -> dict[str, object]:
	"""What is compared of a canonical structure: the core scalars, the VAT rows and the lines by their amounts."""
	view: dict[str, object] = {}
	for path in CORE_FIELDS:
		if path not in LISTS:
			section, name = path.split(".")
			view.setdefault(section, {})[name] = canonical_structure[section][name]  # type: ignore[index,call-overload]
	view["vat_breakdown"] = [
		{name: row[name] for name in VAT_VIEW}
		for row in canonical_structure["vat_breakdown"]  # type: ignore[attr-defined]
	]
	view["lines"] = [_line_view(line) for line in lines]
	return view


def _line_view(line: Mapping[str, str]) -> dict[str, str]:
	"""A line by its amounts. Where quantity times price is the net, the net says everything: a price per hundred or
	per piece is one fact."""
	view = {name: line[name] for name in LINE_VIEW}
	quantity = reading_checks.amount(view["quantity"] or "1")
	price = reading_checks.amount(view["unit_net_price"])
	net = reading_checks.amount(view["line_net_amount"])
	if quantity is not None and price is not None and net is not None and abs(quantity * price - net) <= CENT:
		view["quantity"] = view["unit_net_price"] = ""
	return view


# ------------------------------------------------------------------------------------------------------ readings


@dataclass
class _Read:
	label: str
	kind: str
	structure: dict[str, object]
	canonical: dict[str, object]
	note: ReadingNote
	further: int
	lines: list[dict[str, str]]
	derived: dict[str, str] = field(default_factory=dict)
	pair: frozenset[str] = PAIR
	"""The kinds of reading the document needs, each at least once."""

	@property
	def usable(self) -> bool:
		return self.note.usable

	def view(self) -> dict[str, object]:
		return _core_view(self.canonical, [canonical_lines(line) for line in self.lines])

	def given(self) -> Given:
		return Given(self.label, facts_of(self.view()))

	def original(self) -> Given:
		return Given(self.label, facts_of({**self.structure, "lines": self.lines}))


def canonical_lines(line: Mapping[str, str]) -> dict[str, str]:
	leaves = schema.SPEC["lines"].item  # type: ignore[union-attr]
	return {name: canonical_value(leaves[name].kind, line[name]) for name in leaves}


def _further(structure: Mapping[str, object]) -> int:
	documents = structure["documents"]
	count = reading_checks.amount(documents["count"]) if documents["count"].strip() else None  # type: ignore[index,attr-defined]
	return max(int(count) if count is not None else 0, len(documents["further"]))  # type: ignore[index,arg-type]


def _examine(label: str, given: Mapping[str, object], reference: date, tolerances: Tolerances) -> _Read:
	structure = _ordered(structure_of(given))
	checked = reading_checks.check_reading(structure, reference, tolerances)
	failed = tuple(result.check for result in checked.failed)
	lines = list(structure["lines"])  # type: ignore[call-overload]
	usable, dropped = checked.usable, False
	if not usable and failed and set(failed) <= set(LINE_CHECKS):
		usable, dropped, lines = True, True, []
	codes = checked.blocking if not usable else ()
	note = ReadingNote(label, usable, codes, dropped)
	derived = _derive_totals(structure) if usable else {}
	return _Read(
		label, kind_of(label), structure, canonical(structure), note, _further(structure), lines, derived
	)


def _derive_totals(structure: dict[str, object]) -> dict[str, str]:
	"""Fills what a usable reading does not print of its totals where the document allows it: the net total and the
	VAT total of a document that prints no VAT (`NO_VAT_PRINTED`), and the net total, the VAT total and the VAT row of
	an invoice of a small amount (`FROM_GROSS`); returns the paths it filled with where they come from."""
	rate = reading_checks.small_amount_rate(structure)
	if rate is not None:
		return _from_gross(structure, rate)
	if not reading_checks.prints_no_vat(structure):
		return {}
	totals = structure["totals"]
	given = {"total_net": totals["total_gross"], "total_vat": "0.00"}  # type: ignore[index]
	filled = [name for name in given if not totals[name].strip()]  # type: ignore[index]
	for name in filled:
		totals[name] = given[name]  # type: ignore[index]
	return {f"totals.{name}": NO_VAT_PRINTED for name in filled}


def _from_gross(structure: dict[str, object], rate: Decimal) -> dict[str, str]:
	totals, rows = structure["totals"], structure["vat_breakdown"]
	gross = Decimal(totals["total_gross"].strip())  # type: ignore[index]
	vat = (gross - gross / (1 + rate / 100)).quantize(CENT, rounding=ROUND_HALF_UP)
	net = (gross - vat).quantize(CENT)
	totals.update(total_net=format(net, "f"), total_vat=format(vat, "f"))  # type: ignore[attr-defined]
	if not rows:
		rows.append(
			schema.complete({"vat_breakdown": [{"rate": format(rate.normalize(), "f")}]})["vat_breakdown"][0]
		)  # type: ignore[attr-defined,index]
	rows[0].update(taxable_amount=format(net, "f"), tax_amount=format(vat, "f"))  # type: ignore[index]
	return dict.fromkeys(DERIVED, FROM_GROSS)


def _derived_overrides(reads: Sequence[_Read]) -> dict[str, str]:
	"""What no reading printed and every reading derived (`_derive_totals`), with where it comes from."""
	return {
		path: reads[0].derived[path]
		for path in DERIVED
		if reads and all(path in read.derived for read in reads)
	}


def _pair(reads: Sequence[_Read]) -> frozenset[str]:
	return reads[0].pair if reads else PAIR


def _images_alone(reads: Sequence[_Read]) -> None:
	"""Makes each reading of a document read from its page images alone a kind of its own: no text reading, only
	readings of the pages, and at least two of them."""
	labels = frozenset(read.label for read in reads)
	kinds = {read.kind for read in reads}
	if len(labels) < 2 or not kinds <= {PAGES, PAGES_AGAIN}:
		return
	for read in reads:
		read.kind, read.pair = read.label, labels


def _by_kind(reads: Sequence[_Read]) -> list[_Read]:
	"""Text readings before readings of the images, each in the order given: the value the settled answer takes is the
	first one that is given."""
	return sorted(reads, key=lambda read: read.kind != TEXT)


def _merge(givens: Sequence[Given]) -> dict[str, object]:
	return COMPARISONS[QuestionKind.RECORD].merge(givens, ANSWER_AS)


def _unify_names(reads: Sequence[_Read]) -> None:
	"""The names of one party that contain each other, or are nearly the same, are one name."""
	for path in NAME_FIELDS:
		section, name = path.split(".")
		known: list[str] = []
		for read in reads:
			value = read.canonical[section][name]  # type: ignore[index]
			if not value:
				continue
			match = next((other for other in known if _same_name(other, value)), None)
			if match is None:
				known.append(value)
			else:
				read.canonical[section][name] = match  # type: ignore[index]


def _same_name(one: str, other: str) -> bool:
	short, long = sorted((one, other), key=len)
	return (len(short) >= MIN_NAME_CONTAINED and short in long) or (
		difflib.SequenceMatcher(None, one, other).ratio() >= NAME_RATIO
	)


def _verdict(reads: Sequence[_Read], core: tuple[str, ...]) -> Settlement:
	return settle(QuestionKind.RECORD, ANSWER_AS, [read.given() for read in reads], core)


def _members(reads: Sequence[_Read], path: str) -> list[_Read]:
	return [read for read in reads if _get(read.canonical, path)]


def _confirmed(members: Sequence[_Read], strict: bool) -> bool:
	if strict:
		return {read.kind for read in members} >= members[0].pair
	return len(members) >= 2


def _list_members(reads: Sequence[_Read], name: str) -> list[_Read]:
	return [read for read in reads if read.canonical[name]]


def _unconfirmed(reads: Sequence[_Read], allowed: frozenset[str] = frozenset()) -> Reason | None:
	"""A core value that is missing or given by too few readings, or None; a value of `allowed` may be given by too
	few."""
	for path in (*STRICT_FIELDS, *PLAIN_FIELDS):
		if path in allowed:
			continue
		paths = ALTERNATIVES.get(path, (path,))
		members = [_members(reads, each) for each in paths]
		strict = path in STRICT_FIELDS
		if any(group and _confirmed(group, strict) for group in members):
			continue
		if any(members):
			return Reason(CORE_FIELD_WEAK, path)
		if path in REQUIRED_FIELDS:
			return Reason(CORE_FIELD_MISSING, path)
	for name in LISTS:
		members = _list_members(reads, name)
		if members and not _confirmed(members, True) and name not in allowed:
			return Reason(CORE_FIELD_WEAK, name)
	return None


def _weak(reads: Sequence[_Read], path: str) -> bool:
	"""Whether some readings give a strict value and not both kinds of reading."""
	members = _members(reads, path)
	return bool(members) and not _confirmed(members, True)


def _rows_of_one_kind(
	reads: Sequence[_Read], merged: Mapping[str, object], reference: date, tolerances: Tolerances
) -> bool:
	"""Whether only one kind of reading gives the VAT rows, and they may be taken: the rows add up to the VAT total and
	the net total and are base times rate (`ROW_CHECKS`), and no row decides the tax case by its category or its
	wording, but for a reverse charge the seat of the seller decides anyway (`_reverse_charge_of_the_seat`). The totals themselves must be confirmed by both kinds, which `_unconfirmed` asks before the rows."""
	members = _list_members(reads, "vat_breakdown")
	if not members or _confirmed(members, True):
		return False
	rows = merged["vat_breakdown"]
	if any(row["category"] in DECIDING_CATEGORIES or row["exemption_reason"].strip() for row in rows):  # type: ignore[attr-defined]
		if not _reverse_charge_of_the_seat(reads, merged):
			return False
		merged = _with_no_vat(reads, merged)
	checked = reading_checks.check_reading(merged, reference, tolerances)
	return all(checked.result(name).status == reading_checks.Status.OK for name in ROW_CHECKS)


def _with_no_vat(reads: Sequence[_Read], merged: Mapping[str, object]) -> Mapping[str, object]:
	"""The document with a VAT total and a tax of 0 where it prints none, for the checks of the rows of a reverse charge
	of the seat: such an invoice charges no VAT and often prints neither. Only where no reading prints VAT above 0
	anywhere (`reading_checks.prints_no_vat`); otherwise the document as it is, whose rows then do not check."""
	if not all(reading_checks.prints_no_vat(each) for each in (merged, *(read.structure for read in reads))):
		return merged
	filled = copy.deepcopy(dict(merged))
	for values, name in (
		(filled["totals"], "total_vat"),
		*((row, "tax_amount") for row in filled["vat_breakdown"]),
	):  # type: ignore[union-attr]
		values[name] = values[name].strip() or "0.00"  # type: ignore[index,union-attr]
	return filled


def _seat_in_another_member_state(structure: Mapping[str, object]) -> bool:
	"""Whether each of the country of the address and the VAT ID of the seller that a reading gives names another member
	state. A country that is no ISO code, such as a name written out, is unknown and names none."""
	seat = fixed_rules.seat_of(structure)
	seller = fixed_rules.section(structure, "seller")
	named = (
		(seat.printed, fixed_rules.text(seller, "country")),
		(seat.vat_id, fixed_rules.text(seller, "vat_id")),
	)
	return all(
		not given or (country and fixed_rules.region_of(country) is fixed_rules.Region.EU)
		for country, given in named
	)


def _reverse_charge_of_the_seat(reads: Sequence[_Read], merged: Mapping[str, object]) -> bool:
	"""Whether the VAT rows say no more than the seat of the seller does: both kinds of reading give the seller a VAT ID
	of another member state, no reading's address contradicts it, and every row is a reverse charge at the rate
	0 whose wording, if any, names the reverse charge and no insurance tax. The fixed rules then offer the same tax
	cases with the rows as without them."""
	members = _members(reads, "seller.vat_id")
	rows = merged["vat_breakdown"]
	return (
		bool(members)
		and _confirmed(members, True)
		and all(_seat_in_another_member_state(read.structure) for read in reads)
		and not fixed_rules.prints_insurance_tax({"vat_breakdown": rows})
		and all(
			row["category"] == fixed_rules.REVERSE_CHARGE_CATEGORY
			and reading_checks.amount(row["rate"]) == 0
			and (
				not row["exemption_reason"].strip()
				or fixed_rules.names_reverse_charge({"vat_breakdown": [{**row, "category": ""}]})
			)
			for row in rows  # type: ignore[attr-defined]
		)
	)


# ------------------------------------------------------------------------------------------------------ the rules


def _statement(read: _Read) -> bool:
	"""Whether a reading says the amount is collected and prints the statement or the account that says so."""
	payment = read.structure["payment"]
	return payment["means"] == DIRECT_DEBIT and any(  # type: ignore[index]
		payment[name].strip()  # type: ignore[index]
		for name in ("status_text", "debited_iban", "mandate_reference")
	)


def _means(
	structure: dict[str, object], reads: Sequence[_Read], overrides: dict[str, str], seen: list[Observation]
) -> None:
	"""The printed direct-debit statement wins over the payment code of an e-invoice, or of a reading."""
	payment = structure["payment"]
	if payment["means"] != DIRECT_DEBIT and any(_statement(read) for read in reads):  # type: ignore[index]
		payment["means"] = DIRECT_DEBIT  # type: ignore[index]
		overrides["payment.means"] = STATEMENT
		seen.append(Observation(MEANS_FROM_STATEMENT, "payment.means"))


def _rate_lines(structure: Mapping[str, object]) -> tuple[RateLine, ...]:
	rows = [row for row in structure["vat_breakdown"] if row["taxable_amount"].strip()]  # type: ignore[attr-defined]
	if rows:
		return tuple(
			RateLine(row["category"], row["rate"], row["taxable_amount"], row["tax_amount"]) for row in rows
		)
	totals = structure["totals"]
	vat = reading_checks.amount(totals["total_vat"] or "0")  # type: ignore[index]
	if vat == 0 and totals["total_net"]:  # type: ignore[index]
		return (RateLine("", "0", totals["total_net"], "0"),)  # type: ignore[index]
	return ()


def _filled(structure: Mapping[str, object]) -> tuple[str, ...]:
	"""The paths of the values a structure gives; a value of a list is named by the list and the field."""
	found: set[str] = set()
	for name, node in schema.SPEC.items():
		value = structure[name]
		if isinstance(node, Many):
			found |= {f"{name}.{key}" for entry in value for key, text in entry.items() if text.strip()}  # type: ignore[attr-defined]
			continue
		for key, child in node.items():
			if isinstance(child, Many):
				found |= {
					f"{name}.{key}.{item}"
					for entry in value[key]  # type: ignore[index]
					for item, text in entry.items()
					if text.strip()
				}
			elif value[key].strip():  # type: ignore[index]
				found.add(f"{name}.{key}")
	return tuple(sorted(found))


def _closing(
	structure: dict[str, object],
	lines_reason: Reason | None,
	reference: date,
	tolerances: Tolerances,
	extra: dict,
) -> Consensus:
	"""The state of a document whose core is settled: with its lines, without them, or not settled because even
	without them the checks fail."""
	if lines_reason is None:
		checked = reading_checks.check_reading(structure, reference, tolerances)
		if checked.usable:
			return Consensus(State.SETTLED, structure, None, **extra)
		failed = {result.check for result in checked.failed}
		if failed and failed <= set(LINE_CHECKS):
			lines_reason = Reason(LINES_CHECKS_FAILED, ", ".join(checked.codes))
		else:
			return Consensus(
				State.NOT_SETTLED, None, Reason(SETTLED_CHECKS_FAILED, ", ".join(checked.blocking)), **extra
			)
	bare = {**structure, "lines": []}
	checked = reading_checks.check_reading(bare, reference, tolerances)
	rate_lines = _rate_lines(bare)
	if not checked.usable:
		return Consensus(
			State.NOT_SETTLED, None, Reason(SETTLED_CHECKS_FAILED, ", ".join(checked.blocking)), **extra
		)
	if not rate_lines:
		return Consensus(State.NOT_SETTLED, None, Reason(NO_RATE_LINES, lines_reason.code), **extra)
	return Consensus(State.WITHOUT_LINES, bare, lines_reason, rate_lines=rate_lines, **extra)


def _charge_pass(holders: Sequence[_Read], reads: Sequence[_Read], seen: list[Observation]) -> None:
	"""A line one reading prints that another reading prints as a charge in the totals block is the same fact: it is
	taken out of the first reading's lines, so that the readings have the same lines."""
	shortest = min(len(read.lines) for read in holders)
	for read in holders:
		if len(read.lines) != shortest + 1:
			continue
		charges = {
			canonical_value(Kind.AMOUNT, other.structure["totals"]["charges"])  # type: ignore[index]
			for other in reads
			if other is not read
		} - {""}
		found = [
			index
			for index, line in enumerate(read.lines)
			if canonical_value(Kind.AMOUNT, line["line_net_amount"]) in charges
		]
		if len(found) == 1:
			del read.lines[found[0]]
			seen.append(Observation(CHARGE_IN_TOTALS, "lines", read.label))


def _settle_lines(
	reads: Sequence[_Read], seen: list[Observation]
) -> tuple[list[Mapping[str, str]] | None, Reason | None]:
	"""The lines every reading that has them agrees on, or the reason there are none."""
	holders = [read for read in reads if read.lines]
	if not holders:
		return None, Reason(LINES_MISSING)
	if not {read.kind for read in holders} >= holders[0].pair:
		return None, Reason(LINES_NOT_CONFIRMED)
	_charge_pass(holders, reads, seen)
	verdict = _verdict(reads, LINE_FIELDS)
	if not verdict.settled:
		return None, Reason(LINES_DISAGREE, verdict.detail())
	merged = _merge([Given(read.label, {f"{ANSWER_AS}.lines": read.lines}) for read in holders])
	return list(merged[f"{ANSWER_AS}.lines"]), None  # type: ignore[call-overload]


def _confirmed_accounts(reads: Sequence[_Read], seen: list[Observation]) -> list[dict[str, str]]:
	"""The accounts a text reading and a reading of the images both print; one only one kind prints is dropped."""
	known: dict[str, tuple[dict[str, str], set[str]]] = {}
	for read in reads:
		for account in read.structure["payment"]["accounts"]:  # type: ignore[index]
			key = canonical_value(Kind.IBAN, account["iban"])
			if key:
				known.setdefault(key, (account, set()))[1].add(read.kind)
	pair = _pair(reads)
	kept = [account for account, kinds in known.values() if kinds >= pair]
	if len(kept) < len(known):
		seen.append(Observation(ACCOUNT_UNCONFIRMED, "payment.accounts"))
	return kept


def _unusable(notes: Sequence[ReadingNote]) -> Reason:
	return Reason(READINGS_UNUSABLE, "; ".join(f"{note.label}: {', '.join(note.failed)}" for note in notes))


def _held(reason: Reason, notes: Sequence[ReadingNote], **more: object) -> Consensus:
	return Consensus(State.HELD, None, reason, tuple(notes), **more)  # type: ignore[arg-type]


def _further_documents(reads: Sequence[_Read]) -> tuple[int, tuple[Mapping[str, str], ...]]:
	"""How many further documents the readings say the file holds, and what the reading that lists most says of
	them."""
	count = max((read.further for read in reads), default=0)
	listing: tuple[Mapping[str, str], ...] = ()
	for read in reads:
		entries = tuple(read.structure["documents"]["further"])  # type: ignore[index,arg-type]
		if len(entries) > len(listing):
			listing = entries
	return count, listing


def _observations_against(data_read: _Read, reads: Sequence[_Read], seen: list[Observation]) -> None:
	"""What the page differs in from the e-invoice, field by field, for every usable reading. A line that one side
	prints as a charge in the totals block is a representation, not a difference."""
	for read in reads:
		pair = [copy.copy(data_read), copy.copy(read)]
		for each in pair:
			each.lines = list(each.lines)
		held = [each for each in pair if each.lines]
		if len(held) == len(pair):
			_charge_pass(held, pair, seen)
		verdict = settle(
			QuestionKind.RECORD, ANSWER_AS, [each.given() for each in pair], (*CORE_FIELDS, *LINE_FIELDS)
		)
		for disagreement in verdict.disagreements:
			seen.extend(Observation(PAGE_DIFFERS, path, read.label) for path in disagreement.fields)


def _page_contradicts(data: Given, reads: Sequence[_Read]) -> list[str]:
	"""The fields of `HOLD_FIELDS` in which the page readings, agreeing with each other, contradict the e-invoice."""
	kinds = {read.kind for read in reads}
	if not kinds >= _pair(reads) or not _verdict(reads, CORE_FIELDS).settled:
		return []
	page = Given("page", _merge([read.given() for read in reads]))
	verdict = settle(QuestionKind.RECORD, ANSWER_AS, [data, page], HOLD_FIELDS)
	return [path for pair in verdict.disagreements for path in pair.fields]


# ------------------------------------------------------------------------------------------------ the entry point


def settle_document(
	readings: Sequence[Given],
	reference: date,
	einvoice: Mapping[str, object] | None = None,
	bundle_hold: str | None = None,
	tolerances: Tolerances = reading_checks.DEFAULT,
	*,
	embedded: bool = False,
	text_differs: str | None = None,
	cross_check: bool = False,
	unanswered: str | None = None,
) -> Consensus:
	"""The consensus of a document. `readings` are the valid answers of the readings of the structure template, as the
	engine records them (labels `text`, `pages`, and `text#2`, `pages#2` for a second model); `einvoice` is the
	structure of the e-invoice of the bundle where it has one; `bundle_hold` is why the bundle is held, as
	`intake.Bundle.hold` says. `reference` is the day the document is judged on, such as the day it arrived.

	`embedded` says that the e-invoice is the one a PDF carries, not a file of its own. The PDF is then the document
	itself: an e-invoice of it that fails its checks gives way to the readings of the PDF, with the observation
	`embedded_xml_unusable`, instead of holding the bundle; and `text_differs` names what the text layer of the PDF
	contradicts of it (its number, its total), which holds the document with `xml_differs_from_text`.

	`cross_check` says that the readings were asked only to compare the page with the e-invoice: where they give no
	comparison, the e-invoice is the data as without them and the observation `einvoice_cross_check_not_made` says
	why, with `unanswered`, the reason the engine gave for the question, where it gave one. Such readings neither hold
	the document for further documents nor take the way of payment from a printed statement; both need the comparison
	to be made and, for further documents, every usable reading to report them."""
	reads = [_examine(given.label, given.facts, reference, tolerances) for given in readings]
	_images_alone(reads)
	notes = tuple(read.note for read in reads)
	if bundle_hold:
		return _held(Reason(bundle_hold), notes)
	count, listing = _further_documents(reads)
	data_read = (
		_examine("einvoice", facts_of(einvoice), reference, tolerances) if einvoice is not None else None
	)
	seen: list[Observation] = []
	if data_read is not None and not data_read.usable:
		if not embedded:
			return _held(Reason(XML_UNREADABLE, ", ".join(data_read.note.failed)), notes)
		seen.append(Observation(EMBEDDED_UNUSABLE, "einvoice", ", ".join(data_read.note.failed)))
		data_read = None
	if data_read is not None and text_differs:
		return _held(Reason(XML_DIFFERS_FROM_TEXT, text_differs), notes)
	usable = _by_kind([read for read in reads if read.usable])
	checking = cross_check and data_read is not None
	made = _cross_checked(data_read, reads, usable, unanswered, seen) if checking else True  # type: ignore[arg-type]
	if count and checking and not (made and all(read.further for read in usable)):
		seen += [
			Observation(FURTHER_NOT_CONFIRMED, "documents.count", read.label)
			for read in reads
			if read.further
		]
	elif count:
		more = {"observations": tuple(_dedupe(seen))} if checking else {}
		return _held(
			Reason(SEVERAL_DOCUMENTS, str(count)), notes, further_documents=count, further=listing, **more
		)
	seen += [Observation(LINES_DROPPED, "lines", read.label) for read in usable if read.note.lines_dropped]
	if data_read is not None:
		return _from_einvoice(data_read, usable, notes, seen, reference, tolerances, checking, made)
	_unify_names(usable)
	return _from_readings(reads, usable, notes, seen, reference, tolerances)


def einvoice_problems(einvoice: Mapping[str, object], reference: date) -> tuple[str, ...]:
	"""The codes of the checks an e-invoice fails, judged on `reference`; none for an e-invoice that may be the data."""
	return tuple(_examine("einvoice", facts_of(einvoice), reference, reading_checks.DEFAULT).note.failed)


def _no_comparison(reads: Sequence[_Read], usable: Sequence[_Read]) -> str | None:
	"""Why the readings give no comparison with the e-invoice, as the reason the readings alone would have; None where
	they agree with each other and have both kinds."""
	if not reads:
		return NO_READING
	if not usable:
		return READINGS_UNUSABLE
	if _pair(reads) - {read.kind for read in usable}:
		return READING_KIND_MISSING
	if not _verdict(usable, CORE_FIELDS).settled:
		return READINGS_DISAGREE
	return None


def _cross_checked(
	data_read: _Read,
	reads: Sequence[_Read],
	usable: Sequence[_Read],
	unanswered: str | None,
	seen: list[Observation],
) -> bool:
	"""Whether the readings of a cross-check give a comparison with the e-invoice; records why not
	(`CROSS_CHECK_NOT_MADE`) and, with a second model, which kinds of reading it gave none of (`SECOND_MODEL_MISSING`),
	each with the reason of the engine where there is one."""
	_unify_names([data_read, *usable])
	engine = f"; {unanswered}" if unanswered else ""
	missing = _no_comparison(reads, usable)
	if missing is not None:
		seen.append(Observation(CROSS_CHECK_NOT_MADE, "readings", missing + engine))
	if any("#" in read.label for read in reads):
		wanted = {kind_of(read.label) for read in reads if read.label.endswith("#1")}
		given = {kind_of(read.label) for read in usable if read.label.endswith("#2")}
		if wanted - given:
			detail = ", ".join(sorted(wanted - given)) + ("" if missing else engine)
			seen.append(Observation(SECOND_MODEL_MISSING, "readings", detail))
	return missing is None


def _from_einvoice(
	data_read: _Read,
	usable: Sequence[_Read],
	notes: tuple[ReadingNote, ...],
	seen: list[Observation],
	reference: date,
	tolerances: Tolerances,
	checking: bool = False,
	made: bool = True,
) -> Consensus:
	_unify_names([data_read, *usable])
	differs = _page_contradicts(data_read.given(), usable)
	if differs:
		more = {"observations": tuple(_dedupe(seen))} if checking else {}
		return _held(Reason(XML_DIFFERS, ", ".join(sorted(set(differs)))), notes, **more)
	_observations_against(data_read, usable, seen)
	structure = copy.deepcopy(data_read.structure)
	structure["lines"] = data_read.lines
	overrides = _derived_overrides([data_read])
	if made:
		_means(structure, usable, overrides, seen)
	extra = {
		"readings": notes,
		"observations": tuple(_dedupe(seen)),
		"data_source": EINVOICE,
		"einvoice_fields": tuple(
			path
			for path in _filled(data_read.structure)
			if path not in data_read.derived and path.rsplit(".", 1)[0] not in data_read.derived
		),
		"overrides": overrides,
	}
	return _closing(
		structure, None if data_read.lines else Reason(LINES_MISSING), reference, tolerances, extra
	)


def _dedupe(seen: Sequence[Observation]) -> list[Observation]:
	return list(dict.fromkeys(seen))


def _from_readings(
	reads: Sequence[_Read],
	usable: Sequence[_Read],
	notes: tuple[ReadingNote, ...],
	seen: list[Observation],
	reference: date,
	tolerances: Tolerances,
) -> Consensus:
	def stopped(reason: Reason) -> Consensus:
		return Consensus(State.NOT_SETTLED, None, reason, notes, tuple(_dedupe(seen)))

	if not reads:
		return stopped(Reason(NO_READING))
	if not usable:
		return stopped(_unusable(notes))
	missing = sorted(_pair(reads) - {read.kind for read in usable})
	if missing:
		return stopped(Reason(READING_KIND_MISSING, ", ".join(missing)))
	verdict = _verdict(usable, CORE_FIELDS)
	if not verdict.settled:
		return stopped(Reason(READINGS_DISAGREE, verdict.detail()))
	merged = structure_of(_merge([read.original() for read in usable]))
	unnumbered = (NUMBER,) if fixed_rules.small_amount(merged) else ()
	dropped = [path for path in (*DROPPABLE, *unnumbered) if _weak(usable, path)]
	rows = _rows_of_one_kind(usable, merged, reference, tolerances)
	weak = _unconfirmed(
		usable, frozenset((*dropped, *unnumbered)) | ({"vat_breakdown"} if rows else frozenset())
	)
	if weak is not None:
		return stopped(weak)
	for path in dropped:
		section, name = path.split(".")
		merged[section][name] = ""  # type: ignore[index]
		seen.append(Observation(VALUE_DROPPED, path))
	if rows:
		seen.append(Observation(ROWS_FROM_ONE_KIND, "vat_breakdown"))
	merged["payment"]["accounts"] = _confirmed_accounts(usable, seen)  # type: ignore[index]
	overrides = _derived_overrides(usable)
	_means(merged, usable, overrides, seen)
	lines, lines_reason = _settle_lines(usable, seen)
	merged["lines"] = lines or []
	extra = {
		"readings": notes,
		"observations": tuple(_dedupe(seen)),
		"data_source": PAGE_IMAGES if _pair(usable) != PAIR else READINGS,
		"einvoice_fields": (),
		"overrides": overrides,
	}
	return _closing(merged, lines_reason, reference, tolerances, extra)
