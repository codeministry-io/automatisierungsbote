"""The receivables pack on a real ERPNext site, through the real engine with its starter rules: an overdue invoice is
found by the sweep, reminded automatically with an e-mail queued that carries the Dunning and a copy of the invoice,
and once it is paid no further level follows; the later levels claim the flat sum once and interest from the day after
the first reminder; a person confirms a proposal and undoes it; and every check keeps a reminder from going out on its
own where it must. Every name, address and amount is invented; days are counted from today, and a test moves the date
of a reminder back to stand for the days that pass.

The jobs run at once in the test, through the engine's own enqueue; the e-mail queue is never sent."""

import json
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, getdate, today

from automatisierungsbote import decisions, engine, receivables_rules, site_registry
from automatisierungsbote.guard import writing
from automatisierungsbote.packs.receivables import site, starter
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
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
DIRECT_DEBIT = "Example Direct Debit"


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


def invoice(
	amount: float,
	*,
	due: int = -6,
	customer: str = CUSTOMER,
	contact: str | None = CONTACT,
	mode: str | None = None,
) -> str:
	"""A submitted Sales Invoice due `due` days from today, posted 30 days before it."""
	due_date = days(due)
	document = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": COMPANY,
			"customer": customer,
			"posting_date": add_days(due_date, -30),
			"set_posting_time": 1,
			"due_date": due_date,
			"currency": "EUR",
			"selling_price_list": PRICE_LIST,
			"items": [{"item_code": ITEM, "qty": 1, "rate": amount, "income_account": account("Sales")}],
			"payment_schedule": [
				{
					"due_date": due_date,
					"invoice_portion": 100,
					"payment_amount": amount,
					"mode_of_payment": mode,
				}
			],
		}
	).insert()
	document.submit()
	if contact:
		frappe.db.set_value("Sales Invoice", document.name, "contact_email", contact)
	return document.name


