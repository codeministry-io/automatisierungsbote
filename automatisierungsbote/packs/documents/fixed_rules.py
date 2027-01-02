"""The fixed rules for a document that has been read: what the law or the company's master data decide, so that the
model is never asked to decide it, and what is held for a person when an answer contradicts it.

The input is the structured reading of a document, a plain dict with the sections `document`, `seller`, `buyer`,
`addressee`, `vat_breakdown` and `lines`, and the company's master data as values. `fixed_rules` runs before the model
is asked and returns what is fixed (`Rules.tax_case`), what the model may choose among (`Rules.tax_choices`), which
lines are devices (`Rules.hardware`) or that the document is held (`Rules.held`). `check_answer` runs after the model
has answered and holds an answer that contradicts the rules. Every `Decision` carries a `Code`, which is part of the
public contract and is never renamed, and string details; no decision carries free text.

The rules and what they rest on:

- The addressee must be the company (UStAE 15.2a Abs. 3 Satz 1). An invoice of a small amount need not name the
  recipient (§ 33 UStDV): a domestic till receipt or invoice in EUR up to 250 that names no buyer is not held for it;
  a check of the draft has a person confirm that it belongs to the company.
- The seat of the issuer decides reverse charge (§ 3a Abs. 2, § 13b Abs. 1, 2 Nr. 1, Abs. 5 Satz 1 UStG): the printed
  address first, the country of the VAT ID where no country is printed. Where both name different regions, the seat is
  unclear and the document is held.
- Domestic VAT that a foreign issuer prints is never input tax (§ 14c Abs. 1, § 15 Abs. 1 Satz 1 Nr. 1 UStG; UStAE
  14c.1 Abs. 1 Satz 6 und 7, 15.2 Abs. 1). Where such an issuer prints domestic VAT, the model only tells goods from
  a service (reverse charge); goods are held for a person, whether the seller sits in the Union or in a third country,
  unless the answer is the domestic case and the invoice carries a domestic tax number or VAT ID (§ 3c Abs. 1
  Satz 3, § 14 Abs. 4 Satz 1 Nr. 2 UStG; UStAE 1a.1 Abs. 2, 14.5 Abs. 5 Satz 1).
- The VAT category of the breakdown (or of the lines, where the breakdown names none) decides what the seat leaves
  open. A reverse charge (AE) of a domestic issuer, or the printed wording of § 13b UStG, is the domestic reverse charge
  (§ 13b Abs. 2 Nr. 4, 5, 7 to 11 UStG); a domestic issuer that charges VAT and names a reverse charge in the same
  document is held. Goods exported by a third-country issuer (G) are imported by the company: the import VAT is owed to
  customs and is not on the supplier's invoice (§ 1 Abs. 1 Nr. 4, § 21 UStG), so the document is held for a person. An
  intra-community supply (K) can only come from the Union and an export (G) only from a third country; anything else
  holds the document.
- Insurance tax is no value added tax and no input tax (§ 4 Nr. 10 Buchst. a, § 15 Abs. 1 Satz 1 Nr. 1 UStG; § 1
  Abs. 1, § 6 Abs. 1 VersStG).
- A device of the list of the Federal Ministry of Finance is a fixed asset with a useful life of one year whatever its
  price (BMF letter of 22 February 2022, Rz. 1, 1.1, 1.2, 1.4); any other durable movable good is an asset above a net
  price per piece of 800 EUR and an expense up to it (§ 6 Abs. 2 EStG)."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from functools import lru_cache

HOME_COUNTRY = "DE"
EU_MEMBER_STATES = frozenset(
	{"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IT"}
	| {"LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK", "XI"}
)
"""The countries whose seat makes an issuer a seller of the Union: the member states, and Northern Ireland (`XI`) for
goods, which a VAT ID with that prefix shows."""
VAT_ID_PREFIX_COUNTRY = {"EL": "GR"}
"""A VAT ID prefix that differs from the ISO code of its country."""
NO_COUNTRY_PREFIXES = frozenset({"EU"})
"""The prefix of a non-Union OSS number, which says nothing about the seat of the issuer."""

LOW_VALUE_LIMIT = Decimal("800")
"""The net price per piece up to which a durable movable good is an expense (§ 6 Abs. 2 EStG)."""
RECORD_FREE_LIMIT = Decimal(250)
"""The net price per piece up to which a low-value good needs no record of its own (§ 6 Abs. 2 Satz 4 EStG); above it,
up to `LOW_VALUE_LIMIT`, it is written off at once but kept on a record or account of its own."""
SMALL_AMOUNT_LIMIT = Decimal(250)
SMALL_AMOUNT_CURRENCY = "EUR"
SMALL_AMOUNT_TYPES = ("invoice", "receipt")
"""An invoice of a small amount (§ 33 UStDV): up to 250 EUR gross, which need name neither the recipient nor a number."""
NOT_PRINTED = "not_printed"
HARDWARE_USEFUL_LIFE_YEARS = 1
"""The useful life of a device of the ministry list (BMF letter of 22 February 2022, Rz. 1.1)."""

DOMESTIC_VAT_ID_PATTERN = r"DE\d{9}"
DOMESTIC_TAX_NUMBER_PATTERN = r"\d{2,3}/\d{3}/\d{4,5}"
"""The shapes of a domestic VAT ID and a domestic tax number (Steuernummer, with its slashes), which an invoice names
(§ 14 Abs. 4 Satz 1 Nr. 2 UStG)."""

DEVICE_TERMS = (
	r"notebook",
	r"laptop",
	r"macbook",
	r"thinkpad",
	r"desktop[- ]?(?:pc|computer)",
	r"workstation",
	r"mini[- ]?pc",
	r"thin[- ]?client",
	r"nas",
	r"server",
	r"monitor",
	r"bildschirm",
	r"tastatur",
	r"keyboard",
	r"maus",
	r"mouse",
	r"drucker",
	r"printer",
	r"scanner",
	r"webcam",
	r"docking[- ]?station",
)
"""The devices of the ministry list, as whole words (regular expressions, matched without regard to case) of the name
of a line, and of nothing else of it."""
ACCESSORY_TERMS = (
	r"kabel",
	r"cable",
	r"adapter",
	r"netzteil",
	r"ladeger(?:ä|ae)t",
	r"charger",
	r"h(?:ü|ue)lle",
	r"tasche",
	r"sleeve",
	r"\bcase\b",
	r"ständer",
	r"halter",
	r"\bhub\b",
	r"\bkvm\b",
	r"\bssd\b",
	r"\bhdd\b",
	r"nvme",
	r"festplatte",
	r"regal",
	r"fachboden",
	r"schraube",
	r"gewinde",
)
"""What sits beside a device and is none (regular expressions, matched as part of a word in the name of a line)."""
CONSUMABLE_TERMS = (r"filament", r"kleber", r"spray", r"papier", r"toner", r"tinte", r"patrone")
"""What a device uses up and is none (the same)."""
COMPATIBILITY_PATTERN = r"\b(?:für|for|kompatibel|compatible|zubehör)\b.*\b(?:server|laptop|notebook|macbook|drucker|printer|monitor)\b"
"""A name that says it is for a device and names no device of its own."""
RENTAL_TERMS = (
	r"\bvps\b",
	r"dedicated",
	r"hosting",
	r"cloud",
	r"auction",
	r"storage box",
	r"ip-adresse",
	r"abrechnung",
	r"vertrag",
	r"gebühr",
	r"monat",
	r"miete",
	r"zeitraum",
	r"\(\d{2}/\d{4}\)",
)
"""What marks a rented server or a billing period (the same), in the name and in the description of a line."""
INSURANCE_TAX_TERMS = (r"versicherungs?steuer", r"insurance (?:premium )?tax")
REVERSE_CHARGE_TERMS = (
	r"13b",
	r"steuerschuldnerschaft des leistungsempf(?:ä|ae)ngers",
	r"reverse[- ]charge",
	r"umkehr der steuerschuld",
)
"""What a document prints where the recipient owes the tax (regular expressions, matched without regard to case)."""
REVERSE_CHARGE_CATEGORY = "reverse_charge"
INTRA_COMMUNITY_CATEGORY = "intra_community"
EXPORT_CATEGORY = "export"
"""What a document prints where the tax in it is insurance tax (regular expressions, matched without regard to
case)."""

COMPANY = "company"
"""What the master data say of an addressee that is the company; every other value (`other_group_entity`, `person`,
`neither`, `not_printed`) is not."""

DOMESTIC = "domestic"
EU_GOODS = "eu_goods"
EU_SERVICE_RC = "eu_service_rc"
THIRD_COUNTRY_RC = "third_country_rc"
THIRD_COUNTRY_GOODS = "third_country_goods"
DOMESTIC_RC = "domestic_rc"
"""The reverse charge of a domestic issuer (§ 13b Abs. 2 Nr. 4, 5, 7 to 11 UStG): construction services, cleaning of
buildings, scrap and the other domestic cases. Only the rules fix it, from the category or the wording the document
prints; it is never offered to the model."""
NO_TAX = "no_tax"
UNKNOWN = "unknown"
TAX_CASES = (DOMESTIC, EU_GOODS, EU_SERVICE_RC, THIRD_COUNTRY_RC, NO_TAX)
"""The tax cases an answer may name; `unknown` is the answer that a person decides."""
GOODS_CASES = frozenset({DOMESTIC, EU_GOODS, THIRD_COUNTRY_GOODS})
"""The tax cases that treat the supply as goods. `third_country_goods` is an answer only where a third-country seller
printed domestic VAT: the model tells goods from a service by it, and the tax treatment of such goods for a business
recipient is not settled (import scheme for small consignments, marketplace as deemed supplier)."""


class Code(StrEnum):
	"""The reason codes of the fixed rules of the documents pack. A code is part of the public contract."""

	ADDRESSEE_NOT_COMPANY = "addressee_not_company"
	SEAT_UNCLEAR = "seat_unclear"
	SEAT_UNKNOWN = "seat_unknown"
	VAT_UNREADABLE = "vat_unreadable"
	DOMESTIC_ISSUER = "domestic_issuer"
	REVERSE_CHARGE_EU = "reverse_charge_eu"
	REVERSE_CHARGE_THIRD_COUNTRY = "reverse_charge_third_country"
	FOREIGN_ISSUER_DOMESTIC_VAT = "foreign_issuer_domestic_vat"
	INSURANCE_TAX_NOT_INPUT_TAX = "insurance_tax_not_input_tax"
	HARDWARE_FIXED_ASSET = "hardware_fixed_asset"
	ANSWER_UNKNOWN = "answer_unknown"
	TAX_CASE_CONTRADICTS_RULE = "tax_case_contradicts_rule"
	FOREIGN_GOODS_DOMESTIC_VAT = "foreign_goods_domestic_vat"
	ASSET_RULE_CONTRADICTED = "asset_rule_contradicted"
	ASSET_VALUE_UNKNOWN = "asset_value_unknown"
	DUPLICATE_DOCUMENT = "duplicate_document"
	DUPLICATE_TYPE_CONFLICT = "duplicate_type_conflict"
	DUPLICATE_NOT_CHECKABLE = "duplicate_not_checkable"
	NOT_A_DUPLICATE = "not_a_duplicate"
	CREDIT_NOTE_SIGN_FROM_TYPE = "credit_note_sign_from_type"
	DOCUMENT_TYPE_HAS_NO_SIGN = "document_type_has_no_sign"
	AMOUNT_INCONSISTENT = "amount_inconsistent"
	VAT_REFUND_CREDIT_NOTE = "vat_refund_credit_note"
	VAT_REFUND_WITHOUT_REFERENCE = "vat_refund_without_reference"
	VAT_REFUND_SEAT_NOT_FOREIGN = "vat_refund_seat_not_foreign"
	REVERSE_CHARGE_DOMESTIC = "reverse_charge_domestic"
	THIRD_COUNTRY_GOODS_IMPORT = "third_country_goods_import_vat"
	VAT_CATEGORY_CONTRADICTS_SEAT = "vat_category_contradicts_seat"
	VAT_CATEGORIES_MIXED = "vat_categories_mixed"


class Effect(StrEnum):
	"""What a decision does to the document."""

	HOLD = "hold"
	"""A person decides; nothing is booked."""
	FIXED = "fixed"
	"""A value is decided; the model is not asked for it."""
	ALLOWED = "allowed"
	"""The model may choose among the values named."""
	ATTACH = "attach"
	"""The document is attached to one that exists and is not booked again."""
	PROPOSE = "propose"
	"""A change to another document is proposed, which a person confirms."""
	NONE = "none"
	"""The rule does not apply."""


@dataclass(frozen=True)
class Decision:
	"""What one rule decides, and why: a code, an effect, the tax case or the tax cases it names, and string details
	that the engine shows."""

	code: Code
	effect: Effect
	tax_case: str | None = None
	tax_choices: tuple[str, ...] = ()
	detail: Mapping[str, str] = field(default_factory=dict)


def hold(code: Code, **detail: object) -> Decision:
	"""A decision that holds the document for a person."""
	return Decision(code, Effect.HOLD, detail={key: str(value) for key, value in detail.items()})


def is_asset_account(account: str) -> bool:
	"""Whether an account number is a fixed asset account: class 0 of the standard charts SKR03 and SKR04."""
	return account.startswith("0")


@dataclass(frozen=True)
class Parameters:
	"""What the rules take as parameters: the company's country, the countries of the Union, the limit of a low-value
	good, the useful life of a device, the terms of the device list and the others, and what tells an asset account."""

	home_country: str = HOME_COUNTRY
	eu_countries: frozenset[str] = EU_MEMBER_STATES
	low_value_limit: Decimal = LOW_VALUE_LIMIT
	record_free_limit: Decimal = RECORD_FREE_LIMIT
	hardware_useful_life_years: int = HARDWARE_USEFUL_LIFE_YEARS
	device_terms: tuple[str, ...] = DEVICE_TERMS
	accessory_terms: tuple[str, ...] = (*ACCESSORY_TERMS, *CONSUMABLE_TERMS, COMPATIBILITY_PATTERN)
	rental_terms: tuple[str, ...] = RENTAL_TERMS
	insurance_tax_terms: tuple[str, ...] = INSURANCE_TAX_TERMS
	reverse_charge_terms: tuple[str, ...] = REVERSE_CHARGE_TERMS
	domestic_vat_id_pattern: str = DOMESTIC_VAT_ID_PATTERN
	domestic_tax_number_pattern: str = DOMESTIC_TAX_NUMBER_PATTERN
	asset_account: Callable[[str], bool] = is_asset_account
	small_amount_limit: Decimal = SMALL_AMOUNT_LIMIT
	small_amount_currency: str = SMALL_AMOUNT_CURRENCY


DEFAULTS = Parameters()


@dataclass(frozen=True)
class Rules:
	"""The outcome of `fixed_rules`: the decisions, and from them the fixed tax case (or None), the tax cases the model
	may choose among (none when the document is held), the tax cases in which the VAT printed on the document may be
	input tax, the numbers of the lines that are devices (counted from 1), whether a foreign issuer printed VAT, and
	whether the invoice names a domestic tax number or VAT ID, and the region of the seat (`home`, `eu`, `third`, or
	empty where it is not known)."""

	decisions: tuple[Decision, ...]
	tax_case: str | None = None
	tax_choices: tuple[str, ...] = ()
	input_tax_cases: frozenset[str] = frozenset()
	hardware: tuple[int, ...] = ()
	foreign_vat: bool = False
	domestic_tax_id: bool = False
	seat_region: str = ""

	@property
	def held(self) -> bool:
		return any(decision.effect is Effect.HOLD for decision in self.decisions)

	@property
	def codes(self) -> tuple[Code, ...]:
		return tuple(decision.code for decision in self.decisions)


class Treatment(StrEnum):
	"""How a line is carried: as a device of one year, as an asset, as an expense, or not yet decided."""

	FIXED_ASSET_1Y = "fixed_asset_1y"
	ASSET = "asset"
	EXPENSE = "expense"
	UNDECIDED = "undecided"
	VALUE_UNKNOWN = "value_unknown"


class Unreadable(ValueError):
	"""A number of the reading that is no number."""


# ---------------------------------------------------------------- reading the dict


def section(reading: Mapping[str, object], key: str) -> Mapping[str, object]:
	"""A section of the reading that is an object; any other value of it is an empty section."""
	value = reading.get(key)
	return value if isinstance(value, Mapping) else {}


def rows(reading: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
	"""The rows of a list of the reading that are objects."""
	value = reading.get(key)
	return [row for row in value if isinstance(row, Mapping)] if isinstance(value, list) else []


def text(values: Mapping[str, object], key: str) -> str:
	"""A value of the reading as text without the blanks around it; nothing is an empty text."""
	value = values.get(key)
	return "" if value is None else str(value).strip()


def decimal(value: object) -> Decimal | None:
	"""An amount or rate of the reading; nothing is None, and a text that is no finite number is unreadable."""
	written = "" if value is None else str(value).strip()
	if not written:
		return None
	try:
		number = Decimal(written)
	except InvalidOperation:
		raise Unreadable(written) from None
	if not number.is_finite():
		raise Unreadable(written)
	return number


def decimal_or_none(value: object) -> Decimal | None:
	"""An amount or rate of the reading, None where it is missing or no number."""
	try:
		return decimal(value)
	except Unreadable:
		return None


# ---------------------------------------------------------------- the seat of the issuer


@lru_cache(maxsize=64)
def _words(terms: tuple[str, ...], whole: bool) -> re.Pattern[str]:
	joined = "|".join(terms)
	return re.compile(rf"\b(?:{joined})\b" if whole else joined, re.IGNORECASE)


def vat_id_country(vat_id: str) -> str:
	"""The country a VAT ID names by its prefix; a non-Union OSS number or a number without a prefix names none."""
	prefix = re.sub(r"[^0-9A-Za-z]", "", vat_id).upper()[:2]
	if not prefix.isalpha() or prefix in NO_COUNTRY_PREFIXES:
		return ""
	return VAT_ID_PREFIX_COUNTRY.get(prefix, prefix)


def printed_country(seller: Mapping[str, object]) -> str:
	"""The country the printed address names as an ISO code; a name of a country is not read here."""
	code = text(seller, "country").upper()
	return VAT_ID_PREFIX_COUNTRY.get(code, code) if len(code) == 2 and code.isalpha() else ""


class Region(StrEnum):
	HOME = "home"
	EU = "eu"
	THIRD = "third"


def region_of(country: str, params: Parameters = DEFAULTS) -> Region:
	"""The region of a country, from the company's: its own, the rest of the Union, or a third country."""
	if country == params.home_country:
		return Region.HOME
	return Region.EU if country in params.eu_countries else Region.THIRD


