"""The engine on a site, with the test pack's trigger on submitted Bank Transactions: the hook that enqueues an
evaluation and never fails a submit, the job that evaluates a transaction as the acting user and records one
decision per evaluation, each mode, what happens when a pack fails, the evaluation again, the sweep, the comparison
of shadow decisions, the methods of the desk and what the log holds.

Every Bank Transaction here is invented, has no bank account and is never reconciled. No job reaches a queue: the
tests replace frappe.enqueue and run the job themselves."""

import json
import logging
import threading
from contextlib import contextmanager
from dataclasses import replace
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from automatisierungsbote import decisions, engine, rules, site_registry
from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.evaluation import StepFailed
from automatisierungsbote.core.jobs import ATTEMPT_LIMIT, job_limits, question_seconds
from automatisierungsbote.core.questions import TIMEOUT_LIMIT
from automatisierungsbote.core.registry import MAX_READINGS, Reading, Registry
from automatisierungsbote.guard import writing
from automatisierungsbote.tests import helpers, pack
from automatisierungsbote.tests.helpers import COMPANY, OTHER_COMPANY, as_user, make_rule, user

setUpModule, tearDownModule = helpers.site_guard()

DECISION = "Automation Decision"
RULE = "Automation Rule"
SETTINGS = "Automation Company Settings"
# Rules and transactions of earlier tests stay on the site, so each test matches only its own by this marker.
MARKER = {"value": "0"}
DAY = "2026-11-03"
# Invented values that must never reach the log.
INVENTED_DESCRIPTION = "Kontofuehrung Quorvex Musterbank"
INVENTED_REFERENCE = "RE-QX-2026-0815"
INVENTED_AMOUNT = "4711.13"


def transaction(
	*,
	company: str = COMPANY,
	day: str = DAY,
	description: str | None = None,
	amount: float = 7.5,
	reference: str | None = None,
	submit: bool = True,
) -> str:
	"""A Bank Transaction without a bank account, made and submitted in the transaction of the test."""
	doc = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"date": day,
			"company": company,
			"currency": "EUR",
			"withdrawal": amount,
			"description": f"{description or fee_text()} {frappe.generate_hash(length=6)}",
			"reference_number": reference,
		}
	).insert(ignore_permissions=True)
	if submit:
		doc.submit()
	return doc.name


def fee_text() -> str:
	"""The start of the description of the fees of this test."""
	return f"Account fee {MARKER['value']}"


def transaction_rule(mode: str = "Shadow", *, description: str = "Book the fee", **changes):
	"""A released rule on the transaction trigger: a ToDo for each transaction whose description starts with
	"Account fee"."""
	values = {
		"rule_trigger": pack.TRANSACTION_TRIGGER,
		"title": "Account fees",
		"parameters": json.dumps({"description": description, "priority": "Medium"}),
		"conditions": [
			{
				"condition_group": 1,
				"fact": pack.DESCRIPTION,
				"operator": "starts with",
				"value": fee_text(),
			}
		],
	}
	rule = make_rule(f"test.e{frappe.generate_hash(length=10)}", release=True, **(values | changes))
	set_mode(rule.name, mode)
	return frappe.get_doc(RULE, rule.name)


def set_mode(rule: str, mode: str) -> None:
	if mode == "Automatic":
		# The hit-rate gate guards the switch to automatic; its own tests are elsewhere.
		with writing():
			frappe.db.set_value(RULE, rule, "mode", "Automatic")
	elif mode != "Shadow":
		with as_user(user("manager")):
			rules.change_mode(rule, mode, "For the test")


def decisions_about(subject: str) -> list:
	return frappe.get_all(
		DECISION,
		filters={"subject_type": "Bank Transaction", "subject": subject},
		fields=["name", "generation", "outcome", "mode", "executed", "result_document", "reasons", "owner"],
		order_by="generation asc",
	)


def codes(row) -> list[str]:
	return [reason["code"] for reason in json.loads(row.reasons)]


class Captured(logging.Handler):
	def __init__(self):
		super().__init__(logging.DEBUG)
		self.lines: list[str] = []

	def emit(self, record):
		self.lines.append(record.getMessage())

	def events(self) -> list[str]:
		return [line.split("event=")[1].split(" ")[0] for line in self.lines if "event=" in line]


class EngineTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def setUp(self):
		MARKER["value"] = frappe.generate_hash(length=8)
		self.use_registry(pack.engine_registry())
		self.calls: list[dict] = []
		patcher = mock.patch(
			"frappe.enqueue",
			side_effect=lambda method=None, *args, **kwargs: self.calls.append({"method": method, **kwargs}),
		)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.log = Captured()
		logger = logging.getLogger(f"automatisierungsbote.test.{id(self)}")
		logger.addHandler(self.log)
		logger.setLevel(logging.DEBUG)
		logger.propagate = False
		patcher = mock.patch.object(engine, "_logger", return_value=logger)
		patcher.start()
		self.addCleanup(patcher.stop)

	@property
	def enqueued(self) -> list[dict]:
		"""What the engine enqueued; Frappe enqueues jobs of its own too."""
		return [call for call in self.calls if call["method"] == engine.JOB]

	def use_registry(self, registry):
		context = site_registry.using(registry)
		context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)

	def settings(self, company: str = COMPANY, **values) -> None:
		"""Changes the settings of a company for the length of the test."""
		before = frappe.db.get_value(SETTINGS, company, list(values), as_dict=True)
		frappe.db.set_value(SETTINGS, company, values)
		self.addCleanup(frappe.db.set_value, SETTINGS, company, dict(before))

	@contextmanager
	def scheduled(self):
		"""Records what the hook schedules for after the commit, instead of scheduling it."""
		scheduled: list[tuple] = []
		with mock.patch.object(
			engine, "_enqueue_after_commit", side_effect=lambda *args: scheduled.append(args)
		):
			yield scheduled


class HookTest(EngineTestCase):
	def test_the_submit_of_a_transaction_schedules_its_evaluation(self):
		with self.scheduled() as scheduled:
			name = transaction()
		self.assertEqual(scheduled, [("Bank Transaction", name, 1)])

	def test_the_evaluation_is_enqueued_after_the_commit_with_a_job_id_per_subject_and_generation(self):
		engine._enqueue("Bank Transaction", "ACC-BTN-2026-00001", 1)
		self.assertEqual(
			self.enqueued,
			[
				{
					"method": engine.JOB,
					"queue": "default",
					"timeout": 300,
					"job_id": "automatisierungsbote:evaluate:Bank Transaction:ACC-BTN-2026-00001:1",
					"deduplicate": True,
					"subject_type": "Bank Transaction",
					"subject": "ACC-BTN-2026-00001",
					"generation": 1,
				}
			],
		)
		with mock.patch.object(frappe.db, "after_commit") as after_commit:
			engine._enqueue_after_commit("Bank Transaction", "ACC-BTN-2026-00001", 2)
		(callback,) = after_commit.add.call_args.args
		callback()
		self.assertEqual(self.enqueued[-1]["generation"], 2)

	def test_the_job_is_bounded_by_the_calls_an_evaluation_makes_one_after_the_other(self):
		self.assertEqual(engine._longest_call(pack.engine_registry()), 30 * 2)
		longer = pack.engine_registry()
		longer.declare(
			replace(longer.prompt_template(pack.TRANSACTION_TEMPLATE), name="long.call", timeout_seconds=100),
			pack="x",
		)
		self.assertEqual(engine._longest_call(longer), 100 * 2)
		reading = replace(
			longer.prompt_template(pack.TRANSACTION_TEMPLATE),
			name="long.readings",
			timeout_seconds=100,
			readings=(Reading("text"), Reading("image")),
		)
		longer.declare(reading, pack="x")
		self.assertEqual(engine._longest_call(longer), 100 * 2 * 2)
		self.assertEqual(engine._longest_call(Registry()), 0)

	def test_a_long_call_moves_the_job_to_the_long_queue_with_a_timeout_that_holds_it(self):
		with mock.patch.object(engine, "_longest_call", return_value=900):
			engine._enqueue("Bank Transaction", "ACC-BTN-2026-00001", 1)
		self.assertEqual((self.enqueued[-1]["queue"], self.enqueued[-1]["timeout"]), ("long", 1020))

	def test_a_registry_that_cannot_be_read_gives_the_job_the_longest_limit_a_call_may_have(self):
		with mock.patch.object(site_registry, "registry", side_effect=RuntimeError("broken")):
			engine._enqueue("Bank Transaction", "ACC-BTN-2026-00001", 1)
		queue, timeout = job_limits(
			question_seconds(TIMEOUT_LIMIT, MAX_READINGS, (TIMEOUT_LIMIT, MAX_READINGS))
		)
		self.assertEqual((self.enqueued[-1]["queue"], self.enqueued[-1]["timeout"]), (queue, timeout))

	def test_nothing_is_scheduled_outside_the_scope_of_a_company(self):
		with self.scheduled() as scheduled:
			transaction(day="2025-12-31")
			transaction(company=OTHER_COMPANY)
			transaction(submit=False)
		self.assertEqual(scheduled, [])
		self.settings(evaluation_enabled=0)
		with self.scheduled() as scheduled:
			transaction()
		self.assertEqual(scheduled, [])

	def test_a_document_no_trigger_applies_to_costs_no_query(self):
		note = frappe.get_doc({"doctype": "Note", "title": "Invented note", "public": 0})
		with mock.patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql, self.scheduled() as scheduled:
			engine.on_document_event(note, "on_submit")
		self.assertEqual((sql.call_count, scheduled), (0, []))

	def test_a_transaction_costs_the_query_of_the_settings_in_a_savepoint_and_writes_nothing(self):
		name = transaction(submit=False)
		doc = frappe.get_doc("Bank Transaction", name)
		doc.docstatus = 1
		before = doc.as_dict()
		writes = frappe.db.transaction_writes
		with mock.patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql, self.scheduled() as scheduled:
			engine.on_document_event(doc, "on_submit")
		self.assertEqual(scheduled, [("Bank Transaction", name, 1)])
		self.assertLessEqual(sql.call_count, 3)
		self.assertEqual(frappe.db.transaction_writes, writes)
		self.assertEqual(doc.as_dict(), before)

	def test_the_engine_hooks_no_event_before_the_submit(self):
		hooks = frappe.get_hooks("doc_events", app_name="automatisierungsbote")
		self.assertEqual(set(hooks["*"]), {"on_submit", "after_insert"}, hooks)

	def test_a_transaction_the_database_ended_is_not_hidden_from_the_submit(self):
		"""On a deadlock the database has rolled back what the submit wrote; the hook must not let the submit go on
		as if it had not."""
		with (
			mock.patch.object(engine, "_schedule", side_effect=frappe.QueryDeadlockError("the test")),
			self.assertRaises(frappe.QueryDeadlockError),
		):
			engine.on_document_event(frappe._dict(doctype="Bank Transaction", name="x"), "on_submit")

	def test_a_failing_registry_pack_or_settings_read_never_fails_the_submit(self):
		def refuse(*arguments):
			raise RuntimeError("the test pack refuses")

		cases = {
			"registry": mock.patch.object(site_registry, "registry", side_effect=refuse),
			"pack": mock.patch.object(
				site_registry, "registry", return_value=pack.engine_registry(applies_to_transaction=refuse)
			),
		}
		for label, patcher in cases.items():
			with self.subTest(failure=label), patcher, self.scheduled() as scheduled:
				name = transaction()
				self.assertEqual(frappe.db.get_value("Bank Transaction", name, "docstatus"), 1)
				self.assertEqual(scheduled, [])
		# A failing registry fails the hook on the insert and on the submit; the filter of the pack is asked only on
		# the submit.
		self.assertEqual(self.log.events().count("hook_failed"), 3)


