"""Where a delivery target sends, checked without a bench: its base URL is an http or https address with a host, without
a user, a query or a fragment; its header name is the name of an HTTP header; and a secret comes only with the header
that carries it, and a header only with its secret."""

from unittest import TestCase

from automatisierungsbote import messages
from automatisierungsbote.records import delivery
from automatisierungsbote.records.delivery import base_url_problem, target_problem

BASE = "https://archive.example.com"
HEADER = "Authorization"


class BaseUrlTest(TestCase):
	def test_an_http_or_https_address_with_a_host_is_a_base_url(self):
		for url in (
			BASE,
			"http://archive.example.com:8000",
			"https://archive.example.com:",
			"https://archive.example.com/api/",
			"HTTPS://Archive.Example.com",
			"https://[2001:db8::1]:8443/api",
			"http://archive:8000",
		):
			with self.subTest(url=url):
				self.assertIsNone(base_url_problem(url))

	def test_why_an_address_is_no_base_url(self):
		for url, code in (
			("", "base_url_invalid"),
			(f" {BASE}", "base_url_invalid"),
			(f"{BASE}\n", "base_url_invalid"),
			(f"{BASE}/a b", "base_url_invalid"),
			(f"{BASE}/\ta", "base_url_invalid"),
			(f"{BASE}\\@other.example.com", "base_url_invalid"),
			("https://[2001:db8::1", "base_url_invalid"),
			(f"{BASE}:99999", "base_url_invalid"),
			(f"{BASE}:port", "base_url_invalid"),
			(f"{BASE}:0", "base_url_invalid"),
			("ftp://archive.example.com", "base_url_scheme"),
			("archive.example.com", "base_url_scheme"),
			("//archive.example.com", "base_url_scheme"),
			("https:archive.example.com", "base_url_host"),
			("https://", "base_url_host"),
			("https://:8000", "base_url_host"),
			("https://user@archive.example.com", "base_url_user_info"),
			("https://user:example-password@archive.example.com", "base_url_user_info"),
			(f"{BASE}/?", "base_url_query"),
			(f"{BASE}/api?token=example", "base_url_query"),
			(f"{BASE}#", "base_url_fragment"),
			(f"{BASE}/#part?example", "base_url_fragment"),
		):
			with self.subTest(url=url):
				self.assertEqual(base_url_problem(url), code)


class TargetTest(TestCase):
	def test_a_target_without_a_header_or_with_a_header_and_its_secret_is_complete(self):
		self.assertIsNone(target_problem(BASE, "", has_secret=False))
		for name in (HEADER, "X-Api-Key", "x_token", "Token!#$%&'*+-.^_`|~1"):
			with self.subTest(name=name):
				self.assertIsNone(target_problem(BASE, name, has_secret=True))

	def test_a_header_name_is_the_name_of_an_http_header(self):
		for name in (
			"Authorization:",
			"X Api Key",
			f" {HEADER}",
			f"{HEADER}\r\n",
			"Schlüssel",
			"(token)",
			"a/b",
			"Authorization: Token example-0001",
		):
			with self.subTest(name=name):
				self.assertEqual(target_problem(BASE, name, has_secret=True), "header_name_invalid")

	def test_a_secret_needs_its_header_and_a_header_its_secret(self):
		self.assertEqual(target_problem(BASE, "", has_secret=True), "secret_without_header")
		self.assertEqual(target_problem(BASE, HEADER, has_secret=False), "header_without_secret")

	def test_the_base_url_is_checked_first(self):
		self.assertEqual(target_problem("ftp://archive.example.com", "", has_secret=True), "base_url_scheme")

	def test_a_missing_base_url_is_left_to_the_required_field(self):
		"""The desk refuses a missing base URL with its own message for a required field."""
		self.assertIsNone(target_problem("", HEADER, has_secret=True))
		self.assertEqual(target_problem("", "", has_secret=True), "secret_without_header")


ACCOUNT = "Outgoing"
ADDRESS = "inbox@example.com"


class MailTargetTest(TestCase):
	"""A target of the transport Mail sends a file as an attachment from an outgoing email account to the address in
	its field Recipient, which Frappe keeps encrypted like the secret: it names no base URL, header or secret."""

	def test_a_mail_target_with_an_account_and_a_recipient_is_complete(self):
		self.assertIsNone(
			target_problem(
				"", "", False, transport="Mail", email_account=ACCOUNT, recipient=ADDRESS, has_recipient=True
			)
		)

	def test_a_stored_recipient_is_not_read_back_to_check_it(self):
		"""On a later save the desk hands over the mask of the stored value, not the address."""
		self.assertIsNone(
			target_problem(
				"", "", False, transport="Mail", email_account=ACCOUNT, recipient=None, has_recipient=True
			)
		)

	def test_a_mail_target_needs_its_account_and_its_recipient(self):
		self.assertEqual(
			target_problem(
				"", "", False, transport="Mail", email_account="", recipient=ADDRESS, has_recipient=True
			),
			"email_account_missing",
		)
		self.assertEqual(
			target_problem(
				"", "", False, transport="Mail", email_account=ACCOUNT, recipient=None, has_recipient=False
			),
			"recipient_missing",
		)

	def test_a_recipient_is_one_mail_address(self):
		for recipient in (
			"inbox",
			"inbox@",
			"@example.com",
			"a b@example.com",
			"a@example.com, b@example.com",
			"Inbox <inbox@example.com>",
			"inbox@example",
			"inbox@@example.com",
		):
			with self.subTest(recipient=recipient):
				self.assertEqual(
					target_problem(
						"",
						"",
						False,
						transport="Mail",
						email_account=ACCOUNT,
						recipient=recipient,
						has_recipient=True,
					),
					"recipient_invalid",
				)

	def test_a_mail_target_names_no_base_url_header_or_secret(self):
		for base_url, header, secret in ((BASE, "", False), ("", HEADER, False), ("", "", True)):
			with self.subTest(base_url=base_url, header=header, secret=secret):
				self.assertEqual(
					target_problem(
						base_url,
						header,
						secret,
						transport="Mail",
						email_account=ACCOUNT,
						recipient=ADDRESS,
						has_recipient=True,
					),
					"mail_with_http",
				)

	def test_an_http_target_names_no_account_or_recipient(self):
		self.assertEqual(target_problem(BASE, "", False, email_account=ACCOUNT), "http_with_mail")
		self.assertEqual(target_problem(BASE, "", False, has_recipient=True), "http_with_mail")

	def test_the_transport_is_http_or_mail(self):
		self.assertEqual(target_problem(BASE, "", False, transport="FTP"), "transport_invalid")
		self.assertIsNone(target_problem(BASE, "", False, transport="HTTP"))


class MessagesTest(TestCase):
	def test_every_problem_has_its_message_and_none_repeats_what_was_entered(self):
		"""A base URL or a header name may hold a secret typed into the wrong field, so no message shows it back."""
		self.assertEqual(sorted(messages.DELIVERY_TARGET_PROBLEMS), sorted(delivery.PROBLEMS))
		for code, text in messages.DELIVERY_TARGET_PROBLEMS.items():
			with self.subTest(code=code):
				self.assertNotIn("{", text)
