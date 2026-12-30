"""Every voucher the accounting pack books is the voucher a person books for the same row in Bankbote's
Reconciliation Workbench, where the workbench offers it, and the voucher the pack's own builder made before it booked
through Bankbote: ERPNext's `create_bank_entry_and_reconcile` for a Bank Entry, `get_payment_entry` for the payment of
one invoice, and a Payment Entry made for the party with its references otherwise. Compared are the fields, the
rows with cost center, party, bank account, currency and exchange rate, the general ledger and the row of the Bank
Transaction that reconciles it; the remark is the rule's by design. The dates are fixed and the time is frozen."""

import json
from datetime import date
from decimal import Decimal

import frappe
from frappe.tests.classes.context_managers import freeze_time

from automatisierungsbote.tests import test_accounting_site as site_tests
from automatisierungsbote.tests.helpers import site_guard
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	BANK,
	BANK_IBAN,
	COMPANY,
	CUSTOMER,
	CUSTOMER_IBAN,
	EMPLOYEE_IBAN,
	FEE,
	GIRO,
	GIRO_IBAN,
	ITEM,
	PRICE_LIST,
	RETURN_TEXT,
	SAVINGS,
	SAVINGS_IBAN,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
	AccountingSiteTestCase,
	account,
	acting_as,
	employee,
	exact,
	iban,
	invoice,
	ledger,
	liabilities_setting,
	make_account,
	party_with_iban,
	save_settings,
	transaction,
)

setUpModule, tearDownModule = site_guard()

TODAY = "2027-02-01"
DAY = date(2027, 1, 20)
INVOICE_DAY = date(2027, 1, 10)
JOURNAL_FIELDS = (
	"company",
	"voucher_type",
	"posting_date",
	"cheque_no",
	"cheque_date",
	"multi_currency",
	"docstatus",
)
PAYMENT_FIELDS = (
	"company",
	"payment_type",
	"posting_date",
	"party_type",
	"party",
	"paid_from",
	"paid_to",
	"paid_from_account_currency",
	"paid_to_account_currency",
	"source_exchange_rate",
	"target_exchange_rate",
	"paid_amount",
	"received_amount",
	"unallocated_amount",
	"reference_no",
	"reference_date",
	"bank_account",
	"cost_center",
	"mode_of_payment",
	"docstatus",
)


def shape(doctype: str, name: str) -> dict:
	"""The voucher without its name, its remark and what only the time of its making sets."""
	doc = frappe.get_doc(doctype, name)
	if doctype == "Journal Entry":
		fields = JOURNAL_FIELDS
		rows = sorted(
			(
				row.account,
				exact(row.debit_in_account_currency),
				exact(row.credit_in_account_currency),
				row.party_type or "",
				row.party or "",
				row.cost_center or "",
				row.bank_account or "",
				row.account_currency or "",
				exact(row.exchange_rate),
			)
			for row in doc.accounts
		)
	else:
		fields = PAYMENT_FIELDS
		rows = sorted(
			(row.reference_doctype, row.reference_name, row.payment_term or "", exact(row.allocated_amount))
			for row in doc.references
		)
	reconciled = sorted(
		(row.payment_document, exact(row.allocated_amount))
		for row in frappe.get_all(
			"Bank Transaction Payments",
			filters={"payment_entry": name, "payment_document": doctype},
			fields=["payment_document", "allocated_amount"],
		)
	)
	return {
		"fields": {field: doc.get(field) for field in fields},
		"rows": rows,
		"gl": sorted(ledger(doctype, name)),
		"reconciled": reconciled,
	}


