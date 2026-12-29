"""The facts of the receivables pack, without Frappe: what a rule may test about an overdue instalment of a Sales
Invoice, an overdue invoice without a payment schedule, or the reminder sent for one, and how the values the site
reads become those facts.

ERPNext keeps the due dates of an invoice in the rows of its payment schedule and counts the level of a reminder per
row. The pack follows it: a row that is overdue and has an amount outstanding is a case of its own until it has been
reminded (`ROW_TRIGGER`); an invoice that has no payment schedule, such as an opening invoice, is a case as a whole
(`INVOICE_TRIGGER`); and each unresolved reminder (an ERPNext Dunning) is a case for its rows, so that the next level
follows from the one before (`REMINDER_TRIGGER`). The rows a case is about are its *case rows*; the invoice without a
payment schedule has the one row `""`, as an ERPNext Dunning names it.

All three have the same facts, so that one set of rules reads them: the invoice, its customer, its state, the due date
and the days overdue of the case rows, what is outstanding on them, the level reached so far, the days since the latest
reminder, the recipient, the modes of payment, the Dunning Types of the company with their fee and rate, the flat sums
claimed before, and what the bank data say. `facts` turns the plain values of the site into them and leaves out what is
not known."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.registry import Fact, FactType

ROW_TRIGGER = "receivables.instalment_overdue"
INVOICE_TRIGGER = "receivables.invoice_overdue"
REMINDER_TRIGGER = "receivables.reminder_unresolved"
TRIGGERS = (ROW_TRIGGER, INVOICE_TRIGGER, REMINDER_TRIGGER)
PROVIDER = "receivables.case"
WHOLE_INVOICE = ""
"""The case row of an invoice without a payment schedule."""

INVOICE = "receivables.invoice"
CUSTOMER = "receivables.customer"
CUSTOMER_NAME = "receivables.customer_name"
CUSTOMER_TYPE = "receivables.customer_type"
CUSTOMER_DISABLED = "receivables.customer_disabled"
STATE = "receivables.invoice_state"
ROWS = "receivables.case_rows"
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
DUNNING_TYPES = "receivables.dunning_types"
FLAT_SUM_CLAIMED = "receivables.flat_sum_claimed"
FLAT_SUM_PAID = "receivables.flat_sum_paid"
FLAT_SUM_OTHER_ROWS = "receivables.flat_sum_other_rows"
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
INDIVIDUAL = "Individual"
CUSTOMER_TYPES = (("Company", "A company"), (INDIVIDUAL, "An individual"), ("Partnership", "A partnership"))

FACTS = (
	Fact(INVOICE, FactType.CODE, "Invoice", document_type="Sales Invoice"),
	Fact(CUSTOMER, FactType.CODE, "Customer of the invoice", document_type="Customer"),
	Fact(CUSTOMER_NAME, FactType.TEXT, "Name of the customer"),
	Fact(CUSTOMER_TYPE, FactType.CODE, "Type of the customer", choices=CUSTOMER_TYPES),
	Fact(CUSTOMER_DISABLED, FactType.BOOLEAN, "The customer is disabled"),
	Fact(STATE, FactType.CODE, "State of the invoice", choices=STATES),
	Fact(ROWS, FactType.TEXT, "Rows of the payment schedule the case is about"),
	Fact(DUE_DATE, FactType.DATE, "Earliest due date of the case"),
	Fact(DAYS_OVERDUE, FactType.NUMBER, "Days overdue"),
	Fact(OUTSTANDING, FactType.NUMBER, "Outstanding amount of the case"),
	Fact(CURRENCY, FactType.CODE, "Currency of the outstanding amount"),
	Fact(LEVEL, FactType.NUMBER, "Reminder level reached so far"),
	Fact(LAST_REMINDER, FactType.CODE, "Latest reminder", document_type="Dunning"),
	Fact(DAYS_SINCE_REMINDER, FactType.NUMBER, "Days since the latest reminder"),
	Fact(FIRST_REMINDER_DATE, FactType.DATE, "Date of the first reminder"),
	Fact(LATER_REMINDER, FactType.BOOLEAN, "A later reminder of the invoice exists"),
	Fact(RECIPIENT, FactType.TEXT, "E-mail address of the invoice's contact"),
	Fact(LANGUAGE, FactType.CODE, "Language of the invoice"),
	Fact(MODES, FactType.TEXT, "Modes of payment of the payment schedule"),
	Fact(DEFAULT_TYPE, FactType.CODE, "Default dunning type of the company", document_type="Dunning Type"),
	Fact(DUNNING_TYPES, FactType.TEXT, "Dunning types of the company with their fee and rate"),
	Fact(FLAT_SUM_CLAIMED, FactType.NUMBER, "Flat sum claimed before for the case"),
	Fact(FLAT_SUM_PAID, FactType.NUMBER, "Charges paid on earlier reminders of the case"),
	Fact(FLAT_SUM_OTHER_ROWS, FactType.NUMBER, "Flat sum claimed before for other rows of the invoice"),
	Fact(BANK_DATE, FactType.DATE, "Date of the stalest bank account of the company"),
	Fact(BANK_AGE, FactType.NUMBER, "Age of the bank data in days"),
	Fact(POSSIBLE_PAYMENTS, FactType.NUMBER, "Unassigned credits that could be this invoice's payment"),
	Fact(
		POSSIBLE_PAYMENT_NAMES,
		FactType.TEXT,
		"Unassigned credits that could be this invoice's payment, with amount and date",
	),
)


@dataclass(frozen=True)
class ScheduleRow:
	"""A row of the payment schedule: its name, its due date, what is outstanding on it as ERPNext applies the
	payments of the invoice to the oldest rows first, and its mode of payment."""

	name: str
	due_date: date
	outstanding: Decimal
	mode: str = ""


@dataclass(frozen=True)
class InvoiceValues:
	"""What the site reads of a Sales Invoice and its customer."""

	name: str
	customer: str
	company: str
	currency: str
	docstatus: int
	is_return: bool
	written_off: bool
	outstanding: Decimal
	due_date: date | None
	schedule: tuple[ScheduleRow, ...] = ()
	recipient: str = ""
	language: str = ""
	customer_name: str = ""
	customer_type: str = ""
	customer_disabled: bool = False


@dataclass(frozen=True)
class Reminder:
	"""A submitted reminder (Dunning) of the invoice: its name, its date, when it was made, the rows of the payment
	schedule it names (`""` for an invoice without one), the level ERPNext counted for them, its flat sum and what was
	paid of its charges, both in the currency of the company."""

	name: str
	posting_date: date
	creation: str
	level: int
	rows: tuple[str, ...] = (WHOLE_INVOICE,)
	fee: Decimal = Decimal(0)
	paid: Decimal = Decimal(0)


@dataclass(frozen=True)
class Credit:
	"""A credit nobody has assigned yet that could be this invoice's payment: the document, its amount in the currency
	of the company and its date."""

	name: str
	amount: Decimal
	posting_date: date


@dataclass(frozen=True)
class BankValues:
	"""What the bank data of the company say: the date of the newest bank row of the bank account whose newest row is
	the oldest, and the credits nobody has assigned yet that could be this invoice's payment."""

	newest: date | None = None
	possible_payments: tuple[Credit, ...] = ()


