"""The settings of the accounting pack for one company. The checks are those of the pack
(`automatisierungsbote.packs.accounting.settings`); this controller reads the accounts and Bank Accounts they name
and shows each problem with the label of its field.

`load_starter_rules` loads the starter rules of the pack (`automatisierungsbote.packs.accounting.starter`) into the
company as drafts in the mode Shadow, for the manager to review and release; an optional rule only when the manager
chooses it in the dialog that `optional_starter_rules` fills, with the values it asks for.

The editors of the own banks and the liabilities (`automatisierungsbote.packs.accounting.editors`) ask
`editor_summary`, `own_banks_editor`, `liabilities_editor` and `liability_accounts` for what they show, and
`apply_own_banks` and `apply_liabilities` for the value of the field and its problems; none of them saves, so the
validation of the settings on save stays the one that decides.

The pickers of the payment service's fields (`automatisierungsbote.packs.accounting.pickers`) ask
`event_code_choices` and `service_iban_choices` what the data shows, and `apply_event_codes` and `apply_service_ibans`
for the value of the field from what the person chose; each IBAN is listed in full, and `apply_service_ibans` reads
back the IBANs the person chose.

`tax_office_iban_choices` suggests, in the same way, the other IBANs of the tax office from the company's rows whose
text reads as one of the tax office, and `apply_tax_office_ibans` adds the chosen ones to the payee of the wage tax in
the value of the liabilities it returns."""

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, escape_html, getdate

from automatisierungsbote import messages, parameter_links, site_registry
from automatisierungsbote import rules as rules_module
from automatisierungsbote.core.lifecycle import MANAGER, Mode, RuleState
from automatisierungsbote.core.rules import next_version, rule_hash
from automatisierungsbote.guard import writing
from automatisierungsbote.packs.accounting import editors, number_patterns, pickers, reading, site, starter
from automatisierungsbote.packs.accounting import settings as pack_settings
from automatisierungsbote.packs.accounting.actions import PARAMETERS
from automatisierungsbote.packs.accounting.actions.tax_payment import WAGE_TAX_ROLE
from automatisierungsbote.packs.accounting.normalise import normalise_iban
from automatisierungsbote.records.values import MODES, STATES, StoredValueError, from_stored

ACCOUNT_FIELDS = ("transit_account", "fee_expense_account", "interest_income_account")
SETTINGS = "Bank Posting Settings"
RULE = "Automation Rule"


class BankPostingSettings(Document):
	def validate(self):
		for row in self.stopped_counterparties:
			row.iban = normalise_iban(row.iban) or row.iban
		values = self.as_dict()
		stop_rows = [row.as_dict() for row in self.stopped_counterparties]
		read = pack_settings.read_settings(values, stop_rows)
		found = [
			*pack_settings.problems(values, stop_rows),
			*pack_settings.account_problems(self.company, self._accounts(read)),
			*pack_settings.bank_account_problems(self.company, self._bank_accounts(read)),
		]
		if found:
			frappe.throw(
				"<br>".join(self._message(problem) for problem in found), title=_("Bank Posting Settings")
			)

	def _accounts(self, read):
		names = [(field, self.get(field)) for field in ACCOUNT_FIELDS if self.get(field)]
		names += [("liabilities", item.account) for item in read.liability_accounts]
		return [(field, _account(name)) for field, name in names]

	def _bank_accounts(self, read):
		names = [("own_banks", name) for name, _bank in read.own_banks]
		if self.service_bank_account:
			names.append(("service_bank_account", self.service_bank_account))
		found = []
		for field, name in names:
			owner = frappe.db.get_value("Bank Account", {"name": name, "is_company_account": 1}, "company")
			found.append((field, owner))
		return found

	def _message(self, problem):
		return _(problem.text.value).format(_(self.meta.get_label(problem.field)), problem.detail)


ACCOUNT_INFO = ("company", "root_type", "account_type", "is_group", "disabled")


def _account(name):
	values = frappe.db.get_value("Account", name, list(ACCOUNT_INFO), as_dict=True)
	return _info(values) if values else None


def _info(values):
	return pack_settings.AccountInfo(
		company=values.company,
		root_type=values.root_type or "",
		account_type=values.account_type or "",
		is_group=bool(values.is_group),
		disabled=bool(values.disabled),
	)