class SameVoucherCase(AccountingSiteTestCase):
	"""What the comparisons share; it holds no tests of its own."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("Fiscal Year", {"year_start_date": "2027-01-01"}):
			frappe.get_doc(
				{
					"doctype": "Fiscal Year",
					"year": "Example 2027",
					"year_start_date": "2027-01-01",
					"year_end_date": "2027-12-31",
				}
			).insert()

	def setUp(self):
		super().setUp()
		self.enterContext(freeze_time(TODAY))
		save_settings(start_date=date(2027, 1, 1))
		self.addCleanup(save_settings)

	def rule(self, action: str, name: str, **parameters) -> dict:
		"""The voucher a rule posts for the row: the preview executed as the acting user."""
		preview = self.preview(action, name, **parameters)
		self.assertTrue(preview["voucher"], preview["reasons"])
		with acting_as(ACTOR):
			out = self.registry.action(action).execute(preview)
		return shape(out["doctype"], out["name"])

	def taken_back(self, make) -> dict:
		frappe.db.savepoint("same_voucher")
		try:
			return make()
		finally:
			frappe.db.rollback(save_point="same_voucher")

	def by_hand(self, name: str, kind: str, choice: dict | None = None) -> dict:
		"""What a person books for the row in Bankbote's workbench, taken back again."""
		preview_of = frappe.get_attr("bankbote.reconciliation.api.preview")
		post = frappe.get_attr("bankbote.reconciliation.api.post")
		row = frappe.get_attr("bankbote.reconciliation.api.row")

		def make():
			with acting_as(ACTOR):
				shown = preview_of(name, kind, json.dumps(choice or {}))
				self.assertNotIn("ok", shown, shown)
				answer = post(
					name, kind, json.dumps(choice or {}), shown["preview_digest"], row(name)["row_version"]
				)
			self.assertTrue(answer["ok"], answer)
			return shape(answer["voucher"]["doctype"], answer["voucher"]["name"])

		return self.taken_back(make)

	def by_bank_entry(self, name: str, action: str, **parameters) -> dict:
		"""The Bank Entry the pack's own builder made: ERPNext's create_bank_entry_and_reconcile with the lines of the
		preview, taken back again."""
		create = frappe.get_attr(
			"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.create_bank_entry_and_reconcile"
		)
		preview = self.preview(action, name, **parameters)
		voucher = preview["voucher"]
		self.assertTrue(voucher, preview["reasons"])

		def make():
			entries = [
				{
					key: value
					for key, value in {
						"account": line["account"],
						"debit": float(line["debit"]),
						"credit": float(line["credit"]),
						"party_type": line["party_type"],
						"party": line["party"],
						"bank_account": line["bank_account"],
					}.items()
					if value is not None
				}
				for line in voucher["lines"]
			]
			with acting_as(ACTOR):
				created = create(
					bank_transaction_name=voucher["bank_transaction"],
					cheque_date=voucher["cheque_date"],
					posting_date=voucher["posting_date"],
					cheque_no=voucher["cheque_no"],
					entries=entries,
					user_remark=voucher["user_remark"],
					voucher_type=voucher["voucher_type"],
				)
			return shape("Journal Entry", created["journal_entry"].name)

		return self.taken_back(make)

	def by_invoice_payment(self, name: str) -> dict:
		"""The Payment Entry the pack's own builder made for one invoice: ERPNext's get_payment_entry."""
		get_payment_entry = frappe.get_attr(
			"erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry"
		)
		reconcile = frappe.get_attr(
			"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.reconcile_vouchers"
		)
		voucher = self.preview("bank.invoice_payment", name)["voucher"]

		def make():
			paid = float(voucher["paid_amount"])
			with acting_as(ACTOR):
				entry = get_payment_entry(
					voucher["invoice_doctype"],
					voucher["invoice"],
					party_amount=paid,
					bank_account=voucher["bank_ledger_account"],
					bank_amount=paid,
					reference_date=voucher["reference_date"],
				)
				entry.posting_date = voucher["posting_date"]
				entry.reference_no = voucher["reference_no"]
				entry.bank_account = voucher["bank_account"]
				entry.references[0].allocated_amount = float(voucher["allocated_amount"])
				entry.insert()
				entry.submit()
				reconcile(
					voucher["bank_transaction"],
					json.dumps(
						[{"payment_doctype": "Payment Entry", "payment_name": entry.name, "amount": paid}]
					),
					is_new_voucher=True,
				)
			return shape("Payment Entry", entry.name)

		return self.taken_back(make)

	def by_party_payment(self, name: str, action: str, **parameters) -> dict:
		"""The Payment Entry the pack's own builder made for a party, with a reference per invoice."""
		get_party_account = frappe.get_attr("erpnext.accounts.party.get_party_account")
		reconcile = frappe.get_attr(
			"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.reconcile_vouchers"
		)
		preview = self.preview(action, name, **parameters)
		voucher = preview["voucher"]
		self.assertTrue(voucher, preview["reasons"])

		def make():
			paid = float(voucher["paid_amount"])
			receive = voucher["payment_type"] == "Receive"
			party_account = get_party_account(voucher["party_type"], voucher["party"], voucher["company"])
			with acting_as(ACTOR):
				entry = frappe.new_doc("Payment Entry")
				entry.update(
					{
						"payment_type": voucher["payment_type"],
						"company": voucher["company"],
						"posting_date": voucher["posting_date"],
						"party_type": voucher["party_type"],
						"party": voucher["party"],
						"paid_from": party_account if receive else voucher["bank_ledger_account"],
						"paid_to": voucher["bank_ledger_account"] if receive else party_account,
						"paid_amount": paid,
						"received_amount": paid,
						"source_exchange_rate": 1,
						"target_exchange_rate": 1,
						"reference_no": voucher["reference_no"],
						"reference_date": voucher["reference_date"],
						"bank_account": voucher["bank_account"],
					}
				)
				for item in voucher["references"]:
					entry.append(
						"references",
						{
							"reference_doctype": item["invoice_doctype"],
							"reference_name": item["invoice"],
							"allocated_amount": float(item["allocated_amount"]),
						},
					)
				entry.insert()
				entry.submit()
				reconcile(
					voucher["bank_transaction"],
					json.dumps(
						[{"payment_doctype": "Payment Entry", "payment_name": entry.name, "amount": paid}]
					),
					is_new_voucher=True,
				)
			return shape("Payment Entry", entry.name)

		return self.taken_back(make)

	def assert_same(self, rule: dict, *others: dict) -> None:
		for other in others:
			self.assertEqual(rule, other)


