"""A question that follows a question: a template may name a second question (`Then`) that the engine asks of the same
models once the answer of the first is settled, on the facts the first settled, where the stage between them makes the
facts the second sends and the facts that rules test. Both calls are recorded, the second is reused from an earlier
decision of the case where it still fits, and a rule with the template of the first question may test the facts of both."""

import json
from dataclasses import replace
from unittest import TestCase

from automatisierungsbote.core.conditions import Row
from automatisierungsbote.core.decision import Decision, InvalidDecision, ModelCall, ReadingRecord, StoredCall
from automatisierungsbote.core.evaluation import Case, evaluate_case
from automatisierungsbote.core.outcome import ModelAnswer, Outcome
from automatisierungsbote.core.questions import Classification, Field, Many, Record
from automatisierungsbote.core.readings import Given
from automatisierungsbote.core.registry import (
	Fact,
	FactType,
	InvalidEntry,
	PromptTemplate,
	Reading,
	Registry,
	Stage,
	Then,
)
from automatisierungsbote.core.results import Reason
from automatisierungsbote.core.rules import InvalidRule, ModelStep, answer_facts, validate_rule
from automatisierungsbote.tests.test_evaluation import (
	PARTY,
	SUBJECT,
	TRIGGER,
	Document,
	codes,
	make_registry,
	released,
	render,
	rule,
)
from automatisierungsbote.tests.test_evaluation_readings import FIRST, SECOND, Script

SEEN = "party_seen"
OK = "party_ok"
LEAD = "party.kind"
FOLLOW = "party.check"
SUPPLIER = '{"answer": "supplier"}'
YES = '{"answer": "yes"}'
NO = '{"answer": "no"}'
STEP = ModelStep(LEAD, 1, "kind")
FACTS = (
	Fact(SEEN, FactType.TEXT, "The party as the follow-up sees it"),
	Fact(OK, FactType.BOOLEAN, "Checked"),
)


def prepare(facts, given):
	return Stage({SEEN: str(facts[PARTY]).upper()}, state=[item.label for item in given])


def conclude(state, answer):
	return {OK: answer is not None and answer.get("second") == "yes"}


def follow_up(**changes) -> Then:
	values = {
		"template": FOLLOW,
		"answer_as": "second",
		"version": 1,
		"facts": FACTS,
		"prepare": prepare,
		"conclude": conclude,
	}
	return Then(**(values | changes))


def lead(**changes) -> PromptTemplate:
	values = {"answer": Classification(("supplier", "other")), "then": follow_up()}
	return PromptTemplate(LEAD, 1, (PARTY,), render, **(values | changes))


def follow(version=1, sends=(SEEN,), **changes) -> PromptTemplate:
	values = {
		"answer": Classification(("yes", "no")),
		"required": (SEEN,),
		"render": lambda facts: f"is {facts[SEEN]} right",
	}
	values |= changes
	return PromptTemplate(FOLLOW, version, sends, values.pop("render"), **values)


def chain_registry(first=None, second=None) -> Registry:
	registry = make_registry(template=first or lead())
	registry.declare(second or follow(), pack="test")
	return registry


def asking(
	first: Script | None,
	second: Script | None = None,
	*,
	registry=None,
	previous=None,
	rows=(),
	step=STEP,
):
	registry = registry or chain_registry()
	case = Case(
		subject=SUBJECT,
		generation=1,
		triggers=(registry.trigger(TRIGGER),),
		document=Document(),
		automatic_allowed=True,
		model=FIRST,
		ask=first,
		model_steps_allowed=True,
		second_model=SECOND if second is not None else "",
		second_ask=second,
		previous=previous,
	)
	made = rule(model_step=step, rows=rows) if rows else rule(model_step=step)
	return evaluate_case(case, registry, [released(made)]).decision


