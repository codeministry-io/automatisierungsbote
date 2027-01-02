"""The actions of the documents pack on a site: the draft purchase invoice with its original and its record attached, the
totals ERPNext works out against the ones the document prints, the draft that is given back, a document attached to an
invoice that exists and one that is filed away, and the field that links an invoice to its decision. Every name and
amount is invented."""

import json

import frappe
from erpnext.utilities.transaction_base import UOMMustBeIntegerError
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.utils import add_days

from automatisierungsbote.core.lifecycle import ENGINE
from automatisierungsbote.core.results import CaseChanged
from automatisierungsbote.packs.documents import actions_site, chain_site, intake, intake_site, plans, record
from automatisierungsbote.tests import documents_data
from automatisierungsbote.tests import documents_files as invented
from automatisierungsbote.tests.helpers import make_user, other_connection, site_guard
from automatisierungsbote.tests.test_accounting_site import (
	COMPANY,
	DAY,
	AccountingSiteTestCase,
	account,
	make_account,
)
from automatisierungsbote.tests.test_documents_site import (
	LOCALISED_REVERSE,
	LOCALISED_TEMPLATE,
	TEMPLATE,
	file_of,
	journal_entry,
	localised_company,
	purchase_invoice,
	supplier,
	tax_template,
)

setUpModule, tearDownModule = site_guard()

FILE = "File"
INVOICE = "Purchase Invoice"
GUIDE_USER = "automatisierungsbote-acting-accounts-user@example.com"
"""An acting user with exactly the roles the guide names: the role of the engine and Accounts User."""
RECORD = json.dumps({"format": 1})
SUPPLIES = "Example Actions Supplies GmbH"
FOLDER = f"{intake.INTAKE}/{COMPANY}"


MADE_ENTRIES: list[tuple[str, str]] = []


def payment_terms(days: int) -> str:
	"""A Payment Terms Template of one term due `days` after the invoice date."""
	term = f"Example {days} days net"
	if not frappe.db.exists("Payment Term", term):
		frappe.get_doc(
			{
				"doctype": "Payment Term",
				"payment_term_name": term,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": days,
				"invoice_portion": 100,
			}
		).insert()
	if not frappe.db.exists("Payment Terms Template", term):
		frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": term,
				"terms": [
					{
						"payment_term": term,
						"due_date_based_on": "Day(s) after invoice date",
						"credit_days": days,
						"invoice_portion": 100,
					}
				],
			}
		).insert()
	return term


def clean_folder() -> None:
	"""Gives the files of the tests to the Attachments folder and removes the folder of the company, so that no test of
	another class finds a file in the intake; the entries of the upload queue the tests made go with their files, so that
	no sweep of another class finds a waiting entry."""
	while MADE_ENTRIES:
		entry, file = MADE_ENTRIES.pop()
		if frappe.db.exists(QUEUE, entry):
			frappe.delete_doc(QUEUE, entry, ignore_permissions=True, force=True)
		if frappe.db.exists(FILE, file):
			frappe.delete_doc(FILE, file, ignore_permissions=True, force=True)
	for name in frappe.get_all(FILE, {"folder": FOLDER}, pluck="name"):
		frappe.db.set_value(FILE, name, "folder", actions_site.FILED, update_modified=False)
	if frappe.db.exists(FILE, FOLDER):
		frappe.delete_doc(FILE, FOLDER, ignore_permissions=True, force=True)


QUEUE = "Attachment Queue"


def make_entry(name: str = "upload.pdf") -> tuple[str, str]:
	"""A file as the framework's upload does it: a File in the Attachments folder and an entry of the upload queue for a
	Purchase Invoice, which attaches the file to itself. Returns the entry and its File."""
	file = frappe.get_doc(
		{
			"doctype": FILE,
			"file_name": name,
			"content": invented.pdf([f"Rechnung {name} {frappe.generate_hash(length=8)}"]),
			"is_private": 1,
			"folder": actions_site.FILED,
		}
	).insert(ignore_permissions=True)
	entry = frappe.get_doc(
		{"doctype": QUEUE, "document_type": INVOICE, "source_file": file.file_url}
	).insert()
	MADE_ENTRIES.append((entry.name, file.name))
	return entry.name, file.name


