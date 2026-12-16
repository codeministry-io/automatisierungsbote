"""A delivery by mail without Frappe: what kind a file is by its content, the source a delivery is recognised by, the
day before which nothing leaves, the one document an archive holds of a file and whether it is due, the message, and
what an error of the mail server says about whether the message may have arrived.

Only a PDF and a TIFF are sent, as they are and never converted here. A delivery is recognised by its source and the
address it goes to: the source is the SHA-256 of the original of a file, or the name of the document a file belongs to, and never
the bytes that are sent, so that a file an archive makes anew is still the same delivery. Whatever does not read for
certain lets nothing leave."""

import hashlib
import json
import re
import smtplib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate
from enum import StrEnum
from typing import Any

from automatisierungsbote.core.display import ProposalView, Sentence
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.delivery import archive, sending

DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
DIGEST = re.compile(r"[0-9a-f]{64}")
NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9._-]+")
SHOWN = 16
"""How many digits of a SHA-256 the name of an attachment carries."""

SEND_MAIL = "delivery.send_mail"
COMPLETE = "delivery.mail_complete"
TITLE = "Send File by Mail"
SUMMARY = (
	"Sends a file of the case as the attachment of a mail to a delivery target, once, and posts nothing."
)
CHECK_TITLE = "What is mailed where is known"
PARAMETERS = (
	Parameter(
		"target",
		ParameterType.LINK,
		"Delivery target",
		"Where the file is sent: a target of the transport Mail, with its email account and its recipient.",
		document_type=sending.TARGET,
		rule_only=True,
	),
	Parameter(
		"file_fact",
		ParameterType.TEXT,
		"Fact of the file",
		"The fact of the trigger that names the File to send.",
		fact_document_type=sending.FILE,
		rule_only=True,
		untested=True,
	),
	Parameter(
		"source_fact",
		ParameterType.TEXT,
		"Fact of the source",
		"The fact that names what is delivered, such as the invoice a file belongs to, so that it is sent only once "
		"even if its file is made anew; the content of the file if empty.",
		rule_only=True,
	),
	Parameter(
		"not_before",
		ParameterType.TEXT,
		"Not before",
		"The first day on which anything is sent, as YYYY-MM-DD; nothing is sent without it.",
		rule_only=True,
	),
	*archive.PARAMETERS,
)
AS_SOURCE = "It counts as the delivery of {source}, which is sent to an address only once."
AS_CONTENT = "It counts as the delivery of the content of the file, which is sent to an address only once."
FROM_DAY = "Nothing is sent before {day}."
SENTENCES = {
	"delivery_complete": "The file, the target and the first day are known.",
	"delivery_incomplete": sending.SENTENCES["delivery_incomplete"],
	"target_missing": sending.SENTENCES["target_missing"],
	"file_fact_missing": sending.SENTENCES["file_fact_missing"],
	"file_unknown": sending.SENTENCES["file_unknown"],
	"rule_unknown": sending.SENTENCES["rule_unknown"],
	"file_missing": "The file made for this document is not attached yet.",
	"file_several": "Several files could be the one made for this document; only a person can say which one it is.",
	"file_unidentified": "A file is attached, but it is not the one that was made for this document when it was submitted.",
	"digest_unknown": "The SHA-256 of the file is not known, so it could not be told whether it changed.",
	"kind_not_sent": "The file is neither a PDF nor a TIFF nor a picture an archive has a PDF of; it is never sent.",
	"picture_without_archive": "The file is a picture, and the rule names no archive that hands out a PDF of it.",
	"source_unknown": "The fact {detail} names nothing that could be delivered for this document.",
	**archive.PROBLEMS,
	"start_invalid": "The rule names no first day as YYYY-MM-DD, so nothing is sent: {detail}",
}
"""The sentence of each reason of the check, with the detail of the reason as `{detail}`."""

