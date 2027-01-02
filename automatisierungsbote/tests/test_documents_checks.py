"""The checks of the documents pack: each passes or fails with a reason a person can act on, and a check whose input is
missing fails. The class of each check says whether it protects the books or only bars automation."""

import ast
import copy
import inspect
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.registry import Check
from automatisierungsbote.packs.documents import (
	actions,
	chain,
	checks,
	comparison,
	consensus,
	duplicates,
	plans,
	views,
)
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.supplier import SupplierRecord
from automatisierungsbote.tests.test_documents_chain import Reads, answered, run
from automatisierungsbote.tests.test_documents_chain import facts as chain_facts
from automatisierungsbote.tests.test_documents_consensus import document, receipt, small_receipt
from automatisierungsbote.tests.test_documents_line_accounts import GOODS, earlier
from automatisierungsbote.tests.test_documents_plans import localised, made

DRAFT_FACTS, PREVIEW = made()


def result(name, facts=None, preview=None):
	"""The result of a check as the engine asks for it: with the facts and the preview frozen (`canonical.freeze`), in
	which a list is a tuple and an object a read-only mapping."""
	function = next(item[1] for item in checks.CHECKS if item[0] == name)
	return function(freeze({**DRAFT_FACTS, **(facts or {})}), freeze({**PREVIEW, **(preview or {})}))


def code(name, facts=None, preview=None):
	found = result(name, facts, preview)
	return found.passed, found.reason.code


class PassTest(TestCase):
	def test_a_document_that_is_all_right_passes_every_check_of_the_draft(self):
		for name, function, applies, _only in checks.CHECKS:
			if plans.DRAFT_INVOICE in applies:
				with self.subTest(name=name):
					self.assertTrue(function(DRAFT_FACTS, PREVIEW).passed, name)

	def test_the_names_of_the_results_are_the_names_of_the_checks(self):
		for name, function, _actions, _only in checks.CHECKS:
			self.assertEqual(function(DRAFT_FACTS, PREVIEW).check, name)


class EngineFormTest(TestCase):
	"""The engine hands a check, a remedy, an action and a view frozen values. Code that asks whether a value is a
	`list` or a `dict` finds none in them and reads an empty one, which a check may pass on."""

	READ_FROZEN = (checks, views, actions, comparison)

	def test_a_frozen_preview_gives_every_check_the_result_of_the_plain_one(self):
		posted = [
			{"account": "1577", "add_deduct": "Add", "amount": "19.00"},
			{"account": "1787", "add_deduct": "Deduct", "amount": "19.00"},
		]
		previews = (
			{},
			{"tax_case": "eu_service_rc", "tax_posted": posted},
			{"rate_sources": [{"line": "1", "rate": "19", "source": "standard"}]},
			{"tax_as_printed": True},
			{"blockers": ["lines_held"]},
			{"tax_problem": {"code": "tax_rate_unknown", "detail": "7"}},
		)
		for change in previews:
			preview = {**PREVIEW, **change}
			for name, function, _actions, _only in checks.CHECKS:
				with self.subTest(name=name, change=sorted(change)):
					self.assertEqual(
						function(freeze(DRAFT_FACTS), freeze(preview)), function(DRAFT_FACTS, preview)
					)

	def test_a_reverse_charge_and_a_proposed_rate_are_read_from_a_frozen_preview(self):
		posted = ({"add_deduct": "Add", "amount": "19.00"}, {"add_deduct": "Deduct", "amount": "19.00"})
		preview = freeze({"tax_case": "eu_service_rc", "tax_posted": posted})
		found = checks.reverse_charge_posts({}, preview)
		self.assertEqual((found.passed, found.reason.detail), (True, "input tax 19.00, tax owed 19.00"))
		proposed = freeze({"rate_sources": [{"line": "1", "rate": "19", "source": "standard"}]})
		self.assertEqual(checks.tax_rates_known({}, proposed).reason.code, "reverse_charge_rate_proposed")

	def test_no_module_that_reads_frozen_values_asks_for_a_list_or_a_dict(self):
		for module in self.READ_FROZEN:
			for node in ast.walk(ast.parse(inspect.getsource(module))):
				if (
					isinstance(node, ast.Call)
					and isinstance(node.func, ast.Name)
					and node.func.id == "isinstance"
				):
					asked = {item.id for item in ast.walk(node.args[1]) if isinstance(item, ast.Name)}
					with self.subTest(module=module.__name__, line=node.lineno):
						self.assertFalse(
							asked & {"list", "dict"} and not asked & {"tuple", "Mapping"},
							"ask for `list | tuple` or `Mapping`: a frozen value is neither a list nor a dict",
						)


