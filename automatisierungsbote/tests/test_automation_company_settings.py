"""The settings of a company on a site: one per company; the acting user is an enabled system user with the role of
the engine and never the Administrator; and model steps need Frappe's Flow module, so that the app works on a site
without it."""

from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings import (
	automation_company_settings,
)
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import OTHER_COMPANY, as_user, make_user, user

setUpModule, tearDownModule = helpers.site_guard()

SETTINGS = "Automation Company Settings"


def settings(**values):
	return frappe.get_doc({"doctype": SETTINGS, "company": OTHER_COMPANY} | values)


class SettingsTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def test_the_manager_keeps_the_settings_of_a_company(self):
		with as_user(user("manager")):
			made = settings(automatic_allowed=1).insert()
		self.assertEqual(made.name, OTHER_COMPANY)
		self.assertTrue(frappe.has_permission(SETTINGS, "read", made.name, user=user("system_manager")))
		for key in ("system_manager", "accounts_manager", "engine"):
			with self.subTest(user=key):
				self.assertFalse(frappe.has_permission(SETTINGS, "write", made.name, user=user(key)))

	def test_one_settings_document_per_company(self):
		settings().insert(ignore_permissions=True)
		with self.assertRaises(frappe.DuplicateEntryError):
			settings().insert(ignore_permissions=True)

	def test_a_further_name_has_several_words_and_is_not_the_name_of_another_company(self):
		made = settings(printed_names="Erika Beispielfrau\n\nErika Beispielfrau Beratung").insert(
			ignore_permissions=True
		)
		self.assertEqual(made.printed_names, "Erika Beispielfrau\n\nErika Beispielfrau Beratung")
		taken = frappe.db.get_value("Company", helpers.COMPANY, "company_name")

		def save(names: str) -> None:
			document = frappe.get_doc(SETTINGS, OTHER_COMPANY)
			document.printed_names = names
			document.save(ignore_permissions=True)

		with self.assertRaisesRegex(frappe.ValidationError, "only one word"):
			save("Beispielfrau")
		with self.assertRaisesRegex(frappe.ValidationError, "is the name of the company"):
			save(f"Erika Beispielfrau\n{taken}")
		for company in (helpers.COMPANY, OTHER_COMPANY):
			frappe.db.set_value("Company", company, "tax_id", "DE999999999")
		save(f"Erika Beispielfrau\n{taken}")

	def test_the_acting_user_is_an_enabled_system_user_with_the_engine_role(self):
		settings(acting_user=user("acting")).insert(ignore_permissions=True)
		disabled = make_user("automatisierungsbote-disabled@example.com", ["Automatisierungsbote"])
		frappe.db.set_value("User", disabled, "enabled", 0)
		website = make_user("automatisierungsbote-website@example.com", [])
		frappe.db.set_value("User", website, "user_type", "Website User")
		for acting in ("Administrator", "Guest", disabled, website, user("manager"), "nobody@example.com"):
			with self.subTest(user=acting), self.assertRaises(frappe.ValidationError):
				frappe.get_doc(SETTINGS, OTHER_COMPANY).update({"acting_user": acting}).save(
					ignore_permissions=True
				)

	def test_the_field_acting_user_offers_only_the_users_who_may_act(self):
		disabled = make_user("automatisierungsbote-disabled@example.com", ["Automatisierungsbote"])
		frappe.db.set_value("User", disabled, "enabled", 0)
		with as_user(user("manager")):
			offered = [
				name
				for name, *_rest in automation_company_settings.acting_users("User", "", "name", 0, 500, {})
			]
			found = automation_company_settings.acting_users("User", "acting", "name", 0, 20, {})
		self.assertIn(user("acting"), offered)
		for refused in ("Administrator", "Guest", disabled, user("manager")):
			with self.subTest(user=refused):
				self.assertNotIn(refused, offered)
		self.assertEqual([name for name, *_rest in found], [user("acting")])
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			automation_company_settings.acting_users("User", "", "name", 0, 20, {})

	def test_evaluation_needs_an_acting_user_and_a_first_day(self):
		for values in ({"evaluate_from": "2026-01-01"}, {"acting_user": user("acting")}):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
				settings(evaluation_enabled=1, **values).insert(ignore_permissions=True)

	def test_the_acting_user_of_a_company_is_checked_each_time_it_is_asked_for(self):
		self.assertEqual(automation_company_settings.acting_user(helpers.COMPANY), user("acting"))
		frappe.db.set_value("User", user("acting"), "enabled", 0)
		with self.assertRaises(frappe.ValidationError):
			automation_company_settings.acting_user(helpers.COMPANY)
		with self.assertRaises(frappe.ValidationError):
			automation_company_settings.acting_user(OTHER_COMPANY)


class FlowTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def test_without_the_flow_module_model_steps_cannot_be_allowed(self):
		with mock.patch.object(automation_company_settings, "flow_available", return_value=False):
			self.assertEqual(automation_company_settings.model_options(), {"available": False, "models": []})
			with self.assertRaises(frappe.ValidationError):
				settings(model_steps_allowed=1, model="any").insert(ignore_permissions=True)
			with self.assertRaises(frappe.ValidationError):
				settings(model="any").insert(ignore_permissions=True)
			made = settings(automatic_allowed=1).insert(ignore_permissions=True)
		self.assertEqual(made.model_steps_allowed, 0)

	def test_with_the_flow_module_the_model_is_an_enabled_flow_model(self):
		if not automation_company_settings.flow_available():
			self.skipTest("this Frappe has no Flow module")
		with self.assertRaises(frappe.ValidationError):
			settings(model_steps_allowed=1, model="No Such Model").insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			settings(model_steps_allowed=1).insert(ignore_permissions=True)
		model = frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": "Automatisierungsbote Test Model",
				"enabled": 1,
				"model_id": "test/model",
			}
		)
		# The controller of Flow Model asks the model whether it answers, which no test may do.
		model.name = model.title
		model.db_insert()
		with as_user(user("manager")):
			self.assertIn(model.name, automation_company_settings.model_options()["models"])
		made = settings(model_steps_allowed=1, model=model.name).insert(ignore_permissions=True)
		self.assertEqual(made.model, model.name)
		frappe.db.set_value("Flow Model", model.name, "enabled", 0)
		with self.assertRaises(frappe.ValidationError):
			made.save(ignore_permissions=True)

	def test_a_second_model_is_another_enabled_flow_model_and_needs_the_first(self):
		if not automation_company_settings.flow_available():
			self.skipTest("this Frappe has no Flow module")
		first = helpers.make_flow_model()
		second = helpers.make_flow_model(model_id="custom/example-model-2")
		for values in (
			{"model_steps_allowed": 1, "model": first, "second_model": first},
			{"model_steps_allowed": 1, "model": first, "second_model": "No Such Model"},
			{"model_steps_allowed": 1, "second_model": second},
		):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
				settings(**values).insert(ignore_permissions=True)
		made = settings(model_steps_allowed=1, model=first, second_model=second).insert(
			ignore_permissions=True
		)
		self.assertEqual(made.second_model, second)
		self.assertEqual(automation_company_settings.second_model_of(OTHER_COMPANY), second)
		frappe.db.set_value("Flow Model", second, "enabled", 0)
		with self.assertRaises(frappe.ValidationError):
			made.save(ignore_permissions=True)
		made = frappe.get_doc(SETTINGS, OTHER_COMPANY)
		made.second_model = None
		made.save(ignore_permissions=True)
		self.assertIsNone(automation_company_settings.second_model_of(OTHER_COMPANY))
