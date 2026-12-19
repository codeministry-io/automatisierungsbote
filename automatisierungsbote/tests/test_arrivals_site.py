"""Which files of a sender arrived and as which half, as the sender asks for them by hash: a file of its own counts as
what the bot first decided it was (to book: intake, to send: outgoing), else by its folder, wherever it lies now; it
still counts once it was filed away, attached to a document, replaced by a copy, given back by an undo or a discard, or
deleted; another user's file never counts, and the answer names nothing but the halves. Every file starts in folders of
its own, outside the intake and the outgoing folder, so that no trigger of a pack takes it; a file that is to lie in the
outgoing folder is moved there without the hooks of a save."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import arrivals, guard
from automatisierungsbote.packs.delivery import delivery_site, outgoing
from automatisierungsbote.packs.documents import actions_site, intake, intake_site
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import user

setUpModule, tearDownModule = helpers.site_guard()

FILE = "File"
IN, OUT = "Home/Arrivals In", "Home/Arrivals Out"
INTAKE, OUTGOING = arrivals.INTAKE, arrivals.OUTGOING


def folder(path: str) -> None:
	parent, name = path.rsplit("/", 1)
	if not frappe.db.exists(FILE, path):
		frappe.get_doc({"doctype": FILE, "file_name": name, "is_folder": 1, "folder": parent}).insert(
			ignore_permissions=True
		)


def make_file(owner: str, where: str, content: bytes, **values) -> frappe.Document:
	"""A private File the user `owner` created, as an upload of theirs would."""
	frappe.set_user(owner)
	try:
		return frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": f"{frappe.generate_hash(length=8)}.txt",
				"content": content,
				"is_private": 1,
				"folder": where,
				**values,
			}
		).insert(ignore_permissions=True)
	finally:
		frappe.set_user("Administrator")


def todo() -> str:
	return (
		frappe.get_doc({"doctype": "ToDo", "description": "arrivals test"})
		.insert(ignore_permissions=True)
		.name
	)


def a_rule(trigger: str) -> tuple[str, str]:
	"""A rule version of the trigger, as its key and the name of its document."""
	key = f"arrivals.rule-{frappe.generate_hash(length=8)}"
	name = f"{key}-v1"
	with guard.writing():
		frappe.get_doc(
			{"doctype": "Automation Rule", "name": name, "rule_key": key, "rule_trigger": trigger}
		).db_insert()
	return key, name


def decide(
	file: str, generation: int, facts: dict, trigger: str | None = None, candidates: tuple[str, ...] = ()
) -> None:
	"""A decision of the bot about the file, stored as the engine stores it (without its hooks: only its facts and the
	rules it names count); `trigger` gives it the one rule it rests on, of that trigger, and `candidates` the rules it
	names without resting on one, as a decision of several possible rules does, one of each trigger given."""
	rule = a_rule(trigger)[1] if trigger else None
	named = [{"key": a_rule(each)[0], "version": 1, "hash": "0" * 64} for each in candidates]
	with guard.writing():
		frappe.get_doc(
			{
				"doctype": delivery_site.DECISION,
				"subject_type": FILE,
				"subject": file,
				"generation": generation,
				"facts": json.dumps(facts),
				"rule": rule,
				"canonical_json": json.dumps({"rules": named}),
			}
		).db_insert()


BOOKED = {"bundle_files": "[]"}
SENT = {"delivery_file": "receipt.pdf"}


def copy_on_document(original: frappe.Document) -> frappe.Document:
	"""What the documents pack does to an original it attaches to an invoice (`actions_site._copy_to`): a File of the
	pack's user on the document, the same stored file, and the original deleted."""
	copy = frappe.get_doc(
		{
			"doctype": FILE,
			"file_name": original.file_name,
			"file_url": original.file_url,
			"is_private": original.is_private,
			"attached_to_doctype": "ToDo",
			"attached_to_name": todo(),
		}
	).insert(ignore_permissions=True)
	frappe.delete_doc(FILE, original.name, ignore_permissions=True, force=True)
	return copy


class ArrivalsTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		folder(IN)
		folder(OUT)
		cls.sender, cls.other = user("plain"), user("reviewer")

	def tearDown(self):
		frappe.set_user("Administrator")

	def ask(self, digests, as_user=None):
		frappe.set_user(as_user or self.sender)
		try:
			return arrivals.arrived(digests)
		finally:
			frappe.set_user("Administrator")

	def content(self) -> bytes:
		return f"invented document {frappe.generate_hash(length=12)}".encode()

	def outgoing_file(self, content: bytes, below: str = "") -> frappe.Document:
		"""A file of the sender that lies in the outgoing folder (or below it), as the send workflow puts it there."""
		document = make_file(self.sender, OUT, content)
		frappe.db.set_value(FILE, document.name, "folder", outgoing.FOLDER + below, update_modified=False)
		return document

	def test_an_undecided_file_counts_by_its_folder_and_one_sent_to_both_halves_names_both(self):
		content = self.content()
		inbound = make_file(self.sender, IN, content)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})
		self.outgoing_file(content)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE, OUTGOING]})

	def test_below_the_outgoing_folder_is_outgoing_and_a_look_alike_name_is_not(self):
		below, alike = self.outgoing_file(self.content(), "/To Clarify"), self.outgoing_file(self.content())
		frappe.db.set_value(FILE, alike.name, "folder", outgoing.FOLDER + " 2", update_modified=False)
		self.assertEqual(
			self.ask([below.content_hash, alike.content_hash]),
			{below.content_hash: [OUTGOING], alike.content_hash: [INTAKE]},
		)

	def test_a_file_to_book_that_the_bot_files_away_stays_an_intake_arrival(self):
		inbound = make_file(self.sender, IN, self.content())
		decide(inbound.name, 1, BOOKED)
		actions_site.file_away({"files": [{"file": inbound.name}], "document_type": "delivery_note"})
		self.assertEqual(frappe.db.get_value(FILE, inbound.name, "folder"), actions_site.FILED)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})

	def test_a_file_to_send_stays_outgoing_wherever_a_person_moves_it(self):
		sent = self.outgoing_file(self.content())
		decide(sent.name, 1, SENT)
		frappe.db.set_value(FILE, sent.name, "folder", actions_site.FILED, update_modified=False)
		self.assertEqual(self.ask([sent.content_hash]), {sent.content_hash: [OUTGOING]})

	def test_the_first_decision_with_facts_counts_and_one_without_facts_is_passed_over(self):
		inbound = make_file(self.sender, IN, self.content())
		decide(inbound.name, 1, {"provider_failed": True})
		decide(inbound.name, 2, SENT)
		decide(inbound.name, 3, BOOKED)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [OUTGOING]})

	def test_a_file_to_send_decided_without_facts_stays_outgoing_when_a_person_moves_it_to_the_intake(self):
		# Spec 040: its first evaluation recorded no facts (a provider that failed), and a person moved it before the
		# second look; the trigger of the rule it was decided under still says it came to be sent.
		sent = self.outgoing_file(self.content())
		decide(sent.name, 1, {}, trigger=outgoing.TRIGGER)
		frappe.db.set_value(FILE, sent.name, "folder", intake.INTAKE, update_modified=False)
		moved = frappe.get_doc(FILE, sent.name)
		self.assertEqual(self.ask([sent.content_hash]), {sent.content_hash: [OUTGOING]})
		self.assertIn(sent.name, delivery_site.first_companies([sent.name]))
		self.assertFalse(intake_site.applies(moved))
		self.assertTrue(delivery_site.applies(moved))

	def test_a_file_to_book_decided_without_facts_stays_intake_when_a_person_moves_it_to_the_outgoing_folder(
		self,
	):
		inbound = make_file(self.sender, IN, self.content())
		decide(inbound.name, 1, {}, trigger=intake.TRIGGER)
		frappe.db.set_value(FILE, inbound.name, "folder", outgoing.FOLDER, update_modified=False)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})
		self.assertEqual(delivery_site.first_companies([inbound.name]), {inbound.name: None})
		self.assertFalse(delivery_site.applies(frappe.get_doc(FILE, inbound.name)))

	def test_a_decision_of_several_possible_rules_says_it_by_their_trigger_where_they_share_one(self):
		# Review of ist.7: a decision that rests on no one rule, such as one of the five starter rules of the intake
		# whose facts are unknown after a provider failed, has no rule of its own; the rules it names still say it.
		inbound = make_file(self.sender, IN, self.content())
		decide(inbound.name, 1, {}, candidates=(intake.TRIGGER, intake.TRIGGER))
		frappe.db.set_value(FILE, inbound.name, "folder", outgoing.FOLDER, update_modified=False)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})
		self.assertEqual(delivery_site.first_companies([inbound.name]), {inbound.name: None})
		sent = self.outgoing_file(self.content())
		decide(sent.name, 1, {}, candidates=(outgoing.TRIGGER,))
		frappe.db.set_value(FILE, sent.name, "folder", intake.INTAKE, update_modified=False)
		self.assertEqual(self.ask([sent.content_hash]), {sent.content_hash: [OUTGOING]})

	def test_a_decision_whose_rules_name_two_triggers_or_none_says_nothing(self):
		for candidates in ((intake.TRIGGER, outgoing.TRIGGER), ()):
			with self.subTest(candidates=candidates):
				inbound = make_file(self.sender, IN, self.content())
				decide(inbound.name, 1, {}, candidates=candidates)
				frappe.db.set_value(FILE, inbound.name, "folder", outgoing.FOLDER, update_modified=False)
				self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [OUTGOING]})
				self.assertEqual(delivery_site.first_halves([inbound.name]), {})

	def test_facts_say_it_before_the_trigger_and_a_rule_of_another_trigger_says_nothing(self):
		inbound = make_file(self.sender, IN, self.content())
		decide(inbound.name, 1, {}, trigger="invoice.saved")
		decide(inbound.name, 2, SENT, trigger=intake.TRIGGER)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [OUTGOING]})
		other = make_file(self.sender, IN, self.content())
		decide(other.name, 1, {}, trigger="invoice.saved")
		self.assertEqual(self.ask([other.content_hash]), {other.content_hash: [INTAKE]})
		self.assertEqual(delivery_site.first_companies([other.name]), {})

	def test_a_file_attached_to_a_document_since_still_counts(self):
		inbound = make_file(self.sender, IN, self.content())
		frappe.db.set_value(FILE, inbound.name, {"attached_to_doctype": "ToDo", "attached_to_name": todo()})
		self.assertEqual(self.ask(inbound.content_hash), {inbound.content_hash: [INTAKE]})

	def test_a_file_replaced_by_a_copy_on_a_document_still_counts_as_what_it_arrived_as(self):
		sent = self.outgoing_file(self.content())
		decide(sent.name, 1, SENT)
		copy_on_document(sent)
		self.assertFalse(frappe.db.exists(FILE, sent.name))
		self.assertEqual(self.ask([sent.content_hash]), {sent.content_hash: [OUTGOING]})

	def test_an_undo_of_the_attachment_keeps_the_arrival(self):
		"""`undo_attachment` makes the file again in its first folder as a File of whoever undoes, and deletes the copy:
		the sender's own File is gone for good, and its arrival stays."""
		inbound = make_file(self.sender, IN, self.content())
		decide(inbound.name, 1, BOOKED)
		original = frappe.get_doc(FILE, inbound.name)
		copy = copy_on_document(original)
		made = [{"new": copy.name, "file_name": original.file_name, "folder": IN, "is_private": 1}]
		actions_site.undo_attachment({"files": json.dumps(made)}, "wrong invoice")
		self.assertFalse(frappe.db.exists(FILE, copy.name))
		self.assertFalse(frappe.db.exists(FILE, {"owner": self.sender, "content_hash": inbound.content_hash}))
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})

	def test_a_discard_that_gives_back_the_copy_keeps_the_arrival(self):
		"""`discard` takes the copies off the draft, which leaves them loose and the sender's original deleted."""
		inbound = make_file(self.sender, IN, self.content())
		decide(inbound.name, 1, BOOKED)
		copy = copy_on_document(inbound)
		frappe.db.set_value(FILE, copy.name, {"attached_to_doctype": None, "attached_to_name": None})
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})

	def test_a_file_a_person_deleted_still_counts_as_arrived(self):
		inbound = make_file(self.sender, IN, self.content())
		frappe.delete_doc(FILE, inbound.name, ignore_permissions=True, force=True)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})

	def test_the_file_of_another_user_reads_as_an_unknown_hash(self):
		theirs = make_file(self.other, IN, self.content())
		unknown = "0" * 32
		self.assertEqual(self.ask([theirs.content_hash, unknown]), {theirs.content_hash: [], unknown: []})
		self.assertEqual(self.ask([theirs.content_hash], as_user=self.other), {theirs.content_hash: [INTAKE]})

	def test_a_deleted_file_of_another_user_does_not_count_for_the_sender(self):
		theirs = make_file(self.other, IN, self.content())
		copy_on_document(theirs)
		self.assertEqual(self.ask([theirs.content_hash]), {theirs.content_hash: []})

	def test_a_user_name_with_letters_beyond_ascii_finds_its_deleted_file(self):
		inbound = make_file(self.sender, IN, self.content())
		named = "jürgen.müller@example.com"
		frappe.db.set_value(FILE, inbound.name, "owner", named, update_modified=False)
		frappe.delete_doc(FILE, inbound.name, ignore_permissions=True, force=True)
		self.assertEqual(self.ask([inbound.content_hash], as_user=named), {inbound.content_hash: [INTAKE]})
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: []})

	def test_a_hash_stored_in_upper_case_counts_and_breaks_nothing(self):
		inbound = make_file(self.sender, IN, self.content())
		frappe.db.set_value(
			FILE, inbound.name, "content_hash", inbound.content_hash.upper(), update_modified=False
		)
		self.assertEqual(self.ask([inbound.content_hash]), {inbound.content_hash: [INTAKE]})

	def test_the_answer_names_only_hashes_and_halves(self):
		inbound = make_file(self.sender, IN, self.content())
		answer = self.ask(f"{inbound.content_hash.upper()}, {inbound.content_hash}")
		self.assertEqual(answer, {inbound.content_hash: [INTAKE]})
		for told in (inbound.file_name, inbound.name, IN):
			self.assertNotIn(told, json.dumps(answer))

	def test_a_guest_learns_nothing(self):
		with self.assertRaises(frappe.PermissionError):
			self.ask(["0" * 32], as_user="Guest")

	def test_a_malformed_hash_and_too_many_hashes_are_refused(self):
		for wrong in (["not a hash"], ["0" * 31], "x" * 32, [["0" * 32]], "[not json", [32]):
			with self.subTest(wrong=wrong), self.assertRaises(frappe.ValidationError):
				self.ask(wrong)
		with self.assertRaises(frappe.FrappeTypeError):
			self.ask(42)
		with self.assertRaises(frappe.ValidationError):
			self.ask([f"{n:032x}" for n in range(arrivals.LIMIT + 1)])
		self.assertEqual(len(self.ask([f"{n:032x}" for n in range(arrivals.LIMIT)])), arrivals.LIMIT)

	def test_an_empty_request_has_an_empty_answer(self):
		self.assertEqual(self.ask([]), {})
		self.assertEqual(self.ask(""), {})

	def test_the_method_is_open_to_any_user_who_is_logged_in_and_reads_with_get(self):
		self.assertIn(arrivals.arrived, frappe.whitelisted)
		self.assertNotIn(arrivals.arrived, frappe.guest_methods)
		verbs = set(frappe.allowed_http_methods_for_whitelisted_func[arrivals.arrived])
		# Newer Frappe adds QUERY, the other safe verb, wherever GET is allowed (a tuple then, a list before); no verb
		# that changes something.
		self.assertIn("GET", verbs)
		self.assertEqual(verbs - {"GET", "QUERY"}, set())