class FailTest(TestCase):
	def test_the_addressee_must_be_the_company(self):
		self.assertEqual(
			code(checks.ADDRESSEE, {"addressee_kind": "person"}), (False, "addressee_not_company")
		)
		self.assertEqual(result(checks.ADDRESSEE, {"addressee_kind": None}).reason.detail, "no one")

	def test_the_supplier_is_found_or_the_reason_it_is_not_says_which(self):
		self.assertEqual(code(checks.SUPPLIER, preview={"supplier": None}), (False, "supplier_not_found"))
		for reason in ("ambiguous", "conflict"):
			self.assertEqual(
				code(checks.SUPPLIER, {"supplier_match": reason}, {"supplier": None}),
				(False, f"supplier_{reason}"),
			)
		self.assertEqual(
			code(checks.SUPPLIER, {"supplier_match": "name"}, {"supplier": None}),
			(False, "supplier_not_found"),
		)
		self.assertEqual(result(checks.SUPPLIER).reason.detail, "SUP-0001")

	def test_a_document_seen_before_fails_and_names_the_invoice(self):
		found = result(checks.DUPLICATE, {"duplicate_of": "PINV-1"})
		self.assertEqual(
			(found.passed, found.reason.code, found.reason.detail), (False, "duplicate_document", "PINV-1")
		)

	def test_a_fixed_rule_that_holds_fails_with_its_code(self):
		found = result(
			checks.FIXED_RULES,
			{"fixed_rules_respected": False, "assignment_reason": "asset_rule_contradicted"},
		)
		self.assertEqual((found.passed, found.reason.detail), (False, "asset_rule_contradicted"))
		held = result(checks.FIXED_RULES, {"hold_reason": "seat_unclear"})
		self.assertEqual((held.passed, held.reason.detail), (False, "seat_unclear"))
		self.assertEqual(result(checks.FIXED_RULES, {"fixed_rules_respected": None}).reason.detail, "unknown")

	def test_a_line_without_an_account_or_no_line_fails_with_what_stops_the_invoice(self):
		self.assertEqual(
			code(checks.LINES, preview={"blockers": ["lines_held"]}), (False, "lines_not_assigned")
		)
		self.assertEqual(
			result(checks.LINES, preview={"blockers": ["lines_held"]}).reason.detail, "lines_held"
		)
		self.assertEqual(
			result(checks.LINES, preview={"blockers": [], "items": []}).reason.detail, "no_lines"
		)
		self.assertEqual(result(checks.LINES, preview={"blockers": None}).reason.detail, "no_lines")
		self.assertTrue(result(checks.LINES, preview={"blockers": (), "items": ({"a": 1},)}).passed)

	def test_the_tax_of_a_rate_that_differs_from_what_the_document_prints_fails_with_both_amounts(self):
		preview = {
			"totals": {"net": "150.00", "vat": "22.50", "gross": "172.50"},
			"expected": {"net": "150.00", "vat": "22.50", "gross": "172.50"},
			"tax_by_rate": [
				{"rate": "19", "printed": "19.00", "worked": "19.00"},
				{"rate": "7", "printed": "3.60", "worked": "3.50"},
				"x",
			],
		}
		found = result(checks.TOTALS, preview=preview)
		self.assertEqual(found.reason.code, "totals_differ")
		self.assertIn("tax at 7 % 3.60 printed, 3.50 worked out", found.reason.detail)

	def test_totals_erpnext_could_not_work_out_fail_with_what_erpnext_said(self):
		preview = {
			"totals": {"net": "100.00", "vat": "19.00", "gross": "119.00"},
			"expected": None,
			"computed_error": "Row 1: account missing",
		}
		found = result(checks.TOTALS, preview=preview)
		self.assertEqual((found.passed, found.reason.code), (False, "totals_differ"))
		self.assertEqual(found.reason.detail, "ERPNext could not work them out: Row 1: account missing")

	def test_totals_that_do_not_reproduce_fail_with_both_amounts(self):
		found = result(
			checks.TOTALS, preview={"totals": {"net": "100.00", "vat": "19.01", "gross": "119.01"}}
		)
		self.assertFalse(found.passed)
		self.assertEqual(found.reason.code, "totals_differ")
		self.assertEqual(
			found.reason.detail,
			"vat 19.01 printed, 19.00 worked out; gross 119.01 printed, 119.00 worked out",
		)
		self.assertEqual(code(checks.TOTALS, preview={"totals": None}), (False, "totals_differ"))
		self.assertEqual(
			code(checks.TOTALS, preview={"totals": {"net": "x", "vat": None, "gross": "1"}}),
			(False, "totals_differ"),
		)

	def test_the_posting_date_must_lie_after_the_day_the_books_are_closed_through(self):
		self.assertEqual(
			code(checks.PERIOD, {"books_closed_through": date(2026, 3, 2)}), (False, "period_closed")
		)
		self.assertEqual(
			code(checks.PERIOD, {"books_closed_through": date(2026, 3, 1)}), (True, "period_open")
		)
		self.assertEqual(code(checks.PERIOD, {"books_closed_through": None}), (True, "period_open"))
		self.assertEqual(code(checks.PERIOD, preview={"posting_date": None}), (False, "period_closed"))
		self.assertEqual(
			result(checks.PERIOD, {"books_closed_through": date(2026, 3, 2)}).reason.detail, "2026-03-02"
		)

	def test_a_document_in_another_currency_is_not_booked(self):
		self.assertEqual(code(checks.CURRENCY, preview={"currency": "USD"}), (False, "currency_differs"))
		self.assertEqual(code(checks.CURRENCY, {"company_currency": None}), (False, "currency_differs"))
		self.assertEqual(
			code(checks.CURRENCY, preview={"currency": "eur"}), (True, "currency_is_company_currency")
		)

	def test_a_held_bundle_fails_with_the_reason_of_the_hold(self):
		found = result(checks.BUNDLE, {"bundle_hold": "xml_unreadable"})
		self.assertEqual(
			(found.passed, found.reason.code, found.reason.detail), (False, "bundle_held", "xml_unreadable")
		)

	def test_the_tax_template_check_refuses_the_draft_where_the_tax_is_not_known(self):
		missing = {"code": "tax_template_unknown", "detail": "eu_goods"}
		found = result(checks.TAX_TEMPLATE, preview={"tax_problem": missing})
		self.assertEqual(
			(found.passed, found.reason.code, found.reason.detail),
			(False, "tax_template_unknown", "eu_goods"),
		)
		rate = {"code": "tax_rate_unknown", "detail": "16"}
		self.assertEqual(
			code(checks.TAX_TEMPLATE, preview={"tax_problem": rate}), (False, "tax_rate_unknown")
		)
		item = {"code": "item_tax_template_unknown", "detail": "7"}
		self.assertEqual(
			code(checks.TAX_TEMPLATE, preview={"tax_problem": item}), (False, "item_tax_template_unknown")
		)
		unlisted = {"tax_template": None, "tax_case": "no_tax", "tax_problem": None}
		self.assertEqual(code(checks.TAX_TEMPLATE, preview=unlisted), (True, "tax_template_known"))
		self.assertEqual(
			code(checks.TAX_TEMPLATE, preview={"tax_case": None}), (False, "tax_template_unknown")
		)

	def test_the_check_that_only_bars_automation(self):
		self.assertEqual(
			code(checks.AUTOMATIC, preview={"proposal_only": True}), (False, "proposal_only_rule")
		)

	def test_the_invoice_an_attachment_belongs_to_is_named_or_resolved_from_its_number(self):
		self.assertEqual(code(checks.TARGET, preview={"target": "PINV-1"}), (True, "attach_target_known"))
		resolved = {
			"target": None,
			"kind": "tax_change_proposal",
			"refunded_invoice": "RE-1",
			"supplier": "SUP-1",
		}
		self.assertEqual(code(checks.TARGET, preview=resolved), (True, "attach_target_known"))
		for gap in ({"refunded_invoice": None}, {"supplier": None}, {"kind": "duplicate"}):
			self.assertEqual(
				code(checks.TARGET, preview={**resolved, **gap}), (False, "attach_target_missing")
			)


