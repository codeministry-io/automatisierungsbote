"""The action of the delivery pack without Frappe: what it sends where, the boundary of the delivery target's base URL
that a path stays below, the key that makes a delivery idempotent, the short retry while nothing reached the target,
the note on its answer, its check and how a person reads it. What it does on a site is `delivery_site.py`.

The action sends one file of a case to a delivery target (`records.delivery`) as a form over HTTP and posts nothing in
the books. Its preview names the target, the File, the form field of the file, the path below the base URL and the
other form fields, with the facts of the case put into the placeholders of the path and the fields; it never holds the
header or the secret of the target. What is not known keeps it from being certain: the preview then lists blockers,
and the check of the pack fails with the first one."""

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from automatisierungsbote.core.canonical import decimal_text
from automatisierungsbote.core.display import ProposalView, Reference, Sentence, Term
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.records.delivery import UNSAFE, base_url_problem

SEND_FILE = "delivery.send_file"
COMPLETE = "delivery.complete"
TARGET = "Automation Delivery Target"
FILE = "File"
FILE_FIELD = "file"
"""The form field of the file when the rule names none."""
IDEMPOTENCY_HEADER = "Idempotency-Key"
DELAYS = (2, 5, 10)
"""The pauses in seconds before each further try, while nothing reached the target."""
RETRY_STATUSES = frozenset({429, 503})
"""The answers by which a target says it took nothing and may be asked again."""
CONNECT_TIMEOUT, READ_TIMEOUT = 10, 60
MAX_ID = 200
"""The longest id of an answer the note shows."""

PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
FIELD_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-\[\]]*")
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:")
# An encoded dot, slash or backslash reads as a step out of the base path to some servers and not to others.
ENCODED = re.compile(r"%(?:2e|2f|5c)", re.IGNORECASE)
PORTS = {"http": 80, "https": 443}

TITLE = "Send File via HTTP"
SUMMARY = "Sends a file of the case as a form to a delivery target over HTTP and posts nothing."
CHECK_TITLE = "What is sent where is known"
PARAMETERS = (
	Parameter(
		"target",
		ParameterType.LINK,
		"Delivery target",
		"Where the file is sent: the base URL with the header and the secret of the target.",
		document_type=TARGET,
		rule_only=True,
	),
	Parameter(
		"file_fact",
		ParameterType.TEXT,
		"Fact of the file",
		"The fact of the trigger that names the File to send.",
		fact_document_type=FILE,
		rule_only=True,
	),
	Parameter(
		"file_field",
		ParameterType.TEXT,
		"Form field of the file",
		"The name of the form field that carries the file; file if empty.",
	),
	Parameter(
		"path",
		ParameterType.TEXT,
		"Path",
		"Appended to the path of the base URL, such as api/documents/; it may use the facts of the trigger as {fact}.",
		trigger_facts=True,
		rule_only=True,
	),
	Parameter(
		"fields",
		ParameterType.TEXT,
		"Form fields",
		"One field per line as name: value; a value may use the facts of the trigger as {fact}.",
		trigger_facts=True,
	),
)

WHAT = "the file {file} to {target}"
NO_FILE = "no file"
NO_TARGET = "no target"
TO_PATH = "The file goes in the form field {field} to {path} below the base URL of the target."
TO_BASE = "The file goes in the form field {field} to the base URL of the target."
WITH_FIELDS = "Form fields: {fields}."
NO_FIELDS = "No other form fields are sent."
SENTENCES = {
	"delivery_complete": "The file, the target and the form fields are known.",
	"delivery_incomplete": "The proposal does not say completely what is sent where.",
	"target_missing": "No delivery target is chosen.",
	"file_fact_missing": "The rule names no fact that holds the file.",
	"file_unknown": "The fact {detail} names no file for this document.",
	"rule_unknown": "The rule this was built for is not known.",
	"fact_missing": "Facts the path or the form fields use are not known: {detail}.",
	"path_invalid": "The path {detail} does not stay below the base URL of the target.",
	"brace_invalid": "{detail} has a brace that is not part of a placeholder.",
	"field_invalid": "The line {detail} is no form field of a name and a value.",
	"file_field_invalid": "{detail} is no name of a form field.",
}
"""The sentence of each reason of the check, with the detail of the reason as `{detail}`."""