def _require_settings_of(company: object) -> str:
	"""Refuses, without saying why, a user who may not write the Bank Posting Settings of the company: the
	permission is that of its settings document, or of a new one for the company when it has none yet, so that the
	User Permissions on Company apply as when the form is saved."""
	if not isinstance(company, str) or not company.strip():
		raise frappe.PermissionError
	if frappe.db.exists(SETTINGS, company):
		document = frappe.get_doc(SETTINGS, company)
	else:
		document = frappe.new_doc(SETTINGS)
		document.company = company
	if not frappe.has_permission(SETTINGS, "write", doc=document):
		raise frappe.PermissionError
	return company


def _role(role: str) -> str:
	label = editors.ROLE_LABELS.get(role)
	return _(label) if label else role


def _role_labels() -> dict[str, str]:
	"""The label of each role the pack knows, in the language of the user."""
	return {role: _role(role) for role in editors.ROLES}


def _rows(value) -> list:
	rows = frappe.parse_json(value) if isinstance(value, str) else value
	if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
		frappe.throw(_(messages.SETTING_UNREADABLE).format(_("Bank Posting Settings")))
	return rows


def _located(meta, item: editors.Located) -> str:
	problem = item.problem
	text = _(problem.text.value).format(_(meta.get_label(problem.field)), problem.detail)
	if item.place == editors.ACCOUNT and item.row:
		return _(messages.LIABILITY_ACCOUNT_PLACE).format(item.row, text)
	if item.place == editors.PAYEE and item.row:
		return _(messages.PAYEE_PLACE).format(item.row, text)
	if item.place:
		return _(messages.OWN_BANK_PLACE).format(item.place, text)
	return text


@frappe.whitelist()
def editor_summary(
	own_banks: str | None = None,
	liabilities: str | None = None,
	service_event_codes: str | None = None,
	service_counterparty_ibans: str | None = None,
) -> dict:
	"""What the form shows of the two JSON fields and of the payment service's fields: per Bank Account its names and
	IBANs, the liability accounts and payees with the labels of their roles, each event code with its meaning
	where the documentation gives one, and the IBANs of the payment service; None for a field that does not have
	its documented form. It reads nothing of the site but what the caller sends, so it needs no company."""
	frappe.has_permission(SETTINGS, "read", throw=True)
	summary = editors.liabilities_summary(liabilities)
	for item in (summary or {}).get("accounts", []):
		item["role_label"] = _role(item["role"])
	for item in (summary or {}).get("payees", []):
		item["role_labels"] = [_role(role) for role in item["roles"]]
	return {
		"own_banks": editors.own_banks_summary(own_banks),
		"liabilities": summary,
		"service_event_codes": _with_meanings(pickers.event_codes_summary(service_event_codes)),
		"service_counterparty_ibans": pickers.ibans_summary(service_counterparty_ibans),
	}


@frappe.whitelist()
def own_banks_editor(company: str, own_banks: str | None = None) -> dict:
	"""A row for each enabled company Bank Account of the company, the ones the pack reads, and for each other Bank
	Account the field names; no rows when the field does not have the documented form."""
	_require_settings_of(company)
	accounts = frappe.get_all(
		"Bank Account",
		filters={"company": company, "is_company_account": 1, "disabled": 0},
		fields=["name", "iban"],
		order_by="name asc",
	)
	return {
		"rows": editors.own_banks_rows(own_banks, [row.name for row in accounts]),
		"ibans": {row.name: row.iban or "" for row in accounts},
	}


@frappe.whitelist(methods=["POST"])
def apply_own_banks(company: str, rows: str | list) -> dict:
	"""The value of the field Own Banks from the rows of the editor, and its problems in the language of the user,
	each with its Bank Account."""
	_require_settings_of(company)
	value = editors.own_banks_value(_rows(rows))
	owners = {
		name: frappe.db.get_value("Bank Account", {"name": name, "is_company_account": 1}, "company")
		for name in json.loads(value or "{}")
	}
	meta = frappe.get_meta(SETTINGS)
	return {
		"value": value,
		"problems": [_located(meta, item) for item in editors.own_bank_problems(company, value, owners)],
	}


