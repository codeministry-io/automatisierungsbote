"""The reads of the documents pack on an ERPNext site: the suppliers with their VAT IDs and Bank Accounts, the lines
of their submitted Purchase Invoices, and what the pack proposes for the master data. Nothing is written: the
suppliers and their Bank Accounts are as they were after each read. All names are invented; every IBAN has valid
check digits."""

from decimal import Decimal

import frappe
from frappe.utils import add_days, getdate

from automatisierungsbote.packs.documents import chain_site, documents_site, site_values
from automatisierungsbote.packs.documents.history import (
	IBAN_FIELD,
	NO_TAX,
	VAT_ID_FIELD,
	MasterDataProposal,
	summarise,
)
from automatisierungsbote.packs.documents.supplier import MatchReason, SupplierReading
from automatisierungsbote.tests import documents_files as invented
from automatisierungsbote.tests.helpers import site_guard
from automatisierungsbote.tests.test_accounting_site import (
	ABBR,
	BANK,
	COMPANY,
	DAY,
	ITEM,
	AccountingSiteTestCase,
	account,
	iban,
	leaf,
	make,
	make_account,
)

setUpModule, tearDownModule = site_guard()

SUPPLIES = "Example Documents Supplies GmbH"
PAPER = "Beispiel Papier Handel AG"
TWIN_A, TWIN_B = "Example Twin Alpha Ltd", "Example Twin Beta Ltd"
BARE = "Example Bare Services Ltd"
VAT_SUPPLIES, VAT_PAPER, VAT_TWIN = "DE811111111", "DE822222222", "DE833333333"
TEMPLATE = f"Example Input Tax 19 - {ABBR}"


def supplier(name: str, **values) -> str:
	return make("Supplier", name, {"supplier_name": name, "supplier_group": leaf("Supplier Group"), **values})


def bank_account(party: str, number: int) -> str:
	return make(
		"Bank Account",
		f"{party} {number} - {BANK}",
		{
			"account_name": f"{party} {number}",
			"bank": BANK,
			"party_type": "Supplier",
			"party": party,
			"iban": iban(number),
		},
	)


def tax_template() -> str:
	if not frappe.db.exists("Purchase Taxes and Charges Template", TEMPLATE):
		frappe.get_doc(
			{
				"doctype": "Purchase Taxes and Charges Template",
				"title": "Example Input Tax 19",
				"company": COMPANY,
				"taxes": [
					{
						"category": "Total",
						"add_deduct_tax": "Add",
						"charge_type": "On Net Total",
						"account_head": account("Value added tax"),
						"description": "Input tax",
						"rate": 19,
					}
				],
			}
		).insert()
	return TEMPLATE


LOCALISED_TEMPLATE = f"Example Localised Input Tax - {ABBR}"
LOCALISED_REVERSE = f"Example Localised Reverse Charge - {ABBR}"


