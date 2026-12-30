"""The action of the receivables pack, without Frappe: the Dunning of a case that is due for its next level, its
parameters, its preview and how a person reads it.

`build(facts, parameters)` returns the preview: the document the case is decided on, the invoice, the case rows, the
level due and its Dunning Type, what Forderungsbote's `preview_dunning` computes for it (flat sum, interest periods,
interest, total, payment deadline, the notes on charges not carried forward, why interest cannot be computed, or why it
would not make the Dunning), the actions of the level with the dispatch rule each names, and what the checks read. The
execution hands the outstanding amount and the level reached of the preview to Forderungsbote, which refuses a case
that changed since. The letter texts are the Dunning Letter Texts of the level in ERPNext, the e-mail texts those of
the dispatch rules in Versandbote; the pack has none of its own."""

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.display import (
	DocumentView,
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
from automatisierungsbote.core.recheck import OF_THE_DAY
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.packs.receivables import facts as keys

SEND_REMINDER = "receivables.send_reminder"
TITLE = "Make the Dunning of the level and hand it to dispatch"
SUMMARY = (
	"Has Forderungsbote make and submit the Dunning of the level due, with the charges, interest and deadline of "
	"the level, and hands it to Versandbote by the dispatch rule each action of the level names."
)
DEFAULT_BANK_DAYS = 3
DEFAULT_IGNORED_CREDIT = Decimal("4.99")
PARAMETERS = (
	Parameter(
		"bank_days",
		ParameterType.NUMBER,
		"Bank data at most so many days old",
		"Without a bank row of the company that recent, no Dunning goes out automatically; 3 if empty.",
	),
	Parameter(
		"excluded_customers",
		ParameterType.LINKS,
		"Customers never dunned automatically",
		"A Dunning for them is only ever proposed.",
		document_type="Customer",
	),
	Parameter(
		"ignored_credit",
		ParameterType.NUMBER,
		"Credits up to this amount are ignored",
		"A credit nobody assigned of at most this amount, such as a cent overpaid, does not keep a Dunning from "
		"going out automatically; 4.99 if empty, as the least outstanding amount of the starter rules.",
	),
	Parameter(
		"max_automatic_days",
		ParameterType.NUMBER,
		"Automatic at most so many days overdue",
		"A case overdue for longer is only proposed. Empty: no limit.",
	),
)

NOT_RECALLED = "A sent letter cannot be recalled. Undo cancels the Dunning only."
COMPUTED_FOR_THE_DAY = (
	"Forderungsbote computed the charges and the deadline for the day named above; confirmed on a later day, the case "
	"is evaluated again and shows the figures of that day before anything is made."
)
TEXTS = (
	TITLE,
	SUMMARY,
	NOT_RECALLED,
	COMPUTED_FOR_THE_DAY,
	"Dunning level {level} for {invoice} with {dunning_type}",
	"Dunning to make and send",
	"Customer to dun",
	"Kind of customer",
	"Level reached so far",
	"Outstanding amount",
	"Computed for",
	"Flat sum",
	"Interest",
	"Interest period",
	"{from_date} to {to_date}: {days} days at {rate} % on {outstanding}, {amount}",
	"Total",
	"Payment deadline",
	"Notes on the charges",
	"Why the interest cannot be computed",
	"Forderungsbote would not make it",
	"Recipient",
	"Action",
	"{action}, {execution}, by the rule {rule}",
	"{action}, {execution}, without a dispatch rule",
	"Invoice {invoice}, due {due_date}",
	"Business",
	"Consumer",
	"Send by E-Mail",
	"Send by Post",
	"Hand Over to Collection",
	"Automatic",
	"By Confirmation",
	"Invoice {invoice}, reminder {reminder}",
)


def _number(value: object, default: int | None) -> int | None:
	if isinstance(value, bool) or not isinstance(value, int | Decimal):
		return default
	number = int(value)
	return number if number >= 0 and number == value else default


def _names(value: object) -> list[str]:
	if isinstance(value, str) or not isinstance(value, list | tuple):
		return []
	return [item for item in value if isinstance(item, str) and item]


def _count(value: object) -> bool:
	return isinstance(value, int) and not isinstance(value, bool)


def _amount_parameter(value: object, default: Decimal) -> Decimal:
	if isinstance(value, bool) or not isinstance(value, int | Decimal) or value < 0:
		return default
	return Decimal(value)


def credits_shown(credits: list[keys.Credit], ignored: Decimal) -> str:
	"""The credits that count, each with its amount and date, as the check names them; a credit of at most `ignored`
	does not count."""
	return ", ".join(
		f"{item.name} ({item.amount}, {item.posting_date.isoformat()})"
		for item in credits
		if abs(item.amount) > ignored
	)


def _rows(value: object) -> list[str]:
	try:
		rows = json.loads(value) if isinstance(value, str) else None
	except ValueError:
		return []
	return [item for item in rows if isinstance(item, str)] if isinstance(rows, list) else []


def subject(facts: Mapping[str, object]) -> list[str] | None:
	"""The document the case is decided on, as `facts.subject_of` names it, from the facts."""
	invoice, rows, reached = facts.get(keys.INVOICE_KEY), _rows(facts.get(keys.ROWS)), facts.get(keys.LEVEL)
	reminder = facts.get(keys.LAST_REMINDER)
	if not isinstance(invoice, str) or not _count(reached):
		return None
	if reached and isinstance(reminder, str) and reminder:
		return [keys.DUNNING, reminder]
	if rows and rows != [keys.WHOLE_INVOICE]:
		return [keys.SCHEDULE, rows[0]]
	return [keys.INVOICE, invoice]


def build(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The preview of the Dunning of a case."""
	bank_days = _number(parameters.get("bank_days"), DEFAULT_BANK_DAYS)
	most = _number(parameters.get("max_automatic_days"), None)
	age, overdue = facts.get(keys.BANK_AGE), facts.get(keys.DAYS_OVERDUE)
	refusals = keys.read_refusals(facts.get(keys.DISPATCH_REFUSALS))
	return {
		"subject": subject(facts),
		"invoice": facts.get(keys.INVOICE_KEY),
		"rows": _rows(facts.get(keys.ROWS)),
		"customer": facts.get(keys.CUSTOMER),
		"customer_name": facts.get(keys.CUSTOMER_NAME) or facts.get(keys.CUSTOMER),
		"customer_kind": facts.get(keys.CUSTOMER_KIND),
		"customer_disabled": facts.get(keys.CUSTOMER_DISABLED),
		"reminder": facts.get(keys.LAST_REMINDER),
		"level_reached": facts.get(keys.LEVEL),
		"level": facts.get(keys.NEXT_LEVEL),
		"dunning_type": facts.get(keys.DUNNING_TYPE),
		"outstanding": facts.get(keys.OUTSTANDING),
		"currency": facts.get(keys.CURRENCY),
		"due_date": facts.get(keys.DUE_DATE),
		"due_since": facts.get(keys.DUE_SINCE),
		"claims_app": facts.get(keys.CLAIMS_APP),
		"claims_status": facts.get(keys.CLAIMS_STATUS),
		"refusal": facts.get(keys.REFUSAL) or "",
		OF_THE_DAY: {
			"day": facts.get(keys.EVALUATED_ON),
			"flat_sum": facts.get(keys.FLAT_SUM),
			"total_interest": facts.get(keys.INTEREST),
			"grand_total": facts.get(keys.TOTAL),
			"payment_deadline": facts.get(keys.DEADLINE),
			"periods": keys.read_list(facts.get(keys.PERIODS)),
			"charges_note": facts.get(keys.CHARGES_NOTE) or "",
			"interest_problem": facts.get(keys.INTEREST_PROBLEM) or "",
		},
		"actions": keys.read_list(facts.get(keys.ACTIONS)) if keys.ACTIONS in facts else None,
		"dispatch_app": facts.get(keys.DISPATCH_APP),
		"dispatch_status": facts.get(keys.DISPATCH_STATUS),
		"previous_dispatches": keys.read_list(facts.get(keys.PREVIOUS_DISPATCHES))
		if keys.PREVIOUS_DISPATCHES in facts
		else None,
		"dispatch_refusals": refusals or {},
		"recipient": facts.get(keys.RECIPIENT) or "",
		"direct_debit": facts.get(keys.DIRECT_DEBIT),
		"bank_data_date": facts.get(keys.BANK_DATE),
		"bank_days": bank_days,
		"bank_data_fresh": _count(age) and age <= bank_days,  # type: ignore[operator]
		"possible_payments": credits_shown(
			keys.read_credits(facts.get(keys.POSSIBLE_PAYMENT_NAMES)),
			_amount_parameter(parameters.get("ignored_credit"), DEFAULT_IGNORED_CREDIT),
		),
		"excluded_customers": _names(parameters.get("excluded_customers")),
		"within_automatic_days": most is None or (_count(overdue) and overdue <= most),  # type: ignore[operator]
	}


def _money(amount: object, currency: object) -> object:
	"""An amount of the preview, or of an interest period, where it is written as text, with its currency."""
	try:
		value = Decimal(amount) if isinstance(amount, Decimal | str) else None
	except ArithmeticError:
		value = None
	if value is None or not value.is_finite():
		return ""
	return Money(value, currency if isinstance(currency, str) else None)


def _day(value: object) -> object:
	"""A day of an interest period, written as text in the preview."""
	try:
		return date.fromisoformat(value) if isinstance(value, str) else ""
	except ValueError:
		return value


def _rate(value: object) -> object:
	"""A rate of an interest period, written as text in the preview, as a number the user interface formats."""
	try:
		return Decimal(value) if isinstance(value, str) else value
	except ArithmeticError:
		return value


def _period(period: Mapping[str, object], currency: object) -> Row:
	return Row(
		"Interest period",
		Sentence(
			"{from_date} to {to_date}: {days} days at {rate} % on {outstanding}, {amount}",
			{
				"from_date": _day(period.get("from_date")),
				"to_date": _day(period.get("to_date")),
				"days": period.get("days"),
				"rate": _rate(period.get("rate")),
				"outstanding": _money(period.get("outstanding"), currency),
				"amount": _money(period.get("amount"), currency),
			},
		),
	)


def _action(action: Mapping[str, object]) -> Row:
	values = {
		"action": Term(str(action.get("action") or "")),
		"execution": Term(str(action.get("execution") or keys.BY_CONFIRMATION)),
	}
	rule = action.get("dispatch_rule_title") or action.get("dispatch_rule")
	if rule:
		return Row(
			"Action", Sentence("{action}, {execution}, by the rule {rule}", {**values, "rule": str(rule)})
		)
	return Row("Action", Sentence("{action}, {execution}, without a dispatch rule", values))


def computed(preview: Mapping[str, object]) -> Mapping[str, object]:
	"""What Forderungsbote computed for the day of the evaluation, with that day; empty where the preview has none."""
	found = preview.get(OF_THE_DAY)
	return found if isinstance(found, Mapping) else {}


def describe(preview: Mapping[str, object]) -> ProposalView:
	"""The Dunning as a person reads it in the review queue: the case, what Forderungsbote computes for it, and the
	actions of the level with the dispatch rule each names."""
	invoice = preview.get("invoice") or ""
	currency = preview.get("currency")
	customer = preview.get("customer")
	rows = [
		Row("Customer to dun", Reference(customer, (("Customer", "name"),), titled=True))
		if isinstance(customer, str) and customer
		else Row("Customer to dun", ""),
		Row(
			"Kind of customer",
			Term(str(preview.get("customer_kind") or "")) if preview.get("customer_kind") else "",
		),
		Row(
			"Level reached so far",
			preview.get("level_reached") if preview.get("level_reached") is not None else "",
		),
		Row("Outstanding amount", _money(preview.get("outstanding"), currency)),
	]
	day = computed(preview)
	if preview.get("refusal"):
		rows.append(Row("Forderungsbote would not make it", str(preview["refusal"])))
	else:
		rows += [
			Row("Computed for", day.get("day") or ""),
			Row("Flat sum", _money(day.get("flat_sum"), currency)),
			*(
				_period(period, currency)
				for period in day.get("periods") or ()
				if isinstance(period, Mapping)
			),
			Row("Interest", _money(day.get("total_interest"), currency)),
			Row("Total", _money(day.get("grand_total"), currency)),
			Row("Payment deadline", day.get("payment_deadline") or ""),
		]
		for label, key in (
			("Notes on the charges", "charges_note"),
			("Why the interest cannot be computed", "interest_problem"),
		):
			if day.get(key):
				rows.append(Row(label, str(day[key])))
	rows.append(Row("Recipient", preview.get("recipient") or ""))
	rows += [_action(action) for action in preview.get("actions") or () if isinstance(action, Mapping)]
	return ProposalView(
		Sentence(
			"Dunning level {level} for {invoice} with {dunning_type}",
			{
				"level": preview.get("level") if preview.get("level") is not None else "",
				"invoice": Link(keys.INVOICE, invoice) if invoice else "",
				"dunning_type": Link("Dunning Type", preview["dunning_type"])
				if isinstance(preview.get("dunning_type"), str) and preview.get("dunning_type")
				else "",
			},
		),
		VoucherView(Term("Dunning to make and send"), tuple(rows)),
		(Sentence(NOT_RECALLED), Sentence(COMPUTED_FOR_THE_DAY)),
		why_states=("info", "info"),
	)


def describe_case(facts: Mapping[str, object]) -> DocumentView:
	"""The case as a person reads it in the form and the list of decisions: the invoice it belongs to, with the due
	date of its rows or the Dunning it follows up, and the facts the rules read."""
	invoice = facts.get(keys.INVOICE_KEY)
	link = Link(keys.INVOICE, invoice) if isinstance(invoice, str) and invoice else ""
	reminder = facts.get(keys.LAST_REMINDER)
	headline = (
		Sentence(
			"Invoice {invoice}, reminder {reminder}",
			{"invoice": link, "reminder": Link(keys.DUNNING, reminder)},
		)
		if isinstance(reminder, str) and reminder
		else Sentence(
			"Invoice {invoice}, due {due_date}",
			{"invoice": link, "due_date": facts.get(keys.DUE_DATE)},
		)
	)
	labels = {fact.key: fact.label for fact in keys.FACTS}
	chosen = {fact.key for fact in keys.FACTS if fact.choices}
	shown = (
		keys.CUSTOMER_NAME,
		keys.CLAIMS_APP,
		keys.OUTSTANDING,
		keys.DAYS_OVERDUE,
		keys.LEVEL,
		keys.NEXT_LEVEL,
		keys.DUNNING_TYPE,
		keys.CUSTOMER_KIND,
		keys.RECIPIENT,
	)
	return DocumentView(
		headline,
		tuple(
			Row(labels[key], Term(str(facts[key])) if key in chosen else facts[key])
			for key in shown
			if key in facts
		),
		tuple(labels[key] for key in shown if key not in facts),
		Summary(
			day=facts.get(keys.DUE_DATE),
			amount=facts.get(keys.OUTSTANDING),
			party=facts.get(keys.CUSTOMER_NAME),
		),
	)
