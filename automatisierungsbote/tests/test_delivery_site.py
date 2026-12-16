"""The action of the delivery pack on a site: the file of a case sent to a delivery target with the header and secret of
the target, read only when it is sent, without following a redirect; the answer as a note; the short retry while
nothing reached the target; and the refusals before anything is sent. The target is never reached: `requests.post` is
replaced in every test. The same for a mail: sent once per address and source, with a mark that outlives a crash, a
second worker and the target itself; the mail server is never reached either. Every name, address and value is invented."""

import hashlib
import smtplib
import ssl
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

	def iter_content(self, size: int):
		return (self.content[at : at + size] for at in range(0, len(self.content), size))

	def __enter__(self):
		return self

	def __exit__(self, *_raised):
		return None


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

	def test_a_target_of_http_without_a_base_url_is_refused_however_it_is_made(self):
		"""The desk asks for it; the server refuses it as well, for an API, an import and a change of a target."""
		from frappe.client import insert

		values = {"doctype": TARGET, "title": "Example Nowhere", "transport": "HTTP"}
		for base_url in (None, ""):
			with self.subTest(base_url=base_url), self.assertRaises(frappe.ValidationError):
				insert(values | {"base_url": base_url})
		self.target.base_url = ""
		with self.assertRaises(frappe.ValidationError):
			self.target.save()

	def test_a_target_made_before_the_transport_is_one_of_http_and_sends_as_before(self):
		[column] = frappe.db.sql(f"show columns from `tab{TARGET}` like 'transport'", as_dict=True)
		self.assertEqual(column.Default, "HTTP")
		frappe.db.set_value(TARGET, self.target.name, "transport", None)
		with patch("requests.post", return_value=Response(201)) as post:
			delivery_site.send_file(self.preview)
		post.assert_called_once()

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


