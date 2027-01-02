"""The consensus of the readings of a document, on invented documents: every rule and every reason."""

import copy
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.questions import QuestionKind
from automatisierungsbote.core.readings import Given, settle
from automatisierungsbote.packs.documents import consensus as c
from automatisierungsbote.packs.documents import fixed_rules, reading_checks, schema
from automatisierungsbote.packs.documents.consensus import Reason, State
from automatisierungsbote.tests import documents_data as data

REFERENCE = date(2026, 12, 1)


def document(nets=("100.00",), rate="19", **changes):
	"""An invoice over lines of the given net amounts at one rate, with totals and VAT breakdown that add up."""
	lines = [data.line(f"Item {number}", net=net, rate=rate) for number, net in enumerate(nets, 1)]
	for number, line in enumerate(lines, 1):
		line["position"] = str(number)
	total = sum(Decimal(net) for net in nets)
	tax = (total * Decimal(rate) / 100).quantize(Decimal("0.01"))
	value = data.reading(lines=lines, net=f"{total:.2f}", tax=f"{tax:.2f}", rate=rate)
	value["totals"]["total_gross"] = f"{total + tax:.2f}"
	value = schema.complete(value)
	for path, new in changes.items():
		section, name = path.split("__")
		value[section][name] = new
	return value


def settle_pair(text=None, pages=None, **options):
	one = document() if text is None else text
	other = copy.deepcopy(one) if pages is None else pages
	return c.settle_document([c.given_of("text", one), c.given_of("pages", other)], REFERENCE, **options)


def with_lines(value, *lines):
	value = copy.deepcopy(value)
	value["lines"] = [
		schema.complete({"lines": [dict(data.line("x"), **line)]})["lines"][0] for line in lines
	]
	return value


class FactsAndStructuresTest(TestCase):
	def test_a_structure_makes_facts_and_back(self):
		value = schema.complete(document())
		facts = c.facts_of(value)
		self.assertEqual(facts["reading.document.number"], "RE-2026-0042")
		self.assertNotIn("reading.document.buyer_reference", facts)
		self.assertIsInstance(facts["reading.lines"], list)
		self.assertEqual(c.structure_of(facts), value)

	def test_the_facts_of_an_answer_leave_out_what_is_not_the_structure(self):
		facts = {
			"reading.seller.name": "Example Supplier GmbH",
			"reading.repairs": Decimal(2),
			"reading.repaired": ["placeholder.seller.vat_id"],
			"other.seller.name": "Other",
			"reading.lines": [{"item_name": "x", "quantity": None}],
		}
		value = c.structure_of(facts)
		self.assertEqual(value["seller"]["name"], "Example Supplier GmbH")
		self.assertEqual(value["lines"][0]["quantity"], "")
		self.assertNotIn("repairs", value)

	def test_a_value_where_a_section_stands_gives_way_to_the_fields_below_it(self):
		facts = {"reading.seller": "x", "reading.seller.name": "N"}
		self.assertEqual(c.structure_of(facts)["seller"]["name"], "N")

	def test_the_kind_of_a_reading_comes_from_its_label(self):
		labels = ("text", "pages", "text#2", "pages#2")
		self.assertEqual([c.kind_of(label) for label in labels], ["text", "pages", "text", "pages"])


class CanonicalTest(TestCase):
	def test_every_kind_has_a_form_in_which_readings_compare(self):
		K = schema.Kind
		cases = [
			(K.AMOUNT, "1.5", "1.50"),
			(K.AMOUNT, "-12.5", "12.50"),
			(K.AMOUNT, "100", "100.00"),
			(K.AMOUNT, "abc", "?abc"),
			(K.RATE, "19.00", "19"),
			(K.RATE, "7.50", "7.5"),
			(K.QUANTITY, "100", "100"),
			(K.ID, "RE 2026/42", "RE202642"),
			(K.VAT_ID, "de 123 456 789", "DE123456789"),
			(K.IBAN, "DE31 1234 5678 0000 0000 40", "DE31123456780000000040"),
			(K.EMAIL, "mailto:Office@Example.com", "office@example.com"),
			(K.PHONE, "+49 30 123-45", "49301234" + "5"),
			(K.CURRENCY, "eur", "EUR"),
			(K.COUNTRY, "de", "DE"),
			(K.UNIT, "Stk", "C62"),
			(K.UNIT, "H87", "C62"),
			(K.UNIT, "h", "HUR"),
			(K.UNIT, "kgm", "KGM"),
			(K.ENUM, "Reduced", "standard"),
			(K.ENUM, "Reverse_Charge", "reverse_charge"),
			(K.DATE, " 2026-03-02 ", "2026-03-02"),
			(K.TEXT, "Müller & Söhne, GmbH", "mullersohnegmbh"),
			(K.TEXT, "Straße", "strasse"),
			(K.TEXT, "   ", ""),
		]
		for kind, value, expected in cases:
			with self.subTest(kind=kind, value=value):
				self.assertEqual(c.canonical_value(kind, value), expected)

	def test_a_structure_is_canonical_value_by_value(self):
		value = document()
		value["totals"]["total_net"] = "100.0"
		value["vat_breakdown"][0]["rate"] = "19.00"
		canon = c.canonical(value)
		self.assertEqual(canon["totals"]["total_net"], "100.00")
		self.assertEqual(canon["vat_breakdown"][0]["rate"], "19")
		self.assertEqual(canon["lines"][0]["unit"], "C62")

	def test_every_path_of_the_comparison_is_in_the_structure(self):
		for path in c.CORE_FIELDS:
			with self.subTest(path=path):
				self.assertTrue(path in schema.LEAVES or path in schema.PAIRING)
				self.assertTrue(is_name(path))
		for path in (*c.STRICT_FIELDS, *c.PLAIN_FIELDS, *c.REQUIRED_FIELDS):
			self.assertTrue(path in schema.LEAVES or path == "seller.id", path)
		for name in c.LINE_VIEW:
			self.assertIn(name, schema.LISTS["lines"])
		for name in c.VAT_VIEW:
			self.assertIn(name, schema.LISTS["vat_breakdown"])

	def test_the_engine_settles_what_its_text_fixes(self):
		self.assertEqual(
			set(c.ENGINE_FIELDS),
			{"document.type", "document.issue_date", "document.currency", "addressee.kind"},
		)
		self.assertTrue(set(c.ENGINE_FIELDS) <= set(c.CORE_FIELDS))

	def test_every_reason_is_named_once(self):
		self.assertEqual(len(set(c.REASONS)), len(c.REASONS))
		for code in c.REASONS:
			self.assertTrue(is_name(code), code)


class UsableReadingsTest(TestCase):
	def test_two_agreeing_readings_settle_the_document(self):
		result = settle_pair()
		self.assertEqual(result.state, State.SETTLED)
		self.assertTrue(result.settled and result.lines_settled and not result.einvoice)
		self.assertIsNone(result.reason)
		self.assertEqual(result.data_source, c.READINGS)
		self.assertEqual(result.structure["document"]["number"], "RE-2026-0042")
		self.assertEqual(len(result.structure["lines"]), 1)
		self.assertEqual([note.usable for note in result.readings], [True, True])
		self.assertEqual(result.rate_lines, ())

	def test_no_reading_settles_nothing(self):
		result = c.settle_document([], REFERENCE)
		self.assertEqual((result.state, result.reason), (State.NOT_SETTLED, Reason(c.NO_READING)))

	def test_a_reading_that_fails_its_checks_is_not_usable(self):
		wrong = document()
		wrong["totals"]["total_gross"] = "121.00"
		result = settle_pair(pages=wrong)
		self.assertEqual(result.state, State.NOT_SETTLED)
		self.assertEqual(result.reason, Reason(c.READING_KIND_MISSING, "pages"))
		self.assertEqual([(n.label, n.usable) for n in result.readings], [("text", True), ("pages", False)])
		self.assertEqual(result.readings[1].failed, ("net_plus_vat_differs_from_gross",))

	def test_when_no_reading_is_usable_the_codes_say_why(self):
		wrong = document()
		wrong["totals"]["total_gross"] = "121.00"
		result = settle_pair(wrong, copy.deepcopy(wrong))
		self.assertEqual(result.reason.code, c.READINGS_UNUSABLE)
		self.assertIn("text: net_plus_vat_differs_from_gross", result.reason.detail)
		self.assertIn("pages: net_plus_vat_differs_from_gross", result.reason.detail)

	def test_two_text_readings_are_no_reading_of_the_pages(self):
		result = c.settle_document(
			[c.given_of("text", document()), c.given_of("text#2", document())], REFERENCE
		)
		self.assertEqual(result.reason, Reason(c.READING_KIND_MISSING, "pages"))

	def test_a_reading_of_the_pages_alone_is_no_text_reading(self):
		result = c.settle_document([c.given_of("pages", document())], REFERENCE)
		self.assertEqual(result.reason, Reason(c.READING_KIND_MISSING, "text"))

	def test_a_reading_that_fails_only_its_lines_is_used_without_them(self):
		broken = with_lines(document(), {"line_net_amount": "90.00", "unit_net_price": "90.00"})
		result = settle_pair(pages=broken)
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.readings[1], c.ReadingNote("pages", True, (), True))
		self.assertEqual(result.reason, Reason(c.LINES_NOT_CONFIRMED))
		self.assertIn(c.Observation(c.LINES_DROPPED, "lines", "pages"), result.observations)

	def test_two_models_give_four_readings_that_all_must_agree(self):
		given = [c.given_of(label, document()) for label in ("text", "pages", "text#2", "pages#2")]
		self.assertEqual(c.settle_document(given, REFERENCE).state, State.SETTLED)
		other = document(document__number="RE-2026-0043")
		given[3] = c.given_of("pages#2", other)
		result = c.settle_document(given, REFERENCE)
		self.assertEqual(result.reason.code, c.READINGS_DISAGREE)
		self.assertEqual(
			result.reason.detail,
			"text vs pages#2: document.number; text#2 vs pages#2: document.number; "
			"pages vs pages#2: document.number",
		)


