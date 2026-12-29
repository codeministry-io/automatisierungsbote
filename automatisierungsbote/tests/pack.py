"""A pack for the Frappe tests only, which no site gets: notes and bank transactions as subjects and a ToDo as what
an action creates.

It declares a trigger on Note, three facts of a note, the action that makes a ToDo and cancels it again, a check of
that action and a prompt template, so that a rule can be saved, released and confirmed on a real site and its ToDo
undone by an explicit cancel. For the engine it declares a trigger on the submit of a Bank Transaction with three
facts of the transaction, a comparer that agrees with a ToDo a person made about the transaction when it says
what the action would have said, and a prompt template that classifies the transaction by its description. For the
link parameters it declares, on request, an action that takes a supplier, a list of suppliers, an account of the
rule's company and an active employee of it. Nothing of it touches the books: the transactions have no bank account
and are never reconciled."""

from decimal import Decimal

import frappe

from automatisierungsbote.core.display import ProposalView, Sentence
from automatisierungsbote.core.questions import Classification
from automatisierungsbote.core.registry import (
	RULE_COMPANY,
	Action,
	Check,
	Comparer,
	Draft,
	Fact,
	FactProvider,
	FactType,
	LinkFilter,
	Parameter,
	ParameterType,
	PromptTemplate,
	Registry,
	Trigger,
)
from automatisierungsbote.core.results import Agreement, CheckResult, Comparison, FieldDifference, Reason

NAME = "test_pack"
TRIGGER = "note.saved"
PROVIDER = "note.facts"
TITLE = "note.title"
PUBLIC = "note.public"
LENGTH = "note.length"
ACTION = "todo.create"
CHECK = "todo.described"
TEMPLATE = "note.summary"
INSERTED_TRIGGER = "todo.inserted"
"""A trigger on the insert of a ToDo, which has no company: the description names the company and the due date is
the date, the way a pack computes them for a document type of that kind."""
TRANSACTION_TRIGGER = "transaction.submitted"
TRANSACTION_PROVIDER = "transaction.facts"
DESCRIPTION = "transaction.description"
AMOUNT = "transaction.amount"
REFERENCE = "transaction.reference"
COMPARER = "transaction.compared"
TRANSACTION_TEMPLATE = "transaction.kind"
NOTE_ACTION = "todo.note"
"""An action whose shadow decisions are not compared, as one that posts nothing declares it."""
KINDS = ("fee", "other")
DRAFT_ACTION = "todo.draft"
"""An action that works on a draft: a ToDo that is not submitted until the engine or a person submits it. A ToDo is
no submittable document, so submitting is the docstatus written by hand, as a person's submit is in the tests."""
DRAFT_CHECK = "todo.draft_described"
LINK_ACTION = "todo.linked"
"""An action whose parameters name documents: no pack of the app declares one yet."""
SUPPLIER = Parameter("supplier", ParameterType.LINK, "Supplier of the ToDo", document_type="Supplier")
LINK_PARAMETERS = (
	SUPPLIER,
	Parameter("suppliers", ParameterType.LINKS, "Suppliers of the ToDo", document_type="Supplier"),
	Parameter(
		"account",
		ParameterType.LINK,
		"Account of the ToDo",
		document_type="Account",
		filters=(
			LinkFilter("company", "=", RULE_COMPANY, "accounts of the company of the rule"),
			LinkFilter("is_group", "=", 0, "accounts that are no group"),
			LinkFilter(
				"account_type",
				"not in",
				("Bank", "Cash", "Receivable", "Payable"),
				"accounts whose type is not Bank, Cash, Receivable or Payable",
			),
		),
	),
	Parameter(
		"employee",
		ParameterType.LINK,
		"Employee of the ToDo",
		document_type="Employee",
		filters=(
			LinkFilter("company", "=", RULE_COMPANY, "employees of the company of the rule"),
			LinkFilter("status", "=", "Active", "active employees"),
		),
	),
)


def applies(document) -> bool:
	return document.doctype == "Note"


def provide(document) -> dict:
	return {
		TITLE: document.title,
		PUBLIC: bool(document.public),
		LENGTH: len(document.content or ""),
	}


def applies_to_transaction(document) -> bool:
	return document.doctype == "Bank Transaction" and document.docstatus == 1


def provide_transaction(document) -> dict:
	"""The description, the amount withdrawn or deposited, and the reference only when the transaction has one."""
	facts = {
		DESCRIPTION: document.description or "",
		AMOUNT: Decimal(str(document.withdrawal or document.deposit or 0)),
	}
	if document.reference_number:
		facts[REFERENCE] = document.reference_number
	return facts


