"""The invented state of the pictures of the README, built on a site through the real engine.

One company on the German standard chart SKR03, its banks, customers, suppliers and payroll, the starter rules of both
packs released in different modes, bank rows decided in every state a person meets (posted automatically, an open
proposal, confirmed, rejected, undone, a near miss, shadow decisions compared with what a person posted), an incoming
PDF invoice whose draft purchase invoice a rule proposes, and a document addressed to another company that is held.
No model is called: the questions of the documents pack get the answers recorded here, through the adapter's own
`completion`, as the tests of the engine do, and every job of the queue runs here, in this process. Every name,
number, IBAN and amount is invented; the IBANs carry the bank code 12345678 and valid check digits.

Run it on a site that has ERPNext and the app and nothing of this company, and take it off again afterwards:

	bench --site <site> execute automatisierungsbote.tests.readme_pictures.seed.build --kwargs '{"password": "..."}'
	bench --site <site> execute automatisierungsbote.tests.readme_pictures.seed.remove

The password is given to the user the pictures are taken as; `shoot.py` takes them (docs/en/development.md,
"Pictures of the README")."""

import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest import mock

import frappe
from frappe.utils import getdate

# The library behind the model adapter reads its table of models from the package, not from the network.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

COMPANY = "Musterwerk Nord GmbH"
ABBR = "MWN"
OTHER_COMPANY = "Musterwerk Süd GmbH"
OTHER_ABBR = "MWS"
CHART = "SKR03 mit Kontonummern"
BANK = "Beispielbank"
BANK_CODE = "12345678"

VIEWER = "erika.muster@example.com"
ACTOR = "automatisierung@example.com"
MODEL = "Model A"

START = "2026-09-01"


def iban(number: int) -> str:
	"""An invented German IBAN of the bank code 12345678 with valid check digits."""
	basic = f"{BANK_CODE}{number:010d}"
	check = 98 - int(f"{basic}131400") % 97
	return f"DE{check:02d}{basic}"


GIRO_IBAN, SAVINGS_IBAN, BANK_IBAN = iban(4711001), iban(4711002), iban(9000001)
CUSTOMERS = {
	"Kunde Muster AG": iban(5100001),
	"Gärtnerei Beispiel KG": iban(5100002),
	"Musterbau Beispiel GmbH": iban(5100003),
}
SUPPLIERS = {
	"Papierhaus Muster KG": iban(6200001),
	"Beispiel Hosting GmbH": iban(6200002),
	"Druckerei Beispiel OHG": iban(6200003),
}
TAX_OFFICE_IBAN = iban(7300001)
INSURER_IBAN = iban(7300002)
EMPLOYEE_IBAN = iban(7300003)
STRANGER_IBAN = iban(8400001)
HOLDING_IBAN = iban(8400002)
SUPPLIER_VAT_IDS = {"Papierhaus Muster KG": "DE100000001", "Beispiel Hosting GmbH": "DE100000002"}
COMPANY_VAT_ID = "DE200000001"
OTHER_VAT_ID = "DE200000002"

# A German site: the formats of the system while the seed stands, and where the ones it replaced are kept.
FORMATS = {
	"language": "de",
	"date_format": "dd.mm.yyyy",
	"number_format": "#.###,##",
	"time_zone": "Europe/Berlin",
	"country": "Germany",
	"currency": "EUR",
}
KEPT_FORMATS = "automatisierungsbote_readme_pictures_formats"
DEFAULT_FORMATS = ("date_format", "number_format")
# The fiscal years the seed made, which `remove` takes off again.
MADE_YEARS = "automatisierungsbote_readme_pictures_years"

DECISION = "Automation Decision"
RULE = "Automation Rule"
SETTINGS = "Automation Company Settings"


def number(value: str) -> str:
	return frappe.db.get_value("Account", {"company": COMPANY, "account_number": value}, "name")


def make(doctype: str, name: str, values: dict) -> str:
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
	return name


def leaf(doctype: str) -> str:
	return frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="creation")


def commit() -> None:
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the seed is a script, each step stands on the last


@contextmanager
def as_user(user: str) -> Iterator[None]:
	before = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(before)


# ------------------------------------------------------------------------------------------------------ the queue


class Queue:
	"""The engine's jobs run at once and in order, in this process: the hook's evaluation after the commit, the
	sweep's evaluations and comparisons. Frappe's and ERPNext's own jobs do not run."""

	def __init__(self) -> None:
		self.waiting: list[tuple] = []

	def schedule(self, *job) -> None:
		self.waiting.append(job)

	def run(self, method=None, *args, **kwargs) -> None:
		from automatisierungsbote import engine

		if method == engine.JOB:
			engine.evaluate(kwargs["subject_type"], kwargs["subject"], kwargs["generation"])

	def drain(self) -> None:
		from automatisierungsbote import engine

		while self.waiting:
			engine._enqueue(*self.waiting.pop(0))


@contextmanager
def engine_in_process(queue: Queue) -> Iterator[None]:
	from automatisierungsbote import engine, flow_adapter

	with (
		mock.patch.object(engine, "_enqueue_after_commit", side_effect=queue.schedule),
		mock.patch("frappe.enqueue", side_effect=queue.run),
		mock.patch.object(flow_adapter, "completion", side_effect=recorded_answer),
	):
		yield