def reminders(name: str) -> list:
	return frappe.get_all(
		"Overdue Payment",
		filters={"sales_invoice": name, "docstatus": 1, "parenttype": "Dunning"},
		fields=["parent", "dunning_level"],
		order_by="dunning_level asc",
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


def move_back(dunning: str, count: int) -> None:
	"""Stands for `count` days passing since a reminder was sent."""
	frappe.db.set_value("Dunning", dunning, "posting_date", days(-count), update_modified=False)


class ReceivablesTestCase(IntegrationTestCase):
	"""The company with two Dunning Types, an outgoing e-mail account, the pack switched on and the starter rules,
	the first with the type without charges and the others with the type that claims the flat sum and interest."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		cls.plain = dunning_type(PLAIN_TYPE, 0, 0)
		cls.charged = dunning_type(CHARGED_TYPE, FLAT_SUM, RATE)
		email_account()
		make("Mode of Payment", DIRECT_DEBIT, {"mode_of_payment": DIRECT_DEBIT, "type": "Bank"})
		make(
			"Customer",
			EXCLUDED,
			{
				"customer_name": EXCLUDED,
				"customer_group": leaf("Customer Group"),
				"territory": leaf("Territory"),
			},
		)
		values = {
			"evaluation_enabled": 1,
			"evaluate_from": days(-400),
			"automatic_allowed": 0,
			"acting_user": ACTOR,
			"receivables_enabled": 1,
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
					parameters["dunning_type"] = cls.plain if rule.case == starter.REMINDER else cls.charged
					parameters["collected_modes"] = [DIRECT_DEBIT]
					parameters["excluded_customers"] = [EXCLUDED]
					parameters["bcc"] = "office@example.com"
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

	def sweep(self) -> None:
		"""The parts of the sweep of the pack: the first evaluation of what is new, then the second look at what is
		due."""
		registry = site_registry.registry()
		engine._sweep_company(registry, COMPANY)
		self.drain()
		engine._due_company(registry, COMPANY)
		self.drain()


class ReminderScenarioTest(ReceivablesTestCase):
	def test_an_overdue_invoice_is_reminded_automatically_and_once_paid_no_second_level_follows(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		name = invoice(119.37)
		self.sweep()
		decision = latest("Sales Invoice", name)
		self.assertEqual(
			(decision.outcome, decision.mode, decision.executed, decision.rule_key),
			("Certain", "Automatic", 1, "receivables.reminder.ext"),
			decision.reasons,
		)
		(first,) = reminders(name)
		self.assertEqual((first.parent, first.dunning_level), (decision.result_document, 1))
		dunning = frappe.get_doc("Dunning", first.parent)
		self.assertEqual(
			(dunning.docstatus, dunning.dunning_type, flt(dunning.dunning_fee), flt(dunning.total_interest)),
			(1, self.plain, 0, 0),
		)
		self.assertEqual(dunning.owner, ACTOR)
		(queued,) = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Dunning", "reference_name": dunning.name},
			fields=["name", "attachments", "message", "status"],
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
		self.assertTrue(any(part in communication.content for part in ("119.37 EUR", "119,37 EUR")))
		self.assertIn(CONTACT, communication.recipients)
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

	def test_an_invoice_overdue_for_fewer_days_waits_and_is_reminded_once_the_days_have_passed(self):
		name = invoice(121.11, due=-2)
		self.sweep()
		first = latest("Sales Invoice", name)
		self.assertEqual((first.outcome, first.executed), ("None", 0))
		self.assertEqual(reminders(name), [])
		frappe.db.set_value("Sales Invoice", name, "due_date", days(-6))
		frappe.db.set_value("Payment Schedule", {"parent": name}, "due_date", days(-6), update_modified=False)
		self.sweep()
		self.assertEqual(latest("Sales Invoice", name).executed, 1)
		self.assertEqual([row.dunning_level for row in reminders(name)], [1])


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
		start = days(-28)
		expected_interest = flt(500 * RATE / 100 / 365 * 28, 2)
		self.assertEqual(
			(second.dunning_type, flt(second.dunning_fee), getdate(second.overdue_payments[0].interest_from)),
			(self.charged, FLAT_SUM, start),
		)
		self.assertEqual(flt(second.total_interest, 2), expected_interest)
		self.assertEqual(flt(second.grand_total, 2), flt(500 + FLAT_SUM + expected_interest, 2))
		self.assertEqual(second.overdue_payments[0].dunning_level, 2)
		move_back(second.name, 14)
		self.sweep()
		third = frappe.get_doc("Dunning", reminders(name)[2].parent)
		self.assertEqual(third.overdue_payments[0].dunning_level, 3)
		self.assertEqual(flt(third.dunning_fee), FLAT_SUM)
		self.assertEqual(getdate(third.overdue_payments[0].interest_from), start)
		self.assertEqual(flt(third.grand_total, 2), flt(500 + FLAT_SUM + expected_interest, 2))
		self.assertLess(flt(third.grand_total), 500 + 2 * FLAT_SUM)

	def test_a_flat_sum_paid_with_an_earlier_letter_is_not_claimed_again(self):
		name = invoice(600, due=-40)
		self.sweep()
		move_back(reminders(name)[0].parent, 29)
		self.sweep()
		second = reminders(name)[1].parent
		move_back(second, 14)
		paid = {second: FLAT_SUM + 10}
		with mock.patch(
			"erpnext.accounts.doctype.dunning.dunning.get_paid_dunning_amounts",
			side_effect=lambda names: {key: value for key, value in paid.items() if key in names},
		):
			self.sweep()
		third = frappe.get_doc("Dunning", reminders(name)[2].parent)
		self.assertEqual(flt(third.dunning_fee), 0)

	def test_interest_from_the_due_date_where_the_rule_says_so(self):
		name = invoice(700, due=-40)
		self.sweep()
		first = reminders(name)[0].parent
		move_back(first, 29)
		with mock.patch.object(site.charges, "interest_start", return_value=None):
			self.sweep()
		second = frappe.get_doc("Dunning", reminders(name)[1].parent)
		self.assertEqual(getdate(second.overdue_payments[0].interest_from), days(-40))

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


class PersonTest(ReceivablesTestCase):
	def test_a_person_confirms_the_proposal_and_undoes_it(self):
		self.use("Proposal")
		name = invoice(131.13)
		self.sweep()
		decision = latest("Sales Invoice", name)
		self.assertEqual((decision.outcome, decision.mode, decision.executed), ("Proposal", "Proposal", 0))
		preview = json.loads(decision.preview)
		self.assertEqual((preview["recipient"], preview["level"]), (CONTACT, 1))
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

	def test_a_shadow_decision_agrees_once_a_person_sends_the_reminder(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning

		self.use("Shadow")
		name = invoice(251.25)
		self.sweep()
		decision = latest("Sales Invoice", name)
		self.assertEqual((decision.mode, decision.executed), ("Shadow", 0))
		self.assertEqual(reminders(name), [])
		preview = json.loads(decision.preview)
		document = frappe.get_doc("Sales Invoice", name)
		self.assertEqual(site.compare(document, preview).agreement.value, "pending")
		made = create_dunning(name)
		made.dunning_type = self.plain
		made.insert()
		made.submit()
		result = site.compare(document, preview)
		self.assertEqual((result.agreement.value, result.compared_with), ("agreed", ("Dunning", made.name)))

	def test_a_company_that_has_not_switched_the_pack_on_has_no_cases(self):
		frappe.db.set_value(SETTINGS, COMPANY, "receivables_enabled", 0)
		self.addCleanup(frappe.db.set_value, SETTINGS, COMPANY, "receivables_enabled", 1)
		name = invoice(141.14)
		self.sweep()
		self.assertIsNone(latest("Sales Invoice", name))
		self.assertEqual(site.due_invoices(COMPANY, getdate()), [])


class NearMissTest(ReceivablesTestCase):
	"""Each case would be reminded automatically but for one thing; it stays with a person, nothing is sent."""

	def assert_not_sent(self, name: str, check: str) -> None:
		self.sweep()
		decision = latest("Sales Invoice", name)
		self.assertEqual(decision.executed, 0, decision.reasons)
		self.assertIn(decision.outcome, ("Proposal", "Candidate"), decision.reasons)
		self.assertIn(check, failed_checks(decision))
		self.assertEqual(reminders(name), [])

	def test_stale_bank_data(self):
		for row in frappe.get_all("Bank Transaction", filters={"company": COMPANY}, pluck="name"):
			frappe.db.set_value("Bank Transaction", row, "date", days(-10), update_modified=False)
		self.assert_not_sent(invoice(151.15), "receivables.bank_data_fresh")

	def test_an_unassigned_bank_row_of_the_outstanding_amount(self):
		transaction(GIRO, days(-1), deposit=161.16, description="Example payment without reference")
		self.assert_not_sent(invoice(161.16), "receivables.no_unassigned_payment")

	def test_an_unassigned_bank_row_that_names_the_invoice(self):
		name = invoice(171.17)
		transaction(GIRO, days(-1), deposit=17.17, description=f"Part of {name}")
		self.assert_not_sent(name, "receivables.no_unassigned_payment")

	def test_an_unallocated_payment_entry_of_the_customer(self):
		frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": COMPANY,
				"posting_date": today(),
				"party_type": "Customer",
				"party": CUSTOMER,
				"paid_from": frappe.db.get_value("Company", COMPANY, "default_receivable_account"),
				"paid_to": account("Giro"),
				"paid_amount": 18.18,
				"received_amount": 18.18,
				"reference_no": "EXAMPLE-ADVANCE",
				"reference_date": today(),
			}
		).insert().submit()
		self.assert_not_sent(invoice(181.18), "receivables.no_unassigned_payment")

	def test_an_invoice_the_company_collects_by_direct_debit(self):
		self.assert_not_sent(invoice(191.19, mode=DIRECT_DEBIT), "receivables.not_collected_by_company")

	def test_a_customer_never_reminded_automatically(self):
		self.assert_not_sent(invoice(201.20, customer=EXCLUDED), "receivables.customer_not_excluded")

	def test_an_invoice_without_a_contact_address(self):
		self.assert_not_sent(invoice(211.21, contact=None), "receivables.recipient_known")

	def test_an_outstanding_amount_that_changed_after_the_decision_is_not_sent(self):
		self.use("Proposal")
		name = invoice(221.22)
		self.sweep()
		decision = latest("Sales Invoice", name)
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
		decision = latest("Sales Invoice", name)
		self.assertEqual(decision.executed, 0)
		self.assertIn("execution_failed", decision.reasons)
		self.assertEqual(reminders(name), [])
