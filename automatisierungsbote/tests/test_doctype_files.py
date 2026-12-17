"""The DocTypes of the core as their definitions fix them, read without a bench: which exist, their fields, who may
do what with them, and what the definitions alone already hold, such as fields that only the app writes."""

import json
from pathlib import Path
from unittest import TestCase

DOCTYPES = Path(__file__).resolve().parents[1] / "automatisierungsbote" / "doctype"
MANAGER = "Automatisierungsbote Manager"
REVIEWER = "Automatisierungsbote Reviewer"
ENGINE = "Automatisierungsbote"
LAYOUT = {"Section Break", "Column Break"}
RIGHTS = (
	"read",
	"write",
	"create",
	"delete",
	"submit",
	"cancel",
	"amend",
	"report",
	"export",
	"import",
	"share",
	"print",
	"email",
)
READER = {"read", "report", "export", "print"}
# The DocTypes of the accounting pack, which its own tests describe.
PACK_DOCTYPES = ("Bank Posting Settings", "Bank Posting Stop Counterparty")

FIELDS = {
	"Automation Rule": {
		"rule_key": ("Data", None),
		"title": ("Data", None),
		"company": ("Link", "Company"),
		"version": ("Int", None),
		"state": ("Select", "Draft\nReleased\nSuspended\nRetired"),
		"mode": ("Select", "Off\nShadow\nProposal\nAutomatic"),
		"content_hash": ("Data", None),
		"rule_trigger": ("Autocomplete", None),
		"conditions": ("Table", "Automation Rule Condition"),
		"action": ("Autocomplete", None),
		"parameters": ("Code", "JSON"),
		"checks": ("Small Text", None),
		"prompt_template": ("Autocomplete", None),
		"template_version": ("Int", None),
		"answer_as": ("Data", None),
		"change_reason": ("Small Text", None),
		"amended_from": ("Link", "Automation Rule"),
	},
	"Automation Rule Condition": {
		"condition_group": ("Int", None),
		"fact": ("Autocomplete", None),
		"operator": (
			"Select",
			"equals\nis not\nis one of\nis not one of\nstarts with\nends with\ncontains\nmatches pattern\n"
			"between\ngreater than\nless than\nis set\nis not set",
		),
		"value": ("Small Text", None),
		"second_value": ("Data", None),
	},
	"Automation Decision": {
		"subject_type": ("Link", "DocType"),
		"subject": ("Dynamic Link", "subject_type"),
		"company": ("Link", "Company"),
		"generation": ("Int", None),
		"origin": ("Select", "Rule\nPerson"),
		"outcome": ("Select", "Certain\nProposal\nCandidate\nNone"),
		"mode": ("Select", "Off\nShadow\nProposal\nAutomatic"),
		"executed": ("Check", None),
		"rule": ("Link", "Automation Rule"),
		"rule_key": ("Data", None),
		"rule_version": ("Int", None),
		"rule_hash": ("Data", None),
		"result_type": ("Link", "DocType"),
		"result_document": ("Dynamic Link", "result_type"),
		"facts": ("Code", "JSON"),
		"checks": ("Table", "Automation Decision Check"),
		"preview": ("Code", "JSON"),
		"reasons": ("Code", "JSON"),
		"prompt_template": ("Data", None),
		"template_version": ("Int", None),
		"model": ("Data", None),
		"model_answer": ("Select", "\nValid\nNo Answer"),
		"duration_ms": ("Int", None),
		"facts_sent": ("Code", "JSON"),
		"raw_answer": ("Code", None),
		"review": ("Select", "\nConfirmed\nChanged\nRejected"),
		"reviewed_by": ("Link", "User"),
		"reviewed_at": ("Datetime", None),
		"review_values": ("Code", "JSON"),
		"review_reason": ("Small Text", None),
		"undone_by": ("Link", "User"),
		"undone_at": ("Datetime", None),
		"undo_reason": ("Small Text", None),
		"shadow_agreement": ("Select", "Unknown\nAgreed\nDisagreed"),
		"compared_at": ("Datetime", None),
		"comparison_basis": ("Data", None),
		"compared_type": ("Link", "DocType"),
		"compared_document": ("Data", None),
		"canonical_json": ("Code", "JSON"),
		"digest": ("Data", None),
	},
	"Automation Decision Check": {
		"check_name": ("Data", None),
		"passed": ("Check", None),
		"reason_code": ("Data", None),
		"detail": ("Code", None),
	},
	"Automation Company Settings": {
		"company": ("Link", "Company"),
		"evaluation_enabled": ("Check", None),
		"evaluate_from": ("Date", None),
		"automatic_allowed": ("Check", None),
		"acting_user": ("Link", "User"),
		"model_steps_allowed": ("Check", None),
		"model": ("Autocomplete", None),
		"second_model": ("Autocomplete", None),
		"model_setup": ("JSON", None),
		"printed_names": ("Small Text", None),
	},
	"Automation Delivery Target": {
		"title": ("Data", None),
		"transport": ("Select", "HTTP\nMail"),
		"base_url": ("Data", None),
		"disabled": ("Check", None),
		"header_name": ("Data", None),
		"secret": ("Password", None),
		"email_account": ("Link", "Email Account"),
		"recipient": ("Password", None),
	},
}