class AccountDoubtCheckTest(TestCase):
	"""A line whose account is in doubt makes a draft a proposal that names the line, and never refuses the draft."""

	def test_a_draft_whose_accounts_are_all_sure_passes(self):
		self.assertEqual(code(checks.ACCOUNTS_SURE), (True, "accounts_sure"))

	def test_a_line_the_model_is_not_sure_of_is_named_with_the_accounts_weighed_and_the_draft_is_not_refused(
		self,
	):
		found, preview = made(answer=answered(sure="no", candidates="4980"))
		verdict = checks.accounts_sure(found, preview)
		name = preview["account_doubts"][0]["name"]
		self.assertEqual((verdict.passed, verdict.reason.code), (False, "accounts_in_doubt"))
		self.assertEqual(
			verdict.reason.detail,
			f"1 {name}: 4930 - Office supplies - MH (4980 - Hosting and services - MH)",
		)
		refused = [
			item[0]
			for item in checks.CHECKS
			if not item[3] and plans.DRAFT_INVOICE in item[2]
			if not item[1](found, preview).passed
		]
		self.assertEqual(refused, [])

	def test_a_line_on_the_default_expense_account_is_named_with_why_the_answer_gave_none(self):
		found, preview = made(reads=Reads(default_account=GOODS.name), answer=answered(account=""))
		verdict = checks.accounts_sure(found, preview)
		self.assertFalse(verdict.passed)
		self.assertTrue(verdict.reason.detail.endswith(": 3300 - Goods purchased - MH"))
		self.assertNotIn("line_", verdict.reason.detail)
		self.assertTrue(checks.totals_reproduce(found, preview).passed)
		self.assertTrue(checks.lines_assigned(found, preview).passed)

	def test_a_line_without_the_accounts_weighed_or_a_reason_is_named_alone_and_a_preview_without_the_list_fails(
		self,
	):
		entry = {"line": 2, "name": None, "account": None, "doubt": "line_account_uncertain"}
		found = result(checks.ACCOUNTS_SURE, preview={"account_doubts": [entry, "x"]})
		self.assertEqual((found.passed, found.reason.detail), (False, "2: -"))
		self.assertEqual(
			code(checks.ACCOUNTS_SURE, preview={"account_doubts": ["x"]}), (False, "accounts_in_doubt")
		)
		for listed in (None, "x"):
			with self.subTest(listed=listed):
				found = result(checks.ACCOUNTS_SURE, preview={"account_doubts": listed})
				self.assertEqual((found.passed, found.reason.code), (False, "accounts_not_listed"))
				sentence = checks.explain(found.reason.code, found.reason.detail)
				self.assertNotIn("{detail}", sentence.text)
				self.assertIn("made before they were listed", sentence.text)


