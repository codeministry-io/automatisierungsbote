"""The evaluation of one case without a site: facts from the providers of the triggers, where a provider that fails
makes its facts unknown; every released rule that is not off evaluated on them; the preview and the checks of the
one rule that matches; the verdict of the core; and the decision that records it. Nothing a pack does makes the
evaluation raise. Also the decision withheld from execution, the comparison of a shadow decision and the log line."""

from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from unittest import TestCase

from automatisierungsbote.core.conditions import Conditions, Group, Row
from automatisierungsbote.core.decision import Decision, Subject
from automatisierungsbote.core.evaluation import (
	ENGINE_EVENTS,
	FAILURE_CODES,
	LOG_FIELDS,
	PREVIEW_CHECK,
	Case,
	ReleasedRule,
	StepFailed,
	collect_facts,
	compare_shadow,
	evaluate_case,
	isolated,
	log_line,
	with_rule,
	withheld,
)
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import ModelAnswer, Outcome
from automatisierungsbote.core.questions import (
	Choice,
	Classification,
	Evidence,
	Extraction,
	Field,
	Image,
	Question,
	QuestionKind,
	RawAnswer,
)
from automatisierungsbote.core.registry import (
	Action,
	Check,
	Comparer,
	Fact,
	FactProvider,
	FactType,
	PromptTemplate,
	Registry,
	Trigger,
)
from automatisierungsbote.core.results import Agreement, CheckResult, Comparison, Reason
from automatisierungsbote.core.rules import ModelStep, Rule, RuleRef, rule_hash

TRIGGER = "bank.booked"
DESCRIPTION = "bank.description"
AMOUNT = "bank.amount"
REFERENCE = "bank.reference"
PARTY = "party.name"
ACTION = "todo.create"
CHECK = "todo.described"
SUBJECT = Subject("Bank Transaction", "BT-0001")


@dataclass
class Document:
	description: str = "Account fee November"
	amount: Decimal = Decimal("7.50")
	reference: str | None = None
	party: str = "Example Supplies Ltd"


def bank_facts(document):
	facts = {DESCRIPTION: document.description, AMOUNT: document.amount}
	if document.reference is not None:
		facts[REFERENCE] = document.reference
	return facts


def party_facts(document):
	return {PARTY: document.party}


def build(facts, parameters):
	return {"description": f"{parameters.get('title', '')} {facts.get(DESCRIPTION, '')}".strip()}


def execute(preview):
	return {"doctype": "ToDo", "name": "TODO-0001"}


def undo(reference, reason):
	return None


def described(facts, preview):
	if preview.get("description"):
		return CheckResult(CHECK, True, Reason("description_given"))
	return CheckResult(CHECK, False, Reason("description_missing"))


def render(facts):
	return "prompt"


def agreeing(document, preview):
	return Comparison(Agreement.AGREED, Reason("same_description"), ("ToDo", "TODO-0002"))


def make_registry(
	*,
	bank=bank_facts,
	party=party_facts,
	build=build,
	check=described,
	extra_check=None,
	comparer=None,
	template=None,
) -> Registry:
	registry = Registry()
	registry.declare(
		Trigger(TRIGGER, "Bank Transaction", "on_submit", lambda document: True, date_field="date"),
		pack="test",
	)
	registry.declare(
		FactProvider(
			"bank.transaction",
			(TRIGGER,),
			(
				Fact(DESCRIPTION, FactType.TEXT, "Description"),
				Fact(AMOUNT, FactType.NUMBER, "Amount"),
				Fact(REFERENCE, FactType.CODE, "Reference"),
			),
			bank,
		),
		pack="test",
	)
	registry.declare(
		FactProvider("party", (TRIGGER,), (Fact(PARTY, FactType.TEXT, "Party"),), party), pack="test"
	)
	registry.declare(Action(ACTION, build, execute, undo), pack="test")
	registry.declare(Check(CHECK, check, (ACTION,)), pack="test")
	if extra_check is not None:
		registry.declare(Check("amount.small", extra_check), pack="test")
	registry.declare(
		template
		or PromptTemplate("party.kind", 1, (PARTY,), render, answer=Classification(("supplier", "other"))),
		pack="test",
	)
	if comparer is not None:
		registry.declare(Comparer("bank.compared", TRIGGER, comparer), pack="test")
	return registry


def rule(key="bank.fees", *, rows=None, version=1, **changes) -> Rule:
	rows = rows or (Row(DESCRIPTION, "starts_with", "Account fee"),)
	values = {
		"key": key,
		"version": version,
		"trigger": TRIGGER,
		"conditions": Conditions((Group(tuple(rows)),)),
		"action": ACTION,
		"parameters": {"title": "Book the fee"},
	}
	return Rule(**(values | changes))


def released(made: Rule, mode=Mode.AUTOMATIC, *, hash=None) -> ReleasedRule:
	return ReleasedRule(RuleRef(made.key, made.version, hash or rule_hash(made)), mode, made)


def case(
	registry: Registry,
	document=None,
	*,
	automatic_allowed=True,
	model="",
	company="",
	ask=None,
	model_steps_allowed=False,
) -> Case:
	return Case(
		subject=SUBJECT,
		generation=1,
		triggers=(registry.trigger(TRIGGER),),
		document=document or Document(),
		automatic_allowed=automatic_allowed,
		model=model,
		company=company,
		ask=ask,
		model_steps_allowed=model_steps_allowed,
	)


def run(rules, *, registry=None, document=None, **options):
	registry = registry or make_registry()
	return evaluate_case(case(registry, document, **options), registry, rules)


def codes(decision: Decision) -> list[str]:
	return [reason.code for reason in decision.reasons]


def failing(*arguments):
	raise RuntimeError("Example Supplies Ltd DE17123456780000000001")


