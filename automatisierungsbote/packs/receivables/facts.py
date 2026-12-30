"""The facts of the receivables pack, without Frappe: what a rule may test about a claim that is due for its next
dunning level, and how the answers of the sister apps and the values the site reads become those facts.

The pack decides; it does not compute the claim. Which claims are due for which level, what is outstanding on them,
the level reached, the charges, the interest periods and the payment deadline of the Dunning come from Forderungsbote
(`forderungsbote.api.due_reminders` and `preview_dunning`), and so do the actions of the level. What the pack adds are
the facts of the decision: the customer and whether it is disabled, the recipient, the days overdue, the bank data and
the credits nobody assigned yet.

A case of Forderungsbote is one invoice with the rows of its payment schedule that are due for the same level and
share their latest Dunning. The engine decides about one document, so every case has the one document it is decided
on (`subject_of`): its latest Dunning once a level was reached, the earliest of its rows otherwise, and an opening
invoice without a payment schedule as a whole. That is also what the three triggers of the pack name."""

import json
from collections.abc import Iterable, Mapping, Sequence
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
INVOICE, SCHEDULE, DUNNING = "Sales Invoice", "Payment Schedule", "Dunning"

INVOICE_KEY = "receivables.invoice"
CUSTOMER = "receivables.customer"
CUSTOMER_NAME = "receivables.customer_name"
CUSTOMER_DISABLED = "receivables.customer_disabled"
ROWS = "receivables.case_rows"
RECIPIENT = "receivables.recipient"
BANK_DATE = "receivables.bank_data_date"
BANK_AGE = "receivables.bank_data_age"
POSSIBLE_PAYMENTS = "receivables.possible_payments"
POSSIBLE_PAYMENT_NAMES = "receivables.possible_payment_names"
CLAIMS_APP = "receivables.forderungsbote_installed"
DISPATCH_APP = "receivables.versandbote_installed"
CLAIMS_STATUS = "receivables.forderungsbote_status"
DISPATCH_STATUS = "receivables.versandbote_status"
LANGUAGE = "receivables.language"
MODES = "receivables.modes_of_payment"
CUSTOMER_TYPE = "receivables.customer_type"
EVALUATED_ON = "receivables.evaluated_on"
PREVIOUS_DISPATCHES = "receivables.previous_dispatches"
DUE_DATE = "receivables.due_date"
DAYS_OVERDUE = "receivables.days_overdue"
OUTSTANDING = "receivables.outstanding"
CURRENCY = "receivables.currency"
LEVEL = "receivables.reminder_level"
NEXT_LEVEL = "receivables.next_level"
DUNNING_TYPE = "receivables.dunning_type"
CUSTOMER_KIND = "receivables.customer_kind"
DIRECT_DEBIT = "receivables.collected_by_direct_debit"
DUE_SINCE = "receivables.due_since"
LAST_REMINDER = "receivables.last_reminder"
DAYS_SINCE_REMINDER = "receivables.days_since_reminder"
FLAT_SUM = "receivables.flat_sum"
INTEREST = "receivables.interest"
TOTAL = "receivables.total"
DEADLINE = "receivables.payment_deadline"
PERIODS = "receivables.interest_periods"
CHARGES_NOTE = "receivables.charges_note"
INTEREST_PROBLEM = "receivables.interest_problem"
REFUSAL = "receivables.refusal"
ACTIONS = "receivables.level_actions"
DISPATCH_REFUSALS = "receivables.dispatch_refusals"

PRESENT, MISSING, OTHER_INTERFACE = "present", "missing", "other_interface"
APP_STATES = (
	(PRESENT, "Installed and speaks the interface"),
	(MISSING, "Not installed"),
	(OTHER_INTERFACE, "Installed, but speaks another interface"),
)
CUSTOMER_TYPES = (("Company", "A company"), ("Individual", "An individual"), ("Partnership", "A partnership"))
BUSINESS, CONSUMER = "Business", "Consumer"
CUSTOMER_KINDS = ((BUSINESS, "A business"), (CONSUMER, "A consumer"))
AUTOMATIC = "Automatic"
BY_CONFIRMATION = "By Confirmation"