class TotalsNotWorkedOutTest(TestCase):
	"""Where the draft cannot be made, the totals check names why, never "no totals"."""

	def test_a_line_without_an_account_names_the_blocker(self):
		found, preview = made(answer=answered(account=""))
		verdict = checks.totals_reproduce(found, preview)
		self.assertEqual(
			(verdict.passed, verdict.reason.code, verdict.reason.detail),
			(False, "totals_not_worked_out", plans.LINES_HELD),
		)

	def test_a_tax_that_cannot_be_told_names_its_code_and_nothing_else_keeps_the_old_words(self):
		problem = {"code": "tax_template_unknown", "detail": "eu_goods"}
		found = result(
			checks.TOTALS, preview={"expected": None, "blockers": ["no_lines"], "tax_problem": problem}
		)
		self.assertEqual(
			(found.reason.code, found.reason.detail),
			("totals_not_worked_out", "no_lines, tax_template_unknown"),
		)
		bare = result(checks.TOTALS, preview={"expected": None, "blockers": None, "tax_problem": None})
		self.assertEqual((bare.reason.code, bare.reason.detail), ("totals_differ", "no totals"))


class DeclarationTest(TestCase):
	def test_each_check_is_declared_with_its_title_its_actions_and_its_class(self):
		declared = {item.name: item for item in checks.declarations()}
		self.assertEqual(set(declared), set(checks.TITLES))
		self.assertTrue(all(isinstance(item, Check) and item.title for item in declared.values()))
		self.assertEqual(
			sorted(name for name, item in declared.items() if item.confirmation_only),
			[
				checks.ACCOUNTS_SURE,
				checks.ADDRESSEE_CONFIRMED,
				checks.AUTOMATIC,
				checks.NUMBER_PRINTED,
				checks.RECIPIENT_PRINTED,
				checks.RATES,
				checks.VAT_PRINTED,
			],
		)
		self.assertEqual(
			declared[checks.BUNDLE].actions, (plans.DRAFT_INVOICE, plans.ATTACH_TO_INVOICE, plans.FILE_AWAY)
		)
		self.assertEqual(declared[checks.TARGET].actions, (plans.ATTACH_TO_INVOICE,))

	def test_every_reason_code_has_a_sentence_that_names_the_detail_where_it_has_one(self):
		for name, function, _actions, _only in checks.CHECKS:
			for facts, preview in ((DRAFT_FACTS, PREVIEW), ({}, {})):
				found = function(facts, preview).reason
				with self.subTest(code=found.code):
					sentence = checks.explain(found.code, "x")
					self.assertIsNotNone(sentence, name)
		self.assertIsNone(checks.explain("no_such_code", ""))
		self.assertEqual(checks.explain("supplier_matched", "SUP-1").values, {"detail": "SUP-1"})


