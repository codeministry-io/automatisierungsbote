"""Steps of the CI job that upgrades a site from the last fork release with the delivery pack: what the pack left on
the site, made with the code of that release, and what the upgrade made of it, checked with this code. Every rule,
address and file is invented and nothing is sent.

The first step runs while the code of the release is checked out, which does not have this file, so both run by its
path from the directory sites of the bench: `../env/bin/python <this file> <site> <step>`."""

import json
import sys
from unittest import mock

import frappe

TARGET = "Automation Delivery Target"
FOLDER = "Home/Outgoing Documents"
MARK = "example-mark-of-a-mail"
KEY = "ci.send_files"
SECRET = "Token example-secret-0003"  # noqa: S105 -- invented


def leave_what_the_pack_made():
	"""A target with a secret, a released rule that sends, a file placed to be sent with its open proposal, and the mark
	of a mail."""
	from automatisierungsbote import engine
	from automatisierungsbote.packs.documents import intake_site
	from automatisierungsbote.tests import documents_files, helpers

	helpers.make_data()
	target = frappe.get_doc(
		{
			"doctype": TARGET,
			"title": "Example Archive",
			"base_url": "https://archive.example.com",
			"header_name": "Authorization",
			"secret": SECRET,
		}
	).insert(ignore_permissions=True)
	rule = helpers.make_rule(
		KEY,
		release=True,
		title="Send the files of the folder",
		rule_trigger="delivery.file_placed",
		action="delivery.send_file",
		parameters=json.dumps(
			{"target": target.name, "file_fact": "delivery_file", "path": "api/documents/"}
		),
		conditions=[{"condition_group": 1, "fact": "delivery_file", "operator": "is set", "value": ""}],
	)
	folder = f"{FOLDER}/{helpers.COMPANY}"
	intake_site.ensure_folder(folder)
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": "statement.pdf",
			"content": documents_files.pdf(["An invented statement"]),
			"is_private": 1,
			"folder": folder,
		}
	).insert(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a step of its own between two bench commands
	record = engine.evaluate("File", file.name, 1)
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": "DocType",
			"reference_name": TARGET,
			"content": MARK,
		}
	).db_insert()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a step of its own between two bench commands
	assert record, "the release records a decision about the file"
	assert frappe.db.get_value("Automation Decision", record, ["rule", "executed"]) == (rule.name, 0)
	assert frappe.db.get_value("Automation Rule", rule.name, "state") == "Released"
	assert frappe.db.sql("select name from `__Auth` where doctype = %s", TARGET)


def check_what_the_upgrade_made_of_it():
	"""The rule is suspended, everything the pack recorded is there, the desk has no link to what is gone, and a person
	who confirms the open proposal sends nothing."""
	from automatisierungsbote import decisions
	from automatisierungsbote.tests import helpers

	state, reason = frappe.db.get_value("Automation Rule", {"rule_key": KEY}, ["state", "change_reason"])
	assert state == "Suspended", state
	assert reason
	record, facts = frappe.db.get_value(
		"Automation Decision", {"subject_type": "File", "rule": f"{KEY}-v1"}, ["name", "facts"]
	)
	assert '"delivery_file":' in facts, "the fact the arrivals and the copies are told by"
	assert decisions.verify(record)["valid"]
	assert frappe.db.count("Comment", {"reference_doctype": "DocType", "reference_name": TARGET}) == 1
	assert frappe.db.exists("Comment", {"reference_name": TARGET, "content": MARK})
	assert frappe.db.exists("File", {"folder": f"{FOLDER}/{helpers.COMPANY}"})
	assert frappe.db.exists("Error Log", {"method": "Automatisierungsbote: the delivery pack is gone"})
	assert not frappe.db.exists("DocType", TARGET)
	for child in ("Sidebar Item", "Workspace Link", "Workspace Shortcut"):
		assert not frappe.db.exists(child, {"link_to": TARGET}), child
	with mock.patch("requests.post") as post, mock.patch("smtplib.SMTP") as smtp:
		with helpers.as_user(helpers.user("manager")):
			try:
				decisions.confirm(record)
			except frappe.ValidationError:
				pass
			else:
				raise AssertionError("a proposal of an action that is gone was confirmed")
		post.assert_not_called()
		smtp.assert_not_called()
	frappe.db.rollback()
	assert frappe.db.get_value("Automation Decision", record, "executed") == 0


def check_the_site_without_the_app():
	"""After the removal of the app: its marks, the secrets and the table of the targets are gone, the files stay."""
	assert not frappe.db.exists("Comment", {"reference_doctype": "DocType", "reference_name": TARGET})
	assert not frappe.db.sql("select name from `__Auth` where doctype = %s", TARGET)
	assert not frappe.db.table_exists(TARGET, cached=False)
	assert frappe.db.exists("File", {"file_name": ["like", "statement%"], "is_folder": 0})


def main(site: str, step: str):
	frappe.init(site)
	frappe.connect()
	try:
		{
			"leave_what_the_pack_made": leave_what_the_pack_made,
			"check_what_the_upgrade_made_of_it": check_what_the_upgrade_made_of_it,
			"check_the_site_without_the_app": check_the_site_without_the_app,
		}[step]()
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main(*sys.argv[1:])
