"""The intake of the documents pack as values, without Frappe: the folders files arrive in, which files are cases,
which company a file belongs to, how files that arrive together are recognised as one bundle and what each file of
a bundle is.

Files arrive in the folder "Incoming Documents" of the file manager. Below it:

- a sub-folder named like a company is the folder of that company;
- any other sub-folder, directly below the intake or below the folder of a company, is one **bundle**: the files that
  lie in it arrived together, as one upload, and are one case. A file that lies in the intake or in the folder of a
  company itself is a bundle of one;
- "To Clarify" holds what the intake could not place; nothing in it is a case.

A bundle has no record of its own: it is the folder and the files in it. The first file of the folder, by the time it
was made and then its name (the lowest name when two files have one and the same time), is the lead, and the lead is the document the evaluation is about; the other files are
read as members of its bundle (`read_bundle`)."""

import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import NamedTuple

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Fact
from automatisierungsbote.packs.documents import einvoice, pages

TRIGGER = "documents.file_received"
"""The trigger on a file that arrives in the incoming folder."""
HOME = "Home"
INTAKE_NAME = "Incoming Documents"
CLARIFY_NAME = "To Clarify"
INTAKE = f"{HOME}/{INTAKE_NAME}"
CLARIFY = f"{INTAKE}/{CLARIFY_NAME}"
FOLDERS = (INTAKE, CLARIFY)
"""The folders of the intake in the order they are made: each lies in the one before its path."""

QUEUE = "Attachment Queue"
"""The DocType of Frappe's upload queue. A file of a waiting entry of it for a Purchase Invoice is a case like a file in
the intake: it is one file, with no bundle, and its company is chosen as that of a file that lies in the intake itself."""

TITLE = "Documents"
UPLOAD = "Upload"
SETTLE_SECONDS = 180
"""How long nothing must have been added to a sub-folder a person made before its bundle is evaluated: long enough
for files filed by hand one after another, short beside the 15 minutes of the sweep that takes the bundle up."""
_UPLOAD_FOLDER = re.compile(rf"{UPLOAD} \d{{4}}-\d\d-\d\d \d\d-\d\d-\d\d [0-9a-f]{{6}}")
MAX_FILES = 50
"""How many files one upload takes, and how many files of a bundle are read."""
UPLOAD_EXTENSIONS = frozenset({"pdf", "xml", "png", "jpg", "jpeg", "webp"})
IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "webp"})

COMPANY_UNKNOWN = "company_unknown"
COMPANY_NONE = "company_none"
XML_UNREADABLE = "xml_unreadable"
BUNDLE_TOO_LARGE = "bundle_too_large"
NO_CONTENT = "no_content"

REASONS = {
	COMPANY_UNKNOWN: "The company of this file is not clear: several companies allow model steps, and the default "
	"company of the person who uploaded it is none of them. Put the file in the folder of its company.",
	COMPANY_NONE: "No company allows model steps, so no company can take this file.",
}
"""Why a file was moved to To Clarify, as the comment on the file says it."""
QUEUE_COMPANY_UNKNOWN = (
	"The company of this upload is not clear: several companies allow model steps, and the default company of the person "
	"who uploaded it is none of them. The rules do not read it; a person files it, or it is uploaded again into the "
	"folder of its company."
)
"""What the comment on an entry of the upload queue says when the rules cannot tell which company it belongs to."""
COPY = (
	"This file has the same content as the file {0}, which arrived before it. It is no case of its own: the rules read "
	"one document once."
)
"""What the comment on a file says that is a copy of an earlier one, with the name of the earlier file as {0}."""
UPLOAD_MESSAGES = {
	"no_files": "Choose at least one file.",
	"no_company": "Choose the company the documents belong to.",
	"too_many": "An upload takes at most {0} files.",
	"not_allowed": "{0}: only PDF, XML and image files (PNG, JPEG, WEBP) are taken.",
	"too_large": "{0}: the file is larger than {1} MB.",
}
"""What an upload that is refused says, with the file name as {0} and the limit in megabytes as {1}."""
TEXTS = frozenset(
	{
		INTAKE_NAME,
		CLARIFY_NAME,
		TITLE,
		QUEUE_COMPANY_UNKNOWN,
		COPY,
		*REASONS.values(),
		*UPLOAD_MESSAGES.values(),
	}
)
"""The English texts of the intake that have a German row and are not the label of a fact or a text of a script."""

