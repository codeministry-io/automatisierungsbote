"""The engine with an action that works on a draft, on a site: a draft is the proposal in the modes Proposal and
Automatic and is made in no other mode; it is submitted only in the mode Automatic when every check passed; a case
never gets a second draft and a draft a person changed is never overwritten; the comparison waits until a person
submits the draft and then names what differs, and a draft that is deleted or cancelled counts as rejected; and a
draft is not left without its decision when the rule or the case is settled another way.

A ToDo stands for the document: it is no submittable document, so submitting is the docstatus written by hand, as
the test pack does it for the engine and a test does it for a person."""

import json
from unittest import mock

import frappe

from automatisierungsbote import decisions, engine, rules, site_registry
from automatisierungsbote.core.results import Agreement, CaseChanged, Comparison, Reason
from automatisierungsbote.tests import pack
from automatisierungsbote.tests.helpers import as_user, site_guard, user
from automatisierungsbote.tests.test_computed_trigger import SHOWN
from automatisierungsbote.tests.test_engine import (
	DECISION,
	EngineTestCase,
	codes,
	decisions_about,
	fee_text,
	transaction,
	transaction_rule,
)

setUpModule, tearDownModule = site_guard()

PERSON = "automatisierungsbote-reviewer@example.com"


def draft_rule(mode: str, **changes):
	return transaction_rule(mode, action=pack.DRAFT_ACTION, **changes)


def todos() -> list[str]:
	"""The ToDos the tests of this run made for their fees."""
	return frappe.get_all("ToDo", filters={"description": ["like", f"%{fee_text()}%"]}, pluck="name")


def draft_of(record: str) -> tuple[str | None, str | None]:
	return tuple(frappe.db.get_value(DECISION, record, ["compared_type", "compared_document"]))


def person_edits(todo: str, description: str, *, submit: bool = False) -> None:
	"""A person saves the ToDo with another description, and submits it when asked."""
	values = {"description": description}
	if submit:
		values["docstatus"] = 1
	frappe.db.set_value("ToDo", todo, values, modified_by=PERSON)


class DraftActionTestCase(EngineTestCase):
	def setUp(self):
		super().setUp()
		self.use_registry(pack.drafts_registry())

	def evaluate(self, name: str, generation: int = 1) -> str:
		return engine.evaluate("Bank Transaction", name, generation)

	def settle(self, record: str) -> int:
		"""Settles the decision, when it waits for its draft; the sweep settles every waiting decision of the site."""
		registry = site_registry.registry()
		return sum(
			engine._settle_draft(registry, row) for row in engine._pending_drafts(10000) if row.name == record
		)

	def decision(self, record: str):
		return frappe.get_doc(DECISION, record)


