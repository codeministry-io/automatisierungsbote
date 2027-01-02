"""The two questions of a document as one chain, without Frappe: the structure of the document (`documents.structure`),
then the account of each line (`documents.line_accounts`).

The engine asks a model step once per case, so the second question is the follow-up of the first (`registry.Then`):
once the readings of the structure are settled it hands the stage (`prepare`) what each reading gave, and the stage
makes everything the second question and the rules need that the readings alone do not hold:

- the **consensus** of the readings (`consensus.settle_document`), with the e-invoice of the bundle where it has one,
  and whether the readings were asked only to compare the page with it (`structure_templates.einvoice_cross_checked`);
- the **supplier** the master data know for the seller, and whether the document has been seen before;
- the **route** the document takes: it is booked (`book`), attached to the document that exists (`attach`), proposed as
  a change to the invoice it refunds the tax of (`propose_tax_change`), filed away because it is no invoice
  (`file_away`) or held for a person (`hold`, with `hold_reason`);
- for a document that is booked, the request of the second question (`line_accounts.request_facts`) from the chart, the
  earlier lines of the supplier and of the company and the tax template of each tax case.

The second question is asked only for a document that is booked. After its answer (`conclude`) the fixed rules are
applied again (`line_accounts.apply_answer`) and the lines it assigns are one fact (`booked_lines`) beside the settled
record of the document (`document_record`), which is all the action that drafts the invoice reads: the facts of a
decision are the whole input of its action.

What the site gives the chain is `Reads`, so that everything here runs without a site."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from automatisierungsbote.core.canonical import plain
from automatisierungsbote.core.evaluation import UNANSWERED_KEY
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.readings import Given
from automatisierungsbote.core.registry import Fact, Stage, Then
from automatisierungsbote.packs.documents import (
	addressee,
	consensus,
	credit_notes,
	duplicates,
	fixed_rules,
	history,
	intake,
	line_accounts,
	plans,
	record,
	reverse_charge,
	schema,
	site_values,
	structure_templates,
	supplier,
)
from automatisierungsbote.packs.documents import facts as consensus_facts
from automatisierungsbote.packs.documents.history import NO_TAX, HistoryLine
from automatisierungsbote.packs.documents.structure_templates import CompanyMasterData, Entity
from automatisierungsbote.packs.documents.supplier import SupplierMatch, SupplierRecord

BOOK_TYPES = ("invoice", "receipt", "credit_note")
"""The types of document that are booked as a purchase invoice."""
FILE_AWAY_TYPES = ("proforma", "order_confirmation", "reminder", "other")
PAYMENT_ASKED = "no_invoice_asks_payment"
"""The hold of a document of the type `other` that asks for a payment, such as a fee or contribution notice: it is no
invoice, and filing it away would lose the expense, so a person books it."""
"""The types of document that are no invoice: they are filed away with their reason and nothing is booked."""


class Route(StrEnum):
	"""What becomes of a document: the action that follows."""

	BOOK = "book"
	ATTACH = "attach"
	PROPOSE_TAX_CHANGE = "propose_tax_change"
	FILE_AWAY = "file_away"
	HOLD = "hold"


ROUTES = (
	(Route.BOOK.value, "Book as a purchase invoice"),
	(Route.ATTACH.value, "Attach to the document that exists"),
	(Route.PROPOSE_TAX_CHANGE.value, "Propose the tax case at the invoice it refunds the tax of"),
	(Route.FILE_AWAY.value, "File away: it is no invoice"),
	(Route.HOLD.value, "Hold for a person"),
)
_MATCHES = tuple(
	(reason.value, reason.value.replace("_", " ").capitalize()) for reason in supplier.MatchReason
)
_ASSIGNMENTS = ((line_accounts.State.ASSIGNED.value, "Assigned"), (line_accounts.State.HELD.value, "Held"))
TEMPLATE_SOURCES = (
	(site_values.TAX_RULE, "The Tax Rule of ERPNext for the supplier"),
	(site_values.TAX_CATEGORY, "The template of the supplier's Tax Category"),
	(site_values.SUPPLIER, "The template the supplier's last invoice was booked with"),
	(site_values.ONLY, "The one way the company posts the tax case"),
	(site_values.RATES, "The template with a row for every rate the document prints"),
)

STAGE_FACTS = (
	Fact(
		addressee.BY_NAME_FACT,
		FactType.BOOLEAN,
		"The addressee is the company by a further name alone",
	),
	Fact("document_route", FactType.CODE, "What becomes of the document", choices=ROUTES),
	Fact("hold_reason", FactType.CODE, "Why the document is held for a person"),
	Fact(
		"routed_company",
		FactType.TEXT,
		"The company the document is addressed to, which is not the company it started in",
	),
	Fact("routing_candidates", FactType.TEXT, "The companies the document may be addressed to"),
	Fact("supplier", FactType.TEXT, "The supplier of the master data the seller is"),
	Fact("supplier_match", FactType.CODE, "How the supplier was found, or why it was not", choices=_MATCHES),
	Fact("duplicate_of", FactType.TEXT, "The document this one has been seen as before"),
	Fact(
		"posted_document",
		FactType.TEXT,
		"The posted document a file of the same content is attached to already",
	),
	Fact(
		"refunded_invoice", FactType.TEXT, "The number of the invoice a credit note of the tax alone refunds"
	),
	Fact("document_record", FactType.TEXT, "The settled record of the document"),
	Fact("booked_lines", FactType.TEXT, "The lines as they are assigned to accounts"),
	Fact("tax_case", FactType.CODE, "The tax case of the document"),
	Fact("tax_template", FactType.TEXT, "The tax template of the tax case"),
	Fact("tax_template_rows", FactType.TEXT, "The rows of the tax template of the tax case"),
	Fact("tax_item_templates", FactType.TEXT, "The item tax template of each rate of the tax template"),
	Fact("tax_template_missing", FactType.CODE, "The tax case no tax template was identified for"),
	Fact(
		"tax_template_source",
		FactType.CODE,
		"Where the tax template of the tax case comes from",
		choices=TEMPLATE_SOURCES,
	),
	Fact("tax_computed", FactType.TEXT, "What ERPNext works out for the invoice of the document"),
	Fact(
		"tax_line_rates",
		FactType.TEXT,
		"The German rate of each line of a reverse charge and where it comes from",
	),
	Fact("assignment_state", FactType.CODE, "Whether the lines are assigned or held", choices=_ASSIGNMENTS),
	Fact("assignment_reason", FactType.CODE, "Why the lines are held"),
)
"""What the stage makes besides the facts of the consensus and of the request."""
GATE_KEYS = (*(fact.key for fact in line_accounts.GATE_FACTS), "lines_settled")
"""The facts of the assignment the conclusion hands on: its gates, and whether the lines are settled, which a line that
does not add up makes false."""
FACTS = (*consensus_facts.FACTS, *STAGE_FACTS, *line_accounts.REQUEST_FACTS, *line_accounts.GATE_FACTS)
"""Every fact the chain declares: those of the consensus, of the stage, of the second request and of its gates."""

COMPANY_FACT = "document_company"
FILE_FACT = "document_file"
RECEIVED_FACT = "document_received"
BUNDLE_FILES_FACT = "bundle_files"
BUNDLE_HOLD_FACT = "bundle_hold"
TEXT_DIFFERS_FACT = "einvoice_text_differs"
ADDRESSEE_FACT = "addressee_kind"
"""An e-invoice prints the buyer but not who the document is addressed to, which a reading says; where the e-invoice
is the data, the addressee is what the master data say of its buyer (`master_kind`)."""
NEITHER = "neither"


class Reads(Protocol):
	"""What the chain reads of the site. Everything is a read; nothing is written."""

	def einvoice(self, bundle_files: str) -> Mapping[str, object] | None:
		"""The structure of the e-invoice of the bundle the intake described, or None where it has none."""

	def master_data(self, company: str) -> CompanyMasterData | None: ...

	def candidates(self) -> Mapping[str, CompanyMasterData | None]:
		"""The master data of each company that allows model steps, by company."""
		...

	def chart(self, company: str) -> Sequence[line_accounts.ChartAccount]: ...

	def default_expense_account(self, company: str) -> str | None:
		"""The name of the company's default expense account, or None where it has none."""

	def suppliers(self) -> Sequence[SupplierRecord]: ...

	def supplier_lines(self, supplier_name: str, company: str) -> Sequence[HistoryLine]: ...

	def company_lines(self, company: str) -> Sequence[HistoryLine]: ...

	def tax_templates(self, company: str) -> Sequence[site_values.TaxTemplate]: ...

	def item_tax_templates(self, company: str) -> Sequence[site_values.ItemTaxTemplate]: ...

	def seen(self, company: str) -> Sequence[duplicates.SeenDocument]: ...

	def posted_with(self, file: str, company: str) -> str | None:
		"""The posted Purchase Invoice or Journal Entry of the company that a file of the same content as the File is
		attached to, as its DocType and name, or None."""

	def tax_rule_template(self, company: str, supplier_name: str, day: date) -> str | None:
		"""The purchase tax template ERPNext's Tax Rules give the supplier on the day, or None."""

	def compute_invoice(self, preview: Mapping[str, object]) -> Mapping[str, object]:
		"""What ERPNext works out for the invoice of a preview (`plans.worked_out` reads it), or `{"error": ...}`."""


