"""The facts of a document on a site, and the reads of the chain that need a file: the company and the day, the file
that is read with its text and its pages, the e-invoice of a bundle, and the bytes of a file only for a user who may
read it. Every file here is invented."""

import json
import os
from types import SimpleNamespace
from unittest import mock

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from automatisierungsbote import documents_rules, documents_upload, engine, flow_adapter
from automatisierungsbote.packs.documents import chain_site, intake, schema, structure_templates
from automatisierungsbote.tests import documents_data, helpers
from automatisierungsbote.tests import documents_files as invented
from automatisierungsbote.tests.helpers import as_user, make_flow_model, user
from automatisierungsbote.tests.test_documents_intake_site import (
	FILE,
	Files,
	IntakeTestCase,
	Upload,
	make_entry,
	make_file,
)

setUpModule, tearDownModule = helpers.site_guard()

TEXT = "Rechnung RE-2026-0042 Beispiel Handel GmbH ueber 119,00 EUR"


class ChainSiteTest(IntakeTestCase):
	def folder_of_the_company(self) -> str:
		return self.folder(f"{intake.INTAKE}/{self.company}")

	def test_the_facts_of_a_document_in_the_folder_of_its_company(self):
		name = make_file("rechnung.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		found = chain_site.provide(frappe.get_doc(FILE, name))
		self.assertEqual(found["document_company"], self.company)
		self.assertEqual((found["document_file"], found["document_text"]), (name, TEXT))
		self.assertEqual((found["page_total"], found["page_count"]), (1, 1))
		self.assertIn(self.company, found["company_master_data"])
		self.assertEqual(found["document_received"], frappe.get_doc(FILE, name).creation.date())

	def test_the_group_the_model_is_told_of_is_the_group_of_the_company_and_not_every_company_of_the_site(
		self,
	):
		"""The other companies of a site may be strangers to each other, as the clients of a bookkeeper are: only the
		companies under the same parent company are the group, and a company without one has none."""
		from automatisierungsbote.tests.test_engine import MARKER

		marker = MARKER["value"]
		parent = helpers.make_company(f"Gruppe {marker} Holding GmbH", marker[:3].upper() + "H")
		sister = helpers.make_company(f"Schwester {marker} GmbH", marker[:3].upper() + "S")
		frappe.db.set_value("Company", parent, "is_group", 1)
		for name in (self.company, sister):
			frappe.db.set_value("Company", name, "parent_company", parent)
		told = chain_site.master_data(self.company)
		self.assertEqual(sorted(entity.name for entity in told.group), sorted([parent, sister]))
		self.assertEqual(chain_site.master_data(self.other).group, ())
		self.assertIn(self.other, [entity.name for entity in told.others])
		self.assertFalse({self.company, parent, sister} & {entity.name for entity in told.others})

	def test_the_further_names_of_the_settings_are_master_data_and_a_fact(self):
		self.assertEqual(chain_site.master_data(self.company).company.further_names, ())
		names = ("Erika Beispielfrau", "Erika Beispielfrau Beratung")
		frappe.db.set_value("Automation Company Settings", self.company, "printed_names", "\n".join(names))
		self.assertEqual(chain_site.master_data(self.company).company.further_names, names)
		name = make_file("rechnung.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		found = chain_site.provide(frappe.get_doc(FILE, name))
		self.assertEqual(found["company_printed_names"], "\n".join(names))
		self.assertIn("Further name on documents: Erika Beispielfrau\n", found["company_master_data"])

	def test_whether_the_company_cross_checks_its_einvoices_comes_from_its_settings(self):
		name = make_file("rechnung.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		self.assertIs(chain_site.provide(frappe.get_doc(FILE, name))["cross_check_einvoices"], False)
		frappe.db.set_value("Automation Company Settings", self.company, "cross_check_einvoices", 1)
		self.assertIs(chain_site.provide(frappe.get_doc(FILE, name))["cross_check_einvoices"], True)

	def test_a_bundle_of_an_xml_alone_has_no_file_to_read(self):
		name = make_file("rechnung.xml", self.folder_of_the_company(), invented.cii())
		found = chain_site.provide(frappe.get_doc(FILE, name))
		self.assertEqual(
			(found["document_file"], found["document_text"], found["page_count"]), (None, None, None)
		)

	def test_the_e_invoice_of_a_bundle_is_the_structure_of_its_first_file_that_carries_one(self):
		name = make_file("rechnung.xml", self.folder_of_the_company(), invented.cii())
		listed = json.dumps(
			[{"file": name, "name": "rechnung.xml", "role": intake.DATA, "hash": "x", "reason": ""}]
		)
		found = chain_site.SiteReads().einvoice(listed)
		self.assertTrue(found["document"]["number"])
		plain = make_file("plain.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		listed = json.dumps(
			[{"file": plain, "name": "plain.pdf", "role": intake.DOCUMENT, "hash": "x", "reason": ""}]
		)
		self.assertIsNone(chain_site.SiteReads().einvoice(listed))
		self.assertIsNone(chain_site.SiteReads().einvoice("not json"))
		self.assertIsNone(chain_site.SiteReads().einvoice("{}"))

	def test_the_default_expense_account_of_the_company_is_read_and_none_where_it_has_none(self):
		reads = chain_site.SiteReads()
		frappe.db.set_value("Company", self.company, "default_expense_account", "")
		self.assertIsNone(reads.default_expense_account(self.company))
		frappe.db.set_value("Company", self.company, "default_expense_account", "4900 - Other expenses - EX")
		self.assertEqual(reads.default_expense_account(self.company), "4900 - Other expenses - EX")

	def test_the_bytes_of_a_file_are_read_only_for_a_user_who_may_read_it(self):
		name = make_file("rechnung.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		self.assertTrue(chain_site.file_bytes(name).startswith(b"%PDF"))
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			chain_site.file_bytes(name)


class EngineReadsTheIntake:
	"""The engine acts as the acting user of the company. A file of the intake is private and belongs to whoever put it
	there, usually a bookkeeper, so the acting user reads it because it is a case of the company it acts for, and
	reads nothing else through this path that it could not read anyway. Run by two test classes of their own, without
	and with the property Protect Attached Files of Purchase Invoice, so that Frappe sets up each and rolls back what
	each made."""

	protected = False

	def setUp(self):
		super().setUp()
		if self.protected:
			make_property_setter(
				"Purchase Invoice", None, "protect_attached_files", 1, "Check", for_doctype=True
			)
			frappe.clear_cache(doctype="Purchase Invoice")
			self.addCleanup(self.unprotect)

	@staticmethod
	def unprotect() -> None:
		frappe.db.delete(
			"Property Setter", {"doc_type": "Purchase Invoice", "property": "protect_attached_files"}
		)
		frappe.clear_cache(doctype="Purchase Invoice")

	def upload(self, *uploads: Upload) -> list[str]:
		with (
			as_user(user("accounts_user")),
			mock.patch.object(frappe, "request", SimpleNamespace(files=Files(*uploads)), create=True),
		):
			result = documents_upload.upload_documents(self.company)
		return frappe.get_all(FILE, {"folder": result["folder"]}, pluck="name", order_by="creation, name")

	def test_the_acting_user_reads_a_file_another_person_uploaded(self):
		lead, member = self.upload(Upload("re.pdf", invented.pdf([TEXT])), Upload("re.xml", invented.cii()))
		self.assertEqual(frappe.db.get_value(FILE, lead, "owner"), user("accounts_user"))
		with as_user(user("acting")):
			self.assertTrue(chain_site.file_bytes(lead).startswith(b"%PDF"))
			self.assertTrue(chain_site.file_bytes(member))
			found = chain_site.provide(frappe.get_doc(FILE, lead))
		self.assertEqual((found["document_file"], found["document_text"]), (lead, TEXT))

	def test_the_acting_user_reads_a_file_another_person_dropped_in_the_folder_of_the_company(self):
		with as_user(user("accounts_user")):
			name = make_file(
				"rechnung.pdf", self.folder(f"{intake.INTAKE}/{self.company}"), invented.pdf([TEXT])
			)
		with as_user(user("acting")):
			self.assertEqual(chain_site.provide(frappe.get_doc(FILE, name))["document_text"], TEXT)

	def test_the_acting_user_reads_the_file_of_a_waiting_entry_of_the_upload_queue(self):
		with as_user(user("accounts_user")):
			_entry, file = make_entry()
			_other_entry, other = make_entry("j.pdf", document_type="Journal Entry")
		with as_user(user("acting")):
			self.assertTrue(chain_site.file_bytes(file).startswith(b"%PDF"))
			with self.assertRaises(frappe.PermissionError):
				chain_site.file_bytes(other)

	def test_nothing_else_is_read_through_this_path(self):
		with as_user(user("accounts_user")):
			elsewhere = make_file("privat.pdf", "Home", invented.pdf([TEXT]))
			clarify = make_file("unklar.pdf", intake.CLARIFY, invented.pdf([TEXT]))
		for name in (elsewhere, clarify):
			with as_user(user("acting")), self.assertRaises(frappe.PermissionError):
				chain_site.file_bytes(name)
		(lead,) = self.upload(Upload("re.pdf", invented.pdf([TEXT])))
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			chain_site.file_bytes(lead)
		self.settings(self.company, acting_user=user("engine"))
		with as_user(user("acting")), self.assertRaises(frappe.PermissionError):
			chain_site.file_bytes(lead)


class EngineReadsTheIntakeTest(EngineReadsTheIntake, IntakeTestCase):
	"""The engine reads the intake of a site that lets the files of submitted documents be changed."""


class EngineReadsTheIntakeProtectedTest(EngineReadsTheIntake, IntakeTestCase):
	protected = True


class Gateway:
	"""Stands in for the models: reads the structure of a document from the record it is given and cannot be reached
	for any other question; keeps the requests."""

	def __init__(self, reading: dict):
		self.answer = json.dumps(reading)
		self.requests: list[dict] = []

	def __call__(self, kwargs):
		self.requests.append(dict(kwargs))
		if kwargs["max_tokens"] == structure_templates.MAX_TOKENS:
			return flow_adapter.Completion(self.answer)
		raise ConnectionError("the gateway cannot be reached")


class RoutedDocumentTest(IntakeTestCase):
	"""A document read in the company it starts in and addressed to another company is decided there, with the same
	models, from the readings of the first company: the structure is not asked again."""

	def setUp(self):
		super().setUp()
		os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
		if not frappe.db.exists("DocType", flow_adapter.FLOW_MODEL):
			self.skipTest("this Frappe has no Flow module")
		model = make_flow_model()
		self.make_settings(self.other, 1)
		for company in (self.company, self.other):
			frappe.db.set_value("Automation Company Settings", company, "model", model)
			with as_user(user("manager")):
				for key in documents_rules.load_starter_rules(company)["loaded"]:
					frappe.get_doc("Automation Rule", {"rule_key": key, "docstatus": 0}).submit()
		frappe.db.set_value("Company", self.other, "tax_id", "DE999999999")
		self.gateway = Gateway(schema.complete(documents_data.reading()))
		for patcher in (
			mock.patch.object(flow_adapter, "completion", side_effect=self.gateway),
			mock.patch.object(flow_adapter, "_vision_accepted", return_value=True),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def test_the_reading_of_the_first_company_decides_the_document_in_the_company_it_is_addressed_to(self):
		with as_user(user("accounts_user")), self.scheduled():
			name = make_file(
				"rechnung.pdf", self.folder(f"{intake.INTAKE}/{self.company}"), invented.pdf([TEXT])
			)
		record = engine.evaluate("File", name)
		decision = frappe.get_doc("Automation Decision", record)
		self.assertEqual(decision.company, self.other)
		structure = [r for r in self.gateway.requests if r["max_tokens"] == structure_templates.MAX_TOKENS]
		self.assertEqual(len(structure), 2)
		call = json.loads(decision.canonical_json)["model_call"]
		self.assertTrue(all(reading.get("reused") for reading in call["readings"]))
		self.assertEqual(json.loads(decision.facts)["routed_from"], self.company)
		self.assertIn("model_provider_waiting", [reason["code"] for reason in json.loads(decision.reasons)])


def png() -> bytes:
	"""A photo of a receipt: an image file without any text layer."""
	import io

	from PIL import Image

	buffer = io.BytesIO()
	Image.new("RGB", (600, 800), "white").save(buffer, "PNG")
	return buffer.getvalue()


class ImagesAloneTest(IntakeTestCase):
	"""A scan or a photo has no text layer: it is read twice from its page images, and the record says so."""

	def setUp(self):
		super().setUp()
		os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
		if not frappe.db.exists("DocType", flow_adapter.FLOW_MODEL):
			self.skipTest("this Frappe has no Flow module")
		frappe.db.set_value("Automation Company Settings", self.company, "model", make_flow_model())
		with as_user(user("manager")):
			for key in documents_rules.load_starter_rules(self.company)["loaded"]:
				frappe.get_doc("Automation Rule", {"rule_key": key, "docstatus": 0}).submit()
		self.gateway = Gateway(schema.complete(documents_data.reading()))
		for patcher in (
			mock.patch.object(flow_adapter, "completion", side_effect=self.gateway),
			mock.patch.object(flow_adapter, "_vision_accepted", return_value=True),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def test_a_scan_and_a_photo_are_read_twice_from_their_page_images(self):
		folder = self.folder(f"{intake.INTAKE}/{self.company}")
		for file_name, content in (("scan.pdf", invented.pdf([""])), ("photo.png", png())):
			with self.subTest(file=file_name):
				self.gateway.requests.clear()
				with as_user(user("accounts_user")), self.scheduled():
					name = make_file(file_name, folder, content)
				decision = frappe.get_doc("Automation Decision", engine.evaluate("File", name))
				facts = json.loads(decision.facts)
				self.assertIsNone(facts["document_text"])
				structure = [
					r for r in self.gateway.requests if r["max_tokens"] == structure_templates.MAX_TOKENS
				]
				self.assertEqual(len(structure), 2)
				self.assertNotEqual(structure[0]["messages"], structure[1]["messages"])
				call = json.loads(decision.canonical_json)["model_call"]
				self.assertEqual([item["reading"] for item in call["readings"]], ["pages", "pages_again"])
				record = json.loads(facts["document_record"])
				self.assertEqual((record["state"], record["data_source"]), ("settled", "page_images"))

	def scan(self, reading: dict) -> dict:
		"""The facts of the decision about a scan whose two readings of the page images give `reading`."""
		self.gateway.answer = json.dumps(schema.complete(reading))
		with as_user(user("accounts_user")), self.scheduled():
			name = make_file("scan.pdf", self.folder(f"{intake.INTAKE}/{self.company}"), invented.pdf([""]))
		decision = frappe.get_doc("Automation Decision", engine.evaluate("File", name))
		return json.loads(decision.facts)

	def test_a_scanned_till_receipt_without_a_recipient_or_a_number_goes_on_to_be_booked(self):
		receipt = documents_data.reading(kind="receipt", number="")
		receipt["buyer"] = {"name": "", "vat_id": ""}
		receipt["addressee"] = {"kind": "not_printed", "name_as_printed": ""}
		facts = self.scan(receipt)
		record = json.loads(facts["document_record"])
		self.assertEqual(
			(record["data_source"], record["document"]["document"]["number"]), ("page_images", "")
		)
		self.assertEqual((facts["document_route"], facts["hold_reason"]), ("book", None))

	def test_a_scanned_notice_that_asks_for_a_payment_is_held_for_a_person(self):
		facts = self.scan(documents_data.reading(kind="other"))
		self.assertEqual((facts["document_route"], facts["hold_reason"]), ("hold", "no_invoice_asks_payment"))


class StarterRulesSiteTest(IntakeTestCase):
	def test_the_starter_rules_load_as_drafts_in_the_mode_shadow_and_a_second_load_changes_nothing(self):
		from automatisierungsbote import documents_rules
		from automatisierungsbote.core.lifecycle import Mode
		from automatisierungsbote.records.values import MODES

		with as_user(user("manager")):
			first = documents_rules.load_starter_rules(self.company)
			second = documents_rules.load_starter_rules(self.company)
		self.assertEqual(len(first["loaded"]), 5)
		self.assertEqual((second["loaded"], len(second["unchanged"])), ([], 5))
		rule = frappe.get_doc("Automation Rule", {"rule_key": first["loaded"][0]})
		self.assertEqual(
			(rule.mode, rule.prompt_template, rule.answer_as, rule.action),
			(MODES[Mode.SHADOW], "documents.structure", "reading", "documents.draft_invoice"),
		)
		self.assertEqual(rule.company, self.company)

	def test_a_person_who_is_no_manager_loads_nothing(self):
		from automatisierungsbote import documents_rules

		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			documents_rules.load_starter_rules(self.company)
