"""The presentation of a stored decision for a person: headline, document, proposed voucher, why, the checks in
groups, what happened, and the summary of a row of the list; built from the stored fields and what the packs
declare, and never failing for what a pack or a stored value does."""

import re
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core.decision import Decision, Subject
from automatisierungsbote.core.display import (
	DocumentView,
	Formatter,
	Found,
	Line,
	Money,
	ProposalView,
	Row,
	Sentence,
	Summary,
	Term,
	VoucherView,
	number_text,
)
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import Outcome
from automatisierungsbote.core.registry import (
	Action,
	Check,
	Comparer,
	Fact,
	FactProvider,
	FactType,
	Kind,
	Parameter,
	Registry,
	Trigger,
	build,
)
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.packs import accounting, delivery
from automatisierungsbote.packs.accounting.actions.fee import build_fee
from automatisierungsbote.packs.accounting.actions.invoice_payment import build_invoice_payment
from automatisierungsbote.packs.delivery import sending
from automatisierungsbote.records.decisions import (
	by_hand_preview,
	check_rows,
	confirmation_record,
	decision_fields,
)
from automatisierungsbote.records.presentation import (
	CORE_CHECKS,
	CORE_REASONS,
	SENT_REASONS,
	SENT_STATES,
	SHADOW_NOT_SENT,
	TEXTS,
	Circumstances,
	checks_read,
	comparison_basis,
	document_amount,
	named_rules,
	present,
	proposal_headline,
	proposal_remark,
	summarise,
)
from automatisierungsbote.tests.accounting_data import BANK_IBAN, CUSTOMER_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import PARAMETERS, SALES, SITE, context

APP = Path(__file__).resolve().parents[1]
FORMATTER = Formatter(number=number_text)
REGISTRY = build([accounting])
RULE = RuleRef("bank.fees", 2, "a" * 64)
FEE_PARAMETERS = PARAMETERS | {"codes": ("805",), "max_amount": Decimal(50)}
MODE_PROPOSAL = (Reason("mode_proposal"),)
FACTS = {
	"bank_transaction": "row-1",
	"bank_account": "giro",
	"booking_date": date(2027, 1, 11),
	"direction": "withdrawal",
	"amount": Decimal("7.50"),
	"currency": "EUR",
	"counterparty_name": "Example Bank",
	"counterparty_iban": BANK_IBAN,
	"description": "Account fee 12/2026",
	"bank_transaction_code": "805",
}


def stored(
	preview=None,
	*,
	outcome=Outcome.PROPOSAL,
	mode=Mode.PROPOSAL,
	reasons=MODE_PROPOSAL,
	checks=(),
	facts=FACTS,
	rules=(RULE,),
	subject=("Bank Transaction", "row-1"),
	**fields,
):
	"""The fields and check rows of a decision as the decision log stores them, changed by `fields`."""
	decision = Decision(
		subject=Subject(*subject),
		generation=1,
		outcome=outcome,
		mode=mode,
		execute=False,
		rules=rules,
		facts=facts,
		checks=tuple(checks),
		reasons=tuple(reasons),
		preview=preview,
	)
	values = decision_fields(decision) | {"name": "dec-1", "rule": "bank.fees-2" if len(rules) == 1 else None}
	return values | fields, check_rows(decision)


def fee_preview():
	fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
	return build_fee(context(fee, site=replace(SITE, unallocated=Decimal("7.50"))), FEE_PARAMETERS)


def fee_checks(preview):
	return tuple(check.evaluate(FACTS, preview) for check in REGISTRY.checks_for("bank.fee"))


def shown(fields_and_checks, registry=REGISTRY, **circumstances):
	fields, checks = fields_and_checks
	return present(fields, checks, registry, FORMATTER, Circumstances(**circumstances))


class FeeProposalTest(TestCase):
	def setUp(self):
		preview = fee_preview()
		self.view = shown(
			stored(preview, checks=fee_checks(preview)), action="bank.fee", rule_title="Bank fees"
		)

	def test_the_headline_says_what_the_document_is_and_what_is_proposed(self):
		self.assertEqual(
			self.view["headline"],
			[
				"Withdrawal of 7.50 EUR on 2027-01-11, Example Bank: Account fee 12/2026",
				"Proposed: bank fee, Bank charges against Giro account",
			],
		)
		self.assertEqual(self.view["status"], {"label": "Open Proposal", "color": "orange"})

	def test_the_document(self):
		document = self.view["document"]
		self.assertEqual(document["link"], {"doctype": "Bank Transaction", "name": "row-1"})
		self.assertEqual(
			[(item["label"], item["value"]["text"]) for item in document["rows"]][:3],
			[("Booking date", "2027-01-11"), ("Amount", "7.50 EUR (outgoing)"), ("Bank Account", "giro")],
		)
		self.assertEqual(document["rows"][2]["value"]["link"], {"doctype": "Bank Account", "name": "giro"})
		self.assertEqual(document["unknown"], "Not given in the document: Reference")

	def test_the_voucher_as_a_bookkeeper_writes_it(self):
		voucher = self.view["proposal"]["voucher"]
		self.assertEqual(voucher["title"], "Journal Entry, Bank Entry")
		self.assertEqual(
			[
				(
					line["account"]["text"],
					line["debit"]["text"],
					line["credit"]["text"],
					line["party"]["text"],
				)
				for line in voucher["lines"]
			],
			[("Bank charges", "7.50 EUR", "", ""), ("Giro account", "", "7.50 EUR", "")],
		)
		self.assertTrue(voucher["lines"][0]["debit"]["amount"])
		self.assertEqual(
			(voucher["totals"]["debit"]["text"], voucher["totals"]["credit"]["text"]),
			("7.50 EUR", "7.50 EUR"),
		)
		self.assertIn("Bank Transaction row-1, Automatisierungsbote", voucher["remark"])
		self.assertEqual(self.view["proposal"]["no_voucher"], "")

	def test_why_in_plain_sentences(self):
		self.assertEqual(
			self.view["proposal"]["why"],
			[
				"The bank transaction code names a bank fee.",
				"The counterparty is the account's own bank (by IBAN).",
			],
		)

	def test_the_checks_passed_collapse_into_one_line(self):
		checks = self.view["checks"]
		self.assertEqual((checks["failed"], checks["not_evaluated"]), ([], []))
		self.assertEqual(checks["passed_summary"], "13 checks passed")
		self.assertEqual(
			checks["passed"][0],
			{
				"name": "bank.account_currency",
				"title": "Currency of the bank account",
				"text": "The row is in EUR, the currency of its bank account.",
				"parts": [{"text": "The row is in EUR, the currency of its bank account.", "link": None}],
			},
		)

	def test_what_happened_and_the_rule(self):
		self.assertEqual(
			self.view["happened"],
			[
				{"text": "The rule runs in the mode Proposal, so a person confirms.", "link": None},
				{
					"text": "Rule:",
					"link": {
						"doctype": "Automation Rule",
						"name": "bank.fees-2",
						"label": "Bank fees, version 2",
					},
				},
			],
		)

	def test_the_parameters_the_action_takes(self):
		self.assertEqual(
			[item["name"] for item in self.view["parameters"]],
			["codes", "phrases", "other_phrases", "max_amount", "accept_unknown_counterparty", "remark"],
		)
		self.assertEqual(
			self.view["parameters"][3],
			{
				"name": "max_amount",
				"label": "Largest Amount",
				"text": "The most a row of this kind may be, in the currency of the row; without it no row is "
				"certain.",
			},
		)


