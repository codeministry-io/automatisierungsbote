"""The facts of the document a file is, without Frappe: the company and the day it arrived, the file that is read, its
text layer and the number of its pages, and what the model is told of the company.

The file that is read is the first file of the bundle that is a document: a PDF, with or without an e-invoice
inside, or an image (`intake.DOCUMENT`, `intake.EMBEDDED`). The e-invoice of the bundle is the data, and no model reads
the structure, where the bundle is an e-invoice alone (`einvoice_only`) or where the file that is read is a PDF that
carries an e-invoice that passes its checks (`embedded`, which the site passes in); the text layer of such a PDF must
then print the number and the total of its e-invoice (`text_differs`). A company that cross-checks its e-invoices
(`cross_check`, which the site passes in) has the page of such a PDF read as well and compared with its e-invoice. The text layer is a fact only where it
is a text and not the remains of a scan (`text.TextLayer.has_text`); the pages are counted from the layer, and an
image is one page. Reading the file is the site's, which passes its bytes in."""

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Fact
from automatisierungsbote.packs.documents import intake, pages, structure_templates, text
from automatisierungsbote.packs.documents.chain import COMPANY_FACT, RECEIVED_FACT
from automatisierungsbote.packs.documents.structure_templates import COMPANY_FACT as MASTER_FACT
from automatisierungsbote.packs.documents.structure_templates import PRINTED_NAMES_FACT, CompanyMasterData

CURRENCY_FACT = "company_currency"
CLOSED_FACT = "books_closed_through"
EINVOICE_FACT = "einvoice_only"
EINVOICE_DATA_FACT = "einvoice_is_data"
TEXT_DIFFERS_FACT = "einvoice_text_differs"
FILE_FACT = "document_file"
TEXT_FACT = "document_text"
CROSS_CHECK_FACT = structure_templates.CROSS_CHECK_FACT

FACTS = (
	Fact(COMPANY_FACT, FactType.TEXT, "Company the document belongs to"),
	Fact(RECEIVED_FACT, FactType.DATE, "Day the document arrived"),
	Fact(FILE_FACT, FactType.TEXT, "File that is read"),
	Fact(TEXT_FACT, FactType.TEXT, "Text layer of the document"),
	Fact("page_count", FactType.NUMBER, "Pages that are sent as images"),
	Fact("page_total", FactType.NUMBER, "Pages of the document"),
	Fact(MASTER_FACT, FactType.TEXT, "Master data of the company"),
	Fact(PRINTED_NAMES_FACT, FactType.TEXT, "Further names of the company on documents"),
	Fact(
		"routed_from",
		FactType.TEXT,
		"The company the upload was meant for, when the document is addressed to another",
	),
	Fact(CURRENCY_FACT, FactType.CODE, "Currency of the company"),
	Fact(CLOSED_FACT, FactType.DATE, "Day the books of the company are closed through"),
	Fact(EINVOICE_FACT, FactType.BOOLEAN, "The document is an e-invoice and nothing else"),
	Fact(
		EINVOICE_DATA_FACT, FactType.BOOLEAN, "The e-invoice of the bundle is the data, alone or in its PDF"
	),
	Fact(
		TEXT_DIFFERS_FACT, FactType.TEXT, "What the text of the PDF contradicts of the e-invoice it carries"
	),
	Fact(
		CROSS_CHECK_FACT,
		FactType.BOOLEAN,
		"The page of a document whose e-invoice is the data is read and compared with it",
	),
)


def read_member(members: Sequence[intake.Member]) -> intake.Member | None:
	"""The file of the bundle that is read: its first document, a PDF or an image."""
	return next((member for member in members if member.role in intake.READ), None)


def _alphanumeric(value: object) -> str:
	return "".join(character for character in str(value or "").casefold() if character.isalnum())


def shows(number: object, text: object) -> bool:
	"""Whether a text prints a document number, blanks, punctuation and case aside."""
	wanted = _alphanumeric(number)
	return bool(wanted) and wanted in _alphanumeric(text)


def einvoice_only(members: Sequence[intake.Member], number: object, text: object) -> bool:
	"""Whether the bundle is an e-invoice and nothing else: it has a standalone XML, and no file of it is the view of that
	XML, which is a PDF or image whose text prints the number of the invoice. The XML is then the data, and what lies
	beside it is attached as it is."""
	if not any(member.role == intake.DATA for member in members):
		return False
	return read_member(members) is None or not shows(number, text)


