"""What a site keeps of the delivery pack of the fork releases 0.11.4-ist.1 and before, which sent files over HTTP and
by mail and which this version has no more: another app sends now.

- Its rules name actions and triggers no pack declares any more. `suspend_rules` takes them out of use once, at the
  upgrade: a rule with an action that is gone beside the rules that book would be invalid, and nothing is executed
  beside an invalid rule.
- Its decisions stay, sent or open, and so do the marks of the mails it sent: a Comment each, on the DocType of the
  delivery targets, named by the address and the source of the mail. They are the only record of what reached whom,
  for whoever sets up the app that sends now. The DocType goes with the first migrate; Frappe leaves its table.
- Its folder Outgoing Documents stays with its files. A file that came to be sent, in it or decided as one, is neither
  a case of the intake nor the original a file of the intake copies: the same document may still come to be booked
  (`came_to_be_sent`).

Nothing here sends anything."""

import json
from collections.abc import Collection

import frappe
from frappe import _

from automatisierungsbote import messages, rules
from automatisierungsbote.core.lifecycle import RuleState
from automatisierungsbote.packs.documents import intake
from automatisierungsbote.records.rules import rule_name
from automatisierungsbote.records.values import STATES

FILE = "File"
RULE = "Automation Rule"
DECISION = "Automation Decision"
TARGET = "Automation Delivery Target"
FOLDER = "Home/Outgoing Documents"
FILE_TRIGGER = "delivery.file_placed"
TRIGGERS = (FILE_TRIGGER, "bank.statement_inserted", "sales.invoice_submitted")
ACTIONS = ("delivery.send_file", "delivery.send_mail")
SENT_FACT, BOOKED_FACT = '"delivery_file":', '"bundle_files":'
"""The fact by which a stored decision says that its file was placed to be sent, and that it arrived to be booked."""
TITLE = "Automatisierungsbote: the delivery pack is gone"
"""The entry of the Error Log in which the upgrade says what is left."""


def holds(folder: object) -> bool:
	"""Whether a folder is the one of the outgoing documents or lies below it."""
	return isinstance(folder, str) and (folder == FOLDER or folder.startswith(f"{FOLDER}/"))


def came_to_be_sent(names: Collection[str]) -> dict[str, bool]:
	"""Whether each of the files that was decided came to be sent, True, or to be booked, False, read from the first
	decision that says it: by the facts of the file it records, and where it records neither, as after a provider that
	failed, by the trigger of the rules it names, the one it rests on or those that might have matched, where they share
	one. A file no decision says it of is left out, and the folder it lies in says it. A person may move a file
	afterwards; what it came for stays."""
	decision, rule = frappe.qb.DocType(DECISION), frappe.qb.DocType(RULE)
	rows = (
		frappe.qb.from_(decision)
		.left_join(rule)
		.on(rule.name == decision.rule)
		.select(decision.subject, decision.facts, decision.canonical_json, rule.rule_trigger)
		.where(decision.subject_type == FILE)
		.where(decision.subject.isin(list(names) or [""]))
		.orderby(decision.generation)
		.orderby(decision.creation)
		.run(as_dict=True)
	)
	named = [[] if row.rule_trigger else _named_rules(row.canonical_json) for row in rows]
	triggers = _triggers_of({name for listed in named for name in listed})
	found: dict[str, bool] = {}
	for row, listed in zip(rows, named, strict=True):
		facts = row.facts or ""
		if SENT_FACT in facts or BOOKED_FACT in facts:
			found.setdefault(row.subject, SENT_FACT in facts)
			continue
		of = {row.rule_trigger} if row.rule_trigger else {triggers.get(name) for name in listed}
		if len(of) == 1 and of <= {FILE_TRIGGER, intake.TRIGGER}:
			found.setdefault(row.subject, of == {FILE_TRIGGER})
	return found


def _named_rules(stored: str | None) -> list[str]:
	"""The names of the rule versions a stored decision names (its canonical JSON), none where it cannot be read."""
	try:
		listed = json.loads(stored or "{}").get("rules") or []
		return [rule_name(str(ref["key"]), int(ref["version"])) for ref in listed]
	except ValueError, TypeError, KeyError, AttributeError:
		return []


def _triggers_of(names: Collection[str]) -> dict[str, str]:
	"""The trigger of each of the rule versions, by the name of its document."""
	if not names:
		return {}
	return dict(frappe.get_all(RULE, {"name": ["in", sorted(names)]}, ["name", "rule_trigger"], as_list=True))


def suspend_rules() -> list[str]:
	"""Suspends each released rule with an action or a trigger of the pack that is gone, with the reason in its
	timeline; returns their names. A second run finds none."""
	table = frappe.qb.DocType(RULE)
	names = (
		frappe.qb.from_(table)
		.select(table.name)
		.where(table.docstatus == 1)
		.where(table.state == STATES[RuleState.RELEASED])
		.where(table.action.isin(ACTIONS) | table.rule_trigger.isin(TRIGGERS))
		.orderby(table.name)
		.run(pluck=True)
	)
	for name in names:
		rules._apply(
			frappe.get_doc(RULE, name, for_update=True), _(messages.DELIVERY_GONE), state=RuleState.SUSPENDED
		)
	return names


def open_decisions() -> int:
	"""How many decisions of the rules of the pack nobody and nothing has handled: not executed and not reviewed."""
	decision, rule = frappe.qb.DocType(DECISION), frappe.qb.DocType(RULE)
	return len(
		frappe.qb.from_(decision)
		.join(rule)
		.on(rule.name == decision.rule)
		.select(decision.name)
		.where(rule.action.isin(ACTIONS))
		.where(decision.executed == 0)
		.where(decision.review.isnull() | (decision.review == ""))
		.run()
	)


def marks() -> int:
	"""How many marks of mails the pack sent, or began to send, the site keeps."""
	return frappe.db.count("Comment", {"reference_doctype": "DocType", "reference_name": TARGET})


def remove() -> None:
	"""When the app is removed: the marks, the history of the targets, their encrypted secrets, which Frappe keeps
	outside the table of the DocType, and the table, which no DocType names any more. The folder and its files are a person's and stay."""
	frappe.db.delete("Comment", {"reference_doctype": "DocType", "reference_name": TARGET})
	frappe.db.delete("Comment", {"reference_doctype": TARGET})
	frappe.db.delete("Version", {"ref_doctype": TARGET})
	frappe.db.delete("__Auth", {"doctype": TARGET})
	frappe.db.delete("Error Log", {"method": TITLE})
	if frappe.db.table_exists(TARGET, cached=False):
		frappe.db.sql_ddl(f"drop table `tab{TARGET}`")
