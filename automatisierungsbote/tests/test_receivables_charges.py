"""The charges of a reminder: the last day without interest of a row is the date of its own first reminder, so that
the first day with interest is the day after it, unless the rule takes the due date; never before the day ERPNext
computed; and the flat sum claimed once for an invoice across its letters and rows."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.receivables import charges
from automatisierungsbote.packs.receivables.charges import flat_sum

POSTING = date(2027, 2, 19)


class InterestTest(TestCase):
	def test_the_last_day_without_interest_is_the_date_of_the_first_reminder(self):
		self.assertEqual(
			charges.interest_start(date(2027, 2, 5), POSTING, from_due_date=False), date(2027, 2, 5)
		)

	def test_a_row_reminded_for_the_first_time_carries_no_interest(self):
		start = charges.interest_start(None, POSTING, from_due_date=False)
		self.assertEqual(start, POSTING)
		self.assertEqual(charges.interest_days(charges.interest_from(date(2027, 1, 31), start), POSTING), 0)

	def test_the_due_date_leaves_the_day_erpnext_computed(self):
		self.assertIsNone(charges.interest_start(date(2027, 2, 5), POSTING, from_due_date=True))

	def test_interest_never_starts_before_the_day_erpnext_computed(self):
		self.assertEqual(charges.interest_from(date(2027, 1, 20), date(2027, 2, 5)), date(2027, 2, 5))
		self.assertEqual(charges.interest_from(date(2027, 2, 10), date(2027, 2, 5)), date(2027, 2, 10))
		self.assertEqual(charges.interest_from(date(2027, 1, 20), None), date(2027, 1, 20))

	def test_the_days_of_interest_count_from_the_day_after_the_first_reminder_to_the_letter(self):
		self.assertEqual(charges.interest_days(date(2027, 2, 5), POSTING), 14)
		self.assertEqual(charges.interest_days(date(2027, 2, 20), POSTING), 0)


class FlatSumTest(TestCase):
	def test_the_first_letter_with_a_fee_claims_the_fee_of_its_type(self):
		self.assertEqual(flat_sum(Decimal(40), Decimal(0), Decimal(0), Decimal(0)), Decimal(40))
		self.assertEqual(flat_sum(Decimal(-5), Decimal(0), Decimal(0), Decimal(0)), Decimal(0))

	def test_a_later_letter_of_the_same_rows_repeats_the_unpaid_flat_sum_and_never_adds_a_second(self):
		self.assertEqual(flat_sum(Decimal(40), Decimal(40), Decimal(0), Decimal(0)), Decimal(40))

	def test_a_paid_flat_sum_is_not_claimed_again_and_a_part_paid_one_only_in_its_rest(self):
		self.assertEqual(flat_sum(Decimal(40), Decimal(40), Decimal("45.10"), Decimal(0)), Decimal(0))
		self.assertEqual(flat_sum(Decimal(40), Decimal(40), Decimal(15), Decimal(0)), Decimal(25))
		self.assertEqual(flat_sum(Decimal(40), Decimal(40), Decimal(-3), Decimal(0)), Decimal(40))

	def test_a_later_letter_claims_at_most_the_fee_of_its_own_type(self):
		self.assertEqual(flat_sum(Decimal(0), Decimal(40), Decimal(0), Decimal(0)), Decimal(0))
		self.assertEqual(flat_sum(Decimal(30), Decimal(40), Decimal(0), Decimal(0)), Decimal(30))

	def test_other_rows_of_an_invoice_with_a_flat_sum_claim_none(self):
		self.assertEqual(flat_sum(Decimal(40), Decimal(0), Decimal(0), Decimal(40)), Decimal(0))
