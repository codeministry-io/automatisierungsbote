"""The record of a document as a JSON attachment, and the facts of a consensus for conditions."""

import copy
import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.registry import Fact
from automatisierungsbote.packs.documents import consensus as c
from automatisierungsbote.packs.documents import facts, record
from automatisierungsbote.tests.test_documents_consensus import document, settle_pair

BUNDLE = [{"file": "file-1", "name": "invoice.pdf", "role": "document", "hash": "abc", "reason": ""}]


class RecordTest(TestCase):
	def test_a_record_holds_what_was_settled_and_where_it_came_from(self):
		page = document(buyer__vat_id="DE111111111")
		xml = document()
		xml["_meta"] = {"syntax": "CII"}
		result = settle_pair(page, copy.deepcopy(page), einvoice=xml)
		made = record.build(result, BUNDLE)
		self.assertEqual(made["format"], record.FORMAT)
		self.assertEqual((made["state"], made["settled"], made["lines_settled"]), ("settled", True, True))
		self.assertEqual(made["data_source"], "einvoice")
		self.assertIn("document.number", made["einvoice_fields"])
		self.assertEqual([r["label"] for r in made["readings"]], ["text", "pages"])
		self.assertEqual(made["observations"][0]["code"], "page_differs_from_xml")
		self.assertEqual(made["bundle_files"], BUNDLE)
		self.assertEqual(made["document"]["document"]["number"], "RE-2026-0042")
		self.assertIsNone(made["reason"])

	def test_a_record_without_lines_holds_the_reason_and_the_rate_lines(self):
		result = settle_pair(document(("60.00", "40.00")), document(("70.00", "30.00")))
		made = record.build(result)
		self.assertEqual(made["state"], "settled_without_lines")
		self.assertEqual(made["reason"]["code"], "lines_disagree")
		self.assertEqual(
			made["rate_lines"], [{"category": "standard", "rate": "19", "net": "100.00", "tax": "19.00"}]
		)
		self.assertEqual(made["document"]["lines"], [])
		self.assertEqual(made["bundle_files"], [])

	def test_a_held_document_has_no_document_and_names_the_further_ones(self):
		one = document()
		one["documents"] = {"count": "1", "further": [{"kind": "invoice", "number": "RE-2"}]}
		made = record.build(settle_pair(one, copy.deepcopy(one)))
		self.assertEqual((made["state"], made["settled"]), ("held", False))
		self.assertIsNone(made["document"])
		self.assertEqual(made["further_documents"], 1)
		self.assertEqual(made["further"][0]["number"], "RE-2")

	def test_an_unusable_reading_is_named_with_its_codes_and_never_with_its_values(self):
		wrong = document()
		wrong["totals"]["total_gross"] = "121.00"
		text = record.dump(record.build(settle_pair(pages=wrong)))
		self.assertIn("net_plus_vat_differs_from_gross", text)
		self.assertNotIn("121.00", text)

	def test_a_record_is_canonical_json_that_reads_back(self):
		made = record.build(settle_pair())
		text = record.dump(made)
		self.assertEqual(json.loads(text), json.loads(json.dumps(made)))
		self.assertEqual(text, record.dump(record.build(settle_pair())))
		self.assertEqual(record.load(text), made)
		self.assertEqual(record.load(text.encode("utf-8")), made)
		self.assertNotIn('": ', text)

	def test_a_text_that_is_no_record_is_refused(self):
		for text in ("[]", '{"format": 99}', "{}"):
			with self.subTest(text=text), self.assertRaises(ValueError):
				record.load(text)

	def test_write_hands_the_name_and_the_bytes_to_the_store(self):
		stored = []

		def store(name, content):
			stored.append((name, content))
			return "stored"

		result = settle_pair()
		self.assertEqual(record.write(result, store, BUNDLE), "stored")
		name, content = stored[0]
		self.assertEqual(name, record.FILE_NAME)
		self.assertEqual(record.load(content)["bundle_files"], BUNDLE)


