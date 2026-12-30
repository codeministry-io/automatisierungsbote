"""The receivables pack on a real ERPNext site with Forderungsbote and Versandbote, through the real engine with its
starter rules, walking the agreed German scheme of Forderungsbote's preset with invented data on fixed days of 2026.

The payment reminder is made automatically and handed to Versandbote by the dispatch rule of its action; the first
dunning letter is proposed, because its action runs by confirmation, confirmed by a person and made with the flat sum
and interest, then handed to dispatch; the second letter likewise, with the flat sum claimed once in total. A consumer
gets the consumer levels without flat sum; a customer excluded is only proposed; a partial payment between levels
lowers what the next letter claims; a decision whose case changed since is refused by Forderungsbote with its code; a
second execution finds the Dunning and the dispatch of the first; a shadow decision is certain only where the Dunning
would be made and sent; without Versandbote nothing is made; Undo cancels the Dunning and leaves its dispatch.

Forderungsbote's actions of a level name no dispatch rule yet. The CI job gives `Dunning Type Action` the field
`dispatch_rule` before the tests (`tests.ci.stand_in_for_the_dispatch_rule_of_an_action`), standing in for the addition
the pack is built against (`packs/receivables/owners.py`). Without both sister apps the tests are skipped: the job
without them runs `test_receivables_without_sister_apps.py`. The jobs run at once in the test, through the engine's own
enqueue; the e-mail queue is never sent."""

import json
import unittest
from decimal import Decimal
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, getdate

from automatisierungsbote import decisions, engine, receivables_rules, site_registry
from automatisierungsbote.guard import writing
from automatisierungsbote.packs.receivables import owners, site, starter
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
CONTACT = "accounts-payable@example.com"
SENDER = "dunning@example.com"
EMAIL_ACCOUNT = "Example Dunning Letters"
TEMPLATE = "Example Dunning Letter by E-Mail"
PRINT_FORMAT = "Example Dunning Letter"
DISPATCH_RULE = "Example Dunning by E-Mail"
"""The title of the dispatch rule; Versandbote names the rule itself."""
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


def require_sister_apps() -> None:
	"""Skips the scheme on a site without Forderungsbote or Versandbote, before anything is made."""
	installed = frappe.get_installed_apps()
	if "forderungsbote" not in installed or "versandbote" not in installed:
		raise unittest.SkipTest(
			"the receivables pack makes and sends Dunnings with Forderungsbote and Versandbote"
		)


def level(title: str) -> str:
	return frappe.db.get_value("Dunning Type", {"dunning_type": title, "company": COMPANY}, "name")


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
		fields=["name", "rule", "status", "channel"],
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


