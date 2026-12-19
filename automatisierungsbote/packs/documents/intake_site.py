"""The intake of the documents pack on an ERPNext site: the folders of the file manager, the trigger on a File that is
inserted into them, the files of a bundle and what a file that cannot be placed becomes. Frappe is imported inside the
functions only.

A File has no company and no date of its own. The company is computed (`company_of`), the day is the day the file
arrived (`date_of`), and the sweep asks `missed` for the files of a company that have no decision."""

from datetime import date, datetime
from typing import Any

from automatisierungsbote.packs.delivery import delivery_site, outgoing
from automatisierungsbote.packs.documents import intake, pages

FILE = "File"
QUEUE = intake.QUEUE
INVOICE = "Purchase Invoice"
DECISION = "Automation Decision"
COMPANY = "Company"
SETTINGS = "Automation Company Settings"
COMMENT_BY_ENGINE = "Comment"


def _companies() -> tuple[str, ...]:
	import frappe

	return tuple(frappe.get_all(COMPANY, pluck="name", order_by="name"))


def _model_companies(companies: tuple[str, ...]) -> tuple[str, ...]:
	"""The companies that allow model steps, which are the ones that evaluate documents."""
	import frappe

	allowed = set(frappe.get_all(SETTINGS, filters={"model_steps_allowed": 1}, pluck="company"))
	return tuple(company for company in companies if company in allowed)


def model_companies() -> tuple[str, ...]:
	"""The companies the pack is active for: those that allow model steps."""
	return _model_companies(_companies())


def ensure_folder(path: str) -> None:
	"""The private folder of the file manager at `path`, made when it is missing, with the folders above it."""
	import frappe

	if frappe.db.exists(FILE, path):
		return
	if intake.parent_of(path) != intake.HOME:
		ensure_folder(intake.parent_of(path))
	frappe.get_doc(
		{
			"doctype": FILE,
			"file_name": intake.name_of(path),
			"is_folder": 1,
			"is_private": 1,
			"folder": intake.parent_of(path),
		}
	).insert(ignore_permissions=True)


def ensure_folders() -> None:
	"""The folders of the intake. Both are one folder of the file manager each; their German titles come from the
	translation of their names, there is no second folder for them."""
	import frappe

	if not frappe.db.exists(FILE, intake.HOME):
		frappe.get_doc(
			{"doctype": FILE, "file_name": intake.HOME, "is_folder": 1, "is_home_folder": 1, "folder": ""}
		).insert(ignore_permissions=True)
	for path in intake.FOLDERS:
		ensure_folder(path)


def remove_folders() -> None:
	"""Takes the folders of the intake away when nothing lies in them; the documents of a person stay."""
	import frappe

	for path in reversed(intake.FOLDERS):
		if frappe.db.exists(FILE, path) and not frappe.db.exists(FILE, {"folder": path}):
			frappe.delete_doc(FILE, path, ignore_permissions=True, force=True)


def _unattached(table: Any) -> Any:
	return table.attached_to_doctype.isnull() | (table.attached_to_doctype == "")


def _first_of(folder: str) -> str | None:
	"""The name of the first file of a bundle folder, by the time it was made and then its name."""
	import frappe

	table = frappe.qb.DocType(FILE)
	found = (
		frappe.qb.from_(table)
		.select(table.name)
		.where(table.folder == folder)
		.where(table.is_folder == 0)
		.where(_unattached(table))
		.orderby(table.creation)
		.orderby(table.name)
		.limit(1)
		.run(pluck=True)
	)
	return found[0] if found else None


def _latest_of(folder: str) -> Any:
	"""When the newest file of a bundle folder was made."""
	import frappe
	from frappe.query_builder.functions import Max

	table = frappe.qb.DocType(FILE)
	found = (
		frappe.qb.from_(table)
		.select(Max(table.creation))
		.where(table.folder == folder)
		.where(table.is_folder == 0)
		.where(_unattached(table))
		.run()
	)
	return found[0][0] if found else None


def queue_entry_of(document: Any) -> str | None:
	"""The entry of Frappe's upload queue that a File is the file of, while that entry waits for a Purchase Invoice;
	None for any other File. The DocType is found by the data: a File is attached to it only where it exists."""
	import frappe

	if document.get("attached_to_doctype") != QUEUE or not document.get("attached_to_name"):
		return None
	row = frappe.db.get_value(
		QUEUE, document.attached_to_name, ["document_type", "created_document"], as_dict=True
	)
	return (
		document.attached_to_name
		if row and row.document_type == INVOICE and not row.created_document
		else None
	)