# ---------------------------------------------------------------------------------------------- the model answers

LINE_ACCOUNTS = {
	"Kopierpapier": ("4930", "Büromaterial wie in den früheren Rechnungen des Lieferanten."),
	"Toner": ("4930", "Verbrauchsmaterial für den Bürodrucker."),
	"Versand": ("4930", "Versand des Büromaterials, mit ihm gebucht."),
}


READING: dict[str, object] = {}
"""The reading of the document the engine is evaluating, as the structure question answers it."""


def recorded_answer(kwargs):
	"""The answer recorded for each question: for the account of each line, an account for each line by the line's
	name; for the structure of a document, the reading of the document being evaluated."""
	from automatisierungsbote.flow_adapter import Completion

	text = json.dumps(kwargs.get("messages"), ensure_ascii=False)
	if "account_chart" not in text:
		return Completion(json.dumps(READING))
	lines = []
	for position, (name, (account, reason)) in enumerate(LINE_ACCOUNTS.items(), start=1):
		if name in text:
			lines.append(
				{"line": str(position), "account": account, "sure": "yes", "asset": "no", "reason": reason}
			)
	return Completion(
		json.dumps(
			{
				"tax_case": "domestic",
				"tax_reason": "Ein inländischer Lieferant berechnet 19 % Umsatzsteuer.",
				"lines": lines,
			}
		)
	)


# --------------------------------------------------------------------------------------------- the master data


def german_formats() -> None:
	"""Sets the formats of a German site and keeps the ones it replaces for `remove`."""
	if frappe.db.get_default(KEPT_FORMATS) is None:
		kept = {key: frappe.db.get_single_value("System Settings", key) for key in FORMATS}
		defaults = {key: frappe.db.get_default(key) for key in DEFAULT_FORMATS}
		frappe.db.set_default(KEPT_FORMATS, json.dumps({"values": kept, "defaults": defaults}))
	system_settings(FORMATS, {key: FORMATS[key] for key in DEFAULT_FORMATS})


def system_settings(values: dict, defaults: dict) -> None:
	"""Saves the System Settings and the global defaults of the formats, which the desk reads before them."""
	document = frappe.get_single("System Settings")
	document.update(values)
	document.flags.ignore_mandatory = True
	document.save(ignore_permissions=True)
	for key, value in defaults.items():
		frappe.db.set_default(key, value)
	frappe.clear_cache()


def site_basics() -> None:
	from erpnext.setup.setup_wizard.operations.install_fixtures import install
	from frappe.desk.page.setup_wizard.install_fixtures import update_genders

	if not frappe.db.get_value("Customer Group", {"is_group": 0}):
		update_genders()
		install("Germany")
	made = json.loads(frappe.db.get_default(MADE_YEARS) or "[]")
	for year in (2025, 2026, 2027):
		if not frappe.db.exists("Fiscal Year", {"year_start_date": f"{year}-01-01"}):
			made.append(
				frappe.get_doc(
					{
						"doctype": "Fiscal Year",
						"year": str(year),
						"year_start_date": f"{year}-01-01",
						"year_end_date": f"{year}-12-31",
					}
				)
				.insert()
				.name
			)
	frappe.db.set_default(MADE_YEARS, json.dumps(made))


def company(name: str, abbr: str, vat_id: str) -> None:
	if not frappe.db.exists("Company", name):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": abbr,
				"default_currency": "EUR",
				"country": "Germany",
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": CHART,
				"tax_id": vat_id,
			}
		).insert()
	address = f"{name}-Rechnungsadresse"
	if not frappe.db.exists("Address", address):
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": name,
				"address_type": "Billing",
				"address_line1": "Musterstraße 12",
				"city": "Musterstadt",
				"pincode": "12345",
				"country": "Germany",
				"is_your_company_address": 1,
				"links": [{"link_doctype": "Company", "link_name": name}],
			}
		).insert()


def account(account_number: str, title: str, beside: str, account_type: str = "") -> str:
	found = number(account_number)
	if found:
		return found
	parent = frappe.db.get_value("Account", number(beside), "parent_account")
	values = frappe.db.get_value("Account", parent, ["root_type"], as_dict=True)
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": title,
				"account_number": account_number,
				"parent_account": parent,
				"company": COMPANY,
				"root_type": values.root_type,
				"account_type": account_type,
				"account_currency": "EUR",
			}
		)
		.insert()
		.name
	)


def users() -> None:
	from automatisierungsbote.core.lifecycle import ENGINE, MANAGER, REVIEWER

	for email, first, last, roles in (
		(
			VIEWER,
			"Erika",
			"Muster",
			["System Manager", "Accounts Manager", "Accounts User", MANAGER, REVIEWER],
		),
		(ACTOR, "Automatisierung", "", [ENGINE, "Accounts User"]),
	):
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": first,
					"last_name": last,
					"language": "de",
					"send_welcome_email": 0,
					"roles": [{"role": role} for role in roles],
				}
			).insert(ignore_permissions=True)
	if not frappe.db.exists("User Permission", {"user": VIEWER, "allow": "Company", "for_value": COMPANY}):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": VIEWER,
				"allow": "Company",
				"for_value": COMPANY,
				"is_default": 1,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)


