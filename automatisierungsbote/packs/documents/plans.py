"""What the actions of the documents pack would do, as previews without Frappe: the purchase invoice a document
becomes, the document that is attached to an invoice that exists, and the document that is filed away. A preview is
made of the facts of the decision alone, because the facts are the whole input of an action; nothing is read of the
site here.

**The invoice.** One item per line of the document, each with its account, and what the line prints kept apart: the list
price (`price_list_rate`), the discount (`discount_amount`, per unit) and the net price (`rate`), never an allowance
folded into an amount. Where quantity, price and discount do not come to exactly the net amount of the line at the
precision of a rate (two decimals), the line is one piece at its net amount and says what it printed. So is a line whose
quantity has a fraction: the unit of every item is the one unit of the rule (Nos, which ERPNext allows in whole numbers
only), and the readings do not compare the unit a line prints. A line that prints
no net amount comes to its quantity times its net price, less its allowance and plus its charge; an item never carries an
amount the document does not support. A line without a rate of its own on a document that prints exactly one VAT row
takes the rate of that row (`rate_sources`, source `vat_breakdown`). A credit note is a return: its quantities are
negative and its prices positive, the sign comes from the type of the document and never from what is printed. A
document settled without lines has one item per tax rate and account, and a note that says the lines were not taken
over.

**One item per rate.** ERPNext keeps every item at cents, so the items of a rate reproduce the base the document prints
for it when their amounts at cents add up to it. Where they do not, or where a line prints no amount at all, the draft
takes one item per VAT row at the base the document prints, with the same note, provided the bases add up to the net
total, the document has no discount or charge of its own, no line is held, every line has the rate of one row and the
lines of each row share their account, their treatment and, for a reverse charge, their German rate. Otherwise the
blocker stays (`vat_breakdown_differs`, `line_amount_missing`).

**The tax as printed.** Where a document of one VAT row and one item prints a tax one cent off its base times its rate
(and within a cent of it unrounded), the item carries the gross amount and the tax rows are included in it
(`included_in_print_rate`, `tax_included`), as ERPNext books a gross amount: it works out the net amount from the gross
and the tax as the difference, which is the tax the document prints. Only where the net amount comes back from the gross
whatever way it is rounded, and never with a row of a fixed amount (`Actual`), which ERPNext does not include in a gross
amount: the tax of an invoice of a small amount, worked out from its gross total (`from_gross`), keeps such a row where
the rates lie on the rows, and is booked from its gross total where they lie in item tax templates.

**A rounding difference.** A seller that rounds the tax of each line, or works it out of unrounded prices, prints a
tax a cent or two off the net total times the rate, and ERPNext, which taxes the net total, comes to another cent. Where
a document of one domestic rate prints such a tax, the row takes it as printed (`Actual`, with `for_rate`), as the tax
of an invoice of a small amount is taken, and the draft says so (`tax_note`, `TAX_ROUNDED`). How far off the tax may be
is `rounding_bound`; anything above is a difference and fails the totals. Only where the rate lies on the row of the
template: a row of a fixed amount does not go with item tax templates. Never for a reverse charge, whose tax the
document does not print.

**The totals.** Nothing here works out a tax or a total: the preview names the tax template, the rows and the item tax
template of each item, and ERPNext works out the rest. The site makes the invoice of the preview without saving it and
lets ERPNext compute it when the chain concludes (`chain.conclude`, the fact `tax_computed`); the preview holds what
ERPNext worked out (`worked_out`): the totals (`expected`), the tax of each rate the document prints (`tax_by_rate`)
and the tax of each account (`tax_posted`), or what ERPNext said where it could not (`computed_error`). The
check `documents.totals_reproduce` fails with both amounts where they differ from what the document prints (`totals`),
so that no rounding line is ever made to close a gap.

**What stops a draft.** A preview names, in `blockers`, what keeps the invoice from being made at all: no record, no
lines, a line held without an account, a charge or a discount of the document where the amounts cannot be worked out.
They are codes, never values.

**Accounts in doubt.** A line whose account the model is not sure of, or that takes the company's default expense
account, is an item with that account like any other, so that the draft is complete; the preview names each such line
in `account_doubts` with its account, the other accounts the model weighed and why, for the person who checks it."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from automatisierungsbote.packs.documents import consensus, credit_notes, record, site_values
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.line_accounts import RATE_LINE_NAME

DRAFT_INVOICE = "documents.draft_invoice"
ATTACH_TO_INVOICE = "documents.attach_to_invoice"
FILE_AWAY = "documents.file_away"

CENT = Decimal("0.01")
HALF_CENT = CENT / 2
UOM = "Nos"
ITEM_NAME_LENGTH = 140
NOT_TAKEN_OVER = "The lines of the document were not taken over: one line per tax rate."
TAX_ROUNDED = (
	"The tax is booked as the document prints it: it differs from the net total times the rate by a rounding "
	"difference of the seller."
)
ROUNDING_CAP = 2 * CENT
"""The most a printed tax may differ from the net total times the rate and still be a rounding difference."""
FILED_COMMENT = "Filed away by the rules: the document is a {0}, not an invoice."
POSTED_FILED_COMMENT = (
	"Filed away by the rules: a file of the same content is attached to {0}, which is posted already."
)
PROPOSAL_COMMENT = (
	"A credit note of the tax alone refers to this invoice. Its tax case is reverse charge by the seat of the issuer. "
	"This is a proposal: nothing of the invoice was changed."
)
QUEUE_FILED_COMMENT = "Not an invoice: the document is a {0}. The upload stays in the queue for a person."
QUEUE_HELD_COMMENT = "The rules read this upload and hold it for a person: {0}."
QUEUE_DELETED_COMMENT = "The draft {0} made from this upload was deleted. The upload waits for a person; the rules read it again only when a person asks."
QUEUE_FILE_DELETED = "The uploaded file was deleted on {0} by {1}."
FILE_GONE = "A file of the document was deleted, so nothing is made of it: {0}."
BOOKED_MEANWHILE = "the document is already booked as {0}"
POSTED_MEANWHILE = "a file of the same content is attached to {0}, which is posted already"
TEXTS = (
	BOOKED_MEANWHILE,
	POSTED_MEANWHILE,
	QUEUE_FILE_DELETED,
	FILE_GONE,
	NOT_TAKEN_OVER,
	TAX_ROUNDED,
	FILED_COMMENT,
	POSTED_FILED_COMMENT,
	PROPOSAL_COMMENT,
	QUEUE_FILED_COMMENT,
	QUEUE_HELD_COMMENT,
	QUEUE_DELETED_COMMENT,
)
"""The texts the actions write where a person reads them, which the site translates when it writes them."""
POSTING_DAYS = ("document_date", "received_date")

NO_RECORD = "record_missing"
NO_LINES = "no_lines"
NO_ANSWER = "answer_missing"
"""No answer to the account of each line was settled, such as where the models differ in the tax case; the reason of
the decision says why."""
LINES_HELD = "lines_held"
DOCUMENT_CHARGE = "document_charge"
RETURN_DISCOUNT = "return_discount"
DISCOUNT_SEVERAL_RATES = "document_discount_several_rates"
"""A discount of the whole document over lines of several rates: ERPNext spreads a discount of the invoice over every
item in proportion to its net amount, while the discount of an e-invoice belongs to one rate, so the tax of each rate
would not be the document's."""
NO_STRUCTURE = "structure_missing"
LINE_AMOUNT_MISSING = "line_amount_missing"
"""A line that prints neither a net amount nor a net price, where the draft cannot take one item per rate instead."""
BREAKDOWN_SOURCE = "vat_breakdown"
"""The source of the rate of a line that prints none, taken from the one VAT row of the document."""

