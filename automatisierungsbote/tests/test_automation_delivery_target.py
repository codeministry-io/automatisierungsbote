"""The delivery targets on a site: the manager keeps them and nobody deletes one; saving refuses an address or a
header that is not one; and the secret is kept encrypted, out of the table, the list and the history of changes."""

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user

setUpModule, tearDownModule = helpers.site_guard()

TARGET = "Automation Delivery Target"
HEADER_VALUE = "Token example-secret-0001"


def target(**values):
	return frappe.get_doc(
		{
			"doctype": TARGET,
			"title": "Example Archive",
			"base_url": "https://archive.example.com",
			"header_name": "Authorization",
			"secret": HEADER_VALUE,
		}
		| values
	)


class DeliveryTargetTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def test_the_manager_keeps_the_targets_and_nobody_deletes_one(self):
		with as_user(user("manager")):
			made = target().insert()
		self.assertEqual((made.title, made.disabled), ("Example Archive", 0))
		self.assertNotEqual(made.name, made.title)
		for key in ("manager", "reviewer", "system_manager"):
			with self.subTest(user=key):
				self.assertFalse(frappe.has_permission(TARGET, "delete", made.name, user=user(key)))
		for key in ("reviewer", "engine", "system_manager"):
			with self.subTest(user=key):
				self.assertTrue(frappe.has_permission(TARGET, "read", made.name, user=user(key)))
				self.assertFalse(frappe.has_permission(TARGET, "write", made.name, user=user(key)))

	def test_saving_refuses_an_address_or_a_header_that_is_not_one(self):
		for values in (
			{"base_url": "ftp://archive.example.com"},
			{"base_url": "https://user:example-password@archive.example.com"},
			{"base_url": "https://archive.example.com/?token=example"},
			{"base_url": "https://archive.example.com/#part"},
			{"header_name": "Authorization: Token"},
			{"header_name": ""},
			{"secret": ""},
		):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
				target(**values).insert(ignore_permissions=True)
		made = target(header_name="", secret="").insert(ignore_permissions=True)
		self.assertFalse(made.get_password("secret", raise_exception=False))

	def test_the_secret_is_kept_encrypted_and_shown_nowhere(self):
		made = target().insert(ignore_permissions=True)
		self.assertEqual(made.get_password("secret"), HEADER_VALUE)
		self.assertNotIn(HEADER_VALUE, str(frappe.db.get_value(TARGET, made.name, "secret")))
		self.assertNotIn(HEADER_VALUE, str(frappe.get_all(TARGET, fields=["*"])))
		changed = frappe.get_doc(TARGET, made.name)
		changed.update({"title": "Example Archive 2", "secret": "Token example-secret-0002"}).save(
			ignore_permissions=True
		)
		self.assertEqual(changed.get_password("secret"), "Token example-secret-0002")
		# The diff a Version of the change holds, made as Frappe makes it on save; a test that rolls back does not
		# keep the Version itself.
		version = frappe.new_doc("Version")
		self.assertTrue(version.update_version_info(changed.get_doc_before_save(), changed))
		self.assertIn("Example Archive 2", version.data)
		self.assertNotIn("example-secret", version.data)
