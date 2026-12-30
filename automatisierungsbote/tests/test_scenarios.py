"""The scenario suite of the accounting pack: invented but realistic bank rows of one test company, each from the row to the
verdict, the voucher and its undo, through the real engine with the starter rules of the accounting pack.

The rows are submitted as a transport would: the hook schedules the evaluation, and the job runs at once in the
test, through the engine's own enqueue, as the acting user. The rules are the starter rules, loaded and released by
the manager; a test sets the mode it needs (Shadow, Proposal with a person who confirms, or Automatic with the
company's master switch on). The near misses must never be posted automatically and end as a proposal or a
candidate with their reasons. The last scenario takes one rule from Shadow to the hit-rate gate through the real
comparer and sweep. Every amount, number and reference is invented and unique to its scenario, so that no row pairs
with or pays for a row of another one."""

import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import frappe
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	create_journal_entry_bts,
)
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, now_datetime

from automatisierungsbote import decisions, engine, rules
from automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings import (
	load_starter_rules,
)
from automatisierungsbote.core.lifecycle import REVIEWER
from automatisierungsbote.guard import writing
from automatisierungsbote.packs.accounting import site, starter
from automatisierungsbote.records.decisions import read_confirmation
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	BANK,
	COMPANY,
	CUSTOMER,
	CUSTOMER_IBAN,
	DAY,
	EMPLOYEE_IBAN,
	GIRO,
	GIRO_IBAN,
	HOLDING_IBAN,
	ITEM,
	PRICE_LIST,
	SAVINGS,
	SAVINGS_IBAN,
	SERVICE,
	SERVICE_IBAN,
	SUPPLIER,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
	account,
	balance,
	employee,
	exact,
	ledger,
	make_account,
	party_with_iban,
	require_bankbote,
	save_settings,
	set_up_the_company,
	transaction,
	transaction_state,
)
from automatisierungsbote.tests.test_accounting_site import (
	iban as invented_iban,
)

setUpModule, tearDownModule = helpers.site_guard()

DECISION = "Automation Decision"
RULE = "Automation Rule"
SETTINGS = "Automation Company Settings"
INSURER_IBAN = "DE38123456780000000011"
STRANGER_IBAN = "DE65123456780000000010"
OTHER_PARTY_IBAN = "DE80123456780000000031"
NEW_PAYER_IBAN = "DE53123456780000000032"
UNRIGHTED_PAYER_IBAN = "DE26123456780000000033"
BOOKKEEPER = "automatisierungsbote-bookkeeper@example.com"
BANK_REFERENCE_FIELD = "bankbote_paypal_bank_reference_id"
EVALUATE_FROM = add_days(DAY, -60)
START = add_days(DAY, -30)


def liabilities(person: str, wage_tax: str | None = None) -> str:
	return json.dumps(
		{
			"accounts": [
				{"role": "wage_tax", "account": wage_tax or account("Wage tax payable")},
				{"role": "social_security", "account": account("Social security payable")},
				{"role": "net_wages", "account": account("Net wages payable")},
			],
			"payees": [
				{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN]},
				{"roles": ["social_security"], "ibans": [INSURER_IBAN]},
				{"roles": ["net_wages"], "ibans": [EMPLOYEE_IBAN], "party": person},
			],
		}
	)


def scenario_settings(person: str, wage_tax: str | None = None, **changes) -> None:
	"""The Bank Posting Settings of the scenarios: those of the site tests with the start date, a pattern of the
	suppliers' invoice numbers, and the three liabilities of payroll with their payees."""
	save_settings(
		start_date=START,
		purchase_invoice_pattern=r"INV-\d{4}-\d+",
		liabilities=liabilities(person, wage_tax),
		**changes,
	)


def sales_invoice(amount, *, submit: bool = True) -> str:
	document = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": CUSTOMER,
			"posting_date": add_days(DAY, -10),
			"set_posting_time": 1,
			"due_date": add_days(DAY, 20),
			"currency": "EUR",
			"selling_price_list": PRICE_LIST,
			"items": [{"item_code": ITEM, "qty": 1, "rate": amount, "income_account": account("Sales")}],
		}
	).insert()
	if submit:
		document.submit()
	return document.name


def purchase_invoice(amount, number: str) -> str:
	document = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"company": COMPANY,
			"supplier": SUPPLIER,
			"bill_no": number,
			"bill_date": add_days(DAY, -10),
			"posting_date": add_days(DAY, -10),
			"set_posting_time": 1,
			"due_date": add_days(DAY, 20),
			"currency": "EUR",
			"items": [
				{
					"item_code": ITEM,
					"qty": 1,
					"rate": amount,
					"expense_account": account("Administrative Expenses"),
				}
			],
		}
	).insert()
	document.submit()
	return document.name


def post_liability(liability: str, amount, party_type=None, party=None, day=None):
	"""The payroll's Journal Entry that leaves a liability open, by default two days before the rows."""
	document = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"company": COMPANY,
			"posting_date": day or add_days(DAY, -2),
			"accounts": [
				{
					"account": account("Wages"),
					"debit_in_account_currency": amount,
					"cost_center": frappe.db.get_value("Company", COMPANY, "cost_center"),
				},
				{
					"account": liability,
					"credit_in_account_currency": amount,
					"party_type": party_type,
					"party": party,
				},
			],
		}
	).insert()
	document.submit()
	return document


def reasons(decision) -> list[tuple[str, str]]:
	return [(item["code"], item["detail"]) for item in json.loads(decision.reasons)]


def failed_checks(decision) -> set[str]:
	return {detail for code, detail in reasons(decision) if code == "check_failed"}


def preview_codes(decision) -> list[str]:
	preview = json.loads(decision.preview or "{}")
	return [item["code"] for item in preview.get("reasons") or ()]


def insert_wage_tax_rule() -> None:
	"""The starter rule of the wage tax as the loader made it before the rule of the tax office took it over."""
	if frappe.db.exists(RULE, {"rule_key": "bank.wage_tax.ext"}):
		return
	built = starter.BUILDERS["wage_tax"](site.load_settings(COMPANY))
	frappe.get_doc(
		{
			"doctype": RULE,
			"rule_key": "bank.wage_tax.ext",
			"title": starter.TITLES["wage_tax"],
			"company": COMPANY,
			"rule_trigger": starter.TRIGGER,
			"action": built.action,
			"parameters": json.dumps({"remark": starter.REMARKS["wage_tax"]}, sort_keys=True),
			"checks": "",
			"conditions": [
				{
					"condition_group": item.group,
					"fact": item.fact,
					"operator": item.operator,
					"value": item.value,
				}
				for item in built.conditions
			],
		}
	).insert()


