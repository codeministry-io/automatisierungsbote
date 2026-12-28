"""A stored decision as a person reads it: the presentation the form of a decision renders, and the summary a row of
the list of decisions shows.

`present` turns the fields and check rows of a decision into plain data in this order: the status, the headline in
two sentences (what the document is, what is proposed), the document, the proposal with its voucher or why there is
none and the reasons of the pack, the checks in groups (failed, not evaluated because nothing was proposed, passed),
what happened (mode and outcome, the shadow comparison, the execution, the review, the undo, a later evaluation, the
rule), and the parameters the action takes. A decision a person took by hand reads as what the person did, with the
voucher, and as what the person was shown, with the chosen candidate; a proposal a person did by hand says so. Every text is plain and translated; each value is formatted by the
`Formatter` of the site. A pack describes its document, its proposal, its checks and its comparisons through its
declarations (`Trigger.describe`, `Action.describe`, `Check.title` and `Check.explain`, `Comparer.explain`); without
them, or when a pack fails or answers with something else, the decision is shown in a generic way from the
declared facts and the preview. Nothing here writes anything or changes what a check or the engine decided: a check
that could judge nothing because nothing was proposed is only shown apart."""

import json
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from automatisierungsbote.core.display import (
	DocumentView,
	Formatter,
	Link,
	Money,
	ProposalView,
	Row,
	Sentence,
	Summary,
	Term,
	VoucherView,
	cell,
	parts,
	render,
	text,
)
from automatisierungsbote.core.evaluation import FAILED_STEPS
from automatisierungsbote.core.registry import Kind, Registry, RegistryError, Trigger
from automatisierungsbote.records.decisions import draft_of, read_confirmation
from automatisierungsbote.records.values import StoredValueError, restore

CORE_REASONS: Mapping[str, str] = {
	"no_rule_matches": "No released rule matches the document.",
	"facts_unknown": "Facts the rules read are not known: {detail}.",
	"rule_not_evaluated": "A rule could not be evaluated for lack of facts ({detail}).",
	"several_rules_match": "Several rules match: {detail}. A person decides which applies.",
	"check_failed": "The check {detail} did not pass, so a person decides.",
	"confirmation_needed": "In the mode Automatic a person would confirm this, because the check {detail} did "
	"not pass.",
	"model_no_answer": "The model step gave no answer that can be used, so a person decides.",
	"shadow": "The rule runs in the mode Shadow: nothing is posted, and the decision is compared with what a "
	"person posts.",
	"mode_proposal": "The rule runs in the mode Proposal, so a person confirms.",
	"automatic_not_allowed": "The company does not allow automatic execution, so a person confirms.",
	"certain": "Every check passed, and the rule runs in the mode Automatic: executed without a person.",
	"preview_failed": "The action built no usable proposal.",
	"check_error": "The check could not be evaluated.",
	"fact_provider_failed": "The facts of the document could not all be read ({detail}).",
	"rule_invalid": "The rule {detail} no longer fits what the packs declare and was left out.",
	"readings_disagree": "The readings of the model do not agree: {detail}. A person decides.",
	"gate_not_met_for_models": "The rule is Automatic, but its models ({detail}) have no shadow record that meets "
	"the hit-rate gate yet: nothing was executed, and the case counts as a shadow decision for them.",
	"model_step_yields": "The rule {detail} asks a model and yields to a rule that does not.",
	"cross_check_yields": "The cross-check {detail} yields to another cross-check that was asked.",
	"proposal_confirmed": "The cross-check {detail} confirmed the proposal of the rules: the case is handled in "
	"the mode of the cross-check.",
	"cross_check_not_confirmed": "The cross-check did not confirm the proposal ({detail}), which stays as it "
	"was.",
	"fallback_yields": "The rule {detail} is a fallback and yields to a rule that applies or could apply.",
	"fallback_declined": "The rule {detail} is a fallback and found nothing to propose:",
	"fallback_proposal_only": "The action of the rule is a fallback, which is only ever proposed, so a person "
	"confirms.",
	"model_choices_unknown": "The model step was not asked: the values it may choose from are not known.",
	"model_setup_invalid": "The model step was not asked: the setup of the question ({detail}) cannot be read. "
	"Correct it in the settings of the company.",
	"model_prompt_failed": "The model step was not asked: its question could not be put.",
	"model_adapter_missing": "The model step was not asked: this site has no way to ask a model.",
	"model_steps_not_allowed": "The model step was not asked: the settings of the company do not allow model "
	"steps.",
	"model_facts_missing": "The model step was not asked: facts it needs are not known ({detail}).",
	"model_call_failed": "The model could not be asked.",
	"model_answer_invalid": "The model's answer is none of the answers allowed.",
	"flow_missing": "The model step was not asked: this site has no Flow module.",
	"model_not_configured": "The model step was not asked: no model is set up for it.",
	"model_disabled": "The model step was not asked: the model is disabled.",
	"model_not_permitted": "The model step was not asked: the acting user may not use the model.",
	"model_images_unsupported": "The model step was not asked: the model does not take images.",
	"model_timeout": "The model did not answer in time.",
	"model_answer_truncated": "The model's answer was cut off at its length limit.",
	"model_provider_error": "The provider of the model reported an error.",
	"model_provider_unavailable": "The provider of the model could not be reached or was busy.",
	"model_provider_waiting": "Waiting for the provider of the model: the case is tried again by itself ({detail}).",
	"model_provider_exhausted": "The provider of the model could not be reached in every attempt ({detail}), so a "
	"person decides; Try the Model Provider Again in the settings of the company tries every such case again.",
	"subject_handled": "Another decision about the document was executed already, so nothing was executed.",
	"execution_failed": "Executing the action failed, so nothing was posted and a person decides ({detail}).",
	"execution_waiting": "What the action needs could not be reached, so nothing was done; it is tried again by itself "
	"({detail}).",
	"execution_exhausted": "What the action needs could not be reached in every attempt, so nothing was done and a person "
	"decides ({detail}).",
	"facts_changed": "The document changed before the action was carried out, so nothing was done; it is evaluated again "
	"by itself ({detail}).",
	"sweep_result_changed": "Evaluated again by the sweep because the result changed.",
	"recorded_by_hand": "Done by hand: a person posted or assigned the voucher outside the rules.",
	"draft_changed": "A person changed the draft, so it was left as it is and nothing was submitted.",
	"draft_submitted": "The draft was submitted already, so nothing more was done with it.",
	"draft_failed": "The draft could not be made, so a person decides ({detail}).",
	"draft_deleted": "The draft was deleted instead of submitted, which counts as a rejection.",
	"draft_cancelled": "The draft was cancelled after it was submitted, which counts as a rejection.",
}
"""The sentence of each reason code the core and the app give, with the detail of the reason as `{detail}`."""
STEP_DENIED = (
	"The follow-up question of the model step was not asked: the acting user of the company may not read what it "
	"needs ({detail}). Look at the roles and the User Permissions of the acting user: it reads the accounts of the "
	"company, so it needs a role such as Accounts User and, where User Permissions restrict it to other companies, a "
	"User Permission for this company too."
)
STEP_ERROR = "The follow-up question of the model step was not asked: preparing it failed ({detail})."
"""The sentence of a reason whose detail names a step that raised (`core.evaluation.FAILED_STEPS`), with the class of
the error as `{detail}`: for a permission error, where to look."""
PERMISSION_ERROR = "PermissionError"
CHECKS_FAILED = "The checks {detail} did not pass, so a person decides."
CANDIDATE_HEADLINE = "A rule could apply, but facts it reads are not known: {detail}."
NOTHING_PROPOSED = "Nothing is proposed."