@frappe.whitelist()
def liabilities_editor(liabilities: str | None = None) -> dict:
	"""The liability accounts and payees as rows, each account with the label of its role, no rows when the field does
	not fit them, and the roles to offer: those the pack knows, then the others the field names. It reads nothing of the site but what the caller sends, so
	it needs no company."""
	frappe.has_permission(SETTINGS, "write", throw=True)
	rows = editors.liabilities_rows(liabilities)
	named = [row["role"] for row in (rows or {}).get("accounts", []) if row["role"]]
	roles = dict.fromkeys([*editors.ROLES, *named])
	if rows is not None:
		rows["accounts"] = editors.labelled_roles(rows["accounts"], _role_labels())
	return {
		"rows": rows,
		"roles": [{"value": role, "label": _role(role)} for role in roles],
		"periods": list(editors.PERIODS),
	}


@frappe.whitelist(methods=["POST"])
def apply_liabilities(company: str, accounts: str | list, payees: str | list) -> dict:
	"""The value of the field Liability Accounts and Payees from the rows of the editor, where a role may be given by
	its label, and its problems in the language of the user, each with its row."""
	_require_settings_of(company)
	value = editors.liabilities_value(editors.stored_roles(_rows(accounts), _role_labels()), _rows(payees))
	named = {row["account"] for row in json.loads(value or "{}").get("accounts", []) if row["account"]}
	infos = {name: _account(name) for name in named}
	meta = frappe.get_meta(SETTINGS)
	return {
		"value": value,
		"problems": [_located(meta, item) for item in editors.liability_problems(company, value, infos)],
	}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def liability_accounts(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | str | None = None
) -> list:
	"""The search of the field Account of a liability account: the ledger accounts of the company the settings take
	as one, by name, as far as the user may read them."""
	filters = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
	company = _require_settings_of(filters.get("company") if isinstance(filters, dict) else None)
	found = frappe.get_list(
		"Account",
		filters={
			"company": company,
			"is_group": 0,
			"disabled": 0,
			"root_type": ["in", list(pack_settings.ACCOUNT_FIELDS["liabilities"])],
		},
		or_filters=[["name", "like", f"%{txt}%"], ["account_name", "like", f"%{txt}%"]],
		fields=["name", "account_name", *ACCOUNT_INFO],
		order_by="name asc",
	)
	allowed = [row for row in found if editors.liability_account_allowed(company, _info(row))]
	return [(row.name, row.account_name) for row in allowed[start : start + page_len]]


def _with_meanings(items: list[dict]) -> list[dict]:
	return [{**item, "meaning": _(item["meaning"]) if item["meaning"] else ""} for item in items]


def _service_account(company: str, name: object) -> str:
	"""The Bank Account of the payment service as the form names it, which must be a company Bank Account of the
	company, as saving the settings requires."""
	if not isinstance(name, str) or not name.strip():
		frappe.throw(_(messages.SERVICE_ACCOUNT_MISSING))
	if frappe.db.get_value("Bank Account", {"name": name, "is_company_account": 1}, "company") != company:
		frappe.throw(_(messages.SERVICE_ACCOUNT_INVALID))
	return name


def _window(value: object) -> int:
	"""The transfer window as the form holds it, or the default when it holds none that the settings take."""
	try:
		window = int(value)  # type: ignore[arg-type]
	except TypeError, ValueError:
		return pack_settings.DEFAULT_WINDOW_DAYS
	return window if window >= 0 else pack_settings.DEFAULT_WINDOW_DAYS


def _list(value: object) -> object:
	return frappe.parse_json(value) if isinstance(value, str) else value


@frappe.whitelist()
def event_code_choices(
	company: str, service_bank_account: str | None, service_event_codes: str | None = None
) -> dict:
	"""The event codes on the submitted Bank Transactions of the payment service's Bank Account, each with the number
	of its rows, the directions seen, the date of its latest row and its meaning where the documentation gives one,
	and the codes of the field, which are chosen."""
	_require_settings_of(company)
	account = _service_account(company, service_bank_account)
	rows = frappe.get_all(
		site.BANK_TRANSACTION,
		filters={"company": company, "bank_account": account, "docstatus": 1},
		fields=["transaction_type", "deposit", "withdrawal", "date"],
	)
	seen = [
		pickers.SeenCode(
			row.transaction_type,
			1,
			deposits=int((row.deposit or 0) > 0),
			withdrawals=int((row.withdrawal or 0) > 0),
			latest=getdate(row.date) if row.date else None,
		)
		for row in rows
	]
	return {"codes": _with_meanings(pickers.event_code_choices(seen, service_event_codes))}


