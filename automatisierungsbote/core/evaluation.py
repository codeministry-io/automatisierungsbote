"""The evaluation of one case: from a document and the released rules of its company to the decision that records it.

1. Facts: every fact provider of the triggers that apply is asked once. A provider that raises, answers with
   something that is no mapping, or gives a value without a canonical form fails as a whole: its facts are unknown,
   and the decision names it with the reason `fact_provider_failed`.
2. Rules: each released rule that is not off is evaluated on the facts with its compiled conditions. A rule that
   cannot be read, does not fit the hash it was released with, or no longer fits the registry is invalid: it is
   taken as one that could match (unknown), named with `rule_invalid`, and nothing is executed beside it. Whether
   unknown conditions are supported by what is known goes to the outcome with them; a rule with a model step that
   waits only for its answer counts as supported, and so does a rule that lacks a fact because its provider failed,
   so that the failure reaches a person.
3. Fallback: a rule whose action is a fallback (`Action.fallback`) yields to every rule with another action that
   matches or could match, a rule that is invalid included, but not to a cross-check, which only ever confirms a
   proposal: it takes no part then, and the decision names it with `fallback_yields`. Only when no such rule takes part do the fallback rules take part, as any rules do; two that
   match are several rules that match, and one that matches is at best a proposal (`outcome.py`). A fallback rule
   that does not match, or could match only on facts that nothing known supports, yields nothing and is not named.
   A fallback whose action declines its preview (`Action.declines`) has nothing to propose: the case is decided as
   if the rule had not matched, without its preview and checks, and the decision names it with `fallback_declined`
   followed by the reason of the action. A test that fails or answers with anything but a reason declines nothing.
4. Model step: a rule with a model step yields to a rule without one that matches; it takes no part then, and the
   decision names it with `model_step_yields`. For exactly one matching rule with a model step, or for exactly one
   whose conditions are unknown only because they test the facts its answer adds, the model is asked through the
   adapter of the case (`Case.ask`), never for a rule that does not match, and not at all when the company does not
   allow model steps. The template declares its readings; each is asked of the model of the company and, when the
   company names a second model (`Case.second_model`), of that one too, one call after the other and each on its own:
   no answer enters the request of another. The question sends only the facts the template names, or what its
   redaction makes of them, and is not asked while a fact the template requires is unknown or empty. The answer is
   settled when every reading gave a valid answer and no two contradict each other (`readings.py`); then it adds
   its facts, and the conditions of a rule that tests them are evaluated again with them. Otherwise the case is at
   most a proposal: with the reason of the reading that is no answer, or `readings_disagree` naming the readings and
   the fields that differ. A reading of an earlier call of the case (`Case.previous`) that was a valid answer, or
   was read as none, is read again from its stored text instead of asking, when the template, its version, the
   facts sent, the model and the reading are the same. Every reading is recorded as it happened (`ModelCall`).
   A model step can be declared a cross-check (`ModelStep.cross_check`). A cross-check that meets a deterministic rule
   that matches does not yield with `model_step_yields` as long as the case may still be a proposal; see 4a.
4a. Cross-check: when exactly one deterministic rule matches and the verdict on it is a proposal that a person sees
   (the outcome proposal in the mode proposal, with a preview), the cross-check rules whose conditions match or wait
   for their answer are the candidates for confirming it; the first of them in the order of the rules (key, then
   version) is asked and the others yield (`cross_check_yields`). The facts are asked again of the providers that take
   the proposal (`FactProvider.with_proposal`), so that the proposal is among the candidates of a question; the
   question, its readings and its gate are those of any model step. The answer confirms the proposal when it is
   settled, its action builds a preview that books what the proposal books (`Comparer.same_booking`) and the
   conditions of the cross-check rule hold on the facts with the answer, among which is `confirms_proposal`. Then
   the proposal is judged again in the mode of the cross-check rule (`outcome.confirmed_by`) with the reason
   `proposal_confirmed`: executed in the mode Automatic when every check passes and the rule is allowed to execute,
   a shadow decision of the cross-check rule in the mode Shadow, a proposal in the mode Proposal. Otherwise the
   proposal stays as it was, with the reason `cross_check_not_confirmed` and why: `no_answer`, `differs` or
   `conditions`. Either way the decision records both rules (`CrossCheck`) and the readings. A
   cross-check is never asked for a case that a deterministic rule decides, executes or leaves to several rules, and
   not when no rule matches: there it is a rule with a model step as any other, and `confirms_proposal` is false.
5. Preview and checks: for exactly one matching rule its action builds the preview from the rule's parameters and,
   under `rule`, the key, version and company of the rule it runs for and, for a model step, the name of its answer
   (`with_rule`), and the checks of the action and those the rule adds run on the facts and the preview. A check
   that raises or answers with something else than its own check result has failed (`check_error`); a preview that
   cannot be built fails the check `engine.preview` and leaves no preview.
6. Verdict and decision: the core's `derive_outcome` decides, with the names of the checks the registry declares as
   only deciding whether a person confirms, and `Decision.from_verdict` records it, with the facts the answer added
   among the facts.

Every call into a pack runs through a guard. Without a site the guard is `isolated`; the engine of the site passes
one that runs the call in a savepoint of its own. The guard raises `StepFailed`, which names the step and the
class of the error and nothing else, because an error message can carry facts.

A failure of a provider makes its facts unknown for every rule, also for one that does not read them: the action and
the checks may read any fact of the trigger, so a matching rule is then at most a proposal."""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from types import MappingProxyType

from automatisierungsbote.core.canonical import canonical_json, freeze
from automatisierungsbote.core.conditions import CompiledConditions, Truth
from automatisierungsbote.core.context import Setup
from automatisierungsbote.core.decision import (
	CrossCheck,
	Decision,
	ModelCall,
	ReadingRecord,
	StoredCall,
	Subject,
)
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.outcome import (
	ModelAnswer,
	Outcome,
	Proposed,
	RuleEvaluation,
	confirmed_by,
	derive_outcome,
)
from automatisierungsbote.core.provider_retry import OPTIONAL_FAILED
from automatisierungsbote.core.questions import (
	Choice,
	Classification,
	Question,
	RawAnswer,
	Record,
	allowed_values,
	images_of,
	read_answer,
)
from automatisierungsbote.core.readings import Given, model_set_identity, settle
from automatisierungsbote.core.registry import (
	ContextBlock,
	PromptTemplate,
	Reading,
	Registry,
	Stage,
	Then,
	Trigger,
)
from automatisierungsbote.core.results import CheckResult, Comparison, Reason
from automatisierungsbote.core.rules import (
	InvalidRule,
	ModelStep,
	Rule,
	RuleRef,
	answer_facts,
	confirms_key,
	rule_hash,
	validate_rule,
)
from automatisierungsbote.core.setups import EMPTY, Parsed, SetupError