class AskedTest(TestCase):
	def test_the_second_question_is_asked_on_the_facts_the_stage_made(self):
		script = Script(FIRST, SUPPLIER, YES)
		decision = asking(script)
		self.assertEqual(
			[item.prompt for item in script.questions], ["prompt", "is EXAMPLE SUPPLIES LTD right"]
		)
		self.assertEqual(dict(script.questions[1].facts_sent), {SEEN: "EXAMPLE SUPPLIES LTD"})
		self.assertEqual(
			{key: decision.facts[key] for key in ("kind", "second", SEEN, OK)},
			{"kind": "supplier", "second": "yes", SEEN: "EXAMPLE SUPPLIES LTD", OK: True},
		)

	def test_both_calls_are_recorded_and_the_first_is_valid_only_when_the_second_is(self):
		decision = asking(Script(FIRST, SUPPLIER, YES, duration=50))
		call = decision.model_call
		self.assertEqual((call.template, call.answer, call.duration_ms), (LEAD, ModelAnswer.VALID, 100))
		self.assertEqual(
			(call.then.template, call.then.template_version, call.then.answer, call.then.duration_ms),
			(FOLLOW, 1, ModelAnswer.VALID, 50),
		)
		self.assertEqual(dict(call.then.facts_sent), {SEEN: "EXAMPLE SUPPLIES LTD"})
		self.assertEqual(dict(call.then.answer_facts), {"second": "yes"})
		self.assertEqual([item.name for item in call.then.readings], ["text"])
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))

	def test_the_stage_receives_what_each_reading_gave(self):
		seen = []

		def preparing(facts, given):
			seen.extend(given)
			return Stage({SEEN: "x"})

		registry = chain_registry(
			lead(then=follow_up(prepare=preparing), readings=(Reading("text"), Reading("again")))
		)
		asking(Script(FIRST, SUPPLIER, SUPPLIER, YES), registry=registry)
		self.assertEqual([item.label for item in seen], ["text", "again"])
		self.assertTrue(all(isinstance(item, Given) for item in seen))

	def test_the_state_of_the_stage_reaches_the_conclusion(self):
		states = []

		def concluding(state, answer):
			states.append((state, answer))
			return {OK: True}

		asking(
			Script(FIRST, SUPPLIER, YES), registry=chain_registry(lead(then=follow_up(conclude=concluding)))
		)
		self.assertEqual(states, [(["text"], {"second": "yes"})])

	def test_a_rule_may_test_the_facts_of_both_answers_and_those_the_stage_made(self):
		rows = (Row("kind", "equals", "supplier"), Row(OK, "equals", True), Row("second", "equals", "yes"))
		certain = asking(Script(FIRST, SUPPLIER, YES), rows=rows)
		self.assertEqual((certain.outcome, certain.execute), (Outcome.CERTAIN, True))
		refused = asking(Script(FIRST, SUPPLIER, NO), rows=rows)
		self.assertNotEqual(refused.outcome, Outcome.CERTAIN)
		self.assertFalse(refused.execute)

	def test_two_models_ask_the_second_question_of_each_and_it_must_agree(self):
		decision = asking(Script(FIRST, SUPPLIER, YES), Script(SECOND, SUPPLIER, YES))
		self.assertEqual([item.model for item in decision.model_call.then.readings], [FIRST, SECOND])
		self.assertEqual(decision.model_call.then.answer, ModelAnswer.VALID)
		decision = asking(Script(FIRST, SUPPLIER, YES), Script(SECOND, SUPPLIER, NO))
		self.assertEqual(
			decision.reasons[-1], Reason("readings_disagree", "second: text#1 vs text#2: answer")
		)
		self.assertEqual(decision.model_call.answer, ModelAnswer.NO_ANSWER)
		self.assertEqual(decision.model_call.then.answer, ModelAnswer.NO_ANSWER)
		self.assertFalse(decision.facts[OK])


class ExplanationsTest(TestCase):
	"""Two models that agree in what counts settle the follow-up, whatever words each uses to explain it."""

	ANSWER = Record(
		(
			Field("answer", FactType.CODE, values=("yes", "no")),
			Field("why", FactType.TEXT, required=False),
			Many("items", (Field("value", FactType.CODE), Field("why", FactType.TEXT, required=False))),
		)
	)

	def registry(self):
		second = follow(answer=self.ANSWER, ignored_fields=("why", "items.*.why"))
		return chain_registry(second=second)

	@staticmethod
	def said(answer, why, value="a", item_why="it is"):
		return json.dumps({"answer": answer, "why": why, "items": [{"value": value, "why": item_why}]})

	def test_answers_that_differ_only_in_their_explanations_settle_on_the_first_model(self):
		first = Script(FIRST, SUPPLIER, self.said("yes", "one reason", item_why="first words"))
		second = Script(SECOND, SUPPLIER, self.said("yes", "another reason", item_why="other words"))
		decision = asking(first, second, registry=self.registry())
		self.assertEqual(decision.model_call.then.answer, ModelAnswer.VALID)
		self.assertEqual(decision.facts["second.why"], "one reason")
		self.assertEqual(decision.facts["second.items"][0]["why"], "first words")
		self.assertEqual(decision.model_call.model, f"{FIRST} + {SECOND}")

	def test_answers_that_differ_in_what_counts_do_not_settle_and_name_only_that(self):
		first = Script(FIRST, SUPPLIER, self.said("yes", "one reason", value="a"))
		second = Script(SECOND, SUPPLIER, self.said("yes", "another reason", value="b"))
		decision = asking(first, second, registry=self.registry())
		self.assertEqual(
			decision.reasons[-1], Reason("readings_disagree", "second: text#1 vs text#2: items.0.value")
		)