@frappe.whitelist(methods=["POST"])
def apply_event_codes(company: str, service_event_codes: str | None, codes: str | list) -> dict:
	"""The field Event Codes of Transfers from the codes chosen, one per line."""
	_require_settings_of(company)
	return {"value": pickers.event_codes_value(service_event_codes, _list(codes))}


TRANSACTION_FIELDS = ("name", "bank_account", "company", "date", "description", "reference_number")


def _service_rows(company: str, account: str) -> list:
	"""The submitted rows of the payment service's Bank Account, with the structured fields the site has."""
	meta = frappe.get_meta(site.BANK_TRANSACTION)
	structured = reading.structured_fields(field.fieldname for field in meta.fields).values()
	rows = frappe.get_all(
		site.BANK_TRANSACTION,
		filters={"company": company, "bank_account": account, "docstatus": 1},
		fields=[*TRANSACTION_FIELDS, "transaction_type", *structured],
		order_by="date asc, name asc",
	)
	return [reading.bank_row(row, service_account=account) for row in rows]


def _paired_ibans(company: str, account: str, window_value: object) -> list[tuple[str, int]]:
	services = [
		row for row in _service_rows(company, account) if row.source_bank_reference and row.booking_date
	]
	if not services:
		return []
	window = _window(window_value)
	others = [
		name
		for name in frappe.get_all(
			"Bank Account",
			filters={"company": company, "is_company_account": 1, "disabled": 0},
			pluck="name",
		)
		if name != account
	]
	if not others:
		return []
	rows = frappe.get_all(
		site.BANK_TRANSACTION,
		filters={
			"company": company,
			"bank_account": ["in", others],
			"docstatus": 1,
			"bank_party_iban": ["is", "set"],
			"date": [
				"between",
				[
					add_days(min(row.booking_date for row in services), -window),
					add_days(max(row.booking_date for row in services), window),
				],
			],
		},
		fields=[*TRANSACTION_FIELDS, "bank_party_iban"],
	)
	banks = [reading.bank_row(row, service_account=account) for row in rows]
	return pickers.paired_ibans(services, banks, window)


@frappe.whitelist()
def service_iban_choices(
	company: str,
	service_bank_account: str | None,
	service_counterparty_ibans: str | None = None,
	transfer_window_days: str | int | None = None,
) -> dict:
	"""The counterparty IBANs of the rows of the company's other Bank Accounts that carry the bank reference of a row
	of the payment service, within the transfer window, each with the number of such rows, and the IBANs of the
	field, each in full."""
	_require_settings_of(company)
	account = _service_account(company, service_bank_account)
	found = _paired_ibans(company, account, transfer_window_days)
	return {"ibans": pickers.iban_choices(found, service_counterparty_ibans)}


@frappe.whitelist(methods=["POST"])
def apply_service_ibans(
	company: str,
	service_bank_account: str | None,
	service_counterparty_ibans: str | None,
	ibans: str | list,
	transfer_window_days: str | int | None = None,
) -> dict:
	"""The field IBANs of the Payment Service from the IBANs chosen: the IBANs the picker offers again that are
	among them, in full. An IBAN of nothing offered names nothing."""
	_require_settings_of(company)
	account = _service_account(company, service_bank_account)
	found = _paired_ibans(company, account, transfer_window_days)
	offered = [*(iban for iban, _rows in found), *pickers.field_ibans(service_counterparty_ibans)]
	chosen = pickers.chosen_ibans(_list(ibans), offered)
	return {"value": pickers.ibans_value(service_counterparty_ibans, chosen)}


TAX_OFFICE_ROWS = 5000
"""The most rows of the company with a counterparty IBAN that the suggestion of the tax office's IBANs reads, the
latest first."""


def _tax_office_known(liabilities: str | None) -> tuple[str, ...]:
	"""The IBANs of the payee of the wage tax in the liabilities as the form holds them; refuses, saying what to do,
	a value without the documented form and liabilities without such a payee."""
	if editors.liabilities_rows(liabilities) is None:
		frappe.throw(
			_(messages.SETTING_UNREADABLE).format(_(frappe.get_meta(SETTINGS).get_label("liabilities")))
		)
	known = editors.payee_ibans(liabilities, WAGE_TAX_ROLE)
	if known is None:
		frappe.throw(_(messages.TAX_OFFICE_PAYEE_MISSING))
	return known


