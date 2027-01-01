"""Test data, an HTTP client and the guard of the site for the Frappe tests.

An invented company, users for each role of the app and of ERPNext, the acting user and its settings, and rules of
the test pack. Requests run through Frappe's WSGI application in threads with a connection of their own, so the data
they need is committed first; every name is looked up before it is made, so a second run finds it.

Every module of site tests leaves the site as it found it (`site_guard`): Frappe rolls back what a test class made
when the class ends, and a row that a step of a test commits is registered with `remove_when_done` as it is made."""

import json
import threading
from contextlib import contextmanager
from unittest import mock
from urllib.parse import quote

import frappe
from frappe.utils import get_test_client

from automatisierungsbote import site_registry
from automatisierungsbote.core.lifecycle import ENGINE, MANAGER, REVIEWER
from automatisierungsbote.tests import pack

COMPANY = "Automatisierungsbote Test GmbH"
OTHER_COMPANY = "Automatisierungsbote Zweite GmbH"
USERS = {
	"manager": ("automatisierungsbote-manager@example.com", [MANAGER]),
	"reviewer": ("automatisierungsbote-reviewer@example.com", [REVIEWER]),
	"engine": ("automatisierungsbote-engine@example.com", [ENGINE]),
	"acting": ("automatisierungsbote-acting@example.com", [ENGINE]),
	"accounts_manager": ("automatisierungsbote-accounts-manager@example.com", ["Accounts Manager"]),
	"accounts_user": ("automatisierungsbote-accounts-user@example.com", ["Accounts User"]),
	"auditor": ("automatisierungsbote-auditor@example.com", ["Auditor"]),
	"system_manager": ("automatisierungsbote-system-manager@example.com", ["System Manager"]),
	"plain": ("automatisierungsbote-plain@example.com", []),
}


def user(key: str) -> str:
	return USERS[key][0]


def make_company(name: str, abbr: str) -> str:
	"""A company without ERPNext's chart of accounts: the core needs nothing of the ledger."""
	if not frappe.db.exists("Company", name):
		company = frappe.new_doc("Company")
		company.update({"company_name": name, "abbr": abbr, "default_currency": "EUR", "country": "Germany"})
		frappe.local.flags.ignore_chart_of_accounts = True
		try:
			company.insert(ignore_permissions=True)
		finally:
			frappe.local.flags.ignore_chart_of_accounts = False
	return name


def make_user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Automatisierungsbote",
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		).insert(ignore_permissions=True)
	return email


