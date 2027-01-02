"""The decision log (Automation Decision): the one place that writes it, the queries the engine and the review queue
need, and what a person does with a proposal.

- `record` turns the core's decision value into a decision and its check rows, inside the guard. One decision per
  document and evaluation: a second one, also from another connection at the same moment, fails on the unique
  index of the database and raises `DecisionExists`.
- `record_execution` adds to a decision of the engine what its executed action created.
- `record_by_hand` records a decision a person took by hand: the voucher the person posted or assigned for a document
  outside the rules, with the facts of the document and what the person was shown, as the next generation of the
  document, executed with that voucher as its result and by that person. The same voucher again records nothing.
  It supersedes an open proposal of the document in the same step. `undo_by_hand` records that such a voucher was
  undone where it was posted, with who, when and why, as an undo records it; the document is then open for the engine
  again.
- `open_proposals`, `open_proposals_of`, `decisions_of` and `shadow_records` read the log for the queue, for a document and for the
  hit-rate gate; `open_proposal_count` is the number card of the queue in the workspace.
- `verify` checks a stored decision against its canonical form and digest.
- `presentation` gives the form of a decision what a person reads of it, and `summaries` gives the list of decisions
  the date, amount, counterparty, text, rule and status of the rows of a page, both in the language of the user and
  only for whoever may read the decisions; both only read. The parties and invoices they name are looked up as they
  are shown, only where the user may read them, and the voucher a person posted for a shadow decision is shown next to
  its proposal for a user who may read it. `later_decision` names the latest evaluation after a decision, for the form
  after Evaluate Again.
- `rule_draft` gives the reviewer or the manager the fields of a new draft of a rule made from a decision on which no rule matched,
  or whose document a person posted (`records.drafts`); it saves nothing.
- `record_shadow_comparison` records, for the engine and the packs, whether a shadow decision agreed with what was
  done, and `withdraw_shadow_comparison` takes such a result back once the document it was compared with is gone;
  neither is a method of the desk or of REST.
- `open_drafts`, `draft_stand`, `record_draft`, `forget_draft`, `record_draft_submitted`, `record_draft_rejected`,
  `release_draft` and `note_draft` are how the engine keeps the draft of a decision that an action working on a draft
  made (`core.drafts`): the draft is named, not linked, in the compared fields of the decision until a person
  submits, deletes or cancels it; a draft left behind when the decision is settled another way is discarded when
  nobody changed it.
- `confirm`, `change`, `reject` and `undo` are what the reviewer or the manager does with a decision. Confirm and change run the
  checks again on the stored facts, refuse when a document the link parameters name no longer fits
  (`parameter_links`), and execute the action the pack registered, as the acting user of the company;
  undo calls the action's undo, also as the acting user. Each records who did it, when, and why. A proposal is
  executed only while it is the latest evaluation of its document and no other decision about the document stands
  executed. A check that bars only automation (`Check.confirmation_only`) never refuses a person: the person confirms
  despite it, and the decision records which checks with their sentences, beside its canonical form; a check that
  protects the books refuses. `confirmation` tells the dialog of Confirm beforehand which checks the person confirms
  despite, which refuse, and the remedies such a check offers, such as remembering a payer's IBAN, which `confirm`
  applies as the person in the same transaction as the booking."""

import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace

import frappe
from frappe import _
from frappe.utils import (
	escape_html,
	format_datetime,
	formatdate,
	get_fullname,
	get_system_timezone,
	get_url_to_form,
	now_datetime,
	strip_html_tags,
)
from frappe.utils.number_format import NUMBER_FORMAT_MAP

from automatisierungsbote import access, messages, parameter_links, site_registry
from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings import (
	acting_user,
)
from automatisierungsbote.core.canonical import CanonicalError, canonical_json, freeze
from automatisierungsbote.core.decision import Decision, Subject
from automatisierungsbote.core.display import Formatter, Found, Reference, number_text, render
from automatisierungsbote.core.drafts import DraftState, changed_by_person, discards, state_of
from automatisierungsbote.core.evaluation import collect_facts, with_rule
from automatisierungsbote.core.gate import ShadowRecord
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.names import key_suffix
from automatisierungsbote.core.outcome import ModelAnswer, Outcome
from automatisierungsbote.core.registry import RegistryError, Suggestion
from automatisierungsbote.core.results import CaseChanged, CheckResult, Comparison, Reason
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.guard import writing
from automatisierungsbote.records.decisions import (
	PERSON,
	by_hand_of,
	by_hand_preview,
	check_rows,
	comparison_problem,
	confirm_problem,
	confirmation_record,
	decision_fields,
	document_reference,
	draft_of,
	draft_rejection,
	draft_submission,
	latest_after,
	next_generation,
	recorded_by_hand,
	reject_problem,
	shadow_record,
	subject_problem,
	undo_problem,
	verify_stored,
	withdrawal_problem,
)
from automatisierungsbote.records.drafts import draft_rule
from automatisierungsbote.records.presentation import (
	Circumstances,
	checks_read,
	named_rules,
	present,
	proposal_remark,
	summarise,
)
from automatisierungsbote.records.rules import parse_checks, rule_name
from automatisierungsbote.records.values import (
	AGREEMENTS,
	ANSWERS,
	MODES,
	OUTCOMES,
	REVIEWS,
	STATES,
	Review,
	StoredValueError,
	parse_object,
	restore,
)
from automatisierungsbote.transactions import rollback_to

DECISION = "Automation Decision"
RULE = "Automation Rule"
SAVEPOINT = "automatisierungsbote_decision"
RELEASE = "automatisierungsbote_release"
NOTE = "automatisierungsbote_note"
SUMMARY_LIMIT = 500
"""The most decisions one call of the list summarises: the largest page the list of the desk loads."""
INDIAN = "#,##,###.##"


class DecisionExists(frappe.ValidationError):
	"""The document has a decision for this evaluation already."""


class NotRecordedByHand(frappe.ValidationError):
	"""No decision by hand about the document records the voucher."""


def record(decision: Decision, *, company: str, handled: Mapping[str, object] | None = None) -> str:
	"""Writes a decision of the core with its check rows and returns its name; refuses a document or company that
	does not exist and a rule version whose hash differs from the released one. `handled` holds what was done with
	the decision as it is made, for a decision a person took by hand."""
	subject = decision.subject
	if not frappe.db.exists("Company", company):
		frappe.throw(_(messages.COMPANY_MISSING).format(company))
	if not (
		frappe.db.exists("DocType", subject.document_type)
		and frappe.db.exists(subject.document_type, subject.name)
	):
		frappe.throw(_(messages.SUBJECT_MISSING).format(_(subject.document_type), subject.name))
	fields = decision_fields(decision)
	if fields["rule_key"]:
		name = rule_name(fields["rule_key"], fields["rule_version"])
		if frappe.db.get_value(RULE, name, "content_hash") != fields["rule_hash"]:
			frappe.throw(_(messages.RULE_MISMATCH).format(fields["rule_key"], fields["rule_version"]))
		fields["rule"] = name
	doc = frappe.get_doc(
		{"doctype": DECISION, **fields, **(handled or {}), "company": company, "checks": check_rows(decision)}
	)
	frappe.db.savepoint(SAVEPOINT)
	try:
		with writing():
			doc.insert(ignore_permissions=True)
	except frappe.UniqueValidationError, frappe.DuplicateEntryError:
		rollback_to(SAVEPOINT)
		if frappe.local.message_log:
			frappe.local.message_log.pop()
		raise DecisionExists(_(messages.DECISION_EXISTS)) from None
	return doc.name


