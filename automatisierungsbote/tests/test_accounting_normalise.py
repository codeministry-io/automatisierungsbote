"""The results of the accounting pack and the normalisation of what a bank delivers: IBANs, amounts, currencies,
references, invoice numbers and periods."""

import time
from datetime import date, datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.normalise import (
	iban_is_valid,
	invoice_numbers,
	is_unknown,
	normalise_amount,
	normalise_currency,
	normalise_date,
	normalise_iban,
	normalise_identifier,
	normalise_period,
	normalise_text,
	number_appears,
	periods,
	reference_appears,
	signed_amount,
)
from automatisierungsbote.packs.accounting.results import (
	Code,
	Reason,
	Status,
	certain,
	not_applicable,
	not_certain,
	reason,
)
from automatisierungsbote.tests.accounting_data import BROKEN_IBAN, GIRO_IBAN, row


class ResultTest(TestCase):
	def test_a_reason_carries_its_parameters_as_sorted_strings(self):
		found = reason(Code.AMOUNT_ABOVE_CAP, cap=Decimal("500.00"), amount=Decimal("500.01"))
		self.assertEqual(found, Reason(Code.AMOUNT_ABOVE_CAP, (("amount", "500.01"), ("cap", "500.00"))))
		self.assertEqual(found.param("cap"), "500.00")
		self.assertIsNone(found.param("other"))

	def test_dates_and_sequences_become_plain_text(self):
		found = reason(Code.PERIOD_MISMATCH, on=date(2027, 1, 2), quoted=("2026-11", "2026-12"))
		self.assertEqual(found.params, (("on", "2027-01-02"), ("quoted", "2026-11,2026-12")))

	def test_the_three_statuses(self):
		self.assertTrue(certain(1, reason(Code.AMOUNT_KNOWN)).certain)
		self.assertEqual(certain(1).value, 1)
		missing = not_certain(reason(Code.AMOUNT_ZERO), candidates=(1, 2))
		self.assertEqual(
			(missing.status, missing.value, missing.candidates), (Status.NOT_CERTAIN, None, (1, 2))
		)
		self.assertFalse(missing.certain)
		self.assertEqual(missing.codes(), (Code.AMOUNT_ZERO,))
		self.assertEqual(not_applicable(reason(Code.NO_INVOICE_NAMED)).status, Status.NOT_APPLICABLE)


class IbanTest(TestCase):
	def test_ibans(self):
		cases = [
			(GIRO_IBAN, GIRO_IBAN),
			("de17 1234 5678 0000 0000 01", GIRO_IBAN),
			(" DE17\t123456780000000001 ", GIRO_IBAN),
			(BROKEN_IBAN, None),
			("DE17123456780000000002", None),
			("DE1712345678", None),
			("17DE123456780000000001", None),
			("DE17-1234-5678-0000-0000-01", None),
			("", None),
			(None, None),
			(17123456780000000001, None),
		]
		for value, expected in cases:
			with self.subTest(value=value):
				self.assertEqual(normalise_iban(value), expected)
				self.assertEqual(iban_is_valid(value), expected is not None)


