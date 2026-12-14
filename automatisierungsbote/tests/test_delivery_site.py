"""The action of the delivery pack on a site: the file of a case sent to a delivery target with the header and secret of
the target, read only when it is sent, without following a redirect; the answer as a note; the short retry while
nothing reached the target; and the refusals before anything is sent. The target is never reached: `requests.post` is
replaced in every test. Every name, address and value is invented."""

import hashlib
from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from automatisierungsbote.packs.delivery import delivery_site, sending
from automatisierungsbote.tests import documents_files as files
from automatisierungsbote.tests import helpers

setUpModule, tearDownModule = helpers.site_guard()

TARGET = "Automation Delivery Target"
HEADER_VALUE = "Token example-secret-0002"
CONTENT = files.pdf(["Example statement"])


class Response:
	def __init__(self, status: int, content: bytes = b""):
		self.status_code, self.content = status, content


class DeliverySiteTest(IntegrationTestCase):
	def setUp(self):
		self.target = frappe.get_doc(
			{
				"doctype": TARGET,
				"title": "Example Archive",
				"base_url": "https://archive.example.com/base",
				"header_name": "Authorization",
				"secret": HEADER_VALUE,
			}
		).insert(ignore_permissions=True)
		self.file = frappe.get_doc(
			{"doctype": "File", "file_name": "statement.pdf", "content": CONTENT, "is_private": 1}
		).insert(ignore_permissions=True)
		self.preview = {
			"action": sending.SEND_FILE,
			"target": self.target.name,
			"file": self.file.name,
			"file_field": "document",
			"path": "api/documents/",
			"fields": [["title", "Statement"]],
			"rule_key": "bank.statements",
			"blockers": [],
		}
		self.slept: list[float] = []
		sleeping = patch.object(delivery_site, "SLEEP", self.slept.append)
		sleeping.start()
		self.addCleanup(sleeping.stop)

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def test_the_file_is_sent_with_the_header_of_the_target_and_the_answer_is_noted(self):
		with patch("requests.post", return_value=Response(201, b'"task-1"')) as post:
			reference = delivery_site.send_file(self.preview)
		self.assertEqual((reference["doctype"], reference["name"]), ("File", self.file.name))
		self.assertIn("201", reference["note"])
		self.assertIn("task-1", reference["note"])
		self.assertNotIn(HEADER_VALUE, reference["note"])
		(url,), sent = post.call_args
		self.assertEqual(url, "https://archive.example.com/base/api/documents/")
		self.assertEqual(sent["headers"]["Authorization"], HEADER_VALUE)
		key = hashlib.sha256(f"bank.statements\n{hashlib.sha256(CONTENT).hexdigest()}".encode()).hexdigest()
		self.assertEqual(sent["headers"]["Idempotency-Key"], key)
		self.assertEqual(sent["data"], [("title", "Statement")])
		self.assertEqual(sent["files"], {"document": ("statement.pdf", CONTENT)})
		self.assertFalse(sent["allow_redirects"])
		self.assertEqual(sent["timeout"], (sending.CONNECT_TIMEOUT, sending.READ_TIMEOUT))
		self.assertTrue(sent["verify"])
		self.assertEqual(self.slept, [])

	def test_a_busy_target_is_tried_again_after_a_pause(self):
		answers = [Response(503), Response(201)]
		with patch("requests.post", side_effect=answers) as post:
			delivery_site.send_file(self.preview)
		self.assertEqual((post.call_count, self.slept), (2, [2]))

	def test_a_timeout_while_the_answer_is_awaited_is_not_tried_again_and_may_have_arrived(self):
		with (
			patch("requests.post", side_effect=requests.exceptions.ReadTimeout("slow")) as post,
			self.assertRaises(delivery_site.Refused) as refused,
		):
			delivery_site.send_file(self.preview)
		self.assertEqual(post.call_count, 1)
		self.assertIn("may have arrived", str(refused.exception))
		self.assertNotIn(HEADER_VALUE, str(refused.exception))

	def test_nothing_is_sent_where_it_could_leave_the_target_or_the_target_is_disabled(self):
		for preview in (self.preview | {"path": "../x"}, self.preview | {"blockers": [{"code": "x"}]}):
			with (
				self.subTest(preview=preview),
				patch("requests.post") as post,
				self.assertRaises(delivery_site.Refused),
			):
				delivery_site.send_file(preview)
			post.assert_not_called()
		self.target.db_set("disabled", 1)
		with patch("requests.post") as post, self.assertRaises(delivery_site.Refused):
			delivery_site.send_file(self.preview)
		post.assert_not_called()

	def test_a_file_the_rule_has_sent_is_not_sent_again(self):
		self.assertFalse(delivery_site.sent_before("bank.statements", self.file.name))
		with (
			patch.object(delivery_site, "sent_before", return_value=True),
			patch("requests.post") as post,
			self.assertRaises(delivery_site.Refused),
		):
			delivery_site.send_file(self.preview)
		post.assert_not_called()

	def test_a_delivery_is_not_taken_back(self):
		with self.assertRaises(delivery_site.Refused):
			delivery_site.undo({"doctype": "File", "name": self.file.name}, "wrong target")
