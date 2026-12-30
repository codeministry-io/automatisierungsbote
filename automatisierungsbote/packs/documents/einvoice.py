"""An e-invoice of EN 16931 read into the structure of a document, without Frappe and without a model.

The reading itself is einvoice-parser's: UN/CEFACT CII and OASIS UBL 2.1, invoice and credit note, as XML or
embedded in a PDF, without the network and without the file system. This module shapes its neutral model into the
structure `schema.py` defines (its `SECTIONS` and `LISTS`): every value is a string and "" says the e-invoice does
not carry it, so that a reading of the printed document can be compared with it field by field. Amounts and
quantities are plain decimal numbers with their sign, dates are ISO dates, and the codes of the e-invoice are
mapped to the words of `DOCUMENT_TYPES`, `VAT_CATEGORIES` and `PAYMENT_MEANS`. `read` takes the bytes of a file and
answers the structure or, for what is no e-invoice, None and the reason; it never raises.

The pack is tolerant: the findings of the parser do not refuse, and a value it could not read is ""."""

import datetime
from decimal import Decimal
from typing import NamedTuple

import einvoice_parser
from einvoice_parser import Address, Container, Line, Party, Payment, Reading, Reason, Refusal, Totals
from einvoice_parser.codelists import unit_group  # noqa: F401

from automatisierungsbote.packs.documents.schema import (  # noqa: F401
	DOCUMENT_TYPES,
	LISTS,
	PAYMENT_MEANS,
	SECTION_LISTS,
	SECTIONS,
	VAT_CATEGORIES,
	complete,
)

MAX_BYTES = einvoice_parser.MAX_BYTES
"""The largest file read: a PDF or an XML above it is not parsed."""
MAX_EMBEDDED = einvoice_parser.MAX_EMBEDDED
"""How many embedded XML files of a PDF are looked at."""

TOO_LARGE = "too_large"
NOT_XML = "not_xml"
DOCTYPE = "doctype"
NOT_AN_EINVOICE = "not_an_einvoice"
UNREADABLE_PDF = "unreadable_pdf"
ENCRYPTED_PDF = "encrypted_pdf"
NO_EMBEDDED_XML = "no_embedded_xml"

CII = "CII"
UBL = "UBL"
_SYNTAXES = {"cii": CII, "ubl": UBL}

# The parser's refusals the pack words otherwise; every other reason is passed on as it is, also the parser's
# `internal_error`, so that a failure of the parser shows as one.
_REASONS = {
	Reason.NOT_BYTES: TOO_LARGE,
	Reason.TOO_DEEP: NOT_XML,
	Reason.UNSUPPORTED_FORMAT: NOT_AN_EINVOICE,
}


class Result(NamedTuple):
	"""The structure of the e-invoice, or None and why the bytes are none."""

	data: dict | None
	reason: str


def _number(value: Decimal | None) -> str:
	return "" if value is None else format(value, "f")


def _date(value: datetime.date | None) -> str:
	return value.isoformat() if value is not None else ""


def _address(address: Address) -> dict:
	return {
		"street": address.line_one,
		"address_line_2": " ".join(line for line in (address.line_two, address.line_three) if line),
		"postcode": address.postcode,
		"city": address.city,
		"country": address.country_text,
	}


def _identifier(party: Party) -> str:
	return party.identifiers[0].value if party.identifiers else ""


def _party(party: Party | None) -> dict:
	party = party or Party()
	return {
		"name": party.name,
		"trading_name": party.trade_name,
		**_address(party.address),
		"vat_id": party.vat_id,
		"tax_number": party.tax_number,
		"registration": party.legal_registration.value if party.legal_registration else "",
		"contact_name": party.contact.person,
		"email": party.contact.email,
		"phone": party.contact.phone,
		"customer_number": _identifier(party),
		"identifier": _identifier(party),
	}


def _means(payment: Payment) -> str:
	return next((word for code in payment.means_codes if (word := PAYMENT_MEANS.get(code, ""))), "")


def _status(means: str, totals: Totals) -> str:
	if means == "direct_debit":
		return "debit_announced"
	paid = totals.due is not None and totals.due == 0 and totals.prepaid is not None and totals.prepaid > 0
	return "paid" if paid else ""


