"""The engine: what turns a submitted document into an evaluation, a recorded decision and, where a rule is certain
and automatic, an executed action.

- `on_document_event` is the one wildcard hook (hooks.doc_events) for the events of `ENGINE_EVENTS`. It looks up the
  triggers of the document type, asks their filters, reads the settings of the document's company and, when the
  document is in scope, schedules the job for after the commit. It never raises and never writes: whatever fails,
  the submit that runs it goes on, and a transport service that inserts and submits in one request gets its answer.
- `evaluate` is the job. It runs as the acting user of the company, locks the document, evaluates it with the core
  (`core.evaluation`), with the model adapter (`flow_adapter`) for a rule with a model step, records the decision
  through `decisions.record` and executes the action when the verdict says so, unless a document the rule's link
  parameters name no longer fits (`parameter_links`). Every call into a pack runs in a
  savepoint of its own; the decision and the execution share one, so that a failed execution leaves no half of it
  behind and the decision becomes a proposal with the error as its reason.
  An action that works on a draft (`registry.Draft`) has its draft made when the decision is recorded, in the modes
  Proposal and Automatic, and submitted only in the mode Automatic when every check passed; a draft an earlier
  evaluation made is prepared again in place when nobody changed it and left as it is when somebody did
  (`core.drafts`), and a draft the case no longer has a use for is discarded when nobody changed it.
  The job never raises: an error of the engine itself rolls back what the job did and leaves an Error Log entry
  with ids only.
- `sweep` runs every 15 minutes (hooks.scheduler_events). It schedules the first evaluation of every document a
  trigger applies to that has no decision yet, and the next evaluation of every document whose latest decision is a
  decision by hand that was undone, oldest first and in bounded batches; it evaluates again the documents
  whose latest decision is open (`_recheck`), without writing, and records the next generation only when the result
  differs in substance (`core.recheck`); and it asks the comparers of the packs about shadow decisions that are not
  compared yet, and again about those whose compared document is gone; and it settles the decisions whose draft a
  person submitted, deleted or cancelled (`_settle_drafts`).
- `reevaluate` is for the reviewer and the manager in the desk, `run_sweep` and `health` for the manager.

A generation is the count of the evaluations of one document. The hook and the sweep ask for generation 1 of a
document without a decision, and the sweep for the generation after the highest one of a document handed back to the
engine by the undo of a decision by hand; a manager asking for the document to be evaluated again, and the sweep looking again at
an open decision, ask for the generation after the highest one recorded. A job for a generation that has a decision
records nothing, so a retry or a second worker never records twice; the unique index of the decision log holds this
even when two workers race.

The log of the engine holds one line per event with ids, classes, codes and counts only (`core.evaluation.log_line`);
the facts, the preview and the details of the reasons are in the decision and never in the log."""

import json
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from functools import partial

import frappe
from frappe import _
from frappe.permissions import has_user_permission
from frappe.query_builder.functions import Max
from frappe.utils import add_to_date, getdate, now_datetime, strip_html
from pypika.terms import Criterion

from automatisierungsbote import (
	access,
	decisions,
	flow_adapter,
	fresh,
	messages,
	parameter_links,
	rules,
	site_registry,
)
from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings import (
	acting_user,
	model_of,
	unreadable_account,
)
from automatisierungsbote.core import provider_retry
from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.decision import Decision, StoredCall, Subject
from automatisierungsbote.core.drafts import DraftState, Step, plan, rejection
from automatisierungsbote.core.evaluation import (
	ENGINE_EVENTS,
	FAILED_STEPS,
	FAILURE_CODES,
	Case,
	Evaluated,
	ReleasedRule,
	StepFailed,
	compare_shadow,
	evaluate_case,
	isolated,
	log_line,
	withheld,
)
from automatisierungsbote.core.jobs import exhausted, job_limits, question_seconds
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import Outcome
from automatisierungsbote.core.questions import TIMEOUT_LIMIT
from automatisierungsbote.core.recheck import differs, rechecked
from automatisierungsbote.core.refusal import ActionUnavailable
from automatisierungsbote.core.registry import MAX_READINGS, Action, Kind, Registry, RegistryError, Trigger
from automatisierungsbote.core.results import Comparison, Reason
from automatisierungsbote.core.rules import RuleRef, condition_fact_types
from automatisierungsbote.core.setups import parse as parse_setups
from automatisierungsbote.records.conditions import ConditionRow, to_conditions
from automatisierungsbote.records.decisions import (
	PERSON,
	document_reference,
	next_generation,
	recheck_problem,
	reevaluation_problem,
)
from automatisierungsbote.records.reports import last_mode_change
from automatisierungsbote.records.rules import model_step_of, rule_from_fields, rule_name
from automatisierungsbote.records.settings import scope_problem
from automatisierungsbote.records.values import (
	AGREEMENTS,
	MODES,
	OUTCOMES,
	STATES,
	StoredValueError,
	from_stored,
	restore,
)
from automatisierungsbote.rules import CONTENT_FIELDS
from automatisierungsbote.transactions import rollback_to

JOB = "automatisierungsbote.engine.evaluate"
DECISION = "Automation Decision"
RULE = "Automation Rule"
SETTINGS = "Automation Company Settings"
ERROR_TITLE = "Automatisierungsbote evaluation"
"""The title of the Error Log entries of the engine, which hold ids only."""
SWEEP_BATCH = 100
REOPEN_PAGES = 10
"""How many pages of `SWEEP_BATCH` decisions `_reopen_final` reads past those it already scheduled for the same rule
version, at most, per pass."""
REOPENED_KEY = "automatisierungsbote:reopened:{decision}:{version}"
"""The cache key of a final decision `_reopen_final` scheduled for a rule version; it is kept as long as the second look
reaches back (`RECHECK_DAYS`)."""
"""How many documents of one trigger and company the sweep schedules at most each time."""
SCAN_FACTOR = 5
"""How many more documents the sweep reads than it schedules, for those the trigger's filter rejects."""
COMPARISON_BATCH = 100
"""How many shadow decisions the sweep compares at most each time."""
HEALTH_LIMIT = 10000
"""Up to how many documents without a decision the health counts per company and trigger, and how many open
decisions past the age limit per company."""
RECHECK_BATCH = 25
"""How many open decisions of one company the sweep evaluates again at most each time."""
RECHECK_DAYS = 60
"""For how many days after the first evaluation of a document the sweep looks again at its open decision. What a
document waits for usually arrives within the month after it: the other leg of a transfer, the invoice a payment
pays, the posting of a liability, the IBAN entered on a party, a period opened again at the closing of the month.
Sixty days cover that month and the closing after it; a decision still open then waits for a person, and the sweep
does not evaluate it every quarter of an hour for ever."""
SWEEP_SECONDS = 90
"""For how long one sweep looks at open decisions again, over all companies: a look may wait for another system, and the
job of the sweep is stopped after 300 seconds. A look that has begun is finished; the next sweep goes on after it."""
CLOCK = time.monotonic
"""The clock of that limit; a test replaces it."""
RECHECK_CURSOR = "automatisierungsbote:recheck:{company}"
"""The cache key of where the second look of the sweep stopped in a company; losing it starts again from the
oldest."""
MODE_CHANGE_JOB = "automatisierungsbote.engine.evaluate_after_mode_change"
MODE_CHANGE_CURSOR = "automatisierungsbote:mode_change:{company}"
"""The cache key of where the evaluation after a change of mode stopped in a company, and the job id of the pass
scheduled right after the change; losing the key starts again from the oldest."""
# What a second look at an open decision came to: skipped (locked, no longer open, out of scope, or it needs a
# model step), the same result again, or a change that was recorded.
SKIPPED, SAME, CHANGED = "skipped", "same", "changed"
ATTEMPTS_KEY = "automatisierungsbote:attempts:{subject_type}:{subject}:{generation}"
ATTEMPTS_SECONDS = 86400
LOST_RETRIES = 2
"""How often the job of a generation that lost to another transaction (a deadlock, a lock wait timeout) is scheduled
again before it is logged as a failure in the Error Log, where a person sees it."""
"""The cache key of how often the job of a generation of a document has started and not ended, and for how long the
count is kept: after a day the sweep takes the document up again."""
SUBMITTED = {"on_submit": 1}
"""The docstatus a document has after the event of a trigger, where the event decides it."""
GATE_KEY = "automatisierungsbote:gate:{rule}:{hash}:{models}"
GATE_SECONDS = 300
"""The cache key of whether the hit-rate gate is met for a rule version and the set of models of its company, and
for how long the answer is kept."""
SETTINGS_FIELDS = (
	"evaluation_enabled",
	"evaluate_from",
	"automatic_allowed",
	"model_steps_allowed",
	"second_model",
	"model_setup",
)

# Savepoints of the steps of the job, the hook and the sweep.
HOOK = "automatisierungsbote_hook"
JOB_STEP = "automatisierungsbote_job"
STEP = "automatisierungsbote_step"
RECORD = "automatisierungsbote_record"
SWEEP = "automatisierungsbote_sweep"
RECHECK = "automatisierungsbote_recheck"
MODE_CHANGE = "automatisierungsbote_mode_change"
COMPARE = "automatisierungsbote_compare"
SHADOWS = "automatisierungsbote_shadows"
DRAFT = "automatisierungsbote_draft"
SETTLE = "automatisierungsbote_settle"


def _logger():
	return flow_adapter.logger()


def _log(event: str, **fields: object) -> None:
	"""One line of the log; writing it never fails anything."""
	with suppress(Exception):
		_logger().info(log_line(event, **fields))


def _key(subject_type: object, subject: object) -> str:
	return f"{subject_type}:{subject}"


@contextmanager
def _as(user: str) -> Iterator[None]:
	"""Runs the job as the acting user of the company, which acting_user() has just checked; the user the job ran
	as before is restored whatever happens."""
	before = frappe.session.user
	frappe.set_user(user)  # nosemgrep: frappe-setuser -- the checked acting user, restored below
	try:
		yield
	finally:
		frappe.set_user(before)  # nosemgrep: frappe-setuser -- restores the user the job ran as


def _drop_messages(count: int) -> None:
	"""Drops the messages a refused call left for the user of the request; the job reports through its records."""
	log = getattr(frappe.local, "message_log", None)
	if log is not None:
		del log[count:]


def _message_count() -> int:
	return len(getattr(frappe.local, "message_log", None) or [])


# The hook


def on_document_event(doc, method: str | None = None) -> None:
	"""The wildcard hook of hooks.doc_events: schedules the evaluation of a document a trigger applies to, after
	the commit. Never raises into the request it runs in, except a deadlock: the database has then ended the
	transaction of the request, and the request must not go on as if what it wrote still stood."""
	try:
		_schedule(doc, method or "")
	except frappe.QueryDeadlockError:
		raise
	except Exception as error:
		_log(
			"hook_failed",
			subject=_key(getattr(doc, "doctype", ""), getattr(doc, "name", "")),
			error=type(error).__name__,
		)


def _schedule(doc, event: str) -> None:
	triggers = _applying(site_registry.registry(), doc, (event,), check=None)
	if not triggers:
		return
	company, day = _scope_of(doc, triggers[0])
	if not company or not _wanted(triggers, company):
		return
	frappe.db.savepoint(HOOK)
	try:
		settings = frappe.db.get_value(SETTINGS, company, list(SETTINGS_FIELDS), as_dict=True)
	except Exception:
		rollback_to(HOOK)
		raise
	frappe.db.release_savepoint(HOOK)
	if scope_problem(settings, day) is None:
		_enqueue_after_commit(doc.doctype, doc.name, 1)


