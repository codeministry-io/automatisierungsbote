"""The facts of the receivables pack, without Frappe: how an answer of Forderungsbote becomes a case, on which
document each case is decided, which documents the triggers name, and the facts of a case with and without the sister
apps. The facts about the claim (level, charges, interest, deadline, direct debit, kind of customer) are what
Forderungsbote answers; the pack computes none of them."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.receivables import facts
from automatisierungsbote.packs.receivables.facts import (
	BankValues,
	CaseValues,
	Credit,
	OwnerCase,
	PartyValues,
	Preview,
)

TODAY = date(2026, 4, 6)
ANSWER = {
	"sales_invoice": "ACC-SINV-2026-00042",
	"payment_schedules": ["ps-1", "ps-2"],
	"customer": "Example Customer",
	"customer_kind": "Business",
	"customer_disabled": False,
	"currency": "EUR",
	"outstanding": Decimal("119.00"),
	"due_date": date(2026, 3, 2),
	"level_reached": 0,
	"dunning_type": "Zahlungserinnerung - EX",
	"dunning_level": 1,
	"due_since": date(2026, 3, 7),
	"last_reminder": None,
	"last_reminder_date": None,
	"collected_by_sepa_direct_debit": False,
	"state": "due",
}
LATER = {
	**ANSWER,
	"payment_schedules": ["ps-1"],
	"level_reached": 1,
	"dunning_type": "1. Mahnung - EX",
	"dunning_level": 2,
	"due_since": date(2026, 3, 22),
	"last_reminder": "DUNN-03-26-00001",
	"last_reminder_date": date(2026, 3, 7),
}
WHOLE = {**ANSWER, "sales_invoice": "ACC-SINV-2026-00007", "payment_schedules": []}
PARTY = PartyValues(
	"ACC-SINV-2026-00042",
	"Example Customer",
	("ps-1",),
	customer_name="Example Customer GmbH",
	recipient=" ap@example.com ",
	language="de",
	customer_type="Company",
	modes=("Example Transfer", "Example Transfer"),
)
EMAIL = {
	"action": "Send by E-Mail",
	"channel": "",
	"print_format": "Example Dunning Letter",
	"execution": "Automatic",
	"dispatch_rule": "Example Reminder by E-Mail",
}
PERIOD = {
	"sales_invoice": "ACC-SINV-2026-00042",
	"payment_schedule": "ps-1",
	"from_date": date(2026, 3, 22),
	"to_date": date(2026, 4, 6),
	"days": 16,
	"outstanding": Decimal("119.00"),
	"reference_rate": Decimal("1.27"),
	"spread": Decimal(9),
	"rate": Decimal("10.27"),
	"amount": Decimal("0.54"),
	"carried_from": None,
}


def case(answer: dict) -> OwnerCase:
	found = facts.owner_case(answer)
	assert found is not None
	return found


class OwnerCaseTest(TestCase):
	def test_an_answer_of_forderungsbote_reads_as_a_case(self):
		found = case(ANSWER)
		self.assertEqual(
			(
				found.sales_invoice,
				found.payment_schedules,
				found.rows,
				found.outstanding,
				found.dunning_level,
			),
			("ACC-SINV-2026-00042", ("ps-1", "ps-2"), ("ps-1", "ps-2"), Decimal("119.00"), 1),
		)
		self.assertIsNone(found.last_reminder)
		later = case({**LATER, "due_date": "2026-03-02", "outstanding": "119.00"})
		self.assertEqual(
			(later.due_date, later.outstanding, later.last_reminder, later.last_reminder_date),
			(date(2026, 3, 2), Decimal("119.00"), "DUNN-03-26-00001", date(2026, 3, 7)),
		)
		self.assertEqual(case(WHOLE).rows, (facts.WHOLE_INVOICE,))
		self.assertTrue(
			case({**ANSWER, "collected_by_sepa_direct_debit": True}).collected_by_sepa_direct_debit
		)

	def test_an_answer_that_does_not_read_as_a_case_is_none(self):
		for changes in (
			{"sales_invoice": ""},
			{"customer": None},
			{"outstanding": "NaN"},
			{"outstanding": True},
			{"outstanding": 1.5},
			{"due_date": "not a date"},
			{"level_reached": "1"},
			{"dunning_level": False},
		):
			with self.subTest(changes=changes):
				self.assertIsNone(facts.owner_case({**ANSWER, **changes}))
		self.assertIsNone(
			facts.owner_case({key: value for key, value in ANSWER.items() if key != "currency"})
		)


class SubjectTest(TestCase):
	def test_each_case_is_decided_on_one_document(self):
		self.assertEqual(facts.subject_of(case(ANSWER)), ("Payment Schedule", "ps-1"))
		self.assertEqual(facts.subject_of(case(LATER)), ("Dunning", "DUNN-03-26-00001"))
		self.assertEqual(facts.subject_of(case(WHOLE)), ("Sales Invoice", "ACC-SINV-2026-00007"))

	def test_the_case_of_a_document_and_the_documents_of_a_type(self):
		cases = [case(ANSWER), case(LATER), case(WHOLE)]
		self.assertEqual(facts.case_for(cases, "Dunning", "DUNN-03-26-00001"), cases[1])
		self.assertIsNone(facts.case_for(cases, "Payment Schedule", "ps-2"))
		self.assertEqual(facts.subjects(cases, "Payment Schedule", date(2026, 1, 1)), ["ps-1"])
		self.assertEqual(facts.subjects(cases, "Sales Invoice", date(2026, 1, 1)), ["ACC-SINV-2026-00007"])
		self.assertEqual(facts.subjects(cases, "Payment Schedule", date(2026, 3, 3)), [])
		self.assertEqual(facts.subjects(cases, "Payment Schedule", None), [])


class WaitingTest(TestCase):
	def test_a_proposal_waits_while_its_document_is_open(self):
		self.assertTrue(facts.invoice_waits({"docstatus": 1, "outstanding_amount": "1.00"}))
		for values in (
			{"docstatus": 1, "outstanding_amount": 0},
			{"docstatus": 2, "outstanding_amount": 5},
			{"docstatus": 1, "outstanding_amount": "x"},
			{"docstatus": 1, "outstanding_amount": "Infinity"},
		):
			self.assertFalse(facts.invoice_waits(values))
		self.assertTrue(facts.reminder_waits({"docstatus": 1, "status": "Unresolved"}))
		self.assertFalse(facts.reminder_waits({"docstatus": 1, "status": "Resolved"}))


class TextsTest(TestCase):
	def test_credits_read_back_from_their_text(self):
		credits = (Credit("ACC-PAY-2026-00001", Decimal("50.00"), date(2026, 3, 1)),)
		self.assertEqual(facts.read_credits(facts.credits_text(credits)), list(credits))
		for text in (None, "not json", "{}", '[["a", "1"]]', '[["a", "x", "2026-03-01"]]'):
			self.assertEqual(facts.read_credits(text), [])

	def test_amounts_of_a_period_the_site_gives_as_floats_are_kept_as_exact_text(self):
		periods = json.loads(
			facts.periods_text([{**PERIOD, "outstanding": 119.0, "rate": 10.27, "amount": 0.54}])
		)
		self.assertEqual(
			(periods[0]["outstanding"], periods[0]["rate"], periods[0]["amount"]), ("119.0", "10.27", "0.54")
		)

	def test_lists_and_refusals_read_back_from_their_text(self):
		periods = json.loads(facts.periods_text([PERIOD]))
		self.assertEqual(periods[0]["from_date"], "2026-03-22")
		self.assertEqual(
			(periods[0]["rate"], periods[0]["days"], periods[0]["carried_from"]), ("10.27", 16, None)
		)
		self.assertEqual(
			facts.read_list(facts.actions_text([EMAIL])),
			[{**EMAIL, "channel": None, "dispatch_rule_title": None}],
		)
		for text in (None, "not json", "{}", "[1]"):
			self.assertEqual(facts.read_list(text), [])
		self.assertEqual(
			facts.read_refusals('{"rule": "rule_disabled", "other": ""}'), {"rule": "rule_disabled"}
		)
		for text in (None, "not json", "[]"):
			self.assertIsNone(facts.read_refusals(text))


class FactsTest(TestCase):
	def test_without_forderungsbote_only_the_party_and_the_bank_are_known(self):
		found = facts.facts(CaseValues(PARTY, TODAY, claims_status="missing"))
		self.assertEqual(
			found,
			{
				facts.INVOICE_KEY: "ACC-SINV-2026-00042",
				facts.CUSTOMER: "Example Customer",
				facts.CUSTOMER_NAME: "Example Customer GmbH",
				facts.CUSTOMER_DISABLED: False,
				facts.CUSTOMER_TYPE: "Company",
				facts.LANGUAGE: "de",
				facts.MODES: '["Example Transfer"]',
				facts.ROWS: '["ps-1"]',
				facts.RECIPIENT: "ap@example.com",
				facts.POSSIBLE_PAYMENTS: 0,
				facts.POSSIBLE_PAYMENT_NAMES: "[]",
				facts.CLAIMS_APP: False,
				facts.DISPATCH_APP: False,
				facts.CLAIMS_STATUS: "missing",
				facts.DISPATCH_STATUS: "missing",
				facts.EVALUATED_ON: TODAY,
			},
		)
		other = facts.facts(
			CaseValues(PARTY, TODAY, claims_status="other_interface", dispatch_status="present")
		)
		self.assertEqual(
			(other[facts.CLAIMS_APP], other[facts.CLAIMS_STATUS], other[facts.DISPATCH_APP]),
			(False, "other_interface", True),
		)

	def test_a_document_that_decides_no_due_case_has_no_facts_of_the_claim(self):
		found = facts.facts(CaseValues(PartyValues("ACC-SINV-2026-00042", "Example Customer"), TODAY))
		self.assertTrue(found[facts.CLAIMS_APP])
		for key in (
			facts.NEXT_LEVEL,
			facts.OUTSTANDING,
			facts.RECIPIENT,
			facts.CUSTOMER_NAME,
			facts.BANK_AGE,
		):
			self.assertNotIn(key, found)

	def test_the_facts_of_a_due_case_come_from_forderungsbote(self):
		bank = BankValues(
			date(2026, 4, 3), (Credit("ACC-BTN-2026-00009", Decimal("3.00"), date(2026, 4, 1)),)
		)
		preview = Preview(
			flat_sum=Decimal(40),
			total_interest=Decimal("0.54"),
			grand_total=Decimal("159.54"),
			payment_deadline=date(2026, 4, 20),
			charges_note="DUNN-03-26-00001 is not carried forward.",
			periods=(PERIOD,),
		)
		found = facts.facts(
			CaseValues(
				PARTY,
				TODAY,
				bank=bank,
				case=case(LATER),
				preview=preview,
				actions=(EMAIL,),
				dispatch_status="present",
				dispatch_refusals={"Example Reminder by E-Mail": "rule_disabled"},
				previous_dispatches=({"name": "DSP-00001", "rule": "r", "status": "Queued"},),
			)
		)
		self.assertEqual(
			{key: found[key] for key in found if key not in (facts.PERIODS, facts.ACTIONS)},
			{
				facts.INVOICE_KEY: "ACC-SINV-2026-00042",
				facts.CUSTOMER: "Example Customer",
				facts.CUSTOMER_NAME: "Example Customer GmbH",
				facts.CUSTOMER_DISABLED: False,
				facts.CUSTOMER_TYPE: "Company",
				facts.LANGUAGE: "de",
				facts.MODES: '["Example Transfer"]',
				facts.ROWS: '["ps-1"]',
				facts.RECIPIENT: "ap@example.com",
				facts.BANK_DATE: date(2026, 4, 3),
				facts.BANK_AGE: 3,
				facts.POSSIBLE_PAYMENTS: 1,
				facts.POSSIBLE_PAYMENT_NAMES: '[["ACC-BTN-2026-00009", "3.00", "2026-04-01"]]',
				facts.CLAIMS_APP: True,
				facts.DISPATCH_APP: True,
				facts.CLAIMS_STATUS: "present",
				facts.DISPATCH_STATUS: "present",
				facts.EVALUATED_ON: TODAY,
				facts.PREVIOUS_DISPATCHES: '[{"dispatch": "DSP-00001", "status": "Queued"}]',
				facts.DUE_DATE: date(2026, 3, 2),
				facts.DAYS_OVERDUE: 35,
				facts.OUTSTANDING: Decimal("119.00"),
				facts.CURRENCY: "EUR",
				facts.LEVEL: 1,
				facts.NEXT_LEVEL: 2,
				facts.DUNNING_TYPE: "1. Mahnung - EX",
				facts.CUSTOMER_KIND: "Business",
				facts.DIRECT_DEBIT: False,
				facts.DUE_SINCE: date(2026, 3, 22),
				facts.LAST_REMINDER: "DUNN-03-26-00001",
				facts.DAYS_SINCE_REMINDER: 30,
				facts.DISPATCH_REFUSALS: '{"Example Reminder by E-Mail": "rule_disabled"}',
				facts.FLAT_SUM: Decimal(40),
				facts.INTEREST: Decimal("0.54"),
				facts.TOTAL: Decimal("159.54"),
				facts.DEADLINE: date(2026, 4, 20),
				facts.CHARGES_NOTE: "DUNN-03-26-00001 is not carried forward.",
			},
		)
		self.assertEqual(
			facts.read_list(found[facts.ACTIONS]), [{**EMAIL, "channel": None, "dispatch_rule_title": None}]
		)
		self.assertEqual(facts.read_list(found[facts.PERIODS])[0]["amount"], "0.54")

	def test_a_case_forderungsbote_would_not_dun_names_its_refusal_and_no_charges(self):
		found = facts.facts(
			CaseValues(PARTY, TODAY, case=case(ANSWER), preview=Preview(refusal="rows_differ"))
		)
		self.assertEqual(found[facts.REFUSAL], "rows_differ")
		self.assertEqual(found[facts.ROWS], '["ps-1", "ps-2"]')
		self.assertNotIn(facts.LAST_REMINDER, found)
		self.assertNotIn(facts.DAYS_SINCE_REMINDER, found)
		self.assertFalse(found[facts.DISPATCH_APP])
		for key in (facts.FLAT_SUM, facts.TOTAL, facts.PERIODS, facts.DEADLINE, facts.DISPATCH_REFUSALS):
			self.assertNotIn(key, found)

	def test_a_declaration_collected_by_the_creditor_comes_before_the_sepa_one(self):
		for answer, collected in (
			({**ANSWER, "collected_by_creditor": True}, True),
			({**ANSWER, "collected_by_creditor": False, "collected_by_sepa_direct_debit": True}, False),
			({**ANSWER, "collected_by_sepa_direct_debit": True}, True),
		):
			with self.subTest(answer=answer):
				self.assertIs(
					facts.facts(CaseValues(PARTY, TODAY, case=case(answer)))[facts.DIRECT_DEBIT], collected
				)

	def test_a_case_without_a_preview_has_no_charges(self):
		found = facts.facts(CaseValues(PARTY, TODAY, case=case(ANSWER)))
		self.assertEqual(found[facts.NEXT_LEVEL], 1)
		self.assertNotIn(facts.REFUSAL, found)
		self.assertNotIn(facts.FLAT_SUM, found)

	def test_a_preview_without_deadline_and_notes_leaves_them_out(self):
		found = facts.facts(CaseValues(PARTY, TODAY, case=case(ANSWER), preview=Preview()))
		self.assertEqual((found[facts.FLAT_SUM], found[facts.PERIODS]), (Decimal(0), "[]"))
		for key in (facts.DEADLINE, facts.CHARGES_NOTE, facts.INTEREST_PROBLEM):
			self.assertNotIn(key, found)
