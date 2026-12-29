"""Copies the bank-side values a site kept in the Bank Posting Settings (transit account, fee account, transfer
window, patterns of invoice numbers) into the empty fields of Bankbote's Reconciliation Settings of the same company,
once; the fields are no longer part of the Bank Posting Settings. A company without Reconciliation Settings, or a site
without Bankbote, gets nothing: the pack then says that it needs Bankbote."""

import frappe

OLD = "Bank Posting Settings"
NEW = "Reconciliation Settings"
FIELDS = {
	"transit_account": "transit_account",
	"fee_expense_account": "fee_account",
	"transfer_window_days": "transfer_window_days",
	"sales_invoice_pattern": "sales_invoice_pattern",
	"purchase_invoice_pattern": "purchase_invoice_pattern",
}


def execute():
	if "bankbote" not in frappe.get_installed_apps() or not frappe.db.table_exists(OLD):
		return
	columns = set(frappe.db.get_table_columns(OLD))
	old = [field for field in FIELDS if field in columns]
	if not old:
		return
	columns_sql = ", ".join(f"`{field}`" for field in old)
	# nosemgrep -- the columns come from FIELDS and the table name is a constant
	rows = frappe.db.sql(f"select `name`, {columns_sql} from `tab{OLD}`", as_dict=True)  # noqa: S608
	for values in rows:
		if not frappe.db.exists(NEW, values.name):
			continue
		current = frappe.db.get_value(NEW, values.name, list(FIELDS.values()), as_dict=True)
		changes = {}
		for field in old:
			target, value = FIELDS[field], values[field]
			if target == "transfer_window_days":
				if isinstance(value, int) and 1 <= value <= 31 and current[target] in (None, 0, 5):
					changes[target] = value
			elif value and not current[target]:
				changes[target] = value
		if changes:
			frappe.db.set_value(NEW, values.name, changes, update_modified=False)