_AMOUNT = re.compile(r"\d{1,3}(?:[.,' \u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?(?!\d)|\d+(?:[.,]\d{1,2})?(?!\d)")


def amounts(text: object) -> set[Decimal]:
	"""The amounts a text prints, in the notations of invoices: `1.234,56`, `1,234.56`, `1 234,56`, `119.00`, `7`. A
	separator followed by three digits groups thousands; one followed by one or two digits at the end is the decimal
	mark."""
	found = set()
	for token in _AMOUNT.findall(str(text or "")):
		digits = re.sub(r"[.,' \u00a0\u202f]", "", token)
		head = re.match(r".*[.,](\d{1,2})$", token)
		value = f"{digits[: -len(head.group(1))]}.{head.group(1)}" if head else digits
		try:
			found.add(Decimal(value))
		except InvalidOperation:  # pragma: no cover - the pattern gives digits only
			continue
	return found


def text_differs(structure: Mapping[str, object], text: object) -> str | None:
	"""What the text layer of a PDF contradicts of the e-invoice it carries: its number (`number`), which the text must
	print, blanks, punctuation and case aside, and its total including VAT (`total_gross`), which must be among the
	amounts the text prints. A value the e-invoice does not give is not compared. None where nothing is contradicted."""
	document = structure.get("document") if isinstance(structure.get("document"), Mapping) else {}
	totals = structure.get("totals") if isinstance(structure.get("totals"), Mapping) else {}
	number = document.get("number")  # type: ignore[union-attr]
	gross = totals.get("total_gross")  # type: ignore[union-attr]
	missing = []
	if number and not shows(number, text):
		missing.append("number")
	if gross not in (None, "") and abs(Decimal(str(gross))) not in amounts(text):
		missing.append("total_gross")
	return ", ".join(missing) or None


def day_of(value: object) -> date | None:
	"""The day of a date or a moment; None for anything else."""
	if isinstance(value, datetime):
		return value.date()
	return value if isinstance(value, date) else None


def page_facts(content: bytes) -> dict[str, object]:
	"""The text layer and the pages of a file: the text where the layer is a text, the pages the document has and
	how many of them are sent as images. An image is one page, a file that cannot be read has no page."""
	layer = text.read(content)
	if layer.reason == text.NOT_A_PDF:
		total = 1 if pages.render(content).images else 0
		return {TEXT_FACT: None, "page_total": total or None, "page_count": total or None}
	total = len(layer.pages)
	return {
		TEXT_FACT: layer.text if layer.has_text else None,
		"page_total": total or None,
		"page_count": min(total, pages.PAGE_CAP) or None,
	}


def facts(
	company: str,
	received: object,
	members: Sequence[intake.Member],
	content: bytes | None,
	master: CompanyMasterData | None,
	currency: str | None = None,
	closed_through: object = None,
	xml_number: object = None,
	embedded: Mapping[str, object] | None = None,
	cross_check: bool = False,
) -> dict[str, object]:
	"""The facts of the document: the company and the day, the master data of the company as the block the model is
	given, the currency of the company and the day its books are closed through, whether the company cross-checks its
	e-invoices, and, where the bundle has a file to read and its bytes were read, the file, its text and its pages."""
	found: dict[str, object] = {
		CROSS_CHECK_FACT: cross_check is True,
		COMPANY_FACT: company,
		RECEIVED_FACT: day_of(received),
		MASTER_FACT: structure_templates.company_block(master) or None,
		PRINTED_NAMES_FACT: "\n".join(master.company.further_names) or None if master else None,
		CURRENCY_FACT: currency or None,
		CLOSED_FACT: day_of(closed_through),
		"routed_from": None,
	}
	member = read_member(members)
	if member is None or content is None:
		alone = einvoice_only(members, xml_number, None)
		return found | {
			FILE_FACT: None,
			TEXT_FACT: None,
			"page_count": None,
			"page_total": None,
			EINVOICE_FACT: alone,
			EINVOICE_DATA_FACT: alone,
			TEXT_DIFFERS_FACT: None,
		}
	read = page_facts(content)
	alone = einvoice_only(members, xml_number, read[TEXT_FACT])
	carried = embedded is not None and not alone
	return (
		found
		| {
			FILE_FACT: member.file,
			EINVOICE_FACT: alone,
			EINVOICE_DATA_FACT: alone or carried,
			TEXT_DIFFERS_FACT: text_differs(embedded, read[TEXT_FACT])
			if carried and read[TEXT_FACT]
			else None,  # type: ignore[arg-type]
		}
		| read
	)
