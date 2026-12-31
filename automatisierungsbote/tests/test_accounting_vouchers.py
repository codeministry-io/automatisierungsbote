"""The voucher of a preview as the spec Bankbote books, and the preview of a company without Bankbote's settings."""

from datetime import date
from decimal import Decimal
from types import MappingProxyType
from unittest import TestCase

from automatisierungsbote.packs.accounting import views
from automatisierungsbote.packs.accounting.plans import (
	needs_bankbote,
	notices_of,
	refused_by_bankbote,
	with_notices,
)
from automatisierungsbote.packs.accounting.vouchers import spec_of

ROW = "ACC-BTN-2027-00001"


class SpecTest(TestCase):
	def test_a_bank_entry_with_its_lines_and_a_party_line(self):
		voucher = {
			"doctype": "Journal Entry",
			"voucher_type": "Bank Entry",
			"bank_transaction": ROW,
			"posting_date": date(2027, 1, 15),
			"user_remark": "Wage tax, Automatisierungsbote",
			"lines": [
				{
					"account": "1741 - Wage tax - EXT",
					"debit": Decimal("120.00"),
					"credit": Decimal(0),
					"party_type": "Supplier",
					"party": "Muster Finanzamt",
					"bank_account": None,
					"role": "liability",
				},
				{
					"account": "1200 - Giro - EXT",
					"debit": Decimal(0),
					"credit": Decimal("120.00"),
					"party_type": None,
					"party": None,
					"bank_account": "Giro - Example Bank",
					"role": "bank",
				},
			],
		}
		self.assertEqual(
			spec_of(voucher, "bank.liability_payment"),
			{
				"doctype": "Journal Entry",
				"bank_transaction": ROW,
				"remark": "Wage tax, Automatisierungsbote",
				"lines": [
					{
						"account": "1741 - Wage tax - EXT",
						"debit": Decimal("120.00"),
						"credit": Decimal(0),
						"party_type": "Supplier",
						"party": "Muster Finanzamt",
						"settles": True,
					},
					{"account": "1200 - Giro - EXT", "debit": Decimal(0), "credit": Decimal("120.00")},
				],
			},
		)

	def test_the_accounts_a_tax_rule_names_settle_and_a_fee_does_not(self):
		voucher = {
			"doctype": "Journal Entry",
			"bank_transaction": ROW,
			"user_remark": "Taxes",
			"lines": [
				{"account": "1780 - VAT - EXT", "debit": Decimal(5), "credit": Decimal(0), "role": "account"},
				{
					"account": "4970 - Fees - EXT",
					"debit": Decimal(1),
					"credit": Decimal(0),
					"role": "fee_expense",
				},
				{"account": "1200 - Giro - EXT", "debit": Decimal(0), "credit": Decimal(6), "role": "bank"},
			],
		}
		self.assertEqual(
			[line.get("settles", False) for line in spec_of(voucher, "bank.tax_payment")["lines"]],
			[True, False, False],
		)

	def test_the_payment_of_one_invoice_leaves_an_overpayment_with_the_party(self):
		voucher = {
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"bank_transaction": ROW,
			"remarks": "Payment of ACC-SINV-2027-00001",
			"party_type": "Customer",
			"party": "Muster GmbH",
			"invoice_doctype": "Sales Invoice",
			"invoice": "ACC-SINV-2027-00001",
			"paid_amount": Decimal("1200.00"),
			"allocated_amount": Decimal("1190.00"),
		}
		self.assertEqual(
			spec_of(voucher),
			{
				"doctype": "Payment Entry",
				"bank_transaction": ROW,
				"remark": "Payment of ACC-SINV-2027-00001",
				"payment_type": "Receive",
				"party_type": "Customer",
				"party": "Muster GmbH",
				"amount": Decimal("1200.00"),
				"references": [
					{"doctype": "Sales Invoice", "name": "ACC-SINV-2027-00001", "amount": Decimal("1190.00")}
				],
				"unallocated": Decimal("10.00"),
			},
		)

	def test_a_payment_to_a_party_names_only_the_invoices_it_gives_an_amount(self):
		voucher = {
			"doctype": "Payment Entry",
			"payment_type": "Pay",
			"bank_transaction": ROW,
			"remarks": "Payment to Muster AG",
			"party_type": "Supplier",
			"party": "Muster AG",
			"paid_amount": Decimal("500.00"),
			"unallocated_amount": Decimal("5.00"),
			"references": [
				{
					"invoice_doctype": "Purchase Invoice",
					"invoice": "ACC-PINV-1",
					"allocated_amount": Decimal("495.00"),
				},
				{
					"invoice_doctype": "Purchase Invoice",
					"invoice": "ACC-PINV-2",
					"allocated_amount": Decimal(0),
				},
			],
		}
		spec = spec_of(voucher)
		self.assertEqual(
			spec["references"],
			[{"doctype": "Purchase Invoice", "name": "ACC-PINV-1", "amount": Decimal("495.00")}],
		)
		self.assertEqual((spec["amount"], spec["unallocated"]), (Decimal("500.00"), Decimal("5.00")))