NOTE = "Sent: the mail server took the mail with the attachment {0} as {1}."
TOO_EARLY = "Nothing was sent: the rule sends nothing before {0}."
TARGET_UNUSABLE = "Nothing was sent: the delivery target {0} does not exist, is disabled or is not one of the transport Mail."
ACCOUNT_UNUSABLE = "Nothing was sent: the email account of the delivery target does not exist or is not enabled for outgoing mail."
RECIPIENT_MISSING = "Nothing was sent: the delivery target holds no recipient."
CHANGED = (
	"Nothing was sent: the file {0} is gone or has changed since this proposal was made. Evaluate it again."
)
KIND_REFUSED = "Nothing was sent: the file {0} is neither a PDF nor a TIFF, and nothing is converted here."
NOT_CONNECTED = "Nothing was sent: the mail server could not be used ({0})."
REFUSED = "Nothing was sent: the mail server refused the mail ({0})."
UNCERTAIN = (
	"Sending failed after the mail was handed over ({0}). It may have arrived; check at the recipient. It is not sent "
	"again until a person says whether it arrived."
)
SENT_BEFORE = "Nothing was sent: {0} was sent to this address already, on {1}."
UNSETTLED = (
	"Nothing was sent: {0} was being sent to this address on {1}, and it is not known whether it arrived. Check at the "
	"recipient; it is not sent again until a person says whether it arrived."
)
MUTED = "Nothing was sent: this site sends no mail (mute_emails)."
SITE_NOT_NAMED = (
	"Nothing was sent: this site is not the one that sends files by mail. Only a site whose configuration names itself "
	"under {0} does, so that a copy of it never sends."
)
NOT_ENCRYPTED = "Nothing was sent: the email account of the delivery target uses neither SSL nor STARTTLS."
UNDO_REFUSED = (
	"A mail cannot be taken back: ask the recipient to remove the file. The decision stays executed."
)

STARTED = "delivery.started"
STARTED_TITLE = "The first day has come"
STARTED_SENTENCES = {
	"started": "The first day of the rule has come.",
	"not_yet": "The rule sends nothing before {detail}; the case is looked at again on that day.",
	"start_unknown": "The rule names no first day.",
}
READY = "delivery.ready"
READY_TITLE = "The site can send the file"
SITE_KEY = "automatisierungsbote_mail_site"
"""The key of the configuration of a site that names the site itself where it may send files by mail. It lies beside the
database and not in it, so that a copy of the data in another site does not send."""
READY_PROBLEMS = {
	"target_unusable": TARGET_UNUSABLE,
	"account_unusable": ACCOUNT_UNUSABLE,
	"account_not_encrypted": NOT_ENCRYPTED,
	"recipient_missing": RECIPIENT_MISSING,
	"muted": MUTED,
	"site_not_named": SITE_NOT_NAMED,
	"sent_before": SENT_BEFORE,
	"unsettled": UNSETTLED,
}
"""What a person reads when sending is refused for one of the reasons, with its details as `{0}` and `{1}`."""
READY_SENTENCES = {
	"ready": "The target, its email account and the site can send, and this was not sent to the address before.",
	"target_unusable": "The delivery target {detail} does not exist, is disabled or is not one of the transport Mail.",
	"account_unusable": "The email account of the delivery target does not exist or is not enabled for outgoing mail.",
	"account_not_encrypted": "The email account of the delivery target uses neither SSL nor STARTTLS.",
	"recipient_missing": "The delivery target holds no recipient.",
	"muted": "This site sends no mail (mute_emails).",
	"site_not_named": "This site is not the one that sends files by mail ({detail} in its configuration).",
	"sent_before": "It was sent to this address already ({detail}).",
	"unsettled": "It was being sent to this address, and it is not known whether it arrived ({detail}).",
}
"""The sentence of each reason of the two checks, with the detail of the reason as `{detail}`."""

SENDING, SENT, RELEASED = "sending", "sent", "released"
STATES = (SENDING, SENT, RELEASED)
"""How far a delivery came: handed over with an end that is not known, taken by the server or said to have arrived by a
person, or released by a person, so that the next confirmation sends it once more."""
SETTLE_AFTER = timedelta(minutes=15)
"""How long after a mail was handed over a person may settle it: until then a worker may still wait for the server."""
SETTLE_PROBLEMS = {
	"settled_already": "There is no mail of this decision whose end is not known.",
	"still_sending": "This mail may still be on its way out; try again a quarter of an hour after it was sent.",
}

KEPT_AS_SENT = "The mail with {0} is kept as sent: {1}"
MAY_BE_SENT_AGAIN = (
	"The mail with {0} did not arrive and is sent once more when this proposal is confirmed: {1}"
)
REASON_MISSING = "Give a reason, such as how you know whether the mail arrived."

TEXTS = (
	TITLE,
	SUMMARY,
	CHECK_TITLE,
	AS_SOURCE,
	AS_CONTENT,
	FROM_DAY,
	*SENTENCES.values(),
	NOTE,
	TOO_EARLY,
	TARGET_UNUSABLE,
	ACCOUNT_UNUSABLE,
	RECIPIENT_MISSING,
	CHANGED,
	KIND_REFUSED,
	NOT_CONNECTED,
	REFUSED,
	UNCERTAIN,
	SENT_BEFORE,
	UNSETTLED,
	MUTED,
	SITE_NOT_NAMED,
	NOT_ENCRYPTED,
	UNDO_REFUSED,
	STARTED_TITLE,
	READY_TITLE,
	*READY_SENTENCES.values(),
	*STARTED_SENTENCES.values(),
	*SETTLE_PROBLEMS.values(),
	KEPT_AS_SENT,
	MAY_BE_SENT_AGAIN,
	REASON_MISSING,
)
"""Every English text of the action, for the test of the translations."""


