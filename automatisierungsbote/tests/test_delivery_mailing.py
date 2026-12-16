"""What a delivery by mail is without Frappe: the kind of a file by its content, the source a delivery is recognised by,
the days before which nothing leaves, the one document an archive holds of a file, the message and what an error of the
mail server says about whether the message may have arrived. All names and addresses are invented."""

import hashlib
import smtplib
from datetime import UTC, date, datetime, timedelta, timezone
from unittest import TestCase

from automatisierungsbote.core.display import ProposalView, Reference, Sentence, Term
from automatisierungsbote.core.registry import ParameterType
from automatisierungsbote.packs.delivery import archive, mailing, sending
from automatisierungsbote.packs.delivery.mailing import Found, Kind, NotFound

PDF = b"%PDF-1.7\nsynthetic"
TIFFS = (b"II*\x00synthetic", b"MM\x00*synthetic")
JPEG = b"\xff\xd8\xff\xe1synthetic"
PNG = b"\x89PNG\r\n\x1a\nsynthetic"
DIGEST = hashlib.sha256(JPEG).hexdigest()
SINCE = datetime(2030, 1, 1, 8, 0, tzinfo=UTC)
FACTS = {
	"invoice": "INV-0001",
	"invoice_file": "FILE-1",
	"invoice_file_digest": hashlib.sha256(PDF).hexdigest(),
	"invoice_file_kind": "pdf",
	"empty": None,
}
PARAMETERS = {
	"target": "TARGET-1",
	"file_fact": "invoice_file",
	"source_fact": "invoice",
	"not_before": "2030-01-01",
	"rule": {"key": "invoice.mail", "version": 1, "company": "Example GmbH"},
}


def built(facts=FACTS, **changes) -> dict:
	parameters = {key: value for key, value in (PARAMETERS | changes).items() if value is not None}
	return mailing.build(facts, parameters)


def codes(**changes) -> list[tuple[str, str]]:
	return [(item["code"], item["detail"]) for item in built(**changes)["blockers"]]


def answer(*documents: dict) -> dict:
	return {"count": len(documents), "results": list(documents)}


def document(**changes) -> dict:
	return {"id": 7, "added": "2030-01-02T09:30:00Z", "versions": [{"checksum": DIGEST.upper()}], **changes}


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


class WholeTest(TestCase):
	def test_a_pdf_that_breaks_off_is_not_whole(self):
		self.assertTrue(mailing.is_whole(PDF + b"\n%%EOF\n"))
		self.assertTrue(mailing.is_whole(PDF + b"\n%%EOF" + b"\0" * 1000))
		self.assertFalse(mailing.is_whole(PDF))


class ArchiveTest(TestCase):
	def test_the_one_document_with_when_it_was_added(self):
		found = mailing.found_in(answer(document()), DIGEST)
		self.assertEqual(found, Found("7", datetime(2030, 1, 2, 9, 30, tzinfo=UTC)))

	def test_none_several_or_an_answer_that_does_not_read_is_no_document(self):
		cases = {
			"none": answer(),
			"several": answer(document(), document(id=8)),
			"unreadable": None,
			"other": answer(document(versions=[{"checksum": "0" * 64}], title=7)),
		}
		for code, payload in cases.items():
			with self.subTest(code=code), self.assertRaises(NotFound) as raised:
				mailing.found_in(payload, DIGEST)
			self.assertEqual(raised.exception.code, code)

	def test_more_matches_than_the_page_shows_are_several(self):
		with self.assertRaises(NotFound) as raised:
			mailing.found_in({"count": 2, "results": [document()]}, DIGEST)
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
				mailing.found_in(answer(document(**changes)), DIGEST)
			self.assertEqual(raised.exception.code, "unreadable")
		for payload in (
			{"results": "x", "count": 1},
			{"results": ["x"], "count": 1},
			{"results": [document()]},
		):
			with self.subTest(payload=payload), self.assertRaises(NotFound):
				mailing.found_in(payload, DIGEST)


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
			smtplib.SMTPDataError(-1, b"closed"),
			smtplib.SMTPDataError(250, b"unclear"),
			smtplib.SMTPResponseException(451, b"not while the message was sent"),
		):
			with self.subTest(error=type(error).__name__):
				self.assertTrue(mailing.may_have_arrived(error, handed_over=True))


