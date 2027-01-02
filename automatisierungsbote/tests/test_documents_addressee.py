"""The further names of a company as documents print them: which printed names are the company, which never are, and what
the readings, the routing between companies and an e-invoice make of them. Every name and number is invented."""

import json
from unittest import TestCase

from automatisierungsbote.core.questions import QuestionKind
from automatisierungsbote.core.readings import settle
from automatisierungsbote.packs.documents import addressee, chain, checks, consensus, document_facts
from automatisierungsbote.packs.documents import structure_templates as templates
from automatisierungsbote.packs.documents.structure_templates import CompanyMasterData, Entity
from automatisierungsbote.tests.test_documents_chain import Reads, run
from automatisierungsbote.tests.test_documents_consensus import document

OWNER = "Erika Beispielfrau"
COMPANY = "Example Trading GmbH"
"""The company the facts of the chain tests start in."""
WITH_TRADE = f"{OWNER} Freiberufliche Softwareentwicklerin"
VAT_ID, OTHER_VAT_ID = "DE999999999", "DE888888888"
GROUP = (Entity(f"{OWNER} GmbH", vat_id=OTHER_VAT_ID), Entity("Beispielfrau Holding GmbH"))


def master(*names, vat_id=VAT_ID, group=GROUP, company=f"{OWNER} | Freelancer"):
	return CompanyMasterData(Entity(company, vat_id=vat_id, further_names=names), group)


SOLE = master(OWNER, WITH_TRADE)


def reading(name, kind="company", vat_id="", as_printed=""):
	value = document(buyer__name=name, buyer__vat_id=vat_id)
	value["addressee"] = {**value["addressee"], "kind": kind, "name_as_printed": as_printed}
	return value


def with_lines(name=OWNER, kind="company", evidence="", **lines):
	"""A reading of a buyer with further lines of the address."""
	value = reading(name, kind)
	value["buyer"] |= lines
	value["addressee"]["evidence"] = evidence
	return value


def given(*values):
	return [consensus.given_of(label, value) for label, value in zip(("text", "pages"), values, strict=True)]


def stage_of(one, other=None, reads=None, **changes):
	other = one if other is None else other
	return run(reads or Reads(master=SOLE), given=given(one, other), **changes)[0].facts


def outcome(made):
	return made["document_route"], made["hold_reason"], made["addressee_kind"]


BOOKED = ("book", None, "company")


class DeclaredNamesTest(TestCase):
	def test_one_name_per_line_without_blank_lines(self):
		self.assertEqual(addressee.declared_names(f" {OWNER} \r\n\n{WITH_TRADE}\n"), (OWNER, WITH_TRADE))
		self.assertEqual(addressee.declared_names(None), ())

	def test_a_name_of_one_word_is_too_short(self):
		for name in ("Beispielfrau", "  ", "---"):
			self.assertTrue(addressee.too_short(name), name)
		self.assertFalse(addressee.too_short(OWNER))


class PrintedNameTest(TestCase):
	"""What passes as the declared name and what does not."""

	def test_the_declared_name_is_recognised(self):
		for printed, name in (
			("Erika Beispielfrau", OWNER),
			("ERIKA  BEISPIELFRAU", OWNER),
			("Beispielfrau, Erika", OWNER),
			("Frau Erika Beispielfrau", OWNER),
			("Ms. Erika Beispielfrau", OWNER),
			("Frau Beispielfrau, Erika", OWNER),
			(WITH_TRADE, WITH_TRADE),
			("Erika Beispielfrau\nFreiberufliche Softwareentwicklerin", WITH_TRADE),
			("Erika Beispielfrau, Freiberufliche Softwareentwicklerin", WITH_TRADE),
			("Jörg Müßig", "Joerg Muessig"),
			("Jo\u0308rg Mu\u0308ßig", "Jörg Müßig"),
			("Beispielfrau, Erika", "Beispielfrau, Erika"),
		):
			with self.subTest(printed=printed):
				self.assertTrue(addressee.printed_as(printed, name))

	def test_any_other_name_is_not(self):
		for printed in (
			"",
			None,
			"Beispielfrau",
			"Frau Beispielfrau",
			"Max Beispielfrau",
			"Beispielfrau, Max",
			"E. Beispielfrau",
			"Beispielfrau Erika",
			"Erika, Beispielfrau",
			"Erika Maria Beispielfrau",
			"Erika Beispielfrau-Muster",
			"Erika und Max Beispielfrau",
			"Erika Beispielfrau GmbH",
			"Erika Beispielfrau G.m.b.H.",
			"Erika Beispielfrau UG (haftungsbeschränkt)",
			"Erika Beispielfrau e.K.",
			"Erika Beispielfrau & Co. KG",
			"Erika Beispielfrau 株式会社",
			"Beispielfrau Holding GmbH",
			"Beispiel GmbH, Erika Beispielfrau",
			"Erika Beispielfrau, GmbH",
			"Erika Beispielfrau Consulting",
			WITH_TRADE,
		):
			with self.subTest(printed=printed):
				self.assertFalse(addressee.printed_as(printed, OWNER))

	def test_a_declared_name_of_one_word_names_nobody(self):
		self.assertFalse(addressee.printed_as("Beispielfrau", "Beispielfrau"))


