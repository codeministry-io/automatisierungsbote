"""Several companies on one site: a person whom a User Permission restricts to one company handles, evaluates
again, sweeps and reads only what belongs to that company through the methods of the desk, and learns nothing of
another company that the same method would not say of one that does not exist. A person without such a restriction
works as before.

The decisions are about notes of the test pack and the documents are Bank Transactions of the engine's tests; both
companies are invented."""

import contextlib
import json
from unittest import mock

import frappe

from automatisierungsbote import decisions, deliveries, engine, messages, rules
from automatisierungsbote.core import provider_retry
from automatisierungsbote.core.lifecycle import MANAGER, REVIEWER
from automatisierungsbote.records.decisions import PERSON
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import COMPANY, OTHER_COMPANY, as_user, user
from automatisierungsbote.tests.test_automation_decision import make_note, proposal, released_rule
from automatisierungsbote.tests.test_engine import SETTINGS, EngineTestCase, transaction

setUpModule, tearDownModule = helpers.site_guard()

DECISION = "Automation Decision"
MISSING_DECISION = "AD-NO-SUCH-DECISION"
MISSING_COMPANY = "Automatisierungsbote Fehlt GmbH"
MISSING_TRANSACTION = "ACC-BTN-NO-SUCH-ROW"
LIMITED = {
	"reviewer": ("automatisierungsbote-reviewer-of-one@example.com", [REVIEWER]),
	"manager": ("automatisierungsbote-manager-of-one@example.com", [MANAGER]),
}


def limited(key: str) -> str:
	"""A user with the roles of `key` whom a User Permission restricts to the test company."""
	email, roles = LIMITED[key]
	helpers.make_user(email, roles)
	if not frappe.db.exists("User Permission", {"user": email, "allow": "Company", "for_value": COMPANY}):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": email,
				"allow": "Company",
				"for_value": COMPANY,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
	return email


def answer(call, *names: str) -> tuple[type, str]:
	"""The class and the message of the refusal of a call, with the names it was given replaced, so that the refusal
	for one name compares with the refusal for another."""
	try:
		call()
	except Exception as error:
		text = str(error)
		for name in names:
			text = text.replace(name, "<name>")
		return type(error), text
	raise AssertionError("the call was not refused")


def other_settings() -> None:
	"""Settings for the second company, so that it is evaluated as the test company is."""
	if not frappe.db.exists(SETTINGS, OTHER_COMPANY):
		frappe.get_doc(
			{
				"doctype": SETTINGS,
				"company": OTHER_COMPANY,
				"evaluation_enabled": 1,
				"evaluate_from": "2026-01-01",
				"automatic_allowed": 0,
				"acting_user": user("acting"),
			}
		).insert(ignore_permissions=True)


class SeparationTestCase(EngineTestCase):
	def setUp(self):
		super().setUp()
		self.reviewer = limited("reviewer")
		self.manager = limited("manager")


