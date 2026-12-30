"""The receivables pack on an ERPNext site: which documents its triggers name, the facts of a case, the Dunning it has
made and handed to dispatch, how it takes it back, and the comparison of its shadow decisions. Frappe is imported
inside the functions only, the sister apps through `owners` at call time.

The pack works for a company only while its Automation Company Settings switch it on, and only for cases due on or
after the day those settings name (`switched_on`).

Which cases are due comes from Forderungsbote (`due_reminders`); each is decided on one document
(`facts.subject_of`), which the triggers name to the sweep. Forderungsbote's `preview_dunning` gives what the Dunning
would claim, its `make_dunning` makes and submits it with the outstanding amount and the level the decision saw, and
refuses a case that changed since; the Dunning is then handed to Versandbote by the dispatch rule of each action of
the level (`versandbote.api.send`), and a note on the decision names each dispatch. Without Forderungsbote nothing is
known of a claim, the sweep finds no case, and nothing is made; without Versandbote nothing is made either, because it
could not be sent."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from automatisierungsbote.packs.receivables import comparison, owners
from automatisierungsbote.packs.receivables.checks import DISPATCH_CODES, HELD
from automatisierungsbote.packs.receivables.comparison import Reminder
from automatisierungsbote.packs.receivables.facts import (
	APP_STATES,
	DUNNING,
	INVOICE,
	SCHEDULE,
	WHOLE_INVOICE,
	BankValues,
	CaseValues,
	Credit,
	OwnerCase,
	PartyValues,
	Preview,
	case_for,
	facts,
	owner_case,
	subjects,
)

DUNNING_TYPE = "Dunning Type"
OVERDUE_PAYMENT = "Overdue Payment"
SETTINGS = "Automation Company Settings"
DECISION = "Automation Decision"
UNRESOLVED = "Unresolved"
PAYMENT_LIMIT = 10
"""How many possible payments of each kind are named at most."""
CACHE = "automatisierungsbote_due_cases"


def _today() -> date:
	from frappe.utils import getdate

	return getdate()


def _decimal(value: object) -> Decimal:
	from frappe.utils import flt

	return Decimal(str(flt(value, 9)))


def switched_on(company: object) -> tuple[bool, date | None]:
	"""Whether the pack works for the company, and the first due date it dunns. A company switched on without that
	day, which only a write that skips the validation of the settings leaves, has no case."""
	import frappe
	from frappe.utils import getdate

	if not company:
		return False, None
	found = frappe.db.get_value(SETTINGS, company, ["receivables_enabled", "receivables_from"], as_dict=True)
	if not found or not found.receivables_enabled or not found.receivables_from:
		return False, None
	return True, getdate(found.receivables_from)


def _in_scope(company: object, due: object) -> bool:
	from frappe.utils import getdate

	enabled, since = switched_on(company)
	return enabled and bool(due) and getdate(due) >= since  # type: ignore[operator]


def due_cases(company: str, day: date | None = None, invoice: str | None = None) -> list[OwnerCase]:
	"""The cases Forderungsbote finds due in the company on the day (default today), or only those of one invoice,
	kept for the request or job; empty without Forderungsbote. Where Forderungsbote answers for one invoice, the cases
	of an invoice are asked for that invoice alone; otherwise they are taken from the company's whole list, read once.
	Making a Dunning forgets what was kept (`forget_due_cases`)."""
	import frappe

	owner = owners.forderungsbote()
	if owner is None or not company:
		return []
	day = day or _today()
	alone = invoice is not None and owners.per_case(owner)
	key = (frappe.session.user, company, day, invoice if alone else None)
	kept = frappe.flags.get(CACHE) or {}
	if key not in kept:
		arguments = {"company": company, "day": day, **({owners.PER_CASE: invoice} if alone else {})}
		kept[key] = [found for answer in owner["due_reminders"](**arguments) if (found := owner_case(answer))]
		frappe.flags[CACHE] = kept
	return [case for case in kept[key] if invoice is None or case.sales_invoice == invoice]


def forget_due_cases() -> None:
	import frappe

	frappe.flags[CACHE] = {}


def _is_due(company: str, invoice: str, doctype: str, name: str) -> bool:
	"""Whether the document decides a case of the invoice due now in the scope of the company; without Forderungsbote,
	or with one that speaks another interface, any document of the scope, so that a case evaluated anyway says why
	nothing is known of it."""
	if owners.forderungsbote() is None:
		return True
	_enabled, since = switched_on(company)
	return name in subjects(due_cases(company, invoice=invoice), doctype, since)


def _invoice_open(name: str) -> tuple[str, bool]:
	"""The company of an invoice, and whether it is submitted and no return."""
	import frappe

	found = frappe.db.get_value(INVOICE, name, ["company", "docstatus", "is_return"], as_dict=True)
	if not found:
		return "", False
	return found.company, found.docstatus == 1 and not found.is_return


def row_applies(document: Any) -> bool:
	"""Whether a row of a payment schedule is a case: of a submitted Sales Invoice that is no return, of a company the
	pack works for, due on or after the day it starts from, and the earliest row of a case Forderungsbote finds due."""
	if not (
		getattr(document, "doctype", None) == SCHEDULE
		and document.get("parenttype") == INVOICE
		and document.docstatus == 1
	):
		return False
	company, open_ = _invoice_open(document.parent)
	return (
		open_
		and _in_scope(company, document.get("due_date"))
		and _is_due(company, document.parent, SCHEDULE, document.name)
	)


def row_waits(values: Mapping[str, Any]) -> bool:
	"""Whether a proposal about a row of a payment schedule still waits for a person: the row is submitted, and on
	what ERPNext computes, its invoice and the row itself still have an amount outstanding. The stored outstanding
	amount of a row is not enough: ERPNext lowers it only for a payment that names its payment term."""
	import frappe

	if values.get("docstatus") != 1 or not values.get("parent"):
		return False
	invoice = frappe.get_doc(INVOICE, values["parent"])
	if invoice.docstatus != 1 or _decimal(invoice.outstanding_amount) <= 0:
		return False
	return _decimal(_schedule_outstanding(invoice).get(values.get("name"), 0)) > 0


def company_of_row(document: Any) -> Any:
	import frappe

	return frappe.db.get_value(INVOICE, document.get("parent"), "company")


def date_of_row(document: Any) -> Any:
	import frappe

	return frappe.db.get_value(INVOICE, document.get("parent"), "posting_date")


def invoice_applies(document: Any) -> bool:
	"""Whether a Sales Invoice is a case as a whole: an opening invoice without a payment schedule, submitted, no
	return, of a company the pack works for, due on or after the day it starts from, which Forderungsbote finds due."""
	return bool(
		getattr(document, "doctype", None) == INVOICE
		and document.docstatus == 1
		and not document.get("is_return")
		and document.get("is_opening") == "Yes"
		and not document.get("payment_schedule")
		and _in_scope(document.get("company"), document.get("due_date"))
		and _is_due(document.get("company"), document.name, INVOICE, document.name)
	)


def _invoices_of(document: Any) -> set[str]:
	return {row.sales_invoice for row in document.get("overdue_payments") or () if row.sales_invoice}


def reminder_applies(document: Any) -> bool:
	"""Whether a Dunning is a case: submitted, unresolved, about one invoice that is submitted and no return, of a
	company the pack works for, for rows due on or after the day it starts from, and the latest Dunning of a case
	Forderungsbote finds due for its next level."""
	if not (
		getattr(document, "doctype", None) == DUNNING
		and document.docstatus == 1
		and document.get("status") == UNRESOLVED
		and len(_invoices_of(document)) == 1
	):
		return False
	(invoice,) = _invoices_of(document)
	_company, open_ = _invoice_open(invoice)
	due = min(row.due_date for row in document.overdue_payments)
	company = document.get("company")
	return open_ and _in_scope(company, due) and _is_due(company, invoice, DUNNING, document.name)


def _subjects_query(doctype: str, company: str, day: date, start: Any = None) -> Any:
	"""The query of the documents of a type that decide the cases Forderungsbote finds due in the company on the day,
	in the scope of the pack; with `start`, only those of invoices or Dunnings dated from it."""
	import frappe

	table = frappe.qb.DocType(doctype)
	_enabled, since = switched_on(company)
	names = subjects(due_cases(company, day), doctype, since)
	query = frappe.qb.from_(table)
	if not names:
		return query.where(table.name.isnull() & table.name.isnotnull())
	query = query.where(table.name.isin(names))
	if start is None:
		return query
	if doctype == SCHEDULE:
		invoice = frappe.qb.DocType(INVOICE)
		return query.join(invoice).on(invoice.name == table.parent).where(invoice.posting_date >= start)
	return query.where(table.posting_date >= start)


def missed_rows(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of the rows that decide a due case, of invoices dated from
	`start`."""
	return _subjects_query(SCHEDULE, company, _today(), start)


