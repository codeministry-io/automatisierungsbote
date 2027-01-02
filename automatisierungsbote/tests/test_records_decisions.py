"""The decision record of the core as the fields of the decision log, the records the hit-rate gate reads back from
it, the reference an action returns, and what a person may still do with a decision."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import ClassVar
from unittest import TestCase
from zoneinfo import ZoneInfo

from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.decision import Decision, ModelCall, Subject
from automatisierungsbote.core.gate import GateSubject, ShadowRecord
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import RuleEvaluation, derive_outcome
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.records.decisions import (
	check_rows,
	confirm_problem,
	confirmation_record,
	decision_fields,
	document_reference,
	follow_up_of,
	latest_after,
	next_generation,
	read_confirmation,
	recheck_problem,
	reevaluation_problem,
	reject_problem,
	shadow_record,
	subject_problem,
	undo_problem,
)
from automatisierungsbote.records.values import restore

FEES = RuleRef("note.fees", 2, "a" * 64)
OTHER = RuleRef("note.other", 1, "b" * 64)
SUBJECT = Subject("Note", "Invented note")
CHECKS = (
	CheckResult("amount_limit", True, Reason("amount_within_limit", "12.50 <= 50")),
	CheckResult("not_stopped", False, Reason("counterparty_stopped", "Erika Mustermann")),
)


def decision(*refs: RuleRef, mode=Mode.PROPOSAL, model_call=None, preview=None) -> Decision:
	verdict = derive_outcome(
		[RuleEvaluation(ref, RuleState.RELEASED, mode, Truth.TRUE, checks=CHECKS) for ref in refs or (FEES,)],
		automatic_allowed=True,
	)
	return Decision.from_verdict(
		SUBJECT,
		3,
		verdict,
		facts={"amount": Decimal("12.50"), "description": "Gebühr"},
		checks=CHECKS,
		preview=preview,
		model_call=model_call,
	)


class DecisionFieldsTest(TestCase):
	def test_holds_the_subject_outcome_rule_and_what_it_rests_on(self):
		fields = decision_fields(decision(preview={"account": "4970", "amount": Decimal("12.50")}))
		self.assertEqual(
			{
				key: fields[key]
				for key in ("subject_type", "subject", "generation", "outcome", "mode", "executed")
			},
			{
				"subject_type": "Note",
				"subject": "Invented note",
				"generation": 3,
				"outcome": "Proposal",
				"mode": "Proposal",
				"executed": 0,
			},
		)
		self.assertEqual(
			(fields["rule_key"], fields["rule_version"], fields["rule_hash"]), ("note.fees", 2, "a" * 64)
		)
		self.assertEqual(
			restore(json.loads(fields["facts"])), {"amount": Decimal("12.50"), "description": "Gebühr"}
		)
		self.assertEqual(
			restore(json.loads(fields["preview"])), {"account": "4970", "amount": Decimal("12.50")}
		)
		self.assertEqual(json.loads(fields["reasons"]), [{"code": "check_failed", "detail": "not_stopped"}])
		self.assertEqual(
			{key: fields[key] for key in ("prompt_template", "template_version", "model", "raw_answer")},
			dict.fromkeys(("prompt_template", "template_version", "model", "raw_answer")),
		)

	def test_a_decision_on_several_rules_names_no_single_rule(self):
		fields = decision(FEES, OTHER)
		self.assertEqual(len(fields.rules), 2)
		stored = decision_fields(fields)
		self.assertEqual(
			(stored["rule_key"], stored["rule_version"], stored["rule_hash"]), (None, None, None)
		)
		self.assertEqual(json.loads(stored["reasons"])[0]["code"], "several_rules_match")
		self.assertIsNone(stored["preview"])

	def test_an_executed_decision_and_its_model_call(self):
		call = ModelCall(
			template="account_choice",
			template_version=2,
			model="local-model",
			facts_sent={"description": "Gebühr"},
			raw_answer='{"account": "4970"}',
			answer="valid",
			duration_ms=850,
		)
		verdict = derive_outcome(
			[
				RuleEvaluation(
					FEES,
					RuleState.RELEASED,
					Mode.AUTOMATIC,
					Truth.TRUE,
					model_step=True,
					model_answer="valid",
				)
			],
			automatic_allowed=True,
		)
		fields = decision_fields(
			Decision.from_verdict(SUBJECT, 1, verdict, facts={}, preview={"a": 1}, model_call=call)
		)
		self.assertEqual((fields["outcome"], fields["mode"], fields["executed"]), ("Certain", "Automatic", 1))
		self.assertEqual(
			{
				key: fields[key]
				for key in ("prompt_template", "template_version", "model", "model_answer", "duration_ms")
			},
			{
				"prompt_template": "account_choice",
				"template_version": 2,
				"model": "local-model",
				"model_answer": "Valid",
				"duration_ms": 850,
			},
		)
		self.assertEqual(json.loads(fields["facts_sent"]), {"description": "Gebühr"})
		self.assertEqual(fields["raw_answer"], '{"account": "4970"}')

	def test_each_check_is_one_row(self):
		self.assertEqual(
			check_rows(decision()),
			[
				{
					"check_name": "amount_limit",
					"passed": 1,
					"reason_code": "amount_within_limit",
					"detail": "12.50 <= 50",
				},
				{
					"check_name": "not_stopped",
					"passed": 0,
					"reason_code": "counterparty_stopped",
					"detail": "Erika Mustermann",
				},
			],
		)


class ReferenceTest(TestCase):
	def test_an_action_returns_the_type_and_name_of_what_it_made(self):
		self.assertEqual(document_reference({"doctype": "ToDo", "name": "abc"}), ("ToDo", "abc"))
		self.assertEqual(document_reference(("ToDo", "abc")), ("ToDo", "abc"))

	def test_anything_else_is_refused(self):
		for value in (
			None,
			"ToDo",
			("ToDo",),
			{"doctype": "ToDo"},
			{"doctype": "", "name": "x"},
			("ToDo", 1),
		):
			with self.subTest(value=value), self.assertRaises(ValueError):
				document_reference(value)


class ShadowRecordTest(TestCase):
	def test_reads_the_subject_of_the_gate_and_the_time_in_the_timezone_of_the_site(self):
		row = {
			"rule_key": "note.fees",
			"rule_hash": "a" * 64,
			"prompt_template": None,
			"template_version": 0,
			"model": None,
			"creation": datetime(2026, 11, 29, 9, 0),
		}
		record = shadow_record(row, checks_passed=True, timezone="Europe/Berlin")
		self.assertEqual(
			record,
			ShadowRecord(
				GateSubject("a" * 64, rule_key="note.fees"),
				datetime(2026, 11, 29, 9, 0, tzinfo=ZoneInfo("Europe/Berlin")),
				checks_passed=True,
				agreed=None,
			),
		)
		self.assertEqual(record.decided_at.astimezone(UTC).hour, 8)

	def test_a_model_step_is_part_of_the_subject(self):
		row = {
			"rule_key": "note.fees",
			"rule_hash": "a" * 64,
			"prompt_template": "account_choice",
			"template_version": 2,
			"model": "local-model",
			"creation": datetime(2026, 11, 29, 9, 0),
		}
		record = shadow_record(row, checks_passed=False, timezone="UTC", agreed=False)
		self.assertEqual(
			record.subject, GateSubject("a" * 64, "account_choice", 2, "local-model", rule_key="note.fees")
		)
		self.assertEqual((record.checks_passed, record.agreed), (False, False))


class FollowUpVersionTest(TestCase):
	ROW: ClassVar[dict] = {
		"rule_key": "note.fees",
		"rule_hash": "a" * 64,
		"prompt_template": "account_choice",
		"template_version": 2,
		"model": "local-model",
		"creation": datetime(2026, 11, 29, 9, 0),
	}

	def test_the_version_of_the_follow_up_the_canonical_form_records_is_part_of_the_subject(self):
		for read in (
			{"canonical_json": json.dumps({"model_call": {"then": {"template_version": 2}}})},
			{"canonical_json": json.dumps({"model_call": {"then": {"template_version": "2"}}})},
			{"follow_up_valid": 1, "follow_up_then": 1, "follow_up_version": "2"},
		):
			with self.subTest(read=read):
				record = shadow_record(self.ROW | read, checks_passed=True, timezone="UTC")
				self.assertEqual((record.subject.follow_up_version, record.checks_passed), (2, True))

	def test_a_readable_form_without_a_follow_up_names_none_and_counts(self):
		for read in (
			{"canonical_json": json.dumps({"model_call": {"template": "x"}})},
			{"canonical_json": json.dumps({"model_call": None})},
			{"canonical_json": json.dumps({"model_call": "x"})},
			{"canonical_json": json.dumps({})},
			{"canonical_json": "[]"},
			{"follow_up_valid": 1, "follow_up_then": 0, "follow_up_version": None},
		):
			with self.subTest(read=read):
				self.assertEqual(follow_up_of(read), (True, None))
				self.assertTrue(
					shadow_record(self.ROW | read, checks_passed=True, timezone="UTC").checks_passed
				)

	def test_a_form_that_cannot_be_read_is_no_evidence(self):
		for read in (
			{"canonical_json": None},
			{"canonical_json": "not json"},
			{"canonical_json": '{"model_call": {"then": '},
			{"canonical_json": json.dumps({"model_call": {"then": {"template_version": True}}})},
			{"canonical_json": json.dumps({"model_call": {"then": {"template_version": 0}}})},
			{"canonical_json": json.dumps({"model_call": {"then": None}})},
			{"follow_up_valid": 0, "follow_up_then": None, "follow_up_version": None},
			{"follow_up_valid": None, "follow_up_then": None, "follow_up_version": None},
			{"follow_up_valid": 1, "follow_up_then": 1, "follow_up_version": "x"},
		):
			with self.subTest(read=read):
				self.assertEqual(follow_up_of(read)[0], False)
				record = shadow_record(self.ROW | read, checks_passed=True, timezone="UTC")
				self.assertFalse(record.checks_passed)

	def test_a_decision_without_a_model_step_is_not_read(self):
		row = self.ROW | {"prompt_template": None, "canonical_json": "not json"}
		self.assertTrue(shadow_record(row, checks_passed=True, timezone="UTC").checks_passed)


def stored(**changes) -> dict:
	return {
		"outcome": "Proposal",
		"mode": "Proposal",
		"executed": 0,
		"review": "",
		"preview": '{"a":1}',
		"rule": "note.fees-v2",
		"result_document": None,
		"undone_at": None,
	} | changes


class PersonActionsTest(TestCase):
	def test_an_open_proposal_can_be_confirmed_or_rejected(self):
		self.assertIsNone(confirm_problem(stored()))
		self.assertIsNone(reject_problem(stored()))

	def test_only_an_open_proposal_with_a_preview_and_one_rule_is_confirmed(self):
		for changes, code in (
			({"outcome": "Certain"}, "not_a_proposal"),
			({"mode": "Shadow"}, "not_a_proposal"),
			({"outcome": "Candidate"}, "not_a_proposal"),
			({"review": "Rejected"}, "already_reviewed"),
			({"executed": 1}, "already_executed"),
			({"preview": None}, "no_preview"),
			({"rule": None}, "no_single_rule"),
		):
			with self.subTest(changes=changes):
				self.assertEqual(confirm_problem(stored(**changes)), code)

	def test_a_candidate_can_be_rejected_but_nothing_handled(self):
		self.assertIsNone(reject_problem(stored(outcome="Candidate", preview=None, rule=None)))
		for changes, code in (
			({"outcome": "None"}, "not_a_proposal"),
			({"mode": "Automatic", "outcome": "Certain"}, "not_a_proposal"),
			({"review": "Confirmed"}, "already_reviewed"),
			({"executed": 1}, "already_executed"),
		):
			with self.subTest(changes=changes):
				self.assertEqual(reject_problem(stored(**changes)), code)

	def test_only_an_executed_decision_that_is_not_undone_is_undone(self):
		executed = stored(executed=1, result_document="abc")
		self.assertIsNone(undo_problem(executed))
		self.assertEqual(undo_problem(stored()), "not_executed")
		self.assertEqual(undo_problem(executed | {"result_document": None}), "no_result")
		self.assertEqual(undo_problem(executed | {"undone_at": datetime(2026, 11, 29)}), "already_undone")


class GenerationTest(TestCase):
	def test_the_next_generation_follows_the_highest_one(self):
		self.assertEqual(next_generation([]), 1)
		self.assertEqual(next_generation([{"generation": 1}, {"generation": 3}, {"generation": 2}]), 4)

	def test_a_subject_with_an_executed_decision_that_is_not_undone_is_not_evaluated_again(self):
		executed = {"generation": 1, "executed": 1, "undone_at": None}
		self.assertEqual(reevaluation_problem([executed]), "executed_not_undone")
		self.assertIsNone(reevaluation_problem([executed | {"undone_at": datetime(2026, 11, 3, tzinfo=UTC)}]))
		self.assertIsNone(reevaluation_problem([{"generation": 1, "executed": 0}]))
		self.assertIsNone(reevaluation_problem([]))


class SubjectTest(TestCase):
	def test_a_proposal_is_handled_only_while_it_is_the_latest_and_nothing_was_executed_for_its_document(
		self,
	):
		mine = {"name": "D-2", "generation": 2, "executed": 0}
		self.assertIsNone(subject_problem(mine, [mine, {"name": "D-1", "generation": 1, "executed": 0}]))
		self.assertEqual(
			subject_problem(mine, [mine, {"name": "D-3", "generation": 3, "executed": 0}]), "superseded"
		)
		self.assertEqual(
			subject_problem(mine, [mine, {"name": "D-1", "generation": 1, "executed": 1, "undone_at": None}]),
			"subject_handled",
		)
		undone = {
			"name": "D-1",
			"generation": 1,
			"executed": 1,
			"undone_at": datetime(2026, 11, 3, tzinfo=UTC),
		}
		self.assertIsNone(subject_problem(mine, [mine, undone]))


class LatestAfterTest(TestCase):
	def test_the_latest_evaluation_after_a_decision(self):
		rows = [
			{"name": "dec-1", "generation": 1},
			{"name": "dec-3", "generation": 3},
			{"name": "dec-2", "generation": 2},
		]
		self.assertEqual(latest_after(rows, 1), "dec-3")
		self.assertEqual(latest_after(rows, 2), "dec-3")
		self.assertIsNone(latest_after(rows, 3))
		self.assertIsNone(latest_after([], 1))
		self.assertIsNone(latest_after([{"name": "dec-9", "generation": None}], 1))


class RecheckTest(TestCase):
	def test_the_sweep_looks_again_only_at_the_latest_open_decision_of_a_document_nothing_was_executed_for(
		self,
	):
		mine = {"name": "D-2", "generation": 2, "outcome": "Proposal", "executed": 0, "review": None}
		earlier = {"name": "D-1", "generation": 1, "outcome": "Candidate", "executed": 0, "undone_at": None}
		self.assertIsNone(recheck_problem(mine, [earlier, mine]))
		self.assertIsNone(recheck_problem(mine | {"outcome": "None", "prompt_template": ""}, [mine]))
		self.assertIsNone(recheck_problem(mine | {"outcome": "Candidate", "mode": "Shadow"}, [mine]))
		later = {"name": "D-3", "generation": 3, "outcome": "Proposal", "executed": 0}
		self.assertEqual(recheck_problem(mine, [earlier, mine, later]), "superseded")
		self.assertEqual(recheck_problem(mine, [earlier | {"executed": 1}, mine]), "subject_executed")
		undone = earlier | {"executed": 1, "undone_at": datetime(2026, 11, 3, tzinfo=UTC)}
		self.assertEqual(recheck_problem(mine, [undone, mine]), "subject_executed")
		self.assertEqual(
			recheck_problem(mine | {"executed": 1}, [mine | {"executed": 1}]), "subject_executed"
		)
		for review in ("Confirmed", "Changed", "Rejected"):
			with self.subTest(review=review):
				self.assertEqual(recheck_problem(mine | {"review": review}, [mine]), "reviewed")
		self.assertEqual(recheck_problem(mine | {"outcome": "Certain"}, [mine]), "certain")
		self.assertEqual(recheck_problem(mine | {"prompt_template": "bank.row_kind"}, [mine]), "model_step")
		failed = json.dumps([{"code": "execution_failed", "detail": "ValidationError: refused"}])
		self.assertEqual(recheck_problem(mine | {"reasons": failed}, [mine]), "execution_failed")
		other = json.dumps([{"code": "check_failed", "detail": "execution_failed"}])
		for reasons in (other, "not json", '{"code": "execution_failed"}', '["execution_failed"]', None):
			with self.subTest(reasons=reasons):
				self.assertIsNone(recheck_problem(mine | {"reasons": reasons}, [mine]))


DESPITE = {
	"check": "bank.amount_cap",
	"code": "amount_above_cap",
	"detail": "amount=1200.00; cap=1000",
	"text": "The amount 1,200.00 EUR is above the cap of 1,000.00 EUR.",
}
REMEDIED = {
	"check": "bank.counterparty_of_party",
	"doctype": "Bank Account",
	"name": "Supplier One 0004 - Bank One",
}


class ConfirmationRecordTest(TestCase):
	"""What a person confirmed despite, and what the confirmation recorded beside the booking, as the reason of the
	review holds it: beside the decision, never in its canonical form."""

	def test_the_checks_a_person_confirmed_despite_and_what_was_recorded(self):
		text = confirmation_record([DESPITE], [REMEDIED])
		self.assertEqual(json.loads(text), {"despite": [DESPITE], "remedied": [REMEDIED]})
		self.assertEqual(
			text, json.dumps(json.loads(text), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
		)
		self.assertEqual(
			json.loads(confirmation_record([DESPITE], [])), {"despite": [DESPITE], "remedied": []}
		)

	def test_nothing_to_record(self):
		self.assertIsNone(confirmation_record([], []))

	def test_read_back(self):
		record = {"despite": [DESPITE], "remedied": [REMEDIED]}
		self.assertEqual(read_confirmation(confirmation_record([DESPITE], [REMEDIED])), record)
		for value in (
			None,
			"",
			"Wrong <b>",
			"[1]",
			'{"despite": "x", "remedied": []}',
			'{"despite": [], "remedied": [], "more": []}',
			json.dumps({"despite": [{"check": "bank.amount_cap"}], "remedied": []}),
			json.dumps({"despite": [DESPITE | {"text": 7}], "remedied": []}),
			json.dumps({"despite": [], "remedied": ["Bank Account"]}),
			7,
		):
			with self.subTest(value=value):
				self.assertIsNone(read_confirmation(value))
