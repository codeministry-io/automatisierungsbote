"""The structure of a document, defined once, and what is derived from it."""

import json
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core import questions
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.questions import Question, read_answer
from automatisierungsbote.packs.documents import credit_notes, duplicates, einvoice, fixed_rules, schema
from automatisierungsbote.packs.documents.supplier import SupplierReading

READING = {
	"document": {
		"number": "RE-2026-0042",
		"issue_date": "2026-11-03",
		"type": "invoice",
		"currency": "EUR",
		"notes": [{"text": "Thank you for your order."}],
	},
	"seller": {
		"name": "Beispiel Werkzeuge GmbH",
		"street": "Musterweg 1",
		"postcode": "10115",
		"city": "Berlin",
		"country": "DE",
		"vat_id": "DE123456789",
	},
	"buyer": {"name": "Muster Handel GmbH"},
	"addressee": {"kind": "company", "name_as_printed": "Muster Handel GmbH", "evidence": "line 1"},
	"payment": {
		"means": "transfer",
		"debited_iban": "DE89370400440532013000",
		"accounts": [
			{"iban": "DE02120300000000202051", "role": "payee"},
			{"iban": "DE89370400440532013000", "role": "debited_own_account"},
			{"iban": "DE91100000000123456789", "role": "other"},
		],
	},
	"totals": {"total_net": "100.00", "total_vat": "19.00", "total_gross": "119.00", "amount_due": "119.00"},
	"vat_breakdown": [
		{"category": "standard", "rate": "19", "taxable_amount": "100.00", "tax_amount": "19.00"}
	],
	"lines": [
		{"position": "1", "item_name": "Hammer", "quantity": "2", "unit_net_price": "50.00"},
		{"position": "2", "item_name": "Nails", "quantity": "1", "unit_net_price": "0.00"},
	],
	"documents": {"count": "1", "further": [{"kind": "invoice", "page_from": "3", "page_to": "4"}]},
}


class TestDefinition(TestCase):
	def test_the_sections_and_lists_are_the_ones_of_the_einvoice(self):
		self.assertIs(einvoice.SECTIONS, schema.SECTIONS)
		self.assertIs(einvoice.LISTS, schema.LISTS)
		self.assertIs(einvoice.SECTION_LISTS, schema.SECTION_LISTS)
		self.assertIs(einvoice.complete, schema.complete)
		self.assertIs(einvoice.DOCUMENT_TYPES, schema.DOCUMENT_TYPES)
		self.assertIs(einvoice.VAT_CATEGORIES, schema.VAT_CATEGORIES)
		self.assertIs(einvoice.PAYMENT_MEANS, schema.PAYMENT_MEANS)

	def test_the_sections_derive_from_the_definition(self):
		self.assertEqual(
			set(schema.SECTIONS),
			{
				"document",
				"seller",
				"buyer",
				"addressee",
				"payee",
				"delivery",
				"payment",
				"totals",
				"documents",
			},
		)
		self.assertEqual(set(schema.LISTS), {"vat_breakdown", "lines", "uncertain"})
		self.assertEqual(schema.SECTIONS["addressee"], ("kind", "name_as_printed", "evidence"))
		self.assertEqual(schema.SECTIONS["documents"], ("count",))
		self.assertEqual(
			schema.SECTION_LISTS["documents"],
			{"further": ("kind", "page_from", "page_to", "number", "gross")},
		)
		self.assertEqual(
			schema.SECTION_LISTS["payment"]["accounts"],
			("iban", "bic", "account_holder", "bank_name", "role"),
		)
		self.assertIn("debited_iban", schema.SECTIONS["payment"])

	def test_the_leaves_are_counted(self):
		self.assertEqual(schema.LEAF_COUNT, len(schema.LEAVES))
		self.assertEqual(schema.LEAF_COUNT, 100)
		self.assertEqual(schema.LIST_COUNT, 6)

	def test_every_leaf_has_a_path_a_kind_and_a_description(self):
		for path, leaf in schema.LEAVES.items():
			self.assertTrue(leaf.description, path)
			self.assertIsInstance(leaf.kind, schema.Kind, path)
		self.assertEqual(schema.LEAVES["payment.debited_iban"].kind, schema.Kind.IBAN)
		self.assertEqual(schema.LEAVES["payment.accounts.role"].values, schema.ACCOUNT_ROLES)
		self.assertTrue(schema.LEAVES["addressee.kind"].soft)
		self.assertFalse(schema.LEAVES["seller.name"].soft)

	def test_a_closed_leaf_is_an_enum(self):
		for path, leaf in schema.LEAVES.items():
			self.assertEqual(leaf.kind == schema.Kind.ENUM, leaf.values is not None, path)

	def test_leaves_of_a_kind(self):
		self.assertEqual(schema.paths_of(schema.Kind.IBAN), ("payment.accounts.iban", "payment.debited_iban"))
		self.assertEqual(schema.paths_of(schema.Kind.VAT_ID), ("seller.vat_id", "buyer.vat_id"))

	def test_the_code_tables_only_name_words_of_the_closed_lists(self):
		self.assertLessEqual(set(schema.DOCUMENT_TYPES.values()), set(schema.TYPES))
		self.assertLessEqual(set(schema.VAT_CATEGORIES.values()), set(schema.CATEGORIES))
		self.assertLessEqual(set(schema.PAYMENT_MEANS.values()), set(schema.MEANS))

	def test_the_lists_say_how_their_items_are_paired(self):
		self.assertEqual(schema.PAIRING["lines"], "line")
		self.assertEqual(schema.PAIRING["payment.accounts"], "iban")
		self.assertEqual(schema.PAIRING["vat_breakdown"], "vat")
		self.assertEqual(schema.PAIRING["document.notes"], "text")
		self.assertIsNone(schema.PAIRING["uncertain"])
		self.assertIsNone(schema.PAIRING["documents.further"])


