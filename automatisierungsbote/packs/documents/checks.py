"""The checks of the documents pack, without Frappe: what must pass before an action of the pack runs without a person,
each with a reason a person can act on.

A check reads the facts of the decision and the preview of the action; one whose input is missing fails. Every check
is of one of two classes. A check that **protects the books** refuses the draft altogether, also a person's
confirmation, because nothing sound can be made of it: the addressee is not the company, the supplier is not found,
the document has been seen, a fixed rule is not respected, a line has no account, the totals do not reproduce, the
period is closed, the currency is not the company's, the bundle is held. A check that **only bars automation**
(`confirmation_only`) turns a certain result into a proposal and says why, and a person who confirms the proposal
confirms despite it: the rule is one that only proposes, or the account of a line is in doubt.

The codes of the reasons are part of the public contract."""

import json
from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.registry import Check
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.documents import addressee, consensus, fixed_rules, plans

ADDRESSEE = "documents.addressee_is_company"
SUPPLIER = "documents.supplier_matched"
DUPLICATE = "documents.not_a_duplicate"
FIXED_RULES = "documents.fixed_rules_respected"
LINES = "documents.lines_assigned"
TOTALS = "documents.totals_reproduce"
PERIOD = "documents.period_open"
CURRENCY = "documents.currency_is_company_currency"
BUNDLE = "documents.bundle_not_held"
TAX_TEMPLATE = "documents.tax_template_known"
AUTOMATIC = "documents.automatic_allowed"
REVERSE_CHARGE = "documents.reverse_charge_posts"
RATES = "documents.tax_rates_known"
TARGET = "documents.attach_target_known"
VAT_PRINTED = "documents.vat_printed"
RECIPIENT_PRINTED = "documents.recipient_printed"
NUMBER_PRINTED = "documents.number_printed"
ADDRESSEE_CONFIRMED = "documents.addressee_confirmed"
ACCOUNTS_SURE = "documents.accounts_sure"

TITLES = {
	ADDRESSEE: "The document is addressed to the company",
	SUPPLIER: "The supplier is found and enabled",
	DUPLICATE: "The document has not been seen before",
	FIXED_RULES: "The fixed rules are respected",
	LINES: "Every line has an account",
	TOTALS: "ERPNext works out the totals of the document",
	PERIOD: "The period is not closed",
	CURRENCY: "The document is in the currency of the company",
	BUNDLE: "The bundle is not held",
	TAX_TEMPLATE: "The tax template of the tax case is known",
	AUTOMATIC: "The rule may act without a person",
	REVERSE_CHARGE: "The reverse charge adds and deducts the tax",
	RATES: "The German tax rate of every line is known",
	TARGET: "The invoice the document belongs to is known",
	VAT_PRINTED: "The document prints its VAT or why it charges none",
	RECIPIENT_PRINTED: "The document names the company as its recipient",
	NUMBER_PRINTED: "The document prints its number",
	ADDRESSEE_CONFIRMED: "The addressee is the company by more than a further name",
	ACCOUNTS_SURE: "The account of every line is sure",
}
"""The English titles of the checks, which the user interface translates."""