class NotAskedTest(TestCase):
	def test_a_stage_that_does_not_ask_leaves_the_facts_and_concludes_without_an_answer(self):
		registry = chain_registry(
			lead(then=follow_up(prepare=lambda facts, given: Stage({SEEN: "held"}, ask=False)))
		)
		script = Script(FIRST, SUPPLIER)
		decision = asking(script, registry=registry)
		self.assertEqual(len(script.questions), 1)
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
		self.assertIsNone(decision.model_call.then)
		self.assertEqual((decision.facts[SEEN], decision.facts[OK]), ("held", False))
		self.assertNotIn("second", decision.facts)

	def test_a_failing_stage_is_a_reason_and_keeps_the_facts_of_the_first_answer(self):
		def failing(facts, given):
			raise RuntimeError("the stage")

		decision = asking(
			Script(FIRST, SUPPLIER), registry=chain_registry(lead(then=follow_up(prepare=failing)))
		)
		self.assertEqual(decision.reasons[-1], Reason("model_prompt_failed", "follow_up: RuntimeError"))
		self.assertEqual(decision.facts["kind"], "supplier")
		self.assertEqual(decision.model_call.answer, ModelAnswer.NO_ANSWER)

	def test_a_stage_the_acting_user_may_not_prepare_names_the_class_of_the_error_and_never_its_message(self):
		def refused(facts, given):
			raise PermissionError("the account of an example supplier")

		decision = asking(
			Script(FIRST, SUPPLIER), registry=chain_registry(lead(then=follow_up(prepare=refused)))
		)
		self.assertEqual(decision.reasons[-1], Reason("model_prompt_failed", "follow_up: PermissionError"))
		self.assertNotIn("example supplier", json.dumps([reason.detail for reason in decision.reasons]))

	def test_a_stage_that_is_no_stage_or_has_no_canonical_facts_is_a_reason(self):
		for result in (None, {SEEN: "x"}, Stage({SEEN: object()})):
			with self.subTest(result=result):
				registry = chain_registry(
					lead(then=follow_up(prepare=lambda facts, given, made=result: made))
				)
				decision = asking(Script(FIRST, SUPPLIER), registry=registry)
				self.assertEqual(decision.reasons[-1], Reason("model_prompt_failed", "follow_up"))

	def test_a_stage_gives_only_the_facts_the_follow_up_declares(self):
		registry = chain_registry(
			lead(then=follow_up(prepare=lambda facts, given: Stage({SEEN: "x", "other": "y"}, ask=False)))
		)
		decision = asking(Script(FIRST, SUPPLIER), registry=registry)
		self.assertNotIn("other", decision.facts)
		self.assertEqual(decision.facts[SEEN], "x")

	def test_a_failing_conclusion_leaves_its_facts_unknown(self):
		def failing(state, answer):
			raise RuntimeError("the conclusion")

		decision = asking(
			Script(FIRST, SUPPLIER, YES), registry=chain_registry(lead(then=follow_up(conclude=failing)))
		)
		self.assertNotIn(OK, decision.facts)
		self.assertEqual(decision.facts["second"], "yes")

	def test_a_follow_up_that_lacks_a_required_fact_is_not_asked(self):
		registry = chain_registry(lead(then=follow_up(prepare=lambda facts, given: Stage({}))))
		script = Script(FIRST, SUPPLIER)
		decision = asking(script, registry=registry)
		self.assertEqual(len(script.questions), 1)
		self.assertEqual(decision.reasons[-1], Reason("model_facts_missing", SEEN))
		self.assertEqual(decision.model_call.then.answer, ModelAnswer.NO_ANSWER)
		self.assertEqual(decision.model_call.answer, ModelAnswer.NO_ANSWER)

	def test_a_second_answer_that_is_invalid_is_recorded_with_its_reason(self):
		decision = asking(Script(FIRST, SUPPLIER, '{"answer": "maybe"}'))
		self.assertEqual(decision.reasons[-1], Reason("model_answer_invalid", "answer_not_allowed"))
		(reading,) = decision.model_call.then.readings
		self.assertEqual((reading.answer, reading.reason), (ModelAnswer.NO_ANSWER, "model_answer_invalid"))
		self.assertEqual(decision.facts["kind"], "supplier")
		self.assertFalse(decision.facts[OK])
		self.assertNotEqual(decision.outcome, Outcome.CERTAIN)

	def test_a_first_answer_that_is_no_answer_asks_nothing_more(self):
		script = Script(FIRST, '{"answer": "customer"}')
		decision = asking(script)
		self.assertEqual(len(script.questions), 1)
		self.assertIsNone(decision.model_call.then)
		self.assertNotIn(SEEN, decision.facts)

	def test_a_failure_of_the_adapter_of_the_second_question_is_no_answer(self):
		decision = asking(Script(FIRST, SUPPLIER, ('{"answer": "ye', "model_answer_truncated")))
		self.assertEqual(decision.reasons[-1], Reason("model_answer_truncated"))
		self.assertEqual(decision.model_call.then.readings[0].raw_answer, '{"answer": "ye')

	def test_a_follow_up_with_no_adapter_is_asked_of_nobody_even_where_the_first_is_read_again(self):
		registry = chain_registry()
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=FIRST,
			model_steps_allowed=True,
			previous=StoredCall(
				LEAD,
				1,
				'{"party.name":"Example Supplies Ltd"}',
				(ReadingRecord("text", FIRST, 1, ModelAnswer.VALID, SUPPLIER),),
			),
		)
		decision = evaluate_case(case, registry, [released(rule(model_step=STEP))]).decision
		self.assertEqual(decision.reasons[-1], Reason("model_adapter_missing", FOLLOW))
		self.assertEqual(decision.facts["kind"], "supplier")