FACTS = (
	Fact(INVOICE_KEY, FactType.CODE, "Invoice", document_type=INVOICE),
	Fact(CUSTOMER, FactType.CODE, "Customer of the invoice", document_type="Customer"),
	Fact(CUSTOMER_NAME, FactType.TEXT, "Name of the customer"),
	Fact(CUSTOMER_DISABLED, FactType.BOOLEAN, "The customer is disabled"),
	Fact(ROWS, FactType.TEXT, "Rows of the payment schedule the case is about"),
	Fact(RECIPIENT, FactType.TEXT, "E-mail address of the invoice's contact"),
	Fact(BANK_DATE, FactType.DATE, "Date of the stalest bank account of the company"),
	Fact(BANK_AGE, FactType.NUMBER, "Age of the bank data in days"),
	Fact(POSSIBLE_PAYMENTS, FactType.NUMBER, "Unassigned credits that could be this invoice's payment"),
	Fact(
		POSSIBLE_PAYMENT_NAMES,
		FactType.TEXT,
		"Unassigned credits that could be this invoice's payment, with amount and date",
	),
	Fact(CLAIMS_APP, FactType.BOOLEAN, "Forderungsbote answers for the claims"),
	Fact(DISPATCH_APP, FactType.BOOLEAN, "Versandbote sends the letters"),
	Fact(CLAIMS_STATUS, FactType.CODE, "State of Forderungsbote on the site", choices=APP_STATES),
	Fact(DISPATCH_STATUS, FactType.CODE, "State of Versandbote on the site", choices=APP_STATES),
	Fact(LANGUAGE, FactType.CODE, "Language of the invoice"),
	Fact(MODES, FactType.TEXT, "Modes of payment of the case rows"),
	Fact(CUSTOMER_TYPE, FactType.CODE, "Type of the customer", choices=CUSTOMER_TYPES),
	Fact(EVALUATED_ON, FactType.DATE, "Day of the evaluation"),
	Fact(PREVIOUS_DISPATCHES, FactType.TEXT, "Dispatches of the latest Dunning with their status"),
	Fact(DUE_DATE, FactType.DATE, "Earliest due date of the case"),
	Fact(DAYS_OVERDUE, FactType.NUMBER, "Days overdue"),
	Fact(OUTSTANDING, FactType.NUMBER, "Outstanding amount of the case"),
	Fact(CURRENCY, FactType.CODE, "Currency of the outstanding amount"),
	Fact(LEVEL, FactType.NUMBER, "Dunning level reached so far"),
	Fact(NEXT_LEVEL, FactType.NUMBER, "Dunning level due"),
	Fact(DUNNING_TYPE, FactType.CODE, "Dunning Type of the level due", document_type="Dunning Type"),
	Fact(CUSTOMER_KIND, FactType.CODE, "Kind of customer", choices=CUSTOMER_KINDS),
	Fact(DIRECT_DEBIT, FactType.BOOLEAN, "A row of the case is collected by SEPA direct debit"),
	Fact(DUE_SINCE, FactType.DATE, "Day the level became due"),
	Fact(LAST_REMINDER, FactType.CODE, "Latest Dunning of the case", document_type=DUNNING),
	Fact(DAYS_SINCE_REMINDER, FactType.NUMBER, "Days since the latest Dunning"),
	Fact(FLAT_SUM, FactType.NUMBER, "Flat sum the Dunning claims"),
	Fact(INTEREST, FactType.NUMBER, "Interest the Dunning claims"),
	Fact(TOTAL, FactType.NUMBER, "Total the Dunning claims"),
	Fact(DEADLINE, FactType.DATE, "Payment deadline of the Dunning"),
	Fact(PERIODS, FactType.TEXT, "Interest periods of the Dunning"),
	Fact(CHARGES_NOTE, FactType.TEXT, "Notes on the charges"),
	Fact(INTEREST_PROBLEM, FactType.TEXT, "Why the interest cannot be computed"),
	Fact(REFUSAL, FactType.CODE, "Why Forderungsbote would not make the Dunning"),
	Fact(ACTIONS, FactType.TEXT, "Actions of the level"),
	Fact(DISPATCH_REFUSALS, FactType.TEXT, "Why Versandbote would not send by a rule"),
)


@dataclass(frozen=True)
class OwnerCase:
	"""A case as `forderungsbote.api.due_reminders` answers it: the invoice, the rows of its payment schedule (empty
	for an opening invoice without one), the customer and its kind, whether it is disabled, the currency and what is
	outstanding in the currency of the receivable account, the earliest due date, the level reached, the Dunning Type
	and number of the level due, the day it became due, the latest Dunning and its date, and whether a row is collected
	by SEPA direct debit."""

	sales_invoice: str
	payment_schedules: tuple[str, ...]
	customer: str
	customer_kind: str
	customer_disabled: bool
	currency: str
	outstanding: Decimal
	due_date: date
	level_reached: int
	dunning_type: str
	dunning_level: int
	due_since: date
	last_reminder: str | None = None
	last_reminder_date: date | None = None
	collected_by_sepa_direct_debit: bool = False
	collected_by_creditor: bool | None = None

	@property
	def rows(self) -> tuple[str, ...]:
		return self.payment_schedules or (WHOLE_INVOICE,)