class AgreementTest(TestCase):
	def test_a_contradiction_in_a_core_field_names_the_readings_and_the_field(self):
		result = settle_pair(pages=document(document__number="RE-2026-0043"))
		self.assertEqual(result.state, State.NOT_SETTLED)
		self.assertEqual(result.reason, Reason(c.READINGS_DISAGREE, "text vs pages: document.number"))

	def test_the_details_are_the_engines(self):
		one, other = document(), document(document__number="RE-9")
		engine = settle(
			QuestionKind.RECORD,
			c.ANSWER_AS,
			[Given("text", c.facts_of(c.canonical(one))), Given("pages", c.facts_of(c.canonical(other)))],
			("document.number",),
		)
		self.assertEqual(settle_pair(one, other).reason.detail, engine.detail())

	def test_a_representation_of_a_value_is_no_contradiction(self):
		one, other = document(), document()
		other["totals"]["total_net"] = "100.0"
		other["totals"]["total_gross"] = "119"
		other["totals"]["total_vat"] = "19.000"
		other["vat_breakdown"][0].update(rate="19.00", taxable_amount="100", tax_amount="19.0")
		other["document"]["number"] = "RE 2026-0042"
		other["seller"]["vat_id"] = "de 123 456 789"
		other["buyer"]["name"] = "EXAMPLE TRADING GMBH"
		result = settle_pair(one, other)
		self.assertEqual(result.state, State.SETTLED)
		self.assertEqual(result.structure["document"]["number"], "RE-2026-0042")

	def test_a_value_outside_the_core_never_unsettles(self):
		one, other = document(), document()
		other["seller"]["street"] = "Teststr. 1"
		other["seller"]["city"] = "Test-Stadt"
		other["document"]["notes"] = [{"text": "Thank you"}]
		other["payment"]["terms_text"] = "14 days net"
		self.assertEqual(settle_pair(one, other).state, State.SETTLED)

	def test_the_names_of_a_party_that_contain_each_other_are_one(self):
		one, other = document(), document()
		other["seller"]["name"] = "Example Supplier GmbH, Teststadt"
		self.assertEqual(settle_pair(one, other).state, State.SETTLED)

	def test_names_that_are_nearly_the_same_are_one(self):
		one, other = document(), document(seller__name="Exampel Supplier GmbH")
		self.assertEqual(settle_pair(one, other).state, State.SETTLED)

	def test_another_name_is_a_contradiction(self):
		result = settle_pair(document(), document(seller__name="Other Vendor AG"))
		self.assertEqual(result.reason, Reason(c.READINGS_DISAGREE, "text vs pages: seller.name"))

	def test_vat_rows_are_paired_by_their_rates(self):
		rows = [
			{"category": "standard", "rate": "19", "taxable_amount": "100.00", "tax_amount": "19.00"},
			{"category": "reduced", "rate": "7", "taxable_amount": "50.00", "tax_amount": "3.50"},
		]
		one = document(("100.00", "50.00"))
		one["lines"][1]["vat_rate"] = "7"
		one["totals"].update(total_net="150.00", total_vat="22.50", total_gross="172.50")
		one["vat_breakdown"] = [dict(row, exemption_reason="") for row in rows]
		other = copy.deepcopy(one)
		other["vat_breakdown"].reverse()
		other["vat_breakdown"][0]["category"] = "Reduced"
		result = settle_pair(one, other)
		self.assertEqual(result.state, State.SETTLED)
		self.assertEqual([row["rate"] for row in result.structure["vat_breakdown"]], ["7", "19"])


