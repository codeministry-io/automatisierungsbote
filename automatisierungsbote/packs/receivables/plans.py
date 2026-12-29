"""The action of the receivables pack, without Frappe: the reminder that is sent for an overdue case, its
parameters, its preview, its texts and how a person reads it.

`build(facts, parameters)` returns the preview: the invoice, the case rows and the level of the reminder, the
recipient, the copy, the sender, the Dunning Type, whether a copy of the invoice is attached, the payment deadline in
days, from when interest runs, the subject and the message (the rule's own texts, or the defaults of the level in the
language of the invoice), the charges the Dunning is expected to claim, the texts as they read with what is known now,
and what the checks read. Nothing in it changes from one day to the next while the case stays the same, so a waiting
proposal is not recorded again every day: the deadline is a number of days, which the site turns into a date when it
sends, the interest is a start and a rate, and the bank data are fresh or not.

The texts take placeholders: `{customer}`, `{invoice}`, `{due_date}`, `{outstanding}`, `{total}`, `{deadline}`,
`{level}` and `{company}`; `render` fills them, and leaves a placeholder it does not know as it is."""

import json
from collections.abc import Mapping
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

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
	number_text,
)
from automatisierungsbote.core.registry import RULE_COMPANY, LinkFilter, Parameter, ParameterType
from automatisierungsbote.packs.receivables import charges
from automatisierungsbote.packs.receivables import facts as keys

SEND_REMINDER = "receivables.send_reminder"
TITLE = "Send a payment reminder"
SUMMARY = (
	"Makes the Dunning of the invoice with ERPNext, which counts its level and takes the fee and the interest rate "
	"from the Dunning Type, submits it and sends it by e-mail to the contact of the invoice with the Dunning as PDF."
)
DEFAULT_PAYMENT_DAYS = 14
DEFAULT_BANK_DAYS = 3
DEFAULT_IGNORED_CREDIT = Decimal("4.99")
PLACEHOLDERS = ("customer", "invoice", "due_date", "outstanding", "total", "deadline", "level", "company")
PLACEHOLDER_HELP = (
	("customer", "the name of the customer"),
	("invoice", "the number of the invoice"),
	("due_date", "the due date of the invoice"),
	("outstanding", "the outstanding amount of the invoice with its currency"),
	("total", "the total the Dunning claims, with its charges"),
	("deadline", "the date by which the customer is asked to pay"),
	("level", "the level of the reminder"),
	("company", "the name of the company"),
)
PARAMETERS = (
	Parameter(
		"dunning_type",
		ParameterType.LINK,
		"Dunning Type to use",
		"Sets the fee and the interest rate of the Dunning. Empty: the default type of the company. A first reminder "
		"needs a type without fee and interest.",
		document_type="Dunning Type",
		filters=(LinkFilter("company", "=", RULE_COMPANY, "dunning types of the rule's company"),),
	),
	Parameter(
		"payment_days",
		ParameterType.NUMBER,
		"Payment deadline in days",
		"The letter asks the customer to pay within so many days after it is sent; 14 if empty.",
	),
	Parameter(
		"interest_from_due_date",
		ParameterType.CHECK,
		"Interest from the due date",
		"Only where the due dates are agreed by contract. Otherwise interest runs from the day after the first "
		"reminder of the invoice.",
	),
	Parameter(
		"email_account",
		ParameterType.LINK,
		"Sender of the e-mail",
		"The e-mail account the reminder is sent from. Empty: the default outgoing account of the site.",
		document_type="Email Account",
		filters=(LinkFilter("enable_outgoing", "=", True, "e-mail accounts that send"),),
	),
	Parameter(
		"bcc",
		ParameterType.TEXT,
		"Blind copy to",
		"Addresses that receive a blind copy, separated by commas.",
	),
	Parameter(
		"attach_invoice",
		ParameterType.CHECK,
		"Attach a copy of the invoice",
		"A PDF of the invoice in its default print format is attached beside the Dunning.",
	),
	Parameter(
		"subject",
		ParameterType.TEXT,
		"Subject of the e-mail",
		"Empty: the subject of the level in the language of the invoice.",
		placeholders=PLACEHOLDERS,
		placeholder_help=PLACEHOLDER_HELP,
	),
	Parameter(
		"message",
		ParameterType.TEXT,
		"Text of the e-mail",
		"Empty: the text of the level in the language of the invoice. A new line is written as \\n.",
		placeholders=PLACEHOLDERS,
		placeholder_help=PLACEHOLDER_HELP,
	),
	Parameter(
		"bank_days",
		ParameterType.NUMBER,
		"Bank data at most so many days old",
		"Without a bank row of the company that recent, no reminder goes out automatically; 3 if empty.",
	),
	Parameter(
		"collected_modes",
		ParameterType.LINKS,
		"Modes of payment the company collects itself",
		"Such as a direct debit: an invoice with one of them in its payment schedule is not reminded automatically.",
		document_type="Mode of Payment",
	),
	Parameter(
		"excluded_customers",
		ParameterType.LINKS,
		"Customers never reminded automatically",
		"A reminder for them is only ever proposed.",
		document_type="Customer",
	),
	Parameter(
		"ignored_credit",
		ParameterType.NUMBER,
		"Credits up to this amount are ignored",
		"A credit nobody assigned of at most this amount, such as a cent overpaid, does not keep a reminder from "
		"going out automatically; 4.99 if empty, as the least outstanding amount of the starter rules.",
	),
	Parameter(
		"max_automatic_days",
		ParameterType.NUMBER,
		"Automatic at most so many days overdue",
		"A case overdue for longer is only proposed. Empty: no limit.",
	),
)

