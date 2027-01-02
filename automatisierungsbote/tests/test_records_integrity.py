"""The integrity of a stored decision: its canonical JSON and digest are stored with it and every field it was made
with can be checked against them; and the shadow comparison, which says once whether what a rule would have done
agreed with what was done, and which the hit-rate gate reads back."""

import hashlib
import json
from datetime import datetime, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.decision import Decision, ModelCall, Subject
from automatisierungsbote.core.gate import GateSubject, hit_rate_gate
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import RuleEvaluation, derive_outcome
from automatisierungsbote.core.readings import model_set_identity
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.records.decisions import (
	IntegrityProblem,
	check_rows,
	comparison_problem,
	decision_fields,
	shadow_record,
	verify_stored,
	withdrawal_problem,
)
from automatisierungsbote.records.values import AGREEMENTS, from_stored, to_stored

FEES = RuleRef("note.fees", 2, "a" * 64)
OTHER = RuleRef("note.other", 1, "b" * 64)
CHECKS = (CheckResult("amount_limit", True, Reason("amount_within_limit", "12.50 <= 50")),)


def decision(*refs: RuleRef, model_call=None) -> Decision:
	verdict = derive_outcome(
		[
			RuleEvaluation(ref, RuleState.RELEASED, Mode.SHADOW, Truth.TRUE, checks=CHECKS)
			for ref in refs or (FEES,)
		],
		automatic_allowed=False,
	)
	return Decision.from_verdict(
		Subject("Note", "Invented note"),
		4,
		verdict,
		facts={"amount": Decimal("12.50"), "description": "Gebühr"},
		checks=CHECKS,
		preview={"account": "4970"},
		model_call=model_call,
	)


def stored(made: Decision) -> tuple[dict, list[dict]]:
	return decision_fields(made), check_rows(made)


class CanonicalFormTest(TestCase):
	def test_the_fields_hold_the_canonical_json_and_digest_of_the_core(self):
		made = decision(FEES, OTHER)
		fields = decision_fields(made)
		self.assertEqual((fields["canonical_json"], fields["digest"]), (made.canonical_json(), made.digest()))
		rules = json.loads(fields["canonical_json"])["rules"]
		self.assertEqual([rule["key"] for rule in rules], ["note.fees", "note.other"])
		self.assertIsNone(fields["rule_key"])

	def test_a_stored_decision_that_is_as_it_was_made_verifies(self):
		call = ModelCall(
			"account_choice", 2, "local-model", {"description": "Gebühr"}, '{"a": 1}', "valid", 12
		)
		for made in (decision(), decision(FEES, OTHER), decision(model_call=call)):
			with self.subTest(rules=len(made.rules)):
				self.assertEqual(verify_stored(*stored(made)), ())

	def test_a_changed_digest_or_text_is_found(self):
		fields, rows = stored(decision())
		self.assertEqual(
			verify_stored(fields | {"digest": "0" * 64}, rows), (IntegrityProblem("digest_mismatch"),)
		)
		changed = fields["canonical_json"].replace("12.5", "13.5")
		self.assertEqual(
			verify_stored(fields | {"canonical_json": changed}, rows)[0], IntegrityProblem("digest_mismatch")
		)
		self.assertEqual(
			verify_stored(fields | {"canonical_json": None}, rows), (IntegrityProblem("canonical_missing"),)
		)
		self.assertEqual(
			verify_stored(fields | {"canonical_json": "{", "digest": None}, rows),
			(IntegrityProblem("canonical_missing"),),
		)

	def test_a_text_that_is_no_decision_is_found(self):
		fields, rows = stored(decision())
		for text in ("{", "[]", '{"format": 1}'):
			with self.subTest(text=text):
				digest = hashlib.sha256(text.encode()).hexdigest()
				self.assertEqual(
					verify_stored(fields | {"canonical_json": text, "digest": digest}, rows),
					(IntegrityProblem("canonical_invalid"),),
				)

	def test_each_field_that_differs_from_the_canonical_form_is_named(self):
		fields, rows = stored(decision())
		changed = fields | {
			"subject": "Another note",
			"generation": 5,
			"outcome": "Proposal",
			"rule_hash": "c" * 64,
			"facts": '{"amount":{"$decimal":"99"}}',
			"reasons": "[]",
			"raw_answer": "made up",
		}
		self.assertEqual(
			verify_stored(changed, rows),
			tuple(
				IntegrityProblem("field_differs", name)
				for name in (
					"subject",
					"generation",
					"outcome",
					"rule_hash",
					"facts",
					"reasons",
					"raw_answer",
				)
			),
		)
		self.assertEqual(
			verify_stored(fields, [row | {"passed": 0} for row in rows]),
			(IntegrityProblem("field_differs", "checks"),),
		)

	def test_what_a_person_did_later_is_no_difference(self):
		fields, rows = stored(decision())
		later = fields | {"executed": 1, "review": "Confirmed", "shadow_agreement": "Agreed"}
		self.assertEqual(verify_stored(later, rows), ())