TAX_CHANGE = "tax_change_proposal"
DUPLICATE = "duplicate"


def money(value: Decimal | None) -> str | None:
	return None if value is None else format(value, "f")


def _decimal(value: object) -> Decimal | None:
	if value is None or value == "":
		return None
	try:
		number = Decimal(str(value))
	except ArithmeticError:
		return None
	return number if number.is_finite() else None


def _cents(value: Decimal) -> Decimal:
	return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _exact(value: Decimal) -> bool:
	"""Whether a value is exactly what its two-decimal form says."""
	return _cents(value) == value


def _json(facts: Mapping[str, object], key: str) -> Any:
	try:
		return json.loads(str(facts.get(key) or "null"))
	except ValueError:
		return None


def line_net(line: Mapping[str, Any]) -> Decimal | None:
	"""The net amount of a line without its sign: as printed, else its quantity (one piece without one) times its net
	price, less its allowance and plus its charge; None where it prints neither a net amount nor a net price."""
	net = _decimal(line.get("net"))
	if net is not None:
		return abs(net)
	price = _decimal(line.get("price_list_rate"))
	if price is None:
		return None
	quantity = abs(_decimal(line.get("quantity")) or Decimal(1))
	allowance = abs(_decimal(line.get("allowance")) or Decimal(0))
	charge = abs(_decimal(line.get("charge")) or Decimal(0))
	return quantity * abs(price) - allowance + charge


def _as_printed(line: Mapping[str, Any], price: Decimal | None, allowance: Decimal, charge: Decimal) -> str:
	"""The quantity, the unit, the price, the allowance and the charge of a line as it printed them, for the description
	of an item that carries the line as one piece."""
	quantity = " ".join(str(part) for part in (line.get("quantity"), line.get("unit")) if part)
	printed = f"quantity as printed: {quantity}"
	if price is not None:
		printed = f"quantity and price as printed: {quantity} x {money(price)}"
	extras = [
		f"{name} {money(value)}" for name, value in (("allowance", allowance), ("charge", charge)) if value
	]
	return ", ".join((printed, *extras))


