"""The values the chain reads of a site, as plain values without Frappe: the master data of the company, an account of
the chart, the tax templates of the company with the tax case each books, and a document seen before. The adapter of the
site (`chain_site.py`) reads the rows; what a row means is decided here, so that it is tested without a site.

**Tax templates.** A template is never recognised by its name: a company may rename them, and the standard ones are
named for what they are used for, not for what they post. It is recognised by what it posts, which its rows say: the
accounts, whether each adds or deducts, and the rates. A row of ERPNext's German set-up carries no rate; its rate is the
one the company's item tax templates give its account (`with_item_rates`), which is what ERPNext computes with.

- A template without rows books no tax.
- A template whose rows all add a rate on the net total to input tax accounts (accounts of the root type Asset) is
  domestic input tax.
- A template that adds input tax and deducts tax owed at the same rates is a reverse charge. Which one is told by the
  accounts: the accounts of the intra-community acquisition of goods (`eu_goods`) or those of § 13b UStG (a service of
  the Union or of a third country, which the standard templates post identically). An account is known by its number in
  the standard German charts (SKR03, SKR04 and the chart "Standard with numbers" of ERPNext, `ACCOUNT_ROLES`), and by
  the words 13b and innergem. in its name where it has no known number.
- Anything else, such as the import of goods with its import turnover tax, is not identified.

Which template a case takes, and where it comes from (`Identified.sources`): the template ERPNext's Tax Rule gives
the supplier where it posts the case (`tax_rule`); else, among templates that post the same, the one the supplier used
last (`supplier`) or the first by name (`only`); else, where templates of the case post differently, the one way of
posting that has a row for every rate the document prints (`rates`). Otherwise no template is identified for the case:
the case is then a proposal that names the case, never a wrong template.

The domestic case is taxed at the rates the document prints, so its template must have them. The template of the Tax
Rule stands only where it has a row for each of them, or where every domestic template posts alike; a rule that gives
the template of 19 % does not keep a document at 7 % from the template that has that rate. Where the templates that
have the printed rates post these rates to different accounts or in different directions, only the Tax Rule decides,
else none is identified: one of them may hold input tax that must not be deducted, and neither the supplier's last
invoice nor the number of its rows says which the document needs. Where they post them alike, those with exactly these
rates come first (the template of 7 % before one of 19 % and 7 %). A reverse charge is taxed at the German rate of
each line and not at what the seller prints, so its template is chosen as before. On the standard German charts the
cases domestic, `eu_goods`, `eu_service_rc` and `third_country_rc` are identified (the last two by the same template);
the tax case without tax needs no template; a company whose accounts have no standard numbers and no telling words in
their names identifies no reverse charge."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from automatisierungsbote.packs.documents import duplicates, fixed_rules, supplier
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.line_accounts import ChartAccount
from automatisierungsbote.packs.documents.structure_templates import (
	BankAccount,
	CompanyMasterData,
	Entity,
	Place,
)

ON_NET_TOTAL = "On Net Total"
ADD = "Add"
DEDUCT = "Deduct"
ASSET = "Asset"
LIABILITY = "Liability"

DOMESTIC_INPUT = "domestic_input"
IG_INPUT, IG_TAX = "ig_input", "ig_tax"
B13_INPUT, B13_TAX = "b13_input", "b13_tax"
ACCOUNT_ROLES: Mapping[str, str] = {
	**dict.fromkeys(("1576", "1571", "1406", "1401", "1520", "1521"), DOMESTIC_INPUT),
	**dict.fromkeys(("1574", "1572", "1404", "1402", "1530", "1531"), IG_INPUT),
	**dict.fromkeys(("1774", "1772", "3804", "3802", "2330", "2331"), IG_TAX),
	**dict.fromkeys(("1540", "1541", "1577", "1578", "1407", "1408"), B13_INPUT),
	**dict.fromkeys(("1787", "1785", "3837", "3835", "2340", "2341"), B13_TAX),
}
"""The standard German charts, by account number: the accounts of the tax templates of ERPNext for Germany."""
WORDS = (("13b", "b13"), ("innergem", "ig"))
"""What the name of an account says where its number is no standard one."""

NEEDS_TEMPLATE = (
	fixed_rules.DOMESTIC,
	fixed_rules.EU_GOODS,
	fixed_rules.EU_SERVICE_RC,
	fixed_rules.THIRD_COUNTRY_RC,
	fixed_rules.DOMESTIC_RC,
)
"""The tax cases that post tax and so need a template; the case without tax needs none."""


@dataclass(frozen=True)
class TaxRow:
	"""A row of a tax template: how the tax is charged, whether it is added or deducted, its rate, and the account it
	posts to with its number, its root type and its name, and the description and cost centre the row carries."""

	charge_type: str
	add_deduct: str
	rate: Decimal
	account: str = ""
	number: str = ""
	root_type: str = ""
	account_name: str = ""
	description: str = ""
	cost_center: str = ""
	item_rate: Decimal = Decimal(0)

	@property
	def effective(self) -> Decimal:
		"""The rate the row posts at: its own, and where that is 0 the rate the company's item tax templates give its
		account (`with_item_rates`). ERPNext's German templates leave the rate of the row at 0, and the item tax template
		of each item gives the rate."""
		return self.rate if self.rate > 0 else self.item_rate

	@property
	def role(self) -> str:
		"""What the account is in the standard charts: by its number, else by the words of its name; empty if unknown."""
		if self.number in ACCOUNT_ROLES:
			return ACCOUNT_ROLES[self.number]
		name = self.account_name.casefold()
		for word, kind in WORDS:
			if word in name:
				return f"{kind}_{'input' if self.root_type == ASSET else 'tax'}"
		return ""


@dataclass(frozen=True)
class TaxTemplate:
	"""A tax template of the company with its rows."""

	name: str
	rows: tuple[TaxRow, ...]


def _rated(rows: Iterable[TaxRow]) -> bool:
	return all(
		row.charge_type == ON_NET_TOTAL and row.add_deduct in (ADD, DEDUCT) and row.effective > 0
		for row in rows
	)


def kind_of(template: TaxTemplate) -> str | None:
	"""What a template posts: `none`, `domestic`, `eu_goods` or `b13`; None where its rows do not say."""
	rows = template.rows
	if not rows:
		return "none"
	if not _rated(rows):
		return None
	adds = [row for row in rows if row.add_deduct == ADD]
	deducts = [row for row in rows if row.add_deduct == DEDUCT]
	if not adds or any(row.root_type != ASSET for row in adds):
		return None
	roles = {row.role for row in rows} - {""}
	if not deducts:
		return "domestic" if roles <= {DOMESTIC_INPUT} else None
	same = {row.effective for row in adds} == {row.effective for row in deducts}
	if not same or any(row.root_type != LIABILITY for row in deducts):
		return None
	if roles and roles <= {IG_INPUT, IG_TAX}:
		return "eu_goods"
	if roles and roles <= {B13_INPUT, B13_TAX}:
		return "b13"
	return None


def signature(template: TaxTemplate) -> frozenset[tuple[str, str, Decimal]]:
	"""What a template posts, whatever it is called."""
	return frozenset((row.account, row.add_deduct, row.effective) for row in template.rows)


CASES_OF = {
	"domestic": (fixed_rules.DOMESTIC,),
	"eu_goods": (fixed_rules.EU_GOODS,),
	"b13": (fixed_rules.EU_SERVICE_RC, fixed_rules.THIRD_COUNTRY_RC, fixed_rules.DOMESTIC_RC),
}


def rate_key(rate: Decimal) -> str:
	"""A rate as the text that names it: 19, 7, 5.5, whatever zeros it was written with."""
	return format(rate.normalize(), "f")


@dataclass(frozen=True)
class ItemTaxTemplate:
	"""An item tax template of the company: for each tax account the rate it gives an item, in percent."""

	name: str
	rates: Mapping[str, Decimal]


def rates_in_accounts(template: TaxTemplate) -> bool:
	"""Whether a company carries its rates the way ERPNext's German localisation does: the rows of the template name
	the tax accounts but no rate (the rate of every row is 0), and the item tax template of each item row gives the
	rate. Otherwise the rows carry the rates."""
	return bool(template.rows) and all(row.rate == 0 and row.effective > 0 for row in template.rows)


def item_templates(template: TaxTemplate, candidates: Iterable[ItemTaxTemplate]) -> dict[Decimal, str]:
	"""The item tax template that gives each rate of a document template, by what it maps: it fits a rate where it gives
	every account of the template the rate of its row where that row is at the rate and 0 elsewhere. Templates that fit
	map alike, so the first by name stands. A rate where no template fits has none."""
	found: dict[Decimal, list[ItemTaxTemplate]] = {}
	for rate in sorted({row.effective for row in template.rows}):
		for candidate in candidates:
			if all(
				candidate.rates.get(row.account, Decimal(0))
				== (row.effective if row.effective == rate else Decimal(0))
				for row in template.rows
			):
				found.setdefault(rate, []).append(candidate)
	return {rate: min(fit.name for fit in fits) for rate, fits in found.items()}


def with_item_rates(
	templates: Iterable[TaxTemplate], items: Iterable[ItemTaxTemplate]
) -> tuple[TaxTemplate, ...]:
	"""The templates with the rate of each row that carries none: the one rate other than 0 the item tax templates give
	its account. An account they rate differently (19 in one, 7 in another, as the import turnover tax) or not at all
	keeps the rate it was handed with, which a site gives as 0."""
	items = tuple(items)

	def rated(row: TaxRow) -> TaxRow:
		rates = {item.rates.get(row.account, Decimal(0)) for item in items} - {Decimal(0)}
		if row.rate > 0 or len(rates) != 1:
			return row
		return replace(row, item_rate=rates.pop())

	return tuple(TaxTemplate(item.name, tuple(rated(row) for row in item.rows)) for item in templates)


TAX_RULE, SUPPLIER, ONLY, RATES = "tax_rule", "supplier", "only", "rates"
"""Where the template of a tax case comes from (`Identified.sources`)."""


@dataclass(frozen=True)
class Identified:
	"""The template to book each tax case with, where each comes from, and the cases no template was identified for."""

	templates: Mapping[str, TaxTemplate]
	missing: tuple[str, ...]
	sources: Mapping[str, str] = field(default_factory=dict)

	@property
	def names(self) -> dict[str, str]:
		"""The name of the template of each case; the case without tax is compared as a history line without a
		template (`history.NO_TAX`)."""
		return {fixed_rules.NO_TAX: NO_TAX} | {case: found.name for case, found in self.templates.items()}


def _adds_rates(template: TaxTemplate) -> frozenset[Decimal]:
	return frozenset(row.effective for row in template.rows if row.add_deduct == ADD)


def _posts(template: TaxTemplate, rates: frozenset[Decimal]) -> frozenset[tuple[str, str, Decimal]]:
	"""Where the template posts the tax of these rates: the account, the direction and the rate of each such row."""
	return frozenset(
		(row.account, row.add_deduct, row.effective) for row in template.rows if row.effective in rates
	)


def _choose(
	found: Sequence[TaxTemplate],
	preferred: Collection[str],
	rule: str | None,
	needed: frozenset[Decimal],
	by_rates: bool = False,
) -> tuple[TaxTemplate, str] | None:
	"""The template of one case among those that post it, and where it comes from (see the module). `by_rates` is for
	the case whose document prints the rates it is taxed at, the domestic one."""
	ruled = next((item for item in found if item.name == rule), None)
	several = len({signature(item) for item in found}) > 1
	if ruled is not None and not (by_rates and several and not needed <= _adds_rates(ruled)):
		return ruled, TAX_RULE
	narrowed = list(found)
	source = ONLY
	if several and needed:
		narrowed = [item for item in found if needed <= _adds_rates(item)]
		source = RATES
	if by_rates and needed:
		alike = len({_posts(item, needed) for item in narrowed}) == 1
		narrowed = [item for item in narrowed if _adds_rates(item) == needed] or narrowed
	else:
		alike = len({signature(item) for item in narrowed}) == 1
	if not alike:
		return None
	last = next((item for item in narrowed if item.name in preferred), None)
	return (last, SUPPLIER) if last is not None else (narrowed[0], source)


def identify(
	templates: Iterable[TaxTemplate],
	preferred: Collection[str] = (),
	rule: str | None = None,
	needed: frozenset[Decimal] = frozenset(),
) -> Identified:
	"""The template of each tax case that needs one, by what it posts, and where it comes from (see the module):
	`preferred` holds the template the supplier used last, `rule` the template ERPNext's Tax Rule gives the supplier,
	`needed` the rates other than 0 the document prints. A case whose templates cannot be told apart that way has
	none."""
	candidates: dict[str, list[TaxTemplate]] = {}
	for template in sorted(templates, key=lambda item: item.name):
		kind = kind_of(template)
		for case in CASES_OF.get(kind or "", ()):
			candidates.setdefault(case, []).append(template)
	chosen: dict[str, TaxTemplate] = {}
	sources: dict[str, str] = {}
	for case in NEEDS_TEMPLATE:
		picked = _choose(candidates.get(case, []), preferred, rule, needed, case == fixed_rules.DOMESTIC)
		if picked is not None:
			chosen[case], sources[case] = picked
	return Identified(chosen, tuple(case for case in NEEDS_TEMPLATE if case not in chosen), sources)


def chart_account(row: Mapping[str, object]) -> ChartAccount:
	"""An account of the chart from the fields of its row: `name`, `account_number`, `account_name`, `root_type`,
	`is_group` and `disabled`."""
	return ChartAccount(
		str(row["name"]),
		str(row.get("account_number") or ""),
		str(row.get("account_name") or row["name"]),
		str(row.get("root_type") or ""),
		bool(row.get("is_group")),
		bool(row.get("disabled")),
	)


def entity(
	row: Mapping[str, object],
	addresses: Sequence[str] = (),
	accounts: Sequence[BankAccount] = (),
	places: Sequence[Place] = (),
	further_names: Sequence[str] = (),
) -> Entity:
	"""A company as the master data hold it, from the fields `company_name`, `tax_id`, `email`, `phone_no` and
	`website`, with its addresses as lines and as places and its further names on documents."""
	return Entity(
		str(row.get("company_name") or row.get("name") or ""),
		vat_id=str(row.get("tax_id") or ""),
		email=str(row.get("email") or ""),
		phone=str(row.get("phone_no") or ""),
		website=str(row.get("website") or ""),
		addresses=tuple(addresses),
		bank_accounts=tuple(accounts),
		places=tuple(places),
		further_names=tuple(further_names),
	)


def master_data(
	company: Entity, group: Iterable[Entity] = (), others: Iterable[Entity] = ()
) -> CompanyMasterData:
	"""The master data the model is told of, the company and the other entities of the group, and the other companies
	of the site, which it is not told of."""
	return CompanyMasterData(company, tuple(group), others=tuple(others))


def seen_document(
	row: Mapping[str, object], supplier_record: supplier.SupplierRecord | None
) -> duplicates.SeenDocument:
	"""A purchase invoice that exists, as a document seen: its name, the keys of its seller (the supplier, its VAT ID
	and its name), its number as the supplier printed it, whether it is a return, its date (the supplier's, else the
	posting date) and its grand total."""
	named = {
		"seller": {
			"vat_id": supplier_record.vat_id if supplier_record else "",
			"name": supplier_record.supplier_name if supplier_record else "",
		}
	}
	return duplicates.SeenDocument(
		str(row["name"]),
		duplicates.seller_keys(named, str(row["supplier"])),
		str(row.get("bill_no") or ""),
		"credit_note" if row.get("is_return") else "invoice",
		row.get("bill_date") or row.get("posting_date"),  # type: ignore[arg-type]
		Decimal(str(row["grand_total"])).quantize(Decimal("0.01"))
		if row.get("grand_total") is not None
		else None,
	)