class MasterKindTest(TestCase):
	def kind(self, name, vat_id="", known=SOLE, as_printed="", printed=()):
		return chain.master_kind(reading(name, "person", vat_id, as_printed), known, printed)

	def test_a_declared_name_is_the_company_also_beside_a_group_company_that_contains_it(self):
		self.assertEqual(self.kind(OWNER), "company")
		self.assertEqual(self.kind("Beispielfrau, Erika"), "company")
		self.assertEqual(self.kind(WITH_TRADE), "company")
		self.assertEqual(self.kind(OWNER, "DE 999 999 999"), "company")

	def test_without_further_names_the_answer_is_the_one_of_before(self):
		self.assertEqual(self.kind(OWNER, known=master(group=())), "person")
		self.assertEqual(self.kind(OWNER, known=master()), "other_group_entity")

	def test_another_company_of_the_group_is_not_the_company(self):
		self.assertEqual(self.kind(f"{OWNER} GmbH"), "other_group_entity")
		self.assertEqual(self.kind("Beispielfrau Holding GmbH"), "other_group_entity")
		same_name = master(OWNER, group=(Entity(OWNER),))
		self.assertEqual(self.kind(OWNER, known=same_name), "other_group_entity")

	def test_another_vat_id_or_one_that_cannot_be_compared_is_not_the_company(self):
		alone = master(OWNER, group=())
		for vat_id in (OTHER_VAT_ID, "ATU12345678", "12/345/67890"):
			with self.subTest(vat_id=vat_id):
				self.assertEqual(self.kind(OWNER, vat_id, alone), "person")
		self.assertEqual(self.kind(OWNER, VAT_ID, master(OWNER, vat_id="", group=())), "person")

	def test_every_reading_and_the_name_of_the_addressee_must_say_so(self):
		alone = master(OWNER, group=())
		longer = reading(f"{OWNER} GmbH")
		self.assertEqual(self.kind(OWNER, known=alone, printed=[reading(OWNER), longer]), "person")
		self.assertEqual(self.kind(OWNER, known=alone, as_printed=f"{OWNER} GmbH"), "person")
		self.assertEqual(self.kind(OWNER, known=alone, as_printed=f"{OWNER} | Freelancer"), "company")
		self.assertEqual(self.kind("", known=alone, as_printed=OWNER), "person")


