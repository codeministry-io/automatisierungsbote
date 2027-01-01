"""The record of a document: what the consensus settled, from which readings, which fields came from the e-invoice and
what it observed, as the JSON attachment of the case, without Frappe.

`build` makes the record as plain values, `dump` writes it as canonical JSON text, and `write` hands the name and the
bytes to a function of the caller that stores them (an action attaches them as a private file to the case). A record
holds the values of the document, the same as the decision does, and nothing else of the file; a reading that was not
usable is named with the codes of its failed checks and never with its values."""

import json
import re
from collections.abc import Callable, Mapping, Sequence

from automatisierungsbote.packs.documents import intake
from automatisierungsbote.packs.documents.consensus import Consensus, Observation, RateLine, ReadingNote

FORMAT = 1
"""The version of the layout of a record; a change of a key or its meaning is a new one."""
FILE_NAME = "document-record.json"
_STORED_NAME = re.compile(r"document-record\w*\.json")


def _reading(note: ReadingNote) -> dict[str, object]:
	return {
		"label": note.label,
		"usable": note.usable,
		"failed_checks": list(note.failed),
		"lines_dropped": note.lines_dropped,
	}


def _observation(observation: Observation) -> dict[str, str]:
	return {"code": observation.code, "field": observation.field, "detail": observation.detail}


def _rate_line(line: RateLine) -> dict[str, str]:
	return {"category": line.category, "rate": line.rate, "net": line.net, "tax": line.tax}


def build(consensus: Consensus, bundle_files: Sequence[Mapping[str, object]] = ()) -> dict[str, object]:
	"""The record of a consensus. `bundle_files` is the list the intake recorded (`bundle_files` of the decision),
	passed on as it is."""
	reason = consensus.reason
	return {
		"format": FORMAT,
		"state": consensus.state.value,
		"settled": consensus.settled,
		"lines_settled": consensus.lines_settled,
		"reason": {"code": reason.code, "detail": reason.detail} if reason else None,
		"data_source": consensus.data_source,
		"einvoice_fields": list(consensus.einvoice_fields),
		"overrides": dict(consensus.overrides),
		"readings": [_reading(note) for note in consensus.readings],
		"observations": [_observation(item) for item in consensus.observations],
		"rate_lines": [_rate_line(line) for line in consensus.rate_lines],
		"further_documents": consensus.further_documents,
		"further": [dict(entry) for entry in consensus.further],
		"bundle_files": [dict(entry) for entry in bundle_files],
		"document": consensus.structure,
	}


def dump(record: Mapping[str, object]) -> str:
	"""The record as JSON text: keys sorted, no insignificant blanks, no ASCII escapes."""
	return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def load(text: str | bytes) -> dict[str, object]:
	"""The record a text holds; a text that is no record of this layout is an error."""
	record = json.loads(text)
	if not isinstance(record, dict) or record.get("format") != FORMAT:
		raise ValueError("this is no record of a document in a layout this app reads")
	return record


def is_record(file_name: object) -> bool:
	"""Whether a file is a record by its name. Frappe adds a few characters to the name of a file when another file of
	that name and another content is stored already, which holds for every record but the first."""
	return _STORED_NAME.fullmatch(str(file_name or "")) is not None


def read_file(record: Mapping[str, object]) -> str | None:
	"""The File of the bundle that was read, as the facts name it (`document_file`); None for an e-invoice alone and for
	a record that lists no files."""
	listed = record.get("bundle_files")
	return next(
		(
			str(entry["file"])
			for entry in (listed if isinstance(listed, list) else ())
			if entry.get("role") in intake.READ
		),
		None,
	)


def write(
	consensus: Consensus,
	store: Callable[[str, bytes], object],
	bundle_files: Sequence[Mapping[str, object]] = (),
) -> object:
	"""Stores the record: `store(name, content)` is the caller's, and what it returns is returned."""
	return store(FILE_NAME, dump(build(consensus, bundle_files)).encode("utf-8"))