class DecisionActionsTest(SeparationTestCase):
	"""Confirm, Change, Reject and Undo answer a decision of another company as one that does not exist."""

	def setUp(self):
		super().setUp()
		self.rule = released_rule()

	def actions(self, name: str) -> dict:
		return {
			"confirm": lambda: decisions.confirm(name),
			"change": lambda: decisions.change(name, '{"priority": "High"}'),
			"reject": lambda: decisions.reject(name, "Not an invoice"),
			"undo": lambda: decisions.undo(name, "Booked by hand"),
		}

	def test_a_decision_of_another_company_is_answered_as_one_that_does_not_exist(self):
		foreign = decisions.record(proposal(make_note(), self.rule), company=OTHER_COMPANY)
		missing = self.actions(MISSING_DECISION)
		with as_user(self.reviewer):
			for method, call in self.actions(foreign).items():
				with self.subTest(method=method):
					refused = answer(call, foreign)
					self.assertEqual(refused, answer(missing[method], MISSING_DECISION))
					self.assertIs(refused[0], frappe.DoesNotExistError)
		stored = frappe.get_doc(DECISION, foreign)
		self.assertEqual(stored.executed, 0)
		self.assertFalse(stored.review)
		self.assertFalse(stored.undone_at)
		self.assertEqual(frappe.session.user, "Administrator")

	def test_the_restricted_reviewer_handles_the_decisions_of_its_own_company(self):
		confirmed = decisions.record(proposal(make_note(), self.rule), company=COMPANY)
		changed = decisions.record(proposal(make_note(), self.rule), company=COMPANY)
		rejected = decisions.record(proposal(make_note(), self.rule), company=COMPANY)
		with as_user(self.reviewer):
			decisions.confirm(confirmed)
			decisions.undo(confirmed, "Booked by hand")
			decisions.change(changed, '{"priority": "High"}')
			decisions.reject(rejected, "Not an invoice")
		self.assertIsNotNone(frappe.db.get_value(DECISION, confirmed, "undone_at"))
		self.assertEqual(frappe.db.get_value(DECISION, changed, "review"), "Changed")
		self.assertEqual(frappe.db.get_value(DECISION, rejected, "review"), "Rejected")

	def test_a_reviewer_without_a_restriction_handles_a_decision_of_any_company(self):
		foreign = decisions.record(proposal(make_note(), self.rule), company=OTHER_COMPANY)
		with as_user(user("reviewer")):
			decisions.reject(foreign, "Not an invoice")
		self.assertEqual(frappe.db.get_value(DECISION, foreign, "review"), "Rejected")

	def locked(self, name: str, email: str) -> list[tuple[str, str]]:
		"""The documents Reject locks one after the other for the person, whether it is refused or not."""
		found, read = [], frappe.db.get_value

		def reading(doctype, filters=None, *args, **kwargs):
			if kwargs.get("for_update"):
				found.append((doctype, filters))
			return read(doctype, filters, *args, **kwargs)

		with (
			as_user(email),
			mock.patch.object(frappe.db, "get_value", reading),
			contextlib.suppress(frappe.DoesNotExistError),
		):
			decisions.reject(name, "Not an invoice")
		return found

	def test_a_decision_the_person_may_not_read_is_not_locked_and_neither_is_its_document(self):
		foreign = decisions.record(proposal(make_note(), self.rule), company=OTHER_COMPANY)
		self.assertEqual(self.locked(foreign, self.reviewer), [])

	def test_the_document_is_locked_before_the_decision_as_the_job_of_the_engine_does(self):
		note = make_note()
		own = decisions.record(proposal(note, self.rule), company=COMPANY)
		self.assertEqual(self.locked(own, self.reviewer)[:2], [("Note", note), (DECISION, own)])


class UnsettledMailTest(SeparationTestCase):
	"""The mail of a decision of another company is answered as that of a decision that does not exist."""

	def test_a_mail_of_another_company_is_neither_shown_nor_settled(self):
		foreign = decisions.record(proposal(make_note(), released_rule()), company=OTHER_COMPANY)
		for method, call in (
			("unsettled", deliveries.unsettled),
			("settle", lambda name: deliveries.settle(name, 1, "Asked the recipient")),
		):
			with self.subTest(method=method), as_user(self.reviewer):
				refused = answer(lambda call=call: call(foreign), foreign)
				self.assertEqual(refused, answer(lambda call=call: call(MISSING_DECISION), MISSING_DECISION))
				self.assertIs(refused[0], frappe.DoesNotExistError)

	def test_a_reviewer_who_may_read_the_decision_is_answered(self):
		rule = released_rule()
		own = decisions.record(proposal(make_note(), rule), company=COMPANY)
		foreign = decisions.record(proposal(make_note(), rule), company=OTHER_COMPANY)
		with as_user(self.reviewer):
			self.assertIsNone(deliveries.unsettled(own))
		with as_user(user("reviewer")):
			self.assertIsNone(deliveries.unsettled(foreign))


class LaterDecisionTest(SeparationTestCase):
	"""A later decision about the same document is named only to a reader who may read it."""

	def setUp(self):
		super().setUp()
		self.rule = released_rule()

	def superseded(self, later_company: str) -> tuple[str, str]:
		"""An open proposal of the test company and a later decision by hand about its note in `later_company`."""
		note = make_note()
		first = decisions.record(proposal(note, self.rule, 1), company=COMPANY)
		later = decisions.record(proposal(note, self.rule, 2), company=later_company)
		frappe.db.set_value(DECISION, later, "origin", PERSON)
		return first, later

	def refusal(self, name: str) -> str:
		with self.assertRaises(frappe.ValidationError) as refused:
			decisions.confirm(name)
		return str(refused.exception)

	def test_a_later_decision_of_another_company_is_not_named(self):
		first, later = self.superseded(OTHER_COMPANY)
		with as_user(self.reviewer):
			view = decisions.presentation(first)
			(summary,) = decisions.summaries(json.dumps([first]))
			said = self.refusal(first)
		self.assertNotIn(later, json.dumps(view, default=str))
		self.assertEqual(view["status"]["label"], "Superseded")
		self.assertIn(
			"A later evaluation of the document supersedes this decision.",
			[item["text"] for item in view["happened"]],
		)
		self.assertEqual(summary["status"]["label"], "Superseded")
		self.assertNotIn(later, json.dumps(summary, default=str))
		self.assertEqual(said, messages.DECISION_PROBLEMS["superseded"])

	def test_a_later_decision_the_restricted_reviewer_may_read_is_named(self):
		first, later = self.superseded(COMPANY)
		with as_user(self.reviewer):
			view = decisions.presentation(first)
			(summary,) = decisions.summaries(json.dumps([first]))
			said = self.refusal(first)
		self.assertIn(later, [(item["link"] or {}).get("name") for item in view["happened"]])
		self.assertEqual(view["status"]["label"], "Done by Hand")
		self.assertEqual(summary["status"]["label"], "Done by Hand")
		self.assertIn(later, said)

	def test_a_reviewer_without_a_restriction_reads_the_name_as_before(self):
		first, later = self.superseded(OTHER_COMPANY)
		with as_user(user("reviewer")):
			view = decisions.presentation(first)
			(summary,) = decisions.summaries(json.dumps([first]))
			said = self.refusal(first)
		self.assertIn(later, [(item["link"] or {}).get("name") for item in view["happened"]])
		self.assertEqual(summary["status"]["label"], "Done by Hand")
		self.assertEqual(said, messages.SUPERSEDED_BY.format(later))