@dataclass(frozen=True)
class Seat:
	"""The seat of the issuer: the country (empty if none is named), the countries the address and the VAT ID name, and
	whether they name different regions."""

	country: str
	printed: str
	vat_id: str
	conflict: bool


def seat_of(reading: Mapping[str, object], params: Parameters = DEFAULTS) -> Seat:
	"""The printed address decides; the country of the VAT ID decides where no country is printed. An address and a VAT
	ID of different regions leave the seat unclear."""
	seller = section(reading, "seller")
	printed, by_id = printed_country(seller), vat_id_country(text(seller, "vat_id"))
	conflict = bool(printed and by_id and region_of(printed, params) is not region_of(by_id, params))
	return Seat(printed or by_id, printed, by_id, conflict)


def domestic_tax_id(reading: Mapping[str, object], params: Parameters = DEFAULTS) -> bool:
	"""Whether the issuer names a domestic VAT ID or a domestic tax number on the invoice."""
	seller = section(reading, "seller")
	vat_id = re.sub(r"[^0-9A-Za-z]", "", text(seller, "vat_id")).upper()
	number = re.sub(r"\s+", "", text(seller, "tax_number"))
	return bool(
		re.fullmatch(params.domestic_vat_id_pattern, vat_id)
		or re.fullmatch(params.domestic_tax_number_pattern, number)
	)


