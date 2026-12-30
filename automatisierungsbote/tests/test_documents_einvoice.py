"""An e-invoice of EN 16931 read into the structure of a document."""

import io
import json
import tomllib
import zlib
from importlib import metadata
from pathlib import Path
from unittest import TestCase

from pypdf import PdfReader

from automatisierungsbote.packs.documents import einvoice
from automatisierungsbote.tests import documents_files as files


def deflated_pdf(*embedded: tuple[str, bytes]) -> bytes:
	"""A PDF that carries the files deflated, so that it weighs far less than they inflate to."""
	objects = {
		1: b"<< /Type /Catalog /Pages 2 0 R /Names 3 0 R >>",
		2: b"<< /Type /Pages /Kids [] /Count 0 >>",
	}
	entries = []
	for index, (name, content) in enumerate(embedded):
		number = 10 + 2 * index
		body = zlib.compress(content, 9)
		objects[number] = (
			b"<< /Type /EmbeddedFile /Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream"
			% (len(body), body)
		)
		objects[number + 1] = f"<< /Type /Filespec /F ({name}) /EF << /F {number} 0 R >> >>".encode()
		entries.append(f"({name}) {number + 1} 0 R")
	objects[3] = ("<< /EmbeddedFiles << /Names [" + " ".join(entries) + "] >> >>").encode()
	out = bytearray(b"%PDF-1.7\n")
	offsets = {}
	for number in sorted(objects):
		offsets[number] = len(out)
		out += b"%d 0 obj\n%s\nendobj\n" % (number, objects[number])
	start, size = len(out), max(objects) + 1
	out += b"xref\n0 %d\n0000000000 65535 f \n" % size
	for number in range(1, size):
		out += (b"%010d 00000 n \n" % offsets[number]) if number in offsets else b"0000000000 65535 f \n"
	out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, start)
	return bytes(out)


def data(content: bytes) -> dict:
	result = einvoice.read(content)
	assert result.data is not None, result.reason
	return result.data


class TestStructure(TestCase):
	def test_complete_fills_what_is_missing_and_drops_what_is_unknown(self):
		structure = einvoice.complete({"document": {"number": 7, "unknown": "x"}, "unknown": [1]})
		self.assertEqual(structure["document"]["number"], "7")
		self.assertEqual(structure["document"]["currency"], "")
		self.assertEqual(structure["document"]["notes"], [])
		self.assertEqual(structure["payment"]["accounts"], [])
		self.assertEqual(structure["lines"], [])
		self.assertNotIn("unknown", structure)
		self.assertNotIn("unknown", structure["document"])
		self.assertEqual(structure["addressee"], {"kind": "", "name_as_printed": "", "evidence": ""})

	def test_complete_keeps_the_items_of_a_list(self):
		structure = einvoice.complete(
			{"lines": [{"position": "1", "extra": "x"}], "payment": {"accounts": [{}]}}
		)
		self.assertEqual(structure["lines"][0]["position"], "1")
		self.assertEqual(structure["lines"][0]["unit"], "")
		self.assertNotIn("extra", structure["lines"][0])
		self.assertEqual(structure["payment"]["accounts"][0]["iban"], "")

	def test_complete_of_nothing_is_the_empty_structure(self):
		self.assertEqual(einvoice.complete(), einvoice.complete(None))
		self.assertEqual(set(einvoice.complete()), set(einvoice.SECTIONS) | set(einvoice.LISTS))

	def test_unit_codes_of_a_piece_are_one_group(self):
		for code in ("C62", "h87", " EA ", "NAR", "XPP"):
			self.assertEqual(einvoice.unit_group(code), "C62")
		self.assertEqual(einvoice.unit_group("hur"), "HUR")