def master_data() -> None:
	site_basics()
	company(COMPANY, ABBR, COMPANY_VAT_ID)
	company(OTHER_COMPANY, OTHER_ABBR, OTHER_VAT_ID)
	account("1210", "Tagesgeldkonto", "1200", "Bank")
	account("1360", "Geldtransit", "1590")
	account("1741", "Verbindlichkeiten aus Lohn- und Kirchensteuer", "1740", "Tax")
	account("1742", "Verbindlichkeiten im Rahmen der sozialen Sicherheit", "1740")
	make("Bank", BANK, {"bank_name": BANK})
	for title, ledger, value in (
		("Geschäftskonto", number("1200"), GIRO_IBAN),
		("Tagesgeld", number("1210"), SAVINGS_IBAN),
	):
		make(
			"Bank Account",
			f"{title} - {BANK}",
			{
				"account_name": title,
				"bank": BANK,
				"account": ledger,
				"is_company_account": 1,
				"company": COMPANY,
				"iban": value,
			},
		)
	for name, value in CUSTOMERS.items():
		make(
			"Customer",
			name,
			{"customer_name": name, "customer_group": leaf("Customer Group"), "territory": leaf("Territory")},
		)
		make(
			"Bank Account",
			f"{name} - {BANK}",
			{"account_name": name, "bank": BANK, "party_type": "Customer", "party": name, "iban": value},
		)
	for name, value in SUPPLIERS.items():
		make(
			"Supplier",
			name,
			{
				"supplier_name": name,
				"supplier_group": leaf("Supplier Group"),
				"country": "Germany",
				"tax_id": SUPPLIER_VAT_IDS.get(name),
			},
		)
		make(
			"Bank Account",
			f"{name} - {BANK}",
			{"account_name": name, "bank": BANK, "party_type": "Supplier", "party": name, "iban": value},
		)
	for code, title in (("BERATUNG", "Beratung"), ("BUEROBEDARF", "Bürobedarf"), ("HOSTING", "Hosting")):
		make(
			"Item",
			code,
			{
				"item_code": code,
				"item_name": title,
				"item_group": leaf("Item Group"),
				"stock_uom": "Nos",
				"is_stock_item": 0,
			},
		)
	users()
	frappe.db.set_value("Company", COMPANY, "default_currency", "EUR")
	commit()


def employee() -> str:
	found = frappe.db.get_value("Employee", {"first_name": "Max", "company": COMPANY})
	if found:
		return found
	return (
		frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "Max",
				"last_name": "Mustermann",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2024-01-01",
				"company": COMPANY,
				"status": "Active",
			}
		)
		.insert()
		.name
	)


# ------------------------------------------------------------------------------------------------- the settings


def settings() -> None:
	from automatisierungsbote.tests.helpers import make_flow_model

	person = employee()
	giro = f"Geschäftskonto - {BANK}"
	if "bankbote" in frappe.get_installed_apps() and not frappe.db.exists("Reconciliation Settings", COMPANY):
		frappe.get_doc(
			{
				"doctype": "Reconciliation Settings",
				"company": COMPANY,
				"transit_account": number("1360"),
				"fee_account": number("4970"),
				"transfer_window_days": 5,
				"sales_invoice_pattern": r"ACC-SINV-\d{4}-\d{5}",
				"purchase_invoice_pattern": r"RE-\d{4}-\d{4}",
			}
		).insert(ignore_permissions=True)
	values = {
		"doctype": "Bank Posting Settings",
		"company": COMPANY,
		"start_date": START,
		"max_automatic_amount": 2500,
		"interest_income_account": number("2650"),
		"own_banks": json.dumps(
			{
				giro: {"names": [BANK], "ibans": [BANK_IBAN]},
				f"Tagesgeld - {BANK}": {"names": [BANK], "ibans": [BANK_IBAN]},
			}
		),
		"liabilities": json.dumps(
			{
				"accounts": [
					{"role": "wage_tax", "account": number("1741")},
					{"role": "social_security", "account": number("1742")},
					{"role": "net_wages", "account": number("1740")},
				],
				"payees": [
					{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN]},
					{"roles": ["social_security"], "ibans": [INSURER_IBAN]},
					{"roles": ["net_wages"], "ibans": [EMPLOYEE_IBAN], "party": person},
				],
			}
		),
		"stopped_counterparties": [{"iban": HOLDING_IBAN, "reason": "Intercompany"}],
	}
	if not frappe.db.exists("Bank Posting Settings", COMPANY):
		frappe.get_doc(values).insert()
	if not frappe.db.exists("Flow Model", MODEL):
		make_flow_model(MODEL, model_id="example/model-a")
	for name in (COMPANY, OTHER_COMPANY):
		if not frappe.db.exists(SETTINGS, name):
			frappe.get_doc(
				{
					"doctype": SETTINGS,
					"company": name,
					"evaluation_enabled": 1,
					"evaluate_from": START,
					"automatic_allowed": 0,
					"acting_user": ACTOR,
				}
			).insert(ignore_permissions=True)
	frappe.db.set_value(SETTINGS, COMPANY, {"model_steps_allowed": 1, "model": MODEL})
	commit()


