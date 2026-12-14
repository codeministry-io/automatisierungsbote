"""The trigger on a Bank Statement on an ERPNext site: its day, the query of its sweep and its facts. Frappe is imported
inside the functions only, and the DocType is read only here, so a site without it imports this module safely; the
engine asks for neither the sweep nor the facts of a DocType the site does not have."""

from datetime import date, datetime
from typing import Any

from automatisierungsbote.packs.accounting import statements

DOCTYPE = statements.DOCTYPE


def date_of(document: Any) -> date | datetime | str | None:
	"""The day the statement arrived: when it was created. A Bank Statement has no date field of its own."""
	return document.creation


def missed(company: str, start: Any) -> Any:
	"""The query of the Bank Statements of a company created from `start`; the engine adds the exclusion of those that
	have a decision and asks the filter again for each."""
	import frappe

	table = frappe.qb.DocType(DOCTYPE)
	return frappe.qb.from_(table).where(table.company == company).where(table.creation >= start)


def attached_file(statement: str, url: object) -> str | None:
	"""The File that holds the statement's file, attached to its field `file`; None until it is attached, which the
	transport does when it saves the statement, after its insert."""
	import frappe

	if not isinstance(url, str) or not url:
		return None
	return frappe.db.get_value(
		statements.FILE,
		{
			"file_url": url,
			"attached_to_doctype": DOCTYPE,
			"attached_to_name": statement,
			"attached_to_field": statements.FILE_FIELD,
		},
	)


def provide(document: Any) -> dict[str, object]:
	"""The facts of a Bank Statement, read from the database: its fields, the Bank of its Bank Account and its File."""
	import frappe

	values = frappe.db.get_value(DOCTYPE, document.name, list(statements.FIELDS), as_dict=True) or {}
	account = values.get("bank_account")
	bank = frappe.db.get_value("Bank Account", account, "bank") if account else None
	file = attached_file(document.name, values.get("file")) if values else None
	return statements.facts(values, bank=bank, file=file)
