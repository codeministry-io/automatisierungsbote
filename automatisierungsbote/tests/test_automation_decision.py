"""The decision log on a site: only the app's own code writes a decision, nobody else, not even the Administrator,
whether through the desk, REST, set_value or Data Import; a decision stays while its document or what it created
exists; one decision per document and evaluation, also when two connections write at once; and what a person does
with a proposal: confirm it, change it, reject it, and undo what was executed, with the test pack on a real site."""

import json
import re
import threading
from dataclasses import replace

import frappe
from frappe.core.doctype.data_import.importer import Importer
from frappe.tests import IntegrationTestCase

from automatisierungsbote import decisions, rules, site_registry
from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.decision import Decision, Subject
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import RuleEvaluation, derive_outcome
from automatisierungsbote.core.registry import Check, Remedy, build
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.records.decisions import read_confirmation
from automatisierungsbote.tests import helpers, pack
from automatisierungsbote.tests.helpers import COMPANY, as_user, make_rule, user

setUpModule, tearDownModule = helpers.site_guard()

DECISION = "Automation Decision"


def make_note(title: str = "Invoice RE-1001") -> str:
	"""A note as the subject of a decision; its title is invented."""
	return (
		frappe.get_doc({"doctype": "Note", "title": f"{title} {frappe.generate_hash(length=6)}", "public": 0})
		.insert(ignore_permissions=True)
		.name
	)


def released_rule(mode: str = "Proposal"):
	rule = make_rule(f"test.d{frappe.generate_hash(length=10)}", release=True)
	if mode != "Shadow":
		with as_user(user("manager")):
			rules.change_mode(rule.name, mode, "For the test")
	return frappe.get_doc("Automation Rule", rule.name)


def proposal(note: str, rule, generation: int = 1, *, facts=None) -> Decision:
	"""The decision the engine would record for a note on which the rule matched in the mode proposal."""
	facts = (
		facts
		if facts is not None
		else {pack.TITLE: frappe.db.get_value("Note", note, "title"), pack.PUBLIC: False}
	)
	parameters = json.loads(rule.parameters)
	preview = pack.build(facts, parameters)
	check = pack.described(facts, preview)
	verdict = derive_outcome(
		[
			RuleEvaluation(
				RuleRef(rule.rule_key, rule.version, rule.content_hash),
				RuleState.RELEASED,
				Mode(rule.mode.lower()),
				Truth.TRUE,
				checks=(check,),
			)
		],
		automatic_allowed=False,
	)
	return Decision.from_verdict(
		Subject("Note", note), generation, verdict, facts=facts, checks=(check,), preview=preview
	)


def own_shadow_records(rule) -> list:
	"""The shadow records of the gate for the hash of the rule, of this rule only: rules of the same content share the
	hash, and the gate tells them apart by their key."""
	return [
		record
		for record in decisions.shadow_records(rule.content_hash)
		if record.subject.rule_key == rule.rule_key
	]


def nothing(note: str, generation: int = 1) -> Decision:
	verdict = derive_outcome([], automatic_allowed=False)
	return Decision.from_verdict(Subject("Note", note), generation, verdict, facts={})


class DecisionTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def setUp(self):
		context = helpers.test_pack()
		context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)


