"""The starter rules of the documents pack and the chain they sit on, end to end without a site: a file in the incoming
folder is read in two readings, its lines are assigned to accounts by a second question, and the rule whose conditions
the facts meet makes the preview of its action. The two invoice rules exclude each other on every document. Every name,
number and amount is invented."""

import itertools
import json
from datetime import date, datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core import provider_retry
from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.display import Formatter, render
from automatisierungsbote.core.evaluation import Case, ReleasedRule, evaluate_case
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import ModelAnswer, Outcome
from automatisierungsbote.core.registry import FactProvider, Registry
from automatisierungsbote.core.results import Reason
from automatisierungsbote.core.rules import RuleRef, condition_fact_types, rule_hash, validate_rule
from automatisierungsbote.packs import documents
from automatisierungsbote.packs.documents import (
	actions,
	chain,
	checks,
	document_facts,
	duplicates,
	intake,
	line_accounts,
	schema,
	starter,
	structure_templates,
	views,
)
from automatisierungsbote.records.conditions import ConditionRow, to_conditions
from automatisierungsbote.records.rules import rule_from_fields
from automatisierungsbote.tests import documents_files as invented
from automatisierungsbote.tests.test_documents_chain import MASTER, Reads
from automatisierungsbote.tests.test_documents_consensus import document
from automatisierungsbote.tests.test_documents_line_accounts import GOODS, earlier
from automatisierungsbote.tests.test_evaluation import SUBJECT
from automatisierungsbote.tests.test_evaluation_readings import FIRST, SECOND, Script

TEXT = "Rechnung RE-2026-0042 der Beispiel Handel GmbH ueber 119,00 EUR Netto 100,00 EUR"
PDF = invented.pdf([TEXT])
NINETEEN = tuple(earlier(day, tax_case="Domestic Input Tax") for day in (1, 2, 3))
BUNDLE = json.dumps(
	[{"file": "FILE-1", "name": "invoice.pdf", "role": "document", "hash": "a1", "reason": ""}]
)
ANSWER = json.dumps(
	{
		"tax_case": "domestic",
		"reason": "usual",
		"lines": [{"line": "1", "account": "4930", "asset": "no", "sure": "yes", "reason": "usual"}],
	}
)


def registry(
	reads: Reads, xml_only: bool = False, carried=None, cross_check: bool = False, content: bytes = PDF
) -> Registry:
	"""The registry of the pack with the facts of a file made up and what the chain reads a stand-in; `carried` is the
	e-invoice the PDF carries, and `cross_check` whether the company cross-checks its e-invoices."""

	if xml_only:
		member = intake.Member("FILE-1", "invoice.xml", intake.DATA, "a1", "")
	elif carried is not None:
		member = intake.Member("FILE-1", "invoice.pdf", intake.EMBEDDED, "a1", "")
	else:
		member = intake.Member("FILE-1", "invoice.pdf", intake.DOCUMENT, "a1", "")
	data_files = 1 if xml_only or carried is not None else 0

	def intake_facts(file):
		return intake.facts(member.name, intake.Bundle((member,), 1, data_files, None))

	def facts_of_document(file):
		return document_facts.facts(
			"Example Trading GmbH",
			datetime(2026, 12, 1, 8),
			[member],
			None if xml_only else content,
			MASTER,
			"EUR",
			date(2026, 1, 31),
			xml_number="RE-2026-0042" if xml_only else None,
			embedded=carried,
			cross_check=cross_check,
		)

	built = Registry()
	for declaration in documents.intake_declarations():
		if isinstance(declaration, FactProvider):
			declaration = FactProvider(
				declaration.name,
				declaration.triggers,
				declaration.facts,
				intake_facts if declaration.name == documents.INTAKE_PROVIDER else facts_of_document,
			)
			built.declare(declaration, pack="documents")
		else:
			built.declare(declaration, pack="documents")
	built.declare(
		FactProvider(
			documents.DOCUMENT_PROVIDER, (documents.TRIGGER,), document_facts.FACTS, facts_of_document
		),
		pack="documents",
	)
	built.declare(structure_templates.structure(lambda name: content, chain.then(reads)), pack="documents")
	built.declare(line_accounts.TEMPLATE, pack="documents")
	for block in (*structure_templates.CONTEXT_BLOCKS, *line_accounts.CONTEXT_BLOCKS):
		built.declare(block, pack="documents")
	for declaration in actions.declarations():
		built.declare(declaration, pack="documents")
	return built