def _item(line: Mapping[str, Any], sign: int, uom: str) -> dict[str, object]:
	"""One item from a line of the assignment: its amounts as the invoice holds them, none where the line prints none."""
	quantity = abs(_decimal(line.get("quantity")) or Decimal(1))
	net = line_net(line)
	price = _decimal(line.get("price_list_rate"))
	allowance = abs(_decimal(line.get("allowance")) or Decimal(0))
	charge = abs(_decimal(line.get("charge")) or Decimal(0))
	notes: list[str] = []
	values: dict[str, object] = {}
	unit_discount = allowance / quantity if quantity else None
	rate: Decimal | None
	if net is None:
		rate = None
	elif quantity != quantity.to_integral_value():
		rate, quantity = net, Decimal(1)
		notes.append(_as_printed(line, price, allowance, charge))
	elif (
		price is not None
		and not charge
		and unit_discount is not None
		and _exact(price)
		and _exact(unit_discount)
		and quantity * (price - unit_discount) == net
	):
		rate = price - unit_discount
		values = {
			"price_list_rate": money(price),
			"discount_amount": money(unit_discount) if allowance else None,
		}
	elif _exact(net / quantity) and quantity * (net / quantity) == net:
		rate = net / quantity
		if allowance or charge:
			notes.append(f"list price {money(price)}, allowance {money(allowance)}, charge {money(charge)}")
	else:
		rate, quantity = net, Decimal(1)
		notes.append(_as_printed(line, price, allowance, charge))
	amount = None if rate is None else sign * quantity * rate
	description = " | ".join(part for part in (str(line.get("description") or ""), *notes) if part)
	return {
		"line": line.get("number"),
		"item_name": str(line.get("name") or "")[:ITEM_NAME_LENGTH] or f"Line {line.get('number')}",
		"description": description,
		"qty": money(sign * quantity),
		"uom": uom,
		"price_list_rate": values.get("price_list_rate"),
		"discount_amount": values.get("discount_amount"),
		"rate": money(rate),
		"amount": money(amount),
		"expense_account": line.get("account"),
		"vat_rate": line.get("vat_rate"),
		"item_tax_template": None,
		"held": line.get("held"),
	}


REVERSE_CHARGE = ("eu_goods", "eu_service_rc", "third_country_rc", "domestic_rc")
"""The tax cases that deduct the tax they add: the net effect on the totals is nil."""
STANDARD_RATE = Decimal(19)
"""The German standard rate (§ 12 Abs. 1 UStG), which a line of a reverse charge is proposed at where nothing gives it
a rate (`reverse_charge.line_rates`)."""
STANDARD_SOURCE = "standard"
RATES_MIXED = "reverse_charge_rates_mixed"
VAT_BREAKDOWN = "vat_breakdown_differs"
TAX_TEMPLATE_UNKNOWN = "tax_template_unknown"
TAX_RATE_UNKNOWN = "tax_rate_unknown"
ITEM_TAX_TEMPLATE_UNKNOWN = "item_tax_template_unknown"
REVERSE_CHARGE_VAT_PRINTED = "reverse_charge_vat_printed"
"""A reverse charge whose document shows VAT although the company owes the tax: the treatment of that VAT is for a
person to clarify, so nothing is booked and the invoice is booked by hand."""


def _row(row: Mapping[str, Any], **more: object) -> dict[str, object]:
	return {
		"account_head": row["account"],
		"description": row.get("description") or row["account"],
		"cost_center": row.get("cost_center") or None,
		"add_deduct_tax": row["add_deduct"],
		"category": "Total",
		**more,
	}


def _by_rate(rows: Sequence[Mapping[str, Any]], kind: str, rate: Decimal) -> Mapping[str, Any] | None:
	return next(
		(row for row in rows if row["add_deduct"] == kind and _decimal(row.get("rate")) == rate), None
	)


@dataclass
class Taxes:
	"""The tax of an invoice: its rows, the tax the document prints for them (None where it is not known), what is wrong
	with them as a code and a detail, what blocks the invoice, for each rate the tax the document prints, the item tax
	template of each rate where the company carries its rates that way, and whether the rows take the tax as printed
	(`Actual`) because one template cannot rate the lines differently."""

	rows: list[dict[str, object]]
	vat: Decimal | None
	problem: tuple[str, str] | None = None
	blockers: list[str] = field(default_factory=list)
	by_rate: list[dict[str, str]] = field(default_factory=list)
	item_templates: dict[str, str] = field(default_factory=dict)
	as_printed: bool = False
	per_item: list[str] = field(default_factory=list)
	"""The item tax template of each item, in their order, where the rate of an item is not the one it prints."""
	sources: list[dict[str, str]] = field(default_factory=list)
	"""The German rate of each line of a reverse charge and where it comes from."""
	from_gross: bool = False
	"""Whether the tax is the one worked out from the gross total of an invoice of a small amount, which prints none."""