class FactsTest(TestCase):
	def test_collects_the_facts_of_every_provider_of_the_triggers(self):
		registry = make_registry()
		collected = collect_facts(registry, (registry.trigger(TRIGGER),), Document(reference="RE-1001"))
		self.assertEqual(
			dict(collected.facts),
			{
				DESCRIPTION: "Account fee November",
				AMOUNT: Decimal("7.50"),
				REFERENCE: "RE-1001",
				PARTY: "Example Supplies Ltd",
			},
		)
		self.assertIsInstance(collected.facts, MappingProxyType)
		self.assertEqual((collected.unknown, collected.failed), (frozenset(), ()))

	def test_a_provider_that_raises_makes_its_facts_unknown(self):
		registry = make_registry(party=failing)
		collected = collect_facts(registry, (registry.trigger(TRIGGER),), Document())
		self.assertNotIn(PARTY, collected.facts)
		self.assertIn(DESCRIPTION, collected.facts)
		self.assertEqual((collected.unknown, collected.failed), (frozenset({PARTY}), ("party",)))

	def test_a_provider_that_answers_with_something_unusable_fails_as_a_whole(self):
		for answer in (["not", "a", "mapping"], {PARTY: 1.5}, {PARTY: object()}):
			with self.subTest(answer=answer):
				registry = make_registry(party=lambda document, answer=answer: answer)
				collected = collect_facts(registry, (registry.trigger(TRIGGER),), Document())
				self.assertEqual(collected.failed, ("party",))
				self.assertNotIn(PARTY, collected.facts)

	def test_keys_a_provider_does_not_declare_are_left_out(self):
		registry = make_registry(party=lambda document: {PARTY: "Example", "other.key": "x", 3: "y"})
		collected = collect_facts(registry, (registry.trigger(TRIGGER),), Document())
		self.assertEqual(collected.facts[PARTY], "Example")
		self.assertNotIn("other.key", collected.facts)

	def test_a_provider_of_two_triggers_is_asked_once(self):
		asked = []
		registry = Registry()
		for name in ("bank.booked", "bank.cleared"):
			registry.declare(
				Trigger(name, "Bank Transaction", "on_submit", lambda document: True), pack="test"
			)
		registry.declare(
			FactProvider(
				"bank.both",
				("bank.booked", "bank.cleared"),
				(Fact(DESCRIPTION, FactType.TEXT, "Description"),),
				lambda document: asked.append(1) or {DESCRIPTION: "x"},
			),
			pack="test",
		)
		triggers = tuple(registry.entries())
		collect_facts(registry, tuple(entry.declaration for entry in triggers[:2]), Document())
		self.assertEqual(asked, [1])