def record_shadows(visible: str, shadows: Iterable[Decision], *, company: str) -> int:
	"""Writes the result of each rule in the mode Shadow beside the decision `visible` of a case and returns how many
	were written. Each is a decision of its own, in the mode Shadow, that names its rule, and its subject is the
	decision `visible`, so that no query about the decisions of a document finds it and the hit-rate gate and the
	comparison with what was booked read it as any shadow decision (`document_of` gives the document it is about);
	its generation numbers it among the results of the decision. A result written already is left as it is."""
	written = 0
	for number, result in enumerate(shadows, 1):
		try:
			record(replace(result, subject=Subject(DECISION, visible), generation=number), company=company)
		except DecisionExists:
			continue
		written += 1
	return written


def document_of(row) -> tuple[str, str]:
	"""The document type and name a decision is about: for the result of a rule in the mode Shadow, recorded beside the
	decision of a case, the document of that decision."""
	if row.subject_type != DECISION:
		return row.subject_type, row.subject
	subject_type, subject = frappe.db.get_value(DECISION, row.subject, ["subject_type", "subject"])
	return subject_type, subject


def record_by_hand(
	subject_type: str, subject: str, result: tuple[str, str], shown: object
) -> tuple[str, bool]:
	"""Records that the person asking posted or assigned the voucher `result` for the document by hand, with what the
	person was shown, and returns the name of the decision and whether it was recorded now: a standing decision by
	hand that names the same voucher is returned as it is. Raises ValueError with the part that is wrong for a
	result or what was shown that does not have the form of `records.decisions.by_hand_preview`, and DecisionExists
	when another decision about the document was recorded at the same moment. It reads the facts of the document as
	the triggers of its type declare them, and leaves the checks of the voucher's permissions to the caller."""
	preview = by_hand_preview(result, shown)
	rows = decisions_of(subject_type, subject, lock=True)
	found = recorded_by_hand(rows, result)
	if found:
		return found, False
	registry = site_registry.registry()
	triggers = registry.triggers_of(subject_type)
	document = frappe.get_doc(subject_type, subject)
	collected = collect_facts(registry, triggers, document)
	company = triggers[0].company_in(document) if triggers else document.get("company")
	decision = Decision.by_hand(
		Subject(subject_type, subject),
		next_generation(rows),
		facts=collected.facts,
		preview=preview,
		reasons=tuple(Reason("fact_provider_failed", name) for name in collected.failed),
	)
	name = record(
		decision,
		company=company,
		handled={
			"executed": 1,
			"result_type": result[0],
			"result_document": result[1],
			"reviewed_by": frappe.session.user,
			"reviewed_at": now_datetime(),
		},
	)
	for row in open_drafts(subject_type, subject):
		release_draft(row.name, draft_of(row), row.company, why=messages.DRAFT_DISCARD_BY_HAND)  # type: ignore[arg-type]
	return name, True


def undo_by_hand(subject_type: str, subject: str, result: tuple[str, str], reason: str) -> tuple[str, bool]:
	"""Records that the person asking undid the voucher `result` that a standing decision by hand about the document
	records, where it was posted, with the reason, and returns the name of the decision and whether it was recorded
	now: a decision by hand of the voucher that was undone already is returned as it is. The decision keeps its
	canonical form and digest; who undid it, when and why are written beside them, as an undo of the app writes them.
	Raises NotRecordedByHand when no decision by hand about the document records the voucher. It leaves the checks of
	the voucher and of the person's rights to the caller."""
	name, standing = by_hand_of(decisions_of(subject_type, subject, lock=True), result)
	if name is None:
		raise NotRecordedByHand(_(messages.NOT_RECORDED_BY_HAND))
	if standing:
		_record_undo(frappe.get_doc(DECISION, name), _reason(reason))
	return name, standing


def record_execution(decision: str, reference: object) -> None:
	"""Records on a decision of the engine the document its executed action created; raises ValueError for a
	reference that names no document."""
	result_type, result_document = document_reference(reference)
	_write(frappe.get_doc(DECISION, decision), result_type=result_type, result_document=result_document)


def open_drafts(subject_type: str, subject: str) -> list:
	"""The decisions about a document that still name a draft they wait for, by evaluation."""
	rows = frappe.get_all(
		DECISION,
		filters={"subject_type": subject_type, "subject": subject, "compared_document": ["is", "set"]},
		fields=[
			"name",
			"generation",
			"company",
			"rule",
			"preview",
			"mode",
			"executed",
			"review",
			"shadow_agreement",
			"compared_type",
			"compared_document",
		],
		order_by="generation asc",
	)
	return [row for row in rows if draft_of(row) is not None]


def draft_stand(draft: tuple[str, str], user: str) -> tuple[DraftState, bool]:
	"""Where a draft stands, and whether somebody other than the acting user `user` saved it last."""
	doctype, name = draft
	if not (frappe.db.exists("DocType", doctype) and frappe.db.exists(doctype, name)):
		return DraftState.GONE, False
	docstatus, modified_by = frappe.db.get_value(doctype, name, ["docstatus", "modified_by"])
	return state_of(True, docstatus), changed_by_person(modified_by, user)


def _waiting_for_draft(decision: str):
	"""The decision, locked, when it still waits for the draft it names; None when something else handled it."""
	if not frappe.db.get_value(DECISION, decision, "name", for_update=True):
		return None
	doc = frappe.get_doc(DECISION, decision)
	return doc if draft_of(doc.as_dict()) is not None else None


def record_draft(decision: str, reference: object) -> None:
	"""Records on a proposal the draft its action made, as the document it names: named and not linked, so that a
	person can delete the draft; for the engine."""
	doctype, name = document_reference(reference)
	_write(frappe.get_doc(DECISION, decision), compared_type=doctype, compared_document=name)


def forget_draft(decision: str) -> None:
	"""Takes the draft off a decision that no longer holds it, because a newer decision took it over, it was
	discarded or it was submitted through the decision; for the engine."""
	_write(frappe.get_doc(DECISION, decision), compared_type=None, compared_document=None)


def record_draft_submitted(
	decision: str, comparison: Comparison | None, draft: tuple[str, str], *, by: str, at: object
) -> bool:
	"""Records that a person submitted the draft the decision waited for: executed with the submitted document as
	its result, confirmed or changed by that person, and the comparison with the proposal when a comparer made one.
	Returns False when the decision no longer waits for its draft; for the engine."""
	doc = _waiting_for_draft(decision)
	if doc is None:
		return False
	_write(doc, **draft_submission(comparison, draft, by=by, at=at, now=now_datetime()))  # type: ignore[arg-type]
	return True


def record_draft_rejected(decision: str, code: str, draft: tuple[str, str], *, by: str) -> bool:
	"""Records that the draft the decision waited for was deleted or cancelled instead of submitted, which counts as
	the person's rejection, with the fact as the reason; for the engine."""
	doc = _waiting_for_draft(decision)
	if doc is None:
		return False
	_write(doc, **draft_rejection(code, draft, by=by, at=now_datetime()))
	return True