def copy_of(document: Any) -> str | None:
	"""The earlier file a file copies, or None: a file of the same content, made before it (by time, then name), that
	lies unattached in the same folder or is the subject of a decision. Sending one document twice, as a webhook that
	fires again or a person who uploads it again does, makes such a copy; one document is one case.
	A file that was placed to be sent is never the one copied, wherever a person moved it since: the same document is
	there to be sent, whichever of the two arrived first; and one that was to be booked stays so when it is moved."""
	import frappe

	digest = document.get("content_hash")
	if not digest or not document.get("creation"):
		return None
	table = frappe.qb.DocType(FILE)
	created = document.creation
	earlier = (
		frappe.qb.from_(table)
		.select(table.name, table.folder, table.attached_to_doctype)
		.where(table.content_hash == digest)
		.where(table.is_folder == 0)
		.where(table.name != document.name)
		.where((table.creation < created) | ((table.creation == created) & (table.name < document.name)))
		.orderby(table.creation)
		.orderby(table.name)
		.run(as_dict=True)
	)
	names = [row.name for row in earlier] or [""]
	known = delivery_site.first_halves(names)
	decided = set(frappe.get_all(DECISION, {"subject_type": FILE, "subject": ["in", names]}, pluck="subject"))
	booked = [
		row
		for row in earlier
		if (not known[row.name][0] if row.name in known else not outgoing.holds(row.folder))
	]
	for row in booked:
		if row.folder == document.folder and not row.attached_to_doctype:
			return row.name
	return next((row.name for row in booked if row.name in decided), None)


def applies(document: Any) -> bool:
	"""Whether a File is a case: a file in the intake that is not attached to a record and copies no earlier file
	(`copy_of`), and, in a bundle folder, the lead of its bundle, once a bundle a person made has settled; or the file
	of a waiting entry of the upload queue, which is one file and has no bundle. A file of the intake asks the database
	whether it is a copy; a file in a bundle folder or of the queue asks it more."""
	if document.get("attached_to_doctype") == QUEUE:
		return queue_entry_of(document) is not None
	if (
		not intake.is_candidate(document)
		or delivery_site.first_halves([document.name]).get(document.name, (False,))[0]
	):
		return False
	place = intake.placement(document.folder, _companies())
	if place is None or place.bundle_folder is None:
		return copy_of(document) is None
	from frappe.utils import get_datetime, now_datetime

	if not intake.is_lead(document.name, _first_of(place.bundle_folder)):
		return False
	if not intake.needs_settling(place):
		return True
	latest = _latest_of(place.bundle_folder)
	return intake.settled(get_datetime(latest) if latest else None, now_datetime())


ROUTED_FLAG = "rerouted_to"
ROUTED_FROM_FLAG = "rerouted_from"
LOOSE = intake.Placement(None, None, False)


def default_company(document: Any) -> str | None:
	"""The company ERPNext itself puts into a new document of the person who uploaded the file: their default, else the
	global default."""
	import erpnext

	return erpnext.get_default_company(document.get("owner") or None)


def start_company(document: Any, place: intake.Placement) -> intake.CompanyChoice:
	"""The company a file starts in (`intake.choose_company`), with the uploader's default company where several allow
	model steps."""
	return intake.choose_company(place, _model_companies(_companies()), default_company(document))


def company_of(document: Any) -> str | None:
	"""The company of a file in the intake, or None when it is not known. The engine evaluates the file in the company
	it starts in: that of the folder it lies in, else the one company that allows model steps, else the default company
	of the person who uploaded it. The file of an entry of the upload queue is in no folder of the intake, so it
	starts as a file that lies in the intake itself. A file the engine has routed to the company it is addressed to
	(`Trigger.reroute`) is in that company."""
	routed = document.flags.get(ROUTED_FLAG) if getattr(document, "flags", None) else None
	if routed:
		return routed
	if queue_entry_of(document):
		return start_company(document, LOOSE).company
	place = intake.placement(document.folder, _companies())
	if place is None or place.clarify:
		return None
	return start_company(document, place).company