ENGINE_EVENTS = ("on_submit", "after_insert")
"""The document events the engine is hooked to; a trigger on another event never fires. `after_insert` is for
documents that are never submitted."""
PREVIEW_CHECK = "engine.preview"
"""The check that fails when the action of the one matching rule builds no usable preview."""
FAILURE_CODES = frozenset({"fact_provider_failed", "rule_invalid", "execution_failed", OPTIONAL_FAILED})
"""The reason codes of a decision that mark something that went wrong, rather than something the rules decided."""
FAILED_STEPS = frozenset({("model_prompt_failed", "follow_up")})
"""The reasons whose detail names a step of a pack that raised, as `<step>: <class of the error>`, by code and step; a
detail of the step alone is a step that gave nothing usable."""
LOG_FIELDS = (
	"subject",
	"generation",
	"company",
	"trigger",
	"step",
	"record",
	"decision",
	"outcome",
	"mode",
	"execute",
	"rules",
	"checks",
	"reasons",
	"model_step",
	"model_answer",
	"model",
	"duration_ms",
	"tokens_in",
	"tokens_out",
	"max_tokens",
	"timeout_seconds",
	"agreement",
	"cross_check",
	"reason",
	"count",
	"error",
)
"""The fields a line of the engine's log may hold, in this order: ids, classes, codes and counts, never values."""


class StepFailed(Exception):
	"""A call into a pack failed: the step it was in and the class of the error, without its message."""

	def __init__(self, step: str, error: str) -> None:
		super().__init__(f"{step}: {error}")
		self.step = step
		self.error = error


type Guard = Callable[[str, Callable[[], object]], object]


def isolated(step: str, call: Callable[[], object]) -> object:
	"""The guard without a database: the result of the call, or `StepFailed` for any error it raises."""
	try:
		return call()
	except Exception as error:
		raise StepFailed(step, type(error).__name__) from None


@dataclass(frozen=True)
class ReleasedRule:
	"""A released rule version of the company as the site stores it: the key, version and hash it was released
	with, its mode, and the rule read from its fields, or None when they no longer read as a rule. `unproven` is, for
	a rule with a model step that is Automatic, the set of models the hit-rate gate has no record for: the site
	then passes the rule in the mode Shadow, so that the case counts for the gate of that set, and the decision
	names the set with the reason `gate_not_met_for_models`."""

	ref: RuleRef
	mode: Mode
	rule: Rule | None = None
	unproven: str = ""


type Ask = Callable[[Question], RawAnswer]
"""The model adapter as the evaluation sees it: a question in, the raw answer out; it never raises."""


@dataclass(frozen=True)
class Case:
	"""One evaluation: the document, its subject and generation, the triggers that apply to it, the master switch of
	its company, the model of the company for the record of a model step that asks nothing, the adapter that asks
	the model, and whether the company allows model steps. A company may name a second model, and then
	`second_model` is its identity and `second_ask` its adapter; every reading is asked of both. `previous` is the
	model call an earlier decision of the case recorded, whose readings are used again where they still fit.
	`setups` are the setups the operator stored for the questions of the company, which a question that takes one is
	asked with."""

	subject: Subject
	generation: int
	triggers: tuple[Trigger, ...]
	document: object
	automatic_allowed: bool
	model: str = ""
	company: str = ""
	ask: Ask | None = None
	model_steps_allowed: bool = False
	second_model: str = ""
	second_ask: Ask | None = None
	previous: StoredCall | None = None
	setups: Parsed = EMPTY


@dataclass(frozen=True)
class Collected:
	"""The facts of a case, read-only; the keys of the facts that are unknown because their provider failed; and the
	names of the providers that failed."""

	facts: Mapping[str, object]
	unknown: frozenset[str]
	failed: tuple[str, ...]


@dataclass(frozen=True)
class Evaluated:
	"""The decision of a case and, when it is to be executed, the action and the preview to execute, and the results
	of the rules in the mode Shadow that are recorded beside the decision (`evaluate_case`)."""

	decision: Decision
	action: str | None = None
	preview: Mapping[str, object] | None = None
	shadows: tuple[Decision, ...] = ()


def _attempt(guard: Guard, step: str, call: Callable[[], object]) -> tuple[bool, object]:
	try:
		return True, guard(step, call)
	except StepFailed:
		return False, None


def _provided(
	guard: Guard, step: str, call: Callable[[], object], declared: set[str]
) -> dict[str, object] | None:
	"""The facts a provider gave, only those it declares, or None when it failed, gave no mapping or a value without
	a canonical form."""
	ok, provided = _attempt(guard, step, call)
	if not ok or not isinstance(provided, Mapping):
		return None
	try:
		chosen = {key: value for key, value in provided.items() if key in declared}
		freeze(chosen)
	except Exception:
		return None
	return chosen


def collect_facts(
	registry: Registry, triggers: Iterable[Trigger], document: object, guard: Guard = isolated
) -> Collected:
	"""The facts of every fact provider of the triggers, each provider asked once, in the order of their names."""
	providers = {
		provider.name: provider
		for trigger in triggers
		for provider in registry.fact_providers_for(trigger.name)
	}
	facts: dict[str, object] = {}
	unknown: set[str] = set()
	failed: list[str] = []
	for name in sorted(providers):
		provider = providers[name]
		declared = {fact.key for fact in provider.facts}
		chosen = _provided(guard, "facts", partial(provider.provide, document), declared)
		if chosen is None:
			failed.append(name)
			unknown |= declared
			continue
		facts.update(chosen)
	return Collected(freeze(facts), frozenset(unknown), tuple(failed))  # type: ignore[arg-type]


def _proposal_facts(
	registry: Registry,
	triggers: Iterable[Trigger],
	document: object,
	proposed: Proposed,
	collected: Collected,
	guard: Guard,
) -> tuple[Mapping[str, object], list[Reason]]:
	"""The facts of a case with the proposal of its deterministic rules: those of the providers that take a proposal
	asked again with it, in place of the facts they gave without it. A provider that fails leaves its facts out, and
	the reason names it."""
	providers = {
		provider.name: provider
		for trigger in triggers
		for provider in registry.fact_providers_for(trigger.name)
		if provider.with_proposal is not None
	}
	facts = dict(collected.facts)
	reasons: list[Reason] = []
	for name in sorted(providers):
		provider = providers[name]
		declared = {fact.key for fact in provider.facts}
		chosen = _provided(guard, "facts", partial(provider.with_proposal, document, proposed), declared)
		for key in declared:
			facts.pop(key, None)
		if chosen is None:
			reasons.append(Reason("fact_provider_failed", name))
		else:
			facts.update(chosen)
	return freeze(facts), reasons  # type: ignore[return-value]


def _compiled(released: ReleasedRule, registry: Registry, triggers: set[str]) -> CompiledConditions | None:
	"""The compiled conditions of a released rule, or None when it is invalid now."""
	rule, ref = released.rule, released.ref
	if rule is None or (rule.key, rule.version) != (ref.key, ref.version) or rule.trigger not in triggers:
		return None
	if rule_hash(rule) != ref.hash:
		return None
	try:
		return validate_rule(rule, registry)
	except InvalidRule:
		return None