CORE_CHECKS: Mapping[str, str] = {"engine.preview": "Proposal of the action"}
"""The plain title of each check the core gives itself."""

STATUS_UNDONE, STATUS_EXECUTED, STATUS_BY_HAND = "Undone", "Executed", "Done by Hand"
STATUS_BY_HAND_UNDONE = "Done by Hand, Undone"
STATUS_SUPERSEDED, STATUS_OPEN = "Superseded", "Open Proposal"
STATUS_NONE = "No rule applies"
STATUS_SETTLED = "No longer open"
STATUS_SHADOW = {
	"Agreed": ("Shadow: agrees", "green"),
	"Disagreed": ("Shadow: disagrees", "red"),
	"Unknown": ("Shadow: not compared yet", "gray"),
}
"""The status of a shadow decision by its comparison, in words a person reads rather than the stored value."""
STATUS_OUTCOMES = {
	"Certain": "Certain, not executed",
	"Proposal": "Proposal",
	"Candidate": "Candidate",
	"None": STATUS_NONE,
}

PROPOSED, POSTED, UNDONE_STATE, CHANGED, SHADOW = "proposed", "posted", "undone", "changed", "shadow"
STATES = {
	PROPOSED: ("Proposed: {what}", "Proposed voucher"),
	POSTED: ("Posted: {what}", "Posted voucher"),
	UNDONE_STATE: ("Posted and taken back: {what}", "Posted voucher, taken back"),
	CHANGED: ("Posted with own values in place of the proposal: {what}", "Proposed voucher"),
	SHADOW: ("Would be posted: {what}", "Voucher that would be posted"),
}
"""The second sentence of the headline and the title of the voucher by whether the voucher was proposed, posted,
posted and taken back, posted with a person's own values, or would be posted in the mode Shadow."""
SENT_STATES = {
	PROPOSED: ("Proposed: {what}", "Proposed delivery"),
	POSTED: ("Sent: {what}", "Delivery sent"),
	UNDONE_STATE: ("Sent, and the decision taken back: {what}", "Delivery sent, decision taken back"),
	CHANGED: ("Sent with own values in place of the proposal: {what}", "Proposed delivery"),
	SHADOW: ("Would be sent: {what}", "Delivery that would be sent"),
}
"""The same for an action that posts nothing but sends (`Action.posts=False`): what it does is sent, never posted."""
SENT_REASONS: Mapping[str, str] = {
	"shadow": "The rule runs in the mode Shadow: nothing is sent, and nothing is compared.",
	"execution_failed": "Sending failed, so a person decides; the file may have arrived at the target ({detail}).",
}
"""The sentences of the core reasons that speak of posting, for an action that sends."""
SHADOW_NOT_SENT = "Shadow: nothing was sent."

GENERIC_HEADLINE = "{doctype} {name}"
GENERIC_PROPOSAL = "Proposed: {action}"
GENERIC_WHAT = "{action}"
GENERIC_VOUCHER = "Proposed action"
NOT_KNOWN = "Not given in the document: {facts}"
PASSED_ONE, PASSED_MANY = "1 check passed", "{count} checks passed"

SHADOW_AGREED = "Shadow: nothing was posted. A person posted the same voucher, so the decision agrees."
SHADOW_DISAGREED = (
	"Shadow: nothing was posted. A person posted another voucher, so the decision disagrees: {basis}"
)
SHADOW_PENDING = "Shadow: nothing was posted, and it is not compared yet: {basis}"
SHADOW_FRESH = "Shadow: nothing was posted, and it is not compared yet."
COMPARED = "The voucher a person posted:"
COMPARED_TITLE = "The voucher a person posted"
VOUCHER_LINK = "{doctype} {name}"
MARK_LABEL, MARK_ROW = "Comparison", "Differs"
MARK_PROPOSED_ONLY = "Differs: not in the voucher a person posted"
MARK_POSTED_ONLY = "Differs: not in the proposal"
EXECUTED_BY_PERSON = "Executed, and it created:"
EXECUTED_ALONE = "Executed without a person, and it created:"
REVIEWS = {
	"Confirmed": "Confirmed by {person} on {moment}.",
	"Changed": "Changed by {person} on {moment}, with the own values {values}.",
	"Rejected": "Rejected by {person} on {moment}: {reason}",
}
DRAFT_WAITING = "A draft was made for a person to correct and submit:"
DRAFT_LEFT = "The draft stands as a person left it:"
DRAFT_CONFIRMED = "Submitted as proposed by {person} on {moment}."
DRAFT_CHANGED_BY = "Submitted with changes by {person} on {moment}."
DRAFT_AGREED = "The draft was submitted as proposed, so the decision agrees."
DRAFT_DISAGREED = "The draft was submitted with changes, so the decision disagrees."
DRAFT_DIFFERS = "The submitted draft differs from the proposal in:"
DRAFT_DIFFERENCE = "{field}: proposed {proposed}, submitted {submitted}"
DRAFT_NOTHING = "nothing"
DRAFT_REJECTED_BASES = frozenset({"draft_deleted", "draft_cancelled"})
UNDONE = "Undone by {person} on {moment}: {reason}"
CONFIRMED_DESPITE = "Confirmed despite the check {title}: {text}"
REMEDIED = "Recorded with the confirmation:"
SUPERSEDED = "A later evaluation of the document supersedes this decision:"
SUPERSEDED_UNNAMED = "A later evaluation of the document supersedes this decision."
SUPERSEDED_BY_HAND = "A person did this by hand; the decision that records it:"
BY_HAND_HEADLINE = "Done by hand: {doctype} {name}"
BY_HAND_UNDONE_HEADLINE = "Done by hand and undone: {doctype} {name}"
BY_HAND_UNKNOWN = "Done by hand."
BY_HAND_RECORDED = "Recorded by {person} on {moment}, with the voucher:"
SHOWN_TITLE = "What the person was shown"
SHOWN_CANDIDATE = "Rank {rank}: {what}. {reasons}"
SHOWN_CHOSEN = "Chosen, rank {rank}: {what}. {reasons}"
SHOWN_NO_REASONS = "No reasons were shown."
SHOWN_NONE_CHOSEN = "The person chose none of the candidates."
SHOWN_NO_CANDIDATES = "No candidate was shown."
SHOWN_DIGEST = "Digest of the preview the person saw: {digest}"
PERSON_ORIGIN = "Person"
RULE_LABEL, RULE_LINK = "Rule:", "{title}, version {version}"
RULE_NAMED = "{title}, version {version}"
RULE_REF = re.compile(r"(?<![\w.])([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*) v([0-9]+)\b")
"""A rule as a reason of the core names it in its detail: its key and `v` with its version."""
RULE_REASONS = frozenset(
	{
		"several_rules_match",
		"rule_not_evaluated",
		"rule_invalid",
		"model_step_yields",
		"cross_check_yields",
		"proposal_confirmed",
		"fallback_yields",
		"fallback_declined",
	}
)
"""The reasons of the core whose detail names rules by key and version."""
SUMMARY_SEPARATOR = " · "