class WriterTest(DecisionTestCase):
	def test_records_the_decision_as_the_core_made_it(self):
		rule = released_rule()
		note = make_note()
		name = decisions.record(proposal(note, rule), company=COMPANY)
		stored = frappe.get_doc(DECISION, name)
		self.assertEqual(
			(stored.subject_type, stored.subject, stored.company, stored.generation),
			("Note", note, COMPANY, 1),
		)
		self.assertEqual((stored.outcome, stored.mode, stored.executed), ("Proposal", "Proposal", 0))
		self.assertEqual(
			(stored.rule, stored.rule_key, stored.rule_version, stored.rule_hash),
			(rule.name, rule.rule_key, 1, rule.content_hash),
		)
		self.assertEqual([(row.check_name, row.passed) for row in stored.checks], [(pack.CHECK, 1)])
		self.assertEqual(json.loads(stored.reasons), [{"code": "mode_proposal", "detail": ""}])
		self.assertIn("Check the invoice", stored.preview)

	def test_refuses_a_decision_on_a_rule_whose_hash_differs(self):
		rule = released_rule()
		made = proposal(make_note(), rule)
		forged = Decision.from_verdict(
			made.subject,
			1,
			derive_outcome(
				[
					RuleEvaluation(
						RuleRef(rule.rule_key, 1, "f" * 64), RuleState.RELEASED, Mode.PROPOSAL, Truth.TRUE
					)
				],
				automatic_allowed=False,
			),
			facts={},
		)
		with self.assertRaises(frappe.ValidationError):
			decisions.record(forged, company=COMPANY)

	def test_refuses_a_subject_that_does_not_exist_and_a_company_that_does_not(self):
		with self.assertRaises(frappe.ValidationError):
			decisions.record(nothing("No such note"), company=COMPANY)
		with self.assertRaises(frappe.ValidationError):
			decisions.record(nothing(make_note()), company="No Such Company")

	def test_one_decision_per_subject_and_generation(self):
		note = make_note()
		decisions.record(nothing(note, 1), company=COMPANY)
		with self.assertRaises(decisions.DecisionExists):
			decisions.record(nothing(note, 1), company=COMPANY)
		decisions.record(nothing(note, 2), company=COMPANY)
		self.assertEqual([row.generation for row in decisions.decisions_of("Note", note)], [1, 2])

	def test_the_queries_of_the_queue_and_the_gate(self):
		rule = released_rule()
		open_one = decisions.record(proposal(make_note(), rule), company=COMPANY)
		rejected = decisions.record(proposal(make_note(), rule), company=COMPANY)
		with as_user(user("manager")):
			decisions.reject(rejected, "Not an invoice")
		names = [row.name for row in decisions.open_proposals(COMPANY)]
		self.assertIn(open_one, names)
		self.assertNotIn(rejected, names)
		self.assertNotIn(open_one, [row.name for row in decisions.open_proposals(helpers.OTHER_COMPANY)])
		shadow = released_rule("Shadow")
		decisions.record(proposal(make_note(), shadow), company=COMPANY)
		(record,) = own_shadow_records(shadow)
		self.assertEqual(
			(record.subject.rule_hash, record.checks_passed, record.agreed), (shadow.content_hash, True, None)
		)
		self.assertIsNotNone(record.decided_at.utcoffset())

	def test_the_gate_counts_a_shadow_decision_that_failed_only_a_check_of_confirmation(self):
		# Rules of the same content share the hash, so the decisions of this test must not reach the others.
		frappe.db.savepoint("confirmation_check")
		self.addCleanup(frappe.db.rollback, save_point="confirmation_check")
		registry = pack.registry()
		registry.declare(Check("test.capped", pack.described, confirmation_only=True), pack=pack.NAME)
		shadow = released_rule("Shadow")
		capped = CheckResult("test.capped", False, Reason("cap_not_set"))
		other = CheckResult("test.other", False, Reason("not_right"))
		for failed in (capped, other):
			decision = proposal(make_note(), shadow)
			decisions.record(replace(decision, checks=(*decision.checks, failed)), company=COMPANY)
		with site_registry.using(registry):
			records = own_shadow_records(shadow)
		self.assertEqual([record.checks_passed for record in records], [True, False])

	def test_the_gate_never_counts_a_decision_that_failed_a_check_whose_failure_is_no_evidence(self):
		frappe.db.savepoint("doubt_check")
		self.addCleanup(frappe.db.rollback, save_point="doubt_check")
		registry = pack.registry()
		registry.declare(Check("test.capped", pack.described, confirmation_only=True), pack=pack.NAME)
		registry.declare(
			Check("test.doubtful", pack.described, confirmation_only=True, counts_as_evidence=False),
			pack=pack.NAME,
		)
		shadow = released_rule("Shadow")
		capped = CheckResult("test.capped", False, Reason("cap_not_set"))
		doubtful = CheckResult("test.doubtful", False, Reason("account_in_doubt"))
		for failed in ((capped,), (doubtful,), (capped, doubtful)):
			decision = proposal(make_note(), shadow)
			decisions.record(replace(decision, checks=(*decision.checks, *failed)), company=COMPANY)
		with site_registry.using(registry):
			records = own_shadow_records(shadow)
		self.assertEqual([record.checks_passed for record in records], [True, False, False])

	def test_the_gate_reads_the_version_of_the_follow_up_without_loading_the_canonical_form(self):
		sql = decisions.shadow_query("a" * 64).get_sql()
		if frappe.db.db_type == "postgres":
			self.skipTest("the database reads the form only on MariaDB")
		wrapped = re.findall(r"JSON_(?:VALID|EXISTS|VALUE)\(`canonical_json`", sql)
		self.assertEqual((len(wrapped), sql.count("canonical_json")), (3, 3))

	def test_the_version_of_the_follow_up_is_read_by_the_database_and_an_unreadable_form_is_no_evidence(self):
		frappe.db.savepoint("follow_up")
		self.addCleanup(frappe.db.rollback, save_point="follow_up")
		shadow = released_rule("Shadow")
		decisions.record(proposal(make_note(), shadow), company=COMPANY)
		(name,) = frappe.get_all(
			"Automation Decision",
			{"rule_hash": shadow.content_hash, "rule_key": shadow.rule_key},
			pluck="name",
		)
		frappe.db.set_value(
			"Automation Decision",
			name,
			{"prompt_template": "documents.structure", "template_version": 1, "model": "example-model"},
			update_modified=False,
		)
		for form, expected in (
			(json.dumps({"model_call": {"then": {"template_version": 2}}}), (2, True)),
			(json.dumps({"model_call": {"template": "documents.structure"}}), (None, True)),
			('{"model_call": {"then": ', (None, False)),
		):
			with self.subTest(form=form):
				frappe.db.set_value(
					"Automation Decision", name, "canonical_json", form, update_modified=False
				)
				(record,) = own_shadow_records(shadow)
				self.assertEqual((record.subject.follow_up_version, record.checks_passed), expected)

	def test_a_kept_answer_of_the_gate_does_not_outlive_a_new_version_of_the_follow_up(self):
		from types import SimpleNamespace
		from unittest import mock

		from automatisierungsbote import engine
		from automatisierungsbote.core.gate import GateSubject

		doc = SimpleNamespace(name=f"RULE-{frappe.generate_hash(length=8)}", content_hash="b" * 64)
		asked = []

		def subject(version):
			return GateSubject("b" * 64, "t.x", 1, "m", rule_key="t.x", follow_up_version=version)

		for version in (1, 2, 2):
			with (
				mock.patch.object(rules, "gate_subject", return_value=subject(version)),
				mock.patch.object(
					rules,
					"gate_verdict",
					side_effect=lambda _doc: asked.append(1) or SimpleNamespace(passed=True),
				),
			):
				self.assertTrue(engine._proven(doc))
			self.addCleanup(
				frappe.cache.delete_value,
				engine.GATE_KEY.format(rule=doc.name, hash=doc.content_hash, models="m", follow_up=version),
			)
		self.assertEqual(len(asked), 2)

	def test_the_subject_of_the_gate_names_the_version_of_the_follow_up_the_registry_holds(self):
		from automatisierungsbote.packs import documents
		from automatisierungsbote.packs.documents import line_accounts

		with site_registry.using(build([documents])):
			self.assertEqual(rules._follow_up_version("documents.structure"), line_accounts.TEMPLATE.version)
			self.assertIsNone(rules._follow_up_version("documents.line_accounts"))
			self.assertIsNone(rules._follow_up_version("no.such_template"))


