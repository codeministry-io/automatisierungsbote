"""What a row of the site means to the chain: the tax case a template books, the template of a document, an account
of the chart, the master data of the company and a purchase invoice seen before. Every name and amount is invented."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import duplicates
from automatisierungsbote.packs.documents import site_values as values
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.structure_templates import BankAccount
from automatisierungsbote.packs.documents.supplier import SupplierRecord
from automatisierungsbote.tests import documents_taxes as taxes


def template(name, *rows):
	return values.TaxTemplate(name, tuple(rows))


def kinds(templates):
	return {item.name: values.kind_of(item) for item in templates}


class ItemTaxTemplatesTest(TestCase):
	def test_templates_are_identified_by_what_they_post_where_the_rates_lie_in_the_accounts(self):
		self.assertEqual(
			kinds(taxes.LOCALISED),
			{
				"Domestic Input Tax": "domestic",
				"Intra-community Acquisition": "eu_goods",
				"Reverse Charge 13b": "b13",
			},
		)
		self.assertEqual(
			values.identify(taxes.LOCALISED).templates.keys(),
			values.identify(taxes.standard(taxes.SKR03)).templates.keys(),
		)

	def test_a_company_carries_its_rates_in_item_templates_where_no_row_has_a_rate(self):
		self.assertTrue(all(values.rates_in_accounts(item) for item in taxes.LOCALISED))
		self.assertFalse(any(values.rates_in_accounts(item) for item in taxes.standard(taxes.SKR03)))
		self.assertFalse(values.rates_in_accounts(template("No tax")))

	def test_each_rate_has_the_item_template_that_gives_exactly_that_rate_to_its_account(self):
		domestic = taxes.LOCALISED[0]
		found = values.item_templates(domestic, taxes.item_templates(taxes.LOCALISED))
		self.assertEqual(found, {Decimal(19): "19 %", Decimal(7): "7 %"})

	def test_a_rate_no_item_template_gives_has_none_and_a_renamed_template_is_found_by_what_it_maps(self):
		domestic = taxes.LOCALISED[0]
		everything = taxes.item_templates(taxes.LOCALISED)
		renamed = tuple(values.ItemTaxTemplate(f"Satz {item.name}", item.rates) for item in everything[:2])
		self.assertEqual(
			values.item_templates(domestic, renamed), {Decimal(19): "Satz 19 %", Decimal(7): "Satz 7 %"}
		)
		self.assertEqual(values.item_templates(domestic, everything[1:]), {Decimal(7): "7 %"})
		self.assertEqual(values.item_templates(domestic, ()), {})
		wrong = (values.ItemTaxTemplate("Mixed", {row.account: Decimal(19) for row in domestic.rows}),)
		self.assertEqual(values.item_templates(domestic, wrong), {})

	def test_a_rate_is_named_without_the_zeros_it_was_written_with(self):
		self.assertEqual(
			[values.rate_key(Decimal(text)) for text in ("19", "19.0", "7.00", "5.50", "0")],
			["19", "19", "7", "5.5", "0"],
		)


class KindTest(TestCase):
	def test_a_template_is_known_by_what_it_posts_on_every_standard_chart(self):
		for chart in (taxes.SKR03, taxes.SKR04, taxes.STANDARD):
			with self.subTest(chart=chart["d19"]):
				self.assertEqual(
					kinds(taxes.standard(chart)),
					{
						"Domestic Input Tax": "domestic",
						"Intra-community Acquisition": "eu_goods",
						"Reverse Charge 13b": "b13",
					},
				)

	def test_a_template_without_rows_books_no_tax(self):
		self.assertEqual(values.kind_of(template("No tax")), "none")

	def test_what_the_rows_do_not_say_is_not_identified(self):
		asset = taxes.row("Add", 19, "1576", "Asset", "Input tax")
		liability = taxes.row("Deduct", 19, "1787", "Liability", "Tax owed")
		for rows in (
			(taxes.row("Add", 19, "1576", "Asset", "Input tax", charge="Actual"),),
			(taxes.row("Add", 0, "1576", "Asset", "Input tax"),),
			(taxes.row("Add", 19, "1576", "Liability", "Input tax"),),
			(asset, taxes.row("Deduct", 7, "1787", "Liability", "Tax owed")),
			(asset, taxes.row("Deduct", 19, "1787", "Asset", "Tax owed")),
			(taxes.row("Deduct", 19, "1787", "Liability", "Tax owed"),),
			(asset, liability),
			(taxes.row("Add", 19, "1787", "Asset", "Input tax"),),
			(
				taxes.row("Add", 19, "1574", "Asset", "Input tax"),
				taxes.row("Deduct", 19, "1787", "Liability", "Tax owed"),
			),
		):
			with self.subTest(rows=[row.account for row in rows]):
				self.assertIsNone(values.kind_of(template("x", *rows)))

	def test_the_role_of_an_account_is_its_number_in_a_standard_chart_and_else_the_words_of_its_name(self):
		self.assertEqual(taxes.row("Add", 19, "1574", "Asset", "x").role, "ig_input")
		self.assertEqual(taxes.row("Deduct", 19, "3837", "Liability", "x").role, "b13_tax")
		self.assertEqual(taxes.row("Add", 19, "", "Asset", "Vorsteuer nach 13b").role, "b13_input")
		self.assertEqual(taxes.row("Deduct", 19, "", "Liability", "USt innergem. Erwerb").role, "ig_tax")
		self.assertEqual(taxes.row("Add", 19, "9999", "Asset", "Input tax").role, "")


class IdentifyTest(TestCase):
	def names(self, templates, preferred=()):
		found = values.identify(templates, preferred)
		return {case: item.name for case, item in found.templates.items()}, found.missing

	def test_every_tax_case_that_needs_a_template_is_identified_on_each_standard_chart(self):
		for chart in (taxes.SKR03, taxes.SKR04, taxes.STANDARD):
			with self.subTest(chart=chart["d19"]):
				found, missing = self.names(taxes.standard(chart))
				self.assertEqual(missing, ())
				self.assertEqual(found["domestic"], "Domestic Input Tax")
				self.assertEqual(found["eu_goods"], "Intra-community Acquisition")
				self.assertEqual(found["eu_service_rc"], found["third_country_rc"])
				self.assertEqual(found["eu_service_rc"], "Reverse Charge 13b")

	def test_renamed_templates_are_identified_all_the_same(self):
		found, missing = self.names(
			taxes.standard(taxes.SKR03, "Vorsteuer 19/7", "Erwerb EU", "Leistung 13b")
		)
		self.assertEqual(
			(missing, found["domestic"], found["eu_goods"], found["eu_service_rc"]),
			((), "Vorsteuer 19/7", "Erwerb EU", "Leistung 13b"),
		)

	def test_the_import_of_goods_and_templates_that_post_something_else_are_not_identified(self):
		import_goods = template(
			"Einfuhr",
			taxes.row("Add", 19, "1576", "Asset", "Vorsteuer"),
			values.TaxRow(
				"On Net Total",
				"Deduct",
				Decimal(0),
				"1588 - x",
				"1588",
				"Asset",
				"Entstandene Einfuhrumsatzsteuer",
			),
		)
		self.assertEqual(self.names([import_goods]), ({}, values.NEEDS_TEMPLATE))

	def test_an_account_without_a_standard_number_is_told_by_the_words_of_its_name(self):
		found, missing = self.names(taxes.standard(taxes.UNNUMBERED))
		self.assertEqual(missing, ())
		self.assertEqual(found["eu_goods"], "Intra-community Acquisition")
		self.assertEqual(found["third_country_rc"], "Reverse Charge 13b")

	def test_a_reverse_charge_with_accounts_nothing_tells_apart_is_not_identified_and_the_case_is_named(self):
		own = [
			template(
				"A",
				taxes.row("Add", 19, "4711", "Asset", "Input"),
				taxes.row("Deduct", 19, "4712", "Liability", "Owed"),
			),
			template(
				"B",
				taxes.row("Add", 19, "4713", "Asset", "Input"),
				taxes.row("Deduct", 19, "4714", "Liability", "Owed"),
			),
			taxes.standard(taxes.SKR03)[0],
		]
		found, missing = self.names(own)
		self.assertEqual(found, {"domestic": "Domestic Input Tax"})
		self.assertEqual(missing, ("eu_goods", "eu_service_rc", "third_country_rc", "domestic_rc"))

	def test_templates_that_post_differently_for_one_case_identify_none_for_it(self):
		twin = template("Domestic other", taxes.row("Add", 19, "1599", "Asset", "Other input tax"))
		found, missing = self.names([*taxes.standard(taxes.SKR03), twin])
		self.assertNotIn("domestic", found)
		self.assertEqual(missing, ("domestic",))

	def test_templates_that_post_the_same_are_one_choice_the_one_the_supplier_used_last_where_it_is_among_them(
		self,
	):
		twin = template("A twin", *taxes.DOMESTIC.rows)
		self.assertEqual(self.names([twin, *taxes.TEMPLATES])[0]["domestic"], "A twin")
		self.assertEqual(
			self.names([twin, *taxes.TEMPLATES], {"Domestic Input Tax"})[0]["domestic"], "Domestic Input Tax"
		)
		self.assertEqual(self.names([twin, *taxes.TEMPLATES], {"Something else"})[0]["domestic"], "A twin")

	def test_no_template_at_all_identifies_none_and_the_case_without_tax_is_compared_as_a_line_without_one(
		self,
	):
		found = values.identify([])
		self.assertEqual((dict(found.templates), found.missing), ({}, values.NEEDS_TEMPLATE))
		self.assertEqual(found.names, {"no_tax": NO_TAX})
		self.assertEqual(values.identify(taxes.TEMPLATES).names["domestic"], "Domestic Input Tax")


class RowsTest(TestCase):
	def test_an_account_of_the_chart_from_its_row(self):
		account = values.chart_account(
			{
				"name": "4930 - Office - MH",
				"account_number": "4930",
				"account_name": "Office",
				"root_type": "Expense",
				"is_group": 0,
				"disabled": 1,
			}
		)
		self.assertEqual(
			(
				account.name,
				account.number,
				account.title,
				account.root_type,
				account.is_group,
				account.disabled,
			),
			("4930 - Office - MH", "4930", "Office", "Expense", False, True),
		)
		bare = values.chart_account({"name": "Petty cash - MH"})
		self.assertEqual((bare.number, bare.title, bare.root_type), ("", "Petty cash - MH", ""))

	def test_the_master_data_are_the_company_and_the_other_entities_of_the_group(self):
		own = values.entity(
			{
				"company_name": "Example Trading GmbH",
				"tax_id": "DE999999999",
				"email": "a@example.com",
				"phone_no": "1",
				"website": "example.com",
			},
			["Teststrasse 1, 12345 Teststadt"],
			[BankAccount("DE04123456780000000041", "Example Bank")],
		)
		other = values.entity({"name": "Example Holding GmbH"})
		found = values.master_data(own, [other])
		self.assertEqual(
			(found.company.name, found.company.vat_id, found.company.addresses),
			("Example Trading GmbH", "DE999999999", ("Teststrasse 1, 12345 Teststadt",)),
		)
		self.assertEqual((found.group[0].name, found.group[0].vat_id), ("Example Holding GmbH", ""))
		self.assertEqual(values.master_data(own).group, ())
		self.assertEqual(values.entity({}).name, "")

	def test_an_invoice_that_exists_is_a_document_seen_with_the_keys_of_its_seller(self):
		record = SupplierRecord("SUP-1", "Example Supplier GmbH", "DE123456789", ())
		seen = values.seen_document(
			{
				"name": "PINV-1",
				"supplier": "SUP-1",
				"bill_no": "RE-7",
				"is_return": 0,
				"bill_date": date(2026, 3, 2),
				"posting_date": date(2026, 3, 4),
				"grand_total": 119.0,
			},
			record,
		)
		self.assertEqual((seen.ref, seen.number, seen.document_type), ("PINV-1", "RE-7", "invoice"))
		self.assertEqual((seen.day, seen.gross), (date(2026, 3, 2), Decimal("119.00")))
		self.assertTrue({"supplier:SUP-1", "vat_id:de123456789", "name:examplesuppliergmbh"} <= seen.sellers)
		reading = {
			"seller": {"vat_id": "DE 123 456 789", "name": "other"},
			"document": {"number": "RE-7", "type": "invoice"},
		}
		self.assertEqual(duplicates.find_duplicate(reading, [seen]).code.value, "duplicate_document")

	def test_a_return_is_a_credit_note_and_a_supplier_the_site_does_not_know_has_only_its_own_key(self):
		seen = values.seen_document(
			{"name": "PINV-2", "supplier": "SUP-9", "is_return": 1, "posting_date": date(2026, 3, 4)}, None
		)
		self.assertEqual(
			(seen.document_type, seen.number, seen.sellers),
			("credit_note", "", frozenset({"supplier:SUP-9"})),
		)
		self.assertEqual((seen.day, seen.gross), (date(2026, 3, 4), None))


def unrated(templates):
	"""The templates as a site hands them over: the rows of the localisation carry no rate, and nothing of the site
	gives them one but the item tax templates."""
	from dataclasses import replace

	return tuple(
		values.TaxTemplate(item.name, tuple(replace(row, item_rate=Decimal(0)) for row in item.rows))
		for item in templates
	)


class ItemRatesTest(TestCase):
	"""The rate of a row that carries none is the rate the company's item tax templates give its account."""

	def test_the_item_tax_templates_give_the_rows_without_a_rate_their_rate(self):
		rated = values.with_item_rates(unrated(taxes.LOCALISED), taxes.item_templates(taxes.LOCALISED))
		self.assertEqual(
			[[row.effective for row in item.rows] for item in rated],
			[[Decimal(19), Decimal(7)], [Decimal(19), Decimal(7)] * 2, [Decimal(19), Decimal(7)] * 2],
		)
		self.assertEqual(kinds(rated), kinds(taxes.LOCALISED))

	def test_without_item_tax_templates_a_row_without_a_rate_is_not_identified(self):
		self.assertEqual(values.identify(values.with_item_rates(unrated(taxes.LOCALISED), ())).templates, {})

	def test_an_account_the_item_tax_templates_rate_differently_gets_no_rate_and_a_row_rate_stands(self):
		row = taxes.row("Deduct", 0, "1588", "Asset", "Entstandene Einfuhrumsatzsteuer")
		items = (
			values.ItemTaxTemplate("19 %", {row.account: Decimal(19)}),
			values.ItemTaxTemplate("7 %", {row.account: Decimal(7)}),
		)
		(found,) = values.with_item_rates((template("Import", row),), items)
		self.assertEqual(found.rows[0].effective, Decimal(0))
		rated = taxes.row("Add", 19, "1576", "Asset", "Abziehbare Vorsteuer 19 %")
		(kept,) = values.with_item_rates((template("Rated", rated),), items)
		self.assertEqual(kept.rows[0], rated)


