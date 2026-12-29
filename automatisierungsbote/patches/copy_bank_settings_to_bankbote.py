"""Copies the bank-side values a site kept in the Bank Posting Settings (transit account, fee account, transfer
window, patterns of invoice numbers) into the empty fields of Bankbote's Reconciliation Settings of the same company,
once (`packs.accounting.settings.bankbote_copy`). The copy is saved through the Reconciliation Settings' own
validation; a value they refuse, or a transfer window outside their range, is not copied and is named in the Error
Log, so nothing is lost silently. A company without Reconciliation Settings, or a site without Bankbote, gets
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


def execute():
	if "bankbote" not in frappe.get_installed_apps():
		return
	for values in old_values():
		if not frappe.db.exists(NEW, values["name"]):
			continue
		document = frappe.get_doc(NEW, values["name"])
		changes, skipped = bankbote_copy(values, document.as_dict())
		problems = [
			f"{field}: {values[field]!r} is outside what the Reconciliation Settings hold"
			for field in skipped
		]
		if changes:
			document.update(changes)
			try:
				document.save(ignore_permissions=True)
			except frappe.ValidationError as error:
				problems.append(f"{', '.join(sorted(changes))}: {error}")
		if problems:
			frappe.log_error(title=TITLE, message=f"{values['name']}\n" + "\n".join(problems))
