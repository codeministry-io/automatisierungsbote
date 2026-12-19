"""Cases of the delivery by mail from the document to the mail, on a site with the rules of a whole company: invoices that
are submitted, cancelled and amended as ERPNext does it, with the PDF a site makes of them; a person who confirms or
changes; a file a person moves; a first day that has not come; a mail server that is down; and an archive that keeps the
old receipts out. Nothing reaches a mail server or an archive. Every value is invented."""

import hashlib
import json
from unittest import mock

import frappe
from frappe.utils import add_days, add_to_date, now_datetime, nowdate

from automatisierungsbote import decisions, engine, rules, site_registry
from automatisierungsbote.core import provider_retry
from automatisierungsbote.packs.accounting import sales
from automatisierungsbote.packs.delivery import delivery_site, outgoing
from automatisierungsbote.packs.documents import intake, intake_site
from automatisierungsbote.tests import documents_files as files
from automatisierungsbote.tests.helpers import as_user, site_guard, user
from automatisierungsbote.tests.test_accounting_site import COMPANY, CUSTOMER, DAY, ITEM, PRICE_LIST, account
from automatisierungsbote.tests.test_delivery_outgoing_site import DECISION, FILE, RuleSetCase
from automatisierungsbote.tests.test_delivery_site import Response, Session
from automatisierungsbote.tests.test_documents_intake_site import make_file
from automatisierungsbote.tests.test_engine import set_mode

setUpModule, tearDownModule = site_guard()

RULE = "Automation Rule"