NOTE = "Sent: the target answered HTTP {0}."
NOTE_ID = "Sent: the target answered HTTP {0} with the id {1}."
FAILURES = {
	"not_reached": "Sending failed: the target could not be reached in {0} tries ({1}). The file may have arrived all "
	"the same; check at the target before you confirm again.",
	"busy": "Sending failed: the target answered HTTP {1} in {0} tries. The file may have arrived all the same; check "
	"at the target before you confirm again.",
	"refused": "Sending failed: the target answered HTTP {1}. The file may have arrived all the same; check at the "
	"target before you confirm again.",
	"uncertain": "Sending failed while the answer of the target was awaited ({1}). The file may have arrived; check "
	"at the target before you confirm again.",
}
"""What a failed delivery says, with the number of tries as {0} and the answer or the kind of error as {1}."""
INCOMPLETE = "Nothing was sent: the proposal does not say completely what is sent where."
TARGET_UNUSABLE = "Nothing was sent: the delivery target {0} does not exist or is disabled."
OUTSIDE_TARGET = "Nothing was sent: the path does not stay below the base URL of the delivery target."
SENT_BEFORE = (
	"Nothing was sent: the rule has sent the file {0} already, and a file is sent only once per rule."
)
SECRET_MISSING = "Nothing was sent: the delivery target names a header but holds no secret for it."  # noqa: S105  a message, not a secret
UNDO_REFUSED = (
	"A delivery cannot be taken back here: remove the file at the target. The decision stays executed."
)

TEXTS = (
	TITLE,
	SUMMARY,
	CHECK_TITLE,
	WHAT,
	NO_FILE,
	NO_TARGET,
	TO_PATH,
	TO_BASE,
	WITH_FIELDS,
	NO_FIELDS,
	*SENTENCES.values(),
	NOTE,
	NOTE_ID,
	*FAILURES.values(),
	INCOMPLETE,
	TARGET_UNUSABLE,
	OUTSIDE_TARGET,
	SENT_BEFORE,
	SECRET_MISSING,
	UNDO_REFUSED,
)
"""Every English text of the pack, for the test of the translations."""

type Problem = tuple[str, str]


def _blocker(problem: Problem) -> dict[str, str]:
	return {"code": problem[0], "detail": problem[1]}


def _value(value: object) -> str | None:
	"""A fact as the target reads it, or None when it is not known or has no single value."""
	if isinstance(value, bool):
		return "true" if value else "false"
	if isinstance(value, Decimal):
		return decimal_text(value)
	if isinstance(value, datetime | date):
		return value.isoformat()
	if isinstance(value, int):
		return str(value)
	if isinstance(value, str) and value.strip():
		return value
	return None


def render_text(template: str, facts: Mapping[str, object]) -> tuple[str | None, Problem | None]:
	"""The text with each placeholder `{fact}` replaced by the fact, or why it is none: a brace that is not part of a
	placeholder, or the facts that are not known, each once."""
	rest = PLACEHOLDER.sub("", template)
	if "{" in rest or "}" in rest:
		return None, ("brace_invalid", template)
	missing = [
		name for name in dict.fromkeys(PLACEHOLDER.findall(template)) if _value(facts.get(name)) is None
	]
	if missing:
		return None, ("fact_missing", ", ".join(missing))
	return PLACEHOLDER.sub(lambda match: _value(facts[match[1]]) or "", template), None


def form_fields(text: str, facts: Mapping[str, object]) -> tuple[list[list[str]], list[Problem]]:
	"""The form fields of the lines `name: value`, with the facts put into the values, and the problems of the lines
	that are none; an empty line is left out."""
	fields: list[list[str]] = []
	problems: list[Problem] = []
	for line in text.splitlines():
		if not line.strip():
			continue
		name, colon, value = line.partition(":")
		if not colon or not FIELD_NAME.fullmatch(name.strip()):
			problems.append(("field_invalid", line.strip()))
			continue
		rendered, problem = render_text(value.strip(), facts)
		if problem is not None:
			problems.append(problem)
			continue
		fields.append([name.strip(), rendered])  # type: ignore[list-item]
	return fields, problems


def path_problem(path: str) -> str | None:
	"""Why a path would not stay below the base URL it is appended to, or None: it is relative, names no scheme, no
	step `.` or `..`, no empty step, no query or fragment and no encoded dot, slash or backslash."""
	if not path:
		return None
	segments = path.split("/")
	if (
		UNSAFE.search(path)
		or path.startswith("/")
		or SCHEME.match(path)
		or "//" in path
		or "?" in path
		or "#" in path
		or ENCODED.search(path)
		or any(segment in (".", "..") for segment in segments)
	):
		return "path_invalid"
	return None


def _prefix(path: str) -> str:
	return path if path.endswith("/") else f"{path}/"


