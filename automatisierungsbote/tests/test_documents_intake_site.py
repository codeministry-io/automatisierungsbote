"""The intake of documents on a site: the folders of the file manager, the trigger on a File inserted into them with
its computed company and date, a bundle that is one case, a file whose company is not known, the sweep, the clean
decision of a file for which no rule exists, and the upload from the list of Purchase Invoices.

Every file here is invented. No job reaches a queue: the tests replace frappe.enqueue and run the job themselves."""

import json
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import frappe
from frappe.utils import add_to_date, getdate, now_datetime, nowdate

from automatisierungsbote import documents_upload, engine, site_registry
from automatisierungsbote.core.lifecycle import REVIEWER
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import documents
from automatisierungsbote.packs.documents import intake, intake_site
from automatisierungsbote.tests import documents_files as invented
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.test_engine import MARKER, SETTINGS, EngineTestCase

setUpModule, tearDownModule = helpers.site_guard()

FILE = "File"
DECISION = "Automation Decision"
ISOLATION = "intake_test"
OWN = "own company"
INVOICE = invented.cii()
PDF = invented.pdf(["Rechnung RE-2026-0042 Beispiel Handel GmbH"])


def make_file(name: str, folder: str, content: bytes | None = None, **values) -> str:
	"""A File in a folder. Without content it gets a document of its own, so that two files of a test are no copies
	of each other unless the test gives both the same content."""
	return (
		frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": name,
				"content": content
				or invented.pdf(
					[f"Rechnung RE-2026-0042 Beispiel Handel GmbH {frappe.generate_hash(length=8)}"]
				),
				"is_private": 1,
				"folder": folder,
				**values,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


QUEUE = "Attachment Queue"
MADE_ENTRIES: list[tuple[str, str]] = []


def make_entry(
	name: str = "q.pdf", content: bytes | None = None, document_type: str = "Purchase Invoice"
) -> tuple[str, str]:
	"""A file as the framework's upload makes it: a File in the Attachments folder, then an entry of the upload queue
	that attaches it to itself. Its content is its own, since the framework attaches a file to an entry by its URL and
	files of one content share one. Returns the entry and its File."""
	content = content or invented.pdf([f"Rechnung {name} {frappe.generate_hash(length=8)}"])
	file = frappe.get_doc(
		{
			"doctype": FILE,
			"file_name": name,
			"content": content,
			"is_private": 1,
			"folder": "Home/Attachments",
		}
	).insert(ignore_permissions=True)
	entry = frappe.get_doc(
		{"doctype": QUEUE, "document_type": document_type, "source_file": file.file_url}
	).insert()
	MADE_ENTRIES.append((entry.name, file.name))
	return entry.name, file.name


class Upload:
	def __init__(self, filename: str, content: bytes):
		self.filename = filename
		self.stream = SimpleNamespace(
			read=lambda limit=-1, content=content: content[:limit] if limit >= 0 else content
		)


class Files:
	def __init__(self, *uploads: Upload):
		self.uploads = list(uploads)

	def getlist(self, key: str) -> list[Upload]:
		return self.uploads if key == "files" else []


class IntakeTestCase(EngineTestCase):
	"""A company of its own that is the only one with model steps, and the registry of the documents pack."""

	def setUp(self):
		super().setUp()
		frappe.db.savepoint(ISOLATION)
		self.addCleanup(frappe.db.rollback, save_point=ISOLATION)
		self.clear_queue()
		self.use_registry(build([documents]))
		marker = MARKER["value"]
		self.company = helpers.make_company(f"Automatisierungsbote Eingang {marker} GmbH", marker[:5].upper())
		self.other = helpers.make_company(
			f"Automatisierungsbote Zweig {marker} GmbH", marker[:4].upper() + "Z"
		)
		for name in frappe.get_all(SETTINGS, filters={"model_steps_allowed": 1}, pluck="name"):
			self.settings(name, model_steps_allowed=0)
		self.make_settings(self.company, 1)
		intake_site.ensure_folders()

	@staticmethod
	def clear_queue() -> None:
		"""No entry of the upload queue waits for a Purchase Invoice when a test starts: what other tests of the site left
		would be a case of every sweep here."""
		if not frappe.db.table_exists(QUEUE):
			return
		for entry in frappe.get_all(QUEUE, {"document_type": "Purchase Invoice"}, pluck="name"):
			frappe.delete_doc(QUEUE, entry, ignore_permissions=True, force=True)

	def make_settings(self, company: str, model_steps: int) -> None:
		frappe.get_doc(
			{
				"doctype": SETTINGS,
				"company": company,
				"evaluation_enabled": 1,
				"evaluate_from": "2020-01-01",
				"acting_user": helpers.user("acting"),
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(SETTINGS, company, "model_steps_allowed", model_steps)

	def folder(self, path: str) -> str:
		intake_site.ensure_folder(path)
		return path

	def upload_folder(self, company: str | None = None) -> str:
		"""The folder a one-request upload would make, which is never held back to settle."""
		name = intake.upload_name(datetime.now(), frappe.generate_hash(length=6))
		return self.folder(intake.upload_path(company, name) if company else f"{intake.INTAKE}/{name}")

	def settle(self, folder: str, *order: str) -> None:
		"""Makes the files of a folder as old as if nothing had been added for an hour, each a second after the one
		before it in the order given (else the order they have), so that no two share a time."""
		names = list(order) or frappe.get_all(
			FILE, {"folder": folder}, pluck="name", order_by="creation, name"
		)
		start = add_to_date(now_datetime(), hours=-1)
		for number, name in enumerate(names):
			frappe.db.set_value(
				FILE, name, "creation", add_to_date(start, seconds=number), update_modified=False
			)

	def tie(self, folder: str) -> list[str]:
		"""Gives the files of a folder one and the same time and returns their names in the order of the lead:
		by name, as the tie is broken."""
		frappe.db.set_value(
			FILE,
			{"folder": folder},
			"creation",
			add_to_date(now_datetime(), hours=-1),
			update_modified=False,
		)
		return sorted(frappe.get_all(FILE, {"folder": folder}, pluck="name"))

	def document(self, name: str):
		return frappe.get_doc(FILE, name)

	def missed(self, company: str | None = None) -> list[str]:
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), company or self.company)
		return [subject for subject_type, subject, _generation in scheduled if subject_type == FILE]


class FoldersTest(IntakeTestCase):
	def test_the_folders_are_private_folders_of_the_file_manager_below_each_other(self):
		for path in intake.FOLDERS:
			values = frappe.db.get_value(FILE, path, ["is_folder", "is_private", "folder"], as_dict=True)
			self.assertEqual(
				(values.is_folder, values.is_private, values.folder), (1, 1, intake.parent_of(path))
			)

	def test_making_them_again_changes_nothing(self):
		before = frappe.db.count(FILE, {"folder": ["in", [intake.HOME, intake.INTAKE]], "is_folder": 1})
		intake_site.ensure_folders()
		intake_site.ensure_folders()
		self.assertEqual(
			frappe.db.count(FILE, {"folder": ["in", [intake.HOME, intake.INTAKE]], "is_folder": 1}), before
		)

	def test_removing_them_leaves_a_folder_with_a_file_in_it(self):
		make_file("bleibt.pdf", intake.INTAKE)
		intake_site.remove_folders()
		self.assertTrue(frappe.db.exists(FILE, intake.INTAKE))
		self.assertFalse(frappe.db.exists(FILE, intake.CLARIFY))
		intake_site.ensure_folders()

	def test_the_patch_makes_the_folders(self):
		from automatisierungsbote.patches import make_incoming_folders

		frappe.delete_doc(FILE, intake.CLARIFY, ignore_permissions=True, force=True)
		make_incoming_folders.execute()
		self.assertTrue(frappe.db.exists(FILE, intake.CLARIFY))


class TriggerTest(IntakeTestCase):
	def test_a_file_in_the_folder_is_scheduled_for_the_only_company_with_model_steps_on_the_day_it_arrived(
		self,
	):
		with self.scheduled() as scheduled:
			name = make_file("a.pdf", intake.INTAKE)
		self.assertEqual(scheduled, [("File", name, 1)])
		document = self.document(name)
		self.assertEqual(intake_site.company_of(document), self.company)
		self.assertEqual(getdate(intake_site.date_of(document)), getdate(nowdate()))

	def test_a_folder_a_file_attached_to_a_record_and_a_file_elsewhere_are_no_cases(self):
		with self.scheduled() as scheduled:
			self.folder(f"{intake.INTAKE}/Leer")
			make_file("b.pdf", "Home/Attachments")
			make_file("c.pdf", intake.INTAKE, attached_to_doctype="ToDo", attached_to_name="none")
			make_file("d.pdf", intake.CLARIFY)
		self.assertEqual(scheduled, [])

	def test_the_files_of_one_upload_folder_are_one_case_led_by_the_first(self):
		folder = self.upload_folder()
		with self.scheduled() as scheduled:
			first = make_file("1.pdf", folder)
			make_file("2.xml", folder, INVOICE)
			make_file("3.pdf", folder)
		self.assertEqual(scheduled, [("File", first, 1)])
		leads = [
			intake_site.applies(self.document(name))
			for name in frappe.get_all(FILE, {"folder": folder}, pluck="name", order_by="creation, name")
		]
		self.assertEqual(leads, [True, False, False])

	def test_the_folder_of_a_company_decides_the_company_when_several_allow_model_steps(self):
		self.make_settings(self.other, 1)
		folder = self.folder(f"{intake.INTAKE}/{self.other}")
		with self.scheduled() as scheduled:
			name = make_file("e.pdf", folder)
		self.assertEqual(scheduled, [("File", name, 1)])
		self.assertEqual(intake_site.company_of(self.document(name)), self.other)

	def test_a_file_whose_company_is_not_known_moves_to_to_clarify_with_the_reason(self):
		self.make_settings(self.other, 1)
		with self.scheduled() as scheduled:
			name = make_file("f.pdf", intake.INTAKE)
		self.assertEqual(scheduled, [])
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), intake.CLARIFY)
		comments = frappe.get_all(
			"Comment", filters={"reference_doctype": FILE, "reference_name": name}, pluck="content"
		)
		self.assertEqual(len(comments), 1)
		self.assertIn("several companies allow model steps", comments[0])

	def test_a_file_is_moved_too_when_no_company_allows_model_steps(self):
		frappe.db.set_value(SETTINGS, self.company, "model_steps_allowed", 0)
		with self.scheduled() as scheduled:
			name = make_file("g.pdf", intake.INTAKE)
		self.assertEqual(scheduled, [])
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), intake.CLARIFY)

	def test_a_copy_of_a_file_in_the_same_folder_is_no_case_and_says_which_file_it_copies(self):
		with self.scheduled() as scheduled:
			first = make_file("a.pdf", intake.INTAKE, PDF)
			copy = make_file("a.pdf", intake.INTAKE, PDF)
		self.assertEqual(scheduled, [("File", first, 1)])
		self.assertFalse(intake_site.applies(self.document(copy)))
		self.assertEqual(frappe.db.get_value(FILE, copy, "folder"), intake.INTAKE)
		comments = frappe.get_all(
			"Comment", filters={"reference_doctype": FILE, "reference_name": copy}, pluck="content"
		)
		self.assertEqual(len(comments), 1)
		self.assertIn(first, comments[0])

	def test_a_copy_of_a_file_that_has_a_decision_is_no_case_wherever_the_first_lies_now(self):
		with self.scheduled():
			first = make_file("a.pdf", intake.INTAKE, PDF)
		engine.evaluate(FILE, first, 1)
		frappe.db.set_value(FILE, first, "folder", "Home/Attachments", update_modified=False)
		with self.scheduled() as scheduled:
			copy = make_file("a.pdf", intake.INTAKE, PDF)
		self.assertEqual(scheduled, [])
		self.assertFalse(intake_site.applies(self.document(copy)))

	def test_the_first_of_two_copies_stays_a_case_when_it_is_evaluated_again(self):
		with self.scheduled():
			first = make_file("a.pdf", intake.INTAKE, PDF)
			copy = make_file("a.pdf", intake.INTAKE, PDF)
		engine.evaluate(FILE, first, 1)
		self.assertTrue(intake_site.applies(self.document(first)))
		self.assertFalse(intake_site.applies(self.document(copy)))

	def test_files_of_other_content_in_one_folder_are_each_a_case(self):
		with self.scheduled() as scheduled:
			first = make_file("a.pdf", intake.INTAKE)
			second = make_file("b.pdf", intake.INTAKE)
		self.assertEqual(scheduled, [("File", first, 1), ("File", second, 1)])

	def test_a_copy_in_another_folder_of_a_file_without_a_decision_is_a_case(self):
		with self.scheduled() as scheduled:
			first = make_file("a.pdf", intake.INTAKE, PDF)
			other = make_file("a.pdf", self.folder(f"{intake.INTAKE}/{self.company}"), PDF)
		self.assertEqual(scheduled, [("File", first, 1), ("File", other, 1)])

	def test_a_failing_hook_never_fails_the_insert(self):
		with mock.patch.object(intake_site, "_companies", side_effect=RuntimeError("no companies")):
			name = make_file("h.pdf", intake.INTAKE)
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), intake.INTAKE)