def _write_in_own_connection(site: str, sites_path: str, note: str, barrier, results: list, index: int):
	frappe.init(site, sites_path=sites_path)
	frappe.connect()
	try:
		frappe.set_user("Administrator")
		barrier.wait(timeout=30)
		try:
			results[index] = decisions.record(nothing(note, 1), company=COMPANY)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- each thread is a connection of its own
		except decisions.DecisionExists:
			frappe.db.rollback()
			results[index] = "exists"
	finally:
		frappe.destroy()


class ConcurrencyTest(DecisionTestCase):
	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()

	def test_two_connections_writing_the_same_decision_at_once_record_it_once(self):
		note = helpers.remove_when_done(self, "Note", make_note())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the threads read the note in their own connections
		results: list = [None, None]
		barrier = threading.Barrier(2)
		threads = [
			threading.Thread(
				target=_write_in_own_connection,
				args=(frappe.local.site, frappe.local.sites_path, note, barrier, results, index),
			)
			for index in range(2)
		]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join()
		for name in frappe.get_all(DECISION, {"subject_type": "Note", "subject": note}, pluck="name"):
			helpers.remove_when_done(self, DECISION, name)
		self.assertEqual(sorted(result == "exists" for result in results), [False, True], results)
		self.assertEqual(frappe.db.count(DECISION, {"subject_type": "Note", "subject": note}), 1)