class Kind(StrEnum):
	"""What a file is, by the first bytes of its content."""

	PDF = "pdf"
	TIFF = "tiff"
	IMAGE = "image"
	OTHER = "other"

	@property
	def sendable(self) -> bool:
		return self in MEDIA_TYPES


MEDIA_TYPES = {Kind.PDF: ("application", "pdf"), Kind.TIFF: ("image", "tiff")}
SIGNATURES = (
	(b"%PDF-", Kind.PDF),
	(b"II*\x00", Kind.TIFF),
	(b"MM\x00*", Kind.TIFF),
	(b"\xff\xd8\xff", Kind.IMAGE),
	(b"\x89PNG\r\n\x1a\n", Kind.IMAGE),
)


def kind_of(content: bytes) -> Kind:
	"""What a file is by its content, never by its name."""
	return next((kind for signature, kind in SIGNATURES if content.startswith(signature)), Kind.OTHER)


def is_whole(content: bytes) -> bool:
	"""Whether a PDF has its end: an answer that broke off without saying its length ends somewhere before it."""
	return b"%%EOF" in content[-1024:]


def source_of(content: bytes) -> str:
	"""The source of a file: the SHA-256 of its original content."""
	return hashlib.sha256(content).hexdigest()


def delivery_key(address: str, source: str) -> str:
	"""What a delivery is recognised by, so that one source reaches one address at most once. It follows the address and
	not the delivery target that holds it: a target that is deleted and made again would otherwise see every source as
	new. Capitals and spaces around an address make no other one."""
	return hashlib.sha256(json.dumps([address.strip().lower(), source]).encode()).hexdigest()


def attachment_name(source: str, kind: Kind) -> str:
	"""The name of the attachment, which carries the source, so that what arrived can be compared with what was sent."""
	if not kind.sendable:
		raise ValueError(f"a file of the kind {kind} is not sent")
	shown = source[:SHOWN] if DIGEST.fullmatch(source) else NOT_IN_A_NAME.sub("-", source)
	return f"{shown}.{kind.value}"


def _day(value: object) -> date | None:
	if not isinstance(value, str) or not DAY.fullmatch(value):
		return None
	try:
		return date.fromisoformat(value)
	except ValueError:
		return None


def too_early(not_before: object, today: date) -> bool:
	"""Whether nothing may leave yet; also when the day does not read as YYYY-MM-DD."""
	first = _day(not_before)
	return first is None or today < first


class NotFound(Exception):
	"""An archive does not hold exactly one readable document of a file: `none`, `several`, `other` or `unreadable`."""

	def __init__(self, code: str) -> None:
		super().__init__(code)
		self.code = code


@dataclass(frozen=True)
class Found:
	"""The document an archive holds of a file: its id and when the archive took it in."""

	id: str
	added: datetime


def _carries(value: object, digest: str) -> bool:
	"""Whether a SHA-256 is one of the values of an answer, at any depth."""
	if isinstance(value, Mapping):
		return any(_carries(item, digest) for item in value.values())
	if isinstance(value, list):
		return any(_carries(item, digest) for item in value)
	return isinstance(value, str) and value.lower() == digest


def found_in(payload: object, digest: str) -> Found:
	"""The one document of an archive's answer `{"count": n, "results": [{"id", "added"}]}`. The id goes into an
	address, so it is a positive number and nothing else; the time names its zone. The document has to carry the SHA-256
	that was asked for in one of its values: an archive that does not know the field of the search answers with any
	document it has."""
	results = payload.get("results") if isinstance(payload, Mapping) else None
	count = payload.get("count") if isinstance(payload, Mapping) else None
	if not isinstance(results, list) or not isinstance(count, int):
		raise NotFound("unreadable")
	if count > 1 or len(results) > 1:
		raise NotFound("several")
	if not results:
		raise NotFound("none")
	item = results[0]
	if not _carries(item, digest):
		raise NotFound("other")
	number = item.get("id") if isinstance(item, Mapping) else None
	if isinstance(number, bool) or not isinstance(number, int) or number < 1:
		raise NotFound("unreadable")
	try:
		added = datetime.fromisoformat(item.get("added"))
	except TypeError, ValueError:
		raise NotFound("unreadable") from None
	if added.tzinfo is None:
		raise NotFound("unreadable")
	return Found(str(number), added)


