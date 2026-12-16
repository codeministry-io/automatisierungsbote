"""The trigger on a submitted Sales Invoice, as values without Frappe, so that a rule may send the invoice somewhere (the
delivery pack). It posts nothing and has no action of its own, and an invoice is a case only where a rule of its company
wants it.

A credit note is a Sales Invoice too and is a case like any other; a draft and a cancelled invoice are none. The facts
name the invoice, its company, its customer, its day, whether it is a credit note, how many PDF files are attached to it
and the one that was made for it when it was submitted.

That file is recognised, not guessed. A site that prints an invoice when it is submitted attaches the PDF under the
name of the invoice, in the folder of the Sales Invoices; where that name is taken, Frappe puts six digits of the content
behind it. An invoice that amends another one has a name of its own but brings the files of the cancelled one along, and a
person may attach anything: neither is the invoice. Until the file is there, and where several could be it, the fact is
missing and `sales_invoice_file_problem` says why, so that a rule proposes and a person sees the case."""

import re
from collections.abc import Iterable, Mapping

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Fact
from automatisierungsbote.packs.accounting.statements import day_of

TRIGGER = "sales.invoice_submitted"
PROVIDER = "sales.invoice"
DOCTYPE = "Sales Invoice"
FILE = "File"
FOLDER = f"Home/{DOCTYPE}"
"""Where a site keeps the PDF files it makes of its Sales Invoices."""
FIELDS = ("name", "company", "customer", "posting_date", "is_return")
"""The fields of a Sales Invoice the facts are read from."""
FILE_FIELDS = ("name", "file_name", "file_url", "folder")
"""The fields of a File the facts are read from."""
SUBMITTED = 1
MISSING, SEVERAL, UNIDENTIFIED = "file_missing", "file_several", "file_unidentified"

FACTS = (
	Fact("sales_invoice", FactType.CODE, "Sales Invoice", document_type=DOCTYPE),
	Fact("sales_invoice_company", FactType.TEXT, "Company of the sales invoice", document_type="Company"),
	Fact("sales_invoice_customer", FactType.TEXT, "Customer of the sales invoice", document_type="Customer"),
	Fact("sales_invoice_date", FactType.DATE, "Day of the sales invoice"),
	Fact("sales_invoice_is_return", FactType.BOOLEAN, "The sales invoice is a credit note"),
	Fact("sales_invoice_pdfs", FactType.NUMBER, "PDF files attached to the sales invoice"),
	Fact(
		"sales_invoice_file",
		FactType.TEXT,
		"The PDF made of the sales invoice when it was submitted",
		document_type=FILE,
	),
	Fact("sales_invoice_file_kind", FactType.CODE, "Kind of the PDF of the sales invoice, by its content"),
	Fact("sales_invoice_file_digest", FactType.CODE, "SHA-256 of the PDF of the sales invoice"),
	Fact(
		"sales_invoice_file_problem",
		FactType.CODE,
		"Why the PDF of the sales invoice is not known: file_missing, file_several or file_unidentified",
	),
)


def applies(document: object) -> bool:
	"""Whether a document is a submitted Sales Invoice; reads only the document."""
	return getattr(document, "doctype", None) == DOCTYPE and waits({"docstatus": document.docstatus})  # type: ignore[attr-defined]


def waits(values: Mapping[str, object]) -> bool:
	"""Whether an invoice is still one to be sent: submitted and not cancelled."""
	return values.get("docstatus") == SUBMITTED


def _text(value: object) -> str | None:
	return value.strip() if isinstance(value, str) and value.strip() else None


def is_pdf(file: Mapping[str, object]) -> bool:
	"""Whether a file is a PDF by its name."""
	name = _text(file.get("file_name")) or _text(file.get("file_url")) or ""
	return name.lower().endswith(".pdf")


def is_made_for(file: Mapping[str, object], invoice: str) -> bool:
	"""Whether a file is the PDF a site made of this very invoice, by its name and its folder."""
	folder = _text(file.get("folder")) or ""
	name = re.escape(invoice.replace("/", "-"))
	return (folder == FOLDER or folder.startswith(f"{FOLDER}/")) and bool(
		re.fullmatch(rf"{name}(?:[0-9a-f]{{6}})?\.pdf", _text(file.get("file_name")) or "", re.IGNORECASE)
	)


def made_file(
	invoice: str, files: Iterable[Mapping[str, object]]
) -> tuple[Mapping[str, object] | None, str | None]:
	"""The PDF made of an invoice among the files attached to it, or why it is not known."""
	pdfs = [file for file in files if is_pdf(file)]
	made = [file for file in pdfs if is_made_for(file, invoice)]
	if len(made) == 1:
		return made[0], None
	if made:
		return None, SEVERAL
	return None, UNIDENTIFIED if pdfs else MISSING


def facts(
	values: Mapping[str, object],
	files: Iterable[Mapping[str, object]],
	*,
	kind: object = None,
	digest: object = None,
) -> dict[str, object]:
	"""The facts of a Sales Invoice from its fields (`FIELDS`), the files attached to it (`FILE_FIELDS`) and the kind and
	the SHA-256 of the one made of it. What is empty is left out, so it is unknown; an invoice that is gone has no
	facts."""
	name = _text(values.get("name"))
	if not name:
		return {}
	files = list(files)
	file, problem = made_file(name, files)
	found = {
		"sales_invoice": name,
		"sales_invoice_company": _text(values.get("company")),
		"sales_invoice_customer": _text(values.get("customer")),
		"sales_invoice_date": day_of(values.get("posting_date")),
		"sales_invoice_is_return": bool(values.get("is_return")),
		"sales_invoice_pdfs": sum(is_pdf(each) for each in files),
		"sales_invoice_file": _text(file.get("name")) if file else None,
		"sales_invoice_file_kind": _text(kind) if file else None,
		"sales_invoice_file_digest": _text(digest) if file else None,
		"sales_invoice_file_problem": problem,
	}
	return {key: value for key, value in found.items() if value is not None}
