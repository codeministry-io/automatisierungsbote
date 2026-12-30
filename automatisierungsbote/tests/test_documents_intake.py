"""The intake of the documents pack as values without Frappe: where a file lies in the folders of the intake, which
files are cases, which company a file belongs to, how a bundle is recognised, and the role of each file in it."""

import json
from datetime import datetime, timedelta
from unittest import TestCase

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.packs.documents import einvoice, intake, pages
from automatisierungsbote.tests import documents_files as files

ACME = "Quorvex Handel GmbH"
OTHER = "Zelmar Werke AG"
COMPANIES = (ACME, OTHER)


def values(**changes) -> dict:
	return {
		"is_folder": 0,
		"folder": intake.INTAKE,
		"attached_to_doctype": None,
		"attached_to_name": None,
		**changes,
	}


INVOICE = files.cii()
HYBRID = files.with_files(files.pdf(["Rechnung RE-2026-0042"]), {"factur-x.xml": INVOICE})
PLAIN_PDF = files.pdf(["Rechnung ohne Daten"])
BROKEN_XML = b"<Invoice><broken></Invoice>"
DOCTYPE_XML = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'


class FoldersTest(TestCase):
	def test_the_names_of_the_folders(self):
		self.assertEqual(intake.INTAKE, "Home/Incoming Documents")
		self.assertEqual(intake.CLARIFY, "Home/Incoming Documents/To Clarify")
		self.assertEqual(intake.FOLDERS, (intake.INTAKE, intake.CLARIFY))

	def test_the_folder_of_a_path_and_its_name(self):
		self.assertEqual(intake.parent_of(intake.CLARIFY), intake.INTAKE)
		self.assertEqual(intake.parent_of(intake.INTAKE), "Home")
		self.assertEqual(intake.name_of(intake.CLARIFY), "To Clarify")

	def test_the_titles_have_a_german_row_by_their_english_text(self):
		self.assertEqual({"Incoming Documents", "To Clarify", "Documents"} - set(intake.TEXTS), set())


class PlacementTest(TestCase):
	def place(self, folder):
		return intake.placement(folder, COMPANIES)

	def test_a_file_in_the_folder_itself_is_a_bundle_of_its_own(self):
		self.assertEqual(self.place(intake.INTAKE), intake.Placement(None, None, False))

	def test_a_sub_folder_that_is_no_company_is_a_bundle(self):
		folder = f"{intake.INTAKE}/Upload 2026-12-01 10-00-00 a1b2c3"
		self.assertEqual(self.place(folder), intake.Placement(None, folder, False))

	def test_a_sub_folder_named_like_a_company_is_the_folder_of_the_company(self):
		folder = f"{intake.INTAKE}/{ACME}"
		self.assertEqual(self.place(folder), intake.Placement(ACME, None, False))

	def test_a_sub_folder_of_the_folder_of_a_company_is_a_bundle_of_it(self):
		folder = f"{intake.INTAKE}/{OTHER}/March"
		self.assertEqual(self.place(folder), intake.Placement(OTHER, folder, False))

	def test_the_folder_to_clarify_and_what_is_below_it_is_no_intake(self):
		self.assertEqual(self.place(intake.CLARIFY), intake.Placement(None, None, True))
		self.assertEqual(self.place(f"{intake.CLARIFY}/anything"), intake.Placement(None, None, True))

	def test_a_company_is_not_taken_from_a_name_that_only_starts_like_one(self):
		folder = f"{intake.INTAKE}/{ACME} and more"
		self.assertEqual(self.place(folder), intake.Placement(None, folder, False))

	def test_a_folder_elsewhere_or_none_is_no_placement(self):
		for folder in (
			None,
			"",
			"Home",
			"Home/Attachments",
			f"{intake.INTAKE} copy",
			"Home/Incoming Documentsx/a",
		):
			with self.subTest(folder=folder):
				self.assertIsNone(self.place(folder))