def note_draft(draft: tuple[str, str], decision: str, text: str) -> None:
	"""A comment on the draft that names its decision with a link, so that nobody finds a draft without knowing where
	it came from; a draft that cannot take a comment gets none."""
	url = get_url_to_form(DECISION, decision)
	frappe.db.savepoint(NOTE)
	try:
		frappe.get_doc(*draft).add_comment(
			"Info", _(text).format(f'<a href="{url}">{escape_html(decision)}</a>')
		)
	except Exception:
		rollback_to(NOTE)
	else:
		frappe.db.release_savepoint(NOTE)


def _draft_of_rule(decision: str):
	"""The `Draft` of the action of the rule a decision rests on, or None."""
	rule = frappe.db.get_value(DECISION, decision, "rule")
	action = frappe.db.get_value(RULE, rule, "action") if rule else None
	try:
		return site_registry.registry().action(action).draft if action else None
	except RegistryError:
		return None


def release_draft(
	decision: str, draft: tuple[str, str], company: str, *, why: str, refused: list[str] | None = None
) -> bool:
	"""Lets go of the draft of a decision that is settled another way: a draft that is gone is forgotten, an open draft
	nobody changed is discarded by its action and forgotten, and any other draft stays, with the decision still naming
	it. Returns whether the decision forgot the draft; a draft that cannot be discarded stays, and what refused it is
	added to `refused`."""
	try:
		user = acting_user(company)
	except frappe.ValidationError as error:
		if refused is not None:
			refused.append(str(error) or type(error).__name__)
		return False
	state, changed = draft_stand(draft, user)
	if state != DraftState.GONE and not discards(state, changed=changed):
		return False
	if state != DraftState.GONE:
		action = _draft_of_rule(decision)
		if action is None:
			return False
		frappe.db.savepoint(RELEASE)
		try:
			with _as(user):
				action.discard({"doctype": draft[0], "name": draft[1]}, why)
		except Exception as error:
			rollback_to(RELEASE)
			if refused is not None:
				refused.append(str(error) or type(error).__name__)
			return False
		frappe.db.release_savepoint(RELEASE)
	forget_draft(decision)
	return True


WAITING_OUTCOMES = (OUTCOMES[Outcome.PROPOSAL], OUTCOMES[Outcome.CANDIDATE])
"""The outcomes of a decision that waits for a person in the mode Proposal: a proposal to confirm, change or reject,
and a candidate to reject."""


def _open_proposals(company: str | None = None, outcomes: tuple[str, ...] = (OUTCOMES[Outcome.PROPOSAL],)):
	"""The query of the decisions that may wait for a person, without its select: in the mode Proposal, not executed,
	not handled, the latest evaluation of their document, and of a document nothing was executed for, apart from a
	decision by hand that was undone. Whether the document itself still waits is asked of its trigger afterwards
	(`_still_waiting`), as the engine and the workbench ask it."""
	decision = frappe.qb.DocType(DECISION)
	older, later = frappe.qb.DocType(DECISION).as_("older"), frappe.qb.DocType(DECISION).as_("later")
	own, done = frappe.qb.DocType(DECISION).as_("own"), frappe.qb.DocType(DECISION).as_("done")
	superseded = (
		frappe.qb.from_(older)
		.join(later)
		.on(
			(later.subject_type == older.subject_type)
			& (later.subject == older.subject)
			& (later.generation > older.generation)
		)
		.select(older.name)
	)
	handled = (
		frappe.qb.from_(own)
		.join(done)
		.on(
			(done.subject_type == own.subject_type)
			& (done.subject == own.subject)
			& (done.name != own.name)
			& (done.executed == 1)
			& (done.origin.isnull() | (done.origin != PERSON) | done.undone_at.isnull())
		)
		.select(own.name)
	)
	query = (
		frappe.qb.from_(decision)
		.where(decision.outcome.isin(list(outcomes)))
		.where(decision.mode == MODES[Mode.PROPOSAL])
		.where(decision.executed == 0)
		.where(decision.review.isnull() | (decision.review == ""))
		.where(decision.name.notin(superseded))
		.where(decision.name.notin(handled))
	)
	return query.where(decision.company == company) if company else query


def _still_waiting(rows: list) -> list:
	"""The rows whose document still waits for a person, as the triggers on its document type say from its fields
	(`Trigger.pending`); a document type whose triggers say nothing waits as long as its decision does, and a document
	that is gone waits for nobody."""
	registry = site_registry.registry()
	kept = []
	for subject_type in sorted({row.subject_type for row in rows}):
		of_type = [row for row in rows if row.subject_type == subject_type]
		tests = [trigger for trigger in registry.triggers_of(subject_type) if trigger.pending is not None]
		if not tests:
			kept += of_type
			continue
		fields = sorted({"name", *(field for trigger in tests for field in trigger.pending_fields)})
		values = {
			row.name: row
			for row in frappe.get_all(
				subject_type,
				filters={"name": ["in", sorted({row.subject for row in of_type})]},
				fields=fields,
				limit=0,
			)
		}
		kept += [
			row
			for row in of_type
			if row.subject in values and any(_waits(trigger, values[row.subject]) for trigger in tests)
		]
	return kept


def _waits(trigger, values) -> bool:
	try:
		return trigger.pending(values) is True
	except Exception:
		return False


def _waiting(query) -> list:
	decision = frappe.qb.DocType(DECISION)
	rows = query.select(
		decision.name, decision.subject_type, decision.subject, decision.rule, decision.creation
	).run(as_dict=True)
	return _still_waiting(rows)


def open_proposals(company: str, limit: int = 100) -> list[dict]:
	"""The proposals of a company that wait for a person, the oldest first."""
	rows = _waiting(_open_proposals(company))
	return sorted(rows, key=lambda row: (row.creation, row.name))[:limit]


def open_proposals_of(subject_type: str, subjects: list[str]) -> dict[str, str]:
	"""The proposal that waits for a person of each of the documents that has one, by the name of the document."""
	if not subjects:
		return {}
	decision = frappe.qb.DocType(DECISION)
	query = (
		_open_proposals().where(decision.subject_type == subject_type).where(decision.subject.isin(subjects))
	)
	return {row.subject: row.name for row in _waiting(query)}


def waiting_names(names: list[str]) -> set[str]:
	"""Which of the named decisions wait for a person: a proposal or a candidate in the mode Proposal that is open and
	whose document still waits."""
	if not names:
		return set()
	decision = frappe.qb.DocType(DECISION)
	query = _open_proposals(outcomes=WAITING_OUTCOMES).where(decision.name.isin(names))
	return {row.name for row in _waiting(query)}


@frappe.whitelist()
def open_proposal_count(filters: object = None) -> dict:
	"""The number card of the workspace: how many proposals wait for a person among the decisions the user may
	read, and the list of them to open. It counts what the review queue, the workbench and the form of a decision
	count as open."""
	frappe.has_permission(DECISION, "read", throw=True)
	names = [row.name for row in _waiting(_open_proposals())]
	visible = (
		frappe.get_list(DECISION, filters={"name": ["in", names]}, pluck="name", limit=0) if names else []
	)
	return {
		"value": len(visible),
		"fieldtype": "Int",
		"route": ["List", DECISION],
		"route_options": {"name": ["in", visible]},
	}