MOVED = "company_moved"
AMBIGUOUS = "addressee_ambiguous"


def addressee_company(
	structure: Mapping[str, object] | None,
	company: str,
	kind: str,
	candidates: Mapping[str, CompanyMasterData | None],
	printed: Sequence[Mapping[str, object]] = (),
) -> tuple[str | None, tuple[str, ...]]:
	"""The company a document is addressed to, among the companies that allow model steps, where it is not the company
	it started in: `(company, ())` for exactly one other, `(None, names)` for several of them that the document is
	addressed to by one VAT ID (the starting company is not among them, or it would be kept), and `(None, ())` for none
	or where the addressee is the starting company. The comparison is that of the fixed rules (`master_kind`).

	A further name is declared for one company. Where the document is addressed to the starting company and another
	candidate declares the printed name as one of its own, the document may be either's and all of them are named,
	unless the two share a VAT ID or the printed name is the starting company's word for word."""
	if structure is None:
		return None, ()
	if kind == fixed_rules.COMPANY:
		rivals = _rivals(structure, company, candidates, printed)
		return None, (company, *rivals) if rivals else ()
	hits = tuple(
		sorted(
			name
			for name, master in candidates.items()
			if name != company and master_kind(structure, master, printed) == fixed_rules.COMPANY
		)
	)
	return (hits[0], ()) if len(hits) == 1 else (None, hits)


