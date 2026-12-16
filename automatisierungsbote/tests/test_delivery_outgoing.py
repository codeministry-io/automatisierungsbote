"""The trigger on a file in the folder of the outgoing documents, without Frappe: which files are a case, that none of
them is a case of the intake and none of the intake is one here, the company a folder names, and the facts. Every value
is invented."""

import hashlib
from datetime import date, datetime
from unittest import TestCase

from automatisierungsbote.core.registry import Kind, build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.delivery import delivery_site, outgoing
from automatisierungsbote.packs.documents import intake

COMPANIES = ("Example GmbH", "Other GmbH")
PDF = b"%PDF-1.7\nsynthetic"


def file(folder: str | None = outgoing.FOLDER, **changes) -> dict:
	return {"name": "FILE-1", "folder": folder, "is_folder": 0, "attached_to_doctype": None, **changes}


class TriggerTest(TestCase):
	def test_the_pack_declares_it_on_the_insert_of_a_file(self):
		registry = build(PACKS)
		trigger = registry.get(Kind.TRIGGER, "delivery.file_placed").declaration
		self.assertEqual((trigger.document_type, trigger.event), ("File", "after_insert"))
		self.assertIs(trigger.applies, delivery_site.applies)
		self.assertIs(trigger.company_of, delivery_site.company_of)
		self.assertIs(trigger.date_of, delivery_site.date_of)
		self.assertIs(trigger.missed, delivery_site.missed)
		self.assertEqual(
			{fact.key for fact in registry.facts("delivery.file_placed")},
			{fact.key for fact in outgoing.FACTS},
		)

	def test_a_file_in_the_folder_or_below_it_is_a_case(self):
		for folder in (outgoing.FOLDER, f"{outgoing.FOLDER}/Example GmbH"):
			with self.subTest(folder=folder):
				self.assertTrue(outgoing.applies(file(folder)))

	def test_a_folder_an_attached_file_and_a_file_elsewhere_are_none(self):
		for values in (
			file(is_folder=1),
			file(attached_to_doctype="Purchase Invoice"),
			file(attached_to_name="PINV-0001"),
			file("Home"),
			file(f"{outgoing.FOLDER} 2"),
			file(outgoing.CLARIFY),
			file(f"{outgoing.CLARIFY}/Example GmbH"),
			file(None),
		):
			with self.subTest(values=values):
				self.assertFalse(outgoing.applies(values))

	def test_no_file_is_a_case_of_the_intake_and_of_the_delivery(self):
		"""Two rules that match the same document only propose, so a file must never be a case of both."""
		inside = (*intake.FOLDERS, f"{intake.INTAKE}/Example GmbH", f"{intake.INTAKE}/Upload 1")
		outside = (
			outgoing.FOLDER,
			f"{outgoing.FOLDER}/Example GmbH",
			f"{outgoing.FOLDER}/{intake.INTAKE_NAME}",
		)
		for folder in (*inside, *outside, "Home", "Home/Attachments"):
			with self.subTest(folder=folder):
				self.assertFalse(intake.is_candidate(file(folder)) and outgoing.applies(file(folder)))
		self.assertTrue(intake.is_candidate(file(intake.INTAKE)))
		for folder in outside:
			with self.subTest(folder=folder):
				self.assertFalse(intake.is_candidate(file(folder)))


class CompanyTest(TestCase):
	def test_the_first_folder_below_names_the_company(self):
		for folder, company in (
			(f"{outgoing.FOLDER}/Example GmbH", "Example GmbH"),
			(f"{outgoing.FOLDER}/Other GmbH/2030", "Other GmbH"),
			(outgoing.FOLDER, None),
			(f"{outgoing.FOLDER}/Unknown", None),
			("Home", None),
			(None, None),
		):
			with self.subTest(folder=folder):
				self.assertEqual(outgoing.company_in(folder, COMPANIES), company)


class FactsTest(TestCase):
	def test_the_file_its_company_its_day_its_kind_and_the_digest_of_its_content(self):
		values = {"name": "FILE-1", "file_name": "receipt.pdf", "creation": datetime(2030, 1, 2, 9, 0)}
		self.assertEqual(
			outgoing.facts(values, company="Example GmbH", content=PDF),
			{
				"delivery_file": "FILE-1",
				"delivery_file_name": "receipt.pdf",
				"delivery_company": "Example GmbH",
				"delivery_date": date(2030, 1, 2),
				"delivery_file_kind": "pdf",
				"delivery_file_digest": hashlib.sha256(PDF).hexdigest(),
			},
		)

	def test_what_is_empty_or_cannot_be_read_is_unknown(self):
		found = outgoing.facts({"name": "FILE-1"}, company=None, content=None)
		self.assertEqual(found, {"delivery_file": "FILE-1"})
		self.assertEqual(outgoing.facts({}, company="Example GmbH", content=PDF), {})
