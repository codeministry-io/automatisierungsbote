"""The reminder of the receivables pack as a preview: what is sent to whom with which texts, the charges the Dunning is
expected to claim, the texts as they read before sending, the defaults of each level in German and English, the
parameters of the rule, and how a person reads the reminder and its case."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import (
	DocumentView,
	Formatter,
	Link,
	Money,
	ProposalView,
	Reference,
	Sentence,
	render,
)
from automatisierungsbote.core.registry import ParameterType
from automatisierungsbote.packs.receivables import facts as keys
from automatisierungsbote.packs.receivables import plans
from automatisierungsbote.packs.receivables.facts import Credit, DunningType, credits_text, types_text

TYPES = types_text(
	{
		"Example Reminder": DunningType(Decimal(0), Decimal(0)),
		"Example Dunning": DunningType(Decimal(40), Decimal(9)),
	}
)
FACTS = {
	keys.INVOICE: "ACC-SINV-2027-00042",
	keys.ROWS: '["ps-1"]',
	keys.CUSTOMER: "Example Customer",
	keys.CUSTOMER_NAME: "Example Customer Ltd",
	keys.CUSTOMER_TYPE: "Company",
	keys.CUSTOMER_DISABLED: False,
	keys.STATE: keys.OPEN,
	keys.OUTSTANDING: Decimal("119.00"),
	keys.CURRENCY: "EUR",
	keys.DUE_DATE: date(2027, 2, 20),
	keys.DAYS_OVERDUE: 9,
	keys.LEVEL: 0,
	keys.LATER_REMINDER: False,
	keys.RECIPIENT: "ap@example.com",
	keys.LANGUAGE: "de",
	keys.MODES: "[]",
	keys.DEFAULT_TYPE: "Example Reminder",
	keys.DUNNING_TYPES: TYPES,
	keys.FLAT_SUM_CLAIMED: Decimal(0),
	keys.FLAT_SUM_PAID: Decimal(0),
	keys.FLAT_SUM_OTHER_ROWS: Decimal(0),
	keys.BANK_DATE: date(2027, 2, 27),
	keys.BANK_AGE: 2,
	keys.POSSIBLE_PAYMENT_NAMES: "",
}
RULE = {"rule": {"key": "receivables.reminder.ext", "version": 1, "company": "Example Trading GmbH"}}
SECOND = {
	**FACTS,
	keys.LEVEL: 1,
	keys.LANGUAGE: "en",
	keys.LAST_REMINDER: "DUNN-02-27-00001",
	keys.FIRST_REMINDER_DATE: date(2027, 2, 25),
}


class BuildTest(TestCase):
	def test_the_preview_of_a_first_reminder_with_the_defaults(self):
		preview = plans.build(FACTS, RULE)
		self.assertEqual(
			preview,
			{
				"invoice": "ACC-SINV-2027-00042",
				"rows": ["ps-1"],
				"customer": "Example Customer",
				"customer_name": "Example Customer Ltd",
				"customer_type": "Company",
				"customer_disabled": False,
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
				"within_automatic_days": True,
				"flat_sum": Decimal(0),
				"interest_rate": Decimal(0),
				"interest_start": None,
				"charges_claimed": False,
				"subject_shown": "Zahlungserinnerung zur Rechnung ACC-SINV-2027-00042",
				"message_shown": preview["message_shown"],
			},
		)
		self.assertIn("119,00 EUR bis zum Versanddatum + 14 Tage", preview["message_shown"])
		self.assertIn("fällig am 20.02.2027", preview["message_shown"])
		self.assertNotIn("{", preview["message_shown"])

	def test_a_later_level_shows_the_flat_sum_the_interest_and_the_total(self):
		preview = plans.build(SECOND, {**RULE, "dunning_type": "Example Dunning"})
		self.assertEqual(
			(preview["level"], preview["flat_sum"], preview["interest_rate"], preview["interest_start"]),
			(2, Decimal(40), Decimal(9), date(2027, 2, 25)),
		)
		self.assertIs(preview["charges_claimed"], True)
		self.assertIn("159.00 EUR plus interest", preview["message_shown"])
		self.assertIn("by date of sending + 14 days", preview["message_shown"])

	def test_a_flat_sum_claimed_and_partly_paid_before_is_shown_in_its_rest(self):
		facts = {**SECOND, keys.FLAT_SUM_CLAIMED: Decimal(40), keys.FLAT_SUM_PAID: Decimal(15)}
		self.assertEqual(
			plans.build(facts, {**RULE, "dunning_type": "Example Dunning"})["flat_sum"], Decimal(25)
		)

	def test_interest_from_the_due_date_and_an_unknown_type(self):
		preview = plans.build(SECOND, {**RULE, "dunning_type": "Unknown", "interest_from_due_date": True})
		self.assertEqual((preview["flat_sum"], preview["interest_rate"]), (Decimal(0), Decimal(0)))
		self.assertIsNone(preview["interest_start"])
		self.assertIs(preview["charges_claimed"], False)
		self.assertIn("119.00 EUR", preview["message_shown"])

	def test_the_parameters_of_the_rule(self):
		preview = plans.build(
			{**SECOND, keys.LANGUAGE: "en-GB", keys.DAYS_OVERDUE: 61},
			{
				**RULE,
				"dunning_type": " Example Dunning ",
				"email_account": "Example Reminders",
				"bcc": "office@example.com; boss@example.com,",
				"attach_invoice": True,
				"payment_days": Decimal(10),
				"subject": "Invoice {invoice}",
				"message": "Line one\\nLine two {total}",
				"bank_days": 1,
				"collected_modes": ["Example Direct Debit", 3],
				"excluded_customers": "Example Customer",
				"max_automatic_days": 60,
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
		self.assertEqual((preview["attach_invoice"], preview["payment_days"]), (True, 10))
		self.assertEqual(
			(preview["subject"], preview["message"]), ("Invoice {invoice}", "Line one\nLine two {total}")
		)
		self.assertEqual(preview["message_shown"], "Line one\nLine two 159.00 EUR plus interest")
		self.assertEqual((preview["bank_days"], preview["bank_data_fresh"]), (1, False))
		self.assertEqual(
			(preview["collected_modes"], preview["excluded_customers"]), (["Example Direct Debit"], [])
		)
		self.assertIs(preview["within_automatic_days"], False)

	def test_what_is_not_known_or_not_valid_falls_back(self):
		preview = plans.build(
			{keys.LEVEL: True, keys.MODES: 3, keys.BANK_AGE: True, keys.ROWS: "not json"},
			{"payment_days": Decimal("2.5"), "bank_days": -1, "rule": "x", "max_automatic_days": 5},
		)
		self.assertEqual((preview["level"], preview["company"], preview["dunning_type"]), (None, None, ""))
		self.assertEqual((preview["payment_days"], preview["bank_days"]), (14, 3))
		self.assertEqual((preview["modes_of_payment"], preview["bank_data_fresh"]), (None, False))
		self.assertEqual((preview["rows"], preview["within_automatic_days"]), ([], False))
		self.assertEqual(preview["subject"], plans.SUBJECTS[("en", 1)])
		self.assertEqual(preview["subject_shown"], "Payment reminder for invoice ")
		self.assertEqual(plans.build({}, {"payment_days": True})["payment_days"], 14)
		self.assertEqual(plans.build({keys.ROWS: '{"a": 1}'}, {})["rows"], [])

	def test_nothing_in_the_preview_changes_from_one_day_to_the_next(self):
		later = plans.build({**FACTS, keys.DAYS_OVERDUE: 12, keys.BANK_AGE: 3}, RULE)
		self.assertEqual(plans.build({**FACTS, keys.DAYS_OVERDUE: 11, keys.BANK_AGE: 2}, RULE), later)


class CreditsShownTest(TestCase):
	CREDITS = credits_text(
		[
			Credit("ACC-PAY-2027-00001", Decimal("18.18"), date(2027, 2, 1)),
			Credit("ACC-JV-2025-00007", Decimal("0.01"), date(2025, 3, 4)),
			Credit("ACC-SINV-2027-00009", Decimal("4.99"), date(2027, 1, 9)),
		]
	)

	def test_a_credit_counts_with_its_amount_and_date_and_a_small_one_does_not(self):
		preview = plans.build({**FACTS, keys.POSSIBLE_PAYMENT_NAMES: self.CREDITS}, RULE)
		self.assertEqual(preview["possible_payments"], "ACC-PAY-2027-00001 (18.18, 2027-02-01)")

	def test_the_rule_sets_what_is_ignored(self):
		preview = plans.build(
			{**FACTS, keys.POSSIBLE_PAYMENT_NAMES: self.CREDITS}, {**RULE, "ignored_credit": Decimal(20)}
		)
		self.assertEqual(preview["possible_payments"], "")
		every = plans.build(
			{**FACTS, keys.POSSIBLE_PAYMENT_NAMES: self.CREDITS}, {**RULE, "ignored_credit": 0}
		)
		self.assertEqual(every["possible_payments"].count("("), 3)
		for wrong in (True, -1, "5"):
			with self.subTest(wrong=wrong):
				found = plans.build(
					{**FACTS, keys.POSSIBLE_PAYMENT_NAMES: self.CREDITS}, {**RULE, "ignored_credit": wrong}
				)
				self.assertEqual(found["possible_payments"], "ACC-PAY-2027-00001 (18.18, 2027-02-01)")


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

	def test_the_shown_texts_of_an_unknown_language_are_english(self):
		subject, message = plans.shown_texts(
			{"language": "fr", "subject": "{deadline}", "message": "{total}", "payment_days": 7}
		)
		self.assertEqual((subject, message), ("date of sending + 7 days", "{total}"))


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
				("ignored_credit", ParameterType.NUMBER),
				("max_automatic_days", ParameterType.NUMBER),
			],
		)
		texts = {item.key: item for item in plans.PARAMETERS}
		self.assertEqual(texts["subject"].placeholders, plans.PLACEHOLDERS)
		self.assertEqual(texts["dunning_type"].document_type, "Dunning Type")


class DescribeTest(TestCase):
	def test_a_person_reads_what_is_sent_to_whom_and_what_the_customer_is_asked_for(self):
		view = plans.describe(
			plans.build(SECOND, {**RULE, "bcc": "office@example.com", "dunning_type": "Example Dunning"})
		)
		self.assertIsInstance(view, ProposalView)
		self.assertEqual(view.headline.values["invoice"], Link("Sales Invoice", "ACC-SINV-2027-00042"))
		self.assertEqual(
			render(view.headline, Formatter()),
			"Send reminder level 2 for ACC-SINV-2027-00042 to ap@example.com",
		)
		rows = {row.label: row.value for row in view.voucher.rows}
		self.assertEqual(
			rows["Customer to remind"], Reference("Example Customer", (("Customer", "name"),), titled=True)
		)
		self.assertEqual(rows["Outstanding amount"], Money(Decimal("119.00"), "EUR"))
		self.assertEqual(rows["Flat sum"], Money(Decimal(40), "EUR"))
		self.assertEqual(
			rows["Interest runs from"], Sentence("the day after {day}", {"day": date(2027, 2, 25)})
		)
		self.assertEqual(rows["Interest rate per year"], Decimal(9))
		self.assertEqual(rows["Interest per day, rounded to the cent"], Money(Decimal("0.03"), "EUR"))
		self.assertEqual(rows["Total without interest"], Money(Decimal("159.00"), "EUR"))
		self.assertEqual((rows["Recipient"], rows["Blind copy to"]), ("ap@example.com", "office@example.com"))
		self.assertEqual(rows["Dunning Type to use"], "Example Dunning")
		self.assertEqual(rows["Subject of the e-mail"], "First reminder for invoice ACC-SINV-2027-00042")
		self.assertNotIn("{", rows["Text of the e-mail"])
		self.assertEqual([item.text for item in view.why], [plans.NOT_RECALLED, plans.INTEREST_NOTE])
		self.assertEqual(view.why_states, ("info", "info"))

	def test_a_preview_without_values_is_shown_all_the_same(self):
		view = plans.describe({"interest_from_due_date": True, "attach_invoice": True})
		rows = {row.label: row.value for row in view.voucher.rows}
		self.assertEqual((rows["Customer to remind"], rows["Outstanding amount"]), ("", ""))
		self.assertEqual(
			(rows["Interest per day, rounded to the cent"], rows["Total without interest"]), ("", "")
		)
		self.assertEqual(rows["Interest runs from"].text, "the due date")
		self.assertEqual(rows["Invoice copy attached"].text, "Yes")
		self.assertEqual(rows["Sender of the e-mail"].text, "Default outgoing account of the site")
		self.assertIsNone(view.voucher.remark)
		self.assertEqual(view.headline.values["invoice"], "")
		first = {row.label: row.value for row in plans.describe({"interest_rate": Decimal(0)}).voucher.rows}
		self.assertEqual(first["Interest runs from"].text, "no interest: this is the first reminder")
		money = (
			plans.describe({"outstanding": Decimal(5), "currency": 3, "interest_rate": "x"})
			.voucher.rows[1]
			.value
		)
		self.assertEqual(money, Money(Decimal(5), None))


class CaseViewTest(TestCase):
	def test_an_instalment_is_read_by_its_invoice_and_due_date(self):
		view = plans.describe_case(FACTS)
		self.assertIsInstance(view, DocumentView)
		self.assertEqual(
			view.headline,
			Sentence(
				"Invoice {invoice}, due {due_date}",
				{"invoice": Link("Sales Invoice", "ACC-SINV-2027-00042"), "due_date": date(2027, 2, 20)},
			),
		)
		self.assertIn("Days since the latest reminder", view.unknown)
		self.assertEqual(view.summary.amount, Decimal("119.00"))

	def test_a_reminder_is_read_by_its_invoice_and_the_reminder(self):
		view = plans.describe_case({keys.LAST_REMINDER: "DUNN-02-27-00001"})
		self.assertEqual(
			view.headline,
			Sentence(
				"Invoice {invoice}, reminder {reminder}",
				{"invoice": "", "reminder": Link("Dunning", "DUNN-02-27-00001")},
			),
		)
