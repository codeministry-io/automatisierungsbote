"""The checks of one reading of a document, on invented documents."""

import copy
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.names import is_name
from automatisierungsbote.packs.documents import reading_checks as checks
from automatisierungsbote.packs.documents import schema
from automatisierungsbote.packs.documents.reading_checks import Status

REFERENCE = date(2026, 12, 1)

GOOD = {
	"document": {
		"number": "RE-2026-0042",
		"issue_date": "2026-11-03",
		"type": "invoice",
		"currency": "EUR",
		"period_start": "2026-10-01",
		"period_end": "2026-10-31",
	},
	"seller": {"name": "Beispiel Werkzeuge GmbH", "vat_id": "DE123456789"},
	"buyer": {"name": "Muster Handel GmbH", "vat_id": "DE987654321"},
	"payment": {
		"due_date": "2026-11-17",
		"debited_iban": "DE31 1234 5678 0000 0000 40",
		"accounts": [
			{"iban": "DE04123456780000000041", "role": "payee"},
			{"iban": "DE31123456780000000040", "role": "debited_own_account"},
		],
	},
	"totals": {
		"sum_of_line_net": "150.00",
		"total_net": "150.00",
		"total_vat": "28.50",
		"total_gross": "178.50",
		"prepaid": "50.00",
		"amount_due": "128.50",
	},
	"vat_breakdown": [
		{"category": "standard", "rate": "19", "taxable_amount": "150.00", "tax_amount": "28.50"}
	],
	"lines": [
		{
			"position": "1",
			"quantity": "2",
			"unit_net_price": "50.00",
			"line_net_amount": "100.00",
			"vat_rate": "19",
		},
		{
			"position": "2",
			"quantity": "1",
			"unit_net_price": "50.00",
			"line_net_amount": "50.00",
			"vat_rate": "19",
		},
	],
	"documents": {"count": "0"},
}


def changed(**paths: object) -> dict:
	"""GOOD with the values at dotted paths replaced; a list is replaced as a whole."""
	reading = copy.deepcopy(GOOD)
	for path, value in paths.items():
		keys = path.split("__")
		target = reading
		for key in keys[:-1]:
			target = target[key]
		target[keys[-1]] = value
	return reading


def run(reading: dict, **options: object) -> checks.Checked:
	return checks.check_reading(reading, REFERENCE, **options)


class TestGoodReading(TestCase):
	def test_every_check_passes_and_the_reading_is_usable(self):
		checked = run(GOOD)
		self.assertEqual(
			{result.check for result in checked.results}, set(checks.CORE_CHECKS + checks.INFO_CHECKS)
		)
		for result in checked.results:
			self.assertEqual(result.status, Status.OK, result)
			self.assertEqual(result.code, checks.OK)
		self.assertTrue(checked.usable)
		self.assertEqual(checked.failed, ())
		self.assertEqual(checked.codes, ())

	def test_the_results_come_in_the_order_of_the_declaration(self):
		self.assertEqual(
			[result.check for result in run(GOOD).results], [*checks.CORE_CHECKS, *checks.INFO_CHECKS]
		)

	def test_a_result_is_found_by_its_check(self):
		self.assertEqual(run(GOOD).result("iban_checksum").status, Status.OK)
		with self.assertRaises(KeyError):
			run(GOOD).result("nothing")

	def test_nothing_read_cannot_be_checked_and_is_not_usable(self):
		checked = run({})
		self.assertTrue(all(result.status == Status.NOT_CHECKABLE for result in checked.results))
		self.assertTrue(all(result.code == checks.NOT_CHECKABLE for result in checked.results))
		self.assertFalse(checked.usable)
		self.assertEqual(checked.failed, ())

	def test_a_reading_whose_totals_cannot_be_added_is_not_usable_though_nothing_failed(self):
		reading = changed(totals__total_vat="", totals__total_gross="")
		reading["vat_breakdown"] = []
		checked = run(reading)
		self.assertEqual(checked.failed, ())
		self.assertEqual(checked.result("net_plus_vat_eq_gross").status, Status.NOT_CHECKABLE)
		self.assertFalse(checked.usable)


