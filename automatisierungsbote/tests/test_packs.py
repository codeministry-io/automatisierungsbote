"""The packs of the app as the core sees them: each one registers through the registry, and the accounting pack,
the documents pack and the delivery pack are the packs of the app. The accounting pack declares the trigger on submitted Bank Transactions, their facts, its actions that post, its
checks, and the example of a model step with the action that only shows its label; the parts that read and write
the site are declared, not called, here."""

from types import SimpleNamespace
from unittest import TestCase

from automatisierungsbote.core.evaluation import ENGINE_EVENTS
from automatisierungsbote.core.registry import FactType, Kind, ParameterType, Registry, build
from automatisierungsbote.packs import PACKS, accounting, delivery, documents
from automatisierungsbote.packs.accounting import candidates_site, labels, site
from automatisierungsbote.packs.accounting.actions import ACTIONS
from automatisierungsbote.packs.accounting.actions.account_posting import ACCOUNT_POSTING
from automatisierungsbote.packs.accounting.actions.direct_debit_return import DIRECT_DEBIT_RETURN
from automatisierungsbote.packs.accounting.actions.fee import FEE
from automatisierungsbote.packs.accounting.actions.interest import INTEREST
from automatisierungsbote.packs.accounting.actions.invoice_payment import INVOICE_PAYMENT
from automatisierungsbote.packs.accounting.actions.liability_payment import LIABILITY_PAYMENT
from automatisierungsbote.packs.accounting.actions.party_payment import PARTY_PAYMENT
from automatisierungsbote.packs.accounting.actions.tax_payment import TAX_PAYMENT
from automatisierungsbote.packs.accounting.candidates import CANDIDATE_FACTS
from automatisierungsbote.packs.accounting.checks import ACTION_CHECKS, CHECKS, INVOICE_CHECKS
from automatisierungsbote.packs.accounting.choice_classes import ACCOUNT_KINDS_PROVIDED
from automatisierungsbote.packs.accounting.choice_template import (
	CANDIDATE_CHOICE as CANDIDATE_CHOICE_TEMPLATE,
)
from automatisierungsbote.packs.accounting.plans import PLACEHOLDERS
from automatisierungsbote.packs.accounting.reading import FACTS
from automatisierungsbote.packs.accounting.taxes import TaxAccountRole


class PacksTest(TestCase):
	def test_the_packs_of_the_app_are_the_accounting_the_documents_and_the_delivery_pack(self):
		self.assertEqual(PACKS, (accounting, documents, delivery))
		self.assertEqual(
			(accounting.NAME, documents.NAME, delivery.NAME), ("accounting", "documents", "delivery")
		)

	def test_the_packs_of_the_app_build_a_registry(self):
		registry = build(PACKS)
		self.assertEqual(
			{entry.pack for entry in registry.entries()}, {"accounting", "documents", "delivery"}
		)

	def test_every_trigger_of_the_packs_starts_on_an_event_the_engine_hooks(self):
		"""hooks.py registers the engine for ENGINE_EVENTS only, so a trigger on another event would never fire."""
		triggers = build(PACKS).entries(Kind.TRIGGER)
		self.assertTrue(triggers)
		for entry in triggers:
			with self.subTest(trigger=entry.name):
				self.assertIn(entry.declaration.event, ENGINE_EVENTS)