class ConfirmationTest(TestCase):
	def test_a_money_value_only_one_kind_of_reading_gives_is_not_confirmed(self):
		one, other = document(), document()
		other["totals"]["total_vat"] = ""
		result = settle_pair(one, other)
		self.assertEqual(result.reason, Reason(c.CORE_FIELD_WEAK, "totals.total_vat"))

	def test_an_amount_due_only_one_kind_of_reading_gives_is_left_out_and_observed(self):
		for text, pages in (("119.00", ""), ("", "119.00")):
			with self.subTest(text=text):
				one, other = document(totals__amount_due=text), document(totals__amount_due=pages)
				result = settle_pair(one, other)
				self.assertEqual(result.state, State.SETTLED, result.reason)
				self.assertEqual(result.structure["totals"]["amount_due"], "")
				self.assertEqual(result.observations, (c.Observation(c.VALUE_DROPPED, "totals.amount_due"),))

	def test_a_debited_account_only_one_kind_of_reading_gives_is_left_out_and_the_means_stays(self):
		one = document()
		one["payment"].update(means="direct_debit", debited_iban="DE31 XXXX XXXX XXXX XX00 40")
		other = document()
		other["payment"]["means"] = "direct_debit"
		result = settle_pair(one, other)
		self.assertEqual(result.state, State.SETTLED, result.reason)
		self.assertEqual(result.structure["payment"]["debited_iban"], "")
		self.assertEqual(result.structure["payment"]["means"], "direct_debit")
		self.assertIn(c.Observation(c.VALUE_DROPPED, "payment.debited_iban"), result.observations)

	def test_a_value_both_kinds_give_is_kept_without_an_observation(self):
		one = document(totals__amount_due="119.00")
		one["payment"]["debited_iban"] = "DE31 XXXX XXXX XXXX XX00 40"
		result = settle_pair(one, copy.deepcopy(one))
		self.assertEqual((result.structure["totals"]["amount_due"], result.observations), ("119.00", ()))
		self.assertEqual(c.DROPPABLE, ("totals.amount_due", "payment.debited_iban"))

	def test_a_value_both_kinds_give_is_confirmed(self):
		one = document()
		one["totals"]["amount_due"] = "119.00"
		self.assertEqual(settle_pair(one, copy.deepcopy(one)).state, State.SETTLED)

	def test_a_plain_value_needs_two_readings(self):
		one = document()
		one["payment"]["mandate_reference"] = "MANDATE-1"
		self.assertEqual(
			settle_pair(one, document()).reason, Reason(c.CORE_FIELD_WEAK, "payment.mandate_reference")
		)

	def test_the_seller_is_known_by_its_vat_id_or_its_tax_number(self):
		one, other = document(), document()
		other["seller"].update(vat_id="", tax_number="12/345/67890")
		self.assertEqual(settle_pair(one, other).reason, Reason(c.CORE_FIELD_WEAK, "seller.id"))
		one["seller"].update(vat_id="", tax_number="12/345/67890")
		self.assertEqual(settle_pair(one, other).state, State.SETTLED)

	def test_a_value_no_reading_gives_is_missing_when_a_booking_needs_it(self):
		result = settle_pair(document(seller__name=""), document(seller__name=""))
		self.assertEqual(result.reason, Reason(c.CORE_FIELD_MISSING, "seller.name"))

	def test_a_value_no_reading_gives_is_silent_when_a_booking_does_not_need_it(self):
		result = settle_pair(document(document__currency=""), document(document__currency=""))
		self.assertEqual(result.state, State.SETTLED)

	def test_vat_rows_one_kind_gives_are_taken_where_they_reproduce_the_totals_both_give(self):
		other = document()
		other["vat_breakdown"] = []
		for one, two in ((document(), other), (other, document())):
			result = settle_pair(one, two)
			self.assertEqual(result.state, State.SETTLED, result.reason)
			self.assertEqual(len(result.structure["vat_breakdown"]), 1)
			self.assertEqual(result.observations, (c.Observation(c.ROWS_FROM_ONE_KIND, "vat_breakdown"),))

	def test_a_row_at_the_rate_zero_of_one_kind_is_taken_for_a_document_that_prints_no_vat(self):
		one = receipt()
		one["vat_breakdown"] = [
			{
				"category": "zero",
				"rate": "0",
				"taxable_amount": "120.00",
				"tax_amount": "0.00",
				"exemption_reason": "",
			}
		]
		result = settle_pair(one, receipt())
		self.assertEqual(result.state, State.SETTLED, result.reason)
		self.assertEqual(result.structure["vat_breakdown"][0]["rate"], "0")

	def test_vat_rows_of_one_kind_are_held_where_they_cannot_reproduce_the_totals(self):
		other = document()
		other["vat_breakdown"] = []
		no_tax = document()
		no_tax["vat_breakdown"][0]["tax_amount"] = ""
		no_rate = document()
		no_rate["vat_breakdown"][0]["rate"] = ""
		for name, one in (("no tax", no_tax), ("no rate", no_rate)):
			with self.subTest(name):
				self.assertEqual(settle_pair(one, other).reason, Reason(c.CORE_FIELD_WEAK, "vat_breakdown"))

	def test_vat_rows_of_one_kind_that_decide_the_tax_case_are_held(self):
		for change in (
			{"category": "reverse_charge"},
			{"category": "intra_community"},
			{"category": "export"},
			{"exemption_reason": "Steuerschuldnerschaft des Leistungsempfängers"},
		):
			with self.subTest(change=change):
				one = document()
				one["vat_breakdown"][0].update(change)
				other = document()
				other["vat_breakdown"] = []
				self.assertEqual(settle_pair(one, other).reason, Reason(c.CORE_FIELD_WEAK, "vat_breakdown"))

	@staticmethod
	def foreign(*rows, **changes):
		"""An invoice of a seller of another member state over 100.00 without VAT, with the VAT rows given."""
		value = document(rate="0", seller__country="IE", seller__vat_id="IE1234567A", seller__tax_number="")
		value["vat_breakdown"] = [dict(value["vat_breakdown"][0], **row) for row in rows]
		for path, new in changes.items():
			section, name = path.split("__")
			value[section][name] = new
		return value

	def test_a_reverse_charge_row_of_one_kind_is_taken_where_the_seat_of_the_seller_decides_it_anyway(self):
		for wording in ("", "Reverse charge applies"):
			row = {"category": "reverse_charge", "exemption_reason": wording}
			for one, other in (
				(self.foreign(row), self.foreign()),
				(self.foreign(), self.foreign(row, seller__country="")),
			):
				with self.subTest(wording=wording):
					result = settle_pair(one, other)
					self.assertEqual(result.state, State.SETTLED, result.reason)
					self.assertEqual(
						result.observations, (c.Observation(c.ROWS_FROM_ONE_KIND, "vat_breakdown"),)
					)
					silent = settle_pair(self.foreign(), self.foreign()).structure
					found, without = (
						fixed_rules.fixed_rules(each, "company") for each in (result.structure, silent)
					)
					self.assertEqual(found, without)

	def test_a_reverse_charge_row_of_one_kind_is_held_where_the_seat_does_not_decide_it(self):
		row = {"category": "reverse_charge"}
		for name, changes, more in (
			("a domestic seller", {"seller__country": "DE", "seller__vat_id": "DE123456789"}, {}),
			(
				"a third country",
				{"seller__country": "US", "seller__vat_id": "", "seller__tax_number": "1"},
				{},
			),
			("an unclear seat", {"seller__country": "US"}, {}),
			("no vat id", {"seller__vat_id": "", "seller__tax_number": "1"}, {}),
			("another category", {}, {"category": "intra_community"}),
			("another wording", {}, {"exemption_reason": "Exempt supply"}),
			("insurance tax", {}, {"exemption_reason": "Reverse charge, insurance tax"}),
			("a rate", {}, {"rate": ""}),
		):
			with self.subTest(name):
				one, other = self.foreign({**row, **more}, **changes), self.foreign(**changes)
				self.assertEqual(settle_pair(one, other).reason, Reason(c.CORE_FIELD_WEAK, "vat_breakdown"))

	def unprinted(self, *rows, **changes):
		"""The same invoice as it is often printed: no VAT total, no tax on its row, and the amount due."""
		value = self.foreign(*({**row, "tax_amount": ""} for row in rows), **changes)
		value["totals"].update(total_vat="", amount_due=value["totals"]["total_gross"])
		value["buyer"]["vat_id"] = "DE999999999"
		return value

	def test_a_reverse_charge_row_of_one_kind_is_taken_where_the_document_prints_no_vat_at_all(self):
		row = {"category": "reverse_charge", "exemption_reason": "Reverse charge applies"}
		for one, other in (
			(self.unprinted(row), self.unprinted()),
			(self.unprinted(), self.unprinted(row)),
			(self.unprinted(row), self.foreign()),
			(self.foreign({**row, "tax_amount": ""}), self.foreign()),
		):
			with self.subTest(row_of_text=bool(one["vat_breakdown"]), vat=other["totals"]["total_vat"]):
				result = settle_pair(one, other)
				self.assertEqual(result.state, State.SETTLED, result.reason)
				self.assertIn(c.Observation(c.ROWS_FROM_ONE_KIND, "vat_breakdown"), result.observations)
				self.assertEqual(result.structure["totals"]["total_vat"], "0.00")
				self.assertEqual(result.structure["vat_breakdown"][0]["tax_amount"], "")

	def test_it_is_held_where_any_reading_prints_vat_above_nil(self):
		row = {"category": "reverse_charge", "exemption_reason": "Reverse charge applies"}
		weak = Reason(c.CORE_FIELD_WEAK, "vat_breakdown")
		taxed_line = self.unprinted()
		taxed_line["lines"][0]["vat_rate"] = "19"
		taxed_total = {"totals__total_vat": "19.00", "totals__total_gross": "119.00"}
		for name, one, other in (
			("a rate on a line", self.unprinted(row), taxed_line),
			("a rate on the row", self.unprinted({**row, "rate": "19"}), self.unprinted()),
			(
				"a base that is not the net total",
				self.unprinted({**row, "taxable_amount": "90.00"}),
				self.unprinted(),
			),
			("no base", self.unprinted({**row, "taxable_amount": ""}), self.unprinted()),
			(
				"a vat total",
				self.foreign({**row, "tax_amount": ""}, **taxed_total),
				self.foreign(**taxed_total),
			),
		):
			with self.subTest(name):
				result = settle_pair(one, other)
				self.assertNotEqual(result.state, State.SETTLED)
				self.assertNotIn(c.ROWS_FROM_ONE_KIND, [seen.code for seen in result.observations])
		domestic = {"seller__country": "DE", "seller__vat_id": "DE123456789"}
		self.assertEqual(
			settle_pair(self.unprinted(row, **domestic), self.unprinted(**domestic)).reason, weak
		)
		exempt = {"category": "exempt", "exemption_reason": "Exempt supply"}
		self.assertEqual(settle_pair(self.unprinted(exempt), self.unprinted()).reason, weak)

	def test_vat_is_taken_as_nil_only_where_no_reading_prints_any(self):
		row = {"category": "reverse_charge", "exemption_reason": "Reverse charge applies"}
		merged = self.unprinted(row)

		def filled(*others):
			reads = [c._Read("pages", c.PAGES, other, {}, None, 0, []) for other in others]
			made = c._with_no_vat(reads, merged)
			return made["totals"]["total_vat"], made["vat_breakdown"][0]["tax_amount"]

		self.assertEqual(filled(self.unprinted()), ("0.00", "0.00"))
		self.assertEqual(merged["totals"]["total_vat"], "")
		for name, path, value in (
			("a rate on a line", ("lines", 0, "vat_rate"), "19"),
			("a tax on a row", ("vat_breakdown", 0, "tax_amount"), "19.00"),
			("a rate on a row", ("vat_breakdown", 0, "rate"), "19"),
			("a vat total", ("totals", "total_vat"), "19.00"),
			("a vat total that is no number", ("totals", "total_vat"), "n/a"),
		):
			other = self.unprinted(row)
			*way, last = path
			place = other
			for step in way:
				place = place[step]
			place[last] = value
			with self.subTest(name):
				self.assertEqual(filled(self.unprinted(), other), ("", ""))

	def test_every_reading_must_leave_the_seat_in_another_member_state(self):
		row = {"category": "reverse_charge"}
		for country in ("DE", "US", "United States", "Irland", "XX"):
			for one, other in (
				(self.foreign(row), self.foreign(seller__country=country)),
				(self.foreign(row, seller__country=country), self.foreign()),
				(self.foreign(row, seller__country=""), self.foreign(seller__country=country)),
			):
				with self.subTest(country=country, row_of=one["seller"]["country"]):
					self.assertEqual(
						settle_pair(one, other).reason, Reason(c.CORE_FIELD_WEAK, "vat_breakdown")
					)
		settled = settle_pair(self.foreign(row), self.foreign(seller__country="ie"))
		self.assertEqual(settled.state, State.SETTLED, settled.reason)

	def test_a_vat_id_only_one_kind_gives_does_not_decide_the_seat(self):
		one = self.foreign({"category": "reverse_charge"}, seller__tax_number="1")
		other = self.foreign(seller__tax_number="1", seller__vat_id="")
		self.assertEqual(settle_pair(one, other).reason, Reason(c.CORE_FIELD_WEAK, "vat_breakdown"))

	def test_a_document_without_a_vat_breakdown_is_settled_when_no_reading_gives_one(self):
		one = document()
		one["vat_breakdown"] = []
		self.assertEqual(settle_pair(one, copy.deepcopy(one)).state, State.SETTLED)

	def test_the_settled_document_must_pass_its_checks(self):
		value = c.structure_of({})
		result = c._closing(value, None, REFERENCE, reading_checks.DEFAULT, {"readings": ()})
		self.assertEqual(result.state, State.NOT_SETTLED)
		self.assertEqual(result.reason.code, c.SETTLED_CHECKS_FAILED)


