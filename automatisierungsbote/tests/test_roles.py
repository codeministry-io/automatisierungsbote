"""The roles of the app on a site and what each role may do with the DocTypes of the core, as Frappe applies it to
users of each role; installing and migrating set the roles up again without changing anything."""

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import install
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import user

setUpModule, tearDownModule = helpers.site_guard()

RULE, DECISION, SETTINGS = "Automation Rule", "Automation Decision", "Automation Company Settings"
TARGET = "Automation Delivery Target"
CHECKED = ("read", "write", "create", "delete", "submit", "cancel", "amend")
MATRIX = {
	"manager": {
		RULE: {"read", "write", "create", "delete", "submit"},
		DECISION: {"read"},
		SETTINGS: {"read", "write", "create"},
		TARGET: {"read", "write", "create"},
	},
	"reviewer": {RULE: {"read", "create"}, DECISION: {"read"}, SETTINGS: {"read"}, TARGET: {"read"}},
	"engine": {RULE: {"read"}, DECISION: {"read"}, SETTINGS: {"read"}, TARGET: {"read"}},
	"accounts_manager": {RULE: {"read"}, DECISION: {"read"}, SETTINGS: set(), TARGET: set()},
	"accounts_user": {RULE: {"read"}, DECISION: {"read"}, SETTINGS: set(), TARGET: set()},
	"auditor": {RULE: {"read"}, DECISION: {"read"}, SETTINGS: set(), TARGET: set()},
	"system_manager": {RULE: {"read"}, DECISION: {"read"}, SETTINGS: {"read"}, TARGET: {"read"}},
	"plain": {RULE: set(), DECISION: set(), SETTINGS: set(), TARGET: set()},
}


class RolesTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def test_the_three_roles_of_the_app_exist_with_access_to_the_desk(self):
		self.assertEqual(
			install.ROLES,
			("Automatisierungsbote Manager", "Automatisierungsbote Reviewer", "Automatisierungsbote"),
		)
		for role in install.ROLES:
			with self.subTest(role=role):
				self.assertEqual(frappe.db.get_value("Role", role, "desk_access"), 1)

	def test_what_each_role_may_do(self):
		for key, expected in MATRIX.items():
			for doctype, rights in expected.items():
				with self.subTest(user=key, doctype=doctype):
					held = {
						right for right in CHECKED if frappe.has_permission(doctype, right, user=user(key))
					}
					self.assertEqual(held, rights)

	def test_installing_and_migrating_again_changes_nothing(self):
		before = frappe.get_all(
			"Role", filters={"name": ["in", list(install.ROLES)]}, fields=["name", "modified"]
		)
		install.after_install()
		install.after_migrate()
		after = frappe.get_all(
			"Role", filters={"name": ["in", list(install.ROLES)]}, fields=["name", "modified"]
		)
		self.assertEqual(sorted(after, key=str), sorted(before, key=str))

	def test_a_missing_role_is_made_again(self):
		frappe.db.delete("Role", {"name": install.ENGINE_ROLE})
		install.after_migrate()
		self.assertTrue(frappe.db.exists("Role", install.ENGINE_ROLE))
		frappe.db.rollback()

	def test_the_reviewer_role_is_made_on_a_site_that_had_only_the_other_two(self):
		frappe.db.delete("Has Role", {"role": install.REVIEWER_ROLE})
		frappe.db.delete("Role", {"name": install.REVIEWER_ROLE})
		install.after_migrate()
		self.assertEqual(frappe.db.get_value("Role", install.REVIEWER_ROLE, "desk_access"), 1)
		frappe.db.rollback()
