"""The delivery pack without a bench: the action that sends a file of a case to a delivery target over HTTP, what its
preview holds, the placeholders of its path and form fields, the boundary of the target's base URL a path stays
below, the key that makes a delivery idempotent, the short retry when nothing reached the target, the note on the
answer, its check and how a person reads it. Every name, address and value is invented."""

import hashlib
from datetime import date, datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.display import Formatter, ProposalView, Reference, Sentence, Term, render, text
from automatisierungsbote.core.registry import Kind, ParameterType, Registry
from automatisierungsbote.packs import delivery
from automatisierungsbote.packs.delivery import delivery_site, sending
from automatisierungsbote.packs.delivery.sending import (
	Answer,
	NotDelivered,
	SendFailed,
	build,
	complete,
	deliver,
	describe,
	explain,
	failure,
	form_fields,
	idempotency_key,
	join_url,
	note,
	path_problem,
	render_text,
	thaw,
	within,
)

FILE = "0a1b2c3d4e"
TARGET = "f9e8d7c6b5"
BASE = "https://archive.example.com"
FORMATTER = Formatter()
FACTS = {
	"statement_file": FILE,
	"statement_date": date(2026, 11, 30),
	"account_name": "Example Giro",
	"amount": Decimal("12.50"),
	"count": 3,
	"closed": True,
	"moment": datetime(2026, 11, 30, 8, 15),
	"empty": " ",
	"listed": ["a", "b"],
}
RULE = {"key": "bank.statements", "version": 1, "company": "Example GmbH"}
PARAMETERS = {
	"target": TARGET,
	"file_fact": "statement_file",
	"path": "api/documents/post_document/",
	"fields": "title: Statement {account_name} {statement_date}\n\ncreated: {statement_date}",
	"rule": RULE,
}
PREVIEW = {
	"action": sending.SEND_FILE,
	"target": TARGET,
	"file": FILE,
	"file_field": "file",
	"path": "api/documents/post_document/",
	"fields": [["title", "Statement Example Giro 2026-11-30"], ["created", "2026-11-30"]],
	"rule_key": "bank.statements",
	"blockers": [],
}


def blockers(**changes) -> list[dict[str, str]]:
	return build(FACTS, PARAMETERS | changes)["blockers"]


class DeclarationsTest(TestCase):
	def setUp(self):
		self.registry = Registry()
		delivery.register(self.registry)

	def test_the_pack_declares_two_actions_with_a_check_each_and_the_trigger_of_its_folder(self):
		self.assertEqual((delivery.NAME, delivery.TITLE), ("delivery", "Delivery"))
		self.assertEqual(self.registry.names(Kind.ACTION), ("delivery.send_file", "delivery.send_mail"))
		self.assertEqual(
			self.registry.names(Kind.CHECK),
			(
				"delivery.archived",
				"delivery.complete",
				"delivery.mail_complete",
				"delivery.ready",
				"delivery.started",
			),
		)
		self.assertEqual(self.registry.names(Kind.TRIGGER), ("delivery.file_placed",))
		self.assertEqual({entry.pack for entry in self.registry.entries()}, {"delivery"})
		self.assertEqual(self.registry.problems(), ())
		self.assertEqual(self.registry.checks_for("delivery.send_file")[0].name, "delivery.complete")
		self.assertEqual(
			{check.name for check in self.registry.checks_for("delivery.send_mail")},
			{"delivery.mail_complete", "delivery.archived", "delivery.ready", "delivery.started"},
		)
		self.assertEqual(
			self.registry.final_reasons(),
			{
				"delivery.archived": ("archive_not_due", "archive_left_out"),
				"delivery.mail_complete": ("kind_not_sent",),
				"delivery.ready": ("sent_before", "unsettled"),
			},
		)
		self.assertEqual(self.registry.waiting_reasons(), {"delivery.started": "not_yet"})
		self.assertTrue(self.registry.action("delivery.send_mail").fresh_facts)

	def test_the_action_sends_and_posts_nothing_so_it_is_not_compared(self):
		action = self.registry.action("delivery.send_file")
		self.assertFalse(action.posts)
		self.assertFalse(action.compared)
		self.assertIsNone(action.draft)
		self.assertEqual(action.title, "Send File via HTTP")
		self.assertEqual(action.summary, sending.SUMMARY)
		self.assertIs(action.build, build)
		self.assertIs(action.describe, describe)
		self.assertIs(action.execute, delivery_site.send_file)
		self.assertIs(action.undo, delivery_site.undo)

	def test_the_parameters_name_the_target_the_fact_of_the_file_the_path_and_the_fields(self):
		action = self.registry.action("delivery.send_file")
		self.assertEqual(
			[(item.key, item.type) for item in action.parameters],
			[
				("target", ParameterType.LINK),
				("file_fact", ParameterType.TEXT),
				("file_field", ParameterType.TEXT),
				("path", ParameterType.TEXT),
				("fields", ParameterType.TEXT),
			],
		)
		target, file_fact, file_field, path, fields = action.parameters
		self.assertEqual(target.document_type, "Automation Delivery Target")
		self.assertEqual(file_fact.fact_document_type, "File")
		self.assertEqual(
			[item.trigger_facts for item in action.parameters], [False, False, False, True, True]
		)
		self.assertEqual(
			[item.key for item in action.parameters if item.rule_only], ["target", "file_fact", "path"]
		)
		self.assertIsNone(file_field.fact_document_type)
		self.assertEqual((path.placeholders, fields.placeholders), ((), ()))


