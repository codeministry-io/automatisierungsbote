"""The action of the delivery pack on a site: the file sent to its delivery target, and the refusal to take a
delivery back. It runs as the acting user of the company, in a savepoint of the engine's or of a person's
confirmation, and what it raises is recorded as the reason. Frappe and requests (a dependency of Frappe) are imported
inside the functions only.

Sending is the very last step: everything that can refuse is asked before, the target and its base URL again, because
either may have changed since the proposal. The secret of the target is read only then and never leaves the request:
neither the preview, the note, a message nor a log names it. A delivery that may have arrived is never sent again
here: a file the same rule has sent is refused, and the target recognises a repeated delivery by its
`Idempotency-Key`.

A mail has no such key, so the site remembers it: before a mail is handed over, a mark is written on a connection of its
own and committed at once, because the decision is committed only after the action. The mark is a Comment whose name is
the key of the delivery (`mailing.delivery_key`); the name is the primary key of the table, so of two workers one writes
it and the other finds it. It refers to the DocType of the targets and not to one of them, since Frappe deletes the
comments of a document with it. A mark that a crash leaves behind is never sent again by itself."""

import json
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from functools import partial
from typing import Any

from automatisierungsbote.core.results import CheckResult
from automatisierungsbote.packs.delivery import archive, mailing, outgoing, sending
from automatisierungsbote.records.delivery import HTTP, MAIL

DECISION = "Automation Decision"
SLEEP = time.sleep
"""How the retry pauses; a test replaces it."""
ASK_CONNECT, ASK_READ = 5, 20
"""How long an archive is waited for, in seconds; shorter than a delivery, because an open case asks with every sweep."""
MAX_BODY = 4096
"""The most of an answer's body that is read for the note."""


class Refused(Exception):
	"""A delivery that is not done or cannot be taken back, in words a person acts on."""


def sent_before(rule_key: str, file: str) -> bool:
	"""Whether a decision of the rule that is executed and not undone has sent the file already."""
	import frappe

	return bool(
		frappe.db.exists(
			DECISION,
			{
				"rule_key": rule_key,
				"executed": 1,
				"undone_at": ["is", "not set"],
				"result_type": sending.FILE,
				"result_document": file,
			},
		)
	)


def _not_connected(error: Exception) -> bool:
	"""Whether a connection error happened before a connection was made, so that nothing was sent."""
	from urllib3.exceptions import NewConnectionError

	reason = getattr(error.args[0] if error.args else None, "reason", None)
	return isinstance(reason, NewConnectionError)


def _post(
	url: str, headers: dict[str, str], fields: list[list[str]], field: str, name: str, content: bytes
) -> sending.Answer:
	import requests

	try:
		response = requests.post(
			url,
			headers=headers,
			data=[(item[0], item[1]) for item in fields],
			files={field: (name, content)},
			allow_redirects=False,
			timeout=(sending.CONNECT_TIMEOUT, sending.READ_TIMEOUT),
			verify=True,
		)
	except (requests.exceptions.ConnectTimeout, requests.exceptions.SSLError) as error:
		raise sending.NotDelivered(type(error).__name__) from None
	except requests.exceptions.ConnectionError as error:
		if _not_connected(error):
			raise sending.NotDelivered(type(error).__name__) from None
		raise sending.SendFailed("uncertain", type(error).__name__) from None
	except requests.exceptions.RequestException as error:
		raise sending.SendFailed("uncertain", type(error).__name__) from None
	return sending.Answer(response.status_code, bytes(response.content or b"")[:MAX_BODY])


