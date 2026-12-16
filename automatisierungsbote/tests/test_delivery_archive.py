"""What the delivery pack asks an archive about a file, without Frappe: the parameters of a rule, what is missing in
them, and what an answer means: the file is due, it is not, or why that is not known. Every value is invented."""

import hashlib
from datetime import UTC, datetime
from unittest import TestCase

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.registry import ParameterType
from automatisierungsbote.packs.delivery import archive, mailing

DIGEST = hashlib.sha256(b"original").hexdigest()
OTHER = "0" * 64
FACTS = {"file": "FILE-1", "file_digest": DIGEST, "file_kind": "pdf"}
PARAMETERS = {
	"archive": "ARCHIVE-1",
	"archive_path": "api/documents/",
	"archive_field": "checksum",
	"archive_file": "api/documents/{id}/download/",
	"archive_since": "2030-01-01T08:00:00+01:00",
}


def built(digest=DIGEST, **changes):
	parameters = {key: value for key, value in (PARAMETERS | changes).items() if value is not None}
	return archive.build(digest, parameters)


def answer(added: str = "2030-01-02T09:30:00Z", count: int = 1) -> dict:
	return {
		"count": count,
		"results": [{"id": 7, "added": added, "versions": [{"checksum": DIGEST}]}] * count,
	}


class BuildTest(TestCase):
	def test_without_an_archive_nothing_is_asked(self):
		for value in (None, ""):
			with self.subTest(value=value):
				self.assertEqual(built(archive=value), (None, []))

	def test_the_question_names_where_what_and_since_when(self):
		self.assertEqual(
			built(archive_left_out=[OTHER], archive_taken_in=[DIGEST.upper(), " "]),
			(
				{
					"target": "ARCHIVE-1",
					"path": "api/documents/",
					"field": "checksum",
					"file": "api/documents/{id}/download/",
					"since": "2030-01-01T08:00:00+01:00",
					"left_out": [OTHER],
					"taken_in": [DIGEST],
					"digest": DIGEST,
				},
				[],
			),
		)

	def test_what_is_missing_or_cannot_be_asked_is_a_problem(self):
		cases = (
			({"archive_path": None}, ("archive_path_invalid", "")),
			({"archive_path": "../x"}, ("archive_path_invalid", "../x")),
			({"archive_field": None}, ("archive_field_invalid", "")),
			({"archive_field": "a&b"}, ("archive_field_invalid", "a&b")),
			({"archive_file": "x/{name}/"}, ("archive_file_invalid", "x/{name}/")),
			({"archive_file": "x/y/"}, ("archive_file_invalid", "x/y/")),
			({"archive_file": "../{id}"}, ("archive_file_invalid", "../{id}")),
			({"archive_since": None}, ("archive_since_invalid", "")),
			({"archive_since": "2030-01-01T08:00:00"}, ("archive_since_invalid", "2030-01-01T08:00:00")),
			({"archive_since": "soon"}, ("archive_since_invalid", "soon")),
			({"archive_left_out": ["x"]}, ("archive_list_invalid", "archive_left_out")),
			({"archive_taken_in": "x"}, ("archive_list_invalid", "archive_taken_in")),
		)
		for changes, problem in cases:
			with self.subTest(changes=changes):
				self.assertEqual(built(**changes)[1], [problem])
		self.assertEqual((built(digest=None)[0]["digest"], built(digest=None)[1]), (None, []))

	def test_the_path_of_the_file_is_not_needed_for_what_is_sent_as_it_is(self):
		self.assertEqual((built(archive_file=None)[0]["file"], built(archive_file=None)[1]), (None, []))

	def test_where_the_file_of_a_document_is_handed_out(self):
		self.assertEqual(archive.file_path(built()[0], "7"), "api/documents/7/download/")
		self.assertIsNone(archive.file_path(built(archive_file=None)[0], "7"))
		self.assertIsNone(archive.file_path(built()[0], "../7"))

	def test_a_check_that_asks_nothing_passes_only_where_no_archive_is_named(self):
		self.assertTrue(archive.refusal("archive_not_used").passed)
		self.assertFalse(archive.refusal("archive_target_unusable").passed)

	def test_the_parameters(self):
		self.assertEqual(
			[(item.key, item.type) for item in archive.PARAMETERS],
			[
				("archive", ParameterType.LINK),
				("archive_path", ParameterType.TEXT),
				("archive_field", ParameterType.TEXT),
				("archive_file", ParameterType.TEXT),
				("archive_since", ParameterType.TEXT),
				("archive_left_out", ParameterType.LINES),
				("archive_taken_in", ParameterType.LINES),
			],
		)
		self.assertTrue(all(item.help for item in archive.PARAMETERS))