class MakingADraftTest(DraftActionTestCase):
	def test_in_shadow_nothing_is_made(self):
		draft_rule("Shadow")
		name = transaction()
		record = self.evaluate(name)
		self.assertEqual(todos(), [])
		self.assertEqual(draft_of(record), (None, None))
		(row,) = decisions_about(name)
		self.assertEqual((row.mode, row.executed), ("Shadow", 0))

	def test_a_proposal_is_a_draft_made_as_the_acting_user_and_named_by_its_decision(self):
		draft_rule("Proposal")
		name = transaction()
		record = self.evaluate(name)
		(todo,) = todos()
		self.assertEqual(draft_of(record), ("ToDo", todo))
		self.assertEqual(frappe.db.get_value("ToDo", todo, ["owner", "docstatus"]), (user("acting"), 0))
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode, row.executed), ("Proposal", "Proposal", 0))
		self.assertIn(
			record,
			[
				item.name
				for item in decisions.open_proposals(
					frappe.db.get_value(DECISION, record, "company"), limit=1000
				)
			],
		)

	def test_the_draft_carries_a_note_that_names_its_decision(self):
		draft_rule("Proposal")
		record = self.evaluate(transaction())
		(todo,) = todos()
		notes = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "ToDo", "reference_name": todo, "comment_type": "Info"},
			pluck="content",
		)
		self.assertEqual(len(notes), 1)
		self.assertIn(record, notes[0])

	def test_the_master_switch_off_leaves_an_automatic_rule_a_draft_that_is_not_submitted(self):
		draft_rule("Automatic")
		name = transaction()
		record = self.evaluate(name)
		(todo,) = todos()
		(row,) = decisions_about(name)
		self.assertEqual((row.mode, row.executed, codes(row)), ("Proposal", 0, ["automatic_not_allowed"]))
		self.assertEqual(frappe.db.get_value("ToDo", todo, "docstatus"), 0)
		self.assertEqual(draft_of(record), ("ToDo", todo))

	def test_a_certain_automatic_case_makes_the_draft_and_submits_it(self):
		self.settings(automatic_allowed=1)
		draft_rule("Automatic")
		name = transaction()
		record = self.evaluate(name)
		(todo,) = todos()
		(row,) = decisions_about(name)
		self.assertEqual((row.mode, row.executed, row.result_document), ("Automatic", 1, todo))
		self.assertEqual(frappe.db.get_value("ToDo", todo, ["owner", "docstatus"]), (user("acting"), 1))
		self.assertEqual(draft_of(record), (None, None))

	def test_a_failing_check_makes_no_draft_because_nothing_could_be_submitted_as_it_stands(self):
		self.settings(automatic_allowed=1)
		draft_rule("Automatic", description="")
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.mode, row.executed), ("Proposal", 0))
		self.assertEqual(todos(), [])

	def test_a_draft_that_cannot_be_made_leaves_a_proposal_with_the_reason(self):
		def refuse(preview, existing):
			raise frappe.ValidationError("The supplier is missing")

		self.use_registry(pack.drafts_registry(prepare=refuse))
		draft_rule("Proposal")
		name = transaction()
		record = self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual(
			(row.mode, row.executed, codes(row)), ("Proposal", 0, ["mode_proposal", "draft_failed"])
		)
		self.assertEqual(draft_of(record), (None, None))
		self.assertEqual(todos(), [])

	def test_a_failing_submit_leaves_a_proposal_and_no_draft_behind(self):
		def refuse(reference):
			raise frappe.ValidationError("Not allowed")

		self.use_registry(pack.drafts_registry(submit=refuse))
		self.settings(automatic_allowed=1)
		draft_rule("Automatic")
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.mode, row.executed, codes(row)[-1]), ("Proposal", 0, "execution_failed"))
		self.assertEqual(todos(), [])

	def test_a_case_that_changed_before_the_automatic_submit_waits_and_a_confirmation_evaluates_it_again(
		self,
	):
		def changed(reference):
			raise CaseChanged("booked_meanwhile", "It is booked already.")

		self.use_registry(pack.drafts_registry(submit=changed))
		self.settings(automatic_allowed=1)
		draft_rule("Automatic")
		name = transaction()
		record = self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.mode, row.executed, codes(row)[-1]), ("Proposal", 0, "case_changed"))
		self.assertEqual(todos(), [])
		with as_user(user("manager")), self.scheduled() as scheduled:
			decisions.confirm(record)
		self.assertEqual(scheduled, [("Bank Transaction", name, 2)])
		self.assertEqual((self.decision(record).executed, todos()), (0, []))


class ReevaluatingTest(DraftActionTestCase):
	def test_a_case_evaluated_again_keeps_its_one_draft_and_the_newest_decision_names_it(self):
		draft_rule("Proposal")
		name = transaction()
		first = self.evaluate(name)
		(todo,) = todos()
		with mock.patch.object(pack, "prepare_draft", wraps=pack.prepare_draft) as prepare:
			self.use_registry(pack.drafts_registry(prepare=prepare))
			second = self.evaluate(name, 2)
		self.assertEqual(todos(), [todo])
		self.assertEqual(prepare.call_args.args[1], {"doctype": "ToDo", "name": todo})
		self.assertEqual(draft_of(second), ("ToDo", todo))
		self.assertEqual(draft_of(first), (None, None))

	def test_a_draft_a_person_changed_is_not_overwritten_and_not_submitted(self):
		self.settings(automatic_allowed=1)
		draft_rule("Automatic")
		name = transaction()
		self.settings(automatic_allowed=0)
		first = self.evaluate(name)
		(todo,) = todos()
		person_edits(todo, "Corrected by a person")
		self.settings(automatic_allowed=1)
		second = self.evaluate(name, 2)
		self.assertEqual(
			frappe.db.get_value("ToDo", todo, ["description", "docstatus"]), ("Corrected by a person", 0)
		)
		row = decisions_about(name)[-1]
		self.assertEqual((row.mode, row.executed), ("Proposal", 0))
		self.assertIn("draft_changed", codes(row))
		self.assertEqual(draft_of(second), ("ToDo", todo))
		self.assertEqual(draft_of(first), (None, None))

	def test_a_draft_nobody_changed_is_brought_up_to_date(self):
		draft_rule("Proposal")
		name = transaction()
		self.evaluate(name)
		(todo,) = todos()
		frappe.db.set_value("ToDo", todo, "description", "Stale", modified_by=user("acting"))
		self.evaluate(name, 2)
		self.assertTrue(frappe.db.get_value("ToDo", todo, "description").startswith("Book the fee: "))

	def test_a_draft_that_was_deleted_is_made_again(self):
		draft_rule("Proposal")
		name = transaction()
		self.evaluate(name)
		(todo,) = todos()
		frappe.delete_doc("ToDo", todo, force=True, ignore_permissions=True)
		second = self.evaluate(name, 2)
		(again,) = todos()
		self.assertEqual(draft_of(second), ("ToDo", again))