def routed_company(facts: Any) -> str | None:
	"""The company the facts of an evaluation say the document is addressed to, when it is not the company evaluated."""
	company = facts.get("routed_company")
	return company if isinstance(company, str) and company else None


def date_of(document: Any) -> date | datetime | None:
	"""The day the file arrived."""
	return document.creation


def _like(text: str) -> str:
	return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def missed(company: str, start: Any) -> Any:
	"""The query of the files that arrived from `start` in the intake of a company: those in the folder of the company
	and, where it allows model steps, those in no folder of a company and the files of the upload queue, whichever
	company they start in. The engine adds the exclusion of the files that have a decision and asks the filter and the
	company again for each."""
	import frappe

	table = frappe.qb.DocType(FILE)
	companies = _companies()
	own = f"{intake.INTAKE}/{company}"
	scope = (table.folder == own) | table.folder.like(f"{_like(own)}/%")
	candidate = company in _model_companies(companies)
	if candidate:
		loose = (table.folder == intake.INTAKE) | (
			table.folder.like(f"{_like(intake.INTAKE)}/%")
			& (table.folder != intake.CLARIFY)
			& table.folder.not_like(f"{_like(intake.CLARIFY)}/%")
		)
		for other in companies:
			if other != company:
				folder = f"{intake.INTAKE}/{other}"
				loose = loose & (table.folder != folder) & table.folder.not_like(f"{_like(folder)}/%")
		scope = scope | loose
	chosen = _unattached(table) & scope
	if frappe.db.table_exists(QUEUE) and candidate:
		entries = frappe.qb.DocType(QUEUE)
		waiting = (
			frappe.qb.from_(entries)
			.select(entries.name)
			.where(entries.document_type == INVOICE)
			.where(entries.created_document.isnull() | (entries.created_document == ""))
		)
		chosen = chosen | ((table.attached_to_doctype == QUEUE) & table.attached_to_name.isin(waiting))
	return frappe.qb.from_(table).where(table.is_folder == 0).where(table.creation >= start).where(chosen)


def on_file_inserted(document: Any, method: str | None = None) -> None:
	"""The hook of the File's insert: a file in the intake that copies an earlier one gets a comment that names it and
	stays where it is; a file in the intake whose company is not known moves to To Clarify, with a comment that says why. Never raises into the request that inserted the file, except a deadlock."""
	import frappe

	try:
		if not intake.is_candidate(document):
			return
		companies = _companies()
		place = intake.placement(document.folder, companies)
		first = copy_of(document) if place is not None and place.bundle_folder is None else None
		if first:
			document.add_comment(COMMENT_BY_ENGINE, frappe._(intake.COPY).format(first))
			return
		choice = start_company(document, place)
		if choice.company:
			return
		document.db_set("folder", intake.CLARIFY, update_modified=False)
		document.add_comment(COMMENT_BY_ENGINE, frappe._(intake.REASONS[choice.reason]))
	except frappe.QueryDeadlockError:
		raise
	except Exception as error:
		frappe.logger("automatisierungsbote").info(
			f"automatisierungsbote event=intake_failed subject={FILE}:{document.name} error={type(error).__name__}"
		)


def release_entry_file(entry: Any, method: str | None = None) -> None:
	"""The hook of the deletion of an entry of the upload queue: its File is deleted with it, which Frappe would do after
	this hook, but a decision about the File keeps Frappe from deleting a document (`Automation Decision` links it), and
	deleting is the only way a person can dismiss an entry. The File is the person's own upload, which goes with the entry
	they delete; the decision stays as the record of what the rules did."""
	import frappe
	from frappe.utils import format_date, nowdate

	from automatisierungsbote.packs.documents import plans

	for name in frappe.get_all(
		FILE, {"attached_to_doctype": QUEUE, "attached_to_name": entry.name}, pluck="name"
	):
		for decision in frappe.get_all(
			"Automation Decision", {"subject_type": FILE, "subject": name}, pluck="name"
		):
			frappe.get_doc("Automation Decision", decision).add_comment(
				"Info",
				frappe._(plans.QUEUE_FILE_DELETED).format(format_date(nowdate()), frappe.session.user),
			)
		frappe.delete_doc(FILE, name, ignore_permissions=True, force=True)