def small_amount(reading: Mapping[str, object], params: Parameters = DEFAULTS) -> bool:
	"""Whether the document is an invoice of a small amount (§ 33 UStDV): an invoice or a receipt of a domestic seller
	(the seat is not unclear) in EUR with a gross total above 0 and up to the limit."""
	document = section(reading, "document")
	seat = seat_of(reading, params)
	gross = decimal_or_none(section(reading, "totals").get("total_gross"))
	return (
		text(document, "type") in SMALL_AMOUNT_TYPES
		and text(document, "currency").upper() == params.small_amount_currency
		and not seat.conflict
		and seat.country == params.home_country
		and gross is not None
		and 0 < abs(gross) <= params.small_amount_limit
	)


def buyer_printed(reading: Mapping[str, object]) -> bool:
	"""Whether the document prints a buyer, by name or by VAT ID."""
	buyer = section(reading, "buyer")
	return bool(text(buyer, "name") or text(buyer, "vat_id"))


def unnamed_small_amount(
	reading: Mapping[str, object], master_kind: str, params: Parameters = DEFAULTS
) -> bool:
	"""Whether the document is an invoice of a small amount that names no recipient: no buyer is printed, and neither
	the master data nor the reading take the addressee for anything but not printed."""
	read_kind = text(section(reading, "addressee"), "kind")
	return (
		master_kind == NOT_PRINTED
		and read_kind in ("", NOT_PRINTED)
		and not buyer_printed(reading)
		and small_amount(reading, params)
	)