class NoVoucherTest(TestCase):
	def test_checks_without_a_voucher_are_not_evaluated_not_failed(self):
		deposit = row(amount=Decimal("500.00"), text="Payment RE-2027-0001", counterparty_iban=CUSTOMER_IBAN)
		site = replace(SITE, unallocated=Decimal("500.00"))
		preview = build_invoice_payment(context(deposit, invoices=(SALES,), site=site), PARAMETERS)
		results = tuple(check.evaluate({}, preview) for check in REGISTRY.checks_for("bank.invoice_payment"))
		view = shown(
			stored(
				preview,
				checks=results,
				reasons=tuple(Reason("check_failed", item.check) for item in results if not item.passed),
			),
			action="bank.invoice_payment",
		)
		self.assertEqual(
			view["headline"][1],
			"No voucher is proposed, because the posting is not certain: "
			"Less than the outstanding amount: 500.00 EUR of 1,190.00 EUR.",
		)
		self.assertEqual(view["proposal"]["voucher"], None)
		self.assertEqual(view["proposal"]["no_voucher"], view["headline"][1])
		checks = view["checks"]
		self.assertEqual(
			[item["name"] for item in checks["failed"]],
			["bank.decision_certain"],
		)
		self.assertEqual(
			[item["name"] for item in checks["not_evaluated"]],
			["bank.counterparty_not_other_party", "bank.no_tax_line", "bank.voucher_balances"],
		)
		self.assertEqual(checks["not_evaluated"][0]["text"], "Not known: Voucher.")
		self.assertEqual(checks["passed_summary"], "11 checks passed")
		self.assertIn(
			{"text": "The check Posting certain did not pass, so a person decides.", "link": None},
			view["happened"],
		)

	def test_one_check_passed(self):
		view = shown(stored(checks=(CheckResult("bank.period_open", True, Reason("period_open")),)))
		self.assertEqual(view["checks"]["passed_summary"], "1 check passed")
		self.assertEqual(view["checks"]["passed"][0]["text"], "The posting period is open.")
		self.assertEqual(shown(stored())["checks"]["passed_summary"], "")


class OutcomeTest(TestCase):
	def test_no_rule_applies(self):
		view = shown(
			stored(None, outcome=Outcome.NONE, mode=Mode.OFF, reasons=(Reason("no_rule_matches"),), rules=())
		)
		self.assertEqual(view["headline"][1], "No released rule matches the document.")
		self.assertEqual(view["status"], {"label": "No rule applies", "color": "gray"})
		self.assertEqual(
			view["proposal"],
			{
				"title": "Proposed voucher",
				"voucher": None,
				"no_voucher": "",
				"why": [],
				"why_parts": [],
				"why_states": [],
			},
		)
		self.assertEqual(view["parameters"], [])
		self.assertEqual(view["happened"], [{"text": "No released rule matches the document.", "link": None}])

	def test_a_fallback_that_declined_says_why_nothing_was_found(self):
		reasons = (
			Reason("no_rule_matches"),
			Reason("fallback_declined", "bank.history.ext v1"),
			Reason("history_too_short", "count=1; needed=2"),
		)
		view = shown(stored(None, outcome=Outcome.NONE, mode=Mode.OFF, reasons=reasons, rules=()))
		self.assertEqual(view["status"], {"label": "No rule applies", "color": "gray"})
		texts = [item["text"] for item in view["happened"]]
		self.assertEqual(texts[0], "No released rule matches the document.")
		self.assertIn("bank.history.ext", texts[1])
		self.assertIn("found nothing to propose", texts[1])
		self.assertEqual(
			texts[2], "Only 1 earlier rows of this counterparty were booked; a proposal needs 2."
		)

	def test_a_question_that_could_not_be_put_names_the_class_of_the_error_and_for_a_permission_where_to_look(
		self,
	):
		def said(detail: str) -> str:
			reasons = (Reason("model_no_answer"), Reason("model_prompt_failed", detail))
			view = shown(stored(None, outcome=Outcome.NONE, reasons=reasons))
			return view["happened"][1]["text"]

		denied = said("follow_up: PermissionError")
		self.assertIn("PermissionError", denied)
		self.assertIn("acting user", denied)
		self.assertIn("User Permissions", denied)
		self.assertEqual(
			said("follow_up: RuntimeError"),
			"The follow-up question of the model step was not asked: preparing it failed (RuntimeError).",
		)
		for detail in ("follow_up", "render", "images"):
			with self.subTest(detail=detail):
				self.assertEqual(said(detail), CORE_REASONS["model_prompt_failed"])

	def test_a_candidate_names_the_facts_that_are_not_known(self):
		view = shown(
			stored(
				None,
				outcome=Outcome.CANDIDATE,
				reasons=(Reason("facts_unknown", "counterparty_iban, reference, made_up"),),
			)
		)
		self.assertEqual(
			view["headline"][1],
			"A rule could apply, but facts it reads are not known: Counterparty IBAN, Reference, made_up.",
		)
		self.assertEqual(view["status"], {"label": "Candidate", "color": "orange"})

	def test_the_status_of_a_decision(self):
		cases = (
			({"undone_at": datetime(2027, 1, 12, 9, 0), "executed": 1}, ("Undone", "gray")),
			({"executed": 1}, ("Executed", "green")),
			({"review": "Rejected"}, ("Rejected", "blue")),
		)
		for changes, expected in cases:
			with self.subTest(changes=changes):
				view = shown(stored(**changes))
				self.assertEqual((view["status"]["label"], view["status"]["color"]), expected)
		self.assertEqual(
			shown(stored(), superseded_by="dec-2")["status"], {"label": "Superseded", "color": "gray"}
		)
		self.assertEqual(
			shown(stored(outcome=Outcome.CERTAIN, mode=Mode.AUTOMATIC))["status"],
			{"label": "Certain, not executed", "color": "gray"},
		)
		self.assertEqual(
			shown(stored(outcome=Outcome.CANDIDATE, mode=Mode.SHADOW))["status"],
			{"label": "Shadow: not compared yet", "color": "gray"},
		)

	def test_any_decision_a_later_evaluation_supersedes_shows_as_superseded_unless_it_was_handled(self):
		for outcome, mode in (
			(Outcome.CANDIDATE, Mode.SHADOW),
			(Outcome.PROPOSAL, Mode.SHADOW),
			(Outcome.NONE, Mode.OFF),
			(Outcome.CANDIDATE, Mode.PROPOSAL),
		):
			with self.subTest(outcome=outcome, mode=mode):
				view = shown(stored(outcome=outcome, mode=mode), superseded_by="dec-2")
				self.assertEqual(view["status"], {"label": "Superseded", "color": "gray"})
		rejected = shown(stored(review="Rejected"), superseded_by="dec-2")
		self.assertEqual(rejected["status"], {"label": "Rejected", "color": "blue"})

	def test_a_shadow_decision_and_its_comparison(self):
		base = {"outcome": Outcome.CERTAIN, "mode": Mode.SHADOW, "reasons": (Reason("shadow"),)}
		agreed = shown(
			stored(
				fee_preview(),
				**base,
				shadow_agreement="Agreed",
				comparison_basis="voucher_agrees",
				compared_type="Journal Entry",
				compared_document="JV-1",
			)
		)
		self.assertEqual(agreed["status"], {"label": "Shadow: agrees", "color": "green"})
		self.assertIn(
			{
				"text": "Shadow: nothing was posted. A person posted the same voucher, so the decision agrees.",
				"link": None,
			},
			agreed["happened"],
		)
		self.assertIn(
			{
				"text": "The voucher a person posted:",
				"link": {"doctype": "Journal Entry", "name": "JV-1", "label": "Journal Entry JV-1"},
			},
			agreed["happened"],
		)
		disagreed = shown(
			stored(
				fee_preview(),
				**base,
				shadow_agreement="Disagreed",
				comparison_basis="other_accounts",
				compared_type="Journal Entry",
				compared_document="JV-2",
			)
		)
		self.assertEqual(disagreed["status"], {"label": "Shadow: disagrees", "color": "red"})
		self.assertIn(
			"Shadow: nothing was posted. A person posted another voucher, so the decision disagrees: "
			"Other accounts were posted.",
			[item["text"] for item in disagreed["happened"]],
		)
		pending = shown(
			stored(fee_preview(), **base, shadow_agreement="Unknown", comparison_basis="row_not_reconciled")
		)
		self.assertIn(
			"Shadow: nothing was posted, and it is not compared yet: The row is not reconciled yet.",
			[item["text"] for item in pending["happened"]],
		)
		fresh = shown(stored(fee_preview(), **base, shadow_agreement="Unknown"))
		self.assertIn(
			"Shadow: nothing was posted, and it is not compared yet.",
			[item["text"] for item in fresh["happened"]],
		)
		odd = shown(stored(fee_preview(), **base, shadow_agreement="Disagreed", comparison_basis="made_up"))
		self.assertIn(
			"Shadow: nothing was posted. A person posted another voucher, so the decision disagrees: made_up",
			[item["text"] for item in odd["happened"]],
		)

	def test_what_a_person_did(self):
		moment = datetime(2027, 1, 12, 9, 30)
		confirmed = shown(
			stored(
				fee_preview(),
				executed=1,
				review="Confirmed",
				reviewed_by="manager@example.com",
				reviewed_at=moment,
				result_type="Journal Entry",
				result_document="JV-7",
			),
			reviewed_by="Example Manager",
		)
		texts = [item["text"] for item in confirmed["happened"]]
		self.assertIn("Confirmed by Example Manager on 2027-01-12T09:30:00.", texts)
		self.assertIn(
			{
				"text": "Executed, and it created:",
				"link": {"doctype": "Journal Entry", "name": "JV-7", "label": None},
			},
			confirmed["happened"],
		)
		changed = shown(
			stored(
				fee_preview(),
				review="Changed",
				reviewed_by="manager@example.com",
				reviewed_at="2027-01-12 09:30:00",
				review_values='{"max_amount":{"$decimal":"80"},"codes":["805","806"]}',
			)
		)
		self.assertIn(
			"Changed by manager@example.com on 2027-01-12 09:30:00, with the own values "
			"max_amount: 80.00; codes: 805, 806.",
			[item["text"] for item in changed["happened"]],
		)
		rejected = shown(
			stored(
				fee_preview(),
				review="Rejected",
				reviewed_by="m@example.com",
				reviewed_at=moment,
				review_reason="Wrong <b>",
			)
		)
		self.assertIn(
			"Rejected by m@example.com on 2027-01-12T09:30:00: Wrong <b>",
			[i["text"] for i in rejected["happened"]],
		)
		undone = shown(
			stored(
				fee_preview(),
				executed=1,
				result_type="Journal Entry",
				result_document="JV-7",
				undone_by="m@example.com",
				undone_at=moment,
				undo_reason="Posted twice",
			),
			undone_by="Example Manager",
		)
		texts = [item["text"] for item in undone["happened"]]
		self.assertIn("Undone by Example Manager on 2027-01-12T09:30:00: Posted twice", texts)
		self.assertIn("Executed without a person, and it created:", texts)
		superseded = shown(stored(fee_preview()), superseded_by="dec-2")
		self.assertIn(
			{
				"text": "A later evaluation of the document supersedes this decision:",
				"link": {"doctype": "Automation Decision", "name": "dec-2", "label": None},
			},
			superseded["happened"],
		)

	def test_what_a_person_confirmed_despite_and_recorded_with_it(self):
		record = confirmation_record(
			[
				{
					"check": "bank.amount_cap",
					"code": "amount_above_cap",
					"detail": "amount=1200.00; cap=1000",
					"text": "Stored sentence",
				},
				{"check": "pack.gone", "code": "gone", "detail": "", "text": "A check no pack declares now."},
			],
			[
				{
					"check": "bank.counterparty_of_party",
					"doctype": "Bank Account",
					"name": "Party One - Bank One",
				}
			],
		)
		for review in ("Confirmed", "Changed"):
			with self.subTest(review=review):
				view = shown(
					stored(
						fee_preview(),
						executed=1,
						review=review,
						reviewed_by="manager@example.com",
						reviewed_at="2027-01-12 09:30:00",
						review_reason=record,
						result_type="Journal Entry",
						result_document="JV-7",
					)
				)
				texts = [item["text"] for item in view["happened"]]
				self.assertIn(
					"Confirmed despite the check Within the limit for automatic posting: The amount 1,200.00 EUR is "
					"above the limit for automatic posting, 1,000.00 EUR.",
					texts,
				)
				self.assertIn("Confirmed despite the check pack.gone: A check no pack declares now.", texts)
				self.assertIn(
					{
						"text": "Recorded with the confirmation:",
						"link": {"doctype": "Bank Account", "name": "Party One - Bank One", "label": None},
					},
					view["happened"],
				)

	def test_check_results_of_a_confirmation_as_a_person_reads_them(self):
		fields, _rows = stored(fee_preview())
		results = (
			CheckResult("bank.amount_cap", False, Reason("amount_above_cap", "amount=1200.00; cap=1000")),
			CheckResult("bank.period_open", False, Reason("check_error")),
			CheckResult("pack.gone", False, Reason("gone", "why")),
		)
		self.assertEqual(
			checks_read(fields, results, REGISTRY, FORMATTER),
			[
				{
					"name": "bank.amount_cap",
					"title": "Within the limit for automatic posting",
					"text": "The amount 1,200.00 EUR is above the limit for automatic posting, 1,000.00 EUR.",
				},
				{
					"name": "bank.period_open",
					"title": "Posting period open",
					"text": "The check could not be evaluated.",
				},
				{"name": "pack.gone", "title": "pack.gone", "text": "gone: why"},
			],
		)

	def test_a_rule_without_a_title_and_a_decision_on_several_rules(self):
		view = shown(stored(fee_preview()))
		self.assertEqual(view["happened"][-1]["link"]["label"], "bank.fees, version 2")
		several = shown(
			stored(
				None,
				rules=(RULE, RuleRef("bank.other", 1, "b" * 64)),
				reasons=(Reason("several_rules_match", "bank.fees v2, bank.other v1"),),
			)
		)
		self.assertEqual(
			several["headline"][1],
			"Several rules match: bank.fees v2, bank.other v1. A person decides which applies.",
		)
		self.assertNotIn("Rule:", [item["text"] for item in several["happened"]])