class ReadingsTest(TestCase):
	"""What the readings say of the addressee where every one of them prints a declared name."""

	def test_readings_that_disagree_in_the_kind_are_settled_by_the_name(self):
		for one, other in (("company", "person"), ("person", "person"), ("", "person"), ("", "")):
			with self.subTest(kinds=(one, other)):
				made = stage_of(reading(OWNER, one), reading(OWNER, other))
				self.assertEqual(outcome(made), BOOKED)
				self.assertTrue(checks.addressee_is_company(made, {}).passed)

	def test_a_reading_that_saw_something_else_is_not_overruled(self):
		for kind in ("other_business", "other_group_entity", "not_printed"):
			with self.subTest(kind=kind):
				made = stage_of(reading(OWNER, kind))
				self.assertEqual(outcome(made), ("hold", "addressee_not_company", kind))
				self.assertEqual(
					stage_of(reading(OWNER), reading(OWNER, kind))["hold_reason"], "readings_disagree"
				)

	def test_a_legal_form_only_one_reading_gives_holds_the_document(self):
		"""The consensus takes a name that contains the other for the same, and keeps the first."""
		for kind in ("company", "person"):
			made = stage_of(reading(OWNER, kind), reading(f"{OWNER} GmbH", kind))
			self.assertEqual((made["document_route"], made["hold_reason"]), ("hold", "addressee_not_company"))

	def test_another_vat_id_holds_the_document(self):
		alone = Reads(master=master(OWNER, group=()))
		made = stage_of(reading(OWNER, "company", "DE777777777"), reads=alone)
		self.assertEqual(outcome(made), ("hold", "addressee_not_company", "company"))

	def test_without_further_names_the_readings_stay_as_they_are(self):
		plain = Reads(master=master(group=()))
		self.assertEqual(
			outcome(stage_of(reading(OWNER, "person"), reads=plain)),
			("hold", "addressee_not_company", "person"),
		)
		made = stage_of(reading(OWNER), reading(OWNER, "person"), reads=Reads(master=master(group=())))
		self.assertEqual(made["hold_reason"], "readings_disagree")

	def test_the_engine_compares_the_readings_with_the_names_it_was_sent(self):
		template = templates.structure(lambda name: b"")
		names = {templates.PRINTED_NAMES_FACT: "\n".join((OWNER, WITH_TRADE))}

		def settled(one, other, sent):
			brought = template.comparable(given(one, other), sent)
			return settle(QuestionKind.RECORD, "reading", brought, template.core_fields)

		pair = reading(OWNER), reading(OWNER, "person")
		self.assertTrue(settled(*pair, names).settled)
		for sent in ({}, {templates.PRINTED_NAMES_FACT: None}):
			self.assertEqual(settled(*pair, sent).detail(), "text vs pages: addressee.kind")
		other = reading("Max Beispielfrau"), reading("Max Beispielfrau", "person")
		self.assertFalse(settled(*other, names).settled)

	def test_a_reading_that_names_no_buyer_says_nothing_of_the_company(self):
		"""Both kinds of reading must say who the document is addressed to, also with two models."""
		said, silent = reading(OWNER), reading("", "")
		labels = ("text", "pages", "text#2", "pages#2")
		readings = [
			consensus.given_of(label, value)
			for label, value in zip(labels, (said, silent, said, silent), strict=True)
		]
		made = run(Reads(master=SOLE), given=readings)[0].facts
		self.assertEqual(
			(made["document_route"], made["reading_reason"], made["hold_reason"]),
			("hold", consensus.CORE_FIELD_WEAK, consensus.CORE_FIELD_WEAK),
		)
		changed = addressee.as_company(given(reading(OWNER, "person"), reading("", "person")))
		self.assertEqual([item.facts[addressee.KIND_FACT] for item in changed], ["company", "person"])
		by_addressee = addressee.as_company(given(said, reading("", "", as_printed=OWNER)))
		self.assertEqual([item.facts[addressee.KIND_FACT] for item in by_addressee], ["company", "company"])

	def test_what_the_engine_records_is_what_a_reading_said(self):
		"""The engine does not know the VAT ID of the company, so it makes no company of readings that name none."""
		template = templates.structure(lambda name: b"")
		for kind in ("person", ""):
			pair = given(*[reading(OWNER, kind, "DE777777777")] * 2)
			brought = template.comparable(pair, {templates.PRINTED_NAMES_FACT: OWNER})
			settled = settle(QuestionKind.RECORD, "reading", brought, template.core_fields)
			self.assertEqual(settled.facts.get(addressee.KIND_FACT, ""), kind)

	def test_an_e_invoice_gives_the_kind_of_its_buyer(self):
		value = reading(OWNER, "")
		files = json.dumps([{"file": "X", "name": "x.xml", "role": "data", "hash": "a", "reason": ""}])
		made = run(Reads(master=SOLE, einvoice=value), given=[], bundle_files=files)[0].facts
		self.assertEqual(outcome(made), BOOKED)
		other = reading(f"{OWNER} GmbH", "")
		made = run(Reads(master=SOLE, einvoice=other), given=[], bundle_files=files)[0].facts
		self.assertEqual(outcome(made), ("hold", "addressee_not_company", "other_group_entity"))