def decisions_of(subject_type: str, subject: str, *, lock: bool = False) -> list[dict]:
	"""Every decision about a document, by evaluation; with `lock`, read with a lock on each of them."""
	filters = {"subject_type": subject_type, "subject": subject}
	fields = [
		"name",
		"generation",
		"origin",
		"outcome",
		"mode",
		"executed",
		"review",
		"undone_at",
		"result_type",
		"result_document",
	]
	if lock:
		return frappe.db.get_values(
			DECISION, filters, fields, as_dict=True, order_by="generation asc", for_update=True
		)
	return frappe.get_all(DECISION, filters=filters, fields=fields, order_by="generation asc")


FOLLOW_UP = "$.model_call.then"
"""Where the canonical form of a decision holds the call of its follow-up question, whose version the gate counts."""


def shadow_query(rule_hash: str):
	"""The query of the decisions `shadow_records` reads. On MariaDB the database reads the version of the follow-up
	out of the canonical form (`follow_up_valid`, `follow_up_then`, `follow_up_version`), so that the whole form, with
	the facts sent and the readings, is never loaded for the gate; another database hands the form over instead."""
	from frappe.query_builder import CustomFunction

	decision = frappe.qb.DocType(DECISION)
	query = (
		frappe.qb.from_(decision)
		.select(
			decision.name,
			decision.rule_key,
			decision.rule_hash,
			decision.prompt_template,
			decision.template_version,
			decision.model,
			decision.creation,
			decision.shadow_agreement,
			decision.model_answer,
		)
		.where(decision.rule_hash == rule_hash)
		.where(
			(decision.mode == MODES[Mode.SHADOW])
			| decision.shadow_agreement.isin([AGREEMENTS[True], AGREEMENTS[False]])
		)
		.orderby(decision.creation)
	)
	if frappe.db.db_type == "postgres":
		return query.select(decision.canonical_json)
	valid = CustomFunction("JSON_VALID", ["document"])
	exists = CustomFunction("JSON_EXISTS", ["document", "path"])
	value = CustomFunction("JSON_VALUE", ["document", "path"])
	return query.select(
		valid(decision.canonical_json).as_("follow_up_valid"),
		exists(decision.canonical_json, FOLLOW_UP).as_("follow_up_then"),
		value(decision.canonical_json, f"{FOLLOW_UP}.template_version").as_("follow_up_version"),
	)


def shadow_records(rule_hash: str) -> list[ShadowRecord]:
	"""The shadow decisions with this rule hash as the hit-rate gate reads them, and the decisions of a draft action
	whose draft a person submitted and which were compared with it, each with the key of its rule, so that the gate
	counts only those of the rule it judges, and with its comparison as `agreed` (None while it is unknown). A model step without a valid answer counts as checks that did not pass: such a case is never
	executed, so it is no evidence for what a valid answer leads to. A check that only decides whether a person
	confirms (`Check.confirmation_only`), such as a cap that is not set yet, does not keep a decision from counting:
	the gate measures whether the rule proposes the right result, and the check applies again in the mode Automatic.
	One whose failure says the result itself is in doubt (`Check.counts_as_evidence` false), such as an account the
	model is not sure of, keeps it from counting like any other failed check (`Registry.evidence_checks`)."""
	rows = shadow_query(rule_hash).run(as_dict=True)
	failed = set(
		frappe.get_all(
			"Automation Decision Check",
			filters={
				"parenttype": DECISION,
				"parent": ["in", [row.name for row in rows] or [""]],
				"passed": 0,
				"check_name": ["not in", sorted(site_registry.registry().evidence_checks()) or [""]],
			},
			pluck="parent",
		)
	)
	timezone = get_system_timezone()
	no_answer = ANSWERS[ModelAnswer.NO_ANSWER]
	return [
		shadow_record(
			row, checks_passed=row.name not in failed and row.model_answer != no_answer, timezone=timezone
		)
		for row in rows
	]


@contextmanager
def _as(user: str) -> Iterator[None]:
	"""Runs an action as the acting user of the company, which acting_user() has just checked, so that what it
	creates carries that user's name and permissions; the person who asked is restored whatever happens."""
	before = frappe.session.user
	frappe.set_user(user)  # nosemgrep: frappe-setuser -- the checked acting user, restored below
	try:
		yield
	finally:
		frappe.set_user(before)  # nosemgrep: frappe-setuser -- restores the person who asked


def _locked(decision: str):
	"""The decision, locked for the length of the request so that two people cannot handle it at once; for whoever
	handles decisions and may read this one, judged for the person asking before anything is locked and before anything
	runs as the acting user. A decision the person may not read, such as one of a company the User Permissions exclude,
	is answered as one that does not exist, and neither it nor its document is locked. The document is locked before the
	decision, in the order of the engine's job, which holds the document while it records a decision: two that lock in
	opposite orders would stop each other. It is read once it is locked, as the one who held it before left it."""
	access.only_reviewers()
	subject = frappe.db.get_value(DECISION, decision, ["subject_type", "subject"])
	if subject and not frappe.has_permission(DECISION, "read", doc=decision):
		subject = None
	if subject and subject[0] and frappe.db.exists("DocType", subject[0]):
		frappe.db.get_value(subject[0], subject[1], "name", for_update=True)
	if not subject or not frappe.db.get_value(DECISION, decision, "name", for_update=True):
		frappe.throw(_("{0} {1} not found").format(_(DECISION), decision), frappe.DoesNotExistError)
	return frappe.get_doc(DECISION, decision, for_update=True)


def _refuse(problem: str | None) -> None:
	if problem:
		frappe.throw(_(messages.DECISION_PROBLEMS[problem]))


def _refuse_open(doc) -> None:
	"""Refuses to execute a proposal that is not open, or that another decision about its document overtook; a
	newer decision is named when the person may read it. The other decisions are read with a lock, so that one the
	sweep has just recorded and committed is seen."""
	_refuse(confirm_problem(doc.as_dict()))
	rows = decisions_of(doc.subject_type, doc.subject, lock=True)
	problem = subject_problem(doc.as_dict(), rows)
	if problem == "superseded":
		newest = max(rows, key=lambda row: int(row.generation))
		if frappe.has_permission(DECISION, "read", doc=newest.name):
			frappe.throw(_(messages.SUPERSEDED_BY).format(newest.name))
	_refuse(problem)


def _reason(reason: object) -> str:
	if not isinstance(reason, str) or not reason.strip():
		frappe.throw(_(messages.REASON_NEEDED))
	return reason.strip()


def _write(doc, **values) -> None:
	with writing():
		doc.update(values)
		doc.save(ignore_permissions=True, ignore_version=False)


def _record_undo(doc, why: str) -> None:
	"""Records on an executed decision that the person asking took it back, when and why; for an undo of the app and
	for a voucher posted by hand that was undone where it was posted."""
	_write(doc, undone_by=frappe.session.user, undone_at=now_datetime(), undo_reason=why)


def _rule_and_action(doc, *, released: bool):
	rule = frappe.get_doc(RULE, doc.rule)
	if released and (rule.state != STATES[RuleState.RELEASED] or rule.content_hash != doc.rule_hash):
		frappe.throw(_(messages.RULE_NOT_RELEASED).format(rule.name))
	try:
		action = site_registry.registry().action(rule.action)
	except RegistryError:
		frappe.throw(_(messages.ACTION_UNKNOWN).format(rule.action))
	return rule, action