class AmountTest(TestCase):
	def test_amounts(self):
		cases = [
			(Decimal("12.30"), Decimal("12.30")),
			(Decimal("-0.01"), Decimal("-0.01")),
			(12, Decimal(12)),
			("12.30", Decimal("12.30")),
			(" -12.30 ", Decimal("-12.30")),
			("+5", Decimal(5)),
			(12.3, None),
			(True, None),
			(Decimal("NaN"), None),
			(Decimal("Infinity"), None),
			("12,30", None),
			("1.234,56", None),
			("12.", None),
			("abc", None),
			(None, None),
		]
		for value, expected in cases:
			with self.subTest(value=value):
				self.assertEqual(normalise_amount(value), expected)

	def test_an_amount_keeps_its_digits(self):
		self.assertEqual(str(normalise_amount("12.300")), "12.300")

	def test_the_signed_amount_of_a_row(self):
		cases = [
			({"amount": Decimal("-12.30")}, Decimal("-12.30"), None),
			({"amount": None, "deposit": Decimal("5.00")}, Decimal("5.00"), None),
			({"amount": None, "withdrawal": Decimal("5.00")}, Decimal("-5.00"), None),
			({"amount": None, "deposit": Decimal(0), "withdrawal": Decimal("5.00")}, Decimal("-5.00"), None),
			({"amount": Decimal("-5.00"), "withdrawal": Decimal("5.00")}, Decimal("-5.00"), None),
			({"amount": Decimal("-5.01"), "withdrawal": Decimal("5.00")}, None, Code.AMOUNT_CONFLICT),
			({"amount": None, "deposit": Decimal(1), "withdrawal": Decimal(1)}, None, Code.FIELD_INVALID),
			({"amount": None, "deposit": Decimal(-1)}, None, Code.FIELD_INVALID),
			({"amount": None, "withdrawal": Decimal(-1)}, None, Code.FIELD_INVALID),
			({"amount": 1.5}, None, Code.FIELD_INVALID),
			({"amount": None, "deposit": "x"}, None, Code.FIELD_INVALID),
			({"amount": None}, None, Code.FIELD_UNKNOWN),
			({"amount": "  "}, None, Code.FIELD_UNKNOWN),
			({"amount": Decimal("0.00")}, None, Code.AMOUNT_ZERO),
			({"amount": None, "deposit": Decimal(0), "withdrawal": Decimal(0)}, None, Code.AMOUNT_ZERO),
		]
		for fields, value, code in cases:
			with self.subTest(fields=fields):
				result = signed_amount(row(**fields))
				self.assertEqual(result.value, value)
				self.assertEqual(result.codes(), (code or Code.AMOUNT_KNOWN,))
				self.assertEqual(result.certain, code is None)


class FieldTest(TestCase):
	def test_unknown_values(self):
		for value, unknown in ((None, True), ("", True), ("  \n", True), ("x", False), (0, False)):
			with self.subTest(value=value):
				self.assertEqual(is_unknown(value), unknown)

	def test_currencies(self):
		for value, expected in (
			("eur", "EUR"),
			(" EUR ", "EUR"),
			("EURO", None),
			("E1R", None),
			(None, None),
		):
			with self.subTest(value=value):
				self.assertEqual(normalise_currency(value), expected)

	def test_identifiers_and_texts(self):
		self.assertEqual(normalise_identifier(" de98 zzz 09999999999 "), "DE98ZZZ09999999999")
		self.assertIsNone(normalise_identifier("  "))
		self.assertIsNone(normalise_identifier(5))
		self.assertEqual(normalise_text("  a \n b  "), "a b")
		self.assertIsNone(normalise_text(" "))
		self.assertIsNone(normalise_text(None))

	def test_dates(self):
		self.assertEqual(normalise_date(date(2027, 1, 1)), date(2027, 1, 1))
		self.assertIsNone(normalise_date(datetime(2027, 1, 1, 12)))
		self.assertIsNone(normalise_date("2027-01-01"))