def localised_company() -> dict[str, str]:
	"""The setup of ERPNext's German localisation in the test company: templates whose rows name the tax accounts and
	have no rate (the rate lies in the account), and an item tax template per rate that maps every tax account of the
	templates to its rate. A domestic template and a reverse charge template (input tax added, tax owed deducted).
	Returns the names of the item tax templates by rate."""
	accounts = {
		"input19": (19, "Example Input Tax 19 Localised"),
		"input7": (7, "Example Input Tax 7 Localised"),
		"rc_in19": (19, "Example Input Tax 13b 19 Localised"),
		"rc_in7": (7, "Example Input Tax 13b 7 Localised"),
		"rc_out19": (19, "Example Tax Owed 13b 19 Localised"),
		"rc_out7": (7, "Example Tax Owed 13b 7 Localised"),
	}
	named = {}
	for key, (rate, title) in accounts.items():
		named[key] = make_account(title, "Duties and Taxes", "Liability", "Tax")
		frappe.db.set_value("Account", named[key], "tax_rate", rate)
	for name, title, rows in (
		(LOCALISED_TEMPLATE, "Example Localised Input Tax", (("Add", "input19"), ("Add", "input7"))),
		(
			LOCALISED_REVERSE,
			"Example Localised Reverse Charge",
			(("Add", "rc_in19"), ("Add", "rc_in7"), ("Deduct", "rc_out19"), ("Deduct", "rc_out7")),
		),
	):
		if not frappe.db.exists("Purchase Taxes and Charges Template", name):
			frappe.get_doc(
				{
					"doctype": "Purchase Taxes and Charges Template",
					"title": title,
					"company": COMPANY,
					"taxes": [
						{
							"category": "Total",
							"add_deduct_tax": effect,
							"charge_type": "On Net Total",
							"account_head": named[key],
							"description": "Tax",
							"rate": 0,
						}
						for effect, key in rows
					],
				}
			).insert()
	found = {}
	for rate in (19, 7, 0):
		title = f"Example {rate} %"
		name = f"{title} - {ABBR}"
		if not frappe.db.exists("Item Tax Template", name):
			frappe.get_doc(
				{
					"doctype": "Item Tax Template",
					"title": title,
					"company": COMPANY,
					"taxes": [
						{"tax_type": named[key], "tax_rate": rate if rate == account_rate else 0}
						for key, (account_rate, _title) in accounts.items()
					],
				}
			).insert()
		found[str(rate)] = name
	return found


def purchase_invoice(
	party: str, bill_date, lines: list[tuple[str, int]], taxed: bool = False, **values
) -> str:
	"""A submitted Purchase Invoice with one line per (expense account, net amount)."""
	document = {
		"doctype": "Purchase Invoice",
		"company": COMPANY,
		"supplier": party,
		"currency": "EUR",
		"set_posting_time": 1,
		"posting_date": bill_date,
		"bill_date": bill_date,
		"due_date": add_days(bill_date, 30),
		"items": [
			{
				"item_code": ITEM,
				"item_name": f"Line {index}",
				"qty": 1,
				"rate": rate,
				"expense_account": expense,
			}
			for index, (expense, rate) in enumerate(lines, 1)
		],
		**values,
	}
	if taxed:
		document["taxes_and_charges"] = tax_template()
		document["taxes"] = [
			{
				"category": "Total",
				"add_deduct_tax": "Add",
				"charge_type": "On Net Total",
				"account_head": account("Value added tax"),
				"description": "Input tax",
				"rate": 19,
			}
		]
	invoice = frappe.get_doc(document).insert()
	invoice.submit()
	return invoice.name


def file_of(content: bytes, **values) -> str:
	"""A private File of the content, in Home unless it is attached to a record."""
	return (
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "beleg.pdf",
				"content": content,
				"is_private": 1,
				**({} if values.get("attached_to_doctype") else {"folder": "Home"}),
				**values,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def journal_entry(debit: str, credit: str, amount: int, submit: bool = True) -> str:
	"""A Journal Entry of the company over one amount from one account to another."""
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"company": COMPANY,
			"posting_date": DAY,
			"accounts": [
				{"account": debit, "debit_in_account_currency": amount},
				{"account": credit, "credit_in_account_currency": amount},
			],
		}
	).insert()
	if submit:
		entry.submit()
	return entry.name


