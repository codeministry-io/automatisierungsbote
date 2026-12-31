"""The parts the previews of the actions of the accounting pack share: what a decision on a row would post, as data.

Each action builds its preview in its own module below `actions/` and reads nothing and writes nothing: the adapter
of the site gathers the `Context` of a row (the row, the state of the row on the site, the settings, the own
accounts, the candidate rows, the open invoices and liabilities, the parties of the counterparty's account) and
the build turns it into the preview with `build_preview`. The preview holds the decision of the pack with its reasons, the voucher the action would create
with every account resolved, and the results of the guards, which the checks of the pack read. A voucher is only
there when the decision is certain and every account is known.

The rule the action runs for is passed in the parameters under `rule`, with its key, version and company; the
engine adds it. `remark` is an optional template of the voucher's remark, with the placeholders of `PLACEHOLDERS`."""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.packs.accounting.guards import (
	check_account_currency,
	check_amount_cap,
	check_not_allocated,
	check_period_open,
	check_start_date,
	check_stop_list,
)
from automatisierungsbote.packs.accounting.history import HistoryContext
from automatisierungsbote.packs.accounting.normalise import normalise_currency, same
from automatisierungsbote.packs.accounting.records import (
	BankRow,
	KnownParty,
	OpenInvoice,
	OpenLiability,
	OwnAccount,
)
from automatisierungsbote.packs.accounting.results import (
	Code,
	Posting,
	Result,
	Role,
	Side,
	Status,
	certain,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.settings import AccountInfo, BankPostingSettings
from automatisierungsbote.packs.accounting.shared import amount_of

DEFAULT_REMARK = "Bank Transaction {bank_transaction}, Automatisierungsbote"
PLACEHOLDERS = frozenset(
	{"rule_key", "rule_version", "bank_transaction", "posting_date", "amount", "currency", "invoice"}
)
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
MAX_REMARK = 500

REMARK = Parameter(
	"remark",
	ParameterType.TEXT,
	"Remark of the Voucher",
	"A template of the remark of the voucher with the placeholders below; empty, the default remark is written.",
	tuple(sorted(PLACEHOLDERS)),
	placeholder_help=(
		("amount", "the amount of the row, without its sign"),
		("bank_transaction", "the name of the Bank Transaction"),
		("currency", "the currency of the row"),
		("invoice", "the invoice the payment is for, where there is one"),
		("posting_date", "the posting date of the voucher"),
		("rule_key", "the key of the rule"),
		("rule_version", "the version of the rule"),
	),
)
JOURNAL_ENTRY = "Journal Entry"
PAYMENT_ENTRY = "Payment Entry"


@dataclass(frozen=True)
class SiteState:
	"""What the site knows of a row beyond its fields: whether it is submitted, the company of its Bank Account,
	whether its posting period is open, its unallocated amount, how many vouchers are linked to it and whether
	another app has reserved a voucher for it (`None` where the site has no such field)."""

	submitted: bool
	bank_account_company: str | None
	period_open: bool | None
	unallocated: Decimal | None
	linked_vouchers: int
	reserved_voucher: bool | None = None


@dataclass(frozen=True)
class SiteInvoice:
	"""An open invoice with the name of its document."""

	record: OpenInvoice
	name: str


@dataclass(frozen=True)
class Context:
	row: BankRow
	site: SiteState
	settings: BankPostingSettings
	own_accounts: tuple[OwnAccount, ...]
	candidates: tuple[BankRow, ...] = ()
	invoices: tuple[SiteInvoice, ...] = ()
	liabilities: tuple[OpenLiability, ...] = ()
	party_types: Mapping[tuple[str, str], str] = field(default_factory=dict)
	account_types: Mapping[str, str] = field(default_factory=dict)
	root_types: Mapping[str, str] = field(default_factory=dict)
	parties: tuple[KnownParty, ...] = ()
	linked_accounts: Mapping[str, AccountInfo] = field(default_factory=dict)
	"""The ledger accounts the link parameters of the rule name, as the site knows them."""
	history: HistoryContext | None = None
	"""For a proposal from history, the earlier bookings of the row's counterparty the site read."""


def _reasons(result: Result) -> list[dict[str, object]]:
	return [{"code": item.code.value, "params": dict(item.params)} for item in result.reasons]


def _rule(parameters: Mapping[str, object]) -> Mapping[str, object] | None:
	rule = parameters.get("rule")
	if (
		not isinstance(rule, Mapping)
		or not is_name(rule.get("key"))
		or not isinstance(rule.get("version"), int)
		or isinstance(rule.get("version"), bool)
		or rule["version"] < 1
		or not isinstance(rule.get("company"), str)
		or not rule["company"]
	):
		return None
	return rule


def remark(template: object, values: Mapping[str, object]) -> str | None:
	"""The remark of a voucher from its template: each `{name}` is replaced by its value. A name that is not a
	placeholder, a brace that is not part of one, or a remark longer than `MAX_REMARK` is no remark."""
	if not isinstance(template, str) or not template.strip():
		return None
	names = PLACEHOLDER.findall(template)
	if any(name not in PLACEHOLDERS for name in names):
		return None
	if "{" in PLACEHOLDER.sub("", template) or "}" in PLACEHOLDER.sub("", template):
		return None
	text = PLACEHOLDER.sub(lambda match: _plain(values.get(match[1])), template).strip()
	return text if len(text) <= MAX_REMARK else None


def _plain(value: object) -> str:
	if isinstance(value, date):
		return value.isoformat()
	return "" if value is None else str(value)


def guard_entry(result: Result) -> dict[str, object]:
	"""The result of a guard as the preview holds it under the name of its check: whether it passed and its first
	reason."""
	first = result.reasons[0]
	return {"passed": result.certain, "code": first.code.value, "params": dict(first.params)}


def _flag(passed: bool, yes: Code, no: Code, **params: object) -> dict[str, object]:
	return guard_entry(certain(True, reason(yes, **params)) if passed else not_certain(reason(no, **params)))


def guard_results(context: Context, rule: Mapping[str, object] | None) -> dict[str, dict[str, object]]:
	"""The results of the guards on the row, by the name of the check that reports them."""
	row, site, settings = context.row, context.site, context.settings
	amount = amount_of(row)
	allocated = None
	if site.unallocated is not None and isinstance(amount, Decimal):
		allocated = site.unallocated != abs(amount)
	company = rule.get("company") if rule else None
	companies = {row.company, site.bank_account_company, settings.company}
	elsewhere = site.linked_vouchers > 0 or site.reserved_voucher is True
	return {
		"bank.stop_list": guard_entry(check_stop_list(row, settings.stopped_ibans)),
		"bank.amount_cap": guard_entry(check_amount_cap(row, settings.max_automatic_amount)),
		"bank.start_date": guard_entry(check_start_date(row, settings.start_date)),
		"bank.period_open": guard_entry(check_period_open(site.period_open)),
		"bank.not_allocated": guard_entry(check_not_allocated(allocated)),
		"bank.account_currency": guard_entry(check_account_currency(row, context.own_accounts)),
		"bank.transaction_submitted": _flag(
			site.submitted, Code.TRANSACTION_SUBMITTED, Code.TRANSACTION_NOT_SUBMITTED
		),
		"bank.company_of_rule": _flag(
			isinstance(company, str) and companies == {company}, Code.COMPANY_OF_RULE, Code.COMPANY_MISMATCH
		),
		"bank.not_reconciled_elsewhere": _flag(
			not elsewhere,
			Code.NOT_RECONCILED_ELSEWHERE,
			Code.RECONCILED_ELSEWHERE,
			vouchers=site.linked_vouchers,
			reserved=site.reserved_voucher is True,
		),
	}


class Unresolved(Exception):
	"""An account role of a posting that the settings do not resolve; carries the setting at fault."""

	def __init__(self, setting: str) -> None:
		super().__init__(setting)
		self.setting = setting


def ledger(context: Context, role: Role, qualifier: str | None) -> str:
	"""The ledger account of a role of a posting, from the own accounts and the settings, or the account a line of
	the role `account` names itself; raises `Unresolved` when they do not name it."""
	settings = context.settings
	if role is Role.BANK:
		account = next(
			(
				item
				for item in context.own_accounts
				if same(item.key, qualifier) and same(item.company, settings.company)
			),
			None,
		)
		found = account.ledger_account if account else None
		setting = "bank_account"
	elif role is Role.LIABILITY:
		liability = settings.liability_account(qualifier or "")
		found = liability.account if liability else None
		setting = "liabilities"
	elif role is Role.ACCOUNT:
		found, setting = qualifier, "fixed_account"
	else:
		setting = {
			Role.TRANSIT: "transit_account",
			Role.FEE_EXPENSE: "fee_expense_account",
			Role.INTEREST_INCOME: "interest_income_account",
		}[role]
		found = getattr(settings, setting)
	if not found:
		raise Unresolved(setting)
	return found


def _lines(context: Context, posting: Posting) -> list[dict[str, object]]:
	lines = []
	for line in posting.lines:
		account = ledger(context, line.role, line.qualifier)
		party_type = None
		if line.party:
			party_type = context.party_types.get((line.qualifier or "", line.party))
			if not party_type:
				raise Unresolved("party_type")
		lines.append(
			{
				"role": line.role.value,
				"account": account,
				"account_type": context.account_types.get(account, ""),
				"debit": line.amount if line.side is Side.DEBIT else Decimal(0),
				"credit": line.amount if line.side is Side.CREDIT else Decimal(0),
				"party_type": party_type,
				"party": line.party,
				"bank_account": line.qualifier if line.role is Role.BANK else None,
			}
		)
	return lines


def remark_values(
	context: Context, rule: Mapping[str, object], posting_date: object, invoice: str | None
) -> dict:
	"""The values of the placeholders of a remark."""
	amount = amount_of(context.row)
	return {
		"rule_key": rule["key"],
		"rule_version": rule["version"],
		"bank_transaction": context.row.key,
		"posting_date": posting_date,
		"amount": abs(amount) if isinstance(amount, Decimal) else None,
		"currency": normalise_currency(context.row.currency),
		"invoice": invoice,
	}


def _journal_entry(context: Context, posting: Posting, text: str) -> dict[str, object]:
	return {
		"doctype": JOURNAL_ENTRY,
		"voucher_type": "Bank Entry",
		"company": context.settings.company,
		"posting_date": posting.posting_date,
		"cheque_no": context.row.key,
		"cheque_date": posting.posting_date,
		"user_remark": text,
		"bank_transaction": context.row.key,
		"currency": posting.currency,
		"amount": sum((line.amount for line in posting.lines if line.side is Side.DEBIT), Decimal(0)),
		"lines": _lines(context, posting),
	}


def build_preview(
	action: str,
	context: Context,
	parameters: Mapping[str, object],
	decide: Callable[[], tuple[Result, Callable[[Mapping[str, object]], dict[str, object] | None]]],
) -> dict[str, object]:
	"""The preview of an action: the rule, the guards on the row and, once the rule is valid, the decision `decide`
	returns with the voucher it makes for the rule; a voucher whose accounts or remark cannot be resolved makes the
	decision not certain, with the setting at fault."""
	rule = _rule(parameters)
	preview: dict[str, object] = {
		"action": action,
		"rule": dict(rule) if rule else None,
		"bank_transaction": context.row.key,
		"company": context.settings.company,
		"proposal_only": False,
		"voucher": None,
		"checks": guard_results(context, rule),
	}
	if rule is None:
		failed = not_certain(reason(Code.SETTING_INVALID, setting="rule"))
		return preview | {"status": failed.status.value, "reasons": _reasons(failed)}
	result, voucher_of = decide()
	preview |= {"status": result.status.value, "reasons": _reasons(result)}
	if not result.certain:
		return preview
	try:
		voucher = voucher_of(rule)
	except Unresolved as error:
		failed = not_certain(*result.reasons, reason(Code.SETTING_INVALID, setting=error.setting))
		return preview | {"status": failed.status.value, "reasons": _reasons(failed)}
	if voucher is None:
		failed = not_certain(*result.reasons, reason(Code.SETTING_INVALID, setting="remark"))
		return preview | {"status": failed.status.value, "reasons": _reasons(failed)}
	return preview | {"voucher": voucher}


def needs_bankbote(preview: Mapping[str, object]) -> dict[str, object]:
	"""The preview of a row of a company without Bankbote's bank-side settings: not certain, with the reason and
	without a voucher, unless the action does not apply to the row at all."""
	if preview.get("status") == Status.NOT_APPLICABLE.value:
		return dict(preview)
	failed = not_certain(reason(Code.BANKBOTE_MISSING))
	reasons = preview.get("reasons")
	return {
		**preview,
		"status": failed.status.value,
		"reasons": [*(reasons if isinstance(reasons, list) else []), *_reasons(failed)],
		"voucher": None,
	}


def refused_by_bankbote(preview: Mapping[str, object], code: str) -> dict[str, object]:
	"""The preview of a voucher Bankbote would not post now: not certain, with Bankbote's refusal code as the reason,
	so that the row goes to a person and no automatic posting or hit rate counts a voucher that would fail. The voucher
	stays in the preview for the person to see."""
	failed = not_certain(reason(Code.BANKBOTE_REFUSED, refusal=code))
	reasons = preview.get("reasons")
	return {
		**preview,
		"status": failed.status.value,
		"reasons": [*(reasons if isinstance(reasons, list) else []), *_reasons(failed)],
	}


def notices_of(answer: Mapping[str, object]) -> tuple[str, ...]:
	"""What Bankbote says of a voucher it books or would book, a text each: the message of a notice, else its code. A
	notice in a shape this version does not know is shown as it is, so that none is lost."""
	listed = answer.get("notices") or ()
	return tuple(
		str((item.get("message") or item.get("code")) if isinstance(item, Mapping) else item)
		for item in (listed if isinstance(listed, list | tuple) else (listed,))
	)


def with_notices(preview: Mapping[str, object], notices: Iterable[str]) -> dict[str, object]:
	"""The preview with what Bankbote says of its voucher as reasons that only add a note: Bankbote books the voucher,
	so the result stays as certain as it was."""
	reasons = preview.get("reasons")
	noted = [{"code": Code.BANKBOTE_NOTICE.value, "params": {"notice": text}} for text in notices]
	return {**preview, "reasons": [*(reasons if isinstance(reasons, list) else []), *noted]}


def remark_template(parameters: Mapping[str, object]) -> object:
	"""The template of the remark the rule gives, or the default."""
	return parameters.get("remark", DEFAULT_REMARK)


def journal_voucher(context: Context, parameters: Mapping[str, object], posting: Posting):
	"""How the Bank Entry of a posting is made for a rule; None for a remark that is not valid."""

	def voucher_of(rule: Mapping[str, object]) -> dict[str, object] | None:
		text = remark(remark_template(parameters), remark_values(context, rule, posting.posting_date, None))
		return None if text is None else _journal_entry(context, posting, text)

	return voucher_of