def vat_charged(reading: Mapping[str, object]) -> bool:
	"""Whether a row of the VAT breakdown charges tax: a rate above 0 and an amount other than 0."""
	for row in rows(reading, "vat_breakdown"):
		rate, amount = decimal(row.get("rate")), decimal(row.get("tax_amount"))
		if rate is not None and rate > 0 and amount is not None and amount != 0:
			return True
	return False


def prints_insurance_tax(reading: Mapping[str, object], params: Parameters = DEFAULTS) -> bool:
	"""Whether the document names insurance tax in its notes, its exemption reasons or its lines."""
	found = _words(params.insurance_tax_terms, False)
	texts = [text(note, "text") for note in rows(section(reading, "document"), "notes")]
	texts += [text(row, "exemption_reason") for row in rows(reading, "vat_breakdown")]
	texts += [text(line, key) for line in rows(reading, "lines") for key in ("item_name", "description")]
	return any(found.search(each) for each in texts)


def vat_categories(reading: Mapping[str, object]) -> frozenset[str]:
	"""The VAT categories the breakdown names; those of the lines where the breakdown names none."""
	found = frozenset(text(row, "category") for row in rows(reading, "vat_breakdown")) - {""}
	return found or frozenset(text(line, "vat_category") for line in rows(reading, "lines")) - {""}