def note_pack() -> Registry:
	"""A pack without any description: its document and its proposal are shown in the generic way."""
	registry = Registry()
	registry.declare(Trigger("note.saved", "Note", "on_update", lambda document: True), pack="notes")
	registry.declare(
		FactProvider(
			"note.facts",
			("note.saved",),
			(
				Fact("note.title", FactType.TEXT, "Title"),
				Fact("note.public", FactType.BOOLEAN, "Public"),
				Fact("note.length", FactType.NUMBER, "Length"),
				Fact("note.day", FactType.DATE, "Day"),
			),
			lambda document: {},
		),
		pack="notes",
	)
	registry.declare(
		Action(
			"todo.create", lambda facts, parameters: {}, lambda preview: None, lambda reference, reason: None
		),
		pack="notes",
	)
	registry.declare(
		Check(
			"todo.described",
			lambda facts, preview: CheckResult("todo.described", True, Reason("described")),
			title="Described",
		),
		pack="notes",
	)
	return registry


class GenericTest(TestCase):
	def test_a_pack_without_descriptions_is_shown_by_its_facts_and_its_preview(self):
		facts = {"note.title": "Invoice RE-1001", "note.public": False, "note.length": 3, "answer": "fee"}
		preview = {"description": "Check <b>it</b>", "amount": Decimal("1.5"), "nested": {"a": [1, 2]}}
		view = shown(
			stored(
				preview,
				facts=facts,
				subject=("Note", "note-1"),
				checks=(
					CheckResult("todo.described", True, Reason("described", "with a detail")),
					CheckResult("engine.preview", False, Reason("preview_failed")),
					CheckResult("other.check", False, Reason("made_up", "x=1")),
					CheckResult("todo.empty", False, Reason("made_up")),
				),
			),
			registry=note_pack(),
			action="todo.create",
		)
		self.assertEqual(view["headline"], ["Note note-1", "Proposed: todo.create"])
		self.assertEqual(
			[(item["label"], item["value"]["text"]) for item in view["document"]["rows"]],
			[("Title", "Invoice RE-1001"), ("Public", "No"), ("Length", "3"), ("answer", "fee")],
		)
		self.assertEqual(view["document"]["unknown"], "Not given in the document: Day")
		voucher = view["proposal"]["voucher"]
		self.assertEqual(voucher["title"], "Proposed action")
		self.assertEqual(
			[(item["label"], item["value"]["text"]) for item in voucher["rows"]],
			[("amount", "1.50"), ("description", "Check <b>it</b>"), ("nested", "a: 1, 2")],
		)
		self.assertEqual(voucher["lines"], [])
		self.assertEqual(view["parameters"], [])
		checks = view["checks"]
		self.assertEqual(
			checks["passed"],
			[
				{
					"name": "todo.described",
					"title": "Described",
					"text": "described: with a detail",
					"parts": [{"text": "described: with a detail", "link": None}],
				}
			],
		)
		self.assertEqual(
			[{key: value for key, value in item.items() if key != "parts"} for item in checks["failed"]],
			[
				{
					"name": "engine.preview",
					"title": "Proposal of the action",
					"text": "The action built no usable proposal.",
				},
				{"name": "other.check", "title": "other.check", "text": "made_up: x=1"},
				{"name": "todo.empty", "title": "todo.empty", "text": "made_up"},
			],
		)

	def test_a_pack_that_fails_to_describe_is_shown_in_the_generic_way(self):
		def broken(value):
			raise RuntimeError("the pack failed")

		registry = Registry()
		registry.declare(
			Trigger("note.saved", "Note", "on_update", lambda document: True, describe=broken), pack="notes"
		)
		registry.declare(
			Action("todo.create", lambda f, p: {}, lambda p: None, lambda r, s: None, describe=broken),
			pack="notes",
		)
		registry.declare(
			Check("todo.described", lambda f, p: None, explain=broken, title="Described"), pack="notes"
		)
		registry.declare(
			Comparer("note.compared", "note.saved", lambda d, p: None, explain=broken), pack="notes"
		)
		view = shown(
			stored(
				{"x": 1},
				facts={"note.title": "T"},
				subject=("Note", "note-1"),
				checks=(CheckResult("todo.described", False, Reason("odd")),),
				mode=Mode.SHADOW,
				shadow_agreement="Disagreed",
				comparison_basis="odd",
			),
			registry=registry,
			action="todo.create",
		)
		self.assertEqual(view["headline"], ["Note note-1", "Would be posted: todo.create"])
		self.assertEqual(view["checks"]["failed"][0]["text"], "odd")
		self.assertIn("disagrees: odd", view["happened"][1]["text"])

	def test_a_pack_that_describes_with_something_else_is_shown_in_the_generic_way(self):
		registry = Registry()
		registry.declare(
			Trigger("note.saved", "Note", "on_update", lambda document: True, describe=lambda facts: "text"),
			pack="notes",
		)
		registry.declare(
			Action(
				"todo.create", lambda f, p: {}, lambda p: None, lambda r, s: None, describe=lambda p: "text"
			),
			pack="notes",
		)
		registry.declare(
			Check("todo.described", lambda f, p: None, explain=lambda c, d: "text"), pack="notes"
		)
		view = shown(
			stored(
				{"x": 1},
				facts={},
				subject=("Note", "note-1"),
				checks=(CheckResult("todo.described", True, Reason("ok")),),
			),
			registry=registry,
			action="todo.create",
		)
		self.assertEqual(view["headline"], ["Note note-1", "Proposed: todo.create"])
		self.assertEqual(view["checks"]["passed"][0]["text"], "ok")

	def test_an_unknown_action_a_document_type_without_a_trigger_and_stored_values_that_do_not_read(self):
		fields, checks = stored({"x": 1}, subject=("ToDo", "todo-1"), reasons=(Reason("made_up", "detail"),))
		fields |= {"facts": "not json", "reasons": '[{"code": 3}, "x", {"code": "certain"}]'}
		view = present(fields, checks, REGISTRY, FORMATTER, Circumstances(action="no.such.action"))
		self.assertEqual(view["headline"], ["ToDo todo-1", "Proposed: no.such.action"])
		self.assertEqual(view["document"]["rows"], [])
		self.assertEqual(
			view["happened"][0]["text"],
			"Every check passed, and the rule runs in the mode Automatic: executed without a person.",
		)
		fields["preview"] = '{"$decimal": "x"}'
		fields["reasons"] = "{}"
		view = present(fields, checks, REGISTRY, FORMATTER, Circumstances())
		self.assertEqual(view["headline"][1], "Nothing is proposed.")
		self.assertEqual(view["happened"][-1]["link"]["name"], "bank.fees-2")

	def test_the_action_comes_from_the_preview_when_the_site_names_none(self):
		view = shown(stored(fee_preview()))
		self.assertEqual(view["headline"][1], "Proposed: bank fee, Bank charges against Giro account")
		view = shown(stored({"action": 3}))
		self.assertEqual(view["headline"][1], "Proposed: …")


