"""The settings of the accounting pack for one company, read from the values of its Bank Posting Settings and from
the bank-side settings of the company in Bankbote, and the problems that keep the Bank Posting Settings from being
saved.

The bank-side settings (transit account, fee account, transfer window, patterns of invoice numbers) exist only in
Bankbote's Reconciliation Settings; the pack reads them as `bankbote.interface.bank_settings` answers them and keeps
no copy. Without them nothing is certain (`bank_settings_found`). Bankbote saves a pattern only in the family's
safe subset, which `core.pattern` reads.

Two fields hold JSON, because their entries need lists of their own:

- `own_banks`: per Bank Account of the company, how its own bank appears as the counterparty of a fee or interest
  row: `{"<Bank Account>": {"names": ["..."], "ibans": ["..."]}}`;
- `liabilities`: the liability accounts by role, with the period their liabilities are counted in, and the payees
  of the liabilities: `{"accounts": [{"role": "wage_tax", "account": "<Account>", "period": "month"}],
  "payees": [{"roles": ["wage_tax"], "ibans": ["..."], "creditor_ids": ["..."], "party": "<Party>"}]}`.

Reading never raises: what cannot be read is left empty, so the decisions that need it are not certain. The checks
before saving name each problem with the field it is in."""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from automatisierungsbote.core.names import is_name
from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee
from automatisierungsbote.packs.accounting.normalise import is_unknown, normalise_iban
from automatisierungsbote.packs.accounting.reading import (
	GRANULARITIES,
	NamedCounterparties,
	site_amount,
	site_date,
)

DEFAULT_WINDOW_DAYS = 5
SEPARATOR = re.compile(r"[\n,;]")
OWN_BANK_KEYS = frozenset({"names", "ibans"})
LIABILITY_KEYS = frozenset({"accounts", "payees"})
LIABILITY_ACCOUNT_KEYS = frozenset({"role", "account", "period"})
PAYEE_KEYS = frozenset({"roles", "ibans", "creditor_ids", "party"})

ACCOUNT_FIELDS: Mapping[str, tuple[str, ...]] = {
	"interest_income_account": ("Income",),
	"liabilities": ("Liability",),
}
"""The fields that name ledger accounts, with the root types their accounts may have."""
CASH_TYPES = frozenset({"Bank", "Cash"})
TAX_TYPE = "Tax"


class TEXTS(StrEnum):
	"""The messages of the problems; `{0}` is the label of the field, `{1}` the value at fault."""

	IBAN = "{0} holds an IBAN with wrong check digits: {1}."
	AMOUNT = "{0} must not be negative."
	FORM = "{0} does not have the documented form."
	MISSING = "{0} names an account that does not exist."
	COMPANY = "{0} names an account of another company."
	GROUP = "{0} names a group account."
	DISABLED = "{0} names a disabled account."
	KIND = "{0} names an account of the wrong root type."
	TAX = "{0} names a tax account, which only a liability account may be."
	BANK_ACCOUNT = "{0} names a Bank Account that is not a Bank Account of the company."


@dataclass(frozen=True)
class Problem:
	field: str
	text: TEXTS
	detail: str = ""


@dataclass(frozen=True)
class OwnBank:
	names: tuple[str, ...] = ()
	ibans: tuple[str, ...] = ()


@dataclass(frozen=True)
class LiabilityAccount:
	role: str
	account: str
	period: str = "month"


@dataclass(frozen=True)
class AccountInfo:
	"""What the site knows of a ledger account that a setting names."""

	company: str
	root_type: str
	account_type: str
	is_group: bool
	disabled: bool


@dataclass(frozen=True)
class BankPostingSettings:
	company: str
	start_date: date | None = None
	transit_account: str | None = None
	window_days: int | None = DEFAULT_WINDOW_DAYS
	max_automatic_amount: Decimal | None = None
	sales_invoice_pattern: str | None = None
	purchase_invoice_pattern: str | None = None
	fee_expense_account: str | None = None
	interest_income_account: str | None = None
	own_banks: tuple[tuple[str, OwnBank], ...] = ()
	service_bank_account: str | None = None
	service_event_codes: tuple[str, ...] = ()
	service_counterparty_ibans: tuple[str, ...] = ()
	liability_accounts: tuple[LiabilityAccount, ...] = ()
	payees: tuple[LiabilityPayee, ...] = field(default=())
	stopped_ibans: tuple[str, ...] = ()
	bank_settings_found: bool = False
	"""Whether Bankbote answered enabled Reconciliation Settings for the company."""

	def own_bank(self, bank_account: str) -> OwnBank:
		return dict(self.own_banks).get(bank_account, OwnBank())

	def liability_account(self, role: str) -> LiabilityAccount | None:
		return next((item for item in self.liability_accounts if item.role == role), None)


