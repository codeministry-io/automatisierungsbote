"""What the receivables pack puts into the registry, pinned in `receivables_registry.json`, and how it declares it: a
change of the pack's public contents changes that file in the same pull request."""

import json
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core.registry import Kind, Registry, build
from automatisierungsbote.packs import PACKS, receivables
from automatisierungsbote.packs.receivables import checks, facts, plans, site
from automatisierungsbote.tests.test_accounting_registry import plain

PINNED = Path(__file__).with_name("receivables_registry.json")


def snapshot() -> dict[str, object]:
	registry = build([receivables])
	return {
		"entries": [
			{
				"kind": entry.kind.value,
				"name": entry.name,
				"pack": entry.pack,
				"declaration": plain(entry.declaration),
			}
			for entry in registry.entries()
		]
	}


class PinnedRegistryTest(TestCase):
	def test_the_registry_of_the_pack_is_the_pinned_one(self):
		pinned = json.loads(PINNED.read_text(encoding="utf-8"))
		current = json.loads(json.dumps(snapshot()))
		self.assertEqual(
			[(entry["kind"], entry["name"]) for entry in current["entries"]],
			[(entry["kind"], entry["name"]) for entry in pinned["entries"]],
		)
		for found, expected in zip(current["entries"], pinned["entries"], strict=True):
			with self.subTest(kind=found["kind"], name=found["name"]):
				self.assertEqual(found, expected)


class DeclarationsTest(TestCase):
	def setUp(self):
		self.registry = Registry()
		receivables.register(self.registry)

	def test_the_pack_is_registered_under_its_name_and_title(self):
		self.assertIn(receivables, PACKS)
		self.assertEqual((receivables.NAME, receivables.TITLE), ("receivables", "Receivables"))
		self.assertEqual({entry.pack for entry in self.registry.entries()}, {"receivables"})

	def test_the_names_it_declares(self):
		self.assertEqual(
			self.registry.names(Kind.TRIGGER),
			(facts.ROW_TRIGGER, facts.INVOICE_TRIGGER, facts.REMINDER_TRIGGER),
		)
		self.assertEqual(self.registry.names(Kind.FACT_PROVIDER), (facts.PROVIDER,))
		self.assertEqual(self.registry.names(Kind.ACTION), (plans.SEND_REMINDER,))
		self.assertEqual(self.registry.names(Kind.CHECK), tuple(sorted(name for name, *_ in checks.CHECKS)))
		self.assertEqual(
			self.registry.names(Kind.COMPARER),
			(receivables.ROW_COMPARER, receivables.INVOICE_COMPARER, receivables.REMINDER_COMPARER),
		)
		self.assertEqual(self.registry.problems(), ())

	def test_every_trigger_becomes_a_case_as_time_passes(self):
		row = self.registry.trigger(facts.ROW_TRIGGER)
		invoice = self.registry.trigger(facts.INVOICE_TRIGGER)
		reminder = self.registry.trigger(facts.REMINDER_TRIGGER)
		self.assertEqual(
			(row.document_type, row.missed, row.due, row.company_of, row.date_of),
			("Payment Schedule", site.missed_rows, site.due_rows, site.company_of_row, site.date_of_row),
		)
		self.assertEqual(
			(invoice.document_type, invoice.missed, invoice.due),
			("Sales Invoice", site.missed_invoices, site.due_invoices),
		)
		self.assertEqual(
			(reminder.document_type, reminder.missed, reminder.due),
			("Dunning", site.missed_reminders, site.due_reminders),
		)
		self.assertEqual((row.pending, row.pending_fields), (facts.row_waits, facts.ROW_WAITING_FIELDS))
		self.assertEqual(
			(invoice.pending, invoice.pending_fields), (facts.invoice_waits, facts.INVOICE_WAITING_FIELDS)
		)
		self.assertEqual(
			(reminder.pending, reminder.pending_fields), (facts.reminder_waits, facts.REMINDER_WAITING_FIELDS)
		)
		for trigger in (row, invoice, reminder):
			self.assertEqual((trigger.event, trigger.describe), ("on_submit", plans.describe_case))

	def test_the_action_sends_a_reminder_and_is_compared(self):
		action = self.registry.action(plans.SEND_REMINDER)
		self.assertEqual((action.build, action.execute, action.undo), (plans.build, site.execute, site.undo))
		self.assertTrue(action.compared)
		self.assertFalse(action.fallback)
		self.assertIsNone(action.draft)
		self.assertEqual(action.parameters, plans.PARAMETERS)
