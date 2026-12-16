"""What an archive says about a file before it is delivered, without Frappe: the parameters of a rule that name the
archive, the question they make, and what an answer means.

A file may come to the site long after the archive took it in, such as when a site is filled again, so the day it arrived
here says nothing: the archive is asked for the document with the SHA-256 of the file and when it took that in. Older
documents than the rule names are not due, unless the rule takes them in by their SHA-256; those it leaves out never are.

An archive that does not answer passes by itself: the case stays an open proposal, and the sweep asks again. A document
the archive does not know, or an archive that refuses, does not, and has a reason of its own."""

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.delivery import sending

CHECK = "delivery.archived"
CHECK_TITLE = "The archive holds the file, and it is due"
FIELD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")
PLACE = "{id}"
ANSWERED = 200
PASSING = frozenset({408, 425, 429})
"""The answers below 500 by which an archive says to ask again later."""

PARAMETERS = (
	Parameter(
		"archive",
		ParameterType.LINK,
		"Archive",
		"The archive that is asked whether the file is due: a target of the transport HTTP with its header and secret; "
		"nothing is asked without one.",
		document_type=sending.TARGET,
		rule_only=True,
	),
	Parameter(
		"archive_path",
		ParameterType.TEXT,
		"Path of the search",
		"Where the archive searches, below its base URL, such as api/documents/.",
		rule_only=True,
	),
	Parameter(
		"archive_field",
		ParameterType.TEXT,
		"Field of the search",
		"The name under which the SHA-256 of the file is asked for.",
		rule_only=True,
	),
	Parameter(
		"archive_file",
		ParameterType.TEXT,
		"Path of the file",
		"Where the archive hands out its PDF of a picture, with {id} for the document, such as api/documents/{id}/download/.",
		rule_only=True,
	),
	Parameter(
		"archive_since",
		ParameterType.TEXT,
		"Taken in since",
		"The moment from which on what the archive took in is sent, with its time zone, such as 2030-01-01T08:00:00+01:00.",
		rule_only=True,
	),
	Parameter(
		"archive_left_out",
		ParameterType.LINES,
		"Never sent",
		"The SHA-256 of each file that is never sent, one per line.",
		rule_only=True,
	),
	Parameter(
		"archive_taken_in",
		ParameterType.LINES,
		"Sent although older",
		"The SHA-256 of each file that is sent although the archive took it in before, one per line.",
		rule_only=True,
	),
)

FINAL = ("archive_not_due", "archive_left_out")
"""The reasons after which nothing changes by itself: a person who wants such a file sent names it in the rule and has the
case evaluated again."""

PROBLEMS = {
	"archive_path_invalid": "The path of the search {detail} does not stay below the base URL of the archive.",
	"archive_field_invalid": "{detail} is no name of a field of the search.",
	"archive_file_invalid": "The path of the file {detail} does not stay below the base URL of the archive or lacks the document.",
	"archive_since_invalid": "The rule names no moment with a time zone since which the archive took in what is sent: {detail}",
	"archive_list_invalid": "The list {detail} holds a line that is no SHA-256.",
}
SENTENCES = {
	"archive_not_used": "The rule asks no archive.",
	"archive_due": "The archive took the file in since the moment the rule names, or the rule takes it in.",
	"archive_not_due": "The archive took the file in on {detail}, before the moment the rule names.",
	"archive_left_out": "The rule leaves this file out.",
	"archive_none": "The archive holds no document of this file.",
	"archive_several": "The archive holds several documents of this file, or it does not know the field of the search.",
	"archive_other": "The archive answered with a document that does not carry the SHA-256 asked for; check the field of the search.",
	"archive_no_pdf": "The archive has no PDF of this picture ({detail}).",
	"archive_cut_short": "The PDF the archive handed out breaks off before its end. It is asked again by itself.",
	"archive_unreadable": "The answer of the archive does not read.",
	"archive_unreachable": "The archive does not answer. {detail} It is asked again by itself.",
	"archive_refused": "The archive refused the question ({detail}); check its target and secret.",
	"archive_target_unusable": "The archive of the rule does not exist, is disabled, is no target of the transport HTTP, or its header lacks a secret.",
	"archive_incomplete": "The rule does not say completely what the archive is asked.",
}
"""The sentence of each reason of the check, with the detail of the reason as `{detail}`."""
NO_VERSION = "Nothing was sent: the archive gave no PDF of the picture {0} ({1})."
TEXTS = (CHECK_TITLE, *PROBLEMS.values(), *SENTENCES.values(), NO_VERSION)
"""Every English text of the question, for the test of the translations."""


