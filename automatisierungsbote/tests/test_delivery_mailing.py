"""What a delivery by mail is without Frappe: the kind of a file by its content, the source a delivery is recognised by,
the days before which nothing leaves, the one document an archive holds of a file, the message and what an error of the
mail server says about whether the message may have arrived. All names and addresses are invented."""

import hashlib
import smtplib
from datetime import UTC, date, datetime, timedelta, timezone
from unittest import TestCase

from automatisierungsbote.packs.delivery import mailing
from automatisierungsbote.packs.delivery.mailing import Found, Kind, NotFound

PDF = b"%PDF-1.7\nsynthetic"
TIFFS = (b"II*\x00synthetic", b"MM\x00*synthetic")
JPEG = b"\xff\xd8\xff\xe1synthetic"
PNG = b"\x89PNG\r\n\x1a\nsynthetic"
DIGEST = hashlib.sha256(JPEG).hexdigest()
SINCE = datetime(2030, 1, 1, 8, 0, tzinfo=UTC)


def answer(*documents: dict) -> dict:
	return {"count": len(documents), "results": list(documents)}


def document(**changes) -> dict:
	return {"id": 7, "added": "2030-01-02T09:30:00Z", **changes}


class KindTest(TestCase):
	def test_the_content_says_what_a_file_is_and_never_its_name(self):
		cases = {
			PDF: Kind.PDF,
			b"\xef\xbb\xbf%PDF-1.4": Kind.OTHER,
			TIFFS[0]: Kind.TIFF,
			TIFFS[1]: Kind.TIFF,
			JPEG: Kind.IMAGE,
			PNG: Kind.IMAGE,
			b"<?xml version='1.0'?><Invoice/>": Kind.OTHER,
			b"plain text": Kind.OTHER,
			b"": Kind.OTHER,
		}
		for content, kind in cases.items():
			with self.subTest(content=content[:8]):
				self.assertIs(mailing.kind_of(content), kind)

	def test_only_a_pdf_and_a_tiff_are_sent_as_they_are(self):
		self.assertEqual([kind for kind in Kind if kind.sendable], [Kind.PDF, Kind.TIFF])


class SourceTest(TestCase):
	def test_the_source_of_a_file_is_the_sha_256_of_its_content(self):
		self.assertEqual(mailing.source_of(JPEG), DIGEST)

	def test_the_key_follows_the_source_and_the_address_and_nothing_else(self):
		key = mailing.delivery_key("inbox@example.net", DIGEST)
		self.assertEqual(key, mailing.delivery_key("inbox@example.net", DIGEST))
		self.assertEqual(len(key), 64)
		others = {
			mailing.delivery_key("other@example.net", DIGEST),
			mailing.delivery_key("inbox@example.net", "INV-0001"),
		}
		self.assertNotIn(key, others)
		self.assertEqual(len(others), 2)

	def test_an_address_written_differently_is_the_same_address(self):
		key = mailing.delivery_key("inbox@example.net", DIGEST)
		for address in ("Inbox@Example.NET", " inbox@example.net "):
			with self.subTest(address=address):
				self.assertEqual(mailing.delivery_key(address, DIGEST), key)

	def test_a_line_break_cannot_make_two_deliveries_one(self):
		self.assertNotEqual(mailing.delivery_key("a\nb", "c"), mailing.delivery_key("a", "b\nc"))

	def test_the_name_of_the_attachment_carries_the_source(self):
		self.assertEqual(mailing.attachment_name(DIGEST, Kind.PDF), f"{DIGEST[:16]}.pdf")
		self.assertEqual(mailing.attachment_name(DIGEST, Kind.TIFF), f"{DIGEST[:16]}.tiff")
		self.assertEqual(mailing.attachment_name("INV/2030 0001", Kind.PDF), "INV-2030-0001.pdf")

	def test_a_kind_that_is_not_sent_has_no_name(self):
		for kind in (Kind.IMAGE, Kind.OTHER):
			with self.subTest(kind=kind), self.assertRaises(ValueError):
				mailing.attachment_name(DIGEST, kind)


class StartTest(TestCase):
	def test_nothing_leaves_before_the_day(self):
		self.assertTrue(mailing.too_early("2030-01-01", date(2029, 12, 31)))
		self.assertFalse(mailing.too_early("2030-01-01", date(2030, 1, 1)))

	def test_a_day_that_does_not_read_lets_nothing_leave(self):
		for value in ("", "01.01.2030", "20300101", "2030-13-01", None, 20300101):
			with self.subTest(value=value):
				self.assertTrue(mailing.too_early(value, date(2040, 1, 1)))


class ArchiveTest(TestCase):
	def test_the_one_document_with_when_it_was_added(self):
		found = mailing.found_in(answer(document()))
		self.assertEqual(found, Found("7", datetime(2030, 1, 2, 9, 30, tzinfo=UTC)))

	def test_none_several_or_an_answer_that_does_not_read_is_no_document(self):
		cases = {
			"none": answer(),
			"several": answer(document(), document(id=8)),
			"unreadable": None,
		}
		for code, payload in cases.items():
			with self.subTest(code=code), self.assertRaises(NotFound) as raised:
				mailing.found_in(payload)
			self.assertEqual(raised.exception.code, code)

	def test_more_matches_than_the_page_shows_are_several(self):
		with self.assertRaises(NotFound) as raised:
			mailing.found_in({"count": 2, "results": [document()]})
		self.assertEqual(raised.exception.code, "several")

	def test_a_document_without_a_plain_id_or_a_time_with_a_zone_does_not_read(self):
		for changes in (
			{"id": None},
			{"id": "7/../8"},
			{"id": True},
			{"id": 0},
			{"added": None},
			{"added": "yesterday"},
			{"added": "2030-01-02T09:30:00"},
		):
			with self.subTest(changes=changes), self.assertRaises(NotFound) as raised:
				mailing.found_in(answer(document(**changes)))
			self.assertEqual(raised.exception.code, "unreadable")
		for payload in (
			{"results": "x", "count": 1},
			{"results": ["x"], "count": 1},
			{"results": [document()]},
		):
			with self.subTest(payload=payload), self.assertRaises(NotFound):
				mailing.found_in(payload)