PERMISSIONS = {
	"Automation Rule": {
		MANAGER: {"read", "write", "create", "delete", "submit", "report", "export", "print"},
		REVIEWER: READER | {"create"},
		ENGINE: {"read"},
		"Accounts Manager": READER,
		"Accounts User": {"read", "print"},
		"Auditor": READER,
		"System Manager": READER,
	},
	"Automation Decision": {
		MANAGER: READER,
		REVIEWER: READER,
		ENGINE: {"read"},
		"Accounts Manager": READER,
		"Accounts User": {"read", "print"},
		"Auditor": READER,
		"System Manager": READER,
	},
	"Automation Company Settings": {
		MANAGER: {"read", "write", "create", "report", "print"},
		REVIEWER: {"read", "report", "print"},
		ENGINE: {"read"},
		"System Manager": {"read", "report", "print"},
	},
	"Automation Delivery Target": {
		MANAGER: {"read", "write", "create", "report", "print"},
		REVIEWER: {"read", "report", "print"},
		ENGINE: {"read"},
		"System Manager": {"read", "report", "print"},
	},
	"Automation Rule Condition": {},
	"Automation Decision Check": {},
}


def definition(name: str) -> dict:
	folder = DOCTYPES / name.lower().replace(" ", "_")
	return json.loads((folder / f"{folder.name}.json").read_text(encoding="utf-8"))


def data_fields(name: str) -> dict[str, dict]:
	return {
		field["fieldname"]: field for field in definition(name)["fields"] if field["fieldtype"] not in LAYOUT
	}


class DefinitionsTest(TestCase):
	def test_the_module_has_the_six_doctypes_of_the_core(self):
		found = sorted(
			json.loads(path.read_text(encoding="utf-8"))["name"] for path in DOCTYPES.glob("*/*.json")
		)
		self.assertEqual(found, sorted([*FIELDS, *PACK_DOCTYPES]))
		for name in FIELDS:
			with self.subTest(doctype=name):
				document = definition(name)
				self.assertEqual(
					(document["module"], document["doctype"]), ("Automatisierungsbote", "DocType")
				)
				self.assertEqual(
					document["field_order"], [field["fieldname"] for field in document["fields"]]
				)
				self.assertTrue(document["description"])

	def test_each_doctype_has_exactly_its_fields(self):
		for name, expected in FIELDS.items():
			with self.subTest(doctype=name):
				self.assertEqual(
					{
						fieldname: (field["fieldtype"], field.get("options"))
						for fieldname, field in data_fields(name).items()
					},
					expected,
				)

	def test_the_kinds_of_document(self):
		kinds = {
			name: {
				key: definition(name).get(key, 0)
				for key in ("is_submittable", "istable", "issingle", "track_changes")
			}
			for name in FIELDS
		}
		self.assertEqual(
			kinds,
			{
				"Automation Rule": {"is_submittable": 1, "istable": 0, "issingle": 0, "track_changes": 1},
				"Automation Rule Condition": {
					"is_submittable": 0,
					"istable": 1,
					"issingle": 0,
					"track_changes": 0,
				},
				"Automation Decision": {"is_submittable": 0, "istable": 0, "issingle": 0, "track_changes": 1},
				"Automation Decision Check": {
					"is_submittable": 0,
					"istable": 1,
					"issingle": 0,
					"track_changes": 0,
				},
				"Automation Company Settings": {
					"is_submittable": 0,
					"istable": 0,
					"issingle": 0,
					"track_changes": 1,
				},
				"Automation Delivery Target": {
					"is_submittable": 0,
					"istable": 0,
					"issingle": 0,
					"track_changes": 1,
				},
			},
		)