class ReverseChargeChecksTest(TestCase):
	def test_a_reverse_charge_must_add_and_deduct_the_same_tax_that_is_not_nil(self):
		posted = [
			{"account": "1577", "add_deduct": "Add", "amount": "57.00"},
			{"account": "1787", "add_deduct": "Deduct", "amount": "57.00"},
		]
		for case in ("eu_goods", "eu_service_rc", "third_country_rc", "domestic_rc"):
			with self.subTest(case=case):
				self.assertEqual(
					code(checks.REVERSE_CHARGE, preview={"tax_case": case, "tax_posted": posted}),
					(True, "reverse_charge_posts"),
				)
				for wrong in ([], posted[:1], [posted[0], {**posted[1], "amount": "56.00"}], None):
					self.assertEqual(
						code(checks.REVERSE_CHARGE, preview={"tax_case": case, "tax_posted": wrong}),
						(False, "reverse_charge_not_posted"),
					)
		self.assertEqual(
			code(checks.REVERSE_CHARGE, preview={"tax_case": "domestic"}), (True, "reverse_charge_not_owed")
		)
		returned = [{**row, "amount": "-" + row["amount"]} for row in posted]
		self.assertTrue(
			result(checks.REVERSE_CHARGE, preview={"tax_case": "eu_goods", "tax_posted": returned}).passed
		)

	def test_a_rate_that_is_proposed_or_tax_taken_as_printed_turns_the_draft_into_a_proposal(self):
		known = [{"line": "1", "rate": "19", "source": "history"}]
		self.assertEqual(code(checks.RATES, preview={"rate_sources": known}), (True, "tax_rates_known"))
		self.assertEqual(code(checks.RATES, preview={}), (True, "tax_rates_known"))
		proposed = [
			*known,
			{"line": "2", "rate": "19", "source": "standard"},
			{"line": "3", "rate": "7", "source": "reading"},
		]
		found = result(checks.RATES, preview={"rate_sources": proposed})
		self.assertEqual((found.passed, found.reason.code), (False, "reverse_charge_rate_proposed"))
		self.assertEqual(found.reason.detail, "line 2: 19 % (standard rate), line 3: 7 % (as read)")
		printed = result(
			checks.RATES, preview={"tax_as_printed": True, "tax_by_rate": [{"rate": "19"}, {"rate": "7"}]}
		)
		self.assertEqual(
			(printed.passed, printed.reason.code, printed.reason.detail),
			(False, "tax_taken_as_printed", "19 %, 7 %"),
		)
		only = {name: proposal for name, _function, _actions, proposal in checks.CHECKS}
		self.assertEqual((only[checks.REVERSE_CHARGE], only[checks.RATES]), (False, True))

	def test_the_one_rate_the_document_prints_for_a_line_without_one_is_known(self):
		taken = [{"line": "1", "rate": "19", "source": "vat_breakdown"}]
		self.assertEqual(code(checks.RATES, preview={"rate_sources": taken}), (True, "tax_rates_known"))