class JudgeTest(TestCase):
	def judge(self, payload, **changes):
		result = archive.judge(built(**changes)[0], payload)
		return result.passed, result.reason.code, result.reason.detail

	def test_a_document_the_archive_took_in_since_the_moment_is_due(self):
		self.assertEqual(self.judge(answer()), (True, "archive_due", ""))
		self.assertEqual(self.judge(answer("2030-01-01T07:00:00Z")), (True, "archive_due", ""))

	def test_an_older_one_is_not_also_when_its_file_is_new_here(self):
		self.assertEqual(self.judge(answer("2029-06-01T10:00:00Z")), (False, "archive_not_due", "2029-06-01"))

	def test_an_older_one_taken_in_by_name_is_due_and_one_left_out_never(self):
		old = answer("2029-06-01T10:00:00Z")
		self.assertEqual(self.judge(old, archive_taken_in=[DIGEST])[:2], (True, "archive_due"))
		for payload in (old, answer()):
			with self.subTest(payload=payload):
				self.assertEqual(
					self.judge(payload, archive_left_out=[DIGEST], archive_taken_in=[DIGEST])[:2],
					(False, "archive_left_out"),
				)

	def test_not_found_several_and_unreadable_are_reasons_of_their_own(self):
		for payload, code in (
			({"count": 0, "results": []}, "archive_none"),
			(answer(count=2), "archive_several"),
			({"detail": "x"}, "archive_unreadable"),
			({"count": 1, "results": [{"id": 7, "added": "2030-01-02T09:30:00Z"}]}, "archive_other"),
		):
			with self.subTest(code=code):
				self.assertEqual(self.judge(payload)[:2], (False, code))

	def test_only_an_archive_that_did_not_answer_passes_by_itself(self):
		for status, code in (
			(None, "archive_unreachable"),
			(429, "archive_unreachable"),
			(500, "archive_unreachable"),
			(503, "archive_unreachable"),
			(401, "archive_refused"),
			(403, "archive_refused"),
			(404, "archive_refused"),
			(302, "archive_refused"),
		):
			with self.subTest(status=status):
				result = archive.unanswered(status)
				self.assertEqual((result.passed, result.reason.code), (False, code))
		self.assertEqual(archive.unanswered(403).reason.detail, "HTTP 403")
		self.assertEqual(archive.unanswered(None).reason.detail, "")
		self.assertIn("by itself", archive.SENTENCES["archive_unreachable"])
		self.assertNotIn("by itself", archive.SENTENCES["archive_none"])

	def test_each_reason_reads_as_a_sentence(self):
		for code in archive.SENTENCES:
			with self.subTest(code=code):
				self.assertIsInstance(archive.explain(code, "x"), Sentence)
		self.assertIsNone(archive.explain("unknown", ""))


class ActionTest(TestCase):
	def test_the_preview_of_the_mail_holds_the_question_and_its_problems(self):
		parameters = {
			"target": "TARGET-1",
			"file_fact": "file",
			"not_before": "2030-01-01",
			"rule": {"key": "receipt.mail"},
		}
		facts = FACTS
		preview = mailing.build(facts, parameters | PARAMETERS)
		self.assertEqual((preview["archive"]["digest"], preview["blockers"]), (DIGEST, []))
		self.assertIsNone(mailing.build(facts, parameters)["archive"])
		broken = mailing.build(facts, parameters | PARAMETERS | {"archive_since": "soon"})
		self.assertEqual(broken["blockers"], [{"code": "archive_since_invalid", "detail": "soon"}])
		self.assertEqual(mailing.complete(facts, broken).reason.code, "archive_since_invalid")
		self.assertIsInstance(mailing.explain("archive_since_invalid", "soon"), Sentence)

	def test_the_day_is_shown_in_utc_so_that_it_never_changes(self):
		late = archive.judge(built()[0], answer(datetime(2029, 12, 31, 23, 30, tzinfo=UTC).isoformat()))
		self.assertEqual(late.reason.detail, "2029-12-31")