class PermissionsTest(TestCase):
	def test_the_matrix_of_roles_and_rights(self):
		for name, expected in PERMISSIONS.items():
			with self.subTest(doctype=name):
				found = {}
				for row in definition(name)["permissions"]:
					self.assertEqual(row.get("permlevel", 0), 0)
					self.assertFalse(row.get("if_owner"))
					self.assertNotIn(row["role"], found, "one rule per role")
					found[row["role"]] = {right for right in RIGHTS if row.get(right)}
				self.assertEqual(found, expected)

	def test_the_reviewer_reads_the_settings_of_the_bank_postings_and_changes_nothing(self):
		rows = [row for row in definition("Bank Posting Settings")["permissions"] if row["role"] == REVIEWER]
		self.assertEqual([{right for right in RIGHTS if row.get(right)} for row in rows], [READER])

	def test_nobody_may_create_write_or_delete_a_decision_or_cancel_or_amend_a_rule(self):
		for row in definition("Automation Decision")["permissions"]:
			self.assertFalse(
				{"write", "create", "delete", "import", "submit"} & {r for r in RIGHTS if row.get(r)}
			)
		for row in definition("Automation Rule")["permissions"]:
			self.assertFalse({"cancel", "amend", "import"} & {r for r in RIGHTS if row.get(r)})


class RuleDefinitionTest(TestCase):
	def test_only_state_mode_and_the_reason_of_their_change_may_change_after_release(self):
		fields = data_fields("Automation Rule")
		self.assertEqual(
			sorted(name for name, field in fields.items() if field.get("allow_on_submit")),
			["change_reason", "mode", "state"],
		)
		self.assertEqual(
			sorted(name for name, field in fields.items() if field.get("read_only")),
			["amended_from", "change_reason", "content_hash", "state", "version"],
		)
		self.assertEqual(fields["change_reason"].get("no_copy"), 1)

	def test_the_key_and_the_company_are_set_once(self):
		fields = data_fields("Automation Rule")
		self.assertEqual(
			sorted(name for name, field in fields.items() if field.get("set_only_once")),
			["company", "rule_key"],
		)

	def test_a_rule_is_shown_by_its_title_where_it_is_linked(self):
		"""A link to a rule, in a decision or a column of a report, reads as its title and still opens the version."""
		document = definition("Automation Rule")
		self.assertEqual((document["title_field"], document["show_title_field_in_link"]), ("title", 1))

	def test_a_draft_starts_in_shadow(self):
		fields = data_fields("Automation Rule")
		self.assertEqual((fields["state"]["default"], fields["mode"]["default"]), ("Draft", "Shadow"))