def _applying(registry: Registry, doc, events, *, check) -> tuple[Trigger, ...]:
	"""The triggers of the document type and the events whose filter takes the document, by name. With `check`, a
	filter that raises is taken as one that does not apply; without, its error goes to the caller."""
	found = []
	for event in events:
		for trigger in registry.triggers_for(doc.doctype, event):
			if check is None:
				applies = trigger.applies(doc)
			else:
				try:
					applies = check("trigger", partial(trigger.applies, doc))
				except StepFailed:
					applies = False
			if applies is True:
				found.append(trigger)
	return tuple(sorted(found, key=lambda trigger: trigger.name))


def _wanted(triggers, company: str) -> tuple[Trigger, ...]:
	"""The triggers of a document that make it a case in the company: each, but one whose documents are cases only with
	a rule (`Trigger.only_with_rule`) while a released rule of the company on it is not off."""
	return tuple(
		trigger
		for trigger in triggers
		if not trigger.only_with_rule
		or frappe.db.exists(
			RULE,
			{
				"company": company,
				"rule_trigger": trigger.name,
				"docstatus": 1,
				"state": STATES[RuleState.RELEASED],
				"mode": ["!=", MODES[Mode.OFF]],
			},
		)
	)


def _scope_of(doc, trigger: Trigger) -> tuple[str | None, object]:
	"""The company and the date of a document as the first trigger that applies names them."""
	company = trigger.company_in(doc)
	value = trigger.date_in(doc)
	try:
		day = getdate(value) if value else None
	except Exception:
		day = None
	return (company if isinstance(company, str) and company else None), day


def job_id(subject_type: str, subject: str, generation: int) -> str:
	return f"automatisierungsbote:evaluate:{subject_type}:{subject}:{generation}"


def _enqueue_after_commit(
	subject_type: str, subject: str, generation: int, reopened: tuple[str, str] | None = None
) -> None:
	"""Schedules the job for after the commit of the transaction; a rollback drops it. The enqueue itself is
	guarded, because a callback that raises after the commit would fail the request that committed. `reopened` is
	the final decision and the rule version the job evaluates it again for (`_reopen_final`)."""
	more = {"reopened": reopened} if reopened else {}
	frappe.db.after_commit.add(partial(_enqueue, subject_type, subject, generation, **more))


def _longest_call(registry: Registry) -> int:
	"""The seconds the model calls of one evaluation may take in all, at most: for each prompt template the time limit
	of its call for each of its readings and each of the models a company may name, and that of the question that
	follows it, where there is one; 0 without a template."""
	return max(
		(
			question_seconds(
				entry.declaration.timeout_seconds,
				len(entry.declaration.effective_readings()),
				_follow_up(registry, entry.declaration),
			)
			for entry in registry.entries(Kind.PROMPT_TEMPLATE)
			if entry.declaration is not None
		),
		default=0,
	)


def _follow_up(registry: Registry, template) -> tuple[int, int] | None:
	"""The time limit of the call and the number of readings of the question that follows a template; the longest a
	question may have where that template cannot be read."""
	if template.then is None:
		return None
	try:
		follow = registry.prompt_template(template.then.template)
	except RegistryError:
		return TIMEOUT_LIMIT, MAX_READINGS
	return follow.timeout_seconds, len(follow.effective_readings())


def _job_limits() -> tuple[str, int]:
	"""The queue and the timeout of an evaluation job. A registry that cannot be read gives the longest limit a call
	may have for each reading and each model, and for the question that follows it, so that the job is not stopped in the middle of a call."""
	try:
		longest = _longest_call(site_registry.registry())
	except Exception:
		longest = question_seconds(TIMEOUT_LIMIT, MAX_READINGS, (TIMEOUT_LIMIT, MAX_READINGS))
	return job_limits(longest)


def _enqueue(
	subject_type: str,
	subject: str,
	generation: int,
	retry: int = 0,
	reopened: tuple[str, str] | None = None,
) -> None:
	try:
		queue, timeout = _job_limits()
		frappe.enqueue(
			JOB,
			queue=queue,
			timeout=timeout,
			# A retry has a job id of its own: the job that schedules it still runs under the first one.
			job_id=job_id(subject_type, subject, generation) + (f":retry{retry}" if retry else ""),
			deduplicate=True,
			subject_type=subject_type,
			subject=subject,
			generation=generation,
			**({"retry": retry} if retry else {}),
			**({"reopened": list(reopened)} if reopened else {}),
		)
	except Exception as error:
		_log(
			"enqueue_failed",
			subject=_key(subject_type, subject),
			generation=generation,
			error=type(error).__name__,
		)


# The job


def evaluate(
	subject_type: str,
	subject: str,
	generation: int = 1,
	retry: int = 0,
	reopened: Sequence[str] | None = None,
) -> str | None:
	"""The job: evaluates one generation of one document and returns the name of the decision it recorded, or None
	when it recorded nothing. Never raises, so that no retry of the queue repeats it blindly and no traceback with
	the values of the case reaches the Error Log. A job that evaluates a final decision again for a rule version
	(`reopened`, `_reopen_final`) and ends without a decision marks it after its commit, so that the sweep passes it
	over for that version; one that fails or never runs does not, and the sweep schedules it again."""
	again = tuple(reopened) if reopened else None
	before = frappe.session.user
	_started(subject_type, subject, generation)
	frappe.db.savepoint(JOB_STEP)
	try:
		decision = _evaluate(subject_type, subject, int(generation))
		if decision is None and again:
			frappe.db.after_commit.add(partial(_mark_reopened, *again))
	except Exception as error:
		rollback_to(JOB_STEP)
		if _lost(error) and int(retry) < LOST_RETRIES:
			# The evaluation a person asked for, or the first one of a document, is not left to a sweep that may never
			# take it up (a final decision, a document the sweep has handed back): it runs again after this job.
			_log(
				"evaluation_lost",
				subject=_key(subject_type, subject),
				generation=generation,
				count=int(retry) + 1,
				error=type(error).__name__,
			)
			frappe.db.after_commit.add(
				partial(
					_enqueue,
					subject_type,
					subject,
					int(generation),
					int(retry) + 1,
					**({"reopened": again} if again else {}),
				)
			)
		else:
			_failed(subject_type, subject, generation, error, logged=int(retry) >= LOST_RETRIES)
		decision = None
	finally:
		frappe.set_user(before)  # nosemgrep: frappe-setuser -- restores the user the job ran as
	_ended(subject_type, subject, generation)
	return decision


def attempts_key(subject_type: str, subject: str, generation: object) -> str:
	return ATTEMPTS_KEY.format(subject_type=subject_type, subject=subject, generation=generation)


def _started(subject_type: str, subject: str, generation: object) -> None:
	"""Counts a start of the job in the cache, where a job that the worker killed leaves it: only that count tells
	the sweep that the job never ended. Never raises."""
	key = attempts_key(subject_type, subject, generation)
	with suppress(Exception):
		count = int(frappe.cache.get_value(key, use_local_cache=False) or 0)
		frappe.cache.set_value(key, count + 1, expires_in_sec=ATTEMPTS_SECONDS)


def _ended(subject_type: str, subject: str, generation: object) -> None:
	"""Clears the count of starts once the job has ended, with a decision, a failure it logged or nothing to do."""
	with suppress(Exception):
		frappe.cache.delete_value(attempts_key(subject_type, subject, generation))


def _exhausted(subject_type: str, subject: str, generation: int) -> bool:
	"""Whether the job of a document has started and not ended too often; a cache that cannot be read counts as no."""
	try:
		return exhausted(
			int(
				frappe.cache.get_value(attempts_key(subject_type, subject, generation), use_local_cache=False)
				or 0
			)
		)
	except Exception:
		return False


def _lost(error: Exception) -> bool:
	"""Whether an evaluation only lost to another transaction, and may pass when it runs again."""
	return isinstance(error, frappe.QueryDeadlockError | frappe.QueryTimeoutError)


def _failed(
	subject_type: str, subject: str, generation: object, error: Exception, logged: bool = False
) -> None:
	"""Logs an evaluation that failed. The Error Log entry keeps the sweep from the document for a day; one that only lost
	to another transaction gets none, so that the next sweep takes the document up, unless `logged`: the job lost as
	often as it is run again (`LOST_RETRIES`), and a person sees it in the Error Log."""
	fields = {"subject": _key(subject_type, subject), "generation": generation, "error": type(error).__name__}
	_log("evaluation_failed", **fields)
	if _lost(error) and not logged:
		return
	with suppress(Exception):
		frappe.log_error(
			title=ERROR_TITLE,
			message=log_line("evaluation_failed", **fields),
			reference_doctype=subject_type if frappe.db.exists("DocType", subject_type) else None,
			reference_name=subject,
		)


def _evaluate(subject_type: str, subject: str, generation: int) -> str | None:
	key = _key(subject_type, subject)
	if generation < 1:
		_log("generation_invalid", subject=key, generation=generation)
		return None
	if not frappe.db.exists("DocType", subject_type) or not frappe.db.get_value(
		subject_type, subject, "name", for_update=True
	):
		_log("subject_missing", subject=key, generation=generation)
		return None
	if frappe.db.exists(
		DECISION, {"subject_type": subject_type, "subject": subject, "generation": generation}
	):
		_log("decision_exists", subject=key, generation=generation)
		return None
	registry = site_registry.registry()
	scope = _scope(registry, subject_type, subject, generation, _log)
	if scope is None:
		return None
	evaluated, used = _evaluated_routed(
		registry, scope, generation, ask=True, previous=_earlier_call(subject_type, subject)
	)
	with _as(used.user):
		return _decide(registry, _waiting(evaluated, subject_type, subject), used.company, key)


def _earlier_codes(subject_type: str, subject: str) -> list[list[str]]:
	"""The reason codes of the latest decisions about a document, the latest first, as many as a case may wait for
	the provider."""
	rows = frappe.get_all(
		DECISION,
		filters={"subject_type": subject_type, "subject": subject},
		fields=["reasons"],
		order_by="generation desc",
		limit=provider_retry.ATTEMPTS,
	)
	found = []
	for row in rows:
		try:
			listed = json.loads(row.reasons or "[]")
		except ValueError:
			listed = []
		found.append([item.get("code") for item in listed if isinstance(item, dict)])
	return found


def _waiting(evaluated: Evaluated, subject_type: str, subject: str) -> Evaluated:
	"""The evaluation with the reason that its case waits for the model provider, or waits no more, where its model
	step failed in a way that may pass (`provider_retry`); otherwise as it is."""
	decision = evaluated.decision
	if provider_retry.transient(decision.reasons) is None:
		return evaluated
	attempt = provider_retry.attempt_of(_earlier_codes(subject_type, subject))
	reason = provider_retry.verdict(decision.reasons, attempt, now_datetime())
	return replace(evaluated, decision=_with_reason(decision, reason))  # type: ignore[arg-type]


@dataclass(frozen=True)
class _Scope:
	"""A document a trigger applies to, in the scope of its company, with the company's settings and acting user."""

	subject_type: str
	subject: str
	document: object
	triggers: tuple[Trigger, ...]
	company: str
	settings: dict
	user: str


def _quiet(event: str, **fields: object) -> None:
	"""The log of a second look by the sweep, which says nothing per document while nothing changes."""