def released(registry_: Registry, case_: str, mode: Mode, suffix: str = "ext"):
	"""A starter rule as a released rule of the mode, read as the site reads a rule document."""
	item = next(rule for rule in starter.starter_rules() if rule.case == case_)
	return released_item(registry_, item, mode, suffix)


def released_item(registry_: Registry, item: starter.StarterRule, mode: Mode, suffix: str = "ext"):
	"""A rule of the shape of a starter rule as a released rule of the mode, read as the site reads a rule document."""
	fields = {
		"rule_key": item.key(suffix),
		"version": 1,
		"trigger": item.trigger,
		"action": item.action,
		"parameters": json.dumps(dict(item.parameters)),
		"prompt_template": item.template,
		"template_version": item.template_version,
		"answer_as": item.answer_as,
	}
	step = rule_from_fields({**fields}, to_conditions([], {})).model_step
	types = condition_fact_types(registry_, item.trigger, step)
	rows = [ConditionRow(row.group, row.fact, row.operator, row.value) for row in item.conditions]
	made = rule_from_fields(fields, to_conditions(rows, types))
	return ReleasedRule(RuleRef(made.key, made.version, rule_hash(made)), mode, made)


def evaluate(
	reads=None,
	value=None,
	mode=Mode.AUTOMATIC,
	answers=None,
	only=None,
	extra=(),
	xml_only=False,
	own=(),
	second=None,
	**file,
):
	"""The decision of a file for the starter rules, and for rules of a company's own (`own`, each a `StarterRule`
	with its mode), asked of one model that gives the answers in order, and of a second model with the answers
	`second` where given; `file` passes on what `registry` takes of the file."""
	reads = reads or Reads(lines=NINETEEN)
	built = registry(reads, xml_only, **file)
	text = json.dumps(schema.complete(document() if value is None else value))
	script = Script(FIRST, *(answers or [text, text, ANSWER]))
	case = Case(
		subject=SUBJECT,
		generation=1,
		triggers=(built.trigger(documents.TRIGGER),),
		document=object(),
		automatic_allowed=True,
		model=FIRST,
		company="Example Trading GmbH",
		ask=script,
		model_steps_allowed=True,
		second_model=SECOND if second is not None else "",
		second_ask=Script(SECOND, *second) if second is not None else None,
	)
	rules = [
		released(built, name, mode) for name in (only or [rule.case for rule in starter.starter_rules()])
	]
	rules += [released(built, name, shadow, "shd") for name, shadow in extra]
	rules += [released_item(built, item, own_mode, "own") for item, own_mode in own]
	return evaluate_case(case, built, rules), script