def build(facts, parameters) -> dict:
	"""The ToDo to make; for a rule with a model step it names the answer, so that a check can read it."""
	preview = {
		"description": str(parameters.get("description") or ""),
		"note": str(facts.get(TITLE) or facts.get(DESCRIPTION) or ""),
		"priority": parameters.get("priority", "Medium"),
	}
	answer_as = parameters.get("rule", {}).get("answer_as")
	if answer_as:
		preview["kind"] = str(facts.get(answer_as) or "")
	return preview


def build_linked(facts, parameters) -> dict:
	"""The ToDo to make, with the documents the rule names."""
	return build(facts, parameters) | {
		key: parameters.get(key) or "" for key in ("supplier", "account", "employee")
	}


def describe_linked(preview) -> ProposalView:
	"""The ToDo for the supplier, which reads with its title."""
	if not preview.get("supplier"):
		return ProposalView(Sentence("A ToDo"))
	return ProposalView(
		Sentence("A ToDo for {supplier}", {"supplier": SUPPLIER.reference(preview["supplier"])})
	)


def execute(preview) -> dict:
	todo = frappe.get_doc(
		{
			"doctype": "ToDo",
			"description": f"{preview['description']}: {preview['note']}",
			"priority": preview["priority"],
		}
	).insert()
	return {"doctype": "ToDo", "name": todo.name}


def undo(reference, reason: str) -> None:
	todo = frappe.get_doc(reference["doctype"], reference["name"])
	todo.status = "Cancelled"
	todo.save()


def described(facts, preview) -> CheckResult:
	"""Passes when the ToDo would say what to do and about which note."""
	if str(preview.get("description") or "").strip() and str(preview.get("note") or "").strip():
		return CheckResult(CHECK, True, Reason("description_given"))
	return CheckResult(CHECK, False, Reason("description_missing"))


def described_draft(facts, preview) -> CheckResult:
	"""The check of the draft action: the same test under its own name."""
	result = described(facts, preview)
	return CheckResult(DRAFT_CHECK, result.passed, result.reason)


def render(facts) -> str:
	return f"Summarise the note {facts.get(TITLE, '')}"


def render_transaction(facts) -> str:
	return f"What kind of bank transaction is this? {facts.get(DESCRIPTION, '')}"


def compare(document, preview) -> Comparison:
	"""Agrees when a person made a ToDo about the transaction that says what the action would have said."""
	todo = frappe.db.get_value(
		"ToDo",
		{"reference_type": document.doctype, "reference_name": document.name, "status": ["!=", "Cancelled"]},
		["name", "description"],
		as_dict=True,
	)
	if not todo:
		return Comparison(Agreement.PENDING, Reason("nothing_done_yet"))
	expected = f"{preview['description']}: {preview['note']}"
	agreement = Agreement.AGREED if todo.description == expected else Agreement.DISAGREED
	return Comparison(agreement, Reason("todo_compared"), ("ToDo", todo.name))


def prepare_draft(preview, existing) -> dict:
	"""The ToDo for the preview as a draft, or the draft of the case brought up to date."""
	description = f"{preview['description']}: {preview['note']}"
	if existing:
		frappe.db.set_value(existing["doctype"], existing["name"], "description", description)
		return {"doctype": existing["doctype"], "name": existing["name"]}
	todo = frappe.get_doc({"doctype": "ToDo", "description": description, "priority": preview["priority"]})
	todo.insert()
	return {"doctype": "ToDo", "name": todo.name}


def submit_draft(reference) -> dict:
	frappe.db.set_value("ToDo", reference["name"], "docstatus", 1)
	return {"doctype": "ToDo", "name": reference["name"]}


def discard_draft(reference, reason: str) -> None:
	frappe.delete_doc("ToDo", reference["name"], force=True, ignore_permissions=True)


def compare_draft(document, preview) -> Comparison:
	"""Agrees when the submitted ToDo says what the proposal said, and names the field that differs when it does
	not."""
	expected = f"{preview['description']}: {preview['note']}"
	reference = ("ToDo", document.name)
	if document.description == expected:
		return Comparison(Agreement.AGREED, Reason("draft_same"), reference)
	return Comparison(
		Agreement.DISAGREED,
		Reason("draft_differs"),
		reference,
		differences=(FieldDifference("description", expected, document.description or ""),),
	)


def register(registry: Registry, *, execute=execute) -> None:
	registry.declare(Trigger(TRIGGER, "Note", "on_update", applies), pack=NAME)
	registry.declare(
		FactProvider(
			PROVIDER,
			(TRIGGER,),
			(
				Fact(TITLE, FactType.TEXT, "Title of the Note"),
				Fact(PUBLIC, FactType.BOOLEAN, "Public Note"),
				Fact(LENGTH, FactType.NUMBER, "Length of the Note"),
			),
			provide,
		),
		pack=NAME,
	)
	registry.declare(Action(ACTION, build, execute, undo), pack=NAME)
	registry.declare(Check(CHECK, described, (ACTION,)), pack=NAME)
	registry.declare(
		PromptTemplate(TEMPLATE, 2, (TITLE,), render, answer=Classification(("invoice", "other"))), pack=NAME
	)


