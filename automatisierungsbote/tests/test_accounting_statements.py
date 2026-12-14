"""The trigger of the accounting pack on a Bank Statement that the transport of the bank data inserts: which documents
it takes, the facts it reads from the fields of a statement, and that a rule on it may send the statement's file with
the delivery pack. Every value here is invented."""

from datetime import date, datetime
from types import SimpleNamespace
from unittest import TestCase

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Kind, Registry, build
from automatisierungsbote.packs import PACKS, accounting
from automatisierungsbote.packs.accounting import statements, statements_site
from automatisierungsbote.packs.delivery import sending
from automatisierungsbote.records.parameters import ParameterProblem, fact_problems

VALUES = {
	"name": "BST-0001",
	"company": "Beispiel GmbH",
	"bank_account": "Giro - Beispielbank",
	"statement_year": 2026,
	"statement_number": 11,
	"file": "/private/files/kontoauszug-2026-11.pdf",
	"file_name": "kontoauszug-2026-11.pdf",
	"creation": datetime(2026, 12, 1, 6, 30, 15),
}


class StatementTriggerTest(TestCase):
	def setUp(self):
		self.registry = Registry()
		accounting.register(self.registry)

	def test_the_trigger_is_the_insert_of_a_bank_statement_dated_by_its_creation(self):
		(trigger,) = self.registry.triggers_for("Bank Statement", "after_insert")
		self.assertEqual(trigger.name, "bank.statement_inserted")
		self.assertEqual(trigger.company_field, "company")
		self.assertIs(trigger.date_of, statements_site.date_of)
		self.assertIs(trigger.missed, statements_site.missed)
		self.assertIsNone(trigger.company_of)
		document = SimpleNamespace(
			doctype="Bank Statement", company="Beispiel GmbH", creation=VALUES["creation"]
		)
		document.get = lambda field: getattr(document, field, None)
		self.assertEqual(trigger.company_in(document), "Beispiel GmbH")
		self.assertEqual(trigger.date_in(document), VALUES["creation"])

	def test_it_applies_to_a_bank_statement_only(self):
		(trigger,) = self.registry.triggers_for("Bank Statement", "after_insert")
		self.assertTrue(trigger.applies(SimpleNamespace(doctype="Bank Statement")))
		self.assertFalse(trigger.applies(SimpleNamespace(doctype="Bank Transaction")))
		self.assertFalse(trigger.applies(SimpleNamespace(doctype="File")))
		self.assertFalse(trigger.applies(object()))

	def test_the_facts_of_the_trigger_and_what_they_name(self):
		facts = {fact.key: fact for fact in self.registry.facts("bank.statement_inserted")}
		self.assertEqual(
			{key: fact.type for key, fact in facts.items()},
			{
				"bank_statement": FactType.CODE,
				"statement_company": FactType.TEXT,
				"statement_bank_account": FactType.TEXT,
				"statement_bank": FactType.TEXT,
				"statement_year": FactType.NUMBER,
				"statement_number": FactType.NUMBER,
				"statement_date": FactType.DATE,
				"statement_file": FactType.TEXT,
				"statement_file_name": FactType.TEXT,
			},
		)
		self.assertEqual(
			{key: fact.document_type for key, fact in facts.items() if fact.document_type},
			{
				"bank_statement": "Bank Statement",
				"statement_company": "Company",
				"statement_bank_account": "Bank Account",
				"statement_bank": "Bank",
				"statement_file": "File",
			},
		)
		provider = self.registry.fact_provider("bank.statement")
		self.assertIs(provider.provide, statements_site.provide)
		self.assertEqual(provider.triggers, ("bank.statement_inserted",))

	def test_its_facts_are_not_those_of_a_bank_transaction(self):
		self.assertFalse(
			{fact.key for fact in self.registry.facts("bank.statement_inserted")}
			& {fact.key for fact in self.registry.facts("bank.transaction_submitted")}
		)

	def test_a_rule_on_it_may_send_the_file_of_the_statement_with_the_facts_in_the_path(self):
		registry = build(PACKS)
		facts = registry.facts("bank.statement_inserted")
		self.assertEqual(
			fact_problems(
				sending.PARAMETERS,
				{
					"file_fact": "statement_file",
					"path": "{statement_company}/{statement_year}/",
					"fields": "bank: {statement_bank}\nday: {statement_date}",
				},
				facts,
			),
			(),
		)
		self.assertEqual(
			fact_problems(sending.PARAMETERS, {"file_fact": "statement_file_name"}, facts),
			(ParameterProblem("file_fact", "fact_not_of_type", "statement_file_name", "File"),),
		)

	def test_the_packs_declare_no_trigger_twice(self):
		self.assertEqual(build(PACKS).names(Kind.TRIGGER).count("bank.statement_inserted"), 1)