class EndToEndTest(TestCase):
	def test_a_file_that_meets_the_gate_makes_the_draft_of_the_rule_that_may_book(self):
		evaluated, script = evaluate()
		decision = evaluated.decision
		self.assertEqual(len(script.questions), 3)
		self.assertEqual(
			(decision.outcome, decision.execute, evaluated.action),
			(Outcome.CERTAIN, True, "documents.draft_invoice"),
		)
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")
		self.assertTrue(all(check.passed for check in decision.checks))
		self.assertEqual(decision.facts["document_route"], "book")
		self.assertEqual(decision.facts["tax_template"], "Domestic Input Tax")
		self.assertTrue(decision.facts["account_is_majority"] and decision.facts["tax_case_is_latest"])
		(item,) = decision.preview["items"]
		self.assertEqual((item["expense_account"], item["amount"]), ("4930 - Office supplies - MH", "100.00"))
		self.assertEqual(decision.model_call.then.template, "documents.line_accounts")

	def test_a_new_supplier_gets_a_pre_filled_proposal_and_never_acts_on_its_own(self):
		evaluated, _script = evaluate(Reads(lines=()))
		decision = evaluated.decision
		self.assertEqual(decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertTrue(decision.facts["supplier_new"])
		failed = {check.check: check.reason.code for check in decision.checks if not check.passed}
		self.assertEqual(failed, {"documents.automatic_allowed": "proposal_only_rule"})

	def test_an_account_that_is_not_the_majority_is_a_proposal_too(self):
		other = tuple(
			earlier(day, account="4980 - Hosting and services - MH", tax_case="Domestic Input Tax")
			for day in (1, 2, 3)
		)
		evaluated, _script = evaluate(Reads(lines=other))
		self.assertEqual(evaluated.decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertFalse(evaluated.decision.facts["account_is_majority"])

	def test_a_document_settled_without_lines_is_a_proposal_with_a_line_per_tax_rate(self):
		value = document()
		value["lines"] = []
		answer = json.dumps(
			{
				"tax_case": "domestic",
				"reason": "r",
				"lines": [{"line": "1", "account": "4930", "asset": "no", "sure": "yes", "reason": "r"}],
			}
		)
		text = json.dumps(schema.complete(value))
		evaluated, _script = evaluate(value=value, answers=[text, text, answer])
		decision = evaluated.decision
		self.assertEqual(decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertFalse(decision.facts["lines_settled"])
		self.assertEqual(decision.preview["lines_from"], "tax_rates")
		self.assertTrue(decision.preview["note"])

	def test_an_unknown_supplier_is_a_proposal_with_the_failed_check_and_the_values_to_enter(self):
		evaluated, _script = evaluate(Reads(suppliers=(), lines=()))
		decision = evaluated.decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		failed = {check.check: check.reason.code for check in decision.checks if not check.passed}
		self.assertEqual(failed["documents.supplier_matched"], "supplier_not_found")
		self.assertIn("Example Supplier GmbH", decision.facts["document_record"])

	def test_a_duplicate_is_attached_and_asks_no_second_question(self):
		seen = (
			duplicates.SeenDocument("PINV-0001", frozenset({"supplier:SUP-0001"}), "RE-2026-0042", "invoice"),
		)
		evaluated, script = evaluate(Reads(seen=seen, lines=NINETEEN), answers=None)
		decision = evaluated.decision
		self.assertEqual(len(script.questions), 2)
		self.assertEqual(decision.rules[0].key, "documents.attach.ext")
		self.assertEqual(decision.preview["target"], "PINV-0001")
		self.assertEqual(evaluated.action, "documents.attach_to_invoice")

	def test_what_is_no_invoice_is_filed_away(self):
		value = document(document__type="reminder")
		text = json.dumps(schema.complete(value))
		evaluated, script = evaluate(value=value, answers=[text, text])
		self.assertEqual(len(script.questions), 2)
		self.assertEqual(evaluated.decision.rules[0].key, "documents.file_away.ext")
		self.assertEqual(evaluated.decision.preview["document_type"], "reminder")

	def test_a_document_that_is_held_is_a_decision_with_its_reason_and_no_rule(self):
		value = document(document__type="correction")
		text = json.dumps(schema.complete(value))
		evaluated, _script = evaluate(value=value, answers=[text, text])
		decision = evaluated.decision
		self.assertEqual(decision.rules, ())
		self.assertEqual(
			(decision.facts["document_route"], decision.facts["hold_reason"]),
			("hold", "document_type_not_booked"),
		)

	def test_in_the_mode_shadow_nothing_is_executed_and_the_result_is_a_shadow_decision(self):
		evaluated, _script = evaluate(mode=Mode.SHADOW)
		decision = evaluated.decision
		self.assertEqual((decision.mode, decision.execute, evaluated.action), (Mode.SHADOW, False, None))
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")


UNSURE = json.dumps(
	{
		"tax_case": "domestic",
		"reason": "r",
		"lines": [
			{
				"line": "1",
				"account": "4930",
				"asset": "no",
				"sure": "no",
				"candidates": "4980",
				"reason": "either",
			}
		],
	}
)
NO_ACCOUNT = json.dumps(
	{
		"tax_case": "domestic",
		"reason": "r",
		"lines": [{"line": "1", "account": "", "asset": "no", "reason": "r"}],
	}
)
BOOK_EVERYTHING = starter.StarterRule(
	"own_book",
	"Book every invoice",
	"documents.draft_invoice",
	{"post_on_receipt": False, "proposal_only": False},
	(starter.BOOK,),
)
"""A company's own rule that may book every document the route books, whatever the gate."""


def text_of(value=None):
	return json.dumps(schema.complete(document() if value is None else value))


def failed(decision):
	return {check.check: check.reason.code for check in decision.checks if not check.passed}


class AccountInDoubtEndToEndTest(TestCase):
	"""A settled document always gets a draft in the mode Proposal, and a line whose account is in doubt never
	reaches automatic execution."""

	def test_a_cold_start_with_a_line_the_model_is_not_sure_of_gets_a_complete_draft_a_person_can_confirm(
		self,
	):
		evaluated, _script = evaluate(
			Reads(lines=()), mode=Mode.PROPOSAL, answers=[text_of(), text_of(), UNSURE]
		)
		decision = evaluated.decision
		self.assertEqual(decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(decision.preview["blockers"], ())
		self.assertEqual(decision.preview["expected"], decision.preview["totals"])
		(item,) = decision.preview["items"]
		self.assertEqual(item["expense_account"], "4930 - Office supplies - MH")
		self.assertEqual(
			failed(decision),
			{
				"documents.automatic_allowed": "proposal_only_rule",
				"documents.accounts_sure": "accounts_in_doubt",
			},
		)
		only_automation = {name for name, _function, _actions, only in checks.CHECKS if only}
		self.assertTrue(set(failed(decision)) <= only_automation)

	def test_a_line_without_a_usable_account_takes_the_default_expense_account_in_the_draft(self):
		reads = Reads(lines=(), default_account=GOODS.name)
		evaluated, _script = evaluate(reads, mode=Mode.PROPOSAL, answers=[text_of(), text_of(), NO_ACCOUNT])
		decision = evaluated.decision
		self.assertEqual(decision.preview["blockers"], ())
		self.assertEqual(decision.preview["items"][0]["expense_account"], GOODS.name)
		self.assertEqual(failed(decision)["documents.accounts_sure"], "accounts_in_doubt")
		self.assertNotIn("documents.totals_reproduce", failed(decision))

	def test_a_line_the_model_is_not_sure_of_never_meets_the_rule_that_may_book_even_where_the_history_does(
		self,
	):
		evaluated, _script = evaluate(answers=[text_of(), text_of(), UNSURE])
		decision = evaluated.decision
		self.assertEqual(decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual((decision.facts["lines_held"], decision.facts["account_is_majority"]), (1, False))
		self.assertTrue(decision.facts["tax_case_is_latest"] and not decision.facts["supplier_new"])
		alone, _script = evaluate(answers=[text_of(), text_of(), UNSURE], only=["invoice"])
		self.assertEqual((alone.decision.rules, alone.decision.execute, alone.action), ((), False, None))

	def test_a_rule_of_its_own_that_books_every_invoice_still_leaves_a_line_in_doubt_to_a_person(self):
		own = [(BOOK_EVERYTHING, Mode.AUTOMATIC)]
		evaluated, _script = evaluate(answers=[text_of(), text_of(), UNSURE], only=["file_away"], own=own)
		decision = evaluated.decision
		self.assertEqual(decision.rules[0].key, "documents.own_book.own")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(failed(decision), {"documents.accounts_sure": "accounts_in_doubt"})
		sure, _script = evaluate(only=["file_away"], own=own)
		self.assertEqual((sure.decision.outcome, sure.decision.execute), (Outcome.CERTAIN, True))


OTHER_ACCOUNT = json.dumps(
	{
		"tax_case": "domestic",
		"reason": "r",
		"lines": [{"line": "1", "account": "4980", "asset": "no", "sure": "yes", "reason": "hosting"}],
	}
)
NO_TAX = json.dumps(
	{
		"tax_case": "no_tax",
		"reason": "r",
		"lines": [{"line": "1", "account": "4930", "asset": "no", "sure": "yes", "reason": "usual"}],
	}
)


class TwoModelsEndToEndTest(TestCase):
	"""A company that names a second model: a line the models answer differently is a line in doubt of a complete
	draft, never a missing one, and never booked without a person; a tax case they answer differently makes no draft."""

	def two(self, first, second, reads=None, **options):
		text = text_of()
		return evaluate(reads, answers=[text, text, first], second=[text, text, second], **options)[
			0
		].decision

	def test_a_company_without_history_gets_a_complete_draft_that_names_the_line_and_both_accounts(self):
		decision = self.two(ANSWER, OTHER_ACCOUNT, Reads(lines=()), mode=Mode.PROPOSAL)
		self.assertEqual(decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(decision.preview["blockers"], ())
		self.assertEqual(decision.preview["expected"], decision.preview["totals"])
		self.assertEqual(decision.preview["items"][0]["expense_account"], "4930 - Office supplies - MH")
		said = [render(item, Formatter()) for item in views.describe_invoice(decision.preview).why]
		self.assertIn("Line 1: the model of the company answered 4930 - Office supplies - MH (sure).", said)
		self.assertIn("Line 1: the second model answered 4980 - Hosting and services - MH (sure).", said)
		self.assertEqual(
			failed(decision),
			{
				"documents.automatic_allowed": "proposal_only_rule",
				"documents.accounts_sure": "accounts_in_doubt",
			},
		)

	def test_models_that_agree_and_are_sure_book_as_one_model_does(self):
		decision = self.two(ANSWER, ANSWER)
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		self.assertEqual(decision.facts["lines_held"], 0)

	def test_a_line_the_models_answer_differently_is_never_booked_on_its_own(self):
		decision = self.two(ANSWER, OTHER_ACCOUNT)
		self.assertEqual(decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual((decision.facts["lines_held"], decision.facts["account_is_majority"]), (1, False))
		own = self.two(ANSWER, OTHER_ACCOUNT, only=["file_away"], own=[(BOOK_EVERYTHING, Mode.AUTOMATIC)])
		self.assertEqual(own.rules[0].key, "documents.own_book.own")
		self.assertEqual((own.outcome, own.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(failed(own), {"documents.accounts_sure": "accounts_in_doubt"})

	def test_a_tax_case_the_models_answer_differently_makes_no_draft_and_says_why(self):
		decision = self.two(ANSWER, NO_TAX, Reads(lines=()), mode=Mode.PROPOSAL)
		self.assertFalse(decision.execute)
		self.assertIn(
			("readings_disagree", "assignment: text#1 vs text#2: tax_case"),
			[(reason.code, reason.detail) for reason in decision.reasons],
		)
		self.assertIsNone(decision.facts.get("booked_lines"))
		self.assertEqual((decision.preview["items"], decision.preview["blockers"]), ((), ("answer_missing",)))
		self.assertEqual(failed(decision)["documents.lines_assigned"], "lines_not_assigned")
		checked = {check.check: check.reason.detail for check in decision.checks}
		self.assertEqual(checked["documents.lines_assigned"], "answer_missing")
		self.assertEqual(checked["documents.totals_reproduce"], "answer_missing")


class EInvoiceAloneTest(TestCase):
	def test_a_bundle_of_an_xml_alone_is_read_as_the_data_asks_no_structure_and_ends_as_a_draft_with_the_xml(
		self,
	):
		reads = Reads(einvoice=document(), lines=NINETEEN)
		evaluated, script = evaluate(reads, answers=[ANSWER], xml_only=True)
		decision = evaluated.decision
		self.assertEqual(len(script.questions), 1)
		self.assertEqual(script.questions[0].template, "documents.line_accounts")
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		self.assertEqual((decision.facts["einvoice_present"], decision.facts["einvoice_only"]), (True, True))
		self.assertEqual([item["role"] for item in decision.preview["files"]], ["data"])
		self.assertEqual(decision.model_call.readings, ())
		self.assertEqual(decision.preview["items"][0]["amount"], "100.00")

	def test_the_same_bundle_with_an_xml_that_is_no_einvoice_is_held_and_nothing_is_asked(self):
		evaluated, script = evaluate(Reads(einvoice=None), answers=[ANSWER], xml_only=True)
		self.assertEqual(evaluated.decision.facts["hold_reason"], "no_reading")
		self.assertEqual(len(script.questions), 0)


class CrossCheckedEInvoiceTest(TestCase):
	"""A PDF that carries its e-invoice, of a company that cross-checks its e-invoices or does not: the e-invoice is the
	data either way, and with the switch on the page is read as well and compared with it."""

	STRUCTURE = "documents.structure"

	def decide(self, answers, cross_check=True, einvoice=None, **file):
		carried = document() if einvoice is None else einvoice
		reads = Reads(einvoice=carried, lines=NINETEEN)
		return evaluate(reads, answers=answers, carried=carried, cross_check=cross_check, **file)

	@staticmethod
	def page(value=None):
		return json.dumps(schema.complete(document() if value is None else value))

	@staticmethod
	def record(decision):
		return json.loads(decision.facts["document_record"])

	def observed(self, decision):
		return [
			(item["code"], item["field"], item["detail"]) for item in self.record(decision)["observations"]
		]

	def test_without_the_switch_nothing_more_is_asked_and_the_outcome_is_as_before(self):
		evaluated, script = self.decide([ANSWER], cross_check=False)
		decision = evaluated.decision
		self.assertEqual([item.template for item in script.questions], ["documents.line_accounts"])
		self.assertEqual(decision.model_call.readings, ())
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")
		self.assertIs(decision.facts["einvoice_is_data"], True)
		self.assertIs(decision.facts["cross_check_einvoices"], False)
		record = self.record(decision)
		self.assertEqual(
			(record["data_source"], record["readings"], record["observations"]), ("einvoice", [], [])
		)

	def test_a_page_that_agrees_is_read_twice_and_the_einvoice_is_booked_as_before(self):
		evaluated, script = self.decide([self.page(), self.page(), ANSWER])
		decision = evaluated.decision
		self.assertEqual(
			[item.template for item in script.questions],
			[self.STRUCTURE, self.STRUCTURE, "documents.line_accounts"],
		)
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")
		call = decision.model_call
		self.assertEqual(
			[(item.name, item.model, item.answer, item.duration_ms) for item in call.readings],
			[("text", FIRST, ModelAnswer.VALID, 100), ("pages", FIRST, ModelAnswer.VALID, 100)],
		)
		record = self.record(decision)
		self.assertEqual(record["data_source"], "einvoice")
		self.assertEqual([item["label"] for item in record["readings"]], ["text", "pages"])
		self.assertEqual(record["observations"], [])
		self.assertEqual(decision.preview["items"][0]["amount"], "100.00")

	def test_a_page_whose_readings_agree_on_another_gross_total_holds_the_document(self):
		value = document()
		value["totals"].update(total_net="200.00", total_vat="38.00", total_gross="238.00")
		value["vat_breakdown"][0].update(taxable_amount="200.00", tax_amount="38.00")
		value["lines"][0].update(line_net_amount="200.00", unit_net_price="200.00")
		evaluated, script = self.decide([self.page(value), self.page(value)])
		decision = evaluated.decision
		self.assertEqual(len(script.questions), 2)
		self.assertEqual(decision.rules, ())
		self.assertEqual(
			(decision.facts["document_route"], decision.facts["hold_reason"]),
			("hold", "xml_differs_from_page"),
		)
		self.assertIn("totals.total_gross", self.record(decision)["reason"]["detail"])

	def test_a_printed_direct_debit_statement_makes_the_way_of_payment_a_direct_debit(self):
		einvoice = document()
		einvoice["payment"]["means"] = "transfer"
		value = document()
		value["payment"].update(means="direct_debit", status_text="The amount is collected by direct debit")
		evaluated, _script = self.decide([self.page(value), self.page(value), ANSWER], einvoice=einvoice)
		decision = evaluated.decision
		record = self.record(decision)
		self.assertEqual(record["document"]["payment"]["means"], "direct_debit")
		self.assertEqual(record["overrides"], {"payment.means": "printed_statement"})
		self.assertEqual(decision.facts["payment_means"], "direct_debit")
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")

	def test_a_model_that_fails_leaves_the_document_as_without_the_cross_check_and_says_why(self):
		for answers, why, engine in (
			([("", "model_provider_unavailable"), ANSWER], "no_reading", "model_provider_unavailable: text"),
			([self.page(), ("", "model_timeout"), ANSWER], "reading_kind_missing", "model_timeout: pages"),
			(
				[self.page(), ('{"document": {', "model_answer_truncated"), ANSWER],
				"reading_kind_missing",
				"model_answer_truncated: pages",
			),
		):
			with self.subTest(why=why, engine=engine):
				evaluated, script = self.decide(answers)
				decision = evaluated.decision
				self.assertEqual(script.questions[-1].template, "documents.line_accounts")
				self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
				self.assertEqual(decision.rules[0].key, "documents.invoice.ext")
				self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
				self.assertIn(
					("einvoice_cross_check_not_made", "readings", f"{why}; {engine}"), self.observed(decision)
				)
				self.assertIn(Reason("model_optional_failed", engine), decision.reasons)
				self.assertFalse(any(reason.code in provider_retry.TRANSIENT for reason in decision.reasons))
				failed = [item for item in decision.model_call.readings if item.answer != ModelAnswer.VALID]
				self.assertEqual(len(failed), 1)

	def test_a_second_model_that_fails_leaves_the_pair_of_the_first_and_says_so(self):
		evaluated, _script = self.decide(
			[self.page(), self.page(), ANSWER], second=[("", "model_provider_error"), ANSWER]
		)
		decision = evaluated.decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		self.assertIn(
			("second_model_reading_missing", "readings", "pages, text; model_provider_error: text#2"),
			self.observed(decision),
		)
		self.assertNotIn("einvoice_cross_check_not_made", [item[0] for item in self.observed(decision)])

	def test_readings_that_disagree_with_each_other_are_an_observation_and_no_hold(self):
		other = document(document__number="RE-2026-0099")
		evaluated, _script = self.decide([self.page(other), self.page(), ANSWER])
		decision = evaluated.decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		observed = self.observed(decision)
		self.assertIn(("einvoice_cross_check_not_made", "readings", "readings_disagree"), observed)
		self.assertIn(("page_differs_from_xml", "document.number", "text"), observed)
		self.assertEqual(self.record(decision)["document"]["document"]["number"], "RE-2026-0042")

	def test_a_scan_that_carries_the_einvoice_is_read_from_its_page_images_twice(self):
		evaluated, script = self.decide([self.page(), self.page(), ANSWER], content=invented.pdf([""]))
		decision = evaluated.decision
		self.assertEqual(len(script.questions), 3)
		self.assertEqual([item.name for item in decision.model_call.readings], ["pages", "pages_again"])
		self.assertEqual(self.record(decision)["observations"], [])
		self.assertEqual(decision.rules[0].key, "documents.invoice.ext")

	def test_an_xml_alone_has_no_page_and_is_not_read_whatever_the_switch(self):
		reads = Reads(einvoice=document(), lines=NINETEEN)
		evaluated, script = evaluate(reads, answers=[ANSWER], xml_only=True, cross_check=True)
		self.assertEqual([item.template for item in script.questions], ["documents.line_accounts"])
		self.assertEqual(evaluated.decision.model_call.readings, ())
		self.assertEqual(self.observed(evaluated.decision), [])


class TaxesEndToEndTest(TestCase):
	def test_an_invoice_with_two_vat_rates_reproduces_each_rate_and_passes_the_totals_check(self):
		from automatisierungsbote.tests.test_documents_plans import two_rates

		two = json.dumps(
			{
				"tax_case": "domestic",
				"reason": "r",
				"lines": [
					{"line": "1", "account": "4930", "asset": "no", "sure": "yes", "reason": "r"},
					{"line": "2", "account": "4930", "asset": "no", "sure": "yes", "reason": "r"},
				],
			}
		)
		from automatisierungsbote.tests import documents_taxes as taxes

		text = json.dumps(schema.complete(two_rates()))
		localised = Reads(
			templates=taxes.LOCALISED, item_templates=taxes.item_templates(taxes.LOCALISED), lines=NINETEEN
		)
		evaluated, _script = evaluate(localised, value=two_rates(), answers=[text, text, two])
		decision = evaluated.decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))
		self.assertEqual([item["item_tax_template"] for item in decision.preview["items"]], ["19 %", "7 %"])
		self.assertEqual(decision.preview["expected"], decision.preview["totals"])
		self.assertTrue(all(check.passed for check in decision.checks))
		on_rows, _script = evaluate(value=two_rates(), answers=[text, text, two])
		failed = [check.check for check in on_rows.decision.checks if not check.passed]
		self.assertEqual(failed, ["documents.tax_rates_known"])
		self.assertEqual(
			{row["tax_amount"] for row in on_rows.decision.preview["tax_rows"]}, {"19.00", "3.50"}
		)

	def test_a_company_without_a_template_for_the_case_gets_a_proposal_that_names_it(self):
		evaluated, _script = evaluate(Reads(templates=(), lines=NINETEEN))
		decision = evaluated.decision
		self.assertEqual(decision.facts["tax_template_missing"], "domestic")
		failed = {
			check.check: (check.reason.code, check.reason.detail)
			for check in decision.checks
			if not check.passed
		}
		self.assertEqual(failed["documents.tax_template_known"], ("tax_template_unknown", "domestic"))
		self.assertEqual(decision.rules[0].key, "documents.invoice_proposed.ext")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))


class ShadowTest(TestCase):
	def test_a_document_rule_in_shadow_beside_a_visible_proposal_asks_both_questions_once_and_changes_nothing(
		self,
	):
		alone, _script = evaluate(mode=Mode.PROPOSAL, only=["invoice"])
		beside, script = evaluate(mode=Mode.PROPOSAL, only=["invoice"], extra=[("invoice", Mode.SHADOW)])
		self.assertEqual(beside.decision, alone.decision)
		self.assertEqual(len(script.questions), 3)
		(shadow,) = beside.shadows
		self.assertEqual((shadow.mode, shadow.rules[0].key), (Mode.SHADOW, "documents.invoice.shd"))
		self.assertEqual(shadow.model_call.then.template, "documents.line_accounts")
		self.assertEqual(shadow.preview["items"][0]["amount"], "100.00")


class StarterRulesTest(TestCase):
	def test_every_starter_rule_is_valid_against_the_registry(self):
		built = registry(Reads())
		for item in starter.starter_rules():
			with self.subTest(case=item.case):
				validate_rule(released(built, item.case, Mode.SHADOW).rule, built)

	def test_the_cases_titles_and_keys(self):
		rules = starter.starter_rules()
		self.assertEqual(
			[item.case for item in rules],
			["invoice", "invoice_proposed", "attach", "tax_change", "file_away"],
		)
		self.assertEqual(rules[0].key("ext"), "documents.invoice.ext")
		self.assertEqual(rules[0].title, "Documents: purchase invoice from a document")
		self.assertEqual(set(starter.TEXTS), {item.title for item in rules})
		self.assertEqual({item.template for item in rules}, {"documents.structure"})
		self.assertEqual({item.answer_as for item in rules}, {"reading"})

	def test_the_rule_that_may_book_needs_every_part_of_the_gate_and_does_not_only_propose(self):
		rule = starter.starter_rules()[0]
		self.assertEqual(
			{row.fact for row in rule.conditions},
			{
				"document_route",
				"reading_settled",
				"lines_settled",
				"supplier",
				"supplier_new",
				"account_is_majority",
				"tax_case_is_latest",
				"fixed_rules_respected",
				"lines_held",
			},
		)
		self.assertEqual(rule.parameters["proposal_only"], False)
		self.assertEqual(starter.starter_rules()[1].parameters["proposal_only"], True)

	def test_the_two_invoice_rules_exclude_each_other_on_every_document(self):
		built = registry(Reads())
		first, second = (released(built, name, Mode.SHADOW) for name in ("invoice", "invoice_proposed"))
		from automatisierungsbote.core.rules import validate_rule as compile_

		one, two = compile_(first.rule, built), compile_(second.rule, built)
		for values in itertools.product((True, False), repeat=6):
			settled, lines_settled, new, majority, latest, respected = values
			for held in (0, 2):
				facts = {
					"document_route": "book",
					"reading_settled": settled,
					"lines_settled": lines_settled,
					"supplier": "SUP-1",
					"supplier_new": new,
					"account_is_majority": majority,
					"tax_case_is_latest": latest,
					"fixed_rules_respected": respected,
					"lines_held": Decimal(held),
				}
				with self.subTest(**{k: v for k, v in facts.items() if k != "supplier"}):
					both = one.evaluate(facts).truth is Truth.TRUE and two.evaluate(facts).truth is Truth.TRUE
					self.assertFalse(both)
					if settled:
						self.assertTrue(
							one.evaluate(facts).truth is Truth.TRUE or two.evaluate(facts).truth is Truth.TRUE
						)