def with_rule(
	parameters: Mapping[str, object], ref: RuleRef, company: str, answer_as: str | None = None
) -> Mapping[str, object]:
	"""The parameters an action is built with: those of the rule, and under `rule` the key, version and company of
	the rule it runs for and, for a rule with a model step, the name its answer takes (`answer_as`), read-only."""
	rule: dict[str, object] = {"key": ref.key, "version": ref.version, "company": company}
	if answer_as is not None:
		rule["answer_as"] = answer_as
	return freeze({**parameters, "rule": rule})  # type: ignore[return-value]


def _preview_and_checks(
	registry: Registry, released: ReleasedRule, facts: Mapping[str, object], guard: Guard, company: str
) -> tuple[Mapping[str, object] | None, tuple[CheckResult, ...]]:
	rule: Rule = released.rule  # type: ignore[assignment]
	action = registry.action(rule.action)
	step = rule.model_step
	parameters = with_rule(rule.parameters, released.ref, company, step.answer_as if step else None)
	ok, built = _attempt(guard, "preview", partial(action.build, facts, parameters))
	preview = None
	if ok and isinstance(built, Mapping):
		try:
			preview = freeze(built)
		except Exception:
			preview = None
	if preview is None:
		return None, (CheckResult(PREVIEW_CHECK, False, Reason("preview_failed")),)
	names = sorted(set(rule.checks) | {check.name for check in registry.checks_for(rule.action)})
	results = []
	for name in names:
		check = registry.check(name)
		ok, result = _attempt(guard, "check", partial(check.evaluate, facts, preview))
		if not ok or not isinstance(result, CheckResult) or result.check != name:
			result = CheckResult(name, False, Reason("check_error"))
		results.append(result)
	return preview, tuple(results)  # type: ignore[return-value]


def _declined(
	registry: Registry, name: str, preview: Mapping[str, object] | None, guard: Guard
) -> Reason | None:
	"""The reason a fallback action has nothing to propose for its preview, or None."""
	test = registry.action(name).declines
	if test is None or preview is None:
		return None
	ok, found = _attempt(guard, "decline", partial(test, preview))
	return found if ok and isinstance(found, Reason) else None


@dataclass(frozen=True)
class _Asked:
	"""What a model step gave: the facts a valid answer adds, the call as it happened, and why there is no answer."""

	facts: Mapping[str, object]
	call: ModelCall
	reason: Reason | None = None
	notes: tuple[Reason, ...] = ()
	"""Reasons the decision names that do not take the answer away, such as an optional question that failed."""


def _questions(
	template: PromptTemplate,
	facts: Mapping[str, object],
	parameters: Mapping[str, object],
	guard: Guard,
	setups: Parsed = EMPTY,
	registry: Registry | None = None,
	models: int = 1,
) -> tuple[Question, ...] | Reason:
	"""The question of a template on the facts of a case, one for each of its readings, or the reason it cannot be
	asked. Every reading sends the same facts and renders its own request. A template that takes a setup is asked
	with the setup of `setups` when the `registry` that declares its blocks is given, and with its own default
	request otherwise."""
	sent: object = freeze({key: facts[key] for key in template.facts if key in facts})
	if template.redact is not None:
		ok, sent = _attempt(guard, "prompt", partial(template.redact, sent))
		try:
			sent = freeze(dict(sent))  # type: ignore[call-overload]
		except Exception:
			ok = False
		if not ok:
			return Reason("model_prompt_failed", "redact")
	setup: Setup | None = None
	declared: Mapping[str, ContextBlock] = {}
	if template.takes_setup and registry is not None:
		try:
			declared = registry.blocks_of(template.name)
			setup = setups.entry(template.name).resolve(declared.values()).setup
		except SetupError:
			return Reason("model_setup_invalid", template.name)
	return build_questions(template, facts, sent, parameters, guard, setup, declared, models)  # type: ignore[arg-type]


def build_questions(
	template: PromptTemplate,
	facts: Mapping[str, object],
	sent: Mapping[str, object],
	parameters: Mapping[str, object],
	guard: Guard,
	setup: Setup | None = None,
	declared: Mapping[str, ContextBlock] = MappingProxyType({}),
	models: int = 1,
) -> tuple[Question, ...] | Reason:
	"""The question of a template for the facts that are sent (`sent`, after the redaction), one for each of the
	readings asked of `models` models (`PromptTemplate.readings_for`), or the reason it cannot be asked. The allowed
	answers come from `facts`; a template that takes a setup renders its request from the blocks of `setup`, and the
	question records the setup it is asked with."""
	answer = template.answer
	allowed: tuple[str, ...] | None = ()
	fields = ()
	if isinstance(answer, Classification):
		allowed = answer.labels
	elif isinstance(answer, Choice):
		source = facts.get(answer.fact) if answer.fact else parameters.get(answer.parameter)  # type: ignore[arg-type]
		allowed = allowed_values(source)
		if allowed is None:
			return Reason("model_choices_unknown", answer.fact or answer.parameter or "")
	else:
		fields = answer.fields  # type: ignore[union-attr]
	images = images_of(template.images, sent)  # type: ignore[arg-type]
	if images is None:
		return Reason("model_prompt_failed", "images")
	readings = asked_readings(template, sent, models, guard)
	if not readings:
		return Reason("model_prompt_failed", "readings")
	questions = []
	for reading in readings:
		own = images_of(reading.images, sent) if callable(reading.images) else ()  # type: ignore[arg-type]
		if own is None:
			return Reason("model_prompt_failed", f"images.{reading.name}")
		render = reading.render or template.render
		if setup is not None:
			render = partial(template.request, setup=setup, declared=declared, reading=reading)
		ok, prompt = _attempt(guard, "prompt", partial(render, sent))
		if not ok or not isinstance(prompt, str) or not prompt.strip():
			return Reason("model_prompt_failed", "render" if len(readings) == 1 else f"render.{reading.name}")
		questions.append(
			Question(
				template=template.name,
				template_version=template.version,
				kind=answer.kind,  # type: ignore[union-attr]
				facts_sent=sent,
				prompt=prompt,
				allowed=allowed,
				fields=fields,
				max_tokens=template.max_tokens,
				timeout_seconds=template.timeout_seconds,
				tolerant=isinstance(answer, Record) and answer.tolerant,
				evidence=answer.evidence if isinstance(answer, Choice) else None,
				images=images if reading.images is True else own,
				setup=setup.form(template.name, template.version) if setup is not None else None,
			)
		)
	return tuple(questions)


def asked_readings(
	template: PromptTemplate, sent: Mapping[str, object], models: int, guard: Guard
) -> tuple[Reading, ...]:
	"""The readings of a template asked for the facts that are sent of `models` models; none where a condition of a
	reading fails."""
	ok, readings = _attempt(guard, "prompt", partial(template.readings_for, sent, models))
	return readings if ok else ()  # type: ignore[return-value]