def digests(text: object) -> frozenset[str]:
	"""The SHA-256 values of a list, one per line; a line that is none is refused instead of skipped."""
	if not isinstance(text, str):
		raise ValueError("not a list of SHA-256 values")
	lines = [line.strip().lower() for line in text.splitlines() if line.strip()]
	if not all(DIGEST.fullmatch(line) for line in lines):
		raise ValueError("a line is not a SHA-256 value")
	return frozenset(lines)


def is_due(
	source: str, added: datetime, *, since: datetime, left_out: Collection[str], taken_in: Collection[str]
) -> bool:
	"""Whether a document of an archive is sent: one taken in by the archive at or after the moment, or one named in
	the list of those taken in; never one named in the list of those left out."""
	if source in left_out:
		return False
	return added >= since or source in taken_in


def compose(
	*, sender: str, recipient: str, name: str, content: bytes, kind: Kind, message_id: str
) -> EmailMessage:
	"""The message: one recipient, the name of the attachment as its subject, and the file unchanged. A line break in a
	header raises a ValueError."""
	if not kind.sendable:
		raise ValueError(f"a file of the kind {kind} is not sent")
	message = EmailMessage()
	message["From"] = sender
	message["To"] = recipient
	message["Subject"] = name
	message["Date"] = formatdate(localtime=False)
	message["Message-ID"] = message_id
	message.set_content(name)
	maintype, subtype = MEDIA_TYPES[kind]
	message.add_attachment(content, maintype=maintype, subtype=subtype, filename=name)
	return message


BEFORE_DATA = (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPNotSupportedError)
"""The errors of a mail server raised before the message itself is sent, so that it took nothing."""


def may_have_arrived(error: Exception, *, handed_over: bool) -> bool:
	"""Whether a message may have arrived although sending it failed: only once it was handed to the connection, and
	not when the server refused it. After the message itself only a clear refusal counts, a code from 400 to 599; any
	other answer, such as a connection that closed, leaves the end unknown."""
	if not handed_over or isinstance(error, BEFORE_DATA):
		return False
	code = getattr(error, "smtp_code", None)
	return not (isinstance(error, smtplib.SMTPDataError) and isinstance(code, int) and 400 <= code < 600)


def error_name(error: Exception) -> str:
	"""An error of the mail server as a person may read it: its kind and the code of the server. Its text is left out,
	because a server repeats the address it refuses, and the address of a target is kept like a password."""
	answers = error.recipients.values() if isinstance(error, smtplib.SMTPRecipientsRefused) else ()
	code = getattr(error, "smtp_code", None) or next((answer[0] for answer in answers), None)
	return f"{type(error).__name__} {code}" if code else type(error).__name__


def mark(state: str, *, target: str, file: str, source: str, rule_key: str) -> str:
	"""What is kept of a delivery under its key: how far it came, and what was sent where, without the address."""
	if state not in STATES:
		raise ValueError(f"{state!r} is no state of a delivery")
	return json.dumps({"state": state, "target": target, "file": file, "source": source, "rule": rule_key})


def read_mark(text: object) -> dict[str, Any]:
	"""A mark as written, with what persons settled about it; one that does not read is taken as a delivery whose end is
	not known, never as none."""
	try:
		found = json.loads(text) if isinstance(text, str) else None
	except ValueError:
		found = None
	if not isinstance(found, dict) or found.get("state") not in STATES:
		return {"state": SENDING, "settled": []}
	settled = found.pop("settled", None)
	return {key: str(value) for key, value in found.items()} | {
		"settled": settled if isinstance(settled, list) else []
	}


def follow(earlier: object, text: str) -> str:
	"""A new mark in place of an earlier one, which keeps what persons settled about it."""
	return json.dumps(read_mark(text) | {"settled": read_mark(earlier)["settled"]})


def settle_problem(text: object, handed_over: datetime | None, now: datetime) -> str | None:
	"""Why a person cannot settle a delivery, one of `SETTLE_PROBLEMS`, or None when they can."""
	if text is None or read_mark(text)["state"] != SENDING:
		return "settled_already"
	if handed_over is not None and now - handed_over < SETTLE_AFTER:
		return "still_sending"
	return None


def settle(text: str, arrived: bool, *, by: str, at: str, reason: str) -> str:
	"""The mark after a person said that the mail arrived, or released it, with who, when and why. Neither sends."""
	found = read_mark(text)
	if found["state"] != SENDING:
		raise ValueError("only a delivery whose end is not known can be settled")
	entry = {"arrived": arrived, "by": by, "at": at, "reason": reason}
	return json.dumps(found | {"state": SENT if arrived else RELEASED, "settled": [*found["settled"], entry]})


