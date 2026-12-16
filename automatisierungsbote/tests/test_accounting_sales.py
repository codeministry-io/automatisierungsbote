"""The trigger of the accounting pack on a submitted Sales Invoice, without Frappe: which invoices are a case, the facts
of one, and which attached file is its PDF. Every value is invented."""

from datetime import date
from types import SimpleNamespace
from unittest import TestCase

from automatisierungsbote.core.registry import Kind, build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import sales, sales_site

VALUES = {
	"name": "INV-0001",
	"company": "Example GmbH",
	"customer": "Example Customer",
	"posting_date": date(2030, 1, 2),
	"is_return": 0,
}
PDF = {"name": "FILE-1", "file_name": "INV-0001.pdf", "folder": "Home/Sales Invoice/Example Customer"}


class TriggerTest(TestCase):
	def setUp(self):
		self.registry = build(PACKS)

	def test_the_pack_declares_it_on_the_submit_with_its_facts(self):
		trigger = self.registry.get(Kind.TRIGGER, "sales.invoice_submitted").declaration
		self.assertEqual(
			(trigger.document_type, trigger.event, trigger.company_field, trigger.date_field),
			("Sales Invoice", "on_submit", "company", "posting_date"),
		)
		self.assertTrue(trigger.only_with_rule)
		self.assertEqual(trigger.pending_fields, ("docstatus",))
		self.assertEqual([trigger.pending({"docstatus": each}) for each in (0, 1, 2)], [False, True, False])
		self.assertIs(trigger.applies, sales.applies)
		self.assertEqual(
			{fact.key for fact in self.registry.facts("sales.invoice_submitted")},
			{fact.key for fact in sales.FACTS},
		)
		self.assertIs(
			self.registry.get(Kind.FACT_PROVIDER, "sales.invoice").declaration.provide, sales_site.provide
		)

	def test_an_invoice_and_a_credit_note_are_a_case_a_draft_and_a_cancelled_one_are_not(self):
		for docstatus, is_return, expected in ((1, 0, True), (1, 1, True), (0, 0, False), (2, 0, False)):
			with self.subTest(docstatus=docstatus, is_return=is_return):
				document = SimpleNamespace(doctype="Sales Invoice", docstatus=docstatus, is_return=is_return)
				self.assertIs(sales.applies(document), expected)
		self.assertFalse(sales.applies(SimpleNamespace(doctype="Purchase Invoice", docstatus=1)))
		self.assertFalse(sales.applies(SimpleNamespace()))

	def test_the_file_is_a_fact_the_delivery_pack_can_send(self):
		facts = {fact.key: fact for fact in sales.FACTS}
		self.assertEqual(facts["sales_invoice_file"].document_type, "File")
		self.assertEqual(facts["sales_invoice"].document_type, "Sales Invoice")


class MadeFileTest(TestCase):
	"""The PDF of an invoice is the one the site made of it when it was submitted, and no other."""

	def made(self, *files, invoice="INV-0001"):
		file, problem = sales.made_file(invoice, files)
		return file["name"] if file else None, problem

	def test_the_pdf_under_the_name_of_the_invoice_in_the_folder_of_the_invoices(self):
		for name, folder in (
			("INV-0001.pdf", "Home/Sales Invoice"),
			("INV-0001.pdf", "Home/Sales Invoice/Example Customer"),
			("INV-00010a1b2c.pdf", "Home/Sales Invoice"),
		):
			with self.subTest(name=name, folder=folder):
				self.assertEqual(
					self.made({"name": "FILE-1", "file_name": name, "folder": folder}), ("FILE-1", None)
				)
		slashed = {"name": "FILE-1", "file_name": "INV-2030-1.pdf", "folder": "Home/Sales Invoice"}
		self.assertEqual(self.made(slashed, invoice="INV/2030/1"), ("FILE-1", None))

	def test_an_amended_invoice_is_not_sent_as_the_pdf_it_brought_along(self):
		amended = PDF | {"name": "FILE-2", "file_name": "INV-0001-1.pdf"}
		self.assertEqual(self.made(PDF, invoice="INV-0001-1"), (None, "file_unidentified"))
		self.assertEqual(self.made(PDF, amended, invoice="INV-0001-1"), ("FILE-2", None))

	def test_any_other_pdf_and_one_a_person_uploaded_under_the_name_are_not_the_invoice(self):
		for changes in (
			{"file_name": "Timesheet.pdf"},
			{"file_name": "INV-0001 draft.pdf"},
			{"file_name": "INV-0001x1b2c3.pdf"},
			{"folder": "Home/Attachments"},
			{"folder": "Home/Sales Invoice 2"},
			{"folder": None},
		):
			with self.subTest(changes=changes):
				self.assertEqual(self.made(PDF | changes), (None, "file_unidentified"))

	def test_none_yet_and_several_that_could_be_it(self):
		self.assertEqual(self.made(), (None, "file_missing"))
		self.assertEqual(self.made({"name": "FILE-2", "file_name": "INV-0001.xml"}), (None, "file_missing"))
		self.assertEqual(
			self.made(PDF, PDF | {"name": "FILE-2", "file_name": "INV-0001a1b2c3.pdf"}),
			(None, "file_several"),
		)


class FactsTest(TestCase):
	def test_the_invoice_its_company_customer_day_and_the_pdf_made_of_it(self):
		self.assertEqual(
			sales.facts(
				VALUES,
				[PDF, {"name": "FILE-2", "file_name": "INV-0001.xml"}, PDF | {"file_name": "Timesheet.pdf"}],
				kind="pdf",
				digest="0" * 64,
			),
			{
				"sales_invoice": "INV-0001",
				"sales_invoice_company": "Example GmbH",
				"sales_invoice_customer": "Example Customer",
				"sales_invoice_date": date(2030, 1, 2),
				"sales_invoice_is_return": False,
				"sales_invoice_pdfs": 2,
				"sales_invoice_file": "FILE-1",
				"sales_invoice_file_kind": "pdf",
				"sales_invoice_file_digest": "0" * 64,
			},
		)

	def test_without_the_pdf_the_facts_say_why_and_name_no_content(self):
		found = sales.facts(VALUES, [], kind="pdf", digest="0" * 64)
		self.assertEqual(found["sales_invoice_file_problem"], "file_missing")
		for key in ("sales_invoice_file", "sales_invoice_file_kind", "sales_invoice_file_digest"):
			with self.subTest(key=key):
				self.assertNotIn(key, found)

	def test_a_credit_note_says_so_and_what_is_empty_is_unknown(self):
		found = sales.facts({"name": "INV-0002", "is_return": 1, "customer": " "}, [PDF])
		self.assertTrue(found["sales_invoice_is_return"])
		for key in ("sales_invoice_company", "sales_invoice_customer", "sales_invoice_date"):
			with self.subTest(key=key):
				self.assertNotIn(key, found)

	def test_an_invoice_that_is_gone_has_no_facts(self):
		self.assertEqual(sales.facts({}, []), {})

	def test_a_file_without_a_name_is_judged_by_its_address(self):
		for row, count in (
			({"name": "FILE-1", "file_name": None, "file_url": "/private/files/a.pdf"}, 1),
			({"name": "FILE-1"}, 0),
		):
			with self.subTest(row=row):
				self.assertEqual(sales.facts(VALUES, [row])["sales_invoice_pdfs"], count)