def _post_transaction(token: str, company: str = COMPANY) -> helpers.Response:
	body = {
		"date": DAY,
		"company": company,
		"currency": "EUR",
		"withdrawal": 7.5,
		"description": f"{fee_text()} {frappe.generate_hash(length=6)}",
		"docstatus": 1,
	}
	return helpers.request("POST", "/api/resource/Bank Transaction", token, json=body)


class DeliveryTest(EngineTestCase):
	"""A transport service inserts and submits a Bank Transaction in one REST request; a failure of the
	automation never fails that delivery."""

	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()
		self.token = helpers.api_token(user("accounts_manager"))

	def assert_delivered(self, response):
		self.assertEqual(response.status, 200, response.text)
		name = helpers.remove_when_done(self, "Bank Transaction", response.json["data"]["name"])
		self.assertEqual(frappe.db.get_value("Bank Transaction", name, "docstatus"), 1)
		return name

	def test_a_delivery_enqueues_the_evaluation_once_committed(self):
		name = self.assert_delivered(_post_transaction(self.token))
		self.assertEqual(
			[(item["subject"], item["generation"]) for item in self.enqueued], [(name, 1)], self.enqueued
		)

	def test_a_failing_queue_registry_pack_or_missing_settings_leave_the_delivery_successful(self):
		def refuse(*arguments, **keywords):
			raise ConnectionError("the queue is not reachable")

		patchers = {
			"queue": mock.patch("frappe.enqueue", side_effect=refuse),
			"registry": mock.patch.object(site_registry, "registry", side_effect=refuse),
			"pack": mock.patch.object(
				site_registry, "registry", return_value=pack.engine_registry(applies_to_transaction=refuse)
			),
		}
		for label, patcher in patchers.items():
			with self.subTest(failure=label), patcher:
				self.assert_delivered(_post_transaction(self.token))
		with self.subTest(failure="settings"):
			self.assertFalse(frappe.db.exists(SETTINGS, OTHER_COMPANY))
			self.assert_delivered(_post_transaction(self.token, OTHER_COMPANY))
		self.assertIn("enqueue_failed", self.log.events())
		self.assertEqual(self.enqueued, [])


class JobTest(EngineTestCase):
	def evaluate(self, name: str, generation: int = 1):
		return engine.evaluate("Bank Transaction", name, generation)

	def test_shadow_records_the_class_the_rule_reaches_executes_nothing_and_shows_no_proposal(self):
		rule = transaction_rule("Shadow")
		name = transaction()
		record = self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.name, row.outcome, row.mode, row.executed), (record, "Certain", "Shadow", 0))
		self.assertEqual(codes(row), ["shadow"])
		self.assertEqual(frappe.db.get_value(DECISION, record, "rule"), rule.name)
		self.assertNotIn(record, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])
		self.assertEqual(row.owner, user("acting"))
		self.assertEqual(frappe.session.user, "Administrator")

	def test_proposal_is_recorded_for_the_queue_and_confirmed_by_a_person(self):
		transaction_rule("Proposal")
		name = transaction()
		record = self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode, row.executed), ("Proposal", "Proposal", 0))
		self.assertIn(record, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])
		with as_user(user("manager")):
			decisions.confirm(record)
		self.assertEqual(frappe.db.get_value(DECISION, record, "executed"), 1)

	def test_the_action_and_a_change_by_a_person_are_given_the_rule_they_run_for(self):
		rule = transaction_rule("Proposal")
		name = transaction()
		with mock.patch.object(pack, "build", wraps=pack.build) as build:
			self.use_registry(pack.engine_registry())
			record = self.evaluate(name)
			with as_user(user("manager")):
				decisions.change(record, '{"priority": "High"}')
		expected = {"key": rule.rule_key, "version": 1, "company": COMPANY}
		self.assertEqual([dict(call.args[1]["rule"]) for call in build.call_args_list], [expected, expected])
		self.assertEqual(build.call_args_list[1].args[1]["priority"], "High")

	def test_automatic_is_capped_at_proposal_while_the_master_switch_is_off(self):
		transaction_rule("Automatic")
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode, row.executed), ("Proposal", "Proposal", 0))
		self.assertEqual(codes(row), ["automatic_not_allowed"])

	def test_automatic_executes_a_certain_case_as_the_acting_user_when_the_master_switch_allows_it(self):
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		name = transaction()
		record = self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode, row.executed), ("Certain", "Automatic", 1))
		todo = frappe.get_doc("ToDo", row.result_document)
		self.assertEqual(todo.owner, user("acting"))
		self.assertTrue(todo.description.startswith(f"Book the fee: {fee_text()}"))
		self.assertEqual(frappe.db.get_value(DECISION, record, "result_type"), "ToDo")
		self.assertEqual(frappe.session.user, "Administrator")

	def test_a_rule_that_is_off_is_ignored(self):
		transaction_rule("Off")
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode), ("None", "Off"))

	def test_an_unknown_fact_that_what_is_known_supports_makes_a_candidate(self):
		transaction_rule(
			"Proposal",
			conditions=[
				{
					"condition_group": 1,
					"fact": pack.DESCRIPTION,
					"operator": "starts with",
					"value": fee_text(),
				},
				{"condition_group": 1, "fact": pack.AMOUNT, "operator": "equals", "value": "7.5"},
				{"condition_group": 1, "fact": pack.REFERENCE, "operator": "equals", "value": "RE-1001"},
			],
		)
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode), ("Candidate", "Proposal"))
		self.assertEqual(codes(row)[0], "facts_unknown")

	def test_a_rule_on_an_unknown_fact_alone_is_named_but_makes_no_candidate(self):
		rule = transaction_rule(
			"Proposal",
			conditions=[
				{"condition_group": 1, "fact": pack.REFERENCE, "operator": "equals", "value": "RE-1001"}
			],
		)
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode), ("None", "Off"))
		self.assertEqual(codes(row), ["no_rule_matches", "rule_not_evaluated"])
		self.assertIn(rule.rule_key, json.loads(row.reasons)[1]["detail"])

	def test_a_provider_that_raises_makes_its_facts_unknown_and_the_case_a_proposal(self):
		def refuse(document):
			raise RuntimeError("the provider refuses")

		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		name = transaction()
		self.use_registry(pack.engine_registry(provide_transaction=refuse))
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.executed), ("Candidate", 0))
		self.assertIn("fact_provider_failed", codes(row))
		self.assertIn("step_failed", self.log.events())

	def test_a_transaction_the_database_ended_in_a_step_fails_the_evaluation_without_raising(self):
		"""A deadlock ends the whole transaction and its savepoints: the job neither raises the error of rolling back
		to a savepoint that is gone nor goes on evaluating without the lock it held."""

		def deadlocked(document):
			frappe.db._cursor.execute("rollback")
			raise frappe.QueryDeadlockError("the test ends the transaction")

		transaction_rule("Proposal")
		name = transaction()
		self.use_registry(pack.engine_registry(provide_transaction=deadlocked))
		with mock.patch.object(engine, "_enqueue") as enqueued:
			self.assertIsNone(engine.evaluate("Bank Transaction", name, 1, retry=engine.LOST_RETRIES))
		self.assertEqual(self.log.events()[-1], "evaluation_failed")
		self.assertIn("error=QueryDeadlockError", self.log.lines[-1])
		self.assertEqual(frappe.session.user, "Administrator")
		enqueued.assert_not_called()

	def test_an_evaluation_that_lost_to_another_transaction_runs_again_and_then_reaches_the_error_log(self):
		"""The sweep does not take up a document whose latest decision is final, so an evaluation a person asked for and
		that lost in a deadlock would leave only a log line. It runs again after the job, twice at most, and then is an
		Error Log entry at the document."""
		transaction_rule("Proposal")
		name = transaction()
		frappe.db.delete("Error Log", {"reference_name": name})
		lost = mock.patch.object(engine, "_evaluate", side_effect=frappe.QueryDeadlockError("the test loses"))
		lost.start()
		self.addCleanup(lost.stop)
		for retry in range(engine.LOST_RETRIES):
			with self.subTest(retry=retry), mock.patch.object(frappe.db, "after_commit") as after:
				self.assertIsNone(engine.evaluate("Bank Transaction", name, 1, retry=retry))
				(callback,) = [
					call.args[0] for call in after.add.call_args_list if hasattr(call.args[0], "func")
				]
				self.assertEqual(
					(callback.func, callback.args),
					(engine._enqueue, ("Bank Transaction", name, 1, retry + 1)),
				)
				self.assertEqual(self.log.events()[-1], "evaluation_lost")
				self.assertFalse(frappe.db.exists("Error Log", {"reference_name": name}))
		self.assertIsNone(engine.evaluate("Bank Transaction", name, 1, retry=engine.LOST_RETRIES))
		self.assertTrue(frappe.db.exists("Error Log", {"reference_name": name}))
		self.assertEqual(decisions_about(name), [])

	def test_an_evaluation_that_failed_otherwise_is_logged_at_once_and_does_not_run_again(self):
		name = transaction()
		frappe.db.delete("Error Log", {"reference_name": name})
		self.addCleanup(frappe.db.delete, "Error Log", {"reference_name": name})
		with (
			mock.patch.object(engine, "_evaluate", side_effect=ValueError("the test fails")),
			mock.patch.object(frappe.db, "after_commit") as after,
		):
			self.assertIsNone(engine.evaluate("Bank Transaction", name, 1))
		# Frappe registers callbacks of its own, which are functions; the retry would be the bound job.
		later = [getattr(call.args[0], "func", None) for call in after.add.call_args_list]
		self.assertNotIn(engine._enqueue, later)
		self.assertTrue(frappe.db.exists("Error Log", {"reference_name": name}))

	def test_a_retry_is_enqueued_under_a_job_id_of_its_own(self):
		with mock.patch.object(frappe, "enqueue") as enqueue:
			engine._enqueue("Bank Transaction", "ACC-BTN-2026-00001", 3, 1)
		self.assertEqual(
			enqueue.call_args.kwargs["job_id"],
			engine.job_id("Bank Transaction", "ACC-BTN-2026-00001", 3) + ":retry1",
		)
		self.assertEqual(enqueue.call_args.kwargs["retry"], 1)

	def test_several_matching_rules_make_a_proposal(self):
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		transaction_rule("Proposal")
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode, row.executed), ("Proposal", "Proposal", 0))
		self.assertEqual(codes(row), ["several_rules_match"])

	def test_a_rule_in_shadow_beside_a_rule_in_automatic_changes_nothing_and_has_its_result_beside_it(self):
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		shadow = transaction_rule("Shadow")
		name = transaction()
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.mode, row.executed), ("Certain", "Automatic", 1))
		(beside,) = frappe.get_all(
			DECISION, filters={"subject_type": DECISION, "subject": row.name}, fields=["mode", "rule"]
		)
		self.assertEqual((beside.mode, beside.rule), ("Shadow", shadow.name))

	def test_a_failing_check_makes_a_proposal_with_its_reason_and_the_preview(self):
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic", description="")
		name = transaction()
		record = self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.executed), ("Proposal", 0))
		self.assertEqual(codes(row), ["check_failed"])
		stored = frappe.get_doc(DECISION, record)
		self.assertEqual(
			[(check.check_name, check.passed, check.reason_code) for check in stored.checks],
			[(pack.CHECK, 0, "description_missing")],
		)
		self.assertTrue(stored.preview)

	def test_a_failing_execution_leaves_a_proposal_with_the_error_and_nothing_half_done(self):
		def half_then_refuse(preview):
			frappe.get_doc({"doctype": "ToDo", "description": "Half done by the test action"}).insert()
			frappe.throw("The test action refuses.")

		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		name = transaction()
		self.use_registry(pack.engine_registry(execute=half_then_refuse))
		record = self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.name, row.outcome, row.mode, row.executed), (record, "Proposal", "Proposal", 0))
		reasons = json.loads(row.reasons)
		self.assertEqual([reason["code"] for reason in reasons], ["execution_failed"])
		self.assertIn("The test action refuses.", reasons[0]["detail"])
		self.assertFalse(frappe.db.exists("ToDo", {"description": "Half done by the test action"}))
		self.assertIsNone(row.result_document)
		self.assertIn(record, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])
		self.assertIn("execution_failed", self.log.events())
		self.assertEqual(frappe.session.user, "Administrator")
		self.assertFalse(any("refuses" in line for line in self.log.lines))

	def test_an_action_that_names_no_document_fails_its_execution(self):
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		name = transaction()
		self.use_registry(pack.engine_registry(execute=lambda preview: None))
		self.evaluate(name)
		(row,) = decisions_about(name)
		self.assertEqual((row.outcome, row.executed, codes(row)), ("Proposal", 0, ["execution_failed"]))

	def test_without_an_acting_user_nothing_is_recorded(self):
		transaction_rule("Proposal")
		name = transaction()
		self.settings(acting_user=None)
		self.assertIsNone(self.evaluate(name))
		self.assertEqual(decisions_about(name), [])
		self.assertIn("acting_user_invalid", self.log.events())

	def test_with_a_disabled_acting_user_nothing_is_recorded(self):
		transaction_rule("Proposal")
		name = transaction()
		frappe.db.set_value("User", user("acting"), "enabled", 0)
		self.addCleanup(frappe.db.set_value, "User", user("acting"), "enabled", 1)
		self.assertIsNone(self.evaluate(name))
		self.assertEqual(decisions_about(name), [])
		self.assertIn("acting_user_invalid", self.log.events())

	def test_a_transaction_before_the_start_or_of_a_company_that_does_not_evaluate_is_not_evaluated(self):
		transaction_rule("Proposal")
		early = transaction(day="2025-12-31")
		self.assertIsNone(self.evaluate(early))
		self.assertEqual(decisions_about(early), [])
		self.settings(evaluation_enabled=0)
		later = transaction()
		self.assertIsNone(self.evaluate(later))
		self.assertEqual(decisions_about(later), [])
		self.assertEqual(self.log.events().count("out_of_scope"), 2)

	def test_a_document_no_trigger_applies_to_any_more_is_not_evaluated(self):
		name = transaction()
		frappe.get_doc("Bank Transaction", name).cancel()
		self.assertIsNone(self.evaluate(name))
		self.assertEqual(decisions_about(name), [])
		self.assertIn("not_a_case", self.log.events())
		self.assertIsNone(engine.evaluate("Bank Transaction", "No such transaction", 1))
		self.assertIsNone(engine.evaluate("No Such DocType", "x", 1))

	def test_a_retry_of_the_same_evaluation_records_nothing_more(self):
		transaction_rule("Proposal")
		name = transaction()
		first = self.evaluate(name)
		self.assertIsNone(self.evaluate(name))
		self.assertEqual([row.name for row in decisions_about(name)], [first])
		self.assertIn("decision_exists", self.log.events())

	def test_an_error_of_the_engine_records_nothing_logs_ids_and_leaves_an_error_log_without_values(self):
		transaction_rule("Proposal")
		name = transaction(description=INVENTED_DESCRIPTION)
		with mock.patch.object(engine, "_released_rules", side_effect=RuntimeError(INVENTED_DESCRIPTION)):
			self.assertIsNone(self.evaluate(name))
		self.assertEqual(decisions_about(name), [])
		error = frappe.get_last_doc("Error Log", filters={"method": engine.ERROR_TITLE})
		self.assertEqual((error.reference_doctype, error.reference_name), ("Bank Transaction", name))
		self.assertIn("RuntimeError", error.error)
		self.assertNotIn(INVENTED_DESCRIPTION, error.error)
		self.assertIn("evaluation_failed", self.log.events())
		self.assertEqual(frappe.session.user, "Administrator")


