"""How the accounting pack shows its decisions: the bank row, the voucher of a preview as a bookkeeper writes it, a
sentence for every reason code, and a plain title for every check, as the pack registers them."""

import re
from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import (
	Formatter,
	Found,
	Link,
	Money,
	Reference,
	Sentence,
	Term,
	VoucherView,
	number_text,
	render,
	text,
)
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting import labels, views
from automatisierungsbote.packs.accounting.actions import ACTIONS
from automatisierungsbote.packs.accounting.actions.fee import build_fee
from automatisierungsbote.packs.accounting.actions.invoice_payment import build_invoice_payment
from automatisierungsbote.packs.accounting.checks import ACTION_CHECKS, CHECKS
from automatisierungsbote.packs.accounting.results import Code
from automatisierungsbote.tests.accounting_data import BANK_IBAN, CUSTOMER_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import PARAMETERS, SALES, SETTINGS, context

FORMATTER = Formatter(number=lambda value: number_text(value))
NAMES = {"Customer": "Example Customer GmbH", "Supplier": "Example Supplier AG", "Employee": "Erika Example"}


def find(reference: Reference) -> Found | None:
	"""A site that knows a party of each type by the names `10004` and `HR-EMP-00011`, the sales invoice
	`ANLP-10004-002` and the purchase invoice with the supplier's number `RE-77`."""
	for doctype, field in reference.places:
		if doctype in NAMES and reference.value in ("10004", "HR-EMP-00011", "Example Customer"):
			return Found(doctype, reference.value, reference.value, NAMES[doctype])
		if (doctype, field, reference.value.upper()) == ("Sales Invoice", "name", "ANLP-10004-002"):
			return Found(doctype, "ANLP-10004-002", "ANLP-10004-002")
		if (doctype, field, reference.value.upper()) == ("Purchase Invoice", "bill_no", "RE-77"):
			return Found(doctype, "ACC-PINV-2026-00001", "RE-77")
	return None


SITE = Formatter(number=lambda value: number_text(value), find=find, currency="EUR")


def on_site(value) -> str:
	return text(value, SITE)


FEE_PARAMETERS = PARAMETERS | {"codes": ("805",), "max_amount": Decimal(50)}
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def said(value) -> str:
	return text(value, FORMATTER)


def row_facts(**changes) -> dict:
	facts = {
		"bank_transaction": "ACC-BTN-0001",
		"bank_account": "Giro - EX",
		"company": "Example Trading GmbH",
		"booking_date": date(2026, 11, 27),
		"direction": "withdrawal",
		"amount": Decimal("12.9"),
		"currency": "EUR",
		"counterparty_name": "Example Bank",
		"counterparty_iban": BANK_IBAN,
		"description": "Account fee 11/2026",
		"counterparty_is_own_account": False,
	}
	return {key: value for key, value in (facts | changes).items() if value is not None}