def _scope(
	registry: Registry, subject_type: str, subject: str, generation: int, log, document=None
) -> _Scope | None:
	"""The document in the scope of its company, or None after one line of `log` when no trigger applies to it,
	it is out of the scope of its company, or the company has no valid acting user."""
	key = _key(subject_type, subject)
	document = document or frappe.get_doc(subject_type, subject)
	triggers = _applying(registry, document, ENGINE_EVENTS, check=isolated)
	if not triggers:
		log("not_a_case", subject=key, generation=generation)
		return None
	company, day = _scope_of(document, triggers[0])
	settings = (
		frappe.db.get_value(SETTINGS, company, list(SETTINGS_FIELDS), as_dict=True) if company else None
	)
	triggers = _wanted(triggers, company) if company else triggers
	if not triggers:
		log("not_a_case", subject=key, generation=generation)
		return None
	problem = scope_problem(settings, day)
	if problem:
		log("out_of_scope", subject=key, generation=generation, company=company, reason=problem)
		return None
	count = _message_count()
	try:
		user = acting_user(company)
	except frappe.ValidationError:
		_drop_messages(count)
		log("acting_user_invalid", subject=key, generation=generation, company=company)
		return None
	return _Scope(subject_type, subject, document, triggers, company, settings, user)  # type: ignore[arg-type]


def _evaluated(
	registry: Registry, scope: _Scope, generation: int, *, ask: bool, previous: StoredCall | None = None
) -> Evaluated:
	"""The evaluation of a document in its scope, as the acting user; without `ask`, the case has no way to ask a
	model, so that a model step of the evaluation gets no answer and nothing reaches a model. `previous` is the model
	call of an earlier decision about the document, whose readings are used again where they still fit."""
	model = model_of(scope.company) or ""
	second = scope.settings.second_model or ""  # type: ignore[attr-defined]
	case = Case(
		subject=Subject(scope.subject_type, scope.subject),
		generation=generation,
		triggers=scope.triggers,
		document=scope.document,
		automatic_allowed=bool(scope.settings.automatic_allowed),  # type: ignore[attr-defined]
		model=flow_adapter.identity(model),
		company=scope.company,
		ask=partial(flow_adapter.ask, model, scope.user) if ask else None,
		model_steps_allowed=bool(scope.settings.model_steps_allowed),  # type: ignore[attr-defined]
		second_model=flow_adapter.identity(second),
		second_ask=partial(flow_adapter.ask, second, scope.user) if ask and second else None,
		previous=previous,
		setups=parse_setups(scope.settings.get("model_setup")),  # type: ignore[attr-defined]
	)
	key = _key(scope.subject_type, scope.subject)
	return evaluate_case(
		case, registry, _released_rules(registry, scope.company, scope.triggers), partial(_step, key)
	)


def _rerouted(scope: _Scope, evaluated: Evaluated) -> str | None:
	"""The company the facts of an evaluation say the document belongs to, when a trigger that applies says it is not the
	company evaluated; a trigger that fails says nothing."""
	for trigger in scope.triggers:
		if trigger.reroute is None:
			continue
		try:
			target = trigger.reroute(evaluated.decision.facts)
		except Exception as error:
			_log("reroute_failed", trigger=trigger.name, error=type(error).__name__)
			continue
		if isinstance(target, str) and target and target != scope.company:
			return target
	return None


def _evaluated_routed(
	registry: Registry, scope: _Scope, generation: int, *, ask: bool, previous: StoredCall | None = None
) -> tuple[Evaluated, _Scope]:
	"""The evaluation of a document in its company and, where the facts say it belongs to another company
	(`Trigger.reroute`) whose scope is valid, its evaluation there, with the readings of the first where they still fit
	(`PromptTemplate.company_facts`); the second is the one recorded, and the scope returned is the one it was made
	in. The document carries where it started and where it was routed to for the pack (`rerouted_from`,
	`rerouted_to`). Where the other company cannot evaluate it, the first evaluation stands and names that company in
	its facts."""
	with _as(scope.user):
		evaluated = _evaluated(registry, scope, generation, ask=ask, previous=previous)
	target = _rerouted(scope, evaluated)
	if target is None:
		return evaluated, scope
	scope.document.flags.rerouted_from = scope.company  # type: ignore[attr-defined]
	scope.document.flags.rerouted_to = target  # type: ignore[attr-defined]
	moved = _scope(registry, scope.subject_type, scope.subject, generation, _quiet, document=scope.document)
	if moved is None or moved.company != target:
		scope.document.flags.rerouted_from = scope.document.flags.rerouted_to = None  # type: ignore[attr-defined]
		return evaluated, scope
	call = evaluated.decision.model_call
	with _as(moved.user):
		second = _evaluated(
			registry,
			moved,
			generation,
			ask=ask,
			previous=StoredCall.of(call) if call is not None else previous,
		)
	return second, moved


def _earlier_call(subject_type: str, subject: str) -> StoredCall | None:
	"""The model call of the latest decision about the document that made one, for the readings an evaluation may use
	again; None when there is none or it does not read."""
	found = frappe.get_all(
		DECISION,
		filters={"subject_type": subject_type, "subject": subject, "prompt_template": ["is", "set"]},
		fields=["canonical_json"],
		order_by="generation desc",
		limit=1,
	)
	return StoredCall.from_json(found[0].canonical_json) if found else None


def _step(key: str, step: str, call: Callable[[], object]) -> object:
	"""The guard of a call into a pack: its own savepoint, rolled back with the messages it left when it fails."""
	frappe.db.savepoint(STEP)
	count = _message_count()
	try:
		result = call()
	except Exception as error:
		if not rollback_to(STEP):
			raise
		_drop_messages(count)
		_log("step_failed", subject=key, step=step, error=type(error).__name__)
		raise StepFailed(step, type(error).__name__) from None
	frappe.db.release_savepoint(STEP)
	return result


def _released_rules(registry: Registry, company: str, triggers) -> list[ReleasedRule]:
	"""The released rule versions of the company on the triggers that are not off, read from their documents."""
	names = frappe.get_all(
		RULE,
		filters={
			"company": company,
			"rule_trigger": ["in", [trigger.name for trigger in triggers]],
			"docstatus": 1,
			"state": STATES[RuleState.RELEASED],
			"mode": ["!=", MODES[Mode.OFF]],
		},
		pluck="name",
		order_by="name asc",
	)
	return [_released(registry, frappe.get_doc(RULE, name)) for name in names]


def _released(registry: Registry, doc) -> ReleasedRule:
	"""A rule document as the core reads it; one whose fields no longer read as a rule is kept without its rule,
	which makes it invalid for the evaluation instead of letting it vanish."""
	ref = RuleRef(doc.rule_key, doc.version, doc.content_hash or "")
	try:
		mode = from_stored(MODES, doc.mode)
	except StoredValueError:
		return ReleasedRule(ref, Mode.PROPOSAL)
	unproven = ""
	if mode == Mode.AUTOMATIC and doc.prompt_template and not _proven(doc):
		mode, unproven = Mode.SHADOW, _models_of(doc)
	try:
		rows = [
			ConditionRow(row.condition_group, row.fact, row.operator, row.value, row.second_value)
			for row in doc.conditions
		]
		fields = {name: doc.get(name) for name in CONTENT_FIELDS} | {"trigger": doc.rule_trigger}
		types = condition_fact_types(registry, doc.rule_trigger, model_step_of(fields))
		rule = rule_from_fields(fields, to_conditions(rows, types))
	except Exception:
		rule = None
	return ReleasedRule(ref, mode, rule, unproven=unproven)


def _models_of(doc) -> str:
	"""The set of models of the company of a rule as the gate counts it, for the reason that names it; a name that
	cannot be read gives a dash."""
	try:
		return rules.gate_subject(doc).model or "-"
	except Exception:
		return "-"


def _proven(doc) -> bool:
	"""Whether the hit-rate gate is met for the rule version, the template version and the set of models of the
	company as they are now, so that a rule with a model step in the mode Automatic may execute. The answer is kept
	in the cache for `GATE_SECONDS` under a key that names the rule version, its hash and the set of models, so that
	a change of any of them is asked at once and the decisions of the rule are read once in a while, not for each
	evaluation. A gate that cannot be read is not met, and that answer is not kept."""
	try:
		key = GATE_KEY.format(rule=doc.name, hash=doc.content_hash, models=rules.gate_subject(doc).model)
		with suppress(Exception):
			kept = frappe.cache.get_value(key, use_local_cache=False)
			if kept is not None:
				return bool(kept)
		passed = bool(rules.gate_verdict(doc).passed)
	except Exception:
		return False
	with suppress(Exception):
		frappe.cache.set_value(key, int(passed), expires_in_sec=GATE_SECONDS)
	return passed


def _standing(subject_type: str, subject: str) -> bool:
	"""Whether a decision about the document was executed and is not undone."""
	return bool(
		frappe.db.exists(
			DECISION,
			{"subject_type": subject_type, "subject": subject, "executed": 1, "undone_at": ["is", "not set"]},
		)
	)


@dataclass(frozen=True)
class _Draft:
	"""What the engine does about the draft of the decision it records: the action, the draft an earlier decision made
	and the decision that names it (`existing`, `holder`), and the draft the decision names once it is recorded
	(`reference`: the draft kept or the one made for a proposal; none for a decision that is executed, which makes and
	submits its draft in its execution)."""

	action: Action
	existing: dict[str, str] | None = None
	holder: str | None = None
	reference: dict[str, str] | None = None


def _reference(row) -> dict[str, str] | None:
	return {"doctype": row.compared_type, "name": row.compared_document} if row else None


def _draft_action(registry: Registry, decision: Decision) -> Action | None:
	"""The action of the one rule a decision rests on, when it works on a draft."""
	if len(decision.rules) != 1:
		return None
	ref = decision.rules[0]
	name = frappe.db.get_value(RULE, rule_name(ref.key, ref.version), "action")
	try:
		action = registry.action(name) if name else None
	except RegistryError:
		return None
	return action if action is not None and action.draft is not None else None


def _wants_draft(registry: Registry, decision: Decision) -> bool:
	"""Whether the draft of a decision is made: when it is executed, and for a proposal a person could confirm, which
	is one with a preview and no failed check that protects the books."""
	if decision.execute:
		return True
	if decision.mode != Mode.PROPOSAL or decision.outcome != Outcome.PROPOSAL or not decision.preview:
		return False
	confirmation = registry.confirmation_checks()
	return all(result.passed or result.check in confirmation for result in decision.checks)


def _with_reason(decision: Decision, reason: Reason) -> Decision:
	"""The decision with one more reason; one that was to be executed becomes a proposal."""
	if decision.execute:
		return withheld(decision, reason)
	return replace(decision, reasons=(*decision.reasons, reason))


def _earlier_draft(registry: Registry, subject: Subject, key: str):
	"""The decision of a document that still waits for the draft it names, after the decisions whose draft a person
	submitted, deleted or cancelled have been settled; None when there is none."""
	found = None
	for row in decisions.open_drafts(subject.document_type, subject.name):
		try:
			settled = _settle_draft(registry, row)
		except Exception as error:
			_log("comparison_failed", subject=key, record=row.name, error=type(error).__name__)
			settled = False
		if not settled and found is None:
			found = row
	return found