def send_file(preview: Mapping[str, Any]) -> dict[str, str]:
	"""Sends the file of the preview to its target and returns the File with a note on the answer."""
	import frappe
	from frappe.utils.password import get_decrypted_password

	plain = sending.thaw(preview)
	if plain.get("blockers") or not plain.get("file") or not plain.get("target") or not plain.get("rule_key"):
		raise Refused(frappe._(sending.INCOMPLETE))
	target = frappe.db.get_value(
		sending.TARGET, plain["target"], ["base_url", "disabled", "header_name"], as_dict=True
	)
	if not target or target.disabled:
		raise Refused(frappe._(sending.TARGET_UNUSABLE).format(plain["target"]))
	url = sending.join_url(target.base_url or "", plain.get("path") or "")
	if url is None:
		raise Refused(frappe._(sending.OUTSIDE_TARGET))
	file = frappe.get_doc(sending.FILE, plain["file"])
	if sent_before(plain["rule_key"], file.name):
		raise Refused(frappe._(sending.SENT_BEFORE).format(file.file_name or file.name))
	content = file.get_content()
	content = content.encode() if isinstance(content, str) else bytes(content)
	headers = {sending.IDEMPOTENCY_HEADER: sending.idempotency_key(plain["rule_key"], content)}
	secret = None
	if target.header_name:
		secret = get_decrypted_password(sending.TARGET, plain["target"], "secret", raise_exception=False)
		if not secret:
			raise Refused(frappe._(sending.SECRET_MISSING))
		headers[target.header_name] = secret
	post = partial(
		_post,
		url,
		headers,
		plain.get("fields") or [],
		plain.get("file_field") or sending.FILE_FIELD,
		file.file_name or file.name,
		content,
	)
	try:
		answer = sending.deliver(post, SLEEP)
	except sending.SendFailed as error:
		template, values = sending.failure(error)
		raise Refused(frappe._(template).format(*values)) from None
	template, values = sending.note(answer, secret)
	return {"doctype": sending.FILE, "name": file.name, "note": frappe._(template).format(*values)}


def undo(reference: Mapping[str, Any], reason: str) -> None:
	"""Refuses: what reached the target is taken back there, and the decision stays executed."""
	import frappe

	raise Refused(frappe._(sending.UNDO_REFUSED))


@contextmanager
def _own_connection() -> Iterator[Any]:
	"""A second connection to the database of the site, whose commit leaves the transaction of the case alone."""
	import frappe
	from frappe.database import get_db

	here = frappe.db
	other = get_db(
		socket=here.socket,
		host=here.host,
		user=here.user,
		password=here.password,
		port=here.port,
		cur_db_name=here.cur_db_name,
	)
	try:
		yield other
	finally:
		other.close()


def claim(key: str, content: str) -> tuple[dict[str, Any], Any] | None:
	"""Writes the mark of a delivery, or takes over one a person released, and commits it; returns None when it is ours
	now, or the mark that is there already with the time the mail was handed over."""
	import frappe

	now = frappe.utils.now_datetime()
	with _own_connection() as own:
		try:
			own.sql(
				"""insert into `tabComment` (name, creation, modified, modified_by, owner, docstatus, idx,
				comment_type, reference_doctype, reference_name, content)
				values (%(key)s, %(now)s, %(now)s, %(user)s, %(user)s, 0, 0, 'Info', 'DocType', %(target)s, %(content)s)""",
				{
					"key": key,
					"now": now,
					"user": frappe.session.user,
					"target": sending.TARGET,
					"content": content,
				},
			)
			own.commit()
			return None
		except Exception as error:
			if not own.is_duplicate_entry(error):
				raise
			own.rollback()
		found = marked(own, key)
		if found is None:  # released by the worker that held it, between the two statements
			return {"state": mailing.SENDING, "settled": []}, None
		mark = mailing.read_mark(found[0])
		if mark["state"] != mailing.RELEASED:
			own.rollback()
			return mark, found[1]
		write_mark(own, key, mailing.follow(found[0], content), now)
		own.commit()
		return None


def marked(own: Any, key: str) -> tuple[str, Any] | None:
	"""The mark under a key and when the mail was handed over, locked until the connection commits or rolls back."""
	found = own.sql("select content, modified from `tabComment` where name = %s for update", key)
	return (found[0][0], found[0][1]) if found else None