def names_reverse_charge(reading: Mapping[str, object], params: Parameters = DEFAULTS) -> bool:
	"""Whether the category or the printed wording of the document says that the recipient owes the tax."""
	if REVERSE_CHARGE_CATEGORY in vat_categories(reading):
		return True
	found = _words(params.reverse_charge_terms, False)
	texts = [text(note, "text") for note in rows(section(reading, "document"), "notes")]
	texts += [text(row, "exemption_reason") for row in rows(reading, "vat_breakdown")]
	return any(found.search(each) for each in texts)


def _contradicting(categories: frozenset[str], region: Region) -> str | None:
	"""The category that cannot come from an issuer of the region: an intra-community supply only comes from the
	Union, an export only from a third country."""
	if INTRA_COMMUNITY_CATEGORY in categories and region is not Region.EU:
		return INTRA_COMMUNITY_CATEGORY
	if EXPORT_CATEGORY in categories and region is not Region.THIRD:
		return EXPORT_CATEGORY
	return None


# ---------------------------------------------------------------- devices and assets


def is_hardware(line: Mapping[str, object], params: Parameters = DEFAULTS) -> bool:
	"""Whether the name of the line is a device of the ministry list. Only the name counts: an accessory, a consumable
	or a device that is merely named as what a thing is for is none, and neither is a rented server, which the name
	or the description of the line shows."""
	name = text(line, "item_name")
	if not _words(params.device_terms, True).search(name):
		return False
	if _words(params.accessory_terms, False).search(name):
		return False
	return not _words(params.rental_terms, False).search(f"{name} {text(line, 'description')}")


