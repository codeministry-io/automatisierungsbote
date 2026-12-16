"""The trigger on a file in the folder of the outgoing documents, as values without Frappe.

The engine makes one decision per document, and two rules that match the same document only propose. A file that is
booked and sent is therefore put on the site twice: in the folder of the incoming documents, where the rules that book
read it, and in this one, where only rules that send do. No file is a case of both, so neither can hold the other up. A
sub-folder with the name of a company names the company; without one it is the default company of the site.

The facts name the File, its company, the day it was placed, what kind of file it is by its content, and the SHA-256 of
its content."""

from collections.abc import Mapping, Sequence

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Fact
from automatisierungsbote.packs.accounting.statements import day_of
from automatisierungsbote.packs.delivery import mailing

TRIGGER = "delivery.file_placed"
PROVIDER = "delivery.file"
FILE = "File"
HOME = "Home"
NAME = "Outgoing Documents"
FOLDER = f"{HOME}/{NAME}"
CLARIFY_NAME = "To Clarify"
CLARIFY = f"{FOLDER}/{CLARIFY_NAME}"
FOLDERS = (FOLDER, CLARIFY)
COMPANY_UNKNOWN = (
	"This file is not sent: the folder it was placed in is not named after a company, or the person who placed it has "
	"no default company. Put it into the folder of a company as a new file."
)
NOT_EVALUATED = "This file is not sent: the settings of the company {0} do not have it evaluated ({1})."
TEXTS = (NAME, CLARIFY_NAME, COMPANY_UNKNOWN, NOT_EVALUATED)
"""The English names of the folders, which the file manager translates, and what is said at a file that is no case."""
FIELDS = ("name", "file_name", "folder", "creation")
"""The fields of a File the facts are read from."""

FACTS = (
	Fact("delivery_file", FactType.TEXT, "File to deliver", document_type=FILE),
	Fact("delivery_file_name", FactType.TEXT, "File name of the file to deliver"),
	Fact("delivery_company", FactType.TEXT, "Company of the file to deliver", document_type="Company"),
	Fact("delivery_date", FactType.DATE, "Day the file to deliver was placed"),
	Fact("delivery_file_kind", FactType.CODE, "Kind of the file to deliver: pdf, tiff, image or other"),
	Fact("delivery_file_digest", FactType.CODE, "SHA-256 of the file to deliver"),
)


def holds(folder: object) -> bool:
	"""Whether a folder is the one of the outgoing documents or lies below it."""
	return isinstance(folder, str) and (folder == FOLDER or folder.startswith(f"{FOLDER}/"))


def is_loose(document: Mapping[str, object]) -> bool:
	"""Whether a File is no folder and not attached to a record."""
	return (
		not document.get("is_folder")
		and not document.get("attached_to_doctype")
		and not document.get("attached_to_name")
	)


def is_clarified(folder: object) -> bool:
	"""Whether a folder is the one of the files that could not be placed, or lies below it."""
	return isinstance(folder, str) and (folder == CLARIFY or folder.startswith(f"{CLARIFY}/"))


def applies(document: Mapping[str, object]) -> bool:
	"""Whether a File lies where the documents to send are placed: not attached to a record, in the folder of the
	outgoing documents and not among those to clarify."""
	folder = document.get("folder")
	return is_loose(document) and holds(folder) and not is_clarified(folder)


def company_in(folder: object, companies: Sequence[str]) -> str | None:
	"""The company whose sub-folder a file lies in, or None when it lies in none."""
	if not isinstance(folder, str) or not folder.startswith(f"{FOLDER}/"):
		return None
	first = folder.removeprefix(f"{FOLDER}/").split("/")[0]
	return first if first in companies else None


def _text(value: object) -> str | None:
	return value.strip() if isinstance(value, str) and value.strip() else None


def facts(values: Mapping[str, object], *, company: object, content: bytes | None) -> dict[str, object]:
	"""The facts of a File from its fields (`FIELDS`), its company and its content. What is empty or cannot be read is
	left out, so it is unknown; a file that is gone has no facts."""
	if not _text(values.get("name")):
		return {}
	found = {
		"delivery_file": _text(values.get("name")),
		"delivery_file_name": _text(values.get("file_name")),
		"delivery_company": _text(company),
		"delivery_date": day_of(values.get("creation")),
		"delivery_file_kind": mailing.kind_of(content).value if content is not None else None,
		"delivery_file_digest": mailing.source_of(content) if content is not None else None,
	}
	return {key: value for key, value in found.items() if value is not None}
