"""The accounting pack on an ERPNext site: facts read from Bank Transactions, each action built, executed and undone
with the vouchers and general ledger entries it leaves, the checks passing and failing, the settings checked before
they are saved, and the permissions of the acting user.

The test company uses ERPNext's standard chart of accounts with the accounts of the pack's roles created for it,
among them a wage tax liability of account type Tax; a second company uses ERPNext's chart "SKR03 mit Kontonummern"
for the settings. All names are invented; every IBAN has bank code 12345678 and valid check digits."""

import json
import unittest
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from types import MappingProxyType
from unittest import mock

import frappe
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	create_journal_entry_bts,
)
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, today
from frappe.utils.nestedset import get_root_of

from automatisierungsbote import rules as rules_module
from automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings import bank_posting_settings
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import site
from automatisierungsbote.tests.helpers import site_guard

setUpModule, tearDownModule = site_guard()

COMPANY = "Example Trading GmbH"
ABBR = "EXT"
BANK = "Example Bank"
SERVICE_BANK = "Example Pay"
GIRO_IBAN = "DE17123456780000000001"
SAVINGS_IBAN = "DE87123456780000000002"
SERVICE_IBAN = "DE60123456780000000003"
CUSTOMER_IBAN = "DE33123456780000000004"
SUPPLIER_IBAN = "DE06123456780000000005"
TAX_OFFICE_IBAN = "DE76123456780000000006"
EMPLOYEE_IBAN = "DE49123456780000000007"
BANK_IBAN = "DE22123456780000000008"
HOLDING_IBAN = "DE92123456780000000009"
GIRO = f"Giro - {BANK}"
SAVINGS = f"Savings - {BANK}"
SERVICE = f"Balance - {SERVICE_BANK}"
CUSTOMER = "Example Customer"
SUPPLIER = "Example Supplies Ltd"
ITEM = "EXAMPLE-SERVICE"
PRICE_LIST = "Example Selling"
ACTOR = "automatisierungsbote-actor@example.com"
CLERK = "automatisierungsbote-clerk@example.com"
OUTSIDER = "automatisierungsbote-outsider@example.com"
RULE = {"key": "bank.example", "version": 1, "company": COMPANY}
DAY = getdate(add_days(today(), -12))
CHART_COMPANY = "Example Chart GmbH"
CHART_ABBR = "EXC"


def account(name: str) -> str:
	return f"{name} - {ABBR}"


def group(name: str) -> str:
	return frappe.db.get_value("Account", {"account_name": name, "company": COMPANY, "is_group": 1}, "name")


def make_account(name: str, parent: str, root_type: str, account_type: str = "") -> str:
	if not frappe.db.exists("Account", account(name)):
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"parent_account": group(parent),
				"company": COMPANY,
				"root_type": root_type,
				"account_type": account_type,
				"account_currency": "EUR",
			}
		).insert()
	return account(name)


def make(doctype: str, name: str, values: dict) -> str:
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, **values}).insert()
	return name


def leaf(doctype: str) -> str:
	"""A group of the tree that is no group itself, as a party or an item needs one."""
	found = frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="name")
	if found:
		return found
	field = frappe.scrub(doctype) + "_name"
	root = get_root_of(doctype)
	return (
		frappe.get_doc({"doctype": doctype, field: "Example", f"parent_{frappe.scrub(doctype)}": root})
		.insert()
		.name
	)


def make_user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Example",
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		).insert(ignore_permissions=True)
	return email


def set_up_the_company() -> None:
	from erpnext.setup.setup_wizard.operations.install_fixtures import install
	from frappe.desk.page.setup_wizard.install_fixtures import update_genders

	if not frappe.db.exists("Company", COMPANY):
		update_genders()
		install("Germany")
		for year in sorted({getdate(add_days(DAY, -75)).year, DAY.year, getdate(today()).year}):
			if not frappe.db.exists("Fiscal Year", {"year_start_date": f"{year}-01-01"}):
				frappe.get_doc(
					{
						"doctype": "Fiscal Year",
						"year": f"Example {year}",
						"year_start_date": f"{year}-01-01",
						"year_end_date": f"{year}-12-31",
					}
				).insert()
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBR,
				"default_currency": "EUR",
				"country": "Germany",
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert()
	make_account("Giro", "Bank Accounts", "Asset", "Bank")
	make_account("Savings", "Bank Accounts", "Asset", "Bank")
	make_account("Payment service", "Bank Accounts", "Asset", "Bank")
	make_account("Money in transit", "Current Assets", "Asset")
	make_account("Bank fees", "Indirect Expenses", "Expense", "Expense Account")
	make_account("Interest received", "Indirect Income", "Income", "Income Account")
	make_account("Wage tax payable", "Current Liabilities", "Liability")
	make_account("Net wages payable", "Current Liabilities", "Liability", "Payable")
	make_account("Wages", "Indirect Expenses", "Expense", "Expense Account")
	make_account("Value added tax", "Duties and Taxes", "Liability", "Tax")
	make_account("Wage and church tax payable", "Duties and Taxes", "Liability", "Tax")
	make_account("Trade tax", "Indirect Expenses", "Expense", "Tax")
	make("Bank", BANK, {"bank_name": BANK})
	make("Bank", SERVICE_BANK, {"bank_name": SERVICE_BANK})
	for name, ledger, iban, bank in (
		("Giro", account("Giro"), GIRO_IBAN, BANK),
		("Savings", account("Savings"), SAVINGS_IBAN, BANK),
	):
		make(
			"Bank Account",
			f"{name} - {bank}",
			{
				"account_name": name,
				"bank": bank,
				"account": ledger,
				"is_company_account": 1,
				"company": COMPANY,
				"iban": iban,
			},
		)
	make(
		"Bank Account",
		SERVICE,
		{
			"account_name": "Balance",
			"bank": SERVICE_BANK,
			"account": account("Payment service"),
			"is_company_account": 1,
			"company": COMPANY,
			"bank_account_no": "EXAMPLE-PAY-1",
		},
	)
	make(
		"Customer",
		CUSTOMER,
		{
			"customer_name": CUSTOMER,
			"customer_group": leaf("Customer Group"),
			"territory": leaf("Territory"),
		},
	)
	make("Supplier", SUPPLIER, {"supplier_name": SUPPLIER, "supplier_group": leaf("Supplier Group")})
	for party_type, party, iban in (
		("Customer", CUSTOMER, CUSTOMER_IBAN),
		("Supplier", SUPPLIER, SUPPLIER_IBAN),
	):
		make(
			"Bank Account",
			f"{party} - {BANK}",
			{"account_name": party, "bank": BANK, "party_type": party_type, "party": party, "iban": iban},
		)
	make(
		"Item",
		ITEM,
		{"item_code": ITEM, "item_group": leaf("Item Group"), "stock_uom": "Nos", "is_stock_item": 0},
	)
	make(
		"Price List",
		PRICE_LIST,
		{"price_list_name": PRICE_LIST, "currency": "EUR", "selling": 1, "buying": 0, "enabled": 1},
	)
	if not frappe.db.exists("Role", site.ENGINE_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": site.ENGINE_ROLE, "desk_access": 1}).insert()
	make_user(ACTOR, ["Accounts User", site.ENGINE_ROLE])
	make_user(CLERK, ["Accounts User"])
	make_user(OUTSIDER, [site.ENGINE_ROLE])


def employee() -> str:
	found = frappe.db.get_value("Employee", {"first_name": "Example", "company": COMPANY})
	if found:
		return found
	return (
		frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "Example",
				"last_name": "Employee",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"company": COMPANY,
				"status": "Active",
			}
		)
		.insert()
		.name
	)


def liabilities_setting(employee_name: str | None = None, wage_tax: str | None = None) -> str:
	payees = [{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN]}]
	if employee_name:
		payees.append({"roles": ["net_wages"], "ibans": [EMPLOYEE_IBAN], "party": employee_name})
	return json.dumps(
		{
			"accounts": [
				{"role": "wage_tax", "account": wage_tax or account("Wage tax payable")},
				{"role": "net_wages", "account": account("Net wages payable")},
			],
			"payees": payees,
		}
	)


def settings_values(**changes) -> dict:
	values = {
		"doctype": "Bank Posting Settings",
		"company": COMPANY,
		"start_date": add_days(DAY, -30),
		"max_automatic_amount": 5000,
		"interest_income_account": account("Interest received"),
		"own_banks": json.dumps({GIRO: {"names": [BANK], "ibans": [BANK_IBAN]}}),
		"service_bank_account": SERVICE,
		"service_event_codes": "T0300\nT0400\nT0403",
		"service_counterparty_ibans": SERVICE_IBAN,
		"liabilities": liabilities_setting(),
		"stopped_counterparties": [{"iban": HOLDING_IBAN, "reason": "Intercompany"}],
	}
	values.update(changes)
	return values


BANK_FIELDS = frozenset(
	{
		"transit_account",
		"fee_account",
		"transfer_window_days",
		"sales_invoice_pattern",
		"purchase_invoice_pattern",
	}
)
"""The settings of the pack that are Bankbote's Reconciliation Settings."""


def bank_settings_values(**changes) -> dict:
	return {
		"doctype": "Reconciliation Settings",
		"company": COMPANY,
		"enabled": 1,
		"transit_account": account("Money in transit"),
		"fee_account": account("Bank fees"),
		"transfer_window_days": 5,
		"sales_invoice_pattern": r"ACC-SINV-\d{4}-\d{5}",
	} | changes


def require_bankbote() -> None:
	"""Skips the tests of the accounting pack on a site without Bankbote: the leg of the CI without it runs the core
	and the other packs. Called before anything is made, so that the site stays as it was."""
	if "bankbote" not in frappe.get_installed_apps():
		raise unittest.SkipTest("the accounting pack needs Bankbote")


def save_bank_settings(**changes) -> None:
	"""Bankbote's Reconciliation Settings of the company, which hold the bank-side settings the pack reads. Without
	Bankbote the tests of the accounting pack are skipped: the leg of the CI without it runs the core and the other
	packs."""
	require_bankbote()
	if frappe.db.exists("Reconciliation Settings", COMPANY):
		frappe.delete_doc("Reconciliation Settings", COMPANY, force=True)
	frappe.get_doc(bank_settings_values(**changes)).insert(ignore_permissions=True)


def save_settings(**changes) -> None:
	"""The Bank Posting Settings of the company with the changes, and Bankbote's settings with the changes of its
	fields."""
	save_bank_settings(**{key: value for key, value in changes.items() if key in BANK_FIELDS})
	if frappe.db.exists("Bank Posting Settings", COMPANY):
		frappe.delete_doc("Bank Posting Settings", COMPANY, force=True)
	frappe.get_doc(settings_values(**{k: v for k, v in changes.items() if k not in BANK_FIELDS})).insert()


def transaction(bank_account: str, day, deposit=0, withdrawal=0, submit=True, **fields) -> str:
	document = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"date": day,
			"bank_account": bank_account,
			"company": COMPANY,
			"currency": "EUR",
			"deposit": deposit,
			"withdrawal": withdrawal,
			**fields,
		}
	).insert()
	if submit:
		document.submit()
	return document.name


def exact(value) -> Decimal:
	return Decimal(repr(float(value or 0)))


def ledger(doctype: str, name: str) -> list[tuple]:
	rows = frappe.get_all(
		"GL Entry",
		filters={"voucher_type": doctype, "voucher_no": name, "is_cancelled": 0},
		fields=["account", "debit", "credit", "party", "posting_date"],
		order_by="account",
	)
	return [
		(row.account, exact(row.debit), exact(row.credit), row.party or None, getdate(row.posting_date))
		for row in rows
	]


def balance(account_name: str) -> Decimal:
	rows = frappe.get_all(
		"GL Entry", filters={"account": account_name, "is_cancelled": 0}, fields=["debit", "credit"]
	)
	return sum((exact(row.debit) - exact(row.credit) for row in rows), Decimal(0))


def transaction_state(name: str) -> tuple:
	status, unallocated = frappe.db.get_value("Bank Transaction", name, ["status", "unallocated_amount"])
	return status, exact(unallocated)


@contextmanager
def acting_as(user: str):
	before = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(before)


class AccountingSiteTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		require_bankbote()
		super().setUpClass()
		set_up_the_company()
		save_settings()
		cls.registry = build(PACKS)

	def facts(self, name: str) -> dict:
		document = frappe.get_doc("Bank Transaction", name)
		return self.registry.fact_provider("bank.transaction").provide(document)

	def preview(self, action: str, name: str, **parameters) -> dict:
		return self.registry.action(action).build(self.facts(name), {"rule": RULE, **parameters})

	def checks(self, action: str, preview: dict) -> dict:
		return {
			check.name: (result.passed, result.reason.code)
			for check in self.registry.checks_for(action)
			for result in (check.evaluate({}, preview),)
		}

	def failed(self, action: str, preview: dict) -> dict:
		return {name: code for name, (passed, code) in self.checks(action, preview).items() if not passed}

	def run_action(self, action: str, name: str, **parameters) -> tuple[dict, dict]:
		preview = self.preview(action, name, **parameters)
		self.assertEqual(self.failed(action, preview), {}, preview["reasons"])
		with acting_as(ACTOR):
			reference = self.registry.action(action).execute(preview)
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		return preview, reference

	def undo(self, action: str, reference: dict, amount: Decimal) -> dict:
		"""Undoes as the core does: with the doctype and name of the voucher only."""
		with acting_as(ACTOR):
			result = self.registry.action(action).undo(
				{"doctype": reference["doctype"], "name": reference["name"]}, "wrong rule"
			)
		self.assertEqual(frappe.db.get_value(reference["doctype"], reference["name"], "docstatus"), 2)
		self.assertEqual(result["bank_transaction"], reference["bank_transaction"])
		self.assertEqual(transaction_state(reference["bank_transaction"]), ("Unreconciled", amount))
		self.assertEqual((result["cancelled"], result["bank_transaction_status"]), (True, "Unreconciled"))
		self.assertEqual(result["unallocated"], amount)
		expected = getdate(today()) if result["immutable_ledger"] else result["posting_date"]
		self.assertEqual(result["reversal_date"], expected)
		return result