class SameVoucherTest(SameVoucherCase):
	# Bank Entries

	def test_a_bank_fee(self):
		name = transaction(
			GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee 01/2027"
		)
		hand, main = self.by_hand(name, "bank_fee"), self.by_bank_entry(name, "bank.fee", **FEE)
		self.assert_same(self.rule("bank.fee", name, **FEE), hand, main)

	def test_interest(self):
		name = transaction(GIRO, DAY, deposit=3.2, bank_party_name=BANK, description="Interest credit")
		parameters = {"phrases": ["interest credit"], "max_amount": Decimal(20)}
		hand = self.by_hand(name, "bank_entry", {"account": account("Interest received")})
		main = self.by_bank_entry(name, "bank.interest", **parameters)
		self.assert_same(self.rule("bank.interest", name, **parameters), hand, main)

	def test_a_transfer_leg(self):
		name = transaction(GIRO, DAY, withdrawal=400, bank_party_iban=SAVINGS_IBAN, description="To savings")
		transaction(SAVINGS, DAY, deposit=400, bank_party_iban=GIRO_IBAN, description="From giro")
		hand, main = self.by_hand(name, "transfer_leg"), self.by_bank_entry(name, "bank.transfer_leg")
		self.assert_same(self.rule("bank.transfer_leg", name), hand, main)

	def test_a_liability_with_a_party_on_a_payable_account(self):
		person = employee()
		save_settings(start_date=date(2027, 1, 1), liabilities=liabilities_setting(person))
		site_tests.LiabilityPaymentTest.post_liability(
			self, account("Net wages payable"), 2000, "Employee", person, INVOICE_DAY
		)
		name = transaction(GIRO, DAY, withdrawal=2000, bank_party_iban=EMPLOYEE_IBAN, description="Wages")
		main = self.by_bank_entry(name, "bank.liability_payment")
		self.assert_same(self.rule("bank.liability_payment", name), main)

	def test_wage_tax_on_a_liability_account_of_type_tax(self):
		wage_tax = account("Wage and church tax payable")
		save_settings(start_date=date(2027, 1, 1), liabilities=liabilities_setting(wage_tax=wage_tax))
		site_tests.LiabilityPaymentTest.post_liability(self, wage_tax, 640, day=INVOICE_DAY)
		name = transaction(
			GIRO, DAY, withdrawal=640, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
		)
		main = self.by_bank_entry(name, "bank.liability_payment")
		self.assert_same(self.rule("bank.liability_payment", name), main)

	def test_a_liability_with_a_party_on_a_liability_account_that_is_no_payable(self):
		"""A payee party on a plain liability account, as for a tax office or a health insurance fund."""
		tax_office = "Example Tax Office"
		party_with_iban("Supplier", tax_office, iban(31))
		wage_tax = account("Wage tax payable")
		setting = json.loads(liabilities_setting())
		setting["payees"][0]["party"] = tax_office
		save_settings(start_date=date(2027, 1, 1), liabilities=json.dumps(setting))
		site_tests.LiabilityPaymentTest.post_liability(
			self, wage_tax, 310, "Supplier", tax_office, INVOICE_DAY
		)
		name = transaction(
			GIRO, DAY, withdrawal=310, bank_party_iban=TAX_OFFICE_IBAN, description="Lohnsteuer"
		)
		main = self.by_bank_entry(name, "bank.liability_payment")
		self.assert_same(self.rule("bank.liability_payment", name), main)

	def test_a_returned_direct_debit_split_into_the_collection_and_the_fee(self):
		passed = make_account("Items passed through", "Current Liabilities", "Liability")
		name = transaction(
			GIRO,
			DAY,
			withdrawal=47.63,
			bank_party_iban=CUSTOMER_IBAN,
			transaction_type="Retoure",
			description=RETURN_TEXT,
		)
		main = self.by_bank_entry(name, "bank.direct_debit_return", account=passed)
		self.assert_same(self.rule("bank.direct_debit_return", name, account=passed), main)

	# Payment Entries

	def test_a_sales_invoice(self):
		number = site_tests.InvoicePaymentTest.sales_invoice(self, 1190)
		name = transaction(
			GIRO, DAY, deposit=1190, bank_party_iban=CUSTOMER_IBAN, description=f"Payment {number}"
		)
		hand = self.by_hand(
			name, "pay_invoices", {"invoices": [{"doctype": "Sales Invoice", "name": number}]}
		)
		main = self.by_invoice_payment(name)
		self.assert_same(self.rule("bank.invoice_payment", name), hand, main)

	def test_a_sales_invoice_on_a_receivable_account_other_than_the_default(self):
		default = frappe.db.get_value("Company", COMPANY, "default_receivable_account")
		parent = frappe.db.get_value("Account", default, "parent_account")
		special = frappe.db.get_value("Account", {"account_name": "Debtors special", "company": COMPANY})
		if not special:
			special = (
				frappe.get_doc(
					{
						"doctype": "Account",
						"company": COMPANY,
						"account_name": "Debtors special",
						"parent_account": parent,
						"root_type": "Asset",
						"account_type": "Receivable",
						"account_currency": "EUR",
					}
				)
				.insert()
				.name
			)
		document = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": COMPANY,
				"customer": CUSTOMER,
				"debit_to": special,
				"posting_date": INVOICE_DAY,
				"set_posting_time": 1,
				"due_date": DAY,
				"currency": "EUR",
				"selling_price_list": PRICE_LIST,
				"items": [{"item_code": ITEM, "qty": 1, "rate": 450, "income_account": account("Sales")}],
			}
		).insert()
		document.submit()
		name = transaction(
			GIRO, DAY, deposit=450, bank_party_iban=CUSTOMER_IBAN, description=f"Payment {document.name}"
		)
		choice = {"invoices": [{"doctype": "Sales Invoice", "name": document.name}]}
		hand = self.by_hand(name, "pay_invoices", choice)
		main = self.by_invoice_payment(name)
		found = self.rule("bank.invoice_payment", name)
		self.assertEqual(found["fields"]["paid_from"], special)
		self.assert_same(found, hand, main)

	def test_a_purchase_invoice_paid_to_the_supplier(self):
		number = site_tests.InvoicePaymentTest.purchase_invoice(self, 119, "INV-2027-88")
		name = transaction(
			GIRO, DAY, withdrawal=119, bank_party_iban=SUPPLIER_IBAN, description="INV-2027-88"
		)
		hand = self.by_hand(
			name, "pay_invoices", {"invoices": [{"doctype": "Purchase Invoice", "name": number}]}
		)
		main = self.by_invoice_payment(name)
		self.assert_same(self.rule("bank.invoice_payment", name), hand, main)

	def test_a_party_paid_for_two_invoices(self):
		supplier = "Example Same Voucher Supplies"
		account_iban = party_with_iban("Supplier", supplier, iban(2051))
		first = invoice("Supplier", supplier, 60, INVOICE_DAY, "SV-1001")
		second = invoice("Supplier", supplier, 40, INVOICE_DAY, "SV-1002")
		name = transaction(
			GIRO, DAY, withdrawal=100, bank_party_iban=account_iban, description="SV-1001 SV-1002"
		)
		choice = {
			"invoices": [
				{"doctype": "Purchase Invoice", "name": first},
				{"doctype": "Purchase Invoice", "name": second},
			]
		}
		hand = self.by_hand(name, "pay_invoices", choice)
		main = self.by_party_payment(name, "bank.party_payment")
		self.assert_same(self.rule("bank.party_payment", name), hand, main)

	def test_a_customer_paid_on_account_without_an_invoice_the_rest_with_the_party(self):
		customer = "Example Same Voucher Customer"
		account_iban = party_with_iban("Customer", customer, iban(2052))
		name = transaction(GIRO, DAY, deposit=80, bank_party_iban=account_iban, description="Advance")
		parameters = {"allow_on_account": True}
		main = self.by_party_payment(name, "bank.party_payment", **parameters)
		self.assert_same(self.rule("bank.party_payment", name, **parameters), main)