class ComparisonTest(DraftActionTestCase):
	def proposal(self) -> tuple[str, str]:
		draft_rule("Proposal")
		record = self.evaluate(transaction())
		(todo,) = todos()
		return record, todo

	def test_an_open_draft_waits_and_is_not_compared(self):
		record, _todo = self.proposal()
		self.assertEqual(self.settle(record), 0)
		row = self.decision(record)
		self.assertEqual((row.executed, row.review or None, row.shadow_agreement), (0, None, "Unknown"))

	def test_a_draft_submitted_as_proposed_agrees_and_is_confirmed_by_the_person(self):
		record, todo = self.proposal()
		frappe.db.set_value("ToDo", todo, {"docstatus": 1}, modified_by=PERSON)
		self.assertEqual(self.settle(record), 1)
		row = self.decision(record)
		self.assertEqual(
			(row.executed, row.review, row.shadow_agreement, row.comparison_basis, row.result_document),
			(1, "Confirmed", "Agreed", "draft_same", todo),
		)
		self.assertEqual(row.reviewed_by, PERSON)
		self.assertEqual(draft_of(record), ("ToDo", todo))
		self.assertEqual(self.settle(record), 0)

	def test_a_draft_submitted_with_changes_disagrees_and_names_the_fields(self):
		record, todo = self.proposal()
		person_edits(todo, "Corrected by a person", submit=True)
		self.assertEqual(self.settle(record), 1)
		row = self.decision(record)
		self.assertEqual((row.executed, row.review, row.shadow_agreement), (1, "Changed", "Disagreed"))
		(difference,) = json.loads(row.review_values)["differences"]
		self.assertEqual(difference["field"], "description")
		self.assertEqual(difference["submitted"], "Corrected by a person")
		view = decisions.presentation(record)
		self.assertTrue(
			any(
				"proposed" in item["text"] and "Corrected by a person" in item["text"]
				for item in view["happened"]
			)
		)

	def test_a_deleted_draft_counts_as_rejected_with_the_fact_recorded(self):
		record, todo = self.proposal()
		frappe.delete_doc("ToDo", todo, force=True, ignore_permissions=True)
		self.assertEqual(self.settle(record), 1)
		row = self.decision(record)
		self.assertEqual(
			(row.review, row.shadow_agreement, row.comparison_basis, row.executed),
			("Rejected", "Disagreed", "draft_deleted", 0),
		)
		self.assertEqual(row.review_reason, f"The draft ToDo {todo} was deleted.")
		self.assertEqual(draft_of(record), (None, None))
		self.assertNotIn(record, [item.name for item in decisions.open_proposals(row.company, limit=1000)])

	def test_a_cancelled_draft_counts_as_rejected_too(self):
		record, todo = self.proposal()
		frappe.db.set_value("ToDo", todo, "docstatus", 2)
		self.assertEqual(self.settle(record), 1)
		row = self.decision(record)
		self.assertEqual((row.review, row.comparison_basis), ("Rejected", "draft_cancelled"))

	def test_the_gate_counts_what_a_person_did_with_the_draft(self):
		record, todo = self.proposal()
		person_edits(todo, "Corrected by a person", submit=True)
		self.settle(record)
		rule_hash = frappe.db.get_value(DECISION, record, "rule_hash")
		found = [item for item in decisions.shadow_records(rule_hash) if item.agreed is not None]
		self.assertEqual([item.agreed for item in found], [False])

	def test_the_comparison_of_an_executed_automatic_decision_is_not_asked_for(self):
		self.settings(automatic_allowed=1)
		draft_rule("Automatic")
		record = self.evaluate(transaction())
		self.assertEqual(self.settle(record), 0)

	def test_a_submission_no_comparer_can_judge_is_recorded_as_a_confirmation_without_a_comparison(self):
		self.use_registry(pack.drafts_registry(compare_draft=None))
		record, todo = self.proposal()
		frappe.db.set_value("ToDo", todo, {"docstatus": 1}, modified_by=PERSON)
		self.assertEqual(self.settle(record), 1)
		row = self.decision(record)
		self.assertEqual((row.executed, row.review, row.shadow_agreement), (1, "Confirmed", "Unknown"))

	def test_a_comparison_that_is_pending_leaves_the_decision_waiting(self):
		def later(document, preview):
			return Comparison(Agreement.PENDING, Reason("later"))

		self.use_registry(pack.drafts_registry(compare_draft=later))
		record, todo = self.proposal()
		frappe.db.set_value("ToDo", todo, "docstatus", 1)
		self.assertEqual(self.settle(record), 0)
		self.assertEqual(self.decision(record).executed, 0)


