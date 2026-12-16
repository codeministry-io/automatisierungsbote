"""Where the app may send a file: a delivery target of the site, Automation Delivery Target. A target of the transport
HTTP has its base URL and the header and secret it sends there; a target of the transport Mail has the outgoing email
account it sends from and the address in its field Recipient, which Frappe keeps encrypted like the secret. A base URL is an http or https address with a host; it names no user, because the
secret belongs into its own field, which Frappe keeps encrypted, and no query or fragment, because what is sent is
addressed below it. Each check returns a code that messages.py words, or None."""

import re
from urllib.parse import urlsplit

SCHEMES = frozenset({"http", "https"})
# Python's parser drops spaces, tabs and line breaks silently, and a backslash reads as a slash to some clients and not
# to others; an address with one of them is refused before it is parsed.
UNSAFE = re.compile(r"[\s\x00-\x1f\x7f\\]")
# The name of an HTTP header: a token of RFC 9110, section 5.6.2.
TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
# One mail address without a display name: a local part and a domain with a dot, without spaces, brackets, commas,
# semicolons or quotes, so that the field holds exactly one recipient.
ADDRESS = re.compile(r"[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[^@\s<>,;\"']+")
HTTP, MAIL = "HTTP", "Mail"
TRANSPORTS = (HTTP, MAIL)
PROBLEMS = (
	"base_url_invalid",
	"base_url_scheme",
	"base_url_host",
	"base_url_user_info",
	"base_url_query",
	"base_url_fragment",
	"header_name_invalid",
	"secret_without_header",
	"header_without_secret",
	"transport_invalid",
	"mail_with_http",
	"http_with_mail",
	"email_account_missing",
	"recipient_missing",
	"recipient_invalid",
)


def base_url_problem(url: str) -> str | None:
	"""Why an address is no base URL, or None when it is one."""
	if not url or UNSAFE.search(url):
		return "base_url_invalid"
	try:
		parts = urlsplit(url)
		port = parts.port
	except ValueError:
		return "base_url_invalid"
	if port == 0:
		return "base_url_invalid"
	if parts.scheme not in SCHEMES:
		return "base_url_scheme"
	if not parts.hostname:
		return "base_url_host"
	if "@" in parts.netloc:
		return "base_url_user_info"
	if "?" in url.split("#", 1)[0]:
		return "base_url_query"
	if "#" in url:
		return "base_url_fragment"
	return None


def target_problem(
	base_url: str,
	header_name: str,
	has_secret: bool,
	*,
	transport: str = HTTP,
	email_account: str = "",
	recipient: str | None = None,
	has_recipient: bool = False,
) -> str | None:
	"""Why a delivery target cannot be saved, or None when it can. A target of the transport HTTP: its base URL first,
	then its header, which comes together with a secret or not at all; a missing base URL is left to the desk, which
	refuses a required field that is empty with a message of its own. A target of the transport Mail: an outgoing
	account and one recipient address, and none of the fields of HTTP. `recipient` is the address as entered, or None
	when the desk hands over the mask of a stored one, which is not read back to be checked again."""
	if transport not in TRANSPORTS:
		return "transport_invalid"
	if transport == MAIL:
		if base_url or header_name or has_secret:
			return "mail_with_http"
		if not email_account:
			return "email_account_missing"
		if not has_recipient:
			return "recipient_missing"
		if recipient is not None and not ADDRESS.fullmatch(recipient):
			return "recipient_invalid"
		return None
	if email_account or has_recipient:
		return "http_with_mail"
	problem = base_url_problem(base_url) if base_url else None
	if problem:
		return problem
	if header_name and not TOKEN.fullmatch(header_name):
		return "header_name_invalid"
	if has_secret and not header_name:
		return "secret_without_header"
	if header_name and not has_secret:
		return "header_without_secret"
	return None
