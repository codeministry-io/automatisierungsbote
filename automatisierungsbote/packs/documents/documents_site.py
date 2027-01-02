"""The documents pack on an ERPNext site: the reads of Suppliers and their Bank Accounts and of the lines of their
submitted Purchase Invoices, as the plain records of `supplier` and `history`. Frappe is imported inside the
functions only.

Everything here reads. A Supplier or a Customer is never created or changed, nor is a Bank Account: with a VAT ID,
that can start a confirmation of the VAT ID outside the site. What the master data lack is only proposed
(`master_data_proposals`)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.documents import history
from automatisierungsbote.packs.documents.duplicates import SeenDocument
from automatisierungsbote.packs.documents.history import NO_TAX, HistoryLine, MasterDataProposal
from automatisierungsbote.packs.documents.site_values import seen_document
from automatisierungsbote.packs.documents.supplier import (
	SupplierMatch,
	SupplierReading,
	SupplierRecord,
	match_supplier,
)

SUPPLIER = "Supplier"
BANK_ACCOUNT = "Bank Account"
PURCHASE_INVOICE = "Purchase Invoice"
INVOICE_ITEM = "Purchase Invoice Item"


def supplier_records() -> tuple[SupplierRecord, ...]:
	"""Every Supplier with its VAT ID, its Tax Category and the IBANs and account numbers of its Bank Accounts that are
	not disabled and not the company's own: two reads, whatever the number of suppliers."""
	import frappe

	accounts: dict[str, list[str]] = {}
	for row in frappe.get_all(
		BANK_ACCOUNT,
		filters={"party_type": SUPPLIER, "is_company_account": 0, "disabled": 0},
		fields=["party", "iban", "bank_account_no"],
		order_by="name",
	):
		accounts.setdefault(row.party, []).extend(
			number for number in (row.iban, row.bank_account_no) if number
		)
	return tuple(
		SupplierRecord(
			row.name,
			row.supplier_name or row.name,
			row.tax_id or None,
			tuple(accounts.get(row.name, ())),
			bool(row.disabled),
			row.tax_category or "",
		)
		for row in frappe.get_all(
			SUPPLIER, fields=["name", "supplier_name", "tax_id", "disabled", "tax_category"], order_by="name"
		)
	)


def find_supplier(reading: SupplierReading) -> SupplierMatch:
	"""The supplier of the reading, or why there is none (`supplier.match_supplier`)."""
	return match_supplier(reading, supplier_records())


def _day(*values: object) -> date | None:
	return next((value for value in values if isinstance(value, date)), None)


def booked_lines(supplier: str, company: str) -> tuple[HistoryLine, ...]:
	"""The lines of the supplier's submitted Purchase Invoices of the company, returns excluded, as history lines;
	`history.summarise` keeps those before a date. A line counts from the date of the supplier's invoice (`bill_date`),
	and from the posting date where that is missing; a document without a tax template has the tax case `none`."""
	import frappe

	invoices = {
		row.name: row
		for row in frappe.get_all(
			PURCHASE_INVOICE,
			filters={"supplier": supplier, "company": company, "docstatus": 1, "is_return": 0},
			fields=["name", "bill_date", "posting_date", "taxes_and_charges"],
			order_by="name",
		)
	}
	if not invoices:
		return ()
	lines = frappe.get_all(
		INVOICE_ITEM,
		filters={"parent": ["in", list(invoices)], "parenttype": PURCHASE_INVOICE},
		fields=["parent", "item_name", "expense_account", "base_net_amount", "item_tax_template"],
		order_by="parent, idx",
		parent_doctype=PURCHASE_INVOICE,
	)
	return tuple(
		HistoryLine(
			line.parent,
			_day(invoices[line.parent].bill_date, invoices[line.parent].posting_date),
			line.expense_account,
			invoices[line.parent].taxes_and_charges or NO_TAX,
			line.item_name or "",
			Decimal(str(line.base_net_amount)) if line.base_net_amount is not None else None,
			line.item_tax_template or "",
		)
		for line in lines
		if line.expense_account
	)


