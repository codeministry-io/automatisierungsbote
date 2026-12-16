"""A document that is booked and sent, on a site: one File in the intake and one in the folder of the outgoing documents.
Each is the case of one trigger only, neither counts as a copy of the other, in whichever order or at the same moment
they arrive, and deleting or changing one leaves the content of the other, although Frappe keeps equal content once.
Every value is invented."""

import hashlib
import json
import os
from types import SimpleNamespace
from unittest import mock

import frappe
from frappe.utils import add_days

from automatisierungsbote import documents_rules, engine, flow_adapter
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import sales, statements
from automatisierungsbote.packs.delivery import delivery_site, mailing, outgoing, sending
from automatisierungsbote.packs.documents import intake, intake_site, line_accounts, schema
from automatisierungsbote.packs.documents.actions_site import make_custom_fields
from automatisierungsbote.tests import documents_data
from automatisierungsbote.tests import documents_files as files
from automatisierungsbote.tests.helpers import as_user, make_flow_model, make_rule, site_guard, user
from automatisierungsbote.tests.test_accounting_site import (
	ABBR,
	COMPANY,
	DAY,
	make_account,
	set_up_the_company,
)
from automatisierungsbote.tests.test_delivery_site import MailSiteCase, Response, Session
from automatisierungsbote.tests.test_documents_chain_site import Gateway
from automatisierungsbote.tests.test_documents_intake_site import IntakeTestCase, make_file
from automatisierungsbote.tests.test_documents_site import purchase_invoice, supplier
from automatisierungsbote.tests.test_engine import set_mode

setUpModule, tearDownModule = site_guard()

FILE, DECISION, SETTINGS = "File", "Automation Decision", "Automation Company Settings"
BOOKED, SENT = ("documents.file_received",), ("delivery.file_placed",)


class OutgoingSiteTest(IntakeTestCase):
	def setUp(self):
		super().setUp()
		self.registry = build(PACKS)
		self.use_registry(self.registry)
		delivery_site.ensure_folder()
		self.incoming = self.folder(f"{intake.INTAKE}/{self.company}")
		self.content = files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])

	def place(self, folder: str, content: bytes | None = None) -> str:
		with self.scheduled():
			return make_file("receipt.pdf", folder, content or self.content)

	def triggers(self, name: str) -> tuple[str, ...]:
		"""The triggers whose rules the engine would ask about a File, whatever their mode."""
		document = frappe.get_doc(FILE, name)
		found = engine._applying(self.registry, document, ("after_insert",), check=None)
		return tuple(trigger.name for trigger in found)

	def test_each_of_the_two_files_is_the_case_of_one_trigger_in_either_order(self):
		for first, second in ((self.incoming, outgoing.FOLDER), (outgoing.FOLDER, self.incoming)):
			with self.subTest(first=first):
				content = files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])
				names = {folder: self.place(folder, content) for folder in (first, second)}
				self.assertEqual(self.triggers(names[self.incoming]), BOOKED)
				self.assertEqual(self.triggers(names[outgoing.FOLDER]), SENT)

	def test_at_the_same_moment_and_with_a_decision_about_the_one_to_send_the_other_is_still_booked(self):
		sent = self.place(outgoing.FOLDER)
		engine.evaluate(FILE, sent, 1)
		booked = self.place(self.incoming)
		moment = frappe.db.get_value(FILE, sent, "creation")
		frappe.db.set_value(FILE, booked, "creation", moment, update_modified=False)
		document = frappe.get_doc(FILE, booked)
		self.assertIsNone(intake_site.copy_of(document))
		self.assertEqual((self.triggers(booked), self.triggers(sent)), (BOOKED, SENT))

	def test_a_real_copy_in_the_intake_is_still_one(self):
		first = self.place(self.incoming)
		self.place(outgoing.FOLDER)
		again = self.place(self.incoming)
		self.assertEqual(intake_site.copy_of(frappe.get_doc(FILE, again)), first)
		self.assertEqual(self.triggers(again), ())

	def test_deleting_or_changing_one_leaves_the_content_of_the_other(self):
		for gone, kept in ((self.incoming, outgoing.FOLDER), (outgoing.FOLDER, self.incoming)):
			with self.subTest(gone=gone):
				content = files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])
				names = {folder: self.place(folder, content) for folder in (gone, kept)}
				frappe.db.set_value(FILE, names[gone], "folder", "Home/Attachments")
				self.assertEqual(delivery_site._content(frappe.get_doc(FILE, names[kept])), content)
				frappe.delete_doc(FILE, names[gone], ignore_permissions=True, force=True)
				self.assertEqual(delivery_site._content(frappe.get_doc(FILE, names[kept])), content)

	def test_the_facts_and_the_company_of_a_file_to_deliver(self):
		name = self.place(outgoing.FOLDER)
		document = frappe.get_doc(FILE, name)
		found = delivery_site.provide_file(document)
		self.assertEqual((found["delivery_file"], found["delivery_kind"]), (name, "pdf"))
		self.assertEqual(len(found["delivery_digest"]), 64)
		intake_site.ensure_folder(f"{outgoing.FOLDER}/{self.company}")
		below = frappe.get_doc(FILE, self.place(f"{outgoing.FOLDER}/{self.company}"))
		self.assertEqual(delivery_site.company_of(below), self.company)

	def test_the_sweep_finds_the_files_of_the_folder_and_no_others(self):
		sent, booked = self.place(outgoing.FOLDER), self.place(self.incoming)
		table = frappe.qb.DocType(FILE)
		found = delivery_site.missed(self.company, "2000-01-01").select(table.name).run(pluck=True)
		self.assertIn(sent, found)
		self.assertNotIn(booked, found)

	def test_the_folder_is_made_once_and_goes_only_when_it_is_empty(self):
		delivery_site.ensure_folder()
		self.assertEqual(frappe.db.count(FILE, {"name": outgoing.FOLDER}), 1)
		self.place(outgoing.FOLDER)
		delivery_site.remove_folder()
		self.assertTrue(frappe.db.exists(FILE, outgoing.FOLDER))