class SettleTest(IntakeTestCase):
	"""A bundle in a sub-folder a person made is evaluated only once nothing was added for the settle time; a file in
	the intake or in the folder of a company, and the files of an upload, are evaluated at once."""

	def test_the_files_of_a_sub_folder_made_by_hand_do_not_start_an_evaluation_while_they_arrive(self):
		folder = self.folder(f"{intake.INTAKE}/Hand {MARKER['value']}")
		with self.scheduled() as scheduled:
			first = make_file("1.pdf", folder)
			make_file("2.xml", folder, INVOICE)
		self.assertEqual(scheduled, [])
		self.assertFalse(intake_site.applies(self.document(first)))

	def test_once_nothing_was_added_for_the_settle_time_the_lead_is_a_case_and_the_sweep_takes_it(self):
		folder = self.folder(f"{intake.INTAKE}/Hand {MARKER['value']}")
		with self.scheduled():
			first = make_file("1.pdf", folder)
			second = make_file("2.xml", folder, INVOICE)
		self.settle(folder, first, second)
		self.assertTrue(intake_site.applies(self.document(first)))
		self.assertFalse(intake_site.applies(self.document(second)))
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), self.company)
		self.assertEqual([item for item in scheduled if item[0] == FILE], [("File", first, 1)])

	def test_files_with_one_and_the_same_time_have_the_lowest_name_as_lead_everywhere(self):
		folder = self.folder(f"{intake.INTAKE}/Hand {MARKER['value']}")
		with self.scheduled():
			for number in range(4):
				make_file(
					*((f"{number}.xml", folder, INVOICE) if number % 2 else (f"{number}.pdf", folder, PDF))
				)
		lead, *members = self.tie(folder)
		self.assertTrue(intake_site.applies(self.document(lead)))
		self.assertEqual([intake_site.applies(self.document(name)) for name in members], [False] * 3)
		self.assertEqual(intake_site._first_of(folder), lead)
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), self.company)
			engine._sweep_company(site_registry.registry(), self.company)
		self.assertEqual([item for item in scheduled if item[0] == FILE], [("File", lead, 1)] * 2)
		self.assertEqual(
			json.loads(intake_site.provide(self.document(members[1]))["bundle_files"])[0]["file"], lead
		)

	def test_a_file_added_late_keeps_the_bundle_waiting(self):
		folder = self.folder(f"{intake.INTAKE}/Hand {MARKER['value']}")
		with self.scheduled():
			first = make_file("1.pdf", folder)
		self.settle(folder, first)
		with self.scheduled():
			make_file("2.xml", folder, INVOICE)
		self.assertFalse(intake_site.applies(self.document(first)))

	def test_a_file_in_the_intake_and_the_files_of_an_upload_folder_are_evaluated_at_once(self):
		upload = self.upload_folder()
		with self.scheduled() as scheduled:
			loose = make_file("1.pdf", intake.INTAKE)
			lead = make_file("2.pdf", upload)
			make_file("3.xml", upload, INVOICE)
		self.assertEqual(scheduled, [("File", loose, 1), ("File", lead, 1)])