def _net_of_rate(items: Sequence[Mapping[str, Any]], rate: Decimal) -> Decimal | None:
	"""What the items of a rate come to as ERPNext keeps them, each at cents; None where an item lies at exactly half a
	cent, which ERPNext may round either way."""
	total = Decimal(0)
	for item in items:
		amount = _decimal(item.get("amount"))
		if amount is None or _decimal(item.get("vat_rate")) != rate:
			continue
		if amount.copy_abs() % CENT == HALF_CENT:
			return None
		total += _cents(amount)
	return total


def taxes(
	facts: Mapping[str, object],
	parameters: Mapping[str, object],
	structure: Mapping[str, Any],
	items: Sequence[Mapping[str, Any]],
	sign: int,
	allowance: bool,
	from_gross: bool = False,
) -> Taxes:
	"""The tax rows of the invoice and what goes with them.

	A document without tax needs no row. Where the company carries the rates on the rows of its template, a document with
	domestic tax at one rate gets the row of the template that adds that rate, and ERPNext works out its tax; a document
	at several rates gets one row per rate at the tax the document prints for it (`Actual`), because one template cannot
	rate the lines differently, and a person confirms it. Where the company carries its rates in an item tax template per
	rate (the rows of its template name the accounts and have no rate), the rows of the template stand and each item gets
	the item tax template of its rate. A reverse charge prints the rate 0: each line gets the item tax template of its
	German rate (`tax_line_rates`, the standard rate where nothing gives one), or where the rates lie on the rows, the
	rows of the template at the one rate of its lines; they add and deduct the same tax. The items of a rate must add up
	to what the document taxes at it.

	Where no template was identified for the tax case, or none has a row or an item tax template for a rate, there is no
	row, the tax is not known, and the invoice is not made: a draft whose tax is nil because something was not found
	would be a wrong booking.

	The tax of an invoice of a small amount, which the consensus worked out from the gross total (`from_gross`), is taken
	as it is (`Actual`) where the rates lie on the rows, because ERPNext working it out from the net total may come to a
	cent more or less; a person confirms it either way.

	A reverse charge whose document shows VAT other than 0 gets no rows and is not made (`REVERSE_CHARGE_VAT_PRINTED`,
	with the net, the tax and the amount payable as printed): German VAT a seller shows although the company owes the tax
	is owed by the seller (§ 14c Abs. 1 UStG) and can be corrected by a corrected invoice, and how a foreign seller's own
	VAT is treated is for the company's tax adviser, so nothing is booked."""
	case = facts.get("tax_case")
	if not case or case == "no_tax":
		return Taxes([], Decimal(0))
	if case in REVERSE_CHARGE and _vat_printed(structure):
		return Taxes([], None, (REVERSE_CHARGE_VAT_PRINTED, _printed_totals(structure)))
	if facts.get("tax_template_missing"):
		return Taxes([], None, (TAX_TEMPLATE_UNKNOWN, str(facts["tax_template_missing"])))
	rows = _json(facts, "tax_template_rows") or []
	mapped = _json(facts, "tax_item_templates")
	by_item = mapped if isinstance(mapped, dict) else None
	if case in REVERSE_CHARGE:
		return _reverse_charge(rows, by_item, items, _json(facts, "tax_line_rates"))
	return _domestic(rows, by_item, structure, items, sign, allowance, from_gross)


def _vat_printed(structure: Mapping[str, Any]) -> bool:
	"""Whether the document shows VAT: a VAT row or the VAT total with an amount other than 0."""
	amounts = [row.get("tax_amount") for row in structure.get("vat_breakdown") or ()]
	amounts.append((structure.get("totals") or {}).get("total_vat"))
	return any(_decimal(amount) for amount in amounts)


def _printed_totals(structure: Mapping[str, Any]) -> str:
	"""The net total, the VAT total and the gross total as the document prints them, without sign, each with the
	currency of the document."""
	totals = structure.get("totals") or {}
	currency = str((structure.get("document") or {}).get("currency") or "")
	found = (_decimal(totals.get(key)) for key in ("total_net", "total_vat", "total_gross"))
	return " / ".join(
		" ".join(part for part in (money(abs(value)) if value is not None else "-", currency) if part)
		for value in found
	)


def _german_rates(items: Sequence[Mapping[str, Any]], given: object) -> list[dict[str, str]]:
	"""The German rate of each item of a reverse charge and where it comes from: what the chain found for its line, else
	the standard rate (`STANDARD_SOURCE`)."""
	found = {
		str(entry.get("line")): entry
		for entry in (given if isinstance(given, list) else ())
		if isinstance(entry, dict)
	}
	rates = []
	for item in items:
		entry = found.get(str(item.get("line"))) or {}
		rate = _decimal(entry.get("rate"))
		rates.append(
			{
				"line": str(item.get("line")),
				"rate": site_values.rate_key(rate if rate is not None else STANDARD_RATE),
				"source": str(entry.get("source")) if rate is not None else STANDARD_SOURCE,
			}
		)
	return rates