class TestAmounts(TestCase):
	def test_a_value_that_is_no_number_fails(self):
		checked = run(changed(totals__total_net="150,00 EUR"))
		result = checked.result("amounts_numeric")
		self.assertEqual((result.status, result.code), (Status.FAILED, "amount_not_a_number"))
		self.assertEqual(result.where, ("totals.total_net",))
		self.assertFalse(checked.usable)

	def test_the_place_inside_a_list_is_named(self):
		reading = changed()
		reading["lines"][1]["quantity"] = "two"
		self.assertEqual(run(reading).result("amounts_numeric").where, ("lines[2].quantity",))

	def test_a_number_that_is_not_finite_fails(self):
		self.assertEqual(run(changed(totals__rounding="NaN")).result("amounts_numeric").status, Status.FAILED)
		self.assertEqual(run(changed(totals__rounding="1e400")).result("amounts_numeric").status, Status.OK)

	def test_the_count_of_documents_is_a_number_too(self):
		self.assertEqual(
			run(changed(documents__count="many")).result("amounts_numeric").where, ("documents.count",)
		)


class TestSums(TestCase):
	def test_the_lines_must_add_up_to_the_sum_of_line_net(self):
		result = run(changed(totals__sum_of_line_net="160.00")).result("lines_sum_eq_sum_of_line_net")
		self.assertEqual((result.status, result.code), (Status.FAILED, "lines_differ_from_sum_of_line_net"))

	def test_one_cent_per_line_is_a_rounding_difference(self):
		self.assertEqual(
			run(changed(totals__sum_of_line_net="150.02")).result("lines_sum_eq_sum_of_line_net").status,
			Status.OK,
		)
		self.assertEqual(
			run(changed(totals__sum_of_line_net="150.03")).result("lines_sum_eq_sum_of_line_net").status,
			Status.FAILED,
		)

	def test_without_a_sum_or_lines_it_cannot_be_checked(self):
		reading = changed()
		reading["lines"] = []
		self.assertEqual(run(reading).result("lines_sum_eq_sum_of_line_net").status, Status.NOT_CHECKABLE)
		reading = changed()
		reading["lines"][0]["line_net_amount"] = ""
		self.assertEqual(run(reading).result("lines_sum_eq_sum_of_line_net").status, Status.NOT_CHECKABLE)

	def test_the_lines_add_up_to_the_net_total_with_charges_and_allowances(self):
		reading = changed(totals__total_net="160.00", totals__charges="15.00", totals__allowances="5.00")
		self.assertEqual(run(reading).result("lines_sum_eq_total_net").status, Status.OK)
		reading = changed(totals__total_net="160.00")
		result = run(reading).result("lines_sum_eq_total_net")
		self.assertEqual((result.status, result.code), (Status.FAILED, "lines_differ_from_total_net"))

	def test_signs_are_ignored_as_a_credit_note_prints_them_either_way(self):
		reading = changed(
			totals__sum_of_line_net="-150.00",
			totals__total_net="-150.00",
			totals__total_vat="-28.50",
			totals__total_gross="-178.50",
			totals__prepaid="",
			totals__amount_due="-178.50",
		)
		reading["vat_breakdown"][0].update(taxable_amount="-150.00", tax_amount="-28.50")
		self.assertTrue(run(reading).usable)