class DecisionDefinitionTest(TestCase):
	def test_every_field_is_read_only_and_nobody_makes_one_in_the_desk(self):
		for name in ("Automation Decision", "Automation Decision Check"):
			with self.subTest(doctype=name):
				self.assertEqual(
					[f for f, field in data_fields(name).items() if not field.get("read_only")], []
				)
		self.assertEqual(definition("Automation Decision")["in_create"], 1)

	def test_what_the_core_made_is_stored_verbatim_and_shown_escaped(self):
		"""Frappe sanitises markup in text fields, which would change what the digest covers; a Code field keeps the
		text as it is and the desk shows it escaped."""
		for name, fieldnames in (
			(
				"Automation Decision",
				("facts", "preview", "reasons", "facts_sent", "raw_answer", "canonical_json"),
			),
			("Automation Decision Check", ("detail",)),
		):
			for fieldname in fieldnames:
				with self.subTest(field=fieldname):
					self.assertEqual(data_fields(name)[fieldname]["fieldtype"], "Code")

	def test_the_stored_fields_sit_in_collapsed_sections_below_the_presentation(self):
		"""The form shows the presentation of a decision first; its stored fields stay, folded away."""
		sections = {
			field["fieldname"]: field.get("collapsible", 0)
			for field in definition("Automation Decision")["fields"]
			if field["fieldtype"] == "Section Break"
		}
		self.assertEqual(sections, dict.fromkeys(sections, 1))

	def test_the_list_of_decisions_gives_the_summary_the_room(self):
		"""The list shows the summary of the document as its title, the status and the mode with the rule's title in a
		column of fixed width; the outcome is in the status, and the ID is hidden by the list's settings."""
		fields = definition("Automation Decision")["fields"]
		self.assertEqual(definition("Automation Decision")["title_field"], "subject")
		self.assertEqual(
			[field["fieldname"] for field in fields if field.get("in_list_view")], ["subject", "mode"]
		)
		widths = {field["fieldname"]: field.get("width") for field in fields if field.get("in_list_view")}
		self.assertEqual(widths["mode"], "340px")
		script = (DOCTYPES / "automation_decision" / "automation_decision_list.js").read_text(
			encoding="utf-8"
		)
		self.assertIn("hide_name_column: true", script)

	def test_a_decision_is_one_of_a_rule_unless_the_app_records_one_a_person_took(self):
		origin = data_fields("Automation Decision")["origin"]
		self.assertEqual((origin["default"], origin["label"], origin.get("read_only")), ("Rule", "Origin", 1))

	def test_a_shadow_comparison_starts_unknown(self):
		self.assertEqual(data_fields("Automation Decision")["shadow_agreement"]["default"], "Unknown")


class SettingsDefinitionTest(TestCase):
	def test_one_document_per_company_named_by_it(self):
		document = definition("Automation Company Settings")
		company = data_fields("Automation Company Settings")["company"]
		self.assertEqual(document["autoname"], "field:company")
		self.assertEqual(
			(company.get("reqd"), company.get("unique"), company.get("set_only_once")), (1, 1, 1)
		)

	def test_the_model_is_no_link_so_that_a_site_without_the_flow_module_installs_the_app(self):
		for name in FIELDS:
			for fieldname, field in data_fields(name).items():
				with self.subTest(doctype=name, field=fieldname):
					self.assertFalse(str(field.get("options") or "").startswith("Flow "))