def _reverse_charge(
	rows: Sequence[Mapping[str, Any]],
	by_item: Mapping[str, str] | None,
	items: Sequence[Mapping[str, Any]],
	given: object,
) -> Taxes:
	"""The rows of a reverse charge and the item tax template of each item, at the German rate of each line."""
	sources = _german_rates(items, given)
	rates = [entry["rate"] for entry in sources]
	if by_item is None:
		distinct = sorted(set(rates), key=Decimal, reverse=True)
		if len(distinct) > 1:
			return Taxes([], None, (RATES_MIXED, ", ".join(distinct)), sources=sources)
		rate = Decimal(distinct[0]) if distinct else STANDARD_RATE
		kept = [row for row in rows if _decimal(row.get("rate")) == rate]
		if len({row["add_deduct"] for row in kept}) != 2:
			return Taxes([], None, (TAX_RATE_UNKNOWN, format(rate, "f")), sources=sources)
		built = [_row(row, charge_type=row["charge_type"], rate=row["rate"]) for row in kept]
		return Taxes(built, Decimal(0), sources=sources)
	missing = next((rate for rate in rates if rate not in by_item), None)
	if missing is not None:
		return Taxes([], None, (ITEM_TAX_TEMPLATE_UNKNOWN, missing), sources=sources)
	built = [_row(row, charge_type=row["charge_type"], rate=row["row_rate"]) for row in rows]
	return Taxes(built, Decimal(0), per_item=[by_item[rate] for rate in rates], sources=sources)


def _domestic(
	rows: Sequence[Mapping[str, Any]],
	by_item: Mapping[str, str] | None,
	structure: Mapping[str, Any],
	items: Sequence[Mapping[str, Any]],
	sign: int,
	allowance: bool,
	from_gross: bool,
) -> Taxes:
	found = Taxes([], Decimal(0), from_gross=from_gross)
	adds = [row for row in rows if row["add_deduct"] == "Add"]
	taxed = [
		entry
		for entry in structure.get("vat_breakdown") or ()
		if (_decimal(entry.get("rate")) or Decimal(0)) > 0
	]
	for entry in taxed:
		rate = _decimal(entry.get("rate")) or Decimal(0)
		template_row = _by_rate(rows, "Add", rate)
		if template_row is None:
			return Taxes([], None, (TAX_RATE_UNKNOWN, format(rate, "f")))
		key = site_values.rate_key(rate)
		if by_item is not None and key not in by_item:
			return Taxes([], None, (ITEM_TAX_TEMPLATE_UNKNOWN, format(rate, "f")))
		printed = sign * abs(_decimal(entry.get("tax_amount")) or Decimal(0))
		net = _net_of_rate(items, rate)
		base = abs(_decimal(entry.get("taxable_amount")) or Decimal(0))
		if items and not allowance and (net is None or abs(net) != base):
			found.blockers.append(VAT_BREAKDOWN)
		found.by_rate.append({"rate": key, "printed": money(printed)})  # type: ignore[dict-item]
		found.vat = (found.vat or Decimal(0)) + printed
		if by_item is not None:
			found.item_templates[key] = by_item[key]
		elif len(taxed) == 1 and not from_gross:
			found.rows.append(_row(template_row, charge_type="On Net Total", rate=template_row["rate"]))
		elif from_gross:
			found.rows.append(
				_row(template_row, charge_type="Actual", tax_amount=money(printed), for_rate=key)
			)
		else:
			found.as_printed = True
			found.rows.append(
				_row(template_row, charge_type="Actual", tax_amount=money(printed), for_rate=key)
			)
	if by_item is not None and found.by_rate:
		found.rows = [_row(row, charge_type=row["charge_type"], rate=row["row_rate"]) for row in adds]
	return found


def worked_out(preview: Mapping[str, Any], computed: Mapping[str, Any]) -> dict[str, object]:
	"""What ERPNext worked out for the invoice of a preview, as the preview holds it: `computed` has the totals (`net`,
	`vat`, `gross`), the tax of each rate (`by_rate`) and the tax of each account (`rows`, each with `account`,
	`add_deduct` and `amount`), all as text. A rate the document prints and ERPNext gives no tax is worked out at 0."""
	by_rate = computed.get("by_rate") or {}
	return {
		"expected": {key: computed[key] for key in ("net", "vat", "gross")},
		"tax_by_rate": [
			{**entry, "worked": by_rate.get(entry["rate"], "0.00")}
			for entry in preview.get("tax_by_rate") or ()
		],
		"tax_posted": [dict(row) for row in computed.get("rows") or ()],
	}


def _files(facts: Mapping[str, object]) -> list[dict[str, str]]:
	listed = _json(facts, "bundle_files")
	return [
		{"file": str(item.get("file")), "name": str(item.get("name")), "role": str(item.get("role"))}
		for item in (listed if isinstance(listed, list) else ())
		if isinstance(item, dict)
	]