# ---------------------------------------------------------------------------------------------------- the rules


def rules() -> dict[str, str]:
	"""Both packs' starter rules, released: the rules of the bank without a model step and the rules of the documents.
	Returns the released rule of each case by its key."""
	from automatisierungsbote import documents_rules
	from automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings import (
		load_starter_rules,
	)

	with as_user(VIEWER):
		load_starter_rules(COMPANY)
		documents_rules.load_starter_rules(COMPANY)
	released = {}
	for name in frappe.get_all(RULE, filters={"company": COMPANY}, pluck="name", order_by="creation"):
		rule = frappe.get_doc(RULE, name)
		if rule.rule_key.startswith("bank.") and rule.prompt_template:
			continue
		if rule.docstatus == 0:
			with as_user(VIEWER):
				rule.submit()
		released[rule.rule_key] = rule.name
	commit()
	return released


def key(case: str, pack: str = "bank") -> str:
	return f"{pack}.{case}.{ABBR.lower()}"


def set_mode(rule: str, mode: str) -> None:
	from automatisierungsbote.guard import writing

	with writing():
		frappe.db.set_value(RULE, rule, "mode", mode)


# ------------------------------------------------------------------------------------------------ the documents


def item_tax_template(title: str, account_number: str) -> str:
	"""An item tax template that maps one tax account of the company's templates to 19 %, so that an invoice gets the
	one tax row of its rate."""
	name = f"{title} - {ABBR}"
	if not frappe.db.exists("Item Tax Template", name):
		frappe.get_doc(
			{
				"doctype": "Item Tax Template",
				"title": title,
				"company": COMPANY,
				"taxes": [{"tax_type": number(account_number), "tax_rate": 19}],
			}
		).insert()
	return name


def sales_invoice(customer: str, rate: float, day: str) -> str:
	document = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": customer,
			"posting_date": day,
			"set_posting_time": 1,
			"due_date": str(getdate(day) + timedelta(days=14)),
			"currency": "EUR",
			"items": [
				{
					"item_code": "BERATUNG",
					"qty": 1,
					"rate": rate,
					"income_account": number("8400"),
					"item_tax_template": item_tax_template("Umsatzsteuer 19 %", "1776"),
				}
			],
			"taxes_and_charges": f"Lieferung oder sonstige Leistung im Inland - {ABBR}",
		}
	)
	document.insert()
	document.submit()
	return document.name


def purchase_invoice(supplier: str, bill: str, item: str, account_number: str, rate: float, day: str) -> str:
	document = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"company": COMPANY,
			"supplier": supplier,
			"bill_no": bill,
			"bill_date": day,
			"posting_date": day,
			"set_posting_time": 1,
			"due_date": str(getdate(day) + timedelta(days=14)),
			"currency": "EUR",
			"items": [
				{
					"item_code": item,
					"qty": 1,
					"rate": rate,
					"expense_account": number(account_number),
					"item_tax_template": item_tax_template("Vorsteuer 19 %", "1576"),
				}
			],
			"taxes_and_charges": f"Sonstige Leistung aus dem Inland - {ABBR}",
		}
	)
	document.insert()
	document.submit()
	return document.name


def payroll(day: str, amounts: dict[str, float]) -> None:
	"""The payroll's Journal Entry of a month, which leaves the three liabilities open."""
	person = employee()
	rows = [
		{
			"account": number("4120"),
			"debit_in_account_currency": sum(amounts.values()),
			"cost_center": frappe.db.get_value("Company", COMPANY, "cost_center"),
		}
	]
	for key, account_number in (("wage_tax", "1741"), ("social_security", "1742"), ("net_wages", "1740")):
		row = {"account": number(account_number), "credit_in_account_currency": amounts[key]}
		if key == "net_wages":
			row |= {"party_type": "Employee", "party": person}
		rows.append(row)
	frappe.get_doc(
		{"doctype": "Journal Entry", "company": COMPANY, "posting_date": day, "accounts": rows}
	).insert().submit()


# ------------------------------------------------------------------------------------------------- the bank rows


def row(queue: Queue, bank_account: str, day: str, **fields) -> str:
	document = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"date": day,
			"bank_account": f"{bank_account} - {BANK}",
			"company": COMPANY,
			"currency": "EUR",
			**fields,
		}
	).insert()
	document.submit()
	queue.drain()
	commit()
	return document.name


def decided(name: str, subject_type: str = "Bank Transaction"):
	found = frappe.get_all(
		DECISION,
		filters={"subject_type": subject_type, "subject": name},
		pluck="name",
		order_by="generation desc",
		limit=1,
	)
	return frappe.get_doc(DECISION, found[0]) if found else None


def by_hand(name: str, day: str, second_account: str) -> None:
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		create_journal_entry_bts,
	)

	create_journal_entry_bts(
		name,
		reference_number=name,
		reference_date=day,
		posting_date=day,
		entry_type="Bank Entry",
		second_account=second_account,
	)


