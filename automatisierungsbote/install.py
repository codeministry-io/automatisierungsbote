"""What installing, migrating and removing the app do beyond what Frappe does with the module.

Installing and migrating make the three roles of the app when they are missing: Automatisierungsbote Manager, who
releases rules, changes their modes, keeps the settings and handles proposals; Automatisierungsbote Reviewer, who
handles proposals and decisions without managing rules or settings; and Automatisierungsbote, the role of the acting
user. A site that had only the first and the last gets the reviewer at its next migrate. Frappe also makes them while it syncs the DocTypes that name them; an existing role is left as it
is, so a second migrate changes nothing. They also make the custom field `automation_decision` of the accounting
pack on Journal Entry and Payment Entry and that of the documents pack on Purchase Invoice, and the indexes on the IBAN and the account number of Bank Account that the
pack looks the party of a counterparty up by. Installing also makes the folders Incoming Documents and To Clarify of the
file manager (a patch makes them on a site that had the app before), and removing the app takes them away when nothing
lies in them.

Removing the app takes away what it made: Frappe drops the tables of its DocTypes, decisions included, without
asking their controllers, and removes the module with its workspace and sidebar; this module removes the rail entry,
the block, the custom fields and the indexes of the accounting pack, the roles with every assignment and rule of them, the history
and timeline entries of the app's DocTypes, the encrypted secrets of the delivery targets, the scheduled job of the engine's sweep with its log, and the engine's
entries in the Error Log."""

import frappe

from automatisierungsbote.about import BLOCK
from automatisierungsbote.core.lifecycle import ENGINE, MANAGER, REVIEWER
from automatisierungsbote.packs.accounting import site as accounting_site
from automatisierungsbote.packs.delivery import delivery_site
from automatisierungsbote.packs.documents import actions_site, intake_site

APP = "automatisierungsbote"
SIDEBAR = "Automatisierungsbote"
MANAGER_ROLE = MANAGER
REVIEWER_ROLE = REVIEWER
ENGINE_ROLE = ENGINE
ROLES = (MANAGER_ROLE, REVIEWER_ROLE, ENGINE_ROLE)
ENGINE_ERRORS = "Automatisierungsbote evaluation"
DOCTYPES = (
	"Automation Rule",
	"Automation Rule Condition",
	"Automation Decision",
	"Automation Decision Check",
	"Automation Company Settings",
	"Automation Delivery Target",
	"Bank Posting Settings",
	"Bank Posting Stop Counterparty",
)


def after_install():
	ensure_roles()
	accounting_site.make_custom_fields()
	actions_site.make_custom_fields()
	accounting_site.make_indexes()
	intake_site.ensure_folders()
	delivery_site.ensure_folder()


def after_migrate():
	ensure_roles()
	accounting_site.make_custom_fields()
	actions_site.make_custom_fields()
	accounting_site.make_indexes()


def ensure_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def after_uninstall():
	"""Frappe removes the module with its workspace and sidebar, but deletes the sidebar without its on_trash, which
	would drop the rows of the rail that lead to it; the dock and the block have no module at all."""
	from frappe.desk.doctype.dock.dock import remove_sidebar_rows

	remove_sidebar_rows(SIDEBAR)
	accounting_site.remove_custom_fields()
	actions_site.remove_custom_fields()
	accounting_site.remove_indexes()
	intake_site.remove_folders()
	delivery_site.remove_folder()
	for dock in frappe.get_all("Dock", filters={"app": APP}, pluck="name"):
		frappe.delete_doc("Dock", dock, ignore_permissions=True, force=True)
	if frappe.db.exists("Custom HTML Block", BLOCK):
		frappe.delete_doc("Custom HTML Block", BLOCK, ignore_permissions=True, force=True)
	for doctype in DOCTYPES:
		frappe.db.delete("Version", {"ref_doctype": doctype})
		frappe.db.delete("Comment", {"reference_doctype": doctype})
		# Frappe keeps the values of password fields in __Auth and drops only the table of the DocType.
		frappe.db.delete("__Auth", {"doctype": doctype})
		# The marks of the mails a site has sent refer to the DocType itself (packs/delivery/delivery_site.py).
		frappe.db.delete("Comment", {"reference_doctype": "DocType", "reference_name": doctype})
	for job in frappe.get_all("Scheduled Job Type", filters={"method": ["like", f"{APP}.%"]}, pluck="name"):
		frappe.db.delete("Scheduled Job Log", {"scheduled_job_type": job})
		frappe.delete_doc("Scheduled Job Type", job, ignore_permissions=True, force=True)
	frappe.db.delete("Error Log", {"method": ENGINE_ERRORS})
	for role in ROLES:
		frappe.db.delete("Has Role", {"role": role})
		frappe.db.delete("Custom DocPerm", {"role": role})
		frappe.db.delete("DocPerm", {"role": role})
		if frappe.db.exists("Role", role):
			frappe.delete_doc("Role", role, ignore_permissions=True, force=True)
	frappe.clear_cache()
