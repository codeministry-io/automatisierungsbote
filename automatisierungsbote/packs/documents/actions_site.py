"""The actions of the documents pack on an ERPNext site: the draft purchase invoice with its original and its record,
a document attached to an invoice that exists, a document filed away, and the field that links an invoice to its
decision. They run as the acting user of the company, in a savepoint of the engine's, and what they raise the engine
records as a reason. Frappe is imported inside the functions only.

An action never makes or changes a supplier, never changes a purchase invoice that is booked and never makes a
rounding line: where ERPNext works out totals other than the document prints, the draft is not made and the reason
names both amounts."""

import json
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, NamedTuple

from automatisierungsbote.core.results import CaseChanged
from automatisierungsbote.packs.documents import comparison, duplicates, intake, plans, record, site_values
from automatisierungsbote.packs.documents.fixed_rules import Effect

INVOICE = "Purchase Invoice"
FILE = "File"
DECISION = "Automation Decision"
DECISION_FIELD = "automation_decision"
CUSTOM_FIELDS = {
	INVOICE: [
		{
			"fieldname": DECISION_FIELD,
			"label": "Automation Decision",
			"fieldtype": "Link",
			"options": DECISION,
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"insert_after": "remarks",
		}
	]
}
"""The decision a purchase invoice was drafted for, made on install and migrate like the field of the vouchers of the
accounting pack."""
QUEUE = intake.QUEUE
FILED = "Home/Attachments"
"""Where a document that is no invoice is filed."""
TOTAL_FIELDS = (("net", "net_total"), ("vat", "total_taxes_and_charges"), ("gross", "grand_total"))
CENT = Decimal("0.01")
SHADOW = "Shadow"


class Refused(Exception):
	"""An action that cannot be done: what it names is not there, or ERPNext works out other totals than the document
	prints."""


def make_custom_fields() -> None:
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields(CUSTOM_FIELDS, update=True)


def remove_custom_fields() -> None:
	import frappe

	for doctype in CUSTOM_FIELDS:
		name = f"{doctype}-{DECISION_FIELD}"
		if frappe.db.exists("Custom Field", name):
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)


def link_decision(document: Any, method: str | None = None) -> None:
	"""Links a purchase invoice to the decision that names it as its draft or its result, once the decision does: a
	decision in the mode Shadow names the invoice a person made and is not a decision for it, so it links nothing, and an
	invoice that names a decision already keeps it."""
	import frappe

	doctype = document.get("compared_type") or document.get("result_type")
	name = document.get("compared_document") or document.get("result_document")
	if doctype != INVOICE or not name or document.get("mode") == SHADOW:
		return
	if not frappe.get_meta(INVOICE).has_field(DECISION_FIELD) or not frappe.db.exists(INVOICE, name):
		return
	if not frappe.db.get_value(INVOICE, name, DECISION_FIELD):
		frappe.db.set_value(INVOICE, name, DECISION_FIELD, document.name, update_modified=False)


NOTES = ("note", "tax_note")
"""The notes of a preview that go into the remarks of the draft, translated."""


def _plain(value: object) -> Any:
	"""A preview as plain values: the engine hands over frozen mappings and tuples."""
	if isinstance(value, Mapping):
		return {key: _plain(item) for key, item in value.items()}
	if isinstance(value, list | tuple):
		return [_plain(item) for item in value]
	return value


def _items(preview: Mapping[str, Any]) -> list[dict[str, Any]]:
	return [
		{
			"item_name": item["item_name"],
			"description": item["description"] or item["item_name"],
			"qty": item["qty"],
			"uom": item["uom"],
			"price_list_rate": item["price_list_rate"],
			"discount_amount": item["discount_amount"],
			"rate": item["rate"],
			"expense_account": item["expense_account"],
			"item_tax_template": item.get("item_tax_template"),
		}
		for item in preview["items"]
	]