class TestVat(TestCase):
	def test_base_times_rate_is_the_tax_of_a_row(self):
		reading = changed()
		reading["vat_breakdown"][0]["tax_amount"] = "30.00"
		result = run(reading).result("vat_base_x_rate")
		self.assertEqual((result.status, result.code), (Status.FAILED, "vat_row_differs_from_rate"))
		self.assertEqual(result.where, ("vat_breakdown[1]",))

	def test_rounding_per_line_is_allowed_for_each_line_of_the_rate(self):
		reading = changed()
		reading["vat_breakdown"][0]["tax_amount"] = "28.51"
		self.assertEqual(run(reading).result("vat_base_x_rate").status, Status.OK)

	def test_a_row_without_all_three_numbers_is_not_checked(self):
		reading = changed()
		reading["vat_breakdown"][0]["rate"] = ""
		self.assertEqual(run(reading).result("vat_base_x_rate").status, Status.NOT_CHECKABLE)

	def test_a_row_whose_rate_no_line_has_counts_the_lines(self):
		reading = changed()
		for line in reading["lines"]:
			line["vat_rate"] = ""
		self.assertEqual(run(reading).result("vat_base_x_rate").status, Status.OK)

	def test_the_rows_add_up_to_the_vat_total(self):
		result = run(changed(totals__total_vat="30.00")).result("vat_sum_eq_total_vat")
		self.assertEqual((result.status, result.code), (Status.FAILED, "vat_rows_differ_from_total_vat"))
		reading = changed()
		reading["vat_breakdown"] = []
		self.assertEqual(run(reading).result("vat_sum_eq_total_vat").status, Status.NOT_CHECKABLE)

	def test_the_bases_add_up_to_the_net_total(self):
		result = run(changed(totals__total_net="140.00")).result("vat_base_eq_total_net")
		self.assertEqual((result.status, result.code), (Status.FAILED, "vat_bases_differ_from_total_net"))

	def test_two_rates_add_up_over_their_rows(self):
		reading = changed()
		reading["vat_breakdown"] = [
			{"category": "standard", "rate": "19", "taxable_amount": "100.00", "tax_amount": "19.00"},
			{"category": "reduced", "rate": "7.5", "taxable_amount": "50.00", "tax_amount": "3.75"},
		]
		reading["totals"]["total_vat"] = "22.75"
		reading["totals"]["total_gross"] = "172.75"
		reading["totals"]["amount_due"] = "122.75"
		reading["lines"][1]["vat_rate"] = "7.5"
		self.assertTrue(run(reading).usable)


class TestGross(TestCase):
	def test_net_plus_vat_is_gross(self):
		result = run(changed(totals__total_gross="180.00", totals__amount_due="130.00")).result(
			"net_plus_vat_eq_gross"
		)
		self.assertEqual((result.status, result.code), (Status.FAILED, "net_plus_vat_differs_from_gross"))

	def test_a_rounding_amount_may_make_up_the_difference(self):
		reading = changed(totals__total_gross="178.52", totals__amount_due="128.52", totals__rounding="0.02")
		self.assertEqual(run(reading).result("net_plus_vat_eq_gross").status, Status.OK)
		self.assertEqual(run(reading).result("due_eq_gross_minus_prepaid").status, Status.OK)

	def test_a_rounding_amount_may_also_make_up_the_difference_of_the_amount_due(self):
		reading = changed(totals__amount_due="128.52", totals__rounding="0.02")
		self.assertEqual(run(reading).result("due_eq_gross_minus_prepaid").status, Status.OK)
		reading = changed(totals__amount_due="128.60", totals__rounding="0.02")
		self.assertEqual(run(reading).result("due_eq_gross_minus_prepaid").status, Status.FAILED)

	def test_the_vat_rows_stand_in_for_a_missing_vat_total(self):
		self.assertEqual(run(changed(totals__total_vat="")).result("net_plus_vat_eq_gross").status, Status.OK)

	def test_the_amount_due_is_gross_less_prepaid(self):
		result = run(changed(totals__amount_due="178.50")).result("due_eq_gross_minus_prepaid")
		self.assertEqual(
			(result.status, result.code), (Status.FAILED, "due_differs_from_gross_minus_prepaid")
		)

	def test_nothing_prepaid_is_nothing(self):
		reading = changed(totals__prepaid="", totals__amount_due="178.50")
		self.assertEqual(run(reading).result("due_eq_gross_minus_prepaid").status, Status.OK)

	def test_without_gross_or_due_it_cannot_be_checked(self):
		reading = changed(totals__amount_due="")
		self.assertEqual(run(reading).result("due_eq_gross_minus_prepaid").status, Status.NOT_CHECKABLE)


def without_vat(**totals: str) -> dict:
	"""A receipt over 120.00 that prints no VAT: no VAT total, no VAT row and lines without a rate, and the totals
	given."""
	reading = changed(
		totals={"total_gross": "120.00", **totals},
		vat_breakdown=[],
		lines=[{"position": "1", "quantity": "1", "unit_net_price": "120.00", "line_net_amount": "120.00"}],
	)
	reading["payment"]["debited_iban"] = ""
	return reading


