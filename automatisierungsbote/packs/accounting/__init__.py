"""The accounting pack: decisions on bank data, and the actions that post them in ERPNext.

The decisions, the previews and the checks are pure functions without Frappe; `site` reads and writes the site and
imports Frappe only inside its functions. The pack also declares the trigger on a Bank Statement that the transport of
the bank data inserts, with its facts (`statements`, read on the site by `statements_site`), so that a rule may send
its file elsewhere; it posts nothing of it."""

from collections.abc import Mapping
from dataclasses import replace

from automatisierungsbote.core.registry import Action, Comparer, FactProvider, Registry, Remedy, Trigger
from automatisierungsbote.packs.accounting import (
	candidates_site,
	choice_template,
	comparison,
	labels,
	sales,
	sales_site,
	site,
	statements,
	statements_site,
	views,
)
from automatisierungsbote.packs.accounting.actions import DECLARED
from automatisierungsbote.packs.accounting.actions.tax_payment import TAX_PAYMENT
from automatisierungsbote.packs.accounting.candidates import CANDIDATE_FACTS
from automatisierungsbote.packs.accounting.checks import ACTION_CHECKS, CHECKS
from automatisierungsbote.packs.accounting.choice_classes import ACCOUNT_KINDS_PROVIDED
from automatisierungsbote.packs.accounting.reading import FACTS, site_amount
from automatisierungsbote.packs.accounting.suggestions import IDENTITY

NAME = "accounting"
TRIGGER = "bank.transaction_submitted"
COMPARER = "bank.reconciliation"
REMEDIES = {
	"bank.counterparty_of_party": Remedy(site.offer_iban, site.remember_iban),
	"bank.history_iban_known": Remedy(site.offer_iban, site.remember_iban),
}
"""What a person may do with a confirmation despite a check: a payer whose IBAN the books do not know for the party of
the invoice is recorded as a Bank Account of the party, so that the next payment from it is recognised."""
SUGGESTERS = {TAX_PAYMENT: site.tax_account_suggestions}
"""The actions that suggest values for the parameters of a rule: the accounts of the rule of the tax office, which
the manager confirms in Edit Parameters."""


def is_submitted_transaction(document: object) -> bool:
	"""Whether a document is a submitted Bank Transaction; reads only the document."""
	return (
		getattr(document, "doctype", None) == "Bank Transaction" and getattr(document, "docstatus", None) == 1
	)


WAITING_FIELDS = ("docstatus", "unallocated_amount")


def row_waits(values: Mapping[str, object]) -> bool:
	"""Whether a Bank Transaction still waits for a person, from its fields: submitted and with an amount not yet
	allocated to a voucher. A row reconciled by any means, or cancelled, waits for nobody."""
	unallocated = site_amount(values.get("unallocated_amount"))
	return values.get("docstatus") == 1 and unallocated is not None and unallocated > 0


def statement_declarations() -> tuple[object, ...]:
	"""The trigger on the insert of a Bank Statement, whose day is computed from when it was created, and its facts
	(`statements`)."""
	return (
		Trigger(
			statements.TRIGGER,
			statements.DOCTYPE,
			"after_insert",
			statements.applies,
			company_field="company",
			date_of=statements_site.date_of,
			missed=statements_site.missed,
		),
		FactProvider(statements.PROVIDER, (statements.TRIGGER,), statements.FACTS, statements_site.provide),
	)


def sales_declarations() -> tuple[object, ...]:
	"""The trigger on a submitted Sales Invoice and its facts (`sales`)."""
	return (
		Trigger(
			sales.TRIGGER,
			sales.DOCTYPE,
			"on_submit",
			sales.applies,
			pending=sales.waits,
			pending_fields=("docstatus",),
			only_with_rule=True,
		),
		FactProvider(sales.PROVIDER, (sales.TRIGGER,), sales.FACTS, sales_site.provide),
	)


def register(registry: Registry) -> None:
	"""Adds the trigger on submitted Bank Transactions, their facts, the trigger on inserted Bank Statements with
	their facts (`statement_declarations`), the trigger on submitted Sales Invoices with theirs (`sales_declarations`), the facts of the candidates for a model step (`candidates`), the actions of the pack as their modules declare them (`actions`) and the checks of the pack, the
	comparer of shadow decisions on the trigger, and the example of a model step: the template that classifies a row
	and the action that only shows its label. Each comes with how a person reads it (`views`)."""
	registry.declare(
		Trigger(
			TRIGGER,
			"Bank Transaction",
			"on_submit",
			is_submitted_transaction,
			date_field="date",
			describe=views.describe_row,
			identity=IDENTITY,
			pending=row_waits,
			pending_fields=WAITING_FIELDS,
		),
		pack=NAME,
	)
	registry.declare(
		FactProvider("bank.transaction", (TRIGGER,), FACTS, site.provide, observe=site.observe), pack=NAME
	)
	for declaration in (*statement_declarations(), *sales_declarations()):
		registry.declare(declaration, pack=NAME)
	registry.declare(
		FactProvider(
			"bank.candidates",
			(TRIGGER,),
			(*CANDIDATE_FACTS, ACCOUNT_KINDS_PROVIDED),
			candidates_site.provide,
			with_proposal=candidates_site.provide_with_proposal,
		),
		pack=NAME,
	)
	for action in DECLARED:
		registry.declare(
			Action(
				action.name,
				site.Builder(action.name),
				site.execute,
				site.undo,
				parameters=action.parameters,
				describe=views.describe_proposal,
				summary=action.summary,
				title=action.title,
				fallback=action.fallback,
				declines=action.declines,
				explain_decline=views.explain_check if action.declines else None,
				suggest_parameters=SUGGESTERS.get(action.name),
			),
			pack=NAME,
		)
	for check in (*CHECKS, *ACTION_CHECKS):
		registry.declare(replace(check, remedy=REMEDIES.get(check.name)), pack=NAME)
	registry.declare(
		Comparer(
			COMPARER,
			TRIGGER,
			site.compare,
			explain=views.explain_comparison,
			describe=site.describe_compared,
			suggest=site.suggest,
			same_booking=comparison.same_booking,
		),
		pack=NAME,
	)
	registry.declare(labels.TEMPLATE, pack=NAME)
	for block in choice_template.CONTEXT_BLOCKS:
		registry.declare(block, pack=NAME)
	registry.declare(choice_template.TEMPLATE, pack=NAME)
	registry.declare(
		Action(
			labels.LABEL,
			labels.build,
			labels.execute,
			labels.undo,
			compared=False,
			describe=views.describe_label,
			summary=labels.SUMMARY,
			title=labels.ACTION_TITLE,
		),
		pack=NAME,
	)