def _evaluate_in_own_connection(site: str, sites_path: str, name: str, barrier, results: list, index: int):
	frappe.init(site, sites_path=sites_path)
	frappe.connect()
	try:
		frappe.set_user("Administrator")
		with site_registry.using(pack.engine_registry()):
			barrier.wait(timeout=30)
			results[index] = engine.evaluate("Bank Transaction", name, 1)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- each thread is a worker of its own
	finally:
		frappe.destroy()


class ConcurrencyTest(EngineTestCase):
	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()

	def test_two_workers_evaluating_the_same_transaction_at_once_record_one_decision(self):
		helpers.remove_when_done(self, RULE, transaction_rule("Proposal").name)
		name = helpers.remove_when_done(self, "Bank Transaction", transaction())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the workers read the transaction in their own connections
		results: list = [None, None]
		barrier = threading.Barrier(2)
		threads = [
			threading.Thread(
				target=_evaluate_in_own_connection,
				args=(frappe.local.site, frappe.local.sites_path, name, barrier, results, index),
			)
			for index in range(2)
		]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join()
		for row in decisions_about(name):
			helpers.remove_when_done(self, DECISION, row.name)
		self.assertEqual(sorted(result is None for result in results), [False, True], results)
		self.assertEqual(len(decisions_about(name)), 1)


class ReevaluationTest(EngineTestCase):
	def test_a_proposal_a_later_evaluation_supersedes_leaves_the_queue_and_its_count(self):
		transaction_rule("Proposal")
		name = transaction()
		first = engine.evaluate("Bank Transaction", name, 1)
		second = engine.evaluate("Bank Transaction", name, 2)
		queue = [row.name for row in decisions.open_proposals(COMPANY, limit=1000)]
		self.assertIn(second, queue)
		self.assertNotIn(first, queue)
		with as_user(user("manager")):
			count = decisions.open_proposal_count()
		operator, names = count["route_options"]["name"]
		self.assertEqual((operator, count["value"], count["route"]), ("in", len(names), ["List", DECISION]))
		self.assertIn(second, names)
		self.assertNotIn(first, names)

	def test_the_count_of_open_proposals_is_for_those_who_read_decisions(self):
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			decisions.open_proposal_count()

	def test_a_manager_evaluates_a_document_again_in_a_new_generation(self):
		transaction_rule("Proposal")
		name = transaction()
		first = engine.evaluate("Bank Transaction", name, 1)
		with as_user(user("manager")), self.scheduled() as scheduled:
			self.assertEqual(engine.reevaluate("Bank Transaction", name), {"generation": 2})
		self.assertEqual(scheduled, [("Bank Transaction", name, 2)])
		second = engine.evaluate("Bank Transaction", name, 2)
		self.assertEqual([row.generation for row in decisions_about(name)], [1, 2])
		with as_user(user("manager")):
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(first)
			decisions.confirm(second)

	def test_a_document_with_an_executed_decision_that_is_not_undone_is_not_evaluated_again(self):
		transaction_rule("Proposal")
		name = transaction()
		record = engine.evaluate("Bank Transaction", name, 1)
		with as_user(user("manager")):
			decisions.confirm(record)
			with self.assertRaises(frappe.ValidationError), self.scheduled() as scheduled:
				engine.reevaluate("Bank Transaction", name)
			self.assertEqual(scheduled, [])
			decisions.undo(record, "Booked by hand")
			with self.scheduled() as scheduled:
				engine.reevaluate("Bank Transaction", name)
		self.assertEqual(scheduled, [("Bank Transaction", name, 2)])

	def test_nothing_more_is_executed_for_a_document_whose_executed_decision_stands(self):
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		name = transaction()
		engine.evaluate("Bank Transaction", name, 1)
		engine.evaluate("Bank Transaction", name, 2)
		first, second = decisions_about(name)
		self.assertEqual((first.executed, second.executed), (1, 0))
		self.assertEqual((second.outcome, codes(second)), ("Proposal", ["subject_handled"]))

	def test_a_document_no_trigger_applies_to_is_refused(self):
		note = frappe.get_doc({"doctype": "Note", "title": "Invented note", "public": 0}).insert(
			ignore_permissions=True
		)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			engine.reevaluate("Note", note.name)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			engine.reevaluate("Bank Transaction", "No such transaction")