class TestNoVatPrinted(TestCase):
	def test_a_gross_total_alone_is_usable(self):
		checked = run(without_vat())
		self.assertEqual(checked.result("net_plus_vat_eq_gross").status, Status.OK)
		self.assertTrue(checked.usable)
		self.assertTrue(checks.prints_no_vat(without_vat()))

	def test_a_net_total_equal_to_the_gross_total_is_usable(self):
		for totals in ({"total_net": "120.00"}, {"total_net": "-120.00", "total_gross": "120.00"}):
			with self.subTest(totals=totals):
				self.assertTrue(run(without_vat(**totals)).usable)

	def test_a_vat_total_of_zero_without_a_net_total_is_usable(self):
		self.assertTrue(run(without_vat(total_vat="0.00")).usable)
		self.assertTrue(checks.prints_no_vat(without_vat(total_vat="0.00")))

	def test_a_row_at_the_rate_zero_without_tax_prints_no_vat(self):
		row = {"category": "", "rate": "0", "taxable_amount": "120.00", "tax_amount": "0.00"}
		reading = without_vat()
		reading["vat_breakdown"] = [row]
		self.assertTrue(checks.prints_no_vat(reading))
		self.assertTrue(run(reading).usable)
		reading["vat_breakdown"] = [dict(row, tax_amount="")]
		self.assertTrue(run(reading).usable)

	def test_a_net_total_that_differs_from_the_gross_total_cannot_be_compared(self):
		reading = without_vat(total_net="100.00")
		reading["lines"][0].update(unit_net_price="100.00", line_net_amount="100.00")
		checked = run(reading)
		self.assertEqual(checked.result("net_plus_vat_eq_gross").status, Status.NOT_CHECKABLE)
		self.assertFalse(checked.usable)
		self.assertEqual(checked.blocking, ("not_checkable.net_plus_vat_eq_gross",))

	def test_bases_of_rows_that_differ_from_the_gross_total_cannot_be_compared(self):
		reading = without_vat()
		reading["vat_breakdown"] = [{"rate": "0", "taxable_amount": "100.00", "tax_amount": "0.00"}]
		self.assertFalse(run(reading).usable)

	def test_a_vat_total_of_zero_and_a_different_net_total_fail_as_before(self):
		result = run(without_vat(total_net="100.00", total_vat="0.00")).result("net_plus_vat_eq_gross")
		self.assertEqual(result.status, Status.FAILED)

	def test_a_document_that_prints_vat_anywhere_still_needs_its_totals(self):
		taxed_row = {"rate": "19", "taxable_amount": "100.84", "tax_amount": "19.16"}
		cases = {
			"a vat total": without_vat(total_vat="19.16"),
			"a row with a rate": changed(totals={"total_gross": "300.00"}, vat_breakdown=[{"rate": "19"}]),
			"a row with tax": changed(totals={"total_gross": "120.00"}, vat_breakdown=[{"tax_amount": "1"}]),
			"a taxed row": changed(totals={"total_gross": "120.00"}, vat_breakdown=[taxed_row]),
			"a line with a rate": changed(totals={"total_gross": "300.00"}, vat_breakdown=[]),
		}
		for name, reading in cases.items():
			with self.subTest(name):
				self.assertFalse(checks.prints_no_vat(reading))
				checked = run(reading)
				self.assertEqual(checked.result("net_plus_vat_eq_gross").status, Status.NOT_CHECKABLE)
				self.assertFalse(checked.usable)

	def test_a_rate_or_a_vat_total_that_is_no_number_prints_vat(self):
		self.assertFalse(checks.prints_no_vat(without_vat(total_vat="n/a")))
		reading = without_vat()
		reading["vat_breakdown"] = [{"rate": "x"}]
		self.assertFalse(checks.prints_no_vat(reading))

	def test_without_a_gross_total_nothing_can_be_compared(self):
		reading = without_vat(total_gross="", total_net="120.00")
		self.assertFalse(run(reading).usable)
		self.assertFalse(run(without_vat(total_gross="")).usable)


