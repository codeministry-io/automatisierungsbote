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
import smtplib
import ssl
import time
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager, suppress
from functools import partial
from typing import Any

from automatisierungsbote.core.refusal import ActionRefused, ActionUnavailable
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.delivery import archive, mailing, outgoing, sending
from automatisierungsbote.records.delivery import HTTP, MAIL

DECISION = "Automation Decision"
RULE = "Automation Rule"
SENT_FACT, BOOKED_FACT = '"delivery_file":', '"bundle_files":'
"""The fact by which a stored decision says that its file was placed to be sent, and that it arrived to be booked."""
SLEEP = time.sleep
"""How the retry pauses; a test replaces it."""
ASK_CONNECT, ASK_READ = 5, 20
"""How long an archive is waited for, in seconds; shorter than a delivery, because an open case asks with every sweep."""
MAX_BODY = 4096
"""The most of an answer's body that is read for the note."""


MAX_ANSWER, MAX_VERSION = 8 * 1024 * 1024, 25 * 1024 * 1024
"""The most an archive's answer to a search and a PDF it hands out may hold, in bytes; more is taken as no answer."""
ASK_SECONDS = 20
"""How long an answer of an archive may take in all, however slowly it arrives."""
SILENT = 2
"""After how many questions without an answer an archive is not asked again in the same job."""
MAIL_SECONDS = 30
"""How long the mail server is waited for at each step."""
CLOCK = time.monotonic


class Refused(ActionRefused):
	"""A delivery that is not done or cannot be taken back, in words a person acts on."""


class Unavailable(Refused, ActionUnavailable):
	"""A delivery that did not begin because the mail server could not be reached."""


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
	"""The key of the delivery a preview describes, or None when it names no source or its target no recipient."""
	plain = sending.thaw(preview)
	source = plain.get("source") or plain.get("digest")
	if plain.get("action") != mailing.SEND_MAIL or not plain.get("target") or not source:
		return None
	try:
		return mailing.delivery_key(_recipient(plain["target"]), source)
	except Refused:
		return None


