"""The accounting pack on an ERPNext site: the facts of a Bank Transaction, the context a preview is built from, and
the vouchers the actions create and cancel.

The pack needs Bankbote: its bank-side settings come from `bankbote.interface.bank_settings` and every voucher is
built, posted, reconciled and read back by `bankbote.interface.book_voucher`, both looked up at call time and only
when Bankbote is installed. Without Bankbote, or without enabled Reconciliation Settings of the company, no decision
of the pack is certain (`plans.needs_bankbote`) and `execute` refuses.

Frappe is imported inside the functions, so that the pack can be imported without it. Everything runs as the session
user; the engine sets the acting user, and this module never switches users. `execute` and `undo` refuse a user
without the engine's role, and ERPNext's own permissions decide the rest: a user needs Accounts User for the
vouchers and the reconciliation.

The tests of this module run on a bench (`tests/test_accounting_site.py`)."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from automatisierungsbote.packs.accounting import (
	choice_classes,
	comparison,
	history,
	pickers,
	reading,
	suggestions,
	tax_accounts,
	views,
	vouchers,
)
from automatisierungsbote.packs.accounting.actions import BUILDERS, PARAMETERS, candidate_choice
from automatisierungsbote.packs.accounting.actions.history_proposal import HISTORY_PROPOSAL
from automatisierungsbote.packs.accounting.actions.invoice_payment import (
	INVOICE_PAYMENT,
	with_counterparty_parties,
)
from automatisierungsbote.packs.accounting.actions.liability_payment import LIABILITY_PAYMENT
from automatisierungsbote.packs.accounting.actions.party_payment import PARTY_PAYMENT, with_counterparty
from automatisierungsbote.packs.accounting.actions.tax_payment import TAX_PAYMENT, WAGE_TAX_ROLE
from automatisierungsbote.packs.accounting.actions.transfer_leg import TRANSFER_LEG
from automatisierungsbote.packs.accounting.checks import (
	ACTION_CHECKS,
	CHECKS,
	REQUIRED_TO_EXECUTE,
	no_tax_line,
)
from automatisierungsbote.packs.accounting.normalise import normalise_iban
from automatisierungsbote.packs.accounting.plans import (
	JOURNAL_ENTRY,
	PAYMENT_ENTRY,
	Context,
	SiteInvoice,
	SiteState,
	needs_bankbote,
	notices_of,
	refused_by_bankbote,
	with_notices,
)
from automatisierungsbote.packs.accounting.records import InvoiceKind, KnownParty
from automatisierungsbote.packs.accounting.results import Code
from automatisierungsbote.packs.accounting.settings import (
	AccountInfo,
	BankPostingSettings,
	named_counterparties,
	read_settings,
)
from automatisierungsbote.packs.accounting.transit import Balance, LedgerEntry, PostedLeg

ENGINE_ROLE = "Automatisierungsbote"
DECISION = "Automation Decision"
RULE = "Automation Rule"
CHUNK = 500
"""How many vouchers one query of the general ledger names."""
SETTINGS_DOCTYPE = "Bank Posting Settings"
BANKBOTE = "bankbote"
BANK_SETTINGS = "bankbote.interface.bank_settings"
BOOK_VOUCHER = "bankbote.interface.book_voucher"
CHECK_VOUCHER = "bankbote.interface.check_voucher"
DESCRIBE = "bankbote.interface.describe"
INTERFACE = 1
"""The version of Bankbote's interface the pack speaks."""
NOT_PERMITTED = "not_permitted"
BANK_TRANSACTION = "Bank Transaction"
# A field that an app may add to Bank Transaction to reserve a voucher for the row.
RESERVATION_FIELD = "reserved_voucher"
DECISION_FIELD = "automation_decision"
CUSTOM_FIELDS = {
	doctype: [
		{
			"fieldname": DECISION_FIELD,
			"label": "Automation Decision",
			"fieldtype": "Link",
			"options": "Automation Decision",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"insert_after": after,
		}
	]
	for doctype, after in (("Journal Entry", "user_remark"), ("Payment Entry", "remarks"))
}
"""The decision a voucher was posted for, on Journal Entry and Payment Entry; made on install and migrate."""
PARTY_DOCTYPES = {
	InvoiceKind.SALES: ("Sales Invoice", "Customer"),
	InvoiceKind.PURCHASE: ("Purchase Invoice", "Supplier"),
}


class Refused(Exception):
	"""An action that may not run: the user lacks the engine's role, the preview is not one to execute, or the row
	has changed since the preview was built."""


def _require_engine_role() -> None:
	import frappe

	if ENGINE_ROLE not in frappe.get_roles():
		raise frappe.PermissionError(f"the user lacks the role {ENGINE_ROLE}")


def transaction_values(name: str) -> dict[str, object]:
	"""The stock fields of a Bank Transaction and the structured fields the site has."""
	import frappe

	meta = frappe.get_meta(BANK_TRANSACTION)
	fields = [
		*reading.STOCK_FIELDS,
		*reading.structured_fields(field.fieldname for field in meta.fields).values(),
	]
	if meta.has_field(RESERVATION_FIELD):
		fields.append(RESERVATION_FIELD)
	values = frappe.db.get_value(BANK_TRANSACTION, name, fields, as_dict=True)
	if not values:
		raise frappe.DoesNotExistError(f"{BANK_TRANSACTION} {name} does not exist")
	return dict(values)


def bankbote(function: str):
	"""A function of Bankbote's interface, looked up now, or None when Bankbote is not installed, has no interface,
	speaks another version of it or does not offer the function."""
	import frappe

	if BANKBOTE not in frappe.get_installed_apps():
		return None
	try:
		described = frappe.get_attr(DESCRIBE)()
	except AttributeError, ImportError:
		return None
	if not isinstance(described, dict) or described.get("interface") != INTERFACE:
		return None
	if function.rsplit(".", 1)[-1] not in (described.get("functions") or ()):
		return None
	return frappe.get_attr(function)


def _bankbote_answer(function, spec: Mapping[str, object]) -> dict:
	"""The answer of a function of Bankbote's interface for a spec; a permission error of Bankbote or ERPNext becomes
	the refusal not_permitted."""
	import frappe

	try:
		answer = function(spec)
	except frappe.PermissionError as error:
		return {"ok": False, "reason": NOT_PERMITTED, "message": " ".join(str(error).split())}
	return answer if isinstance(answer, dict) else {"ok": False, "reason": "answer_invalid"}


def bankbote_verdict(voucher: Mapping[str, object], action: object) -> tuple[str | None, tuple[str, ...]]:
	"""Bankbote's refusal code for the voucher of a preview as the site stands now, without booking anything, None
	when Bankbote would book it and bankbote_missing without Bankbote's interface; and what it says of the voucher."""
	check = bankbote(CHECK_VOUCHER)
	if check is None:
		return Code.BANKBOTE_MISSING.value, ()
	answer = _bankbote_answer(check, vouchers.spec_of(voucher, action))
	if answer.get("ok") is True:
		return None, notices_of(answer)
	return str(answer.get("reason") or "refused"), ()


def bank_settings(company: str) -> dict | None:
	"""The bank-side settings of the company as Bankbote answers them, or None without Bankbote."""
	found = bankbote(BANK_SETTINGS)
	return found(company) if found else None


def load_settings(company: object) -> BankPostingSettings | None:
	import frappe

	if not isinstance(company, str) or not frappe.db.exists(SETTINGS_DOCTYPE, company):
		return None
	document = frappe.get_doc(SETTINGS_DOCTYPE, company)
	return read_settings(
		document.as_dict(),
		[row.as_dict() for row in document.stopped_counterparties],
		bank_settings(company),
	)


def own_accounts(company: str) -> tuple:
	"""The enabled company Bank Accounts of the company, with the currency of their ledger accounts."""
	import frappe

	rows = frappe.get_all(
		"Bank Account",
		filters={"company": company, "is_company_account": 1, "disabled": 0},
		fields=["name", "company", "account", "iban", "bank_account_no"],
		order_by="name",
	)
	return tuple(
		reading.own_account(
			{
				**row,
				"account_currency": frappe.get_cached_value("Account", row.account, "account_currency")
				if row.account
				else None,
			}
		)
		for row in rows
	)