class TestBlocking(TestCase):
	def test_a_usable_reading_has_nothing_that_blocks_it(self):
		self.assertEqual(run(GOOD).blocking, ())

	def test_the_failed_checks_block_a_reading(self):
		checked = run(changed(totals__total_gross="180.00", totals__amount_due="130.00"))
		self.assertEqual(checked.blocking, ("net_plus_vat_differs_from_gross",))

	def test_totals_that_cannot_be_compared_are_named(self):
		checked = run(changed(totals__total_gross="", totals__amount_due=""))
		self.assertEqual(checked.blocking, ("not_checkable.net_plus_vat_eq_gross",))
		self.assertTrue(is_name(checked.blocking[0]))
		checked = run(changed(totals__total_gross="", totals__amount_due="", payment__due_date="1999"))
		self.assertEqual(checked.blocking, ("date_not_iso", "not_checkable.net_plus_vat_eq_gross"))


class TestIban(TestCase):
	def test_a_known_iban_is_valid_with_or_without_blanks_and_in_any_case(self):
		for iban in ("DE04123456780000000041", "de04 1234 5678 0000 0000 41", "GB82WEST12345698765432"):
			self.assertTrue(checks.valid_iban(iban), iban)

	def test_a_wrong_checksum_or_shape_is_no_iban(self):
		for iban in ("DE04123456780000000042", "DE0412345678000000004", "12345", "", "DE04-1234"):
			self.assertFalse(checks.valid_iban(iban), iban)

	def test_every_account_is_checked_the_debited_one_too(self):
		result = run(changed(payment__debited_iban="DE31123456780000000049")).result("iban_checksum")
		self.assertEqual((result.status, result.code), (Status.FAILED, "iban_checksum_wrong"))
		self.assertEqual(result.where, ("payment.debited_iban",))
		reading = changed()
		reading["payment"]["accounts"][0]["iban"] = "DE04123456780000000040"
		self.assertEqual(run(reading).result("iban_checksum").where, ("payment.accounts[1].iban",))

	def test_a_masked_account_is_no_iban_to_check(self):
		reading = changed(payment__debited_iban="DE31 1234 XXXX XXXX 0000 40")
		self.assertEqual(run(reading).result("iban_checksum").status, Status.OK)

	def test_without_an_account_it_cannot_be_checked(self):
		reading = changed(payment__debited_iban="")
		reading["payment"]["accounts"] = []
		self.assertEqual(run(reading).result("iban_checksum").status, Status.NOT_CHECKABLE)
		reading["payment"]["accounts"] = [{"iban": "DE89XXXXXXXXXXXXXXXXXX"}]
		self.assertEqual(run(reading).result("iban_checksum").status, Status.NOT_CHECKABLE)


class TestRoles(TestCase):
	def test_the_debited_account_is_not_the_account_to_pay_to(self):
		reading = changed()
		reading["payment"]["accounts"][1]["role"] = "payee"
		result = run(reading).result("debited_account_not_payee")
		self.assertEqual((result.status, result.code), (Status.FAILED, "debited_account_is_payee"))
		self.assertEqual(result.where, ("payment.accounts[2]",))
		self.assertFalse(run(reading).usable)

	def test_the_comparison_ignores_blanks_and_case(self):
		reading = changed(payment__debited_iban="de31 1234 5678 0000 0000 40")
		reading["payment"]["accounts"][1]["role"] = "payee"
		self.assertEqual(run(reading).result("debited_account_not_payee").status, Status.FAILED)

	def test_without_a_debited_account_it_cannot_be_checked(self):
		self.assertEqual(
			run(changed(payment__debited_iban="")).result("debited_account_not_payee").status,
			Status.NOT_CHECKABLE,
		)


