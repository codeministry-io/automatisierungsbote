"""Which of the files a sender uploaded arrived on the site, for a sender that checks its own deliveries later, such as
a document archive that hands each document to the site by webhook and wants to name the ones that never came.

The sender asks with the content hashes (MD5, the `content_hash` of a File) of what it sent and learns, for each, the
folders a file of that content lay in when it arrived. Only files the calling user created count, so a hash it does not
know reads the same as one of another user's file: an empty list. The answer names nothing else, no file name, title,
amount or document.

A file still counts after it was attached to a document, and after the documents pack replaced it by a copy on a
purchase invoice (`packs/documents/actions_site.py`, `_copy_to`): the copy is a new File of the pack's user and the
original is deleted. Frappe keeps a deleted document as a Deleted Document with its fields, so the original's owner,
folder and hash are still known; it counts while a File of the same content hangs on a document. A file a person
deleted without such a copy is gone and does not count.

No role grants this: any user who is logged in may ask, and learns only about the files they created."""

import json
import re

import frappe
from frappe import _

from automatisierungsbote import messages

FILE = "File"
DELETED = "Deleted Document"
LIMIT = 100
"""The most hashes one request may name; a sender with more asks in several requests."""
MD5 = re.compile(r"[0-9a-f]{32}")
MESSAGES = messages.ARRIVALS


def _digests(digests: str | list) -> list[str]:
	"""The hashes of the request, from a list or a text with commas, once each, in order."""
	listed = frappe.parse_json(digests) if isinstance(digests, str) and digests.lstrip().startswith("[") else digests
	if isinstance(listed, str):
		listed = listed.split(",")
	if not isinstance(listed, list | tuple):
		frappe.throw(_(MESSAGES["malformed"]))
	found = list(dict.fromkeys(str(item).strip().lower() for item in listed if str(item).strip()))
	if not all(MD5.fullmatch(item) for item in found):
		frappe.throw(_(MESSAGES["malformed"]))
	if len(found) > LIMIT:
		frappe.throw(_(MESSAGES["too_many"]).format(LIMIT))
	return found


def _replaced(user: str, wanted: list[str]) -> list[tuple[str, str]]:
	"""Hash and folder of each file of the user that was deleted while a File of the same content hangs on a document."""
	rows = frappe.get_all(
		DELETED,
		filters={"deleted_doctype": FILE, "data": ["like", f"%{json.dumps(user)}%"]},
		or_filters=[["data", "like", f'%"{digest}"%'] for digest in wanted],
		fields=["data"],
	)
	gone = []
	for row in rows:
		try:
			data = json.loads(row.data or "{}")
		except ValueError:
			continue
		if (
			isinstance(data, dict)
			and data.get("owner") == user
			and data.get("content_hash") in wanted
			and not data.get("is_folder")
			and data.get("folder")
		):
			gone.append((data["content_hash"], data["folder"]))
	if not gone:
		return []
	attached = set(
		frappe.get_all(
			FILE,
			filters={
				"content_hash": ["in", sorted({digest for digest, _folder in gone})],
				"is_folder": 0,
				"attached_to_doctype": ["is", "set"],
				"attached_to_name": ["is", "set"],
			},
			pluck="content_hash",
		)
	)
	return [(digest, folder) for digest, folder in gone if digest in attached]


@frappe.whitelist(methods=["GET"])
def arrived(digests: str | list) -> dict[str, list[str]]:
	"""For each hash, the folders a file of that content arrived in that the calling user created, sorted; empty where
	there is none. At most `LIMIT` hashes."""
	user = frappe.session.user
	if not user or user == "Guest":
		raise frappe.PermissionError(_(MESSAGES["guest"]))
	wanted = _digests(digests)
	if not wanted:
		return {}
	found: dict[str, set[str]] = {digest: set() for digest in wanted}
	for row in frappe.get_all(
		FILE,
		filters={"owner": user, "is_folder": 0, "content_hash": ["in", wanted]},
		fields=["content_hash", "folder"],
	):
		if row.folder:
			found[row.content_hash].add(row.folder)
	for digest, folder in _replaced(user, wanted):
		found[digest].add(folder)
	return {digest: sorted(folders) for digest, folders in found.items()}