class CandidateTest(TestCase):
	def test_a_file_in_the_folder_is_a_candidate(self):
		self.assertTrue(intake.is_candidate(values()))
		self.assertTrue(intake.is_candidate(values(folder=f"{intake.INTAKE}/{ACME}/March")))

	def test_a_folder_is_not(self):
		self.assertFalse(intake.is_candidate(values(is_folder=1)))

	def test_a_file_attached_to_a_record_is_not(self):
		self.assertFalse(intake.is_candidate(values(attached_to_doctype="Purchase Invoice")))
		self.assertFalse(intake.is_candidate(values(attached_to_name="ACC-PINV-2026-00001")))

	def test_a_file_outside_the_folder_or_to_clarify_is_not(self):
		self.assertFalse(intake.is_candidate(values(folder="Home/Attachments")))
		self.assertFalse(intake.is_candidate(values(folder=intake.CLARIFY)))
		self.assertFalse(intake.is_candidate(values(folder=f"{intake.CLARIFY}/x")))
		self.assertFalse(intake.is_candidate(values(folder=None)))

	def test_empty_attachment_fields_count_as_none(self):
		self.assertTrue(intake.is_candidate(values(attached_to_doctype="", attached_to_name="")))


class CompanyTest(TestCase):
	def choose(self, folder, model_companies):
		return intake.choose_company(intake.placement(folder, COMPANIES), model_companies)

	def test_the_folder_of_a_company_decides(self):
		choice = self.choose(f"{intake.INTAKE}/{OTHER}", (ACME, OTHER))
		self.assertEqual(choice, intake.CompanyChoice(OTHER, ""))

	def test_without_a_folder_of_a_company_the_one_company_with_model_steps_is_it(self):
		self.assertEqual(self.choose(intake.INTAKE, (ACME,)), intake.CompanyChoice(ACME, ""))
		folder = f"{intake.INTAKE}/Upload x"
		self.assertEqual(self.choose(folder, (OTHER,)), intake.CompanyChoice(OTHER, ""))

	def test_where_several_companies_allow_model_steps_the_default_company_of_the_uploader_is_it_if_it_is_one_of_them(
		self,
	):
		def default(folder, name):
			return intake.choose_company(intake.placement(folder, COMPANIES), (ACME, OTHER), name)

		self.assertEqual(default(intake.INTAKE, OTHER), intake.CompanyChoice(OTHER, ""))
		self.assertEqual(default(intake.INTAKE, "Elsewhere GmbH").company, None)
		self.assertEqual(default(intake.INTAKE, None).reason, intake.COMPANY_UNKNOWN)
		self.assertEqual(default(f"{intake.INTAKE}/{ACME}", OTHER), intake.CompanyChoice(ACME, ""))
		single = intake.choose_company(intake.placement(intake.INTAKE, COMPANIES), (ACME,), OTHER)
		self.assertEqual(single, intake.CompanyChoice(ACME, ""))
		none = intake.choose_company(intake.placement(intake.INTAKE, COMPANIES), (), OTHER)
		self.assertEqual(none, intake.CompanyChoice(None, intake.COMPANY_NONE))

	def test_several_companies_with_model_steps_leave_the_company_unknown(self):
		self.assertEqual(
			self.choose(intake.INTAKE, (ACME, OTHER)), intake.CompanyChoice(None, intake.COMPANY_UNKNOWN)
		)

	def test_no_company_with_model_steps_leaves_the_company_unknown_as_well(self):
		self.assertEqual(self.choose(intake.INTAKE, ()), intake.CompanyChoice(None, intake.COMPANY_NONE))

	def test_every_reason_has_a_sentence(self):
		for reason in (intake.COMPANY_UNKNOWN, intake.COMPANY_NONE):
			self.assertIn(intake.REASONS[reason], intake.TEXTS)


class BundleKeyTest(TestCase):
	def test_the_first_file_of_a_bundle_leads(self):
		self.assertTrue(intake.is_lead("b", "b"))
		self.assertFalse(intake.is_lead("b", "a"))

	def test_a_file_without_any_file_to_compare_with_leads(self):
		self.assertTrue(intake.is_lead("b", None))