class NeedsBankboteTest(TestCase):
	def test_a_certain_preview_becomes_not_certain_without_its_voucher(self):
		preview = {
			"action": "bank.fee",
			"status": "certain",
			"reasons": [{"code": "fee_phrase", "params": {}}],
			"voucher": {"doctype": "Journal Entry"},
		}
		found = needs_bankbote(preview)
		self.assertEqual(found["status"], "not certain")
		self.assertIsNone(found["voucher"])
		self.assertEqual(
			found["reasons"],
			[{"code": "fee_phrase", "params": {}}, {"code": "bankbote_missing", "params": {}}],
		)
		self.assertEqual(preview["status"], "certain")

	def test_a_preview_without_reasons_gets_the_reason(self):
		found = needs_bankbote({"status": "not certain", "reasons": None, "voucher": None})
		self.assertEqual(found["reasons"], [{"code": "bankbote_missing", "params": {}}])

	def test_an_action_that_does_not_apply_stays_as_it_is(self):
		preview = {"status": "not applicable", "reasons": [], "voucher": None}
		self.assertEqual(needs_bankbote(preview), preview)


class RefusedByBankboteTest(TestCase):
	def test_a_voucher_bankbote_would_not_post_is_not_certain_with_its_code(self):
		preview = {
			"status": "certain",
			"reasons": [{"code": "fee_phrase", "params": {}}],
			"voucher": {"x": 1},
		}
		found = refused_by_bankbote(preview, "row_held")
		self.assertEqual(found["status"], "not certain")
		self.assertEqual(
			found["reasons"][-1], {"code": "bankbote_refused", "params": {"refusal": "row_held"}}
		)
		self.assertEqual(found["voucher"], {"x": 1})
		self.assertEqual(
			refused_by_bankbote({"status": "certain", "reasons": None}, "x")["reasons"],
			[{"code": "bankbote_refused", "params": {"refusal": "x"}}],
		)


class NoticesOfBankboteTest(TestCase):
	"""Bankbote books the voucher and says something about it: the proposal stays as certain as it was, and the person
	reads the sentence."""

	NOTICE = MappingProxyType(
		{"code": "vat_not_transferred", "message": "The output tax is not transferred."}
	)

	def test_each_notice_is_a_reason_that_only_adds_a_note(self):
		preview = {
			"status": "certain",
			"reasons": [{"code": "fee_phrase", "params": {}}],
			"voucher": {"x": 1},
		}
		found = with_notices(preview, notices_of({"ok": True, "notices": [self.NOTICE]}))
		self.assertEqual((found["status"], found["voucher"]), ("certain", {"x": 1}))
		self.assertEqual(
			found["reasons"][1:],
			[{"code": "bankbote_notice", "params": {"notice": "The output tax is not transferred."}}],
		)
		self.assertEqual(views.reason_state("bankbote_notice"), "info")

	def test_without_a_notice_the_preview_is_the_same(self):
		preview = {"status": "certain", "reasons": [], "voucher": {"x": 1}}
		for answer in ({"ok": True}, {"ok": True, "notices": None}, {"ok": True, "notices": []}):
			with self.subTest(answer=answer):
				self.assertEqual(with_notices(preview, notices_of(answer)), preview)

	def test_a_notice_in_another_shape_is_shown_and_not_swallowed(self):
		for notice, text in (({"code": "new_code"}, "new_code"), ("a text", "a text")):
			with self.subTest(notice=notice):
				self.assertEqual(notices_of({"notices": [notice]}), (text,))
		self.assertEqual(notices_of({"notices": "a text"}), ("a text",))
