"""What a decision of the documents pack shows a person, without Frappe: the document a decision is about, and what each of
the three actions proposes or did, in words: the supplier, the number, the dates, the totals, for each line its account
and amount, the tax rows and the tax case, and what was attached where.

A pack never formats a value and never translates a text: it gives English source texts with named placeholders and
typed values (`core/display.py`), which the site translates and formats for the person who reads them. Everything here is
read from the facts and the preview of the decision alone, so that a decision reads the same later as it did when it was
made. Every text is listed in `TEXTS`, which the translations are checked against."""

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from automatisierungsbote.core.display import (
	DocumentView,
	Line,
	Link,
	Money,
	ProposalView,
	Reference,
	Row,
	Sentence,
	Summary,
	Term,
	VoucherView,
)
from automatisierungsbote.packs.documents import (
	chain,
	checks,
	consensus,
	line_accounts,
	plans,
	record,
	site_values,
)
from automatisierungsbote.packs.documents import facts as consensus_facts

INVOICE = "Purchase Invoice"
SUPPLIER = "Supplier"
ACCOUNT = "Account"

TITLE = "Purchase invoice (draft)"
WHAT_INVOICE = "purchase invoice {number} of {supplier} for {gross}"
WHAT_ATTACHED = "the document attached to the invoice {invoice}"
WHAT_PROPOSED = (
	"the tax case proposed at the invoice {number} of {supplier}, which a credit note of the tax alone names"
)
WHAT_FILED = "the document filed away: it is a {kind}, not an invoice"
NO_INVOICE = "No invoice can be made: {reason}"
UNKNOWN_SUPPLIER = "an unknown supplier"
NO_NUMBER = "no number"
SUPPLIER_TO_MAKE = "The supplier to make: {name} (VAT ID {vat_id})."
FILES_ATTACHED = "The original {files} and the record of the document are attached to the invoice."
FILES_ADDED = "The files {files} and the record of the document are added to the invoice as files of its own; nothing of the invoice is changed."
FILES_MOVED = "The files {files} are moved out of the intake; nothing is booked."
PROPOSED_AT = "The tax case is reverse charge by the seat of the issuer; the invoice {number} of the supplier gets a comment that proposes it."
TAX_AT_RATE = "Tax at {rate} %: the document prints {printed}, ERPNext works out {worked}."
ITEM_TEMPLATE_AT_RATE = "The items at {rate} % get the item tax template {name}."
LINE_UNCERTAIN = "Line {line} ({name}): the model is not sure of the account. The draft takes {account}; the model also weighed {candidates}. Check the account of this line."
LINE_DEFAULT = "Line {line} ({name}): the model gave no usable account ({reason}). The draft takes the default expense account of the company, {account}. Check the account of this line."
LINE_MODELS_DIFFER = "Line {line} ({name}): the models answered differently. The draft takes {account}; also weighed: {candidates}. Check the account of this line."
MODEL_SAID = {
	"1": "Line {line}: the model of the company answered {account} ({sureness}).",
	"2": "Line {line}: the second model answered {account} ({sureness}).",
}
"""What each model answered for a line the models answered differently, by its position: the Model and the Second
Model of the company's settings."""
SURE = "sure"
NOT_SURE = "not sure"
NO_ACCOUNT_GIVEN = "no account"
NO_OTHER_ACCOUNT = "no other account"
DRAFT_DOUBTS = (
	"The rules are not sure of the account of some lines of this draft. Check them before you submit it:"
)
"""The head of the list of lines in doubt that the draft's timeline and its form show (`account_doubt_sentences`)."""
UNUSABLE = {
	"line_no_account": "no account given",
	"line_account_not_offered": "an account that is not offered",
	"line_not_answered": "no answer for the line",
	"line_answered_twice": "two different answers for the line",
	"asset_rule_contradicted": "an asset account for an expense",
}
"""Why the answer gave a line no usable account, in words, by the code the line records."""
NOT_STATED = "not stated"
PAYABLE = "payable account of the supplier"
NONE_FILES = "no file"
DOCUMENT = "Document {name}"
DOCUMENT_ROWS = (
	("Type of the document", "document_type"),
	("Document number", "document_number"),
	("Document date", "document_date"),
	("Name of the seller", "seller_name"),
	("Total with VAT", "total_gross"),
	("What becomes of the document", "document_route"),
	("Why the document is held for a person", "hold_reason"),
)
HOLD_DETAIL = "{reason}: {detail}"
PAYMENT_ASKED_TEXT = "No invoice, but it asks for a payment: book it by hand"
READING_REASONS = consensus_facts.REASON_TITLES
"""The words of a hold for a reason of the readings, which the record of the document details."""
QUEUE_ROW = "Entry of the upload queue"
READ_ROW = "How the document was read"
IMAGES_ALONE = "From its page images alone, read twice: the file has no text layer"
CROSS_CHECK_GAP = "From its e-invoice; its page could not be compared with it: {reason}"
CROSS_CHECK_GAP_MODEL = "From its e-invoice; its page could not be compared with it: {reason} ({model})"
COMPANY_ROW = "Company of the document"
CANDIDATES_ROW = "Companies the document may be addressed to"
ROUTED = "Uploaded for {start}, addressed to {company}."
ROUTED_AWAY = "Addressed to {company}, which cannot evaluate it, so it stays with {start}."
ESSENTIAL = (
	("Type of the document", "document_type"),
	("Document number", "document_number"),
	("Name of the seller", "seller_name"),
	("Total with VAT", "total_gross"),
)
LABELS = {
	"tax_case": "Tax case",
	"net": "Net total",
	"vat": "Total tax",
	"gross": "Grand total",
	"discount": "Discount of the document",
	"remarks": "Remarks",
	"tax_template": "Tax template",
}
CASES = {
	"domestic": "Domestic input tax",
	"eu_goods": "Intra-community acquisition of goods",
	"eu_service_rc": "Service from the EU, reverse charge",
	"third_country_rc": "Service from a third country, reverse charge",
	"domestic_rc": "Domestic reverse charge (§ 13b UStG)",
	"no_tax": "No tax",
}
BLOCKERS = {
	plans.NO_RECORD: "the record of the document is missing",
	plans.NO_LINES: "the document has no lines to book",
	plans.NO_ANSWER: "the question of the account of each line has no settled answer; the reasons of the decision say why",
	plans.LINES_HELD: "a line has no account",
	plans.DOCUMENT_CHARGE: "a charge of the whole document is not taken over",
	plans.RETURN_DISCOUNT: "a discount of the whole document is not taken over on a credit note",
	plans.DISCOUNT_SEVERAL_RATES: "a discount of the whole document over several tax rates is not taken over",
	plans.VAT_BREAKDOWN: "the items of a tax rate do not add up to what the document taxes at it",
	plans.LINE_AMOUNT_MISSING: "a line prints neither a net amount nor a net price",
}
ROUTE_TERMS = dict(chain.ROUTES)
TYPE_TERMS = {
	"proforma": "Proforma",
	"order_confirmation": "Order confirmation",
	"reminder": "Reminder",
	"other": "Other",
}