DOMESTIC = f"Lieferung aus dem Inland - {ABBR}"
"""The template ERPNext makes for a company in Germany."""


class Models(Gateway):
	"""Reads the structure of the document and assigns each line to the account it is given."""

	def __init__(self, reading: dict, account: str):
		super().__init__(reading)
		lines = [
			{"line": str(number), "account": account, "asset": "no", "reason": "usual"}
			for number, _line in enumerate(reading["lines"], 1)
		]
		self.accounts = json.dumps({"tax_case": "domestic", "reason": "usual", "lines": lines})

	def __call__(self, kwargs):
		if kwargs["max_tokens"] == line_accounts.MAX_TOKENS:
			self.requests.append(dict(kwargs))
			return flow_adapter.Completion(self.accounts)
		return super().__call__(kwargs)


class WholeRuleSetTest(MailSiteCase, IntakeTestCase):
	"""Every rule of a company that books its receipts, sends its bank statements to an archive and its receipts and
	invoices by mail, all of them Automatic at once: a receipt gives one decision of the rules that book and one of the
	rule that sends, and no two rules ever meet on one document."""

	def setUp(self):
		IntakeTestCase.setUp(self)
		MailSiteCase.setUp(self)
		os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
		if not frappe.db.exists("DocType", flow_adapter.FLOW_MODEL):
			self.skipTest("this Frappe has no Flow module")
		self.use_registry(build(PACKS))
		# The company with the chart, the tax template and a supplier whose earlier invoices all went to one account.
		set_up_the_company()
		self.company = COMPANY
		self.office = make_account(
			"Delivery office supplies", "Indirect Expenses", "Expense", "Expense Account"
		)
		frappe.db.set_value(
			"Account", self.office, "account_number", "4930"
		)  # the numbers offered to a model
		self.supplier = supplier("Example Supplier GmbH", tax_id=documents_data.DOMESTIC_VAT_ID)
		for days in (90, 60, 30):
			purchase_invoice(
				self.supplier, add_days(DAY, -days), [(self.office, 100)], taxes_and_charges=DOMESTIC
			)
		make_custom_fields()
		if frappe.db.exists(SETTINGS, COMPANY):
			frappe.delete_doc(SETTINGS, COMPANY, ignore_permissions=True, force=True)
		frappe.get_doc("User", user("acting")).add_roles("Accounts User", "Accounts Manager")
		self.make_settings(COMPANY, 1)
		self.settings(COMPANY, model=make_flow_model(), automatic_allowed=1)
		for folder in (f"{intake.INTAKE}/{COMPANY}", f"{outgoing.FOLDER}/{COMPANY}"):
			delivery_site.ensure_folder()
			self.folder(folder)
		self.archive = frappe.get_doc(
			{
				"doctype": "Automation Delivery Target",
				"title": "Example Archive",
				"base_url": "https://archive.example.com",
			}
		).insert(ignore_permissions=True)
		with as_user(user("manager")):
			for key in documents_rules.load_starter_rules(COMPANY)["loaded"]:
				frappe.get_doc("Automation Rule", {"rule_key": key, "docstatus": 0}).submit()
		mail = {"target": self.target.name, "not_before": "2020-01-01"}
		asked = {
			"archive": self.archive.name,
			"archive_path": "api/documents/",
			"archive_field": "checksum",
			"archive_since": "2020-01-01T00:00:00+00:00",
		}
		to_archive = {"target": self.archive.name, "path": "api/documents/", "file_field": "document"}
		self.add_rule(statements.TRIGGER, sending.SEND_FILE, "statement_file", to_archive)
		self.add_rule(outgoing.TRIGGER, mailing.SEND_MAIL, "delivery_file", mail | asked)
		self.add_rule(
			sales.TRIGGER, mailing.SEND_MAIL, "sales_invoice_file", mail | {"source_fact": "sales_invoice"}
		)
		rules = frappe.get_all("Automation Rule", {"company": COMPANY, "docstatus": 1}, pluck="name")
		self.assertEqual(len(rules), 8)
		for rule in rules:
			set_mode(rule, "Automatic")
		# The models of this test have no record of hits; without one the engine keeps a rule with a model step in Shadow.
		proven = mock.patch.object(engine, "_proven", return_value=True)
		proven.start()
		self.addCleanup(proven.stop)

	def tearDown(self):
		IntakeTestCase.tearDown(self)  # rolls back to its own savepoint, not the whole transaction

	def add_rule(self, trigger: str, action: str, file_fact: str, parameters: dict) -> str:
		return make_rule(
			f"test.r{frappe.generate_hash(length=10)}",
			release=True,
			company=COMPANY,
			title=trigger,
			rule_trigger=trigger,
			action=action,
			parameters=json.dumps({"file_fact": file_fact, **parameters}),
			conditions=[{"condition_group": 1, "fact": file_fact, "operator": "is set", "value": ""}],
		).name

	def decide(self, reading: dict) -> tuple:
		"""Places a receipt in both folders and evaluates both files; returns the two decisions and what was mailed."""
		session = Session()
		content = files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])
		found = {"count": 1, "results": [{"id": 1, "added": "2030-01-01T00:00:00Z"}]}
		models = Models(schema.complete(reading), "4930")
		with (
			mock.patch.object(flow_adapter, "completion", side_effect=models),
			mock.patch.object(flow_adapter, "_vision_accepted", return_value=True),
			mock.patch("requests.get", return_value=Response(200, frappe.as_json(found).encode())),
			mock.patch(
				"frappe.email.doctype.email_account.email_account.EmailAccount.get_smtp_server",
				return_value=SimpleNamespace(session=session),
			),
			as_user(user("accounts_user")),
			self.scheduled(),
		):
			names = [
				make_file("receipt.pdf", f"{folder}/{COMPANY}", content)
				for folder in (intake.INTAKE, outgoing.FOLDER)
			]
			for name in names:
				engine.evaluate(FILE, name)
		made = []
		for name in names:
			[decision] = frappe.get_all(DECISION, {"subject_type": FILE, "subject": name}, pluck="name")
			made.append(frappe.get_doc(DECISION, decision))
		return (*made, session, content)

	def receipt(self, **changes) -> dict:
		reading = documents_data.reading(number=f"RE-{frappe.generate_hash(length=6)}", **changes)
		reading["document"]["issue_date"] = str(DAY)
		return reading

	def assert_sent_once(self, sent, session, content) -> None:
		self.assertEqual((sent.outcome, sent.mode, sent.executed), ("Certain", "Automatic", 1), sent.reasons)
		self.assertEqual(len(session.sent), 1)
		[mark] = self.marks()
		self.assertEqual((mark["state"], mark["source"]), ("sent", hashlib.sha256(content).hexdigest()))

	def test_an_invoice_of_a_known_supplier_is_booked_once_and_sent_once(self):
		before = frappe.db.count("Purchase Invoice", {"company": COMPANY})
		booked, sent, session, content = self.decide(self.receipt())
		self.assertEqual(
			(booked.outcome, booked.mode, booked.executed), ("Certain", "Automatic", 1), booked.reasons
		)
		self.assertEqual(booked.result_type, "Purchase Invoice")
		self.assertEqual(frappe.db.get_value("Purchase Invoice", booked.result_document, "docstatus"), 1)
		self.assertEqual(frappe.db.count("Purchase Invoice", {"company": COMPANY}), before + 1)
		self.assert_sent_once(sent, session, content)

	def test_what_a_person_has_to_book_and_what_is_no_invoice_are_sent_once_all_the_same(self):
		for changes, rule in (
			({"seller": "Example Stranger GmbH", "vat_id": "DE987654321"}, "documents.invoice_proposed."),
			({"kind": "reminder"}, "documents.file_away."),
		):
			with self.subTest(rule=rule):
				self.remove_marks()
				booked, sent, session, content = self.decide(self.receipt(**changes))
				self.assertTrue(str(booked.rule).startswith(rule), (booked.rule, booked.reasons))
				self.assert_sent_once(sent, session, content)

	def test_an_invoice_waits_for_its_pdf_is_sent_once_and_a_pdf_attached_again_sends_nothing(self):
		"""In the normal case nothing waits for the sweep: the PDF that is attached has the open case looked at again."""
		session = Session()
		invoice = frappe.get_doc(
			{"doctype": sales.DOCTYPE, "company": COMPANY, "customer": "Example Customer", "docstatus": 1}
		)
		invoice.update({"name": f"INV-{frappe.generate_hash(length=8)}", "posting_date": str(DAY)})
		invoice.db_insert()

		def attach(name: str) -> list[tuple]:
			with self.scheduled() as scheduled:
				frappe.get_doc(
					{
						"doctype": FILE,
						"file_name": name,
						"content": files.pdf([name, frappe.generate_hash(length=8)]),
						"is_private": 1,
						"attached_to_doctype": sales.DOCTYPE,
						"attached_to_name": invoice.name,
					}
				).insert(ignore_permissions=True)
			return [each for each in scheduled if each[:2] == (sales.DOCTYPE, invoice.name)]

		with mock.patch(
			"frappe.email.doctype.email_account.email_account.EmailAccount.get_smtp_server",
			return_value=SimpleNamespace(session=session),
		):
			first = frappe.get_doc(DECISION, engine.evaluate(sales.DOCTYPE, invoice.name))
			self.assertEqual((first.executed, session.sent), (0, []))
			[again] = attach("invoice.pdf")
			self.assertEqual(again, (sales.DOCTYPE, invoice.name, 2))
			second = frappe.get_doc(DECISION, engine.evaluate(*again))
			self.assertEqual(
				(second.outcome, second.executed, len(session.sent)), ("Certain", 1, 1), second.reasons
			)
			frappe.db.delete(FILE, {"attached_to_name": invoice.name})
			self.assertEqual(attach("invoice again.pdf"), [])
			engine._sweep_company(engine.site_registry.registry(), COMPANY)
			self.assertEqual(len(session.sent), 1)
			with self.assertRaises(delivery_site.Refused):
				replaced = frappe.db.get_value(FILE, {"attached_to_name": invoice.name})
				delivery_site.send_mail(json.loads(second.preview) | {"file": replaced})

	def test_a_rule_that_sends_the_file_of_the_intake_itself_cannot_be_saved(self):
		with self.assertRaisesRegex(frappe.ValidationError, "does not name a File"):
			self.add_rule(
				intake.TRIGGER,
				mailing.SEND_MAIL,
				"document_file",
				{"target": self.target.name, "not_before": "2020-01-01"},
			)

	def test_two_rules_that_meet_on_the_file_to_book_are_noticed_here_and_the_other_file_is_sent_all_the_same(
		self,
	):
		"""What the tests above would show if the rules of a company did meet."""
		[name] = frappe.get_all(
			"Automation Rule", {"company": COMPANY, "rule_key": ["like", "documents.invoice.%"]}, pluck="name"
		)
		rule = frappe.get_doc("Automation Rule", name)
		content = (
			"company",
			"rule_trigger",
			"action",
			"parameters",
			"prompt_template",
			"template_version",
			"answer_as",
		)
		row = ("condition_group", "fact", "operator", "value")
		twin = make_rule(
			f"test.r{frappe.generate_hash(length=10)}",
			release=True,
			**{field: rule.get(field) for field in content},
			conditions=[{field: each.get(field) for field in row} for each in rule.conditions],
		)
		set_mode(twin.name, "Automatic")
		booked, sent, session, content = self.decide(self.receipt())
		self.assertEqual((booked.outcome, booked.executed), ("Proposal", 0))
		self.assertIn("several_rules_match", booked.reasons)
		self.assert_sent_once(sent, session, content)
