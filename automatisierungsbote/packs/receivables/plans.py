"""The action of the receivables pack, without Frappe: the reminder that is sent for an overdue invoice, its
parameters, its preview, its texts and how a person reads it.

`build(facts, parameters)` returns the preview: the invoice and the level of the reminder, the recipient, the copy, the
sender, the Dunning Type, whether a copy of the invoice is attached, the payment deadline in days, from when interest
runs, the subject and the message (the rule's own texts, or the defaults of the level in the language of the invoice),
and what the checks read. Nothing in it changes from one day to the next while the case stays the same, so a waiting
proposal is not recorded again every day: the deadline is a number of days, which the site turns into a date when it
sends, and the bank data are fresh or not.

The texts take placeholders: `{customer}`, `{invoice}`, `{due_date}`, `{outstanding}`, `{total}`, `{deadline}`,
`{level}` and `{company}`; `render` fills them, and leaves a placeholder it does not know as it is."""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.display import (
	Link,
	Money,
	ProposalView,
	Reference,
	Row,
	Sentence,
	Term,
	VoucherView,
	number_text,
)
from automatisierungsbote.core.registry import RULE_COMPANY, LinkFilter, Parameter, ParameterType
from automatisierungsbote.packs.receivables import facts as keys

SEND_REMINDER = "receivables.send_reminder"
TITLE = "Send a payment reminder"
SUMMARY = (
	"Makes the Dunning of the invoice with ERPNext, which counts its level and takes the fee and the interest rate "
	"from the Dunning Type, submits it and sends it by e-mail to the contact of the invoice with the Dunning as PDF."
)
DEFAULT_PAYMENT_DAYS = 14
DEFAULT_BANK_DAYS = 3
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
TEXTS = (
	TITLE,
	SUMMARY,
	NOT_RECALLED,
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
	"the day after the first reminder",
	"Yes",
	"No",
	"Text of the e-mail",
	"Dunning Type to use",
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


def _number(value: object, default: int) -> int:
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


def addresses(value: object) -> list[str]:
	"""The addresses of a text separated by commas or semicolons."""
	return [item.strip() for item in _text(value).replace(";", ",").split(",") if item.strip()]


def build(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The preview of the reminder of a case."""
	level = facts.get(keys.LEVEL)
	level = (level + 1) if isinstance(level, int) and not isinstance(level, bool) else None
	language = language_of(facts.get(keys.LANGUAGE))
	subject, message = default_texts(language, level or 1)
	rule = parameters.get("rule")
	modes = facts.get(keys.MODES)
	bank_days = _number(parameters.get("bank_days"), DEFAULT_BANK_DAYS)
	age = facts.get(keys.BANK_AGE)
	return {
		"invoice": facts.get(keys.INVOICE),
		"customer": facts.get(keys.CUSTOMER),
		"reminder": facts.get(keys.LAST_REMINDER),
		"level": level,
		"invoice_state": facts.get(keys.STATE),
		"outstanding": facts.get(keys.OUTSTANDING),
		"currency": facts.get(keys.CURRENCY),
		"due_date": facts.get(keys.DUE_DATE),
		"first_reminder_date": facts.get(keys.FIRST_REMINDER_DATE),
		"later_reminder": facts.get(keys.LATER_REMINDER),
		"recipient": facts.get(keys.RECIPIENT) or "",
		"bcc": addresses(parameters.get("bcc")),
		"sender": _text(parameters.get("email_account")),
		"dunning_type": _text(parameters.get("dunning_type")) or facts.get(keys.DEFAULT_TYPE) or "",
		"attach_invoice": parameters.get("attach_invoice") is True,
		"payment_days": _number(parameters.get("payment_days"), DEFAULT_PAYMENT_DAYS),
		"interest_from_due_date": parameters.get("interest_from_due_date") is True,
		"language": language,
		"subject": _text(parameters.get("subject")) or subject,
		"message": _text(parameters.get("message")).replace("\\n", "\n") or message,
		"company": rule.get("company") if isinstance(rule, Mapping) else None,
		"bank_data_date": facts.get(keys.BANK_DATE),
		"bank_days": bank_days,
		"bank_data_fresh": isinstance(age, int) and not isinstance(age, bool) and age <= bank_days,
		"possible_payments": facts.get(keys.POSSIBLE_PAYMENT_NAMES) or "",
		"modes_of_payment": modes if isinstance(modes, str) else None,
		"collected_modes": _names(parameters.get("collected_modes")),
		"excluded_customers": _names(parameters.get("excluded_customers")),
	}


def describe(preview: Mapping[str, object]) -> ProposalView:
	"""The reminder as a person reads it in the review queue: what is sent to whom, from whom, with what."""
	invoice = preview.get("invoice") or ""
	outstanding = preview.get("outstanding")
	currency = preview.get("currency")
	rows = [
		Row("Customer to remind", Reference(preview["customer"], (("Customer", "name"),), titled=True))
		if preview.get("customer")
		else Row("Customer to remind", ""),
		Row(
			"Outstanding amount",
			Money(outstanding, currency if isinstance(currency, str) else None)
			if isinstance(outstanding, Decimal)
			else "",
		),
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
		Row(
			"Interest runs from",
			Term(
				"the due date"
				if preview.get("interest_from_due_date")
				else "the day after the first reminder"
			),
		),
		Row("Text of the e-mail", preview.get("message") or ""),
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
		VoucherView(Term("Payment reminder to send"), tuple(rows), remark=preview.get("subject") or None),
		(Sentence(NOT_RECALLED),),
		why_states=("info",),
	)
