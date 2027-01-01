"""Rolling back to a savepoint of the app when the database has already ended the transaction, as it does on a
deadlock or a conflict of snapshot isolation: the savepoint is gone with it, and the error of rolling back to it must
neither hide the error that ended the transaction nor leave Frappe's side of the transaction behind."""

from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote.tests.helpers import other_connection, site_guard
from automatisierungsbote.transactions import latest, rollback_to

setUpModule, tearDownModule = site_guard()


def note(title: str) -> str:
	return frappe.get_doc({"doctype": "ToDo", "description": title}).insert(ignore_permissions=True).name


def ended_by_the_database() -> None:
	"""What a deadlock does: the database rolls back the whole transaction, savepoints included, without Frappe."""
	frappe.db._cursor.execute("rollback")


class RollbackToTest(IntegrationTestCase):
	def test_a_savepoint_that_stands_is_rolled_back_to(self):
		before = note("Before the savepoint of the test")
		frappe.db.savepoint("automatisierungsbote_test")
		after = note("After the savepoint of the test")
		self.assertTrue(rollback_to("automatisierungsbote_test"))
		self.assertTrue(frappe.db.exists("ToDo", before))
		self.assertFalse(frappe.db.exists("ToDo", after))

	def test_a_transaction_the_database_ended_is_rolled_back_on_frappes_side_too(self):
		frappe.db.savepoint("automatisierungsbote_test")
		note("Lost with the transaction")
		called = []
		frappe.db.after_commit.add(lambda: called.append("after commit"))
		ended_by_the_database()
		self.assertFalse(rollback_to("automatisierungsbote_test"))
		self.assertFalse(frappe.db.exists("ToDo", {"description": "Lost with the transaction"}))
		frappe.db.commit()
		self.assertEqual(called, [])
		self.assertTrue(frappe.db.sql("select 1"))

	def test_any_other_error_is_raised(self):
		with (
			mock.patch.object(frappe.db, "rollback", side_effect=frappe.QueryTimeoutError("the test")),
			self.assertRaises(frappe.QueryTimeoutError),
		):
			rollback_to("automatisierungsbote_test")


class LatestTest(IntegrationTestCase):
	"""A transaction keeps seeing the rows as they were when it first read; `latest` reads what stands now."""

	def remove(self, name: str) -> None:
		with other_connection():
			frappe.db.delete("ToDo", {"name": name})
			frappe.db.commit()

	def test_it_sees_what_another_connection_committed_since_and_the_transaction_goes_on_as_it_was(self):
		frappe.db.count("ToDo")
		mine = note("Open in the transaction of the test")
		with other_connection():
			other = note("Committed by another connection")
			frappe.db.commit()
		self.addCleanup(self.remove, other)
		own = frappe.local.db
		self.assertFalse(frappe.db.exists("ToDo", other))
		with latest():
			self.assertTrue(frappe.db.exists("ToDo", other))
			self.assertFalse(frappe.db.exists("ToDo", mine))
		self.assertIs(frappe.local.db, own)
		self.assertTrue(frappe.db.exists("ToDo", mine))

	def test_an_error_inside_gives_the_connection_back(self):
		own = frappe.local.db
		with self.assertRaises(ValueError), latest():
			raise ValueError("the test")
		self.assertIs(frappe.local.db, own)