def _rivals(
	structure: Mapping[str, object],
	company: str,
	candidates: Mapping[str, CompanyMasterData | None],
	printed: Sequence[Mapping[str, object]],
) -> tuple[str, ...]:
	"""The other candidates that declare the name of the buyer, where nothing else says it is the starting company."""
	own = candidates.get(company)
	if own is None or addressee.same_words(
		fixed_rules.section(structure, "buyer").get("name"), own.company.name
	):
		return ()
	vat_id = supplier.normalise_vat_id(own.company.vat_id)
	return tuple(
		sorted(
			name
			for name, master in candidates.items()
			if name != company
			and master is not None
			and (vat_id is None or supplier.normalise_vat_id(master.company.vat_id) != vat_id)
			and _prints_name((structure, *printed), master)
		)
	)


def _prints_name(structures: Sequence[Mapping[str, object]], master: CompanyMasterData) -> bool:
	"""Whether the buyer has one of the further names of the company, and no other VAT ID: never without further
	names."""
	company = master.company
	if not company.further_names:
		return False
	return addressee.names_company(
		structures, (company.name, *company.further_names), [entity.name for entity in master.group]
	) and not addressee.other_vat_id(structures, company.vat_id)


def _declared(structures: Sequence[Mapping[str, object]], master: CompanyMasterData) -> bool:
	"""Whether the buyer is the company by one of its further names (`addressee.py`), and no other line of the buyer
	names another company. Another company of the site with the VAT ID of this one is a copy of it and not another."""
	if not _prints_name(structures, master):
		return False
	company = master.company
	vat_id = supplier.normalise_vat_id(company.vat_id)
	strangers = [
		entity
		for entity in master.others
		if vat_id is None or supplier.normalise_vat_id(entity.vat_id) != vat_id
	]
	return not addressee.names_another(
		structures,
		(company.name, *company.further_names),
		[entity.name for entity in (*master.group, *strangers)],
	)