def build(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The preview of a delivery by mail: the target, the File the fact names, what it counts as the delivery of, the
	first day, the key of the rule, and the blockers of what is not known. It holds no address."""
	problems: list[tuple[str, str]] = []

	def named(key: object) -> str | None:
		found = facts.get(key) if isinstance(key, str) else None
		return found if isinstance(found, str) and found.strip() else None

	target = parameters.get("target")
	if not isinstance(target, str) or not target.strip():
		target = None
		problems.append(("target_missing", ""))
	file_fact = parameters.get("file_fact")
	file = named(file_fact)
	digest = kind = None
	if not file_fact:
		problems.append(("file_fact_missing", ""))
	elif file is None:
		said = named(f"{file_fact}_problem")
		problems.append((said, "") if said in SENTENCES else ("file_unknown", str(file_fact)))  # type: ignore[arg-type]
	else:
		digest, kind = named(f"{file_fact}_digest"), named(f"{file_fact}_kind")
		if digest is None or not DIGEST.fullmatch(digest):
			digest = None
			problems.append(("digest_unknown", ""))
		if kind == Kind.IMAGE and not archive.hands_out(parameters):
			problems.append(("picture_without_archive", ""))
		elif kind not in (Kind.PDF, Kind.TIFF, Kind.IMAGE):
			problems.append(("kind_not_sent", ""))
	source_fact = parameters.get("source_fact")
	source = named(source_fact) if source_fact else None
	if source_fact and source is None:
		problems.append(("source_unknown", str(source_fact)))
	not_before = parameters.get("not_before")
	if _day(not_before) is None:
		problems.append(("start_invalid", str(not_before or "")))
	rule = parameters.get("rule")
	rule_key = rule.get("key") if isinstance(rule, Mapping) else None
	if not isinstance(rule_key, str) or not rule_key:
		rule_key = None
		problems.append(("rule_unknown", ""))
	question, found = archive.build(digest, parameters)
	problems += found
	return {
		"action": SEND_MAIL,
		"target": target,
		"file": file,
		"digest": digest,
		"kind": kind,
		"source": source,
		"not_before": not_before,
		"rule_key": rule_key,
		"archive": question,
		"blockers": [{"code": code, "detail": detail} for code, detail in problems],
	}


def explain(code: str, detail: str) -> Sentence | None:
	"""The sentence of a reason of the checks, or None for a code they do not give."""
	said = {**STARTED_SENTENCES, **READY_SENTENCES, **SENTENCES}.get(code)
	return Sentence(said, {"detail": detail}) if said is not None else None


def started(preview: Mapping[str, object], today: date) -> CheckResult:
	"""Whether the first day of the rule has come; until then the detail is that day, on which the case is taken up."""
	first = _day(preview.get("not_before"))
	if first is None:
		return CheckResult(STARTED, False, Reason("start_unknown"))
	if today < first:
		return CheckResult(STARTED, False, Reason("not_yet", first.isoformat()))
	return CheckResult(STARTED, True, Reason("started"))


def complete(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the preview names a target and a file and has no blocker; fails with the first blocker."""
	found = sending.blockers_of(preview)
	if found:
		first = found[0]
		return CheckResult(COMPLETE, False, Reason(str(first.get("code")), str(first.get("detail") or "")))
	if found is None or not preview.get("file") or not preview.get("target"):
		return CheckResult(COMPLETE, False, Reason("delivery_incomplete"))
	return CheckResult(COMPLETE, True, Reason("delivery_complete"))


def describe(preview: Mapping[str, object]) -> ProposalView:
	"""The file sent to the target, what it counts as the delivery of, the first day, and why it is not certain; never
	the address, which the preview does not hold."""
	what = Sentence(
		sending.WHAT,
		{
			"file": sending.reference(preview.get("file"), sending.FILE, sending.NO_FILE),
			"target": sending.reference(preview.get("target"), sending.TARGET, sending.NO_TARGET),
		},
	)
	source, day = preview.get("source"), preview.get("not_before")
	info = [Sentence(AS_SOURCE, {"source": source}) if isinstance(source, str) else Sentence(AS_CONTENT)]
	if _day(day) is not None:
		info.append(Sentence(FROM_DAY, {"day": day}))
	blocked = [
		sentence
		for item in sending.blockers_of(preview) or ()
		if (sentence := explain(str(item.get("code")), str(item.get("detail") or ""))) is not None
	]
	states = ("info",) * len(info) + ("failed",) * len(blocked)
	return ProposalView(what, None, (*info, *blocked), what=what, why_states=states)