class FactsTest(AccountingSiteTestCase):
	def test_the_facts_of_a_bank_transaction(self):
		name = transaction(
			GIRO,
			DAY,
			withdrawal=119,
			description="Invoice INV-2027-77",
			reference_number="REF-77",
			bank_party_name=SUPPLIER,
			bank_party_iban=SUPPLIER_IBAN,
		)
		facts = self.facts(name)
		self.assertEqual(facts["bank_transaction"], name)
		self.assertEqual((facts["bank_account"], facts["company"]), (GIRO, COMPANY))
		self.assertEqual(
			(facts["direction"], facts["amount"], facts["currency"]), ("withdrawal", Decimal("119.0"), "EUR")
		)
		self.assertEqual(facts["booking_date"], DAY)
		self.assertEqual(facts["counterparty_iban"], SUPPLIER_IBAN)
		self.assertIs(facts["counterparty_is_own_account"], False)
		self.assertIs(facts["counterparty_stopped"], False)
		self.assertEqual(facts["reference"], "REF-77")
		self.assertNotIn("end_to_end_reference", facts)
		types = self.registry.fact_types("bank.transaction_submitted")
		self.assertTrue(set(facts) <= set(types))

	def test_a_payment_service_row_reads_the_bank_reference_from_its_description(self):
		name = transaction(
			SERVICE,
			DAY,
			withdrawal=200,
			transaction_type="T0400",
			description="Withdrawal to the bank\nBank reference: 7XK29QF",
		)
		facts = self.facts(name)
		self.assertEqual((facts["service_event_code"], facts["service_bank_reference"]), ("T0400", "7XK29QF"))
		self.assertIs(facts["service_fee_row"], False)

	def test_the_structured_fields_are_read_only_where_the_site_has_them(self):
		fields = {field.fieldname for field in frappe.get_meta("Bank Transaction").fields}
		values = site.transaction_values(transaction(GIRO, DAY, deposit=1))
		for field in ("bankbote_end_to_end_id", "bankbote_paypal_bank_reference_id"):
			with self.subTest(field=field):
				self.assertEqual(field in values, field in fields)


class TransferTest(AccountingSiteTestCase):
	def test_both_legs_of_a_bank_to_bank_transfer(self):
		transit = account("Money in transit")
		before = balance(transit)
		first = transaction(
			GIRO, DAY, withdrawal=1000, bank_party_iban=SAVINGS_IBAN, description="Transfer to savings"
		)
		second = transaction(
			SAVINGS,
			add_days(DAY, 2),
			deposit=1000,
			bank_party_iban=GIRO_IBAN,
			description="Transfer from giro",
		)
		preview, out = self.run_action("bank.transfer_leg", first)
		self.assertEqual(preview["voucher"]["mirror"], second)
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Giro"), Decimal(0), Decimal(1000), None, DAY),
				(transit, Decimal(1000), Decimal(0), None, DAY),
			],
		)
		entry = frappe.get_doc("Journal Entry", out["name"])
		self.assertEqual(
			(entry.voucher_type, entry.cheque_no, getdate(entry.cheque_date)), ("Bank Entry", first, DAY)
		)
		self.assertEqual(entry.user_remark, f"Bank Transaction {first}, Automatisierungsbote")
		self.assertEqual(balance(transit) - before, Decimal(1000))
		_preview, back = self.run_action("bank.transfer_leg", second)
		self.assertEqual(
			ledger("Journal Entry", back["name"]),
			[
				(transit, Decimal(0), Decimal(1000), None, getdate(add_days(DAY, 2))),
				(account("Savings"), Decimal(1000), Decimal(0), None, getdate(add_days(DAY, 2))),
			],
		)
		self.assertEqual(balance(transit), before)
		self.undo("bank.transfer_leg", out, Decimal(1000))
		self.undo("bank.transfer_leg", back, Decimal(1000))
		self.assertEqual(balance(transit), before)

	def test_both_legs_of_a_payment_service_transfer(self):
		transit = account("Money in transit")
		before = balance(transit)
		record = transaction(
			SERVICE,
			DAY,
			withdrawal=200,
			transaction_type="T0400",
			description="Withdrawal to the bank\nBank reference: 7XK29QF",
		)
		bank = transaction(
			GIRO, add_days(DAY, 1), deposit=200, bank_party_iban=SERVICE_IBAN, description="Transfer 7XK29QF"
		)
		preview, out = self.run_action("bank.transfer_leg", record)
		self.assertEqual(preview["voucher"]["mirror"], bank)
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(transit, Decimal(200), Decimal(0), None, DAY),
				(account("Payment service"), Decimal(0), Decimal(200), None, DAY),
			],
		)
		_preview, back = self.run_action("bank.transfer_leg", bank)
		self.assertEqual(
			ledger("Journal Entry", back["name"])[0],
			(account("Giro"), Decimal(200), Decimal(0), None, getdate(add_days(DAY, 1))),
		)
		self.assertEqual(balance(transit), before)
		self.undo("bank.transfer_leg", back, Decimal(200))

	def test_the_reversal_is_dated_on_the_day_of_the_cancellation_with_the_immutable_ledger(self):
		name = transaction(
			GIRO, DAY, withdrawal=40, bank_party_iban=SAVINGS_IBAN, description="Transfer alone"
		)
		_preview, out = self.run_action("bank.transfer_leg", name)
		settings = frappe.get_doc("Accounts Settings")
		before = settings.enable_immutable_ledger
		frappe.db.set_single_value("Accounts Settings", "enable_immutable_ledger", 1)
		try:
			result = self.undo("bank.transfer_leg", out, Decimal(40))
		finally:
			frappe.db.set_single_value("Accounts Settings", "enable_immutable_ledger", before)
		self.assertEqual((result["immutable_ledger"], result["reversal_date"]), (True, getdate(today())))
		self.assertEqual(result["posting_date"], DAY)