def write_mark(own: Any, key: str, content: str, now: Any) -> None:
	own.sql("update `tabComment` set content = %s, modified = %s where name = %s", (content, now, key))


def _remark(key: str, content: str) -> None:
	"""Says that the server took the mail; what persons settled about it before stays."""
	import frappe

	with _own_connection() as own:
		found = marked(own, key)
		write_mark(
			own, key, mailing.follow(found[0] if found else None, content), frappe.utils.now_datetime()
		)
		own.commit()


def _release(key: str) -> None:
	"""Takes a mark back for a mail that certainly did not leave: it goes, or, when a person released it before, it is
	released again and keeps who did."""
	import frappe

	with _own_connection() as own:
		found = marked(own, key)
		if found and (mark := mailing.read_mark(found[0]))["settled"]:
			write_mark(
				own, key, frappe.as_json(mark | {"state": mailing.RELEASED}), frappe.utils.now_datetime()
			)
		else:
			own.sql("delete from `tabComment` where name = %s", key)
		own.commit()


def _recipient(target: str) -> str:
	import frappe
	from frappe.utils.password import get_decrypted_password

	recipient = get_decrypted_password(sending.TARGET, target, "recipient", raise_exception=False)
	if not recipient:
		raise Refused(frappe._(mailing.RECIPIENT_MISSING))
	return recipient


def _content(file: Any) -> bytes:
	content = file.get_content()
	return content.encode() if isinstance(content, str) else bytes(content)


def key_of(preview: Mapping[str, Any]) -> str | None:
	"""The key of the delivery a preview describes, or None when it names no source, file or recipient any more."""
	import frappe

	plain = sending.thaw(preview)
	if plain.get("action") != mailing.SEND_MAIL or not plain.get("target") or not plain.get("file"):
		return None
	source = plain.get("source")
	if not source:
		if not frappe.db.exists(sending.FILE, plain["file"]):
			return None
		source = mailing.source_of(_content(frappe.get_doc(sending.FILE, plain["file"])))
	try:
		return mailing.delivery_key(_recipient(plain["target"]), source)
	except Refused:
		return None


def _outgoing(target: Mapping[str, Any]) -> Any:
	"""The email account of a target, enabled for outgoing mail."""
	import frappe

	name = target.get("email_account")
	account = (
		frappe.get_doc("Email Account", name) if name and frappe.db.exists("Email Account", name) else None
	)
	if account is None or not account.enable_outgoing:
		raise Refused(frappe._(mailing.ACCOUNT_UNUSABLE))
	return account