class OutcomeTest(TestCase):
	def test_one_automatic_rule_that_matches_with_every_check_passed_is_executed(self):
		made = rule()
		evaluated = run([released(made)])
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.CERTAIN, Mode.AUTOMATIC, True)
		)
		self.assertEqual(decision.rules, (made.ref,))
		self.assertEqual(dict(decision.preview), {"description": "Book the fee Account fee November"})
		self.assertEqual(decision.checks, (CheckResult(CHECK, True, Reason("description_given")),))
		self.assertEqual((evaluated.action, evaluated.preview), (ACTION, decision.preview))
		self.assertEqual(codes(decision), ["certain"])
		self.assertEqual((decision.subject, decision.generation), (SUBJECT, 1))

	def test_the_master_switch_caps_automatic_at_proposal(self):
		evaluated = run([released(rule())], automatic_allowed=False)
		self.assertEqual(
			(evaluated.decision.outcome, evaluated.decision.mode, evaluated.decision.execute),
			(Outcome.PROPOSAL, Mode.PROPOSAL, False),
		)
		self.assertEqual(codes(evaluated.decision), ["automatic_not_allowed"])
		self.assertEqual((evaluated.action, evaluated.preview), (None, None))
		self.assertIsNotNone(evaluated.decision.preview)

	def test_each_mode(self):
		for mode, outcome, reason in (
			(Mode.SHADOW, Outcome.CERTAIN, "shadow"),
			(Mode.PROPOSAL, Outcome.PROPOSAL, "mode_proposal"),
		):
			with self.subTest(mode=mode):
				decision = run([released(rule(), mode)]).decision
				self.assertEqual((decision.outcome, decision.mode, decision.execute), (outcome, mode, False))
				self.assertEqual(codes(decision), [reason])
				self.assertIsNotNone(decision.preview)

	def test_a_rule_that_is_off_is_ignored(self):
		decision = run([released(rule(), Mode.OFF)]).decision
		self.assertEqual((decision.outcome, decision.rules, decision.preview), (Outcome.NONE, (), None))
		self.assertEqual(codes(decision), ["no_rule_matches"])

	def test_no_rule_records_none(self):
		decision = run([]).decision
		self.assertEqual((decision.outcome, decision.mode, decision.execute), (Outcome.NONE, Mode.OFF, False))
		self.assertEqual(decision.facts[DESCRIPTION], "Account fee November")

	def test_a_rule_on_an_unknown_fact_supported_by_what_is_known_is_a_candidate(self):
		rows = (
			Row(DESCRIPTION, "starts_with", "Account fee"),
			Row(AMOUNT, "equals", Decimal("7.50")),
			Row(REFERENCE, "equals", "RE-1001"),
		)
		decision = run([released(rule(rows=rows), Mode.PROPOSAL)]).decision
		self.assertEqual((decision.outcome, decision.mode), (Outcome.CANDIDATE, Mode.PROPOSAL))
		self.assertEqual(decision.reasons, (Reason("facts_unknown", REFERENCE),))
		self.assertEqual((decision.preview, decision.checks), (None, ()))

	def test_a_rule_on_an_unknown_fact_that_nothing_known_supports_is_named_but_no_candidate(self):
		for rows in (
			(Row(REFERENCE, "equals", "RE-1001"),),
			(Row(DESCRIPTION, "starts_with", "Account fee"), Row(REFERENCE, "equals", "RE-1001")),
		):
			with self.subTest(rows=rows):
				decision = run([released(rule(rows=rows), Mode.PROPOSAL)]).decision
				self.assertEqual(
					(decision.outcome, decision.rules, decision.execute), (Outcome.NONE, (), False)
				)
				self.assertEqual(
					decision.reasons,
					(Reason("no_rule_matches"), Reason("rule_not_evaluated", f"bank.fees v1: {REFERENCE}")),
				)

	def test_a_known_empty_fact_makes_a_rule_false_not_unknown(self):
		def empty_reference(document):
			return {**bank_facts(document), REFERENCE: None}

		made = rule(rows=(Row(REFERENCE, "equals", "RE-1001"),))
		decision = run([released(made)], registry=make_registry(bank=empty_reference)).decision
		self.assertEqual(decision.reasons, (Reason("no_rule_matches"),))
		self.assertIsNone(decision.facts[REFERENCE])

	def test_a_matching_rule_while_a_provider_failed_is_a_proposal_whatever_it_reads(self):
		decision = run([released(rule())], registry=make_registry(party=failing)).decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(
			decision.reasons,
			(Reason("facts_unknown", PARTY), Reason("fact_provider_failed", "party")),
		)

	def test_a_rule_whose_facts_are_unknown_because_a_provider_failed_stays_a_candidate(self):
		"""A failure is no lack of facts: the case goes to a person, whatever the rule reads."""
		decision = run([released(rule(), Mode.PROPOSAL)], registry=make_registry(bank=failing)).decision
		self.assertEqual((decision.outcome, decision.rules), (Outcome.CANDIDATE, (rule().ref,)))
		self.assertEqual(codes(decision), ["facts_unknown", "fact_provider_failed"])

	def test_a_rule_that_does_not_match_stays_out_when_a_provider_failed(self):
		made = rule(rows=(Row(DESCRIPTION, "starts_with", "Interest"),))
		decision = run([released(made)], registry=make_registry(party=failing)).decision
		self.assertEqual(decision.outcome, Outcome.NONE)
		self.assertEqual(codes(decision), ["no_rule_matches", "fact_provider_failed"])

	def test_several_matching_rules_are_a_proposal_without_a_preview(self):
		first, second = rule("bank.fees"), rule("bank.charges")
		decision = run([released(first), released(second, Mode.PROPOSAL)]).decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(decision.rules, (second.ref, first.ref))
		self.assertEqual((decision.preview, decision.checks), (None, ()))
		self.assertEqual(codes(decision), ["several_rules_match"])

	def test_a_rule_in_shadow_beside_a_rule_that_matches_changes_nothing_and_has_its_result_beside(self):
		first, second = rule("bank.fees"), rule("bank.charges")
		alone = run([released(first)])
		evaluated = run([released(first), released(second, Mode.SHADOW)])
		self.assertEqual(evaluated.decision, alone.decision)
		self.assertEqual((evaluated.action, evaluated.preview), (alone.action, alone.preview))
		(result,) = evaluated.shadows
		self.assertEqual(
			(result.outcome, result.mode, result.execute, result.rules),
			(Outcome.CERTAIN, Mode.SHADOW, False, (second.ref,)),
		)
		self.assertEqual(result.subject, alone.decision.subject)
		self.assertEqual(codes(result), ["shadow"])
		self.assertIsNotNone(result.preview)

	def test_a_rule_in_shadow_that_does_not_match_leaves_no_result(self):
		made = rule("bank.interest", rows=(Row(DESCRIPTION, "starts_with", "Interest"),))
		evaluated = run([released(rule()), released(made, Mode.SHADOW)])
		self.assertEqual(evaluated.shadows, ())
		self.assertTrue(evaluated.decision.execute)

	def test_where_no_other_rule_has_a_result_the_decision_of_a_rule_in_shadow_is_the_decision(self):
		evaluated = run([released(rule(), Mode.SHADOW)])
		self.assertEqual(evaluated.decision.mode, Mode.SHADOW)
		self.assertEqual(evaluated.shadows, ())

	def test_a_failing_check_makes_a_proposal_with_the_preview(self):
		made = rule(parameters={"title": ""}, rows=(Row(AMOUNT, "less_than", Decimal(10)),))
		decision = run([released(made)], document=Document(description="")).decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(decision.reasons, (Reason("check_failed", CHECK),))
		self.assertEqual(decision.checks, (CheckResult(CHECK, False, Reason("description_missing")),))
		self.assertEqual(dict(decision.preview), {"description": ""})

	def test_the_rule_adds_its_checks_to_those_of_the_action(self):
		small = lambda facts, preview: CheckResult(  # noqa: E731
			"amount.small", facts[AMOUNT] < 10, Reason("amount_small")
		)
		made = rule(checks=("amount.small",))
		decision = run([released(made)], registry=make_registry(extra_check=small)).decision
		self.assertEqual([item.check for item in decision.checks], ["amount.small", CHECK])
		self.assertTrue(decision.execute)

	def test_a_check_that_raises_or_answers_wrongly_fails(self):
		for check in (
			failing,
			lambda facts, preview: True,
			lambda facts, preview: CheckResult("other.check", True, Reason("passed")),
		):
			with self.subTest(check=check):
				decision = run([released(rule())], registry=make_registry(check=check)).decision
				self.assertEqual(decision.checks, (CheckResult(CHECK, False, Reason("check_error")),))
				self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))

	def test_a_preview_that_cannot_be_built_fails_the_engine_check_and_keeps_no_preview(self):
		for builder in (failing, lambda facts, parameters: ["not a mapping"], lambda f, p: {"amount": 1.5}):
			with self.subTest(builder=builder):
				decision = run([released(rule())], registry=make_registry(build=builder)).decision
				self.assertEqual(
					decision.checks, (CheckResult(PREVIEW_CHECK, False, Reason("preview_failed")),)
				)
				self.assertEqual(
					(decision.outcome, decision.preview, decision.execute), (Outcome.PROPOSAL, None, False)
				)

	def test_the_action_is_given_the_rule_it_runs_for_beside_its_parameters(self):
		seen = []

		def build_and_look(facts, parameters):
			seen.append(dict(parameters))
			return {"description": "x"}

		made = rule(parameters={"title": "Book the fee", "rule": "overwritten"})
		registry = make_registry(build=build_and_look)
		evaluate_case(case(registry, company="Example GmbH"), registry, [released(made)])
		self.assertEqual(
			seen,
			[
				{
					"title": "Book the fee",
					"rule": {"key": "bank.fees", "version": 1, "company": "Example GmbH"},
				}
			],
		)
		self.assertEqual(
			dict(with_rule({"title": "x"}, made.ref, "Example GmbH")["rule"]),
			{"key": "bank.fees", "version": 1, "company": "Example GmbH"},
		)

	def test_the_facts_given_to_the_action_and_the_checks_are_read_only(self):
		seen = []

		def build_and_look(facts, parameters):
			seen.append((type(facts), type(parameters)))
			return {"description": "x"}

		run([released(rule())], registry=make_registry(build=build_and_look))
		self.assertEqual(seen, [(MappingProxyType, MappingProxyType)])