class InvoicePaymentTest(AccountingSiteTestCase):
	def sales_invoice(self, amount) -> str:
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
		document.submit()
		return document.name

	def purchase_invoice(self, amount, number) -> str:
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

	def test_a_sales_invoice(self):
		invoice = self.sales_invoice(1190)
		name = transaction(
			GIRO, DAY, deposit=1190, bank_party_iban=CUSTOMER_IBAN, description=f"Payment {invoice}"
		)
		preview, out = self.run_action("bank.invoice_payment", name)
		self.assertEqual((out["doctype"], preview["voucher"]["invoice"]), ("Payment Entry", invoice))
		entry = frappe.get_doc("Payment Entry", out["name"])
		self.assertEqual(
			(entry.payment_type, entry.reference_no, getdate(entry.posting_date)), ("Receive", name, DAY)
		)
		self.assertEqual(entry.bank_account, GIRO)
		receivable = frappe.db.get_value("Company", COMPANY, "default_receivable_account")
		self.assertEqual(
			ledger("Payment Entry", out["name"]),
			sorted(
				[
					(account("Giro"), Decimal(1190), Decimal(0), None, DAY),
					(receivable, Decimal(0), Decimal(1190), CUSTOMER, DAY),
				]
			),
		)
		self.assertEqual(
			exact(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")), Decimal(0)
		)
		self.undo("bank.invoice_payment", out, Decimal(1190))
		self.assertEqual(
			exact(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")), Decimal(1190)
		)

	def test_a_purchase_invoice_by_the_suppliers_number(self):
		invoice = self.purchase_invoice(119, "INV-2027-77")
		name = transaction(
			GIRO, DAY, withdrawal=119, bank_party_iban=SUPPLIER_IBAN, description="INV-2027-77"
		)
		preview, out = self.run_action("bank.invoice_payment", name)
		self.assertEqual(preview["voucher"]["invoice"], invoice)
		entry = frappe.get_doc("Payment Entry", out["name"])
		self.assertEqual((entry.payment_type, entry.party_type, entry.party), ("Pay", "Supplier", SUPPLIER))
		payable = frappe.db.get_value("Company", COMPANY, "default_payable_account")
		self.assertIn(
			(payable, Decimal(119), Decimal(0), SUPPLIER, DAY), ledger("Payment Entry", out["name"])
		)
		self.undo("bank.invoice_payment", out, Decimal(119))

	def test_the_allocation_is_capped_at_the_outstanding_amount(self):
		"""An overpayment is never certain, so the pack never builds it; a person may confirm one, and then the
		invoice is allocated only what it leaves open and the rest stays with the party."""
		invoice = self.sales_invoice(119)
		name = transaction(
			GIRO, DAY, deposit=150, bank_party_iban=CUSTOMER_IBAN, description=f"Payment {invoice}"
		)
		preview = self.preview("bank.invoice_payment", name)
		self.assertEqual((preview["status"], preview["reasons"][-1]["code"]), ("not certain", "overpayment"))
		voucher = {
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"company": COMPANY,
			"posting_date": DAY,
			"reference_no": name,
			"reference_date": DAY,
			"remarks": f"Bank Transaction {name}, Automatisierungsbote",
			"bank_transaction": name,
			"bank_account": GIRO,
			"bank_ledger_account": account("Giro"),
			"account_type": "Bank",
			"party_type": "Customer",
			"party": CUSTOMER,
			"invoice_doctype": "Sales Invoice",
			"invoice": invoice,
			"currency": "EUR",
			"amount": Decimal(150),
			"paid_amount": Decimal(150),
			"outstanding": Decimal(119),
			"allocated_amount": Decimal(119),
		}
		confirmed = preview | {"status": "certain", "voucher": voucher}
		with acting_as(ACTOR):
			out = self.registry.action("bank.invoice_payment").execute(confirmed)
		entry = frappe.get_doc("Payment Entry", out["name"])
		self.assertEqual(
			(
				exact(entry.paid_amount),
				exact(entry.references[0].allocated_amount),
				exact(entry.unallocated_amount),
			),
			(Decimal(150), Decimal(119), Decimal(31)),
		)
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		self.undo("bank.invoice_payment", out, Decimal(150))

	def test_a_partial_payment_is_not_certain(self):
		invoice = self.sales_invoice(500)
		name = transaction(GIRO, DAY, deposit=200, description=f"Part of {invoice}")
		preview = self.preview("bank.invoice_payment", name)
		self.assertEqual(
			self.failed("bank.invoice_payment", preview),
			{
				"bank.decision_certain": "partial_payment",
				"bank.voucher_balances": "field_unknown",
				"bank.no_tax_line": "field_unknown",
				"bank.counterparty_of_party": "counterparty_iban_not_checked",
				"bank.counterparty_not_other_party": "field_unknown",
			},
		)
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action("bank.invoice_payment").execute(preview)


def iban(number: int) -> str:
	"""An invented German IBAN with bank code 12345678, the account number and valid check digits."""
	bban = f"12345678{number:010d}"
	return f"DE{98 - int(bban + '131400') % 97:02d}{bban}"


def party_with_iban(party_type: str, name: str, account: str, **values) -> str:
	"""A Customer or Supplier and its Bank Account with the IBAN given; the party is made once."""
	if party_type == "Customer":
		fields = {
			"customer_name": name,
			"customer_group": leaf("Customer Group"),
			"territory": leaf("Territory"),
		}
	else:
		fields = {"supplier_name": name, "supplier_group": leaf("Supplier Group")}
	make(party_type, name, fields | values)
	make(
		"Bank Account",
		f"{name} {account[-4:]} - {BANK}",
		{
			"account_name": f"{name} {account[-4:]}",
			"bank": BANK,
			"party_type": party_type,
			"party": name,
			"iban": account,
		},
	)
	return account


def invoice(party_type: str, party: str, amount, posting_date, number: str | None = None) -> str:
	"""A submitted Sales Invoice of a customer or Purchase Invoice of a supplier, due in 30 days."""
	values = {
		"company": COMPANY,
		"posting_date": posting_date,
		"set_posting_time": 1,
		"due_date": add_days(posting_date, 30),
		"currency": "EUR",
	}
	if party_type == "Customer":
		values |= {
			"doctype": "Sales Invoice",
			"customer": party,
			"selling_price_list": PRICE_LIST,
			"items": [{"item_code": ITEM, "qty": 1, "rate": amount, "income_account": account("Sales")}],
		}
	else:
		values |= {
			"doctype": "Purchase Invoice",
			"supplier": party,
			"bill_no": number,
			"bill_date": posting_date,
			"items": [
				{
					"item_code": ITEM,
					"qty": 1,
					"rate": amount,
					"expense_account": account("Administrative Expenses"),
				}
			],
		}
	document = frappe.get_doc(values).insert()
	document.submit()
	return document.name


def outstanding(doctype: str, name: str) -> Decimal:
	return exact(frappe.db.get_value(doctype, name, "outstanding_amount"))


class PartyPaymentTest(AccountingSiteTestCase):
	"""The payment to the party of the counterparty's account. Each test has parties of its own, so that the open
	invoices of other tests do not count."""

	ACTION = "bank.party_payment"

	def party_failed(self, name: str, preview: dict) -> dict:
		facts = self.facts(name)
		return {
			check.name: result.reason.code
			for check in self.registry.checks_for(self.ACTION)
			if not (result := check.evaluate(facts, preview)).passed
		}

	def run_party(self, name: str, **parameters) -> tuple[dict, dict]:
		preview = self.preview(self.ACTION, name, **parameters)
		self.assertEqual(self.party_failed(name, preview), {}, preview["reasons"])
		with acting_as(ACTOR):
			reference = self.registry.action(self.ACTION).execute(preview)
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		return preview, reference

	def test_a_supplier_paid_for_two_invoices_it_names(self):
		supplier = "Example Party Supplies One"
		account_iban = party_with_iban("Supplier", supplier, iban(2001))
		first = invoice("Supplier", supplier, 60, add_days(DAY, -10), "PP-1001")
		second = invoice("Supplier", supplier, 40, add_days(DAY, -8), "PP-1002")
		name = transaction(
			GIRO, DAY, withdrawal=100, bank_party_iban=account_iban, description="PP-1001 PP-1002"
		)
		facts = self.facts(name)
		self.assertEqual(
			(
				facts["counterparty_party"],
				facts["counterparty_party_type"],
				facts["counterparty_party_count"],
			),
			(supplier, "Supplier", 1),
		)
		preview, out = self.run_party(name)
		entry = frappe.get_doc("Payment Entry", out["name"])
		self.assertEqual((entry.payment_type, entry.party_type, entry.party), ("Pay", "Supplier", supplier))
		self.assertEqual(
			sorted((row.reference_name, exact(row.allocated_amount)) for row in entry.references),
			sorted([(first, Decimal(60)), (second, Decimal(40))]),
		)
		self.assertEqual(
			(entry.reference_no, getdate(entry.posting_date), entry.bank_account), (name, DAY, GIRO)
		)
		payable = frappe.db.get_value("Company", COMPANY, "default_payable_account")
		self.assertEqual(
			sorted(ledger("Payment Entry", out["name"])),
			sorted(
				[
					(account("Giro"), Decimal(0), Decimal(100), None, DAY),
					(payable, Decimal(60), Decimal(0), supplier, DAY),
					(payable, Decimal(40), Decimal(0), supplier, DAY),
				]
			),
		)
		self.assertEqual(
			(outstanding("Purchase Invoice", first), outstanding("Purchase Invoice", second)), (0, 0)
		)
		document = frappe.get_doc("Bank Transaction", name)
		self.assertEqual(site.compare(document, preview).reason.code, "voucher_agrees")
		self.assertEqual(site.suggest(document).action, self.ACTION)
		posted = site.posted_voucher("Payment Entry", out["name"])
		self.assertEqual(len(posted["references"]), 2)
		self.undo(self.ACTION, out, Decimal(100))
		self.assertEqual(
			(outstanding("Purchase Invoice", first), outstanding("Purchase Invoice", second)),
			(Decimal(60), Decimal(40)),
		)

	def test_a_customer_pays_by_the_company_s_own_direct_debit(self):
		"""The row carries the customer's IBAN and the company's mandate reference, no invoice number: the one open
		invoice of the customer with the amount is paid."""
		customer = "Example Party Customer One"
		account_iban = party_with_iban("Customer", customer, iban(2002))
		sale = invoice("Customer", customer, 49, add_days(DAY, -14))
		name = transaction(
			GIRO,
			DAY,
			deposit=49,
			bank_party_iban=account_iban,
			description="SEPA-BASISLASTSCHRIFT EREF+DD-0001 MREF+EXT-0001 CRED+DE98ZZZ09999999999",
		)
		preview, out = self.run_party(name)
		self.assertEqual(preview["reasons"][-1]["code"], "invoice_amount_unique")
		entry = frappe.get_doc("Payment Entry", out["name"])
		self.assertEqual((entry.payment_type, entry.party), ("Receive", customer))
		self.assertEqual(outstanding("Sales Invoice", sale), Decimal(0))
		self.undo(self.ACTION, out, Decimal(49))

	def test_an_invoice_dated_after_its_payment(self):
		"""ERPNext takes a Payment Entry allocated to an invoice dated after it: the general ledger carries the
		payment on its own date, and the invoice is paid."""
		supplier = "Example Party Supplies Two"
		account_iban = party_with_iban("Supplier", supplier, iban(2003))
		later = invoice("Supplier", supplier, 30, add_days(DAY, 5), "PP-2001")
		name = transaction(GIRO, DAY, withdrawal=30, bank_party_iban=account_iban, description="Advance")
		_preview, out = self.run_party(name)
		payable = frappe.db.get_value("Company", COMPANY, "default_payable_account")
		self.assertIn((payable, Decimal(30), Decimal(0), supplier, DAY), ledger("Payment Entry", out["name"]))
		self.assertEqual(outstanding("Purchase Invoice", later), Decimal(0))
		self.undo(self.ACTION, out, Decimal(30))
		self.assertEqual(outstanding("Purchase Invoice", later), Decimal(30))

	def test_a_payment_without_an_invoice_waits_unless_the_rule_allows_it_on_account(self):
		supplier = "Example Party Supplies Three"
		account_iban = party_with_iban("Supplier", supplier, iban(2004))
		name = transaction(GIRO, DAY, withdrawal=25, bank_party_iban=account_iban, description="Order 77")
		waiting = self.preview(self.ACTION, name)
		self.assertEqual(
			(waiting["status"], waiting["reasons"][-1]["code"]), ("not certain", "payment_on_account")
		)
		_preview, out = self.run_party(name, allow_on_account=True)
		entry = frappe.get_doc("Payment Entry", out["name"])
		self.assertEqual((list(entry.references), exact(entry.unallocated_amount)), ([], Decimal(25)))
		self.undo(self.ACTION, out, Decimal(25))

	def test_master_data_changed_since_the_preview_is_refused(self):
		supplier = "Example Party Supplies Four"
		account_iban = party_with_iban("Supplier", supplier, iban(2005))
		invoice("Supplier", supplier, 12, add_days(DAY, -3), "PP-4001")
		name = transaction(GIRO, DAY, withdrawal=12, bank_party_iban=account_iban, description="PP-4001")
		preview = self.preview(self.ACTION, name)
		self.assertEqual(self.party_failed(name, preview), {})
		frappe.db.set_value("Bank Account", f"{supplier} {account_iban[-4:]} - {BANK}", "disabled", 1)
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action(self.ACTION).execute(preview)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal(12)))

	def test_a_supplier_whose_payments_are_on_hold_is_not_paid(self):
		supplier = "Example Party Supplies Five"
		account_iban = party_with_iban("Supplier", supplier, iban(2006), on_hold=1, hold_type="Payments")
		invoice("Supplier", supplier, 14, add_days(DAY, -3), "PP-5001")
		name = transaction(GIRO, DAY, withdrawal=14, bank_party_iban=account_iban, description="PP-5001")
		preview = self.preview(self.ACTION, name)
		self.assertEqual(self.party_failed(name, preview), {"bank.party_active": "party_on_hold"})

	def test_suppliers_sharing_an_account_are_told_apart_by_the_invoice_and_only_proposed(self):
		shared = iban(2007)
		first, second = "Example Marketplace Seller One", "Example Marketplace Seller Two"
		party_with_iban("Supplier", first, shared)
		party_with_iban("Supplier", second, shared)
		bill = invoice("Supplier", second, 75, add_days(DAY, -2), "MS-0001")
		name = transaction(GIRO, DAY, withdrawal=75, bank_party_iban=shared, description="Order 302-0000001")
		self.assertEqual(self.facts(name)["counterparty_party_count"], 2)
		preview = self.preview(self.ACTION, name)
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", True))
		self.assertEqual(
			self.party_failed(name, preview), {"bank.automatic_allowed": "proposed_shared_account"}
		)
		with acting_as(ACTOR):
			out = self.registry.action(self.ACTION).execute(preview)
		self.assertEqual(frappe.db.get_value("Payment Entry", out["name"], "party"), second)
		self.assertEqual(outstanding("Purchase Invoice", bill), Decimal(0))
		self.undo(self.ACTION, out, Decimal(75))


FEE = MappingProxyType({"phrases": ("account fee",), "max_amount": Decimal(50)})


class ChargeTest(AccountingSiteTestCase):
	def test_a_bank_fee(self):
		name = transaction(
			GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee 11/2026"
		)
		preview, out = self.run_action("bank.fee", name, **FEE)
		self.assertFalse(preview["proposal_only"])
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Bank fees"), Decimal("7.5"), Decimal(0), None, DAY),
				(account("Giro"), Decimal(0), Decimal("7.5"), None, DAY),
			],
		)
		self.assertFalse(
			frappe.db.exists("Journal Entry Account", {"parent": out["name"], "account": ["like", "%tax%"]})
		)
		self.undo("bank.fee", out, Decimal("7.5"))

	def test_interest_is_proposed_and_posts_once_confirmed(self):
		name = transaction(GIRO, DAY, deposit=3.2, bank_party_name=BANK, description="Interest credit")
		preview = self.preview("bank.interest", name, phrases=["interest credit"], max_amount=Decimal(20))
		self.assertEqual(
			self.failed("bank.interest", preview), {"bank.automatic_allowed": "proposed_interest"}
		)
		with acting_as(ACTOR):
			out = self.registry.action("bank.interest").execute(preview)
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Giro"), Decimal("3.2"), Decimal(0), None, DAY),
				(account("Interest received"), Decimal(0), Decimal("3.2"), None, DAY),
			],
		)
		self.undo("bank.interest", out, Decimal("3.2"))


class LiabilityPaymentTest(AccountingSiteTestCase):
	def post_liability(self, liability: str, amount, party_type=None, party=None, day=None) -> None:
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

	def post_tax_liability(self, amount):
		"""A wage tax liability on the account of type Tax, cancelled after the test so that no other test of the class
		finds it open."""
		self.addCleanup(self.post_liability(account("Wage and church tax payable"), amount).cancel)

	def test_a_liability_without_a_party(self):
		wage_tax = account("Wage tax payable")
		self.post_liability(wage_tax, 500)
		before = balance(wage_tax)
		name = transaction(GIRO, DAY, withdrawal=500, bank_party_iban=TAX_OFFICE_IBAN, description="Wage tax")
		_preview, out = self.run_action("bank.liability_payment", name)
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Giro"), Decimal(0), Decimal(500), None, DAY),
				(wage_tax, Decimal(500), Decimal(0), None, DAY),
			],
		)
		self.assertEqual(balance(wage_tax) - before, Decimal(500))
		self.undo("bank.liability_payment", out, Decimal(500))

	def test_an_undone_payment_leaves_the_liability_open_again_with_and_without_the_immutable_ledger(self):
		"""After the undo the row is evaluated again and finds its liability: the cancelled payment and the reversal
		that the immutable ledger posts on the day of the undo, after the row's date, count for nothing. Each liability
		is posted in a month of its own, more than a month before the row, so that no liability another test leaves
		open on the account adds to it in its period."""
		wage_tax = account("Wage tax payable")
		before = frappe.db.get_single_value("Accounts Settings", "enable_immutable_ledger")
		self.addCleanup(frappe.db.set_single_value, "Accounts Settings", "enable_immutable_ledger", before)
		for immutable, amount, days in ((1, 523, -40), (0, 537, -75)):
			with self.subTest(immutable_ledger=immutable):
				frappe.db.set_single_value("Accounts Settings", "enable_immutable_ledger", immutable)
				self.addCleanup(self.post_liability(wage_tax, amount, day=add_days(DAY, days)).cancel)
				name = transaction(
					GIRO, DAY, withdrawal=amount, bank_party_iban=TAX_OFFICE_IBAN, description="Wage tax"
				)
				_preview, out = self.run_action("bank.liability_payment", name)
				result = self.undo("bank.liability_payment", out, Decimal(amount))
				self.assertEqual(result["immutable_ledger"], bool(immutable))
				again = self.preview("bank.liability_payment", name)
				self.assertEqual(again["status"], "certain", again["reasons"])
				self.assertIn("liability_matched", [item["code"] for item in again["reasons"]])
				self.assertEqual(self.failed("bank.liability_payment", again), {})
				self.assertIn(
					(wage_tax, Decimal(amount), Decimal(0)), [line[:3] for line in self.lines(again)]
				)

	def lines(self, preview: dict) -> list[tuple]:
		return [(line["account"], line["debit"], line["credit"]) for line in preview["voucher"]["lines"]]

	def test_a_liability_with_a_party(self):
		person = employee()
		save_settings(liabilities=liabilities_setting(person))
		try:
			net_wages = account("Net wages payable")
			self.post_liability(net_wages, 2000, "Employee", person)
			name = transaction(GIRO, DAY, withdrawal=2000, bank_party_iban=EMPLOYEE_IBAN, description="Wages")
			_preview, out = self.run_action("bank.liability_payment", name)
			self.assertIn(
				(net_wages, Decimal(2000), Decimal(0), person, DAY), ledger("Journal Entry", out["name"])
			)
			line = frappe.get_all(
				"Journal Entry Account",
				filters={"parent": out["name"], "account": net_wages},
				fields=["party_type"],
			)
			self.assertEqual(line[0].party_type, "Employee")
			self.undo("bank.liability_payment", out, Decimal(2000))
		finally:
			save_settings()

	def test_wage_tax_against_a_liability_account_of_type_tax(self):
		"""A company may type its wage tax liability as Tax, as ERPNext's German charts type their tax liabilities;
		paying it is no posting of value added tax."""
		wage_tax = account("Wage and church tax payable")
		self.assertEqual(frappe.db.get_value("Account", wage_tax, "account_type"), "Tax")
		save_settings(liabilities=liabilities_setting(wage_tax=wage_tax))
		try:
			self.post_tax_liability(640)
			before = balance(wage_tax)
			name = transaction(
				GIRO, DAY, withdrawal=640, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
			)
			preview, out = self.run_action("bank.liability_payment", name)
			self.assertEqual(preview["liability_accounts"], [account("Net wages payable"), wage_tax])
			self.assertEqual(
				self.checks("bank.liability_payment", preview)["bank.no_tax_line"],
				(True, "tax_liability_debited"),
			)
			self.assertEqual(
				ledger("Journal Entry", out["name"]),
				[
					(account("Giro"), Decimal(0), Decimal(640), None, DAY),
					(wage_tax, Decimal(640), Decimal(0), None, DAY),
				],
			)
			self.assertEqual(balance(wage_tax) - before, Decimal(640))
			self.undo("bank.liability_payment", out, Decimal(640))
			self.assertEqual(balance(wage_tax), before)
		finally:
			save_settings()

	def test_a_tax_account_the_settings_do_not_name_is_refused(self):
		save_settings(liabilities=liabilities_setting(wage_tax=account("Wage and church tax payable")))
		try:
			self.post_tax_liability(655)
			name = transaction(
				GIRO, DAY, withdrawal=655, bank_party_iban=TAX_OFFICE_IBAN, description="Wage tax"
			)
			preview = self.preview("bank.liability_payment", name)
			self.assertEqual(self.failed("bank.liability_payment", preview), {})
			changed = deepcopy(preview)
			(debit,) = [line for line in changed["voucher"]["lines"] if line["debit"]]
			debit |= {"account": account("Value added tax"), "account_type": "Tax"}
			self.assertEqual(self.failed("bank.liability_payment", changed), {"bank.no_tax_line": "tax_line"})
			with acting_as(ACTOR), self.assertRaises(site.Refused):
				self.registry.action("bank.liability_payment").execute(changed)
			debit["account_type"] = ""
			self.assertEqual(self.failed("bank.liability_payment", changed), {})
			with acting_as(ACTOR), self.assertRaises(site.Refused):
				self.registry.action("bank.liability_payment").execute(changed)
			self.assertEqual(transaction_state(name), ("Unreconciled", Decimal(655)))
		finally:
			save_settings()

	def test_a_tax_account_no_longer_named_when_the_preview_is_executed(self):
		wage_tax = account("Wage and church tax payable")
		save_settings(liabilities=liabilities_setting(wage_tax=wage_tax))
		try:
			self.post_tax_liability(671)
			name = transaction(
				GIRO, DAY, withdrawal=671, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
			)
			preview = self.preview("bank.liability_payment", name)
			self.assertEqual(self.failed("bank.liability_payment", preview), {})
			save_settings()
			with acting_as(ACTOR), self.assertRaises(site.Refused):
				self.registry.action("bank.liability_payment").execute(preview)
			self.assertEqual(transaction_state(name), ("Unreconciled", Decimal(671)))
		finally:
			save_settings()


