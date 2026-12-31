"""How the accounting pack shows a person its decisions: the bank row, the voucher of a preview as a bookkeeper writes
it, every reason code of the pack as a sentence, and a plain title for each check.

Pure: everything is built from the facts and the preview a decision stored, as values of `core.display`, with English
source texts that the site translates and fills in. The names of ERPNext's own document types (`ERPNEXT_TERMS`) are
translated by ERPNext. A party and an invoice are references that the site looks up as the decision is shown, so that
a party reads with its name and an invoice as ERPNext names it; an amount of a reason comes without its currency and
reads with the currency of the row."""

import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation

from automatisierungsbote.core.display import (
	DocumentView,
	Line,
	Link,
	Money,
	ProposalView,
	Reference,
	Row,
	Sentence,
	Summary,
	Term,
	VoucherView,
	shorten,
)
from automatisierungsbote.packs.accounting import labels
from automatisierungsbote.packs.accounting.actions import DECLARED, candidate_choice, tax_payment
from automatisierungsbote.packs.accounting.actions.candidate_choice import CANDIDATE_CHOICE
from automatisierungsbote.packs.accounting.actions.party_payment import PARTY_PAYMENT
from automatisierungsbote.packs.accounting.plans import JOURNAL_ENTRY, PAYMENT_ENTRY
from automatisierungsbote.packs.accounting.reading import KNOWN_AS as KNOWN_AS_CHOICES
from automatisierungsbote.packs.accounting.results import Code, Status

HEADLINE_TEXT = 80
"""The most characters of the row's text in the headline; the table shows all of it."""
SUMMARY_TEXT = 60
"""The most characters of the row's text in the list of decisions."""