def domestic_receipt(*rows):
	"""The receipt of a domestic seller over 120.00 that prints no VAT, with the VAT rows given."""
	value = receipt()
	value["seller"].update(country="DE", vat_id="DE123456789")
	value["vat_breakdown"] = [
		{"category": "", "rate": "0", "taxable_amount": "", "tax_amount": "", "exemption_reason": "", **row}
		for row in rows
	]
	return value


NO_TAX_BEFORE = tuple(earlier(day, tax_case=NO_TAX) for day in (1, 2, 3))


class VatPrintedTest(TestCase):
	def test_today_the_gate_and_every_other_check_let_a_domestic_receipt_without_vat_be_drafted(self):
		found, preview = made(domestic_receipt())
		self.assertEqual(
			[found[key] for key in ("tax_case_is_latest", "account_is_majority", "fixed_rules_respected")],
			[True, True, True],
		)
		for name, function, applies, _only in checks.CHECKS:
			if plans.DRAFT_INVOICE in applies and name != checks.VAT_PRINTED:
				with self.subTest(name=name):
					self.assertTrue(function(found, preview).passed, name)
		self.assertEqual(preview["tax_rows"], [])

	def test_a_domestic_receipt_that_prints_no_vat_is_a_proposal_a_person_confirms(self):
		for answer in (answered(), answered(tax_case="no_tax")):
			with self.subTest(answer=answer["assignment.tax_case"]):
				found, preview = made(domestic_receipt(), answer=answer)
				verdict = checks.vat_printed(found, preview)
				self.assertEqual((verdict.passed, verdict.reason.code), (False, "no_vat_printed"))
				self.assertEqual(verdict.reason.detail, answer["assignment.tax_case"])
		only = {name: flag for name, _function, _actions, flag in checks.CHECKS}
		self.assertTrue(only[checks.VAT_PRINTED])
		self.assertEqual(
			checks.explain("no_vat_printed", "domestic").text, checks.SENTENCES["no_vat_printed"]
		)

	def test_a_receipt_that_names_why_it_charges_no_vat_passes(self):
		for row in (
			{"category": "exempt"},
			{"category": "not_subject"},
			{"exemption_reason": "Kein Ausweis von Umsatzsteuer, da Kleinunternehmer"},
		):
			with self.subTest(row=row):
				found, preview = made(domestic_receipt(row))
				verdict = checks.vat_printed(found, preview)
				self.assertEqual((verdict.passed, verdict.reason.code), (True, "vat_exemption_printed"))

	def test_a_supplier_booked_without_tax_before_passes_where_the_case_is_no_tax(self):
		reads = Reads(lines=NO_TAX_BEFORE)
		found, preview = made(domestic_receipt(), reads=reads, answer=answered(tax_case="no_tax"))
		self.assertTrue(found["tax_case_is_latest"])
		verdict = checks.vat_printed(found, preview)
		self.assertEqual((verdict.passed, verdict.reason.code), (True, "no_tax_as_before"))
		found, preview = made(domestic_receipt(), reads=reads, answer=answered())
		self.assertFalse(checks.vat_printed(found, preview).passed)

	def test_a_document_that_prints_its_vat_or_a_reverse_charge_passes(self):
		self.assertEqual(code(checks.VAT_PRINTED), (True, "vat_printed"))
		third = receipt()
		found, preview = made(
			third,
			reads=Reads(suppliers=(SupplierRecord("SUP-0002", "Example Supplier Inc", "", ()),)),
			answer=answered(tax_case="third_country_rc"),
		)
		verdict = checks.vat_printed(found, preview)
		self.assertEqual((verdict.passed, verdict.reason.code), (True, "vat_left_to_tax_case"))

	def test_without_a_record_the_check_fails(self):
		for stored in (None, "not json", "[]"):
			with self.subTest(stored=stored):
				verdict = result(checks.VAT_PRINTED, {"document_record": stored})
				self.assertEqual((verdict.passed, verdict.reason.code), (False, "no_vat_printed"))


