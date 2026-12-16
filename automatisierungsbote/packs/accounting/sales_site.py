"""The facts of a submitted Sales Invoice on an ERPNext site. Frappe is imported inside the function only."""

from typing import Any

from automatisierungsbote.packs.accounting import sales


def provide(document: Any) -> dict[str, object]:
	"""The facts of a Sales Invoice, read from the database: its fields and the files attached to it."""
	import frappe

	values = frappe.db.get_value(sales.DOCTYPE, document.name, list(sales.FIELDS), as_dict=True) or {}
	files = frappe.get_all(
		sales.FILE,
		filters={"attached_to_doctype": sales.DOCTYPE, "attached_to_name": document.name, "is_folder": 0},
		fields=["name", "file_name", "file_url"],
		order_by="creation asc, name asc",
	)
	return sales.facts(values, files)