class ConfirmingTest(DraftActionTestCase):
	def proposal(self) -> tuple[str, str]:
		draft_rule("Proposal")
		record = self.evaluate(transaction())
		(todo,) = todos()
		return record, todo

	def test_confirming_submits_the_draft_as_it_stands(self):
		record, todo = self.proposal()
		with as_user(user("manager")):
			decisions.confirm(record)
		row = self.decision(record)
		self.assertEqual((row.executed, row.review, row.result_document), (1, "Confirmed", todo))
		self.assertEqual(frappe.db.get_value("ToDo", todo, "docstatus"), 1)
		self.assertEqual(draft_of(record), (None, None))
		self.assertEqual(todos(), [todo])

	def test_a_draft_a_person_changed_is_submitted_from_its_own_form(self):
		record, todo = self.proposal()
		person_edits(todo, "Corrected by a person")
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.confirm(record)
		self.assertEqual(frappe.db.get_value("ToDo", todo, "docstatus"), 0)

	def test_a_draft_that_is_gone_is_not_made_again_by_a_confirmation(self):
		record, todo = self.proposal()
		frappe.delete_doc("ToDo", todo, force=True, ignore_permissions=True)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.confirm(record)

	def test_a_proposal_without_a_draft_is_made_and_submitted_by_the_confirmation(self):
		def refuse(preview, existing):
			raise frappe.ValidationError("The supplier is missing")

		self.use_registry(pack.drafts_registry(prepare=refuse))
		draft_rule("Proposal")
		record = self.evaluate(transaction())
		self.use_registry(pack.drafts_registry())
		with as_user(user("manager")):
			decisions.confirm(record)
		(todo,) = todos()
		self.assertEqual(self.decision(record).result_document, todo)
		self.assertEqual(frappe.db.get_value("ToDo", todo, "docstatus"), 1)

	def test_a_case_that_changed_since_gives_its_draft_back_and_is_evaluated_again(self):
		"""The draft goes first: it may hold what makes the document a case, such as the file of a receipt."""
		record, todo = self.proposal()

		def changed(reference):
			raise CaseChanged("booked_meanwhile", "It is booked already.")

		self.use_registry(pack.drafts_registry(submit=changed))
		subject = self.decision(record).subject
		at_schedule = []
		with (
			as_user(user("manager")),
			mock.patch.object(
				engine, "_enqueue_after_commit", side_effect=lambda *args: at_schedule.append((args, todos()))
			),
		):
			decisions.confirm(record)
		self.assertEqual(at_schedule, [(("Bank Transaction", subject, 2), [])])
		row = self.decision(record)
		self.assertEqual((row.executed, row.review or None), (0, None))
		self.assertEqual(draft_of(record), (None, None))
		self.assertFalse(frappe.db.exists("ToDo", todo))

	def test_own_values_are_not_given_to_a_draft_action(self):
		record, todo = self.proposal()
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.change(record, '{"priority": "High"}')
		self.assertEqual(frappe.db.get_value("ToDo", todo, "docstatus"), 0)


