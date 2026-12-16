"""The rule on a site: a draft is checked against the facts of its trigger when it is saved and against everything
the packs declare when it is released; a released version keeps its content however it is written to; its state
and mode change only by the actions of the rule, for the roles the core allows and with a reason; an amendment is the
next version of the same key, and its release retires the version before it."""

import json
from unittest import mock

import frappe
from frappe.core.doctype.data_import.importer import Importer
from frappe.tests import IntegrationTestCase

from automatisierungsbote import rules, site_registry
from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.gate import ShadowRecord
from automatisierungsbote.core.registry import Action, Registry, build
from automatisierungsbote.core.rules import rule_hash
from automatisierungsbote.packs import PACKS
from automatisierungsbote.records.rules import rule_name
from automatisierungsbote.records.values import parse_object
from automatisierungsbote.tests import helpers, pack
from automatisierungsbote.tests.helpers import as_user, make_rule, user

setUpModule, tearDownModule = helpers.site_guard()


def new_key() -> str:
	return f"test.r{frappe.generate_hash(length=10)}"


def reload(rule):
	return frappe.get_doc("Automation Rule", rule.name)


def importer(import_type: str) -> Importer:
	"""The importer of Data Import as it writes each row, without a file to read the rows from."""
	instance = object.__new__(Importer)
	instance.doctype = "Automation Rule"
	instance.data_import = frappe.get_doc(
		{"doctype": "Data Import", "reference_doctype": "Automation Rule", "import_type": import_type}
	)
	instance._uses_tree_aliases = False
	return instance


class RuleTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def setUp(self):
		self.pack = helpers.test_pack()
		self.pack.__enter__()
		self.addCleanup(self.pack.__exit__, None, None, None)


class DraftTest(RuleTestCase):
	def test_a_new_rule_is_version_1_of_its_key_and_a_draft_with_its_hash(self):
		rule = make_rule(new_key())
		self.assertEqual((rule.version, rule.state, rule.docstatus), (1, "Draft", 0))
		self.assertEqual(rule.name, rule_name(rule.rule_key, 1))
		self.assertEqual(len(rule.content_hash), 64)

	def test_a_new_rule_never_starts_released_or_automatic(self):
		key = new_key()
		with as_user(user("manager")):
			rule = frappe.get_doc(helpers.rule_values(key, state="Released", version=7)).insert()
			self.assertEqual((rule.state, rule.version), ("Draft", 1))
			with self.assertRaises(frappe.ValidationError):
				frappe.get_doc(helpers.rule_values(new_key(), mode="Automatic")).insert()

	def test_a_second_rule_with_a_key_that_exists_is_refused(self):
		key = new_key()
		make_rule(key)
		with self.assertRaises(frappe.ValidationError):
			make_rule(key)

	def test_a_key_that_is_not_a_plain_name_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			make_rule("Bank Fees")

	def test_saving_refuses_a_fact_the_trigger_does_not_declare_and_a_value_that_does_not_fit(self):
		for row in (
			{"condition_group": 1, "fact": "note.colour", "operator": "equals", "value": "red"},
			{"condition_group": 1, "fact": pack.LENGTH, "operator": "equals", "value": "twelve"},
			{"condition_group": 1, "fact": pack.PUBLIC, "operator": "contains", "value": "x"},
			{"condition_group": 1, "fact": pack.TITLE, "operator": "matches pattern", "value": "(a)"},
		):
			with self.subTest(row=row), self.assertRaises(frappe.ValidationError):
				make_rule(new_key(), conditions=[row])

	def test_saving_refuses_parameters_that_are_no_json_object(self):
		with self.assertRaises(frappe.ValidationError):
			make_rule(new_key(), parameters="[1, 2]")

	def test_the_hash_follows_the_content_and_not_the_title(self):
		rule = make_rule(new_key())
		before = rule.content_hash
		with as_user(user("manager")):
			rule.title = "Another title"
			rule.save()
			self.assertEqual(rule.content_hash, before)
			rule.parameters = '{"description": "Something else"}'
			rule.save()
		self.assertNotEqual(rule.content_hash, before)

	def test_a_draft_may_have_no_conditions_but_is_not_released_without(self):
		rule = make_rule(new_key(), conditions=[])
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			rule.submit()


