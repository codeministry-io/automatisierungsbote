"""The trigger on a submitted Sales Invoice, as values without Frappe, so that a rule may send the invoice somewhere (the
delivery pack). It posts nothing and has no action of its own.

A credit note is a Sales Invoice too and is a case like any other; a draft and a cancelled invoice are none. The facts
name the invoice, its company, its customer, its day, whether it is a credit note, how many PDF files are attached to it
and, when it is exactly one, that File. The file an invoice is sent as is made by the site when it is submitted, or
shortly after: until it is attached the file is unknown, a rule that sends it only proposes, and the sweep looks at
the proposal again (docs/en/engine.md, Second look at open decisions). With several nobody says which one is the
invoice, so the file stays unknown and a person decides."""

from collections.abc import Iterable, Mapping

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Fact
from automatisierungsbote.packs.accounting.statements import day_of

TRIGGER = "sales.invoice_submitted"
PROVIDER = "sales.invoice"
DOCTYPE = "Sales Invoice"
FILE = "File"
FIELDS = ("name", "company", "customer", "posting_date", "is_return")
"""The fields of a Sales Invoice the facts are read from."""
SUBMITTED = 1

FACTS = (
	Fact("sales_invoice", FactType.CODE, "Sales Invoice", document_type=DOCTYPE),
	Fact("sales_invoice_company", FactType.TEXT, "Company of the sales invoice", document_type="Company"),
	Fact("sales_invoice_customer", FactType.TEXT, "Customer of the sales invoice", document_type="Customer"),
	Fact("sales_invoice_date", FactType.DATE, "Day of the sales invoice"),
	Fact("sales_invoice_is_return", FactType.BOOLEAN, "The sales invoice is a credit note"),
	Fact("sales_invoice_pdfs", FactType.NUMBER, "PDF files attached to the sales invoice"),
	Fact(
		"sales_invoice_file", FactType.TEXT, "The one PDF attached to the sales invoice", document_type=FILE
	),
)


def applies(document: object) -> bool:
	"""Whether a document is a submitted Sales Invoice; reads only the document."""
	return getattr(document, "doctype", None) == DOCTYPE and getattr(document, "docstatus", None) == SUBMITTED


def _text(value: object) -> str | None:
	return value.strip() if isinstance(value, str) and value.strip() else None


def is_pdf(file: Mapping[str, object]) -> bool:
	"""Whether a file is a PDF by its name."""
	name = _text(file.get("file_name")) or _text(file.get("file_url")) or ""
	return name.lower().endswith(".pdf")


def facts(values: Mapping[str, object], files: Iterable[Mapping[str, object]]) -> dict[str, object]:
	"""The facts of a Sales Invoice from its fields (`FIELDS`) and the files attached to it. What is empty is left out,
	so it is unknown; an invoice that is gone has no facts."""
	if not _text(values.get("name")):
		return {}
	pdfs = [file for file in files if is_pdf(file)]
	found = {
		"sales_invoice": _text(values.get("name")),
		"sales_invoice_company": _text(values.get("company")),
		"sales_invoice_customer": _text(values.get("customer")),
		"sales_invoice_date": day_of(values.get("posting_date")),
		"sales_invoice_is_return": bool(values.get("is_return")),
		"sales_invoice_pdfs": len(pdfs),
		"sales_invoice_file": _text(pdfs[0].get("name")) if len(pdfs) == 1 else None,
	}
	return {key: value for key, value in found.items() if value is not None}
