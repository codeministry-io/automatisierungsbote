"""A document that is booked and sent, on a site: one File in the intake and one in the folder of the outgoing documents.
Each is the case of one trigger only, neither counts as a copy of the other, in whichever order or at the same moment
they arrive, and deleting or changing one leaves the content of the other, although Frappe keeps equal content once.
Every value is invented."""

import frappe

from automatisierungsbote import engine
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.delivery import delivery_site, outgoing
from automatisierungsbote.packs.documents import intake, intake_site
from automatisierungsbote.tests import documents_files as files
from automatisierungsbote.tests.helpers import COMPANY, site_guard
from automatisierungsbote.tests.test_documents_intake_site import make_file
from automatisierungsbote.tests.test_engine import EngineTestCase

setUpModule, tearDownModule = site_guard()

FILE = "File"
BOOKED, SENT = ("documents.file_received",), ("delivery.file_placed",)


class OutgoingSiteTest(EngineTestCase):
	def setUp(self):
		super().setUp()
		self.registry = build(PACKS)
		self.use_registry(self.registry)
		intake_site.ensure_folders()
		delivery_site.ensure_folder()
		self.content = files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])

	def place(self, folder: str, content: bytes | None = None) -> str:
		with self.scheduled():
			return make_file("receipt.pdf", folder, content or self.content)

	def triggers(self, name: str) -> tuple[str, ...]:
		"""The triggers whose rules the engine would ask about a File, whatever their mode."""
		document = frappe.get_doc(FILE, name)
		found = engine._applying(self.registry, document, ("after_insert",), check=None)
		return tuple(trigger.name for trigger in found)

	def test_each_of_the_two_files_is_the_case_of_one_trigger_in_either_order(self):
		for first, second in ((intake.INTAKE, outgoing.FOLDER), (outgoing.FOLDER, intake.INTAKE)):
			with self.subTest(first=first):
				content = files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])
				names = {folder: self.place(folder, content) for folder in (first, second)}
				self.assertEqual(self.triggers(names[intake.INTAKE]), BOOKED)
				self.assertEqual(self.triggers(names[outgoing.FOLDER]), SENT)

	def test_at_the_same_moment_and_with_a_decision_about_the_one_to_send_the_other_is_still_booked(self):
		sent = self.place(outgoing.FOLDER)
		engine.evaluate(FILE, sent, 1)
		booked = self.place(intake.INTAKE)
		moment = frappe.db.get_value(FILE, sent, "creation")
		frappe.db.set_value(FILE, booked, "creation", moment, update_modified=False)
		document = frappe.get_doc(FILE, booked)
		self.assertIsNone(intake_site.copy_of(document))
		self.assertEqual((self.triggers(booked), self.triggers(sent)), (BOOKED, SENT))

	def test_a_real_copy_in_the_intake_is_still_one(self):
		first = self.place(intake.INTAKE)
		self.place(outgoing.FOLDER)
		again = self.place(intake.INTAKE)
		self.assertEqual(intake_site.copy_of(frappe.get_doc(FILE, again)), first)
		self.assertEqual(self.triggers(again), ())

	def test_deleting_or_changing_one_leaves_the_content_of_the_other(self):
		for gone, kept in ((intake.INTAKE, outgoing.FOLDER), (outgoing.FOLDER, intake.INTAKE)):
			with self.subTest(gone=gone):
				content = files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])
				names = {folder: self.place(folder, content) for folder in (gone, kept)}
				frappe.db.set_value(FILE, names[gone], "folder", "Home/Attachments")
				self.assertEqual(delivery_site._content(frappe.get_doc(FILE, names[kept])), content)
				frappe.delete_doc(FILE, names[gone], ignore_permissions=True, force=True)
				self.assertEqual(delivery_site._content(frappe.get_doc(FILE, names[kept])), content)

	def test_the_facts_and_the_company_of_a_file_to_deliver(self):
		name = self.place(outgoing.FOLDER)
		document = frappe.get_doc(FILE, name)
		found = delivery_site.provide_file(document)
		self.assertEqual((found["delivery_file"], found["delivery_kind"]), (name, "pdf"))
		self.assertEqual(len(found["delivery_digest"]), 64)
		intake_site.ensure_folder(f"{outgoing.FOLDER}/{COMPANY}")
		below = frappe.get_doc(FILE, self.place(f"{outgoing.FOLDER}/{COMPANY}"))
		self.assertEqual(delivery_site.company_of(below), COMPANY)

	def test_the_sweep_finds_the_files_of_the_folder_and_no_others(self):
		sent, booked = self.place(outgoing.FOLDER), self.place(intake.INTAKE)
		table = frappe.qb.DocType(FILE)
		found = delivery_site.missed(COMPANY, "2000-01-01").select(table.name).run(pluck=True)
		self.assertIn(sent, found)
		self.assertNotIn(booked, found)

	def test_the_folder_is_made_once_and_goes_only_when_it_is_empty(self):
		delivery_site.ensure_folder()
		self.assertEqual(frappe.db.count(FILE, {"name": outgoing.FOLDER}), 1)
		self.place(outgoing.FOLDER)
		delivery_site.remove_folder()
		self.assertTrue(frappe.db.exists(FILE, outgoing.FOLDER))
