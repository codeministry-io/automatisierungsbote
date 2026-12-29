"""The facts of the receivables pack from plain values: the state of an invoice, the days it is overdue, the level of
reminder reached and the days since the latest reminder, for the invoice itself and for a reminder of it."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.receivables import facts
from automatisierungsbote.packs.receivables.facts import (
	BankValues,
	CaseValues,
	InvoiceValues,
	Reminder,
	days_overdue,
	invoice_state,
)

TODAY = date(2027, 3, 1)


def invoice(**changes) -> InvoiceValues:
	values = {
		"name": "ACC-SINV-2027-00042",
		"customer": "Example Customer",
		"company": "Example Trading GmbH",
		"currency": "EUR",
		"docstatus": 1,
		"is_return": False,
		"written_off": False,
		"outstanding": Decimal("119.00"),
		"due_date": date(2027, 2, 20),
	}
	return InvoiceValues(**(values | changes))


def case(**changes) -> CaseValues:
	values = {"invoice": invoice(), "reminders": (), "bank": BankValues(), "today": TODAY}
	return CaseValues(**(values | changes))


FIRST = Reminder("DUNN-02-27-00001", date(2027, 2, 1), "2027-02-01 09:00:00", 1)
SECOND = Reminder("DUNN-02-27-00007", date(2027, 2, 15), "2027-02-15 09:00:00", 2)


class StateTest(TestCase):
	def test_the_state_of_an_invoice(self):
		for changes, expected in (
			({}, facts.OPEN),
			({"docstatus": 2}, facts.CANCELLED),
			({"is_return": True}, facts.RETURN),
			({"written_off": True}, facts.WRITTEN_OFF),
			({"outstanding": Decimal(0)}, facts.PAID),
		):
			with self.subTest(changes=changes):
				self.assertEqual(invoice_state(invoice(**changes)), expected)

	def test_the_days_overdue_count_from_the_earliest_open_row_or_the_due_date(self):
		self.assertEqual(days_overdue(invoice(), TODAY), 9)
		rows = (date(2027, 2, 25), date(2027, 2, 10))
		self.assertEqual(days_overdue(invoice(open_due_dates=rows), TODAY), 19)
		self.assertIsNone(days_overdue(invoice(due_date=None), TODAY))


class FactsTest(TestCase):
	def test_an_invoice_without_a_reminder(self):
		found = facts.facts(
			case(
				invoice=invoice(
					modes=("Bank Draft", "Bank Draft"), recipient=" ap@example.com ", language="de"
				),
				bank=BankValues(date(2027, 2, 27), ("ACC-BTN-2027-00003",)),
				default_type="Example Reminder",
			)
		)
		self.assertEqual(
			found,
			{
				facts.INVOICE: "ACC-SINV-2027-00042",
				facts.CUSTOMER: "Example Customer",
				facts.STATE: facts.OPEN,
				facts.OUTSTANDING: Decimal("119.00"),
				facts.CURRENCY: "EUR",
				facts.MODES: '["Bank Draft"]',
				facts.POSSIBLE_PAYMENTS: 1,
				facts.POSSIBLE_PAYMENT_NAMES: "ACC-BTN-2027-00003",
				facts.LATER_REMINDER: False,
				facts.DAYS_OVERDUE: 9,
				facts.DUE_DATE: date(2027, 2, 20),
				facts.RECIPIENT: "ap@example.com",
				facts.LANGUAGE: "de",
				facts.DEFAULT_TYPE: "Example Reminder",
				facts.BANK_DATE: date(2027, 2, 27),
				facts.BANK_AGE: 2,
				facts.LEVEL: 0,
			},
		)

	def test_what_is_not_known_is_left_out(self):
		found = facts.facts(case(invoice=invoice(due_date=None, recipient="  ")))
		for key in (facts.DAYS_OVERDUE, facts.DUE_DATE, facts.RECIPIENT, facts.BANK_DATE, facts.BANK_AGE):
			self.assertNotIn(key, found)
		self.assertEqual((found[facts.MODES], found[facts.POSSIBLE_PAYMENT_NAMES]), ("[]", ""))

	def test_an_invoice_with_reminders_counts_from_the_latest(self):
		found = facts.facts(case(reminders=(SECOND, FIRST)))
		self.assertEqual(found[facts.LEVEL], 2)
		self.assertEqual(found[facts.LAST_REMINDER], SECOND.name)
		self.assertEqual(found[facts.DAYS_SINCE_REMINDER], 14)
		self.assertEqual(found[facts.FIRST_REMINDER_DATE], FIRST.posting_date)

	def test_a_reminder_has_its_own_level_and_days_and_knows_a_later_one(self):
		found = facts.facts(case(reminders=(FIRST, SECOND), subject_reminder=FIRST.name))
		self.assertEqual(
			(found[facts.LEVEL], found[facts.LAST_REMINDER], found[facts.DAYS_SINCE_REMINDER]),
			(1, FIRST.name, 28),
		)
		self.assertIs(found[facts.LATER_REMINDER], True)
		latest = facts.facts(case(reminders=(FIRST, SECOND), subject_reminder=SECOND.name))
		self.assertIs(latest[facts.LATER_REMINDER], False)

	def test_a_reminder_that_is_not_among_the_submitted_ones_has_no_level(self):
		found = facts.facts(case(reminders=(FIRST,), subject_reminder="DUNN-02-27-00099"))
		self.assertNotIn(facts.LEVEL, found)
		self.assertNotIn(facts.LAST_REMINDER, found)
		self.assertEqual(found[facts.FIRST_REMINDER_DATE], FIRST.posting_date)

	def test_every_fact_is_declared_once(self):
		keys = [fact.key for fact in facts.FACTS]
		self.assertEqual(len(keys), len(set(keys)))
		self.assertTrue(all(key.startswith("receivables.") for key in keys))


class WaitingTest(TestCase):
	def test_a_proposal_waits_while_its_invoice_is_open(self):
		self.assertTrue(facts.invoice_waits({"docstatus": 1, "outstanding_amount": 119.0}))
		for values in (
			{"docstatus": 1, "outstanding_amount": 0},
			{"docstatus": 2, "outstanding_amount": 119.0},
			{"docstatus": 1, "outstanding_amount": None},
			{"docstatus": 1, "outstanding_amount": "x"},
		):
			with self.subTest(values=values):
				self.assertFalse(facts.invoice_waits(values))

	def test_a_proposal_waits_while_its_reminder_is_unresolved(self):
		self.assertTrue(facts.reminder_waits({"docstatus": 1, "status": "Unresolved"}))
		self.assertFalse(facts.reminder_waits({"docstatus": 1, "status": "Resolved"}))
		self.assertFalse(facts.reminder_waits({"docstatus": 2, "status": "Unresolved"}))