class InvalidRuleTest(TestCase):
	def test_a_rule_that_cannot_be_read_compiled_or_does_not_fit_its_hash_could_match(self):
		made = rule()
		for item in (
			ReleasedRule(made.ref, Mode.AUTOMATIC, None),
			released(made, hash="f" * 64),
			released(rule(rows=(Row("no.such_fact", "equals", "x"),))),
			released(rule(trigger="other.trigger")),
			ReleasedRule(RuleRef("bank.other", 1, made.ref.hash), Mode.AUTOMATIC, made),
		):
			with self.subTest(item=item):
				decision = run([item]).decision
				self.assertEqual((decision.outcome, decision.execute), (Outcome.CANDIDATE, False))
				self.assertEqual(codes(decision), ["facts_unknown", "rule_invalid"])
				self.assertEqual(decision.reasons[1].detail, f"{item.ref.key} v{item.ref.version}")

	def test_an_invalid_rule_beside_a_matching_one_withholds_the_execution(self):
		lost = ReleasedRule(RuleRef("bank.lost", 1, "0" * 64), Mode.PROPOSAL)
		decision = run([released(rule()), lost]).decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(decision.reasons, (Reason("rule_invalid", "bank.lost v1"),))
		self.assertIsNotNone(decision.preview)

	def test_an_invalid_rule_in_shadow_beside_a_matching_one_changes_nothing(self):
		lost = ReleasedRule(RuleRef("bank.lost", 1, "0" * 64), Mode.SHADOW)
		evaluated = run([released(rule()), lost])
		self.assertEqual(evaluated.decision, run([released(rule())]).decision)
		self.assertEqual(evaluated.shadows, ())

	def test_in_shadow_an_invalid_rule_beside_leaves_the_class_the_rule_reaches(self):
		lost = ReleasedRule(RuleRef("bank.lost", 1, "0" * 64), Mode.SHADOW)
		decision = run([released(rule(), Mode.SHADOW), lost]).decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.CERTAIN, Mode.SHADOW, False)
		)
		self.assertEqual(codes(decision), ["shadow", "rule_invalid"])


class ConfirmationCheckTest(TestCase):
	"""A check that only decides whether a person confirms: in shadow its failure leaves the decision certain and is
	named, in any other mode it makes a proposal as every failed check does."""

	def registry(self):
		registry = make_registry()

		def capped(facts, preview):
			return CheckResult("amount.capped", False, Reason("cap_not_set"))

		registry.declare(Check("amount.capped", capped, (ACTION,), confirmation_only=True), pack="test")
		return registry

	def test_in_shadow_the_decision_stays_certain_and_says_a_person_would_confirm(self):
		decision = run([released(rule(), Mode.SHADOW)], registry=self.registry()).decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, False))
		self.assertEqual(decision.reasons, (Reason("shadow"), Reason("confirmation_needed", "amount.capped")))
		self.assertEqual(
			[(item.check, item.passed) for item in decision.checks], [("amount.capped", False), (CHECK, True)]
		)

	def test_in_automatic_nothing_is_executed(self):
		decision = run([released(rule())], registry=self.registry()).decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(decision.reasons, (Reason("check_failed", "amount.capped"),))


class ModelStepTest(TestCase):
	def test_a_rule_with_a_model_step_records_no_answer_and_becomes_a_proposal(self):
		made = rule(model_step=ModelStep("party.kind", 1, "party_kind"))
		decision = run([released(made)], model="example-model").decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(codes(decision), ["model_no_answer", "model_adapter_missing"])
		call = decision.model_call
		self.assertEqual(
			(
				call.template,
				call.template_version,
				call.model,
				call.answer,
				call.raw_answer,
				call.duration_ms,
			),
			("party.kind", 1, "example-model", ModelAnswer.NO_ANSWER, "", 0),
		)
		self.assertEqual(dict(call.facts_sent), {})

	def test_without_a_model_the_record_names_none(self):
		made = rule(model_step=ModelStep("party.kind", 1, "party_kind"))
		self.assertEqual(run([released(made, Mode.SHADOW)]).decision.model_call.model, "none")

	def test_a_rule_without_a_model_step_has_no_model_call(self):
		self.assertIsNone(run([released(rule())]).decision.model_call)


MODEL = "example-model (custom/example-model-1)"
STEP = ModelStep("party.kind", 1, "party_kind")


class Stub:
	"""Stands in for the model adapter: records each question and answers with the given text or failure."""

	def __init__(self, text: str = '{"answer": "supplier"}', failure: str = "", duration: int = 120):
		self.questions: list[Question] = []
		self.text, self.failure, self.duration = text, failure, duration

	def __call__(self, question: Question) -> RawAnswer:
		self.questions.append(question)
		return RawAnswer(self.text, MODEL, self.duration, self.failure)


def answering(builder=build):
	"""A registry whose action shows the kind of party the model answered in its preview."""

	def build_with_kind(facts, parameters):
		return {**builder(facts, parameters), "kind": str(facts.get("party_kind", ""))}

	return make_registry(build=build_with_kind)


def answering_with(template: PromptTemplate) -> Registry:
	"""The registry of `answering` with another declaration of the template `party.kind`."""

	def build_with_kind(facts, parameters):
		return {**build(facts, parameters), "kind": str(facts.get("party_kind", ""))}

	return make_registry(build=build_with_kind, template=template)


def ask(rules, stub=None, *, registry=None, **options):
	stub = stub if stub is not None else Stub()
	options = {"model": "example-model", "ask": stub, "model_steps_allowed": True} | options
	return run(rules, registry=registry or answering(), **options), stub


