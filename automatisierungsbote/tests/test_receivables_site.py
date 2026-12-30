"""The receivables pack on a real ERPNext site with Forderungsbote and Versandbote, through the real engine with its
starter rules, walking the agreed German scheme of Forderungsbote's preset with invented data on fixed days of 2026.

The payment reminder is made automatically and handed to Versandbote by the dispatch rule of its action; the first
dunning letter is proposed, because its action runs by confirmation, confirmed by a person and made with the flat sum
and interest, then handed to dispatch; the second letter likewise, with the flat sum claimed once in total. A consumer
gets the consumer levels without flat sum; a customer excluded is only proposed; a partial payment between levels
lowers what the next letter claims; a decision whose case changed since is refused by Forderungsbote with its code; a
second execution finds the Dunning and the dispatch of the first; a shadow decision is certain only where the Dunning
would be made and sent; without Versandbote nothing is made; Undo cancels the Dunning and leaves its dispatch.

The levels are loaded from Forderungsbote's German preset with the dispatch rule of each level. Without both sister
apps the tests are skipped: the job without them runs `test_receivables_without_sister_apps.py`. The jobs run at once
in the test, through the engine's own enqueue; the e-mail queue is never sent."""

import json
import unittest
from decimal import Decimal
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, getdate

from automatisierungsbote import decisions, engine, receivables_rules, site_registry
from automatisierungsbote.core.recheck import OF_THE_DAY
from automatisierungsbote.guard import writing
from automatisierungsbote.packs.receivables import owners, site, starter
from automatisierungsbote.records.values import restore
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, make_user, user
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	COMPANY,
	CUSTOMER,
	GIRO,
	ITEM,
	PRICE_LIST,
	account,
	leaf,
	make,
	set_up_the_company,
	transaction,
)

setUpModule, tearDownModule = helpers.site_guard()
PLAIN = owners.plain

DECISION = "Automation Decision"
RULE = "Automation Rule"
SETTINGS = "Automation Company Settings"
CONTACT = "accounts-payable@example.com"
SENDER = "dunning@example.com"
EMAIL_ACCOUNT = "Example Dunning Letters"
TEMPLATE = "Example Dunning Letter by E-Mail"
DISPATCH_RULE = "Example Dunning by E-Mail"
"""The title of the dispatch rule; Versandbote names the rule itself."""
ON_SUBMIT = "Example Dunning on Submit"
CONSUMER = "Example Private Customer"
EXCLUDED = "Example Excluded Customer"
POSTED = "2026-02-01"
DUE = "2026-03-02"
REMINDER_DAY = "2026-03-09"
"""Level 1 is due five days after the due date, on 7 March; the sweep finds it two days later."""
FIRST_LETTER_DAY = "2026-03-25"
"""Level 2 is due fifteen days after the reminder of 9 March, the day after its deadline of 23 March."""
SECOND_LETTER_DAY = "2026-04-10"
"""Level 3 is due fifteen days after the first letter of 25 March."""
LEVELS = (
	"Zahlungserinnerung",
	"1. Mahnung",
	"1. Mahnung (Verbraucher)",
	"2. Mahnung",
	"2. Mahnung (Verbraucher)",
)


def without_rule(action) -> dict:
	"""An action of a level as one that names no dispatch rule."""
	return {**PLAIN(action), owners.RULE_FIELD: None}


def require_sister_apps() -> None:
	"""Skips the scheme on a site without Forderungsbote or Versandbote, before anything is made."""
	installed = frappe.get_installed_apps()
	if "forderungsbote" not in installed or "versandbote" not in installed:
		raise unittest.SkipTest(
			"the receivables pack makes and sends Dunnings with Forderungsbote and Versandbote"
		)


def level(title: str) -> str:
	"""The Dunning Type of a level of the German preset, which Forderungsbote titles with the company's abbreviation."""
	abbr = frappe.db.get_value("Company", COMPANY, "abbr")
	return frappe.db.get_value(
		"Dunning Type", {"dunning_type": ("in", (f"{title} ({abbr})", title)), "company": COMPANY}, "name"
	)


def customer(name: str, **values) -> str:
	return make(
		"Customer",
		name,
		{
			"customer_name": name,
			"customer_group": leaf("Customer Group"),
			"territory": leaf("Territory"),
			**values,
		},
	)


def invoice(amount: float, party: str = CUSTOMER) -> str:
	"""A submitted Sales Invoice of 1 February 2026 with one row of its payment schedule due on 2 March."""
	document = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": party,
			"posting_date": POSTED,
			"set_posting_time": 1,
			"due_date": DUE,
			"currency": "EUR",
			"conversion_rate": 1,
			"selling_price_list": PRICE_LIST,
			"plc_conversion_rate": 1,
			"ignore_pricing_rule": 1,
			"items": [{"item_code": ITEM, "qty": 1, "rate": amount, "income_account": account("Sales")}],
			"payment_schedule": [{"due_date": DUE, "invoice_portion": 100, "payment_amount": amount}],
		}
	).insert()
	document.submit()
	frappe.db.set_value("Sales Invoice", document.name, "contact_email", CONTACT)
	return document.name


def row_of(name: str) -> str:
	return frappe.db.get_value("Payment Schedule", {"parent": name}, "name")