class ReferenceTest(TestCase):
	def test_a_reference_appears_as_whole_tokens(self):
		cases = [
			("RE-2026-0015", "Payment RE-2026-0015 thank you", True),
			("re-2026-0015", "PAYMENT RE-2026-0015", True),
			("RE-2026-0015", "SVWZ+RE-2026-0015 EREF+X", True),
			("RE-2026-0015", "invoice RE-2026-0015.", True),
			("RE-2026-0015", "invoice RE-2026-0015. Thanks", True),
			("RE-2026-0015", "(RE-2026-0015)", True),
			("RE-2026-0015", "RE-2026-0015/RE-2026-0016", True),
			("RE-2026-0015", "invoice;RE-2026-0015,", True),
			("4711 0815", "ref 4711   0815 end", True),
			("2026-0015", "RE-2026-0015", False),
			("RE-2026-001", "RE-2026-0015", False),
			("RE-2026-0015", "XRE-2026-0015", False),
			("RE-2026-0015", "RE-2026-0015.1", False),
			("4711", "amount 4711.50", False),
			("RE-2026-0015", None, False),
			(None, "RE-2026-0015", False),
			("  ", "RE-2026-0015", False),
			("a+b", "x a+b y", True),
		]
		for reference, text, expected in cases:
			with self.subTest(reference=reference, text=text):
				self.assertEqual(reference_appears(reference, text), expected)

	def test_invoice_numbers_by_a_pattern(self):
		cases = [
			(("Invoice RE-2026-0015",), ("re-2026-0015",)),
			(("RE-2026-0015 and RE-2026-0016",), ("re-2026-0015", "re-2026-0016")),
			(("RE-2026-0015", "re-2026-0015"), ("re-2026-0015",)),
			(("XRE-2026-0015 RE-2026-00155",), ()),
			((None, "EREF+RE-2026-0015"), ("re-2026-0015",)),
		]
		for texts, expected in cases:
			with self.subTest(texts=texts):
				found = invoice_numbers(r"RE-\d{4}-\d{4}", *texts)
				self.assertTrue(found.certain)
				self.assertEqual(found.value, expected)
				self.assertEqual(found.reasons[0].param("numbers"), ",".join(expected))

	def test_an_invoice_number_is_bounded_by_anything_that_is_no_letter_or_digit(self):
		"""The number is a run of its own tokens: before and after it stands the start or end of the text or a
		character that is no letter or digit, a hyphen glued to a prefix included; a decimal point or comma between
		digits does not end it."""
		cases = [
			("RE2600123", "ABC-RE2600123", True),
			("RE2600123", "abc-re2600123 thank you", True),
			("RE2600123", "RE2600123 payment", True),
			("RE2600123", "payment RE2600123", True),
			("RE2600123", "RE2600123", True),
			("RE2600123", "X_RE2600123_Y", True),
			("RE2600123", "KD4711-RE2600123-01", True),
			("RE-2026-0015", "SVWZ+RE-2026-0015 EREF+X", True),
			("RE-2026-0015", "invoice RE-2026-0015.", True),
			("2026-0015", "RE-2026-0015", True),
			("4711 0815", "ref 4711   0815 end", True),
			("RE2600123", "ABCRE2600123", False),
			("RE2600123", "RE26001234", False),
			("RE2600123", "XRE2600123Y", False),
			("RE2600123", "ABC-RE2600123X", False),
			("RE-2026-001", "RE-2026-0015", False),
			("RE-2026-0015", "RE-2026-0015.1", False),
			("4711", "amount 4711.50", False),
			("4711", "amount 1,4711", False),
			("RE2600123", "RNR-RE 2600123 EREF: X", True),
			("RE2600123", "Rechnung RE  2600123", True),
			("2600123RE", "2600123 RE", True),
			("RE-2026-0015", "RE -2026-0015", False),
			("RE2600123", "RE26 00123", False),
			("RE2600123", "RE 26001234", False),
			("RE2600123", "ARE 2600123", False),
			("RE2600123", None, False),
			(None, "RE2600123", False),
			("  ", "RE2600123", False),
		]
		for number, text, expected in cases:
			with self.subTest(number=number, text=text):
				self.assertEqual(number_appears(number, text), expected)

	def test_invoice_numbers_by_a_pattern_glued_to_a_prefix(self):
		cases = [
			(("ABC-RE2600123",), ("re2600123",)),
			(("RE2600123 and ABC-RE2600124",), ("re2600123", "re2600124")),
			(("Payment KD-77-RE2600125",), ("re2600125",)),
			(("ABCRE2600123", "RE26001234", "RE2600123X"), ()),
		]
		for texts, expected in cases:
			with self.subTest(texts=texts):
				found = invoice_numbers(r"RE\d{7}", *texts)
				self.assertEqual(found.value, expected)

	def test_an_invalid_pattern_is_not_certain(self):
		for pattern in ("RE-(", "", None, 5):
			with self.subTest(pattern=pattern):
				found = invoice_numbers(pattern, "RE-2026-0015")
				self.assertEqual(found.status, Status.NOT_CERTAIN)
				self.assertEqual(found.reasons, (reason(Code.SETTING_INVALID, setting="invoice_pattern"),))