def _drafted(
	registry: Registry, decision: Decision, earlier, company: str, key: str
) -> tuple[Decision, _Draft | None]:
	"""What happens to the draft of the case when `decision` is recorded. A case that wants no draft (another action,
	another mode, a failed check, a document handled already) gets none, and the draft of an earlier decision is
	released. Otherwise a draft nobody changed is prepared again in place and a draft a person changed is left as it
	is, with the reason `draft_changed` and nothing submitted. A proposal gets its draft made here, so that a failure
	is a reason of the decision; an executed decision gets it from its execution."""
	action = _draft_action(registry, decision)
	subject = decision.subject
	if (
		action is None
		or _standing(subject.document_type, subject.name)
		or not _wants_draft(registry, decision)
	):
		return decision, None
	existing = _reference(earlier)
	state, changed = (
		decisions.draft_stand((earlier.compared_type, earlier.compared_document), acting_user(company))
		if earlier
		else (None, False)
	)
	chosen = plan(state, changed=changed)
	holder = earlier.name if earlier else None
	if chosen.step == Step.STOP:
		return _with_reason(decision, chosen.reason), None  # type: ignore[arg-type]
	if chosen.step == Step.KEEP:
		return _with_reason(decision, chosen.reason), _Draft(action, existing, holder, existing)  # type: ignore[arg-type]
	prepared = existing if chosen.step == Step.REFRESH else None
	if decision.execute:
		return decision, _Draft(action, prepared, holder)
	made = _prepare(action, decision, prepared, key)
	if isinstance(made, Reason):
		return _with_reason(decision, made), None
	return decision, _Draft(action, prepared, holder, made)


def _prepare(action: Action, decision: Decision, existing, key: str) -> dict[str, str] | Reason:
	"""The draft of a proposal, made or brought up to date as the acting user in a savepoint of its own; the reason
	`draft_failed` when the action could not."""
	count = _message_count()
	frappe.db.savepoint(DRAFT)
	try:
		reference = action.draft.prepare(freeze(decision.preview), existing)  # type: ignore[union-attr]
		doctype, name = document_reference(reference)
	except Exception as error:
		if not rollback_to(DRAFT):
			raise
		_drop_messages(count)
		_log("draft_failed", subject=key, generation=decision.generation, error=type(error).__name__)
		return Reason("draft_failed", _detail(error))
	frappe.db.release_savepoint(DRAFT)
	return {"doctype": doctype, "name": name}


def _take(record: str, work: _Draft, earlier, key: str) -> None:
	"""Has the decision just recorded name its draft, with a note on the draft that names the decision, and takes the
	draft over from the decision that named it before; a draft that is not the one the earlier decision named is
	released with it."""
	if work.reference is not None:
		decisions.record_draft(record, work.reference)
		if work.reference != work.existing:
			decisions.note_draft(
				(work.reference["doctype"], work.reference["name"]), record, messages.DRAFT_NOTE
			)
		_log("draft_named", subject=key, record=record)
	if work.holder and work.reference == work.existing:
		decisions.forget_draft(work.holder)
	elif work.holder and work.reference is not None:
		_release(earlier, key)


def _release(earlier, key: str) -> None:
	"""Lets go of the draft of an earlier decision that the case has no use for any more: an open draft nobody changed
	is discarded; any other stays, named by its decision. Never raises."""
	if earlier is None:
		return
	try:
		released = decisions.release_draft(
			earlier.name,
			(earlier.compared_type, earlier.compared_document),
			earlier.company,
			why=messages.DRAFT_DISCARD_SETTLED,
		)
	except Exception as error:
		_log("draft_failed", subject=key, record=earlier.name, error=type(error).__name__)
		return
	_log("draft_released" if released else "draft_kept", subject=key, record=earlier.name)


def _decide(registry: Registry, evaluated: Evaluated, company: str, key: str) -> str | None:
	decision = evaluated.decision
	subject = decision.subject
	earlier = _earlier_draft(registry, subject, key)
	if decision.execute and _standing(subject.document_type, subject.name):
		decision = withheld(decision, Reason("subject_handled"))
	frappe.db.savepoint(RECORD)
	work = None
	try:
		decision, work = _drafted(registry, decision, earlier, company, key)
		record = decisions.record(decision, company=company)
	except decisions.DecisionExists:
		if work is not None:
			rollback_to(RECORD)
		_log("decision_exists", subject=key, generation=decision.generation)
		return None
	if work is None:
		_release(earlier, key)
	else:
		_take(record, work, earlier, key)
	if decision.execute:
		record, decision = _execute(registry, record, decision, evaluated, company, key, work)
	_record_shadows(record, evaluated, company, key)
	_log(
		"decided",
		subject=key,
		generation=decision.generation,
		record=record,
		company=company,
		**decision.log_fields(),
	)
	return record


def _record_shadows(record: str, evaluated: Evaluated, company: str, key: str) -> None:
	"""Records the results of the rules in the mode Shadow beside the decision of the case; a failure to record them
	is logged and leaves the decision as it is."""
	if not evaluated.shadows:
		return
	frappe.db.savepoint(SHADOWS)
	try:
		decisions.record_shadows(record, evaluated.shadows, company=company)
	except Exception as error:
		rollback_to(SHADOWS)
		_log("shadow_record_failed", subject=key, record=record, error=type(error).__name__)
		return
	frappe.db.release_savepoint(SHADOWS)


@contextmanager
def _callbacks_kept() -> Iterator[Callable[[], None]]:
	"""Yields a function that drops the commit callbacks registered since; an action rolled back to its savepoint
	must not have its callbacks run when the job commits."""
	managers = [getattr(frappe.db, name, None) for name in ("before_commit", "after_commit")]
	saved = [list(getattr(manager, "_functions", ())) for manager in managers]

	def restore() -> None:
		for manager, functions in zip(managers, saved, strict=True):
			queue = getattr(manager, "_functions", None)
			if queue is not None:
				queue.clear()
				queue.extend(functions)

	yield restore


def _execute(
	registry: Registry,
	record: str,
	decision: Decision,
	evaluated: Evaluated,
	company: str,
	key: str,
	work: _Draft | None = None,
) -> tuple[str, Decision]:
	"""Executes the action of a certain decision as the acting user. An action that works on a draft makes its draft
	here, or brings the one of the case up to date, and submits it. When it fails, the decision and everything the
	action did are rolled back together and the decision is recorded again as a proposal with the error. Nothing is
	tried again but an action that did not begin because what it needs could not be reached
	(`refusal.ActionUnavailable`), a few times with a growing wait. An action that cannot be taken back is not begun on
	facts that changed meanwhile; that proposal is open to the second look."""
	count = _message_count()
	with _callbacks_kept() as drop_callbacks:
		try:
			action = registry.action(evaluated.action)
			rule = frappe.db.get_value(DECISION, record, "rule")
			parameter_links.refuse_execution(action.parameters, rule, company)
			if action.fresh_facts:
				_refuse_stale(registry, decision, rule)
			if action.draft is None:
				reference = action.execute(evaluated.preview)
			else:
				existing = work.existing if work else None
				reference = action.draft.submit(action.draft.prepare(evaluated.preview, existing))
			decisions.record_execution(record, reference)
			if action.draft is not None:
				_submitted(record, reference, work)
			return record, decision
		except Exception as error:
			if not rollback_to(RECORD):
				raise
			drop_callbacks()
			_drop_messages(count)
			_log("execution_failed", subject=key, generation=decision.generation, error=type(error).__name__)
			failed = withheld(decision, _why_not(decision.subject, error))
			return decisions.record(failed, company=company), failed


class _Stale(Exception):
	"""The facts of a decision changed before its action was carried out."""


def _refuse_stale(registry: Registry, decision: Decision, rule: str) -> None:
	trigger = frappe.db.get_value(RULE, rule, "rule_trigger")
	subject = decision.subject
	found = fresh.problem(registry, subject.document_type, subject.name, trigger, decision.facts)
	if found:
		raise _Stale(": ".join(part for part in found if part))


def _why_not(subject: Subject, error: Exception) -> Reason:
	"""The reason a decision records for an action that failed."""
	if isinstance(error, _Stale):
		return Reason("facts_changed", str(error))
	if isinstance(error, ActionUnavailable):
		earlier = _earlier_codes(subject.document_type, subject.name)
		attempt = provider_retry.attempt_of(earlier, provider_retry.ACTION_WAITING)
		return provider_retry.action_verdict(attempt, now_datetime(), _detail(error))
	return Reason("execution_failed", _detail(error))


def _submitted(record: str, reference: object, work: _Draft | None) -> None:
	"""A draft the engine submitted: a note on it that names the decision, unless the draft is the one an earlier
	decision made, which already has one; the earlier decision no longer names it."""
	doctype, name = document_reference(reference)
	existing = work.existing if work else None
	if existing is None or existing != {"doctype": doctype, "name": name}:
		decisions.note_draft((doctype, name), record, messages.DRAFT_NOTE)
	if work is not None and work.holder:
		decisions.forget_draft(work.holder)


def _detail(error: Exception) -> str:
	"""The error for the person who reviews the proposal: stored with the decision, never logged."""
	text = " ".join(strip_html(str(error)).split())
	return f"{type(error).__name__}: {text}"[:500] if text else type(error).__name__


# The sweep


def sweep() -> None:
	"""The scheduled sweep: the missed documents and the open decisions of every company that evaluates, then the
	pending comparisons. Never raises."""
	try:
		registry = site_registry.registry()
		companies = frappe.get_all(
			SETTINGS, filters={"evaluation_enabled": 1}, pluck="name", order_by="name asc"
		)
	except Exception as error:
		_log("sweep_failed", error=type(error).__name__)
		return
	until = CLOCK() + SWEEP_SECONDS
	for company in companies:
		_sweep_company(registry, company)
		_recheck_company(registry, company, until=until, keep=_keep)
		_reopen_final(registry, company)
		_evaluate_after_mode_change(registry, company)
		_retry_provider(company)
	try:
		_compare_pending(registry, COMPARISON_BATCH)
		_compare_again(registry, COMPARISON_BATCH)
		_settle_drafts(registry, COMPARISON_BATCH)
	except Exception as error:
		_log("sweep_failed", step="comparison", error=type(error).__name__)


def _keep() -> None:
	"""Commits what a second look came to, so that a sweep that is stopped keeps it: what a look sent has left, and its
	decision must not be lost with the looks after it. A test rolls back what it did, so nothing is committed in one."""
	if not frappe.in_test:
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- each case of the scheduled sweep stands for itself


def _sweep_company(registry: Registry, company: str, limit: int = SWEEP_BATCH) -> int:
	"""Schedules the next evaluation of the missed documents of one company, the first one for a document without a
	decision; returns how many."""
	frappe.db.savepoint(SWEEP)
	try:
		found = _missed(registry, company, limit)
	except Exception as error:
		rollback_to(SWEEP)
		_log("sweep_failed", company=company, error=type(error).__name__)
		return 0
	frappe.db.release_savepoint(SWEEP)
	for subject_type, subject, generation in found:
		_enqueue_after_commit(subject_type, subject, generation)
	_log("swept", company=company, count=len(found))
	return len(found)


def _engine_triggers(registry: Registry) -> list[Trigger]:
	return [
		entry.declaration
		for entry in registry.entries(Kind.TRIGGER)
		if entry.declaration is not None and entry.declaration.event in ENGINE_EVENTS
	]