class PhrasesTest(TestCase):
	def test_every_reason_code_of_the_pack_has_a_sentence(self):
		self.assertEqual(sorted(set(Code) - views.PHRASES.keys()), [])
		for code in Code:
			with self.subTest(code=code):
				self.assertIsInstance(views.sentence(code.value, {}), Sentence)

	def test_every_variant_is_of_a_code_of_the_pack_and_keeps_to_its_parameters(self):
		for (code, key, _value), template in views.VARIANTS.items():
			with self.subTest(code=code, key=key):
				self.assertIn(code, set(Code))
				self.assertTrue(template.strip())

	def test_the_sentences_of_the_examples(self):
		self.assertEqual(said(views.sentence("bank_fee", {"by": "text"})), "The text names a bank fee.")
		self.assertEqual(
			said(views.sentence("counterparty_is_own_bank", {"by": "name"})),
			"The counterparty is the account's own bank (by name).",
		)
		self.assertEqual(
			said(views.sentence("partial_payment", {"amount": "500.00", "outstanding": "1190.00"})),
			"Less than the outstanding amount: 500.00 of 1,190.00.",
		)

	def test_parameters_are_shown_by_their_kind(self):
		self.assertEqual(
			said(views.sentence("date_before_start", {"date": "2026-11-27", "start": "2027-01-01"})),
			"The row of 2026-11-27 is before the start date, 2027-01-01.",
		)
		self.assertEqual(
			said(views.sentence("field_unknown", {"field": "bank_transaction_code,text"})),
			"Not known: Bank transaction code, Description.",
		)
		self.assertEqual(
			said(views.sentence("setting_invalid", {"setting": "transit_account,odd_one"})),
			"A setting is missing or not valid: Transit account in Bankbote's Reconciliation Settings, odd_one.",
		)
		self.assertEqual(
			said(views.sentence("direction_does_not_fit", {"kind": "sales", "amount": "-5"})),
			"The payment of a sales invoice comes in, but this row goes out.",
		)
		self.assertEqual(
			said(views.sentence("several_invoices_named", {"numbers": "RE-1,RE-2"})),
			"The text names several open invoices: RE-1, RE-2.",
		)
		self.assertEqual(
			said(views.sentence("currency_mismatch", {"row": "USD", "invoice": "EUR"})),
			"The currency of the row, USD, is not the currency of the invoice, EUR.",
		)
		self.assertEqual(
			said(views.sentence("voucher_unbalanced", {"debit": "5", "credit": "4"})),
			"The voucher does not balance: debit 5.00, credit 4.00.",
		)
		self.assertEqual(said(views.sentence("voucher_unbalanced", {})), "The voucher does not balance.")
		self.assertEqual(views.sentence("amount_known", {"amount": "n/a"}).values, {"amount": "n/a"})
		self.assertEqual(views.sentence("date_before_start", {"date": "soon"}).values, {"date": "soon"})
		self.assertEqual(views.sentence("invoice_number_found", {"kind": "rent"}).values["kind"], "rent")

	def test_a_party_in_a_reason_is_shown_with_its_name(self):
		sentence = views.sentence("counterparty_iban_not_of_party", {"party": "10004"})
		self.assertEqual(sentence.values["party"], Reference("10004", views.PARTY_PLACES, titled=True))
		self.assertEqual(
			on_site(sentence), "The counterparty's IBAN is not an IBAN of Example Customer GmbH (10004)."
		)
		self.assertEqual(said(sentence), "The counterparty's IBAN is not an IBAN of 10004.")
		self.assertEqual(views.sentence("counterparty_iban_of_party", {"party": ""}).values["party"], "")

	def test_the_party_another_bank_account_belongs_to(self):
		sentence = views.sentence(
			"counterparty_iban_of_other_party", {"party_type": "Supplier", "party": "70001"}
		)
		self.assertEqual(sentence.values["party"], Reference("70001", (("Supplier", "name"),), titled=True))
		self.assertEqual(
			said(sentence),
			"The counterparty's IBAN is recorded for another party, 70001, so the payment is not posted for "
			"this one.",
		)
		self.assertEqual(
			said(views.sentence("counterparty_iban_of_no_other_party", {})),
			"The counterparty's IBAN is recorded for no other party.",
		)

	def test_an_invoice_in_a_reason_is_shown_as_erpnext_names_it(self):
		found = views.sentence("invoice_number_found", {"numbers": "anlp-10004-002", "kind": "sales"})
		self.assertEqual(
			found.values["numbers"], (Reference("anlp-10004-002", (("Sales Invoice", "name"),)),)
		)
		self.assertEqual(on_site(found), "The text names the sales invoice ANLP-10004-002.")
		purchase = views.sentence("invoice_number_found", {"numbers": "re-77", "kind": "purchase"})
		self.assertEqual(
			purchase.values["numbers"], (Reference("re-77", (("Purchase Invoice", "bill_no"),)),)
		)
		self.assertEqual(on_site(purchase), "The text names the purchase invoice RE-77.")
		several = views.sentence("several_invoices_named", {"numbers": "anlp-10004-002,re-77,x-1"})
		self.assertEqual(
			on_site(several), "The text names several open invoices: ANLP-10004-002, RE-77, x-1."
		)
		self.assertEqual(several.values["numbers"][2].places, views.INVOICE_PLACES)
		self.assertEqual(
			on_site(views.sentence("named_invoice_not_open", {"number": "re-77"})),
			"The invoice RE-77 that the text names is not open.",
		)
		self.assertEqual(views.sentence("named_invoice_not_open", {"number": ""}).values["number"], "")
		self.assertEqual(views.sentence("currency_mismatch", {"invoice": "eur"}).values["invoice"], "eur")

	def test_an_amount_in_a_reason_carries_the_currency_of_its_document(self):
		sentence = views.sentence("amount_equals_outstanding", {"amount": "1190.00"})
		self.assertEqual(sentence.values["amount"], Money(Decimal("1190.00")))
		self.assertEqual(on_site(sentence), "The amount equals the outstanding amount, 1,190.00 EUR.")
		self.assertEqual(
			on_site(views.explain_check("amount_above_cap", "amount=6000.00; cap=5000")),
			"The amount 6,000.00 EUR is above the limit for automatic posting, 5,000.00 EUR.",
		)

	def test_a_code_the_pack_does_not_have_has_no_sentence(self):
		self.assertIsNone(views.sentence("no_such_code", {}))
		self.assertIsNone(views.explain_check("check_error", ""))

	def test_the_sentence_of_a_check_result_from_its_detail(self):
		self.assertEqual(
			said(views.explain_check("amount_above_cap", "amount=6000.00; cap=5000")),
			"The amount 6,000.00 is above the limit for automatic posting, 5,000.00.",
		)
		self.assertEqual(
			said(views.explain_check("reconciled_elsewhere", "reserved=True; vouchers=0")),
			"A voucher is reserved for the row already.",
		)
		self.assertEqual(
			said(views.explain_check("reconciled_elsewhere", "reserved=False; vouchers=2")),
			"2 vouchers are linked to the row already.",
		)
		self.assertEqual(said(views.explain_comparison("other_accounts")), "Other accounts were posted.")

	def test_the_detail_of_a_check_result(self):
		self.assertEqual(views.parse_detail("a=1; b=x; y; c"), {"a": "1", "b": "x; y; c"})
		self.assertEqual(
			views.parse_detail("party=Example; Sons; amount=5"), {"party": "Example; Sons", "amount": "5"}
		)
		self.assertEqual(views.parse_detail(""), {})
		self.assertEqual(views.parse_detail(None), {})
		self.assertEqual(views.parse_detail("no pairs"), {})