class TestComplete(TestCase):
	def test_missing_values_are_empty_and_unknown_keys_dropped(self):
		structure = schema.complete({"document": {"number": 7, "other": "x"}, "other": [1]})
		self.assertEqual(structure["document"]["number"], "7")
		self.assertEqual(structure["document"]["notes"], [])
		self.assertEqual(structure["documents"], {"count": "", "further": []})
		self.assertNotIn("other", structure)
		self.assertNotIn("other", structure["document"])

	def test_the_items_of_lists_are_completed_and_what_is_no_object_is_an_empty_item(self):
		structure = schema.complete(
			{"lines": [{"position": "1", "x": 1}, "text"], "documents": {"further": [{"kind": "invoice"}]}}
		)
		self.assertEqual(structure["lines"][0]["unit"], "")
		self.assertNotIn("x", structure["lines"][0])
		self.assertEqual(structure["lines"][1]["position"], "")
		self.assertEqual(structure["documents"]["further"][0]["page_to"], "")

	def test_a_frozen_reading_keeps_its_lists(self):
		# L1 (review of ist.6): the engine hands frozen readings, whose lists are tuples (structure_templates.comparable)
		structure = schema.complete(
			{
				"lines": ({"position": "1"}, {"position": "2"}),
				"documents": {"further": ({"kind": "invoice"},)},
			}
		)
		self.assertEqual([entry["position"] for entry in structure["lines"]], ["1", "2"])
		self.assertEqual(structure["documents"]["further"][0]["kind"], "invoice")
		self.assertIsInstance(structure["lines"], list)

	def test_nothing_gives_the_empty_structure(self):
		self.assertEqual(schema.complete(), schema.complete(None))
		self.assertEqual(set(schema.complete()), set(schema.SECTIONS) | set(schema.LISTS))

	def test_a_section_that_is_no_object_is_empty(self):
		self.assertEqual(schema.complete({"seller": "text"})["seller"]["name"], "")