def _missed(registry: Registry, company: str, limit: int) -> list[tuple[str, str, int]]:
	"""The documents of the company a trigger applies to that are dated from the company's start and have no
	decision, or whose latest decision is a decision by hand that was undone, each with the generation to evaluate,
	oldest first, at most `limit` per trigger; none while the company has no valid acting user."""
	settings = frappe.db.get_value(SETTINGS, company, list(SETTINGS_FIELDS), as_dict=True)
	if scope_problem(settings, settings.evaluate_from if settings else None):
		return []
	count = _message_count()
	try:
		acting_user(company)
	except frappe.ValidationError:
		_drop_messages(count)
		_log("acting_user_invalid", company=company)
		return []
	found = []
	for trigger in _wanted(_engine_triggers(registry), company):
		query = _missed_query(trigger, company, settings.evaluate_from)
		if query is None:
			continue
		table = frappe.qb.DocType(trigger.document_type)
		if trigger.missed is None:
			query = query.orderby(table[trigger.date_field])
		names = (
			query.select(table.name)
			.orderby(table.creation)
			.orderby(table.name)
			.limit(limit * SCAN_FACTOR)
			.run(pluck=True)
		)
		highest = _highest_generations(trigger.document_type, names)
		taken = []
		for name in names:
			if len(taken) == limit:
				break
			if _exhausted(trigger.document_type, name, highest.get(name, 0) + 1):
				continue
			document = frappe.get_doc(trigger.document_type, name)
			if _applying(registry, document, (trigger.event,), check=isolated) and _in_company(
				trigger, document, company
			):
				taken.append(name)
		found += [(trigger.document_type, name, highest.get(name, 0) + 1) for name in taken]
	return found


def _in_company(trigger: Trigger, document, company: str) -> bool:
	"""Whether a document whose company the trigger computes is in the company; a document the trigger does not compute
	the company of is found by its field already."""
	return trigger.company_of is None or _scope_of(document, trigger)[0] == company


def _highest_generations(subject_type: str, subjects: list[str]) -> dict[str, int]:
	"""The highest generation of each of the documents that has a decision."""
	if not subjects:
		return {}
	decision = frappe.qb.DocType(DECISION)
	rows = (
		frappe.qb.from_(decision)
		.select(decision.subject, Max(decision.generation))
		.where(decision.subject_type == subject_type)
		.where(decision.subject.isin(subjects))
		.groupby(decision.subject)
		.run()
	)
	return {subject: int(generation) for subject, generation in rows}


def _handed_back(subject_type: str):
	"""The query of the documents of a type whose latest decision is a decision by hand that was undone, with no
	other decision about them that counts as executed: the undo of the voucher a person posted hands the document back
	to the engine. An executed decision of a rule, also an undone one, keeps it with a person, as for any document."""
	latest, later, held = (frappe.qb.DocType(DECISION).as_(alias) for alias in ("latest", "later", "held"))

	def same_document(other):
		return (other.subject_type == latest.subject_type) & (other.subject == latest.subject)

	return (
		frappe.qb.from_(latest)
		.left_join(later)
		.on(same_document(later) & (later.generation > latest.generation))
		.left_join(held)
		.on(
			same_document(held)
			& (held.executed == 1)
			& (held.origin.isnull() | (held.origin != PERSON) | held.undone_at.isnull())
		)
		.select(latest.subject)
		.where(latest.subject_type == subject_type)
		.where(latest.origin == PERSON)
		.where(latest.undone_at.isnotnull())
		.where(later.name.isnull())
		.where(held.name.isnull())
	)


def _missed_query(trigger: Trigger, company: str, start):
	"""The query of the documents of a trigger and company dated from `start` without a decision, or handed back to
	the engine by the undo of a decision by hand, and without a failed evaluation in the last day, without its select;
	None when the document type lacks the fields. A trigger that names the query of its sweep (`Trigger.missed`)
	supplies the documents of the company dated from `start` itself; None when that query fails."""
	if not frappe.db.exists("DocType", trigger.document_type):
		return None
	table = frappe.qb.DocType(trigger.document_type)
	if trigger.missed is not None:
		try:
			scoped = trigger.missed(company, start)
		except Exception as error:
			_log("sweep_failed", company=company, trigger=trigger.name, error=type(error).__name__)
			return None
	else:
		meta = frappe.get_meta(trigger.document_type)
		if not (meta.has_field(trigger.company_field) and meta.has_field(trigger.date_field)):
			_log("trigger_fields_missing", trigger=trigger.name)
			return None
		scoped = (
			frappe.qb.from_(table)
			.where(table[trigger.company_field] == company)
			.where(table[trigger.date_field] >= start)
		)
	decision = frappe.qb.DocType(DECISION)
	errors = frappe.qb.DocType("Error Log")
	decided = (
		frappe.qb.from_(decision)
		.select(decision.subject)
		.where(decision.subject_type == trigger.document_type)
		.where(decision.subject.isnotnull())
	)
	failed = (
		frappe.qb.from_(errors)
		.select(errors.reference_name)
		.where(errors.method == ERROR_TITLE)
		.where(errors.reference_doctype == trigger.document_type)
		.where(errors.reference_name.isnotnull())
		.where(errors.creation > add_to_date(now_datetime(), days=-1))
	)
	query = scoped.where(
		table.name.notin(decided) | table.name.isin(_handed_back(trigger.document_type))
	).where(table.name.notin(failed))
	if trigger.event in SUBMITTED:
		query = query.where(table.docstatus == SUBMITTED[trigger.event])
	return query


# A second look at open decisions


def recheck_cursor(company: str) -> str:
	return RECHECK_CURSOR.format(company=company)


def _unhandled_query(company: str):
	"""The query of the decisions of a company that wait without its select, and the alias of the first decision of
	their document: each the latest of its document, not executed, not handled by a person, not left by an execution
	that failed, for a document nothing was ever executed for, apart from a decision by hand that was undone, and whose
	evaluation did not fail in the last day."""
	decision = frappe.qb.DocType(DECISION)
	first, later, done = (frappe.qb.DocType(DECISION).as_(alias) for alias in ("first", "later", "done"))
	errors = frappe.qb.DocType("Error Log")

	def same_document(other):
		return (other.subject_type == decision.subject_type) & (other.subject == decision.subject)

	query = (
		frappe.qb.from_(decision)
		.join(first)
		.on(same_document(first) & (first.generation == 1))
		.left_join(later)
		.on(same_document(later) & (later.generation > decision.generation))
		.left_join(done)
		.on(
			same_document(done)
			& (done.executed == 1)
			& (done.origin.isnull() | (done.origin != PERSON) | done.undone_at.isnull())
		)
		.left_join(errors)
		.on(
			(errors.reference_doctype == decision.subject_type)
			& (errors.reference_name == decision.subject)
			& (errors.method == ERROR_TITLE)
			& (errors.creation > add_to_date(now_datetime(), days=-1))
		)
		.where(decision.company == company)
		.where(decision.subject_type != DECISION)
		.where(decision.executed == 0)
		.where(decision.review.isnull() | (decision.review == ""))
		.where(decision.reasons.not_like('%"code":"execution_failed"%'))
		.where(later.name.isnull())
		.where(done.name.isnull())
		.where(errors.name.isnull())
	)
	return query, first


def _provider_query(company: str, code: str):
	"""The query of the decisions of a company that wait (`_unhandled_query`), whose document was first evaluated
	within RECHECK_DAYS, and that name the reason `code` of a provider that could not be reached."""
	decision = frappe.qb.DocType(DECISION)
	query, first = _unhandled_query(company)
	return query.where(decision.reasons.like(f'%"code":"{code}"%')).where(first.creation > _cutoff())


PROVIDER_FIELDS = ("name", "subject_type", "subject", "generation", "creation")


def _retry_provider(company: str, limit: int = SWEEP_BATCH, now=None) -> int:
	"""Schedules the next evaluation of the cases of a company that wait for the model provider and are due
	(`provider_retry.due`), and those whose action did not begin because what it needs could not be reached, at most
	`limit` of each, the oldest first; returns how many."""
	return sum(
		_retry_waiting(company, code, limit, now or now_datetime())
		for code in (provider_retry.WAITING, provider_retry.ACTION_WAITING)
	)


def _retry_waiting(company: str, code: str, limit: int, moment) -> int:
	decision = frappe.qb.DocType(DECISION)
	frappe.db.savepoint(SWEEP)
	try:
		rows = (
			_provider_query(company, code)
			.select(*(decision[field] for field in PROVIDER_FIELDS))
			.orderby(decision.creation)
			.orderby(decision.name)
			.limit(HEALTH_LIMIT)
			.run(as_dict=True)
		)
		found = []
		for row in rows:
			attempt = provider_retry.attempt_of(_earlier_codes(row.subject_type, row.subject), code) - 1
			again = provider_retry.due(attempt, row.creation)
			if again is not None and again <= moment:
				found.append(row)
			if len(found) >= limit:
				break
	except Exception as error:
		rollback_to(SWEEP)
		_log("sweep_failed", company=company, step="provider", error=type(error).__name__)
		return 0
	frappe.db.release_savepoint(SWEEP)
	for row in found:
		_enqueue_after_commit(row.subject_type, row.subject, row.generation + 1)
	_log("provider_retried", company=company, code=code, count=len(found))
	return len(found)


def _company_readable(company: object) -> bool:
	"""Whether the person asking may read the settings of the company: its settings document, or a new one for the
	company where it has none, so that the User Permissions on Company apply as Frappe applies them to that
	document."""
	if not isinstance(company, str) or not company:
		return False
	if frappe.db.exists(SETTINGS, company):
		return bool(frappe.has_permission(SETTINGS, "read", doc=company))
	probe = frappe.new_doc(SETTINGS)
	probe.company = company
	return bool(frappe.has_permission(SETTINGS, "read", doc=probe))


def _require_settings(company: str) -> None:
	"""Refuses a company without settings and one whose settings the person may not read with the same sentence,
	so that the refusal does not tell the one from the other."""
	if not (frappe.db.exists(SETTINGS, company) and _company_readable(company)):
		frappe.throw(_(messages.NO_SETTINGS).format(company))


@frappe.whitelist(methods=["POST"])
def retry_model_provider(company: str) -> dict:
	"""Schedules the next evaluation of every case of a company that waits for the model provider or whose attempts
	are spent, for when the provider answers again. For the manager, of a company whose settings the manager may
	read."""
	access.only_managers()
	_require_settings(company)
	decision = frappe.qb.DocType(DECISION)
	rows = []
	for code in (provider_retry.WAITING, provider_retry.EXHAUSTED):
		rows += (
			_provider_query(company, code)
			.select(*(decision[field] for field in PROVIDER_FIELDS))
			.limit(HEALTH_LIMIT)
			.run(as_dict=True)
		)
	for row in rows:
		_enqueue_after_commit(row.subject_type, row.subject, row.generation + 1)
	_log("provider_retried", company=company, count=len(rows))
	return {"scheduled": len(rows)}


def _last_provider_error(companies: list[str]) -> dict | None:
	"""The latest failure of a model provider among the decisions of the companies: its code, its detail and when."""
	codes = sorted({*provider_retry.TRANSIENT, "model_provider_error"})
	rows = frappe.get_all(
		DECISION,
		filters={"company": ["in", companies or [""]]},
		or_filters=[["reasons", "like", f'%"code":"{code}"%'] for code in codes],
		fields=["reasons", "creation"],
		order_by="creation desc",
		limit=1,
	)
	if not rows:
		return None
	listed = json.loads(rows[0].reasons or "[]")
	failed = next((item for item in listed if item.get("code") in codes), {})
	return {"code": failed.get("code"), "detail": failed.get("detail", ""), "at": str(rows[0].creation)}


