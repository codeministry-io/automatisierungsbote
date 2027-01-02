"""What the actions of the documents pack would do, as previews: the purchase invoice a document becomes with its
items, its discounts, its sign and its totals as ERPNext works them out, what keeps the invoice from being made, the
document that is attached to an invoice that exists and the document that is filed away. Every name and amount is
invented."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import chain, checks, consensus, plans, record, site_values, views
from automatisierungsbote.tests import documents_data as data
from automatisierungsbote.tests import documents_taxes as taxes
from automatisierungsbote.tests.test_documents_chain import BUNDLE, COMPANY, Reads, answered, facts, run
from automatisierungsbote.tests.test_documents_consensus import document

ONE_RATE = {
	"net": "100.00",
	"vat": "19.00",
	"gross": "119.00",
	"by_rate": {"19": "19.00"},
	"rows": [{"account": "1576 - Abziehbare Vorsteuer 19 % - EXT", "add_deduct": "Add", "amount": "19.00"}],
}
"""What ERPNext works out for the default document: 100.00 net at 19 %."""
TWO_RATES = {
	"net": "150.00",
	"vat": "22.50",
	"gross": "172.50",
	"by_rate": {"19": "19.00", "7": "3.50"},
	"rows": [
		{"account": "1576 - Abziehbare Vorsteuer 19 % - EXT", "add_deduct": "Add", "amount": "19.00"},
		{"account": "1571 - Abziehbare Vorsteuer 7 % - EXT", "add_deduct": "Add", "amount": "3.50"},
	],
}
"""What ERPNext works out for `two_rates`."""


def made(value=None, reads=None, answer=None, parameters=None, **changes):
	"""The facts of a decision for a document and what the invoice becomes."""
	stage, _reads = run(reads, value)
	found = {**stage.facts, **chain.conclude(stage.state, answer or answered(), "assignment"), **facts()}
	found |= {"company_currency": "EUR", "books_closed_through": None} | changes
	return found, plans.invoice(found, parameters or {})


def two_accounts():
	return {
		"assignment.tax_case": "domestic",
		"assignment.lines": [
			{"line": "1", "account": "4930", "asset": "no", "reason": "r"},
			{"line": "2", "account": "4930", "asset": "no", "reason": "r"},
		],
	}


def chain_template(case):
	"""The facts of a decision whose tax case is a reverse charge, with the template that fits it."""
	from automatisierungsbote.packs.documents import chain

	template = site_values.identify(taxes.TEMPLATES).templates[case]
	return {
		"tax_case": case,
		"tax_template": template.name,
		"tax_template_rows": chain._rows_json(template),
		"tax_template_missing": None,
	}


def without_tax():
	value = document(totals__total_vat="0.00", totals__total_gross="100.00")
	value["vat_breakdown"] = [
		{"category": "exempt", "rate": "0", "taxable_amount": "100.00", "tax_amount": "0.00"}
	]
	return value


def line(name, **more):
	value = data.line(
		name, **{key: more.pop(key) for key in ("net", "quantity", "unit_price", "rate") if key in more}
	)
	value.update(more)
	return value


class InvoiceTest(TestCase):
	def test_a_settled_invoice_becomes_a_draft_with_its_items_dates_and_totals(self):
		_found, preview = made(parameters={})
		self.assertEqual(preview["blockers"], [])
		self.assertEqual(
			{
				key: preview[key]
				for key in ("supplier", "bill_no", "bill_date", "posting_date", "currency", "is_return")
			},
			{
				"supplier": "SUP-0001",
				"bill_no": "RE-2026-0042",
				"bill_date": "2026-03-02",
				"posting_date": "2026-03-02",
				"currency": "EUR",
				"is_return": 0,
			},
		)
		(item,) = preview["items"]
		self.assertEqual(
			(item["qty"], item["rate"], item["amount"], item["uom"], item["expense_account"]),
			("1", "100.00", "100.00", "Nos", "4930 - Office supplies - MH"),
		)
		self.assertEqual(preview["tax_template"], "Domestic Input Tax")
		(row,) = preview["tax_rows"]
		self.assertEqual(
			(row["account_head"], row["charge_type"], row["rate"], row["add_deduct_tax"]),
			("1576 - Abziehbare Vorsteuer 19 % - EXT", "On Net Total", "19", "Add"),
		)
		self.assertNotIn("tax_amount", row)
		self.assertIsNone(preview["tax_problem"])
		self.assertEqual(preview["totals"], preview["expected"])
		self.assertEqual(preview["files"], [{"file": "FILE-1", "name": "invoice.pdf", "role": "document"}])
		self.assertEqual(record.load(preview["record"])["document"]["document"]["number"], "RE-2026-0042")

	def test_the_posting_date_is_the_day_of_the_document_or_the_day_it_arrived_by_the_rule_of_the_company(
		self,
	):
		self.assertEqual(made(parameters={"post_on_receipt": False})[1]["posting_date"], "2026-03-02")
		self.assertEqual(made(parameters={"post_on_receipt": True})[1]["posting_date"], "2026-12-01")
		self.assertIsNone(
			made(parameters={"post_on_receipt": True}, document_received=None)[1]["posting_date"]
		)

	def test_the_due_date_is_the_one_the_document_gives_and_the_terms_are_kept_in_the_remarks(self):
		value = document(payment__due_date="2026-04-01", payment__terms_text="30 days net")
		preview = made(value)[1]
		self.assertEqual((preview["due_date"], preview["remarks"]), ("2026-04-01", "30 days net"))
		self.assertEqual(made()[1]["due_date"], "2026-03-02")

	def test_what_a_line_prints_apart_is_kept_apart(self):
		value = document()
		value["lines"] = [
			line("Paper", net="45.00", quantity="5", unit_price="10.00", allowance_amount="5.00")
		]
		value["totals"].update(total_net="45.00", total_vat="8.55", total_gross="53.55")
		value["vat_breakdown"][0].update(taxable_amount="45.00", tax_amount="8.55")
		(item,) = made(value)[1]["items"]
		self.assertEqual(
			(item["qty"], item["price_list_rate"], item["discount_amount"], item["rate"], item["amount"]),
			("5", "10.00", "1.00", "9.00", "45.00"),
		)

	def test_a_line_that_is_not_exact_at_two_decimals_is_one_piece_at_its_net_amount(self):
		value = document()
		value["lines"] = [line("Cable", net="10.00", quantity="3", unit_price="3.33")]
		value["lines"][0]["allowance_amount"] = ""
		value["lines"][0]["charge_amount"] = "0.01"
		value["totals"].update(total_net="10.00", total_vat="1.90", total_gross="11.90")
		value["vat_breakdown"][0].update(taxable_amount="10.00", tax_amount="1.90")
		(item,) = made(value)[1]["items"]
		self.assertEqual((item["qty"], item["rate"], item["amount"]), ("1", "10.00", "10.00"))
		self.assertIn("quantity and price as printed", item["description"])

	def test_a_line_with_a_quantity_and_no_price_is_priced_by_its_net_amount_and_says_what_it_printed(self):
		value = document()
		value["lines"] = [line("Service", net="30.00", quantity="3", unit_price="", description="July")]
		value["lines"][0]["allowance_amount"] = "0.00"
		value["lines"][0]["charge_amount"] = "0.00"
		value["totals"].update(total_net="30.00", total_vat="5.70", total_gross="35.70")
		value["vat_breakdown"][0].update(taxable_amount="30.00", tax_amount="5.70")
		(item,) = made(value)[1]["items"]
		self.assertEqual(
			(item["qty"], item["rate"], item["price_list_rate"], item["description"]),
			("3", "10.00", None, "July"),
		)

	def test_a_charge_is_named_in_the_description_and_the_net_amount_stands(self):
		value = document()
		value["lines"] = [line("Parcel", net="12.00", quantity="1", unit_price="10.00")]
		value["lines"][0]["charge_amount"] = "2.00"
		value["totals"].update(total_net="12.00", total_vat="2.28", total_gross="14.28")
		value["vat_breakdown"][0].update(taxable_amount="12.00", tax_amount="2.28")
		(item,) = made(value)[1]["items"]
		self.assertEqual((item["rate"], item["amount"]), ("12.00", "12.00"))
		self.assertIn("charge 2.00", item["description"])

	def test_a_credit_note_is_a_return_by_its_type_whatever_sign_it_prints(self):
		value = document(document__type="credit_note")
		_found, preview = made(value)
		self.assertEqual(preview["is_return"], 1)
		(item,) = preview["items"]
		self.assertEqual((item["qty"], item["rate"], item["amount"]), ("-1", "100.00", "-100.00"))
		self.assertEqual(preview["totals"], {"net": "-100.00", "vat": "-19.00", "gross": "-119.00"})
		self.assertEqual(preview["expected"], preview["totals"])
		self.assertIsNone(preview["discount_amount"])

	def test_a_discount_of_the_document_is_the_discount_of_the_invoice(self):
		value = document()
		value["totals"].update(allowances="10.00", total_net="90.00", total_vat="17.10", total_gross="107.10")
		value["vat_breakdown"][0].update(taxable_amount="90.00", tax_amount="17.10")
		preview = made(value)[1]
		self.assertEqual(preview["discount_amount"], "10.00")
		self.assertEqual(preview["expected"], {"net": "90.00", "vat": "17.10", "gross": "107.10"})
		self.assertEqual(preview["totals"], preview["expected"])

	def test_totals_that_do_not_reproduce_are_there_for_the_check_to_name(self):
		reads = Reads(computed=ONE_RATE)
		preview = made(document(totals__total_vat="19.01", totals__total_gross="119.01"), reads=reads)[1]
		self.assertEqual(preview["totals"]["vat"], "19.01")
		self.assertEqual(preview["expected"]["vat"], "19.00")

	def test_the_totals_are_what_erpnext_works_out_for_the_invoice_the_decision_drafts(self):
		reads = Reads(computed=ONE_RATE)
		found, preview = made(reads=reads)
		self.assertEqual(json.loads(found["tax_computed"]), ONE_RATE)
		self.assertEqual(reads.planned[0]["tax_rows"], preview["tax_rows"])
		self.assertEqual(preview["tax_posted"], ONE_RATE["rows"])
		refused = plans.invoice({**found, "tax_computed": json.dumps({"error": "no such supplier"})}, {})
		self.assertEqual((refused["expected"], refused["computed_error"]), (None, "no such supplier"))
		self.assertIsNone(plans.invoice({**found, "tax_computed": None}, {})["expected"])

	def test_a_blocked_invoice_is_not_worked_out_by_erpnext(self):
		reads = Reads(templates=())
		found, _preview = made(reads=reads)
		self.assertEqual(reads.planned, [])
		self.assertIsNone(found["tax_computed"])

	def test_where_no_template_is_identified_the_tax_is_not_known_and_the_case_names_itself(self):
		_found, preview = made(tax_template=None, tax_template_rows=None, tax_template_missing="domestic")
		self.assertEqual(preview["tax_rows"], [])
		self.assertEqual(preview["tax_problem"], {"code": "tax_template_unknown", "detail": "domestic"})
		self.assertEqual(preview["expected"]["vat"], preview["totals"]["vat"])

	def test_a_rate_the_template_has_no_row_for_is_named(self):
		value = document(rate="16")
		_found, preview = made(value)
		self.assertEqual(preview["tax_problem"], {"code": "tax_rate_unknown", "detail": "16"})

	def test_the_marker_of_no_template_is_no_template(self):
		self.assertIsNone(made(tax_template="none", tax_case="no_tax")[1]["tax_template"])

	def test_a_document_settled_without_lines_has_a_line_per_tax_rate_and_a_note(self):
		one = document()
		one["lines"] = []
		_found, preview = made(one, answer=answered())
		self.assertEqual(preview["lines_from"], "tax_rates")
		self.assertEqual(preview["note"], plans.NOT_TAKEN_OVER)
		(item,) = preview["items"]
		self.assertEqual(item["item_name"], "Total at VAT rate 19 %")
		self.assertEqual(made()[1]["note"], None)

	def test_the_parameters_of_the_rule_reach_the_preview(self):
		preview = made(parameters={"uom": "Unit", "proposal_only": True})[1]
		self.assertEqual((preview["items"][0]["uom"], preview["proposal_only"]), ("Unit", True))
		self.assertFalse(made()[1]["proposal_only"])


def two_rates():
	"""An invoice over 100.00 at 19 % and 50.00 at 7 %."""
	value = document()
	value["lines"] = [line("Paper", net="100.00"), line("Books", net="50.00", rate="7")]
	value["totals"].update(total_net="150.00", total_vat="22.50", total_gross="172.50")
	value["vat_breakdown"] = [
		{"category": "standard", "rate": "19", "taxable_amount": "100.00", "tax_amount": "19.00"},
		{"category": "reduced", "rate": "7", "taxable_amount": "50.00", "tax_amount": "3.50"},
	]
	return value


class TaxRowsTest(TestCase):
	def test_a_document_with_two_rates_reproduces_each_rate_on_the_account_of_that_rate(self):
		_found, preview = made(two_rates(), answer=two_accounts())
		rows = {row["account_head"]: row["tax_amount"] for row in preview["tax_rows"]}
		self.assertEqual(
			rows,
			{
				"1576 - Abziehbare Vorsteuer 19 % - EXT": "19.00",
				"1571 - Abziehbare Vorsteuer 7 % - EXT": "3.50",
			},
		)
		self.assertEqual({row["charge_type"] for row in preview["tax_rows"]}, {"Actual"})
		self.assertTrue(preview["tax_as_printed"])
		self.assertFalse(made()[1]["tax_as_printed"])
		self.assertEqual(preview["expected"], {"net": "150.00", "vat": "22.50", "gross": "172.50"})
		self.assertEqual(preview["blockers"], [])

	def test_items_that_do_not_add_up_to_what_the_document_taxes_at_a_rate_block_the_invoice(self):
		value = two_rates()
		value["lines"][1]["vat_rate"] = "19"
		_found, preview = made(value, answer=two_accounts())
		self.assertIn("vat_breakdown_differs", preview["blockers"])

	def test_a_credit_note_has_its_tax_rows_negative(self):
		value = two_rates()
		value["document"]["type"] = "credit_note"
		_found, preview = made(value, answer=two_accounts())
		self.assertEqual(sorted(row["tax_amount"] for row in preview["tax_rows"]), ["-19.00", "-3.50"])
		self.assertEqual(preview["expected"]["vat"], "-22.50")

	def test_a_document_without_tax_needs_no_row(self):
		value = without_tax()
		_found, preview = made(value, answer=answered("no_tax"), tax_template="none", tax_template_rows=None)
		self.assertEqual((preview["tax_rows"], preview["tax_problem"]), ([], None))
		self.assertEqual(preview["expected"]["vat"], "0.00")

	def test_the_rates_the_document_prints_at_zero_need_no_row(self):
		value = document()
		value["vat_breakdown"].append(
			{"category": "zero", "rate": "0", "taxable_amount": "0.00", "tax_amount": "0.00"}
		)
		_found, preview = made(value)
		self.assertEqual(len(preview["tax_rows"]), 1)


def localised(**more):
	"""The reads of a company set up as ERPNext's German localisation does: templates without rates, and an item tax
	template per rate."""
	return Reads(templates=taxes.LOCALISED, item_templates=taxes.item_templates(taxes.LOCALISED), **more)


class ItemTaxTemplateTest(TestCase):
	def test_a_company_that_carries_its_rates_in_item_tax_templates_gets_the_rows_and_an_item_template_per_rate(
		self,
	):
		_found, preview = made(two_rates(), reads=localised(), answer=two_accounts())
		self.assertEqual(
			[(row["account_head"], row["charge_type"], row["rate"]) for row in preview["tax_rows"]],
			[
				("1576 - Abziehbare Vorsteuer 19 % - EXT", "On Net Total", "0"),
				("1571 - Abziehbare Vorsteuer 7 % - EXT", "On Net Total", "0"),
			],
		)
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %", "7 %"])
		self.assertEqual(preview["expected"], {"net": "150.00", "vat": "22.50", "gross": "172.50"})
		self.assertEqual(
			sorted(preview["tax_by_rate"], key=lambda entry: -Decimal(entry["rate"])),
			[
				{"rate": "19", "printed": "19.00", "worked": "19.00"},
				{"rate": "7", "printed": "3.50", "worked": "3.50"},
			],
		)
		self.assertEqual(preview["blockers"], [])

	def test_a_company_that_carries_its_rates_on_the_rows_sets_no_item_template(self):
		_found, preview = made(two_rates(), answer=two_accounts())
		self.assertEqual({item["item_tax_template"] for item in preview["items"]}, {None})

	def test_where_no_item_template_gives_a_rate_no_draft_with_tax_nil_is_made(self):
		only_nineteen = taxes.item_templates(taxes.LOCALISED)[:1] + taxes.item_templates(taxes.LOCALISED)[2:]
		reads = Reads(templates=taxes.LOCALISED, item_templates=only_nineteen)
		_found, preview = made(two_rates(), reads=reads, answer=two_accounts())
		self.assertEqual(preview["tax_problem"], {"code": "item_tax_template_unknown", "detail": "7"})
		self.assertEqual(preview["tax_rows"], [])

	def test_a_company_with_no_item_templates_at_all_holds_the_invoice_with_the_reason(self):
		reads = Reads(templates=taxes.LOCALISED, item_templates=())
		_found, preview = made(two_rates(), reads=reads, answer=two_accounts())
		self.assertEqual(preview["tax_problem"]["code"], "item_tax_template_unknown")

	def test_what_erpnext_works_out_for_each_rate_stands_beside_what_the_document_prints(self):
		computed = {**TWO_RATES, "by_rate": {"19": "19.00", "7": "3.40"}}
		found, preview = made(two_rates(), reads=localised(computed=computed), answer=two_accounts())
		by_rate = {entry["rate"]: entry for entry in preview["tax_by_rate"]}
		self.assertEqual(by_rate["7"], {"rate": "7", "printed": "3.50", "worked": "3.40"})
		structure = json.loads(found["document_record"])["document"]
		tax = plans.taxes(found, {}, structure, preview["items"], 1, False)
		self.assertEqual([entry.get("worked") for entry in tax.by_rate], [None, None])
		missing = plans.worked_out({"tax_by_rate": [{"rate": "5", "printed": "1.00"}]}, TWO_RATES)
		self.assertEqual(missing["tax_by_rate"], [{"rate": "5", "printed": "1.00", "worked": "0.00"}])


class BlockersTest(TestCase):
	def test_no_record_no_lines_and_held_lines_keep_the_invoice_from_being_made(self):
		self.assertEqual(plans.invoice({}, {})["blockers"], ["record_missing"])
		self.assertEqual(plans.invoice({"document_record": "not json"}, {})["blockers"], ["record_missing"])
		self.assertEqual(
			plans.invoice({"document_record": json.dumps({"document": None})}, {})["blockers"],
			["record_missing"],
		)
		found, _ = made()
		self.assertEqual(plans.invoice({**found, "booked_lines": None}, {})["blockers"], ["no_lines"])
		self.assertEqual(plans.invoice({**found, "booked_lines": "[1]"}, {})["blockers"], ["no_lines"])
		held = json.dumps(
			[{"number": 1, "name": "x", "net": "1.00", "account": None, "held": "line_no_account"}]
		)
		self.assertIn("lines_held", plans.invoice({**found, "booked_lines": held}, {})["blockers"])

	def test_a_charge_of_the_document_and_a_discount_of_a_return_are_not_taken_over(self):
		charged = document()
		charged["totals"].update(charges="5.00")
		self.assertEqual(made(charged)[1]["blockers"], ["document_charge"])
		returned = document(document__type="credit_note")
		returned["totals"].update(allowances="5.00")
		self.assertEqual(made(returned)[1]["blockers"], ["return_discount"])

	def test_a_charge_of_a_document_settled_without_lines_is_in_its_rate_lines(self):
		value = document()
		value["lines"] = []
		value["totals"].update(charges="5.00")
		self.assertEqual(made(value)[1]["blockers"], [])


class OtherActionsTest(TestCase):
	def test_a_duplicate_is_attached_to_the_invoice_that_exists(self):
		found, _ = made(document_route="attach", duplicate_of="PINV-0001")
		preview = plans.attachment(found, {})
		self.assertEqual(
			(preview["kind"], preview["target"], preview["supplier"]), ("duplicate", "PINV-0001", "SUP-0001")
		)
		self.assertEqual(preview["files"][0]["file"], "FILE-1")
		self.assertTrue(preview["record"])

	def test_a_credit_note_of_the_tax_alone_proposes_at_the_invoice_it_names_and_changes_nothing(self):
		preview = plans.attachment(
			{
				"document_route": "propose_tax_change",
				"refunded_invoice": "RE-1",
				"supplier": "SUP-0001",
				"bundle_files": BUNDLE,
			},
			{},
		)
		self.assertEqual(
			(preview["kind"], preview["target"], preview["refunded_invoice"]),
			("tax_change_proposal", None, "RE-1"),
		)
		self.assertIsNone(preview["record"])

	def test_what_is_no_invoice_is_filed_away_with_its_type(self):
		preview = plans.filing(
			{"document_type": "reminder", "bundle_files": BUNDLE, "document_company": COMPANY}, {}
		)
		self.assertEqual((preview["document_type"], preview["files"][0]["name"]), ("reminder", "invoice.pdf"))
		self.assertEqual(plans.filing({}, {})["document_type"], "other")

	def test_a_file_on_a_posted_document_is_filed_away_naming_that_document(self):
		preview = plans.filing(
			{
				"document_type": "invoice",
				"posted_document": "Purchase Invoice ACC-PINV-2026-00001",
				"bundle_files": BUNDLE,
			},
			{},
		)
		self.assertEqual(preview["posted_document"], "Purchase Invoice ACC-PINV-2026-00001")
		self.assertIsNone(plans.filing({}, {})["posted_document"])

	def test_the_bundle_files_are_the_list_of_the_intake(self):
		self.assertEqual(plans.filing({"bundle_files": "{}"}, {})["files"], [])
		self.assertEqual(plans.filing({"bundle_files": "[1]"}, {})["files"], [])

	def test_the_helpers(self):
		self.assertIsNone(plans.money(None))
		self.assertEqual(plans.money(Decimal("1.50")), "1.50")
		self.assertIsNone(plans._decimal("x"))
		self.assertIsNone(plans._decimal("NaN"))
		self.assertEqual(plans._decimal("2"), Decimal(2))
		self.assertEqual(date(2026, 1, 1).isoformat(), "2026-01-01")
		self.assertTrue(consensus.State.SETTLED)


def reverse_charge(country="IE", lines=("100.00",)):
	"""An invoice of a seller in `country` that charges no VAT: every line prints the rate 0 and the category reverse
	charge, as an e-invoice of a reverse charge does."""
	value = document(nets=lines, seller__country=country, seller__vat_id="")
	for each in value["lines"]:
		each.update(vat_rate="0", vat_category="reverse_charge")
	total = sum(Decimal(net) for net in lines)
	value["vat_breakdown"] = [
		{"category": "reverse_charge", "rate": "0", "taxable_amount": f"{total:.2f}", "tax_amount": "0.00"}
	]
	value["totals"].update(total_vat="0.00", total_gross=f"{total:.2f}")
	return value


def earlier_reverse(item="7 %", account="4930 - Office supplies - MH", template="Reverse Charge 13b"):
	from automatisierungsbote.packs.documents.history import HistoryLine

	return tuple(
		HistoryLine(f"PINV-{day}", date(2026, 2, day), account, template, "x", Decimal(10), item)
		for day in (1, 2)
	)


def ruled(case="eu_service_rc", **reads):
	"""The decision of a reverse charge of the case, on a company of the localisation."""
	return made(reverse_charge(), reads=localised(**reads), answer=answered(case))


def charged(country="CH", vat_id="", nets=("80.00",), rate="19"):
	"""An invoice of a foreign seller over lines that prints VAT at the rate."""
	return document(nets=nets, rate=rate, seller__country=country, seller__vat_id=vat_id)


class PrintedTaxOfAReverseChargeTest(TestCase):
	"""A reverse charge whose document shows VAT is held with one reason: who owes that VAT and what the base is are
	for a person to clarify."""

	def held(self, value, case):
		found, preview = made(value, reads=localised(), answer=answered(case))
		return found, preview

	def test_every_reverse_charge_that_prints_vat_is_held_with_the_printed_amounts(self):
		for name, value, case, detail in (
			(
				"third country, own VAT",
				charged(rate="8.1"),
				"third_country_rc",
				"80.00 EUR / 6.48 EUR / 86.48 EUR",
			),
			("third country, 19 %", charged(), "third_country_rc", "80.00 EUR / 15.20 EUR / 95.20 EUR"),
			("EU", charged("IE", "IE1234567T"), "eu_service_rc", "80.00 EUR / 15.20 EUR / 95.20 EUR"),
		):
			with self.subTest(name):
				found, preview = self.held(value, case)
				self.assertEqual(found["tax_case"], case)
				self.assertEqual(
					preview["tax_problem"], {"code": "reverse_charge_vat_printed", "detail": detail}
				)
				self.assertEqual(preview["tax_rows"], [])
				self.assertEqual(len(preview["items"]), 1)
				self.assertNotIn("tax_computed", {key for key, value in found.items() if value})
				self.assertEqual(
					checks.tax_template_known(found, preview).reason.code, "reverse_charge_vat_printed"
				)
				totals = checks.totals_reproduce(found, preview)
				self.assertFalse(totals.passed)
				self.assertEqual(
					(totals.reason.code, totals.reason.detail), ("reverse_charge_vat_printed", detail)
				)
				view = views.describe_invoice(preview)
				self.assertEqual(view.not_evaluated, frozenset({checks.TOTALS}))
				self.assertIn(
					checks.SENTENCES["reverse_charge_vat_printed"], [item.text for item in view.why]
				)

	def test_the_hold_wins_over_a_line_in_doubt_no_draft_and_its_own_reason(self):
		found, preview = made(
			charged(), reads=localised(), answer=answered("third_country_rc", sure="no", candidates="4980")
		)
		self.assertEqual(preview["tax_problem"]["code"], "reverse_charge_vat_printed")
		self.assertEqual(checks.tax_template_known(found, preview).reason.code, "reverse_charge_vat_printed")
		self.assertEqual(checks.totals_reproduce(found, preview).reason.code, "reverse_charge_vat_printed")
		said = [item.text for item in views.describe_invoice(preview).why]
		self.assertIn(checks.SENTENCES["reverse_charge_vat_printed"], said)
		self.assertNotIn(views.LINE_UNCERTAIN, said)
		self.assertEqual(views.account_doubt_sentences(preview), [])
		verdict = checks.accounts_sure(found, preview)
		self.assertEqual(
			(verdict.passed, verdict.reason.code, verdict.reason.detail), (True, "accounts_not_checked", "")
		)

	def test_a_reverse_charge_that_prints_no_vat_is_not_held(self):
		_found, preview = ruled("third_country_rc")
		self.assertIsNone(preview["tax_problem"])
		self.assertEqual(views.describe_invoice(preview).not_evaluated, frozenset())

	def test_a_case_the_fixed_rules_hold_gets_no_second_reason(self):
		value = charged("DE", "DE123456789")
		value["vat_breakdown"][0]["category"] = "reverse_charge"
		found, preview = made(value, reads=localised(), answer=answered("domestic_rc"))
		self.assertEqual(found["hold_reason"], "vat_categories_mixed")
		self.assertIsNone(preview["tax_problem"])
		found, preview = made(charged("IE", "IE1234567T"), reads=localised(), answer=answered("eu_goods"))
		self.assertEqual(found["assignment_reason"], "foreign_goods_domestic_vat")
		self.assertIsNone(preview["tax_problem"])


class ReverseChargeTest(TestCase):
	"""The German rate of a reverse charge lies in the item tax template of each line, never in what the document prints."""

	def test_every_line_gets_the_item_tax_template_of_its_german_rate_and_the_template_keeps_its_rows(self):
		found, preview = ruled(lines=earlier_reverse())
		self.assertEqual(json.loads(found["tax_line_rates"]), [{"line": 1, "rate": "7", "source": "history"}])
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["7 %"])
		self.assertEqual([row["rate"] for row in preview["tax_rows"]], ["0", "0", "0", "0"])
		self.assertEqual(preview["rate_sources"], [{"line": "1", "rate": "7", "source": "history"}])

	def test_without_history_the_standard_rate_is_proposed(self):
		found, preview = ruled()
		self.assertEqual(json.loads(found["tax_line_rates"]), [{"line": 1, "rate": None, "source": "none"}])
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %"])
		self.assertEqual(preview["rate_sources"], [{"line": "1", "rate": "19", "source": "standard"}])

	def test_an_acquisition_and_the_domestic_reverse_charge_take_their_rates_the_same_way(self):
		found, preview = made(reverse_charge(), reads=localised(), answer=answered("eu_goods"))
		self.assertEqual(preview["tax_template"], "Intra-community Acquisition")
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %"])
		value = reverse_charge(country="DE")
		value["seller"]["vat_id"] = "DE123456789"
		found, preview = made(value, reads=localised(), answer=answered("domestic_rc"))
		self.assertEqual((found["tax_case"], preview["tax_template"]), ("domestic_rc", "Reverse Charge 13b"))
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %"])

	def test_a_company_with_rates_on_the_rows_keeps_the_rows_of_the_rate_of_its_lines(self):
		found, preview = made(reverse_charge(), answer=answered("eu_service_rc"))
		self.assertEqual(
			[(row["add_deduct_tax"], row["rate"]) for row in preview["tax_rows"]],
			[("Add", "19"), ("Deduct", "19")],
		)
		self.assertEqual({item["item_tax_template"] for item in preview["items"]}, {None})
		mixed = json.dumps(
			[{"line": 1, "rate": "7", "source": "history"}, {"line": 2, "rate": "19", "source": "history"}]
		)
		two, _ = made(
			reverse_charge(lines=("60.00", "40.00")),
			answer=two_accounts() | {"assignment.tax_case": "eu_service_rc"},
		)
		preview = plans.invoice({**two, "tax_line_rates": mixed}, {})
		self.assertEqual(preview["tax_problem"], {"code": "reverse_charge_rates_mixed", "detail": "19, 7"})
		odd = json.dumps([{"line": 1, "rate": "16", "source": "reading"}])
		self.assertEqual(
			plans.invoice({**found, "tax_line_rates": odd}, {})["tax_problem"],
			{"code": "tax_rate_unknown", "detail": "16"},
		)

	def test_a_rate_no_item_tax_template_gives_holds_the_invoice(self):
		found, _preview = ruled()
		odd = json.dumps([{"line": 1, "rate": "16", "source": "reading"}])
		self.assertEqual(
			plans.invoice({**found, "tax_line_rates": odd}, {})["tax_problem"],
			{"code": "item_tax_template_unknown", "detail": "16"},
		)
		self.assertEqual(
			plans.invoice({**found, "tax_line_rates": None}, {})["rate_sources"],
			[{"line": "1", "rate": "19", "source": "standard"}],
		)


class DocumentDiscountTest(TestCase):
	def test_a_discount_of_a_document_of_several_rates_is_held_because_erpnext_spreads_it_over_every_rate(
		self,
	):
		value = two_rates()
		value["totals"].update(
			allowances="10.00", total_net="140.00", total_vat="20.60", total_gross="160.60"
		)
		value["vat_breakdown"][0].update(taxable_amount="90.00", tax_amount="17.10")
		_found, preview = made(value, answer=two_accounts())
		self.assertIn("document_discount_several_rates", preview["blockers"])
		self.assertIn("document_discount_several_rates", views.BLOCKERS)


def printed(lines, net, vat, gross, rows=None):
	"""A document of the lines with the totals and the one row at 19 % it prints."""
	value = document()
	value["lines"] = lines
	for number, each in enumerate(value["lines"], 1):
		each["position"] = str(number)
	value["totals"].update(total_net=net, total_vat=vat, total_gross=gross)
	value["vat_breakdown"] = rows or [
		{"category": "standard", "rate": "19", "taxable_amount": net, "tax_amount": vat}
	]
	return value


def accounts(*keys, case="domestic"):
	return {
		"assignment.tax_case": case,
		"assignment.lines": [
			{"line": str(number), "account": key, "asset": "no", "reason": "r"}
			for number, key in enumerate(keys, 1)
		],
	}


class LineAmountTest(TestCase):
	"""An item never carries an amount the document does not support."""

	def test_a_line_without_a_net_amount_is_quantity_times_its_net_price(self):
		value = printed([line("Cable", net="", quantity="3", unit_price="2.09")], "6.27", "1.19", "7.46")
		preview = made(value)[1]
		(item,) = preview["items"]
		self.assertEqual((item["qty"], item["rate"], item["amount"]), ("3", "2.09", "6.27"))
		self.assertEqual((preview["blockers"], preview["lines_from"]), ([], "lines"))

	def test_a_quantity_with_a_fraction_is_one_piece_at_its_net_amount_and_says_what_it_printed(self):
		energy = line("Energy", net="250.10", quantity="1250.5", unit_price="0.20")
		energy["unit"] = "kWh"
		preview = made(printed([energy], "250.10", "47.52", "297.62"))[1]
		(item,) = preview["items"]
		self.assertEqual(
			(item["qty"], item["uom"], item["price_list_rate"], item["rate"], item["amount"]),
			("1", "Nos", None, "250.10", "250.10"),
		)
		self.assertEqual(item["description"], "quantity and price as printed: 1250.5 kWh x 0.20")
		self.assertEqual(preview["blockers"], [])

	def test_a_quantity_with_a_fraction_keeps_the_allowance_and_the_charge_it_printed(self):
		cloth = line("Cloth", net="24.00", quantity="2.5", unit_price="10.00", allowance_amount="1.00")
		cloth["unit"] = "MTR"
		(item,) = made(printed([cloth], "24.00", "4.56", "28.56"))[1]["items"]
		self.assertEqual((item["qty"], item["rate"], item["amount"]), ("1", "24.00", "24.00"))
		self.assertEqual(
			item["description"], "quantity and price as printed: 2.5 MTR x 10.00, allowance 1.00"
		)
		cable = line("Cable", net="25.50", quantity="2.5", unit_price="10.00")
		cable.update(unit="MTR", charge_amount="0.50")
		(item,) = made(printed([cable], "25.50", "4.85", "30.35"))[1]["items"]
		self.assertEqual(item["description"], "quantity and price as printed: 2.5 MTR x 10.00, charge 0.50")

	def test_a_quantity_with_a_fraction_and_no_price_keeps_the_quantity_in_the_description(self):
		hours = line("Consulting", net="200.00", quantity="2.5", unit_price="")
		hours["unit"] = "HUR"
		(item,) = made(printed([hours], "200.00", "38.00", "238.00"))[1]["items"]
		self.assertEqual((item["qty"], item["rate"]), ("1", "200.00"))
		self.assertEqual(item["description"], "quantity as printed: 2.5 HUR")

	def test_a_whole_quantity_written_with_decimals_stays_the_quantity(self):
		(item,) = made(
			printed(
				[line("Paper", net="30.00", quantity="3.000", unit_price="10.00")], "30.00", "5.70", "35.70"
			)
		)[1]["items"]
		self.assertEqual((item["qty"], item["rate"], item["description"]), ("3.000", "10.00", ""))

	def test_the_allowance_and_the_charge_of_the_line_count_where_the_net_amount_is_worked_out(self):
		cable = line("Cable", net="", quantity="2", unit_price="10.00", allowance_amount="1.00")
		cable["charge_amount"] = "0.50"
		preview = made(printed([cable], "19.50", "3.71", "23.21"))[1]
		(item,) = preview["items"]
		self.assertEqual(item["amount"], "19.50")
		self.assertEqual(preview["blockers"], [])

	def test_lines_of_one_account_without_amounts_become_one_line_per_rate_at_the_printed_base(self):
		value = printed(
			[line("Fee", net="4.20"), line("Note", net="", unit_price="")], "4.20", "0.80", "5.00"
		)
		preview = made(value, answer=accounts("4930", "4930"))[1]
		self.assertEqual((preview["lines_from"], preview["note"]), ("tax_rates", plans.NOT_TAKEN_OVER))
		(item,) = preview["items"]
		self.assertEqual(
			(item["item_name"], item["qty"], item["amount"], item["vat_rate"], item["expense_account"]),
			("Total at VAT rate 19 %", "1", "4.20", "19", "4930 - Office supplies - MH"),
		)
		self.assertEqual(item["description"], "Fee; Note")
		self.assertEqual(preview["blockers"], [])

	def test_lines_without_amounts_on_different_accounts_hold_the_invoice(self):
		value = printed(
			[line("Fee", net="4.20"), line("Note", net="", unit_price="")], "4.20", "0.80", "5.00"
		)
		preview = made(value, answer=accounts("4930", "4980"))[1]
		self.assertEqual(preview["lines_from"], "lines")
		self.assertIn("line_amount_missing", preview["blockers"])
		self.assertIsNone(preview["items"][1]["amount"])
		self.assertIn("line_amount_missing", views.BLOCKERS)

	def test_a_held_line_is_never_folded_into_a_line_per_rate(self):
		value = printed(
			[line("Fee", net="4.20"), line("Note", net="", unit_price="")], "4.20", "0.80", "5.00"
		)
		preview = made(value, answer=accounts("4930", ""))[1]
		self.assertEqual(preview["lines_from"], "lines")
		self.assertEqual(preview["blockers"], ["lines_held", "line_amount_missing"])

	def test_a_reverse_charge_whose_lines_print_no_amount_takes_the_printed_base(self):
		value = reverse_charge()
		value["lines"][0].update(line_net_amount="", unit_net_price="")
		_found, preview = made(value, reads=localised(), answer=answered("eu_service_rc"))
		(item,) = preview["items"]
		self.assertEqual((item["amount"], preview["lines_from"]), ("100.00", "tax_rates"))
		self.assertEqual(preview["rate_sources"], [{"line": "1", "rate": "19", "source": "standard"}])
		self.assertEqual(preview["blockers"], [])

	def test_a_reverse_charge_whose_lines_have_different_german_rates_keeps_its_lines(self):
		value = reverse_charge(lines=("60.00", "40.00"))
		value["lines"][1].update(line_net_amount="", unit_net_price="")
		found, _preview = made(value, answer=accounts("4930", "4930", case="eu_service_rc"))
		mixed = json.dumps(
			[{"line": 1, "rate": "7", "source": "history"}, {"line": 2, "rate": "19", "source": "history"}]
		)
		preview = plans.invoice({**found, "tax_line_rates": mixed}, {})
		self.assertEqual(preview["lines_from"], "lines")
		self.assertIn("line_amount_missing", preview["blockers"])

	def test_a_line_per_rate_needs_bases_that_add_up_to_the_net_total_and_no_discount_or_charge(self):
		value = printed(
			[line("Fee", net="4.20"), line("Note", net="", unit_price="")], "4.20", "0.80", "5.00"
		)
		found, _preview = made(value, answer=accounts("4930", "4930"))
		structure = record.load(found["document_record"])
		structure["document"]["totals"]["total_net"] = "4.21"
		preview = plans.invoice({**found, "document_record": record.dump(structure)}, {})
		self.assertIn("line_amount_missing", preview["blockers"])
		structure["document"]["totals"].update(total_net="4.20", allowances="1.00")
		preview = plans.invoice({**found, "document_record": record.dump(structure)}, {})
		self.assertIn("line_amount_missing", preview["blockers"])

	def test_the_rows_of_a_line_per_rate_give_a_rate_and_a_base_each_once(self):
		totals = {"total_net": "10.00"}
		row = {"rate": "19", "taxable_amount": "10.00"}
		self.assertEqual(
			plans._rows_of({"vat_breakdown": [row], "totals": totals}), [(Decimal(19), Decimal("10.00"))]
		)
		for rows in ([], [{**row, "rate": ""}], [row, {**row, "taxable_amount": "0.00"}]):
			self.assertIsNone(plans._rows_of({"vat_breakdown": rows, "totals": totals}))
		self.assertIsNone(plans._rows_of({"vat_breakdown": [row], "totals": {}}))


class LineCentsTest(TestCase):
	"""ERPNext keeps every item at cents: the lines reproduce a printed base when their amounts at cents add up to it."""

	def test_lines_of_four_decimals_whose_cents_add_up_to_the_printed_base_are_kept(self):
		value = printed([line("Use", net="10.1234"), line("Data", net="20.4567")], "30.58", "5.81", "36.39")
		preview = made(value, answer=accounts("4930", "4980"))[1]
		self.assertEqual((preview["blockers"], preview["lines_from"]), ([], "lines"))
		self.assertEqual([item["amount"] for item in preview["items"]], ["10.1234", "20.4567"])

	def test_lines_whose_cents_miss_the_printed_base_on_one_account_become_one_line_per_rate(self):
		value = printed([line("Use", net="10.1260"), line("Data", net="20.4560")], "30.58", "5.81", "36.39")
		preview = made(value, answer=accounts("4930", "4930"))[1]
		self.assertEqual(preview["lines_from"], "tax_rates")
		self.assertEqual([item["amount"] for item in preview["items"]], ["30.58"])
		self.assertEqual(preview["blockers"], [])

	def test_lines_whose_cents_miss_the_printed_base_on_several_accounts_hold_the_invoice(self):
		value = printed([line("Use", net="10.1260"), line("Data", net="20.4560")], "30.58", "5.81", "36.39")
		preview = made(value, answer=accounts("4930", "4980"))[1]
		self.assertEqual(preview["blockers"], ["vat_breakdown_differs"])

	def test_a_line_at_exactly_half_a_cent_is_not_taken_as_reproducing_the_base(self):
		value = printed([line("Use", net="10.125"), line("Data", net="20.455")], "30.58", "5.81", "36.39")
		preview = made(value, answer=accounts("4930", "4930"))[1]
		self.assertEqual(preview["lines_from"], "tax_rates")


class LineRateTest(TestCase):
	"""A line without a rate of its own on a document that prints exactly one VAT row takes the rate of that row."""

	def test_a_line_without_a_rate_takes_the_one_rate_the_document_prints_and_says_so(self):
		value = printed([line("Box", net="10.00", rate="")], "10.00", "1.90", "11.90")
		_found, preview = made(value, reads=localised())
		(item,) = preview["items"]
		self.assertEqual((item["vat_rate"], item["item_tax_template"]), ("19", "19 %"))
		self.assertEqual(preview["rate_sources"], [{"line": "1", "rate": "19", "source": "vat_breakdown"}])
		self.assertEqual(preview["blockers"], [])

	def test_a_line_without_a_rate_on_a_document_of_two_rates_takes_none(self):
		value = two_rates()
		value["lines"][1]["vat_rate"] = ""
		_found, preview = made(value, answer=accounts("4930", "4980"))
		self.assertIsNone(preview["items"][1]["vat_rate"])
		self.assertEqual(preview["rate_sources"], [])
		self.assertIn("vat_breakdown_differs", preview["blockers"])


def rounded_per_line(vat="10.54", nets=("18.48", "18.48", "18.48")):
	"""Lines at 19 % that come to 55.44, whose tax is 10.53 on the net total and 10.54 where the seller rounds the tax
	of each line (3.5112 each, 3.51) or works with unrounded prices."""
	net = sum(Decimal(each) for each in nets)
	lines = [line(f"Plan {number}", net=each) for number, each in enumerate(nets, 1)]
	return printed(lines, f"{net:.2f}", vat, f"{net + Decimal(vat):.2f}")


def computed_as_printed(preview):
	"""What ERPNext works out of a preview whose tax row is a fixed amount: the net total and that amount."""
	(row,) = preview["tax_rows"]
	net, tax = Decimal(preview["totals"]["net"]), Decimal(str(row.get("tax_amount") or "0"))
	if row["charge_type"] != "Actual":
		tax = (net * Decimal(row["rate"]) / 100).quantize(Decimal("0.01"))
	return json.dumps(
		{
			"net": f"{net:.2f}",
			"vat": f"{tax:.2f}",
			"gross": f"{net + tax:.2f}",
			"by_rate": {"19": f"{tax:.2f}"},
			"rows": [{"account": row["account_head"], "add_deduct": "Add", "amount": f"{tax:.2f}"}],
		}
	)


class TaxRoundingTest(TestCase):
	"""A seller that rounds the tax of each line, or works it out of unrounded prices, prints a tax a cent or two off
	the net total times the rate. The net total agrees, so the tax is booked as it is printed, in a row of a fixed
	amount, and the draft says so."""

	def decided(self, value, reads=None, **more):
		from automatisierungsbote.core.canonical import freeze
		from automatisierungsbote.packs.documents import checks

		accounts_of = accounts(*["4930"] * len(value["lines"]))
		found, preview = made(value, reads=reads, answer=accounts_of, **more)
		if not preview["blockers"] and len(preview["tax_rows"]) == 1:
			found["tax_computed"] = computed_as_printed(preview)
			preview = plans.invoice(found, {})
		return preview, checks.totals_reproduce(freeze(found), freeze(preview))

	def test_a_tax_a_cent_off_over_several_lines_is_booked_as_printed_and_the_draft_says_so(self):
		preview, totals = self.decided(rounded_per_line())
		(row,) = preview["tax_rows"]
		self.assertEqual(
			(row["charge_type"], row["tax_amount"], row["for_rate"], row.get("rate")),
			("Actual", "10.54", "19", None),
		)
		self.assertEqual(preview["tax_note"], plans.TAX_ROUNDED)
		self.assertIn(plans.TAX_ROUNDED, plans.TEXTS)
		self.assertEqual((preview["tax_as_printed"], preview["tax_included"]), (False, False))
		self.assertEqual(preview["expected"], {"net": "55.44", "vat": "10.54", "gross": "65.98"})
		self.assertEqual((totals.passed, totals.reason.code), (True, "totals_reproduce"))
		self.assertEqual(len(preview["items"]), 3)

	def test_how_far_off_the_tax_may_be_depends_on_the_number_of_lines_and_is_never_above_two_cents(self):
		one, two, three = ("55.44",), ("27.72", "27.72"), ("18.48", "18.48", "18.48")
		six = ("9.24",) * 6
		for nets, vat, taken in (
			(two, "10.54", True),
			(two, "10.52", True),
			(two, "10.55", False),
			(three, "10.55", True),
			(three, "10.51", True),
			(three, "10.56", False),
			(six, "10.55", True),
			(six, "10.56", False),
			(three, "10.53", False),
		):
			with self.subTest(lines=len(nets), vat=vat):
				preview, totals = self.decided(rounded_per_line(vat, nets))
				self.assertEqual(preview["tax_rows"][0]["charge_type"] == "Actual", taken)
				self.assertEqual("tax_note" in preview, taken)
				self.assertEqual(totals.passed, taken or vat == "10.53")
				if not taken and vat != "10.53":
					self.assertEqual(totals.reason.code, "totals_differ")
		held = made(rounded_per_line("10.55", one), answer=accounts("4930"))[1]
		self.assertEqual(held["blockers"], ["record_missing"])
		self.assertEqual(
			[plans.rounding_bound(lines) for lines in (0, 1, 2, 3, 4, 50)],
			[Decimal(cents) / 100 for cents in (1, 1, 1, 2, 2, 2)],
		)

	def test_one_line_a_cent_off_is_booked_from_its_gross_amount_as_before_or_else_as_printed(self):
		included = made(one_cent_off())[1]
		self.assertTrue(included["tax_included"])
		self.assertNotIn("tax_note", included)
		preview, totals = self.decided(printed([line("Plan", net="10.00")], "10.00", "1.91", "11.91"))
		self.assertEqual(preview["tax_rows"][0]["tax_amount"], "1.91")
		self.assertTrue(totals.passed)

	def test_a_credit_note_keeps_its_sign(self):
		value = rounded_per_line()
		value["document"]["type"] = "credit_note"
		preview, _totals = self.decided(value)
		self.assertEqual(preview["tax_rows"][0]["tax_amount"], "-10.54")

	def test_what_is_not_one_domestic_rate_on_the_rows_of_a_template_is_left_as_it_is(self):
		preview, _totals = self.decided(rounded_per_line(), reads=localised())
		self.assertNotIn("tax_note", preview)
		self.assertNotIn("Actual", [row["charge_type"] for row in preview["tax_rows"]])
		self.assertFalse(made(two_rates(), answer=two_accounts())[1].get("tax_note"))
		discounted = rounded_per_line()
		discounted["totals"]["allowances"] = "1.00"
		self.assertNotIn("tax_note", self.decided(discounted)[0])
		row = {"charge_type": "On Net Total", "rate": "19"}
		structure = {"vat_breakdown": [{"rate": "19", "taxable_amount": "55.44", "tax_amount": "10.54"}]}
		items = [{"vat_rate": "19"}] * 3

		def taken(structure=structure, case="domestic", **changes):
			tax = plans.Taxes([dict(row)], Decimal("10.54"))
			for name, value in changes.items():
				setattr(tax, name, value)
			return plans._take_printed_tax(case, structure, items, tax, 1)

		self.assertTrue(taken())
		for case in plans.REVERSE_CHARGE:
			self.assertFalse(taken(case=case))
		for changes in (
			{"problem": ("tax_rate_unknown", "19")},
			{"from_gross": True},
			{"as_printed": True},
			{"rows": []},
			{"rows": [{"charge_type": "Actual"}]},
		):
			self.assertFalse(taken(**changes), changes)
		for change in ({"tax_amount": ""}, {"taxable_amount": ""}, {"rate": "0"}):
			broken = {"vat_breakdown": [structure["vat_breakdown"][0] | change]}
			self.assertFalse(taken(broken), change)
		self.assertFalse(taken({"vat_breakdown": structure["vat_breakdown"] * 2}))

	def test_a_line_of_no_amount_does_not_widen_the_bound(self):
		# 55.44 at 19 % is 10.53; printed 10.55 is two cents off, which three lines would explain
		# but one line of an amount and two of 0.00 do not.
		row = {"charge_type": "On Net Total", "rate": "19"}
		structure = {"vat_breakdown": [{"rate": "19", "taxable_amount": "55.44", "tax_amount": "10.55"}]}

		def taken(amounts):
			items = [{"vat_rate": "19", "amount": amount} for amount in amounts]
			return plans._take_printed_tax(
				"domestic", structure, items, plans.Taxes([dict(row)], Decimal("10.55")), 1
			)

		self.assertFalse(taken(("55.44", "0.00", "0.00")))
		self.assertFalse(taken(("55.44", None, "-0.00")))
		self.assertTrue(taken(("20.00", "20.00", "15.44")))
		# Lines that print no amount, such as those `_per_rate` takes together, still count; only a
		# line of an amount of 0.00 does not.
		self.assertTrue(taken((None, None, None)))


def one_cent_off(**changes):
	"""One line of 32.76 at 19 %, which is 6.2244, printed with the tax 6.23."""
	return printed([line("Plan", net="32.76", **changes)], "32.76", "6.23", "38.99")


class TaxIncludedTest(TestCase):
	"""Where the document prints the tax of its one rate one cent off net times rate, the item carries the gross amount
	and the tax rows are included in it, as ERPNext books a gross amount: it works out the net amount from the gross and
	the tax as the difference, which is the tax the document prints."""

	def test_the_printed_tax_one_cent_off_is_booked_from_the_gross_amount(self):
		_found, preview = made(one_cent_off(), reads=localised())
		(item,) = preview["items"]
		self.assertEqual(
			(item["qty"], item["rate"], item["amount"], item["net_amount"]), ("1", "38.99", "38.99", "32.76")
		)
		self.assertTrue(preview["tax_included"])
		self.assertEqual({row["included_in_print_rate"] for row in preview["tax_rows"]}, {1})
		self.assertFalse(preview["tax_as_printed"])
		self.assertEqual(preview["blockers"], [])

	def test_a_credit_note_keeps_its_sign(self):
		value = one_cent_off()
		value["document"]["type"] = "credit_note"
		(item,) = made(value)[1]["items"]
		self.assertEqual(
			(item["qty"], item["rate"], item["amount"], item["net_amount"]),
			("-1", "38.99", "-38.99", "-32.76"),
		)

	def test_a_tax_that_is_net_times_rate_is_worked_out_as_usual(self):
		preview = made()[1]
		self.assertFalse(preview["tax_included"])
		self.assertNotIn("net_amount", preview["items"][0])
		self.assertNotIn("included_in_print_rate", preview["tax_rows"][0])

	def test_two_cents_off_is_not_taken(self):
		found, _preview = made(one_cent_off())
		structure = record.load(found["document_record"])
		structure["document"]["vat_breakdown"][0]["tax_amount"] = "6.24"
		structure["document"]["totals"].update(total_vat="6.24", total_gross="39.00")
		self.assertFalse(
			plans.invoice({**found, "document_record": record.dump(structure)}, {})["tax_included"]
		)

	def test_a_line_of_several_pieces_is_one_piece_at_the_gross_amount_and_says_what_it_printed(self):
		(item,) = made(one_cent_off(quantity="2", unit_price="16.38"))[1]["items"]
		self.assertEqual((item["qty"], item["rate"], item["price_list_rate"]), ("1", "38.99", None))
		self.assertIn("quantity and price as printed: 2 x 16.38", item["description"])

	def test_only_a_row_and_an_item_that_give_every_amount_are_taken(self):
		taxes = plans.Taxes([{"charge_type": "On Net Total"}], Decimal("6.23"))
		row = {"rate": "19", "taxable_amount": "32.76", "tax_amount": "6.23"}
		item = {"amount": "32.76", "vat_rate": "19", "qty": "1"}
		structure = {"vat_breakdown": [row], "totals": {}}
		self.assertTrue(plans._include_tax("domestic", structure, [dict(item)], taxes, 1))
		for changed in ({"rate": ""}, {"rate": "0"}, {"tax_amount": ""}):
			self.assertFalse(
				plans._include_tax(
					"domestic", {**structure, "vat_breakdown": [row | changed]}, [dict(item)], taxes, 1
				)
			)
		for changed in ({"amount": None}, {"vat_rate": "7"}, {"amount": "32.75"}):
			self.assertFalse(plans._include_tax("domestic", structure, [item | changed], taxes, 1))
		self.assertFalse(
			plans._include_tax("domestic", {**structure, "totals": {"charges": "1.00"}}, [item], taxes, 1)
		)

	def test_a_gross_amount_from_which_the_net_amount_would_not_come_back_is_not_taken(self):
		preview = made(printed([line("Plan", net="10.00")], "10.00", "1.91", "11.91"))[1]
		self.assertFalse(preview["tax_included"])

	def test_several_items_at_the_rate_are_not_taken(self):
		value = printed([line("Plan", net="30.00"), line("Extra", net="2.76")], "32.76", "6.23", "38.99")
		preview = made(value, answer=accounts("4930", "4980"))[1]
		self.assertFalse(preview["tax_included"])

	def test_a_small_amount_whose_worked_out_tax_is_a_cent_off_is_booked_from_its_gross_total_and_stays_a_proposal(
		self,
	):
		from automatisierungsbote.packs.documents import checks
		from automatisierungsbote.tests.test_documents_consensus import small_receipt

		found, preview = made(small_receipt("9.99", line_net="9.99"), reads=localised())
		self.assertEqual(preview["totals"], {"net": "8.39", "vat": "1.60", "gross": "9.99"})
		(item,) = preview["items"]
		self.assertEqual((item["rate"], item["amount"], item["net_amount"]), ("9.99", "9.99", "8.39"))
		self.assertEqual({row["included_in_print_rate"] for row in preview["tax_rows"]}, {1})
		self.assertTrue(preview["tax_included"] and preview["tax_from_gross"])
		self.assertEqual(preview["expected"], preview["totals"])
		self.assertTrue(checks.totals_reproduce(found, preview).passed)
		self.assertEqual(checks.tax_rates_known(found, preview).reason.code, "tax_worked_out_from_gross")

	def test_a_small_amount_whose_tax_is_a_row_of_a_fixed_amount_is_not_booked_from_its_gross_total(self):
		from automatisierungsbote.tests.test_documents_consensus import small_receipt

		_found, preview = made(small_receipt("9.99", line_net="9.99"))
		self.assertFalse(preview["tax_included"])
		(row,) = preview["tax_rows"]
		self.assertEqual((row["charge_type"], row["tax_amount"]), ("Actual", "1.60"))
		self.assertNotIn("included_in_print_rate", row)
		self.assertNotIn("net_amount", preview["items"][0])

	def test_a_document_of_two_rows_or_a_reverse_charge_is_not_taken(self):
		self.assertFalse(made(two_rates(), answer=two_accounts())[1]["tax_included"])
		self.assertFalse(ruled()[1]["tax_included"])