class ReleaseTest(RuleTestCase):
	def test_a_release_stores_the_hash_of_the_canonical_content(self):
		rule = make_rule(new_key(), release=True)
		rule = reload(rule)
		self.assertEqual((rule.state, rule.docstatus), ("Released", 1))
		self.assertEqual(rule.content_hash, rule_hash(rules.core_rule(rule)))

	def test_only_the_manager_releases(self):
		for key in ("accounts_manager", "system_manager", "engine"):
			rule = make_rule(new_key())
			with self.subTest(user=key), as_user(user(key)), self.assertRaises(frappe.PermissionError):
				reload(rule).submit()

	def test_the_release_checks_the_rule_against_what_the_packs_declare(self):
		for changes in (
			{"action": "todo.unknown"},
			{"checks": "unknown.check"},
			{"prompt_template": pack.TEMPLATE, "template_version": 1, "answer_as": "account"},
		):
			rule = make_rule(new_key(), **changes)
			with (
				self.subTest(changes=changes),
				as_user(user("manager")),
				self.assertRaises(frappe.ValidationError),
			):
				reload(rule).submit()
			self.assertEqual(reload(rule).docstatus, 0)

	def test_a_trigger_no_pack_declares_is_refused_already_when_saved(self):
		with self.assertRaises(frappe.ValidationError):
			make_rule(new_key(), rule_trigger="invoice.saved")

	def test_a_rule_released_without_the_test_pack_is_refused(self):
		rule = make_rule(new_key())
		with (
			site_registry.using(Registry()),
			as_user(user("manager")),
			self.assertRaises(frappe.ValidationError),
		):
			reload(rule).submit()

	def test_a_model_step_needs_the_model_steps_of_the_company(self):
		rule = make_rule(new_key(), prompt_template=pack.TEMPLATE, template_version=2, answer_as="account")
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			reload(rule).submit()


class CrossCheckTest(RuleTestCase):
	PARAMETERS = '{"description": "Check the invoice", "priority": "Medium"%s}'

	def step(self, parameters: str):
		return make_rule(
			new_key(),
			prompt_template=pack.TEMPLATE,
			template_version=2,
			answer_as="summary",
			parameters=parameters,
		)

	def test_only_a_rule_with_a_model_step_can_be_a_cross_check(self):
		with self.assertRaises(frappe.ValidationError):
			make_rule(new_key(), parameters=self.PARAMETERS % ', "cross_check": true')

	def test_the_parameter_is_true_or_it_is_not_there(self):
		with self.assertRaises(frappe.ValidationError):
			self.step(self.PARAMETERS % ', "cross_check": "yes"')

	def test_a_cross_check_is_part_of_the_content_of_the_version(self):
		plain = self.step(self.PARAMETERS % "")
		crossing = self.step(self.PARAMETERS % ', "cross_check": true')
		self.assertNotEqual(plain.content_hash, crossing.content_hash)
		self.assertEqual(self.step(self.PARAMETERS % "").content_hash, plain.content_hash)


class ImmutabilityTest(RuleTestCase):
	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()
		self.rule = reload(make_rule(new_key(), release=True))

	def assert_unchanged(self):
		after = reload(self.rule)
		self.assertEqual(
			(after.title, after.parameters, after.state, after.mode, after.content_hash),
			(self.rule.title, self.rule.parameters, self.rule.state, self.rule.mode, self.rule.content_hash),
		)
		self.assertEqual([row.value for row in after.conditions], [row.value for row in self.rule.conditions])

	def test_the_form_cannot_change_the_content_state_or_mode(self):
		for fieldname, value in (
			("parameters", '{"description": "Changed"}'),
			("title", "Changed"),
			("state", "Retired"),
			("mode", "Automatic"),
			("content_hash", "0" * 64),
		):
			with (
				self.subTest(field=fieldname),
				as_user(user("manager")),
				self.assertRaises(frappe.ValidationError),
			):
				rule = reload(self.rule)
				rule.set(fieldname, value)
				rule.save()
		self.assert_unchanged()

	def test_set_value_cannot_change_the_rule_or_a_condition(self):
		with as_user("Administrator"):
			for fieldname, value in (("mode", "Automatic"), ("state", "Suspended"), ("action", "todo.other")):
				with self.subTest(field=fieldname), self.assertRaises(frappe.ValidationError):
					frappe.client.set_value("Automation Rule", self.rule.name, fieldname, value)
			with self.assertRaises(frappe.ValidationError):
				frappe.client.set_value(
					"Automation Rule Condition", self.rule.conditions[0].name, "value", "Receipt"
				)
		self.assert_unchanged()

	def test_rest_cannot_change_cancel_or_delete_a_released_rule(self):
		helpers.remove_when_done(self, "Automation Rule", self.rule.name)
		token = helpers.api_token(user("manager"))
		path = f"/api/resource/Automation Rule/{self.rule.name}"
		for body in ({"mode": "Automatic"}, {"state": "Suspended"}, {"parameters": '{"description": "x"}'}):
			with self.subTest(body=body):
				response = helpers.request("PUT", path, token, json=body)
				self.assertGreaterEqual(response.status, 400, response.text)
		cancel = helpers.request(
			"POST",
			"/api/method/frappe.client.cancel",
			token,
			json={"doctype": "Automation Rule", "name": self.rule.name},
		)
		self.assertGreaterEqual(cancel.status, 400)
		self.assertGreaterEqual(helpers.request("DELETE", path, token).status, 400)
		self.assert_unchanged()

	def test_data_import_cannot_change_a_released_rule(self):
		with as_user("Administrator"), self.assertRaises(frappe.ValidationError):
			importer("Update Existing Records").update_record(
				frappe._dict(
					{"name": self.rule.name, "parameters": '{"description": "Imported"}', "mode": "Automatic"}
				)
			)
		self.assert_unchanged()

	def test_data_import_inserts_a_draft_whatever_the_file_says(self):
		key = new_key()
		values = frappe._dict(helpers.rule_values(key, state="Released", mode="Shadow"))
		del values["doctype"]
		with as_user(user("manager")):
			imported = importer("Insert New Records").insert_record(values)
		self.assertEqual((imported.state, imported.docstatus, imported.version), ("Draft", 0, 1))

	def test_a_released_rule_cannot_be_deleted_even_by_the_administrator(self):
		with as_user("Administrator"), self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Automation Rule", self.rule.name)