def _cutoff():
	"""The moment before which a document first evaluated is past the age limit of the second look."""
	return add_to_date(now_datetime(), days=-RECHECK_DAYS)


def _failed_with(codes: dict[str, tuple[str, ...]], condition=None):
	"""The query of the decisions with a failed check that gave one of the reasons named for it."""
	row = frappe.qb.DocType("Automation Decision Check")
	named = Criterion.any(
		(row.check_name == check) & row.reason_code.isin(list(reasons)) for check, reasons in codes.items()
	)
	query = (
		frappe.qb.from_(row)
		.select(row.parent)
		.where(row.parenttype == DECISION)
		.where(row.passed == 0)
		.where(named)
	)
	return query if condition is None else query.where(condition(row))


def _open_query(registry: Registry, company: str, *, recent: bool):
	"""The query of the open decisions of a company without its select: those that wait (`_unhandled_query`) and are
	not certain, without a model step and not held for a retry of their action. Left out are those a check says nothing
	changes for by itself (`Check.final`), whatever their age (`_reopen_final` takes them to a new rule version), and until its day one that waits for a day
	(`Check.waits`). With `recent` those whose document was first evaluated, or whose day came, within RECHECK_DAYS;
	otherwise the older ones."""
	decision = frappe.qb.DocType(DECISION)
	query, first = _unhandled_query(company)
	query = query.where(decision.outcome != OUTCOMES[Outcome.CERTAIN]).where(
		decision.prompt_template.isnull() | (decision.prompt_template == "")
	)
	for code in sorted(provider_retry.HELD):
		query = query.where(decision.reasons.not_like(f'%"code":"{code}"%'))
	if final := registry.final_reasons():
		query = query.where(decision.name.notin(_failed_with(final)))
	young = first.creation > _cutoff()
	if waits := {check: (code,) for check, code in registry.waiting_reasons().items()}:
		today, oldest = str(getdate()), str(getdate(_cutoff()))
		query = query.where(decision.name.notin(_failed_with(waits, lambda row: row.detail > today)))
		young = young | decision.name.isin(_failed_with(waits, lambda row: row.detail > oldest))
	return query.where(young if recent else young.negate())


def _released_versions(company: str) -> dict[str, str]:
	"""The released version of each rule of a company, by the key of the rule."""
	found = frappe.get_all(
		RULE, {"company": company, "docstatus": 1, "state": STATES[RuleState.RELEASED]}, ["rule_key", "name"]
	)
	return {row.rule_key: row.name for row in found}


def _reopen_final(registry: Registry, company: str, limit: int = SWEEP_BATCH) -> int:
	"""Schedules the next evaluation of the decisions a check called final for a version of a rule that another version
	of the same rule has replaced, at most `limit`, the oldest first; returns how many. What was final for one version, such as a document older than
	the day it names, need not be for the next. They go through the job and not through the second look, so that many of
	them keep no other case waiting, and each once, because the new decision names the new version."""
	final = registry.final_reasons()
	if not final:
		return 0
	decision = frappe.qb.DocType(DECISION)
	frappe.db.savepoint(SWEEP)
	try:
		released = _released_versions(company) if _company_in_scope(company) else {}
		rows = []
		if released:
			query, first = _unhandled_query(company)
			query = (
				query.where(decision.name.isin(_failed_with(final)))
				.where(decision.rule_key.isin(sorted(released)))
				.where(decision.rule.notin(sorted(released.values())))
				.where(first.creation > _cutoff())
				.select(*(decision[field] for field in OPEN_FIELDS), decision.rule_key)
				.orderby(decision.creation)
				.orderby(decision.name)
			)
			# A case whose job for a version ended without a new decision, such as one no rule applies to any
			# more, stays in the query; it is passed over, so that it is neither scheduled in every pass nor keeps
			# the newer ones out (Spec 040). One whose job failed or never ran is scheduled again.
			for page in range(REOPEN_PAGES):
				found = query.limit(limit).offset(page * limit).run(as_dict=True)
				rows += [row for row in found if not _reopened(row.name, released[row.rule_key])]
				if len(found) < limit or len(rows) >= limit:
					break
			rows = rows[:limit]
	except Exception as error:
		rollback_to(SWEEP)
		_log("sweep_failed", company=company, step="final", error=type(error).__name__)
		return 0
	frappe.db.release_savepoint(SWEEP)
	for row in rows:
		_enqueue_after_commit(
			row.subject_type, row.subject, row.generation + 1, reopened=(row.name, released[row.rule_key])
		)
	_log("final_reopened", company=company, count=len(rows))
	return len(rows)


def _reopened(decision: str, version: str) -> bool:
	"""Whether `_reopen_final` scheduled a final decision for a rule version; a cache that cannot be read counts as no."""
	try:
		return bool(
			frappe.cache.get_value(
				REOPENED_KEY.format(decision=decision, version=version), use_local_cache=False
			)
		)
	except Exception:
		return False


def _mark_reopened(decision: str, version: str) -> None:
	"""Notes, after the commit of the job that evaluated it again and recorded nothing, that a final decision is done
	with for a rule version. Never raises."""
	with suppress(Exception):
		frappe.cache.set_value(
			REOPENED_KEY.format(decision=decision, version=version),
			1,
			expires_in_sec=RECHECK_DAYS * 86400,
		)


def _final_count(registry: Registry, company: str) -> int:
	"""How many waiting decisions of a company a check says nothing changes for by itself, up to HEALTH_LIMIT."""
	final = registry.final_reasons()
	if not final:
		return 0
	decision = frappe.qb.DocType(DECISION)
	query, _first = _unhandled_query(company)
	found = query.where(decision.name.isin(_failed_with(final))).select(decision.name).limit(HEALTH_LIMIT)
	return len(found.run(pluck=True))


OPEN_FIELDS = ("name", "subject_type", "subject", "generation", "creation")


def _open_decisions(registry: Registry, company: str, limit: int) -> list:
	"""At most `limit` open decisions of the company, oldest first after where the last look stopped and then from
	the oldest again, so that each gets its turn over several sweeps."""
	decision = frappe.qb.DocType(DECISION)

	def page(after, size: int) -> list:
		query = _open_query(registry, company, recent=True).select(
			*(decision[field] for field in OPEN_FIELDS)
		)
		if after:
			query = query.where(
				(decision.creation > after[0])
				| ((decision.creation == after[0]) & (decision.name > after[1]))
			)
		return query.orderby(decision.creation).orderby(decision.name).limit(size).run(as_dict=True)

	cursor = None
	with suppress(Exception):
		cursor = frappe.cache.get_value(recheck_cursor(company), use_local_cache=False)
	rows = page(cursor, limit) if isinstance(cursor, list | tuple) and len(cursor) == 2 else []
	if len(rows) < limit:
		taken = {row.name for row in rows}
		rows += [row for row in page(None, limit - len(rows)) if row.name not in taken]
	return rows


def _remember(company: str, row) -> None:
	"""Where the look stopped; only an optimisation of the order, so a cache that cannot be written is ignored."""
	with suppress(Exception):
		frappe.cache.set_value(recheck_cursor(company), [str(row.creation), row.name])


def _recheck_company(
	registry: Registry,
	company: str,
	limit: int = RECHECK_BATCH,
	*,
	until: float | None = None,
	keep: Callable[[], None] | None = None,
) -> tuple[int, int]:
	"""Evaluates again the open decisions of one company, at most `limit`, and begins none after `until` on CLOCK;
	returns how many it looked at and how many of them it recorded anew because the result changed. `keep` is called
	after each, so that it stands for itself. An error in one document leaves the others."""
	frappe.db.savepoint(SWEEP)
	try:
		settings = frappe.db.get_value(SETTINGS, company, list(SETTINGS_FIELDS), as_dict=True)
		rows = [] if scope_problem(settings, settings.evaluate_from if settings else None) else None
		if rows is None:
			count = _message_count()
			try:
				acting_user(company)
				rows = _open_decisions(registry, company, limit)
			except frappe.ValidationError:
				_drop_messages(count)
				_log("acting_user_invalid", company=company)
				rows = []
	except Exception as error:
		rollback_to(SWEEP)
		_log("sweep_failed", company=company, step="recheck", error=type(error).__name__)
		return 0, 0
	frappe.db.release_savepoint(SWEEP)
	looked = changed = 0
	last = None
	for row in rows:
		if until is not None and CLOCK() >= until:
			_log("recheck_stopped", company=company, count=looked)
			break
		last = row
		before = frappe.session.user
		frappe.db.savepoint(RECHECK)
		try:
			result = _recheck(registry, row)
		except Exception as error:
			rollback_to(RECHECK)
			_failed(row.subject_type, row.subject, row.generation + 1, error)
			continue
		finally:
			frappe.set_user(before)  # nosemgrep: frappe-setuser -- restores the user the sweep runs as
		frappe.db.release_savepoint(RECHECK)
		looked += result in (SAME, CHANGED)
		changed += result == CHANGED
		if keep is not None:
			_remember(company, row)
			keep()
	if last is not None:
		_remember(company, last)
	_log("rechecked", company=company, count=looked)
	return looked, changed


RECHECK_FIELDS = (
	"name",
	"generation",
	"outcome",
	"executed",
	"review",
	"prompt_template",
	"reasons",
	"canonical_json",
)


def _recheck(registry: Registry, row) -> str:
	"""Evaluates the document of an open decision again without writing, and records the next generation through
	the same path as the job only when the result differs in substance. A decision or document another request
	holds, such as a person confirming it, is skipped; a case that would need a model step is left to a person,
	and nothing asks a model."""
	key = _key(row.subject_type, row.subject)
	# The document first and then its decisions, as everywhere (`decisions._locked`).
	if not frappe.db.exists("DocType", row.subject_type):
		return SKIPPED
	if not frappe.db.get_value(row.subject_type, row.subject, "name", for_update=True, skip_locked=True):
		return SKIPPED
	fields = frappe.db.get_value(
		DECISION, row.name, list(RECHECK_FIELDS), as_dict=True, for_update=True, skip_locked=True
	)
	if not fields:
		return SKIPPED
	rows = decisions.decisions_of(row.subject_type, row.subject)
	if recheck_problem(fields, rows):
		return SKIPPED
	generation = next_generation(rows)
	scope = _scope(registry, row.subject_type, row.subject, generation, _quiet)
	if scope is None:
		return SKIPPED
	evaluated, used = _evaluated_routed(registry, scope, generation, ask=False)
	with _as(used.user):
		if evaluated.decision.model_call is not None:
			return SKIPPED
		changed = differs(fields.canonical_json, evaluated.decision)
		if changed is not True:
			return SAME if changed is False else SKIPPED
		evaluated = replace(evaluated, decision=rechecked(evaluated.decision))
		return CHANGED if _decide(registry, evaluated, used.company, key) else SKIPPED


# The evaluation again after a change of mode


def mode_change_cursor(company: str) -> str:
	return MODE_CHANGE_CURSOR.format(company=company)


def _mode_changes(company: str, rule: str | None = None) -> dict[str, object]:
	"""The released rule versions of the company, or the one named, whose mode was changed within RECHECK_DAYS, each
	with the time of its latest change of mode from its Version log."""
	filters = {"company": company, "docstatus": 1, "state": STATES[RuleState.RELEASED]}
	if rule is not None:
		filters["name"] = rule
	names = frappe.get_all(RULE, filters=filters, pluck="name")
	if not names:
		return {}
	versions = frappe.get_all(
		"Version",
		filters={
			"ref_doctype": RULE,
			"docname": ["in", names],
			"creation": [">", _cutoff()],
			"data": ["like", '%"mode"%'],
		},
		fields=["docname", "owner", "creation", "data"],
		order_by="creation asc, name asc",
		limit=0,
	)
	by_rule: dict[str, list] = {}
	for version in versions:
		by_rule.setdefault(version.docname, []).append(version)
	changes = {name: last_mode_change(found) for name, found in by_rule.items()}
	return {name: at for name, at in changes.items() if at is not None}


