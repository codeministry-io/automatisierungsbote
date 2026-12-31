"""A site that had the delivery pack of the fork releases before: its rules are taken out of use, so that they hold up
no rule beside them, what it sent stays on record, a file it sent is no original of one to book, and nothing is sent.
Every rule, file and mark is invented; the rules are ones of the test pack that name what is gone, as the site
holds them."""

import io
import json
from contextlib import redirect_stdout

import frappe

from automatisierungsbote import engine, former_delivery
from automatisierungsbote.patches import leave_the_delivery_pack
from automatisierungsbote.tests import documents_files as files
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.test_arrivals_site import BOOKED, SENT, decide
from automatisierungsbote.tests.test_documents_intake_site import IntakeTestCase, make_file
from automatisierungsbote.tests.test_engine import (
	DECISION,
	RULE,
	EngineTestCase,
	codes,
	decisions_about,
	transaction,
	transaction_rule,
)

setUpModule, tearDownModule = helpers.site_guard()


def former_rule(mode: str = "Automatic", **left) -> str:
	"""A released rule as the pack left it: with an action or a trigger that is gone."""
	rule = transaction_rule(mode)
	frappe.db.set_value(RULE, rule.name, left or {"action": "delivery.send_file"}, update_modified=False)
	return rule.name


def make_mark(key: str) -> None:
	"""The mark of a mail as the pack wrote it: a Comment on the DocType of the targets, named by its key."""
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": "DocType",
			"reference_name": former_delivery.TARGET,
			"content": json.dumps({"state": "sent"}),
		}
	).db_insert()


class RulesTest(EngineTestCase):
	def suspended(self) -> list[str]:
		return former_delivery.suspend_rules()

	def test_a_rule_with_an_action_or_a_trigger_that_is_gone_is_suspended_with_the_reason(self):
		gone = [former_rule()] + [former_rule(rule_trigger=name) for name in former_delivery.TRIGGERS]
		kept = transaction_rule("Proposal").name
		found = self.suspended()
		self.assertEqual(set(gone) - set(found), set())
		self.assertNotIn(kept, found)
		for name in gone:
			state, reason, mode = frappe.db.get_value(RULE, name, ["state", "change_reason", "mode"])
			self.assertEqual((state, mode), ("Suspended", "Automatic"))
			self.assertIn("no longer part of this app", reason)
			self.assertTrue(frappe.db.exists("Comment", {"reference_doctype": RULE, "reference_name": name}))
		self.assertEqual(frappe.db.get_value(RULE, kept, "state"), "Released")

	def test_a_second_run_changes_nothing(self):
		former_rule()
		self.assertTrue(self.suspended())
		self.assertEqual(self.suspended(), [])

	def test_a_rule_that_books_acts_again_once_the_rule_beside_it_is_suspended(self):
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		former_rule()
		held = transaction()
		engine.evaluate("Bank Transaction", held, 1)
		(row,) = decisions_about(held)
		self.assertEqual(row.executed, 0)
		self.assertIn("rule_invalid", codes(row))
		self.suspended()
		free = transaction()
		engine.evaluate("Bank Transaction", free, 1)
		(row,) = decisions_about(free)
		self.assertEqual((row.executed, codes(row)), (1, ["certain"]))


class PatchTest(EngineTestCase):
	def run_patch(self) -> str:
		# An entry of the Error Log outlives a rollback.
		self.addCleanup(frappe.db.delete, "Error Log", {"method": former_delivery.TITLE})
		said = io.StringIO()
		with redirect_stdout(said):
			leave_the_delivery_pack.execute()
		return said.getvalue()

	def test_it_says_what_it_suspended_and_how_much_the_site_keeps_and_deletes_nothing(self):
		rule = former_rule()
		make_mark("example")
		note = helpers.make_company("Automatisierungsbote Versand GmbH", "AVG")
		decide(note, 1, SENT)
		before = (former_delivery.marks(), frappe.db.count(DECISION))
		said = self.run_patch()
		self.assertIn(rule, said)
		self.assertIn(f"{former_delivery.TARGET}: {before[0]}.", said)
		self.assertEqual((former_delivery.marks(), frappe.db.count(DECISION)), before)
		self.assertTrue(frappe.db.exists("Error Log", {"method": former_delivery.TITLE}))

	def test_an_open_decision_of_a_rule_of_the_pack_is_counted_and_a_handled_one_is_not(self):
		rule = transaction_rule("Proposal")
		row = transaction()
		record = engine.evaluate("Bank Transaction", row, 1)
		before = former_delivery.open_decisions()
		frappe.db.set_value(RULE, rule.name, "action", "delivery.send_mail", update_modified=False)
		self.assertEqual(former_delivery.open_decisions(), before + 1)
		frappe.db.set_value(DECISION, record, "review", "Rejected", update_modified=False)
		self.assertEqual(former_delivery.open_decisions(), before)

	def test_removing_the_app_takes_the_marks_and_the_secrets_of_the_targets(self):
		make_mark("example")
		frappe.db.sql(
			"insert into `__Auth` (doctype, name, fieldname, password, encrypted) values (%s, %s, %s, %s, 1)",
			(former_delivery.TARGET, "example", "secret", "x"),
		)
		former_delivery.remove()
		self.assertEqual(former_delivery.marks(), 0)
		self.assertFalse(
			frappe.db.sql("select name from `__Auth` where doctype = %s", former_delivery.TARGET)
		)


class SentFilesTest(IntakeTestCase):
	"""A document that was sent and comes to be booked is a case of the intake, whichever of the two arrived first."""

	def twin(self, first: dict | None, folder: str) -> tuple[str, str]:
		"""An earlier file, decided with the facts `first` if there are any and lying in `folder`, and a later file
		of the same content in the intake."""
		content = files.pdf([f"Rechnung {frappe.generate_hash(length=8)}"])
		own = self.folder(f"{self.intake()}/{self.company}")
		with self.scheduled():
			earlier = make_file("a.pdf", "Home/Attachments", content)
			if first is not None:
				decide(earlier, 1, first)
			frappe.db.set_value("File", earlier, "folder", folder, update_modified=False)
			later = make_file("b.pdf", own, content)
		return earlier, later

	@staticmethod
	def intake() -> str:
		from automatisierungsbote.packs.documents import intake

		return intake.INTAKE

	def is_case(self, name: str) -> bool:
		from automatisierungsbote.packs.documents import intake_site

		return intake_site.applies(self.document(name))

	def test_a_file_that_was_sent_is_not_the_original_of_one_to_book(self):
		for facts, folder in ((SENT, "Home/Attachments"), (None, former_delivery.FOLDER)):
			with self.subTest(folder=folder):
				_earlier, later = self.twin(facts, folder)
				self.assertTrue(self.is_case(later))

	def test_a_file_that_was_booked_still_is(self):
		_earlier, later = self.twin(BOOKED, "Home/Attachments")
		self.assertFalse(self.is_case(later))