class TestCrossIndustryInvoice(TestCase):
	def setUp(self):
		self.result = data(files.cii())

	def test_the_document(self):
		self.assertEqual(
			self.result["document"],
			{
				"number": "RE-2026-0042",
				"issue_date": "2026-01-15",
				"type": "invoice",
				"currency": "EUR",
				"buyer_reference": "04011000-12345-67",
				"order_reference": "B-77",
				"contract_reference": "V-5",
				"preceding_invoice_number": "RE-2025-0007",
				"preceding_invoice_date": "2025-12-10",
				"delivery_date": "2026-01-10",
				"period_start": "2026-01-01",
				"period_end": "2026-01-31",
				"notes": [{"text": "Vielen Dank"}],
			},
		)

	def test_the_seller(self):
		self.assertEqual(
			self.result["seller"],
			{
				"name": "Beispiel Handel GmbH",
				"trading_name": "Beispiel Shop",
				"street": "Musterstrasse 1",
				"address_line_2": "Hinterhaus 3. Etage",
				"postcode": "10115",
				"city": "Berlin",
				"country": "DE",
				"vat_id": "DE123456789",
				"tax_number": "30/123/45678",
				"registration": "HRB 12345",
				"contact_name": "Erika Muster",
				"email": "rechnung@example.com",
				"phone": "+49 30 1234567",
			},
		)

	def test_the_buyer_the_payee_and_the_delivery(self):
		self.assertEqual(
			self.result["buyer"],
			{
				"name": "Test Einkauf GmbH",
				"street": "Beispielweg 2",
				"address_line_2": "",
				"postcode": "80331",
				"city": "Muenchen",
				"country": "DE",
				"vat_id": "DE987654321",
				"customer_number": "K-4711",
			},
		)
		self.assertEqual(self.result["payee"], {"name": "Inkasso Beispiel GmbH", "identifier": "P-9"})
		self.assertEqual(self.result["delivery"]["name"], "Lager Nord")
		self.assertEqual(self.result["delivery"]["city"], "Hamburg")

	def test_the_addressee_is_left_to_the_reading(self):
		self.assertEqual(self.result["addressee"], {"kind": "", "name_as_printed": "", "evidence": ""})
		self.assertEqual(self.result["uncertain"], [])

	def test_the_payee_accounts_without_the_debited_account(self):
		payment = data(files.cii(means="59", debited=files.BUYER_IBAN))["payment"]
		self.assertEqual(
			payment["accounts"],
			[
				{
					"iban": files.SELLER_IBAN,
					"bic": "TESTDEFFXXX",
					"account_holder": "Beispiel Handel GmbH",
					"bank_name": "Testbank",
					"role": "",
				},
				{"iban": "0012345678", "bic": "", "account_holder": "", "bank_name": "", "role": ""},
			],
		)
		self.assertEqual(payment["debited_iban"], files.BUYER_IBAN)
		self.assertNotIn(files.BUYER_IBAN, [account["iban"] for account in payment["accounts"]])
		self.assertEqual(payment["means"], "direct_debit")
		self.assertEqual(payment["status"], "debit_announced")

	def test_the_payment(self):
		self.assertEqual(
			self.result["payment"],
			{
				"means": "transfer",
				"status": "",
				"status_text": "",
				"accounts": self.result["payment"]["accounts"],
				"mandate_reference": "M-001",
				"creditor_identifier": "DE98ZZZ09999999999",
				"debited_iban": "",
				"payment_reference": "RE-2026-0042",
				"terms_text": "Zahlbar in 14 Tagen #SKONTO#TAGE=8#PROZENT=2,00#",
				"due_date": "2026-01-29",
				"discount_percent": "2.00",
				"discount_days": "8",
				"discount_amount": "",
				"discount_date": "",
			},
		)
		self.assertEqual(len(self.result["payment"]["accounts"]), 2)

	def test_the_totals(self):
		self.assertEqual(
			self.result["totals"],
			{
				"sum_of_line_net": "100.00",
				"allowances": "0.00",
				"charges": "0.00",
				"total_net": "100.00",
				"total_vat": "19.00",
				"total_gross": "119.00",
				"prepaid": "0.00",
				"rounding": "0.00",
				"amount_due": "119.00",
			},
		)

	def test_the_vat_rows_are_those_of_the_vat_only(self):
		self.assertEqual(
			self.result["vat_breakdown"],
			[
				{
					"category": "standard",
					"rate": "19.00",
					"taxable_amount": "100.00",
					"tax_amount": "19.00",
					"exemption_reason": "",
				}
			],
		)

	def test_a_vat_row_without_a_type_is_vat(self):
		extra = (
			"<ram:ApplicableTradeTax><ram:CalculatedAmount>0</ram:CalculatedAmount>"
			"<ram:BasisAmount>10</ram:BasisAmount><ram:CategoryCode>AE</ram:CategoryCode>"
			"<ram:ExemptionReason>Reverse charge</ram:ExemptionReason></ram:ApplicableTradeTax>"
		)
		rows = data(files.cii(extra_tax=extra))["vat_breakdown"]
		self.assertEqual([row["category"] for row in rows], ["standard", "reverse_charge"])
		self.assertEqual(rows[1]["exemption_reason"], "Reverse charge")

	def test_the_lines(self):
		first, second = self.result["lines"]
		self.assertEqual(
			first,
			{
				"position": "1",
				"item_name": "Beratung",
				"description": "Stunden im Januar",
				"seller_item_number": "A-100",
				"quantity": "2",
				"unit": "HUR",
				"unit_net_price": "50.00",
				"allowance_amount": "6.00",
				"charge_amount": "6.00",
				"line_net_amount": "100.00",
				"vat_rate": "19.00",
				"vat_category": "standard",
				"period_start": "2026-01-01",
				"period_end": "2026-01-31",
				"order_line_reference": "10",
			},
		)
		self.assertEqual(second["item_name"], "Anfahrt")
		self.assertEqual(second["quantity"], "")
		self.assertEqual(second["unit"], "")
		self.assertEqual(second["allowance_amount"], "")

	def test_the_meta_data(self):
		self.assertEqual(
			self.result["_meta"],
			{
				"syntax": "CII",
				"type_code": "380",
				"means_codes": ["58", "58", "58"],
				"means_undefined": False,
			},
		)

	def test_the_namespace_prefix_does_not_matter(self):
		self.assertEqual(data(files.cii(prefix="x")), self.result)

	def test_a_credit_note_and_the_other_type_codes(self):
		self.assertEqual(data(files.cii(type_code="381"))["document"]["type"], "credit_note")
		self.assertEqual(data(files.cii(type_code="999"))["document"]["type"], "other")
		self.assertEqual(data(files.cii(type_code=""))["document"]["type"], "")

	def test_means_that_say_nothing(self):
		result = data(files.cii(means="ZZZ"))
		self.assertEqual(result["payment"]["means"], "")
		self.assertTrue(result["_meta"]["means_undefined"])

	def test_a_paid_invoice(self):
		payment = data(files.cii(prepaid="119.00", due="0.00"))["payment"]
		self.assertEqual(payment["status"], "paid")

	def test_an_invoice_with_nothing_due_and_nothing_paid_is_not_paid(self):
		self.assertEqual(data(files.cii(prepaid="0", due="0.00"))["payment"]["status"], "")
		self.assertEqual(data(files.cii(prepaid="", due="0.00"))["payment"]["status"], "")
		self.assertEqual(data(files.cii(prepaid="50", due=""))["payment"]["status"], "")

	def test_amounts_that_are_no_numbers_are_empty(self):
		for text in ("abc", "NaN", "Infinity", ""):
			self.assertEqual(data(files.cii(due=text))["totals"]["amount_due"], "", text)

	def test_amounts_keep_their_sign(self):
		self.assertEqual(data(files.cii(due="-5.50"))["totals"]["amount_due"], "-5.50")

	def test_terms_without_a_discount(self):
		payment = data(files.cii(terms="Zahlbar sofort"))["payment"]
		self.assertEqual((payment["discount_days"], payment["discount_percent"]), ("", ""))