ASKED_AGAIN = frozenset({"answer_not_json", "answer_not_an_object", "answer_not_exact"})
"""The problems of an answer that does not read at all, which a reading asks once more, the same request: a model
sometimes writes one answer badly and the next well. An answer that reads and is refused, one that was cut off, a
failure of the provider and a reading read again from an earlier call are not asked again here."""


def comparable_readings(
	template: PromptTemplate, given: Sequence[Given], sent: Mapping[str, object], guard: Guard
) -> Sequence[Given]:
	"""The readings in the form the template compares them in (`PromptTemplate.comparable`); the readings as they
	are where it declares none or the form fails."""
	if template.comparable is None:
		return given
	ok, brought = _attempt(guard, "comparable", partial(template.comparable, given, sent))
	valid = ok and isinstance(brought, list | tuple) and len(brought) == len(given)
	return brought if valid else given  # type: ignore[return-value]


def _same_facts(stored: str, sent: Mapping[str, object], company_facts: tuple[str, ...]) -> bool:
	"""Whether the facts an earlier call sent are those of this question, but for the facts of the company that asks."""
	if not company_facts:
		return stored == canonical_json(sent)
	try:
		before = json.loads(stored)
	except ValueError:
		return False
	if not isinstance(before, dict):
		return False
	kept = {key: value for key, value in before.items() if key not in company_facts}
	now = {key: value for key, value in sent.items() if key not in company_facts}
	return canonical_json(kept) == canonical_json(now)


def _reused(
	previous: StoredCall | None, template: PromptTemplate, question: Question, model: str, name: str
) -> RawAnswer | None:
	"""The stored text of a reading of an earlier call, when it asked the same question of the same model: one that
	was a valid answer, or that was read as none, which reading it again reads as none again. A reading that failed
	for a reason that may pass, such as a timeout, is asked again. A call asked with another setup, or none, is not
	the same question."""
	if previous is None or (previous.template, previous.template_version) != (
		template.name,
		template.version,
	):
		return None
	if not _same_facts(previous.facts_sent, question.facts_sent, template.company_facts):
		return None
	if previous.setup != (canonical_json(question.setup) if question.setup is not None else ""):
		return None
	for record in reversed(previous.readings):
		kept = record.answer == ModelAnswer.VALID or record.reason == "model_answer_invalid"
		if record.name == name and record.model == model and kept:
			return RawAnswer(record.raw_answer, record.model, record.duration_ms)
	return None


@dataclass
class _Round:
	"""What asking every reading of one template of every model gave: the readings as they happened, what each valid
	one gave, the first question, and why there is no answer, if there is none."""

	records: list[ReadingRecord]
	given: list[Given]
	first: Question | None = None
	reason: Reason | None = None


def _round(
	case: Case,
	registry: Registry,
	template: PromptTemplate,
	answer_as: str,
	parameters: Mapping[str, object],
	facts: Mapping[str, object],
	guard: Guard,
	previous: StoredCall | None,
	models: Sequence[tuple[str, Ask | None]],
	identities: dict[int, str],
) -> _Round:
	"""Asks every reading of the template of every model, one after the other, and reads each answer strictly. The
	models are asked only when a fact the template requires is known and every question can be made; a reading
	of an earlier call is read again from its stored text where it still fits."""
	done = _Round([], [])
	missing = [key for key in template.required if facts.get(key) is None]
	if missing:
		done.reason = Reason("model_facts_missing", ", ".join(missing))
		return done
	questions = _questions(template, facts, parameters, guard, case.setups, registry, len(models))
	if isinstance(questions, Reason):
		done.reason = questions
		return done
	done.first = questions[0]
	readings = asked_readings(template, questions[0].facts_sent, len(models), guard)
	several = len(models) * len(readings) > 1
	for slot, (_name, ask) in enumerate(models, 1):
		for reading, question in zip(readings, questions, strict=True):
			label = reading.name + (f"#{slot}" if len(models) > 1 else "")
			raw = _reused(previous, template, question, identities[slot], reading.name)
			reused = raw is not None
			attempt = 0
			while True:
				if raw is None:
					if ask is None:
						done.reason = Reason("model_adapter_missing", template.name)
						return done
					ok, raw = _attempt(guard, "model", partial(ask, question))
					if not ok or not isinstance(raw, RawAnswer):
						done.records.append(
							ReadingRecord(
								reading.name,
								identities[slot],
								0,
								ModelAnswer.NO_ANSWER,
								"",
								"model_call_failed",
							)
						)
						done.reason = Reason("model_call_failed", label if several else "")
						return done
				identities[slot] = raw.model
				if raw.failure:
					done.records.append(
						ReadingRecord(
							reading.name,
							raw.model,
							raw.duration_ms,
							ModelAnswer.NO_ANSWER,
							raw.text,
							raw.failure,
							tokens_in=raw.tokens_in,
							tokens_out=raw.tokens_out,
							reused=reused,
						)
					)
					done.reason = Reason(raw.failure, label if several else "")
					return done
				read = read_answer(question, raw.text, answer_as)
				if read.valid or reused or attempt or read.problem not in ASKED_AGAIN:
					break
				attempt += 1
				done.records.append(
					ReadingRecord(
						reading.name,
						raw.model,
						raw.duration_ms,
						ModelAnswer.NO_ANSWER,
						raw.text,
						"model_answer_invalid",
						read.problem,
						tokens_in=raw.tokens_in,
						tokens_out=raw.tokens_out,
					)
				)
				raw = None
			if not read.valid:
				done.records.append(
					ReadingRecord(
						reading.name,
						raw.model,
						raw.duration_ms,
						ModelAnswer.NO_ANSWER,
						raw.text,
						"model_answer_invalid",
						read.problem,
						tokens_in=raw.tokens_in,
						tokens_out=raw.tokens_out,
						reused=reused,
					)
				)
				done.reason = Reason(
					"model_answer_invalid", f"{label}: {read.problem}" if several else read.problem
				)
				return done
			repairs = read.facts.get(f"{answer_as}.repaired", ())  # type: ignore[union-attr]
			done.records.append(
				ReadingRecord(
					reading.name,
					raw.model,
					raw.duration_ms,
					ModelAnswer.VALID,
					raw.text,
					repairs=tuple(repairs),  # type: ignore[arg-type]
					tokens_in=raw.tokens_in,
					tokens_out=raw.tokens_out,
					reused=reused,
				)
			)
			done.given.append(Given(label, read.facts))  # type: ignore[arg-type]
	return done