PHRASES: Mapping[Code, str] = {
	Code.FIELD_UNKNOWN: "Not known: {field}.",
	Code.FIELD_INVALID: "Cannot be read: {field}.",
	Code.SETTING_INVALID: "A setting is missing or not valid: {setting}.",
	Code.TEXT_NOT_SEARCHED: "A text of the row is too long to search for invoice numbers (more than {limit} "
	"characters, or more work than the matcher may take), so its numbers are not known.",
	Code.BANKBOTE_REFUSED: "Bankbote would not post this voucher now ({refusal}); a person decides.",
	Code.BANKBOTE_NOTICE: "Bankbote says of this voucher: {notice}",
	Code.BANKBOTE_MISSING: "The accounting pack needs Bankbote with enabled Reconciliation Settings of the company: "
	"they hold the transit account, the fee account, the transfer window and the patterns of invoice numbers, and "
	"Bankbote posts every voucher.",
	Code.AMOUNT_KNOWN: "The amount is {amount}.",
	Code.AMOUNT_CONFLICT: "The amount {amount} does not fit the deposit and withdrawal of the row.",
	Code.AMOUNT_ZERO: "The amount of the row is zero.",
	Code.OWN_ACCOUNT_UNKNOWN: "The bank account {account} is not an own bank account of the company.",
	Code.CURRENCY_MISMATCH: "The currency of the row, {row}, does not fit.",
	Code.DIRECTION_DOES_NOT_FIT: "The direction of the row does not fit what is posted.",
	Code.COUNTERPARTY_NOT_OWN_ACCOUNT: "The counterparty is not an own bank account of the company.",
	Code.COUNTERPARTY_IS_SAME_ACCOUNT: "The counterparty is the same bank account, {account}.",
	Code.SEVERAL_OWN_ACCOUNTS_WITH_IBAN: "{count} own bank accounts have the counterparty's IBAN.",
	Code.COUNTERPARTY_IS_OWN_ACCOUNT: "The counterparty is the own bank account {account}.",
	Code.NOT_A_SERVICE_TRANSFER: "The row is no transfer of the payment service.",
	Code.SERVICE_TRANSFER_EVENT: "The row is a transfer of the payment service.",
	Code.TRANSFER_PAIRED: "The other leg of the transfer is the row {mirror}.",
	Code.TRANSFER_LEG_ALONE: "The other leg of the transfer is not there yet; this leg is posted on its own "
	"through the transit account.",
	Code.COUNTERPART_MISSING: "The payment service shows the transfer, but its record is not there yet.",
	Code.SEVERAL_MIRRORS: "{count} rows could be the other leg of the transfer.",
	Code.MIRROR_AMBIGUOUS: "The row {mirror} could be the other leg of the transfer, but not with certainty.",
	Code.MIRROR_DATE_UNKNOWN: "{count} rows that could be the other leg of the transfer have no date.",
	Code.TRANSFER_LEG_POSTING: "This leg is posted on {date} with {amount} through the transit account.",
	Code.TRANSIT_BALANCE: "The transit account stands at {balances}.",
	Code.INVOICE_NUMBER_FOUND: "The text names the invoice {numbers}.",
	Code.NO_INVOICE_NAMED: "The text names no invoice number.",
	Code.INVOICE_NUMBER_NOT_FOUND: "The text names an invoice number that no open invoice has.",
	Code.NAMED_INVOICE_NOT_OPEN: "The invoice {number} that the text names is not open.",
	Code.SEVERAL_INVOICES_NAMED: "The text names several open invoices: {numbers}.",
	Code.AMOUNT_EQUALS_OUTSTANDING: "The amount equals the outstanding amount, {amount}.",
	Code.PARTIAL_PAYMENT: "Less than the outstanding amount: {amount} of {outstanding}.",
	Code.OVERPAYMENT: "More than the outstanding amount: {amount} of {outstanding}.",
	Code.COUNTERPARTY_IBAN_OF_PARTY: "The counterparty's IBAN belongs to {party}.",
	Code.COUNTERPARTY_IBAN_NOT_OF_PARTY: "The counterparty's IBAN is not an IBAN of {party}.",
	Code.COUNTERPARTY_IBAN_NOT_CHECKED: "Whether the counterparty's IBAN belongs to the party could not be checked.",
	Code.COUNTERPARTY_IBAN_OF_OTHER_PARTY: "The counterparty's IBAN is recorded for another party, {party}, so the "
	"payment is not posted for this one.",
	Code.COUNTERPARTY_IBAN_OF_NO_OTHER_PARTY: "The counterparty's IBAN is recorded for no other party.",
	Code.PARTY_FROM_MASTER_DATA: "The counterparty's account belongs to {party} in the master data.",
	Code.NO_PARTY_OF_COUNTERPARTY: "No customer or supplier in the master data has the counterparty's account.",
	Code.PARTY_TYPE_NOT_PAID: "The counterparty's account belongs to a party this action does not pay: "
	"{party_type}.",
	Code.SHARED_IDENTIFIER: "{count} parties share the counterparty's account; only the invoice tells which one "
	"is paid, so a person confirms.",
	Code.INVOICES_NAMED: "The text names the open invoices {numbers}, outstanding {amount}.",
	Code.INVOICE_AMOUNT_UNIQUE: "No invoice is named; the invoice {number} is the one open invoice of the party "
	"with the amount {amount}.",
	Code.SEVERAL_INVOICES_FIT: "{count} open invoices of the party in the currency and direction of the row, not on "
	"hold and dated within the days the rule allows, have the amount {amount}: {numbers}; a person chooses.",
	Code.INVOICE_OF_NAMED_PERIOD: "Of these, the text names the period {period} of the invoice {number}.",
	Code.INVOICE_OF_BOOKING_MONTH: "Of these, only the invoice {number} is dated in {period}, the month of the row; "
	"as the text names no period, a person confirms.",
	Code.NAMED_PERIOD_WITHOUT_INVOICE: "The text names the period {period}, in which no open invoice of the party "
	"with the amount is dated; the month of the row is not taken instead.",
	Code.NO_OPEN_INVOICE: "No open invoice of the party fits the payment.",
	Code.PAYMENT_ON_ACCOUNT: "The payment of {amount} to or from {party} goes on account, without an invoice; it "
	"waits for its invoice unless the rule allows a payment on account.",
	Code.PARTIAL_PAYMENT_NAMED: "The invoice is paid in part: {amount} of {outstanding}.",
	Code.CASH_DISCOUNT_POSSIBLE: "The invoice {number} offers a cash discount until {date}, which may be taken; a "
	"person decides.",
	Code.INVOICE_OF_OTHER_PARTY: "The text names the invoice {number} of {party}, another party.",
	Code.INVOICE_ON_HOLD: "The invoice {number} is on hold for payment.",
	Code.INVOICE_OUTSIDE_WINDOW: "The invoice {number} of {date} lies outside the dates the rule allows for the "
	"payment.",
	Code.INVOICES_WITHIN_WINDOW: "Every invoice paid lies within the dates the rule allows.",
	Code.PARTY_ACTIVE: "{party} is enabled and not on hold.",
	Code.PARTY_DISABLED: "{party} is disabled.",
	Code.PARTY_FROZEN: "{party} is frozen.",
	Code.PARTY_ON_HOLD: "The payments to {party} are on hold.",
	Code.PARTY_OF_MASTER_DATA: "The party is the one the master data name for the counterparty's account.",
	Code.PARTY_NOT_OF_MASTER_DATA: "The party is not the one the master data name for the counterparty's account "
	"now.",
	Code.BANK_FEE: "The row is a bank fee.",
	Code.INTEREST: "The row is interest.",
	Code.NOT_FEE_OR_INTEREST: "Neither the bank transaction code nor the text names a bank fee or interest.",
	Code.FEE_AND_INTEREST: "The row names both a bank fee and interest.",
	Code.COUNTERPARTY_IS_OWN_BANK: "The counterparty is the account's own bank.",
	Code.COUNTERPARTY_NOT_OWN_BANK: "The counterparty is not the account's own bank.",
	Code.AMOUNT_ABOVE_BOUND: "The amount {amount} is above the largest amount the rule allows, {bound}.",
	Code.PROPOSAL_ONLY: "This posting is only ever proposed, never posted without a person.",
	Code.COUNTERPARTY_NOT_A_PAYEE: "The counterparty is no payee of a liability account.",
	Code.LIABILITY_MATCHED: "The amount {amount} pays the open liabilities of {period} exactly.",
	Code.NO_LIABILITY_MATCHES_AMOUNT: "No open liability matches the amount {amount}.",
	Code.SEVERAL_LIABILITIES_MATCH: "{count} sets of open liabilities match the amount.",
	Code.PERIOD_MATCHES_REFERENCE: "The text names the period {period}.",
	Code.OLDEST_OF_EQUAL_LIABILITIES: "{count} open liabilities of the payee are the same and the text names no "
	"period; the oldest, {period}, is paid first, which posts the same voucher as any of them.",
	Code.PERIOD_NOT_IN_REFERENCE: "The text names no period.",
	Code.PERIOD_MISMATCH: "The text names the period {quoted}, which no open liability has.",
	Code.NEAREST_LIABILITY: "No open liability matches the amount {amount} exactly; the nearest is {outstanding} of "
	"{period}, {difference} apart, and a person confirms the payment against it.",
	Code.NEAREST_LIABILITY_UNCLEAR: "No open liability matches the amount {amount}, and no single one is the "
	"nearest; a person chooses what the payment settles.",
	Code.NO_LIABILITY_NEAR_AMOUNT: "No open liability of the payee comes near the amount {amount}. Post the "
	"liability, such as the payroll journal, dated on or before the row; the row is then looked at again.",
	Code.FIXED_ACCOUNT_POSTING: "The row is posted to the account {account}.",
	Code.DIRECTION_NOT_ALLOWED: "The rule does not post rows in this direction.",
	Code.ACCOUNT_ALLOWED: "The rule may post to the account {account}.",
	Code.ACCOUNT_NOT_ALLOWED: "The rule may not post to the account {account}.",
	Code.AMOUNT_WITHIN_BOUND: "The amount {amount} is within the largest amount of the rule, {bound}.",
	Code.DIRECT_DEBIT_RETURN: "The row is a returned direct debit.",
	Code.RETURN_AMOUNTS_UNKNOWN: "The text does not name the returned amount and the fee (OAMT and COAM, or "
	"ORG.BETR. and ENTG): split the row by hand, the returned amount against the customer or a clearing account and "
	"the fee as a bank fee.",
	Code.RETURN_AMOUNTS_DIFFER: "The returned amount {original} and the fee {fee} the text names do not add up to the "
	"amount of the row, {amount}: split the row by hand.",
	Code.RETURN_ACCOUNT_NOT_SET: "The rule names no clearing account, so it proposes no voucher: book the returned "
	"amount against the customer, whose invoice is then open again, or onto a clearing account, and the fee as a "
	"bank fee, by hand.",
	Code.TAX_TEXT_READ: "The text names {parts} taxes with their periods and amounts.",
	Code.TAX_PART: "{tax} for {period}: {amount} to {account}.",
	Code.TAX_TEXT_NOT_UNDERSTOOD: "The text does not name taxes with their periods and amounts in a form the rule "
	"reads.",
	Code.TAX_TYPE_UNKNOWN: "The text names a tax or a charge the rule does not know: {word}.",
	Code.TAX_AMOUNT_NOT_ASSIGNED: "The text names an amount that belongs to no tax: {amount}.",
	Code.TAX_PARTS_DO_NOT_ADD_UP: "The taxes the text names add up to {total}, not to the amount {amount}.",
	Code.TAX_PERIOD_NOT_ALLOWED: "{tax} for {period} cannot be paid on the date of the row.",
	Code.TRADE_TAX_SEVERAL_DUE_DATES: "The trade tax names several due dates, which may belong to different years.",
	Code.TAX_LIABILITY_CLEARED: "The payment clears the posted liabilities of {role} for {period} exactly: {amount}.",
	Code.TAX_LIABILITY_NOT_OPEN: "No posted liability of {role} for {period} is open with the amount {amount}.",
	Code.OLDER_TAX_LIABILITY_OPEN: "A posted liability of {role} for the earlier period {period} is still open.",
	Code.TAX_REFUND_OF_POSTED_LIABILITY: "A refund on the account of the posted liabilities of {role} is left to a "
	"person.",
	Code.HISTORY_UNANIMOUS: "The latest {count} earlier rows of this counterparty were all booked this way, the latest "
	"on {date}.",
	Code.HISTORY_BOOKING: "Booked on {date} with {voucher} for {row}.",
	Code.HISTORY_TOO_SHORT: "Only {count} earlier rows of this counterparty were booked; a proposal needs {needed}.",
	Code.HISTORY_NOT_UNANIMOUS: "The latest {count} earlier rows of this counterparty were not all booked the same "
	"way.",
	Code.HISTORY_NO_COUNTERPARTY: "The row names no IBAN, account number or name to look up earlier bookings by.",
	Code.HISTORY_COUNTERPARTY_OF_OWN_RULE: "The counterparty is known as {kind}, whose rows a rule of its own takes.",
	Code.HISTORY_SHARED_IDENTIFIER: "{count} parties share the counterparty's account, so its earlier bookings do "
	"not tell which of them is paid.",
	Code.HISTORY_OTHER_PARTY: "The master data name {party} for the counterparty's account, another party than its "
	"earlier bookings.",
	Code.NO_PARTY_PAID: "The voucher pays no party.",
	Code.CANDIDATE_CHOSEN: "The model chose candidate {n}.",
	Code.CANDIDATE_NONE: "The model chose none of the candidates, so a person books the row.",
	Code.CANDIDATE_UNKNOWN: "The answer of the model names no candidate of the list of this row.",
	Code.CANDIDATE_NOT_BOOKABLE: "Candidate {n} is the proposal of the rules, which books nothing of its own: a "
	"person confirms it.",
	Code.CANDIDATE_INVOICE_NOT_OPEN: "The invoice {number} that the model chose is not open now.",
	Code.COUNTERPARTY_STOPPED: "The counterparty is on the stop list.",
	Code.COUNTERPARTY_NOT_STOPPED: "The counterparty is not on the stop list.",
	Code.AMOUNT_WITHIN_CAP: "The amount {amount} is within the limit for automatic posting, {cap}.",
	Code.AMOUNT_ABOVE_CAP: "The amount {amount} is above the limit for automatic posting, {cap}.",
	Code.AMOUNT_CAP_NOT_SET: "No maximum amount for automatic execution is set, so a person confirms.",
	Code.DATE_ON_OR_AFTER_START: "The row of {date} is on or after the start date, {start}.",
	Code.DATE_BEFORE_START: "The row of {date} is before the start date, {start}.",
	Code.PERIOD_OPEN: "The posting period is open.",
	Code.PERIOD_CLOSED: "The posting period is closed.",
	Code.ROW_NOT_ALLOCATED: "Nothing of the row is allocated yet.",
	Code.ROW_ALREADY_ALLOCATED: "Part of the row is allocated already.",
	Code.CURRENCY_OF_ACCOUNT: "The row is in {currency}, the currency of its bank account.",
	Code.TRANSACTION_SUBMITTED: "The bank transaction is submitted.",
	Code.TRANSACTION_NOT_SUBMITTED: "The bank transaction is not submitted.",
	Code.COMPANY_OF_RULE: "The row, its bank account and the settings belong to the company of the rule.",
	Code.COMPANY_MISMATCH: "The row, its bank account or the settings belong to another company than the rule.",
	Code.NOT_RECONCILED_ELSEWHERE: "No voucher is linked to the row yet.",
	Code.RECONCILED_ELSEWHERE: "{vouchers} vouchers are linked to the row already.",
	Code.AUTOMATIC_ALLOWED: "The voucher may be posted without a person.",
	Code.PROPOSED_INVOICE_OF_ROW_MONTH: "{count} open invoices of the party have the amount {amount}: {numbers}. The "
	"rule took {number}, dated in {period}, the month of the row, because the text names no month: confirm it or "
	"choose another.",
	Code.PROPOSED_SHARED_ACCOUNT: "{count} parties share the counterparty's account, so only a person confirms which "
	"one is paid.",
	Code.PROPOSED_NEAREST_LIABILITY: "No open liability matches the amount {amount}; the nearest, {outstanding}, "
	"differs by {difference}: confirm the payment against it or book it by hand.",
	Code.PROPOSED_RETURN: "A returned direct debit is always confirmed by a person, because the row does not tell "
	"whether the invoice is open again.",
	Code.PROPOSED_INTEREST: "Interest is always confirmed by a person.",
	Code.PROPOSED_FROM_HISTORY: "A booking taken from the earlier rows of the counterparty is always confirmed by a "
	"person.",
	Code.VOUCHER_BALANCES: "Debit and credit agree: {amount}.",
	Code.VOUCHER_UNBALANCED: "The voucher does not balance.",
	Code.NO_TAX_LINE: "The voucher has no tax line.",
	Code.TAX_LINE: "The voucher posts to a tax account.",
	Code.TAX_LIABILITY_DEBITED: "The voucher posts to a tax account only to pay a posted liability: {accounts} in "
	"debit.",
	Code.TAX_ACCOUNTS_OF_RULE: "The voucher posts to tax accounts only those of the tax office its rule names: "
	"{accounts}.",
	Code.ROW_NOT_RECONCILED: "The row is not reconciled yet.",
	Code.ROW_PARTLY_RECONCILED: "The row is reconciled only in part.",
	Code.ROW_CANCELLED: "The row was cancelled.",
	Code.VOUCHER_AGREES: "The voucher posted agrees with the proposal.",
	Code.NO_VOUCHER_PROPOSED: "A person posted the row, but the rule proposed no voucher.",
	Code.SEVERAL_VOUCHERS: "The row was reconciled with several vouchers.",
	Code.OTHER_VOUCHER_KIND: "Another kind of voucher was posted.",
	Code.OTHER_ACCOUNTS: "Other accounts were posted.",
	Code.OTHER_AMOUNTS: "Other amounts were posted.",
	Code.OTHER_PARTY: "Another party was posted.",
	Code.OTHER_COST_CENTER: "Another cost centre was posted.",
	Code.OTHER_INVOICE: "Another invoice was allocated.",
	Code.OTHER_ALLOCATION: "Another amount was allocated to the invoice.",
	Code.OTHER_DATE: "The voucher was posted on another date.",
}
"""The sentence of each reason code, with its parameters by name."""

