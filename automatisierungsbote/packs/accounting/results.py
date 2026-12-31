"""What a function of the accounting pack concludes, and why.

Every function returns a `Result`: certain, not certain or not applicable, with the reasons that led there. A reason
is a code from `Code` with parameters; it carries no free text, so it can be stored, counted and translated. Values
in the parameters are strings, so a result compares and prints the same on every site."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum


class Status(StrEnum):
	CERTAIN = "certain"
	NOT_CERTAIN = "not certain"
	NOT_APPLICABLE = "not applicable"


class Code(StrEnum):
	"""The reason codes of the accounting pack. A code is part of the public contract and is never renamed."""

	# Input fields and settings
	FIELD_UNKNOWN = "field_unknown"
	FIELD_INVALID = "field_invalid"
	SETTING_INVALID = "setting_invalid"
	BANKBOTE_MISSING = "bankbote_missing"
	BANKBOTE_REFUSED = "bankbote_refused"
	BANKBOTE_NOTICE = "bankbote_notice"
	TEXT_NOT_SEARCHED = "text_not_searched"
	AMOUNT_KNOWN = "amount_known"
	AMOUNT_CONFLICT = "amount_conflict"
	AMOUNT_ZERO = "amount_zero"
	OWN_ACCOUNT_UNKNOWN = "own_account_unknown"
	CURRENCY_MISMATCH = "currency_mismatch"
	DIRECTION_DOES_NOT_FIT = "direction_does_not_fit"
	# Own-account transfers
	COUNTERPARTY_NOT_OWN_ACCOUNT = "counterparty_not_own_account"
	COUNTERPARTY_IS_SAME_ACCOUNT = "counterparty_is_same_account"
	SEVERAL_OWN_ACCOUNTS_WITH_IBAN = "several_own_accounts_with_iban"
	COUNTERPARTY_IS_OWN_ACCOUNT = "counterparty_is_own_account"
	NOT_A_SERVICE_TRANSFER = "not_a_service_transfer"
	SERVICE_TRANSFER_EVENT = "service_transfer_event"
	TRANSFER_PAIRED = "transfer_paired"
	TRANSFER_LEG_ALONE = "transfer_leg_alone"
	COUNTERPART_MISSING = "counterpart_missing"
	SEVERAL_MIRRORS = "several_mirrors"
	MIRROR_AMBIGUOUS = "mirror_ambiguous"
	MIRROR_DATE_UNKNOWN = "mirror_date_unknown"
	TRANSFER_LEG_POSTING = "transfer_leg_posting"
	TRANSIT_BALANCE = "transit_balance"
	# Invoice payments
	INVOICE_NUMBER_FOUND = "invoice_number_found"
	NO_INVOICE_NAMED = "no_invoice_named"
	INVOICE_NUMBER_NOT_FOUND = "invoice_number_not_found"
	NAMED_INVOICE_NOT_OPEN = "named_invoice_not_open"
	SEVERAL_INVOICES_NAMED = "several_invoices_named"
	AMOUNT_EQUALS_OUTSTANDING = "amount_equals_outstanding"
	PARTIAL_PAYMENT = "partial_payment"
	OVERPAYMENT = "overpayment"
	COUNTERPARTY_IBAN_OF_PARTY = "counterparty_iban_of_party"
	COUNTERPARTY_IBAN_NOT_OF_PARTY = "counterparty_iban_not_of_party"
	COUNTERPARTY_IBAN_NOT_CHECKED = "counterparty_iban_not_checked"
	COUNTERPARTY_IBAN_OF_OTHER_PARTY = "counterparty_iban_of_other_party"
	COUNTERPARTY_IBAN_OF_NO_OTHER_PARTY = "counterparty_iban_of_no_other_party"
	# Payments to the party of the counterparty
	PARTY_FROM_MASTER_DATA = "party_from_master_data"
	NO_PARTY_OF_COUNTERPARTY = "no_party_of_counterparty"
	PARTY_TYPE_NOT_PAID = "party_type_not_paid"
	SHARED_IDENTIFIER = "shared_identifier"
	INVOICES_NAMED = "invoices_named"
	INVOICE_AMOUNT_UNIQUE = "invoice_amount_unique"
	SEVERAL_INVOICES_FIT = "several_invoices_fit"
	INVOICE_OF_NAMED_PERIOD = "invoice_of_named_period"
	INVOICE_OF_BOOKING_MONTH = "invoice_of_booking_month"
	NAMED_PERIOD_WITHOUT_INVOICE = "named_period_without_invoice"
	NO_OPEN_INVOICE = "no_open_invoice"
	PAYMENT_ON_ACCOUNT = "payment_on_account"
	PARTIAL_PAYMENT_NAMED = "partial_payment_named"
	CASH_DISCOUNT_POSSIBLE = "cash_discount_possible"
	INVOICE_OF_OTHER_PARTY = "invoice_of_other_party"
	INVOICE_ON_HOLD = "invoice_on_hold"
	INVOICE_OUTSIDE_WINDOW = "invoice_outside_window"
	INVOICES_WITHIN_WINDOW = "invoices_within_window"
	PARTY_ACTIVE = "party_active"
	PARTY_DISABLED = "party_disabled"
	PARTY_FROZEN = "party_frozen"
	PARTY_ON_HOLD = "party_on_hold"
	PARTY_OF_MASTER_DATA = "party_of_master_data"
	PARTY_NOT_OF_MASTER_DATA = "party_not_of_master_data"
	# Fees and interest
	BANK_FEE = "bank_fee"
	INTEREST = "interest"
	NOT_FEE_OR_INTEREST = "not_fee_or_interest"
	FEE_AND_INTEREST = "fee_and_interest"
	COUNTERPARTY_IS_OWN_BANK = "counterparty_is_own_bank"
	COUNTERPARTY_NOT_OWN_BANK = "counterparty_not_own_bank"
	AMOUNT_ABOVE_BOUND = "amount_above_bound"
	PROPOSAL_ONLY = "proposal_only"
	# Liabilities
	COUNTERPARTY_NOT_A_PAYEE = "counterparty_not_a_payee"
	LIABILITY_MATCHED = "liability_matched"
	NO_LIABILITY_MATCHES_AMOUNT = "no_liability_matches_amount"
	SEVERAL_LIABILITIES_MATCH = "several_liabilities_match"
	PERIOD_MATCHES_REFERENCE = "period_matches_reference"
	PERIOD_NOT_IN_REFERENCE = "period_not_in_reference"
	PERIOD_MISMATCH = "period_mismatch"
	NEAREST_LIABILITY = "nearest_liability"
	NEAREST_LIABILITY_UNCLEAR = "nearest_liability_unclear"
	OLDEST_OF_EQUAL_LIABILITIES = "oldest_of_equal_liabilities"
	NO_LIABILITY_NEAR_AMOUNT = "no_liability_near_amount"
	# Postings to a fixed account
	FIXED_ACCOUNT_POSTING = "fixed_account_posting"
	DIRECTION_NOT_ALLOWED = "direction_not_allowed"
	ACCOUNT_ALLOWED = "account_allowed"
	ACCOUNT_NOT_ALLOWED = "account_not_allowed"
	AMOUNT_WITHIN_BOUND = "amount_within_bound"
	DIRECT_DEBIT_RETURN = "direct_debit_return"
	RETURN_AMOUNTS_UNKNOWN = "return_amounts_unknown"
	RETURN_AMOUNTS_DIFFER = "return_amounts_differ"
	RETURN_ACCOUNT_NOT_SET = "return_account_not_set"
	# The tax office and the municipality
	TAX_TEXT_READ = "tax_text_read"
	TAX_PART = "tax_part"
	TAX_TEXT_NOT_UNDERSTOOD = "tax_text_not_understood"
	TAX_TYPE_UNKNOWN = "tax_type_unknown"
	TAX_AMOUNT_NOT_ASSIGNED = "tax_amount_not_assigned"
	TAX_PARTS_DO_NOT_ADD_UP = "tax_parts_do_not_add_up"
	TAX_PERIOD_NOT_ALLOWED = "tax_period_not_allowed"
	TRADE_TAX_SEVERAL_DUE_DATES = "trade_tax_several_due_dates"
	TAX_LIABILITY_CLEARED = "tax_liability_cleared"
	TAX_LIABILITY_NOT_OPEN = "tax_liability_not_open"
	OLDER_TAX_LIABILITY_OPEN = "older_tax_liability_open"
	TAX_REFUND_OF_POSTED_LIABILITY = "tax_refund_of_posted_liability"
	# Proposals from history
	HISTORY_UNANIMOUS = "history_unanimous"
	HISTORY_BOOKING = "history_booking"
	HISTORY_TOO_SHORT = "history_too_short"
	HISTORY_NOT_UNANIMOUS = "history_not_unanimous"
	HISTORY_NO_COUNTERPARTY = "history_no_counterparty"
	HISTORY_COUNTERPARTY_OF_OWN_RULE = "history_counterparty_of_own_rule"
	HISTORY_SHARED_IDENTIFIER = "history_shared_identifier"
	HISTORY_OTHER_PARTY = "history_other_party"
	NO_PARTY_PAID = "no_party_paid"
	# The candidate a model chose
	CANDIDATE_CHOSEN = "candidate_chosen"
	CANDIDATE_NONE = "candidate_none"
	CANDIDATE_UNKNOWN = "candidate_unknown"
	CANDIDATE_NOT_BOOKABLE = "candidate_not_bookable"
	CANDIDATE_INVOICE_NOT_OPEN = "candidate_invoice_not_open"
	# Guards
	COUNTERPARTY_STOPPED = "counterparty_stopped"
	COUNTERPARTY_NOT_STOPPED = "counterparty_not_stopped"
	AMOUNT_WITHIN_CAP = "amount_within_cap"
	AMOUNT_ABOVE_CAP = "amount_above_cap"
	AMOUNT_CAP_NOT_SET = "amount_cap_not_set"
	DATE_ON_OR_AFTER_START = "date_on_or_after_start"
	DATE_BEFORE_START = "date_before_start"
	PERIOD_OPEN = "period_open"
	PERIOD_CLOSED = "period_closed"
	ROW_NOT_ALLOCATED = "row_not_allocated"
	ROW_ALREADY_ALLOCATED = "row_already_allocated"
	CURRENCY_OF_ACCOUNT = "currency_of_account"
	# Checks of the vouchers on a site
	TRANSACTION_SUBMITTED = "transaction_submitted"
	TRANSACTION_NOT_SUBMITTED = "transaction_not_submitted"
	COMPANY_OF_RULE = "company_of_rule"
	COMPANY_MISMATCH = "company_mismatch"
	NOT_RECONCILED_ELSEWHERE = "not_reconciled_elsewhere"
	RECONCILED_ELSEWHERE = "reconciled_elsewhere"
	AUTOMATIC_ALLOWED = "automatic_allowed"
	PROPOSED_INVOICE_OF_ROW_MONTH = "proposed_invoice_of_row_month"
	PROPOSED_SHARED_ACCOUNT = "proposed_shared_account"
	PROPOSED_NEAREST_LIABILITY = "proposed_nearest_liability"
	PROPOSED_RETURN = "proposed_return"
	PROPOSED_INTEREST = "proposed_interest"
	PROPOSED_FROM_HISTORY = "proposed_from_history"
	VOUCHER_BALANCES = "voucher_balances"
	VOUCHER_UNBALANCED = "voucher_unbalanced"
	NO_TAX_LINE = "no_tax_line"
	TAX_LINE = "tax_line"
	TAX_LIABILITY_DEBITED = "tax_liability_debited"
	TAX_ACCOUNTS_OF_RULE = "tax_accounts_of_rule"
	# The shadow comparison
	ROW_NOT_RECONCILED = "row_not_reconciled"
	ROW_PARTLY_RECONCILED = "row_partly_reconciled"
	ROW_CANCELLED = "row_cancelled"
	VOUCHER_AGREES = "voucher_agrees"
	NO_VOUCHER_PROPOSED = "no_voucher_proposed"
	SEVERAL_VOUCHERS = "several_vouchers"
	OTHER_VOUCHER_KIND = "other_voucher_kind"
	OTHER_ACCOUNTS = "other_accounts"
	OTHER_AMOUNTS = "other_amounts"
	OTHER_PARTY = "other_party"
	OTHER_COST_CENTER = "other_cost_center"
	OTHER_INVOICE = "other_invoice"
	OTHER_ALLOCATION = "other_allocation"
	OTHER_DATE = "other_date"


@dataclass(frozen=True)
class Reason:
	code: Code
	params: tuple[tuple[str, str], ...] = ()

	def param(self, key: str) -> str | None:
		return dict(self.params).get(key)


def reason(code: Code, **params: object) -> Reason:
	"""A reason with its parameters as strings, sorted by name."""
	return Reason(Code(code), tuple(sorted((key, text(value)) for key, value in params.items())))


def text(value: object) -> str:
	if isinstance(value, date):
		return value.isoformat()
	if isinstance(value, tuple | list):
		return ",".join(text(item) for item in value)
	return str(value)


@dataclass(frozen=True)
class Result[T]:
	status: Status
	reasons: tuple[Reason, ...]
	value: T | None = None
	candidates: tuple[T, ...] = field(default=())

	@property
	def certain(self) -> bool:
		return self.status is Status.CERTAIN

	def codes(self) -> tuple[Code, ...]:
		return tuple(item.code for item in self.reasons)


def certain[T](value: T, *reasons: Reason) -> Result[T]:
	return Result(Status.CERTAIN, reasons, value)


def not_certain[T](*reasons: Reason, candidates: tuple[T, ...] = ()) -> Result[T]:
	return Result(Status.NOT_CERTAIN, reasons, None, candidates)


def not_applicable[T](*reasons: Reason) -> Result[T]:
	return Result(Status.NOT_APPLICABLE, reasons)


class Side(StrEnum):
	DEBIT = "debit"
	CREDIT = "credit"


class Role(StrEnum):
	"""The accounts a posting names by their role; the adapter of a site resolves a role to its account."""

	BANK = "bank"
	TRANSIT = "transit"
	FEE_EXPENSE = "fee_expense"
	INTEREST_INCOME = "interest_income"
	LIABILITY = "liability"
	ACCOUNT = "account"


@dataclass(frozen=True)
class PostingLine:
	"""One line of a posting. `qualifier` says which account of the role: the own account key for `bank`, the
	account role of the liability for `liability`, the ledger account itself for `account`; `party` is the party the
	line belongs to, if any."""

	role: Role
	side: Side
	amount: Decimal
	qualifier: str | None = None
	party: str | None = None


@dataclass(frozen=True)
class Posting:
	"""A balanced posting as data: the lines, the date it is posted on, its currency and whether it may only be
	proposed, never posted automatically."""

	posting_date: date
	currency: str
	lines: tuple[PostingLine, ...]
	proposal_only: bool = False
