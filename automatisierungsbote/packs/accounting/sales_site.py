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


def on_file_inserted(document: Any, method: str | None = None) -> None:
	"""The hook of the File's insert: a PDF attached to a submitted Sales Invoice has the invoice looked at again, when a
	decision about it waits. A site may make the PDF in a job that ends after the evaluation; the sweep would find it only
	with its next run. Never raises into the request that inserted the file, except a deadlock."""
	import frappe

	try:
		if document.get("attached_to_doctype") != sales.DOCTYPE or not sales.is_pdf(document):
			return
		from automatisierungsbote import engine

		engine.look_again(sales.DOCTYPE, document.attached_to_name)
	except frappe.QueryDeadlockError:
		raise
	except Exception as error:
		frappe.logger("automatisierungsbote").info(
			f"automatisierungsbote event=look_again_failed subject={sales.DOCTYPE}:{document.attached_to_name} "
			f"error={type(error).__name__}"
		)