class CheckTest(AccountingSiteTestCase):
	def fee_row(self, **fields) -> str:
		values = {"withdrawal": 7.5, "bank_party_iban": BANK_IBAN, "description": "Account fee"} | fields
		return transaction(GIRO, values.pop("day", DAY), **values)

	def test_every_check_passes_on_a_clear_row(self):
		preview = self.preview("bank.fee", self.fee_row(), **FEE)
		self.assertTrue(all(passed for passed, _code in self.checks("bank.fee", preview).values()))
		self.assertEqual(len(self.checks("bank.fee", preview)), 13)

	def test_the_stop_list(self):
		preview = self.preview(
			"bank.transfer_leg",
			transaction(GIRO, DAY, withdrawal=10, bank_party_iban=HOLDING_IBAN, description="To the holding"),
		)
		self.assertEqual(self.failed("bank.transfer_leg", preview)["bank.stop_list"], "counterparty_stopped")

	def test_the_amount_cap(self):
		preview = self.preview(
			"bank.transfer_leg",
			transaction(GIRO, DAY, withdrawal=6000, bank_party_iban=SAVINGS_IBAN, description="Large"),
		)
		self.assertEqual(self.failed("bank.transfer_leg", preview), {"bank.amount_cap": "amount_above_cap"})

	def test_the_start_date(self):
		save_settings(start_date=add_days(DAY, 1))
		try:
			preview = self.preview("bank.fee", self.fee_row(), **FEE)
		finally:
			save_settings()
		self.assertEqual(self.failed("bank.fee", preview), {"bank.start_date": "date_before_start"})

	def test_a_frozen_period_is_closed(self):
		frappe.db.set_value("Company", COMPANY, "accounts_frozen_till_date", DAY)
		try:
			preview = self.preview("bank.fee", self.fee_row(), **FEE)
		finally:
			frappe.db.set_value("Company", COMPANY, "accounts_frozen_till_date", None)
		self.assertEqual(self.failed("bank.fee", preview), {"bank.period_open": "period_closed"})
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action("bank.fee").execute(preview)

	def test_a_closed_accounting_period_is_closed(self):
		period = frappe.get_doc(
			{
				"doctype": "Accounting Period",
				"period_name": "Example closed period",
				"company": COMPANY,
				"start_date": DAY,
				"end_date": DAY,
				"closed_documents": [{"document_type": "Journal Entry", "closed": 1}],
			}
		).insert()
		try:
			preview = self.preview("bank.fee", self.fee_row(), **FEE)
		finally:
			period.delete()
		self.assertEqual(self.failed("bank.fee", preview), {"bank.period_open": "period_closed"})

	def test_a_row_reconciled_by_something_else_is_refused(self):
		name = self.fee_row()
		create_journal_entry_bts(
			name,
			reference_number=name,
			reference_date=DAY,
			posting_date=DAY,
			entry_type="Bank Entry",
			second_account=account("Bank fees"),
		)
		preview = self.preview("bank.fee", name, **FEE)
		self.assertEqual(
			self.failed("bank.fee", preview),
			{
				"bank.not_allocated": "row_already_allocated",
				"bank.not_reconciled_elsewhere": "reconciled_elsewhere",
			},
		)
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action("bank.fee").execute(preview)

	def test_a_draft_and_the_company_of_another_rule(self):
		preview = self.preview("bank.fee", self.fee_row(submit=False), **FEE)
		self.assertEqual(
			self.failed("bank.fee", preview)["bank.transaction_submitted"], "transaction_not_submitted"
		)
		name = self.fee_row()
		preview = self.registry.action("bank.fee").build(
			self.facts(name), {"rule": RULE | {"company": "Example Holding GmbH"}, **FEE}
		)
		self.assertEqual(self.failed("bank.fee", preview), {"bank.company_of_rule": "company_mismatch"})

	def test_a_fee_account_that_has_become_a_tax_account(self):
		fees = account("Bank fees")
		name = self.fee_row(withdrawal=7.25)
		preview = self.preview("bank.fee", name, **FEE)
		self.assertEqual(self.failed("bank.fee", preview), {})
		frappe.db.set_value("Account", fees, "account_type", "Tax")
		frappe.clear_document_cache("Account", fees)
		try:
			with acting_as(ACTOR), self.assertRaises(site.Refused):
				self.registry.action("bank.fee").execute(preview)
			again = self.preview("bank.fee", name, **FEE)
			self.assertEqual(self.failed("bank.fee", again), {"bank.no_tax_line": "tax_line"})
			with acting_as(ACTOR), self.assertRaises(site.Refused):
				self.registry.action("bank.fee").execute(again)
		finally:
			frappe.db.set_value("Account", fees, "account_type", "Expense Account")
			frappe.clear_document_cache("Account", fees)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.25")))

	def test_a_tax_line_that_appears_on_the_posted_voucher_is_refused(self):
		"""The voucher read back after posting must be the preview's; a tax line the preview did not have is refused
		and nothing stays posted."""
		posting = frappe.get_module("bankbote.reconciliation.posting")
		build = posting._journal_entry

		def with_a_tax_line(spec, row, company):
			entry = build(spec, row, company)
			entry.accounts[0].debit_in_account_currency -= 1
			entry.append(
				"accounts",
				{
					"account": account("Value added tax"),
					"debit_in_account_currency": 1.0,
					"credit_in_account_currency": 0.0,
				},
			)
			return entry

		name = self.fee_row(withdrawal=7.75)
		preview = self.preview("bank.fee", name, **FEE)
		self.assertEqual(self.failed("bank.fee", preview), {})
		with (
			mock.patch.object(posting, "_journal_entry", with_a_tax_line),
			acting_as(ACTOR),
			self.assertRaises(site.Refused),
		):
			self.registry.action("bank.fee").execute(preview)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.75")))

	def test_the_currency_of_the_account(self):
		"""ERPNext refuses a Bank Transaction in another currency than its account's, so the check can only pass
		here; the pure tests show it failing."""
		preview = self.preview("bank.fee", self.fee_row(), **FEE)
		self.assertEqual(
			self.checks("bank.fee", preview)["bank.account_currency"], (True, "currency_of_account")
		)


