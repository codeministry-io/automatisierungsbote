"""The receivables pack on an ERPNext site: the filters and queries of its triggers, the facts of a case, the reminder
it sends and takes back, the comparison of its shadow decisions and the hook that sets the charges of the Dunnings it
makes. Frappe is imported inside the functions only.

The pack works for a company only while its Automation Company Settings switch it on (`switched_on`); otherwise no
invoice and no reminder of the company is a case.

A reminder is made with ERPNext's own `create_dunning`, which takes the overdue rows of the payment schedule, and
ERPNext counts its level. The Dunning Type of the rule sets the fee and the rate. Before the Dunning is saved, the
pack names in the flags of the document (`FLAG`) from which day interest runs and which flat sum it claims
(`charges`); the hook on the validation of a Dunning (`charge_from_reminder`, hooks.doc_events) applies them after
ERPNext has worked out its own, and does nothing for any Dunning without that flag, so a Dunning a person makes is
ERPNext's alone. The flag lives only on the document in memory while the pack saves and submits it.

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
	BankValues,
	CaseValues,
	InvoiceValues,
	Reminder,
	facts,
)

INVOICE = "Sales Invoice"
DUNNING = "Dunning"
DUNNING_TYPE = "Dunning Type"
OVERDUE_PAYMENT = "Overdue Payment"
SETTINGS = "Automation Company Settings"
SWITCH = "receivables_enabled"
UNRESOLVED = "Unresolved"
FLAG = "automatisierungsbote_receivables"
DUE_LIMIT = 5000
"""How many documents of a company the queries of due documents name at most, the longest overdue first."""
PAYMENT_LIMIT = 10
"""How many possible payments of each kind are named at most."""


def _today() -> date:
	from frappe.utils import getdate

	return getdate()


def _decimal(value: object) -> Decimal:
	from frappe.utils import flt

	return Decimal(str(flt(value, 9)))


def switched_on(company: object) -> bool:
	"""Whether the pack works for the company."""
	import frappe

	return bool(company) and bool(frappe.db.get_value(SETTINGS, company, SWITCH))


def invoice_applies(document: Any) -> bool:
	"""Whether a Sales Invoice is a case: submitted, no return, with an amount outstanding, past its due date, of a
	company the pack works for. The switch is read last, so that an invoice that is not overdue costs no query."""
	from frappe.utils import flt, getdate

	return (
		getattr(document, "doctype", None) == INVOICE
		and document.docstatus == 1
		and not document.get("is_return")
		and flt(document.get("outstanding_amount")) > 0
		and bool(document.get("due_date"))
		and getdate(document.due_date) < _today()
		and switched_on(document.get("company"))
	)


def _invoices_of(document: Any) -> set[str]:
	return {row.sales_invoice for row in document.get("overdue_payments") or () if row.sales_invoice}


def reminder_applies(document: Any) -> bool:
	"""Whether a Dunning is a case: submitted, unresolved, about one invoice, of a company the pack works for."""
	return (
		getattr(document, "doctype", None) == DUNNING
		and document.docstatus == 1
		and document.get("status") == UNRESOLVED
		and len(_invoices_of(document)) == 1
		and switched_on(document.get("company"))
	)


def _overdue(company: str, day: date) -> Any:
	"""The query of the invoices of the company that are overdue on the day and have had no reminder; none while the
	pack does not work for the company."""
	import frappe

	table = frappe.qb.DocType(INVOICE)
	payment = frappe.qb.DocType(OVERDUE_PAYMENT)
	reminded = (
		frappe.qb.from_(payment)
		.select(payment.sales_invoice)
		.where(payment.parenttype == DUNNING)
		.where(payment.docstatus == 1)
		.where(payment.sales_invoice.isnotnull())
	)
	query = (
		frappe.qb.from_(table)
		.where(table.company == company)
		.where(table.docstatus == 1)
		.where(table.is_return == 0)
		.where(table.outstanding_amount > 0)
		.where(table.due_date < day)
		.where(table.name.notin(reminded))
	)
	return query if switched_on(company) else query.where(table.name.isnull())


def missed_invoices(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of overdue invoices dated from `start`."""
	import frappe

	table = frappe.qb.DocType(INVOICE)
	return _overdue(company, _today()).where(table.posting_date >= start)


def due_invoices(company: str, day: date) -> list[str]:
	"""The overdue invoices of the company without a reminder, which the sweep looks at again as days pass."""
	import frappe

	table = frappe.qb.DocType(INVOICE)
	return _overdue(company, day).select(table.name).orderby(table.due_date).limit(DUE_LIMIT).run(pluck=True)