class EvaluateAgainTest(SeparationTestCase):
	"""Evaluate Again answers a document of another company as one that does not exist."""

	def test_a_document_of_another_company_is_answered_as_one_that_does_not_exist(self):
		with self.scheduled():
			foreign = transaction(company=OTHER_COMPANY)
		with as_user(self.reviewer), self.scheduled() as scheduled:
			refused = answer(lambda: engine.reevaluate("Bank Transaction", foreign), foreign)
			self.assertEqual(
				refused,
				answer(
					lambda: engine.reevaluate("Bank Transaction", MISSING_TRANSACTION), MISSING_TRANSACTION
				),
			)
		self.assertEqual(scheduled, [])
		self.assertEqual(refused[1], messages.SUBJECT_MISSING.format("Bank Transaction", "<name>"))

	def test_the_restricted_reviewer_evaluates_a_document_of_its_own_company_again(self):
		with self.scheduled():
			own = transaction()
		with as_user(self.reviewer), self.scheduled() as scheduled:
			self.assertEqual(engine.reevaluate("Bank Transaction", own), {"generation": 1})
		self.assertEqual(scheduled, [("Bank Transaction", own, 1)])

	def test_a_reviewer_without_a_restriction_evaluates_a_document_of_any_company_again(self):
		with self.scheduled():
			foreign = transaction(company=OTHER_COMPANY)
		with as_user(user("reviewer")), self.scheduled() as scheduled:
			self.assertEqual(engine.reevaluate("Bank Transaction", foreign), {"generation": 1})
		self.assertEqual(scheduled, [("Bank Transaction", foreign, 1)])