DECISION, RULE = "Automation Decision", "Automation Rule"


@dataclass(frozen=True)
class Circumstances:
	"""What the site knows of a decision beyond its fields: the action of its rule, the rule's title, the names of
	the people who reviewed and undid it, the later decision that supersedes it and whether a person took that one by
	hand, and the voucher a person posted for the document as the comparer of its trigger describes it, for a reader
	who may read it. A later decision the reader may not read is not named: `superseded` says only that there is
	one."""

	action: str | None = None
	rule_title: str | None = None
	reviewed_by: str | None = None
	undone_by: str | None = None
	superseded_by: str | None = None
	compared: VoucherView | None = None
	superseded_by_hand: bool = False
	rule_titles: Mapping[tuple[str, int], str] = field(default_factory=dict)
	settled: bool = False
	superseded: bool = False


def _stored(value: object) -> object:
	"""A JSON field as the core built it, or None when it does not read."""
	if not isinstance(value, str) or not value:
		return None
	try:
		return restore(json.loads(value))
	except ValueError, StoredValueError:
		return None


def _reasons(value: object) -> list[tuple[str, str]]:
	if not isinstance(value, list):
		return []
	return [
		(item["code"], item.get("detail") if isinstance(item.get("detail"), str) else "")
		for item in value
		if isinstance(item, Mapping) and isinstance(item.get("code"), str)
	]


def _labelled_key(key: object) -> bool:
	"""Whether a key of stored facts or of a preview can label a row: a stored value may hold an empty one."""
	return isinstance(key, str) and bool(key.strip())


def _sends(registry: Registry, name: object) -> bool:
	"""Whether the action of a decision posts nothing but sends, so that the decision reads in the words of sending."""
	if not isinstance(name, str):
		return False
	try:
		return registry.action(name).posts is False
	except RegistryError:
		return False


def _attempt[T](call: Callable[[], object], kind: type[T]) -> T | None:
	"""What a pack's description gives, or None when it fails or gives something other than `kind`."""
	try:
		found = call()
	except Exception:
		return None
	return found if isinstance(found, kind) else None


class _Decision:
	"""What the presentation reads of one decision, gathered once."""

	def __init__(
		self,
		fields: Mapping[str, object],
		registry: Registry,
		formatter: Formatter,
		circumstances: Circumstances,
	) -> None:
		self.fields, self.registry, self.formatter, self.circumstances = (
			fields,
			registry,
			formatter,
			circumstances,
		)
		self.subject_type = str(fields.get("subject_type") or "")
		self.subject = str(fields.get("subject") or "")
		facts = _stored(fields.get("facts"))
		self.facts: Mapping[str, object] = facts if isinstance(facts, Mapping) else {}
		preview = _stored(fields.get("preview"))
		self.preview: Mapping[str, object] | None = preview if isinstance(preview, Mapping) else None
		self.reasons = _reasons(_stored(fields.get("reasons")))
		self.triggers: tuple[Trigger, ...] = registry.triggers_of(self.subject_type)
		self.action_name = circumstances.action or (self.preview or {}).get("action")
		self.sends = _sends(registry, self.action_name)
		self.states = SENT_STATES if self.sends else STATES
		self.labels = {fact.key: fact.label for fact in registry.facts()}
		self.by_hand = fields.get("origin") == PERSON_ORIGIN
		self.document = self._document()
		amount = self.document.summary.amount
		if formatter.currency is None and isinstance(amount, Money) and amount.currency:
			self.formatter = replace(formatter, currency=amount.currency)
		self.proposal = self._proposal()

	def say(self, value: object) -> str:
		return text(value, self.formatter)

	def translated(self, source: str) -> str:
		return self.formatter.translate(source)

	def _document(self) -> DocumentView:
		for trigger in self.triggers:
			if trigger.describe is not None:
				view = _attempt(
					lambda trigger=trigger, facts=self.facts: trigger.describe(facts), DocumentView
				)
				if view is not None:
					return view
		declared = {
			fact.key: fact.label
			for trigger in self.triggers
			for provider in self.registry.fact_providers_for(trigger.name)
			for fact in provider.facts
		}
		rows = tuple(Row(label, self.facts[key]) for key, label in declared.items() if key in self.facts)
		rows += tuple(
			Row(key, _plain(value, self.formatter))
			for key, value in self.facts.items()
			if key not in declared and _labelled_key(key)
		)
		unknown = tuple(label for key, label in declared.items() if key not in self.facts)
		headline = Sentence(GENERIC_HEADLINE, {"doctype": Term(self.subject_type), "name": self.subject})
		return DocumentView(headline, rows, unknown, Summary(text=self.subject))

	def action(self):
		if not isinstance(self.action_name, str):
			return None
		try:
			return self.registry.action(self.action_name)
		except RegistryError:
			return None

	def _proposal(self) -> ProposalView | None:
		if self.preview is None or self.by_hand:
			return None
		action, preview = self.action(), self.preview
		if action is not None and action.describe is not None:
			view = _attempt(lambda: action.describe(preview), ProposalView)
			if view is not None:
				return view
		name = self.action_name if isinstance(self.action_name, str) else None
		rows = tuple(
			Row(key, _plain(value, self.formatter)) for key, value in preview.items() if _labelled_key(key)
		)
		return ProposalView(
			Sentence(GENERIC_PROPOSAL, {"action": name} if name else {}),
			VoucherView(Term(GENERIC_VOUCHER), rows),
			what=Sentence(GENERIC_WHAT, {"action": name}) if name else None,
		)

	def check(self, name: str):
		try:
			return self.registry.check(name)
		except RegistryError:
			return None

	def check_title(self, name: str) -> str:
		check = self.check(name)
		if check is not None and check.title:
			return self.translated(check.title)
		if name in CORE_CHECKS:
			return self.translated(CORE_CHECKS[name])
		return name

	def core_reason(self, code: str, detail: str) -> str:
		if code not in CORE_REASONS:
			declined = self.declined_reason(code, detail)
			if declined is not None:
				return declined
			return f"{code}: {detail}" if detail else code
		step, _colon, error = detail.partition(": ")
		if (code, step) in FAILED_STEPS and error:
			sentence = STEP_DENIED if error == PERMISSION_ERROR else STEP_ERROR
			return render(Sentence(sentence, {"detail": error}), self.formatter)
		if code == "facts_unknown":
			value: object = self.fact_labels(detail)
		elif code in ("check_failed", "confirmation_needed"):
			value = self.check_title(detail)
		elif code in RULE_REASONS:
			value = self.rule_names(detail)
		else:
			value = detail
		sentence = SENT_REASONS[code] if self.sends and code in SENT_REASONS else CORE_REASONS[code]
		return render(Sentence(sentence, {"detail": value}), self.formatter)

	def declined_reason(self, code: str, detail: str) -> str | None:
		"""A reason a fallback action gave for declining, in the words of the first action that explains it."""
		for entry in self.registry.entries(Kind.ACTION):
			explain = getattr(entry.declaration, "explain_decline", None)
			if explain is None:
				continue
			sentence = _attempt(lambda explain=explain: explain(code, detail), Sentence)
			if sentence is not None:
				return render(sentence, self.formatter)
		return None

	def rule_names(self, detail: str) -> str:
		"""A detail with each rule the site knows by its title and version in place of its key."""
		titles = self.circumstances.rule_titles

		def named(match: re.Match) -> str:
			title = titles.get((match[1], int(match[2])))
			if not title:
				return match[0]
			return render(Sentence(RULE_NAMED, {"title": title, "version": int(match[2])}), self.formatter)

		return RULE_REF.sub(named, detail)

	def fact_labels(self, detail: str) -> tuple[object, ...]:
		keys = [key.strip() for key in detail.split(",") if key.strip()]
		return tuple(Term(self.labels[key]) if key in self.labels else key for key in keys)