def named_counterparties(settings: BankPostingSettings) -> NamedCounterparties:
	"""The counterparties the settings name for rules of their own, each once: the IBANs of the payment service and
	the IBANs and creditor ids of the payees of the liabilities."""
	return NamedCounterparties(
		tuple(dict.fromkeys(settings.service_counterparty_ibans)),
		tuple(dict.fromkeys(iban for payee in settings.payees for iban in payee.ibans)),
		tuple(dict.fromkeys(item for payee in settings.payees for item in payee.creditor_ids)),
	)


def lines(value: object) -> tuple[str, ...]:
	"""The entries of a field that holds one per line or separated by commas, or of a list of strings."""
	items = SEPARATOR.split(value) if isinstance(value, str) else value if isinstance(value, list) else []
	return tuple(item.strip() for item in items if isinstance(item, str) and item.strip())


def _text(value: object) -> str | None:
	return None if is_unknown(value) or not isinstance(value, str) else value.strip()


def _json(value: object) -> object:
	if not isinstance(value, str):
		return value
	if not value.strip():
		return None
	try:
		return json.loads(value)
	except ValueError:
		return False


def _strings(value: object) -> bool:
	return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _own_banks_form(value: object) -> bool:
	return isinstance(value, dict) and all(
		isinstance(key, str)
		and isinstance(entry, dict)
		and set(entry) <= OWN_BANK_KEYS
		and all(_strings(item) for item in entry.values())
		for key, entry in value.items()
	)


def _liability_form(value: object) -> bool:
	if not isinstance(value, dict) or not set(value) <= LIABILITY_KEYS:
		return False
	accounts, payees = value.get("accounts", []), value.get("payees", [])
	if not isinstance(accounts, list) or not isinstance(payees, list):
		return False
	roles = []
	for account in accounts:
		if (
			not isinstance(account, dict)
			or not set(account) <= LIABILITY_ACCOUNT_KEYS
			or not is_name(account.get("role"))
			or not _text(account.get("account"))
			or account.get("period", "month") not in GRANULARITIES
		):
			return False
		roles.append(account["role"])
	if len(set(roles)) != len(roles):
		return False
	for payee in payees:
		if not isinstance(payee, dict) or not set(payee) <= PAYEE_KEYS:
			return False
		payee_roles, ibans, ids = payee.get("roles"), payee.get("ibans", []), payee.get("creditor_ids", [])
		if (
			not _strings(payee_roles)
			or not payee_roles
			or not set(payee_roles) <= set(roles)
			or not _strings(ibans)
			or not _strings(ids)
			or not (ibans or ids)
			or not (payee.get("party") is None or isinstance(payee.get("party"), str))
		):
			return False
	return True


def _ibans(values: Iterable[str]) -> tuple[str, ...]:
	return tuple(iban for iban in (normalise_iban(item) for item in values) if iban is not None)


def _window(bank: Mapping[str, object]) -> int | None:
	window = bank.get("transfer_window_days")
	if isinstance(window, bool) or not isinstance(window, int) or window < 0:
		return None
	return window


def read_settings(
	values: Mapping[str, object],
	stop_rows: Iterable[Mapping[str, object]],
	bank: Mapping[str, object] | None = None,
) -> BankPostingSettings:
	"""The settings of a company from the values of its document, the rows of its stop list and its bank-side
	settings as Bankbote answers them (None without Bankbote or without Reconciliation Settings of the company)."""
	found = isinstance(bank, Mapping) and bank.get("enabled") is True
	bank = bank if isinstance(bank, Mapping) else {}
	cap = site_amount(values.get("max_automatic_amount"))
	own = _json(values.get("own_banks"))
	own_banks = (
		tuple(
			(key, OwnBank(lines(entry.get("names")), _ibans(entry.get("ibans", ()))))
			for key, entry in own.items()
		)
		if _own_banks_form(own)
		else ()
	)
	liabilities = _json(values.get("liabilities"))
	accounts: tuple[LiabilityAccount, ...] = ()
	payees: tuple[LiabilityPayee, ...] = ()
	if _liability_form(liabilities):
		accounts = tuple(
			LiabilityAccount(item["role"], item["account"].strip(), item.get("period", "month"))
			for item in liabilities.get("accounts", [])
		)
		payees = tuple(
			LiabilityPayee(
				tuple(item["roles"]),
				_ibans(item.get("ibans", [])),
				lines(item.get("creditor_ids", [])),
				_text(item.get("party")),
			)
			for item in liabilities.get("payees", [])
		)
	return BankPostingSettings(
		company=_text(values.get("company")) or "",
		start_date=site_date(values.get("start_date")),
		transit_account=_text(bank.get("transit_account")),
		window_days=_window(bank) if found else None,
		max_automatic_amount=cap if cap is not None and cap > 0 else None,
		sales_invoice_pattern=_text(bank.get("sales_invoice_pattern")),
		purchase_invoice_pattern=_text(bank.get("purchase_invoice_pattern")),
		fee_expense_account=_text(bank.get("fee_account")),
		interest_income_account=_text(values.get("interest_income_account")),
		own_banks=own_banks,
		service_bank_account=_text(values.get("service_bank_account")),
		service_event_codes=lines(values.get("service_event_codes")),
		service_counterparty_ibans=_ibans(lines(values.get("service_counterparty_ibans"))),
		liability_accounts=accounts,
		payees=payees,
		stopped_ibans=_ibans(_text(row.get("iban")) or "" for row in stop_rows),
		bank_settings_found=found,
	)