def _tax_office_ibans(company: str, known: tuple[str, ...]) -> list[pickers.SeenIban]:
	accounts = frappe.get_all(
		"Bank Account", filters={"company": company, "is_company_account": 1}, pluck="name"
	)
	if not accounts:
		return []
	rows = frappe.get_all(
		site.BANK_TRANSACTION,
		filters={
			"company": company,
			"bank_account": ["in", accounts],
			"docstatus": 1,
			"bank_party_iban": ["is", "set"],
		},
		fields=[*TRANSACTION_FIELDS, "bank_party_iban", "deposit", "withdrawal"],
		order_by="date desc, name desc",
		limit_page_length=TAX_OFFICE_ROWS,
	)
	return pickers.tax_office_ibans((reading.bank_row(row, service_account=None) for row in rows), known)


@frappe.whitelist()
def tax_office_iban_choices(company: str, liabilities: str | None = None) -> dict:
	"""The counterparty IBANs of the company's submitted rows whose text reads as one of the tax office and that the
	payee of the wage tax in the liabilities does not have yet, each with the number of its rows, deposits and
	withdrawals and the date of its latest row, each in full."""
	_require_settings_of(company)
	found = _tax_office_ibans(company, _tax_office_known(liabilities))
	return {"ibans": pickers.tax_office_iban_choices(found)}


@frappe.whitelist(methods=["POST"])
def apply_tax_office_ibans(company: str, liabilities: str | None, ibans: str | list) -> dict:
	"""The value of the liabilities with the IBANs chosen added to the payee of the wage tax: those the suggestion
	offers again that are among the IBANs sent, in full. An IBAN of nothing offered names
	nothing; nothing chosen is refused. Nothing is saved."""
	_require_settings_of(company)
	found = _tax_office_ibans(company, _tax_office_known(liabilities))
	chosen = pickers.chosen_ibans(_list(ibans), [item.iban for item in found])
	if not chosen:
		frappe.throw(_(messages.TAX_OFFICE_NONE_CHOSEN))
	return {"value": editors.add_payee_ibans(liabilities, WAGE_TAX_ROLE, chosen)}


@frappe.whitelist()
def optional_starter_rules(company: str) -> list[dict]:
	"""The starter rules loaded only when the manager chooses them, each with its title and warning in the language
	of the manager and the parameters it asks for, as the link controls of the dialog take them: label, document
	type, the filters with the company put in, and why the manager can search nothing, if so."""
	frappe.only_for(MANAGER)
	found = []
	for case, entry in starter.OPTIONAL.items():
		declared = {item.key: item for item in PARAMETERS[starter.ACTIONS[case]]}
		found.append(
			{
				"case": case,
				"title": _(entry.title),
				"warning": _(entry.warning or ""),
				"asks": [
					{
						"key": key,
						"label": _(declared[key].label),
						"help": _(declared[key].help),
						"doctype": declared[key].document_type,
						"filters": parameter_links.dialog_filters(declared[key], company),
						"unreadable": parameter_links.unreadable(declared[key]),
					}
					for key in entry.asks
				],
			}
		)
	return found


def _chosen(company: str, optional: object) -> dict[str, dict]:
	"""The optional rules the manager chose, by case, with the values they ask for; refuses an unknown case, a
	missing value and a document that does not fit its parameter."""
	if optional is None or optional == "":
		return {}
	try:
		chosen = json.loads(optional) if isinstance(optional, str) else optional
	except ValueError:
		chosen = None
	if not isinstance(chosen, dict) or not all(isinstance(value, dict) for value in chosen.values()):
		frappe.throw(_(messages.STARTER_OPTIONAL_INVALID))
	for case, values in chosen.items():
		entry = starter.OPTIONAL.get(case)
		if entry is None:
			frappe.throw(_(messages.STARTER_OPTIONAL_INVALID))
		declared = [item for item in PARAMETERS[starter.ACTIONS[case]] if item.key in entry.asks]
		for item in declared:
			if not values.get(item.key):
				frappe.throw(_(messages.STARTER_OPTIONAL_MISSING).format(_(entry.title), _(item.label)))
		parameter_links.refuse(declared, values, company)
	return chosen


def _company_starter(company: object, optional: object = None):
	"""The starter rules the settings of the company allow and those they do not, for the manager, with the optional
	rules the manager chose in `optional` (`_chosen`)."""
	frappe.only_for(MANAGER)
	if not isinstance(company, str) or not frappe.db.exists(SETTINGS, company):
		frappe.throw(_(messages.STARTER_NO_SETTINGS).format(company))
	suffix = starter.key_suffix(frappe.db.get_value("Company", company, "abbr"))
	if suffix is None:
		frappe.throw(_(messages.STARTER_NO_KEY).format(company))
	return starter.starter_rules(site.load_settings(company), suffix, _chosen(company, optional))