def backdate(decision: str, day: str) -> None:
	moment = datetime.combine(getdate(day), datetime.min.time()) + timedelta(hours=9)
	frappe.db.set_value(DECISION, decision, "creation", moment, update_modified=False)


def bank(queue: Queue, released: dict[str, str]) -> None:
	from automatisierungsbote import decisions, engine
	from automatisierungsbote import rules as rule_actions

	for rule_key, rule in released.items():
		if rule_key.startswith("bank."):
			set_mode(rule, "Shadow")
	fee = released[key("fee")]

	# Sixteen account fees over ten weeks in shadow, each posted by hand as the shadow decision said: the gate passes.
	fee_rows = []
	for index in range(16):
		day = str(getdate(START) + timedelta(days=index * 5))
		name = row(
			queue,
			"Geschäftskonto",
			day,
			withdrawal=float(f"{7 + index % 4}.{(index * 7) % 100:02d}"),
			bank_party_name=BANK,
			description=f"Entgelt Kontoführung {getdate(day).strftime('%m/%Y')}",
		)
		backdate(decided(name).name, day)
		fee_rows.append((name, day))
	# Shadow: payroll against its liabilities; the net wages are posted by hand to another account.
	payroll("2026-10-28", {"wage_tax": 512.40, "social_security": 1103.85, "net_wages": 2384.75})
	net = row(
		queue,
		"Geschäftskonto",
		"2026-10-30",
		withdrawal=2384.75,
		bank_party_name="Max Mustermann",
		bank_party_iban=EMPLOYEE_IBAN,
		description="Gehalt 10/2026",
	)
	by_hand(net, "2026-10-30", number("4120"))
	for name, day in fee_rows:
		by_hand(name, day, number("4970"))
	commit()
	engine.sweep()
	queue.drain()
	commit()
	with as_user(VIEWER):
		rule_actions.change_mode(
			fee, "Automatic", "Sechzehn Schattenentscheidungen stimmen mit den Buchungen überein."
		)
	frappe.db.set_value(SETTINGS, COMPANY, "automatic_allowed", 1)
	commit()

	for case in ("customer_payment", "supplier_payment", "sales_invoice", "purchase_invoice", "interest"):
		set_mode(released[key(case)], "Proposal")
	commit()

	# Posted automatically.
	row(
		queue,
		"Geschäftskonto",
		"2026-11-30",
		withdrawal=9.90,
		bank_party_name=BANK,
		description="Entgelt Kontoführung 11/2026",
	)

	# Open proposals.
	invoice = sales_invoice("Kunde Muster AG", 1200, "2026-11-03")
	row(
		queue,
		"Geschäftskonto",
		"2026-11-24",
		deposit=1428,
		bank_party_name="Kunde Muster AG",
		bank_party_iban=CUSTOMERS["Kunde Muster AG"],
		description=f"Rechnung {invoice} vielen Dank",
	)
	purchase_invoice("Beispiel Hosting GmbH", "RE-2026-1187", "HOSTING", "4930", 89, "2026-11-02")
	row(
		queue,
		"Geschäftskonto",
		"2026-11-16",
		withdrawal=105.91,
		bank_party_name="Beispiel Hosting GmbH",
		bank_party_iban=SUPPLIERS["Beispiel Hosting GmbH"],
		description="RE-2026-1187 Kundennummer 40817",
	)
	row(
		queue,
		"Tagesgeld",
		"2026-11-29",
		deposit=12.37,
		bank_party_name=BANK,
		description="Habenzinsen 3. Quartal",
	)

	# Confirmed, then one undone.
	confirmed = sales_invoice("Gärtnerei Beispiel KG", 450, "2026-10-12")
	name = row(
		queue,
		"Geschäftskonto",
		"2026-10-27",
		deposit=535.50,
		bank_party_name="Gärtnerei Beispiel KG",
		bank_party_iban=CUSTOMERS["Gärtnerei Beispiel KG"],
		description=f"{confirmed}",
	)
	with as_user(VIEWER):
		decisions.confirm(decided(name).name)
	commit()
	undone = sales_invoice("Musterbau Beispiel GmbH", 980, "2026-10-05")
	name = row(
		queue,
		"Geschäftskonto",
		"2026-10-20",
		deposit=1166.20,
		bank_party_name="Musterbau Beispiel GmbH",
		bank_party_iban=CUSTOMERS["Musterbau Beispiel GmbH"],
		description=f"Zahlung {undone}",
	)
	with as_user(VIEWER):
		decisions.confirm(decided(name).name)
		commit()
		decisions.undo(decided(name).name, "Die Zahlung gehört zu einer späteren Rechnung des Kunden.")
	commit()

	# Rejected.
	purchase_invoice("Druckerei Beispiel OHG", "RE-2026-0412", "BUEROBEDARF", "4930", 310, "2026-10-08")
	name = row(
		queue,
		"Geschäftskonto",
		"2026-10-22",
		withdrawal=368.90,
		bank_party_name="Druckerei Beispiel OHG",
		bank_party_iban=SUPPLIERS["Druckerei Beispiel OHG"],
		description="RE-2026-0412",
	)
	with as_user(VIEWER):
		decisions.reject(decided(name).name, "Mit einer Gutschrift verrechnet, von Hand gebucht.")
	commit()

	# Shadow, not compared yet: social security and a transfer between own accounts.
	row(
		queue,
		"Geschäftskonto",
		"2026-11-26",
		withdrawal=1103.85,
		bank_party_name="Beispiel Krankenkasse",
		bank_party_iban=INSURER_IBAN,
		description="Beitrag 10/2026 Betriebsnummer 12345678",
	)
	row(
		queue,
		"Geschäftskonto",
		"2026-11-05",
		withdrawal=3000,
		bank_party_name=COMPANY,
		bank_party_iban=SAVINGS_IBAN,
		description="Umbuchung Tagesgeld",
	)

	# Near misses: a partial payment from an unknown account, and a counterparty on the stop list.
	partial = sales_invoice("Kunde Muster AG", 2000, "2026-11-10")
	row(
		queue,
		"Geschäftskonto",
		"2026-11-26",
		deposit=1000,
		bank_party_name="M. Beispiel",
		bank_party_iban=STRANGER_IBAN,
		description=f"Teilzahlung {partial}",
	)
	row(
		queue,
		"Geschäftskonto",
		"2026-11-18",
		withdrawal=5000,
		bank_party_name="Musterwerk Holding GmbH",
		bank_party_iban=HOLDING_IBAN,
		description="Darlehen Rate November",
	)