def _call(
	template: PromptTemplate,
	version: int,
	identities: Mapping[int, str],
	done: _Round,
	answer: ModelAnswer,
	answer_facts: Mapping[str, object] | None = None,
	then: ModelCall | None = None,
) -> ModelCall:
	"""The call of one template as it happened: with the models asked, the facts sent, the readings, and the follow-up
	call where there is one."""
	question = done.first
	return ModelCall(
		template=template.name,
		template_version=version,
		model=model_set_identity(identities.values()),
		facts_sent=question.facts_sent if question else {},
		raw_answer=next(
			(item.raw_answer for item in done.records if item.answer == ModelAnswer.VALID),
			done.records[0].raw_answer if done.records else "",
		),
		answer=answer,
		duration_ms=sum(item.duration_ms for item in done.records),
		question=question.form() if question else {},
		answer_facts=answer_facts or {},
		readings=tuple(done.records),
		then=then,
	)


def _staged(then: Then, facts: Mapping[str, object], given: Sequence[Given], guard: Guard) -> Stage | Reason:
	"""What the follow-up question makes of the settled answer, or the reason it is not asked: its preparation raised,
	named with the class of the error, or gave no stage."""
	try:
		stage = guard("follow_up", partial(then.prepare, facts, given))
	except StepFailed as failed:
		return Reason("model_prompt_failed", f"{failed.step}: {failed.error}")
	return stage if isinstance(stage, Stage) else Reason("model_prompt_failed", "follow_up")


def _declared_facts(
	then: Then, guard: Guard, step: str, call: Callable[[], object]
) -> dict[str, object] | None:
	"""The facts a step of a follow-up question gave, only those the question declares; None where it failed."""
	return _provided(guard, step, call, {item.key for item in then.facts})


def _skipped(template: PromptTemplate, facts: Mapping[str, object], guard: Guard) -> bool:
	"""Whether the template says the first question is not asked for these facts; a test that fails asks it."""
	ok, found = _attempt(guard, "skip", partial(template.skip, facts))  # type: ignore[arg-type]
	return ok and found is True


def _optional(template: PromptTemplate, facts: Mapping[str, object], guard: Guard) -> bool:
	"""Whether the template says the answer of the first question is not needed for these facts; a test that fails
	needs it."""
	if template.optional is None:
		return False
	ok, found = _attempt(guard, "optional", partial(template.optional, facts))  # type: ignore[arg-type]
	return ok and found is True


def _model_step(
	case: Case, registry: Registry, rule: Rule, facts: Mapping[str, object], guard: Guard
) -> _Asked:
	"""Asks the models of the case every reading of the rule's model step, one after the other, reads each answer
	strictly and settles the answer from them; then, where the template has a follow-up question, asks that the same
	way on the facts the answer settled."""
	step: ModelStep = rule.model_step  # type: ignore[assignment]
	template = registry.prompt_template(step.template)
	models = [(case.model, case.ask)]
	if case.second_model:
		models.append((case.second_model, case.second_ask))
	identities = {slot: name or "none" for slot, (name, _ask) in enumerate(models, 1)}

	def unanswered(
		reason: Reason, done: _Round, added: Mapping[str, object] | None = None, then: ModelCall | None = None
	) -> _Asked:
		return _Asked(
			added or {},
			_call(template, step.template_version, identities, done, ModelAnswer.NO_ANSWER, then=then),
			reason,
		)

	if case.previous is None and any(ask is None for _name, ask in models):
		return unanswered(Reason("model_adapter_missing", step.template), _Round([], []))
	if not case.model_steps_allowed:
		return unanswered(Reason("model_steps_not_allowed"), _Round([], []))
	if template.skip is not None and _skipped(template, facts, guard):
		return _follow_up(
			case, registry, rule, template, facts, {}, _Round([], []), models, identities, guard
		)
	done = _round(
		case,
		registry,
		template,
		step.answer_as,
		rule.parameters,
		facts,
		guard,
		case.previous,
		models,
		identities,
	)
	if done.reason is not None:
		if _optional(template, facts, guard):
			return _without_answer(
				case, registry, rule, template, facts, done, done.reason, models, identities, guard
			)
		return unanswered(done.reason, done)
	settled = settle(
		done.first.kind,  # type: ignore[union-attr]
		step.answer_as,
		comparable_readings(template, done.given, done.first.facts_sent, guard),  # type: ignore[union-attr]
		template.core_fields,
		template.ignored_fields,
	)
	if not settled.settled:
		disagree = Reason("readings_disagree", settled.detail())
		if _optional(template, facts, guard):
			return _without_answer(
				case, registry, rule, template, facts, done, disagree, models, identities, guard
			)
		return unanswered(disagree, done)
	answer = {**settled.facts, **_derived(template, facts, settled.facts, step.answer_as, guard)}
	if template.then is None:
		call = _call(template, step.template_version, identities, done, ModelAnswer.VALID, settled.facts)
		return _Asked(answer, call)  # type: ignore[arg-type]
	return _follow_up(case, registry, rule, template, facts, answer, done, models, identities, guard)  # type: ignore[arg-type]


UNANSWERED_KEY = "unanswered"
"""The fact `<answer_as>.unanswered` the stage and the decision get where an optional question gave no answer: the reason
it would have had, `<code>: <detail>`."""


def _without_answer(
	case: Case,
	registry: Registry,
	rule: Rule,
	template: PromptTemplate,
	facts: Mapping[str, object],
	done: _Round,
	reason: Reason,
	models: Sequence[tuple[str, Ask | None]],
	identities: dict[int, str],
	guard: Guard,
) -> _Asked:
	"""The follow-up of an optional question that gave no answer: asked as after any answer, with the reason the question
	would have had among the facts (`UNANSWERED_KEY`) and among the reasons of the decision (`OPTIONAL_FAILED`), which
	take nothing away from the answer."""
	said = f"{reason.code}: {reason.detail}" if reason.detail else reason.code
	step: ModelStep = rule.model_step  # type: ignore[assignment]
	marker = {f"{step.answer_as}.{UNANSWERED_KEY}": said}
	asked = _follow_up(case, registry, rule, template, facts, {}, done, models, identities, guard, marker)
	return replace(asked, notes=(*asked.notes, Reason(OPTIONAL_FAILED, said)))