# The roles of a file in a bundle.
DATA = "data"
EMBEDDED = "embedded_data"
DOCUMENT = "document"
UNREADABLE_DATA = "unreadable_data"
OTHER = "other"
READ = (DOCUMENT, EMBEDDED)
"""The roles of a file that is read as a document, a PDF or an image."""
CARRYING = (DATA, EMBEDDED)
"""The roles of a file that carries an e-invoice."""
UNREADABLE_EMBEDDED = frozenset({einvoice.NOT_XML, einvoice.DOCTYPE, einvoice.NOT_AN_EINVOICE})
"""Why the XML embedded in a PDF may be refused. Such a PDF is still the document it shows, so it is read as a
document and the reason is recorded with it; any other reason of reading a PDF is the PDF's own, and a reader of the
document says it."""
_PDF_MARK = b"%PDF-"
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"


def parent_of(path: str) -> str:
	return path.rsplit("/", 1)[0]


def name_of(path: str) -> str:
	return path.rsplit("/", 1)[-1]


def _below(folder: str | None, root: str) -> bool:
	return isinstance(folder, str) and (folder == root or folder.startswith(f"{root}/"))


class Placement(NamedTuple):
	"""Where a folder lies in the intake: the company whose folder it is in, the folder of the bundle when the files
	in it are a bundle, and whether it is To Clarify or below it."""

	company_folder: str | None
	bundle_folder: str | None
	clarify: bool


def placement(folder: str | None, companies: Sequence[str]) -> Placement | None:
	"""The placement of a folder, or None for a folder outside the intake."""
	if not isinstance(folder, str) or not _below(folder, INTAKE):
		return None
	if _below(folder, CLARIFY):
		return Placement(None, None, True)
	parts = folder.removeprefix(INTAKE).strip("/").split("/") if folder != INTAKE else []
	company = parts[0] if parts and parts[0] in companies else None
	rest = parts[1:] if company else parts
	return Placement(company, folder if rest else None, False)


def is_candidate(values: Mapping[str, object]) -> bool:
	"""Whether a File is a case at all, from its own fields: no folder, not attached to a record (a file the app
	wrote is attached to its record, or lies elsewhere), in the intake and not in To Clarify."""
	if values.get("is_folder") or values.get("attached_to_doctype") or values.get("attached_to_name"):
		return False
	folder = values.get("folder")
	return _below(folder, INTAKE) and not _below(folder, CLARIFY)


class CompanyChoice(NamedTuple):
	"""The company of a file, or no company and the reason."""

	company: str | None
	reason: str


def choose_company(
	place: Placement, model_companies: Sequence[str], default: str | None = None
) -> CompanyChoice:
	"""The company a document starts in: the company whose folder it lies in, else the one company that allows model
	steps, else, where several do, the default company of the person who uploaded it when it is one of them. The
	company the document is addressed to may still move it (`chain.stage`). Where none of this names a company, it is
	not known, which is a reason to move a file to To Clarify."""
	if place.company_folder:
		return CompanyChoice(place.company_folder, "")
	if len(model_companies) == 1:
		return CompanyChoice(model_companies[0], "")
	if default is not None and default in model_companies:
		return CompanyChoice(default, "")
	return CompanyChoice(None, COMPANY_UNKNOWN if model_companies else COMPANY_NONE)


def is_lead(name: str, first: str | None) -> bool:
	"""Whether a file leads its bundle, given the name of the first file of the bundle's folder."""
	return first is None or first == name


def upload_name(moment: datetime, token: str) -> str:
	"""The name of the folder an upload gets: the moment and a token, so that two uploads never share one."""
	return f"{UPLOAD} {moment:%Y-%m-%d %H-%M-%S} {token}"


def upload_path(company: str, name: str) -> str:
	return f"{INTAKE}/{company}/{name}"


def is_upload_folder(path: str) -> bool:
	"""Whether a folder is named as `upload_name` names the folder of a one-request upload."""
	return _UPLOAD_FOLDER.fullmatch(name_of(path)) is not None


def needs_settling(place: Placement) -> bool:
	"""Whether the bundle of a placement is one a person made: its files arrive one after another, so it is
	evaluated only once it has settled. A file in the intake or in the folder of a company, and an upload, are not."""
	return place.bundle_folder is not None and not is_upload_folder(place.bundle_folder)


def settled(latest: datetime | None, now: datetime) -> bool:
	"""Whether the newest file of a bundle was added at least `SETTLE_SECONDS` ago."""
	return latest is None or now - latest >= timedelta(seconds=SETTLE_SECONDS)


