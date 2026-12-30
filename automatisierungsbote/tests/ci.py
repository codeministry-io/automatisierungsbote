"""Steps of the CI job around the Frappe tests: the parts of the app on the site after a migrate, a decision and the
engine's scheduled sweep that are still on the site when the app is removed, the site after the app is removed, and,
on the job with Forderungsbote and Versandbote, the field that stands in for the dispatch rule of an action of a
dunning level.

bench execute runs only methods of installed apps, so the steps run from the directory sites of the bench as
`../env/bin/python -m automatisierungsbote.tests.ci <site> <step>`. A step fails with an AssertionError."""

import sys

import frappe

MODULE = "Automatisierungsbote"
BLOCK = "Über Automatisierungsbote"
DOCTYPES = (
	"Automation Rule",
	"Automation Rule Condition",
	"Automation Decision",
	"Automation Decision Check",
	"Automation Company Settings",
	"Bank Posting Settings",
	"Bank Posting Stop Counterparty",
)
# The custom fields of the accounting pack: the decision a voucher was posted for.
CUSTOM_FIELDS = (
	"Journal Entry-automation_decision",
	"Payment Entry-automation_decision",
	"Purchase Invoice-automation_decision",
)
# The indexes the party of a counterparty is looked up by, made without a Property Setter.
BANK_ACCOUNT_INDEXES = ("iban_index", "bank_account_no_index")
# The indexes the earlier rows of a counterparty are looked up by.
BANK_TRANSACTION_INDEXES = (
	"bank_party_iban_index",
	"bank_party_account_number_index",
	"bank_party_name_index",
)
# The folders of the intake of documents in the file manager.
INTAKE_FOLDERS = ("Home/Incoming Documents", "Home/Incoming Documents/To Clarify")
ROLES = ("Automatisierungsbote Manager", "Automatisierungsbote Reviewer", "Automatisierungsbote")
REPORTS = ("Automatic Postings by Month", "Open Money in Transit", "Rule Register", "Shadow Comparison")
PRINT_FORMAT = "Rule Sheet"
# The note the step before the removal makes a decision about; the step after it deletes the note.
NOTE = "Automatisierungsbote CI note"
SWEEP = "automatisierungsbote.engine.sweep"


def check_the_site_with_the_app():
	"""After install and migrate: each part of the app exists once."""
	assert "automatisierungsbote" in frappe.get_installed_apps()
	assert frappe.db.exists("Module Def", MODULE)
	assert frappe.db.count("Workspace", {"module": MODULE}) == 1
	assert frappe.db.count("Number Card", {"module": MODULE}) == 1
	assert frappe.db.count("Sidebar", {"module": MODULE}) == 1
	assert frappe.db.count("Dock", {"app": "automatisierungsbote"}) == 1
	assert frappe.db.count("Custom HTML Block", {"name": BLOCK}) == 1
	assert sorted(frappe.get_all("DocType", filters={"module": MODULE}, pluck="name")) == sorted(DOCTYPES)
	assert sorted(frappe.get_all("Report", filters={"module": MODULE}, pluck="name")) == sorted(REPORTS)
	assert frappe.get_all("Print Format", filters={"module": MODULE}, pluck="name") == [PRINT_FORMAT]
	assert frappe.db.get_value("Print Format", PRINT_FORMAT, "doc_type") == "Automation Rule"
	for role in ROLES:
		assert frappe.db.count("Role", {"name": role}) == 1, role
	unique = frappe.db.sql(
		"show index from `tabAutomation Decision` where Key_name = 'unique_subject_generation'", as_dict=True
	)
	assert sorted(row.Column_name for row in unique) == ["generation", "subject", "subject_type"]
	assert frappe.db.count("Scheduled Job Type", {"method": SWEEP}) == 1
	assert frappe.db.get_value("Scheduled Job Type", {"method": SWEEP}, "cron_format") == "*/15 * * * *"
	for field in CUSTOM_FIELDS:
		assert frappe.db.count("Custom Field", {"name": field}) == 1, field
	for folder in INTAKE_FOLDERS:
		assert frappe.db.count("File", {"name": folder, "is_folder": 1, "is_private": 1}) == 1, folder
	for index in BANK_ACCOUNT_INDEXES:
		assert frappe.db.has_index("tabBank Account", index), index
	for index in BANK_TRANSACTION_INDEXES:
		assert frappe.db.has_index("tabBank Transaction", index), index
	for doctype in ("Bank Account", "Bank Transaction"):
		assert not frappe.db.exists("Property Setter", {"doc_type": doctype, "property": "search_index"}), (
			doctype
		)


def leave_a_decision_on_the_site():
	"""Before the removal: a decision about a note, which nobody may delete while the note exists, and a user with
	the role of the engine, so that the removal has to take both away."""
	from automatisierungsbote import decisions
	from automatisierungsbote.core.decision import Decision, Subject
	from automatisierungsbote.core.outcome import derive_outcome
	from automatisierungsbote.tests import helpers

	helpers.make_data()
	note = frappe.db.get_value("Note", {"title": NOTE})
	if not note:
		note = frappe.get_doc({"doctype": "Note", "title": NOTE}).insert(ignore_permissions=True).name
	if not frappe.db.exists("Automation Decision", {"subject_type": "Note", "subject": note}):
		decision = Decision.from_verdict(
			Subject("Note", note), 1, derive_outcome([], automatic_allowed=False), facts={}
		)
		decisions.record(decision, company=helpers.COMPANY)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a step of its own between two bench commands
	assert frappe.db.exists("Automation Decision", {"subject": note})
	assert frappe.db.exists("Has Role", {"role": "Automatisierungsbote"})
	assert frappe.db.exists("Has Role", {"role": "Automatisierungsbote Reviewer"})
	assert frappe.db.exists("Scheduled Job Type", {"method": SWEEP})