def _values(preview: Mapping[str, Any]) -> dict[str, Any]:
	from frappe import _
	from frappe.utils import flt

	values: dict[str, Any] = {
		"company": preview["company"],
		"supplier": preview["supplier"],
		"bill_no": preview["bill_no"],
		"bill_date": preview["bill_date"],
		"set_posting_time": 1,
		"posting_date": preview["posting_date"],
		"due_date": preview["due_date"],
		# The due date is the one the document gives, or the posting day where it gives none (a debit, an invoice
		# already paid): the supplier's or the company's default terms would put it 30 days later.
		"ignore_default_payment_terms_template": 1,
		"payment_terms_template": None,
		"currency": preview["currency"],
		"is_return": preview["is_return"],
		"update_stock": 0,
		"remarks": "\n".join(
			part
			for part in (preview["remarks"], *(_(preview[key]) for key in NOTES if preview.get(key)))
			if part
		),
		"items": _items(preview),
	}
	if preview.get("discount_amount"):
		values |= {"apply_discount_on": "Net Total", "discount_amount": flt(preview["discount_amount"])}
	return values


def _taxes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
	"""The tax rows of the preview as the rows of the invoice; the rate a row of a fixed amount stands for is the
	preview's, not a field of the invoice."""
	return [
		{key: value for key, value in row.items() if value is not None and key != "for_rate"} for row in rows
	]


def _money(value: object) -> str:
	return format(Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP), "f")


def _worked(document: Any, rows: list[dict[str, Any]]) -> dict[str, object]:
	"""What ERPNext worked out for an invoice it computed: the totals, the tax each rate adds (from the tax of each item
	and row ERPNext records, and for a row of a fixed amount the rate the preview made it for) and the tax of each
	account."""
	by_rate: dict[str, Decimal] = {}
	for detail in getattr(document, "_item_wise_tax_details", None) or ():
		rate = Decimal(str(detail.rate or 0))
		if detail.tax.add_deduct_tax == "Add" and detail.tax.charge_type != "Actual" and rate > 0:
			key = site_values.rate_key(rate)
			by_rate[key] = by_rate.get(key, Decimal(0)) + Decimal(str(detail.amount))
	for row, planned in zip(document.get("taxes"), rows, strict=False):
		if row.charge_type == "Actual" and row.add_deduct_tax == "Add" and planned.get("for_rate"):
			key = str(planned["for_rate"])
			by_rate[key] = by_rate.get(key, Decimal(0)) + Decimal(str(row.tax_amount))
	return {
		"net": _money(document.net_total),
		"vat": _money(document.total_taxes_and_charges),
		"gross": _money(document.grand_total),
		"by_rate": {key: _money(amount) for key, amount in by_rate.items()},
		"rows": [
			{"account": row.account_head, "add_deduct": row.add_deduct_tax, "amount": _money(row.tax_amount)}
			for row in document.get("taxes")
			if Decimal(str(row.tax_amount or 0))
		],
	}


def erpnext_values(preview: Mapping[str, Any]) -> dict[str, object]:
	"""What ERPNext works out for the invoice of a preview (`_worked`), or what ERPNext said where it could not
	(`error`): the invoice is made as the draft would be, its missing values are set and ERPNext computes its taxes and
	totals; nothing is saved."""
	import frappe

	plain = _plain(preview)
	try:
		document = frappe.get_doc(
			{
				"doctype": INVOICE,
				**_values(plain),
				"taxes_and_charges": plain["tax_template"],
				"taxes": _taxes(plain["tax_rows"]),
			}
		)
		document.flags.ignore_permissions = True
		document.set_missing_values(for_validate=True)
		document.calculate_taxes_and_totals()
	except Exception as error:
		return {"error": str(error)[:300] or type(error).__name__}
	finally:
		frappe.local.message_log = []
	return _worked(document, plain["tax_rows"])