class RowTest(TestCase):
	def test_the_headline_of_a_bank_row(self):
		view = views.describe_row(row_facts())
		self.assertEqual(
			said(view.headline),
			"Withdrawal of 12.90 EUR on 2026-11-27, Example Bank: Account fee 11/2026",
		)
		self.assertEqual(
			said(views.describe_row(row_facts(direction="deposit", counterparty_name=None)).headline),
			"Deposit of 12.90 EUR on 2026-11-27: Account fee 11/2026",
		)
		self.assertEqual(
			said(views.describe_row(row_facts(description=None, booking_date=None)).headline),
			"Withdrawal of 12.90 EUR, Example Bank",
		)
		self.assertEqual(
			said(
				views.describe_row(row_facts(amount=None, counterparty_name=None, description=None)).headline
			),
			"Bank Transaction ACC-BTN-0001 of 2026-11-27",
		)
		self.assertEqual(
			said(views.describe_row({"bank_transaction": "ACC-BTN-0002"}).headline),
			"Bank Transaction ACC-BTN-0002",
		)

	def test_a_long_text_is_shortened_in_the_headline_but_not_in_the_table(self):
		long = "Payment " + "word " * 40
		view = views.describe_row(row_facts(description=long))
		self.assertTrue(said(view.headline).endswith("…"))
		self.assertEqual({item.label: item.value for item in view.rows}["Description"], long.strip())

	def test_the_table_shows_what_is_known_with_the_iban_in_full(self):
		view = views.describe_row(row_facts(reference="RF-1"))
		rows = {item.label: said(item.value) for item in view.rows}
		self.assertEqual(
			list(rows),
			[
				"Booking date",
				"Amount",
				"Bank Account",
				"Counterparty name",
				"Counterparty IBAN",
				"Description",
				"Reference",
			],
		)
		self.assertEqual(rows["Amount"], "12.90 EUR (outgoing)")
		self.assertEqual(rows["Counterparty IBAN"], BANK_IBAN)
		self.assertEqual(
			{item.label: item.value for item in view.rows}["Bank Account"],
			Link("Bank Account", "Giro - EX"),
		)
		self.assertEqual(view.unknown, ())

	def test_what_is_not_known_is_named(self):
		view = views.describe_row(row_facts(counterparty_iban=None, counterparty_name=None, direction=None))
		self.assertEqual(view.unknown, ("Counterparty name", "Counterparty IBAN", "Reference"))
		self.assertEqual(
			{item.label: item.value for item in view.rows}["Amount"], Money(Decimal("12.9"), "EUR")
		)
		self.assertEqual(
			views.describe_row({}).unknown,
			("Booking date", "Amount", "Counterparty name", "Counterparty IBAN", "Description", "Reference"),
		)

	def test_the_summary_for_the_list(self):
		summary = views.describe_row(row_facts()).summary
		self.assertEqual(
			(summary.day, summary.amount, summary.party, summary.text),
			(
				date(2026, 11, 27),
				Money(Decimal("-12.9"), "EUR"),
				"Example Bank",
				"Account fee 11/2026",
			),
		)
		deposit = views.describe_row(row_facts(direction="deposit", description=None)).summary
		self.assertEqual((deposit.amount, deposit.text), (Money(Decimal("12.9"), "EUR"), None))
		self.assertEqual(
			views.describe_row(row_facts(direction=None)).summary.amount, Money(Decimal("12.9"), "EUR")
		)