ANY = "*"
VARIANTS: Mapping[tuple[Code, str, str], str] = {
	(Code.CANDIDATE_CHOSEN, "kind", "invoice"): "The model chose candidate {n}, the open invoice {invoice}.",
	(Code.CANDIDATE_CHOSEN, "kind", "party"): "The model chose candidate {n}, a payment to or from {party}.",
	(
		Code.CANDIDATE_CHOSEN,
		"kind",
		"account",
	): "The model chose candidate {n}, a posting to the account {account}.",
	(Code.CURRENCY_MISMATCH, "invoice", ANY): "The currency of the row, {row}, is not the currency of the "
	"invoice, {invoice}.",
	(
		Code.CURRENCY_MISMATCH,
		"account",
		ANY,
	): "The currency of the row, {row}, is not the currency of the bank account {account}.",
	(
		Code.DIRECTION_DOES_NOT_FIT,
		"kind",
		"sales",
	): "The payment of a sales invoice comes in, but this row goes out.",
	(
		Code.DIRECTION_DOES_NOT_FIT,
		"kind",
		"purchase",
	): "The payment of a purchase invoice goes out, but this row comes in.",
	(Code.DIRECTION_DOES_NOT_FIT, "kind", "fee"): "A bank fee goes out, but this row comes in.",
	(Code.DIRECTION_DOES_NOT_FIT, "kind", "interest"): "Interest comes in, but this row goes out.",
	(
		Code.DIRECTION_DOES_NOT_FIT,
		"kind",
		"return",
	): "A returned direct debit goes out, but this row comes in.",
	(Code.DIRECTION_NOT_ALLOWED, "direction", "deposit"): "The rule posts no rows that come in.",
	(Code.DIRECTION_NOT_ALLOWED, "direction", "withdrawal"): "The rule posts no rows that go out.",
	(
		Code.FIXED_ACCOUNT_POSTING,
		"direction",
		"deposit",
	): "The row comes in and is posted to the credit of the account {account}.",
	(
		Code.FIXED_ACCOUNT_POSTING,
		"direction",
		"withdrawal",
	): "The row goes out and is posted to the debit of the account {account}.",
	(Code.ACCOUNT_NOT_ALLOWED, "why", "missing"): "The account {account} of the rule does not exist.",
	(
		Code.ACCOUNT_NOT_ALLOWED,
		"why",
		"company",
	): "The account {account} of the rule belongs to another company.",
	(Code.ACCOUNT_NOT_ALLOWED, "why", "group"): "The account {account} of the rule is a group account.",
	(Code.ACCOUNT_NOT_ALLOWED, "why", "disabled"): "The account {account} of the rule is disabled.",
	(
		Code.ACCOUNT_NOT_ALLOWED,
		"why",
		"type",
	): "The account {account} of the rule is of the type {account_type}, "
	"which the rule never posts to: bank, cash, receivable, payable, tax, stock and asset accounts are kept by "
	"their own vouchers.",
	(
		Code.ACCOUNT_NOT_ALLOWED,
		"why",
		"bank_ledger",
	): "The account {account} of the rule is the ledger account of the row's bank account.",
	(
		Code.DIRECT_DEBIT_RETURN,
		"original",
		ANY,
	): "The row is a returned direct debit: the collection of {original} came back, with a fee of {fee}.",
	(
		Code.SERVICE_TRANSFER_EVENT,
		"account",
		ANY,
	): "The row is a transfer from the payment service {account}.",
	(
		Code.SERVICE_TRANSFER_EVENT,
		"event",
		ANY,
	): "The event code {event} marks a transfer of the payment service.",
	(Code.TRANSFER_LEG_POSTING, "direction", "debit"): "The amount {amount} comes in to the bank account on "
	"{date}, out of the transit account.",
	(Code.TRANSFER_LEG_POSTING, "direction", "credit"): "The amount {amount} goes out of the bank account on "
	"{date}, into the transit account.",
	(Code.INVOICE_NUMBER_FOUND, "kind", "sales"): "The text names the sales invoice {numbers}.",
	(Code.INVOICE_NUMBER_FOUND, "kind", "purchase"): "The text names the purchase invoice {numbers}.",
	(
		Code.COUNTERPARTY_IBAN_NOT_CHECKED,
		"field",
		"party_ibans",
	): "The party has no IBAN, so the counterparty could not be checked against it.",
	(
		Code.COUNTERPARTY_IBAN_NOT_CHECKED,
		"field",
		"counterparty_iban",
	): "The row has no counterparty IBAN, so it could not be checked against the party.",
	(Code.BANK_FEE, "by", "code"): "The bank transaction code names a bank fee.",
	(Code.BANK_FEE, "by", "text"): "The text names a bank fee.",
	(Code.BANK_FEE, "by", "code,text"): "The bank transaction code and the text name a bank fee.",
	(Code.INTEREST, "by", "code"): "The bank transaction code names interest.",
	(Code.INTEREST, "by", "text"): "The text names interest.",
	(Code.INTEREST, "by", "code,text"): "The bank transaction code and the text name interest.",
	(Code.COUNTERPARTY_IS_OWN_BANK, "by", "name"): "The counterparty is the account's own bank (by name).",
	(Code.COUNTERPARTY_IS_OWN_BANK, "by", "iban"): "The counterparty is the account's own bank (by IBAN).",
	(
		Code.COUNTERPARTY_IS_OWN_BANK,
		"by",
		"no_counterparty",
	): "The row names no counterparty, and the rule takes such a row as one of the account's own bank.",
	(
		Code.COUNTERPARTY_NOT_STOPPED,
		"iban",
		"unknown",
	): "The row has no counterparty IBAN, so the stop list does not apply.",
	(Code.RECONCILED_ELSEWHERE, "reserved", "True"): "A voucher is reserved for the row already.",
	(Code.VOUCHER_UNBALANCED, "debit", ANY): "The voucher does not balance: debit {debit}, credit {credit}.",
	(
		Code.TAX_PART,
		"period_kind",
		"special_prepayment",
	): "{tax}, special prepayment for {period}: {amount} to {account}.",
	(Code.TAX_PART, "period_kind", "due_date"): "{tax} due on {period}: {amount} to {account}.",
	(Code.TAX_PART, "period_kind", ""): "{tax}: {amount} to {account}.",
	(
		Code.TAX_TEXT_NOT_UNDERSTOOD,
		"tax",
		ANY,
	): "The text names the tax {tax}, but not with a period and an amount in a form the rule reads.",
}
"""The sentence of a reason code for one value of one of its parameters, or for any value (`ANY`)."""

