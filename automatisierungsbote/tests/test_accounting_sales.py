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
PDF = {"name": "FILE-1", "file_name": "INV-0001.pdf"}


class TriggerTest(TestCase):
	def setUp(self):
		self.registry = build(PACKS)

	def test_the_pack_declares_it_on_the_submit_with_its_facts(self):
		trigger = self.registry.get(Kind.TRIGGER, "sales.invoice_submitted").declaration
		self.assertEqual(
			(trigger.document_type, trigger.event, trigger.company_field, trigger.date_field),
			("Sales Invoice", "on_submit", "company", "posting_date"),
		)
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


class FactsTest(TestCase):
	def test_the_invoice_its_company_customer_day_and_its_one_pdf(self):
		self.assertEqual(
			sales.facts(VALUES, [PDF, {"name": "FILE-2", "file_name": "INV-0001.xml"}]),
			{
				"sales_invoice": "INV-0001",
				"sales_invoice_company": "Example GmbH",
				"sales_invoice_customer": "Example Customer",
				"sales_invoice_date": date(2030, 1, 2),
				"sales_invoice_is_return": False,
				"sales_invoice_pdfs": 1,
				"sales_invoice_file": "FILE-1",
			},
		)

	def test_no_pdf_yet_or_several_leave_the_file_unknown_and_say_how_many(self):
		for files, count in (
			([], 0),
			([{"name": "FILE-2", "file_name": "INV-0001.xml"}], 0),
			([PDF, {"name": "FILE-3", "file_name": "Timesheet.PDF"}], 2),
		):
			with self.subTest(count=count):
				found = sales.facts(VALUES, files)
				self.assertNotIn("sales_invoice_file", found)
				self.assertEqual(found["sales_invoice_pdfs"], count)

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