class LinesTest(TestCase):
	def test_a_unit_a_position_and_the_words_of_a_line_are_no_contradiction(self):
		other = document()
		other["lines"][0].update(unit="Stk", position="10", item_name="Consulting hours", description="x")
		one = document()
		one["lines"][0]["unit"] = "H87"
		self.assertEqual(settle_pair(one, other).state, State.SETTLED)

	def test_a_price_per_base_quantity_with_the_same_net_is_one_fact(self):
		one = with_lines(
			document(), {"quantity": "1000", "unit_net_price": "0.10", "line_net_amount": "100.00"}
		)
		other = with_lines(
			document(), {"quantity": "1", "unit_net_price": "100.00", "line_net_amount": "100.00"}
		)
		result = settle_pair(one, other)
		self.assertEqual(result.state, State.SETTLED)
		self.assertEqual(result.structure["lines"][0]["quantity"], "1000")

	def test_a_quantity_that_contradicts_its_own_price_is_a_difference(self):
		one = with_lines(
			document(), {"quantity": "3", "unit_net_price": "50.00", "line_net_amount": "100.00"}
		)
		other = with_lines(
			document(), {"quantity": "4", "unit_net_price": "50.00", "line_net_amount": "100.00"}
		)
		result = settle_pair(one, other)
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.reason.code, c.LINES_DISAGREE)

	def test_lines_that_differ_leave_the_document_settled_without_lines(self):
		one, other = document(("60.00", "40.00")), document(("70.00", "30.00"))
		result = settle_pair(one, other)
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertTrue(result.settled and not result.lines_settled)
		self.assertEqual(result.reason.code, c.LINES_DISAGREE)
		self.assertEqual(
			result.reason.detail, "text vs pages: lines.0.line_net_amount, lines.1.line_net_amount"
		)
		self.assertEqual(result.structure["lines"], [])
		self.assertEqual(result.structure["totals"]["total_gross"], "119.00")
		self.assertEqual(result.rate_lines, (c.RateLine("standard", "19", "100.00", "19.00"),))

	def test_a_different_number_of_lines_is_a_contradiction(self):
		result = settle_pair(document(("60.00", "40.00")), document(("100.00",)))
		self.assertEqual(result.reason.code, c.LINES_DISAGREE)

	def test_one_rate_line_for_each_tax_rate(self):
		one = document(("100.00", "50.00"))
		one["lines"][1]["vat_rate"] = "7"
		one["totals"].update(total_net="150.00", total_vat="22.50", total_gross="172.50")
		one["vat_breakdown"] = [
			{
				"category": "standard",
				"rate": "19",
				"taxable_amount": "100.00",
				"tax_amount": "19.00",
				"exemption_reason": "",
			},
			{
				"category": "reduced",
				"rate": "7",
				"taxable_amount": "50.00",
				"tax_amount": "3.50",
				"exemption_reason": "",
			},
		]
		other = copy.deepcopy(one)
		other["lines"][0].update(line_net_amount="90.00", unit_net_price="90.00")
		other["lines"][1].update(line_net_amount="60.00", unit_net_price="60.00")
		result = settle_pair(one, other)
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(
			[(line.rate, line.net, line.tax) for line in result.rate_lines],
			[("7", "50.00", "3.50"), ("19", "100.00", "19.00")],
		)

	def test_no_reading_with_lines_leaves_the_document_without_lines(self):
		one = document()
		one["lines"] = []
		result = settle_pair(one, copy.deepcopy(one))
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.reason, Reason(c.LINES_MISSING))

	def test_lines_only_one_kind_of_reading_has_are_not_confirmed(self):
		other = document()
		other["lines"] = []
		result = settle_pair(document(), other)
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.reason, Reason(c.LINES_NOT_CONFIRMED))

	def test_a_document_with_no_vat_gets_one_line_at_rate_zero(self):
		one = document()
		one["vat_breakdown"] = []
		one["lines"] = []
		one["totals"].update(total_vat="0.00", total_gross="100.00")
		result = settle_pair(one, copy.deepcopy(one))
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.rate_lines, (c.RateLine("", "0", "100.00", "0"),))

	def test_without_lines_and_without_a_breakdown_a_document_is_not_settled(self):
		one = document()
		one["vat_breakdown"] = []
		one["lines"] = []
		result = settle_pair(one, copy.deepcopy(one))
		self.assertEqual(result.state, State.NOT_SETTLED)
		self.assertEqual(result.reason, Reason(c.NO_RATE_LINES, c.LINES_MISSING))

	def test_a_settled_core_that_fails_its_checks_is_not_settled_even_without_lines(self):
		bad = document()
		bad["totals"]["total_gross"] = "121.00"
		reason = Reason(c.LINES_DISAGREE)
		result = c._closing(bad, reason, REFERENCE, reading_checks.DEFAULT, {"readings": ()})
		self.assertEqual(result.state, State.NOT_SETTLED)
		self.assertEqual(result.reason, Reason(c.SETTLED_CHECKS_FAILED, "net_plus_vat_differs_from_gross"))

	def test_lines_that_do_not_add_up_are_left_out(self):
		bad = document()
		bad["lines"][0].update(line_net_amount="90.00", unit_net_price="90.00")
		result = c._closing(bad, None, REFERENCE, reading_checks.DEFAULT, {"readings": ()})
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.reason, Reason(c.LINES_CHECKS_FAILED, "lines_differ_from_total_net"))
		self.assertEqual(result.structure["lines"], [])

	def test_a_charge_printed_in_the_totals_block_is_the_same_fact_as_a_line(self):
		with_line = document(("100.00", "5.00"))
		in_totals = document(("100.00",))
		in_totals["totals"].update(
			charges="5.00", total_net="105.00", total_vat="19.95", total_gross="124.95"
		)
		in_totals["vat_breakdown"][0].update(taxable_amount="105.00", tax_amount="19.95")
		for first, second in ((with_line, in_totals), (in_totals, with_line)):
			result = settle_pair(first, second)
			self.assertEqual(result.state, State.SETTLED, result.reason)
			self.assertEqual(len(result.structure["lines"]), 1)
			self.assertEqual([o.code for o in result.observations], [c.CHARGE_IN_TOTALS])

	def test_a_charge_that_fits_two_lines_is_not_guessed(self):
		with_lines_ = document(("5.00", "100.00", "5.00"))
		in_totals = document(("5.00", "100.00"))
		in_totals["totals"].update(
			charges="5.00", total_net="110.00", total_vat="20.90", total_gross="130.90"
		)
		in_totals["vat_breakdown"][0].update(taxable_amount="110.00", tax_amount="20.90")
		self.assertEqual(settle_pair(with_lines_, in_totals).reason.code, c.LINES_DISAGREE)


def receipt(**totals):
	"""The receipt of a seller of a third country over one line of 120.00 that prints no VAT: no VAT total, no VAT
	row, no rate on its line, and of the totals only those given (the gross total unless changed)."""
	value = document(("120.00",), seller__country="US", seller__vat_id="")
	value["vat_breakdown"] = []
	value["lines"][0].update(vat_rate="", vat_category="")
	value["totals"] = schema.complete({})["totals"] | {"total_gross": "120.00", **totals}
	return value