SENTENCES = {
	"addressee_is_company": "The document is addressed to the company.",
	"recipient_not_printed_small_amount": "The document is an invoice of a small amount and names no recipient, which it need not; it is booked for the company whose documents it lies among.",
	"recipient_printed": "The document names the company as its recipient.",
	"no_recipient_printed": "The document names no recipient. Confirm that it belongs to the company.",
	"number_printed": "The document prints its number.",
	"no_number_printed": "The document prints no number, which an invoice of a small amount need not; the invoice has no bill number. Confirm that it is not booked already.",
	"addressee_confirmed": "No further name alone decides that the document is addressed to the company.",
	"addressee_by_name_alone": "The document is addressed to the company only because it prints one of its further names; it may be a private purchase. Confirm that it belongs to the business.",
	"addressee_not_company": "The document is addressed to {detail}, not to the company. Check the addressee on the document.",
	"supplier_matched": "The supplier is {detail}.",
	"supplier_not_found": "No enabled supplier has the VAT ID, the account number or the name of the seller. Make the supplier, then evaluate the document again; the values to enter are in the proposal.",
	"supplier_ambiguous": "Several suppliers fit the seller: {detail}. Remove the duplicate or add the VAT ID to the right one.",
	"supplier_conflict": "The VAT ID, the account number and the name of the seller point to different suppliers: {detail}. Check which supplier the document belongs to.",
	"not_a_duplicate": "No document of this seller has this number.",
	"duplicate_document": "The seller's number is already booked as {detail}. The document is attached to it instead.",
	"fixed_rules_respected": "The fixed rules of tax and accounting are respected.",
	"fixed_rules_not_respected": "A fixed rule holds the document: {detail}.",
	"lines_assigned": "Every line has an account.",
	"lines_not_assigned": "The invoice cannot be made: {detail}.",
	"totals_reproduce": "ERPNext works out the totals the document prints.",
	"totals_differ": "ERPNext would work out other totals than the document prints: {detail}. Check the lines, the discount and the tax template.",
	"totals_not_worked_out": "ERPNext has not worked out the totals, because the invoice cannot be made: {detail}.",
	"period_open": "The posting date lies in an open period.",
	"period_closed": "The posting date lies in a closed period (closed through {detail}). Choose a later posting date.",
	"currency_is_company_currency": "The document is in the currency of the company.",
	"currency_differs": "The document is in another currency than the company ({detail}); this is not booked automatically.",
	"bundle_not_held": "The files that came together are all read.",
	"bundle_held": "The bundle is held: {detail}. Check the file that cannot be read.",
	"tax_template_known": "The tax template is {detail}.",
	"tax_template_unknown": "No tax template of the company is identified for the tax case {detail}, so no invoice is made. Make or choose the template, then evaluate the document again.",
	"item_tax_template_unknown": "The company has no item tax template for the rate {detail} % that fits the tax template of the tax case, so no invoice is made.",
	"tax_rate_unknown": "The tax template of the tax case has no row for the rate {detail} %, so no invoice is made.",
	"reverse_charge_vat_printed": "The document shows VAT although the company as the recipient owes the tax (reverse charge); it prints a net amount, VAT and an amount payable of {detail}. No invoice is made: clarify the tax treatment and book the invoice by hand, or ask the seller for a corrected invoice.",
	"automatic_allowed": "The rule may act without a person.",
	"proposal_only_rule": "This rule only proposes: a person confirms what it makes.",
	"reverse_charge_posts": "The reverse charge adds the input tax and deducts the tax owed: {detail}.",
	"reverse_charge_not_owed": "The tax case owes no reverse charge.",
	"reverse_charge_not_posted": "The invoice would not post the reverse charge: ERPNext works out {detail}. Check the tax template and the item tax template of each line.",
	"tax_rates_known": "The German tax rate of every line is known.",
	"reverse_charge_rate_proposed": "The German rate of a reverse charge is proposed and not known from the supplier's earlier invoices: {detail}. Check it; the reduced rate of 7 % may apply.",
	"tax_taken_as_printed": "The tax of each rate ({detail}) is taken as the document prints it, because one tax template cannot rate the lines differently. Check it.",
	"tax_worked_out_from_gross": "The tax ({detail}) is worked out from the gross total and the rate, which an invoice of a small amount may print alone. Check it.",
	"vat_printed": "The document prints its VAT.",
	"vat_left_to_tax_case": "The document prints no VAT; the tax case {detail} decides the tax.",
	"vat_exemption_printed": "The document says why it charges no VAT ({detail}).",
	"no_tax_as_before": "The document prints no VAT, and the supplier's latest invoices were booked without tax.",
	"no_vat_printed": "The document prints no VAT and does not say why; the tax case is {detail}. Confirm that the seller charges no VAT, or enter the VAT the document shows.",
	"attach_target_known": "The document belongs to {detail}.",
	"attach_target_missing": "The invoice the document belongs to is not known.",
	"accounts_sure": "The model is sure of the account of every line.",
	"accounts_in_doubt": "The account of these lines needs a person (the number and name of each line, the account of the draft and in brackets the other accounts weighed): {detail}. The decision and the draft name each line; check them before the invoice is submitted.",
	"accounts_not_checked": "No invoice is made for this document, so the account of its lines is not checked.",
	"accounts_not_listed": "The decision does not list the lines whose account is in doubt, because it was made before they were listed. Check the account of every line before the invoice is submitted.",
}
"""The sentences of the reasons, English source texts with the detail as `{detail}`."""