def _require_files(preview: Mapping[str, Any]) -> None:
	"""Refuses to make anything of a document one of whose files was deleted since the decision, with a plain sentence;
	without the file the draft would lack its original."""
	import frappe

	for item in preview.get("files") or ():
		if not frappe.db.exists(FILE, item["file"]):
			raise Refused(frappe._(plans.FILE_GONE).format(item.get("name") or item["file"]))


def _entry_of(file: str) -> str | None:
	"""The entry of the upload queue a File of the bundle is the file of, None for a file of the intake."""
	import frappe

	doctype, name = frappe.db.get_value(FILE, file, ["attached_to_doctype", "attached_to_name"]) or (
		None,
		None,
	)
	return name if doctype == QUEUE and name else None


def _link_entry(entry: str, target: str) -> None:
	"""Files an entry of the upload queue against a document through the framework's own method, which gives the
	document a File record of its own for the same stored file, locks the entry and tells the open lists. The entry's
	File stays attached to the entry. An entry that a person filed meanwhile is refused."""
	import frappe

	try:
		frappe.get_doc(QUEUE, entry).link_to_document(target)
	except frappe.ValidationError as error:
		raise Refused(f"the upload was filed meanwhile: {error}") from None


def _is_queue_copy(file: str) -> bool:
	"""Whether a File that hangs on a document is the copy `link_to_document` made of the file of an entry."""
	import frappe

	url = frappe.db.get_value(FILE, file, "file_url")
	return (
		bool(url)
		and frappe.db.table_exists(QUEUE)
		and bool(frappe.db.exists(FILE, {"file_url": url, "attached_to_doctype": QUEUE}))
	)


class _Record(NamedTuple):
	"""A record attached to an invoice: its File, what it holds, and whether the app made it for this invoice."""

	file: str
	content: dict[str, Any]
	own: bool


def _records(name: str) -> list[_Record]:
	"""The records attached to an invoice, the newest first. A name proves nothing, because a person may upload a file
	of a similar one: a record also holds what a record holds, and is neither a file its bundle lists nor the copy of an
	upload, which are originals. The app made it where the user who made the draft made the file too, which is the
	acting user for both; a copy of a record a person attached is a record but not the app's. Only a record of the
	app's may be deleted, and only one of a draft."""
	import frappe

	owner = frappe.db.get_value(INVOICE, name, "owner")
	found = []
	for row in frappe.get_all(
		FILE,
		filters={"attached_to_doctype": INVOICE, "attached_to_name": name},
		fields=["name", "file_name", "owner"],
		order_by="creation desc, name",
	):
		if not record.is_record(row.file_name) or _is_queue_copy(row.name):
			continue
		try:
			content = record.load(frappe.get_doc(FILE, row.name).get_content())
		except ValueError, OSError:
			continue
		found.append(_Record(row.name, content, row.owner == owner))
	listed = [each.content.get("bundle_files") for each in found]
	originals = {
		str(entry.get("file"))
		for entries in listed
		if isinstance(entries, list)
		for entry in entries
		if isinstance(entry, dict)
	}
	return [each for each in found if each.file not in originals]


def _own_records(name: str) -> list[str]:
	"""The Files of the records the app made for a draft, the newest first; none for an invoice that is no draft, whose
	record stays for good."""
	import frappe

	if frappe.db.get_value(INVOICE, name, "docstatus") != 0:
		return []
	return [each.file for each in _records(name) if each.own]


