"""The rule sheet of the step that assigns an account to each line of a document: sixteen rules of tax and
accounting, each with its source (a statute, an administrative guideline) and marked `FIXED` or `MODEL`.

`FIXED` says that the program has decided the point before the model is asked and checks the answer again
afterwards (`fixed_rules.py`); the model may not contradict it. `MODEL` says that the model decides, using the rule,
and answers `unknown` or says it is not sure of the account of a line where the rule says so. The sheet is the guidance of the template
`documents.line_accounts`; its wording is what the template asks, so a change of the text is a new version
(`SHEET_VERSION`), which the request names and a test pins together with the SHA-256 of the text.

The sheet is offered to the operator as the block `rule_sheet`, on by default, so that it can later be
ticked off for a question."""

from automatisierungsbote.core.context import text_hash

SHEET_VERSION = "sheet-2027-01-02-a"
"""The version of the text below. A change of a word is a new version."""
BLOCK_NAME = "rule_sheet"
BLOCK_TITLE = "Rule sheet"
"""The name and the title of the block the sheet is: `line_accounts.SHEET_BLOCK`, on until an operator ticks it off."""

RULE_SHEET = """DECISION SHEET (read with the record; a rule of law names its statute or guidance, a rule of practice is marked as such)
FIXED = the program has already decided it and shows it in the record as "fixed" or restricts your choices; do not contradict it.
MODEL = you decide, using the rule. If a rule below says "answer unknown", give tax_case "unknown" (or, for a line, your most likely account with sure "no"): a person decides.

Tax case
1. FIXED. The addressee must be the company. A document addressed to another entity or a private person is not booked here
   (UStAE 15.2a Abs. 3 S. 1: the invoice must name the recipient of the supply).
2. FIXED (third country) / MODEL (EU: goods or service). A service from an issuer seated outside Germany is reverse charge by the
   issuer's seat: third country -> third_country_rc, EU -> eu_service_rc (§ 3a Abs. 2, § 13b Abs. 1, 2 Nr. 1, Abs. 5 S. 1 UStG).
   The seat is decided as in rule 4. FIXED: goods a third-country issuer exports are imported by the company; the import VAT is
   owed to customs (§ 1 Abs. 1 Nr. 4, § 21 UStG), so the program holds them. FIXED: a German issuer that names a reverse charge
   (§ 13b Abs. 2 Nr. 4, 5, 7 to 11 UStG, such as construction) is domestic_rc.
3. FIXED. If German VAT is printed by such an issuer, it is cost and never input tax: the issuer owes it under § 14c Abs. 1 UStG, and
   input tax is only the tax legally owed (§ 15 Abs. 1 S. 1 Nr. 1 UStG; UStAE 14c.1 Abs. 1 S. 6-7, 15.2 Abs. 1).
4. FIXED. The seat of the issuer is the country of its printed address; only where no country is printed, the country of its VAT ID
   names the seat. A registration number of a one-stop-shop scheme (prefix EU) says nothing about the seat. A VAT ID whose country
   lies in another region (Germany, the rest of the EU, a third country) than the printed address is a conflict: the seat is unclear
   and the document is held (§ 13b Abs. 7 UStG: an issuer is seated abroad if it has no seat, management or establishment in Germany).
5. FIXED (held by the program), MODEL for the explanation. Goods from an EU seller who prints German VAT: the company makes an
   intra-community acquisition (eu_goods), the printed VAT is not deductible (§ 1a, § 3c Abs. 1 S. 3, § 14c UStG; UStAE 1a.1 Abs. 2,
   14c.1 Abs. 1 S. 6 Nr. 4). The program holds such documents for a person whatever you answer.
6. FIXED (held by the program), MODEL for goods or service. A seller seated outside the EU that prints German VAT: you only tell goods
   from a service. A service is third_country_rc. Goods are third_country_goods, or domestic where the seller names a German tax number
   or DE VAT ID on the invoice (a domestic supply from a German warehouse: § 3 Abs. 6 S. 1, § 14 Abs. 4 S. 1 Nr. 2 UStG; UStAE 14.5
   Abs. 5 S. 1). The program holds third_country_goods for a person whatever else you answer.
7. MODEL. A marketplace operator as issuer, or an import consignment under IOSS (value up to 150 EUR) with German VAT printed: not decided
   for a company (§ 3 Abs. 3a, § 3c Abs. 3, § 18k UStG; UStAE 3.18 Abs. 1 S. 6): answer unknown.
8. MODEL. Order confirmation, payment confirmation, proforma invoice or reminder is no invoice and carries no input tax (§ 14 Abs. 4,
   § 15 Abs. 1 S. 1 Nr. 1 S. 2 UStG). A receipt up to 250 EUR gross with the § 33 UStDV content (issuer, date, item, gross, rate) does.
9. MODEL. A premium that prints "Versicherungsteuer" (insurance tax) is not VAT and carries no input tax; the tax case is no_tax.
   Insurance supplies are VAT-exempt (§ 4 Nr. 10 Buchst. a UStG); the printed 19 % is the insurance tax rate (§ 1 Abs. 1, § 6 Abs. 1
   VersStG); only VAT legally owed is input tax (§ 15 Abs. 1 S. 1 Nr. 1 UStG).
10. MODEL. Fee statements of a payment processor with 0 VAT and a note "reverse charge may be applicable": exempt payment service
    (§ 4 Nr. 8 UStG) or reverse charge is not decided: answer unknown.
11. MODEL. Domestic issuer (DE VAT ID) with German VAT printed: domestic (§ 15 Abs. 1 S. 1 Nr. 1 UStG). No VAT printed and not an
    exempt kind of supply: no_tax.

Assets and accounts
12. FIXED. Computer hardware of the ministry list (notebook, desktop, workstation, small server, docking station, peripherals such as
    monitor, keyboard, mouse, printer, scanner) is a fixed asset with a one-year useful life whatever the amount (BMF 22.02.2022, Rz. 1,
    1.1, 1.2, 1.4). Only the line's own name counts: cables, chargers, bags, consumables, shelves, rented servers and a device that is merely
    described as "for servers" are not hardware. You choose only the asset account.
13. FIXED threshold, MODEL judgment. For any other line you say only whether it is a durable movable good; a net price per item up to
    800 EUR is expense, above it an asset (§ 6 Abs. 2 EStG). An asset account without that decision contradicts the rule.
14. MODEL (practice of the company's books). Choosing between expense accounts has no tax effect. If the supplier has earlier bookings for the same kind of
    cost, use the account most of them used, even if another account name would describe the cost better. With no earlier bookings,
    choose by the nature of the cost; if two accounts fit equally well, give the one you find more likely, say you are not sure and
    name the other. Accounts with their own function (assets 0xxx, wages, taxes) are never a free choice.
15. MODEL (practice of the company's books). A conversion difference of a foreign-currency payment is not a line of the document; do not invent a line for it.
16. MODEL. Shipping, packing, a levy that belongs to an item (for example a copyright levy) and a discount or promotion that offsets them are
    ancillary costs of the purchase and follow the account of the item they belong to, an asset account included (§ 255 Abs. 1 HGB:
    acquisition cost includes the incidental costs and is reduced by price reductions). 4730 is outgoing freight, not incoming.
"""


def sha256() -> str:
	"""The SHA-256 of the text of the sheet, as 64 lower case hexadecimal digits."""
	return text_hash(RULE_SHEET)