TEXTS = (
	TITLE,
	WHAT_INVOICE,
	WHAT_ATTACHED,
	WHAT_PROPOSED,
	WHAT_FILED,
	NO_INVOICE,
	UNKNOWN_SUPPLIER,
	NO_NUMBER,
	SUPPLIER_TO_MAKE,
	FILES_ATTACHED,
	FILES_ADDED,
	FILES_MOVED,
	PROPOSED_AT,
	NOT_STATED,
	PAYABLE,
	TAX_AT_RATE,
	ITEM_TEMPLATE_AT_RATE,
	LINE_UNCERTAIN,
	LINE_DEFAULT,
	LINE_MODELS_DIFFER,
	*MODEL_SAID.values(),
	SURE,
	NOT_SURE,
	NO_ACCOUNT_GIVEN,
	NO_OTHER_ACCOUNT,
	DRAFT_DOUBTS,
	*UNUSABLE.values(),
	NONE_FILES,
	DOCUMENT,
	*(label for label, _key in DOCUMENT_ROWS),
	HOLD_DETAIL,
	PAYMENT_ASKED_TEXT,
	*READING_REASONS.values(),
	QUEUE_ROW,
	READ_ROW,
	IMAGES_ALONE,
	CROSS_CHECK_GAP,
	CROSS_CHECK_GAP_MODEL,
	COMPANY_ROW,
	CANDIDATES_ROW,
	ROUTED,
	ROUTED_AWAY,
	*LABELS.values(),
	*CASES.values(),
	*BLOCKERS.values(),
	*ROUTE_TERMS.values(),
	*TYPE_TERMS.values(),
)
"""Every English text of the views, which the user interface translates."""


