"""What the documents pack puts into the registry, pinned in `documents_registry.json`, and how it declares it: a
change of the pack's public contents changes that file in the same pull request."""

import json
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core.registry import Kind, Registry, build
from automatisierungsbote.packs import PACKS, documents
from automatisierungsbote.packs.documents import chain_site, document_facts, intake, intake_site
from automatisierungsbote.tests.test_accounting_registry import plain

PINNED = Path(__file__).with_name("documents_registry.json")


class Doc(dict):
	"""A document as the site hands it over: its fields by key and by attribute."""

	def __getattr__(self, name):
		return self[name]


def snapshot() -> dict[str, object]:
	registry = build([documents])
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
		documents.register(self.registry)

	def test_the_pack_is_registered_under_its_name_and_title(self):
		self.assertIn(documents, PACKS)
		self.assertEqual((documents.NAME, documents.TITLE), ("documents", "Documents"))
		self.assertEqual({entry.pack for entry in self.registry.entries()}, {"documents"})

	def test_the_names_it_declares(self):
		self.assertEqual(self.registry.names(Kind.TRIGGER), ("documents.file_received",))
		self.assertEqual(self.registry.names(Kind.FACT_PROVIDER), ("documents.document", "documents.intake"))
		self.assertEqual(
			self.registry.names(Kind.PROMPT_TEMPLATE), ("documents.line_accounts", "documents.structure")
		)
		self.assertEqual(
			self.registry.names(Kind.ACTION),
			("documents.attach_to_invoice", "documents.draft_invoice", "documents.file_away"),
		)
		self.assertEqual(self.registry.names(Kind.COMPARER), ("documents.compared",))
		self.assertEqual(len(self.registry.names(Kind.CHECK)), 18)
		self.assertEqual(self.registry.problems(), ())

	def test_every_block_of_the_two_questions_is_declared_for_the_dialog_of_the_model_setup(self):
		declared = set(self.registry.names(Kind.CONTEXT_BLOCK))
		for name in ("documents.structure", "documents.line_accounts"):
			self.assertTrue(set(self.registry.prompt_template(name).blocks) <= declared)
			self.assertEqual(
				list(self.registry.blocks_of(name)), list(self.registry.prompt_template(name).blocks)
			)
		self.assertTrue(self.registry.prompt_template("documents.structure").takes_setup)
		self.assertTrue(self.registry.prompt_template("documents.line_accounts").takes_setup)

	def test_the_structure_is_followed_by_the_account_per_line_and_every_fact_of_the_chain_is_declared_once(
		self,
	):
		then = self.registry.prompt_template("documents.structure").then
		follow = self.registry.prompt_template("documents.line_accounts")
		self.assertEqual(
			(then.template, then.answer_as, then.version), (follow.name, "assignment", follow.version)
		)
		self.assertEqual(len({fact.key for fact in then.facts}), len(then.facts))
		self.assertTrue(set(follow.facts) <= {fact.key for fact in then.facts})
		self.assertFalse({fact.key for fact in then.facts} & {fact.key for fact in self.registry.facts()})

	def test_the_trigger_is_the_insert_of_a_file_with_a_computed_company_and_date(self):
		(trigger,) = self.registry.triggers_for("File", "after_insert")
		self.assertIs(trigger.applies, intake_site.applies)
		self.assertIs(trigger.company_of, intake_site.company_of)
		self.assertIs(trigger.date_of, intake_site.date_of)
		self.assertIs(trigger.missed, intake_site.missed)
		self.assertEqual(self.registry.triggers_for("File", "on_submit"), ())

	def test_the_facts_are_those_of_the_intake_and_of_the_document(self):
		self.assertEqual(
			self.registry.facts("documents.file_received"),
			tuple(sorted((*intake.FACTS, *document_facts.FACTS), key=lambda fact: fact.key)),
		)
		self.assertIs(self.registry.fact_provider("documents.document").provide, chain_site.provide)
		self.assertIs(self.registry.fact_provider("documents.intake").provide, intake_site.provide)

	def test_a_part_is_added_by_a_function_in_the_gathered_declarations(self):
		declared = documents.declarations()
		self.assertEqual(declared[: len(documents.intake_declarations())], documents.intake_declarations())
		self.assertEqual(
			len(declared),
			len(documents.intake_declarations())
			+ len(documents.question_declarations())
			+ len(documents.action_declarations()),
		)

	def test_a_file_is_filtered_by_its_own_fields_before_the_site_is_asked(self):
		folder = Doc(doctype="File", is_folder=1, folder=intake.INTAKE)
		attached = Doc(
			doctype="File",
			is_folder=0,
			folder=intake.INTAKE,
			attached_to_doctype="Purchase Invoice",
			attached_to_name="X",
		)
		elsewhere = Doc(doctype="File", is_folder=0, folder="Home/Attachments")
		for document in (folder, attached, elsewhere):
			with self.subTest(document=document):
				self.assertFalse(intake_site.applies(document))
