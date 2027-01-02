"""Automatisierungs-Einstellungen: whether and how the app evaluates the documents of one company, and under whose
name it acts there. One document per company, named by it.

The model of the model steps is a Flow Model of Frappe's Flow module, and so is the optional second model: when it is
named, every reading of a model step is asked of both and an answer counts only when they agree. The fields are no
Link, so that the app installs on a site whose Frappe has no Flow module; the controller checks them against the Flow
Models of the site instead, and without the module model steps cannot be allowed at all.

The further names are what incoming documents print for the company besides its name; how they are compared is
`packs/documents/addressee.py`."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.permissions import has_user_permission
from frappe.utils import escape_html, today

from automatisierungsbote import messages, model_setup
from automatisierungsbote.core.lifecycle import ENGINE
from automatisierungsbote.packs.documents import addressee
from automatisierungsbote.packs.documents.supplier import normalise_vat_id
from automatisierungsbote.records.settings import NOT_ALLOWED, AccountOfUser, acting_user_problem

FLOW_MODEL = "Flow Model"
SETTINGS = "Automation Company Settings"
DEFAULT_ACCOUNTS = ("default_payable_account", "default_receivable_account")
"""The accounts of a company the engine reads as the acting user through ERPNext's party accounts, which check the
permission of the session user even where the app asks ERPNext to ignore permissions."""


class AutomationCompanySettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		acting_user: DF.Link | None
		automatic_allowed: DF.Check
		company: DF.Link
		cross_check_einvoices: DF.Check
		evaluate_from: DF.Date | None
		evaluation_enabled: DF.Check
		model: DF.Autocomplete | None
		model_setup: DF.JSON | None
		model_steps_allowed: DF.Check
		printed_names: DF.SmallText | None
		receivables_enabled: DF.Check
		receivables_from: DF.Date | None
		second_model: DF.Autocomplete | None
	# end: auto-generated types

	def validate(self) -> None:
		if self.evaluation_enabled and not (self.acting_user and self.evaluate_from):
			frappe.throw(_(messages.EVALUATION_NEEDS))
		if self.acting_user:
			check_acting_user(self.acting_user)
			problem = account_problem(self.company, self.acting_user)
			if problem:
				frappe.throw(problem)
		self.set_receivables_from()
		self.check_model()
		self.check_printed_names()
		model_setup.prepare(self)

	def set_receivables_from(self) -> None:
		"""Each time the receivables pack is switched on, it starts from that day, unless the same save names another
		day; without a day it reminds nothing, so a switch that is on always has one."""
		if not self.receivables_enabled:
			return
		before = self.get_doc_before_save()
		switched_on = not (before and before.receivables_enabled)
		chosen = bool(self.receivables_from) and (
			before is None or str(self.receivables_from) != str(before.receivables_from or "")
		)
		if (switched_on and not chosen) or not self.receivables_from:
			self.receivables_from = today()

	def check_printed_names(self) -> None:
		"""A further name has at least two words and is not the name of another company, unless the two share a VAT ID
		as the copies of one company do; the other company is not named to a person whom the User Permissions keep from
		it."""
		names = addressee.declared_names(self.printed_names)
		if not names:
			return
		companies = {
			row.name: row for row in frappe.get_all("Company", fields=["name", "company_name", "tax_id"])
		}
		own = companies.get(self.company)
		vat_id = normalise_vat_id(own.tax_id) if own else None
		for name in names:
			if addressee.too_short(name):
				frappe.throw(_(messages.PRINTED_NAME_SHORT).format(escape_html(name)))
			for other in companies.values():
				shared = vat_id is not None and normalise_vat_id(other.tax_id) == vat_id
				if (
					other.name != self.company
					and not shared
					and addressee.printed_as(other.company_name, name)
				):
					if not has_user_permission(frappe.get_doc("Company", other.name)):
						frappe.throw(_(messages.PRINTED_NAME_TAKEN_UNNAMED).format(escape_html(name)))
					frappe.throw(
						_(messages.PRINTED_NAME_TAKEN).format(escape_html(name), escape_html(other.name))
					)

	def check_model(self) -> None:
		if not self.model_steps_allowed and not self.model and not self.second_model:
			return
		if not flow_available():
			frappe.throw(_(messages.FLOW_MISSING))
		if not self.model:
			frappe.throw(_(messages.MODEL_MISSING))
		enabled = enabled_models()
		if self.model not in enabled:
			frappe.throw(_(messages.MODEL_UNKNOWN).format(self.model))
		if not self.second_model:
			return
		if self.second_model == self.model:
			frappe.throw(_(messages.SECOND_MODEL_SAME))
		if self.second_model not in enabled:
			frappe.throw(_(messages.MODEL_UNKNOWN).format(self.second_model))


def flow_available() -> bool:
	return bool(frappe.db.exists("DocType", FLOW_MODEL))


def enabled_models() -> list[str]:
	"""The Flow Models a model step may use: enabled and not for embeddings."""
	return frappe.get_all(FLOW_MODEL, filters={"enabled": 1, "embedding": 0}, pluck="name", order_by="name")


@frappe.whitelist()
def model_options() -> dict:
	"""Whether the site has the Flow module, and its models for the field Model of the form."""
	frappe.has_permission("Automation Company Settings", "read", throw=True)
	if not flow_available():
		return {"available": False, "models": []}
	return {"available": True, "models": enabled_models()}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def acting_users(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | str | None = None
) -> list:
	"""The search of the field Acting User: the enabled system users with the role of the engine, never the
	Administrator or the Guest, by name or full name."""
	frappe.has_permission("Automation Company Settings", "read", throw=True)
	holders = frappe.get_all("Has Role", filters={"role": ENGINE, "parenttype": "User"}, pluck="parent")
	found = frappe.get_all(
		"User",
		filters={
			"name": ["in", sorted(set(holders) - NOT_ALLOWED) or [""]],
			"enabled": 1,
			"user_type": "System User",
		},
		or_filters=[["name", "like", f"%{txt}%"], ["full_name", "like", f"%{txt}%"]],
		fields=["name", "full_name"],
		order_by="name asc",
		start=start,
		page_length=page_len,
	)
	return [(row.name, row.full_name) for row in found]


def check_acting_user(name: str) -> None:
	"""Refuses a user that may not act for the app, with the reason."""
	values = frappe.db.get_value("User", name, ["name", "enabled", "user_type"], as_dict=True)
	account = (
		AccountOfUser(
			name=values.name,
			enabled=bool(values.enabled),
			user_type=values.user_type,
			roles=frappe.get_roles(values.name),
		)
		if values
		else None
	)
	problem = acting_user_problem(account)
	if problem:
		frappe.throw(_(messages.ACTING_USER_PROBLEMS[problem]).format(name))


def unreadable_account(company: str, user: str) -> str | None:
	"""The first default account of the company that the user may not read, as ERPNext asks it (`select` for a user
	who has only that), or None."""
	values = frappe.db.get_value("Company", company, DEFAULT_ACCOUNTS, as_dict=True) or {}
	ptype = "select" if frappe.only_has_select_perm("Account", user=user) else "read"
	for field in DEFAULT_ACCOUNTS:
		account = values.get(field)
		if account and not frappe.has_permission("Account", ptype, account, user=user):
			return account
	return None


def account_problem(company: str, user: str) -> str:
	"""Why the user cannot do the job of the acting user in the company for lack of a permission, in the language of
	the person; empty when it can."""
	account = unreadable_account(company, user)
	return _(messages.ACCOUNT_UNREADABLE).format(user, account, company) if account else ""


@frappe.whitelist()
def acting_user_access(company: str) -> str:
	"""For the form: why the acting user of the company, as it is set now, cannot read its accounts; empty when it can
	or none is set. Permissions change after the settings were saved, so the form asks each time it is shown."""
	frappe.has_permission(SETTINGS, "read", company, throw=True)
	user = frappe.db.get_value(SETTINGS, company, "acting_user")
	return account_problem(company, user) if user else ""


def acting_user(company: str) -> str:
	"""The acting user of a company, checked anew each time: a user that was disabled or lost its role since the
	settings were saved acts no more."""
	if not frappe.db.exists("Automation Company Settings", company):
		frappe.throw(_(messages.NO_SETTINGS).format(company))
	user = frappe.db.get_value("Automation Company Settings", company, "acting_user")
	if not user:
		frappe.throw(_(messages.NO_ACTING_USER).format(company))
	check_acting_user(user)
	return user


def model_steps_allowed(company: str) -> bool:
	"""Whether the company allows model steps with a model the site still has."""
	values = frappe.db.get_value(
		"Automation Company Settings", company, ["model_steps_allowed", "model"], as_dict=True
	)
	return bool(
		values and values.model_steps_allowed and flow_available() and values.model in enabled_models()
	)


def model_of(company: str) -> str | None:
	return frappe.db.get_value("Automation Company Settings", company, "model")


def second_model_of(company: str) -> str | None:
	"""The second Flow Model of the company, or None while it asks one model only."""
	return frappe.db.get_value("Automation Company Settings", company, "second_model") or None