class NoVatPrintedTest(TestCase):
	def test_a_gross_total_alone_settles_with_the_net_total_taken_from_it(self):
		result = settle_pair(receipt(), receipt())
		self.assertEqual(result.state, State.SETTLED, result.reason)
		totals = result.structure["totals"]
		self.assertEqual(
			(totals["total_net"], totals["total_vat"], totals["total_gross"]), ("120.00", "0.00", "120.00")
		)
		self.assertEqual(
			result.overrides, {"totals.total_net": c.NO_VAT_PRINTED, "totals.total_vat": c.NO_VAT_PRINTED}
		)
		self.assertEqual([note.usable for note in result.readings], [True, True])

	def test_a_total_one_reading_prints_is_taken_as_printed(self):
		printed = receipt(total_net="120.00")
		for one, other in ((printed, receipt()), (receipt(), printed)):
			result = settle_pair(one, other)
			self.assertEqual(result.state, State.SETTLED, result.reason)
			self.assertEqual(result.structure["totals"]["total_net"], "120.00")
			self.assertEqual(result.overrides, {"totals.total_vat": c.NO_VAT_PRINTED})
		result = settle_pair(receipt(total_vat="0.00"), receipt())
		self.assertEqual(result.overrides, {"totals.total_net": c.NO_VAT_PRINTED})
		both = receipt(total_net="120.00", total_vat="0.00")
		self.assertEqual(settle_pair(both, copy.deepcopy(both)).overrides, {})

	def test_a_receipt_without_lines_gets_one_line_at_the_rate_zero(self):
		one = receipt()
		one["lines"] = []
		result = settle_pair(one, copy.deepcopy(one))
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.rate_lines, (c.RateLine("", "0", "120.00", "0"),))

	def test_lines_that_do_not_add_up_to_the_gross_total_are_left_out(self):
		one = receipt()
		one["lines"][0].update(line_net_amount="100.00", unit_net_price="100.00")
		result = settle_pair(one, copy.deepcopy(one))
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.reason, Reason(c.LINES_CHECKS_FAILED, "lines_differ_from_total_net"))

	def test_a_net_total_that_differs_from_the_gross_total_leaves_the_reading_unusable_and_says_why(self):
		differing = receipt(total_net="100.00")
		differing["lines"][0].update(unit_net_price="100.00", line_net_amount="100.00")
		result = settle_pair(differing, receipt())
		self.assertEqual(result.reason, Reason(c.READING_KIND_MISSING, "text"))
		self.assertEqual(result.readings[0].failed, ("not_checkable.net_plus_vat_eq_gross",))

	def test_totals_that_cannot_be_compared_are_named_where_no_reading_is_usable(self):
		taxed = receipt()
		taxed["vat_breakdown"] = [
			{"category": "standard", "rate": "19", "taxable_amount": "", "tax_amount": ""}
		]
		taxed = schema.complete(taxed)
		result = settle_pair(taxed, copy.deepcopy(taxed))
		self.assertEqual(
			result.reason,
			Reason(
				c.READINGS_UNUSABLE,
				"text: not_checkable.net_plus_vat_eq_gross; pages: not_checkable.net_plus_vat_eq_gross",
			),
		)

	def test_a_settled_document_whose_totals_cannot_be_compared_says_so(self):
		value = c.structure_of({})
		result = c._closing(value, None, REFERENCE, reading_checks.DEFAULT, {"readings": ()})
		self.assertEqual(
			result.reason, Reason(c.SETTLED_CHECKS_FAILED, "not_checkable.net_plus_vat_eq_gross")
		)

	def test_a_gross_total_that_is_missing_stays_unusable(self):
		missing = receipt(total_gross="", total_net="120.00", total_vat="0.00")
		self.assertEqual(settle_pair(missing, receipt()).reason, Reason(c.READING_KIND_MISSING, "text"))

	def test_an_einvoice_that_prints_no_vat_names_what_it_does_not_give(self):
		xml = receipt()
		xml["_meta"] = {"syntax": "CII", "type_code": "380", "means_codes": [], "means_undefined": False}
		result = c.settle_document([], REFERENCE, einvoice=xml)
		self.assertEqual(result.state, State.SETTLED, result.reason)
		self.assertEqual(result.structure["totals"]["total_net"], "120.00")
		self.assertIn("totals.total_gross", result.einvoice_fields)
		self.assertNotIn("totals.total_net", result.einvoice_fields)
		self.assertNotIn("totals.total_vat", result.einvoice_fields)
		self.assertEqual(
			result.overrides, {"totals.total_net": c.NO_VAT_PRINTED, "totals.total_vat": c.NO_VAT_PRINTED}
		)

	def test_an_einvoice_whose_totals_cannot_be_compared_says_so(self):
		xml = receipt(total_net="100.00")
		xml["lines"][0].update(unit_net_price="100.00", line_net_amount="100.00")
		xml["_meta"] = {"syntax": "CII", "type_code": "380", "means_codes": [], "means_undefined": False}
		result = settle_pair(einvoice=xml)
		self.assertEqual(result.reason, Reason(c.XML_UNREADABLE, "not_checkable.net_plus_vat_eq_gross"))


class PaymentTest(TestCase):
	def debit(self, value, **given):
		value = copy.deepcopy(value)
		value["payment"].update(means="direct_debit", **given)
		return value

	def test_a_printed_direct_debit_statement_wins_over_another_reading(self):
		text = self.debit(document(), status_text="The amount will be debited")
		pages = document()
		pages["payment"]["means"] = "transfer"
		result = settle_pair(text, pages)
		self.assertEqual(result.structure["payment"]["means"], "direct_debit")
		self.assertEqual(result.overrides, {})

	def test_a_statement_overrides_a_different_means_of_the_merged_reading(self):
		text = document()
		text["payment"]["means"] = "transfer"
		pages = self.debit(document(), mandate_reference="MANDATE-1")
		text["payment"]["mandate_reference"] = "MANDATE-1"
		result = settle_pair(text, pages)
		self.assertEqual(result.structure["payment"]["means"], "direct_debit")
		self.assertEqual(result.overrides, {"payment.means": c.STATEMENT})
		self.assertIn(c.Observation(c.MEANS_FROM_STATEMENT, "payment.means"), result.observations)

	def test_a_means_without_a_statement_is_no_override(self):
		text = document()
		text["payment"]["means"] = "transfer"
		pages = self.debit(document())
		result = settle_pair(text, pages)
		self.assertEqual(result.structure["payment"]["means"], "transfer")
		self.assertEqual(result.overrides, {})

	def test_an_account_only_one_kind_of_reading_prints_is_dropped(self):
		accounts = [
			{"iban": "DE04123456780000000041", "role": "payee"},
		]
		one, other = document(), document()
		one["payment"]["accounts"] = [*accounts, {"iban": "DE31123456780000000040", "role": "payee"}]
		other["payment"]["accounts"] = accounts
		result = settle_pair(one, other)
		self.assertEqual(
			[a["iban"] for a in result.structure["payment"]["accounts"]], ["DE04123456780000000041"]
		)
		self.assertIn(c.Observation(c.ACCOUNT_UNCONFIRMED, "payment.accounts"), result.observations)

	def test_confirmed_accounts_raise_no_observation(self):
		one = document()
		one["payment"]["accounts"] = [{"iban": "DE04 1234 5678 0000 0041", "role": "payee"}]
		self.assertEqual(settle_pair(one, copy.deepcopy(one)).observations, ())

	def test_an_account_without_an_iban_is_ignored(self):
		one = document()
		one["payment"]["accounts"] = [{"iban": "", "bic": "BEISPIELXXX"}]
		self.assertEqual(settle_pair(one, copy.deepcopy(one)).structure["payment"]["accounts"], [])


class HoldTest(TestCase):
	def test_a_file_with_several_documents_is_held_with_the_count(self):
		one = document()
		one["documents"] = {
			"count": "1",
			"further": [
				{"kind": "invoice", "page_from": "3", "page_to": "4", "number": "RE-2", "gross": "10.00"}
			],
		}
		result = settle_pair(one, copy.deepcopy(one))
		self.assertEqual((result.state, result.reason), (State.HELD, Reason(c.SEVERAL_DOCUMENTS, "1")))
		self.assertEqual(result.further_documents, 1)
		self.assertEqual(result.further[0]["number"], "RE-2")
		self.assertIsNone(result.structure)
		self.assertFalse(result.settled)

	def test_a_count_a_reading_gives_alone_holds_the_file_too(self):
		one = document()
		one["documents"]["count"] = "2"
		result = settle_pair(one, document())
		self.assertEqual(result.reason, Reason(c.SEVERAL_DOCUMENTS, "2"))
		self.assertEqual([note.usable for note in result.readings], [False, True])

	def test_a_bundle_hold_is_the_reason(self):
		for reason in (c.XML_UNREADABLE, c.BUNDLE_TOO_LARGE):
			with self.subTest(reason=reason):
				result = settle_pair(bundle_hold=reason)
				self.assertEqual((result.state, result.reason), (State.HELD, Reason(reason)))
				self.assertEqual(len(result.readings), 2)

	def test_a_held_document_has_no_values_in_its_reason(self):
		result = settle_pair(bundle_hold=c.XML_UNREADABLE)
		self.assertNotIn("RE-2026", repr(result.reason))