def _without_further_names(master: CompanyMasterData | None) -> CompanyMasterData | None:
	return master and replace(master, company=replace(master.company, further_names=()))


def _street(value: object) -> str:
	"""A street as it compares: without case and blanks, with "straße", "strasse" and "str." alike."""
	text = "".join(str(value or "").casefold().replace("ß", "ss").split())
	return text.replace("strasse", "str").replace("str.", "str")


def _postcode(value: object) -> str:
	return "".join(str(value or "").casefold().split())


BRACKETED = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
"""An addition to a name in round or square brackets, such as the person to contact."""


def _company_with_addition(name: object, buyer: Mapping[str, object], master: CompanyMasterData) -> bool:
	"""Whether the buyer is the company named with an addition in brackets, such as the person to contact: without
	what is in brackets the buyer's name is the company's, and the street and postcode of the buyer are those of an
	address of the company."""
	if not isinstance(name, str) or not BRACKETED.search(name):
		return False
	own = supplier.normalise_name(master.company.name)
	if not own or supplier.normalise_name(BRACKETED.sub(" ", name)) != own:
		return False
	street, postcode = _street(buyer.get("street")), _postcode(buyer.get("postcode"))
	return bool(street and postcode) and any(
		_street(place.street) == street and _postcode(place.postcode) == postcode
		for place in master.company.places
	)


def master_kind(
	structure: Mapping[str, object],
	master: CompanyMasterData | None,
	printed: Sequence[Mapping[str, object]] = (),
) -> str:
	"""What the master data say the addressee is: `company` when the buyer printed is the company (by its VAT ID or its
	name, legal form aside, by one of its further names, which each of `printed`, the single readings of the document,
	must give too, or by its name with an addition in brackets at one of its addresses), `other_group_entity` when it is
	another entity of the group, the kind the reading gives for a person or no addressee, and `neither` otherwise and
	without master data."""
	buyer = structure.get("buyer")
	buyer = buyer if isinstance(buyer, Mapping) else {}
	name = supplier.normalise_name(buyer.get("name"))
	vat_id = supplier.normalise_vat_id(buyer.get("vat_id"))

	def same(entity: Entity) -> bool:
		return bool(
			(vat_id and vat_id == supplier.normalise_vat_id(entity.vat_id))
			or (name and name == supplier.normalise_name(entity.name))
		)

	if master is not None:
		if same(master.company) or _declared((structure, *printed), master):
			return fixed_rules.COMPANY
		if any(same(entity) for entity in master.group):
			return "other_group_entity"
		if _company_with_addition(buyer.get("name"), buyer, master):
			return fixed_rules.COMPANY
	addressee = structure.get("addressee")
	kind = addressee.get("kind") if isinstance(addressee, Mapping) else None
	return kind if kind in ("person", "not_printed") else NEITHER