class DecisionLinkTest(AccountingSiteTestCase):
	def test_the_custom_fields_are_installed(self):
		for doctype in ("Journal Entry", "Payment Entry"):
			with self.subTest(doctype=doctype):
				field = frappe.get_meta(doctype).get_field("automation_decision")
				self.assertEqual(
					(field.fieldtype, field.options, field.read_only, field.no_copy),
					("Link", "Automation Decision", 1, 1),
				)

	def test_the_decision_that_records_the_voucher_is_linked_from_it(self):
		from automatisierungsbote import decisions
		from automatisierungsbote.core.decision import Decision, Subject
		from automatisierungsbote.core.outcome import derive_outcome
		from automatisierungsbote.guard import writing

		name = transaction(GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee")
		_preview, out = self.run_action("bank.fee", name, **FEE)
		self.assertFalse(frappe.db.get_value("Journal Entry", out["name"], "automation_decision"))
		decision = decisions.record(
			Decision.from_verdict(
				Subject("Bank Transaction", name), 1, derive_outcome([], automatic_allowed=False), facts={}
			),
			company=COMPANY,
		)
		document = frappe.get_doc("Automation Decision", decision)
		with writing():
			document.update({"executed": 1, "result_type": out["doctype"], "result_document": out["name"]})
			document.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Journal Entry", out["name"], "automation_decision"), decision)
		# Linking writes the voucher, not the decision: the decision is still as it was made.
		self.assertEqual(decisions.verify(decision), {"valid": True, "problems": []})
		copy = frappe.copy_doc(frappe.get_doc("Journal Entry", out["name"]), ignore_no_copy=False)
		self.assertFalse(copy.get("automation_decision"))
		self.undo("bank.fee", out, Decimal("7.5"))

	def test_an_undo_needs_a_voucher_of_the_pack(self):
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action("bank.fee").undo({"doctype": "Sales Invoice", "name": "x"}, "wrong rule")
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action("bank.fee").undo({"doctype": "Journal Entry", "name": "x"}, " ")


class PermissionTest(AccountingSiteTestCase):
	def test_the_acting_user_needs_accounts_user_and_the_engine_role(self):
		for user, error in ((CLERK, frappe.PermissionError), (OUTSIDER, site.Refused)):
			name = transaction(
				GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee"
			)
			preview = self.preview("bank.fee", name, **FEE)
			with self.subTest(user=user), acting_as(user), self.assertRaises(error):
				self.registry.action("bank.fee").execute(preview)
			self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.5")))
		_preview, out = self.run_action("bank.fee", name, **FEE)
		with acting_as(CLERK), self.assertRaises(frappe.PermissionError):
			self.registry.action("bank.fee").undo(out, "wrong rule")
		with acting_as(OUTSIDER), self.assertRaises(frappe.PermissionError):
			self.registry.action("bank.fee").undo(out, "wrong rule")
		self.undo("bank.fee", out, Decimal("7.5"))


class SettingsTest(AccountingSiteTestCase):
	def refused(self, **changes) -> str:
		document = frappe.get_doc(settings_values(**changes) | {"company": COMPANY})
		frappe.delete_doc("Bank Posting Settings", COMPANY, force=True)
		try:
			with self.assertRaises(frappe.ValidationError) as caught:
				document.insert()
		finally:
			save_settings()
		return str(caught.exception)

	def test_valid_settings_are_saved(self):
		document = frappe.get_doc("Bank Posting Settings", COMPANY)
		self.assertEqual(document.stopped_counterparties[0].iban, HOLDING_IBAN)

	def test_a_group_account_and_the_wrong_root_type(self):
		self.assertIn("group account", self.refused(interest_income_account=group("Indirect Income")))
		self.assertIn("wrong root type", self.refused(interest_income_account=account("Bank fees")))

	def test_the_bank_side_settings_are_read_from_bankbote(self):
		read = site.load_settings(COMPANY)
		self.assertTrue(read.bank_settings_found)
		self.assertEqual(
			(read.transit_account, read.fee_expense_account, read.window_days, read.sales_invoice_pattern),
			(account("Money in transit"), account("Bank fees"), 5, r"ACC-SINV-\d{4}-\d{5}"),
		)
		try:
			save_bank_settings(transfer_window_days=9, purchase_invoice_pattern=r"RE-\d+")
			read = site.load_settings(COMPANY)
			self.assertEqual((read.window_days, read.purchase_invoice_pattern), (9, r"RE-\d+"))
		finally:
			save_bank_settings()

	def test_without_bankbotes_settings_nothing_of_the_bank_side_is_known(self):
		frappe.delete_doc("Reconciliation Settings", COMPANY, force=True)
		try:
			read = site.load_settings(COMPANY)
			self.assertFalse(read.bank_settings_found)
			self.assertIsNone(read.transit_account)
			with mock.patch.object(site, "bankbote", return_value=None):
				self.assertFalse(site.load_settings(COMPANY).bank_settings_found)
		finally:
			save_bank_settings()

	def test_a_tax_account_only_as_a_liability_account(self):
		for liability in (account("Wage and church tax payable"), account("Value added tax")):
			with self.subTest(liability=liability):
				try:
					save_settings(liabilities=liabilities_setting(wage_tax=liability))
				finally:
					save_settings()
		self.assertIn("tax account", self.refused(interest_income_account=account("Trade tax")))

	def test_ibans_and_bank_accounts(self):
		self.assertIn(
			"wrong check digits",
			self.refused(stopped_counterparties=[{"iban": "DE18123456780000000001", "reason": "Other"}]),
		)
		self.assertIn(
			"not a Bank Account of the company", self.refused(service_bank_account=f"{CUSTOMER} - {BANK}")
		)

	def test_who_may_read_and_edit(self):
		with acting_as(CLERK):
			self.assertTrue(frappe.has_permission("Bank Posting Settings", "read", COMPANY))
			self.assertFalse(frappe.has_permission("Bank Posting Settings", "write", COMPANY))


class EditorsTest(AccountingSiteTestCase):
	"""The editors of the own banks and the liabilities on the form of the settings: what they offer from the site,
	what they write, and the problems of the validation named with their row; they never save the settings."""

	BROKEN_IBAN = "DE18123456780000000001"

	def german(self, call, *arguments):
		before = frappe.local.lang
		frappe.local.lang = "de"
		try:
			return call(*arguments)
		finally:
			frappe.local.lang = before

	def test_every_bank_account_of_the_company_is_offered_with_its_own_bank(self):
		stored = settings_values()["own_banks"]
		rows = bank_posting_settings.own_banks_editor(COMPANY, stored)["rows"]
		self.assertEqual([row["bank_account"] for row in rows], sorted((GIRO, SAVINGS, SERVICE)))
		self.assertEqual(
			next(row for row in rows if row["bank_account"] == GIRO),
			{"bank_account": GIRO, "names": BANK, "ibans": BANK_IBAN, "of_company": True},
		)
		self.assertIsNone(bank_posting_settings.own_banks_editor(COMPANY, "[")["rows"])

	def test_a_disabled_bank_account_is_not_offered_unless_the_field_names_it(self):
		disabled = f"Closed - {BANK}"
		if not frappe.db.exists("Bank Account", disabled):
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "Closed",
					"bank": BANK,
					"account": make_account("Closed", "Bank Accounts", "Asset", "Bank"),
					"is_company_account": 1,
					"company": COMPANY,
					"disabled": 1,
				}
			).insert(ignore_permissions=True)
		self.assertNotIn(
			disabled,
			[row["bank_account"] for row in bank_posting_settings.own_banks_editor(COMPANY, None)["rows"]],
		)
		named = json.dumps({disabled: {"names": [BANK]}})
		rows = bank_posting_settings.own_banks_editor(COMPANY, named)["rows"]
		self.assertEqual(next(row for row in rows if row["bank_account"] == disabled)["of_company"], False)

	def test_a_label_of_a_role_is_written_as_the_role(self):
		accounts = [{"role": "Wage tax", "account": account("Wage tax payable"), "period": "month"}]
		payees = [{"roles": ["wage_tax"], "ibans": TAX_OFFICE_IBAN, "creditor_ids": "", "party": ""}]
		applied = bank_posting_settings.apply_liabilities(COMPANY, json.dumps(accounts), json.dumps(payees))
		self.assertEqual(json.loads(applied["value"])["accounts"][0]["role"], "wage_tax")

	def test_the_own_banks_are_written_and_each_problem_is_named_with_its_bank_account(self):
		rows = [
			{"bank_account": GIRO, "names": BANK, "ibans": f"{BANK_IBAN.lower()}\n{self.BROKEN_IBAN}"},
			{"bank_account": f"{CUSTOMER} - {BANK}", "names": BANK, "ibans": ""},
		]
		applied = bank_posting_settings.apply_own_banks(COMPANY, json.dumps(rows))
		self.assertEqual(
			json.loads(applied["value"]),
			{
				f"{CUSTOMER} - {BANK}": {"names": [BANK]},
				GIRO: {"names": [BANK], "ibans": [BANK_IBAN, self.BROKEN_IBAN]},
			},
		)
		self.assertEqual(
			applied["problems"],
			[
				f"{CUSTOMER} - {BANK}: Own Banks of the Bank Accounts names a Bank Account that is not a Bank Account "
				"of the company.",
				f"{GIRO}: Own Banks of the Bank Accounts holds an IBAN with wrong check digits: {self.BROKEN_IBAN}.",
			],
		)
		german = self.german(bank_posting_settings.apply_own_banks, COMPANY, json.dumps(rows[1:]))
		self.assertIn("Eigene Banken der Bankkonten", german["problems"][0])

	def test_the_liabilities_are_offered_with_the_roles_the_pack_knows(self):
		editor = bank_posting_settings.liabilities_editor(liabilities_setting(employee()))
		self.assertEqual([row["role"] for row in editor["rows"]["accounts"]], ["Wage tax", "Net wages"])
		self.assertEqual(editor["rows"]["payees"][1]["party"], employee())
		self.assertEqual(
			editor["roles"],
			[
				{"value": "wage_tax", "label": "Wage tax"},
				{"value": "social_security", "label": "Social security contributions"},
				{"value": "net_wages", "label": "Net wages"},
			],
		)
		other = bank_posting_settings.liabilities_editor(
			json.dumps({"accounts": [{"role": "vat", "account": "A"}]})
		)
		self.assertEqual(other["roles"][-1], {"value": "vat", "label": "vat"})
		self.assertEqual(
			self.german(bank_posting_settings.liabilities_editor, None)["roles"][0]["label"], "Lohnsteuer"
		)
		self.assertIsNone(bank_posting_settings.liabilities_editor("[")["rows"])

	def test_the_liabilities_are_written_and_each_problem_is_named_with_its_row(self):
		accounts = [
			{"role": "wage_tax", "account": account("Wage tax payable"), "period": "month"},
			{"role": "net_wages", "account": group("Current Liabilities"), "period": "quarter"},
		]
		payees = [
			{"roles": ["wage_tax"], "ibans": TAX_OFFICE_IBAN, "creditor_ids": "", "party": ""},
			{"roles": ["wage_tax"], "ibans": self.BROKEN_IBAN, "creditor_ids": "", "party": ""},
		]
		applied = bank_posting_settings.apply_liabilities(COMPANY, json.dumps(accounts), json.dumps(payees))
		self.assertEqual(json.loads(applied["value"])["accounts"], accounts)
		self.assertEqual(
			applied["problems"],
			[
				"Liability account 2: Liability Accounts and Payees names a group account.",
				"Payee 2: Liability Accounts and Payees holds an IBAN with wrong check digits: "
				f"{self.BROKEN_IBAN}.",
			],
		)
		valid = bank_posting_settings.apply_liabilities(
			COMPANY, json.dumps(accounts[:1]), json.dumps(payees[:1])
		)
		self.assertEqual(valid["problems"], [])
		save_settings(liabilities=valid["value"])
		self.addCleanup(save_settings)
		self.assertEqual(frappe.db.get_value("Bank Posting Settings", COMPANY, "liabilities"), valid["value"])

	def test_the_liability_accounts_offered_are_those_the_settings_take(self):
		offered = [
			name
			for name, _title in bank_posting_settings.liability_accounts(
				"Account", "", "name", 0, 500, {"company": COMPANY}
			)
		]
		self.assertIn(account("Wage tax payable"), offered)
		self.assertIn(account("Net wages payable"), offered)
		for refused in (account("Money in transit"), group("Current Liabilities"), account("Bank fees")):
			with self.subTest(account=refused):
				self.assertNotIn(refused, offered)
		found = bank_posting_settings.liability_accounts(
			"Account", "Net wages", "name", 0, 20, {"company": COMPANY}
		)
		self.assertEqual([name for name, _title in found], [account("Net wages payable")])

	def test_the_summary_shows_the_ibans_and_names_the_roles(self):
		summary = bank_posting_settings.editor_summary(
			settings_values()["own_banks"], liabilities_setting(employee())
		)
		self.assertEqual(
			summary["own_banks"], [{"bank_account": GIRO, "names": [BANK], "ibans": [BANK_IBAN]}]
		)
		self.assertEqual(summary["liabilities"]["accounts"][0]["role_label"], "Wage tax")
		self.assertEqual(summary["liabilities"]["payees"][1]["role_labels"], ["Net wages"])
		self.assertEqual(summary["liabilities"]["payees"][1]["party"], employee())

	def test_a_reader_sees_the_summary_and_only_an_editor_of_the_settings_edits(self):
		with acting_as(CLERK):
			bank_posting_settings.editor_summary(None, None)
			for call in (
				lambda: bank_posting_settings.own_banks_editor(COMPANY, None),
				lambda: bank_posting_settings.apply_own_banks(COMPANY, "[]"),
				lambda: bank_posting_settings.liabilities_editor(None),
				lambda: bank_posting_settings.apply_liabilities(COMPANY, "[]", "[]"),
			):
				with self.assertRaises(frappe.PermissionError):
					call()
		with acting_as(OUTSIDER), self.assertRaises(frappe.PermissionError):
			bank_posting_settings.editor_summary(None, None)


OTHER_COMPANY = "Example Holding GmbH"
MANAGER_ROLE = "Automatisierungsbote Manager"
MANAGER_OF_OTHER = "automatisierungsbote-manager-other@example.com"
MANAGER_OF_COMPANY = "automatisierungsbote-manager-company@example.com"
MANAGER_OF_ALL = "automatisierungsbote-manager-all@example.com"
MANAGER_ONLY = "automatisierungsbote-manager-only@example.com"


def other_company() -> str:
	"""A second company without a chart of accounts and without Bank Posting Settings."""
	if not frappe.db.exists("Company", OTHER_COMPANY):
		company = frappe.new_doc("Company")
		company.update(
			{"company_name": OTHER_COMPANY, "abbr": "EXH", "default_currency": "EUR", "country": "Germany"}
		)
		frappe.local.flags.ignore_chart_of_accounts = True
		try:
			company.insert(ignore_permissions=True)
		finally:
			frappe.local.flags.ignore_chart_of_accounts = False
	return OTHER_COMPANY


def restrict(user: str, company: str) -> None:
	"""A User Permission that limits the user to one company, as on a site with several companies."""
	if not frappe.db.exists("User Permission", {"user": user, "allow": "Company", "for_value": company}):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Company",
				"for_value": company,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)


