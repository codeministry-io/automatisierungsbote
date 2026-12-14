"""What the desk shows of the app on a site: the workspace with its block Über Automatisierungsbote, the sidebar and
the entry on the rail of ERPNext, in English and in German."""

import csv
import json
from contextlib import contextmanager
from pathlib import Path

import frappe
from frappe import _
from frappe.desk.desktop import get_desktop_page
from frappe.desk.doctype.dock.dock import resolve_app_dock
from frappe.desk.doctype.sidebar.sidebar import resolve_sidebar
from frappe.tests import IntegrationTestCase
from frappe.utils.change_log import get_versions

from automatisierungsbote import about, about_block
from automatisierungsbote.tests.helpers import site_guard

setUpModule, tearDownModule = site_guard()

MODULE = "Automatisierungsbote"
READER = "automatisierungsbote-reader@example.com"
TRANSLATIONS = Path(__file__).resolve().parents[1] / "translations" / "de.csv"


def make_user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Reader",
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		).insert(ignore_permissions=True)
	return email


def german_rows() -> dict[str, str]:
	"""The rows of the German translation without a context."""
	with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
		return {row[0]: row[1] for row in csv.reader(file) if len(row) == 2}


@contextmanager
def in_german():
	before = frappe.local.lang
	frappe.local.lang = "de"
	try:
		yield
	finally:
		frappe.local.lang = before


class WorkspaceTest(IntegrationTestCase):
	def test_the_workspace_is_installed_with_the_block(self):
		workspace = frappe.get_doc("Workspace", MODULE)
		self.assertEqual((workspace.module, workspace.public), (MODULE, 1))
		self.assertEqual(
			sorted(row.role for row in workspace.roles),
			[
				"Accounts Manager",
				"Accounts User",
				"Auditor",
				"Automatisierungsbote Manager",
				"Automatisierungsbote Reviewer",
				"System Manager",
			],
		)
		page = get_desktop_page(json.dumps({"name": MODULE, "title": MODULE, "public": 1}))
		self.assertIn(about.BLOCK, [block.label for block in page["custom_blocks"]["items"]])

	def test_the_sidebar_of_the_module_is_installed_and_shown(self):
		sidebar = frappe.get_doc("Sidebar", MODULE)
		self.assertEqual((sidebar.module, sidebar.app, sidebar.standard), (MODULE, "automatisierungsbote", 1))
		resolved = resolve_sidebar(MODULE, frappe.session.user)
		self.assertFalse(resolved.computed)
		self.assertEqual(resolved.header_icon, "automatisierungsbote-soft")
		self.assertEqual(
			[(item["link_type"], item["link_to"]) for item in resolved.items],
			[
				("Workspace", MODULE),
				("DocType", "Automation Decision"),
				("DocType", "Automation Rule"),
				("DocType", "Automation Company Settings"),
				("DocType", "Bank Posting Settings"),
				("DocType", "Automation Delivery Target"),
				("DocType", None),
				("Report", "Automatic Postings by Month"),
				("Report", "Open Money in Transit"),
				("Report", "Shadow Comparison"),
				("Report", "Rule Register"),
			],
		)

	def test_the_card_setup_leads_to_the_settings_and_the_delivery_targets(self):
		links = frappe.get_doc("Workspace", MODULE).links
		start = next(
			index for index, link in enumerate(links) if link.type == "Card Break" and link.label == "Setup"
		)
		self.assertEqual(links[start].link_count, 3)
		self.assertEqual(
			[(link.type, link.link_type, link.link_to) for link in links[start + 1 : start + 4]],
			[
				("Link", "DocType", "Automation Company Settings"),
				("Link", "DocType", "Bank Posting Settings"),
				("Link", "DocType", "Automation Delivery Target"),
			],
		)

	def test_the_rail_of_erpnext_leads_to_the_sidebar(self):
		rail = resolve_app_dock("erpnext")
		self.assertIn(("Sidebar", MODULE), [(item.get("link_type"), item.get("link_to")) for item in rail])

	def test_the_app_brings_the_doctypes_and_roles_of_the_core_and_no_custom_field(self):
		self.assertEqual(
			sorted(frappe.get_all("DocType", filters={"module": MODULE}, pluck="name")),
			[
				"Automation Company Settings",
				"Automation Decision",
				"Automation Decision Check",
				"Automation Delivery Target",
				"Automation Rule",
				"Automation Rule Condition",
				"Bank Posting Settings",
				"Bank Posting Stop Counterparty",
			],
		)
		self.assertEqual(frappe.get_all("Custom Field", filters={"module": MODULE}, pluck="name"), [])
		self.assertEqual(
			sorted(frappe.get_all("Role", filters={"name": ["like", "Automatisierungsbote%"]}, pluck="name")),
			["Automatisierungsbote", "Automatisierungsbote Manager", "Automatisierungsbote Reviewer"],
		)

	def test_the_decisions_have_a_unique_index_per_document_and_evaluation(self):
		indexes = frappe.db.sql(
			"show index from `tabAutomation Decision` where Key_name = 'unique_subject_generation'",
			as_dict=True,
		)
		self.assertEqual(
			[(row.Column_name, row.Non_unique) for row in sorted(indexes, key=lambda row: row.Seq_in_index)],
			[("subject_type", 0), ("subject", 0), ("generation", 0)],
		)

	def test_every_list_of_the_module_reads_in_german(self):
		with in_german():
			for doctype in (
				"Automation Rule",
				"Automation Decision",
				"Automation Company Settings",
				"Bank Posting Settings",
				"Automation Delivery Target",
			):
				with self.subTest(doctype=doctype):
					self.assertNotEqual(_(doctype), doctype)


class AboutBlockTest(IntegrationTestCase):
	def test_the_endpoint_shows_the_installed_version_and_the_links(self):
		markup = about_block.render()
		self.assertIn(f"Automatisierungsbote {get_versions()['automatisierungsbote']['version']}", markup)
		for _label, url in about.links("en"):
			with self.subTest(url=url):
				self.assertIn(f'href="{url}"', markup)
		self.assertIn('href="https://encircle360.com/?ref=automatisierungsbote"', markup)

	def test_the_endpoint_speaks_the_language_of_the_user(self):
		with in_german():
			markup = about_block.render()
		self.assertIn("Automatisierungsbote ist freie Software (AGPL-3.0) der encircle360 GmbH", markup)
		self.assertIn("Ohne Gewähr. Wer sie betreibt", markup)
		for _label, url in about.links("de"):
			with self.subTest(url=url):
				self.assertIn(f'href="{url}"', markup)

	def test_every_text_of_the_block_reads_in_german_on_the_site(self):
		with in_german():
			translated = {text: _(text) for text in about.TEXTS}
		self.assertEqual(translated, {text: german_rows()[text] for text in about.TEXTS})
		self.assertEqual(
			[text for text, german in translated.items() if german == text], ["Community (Matrix)"]
		)
		self.assertEqual(translated[about.TITLE], about.BLOCK)

	def test_the_block_is_installed_and_open_to_every_user_of_the_desk(self):
		block = frappe.get_doc("Custom HTML Block", about.BLOCK)
		self.assertEqual((block.private, block.roles), (0, []))
		self.assertIn("automatisierungsbote.about_block.render", block.script)
		make_user(READER, ["Accounts User"])
		self.assertTrue(frappe.has_permission("Custom HTML Block", "read", about.BLOCK, user=READER))
