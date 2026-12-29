"""The receivables pack on an ERPNext site: the filters and queries of its triggers, the facts of a case, the reminder
it sends and takes back, the comparison of its shadow decisions and the hook that sets the charges of the Dunnings it
makes. Frappe is imported inside the functions only.

The pack works for a company only while its Automation Company Settings switch it on, and only for rows and invoices
due on or after the day those settings name (`switched_on`).

A reminder is made with ERPNext's own `create_dunning`, for the case rows only, and ERPNext counts its level per row.
The Dunning Type of the rule sets the fee and the rate. Before the Dunning is saved, the pack names in the flags of the
document (`FLAG`) the last day without interest of each row and the flat sum (`charges`); the hook on the validation of
a Dunning (`charge_from_reminder`, hooks.doc_events) applies them after ERPNext has worked out its own, and does nothing
for any Dunning without that flag, so a Dunning a person makes is ERPNext's alone. The flag lives only on the document
in memory while the pack saves and submits it.

The e-mail is queued with the Dunning in its default print format as an attachment and, where the rule asks for it,
the invoice in its default print format; both are rendered when the queue sends the e-mail. A Communication on the
Dunning records what was sent."""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from html import escape
from typing import Any

from automatisierungsbote.packs.receivables import charges, comparison, plans
from automatisierungsbote.packs.receivables.facts import (
	WHOLE_INVOICE,
	BankValues,
	CaseValues,
	Credit,
	DunningType,
	InvoiceValues,
	Reminder,
	ScheduleRow,
	case_outstanding,
	facts,
	first_reminders,
	relevant,
)

INVOICE = "Sales Invoice"
SCHEDULE = "Payment Schedule"
DUNNING = "Dunning"
DUNNING_TYPE = "Dunning Type"
OVERDUE_PAYMENT = "Overdue Payment"
SETTINGS = "Automation Company Settings"
UNRESOLVED = "Unresolved"
FLAG = "automatisierungsbote_receivables"
PAYMENT_LIMIT = 10
"""How many possible payments of each kind are named at most."""


def _today() -> date:
	from frappe.utils import getdate

	return getdate()


def _decimal(value: object) -> Decimal:
	from frappe.utils import flt

	return Decimal(str(flt(value, 9)))


def switched_on(company: object) -> tuple[bool, date | None]:
	"""Whether the pack works for the company, and the first due date it reminds. A company switched on without that
	day, which only a write that skips the validation of the settings leaves, has no case."""
	import frappe
	from frappe.utils import getdate

	if not company:
		return False, None
	found = frappe.db.get_value(SETTINGS, company, ["receivables_enabled", "receivables_from"], as_dict=True)
	if not found or not found.receivables_enabled or not found.receivables_from:
		return False, None
	return True, getdate(found.receivables_from)


def _in_scope(company: object, due: object) -> bool:
	from frappe.utils import getdate

	enabled, since = switched_on(company)
	return enabled and getdate(due) >= since  # type: ignore[operator]


def _invoice_open(name: str) -> tuple[str, bool]:
	"""The company of an invoice, and whether it is submitted, no return and has an amount outstanding."""
	import frappe
	from frappe.utils import flt

	found = frappe.db.get_value(
		INVOICE, name, ["company", "docstatus", "is_return", "outstanding_amount"], as_dict=True
	)
	if not found:
		return "", False
	return found.company, found.docstatus == 1 and not found.is_return and flt(found.outstanding_amount) > 0


def row_applies(document: Any) -> bool:
	"""Whether a row of a payment schedule is a case: of a submitted Sales Invoice that is no return and has an amount
	outstanding, past its due date with an amount outstanding on the row, of a company the pack works for and due on
	or after the day it starts from."""
	from frappe.utils import flt, getdate

	if not (
		getattr(document, "doctype", None) == SCHEDULE
		and document.get("parenttype") == INVOICE
		and document.docstatus == 1
		and flt(document.get("outstanding")) > 0
		and document.get("due_date")
		and getdate(document.due_date) < _today()
	):
		return False
	company, open_ = _invoice_open(document.parent)
	return open_ and _in_scope(company, document.due_date)


