"""The app as bench installs it, read from the files without a bench: its package data, its version and its hooks."""

import json
import re
import tomllib
from pathlib import Path
from unittest import TestCase

from automatisierungsbote import __version__, hooks
from automatisierungsbote.core.evaluation import ENGINE_EVENTS

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
MODULE = APP / "automatisierungsbote"
# PEP 440: a release X.Y.Z, or the development version X.Y.Z.devN before it.
VERSION = re.compile(r"\d+\.\d+\.\d+(?:\.dev\d+)?")


class PackageTest(TestCase):
	def setUp(self):
		self.project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

	def test_names_the_app_its_licence_and_the_versions_of_frappe_and_erpnext(self):
		project = self.project["project"]
		self.assertEqual(project["name"], "automatisierungsbote")
		self.assertEqual(project["license"], "AGPL-3.0-or-later")
		self.assertEqual(project["dynamic"], ["version"])
		self.assertEqual(project["requires-python"], ">=3.14")
		self.assertEqual(
			project["dependencies"],
			[
				"einvoice-parser @ git+https://github.com/encircle360-oss/einvoice-parser"
				"@7db4efd82eb9c015d7df4061997b484184a60a4a",
				"litellm==1.103.2",
				"pypdfium2==5.15.2",
			],
		)
		self.assertEqual(
			self.project["tool"]["bench"]["frappe-dependencies"],
			{"frappe": ">=16.0.0,<17.0.0", "erpnext": ">=16.0.0,<17.0.0"},
		)
		self.assertEqual(self.project["build-system"]["build-backend"], "flit_core.buildapi")

	def test_the_version_is_a_pep_440_version(self):
		self.assertIsNotNone(VERSION.fullmatch(__version__))

	def test_the_package_is_the_only_python_package_of_the_repository(self):
		"""flit builds the package named like the project."""
		packages = sorted(path.parent.name for path in ROOT.glob("*/__init__.py"))
		self.assertEqual(packages, ["automatisierungsbote"])