KNOWN_AS: Mapping[str, str] = dict(KNOWN_AS_CHOICES)
"""What the company knows a counterparty as, by its value, as the fact `counterparty_known_as` names it."""
BANK_TRANSACTION = "Bank Transaction"
PARTY_PLACES = (("Customer", "name"), ("Supplier", "name"))
"""Where a party of an invoice is looked up when a reason names it without its type."""
INVOICE_PLACES = (("Sales Invoice", "name"), ("Purchase Invoice", "bill_no"))
"""Where an invoice number a text names is looked up: a sales invoice by its name, a purchase invoice by the number of
the supplier."""
INVOICE_KINDS = {"sales": INVOICE_PLACES[:1], "purchase": INVOICE_PLACES[1:]}
ACCOUNT_CODES = frozenset({Code.FIXED_ACCOUNT_POSTING, Code.ACCOUNT_ALLOWED, Code.ACCOUNT_NOT_ALLOWED})
"""The codes whose parameter `account` is a ledger account, shown linked to it."""
INVOICE_CODES = frozenset(
	{
		Code.INVOICE_NUMBER_FOUND,
		Code.SEVERAL_INVOICES_NAMED,
		Code.NAMED_INVOICE_NOT_OPEN,
		Code.INVOICES_NAMED,
		Code.INVOICE_AMOUNT_UNIQUE,
		Code.INVOICE_OF_NAMED_PERIOD,
		Code.INVOICE_OF_BOOKING_MONTH,
		Code.NAMED_PERIOD_WITHOUT_INVOICE,
		Code.CASH_DISCOUNT_POSSIBLE,
		Code.INVOICE_OF_OTHER_PARTY,
		Code.INVOICE_ON_HOLD,
		Code.INVOICE_OUTSIDE_WINDOW,
	}
)

AMOUNTS = frozenset(
	{"amount", "outstanding", "difference", "bound", "cap", "debit", "credit", "original", "fee", "total"}
)
DATES = frozenset({"date", "start"})
LISTS = frozenset({"numbers", "quoted", "roles", "balances"})
NAMED = frozenset({"field", "setting"})

TAX_NAMES: Mapping[str, str] = {kind.value: name for kind, name in tax_payment.TAX_NAMES.items()}
"""The plain name of each tax a reason names by its key."""