def check_the_site_without_the_app():
	"""After bench uninstall-app automatisierungsbote: the module and what hangs on it are gone, the rest works."""
	assert "automatisierungsbote" not in frappe.get_installed_apps()
	assert not frappe.db.exists("Module Def", MODULE)
	assert not frappe.db.exists("Workspace", MODULE)
	assert not frappe.db.exists("Number Card", {"module": MODULE})
	assert not frappe.db.exists("Sidebar", MODULE)
	assert not frappe.db.exists("Report", {"module": MODULE})
	assert not frappe.db.exists("Print Format", {"module": MODULE})
	assert not frappe.db.exists("Custom HTML Block", BLOCK)
	assert not frappe.db.exists("Dock Item", {"link_type": "Sidebar", "link_to": MODULE})
	assert not frappe.db.exists("Dock", {"app": "automatisierungsbote"})

	for doctype in DOCTYPES:
		assert not frappe.db.exists("DocType", doctype), doctype
		assert not frappe.db.table_exists(doctype), doctype
		assert not frappe.db.exists("Version", {"ref_doctype": doctype}), doctype
		assert not frappe.db.exists("Comment", {"reference_doctype": doctype}), doctype
	for field in CUSTOM_FIELDS:
		assert not frappe.db.exists("Custom Field", field), field
	for index in BANK_ACCOUNT_INDEXES:
		assert not frappe.db.has_index("tabBank Account", index), index
	for index in BANK_TRANSACTION_INDEXES:
		field = index.removesuffix("_index")
		erpnext = frappe.db.get_value(
			"DocField", {"parent": "Bank Transaction", "fieldname": field}, "search_index"
		)
		found = frappe.db.has_index("tabBank Transaction", index)
		assert bool(found) == bool(erpnext), (
			index,
			erpnext,
			frappe.db.sql("show index from `tabBank Transaction`", as_dict=True),
			frappe.get_all(
				"Property Setter",
				filters={"doc_type": "Bank Transaction"},
				fields=["field_name", "property", "value"],
			),
		)
	for folder in INTAKE_FOLDERS:
		# Removing the app takes the folders away unless a document of a person lies in them.
		assert not frappe.db.exists("File", folder) or frappe.db.exists("File", {"folder": folder}), folder
	for role in ROLES:
		assert not frappe.db.exists("Role", role), role
		assert not frappe.db.exists("Has Role", {"role": role}), role
		assert not frappe.db.exists("Custom DocPerm", {"role": role}), role
	assert not frappe.db.exists("Scheduled Job Type", {"method": ["like", "automatisierungsbote.%"]})
	assert not frappe.db.exists("Error Log", {"method": "Automatisierungsbote evaluation"})

	# The note the decision was about is an ordinary note again, which its owner may delete.
	note = frappe.db.get_value("Note", {"title": NOTE})
	assert note, "the step before the removal made a note"
	frappe.delete_doc("Note", note)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a step of its own after the removal

	from frappe.desk.doctype.dock.dock import resolve_app_dock

	rail = resolve_app_dock("erpnext")
	assert ("Sidebar", MODULE) not in [(item.get("link_type"), item.get("link_to")) for item in rail]


def stand_in_for_the_dispatch_rule_of_an_action():
	"""The field `dispatch_rule` of Forderungsbote's `Dunning Type Action`, which the receivables pack reads the dispatch
	rule of an action from (packs/receivables/owners.py) and which Forderungsbote does not have yet: made before the
	Frappe tests, so that the tests of the receivables pack walk the scheme as it is meant once Forderungsbote has it."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_field

	from automatisierungsbote.packs.receivables import owners

	assert "forderungsbote" in frappe.get_installed_apps()
	if not frappe.get_meta(owners.ACTION_DOCTYPE).has_field(owners.RULE_FIELD):
		create_custom_field(
			owners.ACTION_DOCTYPE,
			{
				"fieldname": owners.RULE_FIELD,
				"label": "Dispatch Rule",
				"fieldtype": "Data",
				"insert_after": "execution",
			},
		)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a step of its own before the tests
	assert frappe.get_meta(owners.ACTION_DOCTYPE).has_field(owners.RULE_FIELD)


def main(site: str, step: str):
	frappe.init(site)
	frappe.connect()
	try:
		{
			"check_the_site_with_the_app": check_the_site_with_the_app,
			"leave_a_decision_on_the_site": leave_a_decision_on_the_site,
			"check_the_site_without_the_app": check_the_site_without_the_app,
			"stand_in_for_the_dispatch_rule_of_an_action": stand_in_for_the_dispatch_rule_of_an_action,
		}[step]()
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main(*sys.argv[1:])
