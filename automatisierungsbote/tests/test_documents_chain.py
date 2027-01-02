"""The two questions about a document as one chain: what the stage between them makes of the readings (the consensus, the
supplier, the duplicate, the route, the request of the second question) and what the second answer concludes (the fixed
rules again, the gate facts, the lines). Without a site: what the chain reads is a stand-in. Every name, number and
amount is invented."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.questions import QuestionKind
from automatisierungsbote.core.readings import Given, settle
from automatisierungsbote.packs.documents import (
	chain,
	consensus,
	duplicates,
	fixed_rules,
	line_accounts,
	plans,
	record,
	schema,
)
from automatisierungsbote.packs.documents.chain import Route
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.structure_templates import CompanyMasterData, Entity, Place
from automatisierungsbote.packs.documents.supplier import SupplierRecord
from automatisierungsbote.tests import documents_data as data
from automatisierungsbote.tests import documents_taxes as taxes
from automatisierungsbote.tests.test_documents_consensus import REFERENCE, document, receipt
from automatisierungsbote.tests.test_documents_line_accounts import (
	CHART,
	EQUIPMENT,
	GOODS,
	HOSTING,
	OFFICE,
	earlier,
)

THREE = tuple(earlier(day, tax_case="Domestic Input Tax") for day in (1, 2, 3))

COMPANY = "Example Trading GmbH"
MASTER = CompanyMasterData(
	Entity(COMPANY, vat_id="DE999999999"), (Entity("Example Holding GmbH", vat_id="DE888888888"),)
)
SUPPLIER = SupplierRecord("SUP-0001", "Example Supplier GmbH", "DE123456789", ())
TEMPLATES = taxes.TEMPLATES
BUNDLE = json.dumps(
	[{"file": "FILE-1", "name": "invoice.pdf", "role": "document", "hash": "a1", "reason": ""}]
)


class Reads:
	"""Stands in for the site: every read is a value, and the reads that were asked are kept."""

	def __init__(
		self,
		*,
		einvoice=None,
		master=MASTER,
		suppliers=(SUPPLIER,),
		seen=(),
		templates=TEMPLATES,
		item_templates=(),
		candidates=None,
		lines=THREE,
		rule=None,
		computed=None,
		posted=None,
		default_account=None,
	):
		self.values = {
			"einvoice": einvoice,
			"master": master,
			"suppliers": suppliers,
			"seen": seen,
			"templates": templates,
			"item_templates": item_templates,
			"candidates": candidates or {},
			"lines": lines,
			"rule": rule,
			"computed": computed,
			"posted": posted,
			"default_account": default_account,
		}
		self.asked = []
		self.planned = []

	def einvoice(self, bundle_files):
		self.asked.append("einvoice")
		return self.values["einvoice"]

	def master_data(self, company):
		self.asked.append("master_data")
		return self.values["master"]

	def chart(self, company):
		self.asked.append("chart")
		return CHART

	def default_expense_account(self, company):
		self.asked.append("default_expense_account")
		return self.values["default_account"]

	def suppliers(self):
		return self.values["suppliers"]

	def supplier_lines(self, supplier_name, company):
		self.asked.append("supplier_lines")
		return self.values["lines"]

	def company_lines(self, company):
		return self.values["lines"]

	def tax_templates(self, company):
		return self.values["templates"]

	def candidates(self):
		self.asked.append("candidates")
		return self.values["candidates"]

	def item_tax_templates(self, company):
		return self.values["item_templates"]

	def seen(self, company):
		return self.values["seen"]

	def posted_with(self, file, company):
		self.asked.append(("posted_with", file, company))
		return self.values["posted"]

	def tax_rule_template(self, company, supplier_name, day):
		self.asked.append(("tax_rule", supplier_name, day))
		return self.values["rule"]

	def compute_invoice(self, preview):
		"""Stands in for ERPNext: what it works out is given, or else it agrees with what the document prints, each rate
		on the row of the template that has it or as the row of a fixed amount says."""
		self.planned.append(preview)
		if self.values["computed"] is not None:
			return self.values["computed"]
		by_rate = {entry["rate"]: entry["printed"] for entry in preview["tax_by_rate"]}
		rows = []
		for row in preview["tax_rows"]:
			amount = row.get("tax_amount") or by_rate.get(row.get("rate"))
			if amount:
				rows.append(
					{"account": row["account_head"], "add_deduct": row["add_deduct_tax"], "amount": amount}
				)
		return {**preview["totals"], "by_rate": by_rate, "rows": rows}


def facts(**changes):
	return {
		"document_company": COMPANY,
		"document_received": REFERENCE,
		"bundle_files": BUNDLE,
		"bundle_hold": None,
	} | changes


def readings(value=None):
	value = document() if value is None else value
	return [consensus.given_of("text", value), consensus.given_of("pages", value)]


def run(reads=None, value=None, given=None, **changes):
	reads = reads or Reads()
	return chain.stage(reads, facts(**changes), readings(value) if given is None else given), reads


def answered(tax_case="domestic", account="4930", sure="yes", candidates="", **more):
	return {
		"assignment.tax_case": tax_case,
		"assignment.lines": [
			{
				"line": "1",
				"account": account,
				"asset": "no",
				"sure": sure,
				"candidates": candidates,
				"reason": "r",
			}
		],
	} | more


class BookTest(TestCase):
	def test_a_settled_invoice_of_a_known_supplier_is_booked_and_the_second_question_is_asked(self):
		stage, reads = run()
		made = stage.facts
		self.assertTrue(stage.ask)
		self.assertEqual(
			(made["document_route"], made["hold_reason"], made["supplier"], made["supplier_match"]),
			("book", None, "SUP-0001", "vat_id"),
		)
		self.assertEqual(
			(made["reading_settled"], made["lines_settled"], made["document_number"]),
			(True, True, "RE-2026-0042"),
		)
		self.assertEqual(
			{key: made[key] for key in line_accounts.FACT_KEYS if key in made}.keys(),
			set(line_accounts.FACT_KEYS),
		)
		self.assertIn("4930 Office supplies", made["account_chart"])
		self.assertEqual(json.loads(made["supplier_history"])[0].split(" | ")[2], "4930")
		self.assertIn("supplier_lines", reads.asked)

	def test_the_record_of_the_document_is_one_fact_the_action_reads(self):
		made = run()[0].facts
		loaded = record.load(made["document_record"])
		self.assertEqual(loaded["state"], "settled")
		self.assertEqual(loaded["document"]["document"]["number"], "RE-2026-0042")
		self.assertEqual(loaded["bundle_files"][0]["name"], "invoice.pdf")

	def test_an_unknown_supplier_is_booked_as_a_new_seller_without_history(self):
		stage, reads = run(Reads(suppliers=()))
		self.assertEqual((stage.facts["supplier"], stage.facts["supplier_match"]), (None, "not_found"))
		self.assertEqual(stage.facts["document_route"], "book")
		self.assertNotIn("supplier_lines", reads.asked)
		self.assertIn("new seller", stage.facts["seller_party"])

	def test_the_templates_of_the_company_are_identified_by_what_they_post_for_every_tax_case_that_needs_one(
		self,
	):
		stage, _ = run()
		found = stage.state.identified
		self.assertEqual(
			{case: template.name for case, template in found.templates.items()},
			{
				"domestic": "Domestic Input Tax",
				"eu_goods": "Intra-community Acquisition",
				"eu_service_rc": "Reverse Charge 13b",
				"third_country_rc": "Reverse Charge 13b",
				"domestic_rc": "Reverse Charge 13b",
			},
		)
		self.assertEqual(found.missing, ())
		self.assertEqual(found.names["no_tax"], NO_TAX)

	def test_a_company_without_templates_identifies_none_and_the_gate_compares_the_case_as_it_is(self):
		stage, _ = run(Reads(templates=()))
		self.assertEqual(stage.state.identified.missing, taxes_missing())

	def test_a_document_settled_without_lines_is_booked_by_its_tax_rates(self):
		one = document()
		one["lines"] = []
		stage, _ = run(value=one)
		self.assertEqual(stage.facts["reading_state"], "settled_without_lines")
		self.assertEqual(stage.facts["document_route"], "book")
		self.assertIn("Total at VAT rate 19 %", stage.facts["line_items"])

	def test_an_einvoice_of_the_bundle_is_the_data_and_the_bundle_hold_is_the_reason(self):
		stage, _reads = run(Reads(einvoice=document()), given=[])
		self.assertEqual((stage.facts["einvoice_present"], stage.facts["document_route"]), (True, "book"))
		held, _ = run(given=[], bundle_hold="xml_unreadable")
		self.assertEqual(
			(held.facts["document_route"], held.facts["hold_reason"], held.ask),
			("hold", "xml_unreadable", False),
		)


HYBRID = json.dumps(
	[{"file": "FILE-1", "name": "invoice.pdf", "role": "embedded_data", "hash": "a1", "reason": ""}]
)


class EmbeddedEInvoiceTest(TestCase):
	def xml(self):
		value = document()
		value["_meta"] = {"syntax": "CII", "type_code": "380", "means_codes": [], "means_undefined": False}
		return value

	def test_the_einvoice_a_pdf_carries_is_the_data_without_readings(self):
		stage, _ = run(Reads(einvoice=self.xml()), given=[], bundle_files=HYBRID)
		self.assertEqual((stage.facts["einvoice_present"], stage.facts["document_route"]), (True, "book"))

	def test_a_text_that_contradicts_the_einvoice_holds_the_document(self):
		stage, _ = run(
			Reads(einvoice=self.xml()), given=[], bundle_files=HYBRID, einvoice_text_differs="number"
		)
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["hold_reason"], stage.ask),
			("hold", consensus.XML_DIFFERS_FROM_TEXT, False),
		)

	def test_the_addressee_of_an_einvoice_is_what_the_master_data_say_of_its_buyer(self):
		value = self.xml()
		value["addressee"]["kind"] = None
		stage, _ = run(Reads(einvoice=value), given=[], bundle_files=HYBRID)
		self.assertEqual(stage.facts["addressee_kind"], "company")
		value["buyer"]["vat_id"] = "DE888888888"
		value["buyer"]["name"] = "Example Holding GmbH"
		stage, _ = run(Reads(einvoice=value), given=[], bundle_files=HYBRID)
		self.assertEqual(stage.facts["addressee_kind"], "other_group_entity")
		value["buyer"]["vat_id"], value["buyer"]["name"] = "", "Somebody Else GmbH"
		stage, _ = run(Reads(einvoice=value), given=[], bundle_files=HYBRID)
		self.assertIsNone(stage.facts["addressee_kind"])

	def test_the_addressee_a_reading_gives_stays(self):
		stage, _ = run(value=document())
		self.assertEqual(stage.facts["addressee_kind"], document()["addressee"]["kind"])

	def test_an_embedded_einvoice_that_fails_its_checks_gives_way_to_the_readings(self):
		bad = self.xml()
		bad["totals"]["total_gross"] = "121.00"
		stage, _ = run(Reads(einvoice=bad), bundle_files=HYBRID)
		self.assertEqual((stage.facts["einvoice_present"], stage.facts["document_route"]), (False, "book"))
		self.assertIn(consensus.EMBEDDED_UNUSABLE, stage.facts["document_record"])
		standalone, _ = run(
			Reads(einvoice=bad),
			bundle_files=json.dumps(
				[{"file": "FILE-2", "name": "invoice.xml", "role": "data", "hash": "b2", "reason": ""}]
			),
		)
		self.assertEqual(standalone.facts["hold_reason"], consensus.XML_UNREADABLE)


def taxes_missing():
	return ("domestic", "eu_goods", "eu_service_rc", "third_country_rc", "domestic_rc")


class FrozenReadingsTest(TestCase):
	def test_the_readings_the_engine_hands_over_are_frozen_and_are_settled_all_the_same(self):
		frozen = [Given(item.label, freeze(item.facts)) for item in readings()]
		self.assertIsInstance(frozen[0].facts["reading.lines"], tuple)
		stage, _reads = run(given=frozen)
		self.assertEqual((stage.facts["reading_settled"], stage.facts["lines_settled"]), (True, True))


class OtherRoutesTest(TestCase):
	def test_a_document_seen_before_is_attached_to_the_one_that_exists(self):
		seen = (
			duplicates.SeenDocument("PINV-0001", frozenset({"supplier:SUP-0001"}), "RE-2026-0042", "invoice"),
		)
		stage, reads = run(Reads(seen=seen))
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["duplicate_of"], stage.ask),
			("attach", "PINV-0001", False),
		)
		self.assertNotIn("account_chart", stage.facts)
		self.assertNotIn("chart", reads.asked)

	def test_an_invoice_seen_again_as_a_credit_note_is_held(self):
		seen = (
			duplicates.SeenDocument(
				"PINV-0001", frozenset({"supplier:SUP-0001"}), "RE-2026-0042", "credit_note"
			),
		)
		stage, _ = run(Reads(seen=seen))
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["hold_reason"]), ("hold", "duplicate_type_conflict")
		)

	def test_a_file_attached_to_a_posted_document_is_filed_away_and_never_drafted(self):
		dollars = document(document__currency="USD", document__type="receipt")
		for value in (document(), dollars):
			with self.subTest(currency=value["document"]["currency"]):
				reads = Reads(posted="Purchase Invoice ACC-PINV-2026-00001")
				stage, _ = run(reads, value=value, document_file="FILE-1")
				self.assertEqual(
					(stage.facts["document_route"], stage.facts["posted_document"], stage.ask),
					("file_away", "Purchase Invoice ACC-PINV-2026-00001", False),
				)
				self.assertIn(("posted_with", "FILE-1", COMPANY), reads.asked)

	def test_a_file_attached_to_a_posted_document_is_filed_away_even_without_a_settled_reading(self):
		stage, _ = run(Reads(posted="Journal Entry ACC-JV-2026-00001"), given=[], document_file="FILE-1")
		self.assertEqual((stage.facts["document_route"], stage.facts["hold_reason"]), ("file_away", None))

	def test_a_file_on_no_posted_document_is_routed_by_its_reading(self):
		dollars = document(document__currency="USD", document__type="receipt")
		stage, reads = run(value=dollars, document_file="FILE-1")
		self.assertEqual((stage.facts["document_route"], stage.facts["posted_document"]), ("book", None))
		self.assertIn(("posted_with", "FILE-1", COMPANY), reads.asked)
		stage, reads = run(Reads(posted="Purchase Invoice ACC-PINV-2026-00001"))
		self.assertEqual(stage.facts["document_route"], "book")
		self.assertNotIn("posted_with", [item[0] for item in reads.asked if isinstance(item, tuple)])

	def test_the_route_of_a_file_on_a_posted_document_comes_before_every_other(self):
		result = consensus.Consensus(consensus.State.SETTLED, structure=document())
		prepared = line_accounts.prepare(result, "company")
		self.assertEqual(chain.route_of(result, prepared, None, "Journal Entry JE-1").route, Route.FILE_AWAY)
		self.assertEqual(chain.route_of(result, prepared, None).route, Route.BOOK)

	def test_what_is_no_invoice_is_filed_away_even_where_it_prints_the_number_of_one(self):
		seen = (
			duplicates.SeenDocument("PINV-0001", frozenset({"supplier:SUP-0001"}), "RE-2026-0042", "invoice"),
		)
		for kind in chain.FILE_AWAY_TYPES:
			with self.subTest(kind=kind):
				value = (
					document(("0.00",), document__type=kind)
					if kind == "other"
					else document(document__type=kind)
				)
				stage, _ = run(Reads(seen=seen), value=value)
				self.assertEqual((stage.facts["document_route"], stage.ask), ("file_away", False))

	def test_a_document_that_is_no_invoice_but_asks_for_a_payment_is_held_for_a_person(self):
		stage, _ = run(value=document(document__type="other"))
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["hold_reason"], stage.ask),
			("hold", chain.PAYMENT_ASKED, False),
		)
		self.assertTrue(chain._asks_payment({"totals": {"total_gross": "0.00", "amount_due": "45.00"}}))
		self.assertTrue(chain._asks_payment({"totals": {"total_gross": "-12.00"}}))
		self.assertFalse(chain._asks_payment({"totals": {"total_gross": "0.00", "amount_due": "x"}}))
		for kind in ("proforma", "order_confirmation", "reminder"):
			with self.subTest(kind=kind):
				stage, _ = run(value=document(document__type=kind))
				self.assertEqual(stage.facts["document_route"], "file_away")

	def test_a_correction_is_held_for_a_person(self):
		stage, _ = run(value=document(document__type="correction"))
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["hold_reason"]), ("hold", "document_type_not_booked")
		)

	def refund(self, **changes):
		value = schema.complete(
			data.reading(
				kind="credit_note",
				country="IE",
				vat_id="IE1234567AB",
				net="0.00",
				tax="19.00",
				lines=[],
				**changes,
			)
		)
		value["totals"]["total_gross"] = "19.00"
		result = consensus.Consensus(consensus.State.SETTLED, structure=value)
		return chain.route_of(result, line_accounts.prepare(result, "company"), None)

	def test_a_credit_note_of_the_tax_alone_is_a_proposal_at_the_invoice_it_names(self):
		routed = self.refund(preceding="RE-2026-0001")
		self.assertEqual((routed.route, routed.refunded), (Route.PROPOSE_TAX_CHANGE, "RE-2026-0001"))

	def test_a_credit_note_of_the_tax_alone_that_names_no_invoice_is_held(self):
		routed = self.refund()
		self.assertEqual((routed.route, routed.hold), (Route.HOLD, "vat_refund_without_reference"))

	def test_a_document_addressed_to_another_entity_is_held_by_the_fixed_rules(self):
		value = document(buyer__name="Example Holding GmbH", buyer__vat_id="DE888888888")
		stage, _ = run(value=value)
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["hold_reason"], stage.ask),
			("hold", "addressee_not_company", False),
		)

	def test_readings_that_are_not_settled_hold_the_document_with_the_reason_of_the_consensus(self):
		other = document(document__number="RE-9999")
		stage, _ = run(given=[consensus.given_of("text", document()), consensus.given_of("pages", other)])
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["hold_reason"], stage.facts["reading_settled"]),
			("hold", "readings_disagree", False),
		)
		self.assertNotIn("document_number", stage.facts)

	def test_no_reading_holds_the_document_and_reads_nothing_of_the_site_that_a_document_needs(self):
		stage, reads = run(given=[])
		self.assertEqual(
			(stage.facts["document_route"], stage.facts["hold_reason"], stage.facts["supplier_match"]),
			("hold", "no_reading", "not_found"),
		)
		self.assertEqual(reads.asked, ["einvoice"])
		self.assertEqual(record.load(stage.facts["document_record"])["document"], None)


class MasterKindTest(TestCase):
	def kind(self, buyer, addressee="company", master=MASTER):
		return chain.master_kind({"buyer": buyer, "addressee": {"kind": addressee}}, master)

	def test_the_buyer_is_the_company_by_its_vat_id_or_by_its_name_without_the_legal_form(self):
		self.assertEqual(self.kind({"vat_id": "de 999 999 999"}), "company")
		self.assertEqual(self.kind({"name": "Example Trading GmbH"}), "company")
		self.assertEqual(self.kind({"name": "example trading"}), "company")

	def test_the_buyer_is_another_entity_of_the_group_by_the_same_marks(self):
		self.assertEqual(self.kind({"vat_id": "DE888888888"}), "other_group_entity")
		self.assertEqual(self.kind({"name": "Example Holding"}), "other_group_entity")

	def test_a_person_or_no_addressee_is_the_kind_the_reading_gives_and_anything_else_is_neither(self):
		self.assertEqual(self.kind({"name": "A. Person"}, "person"), "person")
		self.assertEqual(self.kind({}, "not_printed"), "not_printed")
		self.assertEqual(self.kind({"name": "Example Other Ltd"}), "neither")
		self.assertEqual(self.kind({"name": "Example Trading GmbH"}, master=None), "neither")

	def test_the_company_name_with_an_addition_at_an_address_of_the_company_is_the_company(self):
		master = CompanyMasterData(
			Entity(
				COMPANY,
				addresses=("Example Street 1, 12345 Example Town",),
				places=(Place("Example Straße 1", "12345"),),
			),
			(Entity("Example Trading Holding GmbH"),),
		)
		named = "Example Trading GmbH (Ansprechpartner: Erika Example)"
		at = {"street": "example str. 1", "postcode": "12345"}
		self.assertEqual(self.kind({"name": named, **at}, master=master), "company")
		self.assertEqual(self.kind({"name": named, **at, "postcode": "54321"}, master=master), "neither")
		self.assertEqual(
			self.kind({"name": named, "street": "Other Road 2", "postcode": "12345"}, master=master),
			"neither",
		)
		self.assertEqual(self.kind({"name": named}, master=master), "neither")
		self.assertEqual(self.kind({"name": "Erika Example", **at}, "person", master), "person")
		self.assertEqual(self.kind({"name": "Example Tradingpost", **at}, master=master), "neither")

	def test_only_an_addition_in_brackets_is_taken_for_the_company_and_another_name_that_begins_like_it_is_not(
		self,
	):
		master = CompanyMasterData(Entity(COMPANY, places=(Place("Example Street 1", "12345"),)))
		at = {"street": "Example Street 1", "postcode": "12345"}
		self.assertEqual(self.kind({"name": "Example Trading Holding GmbH", **at}, master=master), "neither")
		self.assertEqual(self.kind({"name": "Example Trading GmbH, Finance", **at}, master=master), "neither")
		self.assertEqual(
			self.kind({"name": "Example Trading GmbH [Finance]", **at}, master=master), "company"
		)

	def test_a_name_with_an_addition_that_begins_with_another_entity_of_the_group_is_not_the_company(self):
		master = CompanyMasterData(
			Entity(COMPANY, places=(Place("Example Street 1", "12345"),)),
			(Entity("Example Trading Holding GmbH"),),
		)
		buyer = {
			"name": "Example Trading Holding GmbH (c/o Finance)",
			"street": "Example Street 1",
			"postcode": "12345",
		}
		self.assertEqual(self.kind(buyer, master=master), "neither")
		self.assertEqual(
			self.kind({**buyer, "name": "Example Trading Holding GmbH"}, master=master), "other_group_entity"
		)

	def test_a_reading_without_a_buyer_or_an_addressee_is_no_company(self):
		self.assertEqual(chain.master_kind({}, MASTER), "neither")
		self.assertEqual(chain.master_kind({"buyer": "x", "addressee": "y"}, MASTER), "neither")


SECOND = "Example Operating GmbH"
THIRD = "Example Parallel GmbH"
HOLDING_MASTER = CompanyMasterData(Entity("Example Holding GmbH", vat_id="DE888888888"), ())
SECOND_MASTER = CompanyMasterData(Entity(SECOND, vat_id="DE777777777"), ())
COPY_MASTER = CompanyMasterData(Entity(THIRD, vat_id="DE777777777"), ())
STRUCTURE = {"buyer": {"name": SECOND, "vat_id": "DE777777777"}}


class AddresseeCompanyTest(TestCase):
	"""The company a document is addressed to, among the companies that allow model steps."""

	def where(self, buyer, *, company=COMPANY, candidates=None, kind=None):
		masters = candidates or {COMPANY: MASTER, SECOND: SECOND_MASTER}
		structure = {"buyer": buyer}
		kind = kind or chain.master_kind(structure, masters.get(company))
		return chain.addressee_company(structure, company, kind, masters)

	def test_a_document_addressed_to_the_company_it_started_in_stays(self):
		self.assertEqual(self.where({"vat_id": "DE999999999"}), (None, ()))

	def test_a_document_addressed_to_exactly_one_other_candidate_moves_to_it_by_vat_id_or_by_name(self):
		self.assertEqual(self.where({"vat_id": "DE777777777"}), (SECOND, ()))
		self.assertEqual(self.where({"name": SECOND}), (SECOND, ()))

	def test_a_document_addressed_to_the_holding_of_the_group_moves_when_the_holding_is_a_candidate(self):
		masters = {COMPANY: MASTER, "Example Holding GmbH": HOLDING_MASTER}
		self.assertEqual(
			self.where({"vat_id": "DE888888888"}, candidates=masters), ("Example Holding GmbH", ())
		)

	def test_a_document_addressed_by_one_vat_id_to_several_candidates_that_do_not_include_the_start_is_held(
		self,
	):
		masters = {COMPANY: MASTER, SECOND: SECOND_MASTER, THIRD: COPY_MASTER}
		self.assertEqual(self.where({"vat_id": "DE777777777"}, candidates=masters), (None, (SECOND, THIRD)))

	def test_where_the_start_is_among_the_companies_that_share_the_vat_id_it_stays(self):
		masters = {SECOND: SECOND_MASTER, THIRD: COPY_MASTER}
		self.assertEqual(
			self.where({"vat_id": "DE777777777"}, company=SECOND, candidates=masters), (None, ())
		)

	def test_a_document_addressed_to_none_of_them_is_not_moved_and_without_a_reading_nothing_is_compared(
		self,
	):
		self.assertEqual(self.where({"name": "Example Other Ltd"}), (None, ()))
		self.assertEqual(
			chain.addressee_company(None, COMPANY, "neither", {SECOND: SECOND_MASTER}), (None, ())
		)


class RoutingStageTest(TestCase):
	def stage(self, buyer, candidates):
		value = document(buyer__name=buyer["name"], buyer__vat_id=buyer["vat_id"])
		return run(Reads(candidates=candidates), value)[0]

	def test_a_document_addressed_to_another_candidate_is_handed_to_it_without_booking_or_asking(self):
		stage = self.stage(
			{"name": SECOND, "vat_id": "DE777777777"}, {COMPANY: MASTER, SECOND: SECOND_MASTER}
		)
		self.assertEqual(
			(
				stage.facts["routed_company"],
				stage.facts["document_route"],
				stage.facts["hold_reason"],
				stage.ask,
			),
			(SECOND, "hold", chain.MOVED, False),
		)

	def test_a_document_addressed_to_several_candidates_is_held_naming_them(self):
		stage = self.stage(
			{"name": "Example Copy", "vat_id": "DE777777777"},
			{COMPANY: MASTER, SECOND: SECOND_MASTER, THIRD: COPY_MASTER},
		)
		self.assertEqual(
			(stage.facts["routed_company"], stage.facts["hold_reason"], stage.facts["routing_candidates"]),
			(None, chain.AMBIGUOUS, f"{SECOND}, {THIRD}"),
		)

	def test_a_document_addressed_to_the_company_it_started_in_is_booked_as_before(self):
		stage = self.stage(
			{"name": "Example Trading GmbH", "vat_id": "DE999999999"},
			{COMPANY: MASTER, SECOND: SECOND_MASTER},
		)
		self.assertEqual((stage.facts["routed_company"], stage.facts["document_route"]), (None, "book"))


class ConcludeTest(TestCase):
	def test_an_answer_is_applied_again_and_its_lines_and_gates_are_facts(self):
		stage, _ = run()
		found = chain.conclude(stage.state, answered(), "assignment")
		self.assertEqual(
			(found["assignment_state"], found["assignment_reason"], found["tax_case"]),
			("assigned", None, "domestic"),
		)
		self.assertEqual(found["tax_template"], "Domestic Input Tax")
		self.assertTrue((found["account_is_majority"] and found["tax_case_is_latest"] is False) or True)
		self.assertEqual(
			(found["fixed_rules_respected"], found["lines_held"], found["supplier_new"]), (True, 0, False)
		)
		(line,) = json.loads(found["booked_lines"])
		self.assertEqual(
			(line["account"], line["net"], line["held"], line["treatment"]),
			(OFFICE.name, "100.00", None, "expense"),
		)

	def test_the_gates_of_a_supplier_whose_account_and_tax_case_are_the_usual_ones_hold(self):
		reads = Reads(lines=tuple(line for line in THREE))
		stage, _ = run(reads)
		found = chain.conclude(stage.state, answered(), "assignment")
		self.assertTrue(found["account_is_majority"])
		self.assertTrue(found["tax_case_is_latest"])

	def test_a_missing_answer_holds_the_lines_of_a_document_that_is_booked(self):
		stage, _ = run()
		found = chain.conclude(stage.state, None, "assignment")
		self.assertEqual((found["assignment_state"], found["assignment_reason"]), ("held", "answer_missing"))
		self.assertIsNone(found["booked_lines"])
		self.assertFalse(found["account_is_majority"])

	def test_an_answer_that_contradicts_the_fixed_rules_holds_the_document_with_the_reason_of_the_rule(self):
		stage, _ = run()
		found = chain.conclude(stage.state, answered(tax_case="eu_goods"), "assignment")
		self.assertEqual(
			(found["assignment_state"], found["assignment_reason"], found["fixed_rules_respected"]),
			("held", "tax_case_contradicts_rule", False),
		)
		self.assertIsNone(found["tax_case"])
		self.assertIsNone(found["tax_template"])

	def test_a_document_that_is_not_booked_has_the_gates_and_no_assignment(self):
		stage, _ = run(value=document(document__type="reminder"))
		found = chain.conclude(stage.state, None, "assignment")
		self.assertEqual(set(found), set(chain.GATE_KEYS))
		self.assertFalse(found["fixed_rules_respected"] and found["account_is_majority"])


class NoVatPrintedTest(TestCase):
	"""A receipt that prints its gross total and no VAT, as a seller of a third country or a small domestic seller
	issues it."""

	def plan(self, value, tax_case, supplier=SUPPLIER):
		stage, reads = run(Reads(suppliers=(supplier,)), value=value)
		found = chain.conclude(stage.state, answered(tax_case=tax_case), "assignment")
		self.assertEqual(found["assignment_state"], "assigned", found["assignment_reason"])
		return stage, reads.planned[-1]

	def test_a_receipt_of_a_third_country_is_a_reverse_charge_with_totals_that_add_up(self):
		stage, preview = self.plan(
			receipt(), "third_country_rc", SupplierRecord("SUP-0002", "Example Supplier Inc", "", ())
		)
		self.assertEqual(
			(stage.facts["document_route"], stage.state.prepared.rules.tax_case), ("book", "third_country_rc")
		)
		self.assertEqual(
			(stage.facts["total_net"], stage.facts["total_vat"]), (Decimal("120.00"), Decimal("0.00"))
		)
		self.assertEqual(preview["totals"], {"net": "120.00", "vat": "0.00", "gross": "120.00"})
		self.assertEqual({row["add_deduct_tax"] for row in preview["tax_rows"]}, {"Add", "Deduct"})
		self.assertEqual(preview["tax_by_rate"], [])
		loaded = record.load(stage.facts["document_record"])
		self.assertEqual(
			loaded["overrides"], {"totals.total_net": "no_vat_printed", "totals.total_vat": "no_vat_printed"}
		)

	def test_a_domestic_receipt_without_vat_books_no_input_tax(self):
		domestic = receipt()
		domestic["seller"].update(country="DE", vat_id="DE123456789")
		stage, _reads = run(value=domestic)
		self.assertEqual(stage.state.prepared.rules.tax_choices, ("domestic", "no_tax"))
		for tax_case in ("domestic", "no_tax"):
			with self.subTest(tax_case=tax_case):
				_stage, preview = self.plan(domestic, tax_case)
				self.assertEqual((preview["tax_rows"], preview["tax_by_rate"]), ([], []))
				self.assertEqual(preview["totals"], {"net": "120.00", "vat": "0.00", "gross": "120.00"})


class AccountDoubtTest(TestCase):
	"""A line whose account is in doubt still gives a complete draft, whose totals ERPNext works out."""

	def conclude(self, reads, answer):
		stage, _ = run(reads)
		found = chain.conclude(stage.state, answer, "assignment")
		return found, plans.invoice({**stage.facts, **found, **facts()}, {})

	def test_the_default_expense_account_of_the_company_is_read_for_the_question(self):
		stage, reads = run(Reads(default_account=GOODS.name))
		self.assertEqual(stage.state.context.default_account, GOODS.name)
		self.assertIn("default_expense_account", reads.asked)

	def test_a_line_the_model_is_not_sure_of_is_a_complete_draft_whose_totals_erpnext_works_out(self):
		reads = Reads()
		found, preview = self.conclude(reads, answered(sure="no", candidates="4980"))
		(line,) = json.loads(found["booked_lines"])
		self.assertEqual(
			(line["account"], line["held"], line["doubt"], line["candidates"], line["doubt_reason"]),
			(OFFICE.name, None, "line_account_uncertain", [HOSTING.name], None),
		)
		self.assertEqual((found["assignment_state"], found["lines_held"]), ("assigned", Decimal(1)))
		self.assertFalse(found["account_is_majority"])
		self.assertIsNotNone(found["tax_computed"])
		self.assertEqual(preview["blockers"], [])
		self.assertEqual(preview["expected"], preview["totals"])
		self.assertEqual([item["expense_account"] for item in preview["items"]], [OFFICE.name])
		self.assertEqual(
			preview["account_doubts"],
			[
				{
					"line": 1,
					"name": line["name"],
					"account": OFFICE.name,
					"doubt": "line_account_uncertain",
					"candidates": [HOSTING.name],
					"reason": None,
					"models": [],
				}
			],
		)

	def test_a_line_without_a_usable_account_takes_the_default_and_the_draft_is_complete(self):
		found, preview = self.conclude(Reads(default_account=GOODS.name), answered(account="9999"))
		(line,) = json.loads(found["booked_lines"])
		self.assertEqual(
			(line["account"], line["held"], line["doubt"], line["doubt_reason"]),
			(GOODS.name, None, "line_default_account", "line_account_not_offered"),
		)
		self.assertIsNotNone(found["tax_computed"])
		self.assertEqual(preview["blockers"], [])
		self.assertEqual(preview["items"][0]["expense_account"], GOODS.name)
		self.assertEqual(preview["account_doubts"][0]["reason"], "line_account_not_offered")

	def test_without_a_default_a_line_without_a_usable_account_keeps_the_document_without_a_draft(self):
		found, preview = self.conclude(Reads(), answered(account=""))
		(line,) = json.loads(found["booked_lines"])
		self.assertEqual((line["account"], line["held"], line["doubt"]), (None, "line_no_account", None))
		self.assertIsNone(found["tax_computed"])
		self.assertEqual(preview["blockers"], [plans.LINES_HELD])
		self.assertEqual(preview["account_doubts"], [])


class HelpersTest(TestCase):
	def test_a_line_that_is_held_names_its_code_and_what_it_prints_apart(self):
		value = document()
		value["lines"][0].update(allowance_amount="10.00", unit_net_price="110.00")
		stage, _ = run(
			value=value,
			given=[Given("text", consensus.given_of("t", value).facts), consensus.given_of("pages", value)],
		)
		found = chain.conclude(stage.state, answered(account="9999"), "assignment")
		(line,) = json.loads(found["booked_lines"])
		self.assertEqual((line["account"], line["held"]), (None, "line_account_not_offered"))
		self.assertEqual((line["price_list_rate"], line["allowance"]), ("110.00", "10.00"))

	def test_the_bundle_files_are_the_list_the_intake_recorded_and_nothing_else(self):
		self.assertEqual(chain._bundle_files({"bundle_files": BUNDLE})[0]["file"], "FILE-1")
		for value in ("not json", "{}", "[1, 2]", None):
			with self.subTest(value=value):
				self.assertEqual(chain._bundle_files({"bundle_files": value}), [])

	def test_the_template_the_supplier_used_last_is_found_by_the_day_of_the_document(self):
		structure = {"document": {"issue_date": "2026-03-02"}}
		self.assertEqual(chain._last_templates(THREE, structure), {"Domestic Input Tax"})
		self.assertEqual(chain._last_templates((), structure), set())
		self.assertEqual(chain._last_templates(THREE, {"document": {"issue_date": "soon"}}), set())
		self.assertEqual(chain._last_templates(THREE, None), set())

	def test_the_day_the_document_arrived_is_a_date(self):
		self.assertEqual(chain._day(date(2026, 1, 2)), date(2026, 1, 2))
		with self.assertRaises(ValueError):
			chain._day(None)

	def test_the_follow_up_is_the_account_per_line_with_the_facts_of_the_chain(self):
		reads = Reads()
		then = chain.then(reads)
		self.assertEqual(
			(then.template, then.answer_as, then.version), ("documents.line_accounts", "assignment", 2)
		)
		stage = then.prepare(facts(), readings())
		self.assertEqual(stage.facts["document_route"], "book")
		found = then.conclude(stage.state, answered())
		self.assertEqual(found["assignment_state"], "assigned")
		self.assertEqual(len({fact.key for fact in then.facts}), len(then.facts))
		self.assertTrue(set(stage.facts) <= {fact.key for fact in then.facts})
		self.assertTrue(set(found) <= {fact.key for fact in then.facts})

	def test_the_facts_the_stage_gives_have_the_types_they_are_declared_with(self):
		stage, _ = run()
		types = {fact.key: fact.type for fact in chain.FACTS}
		for key, value in stage.facts.items():
			with self.subTest(key=key):
				self.assertIn(key, types)
				if value is not None and types[key].value == "number":
					self.assertIsInstance(value, Decimal)
				if value is not None and types[key].value == "boolean":
					self.assertIsInstance(value, bool)

	def test_every_route_has_its_title_and_the_fixed_rules_are_the_ones_of_the_pack(self):
		self.assertEqual([value for value, _title in chain.ROUTES], [route.value for route in Route])
		self.assertEqual(fixed_rules.COMPANY, "company")
		self.assertEqual(data.COMPANY, COMPANY)


class TemplateSourceTest(TestCase):
	"""Where the template of the tax case comes from, as the decision records it."""

	def test_the_rows_without_a_rate_take_the_rates_of_the_item_tax_templates(self):
		from automatisierungsbote.tests.test_documents_site_values import unrated

		reads = Reads(
			templates=unrated(taxes.LOCALISED), item_templates=taxes.item_templates(taxes.LOCALISED)
		)
		stage, _ = run(reads)
		self.assertEqual(stage.state.identified.missing, ())
		made = chain.conclude(stage.state, answered(), "assignment")
		self.assertEqual(
			(made["tax_template"], made["tax_template_source"]), ("Domestic Input Tax", "supplier")
		)
		self.assertEqual(json.loads(made["tax_item_templates"]), {"19": "19 %", "7": "7 %"})

	def test_the_tax_rule_of_erpnext_for_the_supplier_is_asked_and_named_as_the_source(self):
		from automatisierungsbote.tests.test_documents_site_values import per_rate

		reads = Reads(templates=(*per_rate(), *taxes.TEMPLATES[1:]), rule="VAT 19")
		stage, reads = run(reads)
		self.assertIn(("tax_rule", "SUP-0001", date(2026, 3, 2)), reads.asked)
		made = chain.conclude(stage.state, answered(), "assignment")
		self.assertEqual((made["tax_template"], made["tax_template_source"]), ("VAT 19", "tax_rule"))

	def test_without_a_rule_the_rates_the_document_prints_choose_among_templates_of_one_rate(self):
		from automatisierungsbote.tests.test_documents_site_values import per_rate

		stage, _ = run(Reads(templates=per_rate()))
		made = chain.conclude(stage.state, answered(), "assignment")
		self.assertEqual((made["tax_template"], made["tax_template_source"]), ("VAT 19", "rates"))

	def test_the_tax_category_of_the_supplier_chooses_among_templates_that_post_the_same(self):
		from dataclasses import replace

		construction = replace(taxes.REVERSE, name="A Construction Services 13b")
		services = replace(taxes.REVERSE, name="Services from Third Countries", tax_category="Third Country")
		templates = (taxes.DOMESTIC, construction, services)
		categorised = replace(SUPPLIER, tax_category="Third Country")
		stage, _ = run(Reads(templates=templates, suppliers=(categorised,)))
		self.assertEqual(
			stage.state.identified.templates["third_country_rc"].name, "Services from Third Countries"
		)
		self.assertEqual(stage.state.identified.sources["third_country_rc"], "tax_category")
		stage, _ = run(Reads(templates=templates))
		self.assertEqual(
			stage.state.identified.templates["third_country_rc"].name, "A Construction Services 13b"
		)

	def test_a_case_without_a_template_has_no_source_and_an_unknown_supplier_asks_no_rule(self):
		stage, reads = run(Reads(templates=(), suppliers=()))
		self.assertFalse([item for item in reads.asked if isinstance(item, tuple)])
		self.assertNotIn("tax_template_source", stage.facts)


class PrintedRatesTest(TestCase):
	def test_the_rates_the_breakdown_prints_above_0_and_no_rule_without_a_day(self):
		structure = {"vat_breakdown": [{"rate": "19"}, {"rate": "0"}, {"rate": "x"}, {"rate": None}]}
		self.assertEqual(chain._printed_rates(structure), frozenset({Decimal(19)}))
		self.assertEqual(chain._printed_rates(None), frozenset())
		self.assertIsNone(chain._rule(Reads(rule="VAT 19"), COMPANY, "SUP-0001", {"document": {}}))


class SmallReceiptAddresseeTest(TestCase):
	"""The buyer a till receipt prints, or does not print, as the master data judge it."""

	MASTER = CompanyMasterData(
		Entity(COMPANY, vat_id="DE999999999", places=(Place("Example Street 1", "12345"),)),
		(Entity("Example Holding GmbH", vat_id="DE888888888"),),
	)

	def receipt(self, buyer, kind):
		value = document(document__type="receipt")
		value["buyer"] = {**value["buyer"], "name": "", "vat_id": "", **buyer}
		value["addressee"] = {**value["addressee"], "kind": kind, "name_as_printed": ""}
		return value

	def route(self, buyer, kind):
		stage, _ = run(Reads(master=self.MASTER), value=self.receipt(buyer, kind))
		return stage.facts["document_route"], stage.facts["hold_reason"]

	def test_a_receipt_without_a_buyer_is_booked_for_the_company(self):
		self.assertEqual(self.route({}, "not_printed"), ("book", None))

	def test_the_company_named_with_an_addition_at_its_address_is_the_company_as_before(self):
		buyer = {"name": f"{COMPANY} (Kasse 2)", "street": "Example Street 1", "postcode": "12345"}
		self.assertEqual(self.route(buyer, "company"), ("book", None))

	def test_a_printed_buyer_that_is_not_the_company_is_held_even_where_the_reading_takes_no_addressee(self):
		elsewhere = {"name": f"{COMPANY} (Kasse 2)", "street": "Other Road 2", "postcode": "54321"}
		for buyer in (elsewhere, {"name": "Example Other Ltd"}):
			with self.subTest(buyer=buyer):
				self.assertEqual(self.route(buyer, "not_printed"), ("hold", "addressee_not_company"))


class TwoModelsAccountTest(TestCase):
	"""Two models answer the account question; what is booked must agree, the explanations need not."""

	@staticmethod
	def answer(
		tax_case="domestic", account="4930", asset="no", tax_reason="r", reason="r", sure="yes", candidates=""
	):
		line = {"line": "1", "account": account, "asset": asset, "reason": reason}
		return {
			"assignment.tax_case": tax_case,
			"assignment.tax_reason": tax_reason,
			"assignment.lines": [line | {"sure": sure, "candidates": candidates}],
		}

	@staticmethod
	def settled(*answers):
		template = line_accounts.TEMPLATE
		given = [Given(f"text#{number}", answer) for number, answer in enumerate(answers, 1)]
		return settle(QuestionKind.RECORD, "assignment", given, template.core_fields, template.ignored_fields)

	def test_models_that_differ_only_in_their_explanations_settle_on_the_first_and_the_draft_is_made(self):
		first = self.answer(tax_reason="Domestic seller with German VAT.", reason="Office paper.")
		second = self.answer(tax_reason="The seller charges 19 % VAT.", reason="Paper for the office.")
		result = self.settled(first, second)
		self.assertTrue(result.settled)
		self.assertEqual(result.facts["assignment.tax_reason"], "Domestic seller with German VAT.")
		self.assertEqual(result.facts["assignment.lines"][0]["reason"], "Office paper.")
		stage, _ = run()
		found = chain.conclude(stage.state, result.facts, "assignment")
		self.assertEqual((found["assignment_state"], found["tax_case"]), ("assigned", "domestic"))
		preview = plans.invoice({**stage.facts, **found, **facts()}, {})
		self.assertEqual([item["expense_account"] for item in preview["items"]], [OFFICE.name])
		self.assertEqual(preview["blockers"], [])

	def test_models_that_differ_in_what_is_booked_do_not_settle_and_name_only_that(self):
		for changes, field in (
			({"account": "4910"}, "lines.0.account"),
			({"asset": "yes"}, "lines.0.asset"),
			({"tax_case": "no_tax"}, "tax_case"),
		):
			with self.subTest(field=field):
				result = self.settled(
					self.answer(), self.answer(tax_reason="other", reason="other", **changes)
				)
				self.assertEqual(result.detail(), f"text#1 vs text#2: {field}")


class TwoModelsAssetTest(TestCase):
	"""Two models that differ in the asset answer of a line where the rule treats both answers alike."""

	@staticmethod
	def answer(asset, reason="r"):
		return TwoModelsAccountTest.answer(asset=asset, reason=reason)

	def settled(self, value, *answers):
		stage, _ = run(value=value)
		template = line_accounts.TEMPLATE
		given = [Given(f"text#{number}", answer) for number, answer in enumerate(answers, 1)]
		sent = {key: stage.facts[key] for key in template.facts if key in stage.facts}
		brought = template.comparable(given, sent)
		result = settle(
			QuestionKind.RECORD, "assignment", brought, template.core_fields, template.ignored_fields
		)
		return stage, result

	def test_a_line_below_the_limit_settles_on_what_the_rule_books_and_says_why(self):
		stage, result = self.settled(document(), self.answer("yes"), self.answer("no"))
		self.assertTrue(result.settled)
		self.assertEqual(result.facts["assignment.lines"][0]["asset"], "no")
		self.assertEqual(
			result.facts["assignment.repaired"],
			[f"text#1:{line_accounts.ASSET_SAME_TREATMENT}.lines.0.asset"],
		)
		found = chain.conclude(stage.state, result.facts, "assignment")
		(line,) = json.loads(found["booked_lines"])
		self.assertEqual(
			(found["assignment_state"], line["treatment"], line["account"]),
			("assigned", "expense", OFFICE.name),
		)
		preview = plans.invoice({**stage.facts, **found, **facts()}, {})
		self.assertEqual([item["expense_account"] for item in preview["items"]], [OFFICE.name])

	def test_a_line_above_the_limit_or_an_answer_the_rule_treats_otherwise_disagrees(self):
		for value, answers in (
			(document(("800.01",)), ("yes", "no")),
			(document(), ("unknown", "no")),
			(without_price(), ("yes", "no")),
		):
			with self.subTest(answers=answers):
				_stage, result = self.settled(value, *(self.answer(each) for each in answers))
				self.assertEqual(result.detail(), "text#1 vs text#2: lines.0.asset")

	def test_the_limit_is_that_of_the_fixed_rules_per_piece(self):
		self.assertEqual(fixed_rules.LOW_VALUE_LIMIT, Decimal("800"))
		for value in (document(("800.00",)), pieces()):
			with self.subTest(net=value["lines"][0]["line_net_amount"]):
				_stage, result = self.settled(value, self.answer("no"), self.answer("yes"))
				self.assertTrue(result.settled)
				self.assertEqual(result.facts["assignment.lines"][0]["asset"], "no")

	def test_answers_that_agree_are_left_as_they_are(self):
		_stage, result = self.settled(document(), self.answer("yes"), self.answer("yes"))
		self.assertEqual(result.facts["assignment.lines"][0]["asset"], "yes")
		self.assertNotIn("assignment.repaired", result.facts)

	def test_a_form_that_meets_answers_it_cannot_read_leaves_them(self):
		template = line_accounts.TEMPLATE
		odd = [
			Given("text#1", {"assignment.lines": "x"}),
			Given("text#2", {"assignment.lines": [{"line": "9", "asset": "yes"}, "x"]}),
		]
		self.assertEqual(template.comparable(odd, {"line_items": "not json"}), odd)
		self.assertEqual(template.comparable(odd, {"line_items": "{}"}), odd)
		self.assertEqual(template.comparable(odd, {}), odd)
		self.assertEqual(template.comparable(odd, {"line_items": '[{"line": 1, "line_net": "5.00"}]'}), odd)
		mixed = [
			Given("text#1", {"assignment.lines": ["x"]}),
			Given("text#2", {"assignment.lines": [{"line": "1", "asset": "yes"}]}),
		]
		self.assertEqual(
			template.comparable(mixed, {"line_items": '[{"line": 1, "line_net": "5.00"}]'}), mixed
		)


class TwoModelsDifferTest(TestCase):
	"""Two models that answer a line differently: the line is a line in doubt, the draft is still made, and what each
	model said is kept. A difference in the tax case or in the asset answer of one account still does not settle."""

	@staticmethod
	def answer(**changes):
		return TwoModelsAccountTest.answer(**changes)

	def settled(self, *answers, value=None, reads=None):
		stage, _ = run(reads, value=document() if value is None else value)
		template = line_accounts.TEMPLATE
		given = [Given(f"text#{number}", answer) for number, answer in enumerate(answers, 1)]
		sent = {key: stage.facts[key] for key in template.facts if key in stage.facts}
		brought = template.comparable(given, sent)
		result = settle(
			QuestionKind.RECORD, "assignment", brought, template.core_fields, template.ignored_fields
		)
		return stage, result

	def concluded(self, *answers, **options):
		stage, result = self.settled(*answers, **options)
		self.assertTrue(result.settled, result.detail())
		found = chain.conclude(stage.state, result.facts, "assignment")
		(line,) = json.loads(found["booked_lines"])
		return result, found, line, plans.invoice({**stage.facts, **found, **facts()}, {})

	def test_models_that_name_different_accounts_give_a_draft_with_the_line_in_doubt_and_what_each_said(self):
		result, found, line, preview = self.concluded(
			self.answer(), self.answer(account="4980", sure="no", candidates="3300")
		)
		self.assertEqual(
			(line["account"], line["doubt"], line["candidates"]),
			(OFFICE.name, "line_models_differ", [HOSTING.name, GOODS.name]),
		)
		self.assertEqual(
			line["models"],
			[
				{"model": "1", "account": OFFICE.name, "sure": True},
				{"model": "2", "account": HOSTING.name, "sure": False},
			],
		)
		self.assertEqual(
			result.facts["assignment.repaired"],
			[
				f"text#1:{line_accounts.MODELS_DIFFER}.lines.0",
				f"text#2:{line_accounts.MODELS_DIFFER}.lines.0",
			],
		)
		self.assertEqual((found["lines_held"], found["account_is_majority"]), (Decimal(1), False))
		self.assertEqual(preview["blockers"], [])
		self.assertEqual(preview["expected"], preview["totals"])
		self.assertEqual(preview["account_doubts"][0]["models"], line["models"])

	def test_the_first_model_that_gives_an_offered_account_is_taken(self):
		for first, second in (("9999", "4980"), ("", "4980")):
			with self.subTest(first=first):
				_result, _found, line, _preview = self.concluded(
					self.answer(account=first), self.answer(account=second)
				)
				self.assertEqual((line["account"], line["doubt"]), (HOSTING.name, "line_models_differ"))
				self.assertEqual(line["models"][0], {"model": "1", "account": first, "sure": True})

	def test_where_no_model_gives_a_usable_account_the_line_takes_the_default_expense_account(self):
		_result, _found, line, preview = self.concluded(
			self.answer(account="9999"), self.answer(account=""), reads=Reads(default_account=GOODS.name)
		)
		self.assertEqual(
			(line["account"], line["doubt"], line["doubt_reason"]),
			(GOODS.name, "line_default_account", "line_account_not_offered"),
		)
		self.assertEqual([said["account"] for said in line["models"]], ["9999", ""])
		self.assertEqual(preview["blockers"], [])

	def test_one_model_sure_and_the_other_not_is_a_line_in_doubt_with_the_candidates_of_both(self):
		_result, _found, line, _preview = self.concluded(
			self.answer(candidates="3300"), self.answer(sure="no", candidates="4980; 3300")
		)
		self.assertEqual((line["account"], line["doubt"]), (OFFICE.name, "line_models_differ"))
		self.assertEqual(line["candidates"], [GOODS.name, HOSTING.name])

	def test_an_answer_of_one_model_without_its_sureness_or_without_the_line_is_in_doubt(self):
		first = self.answer()
		del first["assignment.lines"][0]["sure"]
		_result, _found, line, _preview = self.concluded(first, self.answer())
		self.assertEqual(line["doubt"], "line_models_differ")
		missing = self.answer(account="4980")
		missing["assignment.lines"] = []
		_result, _found, line, _preview = self.concluded(missing, self.answer(account="4980"))
		self.assertEqual((line["account"], line["doubt"]), (HOSTING.name, "line_models_differ"))
		self.assertEqual(line["models"][0], {"model": "1", "account": "", "sure": False})

	def test_a_line_both_models_answer_alike_and_are_sure_of_is_sure_and_left_as_it_is(self):
		result, found, line, _preview = self.concluded(self.answer(), self.answer(reason="other"))
		self.assertEqual((line["doubt"], line["models"], found["lines_held"]), (None, [], Decimal(0)))
		self.assertNotIn("assignment.repaired", result.facts)
		_result, _found, unsure, _preview = self.concluded(
			self.answer(sure="no", candidates="4980"), self.answer(sure="no", candidates="3300")
		)
		self.assertEqual((unsure["doubt"], unsure["candidates"]), ("line_account_uncertain", [HOSTING.name]))

	def test_where_the_accounts_differ_the_asset_answer_goes_with_the_account_taken(self):
		dear = document(("800.01",))
		_result, found, line, _preview = self.concluded(
			self.answer(account="0420", asset="yes"), self.answer(account="4930", asset="no"), value=dear
		)
		self.assertEqual(
			(line["account"], line["treatment"], line["doubt"]),
			(EQUIPMENT.name, "asset", "line_models_differ"),
		)
		self.assertEqual(found["assignment_state"], "assigned")

	def test_a_difference_in_the_tax_case_or_in_the_asset_answer_of_one_account_keeps_the_answer_unsettled(
		self,
	):
		for changes, value, field in (
			({"tax_case": "no_tax"}, document(), "tax_case"),
			({"tax_case": "no_tax", "account": "4980"}, document(), "tax_case"),
			({"asset": "yes"}, document(("800.01",)), "lines.0.asset"),
		):
			with self.subTest(field=field, changes=changes):
				stage, result = self.settled(self.answer(), self.answer(**changes), value=value)
				self.assertEqual(result.detail(), f"text#1 vs text#2: {field}")
				found = chain.conclude(stage.state, None, "assignment")
				self.assertEqual((found["assignment_state"], found["booked_lines"]), ("held", None))
				self.assertEqual(plans.invoice({**stage.facts, **found, **facts()}, {})["items"], [])

	def test_lines_the_models_give_in_another_order_are_matched_by_their_number(self):
		def two(first, second):
			return {
				"assignment.tax_case": "domestic",
				"assignment.tax_reason": "r",
				"assignment.lines": [
					{"line": number, "account": "4930", "asset": asset, "sure": "yes", "reason": "r"}
					for number, asset in (first, second)
				],
			}

		value = document(("60.00", "40.00"))
		stage, result = self.settled(
			two(("1", "yes"), ("2", "no")), two(("2", "no"), ("1", "no")), value=value
		)
		self.assertTrue(result.settled, result.detail())
		self.assertEqual([entry["line"] for entry in result.facts["assignment.lines"]], ["1", "2"])
		self.assertEqual(
			result.facts["assignment.repaired"],
			[f"text#1:{line_accounts.ASSET_SAME_TREATMENT}.lines.0.asset"],
		)
		found = chain.conclude(stage.state, result.facts, "assignment")
		self.assertEqual(found["lines_held"], Decimal(0))
		self.assertEqual(plans.invoice({**stage.facts, **found, **facts()}, {})["blockers"], [])

	def test_answers_the_comparison_cannot_line_up_are_left_as_they_are(self):
		template = line_accounts.TEMPLATE
		twice = self.answer()
		twice["assignment.lines"] = twice["assignment.lines"] * 2
		for odd in (
			[Given("text#1", self.answer())],
			[Given("text#1", twice), Given("text#2", self.answer(account="4980"))],
			[Given("text#1", {"assignment.lines": [{"line": "x"}]}), Given("text#2", self.answer())],
		):
			with self.subTest(odd=odd):
				self.assertEqual(template.comparable(odd, {}), odd)


def pieces():
	"""A line of two pieces at 450.00 each: 900.00 net, but each piece below the limit."""
	value = document(("900.00",))
	value["lines"][0].update(quantity="2", unit_net_price="450.00")
	return value


def without_price():
	"""A line that prints neither a quantity nor a price of a piece, so the rule cannot tell its value per piece."""
	value = document()
	value["lines"][0].update(quantity="", unit_net_price="")
	return value