class TestRecord(TestCase):
	def setUp(self):
		self.record = schema.record()

	def test_it_is_tolerant_by_default_and_strict_on_request(self):
		self.assertTrue(self.record.tolerant)
		self.assertFalse(schema.record(tolerant=False).tolerant)

	def test_every_member_is_a_group_or_a_list_and_every_leaf_a_text_that_is_not_required(self):
		self.assertEqual(
			[member.name for member in self.record.fields],
			[*schema.SECTIONS, *schema.LISTS],
		)
		scalars = questions.answer_fact_types(self.record, "reading")
		self.assertEqual(set(scalars.values()), {FactType.TEXT, FactType.NUMBER})
		self.assertIn("reading.payment.debited_iban", scalars)
		self.assertIn("reading.repairs", scalars)

	def test_the_closed_leaves_carry_their_values(self):
		payment = next(member for member in self.record.fields if member.name == "payment")
		means = next(member for member in payment.fields if member.name == "means")
		self.assertEqual(means.values, schema.MEANS)
		accounts = next(member for member in payment.fields if member.name == "accounts")
		role = next(member for member in accounts.fields if member.name == "role")
		self.assertEqual(role.values, schema.ACCOUNT_ROLES)
		self.assertFalse(means.required)

	def test_the_lists_are_bounded(self):
		lines = next(member for member in self.record.fields if member.name == "lines")
		self.assertEqual(lines.max_items, schema.MAX_LINES)

	def test_the_instruction_lists_the_fields_and_shows_the_shape(self):
		question = Question(
			"documents.structure_text", 1, "record", {}, "prompt", fields=self.record.fields, tolerant=True
		)
		instruction = question.instructions()
		self.assertIn('"payment.debited_iban"', instruction)
		self.assertIn('"payment.accounts[].role"', instruction)
		self.assertIn('"documents.further[].page_from"', instruction)
		self.assertIn('one of ["payee", "debited_own_account", "other"]', instruction)
		self.assertIn("ISO 4217", instruction)
		shape = json.loads(instruction.rsplit("The shape:\n", 1)[1])
		self.assertEqual(set(shape), set(schema.SECTIONS) | set(schema.LISTS))
		self.assertEqual(set(shape["documents"]), {"count", "further"})

	def test_a_filled_reading_is_read_as_it_is_and_an_unwise_answer_is_repaired(self):
		question = Question(
			"documents.structure_text", 1, "record", {}, "prompt", fields=self.record.fields, tolerant=True
		)
		answer = json.loads(json.dumps(READING))
		answer["seller"]["phone"] = 123456
		answer["payment"]["means"] = "Cheque"
		answer["extra"] = 1
		read = read_answer(question, json.dumps(answer), "reading")
		self.assertTrue(read.valid, read.problem)
		assert read.facts is not None
		self.assertEqual(read.facts["reading.seller.phone"], "123456")
		self.assertNotIn("reading.payment.means", read.facts)
		self.assertEqual(read.facts["reading.repairs"], Decimal(3))
		self.assertEqual(read.facts["reading.payment.debited_iban"], "DE89370400440532013000")
		self.assertEqual(len(read.facts["reading.lines"]), 2)

	def test_a_long_note_is_within_bounds(self):
		question = Question(
			"documents.structure_text", 1, "record", {}, "prompt", fields=self.record.fields, tolerant=True
		)
		answer = {"document": {"notes": [{"text": "x" * 1500}]}}
		self.assertTrue(read_answer(question, json.dumps(answer), "reading").valid)


class TestMapping(TestCase):
	def test_the_supplier_reading_takes_the_seller_and_the_payee_accounts(self):
		reading = schema.supplier_reading(READING)
		self.assertEqual(
			reading,
			SupplierReading(
				name="Beispiel Werkzeuge GmbH",
				vat_ids=("DE123456789",),
				account_numbers=("DE02120300000000202051",),
			),
		)

	def test_an_account_without_a_role_counts_and_an_own_or_other_account_does_not(self):
		reading = schema.supplier_reading(
			{"payment": {"accounts": [{"iban": "DE02120300000000202051"}, {"iban": "X", "role": "other"}]}}
		)
		self.assertEqual(reading.account_numbers, ("DE02120300000000202051",))
		self.assertIsNone(reading.name)
		self.assertEqual(reading.vat_ids, ())

	def test_the_fixed_rules_read_the_structure_as_it_is(self):
		rules = fixed_rules.fixed_rules(schema.complete(READING), "company")
		self.assertFalse(rules.held)
		held = fixed_rules.fixed_rules(
			schema.complete({**READING, "addressee": {"kind": "person"}}), "company"
		)
		self.assertEqual(held.codes, (fixed_rules.Code.ADDRESSEE_NOT_COMPANY,))

	def test_the_credit_note_and_duplicate_modules_read_the_structure_as_it_is(self):
		reading = schema.complete({**READING, "document": {"number": "G-1", "type": "credit_note"}})
		self.assertEqual(
			credit_notes.sign_decision(reading).code, fixed_rules.Code.CREDIT_NOTE_SIGN_FROM_TYPE
		)
		self.assertEqual(credit_notes.signed_totals(reading)["total_gross"], Decimal("-119.00"))
		self.assertEqual(
			duplicates.seller_keys(schema.complete(READING)),
			frozenset({"vat_id:de123456789", "name:beispielwerkzeugegmbh"}),
		)