def _posting_day(
	structure: Mapping[str, Any], facts: Mapping[str, object], parameters: Mapping[str, object]
) -> str | None:
	if parameters.get("post_on_receipt") is True:
		received = facts.get("document_received")
		return received.isoformat() if hasattr(received, "isoformat") else None
	return str(structure["document"].get("issue_date") or "") or None


def _take_printed_rate(
	structure: Mapping[str, Any], items: Sequence[dict[str, object]]
) -> list[dict[str, str]]:
	"""Gives each item without a rate of its own the rate of the one VAT row the document prints, and says where it comes
	from; nothing where the document prints another number of rows."""
	rows = structure.get("vat_breakdown") or ()
	rate = _decimal(rows[0].get("rate")) if len(rows) == 1 else None
	if rate is None:
		return []
	key = site_values.rate_key(rate)
	taken = []
	for item in items:
		if _decimal(item.get("vat_rate")) is None:
			item["vat_rate"] = key
			taken.append({"line": str(item.get("line")), "rate": key, "source": BREAKDOWN_SOURCE})
	return taken


def _rows_of(structure: Mapping[str, Any]) -> list[tuple[Decimal, Decimal]] | None:
	"""The rate and the base of each VAT row, where every row gives both, no rate comes twice and the bases add up to
	the net total; None otherwise."""
	found = [
		(_decimal(row.get("rate")), _decimal(row.get("taxable_amount")))
		for row in structure.get("vat_breakdown") or ()
	]
	net = _decimal((structure.get("totals") or {}).get("total_net"))
	if not found or net is None or any(rate is None or base is None for rate, base in found):
		return None
	if len({rate for rate, _base in found}) != len(found):
		return None
	if sum((abs(base) for _rate, base in found), Decimal(0)) != abs(net):  # type: ignore[arg-type]
		return None
	return found  # type: ignore[return-value]


def _per_rate(
	facts: Mapping[str, object],
	structure: Mapping[str, Any],
	items: Sequence[Mapping[str, Any]],
	lines: Sequence[Mapping[str, Any]],
	sign: int,
	uom: str,
) -> list[dict[str, object]] | None:
	"""One item per VAT row at the base the document prints, for the lines of a document that do not give items that
	reproduce it (see the module); None where that is not safe."""
	totals = structure.get("totals") or {}
	if _decimal(totals.get("allowances")) or _decimal(totals.get("charges")):
		return None
	rows = _rows_of(structure)
	if rows is None:
		return None
	given = _json(facts, "tax_line_rates")
	german = {
		str(entry.get("line")): (entry.get("rate"), entry.get("source"))
		for entry in (given if isinstance(given, list) else ())
		if isinstance(entry, dict)
	}
	groups: dict[Decimal, list[Mapping[str, Any]]] = {rate: [] for rate, _base in rows}
	for item, line in zip(items, lines, strict=True):
		rate = _decimal(item.get("vat_rate"))
		if item.get("held") or not item.get("expense_account") or rate not in groups:
			return None
		groups[rate].append(line)
	made = []
	for rate, base in rows:
		members = groups[rate]
		alike = {
			(line.get("account"), line.get("treatment"), german.get(str(line.get("number"))))
			for line in members
		}
		if len(alike) != 1:
			return None
		key = site_values.rate_key(rate)
		names = "; ".join(str(line["name"]) for line in members if line.get("name"))
		made.append(
			_item(
				{
					"number": members[0].get("number"),
					"name": RATE_LINE_NAME.format(rate=key),
					"description": names,
					"quantity": "1",
					"net": format(abs(base), "f"),
					"vat_rate": key,
					"account": members[0].get("account"),
				},
				sign,
				uom,
			)
		)
	return made


def _include_tax(
	case: object, structure: Mapping[str, Any], items: Sequence[dict[str, object]], tax: Taxes, sign: int
) -> bool:
	"""Makes the one item of a document of one VAT row carry its gross amount, with the tax rows included in it, where
	the document prints a tax one cent off its base times its rate (see the module); whether it did."""
	rows = structure.get("vat_breakdown") or ()
	totals = structure.get("totals") or {}
	if case in REVERSE_CHARGE or not tax.rows or tax.as_printed or tax.problem or tax.blockers:
		return False
	if any(row.get("charge_type") == "Actual" for row in tax.rows):
		return False
	if (
		len(rows) != 1
		or len(items) != 1
		or _decimal(totals.get("allowances"))
		or _decimal(totals.get("charges"))
	):
		return False
	rate, base, printed = (_decimal(rows[0].get(key)) for key in ("rate", "taxable_amount", "tax_amount"))
	item = items[0]
	amount = _decimal(item.get("amount"))
	if rate is None or base is None or printed is None or amount is None or rate <= 0:
		return False
	base, printed = abs(base), abs(printed)
	if _decimal(item.get("vat_rate")) != rate or _cents(abs(amount)) != base:
		return False
	exact = base * rate / 100
	if printed == _cents(exact) or abs(printed - exact) > CENT:
		return False
	gross = base + printed
	if abs(gross * 100 / (100 + rate) - base) >= HALF_CENT:
		return False
	if abs(_decimal(item.get("qty")) or Decimal(1)) != 1:
		item["description"] = " | ".join(
			part
			for part in (
				str(item.get("description") or ""),
				f"quantity and price as printed: {item.get('qty')} x {item.get('rate')}",
			)
			if part
		)
	item.update(
		qty=money(Decimal(sign)),
		price_list_rate=None,
		discount_amount=None,
		rate=money(gross),
		amount=money(sign * gross),
		net_amount=money(sign * base),
	)
	for row in tax.rows:
		row["included_in_print_rate"] = 1
	return True


