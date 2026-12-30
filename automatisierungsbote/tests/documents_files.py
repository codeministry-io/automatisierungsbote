"""Invented documents for the tests of the document modules: PDFs built from bytes, PDFs with embedded files,
and an invoice in the two syntaxes of EN 16931. Every name, number and account is made up."""

import io
import math

from pypdf import PdfWriter

SELLER_IBAN = "DE31123456780000000040"
BUYER_IBAN = "DE04123456780000000041"


def _escape(text: str) -> str:
	return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


Cell = tuple[int, int, str] | tuple[int, int, str, int]


def _content(page: str | list[Cell]) -> bytes:
	"""The content stream of a page: one text, or cells placed at (x, y) and rotated by an angle in degrees."""
	if isinstance(page, str):
		return f"BT /F1 12 Tf 72 700 Td ({_escape(page)}) Tj ET".encode() if page else b""
	parts = []
	for x, y, text, *angle in page:
		radians = math.radians(angle[0] if angle else 0)
		cos, sin = round(math.cos(radians), 6), round(math.sin(radians), 6)
		parts.append(f"BT /F1 12 Tf {cos} {sin} {-sin} {cos} {x} {y} Tm ({_escape(text)}) Tj ET")
	return "\n".join(parts).encode()


def pdf(pages: list[str | list[Cell]], size: tuple[int, int] = (595, 842)) -> bytes:
	"""A PDF with one page per text or per list of cells; an empty text is a page without a text layer."""
	objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
	kids = []
	for number, text in enumerate(pages):
		page_id, stream_id = 4 + 2 * number, 5 + 2 * number
		kids.append(f"{page_id} 0 R")
		stream = _content(text)
		objects.append(
			f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] /Contents {stream_id} 0 R "
			f"/Resources << /Font << /F1 3 0 R >> >> >>".encode()
		)
		objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
	objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode()
	objects.insert(2, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
	out = bytearray(b"%PDF-1.4\n")
	offsets = []
	for number, body in enumerate(objects, start=1):
		offsets.append(len(out))
		out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
	start = len(out)
	out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
	for offset in offsets:
		out += b"%010d 00000 n \n" % offset
	out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
	return bytes(out)


def with_files(document: bytes, files: dict[str, bytes]) -> bytes:
	"""The PDF with the files embedded under their names."""
	writer = PdfWriter(clone_from=io.BytesIO(document))
	for name, data in files.items():
		writer.add_attachment(name, data)
	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


def locked(document: bytes, user_password: str) -> bytes:
	"""The PDF protected by a password that is needed to open it."""
	writer = PdfWriter(clone_from=io.BytesIO(document))
	writer.encrypt(user_password, "owner-secret", algorithm="RC4-128")
	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


def owner_locked(document: bytes) -> bytes:
	"""The PDF that anybody can open, encrypted with AES-256 and an owner password only."""
	writer = PdfWriter(clone_from=io.BytesIO(document))
	writer.encrypt("", "owner-secret", algorithm="AES-256")
	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


def restricted(document: bytes) -> bytes:
	"""The PDF that anybody can open but that restricts what a reader may do: an empty user password."""
	return locked(document, "")


CII_ROOT = (
	'<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" '
	'xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" '
	'xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">'
)


def cii(
	*,
	type_code: str = "380",
	means: str = "58",
	debited: str = "",
	terms: str = "Zahlbar in 14 Tagen #SKONTO#TAGE=8#PROZENT=2,00#",
	prepaid: str = "0.00",
	due: str = "119.00",
	extra_tax: str = "",
	prefix: str = "ram",
) -> bytes:
	"""An invoice of the Cross Industry Invoice syntax with two lines, one VAT row and one bank account."""
	debit = (
		f"<ram:PayerPartyDebtorFinancialAccount><ram:IBANID>{debited}</ram:IBANID>"
		"</ram:PayerPartyDebtorFinancialAccount>"
		if debited
		else ""
	)
	xml = f"""<?xml version="1.0" encoding="UTF-8"?>
{CII_ROOT}
<rsm:ExchangedDocument>
<ram:ID>RE-2026-0042</ram:ID>
<ram:TypeCode>{type_code}</ram:TypeCode>
<ram:IssueDateTime><udt:DateTimeString format="102">20260115</udt:DateTimeString></ram:IssueDateTime>
<ram:IncludedNote><ram:Content>Vielen Dank</ram:Content></ram:IncludedNote>
<ram:IncludedNote><ram:Content>  </ram:Content></ram:IncludedNote>
</rsm:ExchangedDocument>
<rsm:SupplyChainTradeTransaction>
<ram:IncludedSupplyChainTradeLineItem>
<ram:AssociatedDocumentLineDocument><ram:LineID>1</ram:LineID></ram:AssociatedDocumentLineDocument>
<ram:SpecifiedTradeProduct><ram:SellerAssignedID>A-100</ram:SellerAssignedID><ram:Name>Beratung</ram:Name>
<ram:Description>Stunden im Januar</ram:Description></ram:SpecifiedTradeProduct>
<ram:SpecifiedLineTradeAgreement>
<ram:BuyerOrderReferencedDocument><ram:LineID>10</ram:LineID></ram:BuyerOrderReferencedDocument>
<ram:NetPriceProductTradePrice><ram:ChargeAmount>50.00</ram:ChargeAmount></ram:NetPriceProductTradePrice>
</ram:SpecifiedLineTradeAgreement>
<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="HUR">2</ram:BilledQuantity>
</ram:SpecifiedLineTradeDelivery>
<ram:SpecifiedLineTradeSettlement>
<ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>S</ram:CategoryCode>
<ram:RateApplicablePercent>19.00</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:BillingSpecifiedPeriod>
<ram:StartDateTime><udt:DateTimeString format="102">20260101</udt:DateTimeString></ram:StartDateTime>
<ram:EndDateTime><udt:DateTimeString format="102">20260131</udt:DateTimeString></ram:EndDateTime>
</ram:BillingSpecifiedPeriod>
<ram:SpecifiedTradeAllowanceCharge><ram:ChargeIndicator><udt:Indicator>false</udt:Indicator>
</ram:ChargeIndicator><ram:ActualAmount>5.00</ram:ActualAmount></ram:SpecifiedTradeAllowanceCharge>
<ram:SpecifiedTradeAllowanceCharge><ram:ChargeIndicator><udt:Indicator>false</udt:Indicator>
</ram:ChargeIndicator><ram:ActualAmount>1.00</ram:ActualAmount></ram:SpecifiedTradeAllowanceCharge>
<ram:SpecifiedTradeAllowanceCharge><ram:ChargeIndicator><udt:Indicator>true</udt:Indicator>
</ram:ChargeIndicator><ram:ActualAmount>6.00</ram:ActualAmount></ram:SpecifiedTradeAllowanceCharge>
<ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>100.00</ram:LineTotalAmount>
</ram:SpecifiedTradeSettlementLineMonetarySummation>
</ram:SpecifiedLineTradeSettlement>
</ram:IncludedSupplyChainTradeLineItem>
<ram:IncludedSupplyChainTradeLineItem>
<ram:SpecifiedTradeProduct><ram:Name>Anfahrt</ram:Name></ram:SpecifiedTradeProduct>
<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity>abc</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
</ram:IncludedSupplyChainTradeLineItem>
<ram:ApplicableHeaderTradeAgreement>
<ram:BuyerReference>04011000-12345-67</ram:BuyerReference>
<ram:SellerTradeParty><ram:Name>Beispiel Handel GmbH</ram:Name>
<ram:SpecifiedLegalOrganization><ram:ID>HRB 12345</ram:ID>
<ram:TradingBusinessName>Beispiel Shop</ram:TradingBusinessName></ram:SpecifiedLegalOrganization>
<ram:DefinedTradeContact><ram:PersonName>Erika Muster</ram:PersonName>
<ram:TelephoneUniversalCommunication><ram:CompleteNumber>+49 30 1234567</ram:CompleteNumber>
</ram:TelephoneUniversalCommunication>
<ram:EmailURIUniversalCommunication><ram:URIID>rechnung@example.com</ram:URIID>
</ram:EmailURIUniversalCommunication></ram:DefinedTradeContact>
<ram:PostalTradeAddress><ram:PostcodeCode>10115</ram:PostcodeCode><ram:LineOne>Musterstrasse 1</ram:LineOne>
<ram:LineTwo>Hinterhaus</ram:LineTwo><ram:LineThree>3. Etage</ram:LineThree><ram:CityName>Berlin</ram:CityName>
<ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress>
<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">DE123456789</ram:ID></ram:SpecifiedTaxRegistration>
<ram:SpecifiedTaxRegistration><ram:ID schemeID="FC">30/123/45678</ram:ID></ram:SpecifiedTaxRegistration>
<ram:SpecifiedTaxRegistration><ram:ID schemeID="XX">ignored</ram:ID></ram:SpecifiedTaxRegistration>
</ram:SellerTradeParty>
<ram:BuyerTradeParty><ram:ID>K-4711</ram:ID><ram:Name>Test Einkauf GmbH</ram:Name>
<ram:PostalTradeAddress><ram:PostcodeCode>80331</ram:PostcodeCode><ram:LineOne>Beispielweg 2</ram:LineOne>
<ram:CityName>Muenchen</ram:CityName><ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress>
<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">DE987654321</ram:ID></ram:SpecifiedTaxRegistration>
</ram:BuyerTradeParty>
<ram:BuyerOrderReferencedDocument><ram:IssuerAssignedID>B-77</ram:IssuerAssignedID>
</ram:BuyerOrderReferencedDocument>
<ram:ContractReferencedDocument><ram:IssuerAssignedID>V-5</ram:IssuerAssignedID>
</ram:ContractReferencedDocument>
</ram:ApplicableHeaderTradeAgreement>
<ram:ApplicableHeaderTradeDelivery>
<ram:ShipToTradeParty><ram:Name>Lager Nord</ram:Name><ram:PostalTradeAddress>
<ram:PostcodeCode>20095</ram:PostcodeCode><ram:CityName>Hamburg</ram:CityName>
<ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress></ram:ShipToTradeParty>
<ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime>
<udt:DateTimeString format="102">20260110</udt:DateTimeString></ram:OccurrenceDateTime>
</ram:ActualDeliverySupplyChainEvent>
</ram:ApplicableHeaderTradeDelivery>
<ram:ApplicableHeaderTradeSettlement>
<ram:CreditorReferenceID>DE98ZZZ09999999999</ram:CreditorReferenceID>
<ram:PaymentReference>RE-2026-0042</ram:PaymentReference>
<ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
<ram:PayeeTradeParty><ram:ID>P-9</ram:ID><ram:Name>Inkasso Beispiel GmbH</ram:Name></ram:PayeeTradeParty>
<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>{means}</ram:TypeCode>
<ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{SELLER_IBAN}</ram:IBANID>
<ram:AccountName>Beispiel Handel GmbH</ram:AccountName></ram:PayeePartyCreditorFinancialAccount>
<ram:PayeeSpecifiedCreditorFinancialInstitution><ram:BICID>TESTDEFFXXX</ram:BICID>
<ram:Name>Testbank</ram:Name></ram:PayeeSpecifiedCreditorFinancialInstitution>
{debit}</ram:SpecifiedTradeSettlementPaymentMeans>
<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>{means}</ram:TypeCode>
<ram:PayeePartyCreditorFinancialAccount><ram:ProprietaryID>0012345678</ram:ProprietaryID>
</ram:PayeePartyCreditorFinancialAccount></ram:SpecifiedTradeSettlementPaymentMeans>
<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>{means}</ram:TypeCode>
</ram:SpecifiedTradeSettlementPaymentMeans>
<ram:ApplicableTradeTax><ram:CalculatedAmount>19.00</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode>
<ram:BasisAmount>100.00</ram:BasisAmount><ram:CategoryCode>S</ram:CategoryCode>
<ram:RateApplicablePercent>19.00</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:ApplicableTradeTax><ram:CalculatedAmount>0</ram:CalculatedAmount><ram:TypeCode>FRE</ram:TypeCode>
<ram:BasisAmount>0</ram:BasisAmount><ram:CategoryCode>S</ram:CategoryCode></ram:ApplicableTradeTax>
{extra_tax}
<ram:BillingSpecifiedPeriod>
<ram:StartDateTime><udt:DateTimeString format="102">20260101</udt:DateTimeString></ram:StartDateTime>
<ram:EndDateTime><udt:DateTimeString format="102">20260131</udt:DateTimeString></ram:EndDateTime>
</ram:BillingSpecifiedPeriod>
<ram:SpecifiedTradePaymentTerms><ram:Description>{terms}</ram:Description>
<ram:DueDateDateTime><udt:DateTimeString format="102">20260129</udt:DateTimeString></ram:DueDateDateTime>
<ram:DirectDebitMandateID>M-001</ram:DirectDebitMandateID></ram:SpecifiedTradePaymentTerms>
<ram:SpecifiedTradeSettlementHeaderMonetarySummation>
<ram:LineTotalAmount>100.00</ram:LineTotalAmount><ram:ChargeTotalAmount>0.00</ram:ChargeTotalAmount>
<ram:AllowanceTotalAmount>0.00</ram:AllowanceTotalAmount>
<ram:TaxBasisTotalAmount>100.00</ram:TaxBasisTotalAmount>
<ram:TaxTotalAmount currencyID="EUR">19.00</ram:TaxTotalAmount>
<ram:GrandTotalAmount>119.00</ram:GrandTotalAmount>
<ram:TotalPrepaidAmount>{prepaid}</ram:TotalPrepaidAmount><ram:RoundingAmount>0.00</ram:RoundingAmount>
<ram:DuePayableAmount>{due}</ram:DuePayableAmount>
</ram:SpecifiedTradeSettlementHeaderMonetarySummation>
<ram:InvoiceReferencedDocument><ram:IssuerAssignedID>RE-2025-0007</ram:IssuerAssignedID>
<ram:FormattedIssueDateTime><udt:DateTimeString format="102">20251210</udt:DateTimeString>
</ram:FormattedIssueDateTime></ram:InvoiceReferencedDocument>
</ram:ApplicableHeaderTradeSettlement>
</rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>"""
	return xml.replace("ram:", f"{prefix}:").replace("xmlns:ram", f"xmlns:{prefix}").encode()


UBL_NS = 'xmlns="urn:oasis:names:specification:ubl:schema:xsd:{kind}-2" '
UBL_NS += 'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
UBL_NS += 'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"'


def ubl(
	*,
	credit: bool = False,
	type_code: str = "380",
	means: str = "58",
	prepaid: str = "0.00",
	due: str = "119.00",
	terms: str = "Zahlbar in 14 Tagen #SKONTO#TAGE=8#PROZENT=2.00#",
	same_names: bool = False,
) -> bytes:
	"""An invoice or credit note of the UBL syntax with one line, one VAT row and one bank account."""
	kind = "CreditNote" if credit else "Invoice"
	quantity = "CreditedQuantity" if credit else "InvoicedQuantity"
	line = "CreditNoteLine" if credit else "InvoiceLine"
	code = f"<cbc:{kind}TypeCode>{type_code}</cbc:{kind}TypeCode>" if type_code else ""
	trading = "Beispiel Handel GmbH" if same_names else "Beispiel Shop"
	xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<{kind} {UBL_NS.format(kind=kind)}>
<cbc:ID>GS-77</cbc:ID><cbc:IssueDate>2026-02-03</cbc:IssueDate><cbc:DueDate>2026-02-17</cbc:DueDate>
{code}<cbc:Note>Gutschrift zur Rechnung</cbc:Note><cbc:Note> </cbc:Note>
<cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode><cbc:BuyerReference>LW-1</cbc:BuyerReference>
<cac:InvoicePeriod><cbc:StartDate>2026-01-01</cbc:StartDate><cbc:EndDate>2026-01-31</cbc:EndDate></cac:InvoicePeriod>
<cac:OrderReference><cbc:ID>B-78</cbc:ID></cac:OrderReference>
<cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>RE-2025-0007</cbc:ID>
<cbc:IssueDate>2025-12-10</cbc:IssueDate></cac:InvoiceDocumentReference></cac:BillingReference>
<cac:ContractDocumentReference><cbc:ID>V-6</cbc:ID></cac:ContractDocumentReference>
<cac:AccountingSupplierParty><cac:Party>
<cac:PartyIdentification><cbc:ID schemeID="SEPA">DE98ZZZ09999999999</cbc:ID></cac:PartyIdentification>
<cac:PartyIdentification><cbc:ID schemeID="XYZ">other</cbc:ID></cac:PartyIdentification>
<cac:PartyName><cbc:Name>{trading}</cbc:Name></cac:PartyName>
<cac:PostalAddress><cbc:StreetName>Musterstrasse 1</cbc:StreetName>
<cbc:AdditionalStreetName>Hinterhaus</cbc:AdditionalStreetName><cbc:CityName>Berlin</cbc:CityName>
<cbc:PostalZone>10115</cbc:PostalZone><cac:AddressLine><cbc:Line>3. Etage</cbc:Line></cac:AddressLine>
<cac:Country><cbc:IdentificationCode>DE</cbc:IdentificationCode></cac:Country></cac:PostalAddress>
<cac:PartyTaxScheme><cbc:CompanyID>DE123456789</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID>
</cac:TaxScheme></cac:PartyTaxScheme>
<cac:PartyTaxScheme><cbc:CompanyID>30/123/45678</cbc:CompanyID><cac:TaxScheme><cbc:ID>FC</cbc:ID>
</cac:TaxScheme></cac:PartyTaxScheme>
<cac:PartyTaxScheme><cbc:CompanyID>none</cbc:CompanyID><cac:TaxScheme/></cac:PartyTaxScheme>
<cac:PartyLegalEntity><cbc:RegistrationName>Beispiel Handel GmbH</cbc:RegistrationName>
<cbc:CompanyID>HRB 12345</cbc:CompanyID></cac:PartyLegalEntity>
<cac:Contact><cbc:Name>Erika Muster</cbc:Name><cbc:Telephone>+49 30 1234567</cbc:Telephone>
<cbc:ElectronicMail>rechnung@example.com</cbc:ElectronicMail></cac:Contact>
</cac:Party></cac:AccountingSupplierParty>
<cac:AccountingCustomerParty><cac:Party>
<cac:PartyIdentification><cbc:ID>K-4711</cbc:ID></cac:PartyIdentification>
<cac:PartyName><cbc:Name>Test Einkauf GmbH</cbc:Name></cac:PartyName>
<cac:PartyTaxScheme><cbc:CompanyID>DE987654321</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID>
</cac:TaxScheme></cac:PartyTaxScheme>
</cac:Party></cac:AccountingCustomerParty>
<cac:PayeeParty><cac:PartyIdentification><cbc:ID>P-9</cbc:ID></cac:PartyIdentification>
<cac:PartyName><cbc:Name>Inkasso Beispiel GmbH</cbc:Name></cac:PartyName></cac:PayeeParty>
<cac:Delivery><cbc:ActualDeliveryDate>2026-01-10</cbc:ActualDeliveryDate>
<cac:DeliveryLocation><cac:Address><cbc:StreetName>Lagerweg 3</cbc:StreetName>
<cbc:AdditionalStreetName>Tor 4</cbc:AdditionalStreetName><cbc:CityName>Hamburg</cbc:CityName>
<cbc:PostalZone>20095</cbc:PostalZone><cac:Country><cbc:IdentificationCode>DE</cbc:IdentificationCode>
</cac:Country></cac:Address></cac:DeliveryLocation>
<cac:DeliveryParty><cac:PartyName><cbc:Name>Lager Nord</cbc:Name></cac:PartyName></cac:DeliveryParty>
</cac:Delivery>
<cac:PaymentMeans><cbc:PaymentMeansCode>{means}</cbc:PaymentMeansCode><cbc:PaymentID>GS-77</cbc:PaymentID>
<cac:PayeeFinancialAccount><cbc:ID>{SELLER_IBAN}</cbc:ID><cbc:Name>Beispiel Handel GmbH</cbc:Name>
<cac:FinancialInstitutionBranch><cbc:ID>TESTDEFFXXX</cbc:ID></cac:FinancialInstitutionBranch>
</cac:PayeeFinancialAccount>
<cac:PaymentMandate><cbc:ID>M-002</cbc:ID><cac:PayerFinancialAccount><cbc:ID>{BUYER_IBAN}</cbc:ID>
</cac:PayerFinancialAccount></cac:PaymentMandate></cac:PaymentMeans>
<cac:PaymentMeans><cbc:PaymentMeansCode>{means}</cbc:PaymentMeansCode></cac:PaymentMeans>
<cac:PaymentTerms><cbc:Note>{terms}</cbc:Note></cac:PaymentTerms>
<cac:TaxTotal><cbc:TaxAmount currencyID="EUR">19.00</cbc:TaxAmount><cac:TaxSubtotal>
<cbc:TaxableAmount>100.00</cbc:TaxableAmount><cbc:TaxAmount>19.00</cbc:TaxAmount><cac:TaxCategory>
<cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent><cbc:TaxExemptionReason>none</cbc:TaxExemptionReason>
<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal></cac:TaxTotal>
<cac:LegalMonetaryTotal><cbc:LineExtensionAmount>100.00</cbc:LineExtensionAmount>
<cbc:TaxExclusiveAmount>100.00</cbc:TaxExclusiveAmount><cbc:TaxInclusiveAmount>119.00</cbc:TaxInclusiveAmount>
<cbc:AllowanceTotalAmount>1.00</cbc:AllowanceTotalAmount><cbc:ChargeTotalAmount>2.00</cbc:ChargeTotalAmount>
<cbc:PrepaidAmount>{prepaid}</cbc:PrepaidAmount><cbc:PayableRoundingAmount>0.00</cbc:PayableRoundingAmount>
<cbc:PayableAmount>{due}</cbc:PayableAmount></cac:LegalMonetaryTotal>
<cac:{line}><cbc:ID>1</cbc:ID><cbc:{quantity} unitCode="C62">2</cbc:{quantity}>
<cbc:LineExtensionAmount>100.00</cbc:LineExtensionAmount>
<cac:OrderLineReference><cbc:LineID>10</cbc:LineID></cac:OrderLineReference>
<cac:InvoicePeriod><cbc:StartDate>2026-01-01</cbc:StartDate><cbc:EndDate>2026-01-31</cbc:EndDate></cac:InvoicePeriod>
<cac:AllowanceCharge><cbc:ChargeIndicator>false</cbc:ChargeIndicator><cbc:Amount>3.00</cbc:Amount></cac:AllowanceCharge>
<cac:AllowanceCharge><cbc:ChargeIndicator>true</cbc:ChargeIndicator><cbc:Amount>4.00</cbc:Amount></cac:AllowanceCharge>
<cac:Item><cbc:Description>Stunden im Januar</cbc:Description><cbc:Name>Beratung</cbc:Name>
<cac:SellersItemIdentification><cbc:ID>A-100</cbc:ID></cac:SellersItemIdentification>
<cac:ClassifiedTaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent></cac:ClassifiedTaxCategory></cac:Item>
<cac:Price><cbc:PriceAmount>50.00</cbc:PriceAmount></cac:Price></cac:{line}>
</{kind}>"""
	return xml.encode()