class PermissionTest(EngineTestCase):
	def test_only_the_manager_evaluates_again_runs_the_sweep_and_reads_the_health(self):
		name = transaction()
		for key in ("accounts_manager", "accounts_user", "auditor", "system_manager", "engine", "plain"):
			with self.subTest(user=key), as_user(user(key)):
				with self.assertRaises(frappe.PermissionError):
					engine.reevaluate("Bank Transaction", name)
				with self.assertRaises(frappe.PermissionError):
					engine.run_sweep(COMPANY)
				with self.assertRaises(frappe.PermissionError):
					engine.health()
		self.assertEqual(self.enqueued, [])

	def test_a_reviewer_evaluates_again_but_neither_sweeps_nor_reads_the_health(self):
		name = transaction()
		with as_user(user("reviewer")):
			with self.scheduled() as scheduled:
				self.assertEqual(engine.reevaluate("Bank Transaction", name), {"generation": 1})
			self.assertEqual(scheduled, [("Bank Transaction", name, 1)])
			for method, args in ((engine.run_sweep, (COMPANY,)), (engine.health, ())):
				with (
					self.subTest(method=method.__name__),
					self.assertRaises(frappe.PermissionError) as caught,
				):
					method(*args)
				self.assertIn("Automatisierungsbote Manager", str(caught.exception))

	def test_the_methods_of_the_desk_take_only_post_where_they_change_something(self):
		for method in (engine.reevaluate, engine.run_sweep):
			with self.subTest(method=method.__name__):
				self.assertIn(method, frappe.whitelisted)
				self.assertEqual(tuple(frappe.allowed_http_methods_for_whitelisted_func[method]), ("POST",))
		self.assertIn(engine.health, frappe.whitelisted)
		self.assertIn(engine.evaluated_again, frappe.whitelisted)
		for method in (
			engine.evaluate,
			engine.sweep,
			engine.on_document_event,
			engine.evaluate_after_mode_change,
		):
			with self.subTest(method=method.__name__):
				self.assertNotIn(method, frappe.whitelisted)


class SweepTest(EngineTestCase):
	"""Each test sweeps a company of its own, so that the transactions of other tests stay out of its batches."""

	def setUp(self):
		super().setUp()
		# Names of transactions come back after the rollback of a test, and so would the back-off of a failure that
		# another test left in the Error Log under the same name.
		frappe.db.delete("Error Log", {"method": engine.ERROR_TITLE})
		marker = MARKER["value"]
		self.company = helpers.make_company(f"Automatisierungsbote Kehraus {marker} GmbH", marker[:5].upper())
		frappe.get_doc(
			{
				"doctype": SETTINGS,
				"company": self.company,
				"evaluation_enabled": 1,
				"evaluate_from": "2026-02-01",
				"acting_user": user("acting"),
			}
		).insert(ignore_permissions=True)

	def missed(self, limit: int = 100) -> list[str]:
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), self.company, limit)
		return [subject for _type, subject, generation in scheduled if generation == 1]

	def test_the_sweep_picks_up_missed_transactions_oldest_first_in_bounded_batches(self):
		with self.scheduled():
			before = transaction(company=self.company, day="2026-01-31")
			third = transaction(company=self.company, day="2026-03-03")
			first = transaction(company=self.company, day="2026-02-01")
			second = transaction(company=self.company, day="2026-02-14")
			draft = transaction(company=self.company, day="2026-02-02", submit=False)
			decided = transaction(company=self.company, day="2026-02-03")
		engine.evaluate("Bank Transaction", decided, 1)
		self.assertEqual(self.missed(limit=2), [first, second])
		found = self.missed()
		self.assertEqual(found, [first, second, third])
		self.assertFalse({before, draft, decided} & set(found))
		self.assertIn("swept", self.log.events())

	def test_a_transaction_whose_evaluation_failed_today_waits_a_day(self):
		with self.scheduled():
			name = transaction(company=self.company, day="2026-02-05")
		with mock.patch.object(engine, "_released_rules", side_effect=RuntimeError("broken")):
			engine.evaluate("Bank Transaction", name, 1)
		self.assertNotIn(name, self.missed())

	def test_a_document_whose_job_started_and_never_ended_is_taken_up_a_limited_number_of_times(self):
		"""A job the worker killed leaves no decision and no error; only the count of its starts tells."""
		with self.scheduled():
			name = transaction(company=self.company, day="2026-02-08")
		key = engine.attempts_key("Bank Transaction", name, 1)
		frappe.cache.delete_value(key)
		self.addCleanup(frappe.cache.delete_value, key)
		for _try in range(ATTEMPT_LIMIT):
			self.assertIn(name, self.missed())
			with (
				mock.patch.object(engine, "_evaluate", side_effect=SystemExit),
				self.assertRaises(SystemExit),
			):
				engine.evaluate("Bank Transaction", name, 1)
		self.assertNotIn(name, self.missed())
		frappe.cache.delete_value(key)
		self.assertIn(name, self.missed())

	def test_a_job_that_ends_clears_the_count_of_its_starts(self):
		with self.scheduled():
			name = transaction(company=self.company, day="2026-02-09")
		key = engine.attempts_key("Bank Transaction", name, 1)
		frappe.cache.delete_value(key)
		self.addCleanup(frappe.cache.delete_value, key)
		with mock.patch.object(engine, "_evaluate", side_effect=SystemExit), self.assertRaises(SystemExit):
			engine.evaluate("Bank Transaction", name, 1)
		self.assertEqual(frappe.cache.get_value(key, use_local_cache=False), 1)
		engine.evaluate("Bank Transaction", name, 1)
		self.assertIsNone(frappe.cache.get_value(key, use_local_cache=False))

	def test_a_job_stopped_by_the_queue_with_an_exception_records_its_failure_and_waits_a_day(self):
		"""The timeout of a queue raises inside the job: the job logs the failure like any other and the sweep leaves
		the document for a day."""
		with self.scheduled():
			name = transaction(company=self.company, day="2026-02-10")
		with mock.patch.object(engine, "_evaluate", side_effect=TimeoutError("the queue's timeout")):
			engine.evaluate("Bank Transaction", name, 1)
		self.assertIn("evaluation_failed", self.log.events())
		self.assertNotIn(name, self.missed())

	def test_a_company_without_a_valid_acting_user_is_not_swept(self):
		with self.scheduled():
			name = transaction(company=self.company, day="2026-02-06")
		self.settings(self.company, acting_user=None)
		self.assertNotIn(name, self.missed())
		self.assertIn("acting_user_invalid", self.log.events())

	def test_the_scheduled_sweep_never_raises(self):
		with mock.patch.object(site_registry, "registry", side_effect=RuntimeError("broken")):
			engine.sweep()
		with mock.patch.object(engine, "_missed", side_effect=RuntimeError("broken")):
			engine.sweep()
		self.assertIn("sweep_failed", self.log.events())

	def test_the_manager_runs_the_sweep_of_a_company_now_and_reads_the_health(self):
		with self.scheduled():
			name = transaction(company=self.company, day="2026-02-07")
		with as_user(user("manager")):
			health = engine.health(self.company)
			self.assertEqual((health["unevaluated"], health["failed"]), (1, 0))
			self.assertEqual(
				set(health),
				{
					"unevaluated",
					"failed",
					"accounts_unreadable",
					"errors",
					"left_for_person",
					"waiting_for_provider",
					"provider_given_up",
					"last_provider_error",
				},
			)
			with self.scheduled() as scheduled:
				result = engine.run_sweep(self.company)
			self.assertEqual(scheduled, [("Bank Transaction", name, 1)])
			self.assertEqual(
				result,
				{
					"enqueued": 1,
					"rechecked": 0,
					"changed": 0,
					"evaluated_again": 0,
					"compared": 0,
					"retried": 0,
				},
			)
			with self.assertRaises(frappe.ValidationError):
				engine.run_sweep("No Such Company")

	def test_the_sweep_is_scheduled_every_fifteen_minutes(self):
		self.assertEqual(
			frappe.db.get_value(
				"Scheduled Job Type", {"method": "automatisierungsbote.engine.sweep"}, "cron_format"
			),
			"*/15 * * * *",
		)


def todo(company: str, day: str | None) -> str:
	"""A ToDo that names its company in the description and its date in the due date, as the test trigger on the
	insert of a ToDo reads them."""
	return (
		frappe.get_doc({"doctype": "ToDo", "description": company, "date": day})
		.insert(ignore_permissions=True)
		.name
	)