class TransitionsTest(RuleTestCase):
	def released(self):
		return reload(make_rule(new_key(), release=True))

	def test_the_manager_suspends_resumes_and_retires_with_a_reason(self):
		rule = self.released()
		with as_user(user("manager")):
			self.assertEqual(rules.change_state(rule.name, "suspend", "Checking the parameters"), "Suspended")
			self.assertEqual(rules.change_state(rule.name, "resume", "Parameters are right"), "Released")
			self.assertEqual(rules.change_state(rule.name, "retire", "No longer needed"), "Retired")
		after = reload(rule)
		self.assertEqual(
			(after.state, after.docstatus, after.content_hash), ("Retired", 1, rule.content_hash)
		)
		comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Automation Rule",
				"reference_name": rule.name,
				"comment_type": "Info",
			},
			pluck="content",
		)
		self.assertTrue(any("No longer needed" in comment for comment in comments))
		changed = frappe.get_all(
			"Version", filters={"ref_doctype": "Automation Rule", "docname": rule.name}, pluck="data"
		)
		self.assertTrue(any('"state"' in data for data in changed))

	def test_a_reason_is_needed_except_for_discarding_a_draft(self):
		rule = self.released()
		with as_user(user("manager")):
			for change in ("suspend", "retire"):
				with self.subTest(change=change), self.assertRaises(frappe.ValidationError):
					rules.change_state(rule.name, change, " ")
			draft = make_rule(new_key())
			self.assertEqual(rules.change_state(draft.name, "discard"), "Retired")
		self.assertEqual(reload(rule).state, "Released")

	def test_the_engine_may_only_suspend(self):
		rule = self.released()
		with as_user(user("engine")):
			self.assertEqual(
				rules.change_state(rule.name, "suspend", "Undo named the rule wrong"), "Suspended"
			)
			with self.assertRaises(frappe.ValidationError):
				rules.change_state(rule.name, "resume", "Back")
			with self.assertRaises(frappe.ValidationError):
				rules.change_mode(rule.name, "Off", "Not mine")

	def test_other_roles_change_nothing(self):
		rule = self.released()
		for key in ("accounts_manager", "accounts_user", "auditor", "system_manager", "plain"):
			with self.subTest(user=key), as_user(user(key)):
				with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
					rules.change_state(rule.name, "suspend", "A reason")
				with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
					rules.change_mode(rule.name, "Off", "A reason")
		self.assertEqual((reload(rule).state, reload(rule).mode), ("Released", "Shadow"))

	def test_a_change_the_core_does_not_allow_is_refused(self):
		rule = self.released()
		with as_user(user("manager")):
			for change in ("resume", "discard", "release"):
				with self.subTest(change=change), self.assertRaises(frappe.ValidationError):
					rules.change_state(rule.name, change, "A reason")
			rules.change_state(rule.name, "retire", "Done")
			for change in ("suspend", "resume", "retire"):
				with self.subTest(change=change), self.assertRaises(frappe.ValidationError):
					rules.change_state(rule.name, change, "A reason")
			with self.assertRaises(frappe.ValidationError):
				rules.change_mode(rule.name, "Off", "A retired rule keeps its mode")

	def test_the_manager_changes_the_mode_with_a_reason(self):
		rule = self.released()
		with as_user(user("manager")):
			self.assertEqual(rules.change_mode(rule.name, "Proposal", "Show the proposals"), "Proposal")
			with self.assertRaises(frappe.ValidationError):
				rules.change_mode(rule.name, "Off", "")
			self.assertEqual(rules.change_mode(rule.name, "Off", "Pause"), "Off")
			draft = make_rule(new_key())
			self.assertEqual(rules.change_mode(draft.name, "Proposal", "Start with proposals"), "Proposal")
		self.assertEqual(reload(rule).mode, "Off")

	def test_the_gate_counts_one_shadow_decision_in_the_singular(self):
		rule = self.released()
		one = [
			ShadowRecord(
				rules.gate_subject(rule),
				frappe.utils.get_datetime("2026-01-05 10:00").astimezone(),
				checks_passed=True,
				agreed=True,
			)
		]
		with as_user(user("manager")), self.patch_records(one):
			summary = rules.gate(rule.name)["summary"]
		self.assertEqual(summary, "1 shadow decision counted; 1 of 1 agrees with what the person did.")

	def test_automatic_only_from_shadow_and_only_when_the_gate_passes(self):
		rule = self.released()
		with as_user(user("manager")):
			with self.assertRaises(frappe.ValidationError):
				rules.change_mode(rule.name, "Automatic", "Too early")
			verdict = rules.gate(rule.name)
			self.assertFalse(verdict["passed"])
			self.assertIn("too_few_decisions", [reason["code"] for reason in verdict["reasons"]])
			self.assertTrue(all(reason["text"] for reason in verdict["reasons"]))
			records = [
				ShadowRecord(
					rules.gate_subject(rule),
					frappe.utils.get_datetime(f"2026-0{month}-0{day} 10:00").astimezone(),
					checks_passed=True,
					agreed=True,
				)
				for month in (1, 2, 3)
				for day in range(1, 7)
			]
			with self.patch_records(records):
				self.assertTrue(rules.gate(rule.name)["passed"])
				self.assertEqual(rules.change_mode(rule.name, "Automatic", "The gate passed"), "Automatic")
				with self.assertRaises(frappe.ValidationError):
					rules.change_mode(rule.name, "Automatic", "Again")
			draft = make_rule(new_key())
			with self.patch_records(records), self.assertRaises(frappe.ValidationError):
				rules.change_mode(draft.name, "Automatic", "A draft never")
			proposal = self.released()
			rules.change_mode(proposal.name, "Proposal", "Proposals first")
			with self.patch_records(records), self.assertRaises(frappe.ValidationError):
				rules.change_mode(proposal.name, "Automatic", "Not from proposal")

	def test_a_rule_whose_action_is_a_fallback_never_becomes_automatic(self):
		fallback = "todo.fallback"
		registry = pack.registry()
		registry.declare(Action(fallback, pack.build, pack.execute, pack.undo, fallback=True), pack=pack.NAME)
		self.enterContext(site_registry.using(registry))
		rule = reload(make_rule(new_key(), release=True, action=fallback))
		records = [
			ShadowRecord(
				rules.gate_subject(rule),
				frappe.utils.get_datetime(f"2026-0{month}-0{day} 10:00").astimezone(),
				checks_passed=True,
				agreed=True,
			)
			for month in (1, 2, 3)
			for day in range(1, 7)
		]
		with as_user(user("manager")), self.patch_records(records):
			self.assertTrue(rules.gate(rule.name)["passed"])
			with self.assertRaisesRegex(frappe.ValidationError, "fallback"):
				rules.change_mode(rule.name, "Automatic", "The gate passed")
			self.assertEqual(rules.change_mode(rule.name, "Proposal", "Show the proposals"), "Proposal")
		self.assertEqual(reload(rule).mode, "Proposal")

	def test_a_rule_whose_action_posts_nothing_becomes_automatic_without_the_gate(self):
		delivery = "todo.delivery"
		registry = pack.registry()
		registry.declare(
			Action(delivery, pack.build, pack.execute, pack.undo, compared=False, posts=False), pack=pack.NAME
		)
		self.enterContext(site_registry.using(registry))
		rule = reload(make_rule(new_key(), release=True, action=delivery))
		with as_user(user("manager")), self.patch_records([]):
			self.assertFalse(rules.gate(rule.name)["passed"])
			self.assertEqual(rules.change_mode(rule.name, "Automatic", "It posts nothing"), "Automatic")
		posting = reload(make_rule(new_key(), release=True))
		with as_user(user("manager")), self.patch_records([]), self.assertRaises(frappe.ValidationError):
			rules.change_mode(posting.name, "Automatic", "Not without the gate")

	def patch_records(self, records):
		return mock.patch("automatisierungsbote.rules.shadow_records", return_value=records)