class TaxPaymentSameVoucherTest(SameVoucherCase):
	"""The payment to and the refund from the tax office, the one voucher whose lines declare settlements: the same
	voucher as the pack's own builder made, also where one VAT account is the account of the tax templates."""

	ACTION = "bank.tax_payment"
	TEXT = "StNr 000/000/00000 Lohnsteuer 12/2026 300,00 Umsatzsteuer 12/2026 700,00 Säumniszuschläge Dez.26 7,00"

	def accounts(self, **changes) -> dict:
		return {
			"wage_tax_account": make_account("Wage tax direct", "Current Liabilities", "Liability"),
			"vat_prepayment_account": account("Value added tax"),
			"vat_prior_year_account": account("Value added tax"),
			"vat_earlier_years_account": make_account("VAT earlier years", "Duties and Taxes", "Liability"),
			"trade_tax_account": account("Trade tax"),
			"late_payment_charge_account": make_account(
				"Late payment charges", "Indirect Expenses", "Expense"
			),
			**changes,
		}

	def one_vat_account_of_the_templates(self) -> None:
		frappe.get_doc(
			{
				"doctype": "Sales Taxes and Charges Template",
				"title": "Example VAT 19",
				"company": COMPANY,
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": account("Value added tax"),
						"description": "VAT 19 %",
						"rate": 19,
					}
				],
			}
		).insert()

	def payment(self) -> str:
		return transaction(GIRO, DAY, withdrawal=1007, bank_party_iban=TAX_OFFICE_IBAN, description=self.TEXT)

	def refund(self) -> str:
		return transaction(
			GIRO,
			DAY,
			deposit=75,
			bank_party_iban=TAX_OFFICE_IBAN,
			description="Erstattung Umsatzsteuer 2026 75,00",
		)

	def compare(self, name: str, **parameters) -> None:
		main = self.by_bank_entry(name, self.ACTION, **parameters)
		self.assert_same(self.rule(self.ACTION, name, **parameters), main)

	def test_a_vat_prepayment_with_a_late_payment_charge_and_wage_tax(self):
		self.compare(self.payment(), **self.accounts())

	def test_a_refund_from_the_tax_office(self):
		self.compare(self.refund(), **self.accounts())

	def test_the_same_where_one_vat_account_is_the_account_of_the_tax_templates(self):
		self.one_vat_account_of_the_templates()
		self.compare(self.payment(), **self.accounts())
		self.compare(self.refund(), **self.accounts())

	def test_wage_tax_posted_with_the_tax_office_as_its_party(self):
		tax_office = "Example Tax Office"
		party_with_iban("Supplier", tax_office, iban(31))
		payroll = make_account("Wage tax of the payroll", "Current Liabilities", "Liability")
		liabilities = {
			"accounts": [{"role": "wage_tax", "account": payroll}],
			"payees": [{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN], "party": tax_office}],
		}
		save_settings(start_date=date(2027, 1, 1), liabilities=json.dumps(liabilities))
		site_tests.LiabilityPaymentTest.post_liability(
			self, payroll, 320, "Supplier", tax_office, date(2026, 12, 31)
		)
		name = transaction(
			GIRO,
			DAY,
			withdrawal=1000,
			bank_party_iban=TAX_OFFICE_IBAN,
			description="Lohnsteuer 12/2026 320,00 Umsatzsteuer 12/2026 680,00",
		)
		self.compare(name, **self.accounts(wage_tax_account=payroll))

	def test_a_payment_with_a_trade_tax_line_on_an_expense_account_of_type_tax_is_refused_as_before(self):
		"""The pack's own check of tax lines refuses an expense account of type Tax as the account of the trade tax, as
		it did before it booked through Bankbote: no voucher is made on either path."""
		name = transaction(
			GIRO,
			DAY,
			withdrawal=1000,
			bank_party_iban=TAX_OFFICE_IBAN,
			description="Umsatzsteuer 12/2026 700,00 Gewerbesteuer IV.Vj.26 300,00",
		)
		preview = self.preview(self.ACTION, name, **self.accounts())
		self.assertEqual(self.failed(self.ACTION, preview).get("bank.no_tax_line"), "tax_line")
		with acting_as(ACTOR), self.assertRaises(site_tests.site.Refused):
			self.registry.action(self.ACTION).execute(preview)
		self.assertEqual(site_tests.transaction_state(name), ("Unreconciled", Decimal(1000)))

	def test_a_payment_with_a_trade_tax_line_on_a_liability_account(self):
		trade_tax = make_account("Trade tax payable", "Duties and Taxes", "Liability", "Tax")
		name = transaction(
			GIRO,
			DAY,
			withdrawal=1000,
			bank_party_iban=TAX_OFFICE_IBAN,
			description="Umsatzsteuer 12/2026 700,00 Gewerbesteuer IV.Vj.26 300,00",
		)
		self.compare(name, **self.accounts(trade_tax_account=trade_tax))

	def test_a_refund_together_with_a_charge(self):
		name = transaction(
			GIRO,
			DAY,
			deposit=105,
			bank_party_iban=TAX_OFFICE_IBAN,
			description="Erstattung Umsatzsteuer 2026 100,00 Säumniszuschläge Dez.26 5,00",
		)
		self.compare(name, **self.accounts())