def _follow_up(
	case: Case,
	registry: Registry,
	rule: Rule,
	template: PromptTemplate,
	facts: Mapping[str, object],
	answer: Mapping[str, object],
	lead: _Round,
	models: Sequence[tuple[str, Ask | None]],
	identities: dict[int, str],
	guard: Guard,
	marker: Mapping[str, object] | None = None,
) -> _Asked:
	"""The follow-up question of a settled answer: what the answer makes of the facts, the question it asks of the same
	models, and what its answer concludes. The call records both. A follow-up that is not asked, or whose answer is
	no answer, leaves the facts of the first answer and the stage in place, and the call is no answer in the second
	case."""
	step: ModelStep = rule.model_step  # type: ignore[assignment]
	then: Then = template.then  # type: ignore[assignment]
	follow = registry.prompt_template(then.template)
	merged = freeze({**facts, **answer, **(marker or {})})
	stage = _staged(then, merged, lead.given, guard)
	if isinstance(stage, Reason):
		call = _call(template, step.template_version, identities, lead, ModelAnswer.NO_ANSWER)
		return _Asked(answer, call, stage)  # type: ignore[arg-type]
	added = _declared_facts(then, guard, "follow_up", lambda: stage.facts)
	if added is None:
		call = _call(template, step.template_version, identities, lead, ModelAnswer.NO_ANSWER)
		return _Asked(answer, call, Reason("model_prompt_failed", "follow_up"))  # type: ignore[arg-type]
	found: dict[str, object] = {**answer, **(marker or {}), **added}
	if not stage.ask:
		concluded = _declared_facts(then, guard, "follow_up", partial(then.conclude, stage.state, None))
		found.update(concluded or {})
		call = _call(template, step.template_version, identities, lead, ModelAnswer.VALID, answer)
		return _Asked(found, call)
	sent = freeze({**merged, **added})
	done = _round(
		case,
		registry,
		follow,
		then.answer_as,
		rule.parameters,
		sent,  # type: ignore[arg-type]
		guard,
		case.previous.then if case.previous else None,
		models,
		identities,
	)
	second = None
	if done.reason is None:
		again = settle(
			done.first.kind,  # type: ignore[union-attr]
			then.answer_as,
			comparable_readings(follow, done.given, done.first.facts_sent, guard),  # type: ignore[union-attr]
			follow.core_fields,
			follow.ignored_fields,
		)
		if not again.settled:
			done.reason = Reason("readings_disagree", f"{then.answer_as}: {again.detail()}")
		else:
			second = again.facts
	follow_call = _call(
		follow,
		then.version,
		identities,
		done,
		ModelAnswer.VALID if second is not None else ModelAnswer.NO_ANSWER,
		second,
	)
	concluded = _declared_facts(then, guard, "follow_up", partial(then.conclude, stage.state, second))
	found.update(concluded or {})
	if second is not None:
		found.update(second)
	top = ModelAnswer.VALID if second is not None else ModelAnswer.NO_ANSWER
	call = _call(template, step.template_version, identities, lead, top, answer, follow_call)
	call = replace(call, duration_ms=call.duration_ms + follow_call.duration_ms)
	return _Asked(found, call, done.reason)  # type: ignore[arg-type]


def _derived(
	template: PromptTemplate,
	facts: Mapping[str, object],
	answer: Mapping[str, object],
	answer_as: str,
	guard: Guard,
) -> dict[str, object]:
	"""The facts the template derives from the settled answer and the facts of the case: only those it declares, and
	none where the derivation fails, gives no mapping or a value without a canonical form."""
	if template.derive is None:
		return {}
	declared = {item.key for item in template.derives}
	given = _provided(
		guard, "derivation", partial(template.derive, freeze({**facts, **answer}), answer_as), declared
	)  # type: ignore[arg-type]
	return given or {}


type _Candidate = tuple[ReleasedRule, int, CompiledConditions]


def _one_question(matching: Sequence[_Candidate], pending: Sequence[_Candidate]) -> list[_Candidate]:
	"""The rules that wait for the answer of one model step, in the order of the rules, when there are several: they
	match or could match only with that answer and all take the same template, version and name for it, so one
	question settles them all and each is evaluated on the facts with the answer. Empty otherwise."""
	found = sorted(matching + pending, key=lambda item: item[1])  # type: ignore[operator]
	steps = {
		(
			item[0].rule.model_step.template,
			item[0].rule.model_step.template_version,
			item[0].rule.model_step.answer_as,
		)  # type: ignore[union-attr]
		for item in found
		if item[0].rule.model_step is not None  # type: ignore[union-attr]
	}
	same = len(steps) == 1 and all(item[0].rule.model_step is not None for item in found)  # type: ignore[union-attr]
	return found if len(found) > 1 and pending and same else []


def _takes_part(evaluation: RuleEvaluation) -> bool:
	"""Whether a rule takes part in the outcome of a case: it matches, or it could match."""
	return evaluation.match == Truth.TRUE or (evaluation.match == Truth.UNKNOWN and evaluation.supported)


@dataclass(frozen=True)
class _Crossed:
	"""What asking a cross-check gave: the facts of the question and of its answer, the call, the reasons to add,
	whether the proposal is confirmed and, if not, why, and the preview of the cross-check's action."""

	facts: Mapping[str, object]
	call: ModelCall
	reasons: tuple[Reason, ...]
	confirmed: bool
	detail: str
	preview: Mapping[str, object] | None


def _books_the_same(
	registry: Registry,
	trigger: str,
	proposed: Mapping[str, object],
	other: Mapping[str, object],
	guard: Guard,
) -> bool:
	"""Whether the comparer of the trigger finds that the preview `other` books what `proposed` books. A comparer that
	fails or gives no truth value tells that they differ. A cross-check is released only on a trigger whose comparer
	can tell (`rules.validate_rule`)."""
	same = registry.comparer_for(trigger).same_booking  # type: ignore[union-attr]
	ok, found = _attempt(guard, "comparison", partial(same, proposed, other))  # type: ignore[arg-type]
	return ok and found is True


def _cross_check(
	case: Case,
	registry: Registry,
	chosen: _Candidate,
	proposed: Proposed,
	collected: Collected,
	guard: Guard,
) -> _Crossed:
	"""Asks the cross-check rule about the proposal and says whether its answer confirms it."""
	released, _index, compiled = chosen
	rule: Rule = released.rule  # type: ignore[assignment]
	step: ModelStep = rule.model_step  # type: ignore[assignment]
	facts, reasons = _proposal_facts(registry, case.triggers, case.document, proposed, collected, guard)
	asked = _model_step(case, registry, rule, facts, guard)
	reasons.extend(asked.notes)
	if released.unproven:
		reasons.append(Reason("gate_not_met_for_models", released.unproven))
	if asked.reason is not None:
		reasons.append(asked.reason)
		return _Crossed(facts, asked.call, tuple(reasons), False, "no_answer", None)
	facts = freeze({**facts, **asked.facts})  # type: ignore[assignment]
	preview, _checks = _preview_and_checks(registry, released, facts, guard, case.company)
	same = preview is not None and _books_the_same(registry, rule.trigger, proposed.preview, preview, guard)
	facts = freeze({**facts, confirms_key(step.answer_as): same})  # type: ignore[assignment]
	if not same:
		detail = "differs"
	elif compiled.evaluate(facts).truth != Truth.TRUE:
		detail = "conditions"
	else:
		detail = ""
	return _Crossed(facts, asked.call, tuple(reasons), not detail, detail, preview)