class AmendTest(RuleTestCase):
	def test_an_amendment_is_the_next_version_of_the_key_as_a_draft(self):
		rule = reload(make_rule(new_key(), release=True))
		with as_user(user("manager")):
			name = rules.amend(rule.name)
		amended = frappe.get_doc("Automation Rule", name)
		self.assertEqual(
			(amended.rule_key, amended.version, amended.state, amended.docstatus, amended.mode),
			(rule.rule_key, 2, "Draft", 0, "Shadow"),
		)
		self.assertEqual(name, rule_name(rule.rule_key, 2))
		self.assertEqual(amended.content_hash, rule.content_hash)
		self.assertEqual([row.value for row in amended.conditions], [row.value for row in rule.conditions])
		self.assertEqual(reload(rule).state, "Released")

	def test_releasing_the_new_version_retires_the_one_before(self):
		rule = reload(make_rule(new_key(), release=True))
		with as_user(user("manager")):
			rules.change_state(rule.name, "suspend", "Wrong account")
			amended = frappe.get_doc("Automation Rule", rules.amend(rule.name))
			amended.parameters = '{"description": "Check the receipt"}'
			amended.save()
			amended.submit()
		self.assertEqual(reload(rule).state, "Retired")
		after = frappe.get_doc("Automation Rule", amended.name)
		self.assertEqual((after.state, after.version), ("Released", 2))
		self.assertNotEqual(after.content_hash, rule.content_hash)
		self.assertEqual(
			frappe.get_all(
				"Automation Rule",
				filters={"rule_key": rule.rule_key, "state": ["in", ["Released", "Suspended"]]},
				pluck="name",
			),
			[amended.name],
		)

	def test_one_draft_per_key_and_only_the_manager_amends(self):
		rule = reload(make_rule(new_key(), release=True))
		with (
			as_user(user("accounts_manager")),
			self.assertRaises((frappe.PermissionError, frappe.ValidationError)),
		):
			rules.amend(rule.name)
		with as_user(user("manager")):
			rules.amend(rule.name)
			with self.assertRaises(frappe.ValidationError):
				rules.amend(rule.name)

	def test_an_automatic_version_is_amended_into_shadow(self):
		rule = reload(make_rule(new_key(), release=True))
		frappe.db.set_value("Automation Rule", rule.name, "mode", "Automatic")
		with as_user(user("manager")):
			amended = frappe.get_doc("Automation Rule", rules.amend(rule.name))
		self.assertEqual(amended.mode, "Shadow")


