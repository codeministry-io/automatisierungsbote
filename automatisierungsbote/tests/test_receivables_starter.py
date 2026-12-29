"""The starter rules of the receivables pack: three levels, the first for an instalment and for an invoice without a
payment schedule, each reading only facts the pack provides and compiling against them, never for a trivial amount,
and the first sending on its own only for a case not overdue for long."""

from unittest import TestCase

from automatisierungsbote.core.registry import build
from automatisierungsbote.core.rules import condition_fact_types
from automatisierungsbote.packs import receivables
from automatisierungsbote.packs.receivables import facts, starter
from automatisierungsbote.records.conditions import ConditionRow, to_conditions

OPEN = (facts.STATE, "equals", "open")
ENOUGH = (facts.OUTSTANDING, "greater than", "4.99")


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
		first = [OPEN, ENOUGH, (facts.LEVEL, "equals", "0"), (facts.DAYS_OVERDUE, "greater than", "4")]
		self.assertEqual(
			[[(row.fact, row.operator, row.value) for row in rule.conditions] for rule in rules],
			[
				first,
				first,
				[
					OPEN,
					ENOUGH,
					(facts.LEVEL, "equals", "1"),
					(facts.DAYS_SINCE_REMINDER, "greater than", "13"),
				],
				[
					OPEN,
					ENOUGH,
					(facts.LEVEL, "equals", "2"),
					(facts.DAYS_SINCE_REMINDER, "greater than", "13"),
				],
			],
		)
		self.assertEqual(
			[dict(rule.parameters) for rule in rules],
			[
				{"payment_days": 14, "attach_invoice": True, "max_automatic_days": 60},
				{"payment_days": 14, "attach_invoice": True, "max_automatic_days": 60},
				{"payment_days": 14, "attach_invoice": True},
				{"payment_days": 14, "attach_invoice": True},
			],
		)
		for rule in rules:
			self.assertNotIn("dunning_type", rule.parameters)
			self.assertEqual(rule.action, "receivables.send_reminder")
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