@dataclass(frozen=True)
class Routed:
	"""The route of a document and why: the hold reason for a hold, the existing document for an attach, the invoice
	named for a proposal."""

	route: Route
	hold: str | None = None
	duplicate_of: str | None = None
	refunded: str | None = None


def route_of(
	result: consensus.Consensus,
	prepared: line_accounts.Prepared,
	seen: fixed_rules.Decision | None,
	posted: str | None = None,
) -> Routed:
	"""What becomes of the document, in this order: a file that is attached to a posted document already (`posted`),
	such as the receipt a person booked by hand, is filed away whatever it reads; not settled is held; the type decides
	the rest. A document that is no invoice is filed away; an invoice or credit note seen before is attached; a credit
	note of the tax alone is a proposal at the invoice it names; anything else that is booked is booked unless the
	fixed rules hold it."""
	if posted is not None:
		return Routed(Route.FILE_AWAY)
	if not result.settled or result.structure is None:
		return Routed(Route.HOLD, result.reason.code if result.reason else consensus.NO_READING)
	kind = schema_type(result.structure)
	if kind == "other" and _asks_payment(result.structure):
		return Routed(Route.HOLD, PAYMENT_ASKED)
	if kind in FILE_AWAY_TYPES:
		return Routed(Route.FILE_AWAY)
	if kind not in BOOK_TYPES:
		return Routed(Route.HOLD, "document_type_not_booked")
	if seen is not None and seen.effect is fixed_rules.Effect.ATTACH:
		return Routed(Route.ATTACH, duplicate_of=seen.detail["attach_to"])
	if seen is not None and seen.effect is fixed_rules.Effect.HOLD:
		return Routed(Route.HOLD, seen.code.value)
	refund = credit_notes.vat_only_credit_note(result.structure)
	if refund is not None and refund.effect is fixed_rules.Effect.HOLD:
		return Routed(Route.HOLD, refund.code.value)
	if refund is not None:
		return Routed(Route.PROPOSE_TAX_CHANGE, refunded=refund.detail["invoice"])
	if prepared.rules.held:
		first = next(item for item in prepared.rules.decisions if item.effect is fixed_rules.Effect.HOLD)
		return Routed(Route.HOLD, first.code.value)
	return Routed(Route.BOOK)


def _asks_payment(structure: Mapping[str, object]) -> bool:
	"""Whether the document prints a gross total or an amount due above 0."""
	totals = fixed_rules.section(structure, "totals")
	amounts = (fixed_rules.decimal_or_none(totals.get(name)) for name in ("total_gross", "amount_due"))
	return any(amount is not None and amount != 0 for amount in amounts)


def schema_type(structure: Mapping[str, object]) -> str:
	document = structure.get("document")
	return str(document.get("type") or "") if isinstance(document, Mapping) else ""


def _dump(value: object) -> str:
	return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _amount(value: Decimal | None) -> str | None:
	return None if value is None else format(value, "f")


def lines_json(assignment: line_accounts.Assignment) -> str:
	"""The lines an assignment holds as JSON: what each prints apart, its account, why it is held, and why its account
	needs a person with the other accounts the model weighed; amounts as text."""
	return _dump(
		[
			{
				"number": line.number,
				"name": line.name,
				"description": line.description,
				"unit": line.unit,
				"quantity": _amount(line.quantity),
				"price_list_rate": _amount(line.price_list_rate),
				"allowance": _amount(line.allowance),
				"charge": _amount(line.charge),
				"net": _amount(line.net),
				"vat_rate": _amount(line.vat_rate),
				"account": line.account,
				"treatment": line.treatment.value if line.treatment else None,
				"held": line.held or None,
				"settled": line.settled,
				"doubt": line.doubt or None,
				"candidates": list(line.candidates),
				"doubt_reason": line.doubt_reason or None,
				"models": [
					{"model": model, "account": account, "sure": sure} for model, account, sure in line.models
				],
			}
			for line in assignment.lines
		]
	)


