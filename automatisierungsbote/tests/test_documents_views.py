"""What a person reads of a decision of the documents pack: the document, the draft invoice with its supplier, number,
dates, totals, items with account and amount and tax rows, what is attached where, and what is wrong. Rendered as the
site renders it, with the texts in English. Every text is listed for translation."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.display import Formatter, Link, Money, Reference, Sentence, Term, render, text
from automatisierungsbote.packs.documents import chain, consensus, line_accounts, plans, site_values, views
from automatisierungsbote.tests import documents_taxes as taxes
from automatisierungsbote.tests.test_documents_chain import Reads, answered
from automatisierungsbote.tests.test_documents_consensus import document
from automatisierungsbote.tests.test_documents_line_accounts import GOODS
from automatisierungsbote.tests.test_documents_plans import (
	TWO_RATES,
	chain_template,
	localised,
	made,
	two_accounts,
	two_rates,
	without_tax,
)

F = Formatter()


def read(value):
	return text(value, F)


def rows(view):
	return {row.label: read(row.value) for row in view.voucher.rows}


def reverse_charge_computed(name):
	"""What ERPNext works out for a reverse charge of 100.00 at 19 % on the template `name` of `documents_taxes`."""
	import json

	template = next(item for item in taxes.TEMPLATES if item.name == name)
	adds = next(row.account for row in template.rows if row.add_deduct == "Add" and row.rate == 19)
	deducts = next(row.account for row in template.rows if row.add_deduct == "Deduct" and row.rate == 19)
	return json.dumps(
		{
			"net": "100.00",
			"vat": "0.00",
			"gross": "100.00",
			"by_rate": {},
			"rows": [
				{"account": adds, "add_deduct": "Add", "amount": "19.00"},
				{"account": deducts, "add_deduct": "Deduct", "amount": "19.00"},
			],
		}
	)


class InvoiceViewTest(TestCase):
	def test_a_person_reads_the_supplier_the_number_the_dates_the_totals_and_each_line_with_account_and_amount(
		self,
	):
		_found, preview = made()
		view = views.describe_invoice(preview)
		self.assertEqual(render(view.what, F), "purchase invoice RE-2026-0042 of SUP-0001 for 119.00 EUR")
		shown = rows(view)
		self.assertEqual(
			(
				shown["Supplier"],
				shown["Supplier invoice number"],
				shown["Supplier invoice date"],
				shown["Posting date"],
			),
			("SUP-0001", "RE-2026-0042", "2026-03-02", "2026-03-02"),
		)
		self.assertEqual(
			(shown["Net total"], shown["Total tax"], shown["Grand total"], shown["Currency"]),
			("100.00 EUR", "19.00 EUR", "119.00 EUR", "EUR"),
		)
		self.assertEqual(shown["Tax case"], "Domestic input tax")
		self.assertEqual(shown["Tax template"], "Domestic Input Tax")
		item, tax, payable = view.voucher.lines
		self.assertEqual(
			(read(item.account), read(item.debit), read(item.credit), read(item.party)),
			("4930 - Office supplies - MH", "100.00 EUR", "", "SUP-0001"),
		)
		self.assertEqual(
			(read(payable.account), read(payable.debit), read(payable.credit), read(payable.party)),
			("payable account of the supplier", "", "119.00 EUR", "SUP-0001"),
		)
		self.assertEqual(
			(read(tax.account), read(tax.debit)), ("1576 - Abziehbare Vorsteuer 19 % - EXT", "19.00 EUR")
		)
		self.assertEqual(read(view.voucher.title), "Purchase invoice (draft)")
		self.assertEqual(
			[render(item, F) for item in view.why],
			[
				"Tax at 19 %: the document prints 19.00 EUR, ERPNext works out 19.00 EUR.",
				"The original invoice.pdf and the record of the document are attached to the invoice.",
			],
		)
		self.assertEqual(view.why_states, ("info", "info"))

	def test_a_credit_note_shows_its_amounts_on_the_credit_side(self):
		_found, preview = made(document(document__type="credit_note"))
		item, tax, payable = views.describe_invoice(preview).voucher.lines
		self.assertEqual((read(item.debit), read(item.credit)), ("", "100.00 EUR"))
		self.assertEqual((read(tax.debit), read(tax.credit)), ("", "19.00 EUR"))
		self.assertEqual((read(payable.debit), read(payable.credit)), ("119.00 EUR", ""))

	def test_an_item_whose_tax_is_included_shows_the_net_amount_on_its_account(self):
		preview = {
			"items": [{"amount": "38.99", "net_amount": "32.76", "expense_account": "4930"}],
			"currency": "EUR",
		}
		(item,) = views.describe_invoice(preview).voucher.lines
		self.assertEqual(read(item.debit), "32.76 EUR")

	def test_a_reverse_charge_shows_the_tax_it_adds_and_the_tax_it_deducts(self):
		value = without_tax()
		found, _ = made(value)
		found |= chain_template("eu_service_rc") | {
			"tax_computed": reverse_charge_computed("Reverse Charge 13b")
		}
		view = views.describe_invoice(plans.invoice(found, {}))
		_item, add, deduct, payable = view.voucher.lines
		self.assertEqual((read(add.debit), read(add.credit)), ("19.00 EUR", ""))
		self.assertEqual((read(deduct.debit), read(deduct.credit)), ("", "19.00 EUR"))
		self.assertEqual((read(payable.debit), read(payable.credit)), ("", "100.00 EUR"))

	def test_the_tax_of_each_rate_and_the_item_tax_template_of_its_items_are_told(self):
		_found, preview = made(two_rates(), reads=localised(), answer=two_accounts())
		view = views.describe_invoice(preview)
		told = [render(sentence, F) for sentence in view.why]
		self.assertIn("Tax at 19 %: the document prints 19.00 EUR, ERPNext works out 19.00 EUR.", told)
		self.assertIn("Tax at 7 %: the document prints 3.50 EUR, ERPNext works out 3.50 EUR.", told)
		self.assertIn("The items at 7 % get the item tax template 7 %.", told)
		differing = {**preview, "tax_by_rate": [{"rate": "7", "printed": "3.60", "worked": "3.50"}]}
		self.assertIn("failed", views.describe_invoice(differing).why_states)

	def test_a_document_with_two_rates_shows_a_tax_row_for_each(self):
		_found, preview = made(two_rates(), answer=two_accounts())
		view = views.describe_invoice(preview)
		self.assertEqual(len(view.voucher.lines), 5)
		self.assertEqual(rows(view)["Grand total"], "172.50 EUR")
		self.assert_balanced(view)

	def test_where_the_rates_lie_in_item_tax_templates_each_tax_account_shows_the_tax_it_gets(self):
		_found, preview = made(two_rates(), reads=localised(computed=TWO_RATES), answer=two_accounts())
		view = views.describe_invoice(preview)
		taxes = {
			read(line.account): read(line.debit)
			for line in view.voucher.lines
			if "Vorsteuer" in read(line.account)
		}
		self.assertEqual(
			taxes,
			{
				"1576 - Abziehbare Vorsteuer 19 % - EXT": "19.00 EUR",
				"1571 - Abziehbare Vorsteuer 7 % - EXT": "3.50 EUR",
			},
		)
		self.assertNotIn("0.00 EUR", [read(line.debit) for line in view.voucher.lines])
		self.assertEqual(read(view.voucher.lines[-1].credit), "172.50 EUR")
		self.assert_balanced(view)

	def test_a_reverse_charge_where_the_rates_lie_in_item_tax_templates_adds_and_deducts_its_tax(self):
		found, _ = made(without_tax(), reads=localised())
		template = site_values.identify(taxes.LOCALISED).templates["eu_service_rc"]
		found |= {
			"tax_case": "eu_service_rc",
			"tax_template": template.name,
			"tax_template_rows": chain._rows_json(template),
			"tax_item_templates": chain._item_templates_json(template, taxes.item_templates(taxes.LOCALISED)),
			"tax_template_missing": None,
			"tax_computed": reverse_charge_computed(template.name),
		}
		preview = plans.invoice(found, {})
		for stored in (preview, freeze(preview)):
			with self.subTest(frozen=stored is not preview):
				view = views.describe_invoice(stored)
				amounts = sorted(
					(read(line.debit), read(line.credit))
					for line in view.voucher.lines
					if "13b" in read(line.account)
				)
				self.assertEqual(amounts, [("", "19.00 EUR"), ("19.00 EUR", "")])
				self.assert_balanced(view)

	def test_a_decision_recorded_before_the_tax_of_each_account_shows_its_tax_rows_as_they_were(self):
		preview = {
			"currency": "EUR",
			"expected": {"net": "100.00", "gross": "119.00"},
			"tax_rows": [
				{"account_head": "1576", "rate": "19", "add_deduct_tax": "Add"},
				{"account_head": "1577", "tax_amount": "-5.00", "add_deduct_tax": "Add"},
			],
		}
		_payable, rate, negative = (
			views.describe_invoice(preview).voucher.lines[-1],
			*views.describe_invoice(preview).voucher.lines[:2],
		)
		self.assertEqual((read(rate.debit), read(rate.credit)), ("19.00 EUR", ""))
		self.assertEqual((read(negative.debit), read(negative.credit)), ("", "5.00 EUR"))

	def assert_balanced(self, view) -> None:
		def total(side: str) -> Decimal:
			return sum(
				(
					getattr(line, side).amount
					for line in view.voucher.lines
					if getattr(line, side) is not None
				),
				Decimal(0),
			)

		self.assertEqual(total("debit"), total("credit"))

	def test_an_unknown_supplier_is_shown_with_the_name_and_the_vat_id_to_enter(self):
		_found, preview = made()
		preview = {**preview, "supplier": None}
		view = views.describe_invoice(preview)
		self.assertIn("an unknown supplier", render(view.what, F))
		self.assertIn(
			"The supplier to make: Example Supplier GmbH (VAT ID DE123456789).",
			[render(item, F) for item in view.why],
		)
		self.assertEqual(view.why_states[0], "failed")

	def test_a_supplier_without_a_record_is_shown_as_not_stated(self):
		view = views.describe_invoice({"supplier": None, "record": None, "blockers": [], "items": []})
		self.assertIn(
			"The supplier to make: not stated (VAT ID not stated).", [render(item, F) for item in view.why]
		)
		self.assertEqual(view.voucher.lines, ())

	def test_what_stops_the_invoice_and_what_is_wrong_with_the_tax_is_said_in_words(self):
		_found, preview = made(tax_template_missing="eu_goods", tax_template=None, tax_template_rows=None)
		preview = {
			**preview,
			"blockers": ["lines_held", "odd_code"],
			"proposal_only": True,
			"note": plans.NOT_TAKEN_OVER,
			"tax_note": plans.TAX_ROUNDED,
		}
		said = [render(item, F) for item in views.describe_invoice(preview).why]
		self.assertIn("No invoice can be made: a line has no account", said)
		self.assertIn("No invoice can be made: odd_code", said)
		self.assertTrue(any("tax case eu_goods" in line for line in said))
		self.assertIn("This rule only proposes: a person confirms what it makes.", said)
		self.assertIn(plans.NOT_TAKEN_OVER, said)
		self.assertIn(plans.TAX_ROUNDED, said)

	def test_each_line_whose_account_needs_a_person_is_named_with_the_account_of_the_draft_and_why(self):
		_found, preview = made(answer=answered(sure="no", candidates="4980"))
		view = views.describe_invoice(preview)
		said = [render(item, F) for item in view.why]
		name = preview["account_doubts"][0]["name"]
		self.assertIn(
			f"Line 1 ({name}): the model is not sure of the account. The draft takes 4930 - Office supplies - MH; "
			"the model also weighed 4980 - Hosting and services - MH. Check the account of this line.",
			said,
		)
		self.assertEqual(
			view.why_states[said.index(next(line for line in said if line.startswith("Line 1")))], "failed"
		)
		(item, *_rest) = view.voucher.lines
		self.assertEqual(read(item.account), "4930 - Office supplies - MH")

	def test_a_line_on_the_default_expense_account_says_why_the_answer_gave_none(self):
		_found, preview = made(reads=Reads(default_account=GOODS.name), answer=answered(account="9999"))
		said = [render(item, F) for item in views.describe_invoice(preview).why]
		name = preview["account_doubts"][0]["name"]
		self.assertIn(
			f"Line 1 ({name}): the model gave no usable account (an account that is not offered). The draft takes "
			"the default expense account of the company, 3300 - Goods purchased - MH. Check the account of this line.",
			said,
		)

	def test_a_line_in_doubt_without_the_accounts_weighed_or_a_known_reason_says_what_there_is(self):
		doubts = [
			{"line": 2, "name": None, "account": None, "doubt": "line_account_uncertain", "candidates": []},
			{
				"line": 3,
				"name": "Fee",
				"account": "4900",
				"doubt": "line_default_account",
				"reason": "odd_code",
			},
		]
		said = [render(item, F) for item in views.describe_invoice({"account_doubts": doubts}).why]
		self.assertIn(
			"Line 2 (not stated): the model is not sure of the account. The draft takes not stated; the model also "
			"weighed no other account. Check the account of this line.",
			said,
		)
		self.assertIn(
			"Line 3 (Fee): the model gave no usable account (odd_code). The draft takes the default expense account "
			"of the company, 4900. Check the account of this line.",
			said,
		)
		self.assertEqual(set(views.UNUSABLE), set(line_accounts.DEFAULT_FOR))

	def test_a_line_the_models_answered_differently_names_what_each_model_said(self):
		doubts = [
			{
				"line": 1,
				"name": "Paper",
				"account": "4930 - Office supplies - MH",
				"doubt": "line_models_differ",
				"candidates": ["4980 - Hosting and services - MH"],
				"models": [
					{"model": "1", "account": "4930 - Office supplies - MH", "sure": True},
					{"model": "2", "account": "", "sure": False},
					{"model": "3", "account": "4980", "sure": True},
					"x",
				],
			}
		]
		view = views.describe_invoice({"supplier": "SUP-0001", "account_doubts": doubts})
		said = [render(item, F) for item in view.why]
		self.assertEqual(
			said,
			[
				"Line 1 (Paper): the models answered differently. The draft takes 4930 - Office supplies - MH; also "
				"weighed: 4980 - Hosting and services - MH. Check the account of this line.",
				"Line 1: the model of the company answered 4930 - Office supplies - MH (sure).",
				"Line 1: the second model answered no account (not sure).",
				"Line 1: the second model answered 4980 (sure).",
			],
		)
		self.assertEqual(view.why_states, ("failed",) * 4)

	def test_a_preview_without_amounts_or_dates_says_what_it_can(self):
		view = views.describe_invoice(
			{"items": [{"expense_account": None, "amount": None}], "tax_rows": [{"account_head": "x"}]}
		)
		self.assertEqual(
			render(view.what, F), "purchase invoice no number of an unknown supplier for not stated"
		)
		(item, tax) = view.voucher.lines
		self.assertEqual((read(item.account), read(item.debit), read(tax.debit)), ("not stated", "", ""))


class OtherViewsTest(TestCase):
	def test_an_attachment_names_the_invoice_it_is_added_to_and_the_files(self):
		found, _ = made(document_route="attach", duplicate_of="PINV-1")
		view = views.describe_attachment(plans.attachment(found, {}))
		self.assertEqual(render(view.what, F), "the document attached to the invoice PINV-1")
		self.assertEqual(
			[render(item, F) for item in view.why],
			[
				"The files invoice.pdf and the record of the document are added to the invoice as files of its own; nothing of the invoice is changed."
			],
		)
		self.assertIsNone(view.voucher)

	def test_a_credit_note_of_the_tax_alone_names_the_invoice_and_changes_nothing(self):
		found, _ = made(document_route="propose_tax_change", refunded_invoice="RE-1")
		view = views.describe_attachment(plans.attachment(found, {}))
		self.assertIn("invoice RE-1 of SUP-0001", render(view.what, F))
		self.assertEqual(len(view.why), 2)
		self.assertEqual(
			render(views.describe_attachment({"kind": "duplicate"}).what, F),
			"the document attached to the invoice not stated",
		)

	def test_what_is_no_invoice_is_filed_away_with_its_type(self):
		view = views.describe_filing(
			plans.filing(
				{
					"document_type": "reminder",
					"bundle_files": '[{"file":"F","name":"mahnung.pdf","role":"document"}]',
				},
				{},
			)
		)
		self.assertEqual(render(view.what, F), "the document filed away: it is a Reminder, not an invoice")
		self.assertEqual(
			[render(item, F) for item in view.why],
			["The files mahnung.pdf are moved out of the intake; nothing is booked."],
		)
		odd = views.describe_filing({"document_type": "weird", "files": []})
		self.assertIn("Other", render(odd.what, F))
		self.assertIn("no file", render(odd.why[0], F))

	def test_the_document_a_decision_is_about_is_read_in_words_with_what_becomes_of_it(self):
		found, _ = made()
		found |= {"intake_file_name": "rechnung.pdf"}
		view = views.describe_document(found)
		self.assertEqual(render(view.headline, F), "Document rechnung.pdf")
		shown = {row.label: read(row.value) for row in view.rows}
		self.assertEqual(shown["Type of the document"], "Invoice")
		self.assertEqual(shown["Total with VAT"], "119.00 EUR")
		self.assertEqual(shown["What becomes of the document"], "Book as a purchase invoice")
		self.assertEqual(view.unknown, ())
		self.assertEqual(
			(view.summary.day, read(view.summary.amount), view.summary.text),
			(date(2026, 3, 2), "119.00 EUR", "RE-2026-0042"),
		)

	def test_a_document_that_is_held_says_why_and_what_is_not_known(self):
		view = views.describe_document({"document_route": "hold", "hold_reason": "readings_disagree"})
		shown = {row.label: read(row.value) for row in view.rows}
		self.assertEqual(
			shown["Why the document is held for a person"],
			"The readings contradict each other in a core field",
		)
		self.assertEqual(shown["What becomes of the document"], "Hold for a person")
		self.assertEqual(len(view.unknown), 4)
		self.assertEqual(render(view.headline, F), "Document not stated")

	def test_a_hold_for_a_reading_reason_names_the_field_or_the_check_the_record_gives(self):
		cases = {
			"core_field_weak": (
				"totals.amount_due",
				"A core value is given by too few readings: totals.amount_due",
			),
			"readings_unusable": (
				"text: not_checkable.net_plus_vat_eq_gross; pages: not_checkable.net_plus_vat_eq_gross",
				"No reading passes its checks: text: not_checkable.net_plus_vat_eq_gross; "
				"pages: not_checkable.net_plus_vat_eq_gross",
			),
		}
		for code, (detail, expected) in cases.items():
			with self.subTest(code=code):
				facts = {
					"document_route": "hold",
					"hold_reason": code,
					"document_record": json.dumps({"reason": {"code": code, "detail": detail}}),
				}
				self.assertEqual(
					views.hold_reason(facts),
					Sentence(
						views.HOLD_DETAIL, {"reason": Term(views.READING_REASONS[code]), "detail": detail}
					),
				)
				shown = {row.label: read(row.value) for row in views.describe_document(facts).rows}
				self.assertEqual(shown["Why the document is held for a person"], expected)

	def test_a_document_that_is_no_invoice_but_asks_for_a_payment_says_so(self):
		shown = views.hold_reason({"hold_reason": chain.PAYMENT_ASKED})
		self.assertEqual(shown, Term(views.PAYMENT_ASKED_TEXT))
		self.assertIn(views.PAYMENT_ASKED_TEXT, views.TEXTS)

	def test_a_hold_without_a_detail_or_of_another_kind_shows_what_there_is(self):
		record = json.dumps({"reason": {"code": "core_field_weak", "detail": ""}})
		other = json.dumps({"reason": {"code": "readings_disagree", "detail": "x"}})
		cases = (
			(
				{"hold_reason": "core_field_weak", "document_record": record},
				Term(views.READING_REASONS["core_field_weak"]),
			),
			(
				{"hold_reason": "core_field_weak", "document_record": other},
				Term(views.READING_REASONS["core_field_weak"]),
			),
			(
				{"hold_reason": "core_field_weak", "document_record": "not json"},
				Term(views.READING_REASONS["core_field_weak"]),
			),
			(
				{"hold_reason": "core_field_weak", "document_record": "[]"},
				Term(views.READING_REASONS["core_field_weak"]),
			),
			({"hold_reason": "seat_unclear", "document_record": record}, "seat_unclear"),
			({"document_record": record}, None),
		)
		for facts, expected in cases:
			with self.subTest(facts=facts):
				self.assertEqual(views.hold_reason(facts), expected)
		self.assertEqual(set(views.READING_REASONS), set(consensus.REASONS))
		self.assertIn(views.HOLD_DETAIL, views.TEXTS)
		self.assertTrue(set(views.READING_REASONS.values()) <= set(views.TEXTS))

	def test_a_document_read_from_its_page_images_alone_says_so(self):
		facts = {"document_route": "book", "document_record": json.dumps({"data_source": "page_images"})}
		shown = {row.label: read(row.value) for row in views.describe_document(facts).rows}
		self.assertEqual(shown[views.READ_ROW], views.IMAGES_ALONE)
		self.assertIn(views.READ_ROW, views.TEXTS)
		self.assertIn(views.IMAGES_ALONE, views.TEXTS)
		for record in (json.dumps({"data_source": "readings"}), "not json", None):
			with self.subTest(record=record):
				plain = views.describe_document({"document_route": "book", "document_record": record})
				self.assertNotIn(views.READ_ROW, [row.label for row in plain.rows])

	def test_an_einvoice_whose_page_could_not_be_compared_says_why(self):
		gap = {"code": consensus.CROSS_CHECK_NOT_MADE, "field": "readings", "detail": "reading_kind_missing"}
		record = {"data_source": "einvoice", "observations": [gap]}
		facts = {"document_route": "book", "document_record": json.dumps(record)}
		shown = {row.label: read(row.value) for row in views.describe_document(facts).rows}
		self.assertEqual(
			shown[views.READ_ROW],
			views.CROSS_CHECK_GAP.format(reason=views.READING_REASONS[consensus.READING_KIND_MISSING]),
		)
		self.assertIn(views.CROSS_CHECK_GAP, views.TEXTS)
		for observations in ([], [{"code": consensus.PAGE_DIFFERS, "field": "document.number"}], "none"):
			with self.subTest(observations=observations):
				record = {"data_source": "einvoice", "observations": observations}
				plain = views.describe_document(
					{"document_route": "book", "document_record": json.dumps(record)}
				)
				self.assertNotIn(views.READ_ROW, [row.label for row in plain.rows])
		unknown = {"data_source": "einvoice", "observations": [dict(gap, detail="something_else")]}
		shown = views.describe_document({"document_route": "book", "document_record": json.dumps(unknown)})
		self.assertEqual(
			{row.label: read(row.value) for row in shown.rows}[views.READ_ROW],
			views.CROSS_CHECK_GAP.format(reason="something_else"),
		)

	def test_the_reason_the_engine_gave_for_the_failed_readings_is_named_as_well(self):
		gap = {
			"code": consensus.CROSS_CHECK_NOT_MADE,
			"field": "readings",
			"detail": "no_reading; model_provider_unavailable: text",
		}
		record = {"data_source": "einvoice", "observations": [gap]}
		facts = {"document_route": "book", "document_record": json.dumps(record)}
		shown = {row.label: read(row.value) for row in views.describe_document(facts).rows}
		self.assertEqual(
			shown[views.READ_ROW],
			views.CROSS_CHECK_GAP_MODEL.format(
				reason=views.READING_REASONS[consensus.NO_READING], model="model_provider_unavailable: text"
			),
		)
		self.assertIn(views.CROSS_CHECK_GAP_MODEL, views.TEXTS)

	def test_a_document_that_came_through_the_upload_queue_links_its_entry(self):
		view = views.describe_document({"document_route": "hold", "queue_entry": "a1b2c3"})
		row = next(row for row in view.rows if row.label == "Entry of the upload queue")
		self.assertEqual(row.value, Reference("a1b2c3", (("Attachment Queue", "name"),)))
		plain = views.describe_document({"document_route": "hold"})
		self.assertNotIn("Entry of the upload queue", [row.label for row in plain.rows])

	def test_a_document_that_moved_to_the_company_it_is_addressed_to_says_where_it_started_and_where_it_is(
		self,
	):
		facts = {"document_route": "book", "routed_from": "A GmbH", "document_company": "B GmbH"}
		view = views.describe_document(facts)
		row = next(row for row in view.rows if row.label == "Company of the document")
		self.assertEqual(read(row.value), "Uploaded for A GmbH, addressed to B GmbH.")

	def test_a_document_addressed_to_a_company_that_cannot_evaluate_it_says_so(self):
		facts = {"document_route": "hold", "routed_company": "B GmbH", "document_company": "A GmbH"}
		row = next(
			row for row in views.describe_document(facts).rows if row.label == "Company of the document"
		)
		self.assertEqual(
			read(row.value), "Addressed to B GmbH, which cannot evaluate it, so it stays with A GmbH."
		)

	def test_a_document_addressed_to_several_companies_names_them(self):
		facts = {
			"document_route": "hold",
			"hold_reason": "addressee_ambiguous",
			"routing_candidates": "B GmbH, C GmbH",
		}
		shown = {row.label: read(row.value) for row in views.describe_document(facts).rows}
		self.assertEqual(shown["Companies the document may be addressed to"], "B GmbH, C GmbH")
		self.assertNotIn("Company of the document", shown)

	def test_every_route_and_type_has_its_word_and_every_text_is_listed(self):
		self.assertEqual(set(views.ROUTE_TERMS), {route.value for route in chain.Route})
		self.assertEqual(len(views.TEXTS), len(set(views.TEXTS)))
		self.assertTrue({views.TITLE, views.WHAT_INVOICE, *views.CASES.values()} <= set(views.TEXTS))

	def test_the_helpers_read_what_the_preview_gives(self):
		self.assertIsNone(views._amount("x"))
		self.assertIsNone(views._amount("NaN"))
		self.assertEqual(views._money("2", "EUR"), Money(Decimal(2), "EUR"))
		self.assertIsNone(views._day("soon"))
		self.assertEqual(views._day(date(2026, 1, 2)), date(2026, 1, 2))
		self.assertIsNone(views._term("x", {}))
		self.assertEqual(views._supplier({"supplier": "S"}), Link("Supplier", "S"))
		self.assertEqual(views._supplier({}), Term("an unknown supplier"))