def _judged(rule, facts, preview) -> tuple[list[tuple[object, CheckResult]], list[tuple[object, object]]]:
	"""Runs the checks of the action and those the rule adds on the stored facts and the preview: the failed checks
	that bar only automation, which a person confirms despite, each with its result; and those that refuse, each with
	its result, or None for a check that raised or answered with something that is no check result, which refuses
	whatever its class."""
	registry = site_registry.registry()
	names = set(parse_checks(rule.checks)) | {check.name for check in registry.checks_for(rule.action)}
	despite, refused = [], []
	for name in sorted(names):
		try:
			check = registry.check(name)
		except RegistryError:
			frappe.throw(_(messages.CHECK_UNKNOWN).format(name))
		try:
			result = check.evaluate(facts, preview)
		except Exception:
			result = None
		if isinstance(result, CheckResult) and result.passed:
			continue
		if isinstance(result, CheckResult) and check.confirmation_only:
			despite.append((check, result))
		else:
			refused.append((check, result))
	return despite, refused


def _read(doc, results) -> list[dict[str, str]]:
	"""Check results as the person reads them, in the language of the user."""
	registry = site_registry.registry()
	return checks_read(doc.as_dict(), results, registry, _formatter())


def _failed(refused) -> list[CheckResult]:
	return [
		result if isinstance(result, CheckResult) else CheckResult(check.name, False, Reason("check_error"))
		for check, result in refused
	]


def _check(doc, rule, facts, preview) -> list[tuple[object, dict[str, str]]]:
	"""The checks a person confirms despite, each with what the decision records of it: its name, reason and the
	sentence the person read. Refuses when a check that protects the books fails, raises or answers with something
	that is no check result."""
	despite, refused = _judged(rule, facts, preview)
	if refused:
		said = "; ".join(f"{item['title']}: {item['text']}" for item in _read(doc, _failed(refused)))
		frappe.throw(_(messages.CHECKS_FAILED).format(said))
	read = _read(doc, [result for _check, result in despite])
	return [
		(
			check,
			{
				"check": result.check,
				"code": result.reason.code,
				"detail": result.reason.detail,
				"text": item["text"],
			},
		)
		for (check, result), item in zip(despite, read, strict=True)
	]


def _remedies(despite, chosen: Mapping[str, object]) -> list:
	"""The remedies the person chose, each with its check and values; refuses one that no failed check offers."""
	offered = {check.name: check for check, _record in despite if check.remedy is not None}
	unknown = sorted(set(chosen) - set(offered))
	if unknown:
		frappe.throw(_(messages.REMEDY_NOT_OFFERED).format(", ".join(unknown)))
	return [
		(offered[name], values if isinstance(values, Mapping) else {})
		for name, values in sorted(chosen.items())
	]


def _carry_out(action, preview, draft: tuple[str, str] | None, user: str):
	"""What a person's confirmation executes: the action itself, or, for an action that works on a draft, the
	submission of its draft as it stands, which is refused once the draft is no longer open or a person changed it,
	because what a person corrected is submitted from the draft itself; a proposal without a draft makes it first."""
	if action.draft is None:
		return action.execute(freeze(preview))
	if draft is None:
		return action.draft.submit(action.draft.prepare(freeze(preview), None))
	state, changed = draft_stand(draft, user)
	if state != DraftState.OPEN:
		frappe.throw(_(messages.DRAFT_NOT_OPEN).format(_(draft[0]), draft[1]))
	if changed:
		frappe.throw(_(messages.DRAFT_CHANGED).format(_(draft[0]), draft[1]))
	return action.draft.submit({"doctype": draft[0], "name": draft[1]})


def _execute(doc, rule, action, preview, remedies: Mapping[str, object] | None = None, **review) -> None:
	"""Executes a preview as the acting user and records it with the review of the person, the checks the person
	confirmed it despite, and what the remedies the person chose created as the person, all or nothing."""
	person = frappe.session.user
	facts = restore(json.loads(doc.facts or "{}"))
	despite = _check(doc, rule, facts, preview)
	chosen = _remedies(despite, remedies or {})
	user = acting_user(doc.company)
	frappe.db.savepoint(SAVEPOINT)
	try:
		remedied = []
		for check, values in chosen:
			created = check.remedy.apply(freeze(facts), freeze(preview), values)
			try:
				created_type, created_name = document_reference(created)
			except ValueError:
				frappe.throw(_(messages.REFERENCE_INVALID))
			remedied.append({"check": check.name, "doctype": created_type, "name": created_name})
		draft = draft_of(doc.as_dict())
		with _as(user):
			reference = _carry_out(action, preview, draft, user)
		try:
			result_type, result_document = document_reference(reference)
		except ValueError:
			frappe.throw(_(messages.REFERENCE_INVALID))
		_write(
			doc,
			executed=1,
			result_type=result_type,
			result_document=result_document,
			**({"compared_type": None, "compared_document": None} if draft else {}),
			reviewed_by=person,
			reviewed_at=now_datetime(),
			review_reason=confirmation_record([record for _check, record in despite], remedied),
			**review,
		)
	except Exception:
		rollback_to(SAVEPOINT)
		raise


@frappe.whitelist()
def confirmation(decision: str) -> dict:
	"""What confirming an open proposal means now, for the dialog of Confirm: the checks the person confirms it
	despite and those that refuse it, each with its title and sentence in the language of the user, and the remedies
	the failed checks offer, by the name of their check. Only reads; the remedies are offered as the person asking."""
	access.only_reviewers()
	doc = frappe.get_doc(DECISION, decision)
	doc.check_permission("read")
	_refuse(confirm_problem(doc.as_dict()))
	rule, _action = _rule_and_action(doc, released=True)
	facts, preview = restore(json.loads(doc.facts or "{}")), restore(json.loads(doc.preview))
	despite, refused = _judged(rule, facts, preview)
	remedies = []
	for check, _result in despite:
		if check.remedy is None:
			continue
		try:
			offered = check.remedy.offer(freeze(facts), freeze(preview))
		except Exception:
			offered = None
		if isinstance(offered, Mapping):
			remedies.append({"check": check.name, **offered})
	return {
		"despite": _read(doc, [result for _check, result in despite]),
		"refused": _read(doc, _failed(refused)),
		"remedies": remedies,
	}


@frappe.whitelist(methods=["POST"])
def confirm(decision: str, remedies: str | None = None) -> None:
	"""Executes the proposed action of an open proposal, despite the checks that bar only automation, and applies the
	remedies the person chose, given as a JSON object of the values of each by the name of its check."""
	doc = _locked(decision)
	_refuse_open(doc)
	try:
		chosen = json.loads(remedies) if remedies else {}
	except ValueError:
		chosen = None
	if not isinstance(chosen, dict):
		frappe.throw(_(messages.REMEDIES_INVALID))
	rule, action = _rule_and_action(doc, released=True)
	parameter_links.refuse_execution(action.parameters, rule.name, doc.company)
	try:
		_execute(
			doc, rule, action, restore(json.loads(doc.preview)), chosen, review=REVIEWS[Review.CONFIRMED]
		)
	except CaseChanged as changed:
		_evaluate_again(doc, changed)


