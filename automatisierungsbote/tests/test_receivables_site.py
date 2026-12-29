"""The receivables pack on a real ERPNext site, through the real engine with its starter rules.

An overdue instalment is found by the sweep and reminded automatically with an e-mail queued that carries the Dunning
and a copy of the invoice, and once it is paid no further level follows; each instalment of an invoice has its own
first reminder; the later levels claim the flat sum once, also when it was partly paid, and interest from the day
after the first reminder, or from the due date where the rule says so; a cancelled reminder is followed by a new first
one; an invoice in another currency claims the flat sum in the currency of the company; a person confirms a proposal
and undoes it; a switched-off company sends nothing; and every check keeps a reminder from going out on its own where
it must. The level-1 scenario also runs as an acting user who has exactly the permissions the pack needs.

Every name, address and amount is invented; days are counted from today, and a test moves the date of a reminder back
to stand for the days that pass. The jobs run at once in the test, through the engine's own enqueue; the e-mail queue
is never sent."""

import json
from dataclasses import replace
from decimal import Decimal
from typing import ClassVar
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, getdate, today

from automatisierungsbote import decisions, engine, receivables_rules, site_registry
from automatisierungsbote.guard import writing
from automatisierungsbote.packs.receivables import site, starter
from automatisierungsbote.records.values import restore
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	COMPANY,
	CUSTOMER,
	GIRO,
	ITEM,
	PRICE_LIST,
	SAVINGS,
	account,
	leaf,
	make,
	set_up_the_company,
	transaction,
)

setUpModule, tearDownModule = helpers.site_guard()

DECISION = "Automation Decision"
RULE = "Automation Rule"
SETTINGS = "Automation Company Settings"
PLAIN_TYPE = "Example Reminder Without Charges"
CHARGED_TYPE = "Example Dunning With Charges"
FLAT_SUM = 40
RATE = 9.0
CONTACT = "accounts-payable@example.com"
SENDER = "reminders@example.com"
EXCLUDED = "Example Excluded Customer"
PAUSED = "Example Paused Customer"
PRIVATE = "Example Private Customer"
DIRECT_DEBIT = "Example Direct Debit"
NARROW_ROLE = "Example Reminder Sender"
NARROW_USER = "automatisierungsbote-reminder-sender@example.com"
NARROW_RIGHTS = {
	"Dunning": ("read", "write", "create", "submit", "cancel", "email", "print"),
	"Sales Invoice": ("read", "email", "print"),
	"Customer": ("read",),
	"Account": ("read",),
}
"""What the acting user needs for the pack, besides the role of the engine (docs/en/receivables.md)."""


def days(count: int):
	return getdate(add_days(today(), count))


def dunning_type(title: str, fee: float, rate: float) -> str:
	"""A Dunning Type of the company; ERPNext names it after its title and the company."""
	found = frappe.db.get_value("Dunning Type", {"dunning_type": title, "company": COMPANY}, "name")
	if found:
		return found
	return (
		frappe.get_doc(
			{
				"doctype": "Dunning Type",
				"dunning_type": title,
				"company": COMPANY,
				"dunning_fee": fee,
				"rate_of_interest": rate,
				"income_account": account("Interest received"),
				"cost_center": frappe.db.get_value("Company", COMPANY, "cost_center"),
			}
		)
		.insert()
		.name
	)


def email_account() -> None:
	if frappe.db.exists("Email Account", {"email_id": SENDER}):
		return
	document = frappe.get_doc(
		{
			"doctype": "Email Account",
			"email_account_name": "Example Reminders",
			"email_id": SENDER,
			"enable_outgoing": 1,
			"default_outgoing": 1,
			"smtp_server": "smtp.example.com",
			"smtp_port": 587,
			"awaiting_password": 1,
		}
	)
	document.flags.ignore_validate = True
	document.insert(ignore_permissions=True)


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


