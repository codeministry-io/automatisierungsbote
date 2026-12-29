"""The facts of the receivables pack, without Frappe: what a rule may test about an overdue Sales Invoice or about the
reminder sent for it, and how the values the site reads become those facts.

An invoice is a case of the pack from the day after its due date until it is paid; a reminder (an ERPNext Dunning) is
a case while it is unresolved, so that the next level of a reminder follows from the one before. Both cases have the
same facts, so that one set of rules reads both: the invoice, its customer, its state, how many days it is overdue,
what is still outstanding, the level of reminder reached so far and how many days have passed since the latest
reminder, the recipient, the modes of payment of its payment schedule, and what the bank data say: the date of the
newest bank row of the company and the incoming payments nobody has assigned that could be this invoice's.

The values the site hands over are plain (`InvoiceValues`, `ReminderValues`, `BankValues`); `facts` turns them into
the facts by key and leaves out what is not known."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.registry import Fact, FactType

INVOICE_TRIGGER = "receivables.invoice_overdue"
REMINDER_TRIGGER = "receivables.reminder_unresolved"
PROVIDER = "receivables.case"

INVOICE = "receivables.invoice"
CUSTOMER = "receivables.customer"
STATE = "receivables.invoice_state"
DUE_DATE = "receivables.due_date"
DAYS_OVERDUE = "receivables.days_overdue"
OUTSTANDING = "receivables.outstanding"
CURRENCY = "receivables.currency"
LEVEL = "receivables.reminder_level"
LAST_REMINDER = "receivables.last_reminder"
DAYS_SINCE_REMINDER = "receivables.days_since_reminder"
FIRST_REMINDER_DATE = "receivables.first_reminder_date"
LATER_REMINDER = "receivables.later_reminder"
RECIPIENT = "receivables.recipient"
LANGUAGE = "receivables.language"
MODES = "receivables.modes_of_payment"
DEFAULT_TYPE = "receivables.default_dunning_type"
BANK_DATE = "receivables.bank_data_date"
BANK_AGE = "receivables.bank_data_age"
POSSIBLE_PAYMENTS = "receivables.possible_payments"
POSSIBLE_PAYMENT_NAMES = "receivables.possible_payment_names"

OPEN, PAID, RETURN, WRITTEN_OFF, CANCELLED = "open", "paid", "return", "written_off", "cancelled"
STATES = (
	(OPEN, "Open, with an amount outstanding"),
	(PAID, "Paid in full"),
	(RETURN, "A return"),
	(WRITTEN_OFF, "Written off"),
	(CANCELLED, "Cancelled invoice"),
)

FACTS = (
	Fact(INVOICE, FactType.CODE, "Invoice", document_type="Sales Invoice"),
	Fact(CUSTOMER, FactType.CODE, "Customer of the invoice", document_type="Customer"),
	Fact(STATE, FactType.CODE, "State of the invoice", choices=STATES),
	Fact(DUE_DATE, FactType.DATE, "Due date of the invoice"),
	Fact(DAYS_OVERDUE, FactType.NUMBER, "Days overdue"),
	Fact(OUTSTANDING, FactType.NUMBER, "Outstanding amount of the invoice"),
	Fact(CURRENCY, FactType.CODE, "Currency of the invoice"),
	Fact(LEVEL, FactType.NUMBER, "Reminder level reached so far"),
	Fact(LAST_REMINDER, FactType.CODE, "Latest reminder", document_type="Dunning"),
	Fact(DAYS_SINCE_REMINDER, FactType.NUMBER, "Days since the latest reminder"),
	Fact(FIRST_REMINDER_DATE, FactType.DATE, "Date of the first reminder"),
	Fact(LATER_REMINDER, FactType.BOOLEAN, "A later reminder of the invoice exists"),
	Fact(RECIPIENT, FactType.TEXT, "E-mail address of the invoice's contact"),
	Fact(LANGUAGE, FactType.CODE, "Language of the invoice"),
	Fact(MODES, FactType.TEXT, "Modes of payment of the payment schedule"),
	Fact(DEFAULT_TYPE, FactType.CODE, "Default dunning type of the company", document_type="Dunning Type"),
	Fact(BANK_DATE, FactType.DATE, "Date of the newest bank row of the company"),
	Fact(BANK_AGE, FactType.NUMBER, "Age of the bank data in days"),
	Fact(POSSIBLE_PAYMENTS, FactType.NUMBER, "Unassigned incoming payments that could be this invoice's"),
	Fact(
		POSSIBLE_PAYMENT_NAMES,
		FactType.TEXT,
		"Unassigned incoming payments that could be this invoice's, by name",
	),
)


@dataclass(frozen=True)
class InvoiceValues:
	"""What the site reads of a Sales Invoice: its name, customer, company, currency, language and contact e-mail, its
	docstatus, whether it is a return and whether it was written off, its outstanding amount, its due date and the due
	dates of the rows of its payment schedule that are still outstanding, and the modes of payment of those rows."""

	name: str
	customer: str
	company: str
	currency: str
	docstatus: int
	is_return: bool
	written_off: bool
	outstanding: Decimal
	due_date: date | None
	open_due_dates: tuple[date, ...] = ()
	modes: tuple[str, ...] = ()
	recipient: str = ""
	language: str = ""


@dataclass(frozen=True)
class Reminder:
	"""A submitted reminder (Dunning) of the invoice: its name, its date, when it was made, and the level ERPNext
	counted for the invoice's rows in it."""

	name: str
	posting_date: date
	creation: str
	level: int


