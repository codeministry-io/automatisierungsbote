"""The receivables pack: decides which dunning levels of overdue Sales Invoices are made and sent, and with which
facts they must hold. It owns no dunning: Forderungsbote finds the claims due for a level and makes the Dunning with
its charges, Versandbote sends it by a dispatch rule and keeps the record of each dispatch; both are looked up at call
time (`owners`).

Every case Forderungsbote finds due is decided on one document (`facts.subject_of`): the earliest row of a payment
schedule that has reached no level (`facts.ROW_TRIGGER`), an opening invoice without a schedule
(`facts.INVOICE_TRIGGER`), or the latest Dunning of rows due for their next level (`facts.REMINDER_TRIGGER`). They
become cases because time passes, not because a document is saved: their triggers name the documents that decide a
case due (`Trigger.due`), which the sweep evaluates again, and the first evaluation of the sweep (`Trigger.missed`).
The pack does nothing for a company until its Automation Company Settings switch it on, and only for cases due on or
after the day they name (`site.switched_on`).

The facts, the preview, the checks and the comparison are pure (`facts`, `plans`, `checks`, `comparison`); `site`
reads and writes the site and imports Frappe only inside its functions."""

from automatisierungsbote.core.registry import Action, Comparer, FactProvider, Registry, Trigger
from automatisierungsbote.packs.receivables import checks, comparison, facts, plans, site

NAME = "receivables"
TITLE = "Receivables"
ROW_COMPARER = "receivables.instalment_reminded"
INVOICE_COMPARER = "receivables.invoice_reminded"
REMINDER_COMPARER = "receivables.reminder_followed"


def declarations() -> tuple[object, ...]:
	"""The three triggers, their facts, the action that makes and sends the Dunning, its checks and the comparers."""
	return (
		Trigger(
			facts.ROW_TRIGGER,
			"Payment Schedule",
			"on_submit",
			site.row_applies,
			describe=plans.describe_case,
			pending=site.row_waits,
			pending_fields=facts.ROW_WAITING_FIELDS,
			company_of=site.company_of_row,
			date_of=site.date_of_row,
			missed=site.missed_rows,
			due=site.due_rows,
		),
		Trigger(
			facts.INVOICE_TRIGGER,
			"Sales Invoice",
			"on_submit",
			site.invoice_applies,
			describe=plans.describe_case,
			pending=facts.invoice_waits,
			pending_fields=facts.INVOICE_WAITING_FIELDS,
			missed=site.missed_invoices,
			due=site.due_invoices,
		),
		Trigger(
			facts.REMINDER_TRIGGER,
			"Dunning",
			"on_submit",
			site.reminder_applies,
			describe=plans.describe_case,
			pending=facts.reminder_waits,
			pending_fields=facts.REMINDER_WAITING_FIELDS,
			missed=site.missed_reminders,
			due=site.due_reminders,
		),
		FactProvider(facts.PROVIDER, facts.TRIGGERS, facts.FACTS, site.provide),
		Action(
			plans.SEND_REMINDER,
			plans.build,
			site.execute,
			site.undo,
			parameters=plans.PARAMETERS,
			describe=plans.describe,
			summary=plans.SUMMARY,
			title=plans.TITLE,
		),
		*checks.declarations(),
		Comparer(ROW_COMPARER, facts.ROW_TRIGGER, site.compare, explain=comparison.explain),
		Comparer(INVOICE_COMPARER, facts.INVOICE_TRIGGER, site.compare, explain=comparison.explain),
		Comparer(REMINDER_COMPARER, facts.REMINDER_TRIGGER, site.compare, explain=comparison.explain),
	)


def register(registry: Registry) -> None:
	for declaration in declarations():
		registry.declare(declaration, pack=NAME)