class TestUniversalBusinessLanguage(TestCase):
	def setUp(self):
		self.result = data(files.ubl())

	def test_the_document(self):
		self.assertEqual(
			self.result["document"],
			{
				"number": "GS-77",
				"issue_date": "2026-02-03",
				"type": "invoice",
				"currency": "EUR",
				"buyer_reference": "LW-1",
				"order_reference": "B-78",
				"contract_reference": "V-6",
				"preceding_invoice_number": "RE-2025-0007",
				"preceding_invoice_date": "2025-12-10",
				"delivery_date": "2026-01-10",
				"period_start": "2026-01-01",
				"period_end": "2026-01-31",
				"notes": [{"text": "Gutschrift zur Rechnung"}],
			},
		)

	def test_the_parties(self):
		seller = self.result["seller"]
		self.assertEqual(seller["name"], "Beispiel Handel GmbH")
		self.assertEqual(seller["trading_name"], "Beispiel Shop")
		self.assertEqual(seller["address_line_2"], "Hinterhaus 3. Etage")
		self.assertEqual((seller["vat_id"], seller["tax_number"]), ("DE123456789", "30/123/45678"))
		self.assertEqual(seller["registration"], "HRB 12345")
		self.assertEqual(seller["contact_name"], "Erika Muster")
		self.assertEqual(self.result["buyer"]["customer_number"], "K-4711")
		self.assertEqual(self.result["buyer"]["name"], "Test Einkauf GmbH")
		self.assertEqual(self.result["payee"], {"name": "Inkasso Beispiel GmbH", "identifier": "P-9"})
		self.assertEqual(
			self.result["delivery"],
			{
				"name": "Lager Nord",
				"street": "Lagerweg 3",
				"address_line_2": "Tor 4",
				"postcode": "20095",
				"city": "Hamburg",
				"country": "DE",
			},
		)

	def test_a_trading_name_equal_to_the_legal_name_is_none(self):
		self.assertEqual(data(files.ubl(same_names=True))["seller"]["trading_name"], "")

	def test_the_payment(self):
		payment = self.result["payment"]
		self.assertEqual(
			payment["accounts"],
			[
				{
					"iban": files.SELLER_IBAN,
					"bic": "TESTDEFFXXX",
					"account_holder": "Beispiel Handel GmbH",
					"bank_name": "",
					"role": "",
				}
			],
		)
		self.assertEqual(payment["means"], "transfer")
		self.assertEqual(payment["mandate_reference"], "M-002")
		self.assertEqual(payment["debited_iban"], files.BUYER_IBAN)
		self.assertEqual(payment["creditor_identifier"], "DE98ZZZ09999999999")
		self.assertEqual(payment["payment_reference"], "GS-77")
		self.assertEqual(payment["due_date"], "2026-02-17")
		self.assertEqual((payment["discount_days"], payment["discount_percent"]), ("8", "2.00"))
		self.assertEqual(payment["status"], "")

	def test_the_due_date_of_the_payment_means(self):
		xml = files.ubl().replace(b"<cbc:DueDate>2026-02-17</cbc:DueDate>", b"")
		xml = xml.replace(
			b"<cbc:PaymentID>", b"<cbc:PaymentDueDate>2026-03-01</cbc:PaymentDueDate><cbc:PaymentID>"
		)
		self.assertEqual(data(xml)["payment"]["due_date"], "2026-03-01")

	def test_the_totals(self):
		self.assertEqual(
			self.result["totals"],
			{
				"sum_of_line_net": "100.00",
				"allowances": "1.00",
				"charges": "2.00",
				"total_net": "100.00",
				"total_vat": "19.00",
				"total_gross": "119.00",
				"prepaid": "0.00",
				"rounding": "0.00",
				"amount_due": "119.00",
			},
		)

	def test_the_vat_rows_and_the_lines(self):
		self.assertEqual(
			self.result["vat_breakdown"],
			[
				{
					"category": "standard",
					"rate": "19",
					"taxable_amount": "100.00",
					"tax_amount": "19.00",
					"exemption_reason": "none",
				}
			],
		)
		self.assertEqual(
			self.result["lines"],
			[
				{
					"position": "1",
					"item_name": "Beratung",
					"description": "Stunden im Januar",
					"seller_item_number": "A-100",
					"quantity": "2",
					"unit": "C62",
					"unit_net_price": "50.00",
					"allowance_amount": "3.00",
					"charge_amount": "4.00",
					"line_net_amount": "100.00",
					"vat_rate": "19",
					"vat_category": "standard",
					"period_start": "2026-01-01",
					"period_end": "2026-01-31",
					"order_line_reference": "10",
				}
			],
		)

	def test_the_meta_data(self):
		self.assertEqual(
			self.result["_meta"],
			{"syntax": "UBL", "type_code": "380", "means_codes": ["58", "58"], "means_undefined": False},
		)

	def test_a_credit_note(self):
		result = data(files.ubl(credit=True, type_code="381"))
		self.assertEqual(result["document"]["type"], "credit_note")
		self.assertEqual(result["lines"][0]["quantity"], "2")
		self.assertEqual(result["_meta"]["type_code"], "381")

	def test_a_credit_note_without_a_type_code_is_a_credit_note(self):
		self.assertEqual(data(files.ubl(credit=True, type_code=""))["document"]["type"], "credit_note")

	def test_an_invoice_without_a_type_code_has_no_type(self):
		self.assertEqual(data(files.ubl(type_code=""))["document"]["type"], "")
		self.assertEqual(data(files.ubl(type_code="12"))["document"]["type"], "other")

	def test_a_direct_debit_and_a_paid_invoice(self):
		self.assertEqual(data(files.ubl(means="49"))["payment"]["status"], "debit_announced")
		self.assertEqual(data(files.ubl(prepaid="119", due="0"))["payment"]["status"], "paid")

	def test_means_that_say_nothing(self):
		self.assertTrue(data(files.ubl(means="1"))["_meta"]["means_undefined"])

	def test_terms_without_a_discount(self):
		self.assertEqual(data(files.ubl(terms="sofort"))["payment"]["discount_days"], "")