class SweepAndHealthTest(SeparationTestCase):
	"""The sweep, the retry of the model provider and the health of a company that the manager may not read are
	answered as for a company without settings."""

	def setUp(self):
		super().setUp()
		other_settings()

	def test_the_sweep_and_the_retry_of_another_company_are_answered_as_for_a_company_without_settings(self):
		for method in (engine.run_sweep, engine.retry_model_provider):
			with self.subTest(method=method.__name__), as_user(self.manager), self.scheduled() as scheduled:
				refused = answer(lambda method=method: method(OTHER_COMPANY), OTHER_COMPANY)
				self.assertEqual(
					refused, answer(lambda method=method: method(MISSING_COMPANY), MISSING_COMPANY)
				)
				self.assertEqual(refused[1], messages.NO_SETTINGS.format("<name>"))
				self.assertEqual(scheduled, [])

	def test_the_restricted_manager_sweeps_and_retries_its_own_company(self):
		with as_user(self.manager), self.scheduled():
			self.assertEqual(engine.run_sweep(COMPANY)["retried"], 0)
			self.assertEqual(engine.retry_model_provider(COMPANY), {"scheduled": 0})

	def test_a_manager_without_a_restriction_sweeps_any_company(self):
		with as_user(user("manager")), self.scheduled():
			self.assertEqual(engine.run_sweep(OTHER_COMPANY)["retried"], 0)
			self.assertEqual(engine.retry_model_provider(OTHER_COMPANY), {"scheduled": 0})

	def health(self, email: str, company: str | None = None) -> tuple[dict, list]:
		with (
			as_user(email),
			mock.patch.object(engine, "unreadable_account", return_value=True),
			mock.patch.object(engine, "_last_provider_error", return_value=None) as last,
		):
			found = engine.health(company)
		(companies,) = last.call_args.args
		return found, companies

	def test_the_health_covers_only_the_companies_the_manager_may_read(self):
		found, companies = self.health(self.manager)
		self.assertIn(COMPANY, found["accounts_unreadable"])
		self.assertNotIn(OTHER_COMPANY, found["accounts_unreadable"])
		self.assertIn(COMPANY, companies)
		self.assertNotIn(OTHER_COMPANY, companies)
		self.assertEqual(self.health(self.manager, COMPANY)[1], [COMPANY])

	def test_the_health_of_another_company_is_answered_as_for_a_company_that_does_not_exist(self):
		with as_user(self.manager):
			refused = answer(lambda: engine.health(OTHER_COMPANY), OTHER_COMPANY)
			self.assertEqual(refused, answer(lambda: engine.health(MISSING_COMPANY), MISSING_COMPANY))
		self.assertIs(refused[0], frappe.PermissionError)

	def test_a_manager_without_a_restriction_reads_the_health_of_every_company(self):
		found, companies = self.health(user("manager"))
		self.assertIn(COMPANY, found["accounts_unreadable"])
		self.assertIn(OTHER_COMPANY, found["accounts_unreadable"])
		self.assertIn(OTHER_COMPANY, companies)
		self.assertEqual(self.health(user("manager"), OTHER_COMPANY)[1], [OTHER_COMPANY])

	def test_the_health_counts_no_held_action_of_another_company(self):
		held = ("waiting_to_execute", "execution_given_up")
		before = {email: self.health(email)[0] for email in (self.manager, user("manager"))}
		rule = released_rule()
		for code in (provider_retry.ACTION_WAITING, provider_retry.ACTION_EXHAUSTED):
			foreign = decisions.record(proposal(make_note(), rule), company=OTHER_COMPANY)
			frappe.db.set_value(DECISION, foreign, "reasons", f'[{{"code":"{code}","detail":"x"}}]')
		for email, more in ((self.manager, 0), (user("manager"), 1)):
			found = self.health(email)[0]
			self.assertEqual([found[key] - before[email][key] for key in held], [more, more])


class PrintedNamesTest(SeparationTestCase):
	"""A further name that is the name of another company is refused; the company is named only to a manager whom no
	User Permission keeps from it."""

	def refusal(self, email: str) -> str:
		document = frappe.get_doc(SETTINGS, COMPANY)
		document.printed_names = frappe.db.get_value("Company", OTHER_COMPANY, "company_name")
		with as_user(email), self.assertRaises(frappe.ValidationError) as refused:
			document.save()
		return str(refused.exception)

	def test_the_other_company_is_not_named_to_a_manager_restricted_to_one(self):
		printed = frappe.db.get_value("Company", OTHER_COMPANY, "company_name")
		self.assertEqual(self.refusal(self.manager), messages.PRINTED_NAME_TAKEN_UNNAMED.format(printed))

	def test_a_manager_without_a_restriction_reads_which_company_it_is(self):
		printed = frappe.db.get_value("Company", OTHER_COMPANY, "company_name")
		self.assertEqual(
			self.refusal(user("manager")), messages.PRINTED_NAME_TAKEN.format(printed, OTHER_COMPANY)
		)


class RuleFormTest(SeparationTestCase):
	"""The form of a rule says nothing of a company the person may not work with."""

	def test_the_model_steps_of_another_company_are_answered_as_for_a_company_that_does_not_exist(self):
		with mock.patch.object(rules, "model_steps_allowed", return_value=True):
			with as_user(self.reviewer):
				foreign = rules.rule_options(company=OTHER_COMPANY)["model_steps"]
				missing = rules.rule_options(company=MISSING_COMPANY)["model_steps"]
				own = rules.rule_options(company=COMPANY)["model_steps"]
			with as_user(user("reviewer")):
				unrestricted = rules.rule_options(company=OTHER_COMPANY)["model_steps"]
		self.assertEqual((foreign, missing, own, unrestricted), (False, False, True, True))

	def test_the_parameters_of_a_rule_of_another_company_are_answered_as_for_a_company_that_does_not_exist(
		self,
	):
		with as_user(self.reviewer):
			refused = answer(lambda: rules.parameters_from_form(None, "{}", "", OTHER_COMPANY), OTHER_COMPANY)
			self.assertEqual(
				refused,
				answer(lambda: rules.parameters_from_form(None, "{}", "", MISSING_COMPANY), MISSING_COMPANY),
			)
			self.assertIs(refused[0], frappe.PermissionError)
			self.assertEqual(rules.parameters_from_form(None, "{}", "", COMPANY)["problems"], [])
		with as_user(user("reviewer")):
			self.assertEqual(rules.parameters_from_form(None, "{}", "", OTHER_COMPANY)["problems"], [])