def net_per_piece(line: Mapping[str, object]) -> Decimal | None:
	"""The net price of one piece: the unit price, else the net amount of the line divided by its quantity; nothing if
	neither is read."""
	try:
		unit = decimal(line.get("unit_net_price"))
		if unit is not None:
			return abs(unit)
		net, quantity = decimal(line.get("line_net_amount")), decimal(line.get("quantity"))
	except Unreadable:
		return None
	if net is None or quantity is None or quantity <= 0:
		return None
	return abs(net) / quantity


def asset_treatment(
	line: Mapping[str, object], durable: str, hardware: bool, params: Parameters = DEFAULTS
) -> Treatment:
	"""How a line is carried. A device is a fixed asset of one year; any other line is an asset above the limit of the
	net price per piece if the model says it is a durable good (`yes`), an expense up to it, and an expense if the model
	says it is not (`no`). Without an answer the line is undecided, and a durable good without a price is unknown."""
	if hardware:
		return Treatment.FIXED_ASSET_1Y
	if durable == "no":
		return Treatment.EXPENSE
	if durable != "yes":
		return Treatment.UNDECIDED
	price = net_per_piece(line)
	if price is None:
		return Treatment.VALUE_UNKNOWN
	return Treatment.ASSET if price > params.low_value_limit else Treatment.EXPENSE