CANDIDATES = [
	{
		"rank": 1,
		"kind": "voucher",
		"reference": {"doctype": "Journal Entry", "name": "JV-9"},
		"reasons": ["The voucher names the row", "Amount equals the row"],
	},
	{"rank": 2, "kind": "bank.fee", "reference": None, "reasons": []},
]


def by_hand(shown_candidates=CANDIDATES, chosen=0, **fields):
	"""A decision a person took by hand: the voucher JV-9 posted for the row, with what the person was shown."""
	preview = by_hand_preview(
		{"doctype": "Journal Entry", "name": "JV-9"},
		{"candidates": shown_candidates, "chosen": chosen, "preview_digest": "e" * 64},
	)
	made = Decision.by_hand(Subject("Bank Transaction", "row-1"), 2, facts=FACTS, preview=preview)
	values = decision_fields(made) | {
		"name": "dec-3",
		"rule": None,
		"executed": 1,
		"result_type": "Journal Entry",
		"result_document": "JV-9",
		"reviewed_by": "clerk@example.com",
		"reviewed_at": datetime(2027, 1, 12, 9, 30),
	}
	return values | fields, check_rows(made)


class ByHandTest(TestCase):
	"""A decision a person took by hand reads as what the person did and was shown, never as an execution of the app."""

	def test_the_status_and_the_headline_say_it_was_done_by_hand(self):
		view = shown(by_hand(), reviewed_by="Example Clerk")
		self.assertEqual(view["status"], {"label": "Done by Hand", "color": "blue"})
		self.assertEqual(
			view["headline"],
			[
				"Withdrawal of 7.50 EUR on 2027-01-11, Example Bank: Account fee 12/2026",
				"Done by hand: Journal Entry JV-9",
			],
		)
		self.assertEqual(view["parameters"], [])
		self.assertEqual(view["checks"]["passed"] + view["checks"]["failed"], [])

	def test_what_the_person_was_shown_with_the_chosen_candidate(self):
		proposal = shown(by_hand())["proposal"]
		self.assertEqual(
			(proposal["title"], proposal["voucher"], proposal["no_voucher"]),
			("What the person was shown", None, ""),
		)
		self.assertEqual(
			proposal["why"],
			[
				"Chosen, rank 1: Journal Entry JV-9. The voucher names the row; Amount equals the row",
				"Rank 2: bank.fee. No reasons were shown.",
				"Digest of the preview the person saw: " + "e" * 64,
			],
		)
		self.assertIn(
			{"text": "JV-9", "link": {"doctype": "Journal Entry", "name": "JV-9"}}, proposal["why_parts"][0]
		)
		self.assertEqual(
			shown(by_hand(chosen=None))["proposal"]["why"][-2:],
			["The person chose none of the candidates.", "Digest of the preview the person saw: " + "e" * 64],
		)
		self.assertEqual(
			shown(by_hand([], None))["proposal"]["why"],
			["No candidate was shown.", "Digest of the preview the person saw: " + "e" * 64],
		)

	def test_what_happened_names_the_person_and_the_voucher(self):
		happened = shown(by_hand(), reviewed_by="Example Clerk")["happened"]
		self.assertEqual(
			happened,
			[
				{
					"text": "Done by hand: a person posted or assigned the voucher outside the rules.",
					"link": None,
				},
				{
					"text": "Recorded by Example Clerk on 2027-01-12T09:30:00, with the voucher:",
					"link": {"doctype": "Journal Entry", "name": "JV-9", "label": None},
				},
			],
		)
		without_name = shown(by_hand())["happened"][1]["text"]
		self.assertEqual(
			without_name, "Recorded by clerk@example.com on 2027-01-12T09:30:00, with the voucher:"
		)

	def test_several_chosen_candidates_are_each_marked(self):
		why = shown(by_hand(chosen=[1, 0]))["proposal"]["why"]
		self.assertEqual(
			why[:2],
			[
				"Chosen, rank 1: Journal Entry JV-9. The voucher names the row; Amount equals the row",
				"Chosen, rank 2: bank.fee. No reasons were shown.",
			],
		)
		self.assertNotIn("The person chose none of the candidates.", why)

	def test_a_shown_value_that_does_not_read_shows_what_is_known(self):
		fields, checks = by_hand()
		broken = shown(
			(fields | {"preview": '{"result": 1, "shown": {"candidates": [1, {"rank": "x"}]}}'}, checks)
		)
		self.assertEqual(broken["headline"][1], "Done by hand.")
		self.assertEqual(broken["proposal"]["why"], ["No candidate was shown."])
		unnamed = shown((fields | {"preview": '{"result": {"doctype": "Journal Entry"}}'}, checks))
		self.assertEqual(unnamed["headline"][1], "Done by hand.")

	def test_a_proposal_a_person_did_by_hand_says_so(self):
		view = shown(stored(fee_preview()), superseded_by="dec-3", superseded_by_hand=True)
		self.assertEqual(view["status"], {"label": "Done by Hand", "color": "gray"})
		self.assertIn(
			{
				"text": "A person did this by hand; the decision that records it:",
				"link": {"doctype": "Automation Decision", "name": "dec-3", "label": None},
			},
			view["happened"],
		)
		self.assertNotIn(
			"A later evaluation of the document supersedes this decision:",
			[item["text"] for item in view["happened"]],
		)

	def test_a_later_decision_the_reader_may_not_read_supersedes_without_being_named(self):
		fields, checks = stored(fee_preview())
		view = shown((fields, checks), superseded=True)
		self.assertEqual(view["status"], {"label": "Superseded", "color": "gray"})
		self.assertIn(
			{"text": "A later evaluation of the document supersedes this decision.", "link": None},
			view["happened"],
		)
		self.assertEqual(
			[
				item
				for item in view["happened"]
				if (item["link"] or {}).get("doctype") == "Automation Decision"
			],
			[],
		)
		self.assertEqual(
			summarise(fields, REGISTRY, FORMATTER, None, Circumstances(superseded=True))["status"],
			{"label": "Superseded", "color": "gray"},
		)
		rejected = shown(stored(fee_preview(), review="Rejected"), superseded=True)
		self.assertEqual(rejected["status"], {"label": "Rejected", "color": "blue"})

	def test_the_summary_of_a_decision_by_hand(self):
		fields, _checks = by_hand()
		self.assertEqual(summarise(fields, REGISTRY, FORMATTER, None)["status"]["label"], "Done by Hand")

	def test_a_decision_by_hand_whose_voucher_was_undone_says_so_and_who_undid_it(self):
		undone = by_hand(
			undone_by="clerk@example.com",
			undone_at=datetime(2027, 1, 14, 16, 5),
			undo_reason="Wrong account",
		)
		view = shown(undone, reviewed_by="Example Clerk", undone_by="Example Clerk")
		self.assertEqual(view["status"], {"label": "Done by Hand, Undone", "color": "gray"})
		self.assertEqual(view["headline"][1], "Done by hand and undone: Journal Entry JV-9")
		self.assertEqual(
			[item["text"] for item in view["happened"]][1:],
			[
				"Recorded by Example Clerk on 2027-01-12T09:30:00, with the voucher:",
				"Undone by Example Clerk on 2027-01-14T16:05:00: Wrong account",
			],
		)
		self.assertEqual(view["proposal"]["title"], "What the person was shown")
		self.assertEqual(
			summarise(undone[0], REGISTRY, FORMATTER, None)["status"],
			{"label": "Done by Hand, Undone", "color": "gray"},
		)