def evaluate_case(
	case: Case, registry: Registry, rules: Sequence[ReleasedRule], guard: Guard = isolated
) -> Evaluated:
	"""The decision of one case; it never raises for anything a pack, a stored rule or the model adapter does.

	A rule in the mode Shadow never changes what a person sees: the case is decided by the rules of the other modes
	alone, exactly as if the rules in Shadow were not there, and the result of each rule in Shadow is recorded beside
	that decision (`Evaluated.shadows`), to be compared later with what was finally booked. Where the other rules have
	no result at all (no rule matches or could match), there is nothing to change: the case is decided as before by
	the rules in Shadow and the rules without a model step, and the decision of a rule in Shadow is the decision of
	the case, which nobody is shown."""
	collected = collect_facts(registry, case.triggers, case.document, guard)
	shadow = [item for item in rules if item.mode == Mode.SHADOW]
	if not shadow:
		return _evaluate(case, registry, rules, guard, collected)
	others = [item for item in rules if item.mode != Mode.SHADOW]
	visible = _evaluate(case, registry, others, guard, collected)
	asked = visible.decision.model_call
	later = replace(case, previous=StoredCall.of(asked) if asked is not None else case.previous)
	if visible.decision.outcome == Outcome.NONE:
		deciding = [
			item
			for item in rules
			if item.mode == Mode.SHADOW or item.rule is None or item.rule.model_step is None
		]
		return _evaluate(later, registry, deciding, guard, collected)
	return replace(visible, shadows=_measured(later, registry, others, shadow, guard, collected))


def _measured(
	case: Case,
	registry: Registry,
	others: Sequence[ReleasedRule],
	shadow: Sequence[ReleasedRule],
	guard: Guard,
	collected: Collected,
) -> tuple[Decision, ...]:
	"""The result of each rule in the mode Shadow for a case another rule has decided, in the order of the rules, as
	a decision of mode Shadow that names the rule. A rule is evaluated as it would be where it decides: a rule that
	only fills what no other rule takes (a fallback) and a cross-check, with the rules of the other modes, so that
	they yield and are asked as they would be; any other rule on its own. A model step is asked once for all of them
	where they share it: the answer of the one is used again by the next. A rule without a result for the case, one
	that does not match, leaves none."""
	found: list[Decision] = []
	call = case.previous
	for released in sorted(shadow, key=lambda item: (item.ref.key, item.ref.version)):
		rule = released.rule
		if rule is None:
			continue
		beside = rule.cross_check or registry.action(rule.action).fallback
		evaluated = _evaluate(
			replace(case, previous=call),
			registry,
			[*others, released] if beside else [released],
			guard,
			collected,
		)
		decision = evaluated.decision
		if decision.model_call is not None and decision.model_call.readings:
			call = StoredCall.of(decision.model_call)
		result = _shadow_result(released, decision)
		if result is not None:
			found.append(result)
	return tuple(found)


def _shadow_result(released: ReleasedRule, decision: Decision) -> Decision | None:
	"""What a decision made with a rule in Shadow says about that rule, or None: its own decision where it decided
	alone, and for a cross-check whether its answer confirmed the proposal, with the reason where it did not."""
	rule = released.rule
	crossed = decision.cross_check
	asked = decision.model_call is not None and bool(decision.model_call.readings)
	if rule.cross_check:  # type: ignore[union-attr]
		if crossed is None or crossed.check != released.ref:
			return None
		if crossed.confirmed:
			return decision if decision.rules == (released.ref,) and decision.mode == Mode.SHADOW else None
		if not asked:
			return None
		why = next((item for item in decision.reasons if item.code == "cross_check_not_confirmed"), None)
		return Decision(
			decision.subject,
			decision.generation,
			Outcome.NONE,
			Mode.SHADOW,
			False,
			(released.ref,),
			decision.facts,
			(),
			(why or Reason("cross_check_not_confirmed"),),
			model_call=decision.model_call,
		)
	if decision.rules != (released.ref,) or decision.mode != Mode.SHADOW or decision.cross_check is not None:
		return None
	if decision.outcome in (Outcome.CERTAIN, Outcome.PROPOSAL) or (
		decision.outcome == Outcome.CANDIDATE and asked
	):
		return decision
	return None


