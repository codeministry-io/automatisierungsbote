"""The comparison of a shadow decision of the receivables pack with what a person did: a reminder of the level agrees,
an invoice settled without one disagrees, anything else waits."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.results import Agreement
from automatisierungsbote.packs.receivables import comparison
from automatisierungsbote.packs.receivables.facts import Reminder

PREVIEW = {"invoice": "ACC-SINV-2027-00042", "level": 2}
FIRST = Reminder("DUNN-02-27-00001", date(2027, 2, 1), "2027-02-01 09:00:00", 1)
SECOND = Reminder("DUNN-02-27-00007", date(2027, 2, 15), "2027-02-15 09:00:00", 2)
THIRD = Reminder("DUNN-03-27-00002", date(2027, 3, 1), "2027-03-01 09:00:00", 3)


class JudgeTest(TestCase):
	def test_a_reminder_of_the_level_or_higher_agrees(self):
		for found in ((FIRST, SECOND), (FIRST, THIRD, SECOND)):
			with self.subTest(found=found):
				result = comparison.judge(PREVIEW, found, Decimal(119))
				self.assertEqual(
					(result.agreement, result.reason.code, result.compared_with),
					(Agreement.AGREED, "reminded", ("Dunning", SECOND.name)),
				)

	def test_an_invoice_settled_without_a_reminder_of_the_level_disagrees(self):
		result = comparison.judge(PREVIEW, (FIRST,), Decimal(0))
		self.assertEqual(
			(result.agreement, result.reason.code, result.compared_with),
			(Agreement.DISAGREED, "settled_without_reminder", ("Sales Invoice", "ACC-SINV-2027-00042")),
		)

	def test_nothing_done_yet_waits(self):
		for preview in (PREVIEW, {"invoice": None, "level": 2}, {"invoice": "X", "level": None}):
			with self.subTest(preview=preview):
				self.assertEqual(
					comparison.judge(preview, (FIRST,), Decimal(119)).agreement, Agreement.PENDING
				)

	def test_every_reason_has_its_sentence(self):
		for code in comparison.SENTENCES:
			self.assertEqual(comparison.explain(code).text, comparison.SENTENCES[code])
		self.assertIsNone(comparison.explain("unknown"))
