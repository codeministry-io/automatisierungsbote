"""The checks of the receivables pack, without Frappe: what must pass before a Dunning is made and handed to dispatch
without a person, each with a reason a person can act on. A check reads the preview (`plans.build`); one whose input
is missing fails.

Two checks **refuse the Dunning**, also a person's confirmation, because what the decision would do cannot be done:
Forderungsbote, the app that owns the claim, would not make the Dunning (it is not installed or speaks another
interface, refuses the case, or cannot compute its interest), or the level cannot be handed to dispatch (Versandbote
is not installed or speaks another interface, the level has no action, an action names no dispatch rule, or
Versandbote's check of a rule refuses it). So neither a shadow decision nor the hit-rate gate counts a Dunning that
would not be made and sent. The recipients are the dispatch rule's, which Versandbote checks.

The other checks **only bar automation** (`confirmation_only`): they turn a certain result into a proposal and say why,
and a person who confirms the proposal executes it despite them. An action of the level marked "By Confirmation" is one
of them, so such a level is never executed by a rule on its own, whatever the mode of the rule; so is a latest Dunning
of the case whose dispatches were not all reported sent, so that no letter follows one that never arrived. The others:
the bank data are not fresh, a credit nobody assigned could be this invoice's payment, a row is collected by the
creditor (such as by SEPA direct debit), the customer is never dunned automatically or is disabled, or the case is
overdue for longer than the rule sends on its own.

What can change between the decision and the execution, the outstanding amount and the level reached, the action
hands to Forderungsbote when it makes the Dunning (`site.execute`), which refuses a case that changed. The codes of
the reasons are part of the public contract."""

import re
from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.display import Sentence, Term
from automatisierungsbote.core.registry import Check
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.receivables import facts as keys
from automatisierungsbote.packs.receivables.plans import SEND_REMINDER, computed

POSSIBLE = "receivables.dunning_possible"
DISPATCH = "receivables.dispatch_ready"
AUTOMATIC = "receivables.sent_automatically"
DISPATCHED = "receivables.previous_dunning_dispatched"
HELD = frozenset({"letter_outdated", "letter_incomplete", "draft_edited", "draft_other_date"})
"""Forderungsbote's refusals of a draft Dunning that a person has to look at: its letter text was edited by hand and
no longer follows the claim, lacks a value its level prints, was edited by hand, or the draft is dated another day."""
BANK_FRESH = "receivables.bank_data_fresh"
NO_PAYMENT = "receivables.no_unassigned_payment"
NOT_COLLECTED = "receivables.not_collected_by_company"
NOT_EXCLUDED = "receivables.customer_not_excluded"
ENABLED = "receivables.customer_enabled"
RECENT = "receivables.within_automatic_days"

TITLES = {
	POSSIBLE: "Forderungsbote would make the Dunning",
	DISPATCH: "Versandbote can send every action of the level",
	AUTOMATIC: "Every action of the level runs automatically",
	DISPATCHED: "Every dispatch of the latest Dunning was reported sent",
	BANK_FRESH: "The bank data of every account are fresh",
	NO_PAYMENT: "No unassigned credit could be the invoice's payment",
	NOT_COLLECTED: "No row of the case is collected by the creditor",
	NOT_EXCLUDED: "The customer may be dunned automatically",
	ENABLED: "The customer is enabled",
	RECENT: "Overdue for no longer than the rule sends on its own",
}
"""The English titles of the checks, which the user interface translates."""

