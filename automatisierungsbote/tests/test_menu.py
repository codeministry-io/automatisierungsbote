"""The menu of the module, read from the files without a bench: the sidebar links the workspace and every list of
the module, each with an icon the desk has; the workspace leads to the same lists; the rail of ERPNext gets one
entry for the sidebar.

ERPNext shapes the sidebar of a module (erpnext/accounts/sidebar/accounts/accounts.json) as links with an icon of
their own, the workspace first. An icon is a symbol of the sprites the desk loads: those of Frappe and ERPNext,
pinned in desk_symbols.txt, and the app's own (app_include_icons in hooks.py).
"""

import csv
import json
from collections import Counter
from pathlib import Path
from unittest import TestCase
from xml.etree import ElementTree

from automatisierungsbote import hooks

APP = Path(__file__).resolve().parents[1]
MODULE = APP / "automatisierungsbote"
SIDEBAR = MODULE / "sidebar" / "automatisierungsbote" / "automatisierungsbote.json"
WORKSPACE = MODULE / "workspace" / "automatisierungsbote" / "automatisierungsbote.json"
DOCK = APP / "dock" / "automatisierungsbote" / "automatisierungsbote.json"
TRANSLATIONS = APP / "translations" / "de.csv"
DESK_SYMBOLS = Path(__file__).with_name("desk_symbols.txt")
# Frappe serves the public folder of an app under this path.
ASSETS = "/assets/automatisierungsbote/"
SVG = "{http://www.w3.org/2000/svg}"
# The desk cuts a label after about 22 characters, in the sidebar as on a shortcut card.
LONGEST_LABEL = 20
# The roles of ERPNext that work with what the first pack will automate, the auditor who reads the rules and
# decisions, and the manager and the reviewer of the app.
WORKSPACE_ROLES = {
	"Accounts Manager",
	"Accounts User",
	"Auditor",
	"System Manager",
	"Automatisierungsbote Manager",
	"Automatisierungsbote Reviewer",
}
# The card of the proposals that wait for a person: a filter of the list cannot leave out a proposal that a later
# evaluation of its document supersedes, so the count comes from the query of the review queue.
OPEN_PROPOSALS = "Open Proposals"
# The section of the sidebar and the card of the workspace that lead to the reports of the app.
REPORTS = "Reports"
# The card of the workspace that leads to the settings of the app and of its pack.
SETUP = "Setup"
OPEN_PROPOSALS_CARD = MODULE / "number_card" / "open_proposals" / "open_proposals.json"


def read_json(path: Path) -> dict:
	return json.loads(path.read_text(encoding="utf-8"))


def translations() -> dict[str, str]:
	"""The rows without a context; a row with one translates the label of a field of a DocType."""
	with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
		return {row[0]: row[1] for row in csv.reader(file) if len(row) == 2}


def lists() -> set[str]:
	"""The DocTypes of the module that are not child tables."""
	definitions = (read_json(path) for path in (MODULE / "doctype").glob("*/*.json"))
	return {definition["name"] for definition in definitions if not definition.get("istable")}


def app_reports() -> set[str]:
	"""The reports the module ships as files."""
	return {read_json(path)["name"] for path in (MODULE / "report").glob("*/*.json")}


def desk_symbols() -> set[str]:
	pinned = {
		line
		for line in DESK_SYMBOLS.read_text(encoding="utf-8").splitlines()
		if line and not line.startswith("#")
	}
	own = {
		symbol.get("id")
		for url in hooks.app_include_icons
		for symbol in ElementTree.parse(APP / "public" / url.removeprefix(ASSETS))
		.getroot()
		.iter(f"{SVG}symbol")
	}
	return pinned | own


def symbol(icon: str) -> str:
	"""The symbol the desk draws for an icon (frappe.utils.icon in frappe/public/js/frappe/utils/utils.js)."""
	return icon if icon.startswith("es-") else f"icon-{icon}"