# ------------------------------------------------------------------------------------------------- the e-invoice

CII = """<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
 xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
 xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter>
<ram:ID>urn:cen.eu:en16931:2017</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter>
</rsm:ExchangedDocumentContext>
<rsm:ExchangedDocument><ram:ID>{number}</ram:ID><ram:TypeCode>380</ram:TypeCode>
<ram:IssueDateTime><udt:DateTimeString format="102">{day}</udt:DateTimeString></ram:IssueDateTime>
</rsm:ExchangedDocument>
<rsm:SupplyChainTradeTransaction>
{lines}
<ram:ApplicableHeaderTradeAgreement>
<ram:SellerTradeParty><ram:Name>{seller}</ram:Name>
<ram:PostalTradeAddress><ram:PostcodeCode>12345</ram:PostcodeCode><ram:LineOne>Beispielweg 3</ram:LineOne>
<ram:CityName>Musterstadt</ram:CityName><ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress>
<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{seller_vat}</ram:ID></ram:SpecifiedTaxRegistration>
</ram:SellerTradeParty>
<ram:BuyerTradeParty><ram:Name>{buyer}</ram:Name>
<ram:PostalTradeAddress><ram:PostcodeCode>12345</ram:PostcodeCode><ram:LineOne>Musterstraße 12</ram:LineOne>
<ram:CityName>Musterstadt</ram:CityName><ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress>
<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{buyer_vat}</ram:ID></ram:SpecifiedTaxRegistration>
</ram:BuyerTradeParty>
</ram:ApplicableHeaderTradeAgreement>
<ram:ApplicableHeaderTradeDelivery/>
<ram:ApplicableHeaderTradeSettlement>
<ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode>
<ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{seller_iban}</ram:IBANID></ram:PayeePartyCreditorFinancialAccount>
</ram:SpecifiedTradeSettlementPaymentMeans>
<ram:ApplicableTradeTax><ram:CalculatedAmount>{tax}</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode>
<ram:BasisAmount>{net}</ram:BasisAmount><ram:CategoryCode>S</ram:CategoryCode>
<ram:RateApplicablePercent>19.00</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:SpecifiedTradePaymentTerms><ram:Description>Zahlbar innerhalb von 14 Tagen ohne Abzug</ram:Description>
<ram:DueDateDateTime><udt:DateTimeString format="102">{due}</udt:DateTimeString></ram:DueDateDateTime>
</ram:SpecifiedTradePaymentTerms>
<ram:SpecifiedTradeSettlementHeaderMonetarySummation>
<ram:LineTotalAmount>{net}</ram:LineTotalAmount>
<ram:TaxBasisTotalAmount>{net}</ram:TaxBasisTotalAmount>
<ram:TaxTotalAmount currencyID="EUR">{tax}</ram:TaxTotalAmount>
<ram:GrandTotalAmount>{gross}</ram:GrandTotalAmount>
<ram:DuePayableAmount>{gross}</ram:DuePayableAmount>
</ram:SpecifiedTradeSettlementHeaderMonetarySummation>
</ram:ApplicableHeaderTradeSettlement>
</rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>
"""

LINE = """<ram:IncludedSupplyChainTradeLineItem>
<ram:AssociatedDocumentLineDocument><ram:LineID>{position}</ram:LineID></ram:AssociatedDocumentLineDocument>
<ram:SpecifiedTradeProduct><ram:Name>{name}</ram:Name></ram:SpecifiedTradeProduct>
<ram:SpecifiedLineTradeAgreement>
<ram:NetPriceProductTradePrice><ram:ChargeAmount>{price}</ram:ChargeAmount></ram:NetPriceProductTradePrice>
</ram:SpecifiedLineTradeAgreement>
<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="C62">{quantity}</ram:BilledQuantity>
</ram:SpecifiedLineTradeDelivery>
<ram:SpecifiedLineTradeSettlement>
<ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>S</ram:CategoryCode>
<ram:RateApplicablePercent>19.00</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>{amount}</ram:LineTotalAmount>
</ram:SpecifiedTradeSettlementLineMonetarySummation>
</ram:SpecifiedLineTradeSettlement>
</ram:IncludedSupplyChainTradeLineItem>"""