class DueTest(TestCase):
	def due(self, added: datetime, *, left_out=(), taken_in=()) -> bool:
		return mailing.is_due(DIGEST, added, since=SINCE, left_out=left_out, taken_in=taken_in)

	def test_a_document_added_at_or_after_the_moment_is_due(self):
		self.assertTrue(self.due(SINCE))
		self.assertFalse(self.due(SINCE - timedelta(microseconds=1)))

	def test_the_moment_is_compared_across_time_zones(self):
		zone = timezone(timedelta(hours=1))
		self.assertTrue(self.due(datetime(2030, 1, 1, 9, 0, tzinfo=zone)))
		self.assertFalse(self.due(datetime(2030, 1, 1, 8, 59, tzinfo=zone)))

	def test_an_older_document_is_due_only_when_it_is_taken_in_by_name(self):
		old = SINCE - timedelta(days=30)
		self.assertTrue(self.due(old, taken_in={DIGEST}))
		self.assertFalse(self.due(old, taken_in={"0" * 64}))

	def test_a_document_left_out_is_never_due_even_when_it_is_taken_in(self):
		later = SINCE + timedelta(days=1)
		self.assertFalse(self.due(later, left_out={DIGEST}))
		self.assertFalse(self.due(later, left_out={DIGEST}, taken_in={DIGEST}))

	def test_a_list_holds_one_sha_256_per_line(self):
		self.assertEqual(mailing.digests(f" {DIGEST.upper()} \n\n{'0' * 64}\n"), {DIGEST, "0" * 64})
		self.assertEqual(mailing.digests(""), frozenset())
		for text in ("abc", f"{DIGEST} {DIGEST}", DIGEST[:-1], "g" * 64, None):
			with self.subTest(text=text), self.assertRaises(ValueError):
				mailing.digests(text)


class MessageTest(TestCase):
	def message(self, **changes):
		values = {
			"sender": "books@example.com",
			"recipient": "inbox@example.net",
			"name": "INV-0001.pdf",
			"content": PDF,
			"kind": Kind.PDF,
			"message_id": "<key@example.com>",
			**changes,
		}
		return mailing.compose(**values)

	def test_one_recipient_and_the_file_unchanged_as_the_only_attachment(self):
		message = self.message()
		self.assertEqual(
			(message["From"], message["To"], message["Subject"], message["Message-ID"]),
			("books@example.com", "inbox@example.net", "INV-0001.pdf", "<key@example.com>"),
		)
		self.assertIsNone(message["Cc"])
		self.assertIsNone(message["Bcc"])
		self.assertIsNotNone(message["Date"])
		[attachment] = message.iter_attachments()
		self.assertEqual(
			(attachment.get_content_type(), attachment.get_filename()), ("application/pdf", "INV-0001.pdf")
		)
		self.assertEqual(attachment.get_content(), PDF)

	def test_a_tiff_goes_as_a_tiff_and_survives_the_transport(self):
		import email
		import email.policy

		content = TIFFS[0] + bytes(range(256)) * 20
		sent = self.message(name="scan.tiff", content=content, kind=Kind.TIFF).as_bytes()
		[attachment] = email.message_from_bytes(sent, policy=email.policy.default).iter_attachments()
		self.assertEqual((attachment.get_content_type(), attachment.get_content()), ("image/tiff", content))

	def test_a_kind_that_is_not_sent_makes_no_message(self):
		with self.assertRaises(ValueError):
			self.message(kind=Kind.IMAGE)

	def test_a_line_break_in_a_header_makes_no_message(self):
		with self.assertRaises(ValueError):
			self.message(recipient="inbox@example.net\nBcc: other@example.org")


class OutcomeTest(TestCase):
	def test_an_error_before_the_message_was_handed_over_sent_nothing(self):
		for error in (
			ConnectionRefusedError(),
			TimeoutError(),
			smtplib.SMTPConnectError(421, b"busy"),
			smtplib.SMTPAuthenticationError(535, b"no"),
		):
			with self.subTest(error=type(error).__name__):
				self.assertFalse(mailing.may_have_arrived(error, handed_over=False))

	def test_a_refusal_of_the_server_sent_nothing(self):
		for error in (
			smtplib.SMTPRecipientsRefused({"inbox@example.net": (550, b"unknown")}),
			smtplib.SMTPSenderRefused(553, b"no", "books@example.com"),
			smtplib.SMTPDataError(552, b"too large"),
			smtplib.SMTPNotSupportedError("no"),
		):
			with self.subTest(error=type(error).__name__):
				self.assertFalse(mailing.may_have_arrived(error, handed_over=True))

	def test_anything_else_after_the_message_was_handed_over_may_have_arrived(self):
		for error in (
			smtplib.SMTPServerDisconnected("gone"),
			TimeoutError(),
			ConnectionResetError(),
			ValueError("unexpected"),
		):
			with self.subTest(error=type(error).__name__):
				self.assertTrue(mailing.may_have_arrived(error, handed_over=True))