def join_url(base_url: str, path: str) -> str | None:
	"""The address of the path below the base URL, or None when either is not one or the address would leave it."""
	if base_url_problem(base_url) or path_problem(path):
		return None
	parts = urlsplit(base_url)
	url = f"{parts.scheme}://{parts.netloc}{_prefix(parts.path)}{path}"
	return url if within(base_url, url) else None


def _port(scheme: str, port: int | None) -> int | None:
	return port if port is not None else PORTS.get(scheme)


def within(base_url: str, url: str) -> bool:
	"""Whether an address lies below the base URL at its boundary: the same scheme, host and port, and a path that
	starts with the base path up to a slash, without steps out of it, a user, a query or a fragment. Compared as
	parts, never as a prefix of the text, so that a host that only begins with the target's host is no part of it."""
	if base_url_problem(base_url) or UNSAFE.search(url):
		return False
	try:
		base, found = urlsplit(base_url), urlsplit(url)
		base_port, port = _port(base.scheme, base.port), _port(found.scheme, found.port)
	except ValueError:
		return False
	return (
		found.scheme == base.scheme
		and found.hostname == base.hostname
		and port == base_port
		and "@" not in found.netloc
		and found.path.startswith(_prefix(base.path))
		and "//" not in found.path
		and not any(segment in (".", "..") for segment in found.path.split("/"))
		and not found.query
		and not found.fragment
		and "#" not in url
		and "?" not in url
	)


def idempotency_key(rule_key: str, content: bytes) -> str:
	"""The key a target recognises the same delivery by: the rule and the content of the file, never the time."""
	digest = hashlib.sha256(content).hexdigest()
	return hashlib.sha256(f"{rule_key}\n{digest}".encode()).hexdigest()