class BuildTest(TestCase):
	def test_the_preview_names_the_target_the_file_the_path_and_the_fields_with_the_facts_put_in(self):
		self.assertEqual(build(FACTS, PARAMETERS), PREVIEW)
		self.assertEqual(freeze(build(FACTS, PARAMETERS)), freeze(PREVIEW))

	def test_the_field_of_the_file_and_a_path_and_fields_that_are_not_given(self):
		preview = build(
			FACTS, {"target": TARGET, "file_fact": "statement_file", "file_field": "document", "rule": RULE}
		)
		self.assertEqual((preview["file_field"], preview["path"], preview["fields"]), ("document", "", []))
		self.assertEqual(preview["blockers"], [])

	def test_a_value_is_written_as_the_target_reads_it(self):
		preview = build(
			FACTS, PARAMETERS | {"fields": "a: {amount}\nb: {count}\nc: {closed}\nd: {moment}\ne: x:{count}"}
		)
		self.assertEqual(
			preview["fields"],
			[["a", "12.5"], ["b", "3"], ["c", "true"], ["d", "2026-11-30T08:15:00"], ["e", "x:3"]],
		)
		self.assertEqual(
			build(FACTS | {"closed": False}, PARAMETERS | {"fields": "c: {closed}"})["fields"],
			[["c", "false"]],
		)

	def test_what_is_missing_keeps_it_from_being_certain(self):
		self.assertEqual(blockers(target=None), [{"code": "target_missing", "detail": ""}])
		self.assertEqual(blockers(file_fact=""), [{"code": "file_fact_missing", "detail": ""}])
		self.assertEqual(blockers(file_fact="empty"), [{"code": "file_unknown", "detail": "empty"}])
		self.assertEqual(blockers(file_fact="unknown"), [{"code": "file_unknown", "detail": "unknown"}])
		self.assertEqual(blockers(file_fact="count"), [{"code": "file_unknown", "detail": "count"}])
		self.assertEqual(blockers(rule=None), [{"code": "rule_unknown", "detail": ""}])
		self.assertEqual(blockers(rule={"key": ""}), [{"code": "rule_unknown", "detail": ""}])

	def test_a_placeholder_whose_fact_is_not_known_keeps_it_from_being_certain(self):
		self.assertEqual(
			blockers(path="api/{unknown}/{empty}/{listed}/{unknown}"),
			[{"code": "fact_missing", "detail": "unknown, empty, listed"}],
		)
		self.assertEqual(blockers(fields="title: {unknown}"), [{"code": "fact_missing", "detail": "unknown"}])
		self.assertEqual(build(FACTS, PARAMETERS | {"path": "{unknown}"})["path"], "")

	def test_a_path_or_field_that_cannot_be_sent_keeps_it_from_being_certain(self):
		self.assertEqual(blockers(path="../admin"), [{"code": "path_invalid", "detail": "../admin"}])
		self.assertEqual(
			blockers(path="{account_name}"), [{"code": "path_invalid", "detail": "Example Giro"}]
		)
		self.assertEqual(blockers(path="a{b"), [{"code": "brace_invalid", "detail": "a{b"}])
		self.assertEqual(
			blockers(fields="title Statement\n: x\nfine: yes\nbad name: x\nb: }"),
			[
				{"code": "field_invalid", "detail": "title Statement"},
				{"code": "field_invalid", "detail": ": x"},
				{"code": "field_invalid", "detail": "bad name: x"},
				{"code": "brace_invalid", "detail": "}"},
			],
		)
		self.assertEqual(
			blockers(file_field="my file"), [{"code": "file_field_invalid", "detail": "my file"}]
		)
		self.assertEqual(
			blockers(path=5, fields=["a: b"], file_field=7),
			[
				{"code": "file_field_invalid", "detail": "7"},
				{"code": "path_invalid", "detail": "5"},
				{"code": "field_invalid", "detail": "['a: b']"},
			],
		)

	def test_every_blocker_has_a_sentence(self):
		codes = {
			"target_missing",
			"file_fact_missing",
			"file_unknown",
			"rule_unknown",
			"fact_missing",
			"path_invalid",
			"brace_invalid",
			"field_invalid",
			"file_field_invalid",
		}
		self.assertEqual(set(sending.SENTENCES) - {"delivery_complete", "delivery_incomplete"}, codes)