class EditorCompanyTest(AccountingSiteTestCase):
	"""The editors that read the site answer only for a company whose Bank Posting Settings the user may write,
	with the User Permissions on Company applied as when the form is saved; a refusal says nothing of the company."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		other_company()
		for user in (MANAGER_OF_OTHER, MANAGER_OF_COMPANY, MANAGER_OF_ALL):
			make_user(user, [MANAGER_ROLE, "Accounts User"])
		make_user(MANAGER_ONLY, [MANAGER_ROLE])
		restrict(MANAGER_OF_OTHER, OTHER_COMPANY)
		restrict(MANAGER_OF_COMPANY, COMPANY)

	def calls(self, company):
		accounts = [{"role": "wage_tax", "account": account("Wage tax payable"), "period": "month"}]
		rows = [{"bank_account": GIRO, "names": BANK, "ibans": BANK_IBAN}]
		return {
			"own_banks_editor": lambda: bank_posting_settings.own_banks_editor(company, None),
			"apply_own_banks": lambda: bank_posting_settings.apply_own_banks(company, json.dumps(rows)),
			"apply_liabilities": lambda: bank_posting_settings.apply_liabilities(
				company, json.dumps(accounts), "[]"
			),
			"liability_accounts": lambda: bank_posting_settings.liability_accounts(
				"Account", "", "name", 0, 50, {"company": company}
			),
			"event_code_choices": lambda: bank_posting_settings.event_code_choices(company, SERVICE, None),
			"apply_event_codes": lambda: bank_posting_settings.apply_event_codes(company, None, '["T0400"]'),
			"service_iban_choices": lambda: bank_posting_settings.service_iban_choices(
				company, SERVICE, SERVICE_IBAN
			),
			"apply_service_ibans": lambda: bank_posting_settings.apply_service_ibans(
				company, SERVICE, SERVICE_IBAN, "[]"
			),
			"tax_office_iban_choices": lambda: bank_posting_settings.tax_office_iban_choices(
				company, liabilities_setting()
			),
			"apply_tax_office_ibans": lambda: bank_posting_settings.apply_tax_office_ibans(
				company, liabilities_setting(), "[]"
			),
		}

	def test_a_manager_of_another_company_is_refused_and_learns_nothing(self):
		with acting_as(MANAGER_OF_OTHER):
			for name, call in self.calls(COMPANY).items():
				with self.subTest(method=name), self.assertRaises(frappe.PermissionError) as raised:
					call()
				for secret in (GIRO, SAVINGS, SERVICE, account("Wage tax payable"), "Bank Account"):
					self.assertNotIn(secret, str(raised.exception))

	def test_a_company_without_settings_is_judged_by_a_new_document_of_it(self):
		with acting_as(MANAGER_OF_OTHER):
			self.assertEqual(bank_posting_settings.own_banks_editor(OTHER_COMPANY, None)["rows"], [])
		with acting_as(MANAGER_OF_COMPANY), self.assertRaises(frappe.PermissionError):
			bank_posting_settings.own_banks_editor(OTHER_COMPANY, None)

	def test_no_company_is_refused(self):
		with acting_as(MANAGER_OF_ALL):
			for filters in ({}, {"company": 5}, {"company": " "}):
				with self.subTest(filters=filters), self.assertRaises(frappe.PermissionError):
					bank_posting_settings.liability_accounts("Account", "", "name", 0, 50, filters)
			with self.assertRaises(frappe.PermissionError):
				bank_posting_settings.own_banks_editor("", None)

	def test_the_manager_of_the_company_and_a_manager_of_every_company_edit_as_before(self):
		for user in (MANAGER_OF_COMPANY, MANAGER_OF_ALL):
			with self.subTest(user=user), acting_as(user):
				calls = self.calls(COMPANY)
				rows = calls["own_banks_editor"]()["rows"]
				self.assertIn(GIRO, [row["bank_account"] for row in rows])
				self.assertEqual(calls["apply_own_banks"]()["problems"], [])
				self.assertEqual(calls["apply_liabilities"]()["problems"], [])
				offered = [name for name, _title in calls["liability_accounts"]()]
				self.assertIn(account("Wage tax payable"), offered)

	def test_the_account_search_needs_a_role_that_reads_accounts(self):
		"""The search lists accounts as the user may read them; the manager role alone reads no Account, so a
		manager who should search needs a role of ERPNext that does, such as Accounts User."""
		with acting_as(MANAGER_ONLY):
			self.assertIn(
				GIRO, [row["bank_account"] for row in self.calls(COMPANY)["own_banks_editor"]()["rows"]]
			)
			with self.assertRaises(frappe.PermissionError):
				self.calls(COMPANY)["liability_accounts"]()

	def test_the_pickers_of_the_payment_service_answer_the_manager_of_the_company(self):
		for user in (MANAGER_OF_COMPANY, MANAGER_OF_ALL, MANAGER_ONLY):
			with self.subTest(user=user), acting_as(user):
				calls = self.calls(COMPANY)
				self.assertIsInstance(calls["event_code_choices"]()["codes"], list)
				self.assertEqual(calls["apply_event_codes"](), {"value": "T0400"})
				self.assertIsInstance(calls["service_iban_choices"]()["ibans"], list)
				self.assertEqual(calls["apply_service_ibans"](), {"value": None})


PAYOUT_IBAN = "DE38123456780000000011"
STRAY_IBAN = "DE11123456780000000012"
TYPED_IBAN = "DE81123456780000000013"
REFERENCE = "Q8ZD31WA"
FAR_DAY = getdate(add_days(today(), -200))


class PickerTest(AccountingSiteTestCase):
	"""The pickers of the payment service's fields: the event codes the rows of its Bank Account carry, and the IBANs
	of the bank rows that carry the bank reference of one of its rows, in full. Like the editors they never save the settings."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_user(MANAGER_OF_ALL, [MANAGER_ROLE, "Accounts User"])
		transaction(
			SERVICE,
			FAR_DAY,
			withdrawal=300,
			transaction_type="X9901",
			description=f"Withdrawal to the bank\nBank reference: {REFERENCE}",
		)
		transaction(SERVICE, add_days(FAR_DAY, 1), deposit=12, transaction_type="X9901")
		transaction(SERVICE, add_days(FAR_DAY, 2), deposit=5, transaction_type="X9902")
		transaction(SERVICE, FAR_DAY, deposit=5, transaction_type="X9903", submit=False)
		transaction(
			GIRO,
			add_days(FAR_DAY, 1),
			deposit=300,
			bank_party_iban=PAYOUT_IBAN,
			description=f"Payout {REFERENCE}",
		)
		transaction(
			SAVINGS,
			add_days(FAR_DAY, 2),
			deposit=300,
			bank_party_iban=STRAY_IBAN,
			description=f"Payout {REFERENCE}X",
		)

	def german(self, call, *arguments):
		before = frappe.local.lang
		frappe.local.lang = "de"
		try:
			return call(*arguments)
		finally:
			frappe.local.lang = before

	def test_the_event_codes_of_the_service_account_with_what_the_data_shows(self):
		found = bank_posting_settings.event_code_choices(COMPANY, SERVICE, "T0300\nX9909")["codes"]
		codes = {item["code"]: item for item in found}
		self.assertEqual(
			{
				key: codes["X9901"][key]
				for key in ("rows", "directions", "latest", "seen", "chosen", "meaning")
			},
			{
				"rows": 2,
				"directions": ["deposit", "withdrawal"],
				"latest": str(getdate(add_days(FAR_DAY, 1))),
				"seen": True,
				"chosen": False,
				"meaning": "",
			},
		)
		self.assertEqual((codes["X9902"]["rows"], codes["X9902"]["directions"]), (1, ["deposit"]))
		self.assertNotIn("X9903", codes)
		self.assertEqual((codes["X9909"]["seen"], codes["X9909"]["chosen"]), (False, True))
		self.assertEqual(
			(codes["T0300"]["chosen"], codes["T0300"]["meaning"]), (True, "Deposit from the bank")
		)
		german = self.german(bank_posting_settings.event_code_choices, COMPANY, SERVICE, "T0300")["codes"]
		self.assertEqual(
			next(item["meaning"] for item in german if item["code"] == "T0300"), "Eingang von der Bank"
		)

	def test_the_chosen_event_codes_are_written_one_per_line(self):
		applied = bank_posting_settings.apply_event_codes(COMPANY, "T0300, X9909", '["X9901", "T0300"]')
		self.assertEqual(applied, {"value": "T0300\nX9901"})

	def test_the_payment_service_must_be_a_company_bank_account_of_the_company(self):
		for account_name in (None, "", "No such account"):
			with self.subTest(account=account_name):
				with self.assertRaises(frappe.ValidationError):
					bank_posting_settings.event_code_choices(COMPANY, account_name, None)
				with self.assertRaises(frappe.ValidationError):
					bank_posting_settings.service_iban_choices(COMPANY, account_name, None)

	def test_the_ibans_of_the_bank_rows_that_carry_a_bank_reference_are_listed_in_full(self):
		answer = bank_posting_settings.service_iban_choices(COMPANY, SERVICE, TYPED_IBAN)
		offered = {item["iban"]: item for item in answer["ibans"]}
		self.assertEqual(
			{key: offered[PAYOUT_IBAN][key] for key in ("rows", "seen", "chosen")},
			{"rows": 1, "seen": True, "chosen": False},
		)
		self.assertEqual(
			{key: offered[TYPED_IBAN][key] for key in ("rows", "seen", "chosen")},
			{"rows": 0, "seen": False, "chosen": True},
		)
		self.assertEqual(set(offered), {PAYOUT_IBAN, TYPED_IBAN})

	def test_the_chosen_ibans_are_written_by_the_server(self):
		chosen = json.dumps([PAYOUT_IBAN, TYPED_IBAN])
		self.assertEqual(
			bank_posting_settings.apply_service_ibans(COMPANY, SERVICE, TYPED_IBAN, chosen),
			{"value": f"{TYPED_IBAN}\n{PAYOUT_IBAN}"},
		)
		only = json.dumps([PAYOUT_IBAN])
		self.assertEqual(
			bank_posting_settings.apply_service_ibans(COMPANY, SERVICE, TYPED_IBAN, only),
			{"value": PAYOUT_IBAN},
		)
		self.assertEqual(
			bank_posting_settings.apply_service_ibans(
				COMPANY, SERVICE, None, json.dumps(["DE99123456780000000099"])
			),
			{"value": None},
		)
		with acting_as(MANAGER_OF_ALL):
			self.assertEqual(
				bank_posting_settings.apply_service_ibans(COMPANY, SERVICE, None, only),
				{"value": PAYOUT_IBAN},
			)

	def test_a_reader_of_the_settings_is_refused(self):
		with acting_as(CLERK):
			for call in (
				lambda: bank_posting_settings.event_code_choices(COMPANY, SERVICE, None),
				lambda: bank_posting_settings.apply_event_codes(COMPANY, None, "[]"),
				lambda: bank_posting_settings.service_iban_choices(COMPANY, SERVICE, None),
				lambda: bank_posting_settings.apply_service_ibans(COMPANY, SERVICE, None, "[]"),
			):
				with self.assertRaises(frappe.PermissionError):
					call()

	def test_the_own_banks_editor_names_each_bank_account_with_its_iban(self):
		self.assertEqual(
			bank_posting_settings.own_banks_editor(COMPANY, None)["ibans"],
			{GIRO: GIRO_IBAN, SAVINGS: SAVINGS_IBAN, SERVICE: ""},
		)

	def test_the_summary_of_the_payment_service_s_fields(self):
		summary = bank_posting_settings.editor_summary(
			None, None, "T0300\nX-1", f"{SERVICE_IBAN}\n{PAYOUT_IBAN}"
		)
		self.assertEqual(
			summary["service_event_codes"],
			[{"code": "T0300", "meaning": "Deposit from the bank"}, {"code": "X-1", "meaning": ""}],
		)
		self.assertEqual(summary["service_counterparty_ibans"], [SERVICE_IBAN, PAYOUT_IBAN])
		broken = bank_posting_settings.editor_summary(None, None, None, "DE18123456780000000001")
		self.assertIsNone(broken["service_counterparty_ibans"])