# ---------------------------------------------------------------- before the model is asked


def fixed_rules(reading: Mapping[str, object], master_kind: str, params: Parameters = DEFAULTS) -> Rules:
	"""What is decided before the model is asked. `master_kind` is what the company's master data say the addressee
	is: `company`, `other_group_entity`, `person`, `neither` or `not_printed`."""
	read_kind = text(section(reading, "addressee"), "kind")
	unnamed = unnamed_small_amount(reading, master_kind, params)
	if not unnamed and (master_kind != COMPANY or (read_kind and read_kind != COMPANY)):
		return Rules((hold(Code.ADDRESSEE_NOT_COMPANY, master=master_kind, reading=read_kind or "none"),))
	hardware = tuple(
		number for number, line in enumerate(rows(reading, "lines"), 1) if is_hardware(line, params)
	)
	decisions: list[Decision] = []
	if hardware:
		detail = {
			"lines": ",".join(str(number) for number in hardware),
			"useful_life_years": str(params.hardware_useful_life_years),
		}
		decisions.append(Decision(Code.HARDWARE_FIXED_ASSET, Effect.FIXED, detail=detail))
	if prints_insurance_tax(reading, params):
		decisions.append(Decision(Code.INSURANCE_TAX_NOT_INPUT_TAX, Effect.FIXED, NO_TAX, (NO_TAX,)))
		return Rules(tuple(decisions), NO_TAX, (NO_TAX,), frozenset(), hardware)
	seat = seat_of(reading, params)
	if seat.conflict:
		return Rules((hold(Code.SEAT_UNCLEAR, vat_id=seat.vat_id, printed=seat.printed),))
	region = region_of(seat.country, params)
	if not seat.country:
		decisions.append(Decision(Code.SEAT_UNKNOWN, Effect.ALLOWED, tax_choices=TAX_CASES))
		return Rules(tuple(decisions), None, TAX_CASES, frozenset({DOMESTIC}), hardware)
	categories = vat_categories(reading)
	contradicting = _contradicting(categories, region)
	if contradicting:
		return Rules((hold(Code.VAT_CATEGORY_CONTRADICTS_SEAT, category=contradicting, seat=seat.country),))
	if region is Region.HOME and names_reverse_charge(reading, params):
		return _domestic_reverse_charge(reading, decisions, hardware, seat.country)
	if region is Region.HOME:
		choices = (DOMESTIC, NO_TAX)
		decisions.append(Decision(Code.DOMESTIC_ISSUER, Effect.ALLOWED, tax_choices=choices))
		return Rules(tuple(decisions), None, choices, frozenset({DOMESTIC}), hardware)
	try:
		charged = vat_charged(reading)
	except Unreadable:
		return Rules((hold(Code.VAT_UNREADABLE),))
	if region is Region.THIRD and not charged and EXPORT_CATEGORY in categories:
		return Rules((hold(Code.THIRD_COUNTRY_GOODS_IMPORT, seat=seat.country),))
	named = domestic_tax_id(reading, params)
	cases = frozenset({DOMESTIC}) if charged and named else frozenset()
	fixed: str | None = None
	if region is Region.EU:
		code = Code.FOREIGN_ISSUER_DOMESTIC_VAT if charged else Code.REVERSE_CHARGE_EU
		choices = (DOMESTIC, EU_GOODS, EU_SERVICE_RC) if charged else (EU_GOODS, EU_SERVICE_RC)
	elif charged:
		code, choices = Code.FOREIGN_ISSUER_DOMESTIC_VAT, (THIRD_COUNTRY_RC, THIRD_COUNTRY_GOODS)
		choices += (DOMESTIC,) if named else ()
	else:
		code, fixed, choices = Code.REVERSE_CHARGE_THIRD_COUNTRY, THIRD_COUNTRY_RC, (THIRD_COUNTRY_RC,)
	detail = {"seat": seat.country, "region": region.value}
	decisions.append(Decision(code, Effect.FIXED if fixed else Effect.ALLOWED, fixed, choices, detail))
	return Rules(tuple(decisions), fixed, choices, cases, hardware, charged, named, region.value)