class BuildTest(TestCase):
	def test_the_preview_names_the_target_the_file_the_source_and_the_day_and_no_address(self):
		self.assertEqual(
			built(),
			{
				"action": "delivery.send_mail",
				"target": "TARGET-1",
				"file": "FILE-1",
				"digest": FACTS["invoice_file_digest"],
				"kind": "pdf",
				"source": "INV-0001",
				"not_before": "2030-01-01",
				"rule_key": "invoice.mail",
				"archive": None,
				"blockers": [],
			},
		)

	def test_without_a_fact_of_the_source_the_content_of_the_file_is_it(self):
		for value in (None, ""):
			with self.subTest(value=value):
				self.assertEqual((built(source_fact=value)["source"], codes(source_fact=value)), (None, []))

	def test_what_is_missing_keeps_it_from_being_certain(self):
		cases = (
			({"target": None}, ("target_missing", "")),
			({"target": " "}, ("target_missing", "")),
			({"file_fact": None}, ("file_fact_missing", "")),
			({"file_fact": "empty"}, ("file_unknown", "empty")),
			({"file_fact": "other"}, ("file_unknown", "other")),
			({"source_fact": "empty"}, ("source_unknown", "empty")),
			({"source_fact": 7}, ("source_unknown", "7")),
			({"not_before": None}, ("start_invalid", "")),
			({"not_before": "1.1.2030"}, ("start_invalid", "1.1.2030")),
			({"not_before": "2030-02-30"}, ("start_invalid", "2030-02-30")),
			({"rule": None}, ("rule_unknown", "")),
		)
		for changes, blocker in cases:
			with self.subTest(changes=changes):
				self.assertEqual(codes(**changes), [blocker])

	def test_why_the_file_is_not_known_is_said_where_the_facts_say_it(self):
		for code in ("file_missing", "file_several", "file_unidentified"):
			with self.subTest(code=code):
				facts = {"invoice": "INV-0001", "invoice_file_problem": code}
				self.assertEqual(built(facts)["blockers"], [{"code": code, "detail": ""}])
		odd = built({"invoice": "INV-0001", "invoice_file_problem": "odd"})["blockers"]
		self.assertEqual(odd, [{"code": "file_unknown", "detail": "invoice_file"}])

	def test_a_file_that_is_never_sent_or_whose_content_is_not_known_shows_before_anything_is_sent(self):
		archived = {
			"archive": "ARCHIVE-1",
			"archive_path": "search/",
			"archive_field": "checksum",
			"archive_file": "{id}/",
			"archive_since": "2030-01-01T00:00:00Z",
		}
		for facts, changes, code in (
			({"invoice_file_kind": "other"}, {}, ["kind_not_sent"]),
			({"invoice_file_kind": None}, {}, ["kind_not_sent"]),
			({"invoice_file_kind": "tiff"}, {}, []),
			({"invoice_file_kind": "image"}, {}, ["picture_without_archive"]),
			({"invoice_file_kind": "image"}, archived | {"archive_file": None}, ["picture_without_archive"]),
			({"invoice_file_kind": "image"}, archived, []),
			({"invoice_file_digest": None}, {}, ["digest_unknown"]),
			({"invoice_file_digest": "x"}, {}, ["digest_unknown"]),
		):
			with self.subTest(facts=facts, changes=changes):
				found = built(FACTS | facts, **changes)["blockers"]
				self.assertEqual([item["code"] for item in found], code)

	def test_each_blocker_reads_as_a_sentence(self):
		for code in mailing.SENTENCES:
			with self.subTest(code=code):
				self.assertIsInstance(mailing.explain(code, "x"), Sentence)
		self.assertIsNone(mailing.explain("unknown", ""))