class GuardTest(DecisionTestCase):
	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()
		self.note = make_note()
		self.name = decisions.record(nothing(self.note), company=COMPANY)

	def assert_unchanged(self):
		stored = frappe.get_doc(DECISION, self.name)
		self.assertEqual((stored.outcome, stored.executed, stored.review or ""), ("None", 0, ""))

	def test_nobody_makes_a_decision_in_the_desk_not_even_the_administrator(self):
		with as_user("Administrator"), self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": DECISION,
					"subject_type": "Note",
					"subject": self.note,
					"company": COMPANY,
					"generation": 9,
				}
			).insert()

	def test_nobody_changes_a_decision_in_the_desk_or_with_set_value(self):
		with as_user("Administrator"):
			stored = frappe.get_doc(DECISION, self.name)
			stored.outcome = "Certain"
			with self.assertRaises(frappe.ValidationError):
				stored.save()
			with self.assertRaises(frappe.ValidationError):
				frappe.client.set_value(DECISION, self.name, "executed", 1)
		self.assert_unchanged()

	def test_rest_cannot_make_change_or_delete_a_decision_for_any_role(self):
		helpers.remove_when_done(self, "Note", self.note)
		helpers.remove_when_done(self, DECISION, self.name)
		for key in ("manager", "system_manager", "accounts_manager"):
			token = helpers.api_token(user(key))
			with self.subTest(user=key):
				made = helpers.request(
					"POST",
					f"/api/resource/{DECISION}",
					token,
					json={"subject_type": "Note", "subject": self.note, "company": COMPANY, "generation": 7},
				)
				self.assertGreaterEqual(made.status, 400, made.text)
				changed = helpers.request(
					"PUT", f"/api/resource/{DECISION}/{self.name}", token, json={"executed": 1}
				)
				self.assertGreaterEqual(changed.status, 400, changed.text)
				deleted = helpers.request("DELETE", f"/api/resource/{DECISION}/{self.name}", token)
				self.assertGreaterEqual(deleted.status, 400, deleted.text)
		self.assert_unchanged()
		self.assertEqual(frappe.db.count(DECISION, {"subject": self.note}), 1)

	def test_data_import_cannot_make_or_change_a_decision(self):
		instance = object.__new__(Importer)
		instance.doctype = DECISION
		instance.data_import = frappe.get_doc({"doctype": "Data Import", "reference_doctype": DECISION})
		instance._uses_tree_aliases = False
		with as_user("Administrator"):
			with self.assertRaises(frappe.ValidationError):
				instance.insert_record(
					frappe._dict(
						{"subject_type": "Note", "subject": self.note, "company": COMPANY, "generation": 8}
					)
				)
			with self.assertRaises(frappe.ValidationError):
				instance.update_record(frappe._dict({"name": self.name, "outcome": "Certain"}))
		self.assert_unchanged()

	def test_a_decision_stays_while_its_document_exists(self):
		with as_user("Administrator"), self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(DECISION, self.name)
		with as_user("Administrator"), self.assertRaises(frappe.LinkExistsError):
			frappe.delete_doc("Note", self.note)
		self.assertTrue(frappe.db.exists(DECISION, self.name))

	def test_the_readers_read_and_nobody_else(self):
		for key in ("manager", "engine", "accounts_manager", "accounts_user", "auditor", "system_manager"):
			with self.subTest(user=key):
				self.assertTrue(frappe.has_permission(DECISION, "read", self.name, user=user(key)))
		self.assertFalse(frappe.has_permission(DECISION, "read", self.name, user=user("plain")))


