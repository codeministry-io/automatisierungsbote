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
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import formatdate
from enum import StrEnum

DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
DIGEST = re.compile(r"[0-9a-f]{64}")
NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9._-]+")
SHOWN = 16
"""How many digits of a SHA-256 the name of an attachment carries."""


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


def too_early(not_before: object, today: date) -> bool:
	"""Whether nothing may leave yet; also when the day does not read as YYYY-MM-DD."""
	if not isinstance(not_before, str) or not DAY.fullmatch(not_before):
		return True
	try:
		return today < date.fromisoformat(not_before)
	except ValueError:
		return True


class NotFound(Exception):
	"""An archive does not hold exactly one readable document of a file: `none`, `several` or `unreadable`."""

	def __init__(self, code: str) -> None:
		super().__init__(code)
		self.code = code


@dataclass(frozen=True)
class Found:
	"""The document an archive holds of a file: its id and when the archive took it in."""

	id: str
	added: datetime


def found_in(payload: object) -> Found:
	"""The one document of an archive's answer `{"count": n, "results": [{"id", "added"}]}`. The id goes into an
	address, so it is a positive number and nothing else; the time names its zone."""
	results = payload.get("results") if isinstance(payload, Mapping) else None
	count = payload.get("count") if isinstance(payload, Mapping) else None
	if not isinstance(results, list) or not isinstance(count, int):
		raise NotFound("unreadable")
	if count > 1 or len(results) > 1:
		raise NotFound("several")
	if not results:
		raise NotFound("none")
	item = results[0]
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


REFUSALS = (
	smtplib.SMTPRecipientsRefused,
	smtplib.SMTPSenderRefused,
	smtplib.SMTPDataError,
	smtplib.SMTPNotSupportedError,
)
"""The errors by which the mail server says that it took nothing."""


def may_have_arrived(error: Exception, *, handed_over: bool) -> bool:
	"""Whether a message may have arrived although sending it failed: only once it was handed to the connection, and
	not when the server refused it."""
	return handed_over and not isinstance(error, REFUSALS)