class InsertedDocumentTest(EngineTestCase):
	"""A trigger on the insert of a document type with no company field: the trigger computes both, and
	the sweep asks the query of its pack. Each test has a company of its own."""

	def setUp(self):
		super().setUp()
		frappe.db.delete("Error Log", {"method": engine.ERROR_TITLE})
		self.use_registry(pack.inserted_registry())
		marker = MARKER["value"]
		self.company = helpers.make_company(
			f"Automatisierungsbote Einfuegen {marker} GmbH", marker[:5].upper()
		)
		frappe.get_doc(
			{
				"doctype": SETTINGS,
				"company": self.company,
				"evaluation_enabled": 1,
				"evaluate_from": "2026-02-01",
				"acting_user": user("acting"),
			}
		).insert(ignore_permissions=True)

	def missed(self, limit: int = 100) -> list[str]:
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), self.company, limit)
		return [subject for subject_type, subject, _generation in scheduled if subject_type == "ToDo"]

	def test_the_insert_of_a_document_schedules_its_evaluation_for_the_computed_company_and_date(self):
		with self.scheduled() as scheduled:
			name = todo(self.company, "2026-03-01")
		self.assertEqual(scheduled, [("ToDo", name, 1)])

	def test_nothing_is_scheduled_outside_the_computed_scope(self):
		with self.scheduled() as scheduled:
			todo(self.company, "2026-01-31")
			todo("No Such Company", "2026-03-01")
		self.assertEqual(scheduled, [])
		self.settings(self.company, evaluation_enabled=0)
		with self.scheduled() as scheduled:
			todo(self.company, "2026-03-01")
		self.assertEqual(scheduled, [])

	def test_the_job_evaluates_the_inserted_document_for_the_computed_company(self):
		with self.scheduled():
			name = todo(self.company, "2026-03-01")
		engine.evaluate("ToDo", name, 1)
		rows = frappe.get_all(
			DECISION, filters={"subject_type": "ToDo", "subject": name}, fields=["company", "generation"]
		)
		self.assertEqual([(row.company, row.generation) for row in rows], [(self.company, 1)])

	def test_the_job_leaves_a_document_outside_the_computed_scope_alone(self):
		with self.scheduled():
			name = todo(self.company, "2026-01-31")
		engine.evaluate("ToDo", name, 1)
		self.assertEqual(frappe.get_all(DECISION, filters={"subject": name}), [])
		self.assertIn("out_of_scope", self.log.events())

	def test_the_sweep_asks_the_query_of_the_pack_and_takes_the_first_inserted_without_a_decision_first(self):
		with self.scheduled():
			todo(self.company, "2026-01-31")
			third = todo(self.company, "2026-03-03")
			first = todo(self.company, "2026-02-01")
			second = todo(self.company, "2026-02-14")
			todo("No Such Company", "2026-02-20")
			decided = todo(self.company, "2026-02-03")
		engine.evaluate("ToDo", decided, 1)
		self.assertEqual(self.missed(limit=2), [third, first])
		self.assertEqual(self.missed(), [third, first, second])
		self.assertIn("swept", self.log.events())

	def test_the_health_counts_the_documents_of_the_query_of_the_pack(self):
		with self.scheduled():
			todo(self.company, "2026-02-02")
			todo(self.company, "2026-02-03")
		with as_user(user("manager")):
			self.assertEqual(engine.health(self.company)["unevaluated"], 2)

	def test_a_failing_query_of_a_pack_costs_the_other_triggers_nothing(self):
		def broken(company, start):
			raise RuntimeError("the test pack refuses")

		self.use_registry(pack.inserted_registry(missed=broken))
		with self.scheduled():
			name = transaction(company=self.company, day="2026-02-05")
			todo(self.company, "2026-02-06")
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), self.company)
		self.assertEqual(scheduled, [("Bank Transaction", name, 1)])
		self.assertIn("sweep_failed", self.log.events())


def waiting_rule(mode: str, company: str, reference: str):
	"""A released rule of the company that matches a fee only once its transaction names the reference: until
	then its decision is a candidate that waits for the reference, supported by the description and the amount."""
	return transaction_rule(
		mode,
		company=company,
		conditions=[
			{"condition_group": 1, "fact": pack.DESCRIPTION, "operator": "starts with", "value": fee_text()},
			{"condition_group": 1, "fact": pack.AMOUNT, "operator": "equals", "value": "7.5"},
			{"condition_group": 1, "fact": pack.REFERENCE, "operator": "equals", "value": reference},
		],
	)


class RecheckTestCase(EngineTestCase):
	"""Each test has a company of its own, so that the open decisions of other tests stay out of its sweeps."""

	def setUp(self):
		super().setUp()
		frappe.db.delete("Error Log", {"method": engine.ERROR_TITLE})
		marker = MARKER["value"]
		self.reference = f"RE-{marker}"
		self.company = helpers.make_company(
			f"Automatisierungsbote Wiedervorlage {marker} GmbH", marker[:5].upper()
		)
		frappe.get_doc(
			{
				"doctype": SETTINGS,
				"company": self.company,
				"evaluation_enabled": 1,
				"evaluate_from": "2026-02-01",
				"acting_user": user("acting"),
			}
		).insert(ignore_permissions=True)

	def waiting(self, mode: str = "Proposal", *, rule: bool = True) -> str:
		"""A transaction of the company whose first decision waits for its reference."""
		if rule:
			waiting_rule(mode, self.company, self.reference)
		with self.scheduled():
			name = transaction(company=self.company)
		engine.evaluate("Bank Transaction", name, 1)
		(first,) = decisions_about(name)
		self.assertEqual((first.outcome, codes(first)), ("Candidate", ["facts_unknown"]))
		return name

	def arrive(self, name: str) -> None:
		"""What the decision waits for arrives: the transaction names the reference."""
		frappe.db.set_value("Bank Transaction", name, "reference_number", self.reference)

	def recheck(self, limit: int = engine.RECHECK_BATCH) -> tuple[int, int]:
		return engine._recheck_company(site_registry.registry(), self.company, limit)


class RecheckTest(RecheckTestCase):
	def test_a_waiting_proposal_is_evaluated_again_once_what_it_waits_for_arrives(self):
		name = self.waiting("Proposal")
		self.assertEqual(self.recheck(), (1, 0))
		self.assertEqual(len(decisions_about(name)), 1)
		self.arrive(name)
		self.assertEqual(self.recheck(), (1, 1))
		first, second = decisions_about(name)
		self.assertEqual(
			(second.generation, second.outcome, second.mode, second.executed), (2, "Proposal", "Proposal", 0)
		)
		self.assertEqual(codes(second), ["mode_proposal", "sweep_result_changed"])
		self.assertEqual(second.owner, user("acting"))
		queue = [row.name for row in decisions.open_proposals(self.company, limit=1000)]
		self.assertIn(second.name, queue)
		self.assertNotIn(first.name, queue)
		self.assertTrue(decisions.verify(second.name)["valid"])
		self.assertEqual(self.recheck(), (1, 0))
		self.assertEqual(len(decisions_about(name)), 2)
		self.assertEqual(frappe.session.user, "Administrator")

	def test_the_second_look_locks_the_document_before_its_decision_as_the_job_does(self):
		"""Two that lock in opposite orders would stop each other in a deadlock."""
		name = self.waiting("Proposal")
		(first,) = decisions_about(name)
		locked, read = [], frappe.db.get_value

		def reading(doctype, filters=None, *args, **kwargs):
			if kwargs.get("for_update"):
				locked.append((doctype, filters))
			return read(doctype, filters, *args, **kwargs)

		with mock.patch.object(frappe.db, "get_value", reading):
			self.assertEqual(self.recheck(), (1, 0))
		self.assertEqual(locked[:2], [("Bank Transaction", name), (DECISION, first.name)])

	def test_a_superseded_proposal_names_the_newer_decision_when_a_person_confirms_it(self):
		transaction_rule("Proposal", company=self.company)
		with self.scheduled():
			name = transaction(company=self.company)
		first = engine.evaluate("Bank Transaction", name, 1)

		def provide_again(document):
			return {**pack.provide_transaction(document), pack.DESCRIPTION: f"{document.description} again"}

		self.use_registry(pack.engine_registry(provide_transaction=provide_again))
		self.assertEqual(self.recheck(), (1, 1))
		_first, second = decisions_about(name)
		with as_user(user("manager")):
			with self.assertRaises(frappe.ValidationError) as refused:
				decisions.confirm(first)
			self.assertIn(second.name, str(refused.exception))
			with self.assertRaises(frappe.ValidationError):
				decisions.change(first, '{"priority": "High"}')
		self.assertEqual(frappe.db.get_value(DECISION, first, "executed"), 0)

	def test_a_waiting_shadow_decision_becomes_certain_and_is_then_left_alone(self):
		name = self.waiting("Shadow")
		self.arrive(name)
		self.assertEqual(self.recheck(), (1, 1))
		_first, second = decisions_about(name)
		self.assertEqual((second.outcome, second.mode, second.executed), ("Certain", "Shadow", 0))
		self.assertEqual(codes(second), ["shadow", "sweep_result_changed"])
		self.assertIn(second.name, [row.name for row in engine._pending_comparisons(1000, self.company)])
		self.assertEqual(self.recheck(), (0, 0))

	def test_automatic_execution_after_a_second_look_follows_the_rules_of_a_first_evaluation(self):
		name = self.waiting("Automatic")
		self.arrive(name)
		self.assertEqual(self.recheck(), (1, 1))
		_first, second = decisions_about(name)
		self.assertEqual((second.outcome, second.mode, second.executed), ("Proposal", "Proposal", 0))
		self.assertEqual(codes(second), ["automatic_not_allowed", "sweep_result_changed"])
		self.settings(self.company, automatic_allowed=1)
		other = self.waiting(rule=False)
		self.arrive(other)
		self.assertEqual(self.recheck(), (2, 2))
		for subject, generation in ((name, 3), (other, 2)):
			executed = decisions_about(subject)[-1]
			self.assertEqual(
				(executed.generation, executed.outcome, executed.mode, executed.executed),
				(generation, "Certain", "Automatic", 1),
			)
			self.assertEqual(codes(executed), ["certain", "sweep_result_changed"])
			self.assertEqual(frappe.db.get_value("ToDo", executed.result_document, "owner"), user("acting"))
		self.assertEqual(self.recheck(), (0, 0))
		self.assertEqual([len(decisions_about(subject)) for subject in (name, other)], [3, 2])

	def test_handled_and_undone_decisions_are_not_looked_at_again(self):
		self.settings(self.company, automatic_allowed=1)
		rejected = self.waiting("Automatic")
		with as_user(user("manager")):
			decisions.reject(decisions_about(rejected)[0].name, "Booked by hand")
		undone = self.waiting(rule=False)
		self.arrive(undone)
		self.assertEqual(self.recheck(), (1, 1))
		with as_user(user("manager")):
			decisions.undo(decisions_about(undone)[-1].name, "Posted by mistake")
		self.arrive(rejected)
		counts = [len(decisions_about(name)) for name in (rejected, undone)]
		self.assertEqual(counts, [1, 2])
		self.assertEqual(self.recheck(), (0, 0))
		self.assertEqual([len(decisions_about(name)) for name in (rejected, undone)], counts)
		with as_user(user("manager")), self.scheduled() as scheduled:
			engine.reevaluate("Bank Transaction", undone)
		self.assertEqual(scheduled, [("Bank Transaction", undone, 3)])

	def test_a_decision_past_the_age_limit_stays_for_a_person_and_shows_in_the_health(self):
		old = self.waiting("Proposal")
		recent = self.waiting(rule=False)
		frappe.db.set_value(
			DECISION,
			decisions_about(old)[0].name,
			"creation",
			add_to_date(now_datetime(), days=-(engine.RECHECK_DAYS + 1)),
			update_modified=False,
		)
		for name in (old, recent):
			self.arrive(name)
		self.assertEqual(self.recheck(), (1, 1))
		self.assertEqual((len(decisions_about(old)), len(decisions_about(recent))), (1, 2))
		with as_user(user("manager")):
			self.assertEqual(engine.health(self.company)["left_for_person"], 1)
			with self.scheduled():
				self.assertEqual(engine.run_sweep(self.company)["rechecked"], 1)

	def test_the_health_counts_a_decision_whose_follow_up_question_failed_with_the_class_of_the_error(self):
		name = self.waiting("Proposal")
		row = decisions_about(name)[0].name
		for detail, failed in (("follow_up", 0), ("follow_up: PermissionError", 1)):
			reasons = [{"code": "model_prompt_failed", "detail": detail}]
			frappe.db.set_value(DECISION, row, "reasons", canonical_json(reasons), update_modified=False)
			with self.subTest(detail=detail), as_user(user("manager")):
				self.assertEqual(engine.health(self.company)["failed"], failed)

	def test_a_document_out_of_the_scope_of_its_company_is_not_evaluated_again(self):
		name = self.waiting("Proposal")
		self.arrive(name)
		self.settings(self.company, evaluate_from="2026-12-01")
		self.assertEqual(self.recheck(), (0, 0))
		frappe.db.set_value(SETTINGS, self.company, {"evaluate_from": "2026-02-01", "evaluation_enabled": 0})
		self.assertEqual(self.recheck(), (0, 0))
		self.assertEqual(len(decisions_about(name)), 1)

	def test_the_same_result_again_records_and_logs_nothing_for_the_document(self):
		name = self.waiting("Proposal")
		self.log.lines.clear()
		for _sweep in range(3):
			self.assertEqual(self.recheck(), (1, 0))
		self.assertEqual(len(decisions_about(name)), 1)
		self.assertEqual(set(self.log.events()), {"rechecked"})
		self.assertFalse(any(name in line for line in self.log.lines))

	def test_the_sweep_looks_at_a_bounded_number_oldest_look_first_and_in_turn(self):
		names = [self.waiting("Proposal")] + [self.waiting(rule=False) for _index in range(2)]
		for index, name in enumerate(names):
			frappe.db.set_value(
				DECISION,
				decisions_about(name)[0].name,
				"creation",
				add_to_date(now_datetime(), minutes=index - 10),
				update_modified=False,
			)
		looked: list[str] = []

		def look(registry, row):
			looked.append(row.subject)
			return engine.SAME

		with mock.patch.object(engine, "_recheck", side_effect=look):
			for _sweep in range(3):
				self.assertEqual(self.recheck(limit=2), (2, 0))
			self.assertEqual(looked, [names[0], names[1], names[2], names[0], names[1], names[2]])
			looked.clear()
			frappe.cache.delete_value(engine.recheck_cursor(self.company))
			self.recheck(limit=2)
			self.assertEqual(looked, names[:2])

	def test_an_error_in_one_document_neither_stops_the_others_nor_raises_and_it_waits_a_day(self):
		first = self.waiting("Proposal")
		second = self.waiting(rule=False)
		for name in (first, second):
			self.arrive(name)
		released = engine._released_rules
		calls = []

		def fail_once(*arguments):
			calls.append(arguments)
			if len(calls) == 1:
				raise RuntimeError("broken")
			return released(*arguments)

		with mock.patch.object(engine, "_released_rules", side_effect=fail_once):
			self.assertEqual(self.recheck(), (1, 1))
		(failed,) = [name for name in (first, second) if len(decisions_about(name)) == 1]
		self.assertTrue(
			frappe.db.exists("Error Log", {"method": engine.ERROR_TITLE, "reference_name": failed})
		)
		self.assertIn("evaluation_failed", self.log.events())
		self.assertEqual(self.recheck(), (1, 0))
		self.assertEqual(len(decisions_about(failed)), 1)
		with mock.patch.object(engine, "_open_decisions", side_effect=RuntimeError("broken")):
			engine.sweep()
		self.assertIn("sweep_failed", self.log.events())

	def test_a_failed_execution_is_not_tried_again_by_the_sweep(self):
		def refuse(preview):
			frappe.throw("The test action refuses.")

		self.settings(self.company, automatic_allowed=1)
		self.use_registry(pack.engine_registry(execute=refuse))
		name = self.waiting("Automatic")
		self.arrive(name)
		self.assertEqual(self.recheck(), (1, 1))
		_first, failed = decisions_about(name)
		self.assertEqual((failed.outcome, failed.executed), ("Proposal", 0))
		self.assertEqual(codes(failed), ["sweep_result_changed", "execution_failed"])
		self.assertEqual(self.recheck(), (0, 0))
		self.assertEqual(len(decisions_about(name)), 2)

	def test_without_a_valid_acting_user_nothing_is_looked_at(self):
		name = self.waiting("Proposal")
		self.arrive(name)
		self.settings(self.company, acting_user=None)
		self.assertEqual(self.recheck(), (0, 0))
		self.assertEqual(len(decisions_about(name)), 1)


