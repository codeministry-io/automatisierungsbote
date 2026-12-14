"""The action of the delivery pack on a site: the file sent to its delivery target, and the refusal to take a
delivery back. It runs as the acting user of the company, in a savepoint of the engine's or of a person's
confirmation, and what it raises is recorded as the reason. Frappe and requests (a dependency of Frappe) are imported
inside the functions only.

Sending is the very last step: everything that can refuse is asked before, the target and its base URL again, because
either may have changed since the proposal. The secret of the target is read only then and never leaves the request:
neither the preview, the note, a message nor a log names it. A delivery that may have arrived is never sent again
here: a file the same rule has sent is refused, and the target recognises a repeated delivery by its
`Idempotency-Key`."""

import time
from collections.abc import Mapping
from functools import partial
from typing import Any

from automatisierungsbote.packs.delivery import sending

DECISION = "Automation Decision"
SLEEP = time.sleep
"""How the retry pauses; a test replaces it."""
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