class ScenarioTestCase(IntegrationTestCase):
	"""The company, its settings and the starter rules, released, once for all scenarios of a class. The company
	released the rule of the wage tax before the rule of the tax office took it over, so it keeps the wage tax rule,
	and the rule of the tax office stays a draft beside it."""

	@classmethod
	def setUpClass(cls):
		require_bankbote()
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		make_account("Social security payable", "Current Liabilities", "Liability")
		cls.person = employee()
		scenario_settings(cls.person)
		values = {
			"evaluation_enabled": 1,
			"evaluate_from": EVALUATE_FROM,
			"automatic_allowed": 0,
			"acting_user": ACTOR,
		}
		if frappe.db.exists(SETTINGS, COMPANY):
			frappe.db.set_value(SETTINGS, COMPANY, values)
		else:
			frappe.get_doc({"doctype": SETTINGS, "company": COMPANY, **values}).insert(
				ignore_permissions=True
			)
		with as_user(user("manager")):
			insert_wage_tax_rule()
			result = load_starter_rules(COMPANY)
			cls.rules = {}
			for case in (case for case in starter.CASES if case not in starter.OPTIONAL):
				if case == "tax_office":
					continue
				name = frappe.db.get_value(
					RULE, {"rule_key": f"bank.{case}.ext"}, "name", order_by="version desc"
				)
				rule = frappe.get_doc(RULE, name)
				if rule.prompt_template:
					continue
				if rule.docstatus == 0:
					rule.submit()
				cls.rules[case] = rule.name
		assert result["missing"] == [], result["missing"]

	def setUp(self):
		self.scheduled: list[tuple] = []
		for patcher in (
			mock.patch.object(engine, "_enqueue_after_commit", side_effect=self.schedule),
			mock.patch("frappe.enqueue", side_effect=self.run_job),
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		self.use("Shadow")

	def schedule(self, *job) -> None:
		self.scheduled.append(job)

	def run_job(self, method=None, *args, **kwargs):
		"""The queue of the test: the engine's job runs at once; Frappe's and ERPNext's own jobs do not run."""
		if method == engine.JOB:
			engine.evaluate(kwargs["subject_type"], kwargs["subject"], kwargs["generation"])

	def drain(self) -> None:
		"""Runs what the hook and the sweep scheduled for after the commit, through the engine's own enqueue."""
		while self.scheduled:
			engine._enqueue(*self.scheduled.pop(0))

	def use(self, mode: str, *, automatic: bool = False) -> None:
		"""Every starter rule in one mode, and the master switch of the company. The hit-rate gate guards the switch
		to automatic; the last scenario takes that path, and its own tests are elsewhere."""
		with writing():
			for name in self.rules.values():
				frappe.db.set_value(RULE, name, "mode", mode)
		frappe.db.set_value(SETTINGS, COMPANY, "automatic_allowed", int(automatic))

	def row(self, bank_account: str, day, **fields) -> str:
		"""A row the transport submits, evaluated at once."""
		name = transaction(bank_account, day, **fields)
		self.drain()
		return name

	def decided(self, name: str):
		"""The latest decision about a row."""
		(found,) = frappe.get_all(
			DECISION,
			filters={"subject_type": "Bank Transaction", "subject": name},
			pluck="name",
			order_by="generation desc",
			limit=1,
		)
		return frappe.get_doc(DECISION, found)

	def assert_executed(self, name: str, case: str, doctype: str = "Journal Entry"):
		decision = self.decided(name)
		self.assertEqual(
			(decision.outcome, decision.mode, decision.executed, decision.rule_key),
			("Certain", "Automatic", 1, f"bank.{case}.ext"),
			reasons(decision),
		)
		self.assertEqual(decision.result_type, doctype)
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		self.assertEqual(frappe.db.get_value(doctype, decision.result_document, "owner"), ACTOR)
		return decision

	def confirm(self, name: str, case: str):
		decision = self.decided(name)
		self.assertEqual(
			(decision.outcome, decision.mode, decision.executed, decision.rule_key),
			("Proposal", "Proposal", 0, f"bank.{case}.ext"),
			reasons(decision),
		)
		self.assertIn(decision.name, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])
		self.assertEqual(transaction_state(name)[0], "Unreconciled")
		with as_user(user("manager")):
			decisions.confirm(decision.name)
		decision.reload()
		self.assertEqual((decision.executed, decision.review), (1, "Confirmed"))
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		return decision

	def undo(self, decision, amount) -> None:
		with as_user(user("manager")):
			decisions.undo(decision.name, "Booked by hand instead")
		self.assertEqual(frappe.db.get_value(decision.result_type, decision.result_document, "docstatus"), 2)
		self.assertEqual(transaction_state(decision.subject), ("Unreconciled", Decimal(str(amount))))

	def assert_not_booked(self, name: str, *, checks: set[str] = frozenset(), codes: set[str] = frozenset()):
		"""A near miss: a proposal or a candidate, nothing executed, the row untouched, with the reasons named."""
		decision = self.decided(name)
		self.assertIn(decision.outcome, ("Proposal", "Candidate"), reasons(decision))
		self.assertEqual((decision.executed, decision.result_document), (0, None))
		self.assertEqual(transaction_state(name)[0], "Unreconciled")
		self.assertLessEqual(set(checks), failed_checks(decision), reasons(decision))
		self.assertLessEqual(
			set(codes), set(preview_codes(decision)) | {code for code, _ in reasons(decision)}
		)
		return decision


