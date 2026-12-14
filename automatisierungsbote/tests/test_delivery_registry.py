"""What the delivery pack puts into the registry, pinned in `delivery_registry.json`: a change of the pack's public
contents changes that file in the same pull request."""

import json
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import PACKS, delivery
from automatisierungsbote.tests.test_accounting_registry import plain

PINNED = Path(__file__).with_name("delivery_registry.json")


def snapshot() -> dict[str, object]:
	registry = build([delivery])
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
		self.assertIn(delivery, PACKS)
		pinned = json.loads(PINNED.read_text(encoding="utf-8"))
		self.assertEqual(json.loads(json.dumps(snapshot())), pinned)