def _changed_query(company: str, changes: dict[str, object]):
	"""The query of the decisions of the company that wait (`_unhandled_query`), rest on a rule version in `changes`
	and were made before its latest change of mode, for a document first evaluated within RECHECK_DAYS; certain
	decisions and those with a model step among them. A shadow decision whose comparison has a result is not among
	them: a person has settled its case, and the shadow decision is history. None without a change."""
	if not changes:
		return None
	decision = frappe.qb.DocType(DECISION)
	query, first = _unhandled_query(company)
	made_before = Criterion.any(
		[(decision.rule == name) & (decision.creation < at) for name, at in sorted(changes.items())]
	)
	not_compared = (
		decision.shadow_agreement.isnull()
		| (decision.shadow_agreement == "")
		| (decision.shadow_agreement == AGREEMENTS[None])
	)
	return query.where(made_before).where(not_compared).where(first.creation > _cutoff())


def _changed_decisions(company: str, changes: dict[str, object], limit: int) -> list:
	"""At most `limit` decisions to evaluate again after a change of mode, oldest first after where the last pass
	stopped and then from the oldest again, so that a document that cannot be evaluated now keeps none of the others
	waiting."""
	decision = frappe.qb.DocType(DECISION)

	def page(after, size: int) -> list:
		query = _changed_query(company, changes).select(*(decision[field] for field in OPEN_FIELDS))
		if after:
			query = query.where(
				(decision.creation > after[0])
				| ((decision.creation == after[0]) & (decision.name > after[1]))
			)
		return query.orderby(decision.creation).orderby(decision.name).limit(size).run(as_dict=True)

	cursor = None
	with suppress(Exception):
		cursor = frappe.cache.get_value(mode_change_cursor(company), use_local_cache=False)
	rows = page(cursor, limit) if isinstance(cursor, list | tuple) and len(cursor) == 2 else []
	if len(rows) < limit:
		taken = {row.name for row in rows}
		rows += [row for row in page(None, limit - len(rows)) if row.name not in taken]
	return rows


def _settled_meanwhile(registry: Registry, row) -> bool:
	"""Whether a shadow decision that is not compared yet has a case a person has settled since: the comparer is asked
	first, and a result is recorded as the sweep records it. Such a case is not evaluated again in the new mode, where
	it could only become a proposal that must fail."""
	decision = frappe.qb.DocType(DECISION)
	found = _selected(_comparable(registry, None).where(decision.name == row.name)).run(as_dict=True)
	return bool(found) and _compare(registry, found[0])


def _company_in_scope(company: str) -> bool:
	"""Whether the company evaluates documents and has a valid acting user."""
	settings = frappe.db.get_value(SETTINGS, company, list(SETTINGS_FIELDS), as_dict=True)
	if scope_problem(settings, settings.evaluate_from if settings else None):
		return False
	count = _message_count()
	try:
		acting_user(company)
	except frappe.ValidationError:
		_drop_messages(count)
		_log("acting_user_invalid", company=company)
		return False
	return True


def _evaluate_after_mode_change(registry: Registry, company: str, limit: int = SWEEP_BATCH) -> int:
	"""Schedules the next evaluation of the documents whose decisions wait on a rule version whose mode was changed
	since they were made (`_changed_query`), at most `limit` each time; returns how many. The to-do follows from the
	decisions and the Version log alone: a pass right after the change and every sweep take it up, and a decision
	drops out once its document has a later one. A document out of the scope of its company, or that no trigger
	applies to any more, is left as it is."""
	frappe.db.savepoint(SWEEP)
	try:
		rows = []
		if _company_in_scope(company):
			changes = _mode_changes(company)
			rows = _changed_decisions(company, changes, limit) if changes else []
	except Exception as error:
		rollback_to(SWEEP)
		_log("sweep_failed", company=company, step="mode_change", error=type(error).__name__)
		return 0
	frappe.db.release_savepoint(SWEEP)
	scheduled = 0
	for row in rows:
		frappe.db.savepoint(MODE_CHANGE)
		try:
			if _settled_meanwhile(registry, row):
				frappe.db.release_savepoint(MODE_CHANGE)
				continue
			scheduled += _schedule_again(registry, row)
		except Exception as error:
			rollback_to(MODE_CHANGE)
			_log("sweep_failed", company=company, step="mode_change", error=type(error).__name__)
			continue
		frappe.db.release_savepoint(MODE_CHANGE)
	if rows:
		with suppress(Exception):
			frappe.cache.set_value(mode_change_cursor(company), [str(rows[-1].creation), rows[-1].name])
	_log("evaluated_again", company=company, count=scheduled)
	return scheduled


def _schedule_again(registry: Registry, row) -> bool:
	"""Schedules the next generation of the document of a decision that waits, through the job of Evaluate Again;
	False when the document is gone, has an executed decision that stands, or is out of scope."""
	if not frappe.db.exists("DocType", row.subject_type) or not frappe.db.exists(
		row.subject_type, row.subject
	):
		return False
	rows = decisions.decisions_of(row.subject_type, row.subject)
	if reevaluation_problem(rows):
		return False
	generation = next_generation(rows)
	if _scope(registry, row.subject_type, row.subject, generation, _quiet) is None:
		return False
	_enqueue_after_commit(row.subject_type, row.subject, generation)
	return True


def evaluate_after_mode_change(company: str) -> int:
	"""The job scheduled after the commit of a change of mode: the first pass of `_evaluate_after_mode_change` for the
	company, so that the person does not wait for the sweep. Never raises."""
	try:
		return _evaluate_after_mode_change(site_registry.registry(), company)
	except Exception as error:
		_log("sweep_failed", company=company, step="mode_change", error=type(error).__name__)
		return 0


@frappe.whitelist()
def evaluated_again(rule: str) -> int:
	"""How many documents whose decisions wait on the rule version are still to be evaluated again after its latest
	change of mode, up to HEALTH_LIMIT; 0 while its company is out of scope. For whoever may read the rule."""
	doc = frappe.get_doc(RULE, rule)
	doc.check_permission("read")
	if not _company_in_scope(doc.company):
		return 0
	query = _changed_query(doc.company, _mode_changes(doc.company, doc.name))
	if query is None:
		return 0
	decision = frappe.qb.DocType(DECISION)
	return len(query.select(decision.name).limit(HEALTH_LIMIT).run(pluck=True))


# Shadow comparisons


def _uncompared_rules(registry: Registry):
	"""The query of the rules whose action declares that it is not compared."""
	actions = [
		entry.name
		for entry in registry.entries(Kind.ACTION)
		if not getattr(entry.declaration, "compared", True)
	]
	rule = frappe.qb.DocType(RULE)
	return frappe.qb.from_(rule).select(rule.name).where(rule.action.isin(actions or [""]))


def _comparable(registry: Registry, company: str | None):
	"""The query of the shadow decisions on one rule with a preview whose action is compared, without its select."""
	decision = frappe.qb.DocType(DECISION)
	query = (
		frappe.qb.from_(decision)
		.where(decision.mode == MODES[Mode.SHADOW])
		.where(decision.executed == 0)
		.where(decision.rule.isnotnull() & (decision.rule != ""))
		.where(decision.preview.isnotnull() & (decision.preview != ""))
		.where(decision.rule.notin(_uncompared_rules(registry)))
	)
	return query.where(decision.company == company) if company else query


def _selected(query):
	decision = frappe.qb.DocType(DECISION)
	return query.select(
		decision.name,
		decision.subject_type,
		decision.subject,
		decision.company,
		decision.rule,
		decision.preview,
	)


def _pending_comparisons(limit: int, company: str | None = None, registry: Registry | None = None) -> list:
	"""Shadow decisions on one rule with a preview that are not compared yet, oldest first; never those of an
	action that is not compared."""
	decision = frappe.qb.DocType(DECISION)
	query = _comparable(registry or site_registry.registry(), company).where(
		decision.shadow_agreement.isnull()
		| (decision.shadow_agreement == "")
		| (decision.shadow_agreement == AGREEMENTS[None])
	)
	return _selected(query).orderby(decision.creation).orderby(decision.name).limit(limit).run(as_dict=True)


def _gone_comparisons(registry: Registry, limit: int, company: str | None = None) -> list:
	"""Compared shadow decisions whose compared document has been cancelled or deleted since, the earliest compared
	first, at most `limit`."""
	if limit < 1:
		return []
	decision = frappe.qb.DocType(DECISION)
	compared = _comparable(registry, company).where(
		decision.shadow_agreement.isin([AGREEMENTS[True], AGREEMENTS[False]])
	)
	doctypes = (
		compared.select(decision.compared_type)
		.distinct()
		.where(decision.compared_type.isnotnull())
		.run(pluck=True)
	)
	found: list = []
	for doctype in sorted(name for name in doctypes if name):
		query = compared.where(decision.compared_type == doctype)
		if frappe.db.exists("DocType", doctype):
			table = frappe.qb.DocType(doctype)
			gone = decision.compared_document.notin(frappe.qb.from_(table).select(table.name))
			if frappe.get_meta(doctype).is_submittable:
				cancelled = frappe.qb.from_(table).select(table.name).where(table.docstatus == 2)
				gone = gone | decision.compared_document.isin(cancelled)
			query = query.where(gone)
		found += (
			_selected(query)
			.orderby(decision.compared_at)
			.orderby(decision.name)
			.limit(limit - len(found))
			.run(as_dict=True)
		)
		if len(found) >= limit:
			break
	return found


def _compare_pending(registry: Registry, limit: int, company: str | None = None) -> int:
	"""Asks the comparer of each pending shadow decision's trigger and stores what it says once it can be told;
	returns how many it stored. A comparison that fails is logged and tried again by the next sweep, as it only
	reads."""
	return _compare_rows(registry, _pending_comparisons(limit, company, registry), again=False)


def _compare_again(registry: Registry, limit: int, company: str | None = None) -> int:
	"""Asks the comparer again about each compared shadow decision whose compared document is gone, at most `limit`
	each time: what it says now replaces the old result, and a pending answer withdraws it, so that the gate stops
	counting it and the decision is compared again once something has been done. Returns how many it changed."""
	return _compare_rows(registry, _gone_comparisons(registry, limit, company), again=True)


def _compare_rows(registry: Registry, rows: list, *, again: bool) -> int:
	stored = 0
	for row in rows:
		frappe.db.savepoint(COMPARE)
		try:
			done = _compare(registry, row, again=again)
		except Exception as error:
			rollback_to(COMPARE)
			_log("comparison_failed", record=row.name, error=type(error).__name__)
			continue
		frappe.db.release_savepoint(COMPARE)
		stored += done
	return stored