def make_file(name: str = "rechnung.pdf") -> str:
	intake_site.ensure_folders()
	intake_site.ensure_folder(FOLDER)
	return (
		frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": name,
				"content": invented.pdf([f"Rechnung {name} {frappe.generate_hash(length=8)}"]),
				"is_private": 1,
				"folder": FOLDER,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


DOUBTS = [
	{
		"line": 1,
		"name": "Copy paper",
		"account": "4930 - Office supplies - EX",
		"doubt": "line_account_uncertain",
		"candidates": ["4980 - Hosting - EX"],
		"reason": None,
		"models": [],
	},
	{
		"line": 2,
		"name": "Fee",
		"account": "4900 - Other expenses - EX",
		"doubt": "line_default_account",
		"candidates": [],
		"reason": "line_account_not_offered",
		"models": [],
	},
]
"""Lines of a draft whose account is in doubt, as a preview lists them."""


PROTECTED = ("Purchase Invoice", "Sales Invoice", "Payment Entry", "Journal Entry", "Bank Transaction")


class DocumentsActions:
	"""The tests of the actions, run by `DocumentsActionsSiteTest` with the DocType property Protect Attached Files off
	and again by `ProtectedDocumentsActionsSiteTest` with it on for the DocTypes of the books. Each is a test class of
	its own, so that Frappe sets up each and rolls back what each made."""

	protected = False

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.office = make_account(
			"Documents office supplies", "Indirect Expenses", "Expense", "Expense Account"
		)
		cls.post = make_account("Documents postage", "Indirect Expenses", "Expense", "Expense Account")
		supplier(SUPPLIES, tax_id="DE822222229")
		cls.addClassCleanup(clean_folder)
		tax_template()
		actions_site.make_custom_fields()
		if cls.protected:
			for doctype in PROTECTED:
				make_property_setter(doctype, None, "protect_attached_files", 1, "Check", for_doctype=True)
			frappe.clear_cache()
			cls.addClassCleanup(cls.unprotect)

	@staticmethod
	def unprotect() -> None:
		for doctype in PROTECTED:
			frappe.db.delete("Property Setter", {"doc_type": doctype, "property": "protect_attached_files"})
		frappe.clear_cache()

	def preview(self, file: str, **changes) -> dict:
		values = {
			"action": "documents.draft_invoice",
			"company": COMPANY,
			"supplier": SUPPLIES,
			"bill_no": f"RE-{frappe.generate_hash(length=6)}",
			"bill_date": str(DAY),
			"posting_date": str(DAY),
			"due_date": str(DAY),
			"currency": "EUR",
			"is_return": 0,
			"tax_template": TEMPLATE,
			"tax_rows": [
				{
					"account_head": account("Value added tax"),
					"description": "Input tax",
					"cost_center": None,
					"add_deduct_tax": "Add",
					"category": "Total",
					"charge_type": "Actual",
					"tax_amount": "19.00",
				}
			],
			"tax_problem": None,
			"items": [
				{
					"item_name": "Copy paper",
					"description": "Copy paper",
					"qty": "1",
					"uom": "Nos",
					"price_list_rate": "100.00",
					"discount_amount": None,
					"rate": "100.00",
					"amount": "100.00",
					"expense_account": self.office,
				}
			],
			"discount_amount": None,
			"remarks": "30 days net",
			"note": None,
			"totals": {"net": "100.00", "vat": "19.00", "gross": "119.00"},
			"expected": {"net": "100.00", "vat": "19.00", "gross": "119.00"},
			"files": [{"file": file, "name": "rechnung.pdf", "role": "document"}],
			"record": RECORD,
			"blockers": [],
		}
		return values | changes

	def test_the_draft_has_its_items_its_tax_and_the_original_and_the_record_attached(self):
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		invoice = frappe.get_doc(INVOICE, reference["name"])
		self.assertEqual((invoice.docstatus, invoice.supplier, len(invoice.items)), (0, SUPPLIES, 1))
		self.assertEqual(
			(invoice.net_total, invoice.total_taxes_and_charges, invoice.grand_total), (100, 19, 119)
		)
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), invoice.name)
		self.assertEqual(len(self.records(invoice.name)), 1)

	def records(self, name: str) -> dict[str, str]:
		"""The records attached to an invoice: each File with its name."""
		rows = frappe.get_all(
			FILE,
			{
				"attached_to_doctype": INVOICE,
				"attached_to_name": name,
				"file_name": ["like", "document-record%"],
			},
			["name", "file_name"],
		)
		return {row.name: row.file_name for row in rows}

	def read(self, file: str, number: str, gross: str = "119.00", **changes) -> dict:
		"""The preview of a document that was read: its record has the seller, the number and the file that was read."""
		document = documents_data.reading(number=number, vat_id="DE822222229", seller=SUPPLIES)
		document["document"]["issue_date"] = str(DAY)
		document["totals"]["total_gross"] = gross
		kept = {
			"format": 1,
			"document": document,
			"bundle_files": [{"file": file, "name": "rechnung.pdf", "role": "document"}],
		}
		return self.preview(file, bill_no=number or None, record=json.dumps(kept), **changes)

	def booked_by_hand(self, number: str, **values) -> str:
		"""The invoice a person books by hand with the same total."""
		return purchase_invoice(SUPPLIES, DAY, [(self.office, 100)], taxed=True, bill_no=number, **values)

	def attached_by_hand(self, file: str) -> str:
		"""A Journal Entry a person books, with a file of the same content attached."""
		name = journal_entry(self.office, self.post, 119)
		content = frappe.get_doc(FILE, file).get_content()
		file_of(content, attached_to_doctype="Journal Entry", attached_to_name=name)
		return name

	def refused(self, call, *arguments) -> CaseChanged:
		with self.assertRaises(CaseChanged) as caught:
			call(*arguments)
		return caught.exception

	def test_a_document_booked_by_hand_since_the_decision_gets_no_draft(self):
		number = f"RE-{frappe.generate_hash(length=6)}"
		preview = self.read(make_file(), number)
		name = self.booked_by_hand(number)
		before = frappe.db.count(INVOICE, {"supplier": SUPPLIES})
		changed = self.refused(actions_site.prepare, preview, None)
		self.assertEqual(changed.code, "duplicate_document")
		self.assertIn(name, str(changed))
		self.assertEqual(frappe.db.count(INVOICE, {"supplier": SUPPLIES}), before)

	def test_a_document_whose_file_a_person_booked_since_the_decision_gets_no_draft(self):
		file = make_file()
		preview = self.read(file, f"RE-{frappe.generate_hash(length=6)}")
		name = self.attached_by_hand(file)
		changed = self.refused(actions_site.prepare, preview, None)
		self.assertEqual(changed.code, "posted_document")
		self.assertIn(name, str(changed))

	def test_a_document_booked_by_hand_between_the_draft_and_its_submit_is_not_submitted(self):
		for case in ("number", "file"):
			with self.subTest(case=case):
				file, number = make_file(), f"RE-{frappe.generate_hash(length=6)}"
				reference = actions_site.prepare(self.read(file, number), None)
				name = self.booked_by_hand(number) if case == "number" else self.attached_by_hand(file)
				self.assertIn(name, str(self.refused(actions_site.submit, reference)))
				self.assertEqual(frappe.db.get_value(INVOICE, reference["name"], "docstatus"), 0)
				actions_site.discard(reference, "the case changed")
				self.assertTrue(intake_site.applies(frappe.get_doc(FILE, file)))

	def test_a_receipt_without_a_number_is_known_by_its_seller_its_day_and_its_total(self):
		reference = actions_site.prepare(self.read(make_file(), "", gross="95.20"), None)
		name = purchase_invoice(SUPPLIES, DAY, [(self.office, 80)], taxed=True, bill_no="RE-BY-HAND")
		self.assertIn(name, str(self.refused(actions_site.submit, reference)))

	def test_the_draft_of_the_decision_is_no_duplicate_of_itself_and_books_once(self):
		file, number = make_file(), f"RE-{frappe.generate_hash(length=6)}"
		preview = self.read(file, number)
		reference = actions_site.prepare(preview, None)
		self.assertEqual(actions_site.prepare(preview, reference), reference)
		self.assertEqual(actions_site.submit(reference), reference)
		self.assertEqual(
			frappe.get_all(INVOICE, {"supplier": SUPPLIES, "bill_no": number}, ["name", "docstatus"]),
			[{"name": reference["name"], "docstatus": 1}],
		)

	def test_an_invoice_another_connection_booked_while_the_job_ran_is_seen(self):
		"""The job of an evaluation is one transaction, which does not see what was committed since it began."""
		number = f"RE-{frappe.generate_hash(length=6)}"
		preview = self.read(make_file(), number)
		name = f"EXAMPLE-{frappe.generate_hash(length=8)}"

		def remove() -> None:
			with other_connection():
				frappe.db.delete(INVOICE, {"name": name})
				frappe.db.commit()

		with other_connection():
			invoice = frappe.get_doc(
				{
					"doctype": INVOICE,
					"company": COMPANY,
					"supplier": SUPPLIES,
					"bill_no": number,
					"bill_date": DAY,
					"posting_date": DAY,
					"grand_total": 119,
				}
			)
			invoice.name, invoice.docstatus = name, 1
			invoice.db_insert()
			frappe.db.commit()
		self.addCleanup(remove)
		self.assertFalse(frappe.db.exists(INVOICE, name))
		self.assertIn(name, str(self.refused(actions_site.prepare, preview, None)))

	def test_the_due_date_of_the_proposal_stands_although_the_supplier_has_payment_terms(self):
		# ERPNext put the due date at the invoice date plus the 30 days of the
		# supplier's terms, also for a debit or an invoice already paid. The draft keeps the day of the proposal.
		terms = payment_terms(30)
		frappe.db.set_value("Supplier", SUPPLIES, "payment_terms", terms)
		self.addCleanup(frappe.db.set_value, "Supplier", SUPPLIES, "payment_terms", None)
		reference = actions_site.prepare(self.preview(make_file()), None)
		invoice = frappe.get_doc(INVOICE, reference["name"])
		self.assertEqual((str(invoice.due_date), invoice.payment_terms_template), (str(DAY), None))
		self.assertEqual([str(row.due_date) for row in invoice.payment_schedule], [str(DAY)])

	def test_a_draft_brought_up_to_date_takes_the_due_date_of_the_new_proposal(self):
		# The update kept the payment schedule, from which ERPNext sets the due date again, so a draft
		# made with those terms stayed 30 days later and a new due date of the proposal was lost.
		file = make_file()
		reference = actions_site.prepare(self.preview(file, due_date=str(add_days(DAY, 10))), None)
		frappe.db.set_value(INVOICE, reference["name"], "due_date", add_days(DAY, 30))
		frappe.db.set_value("Payment Schedule", {"parent": reference["name"]}, "due_date", add_days(DAY, 30))
		for due in (DAY, add_days(DAY, 20)):
			with self.subTest(due=str(due)):
				actions_site.prepare(self.preview(file, due_date=str(due)), reference)
				invoice = frappe.get_doc(INVOICE, reference["name"])
				self.assertEqual(str(invoice.due_date), str(due))
				self.assertEqual([str(row.due_date) for row in invoice.payment_schedule], [str(due)])

	def test_a_due_date_before_the_date_of_the_invoice_makes_no_draft(self):
		# Without the supplier's terms ERPNext no longer checks the due date against the date of the
		# invoice (`validate_due_date`), so the bot does.
		before = len(frappe.get_all(INVOICE, {"supplier": SUPPLIES}))
		with self.assertRaises(actions_site.Refused) as refused:
			actions_site.prepare(self.preview(make_file(), due_date=str(add_days(DAY, -1))), None)
		self.assertIn("due date", str(refused.exception))
		self.assertEqual(len(frappe.get_all(INVOICE, {"supplier": SUPPLIES})), before)
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		with self.assertRaises(actions_site.Refused):
			actions_site.prepare(self.preview(file, due_date=str(add_days(DAY, -1))), reference)
		self.assertEqual(str(frappe.db.get_value(INVOICE, reference["name"], "due_date")), str(DAY))

	def test_a_fraction_of_a_unit_is_drafted_as_one_piece_in_a_unit_of_whole_numbers(self):
		# A unit of whole numbers refuses 0.211; the plan makes the line one piece at its
		# net amount, which ERPNext takes.
		self.assertTrue(frappe.db.get_value("UOM", "Nos", "must_be_whole_number"))
		item = self.preview(make_file())["items"][0]
		fraction = item | {"qty": "0.211", "rate": "473.93", "amount": "100.00", "price_list_rate": None}
		with self.assertRaises(UOMMustBeIntegerError):
			actions_site.prepare(self.preview(make_file(), items=[fraction]), None)
		piece = item | {
			"qty": "1",
			"rate": "100.00",
			"price_list_rate": None,
			"description": "Support | quantity and price as printed: 0.211 HUR x 473.93",
		}
		reference = actions_site.prepare(self.preview(make_file(), items=[piece]), None)
		invoice = frappe.get_doc(INVOICE, reference["name"])
		self.assertEqual((invoice.items[0].qty, invoice.items[0].amount, invoice.net_total), (1, 100, 100))

	def timeline(self, name: str) -> list[str]:
		return frappe.get_all(
			"Comment",
			filters={"reference_doctype": INVOICE, "reference_name": name, "comment_type": "Info"},
			pluck="content",
		)

	def test_a_draft_with_lines_in_doubt_names_them_in_its_timeline(self):
		reference = actions_site.prepare(self.preview(make_file(), account_doubts=DOUBTS), None)
		(note,) = [text for text in self.timeline(reference["name"]) if "Copy paper" in text]
		self.assertIn("not sure of the account", note)
		self.assertIn("4980 - Hosting - EX", note)
		self.assertIn("Line 2 (Fee)", note)
		self.assertIn("an account that is not offered", note)
		plain = actions_site.prepare(self.preview(make_file(), account_doubts=[]), None)
		self.assertFalse([text for text in self.timeline(plain["name"]) if "not sure" in text])

	def test_a_discarded_draft_leaves_no_note_of_its_lines_in_doubt_behind(self):
		from automatisierungsbote import documents_upload

		reference = actions_site.prepare(self.preview(make_file(), account_doubts=DOUBTS), None)
		self.assertTrue(self.timeline(reference["name"]))
		actions_site.discard(reference, "rejected")
		self.assertFalse(frappe.db.exists(INVOICE, reference["name"]))
		self.assertEqual(self.timeline(reference["name"]), [])
		self.assertEqual(documents_upload.draft_doubts(reference["name"]), {})

	def test_the_form_of_a_draft_a_decision_made_lists_its_lines_in_doubt_until_it_is_submitted(self):
		from unittest import mock

		from automatisierungsbote import documents_upload

		reference = actions_site.prepare(self.preview(make_file()), None)
		name = reference["name"]
		self.assertEqual(documents_upload.draft_doubts(name), {})
		frappe.db.set_value(INVOICE, name, actions_site.DECISION_FIELD, "DEC-EXAMPLE", update_modified=False)
		self.assertEqual(documents_upload.draft_doubts(name), {})
		with mock.patch.object(documents_upload, "_preview_of", return_value={"account_doubts": DOUBTS}):
			found = documents_upload.draft_doubts(name)
			self.assertEqual((found["decision"], len(found["lines"])), ("DEC-EXAMPLE", 2))
			self.assertIn("Check them before you submit it", found["title"])
			frappe.db.set_value(INVOICE, name, "docstatus", 1, update_modified=False)
			self.assertEqual(documents_upload.draft_doubts(name), {})
		self.assertEqual(documents_upload.draft_doubts(None), {})
		self.assertEqual(documents_upload.draft_doubts("PINV-DOES-NOT-EXIST"), {})

	def test_a_draft_of_a_company_that_carries_its_rates_in_item_templates_gets_its_tax_from_them(self):
		item_templates = localised_company()
		file = make_file()
		rows = [
			{
				"account_head": row.account_head,
				"description": row.description,
				"cost_center": None,
				"add_deduct_tax": "Add",
				"category": "Total",
				"charge_type": "On Net Total",
				"rate": "0",
			}
			for row in frappe.get_doc("Purchase Taxes and Charges Template", LOCALISED_TEMPLATE).taxes
		]
		preview = self.preview(file)
		item = {**preview["items"][0], "item_tax_template": item_templates["19"]}
		reference = actions_site.prepare(
			preview | {"tax_template": LOCALISED_TEMPLATE, "tax_rows": rows, "items": [item]}, None
		)
		invoice = frappe.get_doc(INVOICE, reference["name"])
		self.assertEqual(invoice.items[0].item_tax_template, item_templates["19"])
		self.assertEqual(float(invoice.total_taxes_and_charges), 19.0)

	def test_a_reverse_charge_draft_of_such_a_company_adds_and_deducts_the_same_tax_and_the_total_is_the_net(
		self,
	):
		item_templates = localised_company()
		file = make_file()
		rows = [
			{
				"account_head": row.account_head,
				"description": row.description,
				"cost_center": None,
				"add_deduct_tax": row.add_deduct_tax,
				"category": "Total",
				"charge_type": "On Net Total",
				"rate": "0",
			}
			for row in frappe.get_doc("Purchase Taxes and Charges Template", LOCALISED_REVERSE).taxes
		]
		preview = self.preview(file)
		item = {
			**preview["items"][0],
			"amount": "10.00",
			"rate": "10.00",
			"item_tax_template": item_templates["19"],
		}
		totals = {"net": "10.00", "vat": "0.00", "gross": "10.00"}
		reference = actions_site.prepare(
			preview
			| {
				"tax_template": LOCALISED_REVERSE,
				"tax_rows": rows,
				"items": [item],
				"totals": totals,
				"expected": totals,
			},
			None,
		)
		invoice = frappe.get_doc(INVOICE, reference["name"])
		amounts = {
			(row.add_deduct_tax, row.account_head.split(" - ")[0]): float(row.tax_amount)
			for row in invoice.taxes
		}
		self.assertEqual(
			amounts,
			{
				("Add", "Example Input Tax 13b 19 Localised"): 1.9,
				("Add", "Example Input Tax 13b 7 Localised"): 0.0,
				("Deduct", "Example Tax Owed 13b 19 Localised"): 1.9,
				("Deduct", "Example Tax Owed 13b 7 Localised"): 0.0,
			},
		)
		self.assertEqual((float(invoice.total_taxes_and_charges), float(invoice.grand_total)), (0.0, 10.0))

	def test_a_document_without_tax_needs_no_template_and_gets_none(self):
		file = make_file()
		totals = {"net": "100.00", "vat": "0.00", "gross": "100.00"}
		reference = actions_site.prepare(
			self.preview(
				file,
				tax_template=None,
				tax_case="no_tax",
				tax_rows=[],
				totals=totals,
				expected=totals,
			),
			None,
		)
		invoice = frappe.get_doc(INVOICE, reference["name"])
		self.assertEqual((len(invoice.taxes), float(invoice.grand_total)), (0, 100.0))

	def test_a_draft_is_not_made_where_erpnext_works_out_other_totals_than_the_document_prints(self):
		file = make_file()
		printed = self.preview(file, totals={"net": "100.00", "vat": "19.01", "gross": "119.01"})
		with self.assertRaises(actions_site.Refused) as caught:
			actions_site.prepare(printed, None)
		self.assertIn("19.01 printed, 19.00 worked out", str(caught.exception))

	def test_a_discount_of_the_document_reduces_the_net_total_before_the_tax(self):
		file = make_file()
		rows = [
			{
				"account_head": account("Value added tax"),
				"description": "Input tax",
				"cost_center": None,
				"add_deduct_tax": "Add",
				"category": "Total",
				"charge_type": "On Net Total",
				"rate": "19",
			}
		]
		totals = {"net": "95.00", "vat": "18.05", "gross": "113.05"}
		reference = actions_site.prepare(
			self.preview(file, tax_rows=rows, discount_amount="5.00", totals=totals, expected=totals), None
		)
		invoice = frappe.get_doc(INVOICE, reference["name"])
		self.assertEqual(
			(invoice.apply_discount_on, float(invoice.discount_amount), float(invoice.net_total)),
			("Net Total", 5.0, 95.0),
		)
		self.assertEqual(
			(float(invoice.total_taxes_and_charges), float(invoice.grand_total)), (18.05, 113.05)
		)

	def test_the_preview_takes_its_totals_its_tax_per_rate_and_per_account_from_erpnext(self):
		file = make_file()
		rows = [
			{
				"account_head": account("Value added tax"),
				"description": "Input tax",
				"cost_center": None,
				"add_deduct_tax": "Add",
				"category": "Total",
				"charge_type": "On Net Total",
				"rate": "19",
			}
		]
		preview = self.preview(file, tax_rows=rows, expected=None)
		found = chain_site.SiteReads().compute_invoice(preview)
		self.assertEqual(
			found,
			{
				"net": "100.00",
				"vat": "19.00",
				"gross": "119.00",
				"by_rate": {"19": "19.00"},
				"rows": [{"account": account("Value added tax"), "add_deduct": "Add", "amount": "19.00"}],
			},
		)
		self.assertFalse(frappe.db.exists(INVOICE, {"bill_no": preview["bill_no"]}))

	def test_the_tax_of_each_rate_comes_from_the_item_tax_templates_as_erpnext_applies_them(self):
		item_templates = localised_company()
		file = make_file()
		rows = [
			{
				"account_head": row.account_head,
				"description": row.description,
				"cost_center": None,
				"add_deduct_tax": "Add",
				"category": "Total",
				"charge_type": "On Net Total",
				"rate": "0",
			}
			for row in frappe.get_doc("Purchase Taxes and Charges Template", LOCALISED_TEMPLATE).taxes
		]
		preview = self.preview(file)
		paper = {**preview["items"][0], "item_tax_template": item_templates["19"]}
		books = {
			**preview["items"][0],
			"item_name": "Books",
			"rate": "50.00",
			"price_list_rate": "50.00",
			"amount": "50.00",
			"item_tax_template": item_templates["7"],
		}
		found = actions_site.erpnext_values(
			preview | {"tax_template": LOCALISED_TEMPLATE, "tax_rows": rows, "items": [paper, books]}
		)
		self.assertEqual(
			(found["net"], found["vat"], found["gross"], found["by_rate"]),
			("150.00", "22.50", "172.50", {"19": "19.00", "7": "3.50"}),
		)

	def test_a_gross_amount_with_the_tax_included_gives_the_tax_the_document_prints(self):
		item_templates = localised_company()
		file = make_file()
		rows = [
			{
				"account_head": row.account_head,
				"description": row.description,
				"cost_center": None,
				"add_deduct_tax": "Add",
				"category": "Total",
				"charge_type": "On Net Total",
				"rate": "0",
				"included_in_print_rate": 1,
			}
			for row in frappe.get_doc("Purchase Taxes and Charges Template", LOCALISED_TEMPLATE).taxes
		]
		preview = self.preview(file)
		for gross, net, tax in (("38.99", "32.76", "6.23"), ("9.99", "8.39", "1.60")):
			with self.subTest(gross=gross):
				plan = {
					**preview["items"][0],
					"price_list_rate": None,
					"rate": gross,
					"amount": gross,
					"net_amount": net,
					"item_tax_template": item_templates["19"],
				}
				found = actions_site.erpnext_values(
					preview | {"tax_template": LOCALISED_TEMPLATE, "tax_rows": rows, "items": [plan]}
				)
				self.assertEqual(
					(found["net"], found["vat"], found["gross"], found["by_rate"]),
					(net, tax, gross, {"19": tax}),
				)

	def test_a_row_of_a_fixed_amount_counts_for_the_rate_it_stands_for(self):
		file = make_file()
		rows = [
			{
				"account_head": account("Value added tax"),
				"description": "Input tax",
				"cost_center": None,
				"add_deduct_tax": "Add",
				"category": "Total",
				"charge_type": "Actual",
				"tax_amount": "19.00",
				"for_rate": "19",
			}
		]
		found = actions_site.erpnext_values(self.preview(file, tax_rows=rows))
		self.assertEqual(found["by_rate"], {"19": "19.00"})

	def test_a_tax_taken_as_printed_for_a_rounding_difference_is_booked_and_named_in_the_remarks(self):
		file = make_file()
		rows = self.preview(file)["tax_rows"]
		rows[0] |= {"tax_amount": "19.01", "for_rate": "19"}
		totals = {"net": "100.00", "vat": "19.01", "gross": "119.01"}
		preview = self.preview(
			file, tax_rows=rows, totals=totals, expected=totals, tax_note=plans.TAX_ROUNDED
		)
		self.assertEqual(actions_site.erpnext_values(preview)["vat"], "19.01")
		invoice = frappe.get_doc(INVOICE, actions_site.prepare(preview, None)["name"])
		self.assertEqual((invoice.total_taxes_and_charges, invoice.grand_total), (19.01, 119.01))
		self.assertEqual(invoice.remarks, f"30 days net\n{plans.TAX_ROUNDED}")

	def test_a_preview_erpnext_cannot_work_out_says_why(self):
		file = make_file()
		broken = self.preview(file, supplier="No Such Supplier GmbH")
		found = actions_site.erpnext_values(broken)
		self.assertEqual(list(found), ["error"])
		self.assertTrue(found["error"])

	def test_a_blocked_preview_makes_no_draft(self):
		with self.assertRaises(actions_site.Refused):
			actions_site.prepare(self.preview(make_file(), blockers=["lines_held"]), None)

	def test_a_draft_is_brought_up_to_date_in_place_and_submitted_as_it_stands(self):
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		again = actions_site.prepare(self.preview(file, bill_no="RE-CHANGED"), reference)
		self.assertEqual(again, reference)
		self.assertEqual(frappe.db.get_value(INVOICE, reference["name"], "bill_no"), "RE-CHANGED")
		self.assertEqual(len(self.records(reference["name"])), 1)
		actions_site.submit(reference)
		self.assertEqual(frappe.db.get_value(INVOICE, reference["name"], "docstatus"), 1)

	def test_a_draft_that_is_discarded_gives_the_original_back_and_goes_with_its_record(self):
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		actions_site.discard(reference, "settled another way")
		self.assertFalse(frappe.db.exists(INVOICE, reference["name"]))
		self.assertIsNone(frappe.db.get_value(FILE, file, "attached_to_name"))
		self.assertEqual(self.records(reference["name"]), {})

	def renamed(self) -> tuple[str, dict, str]:
		"""A draft beside another one, so that the site stores its record under another name: the file, the reference
		of the draft and the File of its record."""
		actions_site.prepare(self.read(make_file(), f"RE-{frappe.generate_hash(length=6)}"), None)
		file = make_file()
		reference = actions_site.prepare(self.read(file, f"RE-{frappe.generate_hash(length=6)}"), None)
		((kept, file_name),) = self.records(reference["name"]).items()
		self.assertNotEqual(file_name, record.FILE_NAME)
		return file, reference, kept

	def by_a_person(self, name: str) -> list[str]:
		"""Files a person attached to an invoice under the name of a record: a JSON of their own and a copy of a
		record."""
		copied = json.dumps({"format": 1, "document": {"copied": frappe.generate_hash(length=8)}})
		files = [
			file_of(
				content.encode(),
				file_name=f"document-record_{label}.json",
				attached_to_doctype=INVOICE,
				attached_to_name=name,
			)
			for label, content in (
				("mine", json.dumps({"mine": frappe.generate_hash(length=8)})),
				("copy", copied),
			)
		]
		for each in files:
			frappe.db.set_value(FILE, each, "owner", "Guest", update_modified=False)
		return files

	def test_a_discarded_draft_leaves_no_record_behind_where_the_site_renamed_it(self):
		file, reference, kept = self.renamed()
		actions_site.discard(reference, "settled another way")
		self.assertFalse(frappe.db.exists(FILE, kept))
		self.assertTrue(intake_site.applies(frappe.get_doc(FILE, file)))

	def test_a_draft_a_person_deletes_takes_its_renamed_record_with_it(self):
		file, reference, kept = self.renamed()
		frappe.db.set_value(
			INVOICE, reference["name"], "automation_decision", "AUTO-DEC-0001", update_modified=False
		)
		frappe.delete_doc(INVOICE, reference["name"])
		self.assertFalse(frappe.db.exists(FILE, kept))
		self.assertTrue(intake_site.applies(frappe.get_doc(FILE, file)))

	def test_a_draft_brought_up_to_date_carries_the_record_of_the_new_proposal_alone(self):
		file, reference, kept = self.renamed()
		number = f"RE-{frappe.generate_hash(length=6)}"
		preview = self.read(file, number)
		actions_site.prepare(preview, reference)
		(current,) = self.records(reference["name"])
		found = record.load(frappe.get_doc(FILE, current).get_content())
		self.assertEqual(found["document"]["document"]["number"], number)
		self.assertFalse(frappe.db.exists(FILE, kept))
		actions_site.prepare(preview, reference)
		self.assertEqual(list(self.records(reference["name"])), [current])
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), reference["name"])

	def test_an_invoice_keeps_its_renamed_record_when_a_copy_of_the_document_is_attached(self):
		_file, reference, _kept = self.renamed()
		actions_site.submit(reference)
		before = self.records(reference["name"])
		copy = make_file("copy.pdf")
		preview = self.read(copy, "RE-COPY") | {
			"action": "documents.attach_to_invoice",
			"kind": "duplicate",
			"target": reference["name"],
		}
		actions_site.attach_to_invoice(preview)
		self.assertEqual(self.records(reference["name"]), before)

	def test_an_invoice_booked_by_hand_gets_the_record_beside_a_file_of_a_similar_name(self):
		name = self.booked_by_hand(f"RE-{frappe.generate_hash(length=6)}")
		mine = file_of(
			json.dumps({"mine": name}).encode(),
			file_name="document-record_mine.json",
			attached_to_doctype=INVOICE,
			attached_to_name=name,
		)
		copy = make_file("copy.pdf")
		preview = self.read(copy, "RE-COPY") | {
			"action": "documents.attach_to_invoice",
			"kind": "duplicate",
			"target": name,
		}
		actions_site.attach_to_invoice(preview)
		(added,) = set(self.records(name)) - {mine}
		self.assertEqual(record.load(frappe.get_doc(FILE, added).get_content())["format"], 1)

	def test_a_file_a_person_attached_under_the_name_of_a_record_is_never_removed(self):
		for case in ("discarded", "deleted"):
			with self.subTest(case=case):
				file, reference, kept = self.renamed()
				theirs = self.by_a_person(reference["name"])
				actions_site.prepare(self.read(file, f"RE-{frappe.generate_hash(length=6)}"), reference)
				(current,) = set(self.records(reference["name"])) - set(theirs)
				self.assertNotEqual(current, kept)
				if case == "discarded":
					actions_site.discard(reference, "settled another way")
				else:
					frappe.db.set_value(
						INVOICE,
						reference["name"],
						"automation_decision",
						"AUTO-DEC-0001",
						update_modified=False,
					)
					frappe.delete_doc(INVOICE, reference["name"])
				self.assertFalse(frappe.db.exists(FILE, current))
				for each in theirs:
					self.assertTrue(frappe.get_doc(FILE, each).get_content())

	def test_a_draft_with_a_file_a_person_named_like_a_record_is_checked_by_its_own_and_submitted(self):
		_file, reference, _kept = self.renamed()
		self.by_a_person(reference["name"])
		actions_site.submit(reference)
		self.assertEqual(frappe.db.get_value(INVOICE, reference["name"], "docstatus"), 1)

	def test_the_acting_user_with_the_roles_the_guide_names_discards_the_draft_it_made(self):
		acting = make_user(GUIDE_USER, [ENGINE, "Accounts User"])
		file = make_file()
		frappe.set_user(acting)
		try:
			self.assertFalse(frappe.has_permission(INVOICE, "delete"))
			reference = actions_site.prepare(self.preview(file), None)
			actions_site.discard(reference, "The proposal was rejected.")
		finally:
			frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists(INVOICE, reference["name"]))
		self.assertFalse(frappe.db.get_value("File", file, "attached_to_name"))

	def test_a_draft_another_user_saved_is_discarded_only_with_the_rights_of_the_acting_user(self):
		acting = make_user(GUIDE_USER, [ENGINE, "Accounts User"])
		reference = actions_site.prepare(self.preview(make_file()), None)
		frappe.set_user(acting)
		try:
			with self.assertRaises(frappe.PermissionError):
				actions_site.discard(reference, "The proposal was rejected.")
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists(INVOICE, reference["name"]))

	def test_the_submitted_draft_agrees_with_its_proposal_and_a_corrected_one_names_the_difference(self):
		file = make_file()
		preview = self.preview(file)
		reference = actions_site.prepare(preview, None)
		document = frappe.get_doc(INVOICE, reference["name"])
		self.assertEqual(actions_site.compare_draft(document, preview).agreement.value, "agreed")
		frappe.db.set_value(INVOICE, reference["name"], "bill_no", "RE-OTHER")
		found = actions_site.compare_draft(frappe.get_doc(INVOICE, reference["name"]), preview)
		self.assertEqual([item.field for item in found.differences], ["Supplier invoice number"])
		pending = actions_site.compare(frappe.get_doc(FILE, make_file("other.pdf")), preview)
		self.assertEqual(pending.agreement.value, "pending")
		attached = actions_site.compare(frappe.get_doc(FILE, file), preview)
		self.assertEqual(attached.compared_with, (INVOICE, reference["name"]))

	def test_a_person_who_corrects_the_draft_and_submits_it_is_compared_field_by_field(self):
		file = make_file()
		preview = self.preview(file)
		reference = actions_site.prepare(preview, None)
		document = frappe.get_doc(INVOICE, reference["name"])
		document.bill_no = "RE-CORRECTED"
		document.items[0].expense_account = self.post
		document.save()
		document.submit()
		found = actions_site.compare_draft(frappe.get_doc(INVOICE, reference["name"]), preview)
		self.assertEqual(found.agreement.value, "disagreed")
		self.assertEqual(
			{item.field: (item.proposed, item.submitted) for item in found.differences},
			{
				"Supplier invoice number": (preview["bill_no"], "RE-CORRECTED"),
				"Item 1: account": (self.office, self.post),
			},
		)
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), reference["name"])

	def test_a_draft_a_person_rejects_by_deleting_it_gives_the_original_back_and_loses_nothing(self):
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		frappe.db.set_value(
			INVOICE, reference["name"], "automation_decision", "AUTO-DEC-0001", update_modified=False
		)
		frappe.delete_doc(INVOICE, reference["name"])
		self.assertFalse(frappe.db.exists(INVOICE, reference["name"]))
		self.assertTrue(frappe.db.exists(FILE, file))
		self.assertIsNone(frappe.db.get_value(FILE, file, "attached_to_name"))
		self.assertEqual(self.records(reference["name"]), {})

	def test_a_draft_of_no_decision_and_a_submitted_invoice_keep_their_files_where_they_are(self):
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		actions_site.release_files(frappe.get_doc(INVOICE, reference["name"]))
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), reference["name"])
		actions_site.submit(reference)
		frappe.db.set_value(
			INVOICE, reference["name"], "automation_decision", "AUTO-DEC-0001", update_modified=False
		)
		actions_site.release_files(frappe.get_doc(INVOICE, reference["name"]))
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), reference["name"])

	def test_a_draft_made_from_an_upload_files_the_entry_through_the_framework_and_keeps_one_copy(self):
		entry, file = make_entry()
		url = frappe.db.get_value(FILE, file, "file_url")
		preview = self.preview(file)
		reference = actions_site.prepare(preview, None)
		self.assertEqual(frappe.db.get_value(QUEUE, entry, "created_document"), reference["name"])
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), entry)
		copies = frappe.get_all(
			FILE, {"attached_to_doctype": INVOICE, "attached_to_name": reference["name"], "file_url": url}
		)
		self.assertEqual(len(copies), 1)
		actions_site.prepare(preview, reference)
		self.assertEqual(frappe.db.count(FILE, {"attached_to_name": reference["name"], "file_url": url}), 1)
		self.assertEqual(len(self.records(reference["name"])), 1)
		self.assertTrue(frappe.get_doc(FILE, file).get_content())

	def test_an_upload_a_person_filed_meanwhile_is_refused_with_the_reason_of_the_framework(self):
		entry, file = make_entry()
		other = actions_site.prepare(self.preview(make_file()), None)
		frappe.get_doc(QUEUE, entry).link_to_document(other["name"])
		with self.assertRaises(actions_site.Refused) as refused:
			actions_site.prepare(self.preview(file), None)
		self.assertIn("filed meanwhile", str(refused.exception))
		self.assertEqual(frappe.db.get_value(QUEUE, entry, "created_document"), other["name"])

	def test_a_draft_made_from_an_upload_that_a_person_deletes_returns_the_entry_to_the_queue(self):
		entry, file = make_entry()
		url = frappe.db.get_value(FILE, file, "file_url")
		reference = actions_site.prepare(self.preview(file), None)
		frappe.delete_doc(INVOICE, reference["name"])
		self.assertFalse(frappe.db.get_value(QUEUE, entry, "created_document"))
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), entry)
		self.assertEqual(frappe.db.count(FILE, {"file_url": url}), 1)
		self.assertTrue(frappe.get_doc(FILE, file).get_content())

	def test_the_draft_of_a_decision_that_is_deleted_says_so_at_the_entry_and_keeps_the_copy_for_the_deletion(
		self,
	):
		entry, file = make_entry()
		url = frappe.db.get_value(FILE, file, "file_url")
		reference = actions_site.prepare(self.preview(file), None)
		frappe.db.set_value(INVOICE, reference["name"], "automation_decision", "x", update_modified=False)
		document = frappe.get_doc(INVOICE, reference["name"])
		actions_site.release_files(document)
		self.assertEqual(frappe.db.count(FILE, {"file_url": url}), 2)
		self.assertTrue(
			frappe.db.exists(
				"Comment",
				{"reference_doctype": QUEUE, "reference_name": entry, "content": ["like", "%deleted%"]},
			)
		)

	def test_a_draft_that_is_discarded_by_the_rules_gives_an_upload_back_without_a_second_copy(self):
		entry, file = make_entry()
		url = frappe.db.get_value(FILE, file, "file_url")
		reference = actions_site.prepare(self.preview(file), None)
		actions_site.discard(reference, "test")
		self.assertFalse(frappe.db.exists(INVOICE, reference["name"]))
		self.assertFalse(frappe.db.get_value(QUEUE, entry, "created_document"))
		self.assertEqual(frappe.db.count(FILE, {"file_url": url}), 1)
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), entry)

	def test_an_upload_that_is_a_copy_of_an_invoice_is_filed_against_that_invoice(self):
		first = make_file()
		reference = actions_site.prepare(self.preview(first), None)
		actions_site.submit(reference)
		entry, file = make_entry("copy.pdf")
		done = actions_site.attach_to_invoice(
			{
				"kind": "duplicate",
				"target": reference["name"],
				"files": [{"file": file}],
				"record": None,
			}
		)
		self.assertEqual(frappe.db.get_value(QUEUE, entry, "created_document"), reference["name"])
		self.assertTrue(frappe.db.exists(FILE, file))
		(item,) = json.loads(done["files"])
		self.assertEqual(item["entry"], entry)
		self.assertEqual(frappe.db.get_value(FILE, item["new"], "attached_to_name"), reference["name"])
		if self.protected:
			with self.assertRaises(actions_site.Refused):
				actions_site.undo_attachment(done, "test")
			self.assertEqual(frappe.db.get_value(QUEUE, entry, "created_document"), reference["name"])
		else:
			actions_site.undo_attachment(done, "test")
			self.assertFalse(frappe.db.get_value(QUEUE, entry, "created_document"))
			self.assertFalse(frappe.db.exists(FILE, item["new"]))
			self.assertTrue(frappe.get_doc(FILE, file).get_content())

	def test_an_upload_that_is_no_invoice_stays_in_the_queue_with_the_reason_and_is_never_deleted(self):
		entry, file = make_entry("mahnung.pdf")
		done = actions_site.file_away({"files": [{"file": file}], "document_type": "reminder"})
		self.assertEqual(frappe.db.get_value(FILE, file, "folder"), actions_site.FILED)
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), entry)
		self.assertFalse(frappe.db.get_value(QUEUE, entry, "created_document"))
		self.assertTrue(
			frappe.db.exists(
				"Comment",
				{
					"reference_doctype": QUEUE,
					"reference_name": entry,
					"content": ["like", "%stays in the queue%"],
				},
			)
		)
		self.assertEqual(json.loads(done["folders"]), {})
		actions_site.undo_filing(done, "test")
		self.assertTrue(frappe.db.exists(QUEUE, entry))

	def test_the_file_of_an_entry_is_in_the_intake_while_it_waits_and_on_the_document_once_it_is_filed(self):
		_entry, file = make_entry()
		document = frappe.get_doc(FILE, file)
		self.assertEqual(actions_site.file_values(document), (None, intake.INTAKE))
		reference = actions_site.prepare(self.preview(file), None)
		self.assertEqual(
			actions_site.file_values(frappe.get_doc(FILE, file)),
			((INVOICE, reference["name"]), intake.INTAKE),
		)

	def test_a_file_deleted_since_the_decision_is_refused_with_a_sentence_by_every_action(self):
		file = make_file("weg.pdf")
		preview = self.preview(file)
		frappe.delete_doc(FILE, file, ignore_permissions=True, force=True)
		for action, given in (
			(actions_site.prepare, (preview, None)),
			(
				actions_site.attach_to_invoice,
				({"kind": "duplicate", "target": "x", "files": preview["files"], "record": None},),
			),
			(actions_site.file_away, ({"files": preview["files"], "document_type": "reminder"},)),
		):
			with self.subTest(action=action.__name__), self.assertRaises(actions_site.Refused) as refused:
				action(*given)
			self.assertIn("was deleted", str(refused.exception))

	def test_a_document_seen_before_is_added_to_the_invoice_that_exists_as_a_file_of_its_own(self):
		first = make_file()
		reference = actions_site.prepare(self.preview(first), None)
		actions_site.submit(reference)
		second = make_file("copy.pdf")
		preview = {
			"action": "documents.attach_to_invoice",
			"kind": "duplicate",
			"target": reference["name"],
			"files": [{"file": second, "name": "copy.pdf", "role": "document"}],
			"record": RECORD,
		}
		done = actions_site.attach_to_invoice(preview)
		self.assertEqual(done["name"], reference["name"])
		self.assertFalse(frappe.db.exists(FILE, second))
		names = frappe.get_all(FILE, {"attached_to_name": reference["name"]}, pluck="file_name")
		self.assertIn(json.loads(done["files"])[0]["file_name"], names)
		self.assertEqual(len(self.records(reference["name"])), 1)
		self.assertEqual(frappe.db.get_value(FILE, first, "attached_to_name"), reference["name"])
		self.assertEqual(frappe.db.get_value(INVOICE, reference["name"], "docstatus"), 1)
		self.assertTrue(frappe.get_doc(FILE, json.loads(done["files"])[0]["new"]).get_content())

	def test_the_files_of_a_submitted_invoice_come_back_only_where_the_invoice_lets_them_go(self):
		reference = actions_site.prepare(self.preview(make_file()), None)
		actions_site.submit(reference)
		second = make_file("copy.pdf")
		done = actions_site.attach_to_invoice(
			{
				"kind": "duplicate",
				"target": reference["name"],
				"files": [{"file": second}],
				"record": None,
			}
		)
		name = json.loads(done["files"])[0]["file_name"]
		if self.protected:
			with self.assertRaises(actions_site.Refused):
				actions_site.undo_attachment(done, "test")
			self.assertTrue(
				frappe.db.exists(FILE, {"file_name": name, "attached_to_name": reference["name"]})
			)
			self.assertFalse(frappe.db.exists(FILE, {"file_name": name, "folder": FOLDER}))
		else:
			actions_site.undo_attachment(done, "test")
			self.assertFalse(
				frappe.db.exists(FILE, {"file_name": name, "attached_to_name": reference["name"]})
			)
			self.assertTrue(frappe.db.exists(FILE, {"file_name": name, "folder": FOLDER}))

	def test_the_files_of_a_draft_a_person_submitted_stay_attached_for_good(self):
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		actions_site.submit(reference)
		self.assertEqual(frappe.db.get_value(FILE, file, "attached_to_name"), reference["name"])
		self.assertEqual(len(self.records(reference["name"])), 1)
		if self.protected:
			with self.assertRaises(frappe.ValidationError):
				frappe.delete_doc(FILE, file, ignore_permissions=True, force=True)

	def test_a_credit_note_of_the_tax_alone_is_a_comment_at_the_invoice_it_names(self):
		bill = f"RE-{frappe.generate_hash(length=6)}"
		reference = actions_site.prepare(self.preview(make_file(), bill_no=bill), None)
		actions_site.submit(reference)
		note = make_file("gutschrift.pdf")
		preview = {
			"kind": "tax_change_proposal",
			"target": None,
			"company": COMPANY,
			"supplier": SUPPLIES,
			"refunded_invoice": bill,
			"files": [{"file": note, "name": "gutschrift.pdf", "role": "document"}],
			"record": RECORD,
		}
		done = actions_site.attach_to_invoice(preview)
		self.assertEqual(done["name"], reference["name"])
		comments = frappe.get_all(
			"Comment", {"reference_doctype": INVOICE, "reference_name": reference["name"]}, pluck="content"
		)
		self.assertTrue(any("proposal" in text for text in comments))
		with self.assertRaises(actions_site.Refused):
			actions_site.attach_to_invoice({**preview, "refunded_invoice": "RE-NONE"})

	def test_what_is_no_invoice_is_filed_away_and_put_back(self):
		file = make_file("mahnung.pdf")
		preview = {"files": [{"file": file}], "document_type": "reminder"}
		done = actions_site.file_away(preview)
		self.assertEqual(frappe.db.get_value(FILE, file, "folder"), actions_site.FILED)
		actions_site.undo_filing(done, "test")
		self.assertEqual(frappe.db.get_value(FILE, file, "folder"), FOLDER)

	def test_a_file_on_a_posted_document_is_filed_away_with_a_comment_that_names_the_document(self):
		file = make_file("beleg.pdf")
		posted = "Purchase Invoice ACC-PINV-2026-00001"
		preview = {"files": [{"file": file}], "document_type": "invoice", "posted_document": posted}
		actions_site.file_away(preview)
		self.assertEqual(frappe.db.get_value(FILE, file, "folder"), actions_site.FILED)
		comments = frappe.get_all(
			"Comment", {"reference_doctype": FILE, "reference_name": file}, pluck="content"
		)
		self.assertTrue(any(posted in text for text in comments))
		self.assertFalse(any("not an invoice" in text for text in comments))

	def test_an_invoice_is_linked_to_the_decision_that_names_its_draft_unless_the_decision_is_a_shadow_decision(
		self,
	):
		reference = actions_site.prepare(self.preview(make_file()), None)

		class Decision(dict):
			name = "AUTO-DEC-0001"

		field = "automation_decision"
		actions_site.link_decision(
			Decision(compared_type=INVOICE, compared_document=reference["name"], mode="Shadow")
		)
		self.assertFalse(frappe.db.get_value(INVOICE, reference["name"], field))
		actions_site.link_decision(
			Decision(compared_type=INVOICE, compared_document=reference["name"], mode="Proposal")
		)
		self.assertEqual(frappe.db.get_value(INVOICE, reference["name"], field), "AUTO-DEC-0001")
		actions_site.link_decision(
			Decision(compared_type=INVOICE, compared_document=reference["name"], mode="Proposal", name="X")
		)
		self.assertEqual(frappe.db.get_value(INVOICE, reference["name"], field), "AUTO-DEC-0001")
		actions_site.link_decision(
			Decision(result_type="Journal Entry", result_document="JV-1", mode="Automatic")
		)
		self.assertTrue(frappe.get_meta(INVOICE).has_field(field))