def invoice(
	amount: float,
	*,
	due: int | tuple[int, ...] = -6,
	party: str = CUSTOMER,
	contact: str | None = CONTACT,
	mode: str | None = None,
	currency: str = "EUR",
	conversion_rate: float = 1,
) -> str:
	"""A submitted Sales Invoice with one row of its payment schedule for each day of `due`, counted from today, in
	equal parts; it is posted 30 days before the first."""
	dues = (due,) if isinstance(due, int) else due
	part = round(amount / len(dues), 2)
	parts = [part] * (len(dues) - 1) + [round(amount - part * (len(dues) - 1), 2)]
	document = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": party,
			"posting_date": add_days(days(min(dues)), -30),
			"set_posting_time": 1,
			"due_date": days(max(dues)),
			"currency": currency,
			"conversion_rate": conversion_rate,
			"selling_price_list": PRICE_LIST,
			"plc_conversion_rate": 1,
			"ignore_pricing_rule": 1,
			"items": [{"item_code": ITEM, "qty": 1, "rate": amount, "income_account": account("Sales")}],
			"payment_schedule": [
				{
					"due_date": days(day),
					"invoice_portion": round(value * 100 / amount, 6),
					"payment_amount": value,
					"mode_of_payment": mode,
				}
				for day, value in zip(dues, parts, strict=True)
			],
		}
	).insert()
	document.submit()
	if contact:
		frappe.db.set_value("Sales Invoice", document.name, "contact_email", contact)
	return document.name


def schedule(name: str) -> list[str]:
	return frappe.get_all("Payment Schedule", filters={"parent": name}, pluck="name", order_by="due_date asc")