def _text(value: object) -> str | None:
	return value.strip() if isinstance(value, str) and value.strip() else None


def _amount(value: object) -> Decimal | None:
	try:
		found = Decimal(str(value)) if value not in (None, "") else None
	except ArithmeticError:
		return None
	return found if found is not None and found.is_finite() else None


def _money(value: object, currency: object) -> Money | None:
	amount = _amount(value)
	return None if amount is None else Money(amount, _text(currency))


def _day(value: object) -> date | None:
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(str(value))
	except ValueError:
		return None


def _term(code: object, terms: Mapping[str, str]) -> Term | None:
	return Term(terms[str(code)]) if str(code) in terms else None


def _files(preview: Mapping[str, Any]) -> str:
	"""The names of the files of the bundle, as the preview lists them."""
	names = [str(item.get("name") or item.get("file")) for item in preview.get("files") or ()]
	return ", ".join(names) or ""


def _seller(preview: Mapping[str, Any]) -> Mapping[str, Any]:
	try:
		found = record.load(str(preview.get("record") or ""))
	except ValueError:
		return {}
	seller = (found.get("document") or {}).get("seller")
	return seller if isinstance(seller, Mapping) else {}


def _supplier(preview: Mapping[str, Any]) -> object:
	name = _text(preview.get("supplier"))
	return Link(SUPPLIER, name) if name else Term(UNKNOWN_SUPPLIER)


def _row(label: str, value: object) -> Row | None:
	return None if value is None else Row(label, value)


def _side(
	account: object, amount: Decimal | None, currency: object, adds: bool, party: object = None
) -> Line:
	"""A line of the voucher: an amount that adds is a debit, one that deducts a credit, and a negative amount, as on a
	credit note, changes the side."""
	shown = Money(abs(amount), _text(currency)) if amount is not None else None
	if amount is not None and amount < 0:
		adds = not adds
	return Line(account, shown if adds else None, None if adds else shown, party)


def _tax_lines(preview: Mapping[str, Any], currency: object) -> tuple[Line, ...]:
	posted = preview.get("tax_posted")
	if isinstance(posted, list | tuple):
		return tuple(
			_side(
				Link(ACCOUNT, str(row.get("account"))),
				_amount(row.get("amount")),
				currency,
				row.get("add_deduct") == "Add",
			)
			for row in posted
			if isinstance(row, Mapping)
		)
	lines = []
	net = _amount((preview.get("expected") or {}).get("net")) or Decimal(0)
	for row in preview.get("tax_rows") or ():
		amount = _amount(row.get("tax_amount"))
		rate = _amount(row.get("rate"))
		if amount is None and rate is not None:
			amount = (net * rate / 100).quantize(Decimal("0.01"))
		shown = Money(abs(amount), _text(currency)) if amount is not None else None
		adds = row.get("add_deduct_tax") == "Add"
		if amount is not None and amount < 0:
			adds = not adds
		lines.append(
			Line(
				Link(ACCOUNT, str(row.get("account_head"))), shown if adds else None, None if adds else shown
			)
		)
	return tuple(lines)


