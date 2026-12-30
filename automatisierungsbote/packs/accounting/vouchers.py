"""The voucher of a preview as the spec that Bankbote books (`bankbote.interface.book_voucher`, documented in
Bankbote's docs/interfaces.md), without Frappe.

Bankbote builds, checks, posts, reconciles and reads back every voucher for a bank row, whether a person books it in
its workbench or a rule of this pack decides; the pack describes its voucher and checks what it decided, and keeps
no builder of its own."""

from collections.abc import Mapping

from automatisierungsbote.packs.accounting.plans import JOURNAL_ENTRY, PAYMENT_ENTRY

SETTLING = {
	"bank.tax_payment": frozenset({"account", "liability"}),
	"bank.liability_payment": frozenset({"liability"}),
}
"""By action, the roles of the lines that pay or refund a tax or a liability: the tax accounts of a payment to the tax
office and the posted liabilities. Bankbote lets such a line book on a tax account of a tax template on the side that
settles it and carry its party on a liability account; the pack's own check of tax lines decides which tax accounts
a rule may name. No other action declares a settlement."""


def _line(line: Mapping[str, object], settling: frozenset[str]) -> dict[str, object]:
	found = {"account": line["account"], "debit": line["debit"], "credit": line["credit"]}
	if line.get("party"):
		found |= {"party_type": line["party_type"], "party": line["party"]}
	if line.get("role") in settling:
		found["settles"] = True
	return found


def spec_of(voucher: Mapping[str, object], action: object = None) -> dict[str, object]:
	"""The spec of a voucher of the pack: a Bank Entry with its lines, a payment to a party with the invoices it
	allocates (those with an amount) and the rest it leaves with the party, or the payment of one invoice. The lines of
	the action's settling roles (SETTLING) declare that they settle their account."""
	common = {"doctype": voucher["doctype"], "bank_transaction": voucher["bank_transaction"]}
	if voucher["doctype"] == JOURNAL_ENTRY:
		return common | {
			"remark": voucher["user_remark"],
			"lines": [_line(line, SETTLING.get(action, frozenset())) for line in voucher["lines"]],
		}
	if "references" in voucher:
		references = [
			{"doctype": item["invoice_doctype"], "name": item["invoice"], "amount": item["allocated_amount"]}
			for item in voucher["references"]
			if item["allocated_amount"]
		]
		unallocated = voucher["unallocated_amount"]
	else:
		references = [
			{
				"doctype": voucher["invoice_doctype"],
				"name": voucher["invoice"],
				"amount": voucher["allocated_amount"],
			}
		]
		unallocated = voucher["paid_amount"] - voucher["allocated_amount"]
	return common | {
		"doctype": PAYMENT_ENTRY,
		"remark": voucher["remarks"],
		"payment_type": voucher["payment_type"],
		"party_type": voucher["party_type"],
		"party": voucher["party"],
		"amount": voucher["paid_amount"],
		"references": references,
		"unallocated": unallocated,
	}