def rounding_bound(lines: int) -> Decimal:
	"""How far the tax a document prints for a rate may lie from its base times the rate, at cents, and still be a
	rounding difference. The tax of a line rounded to cents is at most half a cent off, so the taxes of `lines` lines
	add up to at most that many half cents off the exact tax, and the exact tax is at most half a cent off its own
	rounding: one cent for one or two lines, two cents from three lines on, and never more (`ROUNDING_CAP`), so that a
	document of many lines does not get a wider bound than a rounding explains."""
	return min(ROUNDING_CAP, max(1, (lines + 1) // 2) * CENT)


def _take_printed_tax(
	case: object, structure: Mapping[str, Any], items: Sequence[Mapping[str, Any]], tax: Taxes, sign: int
) -> bool:
	"""Makes the one tax row of a document of one domestic rate a row of the tax the document prints, where that tax is
	a rounding difference off its base times the rate (see the module); whether it did. `items` are the lines of the
	document, whose number at the rate gives the bound; a line of an amount of 0.00 has no tax to round and does not
	count, one that prints no amount does."""
	if case in REVERSE_CHARGE or tax.problem or tax.as_printed or tax.from_gross:
		return False
	if len(tax.rows) != 1 or tax.rows[0].get("charge_type") != "On Net Total":
		return False
	totals = structure.get("totals") or {}
	taxed = [
		row for row in structure.get("vat_breakdown") or () if (_decimal(row.get("rate")) or Decimal(0)) > 0
	]
	if len(taxed) != 1 or _decimal(totals.get("allowances")) or _decimal(totals.get("charges")):
		return False
	rate, base, printed = (_decimal(taxed[0].get(key)) for key in ("rate", "taxable_amount", "tax_amount"))
	if rate is None or base is None or printed is None:
		return False
	gap = abs(abs(printed) - _cents(abs(base) * rate / 100))
	lines = sum(
		1
		for item in items
		if _decimal(item.get("vat_rate")) == rate and _decimal(item.get("amount")) != Decimal(0)
	)
	if not 0 < gap <= rounding_bound(lines):
		return False
	row = tax.rows[0]
	del row["rate"]
	row.update(
		charge_type="Actual", tax_amount=money(sign * abs(printed)), for_rate=site_values.rate_key(rate)
	)
	return True


def invoice(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The purchase invoice a document becomes, from the facts of its decision and the parameters of the rule."""
	found = _json(facts, "document_record")
	blockers: list[str] = []
	preview: dict[str, object] = {
		"action": DRAFT_INVOICE,
		"company": facts.get("document_company"),
		"supplier": facts.get("supplier"),
		"supplier_match": facts.get("supplier_match"),
		"tax_case": facts.get("tax_case"),
		"tax_template": None if facts.get("tax_template") == NO_TAX else facts.get("tax_template"),
		"files": _files(facts),
		"proposal_only": parameters.get("proposal_only") is True,
	}
	if not isinstance(found, dict) or not isinstance(found.get("document"), dict):
		return preview | {"blockers": [NO_RECORD], "items": []}
	structure = found["document"]
	sign = credit_notes.document_sign(str(structure["document"].get("type") or "")) or 1
	listed = _json(facts, "booked_lines")
	lines = [line for line in (listed if isinstance(listed, list) else ()) if isinstance(line, dict)]
	uom = str(parameters.get("uom") or UOM)
	items = [_item(line, sign, uom) for line in lines]
	case = facts.get("tax_case")
	taken = _take_printed_rate(structure, items) if case not in REVERSE_CHARGE else []
	totals = structure["totals"]
	allowances, charges = (
		_decimal(totals.get("allowances")) or Decimal(0),
		_decimal(totals.get("charges")) or Decimal(0),
	)
	from_rates = bool(found.get("rate_lines")) and found.get("state") == "settled_without_lines"
	overrides = found.get("overrides")
	from_gross = isinstance(overrides, dict) and overrides.get("totals.total_vat") == consensus.FROM_GROSS
	tax = taxes(facts, parameters, structure, items, sign, bool(allowances), from_gross)
	missing = any(item["amount"] is None for item in items)
	printed_lines = items
	per_rate = (
		_per_rate(facts, structure, items, lines, sign, uom)
		if items and not from_rates and (missing or VAT_BREAKDOWN in tax.blockers)
		else None
	)
	if per_rate is not None:
		items, taken, missing = per_rate, [], False
		tax = taxes(facts, parameters, structure, items, sign, bool(allowances), from_gross)
	if not items:
		blockers.append(NO_ANSWER if facts.get("assignment_reason") == NO_ANSWER else NO_LINES)
	if any(not item["expense_account"] for item in items):
		blockers.append(LINES_HELD)
	if missing:
		blockers.append(LINE_AMOUNT_MISSING)
	if charges and not from_rates:
		blockers.append(DOCUMENT_CHARGE)
	if allowances and sign < 0:
		blockers.append(RETURN_DISCOUNT)
	if allowances and len({_decimal(item.get("vat_rate")) for item in items}) > 1:
		blockers.append(DISCOUNT_SEVERAL_RATES)
	signed = credit_notes.signed_totals(structure) or {}
	blockers += tax.blockers
	for index, item in enumerate(items):
		rate = _decimal(item.get("vat_rate"))
		item["item_tax_template"] = (
			tax.per_item[index]
			if tax.per_item
			else (tax.item_templates.get(site_values.rate_key(rate)) if rate is not None else None)
		)
	included = not blockers and _include_tax(case, structure, items, tax, sign)
	rounded = not blockers and not included and _take_printed_tax(case, structure, printed_lines, tax, sign)
	posting = _posting_day(structure, facts, parameters)
	payment = structure.get("payment") or {}
	taken_per_rate = from_rates or per_rate is not None
	made = preview | {
		"bill_no": structure["document"].get("number"),
		"bill_date": structure["document"].get("issue_date"),
		"posting_date": posting,
		"due_date": payment.get("due_date") or posting,
		"currency": structure["document"].get("currency"),
		"is_return": 1 if sign < 0 else 0,
		"tax_rows": tax.rows,
		"tax_by_rate": tax.by_rate,
		"tax_problem": {"code": tax.problem[0], "detail": tax.problem[1]} if tax.problem else None,
		"items": items,
		"lines_from": "tax_rates" if taken_per_rate else "lines",
		"discount_amount": money(allowances) if allowances and sign > 0 else None,
		"totals": {
			"net": money(signed.get("total_net")),
			"vat": money(signed.get("total_vat")),
			"gross": money(signed.get("total_gross")),
		},
		"expected": None,
		"tax_as_printed": tax.as_printed,
		"tax_included": included,
		"tax_from_gross": tax.from_gross,
		"rate_sources": tax.sources or taken,
		"remarks": str(payment.get("terms_text") or ""),
		"note": NOT_TAKEN_OVER if taken_per_rate else None,
		"record": record.dump(found),
		"blockers": blockers,
		"account_doubts": account_doubts(lines),
	}
	if rounded:
		made["tax_note"] = TAX_ROUNDED
	computed = _json(facts, "tax_computed")
	if isinstance(computed, dict) and computed.get("error"):
		return made | {"computed_error": str(computed["error"])}
	if isinstance(computed, dict):
		return made | worked_out(made, computed)
	return made


def account_doubts(lines: Sequence[Mapping[str, Any]]) -> list[dict[str, object]]:
	"""The lines of the assignment whose account needs a person: the number and name of each, the account the draft
	takes, why it needs a person (`line_accounts.DoubtCode`), the other accounts the model weighed, and for the default
	expense account why the answer gave none that could be used, and where the models answered the line differently,
	what each said."""
	return [
		{
			"line": line.get("number"),
			"name": line.get("name"),
			"account": line.get("account"),
			"doubt": line["doubt"],
			"candidates": list(line.get("candidates") or ()),
			"reason": line.get("doubt_reason"),
			"models": list(line.get("models") or ()),
		}
		for line in lines
		if line.get("doubt")
	]


def attachment(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""A document attached to an invoice that exists: the copy of an invoice, the same invoice in another form, the
	receipt of a refund that prints the number of its credit note, or a credit note of the tax alone, which only proposes
	the tax case at the invoice it names. Nothing of the invoice is changed."""
	route = facts.get("document_route")
	proposal = route == "propose_tax_change"
	found = _json(facts, "document_record") or {}
	return {
		"action": ATTACH_TO_INVOICE,
		"company": facts.get("document_company"),
		"kind": TAX_CHANGE if proposal else DUPLICATE,
		"target": facts.get("duplicate_of"),
		"refunded_invoice": facts.get("refunded_invoice"),
		"supplier": facts.get("supplier"),
		"tax_case": facts.get("tax_case"),
		"files": _files(facts),
		"record": record.dump(found) if found else None,
		"blockers": [],
	}


def filing(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""A document that is no invoice, or whose file is attached to a posted document already, moved out of the intake
	with its reason; nothing is booked."""
	return {
		"action": FILE_AWAY,
		"company": facts.get("document_company"),
		"document_type": str(facts.get("document_type") or "other"),
		"posted_document": facts.get("posted_document"),
		"files": _files(facts),
		"blockers": [],
	}