class ModelQuestionTest(TestCase):
	def test_a_valid_label_becomes_a_fact_the_action_and_the_checks_read(self):
		evaluated, stub = ask([released(rule(model_step=STEP))])
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.CERTAIN, Mode.AUTOMATIC, True)
		)
		self.assertEqual(codes(decision), ["certain"])
		self.assertEqual(decision.facts["party_kind"], "supplier")
		self.assertEqual(decision.preview["kind"], "supplier")
		(question,) = stub.questions
		self.assertEqual(
			(question.template, question.template_version, question.kind, question.allowed, question.prompt),
			("party.kind", 1, QuestionKind.CLASSIFICATION, ("supplier", "other"), "prompt"),
		)
		self.assertEqual(dict(question.facts_sent), {PARTY: "Example Supplies Ltd"})
		call = decision.model_call
		self.assertEqual(
			(
				call.template,
				call.template_version,
				call.model,
				call.answer,
				call.raw_answer,
				call.duration_ms,
			),
			("party.kind", 1, MODEL, ModelAnswer.VALID, '{"answer": "supplier"}', 120),
		)
		self.assertEqual(dict(call.facts_sent), {PARTY: "Example Supplies Ltd"})
		self.assertEqual(dict(call.answer_facts), {"party_kind": "supplier"})
		self.assertEqual(
			decision.content()["model_call"]["question"], question.form() | {"allowed": ("supplier", "other")}
		)

	def test_only_the_facts_the_template_names_are_sent(self):
		evaluated, stub = ask([released(rule(model_step=STEP))], document=Document(reference="RE-1001"))
		self.assertEqual(set(stub.questions[0].facts_sent), {PARTY})
		self.assertIn(REFERENCE, evaluated.decision.facts)

	def test_a_shadow_rule_asks_the_model_and_records_what_it_would_do(self):
		evaluated, stub = ask([released(rule(model_step=STEP), Mode.SHADOW)])
		self.assertEqual(len(stub.questions), 1)
		self.assertEqual((evaluated.decision.outcome, evaluated.decision.execute), (Outcome.CERTAIN, False))
		self.assertEqual(codes(evaluated.decision), ["shadow"])

	def test_an_answer_outside_the_allowed_set_is_no_answer_and_a_proposal(self):
		evaluated, _stub = ask([released(rule(model_step=STEP))], Stub('{"answer": "<b>customer</b>"}'))
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(codes(decision), ["model_no_answer", "model_answer_invalid"])
		self.assertEqual(decision.reasons[1].detail, "answer_not_allowed")
		self.assertNotIn("party_kind", decision.facts)
		call = decision.model_call
		self.assertEqual(
			(call.answer, call.raw_answer), (ModelAnswer.NO_ANSWER, '{"answer": "<b>customer</b>"}')
		)
		self.assertEqual(dict(call.answer_facts), {})
		self.assertEqual(decision.preview["kind"], "")

	def test_a_failure_of_the_adapter_is_no_answer_with_its_reason(self):
		for failure in ("model_timeout", "model_provider_error", "model_disabled", "flow_missing"):
			with self.subTest(failure=failure):
				evaluated, _stub = ask([released(rule(model_step=STEP))], Stub("", failure, 30000))
				decision = evaluated.decision
				self.assertEqual(codes(decision), ["model_no_answer", failure])
				self.assertEqual(
					(
						decision.model_call.raw_answer,
						decision.model_call.duration_ms,
						decision.model_call.model,
					),
					("", 30000, MODEL),
				)
				self.assertEqual(dict(decision.model_call.facts_sent), {PARTY: "Example Supplies Ltd"})

	def test_the_question_carries_the_limits_the_template_declares_and_the_decision_records_them(self):
		template = PromptTemplate(
			"party.kind",
			1,
			(PARTY,),
			render,
			answer=Classification(("supplier", "other")),
			max_tokens=4096,
			timeout_seconds=90,
		)
		evaluated, stub = ask([released(rule(model_step=STEP))], registry=answering_with(template))
		(question,) = stub.questions
		self.assertEqual((question.max_tokens, question.timeout_seconds), (4096, 90))
		recorded = evaluated.decision.content()["model_call"]["question"]
		self.assertEqual((recorded["max_tokens"], recorded["timeout_seconds"]), (4096, 90))
		default, _stub = ask([released(rule(model_step=STEP))])
		recorded = default.decision.content()["model_call"]["question"]
		self.assertEqual((recorded["max_tokens"], recorded["timeout_seconds"]), (512, 30))

	def test_an_answer_cut_at_the_length_limit_is_no_answer_and_keeps_what_came_back(self):
		cut = '{"answer": "suppl'
		evaluated, _stub = ask([released(rule(model_step=STEP))], Stub(cut, "model_answer_truncated", 4100))
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(codes(decision), ["model_no_answer", "model_answer_truncated"])
		self.assertNotIn("party_kind", decision.facts)
		call = decision.model_call
		self.assertEqual((call.answer, call.raw_answer, call.duration_ms), (ModelAnswer.NO_ANSWER, cut, 4100))
		self.assertEqual(dict(call.answer_facts), {})

	def test_a_valid_text_that_came_too_late_is_no_answer(self):
		late = '{"answer": "supplier"}'
		evaluated, _stub = ask([released(rule(model_step=STEP))], Stub(late, "model_timeout", 31000))
		self.assertEqual(codes(evaluated.decision), ["model_no_answer", "model_timeout"])
		self.assertNotIn("party_kind", evaluated.decision.facts)
		self.assertEqual(evaluated.decision.model_call.raw_answer, late)

	def test_an_adapter_that_raises_or_answers_with_something_else_is_no_answer(self):
		for adapter in (failing, lambda question: '{"answer": "supplier"}'):
			with self.subTest(adapter=adapter):
				evaluated, _stub = ask([released(rule(model_step=STEP))], adapter)
				self.assertEqual(codes(evaluated.decision), ["model_no_answer", "model_call_failed"])
				call = evaluated.decision.model_call
				self.assertEqual((call.model, call.raw_answer, call.duration_ms), ("example-model", "", 0))
				self.assertEqual(dict(call.facts_sent), {PARTY: "Example Supplies Ltd"})

	def test_without_the_company_allowing_model_steps_the_model_is_not_asked(self):
		evaluated, stub = ask([released(rule(model_step=STEP))], model_steps_allowed=False)
		self.assertEqual(stub.questions, [])
		self.assertEqual(codes(evaluated.decision), ["model_no_answer", "model_steps_not_allowed"])
		self.assertEqual(evaluated.decision.model_call.model, "example-model")

	def test_the_model_is_not_asked_for_a_rule_that_does_not_match_or_could_only_match(self):
		for rows in ((Row(DESCRIPTION, "starts_with", "Interest"),), (Row(REFERENCE, "equals", "RE-1001"),)):
			with self.subTest(rows=rows):
				evaluated, stub = ask([released(rule(rows=rows, model_step=STEP))])
				self.assertEqual(stub.questions, [])
				self.assertIsNone(evaluated.decision.model_call)

	def test_the_model_is_not_asked_when_several_rules_match(self):
		evaluated, stub = ask(
			[released(rule("bank.fees", model_step=STEP)), released(rule("bank.kinds", model_step=STEP))]
		)
		self.assertEqual(stub.questions, [])
		self.assertEqual(codes(evaluated.decision), ["several_rules_match"])

	def test_a_rule_with_a_model_step_yields_to_a_deterministic_rule_that_matches(self):
		deterministic = rule("bank.fees")
		asking = rule("bank.kinds", model_step=STEP)
		evaluated, stub = ask([released(deterministic), released(asking)])
		self.assertEqual(stub.questions, [])
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.rules, decision.execute),
			(Outcome.CERTAIN, (deterministic.ref,), True),
		)
		self.assertEqual(decision.reasons, (Reason("certain"), Reason("model_step_yields", "bank.kinds v1")))
		self.assertIsNone(decision.model_call)
		pending = rule("bank.kinds", rows=(Row("party_kind", "equals", "supplier"),), model_step=STEP)
		evaluated, stub = ask([released(deterministic), released(pending)])
		self.assertEqual((stub.questions, evaluated.decision.rules), ([], (deterministic.ref,)))
		self.assertEqual(codes(evaluated.decision), ["certain", "model_step_yields"])

	def test_a_required_fact_that_is_unknown_or_empty_keeps_the_question_from_being_asked(self):
		template = PromptTemplate(
			"party.kind",
			1,
			(PARTY, REFERENCE),
			render,
			answer=Classification(("supplier", "other")),
			required=(PARTY, REFERENCE),
		)
		registry = make_registry(template=template)
		evaluated, stub = ask([released(rule(model_step=STEP))], registry=registry)
		self.assertEqual(stub.questions, [])
		self.assertEqual(evaluated.decision.reasons[-1], Reason("model_facts_missing", REFERENCE))
		registry = make_registry(template=template, party=lambda document: {PARTY: None})
		evaluated, stub = ask(
			[released(rule(model_step=STEP))], registry=registry, document=Document(reference="RE-1")
		)
		self.assertEqual(stub.questions, [])
		self.assertEqual(evaluated.decision.reasons[-1], Reason("model_facts_missing", PARTY))
		evaluated, stub = ask(
			[released(rule(model_step=STEP))],
			registry=make_registry(template=template),
			document=Document(reference="RE-1"),
		)
		self.assertEqual(len(stub.questions), 1)

	def test_a_redaction_sends_a_derived_fact_in_place_of_the_raw_one(self):
		rendered = []

		def redact(facts):
			return {"party.initial": facts[PARTY][:1]}

		def render_sent(facts):
			rendered.append(dict(facts))
			return f"Party starting with {facts['party.initial']}"

		template = PromptTemplate(
			"party.kind",
			1,
			(PARTY,),
			render_sent,
			answer=Classification(("supplier", "other")),
			redact=redact,
		)
		evaluated, stub = ask([released(rule(model_step=STEP))], registry=make_registry(template=template))
		self.assertEqual(rendered, [{"party.initial": "E"}])
		self.assertEqual(dict(stub.questions[0].facts_sent), {"party.initial": "E"})
		self.assertEqual(stub.questions[0].prompt, "Party starting with E")
		self.assertEqual(dict(evaluated.decision.model_call.facts_sent), {"party.initial": "E"})
		self.assertEqual(evaluated.decision.facts[PARTY], "Example Supplies Ltd")

	def test_a_redaction_or_a_rendering_that_fails_asks_nothing(self):
		answer = Classification(("supplier", "other"))
		for template, detail in (
			(PromptTemplate("party.kind", 1, (PARTY,), render, answer=answer, redact=failing), "redact"),
			(
				PromptTemplate("party.kind", 1, (PARTY,), render, answer=answer, redact=lambda facts: ["x"]),
				"redact",
			),
			(
				PromptTemplate(
					"party.kind", 1, (PARTY,), render, answer=answer, redact=lambda facts: {"a": 1.5}
				),
				"redact",
			),
			(PromptTemplate("party.kind", 1, (PARTY,), failing, answer=answer), "render"),
			(PromptTemplate("party.kind", 1, (PARTY,), lambda facts: " ", answer=answer), "render"),
			(PromptTemplate("party.kind", 1, (PARTY,), lambda facts: 7, answer=answer), "render"),
		):
			with self.subTest(detail=detail):
				evaluated, stub = ask(
					[released(rule(model_step=STEP))], registry=make_registry(template=template)
				)
				self.assertEqual(stub.questions, [])
				self.assertEqual(evaluated.decision.reasons[-1], Reason("model_prompt_failed", detail))
				self.assertEqual(dict(evaluated.decision.model_call.facts_sent), {})

	def test_a_choice_offers_the_values_of_a_parameter_or_of_a_fact(self):
		by_parameter = PromptTemplate("party.kind", 1, (PARTY,), render, answer=Choice(parameter="accounts"))
		made = rule(parameters={"title": "Book", "accounts": ["4970", "4980"]}, model_step=STEP)
		evaluated, stub = ask(
			[released(made)], Stub('{"answer": "4980"}'), registry=make_registry(template=by_parameter)
		)
		self.assertEqual(stub.questions[0].allowed, ("4970", "4980"))
		self.assertEqual(evaluated.decision.facts["party_kind"], "4980")
		by_fact = PromptTemplate("party.kind", 1, (PARTY, REFERENCE), render, answer=Choice(fact=REFERENCE))
		registry = make_registry(
			template=by_fact,
			bank=lambda document: {DESCRIPTION: document.description, REFERENCE: ("RE-1", "RE-2")},
		)
		evaluated, stub = ask(
			[released(rule(model_step=STEP))], Stub('{"answer": "RE-2"}'), registry=registry
		)
		self.assertEqual(stub.questions[0].allowed, ("RE-1", "RE-2"))
		self.assertEqual(evaluated.decision.model_call.answer, ModelAnswer.VALID)
		evaluated, stub = ask(
			[released(rule(model_step=STEP))],
			registry=make_registry(template=by_fact),
			document=Document(reference="RE-1"),
		)
		self.assertEqual(stub.questions, [])
		self.assertEqual(evaluated.decision.reasons[-1], Reason("model_choices_unknown", REFERENCE))

	def test_an_extraction_adds_one_fact_per_field(self):
		template = PromptTemplate(
			"party.kind",
			1,
			(PARTY,),
			render,
			answer=Extraction((Field("number", FactType.CODE), Field("amount", FactType.NUMBER, places=2))),
		)
		evaluated, stub = ask(
			[released(rule(model_step=STEP))],
			Stub('{"number": "RE-7", "amount": 12.50}'),
			registry=make_registry(template=template),
		)
		self.assertEqual(stub.questions[0].kind, QuestionKind.EXTRACTION)
		self.assertEqual(
			{key: evaluated.decision.facts[key] for key in ("party_kind.number", "party_kind.amount")},
			{"party_kind.number": "RE-7", "party_kind.amount": Decimal("12.50")},
		)

	def test_a_rule_that_tests_only_its_answer_stays_a_candidate_without_one(self):
		made = rule(rows=(Row("party_kind", "equals", "supplier"),), model_step=STEP)
		evaluated, stub = ask([released(made)], Stub("I think it is a supplier."))
		self.assertEqual(len(stub.questions), 2)
		decision = evaluated.decision
		self.assertEqual((decision.outcome, decision.rules), (Outcome.CANDIDATE, (made.ref,)))
		self.assertEqual(codes(decision), ["facts_unknown", "model_answer_invalid"])

	def test_conditions_on_the_answer_are_tested_once_it_is_given(self):
		rows = (Row(DESCRIPTION, "starts_with", "Account fee"), Row("party_kind", "equals", "supplier"))
		made = rule(rows=rows, model_step=STEP)
		evaluated, stub = ask([released(made)])
		self.assertEqual(len(stub.questions), 1)
		self.assertEqual((evaluated.decision.outcome, evaluated.decision.execute), (Outcome.CERTAIN, True))
		evaluated, stub = ask([released(made)], Stub('{"answer": "other"}'))
		self.assertEqual(len(stub.questions), 1)
		decision = evaluated.decision
		self.assertEqual((decision.outcome, decision.preview, decision.checks), (Outcome.NONE, None, ()))
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
		evaluated, stub = ask([released(made)], Stub("I think it is a supplier."))
		decision = evaluated.decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CANDIDATE, False))
		self.assertEqual(codes(decision), ["facts_unknown", "model_answer_invalid"])
		other = rule(
			rows=(
				Row(DESCRIPTION, "starts_with", "Account fee"),
				Row(REFERENCE, "equals", "x"),
				Row("party_kind", "equals", "supplier"),
			),
			model_step=STEP,
		)
		evaluated, stub = ask([released(other)])
		self.assertEqual(stub.questions, [])

	def test_the_action_is_given_the_name_of_the_answer(self):
		seen = []

		def build_and_look(facts, parameters):
			seen.append(dict(parameters["rule"]))
			return {"description": "x"}

		ask(
			[released(rule(model_step=STEP))],
			registry=make_registry(build=build_and_look),
			company="Example GmbH",
		)
		self.assertEqual(
			seen, [{"key": "bank.fees", "version": 1, "company": "Example GmbH", "answer_as": "party_kind"}]
		)