class RenderTest(TestCase):
	def test_each_placeholder_is_replaced_by_its_fact(self):
		self.assertEqual(render_text("{account_name}/{count}", FACTS), ("Example Giro/3", None))
		self.assertEqual(render_text("plain", FACTS), ("plain", None))

	def test_a_brace_of_its_own_or_a_fact_that_is_not_known_is_no_text(self):
		self.assertEqual(render_text("a}b", FACTS), (None, ("brace_invalid", "a}b")))
		self.assertEqual(render_text("{}", FACTS), (None, ("fact_missing", "")))

	def test_form_fields_are_lines_of_a_name_and_a_value(self):
		self.assertEqual(
			form_fields(" tags : 7 \n\n x.y[0]: {count}", FACTS), ([["tags", "7"], ["x.y[0]", "3"]], [])
		)
		self.assertEqual(form_fields("", FACTS), ([], []))


class PathTest(TestCase):
	def test_a_relative_path_below_the_base_url(self):
		for path in ("", "api/documents/", "a/b.c/d", "files/%20x", "a/b:c", "a-b_c~d/"):
			with self.subTest(path=path):
				self.assertIsNone(path_problem(path))

	def test_a_path_that_could_leave_the_base_url_is_refused(self):
		for path in (
			"/api",
			"../x",
			"a/../b",
			"a/./b",
			".",
			"..",
			"a//b",
			"http://evil.example.com/",
			"https:x",
			"mailto:x",
			"a\\b",
			"a b",
			"a\nb",
			"a?x=1",
			"a#f",
			"%2e%2e/x",
			"a%2Fb",
			"a%5cb",
		):
			with self.subTest(path=path):
				self.assertEqual(path_problem(path), "path_invalid")