def _versions(key: str, *, lock: bool = False) -> list:
	"""Every version of a key, in any company and state, the oldest first; with `lock`, read with a lock."""
	return frappe.db.get_values(
		RULE,
		{"rule_key": key},
		["name", "version", "company", "state", "content_hash", "owner"],
		as_dict=True,
		order_by="version asc",
		for_update=lock,
	)


def _known(rows) -> tuple[starter.KnownVersion, ...]:
	found = []
	for row in rows:
		try:
			state = from_stored(STATES, row.state)
		except StoredValueError:
			state = RuleState.RETIRED
		found.append(starter.KnownVersion(row.version, row.content_hash or None, state))
	return tuple(found)


def _remarks(rule, rows) -> set[str]:
	"""The wordings a remark of the rule may have been loaded in: the English source and its translation in the
	language of the person asking, of the site and of each person who made a version of the key."""
	languages = {"en", frappe.local.lang or "en", frappe.db.get_default("lang") or "en"}
	owners = sorted({row.owner for row in rows if row.owner})
	if owners:
		languages |= set(frappe.get_all("User", filters={"name": ["in", owners]}, pluck="language")) - {
			None,
			"",
		}
	source = rule.parameters["remark"]
	return {source} | {_(source, lang=language) for language in sorted(languages)}


def _standing(rule, rows) -> starter.Standing:
	types = starter.condition_types(rule, site_registry.registry())
	return starter.standing(starter.starter_hashes(rule, types, _remarks(rule, rows)), _known(rows))


def _starter_doc(rule, company: str, version: int | None = None):
	"""The document of a starter rule as a draft in the mode Shadow, with its title and remark in the language of
	the manager; for a new version of a key, with that version."""
	parameters = {**rule.parameters, "remark": _(rule.parameters["remark"])}
	return frappe.get_doc(
		{
			"doctype": RULE,
			"rule_key": rule.key,
			"title": _(rule.title),
			"company": company,
			"rule_trigger": rule.trigger,
			"action": rule.action,
			"parameters": json.dumps(parameters, ensure_ascii=False, sort_keys=True),
			"checks": "\n".join(rule.checks),
			**starter.model_fields(rule),
			"mode": MODES[Mode.SHADOW],
			"conditions": [
				{
					"condition_group": item.group,
					"fact": item.fact,
					"operator": item.operator,
					"value": item.value,
				}
				for item in rule.conditions
			],
		}
		| ({"version": version} if version is not None else {})
	)


INVOICE_NUMBERS = {"sales": ("Sales Invoice", "name"), "purchase": ("Purchase Invoice", "bill_no")}
"""Where the numbers of each kind of invoice stand: the name of a sales invoice, and the supplier's number of a
purchase invoice."""
DERIVE_LIMIT = 2000


@frappe.whitelist()
def derive_invoice_pattern(company: str, kind: str) -> dict:
	"""Derive from My Invoices: a pattern proposed from the numbers of the company's submitted invoices of a kind, the
	latest first and at most DERIVE_LIMIT, with how many of them it matches and an example of each shape it takes.
	Nothing is saved; the person takes the pattern into the field or leaves it."""
	_require_settings_of(company)
	if kind not in INVOICE_NUMBERS:
		frappe.throw(_(messages.INVOICE_KIND_UNKNOWN).format(frappe.bold(str(kind))))
	doctype, field = INVOICE_NUMBERS[kind]
	numbers = frappe.get_all(
		doctype,
		filters={"company": company, "docstatus": 1},
		pluck=field,
		order_by="posting_date desc, creation desc",
		limit=DERIVE_LIMIT,
	)
	derived = number_patterns.derive_pattern(numbers)
	return {
		"pattern": derived.pattern,
		"matched": derived.matched,
		"total": derived.total,
		"share": derived.share,
		"examples": list(derived.examples),
	}