class EinvoiceTest(TestCase):
	def xml(self, **changes):
		value = document(**changes)
		value["_meta"] = {"syntax": "CII", "type_code": "380", "means_codes": [], "means_undefined": False}
		return value

	def test_an_einvoice_alone_is_the_data(self):
		result = c.settle_document([], REFERENCE, einvoice=self.xml())
		self.assertEqual(result.state, State.SETTLED)
		self.assertTrue(result.einvoice)
		self.assertEqual(result.data_source, c.EINVOICE)
		self.assertIn("document.number", result.einvoice_fields)
		self.assertIn("lines.line_net_amount", result.einvoice_fields)
		self.assertIn("vat_breakdown.rate", result.einvoice_fields)
		self.assertNotIn("document.buyer_reference", result.einvoice_fields)
		self.assertEqual(result.observations, ())
		self.assertEqual(result.readings, ())

	def test_an_einvoice_that_fails_its_checks_holds_the_bundle(self):
		bad = self.xml()
		bad["totals"]["total_gross"] = "121.00"
		result = settle_pair(einvoice=bad)
		self.assertEqual((result.state, result.reason.code), (State.HELD, c.XML_UNREADABLE))
		self.assertEqual(result.reason.detail, "net_plus_vat_differs_from_gross")

	def test_an_embedded_einvoice_that_fails_its_checks_gives_way_to_the_readings_and_says_why(self):
		bad = self.xml()
		bad["totals"]["total_gross"] = "121.00"
		result = settle_pair(einvoice=bad, embedded=True)
		self.assertEqual((result.state, result.data_source), (State.SETTLED, c.READINGS))
		self.assertIn(
			(c.EMBEDDED_UNUSABLE, "einvoice", "net_plus_vat_differs_from_gross"),
			{(o.code, o.field, o.detail) for o in result.observations},
		)
		alone = c.settle_document([], REFERENCE, einvoice=bad, embedded=True)
		self.assertEqual(alone.reason.code, c.NO_READING)

	def test_an_embedded_einvoice_its_text_contradicts_holds_the_document(self):
		result = c.settle_document(
			[], REFERENCE, einvoice=self.xml(), embedded=True, text_differs="number, total_gross"
		)
		self.assertEqual(
			(result.state, result.reason),
			(State.HELD, Reason(c.XML_DIFFERS_FROM_TEXT, "number, total_gross")),
		)
		self.assertIn(c.XML_DIFFERS_FROM_TEXT, c.REASONS)

	def test_an_embedded_einvoice_that_passes_is_the_data(self):
		result = c.settle_document([], REFERENCE, einvoice=self.xml(), embedded=True)
		self.assertEqual((result.state, result.data_source), (State.SETTLED, c.EINVOICE))

	def test_the_problems_of_an_einvoice_are_the_checks_it_fails(self):
		self.assertEqual(c.einvoice_problems(self.xml(), REFERENCE), ())
		bad = self.xml()
		bad["totals"]["total_gross"] = "121.00"
		self.assertEqual(c.einvoice_problems(bad, REFERENCE), ("net_plus_vat_differs_from_gross",))

	def test_what_the_page_says_differently_is_an_observation(self):
		page = document()
		page["buyer"]["vat_id"] = "DE111111111"
		page["totals"]["prepaid"] = ""
		xml = self.xml()
		result = settle_pair(page, copy.deepcopy(page), einvoice=xml)
		self.assertEqual(result.state, State.SETTLED)
		fields = {(o.code, o.field) for o in result.observations}
		self.assertEqual(fields, {(c.PAGE_DIFFERS, "buyer.vat_id")})
		self.assertEqual(sorted(o.detail for o in result.observations), ["pages", "text"])
		self.assertEqual(result.structure["buyer"]["vat_id"], "DE999999999")

	def test_a_page_that_contradicts_the_einvoice_in_the_totals_holds_the_document(self):
		page = document()
		page["totals"].update(total_net="200.00", total_vat="38.00", total_gross="238.00")
		page["vat_breakdown"][0].update(taxable_amount="200.00", tax_amount="38.00")
		page["lines"][0].update(line_net_amount="200.00", unit_net_price="200.00")
		result = settle_pair(page, copy.deepcopy(page), einvoice=self.xml())
		self.assertEqual((result.state, result.reason.code), (State.HELD, c.XML_DIFFERS))
		self.assertEqual(result.reason.detail, "totals.total_gross, totals.total_net, totals.total_vat")

	def test_a_page_that_contradicts_the_einvoice_in_the_number_holds_the_document(self):
		page = document(document__number="RE-2026-0099")
		result = settle_pair(page, copy.deepcopy(page), einvoice=self.xml())
		self.assertEqual(result.reason, Reason(c.XML_DIFFERS, "document.number"))

	def test_a_page_that_does_not_agree_with_itself_does_not_hold_the_einvoice(self):
		page = document(document__number="RE-2026-0099")
		result = settle_pair(page, document(), einvoice=self.xml())
		self.assertEqual(result.state, State.SETTLED)
		self.assertIn(c.Observation(c.PAGE_DIFFERS, "document.number", "text"), result.observations)
		self.assertEqual(result.structure["document"]["number"], "RE-2026-0042")

	def test_a_single_kind_of_reading_is_no_page_consensus(self):
		page = document(document__number="RE-2026-0099")
		result = c.settle_document([c.given_of("text", page)], REFERENCE, einvoice=self.xml())
		self.assertEqual(result.state, State.SETTLED)
		self.assertEqual([o.field for o in result.observations], ["document.number"])

	def test_the_einvoice_has_no_lines_it_is_settled_without_them(self):
		xml = self.xml()
		xml["lines"] = []
		result = c.settle_document([], REFERENCE, einvoice=xml)
		self.assertEqual((result.state, result.reason), (State.WITHOUT_LINES, Reason(c.LINES_MISSING)))

	def test_an_einvoice_whose_lines_do_not_add_up_is_used_without_them(self):
		xml = self.xml()
		xml["lines"][0].update(line_net_amount="90.00", unit_net_price="90.00")
		result = c.settle_document([], REFERENCE, einvoice=xml)
		self.assertEqual(result.state, State.WITHOUT_LINES)
		self.assertEqual(result.structure["lines"], [])

	def test_a_line_printed_as_a_charge_in_the_totals_is_a_representation(self):
		xml = document(("100.00", "5.00"))
		page = document(("100.00",))
		page["totals"].update(charges="5.00", total_net="105.00", total_vat="19.95", total_gross="124.95")
		page["vat_breakdown"][0].update(taxable_amount="105.00", tax_amount="19.95")
		result = settle_pair(page, copy.deepcopy(page), einvoice=xml)
		self.assertEqual(result.state, State.SETTLED)
		self.assertEqual([o.code for o in result.observations], [c.CHARGE_IN_TOTALS])
		self.assertEqual(len(result.structure["lines"]), 2)

	def test_a_page_with_different_lines_is_an_observation(self):
		page = document(("60.00", "40.00"))
		result = settle_pair(page, copy.deepcopy(page), einvoice=self.xml())
		self.assertEqual(result.state, State.SETTLED)
		self.assertEqual(
			[(o.code, o.field.split(".")[0]) for o in result.observations][:1], [(c.PAGE_DIFFERS, "lines")]
		)

	def test_a_page_without_lines_does_not_contradict_the_einvoice(self):
		page = document()
		page["lines"] = []
		result = settle_pair(page, copy.deepcopy(page), einvoice=self.xml())
		self.assertEqual(result.observations, ())

	def test_the_names_of_the_seller_are_matched_with_the_einvoices(self):
		page = document(seller__name="Example Supplier GmbH, Teststadt")
		result = settle_pair(page, copy.deepcopy(page), einvoice=self.xml())
		self.assertEqual(result.observations, ())
		self.assertEqual(result.structure["seller"]["name"], "Example Supplier GmbH")

	def test_a_printed_direct_debit_statement_wins_over_the_code_of_the_einvoice(self):
		xml = self.xml()
		xml["payment"]["means"] = "transfer"
		page = document()
		page["payment"].update(means="direct_debit", status_text="Collected by direct debit")
		result = settle_pair(page, copy.deepcopy(page), einvoice=xml)
		self.assertEqual(result.structure["payment"]["means"], "direct_debit")
		self.assertEqual(result.overrides, {"payment.means": c.STATEMENT})
		self.assertEqual([o.code for o in result.observations], [c.MEANS_FROM_STATEMENT])

	def test_an_undefined_code_of_the_einvoice_takes_the_printed_statement(self):
		xml = self.xml()
		xml["payment"]["means"] = ""
		xml["_meta"]["means_undefined"] = True
		page = document()
		page["payment"].update(means="direct_debit", debited_iban="DE04123456780000000041")
		result = settle_pair(page, copy.deepcopy(page), einvoice=xml)
		self.assertEqual(result.structure["payment"]["means"], "direct_debit")

	def test_a_page_without_a_statement_leaves_the_code_of_the_einvoice(self):
		xml = self.xml()
		xml["payment"]["means"] = "transfer"
		page = document()
		page["payment"]["means"] = "direct_debit"
		result = settle_pair(page, copy.deepcopy(page), einvoice=xml)
		self.assertEqual(result.structure["payment"]["means"], "transfer")
		self.assertEqual(result.overrides, {})

	def test_the_einvoice_that_already_says_direct_debit_is_left_alone(self):
		xml = self.xml()
		xml["payment"]["means"] = "direct_debit"
		page = document()
		page["payment"].update(means="direct_debit", status_text="debited")
		result = settle_pair(page, copy.deepcopy(page), einvoice=xml)
		self.assertEqual(result.overrides, {})

	def test_a_bundle_hold_beats_the_einvoice(self):
		result = c.settle_document([], REFERENCE, einvoice=self.xml(), bundle_hold=c.XML_UNREADABLE)
		self.assertEqual(result.reason, Reason(c.XML_UNREADABLE))

	def test_several_documents_hold_a_file_with_an_einvoice_too(self):
		page = document()
		page["documents"]["count"] = "1"
		page["documents"]["further"] = [{"kind": "invoice", "number": "RE-2"}]
		result = settle_pair(page, copy.deepcopy(page), einvoice=self.xml())
		self.assertEqual(result.reason.code, c.SEVERAL_DOCUMENTS)

	def test_a_cross_check_whose_page_agrees_with_the_einvoice_records_nothing_more(self):
		result = settle_pair(einvoice=self.xml(), embedded=True, cross_check=True)
		self.assertEqual((result.state, result.data_source), (State.SETTLED, c.EINVOICE))
		self.assertEqual(result.observations, ())
		self.assertEqual([note.label for note in result.readings], ["text", "pages"])

	def test_a_cross_check_that_could_not_be_made_says_why_and_keeps_the_einvoice(self):
		unusable = document(totals__total_gross="121.00")
		other = document(document__number="RE-2026-0099")
		for readings, why in (
			([], c.NO_READING),
			([c.given_of("text", document())], c.READING_KIND_MISSING),
			([c.given_of("text", unusable), c.given_of("pages", unusable)], c.READINGS_UNUSABLE),
			([c.given_of("text", other), c.given_of("pages", document())], c.READINGS_DISAGREE),
		):
			with self.subTest(why=why):
				result = c.settle_document(
					readings, REFERENCE, einvoice=self.xml(), embedded=True, cross_check=True
				)
				self.assertEqual((result.state, result.data_source), (State.SETTLED, c.EINVOICE))
				self.assertIn(c.Observation(c.CROSS_CHECK_NOT_MADE, "readings", why), result.observations)
				self.assertEqual(result.structure["document"]["number"], "RE-2026-0042")
		self.assertIn(c.CROSS_CHECK_NOT_MADE, c.OBSERVATIONS)

	def test_without_a_cross_check_the_readings_beside_an_einvoice_record_no_such_observation(self):
		result = c.settle_document([c.given_of("text", document())], REFERENCE, einvoice=self.xml())
		self.assertNotIn(c.CROSS_CHECK_NOT_MADE, [o.code for o in result.observations])

	def cross_checked(self, readings, einvoice=None, **options):
		return c.settle_document(
			readings,
			REFERENCE,
			einvoice=self.xml() if einvoice is None else einvoice,
			embedded=True,
			cross_check=True,
			**options,
		)

	@staticmethod
	def further(value=None):
		value = copy.deepcopy(document() if value is None else value)
		value["documents"]["count"] = "1"
		value["documents"]["further"] = [{"kind": "invoice", "number": "RE-2"}]
		return value

	def test_a_single_reading_of_a_cross_check_that_reports_a_further_document_holds_nothing(self):
		result = self.cross_checked([c.given_of("text", self.further())])
		self.assertEqual((result.state, result.data_source), (State.SETTLED, c.EINVOICE))
		self.assertIn(c.Observation(c.FURTHER_NOT_CONFIRMED, "documents.count", "text"), result.observations)
		self.assertIn(
			c.Observation(c.CROSS_CHECK_NOT_MADE, "readings", c.READING_KIND_MISSING), result.observations
		)
		self.assertIn(c.FURTHER_NOT_CONFIRMED, c.OBSERVATIONS)

	def test_a_text_reading_that_reports_a_further_document_beside_a_failed_page_reading_holds_nothing(self):
		unusable = self.further(document(totals__total_gross="121.00"))
		result = self.cross_checked([c.given_of("text", self.further()), c.given_of("pages", unusable)])
		self.assertEqual(result.state, State.SETTLED)
		self.assertIn(c.Observation(c.FURTHER_NOT_CONFIRMED, "documents.count", "text"), result.observations)
		self.assertIn(c.Observation(c.FURTHER_NOT_CONFIRMED, "documents.count", "pages"), result.observations)

	def test_one_of_two_disagreeing_readings_that_reports_a_further_document_holds_nothing(self):
		other = self.further(document(document__number="RE-2026-0099"))
		result = self.cross_checked([c.given_of("text", other), c.given_of("pages", document())])
		self.assertEqual(result.state, State.SETTLED)
		self.assertIn(c.Observation(c.FURTHER_NOT_CONFIRMED, "documents.count", "text"), result.observations)
		self.assertIn(
			c.Observation(c.CROSS_CHECK_NOT_MADE, "readings", c.READINGS_DISAGREE), result.observations
		)

	def test_two_agreeing_readings_of_which_one_reports_a_further_document_hold_nothing(self):
		result = self.cross_checked([c.given_of("text", self.further()), c.given_of("pages", document())])
		self.assertEqual(result.state, State.SETTLED)
		self.assertEqual(
			[o for o in result.observations if o.code == c.FURTHER_NOT_CONFIRMED],
			[c.Observation(c.FURTHER_NOT_CONFIRMED, "documents.count", "text")],
		)

	def test_two_agreeing_readings_that_both_report_a_further_document_hold_the_einvoice(self):
		result = self.cross_checked([c.given_of("text", self.further()), c.given_of("pages", self.further())])
		self.assertEqual((result.state, result.reason), (State.HELD, Reason(c.SEVERAL_DOCUMENTS, "1")))

	def test_a_cross_check_not_made_leaves_the_way_of_payment_of_the_einvoice(self):
		einvoice = self.xml()
		einvoice["payment"]["means"] = "transfer"
		statement = document()
		statement["payment"].update(means="direct_debit", status_text="Collected by direct debit")
		other = copy.deepcopy(statement)
		other["document"]["number"] = "RE-2026-0099"
		for readings in (
			[c.given_of("text", statement)],
			[c.given_of("text", other), c.given_of("pages", statement)],
		):
			with self.subTest(labels=[item.label for item in readings]):
				result = self.cross_checked(readings, einvoice=einvoice)
				self.assertEqual(result.structure["payment"]["means"], "transfer")
				self.assertEqual(result.overrides, {})
				self.assertNotIn(c.MEANS_FROM_STATEMENT, [o.code for o in result.observations])
		made = self.cross_checked(
			[c.given_of("text", statement), c.given_of("pages", statement)], einvoice=einvoice
		)
		self.assertEqual(made.structure["payment"]["means"], "direct_debit")
		self.assertEqual(made.overrides, {"payment.means": c.STATEMENT})

	def test_the_first_model_pair_counts_where_the_second_model_gave_no_usable_reading(self):
		page = document()
		page["totals"].update(total_net="200.00", total_vat="38.00", total_gross="238.00")
		page["vat_breakdown"][0].update(taxable_amount="200.00", tax_amount="38.00")
		page["lines"][0].update(line_net_amount="200.00", unit_net_price="200.00")
		unusable = document(totals__total_gross="121.00")
		for second in ([], [c.given_of("text#2", unusable), c.given_of("pages#2", unusable)]):
			with self.subTest(second=len(second)):
				result = self.cross_checked(
					[c.given_of("text#1", page), c.given_of("pages#1", page), *second]
				)
				self.assertEqual(result.reason.code, c.XML_DIFFERS)
				self.assertIn(
					c.Observation(c.SECOND_MODEL_MISSING, "readings", "pages, text"), result.observations
				)
		agreeing = self.cross_checked([c.given_of("text#1", document()), c.given_of("pages#1", document())])
		self.assertEqual(agreeing.state, State.SETTLED)
		self.assertEqual(
			agreeing.observations, (c.Observation(c.SECOND_MODEL_MISSING, "readings", "pages, text"),)
		)
		partly = self.cross_checked(
			[
				c.given_of("text#1", document()),
				c.given_of("pages#1", document()),
				c.given_of("text#2", document()),
				c.given_of("pages#2", unusable),
			]
		)
		self.assertEqual(partly.observations, (c.Observation(c.SECOND_MODEL_MISSING, "readings", "pages"),))
		full = self.cross_checked(
			[c.given_of(label, document()) for label in ("text#1", "pages#1", "text#2", "pages#2")]
		)
		self.assertEqual(full.observations, ())
		self.assertIn(c.SECOND_MODEL_MISSING, c.OBSERVATIONS)

	def test_the_engine_reason_of_a_failed_question_is_named_beside_the_reason_of_the_readings(self):
		result = self.cross_checked([], unanswered="model_provider_unavailable: text")
		self.assertIn(
			c.Observation(c.CROSS_CHECK_NOT_MADE, "readings", "no_reading; model_provider_unavailable: text"),
			result.observations,
		)

	def test_the_same_difference_is_recorded_once(self):
		page = document(buyer__vat_id="DE111111111")
		result = settle_pair(page, copy.deepcopy(page), einvoice=self.xml())
		self.assertEqual(len(result.observations), len(set(result.observations)))