class SweepTest(IntakeTestCase):
	def test_it_takes_the_files_without_a_decision_of_the_company_and_not_the_others(self):
		with self.scheduled():
			loose = make_file("1.pdf", intake.INTAKE)
			decided = make_file("2.pdf", intake.INTAKE)
			other = make_file("3.pdf", self.folder(f"{intake.INTAKE}/{self.other}"))
			make_file("4.pdf", intake.CLARIFY)
		engine.evaluate(FILE, decided, 1)
		self.assertEqual(self.missed(), [loose])
		self.assertEqual(self.missed(self.other), [])
		self.assertIsNotNone(other)

	def test_it_does_not_take_a_copy_of_a_file_that_has_a_decision(self):
		with self.scheduled():
			first = make_file("1.pdf", intake.INTAKE, PDF)
			make_file("2.pdf", intake.INTAKE, PDF)
		engine.evaluate(FILE, first, 1)
		self.assertEqual(self.missed(), [])

	def test_with_several_companies_each_takes_the_files_of_its_own_folder(self):
		self.make_settings(self.other, 1)
		with self.scheduled():
			mine = make_file("1.pdf", self.folder(f"{intake.INTAKE}/{self.company}"))
			theirs = make_file("2.pdf", self.folder(f"{intake.INTAKE}/{self.other}/March"))
		self.settle(f"{intake.INTAKE}/{self.other}/March", theirs)
		self.assertEqual(self.missed(), [mine])
		self.assertEqual(self.missed(self.other), [theirs])

	def test_a_bundle_is_swept_as_its_lead_alone(self):
		folder = self.folder(f"{intake.INTAKE}/Maerz {MARKER['value']}")
		with self.scheduled():
			first = make_file("1.pdf", folder)
			second = make_file("2.xml", folder, INVOICE)
		self.settle(folder, first, second)
		self.assertEqual(self.missed(), [first])