SENTENCES = {
	"dunning_possible": "Forderungsbote would make the Dunning of the level {detail}.",
	"forderungsbote_missing": "Forderungsbote is not installed, so nothing is known of the claim and no Dunning is made.",
	"forderungsbote_other_interface": "Forderungsbote is installed but speaks another interface than this app, so no Dunning is made. Install versions of both that fit.",
	"dunning_refused": "Forderungsbote would not make the Dunning ({detail}).",
	"letter_outdated": "The draft Dunning of this case has a letter text edited by hand that no longer follows what it claims. Open the draft, change its words and save it, confirm it with Letter Checked, or replace it with Render Letter Again; then evaluate the case again.",
	"letter_incomplete": "The letter text of the draft Dunning of this case lacks a value its level prints. Open the draft, complete its words or render the letter again, save it, then evaluate the case again.",
	"draft_edited": "The letter text of the draft Dunning of this case was edited by hand. Open the draft, check it and submit it there, or delete it; then evaluate the case again.",
	"draft_other_date": "A draft Dunning of this case is dated another day. Open it and submit or delete it; then evaluate the case again.",
	"interest_unknown": "Forderungsbote cannot compute the interest: {detail}",
	"dispatch_ready": "Versandbote sends the Dunning by the rules {detail}.",
	"versandbote_missing": "Versandbote is not installed, so the Dunning cannot be sent.",
	"versandbote_other_interface": "Versandbote is installed but speaks another interface than this app, so the Dunning cannot be sent. Install versions of both that fit.",
	"no_action": "The level has no action, so nothing would be sent. Add an action to the Dunning Type.",
	"no_dispatch_rule": "The action {detail} of the level names no dispatch rule of Versandbote.",
	"dispatch_refused": "Versandbote would not send by a rule of the level ({detail}).",
	"actions_automatic": "Every action of the level runs automatically.",
	"action_by_confirmation": "The level wants a person to confirm {detail}, so the Dunning is only proposed.",
	"no_previous_dunning": "The case has no earlier Dunning.",
	"previous_sent": "Every dispatch of the latest Dunning {detail} was reported sent.",
	"previous_not_dispatched": "The latest Dunning {detail} was never handed to dispatch; a person decides whether the next letter goes out.",
	"previous_not_sent": "A dispatch of the latest Dunning was not reported sent ({detail}); a person decides whether the next letter goes out.",
	"dispatch_state_unknown": "Versandbote cannot say whether the latest Dunning {detail} was sent, so a person decides whether the next letter goes out.",
	"bank_data_fresh": "Every bank account of the company has a bank row from {detail} or later.",
	"bank_data_stale": "The bank data of a bank account of the company are older than allowed (its newest row: {detail}). Import the bank data of every account before Dunnings go out automatically.",
	"no_unassigned_payment": "No credit nobody assigned could be the invoice's payment.",
	"unassigned_payment": "A credit nobody assigned could be the invoice's payment: {detail}. Assign it first, or confirm that it is not.",
	"not_collected_by_company": "No row of the case is collected by the creditor.",
	"collected_by_company": "A row of the case is collected by the creditor, such as by SEPA direct debit, so no Dunning goes out automatically.",
	"customer_not_excluded": "The customer may be dunned automatically.",
	"customer_excluded": "The customer {detail} is never dunned automatically.",
	"customer_enabled": "The customer is enabled.",
	"customer_disabled": "The customer is disabled; a person decides whether the Dunning goes out.",
	"within_automatic_days": "The case is overdue for no longer than the rule sends on its own.",
	"overdue_too_long": "The case is overdue for longer than the rule sends on its own; a person decides.",
	"input_missing": "The check cannot judge the case: {detail} is not known.",
}
"""The sentences of the reasons, English source texts with the detail as `{detail}`."""


ACTION_CODES = frozenset({"action_by_confirmation", "no_dispatch_rule"})
DATE_CODES = frozenset({"bank_data_fresh", "bank_data_stale"})
DISPATCH_CODES = {
	"rule_sends_by_itself": "the rule sends every Dunning by itself when it is submitted, which would get around the decision of the level",
	"another_rule_sends_by_itself": "another rule for Dunning sends every Dunning by itself when it is submitted",
	"document_unknown": "Versandbote does not find the Dunning",
	"not_permitted": "the acting user may not send the Dunning by the rule",
	"rule_disabled": "the rule is disabled",
	"rule_other_doctype": "the rule sends another kind of document",
	"rule_unknown": "Versandbote has no such rule",
	"condition_error": "the condition of the rule cannot be evaluated",
	"channel_unknown": "the channel of the rule is offered by no app of the site",
	"template_not_html": "the e-mail template of the rule is not in HTML mode",
	"template_other_doctype": "the e-mail template of the rule is meant for another kind of document",
	"document_cancelled": "the Dunning is cancelled",
	"document_draft": "the Dunning is not submitted",
	"rule_does_not_apply": "the condition of the rule does not hold for the Dunning",
	"no_recipient": "the Dunning names no recipient for the rule",
	"recipient_invalid": "a recipient of the rule is no valid address",
	"stored_file_missing": "the file the rule attaches is not stored yet",
	"linked_document_cancelled": "a document the rule attaches is cancelled",
}
"""Versandbote's refusal codes of a rule (`check_rule`), worded; a code not listed is shown as it is."""
STATUSES = ("Waiting", "Queued", "Sent", "Failed", "Unknown", "Not Sent")
"""The states of a dispatch, which the user interface translates."""

TEXTS = (*TITLES.values(), *SENTENCES.values(), *DISPATCH_CODES.values(), *STATUSES)
"""Every English text of the checks, which the user interface translates."""
"""The reasons whose detail is a date, which the user interface formats."""
"""The reasons whose detail names actions of a level, which the user interface translates one by one."""


def explain(code: str, detail: str) -> Sentence | None:
	"""The sentence of the reason of a check result of the pack; the actions a reason names are terms."""
	text = SENTENCES.get(code)
	if not text:
		return None
	if code in ACTION_CODES:
		return Sentence(text, {"detail": [Term(item) for item in detail.split(", ") if item]})
	if code in DATE_CODES:
		return Sentence(text, {"detail": _date(detail)})
	if code == "unassigned_payment":
		return Sentence(text, {"detail": _credits(detail)})
	if code == "dispatch_refused":
		return Sentence(text, {"detail": _pairs(detail, _refusal)})
	if code == "previous_not_sent":
		return Sentence(text, {"detail": _pairs(detail, _state)})
	return Sentence(text, {"detail": detail})