class ProposalTest(TestCase):
	def test_each_reason_says_whether_it_speaks_for_or_against_the_proposal(self):
		fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
		view = views.describe_proposal(build_fee(context(fee), FEE_PARAMETERS))
		self.assertEqual(set(view.why_states), {"passed"})
		reasons = [
			{"code": code, "params": {}}
			for code in (
				"partial_payment",
				"proposal_only",
				"counterparty_iban_not_of_party",
				"amount_known",
				"odd",
			)
		]
		self.assertEqual(
			views.describe_proposal({"reasons": reasons}).why_states,
			("failed", "info", "failed", "passed", "failed"),
		)
		self.assertEqual(views.reason_state("invoice_number_found"), "passed")

	def test_a_label_says_what_confirming_it_does(self):
		view = views.describe_label({"label": "fee"})
		self.assertEqual(
			[said(item) for item in view.why],
			[
				"Confirming posts nothing: a label only names the kind of the row. Post the row by hand, then "
				"reject this proposal."
			],
		)
		self.assertEqual(view.why_states, ("info",))

	def test_a_bank_fee(self):
		fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
		view = views.describe_proposal(build_fee(context(fee), FEE_PARAMETERS))
		self.assertEqual(said(view.headline), "Proposed: bank fee, Bank charges against Giro account")
		self.assertEqual(said(view.what), "bank fee, Bank charges against Giro account")
		voucher = view.voucher
		self.assertEqual(said(voucher.title), "Journal Entry, Bank Entry")
		self.assertEqual(
			[(said(line.account), said(line.debit), said(line.credit)) for line in voucher.lines],
			[("Bank charges", "7.50 EUR", ""), ("Giro account", "", "7.50 EUR")],
		)
		self.assertEqual([said(item) for item in voucher.totals], ["7.50 EUR", "7.50 EUR"])
		self.assertEqual(
			{item.label: said(item.value) for item in voucher.rows},
			{"Posting date": "2027-01-11", "Reference": "row-1"},
		)
		self.assertIn("Bank Transaction row-1", voucher.remark)
		self.assertEqual(
			[said(item) for item in view.why],
			[
				"The bank transaction code names a bank fee.",
				"The counterparty is the account's own bank (by IBAN).",
			],
		)
		self.assertEqual(view.not_evaluated, frozenset())

	def test_the_payment_of_a_sales_invoice(self):
		deposit = row(amount=Decimal("1190.00"), text="Payment RE-2027-0001", counterparty_iban=CUSTOMER_IBAN)
		view = views.describe_proposal(build_invoice_payment(context(deposit, invoices=(SALES,)), PARAMETERS))
		self.assertEqual(
			said(view.headline),
			"Proposed: payment received from Example Customer for RE-2027-0001, 1,190.00 EUR",
		)
		self.assertEqual(
			on_site(view.headline),
			"Proposed: payment received from Example Customer GmbH (Example Customer) for RE-2027-0001, "
			"1,190.00 EUR",
		)
		rows = {item.label: item.value for item in view.voucher.rows}
		self.assertEqual(said(view.voucher.title), "Payment Entry")
		self.assertEqual(said(rows["Payment type"]), "Payment received")
		self.assertEqual(
			rows["Customer"], Reference("Example Customer", (("Customer", "name"),), titled=True)
		)
		self.assertEqual(on_site(rows["Customer"]), "Example Customer GmbH (Example Customer)")
		self.assertEqual(rows["Invoice paid"], Link("Sales Invoice", "RE-2027-0001"))
		self.assertEqual(said(rows["Allocated amount"]), "1,190.00 EUR")
		self.assertEqual(view.voucher.lines, ())

	def test_a_payment_made(self):
		preview = {
			"voucher": {
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"party": "Example Supplier",
				"invoice": "INV-77",
				"paid_amount": Decimal("80"),
				"currency": "EUR",
			}
		}
		view = views.describe_proposal(preview)
		self.assertEqual(said(view.headline), "Proposed: payment to Example Supplier for INV-77, 80.00 EUR")
		self.assertEqual(
			{item.label: said(item.value) for item in view.voucher.rows},
			{
				"Payment type": "Payment made",
				"Party of the payment": "Example Supplier",
				"Paid amount": "80.00 EUR",
			},
		)
		self.assertEqual(
			{item.label: item.value for item in view.voucher.rows}["Party of the payment"],
			Reference("Example Supplier", views.PARTY_PLACES, titled=True),
		)

	def test_a_partial_payment_is_no_voucher_and_says_why(self):
		deposit = row(amount=Decimal("500.00"), text="Payment RE-2027-0001", counterparty_iban=CUSTOMER_IBAN)
		view = views.describe_proposal(build_invoice_payment(context(deposit, invoices=(SALES,)), PARAMETERS))
		self.assertIsNone(view.voucher)
		self.assertEqual(
			said(view.headline),
			"No voucher is proposed, because the posting is not certain: "
			"Less than the outstanding amount: 500.00 of 1,190.00.",
		)
		self.assertEqual(
			view.not_evaluated,
			frozenset({"bank.voucher_balances", "bank.no_tax_line", "bank.counterparty_not_other_party"}),
		)

	def test_without_an_iban_reason_the_party_check_is_not_evaluated_either(self):
		other = row(amount=Decimal("-7.50"), text="Something else")
		view = views.describe_proposal(build_fee(context(other), FEE_PARAMETERS))
		self.assertEqual(
			said(view.headline),
			"No voucher is proposed, because the row is no case of this action: "
			"Neither the bank transaction code nor the text names a bank fee or interest.",
		)
		self.assertEqual(
			view.not_evaluated,
			frozenset(
				{
					"bank.voucher_balances",
					"bank.no_tax_line",
					"bank.counterparty_not_other_party",
					"bank.counterparty_of_party",
				}
			),
		)

	def test_a_setting_that_is_missing_is_why_there_is_no_voucher(self):
		fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
		preview = build_fee(context(fee, settings=replace(SETTINGS, fee_expense_account="")), FEE_PARAMETERS)
		self.assertEqual(
			said(views.describe_proposal(preview).headline),
			"No voucher is proposed, because the posting is not certain: "
			"A setting is missing or not valid: Bank fee account in Bankbote's Reconciliation Settings.",
		)

	def test_a_preview_without_reasons_or_with_unknown_codes(self):
		self.assertEqual(said(views.describe_proposal({}).headline), "No voucher is proposed.")
		view = views.describe_proposal(
			{"status": "odd", "reasons": [{"code": "made_up", "params": None}, "not a reason"]}
		)
		self.assertEqual(said(view.headline), "No voucher is proposed: Reason code made_up.")
		self.assertEqual([said(item) for item in view.why], ["Reason code made_up."])
		self.assertEqual(views.describe_proposal({"reasons": "text"}).why, ())

	def test_the_other_journal_entries_and_an_unknown_voucher(self):
		lines = [
			{"account": "Transit", "debit": Decimal(5), "credit": Decimal(0)},
			{"account": "Giro account", "debit": Decimal(0), "credit": Decimal(5)},
			{"account": "Giro account", "debit": Decimal(0), "credit": Decimal(0)},
			"not a line",
		]
		journal = {"doctype": "Journal Entry", "lines": lines, "currency": "EUR"}
		for action, expected in (
			(
				"bank.transfer_leg",
				"Proposed: transfer between own accounts, Transit against Giro account",
			),
			(
				"bank.liability_payment",
				"Proposed: payment of liabilities, Transit against Giro account",
			),
			("bank.interest", "Proposed: interest, Transit against Giro account"),
			("other.action", "Proposed: Journal Entry, Transit against Giro account"),
		):
			with self.subTest(action=action):
				view = views.describe_proposal({"action": action, "voucher": journal})
				self.assertEqual(said(view.headline), expected)
		self.assertEqual(len(views.describe_proposal({"voucher": journal}).voucher.lines), 3)
		self.assertEqual(
			views.describe_proposal({"voucher": {"doctype": "Journal Entry", "lines": "x"}}).voucher.lines, ()
		)
		odd = views.describe_proposal({"voucher": {"doctype": "Expense Claim"}})
		self.assertEqual((said(odd.headline), odd.voucher), ("Proposed: Expense Claim", None))
		self.assertEqual(said(odd.what), "Expense Claim")

	def test_a_party_on_a_line_is_shown_with_its_name(self):
		lines = [
			{
				"account": "Net wages",
				"debit": Decimal(5),
				"credit": Decimal(0),
				"party_type": "Employee",
				"party": "HR-EMP-00011",
			},
			{"account": "Giro account", "debit": Decimal(0), "credit": Decimal(5), "party": "10004"},
		]
		view = views.describe_proposal(
			{"voucher": {"doctype": "Journal Entry", "lines": lines, "currency": "EUR"}}
		)
		parties = [line.party for line in view.voucher.lines]
		self.assertEqual(
			parties,
			[
				Reference("HR-EMP-00011", (("Employee", "name"),), titled=True),
				Reference("10004", views.PARTY_PLACES, titled=True),
			],
		)
		self.assertEqual(
			[on_site(party) for party in parties],
			["Erika Example (HR-EMP-00011)", "Example Customer GmbH (10004)"],
		)

	def test_a_label(self):
		view = views.describe_label({"label": "fee"})
		self.assertEqual(said(view.headline), "Proposed: only a label; the model reads the row as a bank fee")
		self.assertEqual(
			[said(item) for item in view.why],
			[
				"Confirming posts nothing: a label only names the kind of the row. Post the row by hand, then "
				"reject this proposal."
			],
		)
		self.assertEqual(
			said(views.describe_label({"label": None}).headline),
			"Proposed: only a label, but the model gave no kind that can be used",
		)
		self.assertEqual(set(views.LABEL_KINDS), set(labels.KINDS))