def _unresolved(company: str) -> Any:
	import frappe

	table = frappe.qb.DocType(DUNNING)
	query = (
		frappe.qb.from_(table)
		.where(table.company == company)
		.where(table.docstatus == 1)
		.where(table.status == UNRESOLVED)
	)
	return query if switched_on(company) else query.where(table.name.isnull())


def missed_reminders(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of unresolved reminders dated from `start`."""
	import frappe

	table = frappe.qb.DocType(DUNNING)
	return _unresolved(company).where(table.posting_date >= start)


def due_reminders(company: str, day: date) -> list[str]:
	"""The unresolved reminders of the company, which the sweep looks at again as days pass."""
	import frappe

	table = frappe.qb.DocType(DUNNING)
	return (
		_unresolved(company)
		.where(table.posting_date <= day)
		.select(table.name)
		.orderby(table.posting_date)
		.limit(DUE_LIMIT)
		.run(pluck=True)
	)


def reminders_of(invoice: str) -> tuple[Reminder, ...]:
	"""The submitted reminders of an invoice, each with the level ERPNext counted for the invoice in it."""
	import frappe
	from frappe.query_builder.functions import Max
	from frappe.utils import getdate

	payment = frappe.qb.DocType(OVERDUE_PAYMENT)
	dunning = frappe.qb.DocType(DUNNING)
	rows = (
		frappe.qb.from_(payment)
		.join(dunning)
		.on(dunning.name == payment.parent)
		.select(dunning.name, dunning.posting_date, dunning.creation, Max(payment.dunning_level))
		.where(payment.parenttype == DUNNING)
		.where(payment.sales_invoice == invoice)
		.where(dunning.docstatus == 1)
		.groupby(dunning.name, dunning.posting_date, dunning.creation)
		.run()
	)
	return tuple(
		Reminder(name, getdate(posting), str(creation), int(level or 0))
		for name, posting, creation, level in rows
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


def invoice_values(invoice: Any) -> InvoiceValues:
	"""What the facts read of a Sales Invoice: the due dates of the rows of its payment schedule are those still
	outstanding as ERPNext applies its payments to the oldest rows first."""
	from erpnext.accounts.doctype.dunning.dunning import get_payment_schedule_outstanding
	from frappe.utils import flt, getdate

	schedule = list(invoice.get("payment_schedule") or ())
	outstanding = get_payment_schedule_outstanding(invoice, schedule) if schedule else {}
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
		open_due_dates=tuple(
			getdate(row.due_date) for row in schedule if row.due_date and flt(outstanding.get(row.name)) > 0
		),
		modes=tuple(row.mode_of_payment for row in schedule if row.get("mode_of_payment")),
		recipient=invoice.get("contact_email") or "",
		language=invoice.get("language") or "",
	)


def bank_values(invoice: InvoiceValues) -> BankValues:
	"""The date of the newest submitted bank row of the company's bank accounts, and the incoming payments nobody
	assigned that could be the invoice's: bank rows with an amount not allocated whose party is the customer, whose
	amount is the outstanding amount or whose text names the invoice, and Payment Entries of the customer with an amount
	not allocated."""
	import frappe
	from frappe.query_builder.functions import Max

	accounts = frappe.get_all(
		"Bank Account", filters={"company": invoice.company, "is_company_account": 1}, pluck="name"
	)
	newest, rows = None, []
	if accounts:
		table = frappe.qb.DocType("Bank Transaction")
		found = (
			frappe.qb.from_(table)
			.select(Max(table.date))
			.where(table.docstatus == 1)
			.where(table.bank_account.isin(accounts))
			.run()
		)
		newest = found[0][0] if found and found[0][0] else None
		pattern = f"%{invoice.name}%"
		rows = (
			frappe.qb.from_(table)
			.select(table.name)
			.where(table.docstatus == 1)
			.where(table.bank_account.isin(accounts))
			.where(table.deposit > 0)
			.where(table.unallocated_amount > 0)
			.where(
				((table.party_type == "Customer") & (table.party == invoice.customer))
				| (table.deposit == float(invoice.outstanding))
				| table.description.like(pattern)
				| table.reference_number.like(pattern)
			)
			.orderby(table.date)
			.limit(PAYMENT_LIMIT)
			.run(pluck=True)
		)
	entries = frappe.get_all(
		"Payment Entry",
		filters={
			"docstatus": 1,
			"company": invoice.company,
			"payment_type": "Receive",
			"party_type": "Customer",
			"party": invoice.customer,
			"unallocated_amount": [">", 0],
		},
		pluck="name",
		order_by="posting_date asc",
		limit=PAYMENT_LIMIT,
	)
	from frappe.utils import getdate

	return BankValues(getdate(newest) if newest else None, (*rows, *entries))


def provide(document: Any) -> dict[str, object]:
	"""The facts of an overdue invoice, or of the invoice of an unresolved reminder."""
	import frappe

	subject = None
	if document.doctype == DUNNING:
		invoices = _invoices_of(document)
		if len(invoices) != 1:
			return {}
		(name,) = invoices
		subject = document.name
	else:
		name = document.name
	invoice = invoice_values(frappe.get_doc(INVOICE, name))
	default_type = frappe.db.get_value(DUNNING_TYPE, {"is_default": 1, "company": invoice.company}, "name")
	return facts(
		CaseValues(
			invoice=invoice,
			reminders=reminders_of(name),
			bank=bank_values(invoice),
			today=_today(),
			subject_reminder=subject,
			default_type=default_type,
		)
	)


def _refuse(invoice: str, why: str) -> None:
	import frappe
	from frappe import _

	from automatisierungsbote import messages

	frappe.throw(_(messages.REMINDER_INVOICE_CHANGED).format(invoice, why))


def _still_as_decided(invoice: Any, preview: Mapping[str, Any]) -> tuple[Reminder, ...]:
	"""The reminders of the invoice, after the invoice has been found as the decision saw it: submitted and no return,
	with the same amount outstanding and the level of reminder before the one to send."""
	from frappe import _

	from automatisierungsbote import messages

	if invoice.docstatus != 1 or invoice.get("is_return"):
		_refuse(invoice.name, _(messages.REMINDER_NOT_SUBMITTED))
	outstanding = _decimal(invoice.outstanding_amount)
	if outstanding != preview["outstanding"]:
		_refuse(
			invoice.name, _(messages.REMINDER_OUTSTANDING_CHANGED).format(outstanding, preview["outstanding"])
		)
	reminders = reminders_of(invoice.name)
	reached = max((item.level for item in reminders), default=0)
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


def _earlier_charges(reminders: tuple[Reminder, ...]) -> list[charges.EarlierCharge]:
	import frappe
	from erpnext.accounts.doctype.dunning.dunning import get_paid_dunning_amounts
	from frappe.utils import flt

	names = [item.name for item in reminders]
	if not names:
		return []
	paid = get_paid_dunning_amounts(names)
	rows = frappe.get_all(
		DUNNING, filters={"name": ["in", names]}, fields=["name", "dunning_fee", "conversion_rate"]
	)
	return [
		charges.EarlierCharge(
			_decimal(flt(row.dunning_fee) * (flt(row.conversion_rate) or 1)), _decimal(paid.get(row.name, 0))
		)
		for row in rows
	]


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
	values = {
		"customer": dunning.customer_name or dunning.customer,
		"invoice": invoice.name,
		"due_date": plans.date_text(getdate(invoice.due_date), language),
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
	"""Makes the Dunning of the invoice with ERPNext, submits it and queues its e-mail. Refuses when the invoice is no
	longer as the decision saw it, and a first reminder whose Dunning Type claims a fee or interest."""
	import frappe
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning
	from frappe import _
	from frappe.utils import flt

	from automatisierungsbote import messages

	invoice = frappe.get_doc(INVOICE, preview["invoice"])
	reminders = _still_as_decided(invoice, preview)
	dunning = create_dunning(invoice.name)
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
	fee = charges.flat_sum(_decimal(type_fee), _earlier_charges(reminders))
	first = min((item.posting_date for item in reminders), default=None)
	dunning.dunning_fee = float(fee) / rate
	dunning.flags[FLAG] = {
		"interest_start": charges.interest_start(first, from_due_date=preview["interest_from_due_date"]),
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
	row runs from the day the pack set, never before the day ERPNext computed, and the flat sum is the one the pack
	set; the totals follow. Any other Dunning is left as ERPNext made it."""
	from frappe.utils import flt, getdate

	marker = document.flags.get(FLAG)
	if not marker:
		return
	daily = flt(document.rate_of_interest) / 100 / 365
	posting = getdate(document.posting_date)
	for row in document.get("overdue_payments") or ():
		begin = charges.interest_from(getdate(row.interest_from or row.due_date), marker["interest_start"])
		row.interest_from = begin
		row.interest = flt(
			flt(row.outstanding) * daily * charges.interest_days(begin, posting), row.precision("interest")
		)
	document.dunning_fee = marker["fee"]
	document.validate_totals()


def compare(document: Any, preview: Mapping[str, Any]) -> Any:
	"""The comparison of a shadow decision with the reminders of its invoice and what is still outstanding."""
	import frappe

	invoice = preview.get("invoice")
	if not isinstance(invoice, str):
		return comparison.judge(preview, (), Decimal(1))
	outstanding = _decimal(frappe.db.get_value(INVOICE, invoice, "outstanding_amount"))
	return comparison.judge(preview, reminders_of(invoice), outstanding)