def _add_record(text: str, target: str) -> str:
	"""Attaches the record of a document to an invoice; returns its File, whose name the site may have added to."""
	import frappe

	return (
		frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": record.FILE_NAME,
				"content": text.encode(),
				"is_private": 1,
				"attached_to_doctype": INVOICE,
				"attached_to_name": target,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _keep_record(text: str, draft: str) -> None:
	"""Leaves a draft with the record of its proposal alone: a record of the app's from an earlier proposal goes."""
	import frappe

	before = {each.file: each.content for each in _records(draft) if each.own}
	current = next((file for file, content in before.items() if content == record.load(text)), None)
	if current is None:
		current = _add_record(text, draft)
	for file in _own_records(draft):
		if file != current:
			frappe.delete_doc(FILE, file, ignore_permissions=True, force=True)


def _attach(preview: Mapping[str, Any], target: str) -> list[str]:
	"""Attaches the files of the bundle and the record of the document to a draft invoice; returns the names of the files
	of the bundle it attached, so that a discard can give them back."""
	import frappe

	names = []
	for item in preview["files"]:
		entry = _entry_of(item["file"])
		if entry:
			_link_entry(entry, target)
			continue
		frappe.db.set_value(
			FILE,
			item["file"],
			{"attached_to_doctype": INVOICE, "attached_to_name": target},
			update_modified=False,
		)
		names.append(item["file"])
	if preview.get("record"):
		_keep_record(preview["record"], target)
	return names


def _differing(preview: Mapping[str, Any], document: Any) -> str:
	"""The totals ERPNext worked out where they differ from those the document prints, naming both."""
	printed = preview["totals"]
	return "; ".join(
		f"{name} {printed[name]} printed, {format(document.get(field) or 0, '.2f')} worked out by ERPNext"
		for name, field in TOTAL_FIELDS
		if comparison.as_text(printed[name]) != ""
		and not comparison.same(printed[name], document.get(field) or 0)
	)


def _due_too_early(preview: Mapping[str, Any]) -> str:
	"""Why the due date of the preview cannot stand: where it lies before the supplier's invoice date, or before the
	posting date where the document gives none. ERPNext checks this only for a draft that takes the default payment
	terms (`validate_due_date`), which the draft of a document does not, so the bot checks it."""
	since = preview.get("bill_date") or preview.get("posting_date")
	due = preview.get("due_date")
	if due and since and str(due) < str(since):
		return f"the due date {due} lies before the date of the invoice {since}"
	return ""


def _due_differing(preview: Mapping[str, Any], document: Any) -> str:
	"""The due date ERPNext keeps where it is not the one of the preview."""
	kept = str(document.get("due_date") or "")
	if kept != str(preview.get("due_date") or ""):
		return f"due date {preview.get('due_date')} proposed, {kept} kept by ERPNext"
	return ""


def _refuse_booked(
	values: Mapping[str, Any], found: Mapping[str, Any], files: Sequence[str], own: str = ""
) -> None:
	"""Refuses a document that was booked since its decision, so that its case is evaluated again: by the same questions
	the chain asks, of the same reading and the same file, or a case the chain finds new would be refused for ever.
	`values` are the fields of the invoice, `found` the record of the document, `files` stand in for the file that was
	read where the record lists none, and `own` is the draft of the decision, which is no duplicate of itself. The
	transaction of the engine began before the model read the document and does not see what was committed since, so
	both are asked: what it holds itself and what is committed now."""
	from automatisierungsbote.packs.documents import documents_site
	from automatisierungsbote.transactions import latest

	read = record.read_file(found)
	if read or found.get("bundle_files"):
		files = [read] if read else []
	document = found.get("document") or {
		"document": {
			"number": values.get("bill_no") or "",
			"type": duplicates.CREDIT_NOTE if values.get("is_return") else duplicates.INVOICE,
		}
	}

	def look() -> None:
		import frappe

		for file in files:
			posted = documents_site.posted_with(file, values["company"])
			if posted:
				raise CaseChanged("posted_document", frappe._(plans.POSTED_MEANWHILE).format(posted))
		seen = duplicates.find_duplicate(
			document, documents_site.seen_documents(values["company"]), values.get("supplier") or "", own
		)
		if seen.effect != Effect.NONE:
			name = seen.detail.get("attach_to") or seen.detail["existing"]
			raise CaseChanged(
				seen.code.value, frappe._(plans.BOOKED_MEANWHILE).format(f"{frappe._(INVOICE)} {name}")
			)

	look()
	with latest():
		look()


def _attached(name: str) -> tuple[dict[str, Any], list[str]]:
	"""The record attached to an invoice, the newest the app made, else the newest there is, and empty where a person
	removed it; and the other files attached to it."""
	import frappe

	kept = _records(name)
	found = next((each for each in kept if each.own), kept[0] if kept else None)
	names = {each.file for each in kept}
	files = frappe.get_all(
		FILE, filters={"attached_to_doctype": INVOICE, "attached_to_name": name}, pluck="name"
	)
	return found.content if found else {}, [file for file in files if file not in names]


def prepare(preview: Mapping[str, Any], existing: Mapping[str, str] | None) -> dict[str, str]:
	"""Makes the draft purchase invoice for the preview, or brings the draft `existing` up to date, with the original
	and the record attached; the draft is not made where ERPNext works out other totals than the document prints, and
	not for a document that was booked since the decision."""
	import frappe

	plain = _plain(preview)
	if plain["blockers"]:
		raise Refused(f"the invoice cannot be made: {plain['blockers'][0]}")
	_require_files(plain)
	early = _due_too_early(plain)
	if early:
		raise Refused(early)
	_refuse_booked(
		plain,
		record.load(plain["record"]) if plain.get("record") else {},
		[item["file"] for item in plain["files"]],
		existing["name"] if existing else "",
	)
	values = _values(plain)
	taxes = _taxes(plain["tax_rows"])
	if existing:
		document = frappe.get_doc(INVOICE, existing["name"])
		# ERPNext sets the due date from the payment schedule it finds and makes a new one only where there is none:
		# a schedule kept from before would keep its due date.
		document.update(values | {"items": [], "taxes": [], "payment_schedule": []})
		for item in values["items"]:
			document.append("items", item)
		document.taxes_and_charges = plain["tax_template"]
		for row in taxes:
			document.append("taxes", row)
		document.save()
	else:
		document = frappe.get_doc(
			{"doctype": INVOICE, **values, "taxes_and_charges": plain["tax_template"], "taxes": taxes}
		).insert()
	differing = _differing(plain, document) or _due_differing(plain, document)
	if differing:
		raise Refused(differing)
	_attach(plain, document.name)
	_note_doubts(plain, document)
	return {"doctype": INVOICE, "name": document.name}


def doubts_text(preview: Mapping[str, Any]) -> list[str]:
	"""The lines of a preview whose account is in doubt, as sentences in the language of the user (`views`); empty
	where there are none."""
	from automatisierungsbote.core.display import render
	from automatisierungsbote.decisions import _formatter
	from automatisierungsbote.packs.documents import views

	sentences = views.account_doubt_sentences(preview)
	formatter = _formatter() if sentences else None
	return [render(sentence, formatter) for sentence in sentences]  # type: ignore[arg-type]


def _note_doubts(preview: Mapping[str, Any], document: Any) -> None:
	"""Tells the timeline of the draft which lines have an account in doubt, so that whoever submits it from the
	invoice sees what to check."""
	import frappe
	from frappe.utils import escape_html

	from automatisierungsbote.packs.documents import views

	lines = doubts_text(preview)
	if lines:
		document.add_comment(
			"Info", "<br>".join(escape_html(text) for text in (frappe._(views.DRAFT_DOUBTS), *lines))
		)


def submit(reference: Mapping[str, str]) -> dict[str, str]:
	"""Submits the draft as it stands, unless the document was booked since the draft was made."""
	import frappe

	document = frappe.get_doc(INVOICE, reference["name"])
	found, files = _attached(document.name)
	_refuse_booked(document.as_dict(), found, files, document.name)
	document.submit()
	return {"doctype": INVOICE, "name": reference["name"]}


def discard(reference: Mapping[str, str], reason: str) -> None:
	"""Removes a draft nobody changed, and gives the original files back to the intake. The engine discards as the
	acting user, whose roles the guide names (Accounts User), and ERPNext gives no such role the right to delete a
	purchase invoice; a draft that user made and saved last, and that is still a draft, holds nothing of anybody else,
	so it is deleted without that right. Any other draft is deleted only with the rights of the user."""
	import frappe

	records = _own_records(reference["name"])
	draft = frappe.db.get_value(
		INVOICE, reference["name"], ["docstatus", "owner", "modified_by"], as_dict=True
	)
	own = bool(draft) and draft.docstatus == 0 and draft.owner == draft.modified_by == frappe.session.user
	for name in frappe.get_all(
		FILE, filters={"attached_to_doctype": INVOICE, "attached_to_name": reference["name"]}, pluck="name"
	):
		if name in records or _is_queue_copy(name):
			frappe.delete_doc(FILE, name, ignore_permissions=True, force=True)
		else:
			frappe.db.set_value(
				FILE, name, {"attached_to_doctype": None, "attached_to_name": None}, update_modified=False
			)
	frappe.delete_doc(INVOICE, reference["name"], ignore_permissions=own)


def draft_invoice(preview: Mapping[str, Any]) -> dict[str, str]:
	"""Makes the draft and submits it; the engine never calls this, it makes and submits its drafts in two steps."""
	return submit(prepare(preview, None))


def undo_invoice(reference: Mapping[str, Any], reason: str) -> None:
	"""Takes the invoice back: a draft is discarded and a submitted invoice is cancelled, which keeps the files."""
	import frappe

	document = frappe.get_doc(INVOICE, reference["name"])
	if document.docstatus == 0:
		discard(reference, reason)
	elif document.docstatus == 1:
		document.cancel()


def _target(preview: Mapping[str, Any]) -> str:
	"""The invoice a document is attached to: the one it was seen as, or the invoice of the supplier whose number a credit
	note of the tax alone names."""
	import frappe

	if preview.get("target"):
		return preview["target"]
	found = frappe.db.get_value(
		INVOICE,
		{
			"company": preview["company"],
			"supplier": preview["supplier"],
			"bill_no": preview["refunded_invoice"],
			"docstatus": ["<", 2],
		},
		"name",
	)
	if not found:
		raise Refused("the invoice the document names is not booked for this supplier")
	return found


def _copy_to(preview: Mapping[str, Any], target: str) -> list[dict[str, Any]]:
	"""Gives the invoice a File of its own for each file of the bundle and for the record, and removes the copy that lay
	in the intake. An invoice that is booked may protect its attached files (the property Protect Attached Files of
	its DocType): a File that hangs on it can no longer be moved, changed or deleted, but a new File may be added, as
	ERPNext's own attach does. So the file is never moved to the invoice: it is made again there, with the same content
	(the file on disk is shared, so it stays when the copy in the intake is deleted), and the copy in the intake, which
	hangs on no document, is deleted. Returns what an undo needs: for each file the name of the new File and the
	name, folder and privacy of the one that was removed."""
	import frappe

	made = []
	for item in preview["files"]:
		entry = _entry_of(item["file"])
		if entry:
			_link_entry(entry, target)
			copy = frappe.db.get_value(
				FILE,
				{
					"attached_to_doctype": INVOICE,
					"attached_to_name": target,
					"file_url": frappe.db.get_value(FILE, item["file"], "file_url"),
				},
				"name",
				order_by="creation desc",
			)
			made.append({"new": copy, "entry": entry})
			continue
		original = frappe.get_doc(FILE, item["file"])
		new = frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": original.file_name,
				"file_url": original.file_url,
				"is_private": original.is_private,
				"attached_to_doctype": INVOICE,
				"attached_to_name": target,
			}
		).insert(ignore_permissions=True)
		made.append(
			{
				"new": new.name,
				"file_name": original.file_name,
				"folder": original.folder,
				"is_private": original.is_private,
			}
		)
		frappe.delete_doc(FILE, original.name, ignore_permissions=True, force=True)
	if preview.get("record") and not _records(target):
		made.append(
			{
				"new": _add_record(preview["record"], target),
				"file_name": record.FILE_NAME,
				"folder": None,
				"is_private": 1,
			}
		)
	return made