def clean_name(name: object) -> str:
	"""The last part of a file name a browser sent, without any path."""
	if not isinstance(name, str):
		return ""
	return name.replace("\\", "/").rsplit("/", 1)[-1].strip()


def _extension(name: str) -> str:
	return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def upload_allowed(name: str) -> bool:
	return _extension(name) in UPLOAD_EXTENSIONS


def classify(name: str, content: bytes | None) -> tuple[str, str]:
	"""The role of a file in its bundle and the reason where there is one: `data` is an XML e-invoice, `embedded_data`
	a PDF that carries one, `unreadable_data` an XML that cannot be read (never taken for no XML), `document` a
	PDF or an image, with the reason where the XML a PDF carries cannot be read, and `other` anything else. A file without content is judged by its name."""
	extension = _extension(name)
	if content is not None and _PDF_MARK in content[:1024]:
		result = einvoice.read(content)
		if result.data is not None:
			return EMBEDDED, ""
		return DOCUMENT, result.reason if result.reason in UNREADABLE_EMBEDDED else ""
	xml = extension == "xml" or (
		content is not None and content.removeprefix(_BYTE_ORDER_MARK).lstrip().startswith(b"<")
	)
	if xml:
		if content is None:
			return UNREADABLE_DATA, NO_CONTENT
		result = einvoice.read(content)
		return (DATA, "") if result.data is not None else (UNREADABLE_DATA, result.reason)
	if extension in IMAGE_EXTENSIONS or extension == "pdf":
		return DOCUMENT, ""
	return OTHER, ""


class Entry(NamedTuple):
	"""A file of a bundle as read from the site: the name of its File, its file name and its bytes, None where they
	were not read."""

	file: str
	name: str
	content: bytes | None


class Member(NamedTuple):
	file: str
	name: str
	role: str
	hash: str
	reason: str


class Bundle(NamedTuple):
	"""The files that arrived together with the role of each, how many files the bundle has in all, how many of them
	carry an e-invoice and why the bundle is held, if it is."""

	members: tuple[Member, ...]
	size: int
	data_files: int
	hold: str | None


def read_bundle(entries: Sequence[Entry], total: int | None = None) -> Bundle:
	"""The bundle of the files read; `total` is how many files its folder holds when that is more than were read.
	An XML that cannot be read holds the bundle with `xml_unreadable`, before any other reason."""
	members = []
	for entry in entries:
		role, reason = classify(entry.name, entry.content)
		digest = pages.file_hash(entry.content) if entry.content is not None else ""
		members.append(Member(entry.file, entry.name, role, digest, reason))
	size = max(total or 0, len(members))
	hold = None
	if any(member.role == UNREADABLE_DATA for member in members):
		hold = XML_UNREADABLE
	elif size > len(members):
		hold = BUNDLE_TOO_LARGE
	return Bundle(tuple(members), size, sum(member.role in CARRYING for member in members), hold)


FACTS = (
	Fact("intake_file_name", FactType.TEXT, "File name"),
	Fact("queue_entry", FactType.TEXT, "Entry of the upload queue"),
	Fact("bundle_size", FactType.NUMBER, "Files in the bundle"),
	Fact("bundle_data_files", FactType.NUMBER, "Files in the bundle that carry an e-invoice"),
	Fact("bundle_files", FactType.TEXT, "Files of the bundle"),
	Fact(
		"bundle_hold",
		FactType.CODE,
		"Why the bundle is held",
		choices=(
			(XML_UNREADABLE, "An XML file of the bundle cannot be read"),
			(BUNDLE_TOO_LARGE, "The bundle has more files than are read"),
		),
	),
)


def facts(file_name: str, bundle: Bundle, queue_entry: str | None = None) -> dict[str, object]:
	"""What the decision records about the file and its bundle; `bundle_files` lists each file with its role and
	the hash of its content, as JSON; `queue_entry` is the entry of the upload queue the file waits in, if it came
	that way."""
	listed = [
		{
			"file": member.file,
			"name": member.name,
			"role": member.role,
			"hash": member.hash,
			"reason": member.reason,
		}
		for member in bundle.members
	]
	return {
		"intake_file_name": file_name,
		"queue_entry": queue_entry,
		"bundle_size": bundle.size,
		"bundle_data_files": bundle.data_files,
		"bundle_files": json.dumps(listed, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
		"bundle_hold": bundle.hold,
	}
