"""The facts of the receivables pack from plain values: the state of an invoice, the case rows of an instalment, an
invoice without a schedule and a reminder, the days overdue and the amount outstanding on them, the level reached and
the days since the latest reminder, the flat sums claimed before, and when a proposal still waits for a person."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.receivables import facts
from automatisierungsbote.packs.receivables.facts import (
	BankValues,
	CaseValues,
	Credit,
	DunningType,
	InvoiceValues,
	Reminder,
	ScheduleRow,
	case_due_dates,
	case_outstanding,
	credits_text,
	first_reminders,
	invoice_state,
	read_credits,
	read_types,
	types_text,
)

TODAY = date(2027, 3, 1)
JANUARY = ScheduleRow("ps-1", date(2027, 1, 31), Decimal("50.00"), "Bank Draft")
MARCH = ScheduleRow("ps-2", date(2027, 3, 31), Decimal("69.00"), "")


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
		"due_date": date(2027, 3, 31),
		"schedule": (JANUARY, MARCH),
		"customer_name": "Example Customer Ltd",
		"customer_type": "Company",
	}
	return InvoiceValues(**(values | changes))


def case(**changes) -> CaseValues:
	values = {"invoice": invoice(), "reminders": (), "bank": BankValues(), "today": TODAY, "rows": ("ps-1",)}
	return CaseValues(**(values | changes))


FIRST = Reminder("DUNN-02-27-00001", date(2027, 2, 5), "2027-02-05 09:00:00", 1, ("ps-1",))
SECOND = Reminder(
	"DUNN-02-27-00007", date(2027, 2, 19), "2027-02-19 09:00:00", 2, ("ps-1",), Decimal(40), Decimal(15)
)
OTHER = Reminder("DUNN-04-27-00001", date(2027, 4, 5), "2027-04-05 09:00:00", 1, ("ps-2",), Decimal(40))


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

	def test_the_case_rows_decide_what_is_outstanding_and_when_it_was_due(self):
		self.assertEqual(case_outstanding(invoice(), ("ps-1",)), Decimal("50.00"))
		self.assertEqual(case_outstanding(invoice(), ("ps-1", "ps-2")), Decimal("119.00"))
		self.assertEqual(case_outstanding(invoice(), (facts.WHOLE_INVOICE,)), Decimal("119.00"))
		self.assertEqual(case_outstanding(invoice(schedule=()), ("ps-1",)), Decimal("119.00"))
		self.assertEqual(case_due_dates(invoice(), ("ps-1", "ps-2")), (JANUARY.due_date, MARCH.due_date))
		paid = invoice(schedule=(ScheduleRow("ps-1", date(2027, 1, 31), Decimal(0)), MARCH))
		self.assertEqual(case_due_dates(paid, ("ps-1", "ps-2")), (MARCH.due_date,))
		self.assertEqual(case_due_dates(invoice(schedule=()), ("x",)), (date(2027, 3, 31),))
		self.assertEqual(case_due_dates(invoice(schedule=(), due_date=None), (facts.WHOLE_INVOICE,)), ())

	def test_the_first_reminder_of_each_row(self):
		self.assertEqual(
			first_reminders((SECOND, OTHER, FIRST)), {"ps-1": FIRST.posting_date, "ps-2": OTHER.posting_date}
		)


class FactsTest(TestCase):
	def test_an_overdue_instalment_without_a_reminder(self):
		found = facts.facts(
			case(
				invoice=invoice(recipient=" ap@example.com ", language="de", customer_disabled=True),
				bank=BankValues(
					date(2027, 2, 27), (Credit("ACC-BTN-2027-00003", Decimal("50.00"), date(2027, 2, 26)),)
				),
				default_type="Example Reminder",
				dunning_types={"Example Reminder": DunningType(Decimal(0), Decimal(0))},
			)
		)
		self.assertEqual(
			found,
			{
				facts.INVOICE: "ACC-SINV-2027-00042",
				facts.CUSTOMER: "Example Customer",
				facts.CUSTOMER_DISABLED: True,
				facts.STATE: facts.OPEN,
				facts.ROWS: '["ps-1"]',
				facts.OUTSTANDING: Decimal("50.00"),
				facts.CURRENCY: "EUR",
				facts.MODES: '["Bank Draft"]',
				facts.DUNNING_TYPES: '{"Example Reminder": ["0", "0"]}',
				facts.FLAT_SUM_CLAIMED: Decimal(0),
				facts.FLAT_SUM_PAID: Decimal(0),
				facts.FLAT_SUM_OTHER_ROWS: Decimal(0),
				facts.POSSIBLE_PAYMENTS: 1,
				facts.POSSIBLE_PAYMENT_NAMES: '[["ACC-BTN-2027-00003", "50.00", "2027-02-26"]]',
				facts.LATER_REMINDER: False,
				facts.DUE_DATE: JANUARY.due_date,
				facts.DAYS_OVERDUE: 29,
				facts.RECIPIENT: "ap@example.com",
				facts.LANGUAGE: "de",
				facts.CUSTOMER_NAME: "Example Customer Ltd",
				facts.CUSTOMER_TYPE: "Company",
				facts.DEFAULT_TYPE: "Example Reminder",
				facts.BANK_DATE: date(2027, 2, 27),
				facts.BANK_AGE: 2,
				facts.LEVEL: 0,
			},
		)

	def test_a_later_instalment_has_its_own_level_and_days(self):
		found = facts.facts(case(rows=("ps-2",), reminders=(FIRST, SECOND), today=date(2027, 4, 6)))
		self.assertEqual((found[facts.LEVEL], found[facts.DAYS_OVERDUE]), (0, 6))
		self.assertNotIn(facts.LAST_REMINDER, found)
		self.assertNotIn(facts.FIRST_REMINDER_DATE, found)
		self.assertEqual(found[facts.FLAT_SUM_OTHER_ROWS], Decimal(40))
		self.assertEqual(found[facts.FLAT_SUM_CLAIMED], Decimal(0))
		self.assertEqual(found[facts.MODES], "[]")

	def test_what_is_not_known_is_left_out(self):
		found = facts.facts(case(invoice=invoice(schedule=(), due_date=None, recipient="  "), rows=("",)))
		for key in (facts.DAYS_OVERDUE, facts.DUE_DATE, facts.RECIPIENT, facts.BANK_DATE, facts.BANK_AGE):
			self.assertNotIn(key, found)
		self.assertEqual((found[facts.MODES], found[facts.POSSIBLE_PAYMENT_NAMES]), ("[]", "[]"))

	def test_an_instalment_with_reminders_counts_from_the_latest(self):
		found = facts.facts(case(reminders=(SECOND, FIRST, OTHER)))
		self.assertEqual(found[facts.LEVEL], 2)
		self.assertEqual(found[facts.LAST_REMINDER], SECOND.name)
		self.assertEqual(found[facts.DAYS_SINCE_REMINDER], 10)
		self.assertEqual(found[facts.FIRST_REMINDER_DATE], FIRST.posting_date)
		self.assertEqual(
			(found[facts.FLAT_SUM_CLAIMED], found[facts.FLAT_SUM_PAID], found[facts.FLAT_SUM_OTHER_ROWS]),
			(Decimal(40), Decimal(15), Decimal(40)),
		)

	def test_a_reminder_has_its_own_level_and_days_and_knows_a_later_one(self):
		found = facts.facts(case(reminders=(FIRST, SECOND), subject_reminder=FIRST.name))
		self.assertEqual(
			(found[facts.LEVEL], found[facts.LAST_REMINDER], found[facts.DAYS_SINCE_REMINDER]),
			(1, FIRST.name, 24),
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


class DunningTypesTest(TestCase):
	def test_the_types_read_back_from_their_text(self):
		types = {
			"Plain": DunningType(Decimal(0), Decimal(0)),
			"Charged": DunningType(Decimal(40), Decimal("9.12")),
		}
		self.assertEqual(read_types(types_text(types)), types)

	def test_what_does_not_read_is_left_out(self):
		for text in (
			None,
			"not json",
			"[]",
			json.dumps({"A": ["x", "1"]}),
			json.dumps({"A": [1]}),
			json.dumps({"A": ["Infinity", "1"]}),
		):
			with self.subTest(text=text):
				self.assertEqual(read_types(text), {})
		self.assertEqual(
			read_types(json.dumps({"A": [None, "1"], "B": ["1", "2"]})),
			{"B": DunningType(Decimal(1), Decimal(2))},
		)


class CreditsTest(TestCase):
	def test_the_credits_read_back_from_their_text(self):
		credits = [Credit("ACC-PAY-2027-00001", Decimal("18.18"), date(2027, 2, 1))]
		self.assertEqual(read_credits(credits_text(credits)), credits)

	def test_what_does_not_read_is_left_out(self):
		for text in (
			None,
			"not json",
			"{}",
			'[["A", "x", "2027-02-01"]]',
			'[["A", "1"]]',
			'[["A", "1", "soon"]]',
		):
			with self.subTest(text=text):
				self.assertEqual(read_credits(text), [])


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