class ReusedTest(TestCase):
	def stored(self, decision: Decision) -> StoredCall:
		return StoredCall.from_json(decision.canonical_json())

	def test_the_follow_up_of_an_earlier_decision_is_read_again_and_not_asked(self):
		earlier = self.stored(asking(Script(FIRST, SUPPLIER, YES)))
		self.assertEqual(earlier.then.template, FOLLOW)
		first, second = Script(FIRST), Script(FIRST)
		decision = asking(first, previous=earlier)
		self.assertEqual((first.questions, second.questions), ([], []))
		self.assertEqual(decision.facts["second"], "yes")
		self.assertEqual(decision.model_call.then.readings[0].raw_answer, YES)

	def test_a_follow_up_whose_facts_changed_is_asked_again(self):
		earlier = self.stored(asking(Script(FIRST, SUPPLIER, YES)))
		changed = replace(earlier, then=replace(earlier.then, facts_sent='{"party_seen":"OTHER"}'))
		script = Script(FIRST, NO)
		decision = asking(script, previous=changed)
		self.assertEqual(len(script.questions), 1)
		self.assertEqual(decision.facts["second"], "no")

	def test_an_earlier_decision_without_a_follow_up_asks_it(self):
		earlier = replace(self.stored(asking(Script(FIRST, SUPPLIER, YES))), then=None)
		script = Script(FIRST, YES)
		asking(script, previous=earlier)
		self.assertEqual(len(script.questions), 1)

	def test_a_stored_follow_up_that_does_not_read_is_left_out(self):
		decision = asking(Script(FIRST, SUPPLIER, YES))
		content = json.loads(decision.canonical_json())
		content["model_call"]["then"] = {"template": FOLLOW}
		self.assertIsNone(StoredCall.from_json(json.dumps(content)).then)


