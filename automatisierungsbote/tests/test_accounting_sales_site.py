"""The facts of a submitted Sales Invoice on a site: its fields, and the PDF attached to it, also when it is attached
only later. The invoices are written without their controller: the test reads what such an invoice holds, not how
ERPNext posts it. Every value is invented."""

from unittest import mock

import frappe
from frappe.utils import getdate

from automatisierungsbote import engine
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import sales, sales_site
from automatisierungsbote.tests import documents_files as files
from automatisierungsbote.tests.helpers import COMPANY, site_guard
from automatisierungsbote.tests.test_engine import EngineTestCase

setUpModule, tearDownModule = site_guard()


class SalesSiteTest(EngineTestCase):
	def setUp(self):
		super().setUp()
		self.use_registry(build(PACKS))

	def invoice(self, **changes):
		document = frappe.get_doc(
			{
				"doctype": sales.DOCTYPE,
				"company": COMPANY,
				"customer": "Example Customer",
				"posting_date": "2026-11-30",
				"docstatus": 1,
			}
			| changes
		)
		document.name = f"INV-{frappe.generate_hash(length=8)}"
		document.db_insert()
		return frappe.get_doc(sales.DOCTYPE, document.name)

	def attach(self, document, name: str, content: bytes):
		return (
			frappe.get_doc(
				{
					"doctype": "File",
					"file_name": name,
					"content": content,
					"is_private": 1,
					"attached_to_doctype": sales.DOCTYPE,
					"attached_to_name": document.name,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def test_the_invoice_waits_for_its_pdf_and_names_it_once_it_is_attached(self):
		document = self.invoice()
		self.assertTrue(sales.applies(document))
		before = sales_site.provide(document)
		self.assertEqual((before["sales_invoice_pdfs"], "sales_invoice_file" in before), (0, False))
		self.attach(document, f"{document.name}.xml", b"<Invoice/>")
		file = self.attach(document, f"{document.name}.pdf", files.pdf([f"Invoice {document.name}"]))
		self.assertEqual(
			sales_site.provide(document),
			{
				"sales_invoice": document.name,
				"sales_invoice_company": COMPANY,
				"sales_invoice_customer": "Example Customer",
				"sales_invoice_date": getdate("2026-11-30"),
				"sales_invoice_is_return": False,
				"sales_invoice_pdfs": 1,
				"sales_invoice_file": file,
			},
		)

	def test_two_pdf_files_name_none_and_those_of_another_invoice_do_not_count(self):
		document, other = self.invoice(is_return=1), self.invoice()
		self.attach(other, "other.pdf", files.pdf(["Other invoice"]))
		self.assertEqual(sales_site.provide(document)["sales_invoice_pdfs"], 0)
		self.attach(document, "invoice.pdf", files.pdf(["Invoice"]))
		self.attach(document, "timesheet.pdf", files.pdf(["Timesheet"]))
		found = sales_site.provide(document)
		self.assertEqual((found["sales_invoice_pdfs"], "sales_invoice_file" in found), (2, False))
		self.assertTrue(found["sales_invoice_is_return"])

	def test_a_pdf_attached_after_the_first_evaluation_has_the_case_looked_at_again(self):
		"""The site may make the PDF in a job of its own, which can end after the evaluation."""
		with self.scheduled():
			document = self.invoice()
		with (
			mock.patch.object(engine, "look_again") as look_again,
			self.scheduled(),
		):
			self.attach(document, "data.xml", b"<Invoice/>")
			look_again.assert_not_called()
			self.attach(document, "invoice.pdf", files.pdf(["Invoice"]))
		look_again.assert_called_once_with(sales.DOCTYPE, document.name)

	def test_the_pdf_of_the_submit_itself_is_there_whichever_hook_runs_first(self):
		"""The evaluation is scheduled for after the commit, so what the request attaches is there in either order."""
		for attach_first in (True, False):
			with self.subTest(attach_first=attach_first), self.scheduled() as scheduled:
				document = self.invoice()
				steps = [
					lambda doc=document: self.attach(doc, "invoice.pdf", files.pdf([doc.name])),
					lambda doc=document: engine.on_document_event(doc, "on_submit"),
				]
				for step in steps if attach_first else reversed(steps):
					step()
				self.assertIn((sales.DOCTYPE, document.name, 1), scheduled)
				self.assertEqual(sales_site.provide(document)["sales_invoice_pdfs"], 1)
