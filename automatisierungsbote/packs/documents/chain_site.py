"""The chain of the documents pack on an ERPNext site: what the facts of a document and the stage between the two
questions read. Everything here reads, as the acting user of the company the engine runs as; the bytes of a file are
read only where the user may read the File or the file is a case in the intake of the company the user acts for. Frappe is imported inside the functions only.

`file_bytes` is the function that returns the bytes of a File for the template that reads the page images, `provide`
is the fact provider of a document, and `SiteReads` is what the stage reads. What a row means is decided by
`site_values.py`."""

import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from automatisierungsbote.packs.documents import (
	actions_site,
	addressee,
	consensus,
	document_facts,
	documents_site,
	duplicates,
	einvoice,
	intake,
	intake_site,
	line_accounts,
	pages,
	site_values,
)
from automatisierungsbote.packs.documents.history import HistoryLine
from automatisierungsbote.packs.documents.structure_templates import BankAccount, CompanyMasterData, Place
from automatisierungsbote.packs.documents.supplier import SupplierRecord

FILE = "File"
SETTINGS = "Automation Company Settings"
COMPANY = "Company"
ACCOUNT = "Account"
BANK_ACCOUNT = "Bank Account"
ADDRESS = "Address"
TAX_TEMPLATE = "Purchase Taxes and Charges Template"
INVOICE = "Purchase Invoice"
INVOICE_ITEM = "Purchase Invoice Item"
COMPANY_LINES = 5000
"""How many of the latest lines of the company's invoices the digest of how it booked before is made of."""


def file_bytes(name: str) -> bytes:
	"""The bytes of a File, for a user who may read it, or for the acting user of the company whose intake holds it
	(`engine_reads`); a File too large to read or that cannot be read is an error."""
	import frappe

	document = frappe.get_doc(FILE, name)
	if not engine_reads(document):
		document.check_permission("read")
	size = document.file_size
	if isinstance(size, int) and size > pages.MAX_BYTES:
		raise ValueError("the file is too large to read")
	content = document.get_content()
	return content.encode() if isinstance(content, str) else content


def engine_reads(document: Any) -> bool:
	"""Whether the user is the acting user of the company whose intake holds the File: a file of the intake that is a
	case or a file of its bundle, or the file of a waiting entry of the upload queue. Such a file is private and
	belongs to whoever put it there, while the engine acts as the acting user of the company; it reads the cases of
	that company and nothing else through this."""
	import frappe

	if not intake.is_candidate(document) and intake_site.queue_entry_of(document) is None:
		return False
	company = intake_site.company_of(document)
	return bool(company) and frappe.db.get_value(SETTINGS, company, "acting_user") == frappe.session.user


def _address_line(row: Any) -> str:
	parts = (
		row.address_line1,
		row.address_line2,
		f"{row.pincode or ''} {row.city or ''}".strip(),
		row.country,
	)
	return ", ".join(part for part in parts if part)


def master_data(company: str) -> CompanyMasterData | None:
	"""The company and the other companies of its group as the master data the model is told of: names, VAT IDs,
	addresses and the own bank accounts of the company, and its further names on documents from its settings. The group is the companies under the same top parent company
	in ERPNext's tree of companies; a company without a parent and without children has none. The other companies of
	a site are not its group by being there: they may be strangers, such as the clients of a bookkeeper. They are the
	`others`, whose names only the comparison of a buyer reads and no model is told."""
	import frappe

	rows = {
		row.name: row
		for row in frappe.get_all(
			COMPANY,
			fields=["name", "company_name", "tax_id", "email", "phone_no", "website", "parent_company"],
			order_by="name",
		)
	}
	if company not in rows:
		return None

	def top(name: str) -> str:
		seen = {name}
		while (parent := rows[name].parent_company) in rows and parent not in seen:
			seen.add(parent)
			name = parent
		return name

	links = frappe.get_all(
		"Dynamic Link",
		filters={"link_doctype": COMPANY, "link_name": company, "parenttype": ADDRESS},
		pluck="parent",
		parent_doctype=ADDRESS,
	)
	found = (
		frappe.get_all(
			ADDRESS,
			filters={"name": ["in", links], "disabled": 0},
			fields=["address_line1", "address_line2", "pincode", "city", "country"],
			order_by="name",
		)
		if links
		else []
	)
	addresses = [_address_line(address) for address in found]
	places = [Place(address.address_line1 or "", address.pincode or "") for address in found]
	accounts = [
		BankAccount(row.iban or row.bank_account_no, row.bank or "")
		for row in frappe.get_all(
			BANK_ACCOUNT,
			filters={"company": company, "is_company_account": 1, "disabled": 0},
			fields=["iban", "bank_account_no", "bank"],
			order_by="name",
		)
		if row.iban or row.bank_account_no
	]
	further = addressee.declared_names(frappe.db.get_value(SETTINGS, company, "printed_names"))
	own = site_values.entity(dict(rows[company]), addresses, accounts, places, further)
	group, others = [], []
	for name, row in rows.items():
		if name != company:
			(group if top(name) == top(company) else others).append(site_values.entity(dict(row)))
	return site_values.master_data(own, group, others)