class EvaluationTest(IntakeTestCase):
	def decisions(self, name: str):
		return frappe.get_all(
			DECISION,
			filters={"subject_type": FILE, "subject": name},
			fields=["company", "generation", "outcome", "reasons", "facts"],
			order_by="generation",
		)

	def test_a_file_without_a_rule_ends_as_a_decision_that_no_rule_matches_and_is_not_asked_again(self):
		folder = self.upload_folder()
		with self.scheduled():
			name = make_file("re.pdf", folder)
			make_file("re.xml", folder, INVOICE)
		engine.evaluate(FILE, name, 1)
		(row,) = self.decisions(name)
		self.assertEqual((row.company, row.generation, row.outcome), (self.company, 1, "None"))
		self.assertEqual([reason["code"] for reason in json.loads(row.reasons)], ["no_rule_matches"])
		facts = json.loads(row.facts)
		self.assertTrue(
			{"bundle_size", "bundle_data_files", "bundle_files", "intake_file_name"} <= set(facts)
		)
		engine.evaluate(FILE, name, 1)
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), self.company)
			engine._sweep_company(site_registry.registry(), self.company)
		self.assertEqual([item for item in scheduled if item[1] == name], [])
		self.assertEqual(len(self.decisions(name)), 1)

	def test_the_decision_names_the_file_by_its_name_and_links_it_only_for_who_may_read_it(self):
		from automatisierungsbote import decisions

		folder = self.upload_folder()
		with self.scheduled():
			name = make_file("rechnung-0815.pdf", folder)
		engine.evaluate(FILE, name, 1)
		(row,) = frappe.get_all(DECISION, filters={"subject_type": FILE, "subject": name}, pluck="name")
		link = decisions.presentation(row)["document"]["link"]
		self.assertEqual((link["name"], link["label"], link["readable"]), (name, "rechnung-0815.pdf", True))
		with helpers.as_user(helpers.user("reviewer")):
			link = decisions.presentation(row)["document"]["link"]
		self.assertEqual((link["name"], link["label"], link["readable"]), (name, None, False))

	def test_an_xml_that_cannot_be_read_is_a_fact_of_the_bundle(self):
		folder = self.upload_folder()
		with self.scheduled():
			name = make_file("re.pdf", folder)
			make_file("re.xml", folder, b"<Invoice><broken></Invoice>")
		facts = intake_site.provide(self.document(name))
		self.assertEqual(facts["bundle_hold"], intake.XML_UNREADABLE)
		self.assertEqual(facts["bundle_size"], 2)

	def test_a_lone_file_has_a_bundle_of_one(self):
		with self.scheduled():
			name = make_file("solo.pdf", intake.INTAKE)
		facts = intake_site.provide(self.document(name))
		self.assertEqual(
			(facts["bundle_size"], facts["bundle_data_files"], facts["bundle_hold"]), (1, 0, None)
		)
		self.assertEqual(facts["intake_file_name"], self.document(name).file_name)