class StatementFactsTest(TestCase):
	def test_reads_the_fields_the_bank_and_the_file(self):
		self.assertEqual(
			statements.facts(VALUES, bank="Beispielbank", file="a1b2c3d4e5"),
			{
				"bank_statement": "BST-0001",
				"statement_company": "Beispiel GmbH",
				"statement_bank_account": "Giro - Beispielbank",
				"statement_bank": "Beispielbank",
				"statement_year": 2026,
				"statement_number": 11,
				"statement_date": date(2026, 12, 1),
				"statement_file": "a1b2c3d4e5",
				"statement_file_name": "kontoauszug-2026-11.pdf",
			},
		)

	def test_the_fields_it_reads_are_the_ones_it_names(self):
		self.assertEqual(
			set(statements.FIELDS),
			{
				"name",
				"company",
				"bank_account",
				"statement_year",
				"statement_number",
				"file",
				"file_name",
				"creation",
			},
		)

	def test_a_year_or_number_the_transport_did_not_know_is_unknown(self):
		for value in (0, -1, None, "11", 11.0, True):
			with self.subTest(value=value):
				found = statements.facts({**VALUES, "statement_year": value, "statement_number": value})
				self.assertNotIn("statement_year", found)
				self.assertNotIn("statement_number", found)

	def test_a_file_that_is_not_attached_yet_and_an_unknown_bank_are_unknown(self):
		found = statements.facts(VALUES)
		self.assertNotIn("statement_file", found)
		self.assertNotIn("statement_bank", found)
		self.assertEqual(found["statement_file_name"], "kontoauszug-2026-11.pdf")

	def test_an_empty_or_unreadable_field_is_unknown(self):
		found = statements.facts(
			{"name": " ", "company": None, "bank_account": 7, "file_name": "", "creation": "not a day"},
			bank="",
			file="  ",
		)
		self.assertEqual(found, {})
		self.assertEqual(statements.facts({}), {})

	def test_texts_are_trimmed(self):
		found = statements.facts({"name": " BST-0002 ", "company": "Beispiel GmbH "}, bank=" Beispielbank")
		self.assertEqual(
			found,
			{
				"bank_statement": "BST-0002",
				"statement_company": "Beispiel GmbH",
				"statement_bank": "Beispielbank",
			},
		)


class DayOfTest(TestCase):
	def test_the_day_of_a_moment_as_the_site_gives_it(self):
		cases = (
			(datetime(2026, 12, 1, 23, 59, 59), date(2026, 12, 1)),
			(date(2026, 12, 2), date(2026, 12, 2)),
			("2026-12-03 06:30:15.123456", date(2026, 12, 3)),
			(" 2026-12-04 ", date(2026, 12, 4)),
			("2026-12-05T08:00:00", date(2026, 12, 5)),
			("05.12.2026", None),
			("", None),
			(None, None),
			(20261205, None),
		)
		for value, expected in cases:
			with self.subTest(value=value):
				self.assertEqual(statements.day_of(value), expected)
				if expected is not None:
					self.assertNotIsInstance(statements.day_of(value), datetime)