class DeliveryTargetDefinitionTest(TestCase):
	def test_the_form_has_the_target_beside_its_switch_and_the_header_beside_its_secret(self):
		document = definition("Automation Delivery Target")
		self.assertEqual(
			document["field_order"],
			[
				"title",
				"transport",
				"base_url",
				"column_break_general",
				"disabled",
				"header_section",
				"header_name",
				"column_break_header",
				"secret",
				"mail_section",
				"email_account",
				"column_break_mail",
				"recipient",
			],
		)
		layout = {
			field["fieldname"]: (field["fieldtype"], field.get("label"))
			for field in document["fields"]
			if field["fieldtype"] in LAYOUT
		}
		self.assertEqual(
			layout,
			{
				"column_break_general": ("Column Break", None),
				"header_section": ("Section Break", "Header"),
				"column_break_header": ("Column Break", None),
				"mail_section": ("Section Break", "Mail"),
				"column_break_mail": ("Column Break", None),
			},
		)

	def test_each_transport_shows_and_requires_only_its_own_fields(self):
		"""HTTP shows the base URL and the header, Mail the account and the recipient; each requires only its own. A
		field of the other transport that still holds a value stays visible, because the check asks to clear it."""
		document = definition("Automation Delivery Target")
		http, mail = "eval:doc.transport=='HTTP'", "eval:doc.transport=='Mail'"
		shown = {field["fieldname"]: field.get("depends_on") for field in document["fields"]}
		required = {field["fieldname"]: field.get("mandatory_depends_on") for field in document["fields"]}
		self.assertEqual(shown["base_url"], f"{http}||doc.base_url")
		self.assertEqual(shown["header_section"], f"{http}||doc.header_name||doc.secret")
		self.assertEqual(shown["mail_section"], f"{mail}||doc.email_account||doc.recipient")
		self.assertEqual((shown["email_account"], shown["recipient"]), (None, None))
		self.assertEqual(
			(required["base_url"], required["email_account"], required["recipient"]), (http, mail, mail)
		)
		self.assertEqual(data_fields("Automation Delivery Target")["transport"]["default"], "HTTP")

	def test_a_target_is_named_by_hash_and_shown_by_its_title_where_it_is_linked(self):
		"""A new title keeps the name that a link to the target holds, and the link still reads as the title."""
		document = definition("Automation Delivery Target")
		self.assertEqual(
			(document["autoname"], document["title_field"], document["show_title_field_in_link"]),
			("hash", "title", 1),
		)
		self.assertFalse(document.get("allow_rename"))

	def test_the_secret_and_the_recipient_are_passwords_that_no_list_filter_or_search_shows(self):
		"""The recipient of a mail target is an upload address that lets anyone file documents, so it is kept like the
		secret."""
		document = definition("Automation Delivery Target")
		for name in ("secret", "recipient"):
			field = data_fields("Automation Delivery Target")[name]
			self.assertEqual(field["fieldtype"], "Password")
			for key in ("in_list_view", "in_standard_filter", "in_global_search", "in_preview", "bold"):
				with self.subTest(field=name, key=key):
					self.assertFalse(field.get(key))
			self.assertNotIn(name, str(document.get("search_fields") or ""))
			self.assertNotIn(name, (document["title_field"], document.get("sort_field")))

	def test_the_list_shows_title_transport_base_url_and_header_name_and_filters_by_transport_and_disabled(
		self,
	):
		fields = definition("Automation Delivery Target")["fields"]
		self.assertEqual(
			[field["fieldname"] for field in fields if field.get("in_list_view")],
			["title", "transport", "base_url", "header_name"],
		)
		self.assertEqual(
			[field["fieldname"] for field in fields if field.get("in_standard_filter")],
			["transport", "disabled"],
		)

	def test_title_and_transport_are_required_and_a_new_target_is_not_disabled(self):
		fields = data_fields("Automation Delivery Target")
		self.assertEqual(
			sorted(name for name, field in fields.items() if field.get("reqd")), ["title", "transport"]
		)
		self.assertEqual((fields["disabled"]["default"], fields["disabled"]["label"]), ("0", "Disabled"))

	def test_every_field_says_what_it_is_for(self):
		for fieldname, field in data_fields("Automation Delivery Target").items():
			with self.subTest(field=fieldname):
				self.assertTrue(field.get("description"))


class ListColumnsTest(TestCase):
	"""The lists give their titles the width they need: the desk sizes a column by the width of its field, and a column
	without one shares what is left with the others, which cuts a long title while space stays unused."""

	def widths(self, doctype: str) -> dict[str, int]:
		definition = json.loads((DOCTYPES / doctype / f"{doctype}.json").read_text(encoding="utf-8"))
		return {
			field["fieldname"]: int(str(field.get("width") or "0").removesuffix("px"))
			for field in definition["fields"]
			if field.get("in_list_view")
		}

	def test_the_decisions_give_the_document_and_the_mode_with_its_rule_their_width(self):
		widths = self.widths("automation_decision")
		self.assertGreaterEqual(widths["subject"], 400)
		self.assertGreaterEqual(widths["mode"], 340)

	def test_the_rules_give_the_title_its_width(self):
		self.assertGreaterEqual(self.widths("automation_rule")["title"], 360)