class DueTest(RecheckTestCase):
	"""A trigger whose documents become due for an evaluation as time passes names them (`Trigger.due`), and the sweep
	takes a second look at their open decisions without the age limit of the second look."""

	def use_due(self, names, calls=None):
		def due(company, day):
			if calls is not None:
				calls.append((company, day))
			table = frappe.qb.DocType("Bank Transaction")
			return frappe.qb.from_(table).where(table.name.isin(list(names) or [""]))

		self.use_registry(pack.engine_registry(due=due))

	def due(self, limit: int = engine.SWEEP_BATCH) -> tuple[int, int]:
		return engine._due_company(site_registry.registry(), self.company, limit)

	def test_a_due_document_past_the_age_limit_is_evaluated_again(self):
		name = self.waiting("Proposal")
		old = add_to_date(now_datetime(), days=-(engine.RECHECK_DAYS + 5))
		frappe.db.set_value(DECISION, decisions_about(name)[0].name, "creation", old, update_modified=False)
		self.arrive(name)
		self.assertEqual(self.recheck(), (0, 0))
		calls = []
		self.use_due([name], calls)
		self.assertEqual(self.due(), (1, 1))
		self.assertEqual(calls, [(self.company, frappe.utils.getdate())])
		_first, second = decisions_about(name)
		self.assertEqual((second.generation, second.outcome), (2, "Proposal"))
		self.assertEqual(codes(second), ["mode_proposal", "sweep_result_changed"])
		self.assertEqual(self.due(), (1, 0))

	def test_only_the_documents_the_trigger_names_are_looked_at(self):
		name = self.waiting("Proposal")
		self.arrive(name)
		self.use_due([])
		self.assertEqual(self.due(), (0, 0))
		self.assertEqual(len(decisions_about(name)), 1)

	def test_a_document_without_a_decision_is_left_to_the_first_evaluation(self):
		waiting_rule("Proposal", self.company, self.reference)
		with self.scheduled() as scheduled:
			name = transaction(company=self.company)
			self.use_due([name, "No Such Transaction"])
			self.assertEqual(self.due(), (0, 0))
		self.assertEqual(decisions_about(name), [])
		self.assertEqual([item for item in scheduled if item[1] != name], [])

	def test_an_executed_document_is_not_evaluated_again(self):
		self.settings(self.company, automatic_allowed=1)
		name = self.waiting("Automatic")
		self.arrive(name)
		self.use_due([name])
		self.assertEqual(self.due(), (1, 1))
		self.assertEqual(decisions_about(name)[-1].executed, 1)
		self.assertEqual(self.due(), (0, 0))
		self.assertEqual(len(decisions_about(name)), 2)

	def test_the_batch_is_bounded_and_goes_round(self):
		first = self.waiting("Proposal")
		second = self.waiting(rule=False)
		self.use_due([first, second])
		looked = [self.due(limit=1)[0] for _ in range(2)]
		self.assertEqual(looked, [1, 1])
		self.assertEqual(self.due(limit=5), (2, 0))

	def test_a_failing_query_of_due_documents_is_logged_and_fails_nothing(self):
		def due(company, day):
			raise ValueError("broken")

		self.use_registry(pack.engine_registry(due=due))
		self.assertEqual(self.due(), (0, 0))
		self.assertIn("sweep_failed", self.log.events())

	def test_a_document_whose_evaluation_failed_lately_waits_a_day(self):
		name = self.waiting("Proposal")
		self.arrive(name)
		frappe.get_doc(
			{
				"doctype": "Error Log",
				"method": engine.ERROR_TITLE,
				"error": "invented",
				"reference_doctype": "Bank Transaction",
				"reference_name": name,
			}
		).insert(ignore_permissions=True)
		self.use_due([name])
		self.assertEqual(self.due(), (0, 0))
		frappe.db.delete("Error Log", {"method": engine.ERROR_TITLE, "reference_name": name})
		self.assertEqual(self.due(), (1, 1))

	def test_decisions_that_are_no_longer_open_take_no_place_in_the_batch(self):
		handled = [self.waiting("Proposal") for _ in range(3)]
		for subject in handled:
			frappe.db.set_value(DECISION, decisions_about(subject)[0].name, "review", "Rejected")
		waiting = self.waiting(rule=False)
		self.arrive(waiting)
		self.use_due([*handled, waiting])
		self.assertEqual(self.due(limit=1), (1, 1))
		self.assertEqual(len(decisions_about(waiting)), 2)
		self.assertEqual([len(decisions_about(subject)) for subject in handled], [1, 1, 1])

	def test_the_sweep_and_sweep_now_take_the_second_look_at_due_documents(self):
		name = self.waiting("Proposal")
		old = add_to_date(now_datetime(), days=-(engine.RECHECK_DAYS + 5))
		frappe.db.set_value(DECISION, decisions_about(name)[0].name, "creation", old, update_modified=False)
		self.arrive(name)
		self.use_due([name])
		with as_user(user("manager")):
			result = engine.run_sweep(self.company)
		self.assertEqual((result["rechecked"], result["changed"]), (1, 1))
		self.assertEqual(len(decisions_about(name)), 2)