class AgreementTest(TestCase):
	def test_unknown_agreed_and_disagreed_are_the_options(self):
		self.assertEqual(dict(AGREEMENTS), {None: "Unknown", True: "Agreed", False: "Disagreed"})
		self.assertEqual(to_stored(AGREEMENTS, True), "Agreed")
		self.assertIs(from_stored(AGREEMENTS, "Disagreed"), False)
		self.assertIsNone(from_stored(AGREEMENTS, "Unknown"))

	def test_the_gate_reads_the_agreement_of_the_record(self):
		row = {"rule_key": "note.fees", "rule_hash": "a" * 64, "creation": datetime(2026, 11, 29, 9, 0)}
		for stored_value, agreed in (("Agreed", True), ("Disagreed", False), ("Unknown", None), (None, None)):
			with self.subTest(stored=stored_value):
				record = shadow_record(
					row | {"shadow_agreement": stored_value}, checks_passed=True, timezone="UTC"
				)
				self.assertIs(record.agreed, agreed)


class SetOfModelsTest(TestCase):
	IDENTITY = "Example Model (custom/example-model-1)"

	def records(self):
		"""Fifty-five shadow decisions as they were recorded before a company could name a second model: the model is
		one identity, and a person agreed with every one, over more than a month."""
		row = {
			"rule_key": "note.fees",
			"rule_hash": "a" * 64,
			"prompt_template": "party.kind",
			"template_version": 1,
			"model": self.IDENTITY,
			"shadow_agreement": "Agreed",
			"follow_up_valid": 1,
			"follow_up_then": 0,
			"follow_up_version": None,
		}
		return [
			shadow_record(
				row | {"creation": datetime(2026, 10, 1, 9) + timedelta(days=index)},
				checks_passed=True,
				timezone="UTC",
			)
			for index in range(55)
		]

	def test_the_decisions_of_a_company_with_one_model_meet_the_gate_as_they_were_recorded(self):
		subject = GateSubject(
			"a" * 64, "party.kind", 1, model_set_identity((self.IDENTITY,)), rule_key="note.fees"
		)
		verdict = hit_rate_gate(subject, self.records())
		self.assertEqual((verdict.passed, verdict.counted), (True, 55))

	def test_a_second_model_or_another_model_is_another_set_with_nothing_counted(self):
		for models in (
			(self.IDENTITY, "Second Model (custom/example-model-2)"),
			("Other Model (custom/example-model-3)",),
		):
			with self.subTest(models=models):
				subject = GateSubject(
					"a" * 64, "party.kind", 1, model_set_identity(models), rule_key="note.fees"
				)
				verdict = hit_rate_gate(subject, self.records())
				self.assertEqual((verdict.passed, verdict.counted, verdict.ignored), (False, 0, 55))


def shadow(**changes) -> dict:
	return {
		"mode": "Shadow",
		"executed": 0,
		"shadow_agreement": "Unknown",
		"comparison_basis": None,
		"compared_type": None,
		"compared_document": None,
	} | changes


class ComparisonTest(TestCase):
	def test_a_shadow_decision_that_was_not_executed_is_compared_once(self):
		self.assertIsNone(comparison_problem(shadow(), True, "booked_alike", ("ToDo", "a")))
		self.assertIsNone(comparison_problem(shadow(shadow_agreement=None), False, "booked_otherwise", None))

	def test_only_a_shadow_decision_that_was_not_executed(self):
		self.assertEqual(comparison_problem(shadow(mode="Proposal"), True, "x", None), "not_in_shadow")
		self.assertEqual(comparison_problem(shadow(executed=1), True, "x", None), "already_executed")

	def test_the_same_comparison_again_changes_nothing(self):
		done = shadow(
			shadow_agreement="Agreed",
			comparison_basis="booked_alike",
			compared_type="ToDo",
			compared_document="a",
		)
		self.assertEqual(comparison_problem(done, True, "booked_alike", ("ToDo", "a")), "unchanged")

	def test_another_result_is_refused_unless_the_compared_document_is_gone(self):
		done = shadow(
			shadow_agreement="Agreed",
			comparison_basis="booked_alike",
			compared_type="ToDo",
			compared_document="a",
		)
		for agreed, basis, compared in (
			(False, "booked_alike", ("ToDo", "a")),
			(True, "other", ("ToDo", "a")),
			(True, "booked_alike", ("ToDo", "b")),
		):
			with self.subTest(agreed=agreed, basis=basis, compared=compared):
				self.assertEqual(comparison_problem(done, agreed, basis, compared), "already_compared")
				self.assertIsNone(comparison_problem(done, agreed, basis, compared, previous_gone=True))


class WithdrawalTest(TestCase):
	def compared(self, **changes):
		values = {
			"shadow_agreement": "Agreed",
			"comparison_basis": "booked_alike",
			"compared_type": "ToDo",
			"compared_document": "a",
		}
		return shadow(**(values | changes))

	def test_a_comparison_is_withdrawn_only_once_its_compared_document_is_gone(self):
		self.assertIsNone(withdrawal_problem(self.compared(), previous_gone=True))
		self.assertIsNone(withdrawal_problem(self.compared(shadow_agreement="Disagreed"), previous_gone=True))
		self.assertEqual(withdrawal_problem(self.compared(), previous_gone=False), "already_compared")

	def test_a_decision_without_a_comparison_has_nothing_to_withdraw(self):
		for agreement in (None, "", "Unknown"):
			with self.subTest(agreement=agreement):
				self.assertEqual(
					withdrawal_problem(self.compared(shadow_agreement=agreement), previous_gone=True),
					"unchanged",
				)

	def test_only_a_shadow_decision_that_was_not_executed(self):
		self.assertEqual(
			withdrawal_problem(self.compared(mode="Proposal"), previous_gone=True), "not_in_shadow"
		)
		self.assertEqual(
			withdrawal_problem(self.compared(executed=1), previous_gone=True), "already_executed"
		)
