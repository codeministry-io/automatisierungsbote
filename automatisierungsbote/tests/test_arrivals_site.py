"""Which files of a sender arrived, as the sender asks for them by hash: a file of its own in a folder, one attached to
a document since, one the documents pack replaced by a copy on a document, but not one of another user, not one a
person deleted, and nothing but the folders. Every file here is invented and lies in folders of its own, outside the
intake and the outgoing folder, so that no trigger of a pack takes it."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import arrivals
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import user

setUpModule, tearDownModule = helpers.site_guard()

FILE = "File"
IN, OUT = "Home/Arrivals In", "Home/Arrivals Out"


def folder(path: str) -> None:
	parent, name = path.rsplit("/", 1)
	if not frappe.db.exists(FILE, path):
		frappe.get_doc({"doctype": FILE, "file_name": name, "is_folder": 1, "folder": parent}).insert(
			ignore_permissions=True
		)


def make_file(owner: str, where: str, content: bytes, **values) -> frappe.Document:
	"""A private File the user `owner` created, as an upload of theirs would."""
	frappe.set_user(owner)
	try:
		return frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": f"{frappe.generate_hash(length=8)}.txt",
				"content": content,
				"is_private": 1,
				"folder": where,
				**values,
			}
		).insert(ignore_permissions=True)
	finally:
		frappe.set_user("Administrator")


def todo() -> str:
	return frappe.get_doc({"doctype": "ToDo", "description": "arrivals test"}).insert(ignore_permissions=True).name


class ArrivalsTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		folder(IN)
		folder(OUT)
		cls.sender, cls.other = user("plain"), user("reviewer")

	def tearDown(self):
		frappe.set_user("Administrator")

	def ask(self, digests, as_user=None):
		frappe.set_user(as_user or self.sender)
		try:
			return arrivals.arrived(digests)
		finally:
			frappe.set_user("Administrator")

	def content(self) -> bytes:
		return f"invented document {frappe.generate_hash(length=12)}".encode()

	def test_a_file_of_the_sender_names_its_folder_and_one_sent_to_both_folders_names_both(self):
		content = self.content()
		inbound = make_file(self.sender, IN, content)
		make_file(self.sender, OUT, content)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [IN, OUT]})

	def test_a_file_attached_to_a_document_since_still_counts(self):
		inbound = make_file(self.sender, IN, self.content())
		frappe.db.set_value(FILE, inbound.name, {"attached_to_doctype": "ToDo", "attached_to_name": todo()})
		self.assertEqual(self.ask(inbound.content_hash), {inbound.content_hash: [IN]})

	def test_a_file_replaced_by_a_copy_on_a_document_still_counts_with_its_first_folder(self):
		inbound = make_file(self.sender, IN, self.content())
		frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": inbound.file_name,
				"file_url": inbound.file_url,
				"is_private": 1,
				"attached_to_doctype": "ToDo",
				"attached_to_name": todo(),
			}
		).insert(ignore_permissions=True)
		frappe.delete_doc(FILE, inbound.name, ignore_permissions=True, force=True)
		self.assertFalse(frappe.db.exists(FILE, inbound.name))
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [IN]})

	def test_a_file_a_person_deleted_without_a_copy_on_a_document_does_not_count(self):
		inbound = make_file(self.sender, IN, self.content())
		frappe.delete_doc(FILE, inbound.name, ignore_permissions=True, force=True)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: []})

	def test_the_file_of_another_user_reads_as_an_unknown_hash(self):
		theirs = make_file(self.other, IN, self.content())
		unknown = "0" * 32
		self.assertEqual(self.ask([theirs.content_hash, unknown]), {theirs.content_hash: [], unknown: []})
		self.assertEqual(self.ask([theirs.content_hash], as_user=self.other), {theirs.content_hash: [IN]})

	def test_a_replaced_file_of_another_user_does_not_count_for_the_sender(self):
		theirs = make_file(self.other, IN, self.content())
		make_file(self.sender, OUT, b"unrelated " + self.content())
		frappe.get_doc(
			{
				"doctype": FILE,
				"file_url": theirs.file_url,
				"is_private": 1,
				"attached_to_doctype": "ToDo",
				"attached_to_name": todo(),
			}
		).insert(ignore_permissions=True)
		frappe.delete_doc(FILE, theirs.name, ignore_permissions=True, force=True)
		self.assertEqual(self.ask([theirs.content_hash]), {theirs.content_hash: []})

	def test_the_answer_names_only_hashes_and_folders(self):
		inbound = make_file(self.sender, IN, self.content())
		answer = self.ask(f"{inbound.content_hash.upper()}, {inbound.content_hash}")
		self.assertEqual(answer, {inbound.content_hash: [IN]})
		self.assertNotIn(inbound.file_name, json.dumps(answer))
		self.assertNotIn(inbound.name, json.dumps(answer))

	def test_a_guest_learns_nothing(self):
		with self.assertRaises(frappe.PermissionError):
			self.ask(["0" * 32], as_user="Guest")

	def test_a_malformed_hash_and_too_many_hashes_are_refused(self):
		for wrong in (["not a hash"], ["0" * 31], "x" * 32, [["0" * 32]]):
			with self.subTest(wrong=wrong), self.assertRaises(frappe.ValidationError):
				self.ask(wrong)
		with self.assertRaises(frappe.FrappeTypeError):
			self.ask(42)
		with self.assertRaises(frappe.ValidationError):
			self.ask([f"{n:032x}" for n in range(arrivals.LIMIT + 1)])
		self.assertEqual(len(self.ask([f"{n:032x}" for n in range(arrivals.LIMIT)])), arrivals.LIMIT)

	def test_an_empty_request_has_an_empty_answer(self):
		self.assertEqual(self.ask([]), {})
		self.assertEqual(self.ask(""), {})

	def test_the_method_is_open_to_any_user_who_is_logged_in_and_reads_with_get(self):
		self.assertIn(arrivals.arrived, frappe.whitelisted)
		self.assertNotIn(arrivals.arrived, frappe.guest_methods)
		self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[arrivals.arrived], ["GET"])