TEXTS = (*TITLES.values(), *SENTENCES.values())
"""Every English text of the checks, which the user interface translates."""


def explain(code: str, detail: str) -> Sentence | None:
	"""The sentence of the reason of a check result of the pack."""
	text = SENTENCES.get(code)
	return Sentence(text, {"detail": detail}) if text else None


def _result(name: str, ok: bool, passed: str, failed: str, detail: object = "") -> CheckResult:
	return CheckResult(name, ok, Reason(passed if ok else failed, "" if detail is None else str(detail)))


def addressee_is_company(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes where the addressee is the company, and for an invoice of a small amount that names no recipient
	(`fixed_rules.unnamed_small_amount`), which `recipient_printed` has a person confirm."""
	kind = facts.get("addressee_kind")
	if kind != "company" and _unnamed(facts):
		return _result(ADDRESSEE, True, "recipient_not_printed_small_amount", "")
	return _result(
		ADDRESSEE, kind == "company", "addressee_is_company", "addressee_not_company", kind or "no one"
	)


def _document(facts: Mapping[str, object]) -> Mapping[str, object] | None:
	document = _record(facts).get("document")
	return document if isinstance(document, Mapping) else None


def _unnamed(facts: Mapping[str, object]) -> bool:
	document = _document(facts)
	return document is not None and fixed_rules.unnamed_small_amount(document, fixed_rules.NOT_PRINTED)


def recipient_printed(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""A document drafted without naming its recipient, an invoice of a small amount, needs a person who confirms it
	belongs to the company; a document without a record fails too."""
	ok = facts.get("addressee_kind") == "company" and _document(facts) is not None
	return _result(RECIPIENT_PRINTED, ok, "recipient_printed", "no_recipient_printed")


def addressee_confirmed(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""A further name of the company, such as the name of its owner, is on private purchases too. Where nothing but
	such a name makes the addressee the company, a person confirms that the document belongs to the business, whatever
	the readings say: they are told the further names, so they cannot tell the two apart. A decision without the fact
	fails too."""
	alone = facts.get(addressee.BY_NAME_FACT) is not False
	return _result(ADDRESSEE_CONFIRMED, not alone, "addressee_confirmed", "addressee_by_name_alone")


def number_printed(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""A document drafted without a number, an invoice of a small amount, needs a person who confirms it is not booked
	already; a document without a record fails too."""
	document = _document(facts)
	number = fixed_rules.text(fixed_rules.section(document, "document"), "number") if document else ""
	return _result(NUMBER_PRINTED, bool(number), "number_printed", "no_number_printed")


def supplier_matched(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	supplier = preview.get("supplier")
	if supplier:
		return _result(SUPPLIER, True, "supplier_matched", "", supplier)
	reason = str(facts.get("supplier_match") or "not_found")
	code = reason if reason in ("ambiguous", "conflict") else "not_found"
	return _result(SUPPLIER, False, "", f"supplier_{code}", "")


def not_a_duplicate(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	seen = facts.get("duplicate_of")
	return _result(DUPLICATE, not seen, "not_a_duplicate", "duplicate_document", seen)


def fixed_rules_respected(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	ok = facts.get("fixed_rules_respected") is True and not facts.get("hold_reason")
	why = facts.get("hold_reason") or facts.get("assignment_reason") or "unknown"
	return _result(FIXED_RULES, ok, "fixed_rules_respected", "fixed_rules_not_respected", why)


def lines_assigned(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	blockers = preview.get("blockers")
	listed = isinstance(blockers, list | tuple)
	if listed and not blockers and preview.get("items"):
		return _result(LINES, True, "lines_assigned", "")
	first = blockers[0] if listed and blockers else "no_lines"
	return _result(LINES, False, "", "lines_not_assigned", first)


def totals_reproduce(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	printed, worked = preview.get("totals"), preview.get("expected")
	problem = preview.get("tax_problem")
	if isinstance(problem, Mapping) and problem.get("code") == plans.REVERSE_CHARGE_VAT_PRINTED:
		return _result(TOTALS, False, "", plans.REVERSE_CHARGE_VAT_PRINTED, problem.get("detail"))
	if preview.get("computed_error"):
		return _result(
			TOTALS,
			False,
			"",
			"totals_differ",
			f"ERPNext could not work them out: {preview['computed_error']}",
		)
	if not isinstance(worked, Mapping):
		blockers = preview.get("blockers")
		problem = preview.get("tax_problem")
		why = [str(code) for code in blockers] if isinstance(blockers, list | tuple) else []
		why += [str(problem.get("code"))] if isinstance(problem, Mapping) else []
		if why:
			return _result(TOTALS, False, "", "totals_not_worked_out", ", ".join(why))
	if not isinstance(printed, Mapping) or not isinstance(worked, Mapping):
		return _result(TOTALS, False, "", "totals_differ", "no totals")
	differing = [
		f"{name} {printed.get(name)} printed, {worked.get(name)} worked out"
		for name in ("net", "vat", "gross")
		if _amount(printed.get(name)) != _amount(worked.get(name))
	]
	for entry in preview.get("tax_by_rate") or ():
		if isinstance(entry, Mapping) and _amount(entry.get("printed")) != _amount(entry.get("worked")):
			differing.append(
				f"tax at {entry.get('rate')} % {entry.get('printed')} printed, {entry.get('worked')} worked out"
			)
	return _result(TOTALS, not differing, "totals_reproduce", "totals_differ", "; ".join(differing))


def _amount(value: object) -> Decimal | None:
	try:
		return Decimal(str(value)) if value is not None else None
	except ArithmeticError:
		return None


def period_open(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	closed, posting = facts.get("books_closed_through"), preview.get("posting_date")
	try:
		day = date.fromisoformat(str(posting))
	except ValueError:
		return _result(PERIOD, False, "", "period_closed", "no posting date")
	ok = not isinstance(closed, date) or day > closed
	return _result(
		PERIOD, ok, "period_open", "period_closed", closed.isoformat() if isinstance(closed, date) else ""
	)


def currency_is_company_currency(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	own, printed = facts.get("company_currency"), preview.get("currency")
	same = bool(own) and str(printed or "").upper() == str(own).upper()
	return _result(CURRENCY, same, "currency_is_company_currency", "currency_differs", f"{printed} / {own}")


def bundle_not_held(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	hold = facts.get("bundle_hold")
	return _result(BUNDLE, not hold, "bundle_not_held", "bundle_held", hold)


def tax_template_known(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes where the tax rows of the invoice could be made: no tax is owed, or a template was identified for the tax
	case and has a row for every rate. Otherwise it names the case or the rate."""
	problem, case = preview.get("tax_problem"), preview.get("tax_case")
	if not case:
		return _result(TAX_TEMPLATE, False, "", "tax_template_unknown", "no tax case")
	if isinstance(problem, Mapping):
		return _result(TAX_TEMPLATE, False, "", str(problem["code"]), problem["detail"])
	return _result(TAX_TEMPLATE, True, "tax_template_known", "", preview.get("tax_template") or "none")


def _posted(preview: Mapping[str, object], side: str) -> Decimal:
	rows = preview.get("tax_posted")
	return sum(
		(
			abs(_amount(row.get("amount")) or Decimal(0))
			for row in (rows if isinstance(rows, list | tuple) else ())
			if isinstance(row, Mapping) and row.get("add_deduct") == side
		),
		Decimal(0),
	)


def reverse_charge_posts(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""A tax case that owes a reverse charge must add the input tax and deduct the tax owed, the same amount and not
	nil, as ERPNext works them out: their net effect on the totals is nil, so the totals alone never show a reverse
	charge that posts nothing."""
	if preview.get("tax_case") not in plans.REVERSE_CHARGE:
		return _result(REVERSE_CHARGE, True, "reverse_charge_not_owed", "")
	added, deducted = _posted(preview, "Add"), _posted(preview, "Deduct")
	detail = f"input tax {added:.2f}, tax owed {deducted:.2f}"
	ok = added > 0 and added == deducted
	return _result(REVERSE_CHARGE, ok, "reverse_charge_posts", "reverse_charge_not_posted", detail)


_SOURCES = {plans.STANDARD_SOURCE: "standard rate", "reading": "as read"}


def tax_rates_known(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes where the rate of every line is known: a reverse charge whose rates the supplier's earlier invoices give,
	the one rate a document prints for a line without one, and tax ERPNext works out. A rate that is proposed, or tax
	taken as the document prints it, needs a person."""
	sources = preview.get("rate_sources")
	proposed = [
		f"line {entry.get('line')}: {entry.get('rate')} % ({_SOURCES.get(str(entry.get('source')), entry.get('source'))})"
		for entry in (sources if isinstance(sources, list | tuple) else ())
		if isinstance(entry, Mapping) and entry.get("source") not in ("history", plans.BREAKDOWN_SOURCE)
	]
	if proposed:
		return _result(RATES, False, "", "reverse_charge_rate_proposed", ", ".join(proposed))
	if preview.get("tax_as_printed") is True:
		rates = [
			f"{entry.get('rate')} %"
			for entry in preview.get("tax_by_rate") or ()
			if isinstance(entry, Mapping)
		]
		return _result(RATES, False, "", "tax_taken_as_printed", ", ".join(rates))
	if preview.get("tax_from_gross") is True:
		rates = [
			f"{entry.get('rate')} %"
			for entry in preview.get("tax_by_rate") or ()
			if isinstance(entry, Mapping)
		]
		return _result(RATES, False, "", "tax_worked_out_from_gross", ", ".join(rates))
	return _result(RATES, True, "tax_rates_known", "")


NOT_CHARGED = ("exempt", "not_subject")
"""The VAT categories of a row that say the supply is charged no VAT."""


def _record(facts: Mapping[str, object]) -> Mapping[str, object]:
	try:
		found = json.loads(str(facts.get("document_record") or "null"))
	except ValueError:
		return {}
	return found if isinstance(found, Mapping) else {}


def _why_not_charged(document: Mapping[str, object]) -> str:
	"""The categories and the exemption wording by which the rows of a document say it charges no VAT."""
	rows = document.get("vat_breakdown")
	said = {
		str(row.get("category")) if row.get("category") in NOT_CHARGED else "exemption wording"
		for row in (rows if isinstance(rows, list | tuple) else ())
		if isinstance(row, Mapping)
		and (row.get("category") in NOT_CHARGED or str(row.get("exemption_reason") or "").strip())
	}
	return ", ".join(sorted(said))


def vat_printed(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""A document that prints no VAT (`no_vat_printed` in the record) is drafted without a person only where the tax
	case is a reverse charge, the document says why it charges none (a row of the category `exempt` or `not_subject`,
	or the wording of an exemption), or the case is no tax and the supplier's latest invoices were booked so. Otherwise
	both readings may have missed the VAT, and the gross amount would become an expense without its input tax."""
	found = _record(facts)
	case = preview.get("tax_case")
	document, overrides = found.get("document"), found.get("overrides")
	if isinstance(document, Mapping) and isinstance(overrides, Mapping):
		if overrides.get("totals.total_vat") != consensus.NO_VAT_PRINTED:
			return _result(VAT_PRINTED, True, "vat_printed", "")
		if case in plans.REVERSE_CHARGE:
			return _result(VAT_PRINTED, True, "vat_left_to_tax_case", "", case)
		said = _why_not_charged(document)
		if said:
			return _result(VAT_PRINTED, True, "vat_exemption_printed", "", said)
		if case == "no_tax" and facts.get("tax_case_is_latest") is True:
			return _result(VAT_PRINTED, True, "no_tax_as_before", "")
	return _result(VAT_PRINTED, False, "", "no_vat_printed", case or "none")


def _doubt(entry: Mapping[str, object]) -> str:
	"""A line whose account is in doubt, as the reason names it in any language: its number and name, the account of
	the draft, and in brackets the other accounts weighed; why the line is in doubt the decision says in words."""
	others = entry.get("candidates")
	weighed = ", ".join(str(name) for name in others) if isinstance(others, list | tuple) else ""
	head = " ".join(str(part) for part in (entry.get("line"), entry.get("name")) if part)
	return f"{head}: {entry.get('account') or '-'}" + (f" ({weighed})" if weighed else "")


def accounts_sure(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes where the model is sure of the account of every line. A line it is not sure of, and one that takes the
	company's default expense account, needs a person, whatever the rule: neither is ever booked on its own. A
	preview that does not list them fails too. A reverse charge that shows VAT makes no invoice, so its lines are not
	named here; its hold is the reason."""
	problem = preview.get("tax_problem")
	if isinstance(problem, Mapping) and problem.get("code") == plans.REVERSE_CHARGE_VAT_PRINTED:
		return _result(ACCOUNTS_SURE, True, "accounts_not_checked", "")
	listed = preview.get("account_doubts")
	if not isinstance(listed, list | tuple):
		return _result(ACCOUNTS_SURE, False, "", "accounts_not_listed")
	detail = "; ".join(_doubt(entry) for entry in listed if isinstance(entry, Mapping))
	return _result(ACCOUNTS_SURE, not listed, "accounts_sure", "accounts_in_doubt", detail)


def automatic_allowed(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	return _result(
		AUTOMATIC, preview.get("proposal_only") is not True, "automatic_allowed", "proposal_only_rule"
	)


def attach_target_known(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	target = preview.get("target") or (
		f"the invoice {preview.get('refunded_invoice')} of the supplier"
		if preview.get("kind") == plans.TAX_CHANGE
		and preview.get("refunded_invoice")
		and preview.get("supplier")
		else ""
	)
	return _result(TARGET, bool(target), "attach_target_known", "attach_target_missing", target)


type Evaluate = Callable[[Mapping[str, object], Mapping[str, object]], CheckResult]
CHECKS: tuple[tuple[str, Evaluate, tuple[str, ...], bool], ...] = (
	(ADDRESSEE, addressee_is_company, (plans.DRAFT_INVOICE,), False),
	(SUPPLIER, supplier_matched, (plans.DRAFT_INVOICE,), False),
	(DUPLICATE, not_a_duplicate, (plans.DRAFT_INVOICE,), False),
	(FIXED_RULES, fixed_rules_respected, (plans.DRAFT_INVOICE,), False),
	(LINES, lines_assigned, (plans.DRAFT_INVOICE,), False),
	(TOTALS, totals_reproduce, (plans.DRAFT_INVOICE,), False),
	(PERIOD, period_open, (plans.DRAFT_INVOICE,), False),
	(CURRENCY, currency_is_company_currency, (plans.DRAFT_INVOICE,), False),
	(BUNDLE, bundle_not_held, (plans.DRAFT_INVOICE, plans.ATTACH_TO_INVOICE, plans.FILE_AWAY), False),
	(TAX_TEMPLATE, tax_template_known, (plans.DRAFT_INVOICE,), False),
	(REVERSE_CHARGE, reverse_charge_posts, (plans.DRAFT_INVOICE,), False),
	(RATES, tax_rates_known, (plans.DRAFT_INVOICE,), True),
	(AUTOMATIC, automatic_allowed, (plans.DRAFT_INVOICE,), True),
	(VAT_PRINTED, vat_printed, (plans.DRAFT_INVOICE,), True),
	(RECIPIENT_PRINTED, recipient_printed, (plans.DRAFT_INVOICE,), True),
	(NUMBER_PRINTED, number_printed, (plans.DRAFT_INVOICE,), True),
	(ADDRESSEE_CONFIRMED, addressee_confirmed, (plans.DRAFT_INVOICE,), True),
	(ACCOUNTS_SURE, accounts_sure, (plans.DRAFT_INVOICE,), True),
	(TARGET, attach_target_known, (plans.ATTACH_TO_INVOICE,), False),
)
"""Every check: its name, its function, the actions it applies to and whether it only bars automation."""
NOT_EVIDENCE = frozenset({ACCOUNTS_SURE})
"""The checks that only bar automation but whose failure says the draft itself is in doubt: a decision that failed one
never counts for the hit-rate gate (`Check.counts_as_evidence`)."""


def declarations() -> tuple[Check, ...]:
	"""The checks as the registry declares them."""
	return tuple(
		Check(
			name,
			evaluate,
			actions,
			title=TITLES[name],
			explain=explain,
			confirmation_only=only,
			counts_as_evidence=name not in NOT_EVIDENCE,
		)
		for name, evaluate, actions, only in CHECKS
	)