class SmallAmountDraftTest(TestCase):
	def test_the_tax_worked_out_from_the_gross_total_is_taken_as_it_is_and_a_person_confirms_it(self):
		found, preview = made(small_receipt("10.00", line_net="10.00"))
		self.assertEqual(preview["totals"], {"net": "8.40", "vat": "1.60", "gross": "10.00"})
		(row,) = preview["tax_rows"]
		self.assertEqual((row["charge_type"], row["tax_amount"], row["for_rate"]), ("Actual", "1.60", "19"))
		self.assertTrue(preview["tax_from_gross"])
		self.assertFalse(preview["tax_as_printed"])
		verdict = checks.tax_rates_known(found, preview)
		self.assertEqual(
			(verdict.passed, verdict.reason.code, verdict.reason.detail),
			(False, "tax_worked_out_from_gross", "19 %"),
		)
		self.assertTrue(checks.totals_reproduce(found, preview).passed)
		self.assertEqual(checks.vat_printed(found, preview).reason.code, "vat_printed")

	def test_where_the_rates_lie_in_item_tax_templates_a_cent_erpnext_works_out_otherwise_holds_the_draft(
		self,
	):
		computed = '{"net": "8.40", "vat": "1.59", "gross": "9.99", "by_rate": {"19": "1.59"}, "rows": []}'
		found, preview = made(
			small_receipt("10.00", line_net="10.00"), reads=localised(), tax_computed=computed
		)
		self.assertTrue(preview["tax_from_gross"])
		self.assertEqual(checks.tax_rates_known(found, preview).reason.code, "tax_worked_out_from_gross")
		self.assertFalse(checks.totals_reproduce(found, preview).passed)

	def test_a_document_that_prints_its_tax_is_not_worked_out(self):
		self.assertFalse(PREVIEW["tax_from_gross"])


def till_receipt(**changes):
	"""A till receipt of a domestic seller over 119.00 EUR that names no buyer."""
	value = document(document__type="receipt", **changes)
	value["buyer"] = {**value["buyer"], "name": "", "vat_id": ""}
	value["addressee"] = {**value["addressee"], "kind": "not_printed", "name_as_printed": ""}
	return value


class SmallAmountReceiptTest(TestCase):
	def test_a_receipt_that_names_no_recipient_is_drafted_for_the_company_but_a_person_confirms_it(self):
		found, preview = made(till_receipt())
		self.assertEqual(found["document_route"], "book")
		addressee = checks.addressee_is_company(found, preview)
		self.assertEqual(
			(addressee.passed, addressee.reason.code), (True, "recipient_not_printed_small_amount")
		)
		verdict = checks.recipient_printed(found, preview)
		self.assertEqual((verdict.passed, verdict.reason.code), (False, "no_recipient_printed"))
		only = {name: flag for name, _function, _actions, flag in checks.CHECKS}
		self.assertTrue(only[checks.RECIPIENT_PRINTED])
		self.assertFalse(only[checks.ADDRESSEE])

	def test_a_receipt_without_a_number_is_drafted_without_a_bill_number_but_a_person_confirms_it(self):
		found, preview = made(till_receipt(document__number=""))
		self.assertEqual(found["document_route"], "book")
		self.assertFalse(preview["bill_no"])
		verdict = checks.number_printed(found, preview)
		self.assertEqual((verdict.passed, verdict.reason.code), (False, "no_number_printed"))
		only = {name: flag for name, _function, _actions, flag in checks.CHECKS}
		self.assertTrue(only[checks.NUMBER_PRINTED])

	def test_a_document_that_names_its_recipient_and_its_number_passes(self):
		self.assertEqual(code(checks.RECIPIENT_PRINTED), (True, "recipient_printed"))
		self.assertEqual(code(checks.NUMBER_PRINTED), (True, "number_printed"))
		self.assertEqual(code(checks.ADDRESSEE), (True, "addressee_is_company"))

	def test_a_recipient_that_is_not_printed_on_anything_else_still_fails_the_addressee(self):
		for stored in (None, "not json", "[]"):
			with self.subTest(stored=stored):
				found = result(checks.ADDRESSEE, {"addressee_kind": "not_printed", "document_record": stored})
				self.assertEqual((found.passed, found.reason.code), (False, "addressee_not_company"))
				self.assertEqual(
					code(checks.RECIPIENT_PRINTED, {"document_record": stored}),
					(False, "no_recipient_printed"),
				)
				self.assertEqual(
					code(checks.NUMBER_PRINTED, {"document_record": stored}), (False, "no_number_printed")
				)