BANK_ACCOUNT = "Bank Account"
INDEXED_FIELDS = ("iban", "bank_account_no")
"""The fields of Bank Account the party of a counterparty is looked up by; installing and migrating index them."""
PARTY_RECORDS = {
	"Customer": ["name", "disabled", "is_internal_customer as internal"],
	"Supplier": ["name", "disabled", "is_internal_supplier as internal"],
	"Employee": ["name", "status", "company"],
}


def _party_records(party_type: str, names: list[str]) -> dict[str, dict[str, object]]:
	"""What decides whether each party counts for a company, read by name: whether a Customer or Supplier is
	disabled and, if it is internal, the companies it may transact with; the status and company of an Employee."""
	import frappe

	rows = frappe.get_all(party_type, filters={"name": ["in", names]}, fields=PARTY_RECORDS[party_type])
	if party_type == "Employee":
		return {
			row.name: {"party_found": True, "party_status": row.status, "party_company": row.company}
			for row in rows
		}
	internal = sorted(row.name for row in rows if row.internal)
	companies: dict[str, list[str]] = {}
	if internal:
		for item in frappe.get_all(
			"Allowed To Transact With",
			filters={"parenttype": party_type, "parent": ["in", internal]},
			fields=["parent", "company"],
		):
			companies.setdefault(item.parent, []).append(item.company)
	return {
		row.name: {
			"party_found": True,
			"party_disabled": row.disabled,
			"party_internal": row.internal,
			"party_companies": tuple(companies.get(row.name, ())),
		}
		for row in rows
	}


def party_accounts(identifier: tuple[str, str]) -> list[dict[str, object]]:
	"""The enabled Bank Accounts of Customers, Suppliers and Employees that may carry the identifier, each with what
	decides whether its party counts (`reading.party_facts`): one look-up on the indexed IBAN or account number, and
	for the parties found one read by name per party type, and one of the companies an internal party may transact
	with."""
	import frappe

	field, values = reading.lookup_values(identifier)
	rows = frappe.get_all(
		BANK_ACCOUNT,
		filters={
			field: ["in", values],
			"is_company_account": 0,
			"disabled": 0,
			"party_type": ["in", list(reading.PARTY_TYPES)],
		},
		fields=[
			"name",
			"party_type",
			"party",
			"iban",
			"bank_account_no",
			"is_company_account",
			"disabled",
			"company",
		],
		order_by="name",
	)
	records: dict[tuple[str, str], dict[str, object]] = {}
	for party_type in reading.PARTY_TYPES:
		names = sorted({row.party for row in rows if row.party_type == party_type and row.party})
		if names:
			found = _party_records(party_type, names)
			records |= {(party_type, name): record for name, record in found.items()}
	return [{**row, **records.get((row.party_type, row.party), {"party_found": False})} for row in rows]


def provide(document) -> dict[str, object]:
	"""The facts of a Bank Transaction, read from the database."""
	values = transaction_values(document.name)
	settings = load_settings(values.get("company"))
	accounts = own_accounts(values["company"]) if values.get("company") else ()
	identifier = reading.counterparty_identifier(values)
	return reading.facts(
		values,
		service_account=settings.service_bank_account if settings else None,
		own_ibans=[account.iban for account in accounts if account.iban],
		stopped_ibans=settings.stopped_ibans if settings else None,
		party_accounts=party_accounts(identifier) if identifier else [],
		named=named_counterparties(settings) if settings else None,
	)


def period_open(company: str, posting_date: date | None, voucher_type: str) -> bool | None:
	"""Whether a voucher of that type may be posted on that date: after the date the company's accounts are frozen
	to, after the last Period Closing Voucher, and outside every closed Accounting Period. `None` without a date."""
	import frappe
	from frappe.utils import getdate

	if posting_date is None:
		return None
	frozen = frappe.db.get_value("Company", company, "accounts_frozen_till_date")
	if frozen and posting_date <= getdate(frozen):
		return False
	closed = frappe.db.get_value(
		"Period Closing Voucher", {"docstatus": 1, "company": company}, [{"MAX": "period_end_date"}]
	)
	if closed and posting_date <= getdate(closed):
		return False
	period = frappe.qb.DocType("Accounting Period")
	document = frappe.qb.DocType("Closed Document")
	found = (
		frappe.qb.from_(period)
		.join(document)
		.on(document.parent == period.name)
		.select(period.name)
		.where(
			(period.company == company)
			& (period.disabled == 0)
			& (document.closed == 1)
			& (document.document_type == voucher_type)
			& (period.start_date <= posting_date)
			& (period.end_date >= posting_date)
		)
		.limit(1)
	).run()
	return not found


def _candidates(row, accounts, settings: BankPostingSettings) -> tuple:
	"""The submitted rows of the company's other own accounts within the window: the possible other legs."""
	import frappe
	from frappe.utils import add_days

	if row.booking_date is None or settings.window_days is None:
		return ()
	names = frappe.get_all(
		BANK_TRANSACTION,
		filters={
			"docstatus": 1,
			"company": row.company,
			"name": ["!=", row.key],
			"bank_account": ["in", [account.key for account in accounts]],
			"date": [
				"between",
				[
					add_days(row.booking_date, -settings.window_days),
					add_days(row.booking_date, settings.window_days),
				],
			],
		},
		pluck="name",
		order_by="name",
	)
	return tuple(
		reading.bank_row(transaction_values(name), service_account=settings.service_bank_account)
		for name in names
	)


def _party_ibans(party_type: str, parties: set[str]) -> dict[str, tuple[str, ...]]:
	"""The IBANs of the parties' own Bank Accounts, matched exactly; ERPNext's party matching is not used."""
	import frappe

	if not parties:
		return {}
	rows = frappe.get_all(
		"Bank Account",
		filters={
			"party_type": party_type,
			"party": ["in", sorted(parties)],
			"is_company_account": 0,
			"disabled": 0,
		},
		fields=["party", "iban"],
	)
	found: dict[str, list[str]] = {}
	for item in rows:
		if item.iban:
			found.setdefault(item.party, []).append(item.iban)
	return {party: tuple(ibans) for party, ibans in found.items()}


def _discounts(doctype: str, names: list[str]) -> dict[str, date]:
	"""The last day a cash discount of the payment terms of each invoice applies, for the invoices that offer one; a
	discount without a date applies on every day."""
	import frappe

	found: dict[str, date] = {}
	if not names:
		return found
	for row in frappe.get_all(
		"Payment Schedule",
		filters={"parenttype": doctype, "parent": ["in", names], "discount": [">", 0]},
		fields=["parent", "discount_date"],
	):
		until = reading.site_date(row.discount_date) or date.max
		found[row.parent] = max(until, found.get(row.parent, until))
	return found


def _invoices(company: str) -> tuple[SiteInvoice, ...]:
	import frappe

	found = []
	for kind, (doctype, party_type) in PARTY_DOCTYPES.items():
		fields = [
			"name",
			"company",
			party_type.lower(),
			"outstanding_amount",
			"currency",
			"posting_date",
			"due_date",
		]
		if kind is InvoiceKind.PURCHASE:
			fields += ["bill_no", "on_hold"]
		rows = frappe.get_all(
			doctype,
			filters={"docstatus": 1, "company": company, "outstanding_amount": [">", 0], "is_return": 0},
			fields=fields,
			order_by="name",
		)
		ibans = _party_ibans(party_type, {row[party_type.lower()] for row in rows})
		discounts = _discounts(doctype, [row.name for row in rows])
		found += [
			SiteInvoice(
				replace(
					reading.open_invoice(row, kind, ibans.get(row[party_type.lower()], ())),
					on_hold=bool(row.get("on_hold")),
					discount_until=discounts.get(row.name),
				),
				row.name,
			)
			for row in rows
		]
	return tuple(found)