def dunnings(name: str) -> list:
	"""The submitted Dunnings of an invoice, the earliest first, with their type, fee and interest."""
	names = frappe.get_all(
		"Overdue Payment",
		filters={"sales_invoice": name, "parenttype": "Dunning", "docstatus": 1},
		pluck="parent",
	)
	return [
		frappe.get_doc("Dunning", found)
		for found in frappe.get_all(
			"Dunning", filters={"name": ("in", names)}, pluck="name", order_by="posting_date asc"
		)
	]


def dispatches(dunning: str) -> list:
	return frappe.get_all(
		"Dispatch",
		filters={"document_type": "Dunning", "document_name": dunning},
		fields=["name", "rule", "status", "channel", "error"],
	)


def latest(subject_type: str, subject: str):
	found = frappe.get_all(
		DECISION,
		filters={"subject_type": subject_type, "subject": subject},
		pluck="name",
		order_by="generation desc",
		limit=1,
	)
	return frappe.get_doc(DECISION, found[0]) if found else None


def failed_checks(decision) -> set[str]:
	return {item["detail"] for item in json.loads(decision.reasons) if item["code"] == "check_failed"}


def check_reason(decision, name: str) -> str:
	return next(row.reason_code for row in decision.checks if row.check_name == name)


def check_detail(decision, name: str) -> str:
	return next(row.detail or "" for row in decision.checks if row.check_name == name)


def pay(name: str, amount: float, reference: str) -> None:
	"""A payment of part of the invoice on the frozen day, allocated to it."""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	payment = get_payment_entry("Sales Invoice", name, bank_account=account("Giro"))
	payment.paid_amount = payment.received_amount = amount
	payment.references[0].allocated_amount = amount
	payment.reference_no = reference
	payment.reference_date = getdate()
	payment.insert()
	payment.submit()


def rendered_print(doctype: str, name: str, **arguments) -> dict:
	"""What frappe.attach_print returns, in place of a PDF renderer, which the bench of the tests has no print styles
	for: a small PDF per document under the name Frappe gives it."""
	from io import BytesIO

	from pypdf import PdfWriter

	writer = PdfWriter()
	writer.add_blank_page(width=595, height=842)
	writer.add_metadata({"/Title": f"{doctype} {name} {arguments.get('print_format')}"})
	output = BytesIO()
	writer.write(output)
	return {"fname": pdf_name(name), "fcontent": output.getvalue()}


def pdf_name(name: str) -> str:
	return f"{name}.pdf".replace(" ", "").replace("/", "-")


def attachments(dispatch: str) -> list[str]:
	return frappe.get_all(
		"Dispatch Attachment", filters={"parent": dispatch}, pluck="file_name", order_by="idx asc"
	)