def subjects(scheduled: list[tuple]) -> list[str]:
	return [subject for _type, subject, _generation in scheduled]


class ModeChangeTest(RecheckTestCase):
	"""A change of the mode of a released rule has its open decisions evaluated again in the new mode."""

	def shadow_decisions(self, count: int):
		"""A released rule of the company in the mode Shadow and transactions with a certain shadow decision each,
		created a minute apart in the order given."""
		rule = transaction_rule("Shadow", company=self.company)
		names = []
		for index in range(count):
			with self.scheduled():
				name = transaction(company=self.company)
			engine.evaluate("Bank Transaction", name, 1)
			(decision,) = decisions_about(name)
			self.assertEqual((decision.outcome, decision.mode), ("Certain", "Shadow"))
			frappe.db.set_value(
				DECISION,
				decision.name,
				"creation",
				add_to_date(now_datetime(), minutes=index - 10),
				update_modified=False,
			)
			names.append(name)
		return rule, names

	def change(self, rule, mode: str) -> None:
		with as_user(user("manager")):
			rules.change_mode(rule.name, mode, "For the test")

	def again(self, limit: int = engine.SWEEP_BATCH) -> list[tuple]:
		with self.scheduled() as scheduled:
			engine._evaluate_after_mode_change(site_registry.registry(), self.company, limit)
		return scheduled

	def pending(self, rule) -> int:
		with as_user(user("reviewer")):
			return engine.evaluated_again(rule.name)

	def test_shadow_to_proposal_turns_the_open_decisions_into_proposals(self):
		rule, names = self.shadow_decisions(2)
		self.assertEqual(self.recheck(), (0, 0))
		self.assertEqual(self.pending(rule), 0)
		self.change(rule, "Proposal")
		self.assertEqual(self.pending(rule), 2)
		self.assertEqual(self.again(), [("Bank Transaction", name, 2) for name in names])
		for name in names:
			engine.evaluate("Bank Transaction", name, 2)
			_first, second = decisions_about(name)
			self.assertEqual((second.outcome, second.mode, second.executed), ("Proposal", "Proposal", 0))
			self.assertEqual(codes(second), ["mode_proposal"])
		queue = {row.subject for row in decisions.open_proposals(self.company, limit=1000)}
		self.assertEqual(queue, set(names))
		self.assertEqual(self.pending(rule), 0)
		self.assertEqual(self.again(), [])

	def by_hand(self, name: str, *, agreeing: bool = True) -> None:
		"""A person settles the transaction: a ToDo that says what the shadow decision said, or something else."""
		(decision,) = decisions_about(name)
		preview = json.loads(frappe.db.get_value(DECISION, decision.name, "preview"))
		text = f"{preview['description']}: {preview['note']}" if agreeing else "Done otherwise by hand"
		frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": text,
				"reference_type": "Bank Transaction",
				"reference_name": name,
			}
		).insert(ignore_permissions=True)

	def test_a_case_a_person_settled_stays_settled_and_only_the_open_one_is_evaluated_again(self):
		rule, names = self.shadow_decisions(4)
		compared, settled, otherwise, still_open = names
		self.by_hand(compared)
		engine._compare_pending(site_registry.registry(), 100, self.company)
		self.by_hand(settled)
		self.by_hand(otherwise, agreeing=False)
		self.change(rule, "Proposal")
		self.assertEqual(self.again(), [("Bank Transaction", still_open, 2)])
		agreements = {
			name: frappe.db.get_value(DECISION, decisions_about(name)[0].name, "shadow_agreement")
			for name in names
		}
		self.assertEqual(
			agreements,
			{compared: "Agreed", settled: "Agreed", otherwise: "Disagreed", still_open: "Unknown"},
		)
		self.assertEqual(self.pending(rule), 1)
		self.assertEqual(self.again(), [("Bank Transaction", still_open, 2)])

	def test_executed_rejected_superseded_and_later_decisions_are_left_alone(self):
		rule = transaction_rule("Proposal", company=self.company)
		found = {}
		for key in ("open", "rejected", "superseded", "executed"):
			with self.scheduled():
				found[key] = transaction(company=self.company)
			engine.evaluate("Bank Transaction", found[key], 1)
		engine.evaluate("Bank Transaction", found["superseded"], 2)
		with as_user(user("manager")):
			decisions.reject(decisions_about(found["rejected"])[0].name, "Booked by hand")
			decisions.confirm(decisions_about(found["executed"])[0].name)
		self.change(rule, "Shadow")
		with self.scheduled():
			later = transaction(company=self.company)
		engine.evaluate("Bank Transaction", later, 1)
		self.assertEqual(
			sorted(self.again()),
			sorted([("Bank Transaction", found["open"], 2), ("Bank Transaction", found["superseded"], 3)]),
		)
		self.assertEqual(self.pending(rule), 2)

	def test_a_bounded_batch_each_time_in_turn_and_the_sweep_resumes_it(self):
		rule, names = self.shadow_decisions(3)
		self.change(rule, "Proposal")
		self.assertEqual(subjects(self.again(limit=2)), names[:2])
		self.assertEqual(subjects(self.again(limit=2)), [names[2], names[0]])
		with self.scheduled() as scheduled:
			engine.sweep()
		self.assertEqual({subject for subject in subjects(scheduled) if subject in names}, set(names))
		with as_user(user("manager")), self.scheduled():
			self.assertEqual(engine.run_sweep(self.company)["evaluated_again"], 3)

	def test_nothing_out_of_scope_or_past_the_age_limit_and_nothing_twice_once_evaluated(self):
		rule, names = self.shadow_decisions(2)
		frappe.db.set_value(
			DECISION,
			decisions_about(names[0])[0].name,
			"creation",
			add_to_date(now_datetime(), days=-(engine.RECHECK_DAYS + 1)),
			update_modified=False,
		)
		self.change(rule, "Proposal")
		self.assertEqual(self.again(), [("Bank Transaction", names[1], 2)])
		self.settings(self.company, evaluate_from="2026-12-01")
		self.assertEqual(self.again(), [])
		frappe.db.set_value(SETTINGS, self.company, {"evaluate_from": "2026-02-01", "evaluation_enabled": 0})
		self.assertEqual(self.again(), [])
		self.assertEqual(self.pending(rule), 0)
		frappe.db.set_value(SETTINGS, self.company, "evaluation_enabled", 1)
		frappe.db.set_value("Bank Transaction", names[1], "docstatus", 2)
		self.assertEqual(self.again(), [])

	def test_a_change_of_mode_schedules_a_pass_after_the_commit(self):
		rule, _names = self.shadow_decisions(1)
		self.change(rule, "Proposal")
		# Callbacks of earlier tests may stay queued, as no test commits; this test looks for its own company.
		queued = [
			function.args
			for function in frappe.db.after_commit._functions
			if getattr(function, "func", None) is rules.evaluate_again_later
		]
		self.assertEqual(queued.count((self.company,)), 1)
		rules.evaluate_again_later(self.company)
		(job,) = [call for call in self.calls if call["method"] == engine.MODE_CHANGE_JOB]
		self.assertEqual(
			(job["job_id"], job["deduplicate"], job["company"]),
			(f"automatisierungsbote:mode_change:{self.company}", True, self.company),
		)
		with self.scheduled() as scheduled:
			self.assertEqual(engine.evaluate_after_mode_change(self.company), 1)
		self.assertEqual(len(scheduled), 1)
		with mock.patch.object(engine, "_mode_changes", side_effect=RuntimeError("broken")):
			self.assertEqual(engine.evaluate_after_mode_change(self.company), 0)
		self.assertIn("sweep_failed", self.log.events())

	def test_the_count_is_for_those_who_read_the_rule(self):
		rule, _names = self.shadow_decisions(1)
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			engine.evaluated_again(rule.name)


def _recheck_in_own_connection(site: str, sites_path: str, company: str, barrier, results: list, index: int):
	frappe.init(site, sites_path=sites_path)
	frappe.connect()
	try:
		frappe.set_user("Administrator")
		with site_registry.using(pack.engine_registry()):
			barrier.wait(timeout=30)
			results[index] = engine._recheck_company(site_registry.registry(), company)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- each thread is a worker of its own
	finally:
		frappe.destroy()


def _hold_in_own_connection(site: str, sites_path: str, record: str, held, release):
	"""A person handling a decision: its row stays locked until `release` is set."""
	frappe.init(site, sites_path=sites_path)
	frappe.connect()
	try:
		frappe.db.get_value(DECISION, record, "name", for_update=True)
		held.set()
		release.wait(timeout=30)
		frappe.db.rollback()
	finally:
		frappe.destroy()


class RecheckConcurrencyTest(RecheckTestCase):
	"""Workers in connections of their own, on data the test commits; the company of the test and all it holds are
	removed at the end."""

	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()
		helpers.remove_when_done(self, "Company", self.company)
		helpers.remove_when_done(self, SETTINGS, self.company)

	def tearDown(self):
		frappe.db.rollback()
		for doctype in (RULE, "Bank Transaction", DECISION):
			for name in frappe.get_all(doctype, {"company": self.company}, pluck="name"):
				helpers.remove_when_done(self, doctype, name)
		super().tearDown()

	def test_two_workers_sweeping_at_once_record_one_new_generation(self):
		name = self.waiting("Proposal")
		self.arrive(name)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the workers read the decision in their own connections
		results: list = [None, None]
		barrier = threading.Barrier(2)
		threads = [
			threading.Thread(
				target=_recheck_in_own_connection,
				args=(frappe.local.site, frappe.local.sites_path, self.company, barrier, results, index),
			)
			for index in range(2)
		]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join()
		self.assertEqual(sum(changed for _looked, changed in results), 1, results)
		self.assertEqual([row.generation for row in decisions_about(name)], [1, 2])

	def test_a_decision_a_person_is_handling_is_skipped(self):
		name = self.waiting("Proposal")
		self.arrive(name)
		record = decisions_about(name)[0].name
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the person holds the decision in an own connection
		held, release = threading.Event(), threading.Event()
		holder = threading.Thread(
			target=_hold_in_own_connection,
			args=(frappe.local.site, frappe.local.sites_path, record, held, release),
		)
		holder.start()
		try:
			self.assertTrue(held.wait(timeout=30))
			self.assertEqual(self.recheck(), (0, 0))
		finally:
			release.set()
			holder.join()
		self.assertEqual(len(decisions_about(name)), 1)
		self.assertEqual(self.recheck(), (1, 1))