class TestDates(TestCase):
	def test_the_forms_of_a_date(self):
		for text, expected in (
			("20260115", "2026-01-15"),
			("2026-01-15", "2026-01-15"),
			("2026-01-15Z", "2026-01-15"),
			("2026-01-15+01:00", "2026-01-15"),
			("2026-01-15T10:00:00", "2026-01-15"),
			(" 20260115 ", "2026-01-15"),
			("2026-02-30", ""),
			("15.01.2026", ""),
			("", ""),
		):
			xml = files.cii().replace(b"20260115", text.encode())
			self.assertEqual(data(xml)["document"]["issue_date"], expected, text)


class TestRefusals(TestCase):
	def test_a_document_type_declaration_is_refused(self):
		xml = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]>' + files.cii().split(b"?>", 1)[1]
		self.assertEqual(einvoice.read(xml), (None, einvoice.DOCTYPE))

	def test_a_byte_order_mark_is_allowed(self):
		self.assertIsNotNone(einvoice.read(b"\xef\xbb\xbf" + files.cii()).data)

	def test_blanks_before_the_root_are_allowed(self):
		self.assertIsNotNone(einvoice.read(b"\n  " + files.cii().split(b"?>", 1)[1]).data)

	def test_xml_that_is_not_well_formed(self):
		self.assertEqual(einvoice.read(b"<a><b></a>"), (None, einvoice.NOT_XML))
		self.assertEqual(einvoice.read(b"<a>"), (None, einvoice.NOT_XML))

	def test_xml_that_is_no_invoice(self):
		self.assertEqual(einvoice.read(b"<order><id>1</id></order>"), (None, einvoice.NOT_AN_EINVOICE))

	def test_bytes_that_are_neither_xml_nor_pdf(self):
		self.assertEqual(einvoice.read(b"hello"), (None, einvoice.NOT_XML))
		self.assertEqual(einvoice.read(b""), (None, einvoice.NOT_XML))

	def test_a_file_above_the_limit(self):
		self.assertEqual(einvoice.read(files.cii() + b" " * einvoice.MAX_BYTES), (None, einvoice.TOO_LARGE))

	def test_something_that_is_no_bytes(self):
		self.assertEqual(einvoice.read("<a/>"), (None, einvoice.TOO_LARGE))