class WithheldTest(TestCase):
	def test_a_decision_withheld_from_execution_is_a_proposal_with_the_reason(self):
		decision = run([released(rule())]).decision
		failed = withheld(decision, Reason("execution_failed", "ValidationError: the account is disabled"))
		self.assertEqual(withheld(decision).reasons, ())
		self.assertEqual(
			(failed.outcome, failed.mode, failed.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(
			failed.reasons, (Reason("execution_failed", "ValidationError: the account is disabled"),)
		)
		self.assertEqual(
			(failed.rules, failed.facts, failed.checks, failed.preview),
			(decision.rules, decision.facts, decision.checks, decision.preview),
		)
		self.assertEqual(failed.duplicate_key, decision.duplicate_key)


class ComparisonTest(TestCase):
	def test_the_comparer_of_the_trigger_answers(self):
		registry = make_registry(comparer=agreeing)
		comparison = compare_shadow(registry, TRIGGER, Document(), {"description": "x"})
		self.assertEqual(comparison.agreement, Agreement.AGREED)

	def test_without_a_comparer_there_is_nothing_to_compare(self):
		self.assertIsNone(compare_shadow(make_registry(), TRIGGER, Document(), {}))

	def test_a_comparer_that_raises_or_answers_wrongly_fails_the_step(self):
		for comparer in (failing, lambda document, preview: "agreed"):
			with self.subTest(comparer=comparer), self.assertRaises(StepFailed) as raised:
				compare_shadow(make_registry(comparer=comparer), TRIGGER, Document(), {})
			self.assertEqual(raised.exception.step, "comparison")


class GuardTest(TestCase):
	def test_the_guard_without_a_database_names_the_step_and_the_class_of_the_error(self):
		self.assertEqual(isolated("facts", lambda: 3), 3)
		with self.assertRaises(StepFailed) as raised:
			isolated("facts", lambda: failing())
		self.assertEqual((raised.exception.step, raised.exception.error), ("facts", "RuntimeError"))
		self.assertNotIn("Example", str(raised.exception))

	def test_a_guard_of_the_site_decides_what_a_failure_is(self):
		steps = []

		def guard(step, call):
			steps.append(step)
			return call()

		made = rule()
		registry = make_registry()
		evaluate_case(case(registry), registry, [released(made)], guard=guard)
		self.assertEqual(steps, ["facts", "facts", "preview", "check"])


class LogLineTest(TestCase):
	def test_a_line_holds_the_event_and_the_fields_it_names_in_a_fixed_order(self):
		line = log_line("decided", outcome="certain", subject="Bank Transaction:BT-0001", generation=2)
		self.assertEqual(
			line,
			'automatisierungsbote event=decided subject="Bank Transaction:BT-0001" generation=2 outcome=certain',
		)

	def test_values_are_one_line_and_quoted_when_they_need_it(self):
		line = log_line("failed", error='Bad "x"\nnext', subject="", count=None)
		self.assertEqual(line, 'automatisierungsbote event=failed subject="" error="Bad \\"x\\" next"')

	def test_a_line_of_a_model_call_counts_the_tokens_the_provider_reported(self):
		line = log_line("model_asked", model="m", duration_ms=5, tokens_in=1200, tokens_out=80)
		self.assertEqual(
			line, "automatisierungsbote event=model_asked model=m duration_ms=5 tokens_in=1200 tokens_out=80"
		)

	def test_a_field_that_is_not_an_id_or_a_class_is_refused(self):
		for fields in ({"facts": "x"}, {"amount": "1"}, {"detail": "y"}):
			with self.subTest(fields=fields), self.assertRaises(ValueError):
				log_line("decided", **fields)
		with self.assertRaises(ValueError):
			log_line("Decided")

	def test_the_limits_of_a_model_call_fit_a_line(self):
		line = log_line("model_asked", reason="model_answer_truncated", max_tokens=512, timeout_seconds=30)
		self.assertEqual(
			line,
			"automatisierungsbote event=model_asked max_tokens=512 timeout_seconds=30 reason=model_answer_truncated",
		)

	def test_the_fields_of_a_decision_fit_a_line(self):
		made = rule(model_step=ModelStep("party.kind", 1, "party_kind"))
		decision = run([released(made)]).decision
		line = log_line("decided", **decision.log_fields())
		self.assertIn("model_answer=no_answer", line)
		self.assertNotIn("Account fee", line)
		self.assertTrue(set(decision.log_fields()) <= set(LOG_FIELDS))


class ConstantsTest(TestCase):
	def test_the_engine_hooks_the_submit_and_the_insert_and_names_its_failures(self):
		self.assertEqual(ENGINE_EVENTS, ("on_submit", "after_insert"))
		self.assertEqual(
			FAILURE_CODES,
			frozenset({"fact_provider_failed", "rule_invalid", "execution_failed", "model_optional_failed"}),
		)
		self.assertEqual(PREVIEW_CHECK, "engine.preview")


class EvidenceAndImagesTest(TestCase):
	PAGES = (Image(1, "image/png", b"\x89PNG invented one"), Image(2, "image/png", b"\x89PNG invented two"))

	def template(self, **changes):
		values = {
			"answer": Choice(fact=REFERENCE, evidence=Evidence((DESCRIPTION,), none=("none",))),
			"required": (DESCRIPTION,),
		}
		return PromptTemplate("party.kind", 1, (DESCRIPTION, REFERENCE), render, **(values | changes))

	def run_with(self, text, template=None, **options):
		registry = make_registry(
			template=template or self.template(),
			bank=lambda document: {
				DESCRIPTION: document.description,
				REFERENCE: ("RE-1", "RE-2", "none"),
			},
		)
		return ask([released(rule(model_step=STEP))], Stub(text), registry=registry, **options)

	def test_the_question_carries_the_evidence_the_template_declares_and_a_found_quote_is_valid(self):
		reply = '{"answer": "RE-2", "evidence": {"source": "bank.description", "quote": "Account fee"}}'
		evaluated, stub = self.run_with(reply)
		(question,) = stub.questions
		self.assertEqual(question.evidence, Evidence((DESCRIPTION,), none=("none",)))
		decision = evaluated.decision
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
		self.assertEqual(decision.facts["party_kind"], "RE-2")
		self.assertEqual(decision.facts["party_kind.evidence_quote"], "Account fee")
		self.assertEqual(tuple(decision.model_call.question["evidence"]["sources"]), (DESCRIPTION,))

	def test_a_quote_that_is_not_in_the_fact_is_no_answer_with_the_detail_evidence_not_found(self):
		reply = '{"answer": "RE-2", "evidence": {"source": "bank.description", "quote": "Invented words"}}'
		evaluated, _stub = self.run_with(reply)
		self.assertEqual(evaluated.decision.model_call.answer, ModelAnswer.NO_ANSWER)
		self.assertEqual(evaluated.decision.reasons[-1], Reason("model_answer_invalid", "evidence_not_found"))
		self.assertNotIn("party_kind", evaluated.decision.facts)

	def test_a_none_value_needs_no_evidence(self):
		evaluated, _stub = self.run_with('{"answer": "none", "evidence": null}')
		self.assertEqual(evaluated.decision.facts["party_kind"], "none")

	def test_a_template_sends_images_and_the_decision_records_hash_and_page_only(self):
		template = self.template(images=lambda facts: self.PAGES)
		evaluated, stub = self.run_with('{"answer": "none", "evidence": null}', template=template)
		(question,) = stub.questions
		self.assertEqual(question.images, self.PAGES)
		recorded = evaluated.decision.model_call.question["images"]
		self.assertEqual([item["page"] for item in recorded], [1, 2])
		self.assertEqual([item["sha256"] for item in recorded], [page.sha256 for page in self.PAGES])
		self.assertNotIn("invented", repr(evaluated.decision.model_call))

	def test_images_are_built_from_what_is_sent(self):
		seen = []

		def pages(facts):
			seen.append(dict(facts))
			return self.PAGES

		def redact(facts):
			return {**facts, DESCRIPTION: "redacted"}

		self.run_with(
			'{"answer": "none", "evidence": null}', template=self.template(images=pages, redact=redact)
		)
		self.assertEqual(seen[0][DESCRIPTION], "redacted")

	def test_images_that_cannot_be_built_ask_nothing(self):
		def failing(facts):
			raise RuntimeError("no pages")

		for images in (failing, lambda facts: "pages"):
			evaluated, stub = self.run_with("{}", template=self.template(images=images))
			self.assertEqual(stub.questions, [])
			self.assertEqual(evaluated.decision.reasons[-1], Reason("model_prompt_failed", "images"))