class SummaryTest(TestCase):
	def test_the_summary_of_a_row_of_the_list(self):
		fields, _checks = stored(fee_preview())
		self.assertEqual(
			summarise(fields, REGISTRY, FORMATTER, "Bank fees"),
			{
				"name": "dec-1",
				"date": "2027-01-11",
				"amount": "-7.50 EUR",
				"party": "Example Bank",
				"text": "Account fee 12/2026",
				"rule": "Bank fees",
				"line": "2027-01-11 · -7.50 EUR · Example Bank · Account fee 12/2026",
				"status": {"label": "Open Proposal", "color": "orange"},
			},
		)

	def test_a_summary_without_a_description_of_the_pack(self):
		fields, _checks = stored(None, facts={"note.title": "T"}, subject=("Note", "note-1"))
		summary = summarise(fields, note_pack(), FORMATTER, None)
		self.assertEqual(
			(summary["text"], summary["rule"], summary["line"]), ("note-1", "bank.fees", "note-1")
		)
		fields["rule_key"] = None
		self.assertEqual(summarise(fields, note_pack(), FORMATTER, None)["rule"], "")


SOURCES = [
	path
	for path in APP.rglob("*.py")
	if "tests" not in path.parts and "packs" not in path.parts and path.name != "gate.py"
]
"""The modules whose reasons a decision can hold: the packs have their own sentences, and the reasons of the
hit-rate gate are shown on the rule, never on a decision."""


def emitted_codes() -> set[str]:
	"""Every reason code the core and the app's own modules can give: `Reason("code"` in their sources, and the
	failures of the model adapter."""
	codes = set()
	for path in SOURCES:
		source = path.read_text(encoding="utf-8")
		codes |= set(re.findall(r'Reason\(\s*"([a-z_]+)"', source))
		codes |= set(re.findall(r'_Unavailable\(\s*"([a-z_]+)"', source))
		codes |= set(re.findall(r'failure(?:, \w+)? = "([a-z_]+)"', source))
	return codes


class CoreReasonsTest(TestCase):
	def test_every_reason_code_of_the_core_and_the_app_has_a_sentence(self):
		codes = emitted_codes()
		self.assertIn("mode_proposal", codes)
		self.assertIn("model_timeout", codes)
		self.assertIn("model_answer_truncated", codes)
		self.assertIn("flow_missing", codes)
		self.assertIn("sweep_result_changed", codes)
		self.assertEqual(sorted(codes - CORE_REASONS.keys()), [])

	def test_every_check_of_the_core_has_a_title(self):
		self.assertEqual(sorted(CORE_CHECKS), ["engine.preview"])

	def test_every_text_is_listed_for_the_translation(self):
		for text in (*CORE_REASONS.values(), *CORE_CHECKS.values()):
			with self.subTest(text=text):
				self.assertIn(text, TEXTS)

	def test_a_decision_the_sweep_recorded_says_why_it_exists(self):
		view = shown(stored(reasons=(Reason("mode_proposal"), Reason("sweep_result_changed"))))
		self.assertIn(
			"Evaluated again by the sweep because the result changed.",
			[item["text"] for item in view["happened"]],
		)

	def test_the_sentence_of_each_core_reason_renders(self):
		for code in CORE_REASONS:
			with self.subTest(code=code):
				fields, checks = stored(None, reasons=(Reason(code, "detail"),))
				view = present(fields, checks, REGISTRY, FORMATTER, Circumstances())
				self.assertNotIn("{", view["happened"][0]["text"])
				self.assertIsInstance(view["happened"][0]["text"], str)

	def test_the_views_are_given_as_they_are_typed(self):
		self.assertIsInstance(REGISTRY.trigger(accounting.TRIGGER).describe(FACTS), DocumentView)
		self.assertIsInstance(REGISTRY.action("bank.fee").describe(fee_preview()), ProposalView)
		self.assertIsInstance(Parameter("a", "text", "A"), Parameter)
		self.assertIsInstance(Sentence("x"), Sentence)