class RecordTest(TestCase):
	def test_the_canonical_form_has_the_follow_up_only_when_there_is_one(self):
		decision = asking(Script(FIRST, SUPPLIER, YES))
		content = json.loads(decision.canonical_json())["model_call"]
		self.assertEqual(content["then"]["template"], FOLLOW)
		self.assertNotIn("then", content["then"])
		plain = asking(
			Script(FIRST, SUPPLIER),
			registry=chain_registry(lead(then=follow_up(prepare=lambda f, g: Stage({SEEN: "x"}, ask=False)))),
		)
		self.assertNotIn("then", json.loads(plain.canonical_json())["model_call"])

	def test_a_follow_up_has_no_follow_up_of_its_own_and_is_a_call(self):
		call = ModelCall(LEAD, 1, FIRST, {}, "", ModelAnswer.VALID, 1)
		with self.assertRaises(InvalidDecision):
			ModelCall(LEAD, 1, FIRST, {}, "", ModelAnswer.VALID, 1, then=replace(call, then=call))
		with self.assertRaises(InvalidDecision):
			ModelCall(LEAD, 1, FIRST, {}, "", ModelAnswer.VALID, 1, then="a call")


class DeclaredTest(TestCase):
	def test_the_registry_accepts_a_template_with_its_follow_up(self):
		self.assertEqual(chain_registry().problems(), ())

	def test_the_follow_up_template_must_be_declared_at_the_version_and_have_none_of_its_own(self):
		missing = make_registry(template=lead())
		self.assertIn("unknown prompt template", missing.problems()[0])
		versioned = chain_registry(second=follow(version=2))
		self.assertIn("version 1 of", versioned.problems()[0])
		own = chain_registry(second=follow(then=follow_up(template="party.third", answer_as="third")))
		self.assertTrue(any("follow-up of its own" in item for item in own.problems()))

	def test_the_follow_ups_are_named_so_that_no_rule_asks_one_of_them(self):
		self.assertEqual(chain_registry().follow_ups(), {FOLLOW})
		self.assertEqual(make_registry().follow_ups(), frozenset())

	def test_a_template_follows_one_template_only(self):
		registry = chain_registry()
		registry.declare(
			PromptTemplate(
				"party.other", 1, (PARTY,), render, answer=Classification(("a", "b")), then=follow_up()
			),
			pack="test",
		)
		self.assertTrue(any("follows both" in item for item in registry.problems()))

	def test_a_follow_up_names_the_facts_of_its_own_stage_and_no_unknown_one(self):
		registry = chain_registry(second=follow(sends=("party_missing",), required=()))
		self.assertTrue(any("unknown fact 'party_missing'" in item for item in registry.problems()))

	def test_a_stage_declares_no_fact_a_provider_declares(self):
		registry = chain_registry(lead(then=follow_up(facts=(Fact(PARTY, FactType.TEXT, "Party"),))))
		self.assertTrue(any("declares too" in item for item in registry.problems()))

	def test_a_follow_up_is_a_follow_up_and_declares_facts(self):
		for changes in (
			{"template": "Bad Name"},
			{"answer_as": "bad name"},
			{"version": 0},
			{"facts": ()},
			{"facts": "party_seen"},
			{"facts": ("party_seen",)},
			{"prepare": None},
			{"conclude": None},
		):
			with self.subTest(changes=changes), self.assertRaises(InvalidEntry):
				follow_up(**changes)
		with self.assertRaises(InvalidEntry):
			lead(then="a follow-up")