def small_receipt(gross="11.90", rows=({"rate": "19"},), line_net="11.90"):
	"""A receipt of a domestic seller in EUR that prints its gross total and the rate of 19 % alone."""
	value = document((line_net,), seller__country="DE")
	value["vat_breakdown"] = [
		{"category": "", "rate": "", "taxable_amount": "", "tax_amount": "", "exemption_reason": "", **row}
		for row in rows
	]
	value["totals"] = schema.complete({})["totals"] | {"total_gross": gross}
	return value


class SmallAmountTest(TestCase):
	def test_the_net_and_the_vat_are_worked_out_from_the_gross_total_and_named(self):
		result = settle_pair(small_receipt(), small_receipt())
		self.assertEqual(result.state, State.WITHOUT_LINES, result.reason)
		self.assertEqual(result.reason, Reason(c.LINES_CHECKS_FAILED, "lines_differ_from_total_net"))
		totals = result.structure["totals"]
		self.assertEqual(
			(totals["total_net"], totals["total_vat"], totals["total_gross"]), ("10.00", "1.90", "11.90")
		)
		row = result.structure["vat_breakdown"][0]
		self.assertEqual((row["rate"], row["taxable_amount"], row["tax_amount"]), ("19", "10.00", "1.90"))
		self.assertEqual(result.rate_lines, (c.RateLine("", "19", "10.00", "1.90"),))
		self.assertEqual(
			result.overrides,
			{
				"totals.total_net": c.FROM_GROSS,
				"totals.total_vat": c.FROM_GROSS,
				"vat_breakdown": c.FROM_GROSS,
			},
		)

	def test_the_vat_is_rounded_to_the_cent_and_the_net_is_the_rest(self):
		for gross, rate, vat, net in (
			("10.00", "19", "1.60", "8.40"),
			("10.00", "7", "0.65", "9.35"),
			("250.00", "19", "39.92", "210.08"),
			("0.99", "19", "0.16", "0.83"),
		):
			with self.subTest(gross=gross, rate=rate):
				value = small_receipt(gross, ({"rate": rate},), net)
				value["lines"][0]["vat_rate"] = rate
				result = settle_pair(value, copy.deepcopy(value))
				self.assertEqual(result.state, State.SETTLED, result.reason)
				totals = result.structure["totals"]
				self.assertEqual((totals["total_vat"], totals["total_net"]), (vat, net))

	def test_a_rate_the_lines_alone_print_gets_its_row(self):
		value = small_receipt(rows=())
		result = settle_pair(value, copy.deepcopy(value))
		self.assertEqual(result.structure["vat_breakdown"][0]["rate"], "19")
		self.assertEqual(result.structure["vat_breakdown"][0]["tax_amount"], "1.90")

	def test_a_credit_note_keeps_the_sign_it_prints(self):
		value = small_receipt("-11.90", line_net="-11.90")
		value["document"]["type"] = "credit_note"
		result = settle_pair(value, copy.deepcopy(value))
		totals = result.structure["totals"]
		self.assertEqual((totals["total_net"], totals["total_vat"]), ("-10.00", "-1.90"))

	def test_readings_that_differ_in_the_rate_or_the_gross_total_disagree(self):
		other = small_receipt(rows=({"rate": "7"},))
		other["lines"][0]["vat_rate"] = "7"
		self.assertEqual(settle_pair(small_receipt(), other).reason.code, c.READINGS_DISAGREE)
		self.assertEqual(
			settle_pair(small_receipt(), small_receipt("11.80")).reason.code, c.READINGS_DISAGREE
		)

	def test_above_the_limit_or_of_a_foreign_seller_nothing_changes(self):
		above = small_receipt("250.01", line_net="250.01")
		foreign = small_receipt()
		foreign["seller"]["country"] = "AT"
		for value in (above, foreign):
			result = settle_pair(value, copy.deepcopy(value))
			self.assertEqual(result.reason.code, c.READINGS_UNUSABLE)