NAMES: Mapping[str, str] = {
	"amount": "Amount",
	"currency": "Currency",
	"booking_date": "Booking date",
	"counterparty": "Counterparty",
	"counterparty_iban": "Counterparty IBAN",
	"creditor_id": "Creditor id",
	"bank_transaction_code": "Bank transaction code",
	"text": "Description",
	"reference": "Reference",
	"deposit_withdrawal": "Deposit and withdrawal",
	"outstanding": "Outstanding amount",
	"posting": "Posting",
	"source_event_code": "Event code of the payment service",
	"source_bank_reference": "Bank reference of the payment service",
	"party_ibans": "IBANs of the party",
	"voucher": "Voucher",
	"lines": "Lines of the voucher",
	"reasons": "Reasons",
	"doctype": "Kind of voucher",
	"code": "Reason Code",
	"allocated": "Allocated amount",
	"period_open": "Posting period",
	"rule": "Rule",
	"transit_account": "Transit account in Bankbote's Reconciliation Settings",
	"fee_expense_account": "Bank fee account in Bankbote's Reconciliation Settings",
	"interest_income_account": "Interest Income Account",
	"bank_account": "Ledger account of the bank account",
	"liabilities": "Liability Accounts and Payees",
	"party_type": "Party type of a line",
	"remark": "Template of the remark",
	"account": "Bank Account",
	"max_fee": "Largest fee",
	"max_interest": "Largest interest",
	"amount_cap": "Maximum Amount for Automatic Execution",
	"start_date": "Start Date",
	"stopped_ibans": "Stop List",
	"own_accounts": "Own bank accounts",
	"window_days": "Transfer window in days in Bankbote's Reconciliation Settings",
	"invoice_pattern": "Pattern of invoice numbers in Bankbote's Reconciliation Settings",
	"sales_pattern": "Pattern for sales invoice numbers in Bankbote's Reconciliation Settings",
	"purchase_pattern": "Pattern for purchase invoice numbers in Bankbote's Reconciliation Settings",
	"on": "Date of the balance",
	"service_account": "Bank Account of the Payment Service",
	"max_days_invoice_after_payment": "Days an Invoice May Follow Its Payment",
	"max_days_payment_after_invoice": "Days a Payment May Follow Its Invoice",
	"references": "Invoices of the voucher",
	"counterparty_party_count": "Parties with the counterparty's account",
	"period_phrases": "Phrases of the Current Month",
	"last_month_phrases": "Phrases of the Last Month",
	"fixed_account": "Account of the rule",
	"directions": "Post Deposits or Post Withdrawals of the rule",
	"max_amount": "Largest amount of the rule",
	**{
		parameter.key: parameter.label
		for parameter in tax_payment.PARAMETERS
		if parameter.key in tax_payment.ACCOUNT_KEYS
	},
}
"""The plain names of the fields and settings that a reason names by their key."""

EVIDENCE = frozenset(
	{
		Code.AMOUNT_KNOWN,
		Code.COUNTERPARTY_IS_OWN_ACCOUNT,
		Code.SERVICE_TRANSFER_EVENT,
		Code.TRANSFER_PAIRED,
		Code.TRANSFER_LEG_ALONE,
		Code.TRANSFER_LEG_POSTING,
		Code.TRANSIT_BALANCE,
		Code.INVOICE_NUMBER_FOUND,
		Code.AMOUNT_EQUALS_OUTSTANDING,
		Code.COUNTERPARTY_IBAN_OF_PARTY,
		Code.COUNTERPARTY_IBAN_NOT_OF_PARTY,
		Code.COUNTERPARTY_IBAN_NOT_CHECKED,
		Code.BANK_FEE,
		Code.INTEREST,
		Code.COUNTERPARTY_IS_OWN_BANK,
		Code.PROPOSAL_ONLY,
		Code.LIABILITY_MATCHED,
		Code.NEAREST_LIABILITY,
		Code.PERIOD_MATCHES_REFERENCE,
		Code.PERIOD_NOT_IN_REFERENCE,
		Code.PARTY_FROM_MASTER_DATA,
		Code.SHARED_IDENTIFIER,
		Code.INVOICES_NAMED,
		Code.INVOICE_AMOUNT_UNIQUE,
		Code.PARTIAL_PAYMENT_NAMED,
		Code.INVOICE_OF_NAMED_PERIOD,
		Code.INVOICE_OF_BOOKING_MONTH,
		Code.NO_OPEN_INVOICE,
		Code.FIXED_ACCOUNT_POSTING,
		Code.ACCOUNT_ALLOWED,
		Code.AMOUNT_WITHIN_BOUND,
		Code.DIRECT_DEBIT_RETURN,
		Code.TAX_TEXT_READ,
		Code.TAX_PART,
		Code.TAX_LIABILITY_CLEARED,
		Code.HISTORY_UNANIMOUS,
		Code.HISTORY_BOOKING,
		Code.NO_PARTY_PAID,
		Code.CANDIDATE_CHOSEN,
	}
)
"""The codes that speak for a posting; the first reason of a decision that is not among them is why it is not
certain."""

CAUTIONS = frozenset(
	{
		Code.COUNTERPARTY_IBAN_NOT_OF_PARTY,
		Code.COUNTERPARTY_IBAN_NOT_CHECKED,
		Code.PERIOD_NOT_IN_REFERENCE,
		Code.NEAREST_LIABILITY,
		Code.NO_OPEN_INVOICE,
		Code.TRANSFER_LEG_ALONE,
	}
)
"""The codes that describe the posting but are a warning a person must see: they are shown as failed."""
NOTES = frozenset(
	{
		Code.PROPOSAL_ONLY,
		Code.TRANSIT_BALANCE,
		Code.TRANSFER_LEG_POSTING,
		Code.CASH_DISCOUNT_POSSIBLE,
		Code.BANKBOTE_NOTICE,
	}
)
"""The codes that only add a note, neither for nor against the proposal."""


def reason_state(code: object) -> str:
	"""Whether a reason speaks for a proposal (`passed`), against it (`failed`) or is only a note (`info`); a code
	the pack does not know is against it, so that it is never shown ticked."""
	member = _member(code)
	if member in NOTES:
		return "info"
	if member in EVIDENCE and member not in CAUTIONS:
		return "passed"
	return "failed"


REMEMBER_IBAN = "Remember this IBAN for {party}"
REMEMBER_IBAN_HELP = (
	"Creates a Bank Account of {party} with the IBAN {iban} together with the posting, so that the next payment "
	"from or to this IBAN is recognised. Choose the Bank the IBAN belongs to."
)
REMEMBER_BANK = "Bank"
REMEMBER_NO_RIGHT = "You may not create Bank Accounts, so the IBAN cannot be remembered; the role Accounts User gives that right."
REMEMBER_NO_BANK = (
	"No Bank is set up yet, and a Bank Account needs one; someone who may create Banks, such as a System Manager, "
	"sets it up first."
)
REMEMBER_BANK_MISSING = "Choose the Bank the IBAN belongs to."
REMEMBER_NOT_OFFERED = "The IBAN of the row cannot be remembered for {party}."
REMEMBER_TEXTS = (
	REMEMBER_IBAN,
	REMEMBER_IBAN_HELP,
	REMEMBER_BANK,
	REMEMBER_NO_RIGHT,
	REMEMBER_NO_BANK,
	REMEMBER_BANK_MISSING,
	REMEMBER_NOT_OFFERED,
)
"""What the confirmation offers to remember the payer's IBAN for the party, and why it cannot."""

TITLES: Mapping[str, str] = {
	"bank.stop_list": "Counterparty not on the stop list",
	"bank.amount_cap": "Within the limit for automatic posting",
	"bank.start_date": "On or after the start date",
	"bank.period_open": "Posting period open",
	"bank.not_allocated": "Row not yet allocated",
	"bank.account_currency": "Currency of the bank account",
	"bank.transaction_submitted": "Bank transaction submitted",
	"bank.company_of_rule": "Company of the rule",
	"bank.not_reconciled_elsewhere": "Not reconciled elsewhere",
	"bank.decision_certain": "Posting certain",
	"bank.automatic_allowed": "May be posted without a person",
	"bank.voucher_balances": "Debit equals credit",
	"bank.no_tax_line": "No tax line",
	**{check.name: check.title for action in DECLARED for check in action.checks},
}
"""The plain title of each check of the pack, those an action brings from its module."""