def _iban_problems(name: str, values: Iterable[object]) -> list[Problem]:
	return [
		Problem(name, TEXTS.IBAN, value if isinstance(value, str) else "")
		for value in values
		if normalise_iban(value) is None
	]


def problems(values: Mapping[str, object], stop_rows: Iterable[Mapping[str, object]]) -> tuple[Problem, ...]:
	"""What keeps the settings from being saved, apart from the accounts, which `account_problems` checks."""
	found: list[Problem] = []
	cap = site_amount(values.get("max_automatic_amount") or 0)
	if cap is None or cap < 0:
		found.append(Problem("max_automatic_amount", TEXTS.AMOUNT))
	found += _iban_problems("service_counterparty_ibans", lines(values.get("service_counterparty_ibans")))
	own = _json(values.get("own_banks"))
	if own is not None:
		if not _own_banks_form(own):
			found.append(Problem("own_banks", TEXTS.FORM))
		else:
			found += _iban_problems(
				"own_banks", (iban for entry in own.values() for iban in entry.get("ibans", []))
			)
	liabilities = _json(values.get("liabilities"))
	if liabilities is not None:
		if not _liability_form(liabilities):
			found.append(Problem("liabilities", TEXTS.FORM))
		payees = liabilities.get("payees", []) if isinstance(liabilities, dict) else []
		found += _iban_problems(
			"liabilities",
			(
				iban
				for payee in (payees if isinstance(payees, list) else [])
				if isinstance(payee, dict) and _strings(payee.get("ibans", []))
				for iban in payee.get("ibans", [])
			),
		)
	found += _iban_problems("stopped_counterparties", (row.get("iban") for row in stop_rows))
	return tuple(found)


def account_problems(
	company: str, accounts: Mapping[str, AccountInfo | None] | Iterable[tuple[str, AccountInfo | None]]
) -> tuple[Problem, ...]:
	"""What is wrong with the ledger accounts the settings name, by field: the account must exist, belong to the
	company, be a ledger and not a group, be enabled and have a root type the field allows. A tax account is only
	allowed as a liability account of root type Liability, which a liability payment debits."""
	items = accounts.items() if isinstance(accounts, Mapping) else accounts
	found: list[Problem] = []
	for name, account in items:
		if account is None:
			found.append(Problem(name, TEXTS.MISSING))
			continue
		if account.company != company:
			found.append(Problem(name, TEXTS.COMPANY))
		if account.is_group:
			found.append(Problem(name, TEXTS.GROUP))
		if account.disabled:
			found.append(Problem(name, TEXTS.DISABLED))
		if account.root_type not in ACCOUNT_FIELDS[name]:
			found.append(Problem(name, TEXTS.KIND))
		if account.account_type == TAX_TYPE and not (
			name == "liabilities" and account.root_type == "Liability"
		):
			found.append(Problem(name, TEXTS.TAX))
	return tuple(dict.fromkeys(found))


def bank_account_problems(
	company: str, bank_accounts: Iterable[tuple[str, str | None]]
) -> tuple[Problem, ...]:
	"""The Bank Accounts the settings name, by field with the company each belongs to as a company account, or
	`None` when it is none."""
	return tuple(Problem(name, TEXTS.BANK_ACCOUNT) for name, owner in bank_accounts if owner != company)


MOVED_TO_BANKBOTE = {
	"transit_account": "transit_account",
	"fee_expense_account": "fee_account",
	"transfer_window_days": "transfer_window_days",
	"sales_invoice_pattern": "sales_invoice_pattern",
	"purchase_invoice_pattern": "purchase_invoice_pattern",
}
"""The fields the Bank Posting Settings had that Bankbote's Reconciliation Settings hold, by their old name."""
BANKBOTE_WINDOW = range(1, 32)
BANKBOTE_DEFAULT_WINDOW = 5


def bankbote_copy(
	old: Mapping[str, object], current: Mapping[str, object]
) -> tuple[dict[str, object], tuple[str, ...]]:
	"""What the one-time copy writes into Bankbote's settings of a company from the values its Bank Posting Settings
	kept: a value only into a field that is empty there (the transfer window only over Bankbote's default), and the
	old fields whose value it does not copy because Bankbote's settings cannot hold it, so that the copy says so."""
	changes: dict[str, object] = {}
	skipped: list[str] = []
	for name, target in MOVED_TO_BANKBOTE.items():
		value = old.get(name)
		if value in (None, ""):
			continue
		if target == "transfer_window_days":
			if isinstance(value, bool) or not isinstance(value, int) or value not in BANKBOTE_WINDOW:
				skipped.append(name)
			elif current.get(target) in (None, 0, BANKBOTE_DEFAULT_WINDOW):
				changes[target] = value
		elif not current.get(target):
			changes[target] = value
	return changes, tuple(skipped)