class PostedVoucherTest(TestCase):
	def test_a_posted_voucher_is_shown_as_a_proposed_one(self):
		journal = {
			"doctype": "Journal Entry",
			"voucher_type": "Bank Entry",
			"posting_date": date(2027, 1, 11),
			"currency": "EUR",
			"lines": [
				{"account": "Bank charges", "debit": Decimal("7.50"), "credit": Decimal(0)},
				{"account": "Giro account", "debit": Decimal(0), "credit": Decimal("7.50")},
			],
		}
		view = views.describe_voucher(journal)
		self.assertIsInstance(view, VoucherView)
		self.assertEqual(said(view.title), "Journal Entry, Bank Entry")
		self.assertEqual([said(line.account) for line in view.lines], ["Bank charges", "Giro account"])
		self.assertIsNone(views.describe_voucher({"doctype": "Expense Claim"}))
		self.assertIsNone(views.describe_voucher("not a voucher"))


class RegisteredTest(TestCase):
	def test_the_pack_registers_its_views(self):
		registry = build([accounting])
		self.assertIs(registry.trigger(accounting.TRIGGER).describe, views.describe_row)
		for name in ACTIONS:
			with self.subTest(action=name):
				action = registry.action(name)
				self.assertIs(action.describe, views.describe_proposal)
				self.assertEqual(action.summary, views.SUMMARIES[name])
		self.assertIs(registry.action(labels.LABEL).describe, views.describe_label)
		self.assertEqual(registry.action(labels.LABEL).summary, views.SUMMARIES[labels.LABEL])
		self.assertEqual(sorted(views.SUMMARIES), sorted((*ACTIONS, labels.LABEL)))
		self.assertIs(registry.comparer(accounting.COMPARER).explain, views.explain_comparison)

	def test_every_check_has_a_title_and_explains_its_reasons(self):
		checks = (*CHECKS, *ACTION_CHECKS)
		self.assertEqual(sorted(check.name for check in checks), sorted(views.TITLES))
		for check in checks:
			with self.subTest(check=check.name):
				self.assertEqual(check.title, views.TITLES[check.name])
				self.assertIs(check.explain, views.explain_check)