def _domestic_reverse_charge(
	reading: Mapping[str, object], decisions: list[Decision], hardware: tuple[int, ...], country: str
) -> Rules:
	"""The domestic reverse charge, fixed; held where the document charges VAT as well."""
	try:
		charged = vat_charged(reading)
	except Unreadable:
		return Rules((hold(Code.VAT_UNREADABLE),))
	if charged:
		return Rules((hold(Code.VAT_CATEGORIES_MIXED, seat=country),))
	detail = {"seat": country, "region": Region.HOME.value}
	decisions.append(
		Decision(Code.REVERSE_CHARGE_DOMESTIC, Effect.FIXED, DOMESTIC_RC, (DOMESTIC_RC,), detail)
	)
	return Rules(
		tuple(decisions), DOMESTIC_RC, (DOMESTIC_RC,), frozenset(), hardware, False, True, Region.HOME.value
	)


# ---------------------------------------------------------------- after the model has answered


def check_answer(
	rules: Rules,
	reading: Mapping[str, object],
	answer: Mapping[str, object],
	params: Parameters = DEFAULTS,
) -> tuple[Decision, ...]:
	"""Where an answer contradicts the rules, as decisions that hold the document; none if it respects them. The answer
	is `{"tax_case": ..., "lines": {number: {"account": ..., "asset": "yes" | "no" | ""}}}` with the numbers of the
	lines counted from 1. A document the rules held stays held."""
	if rules.held:
		return tuple(decision for decision in rules.decisions if decision.effect is Effect.HOLD)
	violations: list[Decision] = []
	tax_case = str(answer.get("tax_case") or "").strip()
	if tax_case in ("", UNKNOWN):
		violations.append(hold(Code.ANSWER_UNKNOWN))
	elif tax_case not in rules.tax_choices:
		violations.append(
			hold(Code.TAX_CASE_CONTRADICTS_RULE, answered=tax_case, allowed=",".join(rules.tax_choices))
		)
	elif (
		rules.foreign_vat and tax_case in GOODS_CASES and not (tax_case == DOMESTIC and rules.domestic_tax_id)
	):
		violations.append(hold(Code.FOREIGN_GOODS_DOMESTIC_VAT, answered=tax_case, origin=rules.seat_region))
	answered = answer.get("lines")
	answered = answered if isinstance(answered, Mapping) else {}
	for number, line in enumerate(rows(reading, "lines"), 1):
		given = answered.get(number)
		given = given if isinstance(given, Mapping) else {}
		account = text(given, "account")
		if not account:
			continue
		durable = text(given, "asset")
		treatment = asset_treatment(line, durable, number in rules.hardware, params)
		if treatment is Treatment.VALUE_UNKNOWN:
			violations.append(hold(Code.ASSET_VALUE_UNKNOWN, line=number))
		elif params.asset_account(account) is not (treatment in (Treatment.FIXED_ASSET_1Y, Treatment.ASSET)):
			violations.append(hold(Code.ASSET_RULE_CONTRADICTED, line=number, treatment=treatment.value))
	return tuple(violations)


def reverse_charge_cases(region: Region) -> tuple[str, ...]:
	"""The tax cases of a supply from a seat in the region that is reverse charge or an acquisition."""
	return (EU_GOODS, EU_SERVICE_RC) if region is Region.EU else (THIRD_COUNTRY_RC,)