def _plain(value: object, formatter: Formatter) -> object:
	"""A value of a preview or of facts that no pack describes, as something `text` shows."""
	if isinstance(value, Mapping):
		return "; ".join(f"{key}: {text(_plain(item, formatter), formatter)}" for key, item in value.items())
	if isinstance(value, list | tuple):
		return tuple(_plain(item, formatter) for item in value)
	return value


def _status(decision: _Decision) -> dict[str, str]:
	fields = decision.fields
	if decision.by_hand:
		label, color = (
			(STATUS_BY_HAND_UNDONE, "gray") if fields.get("undone_at") else (STATUS_BY_HAND, "blue")
		)
	elif fields.get("undone_at"):
		label, color = STATUS_UNDONE, "gray"
	elif fields.get("executed"):
		label, color = STATUS_EXECUTED, "green"
	elif fields.get("review"):
		label, color = str(fields["review"]), "blue"
	elif decision.circumstances.superseded_by or decision.circumstances.superseded:
		label = STATUS_BY_HAND if decision.circumstances.superseded_by_hand else STATUS_SUPERSEDED
		color = "gray"
	elif decision.circumstances.settled and fields.get("mode") == "Proposal":
		label, color = STATUS_SETTLED, "gray"
	elif fields.get("mode") == "Shadow":
		label, color = STATUS_SHADOW.get(str(fields.get("shadow_agreement") or ""), STATUS_SHADOW["Unknown"])
	elif fields.get("outcome") == "None":
		label, color = STATUS_NONE, "gray"
	elif fields.get("mode") == "Proposal" and fields.get("outcome") in ("Proposal", "Candidate"):
		if fields["outcome"] == "Proposal":
			label, color = STATUS_OPEN, "orange"
		else:
			label, color = "Candidate", "orange"
	else:
		outcome = str(fields.get("outcome") or "")
		label, color = STATUS_OUTCOMES.get(outcome, outcome), "gray"
	return {"label": decision.translated(label), "color": color}


def _state(decision: _Decision) -> str:
	fields = decision.fields
	if fields.get("executed"):
		if fields.get("undone_at"):
			return UNDONE_STATE
		return CHANGED if fields.get("review") == "Changed" else POSTED
	return SHADOW if fields.get("mode") == "Shadow" else PROPOSED


def _result(decision: _Decision) -> tuple[str, str] | None:
	"""The voucher a decision by hand records, as its preview names it."""
	result = (decision.preview or {}).get("result")
	if not isinstance(result, Mapping):
		return None
	doctype, name = result.get("doctype"), result.get("name")
	if not isinstance(doctype, str) or not doctype or not isinstance(name, str) or not name:
		return None
	return doctype, name


def _headline(decision: _Decision) -> list[str]:
	document = render(decision.document.headline, decision.formatter)
	if decision.by_hand:
		result = _result(decision)
		if result is None:
			return [document, decision.translated(BY_HAND_UNKNOWN)]
		said = BY_HAND_UNDONE_HEADLINE if decision.fields.get("undone_at") else BY_HAND_HEADLINE
		sentence = Sentence(said, {"doctype": Term(result[0]), "name": result[1]})
		return [document, render(sentence, decision.formatter)]
	proposal = decision.proposal
	if proposal is not None and proposal.what is not None:
		sentence = Sentence(decision.states[_state(decision)][0], {"what": proposal.what})
		return [document, render(sentence, decision.formatter)]
	if proposal is not None:
		return [document, render(proposal.headline, decision.formatter)]
	if (
		decision.fields.get("outcome") == "Candidate"
		and decision.reasons
		and decision.reasons[0][0] == "facts_unknown"
	):
		sentence = Sentence(CANDIDATE_HEADLINE, {"detail": decision.fact_labels(decision.reasons[0][1])})
		return [document, render(sentence, decision.formatter)]
	if decision.reasons:
		return [document, decision.core_reason(*decision.reasons[0])]
	return [document, decision.translated(NOTHING_PROPOSED)]