def scanned(first, again=None, reads=None):
	"""A scan without a text layer, read twice from its page images (`pages` and `pages_again`), through to the
	draft: its facts and its preview."""
	again = copy.deepcopy(first) if again is None else again
	given = [consensus.given_of("pages", first), consensus.given_of("pages_again", again)]
	stage, _ = run(reads or Reads(), given=given)
	found = {**stage.facts, **chain.conclude(stage.state, answered(), "assignment"), **chain_facts()}
	found |= {"company_currency": "EUR", "books_closed_through": None}
	return found, plans.invoice(found, {})


class ScannedSmallReceiptTest(TestCase):
	"""A till receipt of a small amount that is a scan: no text reading, two readings of its page images."""

	def record(self, found):
		return json.loads(found["document_record"])

	def test_a_scan_that_names_no_recipient_goes_on_and_a_person_confirms_it(self):
		found, preview = scanned(till_receipt())
		self.assertEqual((found["document_route"], found["hold_reason"]), ("book", None))
		self.assertEqual(self.record(found)["data_source"], consensus.PAGE_IMAGES)
		self.assertTrue(checks.addressee_is_company(found, preview).passed)
		self.assertEqual(code(checks.RECIPIENT_PRINTED, found, preview), (False, "no_recipient_printed"))

	def test_a_scan_without_a_number_settles_without_one_and_a_person_confirms_it(self):
		without = till_receipt(document__number="")
		for first, again in ((without, None), (till_receipt(), without), (without, till_receipt())):
			with self.subTest(
				first=first["document"]["number"], again=(again or first)["document"]["number"]
			):
				found, preview = scanned(first, again)
				record = self.record(found)
				self.assertEqual((record["state"], record["document"]["document"]["number"]), ("settled", ""))
				self.assertEqual(found["document_route"], "book")
				self.assertFalse(preview["bill_no"])
				self.assertEqual(code(checks.NUMBER_PRINTED, found, preview), (False, "no_number_printed"))
				dropped = {"code": "unconfirmed_value_dropped", "field": "document.number", "detail": ""}
				self.assertEqual(dropped in record["observations"], again is not None)

	def test_a_scan_without_a_number_is_found_again_by_seller_date_and_gross_total(self):
		earlier_one = duplicates.SeenDocument(
			"PINV-0007", frozenset({"supplier:SUP-0001"}), "", "invoice", date(2026, 3, 2), Decimal("119.00")
		)
		found, _preview = scanned(till_receipt(document__number=""), reads=Reads(seen=(earlier_one,)))
		self.assertEqual((found["document_route"], found["duplicate_of"]), ("attach", "PINV-0007"))
		other_day = replace(earlier_one, day=date(2026, 3, 3))
		found, _preview = scanned(till_receipt(document__number=""), reads=Reads(seen=(other_day,)))
		self.assertEqual(found["document_route"], "book")

	def test_a_scanned_notice_with_an_amount_is_held_for_a_person(self):
		found, _preview = scanned(document(document__type="other"))
		self.assertEqual((found["document_route"], found["hold_reason"]), ("hold", chain.PAYMENT_ASKED))
		self.assertEqual(self.record(found)["data_source"], consensus.PAGE_IMAGES)