def owner_case(answer: Mapping[str, object]) -> OwnerCase | None:
	"""A case of Forderungsbote from its answer, or None when the answer does not read as one."""
	try:
		rows = tuple(str(row) for row in answer.get("payment_schedules") or () if row)
		found = OwnerCase(
			sales_invoice=_text(answer["sales_invoice"]),
			payment_schedules=rows,
			customer=_text(answer["customer"]),
			customer_kind=_text(answer["customer_kind"]),
			customer_disabled=bool(answer.get("customer_disabled")),
			currency=_text(answer["currency"]),
			outstanding=_decimal(answer["outstanding"]),
			due_date=_date(answer["due_date"]),
			level_reached=_whole(answer["level_reached"]),
			dunning_type=_text(answer["dunning_type"]),
			dunning_level=_whole(answer["dunning_level"]),
			due_since=_date(answer["due_since"]),
			last_reminder=str(answer["last_reminder"]) if answer.get("last_reminder") else None,
			last_reminder_date=_date(answer["last_reminder_date"])
			if answer.get("last_reminder_date")
			else None,
			collected_by_sepa_direct_debit=answer.get("collected_by_sepa_direct_debit") is True,
			collected_by_creditor=answer["collected_by_creditor"] is True
			if "collected_by_creditor" in answer
			else None,
		)
	except KeyError, TypeError, ValueError, ArithmeticError:
		return None
	return found


def _text(value: object) -> str:
	if not isinstance(value, str) or not value:
		raise ValueError("no text")
	return value


def _decimal(value: object) -> Decimal:
	if isinstance(value, bool) or not isinstance(value, Decimal | int | str):
		raise TypeError("no amount")
	amount = Decimal(str(value))
	if not amount.is_finite():
		raise ValueError("no finite amount")
	return amount


def _date(value: object) -> date:
	if isinstance(value, date):
		return value
	return date.fromisoformat(str(value))


def _whole(value: object) -> int:
	if isinstance(value, bool) or not isinstance(value, int):
		raise TypeError("no whole number")
	return value


def subject_of(case: OwnerCase) -> tuple[str, str]:
	"""The document a case is decided on: its latest Dunning once a level was reached, the earliest of its rows
	otherwise, an opening invoice without a payment schedule as a whole."""
	if case.level_reached and case.last_reminder:
		return DUNNING, case.last_reminder
	if case.payment_schedules:
		return SCHEDULE, case.payment_schedules[0]
	return INVOICE, case.sales_invoice


def case_for(cases: Iterable[OwnerCase], doctype: str, name: str) -> OwnerCase | None:
	"""The case decided on the document, or None where the document decides no case due now."""
	return next((case for case in cases if subject_of(case) == (doctype, name)), None)


def subjects(cases: Iterable[OwnerCase], doctype: str, since: date | None) -> list[str]:
	"""The documents of a type the due cases are decided on, for cases due on or after `since` (None: none)."""
	if since is None:
		return []
	return sorted(
		{subject_of(case)[1] for case in cases if subject_of(case)[0] == doctype and case.due_date >= since}
	)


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
class PartyValues:
	"""What the site reads of the invoice and its customer for the decision."""

	invoice: str
	customer: str
	rows: tuple[str, ...] = (WHOLE_INVOICE,)
	customer_name: str = ""
	customer_disabled: bool = False
	recipient: str = ""
	language: str = ""
	customer_type: str = ""
	modes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Preview:
	"""What Forderungsbote's `preview_dunning` computes for the case, or the code of its refusal."""

	flat_sum: Decimal = Decimal(0)
	total_interest: Decimal = Decimal(0)
	grand_total: Decimal = Decimal(0)
	payment_deadline: date | None = None
	interest_problem: str = ""
	charges_note: str = ""
	periods: tuple[Mapping[str, object], ...] = ()
	refusal: str = ""


@dataclass(frozen=True)
class CaseValues:
	"""Everything the facts of one case are made of: the party, the day, the state of each sister app on the site,
	and, where Forderungsbote finds the case due, the bank data, the case and its preview from Forderungsbote, the
	actions of the level, by dispatch rule why Versandbote would not send by it, and the dispatches of the latest
	Dunning with their status (None where Versandbote cannot say)."""

	party: PartyValues
	today: date
	claims_status: str = PRESENT
	dispatch_status: str = MISSING
	bank: BankValues = field(default_factory=BankValues)
	case: OwnerCase | None = None
	preview: Preview | None = None
	actions: tuple[Mapping[str, object], ...] = ()
	dispatch_refusals: Mapping[str, str] = field(default_factory=dict)
	previous_dispatches: tuple[Mapping[str, object], ...] | None = None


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


def _plain(value: object) -> object:
	"""A value of an interest period as text where JSON has no exact type for it: a date, and an amount or rate, which
	the site gives as a float of its Currency, Float or Percent field."""
	if isinstance(value, date):
		return value.isoformat()
	if isinstance(value, Decimal):
		return str(value)
	if isinstance(value, float):
		return str(Decimal(str(value)))
	return value