class UploadTest(TestCase):
	def test_the_folder_of_an_upload_is_named_by_its_time_and_a_token(self):
		name = intake.upload_name(datetime(2026, 12, 1, 9, 5, 7), "a1b2c3")
		self.assertEqual(name, "Upload 2026-12-01 09-05-07 a1b2c3")

	def test_the_path_of_an_upload(self):
		self.assertEqual(intake.upload_path(ACME, "Upload x"), f"{intake.INTAKE}/{ACME}/Upload x")

	def test_a_file_name_is_reduced_to_its_last_part(self):
		self.assertEqual(intake.clean_name("  ../../etc/Rechnung 1.pdf "), "Rechnung 1.pdf")
		self.assertEqual(intake.clean_name("C:\\Users\\x\\Rechnung.PDF"), "Rechnung.PDF")
		self.assertEqual(intake.clean_name("/"), "")
		self.assertEqual(intake.clean_name(None), "")

	def test_which_files_an_upload_takes(self):
		for name in ("a.pdf", "a.PDF", "a.xml", "a.png", "a.JPG", "a.jpeg", "a.webp"):
			with self.subTest(name=name):
				self.assertTrue(intake.upload_allowed(name))
		for name in ("a.exe", "a", "a.pdf.exe", "", ".pdf-x", "a.html"):
			with self.subTest(name=name):
				self.assertFalse(intake.upload_allowed(name))

	def test_an_upload_has_at_most_so_many_files(self):
		self.assertEqual(intake.MAX_FILES, 50)


class ClassifyTest(TestCase):
	def test_a_readable_xml_is_data(self):
		self.assertEqual(intake.classify("re.xml", INVOICE), (intake.DATA, ""))

	def test_an_xml_by_its_content_is_data_whatever_it_is_called(self):
		self.assertEqual(intake.classify("re.txt", INVOICE), (intake.DATA, ""))

	def test_an_xml_that_cannot_be_read_is_unreadable_data_with_the_reason(self):
		self.assertEqual(intake.classify("re.xml", BROKEN_XML), (intake.UNREADABLE_DATA, einvoice.NOT_XML))
		self.assertEqual(intake.classify("re.xml", DOCTYPE_XML), (intake.UNREADABLE_DATA, einvoice.DOCTYPE))
		self.assertEqual(
			intake.classify("re.xml", b"<other/>"), (intake.UNREADABLE_DATA, einvoice.NOT_AN_EINVOICE)
		)
		self.assertEqual(
			intake.classify("re.xml", b"not xml at all"), (intake.UNREADABLE_DATA, einvoice.NOT_XML)
		)

	def test_an_xml_without_content_is_unreadable_data(self):
		self.assertEqual(intake.classify("re.xml", None), (intake.UNREADABLE_DATA, intake.NO_CONTENT))

	def test_a_pdf_with_an_e_invoice_carries_its_data(self):
		self.assertEqual(intake.classify("re.pdf", HYBRID), (intake.EMBEDDED, ""))

	def test_a_pdf_named_like_an_xml_is_still_a_pdf(self):
		self.assertEqual(intake.classify("re.xml", HYBRID), (intake.EMBEDDED, ""))

	def test_a_pdf_without_xml_is_a_document(self):
		self.assertEqual(intake.classify("re.pdf", PLAIN_PDF), (intake.DOCUMENT, ""))

	def test_a_pdf_whose_embedded_xml_cannot_be_read_is_a_document_with_the_reason(self):
		pdf = files.with_files(files.pdf(["x"]), {"factur-x.xml": BROKEN_XML})
		self.assertEqual(intake.classify("re.pdf", pdf), (intake.DOCUMENT, einvoice.NOT_XML))
		other = files.with_files(files.pdf(["x"]), {"factur-x.xml": b"<other/>"})
		self.assertEqual(intake.classify("re.pdf", other), (intake.DOCUMENT, einvoice.NOT_AN_EINVOICE))
		bundle = intake.read_bundle([intake.Entry("F", "re.pdf", pdf)])
		self.assertIsNone(bundle.hold)
		self.assertEqual(bundle.members[0].reason, einvoice.NOT_XML)

	def test_a_damaged_pdf_is_a_document_for_the_readers_to_refuse(self):
		self.assertEqual(intake.classify("re.pdf", b"%PDF-1.4 garbage"), (intake.DOCUMENT, ""))

	def test_an_image_is_a_document(self):
		for name in ("scan.png", "scan.JPG", "scan.jpeg", "scan.webp"):
			with self.subTest(name=name):
				self.assertEqual(intake.classify(name, b"\x89PNG"), (intake.DOCUMENT, ""))

	def test_a_file_that_is_nothing_of_it_is_other(self):
		self.assertEqual(intake.classify("notes.txt", b"hello"), (intake.OTHER, ""))

	def test_a_file_without_content_is_judged_by_its_name(self):
		self.assertEqual(intake.classify("scan.png", None), (intake.DOCUMENT, ""))
		self.assertEqual(intake.classify("re.pdf", None), (intake.DOCUMENT, ""))
		self.assertEqual(intake.classify("notes.txt", None), (intake.OTHER, ""))