class TextsTest(TestCase):
	def test_every_text_of_the_views_is_listed_for_the_translation(self):
		for template in (
			*views.PHRASES.values(),
			*views.VARIANTS.values(),
			*views.TITLES.values(),
			*views.SUMMARIES.values(),
		):
			with self.subTest(text=template):
				self.assertIn(template, views.TEXTS)
		self.assertFalse(set(views.ERPNEXT_TERMS) - {"Bank Account"} & set(views.TEXTS))

	def test_a_placeholder_of_a_sentence_is_named(self):
		for template in views.TEXTS:
			with self.subTest(text=template):
				self.assertNotIn("{}", template)
				self.assertNotRegex(template, r"\{\d")

	def test_a_rendered_sentence_never_shows_a_placeholder(self):
		for template in views.TEXTS:
			with self.subTest(text=template):
				values = {name: Term("x") for name in PLACEHOLDER.findall(template)}
				self.assertNotIn("{", render(Sentence(template, values), FORMATTER))


class PartyPaymentViewTest(TestCase):
	"""A payment to the party of the counterparty: several invoices, a payment on account, and why one waits."""

	def test_a_payment_of_several_invoices(self):
		from automatisierungsbote.tests.test_accounting_party_payment import build

		view = views.describe_proposal(build())
		self.assertEqual(
			said(view.headline),
			"Proposed: payment to Supplier One for ACC-PINV-2027-00077, ACC-PINV-2027-00078, 100.00 EUR",
		)
		rows = [(item.label, item.value) for item in view.voucher.rows]
		self.assertEqual(
			[value for label, value in rows if label == "Invoice paid"],
			[
				Link("Purchase Invoice", "ACC-PINV-2027-00077"),
				Link("Purchase Invoice", "ACC-PINV-2027-00078"),
			],
		)
		self.assertNotIn("Paid on account", dict(rows))
		self.assertEqual(
			[said(item) for item in view.why],
			[
				"The counterparty's account belongs to Supplier One in the master data.",
				"The text names the open invoices INV 77/2026, INV 78/2026, outstanding 100.00.",
			],
		)

	def test_a_payment_on_account(self):
		preview = {
			"action": "bank.party_payment",
			"voucher": {
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"party_type": "Customer",
				"party": "Example Customer",
				"paid_amount": Decimal("80"),
				"currency": "EUR",
				"references": [],
				"unallocated_amount": Decimal("80"),
			},
		}
		view = views.describe_proposal(preview)
		self.assertEqual(
			said(view.headline), "Proposed: payment received from Example Customer on account, 80.00 EUR"
		)
		self.assertEqual(
			said({item.label: item.value for item in view.voucher.rows}["Paid on account"]), "80.00 EUR"
		)
		pay = preview["voucher"] | {"payment_type": "Pay"}
		self.assertEqual(
			said(views.describe_proposal({"voucher": pay}).headline),
			"Proposed: payment to Example Customer on account, 80.00 EUR",
		)

	def test_a_payment_that_waits_for_its_invoice_says_so(self):
		from automatisierungsbote.tests.test_accounting_party_payment import PAYMENT, build

		view = views.describe_proposal(build(replace(PAYMENT, amount=Decimal("-12.34"), text=None)))
		self.assertIsNone(view.voucher)
		self.assertEqual(
			said(view.headline),
			"No voucher is proposed, because the posting is not certain: The payment of 12.34 to or from Supplier One "
			"goes on account, without an invoice; it waits for its invoice unless the rule allows a payment on account.",
		)
		self.assertEqual(
			view.not_evaluated,
			frozenset(
				{
					"bank.voucher_balances",
					"bank.no_tax_line",
					"bank.counterparty_of_party",
					"bank.counterparty_not_other_party",
					"bank.party_active",
					"bank.invoice_window",
				}
			),
		)


class SeveralInvoicesSentenceTest(TestCase):
	def test_the_sentence_names_the_invoices_it_counts_and_how_it_chose_them(self):
		"""The workbench offers the invoices of the row's direction and currency within a window of dates; the
		sentence names the invoices it means and the same limits, so that the two never contradict each other."""
		sentence = views.PHRASES[Code.SEVERAL_INVOICES_FIT]
		for part in ("{numbers}", "currency and direction of the row", "within the days the rule allows"):
			with self.subTest(part=part):
				self.assertIn(part, sentence)