class OptionsTest(RuleTestCase):
	def test_the_form_knows_which_action_is_a_fallback_so_that_change_mode_does_not_offer_automatic(self):
		registry = pack.registry()
		registry.declare(
			Action("todo.fallback", pack.build, pack.execute, pack.undo, fallback=True), pack=pack.NAME
		)
		with site_registry.using(registry), as_user(user("manager")):
			options = rules.rule_options(pack.TRIGGER, pack.ACTION)
		self.assertEqual(
			{item["value"]: item.get("fallback") for item in options["actions"]},
			{pack.ACTION: None, "todo.fallback": True},
		)

	def test_the_form_knows_which_action_posts_nothing_so_that_change_mode_says_it_needs_no_gate(self):
		registry = pack.registry()
		registry.declare(
			Action("todo.delivery", pack.build, pack.execute, pack.undo, compared=False, posts=False),
			pack=pack.NAME,
		)
		with site_registry.using(registry), as_user(user("manager")):
			options = rules.rule_options(pack.TRIGGER, pack.ACTION)
		self.assertEqual(
			{item["value"]: item.get("posts") for item in options["actions"]},
			{pack.ACTION: None, "todo.delivery": False},
		)

	def test_the_form_offers_what_the_packs_declare_with_the_labels_of_the_facts(self):
		with as_user(user("manager")):
			options = rules.rule_options(pack.TRIGGER, pack.ACTION)
		self.assertEqual([item["value"] for item in options["triggers"]], [pack.TRIGGER])
		self.assertEqual([item["value"] for item in options["actions"]], [pack.ACTION])
		self.assertEqual([item["value"] for item in options["checks"]], [pack.CHECK])
		self.assertEqual([item["value"] for item in options["templates"]], [pack.TEMPLATE])
		self.assertEqual(
			{item["value"]: item["label"] for item in options["facts"]},
			{pack.LENGTH: "Length of the Note", pack.PUBLIC: "Public Note", pack.TITLE: "Title of the Note"},
		)
		self.assertIn("starts with", options["operators"]["text"])
		self.assertNotIn("contains", options["operators"]["boolean"])
		json.dumps(options)

	def test_the_form_offers_the_model_step_with_the_version_of_each_template_and_the_facts_of_its_answer(
		self,
	):
		with as_user(user("manager")):
			options = rules.rule_options(
				pack.TRIGGER, pack.ACTION, helpers.COMPANY, template=pack.TEMPLATE, answer_as="summary"
			)
			plain = rules.rule_options(
				pack.TRIGGER, pack.ACTION, template="note.unknown", answer_as="summary"
			)
		self.assertEqual(
			options["templates"], [{"value": pack.TEMPLATE, "label": pack.TEMPLATE, "version": 2}]
		)
		self.assertIs(options["model_steps"], False)
		self.assertIs(plain["model_steps"], False)
		self.assertEqual(
			[item for item in options["facts"] if item["value"] == "summary"],
			[{"value": "summary", "label": "Answer of the model step: summary", "type": "code"}],
		)
		self.assertNotIn("summary", [item["value"] for item in plain["facts"]])
		if frappe.db.exists("DocType", "Flow Model"):
			model = helpers.make_flow_model()
			frappe.db.set_value(
				"Automation Company Settings", helpers.COMPANY, {"model_steps_allowed": 1, "model": model}
			)
			self.addCleanup(
				frappe.db.set_value,
				"Automation Company Settings",
				helpers.COMPANY,
				{"model_steps_allowed": 0, "model": None},
			)
			with as_user(user("manager")):
				self.assertIs(rules.rule_options(pack.TRIGGER, company=helpers.COMPANY)["model_steps"], True)

	def test_conditions_may_test_the_answer_of_the_model_step(self):
		answer = {"condition_group": 1, "fact": "summary", "operator": "equals", "value": "invoice"}
		rule = make_rule(new_key(), prompt_template=pack.TEMPLATE, template_version=2, answer_as="summary")
		with as_user(user("manager")):
			rule.append("conditions", answer)
			rule.save()
		self.assertEqual([row.fact for row in reload(rule).conditions][-1], "summary")
		with self.assertRaises(frappe.ValidationError):
			make_rule(new_key(), conditions=[answer])

	def test_the_form_names_each_entry_by_its_title_and_offers_the_values_of_a_fact(self):
		"""A person picks a trigger by what starts it, an action, a check and a template by their titles, and the
		value of a fact from its choices or as a document of its type; the form learns which values each comparison
		takes."""
		from automatisierungsbote.packs.accounting import choice_template, labels, views
		from automatisierungsbote.packs.accounting.actions.fee import FEE

		with site_registry.using(build(PACKS)), as_user(user("manager")):
			options = rules.rule_options("bank.transaction_submitted", FEE)
			registry = site_registry.registry()
		self.assertEqual(
			options["triggers"][1],
			{"value": "bank.transaction_submitted", "label": "When a Bank Transaction is submitted"},
		)
		self.assertEqual(
			[item["value"] for item in options["triggers"]],
			[
				"bank.statement_inserted",
				"bank.transaction_submitted",
				"delivery.file_placed",
				"documents.file_received",
				"sales.invoice_submitted",
			],
		)
		(fee,) = [item for item in options["actions"] if item["value"] == FEE]
		self.assertEqual(fee, {"value": FEE, "label": "Bank fee", "description": views.SUMMARIES[FEE]})
		self.assertEqual(
			{item["value"]: item["label"] for item in options["checks"]},
			{check.name: check.title for check in registry.checks_for(FEE)},
		)
		self.assertEqual(
			options["templates"],
			[
				{"value": choice_template.CANDIDATE_CHOICE, "label": choice_template.TITLE, "version": 1},
				{"value": labels.ROW_KIND, "label": labels.TITLE, "version": 1},
				{
					"value": "documents.structure",
					"label": "Structure of a document, read from its text and its page images",
					"version": 1,
				},
			],
		)
		facts = {item["value"]: item for item in options["facts"]}
		self.assertEqual(
			facts["direction"]["choices"],
			[{"value": "deposit", "label": "Deposit"}, {"value": "withdrawal", "label": "Withdrawal"}],
		)
		self.assertEqual(facts["bank_account"]["document_type"], "Bank Account")
		self.assertNotIn("choices", facts["amount"])
		self.assertNotIn("document_type", facts["amount"])
		self.assertEqual(
			{option: options["shapes"][option] for option in ("is set", "is one of", "between", "equals")},
			{"is set": "none", "is one of": "lines", "between": "range", "equals": "one"},
		)
		json.dumps(options)

	def test_the_form_offers_for_each_fact_the_comparisons_of_its_kind(self):
		with site_registry.using(build(PACKS)), as_user(user("manager")):
			options = rules.rule_options("bank.transaction_submitted")
		facts = {item["value"]: item for item in options["facts"]}
		self.assertEqual(
			facts["direction"]["operators"],
			["equals", "is not", "is one of", "is not one of", "is set", "is not set"],
		)
		self.assertEqual(facts["bank_account"]["operators"], facts["direction"]["operators"])
		self.assertIn("matches pattern", facts["description"]["operators"])
		self.assertNotIn("matches pattern", facts["direction"]["operators"])
		self.assertIn("between", facts["amount"]["operators"])
		self.assertNotIn("starts with", facts["amount"]["operators"])

	def test_a_person_without_access_to_rules_gets_no_options(self):
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			rules.rule_options()