class UploadTest(IntakeTestCase):
	def upload(self, *uploads: Upload, company: str | None = OWN) -> dict:
		company = self.company if company == OWN else company
		with mock.patch.object(frappe, "request", SimpleNamespace(files=Files(*uploads)), create=True):
			return documents_upload.upload_documents(company)

	def test_the_files_of_one_upload_are_one_private_bundle_that_is_one_case(self):
		with self.scheduled() as scheduled:
			result = self.upload(
				Upload("re.pdf", PDF), Upload("re.xml", INVOICE), Upload("../x/anlage.png", b"\x89PNG")
			)
		self.assertTrue(result["folder"].startswith(f"{intake.INTAKE}/{self.company}/Upload "))
		self.assertEqual(sorted(result["files"]), ["anlage.png", "re.pdf", "re.xml"])
		rows = frappe.get_all(
			FILE, {"folder": result["folder"]}, ["name", "file_name", "is_private"], order_by="creation, name"
		)
		self.assertEqual(len(rows), 3)
		self.assertTrue(all(row.is_private for row in rows))
		self.assertEqual(scheduled, [("File", rows[0].name, 1)])
		self.assertEqual(intake_site.company_of(self.document(rows[0].name)), self.company)

	def test_two_uploads_are_two_bundles(self):
		first = self.upload(Upload("a.pdf", PDF))
		second = self.upload(Upload("a.pdf", PDF))
		self.assertNotEqual(first["folder"], second["folder"])

	def test_a_refused_upload_writes_nothing(self):
		before = frappe.db.count(FILE)
		for uploads, company in (
			((), self.company),
			((Upload("a.pdf", PDF), Upload("virus.exe", b"MZ")), self.company),
			((Upload("a.pdf", PDF),), None),
			((Upload("a.pdf", PDF),), "No Such Company"),
			(tuple(Upload(f"{n}.pdf", PDF) for n in range(intake.MAX_FILES + 1)), self.company),
		):
			with self.subTest(files=len(uploads), company=company), self.assertRaises(frappe.ValidationError):
				self.upload(*uploads, company=company)
		self.assertEqual(frappe.db.count(FILE), before)

	def test_a_file_above_the_limit_is_refused(self):
		with (
			mock.patch.object(documents_upload.pages, "MAX_BYTES", 10),
			self.assertRaises(frappe.ValidationError),
		):
			self.upload(Upload("a.pdf", PDF))

	def test_without_the_right_to_make_purchase_invoices_nothing_is_taken(self):
		with (
			mock.patch.object(frappe, "has_permission", side_effect=frappe.PermissionError),
			self.assertRaises(frappe.PermissionError),
		):
			self.upload(Upload("a.pdf", PDF))