class SalesInvoiceCase(RuleSetCase):
	def submitted(self, pdf: bool = True, **changes):
		"""A Sales Invoice submitted through ERPNext, with the PDF a site makes of it on the submit."""
		with self.scheduled():
			invoice = frappe.get_doc(
				{
					"doctype": sales.DOCTYPE,
					"company": COMPANY,
					"customer": CUSTOMER,
					"posting_date": DAY,
					"set_posting_time": 1,
					"due_date": add_days(DAY, 20),
					"currency": "EUR",
					"selling_price_list": PRICE_LIST,
					"items": [{"item_code": ITEM, "qty": 1, "rate": 100, "income_account": account("Sales")}],
				}
				| changes
			).insert()
			invoice.submit()
			if pdf:
				self.print_of(invoice)
		return invoice

	def print_of(self, invoice, name: str | None = None, folder: str = sales.FOLDER) -> str:
		intake_site.ensure_folder(sales.FOLDER)
		return (
			frappe.get_doc(
				{
					"doctype": FILE,
					"file_name": name or f"{invoice.name}.pdf",
					"content": files.pdf([invoice.name, frappe.generate_hash(length=8)]),
					"folder": folder,
					"is_private": 1,
					"attached_to_doctype": sales.DOCTYPE,
					"attached_to_name": invoice.name,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def evaluated(self, invoice, session=None, generation: int = 1, **server):
		with self.mail_server(session or Session(), **server):
			name = engine.evaluate(sales.DOCTYPE, invoice.name, generation)
		return frappe.get_doc(DECISION, name) if name else None

	def proposal(self, invoice):
		"""The decision about an invoice whose rule only proposes."""
		with as_user(user("manager")):
			frappe.db.set_value(RULE, self.invoices, "mode", "Proposal")
		return self.evaluated(invoice)

	def act(self, what, decision, *args, session=None) -> str | None:
		"""What a reviewer does with a proposal; returns the message when it is refused."""
		with self.mail_server(session or Session()), as_user(user("reviewer")):
			try:
				what(decision.name, *args)
			except frappe.ValidationError as refused:
				return str(refused)
		return None


class SalesInvoiceCasesTest(SalesInvoiceCase):
	def test_a_submitted_invoice_is_sent_once_with_the_pdf_made_of_it(self):
		session = Session()
		invoice = self.submitted()
		decision = self.evaluated(invoice, session)
		self.assertEqual((decision.outcome, decision.executed), ("Certain", 1), decision.reasons)
		[(message, _sender, _recipients)] = session.sent
		[attachment] = message.iter_attachments()
		self.assertEqual(attachment.get_filename(), f"{invoice.name}.pdf")

	def test_the_pdf_of_the_submit_is_there_whichever_hook_runs_first(self):
		"""The evaluation is scheduled for after the commit, so what the request attaches is there in either order."""
		for attach_first in (True, False):
			with self.subTest(attach_first=attach_first):
				invoice = self.submitted(pdf=False)
				with self.scheduled() as scheduled:
					if attach_first:
						self.print_of(invoice)
					engine.on_document_event(invoice, "on_submit")
					if not attach_first:
						self.print_of(invoice)
				self.assertIn((sales.DOCTYPE, invoice.name, 1), scheduled)
				session = Session()
				self.assertEqual((self.evaluated(invoice, session).executed, len(session.sent)), (1, 1))

	def test_it_waits_for_its_pdf_and_one_attached_again_sends_nothing(self):
		session = Session()
		invoice = self.submitted(pdf=False)
		first = self.evaluated(invoice, session)
		self.assertEqual((first.outcome, first.executed, session.sent), ("Proposal", 0, []))
		self.assertEqual(first.rule, self.invoices)
		self.assertEqual(self.reason_of(first, "delivery.mail_complete"), "file_missing")
		with self.scheduled() as scheduled:
			self.print_of(invoice)
		self.assertIn((sales.DOCTYPE, invoice.name, 2), scheduled)
		second = self.evaluated(invoice, session, 2)
		self.assertEqual((second.executed, len(session.sent)), (1, 1), second.reasons)
		with self.scheduled() as scheduled:
			self.print_of(invoice)
		self.assertNotIn(invoice.name, [subject for _type, subject, _generation in scheduled])
		self.assertEqual(len(session.sent), 1)

	@staticmethod
	def reason_of(decision, check: str) -> str:
		[found] = [row.reason_code for row in decision.checks if row.check_name == check]
		return found

	def test_any_other_pdf_is_a_case_a_person_sees_and_is_never_sent(self):
		invoice = self.submitted(pdf=False)
		self.print_of(invoice, "Timesheet.pdf", "Home/Attachments")
		session = Session()
		decision = self.evaluated(invoice, session)
		self.assertEqual((decision.outcome, decision.rule, session.sent), ("Proposal", self.invoices, []))
		self.assertEqual(self.reason_of(decision, "delivery.mail_complete"), "file_unidentified")

	def test_an_amended_invoice_is_not_sent_as_the_pdf_of_the_cancelled_one(self):
		invoice = self.submitted()
		with self.scheduled():
			invoice.cancel()
			amended = frappe.copy_doc(invoice)
			amended.amended_from = invoice.name
			amended.docstatus = 0
			amended.insert()
			amended.submit()
		before, copied = (
			frappe.get_all(FILE, {"attached_to_name": each.name}, pluck="file_name")
			for each in (invoice, amended)
		)
		self.assertEqual((len(copied), copied), (1, before))
		session = Session()
		first = self.evaluated(amended, session)
		self.assertEqual((first.outcome, session.sent), ("Proposal", []))
		self.assertEqual(self.reason_of(first, "delivery.mail_complete"), "file_unidentified")
		with self.scheduled():
			made = self.print_of(amended)
		second = self.evaluated(amended, session, 2)
		self.assertEqual((second.executed, json.loads(second.preview)["file"]), (1, made), second.reasons)
		self.assertEqual(len(session.sent), 1)

	def test_an_invoice_cancelled_after_the_proposal_cannot_be_confirmed(self):
		invoice = self.submitted()
		proposal = self.proposal(invoice)
		self.assertEqual((proposal.outcome, proposal.mode, proposal.executed), ("Proposal", "Proposal", 0))
		with self.scheduled():
			frappe.get_doc(sales.DOCTYPE, invoice.name).cancel()
		session = Session()
		self.assertIn("no longer what", self.act(decisions.confirm, proposal, session=session))
		self.assertEqual((session.sent, self.marks()), ([], []))

	def test_a_pdf_that_changed_after_the_proposal_cannot_be_confirmed(self):
		for change in ("content", "another", "gone"):
			with self.subTest(change=change):
				invoice = self.submitted()
				proposal = self.proposal(invoice)
				file = json.loads(proposal.preview)["file"]
				if change == "content":
					with open(frappe.get_doc(FILE, file).get_full_path(), "ab") as held:
						held.write(b"changed")
				elif change == "another":
					self.print_of(invoice)
				else:
					frappe.db.delete(FILE, {"name": file})
				session = Session()
				self.assertIn("has changed", self.act(decisions.confirm, proposal, session=session))
				self.assertEqual((session.sent, self.marks()), ([], []))

	def test_a_proposal_that_still_holds_is_confirmed_and_sent(self):
		invoice = self.submitted()
		proposal = self.proposal(invoice)
		session = Session()
		self.assertIsNone(self.act(decisions.confirm, proposal, session=session))
		self.assertEqual(len(session.sent), 1)

	def test_a_person_cannot_change_where_when_or_as_what_it_is_sent(self):
		proposal = self.proposal(self.submitted())
		for values in (
			{"not_before": "2000-01-01"},
			{"target": self.archive.name},
			{"source_fact": "sales_invoice_customer"},
			{"file_fact": "sales_invoice_file"},
			{"archive": ""},
			{"archive_taken_in": ["0" * 64]},
		):
			with self.subTest(values=values):
				session = Session()
				said = self.act(decisions.change, proposal, json.dumps(values), session=session)
				self.assertIn("Only the rule sets this", said)
				self.assertEqual((session.sent, self.marks()), ([], []))
				with as_user(user("reviewer")):
					shown = decisions.change_preview(proposal.name, json.dumps(values))
				self.assertIn("Only the rule sets this", shown["problem"])

	def test_a_person_and_the_job_lock_the_document_before_its_decisions(self):
		proposal = self.proposal(self.submitted())
		locked = []
		real = frappe.db.get_value

		def seen(doctype, *args, **kwargs):
			if kwargs.get("for_update") and doctype in (DECISION, sales.DOCTYPE):
				locked.append(doctype)
			return real(doctype, *args, **kwargs)

		with mock.patch.object(frappe.db, "get_value", side_effect=seen):
			self.assertIsNone(self.act(decisions.confirm, proposal))
			self.assertEqual(locked[:2], [sales.DOCTYPE, DECISION])
			locked.clear()
			waiting = self.evaluated(self.submitted(pdf=False))
			locked.clear()
			row = frappe._dict(
				{key: waiting.get(key) for key in ("name", "subject_type", "subject", "generation")}
			)
			engine._recheck(site_registry.registry(), row)
			self.assertEqual(locked[:2], [sales.DOCTYPE, DECISION])

	def test_an_evaluation_that_lost_to_another_transaction_is_taken_up_by_the_next_sweep(self):
		for error, kept_away in ((frappe.QueryDeadlockError("lost"), 0), (ValueError("broken"), 1)):
			with self.subTest(error=type(error).__name__):
				invoice = self.submitted()
				# the Error Log is not part of the transaction a test rolls back
				self.addCleanup(frappe.db.delete, "Error Log", {"reference_name": invoice.name})
				with mock.patch.object(engine, "_scope", side_effect=error):
					self.assertIsNone(self.evaluated(invoice))
				self.assertEqual(frappe.db.count("Error Log", {"reference_name": invoice.name}), kept_away)
				with self.scheduled() as scheduled:
					engine._sweep_company(site_registry.registry(), COMPANY)
				found = [subject for _type, subject, _generation in scheduled]
				self.assertEqual(invoice.name in found, not kept_away)

	def test_a_refusal_is_a_message_to_the_person_and_no_error(self):
		proposal = self.proposal(self.submitted())
		before = frappe.db.count("Error Log")
		refused = delivery_site.Refused("Nothing was sent: <b>no</b>")
		with mock.patch.object(delivery_site, "_unchanged", side_effect=refused):
			said = self.act(decisions.confirm, proposal)
		self.assertIn("Nothing was sent: &lt;b&gt;no", said)
		self.assertEqual(frappe.db.count("Error Log"), before)

	def test_an_invoice_is_a_case_only_where_a_rule_wants_it(self):
		invoice = self.submitted()
		set_mode(self.invoices, "Automatic")
		for mode, expected in (("Off", False), ("Shadow", True)):
			with self.subTest(mode=mode):
				frappe.db.set_value(RULE, self.invoices, "mode", mode)
				with self.scheduled() as scheduled:
					engine.on_document_event(invoice, "on_submit")
					engine._sweep_company(site_registry.registry(), COMPANY)
				self.assertEqual(invoice.name in [subject for _t, subject, _g in scheduled], expected)
				decision = self.evaluated(invoice)
				self.assertEqual(decision is not None, expected)


class WaitingTest(SalesInvoiceCase):
	"""What the second look of the sweep takes up by itself, and what it leaves alone."""

	def looked_at(self) -> list[str]:
		return [row.subject for row in engine._open_decisions(site_registry.registry(), COMPANY, 100)]

	def look(self, session) -> None:
		with self.mail_server(session):
			engine._recheck_company(site_registry.registry(), COMPANY, 100)

	def test_a_case_waits_for_the_first_day_and_is_sent_on_it_by_itself(self):
		invoice = self.submitted()
		self.replace_rule(self.invoices, "sales_invoice", not_before=add_days(nowdate(), 90))
		session = Session()
		first = self.evaluated(invoice, session)
		self.assertEqual((first.outcome, first.executed, session.sent), ("Proposal", 0, []))
		self.assertNotIn(invoice.name, self.looked_at())
		later = add_to_date(now_datetime(), days=90)
		frappe.db.set_value(DECISION, first.name, "creation", add_to_date(later, days=-90))
		with (
			mock.patch.object(engine, "now_datetime", return_value=later),
			mock.patch.object(
				engine, "getdate", side_effect=lambda value=None: frappe.utils.getdate(value or later)
			),
			mock.patch("frappe.utils.now_datetime", return_value=later),
		):
			self.assertIn(invoice.name, self.looked_at())
			self.look(session)
		self.assertEqual(len(session.sent), 1)

	def test_a_mail_server_that_is_down_is_tried_again_a_few_times_and_not_by_the_second_look(self):
		invoice = self.submitted()
		down = {"side_effect": ConnectionRefusedError()}
		for attempt in range(1, provider_retry.ATTEMPTS + 1):
			decision = self.evaluated(invoice, generation=attempt, **down)
			code = "execution_waiting" if attempt < provider_retry.ATTEMPTS else "execution_exhausted"
			self.assertIn(code, decision.reasons)
			self.assertNotIn(invoice.name, self.looked_at())
		self.assertEqual(self.marks(), [])
		with self.scheduled() as scheduled:
			engine._retry_provider(COMPANY, now=add_to_date(now_datetime(), days=1))
		self.assertEqual(scheduled, [])

	def test_the_retry_is_scheduled_once_it_is_due_and_sends(self):
		invoice = self.submitted()
		self.evaluated(invoice, side_effect=TimeoutError())
		for minutes, expected in ((5, []), (16, [(sales.DOCTYPE, invoice.name, 2)])):
			with self.subTest(minutes=minutes), self.scheduled() as scheduled:
				engine._retry_provider(COMPANY, now=add_to_date(now_datetime(), minutes=minutes))
				self.assertEqual(scheduled, expected)
		session = Session()
		self.assertEqual((self.evaluated(invoice, session, 2).executed, len(session.sent)), (1, 1))

	def test_the_second_look_begins_nothing_after_its_time_and_keeps_each_case(self):
		for _time in range(3):
			self.evaluated(self.submitted(pdf=False))
		self.assertGreaterEqual(len(self.looked_at()), 3)
		clock = iter((0.0, 0.0, 99.0))
		kept = mock.Mock()
		with mock.patch.object(engine, "CLOCK", lambda: next(clock)):
			looked, _changed = engine._recheck_company(
				site_registry.registry(), COMPANY, until=90.0, keep=kept
			)
		self.assertEqual((looked, kept.call_count), (2, 2))


class ReceiptCasesTest(RuleSetCase):
	def place(self, folder: str, content: bytes) -> str:
		with as_user(user("accounts_user")), self.scheduled():
			return make_file("receipt.pdf", folder, content)

	def evaluated(self, name: str, content: bytes, session=None, added="2030-01-01T00:00:00Z", generation=1):
		answer = Response(200, frappe.as_json(self.in_archive(content, added)).encode())
		with mock.patch("requests.get", return_value=answer), self.mail_server(session or Session()):
			decision = engine.evaluate(FILE, name, generation)
		return frappe.get_doc(DECISION, decision) if decision else None

	def content(self) -> bytes:
		return files.pdf([f"Receipt {frappe.generate_hash(length=8)}"])

	def test_an_old_receipt_is_final_so_that_it_keeps_no_other_waiting_and_a_person_may_still_admit_it(self):
		content = self.content()
		name = self.place(f"{outgoing.FOLDER}/{COMPANY}", content)
		decision = self.evaluated(name, content, added="2019-01-01T00:00:00Z")
		self.assertEqual((decision.outcome, decision.executed), ("Proposal", 0))
		registry = site_registry.registry()
		self.assertNotIn(name, [row.subject for row in engine._open_decisions(registry, COMPANY, 100)])
		with as_user(user("manager")):
			found = engine.health(COMPANY)
		self.assertGreaterEqual(found["final_by_check"], 1)
		self.replace_rule(
			self.receipts, "delivery_date", archive_taken_in=[hashlib.sha256(content).hexdigest()]
		)
		with as_user(user("reviewer")), self.scheduled() as scheduled:
			engine.reevaluate(FILE, name)
		self.assertEqual(scheduled, [(FILE, name, 2)])
		session = Session()
		again = self.evaluated(name, content, session, "2019-01-01T00:00:00Z", 2)
		self.assertEqual((again.executed, len(session.sent)), (1, 1), again.reasons)

	def test_a_file_to_send_that_a_person_moves_stays_one_to_send(self):
		content = self.content()
		sent = self.place(f"{outgoing.FOLDER}/{COMPANY}", content)
		self.evaluated(sent, content, added="2019-01-01T00:00:00Z")
		incoming = f"{intake.INTAKE}/{COMPANY}"
		for folder in ("Home/Attachments", incoming):
			with self.subTest(folder=folder):
				frappe.db.set_value(FILE, sent, "folder", folder)
				document = frappe.get_doc(FILE, sent)
				found = engine._applying(site_registry.registry(), document, ("after_insert",), check=None)
				self.assertEqual([trigger.name for trigger in found], [outgoing.TRIGGER])
				self.assertEqual(delivery_site.company_of(document), COMPANY)
				booked = frappe.get_doc(FILE, self.place(incoming, content))
				self.assertIsNone(intake_site.copy_of(booked))
				frappe.delete_doc(FILE, booked.name, ignore_permissions=True, force=True)

	def test_a_file_that_could_not_be_read_at_first_stays_one_to_send(self):
		"""Once with the facts that say so, and once with a decision that holds none, as when a provider failed."""
		for broken in ("_content", "provide_file"):
			with self.subTest(broken=broken):
				content = self.content()
				sent = self.place(f"{outgoing.FOLDER}/{COMPANY}", content)
				if broken == "_content":
					with mock.patch.object(delivery_site, "_content", side_effect=OSError("not there yet")):
						first = self.evaluated(sent, content)
				else:
					with mock.patch.object(engine, "_released_rules", return_value=[]):
						first = self.evaluated(sent, content)
					frappe.db.set_value(DECISION, first.name, "facts", "{}", update_modified=False)
				self.assertEqual(first.executed, 0)
				booked = frappe.get_doc(FILE, self.place(f"{intake.INTAKE}/{COMPANY}", content))
				self.assertIsNone(intake_site.copy_of(booked))
				document = frappe.get_doc(FILE, sent)
				found = engine._applying(site_registry.registry(), document, ("after_insert",), check=None)
				self.assertEqual([trigger.name for trigger in found], [outgoing.TRIGGER])
				session = Session()
				again = self.evaluated(sent, content, session, generation=2)
				self.assertEqual((again.executed, len(session.sent)), (1, 1), again.reasons)

	def test_what_was_final_for_one_version_of_the_rule_reaches_the_next_by_itself(self):
		content = self.content()
		name = self.place(f"{outgoing.FOLDER}/{COMPANY}", content)
		old = self.next_version(self.receipts, archive_since="2031-01-01T00:00:00Z")
		set_mode(old, "Automatic")
		first = self.evaluated(name, content)
		self.assertEqual((first.rule, first.executed), (old, 0))
		registry = site_registry.registry()
		with self.scheduled() as scheduled:
			engine._reopen_final(registry, COMPANY)
		self.assertEqual(scheduled, [])
		with as_user(user("manager")):
			rules.change_state(old, "suspend", "for a while")
		with self.scheduled() as scheduled:
			engine._reopen_final(registry, COMPANY)
		self.assertEqual(scheduled, [])
		new = self.next_version(old, archive_since="2020-01-01T00:00:00Z")
		set_mode(new, "Automatic")
		self.assertNotIn(name, [row.subject for row in engine._open_decisions(registry, COMPANY, 100)])
		reopened = (first.name, new)
		key = engine.REOPENED_KEY.format(decision=first.name, version=new)
		self.addCleanup(frappe.cache.delete_value, key)
		# Spec 040: the case is scheduled with what it reopens, and passed over for this version only once its job has
		# ended without a decision (review of ist.7): until then, and where the job never ran, it is scheduled again.
		for _pass in range(2):
			with self.scheduled() as scheduled:
				engine._reopen_final(registry, COMPANY)
			self.assertEqual(scheduled, [(FILE, name, 2, {"reopened": reopened})])
		self.assertFalse(engine._reopened(*reopened))
		with (
			mock.patch.object(engine, "_evaluate", return_value=None),
			mock.patch.object(frappe.db, "after_commit") as after,
		):
			engine.evaluate(FILE, name, 2, reopened=reopened)
		(mark,) = [call.args[0] for call in after.add.call_args_list]
		mark()
		with self.scheduled() as scheduled:
			engine._reopen_final(registry, COMPANY)
		self.assertEqual(scheduled, [])
		session = Session()
		self.assertEqual(
			(self.evaluated(name, content, session, generation=2).executed, len(session.sent)), (1, 1)
		)
		with self.scheduled() as scheduled:
			engine._reopen_final(registry, COMPANY)
		self.assertEqual(scheduled, [])

	def test_a_file_to_book_that_a_person_moves_is_neither_sent_nor_booked_a_second_time(self):
		content = self.content()
		incoming = f"{intake.INTAKE}/{COMPANY}"
		booked = self.place(incoming, content)
		with mock.patch.object(engine, "_released_rules", return_value=[]):
			self.assertIsNotNone(self.evaluated(booked, content))
		frappe.db.set_value(FILE, booked, "folder", f"{outgoing.FOLDER}/{COMPANY}")
		document = frappe.get_doc(FILE, booked)
		found = engine._applying(site_registry.registry(), document, ("after_insert",), check=None)
		self.assertEqual(found, ())
		again = frappe.get_doc(FILE, self.place(incoming, content))
		self.assertEqual(intake_site.copy_of(again), booked)

	def test_a_file_in_a_folder_of_no_company_says_so_and_is_not_sent_for_another(self):
		folder = self.folder(f"{outgoing.FOLDER}/Example Unknown GmbH")
		content = self.content()
		name = self.place(folder, content)
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), outgoing.CLARIFY)
		said = frappe.get_all("Comment", {"reference_doctype": FILE, "reference_name": name}, pluck="content")
		self.assertTrue(any("not named after a company" in text for text in said), said)
		self.assertIsNone(self.evaluated(name, content))

	def test_a_file_of_a_company_that_evaluates_nothing_says_so(self):
		self.settings(COMPANY, evaluation_enabled=0)
		name = self.place(f"{outgoing.FOLDER}/{COMPANY}", self.content())
		said = frappe.get_all("Comment", {"reference_doctype": FILE, "reference_name": name}, pluck="content")
		self.assertTrue(any("evaluation_disabled" in text for text in said), said)