class ComparisonTest(AccountingSiteTestCase):
	"""The comparer reads what a person did with a row: the vouchers reconciled with it, and nothing it writes."""

	def compare(self, name: str, preview: dict) -> tuple:
		comparer = self.registry.comparer_for("bank.transaction_submitted")
		comparison = comparer.compare(frappe.get_doc("Bank Transaction", name), preview)
		return comparison.agreement.value, comparison.reason.code, comparison.compared_with

	def by_hand(self, name: str, second_account: str, **values) -> str:
		"""A Bank Entry a person posts and reconciles with the row in the Bank Reconciliation Tool."""
		create_journal_entry_bts(
			name,
			reference_number=values.pop("reference_number", "by hand"),
			reference_date=values.get("posting_date", DAY),
			posting_date=values.pop("posting_date", DAY),
			entry_type="Bank Entry",
			second_account=second_account,
			**values,
		)
		return self.linked(name)[0]

	def linked(self, name: str) -> list[str]:
		return frappe.get_all(
			"Bank Transaction Payments", filters={"parent": name}, pluck="payment_entry", order_by="idx"
		)

	def fee_row(self) -> str:
		return transaction(GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee")

	def test_a_fee_posted_by_hand_as_the_preview_says_agrees_and_the_comparer_writes_nothing(self):
		name = self.fee_row()
		preview = self.preview("bank.fee", name, **FEE)
		self.assertEqual(self.compare(name, preview), ("pending", "row_not_reconciled", None))
		voucher = self.by_hand(name, account("Bank fees"))
		modified = frappe.db.get_value("Bank Transaction", name, "modified")
		self.assertEqual(
			self.compare(name, preview), ("agreed", "voucher_agrees", ("Journal Entry", voucher))
		)
		self.assertEqual(frappe.db.get_value("Bank Transaction", name, "modified"), modified)

	def test_a_row_whose_voucher_was_cancelled_is_pending_again(self):
		name = self.fee_row()
		preview = self.preview("bank.fee", name, **FEE)
		voucher = self.by_hand(name, account("Bank fees"))
		frappe.get_doc("Journal Entry", voucher).cancel()
		self.assertEqual(self.compare(name, preview), ("pending", "row_not_reconciled", None))

	def test_a_fee_posted_to_another_account_or_on_another_day_disagrees(self):
		name = self.fee_row()
		preview = self.preview("bank.fee", name, **FEE)
		voucher = self.by_hand(name, account("Wages"))
		self.assertEqual(
			self.compare(name, preview), ("disagreed", "other_accounts", ("Journal Entry", voucher))
		)
		name = self.fee_row()
		preview = self.preview("bank.fee", name, **FEE)
		voucher = self.by_hand(name, account("Bank fees"), posting_date=add_days(DAY, 1))
		self.assertEqual(self.compare(name, preview), ("disagreed", "other_date", ("Journal Entry", voucher)))

	def test_wage_tax_on_a_tax_account_posted_by_hand(self):
		wage_tax = account("Wage and church tax payable")
		save_settings(liabilities=liabilities_setting(wage_tax=wage_tax))
		try:
			LiabilityPaymentTest.post_liability(self, wage_tax, 688)
			name = transaction(
				GIRO, DAY, withdrawal=688, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
			)
			preview = self.preview("bank.liability_payment", name)
			self.assertEqual(preview["status"], "certain", preview["reasons"])
			voucher = self.by_hand(name, wage_tax)
			self.assertEqual(
				self.compare(name, preview), ("agreed", "voucher_agrees", ("Journal Entry", voucher))
			)
		finally:
			save_settings()

	def test_net_wages_posted_by_hand_with_the_employee(self):
		person = employee()
		save_settings(liabilities=liabilities_setting(person))
		try:
			LiabilityPaymentTest.post_liability(self, account("Net wages payable"), 1500, "Employee", person)
			name = transaction(GIRO, DAY, withdrawal=1500, bank_party_iban=EMPLOYEE_IBAN, description="Wages")
			preview = self.preview("bank.liability_payment", name)
			self.assertEqual(preview["status"], "certain", preview["reasons"])
			voucher = self.by_hand(name, account("Net wages payable"), party_type="Employee", party=person)
			self.assertEqual(
				self.compare(name, preview), ("agreed", "voucher_agrees", ("Journal Entry", voucher))
			)
		finally:
			save_settings()

	def test_the_payment_of_an_invoice_by_hand(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		invoice = InvoicePaymentTest.sales_invoice(self, 238)
		name = transaction(
			GIRO, DAY, deposit=238, bank_party_iban=CUSTOMER_IBAN, description=f"Payment {invoice}"
		)
		preview = self.preview("bank.invoice_payment", name)
		self.assertEqual(preview["status"], "certain", preview["reasons"])
		entry = get_payment_entry("Sales Invoice", invoice, bank_account=account("Giro"))
		entry.update({"posting_date": DAY, "reference_no": "by hand", "reference_date": DAY})
		entry.insert()
		entry.submit()
		reconcile_vouchers(
			name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": entry.name, "amount": 238}]),
		)
		self.assertEqual(
			self.compare(name, preview), ("agreed", "voucher_agrees", ("Payment Entry", entry.name))
		)
		other = transaction(
			GIRO, DAY, deposit=238, bank_party_iban=CUSTOMER_IBAN, description=f"Payment {invoice}"
		)
		self.assertEqual(self.compare(other, preview)[:2], ("pending", "row_not_reconciled"))

	def test_a_cancelled_row_disagrees(self):
		name = self.fee_row()
		preview = self.preview("bank.fee", name, **FEE)
		frappe.get_doc("Bank Transaction", name).cancel()
		self.assertEqual(
			self.compare(name, preview), ("disagreed", "row_cancelled", ("Bank Transaction", name))
		)


def chart_account(number: str) -> str | None:
	return frappe.db.get_value("Account", {"company": CHART_COMPANY, "account_number": number}, "name")


class GermanChartTest(AccountingSiteTestCase):
	"""ERPNext's chart "SKR03 mit Kontonummern" types the value added tax accounts, among them the VAT prepayment,
	as Tax and has no wage tax liability; a company adds one, here typed Tax as well. The settings take both as
	liability accounts and refuse a tax account in any other field."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("Company", CHART_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": CHART_COMPANY,
					"abbr": CHART_ABBR,
					"default_currency": "EUR",
					"country": "Germany",
					"create_chart_of_accounts_based_on": "Standard Template",
					"chart_of_accounts": "SKR03 mit Kontonummern",
				}
			).insert()
		if not chart_account("1741"):
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "Verbindlichkeiten aus Lohn- und Kirchensteuer",
					"account_number": "1741",
					"parent_account": frappe.db.get_value("Account", chart_account("1740"), "parent_account"),
					"company": CHART_COMPANY,
					"root_type": "Liability",
					"account_type": "Tax",
					"account_currency": "EUR",
				}
			).insert()

	def settings(self, **values) -> None:
		if frappe.db.exists("Bank Posting Settings", CHART_COMPANY):
			frappe.delete_doc("Bank Posting Settings", CHART_COMPANY, force=True)
		frappe.get_doc({"doctype": "Bank Posting Settings", "company": CHART_COMPANY, **values}).insert()

	def test_the_tax_accounts_of_the_chart(self):
		for number, kind in (("1780", "Liability"), ("1776", "Liability"), ("1576", "Asset")):
			with self.subTest(number=number):
				values = frappe.db.get_value("Account", chart_account(number), ["account_type", "root_type"])
				self.assertEqual(tuple(values), ("Tax", kind))
		self.assertEqual(frappe.db.get_value("Account", chart_account("1740"), "account_type"), "Payable")

	def test_tax_liabilities_are_liability_accounts_and_nothing_else(self):
		accounts = [
			{"role": "wage_tax", "account": chart_account("1741")},
			{"role": "net_wages", "account": chart_account("1740")},
			{"role": "vat_prepayment", "account": chart_account("1780")},
		]
		self.settings(liabilities=json.dumps({"accounts": accounts}))
		read = site.load_settings(CHART_COMPANY)
		self.assertEqual(
			[item.account for item in read.liability_accounts], [item["account"] for item in accounts]
		)
		for values, text in (
			(
				{
					"liabilities": json.dumps(
						{"accounts": [{"role": "input_tax", "account": chart_account("1576")}]}
					)
				},
				"wrong root type",
			),
		):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError) as caught:
				self.settings(**values)
			self.assertIn(text, str(caught.exception))


SHARED_IBAN = "DE97123456780000000016"
SCOPED_IBAN = "DE70123456780000000017"
DISABLED_IBAN = "DE43123456780000000018"
LONELY_IBAN = "DE16123456780000000019"
HOLDING_SUPPLIER_IBAN = "DE86123456780000000020"
GROUP_CUSTOMER_IBAN = "DE59123456780000000021"
MERCHANT = "EXAMPLE-MERCHANT-7"


def supplier(name: str, **fields) -> str:
	return make("Supplier", name, {"supplier_name": name, "supplier_group": leaf("Supplier Group"), **fields})


def party_bank_account(party_type: str, party: str, label: str, **fields) -> str:
	"""A Bank Account of a party; its name follows ERPNext's naming from the account name and the bank."""
	return make(
		"Bank Account",
		f"{label} - {BANK}",
		{"account_name": label, "bank": BANK, "party_type": party_type, "party": party, **fields},
	)


class PartyFactsTest(AccountingSiteTestCase):
	"""The party of the counterparty from the Bank Accounts of the site's parties: found by one look-up on the
	indexed IBAN or account number, scoped to the row's company, and empty when no party or several carry it."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		other_company()
		supplier("Example Grouped Supplier")
		party_bank_account(
			"Supplier", "Example Grouped Supplier", "Grouped", iban="de97 1234 5678 0000 0000 16"
		)
		for name in ("Example Shared One", "Example Shared Two"):
			supplier(name)
			party_bank_account("Supplier", name, f"{name} shared", iban=SCOPED_IBAN)
		supplier("Example Disabled Supplier", disabled=1)
		party_bank_account("Supplier", "Example Disabled Supplier", "Disabled supplier", iban=DISABLED_IBAN)
		party_bank_account("Supplier", SUPPLIER, "Disabled account", iban=DISABLED_IBAN, disabled=1)
		holding_employee = frappe.db.get_value(
			"Employee", {"first_name": "Example", "company": OTHER_COMPANY}
		)
		if not holding_employee:
			holding_employee = (
				frappe.get_doc(
					{
						"doctype": "Employee",
						"first_name": "Example",
						"last_name": "Holding",
						"gender": "Male",
						"date_of_birth": "1990-01-01",
						"date_of_joining": "2020-01-01",
						"company": OTHER_COMPANY,
						"status": "Active",
					}
				)
				.insert()
				.name
			)
		party_bank_account("Employee", holding_employee, "Holding employee", iban=LONELY_IBAN)
		supplier(
			"Example Holding Supplier",
			is_internal_supplier=1,
			represents_company=OTHER_COMPANY,
			companies=[{"company": OTHER_COMPANY}],
		)
		party_bank_account(
			"Supplier", "Example Holding Supplier", "Holding supplier", iban=HOLDING_SUPPLIER_IBAN
		)
		make(
			"Customer",
			"Example Group Customer",
			{
				"customer_name": "Example Group Customer",
				"customer_group": leaf("Customer Group"),
				"territory": leaf("Territory"),
				"is_internal_customer": 1,
				"represents_company": OTHER_COMPANY,
				"companies": [{"company": COMPANY}],
			},
		)
		party_bank_account("Customer", "Example Group Customer", "Group customer", iban=GROUP_CUSTOMER_IBAN)
		supplier("Example Merchant")
		party_bank_account("Supplier", "Example Merchant", "Merchant", bank_account_no=MERCHANT)

	def party(self, **fields) -> tuple:
		facts = self.facts(transaction(GIRO, DAY, withdrawal=10, **fields))
		return tuple(facts.get(key, "unknown") for key in self.KEYS)

	KEYS = ("counterparty_party", "counterparty_party_type", "counterparty_party_count")

	def test_the_bank_account_indexes_are_installed(self):
		for field in ("iban", "bank_account_no"):
			with self.subTest(field=field):
				self.assertTrue(frappe.db.has_index("tabBank Account", f"{field}_index"))

	def test_the_party_whose_bank_account_carries_the_iban(self):
		self.assertEqual(self.party(bank_party_iban="de06 1234 5678 0000 0000 05"), (SUPPLIER, "Supplier", 1))
		self.assertEqual(
			self.party(bank_party_iban="DE06123456780000000005", bank_party_name="Someone Else"),
			(SUPPLIER, "Supplier", 1),
		)

	def test_an_iban_stored_in_groups_of_four(self):
		self.assertEqual(self.party(bank_party_iban=SHARED_IBAN), ("Example Grouped Supplier", "Supplier", 1))

	def test_several_parties_with_the_iban_name_none(self):
		self.assertEqual(self.party(bank_party_iban=SCOPED_IBAN), (None, "Supplier", 2))

	def test_disabled_parties_and_bank_accounts_do_not_count(self):
		self.assertEqual(self.party(bank_party_iban=DISABLED_IBAN), (None, None, 0))

	def test_an_employee_of_another_company_does_not_count(self):
		self.assertEqual(self.party(bank_party_iban=LONELY_IBAN), (None, None, 0))

	def test_an_internal_party_counts_for_the_companies_it_may_transact_with(self):
		self.assertEqual(self.party(bank_party_iban=HOLDING_SUPPLIER_IBAN), (None, None, 0))
		self.assertEqual(
			self.party(bank_party_iban=GROUP_CUSTOMER_IBAN), ("Example Group Customer", "Customer", 1)
		)

	def test_without_an_iban_the_account_number(self):
		self.assertEqual(
			self.party(bank_party_account_number="example-merchant-7"), ("Example Merchant", "Supplier", 1)
		)
		self.assertEqual(self.party(bank_party_account_number="EXAMPLE-MERCHANT-8"), (None, None, 0))

	def test_without_an_identifier_the_party_is_unknown(self):
		self.assertEqual(self.party(), ("unknown",) * 3)

	def test_sepa_identifiers_from_the_description(self):
		facts = self.facts(
			transaction(
				GIRO,
				DAY,
				withdrawal=10,
				description="Rent EREF: E2E-77 MREF: M-77 CRED: DE13ZZZ00000012345",
			)
		)
		self.assertEqual(
			(facts["end_to_end_reference"], facts["mandate_reference"], facts["creditor_id"]),
			("E2E-77", "M-77", "DE13ZZZ00000012345"),
		)
		self.assertEqual(facts["mandate_reference_source"], "description")


POSTING = MappingProxyType({"deposits": True, "withdrawals": True, "max_amount": Decimal(100)})
RETURN_TEXT = "RETOURE SEPA-LASTSCHRIFT EREF+C-2027-0042 MREF+M-0042 OAMT+44,63 COAM+3,00 SVWZ+Rueckgabe MD06"


class FixedAccountTest(AccountingSiteTestCase):
	"""A posting to the account of the rule and a returned direct debit: built from the account as the site holds it,
	executed, read back and undone as every Bank Entry of the pack."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_account("Items passed through", "Current Liabilities", "Liability")

	def test_a_fee_of_the_payment_service_by_its_event_code(self):
		name = transaction(SERVICE, DAY, withdrawal=2.1, transaction_type="T0006-fee", description="Fee")
		self.assertEqual(self.facts(name)["service_fee_row"], True)
		preview, out = self.run_action("bank.account_posting", name, account=account("Bank fees"), **POSTING)
		self.assertEqual(preview["checks"]["bank.account_allowed"]["code"], "account_allowed")
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Bank fees"), Decimal("2.1"), Decimal(0), None, DAY),
				(account("Payment service"), Decimal(0), Decimal("2.1"), None, DAY),
			],
		)
		self.assertEqual(frappe.db.get_value("Journal Entry", out["name"], "cheque_no"), name)
		self.undo("bank.account_posting", out, Decimal("2.1"))

	def test_a_deposit_is_credited_to_the_account(self):
		name = transaction(SERVICE, DAY, deposit=1.5, transaction_type="T0801", description="Cashback")
		_preview, out = self.run_action("bank.account_posting", name, account=account("Bank fees"), **POSTING)
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Bank fees"), Decimal(0), Decimal("1.5"), None, DAY),
				(account("Payment service"), Decimal("1.5"), Decimal(0), None, DAY),
			],
		)
		self.undo("bank.account_posting", out, Decimal("1.5"))

	def test_above_the_bound_a_person_confirms_and_it_posts(self):
		name = transaction(SERVICE, DAY, withdrawal=120, transaction_type="T0006-fee", description="Fee")
		preview = self.preview("bank.account_posting", name, account=account("Bank fees"), **POSTING)
		self.assertEqual(
			self.failed("bank.account_posting", preview), {"bank.amount_bound": "amount_above_bound"}
		)
		with acting_as(ACTOR):
			out = self.registry.action("bank.account_posting").execute(preview)
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		self.undo("bank.account_posting", out, Decimal(120))

	def test_an_account_the_rule_may_not_post_to_is_refused(self):
		name = transaction(GIRO, DAY, withdrawal=5, description="Something")
		for account_name, why in (
			(account("Value added tax"), "type"),
			(account("Savings"), "type"),
			(account("Net wages payable"), "type"),
			(group("Current Liabilities"), "group"),
			(account("Giro"), "type"),
			("No such account", "missing"),
		):
			with self.subTest(account=account_name):
				preview = self.preview("bank.account_posting", name, account=account_name, **POSTING)
				self.assertEqual(preview["checks"]["bank.account_allowed"]["params"]["why"], why)
				failed = self.failed("bank.account_posting", preview)
				self.assertEqual(failed["bank.account_allowed"], "account_not_allowed")
				with acting_as(ACTOR), self.assertRaises(site.Refused):
					self.registry.action("bank.account_posting").execute(preview)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal(5)))

	def test_a_disabled_account_is_refused(self):
		passed = account("Items passed through")
		name = transaction(GIRO, DAY, withdrawal=5, description="Something")
		frappe.db.set_value("Account", passed, "disabled", 1)
		try:
			preview = self.preview("bank.account_posting", name, account=passed, **POSTING)
		finally:
			frappe.db.set_value("Account", passed, "disabled", 0)
		self.assertEqual(preview["checks"]["bank.account_allowed"]["params"]["why"], "disabled")

	def test_a_direction_the_rule_does_not_post(self):
		name = transaction(GIRO, DAY, deposit=5, description="Something")
		preview = self.preview(
			"bank.account_posting", name, account=account("Bank fees"), withdrawals=True, max_amount=100
		)
		self.assertEqual(preview["reasons"][0]["code"], "direction_not_allowed")
		self.assertIsNone(preview["voucher"])

	def test_a_returned_direct_debit_is_proposed_split_and_posts_once_confirmed(self):
		name = transaction(
			GIRO,
			DAY,
			withdrawal=47.63,
			bank_party_iban=CUSTOMER_IBAN,
			transaction_type="Retoure",
			description=RETURN_TEXT,
		)
		passed = account("Items passed through")
		preview = self.preview("bank.direct_debit_return", name, account=passed)
		self.assertEqual(
			self.failed("bank.direct_debit_return", preview), {"bank.automatic_allowed": "proposed_return"}
		)
		with acting_as(ACTOR):
			out = self.registry.action("bank.direct_debit_return").execute(preview)
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Bank fees"), Decimal("3"), Decimal(0), None, DAY),
				(account("Giro"), Decimal(0), Decimal("47.63"), None, DAY),
				(passed, Decimal("44.63"), Decimal(0), None, DAY),
			],
		)
		self.undo("bank.direct_debit_return", out, Decimal("47.63"))
		without = self.preview("bank.direct_debit_return", name)
		self.assertEqual(
			(without["voucher"], without["reasons"][-1]["code"]), (None, "return_account_not_set")
		)

	def test_the_starter_rule_of_the_payment_service_fees_decides_an_invented_fee_row(self):
		from automatisierungsbote.core.conditions import Truth, compile_conditions
		from automatisierungsbote.packs.accounting.starter import starter_rules
		from automatisierungsbote.records.conditions import ConditionRow, to_conditions

		rules, _missing = starter_rules(site.load_settings(COMPANY), "ext")
		(rule,) = [rule for rule in rules if rule.case == "service_fees"]
		types = self.registry.fact_types("bank.transaction_submitted")
		conditions = compile_conditions(
			to_conditions(
				[ConditionRow(item.group, item.fact, item.operator, item.value) for item in rule.conditions],
				types,
			),
			types,
		)
		fee = transaction(
			SERVICE, DAY, withdrawal=0.35, transaction_type="T1107-fee", description="Refund fee"
		)
		payment = transaction(SERVICE, DAY, deposit=20, transaction_type="T0006", description="Payment")
		self.assertEqual(conditions.evaluate(self.facts(fee)).truth, Truth.TRUE)
		self.assertEqual(conditions.evaluate(self.facts(payment)).truth, Truth.FALSE)
		parameters = {key: value for key, value in rule.parameters.items() if key != "remark"}
		_preview, out = self.run_action("bank.account_posting", fee, **parameters)
		self.undo("bank.account_posting", out, Decimal("0.35"))

	def test_a_bank_entry_posted_by_hand_to_one_account_suggests_the_posting_to_it(self):
		name = transaction(GIRO, DAY, withdrawal=12, description="Something by hand")
		create_journal_entry_bts(
			name,
			reference_number=name,
			reference_date=DAY,
			posting_date=DAY,
			entry_type="Bank Entry",
			second_account=account("Wages"),
		)
		found = site.suggest(frappe.get_doc("Bank Transaction", name))
		self.assertEqual(found.action, "bank.account_posting")
		self.assertEqual(
			dict(found.parameters), {"account": account("Wages"), "deposits": False, "withdrawals": True}
		)
		other = transaction(GIRO, DAY, withdrawal=13, description="To the savings by hand")
		create_journal_entry_bts(
			other,
			reference_number=other,
			reference_date=DAY,
			posting_date=DAY,
			entry_type="Bank Entry",
			second_account=account("Value added tax"),
		)
		self.assertIsNone(site.suggest(frappe.get_doc("Bank Transaction", other)))