@dataclass(frozen=True)
class DunningType:
	"""A Dunning Type of the company: its flat sum in the currency of the company and its yearly interest rate."""

	fee: Decimal
	rate: Decimal


@dataclass(frozen=True)
class CaseValues:
	"""Everything the facts of one case are made of: the invoice, its submitted reminders, the case rows, the reminder
	the case is about (None for a row or an invoice), the bank data, the Dunning Types of the company and the day."""

	invoice: InvoiceValues
	reminders: tuple[Reminder, ...]
	bank: BankValues
	today: date
	rows: tuple[str, ...] = (WHOLE_INVOICE,)
	subject_reminder: str | None = None
	default_type: str | None = None
	dunning_types: Mapping[str, DunningType] = field(default_factory=dict)


INVOICE_WAITING_FIELDS = ("docstatus", "outstanding_amount")
ROW_WAITING_FIELDS = ("docstatus", "parent")
REMINDER_WAITING_FIELDS = ("docstatus", "status")


def _positive(value: object) -> bool:
	try:
		amount = Decimal(str(value))
	except ArithmeticError:
		return False
	return amount.is_finite() and amount > 0


def invoice_waits(values: Mapping[str, object]) -> bool:
	"""Whether a proposal about an invoice still waits for a person: submitted, with an amount outstanding."""
	return values.get("docstatus") == 1 and _positive(values.get("outstanding_amount"))


def reminder_waits(values: Mapping[str, object]) -> bool:
	"""Whether a proposal about a reminder still waits for a person: the reminder is submitted and unresolved."""
	return values.get("docstatus") == 1 and values.get("status") == "Unresolved"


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


def case_outstanding(invoice: InvoiceValues, rows: Sequence[str]) -> Decimal:
	"""What is outstanding on the case rows: on the rows of the payment schedule, or on an invoice without one."""
	if tuple(rows) == (WHOLE_INVOICE,) or not invoice.schedule:
		return invoice.outstanding
	return sum((row.outstanding for row in invoice.schedule if row.name in rows), Decimal(0))


def case_due_dates(invoice: InvoiceValues, rows: Sequence[str]) -> tuple[date, ...]:
	"""The due dates of the case rows that are still outstanding, or the due date of an invoice without a schedule."""
	if tuple(rows) == (WHOLE_INVOICE,) or not invoice.schedule:
		return (invoice.due_date,) if invoice.due_date else ()
	return tuple(row.due_date for row in invoice.schedule if row.name in rows and row.outstanding > 0)


def _ordered(reminders: Sequence[Reminder]) -> list[Reminder]:
	return sorted(reminders, key=lambda item: (item.posting_date, item.creation, item.name))