def send_mail(preview: Mapping[str, Any]) -> dict[str, str]:
	"""Sends the file of the preview to the recipient of its target, once, and returns the File with a note.

	The mail goes straight over the connection of the email account and not through Frappe's queue: the queue keeps the
	recipient in clear text, and it sends a mail again by itself that it lost sight of while sending."""
	import frappe

	plain = sending.thaw(preview)
	if plain.get("blockers") or not plain.get("file") or not plain.get("target") or not plain.get("rule_key"):
		raise Refused(frappe._(sending.INCOMPLETE))
	if mailing.too_early(plain.get("not_before"), frappe.utils.now_datetime().date()):
		raise Refused(frappe._(mailing.TOO_EARLY).format(plain.get("not_before")))
	target = frappe.db.get_value(
		sending.TARGET, plain["target"], ["transport", "disabled", "email_account"], as_dict=True
	)
	if not target or target.disabled or target.transport != MAIL:
		raise Refused(frappe._(mailing.TARGET_UNUSABLE).format(plain["target"]))
	recipient = _recipient(plain["target"])
	account = _outgoing(target)
	file = frappe.get_doc(sending.FILE, plain["file"])
	content = _content(file)
	source = plain.get("source") or mailing.source_of(content)
	kind = mailing.kind_of(content)
	if kind is mailing.Kind.IMAGE and plain.get("archive"):
		content = _version(plain["archive"], file.file_name or file.name)
		kind = mailing.kind_of(content)
	if not kind.sendable:
		raise Refused(frappe._(mailing.KIND_REFUSED).format(file.file_name or file.name))
	key = mailing.delivery_key(recipient, source)
	name = mailing.attachment_name(source, kind)
	message_id = f"<{key}@{account.email_id.rpartition('@')[2]}>"
	message = mailing.compose(
		sender=account.email_id,
		recipient=recipient,
		name=name,
		content=content,
		kind=kind,
		message_id=message_id,
	)
	mark_as = partial(
		mailing.mark, target=plain["target"], file=file.name, source=source, rule_key=plain["rule_key"]
	)
	try:
		session = account.get_smtp_server().session
	except Exception as error:
		raise Refused(frappe._(mailing.NOT_CONNECTED).format(mailing.error_name(error))) from None
	try:
		_hand_over(session, account.email_id, recipient, message, key, mark_as, plain.get("source") or name)
	finally:
		with suppress(Exception):
			session.quit()
	return {
		"doctype": sending.FILE,
		"name": file.name,
		"note": frappe._(mailing.NOTE).format(name, message_id),
	}


class _Unanswered(Exception):
	"""An archive that gave no answer, or one that is none, as the result of the check."""

	def __init__(self, result: CheckResult) -> None:
		super().__init__(result.reason.code)
		self.result = result


def _ask(question: Mapping[str, Any], path: str, params: Mapping[str, str] | None = None) -> bytes:
	"""What an archive answers below its base URL; raises `_Unanswered` for everything but an answer of 200."""
	import frappe
	import requests
	from frappe.utils.password import get_decrypted_password

	name = question["target"]
	target = frappe.db.get_value(
		sending.TARGET, name, ["transport", "disabled", "base_url", "header_name"], as_dict=True
	)
	url = sending.join_url(target.base_url or "", path) if target else None
	headers = {}
	if target and target.header_name:
		secret = get_decrypted_password(sending.TARGET, name, "secret", raise_exception=False)
		headers = {target.header_name: secret} if secret else None
	if not target or target.disabled or target.transport != HTTP or url is None or headers is None:
		raise _Unanswered(archive.refusal("archive_target_unusable"))
	try:
		response = requests.get(
			url,
			params=params,
			headers=headers,
			allow_redirects=False,
			timeout=(ASK_CONNECT, ASK_READ),
			verify=True,
		)
	except requests.exceptions.RequestException:
		raise _Unanswered(archive.unanswered(None)) from None
	if response.status_code != archive.ANSWERED:
		raise _Unanswered(archive.unanswered(response.status_code))
	return bytes(response.content or b"")


def _search(question: Mapping[str, Any]) -> object:
	"""The answer of an archive to the search, parsed; None when it is no JSON, which counts as unreadable."""
	body = _ask(question, question["path"], {question["field"]: question["digest"]})
	try:
		return json.loads(body)
	except ValueError:
		return None