class NameAloneTest(TestCase):
	"""Where a further name alone makes the addressee the company, a person confirms, whatever the readings say."""

	BY_NAME = (False, "addressee_by_name_alone")

	def verdict(self, made):
		found = checks.addressee_confirmed(made, {})
		return found.passed, found.reason.code

	def test_a_reading_that_said_a_person_or_nothing_needs_a_person(self):
		for one, other in (
			("company", "person"),
			("person", "company"),
			("person", "person"),
			("", "company"),
		):
			with self.subTest(kinds=(one, other)):
				made = stage_of(reading(OWNER, one), reading(OWNER, other))
				self.assertEqual(outcome(made), BOOKED)
				self.assertTrue(checks.addressee_is_company(made, {}).passed)
				self.assertEqual(self.verdict(made), self.BY_NAME)

	def test_readings_that_all_say_the_company_by_a_further_name_need_a_person_too(self):
		"""The readings are told the further names, so what they say of the addressee is no evidence of its own."""
		for reads in (None, Reads(master=master(OWNER, group=()))):
			made = stage_of(reading(OWNER), reads=reads)
			self.assertEqual(outcome(made), BOOKED)
			self.assertEqual(self.verdict(made), self.BY_NAME)

	def test_the_name_of_the_company_itself_or_its_vat_id_needs_none(self):
		for master_data in (master(group=()), master(OWNER, group=())):
			for value in (reading(f"{OWNER} | Freelancer"), reading(OWNER, vat_id=VAT_ID)):
				made = stage_of(value, reads=Reads(master=master_data))
				self.assertEqual(outcome(made), BOOKED)
				self.assertEqual(self.verdict(made), (True, "addressee_confirmed"))

	def test_an_e_invoice_by_the_name_alone_needs_a_person_and_one_by_the_vat_id_none(self):
		files = json.dumps([{"file": "X", "name": "x.xml", "role": "data", "hash": "a", "reason": ""}])
		for vat_id, expected in (("", self.BY_NAME), (VAT_ID, (True, "addressee_confirmed"))):
			with self.subTest(vat_id=vat_id):
				value = reading(OWNER, "", vat_id)
				made = run(Reads(master=SOLE, einvoice=value), given=[], bundle_files=files)[0].facts
				self.assertEqual(outcome(made), BOOKED)
				self.assertEqual(self.verdict(made), expected)

	def test_the_readings_of_a_cross_check_say_nothing_of_the_addressee_of_the_e_invoice(self):
		# The e-invoice is the data: a page that reads otherwise is an observation and never a hold, and a page that
		# prints a further name does not put in doubt an e-invoice that names the company itself.
		person = reading(OWNER, "person")
		for buyer, pages, alone in (
			(reading(OWNER), (person, person), True),
			(reading(OWNER), (person, reading("Erika Beispielfrau GmbH", "other_business")), True),
			(reading(OWNER), (person, reading("Erlka Beispie1frau", "person")), True),
			(reading(f"{OWNER} | Freelancer"), (person, person), False),
			(reading("Beispielfrau", vat_id=VAT_ID), (person, person), False),
		):
			with self.subTest(buyer=buyer["buyer"], pages=[value["buyer"]["name"] for value in pages]):
				buyer["addressee"] = {**buyer["addressee"], "kind": ""}
				made = stage_of(
					*pages,
					reads=Reads(master=SOLE, einvoice=buyer),
					einvoice_is_data=True,
					cross_check_einvoices=True,
				)
				self.assertEqual(outcome(made), BOOKED)
				self.assertIs(made[addressee.BY_NAME_FACT], alone)

	def test_a_missing_fact_fails(self):
		self.assertEqual(self.verdict({}), self.BY_NAME)

	def test_it_only_bars_automation(self):
		only = {name: flag for name, _function, _actions, flag in checks.CHECKS}
		self.assertEqual(checks.ADDRESSEE_CONFIRMED, "documents.addressee_confirmed")
		self.assertTrue(only[checks.ADDRESSEE_CONFIRMED])