class EdgeTest(TestCase):
	def test_several_failed_checks_are_named_in_one_sentence_and_an_unknown_reason_keeps_its_detail(self):
		view = shown(
			stored(
				None,
				reasons=(
					Reason("check_failed", "bank.period_open"),
					Reason("check_failed", "bank.stop_list"),
					Reason("made_up", "with a detail"),
				),
			)
		)
		self.assertEqual(
			[item["text"] for item in view["happened"][:2]],
			[
				"The checks Posting period open, Counterparty not on the stop list did not pass, so a person "
				"decides.",
				"made_up: with a detail",
			],
		)

	def test_a_shadow_decision_of_a_trigger_without_a_comparer_shows_the_code_of_its_basis(self):
		view = shown(
			stored(
				None,
				facts={},
				subject=("Note", "note-1"),
				mode=Mode.SHADOW,
				shadow_agreement="Unknown",
				comparison_basis="nothing_yet",
			),
			registry=note_pack(),
		)
		self.assertIn(
			"Shadow: nothing was posted, and it is not compared yet: nothing_yet",
			[item["text"] for item in view["happened"]],
		)


class ReportHelpersTest(TestCase):
	"""What the reports read of a decision: the amount of its document, what it proposed, and the basis of its shadow
	comparison, each in the words of the presentation."""

	def test_the_amount_of_the_document_is_the_signed_amount_of_the_summary(self):
		fields, _checks = stored(fee_preview())
		self.assertEqual(document_amount(fields, REGISTRY), Money(Decimal("-7.50"), "EUR"))
		deposit = stored(fee_preview(), facts=FACTS | {"direction": "deposit"})[0]
		self.assertEqual(document_amount(deposit, REGISTRY), Money(Decimal("7.50"), "EUR"))

	def test_a_document_without_an_amount_has_none(self):
		fields, _checks = stored(None, facts={"note.title": "T"}, subject=("Note", "note-1"))
		self.assertIsNone(document_amount(fields, note_pack()))
		self.assertIsNone(document_amount(stored(None, facts={})[0], REGISTRY))

	def test_an_amount_without_a_currency_and_one_that_is_not_finite(self):
		def described(amount):
			registry = Registry()
			registry.declare(
				Trigger(
					"note.saved",
					"Note",
					"on_update",
					lambda document: True,
					describe=lambda facts: DocumentView(Sentence("A note"), summary=Summary(amount=amount)),
				),
				pack="test",
			)
			return document_amount(stored(None, facts={}, subject=("Note", "note-1"))[0], registry)

		self.assertEqual(described(Decimal("2.5")), Money(Decimal("2.5")))
		self.assertIsNone(described(Decimal("NaN")))
		self.assertIsNone(described(Money(Decimal("Infinity"), "EUR")))
		self.assertIsNone(described("12"))

	def test_what_was_proposed_in_one_sentence(self):
		fields, _checks = stored(fee_preview())
		self.assertEqual(
			proposal_headline(fields, REGISTRY, FORMATTER),
			"Proposed: bank fee, Bank charges against Giro account",
		)
		self.assertEqual(proposal_headline(stored(None)[0], REGISTRY, FORMATTER), "")
		generic = stored({"description": "x"}, facts={}, subject=("Note", "note-1"))[0]
		self.assertEqual(
			proposal_headline(generic, note_pack(), FORMATTER, "todo.create"), "Proposed: todo.create"
		)
		self.assertEqual(proposal_headline(generic, note_pack(), FORMATTER), "Proposed: …")

	def test_the_basis_of_the_comparison_in_the_sentence_of_the_comparer_or_by_its_code(self):
		fields, _checks = stored(
			fee_preview(), mode=Mode.SHADOW, shadow_agreement="Disagreed", comparison_basis="other_accounts"
		)
		self.assertEqual(comparison_basis(fields, REGISTRY, FORMATTER), "Other accounts were posted.")
		odd = stored(None, facts={}, subject=("Note", "note-1"), comparison_basis="nothing_yet")[0]
		self.assertEqual(comparison_basis(odd, note_pack(), FORMATTER), "nothing_yet")
		self.assertEqual(comparison_basis(stored(None)[0], REGISTRY, FORMATTER), "")


POSTED = {"result_type": "Journal Entry", "result_document": "JV-7"}
NO_RULE_TEXT = "The rule runs in the mode Proposal, so a person confirms."


class StateTest(TestCase):
	"""Whether the voucher was proposed, posted, posted and taken back, posted with own values, or would be posted."""

	def view(self, **changes):
		return shown(stored(fee_preview(), **changes), action="bank.fee")

	def test_an_open_proposal_proposes(self):
		view = self.view()
		self.assertEqual(view["headline"][1], "Proposed: bank fee, Bank charges against Giro account")
		self.assertEqual(view["proposal"]["title"], "Proposed voucher")
		self.assertIsNone(view["proposal"]["voucher"]["link"])

	def test_an_executed_decision_says_what_was_posted_and_links_the_voucher(self):
		view = self.view(executed=1, review="Confirmed", **POSTED)
		self.assertEqual(view["headline"][1], "Posted: bank fee, Bank charges against Giro account")
		self.assertEqual(view["proposal"]["title"], "Posted voucher")
		self.assertEqual(
			view["proposal"]["voucher"]["link"],
			{"doctype": "Journal Entry", "name": "JV-7", "label": "Journal Entry JV-7"},
		)

	def test_an_undone_decision_says_it_was_posted_and_taken_back(self):
		view = self.view(executed=1, undone_at=datetime(2027, 1, 12, 9, 0), **POSTED)
		self.assertEqual(
			view["headline"][1], "Posted and taken back: bank fee, Bank charges against Giro account"
		)
		self.assertEqual(view["proposal"]["title"], "Posted voucher, taken back")
		self.assertEqual(view["proposal"]["voucher"]["link"]["name"], "JV-7")

	def test_a_decision_executed_with_own_values_says_what_was_proposed(self):
		view = self.view(executed=1, review="Changed", **POSTED)
		self.assertEqual(
			view["headline"][1],
			"Posted with own values in place of the proposal: bank fee, Bank charges against Giro account",
		)
		self.assertEqual(view["proposal"]["title"], "Proposed voucher")
		self.assertIsNone(view["proposal"]["voucher"]["link"])

	def test_a_shadow_decision_says_what_would_be_posted(self):
		view = shown(stored(fee_preview(), mode=Mode.SHADOW, outcome=Outcome.CERTAIN), action="bank.fee")
		self.assertEqual(view["headline"][1], "Would be posted: bank fee, Bank charges against Giro account")
		self.assertEqual(view["proposal"]["title"], "Voucher that would be posted")

	def test_without_a_voucher_the_headline_stays_and_a_generic_action_says_its_state(self):
		self.assertEqual(shown(stored(None, executed=1))["headline"][1], NO_RULE_TEXT)
		self.assertEqual(shown(stored(None))["proposal"]["title"], "Proposed voucher")
		generic = shown(stored({"action": "todo.create", "x": 1}, executed=1, **POSTED), note_pack())
		self.assertEqual(generic["headline"][1], "Posted: todo.create")
		bare = shown(stored({"x": 1}, executed=1, **POSTED), note_pack())
		self.assertEqual(bare["headline"][1], "Proposed: …")


SENDING = build([delivery])
SENT = {"result_type": "File", "result_document": "0a1b2c3d4e"}