class TestVatId(TestCase):
	def test_the_format_of_each_country(self):
		for vat_id in (
			"DE123456789",
			"ATU12345678",
			"NL123456789B01",
			"FR12345678901",
			"FRAB123456789",
			"ES12345678Z",
			"IE1234567AB",
			"IE1A23456B",
			"GB123456789",
			"CHE123456789MWST",
			"EL123456789",
			"de 123 456 789",
		):
			self.assertEqual(checks.vat_id_status(vat_id), Status.OK, vat_id)
		for vat_id in ("DE12345678", "DE1234567890", "ATU1234567", "NL123456789", "CHE12345"):
			self.assertEqual(checks.vat_id_status(vat_id), Status.FAILED, vat_id)

	def test_a_prefix_without_a_format_or_nothing_cannot_be_checked(self):
		self.assertEqual(checks.vat_id_status("XX123"), Status.NOT_CHECKABLE)
		self.assertEqual(checks.vat_id_status(""), Status.NOT_CHECKABLE)

	def test_a_wrong_format_of_the_seller_or_buyer_fails(self):
		result = run(changed(seller__vat_id="DE12345")).result("vat_id_format")
		self.assertEqual((result.status, result.code), (Status.FAILED, "vat_id_format_wrong"))
		self.assertEqual(result.where, ("seller.vat_id",))

	def test_nothing_to_check_is_not_checkable(self):
		reading = changed(seller__vat_id="", buyer__vat_id="")
		self.assertEqual(run(reading).result("vat_id_format").status, Status.NOT_CHECKABLE)
		reading = changed(seller__vat_id="XX123", buyer__vat_id="")
		self.assertEqual(run(reading).result("vat_id_format").status, Status.NOT_CHECKABLE)


class TestDates(TestCase):
	def test_a_date_must_be_an_iso_date(self):
		result = run(changed(document__issue_date="03.11.2026")).result("dates_plausible")
		self.assertEqual((result.status, result.code), (Status.FAILED, "date_not_iso"))
		self.assertEqual(result.where, ("document.issue_date",))
		self.assertEqual(
			run(changed(document__issue_date="2026-02-30")).result("dates_plausible").code, "date_not_iso"
		)

	def test_a_date_must_lie_in_the_years_the_checks_allow(self):
		for value in ("2014-12-31", "2031-01-01"):
			result = run(changed(payment__due_date=value)).result("dates_plausible")
			self.assertEqual(result.code, "date_implausible", value)

	def test_the_issue_date_may_not_lie_beyond_the_reference_date_by_more_than_a_month(self):
		self.assertEqual(
			run(changed(document__issue_date="2027-01-01")).result("dates_plausible").status, Status.OK
		)
		result = run(changed(document__issue_date="2027-01-02", payment__due_date="")).result(
			"dates_plausible"
		)
		self.assertEqual((result.status, result.code), (Status.FAILED, "date_implausible"))

	def test_the_tolerances_are_parameters(self):
		tolerances = checks.Tolerances(future_days=0, earliest=date(2026, 1, 1))
		result = run(changed(document__issue_date="2026-12-02"), tolerances=tolerances).result(
			"dates_plausible"
		)
		self.assertEqual(result.code, "date_implausible")
		result = run(changed(document__period_start="2025-12-31"), tolerances=tolerances).result(
			"dates_plausible"
		)
		self.assertEqual(result.code, "date_implausible")

	def test_a_period_may_not_end_before_it_starts(self):
		result = run(changed(document__period_start="2026-11-01", document__period_end="2026-10-01")).result(
			"dates_plausible"
		)
		self.assertEqual((result.status, result.code), (Status.FAILED, "period_reversed"))

	def test_the_first_kind_of_problem_names_the_code_and_all_places_are_listed(self):
		reading = changed(document__issue_date="2026-13-01", payment__due_date="2014-01-01")
		result = run(reading).result("dates_plausible")
		self.assertEqual(result.code, "date_not_iso")
		self.assertEqual(result.where, ("document.issue_date", "payment.due_date"))

	def test_no_date_cannot_be_checked(self):
		reading = changed(
			document__issue_date="", document__period_start="", document__period_end="", payment__due_date=""
		)
		self.assertEqual(run(reading).result("dates_plausible").status, Status.NOT_CHECKABLE)

	def test_due_is_not_before_issue(self):
		result = run(changed(payment__due_date="2026-11-02")).result("due_not_before_issue")
		self.assertEqual((result.status, result.code), (Status.FAILED, "due_before_issue"))
		self.assertEqual(
			run(changed(payment__due_date="2026-11-03")).result("due_not_before_issue").status, Status.OK
		)
		self.assertEqual(
			run(changed(payment__due_date="")).result("due_not_before_issue").status, Status.NOT_CHECKABLE
		)
		self.assertEqual(
			run(changed(payment__due_date="soon")).result("due_not_before_issue").status, Status.NOT_CHECKABLE
		)


