"""Every text of the app a user reads has its German row in translations/de.csv: the texts of the block Über
Automatisierungsbote, the labels of the menu, the names, labels, descriptions and options of the DocTypes, the texts
of the forms and lists in their scripts, every message of the server, the messages of the settings of the accounting
pack, why an account of the rule of the tax office is suggested, the labels of the facts the packs declare, the labels
and help texts of the parameters of their actions, and the texts a decision is presented with: those of the
presentation and those of the views of the accounting pack.
The app's own name reads the same in both languages."""

import csv
import json
import re
from pathlib import Path
from unittest import TestCase

from automatisierungsbote import about, hooks, messages
from automatisierungsbote.core import pattern
from automatisierungsbote.core.registry import Kind, build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import pickers, starter, tax_accounts, transit
from automatisierungsbote.packs.accounting import views as accounting_views
from automatisierungsbote.packs.accounting.settings import TEXTS as SETTINGS_TEXTS
from automatisierungsbote.packs.documents import checks as documents_checks
from automatisierungsbote.packs.documents import comparison as documents_comparison
from automatisierungsbote.packs.documents import intake, structure_templates
from automatisierungsbote.packs.documents import plans as documents_plans
from automatisierungsbote.packs.documents import starter as documents_starter
from automatisierungsbote.packs.documents import views as documents_views
from automatisierungsbote.packs.receivables import checks as receivables_checks
from automatisierungsbote.packs.receivables import comparison as receivables_comparison
from automatisierungsbote.packs.receivables import plans as receivables_plans
from automatisierungsbote.packs.receivables import starter as receivables_starter
from automatisierungsbote.records import drafts, presentation, reports, sheet

APP = Path(__file__).resolve().parents[1]
TRANSLATIONS = APP / "translations" / "de.csv"
MENU = (
	*APP.glob("automatisierungsbote/sidebar/*/*.json"),
	*APP.glob("automatisierungsbote/workspace/*/*.json"),
	*APP.glob("automatisierungsbote/number_card/*/*.json"),
	*APP.glob("dock/*/*.json"),
)
DOCTYPES = APP / "automatisierungsbote" / "doctype"
REPORTS = APP / "automatisierungsbote" / "report"
PRINT_FORMATS = APP / "automatisierungsbote" / "print_format"
# A text the scripts of the desk translate: __("...") with a literal in double quotes.
SCRIPT_TEXT = re.compile(r'__\(\s*"((?:[^"\\]|\\.)*)"')


def doctype_texts() -> set[str]:
	texts = set()
	for path in DOCTYPES.glob("*/*.json"):
		definition = json.loads(path.read_text(encoding="utf-8"))
		texts |= {definition["name"], definition.get("description") or ""}
		for field in definition["fields"]:
			texts |= {field.get("label") or "", field.get("description") or ""}
			if field["fieldtype"] == "Select":
				texts |= set((field.get("options") or "").split("\n"))
	return texts - {""}


def script_texts() -> set[str]:
	return {
		match.encode().decode("unicode_escape")
		for path in APP.rglob("*.js")
		for match in SCRIPT_TEXT.findall(path.read_text(encoding="utf-8"))
	}


def fact_labels() -> set[str]:
	"""The labels of the facts and of the values a fact offers, those of a follow-up question of a template included."""
	registry = build(PACKS)
	followed = [
		fact
		for name in registry.names(Kind.PROMPT_TEMPLATE)
		if (then := registry.prompt_template(name).then) is not None
		for fact in then.facts
	]
	return {
		label
		for fact in (*registry.facts(), *followed)
		for label in (fact.label, *(choice for _value, choice in fact.choices))
	}


def title_texts() -> set[str]:
	"""The titles of the actions and prompt templates the packs declare."""
	registry = build(PACKS)
	titles = {registry.action(name).title for name in registry.names(Kind.ACTION)}
	titles |= {registry.prompt_template(name).title for name in registry.names(Kind.PROMPT_TEMPLATE)}
	return titles - {None}


def block_titles() -> set[str]:
	"""The titles of the context blocks the packs declare, which the dialog of Model Setup shows as the tick list, and
	the titles of the blocks the templates of the documents pack bring, which a pack declares when it registers them."""
	registry = build(PACKS)
	titles = {registry.context_block(name).title for name in registry.names(Kind.CONTEXT_BLOCK)}
	return titles | {block.title for block in structure_templates.CONTEXT_BLOCKS}


def parameter_texts() -> set[str]:
	"""The labels and help texts of the parameters the actions of the packs declare, and what each filter of a link
	parameter requires."""
	registry = build(PACKS)
	return {
		text
		for name in registry.names(Kind.ACTION)
		for parameter in registry.action(name).parameters
		for text in (
			parameter.label,
			parameter.help,
			*(item.requirement for item in parameter.filters),
			*(said for _name, said in parameter.placeholder_help),
		)
	} - {""}


