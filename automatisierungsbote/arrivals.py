"""Which of the files a sender uploaded arrived on the site, and as what, for a sender that checks its own deliveries
later, such as a document archive that hands each document to the site by webhook and wants to name the ones that
never came.

The sender asks with the content hashes (MD5, the `content_hash` of a File) of what it sent and learns, for each, the
halves a file of that content arrived as: `intake`, a file that came to be booked (packs/documents), or `outgoing`, a
file that came to be sent (packs/delivery). What a file arrived as is what the bot decided about it first, read the way
`delivery_site.first_companies` reads it: the first decision that records the facts of a file to send makes it
`outgoing`, the first that records the facts of a bundle to book makes it `intake`. A file nothing was decided about yet
counts by the folder it lies in: the outgoing folder or below it is `outgoing`, any other folder `intake`. Once decided,
where the file lies now does not matter: filing it away, attaching it to a document or a person moving it does not
change what it arrived as.

Only files the calling user created count, so a hash it does not know reads the same as one of another user's file: an
empty list. The answer names nothing else, no folder, file name, title, amount or document.

An arrival stays an arrival. A file of the caller that was deleted since still counts: the documents pack replaces an
original by a copy on a purchase invoice (`packs/documents/actions_site.py`, `_copy_to`), and an undo or a discard of
that invoice removes the copy again (`undo_attachment`, `discard`), so the caller's own File may be gone while its
content stays on the site; a person may delete it too. Frappe keeps a deleted document as a Deleted Document with its
fields, so its owner, folder and hash are still known, and the decisions about it stay (a decision is kept while its
subject exists and is never deleted with it). The answer therefore depends on the Deleted Documents: one removed by
hand takes its arrival with it.

No role grants this: any user who is logged in may ask, and learns only about the files they created."""

import json
import re

import frappe
from frappe import _

from automatisierungsbote import messages
from automatisierungsbote.packs.delivery import delivery_site, outgoing

FILE = "File"
DELETED = "Deleted Document"
INTAKE, OUTGOING = "intake", "outgoing"
LIMIT = 100
"""The most hashes one request may name; a sender with more asks in several requests."""
MD5 = re.compile(r"[0-9a-f]{32}")
MESSAGES = messages.ARRIVALS


def _digests(digests: str | list) -> list[str]:
	"""The hashes of the request, from a list or a text with commas, once each, in order, in lower case."""
	listed = digests
	if isinstance(digests, str) and digests.lstrip().startswith("["):
		try:
			listed = json.loads(digests)
		except ValueError:
			frappe.throw(_(MESSAGES["malformed"]))
	if isinstance(listed, str):
		listed = listed.split(",")
	if not isinstance(listed, list | tuple) or not all(isinstance(item, str) for item in listed):
		frappe.throw(_(MESSAGES["malformed"]))
	found = list(dict.fromkeys(item.strip().lower() for item in listed if item.strip()))
	if not all(MD5.fullmatch(item) for item in found):
		frappe.throw(_(MESSAGES["malformed"]))
	if len(found) > LIMIT:
		frappe.throw(_(MESSAGES["too_many"]).format(LIMIT))
	return found


def _hash(value: object) -> str:
	return str(value or "").strip().lower()


def _own(user: str, wanted: list[str]) -> list[tuple[str, str, str]]:
	"""Name, hash and folder of each file of the user with one of the hashes, as it lies now."""
	return [
		(row.name, _hash(row.content_hash), row.folder or "")
		for row in frappe.get_all(
			FILE,
			filters={"owner": user, "is_folder": 0, "content_hash": ["in", wanted]},
			fields=["name", "content_hash", "folder"],
		)
	]


def _deleted(user: str, wanted: list[str]) -> list[tuple[str, str, str]]:
	"""Name, hash and folder of each file of the user with one of the hashes that was deleted since. Each Deleted
	Document of a File is read once for its owner and hash (a search per hash and pattern took 18 seconds for 100 hashes
	against 20,000 deleted files on a test site); the owner is compared as the record holds it, so that a user name of
	any letters matches exactly, and the record is checked once more after it is read."""
	gone = []
	for row in frappe.db.sql(
		"""select data from `tabDeleted Document`
		where deleted_doctype = %(doctype)s
			and json_value(data, '$.owner') = %(user)s
			and lower(json_value(data, '$.content_hash')) in %(wanted)s""",
		{"doctype": FILE, "user": user, "wanted": tuple(wanted)},
		as_dict=True,
	):
		try:
			data = json.loads(row.data or "{}")
		except ValueError:
			continue
		if not isinstance(data, dict) or data.get("owner") != user or data.get("is_folder"):
			continue
		digest = _hash(data.get("content_hash"))
		if digest in wanted and data.get("name"):
			gone.append((str(data["name"]), digest, str(data.get("folder") or "")))
	return gone


def _decided(names: list[str]) -> dict[str, str]:
	"""What each of the files was decided as first: `outgoing` or `intake`. A decision without the facts of a file, as
	after a provider that failed, says neither and is passed over (`delivery_site.first_companies`)."""
	found: dict[str, str] = {}
	for row in frappe.get_all(
		delivery_site.DECISION,
		filters={"subject_type": FILE, "subject": ["in", names or [""]]},
		fields=["subject", "facts"],
		order_by="generation asc, creation asc",
	):
		facts = row.facts or ""
		if delivery_site.SENT_FACT in facts:
			found.setdefault(row.subject, OUTGOING)
		elif delivery_site.BOOKED_FACT in facts:
			found.setdefault(row.subject, INTAKE)
	return found


@frappe.whitelist(methods=["GET"])
def arrived(digests: str | list) -> dict[str, list[str]]:
	"""For each hash, the halves (`intake`, `outgoing`) a file of that content that the calling user created arrived
	as, sorted; empty where there is none. At most `LIMIT` hashes."""
	user = frappe.session.user
	if not user or user == "Guest":
		raise frappe.PermissionError(_(MESSAGES["guest"]))
	wanted = _digests(digests)
	if not wanted:
		return {}
	files = _own(user, wanted) + _deleted(user, wanted)
	decided = _decided(sorted({name for name, _digest, _folder in files}))
	found: dict[str, set[str]] = {digest: set() for digest in wanted}
	for name, digest, folder in files:
		if digest in found:
			found[digest].add(decided.get(name) or (OUTGOING if outgoing.holds(folder) else INTAKE))
	return {digest: sorted(halves) for digest, halves in found.items()}