@dataclass(frozen=True)
class _State:
	"""What the stage hands back to the conclusion: the consensus, what the fixed rules decided, the context of the
	second question and the route."""

	result: consensus.Consensus
	prepared: line_accounts.Prepared
	context: line_accounts.Context
	routed: Routed
	identified: site_values.Identified
	reads: Reads
	item_templates: Sequence[site_values.ItemTaxTemplate] = ()
	templates: Sequence[site_values.TaxTemplate] = ()
	facts: Mapping[str, object] = field(default_factory=dict)


def _bundle_files(facts: Mapping[str, object]) -> list[dict[str, object]]:
	try:
		listed = json.loads(str(facts.get(BUNDLE_FILES_FACT) or "[]"))
	except ValueError:
		return []
	return [item for item in listed if isinstance(item, dict)] if isinstance(listed, list) else []


def _embedded(files: Sequence[Mapping[str, object]]) -> bool:
	"""Whether the e-invoice of a bundle is the one a PDF carries: the bundle has no XML file of its own."""
	return not any(item.get("role") == intake.DATA for item in files)


def _day(value: object) -> date:
	if not isinstance(value, date):
		raise ValueError("the day the document arrived is a fact the chain needs")
	return value


def _unanswered(facts: Mapping[str, object]) -> str | None:
	"""The reason the engine gave for a structure question whose answer was not needed and that gave none."""
	said = facts.get(f"{consensus.ANSWER_AS}.{UNANSWERED_KEY}")
	return str(said) if said else None


def stage(reads: Reads, facts: Mapping[str, object], given: Sequence[Given]) -> Stage:
	"""The stage between the two questions (see the module). What the engine hands over is frozen (tuples, read-only
	mappings), and the consensus reads plain lists and dictionaries, so each reading is made plain first."""
	company = str(facts[COMPANY_FACT])
	hold = facts.get(BUNDLE_HOLD_FACT)
	bundle = str(facts.get(BUNDLE_FILES_FACT) or "[]")
	thawed = [Given(item.label, plain(item.facts)) for item in given]
	printed = addressee.structures_of(thawed)
	master = reads.master_data(company) if thawed else None
	overruled = False
	if master is not None and _declared(printed, master):
		told, thawed = thawed, addressee.as_company(thawed)
		overruled = told != thawed
	differs = facts.get(TEXT_DIFFERS_FACT)
	result = consensus.settle_document(
		thawed,
		_day(facts.get(RECEIVED_FACT)),
		reads.einvoice(bundle),
		str(hold) if hold else None,
		embedded=_embedded(_bundle_files(facts)),
		text_differs=str(differs) if differs else None,
		cross_check=structure_templates.einvoice_cross_checked(facts),
		unanswered=_unanswered(facts),
	)
	made: dict[str, object] = dict(consensus_facts.facts(result))
	structure = result.structure
	if structure is not None and not thawed:
		master = reads.master_data(company)
	if result.data_source == consensus.EINVOICE:
		# The e-invoice is the data and names its buyer; readings of its page, which a cross-check asks for, only
		# compare the number, the date and the totals.
		printed, overruled = [], False
	kind = master_kind(structure, master, printed) if structure is not None else NEITHER
	if (
		result.data_source == consensus.EINVOICE
		and not made.get(ADDRESSEE_FACT)
		and kind in schema.ADDRESSEE_KINDS
	):
		made[ADDRESSEE_FACT] = kind
	made[addressee.BY_NAME_FACT] = kind == fixed_rules.COMPANY and (
		overruled or master_kind(structure, _without_further_names(master)) != kind
	)
	prepared = line_accounts.prepare(result, kind)
	match = SupplierMatch(None, supplier.MatchReason.NOT_FOUND)
	seen = None
	records: Sequence[SupplierRecord] = ()
	if structure is not None:
		records = reads.suppliers()
		match = supplier.match_supplier(schema.supplier_reading(structure), records)
		seen = duplicates.find_duplicate(structure, reads.seen(company), match.supplier or "")
	file = facts.get(FILE_FACT)
	posted = reads.posted_with(str(file), company) if file else None
	routed = route_of(result, prepared, seen, posted)
	target, ambiguous = (
		(None, ())
		if posted
		else addressee_company(structure, company, kind, reads.candidates() if structure else {}, printed)
	)
	if target:
		routed = Routed(Route.HOLD, MOVED)
	elif ambiguous:
		routed = Routed(Route.HOLD, AMBIGUOUS)
	made |= {
		"routed_company": target,
		"routing_candidates": ", ".join(ambiguous) or None,
		"document_route": routed.route.value,
		"hold_reason": routed.hold,
		"supplier": match.supplier,
		"supplier_match": match.reason.value,
		"duplicate_of": routed.duplicate_of,
		"posted_document": posted,
		"refunded_invoice": routed.refunded,
		"document_record": record.dump(record.build(result, _bundle_files(facts))),
	}
	context = line_accounts.Context()
	identified = site_values.Identified({}, ())
	items: Sequence[site_values.ItemTaxTemplate] = ()
	templates: Sequence[site_values.TaxTemplate] = ()
	ask = routed.route is Route.BOOK
	if ask:
		lines = reads.supplier_lines(match.supplier, company) if match.supplier else ()
		items = reads.item_tax_templates(company)
		templates = site_values.with_item_rates(reads.tax_templates(company), items)
		identified = site_values.identify(
			templates,
			_last_templates(lines, structure),
			_rule(reads, company, match.supplier, structure),
			_printed_rates(structure),
			next((item.tax_category for item in records if item.name == match.supplier), None),
		)
		context = line_accounts.Context(
			chart=reads.chart(company),
			supplier_lines=lines,
			company_lines=reads.company_lines(company),
			tax_templates=identified.names,
			supplier=match.supplier,
			default_account=reads.default_expense_account(company),
		)
		made |= line_accounts.request_facts(prepared, context)
	state = _State(result, prepared, context, routed, identified, reads, items, templates, {**facts, **made})
	return Stage(made, state, ask)