def _liabilities(settings: BankPostingSettings, until: date | None):
	"""The open liabilities of the liability accounts of the settings on a day, and the party type of each party on
	them. The entries are read without a date limit, because with ERPNext's immutable ledger the reversal of a voucher
	cancelled later lies after the day and must still take the voucher out (`reading.ledger_until`)."""
	import frappe

	liabilities, party_types = [], {}
	if until is None:
		return (), {}
	for item in settings.liability_accounts:
		entries = frappe.get_all(
			"GL Entry",
			filters={
				"account": item.account,
				"company": settings.company,
				"is_cancelled": 0,
			},
			fields=[
				"posting_date",
				"voucher_type",
				"voucher_no",
				"debit",
				"credit",
				"party_type",
				"party",
				"is_opening",
			],
			order_by="posting_date, creation",
			limit=0,
		)
		netted = reading.ledger_until(entries, until)
		found = (
			reading.open_liabilities(netted, item.role, settings.company, item.period)
			if netted is not None
			else None
		)
		liabilities += found or ()
		party_types |= {
			(item.role, entry["party"]): entry["party_type"] for entry in netted or () if entry["party"]
		}
	return tuple(liabilities), party_types


def _known_parties(values: Mapping[str, object], company: str) -> tuple[KnownParty, ...]:
	"""The Customers and Suppliers whose Bank Accounts carry the row's IBAN or account number and count for the
	company (`reading.counted_parties`), with their state (`_known_party`)."""
	identifier = reading.counterparty_identifier(values)
	if identifier is None or not company:
		return ()
	parties = reading.counted_parties(identifier, party_accounts(identifier), company)
	return tuple(
		found for party_type, party in parties if (found := _known_party(party_type, party)) is not None
	)


def _known_party(party_type: str, party: str) -> KnownParty | None:
	"""A party with whether it is disabled or frozen and whether the payments to a supplier are on hold today, as
	ERPNext decides it when it submits a Payment Entry; None for a Customer or Supplier the site does not have."""
	import frappe
	from frappe.utils import getdate, nowdate

	if party_type not in ("Customer", "Supplier"):
		return KnownParty(party_type, party)
	fields = ["disabled", "is_frozen"]
	if party_type == "Supplier":
		fields += ["on_hold", "hold_type", "release_date"]
	record = frappe.db.get_value(party_type, party, fields, as_dict=True)
	if not record:
		return None
	on_hold = bool(
		record.get("on_hold")
		and record.get("hold_type") in ("All", "Payments")
		and (not record.get("release_date") or getdate(nowdate()) < getdate(record.release_date))
	)
	return KnownParty(party_type, party, bool(record.disabled), bool(record.is_frozen), on_hold)


HISTORY_KEY_FIELDS = {
	reading.IBAN_IDENTIFIER: "bank_party_iban",
	reading.ACCOUNT_NUMBER_IDENTIFIER: "bank_party_account_number",
	history.NAME_IDENTIFIER: "bank_party_name",
}
"""The field of Bank Transaction each kind of key of a counterparty is looked up by; installing and migrating index
them."""


def _key_values(key: tuple[str, str], values: Mapping[str, object]) -> tuple[str, ...]:
	kind, value = key
	if kind == reading.IBAN_IDENTIFIER:
		return reading.iban_forms(value)
	if kind == reading.ACCOUNT_NUMBER_IDENTIFIER:
		return tuple(dict.fromkeys((value, value.lower())))
	return (str(values.get("bank_party_name") or "").strip(),)


def earlier_bookings(
	values: Mapping[str, object], row, key: tuple[str, str], limits: history.Thresholds
) -> tuple[history.EarlierBooking, ...]:
	"""The latest earlier rows of the counterparty of a row that are reconciled: of the same company, Bank Account and
	direction, dated before the row and at most `max_age_days` before it, at most `window` of them, looked up by the
	indexed field of the key and compared normalised; each with the submitted vouchers it is reconciled with and their
	shape. A row with a voucher that is no longer submitted, as an undone booking is, does not count."""
	import frappe

	if row.booking_date is None or not row.company or not row.account:
		return ()
	direction = "deposit" if (row.deposit or 0) > 0 else "withdrawal"
	since = row.booking_date - timedelta(days=limits.max_age_days)
	rows = frappe.get_all(
		BANK_TRANSACTION,
		filters={
			HISTORY_KEY_FIELDS[key[0]]: ["in", list(_key_values(key, values))],
			"company": row.company,
			"bank_account": row.account,
			"docstatus": 1,
			"status": "Reconciled",
			"name": ["!=", row.key],
			"date": ["between", [since, row.booking_date - timedelta(days=1)]],
			direction: [">", 0],
		},
		fields=["name", "date", "bank_party_iban", "bank_party_account_number", "bank_party_name"],
		order_by="date desc, name desc",
		limit=limits.window * 2,
	)
	same = [item for item in rows if history.history_key(item) == key][: limits.window]
	bank_ledger = frappe.db.get_value("Bank Account", row.account, "account")
	found = []
	for item in same:
		links = frappe.get_all(
			"Bank Transaction Payments",
			filters={"parent": item.name, "parenttype": BANK_TRANSACTION},
			fields=["payment_document", "payment_entry"],
			order_by="idx",
		)
		if not links or any(
			frappe.db.get_value(link.payment_document, link.payment_entry, "docstatus") != 1 for link in links
		):
			continue
		vouchers = [posted_voucher(link.payment_document, link.payment_entry) for link in links]
		found.append(
			history.EarlierBooking(
				item.name,
				reading.site_date(item.date),
				tuple((link.payment_document, link.payment_entry) for link in links),
				history.shape_of(vouchers, bank_ledger) if all(vouchers) else None,
			)
		)
	return tuple(found)


def _history(values: Mapping[str, object], row, settings: BankPostingSettings, parameters):
	"""What a proposal from history needs of a row: the key of its counterparty, its earlier bookings, what the company
	knows the counterparty as, whether it is stopped, and the parties of the master data."""
	limits = history.thresholds(parameters)
	key = history.history_key(values)
	identifier = reading.counterparty_identifier(values)
	accounts = own_accounts(row.company) if row.company else ()
	facts = reading.facts(
		values,
		service_account=settings.service_bank_account,
		own_ibans=[account.iban for account in accounts if account.iban],
		stopped_ibans=settings.stopped_ibans if settings.company else None,
		named=named_counterparties(settings) if settings.company else None,
	)
	bookings = (
		earlier_bookings(values, row, key, limits)
		if key is not None and isinstance(limits, history.Thresholds)
		else ()
	)
	return history.HistoryContext(
		key,
		bookings,
		facts.get("counterparty_known_as"),  # type: ignore[arg-type]
		facts.get("counterparty_stopped"),  # type: ignore[arg-type]
		reading.counted_parties(identifier, party_accounts(identifier), row.company) if identifier else (),
	)


def _history_targets(found: history.HistoryContext) -> tuple[tuple[KnownParty, ...], dict[str, AccountInfo]]:
	"""The parties and the accounts the earlier bookings were booked to, as the site knows them now."""
	shapes = {item.shape for item in found.bookings if item.shape is not None}
	parties = tuple(
		party
		for shape in sorted(shapes, key=str)
		if shape.kind == history.PARTY and (party := _known_party(shape.party_type, shape.party)) is not None  # type: ignore[arg-type]
	)
	accounts = {shape.account for shape in shapes if shape.kind == history.ACCOUNT and shape.account}
	return parties, account_infos(accounts)


def linked_accounts(action: str, parameters: Mapping[str, object]) -> dict[str, AccountInfo]:
	"""The ledger accounts the link parameters of the action name in the parameters of a rule, one or several each,
	as the site knows them; an account that does not exist is left out."""
	names = set()
	for parameter in PARAMETERS.get(action, ()):
		if parameter.document_type != "Account":
			continue
		value = parameters.get(parameter.key)
		values = value if isinstance(value, list | tuple) else (value,)
		names |= {item for item in values if isinstance(item, str) and item}
	return account_infos(names)