GERMAN, ENGLISH = "de", "en"
SUBJECTS = {
	(GERMAN, 1): "Zahlungserinnerung zur Rechnung {invoice}",
	(GERMAN, 2): "1. Mahnung zur Rechnung {invoice}",
	(GERMAN, 3): "2. Mahnung zur Rechnung {invoice}",
	(ENGLISH, 1): "Payment reminder for invoice {invoice}",
	(ENGLISH, 2): "First reminder for invoice {invoice}",
	(ENGLISH, 3): "Second reminder for invoice {invoice}",
}
MESSAGES = {
	(GERMAN, 1): (
		"Guten Tag,\n\n"
		"sicher ist es Ihnen im Alltag entgangen: Unsere Rechnung {invoice}, fällig am {due_date}, ist noch offen. "
		"Bitte überweisen Sie den offenen Betrag von {outstanding} bis zum {deadline}.\n\n"
		"Die Zahlungserinnerung liegt als PDF bei. Falls Sie die Zahlung in den letzten Tagen bereits veranlasst "
		"haben, betrachten Sie dieses Schreiben bitte als gegenstandslos.\n\n"
		"Freundliche Grüße\n{company}"
	),
	(GERMAN, 2): (
		"Guten Tag,\n\n"
		"trotz unserer Zahlungserinnerung ist die Rechnung {invoice}, fällig am {due_date}, weiterhin offen. "
		"Bitte überweisen Sie den in der beigefügten Mahnung genannten Gesamtbetrag von {total} bis zum {deadline}.\n\n"
		"Freundliche Grüße\n{company}"
	),
	(GERMAN, 3): (
		"Guten Tag,\n\n"
		"die Rechnung {invoice}, fällig am {due_date}, ist trotz unserer Mahnung weiterhin offen. "
		"Bitte überweisen Sie den in der beigefügten Mahnung genannten Gesamtbetrag von {total} bis spätestens "
		"{deadline}.\n\n"
		"Freundliche Grüße\n{company}"
	),
	(ENGLISH, 1): (
		"Hello,\n\n"
		"our invoice {invoice}, due on {due_date}, may have slipped your attention: it is still open. "
		"Please pay the outstanding amount of {outstanding} by {deadline}.\n\n"
		"The payment reminder is attached as a PDF. If you have paid in the last few days, please disregard this "
		"letter.\n\n"
		"Kind regards\n{company}"
	),
	(ENGLISH, 2): (
		"Hello,\n\n"
		"despite our payment reminder, invoice {invoice}, due on {due_date}, is still open. "
		"Please pay the total of {total} named in the attached reminder by {deadline}.\n\n"
		"Kind regards\n{company}"
	),
	(ENGLISH, 3): (
		"Hello,\n\n"
		"invoice {invoice}, due on {due_date}, is still open despite our reminder. "
		"Please pay the total of {total} named in the attached reminder by {deadline} at the latest.\n\n"
		"Kind regards\n{company}"
	),
}
"""The default subjects and messages of each level in German and English; a level above the last has the texts of the
last."""
LAST_LEVEL = 3