def describe_invoice(preview: Mapping[str, Any]) -> ProposalView:
	"""The purchase invoice a decision drafts: the header, each item with its account and amount, the tax rows, the
	totals, and in sentences what is wrong or noted: the supplier to make, what keeps the invoice from being made, the tax
	that cannot be told, and what is attached."""
	currency = preview.get("currency")
	gross = _money((preview.get("expected") or {}).get("gross"), currency)
	number = _text(preview.get("bill_no"))
	what = Sentence(
		WHAT_INVOICE,
		{
			"number": number or Term(NO_NUMBER),
			"supplier": _supplier(preview),
			"gross": gross or Term(NOT_STATED),
		},
	)
	why: list[Sentence] = []
	states: list[str] = []
	if not preview.get("supplier"):
		seller = _seller(preview)
		why.append(
			Sentence(
				SUPPLIER_TO_MAKE,
				{
					"name": _text(seller.get("name")) or Term(NOT_STATED),
					"vat_id": _text(seller.get("vat_id")) or Term(NOT_STATED),
				},
			)
		)
		states.append("failed")
	for blocker in preview.get("blockers") or ():
		why.append(
			Sentence(NO_INVOICE, {"reason": Term(BLOCKERS[blocker])})
			if blocker in BLOCKERS
			else Sentence(NO_INVOICE, {"reason": str(blocker)})
		)
		states.append("failed")
	problem = preview.get("tax_problem")
	if isinstance(problem, Mapping) and problem.get("code") in checks.SENTENCES:
		why.append(Sentence(checks.SENTENCES[problem["code"]], {"detail": str(problem.get("detail"))}))
		states.append("failed")
	for entry in preview.get("tax_by_rate") or ():
		why.append(
			Sentence(
				TAX_AT_RATE,
				{
					"rate": str(entry.get("rate")),
					"printed": _money(entry.get("printed"), currency) or Term(NOT_STATED),
					"worked": _money(entry.get("worked"), currency) or Term(NOT_STATED),
				},
			)
		)
		states.append("info" if _amount(entry.get("printed")) == _amount(entry.get("worked")) else "failed")
	for sentence in account_doubt_sentences(preview):
		why.append(sentence)
		states.append("failed")
	for rate, name in sorted(_item_templates_by_rate(preview).items()):
		why.append(Sentence(ITEM_TEMPLATE_AT_RATE, {"rate": rate, "name": Link("Item Tax Template", name)}))
		states.append("info")
	for note in (preview.get("note"), preview.get("tax_note")):
		if note:
			why.append(Sentence(str(note)))
			states.append("info")
	if preview.get("proposal_only"):
		why.append(Sentence(checks.SENTENCES["proposal_only_rule"], {"detail": ""}))
		states.append("info")
	if preview.get("files"):
		why.append(Sentence(FILES_ATTACHED, {"files": _files(preview)}))
		states.append("info")
	rows = [
		_row(SUPPLIER, _supplier(preview)),
		_row("Supplier invoice number", number),
		_row("Supplier invoice date", _day(preview.get("bill_date"))),
		_row("Posting date", _day(preview.get("posting_date"))),
		_row("Due date", _day(preview.get("due_date"))),
		_row("Currency", _text(currency)),
		_row(LABELS["tax_case"], _term(preview.get("tax_case"), CASES)),
		_row(LABELS["tax_template"], _text(preview.get("tax_template"))),
		_row(LABELS["discount"], _money(preview.get("discount_amount"), currency)),
		_row(LABELS["net"], _money((preview.get("expected") or {}).get("net"), currency)),
		_row(LABELS["vat"], _money((preview.get("expected") or {}).get("vat"), currency)),
		_row(LABELS["gross"], gross),
		_row(LABELS["remarks"], _text(preview.get("remarks"))),
	]
	items = tuple(
		_item_line(item, currency, _text(preview.get("supplier"))) for item in preview.get("items") or ()
	)
	supplier = _text(preview.get("supplier"))
	total = _amount((preview.get("expected") or {}).get("gross"))
	payable = (
		(_side(Term(PAYABLE), total, currency, False, Link(SUPPLIER, supplier) if supplier else None),)
		if total is not None
		else ()
	)
	voucher = VoucherView(
		Term(TITLE),
		tuple(row for row in rows if row is not None),
		(*items, *_tax_lines(preview, currency), *payable),
		None,
		None,
	)
	unchecked = (
		frozenset({checks.TOTALS})
		if isinstance(problem, Mapping) and problem.get("code") == plans.REVERSE_CHARGE_VAT_PRINTED
		else frozenset()
	)
	return ProposalView(
		Sentence(WHAT_INVOICE, what.values),
		voucher,
		tuple(why),
		not_evaluated=unchecked,
		what=what,
		why_states=tuple(states),
	)


def _account(name: object) -> object:
	text = _text(name)
	return Link(ACCOUNT, text) if text else Term(NOT_STATED)


def _doubt(entry: Mapping[str, Any]) -> Sentence:
	"""A line whose account needs a person: which line, the account the draft takes, and the other accounts the model
	weighed, or why the answer gave none that could be used."""
	values: dict[str, object] = {
		"line": str(entry.get("line")),
		"name": _text(entry.get("name")) or Term(NOT_STATED),
		"account": _account(entry.get("account")),
	}
	if entry.get("doubt") == line_accounts.DoubtCode.DEFAULT:
		reason = str(entry.get("reason"))
		return Sentence(
			LINE_DEFAULT, values | {"reason": Term(UNUSABLE[reason]) if reason in UNUSABLE else reason}
		)
	names = [str(name) for name in entry.get("candidates") or ()]
	text = (
		LINE_MODELS_DIFFER if entry.get("doubt") == line_accounts.DoubtCode.MODELS_DIFFER else LINE_UNCERTAIN
	)
	return Sentence(text, values | {"candidates": ", ".join(names) or Term(NO_OTHER_ACCOUNT)})