def reminders(name: str) -> list:
	return frappe.get_all(
		"Overdue Payment",
		filters={"sales_invoice": name, "docstatus": 1, "parenttype": "Dunning"},
		fields=["parent", "dunning_level", "payment_schedule", "interest_from"],
		order_by="dunning_level asc, due_date asc, idx asc",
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


def latest_of_invoice(name: str):
	"""The latest decision about the first row of the payment schedule of an invoice."""
	return latest("Payment Schedule", schedule(name)[0])


def failed_checks(decision) -> set[str]:
	return {item["detail"] for item in json.loads(decision.reasons) if item["code"] == "check_failed"}


def move_back(dunning: str, count: int) -> None:
	"""Stands for `count` days passing since a reminder was sent."""
	frappe.db.set_value("Dunning", dunning, "posting_date", days(-count), update_modified=False)


def receivable() -> str:
	return frappe.db.get_value("Company", COMPANY, "default_receivable_account")


def pay_charges(dunning: str, amount: float) -> None:
	"""A payment of part of the charges of a Dunning, as ERPNext books it: a deduction on its income account."""
	document = frappe.get_doc("Dunning", dunning)
	frappe.get_doc(
		{
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"company": COMPANY,
			"posting_date": today(),
			"party_type": "Customer",
			"party": document.customer,
			"paid_from": receivable(),
			"paid_to": account("Giro"),
			"paid_amount": amount,
			"received_amount": amount,
			"reference_no": "EXAMPLE-CHARGES",
			"reference_date": today(),
			"deductions": [
				{
					"account": document.income_account,
					"cost_center": document.cost_center,
					"amount": -amount,
					"dunning": document.name,
				}
			],
		}
	).insert().submit()


class ReceivablesTestCase(IntegrationTestCase):
	"""The company with two Dunning Types, an outgoing e-mail account, the pack switched on and the starter rules,
	the first with the type without charges and the others with the type that claims the flat sum and interest. A
	class may give its rules more parameters (`PARAMETERS`, by case)."""

	PARAMETERS: ClassVar[dict] = {}

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		cls.plain = dunning_type(PLAIN_TYPE, 0, 0)
		cls.charged = dunning_type(CHARGED_TYPE, FLAT_SUM, RATE)
		email_account()
		make("Mode of Payment", DIRECT_DEBIT, {"mode_of_payment": DIRECT_DEBIT, "type": "Bank"})
		customer(EXCLUDED)
		customer(PAUSED)
		customer(PRIVATE, customer_type="Individual")
		values = {
			"evaluation_enabled": 1,
			"evaluate_from": days(-400),
			"automatic_allowed": 0,
			"acting_user": ACTOR,
			"receivables_enabled": 1,
			"receivables_from": days(-400),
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
					first = rule.case in (starter.REMINDER, starter.INVOICE_REMINDER)
					parameters["dunning_type"] = cls.plain if first else cls.charged
					parameters["collected_modes"] = [DIRECT_DEBIT]
					parameters["excluded_customers"] = [EXCLUDED]
					parameters["bcc"] = "office@example.com"
					parameters.update(cls.PARAMETERS.get(rule.case, {}))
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
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		self.use("Automatic", automatic=True)
		transaction(GIRO, days(-1), deposit=1.01, description="Example bank row of today")

	def run_job(self, method=None, *args, **kwargs):
		if method == engine.JOB:
			engine.evaluate(kwargs["subject_type"], kwargs["subject"], kwargs["generation"])

	def drain(self) -> None:
		while self.scheduled:
			engine._enqueue(*self.scheduled.pop(0))

	def use(self, mode: str, *, automatic: bool = False) -> None:
		with writing():
			for name in self.rules.values():
				frappe.db.set_value(RULE, name, "mode", mode)
		frappe.db.set_value(SETTINGS, COMPANY, "automatic_allowed", int(automatic))

	def settings(self, **values) -> None:
		before = frappe.db.get_value(SETTINGS, COMPANY, list(values), as_dict=True)
		frappe.db.set_value(SETTINGS, COMPANY, values)
		self.addCleanup(frappe.db.set_value, SETTINGS, COMPANY, dict(before))

	def sweep(self) -> None:
		"""The parts of the sweep of the pack: the first evaluation of what is new, then the second look at what is
		due."""
		registry = site_registry.registry()
		engine._sweep_company(registry, COMPANY)
		self.drain()
		engine._due_company(registry, COMPANY)
		self.drain()

	def assert_level_one_sent(self, name: str) -> object:
		"""The first row of the invoice was reminded automatically with an e-mail that carries the Dunning and a copy
		of the invoice; returns the Dunning."""
		decision = latest_of_invoice(name)
		self.assertEqual(
			(decision.outcome, decision.mode, decision.executed, decision.rule_key),
			("Certain", "Automatic", 1, "receivables.reminder.ext"),
			decision.reasons,
		)
		dunning = frappe.get_doc("Dunning", decision.result_document)
		self.assertEqual(
			(dunning.docstatus, dunning.dunning_type, flt(dunning.dunning_fee), flt(dunning.total_interest)),
			(1, self.plain, 0, 0),
		)
		self.assertEqual(
			[(row.payment_schedule, row.dunning_level) for row in dunning.overdue_payments],
			[(schedule(name)[0], 1)],
		)
		(queued,) = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Dunning", "reference_name": dunning.name},
			fields=["name", "attachments"],
		)
		attached = json.loads(queued.attachments)
		self.assertEqual(
			sorted((item["doctype"], item["name"]) for item in attached),
			[("Dunning", dunning.name), ("Sales Invoice", name)],
		)
		self.assertTrue(all(item.get("print_format") for item in attached))
		recipients = frappe.get_all(
			"Email Queue Recipient", filters={"parent": queued.name}, pluck="recipient"
		)
		self.assertEqual(sorted(recipients), sorted([CONTACT, "office@example.com"]))
		(communication,) = frappe.get_all(
			"Communication",
			filters={"reference_doctype": "Dunning", "reference_name": dunning.name},
			fields=["subject", "content", "recipients"],
		)
		self.assertIn(name, communication.subject)
		self.assertIn(CONTACT, communication.recipients)
		return dunning


class ReminderScenarioTest(ReceivablesTestCase):
	def test_an_overdue_instalment_is_reminded_automatically_and_once_paid_no_second_level_follows(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		name = invoice(119.37)
		self.sweep()
		dunning = self.assert_level_one_sent(name)
		self.assertTrue(
			any(
				part in frappe.db.get_value("Communication", {"reference_name": dunning.name}, "content")
				for part in ("119.37 EUR", "119,37 EUR")
			)
		)
		self.sweep()
		self.assertEqual(len(reminders(name)), 1)
		payment = get_payment_entry("Sales Invoice", name, bank_account=account("Giro"))
		payment.reference_no = "EXAMPLE-PAYMENT-1"
		payment.reference_date = today()
		payment.insert()
		payment.submit()
		move_back(dunning.name, 20)
		self.sweep()
		self.assertEqual(len(reminders(name)), 1)
		self.assertEqual(
			frappe.db.count("Email Queue", {"reference_doctype": "Dunning", "reference_name": dunning.name}),
			1,
		)

	def test_an_instalment_overdue_for_fewer_days_waits_and_is_reminded_once_the_days_have_passed(self):
		name = invoice(121.11, due=-2)
		self.sweep()
		first = latest_of_invoice(name)
		self.assertEqual((first.outcome, first.executed), ("None", 0))
		self.assertEqual(reminders(name), [])
		frappe.db.set_value("Sales Invoice", name, "due_date", days(-6))
		frappe.db.set_value("Payment Schedule", {"parent": name}, "due_date", days(-6), update_modified=False)
		self.sweep()
		self.assertEqual(latest_of_invoice(name).executed, 1)
		self.assertEqual([row.dunning_level for row in reminders(name)], [1])

	def test_each_instalment_has_its_own_first_reminder_and_its_own_chain(self):
		name = invoice(240, due=(-40, 10))
		january, later = schedule(name)
		self.assertGreater(getdate(frappe.db.get_value("Sales Invoice", name, "due_date")), getdate(today()))
		self.sweep()
		(first,) = reminders(name)
		self.assertEqual((first.payment_schedule, first.dunning_level), (january, 1))
		move_back(first.parent, 29)
		frappe.db.set_value("Payment Schedule", later, "due_date", days(-6), update_modified=False)
		self.sweep()
		found = {(row.payment_schedule, row.dunning_level): row for row in reminders(name)}
		self.assertEqual(set(found), {(january, 1), (january, 2), (later, 1)})
		own = frappe.get_doc("Dunning", found[(later, 1)].parent)
		self.assertEqual(
			(flt(own.dunning_fee), flt(own.total_interest), own.dunning_type), (0, 0, self.plain)
		)
		self.assertEqual([row.payment_schedule for row in own.overdue_payments], [later])
		charged = frappe.get_doc("Dunning", found[(january, 2)].parent)
		self.assertEqual([row.payment_schedule for row in charged.overdue_payments], [january])
		self.assertEqual(getdate(charged.overdue_payments[0].interest_from), days(-29))
		self.assertEqual(flt(charged.dunning_fee), FLAT_SUM)


class ChargesScenarioTest(ReceivablesTestCase):
	def test_the_later_levels_claim_the_flat_sum_once_and_interest_from_the_day_after_the_first_reminder(
		self,
	):
		name = invoice(500, due=-40)
		self.sweep()
		(first,) = reminders(name)
		move_back(first.parent, 29)
		self.sweep()
		second = frappe.get_doc("Dunning", reminders(name)[1].parent)
		last_day_without_interest = days(-29)
		expected_interest = flt(500 * RATE / 100 / 365 * 29, 2)
		self.assertEqual(
			(second.dunning_type, flt(second.dunning_fee), getdate(second.overdue_payments[0].interest_from)),
			(self.charged, FLAT_SUM, last_day_without_interest),
		)
		self.assertEqual(flt(second.total_interest, 2), expected_interest)
		self.assertEqual(flt(second.grand_total, 2), flt(500 + FLAT_SUM + expected_interest, 2))
		self.assertEqual(second.overdue_payments[0].dunning_level, 2)
		move_back(second.name, 14)
		self.sweep()
		third = frappe.get_doc("Dunning", reminders(name)[2].parent)
		self.assertEqual(third.overdue_payments[0].dunning_level, 3)
		self.assertEqual(flt(third.dunning_fee), FLAT_SUM)
		self.assertEqual(getdate(third.overdue_payments[0].interest_from), last_day_without_interest)
		self.assertEqual(flt(third.grand_total, 2), flt(500 + FLAT_SUM + expected_interest, 2))
		self.assertLess(flt(third.grand_total), 500 + 2 * FLAT_SUM)

	def test_a_flat_sum_partly_paid_with_an_earlier_letter_is_claimed_only_in_its_rest(self):
		name = invoice(600, due=-40)
		self.sweep()
		move_back(reminders(name)[0].parent, 29)
		self.sweep()
		second = reminders(name)[1].parent
		move_back(second, 14)
		pay_charges(second, 15)
		self.sweep()
		third = frappe.get_doc("Dunning", reminders(name)[2].parent)
		self.assertEqual(flt(third.dunning_fee), FLAT_SUM - 15)

	def test_a_cancelled_reminder_is_followed_by_a_new_first_reminder(self):
		name = invoice(650, due=-40)
		self.sweep()
		decision = latest_of_invoice(name)
		with as_user(user("manager")):
			decisions.undo(decision.name, "Sent to the wrong address")
		engine.reevaluate("Payment Schedule", schedule(name)[0])
		self.drain()
		(again,) = reminders(name)
		self.assertNotEqual(again.parent, decision.result_document)
		self.assertEqual(again.dunning_level, 1)
		self.assertEqual(frappe.db.get_value("Dunning", decision.result_document, "docstatus"), 2)

	def test_an_invoice_in_another_currency_claims_the_flat_sum_in_the_currency_of_the_company(self):
		frappe.db.set_value("Currency", "USD", "enabled", 1)
		name = invoice(300, due=-40, currency="USD", conversion_rate=0.9)
		self.sweep()
		(first,) = reminders(name)
		move_back(first.parent, 29)
		self.sweep()
		second = frappe.get_doc("Dunning", reminders(name)[1].parent)
		self.assertEqual(second.currency, "USD")
		self.assertEqual(flt(flt(second.dunning_fee) * flt(second.conversion_rate), 2), FLAT_SUM)

	def test_a_dunning_a_person_makes_is_left_as_erpnext_makes_it(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning

		name = invoice(800, due=-40)
		document = create_dunning(name)
		document.dunning_type = self.charged
		document.rate_of_interest = RATE
		document.dunning_fee = FLAT_SUM
		document.income_account = account("Interest received")
		document.insert()
		self.assertEqual(getdate(document.overdue_payments[0].interest_from), days(-40))
		self.assertEqual(flt(document.dunning_fee), FLAT_SUM)


class DueDateInterestTest(ReceivablesTestCase):
	PARAMETERS: ClassVar[dict] = {starter.FIRST_DUNNING: {"interest_from_due_date": True}}

	def test_interest_from_the_due_date_where_the_rule_says_so(self):
		name = invoice(700, due=-40)
		self.sweep()
		move_back(reminders(name)[0].parent, 29)
		self.sweep()
		second = frappe.get_doc("Dunning", reminders(name)[1].parent)
		self.assertEqual(getdate(second.overdue_payments[0].interest_from), days(-40))
		self.assertEqual(flt(second.total_interest, 2), flt(700 * RATE / 100 / 365 * 40, 2))


class PersonTest(ReceivablesTestCase):
	def test_a_person_confirms_the_proposal_and_undoes_it(self):
		self.use("Proposal")
		name = invoice(131.13)
		self.sweep()
		decision = latest_of_invoice(name)
		self.assertEqual((decision.outcome, decision.mode, decision.executed), ("Proposal", "Proposal", 0))
		preview = json.loads(decision.preview)
		self.assertEqual((preview["recipient"], preview["level"]), (CONTACT, 1))
		self.assertNotIn("{", preview["message_shown"])
		self.assertEqual(reminders(name), [])
		with as_user(user("manager")):
			decisions.confirm(decision.name)
		decision.reload()
		self.assertEqual((decision.executed, decision.review), (1, "Confirmed"))
		dunning = decision.result_document
		with as_user(user("manager")):
			decisions.undo(decision.name, "Sent by mistake")
		self.assertEqual(frappe.db.get_value("Dunning", dunning, "docstatus"), 2)
		self.assertEqual(reminders(name), [])

	def test_a_proposal_confirmed_after_the_pack_was_switched_off_sends_nothing(self):
		self.use("Proposal")
		name = invoice(133.33)
		self.sweep()
		decision = latest_of_invoice(name)
		self.settings(receivables_enabled=0)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.confirm(decision.name)
		self.assertEqual(reminders(name), [])
		self.sweep()
		self.assertEqual(latest_of_invoice(name).name, decision.name)

	def test_a_shadow_decision_agrees_once_a_person_sends_the_reminder(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning

		self.use("Shadow")
		name = invoice(251.25)
		self.sweep()
		decision = latest_of_invoice(name)
		self.assertEqual((decision.mode, decision.executed), ("Shadow", 0))
		self.assertEqual(reminders(name), [])
		preview = json.loads(decision.preview)
		document = frappe.get_doc("Payment Schedule", schedule(name)[0])
		self.assertEqual(site.compare(document, preview).agreement.value, "pending")
		made = create_dunning(name)
		made.dunning_type = self.plain
		made.insert()
		made.submit()
		result = site.compare(document, preview)
		self.assertEqual((result.agreement.value, result.compared_with), ("agreed", ("Dunning", made.name)))

	def test_a_company_that_has_not_switched_the_pack_on_has_no_cases(self):
		self.settings(receivables_enabled=0)
		name = invoice(141.14)
		self.sweep()
		self.assertIsNone(latest_of_invoice(name))
		table = frappe.qb.DocType("Payment Schedule")
		self.assertEqual(site.due_rows(COMPANY, getdate()).select(table.name).run(), ())

	def test_an_invoice_due_before_the_day_the_pack_starts_from_is_no_case(self):
		self.settings(receivables_from=days(-30))
		name = invoice(143.14, due=-40)
		self.sweep()
		self.assertIsNone(latest_of_invoice(name))

	def test_switching_the_pack_on_fills_the_day_it_starts_from(self):
		document = frappe.get_doc(SETTINGS, COMPANY)
		document.receivables_from = None
		document.receivables_enabled = 1
		document.run_method("validate")
		self.assertEqual(getdate(document.receivables_from), getdate(today()))

	def test_a_rule_whose_text_cannot_be_filled_is_refused_when_it_is_saved(self):
		(first,) = [rule for rule in starter.starter_rules() if rule.case == starter.REMINDER]
		broken = replace(first, case="broken", parameters={**first.parameters, "subject": "Invoice {0}"})
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			receivables_rules._document(broken, COMPANY, "ext").insert()
		unbalanced = replace(
			first, case="unbalanced", parameters={**first.parameters, "message": "Pay {deadline"}
		)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			receivables_rules._document(unbalanced, COMPANY, "ext").insert()


class ReviewFixesTest(ReceivablesTestCase):
	def test_a_proposal_for_an_instalment_leaves_the_queue_once_an_ordinary_payment_settles_it(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		self.use("Proposal")
		name = invoice(135.35)
		self.sweep()
		decision = latest_of_invoice(name)
		self.assertIn(decision.name, [row.name for row in decisions.open_proposals(COMPANY, limit=1000)])
		payment = get_payment_entry("Sales Invoice", name, bank_account=account("Giro"))
		payment.reference_no = "EXAMPLE-PAYMENT-2"
		payment.reference_date = today()
		payment.insert()
		payment.submit()
		self.assertNotIn(decision.name, [row.name for row in decisions.open_proposals(COMPANY, limit=1000)])

	def test_switching_the_pack_off_and_on_again_starts_from_that_day(self):
		document = frappe.get_doc(SETTINGS, COMPANY)
		document.receivables_enabled = 0
		document.save(ignore_permissions=True)
		document.receivables_from = days(-100)
		document.save(ignore_permissions=True)
		document.receivables_enabled = 1
		document.save(ignore_permissions=True)
		self.assertEqual(getdate(document.receivables_from), getdate(today()))
		document.receivables_enabled = 0
		document.save(ignore_permissions=True)
		document.receivables_enabled = 1
		document.receivables_from = days(-50)
		document.save(ignore_permissions=True)
		self.assertEqual(getdate(document.receivables_from), days(-50))
		document.receivables_from = days(-60)
		document.save(ignore_permissions=True)
		self.assertEqual(getdate(document.receivables_from), days(-60))

	def test_a_switch_without_a_start_day_makes_no_case(self):
		self.settings(receivables_from=None)
		name = invoice(137.37)
		self.sweep()
		self.assertIsNone(latest_of_invoice(name))

	def test_only_an_opening_invoice_without_a_schedule_is_a_case_as_a_whole(self):
		values = {
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": CUSTOMER,
			"docstatus": 1,
			"outstanding_amount": 10,
			"due_date": days(-10),
			"payment_schedule": [],
		}
		self.assertFalse(site.invoice_applies(frappe.get_doc({**values, "is_opening": "No"})))
		self.assertTrue(site.invoice_applies(frappe.get_doc({**values, "is_opening": "Yes"})))

	def test_a_flat_sum_that_changed_since_the_proposal_is_refused_and_evaluated_again(self):
		name = invoice(480, due=(-40, -38))
		self.sweep()
		first, second = reminders(name)
		move_back(first.parent, 29)
		move_back(second.parent, 29)
		self.use("Proposal")
		self.sweep()
		waiting = [latest("Dunning", row.parent) for row in (first, second)]
		self.assertEqual(
			[restore(json.loads(item.preview))["flat_sum"] for item in waiting], [Decimal(40)] * 2
		)
		with as_user(user("manager")):
			decisions.confirm(waiting[0].name)
			with self.assertRaises(frappe.ValidationError):
				decisions.confirm(waiting[1].name)
		self.assertEqual(len(reminders(name)), 3)
		self.sweep()
		again = latest("Dunning", second.parent)
		self.assertNotEqual(again.name, waiting[1].name)
		self.assertEqual(restore(json.loads(again.preview))["flat_sum"], Decimal(0))

	def test_a_small_credit_and_an_advance_for_an_order_do_not_hold_a_reminder(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		party = customer("Example Ordering Customer")
		frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": COMPANY,
				"posting_date": today(),
				"party_type": "Customer",
				"party": party,
				"paid_from": receivable(),
				"paid_to": account("Giro"),
				"paid_amount": 0.01,
				"received_amount": 0.01,
				"reference_no": "EXAMPLE-CENT",
				"reference_date": today(),
			}
		).insert().submit()
		order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": COMPANY,
				"customer": party,
				"transaction_date": today(),
				"delivery_date": days(30),
				"currency": "EUR",
				"selling_price_list": PRICE_LIST,
				"items": [{"item_code": ITEM, "qty": 1, "rate": 50, "delivery_date": days(30)}],
			}
		).insert()
		order.submit()
		advance = get_payment_entry("Sales Order", order.name, bank_account=account("Giro"))
		advance.reference_no = "EXAMPLE-ADVANCE-ORDER"
		advance.reference_date = today()
		advance.insert()
		advance.submit()
		name = invoice(138.38, party=party)
		self.sweep()
		self.assertEqual(latest_of_invoice(name).executed, 1, latest_of_invoice(name).reasons)


class NearMissTest(ReceivablesTestCase):
	"""Each case would be reminded automatically but for one thing; it stays with a person, nothing is sent."""

	def assert_not_sent(self, name: str, check: str) -> None:
		self.sweep()
		decision = latest_of_invoice(name)
		self.assertEqual(decision.executed, 0, decision.reasons)
		self.assertIn(decision.outcome, ("Proposal", "Candidate"), decision.reasons)
		self.assertIn(check, failed_checks(decision))
		self.assertEqual(reminders(name), [])

	def test_stale_bank_data(self):
		for row in frappe.get_all("Bank Transaction", filters={"company": COMPANY}, pluck="name"):
			frappe.db.set_value("Bank Transaction", row, "date", days(-10), update_modified=False)
		self.assert_not_sent(invoice(151.15), "receivables.bank_data_fresh")

	def test_a_fresh_second_account_does_not_hide_a_stale_one(self):
		for row in frappe.get_all("Bank Transaction", filters={"company": COMPANY}, pluck="name"):
			frappe.db.set_value("Bank Transaction", row, "date", days(-10), update_modified=False)
		transaction(SAVINGS, days(-1), deposit=2.02, description="Example savings row")
		self.assert_not_sent(invoice(152.15), "receivables.bank_data_fresh")

	def test_an_unassigned_bank_row_of_the_outstanding_amount(self):
		transaction(GIRO, days(-1), deposit=161.16, description="Example payment without reference")
		self.assert_not_sent(invoice(161.16), "receivables.no_unassigned_payment")

	def test_an_unassigned_bank_row_that_names_the_invoice(self):
		name = invoice(171.17)
		transaction(GIRO, days(-1), deposit=17.17, description=f"Part of {name}")
		self.assert_not_sent(name, "receivables.no_unassigned_payment")

	def test_a_credit_note_of_the_customer_with_a_credit_left(self):
		party = customer("Example Credited Customer")
		frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": COMPANY,
				"customer": party,
				"is_return": 1,
				"posting_date": today(),
				"due_date": today(),
				"currency": "EUR",
				"conversion_rate": 1,
				"selling_price_list": PRICE_LIST,
				"items": [{"item_code": ITEM, "qty": -1, "rate": 5.55, "income_account": account("Sales")}],
			}
		).insert().submit()
		self.assert_not_sent(invoice(181.10, party=party), "receivables.no_unassigned_payment")

	def test_a_journal_entry_credit_of_the_customer_not_allocated(self):
		party = customer("Example Journal Customer")
		frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": COMPANY,
				"posting_date": today(),
				"accounts": [
					{"account": account("Giro"), "debit_in_account_currency": 7.77},
					{
						"account": receivable(),
						"party_type": "Customer",
						"party": party,
						"credit_in_account_currency": 7.77,
					},
				],
			}
		).insert().submit()
		self.assert_not_sent(invoice(181.20, party=party), "receivables.no_unassigned_payment")

	def test_an_unallocated_payment_entry_of_the_customer(self):
		party = customer("Example Advance Customer")
		frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": COMPANY,
				"posting_date": today(),
				"party_type": "Customer",
				"party": party,
				"paid_from": receivable(),
				"paid_to": account("Giro"),
				"paid_amount": 18.18,
				"received_amount": 18.18,
				"reference_no": "EXAMPLE-ADVANCE",
				"reference_date": today(),
			}
		).insert().submit()
		name = invoice(181.18, party=party)
		self.assert_not_sent(name, "receivables.no_unassigned_payment")
		shown = json.loads(latest_of_invoice(name).preview)["possible_payments"]
		self.assertIn(f"18.18, {today()}", shown)

	def test_an_invoice_the_company_collects_by_direct_debit(self):
		self.assert_not_sent(invoice(191.19, mode=DIRECT_DEBIT), "receivables.not_collected_by_company")

	def test_a_customer_never_reminded_automatically(self):
		self.assert_not_sent(invoice(201.20, party=EXCLUDED), "receivables.customer_not_excluded")

	def test_a_disabled_customer(self):
		name = invoice(202.20, party=PAUSED)
		frappe.db.set_value("Customer", PAUSED, "disabled", 1)
		self.assert_not_sent(name, "receivables.customer_enabled")

	def test_an_individual_is_not_charged_the_flat_sum_or_the_business_rate_automatically(self):
		name = invoice(203.30, due=-40, party=PRIVATE)
		self.sweep()
		(first,) = reminders(name)
		move_back(first.parent, 29)
		self.sweep()
		decision = latest("Dunning", first.parent)
		self.assertEqual(decision.executed, 0, decision.reasons)
		self.assertIn("receivables.no_charges_for_consumers", failed_checks(decision))
		self.assertEqual(len(reminders(name)), 1)

	def test_an_invoice_without_a_contact_address(self):
		self.assert_not_sent(invoice(211.21, contact=None), "receivables.recipient_known")

	def test_a_case_overdue_for_longer_than_the_rule_sends_on_its_own(self):
		self.assert_not_sent(invoice(212.21, due=-70), "receivables.within_automatic_days")

	def test_a_trivial_amount_is_not_reminded(self):
		name = invoice(3.00)
		self.sweep()
		decision = latest_of_invoice(name)
		self.assertEqual((decision.outcome, decision.executed), ("None", 0))
		self.assertEqual(reminders(name), [])

	def test_an_outstanding_amount_that_changed_after_the_decision_is_not_sent(self):
		self.use("Proposal")
		name = invoice(221.22)
		self.sweep()
		decision = latest_of_invoice(name)
		frappe.db.set_value("Sales Invoice", name, "outstanding_amount", 100)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.confirm(decision.name)
		self.assertEqual(reminders(name), [])

	def test_a_first_reminder_with_a_type_that_claims_charges_is_refused(self):
		name = invoice(231.23)
		original = site._use_type
		with mock.patch.object(
			site, "_use_type", side_effect=lambda dunning, _type: original(dunning, self.charged)
		):
			self.sweep()
		decision = latest_of_invoice(name)
		self.assertEqual(decision.executed, 0)
		self.assertIn("execution_failed", decision.reasons)
		self.assertEqual(reminders(name), [])