def _rows(decision: _Decision, rows: Sequence[Row]) -> list[dict[str, object]]:
	return [
		{"label": decision.translated(row.label), "value": cell(row.value, decision.formatter)}
		for row in rows
	]


def _document(decision: _Decision) -> dict[str, object]:
	view = decision.document
	unknown = ""
	if view.unknown:
		unknown = render(
			Sentence(NOT_KNOWN, {"facts": tuple(Term(label) for label in view.unknown)}), decision.formatter
		)
	return {
		"link": {"doctype": decision.subject_type, "name": decision.subject},
		"rows": _rows(decision, view.rows),
		"unknown": unknown,
	}


def _voucher(
	decision: _Decision, voucher: VoucherView, link: Mapping[str, object] | None = None
) -> dict[str, object]:
	formatter = decision.formatter
	return {
		"title": decision.say(voucher.title),
		"link": dict(link) if link else None,
		"rows": _rows(decision, voucher.rows),
		"lines": [
			{
				"account": cell(line.account, formatter),
				"debit": cell(line.debit, formatter),
				"credit": cell(line.credit, formatter),
				"party": cell(line.party, formatter),
			}
			for line in voucher.lines
		],
		"totals": None
		if voucher.totals is None
		else {"debit": cell(voucher.totals[0], formatter), "credit": cell(voucher.totals[1], formatter)},
		"remark": voucher.remark or "",
	}


def _labelled(decision: _Decision, doctype: object, name: object) -> dict[str, object] | None:
	"""A link to a voucher, labelled with its kind and name."""
	if not isinstance(doctype, str) or not doctype or not isinstance(name, str) or not name:
		return None
	label = render(Sentence(VOUCHER_LINK, {"doctype": Term(doctype), "name": name}), decision.formatter)
	return _link(doctype, name, label)


def _posted(decision: _Decision) -> dict[str, object] | None:
	if _state(decision) not in (POSTED, UNDONE_STATE):
		return None
	return _labelled(decision, decision.fields.get("result_type"), decision.fields.get("result_document"))


def _candidate_line(candidate: object, chosen: bool) -> Sentence | None:
	if not isinstance(candidate, Mapping):
		return None
	rank, kind, reference = candidate.get("rank"), candidate.get("kind"), candidate.get("reference")
	reasons = candidate.get("reasons")
	if not isinstance(rank, int) or not isinstance(kind, str) or not isinstance(reasons, list | tuple):
		return None
	what: object = kind
	if isinstance(reference, Mapping) and all(
		isinstance(reference.get(key), str) for key in ("doctype", "name")
	):
		doctype, name = reference["doctype"], reference["name"]
		what = Sentence(VOUCHER_LINK, {"doctype": Term(doctype), "name": Link(doctype, name)})
	said: object = "; ".join(str(reason) for reason in reasons) if reasons else Term(SHOWN_NO_REASONS)
	return Sentence(
		SHOWN_CHOSEN if chosen else SHOWN_CANDIDATE, {"rank": rank, "what": what, "reasons": said}
	)


def _shown(decision: _Decision) -> list[Sentence | Term]:
	"""What the person was shown before doing a decision by hand: a line per candidate, the chosen one marked, and
	the digest of the preview; what does not read is left out."""
	shown = (decision.preview or {}).get("shown")
	shown = shown if isinstance(shown, Mapping) else {}
	candidates = shown.get("candidates")
	candidates = candidates if isinstance(candidates, list | tuple) else ()
	chosen = shown.get("chosen")
	marked = {item for item in chosen if isinstance(item, int)} if isinstance(chosen, list) else {chosen}
	lines: list[Sentence | Term] = [
		line
		for index, candidate in enumerate(candidates)
		if (line := _candidate_line(candidate, index in marked)) is not None
	]
	if not lines:
		lines.append(Term(SHOWN_NO_CANDIDATES))
	elif chosen is None:
		lines.append(Term(SHOWN_NONE_CHOSEN))
	digest = shown.get("preview_digest")
	if isinstance(digest, str) and digest:
		lines.append(Sentence(SHOWN_DIGEST, {"digest": digest}))
	return lines


def _proposal(decision: _Decision) -> dict[str, object]:
	if decision.by_hand:
		lines = _shown(decision)
		return {
			"title": decision.translated(SHOWN_TITLE),
			"voucher": None,
			"no_voucher": "",
			"why": [decision.say(line) for line in lines],
			"why_parts": [parts(line, decision.formatter) for line in lines],
			"why_states": ["info"] * len(lines),
		}
	view = decision.proposal
	title = decision.translated(decision.states[_state(decision)][1])
	if view is None:
		return {
			"title": title,
			"voucher": None,
			"no_voucher": "",
			"why": [],
			"why_parts": [],
			"why_states": [],
		}
	return {
		"title": title,
		"voucher": None if view.voucher is None else _voucher(decision, view.voucher, _posted(decision)),
		"no_voucher": "" if view.voucher is not None else render(view.headline, decision.formatter),
		"why": [render(item, decision.formatter) for item in view.why],
		"why_parts": [parts(item, decision.formatter) for item in view.why],
		"why_states": list(view.why_states) or ["info"] * len(view.why),
	}


def _check_sentence(decision: _Decision, name: str, code: str, detail: str) -> object:
	check = decision.check(name)
	if check is not None and check.explain is not None:
		sentence = _attempt(lambda: check.explain(code, detail), Sentence)
		if sentence is not None:
			return sentence
	if code in CORE_REASONS:
		return decision.core_reason(code, detail)
	return f"{code}: {detail}" if detail else code


def _not_evaluated(decision: _Decision) -> frozenset[str]:
	return decision.proposal.not_evaluated if decision.proposal is not None else frozenset()