def _evaluate_again(doc, changed: CaseChanged) -> None:
	"""A confirmation whose case changed since the proposal: nothing is executed, the case is evaluated again in a new
	generation as the acting user of the company, as the sweep schedules it, and the person is told so, to confirm the
	new proposal with its new figures. The draft of the proposal goes first: it may hold what makes the document a case,
	such as the file of a receipt, and the new evaluation would take it for a document booked before."""
	from automatisierungsbote import engine

	draft = draft_of(doc.as_dict())
	if draft:
		release_draft(doc.name, draft, doc.company, why=messages.DRAFT_DISCARD_CHANGED)
	with _as(acting_user(doc.company)):
		engine._schedule_again(site_registry.registry(), doc)
	frappe.msgprint(_(messages.CASE_CHANGED).format(changed.code, str(changed)), indicator="orange")


@frappe.whitelist(methods=["POST"])
def change(decision: str, values: str) -> None:
	"""Executes the action of an open proposal with the person's own values in place of the rule's parameters;
	the proposed preview stays as it was, and the own values are recorded beside it."""
	doc = _locked(decision)
	_refuse_open(doc)
	try:
		own = parse_object(values) if isinstance(values, str) else None
	except StoredValueError:
		own = None
	if not own:
		frappe.throw(_(messages.VALUES_INVALID))
	rule, action = _rule_and_action(doc, released=True)
	if action.draft is not None:
		frappe.throw(_(messages.DRAFT_CHANGE_REFUSED))
	parameter_links.refuse_execution(action.parameters, rule.name, doc.company, own)
	facts = restore(json.loads(doc.facts or "{}"))
	try:
		parameters = with_rule(
			parse_object(rule.parameters) | own,
			RuleRef(rule.rule_key, rule.version, rule.content_hash),
			doc.company,
			rule.answer_as if rule.prompt_template else None,
		)
		preview = action.build(freeze(facts), parameters)
		canonical_json(preview)
	except CanonicalError, TypeError, ValueError:
		frappe.throw(_(messages.PREVIEW_INVALID))
	_execute(doc, rule, action, preview, review=REVIEWS[Review.CHANGED], review_values=canonical_json(own))


@frappe.whitelist(methods=["POST"])
def change_preview(decision: str, values: str) -> dict:
	"""The remark of the voucher that Change would post with the person's own values, for the dialog to show before
	anything is posted, or the problem in the language of the user. It builds the action as Change does and writes
	nothing."""
	access.only_reviewers()
	doc = frappe.get_doc(DECISION, decision)
	doc.check_permission("read")
	try:
		own = parse_object(values) if isinstance(values, str) else None
	except StoredValueError:
		own = None
	if own is None:
		return {"remark": None, "problem": _(messages.VALUES_INVALID)}
	rule, action = _rule_and_action(doc, released=False)
	facts = restore(json.loads(doc.facts or "{}"))
	try:
		parameters = with_rule(
			parse_object(rule.parameters) | own,
			RuleRef(rule.rule_key, rule.version, rule.content_hash),
			doc.company,
			rule.answer_as if rule.prompt_template else None,
		)
		preview = action.build(freeze(facts), parameters)
		stored = canonical_json(preview)
	except CanonicalError, TypeError, ValueError:
		return {"remark": None, "problem": _(messages.PREVIEW_INVALID)}
	remark = proposal_remark(
		{**doc.as_dict(), "preview": stored}, site_registry.registry(), _formatter(), rule.action
	)
	return {"remark": remark, "problem": None if remark else _(messages.PREVIEW_INVALID)}


@frappe.whitelist(methods=["POST"])
def reject(decision: str, reason: str) -> None:
	"""Rejects an open proposal or candidate with a reason; nothing is executed, and the document stays for a
	person to handle. The draft of a proposal is discarded when nobody changed it, and stays with the decision when
	somebody did; a draft that cannot be discarded stays too, and the person is told which and why."""
	doc = _locked(decision)
	_refuse(reject_problem(doc.as_dict()))
	draft = draft_of(doc.as_dict())
	_write(
		doc,
		review=REVIEWS[Review.REJECTED],
		reviewed_by=frappe.session.user,
		reviewed_at=now_datetime(),
		review_reason=_reason(reason),
	)
	if draft:
		refused: list[str] = []
		release_draft(doc.name, draft, doc.company, why=messages.DRAFT_DISCARD_REJECTED, refused=refused)
		if refused:
			url = get_url_to_form(*draft)
			link = f'<a href="{url}">{escape_html(draft[1])}</a>'
			frappe.msgprint(
				_(messages.DRAFT_NOT_DISCARDED).format(
					link, escape_html(strip_html_tags(refused[0]).strip().rstrip("."))
				),
				indicator="orange",
			)


@frappe.whitelist(methods=["POST"])
def undo(decision: str, reason: str) -> None:
	"""Takes an executed decision back with the action's undo, as the acting user, and records who, when and why."""
	doc = _locked(decision)
	_refuse(undo_problem(doc.as_dict()))
	why = _reason(reason)
	_rule, action = _rule_and_action(doc, released=False)
	user = acting_user(doc.company)
	with _as(user):
		action.undo({"doctype": doc.result_type, "name": doc.result_document}, why)
	_record_undo(doc, why)


@frappe.whitelist()
def verify(decision: str) -> dict:
	"""Whether a stored decision is as it was made: its digest and every field it was made with against its
	canonical form, with a translated sentence for each problem."""
	doc = frappe.get_doc(DECISION, decision)
	doc.check_permission("read")
	problems = verify_stored(doc.as_dict(), [row.as_dict() for row in doc.checks])
	return {
		"valid": not problems,
		"problems": [
			{
				"code": problem.code,
				"field": problem.field,
				"text": _(messages.INTEGRITY_PROBLEMS[problem.code]).format(
					_(doc.meta.get_label(problem.field)) if problem.field else ""
				),
			}
			for problem in problems
		],
	}


def _gone(doctype: str | None, name: str | None) -> bool:
	"""Whether a compared document is cancelled or deleted, which allows another comparison."""
	if not doctype or not name:
		return False
	if not frappe.db.exists("DocType", doctype) or not frappe.db.exists(doctype, name):
		return True
	return frappe.get_meta(doctype).is_submittable and frappe.db.get_value(doctype, name, "docstatus") == 2


def record_shadow_comparison(
	decision: str, agreed: bool, *, basis: Reason, compared_with: Mapping[str, str] | None = None
) -> None:
	"""Records whether what the rule of a shadow decision would have done agreed with what was done, on the basis of
	a reason and the document it was compared with; for the engine and the packs, not for the desk or REST.

	A decision is compared once. The same comparison again changes nothing; another result is refused unless the
	document it was compared with has been cancelled or deleted since."""
	if not isinstance(agreed, bool) or not isinstance(basis, Reason):
		frappe.throw(_(messages.COMPARISON_INVALID))
	compared = None
	if compared_with is not None:
		try:
			compared = document_reference(compared_with)
		except ValueError:
			frappe.throw(_(messages.COMPARISON_INVALID))
		if not (frappe.db.exists("DocType", compared[0]) and frappe.db.exists(*compared)):
			frappe.throw(_(messages.COMPARED_MISSING))
	if not frappe.db.get_value(DECISION, decision, "name", for_update=True):
		frappe.throw(_("{0} {1} not found").format(_(DECISION), decision), frappe.DoesNotExistError)
	doc = frappe.get_doc(DECISION, decision)
	problem = comparison_problem(
		doc.as_dict(),
		agreed,
		basis.code,
		compared,
		previous_gone=_gone(doc.compared_type, doc.compared_document),
	)
	if problem == "unchanged":
		return
	if problem:
		frappe.throw(_(messages.COMPARISON_PROBLEMS[problem]))
	_write(
		doc,
		shadow_agreement=AGREEMENTS[agreed],
		comparison_basis=basis.code,
		compared_type=compared[0] if compared else None,
		compared_document=compared[1] if compared else None,
		compared_at=now_datetime(),
	)