def account_infos(names) -> dict[str, AccountInfo]:
	"""The ledger accounts of these names as the site knows them; an account that does not exist is left out."""
	import frappe

	found = {}
	for account in sorted(names):
		values = frappe.db.get_value(
			"Account",
			account,
			["name", "company", "root_type", "account_type", "is_group", "disabled"],
			as_dict=True,
		)
		if values and values.name == account:
			found[account] = AccountInfo(
				company=values.company,
				root_type=values.root_type or "",
				account_type=values.account_type or "",
				is_group=bool(values.is_group),
				disabled=bool(values.disabled),
			)
	return found


def _chosen_entry(action: str, parameters: Mapping[str, object]) -> Mapping[str, object] | None:
	"""For the choice of a candidate, the entry of the list the model chose, which the parameters carry; else None."""
	given = parameters.get(candidate_choice.CHOICE) if action == candidate_choice.CANDIDATE_CHOICE else None
	entry = given.get("entry") if isinstance(given, Mapping) else None
	return entry if isinstance(entry, Mapping) else None


def load_context(name: str, action: str, parameters: Mapping[str, object] | None = None) -> Context:
	"""Everything the build of an action needs about one Bank Transaction, with the accounts the rule's link
	parameters name."""
	import frappe

	values = transaction_values(name)
	company = values.get("company") or ""
	settings = load_settings(company) or BankPostingSettings(company="")
	accounts = own_accounts(company) if company else ()
	row = reading.bank_row(values, service_account=settings.service_bank_account)
	bank_company = frappe.db.get_value(
		"Bank Account", {"name": values.get("bank_account"), "is_company_account": 1}, "company"
	)
	found_history = _history(values, row, settings, parameters or {}) if action == HISTORY_PROPOSAL else None
	shapes = {item.shape.kind for item in found_history.bookings if item.shape} if found_history else set()
	chosen = _chosen_entry(action, parameters or {})
	chosen_kind = candidate_choice.kind_of(chosen)
	payments = (
		action in (INVOICE_PAYMENT, PARTY_PAYMENT)
		or history.PARTY in shapes
		or chosen_kind in (candidate_choice.INVOICE, candidate_choice.PARTY)
	)
	voucher_type = PAYMENT_ENTRY if payments and history.ACCOUNT not in shapes else JOURNAL_ENTRY
	reserved = values.get(RESERVATION_FIELD) if RESERVATION_FIELD in values else None
	site = SiteState(
		submitted=values.get("docstatus") == 1,
		bank_account_company=bank_company,
		period_open=period_open(company, row.booking_date, voucher_type) if company else None,
		unallocated=reading.site_amount(values.get("unallocated_amount")),
		linked_vouchers=frappe.db.count(
			"Bank Transaction Payments", {"parent": name, "parenttype": BANK_TRANSACTION}
		),
		reserved_voucher=None if RESERVATION_FIELD not in values else bool(reserved),
	)
	candidates = _candidates(row, accounts, settings) if action == TRANSFER_LEG else ()
	invoices = _invoices(company) if payments and company else ()
	parties = _known_parties(values, company) if action == PARTY_PAYMENT else ()
	history_accounts: dict[str, AccountInfo] = {}
	if found_history is not None:
		parties, history_accounts = _history_targets(found_history)
	if chosen_kind in (candidate_choice.INVOICE, candidate_choice.PARTY):
		party = _known_party(*candidate_choice.booked_party(chosen))  # type: ignore[misc]
		parties = (party,) if party is not None else ()
	if chosen_kind == candidate_choice.ACCOUNT:
		history_accounts = account_infos({candidate_choice.booked_account(chosen)})
	liabilities, party_types = (
		_liabilities(settings, row.booking_date) if action in (LIABILITY_PAYMENT, TAX_PAYMENT) else ((), {})
	)
	ledgers = {account.ledger_account for account in accounts if account.ledger_account}
	ledgers |= {settings.transit_account, settings.fee_expense_account, settings.interest_income_account}
	ledgers |= {item.account for item in settings.liability_accounts}
	linked = linked_accounts(action, parameters or {}) | history_accounts
	ledgers |= set(linked)
	kinds = {
		account: frappe.get_cached_value("Account", account, ["account_type", "root_type"])
		for account in ledgers
		if account and frappe.db.exists("Account", account)
	}
	return Context(
		row,
		site,
		settings,
		accounts,
		candidates,
		invoices,
		liabilities,
		party_types,
		{account: kind[0] or "" for account, kind in kinds.items()},
		{account: kind[1] or "" for account, kind in kinds.items()},
		parties,
		linked,
		found_history,
	)


def iban_parties(iban: object) -> set[tuple[str, str]]:
	"""The parties whose enabled Bank Accounts, other than the company's own, carry the IBAN, as (party type, party):
	Customers, Suppliers and Employees, looked up by the indexed IBAN (`party_accounts`) and compared as
	`normalise_iban` writes them, whatever their party counts for."""
	wanted = normalise_iban(iban)
	if wanted is None:
		return set()
	return {
		(str(row["party_type"]), str(row["party"]))
		for row in party_accounts((reading.IBAN_IDENTIFIER, wanted))
		if row.get("party") and normalise_iban(row.get("iban")) == wanted
	}


def _payer(facts: Mapping[str, object], preview: Mapping[str, object]):
	"""The party of a proposed payment and the row's IBAN, when the IBAN is known for no party yet; else None."""
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping) or voucher.get("doctype") != PAYMENT_ENTRY:
		return None
	party_type, party = voucher.get("party_type"), voucher.get("party")
	iban = normalise_iban(facts.get("counterparty_iban"))
	if not isinstance(party_type, str) or not isinstance(party, str) or not party or iban is None:
		return None
	if iban_parties(iban):
		return None
	return party_type, party, iban


def _party_label(party_type: str, party: str) -> str:
	import frappe

	field = frappe.get_meta(party_type).title_field
	title = frappe.db.get_value(party_type, party, field) if field and field != "name" else None
	return f"{title} ({party})" if title and title != party else party


def _remember_problem() -> str | None:
	"""Why the person asking cannot remember an IBAN as a Bank Account, or None."""
	import frappe

	if not frappe.has_permission(BANK_ACCOUNT, "create"):
		return views.REMEMBER_NO_RIGHT
	if not frappe.db.count("Bank"):
		return views.REMEMBER_NO_BANK
	return None


def offer_iban(facts: Mapping[str, object], preview: Mapping[str, object]) -> dict[str, object] | None:
	"""What the confirmation of an invoice payment offers when the books do not know the payer's IBAN: to remember
	it as a Bank Account of the invoice's party, with the Bank to choose; disabled, with the reason, for a person who
	may not create Bank Accounts or on a site without a Bank. None when the IBAN is unknown or recorded for a party."""
	from frappe import _

	found = _payer(facts, preview)
	if found is None:
		return None
	party_type, party, iban = found
	label = _party_label(party_type, party)
	problem = _remember_problem()
	return {
		"label": _(views.REMEMBER_IBAN).format(party=label),
		"description": _(views.REMEMBER_IBAN_HELP).format(party=label, iban=iban),
		"disabled": _(problem) if problem else None,
		"fields": [
			{"fieldname": "bank", "fieldtype": "Link", "options": "Bank", "label": _(views.REMEMBER_BANK)}
		],
	}