class HousekeepingTest(DraftActionTestCase):
	def test_rejecting_the_proposal_discards_a_draft_nobody_changed(self):
		draft_rule("Proposal")
		record = self.evaluate(transaction())
		with as_user(user("manager")):
			decisions.reject(record, "Not needed")
		self.assertEqual(todos(), [])
		self.assertEqual(draft_of(record), (None, None))

	def test_rejecting_the_proposal_leaves_a_draft_a_person_changed_named_by_its_decision(self):
		draft_rule("Proposal")
		record = self.evaluate(transaction())
		(todo,) = todos()
		person_edits(todo, "Corrected by a person")
		with as_user(user("manager")):
			decisions.reject(record, "Not needed")
		self.assertTrue(frappe.db.exists("ToDo", todo))
		self.assertEqual(draft_of(record), ("ToDo", todo))
		self.assertEqual(self.decision(record).review, "Rejected")
		self.assertEqual(self.settle(record), 0)

	def test_a_rule_that_no_longer_applies_has_its_untouched_draft_discarded(self):
		rule = draft_rule("Proposal")
		name = transaction()
		first = self.evaluate(name)
		with as_user(user("manager")):
			rules.change_mode(rule.name, "Off", "For the test")
		second = self.evaluate(name, 2)
		self.assertEqual(todos(), [])
		self.assertEqual(draft_of(first), (None, None))
		self.assertEqual(draft_of(second), (None, None))

	def test_a_rule_that_no_longer_applies_leaves_a_draft_a_person_changed_with_its_decision(self):
		rule = draft_rule("Proposal")
		name = transaction()
		first = self.evaluate(name)
		(todo,) = todos()
		person_edits(todo, "Corrected by a person")
		with as_user(user("manager")):
			rules.change_mode(rule.name, "Off", "For the test")
		self.evaluate(name, 2)
		self.assertTrue(frappe.db.exists("ToDo", todo))
		self.assertEqual(draft_of(first), ("ToDo", todo))

	def test_a_rule_moved_to_shadow_makes_no_draft_and_discards_the_open_one(self):
		rule = draft_rule("Proposal")
		name = transaction()
		self.evaluate(name)
		with as_user(user("manager")):
			rules.change_mode(rule.name, "Shadow", "For the test")
		self.evaluate(name, 2)
		self.assertEqual(todos(), [])

	def test_a_case_decided_by_hand_has_its_untouched_draft_discarded(self):
		draft_rule("Proposal")
		name = transaction()
		first = self.evaluate(name)
		by_hand = frappe.get_doc({"doctype": "ToDo", "description": "Posted by hand"}).insert(
			ignore_permissions=True
		)
		decisions.record_by_hand("Bank Transaction", name, ("ToDo", by_hand.name), SHOWN)
		self.assertEqual(todos(), [])
		self.assertEqual(draft_of(first), (None, None))

	def test_a_case_decided_by_hand_leaves_a_draft_a_person_changed_with_its_decision(self):
		draft_rule("Proposal")
		name = transaction()
		first = self.evaluate(name)
		(todo,) = todos()
		person_edits(todo, "Corrected by a person")
		by_hand = frappe.get_doc({"doctype": "ToDo", "description": "Posted by hand"}).insert(
			ignore_permissions=True
		)
		decisions.record_by_hand("Bank Transaction", name, ("ToDo", by_hand.name), SHOWN)
		self.assertTrue(frappe.db.exists("ToDo", todo))
		self.assertEqual(draft_of(first), ("ToDo", todo))

	def test_a_draft_that_cannot_be_discarded_stays_named_by_its_decision(self):
		def refuse(reference, reason):
			raise frappe.ValidationError("Cannot remove")

		draft_rule("Proposal")
		name = transaction()
		first = self.evaluate(name)
		(todo,) = todos()
		self.use_registry(pack.drafts_registry(discard=refuse))
		with as_user(user("manager")):
			decisions.reject(first, "Not needed")
		self.assertEqual(draft_of(first), ("ToDo", todo))

	def test_the_person_who_rejects_is_told_that_the_draft_stays_and_why(self):
		def refuse(reference, reason):
			raise frappe.PermissionError("No permission to <strong>delete</strong> the draft")

		draft_rule("Proposal")
		first = self.evaluate(transaction())
		(todo,) = todos()
		self.use_registry(pack.drafts_registry(discard=refuse))
		frappe.local.message_log = []
		with as_user(user("manager")):
			decisions.reject(first, "Not needed")
		shown = " ".join(str(message) for message in frappe.local.message_log)
		self.assertIn(todo, shown)
		self.assertIn("stays with the decision. Reason: No permission to delete the draft.", shown)
		self.assertNotIn("strong&gt;", shown)
		self.assertNotIn("<strong>", shown)
		self.assertIn("Delete the draft by hand", shown)
		self.assertEqual(draft_of(first), ("ToDo", todo))

	def test_a_draft_a_person_changed_stays_without_a_message_when_the_proposal_is_rejected(self):
		draft_rule("Proposal")
		first = self.evaluate(transaction())
		(todo,) = todos()
		person_edits(todo, "Corrected by a person")
		frappe.local.message_log = []
		with as_user(user("manager")):
			decisions.reject(first, "Not needed")
		self.assertEqual(frappe.local.message_log, [])