VOUCHER_CHECKS = frozenset({"bank.voucher_balances", "bank.no_tax_line", "bank.counterparty_not_other_party"})
"""The checks that judge the voucher, which have nothing to judge when none is proposed."""
ACTION_VOUCHER_CHECKS: Mapping[str, frozenset[str]] = {
	PARTY_PAYMENT: frozenset({"bank.party_active", "bank.invoice_window"}),
	CANDIDATE_CHOICE: frozenset(check.name for check in candidate_choice.ACTION.checks),
}
"""The checks an action brings that judge its voucher."""
PARTY_CHECK = "bank.counterparty_of_party"
IBAN_CODES = frozenset(
	{Code.COUNTERPARTY_IBAN_OF_PARTY, Code.COUNTERPARTY_IBAN_NOT_OF_PARTY, Code.COUNTERPARTY_IBAN_NOT_CHECKED}
)

SUMMARIES: Mapping[str, str] = {
	**{action.name: action.summary for action in DECLARED},
	labels.LABEL: labels.SUMMARY,
}
"""What each action of the pack produces, in general terms, for the rule sheet."""
ACTION_TITLES: Mapping[str, str] = {
	**{action.name: action.title for action in DECLARED},
	labels.LABEL: labels.ACTION_TITLE,
}
"""The name a person picks each action of the pack by."""

PROPOSED = "Proposed: {what}"
WHAT: Mapping[str, str] = {action.name: action.what for action in DECLARED if action.what}
"""What the voucher of each action is, as a bookkeeper writes it: the accounts in debit against those in credit."""
WHAT_JOURNAL = "{voucher}, {debit} against {credit}"
WHAT_RECEIPT = "payment received from {party} for {invoice}, {amount}"
WHAT_PAYMENT = "payment to {party} for {invoice}, {amount}"
WHAT_RECEIPT_ON_ACCOUNT = "payment received from {party} on account, {amount}"
WHAT_PAYMENT_ON_ACCOUNT = "payment to {party} on account, {amount}"
WHAT_VOUCHER = "{voucher}"
NO_VOUCHER = {
	Status.NOT_CERTAIN.value: "No voucher is proposed, because the posting is not certain: {reason}",
	Status.NOT_APPLICABLE.value: "No voucher is proposed, because the row is no case of this action: {reason}",
}
NO_VOUCHER_BARE = "No voucher is proposed."
NO_VOUCHER_WHY = "No voucher is proposed: {reason}"
UNKNOWN_REASON = "Reason code {code}."

WITHDRAWAL, DEPOSIT = "withdrawal", "deposit"
LEADS = {
	WITHDRAWAL: ("Withdrawal of {amount} on {date}", "Withdrawal of {amount}"),
	DEPOSIT: ("Deposit of {amount} on {date}", "Deposit of {amount}"),
}
LEAD_ROW = ("Bank Transaction {name} of {date}", "Bank Transaction {name}")
WITH_BOTH, WITH_PARTY, WITH_TEXT = (
	"{lead}, {counterparty}: {text}",
	"{lead}, {counterparty}",
	"{lead}: {text}",
)
DIRECTIONS = {WITHDRAWAL: "outgoing", DEPOSIT: "incoming"}
AMOUNT_WITH_DIRECTION = "{amount} ({direction})"

ROWS = (
	("booking_date", "Booking date"),
	("amount", "Amount"),
	("bank_account", "Bank Account"),
	("counterparty_name", "Counterparty name"),
	("counterparty_iban", "Counterparty IBAN"),
	("counterparty_account_number", "Counterparty account number"),
	("description", "Description"),
	("reference", "Reference"),
	("end_to_end_reference", "End-to-end reference"),
	("mandate_reference", "Mandate reference"),
	("creditor_id", "Creditor id"),
	("bank_transaction_code", "Bank transaction code"),
	("purpose_code", "Purpose code"),
	("service_event_code", "Event code of the payment service"),
	("service_bank_reference", "Bank reference of the payment service"),
)
"""The facts the table of a bank row shows when they are known, with the labels of the facts."""
ESSENTIAL = (
	("booking_date", "Booking date"),
	("amount", "Amount"),
	("counterparty_name", "Counterparty name"),
	("counterparty_iban", "Counterparty IBAN"),
	("description", "Description"),
	("reference", "Reference"),
)
"""The facts a person needs to judge a posting; those not known are named."""

VOUCHER_TITLE = "{doctype}, {kind}"
PAYMENT_TYPES = {"Receive": "Payment received", "Pay": "Payment made"}
VOUCHER_LABELS = (
	"Posting date",
	"Reference",
	"Payment type",
	"Paid amount",
	"Ledger account of the bank",
	"Invoice paid",
	"Allocated amount",
	"Outstanding amount",
	"Party of the payment",
	"Paid on account",
)
ERPNEXT_TERMS = (
	JOURNAL_ENTRY,
	PAYMENT_ENTRY,
	"Bank Entry",
	"Sales Invoice",
	"Purchase Invoice",
	"Customer",
	"Supplier",
	"Bank Account",
)
"""The names of ERPNext's own document types and kinds that the views use; ERPNext translates them."""

LABEL_KINDS: Mapping[str, str] = {
	"transfer": "a transfer between own accounts",
	"invoice_payment": "the payment of an invoice",
	"fee": "a bank fee",
	"interest": "interest",
	"tax_or_social_security": "a payment of tax or social security",
	"wages": "wages or salary",
	"other": "something else",
}
LABELLED = "Proposed: only a label; the model reads the row as {kind}"
UNLABELLED = "Proposed: only a label, but the model gave no kind that can be used"
LABEL_POSTS_NOTHING = (
	"Confirming posts nothing: a label only names the kind of the row. Post the row by hand, then reject this "
	"proposal."
)

DETAIL = re.compile(r"; (?=[a-z_]+=)")


def _member(code: object) -> Code | None:
	try:
		return Code(code)
	except ValueError:
		return None


def _template(code: Code, params: Mapping[str, str]) -> str:
	for key in sorted(params):
		for value in (params[key], ANY):
			found = VARIANTS.get((code, key, value))
			if found:
				return found
	return PHRASES[code]


def _decimal(value: object) -> Decimal | object:
	try:
		return Decimal(str(value))
	except InvalidOperation:
		return value


def _day(value: object) -> date | object:
	try:
		return date.fromisoformat(str(value))
	except ValueError:
		return value


def _money_of(value: object) -> Money | object:
	amount = _decimal(value)
	return Money(amount) if isinstance(amount, Decimal) else amount


def _party(party: str, party_type: str | None = None) -> Reference:
	return Reference(party, ((party_type, "name"),) if party_type else PARTY_PLACES, titled=True)


def _value(key: str, value: object) -> object:
	if key in AMOUNTS:
		return _money_of(value)
	if key == "tax" and value in TAX_NAMES:
		return Term(TAX_NAMES[value])  # type: ignore[index]
	if key == "party" and _text(value):
		return _party(str(value))
	if key in DATES:
		return _day(value)
	if key in LISTS:
		return tuple(str(value).split(","))
	if key in NAMED:
		return tuple(Term(NAMES[part]) if part in NAMES else part for part in str(value).split(","))
	return value


def _booking(plain: Mapping[str, str]) -> dict[str, object]:
	"""The voucher and the row of an earlier booking a proposal from history rests on, each linked."""
	found: dict[str, object] = {}
	if _text(plain.get("voucher")) and _text(plain.get("voucher_type")):
		found["voucher"] = Reference(plain["voucher"], ((plain["voucher_type"], "name"),))
	if _text(plain.get("row")):
		found["row"] = Reference(plain["row"], ((BANK_TRANSACTION, "name"),))
	return found


