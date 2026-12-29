"""The receivables pack: payment reminders and dunning letters for overdue Sales Invoices, as ERPNext Dunnings sent by
e-mail.

An overdue row of a payment schedule is a case (`facts.ROW_TRIGGER`), as is an overdue invoice without a payment
schedule (`facts.INVOICE_TRIGGER`) and each unresolved reminder (`facts.REMINDER_TRIGGER`), so that the first reminder
of each instalment follows from its row and each later level from the reminder before it. They become cases because
time passes, not because a document is saved: their triggers name the documents that are due for a look
(`Trigger.due`), which the sweep evaluates again, and the first evaluation of the sweep (`Trigger.missed`). The pack
does nothing for a company until its Automation Company Settings switch it on, and only for invoices due on or after
the day they name (`site.switched_on`).

The facts, the preview, the checks, the charges and the comparison are pure (`facts`, `plans`, `checks`, `charges`,
`comparison`); `site` reads and writes the site and imports Frappe only inside its functions."""

from automatisierungsbote.core.registry import Action, Comparer, FactProvider, Registry, Trigger
from automatisierungsbote.packs.receivables import checks, comparison, facts, plans, site

NAME = "receivables"
TITLE = "Receivables"
ROW_COMPARER = "receivables.instalment_reminded"
INVOICE_COMPARER = "receivables.invoice_reminded"
REMINDER_COMPARER = "receivables.reminder_followed"


def declarations() -> tuple[object, ...]:
	"""The three triggers, their facts, the action that sends a reminder, its checks and the comparers."""
	return (
		Trigger(
			facts.ROW_TRIGGER,
			"Payment Schedule",
			"on_submit",
			site.row_applies,
			describe=plans.describe_case,
			pending=facts.row_waits,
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