class RuleTest(TestCase):
	def test_a_rule_may_test_the_facts_of_the_follow_up(self):
		registry = chain_registry()
		made = rule(
			model_step=STEP,
			rows=(Row(OK, "equals", True), Row("second", "equals", "yes"), Row(SEEN, "equals", "A")),
		)
		validate_rule(made, registry)
		types = answer_facts(STEP, registry, TRIGGER)
		self.assertEqual(types[OK], FactType.BOOLEAN)
		self.assertIn("second", types)
		self.assertIn("kind", types)

	def test_a_rule_that_tests_a_fact_nobody_declares_is_invalid(self):
		with self.assertRaises(InvalidRule):
			validate_rule(rule(model_step=STEP, rows=(Row("nothing", "equals", True),)), chain_registry())

	def test_the_follow_up_answer_takes_a_name_other_than_the_one_of_the_step(self):
		with self.assertRaises(InvalidRule) as caught:
			validate_rule(rule(model_step=ModelStep(LEAD, 1, "second")), chain_registry())
		self.assertEqual(caught.exception.details[0].code, "answer_as_taken")

	def test_a_rule_whose_follow_up_template_is_not_declared_is_invalid(self):
		with self.assertRaises(InvalidRule) as caught:
			validate_rule(rule(model_step=STEP), make_registry(template=lead()))
		self.assertIn("template_unknown", [item.code for item in caught.exception.details])
		self.assertEqual(answer_facts(STEP, make_registry(template=lead()), TRIGGER).keys(), {"kind"})

	def test_a_rule_whose_follow_up_template_has_no_answer_is_invalid(self):
		registry = chain_registry(second=follow(answer=None))
		with self.assertRaises(InvalidRule) as caught:
			validate_rule(rule(model_step=STEP), registry)
		self.assertIn("template_without_answer", [item.code for item in caught.exception.details])
		self.assertNotIn("second", answer_facts(STEP, registry, TRIGGER))

	def test_a_follow_up_fact_that_the_trigger_declares_is_refused(self):
		registry = chain_registry(lead(then=follow_up(answer_as="party.name")))
		self.assertEqual(answer_facts(STEP, registry, TRIGGER), {})

	def test_the_codes_of_the_decision_name_both_models_of_the_calls(self):
		decision = asking(Script(FIRST, SUPPLIER, YES), Script(SECOND, SUPPLIER, YES))
		self.assertEqual(codes(decision)[0], "certain")


class CrossCheckTest(TestCase):
	"""A cross-check whose template has a follow-up asks both questions, with the proposal among the candidates of the
	first, and the follow-up call is recorded with the decision."""

	def test_a_cross_check_asks_the_follow_up_and_confirms_the_proposal(self):
		from automatisierungsbote.core.registry import Kind
		from automatisierungsbote.tests import test_evaluation_cross_check as crossing

		built = crossing.registry()
		del built._entries[(Kind.PROMPT_TEMPLATE, "party.kind")]
		built.declare(
			PromptTemplate(
				"party.kind",
				1,
				(crossing.CANDIDATES,),
				render,
				answer=Classification((crossing.BOOKS, "invoice_2", "none")),
				required=(crossing.CANDIDATES,),
				then=follow_up(prepare=lambda facts, given: Stage({SEEN: str(facts[crossing.CANDIDATES])})),
			),
			pack="test",
		)
		built.declare(follow(), pack="test")
		from automatisierungsbote.core.lifecycle import Mode

		answers = Script(crossing.MODEL, '{"answer": "invoice_1"}', YES)
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(built.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=crossing.MODEL,
			ask=answers,
			model_steps_allowed=True,
		)
		decision = evaluate_case(
			case, built, [crossing.deterministic(), crossing.crosscheck(Mode.PROPOSAL)]
		).decision
		self.assertEqual(len(answers.questions), 2)
		self.assertIn("proposal of bank.history", dict(answers.questions[1].facts_sent)[SEEN])
		self.assertEqual(codes(decision), ["mode_proposal", "proposal_confirmed"])
		self.assertEqual(decision.model_call.then.template, FOLLOW)
		self.assertEqual(decision.facts["second"], "yes")


class ShadowTest(TestCase):
	"""A document rule in the mode Shadow beside a rule that has a result: both questions are asked once, the shadow
	result is recorded beside the visible decision with both calls, and its readings are used again."""

	def run_beside(self, first, previous=None):
		from automatisierungsbote.core.lifecycle import Mode

		registry = chain_registry()
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=FIRST,
			ask=first,
			model_steps_allowed=True,
			previous=previous,
		)
		visible = released(rule("bank.fixed"), Mode.PROPOSAL)
		quiet = released(rule("bank.chain", rows=(Row(OK, "equals", True),), model_step=STEP), Mode.SHADOW)
		return evaluate_case(case, registry, [visible, quiet]), evaluate_case(case, registry, [visible])

	def test_both_questions_are_asked_once_and_the_result_is_recorded_beside_the_visible_decision(self):
		script = Script(FIRST, SUPPLIER, YES)
		evaluated, alone = self.run_beside(script)
		self.assertEqual(len(script.questions), 2)
		self.assertEqual(evaluated.decision, alone.decision)
		(result,) = evaluated.shadows
		self.assertEqual((result.mode.value, result.execute), ("shadow", False))
		self.assertEqual((result.model_call.template, result.model_call.then.template), (LEAD, FOLLOW))
		self.assertEqual(result.facts[OK], True)

	def test_the_stored_call_carries_the_follow_up_and_the_readings_of_both_are_used_again(self):
		first = Script(FIRST, SUPPLIER, YES)
		evaluated, _alone = self.run_beside(first)
		stored = StoredCall.of(evaluated.shadows[0].model_call)
		self.assertEqual((stored.template, stored.then.template), (LEAD, FOLLOW))
		self.assertEqual([item.name for item in stored.then.readings], ["text"])
		again = Script(FIRST)
		result, _alone = self.run_beside(again, previous=stored)
		self.assertEqual(again.questions, [])
		self.assertEqual(result.shadows[0].facts["second"], "yes")