class TestCurrencyAndDocuments(TestCase):
	def test_the_currency_is_three_capital_letters(self):
		result = run(changed(document__currency="Euro")).result("currency_code")
		self.assertEqual((result.status, result.code), (Status.FAILED, "currency_not_iso"))
		self.assertEqual(
			run(changed(document__currency="")).result("currency_code").status, Status.NOT_CHECKABLE
		)

	def test_the_count_of_further_documents_is_the_number_of_their_entries(self):
		reading = changed(documents={"count": "1", "further": [{"kind": "invoice", "page_from": "3"}]})
		self.assertEqual(run(reading).result("documents_counted").status, Status.OK)
		reading = changed(documents={"count": "2", "further": [{"kind": "invoice"}]})
		result = run(reading).result("documents_counted")
		self.assertEqual((result.status, result.code), (Status.FAILED, "documents_count_differs"))
		self.assertFalse(run(reading).usable)

	def test_entries_without_a_count_do_not_agree_either(self):
		reading = changed(documents={"count": "", "further": [{"kind": "invoice"}]})
		self.assertEqual(run(reading).result("documents_counted").status, Status.FAILED)

	def test_no_count_and_no_entries_is_one_document_that_is_not_known(self):
		reading = changed(documents={"count": "", "further": []})
		self.assertEqual(run(reading).result("documents_counted").status, Status.NOT_CHECKABLE)

	def test_the_count_may_not_be_a_fraction(self):
		reading = changed(documents={"count": "0.5", "further": []})
		self.assertEqual(run(reading).result("documents_counted").status, Status.FAILED)


class TestLineArithmetic(TestCase):
	def test_quantity_times_price_is_the_line_net_with_its_adjustments(self):
		reading = changed()
		reading["lines"][0]["line_net_amount"] = "95.00"
		reading["lines"][0]["allowance_amount"] = "5.00"
		self.assertEqual(run(reading).result("line_arithmetic").status, Status.OK)
		reading["lines"][0]["allowance_amount"] = ""
		result = run(reading).result("line_arithmetic")
		self.assertEqual(
			(result.status, result.code), (Status.FAILED, "line_differs_from_price_times_quantity")
		)
		self.assertEqual(result.where, ("lines[1]",))

	def test_it_is_information_only_and_does_not_make_a_reading_unusable(self):
		reading = changed()
		reading["lines"][0]["unit_net_price"] = "60.00"
		checked = run(reading)
		self.assertEqual(checked.result("line_arithmetic").status, Status.FAILED)
		self.assertTrue(checked.usable)
		self.assertEqual(checked.failed, ())
		self.assertEqual([result.check for result in checked.warnings], ["line_arithmetic"])

	def test_a_line_without_quantity_price_or_net_is_not_checked(self):
		reading = changed()
		reading["lines"] = [{"line_net_amount": "10.00"}]
		self.assertEqual(run(reading).result("line_arithmetic").status, Status.NOT_CHECKABLE)


