"""The receivables pack on a real ERPNext site without Forderungsbote and Versandbote: nothing is known of a claim,
the sweep finds no case, a case evaluated anyway is not certain and says why, and nothing is made.

On the CI job without the sister apps this is their real absence; where they are installed, the lookups of the pack
(`owners.forderungsbote`, `owners.versandbote`) are made to answer as on a site without them. Every name and amount is
invented; the days are fixed in 2026."""

import json
from contextlib import ExitStack
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import engine, receivables_rules, site_registry
from automatisierungsbote.packs.receivables import checks, facts, owners, plans, site, starter
from automatisierungsbote.records.values import restore
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	COMPANY,
	CUSTOMER,
	ITEM,
	PRICE_LIST,
	account,
	set_up_the_company,
)

setUpModule, tearDownModule = helpers.site_guard()

SETTINGS = "Automation Company Settings"
RULE = "Automation Rule"
DUE = "2026-03-02"


class WithoutSisterAppsTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		if not frappe.db.exists("Fiscal Year", {"year_start_date": "2026-01-01"}):
			frappe.get_doc(
				{
					"doctype": "Fiscal Year",
					"year": "Example 2026",
					"year_start_date": "2026-01-01",
					"year_end_date": "2026-12-31",
				}
			).insert()
		values = {
			"evaluation_enabled": 1,
			"evaluate_from": "2026-01-01",
			"acting_user": ACTOR,
			"receivables_enabled": 1,
			"receivables_from": "2026-01-01",
		}
		if frappe.db.exists(SETTINGS, COMPANY):
			frappe.db.set_value(SETTINGS, COMPANY, values)
		else:
			frappe.get_doc({"doctype": SETTINGS, "company": COMPANY, **values}).insert(
				ignore_permissions=True
			)
		with as_user(user("manager")):
			receivables_rules.load_starter_rules(COMPANY)
			for rule in starter.starter_rules():
				name = frappe.db.get_value(
					RULE, {"rule_key": rule.key("ext")}, "name", order_by="version desc"
				)
				document = frappe.get_doc(RULE, name)
				if document.docstatus == 0:
					document.submit()

	def setUp(self):
		stack = ExitStack()
		self.addCleanup(stack.close)
		installed = frappe.get_installed_apps()
		if "forderungsbote" in installed:
			stack.enter_context(mock.patch.object(owners, "forderungsbote", return_value=None))
			stack.enter_context(mock.patch.object(owners, "claims_status", return_value="missing"))
		if "versandbote" in installed:
			stack.enter_context(mock.patch.object(owners, "versandbote", return_value=None))
			stack.enter_context(mock.patch.object(owners, "dispatch_status", return_value="missing"))
		stack.enter_context(self.freeze_time("2026-03-20 10:00:00", tick=True))
		site.forget_due_cases()

	def invoice(self) -> str:
		document = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": COMPANY,
				"customer": CUSTOMER,
				"posting_date": "2026-02-01",
				"set_posting_time": 1,
				"due_date": DUE,
				"currency": "EUR",
				"conversion_rate": 1,
				"selling_price_list": PRICE_LIST,
				"plc_conversion_rate": 1,
				"ignore_pricing_rule": 1,
				"items": [{"item_code": ITEM, "qty": 1, "rate": 119, "income_account": account("Sales")}],
				"payment_schedule": [{"due_date": DUE, "invoice_portion": 100, "payment_amount": 119}],
			}
		).insert()
		document.submit()
		return document.name

	def test_the_sister_apps_count_as_missing(self):
		self.assertIsNone(owners.forderungsbote())
		self.assertIsNone(owners.versandbote())
		self.assertEqual((owners.claims_status(), owners.dispatch_status()), ("missing", "missing"))

	def test_the_sweep_finds_no_case(self):
		name = self.invoice()
		row = frappe.db.get_value("Payment Schedule", {"parent": name}, "name")
		table = frappe.qb.DocType("Payment Schedule")
		self.assertEqual(site.due_rows(COMPANY, frappe.utils.getdate()).select(table.name).run(), ())
		self.assertEqual(site.missed_rows(COMPANY, "2026-01-01").select(table.name).run(), ())
		with mock.patch.object(engine, "_enqueue_after_commit") as scheduled:
			engine._sweep_company(site_registry.registry(), COMPANY)
			engine._due_company(site_registry.registry(), COMPANY)
		self.assertNotIn(row, repr(scheduled.call_args_list))

	def test_a_case_evaluated_anyway_is_not_certain_says_why_and_makes_nothing(self):
		name = self.invoice()
		document = frappe.get_doc(
			"Payment Schedule", frappe.db.get_value("Payment Schedule", {"parent": name})
		)
		self.assertTrue(site.row_applies(document))
		found = site.provide(document)
		self.assertIs(found[facts.CLAIMS_APP], False)
		self.assertIs(found[facts.DISPATCH_APP], False)
		for key in (facts.NEXT_LEVEL, facts.OUTSTANDING, facts.DUNNING_TYPE, facts.ACTIONS):
			self.assertNotIn(key, found)
		preview = plans.build(found, {})
		result = checks.dunning_possible(found, preview)
		self.assertEqual((result.passed, result.reason.code), (False, "forderungsbote_missing"))
		before = frappe.db.count("Dunning")
		with self.assertRaises(frappe.ValidationError):
			site.execute({**preview, "invoice": name, "rows": [document.name], "dunning_type": "Example"})
		self.assertEqual(frappe.db.count("Dunning"), before)

	def test_the_engine_records_a_decision_that_names_what_is_not_known(self):
		name = self.invoice()
		row = frappe.db.get_value("Payment Schedule", {"parent": name})
		with mock.patch.object(engine, "_enqueue_after_commit"):
			engine.evaluate("Payment Schedule", row, 1)
		(decision,) = frappe.get_all(
			"Automation Decision",
			filters={"subject_type": "Payment Schedule", "subject": row},
			fields=["outcome", "executed", "reasons", "facts"],
		)
		self.assertEqual((decision.outcome, decision.executed), ("None", 0))
		reasons = {item["code"]: item["detail"] for item in json.loads(decision.reasons)}
		self.assertIn(facts.NEXT_LEVEL, reasons["rule_not_evaluated"])
		self.assertIs(restore(json.loads(decision.facts))[facts.CLAIMS_APP], False)
		self.assertEqual(frappe.db.count("Overdue Payment", {"sales_invoice": name}), 0)