def einvoice(
	number_: str, day: str, due: str, seller: str, buyer: str, buyer_vat: str, lines: list[tuple]
) -> bytes:
	"""An e-invoice of EN 16931 in the CII syntax, every line at 19 %."""
	rendered, net = [], 0
	for position, (name, quantity, price) in enumerate(lines, start=1):
		amount = round(quantity * price, 2)
		net += amount
		rendered.append(
			LINE.format(
				position=position, name=name, price=f"{price:.2f}", quantity=quantity, amount=f"{amount:.2f}"
			)
		)
	tax = round(net * 0.19, 2)
	return CII.format(
		number=number_,
		day=day,
		due=due,
		lines="\n".join(rendered),
		seller=seller,
		seller_vat=SUPPLIER_VAT_IDS[seller],
		seller_iban=SUPPLIERS[seller],
		buyer=buyer,
		buyer_vat=buyer_vat,
		net=f"{net:.2f}",
		tax=f"{tax:.2f}",
		gross=f"{net + tax:.2f}",
	).encode()


def reading_of(xml: bytes) -> dict:
	"""The reading a model gives of the printed invoice: what the invoice's own data say, with the addressee."""
	from automatisierungsbote.packs.documents import einvoice as reader

	data = reader.read(xml).data
	data["addressee"] = {
		"kind": "company",
		"name_as_printed": data["buyer"]["name"],
		"evidence": data["buyer"]["name"],
	}
	return data


def invoice_pdf(reading: dict) -> bytes:
	"""The printed invoice of a reading: one page with the parties, the lines and the totals."""
	from automatisierungsbote.tests import documents_files

	seller, buyer, totals = reading["seller"], reading["buyer"], reading["totals"]
	cells = [
		(72, 780, f"{seller['name']}, {seller['street']}, {seller['postcode']} {seller['city']}"),
		(72, 720, buyer["name"]),
		(72, 705, "Musterstrasse 12"),
		(72, 690, "12345 Musterstadt"),
		(380, 720, f"Rechnung {reading['document']['number']}"),
		(380, 705, f"Datum {reading['document']['issue_date']}"),
		(380, 690, f"USt-IdNr. {buyer['vat_id']}"),
		(72, 640, "Pos  Bezeichnung            Menge   Preis    Betrag"),
	]
	for index, line in enumerate(reading["lines"]):
		cells.append(
			(
				72,
				620 - 18 * index,
				f"{index + 1}    {line['item_name']:<22} {line['quantity']:>5} {line['unit_net_price']:>8} "
				f"{line['line_net_amount']:>9}",
			)
		)
	bottom = 620 - 18 * len(reading["lines"]) - 20
	for offset, (label, key) in enumerate(
		(("Netto", "total_net"), ("Umsatzsteuer 19 %", "total_vat"), ("Gesamt", "total_gross"))
	):
		cells.append((300, bottom - 16 * offset, f"{label:<20} {totals.get(key, '')} EUR"))
	cells.append((72, bottom - 80, f"Zahlbar bis {reading['payment']['due_date']} auf {seller_iban(seller)}"))
	cells.append((72, bottom - 96, f"USt-IdNr. {seller['vat_id']}"))
	return documents_files.pdf([cells])


def seller_iban(seller: dict) -> str:
	return SUPPLIERS[seller["name"]]


def file_in_intake(queue: Queue, file_name: str, content: bytes) -> str:
	from automatisierungsbote.packs.documents import intake, intake_site

	intake_site.ensure_folders()
	folder = f"{intake.INTAKE}/{COMPANY}"
	intake_site.ensure_folder(folder)
	with as_user(VIEWER):
		name = (
			frappe.get_doc(
				{
					"doctype": "File",
					"file_name": file_name,
					"content": content,
					"is_private": 1,
					"folder": folder,
				}
			)
			.insert()
			.name
		)
	commit()
	queue.drain()
	commit()
	return name


def documents(queue: Queue, released: dict[str, str]) -> None:
	for rule_key, rule in released.items():
		if rule_key.startswith("documents."):
			set_mode(rule, "Proposal")
	# The supplier's earlier invoices, which the history of its lines is made of.
	for bill, day in (("RE-2026-0311", "2026-09-14"), ("RE-2026-0398", "2026-10-13")):
		purchase_invoice("Papierhaus Muster KG", bill, "BUEROBEDARF", "4930", 186.40, day)
	commit()
	paper = (
		"RE-2026-0457",
		"20261124",
		"20261208",
		"Papierhaus Muster KG",
		COMPANY,
		COMPANY_VAT_ID,
		[("Kopierpapier", 10, 4.95), ("Toner", 2, 64.90), ("Versand", 1, 5.90)],
	)
	READING.clear()
	READING.update(reading_of(einvoice(*paper)))
	file_in_intake(queue, "RE-2026-0457.pdf", invoice_pdf(READING))
	READING.clear()
	file_in_intake(
		queue,
		"RE-2026-1203.xml",
		einvoice(
			"RE-2026-1203",
			"20261125",
			"20261209",
			"Beispiel Hosting GmbH",
			"Musterwerk Ost GmbH",
			"DE200000009",
			[("Webhosting Dezember", 1, 89.00)],
		),
	)