def remember_iban(
	facts: Mapping[str, object], preview: Mapping[str, object], values: Mapping[str, object]
) -> dict[str, str]:
	"""Creates, as the person who confirms, the Bank Account of the invoice's party with the row's IBAN at the Bank the
	person chose; ERPNext's permissions and its mandatory fields apply. Its account name is the party's title with the
	last four characters of the IBAN, with a number where that name with the Bank is taken; ERPNext adds the Bank to
	it for the name of the Bank Account. Refuses what `offer_iban` would not offer."""
	import frappe
	from frappe import _

	found = _payer(facts, preview)
	if found is None:
		voucher = preview.get("voucher")
		party = voucher.get("party") if isinstance(voucher, Mapping) else ""
		frappe.throw(_(views.REMEMBER_NOT_OFFERED).format(party=party or ""))
	party_type, party, iban = found
	problem = _remember_problem()
	if problem:
		frappe.throw(_(problem))
	bank = values.get("bank")
	if not isinstance(bank, str) or not bank or not frappe.db.exists("Bank", bank):
		frappe.throw(_(views.REMEMBER_BANK_MISSING))
	title = frappe.db.get_value(party_type, party, frappe.get_meta(party_type).title_field or "name") or party
	base = f"{title} {iban[-4:]}"
	account_name, number = base, 1
	while frappe.db.exists(BANK_ACCOUNT, f"{account_name} - {bank}"):
		number += 1
		account_name = f"{base} {number}"
	document = frappe.get_doc(
		{
			"doctype": BANK_ACCOUNT,
			"account_name": account_name,
			"bank": bank,
			"party_type": party_type,
			"party": party,
			"iban": iban,
			"is_company_account": 0,
		}
	).insert()
	return {"doctype": BANK_ACCOUNT, "name": document.name}


def _would_post(preview: Mapping[str, object]) -> bool:
	"""Whether a preview is certain, has a voucher and passes the guards it carries: only then is Bankbote asked
	whether it would post it, so that a case the pack's own guards stop keeps their reasons alone."""
	checks = preview.get("checks")
	return (
		preview.get("status") == "certain"
		and isinstance(preview.get("voucher"), Mapping)
		and isinstance(checks, Mapping)
		and all(isinstance(item, Mapping) and item.get("passed") is True for item in checks.values())
	)