class JoinTest(TestCase):
	def test_the_path_is_put_below_the_path_of_the_base_url(self):
		for base, path, url in (
			(BASE, "api/documents/", f"{BASE}/api/documents/"),
			(BASE, "", f"{BASE}/"),
			(f"{BASE}/", "api", f"{BASE}/api"),
			(f"{BASE}/base", "api/", f"{BASE}/base/api/"),
			(f"{BASE}/base/", "api/", f"{BASE}/base/api/"),
			("http://archive:8000", "x", "http://archive:8000/x"),
			("https://[2001:db8::1]:8443/api", "x", "https://[2001:db8::1]:8443/api/x"),
			("HTTPS://Archive.Example.com", "x", "https://Archive.Example.com/x"),
		):
			with self.subTest(base=base, path=path):
				self.assertEqual(join_url(base, path), url)
				self.assertTrue(within(base, url))

	def test_no_address_for_a_path_or_base_url_that_is_not_one(self):
		self.assertIsNone(join_url(BASE, "../x"))
		self.assertIsNone(join_url("ftp://archive.example.com", "x"))
		self.assertIsNone(join_url("", "x"))

	def test_an_address_is_below_the_base_url_only_at_its_boundary(self):
		base = f"{BASE}/base"
		self.assertTrue(within(base, f"{BASE}/base/x"))
		self.assertTrue(within(base, "https://archive.example.com:443/base/x"))
		self.assertTrue(within("http://archive.example.com", "http://archive.example.com:80/x"))
		for url in (
			"https://archive.example.com.evil.example.com/base/x",
			"https://evil.example.com/base/x",
			"https://archive.example.com:444/base/x",
			"http://archive.example.com/base/x",
			f"{BASE}/basement/x",
			f"{BASE}/base",
			f"{BASE}/base/../x",
			f"{BASE}/base/./x",
			f"{BASE}/base//x",
			f"{BASE}/base/x?y=1",
			f"{BASE}/base/x#y",
			"https://user@archive.example.com/base/x",
			f"{BASE}/base/a b",
			"https://[::1/base/x",
			"https://archive.example.com:99999/base/x",
		):
			with self.subTest(url=url):
				self.assertFalse(within(base, url))
		self.assertFalse(within("ftp://archive.example.com", "ftp://archive.example.com/x"))


class IdempotencyTest(TestCase):
	def test_the_key_follows_the_rule_and_the_content_of_the_file(self):
		key = idempotency_key("bank.statements", b"%PDF-1.7 example")
		content = hashlib.sha256(b"%PDF-1.7 example").hexdigest()
		self.assertEqual(key, hashlib.sha256(f"bank.statements\n{content}".encode()).hexdigest())
		self.assertEqual(key, idempotency_key("bank.statements", b"%PDF-1.7 example"))
		self.assertNotEqual(key, idempotency_key("bank.other", b"%PDF-1.7 example"))
		self.assertNotEqual(key, idempotency_key("bank.statements", b"%PDF-1.7 other"))


class Target:
	"""A target that answers in turn with what it is given; an exception is raised."""

	def __init__(self, *outcomes):
		self.outcomes, self.calls = list(outcomes), 0

	def __call__(self):
		self.calls += 1
		outcome = self.outcomes.pop(0)
		if isinstance(outcome, Exception):
			raise outcome
		return outcome