def set_up_dispatch() -> str:
	"""An outgoing e-mail account, an e-mail template and the dispatch rule every level's action names, with the print
	of the Dunning and the print of each of its invoices attached; returns the name of the rule."""
	if not frappe.db.exists("Email Account", EMAIL_ACCOUNT):
		document = frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": EMAIL_ACCOUNT,
				"email_id": SENDER,
				"enable_outgoing": 1,
				"smtp_server": "smtp.example.com",
				"smtp_port": 587,
				"awaiting_password": 1,
			}
		)
		document.flags.ignore_validate = True
		document.insert(ignore_permissions=True)
	make(
		"Email Template",
		TEMPLATE,
		{
			"name": TEMPLATE,
			"subject": "Mahnung {{ doc.name }}",
			"use_html": 1,
			"response_html": "<p>Bitte zahlen Sie {{ formatted.grand_total }}; zur Mahnung {{ doc.name }}.</p>",
		},
	)
	return (
		frappe.get_doc(
			{
				"doctype": "Dispatch Rule",
				"title": DISPATCH_RULE,
				"document_type": "Dunning",
				"event": "Manual",
				"company": COMPANY,
				"channel": "email",
				"recipient_source": "Contact of the Document",
				"sender_account": EMAIL_ACCOUNT,
				"email_template": TEMPLATE,
				"attachment_source": "Print Format",
				"linked_attachments": [
					{
						"enabled": 1,
						"table_field": "overdue_payments",
						"link_field": "sales_invoice",
						"source": "Print Format",
					}
				],
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


class SchemeTestCase(IntegrationTestCase):
	"""The company with the German levels of Forderungsbote, each action naming the dispatch rule, the pack switched
	on and the starter rules released in the mode Automatic, the first excluding one customer."""

	@classmethod
	def setUpClass(cls):
		require_sister_apps()
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		if not frappe.db.exists("Fiscal Year", {"year_start_date": "2026-01-01"}):
			frappe.get_doc(
				{
					"doctype": "Fiscal Year",
					"year": "Example 2026",
					"year_start_date": "2026-01-01",
					"year_end_date": "2026-12-31",
				}
			).insert()
		cls.rule = set_up_dispatch()
		load = frappe.get_attr("forderungsbote.dunning_levels.load_german_presets")
		load(COMPANY, account("Interest received"), dict.fromkeys(LEVELS, cls.rule))
		customer(CONSUMER, customer_type="Individual")
		customer(EXCLUDED)
		values = {
			"evaluation_enabled": 1,
			"evaluate_from": "2026-01-01",
			"automatic_allowed": 1,
			"acting_user": ACTOR,
			"receivables_enabled": 1,
			"receivables_from": "2026-01-01",
		}
		if frappe.db.exists(SETTINGS, COMPANY):
			frappe.db.set_value(SETTINGS, COMPANY, values)
		else:
			frappe.get_doc({"doctype": SETTINGS, "company": COMPANY, **values}).insert(
				ignore_permissions=True
			)
		cls.rules = {}
		with as_user(user("manager")):
			receivables_rules.load_starter_rules(COMPANY)
			for rule in starter.starter_rules():
				name = frappe.db.get_value(
					RULE, {"rule_key": rule.key("ext")}, "name", order_by="version desc"
				)
				document = frappe.get_doc(RULE, name)
				if document.docstatus == 0:
					parameters = json.loads(document.parameters)
					parameters["excluded_customers"] = [EXCLUDED]
					document.parameters = json.dumps(parameters)
					document.save()
					document.submit()
				cls.rules[rule.case] = document.name

	def setUp(self):
		self.scheduled: list[tuple] = []
		for patcher in (
			mock.patch.object(
				engine, "_enqueue_after_commit", side_effect=lambda *job: self.scheduled.append(job)
			),
			mock.patch("frappe.enqueue", side_effect=self.run_job),
			mock.patch("frappe.attach_print", side_effect=rendered_print),
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		self.use("Automatic")
		site.forget_due_cases()

	def run_job(self, method=None, *args, **kwargs):
		if method == engine.JOB:
			engine.evaluate(kwargs["subject_type"], kwargs["subject"], kwargs["generation"])

	def drain(self) -> None:
		while self.scheduled:
			engine._enqueue(*self.scheduled.pop(0))

	def use(self, mode: str) -> None:
		with writing():
			for name in self.rules.values():
				frappe.db.set_value(RULE, name, "mode", mode)

	def on(self, day: str):
		"""The day of 2026 the test stands on, ticking from ten in the morning."""
		return self.freeze_time(f"{day} 10:00:00", tick=True)

	def sweep(self) -> None:
		"""The sweep of the pack on the frozen day, with a bank row of the day before so that the bank data are
		fresh: the first evaluation of what is new, then the second look at what is due."""
		transaction(GIRO, frappe.utils.add_days(getdate(), -1), deposit=1.01, description="Example bank row")
		site.forget_due_cases()
		registry = site_registry.registry()
		engine._sweep_company(registry, COMPANY)
		self.drain()
		engine._due_company(registry, COMPANY)
		self.drain()

	def assert_interest(self, dunning, expected: list[tuple]) -> None:
		"""The interest periods of a Dunning carried by no earlier one, each with its days, rate and amount."""
		found = [
			(str(row.from_date), str(row.to_date), row.days, flt(row.rate, 2), flt(row.amount, 2))
			for row in dunning.interest_periods
			if not row.carried_from
		]
		self.assertEqual(found, expected)

	def assert_periods_add_up(self, dunning) -> None:
		"""Each period of its own is its balance at its rate for its days, Actual/365, to the cent."""
		for row in dunning.interest_periods:
			if not row.carried_from:
				expected = Decimal(str(row.outstanding)) * Decimal(str(row.rate)) * row.days / 36500
				self.assertLessEqual(abs(Decimal(str(row.amount)) - expected), Decimal("0.01"), row.as_dict())

	def remind(self, name: str):
		"""The payment reminder of the invoice, made automatically on the reminder day; returns the Dunning."""
		with self.on(REMINDER_DAY):
			self.sweep()
		(reminder,) = dunnings(name)
		return reminder

	def confirm_next(self, previous: str, day: str):
		"""The next letter after the Dunning, proposed on the day and confirmed by a person; returns the proposal
		and the new Dunning."""
		with self.on(day):
			self.sweep()
			proposal = latest("Dunning", previous)
			with as_user(user("manager")):
				decisions.confirm(proposal.name)
		proposal.reload()
		return proposal, frappe.get_doc("Dunning", proposal.result_document)


class SchemeTest(SchemeTestCase):
	def test_the_agreed_scheme_for_a_business(self):
		with self.on(POSTED):
			name = invoice(119)
		with self.on(REMINDER_DAY):
			self.sweep()
		decision = latest("Payment Schedule", row_of(name))
		self.assertEqual(
			(decision.outcome, decision.mode, decision.executed, decision.rule_key),
			("Certain", "Automatic", 1, "receivables.reminder.ext"),
			decision.reasons,
		)
		(reminder,) = dunnings(name)
		self.assertEqual(decision.result_document, reminder.name)
		self.assertEqual(
			(reminder.dunning_type, flt(reminder.dunning_fee), flt(reminder.total_interest)),
			(level("Zahlungserinnerung"), 0, 0),
		)
		self.assertEqual(getdate(reminder.payment_deadline), getdate("2026-03-23"))
		(sent,) = dispatches(reminder.name)
		self.assertEqual((sent.rule, sent.channel, sent.status), (self.rule, "email", "Queued"), sent.error)
		self.assertEqual(attachments(sent.name), [pdf_name(reminder.name), pdf_name(name)])
		self.assertTrue(
			frappe.db.exists("Email Queue", {"reference_doctype": "Dunning", "reference_name": reminder.name})
		)
		notes = frappe.get_all(
			"Comment",
			filters={"reference_doctype": DECISION, "reference_name": decision.name, "comment_type": "Info"},
			pluck="content",
		)
		self.assertTrue(any(sent.name in note for note in notes), notes)

		with self.on(FIRST_LETTER_DAY):
			self.sweep()
		proposal = latest("Dunning", reminder.name)
		self.assertEqual((proposal.outcome, proposal.executed), ("Proposal", 0), proposal.reasons)
		self.assertEqual(
			failed_checks(proposal),
			{"receivables.sent_automatically", "receivables.previous_dunning_dispatched"},
		)
		preview = restore(json.loads(proposal.preview))
		day = preview[OF_THE_DAY]
		self.assertEqual((preview["level"], preview["dunning_type"]), (2, level("1. Mahnung")))
		self.assertEqual((day["day"], day["flat_sum"]), (getdate(FIRST_LETTER_DAY), Decimal(40)))
		self.assertEqual(day["total_interest"], Decimal("0.07"))
		self.assertEqual(getdate(day["payment_deadline"]), getdate("2026-04-08"))
		self.assertEqual(len(dunnings(name)), 1)

		proposal, first = self.confirm_next(reminder.name, FIRST_LETTER_DAY)
		self.assertEqual((proposal.executed, proposal.review), (1, "Confirmed"))
		self.assertEqual(
			(first.docstatus, first.dunning_type, flt(first.dunning_fee)), (1, level("1. Mahnung"), 40)
		)
		self.assertEqual(flt(first.grand_total), flt(day["grand_total"]))
		self.assert_interest(first, [("2026-03-24", "2026-03-25", 2, 10.27, 0.07)])
		self.assertEqual([item.rule for item in dispatches(first.name)], [self.rule])

		proposal, second = self.confirm_next(first.name, SECOND_LETTER_DAY)
		self.assertEqual(proposal.executed, 1)
		# The unpaid flat sum of the first letter is claimed again, never a second one beside it.
		self.assertEqual((second.dunning_type, flt(second.dunning_fee)), (level("2. Mahnung"), 40))
		self.assertGreaterEqual(flt(second.grand_total), 119 + 40)
		self.assertLess(flt(second.grand_total), 119 + 80)
		self.assert_periods_add_up(second)
		self.assertEqual([item.rule for item in dispatches(second.name)], [self.rule])
		self.assertEqual(len(dunnings(name)), 3)

	def test_a_consumer_gets_the_consumer_levels_without_flat_sum(self):
		with self.on(POSTED):
			name = invoice(229, CONSUMER)
		reminder = self.remind(name)
		self.assertEqual(reminder.dunning_type, level("Zahlungserinnerung"))
		_proposal, first = self.confirm_next(reminder.name, FIRST_LETTER_DAY)
		self.assertEqual((first.dunning_type, flt(first.dunning_fee)), (level("1. Mahnung (Verbraucher)"), 0))
		self.assert_interest(first, [("2026-03-24", "2026-03-25", 2, 6.27, 0.08)])
		_proposal, second = self.confirm_next(first.name, SECOND_LETTER_DAY)
		self.assertEqual(
			(second.dunning_type, flt(second.dunning_fee)), (level("2. Mahnung (Verbraucher)"), 0)
		)
		self.assertEqual({flt(period.spread) for period in second.interest_periods}, {5})
		self.assert_periods_add_up(second)

	def test_a_customer_excluded_is_only_proposed_and_nothing_is_made(self):
		with self.on(POSTED):
			name = invoice(131, EXCLUDED)
		with self.on(REMINDER_DAY):
			self.sweep()
		decision = latest("Payment Schedule", row_of(name))
		self.assertEqual((decision.outcome, decision.executed), ("Proposal", 0))
		self.assertEqual(failed_checks(decision), {"receivables.customer_not_excluded"})
		self.assertEqual(dunnings(name), [])

	def test_a_partial_payment_between_levels_lowers_what_the_next_letter_claims(self):
		with self.on(POSTED):
			name = invoice(119)
		reminder = self.remind(name)
		with self.on("2026-03-15"):
			pay(name, 50, "EXAMPLE-PART-1")
		proposal, first = self.confirm_next(reminder.name, FIRST_LETTER_DAY)
		self.assertEqual(restore(json.loads(proposal.preview))["outstanding"], Decimal(69))
		self.assertEqual(flt(first.total_outstanding), 69)

	def test_a_decision_whose_case_changed_since_is_evaluated_again_and_dunned_with_the_new_figures(self):
		with self.on(POSTED):
			name = invoice(119)
		reminder = self.remind(name)
		with self.on(FIRST_LETTER_DAY):
			self.sweep()
			proposal = latest("Dunning", reminder.name)
			pay(name, 19, "EXAMPLE-PART-2")
			with as_user(user("manager")):
				decisions.confirm(proposal.name)
			proposal.reload()
			self.assertEqual(proposal.executed, 0)
			self.assertEqual(len(dunnings(name)), 1)
			self.drain()
			again = latest("Dunning", reminder.name)
			self.assertGreater(again.generation, proposal.generation)
			self.assertEqual(restore(json.loads(again.preview))["outstanding"], Decimal(100))
			with as_user(user("manager")):
				decisions.confirm(again.name)
		self.assertEqual(
			flt(
				frappe.get_doc("Dunning", latest("Dunning", reminder.name).result_document).total_outstanding
			),
			100,
		)

	def test_a_stale_refusal_of_an_automatic_execution_is_looked_at_again_and_dunned(self):
		with self.on(POSTED):
			name = invoice(119)
		make = frappe.get_attr("forderungsbote.api.make_dunning")
		refused = []

		def stale_once(*args, **kwargs):
			if not refused:
				from forderungsbote.dunning_levels import refuse

				refused.append(True)
				refuse("outstanding_changed", "What is outstanding changed.")
			return make(*args, **kwargs)

		with self.on(REMINDER_DAY), mock.patch("forderungsbote.api.make_dunning", side_effect=stale_once):
			self.sweep()
		first, again = (
			frappe.get_doc(DECISION, found)
			for found in frappe.get_all(
				DECISION,
				filters={"subject_type": "Payment Schedule", "subject": row_of(name)},
				pluck="name",
				order_by="generation asc",
			)
		)
		self.assertEqual((first.outcome, first.executed), ("Proposal", 0))
		self.assertIn("case_changed", [item["code"] for item in json.loads(first.reasons)])
		self.assertEqual((again.executed, again.generation), (1, 2))
		self.assertEqual(len(dunnings(name)), 1)

	def test_a_concurrent_change_ends_the_transaction_as_a_deadlock_does(self):
		with self.on(POSTED):
			name = invoice(119)

		def concurrent(*args, **kwargs):
			from forderungsbote.dunning_levels import refuse

			refuse("concurrent_change", "Another job dunned the case at the same moment.")

		with self.on(REMINDER_DAY):
			self.use("Proposal")
			self.sweep()
			decision = latest("Payment Schedule", row_of(name))
			with (
				mock.patch("forderungsbote.api.make_dunning", side_effect=concurrent),
				self.assertRaises(frappe.QueryDeadlockError),
			):
				site.execute(restore(json.loads(decision.preview)))

	def test_a_draft_forderungsbote_holds_back_for_a_person_waits_in_the_review_queue_with_its_sentence(self):
		for code, words in (
			("letter_outdated", "Letter Checked"),
			("letter_incomplete", "lacks a value"),
			("draft_edited", "edited by hand"),
			("draft_other_date", "another day"),
		):
			with self.subTest(code=code):
				with self.on(POSTED):
					name = invoice(119)

				def held(*args, refused=code, **kwargs):
					from forderungsbote.dunning_levels import refuse

					refuse(refused, "The draft is held back.")

				with self.on(REMINDER_DAY), mock.patch("forderungsbote.api.make_dunning", side_effect=held):
					self.sweep()
				decision = latest("Payment Schedule", row_of(name))
				self.assertEqual((decision.outcome, decision.executed), ("Proposal", 0))
				reasons = {item["code"]: item["detail"] for item in json.loads(decision.reasons)}
				self.assertIn(code, reasons["execution_failed"])
				self.assertIn(words, reasons["execution_failed"])
				self.assertEqual(dunnings(name), [])

	def test_a_confirmation_on_a_later_day_shows_the_figures_of_that_day_first(self):
		with self.on(POSTED):
			name = invoice(119)
		reminder = self.remind(name)
		with self.on(FIRST_LETTER_DAY):
			self.sweep()
		proposal = latest("Dunning", reminder.name)
		with self.on("2026-03-27"):
			with as_user(user("manager")):
				decisions.confirm(proposal.name)
			self.assertEqual(len(dunnings(name)), 1)
			self.drain()
			again = latest("Dunning", reminder.name)
			day = restore(json.loads(again.preview))[OF_THE_DAY]
			self.assertEqual((day["day"], day["total_interest"]), (getdate("2026-03-27"), Decimal("0.13")))
			with as_user(user("manager")):
				decisions.confirm(again.name)
		(_reminder, first) = dunnings(name)
		self.assertEqual(
			(getdate(first.posting_date), flt(first.total_interest)), (getdate("2026-03-27"), 0.13)
		)

	def test_a_proposal_left_open_for_five_days_keeps_one_generation(self):
		with self.on(POSTED):
			name = invoice(119)
		reminder = self.remind(name)
		transaction(GIRO, getdate("2026-04-30"), deposit=1.01, description="Example bank row")
		days = ("2026-03-25", "2026-03-26", "2026-03-27", "2026-03-28", "2026-03-29")
		for day in days:
			with self.on(day):
				site.forget_due_cases()
				engine._sweep_company(site_registry.registry(), COMPANY)
				self.drain()
				engine._due_company(site_registry.registry(), COMPANY)
				self.drain()
		generations = frappe.get_all(
			DECISION, filters={"subject_type": "Dunning", "subject": reminder.name}, pluck="generation"
		)
		self.assertEqual(generations, [1])

	def test_sending_that_raises_after_the_dunning_is_made_rolls_the_dunning_back(self):
		with self.on(POSTED):
			name = invoice(119)
		with (
			self.on(REMINDER_DAY),
			mock.patch("versandbote.api.send", autospec=True, side_effect=RuntimeError("no channel")),
		):
			self.sweep()
		decision = latest("Payment Schedule", row_of(name))
		self.assertEqual((decision.outcome, decision.executed), ("Proposal", 0))
		self.assertIn("execution_failed", [item["code"] for item in json.loads(decision.reasons)])
		self.assertEqual(dunnings(name), [])
		self.assertEqual(frappe.db.count("Overdue Payment", {"sales_invoice": name}), 0)

	def test_a_dispatch_check_that_refuses_after_the_dunning_is_made_rolls_it_back(self):
		with self.on(POSTED):
			name = invoice(119)

		def refusing(rules, doctype, name=None):
			return {rules[0]: "rule_does_not_apply"} if name else {}

		with self.on(REMINDER_DAY), mock.patch.object(owners, "rule_refusals", side_effect=refusing):
			self.sweep()
		decision = latest("Payment Schedule", row_of(name))
		self.assertEqual(decision.executed, 0)
		self.assertIn("the condition of the rule does not hold for the Dunning", decision.reasons)
		self.assertEqual(dunnings(name), [])

	def test_a_dispatch_that_ends_failed_keeps_the_dunning_and_holds_the_next_letter_for_a_person(self):
		with self.on(POSTED):
			name = invoice(119)
		with (
			self.on(REMINDER_DAY),
			mock.patch("frappe.sendmail", side_effect=RuntimeError("the mail server refuses")),
		):
			self.sweep()
		decision = latest("Payment Schedule", row_of(name))
		(reminder,) = dunnings(name)
		(sent,) = dispatches(reminder.name)
		self.assertEqual((decision.executed, sent.status), (1, "Failed"))
		states = [{"name": sent.name, "rule": sent.rule, "status": sent.status}]
		with self.on(FIRST_LETTER_DAY), mock.patch.object(owners, "dispatches", return_value=states):
			self.sweep()
		proposal = latest("Dunning", reminder.name)
		self.assertEqual(
			check_reason(proposal, "receivables.previous_dunning_dispatched"), "previous_not_sent"
		)

	def test_an_evaluation_reads_the_due_list_of_the_company_at_most_once(self):
		with self.on(POSTED):
			name = invoice(119)
		owner = owners.forderungsbote()
		with (
			self.on(REMINDER_DAY),
			mock.patch(
				"forderungsbote.api.due_reminders", autospec=True, side_effect=owner["due_reminders"]
			) as asked,
		):
			site.forget_due_cases()
			engine.evaluate("Payment Schedule", row_of(name), 1)
		whole = [call for call in asked.call_args_list if owners.PER_CASE not in call.kwargs]
		self.assertLessEqual(len(whole), 0 if owners.per_case(owner) else 1)
		self.assertLessEqual(len(asked.call_args_list), 2)

	def test_a_second_execution_finds_the_dunning_and_the_dispatch_of_the_first(self):
		with self.on(POSTED):
			name = invoice(119)
		with self.on(REMINDER_DAY):
			self.sweep()
			decision = latest("Payment Schedule", row_of(name))
			again = site.execute(restore(json.loads(decision.preview)))
		(reminder,) = dunnings(name)
		self.assertEqual((again["doctype"], again["name"]), ("Dunning", reminder.name))
		self.assertEqual(again["dispatches"], [item.name for item in dispatches(reminder.name)])
		self.assertEqual(len(dispatches(reminder.name)), 1)

	def test_undo_cancels_the_dunning_and_keeps_its_dispatch(self):
		with self.on(POSTED):
			name = invoice(119)
		reminder = self.remind(name)
		decision = latest("Payment Schedule", row_of(name))
		with as_user(user("manager")):
			decisions.undo(decision.name, "Sent by mistake")
		self.assertEqual(frappe.db.get_value("Dunning", reminder.name, "docstatus"), 2)
		self.assertEqual(len(dispatches(reminder.name)), 1)


class WhatWouldReallyHappenTest(SchemeTestCase):
	def test_a_shadow_decision_is_certain_only_where_the_dunning_would_be_made_and_sent(self):
		self.use("Shadow")
		with self.on(POSTED):
			name = invoice(119)
		with self.on(REMINDER_DAY):
			with mock.patch.object(owners, "plain", side_effect=without_rule):
				self.sweep()
			without = latest("Payment Schedule", row_of(name))
			self.sweep()
			certain = latest("Payment Schedule", row_of(name))
		self.assertEqual((without.mode, without.executed), ("Shadow", 0))
		self.assertNotEqual(without.outcome, "Certain")
		self.assertEqual(check_reason(without, "receivables.dispatch_ready"), "no_dispatch_rule")
		self.assertEqual((certain.outcome, certain.mode, certain.executed), ("Certain", "Shadow", 0))
		self.assertGreater(certain.generation, without.generation)
		self.assertEqual(dunnings(name), [])

	def test_without_versandbote_nothing_is_made(self):
		with self.on(POSTED):
			name = invoice(119)
		with (
			self.on(REMINDER_DAY),
			mock.patch.object(owners, "versandbote", return_value=None),
			mock.patch.object(owners, "dispatch_status", return_value="missing"),
		):
			self.sweep()
			decision = latest("Payment Schedule", row_of(name))
			self.assertEqual((decision.outcome, decision.executed), ("Proposal", 0))
			self.assertEqual(check_reason(decision, "receivables.dispatch_ready"), "versandbote_missing")
			with self.assertRaises(frappe.ValidationError):
				site.execute(restore(json.loads(decision.preview)))
		self.assertEqual(dunnings(name), [])

	def test_a_shadow_decision_agrees_once_a_person_makes_the_dunning(self):
		self.use("Shadow")
		with self.on(POSTED):
			name = invoice(119)
		with self.on(REMINDER_DAY):
			self.sweep()
			decision = latest("Payment Schedule", row_of(name))
			document = frappe.get_doc("Payment Schedule", row_of(name))
			preview = restore(json.loads(decision.preview))
			self.assertEqual(site.compare(document, preview).agreement.value, "pending")
			made = frappe.get_attr("forderungsbote.api.make_dunning")(
				name, [], level("Zahlungserinnerung"), submit=True
			)
			result = site.compare(document, preview)
		self.assertEqual((result.agreement.value, result.compared_with), ("agreed", ("Dunning", made)))

	def test_a_company_that_has_not_switched_the_pack_on_has_no_cases(self):
		frappe.db.set_value(SETTINGS, COMPANY, "receivables_enabled", 0)
		self.addCleanup(frappe.db.set_value, SETTINGS, COMPANY, "receivables_enabled", 1)
		with self.on(POSTED):
			name = invoice(141)
		with self.on(REMINDER_DAY):
			self.sweep()
			table = frappe.qb.DocType("Payment Schedule")
			self.assertEqual(site.due_rows(COMPANY, getdate()).select(table.name).run(), ())
		self.assertIsNone(latest("Payment Schedule", row_of(name)))

	def test_only_an_opening_invoice_without_a_schedule_is_a_case_as_a_whole(self):
		values = {
			"doctype": "Sales Invoice",
			"name": "ACC-SINV-EXAMPLE-OPENING",
			"company": COMPANY,
			"customer": CUSTOMER,
			"docstatus": 1,
			"outstanding_amount": 10,
			"due_date": DUE,
			"payment_schedule": [],
		}
		self.assertFalse(site.invoice_applies(frappe.get_doc({**values, "is_opening": "No"})))
		with mock.patch.object(site, "_is_due", return_value=True):
			self.assertTrue(site.invoice_applies(frappe.get_doc({**values, "is_opening": "Yes"})))


class DescribedInterfaceTest(SchemeTestCase):
	"""A sister app counts as present only when its `api.describe()` names the interface number the pack speaks and
	every function the pack calls."""

	def test_describe_decides_presence_and_version(self):
		names = sorted(owners.CLAIMS_FUNCTIONS)
		number = owners.INTERFACES["forderungsbote"]
		for described, present in (
			({"interface": number, "functions": names}, True),
			({"interface": number + 1, "functions": names}, False),
			({"interface": number, "functions": names[1:]}, False),
			({}, False),
			(None, False),
		):
			with (
				self.subTest(described=described),
				mock.patch.object(owners, "_described", return_value=described),
			):
				self.assertEqual(owners.forderungsbote() is not None, present)
		self.assertIsNotNone(owners.forderungsbote())
		with mock.patch.object(owners, "_described", return_value=None):
			self.assertIsNone(owners.versandbote())
			self.assertEqual(owners.dispatch_status(), "other_interface")
		self.assertEqual((owners.claims_status(), owners.dispatch_status()), ("present", "present"))
		with mock.patch.object(
			owners, "_described", return_value={"interface": number + 1, "functions": names}
		):
			self.assertEqual(owners.claims_status(), "other_interface")

	def test_the_actions_of_a_level_come_from_dunning_level(self):
		(action,) = owners.level_actions(owners.forderungsbote(), level("Zahlungserinnerung"))
		self.assertEqual(
			(action["action"], action["execution"], action["dispatch_rule"]),
			("Send by E-Mail", "Automatic", self.rule),
		)
		self.assertEqual(owners.level_actions({"dunning_level": lambda dunning_type: None}, "x"), [])

	def test_an_unknown_rule_is_refused_as_rule_unknown_and_sends_nothing_by_itself(self):
		self.assertEqual(owners.rule_refusals(["gone"], "Dunning"), {"gone": "rule_unknown"})
		self.assertEqual(owners.rules_sending_by_itself("gone"), [])
		self.assertIsNone(owners.rule_title("gone"))

	def test_the_print_format_of_an_action_is_passed_to_versandbote_with_the_rule(self):
		from types import SimpleNamespace

		with self.on(POSTED):
			name = invoice(119)
		with self.on(REMINDER_DAY):
			self.use("Proposal")
			self.sweep()
			preview = restore(json.loads(latest("Payment Schedule", row_of(name)).preview))
			action = owners.level_actions(owners.forderungsbote(), preview["dunning_type"])[0]
			with (
				mock.patch.object(owners, "rule_refusals", return_value={}),
				mock.patch.object(owners, "rule_title", return_value=None),
				mock.patch(
					"versandbote.api.send",
					autospec=True,
					side_effect=lambda *args, **kwargs: SimpleNamespace(name="DSP-EXAMPLE", status="Queued"),
				) as sent,
			):
				site.execute(preview)
		self.assertEqual(sent.call_args.kwargs.get("print_format"), action["print_format"])
		self.assertTrue(action["print_format"])

	def test_check_rule_is_asked_where_versandbote_offers_it(self):
		offered = {owners.RULE_CHECK: lambda rule, doctype, name=None: "rule_disabled"}
		with mock.patch.object(owners, "_offered", return_value=offered):
			self.assertEqual(owners.rule_refusals([self.rule], "Dunning"), {self.rule: "rule_disabled"})
		with mock.patch.object(owners, "_offered", return_value=None):
			self.assertEqual(owners.rule_refusals([self.rule], "Dunning"), {})


class RulesOfVersandboteTest(SchemeTestCase):
	"""The dispatch rules a level names, as Versandbote judges them: a rule that sends every Dunning by itself when it
	is submitted would send the Dunning a second time beside the pack, or without the decision of its level, so
	nothing is made; the titles of the rules are read by whoever reads the Dunnings."""

	def rule_on_submit(self) -> str:
		"""A rule of the company that sends every Dunning by itself when it is submitted, disabled after the test."""
		name = (
			frappe.get_doc(
				{
					"doctype": "Dispatch Rule",
					"title": ON_SUBMIT,
					"document_type": "Dunning",
					"event": "Submit",
					"company": COMPANY,
					"channel": "email",
					"recipient_source": "Contact of the Document",
					"sender_account": EMAIL_ACCOUNT,
					"email_template": TEMPLATE,
					"attachment_source": "None",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		self.addCleanup(frappe.db.set_value, "Dispatch Rule", name, "disabled", 1)
		return name

	def test_a_rule_that_sends_every_dunning_on_submit_keeps_the_pack_from_sending_it_twice(self):
		with self.on(POSTED):
			name = invoice(119)
		other = self.rule_on_submit()
		self.assertEqual(owners.rules_sending_by_itself(self.rule), [{"name": other, "title": ON_SUBMIT}])
		with self.on(REMINDER_DAY):
			self.sweep()
			decision = latest("Payment Schedule", row_of(name))
			self.assertEqual(decision.executed, 0)
			self.assertEqual(check_reason(decision, "receivables.dispatch_ready"), "dispatch_refused")
			self.assertEqual(
				check_detail(decision, "receivables.dispatch_ready"),
				f"{self.rule}: another_rule_sends_by_itself",
			)
			with self.assertRaises(frappe.ValidationError) as refused:
				site.execute(restore(json.loads(decision.preview)))
		self.assertIn(ON_SUBMIT, str(refused.exception))
		self.assertEqual(dunnings(name), [])
		self.assertFalse(frappe.db.exists("Dispatch", {"document_type": "Dunning", "rule": other}))

	def test_a_run_under_a_user_who_may_not_read_the_dunning_still_names_the_rule_that_sends_by_itself(self):
		with self.on(POSTED):
			name = invoice(119)
		reminder = self.remind(name)
		other = self.rule_on_submit()
		restricted = make_user("automatisierungsbote-other-customer@example.com", ["Accounts User"])
		permission = frappe.get_doc(
			{"doctype": "User Permission", "user": restricted, "allow": "Customer", "for_value": CONSUMER}
		).insert(ignore_permissions=True)
		self.addCleanup(
			frappe.delete_doc, "User Permission", permission.name, ignore_permissions=True, force=True
		)
		with as_user(restricted):
			self.assertFalse(frappe.has_permission("Dunning", "read", reminder.name))
			self.assertEqual(
				owners.rules_sending_by_itself(self.rule, "Dunning", reminder.name),
				[{"name": other, "title": ON_SUBMIT}],
			)
			self.assertIn(
				ON_SUBMIT,
				site._refused(self.rule, "another_rule_sends_by_itself", DISPATCH_RULE, reminder.name),
			)

	def test_a_level_whose_rule_sends_on_submit_is_not_made(self):
		with self.on(POSTED):
			name = invoice(119)
		frappe.db.set_value("Dispatch Rule", self.rule, "event", "Submit")
		self.addCleanup(frappe.db.set_value, "Dispatch Rule", self.rule, "event", "Manual")
		with self.on(REMINDER_DAY):
			self.sweep()
			decision = latest("Payment Schedule", row_of(name))
			self.assertEqual(decision.executed, 0)
			self.assertEqual(
				check_detail(decision, "receivables.dispatch_ready"), f"{self.rule}: rule_sends_by_itself"
			)
			with self.assertRaises(frappe.ValidationError):
				site.execute(restore(json.loads(decision.preview)))
		self.assertEqual(dunnings(name), [])
		self.assertEqual(frappe.db.count("Dispatch", {"document_type": "Dunning", "rule": self.rule}), 0)

	def test_an_accounts_user_reads_the_title_of_the_rule(self):
		with as_user(user("accounts_user")):
			self.assertEqual(owners.rule_title(self.rule), DISPATCH_RULE)
			self.assertIn(
				{"value": self.rule, "label": DISPATCH_RULE},
				owners.rule_options(level("Zahlungserinnerung")),
			)

	def test_an_action_without_a_rule_is_refused_with_the_rules_that_could_send_it(self):
		with self.on(POSTED):
			name = invoice(119)
		with self.on(REMINDER_DAY), mock.patch.object(owners, "plain", side_effect=without_rule):
			self.use("Proposal")
			self.sweep()
			decision = latest("Payment Schedule", row_of(name))
			with self.assertRaises(frappe.ValidationError) as refused:
				site.execute(restore(json.loads(decision.preview)))
		self.assertIn(DISPATCH_RULE, str(refused.exception))
		self.assertEqual(dunnings(name), [])