def due_rows(company: str, day: date) -> Any:
	"""The query of the rows that decide a case due on the day, which the sweep looks at again as days pass."""
	return _subjects_query(SCHEDULE, company, day)


def missed_invoices(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of opening invoices due as a whole, dated from `start`."""
	return _subjects_query(INVOICE, company, _today(), start)


def due_invoices(company: str, day: date) -> Any:
	"""The query of the opening invoices due as a whole on the day, looked at again as days pass."""
	return _subjects_query(INVOICE, company, day)


def missed_reminders(company: str, start: Any) -> Any:
	"""The query of the sweep for the first evaluation of the Dunnings whose next level is due, dated from `start`."""
	return _subjects_query(DUNNING, company, _today(), start)


def due_reminders(company: str, day: date) -> Any:
	"""The query of the Dunnings whose next level is due on the day, which the sweep looks at again as days pass."""
	return _subjects_query(DUNNING, company, day)


def _schedule_outstanding(invoice: Any) -> dict[str, float]:
	"""What is outstanding on each row of the payment schedule, in the currency of the receivable account, as ERPNext
	applies the payments of the invoice to the oldest rows first."""
	from erpnext.accounts.doctype.dunning.dunning import get_payment_schedule_outstanding

	schedule = list(invoice.get("payment_schedule") or ())
	return get_payment_schedule_outstanding(invoice, schedule, in_account_currency=True) if schedule else {}


def case_outstanding(invoice: Any, rows: tuple[str, ...]) -> Decimal:
	"""What ERPNext counts as outstanding on the rows of an invoice, or on an invoice without a payment schedule."""
	if rows == (WHOLE_INVOICE,) or not invoice.get("payment_schedule"):
		return _decimal(invoice.outstanding_amount)
	outstanding = _schedule_outstanding(invoice)
	return sum((_decimal(outstanding.get(row, 0)) for row in rows), Decimal(0))


def _bank_date(company: str) -> date | None:
	"""The date of the newest submitted bank row of the company bank account whose newest row is the oldest: a fresh
	secondary account never hides a stale one. An account without any row is left out."""
	import frappe
	from frappe.query_builder.functions import Max
	from frappe.utils import getdate

	accounts = frappe.get_all(
		"Bank Account", filters={"company": company, "is_company_account": 1, "disabled": 0}, pluck="name"
	)
	if not accounts:
		return None
	table = frappe.qb.DocType("Bank Transaction")
	newest = (
		frappe.qb.from_(table)
		.select(table.bank_account, Max(table.date))
		.where(table.docstatus == 1)
		.where(table.bank_account.isin(accounts))
		.groupby(table.bank_account)
		.run()
	)
	dates = [getdate(day) for _account, day in newest if day]
	return min(dates) if dates else None


def bank_values(company: str, customer: str, invoice: str, outstanding: Decimal) -> BankValues:
	"""The bank data of the company and the credits nobody assigned that could be the invoice's payment, each with its
	amount and date, the largest first: bank rows with an amount not allocated whose party is the customer, whose
	amount is the outstanding amount of the case or whose text names the invoice; and payments, credit notes and
	journal entries of the customer whose credit on the receivable account is not allocated to an invoice, as the
	payment ledger shows them. A payment that names a Sales Order is an advance for that order and is left out."""
	import frappe
	from frappe.query_builder import Order
	from frappe.query_builder.functions import Min, Sum
	from frappe.utils import getdate

	accounts = frappe.get_all(
		"Bank Account", filters={"company": company, "is_company_account": 1}, pluck="name"
	)
	found: list[Credit] = []
	if accounts:
		table = frappe.qb.DocType("Bank Transaction")
		pattern = f"%{invoice}%"
		rows = (
			frappe.qb.from_(table)
			.select(table.name, table.unallocated_amount, table.date)
			.where(table.docstatus == 1)
			.where(table.bank_account.isin(accounts))
			.where(table.deposit > 0)
			.where(table.unallocated_amount > 0)
			.where(
				((table.party_type == "Customer") & (table.party == customer))
				| (table.deposit == float(outstanding))
				| table.description.like(pattern)
				| table.reference_number.like(pattern)
			)
			.orderby(table.unallocated_amount, order=Order.desc)
			.limit(PAYMENT_LIMIT)
			.run()
		)
		found += [Credit(name, _decimal(amount), getdate(day)) for name, amount, day in rows]
	ledger = frappe.qb.DocType("Payment Ledger Entry")
	reference = frappe.qb.DocType("Payment Entry Reference")
	for_orders = (
		frappe.qb.from_(reference)
		.select(reference.parent)
		.where(reference.reference_doctype == "Sales Order")
		.where(reference.docstatus == 1)
	)
	balance = Sum(ledger.amount)
	credits = (
		frappe.qb.from_(ledger)
		.select(ledger.against_voucher_no, balance, Min(ledger.posting_date))
		.where(ledger.company == company)
		.where(ledger.party_type == "Customer")
		.where(ledger.party == customer)
		.where(ledger.account_type == "Receivable")
		.where(ledger.delinked == 0)
		.where(ledger.against_voucher_type.isin(["Payment Entry", "Journal Entry", INVOICE]))
		.where((ledger.against_voucher_type != "Payment Entry") | ledger.against_voucher_no.notin(for_orders))
		.groupby(ledger.against_voucher_type, ledger.against_voucher_no)
		.having(balance < 0)
		.orderby(balance)
		.limit(PAYMENT_LIMIT)
		.run()
	)
	found += [Credit(name, -_decimal(amount), getdate(day)) for name, amount, day in credits]
	return BankValues(_bank_date(company), tuple(found))


def case_of(document: Any) -> tuple[str, tuple[str, ...]] | None:
	"""The invoice and the rows of a document of the pack's triggers; None for a Dunning that is not about exactly one
	invoice."""
	if document.doctype == DUNNING:
		invoices = _invoices_of(document)
		if len(invoices) != 1:
			return None
		rows = tuple(sorted({row.payment_schedule or WHOLE_INVOICE for row in document.overdue_payments}))
		return next(iter(invoices)), rows
	if document.doctype == SCHEDULE:
		return document.parent, (document.name,)
	return document.name, (WHOLE_INVOICE,)


def _refusal(error: Exception) -> str:
	"""The code of a refusal of a sister app: its own code where it gives one."""
	import frappe

	if isinstance(error, frappe.PermissionError):
		return "not_permitted"
	return str(getattr(error, "code", "") or "refused")


def _preview(owner: Mapping[str, Any], case: OwnerCase, day: date) -> Preview:
	"""What Forderungsbote's `preview_dunning` computes for the case on the day, or the code of its refusal."""
	import frappe

	try:
		answer = owner["preview_dunning"](
			sales_invoice=case.sales_invoice,
			payment_schedules=list(case.payment_schedules),
			dunning_type=case.dunning_type,
			posting_date=day,
		)
	except frappe.ValidationError as error:
		return Preview(refusal=_refusal(error))
	except frappe.PermissionError as error:
		return Preview(refusal=_refusal(error))
	return Preview(
		flat_sum=_decimal(answer.get("flat_sum")),
		total_interest=_decimal(answer.get("total_interest")),
		grand_total=_decimal(answer.get("grand_total")),
		payment_deadline=answer.get("payment_deadline"),
		interest_problem=answer.get("interest_problem") or "",
		charges_note=answer.get("charges_note") or "",
		periods=tuple(answer.get("periods") or ()),
	)


def _modes(invoice: Any, rows: tuple[str, ...]) -> tuple[str, ...]:
	"""The modes of payment of the rows of an invoice's payment schedule."""
	return tuple(
		row.mode_of_payment
		for row in invoice.get("payment_schedule") or ()
		if row.name in rows and row.mode_of_payment
	)


def provide(document: Any) -> dict[str, object]:
	"""The facts of the document a case is decided on: of the party and the bank, and what Forderungsbote and
	Versandbote answer for the case."""
	import frappe

	found = case_of(document)
	if found is None:
		return {}
	name, rows = found
	invoice = frappe.get_doc(INVOICE, name)
	customer = (
		frappe.db.get_value(
			"Customer", invoice.customer, ["customer_name", "customer_type", "disabled"], as_dict=True
		)
		or frappe._dict()
	)
	party = PartyValues(
		invoice=invoice.name,
		customer=invoice.customer,
		rows=rows,
		customer_name=customer.get("customer_name") or "",
		customer_disabled=bool(customer.get("disabled")),
		recipient=invoice.get("contact_email") or "",
		language=invoice.get("language") or "",
		customer_type=customer.get("customer_type") or "",
		modes=_modes(invoice, rows),
	)
	today = _today()
	claims, dispatch = owners.claims_status(), owners.dispatch_status()
	owner = owners.forderungsbote()
	if owner is None:
		return facts(CaseValues(party, today, claims_status=claims, dispatch_status=dispatch))
	case = case_for(due_cases(invoice.company, today, invoice.name), document.doctype, document.name)
	if case is None:
		return facts(CaseValues(party, today, claims_status=claims, dispatch_status=dispatch))
	party = replace(party, modes=_modes(invoice, case.rows))
	actions = owners.level_actions(owner, case.dunning_type)
	rules = [str(action["dispatch_rule"]) for action in actions if action.get("dispatch_rule")]
	present = dispatch == "present"
	return facts(
		CaseValues(
			party,
			today,
			claims_status=claims,
			dispatch_status=dispatch,
			bank=bank_values(invoice.company, invoice.customer, invoice.name, case.outstanding),
			case=case,
			preview=_preview(owner, case, today),
			actions=tuple(actions),
			dispatch_refusals=owners.rule_refusals(rules, DUNNING) if present else {},
			previous_dispatches=owners.dispatches(DUNNING, case.last_reminder)
			if present and case.last_reminder
			else None,
		)
	)


def _note(subject: object, dispatches: list[dict]) -> None:
	"""A note on the latest decision about the document, naming each dispatch of the Dunning with its rule and
	status."""
	import frappe
	from frappe import _

	from automatisierungsbote import messages

	if not isinstance(subject, list | tuple) or len(subject) != 2 or not dispatches:
		return
	found = frappe.get_all(
		DECISION,
		filters={"subject_type": subject[0], "subject": subject[1]},
		pluck="name",
		order_by="generation desc",
		limit=1,
	)
	if not found:
		return
	lines = ", ".join(f"{item['dispatch']} ({item['rule']}, {_(item['status'])})" for item in dispatches)
	frappe.get_doc(DECISION, found[0]).add_comment("Info", _(messages.REMINDER_DISPATCHED).format(lines))


STALE = frozenset(
	{
		"outstanding_changed",
		"level_changed",
		"level_not_due",
		"rows_differ",
		"draft_exists",
		"booked_after_date",
	}
)
"""The refusals of Forderungsbote that say the case changed since the decision, which is then evaluated again."""
CONCURRENT = "concurrent_change"
"""Forderungsbote's refusal where the database ended the whole transaction for a Dunning made at the same moment;
raised as the deadlock it is, so that the engine evaluates the case again in a new transaction."""


def _sendable(actions: list[dict], dunning_type: str, name: str | None = None) -> None:
	"""Refuses a level without an action, with an action that names no dispatch rule, naming the rules on request
	Versandbote offers for the level, or with a rule Versandbote would not send a Dunning by (the Dunning of that name,
	once made). A rule refused because another rule sends every Dunning by itself on submit names that rule, which
	would send the Dunning a second time."""
	import frappe
	from frappe import _

	from automatisierungsbote import messages

	if not actions:
		frappe.throw(_(messages.REMINDER_NO_ACTION).format(dunning_type))
	unnamed = ", ".join(
		str(action.get("action") or "") for action in actions if not action.get(owners.RULE_FIELD)
	)
	if unnamed:
		offered = ", ".join(
			str(option.get("label") or option.get("value")) for option in owners.rule_options(dunning_type)
		)
		if offered:
			frappe.throw(_(messages.REMINDER_NO_RULE).format(unnamed, offered))
		frappe.throw(_(messages.REMINDER_NO_RULE_OFFERED).format(unnamed))
	refusals = owners.rule_refusals([str(action[owners.RULE_FIELD]) for action in actions], DUNNING, name)
	if refusals:
		titles = {str(action[owners.RULE_FIELD]): action.get("dispatch_rule_title") for action in actions}
		refused = ", ".join(
			_refused(rule, code, titles.get(rule) or rule, name) for rule, code in sorted(refusals.items())
		)
		frappe.throw(_(messages.REMINDER_DISPATCH_REFUSED).format(refused))


def _refused(rule: str, code: str, title: str, name: str | None) -> str:
	"""A refusal of Versandbote's check of a rule, worded, with the other rules that send the Dunning by themselves."""
	from frappe import _

	text = f"{title}: {_(DISPATCH_CODES[code]) if code in DISPATCH_CODES else code}"
	if code != "another_rule_sends_by_itself":
		return text
	others = owners.rules_sending_by_itself(rule, DUNNING if name else None, name)
	named = ", ".join(str(other.get("title") or other.get("name")) for other in others)
	return f"{text} ({named})" if named else text


def execute(preview: Mapping[str, Any]) -> dict[str, object]:
	"""Has Forderungsbote make and submit the Dunning of the case with the outstanding amount and the level the
	decision saw, and hands it to Versandbote by the dispatch rule of each action of its level.

	Before anything is made it refuses when the pack is switched off for the company, without Forderungsbote or
	Versandbote speaking their interfaces, when the level has no action or an action names no dispatch rule, and when
	Versandbote's check refuses a rule for Dunnings, such as one beside a rule that sends every Dunning on submit. A
	preview computed for another day, and a refusal of Forderungsbote that says the case changed (`STALE`), raise
	`CaseChanged`, so that the case is evaluated again; `concurrent_change`, after which the database has ended the
	transaction, raises as a deadlock; any other refusal raises with its code. Once the Dunning is
	made, Versandbote's check of each rule for it refuses with its code, and the Dunning is rolled back with the rest
	of the execution. A second execution for the same case and day finds the
	Dunning and the dispatches of the first."""
	import frappe
	from frappe import _

	from automatisierungsbote import messages
	from automatisierungsbote.core.results import CaseChanged
	from automatisierungsbote.packs.receivables.plans import computed

	company = frappe.db.get_value(INVOICE, preview["invoice"], "company")
	if not switched_on(company)[0]:
		frappe.throw(_(messages.REMINDER_SWITCHED_OFF).format(company))
	owner, dispatch = owners.forderungsbote(), owners.versandbote()
	if owner is None:
		frappe.throw(
			_(messages.REMINDER_NO_FORDERUNGSBOTE).format(_(dict(APP_STATES)[owners.claims_status()]))
		)
	if dispatch is None:
		frappe.throw(
			_(messages.REMINDER_NO_VERSANDBOTE).format(_(dict(APP_STATES)[owners.dispatch_status()]))
		)
	day = computed(preview).get("day")
	if day != _today():
		forget_due_cases()
		raise CaseChanged("computed_for_another_day", _(messages.REMINDER_ANOTHER_DAY).format(day, _today()))
	_sendable(owners.level_actions(owner, preview["dunning_type"]), preview["dunning_type"])
	try:
		name = owner["make_dunning"](
			sales_invoice=preview["invoice"],
			payment_schedules=[row for row in preview["rows"] if row],
			dunning_type=preview["dunning_type"],
			posting_date=None,
			submit=True,
			expected_outstanding=preview["outstanding"],
			expected_level_reached=preview["level_reached"],
		)
	except frappe.ValidationError as error:
		code, text = _refusal(error), " ".join(str(error).split())
		if code == CONCURRENT:
			raise frappe.QueryDeadlockError(text) from None
		if code in STALE:
			forget_due_cases()
			raise CaseChanged(code, text) from None
		if code in HELD:
			frappe.throw(_(messages.REMINDER_HELD[code]).format(code))
		frappe.throw(_(messages.REMINDER_REFUSED).format(code, text))
	forget_due_cases()
	actions = [owners.plain(action) for action in owner["dunning_actions"](dunning=name)]
	_sendable(actions, preview["dunning_type"], name)
	sent = []
	for action in actions:
		rule = str(action[owners.RULE_FIELD])
		printed = {"print_format": action["print_format"]} if action.get("print_format") else {}
		record = dispatch["send"](doctype=DUNNING, name=name, rule=rule, **printed)
		sent.append(
			{
				"dispatch": record.name,
				"rule": action.get("dispatch_rule_title") or rule,
				"status": record.status,
			}
		)
	_note(preview.get("subject"), sent)
	return {"doctype": DUNNING, "name": name, "dispatches": [item["dispatch"] for item in sent]}


def undo(reference: Mapping[str, Any], reason: str) -> None:
	"""Cancels the Dunning. What was sent cannot be recalled; its dispatches stay as the record of it."""
	import frappe

	dunning = frappe.get_doc(DUNNING, reference["name"])
	if dunning.docstatus == 1:
		dunning.cancel()
	forget_due_cases()


def reminders_of(invoice: str) -> tuple[Reminder, ...]:
	"""The submitted Dunnings of an invoice whose Dunning Type is a level of Forderungsbote, each with the rows it names
	and the number of its level; none without Forderungsbote's levels."""
	import frappe
	from frappe.utils import getdate

	if not frappe.get_meta(DUNNING_TYPE).has_field("dunning_level"):
		return ()
	payment = frappe.qb.DocType(OVERDUE_PAYMENT)
	dunning = frappe.qb.DocType(DUNNING)
	kind = frappe.qb.DocType(DUNNING_TYPE)
	rows = (
		frappe.qb.from_(payment)
		.join(dunning)
		.on(dunning.name == payment.parent)
		.join(kind)
		.on(kind.name == dunning.dunning_type)
		.select(
			dunning.name, dunning.posting_date, dunning.creation, kind.dunning_level, payment.payment_schedule
		)
		.where(payment.parenttype == DUNNING)
		.where(payment.sales_invoice == invoice)
		.where(dunning.docstatus == 1)
		.where(kind.dunning_level > 0)
		.run(as_dict=True)
	)
	found: dict[str, dict] = {}
	for row in rows:
		entry = found.setdefault(row.name, {"row": row, "rows": set()})
		entry["rows"].add(row.payment_schedule or WHOLE_INVOICE)
	return tuple(
		Reminder(
			name,
			getdate(entry["row"].posting_date),
			str(entry["row"].creation),
			int(entry["row"].dunning_level),
			tuple(sorted(entry["rows"])),
		)
		for name, entry in found.items()
	)


def compare(document: Any, preview: Mapping[str, Any]) -> Any:
	"""The comparison of a shadow decision with the Dunnings of its invoice and what is still outstanding on the case
	rows."""
	import frappe

	invoice = preview.get("invoice")
	if not isinstance(invoice, str) or not frappe.db.exists(INVOICE, invoice):
		return comparison.judge(preview, (), Decimal(1))
	rows = tuple(preview.get("rows") or (WHOLE_INVOICE,))
	outstanding = case_outstanding(frappe.get_doc(INVOICE, invoice), rows)
	return comparison.judge(preview, reminders_of(invoice), outstanding)