def row_waits(values: Mapping[str, Any]) -> bool:
	"""Whether a proposal about a row of a payment schedule still waits for a person: the row is submitted, and on
	what ERPNext computes, its invoice and the row itself still have an amount outstanding. The stored outstanding
	amount of a row is not enough: ERPNext lowers it only for a payment that names its payment term."""
	import frappe

	if values.get("docstatus") != 1 or not values.get("parent"):
		return False
	invoice = frappe.get_doc(INVOICE, values["parent"])
	if invoice.docstatus != 1 or _decimal(invoice.outstanding_amount) <= 0:
		return False
	return _decimal(_schedule_outstanding(invoice).get(values.get("name"), 0)) > 0


def company_of_row(document: Any) -> Any:
	import frappe

	return frappe.db.get_value(INVOICE, document.get("parent"), "company")


def date_of_row(document: Any) -> Any:
	import frappe

	return frappe.db.get_value(INVOICE, document.get("parent"), "posting_date")


def invoice_applies(document: Any) -> bool:
	"""Whether a Sales Invoice without a payment schedule is a case: an opening invoice, which is the only kind
	`create_dunning` reminds as a whole, submitted, no return, with an amount outstanding, past its due date, of a
	company the pack works for and due on or after the day it starts from."""
	from frappe.utils import flt, getdate

	return bool(
		getattr(document, "doctype", None) == INVOICE
		and document.docstatus == 1
		and not document.get("is_return")
		and document.get("is_opening") == "Yes"
		and not document.get("payment_schedule")
		and flt(document.get("outstanding_amount")) > 0
		and document.get("due_date")
		and getdate(document.due_date) < _today()
		and _in_scope(document.get("company"), document.due_date)
	)


def _invoices_of(document: Any) -> set[str]:
	return {row.sales_invoice for row in document.get("overdue_payments") or () if row.sales_invoice}


def reminder_applies(document: Any) -> bool:
	"""Whether a Dunning is a case: submitted, unresolved, about one invoice that still has an amount outstanding, of a
	company the pack works for, and for rows due on or after the day it starts from."""
	if not (
		getattr(document, "doctype", None) == DUNNING
		and document.docstatus == 1
		and document.get("status") == UNRESOLVED
		and len(_invoices_of(document)) == 1
	):
		return False
	(invoice,) = _invoices_of(document)
	_company, open_ = _invoice_open(invoice)
	due = min(row.due_date for row in document.overdue_payments)
	return open_ and _in_scope(document.get("company"), due)


def _scope_where(query: Any, company: str, due_field: Any) -> Any:
	"""A query of the pack narrowed to what it reminds in the company: nothing while the pack is off, and only what is
	due on or after the day it starts from."""
	enabled, since = switched_on(company)
	if not enabled:
		return query.where(due_field.isnull() & due_field.isnotnull())
	return query.where(due_field >= since)


def _reminded_rows() -> Any:
	import frappe

	payment = frappe.qb.DocType(OVERDUE_PAYMENT)
	return (
		frappe.qb.from_(payment)
		.select(payment.payment_schedule)
		.where(payment.parenttype == DUNNING)
		.where(payment.docstatus == 1)
		.where(payment.payment_schedule.isnotnull())
		.where(payment.payment_schedule != "")
	)


def _overdue_rows(company: str, day: date) -> Any:
	import frappe

	row = frappe.qb.DocType(SCHEDULE)
	invoice = frappe.qb.DocType(INVOICE)
	query = (
		frappe.qb.from_(row)
		.join(invoice)
		.on(invoice.name == row.parent)
		.where(row.parenttype == INVOICE)
		.where(invoice.company == company)
		.where(invoice.docstatus == 1)
		.where(invoice.is_return == 0)
		.where(invoice.outstanding_amount > 0)
		.where(row.due_date < day)
		.where(row.outstanding > 0)
		.where(row.name.notin(_reminded_rows()))
	)
	return _scope_where(query, company, row.due_date)