class PersonActionsTest(DecisionTestCase):
	def setUp(self):
		super().setUp()
		self.rule = released_rule()
		self.note = make_note()
		self.name = decisions.record(proposal(self.note, self.rule), company=COMPANY)

	def stored(self):
		return frappe.get_doc(DECISION, self.name)

	def test_confirm_executes_the_preview_as_the_acting_user_and_undo_cancels_it(self):
		with as_user(user("manager")):
			decisions.confirm(self.name)
		stored = self.stored()
		self.assertEqual(
			(stored.executed, stored.review, stored.reviewed_by), (1, "Confirmed", user("manager"))
		)
		self.assertEqual(stored.result_type, "ToDo")
		todo = frappe.get_doc("ToDo", stored.result_document)
		self.assertEqual((todo.owner, todo.status), (user("acting"), "Open"))
		self.assertIn("Check the invoice", todo.description)
		with as_user(user("manager")):
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(self.name)
			with self.assertRaises(frappe.ValidationError):
				decisions.undo(self.name, "")
			decisions.undo(self.name, "Booked by hand")
			with self.assertRaises(frappe.ValidationError):
				decisions.undo(self.name, "Twice")
		stored = self.stored()
		self.assertEqual((stored.undone_by, stored.undo_reason), (user("manager"), "Booked by hand"))
		self.assertIsNotNone(stored.undone_at)
		self.assertEqual(frappe.db.get_value("ToDo", stored.result_document, "status"), "Cancelled")
		self.assertEqual(frappe.session.user, "Administrator")

	def test_change_executes_the_persons_values_and_records_them_beside_the_proposal(self):
		with as_user(user("manager")):
			decisions.change(self.name, '{"priority": "High"}')
		stored = self.stored()
		self.assertEqual((stored.executed, stored.review), (1, "Changed"))
		self.assertEqual(json.loads(stored.review_values), {"priority": "High"})
		self.assertIn('"Medium"', stored.preview)
		self.assertEqual(frappe.db.get_value("ToDo", stored.result_document, "priority"), "High")

	def test_change_refuses_values_the_checks_do_not_pass(self):
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.change(self.name, '{"description": ""}')
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.change(self.name, "[1]")
		self.assertEqual(self.stored().executed, 0)

	def test_reject_needs_a_reason_and_executes_nothing(self):
		with as_user(user("manager")):
			with self.assertRaises(frappe.ValidationError):
				decisions.reject(self.name, " ")
			decisions.reject(self.name, "Not an invoice")
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(self.name)
		stored = self.stored()
		self.assertEqual(
			(stored.review, stored.review_reason, stored.executed), ("Rejected", "Not an invoice", 0)
		)

	def test_only_the_manager_handles_a_proposal(self):
		for key in ("accounts_manager", "accounts_user", "auditor", "system_manager", "engine"):
			with self.subTest(user=key), as_user(user(key)):
				with self.assertRaises(frappe.PermissionError):
					decisions.confirm(self.name)
				with self.assertRaises(frappe.PermissionError):
					decisions.reject(self.name, "A reason")
		self.assertEqual(self.stored().executed, 0)

	def test_confirm_refuses_when_a_check_fails_now_or_the_rule_was_suspended(self):
		failing = decisions.record(
			proposal(make_note(), self.rule, facts={pack.TITLE: "", pack.PUBLIC: False}), company=COMPANY
		)
		with as_user(user("manager")):
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(failing)
			rules.change_state(self.rule.name, "suspend", "Checking")
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(self.name)
		self.assertEqual(self.stored().executed, 0)

	def registry_with_a_cap(self, **replacements):
		"""The test pack with a check that bars only automation and fails, whose remedy makes a ToDo as the person."""

		def capped(facts, preview):
			return CheckResult("test.capped", False, Reason("cap_not_set", "cap=none"))

		def offer(facts, preview):
			return {"label": "Make a note", "fields": []}

		def apply(facts, preview, values):
			todo = frappe.get_doc({"doctype": "ToDo", "description": values["text"]}).insert()
			return {"doctype": "ToDo", "name": todo.name}

		registry = pack.registry(**replacements)
		registry.declare(
			Check("test.capped", capped, (pack.ACTION,), confirmation_only=True, remedy=Remedy(offer, apply)),
			pack=pack.NAME,
		)
		return registry

	def test_a_check_that_bars_only_automation_never_refuses_a_person_and_is_recorded(self):
		with site_registry.using(self.registry_with_a_cap()), as_user(user("manager")):
			shown = decisions.confirmation(self.name)
			decisions.confirm(self.name, json.dumps({"test.capped": {"text": "Remembered for the test"}}))
		self.assertEqual(
			([item["name"] for item in shown["despite"]], shown["refused"]), (["test.capped"], [])
		)
		self.assertEqual(shown["remedies"], [{"check": "test.capped", "label": "Make a note", "fields": []}])
		stored = self.stored()
		self.assertEqual((stored.executed, stored.review), (1, "Confirmed"))
		record = read_confirmation(stored.review_reason)
		(todo,) = frappe.get_all("ToDo", filters={"description": "Remembered for the test"}, pluck="name")
		self.assertEqual(
			record,
			{
				"despite": [
					{
						"check": "test.capped",
						"code": "cap_not_set",
						"detail": "cap=none",
						"text": "cap_not_set: cap=none",
					}
				],
				"remedied": [{"check": "test.capped", "doctype": "ToDo", "name": todo}],
			},
		)
		self.assertEqual(frappe.db.get_value("ToDo", todo, "owner"), user("manager"))
		self.assertTrue(decisions.verify(self.name)["valid"])

	def test_a_failing_action_takes_back_what_a_remedy_made(self):
		def refuse(preview):
			frappe.throw("The test action refuses.")

		with (
			site_registry.using(self.registry_with_a_cap(execute=refuse)),
			as_user(user("manager")),
			self.assertRaises(frappe.ValidationError),
		):
			decisions.confirm(self.name, json.dumps({"test.capped": {"text": "Taken back for the test"}}))
		self.assertFalse(frappe.db.exists("ToDo", {"description": "Taken back for the test"}))
		self.assertEqual((self.stored().executed, self.stored().review_reason), (0, None))

	def test_a_check_that_protects_the_books_refuses_and_says_why(self):
		failing = decisions.record(
			proposal(make_note(), self.rule, facts={pack.TITLE: "", pack.PUBLIC: False}), company=COMPANY
		)
		with as_user(user("manager")):
			shown = decisions.confirmation(failing)
			self.assertEqual([item["name"] for item in shown["refused"]], [pack.CHECK])
			with self.assertRaisesRegex(frappe.ValidationError, "protect the books"):
				decisions.confirm(failing)

	def test_confirm_refuses_without_a_valid_acting_user(self):
		frappe.db.set_value("Automation Company Settings", COMPANY, "acting_user", None)
		self.addCleanup(
			frappe.db.set_value, "Automation Company Settings", COMPANY, "acting_user", user("acting")
		)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.confirm(self.name)
		self.assertEqual(self.stored().executed, 0)

	def test_a_failing_action_leaves_the_decision_and_the_user_as_they_were(self):
		def refuse(preview):
			frappe.throw("The test action refuses.")

		with (
			site_registry.using(pack.registry(execute=refuse)),
			as_user(user("manager")),
			self.assertRaises(frappe.ValidationError),
		):
			decisions.confirm(self.name)
		self.assertEqual(self.stored().executed, 0)
		self.assertEqual(frappe.session.user, "Administrator")

	def test_a_decision_with_what_it_created_stays(self):
		with as_user(user("manager")):
			decisions.confirm(self.name)
		todo = self.stored().result_document
		with as_user("Administrator"), self.assertRaises(frappe.LinkExistsError):
			frappe.delete_doc("ToDo", todo)