def frappe_currency(company: str) -> str | None:
	import frappe

	return frappe.db.get_value(COMPANY, company, "default_currency")


def books_closed_through(company: str) -> object:
	"""The last day the books of the company are closed: the later of the day the company froze its accounts till and
	the end of the latest submitted period closing voucher of the company; None where neither is set."""
	import frappe

	frozen = frappe.db.get_value(COMPANY, company, "accounts_frozen_till_date")
	closed = frappe.db.get_value(
		"Period Closing Voucher",
		{"company": company, "docstatus": 1},
		"period_end_date",
		order_by="period_end_date desc",
	)
	found = [day for day in (frozen, closed) if day]
	return max(found) if found else None


def _bundle_content(file: str) -> bytes | None:
	try:
		return file_bytes(file)
	except Exception:
		return None


def provide(document: Any) -> dict[str, object]:
	"""The facts of the document a file is: the company and the day, the file that is read with its text and pages, the
	master data of the company and whether it cross-checks its e-invoices."""
	bundle = intake_site.bundle_of(document)
	member = document_facts.read_member(bundle.members)
	company = intake_site.company_of(document)
	received = intake_site.date_of(document)
	found = document_facts.facts(
		company or "",
		received,
		bundle.members,
		_bundle_content(member.file) if member else None,
		master_data(company) if company else None,
		frappe_currency(company) if company else None,
		books_closed_through(company) if company else None,
		_xml_number(bundle.members),
		_embedded(member, document_facts.day_of(received)),
		cross_checks_einvoices(company) if company else False,
	)
	return found | {"routed_from": document.flags.get(intake_site.ROUTED_FROM_FLAG) or None}


def cross_checks_einvoices(company: str) -> bool:
	"""Whether the settings of the company have the page of a document whose e-invoice is the data read as well."""
	import frappe

	return bool(frappe.db.get_value(SETTINGS, company, document_facts.CROSS_CHECK_FACT))


def _embedded(member: intake.Member | None, received: Any) -> Mapping[str, object] | None:
	"""The e-invoice the file that is read carries, where it passes its checks; None otherwise, and then the PDF is
	read like any document and the record says why."""
	if member is None or member.role != intake.EMBEDDED or received is None:
		return None
	data = _structure_of(member.file)
	return data if data is not None and not consensus.einvoice_problems(data, received) else None


def _xml_number(members: Sequence[intake.Member]) -> object:
	"""The number of the invoice of the first standalone XML of the bundle, None where there is none or it is no
	invoice."""
	for member in members:
		if member.role == intake.DATA:
			data = _structure_of(member.file)
			return (data or {}).get("document", {}).get("number") if data else None
	return None


def _structure_of(file: str) -> Mapping[str, object] | None:
	content = _bundle_content(file)
	return einvoice.read(content).data if content is not None else None