class MailSiteCase(IntegrationTestCase):
	"""An outgoing account, a target of the transport Mail and a file; without tests of its own."""

	def setUp(self):
		self.new_account()
		self.target = self.new_target()
		self.file = self.new_file(CONTENT)
		self.preview = {
			"action": mailing.SEND_MAIL,
			"target": self.target.name,
			"file": self.file.name,
			"digest": hashlib.sha256(CONTENT).hexdigest(),
			"kind": "pdf",
			"source": "INV-0001",
			"not_before": "2020-01-01",
			"rule_key": "invoice.mail",
			"blockers": [],
		}
		self.may_send()
		# The marks are committed on a connection of their own, so a rollback leaves them.
		self.addCleanup(self.remove_marks)
		self.remove_marks()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def may_send(self):
		"""Names the site as the one that sends and lets it mail, which the tests of a site never do."""
		frappe.local.automatisierungsbote_archives = None
		for patcher in (
			patch.dict(frappe.local.conf, {mailing.SITE_KEY: frappe.local.site}),
			patch.object(frappe, "are_emails_muted", return_value=False),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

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
				"use_tls": 1,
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
		if "file" in changes and "digest" not in changes:
			content = frappe.get_doc("File", changes["file"]).get_content()
			content = content.encode() if isinstance(content, str) else content
			changes["digest"] = hashlib.sha256(content).hexdigest()
		with patch.object(delivery_site, "_connect", return_value=(session, "books@example.com")):
			return delivery_site.send_mail(self.preview | changes)

	def refused(self, session: Session, **changes) -> str:
		with self.assertRaises(delivery_site.Refused) as raised:
			self.send(session, **changes)
		self.assertNotIn(RECIPIENT, str(raised.exception))
		return str(raised.exception)


class MailSiteTest(MailSiteCase):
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
			({"digest": "0" * 64}, "has changed"),
			({"digest": None}, "does not say completely"),
			({"file": "gone", "digest": "0" * 64}, "is gone"),
			({"target": http.name}, "transport Mail"),
			({"target": disabled.name}, "disabled"),
			({"blockers": [{"code": "x"}]}, "does not say completely"),
		):
			with self.subTest(changes=changes):
				session = Session()
				self.assertIn(word, self.refused(session, **changes))
				self.assertEqual((session.sent, self.marks()), ([], []))

	def ready(self, **changes) -> tuple[str, str]:
		result = delivery_site.ready({}, self.preview | changes)
		self.assertNotIn(RECIPIENT, result.reason.detail)
		return result.reason.code, result.reason.detail

	def test_what_keeps_the_site_from_sending_shows_before_anything_is_sent(self):
		self.assertEqual(self.ready(), ("ready", ""))
		for changes, code in (
			({"enable_outgoing": 0}, "account_unusable"),
			({"use_tls": 0, "use_ssl_for_outgoing": 0}, "account_not_encrypted"),
		):
			with self.subTest(code=code):
				frappe.db.set_value("Email Account", "Example Outgoing", changes)
				self.assertEqual(self.ready()[0], code)
				self.refused(Session())
				frappe.db.set_value("Email Account", "Example Outgoing", {"enable_outgoing": 1, "use_tls": 1})
		with patch.object(delivery_site, "_recipient", side_effect=delivery_site.Refused("none")):
			self.assertEqual(self.ready()[0], "recipient_missing")
		self.assertEqual(self.ready(target="gone"), ("target_unusable", "gone"))

	def test_a_copy_of_the_site_and_a_muted_one_never_send(self):
		for name in (None, "another.example.com"):
			with self.subTest(name=name), patch.dict(frappe.local.conf, {mailing.SITE_KEY: name}):
				session = Session()
				self.assertEqual(self.ready()[0], "site_not_named")
				self.assertIn(mailing.SITE_KEY, self.refused(session))
				self.assertEqual((session.sent, self.marks()), ([], []))
		with patch.object(frappe, "are_emails_muted", return_value=True):
			session = Session()
			self.assertEqual(self.ready()[0], "muted")
			self.refused(session)
			self.assertEqual((session.sent, self.marks()), ([], []))

	def test_what_was_sent_or_is_not_settled_shows_as_well(self):
		self.send(Session())
		self.assertEqual(self.ready()[0], "sent_before")
		self.assertEqual(self.ready(source="INV-0002")[0], "ready")
		self.refused(Session(smtplib.SMTPServerDisconnected("gone")), source="INV-0002")
		self.assertEqual(self.ready(source="INV-0002")[0], "unsettled")

	def test_a_server_that_cannot_be_reached_leaves_no_mark_and_may_be_tried_again(self):
		for error in (ConnectionRefusedError(), TimeoutError(), smtplib.SMTPAuthenticationError(535, b"no")):
			with (
				self.subTest(error=type(error).__name__),
				patch.object(delivery_site, "_connect", side_effect=error),
				self.assertRaises(delivery_site.Unavailable) as raised,
			):
				delivery_site.send_mail(self.preview)
			self.assertNotIn(RECIPIENT, str(raised.exception))
			self.assertEqual(self.marks(), [])

	def test_the_connection_checks_the_certificate_of_the_server(self):
		server = {
			"server": "smtp.example.com",
			"port": 587,
			"login": "books",
			"password": "x",
			"use_oauth": 0,
		}
		for encrypted, opened in ((False, "SMTP"), (True, "SMTP_SSL")):
			with (
				self.subTest(opened=opened),
				patch.object(smtplib, opened) as connection,
				patch(
					"frappe.email.doctype.email_account.email_account.EmailAccount.get_smtp_server",
					return_value=SimpleNamespace(**server, use_ssl=encrypted),
				),
			):
				session, sender = delivery_site._connect(self.target.name)
			self.assertEqual((session, sender), (connection.return_value, "books@example.com"))
			given = connection.call_args if encrypted else session.starttls.call_args
			context = given.kwargs["context"]
			self.assertTrue(context.check_hostname)
			self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
			session.login.assert_called_once_with("books", "x")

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

	def test_while_one_reviewer_settles_it_no_other_connection_reads_the_mark_to_settle_it(self):
		self.left_behind()
		seen = []
		real = mailing.settle

		def second_meanwhile(*args, **kwargs):
			with delivery_site._own_connection() as own:
				own.sql("set innodb_lock_wait_timeout = 1")
				with self.assertRaises(Exception) as blocked:
					delivery_site.marked(own, delivery_site.key_of(self.preview))
				seen.append(type(blocked.exception).__name__)
				own.rollback()
			return real(*args, **kwargs)

		with patch.object(mailing, "settle", second_meanwhile):
			self.settle(0)
		self.assertEqual(seen, ["QueryTimeoutError"])
		[mark] = self.marks()
		self.assertEqual((mark["state"], len(mark["settled"])), ("released", 1))

	def test_of_two_reviewers_who_release_it_at_once_one_does(self):
		self.left_behind()
		self.settle(0)
		with self.assertRaises(frappe.ValidationError):
			self.settle(0)
		[mark] = self.marks()
		self.assertEqual((mark["state"], len(mark["settled"])), ("released", 1))