def account_doubt_sentences(preview: Mapping[str, Any]) -> list[Sentence]:
	"""Each line of a preview whose account is in doubt, in sentences: which line, the account the draft takes, the
	other accounts weighed or why the answer gave none, and what each model said where they answered differently. The
	decision, the timeline of the draft and its form show the same. A reverse charge that shows VAT makes no draft
	whatever its lines, so its hold is named alone."""
	problem = preview.get("tax_problem")
	if isinstance(problem, Mapping) and problem.get("code") == plans.REVERSE_CHARGE_VAT_PRINTED:
		return []
	return [
		sentence
		for entry in preview.get("account_doubts") or ()
		if isinstance(entry, Mapping)
		for sentence in (_doubt(entry), *_models_said(entry))
	]


def _models_said(entry: Mapping[str, Any]) -> list[Sentence]:
	"""What each model answered for a line the models answered differently, one sentence each."""
	return [
		Sentence(
			MODEL_SAID.get(str(said.get("model")), MODEL_SAID["2"]),
			{
				"line": str(entry.get("line")),
				"account": _text(said.get("account")) or Term(NO_ACCOUNT_GIVEN),
				"sureness": Term(SURE if said.get("sure") else NOT_SURE),
			},
		)
		for said in entry.get("models") or ()
		if isinstance(said, Mapping)
	]


def _item_templates_by_rate(preview: Mapping[str, Any]) -> dict[str, str]:
	return {
		site_values.rate_key(rate): str(item["item_tax_template"])
		for item in preview.get("items") or ()
		if item.get("item_tax_template") and (rate := _amount(item.get("vat_rate"))) is not None
	}


def _item_line(item: Mapping[str, Any], currency: object, supplier: str | None) -> Line:
	"""The line of an item: its account gets the net amount, also where the item carries the gross amount."""
	amount = _amount(item.get("net_amount") if item.get("net_amount") is not None else item.get("amount"))
	shown = Money(abs(amount), _text(currency)) if amount is not None else None
	debit = amount is None or amount >= 0
	account = _text(item.get("expense_account"))
	return Line(
		Link(ACCOUNT, account) if account else Term(NOT_STATED),
		shown if debit else None,
		None if debit else shown,
		Link(SUPPLIER, supplier) if supplier else None,
	)


def describe_attachment(preview: Mapping[str, Any]) -> ProposalView:
	"""The document that is attached to an invoice that exists: to which, and, for a credit note of the tax alone, the
	proposal of its tax case at the invoice it names."""
	files = _files(preview) or Term(NONE_FILES)
	if preview.get("kind") == plans.TAX_CHANGE:
		values = {
			"number": _text(preview.get("refunded_invoice")) or Term(NOT_STATED),
			"supplier": _supplier(preview),
		}
		what = Sentence(WHAT_PROPOSED, values)
		why = (
			Sentence(PROPOSED_AT, {"number": values["number"]}),
			Sentence(FILES_ADDED, {"files": files}),
		)
	else:
		target = _text(preview.get("target"))
		what = Sentence(WHAT_ATTACHED, {"invoice": Link(INVOICE, target) if target else Term(NOT_STATED)})
		why = (Sentence(FILES_ADDED, {"files": files}),)
	return ProposalView(what, None, why, what=what, why_states=("info",) * len(why))


def describe_filing(preview: Mapping[str, Any]) -> ProposalView:
	"""The document that is no invoice: its type, and that it leaves the intake and nothing is booked."""
	kind = _term(preview.get("document_type"), TYPE_TERMS) or Term(TYPE_TERMS["other"])
	what = Sentence(WHAT_FILED, {"kind": kind})
	why = (Sentence(FILES_MOVED, {"files": _files(preview) or Term(NONE_FILES)}),)
	return ProposalView(what, None, why, what=what, why_states=("info",))


def _kind(value: object) -> Term | None:
	"""The type of a document as the word the facts offer for it."""
	word = _text(value)
	return Term(word.replace("_", " ").capitalize()) if word else None