NOT_RECALLED = "The e-mail cannot be recalled once it is sent. Undo cancels the Dunning only."
INTEREST_NOTE = "The interest is worked out on the day of sending, from the day after the start below."
SENDING_DEADLINE = {GERMAN: "Versanddatum + {days} Tage", ENGLISH: "date of sending + {days} days"}
PLUS_INTEREST = {GERMAN: "{amount} zzgl. Zinsen", ENGLISH: "{amount} plus interest"}
"""How the texts of the review queue read where the value is only known when the reminder is sent."""
TEXTS = (
	TITLE,
	SUMMARY,
	NOT_RECALLED,
	INTEREST_NOTE,
	"Send reminder level {level} for {invoice} to {recipient}",
	"Payment reminder to send",
	"Customer to remind",
	"Outstanding amount",
	"Recipient",
	"Blind copy to",
	"Sender of the e-mail",
	"Default outgoing account of the site",
	"Default dunning type of the company",
	"Invoice copy attached",
	"Payment deadline in the letter",
	"{days} days after sending",
	"Interest runs from",
	"the due date",
	"the day after {day}",
	"no interest: this is the first reminder",
	"Yes",
	"No",
	"Subject of the e-mail",
	"Text of the e-mail",
	"Dunning Type to use",
	"Flat sum",
	"Interest rate per year",
	"Interest per day, rounded to the cent",
	"Total without interest",
	"Invoice {invoice}, due {due_date}",
	"Invoice {invoice}, reminder {reminder}",
)


def language_of(code: object) -> str:
	"""German for an invoice in German, English otherwise."""
	return GERMAN if isinstance(code, str) and code.lower().startswith(GERMAN) else ENGLISH


def default_texts(language: str, level: int) -> tuple[str, str]:
	"""The default subject and message of a level in a language."""
	key = (language, min(max(level, 1), LAST_LEVEL))
	return SUBJECTS[key], MESSAGES[key]


class _Kept(dict):
	def __missing__(self, key: str) -> str:
		return "{" + key + "}"


def render(text: str, values: Mapping[str, object]) -> str:
	"""A text with its placeholders filled; a placeholder without a value stays as it is."""
	return text.format_map(_Kept({key: str(value) for key, value in values.items()}))


def amount_text(amount: Decimal, currency: str, language: str) -> str:
	"""An amount as the letter writes it: with a decimal comma in German, with its currency."""
	if language == GERMAN:
		return f"{number_text(amount, decimal=',', group='.')} {currency}"
	return f"{number_text(amount)} {currency}"


def date_text(day: date, language: str) -> str:
	"""A date as the letter writes it."""
	return day.strftime("%d.%m.%Y") if language == GERMAN else day.isoformat()


def _number(value: object, default: int | None) -> int | None:
	if isinstance(value, bool) or not isinstance(value, int | Decimal):
		return default
	number = int(value)
	return number if number >= 0 and number == value else default


def _names(value: object) -> list[str]:
	if isinstance(value, str) or not isinstance(value, list | tuple):
		return []
	return [item for item in value if isinstance(item, str) and item]


def _text(value: object) -> str:
	return value.strip() if isinstance(value, str) else ""


def _count(value: object) -> bool:
	return isinstance(value, int) and not isinstance(value, bool)


def _amount(value: object) -> Decimal:
	return value if isinstance(value, Decimal) and value.is_finite() else Decimal(0)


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


def addresses(value: object) -> list[str]:
	"""The addresses of a text separated by commas or semicolons."""
	return [item.strip() for item in _text(value).replace(";", ",").split(",") if item.strip()]


def _rows(value: object) -> list[str]:
	try:
		rows = json.loads(value) if isinstance(value, str) else None
	except ValueError:
		return []
	return [item for item in rows if isinstance(item, str)] if isinstance(rows, list) else []


def expected_charges(facts: Mapping[str, object], dunning_type: str) -> dict[str, object]:
	"""The charges the Dunning is expected to claim: the flat sum as `charges.flat_sum` decides it, the yearly rate,
	whether the type claims anything at all, and the last day without interest (None for a first reminder, which
	carries none)."""
	kind = keys.read_types(facts.get(keys.DUNNING_TYPES)).get(dunning_type)
	fee, rate = (kind.fee, kind.rate) if kind else (Decimal(0), Decimal(0))
	return {
		"flat_sum": charges.flat_sum(
			fee,
			_amount(facts.get(keys.FLAT_SUM_CLAIMED)),
			_amount(facts.get(keys.FLAT_SUM_PAID)),
			_amount(facts.get(keys.FLAT_SUM_OTHER_ROWS)),
		),
		"rate": rate,
		"charges_claimed": kind is not None and (fee > 0 or rate > 0),
		"type_known": kind is not None,
	}