def started(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""The check whether the first day of the rule has come, by the clock of the site."""
	import frappe

	return mailing.started(sending.thaw(preview), frappe.utils.now_datetime().date())


def _not_ready(plain: Mapping[str, Any]) -> tuple[str, tuple[str, ...]] | None:
	"""Why the site cannot send what a preview describes now, as a code of `mailing.READY_PROBLEMS` with its details, or
	None. It reads the target, its email account, the configuration of the site and the mark of the delivery."""
	import frappe

	name = plain.get("target")
	target = frappe.db.get_value(
		sending.TARGET, name, ["transport", "disabled", "email_account"], as_dict=True
	)
	if not target or target.disabled or target.transport != MAIL:
		return "target_unusable", (str(name),)
	account = target.email_account
	if not account or not frappe.db.get_value("Email Account", account, "enable_outgoing"):
		return "account_unusable", ()
	if not any(frappe.db.get_value("Email Account", account, ["use_tls", "use_ssl_for_outgoing"])):
		return "account_not_encrypted", ()
	key = key_of(plain)
	if key is None:
		return "recipient_missing", ()
	if frappe.are_emails_muted():
		return "muted", ()
	if frappe.conf.get(mailing.SITE_KEY) != frappe.local.site:
		return "site_not_named", (mailing.SITE_KEY,)
	# On a connection of its own: another worker commits its mark after the transaction of this case began.
	with _own_connection() as own:
		rows = own.sql("select content, modified from `tabComment` where name = %s", key)
		own.rollback()
	found = rows[0] if rows else None
	mark = mailing.read_mark(found[0]) if found else None
	if mark is None or mark["state"] == mailing.RELEASED:
		return None
	shown = str(plain.get("source") or str(plain.get("digest"))[: mailing.SHOWN])
	at = frappe.utils.format_datetime(found[1])
	return ("sent_before" if mark["state"] == mailing.SENT else "unsettled"), (shown, at)


def ready(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""The check whether the site could send now, so that an obstacle shows in every mode and not only when sending
	fails."""
	found = _not_ready(sending.thaw(preview))
	if found is None:
		return CheckResult(mailing.READY, True, Reason("ready"))
	code, details = found
	return CheckResult(mailing.READY, False, Reason(code, details[-1] if details else ""))


def _connect(target: str) -> tuple[Any, str]:
	"""A session with the mail server of a target and the address of its email account. Frappe's own session does not
	check the certificate of the server, so it is opened here, over SSL or STARTTLS with a certificate that is checked,
	and with the login of the account."""
	import frappe
	from frappe.email.oauth import Oauth

	account = frappe.get_doc("Email Account", frappe.db.get_value(sending.TARGET, target, "email_account"))
	server = account.get_smtp_server()
	context = ssl.create_default_context()
	if server.use_ssl:
		session = smtplib.SMTP_SSL(server.server, server.port, timeout=MAIL_SECONDS, context=context)
	else:
		session = smtplib.SMTP(server.server, server.port, timeout=MAIL_SECONDS)
	try:
		session.ehlo()
		if not server.use_ssl:
			session.starttls(context=context)
			session.ehlo()
		if server.use_oauth:
			Oauth(session, server.email_account, server.login, server.access_token).connect()
		elif server.password:
			session.login(str(server.login or ""), str(server.password))
	except BaseException:
		session.close()
		raise
	return session, account.email_id


def send_mail(preview: Mapping[str, Any]) -> dict[str, str]:
	"""Sends the file of the preview to the recipient of its target, once, and returns the File with a note.

	The mail goes straight over the connection of the email account and not through Frappe's queue: the queue keeps the
	recipient in clear text, and it sends a mail again by itself that it lost sight of while sending."""
	import frappe

	plain = sending.thaw(preview)
	if (
		plain.get("blockers")
		or not plain.get("file")
		or not plain.get("target")
		or not plain.get("rule_key")
		or not plain.get("digest")
	):
		raise Refused(frappe._(sending.INCOMPLETE))
	if mailing.too_early(plain.get("not_before"), frappe.utils.now_datetime().date()):
		raise Refused(frappe._(mailing.TOO_EARLY).format(plain.get("not_before")))
	if found := _not_ready(plain):
		raise Refused(frappe._(mailing.READY_PROBLEMS[found[0]]).format(*found[1]))
	shown, content = _unchanged(plain)
	source = plain.get("source") or plain["digest"]
	kind = mailing.kind_of(content)
	if kind is mailing.Kind.IMAGE and plain.get("archive"):
		content = _version(plain["archive"], shown)
		kind = mailing.kind_of(content)
	if not kind.sendable:
		raise Refused(frappe._(mailing.KIND_REFUSED).format(shown))
	recipient = _recipient(plain["target"])
	key = mailing.delivery_key(recipient, source)
	name = mailing.attachment_name(source, kind)
	mark_as = partial(
		mailing.mark, target=plain["target"], file=plain["file"], source=source, rule_key=plain["rule_key"]
	)
	try:
		session, sender = _connect(plain["target"])
	except Exception as error:
		raise Unavailable(frappe._(mailing.NOT_CONNECTED).format(mailing.error_name(error))) from None
	message_id = f"<{key}@{sender.rpartition('@')[2]}>"
	try:
		message = mailing.compose(
			sender=sender, recipient=recipient, name=name, content=content, kind=kind, message_id=message_id
		)
		_hand_over(session, sender, recipient, message, key, mark_as, plain.get("source") or name)
	finally:
		with suppress(Exception):
			session.quit()
	return {
		"doctype": sending.FILE,
		"name": plain["file"],
		"note": frappe._(mailing.NOTE).format(name, message_id),
	}


def _unchanged(plain: Mapping[str, Any]) -> tuple[str, bytes]:
	"""The name and the content of the file of a preview, read and locked now; refused when it is gone or holds
	something else than the proposal was made for."""
	import frappe

	row = frappe.db.get_value(
		sending.FILE, plain["file"], ["name", "file_name"], as_dict=True, for_update=True
	)
	shown = (row and row.file_name) or str(plain["file"])
	try:
		content = _content(frappe.get_doc(sending.FILE, row.name)) if row else None
	except OSError, frappe.ValidationError, frappe.DoesNotExistError:
		content = None
	if content is None or mailing.source_of(content) != plain["digest"]:
		raise Refused(frappe._(mailing.CHANGED).format(shown))
	return shown, content


class _Unanswered(Exception):
	"""An archive that gave no answer, or one that is none, as the result of the check."""

	def __init__(self, result: CheckResult) -> None:
		super().__init__(result.reason.code)
		self.result = result


def _of_job() -> dict[str, Any]:
	"""What this job learned of the archives: how often one did not answer, and the PDF files it handed out, so that the
	check and the sending that follows it ask once."""
	import frappe

	found = getattr(frappe.local, "automatisierungsbote_archives", None)
	if found is None:
		found = frappe.local.automatisierungsbote_archives = {"silent": {}, "versions": {}}
	return found


def _body(response: Any, most: int) -> bytes | None:
	"""The body of an answer, or None when it is larger than `most` or takes longer than ASK_SECONDS."""
	until = CLOCK() + ASK_SECONDS
	body = bytearray()
	for part in response.iter_content(64 * 1024):
		body += part
		if len(body) > most or CLOCK() > until:
			return None
	return bytes(body)


def _ask(
	question: Mapping[str, Any], path: str, params: Mapping[str, str] | None = None, most: int = MAX_ANSWER
) -> bytes:
	"""What an archive answers below its base URL; raises `_Unanswered` for everything but an answer of 200. An archive
	that left SILENT questions of the job without an answer is not asked again in it."""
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
	if not target or target.disabled or (target.transport or HTTP) != HTTP or url is None or headers is None:
		raise _Unanswered(archive.refusal("archive_target_unusable"))
	silent = _of_job()["silent"]
	if silent.get(name, 0) >= SILENT:
		raise _Unanswered(archive.unanswered(None))
	try:
		with requests.get(
			url,
			params=params,
			headers=headers,
			allow_redirects=False,
			timeout=(ASK_CONNECT, ASK_READ),
			verify=True,
			stream=True,
		) as response:
			status = response.status_code
			body = _body(response, most) if status == archive.ANSWERED else b""
	except requests.exceptions.RequestException:
		silent[name] = silent.get(name, 0) + 1
		raise _Unanswered(archive.unanswered(None)) from None
	if status != archive.ANSWERED:
		raise _Unanswered(archive.unanswered(status))
	if body is None:
		raise _Unanswered(archive.refusal("archive_unreadable"))
	return body


def _search(question: Mapping[str, Any]) -> object:
	"""The answer of an archive to the search, parsed; None when it is no JSON, which counts as unreadable."""
	body = _ask(question, question["path"], {question["field"]: question["digest"]})
	try:
		return json.loads(body)
	except ValueError:
		return None


def archived(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""The check that asks the archive of a rule whether the file is due and, for a picture, whether it has a PDF of it.
	It reads only, at the archive, each time the case is evaluated, so an archive that does not answer is asked again with
	the next look at the open case."""
	plain = sending.thaw(preview)
	question = plain.get("archive")
	if not question:
		return archive.refusal("archive_not_used")
	if plain.get("blockers"):
		return archive.refusal("archive_incomplete")
	try:
		answer = _search(question)
		result = archive.judge(question, answer)
		if result.passed and plain.get("kind") == mailing.Kind.IMAGE:
			_pdf(question, answer)
		return result
	except _Unanswered as error:
		return error.result


def _pdf(question: Mapping[str, Any], answer: object) -> bytes:
	"""The PDF an archive made of the picture its answer names; raises `_Unanswered` when it hands out none."""
	versions = _of_job()["versions"]
	key = (question["target"], question["digest"])
	if key not in versions:
		path = archive.file_path(question, mailing.found_in(answer, question["digest"]).id)
		content = _ask(question, path, most=MAX_VERSION) if path else b""
		kind = mailing.kind_of(content)
		if kind is not mailing.Kind.PDF:
			raise _Unanswered(archive.refusal("archive_no_pdf", kind.value))
		if not mailing.is_whole(content):
			raise _Unanswered(archive.refusal("archive_cut_short"))
		versions[key] = content
	return versions[key]


def _version(question: Mapping[str, Any], shown: str) -> bytes:
	"""The PDF an archive made of a picture, to be sent in its place."""
	import frappe

	try:
		return _pdf(question, _search(question))
	except mailing.NotFound as error:
		why = f"archive_{error.code}"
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
	"""The private folder of the outgoing documents and the one of those to clarify, made when they are missing: an
	upload into a folder that does not exist fails."""
	import frappe

	for path in outgoing.FOLDERS:
		if not frappe.db.exists(outgoing.FILE, path):
			parent, _slash, name = path.rpartition("/")
			frappe.get_doc(
				{
					"doctype": outgoing.FILE,
					"file_name": name,
					"is_folder": 1,
					"is_private": 1,
					"folder": parent,
				}
			).insert(ignore_permissions=True)


def remove_folder() -> None:
	"""Takes the folders away when nothing lies in them; the documents of a person stay."""
	import frappe

	for path in reversed(outgoing.FOLDERS):
		if frappe.db.exists(outgoing.FILE, path) and not frappe.db.exists(outgoing.FILE, {"folder": path}):
			frappe.delete_doc(outgoing.FILE, path, ignore_permissions=True, force=True)


def first_halves(names: Collection[str]) -> dict[str, tuple[bool, str | None]]:
	"""What each of the files that was decided was when it arrived, read from the first decision that says it: whether
	it was to be sent, and the company of that decision. A decision says it by the facts of the file it records (a file
	to send, a bundle to book), and where it records neither, as after a provider that failed, by the trigger of the
	rules it names: the one it rests on, or the rules that might have matched where it rests on none, so long as they
	share one trigger, the one of the outgoing folder or the one of the intake (Spec 040). A decision of rules of another
	trigger, of several triggers or of none says nothing and is passed over; a file no decision says it of is left out,
	and the folder it lies in says it. A person may move a file afterwards, also before its second look; what it was
	stays."""
	import frappe

	from automatisierungsbote.packs.documents import intake

	decision, rule = frappe.qb.DocType(DECISION), frappe.qb.DocType(RULE)
	rows = (
		frappe.qb.from_(decision)
		.left_join(rule)
		.on(rule.name == decision.rule)
		.select(
			decision.subject, decision.company, decision.facts, decision.canonical_json, rule.rule_trigger
		)
		.where(decision.subject_type == outgoing.FILE)
		.where(decision.subject.isin(list(names) or [""]))
		.orderby(decision.generation)
		.orderby(decision.creation)
		.run(as_dict=True)
	)
	named = [[] if row.rule_trigger else _named_rules(row.canonical_json) for row in rows]
	triggers = _triggers_of({name for listed in named for name in listed})
	found: dict[str, tuple[bool, str | None]] = {}
	for row, listed in zip(rows, named, strict=True):
		facts = row.facts or ""
		if SENT_FACT in facts or BOOKED_FACT in facts:
			sent = SENT_FACT in facts
		else:
			of = {row.rule_trigger} if row.rule_trigger else {triggers.get(name) for name in listed}
			if len(of) != 1 or not of <= {outgoing.TRIGGER, intake.TRIGGER}:
				continue
			sent = of == {outgoing.TRIGGER}
		found.setdefault(row.subject, (sent, row.company))
	return found


def _named_rules(stored: str | None) -> list[str]:
	"""The names of the rule versions a stored decision names (its canonical JSON), none where it cannot be read."""
	from automatisierungsbote.records.rules import rule_name

	try:
		listed = json.loads(stored or "{}").get("rules") or []
		return [rule_name(str(ref["key"]), int(ref["version"])) for ref in listed]
	except ValueError, TypeError, KeyError, AttributeError:
		return []


def _triggers_of(names: Collection[str]) -> dict[str, str]:
	"""The trigger of each of the rule versions, by the name of its document."""
	import frappe

	if not names:
		return {}
	return dict(frappe.get_all(RULE, {"name": ["in", sorted(names)]}, ["name", "rule_trigger"], as_list=True))


def first_companies(names: Collection[str]) -> dict[str, str | None]:
	"""What each of the files that was decided was when it arrived (`first_halves`): the company it was to be sent for,
	or None for a file that was to be booked; a file nothing says it of is left out."""
	return {name: company if sent else None for name, (sent, company) in first_halves(names).items()}


def applies(document: Any) -> bool:
	"""Whether a File is a case of the folder: one to be sent since it arrived, wherever it lies now, and otherwise one
	that lies there and was not to be booked before. While a file is inserted the folder alone says it, since this runs
	for every file of the site."""
	if not outgoing.is_loose(document):
		return False
	here = outgoing.applies(document)
	if getattr(document, "flags", {}).get("in_insert"):
		return here  # nothing was decided about a file that arrives now
	known = first_halves([document.name])
	return known[document.name][0] if document.name in known else here


def _companies() -> list[str]:
	import frappe

	return frappe.get_all("Company", pluck="name", order_by="name asc")


def company_of(document: Any) -> str | None:
	"""The company of a file to deliver: the one it was first decided in; else that of the sub-folder it lies in, and for
	a file in the folder itself the default company ERPNext gives the person who placed it. A sub-folder that names no
	company names none, and no other is guessed."""
	import erpnext

	known = first_companies([document.name]).get(document.name) if document.get("name") else None
	if known:
		return known
	if document.folder != outgoing.FOLDER:
		return outgoing.company_in(document.folder, _companies())
	return erpnext.get_default_company(document.get("owner") or None)


def on_file_inserted(document: Any, method: str | None = None) -> None:
	"""The hook of the File's insert: a file placed to be sent that becomes no case says so. One without a company moves
	to To Clarify with a comment; one of a company whose settings do not have it evaluated gets the comment. Never raises
	into the request that inserted the file, except a deadlock."""
	import frappe

	from automatisierungsbote.records.settings import scope_problem

	try:
		if not outgoing.applies(document):
			return
		company = company_of(document)
		if company is None:
			document.db_set("folder", outgoing.CLARIFY, update_modified=False)
			document.add_comment("Comment", frappe._(outgoing.COMPANY_UNKNOWN))
			return
		settings = frappe.db.get_value(
			"Automation Company Settings",
			company,
			["evaluation_enabled", "evaluate_from"],
			as_dict=True,
		)
		problem = scope_problem(settings, frappe.utils.getdate(document.creation))
		if problem:
			document.add_comment("Comment", frappe._(outgoing.NOT_EVALUATED).format(company, problem))
	except frappe.QueryDeadlockError:
		raise
	except Exception as error:
		frappe.logger("automatisierungsbote").info(
			f"automatisierungsbote event=outgoing_failed subject={outgoing.FILE}:{document.name} "
			f"error={type(error).__name__}"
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
	try:
		content = _content(file)
	except OSError, frappe.ValidationError, frappe.DoesNotExistError:
		content = None  # the case says that its content is not known, and is looked at again
	return outgoing.facts(values, company=company_of(file), content=content)