class BundleTest(TestCase):
	def read(self, *entries, total=None):
		return intake.read_bundle(
			[intake.Entry(f"FILE-{number}", name, content) for number, (name, content) in enumerate(entries)],
			total,
		)

	def test_a_lone_pdf_is_a_bundle_of_one_document(self):
		bundle = self.read(("re.pdf", PLAIN_PDF))
		self.assertEqual([member.role for member in bundle.members], [intake.DOCUMENT])
		self.assertEqual(bundle.members[0].hash, pages.file_hash(PLAIN_PDF))
		self.assertEqual(bundle.members[0].file, "FILE-0")
		self.assertIsNone(bundle.hold)
		self.assertEqual((bundle.size, bundle.data_files), (1, 0))

	def test_a_pdf_and_its_separate_xml_are_one_bundle_with_data_and_view(self):
		bundle = self.read(("re.pdf", PLAIN_PDF), ("re.xml", INVOICE))
		self.assertEqual([member.role for member in bundle.members], [intake.DOCUMENT, intake.DATA])
		self.assertEqual((bundle.size, bundle.data_files), (2, 1))
		self.assertIsNone(bundle.hold)

	def test_a_hybrid_counts_as_data(self):
		bundle = self.read(("re.pdf", HYBRID))
		self.assertEqual((bundle.size, bundle.data_files), (1, 1))

	def test_an_xml_that_cannot_be_read_holds_the_bundle(self):
		bundle = self.read(("re.pdf", PLAIN_PDF), ("re.xml", BROKEN_XML))
		self.assertEqual(bundle.hold, intake.XML_UNREADABLE)
		self.assertEqual(bundle.members[1].reason, einvoice.NOT_XML)

	def test_more_files_than_were_read_hold_the_bundle(self):
		bundle = self.read(("re.pdf", PLAIN_PDF), total=intake.MAX_FILES + 3)
		self.assertEqual(bundle.hold, intake.BUNDLE_TOO_LARGE)
		self.assertEqual(bundle.size, intake.MAX_FILES + 3)

	def test_an_unreadable_xml_comes_before_the_size_as_the_reason(self):
		bundle = self.read(("re.xml", BROKEN_XML), total=intake.MAX_FILES + 3)
		self.assertEqual(bundle.hold, intake.XML_UNREADABLE)

	def test_a_file_without_content_has_no_hash(self):
		bundle = self.read(("big.pdf", None))
		self.assertEqual(bundle.members[0].hash, "")