def sentence(code: object, params: Mapping[str, object]) -> Sentence | None:
	"""The sentence of a reason of the pack with its parameters, or None for a code the pack does not have."""
	member = _member(code)
	if member is None:
		return None
	plain = {str(key): str(value) for key, value in params.items()}
	values = {key: _value(key, value) for key, value in plain.items()}
	if _text(plain.get("party")) and _text(plain.get("party_type")):
		values["party"] = _party(plain["party"], plain["party_type"])
	if member is Code.HISTORY_BOOKING:
		values |= _booking(plain)
	if member is Code.HISTORY_COUNTERPARTY_OF_OWN_RULE and plain.get("kind") in KNOWN_AS:
		values["kind"] = Term(KNOWN_AS[plain["kind"]])
	if member in ACCOUNT_CODES and _text(plain.get("account")):
		values["account"] = Reference(plain["account"], (("Account", "name"),))
	if member in INVOICE_CODES:
		places = INVOICE_KINDS.get(plain.get("kind", ""), INVOICE_PLACES)
		for key in ("numbers", "number"):
			if key in values:
				numbers = values[key] if isinstance(values[key], tuple) else (values[key],)
				invoices = tuple(Reference(item, places) if _text(item) else item for item in numbers)
				values[key] = invoices if key == "numbers" else invoices[0]
	return Sentence(_template(member, plain), values)


def parse_detail(detail: object) -> dict[str, str]:
	"""The parameters of a check result from its detail, `key=value; key=value`, as the checks write it."""
	if not isinstance(detail, str) or not detail:
		return {}
	found = {}
	for part in DETAIL.split(detail):
		key, equals, value = part.partition("=")
		if equals:
			found[key] = value
	return found


def explain_check(code: str, detail: str) -> Sentence | None:
	"""The sentence of the reason of a check result of the pack."""
	return sentence(code, parse_detail(detail))


def explain_comparison(code: str) -> Sentence | None:
	"""The sentence of the reason of a shadow comparison of the pack."""
	return sentence(code, {})


def _text(value: object) -> str | None:
	return value.strip() if isinstance(value, str) and value.strip() else None


def _amount(value: object) -> Decimal | None:
	return value if isinstance(value, Decimal) and value.is_finite() else None


def _lead(facts: Mapping[str, object], money: Money | None, day: date | None) -> Sentence:
	direction = facts.get("direction")
	if money is not None and direction in LEADS:
		dated, undated = LEADS[direction]  # type: ignore[index]
		if day is not None:
			return Sentence(dated, {"amount": money, "date": day})
		return Sentence(undated, {"amount": money})
	name = _text(facts.get("bank_transaction")) or ""
	if day is not None:
		return Sentence(LEAD_ROW[0], {"name": name, "date": day})
	return Sentence(LEAD_ROW[1], {"name": name})


def _headline(lead: Sentence, counterparty: str | None, description: str | None) -> Sentence:
	text = shorten(description, HEADLINE_TEXT) if description else None
	if counterparty and text:
		return Sentence(WITH_BOTH, {"lead": lead, "counterparty": counterparty, "text": text})
	if counterparty:
		return Sentence(WITH_PARTY, {"lead": lead, "counterparty": counterparty})
	if text:
		return Sentence(WITH_TEXT, {"lead": lead, "text": text})
	return lead


def _row_value(key: str, facts: Mapping[str, object], money: Money | None) -> object:
	value = facts.get(key)
	if key == "amount":
		direction = facts.get("direction")
		if money is not None and direction in DIRECTIONS:
			return Sentence(
				AMOUNT_WITH_DIRECTION, {"amount": money, "direction": Term(DIRECTIONS[direction])}
			)  # type: ignore[index]
		return money
	if key == "bank_account":
		return Link("Bank Account", value) if _text(value) else None  # type: ignore[arg-type]
	if isinstance(value, date):
		return value
	return _text(value)


def describe_row(facts: Mapping[str, object]) -> DocumentView:
	"""The bank row of a decision: a headline, the table of what is known, what is not known, and its summary."""
	amount = _amount(facts.get("amount"))
	currency = _text(facts.get("currency"))
	money = Money(amount, currency) if amount is not None else None
	day = facts.get("booking_date") if isinstance(facts.get("booking_date"), date) else None
	counterparty = _text(facts.get("counterparty_name"))
	description = _text(facts.get("description"))
	rows = tuple(
		Row(label, value) for key, label in ROWS if (value := _row_value(key, facts, money)) is not None
	)
	unknown = tuple(label for key, label in ESSENTIAL if _row_value(key, facts, money) is None)
	signed = None
	if money is not None and facts.get("direction") in LEADS:
		signed = Money(-amount if facts["direction"] == WITHDRAWAL else amount, currency)  # type: ignore[operator]
	summary = Summary(
		day=day,
		amount=signed or money,
		party=counterparty,
		text=shorten(description, SUMMARY_TEXT) if description else None,
	)
	return DocumentView(
		_headline(_lead(facts, money, day), counterparty, description), rows, unknown, summary
	)


def _reasons(value: object) -> list[tuple[object, Mapping[str, object]]]:
	if not isinstance(value, list | tuple):
		return []
	return [
		(item.get("code"), item.get("params") if isinstance(item.get("params"), Mapping) else {})
		for item in value
		if isinstance(item, Mapping)
	]


def _sentence_or_code(code: object, params: Mapping[str, object]) -> Sentence:
	return sentence(code, params) or Sentence(UNKNOWN_REASON, {"code": str(code)})


def _money(value: object, currency: object) -> Money | None:
	amount = _amount(value)
	return Money(amount, _text(currency)) if amount is not None else None


def _side(value: object, currency: object) -> Money | None:
	money = _money(value, currency)
	return money if money is not None and money.amount else None


def _accounts(lines: list[Mapping[str, object]], side: str) -> tuple[str, ...]:
	found: list[str] = []
	for line in lines:
		account = _text(line.get("account"))
		if account and _side(line.get(side), None) is not None and account not in found:
			found.append(account)
	return tuple(found)


def _lines(voucher: Mapping[str, object]) -> list[Mapping[str, object]]:
	lines = voucher.get("lines")
	if not isinstance(lines, list | tuple):
		return []
	return [line for line in lines if isinstance(line, Mapping)]


def _journal(voucher: Mapping[str, object]) -> VoucherView:
	currency = voucher.get("currency")
	lines = _lines(voucher)
	total = {
		side: sum((_amount(line.get(side)) or Decimal(0) for line in lines), Decimal(0))
		for side in ("debit", "credit")
	}
	rows = tuple(
		Row(label, value)
		for label, value in (
			("Posting date", voucher.get("posting_date")),
			("Reference", _text(voucher.get("cheque_no"))),
		)
		if value is not None
	)
	return VoucherView(
		Sentence(
			VOUCHER_TITLE,
			{"doctype": Term(JOURNAL_ENTRY), "kind": Term(str(voucher.get("voucher_type") or ""))},
		),
		rows,
		tuple(
			Line(
				_text(line.get("account")),
				_side(line.get("debit"), currency),
				_side(line.get("credit"), currency),
				_party(party, _text(line.get("party_type"))) if (party := _text(line.get("party"))) else None,
			)
			for line in lines
		),
		(Money(total["debit"], _text(currency)), Money(total["credit"], _text(currency))),
		_text(voucher.get("user_remark")),
	)


def _link(doctype: object, name: object) -> Link | None:
	return Link(str(doctype), str(name)) if _text(doctype) and _text(name) else None


