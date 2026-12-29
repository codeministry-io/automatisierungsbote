"""The checks of the receivables pack, each passing for a sound reminder and failing for its near miss with a reason a
person can act on; a check whose input is missing fails."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.receivables import checks
from automatisierungsbote.packs.receivables.plans import SEND_REMINDER

SOUND = {
	"invoice_state": "open",
	"outstanding": Decimal("119.00"),
	"later_reminder": False,
	"recipient": "ap@example.com",
	"bank_data_fresh": True,
	"bank_data_date": date(2027, 2, 27),
	"possible_payments": "",
	"modes_of_payment": '["Bank Draft"]',
	"collected_modes": ["Example Direct Debit"],
	"customer": "Example Customer",
	"excluded_customers": ["Example Excluded Customer"],
	"customer_disabled": False,
	"customer_type": "Company",
	"charges_claimed": True,
	"level": 2,
	"dunning_type": "Example Dunning",
	"within_automatic_days": True,
}


def run(name: str, preview: dict):
	evaluate = next(function for check, function, _only in checks.CHECKS if check == name)
	return evaluate({}, preview)


class ChecksTest(TestCase):
	def test_a_sound_reminder_passes_every_check(self):
		for name, _evaluate, _only in checks.CHECKS:
			with self.subTest(check=name):
				result = run(name, SOUND)
				self.assertTrue(result.passed, result.reason)
				self.assertEqual(result.check, name)
		self.assertEqual(run(checks.INVOICE_OPEN, SOUND).reason.detail, "119.00")
		self.assertEqual(run(checks.RECIPIENT, SOUND).reason.detail, "ap@example.com")
		self.assertEqual(run(checks.BANK_FRESH, SOUND).reason.detail, "2027-02-27")

	def test_each_near_miss_fails_its_check_with_its_reason(self):
		for name, changes, code, detail in (
			(checks.INVOICE_OPEN, {"invoice_state": "paid"}, "invoice_not_open", "paid"),
			(checks.INVOICE_OPEN, {"outstanding": Decimal(0)}, "invoice_not_open", "open"),
			(checks.LATEST, {"later_reminder": True}, "later_reminder_exists", ""),
			(checks.RECIPIENT, {"recipient": ""}, "recipient_missing", ""),
			(checks.RECIPIENT, {"recipient": "@"}, "recipient_missing", ""),
			(checks.BANK_FRESH, {"bank_data_fresh": False}, "bank_data_stale", "2027-02-27"),
			(checks.BANK_FRESH, {"bank_data_fresh": False, "bank_data_date": None}, "bank_data_stale", "-"),
			(
				checks.NO_PAYMENT,
				{"possible_payments": "ACC-BTN-2027-00003"},
				"unassigned_payment",
				"ACC-BTN-2027-00003",
			),
			(
				checks.NOT_COLLECTED,
				{"modes_of_payment": '["Example Direct Debit", "Bank Draft"]'},
				"collected_by_company",
				"Example Direct Debit",
			),
			(
				checks.NOT_EXCLUDED,
				{"customer": "Example Excluded Customer"},
				"customer_excluded",
				"Example Excluded Customer",
			),
			(checks.ENABLED, {"customer_disabled": True}, "customer_disabled", ""),
			(checks.FIRST_PLAIN, {"level": 1}, "first_reminder_with_charges", "Example Dunning"),
			(checks.CONSUMER, {"customer_type": "Individual"}, "charges_for_consumer", "Example Dunning"),
			(checks.RECENT, {"within_automatic_days": False}, "overdue_too_long", ""),
		):
			with self.subTest(check=name, changes=changes):
				result = run(name, SOUND | changes)
				self.assertFalse(result.passed)
				self.assertEqual((result.reason.code, result.reason.detail), (code, detail))

	def test_a_check_without_its_input_fails(self):
		for name, changes, detail in (
			(checks.INVOICE_OPEN, {"invoice_state": None}, "invoice_state"),
			(checks.INVOICE_OPEN, {"outstanding": 119}, "outstanding"),
			(checks.LATEST, {"later_reminder": None}, "later_reminder"),
			(checks.NO_PAYMENT, {"possible_payments": None}, "possible_payments"),
			(checks.NOT_COLLECTED, {"modes_of_payment": None}, "modes_of_payment"),
			(checks.NOT_COLLECTED, {"modes_of_payment": "not json"}, "modes_of_payment"),
			(checks.NOT_COLLECTED, {"collected_modes": None}, "modes_of_payment"),
			(checks.NOT_EXCLUDED, {"customer": None}, "customer"),
			(checks.NOT_EXCLUDED, {"excluded_customers": None}, "customer"),
			(checks.ENABLED, {"customer_disabled": None}, "customer_disabled"),
			(checks.FIRST_PLAIN, {"charges_claimed": None}, "charges_claimed"),
			(checks.CONSUMER, {"charges_claimed": None}, "charges_claimed"),
		):
			with self.subTest(check=name, changes=changes):
				result = run(name, SOUND | changes)
				self.assertFalse(result.passed)
				self.assertEqual((result.reason.code, result.reason.detail), ("input_missing", detail))

	def test_a_first_reminder_or_a_consumer_without_charges_passes(self):
		plain = SOUND | {"charges_claimed": False}
		self.assertTrue(run(checks.FIRST_PLAIN, plain | {"level": 1}).passed)
		self.assertTrue(run(checks.CONSUMER, plain | {"customer_type": "Individual"}).passed)

	def test_which_checks_only_bar_automation(self):
		declared = {check.name: check for check in checks.declarations()}
		self.assertEqual(
			{name for name, check in declared.items() if check.confirmation_only},
			{
				checks.BANK_FRESH,
				checks.NO_PAYMENT,
				checks.NOT_COLLECTED,
				checks.NOT_EXCLUDED,
				checks.ENABLED,
				checks.CONSUMER,
				checks.RECENT,
			},
		)
		for check in declared.values():
			self.assertEqual(check.actions, (SEND_REMINDER,))
			self.assertEqual(check.title, checks.TITLES[check.name])

	def test_every_reason_has_its_sentence(self):
		sentence = checks.explain("customer_excluded", "Example Excluded Customer")
		self.assertEqual(sentence.values, {"detail": "Example Excluded Customer"})
		self.assertIsNone(checks.explain("unknown", ""))
		self.assertEqual(len(checks.TEXTS), len(checks.TITLES) + len(checks.SENTENCES))