def register_transactions(
	registry: Registry,
	*,
	provide_transaction=provide_transaction,
	applies_to_transaction=applies_to_transaction,
	compare=compare,
	compare_draft=compare_draft,
	company_of=None,
	date_of=None,
	missed=None,
	reroute=None,
	due=None,
) -> None:
	"""The trigger on submitted bank transactions, their facts and the comparer, beside the declarations of
	`register`; `company_of` and `date_of` make the trigger compute the company and the date of a document, and then `missed` names the query of the sweep; `due` names the transactions that are due for a second look."""
	registry.declare(
		Trigger(
			TRANSACTION_TRIGGER,
			"Bank Transaction",
			"on_submit",
			applies_to_transaction,
			company_field="company",
			date_field="date",
			company_of=company_of,
			date_of=date_of,
			missed=missed,
			reroute=reroute,
			due=due,
		),
		pack=NAME,
	)
	registry.declare(
		FactProvider(
			TRANSACTION_PROVIDER,
			(TRANSACTION_TRIGGER,),
			(
				Fact(DESCRIPTION, FactType.TEXT, "Description of the Transaction"),
				Fact(AMOUNT, FactType.NUMBER, "Amount of the Transaction"),
				Fact(REFERENCE, FactType.CODE, "Reference of the Transaction"),
			),
			provide_transaction,
		),
		pack=NAME,
	)
	registry.declare(Comparer(COMPARER, TRANSACTION_TRIGGER, compare, compare_draft=compare_draft), pack=NAME)
	registry.declare(Action(NOTE_ACTION, build, execute, undo, compared=False), pack=NAME)
	registry.declare(
		PromptTemplate(
			TRANSACTION_TEMPLATE,
			1,
			(DESCRIPTION,),
			render_transaction,
			answer=Classification(KINDS),
			required=(DESCRIPTION,),
		),
		pack=NAME,
	)


def register_drafts(
	registry: Registry, *, prepare=prepare_draft, submit=submit_draft, discard=discard_draft
) -> None:
	"""The action that works on a draft and a check of it, beside the declarations of `register`."""
	registry.declare(
		Action(DRAFT_ACTION, build, execute, undo, draft=Draft(prepare, submit, discard)), pack=NAME
	)
	registry.declare(Check(DRAFT_CHECK, described_draft, (DRAFT_ACTION,)), pack=NAME)


def register_links(registry: Registry) -> None:
	"""The action with link parameters, beside the declarations of `register`."""
	registry.declare(
		Action(
			LINK_ACTION, build_linked, execute, undo, parameters=LINK_PARAMETERS, describe=describe_linked
		),
		pack=NAME,
	)


def todo_company(document) -> str | None:
	return (document.description or "").strip() or None


def todo_date(document):
	return document.date


def todos_of(company: str, start):
	"""The query of the sweep for the ToDos of a company that are due from `start`."""
	table = frappe.qb.DocType("ToDo")
	return frappe.qb.from_(table).where(table.description == company).where(table.date >= start)


def applies_to_todo(document) -> bool:
	return document.doctype == "ToDo"


def register_inserted(registry: Registry, *, missed=todos_of) -> None:
	"""The trigger on the insert of a ToDo with a computed company and date, beside the declarations of
	`register`."""
	registry.declare(
		Trigger(
			INSERTED_TRIGGER,
			"ToDo",
			"after_insert",
			applies_to_todo,
			company_of=todo_company,
			date_of=todo_date,
			missed=missed,
		),
		pack=NAME,
	)


def inserted_registry(**replacements) -> Registry:
	"""The registry of the engine tests with the trigger on the insert of a ToDo; a test may replace the query of
	its sweep."""
	built = engine_registry()
	register_inserted(built, **replacements)
	return built


def registry(**replacements) -> Registry:
	"""The registry of the test pack; a test may replace the execute function of its action."""
	built = Registry()
	register(built, **replacements)
	return built


def engine_registry(*, execute=execute, **replacements) -> Registry:
	"""The registry of the test pack with the trigger on bank transactions; a test may replace the execute function
	of the action, the facts and the filter of the transactions, and the comparer."""
	built = registry(execute=execute)
	register_transactions(built, **replacements)
	return built


def drafts_registry(
	*, prepare=prepare_draft, submit=submit_draft, discard=discard_draft, **replacements
) -> Registry:
	"""The registry of the engine tests with the action that works on a draft; a test may replace its functions and
	those of the transactions."""
	built = engine_registry(**replacements)
	register_drafts(built, prepare=prepare, submit=submit, discard=discard)
	return built


def linked_registry() -> Registry:
	"""The registry of the test pack with the trigger on bank transactions and the action with link parameters."""
	built = engine_registry()
	register_links(built)
	return built