def _payment(payment: Payment, totals: Totals) -> dict:
	means = _means(payment)
	discount = payment.discounts[0] if payment.discounts else None
	return {
		"means": means,
		"status": _status(means, totals),
		"accounts": [
			{
				"iban": account.iban or account.account,
				"bic": account.bic,
				"account_holder": account.holder,
				"bank_name": account.bank,
			}
			for account in payment.accounts
		],
		"mandate_reference": payment.mandate,
		"creditor_identifier": payment.creditor_id,
		"debited_iban": payment.debited_account,
		"payment_reference": payment.reference,
		"terms_text": payment.terms_text,
		"due_date": _date(payment.due_date),
		"discount_percent": _number(discount.percent) if discount else "",
		"discount_days": _number(discount.days) if discount else "",
		"discount_amount": _number(discount.amount) if discount else "",
		"discount_date": _date(discount.until) if discount else "",
	}


def _sum(line: Line, *, charge: bool) -> str:
	"""The allowance or the charge of a line as the sum of its adjustments, "" where it has none."""
	amounts = [item.amount for item in line.adjustments if item.charge is charge and item.amount is not None]
	return format(sum(amounts, Decimal(0)), "f") if amounts else ""


def _line(line: Line) -> dict:
	return {
		"position": line.position,
		"item_name": line.item,
		"description": line.description,
		"seller_item_number": line.seller_item_id,
		"quantity": _number(line.quantity),
		"unit": line.unit,
		"unit_net_price": _number(line.unit_price),
		"allowance_amount": _sum(line, charge=False),
		"charge_amount": _sum(line, charge=True),
		"line_net_amount": _number(line.net),
		"vat_rate": _number(line.vat_rate),
		"vat_category": VAT_CATEGORIES.get(line.vat_category, ""),
		"period_start": _date(line.period_start),
		"period_end": _date(line.period_end),
		"order_line_reference": line.order_line_reference,
	}


def _type(code: str, root: str) -> str:
	if code:
		return DOCUMENT_TYPES.get(code, "other")
	return "credit_note" if root == "CreditNote" else ""


def _structure(reading: Reading) -> dict:
	document = reading.document
	totals = document.totals
	payment = document.payment
	preceding = document.preceding[0] if document.preceding else None
	payee = document.payee or Party()
	delivery = document.delivery or Party()
	structure = complete(
		{
			"document": {
				"number": document.number,
				"issue_date": _date(document.issue_date),
				"type": _type(document.type_code, reading.format.root),
				"currency": document.currency,
				"buyer_reference": document.buyer_reference,
				"order_reference": document.order_reference,
				"contract_reference": document.contract_reference,
				"preceding_invoice_number": preceding.number if preceding else "",
				"preceding_invoice_date": _date(preceding.date) if preceding else "",
				"delivery_date": _date(document.delivery_date),
				"period_start": _date(document.period_start),
				"period_end": _date(document.period_end),
				"notes": [{"text": note} for note in document.notes],
			},
			"seller": _party(document.seller),
			"buyer": _party(document.buyer),
			"payee": {"name": payee.name, "identifier": _identifier(payee)},
			"delivery": {"name": delivery.name, **_address(delivery.address)},
			"payment": _payment(payment, totals),
			"totals": {
				"sum_of_line_net": _number(totals.lines_net),
				"allowances": _number(totals.allowances),
				"charges": _number(totals.charges),
				"total_net": _number(totals.net),
				"total_vat": _number(totals.vat),
				"total_gross": _number(totals.gross),
				"prepaid": _number(totals.prepaid),
				"rounding": _number(totals.rounding),
				"amount_due": _number(totals.due),
			},
			"vat_breakdown": [
				{
					"category": VAT_CATEGORIES.get(row.category, ""),
					"rate": _number(row.rate),
					"taxable_amount": _number(row.taxable_amount),
					"tax_amount": _number(row.tax_amount),
					"exemption_reason": row.exemption_reason,
				}
				for row in document.vat
			],
			"lines": [_line(line) for line in document.lines],
		}
	)
	means_codes = list(payment.means_codes)
	structure["_meta"] = {
		"syntax": _SYNTAXES.get(str(reading.format.syntax), str(reading.format.syntax).upper()),
		"type_code": document.type_code,
		"means_codes": means_codes,
		"means_undefined": bool(means_codes) and not _means(payment),
	}
	if reading.container == Container.PDF:
		structure["_meta"]["attachment"] = reading.attachment
	return structure


def read(content: bytes) -> Result:
	"""The e-invoice of a standalone XML file or of the XML embedded in a PDF; None and the reason otherwise."""
	result = einvoice_parser.read(content)
	if isinstance(result, Refusal):
		return Result(None, _REASONS.get(result.reason, result.reason.value))
	return Result(_structure(result), "")
