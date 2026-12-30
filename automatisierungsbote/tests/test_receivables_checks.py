"""The checks of the receivables pack, each passing for a sound Dunning and failing for its near miss with a reason a
person can act on; a check whose input is missing fails. The checks that keep a Dunning from being made at all are
what Forderungsbote and Versandbote answer; the others are the facts of the decision."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import Sentence, Term
from automatisierungsbote.core.recheck import OF_THE_DAY
from automatisierungsbote.packs.receivables import checks
from automatisierungsbote.packs.receivables.plans import SEND_REMINDER

EMAIL = {
	"action": "Send by E-Mail",
	"channel": None,
	"print_format": "Example Dunning Letter",
	"execution": "Automatic",
	"dispatch_rule": "Example Reminder by E-Mail",
}
DAY = {"day": date(2026, 3, 25), "interest_problem": "", "grand_total": Decimal("159.00")}
SOUND = {
	"claims_app": True,
	"claims_status": "present",
	"refusal": "",
	"dunning_type": "1. Mahnung - EX",
	OF_THE_DAY: DAY,
	"actions": [EMAIL],
	"dispatch_app": True,
	"dispatch_status": "present",
	"dispatch_refusals": {},
	"reminder": "DUNN-03-26-00001",
	"previous_dispatches": [{"dispatch": "DSP-00001", "status": "Sent"}],
	"bank_data_fresh": True,
	"bank_data_date": date(2026, 3, 20),
	"possible_payments": "",
	"direct_debit": False,
	"customer": "Example Customer",
	"excluded_customers": ["Example Excluded Customer"],
	"customer_disabled": False,
	"within_automatic_days": True,
}


def run(name: str, preview: dict):
	evaluate = next(function for check, function, _only in checks.CHECKS if check == name)
	return evaluate({}, preview)


class ChecksTest(TestCase):
	def test_a_sound_dunning_passes_every_check(self):
		for name, _evaluate, _only in checks.CHECKS:
			with self.subTest(check=name):
				result = run(name, SOUND)
				self.assertTrue(result.passed, result.reason)
				self.assertEqual(result.check, name)
		self.assertEqual(run(checks.POSSIBLE, SOUND).reason.detail, "1. Mahnung - EX")
		self.assertEqual(run(checks.DISPATCH, SOUND).reason.detail, "Example Reminder by E-Mail")
		self.assertEqual(run(checks.DISPATCHED, SOUND).reason.detail, "DUNN-03-26-00001")
		first = run(checks.DISPATCHED, {**SOUND, "reminder": None, "previous_dispatches": None})
		self.assertEqual((first.passed, first.reason.code), (True, "no_previous_dunning"))
		self.assertEqual(run(checks.BANK_FRESH, SOUND).reason.detail, "2026-03-20")

	def test_each_near_miss_fails_its_check_with_its_reason(self):
		confirmed = {**EMAIL, "execution": "By Confirmation"}
		silent = {**EMAIL, "execution": None, "action": "Send by Post"}
		for name, changes, code, detail in (
			(
				checks.POSSIBLE,
				{"claims_app": False, "claims_status": "missing"},
				"forderungsbote_missing",
				"",
			),
			(checks.POSSIBLE, {"claims_app": None, "claims_status": None}, "forderungsbote_missing", ""),
			(
				checks.POSSIBLE,
				{"claims_app": False, "claims_status": "other_interface"},
				"forderungsbote_other_interface",
				"",
			),
			(checks.POSSIBLE, {"refusal": "rows_differ"}, "dunning_refused", "rows_differ"),
			(checks.POSSIBLE, {"refusal": "letter_outdated"}, "letter_outdated", ""),
			(checks.POSSIBLE, {"refusal": "letter_incomplete"}, "letter_incomplete", ""),
			(checks.POSSIBLE, {"refusal": "draft_edited"}, "draft_edited", ""),
			(checks.POSSIBLE, {"refusal": "draft_other_date"}, "draft_other_date", ""),
			(
				checks.POSSIBLE,
				{OF_THE_DAY: {**DAY, "interest_problem": "The rate of 2026-07-01 is not known."}},
				"interest_unknown",
				"The rate of 2026-07-01 is not known.",
			),
			(checks.POSSIBLE, {OF_THE_DAY: {**DAY, "grand_total": None}}, "input_missing", "grand_total"),
			(checks.POSSIBLE, {OF_THE_DAY: None}, "input_missing", "grand_total"),
			(checks.DISPATCH, {"actions": []}, "no_action", ""),
			(checks.DISPATCH, {"actions": None}, "input_missing", "actions"),
			(checks.DISPATCH, {"actions": ["Send by E-Mail"]}, "input_missing", "actions"),
			(
				checks.DISPATCH,
				{"dispatch_app": False, "dispatch_status": "missing"},
				"versandbote_missing",
				"",
			),
			(
				checks.DISPATCH,
				{"dispatch_app": False, "dispatch_status": "other_interface"},
				"versandbote_other_interface",
				"",
			),
			(
				checks.DISPATCH,
				{"actions": [EMAIL, {**EMAIL, "action": "Send by Post", "dispatch_rule": None}]},
				"no_dispatch_rule",
				"Send by Post",
			),
			(
				checks.DISPATCH,
				{"dispatch_refusals": {"Example Reminder by E-Mail": "rule_disabled"}},
				"dispatch_refused",
				"Example Reminder by E-Mail: rule_disabled",
			),
			(checks.DISPATCHED, {"previous_dispatches": None}, "dispatch_state_unknown", "DUNN-03-26-00001"),
			(checks.DISPATCHED, {"previous_dispatches": []}, "previous_not_dispatched", "DUNN-03-26-00001"),
			(
				checks.DISPATCHED,
				{
					"previous_dispatches": [
						{"dispatch": "DSP-00001", "status": "Sent"},
						{"dispatch": "DSP-00002", "status": "Failed"},
						{"dispatch": "DSP-00003", "status": "Queued"},
					]
				},
				"previous_not_sent",
				"DSP-00002: Failed, DSP-00003: Queued",
			),
			(checks.AUTOMATIC, {"actions": [EMAIL, confirmed]}, "action_by_confirmation", "Send by E-Mail"),
			(checks.AUTOMATIC, {"actions": [silent]}, "action_by_confirmation", "Send by Post"),
			(checks.AUTOMATIC, {"actions": None}, "input_missing", "actions"),
			(checks.BANK_FRESH, {"bank_data_fresh": False}, "bank_data_stale", "2026-03-20"),
			(checks.BANK_FRESH, {"bank_data_fresh": False, "bank_data_date": None}, "bank_data_stale", "-"),
			(
				checks.NO_PAYMENT,
				{"possible_payments": "ACC-BTN-2026-00003 (119.00, 2026-03-19)"},
				"unassigned_payment",
				"ACC-BTN-2026-00003 (119.00, 2026-03-19)",
			),
			(checks.NO_PAYMENT, {"possible_payments": None}, "input_missing", "possible_payments"),
			(checks.NOT_COLLECTED, {"direct_debit": True}, "collected_by_company", ""),
			(checks.NOT_COLLECTED, {"direct_debit": None}, "input_missing", "direct_debit"),
			(
				checks.NOT_EXCLUDED,
				{"customer": "Example Excluded Customer"},
				"customer_excluded",
				"Example Excluded Customer",
			),
			(checks.NOT_EXCLUDED, {"customer": None}, "input_missing", "customer"),
			(checks.NOT_EXCLUDED, {"excluded_customers": None}, "input_missing", "customer"),
			(checks.ENABLED, {"customer_disabled": True}, "customer_disabled", ""),
			(checks.ENABLED, {"customer_disabled": None}, "input_missing", "customer_disabled"),
			(checks.RECENT, {"within_automatic_days": False}, "overdue_too_long", ""),
		):
			with self.subTest(check=name, changes=changes):
				result = run(name, {**SOUND, **changes})
				self.assertFalse(result.passed)
				self.assertEqual((result.reason.code, result.reason.detail), (code, detail))

	def test_refusals_that_are_no_mapping_are_not_held_against_a_rule(self):
		self.assertTrue(run(checks.DISPATCH, {**SOUND, "dispatch_refusals": None}).passed)

	def test_what_the_owners_refuse_refuses_also_a_person_and_the_facts_of_the_decision_only_bar_automation(
		self,
	):
		classes = {name: only for name, _evaluate, only in checks.CHECKS}
		self.assertEqual(
			{name for name, only in classes.items() if not only},
			{checks.POSSIBLE, checks.DISPATCH},
		)
		self.assertTrue(classes[checks.AUTOMATIC])
		self.assertTrue(classes[checks.DISPATCHED])
		for check in checks.declarations():
			self.assertEqual(check.actions, (SEND_REMINDER,))
			self.assertEqual(check.title, checks.TITLES[check.name])
			self.assertEqual(check.confirmation_only, classes[check.name])

	def test_the_checks_the_owners_enforce_now_are_gone(self):
		names = {name for name, _evaluate, _only in checks.CHECKS}
		for gone in (
			"receivables.invoice_open",
			"receivables.latest_reminder",
			"receivables.first_reminder_without_charges",
			"receivables.no_charges_for_consumers",
			"receivables.recipient_known",
		):
			self.assertNotIn(gone, names)

	def test_the_actions_a_reason_names_are_terms_the_user_interface_translates(self):
		for code in ("action_by_confirmation", "no_dispatch_rule"):
			with self.subTest(code=code):
				sentence = checks.explain(code, "Send by E-Mail, Send by Post")
				self.assertEqual(sentence.values, {"detail": [Term("Send by E-Mail"), Term("Send by Post")]})

	def test_dates_and_amounts_in_a_reason_are_values_the_user_interface_formats(self):
		self.assertEqual(
			checks.explain("bank_data_stale", "2026-11-30").values, {"detail": date(2026, 11, 30)}
		)
		self.assertEqual(
			checks.explain("bank_data_fresh", "2026-11-30").values, {"detail": date(2026, 11, 30)}
		)
		self.assertEqual(checks.explain("bank_data_stale", "-").values, {"detail": "-"})
		credits = checks.explain(
			"unassigned_payment",
			"ACC-BTN-2026-00003 (119.00, 2026-03-19), ACC-PAY-2026-00001 (-3.5, 2026-03-01)",
		).values["detail"]
		self.assertEqual(
			credits,
			[
				Sentence(
					"{name} ({amount}, {day})",
					{"name": "ACC-BTN-2026-00003", "amount": Decimal("119.00"), "day": date(2026, 3, 19)},
				),
				Sentence(
					"{name} ({amount}, {day})",
					{"name": "ACC-PAY-2026-00001", "amount": Decimal("-3.5"), "day": date(2026, 3, 1)},
				),
			],
		)
		self.assertEqual(checks.explain("unassigned_payment", "not a list").values, {"detail": "not a list"})

	def test_every_refusal_of_versandbote_and_every_status_of_a_dispatch_is_worded(self):
		codes = (
			"rule_sends_by_itself",
			"rule_disabled",
			"rule_other_doctype",
			"template_not_html",
			"template_other_doctype",
			"document_cancelled",
			"document_draft",
			"rule_does_not_apply",
			"no_recipient",
			"recipient_invalid",
			"stored_file_missing",
			"linked_document_cancelled",
			"rule_unknown",
			"condition_error",
			"channel_unknown",
			"another_rule_sends_by_itself",
			"document_unknown",
			"not_permitted",
		)
		self.assertEqual(sorted(checks.DISPATCH_CODES), sorted(codes))
		self.assertEqual(
			checks.explain(
				"dispatch_refused", "Mahnung per E-Mail: rule_disabled, Post: something_new"
			).values,
			{
				"detail": [
					Sentence(
						"{rule}: {why}",
						{
							"rule": "Mahnung per E-Mail",
							"why": Sentence(checks.DISPATCH_CODES["rule_disabled"]),
						},
					),
					Sentence("{rule}: {why}", {"rule": "Post", "why": "something_new"}),
				]
			},
		)
		self.assertEqual(
			checks.explain("previous_not_sent", "DSP-00002: Failed, DSP-00003: Not Sent").values,
			{
				"detail": [
					Sentence("{dispatch}: {status}", {"dispatch": "DSP-00002", "status": Term("Failed")}),
					Sentence("{dispatch}: {status}", {"dispatch": "DSP-00003", "status": Term("Not Sent")}),
				]
			},
		)
		self.assertEqual(checks.explain("previous_not_sent", "odd").values, {"detail": "odd"})
		for text in (*checks.DISPATCH_CODES.values(), *checks.STATUSES):
			self.assertIn(text, checks.TEXTS)

	def test_every_reason_reads_as_a_sentence(self):
		for code, text in checks.SENTENCES.items():
			with self.subTest(code=code):
				sentence = checks.explain(code, "x")
				detail = [Term("x")] if code in checks.ACTION_CODES else "x"
				self.assertEqual((sentence.text, sentence.values), (text, {"detail": detail}))
		self.assertIsNone(checks.explain("unknown", ""))
		self.assertEqual(
			checks.TEXTS,
			(
				*checks.TITLES.values(),
				*checks.SENTENCES.values(),
				*checks.DISPATCH_CODES.values(),
				*checks.STATUSES,
			),
		)
