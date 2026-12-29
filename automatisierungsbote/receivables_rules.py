"""Loading the starter rules of the receivables pack into a company (`packs/receivables/starter.py`): each as a draft
in the mode Shadow, with its title in the language of the manager. Nothing is released, and a key that has a version
in any state is left as it is, so a second load changes nothing."""

import json

import frappe
from frappe import _

from automatisierungsbote import access, messages
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.packs.receivables import starter
from automatisierungsbote.records.values import MODES

RULE = "Automation Rule"
COMPANY = "Company"


def _suffix(company: str) -> str:
	found = starter.key_suffix(frappe.db.get_value(COMPANY, company, "abbr"))
	if not found:
		frappe.throw(_(messages.DOCUMENT_RULES_NO_KEY).format(company))
	return found


def _document(rule: starter.StarterRule, company: str, suffix: str):
	return frappe.get_doc(
		{
			"doctype": RULE,
			"rule_key": rule.key(suffix),
			"title": _(rule.title),
			"company": company,
			"rule_trigger": rule.trigger,
			"action": rule.action,
			"parameters": json.dumps(dict(rule.parameters), ensure_ascii=False, sort_keys=True),
			"mode": MODES[Mode.SHADOW],
			"conditions": [
				{
					"condition_group": item.group,
					"fact": item.fact,
					"operator": item.operator,
					"value": item.value,
				}
				for item in rule.conditions
			],
		}
	)


@frappe.whitelist(methods=["POST"])
def load_starter_rules(company: str) -> dict:
	"""Loads the starter rules for payment reminders as drafts in the mode Shadow for a company. Returns the keys it
	loaded and the keys that were there already, and a sentence that says so. For a manager who may write rules of the
	company."""
	access.only_managers()
	if not company or not frappe.db.exists(COMPANY, company):
		raise frappe.PermissionError
	frappe.has_permission(RULE, "create", throw=True)
	suffix = _suffix(company)
	loaded, unchanged = [], []
	for rule in starter.starter_rules():
		key = rule.key(suffix)
		if frappe.db.exists(RULE, {"rule_key": key}):
			unchanged.append(key)
			continue
		_document(rule, company, suffix).insert()
		loaded.append(key)
	message = _(messages.REMINDER_RULES_LOADED).format(len(loaded), len(unchanged))
	return {"loaded": loaded, "unchanged": unchanged, "message": message}