class FurtherLinesTest(TestCase):
	"""A company printed below the name of a person, which a reading puts into another line of the address."""

	SISTER = "Beispielfrau Holding GmbH"
	ALONE = Reads(master=master(OWNER, group=()))

	def test_a_company_in_another_line_of_one_reading_holds_the_document(self):
		for line in ("address_line_2", "street", "city", "evidence"):
			for kind in ("company", "person"):
				with self.subTest(line=line, kind=kind):
					made = stage_of(reading(OWNER), with_lines(kind=kind, **{line: self.SISTER}), self.ALONE)
					self.assertEqual(made["document_route"], "hold")
					self.assertIn(made["hold_reason"], ("addressee_not_company", "readings_disagree"))

	def test_an_e_invoice_with_a_company_in_the_second_line_is_held(self):
		files = json.dumps([{"file": "X", "name": "x.xml", "role": "data", "hash": "a", "reason": ""}])
		value = with_lines(kind="", address_line_2=self.SISTER)
		made = run(Reads(master=SOLE, einvoice=value), given=[], bundle_files=files)[0].facts
		self.assertEqual((made["document_route"], made["hold_reason"]), ("hold", "addressee_not_company"))

	def names_another(self, line, names=(OWNER,), others=()):
		return addressee.names_another([with_lines(address_line_2=line)], names, others)

	def test_a_legal_form_is_another_company(self):
		for line in (
			"Muster GmbH",
			"Muster G.m.b.H.",
			"c/o Muster gGmbH, 2. OG",
			"Muster UG (haftungsbeschränkt)",
			"Muster UG",
			"Erika Beispielfrau UG",
			"Muster AG",
			"Autohaus KG",
			"Muster & Co.",
			"Muster und Co. KG",
			"Muster OHG",
			"Muster GbR",
			"Muster e.K.",
			"Muster eK",
			"Verband Muster e. V.",
			"Muster eG e.G.",
			"Muster Aktiengesellschaft",
			"Muster Gesellschaft mit beschränkter Haftung",
			"Muster Ltd.",
			"Muster S.à r.l.",
			"Muster Sp. z o.o.",
			"Muster B.V.",
			"Muster SE",
		):
			with self.subTest(line=line):
				self.assertTrue(self.names_another(line))

	def test_an_ordinary_line_is_not(self):
		for line in (
			"",
			"c/o Max Muster",
			"c/o E. K. Muster",
			"c/o Frau E. V. Muster",
			"c/o Muster und Sohn",
			"2. OG links",
			"EG",
			"UG",
			"1. UG",
			"KG rechts",
			"im UG",
			"Hinterhaus, UG",
			"Hinterhaus UG",
			"Musterstraße 5 UG",
			"Gebäude A, Aufgang 3",
			"Gebäude A UG",
			"Am Zoo 1",
			"Postfach 12 34",
			"Coworking Muster, Etage 4",
			OWNER,
			f"c/o {OWNER}",
		):
			with self.subTest(line=line):
				self.assertFalse(self.names_another(line, others=(self.SISTER,)))
				made = stage_of(with_lines(address_line_2=line), reads=Reads(master=SOLE))
				self.assertEqual(outcome(made), BOOKED)

	def test_the_name_of_another_company_counts_without_its_legal_form_too(self):
		for line in (self.SISTER, "c/o Beispielfrau Holding", "BEISPIELFRAU HOLDING, 2. OG"):
			with self.subTest(line=line):
				self.assertTrue(self.names_another(line, others=(self.SISTER,)))
		self.assertTrue(self.names_another("Studio Nord", others=("Studio Nord",)))
		self.assertFalse(self.names_another("Studio Süd", others=("Studio Nord", "", "GmbH")))
		self.assertFalse(self.names_another(OWNER, others=(f"{OWNER} GmbH",)))

	def test_the_name_of_the_company_itself_is_no_other_one(self):
		own = ("Muster GmbH", "Erika Muster", "Erika Muster e.K.")
		for line in (
			"Muster GmbH",
			"c/o Muster GmbH, 2. OG",
			"Erika Muster Muster GmbH",
			"Erika Muster e.K.",
		):
			with self.subTest(line=line):
				self.assertFalse(self.names_another(line, own))
		for line in ("Anna Muster GmbH", "Muster GmbH & Co. KG", "Erika Muster GmbH"):
			with self.subTest(line=line):
				self.assertTrue(self.names_another(line, own))

	def test_another_company_of_the_site_counts_unless_it_is_a_copy_with_the_same_vat_id(self):
		for vat_id, route in ((OTHER_VAT_ID, "hold"), ("", "hold"), (VAT_ID, "book")):
			with self.subTest(vat_id=vat_id):
				own = CompanyMasterData(
					Entity("Erika | Freelancer", vat_id=VAT_ID, further_names=(OWNER,)),
					others=(Entity("Studio Nord", vat_id=vat_id),),
				)
				made = stage_of(with_lines(address_line_2="Studio Nord"), reads=Reads(master=own))
				self.assertEqual(made["document_route"], route)
				self.assertNotIn("Studio Nord", templates.company_block(own))

	def test_a_company_that_would_keep_the_document_still_sees_its_rival(self):
		"""The line that keeps a document from the company that declares the name does not settle it for the other."""
		sister = CompanyMasterData(Entity(f"{OWNER} GmbH", vat_id=OTHER_VAT_ID))
		reads = Reads(master=sister, candidates={COMPANY: sister, "Sole": SOLE})
		made = stage_of(with_lines(address_line_2=self.SISTER), reads=reads)
		self.assertEqual(made["hold_reason"], chain.AMBIGUOUS)

	def test_the_engine_does_not_settle_the_kind_over_a_legal_form(self):
		template = templates.structure(lambda name: b"")
		pair = given(reading(OWNER), with_lines(kind="person", address_line_2=self.SISTER))
		self.assertEqual(template.comparable(pair, {templates.PRINTED_NAMES_FACT: OWNER}), pair)