def _payment(voucher: Mapping[str, object]) -> VoucherView:
	currency = voucher.get("currency")
	party = _text(voucher.get("party"))
	party_type = _text(voucher.get("party_type"))
	kind = PAYMENT_TYPES.get(str(voucher.get("payment_type")))
	pairs = (
		("Payment type", Term(kind) if kind else None),
		("Posting date", voucher.get("posting_date")),
		(party_type or "Party of the payment", _party(party, party_type) if party else None),
		("Paid amount", _money(voucher.get("paid_amount"), currency)),
		("Bank Account", _link("Bank Account", voucher.get("bank_account"))),
		("Ledger account of the bank", _text(voucher.get("bank_ledger_account"))),
		*_allocations(voucher, currency),
		("Reference", _text(voucher.get("reference_no"))),
	)
	rows = tuple(Row(label, value) for label, value in pairs if value is not None)
	return VoucherView(Term(PAYMENT_ENTRY), rows, remark=_text(voucher.get("remarks")))


def _references(voucher: Mapping[str, object]) -> list[Mapping[str, object]]:
	"""The invoices a Payment Entry allocates to: its list of references, or its one invoice."""
	found = voucher.get("references")
	if isinstance(found, list | tuple):
		return [item for item in found if isinstance(item, Mapping)]
	return [
		{
			"invoice_doctype": voucher.get("invoice_doctype"),
			"invoice": voucher.get("invoice"),
			"allocated_amount": voucher.get("allocated_amount"),
			"outstanding": voucher.get("outstanding"),
		}
	]


def _allocations(voucher: Mapping[str, object], currency: object) -> list[tuple[str, object]]:
	pairs: list[tuple[str, object]] = []
	for item in _references(voucher):
		pairs += [
			("Invoice paid", _link(item.get("invoice_doctype"), item.get("invoice"))),
			("Allocated amount", _money(item.get("allocated_amount"), currency)),
			("Outstanding amount", _money(item.get("outstanding"), currency)),
		]
	unallocated = _amount(voucher.get("unallocated_amount"))
	if unallocated:
		pairs.append(("Paid on account", _money(unallocated, currency)))
	return pairs


def _invoices(voucher: Mapping[str, object]) -> object:
	"""The invoices a Payment Entry pays, as references, one or several; None for a payment on account."""
	found = tuple(
		Reference(name, ((doctype, "name"),)) if doctype else name
		for item in _references(voucher)
		if (name := _text(item.get("invoice")))
		for doctype in (_text(item.get("invoice_doctype")),)
	)
	if not found:
		return None
	return found[0] if len(found) == 1 else found


def _what(action: object, voucher: Mapping[str, object]) -> Sentence:
	"""What a voucher is, without whether it is proposed or posted."""
	if voucher.get("doctype") == PAYMENT_ENTRY:
		receive = voucher.get("payment_type") == "Receive"
		party, invoices = _text(voucher.get("party")), _invoices(voucher)
		values = {
			"party": _party(party, _text(voucher.get("party_type"))) if party else None,
			"amount": _money(voucher.get("paid_amount"), voucher.get("currency")),
		}
		if invoices is None and "references" in voucher:
			return Sentence(WHAT_RECEIPT_ON_ACCOUNT if receive else WHAT_PAYMENT_ON_ACCOUNT, values)
		return Sentence(WHAT_RECEIPT if receive else WHAT_PAYMENT, values | {"invoice": invoices})
	if voucher.get("doctype") == JOURNAL_ENTRY:
		lines = _lines(voucher)
		values = {"debit": _accounts(lines, "debit"), "credit": _accounts(lines, "credit")}
		if action in WHAT:
			return Sentence(WHAT[action], values)  # type: ignore[index]
		return Sentence(WHAT_JOURNAL, values | {"voucher": Term(JOURNAL_ENTRY)})
	return Sentence(WHAT_VOUCHER, {"voucher": _text(voucher.get("doctype"))})


def describe_voucher(voucher: object) -> VoucherView | None:
	"""A voucher in the form of a preview's voucher as a bookkeeper writes it, whether it is proposed or a person posted
	it; None for a kind of voucher the pack does not show."""
	if not isinstance(voucher, Mapping):
		return None
	if voucher.get("doctype") == JOURNAL_ENTRY:
		return _journal(voucher)
	if voucher.get("doctype") == PAYMENT_ENTRY:
		return _payment(voucher)
	return None


def _against(reasons: list[tuple[object, Mapping[str, object]]]) -> Sentence | None:
	"""The reason that speaks against a posting: the first that is not evidence for it, else the last."""
	if not reasons:
		return None
	code, params = next(
		(item for item in reasons if _member(item[0]) not in EVIDENCE),
		reasons[-1],
	)
	return _sentence_or_code(code, params)


def describe_proposal(preview: Mapping[str, object]) -> ProposalView:
	"""The proposal of an action of the pack: the voucher as a bookkeeper writes it, or why there is none, and the
	reasons of the pack in sentences."""
	reasons = _reasons(preview.get("reasons"))
	why = tuple(_sentence_or_code(code, params) for code, params in reasons)
	states = tuple(reason_state(code) for code, _params in reasons)
	voucher = preview.get("voucher")
	if isinstance(voucher, Mapping):
		what = _what(preview.get("action"), voucher)
		return ProposalView(
			Sentence(PROPOSED, {"what": what}), describe_voucher(voucher), why, what=what, why_states=states
		)
	against = _against(reasons)
	if against is None:
		headline = Sentence(NO_VOUCHER_BARE)
	else:
		template = NO_VOUCHER.get(str(preview.get("status")), NO_VOUCHER_WHY)
		headline = Sentence(template, {"reason": against})
	unchecked = set(VOUCHER_CHECKS) | ACTION_VOUCHER_CHECKS.get(str(preview.get("action")), frozenset())
	if not any(_member(code) in IBAN_CODES for code, _params in reasons):
		unchecked.add(PARTY_CHECK)
	return ProposalView(headline, None, why, frozenset(unchecked), why_states=states)


def describe_label(preview: Mapping[str, object]) -> ProposalView:
	"""The proposal of a label: the kind the model read, and that it posts nothing."""
	kind = preview.get("label")
	if kind in LABEL_KINDS:
		headline = Sentence(LABELLED, {"kind": Term(LABEL_KINDS[kind])})  # type: ignore[index]
	else:
		headline = Sentence(UNLABELLED)
	return ProposalView(headline, None, (Sentence(LABEL_POSTS_NOTHING),), why_states=("info",))


TEXTS = tuple(
	dict.fromkeys(
		(
			*PHRASES.values(),
			*VARIANTS.values(),
			*NAMES.values(),
			*TAX_NAMES.values(),
			*TITLES.values(),
			*REMEMBER_TEXTS,
			*SUMMARIES.values(),
			PROPOSED,
			*WHAT.values(),
			WHAT_JOURNAL,
			WHAT_RECEIPT,
			WHAT_PAYMENT,
			WHAT_RECEIPT_ON_ACCOUNT,
			WHAT_PAYMENT_ON_ACCOUNT,
			WHAT_VOUCHER,
			*NO_VOUCHER.values(),
			NO_VOUCHER_BARE,
			NO_VOUCHER_WHY,
			UNKNOWN_REASON,
			*(text for pair in LEADS.values() for text in pair),
			*LEAD_ROW,
			WITH_BOTH,
			WITH_PARTY,
			WITH_TEXT,
			*DIRECTIONS.values(),
			AMOUNT_WITH_DIRECTION,
			*(label for _key, label in ROWS),
			VOUCHER_TITLE,
			*PAYMENT_TYPES.values(),
			*VOUCHER_LABELS,
			*LABEL_KINDS.values(),
			LABELLED,
			UNLABELLED,
			LABEL_POSTS_NOTHING,
		)
	)
)
"""Every English text of the views, for the test of the translations; ERPNext's own terms are not among them."""
