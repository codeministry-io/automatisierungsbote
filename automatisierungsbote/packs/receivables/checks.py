"""The checks of the receivables pack, without Frappe: what must pass before a Dunning is made and handed to dispatch
without a person, each with a reason a person can act on. A check reads the preview (`plans.build`); one whose input
is missing fails.

Three checks **refuse the Dunning**, also a person's confirmation, because what the decision would do cannot be done:
Forderungsbote, which owns the claim, would not make the Dunning (it is not installed, refuses the case, or cannot
compute its interest), the level cannot be handed to dispatch (Versandbote is not installed, the level has no action,
an action names no dispatch rule, or Versandbote's check of a rule refuses it), or there is no address to send to. So
neither a shadow decision nor the hit-rate gate counts a Dunning that would not be made and sent.

The other checks **only bar automation** (`confirmation_only`): they turn a certain result into a proposal and say why,
and a person who confirms the proposal executes it despite them. An action of the level marked "By Confirmation" is one
of them, so such a level is never executed by a rule on its own, whatever the mode of the rule. The others: the bank
data are not fresh, a credit nobody assigned could be this invoice's payment, a row is collected by SEPA direct
debit, the customer is never dunned automatically or is disabled, or the case is overdue for longer than the rule
sends on its own.

What can change between the decision and the execution, the outstanding amount and the level reached, the action
hands to Forderungsbote when it makes the Dunning (`site.execute`), which refuses a case that changed. The codes of
the reasons are part of the public contract."""

from collections.abc import Callable, Mapping

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.registry import Check
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.receivables import facts as keys
from automatisierungsbote.packs.receivables.plans import SEND_REMINDER

POSSIBLE = "receivables.dunning_possible"
DISPATCH = "receivables.dispatch_ready"
RECIPIENT = "receivables.recipient_known"
AUTOMATIC = "receivables.sent_automatically"
BANK_FRESH = "receivables.bank_data_fresh"
NO_PAYMENT = "receivables.no_unassigned_payment"
NOT_COLLECTED = "receivables.not_collected_by_company"
NOT_EXCLUDED = "receivables.customer_not_excluded"
ENABLED = "receivables.customer_enabled"
RECENT = "receivables.within_automatic_days"

TITLES = {
	POSSIBLE: "Forderungsbote would make the Dunning",
	DISPATCH: "Versandbote can send every action of the level",
	RECIPIENT: "The contact of the invoice has an e-mail address",
	AUTOMATIC: "Every action of the level runs automatically",
	BANK_FRESH: "The bank data of every account are fresh",
	NO_PAYMENT: "No unassigned credit could be the invoice's payment",
	NOT_COLLECTED: "No row of the case is collected by SEPA direct debit",
	NOT_EXCLUDED: "The customer may be dunned automatically",
	ENABLED: "The customer is enabled",
	RECENT: "Overdue for no longer than the rule sends on its own",
}
"""The English titles of the checks, which the user interface translates."""