class ParametersTest(TestCase):
	def test_the_target_the_facts_and_the_day(self):
		self.assertEqual(
			[(item.key, item.type) for item in mailing.PARAMETERS[:4]],
			[
				("target", ParameterType.LINK),
				("file_fact", ParameterType.TEXT),
				("source_fact", ParameterType.TEXT),
				("not_before", ParameterType.TEXT),
			],
		)
		self.assertEqual(mailing.PARAMETERS[4:], archive.PARAMETERS)
		by_key = {item.key: item for item in mailing.PARAMETERS}
		self.assertEqual(by_key["target"].document_type, "Automation Delivery Target")
		self.assertEqual(by_key["file_fact"].fact_document_type, "File")
		for item in mailing.PARAMETERS:
			with self.subTest(parameter=item.key):
				self.assertTrue(item.help)
				self.assertTrue(item.rule_only)
		self.assertTrue(by_key["file_fact"].untested)


class StartedTest(TestCase):
	def test_it_waits_for_the_first_day_and_names_it(self):
		for today, passed, code, detail in (
			(date(2029, 12, 31), False, "not_yet", "2030-01-01"),
			(date(2030, 1, 1), True, "started", ""),
			(date(2031, 1, 1), True, "started", ""),
		):
			with self.subTest(today=today):
				result = mailing.started(built(), today)
				self.assertEqual(
					(result.passed, result.reason.code, result.reason.detail), (passed, code, detail)
				)
		self.assertEqual(
			mailing.started(built(not_before="soon"), date(2030, 1, 1)).reason.code, "start_unknown"
		)

	def test_each_reason_of_the_site_reads_as_a_sentence(self):
		for code in (*mailing.STARTED_SENTENCES, *mailing.READY_SENTENCES):
			with self.subTest(code=code):
				self.assertIsInstance(mailing.explain(code, "x"), Sentence)
		self.assertEqual(set(mailing.READY_PROBLEMS) | {"ready"}, set(mailing.READY_SENTENCES))


class CheckTest(TestCase):
	def test_a_complete_preview_passes_and_the_first_blocker_is_the_reason(self):
		passed = mailing.complete(FACTS, built())
		self.assertEqual((passed.passed, passed.reason.code), (True, "delivery_complete"))
		failed = mailing.complete(FACTS, built(target=None, rule=None))
		self.assertEqual((failed.passed, failed.reason.code), (False, "target_missing"))

	def test_a_preview_that_does_not_read_fails(self):
		for preview in ({}, built() | {"blockers": "x"}, built() | {"file": None}, built() | {"target": ""}):
			with self.subTest(preview=preview):
				result = mailing.complete(FACTS, preview)
				self.assertEqual((result.passed, result.reason.code), (False, "delivery_incomplete"))


class ViewTest(TestCase):
	def test_the_file_the_target_what_it_counts_as_and_the_day(self):
		view = mailing.describe(built())
		self.assertIsInstance(view, ProposalView)
		self.assertEqual(view.what.text, sending.WHAT)
		self.assertIsInstance(view.what.values["file"], Reference)
		self.assertEqual(
			[(sentence.text, dict(sentence.values)) for sentence in view.why],
			[(mailing.AS_SOURCE, {"source": "INV-0001"}), (mailing.FROM_DAY, {"day": "2030-01-01"})],
		)

	def test_what_is_missing_is_said_below(self):
		view = mailing.describe(built(target=None, file_fact="empty", source_fact=None, not_before=None))
		self.assertEqual(
			(view.what.values["file"], view.what.values["target"]),
			(Term(sending.NO_FILE), Term(sending.NO_TARGET)),
		)
		self.assertEqual(
			[sentence.text for sentence in view.why],
			[
				mailing.AS_CONTENT,
				*(mailing.SENTENCES[code] for code in ("target_missing", "file_unknown", "start_invalid")),
			],
		)


class ErrorTest(TestCase):
	def test_an_error_is_named_without_the_address_or_the_text_of_the_server(self):
		address = "inbox@example.net"
		cases = {
			smtplib.SMTPRecipientsRefused(
				{address: (550, f"{address} unknown".encode())}
			): "SMTPRecipientsRefused 550",
			smtplib.SMTPSenderRefused(553, address.encode(), address): "SMTPSenderRefused 553",
			smtplib.SMTPDataError(552, address.encode()): "SMTPDataError 552",
			ConnectionRefusedError(address): "ConnectionRefusedError",
			smtplib.SMTPRecipientsRefused({}): "SMTPRecipientsRefused",
		}
		for error, text in cases.items():
			with self.subTest(text=text):
				self.assertEqual(mailing.error_name(error), text)