def attach_to_invoice(preview: Mapping[str, Any]) -> dict[str, str]:
	"""Attaches the document to the invoice that exists, and, for a credit note of the tax alone, leaves a comment that
	proposes its tax case. The invoice itself is never changed; the files are added to it (`_copy_to`)."""
	import frappe

	plain = _plain(preview)
	_require_files(plain)
	target = _target(plain)
	made = _copy_to(plain, target)
	if plain["kind"] == plans.TAX_CHANGE:
		frappe.get_doc(INVOICE, target).add_comment("Info", frappe._(plans.PROPOSAL_COMMENT))
	return {"doctype": INVOICE, "name": target, "files": json.dumps(made)}


def undo_attachment(reference: Mapping[str, Any], reason: str) -> None:
	"""Takes the files off the invoice and gives the originals back to the intake. An invoice that is booked and
	protects its attached files refuses to lose them: the undo then fails, naming that, and changes nothing."""
	import frappe

	for item in json.loads(str(reference.get("files") or "[]")):
		if not frappe.db.exists(FILE, item["new"]):
			continue
		new = frappe.get_doc(FILE, item["new"])
		if item.get("entry"):
			try:
				frappe.delete_doc(FILE, new.name, ignore_permissions=True, force=True)
			except frappe.ValidationError:
				raise Refused(
					"the invoice protects its attached files, so the document stays attached"
				) from None
			frappe.db.set_value(QUEUE, item["entry"], "created_document", None)
			continue
		back = None
		if item["folder"]:
			back = frappe.get_doc(
				{
					"doctype": FILE,
					"file_name": item["file_name"],
					"file_url": new.file_url,
					"is_private": item["is_private"],
					"folder": item["folder"],
				}
			).insert(ignore_permissions=True)
		try:
			frappe.delete_doc(FILE, new.name, ignore_permissions=True, force=True)
		except frappe.ValidationError:
			if back is not None:
				frappe.delete_doc(FILE, back.name, ignore_permissions=True, force=True)
			raise Refused("the invoice protects its attached files, so the document stays attached") from None