class DeliverTest(TestCase):
	def setUp(self):
		self.slept = []

	def deliver(self, target):
		return deliver(target, self.slept.append)

	def test_an_answer_of_success_is_returned_at_once(self):
		target = Target(Answer(201, b'"task-1"'))
		self.assertEqual(self.deliver(target), Answer(201, b'"task-1"'))
		self.assertEqual((target.calls, self.slept), (1, []))

	def test_it_is_tried_again_after_a_pause_only_while_nothing_reached_the_target(self):
		target = Target(NotDelivered("ConnectTimeout"), Answer(503), Answer(429), Answer(200))
		self.assertEqual(self.deliver(target), Answer(200))
		self.assertEqual((target.calls, self.slept), (4, [2, 5, 10]))

	def test_after_the_last_try_it_fails_with_why(self):
		target = Target(*(NotDelivered("ConnectTimeout"),) * 4)
		with self.assertRaises(SendFailed) as failed:
			self.deliver(target)
		self.assertEqual(
			(failed.exception.code, failed.exception.detail, failed.exception.tries),
			("not_reached", "ConnectTimeout", 4),
		)
		self.assertEqual(self.slept, [2, 5, 10])
		with self.assertRaises(SendFailed) as busy:
			deliver(Target(*(Answer(503),) * 4), self.slept.append)
		self.assertEqual((busy.exception.code, busy.exception.detail), ("busy", "503"))

	def test_another_answer_is_not_tried_again(self):
		for status in (400, 401, 404, 302, 500, 502, 504):
			with self.subTest(status=status):
				target = Target(Answer(status), Answer(201))
				with self.assertRaises(SendFailed) as failed:
					deliver(target, self.slept.append)
				self.assertEqual((failed.exception.code, failed.exception.detail), ("refused", str(status)))
				self.assertEqual((target.calls, self.slept), (1, []))

	def test_a_failure_after_the_file_may_have_left_is_not_tried_again(self):
		target = Target(SendFailed("uncertain", "ReadTimeout"), Answer(201))
		with self.assertRaises(SendFailed) as failed:
			self.deliver(target)
		self.assertEqual((failed.exception.code, failed.exception.tries), ("uncertain", 1))
		self.assertEqual((target.calls, self.slept), (1, []))


class FailureTest(TestCase):
	def test_each_failure_says_the_file_may_have_arrived(self):
		for code in ("not_reached", "busy", "refused", "uncertain"):
			with self.subTest(code=code):
				template, values = failure(SendFailed(code, "detail", 4))
				self.assertIn("may have arrived", template)
				self.assertEqual(values, (4, "detail"))
				self.assertIn(template, sending.TEXTS)


class NoteTest(TestCase):
	def test_the_note_names_the_status_and_the_id_the_target_returns(self):
		self.assertEqual(note(Answer(201, b'"task-1"'), None), (sending.NOTE_ID, (201, "task-1")))
		self.assertEqual(
			note(Answer(200, b'{"id": 42, "x": 1}'), "Token example-0001"), (sending.NOTE_ID, (200, "42"))
		)
		self.assertEqual(note(Answer(201, b'{"id": " a-1 "}'), None), (sending.NOTE_ID, (201, "a-1")))

	def test_without_an_id_that_can_be_shown_the_note_names_the_status_only(self):
		for body in (
			b"",
			b"not json",
			b"\xff",
			b"[1]",
			b'{"id": true}',
			b'{"id": 1.5}',
			b'{"id": ""}',
			b'{"other": 1}',
			b'"a\\nb"',
			('"' + "x" * 201 + '"').encode(),
		):
			with self.subTest(body=body):
				self.assertEqual(note(Answer(201, body), None), (sending.NOTE, (201,)))

	def test_an_id_that_holds_the_secret_or_is_part_of_it_is_never_shown(self):
		secret = "Token example-secret-0001"  # noqa: S105  invented data, not secrets
		for body in (b'"Token example-secret-0001"', b'"example-secret"', b'"x Token example-secret-0001 y"'):
			with self.subTest(body=body):
				self.assertEqual(note(Answer(201, body), secret), (sending.NOTE, (201,)))


class CheckTest(TestCase):
	def test_a_complete_preview_passes(self):
		result = complete({}, PREVIEW)
		self.assertTrue(result.passed)
		self.assertEqual(result.reason.code, "delivery_complete")

	def test_the_first_blocker_is_the_reason(self):
		result = complete({}, build(FACTS, PARAMETERS | {"target": None, "file_fact": ""}))
		self.assertFalse(result.passed)
		self.assertEqual((result.reason.code, result.reason.detail), ("target_missing", ""))

	def test_a_preview_that_does_not_read_fails(self):
		for preview in (
			{},
			PREVIEW | {"blockers": None},
			PREVIEW | {"blockers": ["x"]},
			PREVIEW | {"file": None},
		):
			with self.subTest(preview=preview):
				result = complete({}, preview)
				self.assertEqual((result.passed, result.reason.code), (False, "delivery_incomplete"))

	def test_each_reason_reads_as_a_sentence(self):
		self.assertEqual(
			render(explain("fact_missing", "unknown"), FORMATTER),
			"Facts the path or the form fields use are not known: unknown.",
		)
		self.assertIsNone(explain("made_up", ""))
		for code in sending.SENTENCES:
			with self.subTest(code=code):
				self.assertNotIn("{", render(explain(code, "x"), FORMATTER))