def make_data() -> None:
	"""The companies, the users and the settings of the test company with the acting user; committed."""
	make_company(COMPANY, "ABT")
	make_company(OTHER_COMPANY, "ABZ")
	for email, roles in USERS.values():
		make_user(email, roles)
	if not frappe.db.exists("Automation Company Settings", COMPANY):
		frappe.get_doc(
			{
				"doctype": "Automation Company Settings",
				"company": COMPANY,
				"evaluation_enabled": 1,
				"evaluate_from": "2026-01-01",
				"automatic_allowed": 0,
				"acting_user": user("acting"),
			}
		).insert(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the requests of the tests run in their own connection


def rule_values(key: str, **changes) -> dict:
	"""A draft of the test pack: a ToDo for each note whose title starts with "Invoice"."""
	values = {
		"doctype": "Automation Rule",
		"rule_key": key,
		"title": "Notes about invoices",
		"company": COMPANY,
		"rule_trigger": pack.TRIGGER,
		"action": pack.ACTION,
		"parameters": '{"description": "Check the invoice", "priority": "Medium"}',
		"checks": "",
		"conditions": [
			{"condition_group": 1, "fact": pack.TITLE, "operator": "starts with", "value": "Invoice"},
			{"condition_group": 1, "fact": pack.PUBLIC, "operator": "equals", "value": "no"},
		],
	}
	return values | changes


def make_rule(key: str, *, release: bool = False, **changes):
	"""A draft rule of the test pack, made and released by the manager when asked."""
	with as_user(user("manager")):
		rule = frappe.get_doc(rule_values(key, **changes)).insert()
		if release:
			rule.submit()
	return rule


def make_flow_model(
	title: str | None = None,
	*,
	model_id: str = "custom/example-model-1",
	enabled: int = 1,
	embedding: int = 0,
	roles: tuple[str, ...] = (),
	extra_params: str | None = None,
) -> str:
	"""A Flow Model of Frappe's Flow module with an invented title, written without its controller: the controller
	looks the model up and the Assistant would be set up with it, which no test may cause."""
	title = title or f"Example Model {frappe.generate_hash(length=8)}"
	model = frappe.get_doc(
		{
			"doctype": "Flow Model",
			"title": title,
			"enabled": enabled,
			"embedding": embedding,
			"model_id": model_id,
			"extra_params": extra_params,
		}
	)
	model.name = title
	model.db_insert()
	for index, role in enumerate(roles, start=1):
		row = frappe.get_doc(
			{
				"doctype": "Has Role",
				"role": role,
				"parent": title,
				"parenttype": "Flow Model",
				"parentfield": "roles",
				"idx": index,
			}
		)
		row.name = frappe.generate_hash(length=10)
		row.db_insert()
	return title


@contextmanager
def as_user(email: str):
	before = frappe.session.user
	frappe.set_user(email)
	try:
		yield
	finally:
		frappe.set_user(before)


@contextmanager
def test_pack():
	"""The registry of the site with the test pack in place of the packs of the app."""
	with site_registry.using(pack.registry()):
		yield


def api_token(email: str) -> str:
	"""API key and secret of a user for the header Authorization, made anew for each call."""
	account = frappe.get_doc("User", email)
	account.api_key = account.api_key or frappe.generate_hash(length=15)
	secret = frappe.generate_hash(length=15)
	account.api_secret = secret
	account.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the requests of the tests run in their own connection
	return f"token {account.api_key}:{secret}"


class Response:
	def __init__(self, status: int, json: dict | None, text: str):
		self.status = status
		self.json = json or {}
		self.text = text


def _open(method: str, path: str, token: str | None, kwargs: dict, results: list, index: int):
	headers = {"Accept": "application/json", **({"Authorization": token} if token else {})}
	response = get_test_client(use_cookies=False).open(quote(path), method=method, headers=headers, **kwargs)
	results[index] = Response(
		response.status_code, response.get_json(silent=True), response.get_data(as_text=True)
	)


def request(method: str, path: str, token: str | None = None, **kwargs) -> Response:
	"""One HTTP request through Frappe's WSGI application in a thread with its own connection and transaction. The
	transaction of the test is committed before and started anew after, so each side sees what the other wrote."""
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the request runs in its own connection
	results: list = [None]
	with mock.patch("frappe.app.get_site_name", return_value=frappe.local.site):
		thread = threading.Thread(target=_open, args=(method, path, token, kwargs, results, 0))
		thread.start()
		thread.join()
	frappe.db.rollback()
	return results[0]


# The DocTypes whose rows a module of site tests leaves as it found them: those of the app and the documents, files,
# fields and records the tests make around them. A row a module leaves behind changes what the modules after it count.
WATCHED = (
	"Automation Rule",
	"Automation Rule Condition",
	"Automation Decision",
	"Automation Decision Check",
	"Automation Company Settings",
	"Bank Posting Stop Counterparty",
	"Company",
	"Note",
	"ToDo",
	"Bank Transaction",
	"Purchase Invoice",
	"Journal Entry",
	"Payment Entry",
	"File",
	"Attachment Queue",
	"Custom Field",
	"Property Setter",
	"Comment",
	"Version",
	"Error Log",
	"Deleted Document",
)
SINGLES = ("Bank Posting Settings",)


def _site_rows() -> dict[str, list]:
	rows: dict[str, list] = {doctype: frappe.get_all(doctype, pluck="name") for doctype in WATCHED}
	for doctype in SINGLES:
		rows[doctype] = [
			f"{field}={value}"
			for field, value in frappe.db.sql(
				"select field, value from `tabSingles` where doctype = %s", doctype
			)
		]
	return rows


def site_guard():
	"""`setUpModule` and `tearDownModule` of a module of site tests: the module fails when it leaves the site with
	rows of the watched DocTypes that were not there before it, or without rows that were, so that a leak is caught in
	the module that makes it and not in a later one whose counts it changes. The data every site test stands on
	(`make_data`) is made first, so that the first module on a fresh site does not count it as left behind."""
	before: dict[str, set] = {}

	def set_up() -> None:
		make_data()
		before.update({doctype: set(names) for doctype, names in _site_rows().items()})

	def tear_down() -> None:
		# What is still open counts too: the first commit of the next module would keep it.
		after = _site_rows()
		frappe.db.rollback()
		changed = {}
		for doctype, names in after.items():
			added, removed = sorted(set(names) - before[doctype]), sorted(before[doctype] - set(names))
			if added or removed:
				changed[doctype] = {"added": added, "removed": removed}
		if changed:
			raise AssertionError(f"The module leaves the site changed: {json.dumps(changed, indent=1)}")

	return set_up, tear_down


def roll_back_each_test(test) -> None:
	"""Rolls back what the test leaves in the open transaction when it ends, which Frappe does only at the end of the
	class: in a class whose tests commit, the commit of a later test would otherwise keep what the tests before it
	made. Only for a class whose own data is committed before its tests, such as `make_data`."""
	test.addCleanup(frappe.db.rollback)


@contextmanager
def other_connection():
	"""Inside, `frappe.db` is a connection of its own, as another user's request has one, and a commit commits only what
	that connection wrote. Frappe's `secondary_connection` stays switched on after its first use and rolls the
	connection of the test back, with what the class made in it."""
	own, user = frappe.local.db, frappe.session.user
	frappe.connect()
	other = frappe.local.db
	try:
		yield
	finally:
		frappe.local.db = own
		other.close()
		frappe.set_user(user)


def remove_when_done(test, doctype: str, name: str) -> str:
	"""Registers a row that a step of the test commits, such as a request or a worker in a connection of its own, which
	no rollback takes back: when the test ends, what the test left open is rolled back, the row is deleted with its
	child rows and the versions and comments about it, without the controller, which refuses to delete a decision or a
	submitted document (a company goes through its controller), and the deletion is committed. Rows go in the reverse order of their registration, so a row
	made from another goes before it. Only for a class whose own data is committed before its tests. Returns the name."""
	test.addCleanup(_remove_committed, doctype, name)
	return name


def _remove_committed(doctype: str, name: str) -> None:
	frappe.db.rollback()
	if frappe.db.exists(doctype, name):
		if doctype == "Company":
			# The controller of a company also deletes the accounts, cost centers and warehouses it made.
			frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, delete_permanently=True)
			frappe.db.delete(
				"Comment",
				{"comment_type": "Deleted", "reference_doctype": doctype, "subject": f"{doctype} {name}"},
			)
		else:
			for table in frappe.get_meta(doctype).get_table_fields():
				frappe.db.delete(table.options, {"parent": name, "parenttype": doctype})
			frappe.db.delete(doctype, {"name": name})
	frappe.db.delete("Version", {"ref_doctype": doctype, "docname": name})
	frappe.db.delete("Comment", {"reference_doctype": doctype, "reference_name": name})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the row was committed, so its removal is too
