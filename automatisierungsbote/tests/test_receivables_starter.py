"""The starter rules of the receivables pack: three levels, the first for an instalment and for an invoice without a
payment schedule, each saying only what is a decision (the number of the level Forderungsbote finds due and the least
amount), reading only facts the pack provides and compiling against them, and the first sending on its own only for a
case not overdue for long."""

from unittest import TestCase

from automatisierungsbote.core.registry import build
from automatisierungsbote.core.rules import condition_fact_types
from automatisierungsbote.packs import receivables
from automatisierungsbote.packs.receivables import facts, starter
from automatisierungsbote.records.conditions import ConditionRow, to_conditions

ENOUGH = (facts.OUTSTANDING, "greater than", "4.99")


def level(number: int) -> list[tuple[str, str, str]]:
	return [(facts.NEXT_LEVEL, "equals", str(number)), ENOUGH]


class StarterTest(TestCase):
	def test_the_three_levels(self):
		rules = starter.starter_rules()
		self.assertEqual(
			[(rule.case, rule.trigger, rule.key("ext")) for rule in rules],
			[
				("reminder", facts.ROW_TRIGGER, "receivables.reminder.ext"),
				("invoice_reminder", facts.INVOICE_TRIGGER, "receivables.invoice_reminder.ext"),
				("first_dunning", facts.REMINDER_TRIGGER, "receivables.first_dunning.ext"),
				("second_dunning", facts.REMINDER_TRIGGER, "receivables.second_dunning.ext"),
			],
		)
		self.assertEqual(
			[[(row.fact, row.operator, row.value) for row in rule.conditions] for rule in rules],
			[level(1), level(1), level(2), level(3)],
		)
		self.assertEqual(
			[dict(rule.parameters) for rule in rules],
			[{"max_automatic_days": 60}, {"max_automatic_days": 60}, {}, {}],
		)
		for rule in rules:
			self.assertEqual(rule.action, "receivables.send_reminder")
			for gone in ("dunning_type", "payment_days", "subject", "message", "collected_modes"):
				self.assertNotIn(gone, rule.parameters)
		self.assertEqual(starter.TEXTS, tuple(starter.TITLES.values()))

	def test_every_condition_compiles_against_the_facts_of_its_trigger(self):
		registry = build([receivables])
		for rule in starter.starter_rules():
			with self.subTest(rule=rule.case):
				types = condition_fact_types(registry, rule.trigger, None)
				rows = [
					ConditionRow(row.group, row.fact, row.operator, row.value, None)
					for row in rule.conditions
				]
				self.assertTrue(to_conditions(rows, types))