class PresentationTest(DecisionTestCase):
	"""What the form and the list of decisions read: the presentation of a decision and the summaries of the rows of a
	page, for whoever may read the decisions, in the language of the user, and without markup of their own."""

	def setUp(self):
		super().setUp()
		self.rule = released_rule("Proposal")
		self.note = make_note('Invoice <img src=x onerror="alert(1)">')
		self.name = decisions.record(proposal(self.note, self.rule), company=COMPANY)

	def test_a_reader_sees_the_open_proposal_with_its_document_checks_and_rule(self):
		with as_user(user("accounts_user")):
			view = decisions.presentation(self.name)
		self.assertEqual(view["status"], {"label": "Open Proposal", "color": "orange"})
		self.assertEqual(view["headline"], [f"Note {self.note}", f"Proposed: {pack.ACTION}"])
		title = frappe.db.get_value("Note", self.note, "title")
		self.assertIn(
			("Title of the Note", title),
			[(row["label"], row["value"]["text"]) for row in view["document"]["rows"]],
		)
		self.assertEqual(view["checks"]["passed_summary"], "1 check passed")
		self.assertEqual(
			view["happened"][-1]["link"],
			{
				"doctype": "Automation Rule",
				"name": self.rule.name,
				"label": "Notes about invoices, version 1",
			},
		)

	def test_the_presentation_holds_the_text_of_the_document_as_it_is_and_no_markup_of_its_own(self):
		with as_user(user("accounts_user")):
			view = decisions.presentation(self.name)
		texts = json.dumps(view)
		title = frappe.db.get_value("Note", self.note, "title")
		self.assertIn("<img", title)
		self.assertIn(json.dumps(title), texts)
		self.assertNotIn("&lt;", texts)
		self.assertEqual(
			texts.count("<"),
			json.dumps(view["document"]).count("<") + json.dumps(view["proposal"]).count("<"),
		)

	def test_what_happened_after_confirm_and_a_later_evaluation(self):
		with as_user(user("manager")):
			decisions.confirm(self.name)
		with as_user(user("auditor")):
			view = decisions.presentation(self.name)
		self.assertEqual(view["status"]["label"], "Executed")
		todo = frappe.db.get_value(DECISION, self.name, "result_document")
		self.assertIn(
			{"text": "Executed, and it created:", "link": {"doctype": "ToDo", "name": todo, "label": None}},
			view["happened"],
		)
		self.assertTrue(any(item["text"].startswith("Confirmed by ") for item in view["happened"]))
		earlier = decisions.record(proposal(make_note(), self.rule), company=COMPANY)
		subject = frappe.db.get_value(DECISION, earlier, "subject")
		later = decisions.record(proposal(subject, self.rule, generation=2), company=COMPANY)
		with as_user(user("auditor")):
			view = decisions.presentation(earlier)
		self.assertEqual(view["status"]["label"], "Superseded")
		self.assertIn(
			{
				"text": "A later evaluation of the document supersedes this decision:",
				"link": {"doctype": DECISION, "name": later, "label": None},
			},
			view["happened"],
		)

	def test_in_the_language_of_the_user(self):
		before = frappe.local.lang
		frappe.local.lang = "de"
		self.addCleanup(setattr, frappe.local, "lang", before)
		with as_user(user("accounts_user")):
			view = decisions.presentation(self.name)
		self.assertEqual(view["status"]["label"], "Offener Vorschlag")
		self.assertEqual(view["checks"]["passed_summary"], "1 Prüfung bestanden")

	def test_nobody_without_the_right_to_read_decisions_sees_one(self):
		with as_user(user("plain")):
			with self.assertRaises(frappe.PermissionError):
				decisions.presentation(self.name)
			with self.assertRaises(frappe.PermissionError):
				decisions.summaries(json.dumps([self.name]))

	def test_the_summaries_of_a_page_of_the_list_in_one_call(self):
		other = decisions.record(nothing(make_note()), company=COMPANY)
		with as_user(user("accounts_user")):
			found = decisions.summaries(json.dumps([self.name, other, "no-such-decision"]))
		by_name = {row["name"]: row for row in found}
		self.assertEqual(sorted(by_name), sorted([self.name, other]))
		self.assertEqual(by_name[self.name]["rule"], "Notes about invoices")
		self.assertEqual(by_name[self.name]["line"], self.note)
		self.assertEqual(by_name[other]["rule"], "")

	def test_the_summaries_are_bounded_and_take_a_list_of_names(self):
		with as_user(user("accounts_user")):
			for names in (
				json.dumps([f"d-{index}" for index in range(decisions.SUMMARY_LIMIT + 1)]),
				json.dumps({"name": self.name}),
				json.dumps([1, 2]),
				"not json",
			):
				with self.subTest(names=names[:30]), self.assertRaises(frappe.ValidationError):
					decisions.summaries(names)
			self.assertEqual(decisions.summaries(json.dumps([])), [])