PERIOD_KEYS = (
	"sales_invoice",
	"payment_schedule",
	"from_date",
	"to_date",
	"days",
	"outstanding",
	"reference_rate",
	"spread",
	"rate",
	"amount",
	"carried_from",
)
ACTION_KEYS = ("action", "channel", "print_format", "execution", "dispatch_rule", "dispatch_rule_title")


def periods_text(periods: Sequence[Mapping[str, object]]) -> str:
	"""The interest periods as the text a fact holds."""
	return json.dumps([{key: _plain(period.get(key)) for key in PERIOD_KEYS} for period in periods])


def actions_text(actions: Sequence[Mapping[str, object]]) -> str:
	"""The actions of the level as the text a fact holds, in their order."""
	return json.dumps([{key: action.get(key) or None for key in ACTION_KEYS} for action in actions])


def read_list(text: object) -> list[dict]:
	"""The list of mappings a text fact holds; what does not read is left out."""
	try:
		found = json.loads(text) if isinstance(text, str) else []
	except ValueError:
		return []
	return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []


def read_refusals(text: object) -> dict[str, str] | None:
	"""The refusals of Versandbote by dispatch rule from their fact, or None where the fact holds none."""
	try:
		found = json.loads(text) if isinstance(text, str) else None
	except ValueError:
		return None
	if not isinstance(found, dict):
		return None
	return {str(key): str(value) for key, value in found.items() if value}


def facts(values: CaseValues) -> dict[str, object]:
	"""The facts of a case by key; what is not known is left out. Without Forderungsbote only the facts of the
	party, the bank and the state of the sister apps are known."""
	party, case = values.party, values.case
	found: dict[str, object] = {
		INVOICE_KEY: party.invoice,
		CUSTOMER: party.customer,
		CUSTOMER_DISABLED: party.customer_disabled,
		ROWS: json.dumps(list(party.rows)),
		POSSIBLE_PAYMENTS: len(values.bank.possible_payments),
		POSSIBLE_PAYMENT_NAMES: credits_text(values.bank.possible_payments),
		CLAIMS_APP: values.claims_status == PRESENT,
		DISPATCH_APP: values.dispatch_status == PRESENT,
		CLAIMS_STATUS: values.claims_status,
		DISPATCH_STATUS: values.dispatch_status,
		EVALUATED_ON: values.today,
		MODES: json.dumps(sorted(set(party.modes)), ensure_ascii=False),
	}
	for key, value in (
		(RECIPIENT, party.recipient.strip()),
		(CUSTOMER_NAME, party.customer_name),
		(LANGUAGE, party.language),
		(CUSTOMER_TYPE, party.customer_type),
	):
		if value:
			found[key] = value
	if values.bank.newest:
		found[BANK_DATE] = values.bank.newest
		found[BANK_AGE] = (values.today - values.bank.newest).days
	if case is None:
		return found
	found |= {
		ROWS: json.dumps(list(case.rows)),
		DUE_DATE: case.due_date,
		DAYS_OVERDUE: (values.today - case.due_date).days,
		OUTSTANDING: case.outstanding,
		CURRENCY: case.currency,
		LEVEL: case.level_reached,
		NEXT_LEVEL: case.dunning_level,
		DUNNING_TYPE: case.dunning_type,
		CUSTOMER_KIND: case.customer_kind,
		DIRECT_DEBIT: case.collected_by_sepa_direct_debit
		if case.collected_by_creditor is None
		else case.collected_by_creditor,
		DUE_SINCE: case.due_since,
		ACTIONS: actions_text(values.actions),
	}
	if values.dispatch_status == PRESENT:
		found[DISPATCH_REFUSALS] = json.dumps(dict(sorted(values.dispatch_refusals.items())))
	if values.previous_dispatches is not None:
		found[PREVIOUS_DISPATCHES] = json.dumps(
			[
				{"dispatch": item.get("name"), "status": item.get("status")}
				for item in values.previous_dispatches
			]
		)
	if case.last_reminder:
		found[LAST_REMINDER] = case.last_reminder
	if case.last_reminder_date:
		found[DAYS_SINCE_REMINDER] = (values.today - case.last_reminder_date).days
	preview = values.preview
	if preview is None:
		return found
	if preview.refusal:
		found[REFUSAL] = preview.refusal
		return found
	found |= {
		FLAT_SUM: preview.flat_sum,
		INTEREST: preview.total_interest,
		TOTAL: preview.grand_total,
		PERIODS: periods_text(preview.periods),
	}
	for key, value in (
		(DEADLINE, preview.payment_deadline),
		(CHARGES_NOTE, preview.charges_note),
		(INTEREST_PROBLEM, preview.interest_problem),
	):
		if value:
			found[key] = value
	return found