class ViewTest(TestCase):
	def test_what_is_sent_where_with_which_fields(self):
		view = describe(PREVIEW)
		self.assertIsInstance(view, ProposalView)
		self.assertEqual(
			view.what,
			Sentence(
				sending.WHAT,
				{
					"file": Reference(FILE, (("File", "name"),), titled=True),
					"target": Reference(TARGET, (("Automation Delivery Target", "name"),), titled=True),
				},
			),
		)
		self.assertEqual(view.headline, view.what)
		self.assertEqual(render(view.what, FORMATTER), f"the file {FILE} to {TARGET}")
		self.assertEqual(
			[render(item, FORMATTER) for item in view.why],
			[
				"The file goes in the form field file to api/documents/post_document/ below the base URL of the "
				"target.",
				"Form fields: title: Statement Example Giro 2026-11-30; created: 2026-11-30.",
			],
		)
		self.assertEqual(view.why_states, ("info", "info"))
		self.assertIsNone(view.voucher)

	def test_without_a_path_fields_file_or_target(self):
		view = describe(build({}, {"file_field": "document"}))
		self.assertEqual(render(view.what, FORMATTER), "the file no file to no target")
		self.assertEqual(view.what.values["file"], Term(sending.NO_FILE))
		self.assertEqual(
			[render(item, FORMATTER) for item in view.why],
			[
				"The file goes in the form field document to the base URL of the target.",
				"No other form fields are sent.",
				"No delivery target is chosen.",
				"The rule names no fact that holds the file.",
				"The rule this was built for is not known.",
			],
		)
		self.assertEqual(view.why_states, ("info", "info", "failed", "failed", "failed"))

	def test_what_does_not_read_is_left_out(self):
		view = describe(
			{
				"fields": [["a"], "b", ["c", "d"]],
				"blockers": ["x", {"code": "made_up"}],
				"path": 5,
				"file_field": 1,
			}
		)
		self.assertEqual(
			[render(item, FORMATTER) for item in view.why],
			["The file goes in the form field file to the base URL of the target.", "Form fields: c: d."],
		)

	def test_the_preview_holds_no_secret_and_no_header(self):
		self.assertEqual(
			set(PREVIEW), {"action", "target", "file", "file_field", "path", "fields", "rule_key", "blockers"}
		)
		self.assertNotIn("secret", text(describe(PREVIEW).what, FORMATTER).lower())


class ThawTest(TestCase):
	def test_a_frozen_preview_is_plain_again(self):
		self.assertEqual(thaw(freeze(PREVIEW)), PREVIEW)


class TextsTest(TestCase):
	def test_every_text_is_listed_for_the_translation(self):
		for value in (
			sending.TITLE,
			sending.SUMMARY,
			sending.CHECK_TITLE,
			sending.WHAT,
			sending.NO_FILE,
			sending.NO_TARGET,
			sending.TO_PATH,
			sending.TO_BASE,
			sending.WITH_FIELDS,
			sending.NO_FIELDS,
			sending.NOTE,
			sending.NOTE_ID,
			sending.INCOMPLETE,
			sending.TARGET_UNUSABLE,
			sending.OUTSIDE_TARGET,
			sending.SENT_BEFORE,
			sending.SECRET_MISSING,
			sending.UNDO_REFUSED,
			*sending.SENTENCES.values(),
			*sending.FAILURES.values(),
		):
			with self.subTest(text=value):
				self.assertIn(value, sending.TEXTS)
