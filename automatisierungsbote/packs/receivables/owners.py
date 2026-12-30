"""The sister apps the receivables pack calls, looked up at call time: Forderungsbote, which owns the claim and its
dunning levels, and Versandbote, which sends a document by a dispatch rule and keeps the record of every dispatch.
Neither is imported when the pack is imported. An app counts as present when it is among the installed apps and its
`api.describe()` names the interface number the pack speaks (`INTERFACES`) and every function the pack calls.
Otherwise an app counts as missing and its lookup answers None.

The pack sends a Dunning only by a dispatch rule of Versandbote, never through a bare channel, because a channel needs
a subject and a text and the pack writes no letter texts. The rule of an action is `dispatch_rule` of the actions
Forderungsbote's `dunning_level` and `dunning_actions` answer; without a rule no decision of the pack is certain
(`no_dispatch_rule`).

Of Versandbote the pack calls `send`, its check of a rule without sending (`check_rule`), the other rules that send
the Dunnings of a rule by themselves on submit (`rules_sending_by_itself`), the dispatches of a document with their
status (`dispatches`), the readable title of a rule (`rule_title`) and the rules on request it offers for a level
(`dunning_rule_options`).

Forderungsbote's cases of one invoice (`due_reminders(..., sales_invoice=...)`, `PER_CASE`) are asked where it offers
them; without them the company's whole list is read once per request or job and the invoice's cases taken from it."""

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
	"dunning_level": ("dunning_type",),
}
"""The functions of `forderungsbote.api` the pack calls, with the arguments it passes."""
RULE_CHECK = "check_rule"
"""`versandbote.api.check_rule(rule, doctype, name=None) -> str | None`: the refusal code `send` would give, nothing
created; it raises for none of its inputs."""
SENDING_BY_ITSELF = "rules_sending_by_itself"
"""`versandbote.api.rules_sending_by_itself(rule, doctype=None, name=None, *, ignore_permissions=False) ->
[{"name", "title"}]`: the other rules that send the documents of a rule by themselves on submit, the detail of
`another_rule_sends_by_itself`; for a document the person may not read it answers none unless asked with
`ignore_permissions`."""
DISPATCHES = "dispatches"
"""`versandbote.api.dispatches(doctype, name) -> list[dict]`: the dispatches of a document, each with `name`, `rule`
and `status`."""
RULE_TITLE = "rule_title"
"""`versandbote.api.rule_title(rule) -> str | None`: the title of a dispatch rule for whoever reads its documents."""
RULE_OPTIONS = "dunning_rule_options"
"""`versandbote.api.dunning_rule_options(dunning_type=None) -> [{"value", "label"}]`: the rules on request a level
may name, with their titles."""
DISPATCH_FUNCTIONS = {
	"send": ("doctype", "name", "rule", "print_format"),
	RULE_CHECK: ("rule", "doctype", "name"),
	SENDING_BY_ITSELF: ("rule", "doctype", "name", "ignore_permissions"),
	DISPATCHES: ("doctype", "name"),
	RULE_TITLE: ("rule",),
	RULE_OPTIONS: ("dunning_type",),
}
"""The functions of `versandbote.api` the pack calls, with the arguments it passes."""
ACTION_FIELDS = ("action", "channel", "print_format", "execution")
RULE_FIELD = "dispatch_rule"
"""The key of an action of a level that names its dispatch rule."""
PER_CASE = "sales_invoice"
"""The argument of Forderungsbote's `due_reminders` that limits it to the cases of one invoice."""
INTERFACES = {FORDERUNGSBOTE: 1, VERSANDBOTE: 1}
"""The interface number of each sister app the pack speaks, as its `api.describe()` names it."""


def _described(app: str) -> dict | None:
	"""What the app's `api.describe()` answers, an empty dict for an answer that is no mapping, or None for an app
	without it."""
	import frappe

	try:
		describe = frappe.get_attr(f"{app}.api.describe")
	except AttributeError, ImportError:
		return None
	found = describe()
	return found if isinstance(found, dict) else {}


def _offered(app: str, functions: Mapping[str, Sequence[str]]) -> dict | None:
	"""The functions of the app's interface by name, or None unless the app offers every one of them."""
	import frappe

	if app not in frappe.get_installed_apps():
		return None
	described = _described(app)
	if described is None:
		return None
	offered = set(described.get("functions") or ())
	if described.get("interface") != INTERFACES[app] or not set(functions) <= offered:
		return None
	return {name: frappe.get_attr(f"{app}.api.{name}") for name in functions}