def read_twice(one=None, other=None, labels=("pages", "pages_again")):
	"""The consensus of a document without a text layer, read twice from its page images."""
	one = document() if one is None else one
	other = copy.deepcopy(one) if other is None else other
	return c.settle_document([c.given_of(labels[0], one), c.given_of(labels[1], other)], REFERENCE)


class ImagesAloneTest(TestCase):
	def test_two_page_readings_that_agree_settle_the_document_read_from_the_images_alone(self):
		for labels in (("pages", "pages_again"), ("pages#1", "pages#2")):
			with self.subTest(labels=labels):
				result = read_twice(labels=labels)
				self.assertEqual(result.state, State.SETTLED, result.reason)
				self.assertEqual(result.data_source, c.PAGE_IMAGES)
				self.assertEqual(c.kind_of("pages_again"), c.PAGES_AGAIN)

	def test_a_document_with_a_text_reading_is_read_as_before(self):
		self.assertEqual(settle_pair().data_source, c.READINGS)

	def test_one_page_reading_alone_is_no_consensus(self):
		result = c.settle_document([c.given_of("pages", document())], REFERENCE)
		self.assertEqual(result.reason, Reason(c.READING_KIND_MISSING, "text"))

	def test_a_strict_value_only_one_page_reading_gives_is_not_confirmed(self):
		other = document(("300.00",), document__number="")
		result = read_twice(document(("300.00",)), other)
		self.assertEqual(result.reason, Reason(c.CORE_FIELD_WEAK, "document.number"))

	def test_page_readings_that_contradict_each_other_hold_the_document(self):
		result = read_twice(document(), document(document__number="RE-2026-0043"))
		self.assertEqual(result.reason, Reason(c.READINGS_DISAGREE, "pages vs pages_again: document.number"))

	def test_a_page_reading_that_fails_its_checks_leaves_the_other_alone(self):
		wrong = document()
		wrong["totals"]["total_gross"] = "121.00"
		result = read_twice(document(), wrong)
		self.assertEqual(result.reason, Reason(c.READING_KIND_MISSING, "pages_again"))
		result = read_twice(wrong, document(), labels=("pages#1", "pages#2"))
		self.assertEqual(result.reason, Reason(c.READING_KIND_MISSING, "pages#1"))

	def test_what_one_page_reading_alone_gives_follows_the_rules_of_two_kinds(self):
		result = read_twice(document(totals__amount_due="119.00"), document())
		self.assertEqual(result.state, State.SETTLED, result.reason)
		self.assertIn(c.Observation(c.VALUE_DROPPED, "totals.amount_due"), result.observations)
		other = document()
		other["vat_breakdown"] = []
		result = read_twice(document(), other)
		self.assertIn(c.Observation(c.ROWS_FROM_ONE_KIND, "vat_breakdown"), result.observations)
		result = read_twice(receipt(), receipt())
		self.assertEqual(result.overrides["totals.total_net"], c.NO_VAT_PRINTED)

	def test_lines_and_accounts_need_both_page_readings(self):
		bare = document()
		bare["lines"] = []
		result = read_twice(document(), bare)
		self.assertEqual(result.reason, Reason(c.LINES_NOT_CONFIRMED))
		one = document()
		one["payment"]["accounts"] = [{"iban": "DE04123456780000000041", "role": "payee"}]
		result = read_twice(one, document())
		self.assertEqual(result.structure["payment"]["accounts"], [])
		self.assertIn(c.Observation(c.ACCOUNT_UNCONFIRMED, "payment.accounts"), result.observations)


class SmallAmountWithoutNumberTest(TestCase):
	"""An invoice of a small amount needs no number (§ 33 UStDV): a till receipt of a domestic seller in EUR up to 250."""

	def test_no_number_does_not_stop_the_consensus(self):
		for kind in ("receipt", "invoice"):
			with self.subTest(kind=kind):
				value = document(document__number="", document__type=kind)
				result = settle_pair(value, copy.deepcopy(value))
				self.assertEqual(result.state, State.SETTLED, result.reason)
				self.assertEqual(result.structure["document"]["number"], "")
				self.assertEqual(result.observations, ())

	def test_a_number_one_kind_of_reading_gives_is_left_out_and_observed(self):
		result = settle_pair(document(), document(document__number=""))
		self.assertEqual(result.state, State.SETTLED, result.reason)
		self.assertEqual(result.structure["document"]["number"], "")
		self.assertEqual(result.observations, (c.Observation(c.VALUE_DROPPED, "document.number"),))

	def test_a_number_both_kinds_give_is_kept(self):
		result = settle_pair()
		self.assertEqual(result.structure["document"]["number"], "RE-2026-0042")

	def test_anything_else_without_a_number_is_held_as_before(self):
		cases = {
			"above the limit": {"nets": ("210.09",)},
			"a foreign seller": {"seller__country": "AT", "seller__vat_id": "ATU12345678"},
			"another currency": {"document__currency": "USD"},
			"a credit note": {"document__type": "credit_note"},
		}
		for name, changes in cases.items():
			with self.subTest(name):
				missing = document(document__number="", **changes)
				self.assertEqual(
					settle_pair(missing, copy.deepcopy(missing)).reason,
					Reason(c.CORE_FIELD_MISSING, "document.number"),
				)
				weak = document(document__number="", **changes)
				self.assertEqual(
					settle_pair(document(**changes), weak).reason,
					Reason(c.CORE_FIELD_WEAK, "document.number"),
				)