def file_away(preview: Mapping[str, Any]) -> dict[str, str]:
	"""Moves the files of the document out of the intake with a comment that says why: the type of a document that is
	no invoice, or the posted document a file of the same content is attached to; nothing is booked."""
	import frappe

	plain = _plain(preview)
	_require_files(plain)
	folders = {}
	for item in plain["files"]:
		document = frappe.get_doc(FILE, item["file"])
		kind = plain["document_type"].replace("_", " ")
		posted = plain.get("posted_document")
		entry = _entry_of(document.name)
		if entry:
			text = (
				frappe._(plans.POSTED_FILED_COMMENT).format(posted)
				if posted
				else frappe._(plans.QUEUE_FILED_COMMENT).format(kind)
			)
			frappe.get_doc(QUEUE, entry).add_comment("Info", text)
			continue
		comment = (
			frappe._(plans.POSTED_FILED_COMMENT).format(posted)
			if posted
			else frappe._(plans.FILED_COMMENT).format(kind)
		)
		folders[document.name] = document.folder
		document.db_set("folder", FILED, update_modified=False)
		document.add_comment("Info", comment)
	return {"doctype": FILE, "name": plain["files"][0]["file"], "folders": json.dumps(folders)}


def undo_filing(reference: Mapping[str, Any], reason: str) -> None:
	"""Moves the files back where they were."""
	import frappe

	for name, folder in json.loads(str(reference.get("folders") or "{}")).items():
		frappe.db.set_value(FILE, name, "folder", folder or intake.INTAKE, update_modified=False)