def withdraw_shadow_comparison(decision: str, basis: Reason) -> None:
	"""Takes back the comparison of a shadow decision whose compared document has been cancelled or deleted since,
	with the reason the comparer gives now, so that the decision is compared again and the hit-rate gate does not
	count the old result meanwhile; for the engine, not for the desk or REST. A decision without a comparison stays
	as it is; one whose compared document stands is refused."""
	if not isinstance(basis, Reason):
		frappe.throw(_(messages.COMPARISON_INVALID))
	if not frappe.db.get_value(DECISION, decision, "name", for_update=True):
		frappe.throw(_("{0} {1} not found").format(_(DECISION), decision), frappe.DoesNotExistError)
	doc = frappe.get_doc(DECISION, decision)
	problem = withdrawal_problem(doc.as_dict(), previous_gone=_gone(doc.compared_type, doc.compared_document))
	if problem == "unchanged":
		return
	if problem:
		frappe.throw(_(messages.COMPARISON_PROBLEMS[problem]))
	_write(
		doc,
		shadow_agreement=AGREEMENTS[None],
		comparison_basis=basis.code,
		compared_type=None,
		compared_document=None,
		compared_at=now_datetime(),
	)


def _formatter() -> Formatter:
	"""How the site writes texts, dates and numbers for the person asking: Frappe's translation and date formats, and
	the number format of the system settings, with an amount always to at least two places and never rounded."""
	number_format = frappe.db.get_default("number_format") or "#,###.##"
	decimal, group, _places = NUMBER_FORMAT_MAP.get(number_format, NUMBER_FORMAT_MAP["#,###.##"])
	decimal = decimal or ("," if group == "." else ".")

	def number(value):
		return number_text(value, decimal=decimal, group=group, indian=number_format == INDIAN)

	found: dict[Reference, Found | None] = {}

	def find(reference: Reference) -> Found | None:
		if reference not in found:
			found[reference] = _find(reference)
		return found[reference]

	return Formatter(translate=_, day=formatdate, moment=format_datetime, number=number, find=find)


def _find(reference: Reference) -> Found | None:
	"""The document a reference names, in the first of its places that has exactly one; None when there is none or the
	user may not read the one there is, so that nothing the user may not read is shown."""
	for doctype, field in reference.places:
		if not frappe.db.exists("DocType", doctype):
			continue
		meta = frappe.get_meta(doctype)
		if field == "name":
			names = [frappe.db.get_value(doctype, reference.value, "name")]
		elif meta.has_field(field):
			filters = {field: reference.value} | ({"docstatus": ["<", 2]} if meta.is_submittable else {})
			names = frappe.get_all(doctype, filters=filters, pluck="name", limit=2)
		else:
			continue
		names = [name for name in names if name]
		if len(names) != 1:
			continue
		name = names[0]
		if not frappe.has_permission(doctype, "read", doc=name):
			return None
		value = name if field == "name" else frappe.db.get_value(doctype, name, field)
		title_field = meta.title_field if reference.titled else None
		title = (
			frappe.db.get_value(doctype, name, title_field) if title_field and title_field != "name" else None
		)
		return Found(doctype, name, str(value), str(title) if title else None)
	return None


def _rule_titles(refs: set[tuple[str, int]]) -> dict[tuple[str, int], str]:
	"""The titles of the rules, by key and version, that the reader may read."""
	if not refs:
		return {}
	rows = frappe.get_list(
		RULE,
		filters={"rule_key": ["in", sorted({key for key, _version in refs})]},
		fields=["rule_key", "version", "title"],
		limit=0,
	)
	return {(row.rule_key, int(row.version)): row.title for row in rows if row.title}


def _person(email: object) -> str | None:
	return get_fullname(email) if isinstance(email, str) and email else None


@frappe.whitelist()
def presentation(decision: str) -> dict:
	"""What a person reads of a decision on its form, in the language of the user: the headline, the document, the
	proposed voucher, why, the checks, what happened and the parameters of the action. It only reads."""
	doc = frappe.get_doc(DECISION, decision)
	doc.check_permission("read")
	rule = frappe.db.get_value(RULE, doc.rule, ["title", "action"], as_dict=True) if doc.rule else None
	later = [row for row in decisions_of(doc.subject_type, doc.subject) if row.generation > doc.generation]
	waiting = doc.name in waiting_names([doc.name])
	circumstances = Circumstances(
		action=rule.action if rule else None,
		rule_title=rule.title if rule else None,
		reviewed_by=_person(doc.reviewed_by),
		undone_by=_person(doc.undone_by),
		compared=_compared_view(doc),
		rule_titles=_rule_titles(named_rules(doc.as_dict())),
		settled=not waiting and _awaits_review(doc),
		**_superseding(later),
	)
	view = present(
		doc.as_dict(),
		[row.as_dict() for row in doc.checks],
		site_registry.registry(),
		_formatter(),
		circumstances,
	)
	link = dict(view["document"]["link"])
	link["label"], link["readable"] = _subject_label(doc.subject_type, doc.subject)
	view = {**view, "document": {**view["document"], "link": link}}
	return {**view, "waiting": waiting, "rule_from_decision": rule_from_decision(doc)}


def _superseding(later: list) -> dict[str, object]:
	"""What the circumstances of a decision say of the later decisions about its document: the one that supersedes
	it, a decision by hand before any other, and whether a person took it by hand, when the reader may read it;
	otherwise only that one supersedes it, without its name."""
	if not later:
		return {}
	by_hand = [row.name for row in later if row.origin == PERSON]
	name = by_hand[0] if by_hand else later[-1].name
	if not frappe.has_permission(DECISION, "read", doc=name):
		return {"superseded": True}
	return {"superseded_by": name, "superseded_by_hand": bool(by_hand)}


def _subject_label(doctype: str, name: str) -> tuple[str | None, bool]:
	"""What a person calls the document a decision is about, and whether the reader may open it: a file by its file
	name, since its name is a random key; any other document by its name, so no label; nothing for a reader who may
	not read it."""
	if not (doctype and name and frappe.db.exists(doctype, name)):
		return None, False
	if not frappe.has_permission(doctype, "read", doc=name):
		return None, False
	label = frappe.db.get_value(doctype, name, "file_name") if doctype == "File" else None
	return (str(label) if label else None), True


def _awaits_review(row) -> bool:
	"""Whether a decision by its own fields would wait for a person: a proposal or candidate in the mode Proposal,
	neither executed nor handled. Whether it does depends on its document too (`waiting_names`)."""
	return (
		row.mode == MODES[Mode.PROPOSAL]
		and row.outcome in WAITING_OUTCOMES
		and not row.executed
		and not row.review
	)