def build(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The preview of the reminder of a case."""
	level = facts.get(keys.LEVEL)
	level = (level + 1) if _count(level) else None
	language = language_of(facts.get(keys.LANGUAGE))
	subject, message = default_texts(language, level or 1)
	rule = parameters.get("rule")
	modes = facts.get(keys.MODES)
	bank_days = _number(parameters.get("bank_days"), DEFAULT_BANK_DAYS)
	payment_days = _number(parameters.get("payment_days"), DEFAULT_PAYMENT_DAYS)
	most = _number(parameters.get("max_automatic_days"), None)
	age, overdue = facts.get(keys.BANK_AGE), facts.get(keys.DAYS_OVERDUE)
	dunning_type = _text(parameters.get("dunning_type")) or facts.get(keys.DEFAULT_TYPE) or ""
	expected = expected_charges(facts, dunning_type)
	from_due_date = parameters.get("interest_from_due_date") is True
	first = facts.get(keys.FIRST_REMINDER_DATE)
	outstanding = facts.get(keys.OUTSTANDING)
	preview = {
		"invoice": facts.get(keys.INVOICE),
		"rows": _rows(facts.get(keys.ROWS)),
		"customer": facts.get(keys.CUSTOMER),
		"customer_name": facts.get(keys.CUSTOMER_NAME) or facts.get(keys.CUSTOMER),
		"customer_type": facts.get(keys.CUSTOMER_TYPE) or "",
		"customer_disabled": facts.get(keys.CUSTOMER_DISABLED),
		"reminder": facts.get(keys.LAST_REMINDER),
		"level": level,
		"invoice_state": facts.get(keys.STATE),
		"outstanding": outstanding,
		"currency": facts.get(keys.CURRENCY),
		"due_date": facts.get(keys.DUE_DATE),
		"first_reminder_date": first,
		"later_reminder": facts.get(keys.LATER_REMINDER),
		"recipient": facts.get(keys.RECIPIENT) or "",
		"bcc": addresses(parameters.get("bcc")),
		"sender": _text(parameters.get("email_account")),
		"dunning_type": dunning_type,
		"attach_invoice": parameters.get("attach_invoice") is True,
		"payment_days": payment_days,
		"interest_from_due_date": from_due_date,
		"language": language,
		"subject": _text(parameters.get("subject")) or subject,
		"message": _text(parameters.get("message")).replace("\\n", "\n") or message,
		"company": rule.get("company") if isinstance(rule, Mapping) else None,
		"bank_data_date": facts.get(keys.BANK_DATE),
		"bank_days": bank_days,
		"bank_data_fresh": _count(age) and age <= bank_days,  # type: ignore[operator]
		"possible_payments": credits_shown(
			keys.read_credits(facts.get(keys.POSSIBLE_PAYMENT_NAMES)),
			_amount_parameter(parameters.get("ignored_credit"), DEFAULT_IGNORED_CREDIT),
		),
		"modes_of_payment": modes if isinstance(modes, str) else None,
		"collected_modes": _names(parameters.get("collected_modes")),
		"excluded_customers": _names(parameters.get("excluded_customers")),
		"within_automatic_days": most is None or (_count(overdue) and overdue <= most),  # type: ignore[operator]
		"flat_sum": expected["flat_sum"],
		"interest_rate": expected["rate"],
		"interest_start": None if from_due_date or level == 1 else first,
		"charges_claimed": expected["charges_claimed"],
	}
	preview["subject_shown"], preview["message_shown"] = shown_texts(preview)
	return preview


def _total(preview: Mapping[str, object]) -> Decimal | None:
	outstanding = preview.get("outstanding")
	return outstanding + _amount(preview.get("flat_sum")) if isinstance(outstanding, Decimal) else None


def shown_texts(preview: Mapping[str, object]) -> tuple[str, str]:
	"""The subject and the message as they read with what is known before sending: the deadline as so many days
	after sending, and the total with the interest named where the Dunning carries some."""
	language = preview.get("language") if preview.get("language") in (GERMAN, ENGLISH) else ENGLISH
	currency = preview.get("currency") if isinstance(preview.get("currency"), str) else ""
	outstanding, total, due = preview.get("outstanding"), _total(preview), preview.get("due_date")
	values: dict[str, object] = {
		"customer": preview.get("customer_name") or "",
		"invoice": preview.get("invoice") or "",
		"level": preview.get("level") or "",
		"company": preview.get("company") or "",
		"deadline": SENDING_DEADLINE[language].format(days=preview.get("payment_days")),  # type: ignore[index]
	}
	if isinstance(due, date):
		values["due_date"] = date_text(due, language)  # type: ignore[arg-type]
	if isinstance(outstanding, Decimal):
		values["outstanding"] = amount_text(outstanding, currency, language)  # type: ignore[arg-type]
	if total is not None:
		amount = amount_text(total, currency, language)  # type: ignore[arg-type]
		carries = preview.get("interest_rate") and preview.get("interest_start") is not None
		values["total"] = PLUS_INTEREST[language].format(amount=amount) if carries else amount  # type: ignore[index]
	subject, message = _text(preview.get("subject")), _text(preview.get("message"))
	return render(subject, values), render(message, values)


def _interest_start(preview: Mapping[str, object]) -> object:
	if preview.get("interest_from_due_date"):
		return Term("the due date")
	start = preview.get("interest_start")
	if isinstance(start, date):
		return Sentence("the day after {day}", {"day": start})
	return Term("no interest: this is the first reminder")


def _per_day(preview: Mapping[str, object]) -> Decimal | None:
	outstanding, rate = preview.get("outstanding"), preview.get("interest_rate")
	if not isinstance(outstanding, Decimal) or not isinstance(rate, Decimal):
		return None
	return (outstanding * rate / 100 / 365).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _money(amount: object, currency: object) -> object:
	if not isinstance(amount, Decimal):
		return ""
	return Money(amount, currency if isinstance(currency, str) else None)


def describe(preview: Mapping[str, object]) -> ProposalView:
	"""The reminder as a person reads it in the review queue: what is sent to whom, from whom, with what, and what the
	customer will be asked for."""
	invoice = preview.get("invoice") or ""
	currency = preview.get("currency")
	rows = [
		Row("Customer to remind", Reference(preview["customer"], (("Customer", "name"),), titled=True))
		if preview.get("customer")
		else Row("Customer to remind", ""),
		Row("Outstanding amount", _money(preview.get("outstanding"), currency)),
		Row("Flat sum", _money(preview.get("flat_sum"), currency)),
		Row("Interest runs from", _interest_start(preview)),
		Row("Interest rate per year", preview.get("interest_rate") or Decimal(0)),
		Row("Interest per day, rounded to the cent", _money(_per_day(preview), currency)),
		Row("Total without interest", _money(_total(preview), currency)),
		Row("Recipient", preview.get("recipient") or ""),
		Row("Blind copy to", ", ".join(preview.get("bcc") or ())),
		Row("Sender of the e-mail", preview.get("sender") or Term("Default outgoing account of the site")),
		Row(
			"Dunning Type to use", preview.get("dunning_type") or Term("Default dunning type of the company")
		),
		Row("Invoice copy attached", Term("Yes" if preview.get("attach_invoice") else "No")),
		Row(
			"Payment deadline in the letter",
			Sentence("{days} days after sending", {"days": preview.get("payment_days")}),
		),
		Row("Subject of the e-mail", preview.get("subject_shown") or ""),
		Row("Text of the e-mail", preview.get("message_shown") or ""),
	]
	return ProposalView(
		Sentence(
			"Send reminder level {level} for {invoice} to {recipient}",
			{
				"level": preview.get("level"),
				"invoice": Link("Sales Invoice", invoice) if invoice else "",
				"recipient": preview.get("recipient") or "",
			},
		),
		VoucherView(
			Term("Payment reminder to send"), tuple(rows), remark=preview.get("subject_shown") or None
		),
		(Sentence(NOT_RECALLED), Sentence(INTEREST_NOTE)),
		why_states=("info", "info"),
	)


def describe_case(facts: Mapping[str, object]) -> DocumentView:
	"""The case as a person reads it in the form and the list of decisions: the invoice it belongs to, with the due
	date of its rows or the reminder it follows up, and the facts the rules read."""
	invoice = facts.get(keys.INVOICE)
	link = Link("Sales Invoice", invoice) if isinstance(invoice, str) and invoice else ""
	reminder = facts.get(keys.LAST_REMINDER)
	headline = (
		Sentence(
			"Invoice {invoice}, reminder {reminder}", {"invoice": link, "reminder": Link("Dunning", reminder)}
		)
		if isinstance(reminder, str) and reminder
		else Sentence(
			"Invoice {invoice}, due {due_date}", {"invoice": link, "due_date": facts.get(keys.DUE_DATE)}
		)
	)
	labels = {fact.key: fact.label for fact in keys.FACTS}
	shown = (
		keys.CUSTOMER_NAME,
		keys.STATE,
		keys.OUTSTANDING,
		keys.DAYS_OVERDUE,
		keys.LEVEL,
		keys.DAYS_SINCE_REMINDER,
		keys.RECIPIENT,
	)
	return DocumentView(
		headline,
		tuple(Row(labels[key], facts[key]) for key in shown if key in facts),
		tuple(labels[key] for key in shown if key not in facts),
		Summary(
			day=facts.get(keys.DUE_DATE),
			amount=facts.get(keys.OUTSTANDING),
			party=facts.get(keys.CUSTOMER_NAME),
		),
	)
