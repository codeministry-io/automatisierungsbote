"""Loading the starter rules of the accounting pack into a company on a site: only the manager may, every rule
arrives as a draft in the mode Shadow and is never released, a key that exists is left as it is, a second load
changes nothing, and a rule whose settings are missing is not loaded but named with the setting it needs. A key whose
versions all differ from the starter rule the app ships now is named as having a newer starter version, and the
manager may take it as the next version of the key, a draft in the mode Shadow; the versions there stay as they are.

It uses the invented company of the accounting pack's own site tests, whose settings have no pattern of purchase
invoice numbers and no payees for social security or net wages."""

import json
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings import (
	create_starter_version,
	load_starter_rules,
	optional_starter_rules,
)
from automatisierungsbote.packs.accounting import starter
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_accounting_site import (
	COMPANY,
	MANAGER_OF_COMPANY,
	MANAGER_OF_OTHER,
	MANAGER_ROLE,
	OTHER_COMPANY,
	account,
	make_account,
	other_company,
	restrict,
	save_settings,
	set_up_the_company,
)

setUpModule, tearDownModule = helpers.site_guard()

RULE = "Automation Rule"
LOADED = (
	"transfer",
	"service_transfer",
	"service_transfer_bank",
	"supplier_payment",
	"customer_payment",
	"shared_supplier_payment",
	"sales_invoice",
	"fee",
	"interest",
	"service_fees",
	"direct_debit_return",
	"tax_office",
	"history",
	"choice_confirms",
	"choice_number",
	"choice_internal",
	"choice_open",
)


def key(case: str) -> str:
	return f"bank.{case}.ext"


class StarterRulesTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		save_settings()

	def setUp(self):
		# A released version cannot be deleted through the document; the class rolls back what its tests wrote.
		names = frappe.get_all(RULE, filters={"rule_key": ["like", "bank.%.ext"]}, pluck="name")
		if names:
			frappe.db.delete("Automation Rule Condition", {"parenttype": RULE, "parent": ["in", names]})
			frappe.db.delete(RULE, {"name": ["in", names]})

	def load(self, optional=None) -> dict:
		with as_user(user("manager")):
			return load_starter_rules(COMPANY, optional)

	def test_the_rules_the_settings_allow_arrive_as_drafts_in_shadow(self):
		result = self.load()
		self.assertEqual(result["loaded"], [key(case) for case in LOADED])
		self.assertEqual((result["unchanged"], result["newer"]), ([], []))
		for case in LOADED:
			with self.subTest(case=case):
				rule = frappe.get_doc(RULE, f"{key(case)}-v1")
				self.assertEqual(
					(rule.docstatus, rule.state, rule.mode, rule.company, rule.version),
					(0, "Draft", "Shadow", COMPANY, 1),
				)
				self.assertEqual(
					(rule.rule_trigger, rule.title), ("bank.transaction_submitted", starter.TITLES[case])
				)
				parameters = json.loads(rule.parameters)
				self.assertEqual(parameters["remark"], starter.REMARKS[case])
				self.assertTrue(rule.conditions)
				self.assertEqual(rule.owner, user("manager"))

	def test_the_rules_of_the_classes_of_a_choice_arrive_with_their_model_step_in_shadow(self):
		self.load()
		for case, cross_check in (
			("choice_confirms", True),
			("choice_number", False),
			("choice_internal", False),
			("choice_open", False),
		):
			with self.subTest(case=case):
				rule = frappe.get_doc(RULE, f"{key(case)}-v1")
				self.assertEqual(
					(rule.prompt_template, rule.template_version, rule.answer_as, rule.mode, rule.state),
					("bank.candidate_choice", 1, "candidate", "Shadow", "Draft"),
				)
				parameters = json.loads(rule.parameters)
				self.assertEqual(parameters.get("cross_check") is True, cross_check)
				self.assertEqual(parameters.get("proposal_only") is True, case == "choice_open")

	def test_loading_again_leaves_the_rules_of_the_classes_unchanged(self):
		self.load()
		again = self.load()
		self.assertEqual(again["newer"], [])
		self.assertIn(key("choice_confirms"), again["unchanged"])
		self.assertIn(key("choice_open"), again["unchanged"])

	def test_a_rule_whose_settings_are_missing_is_named_with_the_setting(self):
		missing = {item["key"]: item for item in self.load()["missing"]}
		self.assertEqual(
			sorted(missing),
			sorted(key(case) for case in ("purchase_invoice", "social_security", "net_wages")),
		)
		self.assertEqual(
			missing[key("purchase_invoice")]["settings"],
			"Pattern for purchase invoice numbers in Bankbote's Reconciliation Settings",
		)
		self.assertEqual(
			missing[key("social_security")]["settings"], "Liability Accounts and Payees (social_security)"
		)
		self.assertEqual(missing[key("net_wages")]["title"], "Net wages")
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": key("purchase_invoice")}))

	def test_a_second_load_changes_nothing_and_an_existing_key_is_kept(self):
		with as_user(user("manager")):
			frappe.get_doc(
				helpers.rule_values(
					key("fee"),
					company=COMPANY,
					title="Fees as the bookkeeper set them up",
					rule_trigger="bank.transaction_submitted",
					action="bank.fee",
					parameters="{}",
					conditions=[
						{
							"condition_group": 1,
							"fact": "description",
							"operator": "contains",
							"value": "Entgelt",
						}
					],
				)
			).insert()
		first = self.load()
		self.assertNotIn(key("fee"), first["loaded"])
		self.assertEqual([item["key"] for item in first["newer"]], [key("fee")])
		self.assertEqual(
			frappe.db.get_value(RULE, f"{key('fee')}-v1", "title"), "Fees as the bookkeeper set them up"
		)
		count = frappe.db.count(RULE)
		second = self.load()
		self.assertEqual(
			(second["loaded"], second["unchanged"], [item["key"] for item in second["newer"]]),
			([], [key(case) for case in LOADED if case != "fee"], [key("fee")]),
		)
		self.assertEqual(frappe.db.count(RULE), count)

	def test_a_second_load_names_every_rule_unchanged(self):
		self.load()
		second = self.load()
		self.assertEqual(
			(second["loaded"], second["unchanged"], second["newer"]),
			([], [key(case) for case in LOADED], []),
		)
		self.assertEqual(
			[(item["key"], item["standing"]) for item in second["rules"] if item["key"] == key("fee")],
			[(key("fee"), "unchanged")],
		)

	def changed(self):
		"""The starter rule of fees as a newer version of the app would ship it: another remark."""
		return mock.patch.dict(starter.REMARKS, {"fee": "Bank fee of a newer version, {bank_transaction}"})

	def release(self, name: str) -> None:
		with as_user(user("manager")):
			frappe.get_doc(RULE, name).submit()

	def test_a_changed_starter_rule_is_named_newer_and_the_rule_there_stays_as_it_is(self):
		self.load()
		self.release(f"{key('fee')}-v1")
		before = frappe.get_doc(RULE, f"{key('fee')}-v1").as_dict()
		with self.changed():
			result = self.load()
		self.assertEqual(
			result["newer"],
			[{"key": key("fee"), "title": starter.TITLES["fee"], "version": 1, "draft": None}],
		)
		self.assertNotIn(key("fee"), result["unchanged"])
		after = frappe.get_doc(RULE, f"{key('fee')}-v1").as_dict()
		for field in ("state", "mode", "content_hash", "parameters", "docstatus", "modified"):
			self.assertEqual(after[field], before[field], field)
		self.assertEqual(frappe.db.count(RULE, {"rule_key": key("fee")}), 1)

	def test_the_manager_takes_the_newer_starter_version_as_a_draft_of_the_next_version(self):
		self.load()
		self.release(f"{key('fee')}-v1")
		old_hash = frappe.db.get_value(RULE, f"{key('fee')}-v1", "content_hash")
		with self.changed(), as_user(user("manager")):
			name = create_starter_version(COMPANY, key("fee"))
			again = load_starter_rules(COMPANY)
		self.assertEqual(name, f"{key('fee')}-v2")
		draft = frappe.get_doc(RULE, name)
		self.assertEqual(
			(draft.docstatus, draft.state, draft.mode, draft.version, draft.company, draft.owner),
			(0, "Draft", "Shadow", 2, COMPANY, user("manager")),
		)
		self.assertEqual(
			json.loads(draft.parameters)["remark"], "Bank fee of a newer version, {bank_transaction}"
		)
		self.assertNotEqual(draft.content_hash, old_hash)
		self.assertIn(key("fee"), again["unchanged"])
		self.assertEqual(
			frappe.db.get_value(RULE, f"{key('fee')}-v1", ["state", "content_hash"]), ("Released", old_hash)
		)
		self.release(name)
		self.assertEqual(frappe.db.get_value(RULE, f"{key('fee')}-v1", "state"), "Retired")
		self.assertEqual(frappe.db.get_value(RULE, name, "state"), "Released")

	def test_no_new_version_beside_an_open_draft(self):
		self.load()
		with self.changed():
			result = self.load()
			self.assertEqual(
				result["newer"],
				[{"key": key("fee"), "title": starter.TITLES["fee"], "version": 1, "draft": 1}],
			)
			with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
				create_starter_version(COMPANY, key("fee"))
		self.assertEqual(frappe.db.count(RULE, {"rule_key": key("fee")}), 1)

	def test_no_new_version_of_a_rule_that_is_unchanged_or_no_starter_rule(self):
		self.load()
		for name in (key("fee"), key("purchase_invoice"), "bank.unknown.ext", "test.fee.ext"):
			with self.subTest(key=name), as_user(user("manager")), self.assertRaises(frappe.ValidationError):
				create_starter_version(COMPANY, name)
		self.assertEqual(frappe.db.count(RULE, {"rule_key": key("fee")}), 1)

	def test_only_the_manager_takes_a_newer_starter_version(self):
		self.load()
		self.release(f"{key('fee')}-v1")
		with self.changed():
			for role in ("reviewer", "accounts_manager", "system_manager", "acting"):
				with self.subTest(role=role), as_user(user(role)), self.assertRaises(frappe.PermissionError):
					create_starter_version(COMPANY, key("fee"))
		self.assertEqual(frappe.db.count(RULE, {"rule_key": key("fee")}), 1)

	def test_the_wage_tax_is_not_loaded_where_the_tax_office_is(self):
		result = self.load()
		self.assertEqual(
			result["superseded"],
			[
				{
					"key": key("wage_tax"),
					"by_key": key("tax_office"),
					"kept": False,
					"message": f"Wage tax ({key('wage_tax')}) is not loaded, because Tax office and municipality "
					f"({key('tax_office')}) takes over its rows.",
				}
			],
		)
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": key("wage_tax")}))

	def test_a_released_wage_tax_rule_keeps_working_and_the_loader_says_what_to_do(self):
		name = helpers.make_rule(
			key("wage_tax"),
			release=True,
			company=COMPANY,
			title="Wage tax",
			rule_trigger="bank.transaction_submitted",
			action="bank.liability_payment",
			parameters="{}",
			conditions=[
				{"condition_group": 1, "fact": "direction", "operator": "equals", "value": "withdrawal"}
			],
		).name
		try:
			fields = ["docstatus", "state", "mode", "content_hash"]
			before = frappe.db.get_value(RULE, name, fields)
			(item,) = self.load()["superseded"]
			self.assertTrue(item["kept"])
			self.assertIn(f"retire {key('wage_tax')} before you release {key('tax_office')}", item["message"])
			self.assertEqual(frappe.db.get_value(RULE, name, fields), before)
			self.assertEqual(before[0], 1)
			self.assertTrue(frappe.db.exists(RULE, {"rule_key": key("tax_office"), "docstatus": 0}))
		finally:
			frappe.db.delete("Automation Rule Condition", {"parent": name})
			frappe.db.delete(RULE, {"name": name})

	def test_nothing_is_released(self):
		self.load()
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": ["like", "bank.%.ext"], "docstatus": 1}))

	def test_only_the_manager_loads(self):
		for role in ("accounts_manager", "system_manager", "acting"):
			with self.subTest(role=role), as_user(user(role)), self.assertRaises(frappe.PermissionError):
				load_starter_rules(COMPANY)
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": ["like", "bank.%.ext"]}))

	def test_a_company_without_bank_posting_settings(self):
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			load_starter_rules(helpers.OTHER_COMPANY)

	def test_a_manager_of_another_company_learns_nothing_of_the_starter_rules_of_the_company(self):
		self.load()
		other_company()
		for manager, company in ((MANAGER_OF_OTHER, OTHER_COMPANY), (MANAGER_OF_COMPANY, COMPANY)):
			helpers.make_user(manager, [MANAGER_ROLE, "Accounts User"])
			restrict(manager, company)
		with as_user(MANAGER_OF_OTHER):
			with self.assertRaises(frappe.PermissionError) as foreign:
				load_starter_rules(COMPANY)
			with self.assertRaises(frappe.PermissionError) as missing:
				load_starter_rules("Automatisierungsbote Fehlt GmbH")
		self.assertEqual(str(foreign.exception), str(missing.exception))
		with as_user(MANAGER_OF_COMPANY):
			again = load_starter_rules(COMPANY)
		self.assertEqual(again["loaded"], [])
		self.assertTrue(again["unchanged"])

	def test_the_fees_of_the_payment_service_name_the_fee_expense_account(self):
		self.load()
		parameters = json.loads(frappe.db.get_value(RULE, f"{key('service_fees')}-v1", "parameters"))
		self.assertEqual(
			{name: parameters[name] for name in ("account", "deposits", "withdrawals", "max_amount")},
			{"account": account("Bank fees"), "deposits": True, "withdrawals": True, "max_amount": 100},
		)
		returns = json.loads(frappe.db.get_value(RULE, f"{key('direct_debit_return')}-v1", "parameters"))
		self.assertEqual(set(returns), {"remark"})