class Builder:
	"""The build of one action: the context of the row named by the fact `bank_transaction`, and the pure build; the
	preview of an invoice payment also names the parties whose Bank Accounts carry the row's IBAN, and the preview of a
	payment to the party the party facts it was built for. The build of a chosen candidate gets the answer of the model
	step and the entry of the list it names, and its payment names those parties too."""

	def __init__(self, action: str) -> None:
		self.action = action

	def __call__(self, facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
		name = facts.get("bank_transaction")
		if not isinstance(name, str) or not name:
			raise Refused("the facts name no Bank Transaction")
		if self.action == candidate_choice.CANDIDATE_CHOICE:
			parameters = choice_classes.with_kind(candidate_choice.with_choice(facts, parameters), facts)
		context = load_context(name, self.action, parameters)
		preview = BUILDERS[self.action](context, parameters)
		if not context.settings.bank_settings_found:
			return needs_bankbote(preview)
		if _would_post(preview):
			refusal, notices = bankbote_verdict(preview["voucher"], preview.get("action"))
			if refusal == Code.BANKBOTE_MISSING.value:
				return needs_bankbote(preview)
			if refusal is not None:
				return refused_by_bankbote(preview, refusal)
			if notices:
				preview = with_notices(preview, notices)
		if self.action == candidate_choice.CANDIDATE_CHOICE:
			return candidate_choice.with_other_parties(preview, iban_parties(context.row.counterparty_iban))
		if self.action == PARTY_PAYMENT:
			return with_counterparty(preview, facts)
		if self.action != INVOICE_PAYMENT:
			return preview
		return with_counterparty_parties(preview, iban_parties(context.row.counterparty_iban))


def _verify_preview(preview: Mapping[str, object]) -> Mapping[str, object]:
	action = preview.get("action")
	required = (
		check
		for check in (*CHECKS, *ACTION_CHECKS)
		if check.name in REQUIRED_TO_EXECUTE and isinstance(action, str) and check.applies_to(action)
	)
	failed = [
		result.check for result in (check.evaluate({}, preview) for check in required) if not result.passed
	]
	if failed:
		raise Refused("the checks " + ", ".join(failed) + " do not pass")
	return preview["voucher"]


def _verify_tax_lines(preview: Mapping[str, object], lines) -> None:
	"""The check `bank.no_tax_line` once more with what the site holds now instead of what the preview says: the
	account type of each line's account, the liability accounts of the company's settings with root type Liability,
	and for a tax payment the accounts of its rule the preview names, with the root type they have now. An account that became a tax account, or a liability account the settings no longer name, since the
	preview was built is refused, and so is a tax line that the posted voucher has and the preview had not."""
	import frappe

	voucher = preview["voucher"]
	settings = load_settings(voucher.get("company"))
	named = {item.account for item in settings.liability_accounts} if settings else set()
	of_rule = preview.get("tax_accounts") if preview.get("action") == TAX_PAYMENT else None
	of_rule = (
		{item for item in of_rule if isinstance(item, str)} if isinstance(of_rule, list | tuple) else set()
	)
	bank = voucher.get("bank_ledger_account")
	accounts = {line["account"] for line in lines} | named | of_rule | ({bank} if bank else set())
	kinds = {
		account: frappe.db.get_value("Account", account, ["account_type", "root_type"]) or ("", "")
		for account in accounts
	}
	current = {
		**preview,
		"liability_accounts": sorted(account for account in named if kinds[account][1] == "Liability"),
		"tax_accounts": sorted(account for account in of_rule if kinds[account][1] == "Liability"),
		"voucher": {
			**voucher,
			"account_type": kinds[bank][0] if bank else None,
			"lines": [{**line, "account_type": kinds[line["account"]][0] or ""} for line in lines],
		},
	}
	if not no_tax_line({}, current).passed:
		raise Refused("the voucher posts to a tax account that the settings do not allow")


def _verify_payer(voucher: Mapping[str, object]) -> None:
	"""The check `bank.counterparty_not_other_party` once more with the Bank Accounts the site holds now: a payment is
	not posted for its party when the row's IBAN is recorded for another party."""
	values = transaction_values(voucher["bank_transaction"])
	parties = iban_parties(values.get("bank_party_iban"))
	if parties - {(voucher.get("party_type"), voucher.get("party"))}:
		raise Refused("the counterparty's IBAN is recorded for another party")


def _verify_row(name: str, amount: Decimal) -> None:
	"""The row is still submitted, nothing of it is allocated and no voucher is linked to it."""
	import frappe

	values = transaction_values(name)
	if values.get("docstatus") != 1:
		raise Refused("the Bank Transaction is no longer submitted")
	if reading.site_amount(values.get("unallocated_amount")) != amount:
		raise Refused("the Bank Transaction is already allocated")
	if frappe.db.count("Bank Transaction Payments", {"parent": name, "parenttype": BANK_TRANSACTION}):
		raise Refused("a voucher is already linked to the Bank Transaction")
	if values.get(RESERVATION_FIELD):
		raise Refused("a voucher is reserved for the Bank Transaction")


def _exact(value: object) -> Decimal:
	return reading.site_amount(value) or Decimal(0)


def _verify_parties(preview: Mapping[str, object]) -> None:
	"""The check `bank.party_of_master_data` once more with the master data as they are now: the parties whose Bank
	Accounts carry the row's IBAN or account number must still be those the preview was built for."""
	voucher = preview["voucher"]
	values = transaction_values(voucher["bank_transaction"])
	identifier = reading.counterparty_identifier(values)
	now = (
		reading.counted_parties(identifier, party_accounts(identifier), voucher["company"])
		if identifier
		else ()
	)
	shown = preview.get("parties") or ()
	if sorted(now) != sorted((item["party_type"], item["party"]) for item in shown):
		raise Refused("the master data name other parties for the counterparty than the preview")


def _verify_history_party(voucher: Mapping[str, object]) -> None:
	"""The party of a payment from history once more with the master data as they are now: no Bank Account of another
	party may carry the row's IBAN or account number."""
	values = transaction_values(voucher["bank_transaction"])
	identifier = reading.counterparty_identifier(values)
	now = (
		set(reading.counted_parties(identifier, party_accounts(identifier), voucher["company"]))
		if identifier
		else set()
	)
	if now - {(voucher["party_type"], voucher["party"])}:
		raise Refused("the master data name another party for the counterparty than the earlier bookings")


def _verify_currency(voucher: Mapping[str, object]) -> None:
	"""The party's account and the bank's ledger account of a payment are in the currency of the row."""
	import frappe
	from erpnext.accounts.party import get_party_account

	party_account = get_party_account(voucher["party_type"], voucher["party"], voucher["company"])
	currencies = {
		frappe.get_cached_value("Account", account, "account_currency")
		for account in (party_account, voucher["bank_ledger_account"])
	}
	if currencies != {voucher["currency"]}:
		raise Refused("the party account and the bank account are not in the currency of the row")


def _book(voucher: Mapping[str, object], action: object) -> str:
	"""The voucher posted and reconciled by Bankbote, which refuses unless it posted exactly the spec. What Bankbote
	says of it is noted at the voucher, also where the preview did not have it yet."""
	import frappe
	from frappe.utils import escape_html

	book = bankbote(BOOK_VOUCHER)
	if book is None:
		raise Refused(Code.BANKBOTE_MISSING.value)
	answer = _bankbote_answer(book, vouchers.spec_of(voucher, action))
	if answer.get("ok") is not True:
		text = f"{Code.BANKBOTE_REFUSED.value}: {answer.get('reason') or 'refused'}"
		raise Refused(f"{text}: {answer['message']}" if answer.get("message") else text)
	found = answer["voucher"]
	if found.get("doctype") != voucher["doctype"]:
		raise Refused("Bankbote posted another kind of voucher than the preview")
	for text in notices_of(answer):
		frappe.get_doc(found["doctype"], found["name"]).add_comment(
			"Info", frappe._(views.TEMPLATES[Code.BANKBOTE_NOTICE]).format(notice=escape_html(text))
		)
	return found["name"]


def execute(preview: Mapping[str, object]) -> dict[str, object]:
	"""Has Bankbote post the voucher of a preview and reconcile it with its Bank Transaction. The preview must pass
	the checks that say the voucher is right (`REQUIRED_TO_EXECUTE`), its tax lines and those of the posted Journal
	Entry must pass `bank.no_tax_line` with the account types and settings of the site, and the row must still be
	submitted and unallocated. Returns the reference of the voucher."""
	import frappe

	_require_engine_role()
	voucher = _verify_preview(preview)
	_verify_tax_lines(preview, voucher.get("lines") or ())
	_verify_row(voucher["bank_transaction"], voucher["amount"])
	if "references" in voucher and preview.get("action") in (
		HISTORY_PROPOSAL,
		candidate_choice.CANDIDATE_CHOICE,
	):
		_verify_history_party(voucher)
	elif "references" in voucher:
		_verify_parties(preview)
	if "references" in voucher:
		_verify_currency(voucher)
	elif voucher["doctype"] == PAYMENT_ENTRY:
		_verify_payer(voucher)
	name = _book(voucher, preview.get("action"))
	if voucher["doctype"] == JOURNAL_ENTRY:
		posted = [
			{
				"account": row.account,
				"debit": _exact(row.debit_in_account_currency),
				"credit": _exact(row.credit_in_account_currency),
			}
			for row in frappe.get_doc(JOURNAL_ENTRY, name).accounts
		]
		_verify_tax_lines(preview, posted)
	status, unallocated = frappe.db.get_value(
		BANK_TRANSACTION, voucher["bank_transaction"], ["status", "unallocated_amount"]
	)
	if status != "Reconciled" or _exact(unallocated) != 0:
		raise Refused("the Bank Transaction is not reconciled by the voucher")
	return {
		"doctype": voucher["doctype"],
		"name": name,
		"bank_transaction": voucher["bank_transaction"],
		"posting_date": voucher["posting_date"],
	}


def _line(row) -> comparison.VoucherLine:
	return comparison.VoucherLine(
		row.account,
		_exact(row.debit_in_account_currency),
		_exact(row.credit_in_account_currency),
		row.party_type or None,
		row.party or None,
		row.cost_center or None,
	)


def _voucher(doctype: str, name: str) -> comparison.Voucher | None:
	"""A submitted voucher as the comparison reads it; None for one that is not submitted."""
	import frappe

	if not frappe.db.exists(doctype, name):
		return None
	document = frappe.get_doc(doctype, name)
	if document.docstatus != 1:
		return None
	posting_date = reading.site_date(document.get("posting_date"))
	if doctype == JOURNAL_ENTRY:
		return comparison.Voucher(
			doctype, name, posting_date, lines=tuple(_line(row) for row in document.accounts)
		)
	if doctype == PAYMENT_ENTRY:
		receive = document.payment_type == "Receive"
		return comparison.Voucher(
			doctype,
			name,
			posting_date,
			payment_type=document.payment_type,
			party_type=document.party_type or None,
			party=document.party or None,
			paid_amount=_exact(document.received_amount if receive else document.paid_amount),
			bank_ledger_account=document.paid_to if receive else document.paid_from,
			references=tuple(
				comparison.InvoiceReference(
					row.reference_doctype, row.reference_name, _exact(row.allocated_amount)
				)
				for row in document.references
			),
			deductions=tuple(
				comparison.VoucherLine(row.account, _exact(row.amount), Decimal(0))
				for row in document.get("deductions") or ()
			),
		)
	return comparison.Voucher(doctype, name, posting_date)


def compare(document, preview: Mapping[str, object]):
	"""The comparer of the trigger: what a person did with the row of a shadow decision, against its preview. Reads
	the row and the submitted vouchers reconciled with it, and writes nothing."""
	import frappe

	name = document.name
	values = frappe.db.get_value(BANK_TRANSACTION, name, ["docstatus", "unallocated_amount"], as_dict=True)
	if not values:
		raise frappe.DoesNotExistError(f"{BANK_TRANSACTION} {name} does not exist")
	links = frappe.get_all(
		"Bank Transaction Payments",
		filters={"parent": name, "parenttype": BANK_TRANSACTION},
		fields=["payment_document", "payment_entry"],
		order_by="idx",
	)
	vouchers = tuple(
		voucher
		for link in links
		if (voucher := _voucher(link.payment_document, link.payment_entry)) is not None
	)
	return comparison.compare_settlement(
		preview,
		comparison.Settlement(
			name, values.docstatus == 2, reading.site_amount(values.unallocated_amount), vouchers
		),
	)


def posted_voucher(doctype: str, name: str) -> dict[str, object] | None:
	"""A submitted Journal Entry or Payment Entry in the form of a preview's voucher, for the views and the suggestion
	of an action; None for another kind of document or one that is not submitted."""
	import frappe

	if doctype not in (JOURNAL_ENTRY, PAYMENT_ENTRY) or not frappe.db.exists(doctype, name):
		return None
	document = frappe.get_doc(doctype, name)
	if document.docstatus != 1:
		return None
	posting_date = reading.site_date(document.get("posting_date"))
	if doctype == JOURNAL_ENTRY:
		return {
			"doctype": doctype,
			"voucher_type": document.voucher_type,
			"posting_date": posting_date,
			"cheque_no": document.get("cheque_no"),
			"currency": next(
				(row.account_currency for row in document.accounts if row.account_currency), None
			),
			"lines": [
				{
					"account": row.account,
					"debit": _exact(row.debit_in_account_currency),
					"credit": _exact(row.credit_in_account_currency),
					"party_type": row.party_type or None,
					"party": row.party or None,
				}
				for row in document.accounts
			],
			"user_remark": document.get("user_remark"),
		}
	receive = document.payment_type == "Receive"
	reference = document.references[0] if document.references else None
	return {
		"doctype": doctype,
		"payment_type": document.payment_type,
		"posting_date": posting_date,
		"party_type": document.party_type or None,
		"party": document.party or None,
		"paid_amount": _exact(document.received_amount if receive else document.paid_amount),
		"currency": document.paid_to_account_currency if receive else document.paid_from_account_currency,
		"bank_account": document.get("bank_account"),
		"bank_ledger_account": document.paid_to if receive else document.paid_from,
		"invoice_doctype": reference.reference_doctype if reference else None,
		"invoice": reference.reference_name if reference else None,
		"allocated_amount": _exact(reference.allocated_amount) if reference else None,
		"references": [
			{
				"invoice_doctype": row.reference_doctype,
				"invoice": row.reference_name,
				"allocated_amount": _exact(row.allocated_amount),
				"outstanding": _exact(row.outstanding_amount),
			}
			for row in document.references
		],
		"unallocated_amount": _exact(document.unallocated_amount),
		"reference_no": document.get("reference_no"),
		"remarks": document.get("remarks"),
	}


def describe_compared(doctype: str, name: str):
	"""The voucher a person posted for a row, as the form of its shadow decision shows it next to the proposal; the
	app asks only for a reader who may read the voucher."""
	return views.describe_voucher(posted_voucher(doctype, name))


def suggest(document):
	"""The action whose form the one voucher a person posted for the row has, with the parameters it suggests, for a
	rule made from its decision (`suggestions.suggestion`); None when the row has no such voucher, several, or one the
	user may not read, and when a document the parameters would name does not fit the action, such as a bank account
	a person posted to. Reads only."""
	import frappe

	links = frappe.get_all(
		"Bank Transaction Payments",
		filters={"parent": document.name, "parenttype": BANK_TRANSACTION},
		fields=["payment_document", "payment_entry"],
		order_by="idx",
	)
	vouchers = [
		voucher
		for link in links
		if frappe.has_permission(link.payment_document, "read", doc=link.payment_entry)
		and (voucher := posted_voucher(link.payment_document, link.payment_entry)) is not None
	]
	if len(vouchers) != 1:
		return None
	bank_ledger = (
		frappe.db.get_value("Bank Account", document.bank_account, "account")
		if document.bank_account
		else None
	)
	values = transaction_values(document.name)
	identifier = reading.counterparty_identifier(values)
	parties = (
		reading.counted_parties(identifier, party_accounts(identifier), document.company)
		if identifier
		else ()
	)
	accounts = {
		line["account"]
		for line in vouchers[0].get("lines") or ()
		if isinstance(line.get("account"), str) and line["account"] != bank_ledger
	}
	voucher = vouchers[0] | {
		"counterparty_party": parties[0][1] if len(parties) == 1 else None,
		"account_infos": account_infos(accounts),
	}
	found = suggestions.suggestion(voucher, load_settings(document.company), bank_ledger)
	if found and found.parameters:
		from automatisierungsbote.parameter_links import problems

		if problems(PARAMETERS[found.action], found.parameters, document.company):
			return None
	return found


TAX_HISTORY_ROWS = 100
"""The most earlier rows of the tax office and the municipality the suggestions of the accounts read, the latest
first."""


def _chart(company: str) -> list:
	"""The ledger accounts of the company that are no group and not disabled, as far as the user may read them; none
	for a user who may read no Account."""
	import frappe

	if not frappe.has_permission("Account", "read"):
		return []
	rows = frappe.get_list(
		"Account",
		filters={"company": company, "is_group": 0, "disabled": 0},
		fields=["name", "account_name", "account_number", "company", "root_type", "account_type"],
		limit_page_length=0,
	)
	return [
		tax_accounts.ChartAccount(
			row.name,
			row.account_name or "",
			row.account_number or None,
			AccountInfo(row.company, row.root_type or "", row.account_type or "", False, False),
		)
		for row in rows
	]


def _tax_bookings(company: str, ibans) -> list:
	"""The latest reconciled rows of the company from these IBANs that have exactly one voucher, a Journal Entry the
	user may read, with the ledger account of the row's bank; none when the user may not read Bank Transactions."""
	import frappe

	if not ibans or not frappe.has_permission(BANK_TRANSACTION, "read"):
		return []
	rows = frappe.get_list(
		BANK_TRANSACTION,
		filters={
			"company": company,
			"docstatus": 1,
			"status": "Reconciled",
			HISTORY_KEY_FIELDS[reading.IBAN_IDENTIFIER]: [
				"in",
				[form for iban in ibans for form in reading.iban_forms(iban)],
			],
		},
		fields=["name", "date", "description", "bank_account"],
		order_by="date desc, name desc",
		limit_page_length=TAX_HISTORY_ROWS,
	)
	found = []
	for row in rows:
		links = frappe.get_all(
			"Bank Transaction Payments",
			filters={"parent": row.name, "parenttype": BANK_TRANSACTION},
			fields=["payment_document", "payment_entry"],
		)
		if len(links) != 1 or links[0].payment_document != JOURNAL_ENTRY:
			continue
		if not frappe.has_permission(JOURNAL_ENTRY, "read", doc=links[0].payment_entry):
			continue
		found.append(
			tax_accounts.TaxBooking(
				reading.site_date(row.date),
				row.description,
				posted_voucher(JOURNAL_ENTRY, links[0].payment_entry),
				frappe.db.get_value("Bank Account", row.bank_account, "account")
				if row.bank_account
				else None,
			)
		)
	return found


def tax_account_suggestions(company: str, conditions: list) -> dict:
	"""The suggestions for the accounts of a rule of the tax office of the company (`tax_accounts.suggest_tax_accounts`):
	from the Journal Entries posted for the latest rows from the IBANs of the payee of the wage tax and those the
	conditions name, from the wage tax account of the settings, and from the company's chart of accounts as the user
	may read it. Reads only."""
	settings = load_settings(company)
	payees = settings.payees if settings else ()
	ibans = dict.fromkeys(
		[
			*(iban for payee in payees if WAGE_TAX_ROLE in payee.account_roles for iban in payee.ibans),
			*tax_accounts.condition_ibans(conditions),
		]
	)
	wage_tax = settings.liability_account(WAGE_TAX_ROLE) if settings else None
	return tax_accounts.suggest_tax_accounts(
		_chart(company),
		company,
		_tax_bookings(company, list(ibans)),
		wage_tax.account if wage_tax else None,
	)


def make_custom_fields() -> None:
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields(CUSTOM_FIELDS, update=True)


def _indexed() -> tuple[tuple[str, str], ...]:
	"""The fields the app indexes: those it looks up by whose standard definition, as the DocField of the app that
	owns the DocType holds it, declares no index of its own, so that an index of ERPNext is never the app's."""
	import frappe

	wanted = (
		*((BANK_ACCOUNT, field) for field in INDEXED_FIELDS),
		*((BANK_TRANSACTION, field) for field in HISTORY_KEY_FIELDS.values()),
	)
	return tuple(
		(doctype, field)
		for doctype, field in wanted
		if not frappe.db.get_value("DocField", {"parent": doctype, "fieldname": field}, "search_index")
	)


def make_indexes() -> None:
	"""Indexes the fields of Bank Account the party of a counterparty is looked up by, and those of Bank Transaction
	the earlier rows of a counterparty are, as `<field>_index`. Frappe drops an index its DocType does not declare
	whenever it syncs the table, so migrating makes them again. The index is made directly and not with
	`frappe.db.add_index`, which outside an install or a migrate also records a Property Setter that declares the
	field indexed, which the app would then leave behind as a change of ERPNext's DocType."""
	import frappe

	for doctype, field in _indexed():
		table, index = f"tab{doctype}", f"{field}_index"
		if frappe.db.has_index(table, index):
			continue
		if frappe.db.db_type == "postgres":
			frappe.db.sql_ddl(f'create index if not exists "{index}" on "{table}" ("{field}")')
		else:
			frappe.db.sql_ddl(f"alter table `{table}` add index if not exists `{index}` (`{field}`)")


def remove_indexes() -> None:
	"""Drops the indexes `make_indexes` made, unless the site's own customisation of the DocType declares one."""
	import frappe

	for doctype, field in _indexed():
		meta = frappe.get_meta(doctype)
		table = f"tab{doctype}"
		index = f"{field}_index"
		if meta.get_field(field).search_index or not frappe.db.has_index(table, index):
			continue
		if frappe.db.db_type == "postgres":
			frappe.db.sql_ddl(f'drop index if exists "{index}"')
		else:
			frappe.db.sql_ddl(f"alter table `{table}` drop index `{index}`")


def remove_custom_fields() -> None:
	import frappe

	for doctype in CUSTOM_FIELDS:
		name = f"{doctype}-{DECISION_FIELD}"
		if frappe.db.exists("Custom Field", name):
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)


