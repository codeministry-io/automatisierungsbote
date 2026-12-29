"""The checks of the receivables pack, without Frappe: what must pass before a reminder goes out without a person,
each with a reason a person can act on. A check reads the preview (`plans.build`); one whose input is missing fails.

A check that **refuses the reminder** fails also a person's confirmation, because no sound reminder can be sent: the
invoice is no longer open, a later reminder of it exists already, there is no address to send to, or a first reminder
would claim charges. A check that **only bars automation** (`confirmation_only`) turns a certain result into a proposal
and says why, and a person who confirms the proposal sends it despite it: the bank data are not fresh, a credit nobody
assigned could be this invoice's payment, the company collects the invoice itself, the customer is never reminded
automatically or is disabled, charges would be claimed from a consumer, or the case is overdue for longer than the rule
sends on its own.

What can change between the evaluation and the sending, the outstanding amount and the level, the action checks
again when it sends (`site.execute`). The codes of the reasons are part of the public contract."""

import json
from collections.abc import Callable, Mapping
from decimal import Decimal

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.registry import Check
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.receivables import facts as keys
from automatisierungsbote.packs.receivables.plans import SEND_REMINDER

INVOICE_OPEN = "receivables.invoice_open"
LATEST = "receivables.latest_reminder"
RECIPIENT = "receivables.recipient_known"
BANK_FRESH = "receivables.bank_data_fresh"
NO_PAYMENT = "receivables.no_unassigned_payment"
NOT_COLLECTED = "receivables.not_collected_by_company"
NOT_EXCLUDED = "receivables.customer_not_excluded"
ENABLED = "receivables.customer_enabled"
FIRST_PLAIN = "receivables.first_reminder_without_charges"
CONSUMER = "receivables.no_charges_for_consumers"
RECENT = "receivables.within_automatic_days"

TITLES = {
	INVOICE_OPEN: "The invoice is submitted, open and no return",
	LATEST: "No later reminder of the invoice exists",
	RECIPIENT: "The contact of the invoice has an e-mail address",
	BANK_FRESH: "The bank data of every account are fresh",
	NO_PAYMENT: "No unassigned credit could be the invoice's payment",
	NOT_COLLECTED: "The company does not collect the invoice itself",
	NOT_EXCLUDED: "The customer may be reminded automatically",
	ENABLED: "The customer is enabled",
	FIRST_PLAIN: "A first reminder claims no charges",
	CONSUMER: "No flat sum or business rate from a consumer",
	RECENT: "Overdue for no longer than the rule sends on its own",
}
"""The English titles of the checks, which the user interface translates."""

SENTENCES = {
	"invoice_open": "The invoice is open with {detail} outstanding.",
	"invoice_not_open": "The invoice is not open ({detail}), so no reminder is sent.",
	"latest_reminder": "No later reminder of the invoice exists.",
	"later_reminder_exists": "A later reminder of the invoice exists already; this one is not followed up.",
	"recipient_known": "The reminder goes to {detail}.",
	"recipient_missing": "The invoice names no contact e-mail address. Enter it on the invoice, then evaluate it again.",
	"bank_data_fresh": "Every bank account of the company has a bank row from {detail} or later.",
	"bank_data_stale": "The bank data of a bank account of the company are older than allowed (its newest row: {detail}). Import the bank data of every account before reminders go out automatically.",
	"no_unassigned_payment": "No credit nobody assigned could be the invoice's payment.",
	"unassigned_payment": "A credit nobody assigned could be the invoice's payment: {detail}. Assign it first, or confirm that it is not.",
	"not_collected_by_company": "The company does not collect the invoice itself.",
	"collected_by_company": "The company collects the invoice itself ({detail}), so no reminder goes out automatically.",
	"customer_not_excluded": "The customer may be reminded automatically.",
	"customer_excluded": "The customer {detail} is never reminded automatically.",
	"customer_enabled": "The customer is enabled.",
	"customer_disabled": "The customer is disabled; a person decides whether the reminder goes out.",
	"first_reminder_without_charges": "The first reminder claims no flat sum and no interest.",
	"first_reminder_with_charges": "The Dunning Type {detail} claims a flat sum or interest, which a first reminder may not. Choose a type without charges for the first level.",
	"no_charges_for_consumers": "No flat sum or business rate is claimed from a consumer.",
	"charges_for_consumer": "The customer is an individual, and the Dunning Type {detail} claims a flat sum or interest, which apply to businesses only. Confirm only where the customer is no consumer.",
	"within_automatic_days": "The case is overdue for no longer than the rule sends on its own.",
	"overdue_too_long": "The case is overdue for longer than the rule sends on its own; a person decides.",
	"input_missing": "The check cannot judge the case: {detail} is not known.",
}
"""The sentences of the reasons, English source texts with the detail as `{detail}`."""

TEXTS = (*TITLES.values(), *SENTENCES.values())
"""Every English text of the checks, which the user interface translates."""


def explain(code: str, detail: str) -> Sentence | None:
	"""The sentence of the reason of a check result of the pack."""
	text = SENTENCES.get(code)
	return Sentence(text, {"detail": detail}) if text else None


def _result(name: str, ok: bool, passed: str, failed: str, detail: object = "") -> CheckResult:
	return CheckResult(name, ok, Reason(passed if ok else failed, "" if detail is None else str(detail)))


def _missing(name: str, field: str) -> CheckResult:
	return CheckResult(name, False, Reason("input_missing", field))