def company_lines(company: str, limit: int) -> tuple[HistoryLine, ...]:
	"""The lines of the latest `limit` submitted Purchase Invoices of the company, returns excluded, as history lines,
	oldest first."""
	import frappe

	invoices = {
		row.name: row
		for row in frappe.get_all(
			PURCHASE_INVOICE,
			filters={"company": company, "docstatus": 1, "is_return": 0},
			fields=["name", "bill_date", "posting_date", "taxes_and_charges"],
			order_by="posting_date desc, name desc",
			limit=limit,
		)
	}
	if not invoices:
		return ()
	lines = frappe.get_all(
		INVOICE_ITEM,
		filters={"parent": ["in", list(invoices)], "parenttype": PURCHASE_INVOICE},
		fields=["parent", "item_name", "expense_account", "base_net_amount", "item_tax_template"],
		order_by="parent, idx",
		parent_doctype=PURCHASE_INVOICE,
	)
	found = [
		HistoryLine(
			line.parent,
			_day(invoices[line.parent].bill_date, invoices[line.parent].posting_date),
			line.expense_account,
			invoices[line.parent].taxes_and_charges or NO_TAX,
			line.item_name or "",
			Decimal(str(line.base_net_amount)) if line.base_net_amount is not None else None,
			line.item_tax_template or "",
		)
		for line in lines
		if line.expense_account
	]
	return tuple(sorted(found, key=lambda line: (line.posted, line.document)))


def seen_documents(company: str) -> tuple[SeenDocument, ...]:
	"""The purchase invoices of the company that are not cancelled, as documents seen, oldest first: those a document
	of the same seller and number, or a small amount without a number of the same seller, date and gross total, is
	attached to instead of being booked again."""
	import frappe

	records = {record.name: record for record in supplier_records()}
	return tuple(
		seen_document(row, records.get(row.supplier))
		for row in frappe.get_all(
			PURCHASE_INVOICE,
			filters={"company": company, "docstatus": ["<", 2]},
			fields=["name", "supplier", "bill_no", "is_return", "bill_date", "posting_date", "grand_total"],
			order_by="creation, name",
		)
	)


POSTED_WITH = ("Purchase Invoice", "Journal Entry")
"""The documents a person books a receipt with by hand, whose attached file the rules then never draft again."""


def posted_with(file: str, company: str) -> str | None:
	"""The posted (submitted) Purchase Invoice or Journal Entry of the company that a file of the same content as the
	File `file` is attached to, as its DocType and name, the oldest first; None where there is none. A draft or a
	cancelled document is not posted. The content is Frappe's content hash of the File."""
	import frappe

	digest = frappe.db.get_value("File", file, "content_hash")
	if not digest:
		return None
	for doctype in POSTED_WITH:
		names = frappe.get_all(
			"File",
			filters={"content_hash": digest, "attached_to_doctype": doctype},
			pluck="attached_to_name",
		)
		found = (
			frappe.get_all(
				doctype,
				filters={"name": ["in", names], "company": company, "docstatus": 1},
				pluck="name",
				order_by="creation, name",
				limit=1,
			)
			if names
			else []
		)
		if found:
			return f"{doctype} {found[0]}"
	return None


def master_data_proposals(
	supplier: str, reading: SupplierReading, suppliers: Sequence[SupplierRecord] | None = None
) -> tuple[MasterDataProposal, ...]:
	"""What the reading prints and the master data of the supplier lack (`history.master_data_proposals`); nothing
	for a supplier the site does not have. Nothing is written."""
	records = tuple(suppliers) if suppliers is not None else supplier_records()
	record = next((found for found in records if found.name == supplier), None)
	return history.master_data_proposals(record, reading, records) if record else ()