def _comparer(subject_type: str):
	registry = site_registry.registry()
	for trigger in registry.triggers_of(subject_type):
		try:
			comparer = registry.comparer_for(trigger.name)
		except RegistryError:
			continue
		if comparer is not None:
			return comparer
	return None


def _readable(doctype: object, name: object) -> bool:
	return (
		isinstance(doctype, str)
		and isinstance(name, str)
		and bool(doctype)
		and bool(name)
		and bool(frappe.db.exists("DocType", doctype))
		and bool(frappe.db.exists(doctype, name))
		and frappe.has_permission(doctype, "read", doc=name)
	)


def _compared_view(doc):
	"""The voucher a person posted for a disagreeing shadow decision as the comparer describes it, for a user who may
	read it; None otherwise or when the comparer fails."""
	if doc.shadow_agreement != AGREEMENTS[False] or not _readable(doc.compared_type, doc.compared_document):
		return None
	comparer = _comparer(doc.subject_type)
	if comparer is None or comparer.describe is None:
		return None
	try:
		return comparer.describe(doc.compared_type, doc.compared_document)
	except Exception:
		return None


@frappe.whitelist()
def later_decision(decision: str) -> str | None:
	"""The latest evaluation of the decision's document after it, when the user may read it; None while there is
	none. The form asks it after Evaluate Again."""
	doc = frappe.get_doc(DECISION, decision)
	doc.check_permission("read")
	later = latest_after(decisions_of(doc.subject_type, doc.subject), doc.generation)
	return later if later and frappe.has_permission(DECISION, "read", doc=later) else None


def _suggested_action(doc) -> Suggestion | None:
	"""The action, and the parameters, the document a person posted for the decision's subject suggests, as the
	comparer tells it."""
	comparer = _comparer(doc.subject_type)
	if comparer is None or comparer.suggest is None:
		return None
	try:
		suggested = comparer.suggest(frappe.get_doc(doc.subject_type, doc.subject))
	except Exception:
		return None
	if isinstance(suggested, str):
		return Suggestion(suggested)
	return suggested if isinstance(suggested, Suggestion) and isinstance(suggested.action, str) else None


def _of_fallback(doc) -> bool:
	"""Whether the decision is one of a rule whose action is a fallback, such as a proposal from history."""
	action = frappe.db.get_value(RULE, doc.rule, "action") if doc.rule else None
	try:
		return bool(action) and site_registry.registry().action(action).fallback
	except RegistryError:
		return False


def rule_from_decision(doc) -> bool:
	"""Whether a rule may be made from the decision: one on which no rule matched, one whose document a person posted,
	and one of a fallback rule, whose proposal says what such rows received before."""
	return (
		doc.outcome in (OUTCOMES[Outcome.NONE], OUTCOMES[Outcome.CANDIDATE])
		or bool(doc.compared_document)
		or _of_fallback(doc)
	)


@frappe.whitelist()
def rule_draft(decision: str) -> dict:
	"""The fields of a new draft of a rule of the decision's company made from a decision on which no rule matched, or
	whose document a person posted: its trigger, the conditions that identify the case, the action a posted voucher
	suggests, the mode Shadow and a key, with notes for the person in the language of the user. For the reviewer and the
	manager, with the right to read the decision and to create rules of the company; it reads and saves nothing else."""
	access.only_reviewers()
	doc = frappe.get_doc(DECISION, decision)
	doc.check_permission("read")
	rule = frappe.new_doc(RULE)
	rule.company = doc.company
	if not frappe.has_permission(RULE, "create", doc=rule):
		raise frappe.PermissionError
	if not rule_from_decision(doc):
		frappe.throw(_(messages.RULE_DRAFT_REFUSED))
	registry = site_registry.registry()
	trigger = None
	if doc.rule:
		name = frappe.db.get_value(RULE, doc.rule, "rule_trigger")
		trigger = next((item for item in registry.triggers_of(doc.subject_type) if item.name == name), None)
	if trigger is None:
		triggers = registry.triggers_of(doc.subject_type)
		trigger = next(
			(item for item in triggers if item.identity is not None), triggers[0] if triggers else None
		)
	if trigger is None:
		frappe.throw(_(messages.RULE_DRAFT_NO_TRIGGER).format(_(doc.subject_type)))
	try:
		facts = restore(json.loads(doc.facts or "{}"))
	except ValueError, StoredValueError:
		facts = {}
	suffix = key_suffix(frappe.db.get_value("Company", doc.company, "abbr"))
	taken = frappe.get_all(
		RULE, filters={"rule_key": ["like", f"{trigger.name.split('.')[0]}.%"]}, pluck="rule_key"
	)
	suggested = _suggested_action(doc)
	draft = draft_rule(
		company=doc.company,
		trigger=trigger,
		facts=facts if isinstance(facts, Mapping) else {},
		facts_declared=registry.facts(trigger.name),
		action=suggested.action if suggested else None,
		parameters=suggested.parameters if suggested else None,
		suffix=suffix,
		taken=frozenset(taken),
	)
	formatter = _formatter()
	return draft | {"notes": [render(note, formatter) for note in draft["notes"]]}


def _names(names: object) -> list[str]:
	try:
		value = json.loads(names) if isinstance(names, str) else names
	except ValueError:
		value = None
	if (
		not isinstance(value, list)
		or len(value) > SUMMARY_LIMIT
		or not all(isinstance(name, str) for name in value)
	):
		frappe.throw(_(messages.SUMMARIES_INVALID).format(SUMMARY_LIMIT))
	return value


@frappe.whitelist()
def summaries(names: str) -> list[dict]:
	"""The summary of each named decision the user may read, for the rows of one page of the list: one call per page,
	at most SUMMARY_LIMIT names; a decision the user may not read is left out."""
	frappe.has_permission(DECISION, "read", throw=True)
	wanted = _names(names)
	if not wanted:
		return []
	rows = frappe.get_list(
		DECISION,
		filters={"name": ["in", wanted]},
		fields=[
			"name",
			"subject_type",
			"subject",
			"generation",
			"facts",
			"rule",
			"rule_key",
			"outcome",
			"mode",
			"executed",
			"review",
			"undone_at",
			"shadow_agreement",
		],
		limit=SUMMARY_LIMIT,
	)
	rules = sorted({row.rule for row in rows if row.rule})
	titles = dict(
		frappe.get_all(RULE, filters={"name": ["in", rules]}, fields=["name", "title"], as_list=True)
		if rules
		else []
	)
	registry, formatter = site_registry.registry(), _formatter()
	waiting = waiting_names([row.name for row in rows if _awaits_review(row)])
	return [
		summarise(row, registry, formatter, titles.get(row.rule), _list_circumstances(row, waiting))
		for row in rows
	]


def _list_circumstances(row, waiting: set[str]) -> Circumstances:
	"""What the list needs beyond the fields of a decision that would wait: the later decision that supersedes it, and
	whether its document no longer waits."""
	if not _awaits_review(row) or row.name in waiting:
		return Circumstances()
	later = [item for item in decisions_of(row.subject_type, row.subject) if item.generation > row.generation]
	if later:
		return Circumstances(**_superseding(later))
	return Circumstances(settled=True)