def set_up_dispatch() -> str:
	"""An outgoing e-mail account, an e-mail template, a print format of Dunning and the dispatch rule every level's
	action names; returns the name of the rule."""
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
			"response_html": "<p>Bitte zahlen Sie {{ formatted.grand_total }}; die Mahnung {{ doc.name }} liegt bei.</p>",
		},
	)
	make(
		"Print Format",
		PRINT_FORMAT,
		{
			"name": PRINT_FORMAT,
			"doc_type": "Dunning",
			"module": "Accounts",
			"standard": "No",
			"custom_format": 1,
			"print_format_type": "Jinja",
			"html": "<p>{{ doc.name }}</p>",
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
				"print_format": PRINT_FORMAT,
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
		load = frappe.get_attr("forderungsbote.dunning_levels.load_german_presets")
		load(COMPANY, account("Interest received"))
		assert frappe.get_meta(owners.ACTION_DOCTYPE).has_field(owners.RULE_FIELD), (
			"the CI step stand_in_for_the_dispatch_rule_of_an_action gives the actions their dispatch rule"
		)
		cls.rule = set_up_dispatch()
		for title in LEVELS:
			frappe.db.set_value(owners.ACTION_DOCTYPE, {"parent": level(title)}, owners.RULE_FIELD, cls.rule)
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
		self.assertEqual((sent.rule, sent.channel, sent.status), (self.rule, "email", "Queued"))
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
		self.assertEqual(failed_checks(proposal), {"receivables.sent_automatically"})
		preview = restore(json.loads(proposal.preview))
		self.assertEqual((preview["level"], preview["dunning_type"]), (2, level("1. Mahnung")))
		self.assertEqual(preview["flat_sum"], Decimal(40))
		self.assertGreater(preview["total_interest"], 0)
		self.assertTrue(preview["periods"])
		self.assertEqual(getdate(preview["payment_deadline"]), getdate("2026-04-08"))
		self.assertEqual(len(dunnings(name)), 1)

		proposal, first = self.confirm_next(reminder.name, FIRST_LETTER_DAY)
		self.assertEqual((proposal.executed, proposal.review), (1, "Confirmed"))
		self.assertEqual(
			(first.docstatus, first.dunning_type, flt(first.dunning_fee)), (1, level("1. Mahnung"), 40)
		)
		self.assertEqual(flt(first.grand_total), flt(preview["grand_total"]))
		self.assertTrue(first.interest_periods)
		self.assertEqual({flt(period.spread) for period in first.interest_periods}, {9})
		self.assertEqual([item.rule for item in dispatches(first.name)], [self.rule])

		proposal, second = self.confirm_next(first.name, SECOND_LETTER_DAY)
		self.assertEqual(proposal.executed, 1)
		# The unpaid flat sum of the first letter is claimed again, never a second one beside it.
		self.assertEqual((second.dunning_type, flt(second.dunning_fee)), (level("2. Mahnung"), 40))
		self.assertGreaterEqual(flt(second.grand_total), 119 + 40)
		self.assertLess(flt(second.grand_total), 119 + 80)
		self.assertEqual([item.rule for item in dispatches(second.name)], [self.rule])
		self.assertEqual(len(dunnings(name)), 3)

	def test_a_consumer_gets_the_consumer_levels_without_flat_sum(self):
		with self.on(POSTED):
			name = invoice(229, CONSUMER)
		reminder = self.remind(name)
		self.assertEqual(reminder.dunning_type, level("Zahlungserinnerung"))
		_proposal, first = self.confirm_next(reminder.name, FIRST_LETTER_DAY)
		self.assertEqual((first.dunning_type, flt(first.dunning_fee)), (level("1. Mahnung (Verbraucher)"), 0))
		self.assertEqual({flt(period.spread) for period in first.interest_periods}, {5})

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

	def test_a_decision_whose_case_changed_since_is_refused_by_forderungsbote(self):
		with self.on(POSTED):
			name = invoice(119)
		reminder = self.remind(name)
		with self.on(FIRST_LETTER_DAY):
			self.sweep()
			proposal = latest("Dunning", reminder.name)
			pay(name, 19, "EXAMPLE-PART-2")
			with as_user(user("manager")), self.assertRaises(frappe.ValidationError) as refused:
				decisions.confirm(proposal.name)
		self.assertIn("outstanding_changed", str(refused.exception))
		proposal.reload()
		self.assertEqual(proposal.executed, 0)
		self.assertEqual(len(dunnings(name)), 1)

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
			with mock.patch.object(owners, "_rule_field", return_value=False):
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
		with self.on(REMINDER_DAY), mock.patch.object(owners, "versandbote", return_value=None):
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
	"""A sister app with `api.describe()` counts as present only with the interface number the pack speaks and every
	function the pack calls; the pinned commits without it are probed by the arguments of the functions."""

	def test_describe_decides_presence_and_version(self):
		names = sorted(owners.CLAIMS_FUNCTIONS)
		for described, present in (
			({"interface": owners.INTERFACES["forderungsbote"], "functions": names}, True),
			({"interface": owners.INTERFACES["forderungsbote"] + 1, "functions": names}, False),
			({"interface": owners.INTERFACES["forderungsbote"], "functions": names[1:]}, False),
			({}, False),
			(None, True),
		):
			with (
				self.subTest(described=described),
				mock.patch.object(owners, "_described", return_value=described),
			):
				self.assertEqual(owners.forderungsbote() is not None, present)

	def test_the_actions_of_a_level_come_from_dunning_level_where_it_gives_them(self):
		answer = {
			"actions": [
				{"action": "Send by E-Mail", "execution": "Automatic", "dispatch_rule": DISPATCH_RULE}
			]
		}
		with mock.patch.object(owners, "_offered", return_value=lambda dunning_type: answer):
			self.assertEqual(
				owners.level_actions(level("Zahlungserinnerung")),
				[
					{
						"action": "Send by E-Mail",
						"channel": None,
						"print_format": None,
						"execution": "Automatic",
						"dispatch_rule": DISPATCH_RULE,
					}
				],
			)
		with mock.patch.object(owners, "_offered", return_value=lambda dunning_type: {"dunning_level": 1}):
			self.assertEqual(
				[action["dispatch_rule"] for action in owners.level_actions(level("Zahlungserinnerung"))],
				[self.rule],
			)

	def test_check_rule_is_asked_where_versandbote_offers_it(self):
		with mock.patch.object(owners, "_offered", return_value=lambda rule, doctype: "rule_disabled"):
			self.assertEqual(
				owners.rule_refusals([DISPATCH_RULE], "Dunning"), {DISPATCH_RULE: "rule_disabled"}
			)
		with mock.patch.object(owners, "_offered", return_value=None):
			self.assertEqual(owners.rule_refusals([DISPATCH_RULE], "Dunning"), {})