def _say_once(entry: str, text: str) -> None:
	"""A comment on an entry of the upload queue, unless it has that comment already."""
	import frappe

	if not frappe.db.exists(
		"Comment", {"reference_doctype": QUEUE, "reference_name": entry, "content": text}
	):
		frappe.get_doc(QUEUE, entry).add_comment("Info", text)


def on_entry_saved(entry: Any, method: str | None = None) -> None:
	"""The hook of an entry of the upload queue that is saved: its file is a case for the engine like a file that arrives
	in the intake. The framework attaches the File to the entry in its own hook on the update, so this one runs on the change,
	which follows it. Never raises into the request, except a deadlock."""
	import frappe

	try:
		if entry.document_type != INVOICE or entry.created_document:
			return
		name = frappe.db.get_value(FILE, {"attached_to_doctype": QUEUE, "attached_to_name": entry.name})
		if not name:
			return
		choice = start_company(frappe.get_doc(FILE, name), LOOSE)
		if choice.reason == intake.COMPANY_UNKNOWN:
			_say_once(entry.name, frappe._(intake.QUEUE_COMPANY_UNKNOWN))
			return
		from automatisierungsbote import engine

		engine.on_document_event(frappe.get_doc(FILE, name), "after_insert")
	except frappe.QueryDeadlockError:
		raise
	except Exception as error:
		frappe.logger("automatisierungsbote").info(
			f"automatisierungsbote event=intake_failed subject={QUEUE}:{entry.name} error={type(error).__name__}"
		)


def note_on_entry(decision: Any, method: str | None = None) -> None:
	"""The hook of a new decision about the file of an entry of the upload queue: where the rules hold the document for a
	person, the entry says so and why, because the person who opens it through the framework's review gets the plain
	form. Never raises into the request, except a deadlock."""
	import json

	import frappe

	try:
		if decision.subject_type != FILE or not decision.subject:
			return
		entry = frappe.db.get_value(FILE, decision.subject, ["attached_to_doctype", "attached_to_name"])
		if not entry or entry[0] != QUEUE or not entry[1]:
			return
		facts = json.loads(decision.facts or "{}")
		if facts.get("document_route") != "hold":
			return
		from automatisierungsbote.core.display import Formatter, text
		from automatisierungsbote.packs.documents import plans, views

		shown = views.hold_reason(facts)
		reason = text(shown, Formatter(translate=frappe._)) if shown else facts.get("bundle_hold") or ""
		frappe.get_doc(QUEUE, entry[1]).add_comment("Info", frappe._(plans.QUEUE_HELD_COMMENT).format(reason))
	except frappe.QueryDeadlockError:
		raise
	except Exception as error:
		frappe.logger("automatisierungsbote").info(
			f"automatisierungsbote event=intake_failed subject={FILE}:{decision.subject} error={type(error).__name__}"
		)


def _content(name: str, size: object) -> bytes | None:
	"""The bytes of a file, or None for a file that is too large or cannot be read."""
	import frappe

	if isinstance(size, int) and size > pages.MAX_BYTES:
		return None
	try:
		content = frappe.get_doc(FILE, name).get_content()
	except Exception:
		return None
	return content.encode() if isinstance(content, str) else content


def bundle_of(document: Any) -> intake.Bundle:
	"""The bundle a file is the lead of: the files of its folder when it lies in a bundle folder, each read once, at most
	`intake.MAX_FILES` of them, with the role of each."""
	import frappe

	place = intake.placement(document.folder, _companies())
	if place is None or place.bundle_folder is None:
		rows = [(document.name, document.file_name, document.file_size)]
	else:
		table = frappe.qb.DocType(FILE)
		rows = (
			frappe.qb.from_(table)
			.select(table.name, table.file_name, table.file_size)
			.where(table.folder == place.bundle_folder)
			.where(table.is_folder == 0)
			.where(_unattached(table))
			.orderby(table.creation)
			.orderby(table.name)
			.limit(intake.MAX_FILES + 1)
			.run()
		)
	entries = [
		intake.Entry(name, file_name, _content(name, size))
		for name, file_name, size in rows[: intake.MAX_FILES]
	]
	return intake.read_bundle(entries, len(rows))


def provide(document: Any) -> dict[str, object]:
	"""The facts of a file and its bundle (`intake.FACTS`)."""
	return intake.facts(document.file_name, bundle_of(document), queue_entry_of(document))