class ComparisonTest(EngineTestCase):
	"""The sweep asks the comparer of a trigger about each shadow decision not compared yet and stores what it
	says once, in the decision log."""

	def setUp(self):
		super().setUp()
		patcher = mock.patch.object(
			decisions, "record_shadow_comparison", wraps=decisions.record_shadow_comparison
		)
		self.store = patcher.start()
		self.addCleanup(patcher.stop)

	def comparison(self, record: str) -> tuple:
		return frappe.db.get_value(
			DECISION, record, ["shadow_agreement", "comparison_basis", "compared_type", "compared_document"]
		)

	def test_a_shadow_decision_is_compared_once_when_a_person_has_done_something(self):
		transaction_rule("Shadow")
		name = transaction()
		record = engine.evaluate("Bank Transaction", name, 1)
		registry = site_registry.registry()
		self.assertEqual(engine._compare_pending(registry, 1000), 0)
		self.assertEqual(self.comparison(record)[0] or "Unknown", "Unknown")
		preview = json.loads(frappe.db.get_value(DECISION, record, "preview"))
		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": f"{preview['description']}: {preview['note']}",
				"reference_type": "Bank Transaction",
				"reference_name": name,
			}
		).insert(ignore_permissions=True)
		engine._compare_pending(registry, 1000)
		self.assertEqual(self.comparison(record), ("Agreed", "todo_compared", "ToDo", todo.name))
		engine._compare_pending(registry, 1000)
		self.assertEqual([call.args[0] for call in self.store.call_args_list].count(record), 1)
		self.assertIn("compared", self.log.events())
		self.assertNotIn(record, [row.name for row in engine._pending_comparisons(1000)])

	def test_a_comparer_that_fails_stores_nothing(self):
		def refuse(document, preview):
			raise RuntimeError("the comparer refuses")

		transaction_rule("Shadow")
		name = transaction()
		record = engine.evaluate("Bank Transaction", name, 1)
		engine._compare_pending(pack.engine_registry(compare=refuse), 1000)
		self.assertEqual(self.comparison(record)[0] or "Unknown", "Unknown")
		self.assertNotIn(record, [call.args[0] for call in self.store.call_args_list])
		self.assertIn("comparison_failed", self.log.events())


class ComparisonLimitsTest(EngineTestCase):
	"""What the sweep does not ask about, and what it asks about again."""

	def comparison(self, record: str) -> tuple:
		return frappe.db.get_value(
			DECISION, record, ["shadow_agreement", "comparison_basis", "compared_type", "compared_document"]
		)

	def todo(self, name: str, record: str, *, agreeing: bool = True) -> str:
		preview = json.loads(frappe.db.get_value(DECISION, record, "preview"))
		description = f"{preview['description']}: {preview['note']}" if agreeing else "Booked otherwise"
		return (
			frappe.get_doc(
				{
					"doctype": "ToDo",
					"description": description,
					"reference_type": "Bank Transaction",
					"reference_name": name,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def counted(self, rule) -> tuple[int, int]:
		verdict = rules.gate_verdict(frappe.get_doc(RULE, rule.name))
		return verdict.counted, verdict.agreed

	def test_the_shadow_decisions_of_an_action_that_is_not_compared_are_never_asked_about(self):
		compare = mock.Mock(side_effect=pack.compare)
		self.use_registry(pack.engine_registry(compare=compare))
		rule = transaction_rule("Shadow", action=pack.NOTE_ACTION)
		name = transaction()
		record = engine.evaluate("Bank Transaction", name, 1)
		self.todo(name, record)
		self.assertNotIn(record, [row.name for row in engine._pending_comparisons(1000)])
		engine._compare_pending(site_registry.registry(), 1000)
		self.assertNotIn(name, [call.args[0].name for call in compare.call_args_list])
		self.assertEqual(self.comparison(record)[0] or "Unknown", "Unknown")
		self.assertEqual(self.counted(rule), (0, 0))

	def test_a_comparison_whose_compared_document_is_gone_is_asked_again(self):
		rule = transaction_rule("Shadow")
		name = transaction()
		record = engine.evaluate("Bank Transaction", name, 1)
		registry = site_registry.registry()
		todo = self.todo(name, record)
		engine._compare_pending(registry, 1000)
		self.assertEqual(self.comparison(record), ("Agreed", "todo_compared", "ToDo", todo))
		self.assertEqual(self.counted(rule), (1, 1))
		self.assertEqual(engine._compare_again(registry, 1000), 0)
		frappe.delete_doc("ToDo", todo, ignore_permissions=True, force=True)
		self.assertEqual(engine._compare_again(registry, 0), 0)
		self.assertEqual(engine._compare_again(registry, 1000), 1)
		self.assertEqual(self.comparison(record), ("Unknown", "nothing_done_yet", None, None))
		self.assertEqual(self.counted(rule), (0, 0))
		self.assertIn(record, [row.name for row in engine._pending_comparisons(1000)])
		other = self.todo(name, record, agreeing=False)
		engine._compare_pending(registry, 1000)
		self.assertEqual(self.comparison(record), ("Disagreed", "todo_compared", "ToDo", other))
		self.assertEqual(self.counted(rule), (1, 0))
		self.assertEqual(engine._compare_again(registry, 1000), 0)
		self.assertIn("comparison_withdrawn", self.log.events())


class LogTest(EngineTestCase):
	def test_the_log_of_a_full_run_holds_ids_classes_and_codes_only(self):
		root = logging.getLogger()
		root.addHandler(self.log)
		self.addCleanup(root.removeHandler, self.log)
		self.settings(automatic_allowed=1)
		transaction_rule("Automatic")
		with self.scheduled():
			name = transaction(
				description=f"{fee_text()} {INVENTED_DESCRIPTION}",
				amount=float(INVENTED_AMOUNT),
				reference=INVENTED_REFERENCE,
			)
			failed = transaction(
				description=f"{fee_text()} {INVENTED_DESCRIPTION}", amount=float(INVENTED_AMOUNT)
			)
		engine.evaluate("Bank Transaction", name, 1)
		with mock.patch.object(engine, "_released_rules", side_effect=RuntimeError(INVENTED_DESCRIPTION)):
			engine.evaluate("Bank Transaction", failed, 1)
		with as_user(user("manager")), self.scheduled():
			engine.run_sweep(COMPANY)
		self.assertTrue(self.log.lines)
		errors = frappe.get_all("Error Log", filters={"method": engine.ERROR_TITLE}, pluck="error")
		for text in (*self.log.lines, *errors):
			for value in (INVENTED_DESCRIPTION, INVENTED_REFERENCE, INVENTED_AMOUNT, "4711", "Quorvex"):
				with self.subTest(line=text, value=value):
					self.assertNotIn(value, text)
		self.assertTrue(
			all(line.startswith("automatisierungsbote event=") for line in self.log.lines if "event=" in line)
		)

	def test_a_step_that_fails_is_rolled_back_to_its_savepoint(self):
		name = transaction()

		def write_then_fail():
			frappe.get_doc({"doctype": "ToDo", "description": "Written by a failing provider"}).insert(
				ignore_permissions=True
			)
			raise RuntimeError("the provider refuses")

		with self.assertRaises(StepFailed):
			engine._step(f"Bank Transaction:{name}", "facts", write_then_fail)
		self.assertFalse(frappe.db.exists("ToDo", {"description": "Written by a failing provider"}))
		self.assertEqual(engine._step(f"Bank Transaction:{name}", "facts", lambda: 3), 3)


class ShadowBesideTest(RecheckTestCase):
	"""A rule in the mode Shadow changes nothing a person sees: the decision of the case is that of the other rules, and
	the result of the rule in Shadow is recorded beside it, compared like any shadow decision and counted by the gate."""

	def beside(self, decision: str) -> list:
		return frappe.get_all(
			DECISION,
			filters={"subject_type": DECISION, "subject": decision},
			fields=["name", "generation", "outcome", "mode", "executed", "rule", "preview", "rule_hash"],
			order_by="generation asc",
		)

	def evaluated(self):
		visible_rule = transaction_rule("Proposal", company=self.company)
		shadow_rule = transaction_rule("Shadow", company=self.company, title="A second look")
		with self.scheduled():
			name = transaction(company=self.company)
		engine.evaluate("Bank Transaction", name, 1)
		return visible_rule, shadow_rule, name

	def test_the_decision_is_that_of_the_rule_in_proposal_and_the_shadow_result_is_beside_it(self):
		visible_rule, shadow_rule, name = self.evaluated()
		(decision,) = decisions_about(name)
		self.assertEqual((decision.outcome, decision.mode, decision.executed), ("Proposal", "Proposal", 0))
		self.assertEqual(codes(decision), ["mode_proposal"])
		self.assertEqual(frappe.db.get_value(DECISION, decision.name, "rule"), visible_rule.name)
		(result,) = self.beside(decision.name)
		self.assertEqual(
			(result.outcome, result.mode, result.executed, result.rule),
			("Certain", "Shadow", 0, shadow_rule.name),
		)
		self.assertTrue(result.preview)
		self.assertEqual(
			decisions.document_of(frappe._dict(subject_type=DECISION, subject=decision.name)),
			("Bank Transaction", name),
		)

	def test_nothing_asks_for_a_second_look_at_the_result_beside_it(self):
		_visible, _shadow, name = self.evaluated()
		self.assertEqual(self.recheck(), (1, 0))
		self.assertEqual(len(decisions_about(name)), 1)

	def test_the_result_is_compared_and_counted_by_the_gate_of_its_rule(self):
		_visible, shadow_rule, name = self.evaluated()
		(decision,) = decisions_about(name)
		(result,) = self.beside(decision.name)
		self.assertIn(result.name, [row.name for row in engine._pending_comparisons(1000, self.company)])
		(record,) = decisions.shadow_records(shadow_rule.content_hash)
		self.assertTrue(record.checks_passed)
		self.assertIsNone(record.agreed)

	def test_the_result_is_not_a_decision_about_the_document_and_is_recorded_once(self):
		_visible, _shadow, name = self.evaluated()
		self.assertEqual(len(decisions_about(name)), 1)
		engine.evaluate("Bank Transaction", name, 1)
		self.assertEqual(len(decisions_about(name)), 1)
		(decision,) = decisions_about(name)
		self.assertEqual(len(self.beside(decision.name)), 1)