class HooksTest(TestCase):
	def test_name_the_app_and_need_erpnext(self):
		self.assertEqual((hooks.app_name, hooks.app_title), ("automatisierungsbote", "Automatisierungsbote"))
		self.assertEqual(hooks.app_publisher, "encircle360 GmbH")
		self.assertEqual(hooks.app_license, "AGPL-3.0-or-later")
		self.assertEqual(hooks.required_apps, ["frappe/erpnext"])
		self.assertEqual((APP / "modules.txt").read_text(encoding="utf-8"), "Automatisierungsbote\n")

	def test_the_app_changes_nothing_a_user_sees_beyond_its_own_menu_and_doctypes(self):
		"""No scripts on stock forms, no overrides, no permission hooks; the engine's hook on the submit of any
		document and its sweep are the only document event and the only scheduled job; installing and migrating set
		up the roles of the app, removing it takes away what it made. The provider for Bankbote is named for Bankbote
		to call and changes nothing on its own."""
		names = {name for name in vars(hooks) if not name.startswith("_")}
		self.assertEqual(
			sorted(
				names
				- {
					"app_name",
					"app_title",
					"app_publisher",
					"app_description",
					"app_email",
					"app_license",
					"required_apps",
					"app_include_icons",
					"fixtures",
					"after_install",
					"after_migrate",
					"after_uninstall",
					"doc_events",
					"doctype_js",
					"doctype_list_js",
					"scheduler_events",
					"bankbote_reconciliation_providers",
				}
			),
			[],
		)
		self.assertEqual(
			hooks.fixtures,
			[{"dt": "Custom HTML Block", "filters": [["name", "=", "Über Automatisierungsbote"]]}],
		)
		self.assertEqual(hooks.after_install, ["automatisierungsbote.install.after_install"])
		self.assertEqual(hooks.after_migrate, ["automatisierungsbote.install.after_migrate"])
		self.assertEqual(hooks.after_uninstall, ["automatisierungsbote.install.after_uninstall"])

	def test_the_engine_is_hooked_to_the_submit_and_the_insert_of_any_document_and_sweeps_every_fifteen_minutes(
		self,
	):
		"""One wildcard hook for the events the engine evaluates, never one before the submit, and the sweep."""
		self.assertEqual(
			hooks.doc_events["*"],
			dict.fromkeys(ENGINE_EVENTS, "automatisierungsbote.engine.on_document_event"),
		)
		self.assertEqual(
			hooks.scheduler_events, {"cron": {"*/15 * * * *": ["automatisierungsbote.engine.sweep"]}}
		)

	def test_a_decision_with_a_result_links_the_voucher_of_the_accounting_pack(self):
		self.assertEqual(
			sorted(hooks.doc_events),
			["*", "Attachment Queue", "Automation Decision", "File", "Purchase Invoice"],
		)
		link = "automatisierungsbote.packs.accounting.site.link_decision"
		invoice = "automatisierungsbote.packs.documents.actions_site.link_decision"
		self.assertEqual(
			hooks.doc_events["Automation Decision"],
			{
				"after_insert": [
					link,
					invoice,
					"automatisierungsbote.packs.documents.intake_site.note_on_entry",
				],
				"on_update": [link, invoice],
			},
		)
		self.assertEqual(
			hooks.doc_events["Attachment Queue"],
			{
				"on_change": ["automatisierungsbote.packs.documents.intake_site.on_entry_saved"],
				"on_trash": ["automatisierungsbote.packs.documents.intake_site.release_entry_file"],
			},
		)

	def test_the_custom_field_of_the_documents_pack_is_the_one_of_the_vouchers_on_the_purchase_invoice(self):
		"""The decision a purchase invoice was drafted for: read only and not copied, made on install and migrate by
		install.py like the fields of the accounting pack, and removed with the app."""
		from automatisierungsbote.packs.documents import actions_site

		self.assertEqual(list(actions_site.CUSTOM_FIELDS), ["Purchase Invoice"])
		(field,) = actions_site.CUSTOM_FIELDS["Purchase Invoice"]
		self.assertEqual(
			field,
			{
				"fieldname": "automation_decision",
				"label": "Automation Decision",
				"fieldtype": "Link",
				"options": "Automation Decision",
				"read_only": 1,
				"no_copy": 1,
				"print_hide": 1,
				"insert_after": "remarks",
			},
		)
		source = (APP / "install.py").read_text(encoding="utf-8")
		for call in ("make_custom_fields", "remove_custom_fields"):
			self.assertIn(f"actions_site.{call}()", source)
		self.assertEqual(source.count("actions_site.make_custom_fields()"), 2)

	def test_a_draft_that_a_person_deletes_gives_the_original_documents_back_first(self):
		self.assertEqual(
			hooks.doc_events["Purchase Invoice"],
			{"on_trash": ["automatisierungsbote.packs.documents.actions_site.release_files"]},
		)

	def test_a_file_that_cannot_be_placed_moves_to_to_clarify_when_it_is_inserted(self):
		self.assertEqual(
			hooks.doc_events["File"],
			{"after_insert": ["automatisierungsbote.packs.documents.intake_site.on_file_inserted"]},
		)

	def test_the_list_of_purchase_invoices_loads_the_script_of_the_upload(self):
		self.assertEqual(hooks.doctype_list_js, {"Purchase Invoice": "public/js/purchase_invoice_list.js"})
		self.assertTrue((APP / "public" / "js" / "purchase_invoice_list.js").is_file())

	def test_the_form_of_a_purchase_invoice_loads_the_script_that_fills_it_from_the_reading_of_an_upload(
		self,
	):
		self.assertEqual(hooks.doctype_js, {"Purchase Invoice": "public/js/purchase_invoice.js"})
		script = (APP / "public" / "js" / "purchase_invoice.js").read_text(encoding="utf-8")
		self.assertIn("attachment_queue", script)
		self.assertIn("documents_upload.queue_prefill", script)

	def test_the_form_of_a_draft_purchase_invoice_shows_the_lines_whose_account_is_in_doubt_until_it_is_submitted(
		self,
	):
		script = (APP / "public" / "js" / "purchase_invoice.js").read_text(encoding="utf-8")
		self.assertIn("documents_upload.draft_doubts", script)
		self.assertIn("frm.doc.docstatus !== 0", script)
		self.assertIn("automation_decision", script)
		self.assertIn("set_intro", script)
		self.assertNotIn("validate", script)
		self.assertNotIn("before_submit", script)

	def test_the_patch_that_makes_the_folders_of_the_intake_is_listed_after_the_model_sync(self):
		patches = (APP / "patches.txt").read_text(encoding="utf-8")
		listed = patches.split("[post_model_sync]")[1]
		self.assertIn("automatisierungsbote.patches.make_incoming_folders", listed.split())
		self.assertTrue((APP / "patches" / "make_incoming_folders.py").is_file())
		self.assertTrue((APP / "patches" / "__init__.py").is_file())

	def test_the_provider_of_the_reconciliation_workbench_is_named_by_its_hook_alone(self):
		"""Bankbote reads the hook when it is installed; without Bankbote the entry is a name nobody reads."""
		self.assertEqual(
			hooks.bankbote_reconciliation_providers, ["automatisierungsbote.integrations.bankbote.PROVIDER"]
		)

	def test_the_approved_custom_fields_of_the_accounting_pack(self):
		"""F1 and F2: the decision a voucher was posted for, on Journal Entry and Payment Entry, read only and not
		copied; install.py makes them, so they are no file of the app."""
		from automatisierungsbote.packs.accounting import site

		self.assertEqual(sorted(site.CUSTOM_FIELDS), ["Journal Entry", "Payment Entry"])
		for doctype, after in (("Journal Entry", "user_remark"), ("Payment Entry", "remarks")):
			with self.subTest(doctype=doctype):
				(field,) = site.CUSTOM_FIELDS[doctype]
				self.assertEqual(
					field,
					{
						"fieldname": "automation_decision",
						"label": "Automation Decision",
						"fieldtype": "Link",
						"options": "Automation Decision",
						"read_only": 1,
						"no_copy": 1,
						"print_hide": 1,
						"insert_after": after,
					},
				)

	def test_the_app_brings_its_doctypes_and_no_custom_field_property_setter_or_role_file(self):
		"""The DocTypes of the core are approved by the maintainer (AGENTS.md); custom fields and property setters on
		stock DocTypes need that approval too, and the roles are made by install.py, not shipped as records."""
		self.assertEqual(
			sorted(
				path.name
				for path in (MODULE / "doctype").iterdir()
				if path.is_dir() and path.name != "__pycache__"
			),
			[
				"automation_company_settings",
				"automation_decision",
				"automation_decision_check",
				"automation_rule",
				"automation_rule_condition",
				"bank_posting_settings",
				"bank_posting_stop_counterparty",
			],
		)
		for path in APP.rglob("*.json"):
			with self.subTest(file=str(path.relative_to(APP))):
				content = json.loads(path.read_text(encoding="utf-8"))
				for document in content if isinstance(content, list) else [content]:
					self.assertNotIn(document.get("doctype"), {"Custom Field", "Property Setter", "Role"})
					if document.get("doctype") == "DocType":
						self.assertEqual(path.parent.parent, MODULE / "doctype")