class QueueTest(IntakeTestCase):
	"""The waiting entries of Frappe's upload queue for a Purchase Invoice are cases like files in the intake."""

	def setUp(self):
		super().setUp()
		self.addCleanup(self.remove_entries)

	@staticmethod
	def remove_entries() -> None:
		"""An evaluation commits, so the rollback of the test does not take what it made: the entries, their files and the
		decisions about them are removed here, so that no sweep of another test finds them."""
		while MADE_ENTRIES:
			entry, file = MADE_ENTRIES.pop()
			frappe.db.delete(DECISION, {"subject_type": FILE, "subject": file})
			if frappe.db.exists(QUEUE, entry):
				frappe.delete_doc(QUEUE, entry, ignore_permissions=True, force=True)
			if frappe.db.exists(FILE, file):
				frappe.delete_doc(FILE, file, ignore_permissions=True, force=True)

	def test_a_waiting_entry_is_scheduled_like_a_file_in_the_intake_with_the_company_chosen_the_same_way(
		self,
	):
		with self.scheduled() as scheduled:
			entry, file = make_entry()
		self.assertEqual(scheduled, [("File", file, 1)])
		document = self.document(file)
		self.assertEqual(intake_site.queue_entry_of(document), entry)
		self.assertEqual(intake_site.company_of(document), self.company)
		self.assertEqual(getdate(intake_site.date_of(document)), getdate(nowdate()))
		self.assertTrue(intake_site.applies(document))

	def test_an_upload_that_is_no_entry_yet_an_entry_of_another_document_type_and_a_filed_entry_are_no_cases(
		self,
	):
		with self.scheduled() as scheduled:
			loose = make_file("a.pdf", "Home/Attachments")
			_entry, other = make_entry("j.pdf", document_type="Journal Entry")
			filed, filed_file = make_entry("f.pdf")
			frappe.db.set_value(QUEUE, filed, "created_document", "ACC-PINV-1")
		self.assertNotIn(("File", loose, 1), scheduled)
		self.assertNotIn(("File", other, 1), scheduled)
		self.assertFalse(intake_site.applies(self.document(filed_file)))
		self.assertIsNone(intake_site.queue_entry_of(self.document(other)))

	def test_the_sweep_takes_the_waiting_entries_without_a_decision_and_not_the_filed_or_the_decided(self):
		with self.scheduled():
			_waiting, waiting_file = make_entry("1.pdf")
			_decided, decided_file = make_entry("2.pdf")
			filed, _filed_file = make_entry("3.pdf")
			_journal, journal_file = make_entry("4.pdf", document_type="Journal Entry")
			intake_file = make_file("5.pdf", intake.INTAKE)
		frappe.db.set_value(QUEUE, filed, "created_document", "ACC-PINV-1")
		engine.evaluate(FILE, decided_file, 1)
		self.assertEqual(sorted(self.missed()), sorted([waiting_file, intake_file]))
		self.assertNotIn(journal_file, self.missed())

	def test_a_framework_without_the_upload_queue_has_no_queue_scope_and_no_error(self):
		with self.scheduled():
			intake_file = make_file("5.pdf", intake.INTAKE)
		with mock.patch.object(frappe.db, "table_exists", return_value=False):
			self.assertEqual(self.missed(), [intake_file])

	def test_a_file_that_is_attached_to_another_record_is_no_entry(self):
		with self.scheduled() as scheduled:
			make_file("c.pdf", "Home/Attachments", attached_to_doctype="ToDo", attached_to_name="none")
		self.assertEqual(scheduled, [])

	def test_the_facts_of_an_entry_name_it_and_a_file_of_the_intake_has_none(self):
		entry, file = make_entry()
		self.assertEqual(intake_site.provide(self.document(file))["queue_entry"], entry)
		self.assertEqual(intake_site.provide(self.document(file))["bundle_size"], 1)
		with self.scheduled():
			loose = make_file("l.pdf", intake.INTAKE)
		self.assertIsNone(intake_site.provide(self.document(loose))["queue_entry"])

	def test_an_entry_that_is_saved_again_is_handed_to_the_engine_once_it_has_a_file(self):
		with self.scheduled():
			entry, file = make_entry()
		with self.scheduled() as scheduled:
			intake_site.on_entry_saved(frappe.get_doc(QUEUE, entry))
		self.assertEqual(scheduled, [("File", file, 1)])
		with self.scheduled() as scheduled:
			frappe.db.set_value(QUEUE, entry, "created_document", "ACC-PINV-1")
			intake_site.on_entry_saved(frappe.get_doc(QUEUE, entry))
			intake_site.on_entry_saved(
				SimpleNamespace(document_type="Journal Entry", created_document=None, name=entry)
			)
			intake_site.on_entry_saved(
				SimpleNamespace(document_type="Purchase Invoice", created_document=None, name="none")
			)
		self.assertEqual(scheduled, [])

	def test_a_failing_hook_never_fails_the_save_of_an_entry(self):
		with self.scheduled():
			entry, _file = make_entry()
		with mock.patch.object(engine, "on_document_event", side_effect=RuntimeError):
			intake_site.on_entry_saved(frappe.get_doc(QUEUE, entry))

	def test_a_document_held_for_a_person_says_so_at_the_entry_and_nothing_else_does(self):
		entry, file = make_entry()
		held = SimpleNamespace(
			subject_type=FILE,
			subject=file,
			facts=json.dumps(
				{
					"document_route": "hold",
					"hold_reason": "readings_disagree",
					"document_record": json.dumps(
						{"reason": {"code": "readings_disagree", "detail": "text vs pages: document.number"}}
					),
				}
			),
		)
		intake_site.note_on_entry(held)
		comments = frappe.get_all(
			"Comment", {"reference_doctype": QUEUE, "reference_name": entry}, pluck="content"
		)
		self.assertEqual(len(comments), 1)
		self.assertIn(
			frappe._("The readings contradict each other in a core field")
			+ ": text vs pages: document.number",
			comments[0],
		)
		booked = SimpleNamespace(
			subject_type=FILE, subject=file, facts=json.dumps({"document_route": "book"})
		)
		intake_site.note_on_entry(booked)
		with self.scheduled():
			loose = make_file("l.pdf", intake.INTAKE)
		intake_site.note_on_entry(SimpleNamespace(subject_type=FILE, subject=loose, facts=held.facts))
		intake_site.note_on_entry(SimpleNamespace(subject_type="ToDo", subject="x", facts="{}"))
		intake_site.note_on_entry(SimpleNamespace(subject_type=FILE, subject=file, facts="not json"))
		self.assertEqual(frappe.db.count("Comment", {"reference_doctype": QUEUE, "reference_name": entry}), 1)

	def test_the_form_of_the_review_is_filled_from_what_the_rules_read_and_only_where_they_read_the_file(
		self,
	):
		entry, file = make_entry()
		self.assertEqual(documents_upload.queue_prefill(entry), {})
		self.assertEqual(documents_upload.queue_prefill(None), {})
		self.assertEqual(documents_upload.queue_prefill("no-such-entry"), {})
		engine.evaluate(FILE, file, 1)
		(name,) = frappe.get_all(DECISION, {"subject_type": FILE, "subject": file}, pluck="name")
		self.assertEqual(documents_upload.queue_prefill(entry), {})
		read = {"supplier": "SUP-0001", "document_number": "RE-1", "document_date": "2026-03-02"}
		frappe.db.set_value(DECISION, name, "facts", json.dumps(read))
		self.assertEqual(
			documents_upload.queue_prefill(entry),
			{"supplier": "SUP-0001", "bill_no": "RE-1", "bill_date": "2026-03-02"},
		)
		frappe.db.set_value(
			DECISION, name, "facts", json.dumps({"supplier": None, "document_number": "RE-2"})
		)
		self.assertEqual(documents_upload.queue_prefill(entry), {"bill_no": "RE-2"})
		frappe.db.set_value(DECISION, name, "facts", "not json")
		self.assertEqual(documents_upload.queue_prefill(entry), {})
		frappe.db.set_value(DECISION, name, "facts", json.dumps(read))
		with mock.patch.object(
			frappe, "has_permission", side_effect=lambda doctype, *a, **k: doctype == QUEUE
		):
			self.assertEqual(documents_upload.queue_prefill(entry), {})
		frappe.db.set_value(QUEUE, entry, "created_document", "ACC-PINV-1")
		self.assertEqual(documents_upload.queue_prefill(entry), {})

	def test_the_form_of_the_review_is_filled_only_from_a_decision_the_user_may_read(self):
		clerk = "automatisierungsbote-clerk-of-one@example.com"
		helpers.make_user(clerk, ["Accounts User", REVIEWER])
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": clerk,
				"allow": "Company",
				"for_value": self.company,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
		entry, file = make_entry()
		unread, _unread_file = make_entry("r.pdf")
		engine.evaluate(FILE, file, 1)
		(name,) = frappe.get_all(DECISION, {"subject_type": FILE, "subject": file}, pluck="name")
		read = {"supplier": "SUP-0001", "document_number": "RE-1", "document_date": "2026-03-02"}
		frappe.db.set_value(DECISION, name, {"facts": json.dumps(read), "company": self.company})
		filled = {"supplier": "SUP-0001", "bill_no": "RE-1", "bill_date": "2026-03-02"}
		with helpers.as_user(clerk):
			self.assertEqual(documents_upload.queue_prefill(entry), filled)
		frappe.db.set_value(DECISION, name, "company", self.other)
		with helpers.as_user(clerk):
			self.assertEqual(documents_upload.queue_prefill(entry), documents_upload.queue_prefill(unread))
			self.assertEqual(documents_upload.queue_prefill(entry), {})
		self.assertEqual(documents_upload.queue_prefill(entry), filled)

	def test_where_several_companies_allow_model_steps_the_entry_waits_and_says_why_once(self):
		self.make_settings(self.other, 1)
		with self.scheduled() as scheduled:
			entry, file = make_entry()
		self.assertEqual(scheduled, [])
		self.assertIsNone(intake_site.company_of(self.document(file)))
		reason = intake.QUEUE_COMPANY_UNKNOWN
		self.assertEqual(
			frappe.get_all("Comment", {"reference_doctype": QUEUE, "reference_name": entry}, pluck="content"),
			[reason],
		)
		frappe.get_doc(QUEUE, entry).save()
		self.assertEqual(frappe.db.count("Comment", {"reference_doctype": QUEUE, "reference_name": entry}), 1)
		self.assertFalse(frappe.db.get_value(QUEUE, entry, "created_document"))
		self.assertEqual(frappe.get_all(DECISION, {"subject_type": FILE, "subject": file}), [])

	def test_where_no_company_allows_model_steps_the_entry_waits_without_a_comment(self):
		self.settings(self.company, model_steps_allowed=0)
		with self.scheduled() as scheduled:
			entry, _file = make_entry()
		self.assertEqual(scheduled, [])
		self.assertEqual(frappe.db.count("Comment", {"reference_doctype": QUEUE, "reference_name": entry}), 0)

	def test_a_person_can_delete_an_entry_the_rules_have_read_which_is_the_only_way_to_dismiss_one(self):
		entry, file = make_entry()
		engine.evaluate(FILE, file, 1)
		self.assertTrue(frappe.get_all(DECISION, {"subject_type": FILE, "subject": file}))
		frappe.delete_doc(QUEUE, entry)
		self.assertFalse(frappe.db.exists(QUEUE, entry))
		self.assertFalse(frappe.db.exists(FILE, file))
		self.assertTrue(frappe.get_all(DECISION, {"subject_type": FILE, "subject": file}))

	def test_after_a_person_deletes_an_entry_the_rules_read_nothing_breaks_and_the_decision_says_so(self):
		entry, file = make_entry()
		engine.evaluate(FILE, file, 1)
		(name,) = frappe.get_all(DECISION, {"subject_type": FILE, "subject": file}, pluck="name")
		frappe.delete_doc(QUEUE, entry)
		said = frappe.get_all(
			"Comment", {"reference_doctype": DECISION, "reference_name": name}, pluck="content"
		)
		self.assertTrue(
			any("The uploaded file was deleted on" in text and "by" in text for text in said), said
		)
		registry = site_registry.registry()
		with self.scheduled() as scheduled:
			engine._sweep_company(registry, self.company)
		self.assertEqual([item for item in scheduled if item[1] == file], [])
		self.assertEqual(engine._recheck_company(registry, self.company), (0, 0))
		row = SimpleNamespace(subject_type=FILE, subject=file, name=name, rule=None, company=self.company)
		self.assertFalse(engine._compare(registry, row))
		with self.assertRaises(frappe.ValidationError) as refused:
			engine.reevaluate(FILE, file)
		self.assertIn("does not exist", str(refused.exception))
		self.assertEqual(len(frappe.get_all(DECISION, {"subject_type": FILE, "subject": file})), 1)