class SidebarMenuTest(TestCase):
	def setUp(self):
		self.sidebar = read_json(SIDEBAR)
		self.items = self.sidebar["items"]

	def links(self) -> list[dict]:
		return [item for item in self.items if item["type"] == "Link"]

	def test_links_the_workspace_every_list_and_every_report_of_the_module(self):
		self.assertTrue(app_reports())
		offered = (
			{("Workspace", read_json(WORKSPACE)["name"])}
			| {("DocType", name) for name in lists()}
			| {("Report", name) for name in app_reports()}
		)
		linked = {(item["link_type"], item["link_to"]) for item in self.links()}
		self.assertEqual(sorted(offered - linked), [], "missing from the sidebar")
		self.assertEqual(sorted(linked - offered), [], "not of the app")

	def test_starts_with_the_workspace_and_ends_with_the_reports_in_their_section(self):
		self.assertEqual(
			(self.items[0]["link_type"], self.items[0]["link_to"]),
			("Workspace", read_json(WORKSPACE)["name"]),
		)
		sections = [index for index, item in enumerate(self.items) if item["type"] != "Link"]
		self.assertEqual([self.items[index]["type"] for index in sections], ["Section Break"])
		(section,) = sections
		self.assertEqual(self.items[section]["label"], REPORTS)
		before, after = self.items[:section], self.items[section + 1 :]
		self.assertEqual({(item["link_type"], item.get("child")) for item in after}, {("Report", 1)})
		self.assertEqual({item.get("child") for item in before}, {0})
		self.assertNotIn("Report", {item["link_type"] for item in before})

	def test_leads_to_the_daily_work_then_the_settings_then_the_delivery_targets(self):
		self.assertEqual(
			[(item["label"], item["link_to"]) for item in self.links() if not item.get("child")],
			[
				("Automatisierungsbote", read_json(WORKSPACE)["name"]),
				("Decisions", "Automation Decision"),
				("Rules", "Automation Rule"),
				("Settings", "Automation Company Settings"),
				("Bank Postings", "Bank Posting Settings"),
				("Delivery Targets", "Automation Delivery Target"),
			],
		)
		(target,) = [item for item in self.items if item["link_to"] == "Automation Delivery Target"]
		self.assertEqual(target["icon"], "send")

	def test_names_each_entry_once_with_its_own_icon_the_desk_has(self):
		targets = Counter((item["link_type"], item["link_to"]) for item in self.items)
		self.assertEqual([target for target, count in targets.items() if count > 1], [])
		icons = Counter(item.get("icon") for item in self.items)
		self.assertEqual([icon for icon, count in icons.items() if count > 1], [])
		symbols = desk_symbols()
		self.assertEqual(
			[item["label"] for item in self.items if symbol(item.get("icon") or "") not in symbols],
			[],
			"no icon, or one that no sprite of the desk has",
		)

	def test_belongs_to_the_module_of_the_app(self):
		self.assertEqual(
			{key: self.sidebar[key] for key in ("name", "module", "app", "standard")},
			{
				"name": "Automatisierungsbote",
				"module": "Automatisierungsbote",
				"app": "automatisierungsbote",
				"standard": 1,
			},
		)

	def test_every_label_reads_short_in_german(self):
		name = read_json(WORKSPACE)["name"]
		german = translations() | {name: name}
		labels = [item["label"] for item in self.items]
		self.assertEqual(
			sorted(label for label in labels if label not in german), [], "no German row in de.csv"
		)
		self.assertEqual([german[label] for label in labels if len(german[label]) > LONGEST_LABEL], [])


class DockTest(TestCase):
	def test_the_rail_of_erpnext_gets_one_entry_for_the_sidebar(self):
		dock = read_json(DOCK)
		self.assertEqual(
			{key: dock[key] for key in ("name", "app", "mount_on", "standard", "user")},
			{
				"name": "automatisierungsbote",
				"app": "automatisierungsbote",
				"mount_on": "erpnext",
				"standard": 1,
				"user": "",
			},
		)
		(entry,) = dock["items"]
		self.assertEqual((entry["link_type"], entry["link_to"]), ("Sidebar", read_json(SIDEBAR)["name"]))

	def test_the_header_of_the_sidebar_shows_the_icon_of_the_entry_on_the_rail(self):
		"""The desk draws the icon of the dock's entry in the header of the sidebar (frappe.get_module_icon)."""
		(entry,) = read_json(DOCK)["items"]
		self.assertEqual(read_json(SIDEBAR)["header_icon"], entry["icon"])
		self.assertIn(symbol(entry["icon"]), desk_symbols())