class TestVerdict(TestCase):
	def test_a_failed_check_makes_a_reading_unusable_and_its_code_is_listed(self):
		checked = run(changed(totals__total_gross="180.00", totals__amount_due="130.00"))
		self.assertFalse(checked.usable)
		self.assertEqual([result.check for result in checked.failed], ["net_plus_vat_eq_gross"])
		self.assertEqual(checked.codes, ("net_plus_vat_differs_from_gross",))

	def test_every_check_names_the_codes_it_can_fail_with_and_they_are_plain_names(self):
		self.assertEqual(set(checks.FAIL_CODES), set(checks.CORE_CHECKS + checks.INFO_CHECKS))
		for codes in checks.FAIL_CODES.values():
			self.assertTrue(codes)
			self.assertTrue(all(is_name(code) for code in codes), codes)
		self.assertEqual(
			checks.FAIL_CODES["dates_plausible"], ("date_not_iso", "date_implausible", "period_reversed")
		)

	def test_the_kinds_the_checks_read_are_the_kinds_of_the_definition(self):
		self.assertEqual(schema.paths_of(schema.Kind.DATE).count("document.issue_date"), 1)
		self.assertEqual(checks.AMOUNT_KINDS, (schema.Kind.AMOUNT, schema.Kind.QUANTITY, schema.Kind.RATE))

	def test_amounts_are_decimals(self):
		self.assertEqual(checks.amount("1234.50"), Decimal("1234.50"))
		self.assertIsNone(checks.amount("abc"))
		self.assertIsNone(checks.amount(""))


def small_amount(rows=({"rate": "19"},), **totals: str) -> dict:
	"""A receipt of a domestic seller over 11.90 in EUR that prints the gross total and the rate of 19 % alone, as an
	invoice of a small amount may."""
	reading = changed(
		totals={"total_gross": "11.90", **totals},
		vat_breakdown=list(rows),
		lines=[{"position": "1", "quantity": "1", "line_net_amount": "11.90", "vat_rate": "19"}],
	)
	reading["seller"]["country"] = "DE"
	reading["payment"]["debited_iban"] = ""
	return reading


class TestSmallAmount(TestCase):
	def test_a_gross_total_and_one_rate_of_a_domestic_seller_are_usable(self):
		for rows in (({"rate": "19"},), (), ({"rate": "19.00", "category": "standard"},)):
			with self.subTest(rows=rows):
				reading = small_amount(rows)
				self.assertEqual(checks.small_amount_rate(reading), Decimal(19))
				self.assertTrue(run(reading).usable)
		self.assertEqual(checks.small_amount_rate(small_amount(total_gross="250.00")), Decimal(19))
		self.assertEqual(checks.small_amount_rate(small_amount(total_gross="-11.90")), Decimal(19))

	def test_the_seat_is_the_printed_country_or_else_the_vat_id(self):
		reading = small_amount()
		reading["seller"].update(country="", vat_id="DE123456789")
		self.assertEqual(checks.small_amount_rate(reading), Decimal(19))

	def test_anything_else_is_not_a_small_amount_and_its_totals_cannot_be_compared(self):
		def seller(**values):
			reading = small_amount()
			reading["seller"].update(values)
			return reading

		def document(**values):
			reading = small_amount()
			reading["document"].update(values)
			return reading

		def line_rate(rate):
			reading = small_amount()
			reading["lines"][0]["vat_rate"] = rate
			return reading

		cases = {
			"above the limit": small_amount(total_gross="250.01"),
			"no gross total": small_amount(total_gross=""),
			"a gross total of 0": small_amount(total_gross="0.00"),
			"a net total": small_amount(total_net="10.00"),
			"a vat total": small_amount(total_vat="1.90"),
			"a base": small_amount(({"rate": "19", "taxable_amount": "10.00"},)),
			"a tax": small_amount(({"rate": "19", "tax_amount": "1.90"},)),
			"two rows": small_amount(({"rate": "19"}, {"rate": "19"})),
			"two rates": small_amount(({"rate": "19"}, {"rate": "7"})),
			"a line at another rate": line_rate("7"),
			"a rate of 0": small_amount(({"rate": "0"},)) | {"lines": []},
			"a rate that is no number": line_rate("x"),
			"a foreign seller": seller(country="AT"),
			"no seat": seller(country="", vat_id=""),
			"an unclear seat": seller(country="DE", vat_id="ATU12345678"),
			"another currency": document(currency="USD"),
			"no currency": document(currency=""),
		}
		for name, reading in cases.items():
			with self.subTest(name):
				self.assertIsNone(checks.small_amount_rate(reading))
				if name not in ("a vat total", "a tax", "a rate of 0"):
					self.assertFalse(run(reading).usable)