class PeriodTest(TestCase):
	def test_periods_in_texts(self):
		cases = [
			("LSt 11/2026", {"2026-11"}),
			("Beitrag 1.2027", {"2027-01"}),
			("USt 2026-11", {"2026-11"}),
			("USt 2026/11 and 12-2026", {"2026-11", "2026-12"}),
			("USt Q4/2026", {"2026-Q4"}),
			("USt q4 2026", {"2026-Q4"}),
			("USt 2026-Q4", {"2026-Q4"}),
			("paid 15.11.2026", set()),
			("paid 01/11/2026", set()),
			("paid 2026-11-15", set()),
			("13/2026", set()),
			("ref 11/20260", set()),
			(None, set()),
		]
		for text, expected in cases:
			with self.subTest(text=text):
				self.assertEqual(periods(text), frozenset(expected))

	def test_months_written_as_a_name_and_a_year(self):
		cases = [
			("Gehalt Oktober 2026", {"2026-10"}),
			("Lohn/Gehalt Januar 2027 Muster", {"2027-01"}),
			("Lohn Okt. 2026", {"2026-10"}),
			("Lohn Okt 2026", {"2026-10"}),
			("Salary October 2026", {"2026-10"}),
			("Gehalt Juni 2026 und Juli 2026", {"2026-06", "2026-07"}),
			("Gehalt 11/2026 Oktober 2026", {"2026-11"}),
			("BEITRAG 1126 - 1126 11/2026", {"2026-11"}),
			("BEITRAG 1026 - 1026 11/2026", {"2026-11"}),
			("Lohnsteuer Okt. 26", set()),
			("Oktober", set()),
			("Oktobers 2026", set()),
		]
		for text, expected in cases:
			with self.subTest(text=text):
				self.assertEqual(periods(text), frozenset(expected))

	def test_the_contribution_period_of_a_fund(self):
		cases = [
			("0000000000 FUND-00000000 EUR 980,40. BEITRAG 1126 - 1126 EREF: 0", {"2026-11"}),
			("Beitrag 0127-0127", {"2027-01"}),
			("BEITRAG 1026 - 1126", set()),
			("BEITRAG 1326 - 1326", set()),
			("1126 - 1126", set()),
		]
		for text, expected in cases:
			with self.subTest(text=text):
				self.assertEqual(periods(text), frozenset(expected))

	def test_a_period_of_a_liability(self):
		for value, expected in (
			("2026-11", "2026-11"),
			(" 2026-q4 ", "2026-Q4"),
			("2026-13", None),
			(None, None),
		):
			with self.subTest(value=value):
				self.assertEqual(normalise_period(value), expected)


class InvoiceNumbersMatcherTest(TestCase):
	"""Invoice numbers are found by the family's matcher, as Bankbote's workbench finds them: in time bounded by the
	text, never inside an amount, and not at all in a text too long to search."""

	def test_a_pattern_that_makes_a_backtracking_engine_run_for_minutes(self):
		started = time.monotonic()
		self.assertEqual(invoice_numbers(r"\d*\d*\d*\d*\d*\d*x", "1" * 140).value, ())
		self.assertLess(time.monotonic() - started, 5.0)

	def test_the_same_numbers_as_the_workbench(self):
		self.assertEqual(invoice_numbers(r"\d{4,5}", "Betrag 4711.50 Rechnung 4711").value, ("4711",))
		self.assertEqual(invoice_numbers(r"RE-\d{4}|RE-\d{4}-\d{2}", "RE-2026-01").value, ("re-2026-01",))
		self.assertEqual(invoice_numbers(r"RE \d{4}", "RE  2026").value, ("re 2026",))

	def test_a_text_too_long_or_a_pattern_outside_the_subset_is_not_certain(self):
		found = invoice_numbers(r"RE-\d+", "RE-1 " * 1000)
		self.assertFalse(found.certain)
		self.assertEqual(found.reasons[0].code.value, "text_not_searched")
		self.assertEqual(invoice_numbers("(RE)-\\d+", "RE-1").reasons[0].code.value, "setting_invalid")
		self.assertEqual(invoice_numbers(r"RE-\d+", None, "RE-7").value, ("re-7",))