def starter_texts() -> set[str]:
	"""The titles of the starter rules, the templates of their remarks and the warnings of the optional ones, which the
	desk translates as it offers and loads them."""
	return (
		set(starter.TITLES.values())
		| set(starter.REMARKS.values())
		| set(starter.WARNINGS.values())
		| set(documents_starter.TEXTS)
		| set(receivables_starter.TEXTS)
	)


def presentation_texts() -> set[str]:
	"""The texts a decision is presented with: the sentences of the core and those the packs give."""
	return (
		set(presentation.TEXTS)
		| set(accounting_views.TEXTS)
		| set(drafts.TEXTS)
		| set(documents_checks.TEXTS)
		| set(documents_comparison.TEXTS)
		| set(documents_plans.TEXTS)
		| set(documents_views.TEXTS)
		| set(receivables_checks.TEXTS)
		| set(receivables_comparison.TEXTS)
		| set(receivables_plans.TEXTS)
	)


def report_texts() -> set[str]:
	"""The names of the reports and of the print format, the labels of their columns and every text of their rows
	and of the rule sheet."""
	names = {
		json.loads(path.read_text(encoding="utf-8"))["name"]
		for path in (*REPORTS.glob("*/*.json"), *PRINT_FORMATS.glob("*/*.json"))
	}
	return names | set(reports.TEXTS) | set(sheet.TEXTS) | set(transit.TEXTS)


def rows() -> list[list[str]]:
	with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
		return list(csv.reader(file))


def translations() -> dict[str, str]:
	"""The rows without a context: the text everywhere the app shows it."""
	return {row[0]: row[1] for row in rows() if len(row) == 2}


def in_context() -> dict[tuple[str, str], str]:
	"""The rows with a context, by text and context: Frappe takes them before a row of any app without one."""
	return {(row[0], row[2]): row[1] for row in rows() if len(row) == 3}


def field_labels() -> set[tuple[str, str]]:
	"""Each label of a field of the app's DocTypes with its DocType, the context the desk translates it in."""
	found = set()
	for path in DOCTYPES.glob("*/*.json"):
		definition = json.loads(path.read_text(encoding="utf-8"))
		found |= {
			(field["label"], definition["name"]) for field in definition["fields"] if field.get("label")
		}
	return found


def menu_texts() -> set[str]:
	texts = set()
	for path in MENU:
		document = json.loads(path.read_text(encoding="utf-8"))
		texts |= {document.get("title") or "", document.get("label") or ""}
		texts |= {item.get("label") or item.get("title") or "" for item in document.get("items", [])}
		texts |= {shortcut["label"] for shortcut in document.get("shortcuts", [])}
		texts |= {link["label"] for link in document.get("links", [])}
	return texts - {""}