SENTENCES = {
	"dunning_possible": "Forderungsbote would make the Dunning with a total of {detail}.",
	"forderungsbote_missing": "Forderungsbote is not installed, so nothing is known of the claim and no Dunning is made.",
	"dunning_refused": "Forderungsbote would not make the Dunning ({detail}).",
	"interest_unknown": "Forderungsbote cannot compute the interest: {detail}",
	"dispatch_ready": "Versandbote sends the Dunning by the rules {detail}.",
	"versandbote_missing": "Versandbote is not installed, so the Dunning cannot be sent.",
	"no_action": "The level has no action, so nothing would be sent. Add an action to the Dunning Type.",
	"no_dispatch_rule": "The action {detail} of the level names no dispatch rule of Versandbote.",
	"dispatch_refused": "Versandbote would not send by a rule of the level ({detail}).",
	"recipient_known": "The Dunning goes to {detail}.",
	"recipient_missing": "The invoice names no contact e-mail address. Enter it on the invoice, then evaluate it again.",
	"actions_automatic": "Every action of the level runs automatically.",
	"action_by_confirmation": "The level wants a person to confirm {detail}, so the Dunning is only proposed.",
	"bank_data_fresh": "Every bank account of the company has a bank row from {detail} or later.",
	"bank_data_stale": "The bank data of a bank account of the company are older than allowed (its newest row: {detail}). Import the bank data of every account before Dunnings go out automatically.",
	"no_unassigned_payment": "No credit nobody assigned could be the invoice's payment.",
	"unassigned_payment": "A credit nobody assigned could be the invoice's payment: {detail}. Assign it first, or confirm that it is not.",
	"not_collected_by_company": "No row of the case is collected by SEPA direct debit.",
	"collected_by_company": "A row of the case is collected by SEPA direct debit, so no Dunning goes out automatically.",
	"customer_not_excluded": "The customer may be dunned automatically.",
	"customer_excluded": "The customer {detail} is never dunned automatically.",
	"customer_enabled": "The customer is enabled.",
	"customer_disabled": "The customer is disabled; a person decides whether the Dunning goes out.",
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


def _actions(preview: Mapping[str, object]) -> list[Mapping[str, object]] | None:
	found = preview.get("actions")
	if not isinstance(found, list | tuple) or not all(isinstance(item, Mapping) for item in found):
		return None
	return list(found)


def _label(action: Mapping[str, object]) -> str:
	return str(action.get("action") or "")


def dunning_possible(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when Forderungsbote is installed, would make the Dunning of the case and can compute its interest."""
	if preview.get("claims_app") is not True:
		return CheckResult(POSSIBLE, False, Reason("forderungsbote_missing"))
	refusal = preview.get("refusal")
	if isinstance(refusal, str) and refusal:
		return CheckResult(POSSIBLE, False, Reason("dunning_refused", refusal))
	problem = preview.get("interest_problem")
	if isinstance(problem, str) and problem:
		return CheckResult(POSSIBLE, False, Reason("interest_unknown", problem))
	total = preview.get("grand_total")
	if total is None:
		return _missing(POSSIBLE, "grand_total")
	return CheckResult(POSSIBLE, True, Reason("dunning_possible", str(total)))


def dispatch_ready(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when Versandbote is installed, the level has actions, each names a dispatch rule and Versandbote's check,
	where it offers one, accepts each rule."""
	actions = _actions(preview)
	if actions is None:
		return _missing(DISPATCH, "actions")
	if not actions:
		return CheckResult(DISPATCH, False, Reason("no_action"))
	if preview.get("dispatch_app") is not True:
		return CheckResult(DISPATCH, False, Reason("versandbote_missing"))
	unnamed = [_label(action) for action in actions if not action.get("dispatch_rule")]
	if unnamed:
		return CheckResult(DISPATCH, False, Reason("no_dispatch_rule", ", ".join(unnamed)))
	refusals = preview.get("dispatch_refusals")
	refused = (
		sorted(f"{rule}: {code}" for rule, code in (refusals or {}).items())
		if isinstance(refusals, Mapping)
		else []
	)
	if refused:
		return CheckResult(DISPATCH, False, Reason("dispatch_refused", ", ".join(refused)))
	rules = ", ".join(str(action["dispatch_rule"]) for action in actions)
	return CheckResult(DISPATCH, True, Reason("dispatch_ready", rules))


def recipient_known(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the invoice names a contact e-mail address."""
	recipient = preview.get("recipient")
	ok = isinstance(recipient, str) and "@" in recipient.strip("@")
	return _result(RECIPIENT, ok, "recipient_known", "recipient_missing", recipient if ok else "")


def sent_automatically(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when every action of the level runs automatically; an action marked "By Confirmation", or one that says
	nothing, waits for a person."""
	actions = _actions(preview)
	if actions is None:
		return _missing(AUTOMATIC, "actions")
	waiting = [_label(action) for action in actions if action.get("execution") != keys.AUTOMATIC]
	return _result(AUTOMATIC, not waiting, "actions_automatic", "action_by_confirmation", ", ".join(waiting))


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
	"""Passes when Forderungsbote says no row of the case is collected by SEPA direct debit."""
	collected = preview.get("direct_debit")
	if not isinstance(collected, bool):
		return _missing(NOT_COLLECTED, "direct_debit")
	return _result(NOT_COLLECTED, not collected, "not_collected_by_company", "collected_by_company")


def customer_not_excluded(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the customer is not one the rule never dunns automatically."""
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


def within_automatic_days(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the case is overdue for no longer than the rule's limit for sending on its own."""
	return _result(
		RECENT, preview.get("within_automatic_days") is True, "within_automatic_days", "overdue_too_long"
	)


type Evaluate = Callable[[Mapping[str, object], Mapping[str, object]], CheckResult]
CHECKS: tuple[tuple[str, Evaluate, bool], ...] = (
	(POSSIBLE, dunning_possible, False),
	(DISPATCH, dispatch_ready, False),
	(RECIPIENT, recipient_known, False),
	(AUTOMATIC, sent_automatically, True),
	(BANK_FRESH, bank_data_fresh, True),
	(NO_PAYMENT, no_unassigned_payment, True),
	(NOT_COLLECTED, not_collected_by_company, True),
	(NOT_EXCLUDED, customer_not_excluded, True),
	(ENABLED, customer_enabled, True),
	(RECENT, within_automatic_days, True),
)
"""Every check: its name, its function and whether it only bars automation."""


def declarations() -> tuple[Check, ...]:
	"""The checks as the registry declares them, each for the action of the pack."""
	return tuple(
		Check(name, evaluate, (SEND_REMINDER,), title=TITLES[name], explain=explain, confirmation_only=only)
		for name, evaluate, only in CHECKS
	)
