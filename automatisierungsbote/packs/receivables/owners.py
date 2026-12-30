"""The sister apps the receivables pack calls, looked up at call time: Forderungsbote, which owns the claim and its
dunning levels, and Versandbote, which sends a document by a dispatch rule and keeps the record of every dispatch.
Neither is imported when the pack is imported. An app counts as present when it is among the installed apps and its
`api.describe()` names the interface number the pack speaks (`INTERFACES`) and every function the pack calls; a
commit of an app without `describe()` counts as present when the functions are found under its `api` module with the
arguments the pack passes. Otherwise the app counts as missing and its lookup answers None.

**Seam: the dispatch rule of an action.** The pack sends a Dunning only by a dispatch rule of Versandbote, never
through a bare channel, because a channel needs a subject and a text and the pack writes no letter texts. The rule of
an action is `dispatch_rule` of Forderungsbote's `Dunning Type Action` (`RULE_FIELD`): as `dunning_actions` and
`dunning_level` answer it, or read from the DocType by name where an earlier commit of Forderungsbote does not answer
it. Without a rule no decision of the pack is certain (`no_dispatch_rule`). Versandbote's check of a rule without
sending (`RULE_CHECK`) is asked where Versandbote offers it, and left out otherwise; Versandbote then checks the rule
when it sends."""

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
"""The field of `Dunning Type Action` that names the dispatch rule of an action."""
RULE_CHECK = "check_rule"
"""`versandbote.api.check_rule(rule, doctype, name=None) -> str | None`: the refusal code `send` would give, nothing
created."""
INTERFACES = {FORDERUNGSBOTE: 1, VERSANDBOTE: 1}
"""The interface number of each sister app the pack speaks, as its `api.describe()` names it."""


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


def _described(app: str) -> dict | None:
	"""What the app's `api.describe()` answers, or None for a commit of the app without it."""
	import frappe

	try:
		describe = frappe.get_attr(f"{app}.api.describe")
	except AttributeError, ImportError:
		return None
	found = describe()
	return found if isinstance(found, dict) else {}


def _interface(app: str, functions: Mapping[str, Sequence[str]]) -> dict | None:
	import frappe

	if app not in frappe.get_installed_apps():
		return None
	described = _described(app)
	if described is not None:
		offered = set(described.get("functions") or ())
		if described.get("interface") != INTERFACES[app] or not set(functions) <= offered:
			return None
		return {name: frappe.get_attr(f"{app}.api.{name}") for name in functions}
	found = {name: _function(app, name, arguments) for name, arguments in functions.items()}
	return found if all(found.values()) else None


def _offered(app: str, name: str, arguments: Sequence[str]):
	"""One more function of the app's interface, where the app offers it: named by its `describe()`, or found with the
	arguments on a commit without it."""
	import frappe

	if app not in frappe.get_installed_apps():
		return None
	described = _described(app)
	if described is not None:
		if described.get("interface") != INTERFACES[app] or name not in (described.get("functions") or ()):
			return None
		return frappe.get_attr(f"{app}.api.{name}")
	return _function(app, name, arguments)


def forderungsbote() -> dict | None:
	"""The functions of Forderungsbote's interface the pack calls, by name, or None without all of them."""
	return _interface(FORDERUNGSBOTE, CLAIMS_FUNCTIONS)


def versandbote() -> dict | None:
	"""The functions of Versandbote's interface the pack calls, by name, or None without all of them."""
	return _interface(VERSANDBOTE, DISPATCH_FUNCTIONS)


def _rule_field() -> bool:
	import frappe

	return frappe.get_meta(ACTION_DOCTYPE).has_field(RULE_FIELD)


def _plain(action: Mapping[str, object]) -> dict:
	return {key: action.get(key) or None for key in (*ACTION_FIELDS, RULE_FIELD)}


def level_actions(dunning_type: str) -> list[dict]:
	"""The actions of a level before its Dunning exists, in their order, with the dispatch rule each names: as
	Forderungsbote's `dunning_level` answers them, or read from its DocType by name on a commit whose `dunning_level`
	gives no actions. An action that does not say how it runs waits for a confirmation, as Forderungsbote reads it."""
	import frappe

	level = _offered(FORDERUNGSBOTE, "dunning_level", ("dunning_type",))
	answer = level(dunning_type=dunning_type) if level else None
	if isinstance(answer, dict) and isinstance(answer.get("actions"), list):
		return [_plain(action) for action in answer["actions"] if isinstance(action, Mapping)]
	fields = [*ACTION_FIELDS, *((RULE_FIELD,) if _rule_field() else ())]
	rows = frappe.get_all(
		ACTION_DOCTYPE,
		filters={"parenttype": "Dunning Type", "parent": dunning_type, "parentfield": "dunning_actions"},
		fields=fields,
		order_by="idx asc",
	)
	return [_plain(row) for row in rows]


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
	check = _offered(VERSANDBOTE, RULE_CHECK, ("rule", "doctype"))
	if check is None:
		return {}
	found = {}
	for rule in rules:
		refusal = check(rule=rule, doctype=doctype)
		if refusal:
			found[rule] = str(refusal)
	return found
