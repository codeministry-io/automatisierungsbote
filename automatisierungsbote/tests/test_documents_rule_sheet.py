"""The rule sheet of the step that assigns an account to each line: its version, its sixteen rules with their
sources, and the block it is offered as."""

import re
from unittest import TestCase

from automatisierungsbote.core import context
from automatisierungsbote.packs.documents import line_accounts, rule_sheet

PINNED_VERSION = "sheet-2027-01-02-a"
PINNED_SHA256 = "2631933485aeb6b511f90f2038b476e495d6cd2d944bf53d2a3a5fad44f697da"
"""The text of the sheet is pinned with its version: a change of a word changes the hash, and the hash changes only
together with the version."""

RULE = re.compile(r"^(\d+)\. (FIXED|MODEL)", re.MULTILINE)
PRACTICE = "practice of the company's books"
PRACTICE_RULES = [14, 15]
SOURCES = re.compile(r"§|UStAE|BMF|UStDV|VersStG|HGB|EStG|UStG")


class SheetTest(TestCase):
	def test_the_version_and_the_text_are_pinned_together(self):
		self.assertEqual(rule_sheet.SHEET_VERSION, PINNED_VERSION)
		self.assertEqual(rule_sheet.sha256(), PINNED_SHA256)
		self.assertEqual(rule_sheet.sha256(), context.text_hash(rule_sheet.RULE_SHEET))

	def test_there_are_sixteen_rules_in_order_each_marked_fixed_or_model(self):
		numbers = [int(number) for number, _ in RULE.findall(rule_sheet.RULE_SHEET)]
		self.assertEqual(numbers, list(range(1, 17)))

	def test_the_header_says_which_rules_cite_a_source_and_which_are_practice(self):
		self.assertIn(
			"a rule of law names its statute or guidance, a rule of practice is marked as such",
			rule_sheet.RULE_SHEET.splitlines()[0],
		)

	def test_a_rule_cites_a_statute_or_guideline_or_is_marked_as_practice_of_the_books(self):
		rules = re.split(r"^(?=\d+\. )", rule_sheet.RULE_SHEET, flags=re.MULTILINE)[1:]
		self.assertEqual(len(rules), 16)
		practice = [int(text.split(".")[0]) for text in rules if PRACTICE in text]
		cited = [int(text.split(".")[0]) for text in rules if SOURCES.search(text)]
		self.assertEqual(practice, PRACTICE_RULES)
		self.assertEqual(sorted(practice + cited), list(range(1, 17)))
		self.assertEqual(set(practice) & set(cited), set())

	def rule(self, number):
		rules = re.split(r"^(?=\d+\. )", rule_sheet.RULE_SHEET, flags=re.MULTILINE)[1:]
		return " ".join(rules[number - 1].split())

	def test_the_seat_is_the_printed_address_and_a_conflicting_vat_id_holds_the_document(self):
		seat = self.rule(4)
		self.assertTrue(
			seat.startswith("4. FIXED. The seat of the issuer is the country of its printed address;")
		)
		self.assertIn("only where no country is printed, the country of its VAT ID names the seat", seat)
		self.assertIn(
			"A registration number of a one-stop-shop scheme (prefix EU) says nothing about the seat", seat
		)
		self.assertIn("is a conflict: the seat is unclear and the document is held", seat)
		self.assertNotIn("VAT ID or, if none", rule_sheet.RULE_SHEET)
		self.assertIn("The seat is decided as in rule 4.", self.rule(2))

	def test_goods_of_a_third_country_seller_with_domestic_vat_are_named_with_both_values(self):
		goods = self.rule(6)
		self.assertTrue(goods.startswith("6. FIXED (held by the program), MODEL for goods or service."))
		for phrase in (
			"third_country_rc",
			"third_country_goods",
			"domestic",
			"you only tell goods from a service",
		):
			self.assertIn(phrase, goods)
		self.assertIn("The program holds third_country_goods for a person whatever else you answer.", goods)
		self.assertNotIn("answer unknown", goods)

	def test_the_sheet_names_what_the_program_has_decided_and_what_the_model_decides(self):
		sheet = rule_sheet.RULE_SHEET
		self.assertIn("FIXED = the program has already decided it", sheet)
		self.assertIn("MODEL = you decide", sheet)
		self.assertIn("Tax case", sheet)
		self.assertIn("Assets and accounts", sheet)

	def test_two_accounts_that_fit_equally_well_give_the_likelier_one_with_the_doubt_and_never_hold_the_line(
		self,
	):
		self.assertIn(
			"give the one you find more likely, say you are not sure and name the other", self.rule(14)
		)
		self.assertNotIn("hold a line", rule_sheet.RULE_SHEET)
		self.assertNotIn('account ""', rule_sheet.RULE_SHEET)

	def test_the_sheet_names_no_private_origin(self):
		for word in ("research", "benchmark", "measure"):
			self.assertNotIn(word, rule_sheet.RULE_SHEET.lower())
		self.assertNotRegex(rule_sheet.RULE_SHEET, r"\bD\d{1,2}\b")


class BlockTest(TestCase):
	def test_the_sheet_is_a_block_that_is_on_until_an_operator_ticks_it_off(self):
		block = line_accounts.SHEET_BLOCK
		self.assertEqual((block.name, block.title), (rule_sheet.BLOCK_NAME, rule_sheet.BLOCK_TITLE))
		self.assertEqual((block.name, block.title), ("rule_sheet", "Rule sheet"))
		self.assertTrue(block.default)
		self.assertFalse(block.required)
		self.assertEqual(context.select([block]), ("rule_sheet",))
		self.assertEqual(context.select([block], []), ())
		self.assertEqual(block.piece({"rule_sheet": rule_sheet.RULE_SHEET}), rule_sheet.RULE_SHEET.strip())
		self.assertIsNone(block.piece({}))
		self.assertIsNone(block.piece({"rule_sheet": "  "}))
