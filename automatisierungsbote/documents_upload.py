"""The upload of documents from the list of Purchase Invoices: the files of one request are stored as one bundle in
the incoming folder of a company, all in the transaction of the request, so that the evaluation that follows the
commit sees the whole bundle."""

import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from automatisierungsbote.packs.documents import actions_site, intake, intake_site, pages, views

PURCHASE_INVOICE = "Purchase Invoice"
LIMIT_MB = pages.MAX_BYTES // (1024 * 1024)


@frappe.whitelist(methods=["GET"])
def queue_prefill(entry: str | None = None) -> dict[str, str]:
	"""What the documents rules read of the file of a waiting entry of the upload queue that the framework's review is
	opened for: the supplier they found, the number and the date of the document, from the latest decision about its
	file that the user may read. Empty where the entry is filed or unknown, where no such decision reads its file, or
	where the user may not read decisions. Needs the right to read the entry, which follows the right to read
	Purchase Invoices; the entry names no company, so the decision is read with the user's permissions."""
	if not entry or not frappe.db.exists(intake_site.QUEUE, entry):
		return {}
	frappe.has_permission(intake_site.QUEUE, "read", entry, throw=True)
	if frappe.db.get_value(intake_site.QUEUE, entry, "created_document") or not frappe.has_permission(
		"Automation Decision", "read"
	):
		return {}
	file = frappe.db.get_value(
		intake_site.FILE, {"attached_to_doctype": intake_site.QUEUE, "attached_to_name": entry}
	)
	facts = frappe.get_list(
		"Automation Decision",
		filters={"subject_type": intake_site.FILE, "subject": file},
		pluck="facts",
		order_by="generation desc, creation desc",
		limit=1,
	)
	try:
		read = json.loads((facts[0] if facts else None) or "{}")
	except ValueError:
		return {}
	found = {
		"supplier": read.get("supplier"),
		"bill_no": read.get("document_number"),
		"bill_date": read.get("document_date"),
	}
	return {key: str(value) for key, value in found.items() if value}


@frappe.whitelist(methods=["GET"])
def draft_doubts(invoice: str | None = None) -> dict[str, object]:
	"""The lines whose account is in doubt of a draft Purchase Invoice that a decision made, for the notice of its form:
	the decision, the head and the lines in the language of the user. Empty for an invoice that is submitted, that no
	decision made, or whose decision names no such line or may not be read by the user. Needs the right to read the
	invoice."""
	if not invoice or not frappe.db.exists(PURCHASE_INVOICE, invoice):
		return {}
	frappe.has_permission(PURCHASE_INVOICE, "read", invoice, throw=True)
	docstatus, decision = frappe.db.get_value(
		PURCHASE_INVOICE, invoice, ["docstatus", actions_site.DECISION_FIELD]
	)
	if docstatus != 0 or not decision:
		return {}
	lines = actions_site.doubts_text(_preview_of(decision))
	if not lines:
		return {}
	return {"decision": decision, "title": _(views.DRAFT_DOUBTS), "lines": lines}


def _preview_of(decision: str) -> dict[str, object]:
	"""The preview of a decision the user may read; empty for one the user may not read or that is gone."""
	if not frappe.db.exists(actions_site.DECISION, decision) or not frappe.has_permission(
		actions_site.DECISION, "read", decision
	):
		return {}
	try:
		found = json.loads(frappe.db.get_value(actions_site.DECISION, decision, "preview") or "{}")
	except ValueError:
		return {}
	return found if isinstance(found, dict) else {}


@frappe.whitelist(methods=["POST"])
def upload_documents(company: str | None = None) -> dict[str, object]:
	"""Stores the files of the request in a new sub-folder of the incoming folder of the company; returns its path
	and the names of the files. A file that is not taken, or too many, refuse the whole upload before anything is
	written. Needs the right to make Purchase Invoices and to read the company."""
	frappe.has_permission(PURCHASE_INVOICE, "create", throw=True)
	if not company or not frappe.db.exists(intake_site.COMPANY, company):
		frappe.throw(_(intake.UPLOAD_MESSAGES["no_company"]))
	frappe.has_permission(intake_site.COMPANY, "read", company, throw=True)
	uploaded = frappe.request.files.getlist("files") if frappe.request else []
	if not uploaded:
		frappe.throw(_(intake.UPLOAD_MESSAGES["no_files"]))
	if len(uploaded) > intake.MAX_FILES:
		frappe.throw(_(intake.UPLOAD_MESSAGES["too_many"]).format(intake.MAX_FILES))
	taken = []
	for item in uploaded:
		name = intake.clean_name(item.filename)
		if not intake.upload_allowed(name):
			frappe.throw(_(intake.UPLOAD_MESSAGES["not_allowed"]).format(name or "?"))
		content = item.stream.read(pages.MAX_BYTES + 1)
		if len(content) > pages.MAX_BYTES:
			frappe.throw(_(intake.UPLOAD_MESSAGES["too_large"]).format(name, LIMIT_MB))
		taken.append((name, content))
	intake_site.ensure_folders()
	intake_site.ensure_folder(f"{intake.INTAKE}/{company}")
	folder = intake.upload_path(company, intake.upload_name(now_datetime(), frappe.generate_hash(length=6)))
	intake_site.ensure_folder(folder)
	for name, content in taken:
		frappe.get_doc(
			{"doctype": "File", "file_name": name, "content": content, "is_private": 1, "folder": folder}
		).insert(ignore_permissions=True)
	return {"folder": folder, "files": [name for name, _content in taken]}