def _refusal(name: str, code: str) -> Sentence:
	return Sentence(
		"{rule}: {why}",
		{"rule": name, "why": Sentence(DISPATCH_CODES[code]) if code in DISPATCH_CODES else code},
	)


def _state(name: str, status: str) -> Sentence:
	return Sentence("{dispatch}: {status}", {"dispatch": name, "status": Term(status)})


def _pairs(detail: str, word: Callable[[str, str], Sentence]) -> object:
	"""The pairs "name: code" a reason names, each worded; the text as it is where it does not read."""
	pairs = [item.rpartition(": ") for item in detail.split(", ")]
	if not all(name and separator and value for name, separator, value in pairs):
		return detail
	return [word(name, value) for name, _separator, value in pairs]


def _date(detail: str) -> object:
	try:
		return date.fromisoformat(detail)
	except ValueError:
		return detail


CREDIT = re.compile(r"(\S+) \((-?\d+(?:\.\d+)?), (\d{4}-\d{2}-\d{2})\)")


def _credits(detail: str) -> object:
	"""The credits a reason names, each with its amount and date as values; the text as it is where it does not read."""
	found = list(CREDIT.finditer(detail))
	if not found or ", ".join(item[0] for item in found) != detail:
		return detail
	return [
		Sentence(
			"{name} ({amount}, {day})",
			{"name": item[1], "amount": Decimal(item[2]), "day": date.fromisoformat(item[3])},
		)
		for item in found
	]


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


def _absent(app: str, status: object) -> str:
	return f"{app}_other_interface" if status == keys.OTHER_INTERFACE else f"{app}_missing"


def dunning_possible(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when Forderungsbote speaks the interface of this app, would make the Dunning of the case and can compute
	its interest."""
	if preview.get("claims_app") is not True:
		return CheckResult(POSSIBLE, False, Reason(_absent("forderungsbote", preview.get("claims_status"))))
	refusal = preview.get("refusal")
	if refusal in HELD:
		return CheckResult(POSSIBLE, False, Reason(str(refusal)))
	if isinstance(refusal, str) and refusal:
		return CheckResult(POSSIBLE, False, Reason("dunning_refused", refusal))
	day = computed(preview)
	problem = day.get("interest_problem")
	if isinstance(problem, str) and problem:
		return CheckResult(POSSIBLE, False, Reason("interest_unknown", problem))
	if day.get("grand_total") is None:
		return _missing(POSSIBLE, "grand_total")
	return CheckResult(POSSIBLE, True, Reason("dunning_possible", str(preview.get("dunning_type") or "")))


def dispatch_ready(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when Versandbote is installed, the level has actions, each names a dispatch rule and Versandbote's check,
	where it offers one, accepts each rule."""
	actions = _actions(preview)
	if actions is None:
		return _missing(DISPATCH, "actions")
	if not actions:
		return CheckResult(DISPATCH, False, Reason("no_action"))
	if preview.get("dispatch_app") is not True:
		return CheckResult(DISPATCH, False, Reason(_absent("versandbote", preview.get("dispatch_status"))))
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


def sent_automatically(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when every action of the level runs automatically; an action marked "By Confirmation", or one that says
	nothing, waits for a person."""
	actions = _actions(preview)
	if actions is None:
		return _missing(AUTOMATIC, "actions")
	waiting = [_label(action) for action in actions if action.get("execution") != keys.AUTOMATIC]
	return _result(AUTOMATIC, not waiting, "actions_automatic", "action_by_confirmation", ", ".join(waiting))


def previous_dunning_dispatched(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes for a case without an earlier Dunning, and where Versandbote reports every dispatch of the latest Dunning
	of the case sent; a dispatch that waits, is queued, failed or was not sent, a Dunning never handed to dispatch, and
	a Versandbote that cannot say, leave the next letter to a person."""
	reminder = preview.get("reminder")
	if not isinstance(reminder, str) or not reminder:
		return CheckResult(DISPATCHED, True, Reason("no_previous_dunning"))
	dispatches = preview.get("previous_dispatches")
	if not isinstance(dispatches, list | tuple):
		return CheckResult(DISPATCHED, False, Reason("dispatch_state_unknown", reminder))
	if not dispatches:
		return CheckResult(DISPATCHED, False, Reason("previous_not_dispatched", reminder))
	waiting = [
		f"{item.get('dispatch')}: {item.get('status')}" for item in dispatches if item.get("status") != "Sent"
	]
	if waiting:
		return CheckResult(DISPATCHED, False, Reason("previous_not_sent", ", ".join(waiting)))
	return CheckResult(DISPATCHED, True, Reason("previous_sent", reminder))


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
	(AUTOMATIC, sent_automatically, True),
	(DISPATCHED, previous_dunning_dispatched, True),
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
