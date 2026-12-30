"""What the sweep does with an open decision it has evaluated again: whether the new result differs in substance
from the stored one, and the reason a decision recorded by the sweep names."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.decision import Decision, ModelCall, Subject
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import ModelAnswer, Outcome
from automatisierungsbote.core.recheck import OF_THE_DAY, SWEEP_REASON, differs, rechecked, substance
from automatisierungsbote.core.results import CaseChanged, CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef

FEES = RuleRef("bank.fees", 2, "a" * 64)
SUBJECT = Subject("Bank Transaction", "ACC-BTN-2026-00007")


def line(account: str, side: str, amount: str = "7.50") -> dict:
	return {"account": account, "side": side, "amount": Decimal(amount)}


PREVIEW_LINES = [line("Bank fees - EXT", "debit"), line("Giro - EXT", "credit")]
VOUCHER = {"lines": PREVIEW_LINES, "party": None, "invoice": None, "posting_date": date(2026, 11, 3)}
PREVIEW = {"voucher": VOUCHER, "status": "not certain"}


def voucher(**changes) -> dict:
	"""The preview with its voucher changed."""
	return PREVIEW | {"voucher": VOUCHER | changes}


CHECKS = (
	CheckResult("bank.decision_certain", False, Reason("counterpart_missing")),
	CheckResult("bank.stop_list", True, Reason("counterparty_not_stopped")),
)
CALL = ModelCall(
	template="bank.row_kind",
	template_version=1,
	model="Example model (custom/example-model-1)",
	facts_sent={"description": "Account fee"},
	raw_answer='{"answer": "fee"}',
	answer=ModelAnswer.VALID,
	duration_ms=120,
	question={"kind": "classification", "allowed": ["fee", "other"]},
	answer_facts={"row_kind": "fee"},
)


def decision(**changes) -> Decision:
	values = {
		"subject": SUBJECT,
		"generation": 1,
		"outcome": Outcome.PROPOSAL,
		"mode": Mode.SHADOW,
		"execute": False,
		"rules": (FEES,),
		"facts": {"amount": Decimal("7.50"), "description": "Account fee"},
		"checks": CHECKS,
		"reasons": (Reason("check_failed", "bank.decision_certain"),),
		"preview": PREVIEW,
	}
	return Decision(**(values | changes))


STORED = decision().canonical_json()


class DiffersTest(TestCase):
	def test_the_same_result_again_does_not_differ(self):
		self.assertIs(differs(STORED, decision()), False)

	def test_what_is_not_part_of_the_substance_does_not_count(self):
		written_otherwise = voucher(
			lines=[line("Bank fees - EXT", "debit", "7.5"), line("Giro - EXT", "credit", "7.5")]
		)
		for label, changes in (
			("generation", {"generation": 4}),
			("facts", {"facts": {"amount": Decimal("7.5"), "description": "Account fee 11/2026"}}),
			("the same amount written otherwise", {"preview": written_otherwise}),
		):
			with self.subTest(changed=label):
				self.assertIs(differs(STORED, decision(**changes)), False)

	def test_what_a_preview_computes_for_the_day_is_no_change(self):
		stored = decision(
			preview=PREVIEW | {OF_THE_DAY: {"day": date(2026, 11, 3), "total": Decimal("7.51")}}
		)
		later = decision(preview=PREVIEW | {OF_THE_DAY: {"day": date(2026, 11, 8), "total": Decimal("7.56")}})
		self.assertIs(differs(stored.canonical_json(), later), False)
		self.assertIs(differs(stored.canonical_json(), decision(preview=voucher(party="Example"))), True)
		self.assertIs(differs(STORED, later), False)

	def test_a_case_that_changed_since_its_decision_carries_its_code(self):
		changed = CaseChanged("outstanding_changed", "What is outstanding is 100 now, not 119.")
		self.assertEqual(
			(changed.code, str(changed)), ("outstanding_changed", "What is outstanding is 100 now, not 119.")
		)
		self.assertEqual(CaseChanged("computed_for_another_day").code, "computed_for_another_day")

	def test_the_reason_of_the_sweep_itself_is_no_change(self):
		self.assertIs(differs(rechecked(decision()).canonical_json(), decision()), False)
		self.assertIs(differs(STORED, rechecked(decision())), False)

	def test_each_part_of_the_substance_counts(self):
		paired = CheckResult("bank.decision_certain", True, Reason("transfer_paired"))
		for label, changes in (
			("outcome", {"outcome": Outcome.CERTAIN, "reasons": (Reason("shadow"),)}),
			("mode", {"mode": Mode.PROPOSAL}),
			("rule", {"rules": (RuleRef("bank.other", 2, "a" * 64),)}),
			("rule version", {"rules": (RuleRef("bank.fees", 3, "b" * 64),)}),
			("rule hash", {"rules": (RuleRef("bank.fees", 2, "c" * 64),)}),
			("several rules", {"rules": (FEES, RuleRef("bank.other", 1, "d" * 64))}),
			("no preview", {"preview": None}),
			("another status of the preview", {"preview": PREVIEW | {"status": "certain"}}),
			("another account", {"preview": voucher(lines=[line("Wages - EXT", "debit"), PREVIEW_LINES[1]])}),
			(
				"another amount",
				{"preview": voucher(lines=[line("Bank fees - EXT", "debit", "8.50"), PREVIEW_LINES[1]])},
			),
			(
				"another side",
				{"preview": voucher(lines=[line("Bank fees - EXT", "credit"), PREVIEW_LINES[1]])},
			),
			("another date", {"preview": voucher(posting_date=date(2026, 11, 4))}),
			("another party", {"preview": voucher(party="Example Customer")}),
			("another invoice", {"preview": voucher(invoice="ACC-SINV-2026-00001")}),
			("a check that passes now", {"checks": (paired, CHECKS[1])}),
			(
				"another reason of a check",
				{
					"checks": (
						CheckResult("bank.decision_certain", False, Reason("several_mirrors")),
						CHECKS[1],
					)
				},
			),
			(
				"another detail of a check",
				{
					"checks": (
						CheckResult("bank.decision_certain", False, Reason("counterpart_missing", "x")),
						CHECKS[1],
					)
				},
			),
			("one check fewer", {"checks": CHECKS[:1]}),
			("another reason", {"reasons": (Reason("check_failed", "bank.stop_list"),)}),
			(
				"another detail of a reason",
				{"reasons": (Reason("check_failed", "bank.decision_certain, x"),)},
			),
			(
				"one reason more",
				{
					"reasons": (
						Reason("check_failed", "bank.decision_certain"),
						Reason("rule_invalid", "x v1"),
					)
				},
			),
			("a model step", {"model_call": CALL}),
		):
			with self.subTest(changed=label):
				self.assertIs(differs(STORED, decision(**changes)), True)

	def test_an_execution_counts(self):
		certain = {"outcome": Outcome.CERTAIN, "mode": Mode.AUTOMATIC, "reasons": (Reason("certain"),)}
		self.assertIs(differs(decision(**certain).canonical_json(), decision(**certain, execute=True)), True)

	def test_of_a_model_step_the_answer_counts_and_not_how_the_call_went(self):
		stored = decision(model_call=CALL).canonical_json()
		same = ModelCall(
			template=CALL.template,
			template_version=CALL.template_version,
			model="Another model (custom/example-model-2)",
			facts_sent={"description": "Account fee 11/2026"},
			raw_answer='{"answer":"fee"}',
			answer=ModelAnswer.VALID,
			duration_ms=900,
			question={"kind": "classification", "allowed": ["fee", "other", "interest"]},
			answer_facts={"row_kind": "fee"},
		)
		self.assertIs(differs(stored, decision(model_call=same)), False)
		for label, call in (
			("template version", ModelCall(**(vars(CALL) | {"template_version": 2}))),
			("answer", ModelCall(**(vars(CALL) | {"answer": ModelAnswer.NO_ANSWER, "answer_facts": {}}))),
			("facts of the answer", ModelCall(**(vars(CALL) | {"answer_facts": {"row_kind": "other"}}))),
		):
			with self.subTest(changed=label):
				self.assertIs(differs(stored, decision(model_call=call)), True)

	def test_a_stored_form_that_cannot_be_read_is_left_for_a_person(self):
		broken = json.dumps({**json.loads(STORED), "rules": [{}]})
		for stored in (None, "", "not json", "[]", "{}", '{"outcome": "proposal"}', broken):
			with self.subTest(stored=stored):
				self.assertIsNone(differs(stored, decision()))


class SubstanceTest(TestCase):
	def test_the_substance_names_exactly_what_counts(self):
		self.assertEqual(
			substance(json.loads(rechecked(decision(model_call=CALL)).canonical_json())),
			{
				"outcome": "proposal",
				"mode": "shadow",
				"execute": False,
				"rules": [{"key": "bank.fees", "version": 2, "hash": "a" * 64}],
				"preview": json.loads(decision().canonical_json())["preview"],
				"checks": [
					{
						"check": "bank.decision_certain",
						"passed": False,
						"code": "counterpart_missing",
						"detail": "",
					},
					{
						"check": "bank.stop_list",
						"passed": True,
						"code": "counterparty_not_stopped",
						"detail": "",
					},
				],
				"reasons": [{"code": "check_failed", "detail": "bank.decision_certain"}],
				"model_step": {
					"template": "bank.row_kind",
					"template_version": 1,
					"answer": "valid",
					"answer_facts": {"row_kind": "fee"},
				},
			},
		)
		self.assertIsNone(substance(json.loads(STORED))["model_step"])


class RecheckedTest(TestCase):
	def test_a_decision_the_sweep_records_says_why_it_exists_and_keeps_everything_else(self):
		fresh = decision(generation=2)
		again = rechecked(fresh)
		self.assertEqual(again.reasons, (*fresh.reasons, Reason(SWEEP_REASON)))
		self.assertEqual(SWEEP_REASON, "sweep_result_changed")
		self.assertEqual(
			{key: value for key, value in again.content().items() if key != "reasons"},
			{key: value for key, value in fresh.content().items() if key != "reasons"},
		)
		self.assertEqual(rechecked(again).reasons, again.reasons)