class ParameterFormTest(RuleTestCase):
	"""The form of a rule edits the parameters its action declares with controls, keeps the others as JSON, and
	writes what the controls give exactly; nothing is saved by the editor itself."""

	STORED = '{"max_amount": 100.50, "phrases": ["Gebühr"], "accept_unknown_counterparty": true, "x": [1]}'

	def setUp(self):
		super().setUp()
		accounting = site_registry.using(build(PACKS))
		accounting.__enter__()
		self.addCleanup(accounting.__exit__, None, None, None)

	def test_the_form_shows_each_declared_parameter_with_its_label_type_and_help(self):
		with as_user(user("manager")):
			form = rules.parameter_form("bank.fee", self.STORED)
		self.assertEqual(
			[(item["key"], item["type"], item["label"]) for item in form["parameters"]],
			[
				("codes", "lines", "Bank Transaction Codes"),
				("phrases", "lines", "Phrases of the Text"),
				("other_phrases", "lines", "Phrases of the Other Kind"),
				("max_amount", "number", "Largest Amount"),
				("accept_unknown_counterparty", "check", "Accept a Row Without a Counterparty"),
				("remark", "text", "Remark of the Voucher"),
			],
		)
		self.assertIn("{rule_key}", form["parameters"][-1]["placeholders"])
		self.assertTrue(all(item["help"] for item in form["parameters"]))
		self.assertEqual(
			form["values"],
			{
				"codes": "",
				"phrases": "Gebühr",
				"other_phrases": "",
				"max_amount": "100.5",
				"accept_unknown_counterparty": True,
				"remark": "",
			},
		)
		self.assertEqual(form["other"], '{\n  "x": [\n    1\n  ]\n}')
		json.dumps(form)

	def test_an_action_without_declared_parameters_shows_them_all_as_json(self):
		with as_user(user("manager")):
			form = rules.parameter_form("todo.unknown", '{"a": 1}')
			empty = rules.parameter_form(None, None)
		self.assertEqual((form["parameters"], form["values"], form["other"]), ([], {}, '{\n  "a": 1\n}'))
		self.assertEqual((empty["values"], empty["other"]), ({}, ""))

	def test_parameters_that_do_not_read_open_only_as_json(self):
		with as_user(user("manager")):
			form = rules.parameter_form("bank.fee", "{")
		self.assertIsNone(form["values"])
		self.assertTrue(form["problem"])

	def test_applying_the_controls_gives_the_text_of_the_field_and_its_problems_in_the_language_of_the_user(
		self,
	):
		values = {"max_amount": "100,50", "phrases": "Gebühr\nEntgelt", "accept_unknown_counterparty": 1}
		with as_user(user("manager")):
			applied = rules.parameters_from_form("bank.fee", json.dumps(values), '{"x": [1]}')
			before = frappe.local.lang
			frappe.local.lang = "de"
			try:
				refused = rules.parameters_from_form(
					"bank.fee", json.dumps({"max_amount": "1.000,50", "remark": "{betrag}"}), "["
				)
			finally:
				frappe.local.lang = before
		self.assertEqual(applied["problems"], [])
		self.assertEqual(
			applied["parameters"],
			'{\n  "accept_unknown_counterparty": true,\n  "max_amount": 100.5,\n  "phrases": [\n    "Gebühr",\n'
			'    "Entgelt"\n  ],\n  "x": [\n    1\n  ]\n}',
		)
		self.assertEqual(len(refused["problems"]), 3)
		self.assertIn("Höchstbetrag", refused["problems"][0])
		self.assertIn("betrag", refused["problems"][1])
		self.assertIn("Weitere Parameter", refused["problems"][2])
		self.assertNotIn("parameters", refused)

	def test_what_the_form_writes_has_the_content_of_what_was_written_by_hand(self):
		with as_user(user("manager")):
			form = rules.parameter_form("bank.fee", self.STORED)
			applied = rules.parameters_from_form("bank.fee", json.dumps(form["values"]), form["other"])
		self.assertEqual(
			canonical_json(parse_object(applied["parameters"])), canonical_json(parse_object(self.STORED))
		)

	def test_a_person_without_access_to_rules_gets_nothing(self):
		with as_user(user("plain")):
			with self.assertRaises(frappe.PermissionError):
				rules.parameter_form("bank.fee", "{}")
			with self.assertRaises(frappe.PermissionError):
				rules.parameters_from_form("bank.fee", "{}", "")