class FromDecisionTest(DecisionTestCase):
	"""What the form of a decision asks after a new evaluation, and the draft of a rule made from a decision."""

	def test_the_latest_evaluation_after_a_decision_for_a_reader(self):
		rule = released_rule("Proposal")
		earlier = decisions.record(proposal(make_note(), rule), company=COMPANY)
		subject = frappe.db.get_value(DECISION, earlier, "subject")
		with as_user(user("accounts_user")):
			self.assertIsNone(decisions.later_decision(earlier))
		later = decisions.record(proposal(subject, rule, generation=2), company=COMPANY)
		with as_user(user("accounts_user")):
			self.assertEqual(decisions.later_decision(earlier), later)
			self.assertIsNone(decisions.later_decision(later))
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			decisions.later_decision(earlier)

	def test_a_manager_gets_a_shadow_draft_of_the_company_and_nothing_is_saved(self):
		name = decisions.record(nothing(make_note()), company=COMPANY)
		before = frappe.db.count("Automation Rule")
		with as_user(user("manager")):
			draft = decisions.rule_draft(name)
		self.assertEqual(frappe.db.count("Automation Rule"), before)
		fields = draft["fields"]
		self.assertEqual(
			(fields["company"], fields["rule_trigger"], fields["mode"], fields["title"], fields["action"]),
			(COMPANY, pack.TRIGGER, "Shadow", "", ""),
		)
		self.assertTrue(fields["rule_key"].startswith("note.rule"))
		self.assertEqual(draft["conditions"], [])
		self.assertTrue(all(isinstance(note, str) and note for note in draft["notes"]))

	def test_only_a_manager_and_only_where_no_rule_matched_or_a_person_posted(self):
		name = decisions.record(nothing(make_note()), company=COMPANY)
		with as_user(user("accounts_user")), self.assertRaises(frappe.PermissionError):
			decisions.rule_draft(name)
		matched = decisions.record(proposal(make_note(), released_rule("Proposal")), company=COMPANY)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.rule_draft(matched)

	def test_the_summaries_carry_the_status_the_form_shows(self):
		rule = released_rule("Proposal")
		name = decisions.record(proposal(make_note(), rule), company=COMPANY)
		with as_user(user("accounts_user")):
			found = decisions.summaries(json.dumps([name]))
		self.assertEqual(found[0]["status"], {"label": "Open Proposal", "color": "orange"})