def missed_rows(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of the overdue rows of invoices dated from `start`."""
	import frappe

	invoice = frappe.qb.DocType(INVOICE)
	return _overdue_rows(company, _today()).where(invoice.posting_date >= start)


def due_rows(company: str, day: date) -> Any:
	"""The query of the overdue rows of the company without a reminder, which the sweep looks at again as days pass."""
	return _overdue_rows(company, day)


def _overdue_invoices(company: str, day: date) -> Any:
	import frappe

	invoice = frappe.qb.DocType(INVOICE)
	row = frappe.qb.DocType(SCHEDULE)
	payment = frappe.qb.DocType(OVERDUE_PAYMENT)
	scheduled = frappe.qb.from_(row).select(row.parent).where(row.parenttype == INVOICE)
	reminded = (
		frappe.qb.from_(payment)
		.select(payment.sales_invoice)
		.where(payment.parenttype == DUNNING)
		.where(payment.docstatus == 1)
		.where(payment.sales_invoice.isnotnull())
	)
	query = (
		frappe.qb.from_(invoice)
		.where(invoice.company == company)
		.where(invoice.docstatus == 1)
		.where(invoice.is_return == 0)
		.where(invoice.is_opening == "Yes")
		.where(invoice.outstanding_amount > 0)
		.where(invoice.due_date < day)
		.where(invoice.name.notin(scheduled))
		.where(invoice.name.notin(reminded))
	)
	return _scope_where(query, company, invoice.due_date)


def missed_invoices(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of overdue invoices without a schedule dated from `start`."""
	import frappe

	invoice = frappe.qb.DocType(INVOICE)
	return _overdue_invoices(company, _today()).where(invoice.posting_date >= start)


def due_invoices(company: str, day: date) -> Any:
	"""The query of the overdue invoices without a schedule and without a reminder, looked at again as days pass."""
	return _overdue_invoices(company, day)


def _unresolved(company: str, day: date) -> Any:
	"""The query of the unresolved Dunnings of the company dated up to the day whose invoice still has an amount
	outstanding, and whose rows are due on or after the day the pack starts from."""
	import frappe

	dunning = frappe.qb.DocType(DUNNING)
	payment = frappe.qb.DocType(OVERDUE_PAYMENT)
	invoice = frappe.qb.DocType(INVOICE)
	open_ = (
		frappe.qb.from_(payment)
		.join(invoice)
		.on(invoice.name == payment.sales_invoice)
		.select(payment.parent)
		.where(payment.parenttype == DUNNING)
		.where(invoice.outstanding_amount > 0)
	)
	open_ = _scope_where(open_, company, payment.due_date)
	return (
		frappe.qb.from_(dunning)
		.where(dunning.company == company)
		.where(dunning.docstatus == 1)
		.where(dunning.status == UNRESOLVED)
		.where(dunning.posting_date <= day)
		.where(dunning.name.isin(open_))
	)


def missed_reminders(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of unresolved reminders dated from `start`."""
	import frappe

	dunning = frappe.qb.DocType(DUNNING)
	return _unresolved(company, _today()).where(dunning.posting_date >= start)


def due_reminders(company: str, day: date) -> Any:
	"""The query of the unresolved reminders of the company, which the sweep looks at again as days pass."""
	return _unresolved(company, day)


def reminders_of(invoice: str) -> tuple[Reminder, ...]:
	"""The submitted reminders of an invoice, each with the rows it names, the level ERPNext counted for them, its flat
	sum and what was paid of its charges, both in the currency of the company."""
	import frappe
	from erpnext.accounts.doctype.dunning.dunning import get_paid_dunning_amounts
	from frappe.utils import flt, getdate

	payment = frappe.qb.DocType(OVERDUE_PAYMENT)
	dunning = frappe.qb.DocType(DUNNING)
	rows = (
		frappe.qb.from_(payment)
		.join(dunning)
		.on(dunning.name == payment.parent)
		.select(
			dunning.name,
			dunning.posting_date,
			dunning.creation,
			dunning.dunning_fee,
			dunning.conversion_rate,
			payment.payment_schedule,
			payment.dunning_level,
		)
		.where(payment.parenttype == DUNNING)
		.where(payment.sales_invoice == invoice)
		.where(dunning.docstatus == 1)
		.run(as_dict=True)
	)
	paid = get_paid_dunning_amounts({row.name for row in rows}) if rows else {}
	found: dict[str, dict] = {}
	for row in rows:
		entry = found.setdefault(row.name, {"row": row, "rows": set(), "level": 0})
		entry["rows"].add(row.payment_schedule or WHOLE_INVOICE)
		entry["level"] = max(entry["level"], int(row.dunning_level or 0))
	return tuple(
		Reminder(
			name,
			getdate(entry["row"].posting_date),
			str(entry["row"].creation),
			entry["level"],
			tuple(sorted(entry["rows"])),
			_decimal(flt(entry["row"].dunning_fee) * (flt(entry["row"].conversion_rate) or 1)),
			_decimal(paid.get(name, 0)),
		)
		for name, entry in found.items()
	)


def _written_off(invoice: str) -> bool:
	"""Whether a submitted Write Off Entry names the invoice."""
	import frappe

	account = frappe.qb.DocType("Journal Entry Account")
	entry = frappe.qb.DocType("Journal Entry")
	return bool(
		frappe.qb.from_(account)
		.join(entry)
		.on(entry.name == account.parent)
		.select(account.name)
		.where(account.reference_type == INVOICE)
		.where(account.reference_name == invoice)
		.where(entry.docstatus == 1)
		.where(entry.voucher_type == "Write Off Entry")
		.limit(1)
		.run()
	)


def _schedule_outstanding(invoice: Any) -> dict[str, float]:
	"""What is outstanding on each row of the payment schedule, in the currency of the receivable account, as ERPNext
	applies the payments of the invoice to the oldest rows first."""
	from erpnext.accounts.doctype.dunning.dunning import get_payment_schedule_outstanding

	schedule = list(invoice.get("payment_schedule") or ())
	return get_payment_schedule_outstanding(invoice, schedule, in_account_currency=True) if schedule else {}


def invoice_values(invoice: Any) -> InvoiceValues:
	"""What the facts read of a Sales Invoice and its customer."""
	import frappe
	from frappe.utils import getdate

	outstanding = _schedule_outstanding(invoice)
	customer = (
		frappe.db.get_value(
			"Customer", invoice.customer, ["customer_name", "customer_type", "disabled"], as_dict=True
		)
		or frappe._dict()
	)
	return InvoiceValues(
		name=invoice.name,
		customer=invoice.customer,
		company=invoice.company,
		currency=invoice.get("party_account_currency") or invoice.currency,
		docstatus=int(invoice.docstatus),
		is_return=bool(invoice.get("is_return")),
		written_off=_written_off(invoice.name),
		outstanding=_decimal(invoice.outstanding_amount),
		due_date=getdate(invoice.due_date) if invoice.get("due_date") else None,
		schedule=tuple(
			ScheduleRow(
				row.name,
				getdate(row.due_date),
				_decimal(outstanding.get(row.name, 0)),
				row.get("mode_of_payment") or "",
			)
			for row in invoice.get("payment_schedule") or ()
			if row.due_date
		),
		recipient=invoice.get("contact_email") or "",
		language=invoice.get("language") or "",
		customer_name=customer.get("customer_name") or "",
		customer_type=customer.get("customer_type") or "",
		customer_disabled=bool(customer.get("disabled")),
	)


def _bank_date(company: str) -> date | None:
	"""The date of the newest submitted bank row of the company bank account whose newest row is the oldest: a fresh
	secondary account never hides a stale one. An account without any row is left out."""
	import frappe
	from frappe.query_builder.functions import Max
	from frappe.utils import getdate

	accounts = frappe.get_all(
		"Bank Account", filters={"company": company, "is_company_account": 1, "disabled": 0}, pluck="name"
	)
	if not accounts:
		return None
	table = frappe.qb.DocType("Bank Transaction")
	newest = (
		frappe.qb.from_(table)
		.select(table.bank_account, Max(table.date))
		.where(table.docstatus == 1)
		.where(table.bank_account.isin(accounts))
		.groupby(table.bank_account)
		.run()
	)
	dates = [getdate(day) for _account, day in newest if day]
	return min(dates) if dates else None


def bank_values(invoice: InvoiceValues, outstanding: Decimal) -> BankValues:
	"""The bank data of the company and the credits nobody assigned that could be the invoice's payment, each with its
	amount and date, the largest first: bank rows with an amount not allocated whose party is the customer, whose
	amount is the outstanding amount of the case or whose text names the invoice; and payments, credit notes and
	journal entries of the customer whose credit on the receivable account is not allocated to an invoice, as the
	payment ledger shows them. A payment that names a Sales Order is an advance for that order and is left out."""
	import frappe
	from frappe.query_builder import Order
	from frappe.query_builder.functions import Min, Sum
	from frappe.utils import getdate

	accounts = frappe.get_all(
		"Bank Account", filters={"company": invoice.company, "is_company_account": 1}, pluck="name"
	)
	found: list[Credit] = []
	if accounts:
		table = frappe.qb.DocType("Bank Transaction")
		pattern = f"%{invoice.name}%"
		rows = (
			frappe.qb.from_(table)
			.select(table.name, table.unallocated_amount, table.date)
			.where(table.docstatus == 1)
			.where(table.bank_account.isin(accounts))
			.where(table.deposit > 0)
			.where(table.unallocated_amount > 0)
			.where(
				((table.party_type == "Customer") & (table.party == invoice.customer))
				| (table.deposit == float(outstanding))
				| table.description.like(pattern)
				| table.reference_number.like(pattern)
			)
			.orderby(table.unallocated_amount, order=Order.desc)
			.limit(PAYMENT_LIMIT)
			.run()
		)
		found += [Credit(name, _decimal(amount), getdate(day)) for name, amount, day in rows]
	ledger = frappe.qb.DocType("Payment Ledger Entry")
	reference = frappe.qb.DocType("Payment Entry Reference")
	for_orders = (
		frappe.qb.from_(reference)
		.select(reference.parent)
		.where(reference.reference_doctype == "Sales Order")
		.where(reference.docstatus == 1)
	)
	balance = Sum(ledger.amount)
	credits = (
		frappe.qb.from_(ledger)
		.select(ledger.against_voucher_no, balance, Min(ledger.posting_date))
		.where(ledger.company == invoice.company)
		.where(ledger.party_type == "Customer")
		.where(ledger.party == invoice.customer)
		.where(ledger.account_type == "Receivable")
		.where(ledger.delinked == 0)
		.where(ledger.against_voucher_type.isin(["Payment Entry", "Journal Entry", INVOICE]))
		.where((ledger.against_voucher_type != "Payment Entry") | ledger.against_voucher_no.notin(for_orders))
		.groupby(ledger.against_voucher_type, ledger.against_voucher_no)
		.having(balance < 0)
		.orderby(balance)
		.limit(PAYMENT_LIMIT)
		.run()
	)
	found += [Credit(name, -_decimal(amount), getdate(day)) for name, amount, day in credits]
	return BankValues(_bank_date(invoice.company), tuple(found))


def _dunning_types(company: str) -> dict[str, DunningType]:
	import frappe

	return {
		row.name: DunningType(_decimal(row.dunning_fee), _decimal(row.rate_of_interest))
		for row in frappe.get_all(
			DUNNING_TYPE, filters={"company": company}, fields=["name", "dunning_fee", "rate_of_interest"]
		)
	}


def case_of(document: Any) -> tuple[str, tuple[str, ...], str | None] | None:
	"""The invoice, the case rows and the reminder of a document of the pack's triggers; None for a Dunning that is
	not about exactly one invoice."""
	if document.doctype == DUNNING:
		invoices = _invoices_of(document)
		if len(invoices) != 1:
			return None
		rows = tuple(sorted({row.payment_schedule or WHOLE_INVOICE for row in document.overdue_payments}))
		return next(iter(invoices)), rows, document.name
	if document.doctype == SCHEDULE:
		return document.parent, (document.name,), None
	return document.name, (WHOLE_INVOICE,), None


def provide(document: Any) -> dict[str, object]:
	"""The facts of an overdue row, an overdue invoice without a schedule, or an unresolved reminder."""
	import frappe

	case = case_of(document)
	if case is None:
		return {}
	name, rows, subject = case
	invoice = invoice_values(frappe.get_doc(INVOICE, name))
	default_type = frappe.db.get_value(DUNNING_TYPE, {"is_default": 1, "company": invoice.company}, "name")
	return facts(
		CaseValues(
			invoice=invoice,
			reminders=reminders_of(name),
			bank=bank_values(invoice, case_outstanding(invoice, rows)),
			today=_today(),
			rows=rows,
			subject_reminder=subject,
			default_type=default_type,
			dunning_types=_dunning_types(invoice.company),
		)
	)


def _refuse(invoice: str, why: str) -> None:
	import frappe
	from frappe import _

	from automatisierungsbote import messages

	frappe.throw(_(messages.REMINDER_INVOICE_CHANGED).format(invoice, why))


def _rows_of(preview: Mapping[str, Any]) -> tuple[str, ...]:
	return tuple(preview.get("rows") or (WHOLE_INVOICE,))


def _still_as_decided(invoice: Any, preview: Mapping[str, Any]) -> tuple[Reminder, ...]:
	"""The reminders of the invoice, after the invoice has been found as the decision saw it: of a company the pack
	works for, submitted and no return, with the same amount outstanding on the case rows and the level of reminder
	before the one to send."""
	import frappe
	from frappe import _

	from automatisierungsbote import messages

	if not switched_on(invoice.company)[0]:
		frappe.throw(_(messages.REMINDER_SWITCHED_OFF).format(invoice.company))
	if invoice.docstatus != 1 or invoice.get("is_return"):
		_refuse(invoice.name, _(messages.REMINDER_NOT_SUBMITTED))
	rows = _rows_of(preview)
	outstanding = case_outstanding(invoice_values(invoice), rows)
	if outstanding != preview["outstanding"]:
		_refuse(
			invoice.name, _(messages.REMINDER_OUTSTANDING_CHANGED).format(outstanding, preview["outstanding"])
		)
	reminders = reminders_of(invoice.name)
	reached = max((item.level for item in relevant(reminders, rows)), default=0)
	if reached != preview["level"] - 1:
		_refuse(invoice.name, _(messages.REMINDER_LEVEL_CHANGED).format(reached, preview["level"] - 1))
	return reminders


def _use_type(dunning: Any, name: str) -> None:
	"""Gives the Dunning the Dunning Type of the rule as ERPNext gives it the default type: its rate, fee, income
	account, cost center and letter text."""
	import frappe
	from frappe import _
	from frappe.utils import flt

	from automatisierungsbote import messages

	kind = frappe.get_doc(DUNNING_TYPE, name)
	if kind.company != dunning.company:
		frappe.throw(_(messages.REMINDER_TYPE_OF_OTHER_COMPANY).format(name))
	dunning.dunning_type = kind.name
	dunning.rate_of_interest = kind.rate_of_interest
	dunning.dunning_fee = flt(kind.dunning_fee) / (flt(dunning.conversion_rate) or 1)
	dunning.income_account = kind.income_account
	dunning.cost_center = kind.cost_center
	dunning.get_dunning_letter_text()


def _print_format(doctype: str) -> str:
	import frappe

	return frappe.get_meta(doctype).default_print_format or "Standard"


def _send(dunning: Any, invoice: Any, preview: Mapping[str, Any]) -> str:
	"""Queues the e-mail of a submitted Dunning and records it as a Communication on the Dunning; returns the name of
	the Communication."""
	import frappe
	from frappe.core.doctype.communication.email import make
	from frappe.utils import add_days, getdate

	language = preview["language"]
	currency = dunning.currency
	due = min(getdate(row.due_date) for row in dunning.overdue_payments)
	values = {
		"customer": dunning.customer_name or dunning.customer,
		"invoice": invoice.name,
		"due_date": plans.date_text(due, language),
		"outstanding": plans.amount_text(_decimal(dunning.total_outstanding), currency, language),
		"total": plans.amount_text(_decimal(dunning.grand_total), currency, language),
		"deadline": plans.date_text(
			add_days(getdate(dunning.posting_date), preview["payment_days"]), language
		),
		"level": preview["level"],
		"company": dunning.company,
	}
	subject = plans.render(preview["subject"], values)
	content = "<br>".join(escape(line) for line in plans.render(preview["message"], values).split("\n"))
	sender = (
		frappe.db.get_value("Email Account", preview["sender"], "email_id") if preview["sender"] else None
	)
	lang = invoice.get("language") or None
	attachments = [
		{
			"print_format_attachment": 1,
			"doctype": DUNNING,
			"name": dunning.name,
			"print_format": _print_format(DUNNING),
			"lang": lang,
		}
	]
	if preview["attach_invoice"]:
		attachments.append(
			{
				"print_format_attachment": 1,
				"doctype": INVOICE,
				"name": invoice.name,
				"print_format": _print_format(INVOICE),
				"lang": lang,
			}
		)
	recipients, bcc = [preview["recipient"]], list(preview["bcc"])
	communication = make(
		doctype=DUNNING,
		name=dunning.name,
		content=content,
		subject=subject,
		sender=sender,
		recipients=recipients,
		bcc=bcc,
		send_email=False,
	)["name"]
	frappe.sendmail(
		recipients=recipients,
		sender=sender or "",
		subject=subject,
		message=content,
		bcc=bcc,
		reference_doctype=DUNNING,
		reference_name=dunning.name,
		attachments=attachments,
		communication=communication,
		add_unsubscribe_link=0,
	)
	return communication


def execute(preview: Mapping[str, Any]) -> dict[str, str]:
	"""Makes the Dunning of the case rows with ERPNext, submits it and queues its e-mail. Refuses when the pack is
	switched off for the company, when the invoice is no longer as the decision saw it, and a first reminder whose
	Dunning Type claims a fee or interest."""
	import frappe
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning
	from frappe import _
	from frappe.utils import flt, getdate

	from automatisierungsbote import messages

	invoice = frappe.get_doc(INVOICE, preview["invoice"])
	reminders = _still_as_decided(invoice, preview)
	rows = _rows_of(preview)
	scheduled = [row for row in rows if row != WHOLE_INVOICE]
	dunning = create_dunning(invoice.name, args={"filtered_children": scheduled} if scheduled else None)
	if preview["dunning_type"]:
		_use_type(dunning, preview["dunning_type"])
	if preview["level"] == 1 and (flt(dunning.dunning_fee) or flt(dunning.rate_of_interest)):
		frappe.throw(_(messages.REMINDER_FIRST_WITH_CHARGES).format(dunning.dunning_type or ""))
	rate = flt(dunning.conversion_rate) or 1
	type_fee = (
		flt(frappe.db.get_value(DUNNING_TYPE, dunning.dunning_type, "dunning_fee"))
		if dunning.dunning_type
		else flt(dunning.dunning_fee) * rate
	)
	mine = relevant(reminders, rows)
	others = [item for item in reminders if item not in mine]
	charged = [item for item in mine if item.fee > 0]
	fee = charges.flat_sum(
		_decimal(type_fee),
		max((item.fee for item in charged), default=Decimal(0)),
		sum((item.paid for item in charged), Decimal(0)),
		max((item.fee for item in others), default=Decimal(0)),
	)
	if fee != preview.get("flat_sum", fee):
		_refuse(invoice.name, _(messages.REMINDER_FLAT_SUM_CHANGED).format(fee, preview.get("flat_sum")))
	posting = getdate(dunning.posting_date)
	first = first_reminders(reminders)
	dunning.dunning_fee = float(fee) / rate
	dunning.flags[FLAG] = {
		"starts": {
			row: charges.interest_start(
				first.get(row), posting, from_due_date=preview["interest_from_due_date"]
			)
			for row in rows
		},
		"fee": dunning.dunning_fee,
	}
	dunning.insert()
	dunning.submit()
	return {"doctype": DUNNING, "name": dunning.name, "communication": _send(dunning, invoice, preview)}


def undo(reference: Mapping[str, Any], reason: str) -> None:
	"""Cancels the Dunning. The e-mail cannot be recalled."""
	import frappe

	dunning = frappe.get_doc(DUNNING, reference["name"])
	if dunning.docstatus == 1:
		dunning.cancel()


def charge_from_reminder(document: Any, method: str | None = None) -> None:
	"""The hook on the validation of a Dunning (hooks.doc_events): for a Dunning the pack makes, the interest of each
	row runs from the day after the last day without interest the pack set for that row, never earlier than ERPNext
	computed, and the flat sum is the one the pack set; the totals follow. Any other Dunning is left as ERPNext made
	it."""
	from frappe.utils import flt, getdate

	marker = document.flags.get(FLAG)
	if not marker:
		return
	daily = flt(document.rate_of_interest) / 100 / 365
	posting = getdate(document.posting_date)
	for row in document.get("overdue_payments") or ():
		start = marker["starts"].get(row.payment_schedule or WHOLE_INVOICE)
		begin = charges.interest_from(getdate(row.interest_from or row.due_date), start)
		row.interest_from = begin
		row.interest = flt(
			flt(row.outstanding) * daily * charges.interest_days(begin, posting), row.precision("interest")
		)
	document.dunning_fee = marker["fee"]
	document.validate_totals()


def compare(document: Any, preview: Mapping[str, Any]) -> Any:
	"""The comparison of a shadow decision with the reminders of its invoice and what is still outstanding on the
	case rows."""
	import frappe

	invoice = preview.get("invoice")
	if not isinstance(invoice, str) or not frappe.db.exists(INVOICE, invoice):
		return comparison.judge(preview, (), Decimal(1))
	outstanding = case_outstanding(invoice_values(frappe.get_doc(INVOICE, invoice)), _rows_of(preview))
	return comparison.judge(preview, reminders_of(invoice), outstanding)