def _checks(decision: _Decision, rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
	groups: dict[str, list[dict[str, str]]] = {"failed": [], "not_evaluated": [], "passed": []}
	unchecked = _not_evaluated(decision)
	for row in rows:
		name = str(row.get("check_name") or "")
		said = _check_sentence(
			decision, name, str(row.get("reason_code") or ""), str(row.get("detail") or "")
		)
		item = {
			"name": name,
			"title": decision.check_title(name),
			"text": decision.say(said),
			"parts": parts(said, decision.formatter),
		}
		group = "passed" if row.get("passed") else "not_evaluated" if name in unchecked else "failed"
		groups[group].append(item)
	count = len(groups["passed"])
	summary = ""
	if count:
		summary = (
			decision.translated(PASSED_ONE)
			if count == 1
			else render(Sentence(PASSED_MANY, {"count": count}), decision.formatter)
		)
	return groups | {"passed_summary": summary}


def _item(text: str, link: Mapping[str, object] | None = None) -> dict[str, object]:
	return {"text": text, "link": dict(link) if link else None}


def _link(doctype: object, name: object, label: str | None = None) -> dict[str, object] | None:
	if not isinstance(doctype, str) or not doctype or not isinstance(name, str) or not name:
		return None
	return {"doctype": doctype, "name": name, "label": label}


def _moment(value: object) -> object:
	return value if isinstance(value, datetime | date) else str(value or "")


def _reasons_happened(decision: _Decision) -> list[dict[str, object]]:
	unchecked = _not_evaluated(decision)
	items, failed = [], []
	for code, detail in decision.reasons:
		if code == "check_failed":
			if detail not in unchecked:
				failed.append(detail)
			continue
		items.append(_item(decision.core_reason(code, detail)))
	if len(failed) == 1:
		items.insert(0, _item(decision.core_reason("check_failed", failed[0])))
	elif failed:
		titles = tuple(decision.check_title(name) for name in failed)
		items.insert(0, _item(render(Sentence(CHECKS_FAILED, {"detail": titles}), decision.formatter)))
	return items


def _basis(decision: _Decision) -> object:
	"""The basis of a shadow comparison as the comparer of the trigger explains it, its code otherwise, or None."""
	basis_code = str(decision.fields.get("comparison_basis") or "")
	if not basis_code:
		return None
	basis: object = Sentence(CORE_REASONS[basis_code]) if basis_code in DRAFT_REJECTED_BASES else basis_code
	for trigger in decision.triggers:
		comparer = _attempt(lambda trigger=trigger: decision.registry.comparer_for(trigger.name), object)
		if comparer is not None and comparer.explain is not None:
			explained = _attempt(lambda comparer=comparer: comparer.explain(basis_code), Sentence)
			if explained is not None:
				basis = explained
	return basis


def _comparison(decision: _Decision) -> dict[str, object] | None:
	fields = decision.fields
	if fields.get("mode") != "Shadow":
		return None
	if decision.sends:
		return _item(decision.translated(SHADOW_NOT_SENT))
	basis = _basis(decision)
	agreement = fields.get("shadow_agreement")
	formatter = decision.formatter
	if agreement == "Agreed":
		return _item(decision.translated(SHADOW_AGREED))
	if agreement == "Disagreed":
		return _item(render(Sentence(SHADOW_DISAGREED, {"basis": basis}), formatter))
	if basis is not None:
		return _item(render(Sentence(SHADOW_PENDING, {"basis": basis}), formatter))
	return _item(decision.translated(SHADOW_FRESH))


def _differences(values: object) -> list[Sentence]:
	"""The fields in which a submitted draft differs from the proposal, from the own values the decision records, as
	sentences; an entry that does not read is left out."""
	found = values.get("differences") if isinstance(values, Mapping) else None
	if not isinstance(found, list):
		return []
	return [
		Sentence(
			DRAFT_DIFFERENCE,
			{
				"field": item["field"],
				"proposed": item["proposed"] or Sentence(DRAFT_NOTHING),
				"submitted": item["submitted"] or Sentence(DRAFT_NOTHING),
			},
		)
		for item in found
		if isinstance(item, Mapping) and all(isinstance(item.get(key), str) for key in DIFFERENCE_KEYS)
	]


DIFFERENCE_KEYS = ("field", "proposed", "submitted")


def _left(fields: Mapping[str, object]) -> bool:
	"""Whether a decision that is settled still names a draft, which stays because a person changed it."""
	return (
		fields.get("mode") == "Proposal"
		and not fields.get("executed")
		and bool(fields.get("compared_type"))
		and bool(fields.get("compared_document"))
	)


def _drafted(fields: Mapping[str, object]) -> bool:
	"""Whether a decision records the comparison of a draft a person submitted."""
	return fields.get("mode") == "Proposal" and fields.get("shadow_agreement") in ("Agreed", "Disagreed")


def _draft_comparison(decision: _Decision) -> dict[str, object] | None:
	"""What the comparison of a draft came to: whether the draft a person submitted agreed with the proposal, or why
	a draft that was deleted or cancelled counts as a rejection."""
	fields = decision.fields
	if not _drafted(fields):
		return None
	if fields.get("comparison_basis") in DRAFT_REJECTED_BASES:
		return _item(decision.say(_basis(decision)))
	return _item(
		decision.translated(DRAFT_AGREED if fields.get("shadow_agreement") == "Agreed" else DRAFT_DISAGREED)
	)


def _line_key(line: Mapping[str, Mapping[str, object]]) -> tuple[object, ...]:
	return tuple(line[part]["text"] for part in ("account", "debit", "credit", "party"))


def _mark_lines(lines: list[dict[str, object]], other: list[dict[str, object]] | None, mark: str) -> None:
	"""Marks each line that the other voucher does not have as often, in words."""
	left = Counter(_line_key(line) for line in other) if other is not None else None  # type: ignore[arg-type]
	for line in lines:
		key = _line_key(line)  # type: ignore[arg-type]
		if left is None or left[key] > 0:
			if left is not None:
				left[key] -= 1
			line["mark"] = ""
		else:
			line["mark"] = mark


def _mark_rows(rows: list[dict[str, object]], other: list[dict[str, object]] | None, mark: str) -> None:
	values = {row["label"]: row["value"]["text"] for row in other} if other is not None else None  # type: ignore[index]
	for row in rows:
		same = values is None or values.get(row["label"]) == row["value"]["text"]  # type: ignore[index]
		row["mark"] = "" if same else mark


def _compared(decision: _Decision) -> dict[str, object] | None:
	"""A disagreeing shadow decision's voucher next to the one a person posted, with what differs in words."""
	fields, view = decision.fields, decision.circumstances.compared
	if fields.get("mode") != "Shadow" or fields.get("shadow_agreement") != "Disagreed":
		return None
	if not isinstance(view, VoucherView):
		return None
	link = _labelled(decision, fields.get("compared_type"), fields.get("compared_document"))
	posted = _voucher(decision, view, link)
	voucher = decision.proposal.voucher if decision.proposal is not None else None
	proposed = _voucher(decision, voucher) if voucher is not None else None
	mark_row = decision.translated(MARK_ROW)
	_mark_lines(
		posted["lines"], proposed["lines"] if proposed else None, decision.translated(MARK_POSTED_ONLY)
	)  # type: ignore[arg-type]
	_mark_rows(posted["rows"], proposed["rows"] if proposed else None, mark_row)  # type: ignore[arg-type]
	if proposed is not None:
		_mark_lines(proposed["lines"], posted["lines"], decision.translated(MARK_PROPOSED_ONLY))  # type: ignore[arg-type]
		_mark_rows(proposed["rows"], posted["rows"], mark_row)  # type: ignore[arg-type]
	basis = _basis(decision)
	return {
		"difference": decision.say(basis) if basis is not None else "",
		"proposed_title": decision.translated(STATES[SHADOW][1]),
		"posted_title": decision.translated(COMPARED_TITLE),
		"mark_label": decision.translated(MARK_LABEL),
		"proposed": proposed,
		"posted": posted,
	}


def _happened(decision: _Decision) -> list[dict[str, object]]:
	fields, circumstances, formatter = decision.fields, decision.circumstances, decision.formatter
	items = _reasons_happened(decision)
	waiting = draft_of(fields)
	if waiting is not None:
		items.append(_item(decision.translated(DRAFT_WAITING), _link(*waiting)))
	elif _left(fields):
		items.append(
			_item(
				decision.translated(DRAFT_LEFT),
				_link(fields.get("compared_type"), fields.get("compared_document")),
			)
		)
	comparison = _comparison(decision)
	if comparison is not None:
		items.append(comparison)
		compared = _labelled(decision, fields.get("compared_type"), fields.get("compared_document"))
		if compared is not None:
			items.append(_item(decision.translated(COMPARED), compared))
	if decision.by_hand:
		sentence = Sentence(
			BY_HAND_RECORDED,
			{
				"person": circumstances.reviewed_by or str(fields.get("reviewed_by") or ""),
				"moment": _moment(fields.get("reviewed_at")),
			},
		)
		items.append(
			_item(
				render(sentence, formatter), _link(fields.get("result_type"), fields.get("result_document"))
			)
		)
	elif fields.get("executed"):
		created = EXECUTED_BY_PERSON if fields.get("review") else EXECUTED_ALONE
		items.append(
			_item(
				decision.translated(created), _link(fields.get("result_type"), fields.get("result_document"))
			)
		)
	submitted = _draft_comparison(decision)
	if submitted is not None:
		items.append(submitted)
	review = fields.get("review")
	if review in REVIEWS:
		values = _stored(fields.get("review_values"))
		differences = _differences(values)
		template = REVIEWS[review]  # type: ignore[index]
		if submitted is not None and review in ("Confirmed", "Changed"):
			template = DRAFT_CONFIRMED if review == "Confirmed" else DRAFT_CHANGED_BY
		sentence = Sentence(
			template,
			{
				"person": circumstances.reviewed_by or str(fields.get("reviewed_by") or ""),
				"moment": _moment(fields.get("reviewed_at")),
				"values": _plain(values, formatter) if isinstance(values, Mapping) else "",
				"reason": str(fields.get("review_reason") or ""),
			},
		)
		items.append(_item(render(sentence, formatter)))
		if differences:
			items.append(_item(decision.translated(DRAFT_DIFFERS)))
			items += [_item(render(difference, formatter)) for difference in differences]
		items += _confirmed_despite(decision, fields.get("review_reason"))
	if fields.get("undone_at"):
		sentence = Sentence(
			UNDONE,
			{
				"person": circumstances.undone_by or str(fields.get("undone_by") or ""),
				"moment": _moment(fields.get("undone_at")),
				"reason": str(fields.get("undo_reason") or ""),
			},
		)
		items.append(_item(render(sentence, formatter)))
	if circumstances.superseded_by:
		said = SUPERSEDED_BY_HAND if circumstances.superseded_by_hand else SUPERSEDED
		items.append(_item(decision.translated(said), _link(DECISION, circumstances.superseded_by)))
	elif circumstances.superseded:
		items.append(_item(decision.translated(SUPERSEDED_UNNAMED)))
	rule = fields.get("rule")
	if isinstance(rule, str) and rule:
		label = render(
			Sentence(
				RULE_LINK,
				{
					"title": circumstances.rule_title or str(fields.get("rule_key") or rule),
					"version": fields.get("rule_version"),
				},
			),
			formatter,
		)
		items.append(_item(decision.translated(RULE_LABEL), _link(RULE, rule, label)))
	return items


def _confirmed_despite(decision: _Decision, reason: object) -> list[dict[str, object]]:
	"""The checks a person confirmed despite, each with its title and sentence in the language of the reader, or with
	the sentence the person read when no pack declares the check now; and what the confirmation recorded."""
	record = read_confirmation(reason)
	if record is None:
		return []
	items = []
	for item in record["despite"]:
		name = item["check"]
		said = (
			decision.say(_check_sentence(decision, name, item["code"], item["detail"]))
			if decision.check(name) is not None
			else item["text"]
		)
		sentence = Sentence(CONFIRMED_DESPITE, {"title": decision.check_title(name), "text": said})
		items.append(_item(render(sentence, decision.formatter)))
	for item in record["remedied"]:
		items.append(_item(decision.translated(REMEDIED), _link(item["doctype"], item["name"])))
	return items


def _parameters(decision: _Decision) -> list[dict[str, str]]:
	action = decision.action()
	if action is None:
		return []
	return [
		{
			"name": parameter.key,
			"label": decision.translated(parameter.label),
			"text": decision.translated(parameter.help) if parameter.help else "",
		}
		for parameter in action.parameters
	]


def present(
	fields: Mapping[str, object],
	checks: Sequence[Mapping[str, object]],
	registry: Registry,
	formatter: Formatter,
	circumstances: Circumstances | None = None,
) -> dict[str, object]:
	"""The presentation of a stored decision for the person reading it."""
	decision = _Decision(fields, registry, formatter, circumstances or Circumstances())
	return {
		"status": _status(decision),
		"headline": _headline(decision),
		"document": _document(decision),
		"proposal": _proposal(decision),
		"checks": _checks(decision, checks),
		"happened": _happened(decision),
		"comparison": _compared(decision),
		"parameters": _parameters(decision),
		"model_step": _model_step(decision, fields, registry),
	}


def _model_step(
	decision: _Decision, fields: Mapping[str, object], registry: Registry
) -> dict[str, object] | None:
	"""The question of the model step by its title, and the label of each fact it sent that a pack declares, in the
	language of the reader; a key no pack declares has no label and stays as it is."""
	name = fields.get("prompt_template")
	if not isinstance(name, str) or not name:
		return None
	try:
		title = registry.prompt_template(name).title or name
	except RegistryError:
		title = name
	sent = _stored(fields.get("facts_sent"))
	keys = set(sent) if isinstance(sent, Mapping) else set()
	labels = {fact.key: fact.label for fact in registry.facts()}
	for template in registry.names(Kind.PROMPT_TEMPLATE):
		then = registry.prompt_template(template).then
		labels |= {fact.key: fact.label for fact in then.facts} if then is not None else {}
	return {
		"title": decision.translated(title),
		"facts": {key: decision.translated(labels[key]) for key in sorted(keys) if key in labels},
	}


def checks_read(
	fields: Mapping[str, object], results: Sequence[object], registry: Registry, formatter: Formatter
) -> list[dict[str, str]]:
	"""Check results that are not stored with the decision, such as those of a confirmation, as a person reads them:
	each with its name, its title and the sentence of its reason, with the currency of the decision's document."""
	decision = _Decision(fields, registry, formatter, Circumstances())
	return [
		{
			"name": result.check,
			"title": decision.check_title(result.check),
			"text": decision.say(
				_check_sentence(decision, result.check, result.reason.code, result.reason.detail)
			),
		}
		for result in results
	]


def named_rules(fields: Mapping[str, object]) -> set[tuple[str, int]]:
	"""The rules, by key and version, that the reasons of a decision name, so that the site can read their titles."""
	return {
		(key, int(version))
		for code, detail in _reasons(_stored(fields.get("reasons")))
		if code in RULE_REASONS
		for key, version in RULE_REF.findall(detail)
	}


def summarise(
	fields: Mapping[str, object],
	registry: Registry,
	formatter: Formatter,
	rule_title: str | None,
	circumstances: Circumstances | None = None,
) -> dict[str, str]:
	"""What a row of the list of decisions shows: the date, the amount, the counterparty and a short text of the
	document, the title of the rule, all of it in one line, and the status as the form of the decision shows it, with
	what the site knows of a later decision and of whether the document still waits (`circumstances`)."""
	decision = _Decision(fields, registry, formatter, circumstances or Circumstances())
	summary = decision.document.summary
	values = {"date": summary.day, "amount": summary.amount, "party": summary.party, "text": summary.text}
	said = {key: decision.say(value) for key, value in values.items()}
	return {
		"name": str(fields.get("name") or ""),
		**said,
		"rule": rule_title or str(fields.get("rule_key") or ""),
		"line": SUMMARY_SEPARATOR.join(part for part in said.values() if part),
		"status": _status(decision),
	}


def document_amount(fields: Mapping[str, object], registry: Registry) -> Money | None:
	"""The amount of the document a decision is about, with its currency, as the trigger describes it for the list of
	decisions (a withdrawal below zero), or None when the description names no amount."""
	amount = _Decision(fields, registry, Formatter(), Circumstances()).document.summary.amount
	if isinstance(amount, Money) and isinstance(amount.amount, Decimal) and amount.amount.is_finite():
		return amount
	if isinstance(amount, Decimal) and amount.is_finite():
		return Money(amount)
	return None


def proposal_headline(
	fields: Mapping[str, object], registry: Registry, formatter: Formatter, action: str | None = None
) -> str:
	"""What the action of a decision proposed, in one sentence, with the action of its rule where the site knows it;
	empty for a decision without a preview."""
	proposal = _Decision(fields, registry, formatter, Circumstances(action=action)).proposal
	return "" if proposal is None else render(proposal.headline, formatter)


def proposal_remark(
	fields: Mapping[str, object], registry: Registry, formatter: Formatter, action: str | None = None
) -> str | None:
	"""The remark of the voucher a decision's preview would post, as its action describes the voucher; None for a
	decision without a voucher or a voucher without a remark."""
	proposal = _Decision(fields, registry, formatter, Circumstances(action=action)).proposal
	if proposal is None or proposal.voucher is None:
		return None
	return proposal.voucher.remark


def comparison_basis(fields: Mapping[str, object], registry: Registry, formatter: Formatter) -> str:
	"""The basis of the shadow comparison of a decision in the sentence the comparer gives, else its code; empty
	when it was not compared."""
	basis = _basis(_Decision(fields, registry, formatter, Circumstances()))
	return "" if basis is None else text(basis, formatter)


TEXTS = tuple(
	dict.fromkeys(
		(
			*CORE_REASONS.values(),
			STEP_DENIED,
			STEP_ERROR,
			CHECKS_FAILED,
			CANDIDATE_HEADLINE,
			NOTHING_PROPOSED,
			*CORE_CHECKS.values(),
			STATUS_UNDONE,
			STATUS_EXECUTED,
			STATUS_BY_HAND,
			STATUS_BY_HAND_UNDONE,
			STATUS_SUPERSEDED,
			STATUS_OPEN,
			STATUS_NONE,
			STATUS_SETTLED,
			*(label for label, _color in STATUS_SHADOW.values()),
			*STATUS_OUTCOMES.values(),
			*(text for pair in STATES.values() for text in pair),
			*(text for pair in SENT_STATES.values() for text in pair),
			*SENT_REASONS.values(),
			SHADOW_NOT_SENT,
			GENERIC_HEADLINE,
			GENERIC_PROPOSAL,
			GENERIC_VOUCHER,
			NOT_KNOWN,
			PASSED_ONE,
			PASSED_MANY,
			SHADOW_AGREED,
			SHADOW_DISAGREED,
			SHADOW_PENDING,
			SHADOW_FRESH,
			COMPARED,
			COMPARED_TITLE,
			VOUCHER_LINK,
			MARK_LABEL,
			MARK_ROW,
			MARK_PROPOSED_ONLY,
			MARK_POSTED_ONLY,
			EXECUTED_BY_PERSON,
			EXECUTED_ALONE,
			*REVIEWS.values(),
			DRAFT_WAITING,
			DRAFT_LEFT,
			DRAFT_CONFIRMED,
			DRAFT_CHANGED_BY,
			DRAFT_AGREED,
			DRAFT_DISAGREED,
			DRAFT_DIFFERS,
			DRAFT_DIFFERENCE,
			DRAFT_NOTHING,
			UNDONE,
			CONFIRMED_DESPITE,
			REMEDIED,
			SUPERSEDED,
			SUPERSEDED_UNNAMED,
			SUPERSEDED_BY_HAND,
			BY_HAND_HEADLINE,
			BY_HAND_UNDONE_HEADLINE,
			BY_HAND_UNKNOWN,
			BY_HAND_RECORDED,
			SHOWN_TITLE,
			SHOWN_CANDIDATE,
			SHOWN_CHOSEN,
			SHOWN_NO_REASONS,
			SHOWN_NONE_CHOSEN,
			SHOWN_NO_CANDIDATES,
			SHOWN_DIGEST,
			RULE_LABEL,
			RULE_LINK,
			"Yes",
			"No",
		)
	)
)
"""Every English text of the presentation, for the test of the translations. The words of the select fields it
shows (the review) are translated with the DocType."""