class SendingTest(TestCase):
	"""An action that posts nothing but sends a file is read in the words of sending: sent, would be sent, nothing was
	sent; and a failed send may have arrived all the same."""

	def view(self, **changes):
		preview = sending.build(
			{"statement_file": "0a1b2c3d4e"},
			{"target": "f9e8d7c6b5", "file_fact": "statement_file", "rule": {"key": "bank.statements"}},
		)
		return shown(stored(preview, subject=("File", "0a1b2c3d4e"), **changes), SENDING)

	def test_an_open_proposal_proposes_the_delivery(self):
		view = self.view()
		self.assertEqual(view["headline"][1], "Proposed: the file 0a1b2c3d4e to f9e8d7c6b5")
		self.assertEqual(view["proposal"]["title"], "Proposed delivery")

	def test_an_executed_decision_says_what_was_sent(self):
		view = self.view(executed=1, review="Confirmed", **SENT)
		self.assertEqual(view["headline"][1], "Sent: the file 0a1b2c3d4e to f9e8d7c6b5")
		self.assertEqual(view["proposal"]["title"], "Delivery sent")
		changed = self.view(executed=1, review="Changed", **SENT)
		self.assertEqual(
			changed["headline"][1],
			"Sent with own values in place of the proposal: the file 0a1b2c3d4e to f9e8d7c6b5",
		)

	def test_a_shadow_decision_says_what_would_be_sent_and_that_nothing_was(self):
		view = self.view(mode=Mode.SHADOW, outcome=Outcome.CERTAIN, reasons=(Reason("shadow"),))
		self.assertEqual(view["headline"][1], "Would be sent: the file 0a1b2c3d4e to f9e8d7c6b5")
		self.assertEqual(view["proposal"]["title"], "Delivery that would be sent")
		happened = [item["text"] for item in view["happened"]]
		self.assertIn("The rule runs in the mode Shadow: nothing is sent, and nothing is compared.", happened)
		self.assertIn("Shadow: nothing was sent.", happened)

	def test_a_failed_send_may_have_arrived(self):
		view = self.view(reasons=(Reason("execution_failed", "SendFailed: busy"),))
		self.assertIn(
			"Sending failed, so a person decides; the file may have arrived at the target (SendFailed: busy).",
			[item["text"] for item in view["happened"]],
		)

	def test_an_undone_decision_and_every_text_of_sending_is_listed(self):
		view = self.view(executed=1, undone_at=datetime(2027, 1, 12, 9, 0), **SENT)
		self.assertEqual(view["proposal"]["title"], "Delivery sent, decision taken back")
		for text in (
			*(item for pair in SENT_STATES.values() for item in pair),
			*SENT_REASONS.values(),
			SHADOW_NOT_SENT,
		):
			with self.subTest(text=text):
				self.assertIn(text, TEXTS)
		self.assertEqual(set(SENT_REASONS), {"shadow", "execution_failed"})


PERSON_VOUCHER = VoucherView(
	Term("Journal Entry"),
	lines=(
		Line("Office costs", Money(Decimal("7.50"), "EUR"), None),
		Line("Giro account", None, Money(Decimal("7.50"), "EUR")),
	),
	totals=(Money(Decimal("7.50"), "EUR"), Money(Decimal("7.50"), "EUR")),
)
DISAGREED = {
	"outcome": Outcome.CERTAIN,
	"mode": Mode.SHADOW,
	"reasons": (Reason("shadow"),),
	"shadow_agreement": "Disagreed",
	"comparison_basis": "other_accounts",
	"compared_type": "Journal Entry",
	"compared_document": "JV-2",
}


class ComparisonTest(TestCase):
	"""The voucher a person posted next to the proposed one, with the lines that differ named in words."""

	def test_the_two_vouchers_side_by_side_with_the_lines_that_differ(self):
		view = shown(stored(fee_preview(), **DISAGREED), action="bank.fee", compared=PERSON_VOUCHER)
		comparison = view["comparison"]
		self.assertEqual(comparison["difference"], "Other accounts were posted.")
		self.assertEqual(
			(comparison["proposed"]["title"], comparison["posted"]["title"]),
			("Journal Entry, Bank Entry", "Journal Entry"),
		)
		self.assertEqual(
			(comparison["proposed_title"], comparison["posted_title"], comparison["mark_label"]),
			("Voucher that would be posted", "The voucher a person posted", "Comparison"),
		)
		self.assertEqual(
			comparison["posted"]["link"],
			{"doctype": "Journal Entry", "name": "JV-2", "label": "Journal Entry JV-2"},
		)
		self.assertEqual(
			[(line["account"]["text"], line["mark"]) for line in comparison["proposed"]["lines"]],
			[("Bank charges", "Differs: not in the voucher a person posted"), ("Giro account", "")],
		)
		self.assertEqual(
			[(line["account"]["text"], line["mark"]) for line in comparison["posted"]["lines"]],
			[("Office costs", "Differs: not in the proposal"), ("Giro account", "")],
		)

	def test_rows_that_differ_are_named(self):
		person = VoucherView(
			Term("Payment Entry"), rows=(Row("Posting date", date(2027, 1, 12)), Row("Reference", "row-1"))
		)
		comparison = shown(stored(fee_preview(), **DISAGREED), compared=person)["comparison"]
		self.assertEqual(
			[(row["label"], row["mark"]) for row in comparison["posted"]["rows"]],
			[("Posting date", "Differs"), ("Reference", "")],
		)
		self.assertEqual(
			[(row["label"], row["mark"]) for row in comparison["proposed"]["rows"]],
			[("Posting date", "Differs"), ("Reference", "")],
		)

	def test_without_a_proposed_voucher_only_the_person_s_is_shown(self):
		fields = DISAGREED | {"comparison_basis": "no_voucher_proposed"}
		comparison = shown(stored({"action": "bank.fee", "reasons": []}, **fields), compared=PERSON_VOUCHER)[
			"comparison"
		]
		self.assertIsNone(comparison["proposed"])
		self.assertEqual([line["mark"] for line in comparison["posted"]["lines"]], ["", ""])

	def test_no_comparison_without_the_person_s_voucher_or_when_they_agree(self):
		self.assertIsNone(shown(stored(fee_preview(), **DISAGREED))["comparison"])
		agreed = DISAGREED | {"shadow_agreement": "Agreed", "comparison_basis": "voucher_agrees"}
		self.assertIsNone(shown(stored(fee_preview(), **agreed), compared=PERSON_VOUCHER)["comparison"])

	def test_the_disagreement_names_the_person_s_voucher_by_a_labelled_link(self):
		view = shown(stored(fee_preview(), **DISAGREED))
		self.assertIn(
			{
				"text": "The voucher a person posted:",
				"link": {"doctype": "Journal Entry", "name": "JV-2", "label": "Journal Entry JV-2"},
			},
			view["happened"],
		)


def finder(reference):
	if reference.value == "Example Customer":
		return Found("Customer", "10004", "10004", "Example Customer GmbH")
	return None


class PartsTest(TestCase):
	def test_a_reason_links_the_documents_it_names(self):
		deposit = row(amount=Decimal("500.00"), text="Payment RE-2027-0001", counterparty_iban=CUSTOMER_IBAN)
		preview = build_invoice_payment(context(deposit, invoices=(SALES,)), PARAMETERS)
		fields, checks = stored(preview)
		formatter = Formatter(number=number_text, find=finder)
		view = present(fields, checks, REGISTRY, formatter, Circumstances(action="bank.invoice_payment"))
		self.assertEqual(len(view["proposal"]["why_parts"]), len(view["proposal"]["why"]))
		owner = next(parts for parts in view["proposal"]["why_parts"] if any(part["link"] for part in parts))
		self.assertIn(
			{"text": "Example Customer GmbH (10004)", "link": {"doctype": "Customer", "name": "10004"}}, owner
		)
		self.assertIn(
			"The counterparty's IBAN belongs to Example Customer GmbH (10004).", view["proposal"]["why"]
		)


class RuleNamesTest(TestCase):
	"""A sentence a person reads names a rule by its title and version, never by its key; a rule whose title the site
	does not know keeps its key."""

	def test_the_reasons_name_rules_by_title_and_version(self):
		titles = {("bank.fees", 2): "Bank fees", ("bank.other", 1): "Other fees"}
		several = shown(
			stored(
				None,
				rules=(RULE, RuleRef("bank.other", 1, "b" * 64)),
				reasons=(Reason("several_rules_match", "bank.fees v2, bank.other v1"),),
			),
			rule_titles=titles,
		)
		self.assertEqual(
			several["headline"][1],
			"Several rules match: Bank fees, version 2, Other fees, version 1. A person decides which applies.",
		)
		yields = shown(
			stored(None, reasons=(Reason("model_step_yields", "bank.row_kind v1"),)),
			rule_titles={("bank.row_kind", 1): "Kind of the row"},
		)
		self.assertIn(
			"The rule Kind of the row, version 1 asks a model and yields to a rule that does not.",
			[item["text"] for item in yields["happened"]],
		)
		unknown = shown(stored(None, reasons=(Reason("rule_not_evaluated", "bank.gone v3: amount"),)))
		self.assertIn("bank.gone v3", unknown["headline"][1])

	def test_the_rules_a_decision_names_in_its_reasons(self):
		fields, _checks = stored(
			None,
			reasons=(
				Reason("several_rules_match", "bank.fees v2, bank.other v1"),
				Reason("rule_not_evaluated", "bank.gone v3: amount, currency"),
				Reason("mode_proposal"),
			),
		)
		self.assertEqual(named_rules(fields), {("bank.fees", 2), ("bank.other", 1), ("bank.gone", 3)})
		self.assertEqual(named_rules({"reasons": "no json"}), set())


