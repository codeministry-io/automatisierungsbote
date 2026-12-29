"""The charges of a reminder: interest from the day after the first reminder unless the rule takes the due date,
never before the day ERPNext computed, and the flat sum claimed once for an invoice across its letters."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.receivables import charges
from automatisierungsbote.packs.receivables.charges import EarlierCharge, flat_sum


class InterestTest(TestCase):
	def test_interest_runs_from_the_day_after_the_first_reminder(self):
		self.assertEqual(charges.interest_start(date(2027, 2, 1), from_due_date=False), date(2027, 2, 2))

	def test_the_due_date_or_no_reminder_leaves_the_day_erpnext_computed(self):
		self.assertIsNone(charges.interest_start(date(2027, 2, 1), from_due_date=True))
		self.assertIsNone(charges.interest_start(None, from_due_date=False))

	def test_interest_never_starts_before_the_day_erpnext_computed(self):
		self.assertEqual(charges.interest_from(date(2027, 1, 20), date(2027, 2, 2)), date(2027, 2, 2))
		self.assertEqual(charges.interest_from(date(2027, 2, 10), date(2027, 2, 2)), date(2027, 2, 10))
		self.assertEqual(charges.interest_from(date(2027, 1, 20), None), date(2027, 1, 20))

	def test_the_days_of_interest_up_to_the_date_of_the_dunning(self):
		self.assertEqual(charges.interest_days(date(2027, 2, 2), date(2027, 2, 16)), 14)
		self.assertEqual(charges.interest_days(date(2027, 2, 20), date(2027, 2, 16)), 0)


class FlatSumTest(TestCase):
	def test_the_first_letter_with_a_fee_claims_the_fee_of_its_type(self):
		self.assertEqual(flat_sum(Decimal(40), ()), Decimal(40))
		self.assertEqual(flat_sum(Decimal(40), (EarlierCharge(Decimal(0), Decimal(0)),)), Decimal(40))
		self.assertEqual(flat_sum(Decimal(-5), ()), Decimal(0))

	def test_a_later_letter_repeats_the_unpaid_flat_sum_and_never_adds_a_second(self):
		second = EarlierCharge(Decimal(40), Decimal(0))
		self.assertEqual(flat_sum(Decimal(40), (second,)), Decimal(40))
		third = EarlierCharge(Decimal(40), Decimal(0))
		self.assertEqual(flat_sum(Decimal(40), (second, third)), Decimal(40))

	def test_a_paid_flat_sum_is_not_claimed_again(self):
		self.assertEqual(flat_sum(Decimal(40), (EarlierCharge(Decimal(40), Decimal("45.10")),)), Decimal(0))
		self.assertEqual(flat_sum(Decimal(40), (EarlierCharge(Decimal(40), Decimal(15)),)), Decimal(25))

	def test_a_later_letter_claims_at_most_the_fee_of_its_own_type(self):
		self.assertEqual(flat_sum(Decimal(0), (EarlierCharge(Decimal(40), Decimal(0)),)), Decimal(0))
		self.assertEqual(flat_sum(Decimal(30), (EarlierCharge(Decimal(40), Decimal(0)),)), Decimal(30))
		self.assertEqual(flat_sum(Decimal(40), (EarlierCharge(Decimal(40), Decimal(-3)),)), Decimal(40))