class AccountingDeclarationsTest(TestCase):
	def setUp(self):
		self.registry = Registry()
		accounting.register(self.registry)

	def test_the_names_it_declares(self):
		self.assertEqual(
			self.registry.names(Kind.TRIGGER),
			("bank.statement_inserted", "bank.transaction_submitted", "sales.invoice_submitted"),
		)
		self.assertEqual(
			self.registry.names(Kind.FACT_PROVIDER),
			("bank.candidates", "bank.statement", "bank.transaction", "sales.invoice"),
		)
		self.assertEqual(self.registry.names(Kind.ACTION), tuple(sorted((*ACTIONS, labels.LABEL))))
		self.assertEqual(
			self.registry.names(Kind.CHECK),
			tuple(sorted(check.name for check in (*CHECKS, *ACTION_CHECKS))),
		)
		self.assertEqual(
			self.registry.names(Kind.PROMPT_TEMPLATE), (CANDIDATE_CHOICE_TEMPLATE, labels.ROW_KIND)
		)
		self.assertEqual(self.registry.names(Kind.COMPARER), ("bank.reconciliation",))
		self.assertEqual(self.registry.problems(), ())

	def test_a_person_who_confirms_a_payer_the_books_do_not_know_may_remember_the_iban(self):
		remedied = {
			entry.name for entry in self.registry.entries(Kind.CHECK) if entry.declaration.remedy is not None
		}
		self.assertEqual(remedied, {"bank.counterparty_of_party", "bank.history_iban_known"})
		for name in remedied:
			check = self.registry.check(name)
			self.assertTrue(check.confirmation_only)
			self.assertEqual((check.remedy.offer, check.remedy.apply), (site.offer_iban, site.remember_iban))

	def test_the_trigger_is_the_submit_of_a_bank_transaction(self):
		(trigger,) = self.registry.triggers_for("Bank Transaction", "on_submit")
		self.assertTrue(trigger.applies(SimpleNamespace(doctype="Bank Transaction", docstatus=1)))
		self.assertFalse(trigger.applies(SimpleNamespace(doctype="Bank Transaction", docstatus=0)))
		self.assertFalse(trigger.applies(SimpleNamespace(doctype="Journal Entry", docstatus=1)))
		self.assertFalse(trigger.applies(object()))
		self.assertEqual((trigger.company_field, trigger.date_field), ("company", "date"))

	def test_the_facts_of_the_trigger(self):
		self.assertEqual(
			self.registry.facts("bank.transaction_submitted"),
			tuple(sorted((*FACTS, *CANDIDATE_FACTS, ACCOUNT_KINDS_PROVIDED), key=lambda fact: fact.key)),
		)
		self.assertEqual(self.registry.fact_types("bank.transaction_submitted")["amount"], FactType.NUMBER)
		self.assertIs(self.registry.fact_provider("bank.transaction").provide, site.provide)
		self.assertIs(self.registry.fact_provider("bank.candidates").provide, candidates_site.provide)

	def test_a_form_offers_the_directions_and_links_the_facts_that_name_a_document(self):
		facts = {fact.key: fact for fact in self.registry.facts("bank.transaction_submitted")}
		self.assertEqual(facts["direction"].choices, (("deposit", "Deposit"), ("withdrawal", "Withdrawal")))
		self.assertEqual(
			{key: fact.document_type for key, fact in facts.items() if fact.document_type},
			{
				"bank_transaction": "Bank Transaction",
				"bank_account": "Bank Account",
				"company": "Company",
				"currency": "Currency",
			},
		)

	def test_every_action_and_the_template_have_a_title(self):
		for name in self.registry.names(Kind.ACTION):
			with self.subTest(action=name):
				self.assertTrue(self.registry.action(name).title)
		self.assertTrue(self.registry.prompt_template(labels.ROW_KIND).title)

	def test_a_bank_row_waits_for_a_person_while_it_is_submitted_and_not_fully_allocated(self):
		(trigger,) = self.registry.triggers_for("Bank Transaction", "on_submit")
		self.assertEqual(set(trigger.pending_fields), {"docstatus", "unallocated_amount"})
		cases = (
			({"docstatus": 1, "unallocated_amount": 7.5}, True),
			({"docstatus": 1, "unallocated_amount": "0.01"}, True),
			({"docstatus": 1, "unallocated_amount": 0.0}, False),
			({"docstatus": 1, "unallocated_amount": None}, False),
			({"docstatus": 2, "unallocated_amount": 7.5}, False),
			({"docstatus": 0, "unallocated_amount": 7.5}, False),
			({}, False),
		)
		for values, expected in cases:
			with self.subTest(values=values):
				self.assertIs(trigger.pending(values), expected)

	def test_the_remark_says_in_words_what_each_placeholder_stands_for(self):
		from automatisierungsbote.packs.accounting.plans import REMARK

		self.assertEqual({name for name, _text in REMARK.placeholder_help}, set(REMARK.placeholders))

	def test_the_comparer_of_the_trigger_reads_the_site(self):
		comparer = self.registry.comparer_for("bank.transaction_submitted")
		self.assertEqual(comparer.name, "bank.reconciliation")
		self.assertIs(comparer.compare, site.compare)

	def test_the_actions_read_and_write_through_the_site(self):
		for name in ACTIONS:
			with self.subTest(action=name):
				action = self.registry.action(name)
				self.assertIs(action.execute, site.execute)
				self.assertIs(action.undo, site.undo)
				self.assertEqual(action.build.action, name)
				extra = tuple(check for check in ACTION_CHECKS if check.actions == (name,))
				if name == INVOICE_PAYMENT:
					self.assertEqual(extra, INVOICE_CHECKS)
				if name == ACCOUNT_POSTING:
					self.assertEqual(
						[check.name for check in extra], ["bank.account_allowed", "bank.amount_bound"]
					)
				self.assertEqual(
					[check.name for check in self.registry.checks_for(name)],
					sorted(check.name for check in (*CHECKS, *extra)),
				)

	def test_each_action_declares_the_parameters_it_reads(self):
		charge = ("codes", "phrases", "other_phrases", "max_amount", "accept_unknown_counterparty", "remark")
		liability = ("propose_nearest", "creditor_id_from_description", "remark")
		taxes = (*(role.value for role in TaxAccountRole), "remark")
		party = (
			"allow_on_account",
			"max_days_invoice_after_payment",
			"period_phrases",
			"last_month_phrases",
			"max_days_payment_after_invoice",
			"remark",
		)
		expected = dict.fromkeys(ACTIONS, ("remark",)) | {
			FEE: charge,
			INTEREST: charge,
			LIABILITY_PAYMENT: liability,
			PARTY_PAYMENT: party,
			ACCOUNT_POSTING: ("account", "deposits", "withdrawals", "max_amount", "remark"),
			DIRECT_DEBIT_RETURN: ("account", "remark"),
			TAX_PAYMENT: taxes,
			"bank.history_proposal": ("min_history", "window", "max_age_days", "remark"),
			"bank.candidate_choice": ("proposal_only", "remark"),
			labels.LABEL: (),
		}
		for name, keys in expected.items():
			with self.subTest(action=name):
				self.assertEqual(tuple(item.key for item in self.registry.action(name).parameters), keys)

	def test_the_types_of_the_parameters_and_the_placeholders_of_the_remark(self):
		types = {
			"codes": ParameterType.LINES,
			"phrases": ParameterType.LINES,
			"other_phrases": ParameterType.LINES,
			"max_amount": ParameterType.NUMBER,
			"accept_unknown_counterparty": ParameterType.CHECK,
			"propose_nearest": ParameterType.CHECK,
			"creditor_id_from_description": ParameterType.CHECK,
			"allow_on_account": ParameterType.CHECK,
			"proposal_only": ParameterType.CHECK,
			"max_days_invoice_after_payment": ParameterType.NUMBER,
			"max_days_payment_after_invoice": ParameterType.NUMBER,
			"period_phrases": ParameterType.LINES,
			"last_month_phrases": ParameterType.LINES,
			"account": ParameterType.LINK,
			"deposits": ParameterType.CHECK,
			"withdrawals": ParameterType.CHECK,
			"remark": ParameterType.TEXT,
			"min_history": ParameterType.NUMBER,
			"window": ParameterType.NUMBER,
			"max_age_days": ParameterType.NUMBER,
			**{role.value: ParameterType.LINK for role in TaxAccountRole},
		}
		for name in ACTIONS:
			for parameter in self.registry.action(name).parameters:
				with self.subTest(action=name, parameter=parameter.key):
					self.assertEqual(parameter.type, types[parameter.key])
					self.assertTrue(parameter.help)
					expected = tuple(sorted(PLACEHOLDERS)) if parameter.key == "remark" else ()
					self.assertEqual(parameter.placeholders, expected)