class RoutingTest(TestCase):
	"""A further name between the companies of a site."""

	SISTER = f"{OWNER} GmbH"

	def made(self, name, own, others, kind="company"):
		return stage_of(reading(name, kind), reads=Reads(master=own, candidates={COMPANY: own, **others}))

	def where(self, *arguments, **options):
		made = self.made(*arguments, **options)
		return made["routed_company"], made["routing_candidates"], made["document_route"]

	def test_a_document_moves_to_the_one_company_that_declares_the_name(self):
		other = CompanyMasterData(Entity(COMPANY, vat_id=OTHER_VAT_ID))
		self.assertEqual(self.where(OWNER, other, {"Sole": SOLE}, kind="person"), ("Sole", None, "hold"))

	def test_a_name_stays_with_the_company_that_declares_it(self):
		sister = CompanyMasterData(Entity(self.SISTER, vat_id=OTHER_VAT_ID))
		self.assertEqual(self.where(OWNER, SOLE, {self.SISTER: sister}), (None, None, "book"))

	def test_a_company_whose_name_contains_it_does_not_keep_a_document_another_declares(self):
		sister = CompanyMasterData(Entity(self.SISTER, vat_id=OTHER_VAT_ID))
		made = self.made(OWNER, sister, {"Sole": SOLE})
		self.assertEqual(
			(made["hold_reason"], made["routing_candidates"]), (chain.AMBIGUOUS, f"{COMPANY}, Sole")
		)
		self.assertEqual(self.where(self.SISTER, sister, {"Sole": SOLE}), (None, None, "book"))

	def test_a_name_two_companies_declare_is_ambiguous_unless_they_share_the_vat_id(self):
		second = master(OWNER, vat_id="DE777777777", group=())
		self.assertEqual(self.made(OWNER, SOLE, {"Second": second})["hold_reason"], chain.AMBIGUOUS)
		copy = master(OWNER, group=())
		self.assertEqual(self.where(OWNER, SOLE, {"Copy": copy}), (None, None, "book"))

	def test_a_start_that_is_no_candidate_or_a_candidate_without_master_data_is_no_rival(self):
		structure = reading(OWNER)
		for candidates in ({"Sole": SOLE}, {COMPANY: SOLE, "Other": None}):
			self.assertEqual(chain.addressee_company(structure, COMPANY, "company", candidates), (None, ()))


class ToldTest(TestCase):
	"""What the model is told and what the facts carry."""

	def test_the_block_names_the_further_names_and_what_they_mean(self):
		block = templates.company_block(SOLE)
		self.assertIn(f"  Further name on documents: {OWNER}\n", block)
		self.assertIn(f"  Further name on documents: {WITH_TRADE}\n", block)
		self.assertIn(templates.FURTHER_NAMES_USE, block)
		plain = templates.company_block(master())
		self.assertNotIn("Further name", plain)
		self.assertNotIn(templates.FURTHER_NAMES_USE, plain)

	def test_the_names_are_a_fact_of_the_company_that_asks(self):
		for known, value in ((SOLE, f"{OWNER}\n{WITH_TRADE}"), (master(), None), (None, None)):
			made = document_facts.facts(COMPANY, None, [], None, known)
			self.assertEqual(made[templates.PRINTED_NAMES_FACT], value)
		template = templates.structure(lambda name: b"")
		self.assertIn(templates.PRINTED_NAMES_FACT, template.company_facts)