class DocumentsSiteTest(AccountingSiteTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.office = make_account(
			"Documents office supplies", "Indirect Expenses", "Expense", "Expense Account"
		)
		cls.post = make_account("Documents postage", "Indirect Expenses", "Expense", "Expense Account")
		supplier(SUPPLIES, tax_id=VAT_SUPPLIES)
		supplier(PAPER)
		supplier(TWIN_A, tax_id=VAT_TWIN)
		supplier(TWIN_B, tax_id=VAT_TWIN)
		supplier(BARE)
		for party, number in ((SUPPLIES, 7101), (PAPER, 7102)):
			bank_account(party, number)
		cls.ibans = {SUPPLIES: iban(7101), PAPER: iban(7102)}

	def snapshot(self) -> list:
		return [
			frappe.get_all(doctype, fields=["name", "modified"], order_by="name")
			for doctype in ("Supplier", "Bank Account")
		]

	def match(self, **reading):
		return documents_site.find_supplier(SupplierReading(**reading))

	def test_the_vat_id_finds_the_supplier(self):
		found = self.match(vat_ids=(VAT_SUPPLIES,))
		self.assertEqual((found.supplier, found.reason), (SUPPLIES, MatchReason.VAT_ID))

	def test_the_iban_of_a_bank_account_finds_the_supplier(self):
		found = self.match(account_numbers=(self.ibans[PAPER],))
		self.assertEqual((found.supplier, found.reason), (PAPER, MatchReason.ACCOUNT_NUMBER))

	def test_the_name_finds_the_supplier(self):
		found = self.match(name="Beispiel Papier Handel")
		self.assertEqual((found.supplier, found.reason), (PAPER, MatchReason.NAME))

	def test_a_vat_id_of_two_suppliers_is_ambiguous(self):
		found = self.match(vat_ids=(VAT_TWIN,))
		self.assertEqual((found.supplier, found.reason), (None, MatchReason.AMBIGUOUS))
		self.assertEqual(found.candidates, (TWIN_A, TWIN_B))

	def test_a_disabled_supplier_is_not_found(self):
		name = supplier("Example Retired Ltd", tax_id="DE844444444")
		frappe.db.set_value("Supplier", name, "disabled", 1)
		self.assertIsNone(self.match(vat_ids=("DE844444444",)).supplier)

	def test_the_lines_of_submitted_invoices_are_read_per_line(self):
		purchase_invoice(SUPPLIES, DAY, [(self.office, 10), (self.post, 5)], taxed=True)
		purchase_invoice(SUPPLIES, add_days(DAY, 5), [(self.office, 20)])
		lines = documents_site.booked_lines(SUPPLIES, COMPANY)
		self.assertEqual(
			[(line.account, line.tax_case, line.net, line.text) for line in lines],
			[
				(self.office, TEMPLATE, Decimal("10.00"), "Line 1"),
				(self.post, TEMPLATE, Decimal("5.00"), "Line 2"),
				(self.office, NO_TAX, Decimal("20.00"), "Line 1"),
			],
		)
		self.assertEqual([line.posted for line in lines][:2], [DAY, DAY])
		found = summarise(lines, add_days(DAY, 6))
		self.assertEqual(
			(found.earlier_lines, found.latest_tax_case, found.split_over_accounts), (3, NO_TAX, True)
		)

	def test_the_lines_of_the_latest_invoices_of_the_company_are_read_oldest_first(self):
		purchase_invoice(PAPER, add_days(DAY, -3), [(self.office, 7), (self.post, 2)])
		purchase_invoice(PAPER, add_days(DAY, -2), [(self.office, 8)])
		lines = documents_site.company_lines(COMPANY, 5000)
		self.assertEqual([line.posted for line in lines], sorted(line.posted for line in lines))
		latest = documents_site.company_lines(COMPANY, 1)
		self.assertEqual(len({line.document for line in latest}), 1)
		self.assertEqual(latest[-1].posted, max(line.posted for line in lines))

	def test_a_purchase_invoice_that_is_not_cancelled_is_seen_by_the_number_the_supplier_printed(self):
		name = purchase_invoice(PAPER, DAY, [(self.office, 10)], bill_no="RE-SEEN-1")
		unnumbered = purchase_invoice(PAPER, DAY, [(self.office, 12)])
		seen = {item.ref: item for item in documents_site.seen_documents(COMPANY)}
		self.assertEqual((seen[name].number, seen[name].document_type), ("RE-SEEN-1", "invoice"))
		self.assertIn(f"supplier:{PAPER}", seen[name].sellers)
		self.assertEqual(seen[unnumbered].number, "")
		self.assertEqual(
			(seen[unnumbered].day, seen[unnumbered].gross),
			(
				getdate(DAY),
				Decimal(str(frappe.db.get_value("Purchase Invoice", unnumbered, "grand_total"))).quantize(
					Decimal("0.01")
				),
			),
		)

	def test_a_file_attached_to_a_posted_invoice_or_journal_entry_names_that_document(self):
		for doctype, make_one in (
			("Purchase Invoice", lambda: purchase_invoice(PAPER, DAY, [(self.office, 14)])),
			("Journal Entry", lambda: journal_entry(self.office, self.post, 14)),
		):
			with self.subTest(doctype=doctype):
				content = invented.pdf([f"Beleg {doctype} {frappe.generate_hash(length=8)}"])
				case = file_of(content)
				self.assertIsNone(documents_site.posted_with(case, COMPANY))
				name = make_one()
				file_of(content, attached_to_doctype=doctype, attached_to_name=name)
				self.assertEqual(documents_site.posted_with(case, COMPANY), f"{doctype} {name}")
				self.assertEqual(chain_site.SiteReads().posted_with(case, COMPANY), f"{doctype} {name}")
				self.assertIsNone(documents_site.posted_with(case, "No such company"))

	def test_a_draft_or_a_cancelled_document_with_the_file_is_no_posted_document(self):
		content = invented.pdf([f"Beleg Entwurf {frappe.generate_hash(length=8)}"])
		case = file_of(content)
		draft = journal_entry(self.office, self.post, 15, submit=False)
		file_of(content, attached_to_doctype="Journal Entry", attached_to_name=draft)
		cancelled = purchase_invoice(PAPER, DAY, [(self.office, 15)])
		file_of(content, attached_to_doctype="Purchase Invoice", attached_to_name=cancelled)
		frappe.get_doc("Purchase Invoice", cancelled).cancel()
		self.assertIsNone(documents_site.posted_with(case, COMPANY))
		self.assertIsNone(documents_site.posted_with("no such file", COMPANY))

	def test_the_chain_reads_the_tax_templates_the_chart_and_the_company(self):
		tax_template()
		reads = chain_site.SiteReads()
		templates = {template.name: template for template in reads.tax_templates(COMPANY)}
		(row,) = templates[TEMPLATE].rows
		self.assertEqual(
			(row.charge_type, row.add_deduct, row.rate, row.account),
			("On Net Total", "Add", Decimal(19), account("Value added tax")),
		)
		chart = {account.name: account for account in reads.chart(COMPANY)}
		self.assertEqual((chart[self.office].root_type, chart[self.office].is_group), ("Expense", False))
		master = chain_site.master_data(COMPANY)
		self.assertEqual(master.company.name, frappe.db.get_value("Company", COMPANY, "company_name"))
		self.assertIsNone(chain_site.master_data("No such company"))

	def test_the_tax_category_of_a_template_and_of_a_supplier_is_read(self):
		category = make("Tax Category", "Example Third Country", {"title": "Example Third Country"})
		frappe.db.set_value("Purchase Taxes and Charges Template", tax_template(), "tax_category", category)
		party = supplier("Example Categorised Services Ltd", tax_category=category)
		templates = {template.name: template for template in chain_site.SiteReads().tax_templates(COMPANY)}
		self.assertEqual(templates[TEMPLATE].tax_category, category)
		records = {record.name: record for record in documents_site.supplier_records()}
		self.assertEqual((records[party].tax_category, records[SUPPLIES].tax_category), (category, ""))

	def test_a_company_that_carries_its_rates_in_item_tax_templates_is_read_as_one(self):
		item_templates = localised_company()
		tax_template()
		reads = chain_site.SiteReads()
		templates = {template.name: template for template in reads.tax_templates(COMPANY)}
		self.assertEqual(
			sorted((row.rate, row.item_rate) for row in templates[LOCALISED_TEMPLATE].rows),
			[(Decimal(0), Decimal(0)), (Decimal(0), Decimal(0))],
		)
		candidates = [
			item for item in reads.item_tax_templates(COMPANY) if item.name in item_templates.values()
		]
		(localised,) = site_values.with_item_rates([templates[LOCALISED_TEMPLATE]], candidates)
		self.assertEqual(
			sorted((row.rate, row.effective) for row in localised.rows),
			[(Decimal(0), Decimal(7)), (Decimal(0), Decimal(19))],
		)
		self.assertTrue(site_values.rates_in_accounts(localised))
		self.assertFalse(site_values.rates_in_accounts(templates[TEMPLATE]))
		self.assertEqual(
			site_values.item_templates(localised, candidates),
			{Decimal(19): item_templates["19"], Decimal(7): item_templates["7"]},
		)

	def test_the_templates_of_the_german_chart_of_the_site_are_identified_by_what_they_post(self):
		reads = chain_site.SiteReads()
		found = site_values.identify(
			site_values.with_item_rates(reads.tax_templates(COMPANY), reads.item_tax_templates(COMPANY))
		)
		self.assertEqual(found.missing, (), {case: item.name for case, item in found.templates.items()})
		self.assertEqual(found.templates["eu_service_rc"].name, found.templates["third_country_rc"].name)
		self.assertNotEqual(found.templates["eu_goods"].name, found.templates["eu_service_rc"].name)
		for item in found.templates.values():
			self.assertTrue(all(row.account and row.root_type for row in item.rows), item.name)

	def test_the_template_of_a_tax_rule_of_erpnext_is_read_for_the_supplier(self):
		reads = chain_site.SiteReads()
		party = supplier("Example Ruled Supplies GmbH")
		self.assertIsNone(reads.tax_rule_template(COMPANY, party, DAY))
		rule = frappe.get_doc(
			{
				"doctype": "Tax Rule",
				"tax_type": "Purchase",
				"company": COMPANY,
				"supplier": party,
				"purchase_tax_template": tax_template(),
			}
		).insert()
		self.addCleanup(frappe.delete_doc, "Tax Rule", rule.name, force=True)
		self.assertEqual(reads.tax_rule_template(COMPANY, party, DAY), TEMPLATE)
		self.assertIsNone(reads.tax_rule_template(COMPANY, PAPER, DAY))

	def test_a_draft_a_return_and_the_invoices_of_another_supplier_are_not_history(self):
		before = len(documents_site.booked_lines(PAPER, COMPANY))
		draft = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": COMPANY,
				"supplier": PAPER,
				"currency": "EUR",
				"items": [{"item_code": ITEM, "qty": 1, "rate": 3, "expense_account": self.office}],
			}
		).insert()
		self.assertEqual(draft.docstatus, 0)
		purchase_invoice(BARE, DAY, [(self.office, 4)])
		self.assertEqual(len(documents_site.booked_lines(PAPER, COMPANY)), before)

	def test_the_proposals_name_what_the_document_prints_and_the_master_data_lack(self):
		reading = SupplierReading(
			vat_ids=("DE 855 555 555",), account_numbers=(self.ibans[PAPER], iban(7103))
		)
		found = documents_site.master_data_proposals(PAPER, reading)
		self.assertEqual(
			found,
			(
				MasterDataProposal(PAPER, VAT_ID_FIELD, "DE855555555"),
				MasterDataProposal(PAPER, IBAN_FIELD, iban(7103)),
			),
		)

	def test_the_proposals_leave_out_what_another_supplier_has(self):
		reading = SupplierReading(vat_ids=(VAT_SUPPLIES,), account_numbers=(self.ibans[SUPPLIES],))
		self.assertEqual(documents_site.master_data_proposals(PAPER, reading), ())

	def test_the_proposals_for_an_unknown_supplier_are_none(self):
		self.assertEqual(
			documents_site.master_data_proposals("No Such Supplier", SupplierReading(vat_ids=(VAT_PAPER,))),
			(),
		)

	def test_reading_changes_no_party(self):
		before = self.snapshot()
		self.match(
			vat_ids=(VAT_SUPPLIES,),
			account_numbers=(self.ibans[SUPPLIES],),
			name="Example Documents Supplies",
		)
		documents_site.booked_lines(SUPPLIES, COMPANY)
		documents_site.master_data_proposals(
			PAPER, SupplierReading(vat_ids=("DE866666666",), account_numbers=(iban(7104),))
		)
		self.assertEqual(self.snapshot(), before)