def file_values(document: Any) -> tuple[tuple[str, str] | None, str | None]:
	"""Where a File is attached and which folder it lies in. The file of an entry of the upload queue is in the intake
	while the entry waits, and is attached to the document the entry was filed against once a person or the pack filed
	it."""
	import frappe

	if document.attached_to_doctype == QUEUE and document.attached_to_name:
		row = frappe.db.get_value(
			QUEUE, document.attached_to_name, ["document_type", "created_document"], as_dict=True
		)
		if row and row.created_document:
			return (row.document_type, row.created_document), intake.INTAKE
		return None, intake.INTAKE
	attached = (
		(document.attached_to_doctype, document.attached_to_name)
		if document.attached_to_doctype and document.attached_to_name
		else None
	)
	return attached, document.folder


def invoice_values(name: str) -> dict[str, Any]:
	"""The fields of a purchase invoice as the comparison reads them: its header, its items and its tax rows."""
	import frappe

	document = frappe.get_doc(INVOICE, name)
	return comparison.values_of(
		{
			field: (str(value) if hasattr(value, "isoformat") else value)
			for field, value in document.as_dict().items()
		},
		[
			{
				"item_name": item.item_name,
				"qty": item.qty,
				"uom": item.uom,
				"price_list_rate": item.price_list_rate,
				"discount_amount": item.discount_amount,
				"rate": item.rate,
				"expense_account": item.expense_account,
				"item_tax_template": item.item_tax_template,
				"amount": item.amount,
			}
			for item in document.get("items")
		],
		[
			{
				"account_head": row.account_head,
				"add_deduct_tax": row.add_deduct_tax,
				"tax_amount": row.tax_amount,
				"rate": row.rate,
			}
			for row in document.get("taxes")
		],
	)