class FactsTest(TestCase):
	def facts(self, *entries):
		bundle = intake.read_bundle(
			[intake.Entry(f"FILE-{number}", name, content) for number, (name, content) in enumerate(entries)]
		)
		return intake.facts("re.pdf", bundle)

	def test_the_facts_of_a_bundle(self):
		facts = self.facts(("re.pdf", PLAIN_PDF), ("re.xml", INVOICE))
		self.assertEqual(
			(facts["intake_file_name"], facts["bundle_size"], facts["bundle_data_files"]), ("re.pdf", 2, 1)
		)
		self.assertIsNone(facts["bundle_hold"])
		listed = json.loads(facts["bundle_files"])
		self.assertEqual(
			listed,
			[
				{
					"file": "FILE-0",
					"name": "re.pdf",
					"role": "document",
					"hash": pages.file_hash(PLAIN_PDF),
					"reason": "",
				},
				{
					"file": "FILE-1",
					"name": "re.xml",
					"role": "data",
					"hash": pages.file_hash(INVOICE),
					"reason": "",
				},
			],
		)

	def test_the_entry_of_the_upload_queue_a_file_came_in_is_a_fact_and_is_none_for_a_file_of_the_intake(
		self,
	):
		bundle = intake.read_bundle([intake.Entry("FILE-0", "re.pdf", PLAIN_PDF)])
		self.assertIsNone(intake.facts("re.pdf", bundle)["queue_entry"])
		self.assertEqual(intake.facts("re.pdf", bundle, "a1b2c3")["queue_entry"], "a1b2c3")
		self.assertIn("queue_entry", {fact.key for fact in intake.FACTS})

	def test_the_hold_is_a_fact(self):
		self.assertEqual(self.facts(("re.xml", BROKEN_XML))["bundle_hold"], intake.XML_UNREADABLE)

	def test_every_fact_is_declared_with_its_type_and_the_declared_facts_are_all_given(self):
		facts = self.facts(("re.pdf", PLAIN_PDF))
		self.assertEqual(sorted(facts), sorted(fact.key for fact in intake.FACTS))
		types = {fact.key: fact.type for fact in intake.FACTS}
		self.assertEqual(types["bundle_size"], FactType.NUMBER)
		self.assertEqual(types["bundle_hold"], FactType.CODE)

	def test_the_hold_codes_are_the_choices_of_the_fact(self):
		fact = next(fact for fact in intake.FACTS if fact.key == "bundle_hold")
		self.assertEqual(
			{value for value, _label in fact.choices}, {intake.XML_UNREADABLE, intake.BUNDLE_TOO_LARGE}
		)


class SettleTest(TestCase):
	def test_the_folder_of_an_upload_is_recognised_by_its_name(self):
		made = intake.upload_name(datetime(2026, 12, 1, 9, 5, 7), "a1b2c3")
		self.assertTrue(intake.is_upload_folder(f"{intake.INTAKE}/{made}"))
		self.assertTrue(intake.is_upload_folder(intake.upload_path(ACME, made)))

	def test_a_folder_a_person_names_is_not_one(self):
		for name in (
			"Upload",
			"Upload 2026-12-01 09-05-07",
			"Upload 2026-12-01 09-05-07 zzzzzz",
			"March",
			"my Upload 2026-12-01 09-05-07 a1b2c3",
			"Upload 2026-12-01 09-05-07 a1b2c3 x",
		):
			with self.subTest(name=name):
				self.assertFalse(intake.is_upload_folder(f"{intake.INTAKE}/{name}"))

	def test_only_a_bundle_folder_a_person_made_has_to_settle(self):
		made = f"{intake.INTAKE}/{intake.upload_name(datetime(2026, 12, 1), 'a1b2c3')}"
		hand = f"{intake.INTAKE}/March"
		self.assertTrue(intake.needs_settling(intake.placement(hand, COMPANIES)))
		self.assertFalse(intake.needs_settling(intake.placement(made, COMPANIES)))
		self.assertFalse(intake.needs_settling(intake.placement(intake.INTAKE, COMPANIES)))
		self.assertFalse(intake.needs_settling(intake.placement(f"{intake.INTAKE}/{ACME}", COMPANIES)))

	def test_a_bundle_has_settled_when_no_file_was_added_for_the_settle_time(self):
		now = datetime(2026, 12, 1, 10, 0, 0)
		wait = timedelta(seconds=intake.SETTLE_SECONDS)
		self.assertFalse(intake.settled(now, now))
		self.assertFalse(intake.settled(now - wait + timedelta(seconds=1), now))
		self.assertTrue(intake.settled(now - wait, now))
		self.assertTrue(intake.settled(None, now))

	def test_the_settle_time_is_a_few_minutes_and_less_than_the_sweep_interval(self):
		self.assertEqual(intake.SETTLE_SECONDS, 180)