def build(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The preview of a delivery: the target, the File the fact names, the form field of the file, the path and the
	form fields with the facts put in, the key of the rule, and the blockers of what is not known."""
	problems: list[Problem] = []
	target = parameters.get("target")
	if not isinstance(target, str) or not target.strip():
		target = None
		problems.append(("target_missing", ""))
	key = parameters.get("file_fact")
	file = facts.get(key) if isinstance(key, str) and key else None
	if not isinstance(key, str) or not key:
		problems.append(("file_fact_missing", ""))
	elif not isinstance(file, str) or not file.strip():
		file = None
		problems.append(("file_unknown", key))
	file_field = parameters.get("file_field") or FILE_FIELD
	if not isinstance(file_field, str) or not FIELD_NAME.fullmatch(file_field):
		problems.append(("file_field_invalid", str(file_field)))
	path_template = parameters.get("path") or ""
	path = ""
	if not isinstance(path_template, str):
		problems.append(("path_invalid", str(path_template)))
	else:
		rendered, problem = render_text(path_template, facts)
		if problem is not None:
			problems.append(problem)
		elif path_problem(rendered):  # type: ignore[arg-type]
			problems.append(("path_invalid", rendered))  # type: ignore[arg-type]
		else:
			path = rendered  # type: ignore[assignment]
	fields_text = parameters.get("fields") or ""
	fields: list[list[str]] = []
	if not isinstance(fields_text, str):
		problems.append(("field_invalid", str(fields_text)))
	else:
		fields, found = form_fields(fields_text, facts)
		problems += found
	rule = parameters.get("rule")
	rule_key = rule.get("key") if isinstance(rule, Mapping) else None
	if not isinstance(rule_key, str) or not rule_key:
		rule_key = None
		problems.append(("rule_unknown", ""))
	return {
		"action": SEND_FILE,
		"target": target,
		"file": file,
		"file_field": file_field,
		"path": path,
		"fields": fields,
		"rule_key": rule_key,
		"blockers": [_blocker(problem) for problem in problems],
	}


def thaw(value: object) -> Any:
	"""A preview as plain values: the engine hands over read-only mappings and tuples."""
	if isinstance(value, Mapping):
		return {key: thaw(item) for key, item in value.items()}
	if isinstance(value, list | tuple):
		return [thaw(item) for item in value]
	return value


def blockers_of(preview: Mapping[str, object]) -> list[Mapping[str, object]] | None:
	"""The blockers of a preview, or None when they do not read."""
	found = preview.get("blockers")
	if not isinstance(found, list | tuple) or not all(isinstance(item, Mapping) for item in found):
		return None
	return list(found)


def explain(code: str, detail: str) -> Sentence | None:
	"""The sentence of a reason of the check, or None for a code it does not give."""
	if code not in SENTENCES:
		return None
	return Sentence(SENTENCES[code], {"detail": detail})


def complete(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the preview names a target and a file and has no blocker; fails with the first blocker."""
	found = blockers_of(preview)
	if found:
		first = found[0]
		return CheckResult(COMPLETE, False, Reason(str(first.get("code")), str(first.get("detail") or "")))
	if found is None or not preview.get("file") or not preview.get("target"):
		return CheckResult(COMPLETE, False, Reason("delivery_incomplete"))
	return CheckResult(COMPLETE, True, Reason("delivery_complete"))


def reference(value: object, doctype: str, missing: str) -> object:
	"""A document as a link, or the words for none."""
	if isinstance(value, str) and value.strip():
		return Reference(value, ((doctype, "name"),), titled=True)
	return Term(missing)


def describe(preview: Mapping[str, object]) -> ProposalView:
	"""The file sent to the target, the form field and path it goes to and the other form fields, and why it is not
	certain; never the header or the secret of the target, which the preview does not hold."""
	what = Sentence(
		WHAT,
		{
			"file": reference(preview.get("file"), FILE, NO_FILE),
			"target": reference(preview.get("target"), TARGET, NO_TARGET),
		},
	)
	field = preview.get("file_field")
	field = field if isinstance(field, str) and field else FILE_FIELD
	path = preview.get("path")
	where = (
		Sentence(TO_PATH, {"field": field, "path": path})
		if isinstance(path, str) and path
		else Sentence(TO_BASE, {"field": field})
	)
	items = preview.get("fields")
	fields = [
		f"{item[0]}: {item[1]}"
		for item in (items if isinstance(items, list | tuple) else ())
		if isinstance(item, list | tuple) and len(item) == 2
	]
	said = Sentence(WITH_FIELDS, {"fields": "; ".join(fields)}) if fields else Sentence(NO_FIELDS)
	found = preview.get("blockers")
	blocked = [
		sentence
		for item in (found if isinstance(found, list | tuple) else ())
		if isinstance(item, Mapping)
		and (sentence := explain(str(item.get("code")), str(item.get("detail") or ""))) is not None
	]
	why = (where, said, *blocked)
	return ProposalView(what, None, why, what=what, why_states=("info", "info") + ("failed",) * len(blocked))


class NotDelivered(Exception):
	"""Nothing reached the target, such as when no connection was made, so that it may be tried again."""


class SendFailed(Exception):
	"""A delivery that failed: why (`code`, one of `FAILURES`), the answer or kind of error, and after how many tries."""

	def __init__(self, code: str, detail: str, tries: int = 1) -> None:
		super().__init__(f"{code}: {detail}")
		self.code, self.detail, self.tries = code, detail, tries


@dataclass(frozen=True)
class Answer:
	"""What a target answered: its HTTP status and the start of its body."""

	status: int
	body: bytes = b""


def deliver(
	post: Callable[[], Answer], sleep: Callable[[float], object], delays: tuple[int, ...] = DELAYS
) -> Answer:
	"""Sends with `post` and returns an answer of success; tries again after each pause of `delays` only while nothing
	reached the target (`NotDelivered`, or an answer that took nothing). Any other answer fails at once, and so does a
	`SendFailed` of `post`, such as a timeout while the answer was awaited, after which the file may have arrived."""
	last = SendFailed("not_reached", "")
	for tries, pause in enumerate((0, *delays), start=1):
		if pause:
			sleep(pause)
		try:
			answer = post()
		except NotDelivered as error:
			last = SendFailed("not_reached", str(error), tries)
			continue
		except SendFailed as error:
			raise SendFailed(error.code, error.detail, tries) from None
		if answer.status in RETRY_STATUSES:
			last = SendFailed("busy", str(answer.status), tries)
			continue
		if 200 <= answer.status < 300:
			return answer
		raise SendFailed("refused", str(answer.status), tries)
	raise last


def failure(error: SendFailed) -> tuple[str, tuple[object, ...]]:
	"""The text of a failed delivery and its values, which the site translates and fills."""
	return FAILURES[error.code], (error.tries, error.detail)


def _answer_id(body: bytes) -> str | None:
	try:
		found = json.loads(body.decode("utf-8"))
	except ValueError:
		return None
	if isinstance(found, Mapping):
		found = found.get("id")
	if isinstance(found, bool) or not isinstance(found, str | int):
		return None
	text = str(found).strip()
	if not text or len(text) > MAX_ID or not text.isprintable():
		return None
	return text


def note(answer: Answer, secret: str | None) -> tuple[str, tuple[object, ...]]:
	"""The note of a delivery, which the decision keeps: the HTTP status and the id the target returns as its body or
	as the field `id` of it, unless the id holds the secret or is part of it."""
	found = _answer_id(answer.body)
	if found is None or (secret and (secret in found or found in secret)):
		return NOTE, (answer.status,)
	return NOTE_ID, (answer.status, found)