def build(password: str | None = None) -> None:
	"""Builds the state; `password`, when given, becomes the password of the user the pictures are taken as."""
	frappe.set_user("Administrator")
	frappe.local.lang = FORMATS["language"]
	queue = Queue()
	with engine_in_process(queue):
		german_formats()
		master_data()
		settings()
		released = rules()
		bank(queue, released)
		documents(queue, released)
	if password:
		from frappe.utils.password import update_password

		update_password(VIEWER, password)
	commit()
	sys.stdout.write(f"seeded {COMPANY}; the pictures are taken as {VIEWER}\n")


# ------------------------------------------------------------------------------------------------ the way back


def remove() -> None:
	"""Takes the seed off the site again: every record of the two companies, with the rows of its child tables, the
	parties, items, bank, users and model it made, the files of its documents and the history of all of them, the
	fiscal years it made and the formats it replaced.

		bench --site <site> execute automatisierungsbote.tests.readme_pictures.seed.remove"""
	companies = (COMPANY, OTHER_COMPANY)
	gone: dict[str, list[str]] = {}

	def drop(doctype: str, names: list[str]) -> None:
		if not names:
			return
		gone.setdefault(doctype, []).extend(names)
		meta = frappe.get_meta(doctype)
		for field in meta.get_table_fields():
			frappe.db.delete(field.options, {"parenttype": doctype, "parent": ["in", names]})
		frappe.db.delete(doctype, {"name": ["in", names]})

	from automatisierungsbote.guard import writing
	from automatisierungsbote.packs.documents import intake

	with writing():
		for doctype in frappe.get_all(
			"DocField",
			filters={
				"fieldname": "company",
				"fieldtype": "Link",
				"options": "Company",
				"parenttype": ["!=", ""],
			},
			pluck="parent",
			distinct=True,
		):
			meta = frappe.get_meta(doctype)
			if meta.issingle or meta.istable or meta.is_virtual or doctype == "Company":
				continue
			if not frappe.db.table_exists(doctype):
				continue
			drop(doctype, frappe.get_all(doctype, filters={"company": ["in", companies]}, pluck="name"))
		for doctype, names in (
			("Customer", list(CUSTOMERS)),
			("Supplier", list(SUPPLIERS)),
			("Item", ["BERATUNG", "BUEROBEDARF", "HOSTING"]),
			("Bank Account", [f"{name} - {BANK}" for name in (*CUSTOMERS, *SUPPLIERS)]),
			("Bank", [BANK]),
			("User Permission", frappe.get_all("User Permission", {"user": VIEWER}, pluck="name")),
			("Flow Model", [MODEL]),
			("Address", frappe.get_all("Address", {"address_title": ["in", companies]}, pluck="name")),
		):
			drop(doctype, [name for name in names if frappe.db.exists(doctype, name)])
		attached = [
			name
			for doctype, names in gone.items()
			for name in frappe.get_all(
				"File", {"attached_to_doctype": doctype, "attached_to_name": ["in", names]}, pluck="name"
			)
		]
		folders = [f"{intake.INTAKE}/{name}" for name in companies]
		filed = frappe.get_all("File", {"folder": ["in", folders]}, pluck="name")
		for name in attached + filed + [folder for folder in folders if frappe.db.exists("File", folder)]:
			frappe.delete_doc("File", name, ignore_permissions=True, force=True, delete_permanently=True)
		for doctype, names in gone.items():
			for history in ("Version", "Comment"):
				frappe.db.delete(
					history,
					{
						"ref_doctype" if history == "Version" else "reference_doctype": doctype,
						"docname" if history == "Version" else "reference_name": ["in", names],
					},
				)
		for name in companies:
			if frappe.db.exists("Company", name):
				drop("Company", [name])
		for email in (VIEWER, ACTOR):
			if frappe.db.exists("User", email):
				frappe.delete_doc("User", email, ignore_permissions=True, force=True)
	for year in json.loads(frappe.db.get_default(MADE_YEARS) or "[]"):
		if frappe.db.exists("Fiscal Year", year):
			frappe.delete_doc("Fiscal Year", year, ignore_permissions=True, force=True)
	frappe.db.set_default(MADE_YEARS, None)
	kept = frappe.db.get_default(KEPT_FORMATS)
	if kept is not None:
		system_settings(**json.loads(kept))
		frappe.db.set_default(KEPT_FORMATS, None)
	commit()
	frappe.clear_cache()
	sys.stdout.write(f"removed {sum(len(names) for names in gone.values())} records of {COMPANY}\n")