class SiteReads:
	"""What the stage between the two questions reads of the site, as the acting user."""

	def einvoice(self, bundle_files: str) -> Mapping[str, object] | None:
		"""The e-invoice of the bundle: the structure of the first file that carries one."""
		try:
			listed = json.loads(bundle_files)
		except ValueError:
			return None
		for entry in listed if isinstance(listed, list) else ():
			if isinstance(entry, dict) and entry.get("role") in intake.CARRYING:
				data = _structure_of(str(entry.get("file")))
				if data is not None:
					return data
		return None

	def master_data(self, company: str) -> CompanyMasterData | None:
		return master_data(company)

	def candidates(self) -> Mapping[str, CompanyMasterData | None]:
		"""The master data of each company that allows model steps."""
		return {company: master_data(company) for company in intake_site.model_companies()}

	def chart(self, company: str) -> Sequence[line_accounts.ChartAccount]:
		import frappe

		return tuple(
			site_values.chart_account(row)
			for row in frappe.get_all(
				ACCOUNT,
				filters={"company": company},
				fields=["name", "account_number", "account_name", "root_type", "is_group", "disabled"],
				order_by="account_number, name",
			)
		)

	def default_expense_account(self, company: str) -> str | None:
		import frappe

		return frappe.db.get_value(COMPANY, company, "default_expense_account") or None

	def suppliers(self) -> Sequence[SupplierRecord]:
		return documents_site.supplier_records()

	def supplier_lines(self, supplier_name: str, company: str) -> Sequence[HistoryLine]:
		return documents_site.booked_lines(supplier_name, company)

	def company_lines(self, company: str) -> Sequence[HistoryLine]:
		return documents_site.company_lines(company, COMPANY_LINES)

	def tax_templates(self, company: str) -> Sequence[site_values.TaxTemplate]:
		"""The tax templates of the company with the rows, the accounts they post to and the Tax Category of each, for
		`site_values.identify`."""
		import frappe

		categories = {
			row.name: row.tax_category or ""
			for row in frappe.get_all(
				TAX_TEMPLATE,
				filters={"company": company, "disabled": 0},
				fields=["name", "tax_category"],
				order_by="name",
			)
		}
		names = list(categories)
		rows = {
			name: frappe.get_all(
				"Purchase Taxes and Charges",
				filters={"parent": name, "parenttype": TAX_TEMPLATE},
				fields=[
					"charge_type",
					"add_deduct_tax",
					"rate",
					"account_head",
					"description",
					"cost_center",
				],
				order_by="idx",
				parent_doctype=TAX_TEMPLATE,
			)
			for name in names
		}
		heads = {row.account_head for each in rows.values() for row in each if row.account_head}
		accounts = {
			row.name: row
			for row in frappe.get_all(
				ACCOUNT,
				filters={"name": ["in", sorted(heads) or [""]]},
				fields=["name", "account_number", "account_name", "root_type"],
			)
		}
		return [
			site_values.TaxTemplate(
				name,
				tuple(
					site_values.TaxRow(
						row.charge_type,
						row.add_deduct_tax,
						Decimal(str(row.rate or 0)),
						row.account_head or "",
						str(accounts[row.account_head].account_number or "")
						if row.account_head in accounts
						else "",
						accounts[row.account_head].root_type or "" if row.account_head in accounts else "",
						accounts[row.account_head].account_name or "" if row.account_head in accounts else "",
						row.description or "",
						row.cost_center or "",
					)
					for row in rows[name]
				),
				categories[name],
			)
			for name in names
		]

	def item_tax_templates(self, company: str) -> Sequence[site_values.ItemTaxTemplate]:
		"""The item tax templates of the company with the rate each gives to each tax account."""
		import frappe

		found = []
		for name in frappe.get_all(
			"Item Tax Template", filters={"company": company, "disabled": 0}, pluck="name", order_by="name"
		):
			rows = frappe.get_all(
				"Item Tax Template Detail",
				filters={"parent": name, "parenttype": "Item Tax Template"},
				fields=["tax_type", "tax_rate"],
				parent_doctype="Item Tax Template",
			)
			found.append(
				site_values.ItemTaxTemplate(
					name, {row.tax_type: Decimal(str(row.tax_rate or 0)) for row in rows}
				)
			)
		return found

	def seen(self, company: str) -> Sequence[duplicates.SeenDocument]:
		return documents_site.seen_documents(company)

	def posted_with(self, file: str, company: str) -> str | None:
		return documents_site.posted_with(file, company)

	def compute_invoice(self, preview: Mapping[str, object]) -> Mapping[str, object]:
		"""What ERPNext works out for the invoice of a preview, nothing saved (`actions_site.erpnext_values`)."""
		return actions_site.erpnext_values(preview)

	def tax_rule_template(self, company: str, supplier_name: str, day: date) -> str | None:
		"""The purchase tax template ERPNext's own Tax Rules give the supplier on the day, as the form of a purchase
		invoice gets it: ERPNext's party details, with the supplier's group, tax category and addresses."""
		from erpnext.accounts.party import _get_party_details

		found = _get_party_details(
			supplier_name,
			party_type="Supplier",
			doctype="Purchase Invoice",
			company=company,
			posting_date=day,
			ignore_permissions=True,
		)
		return found.get("taxes_and_charges") or None