class TestEmbeddedInvoice(TestCase):
	def test_the_xml_inside_a_pdf(self):
		pdf = files.with_files(files.pdf(["Rechnung"]), {"factur-x.xml": files.cii()})
		result = data(pdf)
		self.assertEqual(result["document"]["number"], "RE-2026-0042")
		self.assertEqual(result["_meta"]["attachment"], "factur-x.xml")

	def test_a_ubl_invoice_inside_a_pdf(self):
		pdf = files.with_files(files.pdf(["Rechnung"]), {"invoice.XML": files.ubl()})
		self.assertEqual(data(pdf)["_meta"]["syntax"], "UBL")

	def test_a_pdf_with_a_restricting_password_is_read(self):
		pdf = files.restricted(files.with_files(files.pdf(["Rechnung"]), {"factur-x.xml": files.cii()}))
		self.assertEqual(data(pdf)["document"]["number"], "RE-2026-0042")

	def test_a_file_encrypted_with_an_owner_password_only_is_read(self):
		pdf = files.owner_locked(files.with_files(files.pdf(["Rechnung"]), {"factur-x.xml": files.cii()}))
		self.assertEqual(data(pdf)["document"]["number"], "RE-2026-0042")

	def test_an_xml_that_only_the_name_tree_lists_is_found(self):
		pdf = files.with_files(files.pdf(["Rechnung"]), {"factur-x.xml": files.cii()})
		root = PdfReader(io.BytesIO(pdf)).trailer["/Root"]
		self.assertIn("/EmbeddedFiles", root["/Names"])
		self.assertNotIn("/Annots", root["/Pages"]["/Kids"][0].get_object())
		self.assertEqual(data(pdf)["_meta"]["attachment"], "factur-x.xml")

	def test_the_names_of_the_hybrid_formats_come_first(self):
		pdf = files.with_files(
			files.pdf(["Rechnung"]),
			{"a-other.xml": files.ubl(), "dir/XRechnung.xml": files.cii(), "factur-x.xml": files.ubl()},
		)
		self.assertEqual(data(pdf)["_meta"]["attachment"], "factur-x.xml")

	def test_a_file_that_is_no_invoice_is_passed_over(self):
		pdf = files.with_files(
			files.pdf(["Rechnung"]), {"factur-x.xml": b"<order/>", "notes.txt": b"x", "z.xml": files.cii()}
		)
		self.assertEqual(data(pdf)["_meta"]["attachment"], "z.xml")

	def test_a_document_type_declaration_in_the_embedded_file_is_refused(self):
		bad = b'<!DOCTYPE x [<!ENTITY a "b">]>' + files.cii()
		pdf = files.with_files(files.pdf(["Rechnung"]), {"factur-x.xml": bad, "b.xml": b"<order/>"})
		self.assertEqual(einvoice.read(pdf), (None, einvoice.DOCTYPE))

	def test_an_embedded_file_above_the_limit(self):
		oversized = b"<a>" + b" " * einvoice.MAX_BYTES + b"</a>"
		self.assertEqual(einvoice.read(deflated_pdf(("factur-x.xml", oversized))), (None, einvoice.TOO_LARGE))
		pdf = deflated_pdf(("factur-x.xml", oversized), ("z.xml", files.cii()))
		self.assertEqual(data(pdf)["_meta"]["attachment"], "z.xml")

	def test_only_so_many_embedded_files_are_looked_at(self):
		many = {f"{number:02d}.xml": b"<order/>" for number in range(einvoice.MAX_EMBEDDED)}
		many["zz.xml"] = files.cii()
		pdf = files.with_files(files.pdf(["Rechnung"]), many)
		self.assertEqual(einvoice.read(pdf), (None, einvoice.NOT_AN_EINVOICE))

	def test_a_pdf_without_an_embedded_xml(self):
		self.assertEqual(einvoice.read(files.pdf(["Rechnung"])), (None, einvoice.NO_EMBEDDED_XML))
		pdf = files.with_files(files.pdf(["Rechnung"]), {"notes.txt": b"x"})
		self.assertEqual(einvoice.read(pdf), (None, einvoice.NO_EMBEDDED_XML))

	def test_a_pdf_that_needs_a_password(self):
		pdf = files.locked(files.with_files(files.pdf(["x"]), {"factur-x.xml": files.cii()}), "secret")
		self.assertEqual(einvoice.read(pdf), (None, einvoice.ENCRYPTED_PDF))

	def test_a_damaged_pdf(self):
		self.assertEqual(einvoice.read(b"%PDF-1.4\nnot a document"), (None, einvoice.UNREADABLE_PDF))


class DeclarationTest(TestCase):
	"""The reader is declared at one commit, equal in pyproject.toml and requirements-dev.txt, and the tests run
	against that commit."""

	def test_the_reader_is_declared_at_the_commit_the_tests_use(self):
		root = Path(__file__).resolve().parents[2]
		declared = [
			line
			for line in tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"][
				"dependencies"
			]
			if line.startswith("einvoice-parser")
		]
		pinned = [
			line.strip()
			for line in (root / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
			if line.startswith("einvoice-parser")
		]
		self.assertEqual(len(declared), 1)
		self.assertEqual(pinned, declared)
		url, commit = declared[0].removeprefix("einvoice-parser @ git+").rsplit("@", 1)
		installed = json.loads(metadata.distribution("einvoice-parser").read_text("direct_url.json"))
		self.assertEqual((installed["url"], installed["vcs_info"]["commit_id"]), (url, commit))