class OptionalStarterRulesTest(IntegrationTestCase):
	"""Money of others passed through the payment service is loaded only when the manager chooses it, with an account
	that fits the parameter; the dialog offers it with its warning and the filters of its account."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		make_account("Money of others", "Current Liabilities", "Liability")
		save_settings()

	def setUp(self):
		names = frappe.get_all(RULE, filters={"rule_key": ["like", "bank.%.ext"]}, pluck="name")
		if names:
			frappe.db.delete("Automation Rule Condition", {"parenttype": RULE, "parent": ["in", names]})
			frappe.db.delete(RULE, {"name": ["in", names]})

	def load(self, optional=None) -> dict:
		with as_user(user("manager")):
			return load_starter_rules(COMPANY, optional)

	def test_it_is_not_loaded_unless_chosen(self):
		for optional in (None, "", "{}", {}):
			with self.subTest(optional=optional):
				result = self.load(optional)
				self.assertNotIn(key("third_party_money"), [item["key"] for item in result["rules"]])
				self.assertFalse(frappe.db.exists(RULE, {"rule_key": key("third_party_money")}))

	def test_chosen_with_its_account_it_arrives_as_a_draft_in_shadow(self):
		chosen = json.dumps({"third_party_money": {"account": account("Money of others")}})
		result = self.load(chosen)
		self.assertIn(key("third_party_money"), result["loaded"])
		rule = frappe.get_doc(RULE, f"{key('third_party_money')}-v1")
		self.assertEqual((rule.docstatus, rule.mode, rule.action), (0, "Shadow", "bank.account_posting"))
		self.assertEqual(json.loads(rule.parameters)["account"], account("Money of others"))
		self.assertEqual(
			sorted((row.condition_group, row.fact, row.value) for row in rule.conditions),
			[
				(1, "direction", "deposit"),
				(1, "service_event_code", "T0006"),
				(2, "direction", "withdrawal"),
				(2, "service_event_code", "T1107"),
			],
		)

	def test_a_choice_without_an_account_or_with_one_that_does_not_fit_is_refused(self):
		for optional in (
			{"third_party_money": {}},
			{"third_party_money": {"account": account("Giro")}},
			{"third_party_money": {"account": "No such account"}},
			{"no_such_rule": {}},
			{"third_party_money": "yes"},
			"[1, 2",
		):
			with self.subTest(optional=optional), self.assertRaises(frappe.ValidationError):
				self.load(json.dumps(optional) if isinstance(optional, dict) else optional)
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": ["like", "bank.%.ext"]}))

	def test_the_dialog_offers_the_rule_with_its_warning_and_the_filters_of_its_account(self):
		with as_user(user("manager")):
			(offered,) = optional_starter_rules(COMPANY)
		self.assertEqual(
			(offered["case"], offered["title"]), ("third_party_money", starter.TITLES["third_party_money"])
		)
		self.assertEqual(offered["warning"], starter.WARNINGS["third_party_money"])
		(asked,) = offered["asks"]
		self.assertEqual((asked["key"], asked["doctype"]), ("account", "Account"))
		self.assertIn(["Account", "company", "=", COMPANY], asked["filters"])
		self.assertIn(["Account", "is_group", "=", 0], asked["filters"])
		with as_user(user("accounts_manager")), self.assertRaises(frappe.PermissionError):
			optional_starter_rules(COMPANY)