class SkippedTest(TestCase):
	"""A first question that its template says is not asked for the facts of a case: the stage receives no reading, the
	follow-up is asked as before, and the decision records the follow-up only."""

	def skipping(self, test):
		return chain_registry(lead(skip=test))

	def test_a_skipped_first_question_is_not_asked_and_the_stage_gets_no_reading(self):
		seen = []

		def preparing(facts, given):
			seen.append(list(given))
			return Stage({SEEN: "from the stage"})

		registry = chain_registry(lead(skip=lambda facts: True, then=follow_up(prepare=preparing)))
		script = Script(FIRST, YES)
		decision = asking(script, registry=registry)
		self.assertEqual(seen, [[]])
		self.assertEqual([item.prompt for item in script.questions], ["is from the stage right"])
		self.assertEqual((decision.facts["second"], decision.facts[OK]), ("yes", True))
		self.assertNotIn("kind", decision.facts)
		call = decision.model_call
		self.assertEqual((call.template, call.readings, call.answer), (LEAD, (), ModelAnswer.VALID))
		self.assertEqual(call.then.template, FOLLOW)

	def test_a_skip_that_says_no_or_fails_asks_the_first_question(self):
		for test in (lambda facts: False, lambda facts: 1 / 0, lambda facts: "yes"):
			with self.subTest(test=test):
				script = Script(FIRST, SUPPLIER, YES)
				decision = asking(script, registry=self.skipping(test))
				self.assertEqual(len(script.questions), 2)
				self.assertEqual(decision.facts["kind"], "supplier")

	def test_a_skipped_first_question_still_needs_the_models_of_the_company(self):
		registry = self.skipping(lambda facts: True)
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=FIRST,
			ask=Script(FIRST),
			model_steps_allowed=False,
		)
		decision = evaluate_case(case, registry, [released(rule(model_step=STEP))]).decision
		self.assertEqual(decision.reasons[-1], Reason("model_steps_not_allowed"))

	def test_the_company_facts_of_a_template_are_facts_it_sends(self):
		ok = lead(company_facts=(PARTY,))
		self.assertEqual(ok.company_facts, (PARTY,))
		with self.assertRaises(InvalidEntry):
			lead(company_facts=("not.sent",))
		with self.assertRaises(InvalidEntry):
			lead(company_facts=PARTY)

	def test_a_template_is_skipped_only_where_a_follow_up_stands_in_its_place(self):
		with self.assertRaises(InvalidEntry):
			PromptTemplate(
				LEAD, 1, (PARTY,), render, answer=Classification(("a", "b")), skip=lambda facts: True
			)
		with self.assertRaises(InvalidEntry):
			lead(skip="no")


class OptionalFailureTest(TestCase):
	def test_a_failed_optional_question_counts_among_the_failures_of_the_engine(self):
		from automatisierungsbote.core.evaluation import FAILURE_CODES

		self.assertIn("model_optional_failed", FAILURE_CODES)


