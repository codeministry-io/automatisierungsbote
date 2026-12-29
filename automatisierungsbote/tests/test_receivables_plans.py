"""The reminder of the receivables pack as a preview: what is sent to whom with which texts, the defaults of each
level in German and English, the parameters of the rule, and how a person reads it."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import Formatter, Link, Money, ProposalView, Reference, render
from automatisierungsbote.core.registry import ParameterType
from automatisierungsbote.packs.receivables import facts as keys
from automatisierungsbote.packs.receivables import plans

FACTS = {
	keys.INVOICE: "ACC-SINV-2027-00042",
	keys.CUSTOMER: "Example Customer",
	keys.STATE: keys.OPEN,
	keys.OUTSTANDING: Decimal("119.00"),
	keys.CURRENCY: "EUR",
	keys.DUE_DATE: date(2027, 2, 20),
	keys.LEVEL: 0,
	keys.LATER_REMINDER: False,
	keys.RECIPIENT: "ap@example.com",
	keys.LANGUAGE: "de",
	keys.MODES: "[]",
	keys.DEFAULT_TYPE: "Example Reminder",
	keys.BANK_DATE: date(2027, 2, 27),
	keys.BANK_AGE: 2,
	keys.POSSIBLE_PAYMENT_NAMES: "",
}
RULE = {"rule": {"key": "receivables.reminder.ext", "version": 1, "company": "Example Trading GmbH"}}


class BuildTest(TestCase):
	def test_the_preview_of_a_first_reminder_with_the_defaults(self):
		preview = plans.build(FACTS, RULE)
		self.assertEqual(
			preview,
			{
				"invoice": "ACC-SINV-2027-00042",
				"customer": "Example Customer",
				"reminder": None,
				"level": 1,
				"invoice_state": "open",
				"outstanding": Decimal("119.00"),
				"currency": "EUR",
				"due_date": date(2027, 2, 20),
				"first_reminder_date": None,
				"later_reminder": False,
				"recipient": "ap@example.com",
				"bcc": [],
				"sender": "",
				"dunning_type": "Example Reminder",
				"attach_invoice": False,
				"payment_days": 14,
				"interest_from_due_date": False,
				"language": "de",
				"subject": plans.SUBJECTS[("de", 1)],
				"message": plans.MESSAGES[("de", 1)],
				"company": "Example Trading GmbH",
				"bank_data_date": date(2027, 2, 27),
				"bank_days": 3,
				"bank_data_fresh": True,
				"possible_payments": "",
				"modes_of_payment": "[]",
				"collected_modes": [],
				"excluded_customers": [],
			},
		)

	def test_the_parameters_of_the_rule(self):
		preview = plans.build(
			{**FACTS, keys.LEVEL: 1, keys.LANGUAGE: "en-GB", keys.LAST_REMINDER: "DUNN-02-27-00001"},
			{
				**RULE,
				"dunning_type": " Example Dunning ",
				"email_account": "Example Reminders",
				"bcc": "office@example.com; boss@example.com,",
				"attach_invoice": True,
				"payment_days": Decimal(10),
				"interest_from_due_date": True,
				"subject": "Invoice {invoice}",
				"message": "Line one\\nLine two",
				"bank_days": 1,
				"collected_modes": ["Example Direct Debit", 3],
				"excluded_customers": "Example Customer",
			},
		)
		self.assertEqual(
			{key: preview[key] for key in ("level", "reminder", "language", "dunning_type", "sender", "bcc")},
			{
				"level": 2,
				"reminder": "DUNN-02-27-00001",
				"language": "en",
				"dunning_type": "Example Dunning",
				"sender": "Example Reminders",
				"bcc": ["office@example.com", "boss@example.com"],
			},
		)
		self.assertEqual(
			(preview["attach_invoice"], preview["payment_days"], preview["interest_from_due_date"]),
			(True, 10, True),
		)
		self.assertEqual(
			(preview["subject"], preview["message"]), ("Invoice {invoice}", "Line one\nLine two")
		)
		self.assertEqual((preview["bank_days"], preview["bank_data_fresh"]), (1, False))
		self.assertEqual(
			(preview["collected_modes"], preview["excluded_customers"]), (["Example Direct Debit"], [])
		)

	def test_what_is_not_known_or_not_valid_falls_back(self):
		preview = plans.build(
			{keys.LEVEL: True, keys.MODES: 3, keys.BANK_AGE: True},
			{"payment_days": Decimal("2.5"), "bank_days": -1, "rule": "x"},
		)
		self.assertEqual((preview["level"], preview["company"], preview["dunning_type"]), (None, None, ""))
		self.assertEqual((preview["payment_days"], preview["bank_days"]), (14, 3))
		self.assertEqual((preview["modes_of_payment"], preview["bank_data_fresh"]), (None, False))
		self.assertEqual(preview["subject"], plans.SUBJECTS[("en", 1)])
		self.assertEqual(plans.build({}, {"payment_days": True})["payment_days"], 14)

	def test_nothing_in_the_preview_changes_from_one_day_to_the_next(self):
		later = plans.build({**FACTS, keys.DAYS_OVERDUE: 12, keys.BANK_AGE: 3}, RULE)
		self.assertEqual(plans.build({**FACTS, keys.DAYS_OVERDUE: 11, keys.BANK_AGE: 2}, RULE), later)


class TextsTest(TestCase):
	def test_every_level_has_its_texts_in_both_languages_and_the_last_ones_go_on(self):
		for language in (plans.GERMAN, plans.ENGLISH):
			for level in (1, 2, 3):
				subject, message = plans.default_texts(language, level)
				self.assertIn("{invoice}", subject)
				self.assertIn("{deadline}", message)
			self.assertEqual(plans.default_texts(language, 7), plans.default_texts(language, 3))
			self.assertEqual(plans.default_texts(language, 0), plans.default_texts(language, 1))

	def test_the_first_reminder_asks_to_pay_the_amount_by_a_date(self):
		for language in (plans.GERMAN, plans.ENGLISH):
			_subject, message = plans.default_texts(language, 1)
			for placeholder in ("{invoice}", "{outstanding}", "{deadline}", "{due_date}"):
				self.assertIn(placeholder, message)
			self.assertNotIn("{total}", message)
		self.assertIn("bis zum {deadline}", plans.MESSAGES[("de", 1)])
		self.assertIn("by {deadline}", plans.MESSAGES[("en", 1)])

	def test_the_later_levels_name_the_total_with_the_charges(self):
		for key, message in plans.MESSAGES.items():
			if key[1] > 1:
				self.assertIn("{total}", message)

	def test_a_text_is_filled_and_keeps_what_it_does_not_know(self):
		self.assertEqual(
			plans.render("{invoice} by {deadline} {other}", {"invoice": "A", "deadline": 3}), "A by 3 {other}"
		)

	def test_amounts_and_dates_as_the_letter_writes_them(self):
		self.assertEqual(plans.amount_text(Decimal("1234.5"), "EUR", "de"), "1.234,50 EUR")
		self.assertEqual(plans.amount_text(Decimal("1234.5"), "EUR", "en"), "1,234.50 EUR")
		self.assertEqual(plans.date_text(date(2027, 3, 15), "de"), "15.03.2027")
		self.assertEqual(plans.date_text(date(2027, 3, 15), "en"), "2027-03-15")

	def test_the_language_of_an_invoice(self):
		self.assertEqual(
			[plans.language_of(code) for code in ("de", "DE-at", "en", "", None)],
			["de", "de", "en", "en", "en"],
		)

	def test_the_addresses_of_a_text(self):
		self.assertEqual(
			plans.addresses(" a@example.com ;b@example.com,, "), ["a@example.com", "b@example.com"]
		)
		self.assertEqual(plans.addresses(None), [])


class ParametersTest(TestCase):
	def test_the_parameters_a_form_edits(self):
		self.assertEqual(
			[(item.key, item.type) for item in plans.PARAMETERS],
			[
				("dunning_type", ParameterType.LINK),
				("payment_days", ParameterType.NUMBER),
				("interest_from_due_date", ParameterType.CHECK),
				("email_account", ParameterType.LINK),
				("bcc", ParameterType.TEXT),
				("attach_invoice", ParameterType.CHECK),
				("subject", ParameterType.TEXT),
				("message", ParameterType.TEXT),
				("bank_days", ParameterType.NUMBER),
				("collected_modes", ParameterType.LINKS),
				("excluded_customers", ParameterType.LINKS),
			],
		)
		texts = {item.key: item for item in plans.PARAMETERS}
		self.assertEqual(texts["subject"].placeholders, plans.PLACEHOLDERS)
		self.assertEqual(texts["dunning_type"].document_type, "Dunning Type")


class DescribeTest(TestCase):
	def formatter(self) -> Formatter:
		return Formatter()

	def test_a_person_reads_what_is_sent_to_whom(self):
		view = plans.describe(plans.build(FACTS, {**RULE, "bcc": "office@example.com"}))
		self.assertIsInstance(view, ProposalView)
		self.assertEqual(view.headline.values["invoice"], Link("Sales Invoice", "ACC-SINV-2027-00042"))
		self.assertEqual(
			render(view.headline, self.formatter()),
			"Send reminder level 1 for ACC-SINV-2027-00042 to ap@example.com",
		)
		rows = {row.label: row.value for row in view.voucher.rows}
		self.assertEqual(
			rows["Customer to remind"], Reference("Example Customer", (("Customer", "name"),), titled=True)
		)
		self.assertEqual(rows["Outstanding amount"], Money(Decimal("119.00"), "EUR"))
		self.assertEqual((rows["Recipient"], rows["Blind copy to"]), ("ap@example.com", "office@example.com"))
		self.assertEqual(rows["Dunning Type to use"], "Example Reminder")
		self.assertEqual(view.voucher.remark, plans.SUBJECTS[("de", 1)])
		self.assertEqual([item.text for item in view.why], [plans.NOT_RECALLED])
		self.assertEqual(view.why_states, ("info",))

	def test_a_preview_without_values_is_shown_all_the_same(self):
		view = plans.describe({"interest_from_due_date": True, "attach_invoice": True})
		rows = {row.label: row.value for row in view.voucher.rows}
		self.assertEqual((rows["Customer to remind"], rows["Outstanding amount"]), ("", ""))
		self.assertEqual(rows["Interest runs from"].text, "the due date")
		self.assertEqual(rows["Invoice copy attached"].text, "Yes")
		self.assertEqual(rows["Sender of the e-mail"].text, "Default outgoing account of the site")
		self.assertIsNone(view.voucher.remark)
		self.assertEqual(view.headline.values["invoice"], "")
		money = plans.describe({"outstanding": Decimal(5), "currency": 3}).voucher.rows[1].value
		self.assertEqual(money, Money(Decimal(5), None))