def _note_deleted(copy: str, draft: str) -> None:
	"""Tells the entry of the upload queue whose file a draft held that the draft was deleted and the upload waits."""
	import frappe

	url = frappe.db.get_value(FILE, copy, "file_url")
	for entry in frappe.get_all(
		FILE, filters={"file_url": url, "attached_to_doctype": QUEUE}, pluck="attached_to_name"
	):
		frappe.get_doc(QUEUE, entry).add_comment("Info", frappe._(plans.QUEUE_DELETED_COMMENT).format(draft))


def release_files(document: Any, method: str | None = None) -> None:
	"""Gives the original files of a draft back before it is deleted. Deleting a document deletes the files attached to it,
	and the draft a decision made holds the original documents of the bundle: a person who rejects the draft by deleting it
	must not lose them. They become files of the intake again, which no decision is waiting for any more; the record of the
	document goes with the draft. The copy of the file of an upload queue entry is not given back: it goes with the draft,
	and the entry, whose own File stays, is returned to the queue by the framework's hook on the same deletion. A draft
	that no decision made, and an invoice that is not a draft, are left alone."""
	import frappe

	if document.docstatus != 0 or not document.get(DECISION_FIELD):
		return
	records = _own_records(document.name)
	for name in frappe.get_all(
		FILE, filters={"attached_to_doctype": INVOICE, "attached_to_name": document.name}, pluck="name"
	):
		if name in records:
			continue
		if _is_queue_copy(name):
			_note_deleted(name, document.name)
			continue
		frappe.db.set_value(
			FILE, name, {"attached_to_doctype": None, "attached_to_name": None}, update_modified=False
		)


def compare(document: Any, preview: Mapping[str, Any]) -> Any:
	"""What a person did with the file of a document, compared with the proposal; the document is the File."""
	import frappe

	attached, folder = file_values(document)
	values = (
		invoice_values(attached[1])
		if attached and attached[0] == INVOICE and frappe.db.exists(INVOICE, attached[1])
		else None
	)
	return comparison.compare_file(preview, document.name, attached, folder, values)


def compare_draft(document: Any, preview: Mapping[str, Any]) -> Any:
	"""The comparison of a draft invoice a person submitted with the proposal; the document is the purchase invoice."""
	return comparison.compare_invoice(preview, document.name, invoice_values(document.name))