def link_decision(document, method=None) -> None:
	"""Links a voucher to the decision that records it as its result, once the decision names it: the engine and
	the core write the result after `execute` returns. A voucher that already names a decision keeps it."""
	import frappe

	doctype, name = document.get("result_type"), document.get("result_document")
	if doctype not in CUSTOM_FIELDS or not name or not frappe.get_meta(doctype).has_field(DECISION_FIELD):
		return
	current = frappe.db.get_value(doctype, name, DECISION_FIELD)
	if current is None and not frappe.db.exists(doctype, name):
		return
	if not current:
		frappe.db.set_value(doctype, name, DECISION_FIELD, document.name, update_modified=False)


def _transaction_of(doctype: str, name: str) -> str:
	"""The one Bank Transaction a voucher of the pack is reconciled with, which is also its reference."""
	import frappe

	document = frappe.get_doc(doctype, name)
	reference = document.get("cheque_no" if doctype == JOURNAL_ENTRY else "reference_no")
	linked = frappe.get_all(
		"Bank Transaction Payments",
		filters={"payment_document": doctype, "payment_entry": name, "parenttype": BANK_TRANSACTION},
		pluck="parent",
	)
	if not reference or linked != [reference]:
		raise Refused("the voucher is not reconciled with the Bank Transaction it names")
	return reference


