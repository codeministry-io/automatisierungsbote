"""The sister apps the receivables pack calls, looked up at call time: Forderungsbote, which owns the claim and its
dunning levels, and Versandbote, which sends a document by a dispatch rule and keeps the record of every dispatch.
Neither is imported when the pack is imported. Each is reached as its interface page describes: the app is among the
installed apps, and the functions the pack calls are found under its `api` module with the arguments the pack passes;
otherwise the app counts as missing and its lookup answers None.

**Seam: the dispatch rule of an action.** Forderungsbote's actions of a level (`Dunning Type Action`) name an action,
a channel, a print format and whether they run automatically or by confirmation, but no dispatch rule of Versandbote,
and Versandbote sends through a channel only with a subject and a text that the caller writes. The pack does not
write letter texts, so it sends only by a dispatch rule, and the rule of an action is read from the field
`dispatch_rule` of the action (`RULE_FIELD`), which Forderungsbote does not have yet: it is the addition the pack is
built against. Until it exists, no action names a rule and no decision of the pack is certain (`no_dispatch_rule`).
Versandbote's check of a rule without sending (`RULE_CHECK`) is asked where Versandbote offers it, and left out
otherwise; Versandbote then checks the rule when it sends."""

import inspect
from collections.abc import Mapping, Sequence

FORDERUNGSBOTE = "forderungsbote"
VERSANDBOTE = "versandbote"
CLAIMS_FUNCTIONS = {
	"due_reminders": ("company", "day"),
	"preview_dunning": ("sales_invoice", "payment_schedules", "dunning_type", "posting_date"),
	"make_dunning": (
		"sales_invoice",
		"payment_schedules",
		"dunning_type",
		"posting_date",
		"submit",
		"expected_outstanding",
		"expected_level_reached",
	),
	"dunning_actions": ("dunning",),
}
"""The functions of `forderungsbote.api` the pack calls, with the arguments it passes."""
DISPATCH_FUNCTIONS = {"send": ("doctype", "name", "rule")}
"""The functions of `versandbote.api` the pack calls, with the arguments it passes."""
ACTION_DOCTYPE = "Dunning Type Action"
ACTION_FIELDS = ("action", "channel", "print_format", "execution")
RULE_FIELD = "dispatch_rule"
"""The field of `Dunning Type Action` that names the dispatch rule of an action: proposed to Forderungsbote."""
RULE_CHECK = "versandbote.api.check_rule"
"""`check_rule(rule, doctype) -> str | None`, Versandbote's refusal code for a rule without sending: proposed to
Versandbote."""


def _function(app: str, name: str, arguments: Sequence[str]):
	"""The function of the app's interface, or None when the app is not installed or does not offer it with these
	arguments."""
	import frappe

	if app not in frappe.get_installed_apps():
		return None
	try:
		found = frappe.get_attr(f"{app}.api.{name}")
		parameters = inspect.signature(found).parameters
	except AttributeError, ImportError, TypeError, ValueError:
		return None
	return found if all(argument in parameters for argument in arguments) else None


def _interface(app: str, functions: Mapping[str, Sequence[str]]) -> dict | None:
	found = {name: _function(app, name, arguments) for name, arguments in functions.items()}
	return found if all(found.values()) else None


def forderungsbote() -> dict | None:
	"""The functions of Forderungsbote's interface the pack calls, by name, or None without all of them."""
	return _interface(FORDERUNGSBOTE, CLAIMS_FUNCTIONS)


def versandbote() -> dict | None:
	"""The functions of Versandbote's interface the pack calls, by name, or None without all of them."""
	return _interface(VERSANDBOTE, DISPATCH_FUNCTIONS)


def _rule_field() -> bool:
	import frappe

	return frappe.get_meta(ACTION_DOCTYPE).has_field(RULE_FIELD)


def level_actions(dunning_type: str) -> list[dict]:
	"""The actions of a level before its Dunning exists, read from Forderungsbote's DocType by name, in their order,
	with the dispatch rule each names. An action that does not say how it runs waits for a confirmation, as
	Forderungsbote reads it."""
	import frappe

	fields = [*ACTION_FIELDS, *((RULE_FIELD,) if _rule_field() else ())]
	rows = frappe.get_all(
		ACTION_DOCTYPE,
		filters={"parenttype": "Dunning Type", "parent": dunning_type, "parentfield": "dunning_actions"},
		fields=fields,
		order_by="idx asc",
	)
	return [{key: row.get(key) or None for key in (*ACTION_FIELDS, RULE_FIELD)} for row in rows]


def with_rules(dunning_type: str, actions: Sequence[Mapping[str, object]]) -> list[dict]:
	"""The actions Forderungsbote's `dunning_actions` lists for a Dunning, each with the dispatch rule it names: the
	one the answer names, or else the one the action of the level names at the same place."""
	named = level_actions(dunning_type)
	return [
		{
			**action,
			RULE_FIELD: action.get(RULE_FIELD) or (named[index][RULE_FIELD] if index < len(named) else None),
		}
		for index, action in enumerate(actions)
	]


def rule_refusals(rules: Sequence[str], doctype: str) -> dict[str, str]:
	"""Versandbote's refusal code for each rule it would not send a document of the type by, where Versandbote offers
	a check of a rule; empty otherwise."""
	check = _function(VERSANDBOTE, RULE_CHECK.rsplit(".", 1)[-1], ("rule", "doctype"))
	if check is None:
		return {}
	found = {}
	for rule in rules:
		refusal = check(rule=rule, doctype=doctype)
		if refusal:
			found[rule] = str(refusal)
	return found