def invoice_open(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes for a submitted invoice that is no return, not written off and has an amount outstanding."""
	state, outstanding = preview.get("invoice_state"), preview.get("outstanding")
	if not isinstance(state, str) or not isinstance(outstanding, Decimal):
		return _missing(INVOICE_OPEN, "invoice_state" if not isinstance(state, str) else "outstanding")
	ok = state == keys.OPEN and outstanding > 0
	return _result(INVOICE_OPEN, ok, "invoice_open", "invoice_not_open", outstanding if ok else state)


def latest_reminder(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when no reminder of the invoice was sent after the one this case follows up."""
	later = preview.get("later_reminder")
	if not isinstance(later, bool):
		return _missing(LATEST, "later_reminder")
	return _result(LATEST, not later, "latest_reminder", "later_reminder_exists")


def recipient_known(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the invoice names a contact e-mail address."""
	recipient = preview.get("recipient")
	ok = isinstance(recipient, str) and "@" in recipient.strip("@")
	return _result(RECIPIENT, ok, "recipient_known", "recipient_missing", recipient if ok else "")


def bank_data_fresh(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the newest bank row of the company is no older than the rule allows."""
	return _result(
		BANK_FRESH,
		preview.get("bank_data_fresh") is True,
		"bank_data_fresh",
		"bank_data_stale",
		preview.get("bank_data_date") or "-",
	)


def no_unassigned_payment(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when no credit nobody assigned could be the invoice's payment: a bank row of the customer, of the
	outstanding amount or naming the invoice, or a payment, a credit note or a journal entry of the customer whose
	credit is not allocated to an invoice."""
	found = preview.get("possible_payments")
	if not isinstance(found, str):
		return _missing(NO_PAYMENT, "possible_payments")
	return _result(NO_PAYMENT, not found, "no_unassigned_payment", "unassigned_payment", found)


def not_collected_by_company(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when no mode of payment of the invoice's payment schedule is one the company collects itself."""
	text, collected = preview.get("modes_of_payment"), preview.get("collected_modes")
	try:
		modes = json.loads(text) if isinstance(text, str) else None
	except ValueError:
		modes = None
	if not isinstance(modes, list) or not isinstance(collected, list | tuple):
		return _missing(NOT_COLLECTED, "modes_of_payment")
	both = sorted(set(modes) & set(collected))
	return _result(
		NOT_COLLECTED, not both, "not_collected_by_company", "collected_by_company", ", ".join(both)
	)


def customer_not_excluded(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the customer is not one the rule never reminds automatically."""
	customer, excluded = preview.get("customer"), preview.get("excluded_customers")
	if not isinstance(customer, str) or not isinstance(excluded, list | tuple):
		return _missing(NOT_EXCLUDED, "customer")
	ok = customer not in excluded
	return _result(NOT_EXCLUDED, ok, "customer_not_excluded", "customer_excluded", "" if ok else customer)


def customer_enabled(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the customer is not disabled."""
	disabled = preview.get("customer_disabled")
	if not isinstance(disabled, bool):
		return _missing(ENABLED, "customer_disabled")
	return _result(ENABLED, not disabled, "customer_enabled", "customer_disabled")


def first_reminder_without_charges(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes unless a first reminder would use a Dunning Type with a flat sum or an interest rate."""
	claimed = preview.get("charges_claimed")
	if not isinstance(claimed, bool):
		return _missing(FIRST_PLAIN, "charges_claimed")
	ok = not (claimed and preview.get("level") == 1)
	return _result(
		FIRST_PLAIN,
		ok,
		"first_reminder_without_charges",
		"first_reminder_with_charges",
		preview.get("dunning_type"),
	)


def no_charges_for_consumers(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes unless the customer is an individual and the Dunning Type claims a flat sum or an interest rate: the flat
	sum and the business rate apply only towards a debtor who is no consumer."""
	claimed = preview.get("charges_claimed")
	if not isinstance(claimed, bool):
		return _missing(CONSUMER, "charges_claimed")
	ok = not (claimed and preview.get("customer_type") == keys.INDIVIDUAL)
	return _result(
		CONSUMER, ok, "no_charges_for_consumers", "charges_for_consumer", preview.get("dunning_type")
	)


def within_automatic_days(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the case is overdue for no longer than the rule's limit for sending on its own."""
	return _result(
		RECENT, preview.get("within_automatic_days") is True, "within_automatic_days", "overdue_too_long"
	)


type Evaluate = Callable[[Mapping[str, object], Mapping[str, object]], CheckResult]
CHECKS: tuple[tuple[str, Evaluate, bool], ...] = (
	(INVOICE_OPEN, invoice_open, False),
	(LATEST, latest_reminder, False),
	(RECIPIENT, recipient_known, False),
	(FIRST_PLAIN, first_reminder_without_charges, False),
	(BANK_FRESH, bank_data_fresh, True),
	(NO_PAYMENT, no_unassigned_payment, True),
	(NOT_COLLECTED, not_collected_by_company, True),
	(NOT_EXCLUDED, customer_not_excluded, True),
	(ENABLED, customer_enabled, True),
	(CONSUMER, no_charges_for_consumers, True),
	(RECENT, within_automatic_days, True),
)
"""Every check: its name, its function and whether it only bars automation."""


def declarations() -> tuple[Check, ...]:
	"""The checks as the registry declares them, each for the action of the pack."""
	return tuple(
		Check(name, evaluate, (SEND_REMINDER,), title=TITLES[name], explain=explain, confirmation_only=only)
		for name, evaluate, only in CHECKS
	)