class PositiveScenarioTest(ScenarioTestCase):
	def test_a_transfer_between_own_accounts_with_its_legs_on_two_days(self):
		self.use("Automatic", automatic=True)
		transit = account("Money in transit")
		before = balance(transit)
		out = self.row(
			GIRO, DAY, withdrawal=1234, bank_party_iban=SAVINGS_IBAN, description="Umbuchung Tagesgeld"
		)
		first = self.assert_executed(out, "transfer")
		self.assertEqual(balance(transit) - before, Decimal(1234))
		back = self.row(
			SAVINGS,
			add_days(DAY, 2),
			deposit=1234,
			bank_party_iban=GIRO_IBAN,
			description="Umbuchung von Giro",
		)
		second = self.assert_executed(back, "transfer")
		self.assertEqual(balance(transit), before)
		self.assertEqual(
			ledger("Journal Entry", second.result_document),
			[
				(transit, Decimal(0), Decimal(1234), None, getdate(add_days(DAY, 2))),
				(account("Savings"), Decimal(1234), Decimal(0), None, getdate(add_days(DAY, 2))),
			],
		)
		self.undo(first, 1234)
		self.undo(second, 1234)
		self.assertEqual(balance(transit), before)

	def test_a_payment_service_transfer_paired_by_the_line_of_its_description(self):
		self.use("Proposal")
		transit = account("Money in transit")
		before = balance(transit)
		record = self.row(
			SERVICE,
			DAY,
			withdrawal=245,
			transaction_type="T0400",
			description="Withdrawal to the bank\nBank reference: 3PL77QX",
		)
		bank = self.row(
			GIRO, add_days(DAY, 1), deposit=245, bank_party_iban=SERVICE_IBAN, description="Transfer 3PL77QX"
		)
		first = self.confirm(record, "service_transfer")
		second = self.confirm(bank, "service_transfer_bank")
		self.assertEqual(json.loads(second.preview)["voucher"]["mirror"], record)
		self.assertEqual(balance(transit), before)
		self.undo(second, 245)
		self.undo(first, 245)

	def test_a_sales_invoice_paid_exactly_and_confirmed(self):
		self.use("Proposal")
		invoice = sales_invoice(1428)
		name = self.row(
			GIRO, DAY, deposit=1428, bank_party_iban=CUSTOMER_IBAN, description=f"Zahlung {invoice}"
		)
		decision = self.confirm(name, "customer_payment")
		self.assertEqual(decision.result_type, "Payment Entry")
		self.assertEqual(
			exact(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")), Decimal(0)
		)
		self.undo(decision, 1428)
		self.assertEqual(
			exact(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")), Decimal(1428)
		)

	def test_a_purchase_invoice_paid_exactly_by_the_suppliers_number(self):
		self.use("Automatic", automatic=True)
		invoice = purchase_invoice(357, "INV-2026-0815")
		name = self.row(
			GIRO, DAY, withdrawal=357, bank_party_iban=SUPPLIER_IBAN, description="Rechnung INV-2026-0815"
		)
		decision = self.assert_executed(name, "supplier_payment", "Payment Entry")
		entry = frappe.get_doc("Payment Entry", decision.result_document)
		self.assertEqual(
			(entry.payment_type, entry.party, entry.references[0].reference_name), ("Pay", SUPPLIER, invoice)
		)
		self.undo(decision, 357)
		self.assertEqual(
			exact(frappe.db.get_value("Purchase Invoice", invoice, "outstanding_amount")), Decimal(357)
		)

	def test_a_bank_fee(self):
		self.use("Automatic", automatic=True)
		name = self.row(GIRO, DAY, withdrawal=9.9, description="Kontoführungsentgelt 11/2026")
		decision = self.assert_executed(name, "fee")
		self.assertEqual(
			ledger("Journal Entry", decision.result_document),
			[
				(account("Bank fees"), Decimal("9.9"), Decimal(0), None, DAY),
				(account("Giro"), Decimal(0), Decimal("9.9"), None, DAY),
			],
		)
		self.undo(decision, "9.9")

	def test_interest_stays_a_proposal_in_automatic_mode(self):
		self.use("Automatic", automatic=True)
		name = self.row(GIRO, DAY, deposit=3.21, bank_party_name=BANK, description="Habenzinsen 3. Quartal")
		decision = self.assert_not_booked(name, checks={"bank.automatic_allowed"}, codes={"interest"})
		self.assertEqual(
			(decision.outcome, decision.mode, decision.rule_key),
			("Proposal", "Proposal", "bank.interest.ext"),
		)
		self.assertEqual(failed_checks(decision), {"bank.automatic_allowed"})

	def test_wage_tax_and_social_security_against_their_posted_liabilities(self):
		self.use("Automatic", automatic=True)
		for case, liability, iban, amount in (
			("wage_tax", account("Wage tax payable"), TAX_OFFICE_IBAN, 512.34),
			("social_security", account("Social security payable"), INSURER_IBAN, 843.21),
		):
			with self.subTest(case=case):
				before = balance(liability)
				post_liability(liability, amount)
				name = self.row(
					GIRO, DAY, withdrawal=amount, bank_party_iban=iban, description="Lohnsteuer und Beiträge"
				)
				decision = self.assert_executed(name, case)
				self.assertEqual(balance(liability), before)
				self.undo(decision, amount)
				self.assertEqual(balance(liability) - before, -Decimal(str(amount)))

	def test_wage_tax_against_a_liability_account_of_type_tax(self):
		"""The wage tax liability typed Tax, as a company may type it: from the settings through the starter rule to
		the voucher and its undo."""
		self.use("Automatic", automatic=True)
		liability = account("Wage and church tax payable")
		scenario_settings(self.person, wage_tax=liability)
		try:
			before = balance(liability)
			post_liability(liability, 733.45)
			name = self.row(
				GIRO,
				DAY,
				withdrawal=733.45,
				bank_party_iban=TAX_OFFICE_IBAN,
				description="Lohnsteuer Kirchensteuer",
			)
			decision = self.assert_executed(name, "wage_tax")
			self.assertEqual(
				ledger("Journal Entry", decision.result_document),
				[
					(account("Giro"), Decimal(0), Decimal("733.45"), None, DAY),
					(liability, Decimal("733.45"), Decimal(0), None, DAY),
				],
			)
			lines = json.loads(decision.preview)["voucher"]["lines"]
			self.assertEqual([line["account_type"] for line in lines], ["Tax", "Bank"])
			self.assertEqual(balance(liability), before)
			self.undo(decision, "733.45")
			self.assertEqual(balance(liability) - before, -Decimal("733.45"))
		finally:
			scenario_settings(self.person)

	def test_net_wages_with_the_employee_as_party(self):
		self.use("Automatic", automatic=True)
		wages = account("Net wages payable")
		post_liability(wages, 2345.67, "Employee", self.person)
		name = self.row(GIRO, DAY, withdrawal=2345.67, bank_party_iban=EMPLOYEE_IBAN, description="Gehalt")
		decision = self.assert_executed(name, "net_wages")
		self.assertIn(
			(wages, Decimal("2345.67"), Decimal(0), self.person, DAY),
			ledger("Journal Entry", decision.result_document),
		)
		self.undo(decision, "2345.67")

	def test_a_liability_payment_undone_is_paid_again_when_its_row_is_evaluated_again(self):
		"""Wage tax, social security and net wages with the employee as party, with ERPNext's immutable ledger on and
		off: after the undo, the row evaluated again finds its liability open and is posted again, because the
		cancelled payment and its reversal, which the immutable ledger posts on the day of the undo, count for
		nothing. The liabilities lie in a month of their own and are cancelled at the end of each case, so that no
		other liability adds to them in their period."""
		self.use("Automatic", automatic=True)
		before = frappe.db.get_single_value("Accounts Settings", "enable_immutable_ledger")
		self.addCleanup(frappe.db.set_single_value, "Accounts Settings", "enable_immutable_ledger", before)
		cases = (
			("wage_tax", account("Wage tax payable"), TAX_OFFICE_IBAN, None, None),
			("social_security", account("Social security payable"), INSURER_IBAN, None, None),
			("net_wages", account("Net wages payable"), EMPLOYEE_IBAN, "Employee", self.person),
		)
		amounts = iter(("611.13", "622.24", "633.35", "644.46", "655.57", "666.68"))
		for immutable in (1, 0):
			for case, liability, iban, party_type, party in cases:
				with self.subTest(case=case, immutable_ledger=immutable):
					frappe.db.set_single_value("Accounts Settings", "enable_immutable_ledger", immutable)
					amount = next(amounts)
					payroll = post_liability(
						liability, float(amount), party_type, party, day=add_days(DAY, -40)
					)
					name = self.row(
						GIRO, DAY, withdrawal=float(amount), bank_party_iban=iban, description="Lohn"
					)
					self.undo(self.assert_executed(name, case), amount)
					with as_user(user("manager")):
						engine.reevaluate("Bank Transaction", name)
					self.drain()
					again = self.assert_executed(name, case)
					self.assertEqual(again.generation, 2)
					self.assertIn(
						(liability, Decimal(amount), Decimal(0), party, DAY),
						ledger("Journal Entry", again.result_document),
					)
					self.undo(again, amount)
					payroll.cancel()


class NearMissScenarioTest(ScenarioTestCase):
	"""In the mode Automatic with the master switch on, each of these rows must reach a person."""

	def setUp(self):
		super().setUp()
		self.use("Automatic", automatic=True)

	def test_two_invoices_named(self):
		first, second = sales_invoice(611), sales_invoice(612)
		name = self.row(
			GIRO, DAY, deposit=611, bank_party_iban=CUSTOMER_IBAN, description=f"{first} {second}"
		)
		self.assert_not_booked(name, checks={"bank.decision_certain"}, codes={"partial_payment"})

	def test_a_partial_payment_by_a_payer_outside_the_master_data(self):
		invoice = sales_invoice(633)
		name = self.row(
			GIRO, DAY, deposit=300, bank_party_iban=STRANGER_IBAN, description=f"Teilzahlung {invoice}"
		)
		self.assert_not_booked(name, checks={"bank.decision_certain"}, codes={"partial_payment"})

	def test_an_overpayment(self):
		invoice = sales_invoice(644)
		name = self.row(
			GIRO, DAY, deposit=700, bank_party_iban=CUSTOMER_IBAN, description=f"Zahlung {invoice}"
		)
		self.assert_not_booked(name, checks={"bank.decision_certain"}, codes={"overpayment"})

	def test_an_iban_unknown_to_the_party_and_no_iban_at_all(self):
		invoice = sales_invoice(655)
		name = self.row(
			GIRO, DAY, deposit=655, bank_party_iban=STRANGER_IBAN, description=f"Zahlung {invoice}"
		)
		decision = self.assert_not_booked(
			name, checks={"bank.counterparty_of_party"}, codes={"counterparty_iban_not_of_party"}
		)
		self.assertEqual(failed_checks(decision), {"bank.counterparty_of_party"})
		invoice = sales_invoice(656)
		name = self.row(GIRO, DAY, deposit=656, description=f"Zahlung {invoice}")
		decision = self.assert_not_booked(name, codes={"facts_unknown"})
		self.assertEqual(decision.outcome, "Candidate", reasons(decision))

	def test_a_counterparty_on_the_stop_list(self):
		scenario_settings(
			self.person,
			stopped_counterparties=[
				{"iban": HOLDING_IBAN, "reason": "Intercompany"},
				{"iban": SUPPLIER_IBAN, "reason": "Other"},
			],
		)
		self.addCleanup(scenario_settings, self.person)
		purchase_invoice(666, "INV-2026-0666")
		name = self.row(GIRO, DAY, withdrawal=666, bank_party_iban=SUPPLIER_IBAN, description="INV-2026-0666")
		decision = self.assert_not_booked(name, checks={"bank.stop_list"})
		self.assertEqual(failed_checks(decision), {"bank.stop_list"})

	def test_a_payout_that_differs_from_the_posted_net_wages(self):
		"""Proposed against the nearest liability with the difference, never posted without a person."""
		wages = account("Net wages payable")
		post_liability(wages, 4444.44, "Employee", self.person)
		name = self.row(GIRO, DAY, withdrawal=4400, bank_party_iban=EMPLOYEE_IBAN, description="Gehalt")
		decision = self.assert_not_booked(
			name, checks={"bank.automatic_allowed"}, codes={"nearest_liability"}
		)
		self.assertEqual(
			(decision.rule_key, failed_checks(decision)), ("bank.net_wages.ext", {"bank.automatic_allowed"})
		)
		lines = json.loads(decision.preview)["voucher"]["lines"]
		self.assertEqual(
			[(line["account"], line["party"]) for line in lines],
			[(wages, self.person), (account("Giro"), None)],
		)

	def test_a_reimbursement_to_an_employee_is_no_salary(self):
		name = self.row(
			GIRO, DAY, withdrawal=87.3, bank_party_iban=EMPLOYEE_IBAN, description="Erstattung Auslagen"
		)
		decision = self.decided(name)
		self.assertEqual((decision.outcome, decision.executed), ("None", 0), reasons(decision))
		self.assertFalse(decision.rule_key)

	def test_an_amount_above_the_cap(self):
		post_liability(account("Wage tax payable"), 6177)
		name = self.row(GIRO, DAY, withdrawal=6177, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer")
		decision = self.assert_not_booked(name, checks={"bank.amount_cap"})
		self.assertEqual(failed_checks(decision), {"bank.amount_cap"})

	def test_in_shadow_an_amount_above_the_cap_is_measured_and_not_posted(self):
		"""The cap decides whether a person confirms, not whether the voucher is right."""
		self.use("Shadow")
		name = self.row(
			GIRO, DAY, withdrawal=7001, bank_party_iban=SAVINGS_IBAN, description="Umbuchung Festgeld"
		)
		decision = self.decided(name)
		self.assertEqual(
			(decision.outcome, decision.mode, decision.executed), ("Certain", "Shadow", 0), reasons(decision)
		)
		self.assertIn(("confirmation_needed", "bank.amount_cap"), reasons(decision))
		self.assertEqual(transaction_state(name)[0], "Unreconciled")

	def test_a_row_before_the_start_date(self):
		name = self.row(GIRO, add_days(START, -10), withdrawal=6.88, description="Kontoführungsentgelt")
		decision = self.assert_not_booked(name, checks={"bank.start_date"})
		self.assertEqual(failed_checks(decision), {"bank.start_date"})

	def test_a_row_in_a_closed_period(self):
		frappe.db.set_value("Company", COMPANY, "accounts_frozen_till_date", add_days(DAY, -20))
		self.addCleanup(frappe.db.set_value, "Company", COMPANY, "accounts_frozen_till_date", None)
		name = self.row(GIRO, add_days(DAY, -25), withdrawal=6.99, description="Kontoführungsentgelt")
		decision = self.assert_not_booked(name, checks={"bank.period_open"})
		self.assertEqual(failed_checks(decision), {"bank.period_open"})

	def test_a_row_a_person_has_reconciled_already(self):
		name = transaction(GIRO, DAY, withdrawal=7.11, description="Kontoführungsentgelt")
		create_journal_entry_bts(
			name,
			reference_number=name,
			reference_date=DAY,
			posting_date=DAY,
			entry_type="Bank Entry",
			second_account=account("Bank fees"),
		)
		self.drain()
		decision = self.decided(name)
		self.assertEqual((decision.outcome, decision.executed), ("Proposal", 0))
		self.assertLessEqual({"bank.not_allocated", "bank.not_reconciled_elsewhere"}, failed_checks(decision))

	def test_two_rules_matching(self):
		name = self.row(
			GIRO, DAY, withdrawal=777, bank_party_iban=SAVINGS_IBAN, description="Entgelt Umbuchung"
		)
		self.assert_not_booked(name, codes={"several_rules_match"})

	def test_a_second_mirror_of_a_transfer(self):
		for day in (add_days(DAY, 1), add_days(DAY, 2)):
			transaction(SAVINGS, day, deposit=888, bank_party_iban=GIRO_IBAN, description="Umbuchung")
		self.scheduled.clear()
		name = self.row(GIRO, DAY, withdrawal=888, bank_party_iban=SAVINGS_IBAN, description="Umbuchung")
		self.assert_not_booked(name, checks={"bank.decision_certain"}, codes={"several_mirrors"})

	def test_a_row_in_another_currency_than_its_account(self):
		"""ERPNext refuses such a row; where a site took it, the pack would not post it."""
		try:
			name = transaction(GIRO, DAY, withdrawal=99, currency="USD", description="Kontoführungsentgelt")
		except frappe.ValidationError:
			return
		self.drain()
		self.assert_not_booked(name, checks={"bank.account_currency"})


class PartiesOfOtherRulesScenarioTest(ScenarioTestCase):
	"""The tax office and the social security fund recorded as suppliers with a Bank Account, as a company may record
	them for their notices: their rows are still taken by the rules of the wage tax and of social security alone and
	posted in the mode Automatic, because the rules of a party leave the payees of the settings to them. A returned
	direct debit from the account of a supplier still matches the rule of the returns and that of the supplier, and
	stays with a person. Each scenario is rolled back after it, so that the suppliers stay out of the others."""

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("parties_of_other_rules")
		self.addCleanup(frappe.db.rollback, save_point="parties_of_other_rules")
		self.use("Automatic", automatic=True)

	def test_wage_tax_and_social_security_of_payees_recorded_as_suppliers(self):
		party_with_iban("Supplier", "Example Tax Office", TAX_OFFICE_IBAN)
		party_with_iban("Supplier", "Example Fund", INSURER_IBAN)
		for case, liability, iban, amount in (
			("wage_tax", account("Wage tax payable"), TAX_OFFICE_IBAN, 523.41),
			("social_security", account("Social security payable"), INSURER_IBAN, 832.12),
		):
			with self.subTest(case=case):
				post_liability(liability, amount)
				name = self.row(GIRO, DAY, withdrawal=amount, bank_party_iban=iban, description="Beiträge")
				decision = self.assert_executed(name, case)
				self.assertIn('"counterparty_known_as":"liability_payee"', decision.facts.replace(" ", ""))
				self.assertIn('"counterparty_party_type":"Supplier"', decision.facts.replace(" ", ""))

	def test_a_returned_direct_debit_from_the_account_of_a_supplier_stays_with_a_person(self):
		name = self.row(
			GIRO,
			DAY,
			withdrawal=47.63,
			bank_party_iban=SUPPLIER_IBAN,
			transaction_type="Retoure",
			description="SEPA-Lastschrift Retoure EREF+L-2027-0099 OAMT+44,63 COAM+3,00",
		)
		self.assert_not_booked(name, codes={"several_rules_match"})


class HistoryScenarioTest(ScenarioTestCase):
	"""The proposal from history through the engine: a counterparty no other rule takes, booked by hand twice to the
	same account, is proposed the same posting for its next row, which a person confirms and makes a rule from; a
	counterparty without earlier bookings ends with no rule applying, says why, and waits for nobody. Each scenario is
	rolled back after it."""

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("history")
		self.addCleanup(frappe.db.rollback, save_point="history")
		self.use("Proposal")
		self.office = make_account("Office supplies", "Indirect Expenses", "Expense", "Expense Account")

	def test_a_proposal_from_history_confirmed_and_made_a_rule(self):
		counterparty = invented_iban(6201)
		for days in (40, 20):
			earlier = transaction(GIRO, add_days(DAY, -days), withdrawal=31.5, bank_party_iban=counterparty)
			create_journal_entry_bts(
				earlier,
				reference_number=earlier,
				reference_date=add_days(DAY, -days),
				posting_date=add_days(DAY, -days),
				entry_type="Bank Entry",
				second_account=self.office,
			)
		self.scheduled.clear()
		name = self.row(GIRO, DAY, withdrawal=33.25, bank_party_iban=counterparty, description="Stationery")
		decision = self.decided(name)
		self.assertEqual(
			(decision.outcome, decision.rule_key), ("Proposal", "bank.history.ext"), reasons(decision)
		)
		self.assertIn("history_unanimous", preview_codes(decision))
		self.assertIn(decision.name, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])
		with as_user(user("manager")):
			self.assertTrue(decisions.presentation(decision.name)["rule_from_decision"])
			decisions.confirm(decision.name)
		# The suggestion reads the voucher a person posted, which only a reader of Journal Entries may.
		frappe.get_doc("User", user("manager")).add_roles("Accounts User")
		with as_user(user("manager")):
			draft = decisions.rule_draft(decision.name)
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		self.assertEqual(draft["fields"]["action"], "bank.account_posting")
		self.assertIn(self.office, json.dumps(draft["fields"].get("parameters") or ""))

	def test_a_counterparty_without_history_ends_as_before_and_says_why(self):
		name = self.row(
			GIRO, DAY, withdrawal=12.75, bank_party_iban=invented_iban(6202), description="Something new"
		)
		decision = self.decided(name)
		self.assertEqual(decision.outcome, "None", reasons(decision))
		self.assertFalse(decision.rule_key)
		self.assertFalse(decision.preview)
		codes = [code for code, _detail in reasons(decision)]
		self.assertEqual(codes[-2:], ["fallback_declined", "history_too_short"])
		self.assertNotIn(decision.name, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])
		with as_user(user("manager")):
			view = decisions.presentation(decision.name)
		self.assertIn("Only 0 earlier rows", " ".join(item["text"] for item in view["happened"]))


class PartialPaymentScenarioTest(ScenarioTestCase):
	"""A customer of the master data who pays one named invoice in part, also short by one cent: the invoice keeps the
	rest open, and the payment is posted in the mode Automatic, as its payment terms offer no cash discount."""

	def setUp(self):
		super().setUp()
		self.use("Automatic", automatic=True)

	def test_one_named_invoice_paid_in_part(self):
		for amount, paid, rest in ((622, 621.99, "0.01"), (634, 300, "334")):
			with self.subTest(paid=paid):
				invoice = sales_invoice(amount)
				name = self.row(
					GIRO,
					DAY,
					deposit=paid,
					bank_party_iban=CUSTOMER_IBAN,
					description=f"Teilzahlung {invoice}",
				)
				decision = self.assert_executed(name, "customer_payment", "Payment Entry")
				self.assertIn("partial_payment_named", preview_codes(decision))
				self.assertEqual(
					exact(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")), Decimal(rest)
				)


class ConfirmDespiteScenarioTest(ScenarioTestCase):
	"""In the mode Automatic with the master switch on: a person confirms a proposal despite every check that bars only
	automation, and the decision records which; the checks that protect the books refuse also the person. A payer
	the books do not know for the party is a warning, one recorded for another party a refusal, and the person may
	remember the payer's IBAN for the party with the confirmation."""

	def setUp(self):
		super().setUp()
		self.use("Automatic", automatic=True)
		helpers.make_user(BOOKKEEPER, [REVIEWER, "Accounts User"])

	def confirm_despite(self, name: str, checks: set[str], who: str | None = None, **remedies):
		decision = self.decided(name)
		self.assertEqual(
			(decision.outcome, decision.mode, decision.executed),
			("Proposal", "Proposal", 0),
			reasons(decision),
		)
		self.assertEqual(failed_checks(decision), checks)
		with as_user(who or user("reviewer")):
			shown = decisions.confirmation(decision.name)
			self.assertEqual({item["name"] for item in shown["despite"]}, checks)
			self.assertEqual(shown["refused"], [])
			self.assertTrue(all(item["title"] and item["text"] for item in shown["despite"]))
			decisions.confirm(decision.name, json.dumps(remedies) if remedies else None)
		decision.reload()
		self.assertEqual((decision.executed, decision.review), (1, "Confirmed"))
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		record = read_confirmation(decision.review_reason)
		self.assertEqual({item["check"] for item in record["despite"]}, checks)
		self.assertTrue(all(item["text"] for item in record["despite"]))
		self.assertTrue(decisions.verify(decision.name)["valid"])
		return decision, record

	def assert_refused(self, name: str, check: str, who: str | None = None) -> None:
		decision = self.decided(name)
		self.assertIn(check, failed_checks(decision), reasons(decision))
		with as_user(who or user("reviewer")):
			shown = decisions.confirmation(decision.name)
			self.assertIn(check, {item["name"] for item in shown["refused"]})
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(decision.name)
		decision.reload()
		self.assertEqual(
			(decision.executed, decision.review or None, decision.result_document), (0, None, None)
		)
		self.assertEqual(transaction_state(name)[0], "Unreconciled")

	def test_an_amount_above_the_cap(self):
		post_liability(account("Wage tax payable"), 6178)
		name = self.row(GIRO, DAY, withdrawal=6178, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer")
		_decision, record = self.confirm_despite(name, {"bank.amount_cap"})
		self.assertEqual(record["despite"][0]["code"], "amount_above_cap")

	def test_no_cap_set(self):
		scenario_settings(self.person, max_automatic_amount=None)
		self.addCleanup(scenario_settings, self.person)
		name = self.row(GIRO, DAY, withdrawal=9.12, description="Kontoführungsentgelt 10/2026")
		_decision, record = self.confirm_despite(name, {"bank.amount_cap"})
		self.assertEqual(record["despite"][0]["code"], "amount_cap_not_set")

	def test_a_row_before_the_start_date(self):
		name = self.row(GIRO, add_days(START, -11), withdrawal=6.87, description="Kontoführungsentgelt")
		self.confirm_despite(name, {"bank.start_date"})

	def test_a_counterparty_on_the_stop_list(self):
		scenario_settings(self.person, stopped_counterparties=[{"iban": SUPPLIER_IBAN, "reason": "Other"}])
		self.addCleanup(scenario_settings, self.person)
		purchase_invoice(667, "INV-2026-0667")
		name = self.row(GIRO, DAY, withdrawal=667, bank_party_iban=SUPPLIER_IBAN, description="INV-2026-0667")
		self.confirm_despite(name, {"bank.stop_list"})

	def test_interest(self):
		name = self.row(GIRO, DAY, deposit=3.33, bank_party_name=BANK, description="Habenzinsen 4. Quartal")
		self.confirm_despite(name, {"bank.automatic_allowed"})

	def test_a_payer_the_books_do_not_know_for_the_party(self):
		for amount, iban in ((658, STRANGER_IBAN),):
			with self.subTest(iban=iban):
				invoice = sales_invoice(amount)
				fields = {"bank_party_iban": iban} if iban else {}
				name = self.row(GIRO, DAY, deposit=amount, description=f"Zahlung {invoice}", **fields)
				self.assertIn("counterparty_iban_of_no_other_party", self.check_codes(name))
				decision, _record = self.confirm_despite(name, {"bank.counterparty_of_party"})
				self.assertEqual(decision.result_type, "Payment Entry")

	def test_the_checks_that_protect_the_books_refuse_a_person(self):
		frappe.db.set_value("Company", COMPANY, "accounts_frozen_till_date", add_days(DAY, -20))
		self.addCleanup(frappe.db.set_value, "Company", COMPANY, "accounts_frozen_till_date", None)
		name = self.row(GIRO, add_days(DAY, -26), withdrawal=6.98, description="Kontoführungsentgelt")
		self.assert_refused(name, "bank.period_open")

	def test_a_payer_recorded_for_another_party_is_refused(self):
		frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "Other party",
				"bank": BANK,
				"party_type": "Supplier",
				"party": SUPPLIER,
				"iban": OTHER_PARTY_IBAN,
			}
		).insert(ignore_permissions=True)
		invoice = sales_invoice(659)
		name = self.row(
			GIRO, DAY, deposit=659, bank_party_iban=OTHER_PARTY_IBAN, description=f"Zahlung {invoice}"
		)
		decision = self.decided(name)
		self.assertEqual(decision.rule_key, "bank.supplier_payment.ext", reasons(decision))
		self.assertIn("payment_on_account", preview_codes(decision))
		self.assert_refused(name, "bank.decision_certain", BOOKKEEPER)

	def test_remembering_the_payers_iban_for_the_party(self):
		invoice = sales_invoice(661)
		name = self.row(
			GIRO, DAY, deposit=661, bank_party_iban=NEW_PAYER_IBAN, description=f"Zahlung {invoice}"
		)
		with as_user(BOOKKEEPER):
			(offered,) = decisions.confirmation(self.decided(name).name)["remedies"]
		self.assertEqual((offered["check"], offered["disabled"]), ("bank.counterparty_of_party", None))
		self.assertIn(CUSTOMER, offered["label"])
		self.assertEqual([field["fieldname"] for field in offered["fields"]], ["bank"])
		_decision, record = self.confirm_despite(
			name, {"bank.counterparty_of_party"}, BOOKKEEPER, **{"bank.counterparty_of_party": {"bank": BANK}}
		)
		((remedied),) = record["remedied"]
		self.assertEqual(
			(remedied["check"], remedied["doctype"]), ("bank.counterparty_of_party", "Bank Account")
		)
		account_values = frappe.db.get_value(
			"Bank Account", remedied["name"], ["party_type", "party", "iban", "bank", "owner"], as_dict=True
		)
		self.assertEqual(
			tuple(account_values.values()), ("Customer", CUSTOMER, NEW_PAYER_IBAN, BANK, BOOKKEEPER)
		)
		invoice = sales_invoice(662)
		name = self.row(
			GIRO, DAY, deposit=662, bank_party_iban=NEW_PAYER_IBAN, description=f"Zahlung {invoice}"
		)
		self.assert_executed(name, "customer_payment", "Payment Entry")

	def test_without_the_right_to_create_bank_accounts_nothing_is_remembered(self):
		invoice = sales_invoice(663)
		name = self.row(
			GIRO, DAY, deposit=663, bank_party_iban=UNRIGHTED_PAYER_IBAN, description=f"Zahlung {invoice}"
		)
		decision = self.decided(name)
		with as_user(user("reviewer")):
			(offered,) = decisions.confirmation(decision.name)["remedies"]
			self.assertIn("Accounts User", offered["disabled"])
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(decision.name, json.dumps({"bank.counterparty_of_party": {"bank": BANK}}))
		self.assertFalse(frappe.db.exists("Bank Account", {"iban": UNRIGHTED_PAYER_IBAN}))
		decision.reload()
		self.assertEqual(decision.executed, 0)
		self.assertEqual(transaction_state(name)[0], "Unreconciled")

	def test_a_booking_that_fails_takes_the_remembered_iban_back(self):
		invoice = sales_invoice(664)
		name = self.row(
			GIRO, DAY, deposit=664, bank_party_iban=UNRIGHTED_PAYER_IBAN, description=f"Zahlung {invoice}"
		)
		decision = self.decided(name)
		with (
			mock.patch.object(site, "_book", side_effect=site.Refused("the test refuses")),
			as_user(BOOKKEEPER),
			self.assertRaises(site.Refused),
		):
			decisions.confirm(decision.name, json.dumps({"bank.counterparty_of_party": {"bank": BANK}}))
		self.assertFalse(frappe.db.exists("Bank Account", {"iban": UNRIGHTED_PAYER_IBAN}))
		decision.reload()
		self.assertEqual((decision.executed, decision.review or None), (0, None))
		self.assertEqual(transaction_state(name)[0], "Unreconciled")

	def test_a_remedy_that_is_not_offered_is_refused(self):
		name = self.row(GIRO, DAY, deposit=3.44, bank_party_name=BANK, description="Habenzinsen 1. Quartal")
		with as_user(BOOKKEEPER), self.assertRaises(frappe.ValidationError):
			decisions.confirm(
				self.decided(name).name, json.dumps({"bank.counterparty_of_party": {"bank": BANK}})
			)
		with as_user(BOOKKEEPER), self.assertRaises(frappe.ValidationError):
			decisions.confirm(self.decided(name).name, "[1]")
		self.assertEqual(self.decided(name).executed, 0)

	def check_codes(self, name: str) -> set[str]:
		decision = self.decided(name)
		return {row.reason_code for row in decision.checks}


class StructuredFieldScenarioTest(ScenarioTestCase):
	"""A payment service transfer paired by the transport's structured field of the bank reference. The field is a
	Custom Field of the transport; where the site does not have it, the test makes it before anything else and
	removes it after rolling everything else back, because changing a table commits. That sync of the table drops the
	indexes the app made on Bank Transaction, so they are made again at the end."""

	FIELD = f"Bank Transaction-{BANK_REFERENCE_FIELD}"

	@classmethod
	def setUpClass(cls):
		from frappe.custom.doctype.custom_field.custom_field import create_custom_field

		require_bankbote()
		frappe.db.rollback()
		cls.made_field = not frappe.db.exists("Custom Field", cls.FIELD)
		if cls.made_field:
			create_custom_field(
				"Bank Transaction",
				{
					"fieldname": BANK_REFERENCE_FIELD,
					"fieldtype": "Data",
					"label": "Bank reference of the service",
				},
			)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the field is made before the data of the test
		super().setUpClass()

	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback()
		if cls.made_field:
			feed = {"comment_type": "Deleted", "subject": f"Custom Field {cls.FIELD}"}
			earlier = set(frappe.get_all("Comment", feed, pluck="name"))
			frappe.delete_doc(
				"Custom Field", cls.FIELD, force=True, ignore_permissions=True, delete_permanently=True
			)
			for comment in set(frappe.get_all("Comment", feed, pluck="name")) - earlier:
				frappe.db.delete("Comment", comment)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the field is removed after the data is rolled back
			frappe.clear_cache(doctype="Bank Transaction")
			site.make_indexes()
		super().tearDownClass()

	def test_a_payment_service_transfer_paired_by_the_structured_field(self):
		self.use("Automatic", automatic=True)
		transit = account("Money in transit")
		before = balance(transit)
		record = self.row(
			SERVICE,
			DAY,
			withdrawal=275,
			transaction_type="T0400",
			description="Withdrawal to the bank",
			**{BANK_REFERENCE_FIELD: "9QZ81KD"},
		)
		bank = self.row(
			GIRO, add_days(DAY, 1), deposit=275, bank_party_iban=SERVICE_IBAN, description="Transfer 9QZ81KD"
		)
		first = self.assert_executed(record, "service_transfer")
		second = self.assert_executed(bank, "service_transfer_bank")
		self.assertEqual(json.loads(second.preview)["voucher"]["mirror"], record)
		self.assertEqual(balance(transit), before)
		self.undo(second, 275)
		self.undo(first, 275)


class GateScenarioTest(ScenarioTestCase):
	"""One rule from Shadow to the hit-rate gate: a person reconciles fifteen fee rows the way the shadow decisions
	said, over more than a month, and the real comparer and sweep tell the gate; one row reconciled otherwise fails
	it. The sweep and the jobs run twice and change nothing the second time."""

	def by_hand(self, name: str, second_account: str) -> None:
		create_journal_entry_bts(
			name,
			reference_number=name,
			reference_date=DAY,
			posting_date=DAY,
			entry_type="Bank Entry",
			second_account=second_account,
		)

	def comparisons(self, names: list[str]) -> list[tuple]:
		return [
			tuple(
				frappe.db.get_value(
					DECISION, self.decided(name).name, ["shadow_agreement", "comparison_basis"]
				)
			)
			for name in names
		]

	def test_fifteen_agreeing_shadow_decisions_pass_the_gate_and_one_that_disagrees_fails_it(self):
		rule = self.rules["fee"]
		names = []
		for index in range(15):
			name = self.row(
				GIRO, DAY, withdrawal=float(f"4.{10 + index}"), description="Kontoführungsentgelt"
			)
			decision = self.decided(name)
			self.assertEqual((decision.outcome, decision.mode, decision.executed), ("Certain", "Shadow", 0))
			self.assertEqual(failed_checks(decision), set())
			self.assertEqual(transaction_state(name)[0], "Unreconciled")
			# The decisions are spread over six weeks, as a month of real rows would be.
			frappe.db.set_value(
				DECISION,
				decision.name,
				"creation",
				now_datetime() - timedelta(days=45 - 3 * index),
				update_modified=False,
			)
			names.append(name)
		engine.sweep()
		self.assertEqual(
			{agreement or "Unknown" for agreement, _basis in self.comparisons(names)}, {"Unknown"}
		)

		for name in names:
			self.by_hand(name, account("Bank fees"))
		engine.sweep()
		self.assertEqual(set(self.comparisons(names)), {("Agreed", "voucher_agrees")})
		with as_user(user("manager")):
			verdict = rules.gate(rule)
		self.assertEqual((verdict["passed"], verdict["counted"], verdict["agreed"]), (True, 15, 15), verdict)
		frappe.db.savepoint("gate")
		with as_user(user("manager")):
			self.assertEqual(rules.change_mode(rule, "Automatic", "The shadow decisions agree"), "Automatic")
		frappe.db.rollback(save_point="gate")
		self.assertEqual(frappe.db.get_value(RULE, rule, "mode"), "Shadow")

		# Only the rows of this scenario are counted: a sweep also takes up rows that other tests left on the site.
		about_the_rows = {"subject_type": "Bank Transaction", "subject": ["in", names]}
		decided = frappe.db.count(DECISION, about_the_rows)
		stored = self.comparisons(names)
		engine.sweep()
		self.drain()
		for name in names:
			engine._enqueue("Bank Transaction", name, 1)
		self.assertEqual(
			(frappe.db.count(DECISION, about_the_rows), self.comparisons(names)), (decided, stored)
		)

		other = self.row(GIRO, DAY, withdrawal=4.99, description="Kontoführungsentgelt")
		self.by_hand(other, account("Wages"))
		engine.sweep()
		self.assertEqual(self.comparisons([other]), [("Disagreed", "other_accounts")])
		with as_user(user("manager")):
			verdict = rules.gate(rule)
		self.assertEqual((verdict["passed"], verdict["counted"], verdict["agreed"]), (False, 16, 15), verdict)
		self.assertIn("agreement_too_low", [reason["code"] for reason in verdict["reasons"]])
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			rules.change_mode(rule, "Automatic", "The shadow decisions agree")

	def test_a_comparison_is_asked_again_once_its_voucher_is_cancelled(self):
		# The rows of this scenario must not reach the count of the gate in the scenario after it; only they are
		# rolled back, because the company of the class is set up in the same transaction.
		frappe.db.savepoint("cancelled_voucher")
		self.addCleanup(frappe.db.rollback, save_point="cancelled_voucher")
		rule = frappe.get_doc(RULE, self.rules["fee"])
		name = self.row(GIRO, DAY, withdrawal=4.61, description="Kontoführungsentgelt")
		self.by_hand(name, account("Bank fees"))
		engine.sweep()
		self.assertEqual(self.comparisons([name]), [("Agreed", "voucher_agrees")])
		before = rules.gate_verdict(rule)
		voucher = frappe.db.get_value(DECISION, self.decided(name).name, "compared_document")
		frappe.get_doc("Journal Entry", voucher).cancel()
		engine.sweep()
		self.assertEqual(self.comparisons([name]), [("Unknown", "row_not_reconciled")])
		after = rules.gate_verdict(rule)
		self.assertEqual((after.counted, after.agreed), (before.counted - 1, before.agreed - 1))
		self.by_hand(name, account("Wages"))
		engine.sweep()
		self.assertEqual(self.comparisons([name]), [("Disagreed", "other_accounts")])
		last = rules.gate_verdict(rule)
		self.assertEqual((last.counted, last.agreed), (before.counted, before.agreed - 1))


class WaitingScenarioTest(ScenarioTestCase):
	"""A row whose first decision waits for something that arrives later: the service's record of a transfer, the
	submit of the invoice it pays, the posting of the liability it pays. The sweep looks at it again by itself and
	records the next generation once the result changes; run twice, the second sweep changes nothing. What a person
	has handled, what is past the age limit and what was undone is not looked at again. Each scenario is rolled
	back after it, so that the open decisions of one stay out of the sweeps of the next."""

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("waiting")
		self.addCleanup(frappe.db.rollback, save_point="waiting")

	def generations(self, *names: str) -> list[int]:
		return [self.decided(name).generation for name in names]

	def sweep_twice(self, *names: str) -> None:
		"""Two sweeps; the second records nothing about the rows."""
		engine.sweep()
		self.drain()
		about = {"subject_type": "Bank Transaction", "subject": ["in", list(names)]}
		count = frappe.db.count(DECISION, about)
		engine.sweep()
		self.drain()
		self.assertEqual(frappe.db.count(DECISION, about), count)

	def assert_rechecked(self, name: str, generation: int = 2):
		decision = self.decided(name)
		self.assertEqual(decision.generation, generation, reasons(decision))
		self.assertEqual(reasons(decision)[-1], ("sweep_result_changed", ""))
		return decision

	def bank_row_first(self, amount, reference: str) -> tuple[str, str]:
		"""The bank row of a payment service transfer, then the service's record a day later."""
		bank = self.row(
			GIRO,
			add_days(DAY, 1),
			deposit=amount,
			bank_party_iban=SERVICE_IBAN,
			description=f"Transfer {reference}",
		)
		waiting = self.assert_not_booked(
			bank, checks={"bank.decision_certain"}, codes={"counterpart_missing"}
		)
		self.assertEqual(waiting.generation, 1)
		record = self.row(
			SERVICE,
			DAY,
			withdrawal=amount,
			transaction_type="T0400",
			description=f"Withdrawal to the bank\nBank reference: {reference}",
		)
		return bank, record

	def test_a_bank_row_of_a_transfer_before_the_services_record_in_shadow(self):
		bank, record = self.bank_row_first(261, "4RT21WB")
		self.assertEqual(self.decided(bank).generation, 1)
		self.sweep_twice(bank, record)
		decision = self.assert_rechecked(bank)
		self.assertEqual((decision.outcome, decision.mode, decision.executed), ("Certain", "Shadow", 0))
		self.assertEqual(failed_checks(decision), set())
		self.assertEqual(json.loads(decision.preview)["voucher"]["mirror"], record)
		self.assertEqual(transaction_state(bank)[0], "Unreconciled")
		self.assertEqual(self.generations(record), [1])

	def test_a_bank_row_of_a_transfer_before_the_services_record_as_a_proposal(self):
		self.use("Proposal")
		bank, record = self.bank_row_first(262, "4RT22WB")
		self.sweep_twice(bank, record)
		self.assert_rechecked(bank)
		self.assertEqual(self.generations(record), [1])
		transit = account("Money in transit")
		before = balance(transit)
		self.confirm(record, "service_transfer")
		decision = self.confirm(bank, "service_transfer_bank")
		self.assertEqual(json.loads(decision.preview)["voucher"]["mirror"], record)
		self.assertEqual(balance(transit), before)

	def test_a_bank_row_of_a_transfer_before_the_services_record_posted_by_the_sweep(self):
		self.use("Automatic", automatic=True)
		transit = account("Money in transit")
		before = balance(transit)
		bank, record = self.bank_row_first(263, "4RT23WB")
		self.assert_executed(record, "service_transfer")
		self.sweep_twice(bank, record)
		self.assert_rechecked(bank)
		decision = self.assert_executed(bank, "service_transfer_bank")
		self.assertEqual(json.loads(decision.preview)["voucher"]["mirror"], record)
		self.assertEqual(balance(transit), before)
		self.assertEqual(self.generations(bank, record), [2, 1])

	def test_a_transfer_whose_record_comes_first_needs_no_second_look(self):
		self.use("Automatic", automatic=True)
		record = self.row(
			SERVICE,
			DAY,
			withdrawal=264,
			transaction_type="T0400",
			description="Withdrawal to the bank\nBank reference: 4RT24WB",
		)
		bank = self.row(
			GIRO, add_days(DAY, 1), deposit=264, bank_party_iban=SERVICE_IBAN, description="Transfer 4RT24WB"
		)
		self.sweep_twice(bank, record)
		self.assert_executed(record, "service_transfer")
		self.assert_executed(bank, "service_transfer_bank")
		self.assertEqual(self.generations(bank, record), [1, 1])

	def test_a_payment_before_its_invoice_is_submitted(self):
		for mode in ("Proposal", "Automatic"):
			with self.subTest(mode=mode):
				self.use(mode, automatic=mode == "Automatic")
				amount = 1517 if mode == "Proposal" else 1518
				invoice = sales_invoice(amount, submit=False)
				name = self.row(
					GIRO, DAY, deposit=amount, bank_party_iban=CUSTOMER_IBAN, description=f"Zahlung {invoice}"
				)
				self.assert_not_booked(name, checks={"bank.decision_certain"})
				self.sweep_twice(name)
				self.assertEqual(self.generations(name), [1])
				frappe.get_doc("Sales Invoice", invoice).submit()
				self.sweep_twice(name)
				self.assert_rechecked(name)
				if mode == "Proposal":
					decision = self.confirm(name, "customer_payment")
				else:
					decision = self.assert_executed(name, "customer_payment", "Payment Entry")
				self.assertEqual(
					exact(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")), Decimal(0)
				)
				self.assertEqual(decision.result_type, "Payment Entry")

	def test_an_invoice_submitted_before_its_payment_needs_no_second_look(self):
		self.use("Automatic", automatic=True)
		invoice = sales_invoice(1519)
		name = self.row(
			GIRO, DAY, deposit=1519, bank_party_iban=CUSTOMER_IBAN, description=f"Zahlung {invoice}"
		)
		self.sweep_twice(name)
		self.assert_executed(name, "customer_payment", "Payment Entry")
		self.assertEqual(self.generations(name), [1])

	def test_a_liability_payment_before_the_liability_is_posted(self):
		self.use("Automatic", automatic=True)
		liability = account("Wage tax payable")
		name = self.row(
			GIRO, DAY, withdrawal=518.27, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
		)
		self.assert_not_booked(name, checks={"bank.decision_certain"}, codes={"no_liability_matches_amount"})
		before = balance(liability)
		post_liability(liability, 518.27)
		self.sweep_twice(name)
		self.assert_rechecked(name)
		self.assert_executed(name, "wage_tax")
		self.assertEqual(balance(liability), before)

	def test_net_wages_paid_before_the_payroll_journal_is_posted(self):
		self.use("Automatic", automatic=True)
		wages = account("Net wages payable")
		name = self.row(GIRO, DAY, withdrawal=3888.88, bank_party_iban=EMPLOYEE_IBAN, description="Gehalt")
		self.assert_not_booked(name, checks={"bank.decision_certain"}, codes={"no_liability_near_amount"})
		post_liability(wages, 3888.88, "Employee", self.person)
		self.sweep_twice(name)
		self.assert_rechecked(name)
		self.assert_executed(name, "net_wages")

	def test_a_waiting_proposal_keeps_its_generation_while_nothing_arrives(self):
		self.use("Proposal")
		name = self.row(
			GIRO, add_days(DAY, 1), deposit=265, bank_party_iban=SERVICE_IBAN, description="Transfer 4RT25WB"
		)
		for _sweep in range(3):
			engine.sweep()
			self.drain()
		self.assertEqual(frappe.db.count(DECISION, {"subject_type": "Bank Transaction", "subject": name}), 1)
		self.assertEqual(self.generations(name), [1])

	def test_a_rejected_a_confirmed_and_an_undone_decision_are_not_looked_at_again(self):
		self.use("Proposal")
		rejected = self.row(
			GIRO, DAY, withdrawal=519.31, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
		)
		with as_user(user("manager")):
			decisions.reject(self.decided(rejected).name, "Paid twice, the bank returns it")
		confirmed = self.row(GIRO, DAY, withdrawal=6.17, description="Kontoführungsentgelt")
		self.confirm(confirmed, "fee")
		self.use("Automatic", automatic=True)
		post_liability(account("Wage tax payable"), 519.32)
		undone = self.row(
			GIRO, DAY, withdrawal=519.32, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
		)
		self.undo(self.assert_executed(undone, "wage_tax"), "519.32")
		post_liability(account("Wage tax payable"), 519.31)
		self.sweep_twice(rejected, confirmed, undone)
		self.assertEqual(self.generations(rejected, confirmed, undone), [1, 1, 1])
		self.assertEqual(self.decided(rejected).review, "Rejected")
		self.assertEqual(transaction_state(undone), ("Unreconciled", Decimal("519.32")))
		self.assertEqual(transaction_state(rejected)[0], "Unreconciled")

	def test_a_waiting_decision_past_the_age_limit_stays_for_a_person(self):
		self.use("Proposal")
		name = self.row(
			GIRO, DAY, withdrawal=520.41, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
		)
		frappe.db.set_value(
			DECISION,
			self.decided(name).name,
			"creation",
			now_datetime() - timedelta(days=engine.RECHECK_DAYS + 1),
			update_modified=False,
		)
		post_liability(account("Wage tax payable"), 520.41)
		self.sweep_twice(name)
		self.assertEqual(self.generations(name), [1])
		with as_user(user("manager")):
			self.assertGreaterEqual(engine.health(COMPANY)["left_for_person"], 1)
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(self.decided(name).name)
			with mock.patch.object(engine, "_enqueue_after_commit") as scheduled:
				engine.reevaluate("Bank Transaction", name)
		scheduled.assert_called_once_with("Bank Transaction", name, 2)