@dataclass(frozen=True)
class BankValues:
	"""What the bank data of the company say: the date of the newest submitted bank row of its bank accounts, and the
	names of the incoming payments nobody has assigned yet that could be this invoice's."""

	newest: date | None = None
	possible_payments: tuple[str, ...] = ()


@dataclass(frozen=True)
class CaseValues:
	"""Everything the facts of one case are made of: the invoice, its submitted reminders, the reminder the case is
	about (None for the invoice itself), the bank data, the default dunning type of the company and the day."""

	invoice: InvoiceValues
	reminders: tuple[Reminder, ...]
	bank: BankValues
	today: date
	subject_reminder: str | None = None
	default_type: str | None = None


def invoice_state(invoice: InvoiceValues) -> str:
	"""The state of an invoice for the rules: cancelled, a return, written off, paid, or open."""
	if invoice.docstatus == 2:
		return CANCELLED
	if invoice.is_return:
		return RETURN
	if invoice.written_off:
		return WRITTEN_OFF
	if invoice.outstanding <= 0:
		return PAID
	return OPEN


def days_overdue(invoice: InvoiceValues, today: date) -> int | None:
	"""Days since the earliest due date that is still outstanding, or since the due date of the invoice; None without
	a due date."""
	dates = invoice.open_due_dates or ((invoice.due_date,) if invoice.due_date else ())
	return (today - min(dates)).days if dates else None


INVOICE_WAITING_FIELDS = ("docstatus", "outstanding_amount")
REMINDER_WAITING_FIELDS = ("docstatus", "status")


def invoice_waits(values: Mapping[str, object]) -> bool:
	"""Whether a proposal about an invoice still waits for a person: the invoice is submitted and has an amount
	outstanding. A reminder for an invoice paid meanwhile leaves the queue of open proposals."""
	try:
		outstanding = Decimal(str(values.get("outstanding_amount")))
	except ArithmeticError:
		return False
	return values.get("docstatus") == 1 and outstanding.is_finite() and outstanding > 0


def reminder_waits(values: Mapping[str, object]) -> bool:
	"""Whether a proposal about a reminder still waits for a person: the reminder is submitted and unresolved."""
	return values.get("docstatus") == 1 and values.get("status") == "Unresolved"


def _ordered(reminders: Sequence[Reminder]) -> list[Reminder]:
	return sorted(reminders, key=lambda item: (item.posting_date, item.creation, item.name))


def facts(values: CaseValues) -> dict[str, object]:
	"""The facts of a case by key; what is not known is left out. For the invoice itself the level reached is the
	highest of its reminders and the days count from the latest; for a reminder they are its own, and a later
	reminder of the invoice says that this one has been followed already."""
	invoice = values.invoice
	reminders = _ordered(values.reminders)
	found: dict[str, object] = {
		INVOICE: invoice.name,
		CUSTOMER: invoice.customer,
		STATE: invoice_state(invoice),
		OUTSTANDING: invoice.outstanding,
		CURRENCY: invoice.currency,
		MODES: json.dumps(sorted(set(invoice.modes)), ensure_ascii=False),
		POSSIBLE_PAYMENTS: len(values.bank.possible_payments),
		POSSIBLE_PAYMENT_NAMES: ", ".join(values.bank.possible_payments),
		LATER_REMINDER: False,
	}
	overdue = days_overdue(invoice, values.today)
	if overdue is not None:
		found[DAYS_OVERDUE] = overdue
	if invoice.due_date:
		found[DUE_DATE] = invoice.due_date
	if invoice.recipient.strip():
		found[RECIPIENT] = invoice.recipient.strip()
	if invoice.language:
		found[LANGUAGE] = invoice.language
	if values.default_type:
		found[DEFAULT_TYPE] = values.default_type
	if values.bank.newest:
		found[BANK_DATE] = values.bank.newest
		found[BANK_AGE] = (values.today - values.bank.newest).days
	if reminders:
		found[FIRST_REMINDER_DATE] = reminders[0].posting_date
	subject = next((item for item in reminders if item.name == values.subject_reminder), None)
	if values.subject_reminder is not None and subject is None:
		return found
	latest = subject or (reminders[-1] if reminders else None)
	if subject is not None:
		found[LEVEL] = subject.level
		found[LATER_REMINDER] = reminders.index(subject) < len(reminders) - 1
	else:
		found[LEVEL] = max((item.level for item in reminders), default=0)
	if latest is not None:
		found[LAST_REMINDER] = latest.name
		found[DAYS_SINCE_REMINDER] = (values.today - latest.posting_date).days
	return found