@frappe.whitelist(methods=["POST"])
def load_starter_rules(company: str, optional: str | dict | None = None) -> dict:
	"""Loads the starter rules the settings of the company allow as drafts in the mode Shadow, with their titles and
	remarks in the language of the manager, and the optional rules the manager chose in `optional`, a JSON object of
	the values each asks for by its case. Nothing is released, and a key that exists, in any company and version,
	is left as it is, so a second load changes nothing. Returns per starter rule, in the order of the pack, whether
	it was loaded, is unchanged, has a newer starter version (`starter.standing`) or its key is taken by another
	company, the rules not loaded with the settings they need, and the rules not loaded because another one takes
	over their rows, with what to do; a newer starter version names the highest version of the key and its open
	draft. For a manager who may write the Bank Posting Settings of the company; any other is refused before
	anything is read of the company."""
	frappe.only_for(MANAGER)
	_require_settings_of(company)
	rules, missing = _company_starter(company, optional)
	suffix = starter.key_suffix(frappe.db.get_value("Company", company, "abbr"))
	taken_over = starter.superseded(site.load_settings(company), suffix)
	loaded, unchanged, newer, listed = [], [], [], []
	for rule in rules:
		rows = _versions(rule.key)
		title = _(rule.title)
		if any(row.company != company for row in rows):
			listed.append({"key": rule.key, "title": title, "standing": "taken"})
			continue
		found = _standing(rule, rows)
		if found == starter.Standing.NEW:
			_starter_doc(rule, company).insert()
			loaded.append(rule.key)
			listed.append({"key": rule.key, "title": title, "standing": "loaded"})
		elif found == starter.Standing.UNCHANGED:
			unchanged.append(rule.key)
			listed.append({"key": rule.key, "title": title, "standing": "unchanged"})
		else:
			item = {
				"key": rule.key,
				"title": title,
				"version": max(row.version for row in rows),
				"draft": starter.open_draft(_known(rows)),
			}
			newer.append(item)
			listed.append({**item, "standing": "newer"})
	meta = frappe.get_meta(SETTINGS)
	return {
		"rules": listed,
		"loaded": loaded,
		"unchanged": unchanged,
		"newer": newer,
		"missing": [
			{
				"key": item.key,
				"title": _(item.title),
				"settings": ", ".join(_setting(meta, field, item.role) for field in item.fields),
			}
			for item in missing
		],
		"superseded": [_superseded(item) for item in taken_over],
	}


def _superseded(item: starter.Superseded) -> dict:
	"""A starter rule another one takes over, and what the manager does: nothing where the key has no version, and
	where it has one, which keeps working as it is, retire it before releasing the rule that takes over."""
	kept = bool(frappe.db.exists(RULE, {"rule_key": item.key}))
	message = messages.STARTER_SUPERSEDED_KEPT if kept else messages.STARTER_SUPERSEDED
	return {
		"key": item.key,
		"by_key": item.by_key,
		"kept": kept,
		"message": _(message).format(_(item.title), item.key, _(item.by_title), item.by_key),
	}


@frappe.whitelist(methods=["POST"])
def create_starter_version(company: str, key: str) -> str:
	"""Makes the starter rule the app ships now the next version of its key, as a draft in the mode Shadow with its
	title and remark in the language of the manager, and returns its name. Only for a key of the company whose
	versions all differ from the starter rule and that has no open draft; the versions there stay as they are, and
	releasing the draft retires the version before it as any new version does."""
	rules, _missing = _company_starter(company)
	rule = next((item for item in rules if item.key == key), None)
	if rule is None:
		frappe.throw(_(messages.STARTER_NOT_OFFERED).format(escape_html(str(key))))
	draft = _starter_doc(rule, company)
	frappe.has_permission(RULE, "create", doc=draft, throw=True)
	rows = _versions(key, lock=True)
	if any(row.company != company for row in rows):
		frappe.throw(_(messages.STARTER_OTHER_COMPANY).format(escape_html(key)))
	found = _standing(rule, rows)
	if found != starter.Standing.NEWER:
		frappe.throw(_(messages.STARTER_UNCHANGED).format(escape_html(key)))
	open_version = starter.open_draft(_known(rows))
	if open_version is not None:
		frappe.throw(_(messages.DRAFT_EXISTS).format(open_version))
	draft = _starter_doc(rule, company, next_version(row.version for row in rows))
	draft.content_hash = rule_hash(rules_module.core_rule(draft))
	with writing():
		draft.insert()
	draft.add_comment("Info", _(messages.STARTER_VERSION_MADE))
	return draft.name


def _setting(meta, field: str, role: str | None) -> str:
	label = _(meta.get_label(field))
	return _(messages.STARTER_ROLE).format(label, role) if role else label