class ReasonTest(RuleTestCase):
	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()

	def test_the_reason_of_each_change_is_on_the_rule_and_in_its_version_log(self):
		rule = reload(make_rule(new_key(), release=True))
		with as_user(user("manager")):
			rules.change_state(rule.name, "suspend", "Checking the parameters")
			rules.change_mode(rule.name, "Off", "Paused while checking")
		self.assertEqual(reload(rule).change_reason, "Paused while checking")
		versions = frappe.get_all(
			"Version",
			filters={"ref_doctype": "Automation Rule", "docname": rule.name},
			fields=["owner", "data"],
			order_by="creation asc",
		)
		changes = [
			{(field, new) for field, _old, new in json.loads(version.data)["changed"]} for version in versions
		]
		self.assertLessEqual(
			{("change_reason", "Checking the parameters"), ("state", "Suspended")}, changes[-2]
		)
		self.assertLessEqual({("change_reason", "Paused while checking"), ("mode", "Off")}, changes[-1])
		self.assertEqual({version.owner for version in versions[-2:]}, {user("manager")})

	def test_nobody_alters_the_reason_or_removes_its_version(self):
		rule = reload(make_rule(new_key(), release=True))
		with as_user(user("manager")):
			rules.change_state(rule.name, "suspend", "Checking the parameters")
		version = frappe.get_all(
			"Version", filters={"ref_doctype": "Automation Rule", "docname": rule.name}, pluck="name", limit=1
		)[0]
		draft = make_rule(new_key())
		helpers.remove_when_done(self, "Automation Rule", rule.name)
		helpers.remove_when_done(self, "Automation Rule", draft.name)
		for key in ("system_manager", "manager"):
			with self.subTest(user=key), as_user(user(key)):
				with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
					frappe.client.set_value("Automation Rule", rule.name, "change_reason", "Something else")
				with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
					frappe.client.set_value("Automation Rule", draft.name, "change_reason", "Something else")
				with self.assertRaises(frappe.PermissionError):
					frappe.delete_doc("Version", version)
				with self.assertRaises(frappe.PermissionError):
					frappe.client.set_value("Version", version, "data", "{}")
		token = helpers.api_token(user("system_manager"))
		response = helpers.request(
			"PUT", f"/api/resource/Automation Rule/{rule.name}", token, json={"change_reason": "Rewritten"}
		)
		self.assertGreaterEqual(response.status, 400)
		self.assertGreaterEqual(
			helpers.request("DELETE", f"/api/resource/Version/{version}", token).status, 400
		)
		self.assertEqual(reload(rule).change_reason, "Checking the parameters")
		self.assertTrue(frappe.db.exists("Version", version))

	def test_a_new_version_starts_without_the_reason_of_the_one_before(self):
		rule = reload(make_rule(new_key(), release=True))
		with as_user(user("manager")):
			rules.change_state(rule.name, "suspend", "Wrong account")
			amended = frappe.get_doc("Automation Rule", rules.amend(rule.name))
		self.assertFalse(amended.change_reason)