class NarrowActingUserTest(ReceivablesTestCase):
	"""The level-1 scenario as an acting user who has the role of the engine and exactly the permissions the pack
	needs (`NARROW_RIGHTS`), and nothing of Accounts User."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from frappe.permissions import add_permission, update_permission_property

		if not frappe.db.exists("Role", NARROW_ROLE):
			frappe.get_doc({"doctype": "Role", "role_name": NARROW_ROLE, "desk_access": 1}).insert()
		for doctype, rights in NARROW_RIGHTS.items():
			add_permission(doctype, NARROW_ROLE, 0)
			for right in rights:
				update_permission_property(doctype, NARROW_ROLE, 0, right, 1)
		if not frappe.db.exists("User", NARROW_USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": NARROW_USER,
					"first_name": "Example",
					"send_welcome_email": 0,
					"roles": [{"role": NARROW_ROLE}, {"role": site_engine_role()}],
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value(SETTINGS, COMPANY, "acting_user", NARROW_USER)

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		for doctype in NARROW_RIGHTS:
			frappe.clear_cache(doctype=doctype)

	def test_the_level_one_scenario_with_exactly_the_permissions_the_pack_needs(self):
		self.assertNotIn("Accounts User", frappe.get_roles(NARROW_USER))
		name = invoice(119.58)
		self.sweep()
		dunning = self.assert_level_one_sent(name)
		self.assertEqual(dunning.owner, NARROW_USER)


def site_engine_role() -> str:
	from automatisierungsbote.core.lifecycle import ENGINE

	return ENGINE