class TranslationsTest(TestCase):
	def setUp(self):
		self.german = translations()

	def test_every_text_of_the_block(self):
		self.assertEqual(sorted(set(about.TEXTS) - self.german.keys()), [])

	def test_every_label_of_the_menu(self):
		self.assertTrue(MENU)
		self.assertEqual(sorted(menu_texts() - self.german.keys() - {hooks.app_title}), [])

	def test_every_name_label_description_and_option_of_the_doctypes(self):
		self.assertTrue(doctype_texts())
		self.assertEqual(sorted(doctype_texts() - self.german.keys()), [])

	def test_every_text_of_the_scripts_of_the_desk(self):
		self.assertTrue(script_texts())
		self.assertEqual(sorted(script_texts() - self.german.keys()), [])

	def test_every_message_of_the_server(self):
		self.assertTrue(messages.TEXTS)
		self.assertEqual(sorted(set(messages.TEXTS) - self.german.keys()), [])

	def test_every_refusal_of_a_pattern(self):
		self.assertEqual(sorted(set(pattern.TEXTS) - self.german.keys()), [])

	def test_every_message_of_the_settings_of_the_accounting_pack(self):
		self.assertEqual(sorted({text.value for text in SETTINGS_TEXTS} - self.german.keys()), [])

	def test_every_text_of_the_intake_of_documents(self):
		self.assertEqual(sorted(set(intake.TEXTS) - self.german.keys()), [])
		self.assertEqual(
			[self.german[text] for text in (intake.INTAKE_NAME, intake.CLARIFY_NAME, intake.TITLE)],
			["Belegeingang", "Zu klären", "Belege"],
		)

	def test_every_label_of_a_fact_the_packs_declare(self):
		self.assertEqual(sorted(fact_labels() - self.german.keys()), [])

	def test_every_title_of_an_action_and_a_template_the_packs_declare(self):
		self.assertTrue(title_texts())
		self.assertEqual(sorted(title_texts() - self.german.keys()), [])

	def test_every_text_a_decision_is_presented_with(self):
		self.assertEqual(sorted(presentation_texts() - self.german.keys()), [])

	def test_every_text_of_the_reports_and_the_rule_sheet(self):
		self.assertTrue(report_texts())
		self.assertEqual(sorted(report_texts() - self.german.keys()), [])

	def test_a_named_placeholder_survives_the_translation(self):
		for english in presentation_texts() | report_texts():
			with self.subTest(text=english):
				self.assertEqual(
					sorted(re.findall(r"\{[a-z_]+\}", self.german.get(english, english))),
					sorted(re.findall(r"\{[a-z_]+\}", english)),
				)

	def test_every_title_of_a_context_block_the_packs_declare(self):
		self.assertTrue(block_titles())
		self.assertEqual(sorted(block_titles() - self.german.keys()), [])

	def test_every_label_and_help_of_a_parameter_the_packs_declare(self):
		self.assertTrue(parameter_texts())
		self.assertEqual(sorted(parameter_texts() - self.german.keys()), [])

	def test_every_meaning_of_an_event_code_of_the_payment_service(self):
		self.assertTrue(pickers.EVENT_CODE_MEANINGS)
		self.assertEqual(sorted(set(pickers.EVENT_CODE_MEANINGS.values()) - self.german.keys()), [])

	def test_every_reason_of_a_suggested_account_of_the_rule_of_the_tax_office(self):
		self.assertEqual(sorted(set(tax_accounts.WHY.values()) - self.german.keys()), [])

	def test_every_title_and_remark_of_a_starter_rule(self):
		self.assertEqual(sorted(starter_texts() - self.german.keys()), [])

	def test_a_remark_keeps_its_placeholders_in_german(self):
		for english in starter.REMARKS.values():
			with self.subTest(text=english):
				self.assertEqual(
					sorted(re.findall(r"\{[a-z_]+\}", self.german.get(english, ""))),
					sorted(re.findall(r"\{[a-z_]+\}", english)),
				)

	def test_the_names_of_the_doctypes_in_german(self):
		self.assertEqual(
			[
				self.german[name]
				for name in ("Automation Rule", "Automation Rule Condition", "Automation Decision")
			],
			["Regel", "Bedingung", "Entscheidung"],
		)
		self.assertEqual(
			(self.german["Automation Decision Check"], self.german["Automation Company Settings"]),
			("Prüfung", "Automatisierungs-Einstellungen"),
		)

	def test_the_reviewer_in_german(self):
		self.assertEqual(self.german["Automatisierungsbote Reviewer"], "Automatisierungsbote Prüfer")

	def test_the_origin_of_a_decision_in_german(self):
		self.assertEqual(
			[self.german[text] for text in ("Origin", "Rule", "Person")], ["Herkunft", "Regel", "Person"]
		)

	def test_no_row_is_empty_or_twice(self):
		found = rows()
		self.assertEqual(
			[row for row in found if len(row) not in (2, 3) or not all(part.strip() for part in row)], []
		)
		self.assertEqual(len(found), len({(row[0], row[2] if len(row) == 3 else "") for row in found}))

	def test_every_label_of_a_field_has_a_row_in_the_context_of_its_doctype(self):
		"""The desk translates the label of a field in the context of its DocType; a row there wins over a row without
		context of any other app installed beside this one, whose translation of a short text such as "Outcome" may
		mean something else."""
		self.assertTrue(field_labels())
		self.assertEqual(sorted(field_labels() - in_context().keys()), [])
		self.assertEqual(sorted(in_context().keys() - field_labels()), [])

	def test_the_group_of_a_condition_fits_its_column(self):
		self.assertEqual(in_context()[("Condition Group", "Automation Rule Condition")], "Gruppe")

	def test_the_outcome_of_a_decision_in_german(self):
		self.assertEqual(in_context()[("Outcome", "Automation Decision")], "Ergebnisklasse")

	def test_every_row_translates_a_text_of_the_app(self):
		"""A row whose English text the app no longer has is removed with it."""
		known = (
			set(about.TEXTS)
			| menu_texts()
			| doctype_texts()
			| script_texts()
			| set(messages.TEXTS)
			| set(pattern.TEXTS)
			| {text.value for text in SETTINGS_TEXTS}
			| fact_labels()
			| title_texts()
			| block_titles()
			| parameter_texts()
			| starter_texts()
			| set(pickers.EVENT_CODE_MEANINGS.values())
			| set(tax_accounts.WHY.values())
			| presentation_texts()
			| report_texts()
			| set(intake.TEXTS)
		)
		self.assertEqual(sorted(self.german.keys() - known), [])

	def test_a_placeholder_survives_the_translation(self):
		for english, german in self.german.items():
			with self.subTest(text=english):
				for placeholder in ("{0}", "{1}"):
					self.assertEqual(english.count(placeholder), german.count(placeholder))

	def test_an_option_value_reads_as_a_word_of_its_own(self):
		self.assertEqual(self.german["Off"], "Aus")
