"""Where the app may send a file: a delivery target of the site, Automation Delivery Target, with its base URL and the
header and secret it sends there. A base URL is an http or https address with a host; it names no user, because the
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


def target_problem(base_url: str, header_name: str, has_secret: bool) -> str | None:
	"""Why a delivery target cannot be saved, or None when it can: its base URL first, then its header, which comes
	together with a secret or not at all. A missing base URL is left to the desk, which refuses a required field that
	is empty with a message of its own."""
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