def _compare(registry: Registry, row, *, again: bool = False) -> bool:
	key = _key(row.subject_type, row.subject)
	if not frappe.db.exists(*decisions.document_of(row)):
		_log("comparison_subject_gone", subject=key, record=row.name)
		return False
	trigger = frappe.db.get_value(RULE, row.rule, "rule_trigger")
	if registry.comparer_for(trigger) is None:
		return False
	count = _message_count()
	try:
		user = acting_user(row.company)
	except frappe.ValidationError:
		_drop_messages(count)
		raise
	with _as(user):
		document = frappe.get_doc(*decisions.document_of(row))
		preview = freeze(restore(json.loads(row.preview)))
		comparison = compare_shadow(registry, trigger, document, preview, partial(_step, key))  # type: ignore[arg-type]
	if comparison is None:
		return False
	if comparison.agreed is None:
		if not again:
			return False
		decisions.withdraw_shadow_comparison(row.name, comparison.reason)
		_log("comparison_withdrawn", subject=key, record=row.name, reason=comparison.reason.code)
		return True
	doctype, name = comparison.compared_with  # type: ignore[misc]
	decisions.record_shadow_comparison(
		row.name, comparison.agreed, basis=comparison.reason, compared_with={"doctype": doctype, "name": name}
	)
	_log(
		"compared",
		subject=key,
		record=row.name,
		agreement=str(comparison.agreement),
		reason=comparison.reason.code,
	)
	return True


# Drafts


def _pending_drafts(limit: int, company: str | None = None) -> list:
	"""The decisions of an action that works on a draft that still wait for it: proposals that are not executed,
	reviewed or compared and name a draft, oldest first."""
	decision = frappe.qb.DocType(DECISION)
	query = (
		frappe.qb.from_(decision)
		.where(decision.mode == MODES[Mode.PROPOSAL])
		.where(decision.executed == 0)
		.where(decision.review.isnull() | (decision.review == ""))
		.where(decision.compared_document.isnotnull() & (decision.compared_document != ""))
		.where(decision.rule.isnotnull() & (decision.rule != ""))
		.where(
			decision.shadow_agreement.isnull()
			| (decision.shadow_agreement == "")
			| (decision.shadow_agreement == AGREEMENTS[None])
		)
	)
	if company:
		query = query.where(decision.company == company)
	return (
		query.select(
			decision.name,
			decision.subject_type,
			decision.subject,
			decision.company,
			decision.rule,
			decision.preview,
			decision.compared_type,
			decision.compared_document,
		)
		.orderby(decision.creation)
		.orderby(decision.name)
		.limit(limit)
		.run(as_dict=True)
	)


def _draft_comparison(registry: Registry, row, document, key: str) -> Comparison | None:
	"""What the comparer of the rule's trigger says about the draft a person submitted, or None when it has no way to
	say; raises `StepFailed` when it fails or answers with something else."""
	trigger = frappe.db.get_value(RULE, row.rule, "rule_trigger")
	comparer = registry.comparer_for(trigger) if trigger else None
	if comparer is None or comparer.compare_draft is None:
		return None
	preview = freeze(restore(json.loads(row.preview)))
	result = _step(key, "comparison", partial(comparer.compare_draft, document, preview))
	if not isinstance(result, Comparison):
		raise StepFailed("comparison", type(result).__name__)
	return result


def _settle_draft(registry: Registry, row) -> bool:
	"""Settles the decision whose draft a person submitted, deleted or cancelled. A draft that was deleted or
	cancelled counts as rejected; a draft that was submitted is compared with the proposal, which names the fields
	that differ, and the decision records it as executed by that person. Returns False while the draft is open or
	the comparison is still pending."""
	key = _key(row.subject_type, row.subject)
	user = acting_user(row.company)
	draft = (row.compared_type, row.compared_document)
	state, _changed = decisions.draft_stand(draft, user)
	code = rejection(state)
	if code:
		done = decisions.record_draft_rejected(row.name, code, draft, by=user)
		_log("draft_rejected", subject=key, record=row.name, reason=code)
		return done
	if state == DraftState.OPEN:
		return False
	with _as(user):
		document = frappe.get_doc(*draft)
		comparison = _draft_comparison(registry, row, document, key)
	if comparison is not None and comparison.agreed is None:
		return False
	done = decisions.record_draft_submitted(
		row.name, comparison, draft, by=document.modified_by, at=document.modified
	)
	_log(
		"draft_submitted",
		subject=key,
		record=row.name,
		agreement=str(comparison.agreement) if comparison else None,
		reason=comparison.reason.code if comparison else None,
	)
	return done


def _settle_drafts(registry: Registry, limit: int, company: str | None = None) -> int:
	"""Settles the decisions that wait for a draft, at most `limit`, oldest first; returns how many it settled. One
	that fails is logged and asked again by the next sweep."""
	settled = 0
	for row in _pending_drafts(limit, company):
		frappe.db.savepoint(SETTLE)
		try:
			done = _settle_draft(registry, row)
		except Exception as error:
			rollback_to(SETTLE)
			_log("comparison_failed", record=row.name, error=type(error).__name__)
			continue
		frappe.db.release_savepoint(SETTLE)
		settled += done
	return settled


# The desk


def _subject_visible(subject_type: str, subject: str) -> bool:
	"""Whether the person asking may reach the document: as Frappe judges reading it, or, for a person whose roles
	do not read its document type, by the User Permissions alone, so that a person restricted to some companies
	reaches no document of another company."""
	if frappe.has_permission(subject_type, "read", doc=subject):
		return True
	return bool(has_user_permission(frappe.get_doc(subject_type, subject)))


@frappe.whitelist(methods=["POST"])
def reevaluate(subject_type: str, subject: str) -> dict:
	"""Evaluates a document again in a new generation, after the commit; refused while an executed decision about
	it is not undone. For the reviewer and the manager; a document the person may not reach is answered as one that
	does not exist."""
	access.only_reviewers()
	if not (
		frappe.db.exists("DocType", subject_type)
		and frappe.db.exists(subject_type, subject)
		and _subject_visible(subject_type, subject)
	):
		frappe.throw(_(messages.SUBJECT_MISSING).format(_(subject_type), subject))
	frappe.db.get_value(subject_type, subject, "name", for_update=True)
	rows = decisions.decisions_of(subject_type, subject)
	if reevaluation_problem(rows):
		frappe.throw(_(messages.REEVALUATION_REFUSED))
	document = frappe.get_doc(subject_type, subject)
	if not _applying(site_registry.registry(), document, ENGINE_EVENTS, check=isolated):
		frappe.throw(_(messages.NOT_A_CASE).format(_(subject_type), subject))
	generation = next_generation(rows)
	_enqueue_after_commit(subject_type, subject, generation)
	_log("reevaluation_asked", subject=_key(subject_type, subject), generation=generation)
	return {"generation": generation}


def look_again(subject_type: str, subject: str) -> bool:
	"""Schedules the next evaluation of a document whose latest decision is open, for what a pack saw change, such as a
	file that was attached to it; returns whether it did. What the sweep would not look at is left alone, and so is a
	document without a decision, whose first evaluation is scheduled by its own event."""
	rows = decisions.decisions_of(subject_type, subject)
	if not rows:
		return False
	fields = frappe.db.get_value(DECISION, rows[-1].name, list(RECHECK_FIELDS), as_dict=True)
	if not fields or recheck_problem(fields, rows):
		return False
	_enqueue_after_commit(subject_type, subject, next_generation(rows))
	return True


@frappe.whitelist(methods=["POST"])
def run_sweep(company: str) -> dict:
	"""Runs the sweep of one company now: schedules its missed documents, evaluates its open decisions again and
	compares its shadow decisions. For the manager, of a company whose settings the manager may read."""
	access.only_managers()
	_require_settings(company)
	registry = site_registry.registry()
	enqueued = _sweep_company(registry, company)
	rechecked_count, changed = _recheck_company(registry, company, until=CLOCK() + SWEEP_SECONDS, keep=_keep)
	enqueued += _reopen_final(registry, company)
	return {
		"enqueued": enqueued,
		"rechecked": rechecked_count,
		"changed": changed,
		"evaluated_again": _evaluate_after_mode_change(registry, company),
		"compared": _compare_pending(registry, COMPARISON_BATCH, company)
		+ _compare_again(registry, COMPARISON_BATCH, company)
		+ _settle_drafts(registry, COMPARISON_BATCH, company),
		"retried": _retry_provider(company),
	}


def _accounts_unreadable(companies: list[str]) -> list[str]:
	"""The companies whose acting user may not read their accounts, as they are now."""
	found = []
	for name in companies:
		user = frappe.db.get_value(SETTINGS, name, "acting_user")
		if user and unreadable_account(name, user):
			found.append(name)
	return found


@frappe.whitelist()
def health(company: str | None = None) -> dict:
	"""For the workspace: the documents in scope still without a decision (before the triggers' own filters), the
	decisions of the last day that name a failure, also a step of a pack that raised, the evaluations of the last day
	that failed outright, the open decisions the sweep no longer looks at because they are past the age limit, which
	wait for a person, those a check says nothing changes for by itself (`final_by_check`), the proposals whose action
	could not begin and is tried again or was given up, and the companies whose acting user may not read their accounts.
	For the manager: a company the manager may not read is refused, and without a company it covers the companies the
	manager may read."""
	access.only_managers()
	if company and not _company_readable(company):
		raise frappe.PermissionError
	registry = site_registry.registry()
	companies = (
		[company]
		if company
		else [
			name
			for name in frappe.get_all(
				SETTINGS, filters={"evaluation_enabled": 1}, pluck="name", order_by="name asc"
			)
			if _company_readable(name)
		]
	)
	since = add_to_date(now_datetime(), days=-1)
	unevaluated = left_for_person = 0
	decision = frappe.qb.DocType(DECISION)
	for name in companies:
		left_for_person += len(
			_open_query(registry, name, recent=False)
			.select(decision.name)
			.limit(HEALTH_LIMIT)
			.run(pluck=True)
		)
		start = frappe.db.get_value(SETTINGS, name, "evaluate_from")
		if not start:
			continue
		for trigger in _wanted(_engine_triggers(registry), name):
			query = _missed_query(trigger, name, start)
			if query is not None:
				table = frappe.qb.DocType(trigger.document_type)
				unevaluated += len(query.select(table.name).limit(HEALTH_LIMIT).run(pluck=True))
	failed = frappe.get_all(
		DECISION,
		filters={"company": ["in", companies or [""]], "creation": [">", since]},
		or_filters=[["reasons", "like", f'%"code":"{code}"%'] for code in sorted(FAILURE_CODES)]
		+ [
			["reasons", "like", f'%"code":"{code}","detail":"{step}: %']
			for code, step in sorted(FAILED_STEPS)
		],
		pluck="name",
	)
	errors = frappe.db.count("Error Log", {"method": ERROR_TITLE, "creation": [">", since]})
	held = {
		code: sum(
			len(_provider_query(name, code).select(decision.name).limit(HEALTH_LIMIT).run(pluck=True))
			for name in companies
		)
		for code in (provider_retry.WAITING, provider_retry.EXHAUSTED, *sorted(provider_retry.HELD))
	}
	return {
		"unevaluated": unevaluated,
		"failed": len(failed),
		"accounts_unreadable": _accounts_unreadable(companies),
		"errors": errors,
		"left_for_person": left_for_person,
		"final_by_check": sum(_final_count(registry, name) for name in companies),
		"waiting_for_provider": held[provider_retry.WAITING],
		"provider_given_up": held[provider_retry.EXHAUSTED],
		"waiting_to_execute": held[provider_retry.ACTION_WAITING],
		"execution_given_up": held[provider_retry.ACTION_EXHAUSTED],
		"last_provider_error": _last_provider_error(companies),
	}