class OptionalTest(TestCase):
	"""A first question that its template says is optional for the facts of a case, because the follow-up has what it
	needs without it: an answer that fails or does not settle does not end the case, the stage receives the valid
	readings there are, and the follow-up is asked as before."""

	def optional(self, test=lambda facts: True):
		seen = []

		def preparing(facts, given):
			seen.append([item.label for item in given])
			return Stage({SEEN: "from the stage"})

		readings = (Reading("text"), Reading("again"))
		registry = chain_registry(lead(optional=test, readings=readings, then=follow_up(prepare=preparing)))
		return registry, seen

	def test_a_failing_model_does_not_end_the_case_and_the_stage_gets_the_valid_readings(self):
		registry, seen = self.optional()
		script = Script(FIRST, SUPPLIER, ("", "model_provider_unavailable"), YES)
		decision = asking(script, registry=registry)
		self.assertEqual(seen, [["text"]])
		self.assertEqual(len(script.questions), 3)
		self.assertEqual((decision.facts["second"], decision.facts[OK]), ("yes", True))
		self.assertNotIn("kind", decision.facts)
		self.assertNotIn("model_provider_unavailable", codes(decision))
		self.assertIn(Reason("model_optional_failed", "model_provider_unavailable: again"), decision.reasons)
		self.assertEqual(decision.facts["kind.unanswered"], "model_provider_unavailable: again")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		call = decision.model_call
		self.assertEqual(call.answer, ModelAnswer.VALID)
		self.assertEqual(
			[(item.name, item.answer, item.reason) for item in call.readings],
			[("text", ModelAnswer.VALID, ""), ("again", ModelAnswer.NO_ANSWER, "model_provider_unavailable")],
		)
		self.assertEqual(call.then.template, FOLLOW)

	def test_an_answer_that_is_not_valid_or_no_model_at_all_does_not_end_the_case(self):
		for answers, given in (
			((SUPPLIER, '{"answer": "maybe"}', YES), ["text"]),
			((("", "model_call_failed"), YES), []),
		):
			with self.subTest(answers=answers):
				registry, seen = self.optional()
				decision = asking(Script(FIRST, *answers), registry=registry)
				self.assertEqual(seen, [given])
				self.assertEqual(decision.facts["second"], "yes")
				self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)

	def test_a_question_that_cannot_be_made_does_not_end_the_case(self):
		def failing(facts):
			raise RuntimeError("the redaction")

		registry = chain_registry(lead(optional=lambda facts: True, redact=failing))
		script = Script(FIRST, YES)
		decision = asking(script, registry=registry)
		self.assertEqual([item.prompt for item in script.questions], ["is EXAMPLE SUPPLIES LTD right"])
		self.assertEqual(decision.facts["second"], "yes")
		self.assertEqual(decision.model_call.readings, ())
		self.assertIn(Reason("model_optional_failed", "model_prompt_failed: redact"), decision.reasons)
		self.assertNotIn("kind.unanswered", dict(decision.model_call.answer_facts))

	def test_readings_that_disagree_reach_the_stage_and_do_not_end_the_case(self):
		registry, seen = self.optional()
		decision = asking(Script(FIRST, SUPPLIER, '{"answer": "other"}', YES), registry=registry)
		self.assertEqual(seen, [["text", "again"]])
		self.assertEqual(decision.facts["second"], "yes")
		self.assertNotIn("kind", decision.facts)
		self.assertNotIn("readings_disagree", [reason.code for reason in decision.reasons])
		self.assertIn(
			Reason("model_optional_failed", "readings_disagree: text vs again: answer"), decision.reasons
		)

	def test_readings_that_settle_are_the_answer_as_for_any_question(self):
		registry, seen = self.optional()
		decision = asking(Script(FIRST, SUPPLIER, SUPPLIER, YES), registry=registry)
		self.assertEqual(seen, [["text", "again"]])
		self.assertEqual((decision.facts["kind"], decision.facts["second"]), ("supplier", "yes"))
		self.assertNotIn("kind.unanswered", decision.facts)
		self.assertNotIn("model_optional_failed", [reason.code for reason in decision.reasons])

	def test_a_question_that_is_not_optional_or_whose_test_fails_ends_the_case_as_before(self):
		for test in (lambda facts: False, lambda facts: 1 / 0, lambda facts: "yes"):
			with self.subTest(test=test):
				registry, seen = self.optional(test)
				script = Script(FIRST, SUPPLIER, ("", "model_provider_unavailable"))
				decision = asking(script, registry=registry)
				self.assertEqual(seen, [])
				self.assertEqual(decision.reasons[-1], Reason("model_provider_unavailable", "again"))
				self.assertEqual(decision.model_call.answer, ModelAnswer.NO_ANSWER)

	def test_a_question_is_optional_only_where_a_follow_up_stands_in_its_place(self):
		with self.assertRaises(InvalidEntry):
			PromptTemplate(
				LEAD, 1, (PARTY,), render, answer=Classification(("a", "b")), optional=lambda facts: True
			)
		with self.assertRaises(InvalidEntry):
			lead(optional="no")