def per_rate():
	"""One template per rate, the rate on its row, as ERPNext's charts other than the German ones make them."""
	return (
		template("VAT 19", taxes.row("Add", 19, "1576", "Asset", "Abziehbare Vorsteuer 19 %")),
		template("VAT 7", taxes.row("Add", 7, "1571", "Asset", "Abziehbare Vorsteuer 7 %")),
	)


def both_ways():
	"""A site with a template per rate and three templates of both rates that post alike, their rates in item tax
	templates."""
	both = taxes.LOCALISED_DOMESTIC
	named = [values.TaxTemplate(name, both.rows) for name in ("Both A", "Both B", "Both C")]
	return (*per_rate(), *values.with_item_rates(named, taxes.item_templates(taxes.LOCALISED)))


class IdentificationSourceTest(TestCase):
	"""Where the template of each tax case comes from."""

	def test_a_case_with_one_way_of_posting_takes_it_and_says_so(self):
		found = values.identify(taxes.TEMPLATES)
		self.assertEqual(found.sources["domestic"], "only")
		self.assertEqual(
			values.identify(taxes.TEMPLATES, {"Domestic Input Tax"}).sources["domestic"], "supplier"
		)

	def test_the_template_of_a_tax_rule_of_erpnext_wins_where_it_posts_the_tax_case(self):
		found = values.identify((*per_rate(), *taxes.TEMPLATES[1:]), rule="VAT 7")
		self.assertEqual((found.templates["domestic"].name, found.sources["domestic"]), ("VAT 7", "tax_rule"))
		self.assertEqual(found.sources["eu_goods"], "only")
		other = values.identify(taxes.TEMPLATES, rule="Intra-community Acquisition")
		self.assertEqual(other.sources["domestic"], "only")

	def test_where_templates_post_differently_the_rates_the_document_prints_choose_one(self):
		found = values.identify(per_rate(), needed=frozenset({Decimal(7)}))
		self.assertEqual((found.templates["domestic"].name, found.sources["domestic"]), ("VAT 7", "rates"))
		self.assertIn(
			"domestic", values.identify(per_rate(), needed=frozenset({Decimal(7), Decimal(19)})).missing
		)
		self.assertIn("domestic", values.identify(per_rate()).missing)

	def test_the_template_of_a_tax_rule_stands_only_where_it_has_the_rates_the_document_prints(self):
		"""A site with a template per rate and templates of both rates, and a Tax Rule that gives the one of 19 %."""
		site = both_ways()
		for printed, name, source in (
			((19,), "VAT 19", "tax_rule"),
			((), "VAT 19", "tax_rule"),
			((7,), "VAT 7", "rates"),
			((19, 7), "Both A", "rates"),
		):
			with self.subTest(printed=printed):
				needed = frozenset(Decimal(rate) for rate in printed)
				found = values.identify(site, rule="VAT 19", needed=needed)
				self.assertEqual(
					(found.templates["domestic"].name, found.sources["domestic"]), (name, source)
				)
		found = values.identify(site, rule="Both B", needed=frozenset({Decimal(7)}))
		self.assertEqual(
			(found.templates["domestic"].name, found.sources["domestic"]), ("Both B", "tax_rule")
		)
		alone = values.identify(per_rate()[:1], rule="VAT 19", needed=frozenset({Decimal(7)}))
		self.assertEqual(
			(alone.templates["domestic"].name, alone.sources["domestic"]), ("VAT 19", "tax_rule")
		)

	def test_without_a_tax_rule_the_template_with_exactly_the_printed_rates_is_taken(self):
		site = both_ways()
		for printed, name in (((19,), "VAT 19"), ((7,), "VAT 7"), ((19, 7), "Both A")):
			with self.subTest(printed=printed):
				found = values.identify(site, needed=frozenset(Decimal(rate) for rate in printed))
				self.assertEqual(
					(found.templates["domestic"].name, found.sources["domestic"]), (name, "rates")
				)
		last = values.identify(site, {"Both B"}, needed=frozenset({Decimal(19), Decimal(7)}))
		self.assertEqual((last.templates["domestic"].name, last.sources["domestic"]), ("Both B", "supplier"))
		self.assertIn("domestic", values.identify(site, needed=frozenset({Decimal(5)})).missing)
		self.assertIn("domestic", values.identify(site).missing)

	def test_templates_that_post_a_printed_rate_to_different_accounts_leave_it_to_a_tax_rule_or_a_person(
		self,
	):
		"""Neither the supplier's last invoice nor a template of exactly the printed rates decides between them: a
		template whose input tax may not be deducted would be booked without a person."""
		both = template(
			"Both rates",
			taxes.row("Add", 19, "1406", "Asset", "Abziehbare Vorsteuer 19 %"),
			taxes.row("Add", 7, "1401", "Asset", "Abziehbare Vorsteuer 7 %"),
		)
		apart = template("VAT 7 apart", taxes.row("Add", 7, "1499", "Asset", "Vorsteuer 7 % gesondert"))
		first = template("VAT 19 A", taxes.row("Add", 19, "1406", "Asset", "Abziehbare Vorsteuer 19 %"))
		second = template("VAT 19 B", taxes.row("Add", 19, "1498", "Asset", "Vorsteuer 19 % gesondert"))
		for site, rate in (((both, apart), 7), ((first, second), 19)):
			needed = frozenset({Decimal(rate)})
			for preferred in ((), *((item.name,) for item in site)):
				with self.subTest(rate=rate, preferred=preferred):
					self.assertIn("domestic", values.identify(site, preferred, needed=needed).missing)
			for item in site:
				with self.subTest(rate=rate, rule=item.name):
					found = values.identify(site, rule=item.name, needed=needed)
					self.assertEqual(
						(found.templates["domestic"].name, found.sources["domestic"]), (item.name, "tax_rule")
					)
		lacking = values.identify((both, apart, first), rule="VAT 19 A", needed=frozenset({Decimal(7)}))
		self.assertIn("domestic", lacking.missing)

	def test_templates_that_differ_only_at_a_rate_the_document_does_not_print_are_one_choice(self):
		one = template(
			"One",
			taxes.row("Add", 19, "1406", "Asset", "Abziehbare Vorsteuer 19 %"),
			taxes.row("Add", 7, "1401", "Asset", "Abziehbare Vorsteuer 7 %"),
		)
		other = template(
			"Other",
			taxes.row("Add", 19, "1498", "Asset", "Vorsteuer 19 % gesondert"),
			taxes.row("Add", 7, "1401", "Asset", "Abziehbare Vorsteuer 7 %"),
		)
		for preferred, name, source in (((), "One", "rates"), (("Other",), "Other", "supplier")):
			with self.subTest(preferred=preferred):
				found = values.identify((one, other), preferred, needed=frozenset({Decimal(7)}))
				self.assertEqual(
					(found.templates["domestic"].name, found.sources["domestic"]), (name, source)
				)
		self.assertIn("domestic", values.identify((one, other), needed=frozenset({Decimal(19)})).missing)

	def test_a_rate_the_seller_prints_does_not_change_the_template_of_a_reverse_charge(self):
		half = template(
			"13b at 19",
			taxes.row("Add", 19, "1577", "Asset", "Abziehbare Vorsteuer nach § 13b UStG 19 %"),
			taxes.row("Deduct", 19, "1787", "Liability", "Umsatzsteuer nach § 13b UStG 19 %"),
		)
		site = (*both_ways(), *taxes.TEMPLATES[1:], half)
		for printed in ((), (7,), (19,), (19, 7), (5,)):
			needed = frozenset(Decimal(rate) for rate in printed)
			with self.subTest(printed=printed):
				found = values.identify(site, rule="13b at 19", needed=needed)
				self.assertEqual(
					(found.templates["eu_service_rc"].name, found.sources["eu_service_rc"]),
					("13b at 19", "tax_rule"),
				)
		self.assertNotIn("eu_service_rc", values.identify(site, needed=frozenset({Decimal(7)})).missing)
		self.assertIn("eu_service_rc", values.identify(site, {"13b at 19"}, needed=frozenset()).missing)

	def test_the_domestic_reverse_charge_posts_with_the_template_of_section_13b(self):
		found = values.identify(taxes.TEMPLATES)
		self.assertEqual(found.templates["domestic_rc"].name, "Reverse Charge 13b")
		self.assertIn("domestic_rc", values.identify(taxes.TEMPLATES[:2]).missing)
		self.assertIn("domestic_rc", values.NEEDS_TEMPLATE)