def _issued(structure: Mapping[str, object] | None) -> date | None:
	try:
		return date.fromisoformat(str((structure or {}).get("document", {}).get("issue_date")))  # type: ignore[union-attr]
	except ValueError:
		return None


def _rule(
	reads: Reads, company: str, supplier_name: str | None, structure: Mapping[str, object] | None
) -> str | None:
	"""The template ERPNext's Tax Rules give the supplier on the day of the document; none for an unknown supplier."""
	day = _issued(structure)
	return reads.tax_rule_template(company, supplier_name, day) if supplier_name and day else None


def _printed_rates(structure: Mapping[str, object] | None) -> frozenset[Decimal]:
	"""The rates other than 0 the VAT breakdown of the document prints."""
	rates = (
		fixed_rules.decimal_or_none(entry.get("rate"))
		for entry in (structure or {}).get("vat_breakdown") or ()  # type: ignore[union-attr]
	)
	return frozenset(rate for rate in rates if rate is not None and rate > 0)


def _last_templates(lines: Sequence[HistoryLine], structure: Mapping[str, object] | None) -> set[str]:
	"""The tax template the supplier's latest earlier lines were booked with: a template is taken from among equivalent
	ones when the supplier used it last, so that the same case compares as the same."""
	before = _issued(structure)
	if before is None:
		return set()
	latest = history.latest_tax_case(lines, before)
	return {latest} if latest else set()