def moment(value: object) -> datetime | None:
	"""A moment with its time zone, or None for anything else."""
	try:
		found = datetime.fromisoformat(value) if isinstance(value, str) else None
	except ValueError:
		return None
	return found if found is not None and found.tzinfo is not None else None


def build(
	digest: str | None, parameters: Mapping[str, object]
) -> tuple[dict[str, Any] | None, list[tuple[str, str]]]:
	"""The question of a rule to its archive, or None when it names none, and the problems that keep it from being
	asked. `digest` is the SHA-256 of the file; what is wrong without one the caller says."""
	from automatisierungsbote.packs.delivery import mailing

	target = parameters.get("archive")
	if not isinstance(target, str) or not target.strip():
		return None, []
	problems: list[tuple[str, str]] = []
	path = parameters.get("archive_path")
	if not isinstance(path, str) or not path or sending.path_problem(path):
		problems.append(("archive_path_invalid", str(path or "")))
	field = parameters.get("archive_field")
	if not isinstance(field, str) or not FIELD.fullmatch(field):
		problems.append(("archive_field_invalid", str(field or "")))
	file = parameters.get("archive_file") or None
	if file is not None and not _file_path(file, "1"):
		problems.append(("archive_file_invalid", str(file)))
	since = parameters.get("archive_since")
	if moment(since) is None:
		problems.append(("archive_since_invalid", str(since or "")))
	lists: dict[str, list[str]] = {}
	for key in ("archive_left_out", "archive_taken_in"):
		given = parameters.get(key) or []
		try:
			lists[key] = sorted(
				mailing.digests("\n".join(given) if isinstance(given, list | tuple) else None)
			)
		except TypeError, ValueError:
			problems.append(("archive_list_invalid", key))
	return {
		"target": target,
		"path": path,
		"field": field,
		"file": file,
		"since": since,
		"left_out": lists.get("archive_left_out", []),
		"taken_in": lists.get("archive_taken_in", []),
		"digest": digest,
	}, problems


def hands_out(parameters: Mapping[str, object]) -> bool:
	"""Whether a rule names an archive that hands out a PDF of a picture."""
	return bool(parameters.get("archive") and parameters.get("archive_file"))


def _file_path(template: object, document: str) -> str | None:
	if not isinstance(template, str) or template.count(PLACE) != 1:
		return None
	path = template.replace(PLACE, document)
	return None if "{" in path or "}" in path or sending.path_problem(path) else path


def file_path(question: Mapping[str, Any], document: str) -> str | None:
	"""Where the archive hands out its version of a document, below its base URL; None when the rule names no place."""
	return _file_path(question.get("file"), document)


def _result(code: str, detail: str = "") -> CheckResult:
	return CheckResult(CHECK, code in ("archive_due", "archive_not_used"), Reason(code, detail))


def refusal(code: str, detail: str = "") -> CheckResult:
	"""The result of a check for a reason that is no answer of the archive."""
	return _result(code, detail)


def judge(question: Mapping[str, Any], payload: object) -> CheckResult:
	"""What the answer of an archive to a question means."""
	from automatisierungsbote.packs.delivery import mailing

	digest = str(question["digest"])
	if digest in question["left_out"]:
		return _result("archive_left_out")
	try:
		found = mailing.found_in(payload, digest)
	except mailing.NotFound as error:
		return _result(f"archive_{error.code}")
	since = moment(question["since"])
	if since is not None and mailing.is_due(
		digest, found.added, since=since, left_out=question["left_out"], taken_in=question["taken_in"]
	):
		return _result("archive_due")
	return _result("archive_not_due", found.added.astimezone(UTC).date().isoformat())


def unanswered(status: int | None) -> CheckResult:
	"""What it means when an archive gave no answer (None) or one that is none: whether it passes by itself."""
	if status is None:
		return _result("archive_unreachable")
	passing = status >= 500 or status in PASSING
	return _result("archive_unreachable" if passing else "archive_refused", f"HTTP {status}")


def explain(code: str, detail: str) -> Sentence | None:
	"""The sentence of a reason of the check, or None for a code it does not give."""
	if code not in SENTENCES:
		return None
	return Sentence(SENTENCES[code], {"detail": detail})