def status(app: str, functions: Mapping[str, Sequence[str]]) -> str:
	"""`present` where the app offers the functions, `missing` where it is not installed, and `other_interface` where
	it is installed but speaks another interface or lacks one of them."""
	import frappe

	if app not in frappe.get_installed_apps():
		return "missing"
	return "present" if _offered(app, functions) is not None else "other_interface"


def claims_status() -> str:
	return status(FORDERUNGSBOTE, CLAIMS_FUNCTIONS)


def dispatch_status() -> str:
	return status(VERSANDBOTE, DISPATCH_FUNCTIONS)


def per_case(owner: Mapping[str, object]) -> bool:
	"""Whether Forderungsbote's `due_reminders` answers for the cases of one invoice."""
	try:
		return PER_CASE in inspect.signature(owner["due_reminders"]).parameters  # type: ignore[arg-type]
	except TypeError, ValueError:
		return False


def dispatches(doctype: str, name: str) -> list[dict] | None:
	"""The dispatches of a document with their status, as Versandbote answers them, or None where it cannot say."""
	found = versandbote()
	if found is None:
		return None
	answer = found[DISPATCHES](doctype=doctype, name=name)
	return [dict(item) for item in answer if isinstance(item, Mapping)] if isinstance(answer, list) else None


def forderungsbote() -> dict | None:
	"""The functions of Forderungsbote's interface the pack calls, by name, or None without all of them."""
	return _offered(FORDERUNGSBOTE, CLAIMS_FUNCTIONS)


def versandbote() -> dict | None:
	"""The functions of Versandbote's interface the pack calls, by name, or None without all of them."""
	return _offered(VERSANDBOTE, DISPATCH_FUNCTIONS)


def rule_title(rule: object) -> str | None:
	"""The title of a dispatch rule as Versandbote gives it to the person, or None."""
	found = versandbote() if rule else None
	title = found[RULE_TITLE](rule=rule) if found else None
	return str(title) if title else None


def rule_options(dunning_type: str) -> list[dict]:
	"""The rules on request a level of the Dunning Type may name, as Versandbote offers them with their titles."""
	found = versandbote()
	answer = found[RULE_OPTIONS](dunning_type=dunning_type) if found else None
	return [dict(item) for item in answer or () if isinstance(item, Mapping)]


def rules_sending_by_itself(rule: str, doctype: str | None = None, name: str | None = None) -> list[dict]:
	"""The other rules that send the documents of the rule by themselves on submit, each with `name` and `title`, as
	Versandbote names them (for that document, where named). The pack has decided to send the document, so the rules
	are asked also where the person of the run may not read it, and the refusal names the rule to change."""
	found = versandbote()
	answer = (
		found[SENDING_BY_ITSELF](rule=rule, doctype=doctype, name=name, ignore_permissions=True)
		if found
		else None
	)
	return [dict(item) for item in answer or () if isinstance(item, Mapping)]


def plain(action: Mapping[str, object]) -> dict:
	"""An action of a level with exactly the keys the pack reads, and the title of its dispatch rule where Versandbote
	gives one; a missing value is None."""
	found = {key: action.get(key) or None for key in (*ACTION_FIELDS, RULE_FIELD)}
	return {**found, "dispatch_rule_title": rule_title(found[RULE_FIELD])}


def level_actions(owner: Mapping[str, object], dunning_type: str) -> list[dict]:
	"""The actions of a level before its Dunning exists, as Forderungsbote's `dunning_level` answers them, in their
	order, each with its dispatch rule."""
	level = owner["dunning_level"](dunning_type=dunning_type)  # type: ignore[operator]
	actions = level.get("actions") if isinstance(level, dict) else None
	return [plain(action) for action in actions or () if isinstance(action, Mapping)]


def rule_refusals(rules: Sequence[str], doctype: str, name: str | None = None) -> dict[str, str]:
	"""Versandbote's refusal code for each rule it would not send a document of the type by (that document, where
	named); empty without Versandbote."""
	found = versandbote()
	if found is None:
		return {}
	refusals = {rule: found[RULE_CHECK](rule=rule, doctype=doctype, name=name) for rule in rules}
	return {rule: str(code) for rule, code in refusals.items() if code}
