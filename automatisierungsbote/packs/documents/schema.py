"""The structure of a business document, defined once, without Frappe and without a model.

`SPEC` is the one definition. It follows the semantic model of the e-invoice standard EN 16931 and adds what only a
reading of a printed document can say: who the document is addressed to (`addressee`), the role of each bank account
the document prints, the account that is debited (`payment.debited_iban`), what the reading doubts (`uncertain`) and
the further documents the same file holds (`documents`). Everything else is derived from it:

- the sections and lists the e-invoice reader fills (`SECTIONS`, `SECTION_LISTS`, `LISTS`, `complete`);
- the answer a model step reads (`record`), whose instructions list every field with its description and show the
  shape of the answer;
- the checks of a reading (`reading_checks.py` walks the leaves by their kind);
- how two readings are compared (`Leaf.kind`, `Leaf.soft` and `PAIRING`).

Every value of the structure is a string and "" says the document does not carry it, so that a reading of the printed
document and an e-invoice compare field by field. Amounts and quantities are plain decimal numbers with their sign,
dates are ISO dates, and the codes of the e-invoice are mapped to the words of `TYPES`, `CATEGORIES` and `MEANS`."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from automatisierungsbote.core import questions
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.packs.documents.supplier import SupplierReading

TYPES = (
	"invoice",
	"credit_note",
	"correction",
	"proforma",
	"order_confirmation",
	"receipt",
	"reminder",
	"other",
)
CATEGORIES = (
	"standard",
	"reduced",
	"zero",
	"exempt",
	"reverse_charge",
	"intra_community",
	"export",
	"not_subject",
)
MEANS = ("transfer", "direct_debit", "card", "cash", "paypal", "other")
STATUSES = ("paid", "debit_announced", "payable")
ADDRESSEE_KINDS = ("company", "other_group_entity", "person", "other_business", "not_printed")
ACCOUNT_ROLES = ("payee", "debited_own_account", "other")
"""The closed lists of the structure."""

# UNTDID 1001 document type codes -> the word of the structure; any other code is "other".
DOCUMENT_TYPES = {
	"380": "invoice",
	"389": "invoice",
	"326": "invoice",
	"383": "invoice",
	"386": "invoice",
	"751": "invoice",
	"384": "correction",
	"381": "credit_note",
	"261": "credit_note",
	"262": "credit_note",
	"296": "credit_note",
	"308": "credit_note",
	"81": "credit_note",
	"83": "credit_note",
	"532": "credit_note",
	"325": "proforma",
}
# UNTDID 5305 VAT category codes -> the word of the structure; a code that is not here stays empty.
VAT_CATEGORIES = {
	"S": "standard",
	"L": "standard",
	"M": "standard",
	"Z": "zero",
	"E": "exempt",
	"AE": "reverse_charge",
	"K": "intra_community",
	"G": "export",
	"O": "not_subject",
}
# UNTDID 4461 payment means codes -> how the invoice is paid. A code that is not here ("not defined", "mutually
# defined", a standing agreement, clearing between partners) says nothing, and `means_undefined` of the meta data
# of an e-invoice records that the invoice carried codes but none of them says it.
PAYMENT_MEANS = {
	"2": "transfer",
	"3": "direct_debit",
	"10": "cash",
	"20": "other",
	"30": "transfer",
	"31": "transfer",
	"42": "transfer",
	"48": "card",
	"49": "direct_debit",
	"54": "card",
	"55": "card",
	"58": "transfer",
	"59": "direct_debit",
}

MAX_LINES = 500
MAX_ROWS = 50
MAX_ACCOUNTS = 20
MAX_NOTES = 50
MAX_UNCERTAIN = 100
MAX_FURTHER = 50
"""How many entries the lists of an answer may have."""


class Kind(StrEnum):
	"""What a value is, which decides how it is compared, checked and described."""

	TEXT = "text"
	ID = "id"
	AMOUNT = "amount"
	QUANTITY = "qty"
	RATE = "rate"
	DATE = "date"
	COUNTRY = "country"
	IBAN = "iban"
	BIC = "bic"
	EMAIL = "email"
	PHONE = "phone"
	VAT_ID = "vatid"
	CURRENCY = "currency"
	UNIT = "unit"
	ENUM = "enum"


@dataclass(frozen=True)
class Leaf:
	"""A value: its kind, what it is (a sentence of the instructions), the words it may be where it is closed
	(`Kind.ENUM`, and only then), and whether the e-invoice has no place for it (`soft`), so that a value it lacks is
	not an extra one."""

	kind: Kind
	description: str
	values: tuple[str, ...] | None = None
	soft: bool = False


@dataclass(frozen=True)
class Many:
	"""A list of objects, the fields of each entry, what it holds, how many entries it may have, and how the entries
	of two readings are paired (`PAIRING`)."""

	item: Mapping[str, Leaf]
	description: str
	pairing: str | None = None
	max_items: int = MAX_ROWS


type Node = Leaf | Many | Mapping[str, "Node"]


def _address() -> dict[str, Leaf]:
	return {
		"street": Leaf(Kind.TEXT, "street and house number"),
		"address_line_2": Leaf(
			Kind.TEXT, "further address lines (c/o, building, floor, P.O. box), joined by a space"
		),
		"postcode": Leaf(Kind.ID, "postal code"),
		"city": Leaf(Kind.TEXT, "city"),
		"country": Leaf(Kind.COUNTRY, "the country, only if the address prints one (as a code or as a name)"),
	}


SPEC: dict[str, Node] = {
	"document": {
		"number": Leaf(
			Kind.ID,
			"the document's own number (invoice or credit note number), never a customer, order or reference number",
		),
		"issue_date": Leaf(Kind.DATE, "the date the document was issued"),
		"type": Leaf(Kind.ENUM, "what the document is", TYPES),
		"currency": Leaf(Kind.CURRENCY, "the currency of the document"),
		"buyer_reference": Leaf(
			Kind.ID, "the buyer's reference, routing identifier or cost centre as printed"
		),
		"order_reference": Leaf(Kind.ID, "the buyer's order number"),
		"contract_reference": Leaf(Kind.ID, "the contract or agreement number"),
		"preceding_invoice_number": Leaf(
			Kind.ID, "for a credit note or correction: the number of the invoice it refers to"
		),
		"preceding_invoice_date": Leaf(Kind.DATE, "the date of that invoice"),
		"delivery_date": Leaf(Kind.DATE, "a single date of delivery or service"),
		"period_start": Leaf(Kind.DATE, "the first day of the invoiced period"),
		"period_end": Leaf(Kind.DATE, "the last day of the invoiced period"),
		"notes": Many(
			{"text": Leaf(Kind.TEXT, "one free-text remark")},
			"remarks that belong to no other field, one entry each; no letterhead, page numbers or register footer",
			"text",
			MAX_NOTES,
		),
	},
	"seller": {
		"name": Leaf(
			Kind.TEXT,
			"the legal name of the party that issued the document (on a marketplace invoice, the seller of record)",
		),
		"trading_name": Leaf(Kind.TEXT, "the trading name or brand where it differs from the legal name"),
		**_address(),
		"vat_id": Leaf(Kind.VAT_ID, "the VAT identification number, with its country prefix"),
		"tax_number": Leaf(Kind.ID, "the national tax number, not the VAT ID"),
		"registration": Leaf(
			Kind.TEXT, "the commercial register and number and the legal form details as printed"
		),
		"contact_name": Leaf(Kind.TEXT, "the contact person"),
		"email": Leaf(Kind.EMAIL, "the seller's e-mail address"),
		"phone": Leaf(Kind.PHONE, "the seller's telephone number"),
	},
	"buyer": {
		"name": Leaf(Kind.TEXT, "the name of the invoice recipient as printed"),
		**_address(),
		"vat_id": Leaf(Kind.VAT_ID, "the buyer's VAT identification number"),
		"customer_number": Leaf(Kind.ID, "the customer number the seller gave the buyer"),
	},
	"addressee": {
		"kind": Leaf(
			Kind.ENUM,
			"who the document is addressed to, decided by comparing the printed addressee with the company master "
			"data: company is the company; other_group_entity another entity of its group; person a natural person, "
			"also at a private address; other_business any other business; not_printed when no addressee is printed",
			ADDRESSEE_KINDS,
			soft=True,
		),
		"name_as_printed": Leaf(Kind.TEXT, "the addressee's name exactly as printed", soft=True),
		"evidence": Leaf(
			Kind.TEXT, "the printed line, a name or an address line, the decision rests on", soft=True
		),
	},
	"payee": {
		"name": Leaf(Kind.TEXT, "only if payment goes to a party other than the seller: its name"),
		"identifier": Leaf(Kind.ID, "that party's identifier as printed"),
	},
	"delivery": {
		"name": Leaf(Kind.TEXT, "only if a delivery address different from the buyer's is printed: its name"),
		**_address(),
	},
	"payment": {
		"means": Leaf(Kind.ENUM, "how the document says it is paid", MEANS),
		"status": Leaf(
			Kind.ENUM,
			"paid when stated as already paid; debit_announced when the amount will be debited; payable when it is "
			"to be transferred",
			STATUSES,
			soft=True,
		),
		"status_text": Leaf(
			Kind.TEXT, "the printed statement that the amount is paid or will be debited", soft=True
		),
		"accounts": Many(
			{
				"iban": Leaf(Kind.IBAN, "the IBAN exactly as printed, in full"),
				"bic": Leaf(Kind.BIC, "the BIC or SWIFT code"),
				"account_holder": Leaf(Kind.TEXT, "the account holder"),
				"bank_name": Leaf(Kind.TEXT, "the bank's name", soft=True),
				"role": Leaf(
					Kind.ENUM,
					"payee is the account of the seller or payee that the amount is transferred to; "
					"debited_own_account an account of the company in its master data that is debited or receives a "
					"refund; other any other account",
					ACCOUNT_ROLES,
					soft=True,
				),
			},
			"every bank account the document prints, one entry each, the company's own accounts too",
			"iban",
			MAX_ACCOUNTS,
		),
		"mandate_reference": Leaf(Kind.ID, "the SEPA direct debit mandate reference"),
		"creditor_identifier": Leaf(Kind.ID, "the SEPA creditor identifier"),
		"debited_iban": Leaf(
			Kind.IBAN,
			"for a direct debit: the IBAN of the customer's account that will be debited, as printed; never the "
			"seller's own account",
		),
		"payment_reference": Leaf(Kind.TEXT, "the payment reference to quote"),
		"terms_text": Leaf(Kind.TEXT, "the payment terms as printed (net days, wording of a discount)"),
		"due_date": Leaf(Kind.DATE, "the due date"),
		"discount_percent": Leaf(Kind.RATE, "the early-payment discount in percent"),
		"discount_days": Leaf(Kind.QUANTITY, "the days within which the discount applies"),
		"discount_amount": Leaf(Kind.AMOUNT, "the discount amount, if printed"),
		"discount_date": Leaf(Kind.DATE, "the last day for the discount, if printed"),
	},
	"totals": {
		"sum_of_line_net": Leaf(Kind.AMOUNT, "the sum of the net amounts of the lines"),
		"allowances": Leaf(Kind.AMOUNT, "the total of the document-level allowances and discounts"),
		"charges": Leaf(Kind.AMOUNT, "the total of the document-level charges, such as shipping or fees"),
		"total_net": Leaf(Kind.AMOUNT, "the total without VAT"),
		"total_vat": Leaf(Kind.AMOUNT, "the total VAT"),
		"total_gross": Leaf(Kind.AMOUNT, "the total including VAT"),
		"prepaid": Leaf(Kind.AMOUNT, "the amount already paid"),
		"rounding": Leaf(Kind.AMOUNT, "the rounding amount"),
		"amount_due": Leaf(Kind.AMOUNT, "the amount to be paid"),
	},
	"documents": {
		"count": Leaf(
			Kind.QUANTITY,
			"how many further documents the file holds besides the one described in the other sections; 0 for a "
			"file of one document",
			soft=True,
		),
		"further": Many(
			{
				"kind": Leaf(Kind.ENUM, "what the further document is", TYPES, soft=True),
				"page_from": Leaf(Kind.QUANTITY, "the first page of the further document", soft=True),
				"page_to": Leaf(Kind.QUANTITY, "the last page of the further document", soft=True),
				"number": Leaf(Kind.ID, "the number of the further document", soft=True),
				"gross": Leaf(Kind.AMOUNT, "the total including VAT of the further document", soft=True),
			},
			"one entry for every document of the file after the first, in order of the pages",
			None,
			MAX_FURTHER,
		),
	},
	"vat_breakdown": Many(
		{
			"category": Leaf(Kind.ENUM, "the VAT category of the row", CATEGORIES),
			"rate": Leaf(Kind.RATE, "the VAT rate of the row in percent, such as 19"),
			"taxable_amount": Leaf(Kind.AMOUNT, "the net amount the row taxes"),
			"tax_amount": Leaf(Kind.AMOUNT, "the VAT of the row"),
			"exemption_reason": Leaf(
				Kind.TEXT, "the printed wording of an exemption, reverse charge or intra-community supply"
			),
		},
		"one row for every VAT category and rate, as the VAT summary of the document shows it",
		"vat",
		MAX_ROWS,
	),
	"lines": Many(
		{
			"position": Leaf(Kind.ID, "the line number as printed, the running number where none is printed"),
			"item_name": Leaf(Kind.TEXT, "the name of the item or service"),
			"description": Leaf(Kind.TEXT, "further description text of the line"),
			"seller_item_number": Leaf(Kind.ID, "the seller's article number"),
			"quantity": Leaf(Kind.QUANTITY, "the quantity"),
			"unit": Leaf(Kind.UNIT, "the unit of the quantity as printed (piece, h, kg ...)"),
			"unit_net_price": Leaf(Kind.AMOUNT, "the net price per unit"),
			"allowance_amount": Leaf(Kind.AMOUNT, "the discount on the line"),
			"charge_amount": Leaf(Kind.AMOUNT, "the surcharge on the line"),
			"line_net_amount": Leaf(Kind.AMOUNT, "the net amount of the line"),
			"vat_rate": Leaf(Kind.RATE, "the VAT rate of the line in percent"),
			"vat_category": Leaf(Kind.ENUM, "the VAT category of the line", CATEGORIES),
			"period_start": Leaf(Kind.DATE, "the first day of the line's service period"),
			"period_end": Leaf(Kind.DATE, "the last day of the line's service period"),
			"order_line_reference": Leaf(Kind.ID, "the line of the order this line refers to"),
		},
		"every line of the document in order; not subtotals, carry-overs or the rows of the VAT summary",
		"line",
		MAX_LINES,
	),
	"uncertain": Many(
		{
			"field": Leaf(Kind.TEXT, "the path of the field, such as seller.vat_id or lines[3].quantity"),
			"note": Leaf(Kind.TEXT, "why it is uncertain (illegible, ambiguous ...)"),
		},
		"the fields you filled or left empty without being sure",
		None,
		MAX_UNCERTAIN,
	),
}
"""The structure of a document: sections of values and lists, and lists of objects."""


def _scalars(section: Mapping[str, Node]) -> tuple[str, ...]:
	return tuple(name for name, node in section.items() if isinstance(node, Leaf))


def _items(many: Many) -> tuple[str, ...]:
	return tuple(many.item)


SECTIONS: dict[str, tuple[str, ...]] = {
	name: _scalars(node) for name, node in SPEC.items() if isinstance(node, Mapping)
}
"""The sections of the structure and their fields."""
SECTION_LISTS: dict[str, dict[str, tuple[str, ...]]] = {
	name: {key: _items(child) for key, child in node.items() if isinstance(child, Many)}
	for name, node in SPEC.items()
	if isinstance(node, Mapping) and any(isinstance(child, Many) for child in node.values())
}
"""The lists inside a section and the fields of their items."""
LISTS: dict[str, tuple[str, ...]] = {
	name: _items(node) for name, node in SPEC.items() if isinstance(node, Many)
}
"""The lists of the structure and the fields of their items. `uncertain` is what a reading doubts; an e-invoice has
none."""


def _walk(children: Mapping[str, Node], path: str = "") -> list[tuple[str, Leaf | Many]]:
	found: list[tuple[str, Leaf | Many]] = []
	for name, child in children.items():
		where = f"{path}.{name}" if path else name
		if isinstance(child, Leaf):
			found.append((where, child))
		elif isinstance(child, Many):
			found.append((where, child))
			found += _walk(child.item, where)
		else:
			found += _walk(child, where)
	return found


_WALKED = _walk(SPEC)
LEAVES: dict[str, Leaf] = {path: node for path, node in _WALKED if isinstance(node, Leaf)}
"""Every value by its path; the values of a list entry are named by the list's path and the field, such as
`lines.quantity`."""
LEAF_COUNT = len(LEAVES)
PAIRING: dict[str, str | None] = {path: node.pairing for path, node in _WALKED if isinstance(node, Many)}
"""Every list by its path and how the entries of two readings are paired: by `text`, `iban`, `vat` (category and
rate), `line` (position and net amount), or not at all."""
LIST_COUNT = len(PAIRING)


def paths_of(*kinds: Kind) -> tuple[str, ...]:
	"""The paths of the values of the given kinds, in the order of the structure."""
	return tuple(path for path, leaf in LEAVES.items() if leaf.kind in kinds)


def _complete(node: Node, partial: object) -> object:
	if isinstance(node, Leaf):
		return str(partial or "")
	if isinstance(node, Many):
		# A frozen reading holds its lists as tuples (`core.canonical.freeze`).
		return [
			_complete(node.item, entry) for entry in (partial if isinstance(partial, list | tuple) else [])
		]
	return _object(node, partial)


def _object(children: Mapping[str, Node], partial: object) -> dict:
	given = partial if isinstance(partial, Mapping) else {}
	return {name: _complete(child, given.get(name)) for name, child in children.items()}


def complete(partial: Mapping[str, object] | None = None) -> dict:
	"""`partial` brought to the full structure: a missing value is "", a missing list empty and an unknown key
	dropped."""
	return _object(SPEC, partial)


MAX_LENGTH = {Kind.TEXT: 2000}
DEFAULT_LENGTH = 200
HINTS = {
	Kind.AMOUNT: "digits with a dot as decimal separator, no thousands separator and no currency sign, with a minus sign if printed",
	Kind.QUANTITY: "digits with a dot as decimal separator and no thousands separator",
	Kind.RATE: "a number in percent without the percent sign, such as 19 or 7.5",
	Kind.DATE: "an ISO date YYYY-MM-DD; a month or a year alone is no date",
	Kind.COUNTRY: "the ISO 3166-1 alpha-2 code",
	Kind.CURRENCY: "the ISO 4217 code",
	Kind.IBAN: "as printed, in full",
	Kind.BIC: "as printed",
	Kind.VAT_ID: "as printed, with its country prefix",
	Kind.ID: "as printed",
}


def _described(leaf: Leaf) -> str:
	hint = HINTS.get(leaf.kind)
	return f"{leaf.description} ({hint})" if hint else leaf.description


def _members(children: Mapping[str, Node]) -> tuple[questions.Member, ...]:
	members: list[questions.Member] = []
	for name, child in children.items():
		if isinstance(child, Leaf):
			members.append(
				questions.Field(
					name,
					FactType.TEXT,
					required=False,
					max_length=MAX_LENGTH.get(child.kind, DEFAULT_LENGTH),
					description=_described(child),
					values=child.values,
				)
			)
		elif isinstance(child, Many):
			members.append(
				questions.Many(
					name, _members(child.item), max_items=child.max_items, description=child.description
				)
			)
		else:
			members.append(questions.Group(name, _members(child)))
	return tuple(members)


def record(tolerant: bool = True) -> questions.Record:
	"""The answer of a reading as a record: every value an optional text, every closed value with its words, every
	list bounded. Tolerant, a model's number for a text, its placeholder for a missing value and a word outside a
	closed list are repaired and recorded; otherwise each is no valid answer."""
	return questions.Record(_members(SPEC), tolerant=tolerant)


def _text(values: object, key: str) -> str:
	value = values.get(key) if isinstance(values, Mapping) else None
	return value.strip() if isinstance(value, str) else ""


def supplier_reading(reading: Mapping[str, object]) -> SupplierReading:
	"""What a reading prints about its seller, for finding the supplier: the name, the VAT ID and the accounts of
	the payee; an account the reading marks as the company's own or as another party's is no evidence of the
	seller."""
	seller = reading.get("seller")
	payment = reading.get("payment")
	accounts = payment.get("accounts") if isinstance(payment, Mapping) else None
	numbers = tuple(
		_text(account, "iban")
		for account in (accounts if isinstance(accounts, list) else [])
		if _text(account, "iban") and _text(account, "role") in ("", "payee")
	)
	vat_id = _text(seller, "vat_id")
	return SupplierReading(
		name=_text(seller, "name") or None,
		vat_ids=(vat_id,) if vat_id else (),
		account_numbers=numbers,
	)
