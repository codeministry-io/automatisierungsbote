"""The trigger of the accounting pack on a Bank Statement on a site that has the DocType: the facts read from the
statement, its Bank Account and the File attached to it, its day computed from its creation, the query of the sweep
and the insert that schedules its evaluation. A site without the DocType skips these tests; the trigger asks nothing
of it there.

The rows are written without their controller, which belongs to the app that brings the DocType: the test reads what
such a statement holds, not how that app checks it. Every value here is invented."""

import frappe
from frappe.utils import add_days, getdate, now_datetime

from automatisierungsbote import engine, site_registry
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import statements, statements_site
from automatisierungsbote.tests import documents_files as files
from automatisierungsbote.tests.helpers import COMPANY, site_guard
from automatisierungsbote.tests.test_engine import EngineTestCase

setUpModule, tearDownModule = site_guard()

DOCTYPE = "Bank Statement"
BANK = "Automatisierungsbote Beispielbank"
ACCOUNT = f"Giro - {BANK}"


class StatementSiteTest(EngineTestCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("DocType", DOCTYPE):
			self.skipTest("this site has no Bank Statement")
		self.use_registry(build(PACKS))
		if not frappe.db.exists("Bank", BANK):
			frappe.get_doc({"doctype": "Bank", "bank_name": BANK}).insert(ignore_permissions=True)
		if not frappe.db.exists("Bank Account", ACCOUNT):
			account = frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "Giro",
					"bank": BANK,
					"company": COMPANY,
					"is_company_account": 1,
				}
			)
			account.name = ACCOUNT
			account.db_insert()

	def statement(self, *, year: int = 2026, number: int = 11, attach: bool = True):
		"""A Bank Statement with its private file, attached as the app that brings the DocType attaches it, or not yet."""
		name = f"BST-{frappe.generate_hash(length=8)}"
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"kontoauszug-{name}.pdf",
				"content": files.pdf([f"Example statement {name}"]),
				"is_private": 1,
			}
		).insert(ignore_permissions=True)
		document = frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"bank_account": ACCOUNT,
				"company": COMPANY,
				"statement_year": year,
				"statement_number": number,
				"file": file.file_url,
				"file_name": file.file_name,
			}
		)
		document.name = name
		document.db_insert()
		if attach:
			file.db_set(
				{"attached_to_doctype": DOCTYPE, "attached_to_name": name, "attached_to_field": "file"}
			)
		return frappe.get_doc(DOCTYPE, name), file.name

	def test_the_facts_of_a_statement_name_its_bank_and_its_attached_file(self):
		document, file = self.statement()
		facts = statements_site.provide(document)
		self.assertEqual(
			{key: facts[key] for key in facts if key != "statement_date"},
			{
				"bank_statement": document.name,
				"statement_company": COMPANY,
				"statement_bank_account": ACCOUNT,
				"statement_bank": BANK,
				"statement_year": 2026,
				"statement_number": 11,
				"statement_file": file,
				"statement_file_name": document.file_name,
			},
		)
		self.assertEqual(facts["statement_date"], getdate(document.creation))

	def test_a_file_not_yet_attached_and_an_unknown_year_and_number_are_unknown(self):
		document, _file = self.statement(year=0, number=0, attach=False)
		facts = statements_site.provide(document)
		for key in ("statement_file", "statement_year", "statement_number"):
			with self.subTest(fact=key):
				self.assertNotIn(key, facts)

	def test_the_day_is_the_creation_and_the_sweep_finds_the_statements_of_the_company(self):
		document, _file = self.statement()
		self.assertEqual(getdate(statements_site.date_of(document)), getdate(document.creation))
		table = frappe.qb.DocType(DOCTYPE)
		start = add_days(now_datetime(), -1)
		found = statements_site.missed(COMPANY, start).select(table.name).run(pluck=True)
		self.assertIn(document.name, found)
		later = (
			statements_site.missed(COMPANY, add_days(now_datetime(), 1)).select(table.name).run(pluck=True)
		)
		self.assertNotIn(document.name, later)
		other = statements_site.missed("No Such Company", start).select(table.name).run(pluck=True)
		self.assertNotIn(document.name, other)

	def test_the_insert_of_a_statement_schedules_its_evaluation(self):
		document, _file = self.statement()
		with self.scheduled() as scheduled:
			engine.on_document_event(document, "after_insert")
		self.assertEqual(scheduled, [(DOCTYPE, document.name, 1)])

	def test_the_trigger_is_declared_for_the_doctype(self):
		(trigger,) = site_registry.registry().triggers_for(DOCTYPE, "after_insert")
		self.assertEqual(trigger.name, statements.TRIGGER)