REFUND_IBAN = "DE86123456780000000020"
MUNICIPALITY_IBAN = "DE32123456780000000022"


class TaxOfficeIbanTest(AccountingSiteTestCase):
	"""The other IBANs of the tax office, suggested in the liabilities of the settings: the IBANs of the company's
	rows whose text reads as one of the tax office and that the payee of the wage tax does not have yet, in full; the chosen ones are added to that payee in the value returned, and nothing is saved."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		transaction(
			GIRO, DAY, deposit=120, bank_party_iban=REFUND_IBAN, description="Umsatzsteuer Sep.26 120,00"
		)
		transaction(
			GIRO,
			DAY,
			withdrawal=80,
			bank_party_iban=MUNICIPALITY_IBAN,
			description="Gewerbesteuer 15.08.2026",
		)

	def test_an_iban_of_a_tax_office_text_is_offered_in_full_and_trade_tax_alone_is_not(self):
		answer = bank_posting_settings.tax_office_iban_choices(COMPANY, liabilities_setting())
		offered = {item["iban"]: item for item in answer["ibans"]}
		self.assertEqual(
			{key: offered[REFUND_IBAN][key] for key in ("rows", "deposits", "withdrawals", "latest")},
			{"rows": 1, "deposits": 1, "withdrawals": 0, "latest": str(getdate(DAY))},
		)
		self.assertNotIn(MUNICIPALITY_IBAN, offered)
		self.assertNotIn(TAX_OFFICE_IBAN, offered)

	def test_the_chosen_iban_is_added_to_the_payee_of_the_wage_tax_and_nothing_is_saved(self):
		before = frappe.db.get_value("Bank Posting Settings", COMPANY, "liabilities")
		chosen = json.dumps([REFUND_IBAN])
		value = bank_posting_settings.apply_tax_office_ibans(COMPANY, liabilities_setting(), chosen)["value"]
		self.assertEqual(json.loads(value)["payees"][0]["ibans"], [TAX_OFFICE_IBAN, REFUND_IBAN])
		self.assertEqual(frappe.db.get_value("Bank Posting Settings", COMPANY, "liabilities"), before)
		with self.assertRaises(frappe.ValidationError):
			bank_posting_settings.apply_tax_office_ibans(
				COMPANY, liabilities_setting(), json.dumps([MUNICIPALITY_IBAN])
			)

	def test_without_a_payee_of_the_wage_tax_the_person_is_told_what_to_add(self):
		without = json.dumps({"accounts": [{"role": "wage_tax", "account": account("Wage tax payable")}]})
		for liabilities in (without, "{"):
			with self.subTest(liabilities=liabilities), self.assertRaises(frappe.ValidationError):
				bank_posting_settings.tax_office_iban_choices(COMPANY, liabilities)


class TaxAccountSuggestionTest(AccountingSiteTestCase):
	"""The suggestions for the accounts of the rule of the tax office: the account earlier rows of the tax office were
	posted to, the wage tax account of the settings, and accounts of the chart, each with why."""

	def test_history_and_the_settings_suggest_accounts_with_why(self):
		paid = getdate(DAY)
		month = getdate(add_days(paid.replace(day=1), -1))
		name = transaction(
			GIRO,
			DAY,
			withdrawal=50,
			bank_party_iban=TAX_OFFICE_IBAN,
			description=f"Umsatzsteuer {month.month:02d}/{month.year} 50,00",
		)
		create_journal_entry_bts(
			name,
			reference_number=name,
			reference_date=DAY,
			posting_date=DAY,
			entry_type="Bank Entry",
			second_account=account("Value added tax"),
		)
		role = "vat_prepayment_account" if month.year == paid.year else "vat_prior_year_account"
		found = site.tax_account_suggestions(COMPANY, [])
		self.assertIn(account("Value added tax"), [item.value for item in found[role]])
		self.assertEqual(found["wage_tax_account"][0].value, account("Wage tax payable"))
		answer = rules_module.parameter_suggestions("bank.tax_payment", COMPANY, "[]")["suggestions"]
		self.assertEqual(
			answer["wage_tax_account"][0],
			{
				"value": account("Wage tax payable"),
				"why": "The account of the wage tax in the liabilities of the Bank Posting Settings.",
			},
		)
		self.assertEqual(rules_module.parameter_suggestions("bank.fee", COMPANY, "[]"), {"suggestions": {}})


class IndexTest(IntegrationTestCase):
	"""The indexes the app makes are its own: making them again outside an install or a migrate, as after a sync of the
	table dropped them, records no Property Setter on ERPNext's DocTypes. Changing a table commits, so the class makes
	no data of its own that the commit would keep."""

	def test_making_the_indexes_again_records_no_property_setter(self):
		frappe.db.sql_ddl("alter table `tabBank Transaction` drop index if exists `bank_party_iban_index`")
		site.make_indexes()
		self.assertTrue(frappe.db.has_index("tabBank Transaction", "bank_party_iban_index"))
		for doctype in ("Bank Account", "Bank Transaction"):
			with self.subTest(doctype=doctype):
				self.assertFalse(
					frappe.db.exists("Property Setter", {"doc_type": doctype, "property": "search_index"})
				)


class WithoutBankboteTest(AccountingSiteTestCase):
	def test_without_bankbote_nothing_is_certain_and_nothing_is_posted(self):
		name = transaction(
			GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee 12/2026"
		)
		certain = self.preview("bank.fee", name, **FEE)
		with mock.patch.object(site, "bankbote", return_value=None):
			preview = self.preview("bank.fee", name, **FEE)
			self.assertEqual(preview["status"], "not certain")
			self.assertIsNone(preview["voucher"])
			self.assertEqual(preview["reasons"][-1]["code"], "bankbote_missing")
			with acting_as(ACTOR), self.assertRaises(site.Refused):
				self.registry.action("bank.fee").execute(certain)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.5")))

	def test_a_bankbote_of_another_interface_version_counts_as_missing(self):
		name = transaction(
			GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee 12/2026"
		)
		describe = frappe.get_attr("bankbote.interface.describe")
		with mock.patch("bankbote.interface.describe", return_value={**describe(), "interface": 2}):
			preview = self.preview("bank.fee", name, **FEE)
		self.assertEqual(
			(preview["status"], preview["reasons"][-1]["code"]), ("not certain", "bankbote_missing")
		)

	def test_a_voucher_bankbote_would_refuse_is_not_certain_when_decided(self):
		"""A row on hold in the workbench: the decision says so and goes to a person; nothing would fail later."""
		name = transaction(
			GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee 12/2026"
		)
		frappe.get_doc(
			{
				"doctype": "ToDo",
				"reference_type": "Bank Transaction",
				"reference_name": name,
				"allocated_to": "Administrator",
				"description": "Ask first",
				"status": "Open",
			}
		).insert(ignore_permissions=True)
		preview = self.preview("bank.fee", name, **FEE)
		self.assertEqual(preview["status"], "not certain")
		self.assertEqual(
			preview["reasons"][-1], {"code": "bankbote_refused", "params": {"refusal": "row_held"}}
		)
		self.assertTrue(preview["voucher"])
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action("bank.fee").execute(preview)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.5")))

	def test_what_bankbote_says_of_a_voucher_it_books_is_in_the_proposal_and_at_the_voucher(self):
		"""Bankbote books, and adds that the output tax of the payment is not transferred, for example: whoever confirms
		reads it before, and whoever opens the voucher afterwards."""
		answered = site._bankbote_answer
		text = "The output tax <of> this payment is not transferred."

		def answer(function, spec):
			return {**answered(function, spec), "notices": [{"code": "vat_not_transferred", "message": text}]}

		name = transaction(
			GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee 12/2026"
		)
		with mock.patch.object(site, "_bankbote_answer", answer):
			preview = self.preview("bank.fee", name, **FEE)
			self.assertEqual(preview["status"], "certain")
			self.assertEqual(preview["reasons"][-1], {"code": "bankbote_notice", "params": {"notice": text}})
			with acting_as(ACTOR):
				out = self.registry.action("bank.fee").execute(preview)
		(comment,) = frappe.get_all(
			"Comment",
			{"reference_doctype": out["doctype"], "reference_name": out["name"], "comment_type": "Info"},
			pluck="content",
		)
		self.assertIn("The output tax &lt;of&gt; this payment is not transferred.", comment)
		self.undo("bank.fee", out, Decimal("7.5"))


class CopyToBankboteTest(AccountingSiteTestCase):
	"""The one-time copy of the old bank-side values into Bankbote's settings, field by field through their own
	validation."""

	def test_a_value_bankbote_refuses_keeps_none_of_the_others_from_being_copied(self):
		patch = frappe.get_module("automatisierungsbote.patches.copy_bank_settings_to_bankbote")
		save_bank_settings(transit_account=None, transfer_window_days=5)
		try:
			copied, refused = patch.copy_company(
				{
					"name": COMPANY,
					"transit_account": account("Giro"),
					"transfer_window_days": 9,
					"fee_expense_account": account("Bank fees"),
					"sales_invoice_pattern": None,
					"purchase_invoice_pattern": "(RE)-\\d+",
				}
			)
			self.assertEqual(copied, ["transfer_window_days"])
			self.assertEqual(
				[item.split(" ", 1)[0] for item in refused], ["transit_account", "purchase_invoice_pattern"]
			)
			self.assertEqual(
				frappe.db.get_value("Reconciliation Settings", COMPANY, "transfer_window_days"), 9
			)
			self.assertFalse(frappe.db.get_value("Reconciliation Settings", COMPANY, "transit_account"))
		finally:
			save_bank_settings()


class NoBankboteSiteTest(IntegrationTestCase):
	"""On a site without Bankbote, as the leg of the CI without it has: the pack says that it needs Bankbote and posts
	nothing. Skipped where Bankbote is installed."""

	@classmethod
	def setUpClass(cls):
		if "bankbote" in frappe.get_installed_apps():
			raise unittest.SkipTest("runs only on a site without Bankbote")
		super().setUpClass()
		set_up_the_company()
		frappe.get_doc(settings_values()).insert()
		cls.registry = build(PACKS)

	def test_without_bankbote_the_pack_says_so_and_posts_nothing(self):
		name = transaction(GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee")
		document = frappe.get_doc("Bank Transaction", name)
		facts = self.registry.fact_provider("bank.transaction").provide(document)
		preview = self.registry.action("bank.fee").build(facts, {"rule": RULE, **FEE})
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual(preview["reasons"][-1]["code"], "bankbote_missing")
		self.assertIsNone(site.bankbote(site.BOOK_VOUCHER))
		self.assertFalse(site.load_settings(COMPANY).bank_settings_found)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.5")))