MADE = datetime(2030, 1, 2, 9, 0)
SETTLING = {"by": "reviewer@example.com", "at": "2030-01-02 10:00:00", "reason": "asked the recipient"}


def mark(state: str = "sending", **changes) -> str:
	values = {"target": "TARGET-1", "file": "FILE-1", "source": "INV-0001", "rule_key": "invoice.mail"}
	return mailing.mark(state, **(values | changes))


class MarkTest(TestCase):
	def test_a_mark_holds_where_what_and_how_far_and_reads_back(self):
		self.assertEqual(
			mailing.read_mark(mark()),
			{
				"state": "sending",
				"target": "TARGET-1",
				"file": "FILE-1",
				"source": "INV-0001",
				"rule": "invoice.mail",
				"settled": [],
			},
		)

	def test_a_mark_that_does_not_read_counts_as_one_whose_end_is_not_known(self):
		for text in ("", "x", "[]", None, '{"state": "other"}'):
			with self.subTest(text=text):
				self.assertEqual(mailing.read_mark(text), {"state": "sending", "settled": []})

	def test_only_the_known_states_can_be_written(self):
		with self.assertRaises(ValueError):
			mark("done")


class SettleTest(TestCase):
	def test_a_person_says_it_arrived_or_releases_it_with_who_when_and_why(self):
		for arrived, state in ((True, "sent"), (False, "released")):
			with self.subTest(arrived=arrived):
				found = mailing.read_mark(mailing.settle(mark(), arrived, **SETTLING))
				self.assertEqual((found["state"], found["source"]), (state, "INV-0001"))
				self.assertEqual(found["settled"], [{"arrived": arrived, **SETTLING}])

	def test_what_was_settled_stays_when_it_is_sent_again(self):
		released = mailing.settle(mark(), False, **SETTLING)
		for state in ("sending", "sent"):
			with self.subTest(state=state):
				found = mailing.read_mark(mailing.follow(released, mark(state, file="FILE-2")))
				self.assertEqual((found["state"], found["file"], len(found["settled"])), (state, "FILE-2", 1))
		twice = mailing.settle(mailing.follow(released, mark()), True, **SETTLING)
		self.assertEqual([item["arrived"] for item in mailing.read_mark(twice)["settled"]], [False, True])

	def test_only_a_mail_whose_end_is_not_known_can_be_settled(self):
		now = MADE + timedelta(hours=1)
		self.assertIsNone(mailing.settle_problem(mark(), MADE, now))
		self.assertEqual(mailing.settle_problem(mark("sent"), MADE, now), "settled_already")
		released = mailing.settle(mark(), False, **SETTLING)
		self.assertEqual(mailing.settle_problem(released, MADE, now), "settled_already")
		self.assertEqual(mailing.settle_problem(None, None, now), "settled_already")
		with self.assertRaises(ValueError):
			mailing.settle(released, True, **SETTLING)

	def test_a_mail_that_may_still_be_on_its_way_out_is_not_settled_yet(self):
		for minutes, problem in ((0, "still_sending"), (14, "still_sending"), (15, None)):
			with self.subTest(minutes=minutes):
				self.assertEqual(
					mailing.settle_problem(mark(), MADE, MADE + timedelta(minutes=minutes)), problem
				)

	def test_each_problem_has_words(self):
		self.assertEqual(set(mailing.SETTLE_PROBLEMS), {"settled_already", "still_sending"})


class TextsTest(TestCase):
	def test_every_text_is_listed_for_the_translation(self):
		listed = set(mailing.TEXTS)
		for name, value in vars(mailing).items():
			if name.isupper() and isinstance(value, str) and " " in value and name not in ("NOT_IN_A_NAME",):
				with self.subTest(name=name):
					self.assertIn(value, listed)
		self.assertLessEqual({*mailing.SENTENCES.values(), *mailing.SETTLE_PROBLEMS.values()}, listed)