def archived(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""The check that asks the archive of a rule whether the file is due. It reads only, at the archive, each time the
	case is evaluated, so an archive that does not answer is asked again with the next look at the open case."""
	plain = sending.thaw(preview)
	question = plain.get("archive")
	if not question:
		return archive.refusal("archive_not_used")
	if plain.get("blockers"):
		return archive.refusal("archive_incomplete")
	try:
		return archive.judge(question, _search(question))
	except _Unanswered as error:
		return error.result


def _version(question: Mapping[str, Any], shown: str) -> bytes:
	"""The PDF an archive made of a picture."""
	import frappe

	try:
		found = mailing.found_in(_search(question))
		path = archive.file_path(question, found.id)
		if path is not None:
			return _ask(question, path)
		why = "archive_file"
	except mailing.NotFound as error:
		why = error.code
	except _Unanswered as error:
		why = " ".join((error.result.reason.code, error.result.reason.detail)).strip()
	raise Refused(frappe._(archive.NO_VERSION).format(shown, why))


def _hand_over(session, sender: str, recipient: str, message, key: str, mark_as, shown: str) -> None:
	"""Marks the delivery, hands the mail over and marks it as sent. The mark goes only when the server refused."""
	import frappe

	found = claim(key, mark_as(mailing.SENDING))
	if found is not None:
		mark, at = found
		text = mailing.SENT_BEFORE if mark["state"] == mailing.SENT else mailing.UNSETTLED
		raise Refused(frappe._(text).format(shown, frappe.utils.format_datetime(at) if at else "?"))
	try:
		session.send_message(message, from_addr=sender, to_addrs=[recipient])
	except Exception as error:
		if mailing.may_have_arrived(error, handed_over=True):
			raise Refused(frappe._(mailing.UNCERTAIN).format(mailing.error_name(error))) from None
		_release(key)
		raise Refused(frappe._(mailing.REFUSED).format(mailing.error_name(error))) from None
	_remark(key, mark_as(mailing.SENT))


def undo_mail(reference: Mapping[str, Any], reason: str) -> None:
	"""Refuses: a mail cannot be taken back, and the decision stays executed."""
	import frappe

	raise Refused(frappe._(mailing.UNDO_REFUSED))


def ensure_folder() -> None:
	"""The private folder of the outgoing documents, made when it is missing: an upload into a folder that does not exist
	fails."""
	import frappe

	if not frappe.db.exists(outgoing.FILE, outgoing.FOLDER):
		frappe.get_doc(
			{
				"doctype": outgoing.FILE,
				"file_name": outgoing.NAME,
				"is_folder": 1,
				"is_private": 1,
				"folder": outgoing.HOME,
			}
		).insert(ignore_permissions=True)


def remove_folder() -> None:
	"""Takes the folder away when nothing lies in it; the documents of a person stay."""
	import frappe

	if frappe.db.exists(outgoing.FILE, outgoing.FOLDER) and not frappe.db.exists(
		outgoing.FILE, {"folder": outgoing.FOLDER}
	):
		frappe.delete_doc(outgoing.FILE, outgoing.FOLDER, ignore_permissions=True, force=True)


def _companies() -> list[str]:
	import frappe

	return frappe.get_all("Company", pluck="name", order_by="name asc")


def company_of(document: Any) -> str | None:
	"""The company of a file to deliver: that of the sub-folder it lies in, else the default company ERPNext gives the
	person who placed it."""
	import erpnext

	return outgoing.company_in(document.folder, _companies()) or erpnext.get_default_company(
		document.get("owner") or None
	)


def date_of(document: Any) -> Any:
	"""The day the file was placed."""
	return document.creation


def missed(company: str, start: Any) -> Any:
	"""The query of the files placed from `start`; the engine asks the company of each again."""
	import frappe

	table = frappe.qb.DocType(outgoing.FILE)
	below = outgoing.FOLDER.replace("_", "\\_").replace("%", "\\%")
	return (
		frappe.qb.from_(table)
		.where(table.is_folder == 0)
		.where(table.creation >= start)
		.where(table.attached_to_doctype.isnull() | (table.attached_to_doctype == ""))
		.where((table.folder == outgoing.FOLDER) | table.folder.like(f"{below}/%"))
	)


def provide_file(document: Any) -> dict[str, object]:
	"""The facts of a file to deliver, read from the database and its content."""
	import frappe

	values = frappe.db.get_value(outgoing.FILE, document.name, list(outgoing.FIELDS), as_dict=True)
	if not values:
		return {}
	file = frappe.get_doc(outgoing.FILE, document.name)
	return outgoing.facts(values, company=company_of(file), content=_content(file))