class ReasonStatesTest(TestCase):
	def test_each_reason_of_the_proposal_says_whether_it_speaks_for_or_against_it(self):
		view = shown(stored(fee_preview()), action="bank.fee")
		self.assertEqual(len(view["proposal"]["why_states"]), len(view["proposal"]["why"]))
		self.assertLessEqual(set(view["proposal"]["why_states"]), {"passed", "failed", "info"})
		self.assertEqual(
			shown(by_hand())["proposal"]["why_states"], ["info"] * len(shown(by_hand())["proposal"]["why"])
		)


class SettledTest(TestCase):
	"""A proposal or candidate whose document no longer waits for a person, such as a bank row reconciled by other
	means, reads as no longer open, in the form and in the list."""

	def test_a_settled_proposal_is_no_longer_open(self):
		fields, checks = stored(fee_preview())
		self.assertEqual(shown((fields, checks))["status"]["label"], "Open Proposal")
		self.assertEqual(
			shown((fields, checks), settled=True)["status"], {"label": "No longer open", "color": "gray"}
		)
		self.assertEqual(
			summarise(fields, REGISTRY, FORMATTER, "Bank fees", Circumstances(settled=True))["status"][
				"label"
			],
			"No longer open",
		)
		superseded = Circumstances(superseded_by="AD-2", superseded_by_hand=True)
		self.assertEqual(
			summarise(fields, REGISTRY, FORMATTER, None, superseded)["status"]["label"], "Done by Hand"
		)


class ProposalRemarkTest(TestCase):
	def test_the_remark_of_the_voucher_a_proposal_would_post(self):
		fields, _checks = stored(fee_preview())
		remark = proposal_remark(fields, REGISTRY, FORMATTER, "bank.fee")
		self.assertTrue(remark)
		self.assertEqual(remark, fee_preview()["voucher"]["user_remark"])
		self.assertIsNone(proposal_remark(stored(None)[0], REGISTRY, FORMATTER))


class EveryProposalReadsTest(TestCase):
	"""Every open proposal reads, whatever became of its rule, its action or its stored values since: what a pack or a
	stored value cannot give is left out or shown in the generic way, and nothing of it raises."""

	def test_a_key_of_a_preview_that_is_no_label_is_left_out(self):
		fields, checks = stored(None, rules=(RULE,))
		fields = fields | {"preview": '{"": "empty", " ": "blank", "account": "4970"}'}
		view = present(fields, checks, note_pack(), FORMATTER, Circumstances(action="todo.create"))
		self.assertEqual(
			[(row["label"], row["value"]["text"]) for row in view["proposal"]["voucher"]["rows"]],
			[("account", "4970")],
		)

	def test_a_fact_whose_key_is_no_label_is_left_out_of_the_document(self):
		fields, checks = stored(None, subject=("Note", "note-1"))
		fields = fields | {"facts": '{"": "empty", "note.title": "Invoice RE-1001"}'}
		view = present(fields, checks, note_pack(), FORMATTER, Circumstances())
		self.assertEqual(
			[(row["label"], row["value"]["text"]) for row in view["document"]["rows"]],
			[("Title", "Invoice RE-1001")],
		)

	def test_an_action_registered_without_a_declaration_leaves_the_reasons_of_the_others(self):
		registry = build([accounting])
		registry.register(Kind.ACTION, "plain_action", lambda *values: None, pack="plain")
		reasons = (
			Reason("fallback_declined", "bank.history.ext v1"),
			Reason("history_too_short", "count=1; needed=2"),
			Reason("pack_reason", "detail"),
		)
		view = shown(stored(None, outcome=Outcome.NONE, mode=Mode.OFF, reasons=reasons, rules=()), registry)
		texts = [item["text"] for item in view["happened"]]
		self.assertIn("Only 1 earlier rows of this counterparty were booked; a proposal needs 2.", texts)
		self.assertIn("pack_reason: detail", texts)

	def test_a_proposal_of_an_older_or_retired_version_reads_as_its_version(self):
		preview = fee_preview()
		view = shown(
			stored(preview, checks=fee_checks(preview), rule="bank.fees-v1", rule_version=1),
			action="bank.fee",
			rule_title="Bank fees",
		)
		self.assertEqual(view["status"], {"label": "Open Proposal", "color": "orange"})
		self.assertEqual(view["happened"][-1]["link"]["label"], "Bank fees, version 1")
		self.assertIsNotNone(view["proposal"]["voucher"])

	def test_a_proposal_whose_action_is_no_longer_registered_reads_in_the_generic_way(self):
		preview = fee_preview()
		view = shown(stored(preview, checks=fee_checks(preview)), action="bank.gone")
		self.assertEqual(view["headline"][1], "Proposed: bank.gone")
		self.assertEqual(view["proposal"]["voucher"]["title"], "Proposed action")
		self.assertEqual(view["parameters"], [])

	def test_a_proposal_whose_preview_or_facts_do_not_read(self):
		preview = fee_preview()
		fields, checks = stored(preview, checks=fee_checks(preview))
		for broken in ({"preview": "{no json"}, {"facts": "[1, 2"}, {"reasons": "{"}, {"preview": "[1]"}):
			with self.subTest(broken=broken):
				view = present(fields | broken, checks, REGISTRY, FORMATTER, Circumstances(action="bank.fee"))
				self.assertEqual(len(view["headline"]), 2)

	def test_a_proposal_whose_fallback_yielded_names_the_fallback(self):
		preview = fee_preview()
		view = shown(
			stored(
				preview,
				checks=fee_checks(preview),
				reasons=(Reason("fallback_yields", "bank.history.ext v1"), *MODE_PROPOSAL),
			),
			action="bank.fee",
			rule_titles={("bank.history.ext", 1): "Booking as before"},
		)
		self.assertIn(
			"The rule Booking as before, version 1 is a fallback and yields to a rule that applies or could "
			"apply.",
			[item["text"] for item in view["happened"]],
		)

	def test_a_failed_check_that_offers_a_remedy_reads_as_a_failed_check(self):
		preview = fee_preview()
		failed = REGISTRY.check("bank.counterparty_of_party").evaluate(FACTS, preview)
		self.assertFalse(failed.passed)
		view = shown(stored(preview, checks=(*fee_checks(preview), failed)), action="bank.fee")
		self.assertIn("bank.counterparty_of_party", [item["name"] for item in view["checks"]["failed"]])
		self.assertIsNotNone(REGISTRY.check("bank.counterparty_of_party").remedy)


class ModelStepTest(TestCase):
	"""The model step of a decision for a person: the question by its title and the facts it sent by their labels, so
	that the form never shows a key where a person expects words; a key no pack declares stays a key."""

	def test_the_question_by_its_title_and_the_facts_it_sent_by_their_labels(self):
		sent = '{"amount":{"$decimal":"7.50"},"booking_date":{"$date":"2027-01-11"},"odd_key":"x"}'
		view = shown(stored(prompt_template="bank.candidate_choice", template_version=1, facts_sent=sent))
		self.assertEqual(
			view["model_step"],
			{
				"title": "Bank row: choice among candidates",
				"facts": {"amount": "Amount", "booking_date": "Booking date"},
			},
		)

	def test_a_decision_without_a_model_step_has_none(self):
		self.assertIsNone(shown(stored())["model_step"])

	def test_a_question_no_pack_declares_keeps_its_name(self):
		view = shown(stored(prompt_template="gone.template", template_version=1, facts_sent="{}"))
		self.assertEqual(view["model_step"], {"title": "gone.template", "facts": {}})