def relevant(reminders: Sequence[Reminder], rows: Sequence[str]) -> list[Reminder]:
	"""The reminders that name at least one of the case rows, the oldest first."""
	return _ordered([item for item in reminders if set(item.rows) & set(rows)])


def first_reminders(reminders: Sequence[Reminder]) -> dict[str, date]:
	"""The date of the first reminder of each row that has had one."""
	found: dict[str, date] = {}
	for item in _ordered(reminders):
		for row in item.rows:
			found.setdefault(row, item.posting_date)
	return found


def credits_text(credits: Sequence[Credit]) -> str:
	"""The credits as the text a fact holds: each with its amount and date."""
	return json.dumps([[item.name, str(item.amount), item.posting_date.isoformat()] for item in credits])


def read_credits(text: object) -> list[Credit]:
	"""The credits from the text of their fact; what does not read is left out."""
	try:
		found = json.loads(text) if isinstance(text, str) else []
	except ValueError:
		return []
	credits = []
	for item in found if isinstance(found, list) else ():
		try:
			name, amount, day = item
			credits.append(Credit(str(name), Decimal(str(amount)), date.fromisoformat(day)))
		except TypeError, ValueError, ArithmeticError:
			continue
	return credits


def types_text(types: Mapping[str, DunningType]) -> str:
	"""The Dunning Types with their fee and rate as the text a fact holds."""
	return json.dumps(
		{name: [str(kind.fee), str(kind.rate)] for name, kind in sorted(types.items())}, ensure_ascii=False
	)


def read_types(text: object) -> dict[str, DunningType]:
	"""The Dunning Types from the text of their fact; what does not read is left out."""
	try:
		found = json.loads(text) if isinstance(text, str) else {}
	except ValueError:
		return {}
	types = {}
	for name, values in found.items() if isinstance(found, dict) else ():
		try:
			fee, rate = (Decimal(str(value)) for value in values)
		except TypeError, ValueError, ArithmeticError:
			continue
		if fee.is_finite() and rate.is_finite():
			types[name] = DunningType(fee, rate)
	return types


def facts(values: CaseValues) -> dict[str, object]:
	"""The facts of a case by key; what is not known is left out."""
	invoice, rows = values.invoice, tuple(values.rows)
	schedule = {row.name: row for row in invoice.schedule}
	ordered = _ordered(values.reminders)
	mine = relevant(ordered, rows)
	others = [item for item in ordered if item not in mine]
	charged = [item for item in mine if item.fee > 0]
	modes = (
		{schedule[row].mode for row in rows if row in schedule and schedule[row].mode}
		if invoice.schedule
		else set()
	)
	found: dict[str, object] = {
		INVOICE: invoice.name,
		CUSTOMER: invoice.customer,
		CUSTOMER_DISABLED: invoice.customer_disabled,
		STATE: invoice_state(invoice),
		ROWS: json.dumps(list(rows)),
		OUTSTANDING: case_outstanding(invoice, rows),
		CURRENCY: invoice.currency,
		MODES: json.dumps(sorted(modes), ensure_ascii=False),
		DUNNING_TYPES: types_text(values.dunning_types),
		FLAT_SUM_CLAIMED: max((item.fee for item in charged), default=Decimal(0)),
		FLAT_SUM_PAID: sum((item.paid for item in charged), Decimal(0)),
		FLAT_SUM_OTHER_ROWS: max((item.fee for item in others), default=Decimal(0)),
		POSSIBLE_PAYMENTS: len(values.bank.possible_payments),
		POSSIBLE_PAYMENT_NAMES: credits_text(values.bank.possible_payments),
		LATER_REMINDER: False,
	}
	dates = case_due_dates(invoice, rows)
	if dates:
		found[DUE_DATE] = min(dates)
		found[DAYS_OVERDUE] = (values.today - min(dates)).days
	for key, value in (
		(RECIPIENT, invoice.recipient.strip()),
		(LANGUAGE, invoice.language),
		(CUSTOMER_NAME, invoice.customer_name),
		(CUSTOMER_TYPE, invoice.customer_type),
		(DEFAULT_TYPE, values.default_type),
	):
		if value:
			found[key] = value
	if values.bank.newest:
		found[BANK_DATE] = values.bank.newest
		found[BANK_AGE] = (values.today - values.bank.newest).days
	if mine:
		found[FIRST_REMINDER_DATE] = mine[0].posting_date
	subject = next((item for item in ordered if item.name == values.subject_reminder), None)
	if values.subject_reminder is not None and subject is None:
		return found
	latest = subject or (mine[-1] if mine else None)
	if subject is not None:
		found[LEVEL] = subject.level
		found[LATER_REMINDER] = mine.index(subject) < len(mine) - 1
	else:
		found[LEVEL] = max((item.level for item in mine), default=0)
	if latest is not None:
		found[LAST_REMINDER] = latest.name
		found[DAYS_SINCE_REMINDER] = (values.today - latest.posting_date).days
	return found