class ArchiveSiteTest(MailSiteCase):
	"""The mail of a receipt an archive holds; the archive is never reached, `requests.get` is replaced."""

	SECRET = "Token example-secret-0003"  # noqa: S105

	def setUp(self):
		super().setUp()
		archive = frappe.get_doc(
			{
				"doctype": TARGET,
				"title": "Example Archive",
				"base_url": "https://archive.example.com/base",
				"header_name": "Authorization",
				"secret": self.SECRET,
			}
		).insert(ignore_permissions=True)
		self.digest = hashlib.sha256(CONTENT).hexdigest()
		self.preview |= {
			"source": None,
			"archive": {
				"target": archive.name,
				"path": "api/documents/",
				"field": "checksum",
				"file": "api/documents/{id}/download/",
				"since": "2030-01-01T00:00:00+00:00",
				"left_out": [],
				"taken_in": [],
				"digest": self.digest,
			},
		}

	def check(self, *answers):
		with patch("requests.get", side_effect=list(answers)) as get:
			result = delivery_site.archived({}, self.preview)
		self.assertNotIn(self.SECRET, f"{result.reason.code} {result.reason.detail}")
		return result, get

	def found(self, added: str = "2030-01-02T00:00:00Z", **changes) -> Response:
		item = {"id": 7, "added": added, "versions": [{"checksum": self.preview["archive"]["digest"]}]}
		payload = {"count": 1, "results": [item]} | changes
		return Response(200, frappe.as_json(payload).encode())

	def test_the_archive_is_asked_by_the_digest_with_the_secret_of_its_target(self):
		result, get = self.check(self.found())
		self.assertEqual((result.passed, result.reason.code), (True, "archive_due"))
		(url,), sent = get.call_args
		self.assertEqual(url, "https://archive.example.com/base/api/documents/")
		self.assertEqual(sent["params"], {"checksum": self.digest})
		self.assertEqual(sent["headers"], {"Authorization": self.SECRET})
		self.assertFalse(sent["allow_redirects"])
		self.assertTrue(sent["verify"])

	def test_no_answer_and_not_found_are_different_reasons(self):
		for answer, code in (
			(requests.exceptions.ConnectTimeout("slow"), "archive_unreachable"),
			(requests.exceptions.ConnectionError("gone"), "archive_unreachable"),
			(Response(503), "archive_unreachable"),
			(Response(403), "archive_refused"),
			(Response(200, b"<html>"), "archive_unreadable"),
			(self.found(count=0, results=[]), "archive_none"),
			(self.found("2029-01-01T00:00:00Z"), "archive_not_due"),
		):
			with self.subTest(code=code):
				frappe.local.automatisierungsbote_archives = None
				result, _get = self.check(answer)
				self.assertEqual((result.passed, result.reason.code), (False, code))

	def test_an_archive_that_answers_with_another_document_is_not_believed(self):
		"""One that does not know the field of the search answers with any document it has."""
		other = [{"id": 9, "added": "2030-01-02T00:00:00Z", "versions": [{"checksum": "0" * 64}]}]
		self.assertEqual(self.check(self.found(results=other))[0].reason.code, "archive_other")

	def test_an_archive_that_hangs_is_asked_twice_in_a_job_and_then_left_alone(self):
		slow = requests.exceptions.ReadTimeout("slow")
		with patch("requests.get", side_effect=slow) as get:
			codes = [delivery_site.archived({}, self.preview).reason.code for _time in range(5)]
		self.assertEqual((get.call_count, set(codes)), (delivery_site.SILENT, {"archive_unreachable"}))
		frappe.local.automatisierungsbote_archives = None
		self.assertTrue(self.check(self.found())[0].passed)

	def test_an_answer_that_is_too_large_or_too_slow_is_none(self):
		with patch.object(delivery_site, "MAX_ANSWER", 10):
			self.assertEqual(delivery_site._body(Response(200, b"x" * 11), delivery_site.MAX_ANSWER), None)
		times = iter((0.0, 1.0, 100.0))
		with patch.object(delivery_site, "CLOCK", lambda: next(times)):
			self.assertIsNone(delivery_site._body(Response(200, b"x" * 200_000), 10**9))
		self.assertEqual(delivery_site._body(Response(200, b"abc"), 3), b"abc")

	def test_a_picture_without_a_pdf_in_the_archive_shows_before_anything_is_sent(self):
		self.preview["kind"] = "image"
		made = files.pdf(["Receipt as the archive made it"])
		for answer, code in (
			(Response(200, b"\x89PNG\r\n\x1a\nsynthetic"), "archive_no_pdf"),
			(Response(404), "archive_refused"),
			(Response(200, made[:-40]), "archive_cut_short"),
			(Response(200, made), "archive_due"),
		):
			with self.subTest(code=code):
				frappe.local.automatisierungsbote_archives = None
				self.assertEqual(self.check(self.found(), answer)[0].reason.code, code)

	def test_without_an_archive_or_with_one_that_is_disabled_nothing_is_asked(self):
		disabled = self.preview["archive"]["target"]
		frappe.db.set_value(TARGET, disabled, "disabled", 1)
		result, get = self.check()
		self.assertEqual((result.passed, result.reason.code), (False, "archive_target_unusable"))
		self.preview["archive"] = None
		result, get = self.check()
		self.assertEqual((result.passed, result.reason.code), (True, "archive_not_used"))
		get.assert_not_called()

	def test_a_pdf_goes_as_it_is_and_the_archive_is_not_asked_for_its_version(self):
		session = Session()
		with patch("requests.get") as get:
			self.send(session)
		get.assert_not_called()
		[attachment] = session.sent[0][0].iter_attachments()
		self.assertEqual(
			(attachment.get_filename(), attachment.get_content()), (f"{self.digest[:16]}.pdf", CONTENT)
		)

	def test_a_picture_goes_as_the_pdf_the_archive_made_of_it_and_counts_as_the_picture(self):
		picture = b"\x89PNG\r\n\x1a\nsynthetic receipt"
		file = self.new_file(picture, "receipt.png")
		digest = hashlib.sha256(picture).hexdigest()
		self.preview["archive"]["digest"] = self.preview["digest"] = digest
		made = files.pdf(["Receipt as the archive made it"])
		session = Session()
		with patch("requests.get", side_effect=[self.found(), Response(200, made)]) as get:
			self.send(session, file=file.name)
		self.assertEqual(get.call_args.args[0], "https://archive.example.com/base/api/documents/7/download/")
		[attachment] = session.sent[0][0].iter_attachments()
		self.assertEqual((attachment.get_filename(), attachment.get_content()), (f"{digest[:16]}.pdf", made))
		[mark] = self.marks()
		self.assertEqual(mark["source"], digest)
		# made anew with other bytes, it is still the same receipt
		with patch("requests.get", side_effect=[self.found(), Response(200, files.pdf(["Made anew"]))]):
			self.assertIn("already", self.refused(Session(), file=file.name))

	def test_a_picture_the_archive_gives_back_as_a_picture_or_not_at_all_is_not_sent(self):
		picture = b"\x89PNG\r\n\x1a\nanother receipt"
		file = self.new_file(picture, "receipt.png")
		for answers in (
			[self.found(), Response(200, picture)],
			[self.found(), Response(500)],
			[Response(503)],
		):
			with self.subTest(answers=len(answers)), patch("requests.get", side_effect=answers):
				session = Session()
				self.refused(session, file=file.name)
				self.assertEqual((session.sent, self.marks()), ([], []))
