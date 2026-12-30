"""Copies the bank-side values a site kept in the Bank Posting Settings (transit account, fee account, transfer
window, patterns of invoice numbers) into the empty fields of Bankbote's Reconciliation Settings of the same company,
once (`packs.accounting.settings.bankbote_copy`). The copy is saved through the Reconciliation Settings' own
validation field by field; a value they refuse, or a transfer window outside their range, is not copied, and the
migrate output and the Error Log say so for each company, so nothing is lost silently. A company without Reconciliation Settings, or a site without Bankbote, gets
nothing: the pack then says that it needs Bankbote."""

import frappe

from automatisierungsbote.packs.accounting.settings import MOVED_TO_BANKBOTE, bankbote_copy

OLD = "Bank Posting Settings"
NEW = "Reconciliation Settings"
TITLE = "Automatisierungsbote: bank settings not copied to Bankbote"


def old_values() -> list[dict]:
	"""The old fields of each Bank Posting Settings still in its table, by company."""
	if not frappe.db.table_exists(OLD):
		return []
	columns = set(frappe.db.get_table_columns(OLD))
	old = [field for field in MOVED_TO_BANKBOTE if field in columns]
	if not old:
		return []
	selected = ", ".join(f"`{field}`" for field in old)
	# nosemgrep -- the columns come from MOVED_TO_BANKBOTE and the table name is a constant
	return frappe.db.sql(f"select `name`, {selected} from `tab{OLD}`", as_dict=True)  # noqa: S608


def copy_company(values: dict) -> tuple[list[str], list[str]]:
	"""Copies the old values of one company field by field, each saved through the Reconciliation Settings' own
	validation, so that a value they refuse keeps none of the others from being copied. Returns the fields copied and
	the values not copied, each with why."""
	document = frappe.get_doc(NEW, values["name"])
	changes, skipped = bankbote_copy(values, document.as_dict())
	copied: list[str] = []
	refused = [
		f"{field} {values[field]!r}: outside what the Reconciliation Settings hold" for field in skipped
	]
	for field, value in changes.items():
		document = frappe.get_doc(NEW, values["name"])
		document.set(field, value)
		try:
			document.save(ignore_permissions=True)
		except frappe.ValidationError as error:
			frappe.clear_last_message()
			refused.append(f"{field} {value!r}: {' '.join(str(error).split())}")
		else:
			copied.append(field)
	return copied, refused


def execute():
	if "bankbote" not in frappe.get_installed_apps():
		return
	for values in old_values():
		if not frappe.db.exists(NEW, values["name"]):
			continue
		copied, refused = copy_company(values)
		if not copied and not refused:
			continue
		line = f"Bank settings of {values['name']} copied to Bankbote: {', '.join(copied) or 'nothing'}"
		if refused:
			line += f"; not copied: {'; '.join(refused)}"
			frappe.log_error(title=TITLE, message=line)
		print(line)  # noqa: T201 -- the migrate output says what the one-time copy did