class DocumentsActionsSiteTest(DocumentsActions, AccountingSiteTestCase):
	"""The actions on a site that lets the files of submitted documents be changed."""


class ProtectedDocumentsActionsSiteTest(DocumentsActions, AccountingSiteTestCase):
	"""The same tests on a site that keeps its accounting evidence unchangeable: a File that hangs on a submitted
	Purchase Invoice can no longer be moved, changed or deleted, a new File can still be added."""

	protected = True

	def test_a_file_cannot_be_deleted_from_a_submitted_invoice_but_one_can_be_added(self):
		reference = actions_site.prepare(self.preview(make_file()), None)
		actions_site.submit(reference)
		attached = frappe.get_all(FILE, {"attached_to_name": reference["name"]}, pluck="name")
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(FILE, attached[0], ignore_permissions=True, force=True)
		added = (
			frappe.get_doc(
				{
					"doctype": FILE,
					"file_name": "more.txt",
					"content": b"more",
					"is_private": 1,
					"attached_to_doctype": INVOICE,
					"attached_to_name": reference["name"],
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		self.assertTrue(frappe.db.exists(FILE, added))

	def test_a_draft_that_is_discarded_still_gives_its_files_back_while_it_is_a_draft(self):
		file = make_file()
		reference = actions_site.prepare(self.preview(file), None)
		actions_site.discard(reference, "settled another way")
		self.assertIsNone(frappe.db.get_value(FILE, file, "attached_to_name"))
