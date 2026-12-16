"""The action of the delivery pack on a site: the file of a case sent to a delivery target with the header and secret of
the target, read only when it is sent, without following a redirect; the answer as a note; the short retry while
nothing reached the target; and the refusals before anything is sent. The target is never reached: `requests.post` is
replaced in every test. The same for a mail: sent once per address and source, with a mark that outlives a crash, a
second worker and the target itself; the mail server is never reached either. Every name, address and value is invented."""

import hashlib
import smtplib
from types import SimpleNamespace
from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from automatisierungsbote import deliveries
from automatisierungsbote.packs.delivery import delivery_site, mailing, sending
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


RECIPIENT = "inbox@example.net"


class Session:
	"""A connection to a mail server that keeps what it is handed, or fails as told."""

	def __init__(self, error: BaseException | None = None):
		self.error, self.sent, self.closed = error, [], False

	def send_message(self, message, from_addr, to_addrs):
		self.sent.append((message, from_addr, to_addrs))
		if self.error is not None:
			raise self.error

	def quit(self):
		self.closed = True


class MailSiteTest(IntegrationTestCase):
	def setUp(self):
		self.new_account()
		self.target = self.new_target()
		self.file = self.new_file(CONTENT)
		self.preview = {
			"action": mailing.SEND_MAIL,
			"target": self.target.name,
			"file": self.file.name,
			"source": "INV-0001",
			"not_before": "2020-01-01",
			"rule_key": "invoice.mail",
			"blockers": [],
		}
		# The marks are committed on a connection of their own, so a rollback leaves them.
		self.addCleanup(self.remove_marks)
		self.remove_marks()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def remove_marks(self):
		with delivery_site._own_connection() as own:
			own.sql(
				"delete from `tabComment` where reference_doctype = 'DocType' and reference_name = %s", TARGET
			)
			own.commit()

	def marks(self) -> list[dict]:
		with delivery_site._own_connection() as own:
			rows = own.sql(
				"select content from `tabComment` where reference_doctype = 'DocType' and reference_name = %s",
				TARGET,
			)
		return [mailing.read_mark(row[0]) for row in rows]

	def new_account(self):
		account = frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": "Example Outgoing",
				"email_id": "books@example.com",
				"smtp_server": "smtp.example.com",
				"enable_outgoing": 1,
				"awaiting_password": 1,
			}
		)
		account.flags.ignore_validate = True
		account.insert(ignore_permissions=True, ignore_mandatory=True)

	def new_target(self, **changes):
		return frappe.get_doc(
			{
				"doctype": TARGET,
				"title": "Example Inbox",
				"transport": "Mail",
				"email_account": "Example Outgoing",
				"recipient": RECIPIENT,
			}
			| changes
		).insert(ignore_permissions=True)

	def new_file(self, content: bytes, name: str = "invoice.pdf"):
		return frappe.get_doc(
			{"doctype": "File", "file_name": name, "content": content, "is_private": 1}
		).insert(ignore_permissions=True)

	def send(self, session: Session, **changes):
		server = SimpleNamespace(session=session)
		with patch(
			"frappe.email.doctype.email_account.email_account.EmailAccount.get_smtp_server",
			return_value=server,
		):
			return delivery_site.send_mail(self.preview | changes)

	def refused(self, session: Session, **changes) -> str:
		with self.assertRaises(delivery_site.Refused) as raised:
			self.send(session, **changes)
		self.assertNotIn(RECIPIENT, str(raised.exception))
		return str(raised.exception)

	def test_the_file_goes_unchanged_to_the_recipient_and_the_note_names_no_address(self):
		session = Session()
		reference = self.send(session)
		[(message, sender, recipients)] = session.sent
		self.assertEqual((sender, recipients, message["To"]), ("books@example.com", [RECIPIENT], RECIPIENT))
		[attachment] = message.iter_attachments()
		self.assertEqual((attachment.get_filename(), attachment.get_content()), ("INV-0001.pdf", CONTENT))
		self.assertTrue(session.closed)
		self.assertEqual((reference["doctype"], reference["name"]), ("File", self.file.name))
		self.assertIn("INV-0001.pdf", reference["note"])
		self.assertIn(message["Message-ID"], reference["note"])
		self.assertNotIn(RECIPIENT, reference["note"])
		[mark] = self.marks()
		self.assertEqual((mark["state"], mark["source"]), ("sent", "INV-0001"))
		self.assertNotIn(RECIPIENT, str(mark))
		self.assertFalse(frappe.db.exists("Email Queue Recipient", {"recipient": RECIPIENT}))

	def test_it_is_sent_once_also_from_another_file_another_rule_and_a_target_made_again(self):
		self.send(Session())
		again = self.new_file(files.pdf(["Printed once more"]), "again.pdf")
		frappe.delete_doc(TARGET, self.target.name, force=True, ignore_permissions=True)
		target = self.new_target(recipient="Inbox@Example.net")
		for changes in ({}, {"file": again.name}, {"rule_key": "other"}):
			with self.subTest(changes=changes):
				session = Session()
				self.assertIn("already", self.refused(session, target=target.name, **changes))
				self.assertEqual(session.sent, [])
		other = Session()
		self.send(other, target=target.name, source="INV-0002")
		self.assertEqual(len(other.sent), 1)

	def test_a_worker_that_dies_while_sending_leaves_a_mark_and_nothing_is_sent_again(self):
		with self.assertRaises(SystemExit):
			self.send(Session(SystemExit()))
		frappe.db.rollback()
		self.assertEqual([mark["state"] for mark in self.marks()], ["sending"])
		self.new_account()  # the rollback of the dead worker took what this test made with it
		self.target, self.file = self.new_target(), self.new_file(CONTENT)
		session = Session()
		text = self.refused(session, target=self.target.name, file=self.file.name)
		self.assertIn("not known whether it arrived", text)
		self.assertEqual(session.sent, [])

	def test_of_two_workers_one_sends(self):
		first = Session()

		def second_meanwhile(message, from_addr, to_addrs):
			first.sent.append(message)
			self.assertIn("not known", self.refused(second))

		second = Session()
		first.send_message = second_meanwhile
		self.send(first)
		self.assertEqual((len(first.sent), second.sent), (1, []))

	def test_a_refusal_of_the_server_leaves_no_mark_so_that_it_can_be_sent_later(self):
		error = smtplib.SMTPRecipientsRefused({RECIPIENT: (550, f"{RECIPIENT} unknown".encode())})
		self.assertIn("550", self.refused(Session(error)))
		self.assertEqual(self.marks(), [])
		self.send(Session())
		self.assertEqual([mark["state"] for mark in self.marks()], ["sent"])

	def test_an_end_that_is_not_known_keeps_the_mark(self):
		self.assertIn("may have arrived", self.refused(Session(smtplib.SMTPServerDisconnected("gone"))))
		self.assertEqual([mark["state"] for mark in self.marks()], ["sending"])

	def test_nothing_is_marked_or_sent_where_it_must_not_be(self):
		photo = self.new_file(b"\x89PNG\r\n\x1a\nsynthetic", "photo.png")
		http = frappe.get_doc(
			{"doctype": TARGET, "title": "Example Archive", "base_url": "https://archive.example.com"}
		).insert(ignore_permissions=True)
		disabled = self.new_target(title="Example Old", disabled=1)
		for changes, word in (
			({"not_before": "2999-01-01"}, "2999-01-01"),
			({"not_before": None}, "before"),
			({"file": photo.name}, "neither a PDF nor a TIFF"),
			({"target": http.name}, "transport Mail"),
			({"target": disabled.name}, "disabled"),
			({"blockers": [{"code": "x"}]}, "does not say completely"),
		):
			with self.subTest(changes=changes):
				session = Session()
				self.assertIn(word, self.refused(session, **changes))
				self.assertEqual((session.sent, self.marks()), ([], []))

	def test_a_mail_is_not_taken_back(self):
		with self.assertRaises(delivery_site.Refused):
			delivery_site.undo_mail({"doctype": "File", "name": self.file.name}, "wrong recipient")

	def decision(self, **changes):
		"""What the form hands over, without a decision of the engine."""
		preview = frappe.as_json(self.preview | changes)
		return SimpleNamespace(
			name="DECISION-1", preview=preview, executed=0, check_permission=lambda _kind: None
		)

	def settle(self, arrived: int, decision=None):
		with (
			patch.object(deliveries, "_decision", return_value=decision or self.decision()),
			patch.object(deliveries, "_remember") as remembered,
		):
			deliveries.settle("DECISION-1", arrived, "asked the recipient")
		return remembered

	def left_behind(self, minutes: int = 60):
		"""A mail whose worker died, so long ago."""
		self.refused(Session(smtplib.SMTPServerDisconnected("gone")))
		with delivery_site._own_connection() as own:
			own.sql(
				"update `tabComment` set modified = date_sub(modified, interval %s minute) where "
				"reference_doctype = 'DocType' and reference_name = %s",
				(minutes, TARGET),
			)
			own.commit()

	def test_a_person_finds_what_is_not_settled(self):
		with patch.object(deliveries, "_decision", return_value=self.decision()):
			self.assertIsNone(deliveries.unsettled("DECISION-1"))
			self.left_behind()
			found = deliveries.unsettled("DECISION-1")
		self.assertEqual(found["source"], "INV-0001")
		self.assertNotIn(RECIPIENT, str(found))

	def test_said_to_have_arrived_it_counts_as_sent(self):
		self.left_behind()
		self.settle(1).assert_called_once()
		[mark] = self.marks()
		self.assertEqual((mark["state"], mark["settled"][0]["by"]), ("sent", frappe.session.user))
		self.assertEqual(mark["settled"][0]["reason"], "asked the recipient")
		session = Session()
		self.assertIn("already", self.refused(session))
		self.assertEqual(session.sent, [])

	def test_released_it_is_not_sent_by_itself_but_once_more_when_a_person_confirms(self):
		self.left_behind()
		with patch.object(delivery_site, "send_mail") as sending_again:
			self.settle(0)
		sending_again.assert_not_called()
		self.assertEqual([mark["state"] for mark in self.marks()], ["released"])
		session = Session()
		self.send(session)
		self.assertEqual(len(session.sent), 1)
		[mark] = self.marks()
		self.assertEqual((mark["state"], len(mark["settled"])), ("sent", 1))
		self.assertIn("already", self.refused(Session()))

	def test_of_two_workers_one_takes_a_released_mark(self):
		self.left_behind()
		self.settle(0)
		second = Session()
		first = Session()

		def second_meanwhile(message, from_addr, to_addrs):
			first.sent.append(message)
			self.assertIn("not known", self.refused(second))

		first.send_message = second_meanwhile
		self.send(first)
		self.assertEqual((len(first.sent), second.sent), (1, []))

	def test_a_mail_that_may_still_be_leaving_or_is_settled_cannot_be_settled(self):
		self.left_behind(minutes=0)
		with self.assertRaises(frappe.ValidationError):
			self.settle(0)
		self.assertEqual([mark["state"] for mark in self.marks()], ["sending"])
		self.remove_marks()
		self.left_behind()
		self.settle(1)
		with self.assertRaises(frappe.ValidationError):
			self.settle(0)
		self.assertEqual([mark["state"] for mark in self.marks()], ["sent"])

	def test_only_a_reviewer_settles_and_only_with_a_reason(self):
		self.left_behind()
		with helpers.as_user("Guest"):
			for call in (
				lambda: deliveries.settle("DECISION-1", 1, "x"),
				lambda: deliveries.unsettled("DECISION-1"),
			):
				with self.assertRaises(frappe.PermissionError):
					call()
		with (
			patch.object(deliveries, "_decision", return_value=self.decision()),
			self.assertRaises(frappe.ValidationError),
		):
			deliveries.settle("DECISION-1", 1, "  ")
		self.assertEqual([mark["state"] for mark in self.marks()], ["sending"])