def _evaluate(
	case: Case,
	registry: Registry,
	rules: Sequence[ReleasedRule],
	guard: Guard,
	collected: Collected,
) -> Evaluated:
	reasons = [Reason("fact_provider_failed", name) for name in collected.failed]
	names = {trigger.name for trigger in case.triggers}
	evaluations: list[RuleEvaluation] = []
	matching: list[_Candidate] = []
	pending: list[_Candidate] = []
	invalid = False
	for released in sorted(rules, key=lambda item: (item.ref.key, item.ref.version)):
		if released.mode == Mode.OFF:
			continue
		compiled = _compiled(released, registry, names)
		if compiled is None:
			invalid = True
			reasons.append(Reason("rule_invalid", f"{released.ref.key} v{released.ref.version}"))
			evaluations.append(
				RuleEvaluation(
					released.ref, RuleState.RELEASED, released.mode, Truth.UNKNOWN, collected.unknown
				)
			)
			continue
		result = compiled.evaluate(collected.facts)
		rule: Rule = released.rule  # type: ignore[assignment]
		fallback = registry.action(rule.action).fallback
		if result.truth == Truth.TRUE:
			matching.append((released, len(evaluations), compiled))
		waits = (
			result.truth == Truth.UNKNOWN
			and rule.model_step is not None
			and result.unknown <= answer_facts(rule.model_step, registry, rule.trigger).keys()
		)
		if waits:
			pending.append((released, len(evaluations), compiled))
		evaluations.append(
			RuleEvaluation(
				released.ref,
				RuleState.RELEASED,
				released.mode,
				result.truth,
				result.unknown | collected.unknown,
				supported=result.supported or waits or bool(result.unknown & collected.unknown),
				fallback=fallback,
				cross_check=rule.cross_check,
			)
		)
	yielded: set[int] = set()
	if any(_takes_part(item) for item in evaluations if not item.fallback and not item.cross_check):
		for index, item in enumerate(evaluations):
			if item.fallback and _takes_part(item):
				yielded.add(index)
				reasons.append(Reason("fallback_yields", f"{item.rule.key} v{item.rule.version}"))
		matching = [item for item in matching if item[1] not in yielded]
		pending = [item for item in pending if item[1] not in yielded]
	deterministic = [item for item in matching if item[0].rule.model_step is None]  # type: ignore[union-attr]
	crosses: list[_Candidate] = []
	if deterministic:
		for item in sorted(
			(item for item in matching + pending if item not in deterministic), key=lambda item: item[1]
		):
			yielded.add(item[1])
			if item[0].rule.cross_check:  # type: ignore[union-attr]
				crosses.append(item)
			else:
				reasons.append(Reason("model_step_yields", f"{item[0].ref.key} v{item[0].ref.version}"))
		matching, pending = deterministic, []
	single = matching[0] if len(matching) == 1 else pending[0] if not matching and len(pending) == 1 else None
	facts: Mapping[str, object] = collected.facts
	preview, checks, model_call = None, (), None
	group = _one_question(matching, pending) if single is None else []
	if group:
		asked = _model_step(case, registry, group[0][0].rule, collected.facts, guard)  # type: ignore[arg-type]
		model_call = asked.call
		reasons.extend(asked.notes)
		if asked.reason is not None:
			reasons.append(asked.reason)
		facts = freeze({**collected.facts, **asked.facts})  # type: ignore[assignment]
		if asked.reason is None and any(item[0].rule.cross_check for item in group):  # type: ignore[union-attr]
			name = group[0][0].rule.model_step.answer_as  # type: ignore[union-attr]
			facts = freeze({**facts, confirms_key(name): False})  # type: ignore[assignment]
		fits = []
		for item in group:
			again = item[2].evaluate(facts)
			evaluations[item[1]] = replace(
				evaluations[item[1]],
				match=again.truth,
				unknown_facts=again.unknown | collected.unknown,
				model_step=True,
				model_answer=asked.call.answer,
			)
			if again.truth == Truth.TRUE:
				fits.append(item)
		single = fits[0] if len(fits) == 1 else None
		if single is not None and single[0].unproven:
			reasons.append(Reason("gate_not_met_for_models", single[0].unproven))
	if single is not None:
		released, index, compiled = single
		evaluation = evaluations[index]
		rule = released.rule  # type: ignore[assignment]
		if rule.model_step is not None and not group:
			asked = _model_step(case, registry, rule, collected.facts, guard)
			model_call = asked.call
			if released.unproven:
				reasons.append(Reason("gate_not_met_for_models", released.unproven))
			reasons.extend(asked.notes)
			if asked.reason is not None:
				reasons.append(asked.reason)
			facts = freeze({**collected.facts, **asked.facts})  # type: ignore[assignment]
			if rule.cross_check and asked.reason is None:
				facts = freeze({**facts, confirms_key(rule.model_step.answer_as): False})  # type: ignore[assignment]
			if evaluation.match != Truth.TRUE:
				again = compiled.evaluate(facts)
				evaluation = replace(
					evaluation, match=again.truth, unknown_facts=again.unknown | collected.unknown
				)
			evaluation = replace(evaluation, model_step=True, model_answer=asked.call.answer)
		if evaluation.match == Truth.TRUE:
			preview, checks = _preview_and_checks(registry, released, facts, guard, case.company)
			evaluation = replace(
				evaluation, checks=checks, confirmation_checks=registry.confirmation_checks()
			)
			declined = _declined(registry, rule.action, preview, guard) if evaluation.fallback else None
			if declined is not None:
				yielded.add(index)
				reasons += [
					Reason("fallback_declined", f"{released.ref.key} v{released.ref.version}"),
					declined,
				]
				preview, checks = None, ()
		evaluations[index] = evaluation
	standing = [item for position, item in enumerate(evaluations) if position not in yielded]
	verdict = derive_outcome(standing, automatic_allowed=case.automatic_allowed)
	cross_check = None
	if crosses:
		offered = (
			single is not None
			and preview is not None
			and verdict.outcome == Outcome.PROPOSAL
			and verdict.mode == Mode.PROPOSAL
			and verdict.rules == (single[0].ref,)
		)
		if offered:
			chosen, *others = sorted(crosses, key=lambda item: (item[0].ref.key, item[0].ref.version))
			reasons += [
				Reason("cross_check_yields", f"{item[0].ref.key} v{item[0].ref.version}") for item in others
			]
			proposed = Proposed(single[0].ref, single[0].rule.action, preview, verdict.reasons)  # type: ignore[union-attr]
			crossed = _cross_check(case, registry, chosen, proposed, collected, guard)
			facts, model_call = crossed.facts, crossed.call
			reasons += crossed.reasons
			cross_check = CrossCheck(
				single[0].ref, chosen[0].ref, crossed.confirmed, verdict.reasons, crossed.preview
			)
			if crossed.confirmed:
				lifted = confirmed_by(evaluations[single[1]], chosen[0].mode)
				standing = [lifted if item is evaluations[single[1]] else item for item in standing]
				confirmed = derive_outcome(standing, automatic_allowed=case.automatic_allowed)
				ref = chosen[0].ref
				verdict = replace(
					confirmed,
					rules=(ref,) if confirmed.mode == Mode.SHADOW else confirmed.rules,
					reasons=(*confirmed.reasons, Reason("proposal_confirmed", f"{ref.key} v{ref.version}")),
				)
			else:
				reasons.append(Reason("cross_check_not_confirmed", crossed.detail))
		else:
			reasons += [
				Reason("model_step_yields", f"{item[0].ref.key} v{item[0].ref.version}")
				for item in sorted(crosses, key=lambda item: item[1])
			]
	verdict = replace(verdict, reasons=verdict.reasons + tuple(reasons))
	decision = Decision.from_verdict(
		case.subject,
		case.generation,
		verdict,
		facts=facts,
		checks=checks,
		preview=preview,
		model_call=model_call,
		cross_check=cross_check,
	)
	if decision.execute and invalid:
		decision = withheld(decision)
	if not decision.execute:
		return Evaluated(decision)
	return Evaluated(decision, single[0].rule.action, decision.preview)  # type: ignore[index, union-attr]


def withheld(decision: Decision, *reasons: Reason) -> Decision:
	"""A decision that was to be executed, as a proposal for a person instead, with the reasons why; everything else
	of it stays, so that the person can still confirm it."""
	kept = tuple(reason for reason in decision.reasons if reason.code != "certain")
	return replace(
		decision, outcome=Outcome.PROPOSAL, mode=Mode.PROPOSAL, execute=False, reasons=kept + tuple(reasons)
	)


def compare_shadow(
	registry: Registry, trigger: str, document: object, preview: Mapping[str, object], guard: Guard = isolated
) -> Comparison | None:
	"""What the comparer of the trigger says about a subject and the preview of its shadow decision, or None when the
	trigger has no comparer; raises `StepFailed` when the comparer fails or answers with no comparison."""
	comparer = registry.comparer_for(trigger)
	if comparer is None:
		return None
	result = guard("comparison", partial(comparer.compare, document, preview))
	if not isinstance(result, Comparison):
		raise StepFailed("comparison", type(result).__name__)
	return result


def _log_value(value: object) -> str:
	text = " ".join(str(value).split())
	if text and not any(character in text for character in ' "=\\'):
		return text
	return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def log_line(event: str, **fields: object) -> str:
	"""One line of the engine's log: the event and the fields of `LOG_FIELDS` that are given, in that order, each
	value on one line. A field outside `LOG_FIELDS` is refused, so that no fact, amount or text slips in."""
	if not is_name(event):
		raise ValueError(f"the event {event!r} is not a plain name")
	unknown = sorted(set(fields) - set(LOG_FIELDS))
	if unknown:
		raise ValueError(f"the log takes no field {', '.join(unknown)}")
	parts = [f"event={event}"] + [
		f"{key}={_log_value(fields[key])}" for key in LOG_FIELDS if fields.get(key) is not None
	]
	return "automatisierungsbote " + " ".join(parts)