def _stored_record(found: Mapping[str, object]) -> Mapping[str, object]:
	try:
		stored = json.loads(str(found.get("document_record") or "null"))
	except ValueError:
		return {}
	return stored if isinstance(stored, Mapping) else {}


def _record_detail(found: Mapping[str, object], code: str) -> str:
	"""The detail of the reason the record of the document gives, where it is the reason `code`."""
	reason = _stored_record(found).get("reason")
	if not isinstance(reason, Mapping) or reason.get("code") != code:
		return ""
	return _text(reason.get("detail")) or ""


def hold_reason(found: Mapping[str, object]) -> object | None:
	"""Why the document is held, as a person reads it: a reason of the readings in words, with the field or the check
	the record of the document names; any other reason as its code; None where none is given."""
	code = _text(found.get("hold_reason"))
	if code == chain.PAYMENT_ASKED:
		return Term(PAYMENT_ASKED_TEXT)
	if code is None or code not in READING_REASONS:
		return code
	reason = Term(READING_REASONS[code])
	detail = _record_detail(found, code)
	return Sentence(HOLD_DETAIL, {"reason": reason, "detail": detail}) if detail else reason


def _cross_check_gap(stored: Mapping[str, object]) -> Sentence | None:
	"""Why the page of a document whose e-invoice is the data could not be compared with it, in words; None where it
	was compared or not read."""
	observations = stored.get("observations")
	gap = next(
		(
			item
			for item in (observations if isinstance(observations, list | tuple) else ())
			if isinstance(item, Mapping) and item.get("code") == consensus.CROSS_CHECK_NOT_MADE
		),
		None,
	)
	if gap is None:
		return None
	code, _, engine = str(gap.get("detail") or "").partition("; ")
	reason = Term(READING_REASONS[code]) if code in READING_REASONS else code
	if engine:
		return Sentence(CROSS_CHECK_GAP_MODEL, {"reason": reason, "model": engine})
	return Sentence(CROSS_CHECK_GAP, {"reason": reason})


def describe_document(facts: Mapping[str, object]) -> DocumentView:
	"""The file a decision is about: what the readings made of it, which route it takes and why it is held, and its
	summary for the list."""
	name = _text(facts.get("intake_file_name")) or Term(NOT_STATED)
	currency = facts.get("document_currency")
	values: dict[str, object] = {
		"document_type": _kind(facts.get("document_type")),
		"document_number": _text(facts.get("document_number")),
		"document_date": _day(facts.get("document_date")) if facts.get("document_date") else None,
		"seller_name": _text(facts.get("seller_name")),
		"total_gross": _money(facts.get("total_gross"), currency),
		"document_route": _term(facts.get("document_route"), ROUTE_TERMS),
		"hold_reason": hold_reason(facts),
	}
	rows = tuple(Row(label, values[key]) for label, key in DOCUMENT_ROWS if values[key] is not None)
	if facts.get("routed_from"):
		moved = Sentence(
			ROUTED, {"start": _text(facts["routed_from"]), "company": _text(facts.get("document_company"))}
		)
		rows = (Row(COMPANY_ROW, moved), *rows)
	elif facts.get("routed_company"):
		kept = Sentence(
			ROUTED_AWAY,
			{"start": _text(facts.get("document_company")), "company": _text(facts["routed_company"])},
		)
		rows = (Row(COMPANY_ROW, kept), *rows)
	if facts.get("routing_candidates"):
		rows = (*rows, Row(CANDIDATES_ROW, _text(facts["routing_candidates"])))
	stored = _stored_record(facts)
	if stored.get("data_source") == consensus.PAGE_IMAGES:
		rows = (*rows, Row(READ_ROW, Term(IMAGES_ALONE)))
	gap = _cross_check_gap(stored)
	if gap is not None:
		rows = (*rows, Row(READ_ROW, gap))
	if facts.get("queue_entry"):
		entry = _text(facts["queue_entry"])
		rows = (Row(QUEUE_ROW, Reference(entry, (("Attachment Queue", "name"),))), *rows)
	unknown = tuple(label for label, key in ESSENTIAL if values[key] is None)
	summary = Summary(
		day=values["document_date"],
		amount=values["total_gross"],
		party=values["seller_name"],
		text=values["document_number"],
	)
	return DocumentView(Sentence(DOCUMENT, {"name": name}), rows, unknown, summary)