def conclude(state: _State, answer: Mapping[str, object] | None, answer_as: str) -> dict[str, object]:
	"""What the second answer concludes: the fixed rules applied to it again, the gate facts of the assignment, and, for
	a document that is booked, the lines and the tax case. Without an answer the assignment is held; a document that
	is not booked has no assignment, only gates that are false."""
	assignment = line_accounts.apply_answer(
		state.prepared,
		line_accounts.answer_of(answer, answer_as) if answer is not None else None,
		state.context,
	)
	found: dict[str, object] = {key: assignment.gate[key] for key in GATE_KEYS}
	if state.routed.route is not Route.BOOK:
		return found
	case = assignment.tax_case
	template = state.identified.templates.get(case) if case else None
	missing = case if case in site_values.NEEDS_TEMPLATE and template is None else None
	concluded = found | {
		"assignment_state": assignment.state.value,
		"assignment_reason": assignment.reasons[0].code if assignment.reasons else None,
		"tax_case": assignment.tax_case,
		"tax_template": template.name if template else (NO_TAX if case == fixed_rules.NO_TAX else None),
		"tax_template_rows": _rows_json(template) if template else None,
		"tax_item_templates": _item_templates_json(template, state.item_templates) if template else None,
		"tax_template_missing": missing,
		"tax_template_source": state.identified.sources.get(case) if template and case else None,
		"tax_line_rates": _line_rates(state, assignment, case),
		"booked_lines": lines_json(assignment) if assignment.lines else None,
	}
	return concluded | _computed(state, concluded)


def _line_rates(state: _State, assignment: line_accounts.Assignment, case: str | None) -> str | None:
	"""The German rate of each line of a reverse charge (`reverse_charge.line_rates`); None for any other case."""
	if case not in plans.REVERSE_CHARGE:
		return None
	templates = {
		template.name: template
		for template in state.templates
		if case in site_values.CASES_OF.get(site_values.kind_of(template) or "", ())
	}
	before = _issued(state.result.structure)
	rates = reverse_charge.line_rates(
		assignment.lines, state.context.supplier_lines, before, templates, state.item_templates
	)
	return _dump(rates)


def _computed(state: _State, concluded: Mapping[str, object]) -> dict[str, object]:
	"""What ERPNext works out for the invoice the decision drafts (`Reads.compute_invoice`): the invoice of the facts
	as the action would make it with its default parameters, which change no tax; none where it cannot be made."""
	plan = plans.invoice({**state.facts, **concluded}, {})
	if plan["blockers"] or plan["tax_problem"]:
		return {"tax_computed": None}
	return {"tax_computed": _dump(plain(state.reads.compute_invoice(plan)))}


def _item_templates_json(
	template: site_values.TaxTemplate, candidates: Sequence[site_values.ItemTaxTemplate]
) -> str | None:
	"""The item tax template of each rate of a template whose rows carry no rate (`site_values.rates_in_accounts`) as
	JSON by rate; None where the rows carry the rates."""
	if not site_values.rates_in_accounts(template):
		return None
	return _dump(
		{
			site_values.rate_key(rate): name
			for rate, name in site_values.item_templates(template, candidates).items()
		}
	)


def _rows_json(template: site_values.TaxTemplate) -> str:
	"""The rows of a tax template as JSON, for the action that builds the tax rows of the invoice from them."""
	return _dump(
		[
			{
				"account": row.account,
				"add_deduct": row.add_deduct,
				"rate": format(row.effective, "f"),
				"row_rate": format(row.rate, "f"),
				"charge_type": row.charge_type,
				"description": row.description,
				"cost_center": row.cost_center,
			}
			for row in template.rows
		]
	)


def then(reads: Reads) -> Then:
	"""The follow-up question of `documents.structure`: the account of each line, on the site `reads`."""
	answer_as = line_accounts.ANSWER_AS

	def prepare(facts: Mapping[str, object], given: Sequence[Given]) -> Stage:
		return stage(reads, facts, given)

	def finish(state: Any, answer: Mapping[str, object] | None) -> Mapping[str, object]:
		return conclude(state, answer, answer_as)

	return Then(
		line_accounts.TEMPLATE_NAME,
		answer_as,
		line_accounts.TEMPLATE.version,
		FACTS,
		prepare,
		finish,
	)