class GermanProblemsTest(RuleTestCase):
	def refusal_in_german(self, rule) -> str:
		before = frappe.local.lang
		frappe.local.lang = "de"
		try:
			with as_user(user("manager")), self.assertRaises(frappe.ValidationError) as raised:
				reload(rule).submit()
		finally:
			frappe.local.lang = before
		return str(raised.exception)

	def test_a_release_names_each_problem_in_the_language_of_the_user(self):
		message = self.refusal_in_german(
			make_rule(
				new_key(),
				action="todo.unknown",
				checks="unknown.check",
				prompt_template=pack.TEMPLATE,
				template_version=1,
				answer_as="note.title",
			)
		)
		for german in (
			"Die Regel kann nicht freigegeben werden",
			"Kein Paket kennt die Aktion todo.unknown",
			"Kein Paket kennt die Prüfung unknown.check",
			"Die Prompt-Vorlage ist in Version 2",
			"Die Antwort kann nicht note.title heißen",
		):
			with self.subTest(text=german):
				self.assertIn(german, message)
		for english in ("registered", "is at version", "does not apply"):
			with self.subTest(text=english):
				self.assertNotIn(english, message)

	def test_a_rule_without_conditions_is_refused_in_german(self):
		message = self.refusal_in_german(make_rule(new_key(), conditions=[]))
		self.assertIn("Eine Regel braucht mindestens eine Gruppe von Bedingungen", message)
		self.assertNotIn("at least one group", message)