class FactsTest(TestCase):
	def test_the_facts_are_declared_with_their_types(self):
		self.assertTrue(all(isinstance(each, Fact) for each in facts.FACTS))
		keys = [each.key for each in facts.FACTS]
		self.assertEqual(len(keys), len(set(keys)))
		self.assertEqual(set(facts.facts(settle_pair())) - set(keys), set())

	def test_every_state_and_reason_is_a_choice(self):
		by_key = {each.key: dict(each.choices) for each in facts.FACTS}
		self.assertEqual(set(by_key["reading_state"]), {state.value for state in c.State})
		self.assertEqual(set(by_key["reading_reason"]), set(c.REASONS))

	def test_a_settled_document_gives_its_values(self):
		found = facts.facts(settle_pair())
		self.assertEqual(found["reading_settled"], True)
		self.assertEqual(found["lines_settled"], True)
		self.assertEqual(found["reading_state"], "settled")
		self.assertIsNone(found["reading_reason"])
		self.assertEqual(found["document_type"], "invoice")
		self.assertEqual(found["document_number"], "RE-2026-0042")
		self.assertEqual(found["document_date"], date(2026, 3, 2))
		self.assertEqual(found["document_currency"], "EUR")
		self.assertEqual(found["total_gross"], Decimal("119.00"))
		self.assertEqual(found["total_net"], Decimal("100.00"))
		self.assertEqual(found["total_vat"], Decimal("19.00"))
		self.assertEqual(found["seller_name"], "Example Supplier GmbH")
		self.assertEqual(found["seller_vat_id"], "DE123456789")
		self.assertIsNone(found["seller_tax_number"])
		self.assertEqual(found["addressee_kind"], "company")
		self.assertEqual(found["further_documents"], Decimal(0))
		self.assertEqual(found["einvoice_present"], False)
		self.assertEqual(found["observation_count"], Decimal(0))

	def test_a_document_without_its_lines_is_settled_but_its_lines_are_not(self):
		found = facts.facts(settle_pair(document(("60.00", "40.00")), document(("70.00", "30.00"))))
		self.assertEqual((found["reading_settled"], found["lines_settled"]), (True, False))
		self.assertEqual(
			(found["reading_state"], found["reading_reason"]), ("settled_without_lines", "lines_disagree")
		)
		self.assertEqual(found["total_gross"], Decimal("119.00"))

	def test_a_record_is_known_by_its_name_also_where_the_site_added_to_it(self):
		for name in (record.FILE_NAME, "document-recorda1b2c3.json"):
			self.assertTrue(record.is_record(name), name)
		for name in (None, "", "rechnung.pdf", "document-record.pdf", "my-document-record.json"):
			self.assertFalse(record.is_record(name), name)

	def test_the_file_that_was_read_is_the_first_document_of_the_bundle(self):
		entries = [{"file": "x", "role": "einvoice"}, {"file": "a", "role": "document"}]
		entries.append({"file": "b", "role": "embedded_data"})
		for listed, file in (
			(entries, "a"),
			(entries[2:], "b"),
			(entries[:1], None),
			([], None),
			(None, None),
		):
			with self.subTest(listed=listed):
				self.assertEqual(record.read_file({"bundle_files": listed}), file)

	def test_a_document_that_is_not_settled_gives_no_values(self):
		found = facts.facts(settle_pair(pages=document(document__number="RE-9")))
		self.assertEqual((found["reading_settled"], found["lines_settled"]), (False, False))
		self.assertEqual(found["reading_reason"], "readings_disagree")
		self.assertNotIn("document_number", found)

	def test_the_count_of_further_documents_and_of_observations(self):
		one = document()
		one["documents"] = {"count": "2", "further": []}
		self.assertEqual(facts.facts(settle_pair(one, copy.deepcopy(one)))["further_documents"], Decimal(2))
		xml = document()
		page = document(buyer__vat_id="DE111111111")
		found = facts.facts(settle_pair(page, copy.deepcopy(page), einvoice=xml))
		self.assertEqual((found["einvoice_present"], found["observation_count"]), (True, Decimal(2)))

	def test_what_the_document_does_not_give_is_none_and_a_bad_date_is_no_date(self):
		value = document()
		value["document"]["issue_date"] = "2026-02-30"
		result = c.Consensus(c.State.SETTLED, c.structure_of(c.facts_of(value)))
		found = facts.facts(result)
		self.assertIsNone(found["document_date"])
		blank = facts.facts(c.Consensus(c.State.SETTLED, c.structure_of({})))
		self.assertIsNone(blank["document_date"])
		self.assertIsNone(blank["total_gross"])
		self.assertIsNone(blank["document_number"])