def undo(reference: Mapping[str, object], reason: str) -> dict[str, object]:
	"""Cancels the voucher of a reference (its doctype and name, as the core passes it) explicitly and checks that its
	Bank Transaction is unreconciled again with its full amount unallocated. Returns the date the ledger reverses the
	voucher on: with ERPNext's immutable ledger the day of the cancellation, otherwise the voucher's own posting
	date."""
	import frappe
	from erpnext.accounts.utils import is_immutable_ledger_enabled

	_require_engine_role()
	if not isinstance(reason, str) or not reason.strip():
		raise Refused("an undo needs a reason")
	doctype, name = reference.get("doctype"), reference.get("name")
	if doctype not in (JOURNAL_ENTRY, PAYMENT_ENTRY) or not isinstance(name, str) or not name:
		raise Refused("the reference names no voucher of the pack")
	if not frappe.db.exists(doctype, name):
		raise Refused("the voucher does not exist")
	document = frappe.get_doc(doctype, name)
	if document.docstatus != 1:
		raise Refused("the voucher is not submitted")
	transaction = _transaction_of(doctype, name)
	document.cancel()
	values = transaction_values(transaction)
	amount = _exact(values.get("deposit")) or _exact(values.get("withdrawal"))
	if values.get("status") != "Unreconciled" or _exact(values.get("unallocated_amount")) != amount:
		raise Refused("the Bank Transaction is not unreconciled after the cancellation")
	dates = frappe.get_all(
		"GL Entry", filters={"voucher_type": doctype, "voucher_no": name}, pluck="posting_date"
	)
	return {
		"doctype": doctype,
		"name": name,
		"cancelled": True,
		"bank_transaction": transaction,
		"bank_transaction_status": values["status"],
		"unallocated": amount,
		"posting_date": reading.site_date(document.posting_date),
		"reversal_date": max(reading.site_date(day) for day in dates),
		"immutable_ledger": bool(is_immutable_ledger_enabled()),
	}


def _ledger_amount(value: object) -> Decimal:
	amount = reading.site_amount(value)
	if amount is None:
		raise ValueError("an amount of the general ledger cannot be read exactly")
	return amount


def transit_legs(
	company: str, settings: BankPostingSettings, until: date, limit: int
) -> tuple[tuple[PostedLeg, ...], bool]:
	"""The legs of transfers that executed decisions of the company posted, the latest first, at most `limit`, each
	with its row and the lines its voucher left on the transit account up to `until`; and whether there were more."""
	import frappe
	from frappe.query_builder import Order

	decision, rule = frappe.qb.DocType(DECISION), frappe.qb.DocType(RULE)
	found = (
		frappe.qb.from_(decision)
		.join(rule)
		.on(rule.name == decision.rule)
		.select(decision.name, decision.subject, decision.result_document)
		.where(decision.company == company)
		.where(decision.executed == 1)
		.where(decision.subject_type == BANK_TRANSACTION)
		.where(decision.result_type == JOURNAL_ENTRY)
		.where(rule.action == TRANSFER_LEG)
		.orderby(decision.creation, order=Order.desc)
		.orderby(decision.name)
		.limit(limit + 1)
		.run(as_dict=True)
	)
	cut, found = len(found) > limit, found[:limit]
	entries: dict[str, list[LedgerEntry]] = {}
	vouchers = [row.result_document for row in found]
	for start in range(0, len(vouchers), CHUNK):
		for line in frappe.get_all(
			"GL Entry",
			filters={
				"company": company,
				"account": settings.transit_account,
				"voucher_type": JOURNAL_ENTRY,
				"voucher_no": ["in", vouchers[start : start + CHUNK]],
				"is_cancelled": 0,
				"posting_date": ["<=", until],
			},
			fields=[
				"voucher_no",
				"posting_date",
				"account_currency",
				"debit_in_account_currency",
				"credit_in_account_currency",
			],
			order_by="posting_date asc, creation asc",
			limit=0,
		):
			entries.setdefault(line.voucher_no, []).append(
				LedgerEntry(
					reading.site_date(line.posting_date),
					line.account_currency,
					_ledger_amount(line.debit_in_account_currency),
					_ledger_amount(line.credit_in_account_currency),
				)
			)
	legs = tuple(
		PostedLeg(
			row.name,
			reading.bank_row(transaction_values(row.subject), service_account=settings.service_bank_account),
			JOURNAL_ENTRY,
			row.result_document,
			tuple(entries.get(row.result_document, ())),
		)
		for row in found
	)
	return legs, cut


def transit_balances(company: str, account: str, days) -> tuple[Balance, ...]:
	"""Per day and currency the sums of the transit account up to that day, debit positive: of all its lines, and of
	those of vouchers that an executed decision of the company made. The database adds them up exactly and gives each
	sum as text."""
	import frappe

	found = []
	for day in days:
		rows = frappe.db.sql(
			"""
			select gle.account_currency as currency,
				cast(sum(gle.debit_in_account_currency - gle.credit_in_account_currency) as char(64)) as ledger,
				cast(sum(case when exists (
					select 1 from `tabAutomation Decision` decision
					where decision.company = %(company)s and decision.executed = 1
						and decision.result_type = gle.voucher_type and decision.result_document = gle.voucher_no
				) then gle.debit_in_account_currency - gle.credit_in_account_currency else 0 end) as char(64))
					as by_decisions
			from `tabGL Entry` gle
			where gle.company = %(company)s and gle.account = %(account)s and gle.is_cancelled = 0
				and gle.posting_date <= %(day)s
			group by gle.account_currency
			order by gle.account_currency
			""",
			{"company": company, "account": account, "day": day},
			as_dict=True,
		)
		found += [
			Balance(
				day, row.currency, Decimal(str(row.ledger).strip()), Decimal(str(row.by_decisions).strip())
			)
			for row in rows
		]
	return tuple(found)


def observe(company: str, fact: str, limit: int) -> list:
	"""What the latest submitted Bank Transactions of the company, at most `limit`, show of an observed fact, each row
	read as `provide` reads it (`pickers.observed_values`)."""
	import frappe

	meta = frappe.get_meta(BANK_TRANSACTION)
	fields = [
		*reading.STOCK_FIELDS,
		*reading.structured_fields(field.fieldname for field in meta.fields).values(),
	]
	rows = frappe.get_all(
		BANK_TRANSACTION,
		filters={"company": company, "docstatus": 1},
		fields=fields,
		order_by="date desc, name desc",
		limit_page_length=limit,
	)
	settings = load_settings(company)
	own_ibans = [account.iban for account in own_accounts(company) if account.iban]
	return pickers.observed_values(
		(
			(
				row,
				reading.facts(
					row,
					service_account=settings.service_bank_account if settings else None,
					own_ibans=own_ibans,
					stopped_ibans=settings.stopped_ibans if settings else None,
				),
			)
			for row in rows
		),
		fact,
	)