class WorkspaceMenuTest(TestCase):
	def setUp(self):
		self.workspace = read_json(WORKSPACE)

	def test_leads_to_the_list_of_each_doctype_of_the_module(self):
		shortcuts = {
			shortcut["link_to"]
			for shortcut in self.workspace["shortcuts"]
			if shortcut["type"] == "DocType" and shortcut.get("doc_view") == "List"
		}
		cards = {
			link["link_to"]
			for link in self.workspace["links"]
			if link["type"] == "Link" and link["link_type"] == "DocType"
		}
		self.assertEqual(shortcuts | cards, lists())
		self.assertEqual(shortcuts & cards, set())

	def test_lays_out_the_daily_work_in_one_row_and_the_setup_beside_the_reports(self):
		"""Three tiles of a third each for what a person opens daily, then two cards of a half each, then the block
		about the app; every row fills the twelve columns of the desk."""
		blocks = json.loads(self.workspace["content"])
		self.assertEqual(
			[
				(
					block["type"],
					block["data"].get("number_card_name")
					or block["data"].get("shortcut_name")
					or block["data"].get("card_name")
					or block["data"].get("custom_block_name"),
					block["data"]["col"],
				)
				for block in blocks
			],
			[
				("number_card", OPEN_PROPOSALS, 4),
				("shortcut", "Decisions", 4),
				("shortcut", "Rules", 4),
				("card", SETUP, 6),
				("card", REPORTS, 6),
				("spacer", None, 12),
				("custom_block", "Über Automatisierungsbote", 12),
			],
		)

	def test_the_card_setup_leads_to_the_settings_with_the_labels_and_icons_of_the_sidebar(self):
		links = self.workspace["links"]
		start = next(index for index, link in enumerate(links) if link["label"] == SETUP)
		card = links[start]
		entries = links[start + 1 : start + 1 + card["link_count"]]
		self.assertEqual((card["type"], card["link_count"]), ("Card Break", 3))
		sidebar = {
			item["link_to"]: item for item in read_json(SIDEBAR)["items"] if item["link_type"] == "DocType"
		}
		self.assertEqual(
			[(link["type"], link["link_type"], link["link_to"]) for link in entries],
			[
				("Link", "DocType", "Automation Company Settings"),
				("Link", "DocType", "Bank Posting Settings"),
				("Link", "DocType", "Automation Delivery Target"),
			],
		)
		for link in entries:
			with self.subTest(link=link["link_to"]):
				self.assertEqual(
					(link["label"], link["icon"]),
					(sidebar[link["link_to"]]["label"], sidebar[link["link_to"]]["icon"]),
				)

	def test_shows_every_shortcut_it_defines(self):
		blocks = json.loads(self.workspace["content"])
		shown = [block["data"]["shortcut_name"] for block in blocks if block["type"] == "shortcut"]
		self.assertEqual(sorted(shown), sorted(shortcut["label"] for shortcut in self.workspace["shortcuts"]))

	def test_is_a_public_workspace_of_the_module_with_an_icon_the_desk_has(self):
		self.assertEqual(
			{key: self.workspace[key] for key in ("name", "label", "title", "module", "public", "standard")},
			{
				"name": "Automatisierungsbote",
				"label": "Automatisierungsbote",
				"title": "Automatisierungsbote",
				"module": "Automatisierungsbote",
				"public": 1,
				"standard": 1,
			},
		)
		self.assertIn(symbol(self.workspace["icon"]), desk_symbols())

	def test_is_open_to_the_roles_of_the_accounting_the_auditor_and_the_manager_of_the_app(self):
		self.assertEqual({row["role"] for row in self.workspace["roles"]}, WORKSPACE_ROLES)

	def test_shows_the_open_proposals_first_with_their_count(self):
		blocks = json.loads(self.workspace["content"])
		self.assertEqual(
			(blocks[0]["type"], blocks[0]["data"]["number_card_name"]), ("number_card", OPEN_PROPOSALS)
		)
		self.assertEqual(
			[(card["label"], card["number_card_name"]) for card in self.workspace["number_cards"]],
			[(OPEN_PROPOSALS, OPEN_PROPOSALS)],
		)
		card = read_json(OPEN_PROPOSALS_CARD)
		self.assertEqual(
			{
				key: card[key]
				for key in (
					"doctype",
					"name",
					"label",
					"type",
					"method",
					"document_type",
					"module",
					"is_standard",
				)
			},
			{
				"doctype": "Number Card",
				"name": OPEN_PROPOSALS,
				"label": OPEN_PROPOSALS,
				"type": "Custom",
				"method": "automatisierungsbote.decisions.open_proposal_count",
				"document_type": "Automation Decision",
				"module": "Automatisierungsbote",
				"is_standard": 1,
			},
		)
		self.assertNotIn(OPEN_PROPOSALS, [shortcut["label"] for shortcut in self.workspace["shortcuts"]])

	def test_the_block_about_the_app_stays_at_the_bottom(self):
		blocks = json.loads(self.workspace["content"])
		self.assertEqual(blocks[-1]["type"], "custom_block")
		self.assertEqual(blocks[-1]["data"]["custom_block_name"], "Über Automatisierungsbote")

	def test_every_label_reads_in_german(self):
		labels = [shortcut["label"] for shortcut in self.workspace["shortcuts"]]
		labels += [link["label"] for link in self.workspace["links"]]
		self.assertEqual(sorted(set(labels) - translations().keys()), [])

	def test_the_card_reports_leads_to_every_report_of_the_app_with_its_icon(self):
		(card,) = [
			link
			for link in self.workspace["links"]
			if link["type"] == "Card Break" and link["label"] == REPORTS
		]
		reports = [
			link
			for link in self.workspace["links"]
			if link["type"] == "Link" and link["link_type"] == "Report"
		]
		self.assertEqual((card["label"], card["link_count"]), (REPORTS, len(reports)))
		self.assertEqual(
			sorted((link["link_type"], link["link_to"], link["is_query_report"]) for link in reports),
			sorted(("Report", name, 1) for name in app_reports()),
		)
		sidebar = {
			item["link_to"]: item for item in read_json(SIDEBAR)["items"] if item["link_type"] == "Report"
		}
		for link in reports:
			with self.subTest(report=link["link_to"]):
				self.assertEqual(
					(link["label"], link["icon"]),
					(sidebar[link["link_to"]]["label"], sidebar[link["link_to"]]["icon"]),
				)
				self.assertEqual(
					link["report_ref_doctype"],
					read_json(
						MODULE
						/ "report"
						/ link["link_to"].lower().replace(" ", "_")
						/ f"{link['link_to'].lower().replace(' ', '_')}.json"
					)["ref_doctype"],
				)
		blocks = json.loads(self.workspace["content"])
		self.assertIn(
			("card", REPORTS), [(block["type"], block["data"].get("card_name")) for block in blocks]
		)