class StartCompanyTest(IntakeTestCase):
	"""Where several companies allow model steps, a document starts in the company of its folder, else in the default
	company of the person who uploaded it."""

	def setUp(self):
		super().setUp()
		self.make_settings(self.other, 1)
		self.addCleanup(self.remove_entries)

	remove_entries = staticmethod(QueueTest.remove_entries)

	def default(self, company):
		return mock.patch.object(intake_site, "default_company", return_value=company)

	def test_a_file_in_the_intake_starts_in_the_default_company_of_its_uploader(self):
		with self.default(self.other):
			with self.scheduled():
				name = make_file("a.pdf", intake.INTAKE)
			self.assertEqual(intake_site.company_of(self.document(name)), self.other)
		with self.default(self.company):
			self.assertEqual(intake_site.company_of(self.document(name)), self.company)

	def test_the_folder_of_a_company_decides_before_the_default_company_does(self):
		folder = self.folder(f"{intake.INTAKE}/{self.company}")
		with self.default(self.other), self.scheduled():
			name = make_file("a.pdf", folder)
		self.assertEqual(intake_site.company_of(self.document(name)), self.company)

	def test_a_file_whose_uploader_has_no_default_among_the_companies_moves_to_to_clarify_with_the_reason(
		self,
	):
		with self.default("Elsewhere GmbH"), self.scheduled():
			name = make_file("a.pdf", intake.INTAKE)
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), intake.CLARIFY)
		comments = frappe.get_all(
			"Comment", {"reference_doctype": FILE, "reference_name": name}, pluck="content"
		)
		self.assertTrue(any("default company of the person" in text for text in comments))

	def test_an_entry_of_the_upload_queue_starts_in_the_default_company_of_the_person_who_uploaded_it(self):
		with self.default(self.other):
			with self.scheduled() as scheduled:
				_entry, file = make_entry()
			self.assertEqual(scheduled, [("File", file, 1)])
			self.assertEqual(intake_site.company_of(self.document(file)), self.other)

	def test_an_entry_whose_uploader_has_no_default_among_the_companies_waits_and_says_why(self):
		with self.default(None), self.scheduled() as scheduled:
			entry, _file = make_entry()
		self.assertEqual(scheduled, [])
		said = frappe.get_all(
			"Comment", {"reference_doctype": QUEUE, "reference_name": entry}, pluck="content"
		)
		self.assertEqual(said, [intake.QUEUE_COMPANY_UNKNOWN])

	def test_the_default_company_is_the_one_erpnext_puts_into_a_new_document_of_the_uploader(self):
		import erpnext

		with self.scheduled():
			name = make_file("a.pdf", intake.INTAKE)
		document = self.document(name)
		self.assertEqual(intake_site.default_company(document), erpnext.get_default_company(document.owner))

	def test_the_sweep_of_each_company_takes_the_files_that_start_in_it_and_not_the_others(self):
		with self.default(self.other):
			with self.scheduled():
				mine = make_file("1.pdf", intake.INTAKE)
				_entry, queued = make_entry()
			self.assertEqual(sorted(self.missed(self.other)), sorted([mine, queued]))
			self.assertEqual(self.missed(self.company), [])
		with self.default(self.company):
			self.assertEqual(sorted(self.missed(self.company)), sorted([mine, queued]))
			self.assertEqual(self.missed(self.other), [])
