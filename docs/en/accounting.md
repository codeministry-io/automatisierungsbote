# Accounting pack

[Deutsch](../de/accounting.md)

The accounting pack (`automatisierungsbote/packs/accounting/`) holds the decisions on bank data: whether a row is a transfer between own accounts, pays exactly one open invoice, is a bank fee or interest, pays a posted liability, is posted to a fixed account, is a returned direct debit, or pays taxes to the tax office or the municipality, and which guards it passes. They are pure functions over plain records: they import no Frappe, read and write nothing, and always return the same result for the same input. On a site, the pack reads Bank Transactions and what belongs to them into these records, builds the vouchers of its actions from the decisions, and posts, reconciles and cancels them, as [On a site](#on-a-site) describes.

## Results

Every function returns a `Result` (`results.py`) with one of three statuses:

- **certain** (`certain`): the function has concluded; `value` holds the conclusion.
- **not certain** (`not certain`): something speaks for it, but not enough; `value` is empty and `candidates` may hold what came close. A result that is not certain is never a guess.
- **not applicable** (`not applicable`): the row is not such a case.

A result always carries `reasons`: each a reason code from `Code` with parameters as strings, such as `amount_above_cap` with `amount` and `cap`. A reason carries no free text, so it can be stored, counted and translated. A certain result names the evidence it rests on; a result that is not certain names what failed or is missing.

A posting is data (`Posting`): a date, a currency, a flag `proposal_only` and lines (`PostingLine`) with side (`debit`, `credit`), an exact amount and the account by its **role**: `bank` (with the key of the own account as `qualifier`), `transit`, `fee_expense`, `interest_income`, `liability` (with the account role of the liability as `qualifier` and its `party`) or `account` (with the ledger account a rule names as `qualifier`, see [Posting to a fixed account](#posting-to-a-fixed-account) and [Tax office and municipality](#tax-office-and-municipality)). The code names no account of a chart of accounts. Every posting balances.

## Records

The records (`records.py`) hold what a site knows:

- `BankRow`: a row of a bank account or of a payment service: `key`, `account` (the key of the own account), `company`, `booking_date`, `value_date`, the amount as `amount` (signed, a deposit is positive) or as `deposit` and `withdrawal` (unsigned), `currency`, `counterparty_name`, `counterparty_iban`, `text`, `reference`, `end_to_end_reference`, `mandate_reference`, `creditor_id`, `bank_transaction_code`, `source_event_code`, `source_bank_reference` and `related_source_record_id`.
- `OpenInvoice`: `number` (the number the counterparty quotes: the name of a sales invoice, the supplier's number of a purchase invoice), `kind` (`sales` or `purchase`), `company`, `party`, `outstanding`, `currency`, `party_ibans`, `posting_date`, `due_date`.
- `OpenLiability`: `account_role` (such as `wage_tax`), `company`, `amount`, `period` (`YYYY-MM` or `YYYY-Qn`), `party`.
- `OwnAccount`: `key`, `company`, `currency`, `iban`, `account_number`, `ledger_account`.

**Unknown is not absent.** An empty field (`None` or a blank string) means that the value is not known, never that the bank sent none: a transport that does not fill a field looks the same as a bank that has nothing for it. A function that needs a field that is unknown returns not certain with `field_unknown` and the name of the field; a field that is there but cannot be read gives `field_invalid`. No function raises on a record, whatever its fields hold; a key, an account or a company that is not a string matches nothing.

## Normalisation

`normalise.py` reads what banks deliver:

- **IBAN**: blanks removed, upper case, and valid only with correct check digits (modulo 97). `de17 1234 5678 0000 0000 01` and `DE17123456780000000001` are the same IBAN.
- **Amounts**: a finite `Decimal` as it is, an integer, or a plain decimal string such as `-12.30`. A float is refused, because it is not exact; nothing is rounded. A row's amount comes from `amount` or from `deposit` and `withdrawal`; when both are given they must agree (`amount_conflict`), a deposit and a withdrawal at once or a negative one is `field_invalid`, and an amount of zero is `amount_zero`.
- **Currencies**: three letters, upper case.
- **References**: a reference, such as the bank reference of a payment service or a phrase of a fee, appears in a text when it occurs as a whole token or a run of whole tokens, ignoring case and runs of blanks. Tokens are separated by blanks and by `/ , ; : + ( ) [ ] { } < > " ' | * # ! ? = &`; a `.` ends a token only before a blank or at the end of the text. `-` and `.` inside a token belong to it, so the reference `2026-0015` does not appear in `RE-2026-0015`, and `4711` does not appear in `4711.50`.
- **Invoice numbers**: an invoice number appears in a text when it stands as a run of its own tokens, ignoring case and runs of blanks: before and after it stands the start or end of the text or any character that is no letter or digit, a hyphen included; a `.` or `,` between two digits does not end it. The separators inside the number, such as the `-` of `RE-2026-0015`, are compared as they are; where the letters of the number meet its digits, the text may have a blank, as payers write `RE 2600123`, while a blank inside a run of digits could join two numbers and does not count. So `RE2600123` appears in `ABC-RE2600123`, where a prefix is glued to it by a hyphen, in `RNR-RE 2600123`, at the start and at the end of a text, but not in `ABCRE2600123`, `RE26001234`, `RE26 00123` or `RE2600123X`, and `4711` does not appear in `4711.50`. Unlike a reference, the invoice number `2026-0015` does appear in `RE-2026-0015`: a bank text glues numbers to prefixes with hyphens, and a number that appears where the payer meant a longer one still needs the amount, the currency and the direction of exactly one open invoice, and no second number named, to be certain. A configured regular expression names the matches that stand so.
- **Conditions and the action**: a condition `regex` or `contains` on the text searches anywhere in it, also inside a longer run of letters and digits ([Rule model](rules.md#patterns)); the action names an invoice only as above. The condition only lets the action look: a row whose condition matches a number inside a longer run gets a decision without a voucher (`no_invoice_named` or `named_invoice_not_open`), never a posting. The conditions of the core are not changed, because that would change the behaviour of released rules.
- **Periods** quoted in a text: `MM/YYYY`, `MM.YYYY`, `MM-YYYY` and `YYYY-MM` as months, `Qn/YYYY`, `Qn YYYY` and `YYYY-Qn` as quarters. The month and year of a full date such as `15.11.2026` or `01/11/2026` are no period. Only where a text quotes no period so, a month is also read by its German or English name or abbreviation and a year of four digits (`Gehalt Oktober 2026`, `Lohn Okt. 2026`, `Salary October 2026`), and as the contribution period of a fund when it is one month (`BEITRAG 1026 - 1026`; `BEITRAG 1026 - 1126` names none). A text that quotes a period by numbers keeps its meaning when a month name stands beside it. A year of two digits after a month name (`Okt. 26`) is no period here; the tax office's texts have their own reader.

## Own-account transfers

`transfers.py` recognises transfers between own accounts of one company. Each leg posts on its own booking date through the transit account, so the books of each account follow its statement.

**Bank to bank** (`pair_own_transfer(row, own_accounts, candidates, window_days)`): a row is a leg when its counterparty IBAN is the IBAN of another own account of the same company (`counterparty_is_own_account`). Its mirror is a candidate row:

- on that other account, of the same company, not the row itself;
- in the opposite direction, with the same amount and currency;
- at most `window_days` days apart by booking date, or by value date where a booking date is unknown;
- naming, if it names a counterparty IBAN at all, the IBAN of the row's account.

The result is **certain** with `transfer_paired` when exactly one mirror is found and the mirror's own search finds only this row; **certain** with `transfer_leg_alone` when there is none, because the IBAN alone shows that the row is a leg. It is not certain with `several_mirrors` for two or more mirrors, `mirror_ambiguous` when the mirror has another mirror, and `mirror_date_unknown` for a candidate whose dates are unknown. Pairing is symmetric: when a row pairs with its mirror, the mirror pairs with the row.

**Payment service to bank** (`pair_service_transfer(row, own_accounts, candidates, settings)`): `ServiceTransferSettings` names the own account of the service, the event codes of its deposits to and withdrawals from the bank, the IBANs the service shows on bank rows and the window. A record of the service with one of these event codes is a leg (`service_transfer_event`); it pairs with the bank row of the same company that carries the record's `source_bank_reference` as its reference or as whole tokens of its text, with the same amount and currency in the opposite direction, within the window. Without that bank row it is a leg alone. A bank row is a leg only once its service record is found: until then it is not certain with `counterpart_missing` when its counterparty IBAN is one the service shows, and not applicable otherwise. When the record arrives later, the sweep evaluates the bank row again by itself ([Engine](engine.md#second-look-at-open-decisions)), and it becomes certain in its next decision.

**Postings** (`transfer_leg_posting(pairing)`): a withdrawal debits `transit` and credits `bank`; a deposit debits `bank` and credits `transit`; both on the leg's own booking date. `open_transit_balance(postings, on=None)` adds up the `transit` lines per currency, debit positive, of the postings dated on or before `on`: a balance other than zero is money in flight between two legs.

## Payment of one open invoice

`match_invoice_payment(row, invoices, settings)` decides whether a row pays exactly one open invoice of its company. `InvoiceSettings` holds a regular expression per kind (`sales_pattern`, `purchase_pattern`); without one, an invoice of that kind is named when its whole number appears in the row. The texts searched are `text`, `reference` and `end_to_end_reference`.

The result is **certain** when all of these hold:

- exactly one open invoice is named (`invoice_number_found`) and no other number matching a pattern is;
- the amount equals the outstanding amount exactly (`amount_equals_outstanding`);
- the currency is the invoice's currency;
- the direction fits the kind: a deposit pays a sales invoice, a withdrawal a purchase invoice;
Whether the row's counterparty IBAN is one of the party's known IBANs is named, but it does not decide which invoice the row pays: `counterparty_iban_of_party` when it is, `counterparty_iban_not_of_party` when the party has known IBANs and the row's is none of them, and `counterparty_iban_not_checked` when the row's IBAN or the party's are unknown. Whether a payer the books do not know may be taken for the party is the part of the checks ([Checks on a site](#checks-on-a-site)): never without a person, and never for an IBAN the books know for another party.

Not certain, never a forced match: several numbers named (`several_invoices_named`), less than outstanding (`partial_payment`), more (`overpayment`), the wrong direction (`direction_does_not_fit`), another currency (`currency_mismatch`), a number that names no open invoice (`named_invoice_not_open`), and an invoice whose outstanding amount is not positive (`field_invalid`). Every failing check is named. A row without a number whose amount, currency, direction and IBAN fit an invoice gives that invoice as a candidate only (`invoice_number_not_found`); a row that names and fits nothing is not applicable (`no_invoice_named`).

## Payment to the party of an IBAN

`allocate_party_payment(row, parties, invoices, settings, window, on_account=..., period_phrases=...)` (`parties.py`) decides which open invoices a row pays to or from the party whose Bank Account carries the row's IBAN, or, for a row without an IBAN, its account number, in ERPNext's master data ([The party of the counterparty](#the-party-of-the-counterparty)). The parties come from the master data, never from the name of the counterparty: one party (`party_from_master_data`), or several that share the account, such as the sellers behind one marketplace (`shared_identifier`). Suppliers are paid against purchase invoices, customers against sales invoices; a row without such a party is no case (`no_party_of_counterparty`), and neither is an Employee or a mix of party types (`party_type_not_paid`).

The candidates are the open invoices of the parties, no credit notes, in the row's currency and dated within the **window** of the payment: at most `max_days_invoice_after_payment` days after it (31 when the rule leaves it empty) and, when the rule sets `max_days_payment_after_invoice`, not earlier than that many days before it. An invoice without a date is outside. The first stage that applies decides:

1. **Named invoices.** The row names invoices by their whole number as its own tokens in its text, reference or end-to-end reference: the document name of a sales invoice, the supplier's number (`bill_no`) of a purchase invoice. No pattern is needed; where the settings have one for the kind, it is used as before. The amount equals the sum of their outstanding amounts: certain, one allocation per invoice (`invoices_named`). One named invoice paid in part is certain (`partial_payment_named`) unless its payment terms offer a cash discount on the date of the row (`cash_discount_possible`). Not certain: more than outstanding (`overpayment`), several invoices paid in part (`partial_payment`), an invoice of another party (`invoice_of_other_party`), invoices of two parties of a shared account (`several_invoices_named`), a number the pattern finds that is no open invoice (`named_invoice_not_open`), an invoice held from payment (`invoice_on_hold`), outside the window (`invoice_outside_window`), in another currency or the wrong direction.
2. **The one invoice of the amount.** No number is named, and exactly one candidate has the amount outstanding: certain (`invoice_amount_unique`). This is the case of the company's own direct debits from its customers, which carry the customer's IBAN and the company's mandate reference but no invoice number. When several candidates have the amount (`several_invoices_fit`), as for a customer billed the same amount every month, only the period decides:
   - the text names one month, by number and year (`12/2026`, `2026-12`), by name and year in German or English (`Dezember 2026`, `Dec. 2026`), by a phrase of the current month the rule lists in `period_phrases`, which stands for the month of the row's date, or, only where the text names no month by number or name, by a phrase of the last month the rule lists in `last_month_phrases`, which stands for the month before the row's date; and exactly one of the candidates is dated in that month: **certain** (`invoice_of_named_period`);
   - the text names no period, and exactly one candidate is dated in the month of the row's date: the voucher is built, but **only proposed** (`invoice_of_booking_month`), never posted without a person;
   - the text names a period in which no candidate is dated, such as a phrase of the last month while only the invoices of other months are open: none is taken, also not the one of the row's month, and a person chooses (`named_period_without_invoice`, then `several_invoices_fit`);
   - anything else, such as two invoices in the month, two months or a quarter named: none is taken, and a person chooses. The oldest is never taken, which would be a guess.

   Why a month the payer names is certain and the month of the row alone is not: a wrong allocation between two invoices of the same customer and amount changes no balance of any account, but it changes which invoice shows as open, and so what a reminder says. Words the payer chose for the payment are evidence about this payment; the date of the row only says when the bank booked it, which for a standing order or a direct debit can fall into the next month. The phrases are a parameter, because the wording of standing orders differs between companies; the starter rule for customers lists `current month`, `this month`, `laufender Monat`, `lfd. Monat` and `aktueller Monat` and the forms collections and standing orders write, `aktuellen Monat`, `aktueller Kalendermonat`, `aktuellen Kalendermonat`, `laufenden Monat`, `laufender Kalendermonat` and `laufenden Kalendermonat` (such as `… den aktuellen Kalendermonat gemaess Vertrag vom 01.03.2025`). A rule without the parameter means the first five. The phrases of the last month are a parameter of their own: the starter rule for customers lists `letzten Monat`, `letzten Kalendermonat`, `letzter Monat`, `letzter Kalendermonat`, `vergangenen Monat`, `vergangenen Kalendermonat`, `vergangener Monat`, `vergangener Kalendermonat`, `Vormonat`, `last month` and `previous month` (such as `… fuer den vergangenen Kalendermonat`), and a rule without the parameter lists none, so that such a text names no month as before. A period written with numbers or by name wins over a phrase of the last month. A word the list does not know before `Kalendermonat`, and a period of several months (`Leistungszeitraum 3 Monate`) name no month, so that several invoices of the amount stay with a person or are only proposed by the month of the row.
3. **Cash discount.** A candidate whose terms still offer a discount on the date of the row and whose outstanding amount is above the amount may have been paid with the discount: not certain (`cash_discount_possible`). The discount itself is not computed here.
4. **No invoice.** A payment of one party for which no invoice fits (`no_open_invoice`) is a payment on account (`payment_on_account`): certain only when the rule sets `allow_on_account`. Otherwise it **waits for its invoice**: the decision is a proposal without a voucher, and the sweep evaluates the row again within 60 days, so that the payment is posted against its invoice once the invoice is submitted ([Second look at open decisions](engine.md#second-look-at-open-decisions)). A person who wants the payment on account before that uses **Change** on the proposal and ticks Allow Payment on Account. A shared account is never paid on account, because only an invoice tells which of the parties is paid.

A payment to one of several parties of a shared account is only ever proposed, whatever the mode of the rule, and so is one whose invoice only the month of the row picks out (`proposal_only`, see `bank.automatic_allowed`).

## Fees and interest

`classify_charge(row, settings)` decides whether a row is a bank fee or interest. `ChargeSettings` belongs to one own account and holds the bank transaction codes and the phrases of the text (whole tokens, ignoring case) of each kind, the most a fee and an interest row may be, and how the account's own bank appears as the counterparty: by IBAN or by name.

The result is **certain** when the code or a phrase shows exactly one kind (`bank_fee` or `interest`, with the evidence), the counterparty is the own bank (`counterparty_is_own_bank`), a fee is a withdrawal and interest a deposit, and the amount is at most the bound of its kind. A row that names no counterparty at all is accepted only when `accept_unknown_counterparty` is set; otherwise it is not certain with `field_unknown`. Evidence for both kinds gives `fee_and_interest`, another counterparty `counterparty_not_own_bank`, a larger amount `amount_above_bound`; evidence for neither is not applicable (`not_fee_or_interest`).

A fee debits `fee_expense` and credits `bank`; interest debits `bank` and credits `interest_income`. Neither carries tax. An interest posting is always `proposal_only` (`proposal_only`).

## Posting to a fixed account

`classify_fixed_posting(row, account, accounts, company, directions, bank_ledger)` (`fixed.py`) posts a row between the ledger account of its bank and one account the rule names: a withdrawal debits the account and credits the bank, a deposit debits the bank and credits the account (`fixed_account_posting`, with the account and the direction). It is not certain for a direction the rule does not post (`direction_not_allowed`; with neither direction chosen `setting_invalid` with `directions`), for a row whose amount, currency or date is unknown, and for an account the rule may not post to.

`account_allowed` decides that: the account must exist, belong to the company of the rule, be no group, not be disabled, not be the ledger account of the row's bank, and be of none of the types other vouchers keep (`FORBIDDEN_ACCOUNT_TYPES`): Bank and Cash, because ERPNext counts every such line in the clearance of a voucher; Receivable and Payable, because they need a party and its open items; Tax, because it feeds the return of value added tax; Stock, Stock Adjustment, Stock Received But Not Billed, Asset Received But Not Billed, Service Received But Not Billed, Fixed Asset, Capital Work in Progress and Accumulated Depreciation, because the vouchers of stock, assets and purchases keep them. It passes with `account_allowed` or fails with `account_not_allowed` and `why` (`missing`, `company`, `group`, `disabled`, `type` with `account_type`, `bank_ledger`); without an account, `setting_invalid` names `fixed_account`. The posting carries no party and no tax line.

`amount_within_bound(row, bound)` compares the amount without its sign with the largest amount of the rule (`amount_within_bound` or `amount_above_bound`); without a positive exact bound nothing is within it (`setting_invalid` with `max_amount`).

## Returned direct debits

A returned direct debit is a collection of the company that the customer's bank sent back; the company's bank debits it again, often together with its return fee in one row. Whether the customer's invoice is open again cannot be read from the row: the receipt of the collection may be posted against the invoice, onto a clearing account, or not yet at all, and nothing on the row names that voucher for certain. So a return is only ever proposed (`returns.py`).

`return_amounts(text)` reads the original amount (`OAMT`) and the compensation amount (`COAM`) that the SEPA text of a return names, such as `OAMT+44,63 COAM+3,00`, or that German statements write as `ORG.BETR.` and `ENTG` (the fee), such as `ENTG: 3,00 EUR … ORG.BETR.: 44,63 EUR`, also with a line break after the tag, with a decimal comma or point and no separator of thousands; where both forms stand, they must name the same amount. A text without `COAM` or `ENTG` has no fee, one whose tag is written twice with different amounts or followed by anything but a plain amount has none to read. `classify_return(row, account, accounts, company, bank_ledger)` then:

- recognises the row as a return (`direct_debit_return`, with `original` and `fee` when they are known) and is never more than a proposal (`proposal_only`);
- is not certain when the text names no amounts (`return_amounts_unknown`), when they do not add up to the row's amount exactly (`return_amounts_differ`), when the rule names no clearing account (`return_account_not_set`), or when the clearing account is one the rule may not post to (`account_not_allowed`, as above); a deposit does not fit (`direction_does_not_fit` with `kind` `return`);
- otherwise debits the original amount to the clearing account, the fee to `fee_expense` and credits the row's amount to `bank`.

Each reason says what the person does: book the returned amount against the customer, whose invoice is then open again, or onto a clearing account, and the fee as a bank fee.

## Payments against posted liabilities

`match_liability_payment(row, liabilities, payees)` decides whether a withdrawal pays posted liabilities such as wage tax, social security, a VAT prepayment or net wages. A `LiabilityPayee` is an authority, a fund or an employee: its IBANs and creditor ids, the account roles of the liabilities it is paid for, and, for an employee, the party. The row's counterparty IBAN or creditor id finds the payees.

The explanations of a payment are each open liability of a payee alone and, per period, the sum of all of the payee's open liabilities of that period; liabilities of different periods never add up. The result is **certain** (`liability_matched`) when exactly one explanation equals the amount exactly and, when the text or a reference quotes a period, its period is one of them (`period_matches_reference`, or `period_not_in_reference` when none is quoted). Not certain: no explanation with that amount (`no_liability_matches_amount`), several that post different vouchers (`several_liabilities_match`, such as two open months of the same amount for different parties, two liabilities of one period, which may be one posted twice, or sets of another composition), or a quoted period that fits none (`period_mismatch`). Where the text quotes no period but names a month by the date of the payment, as payroll texts do (`den aktuellen Monat`, `aktueller Kalendermonat`, `laufender Monat`, `lfd. Monat`, `current month`, `this month` for the month of the row's date; `den letzten Kalendermonat`, `letzter Monat`, `den vergangenen Kalendermonat`, `Vormonat`, `last month`, `previous month` for the month before), the phrase tells apart several explanations of the amount when exactly one of them is of that month (`period_matches_reference`). It only tells apart and never refuses: an explanation of another month that is the only one of its amount stays certain, because the month a liability is posted in may differ from the month the payer means, as for a payroll journal posted on the first day of the next month. A deposit is not applicable (`direction_does_not_fit`), and so is a counterparty that is no payee (`counterparty_not_a_payee`). The posting debits each `liability` with its amount and credits `bank` with the sum.

With `propose_nearest`, a payment that no explanation matches exactly is proposed against the **nearest** open liability instead of being left without a voucher. Only the liabilities of the period the text quotes count, when it quotes one; the nearest is the explanation whose amount is closest to the payment. The result is certain with a posting that is only ever proposed (`nearest_liability`, with the amount paid, the open amount, the difference and the period, then `proposal_only`): it debits that liability with the amount paid, with its party, and credits `bank`, so that what is paid less stays open on the liability account and what is paid more is booked against it. Not certain: a quoted period without an open liability (`period_mismatch`); a nearest explanation that is further from the payment than its own amount, such as what an earlier month left open while the liability of this month is not posted (`no_liability_near_amount`, also when the payee has nothing open); and two or more equally near, such as two open months of the same amount when the text quotes no period and no phrase of the month tells them apart as above, or a nearest that is one period's set of several liabilities, which the pack does not split (`nearest_liability_unclear`). Where several explanations of different periods post the same voucher, the same account roles, parties and amounts, and the text quotes no period, the oldest is paid first (`oldest_of_equal_liabilities`), exactly or as the nearest: the voucher names no period, and the general ledger counts a payment against the oldest open period of the party anyway, so this changes no balance and only says which month is settled. An exact match is certain as without the parameter.

## Tax office and municipality

`taxes.py` reads what a tax office or a municipality writes into the purpose of a debit or a credit, and `match_tax_payment(row, accounts, liability_accounts, liabilities)` splits the row over the accounts of its taxes. A tax office collects several taxes in one debit and names each with its period and amount, such as `Lohnsteuer Okt.26 412,50 Umsatzsteuer Sep.26 1.190,00`; a municipality collects the trade tax and names its due date.

**What is read** (`read_tax_text`), ignoring case, in the purpose of the text: what stands before the first SEPA tag (`EREF`, `MREF`, `CRED`, `KREF`, `IBAN`, `BIC`, `ABWA`, `ABWE`, `DEBT`), without the tag `SVWZ` itself.

- A part is a tax, its period and its amount, in this order and separated by blanks. A tax may follow a number without a blank, as statements glue the number of a demand to the next word (`KAZ: 000000000Gewerbesteuer`); a letter before it makes it part of another word, which is no tax.
- The taxes: `Lohnsteuer` (wage tax), `Kirchensteuer` (church tax), `Solid.Zuschl.LSt` (solidarity surcharge on wage tax), `Umsatzsteuer` (value added tax), `Koerperschaftst.`, `Körperschaftst.`, `Koerperschaftsteuer` or `Körperschaftsteuer` (corporation tax), `Solid.Zuschl.KSt` (solidarity surcharge on corporation tax), `Säumniszuschläge`, `Saeumniszuschlaege`, `Säumniszuschlag` or `Säumniszuschl.` (late payment charges) and `Gewerbesteuer` (trade tax).
- The periods: a month as `Okt.26`, `Okt. 2026`, `Sept.26`, `Mai 26`, `Juni 26`, `Oktober 2026`, `10/26`, `10/2026` or `10.2026`, with the names `Januar`, `Februar`, `März`, `Maerz`, `April`, `Mai`, `Juni`, `Juli`, `August`, `September`, `Oktober`, `November` and `Dezember` and the abbreviations `Jan`, `Feb`, `Mär`, `Maer`, `Mrz`, `Apr`, `Jun`, `Jul`, `Aug`, `Sep`, `Sept`, `Okt`, `Nov` and `Dez`; a quarter as `IV.Vj.26`, `4.Vj.26` or `II. Vj. 2026`; a year as `26` or `2026`; the special prepayment of value added tax as `SVZ 26`. A year of two digits is one of this century.
- The amounts: with a decimal comma and two decimals, with or without dots between the thousands, such as `1.190,00` or `1190,00`.
- A municipality's demand of trade tax may name no amount: when the text names `Gewerbesteuer` once, no other tax and no amount, the part is the whole row, with its due date (`15.08.2026` or `15.08.26`) as the period where it names one.

**Not understood, never guessed:** a tax without a period and an amount in this form (`tax_text_not_understood`, with the tax); a word that names a tax or a charge the reader does not know, such as interest on a tax, a delay charge or another tax (`tax_type_unknown`, with the word; `Steuernummer`, `Steuernr`, `Steuer-Nr`, `Steuerverwaltung` and `Steuerkasse` name the payer or the office and are no tax); an amount that belongs to no part or carries a minus sign (`tax_amount_not_assigned`); a text without any tax (`tax_text_not_understood`); and a demand of trade tax with two due dates or the word `mehrere`, `div.` or `diverse` (`trade_tax_several_due_dates`), since each due date may belong to another year.

**The account of each part** (`tax_account_role`), by the date of the row; each account is a parameter of the rule:

| Part | Account |
|---|---|
| wage tax, church tax and the solidarity surcharge on wage tax, of any period | `wage_tax_account` |
| value added tax of a month or a quarter of the row's year | `vat_prepayment_account` |
| value added tax of a month or a quarter of the year before | `vat_prior_year_account` |
| value added tax of a month or a quarter of an older year, and of a whole year before the row's year (the annual return) | `vat_earlier_years_account` |
| the special prepayment of value added tax for the row's year | `vat_special_prepayment_account` |
| corporation tax of a quarter of the row's year | `corporate_tax_account` |
| the solidarity surcharge on corporation tax of a quarter of the row's year | `solidarity_surcharge_account` |
| corporation tax and its surcharge of any period of an earlier year | `income_tax_earlier_years_account` |
| late payment charges | `late_payment_charge_account` |
| trade tax | `trade_tax_account` |

At the change of the year, the value added tax of December paid in January goes to the account of the prior year, the wage tax of December to the wage tax account, and the corporation tax of the fourth quarter paid in January to the account of earlier years. A period that begins after the row's date or more than ten years before its year, a month or a whole year of corporation tax in the row's year, the annual return of value added tax for the row's own year, the special prepayment of another year and a special prepayment of wage tax are `tax_period_not_allowed`.

**The posting** is certain when the text is read, the parts add up to the row's amount exactly (otherwise `tax_parts_do_not_add_up`, with both sums) and the rule names the account of every part (otherwise `setting_invalid` with the parameter). A payment debits the account of each part with its amount, by the role `account`, and credits `bank` with the whole; a refund from the tax office credits them and debits `bank`. Each part is a reason `tax_part` with the tax, its period, the kind of the period, its amount and its account.

**Posted liabilities.** Where the account of a part is one the liabilities of the settings name, the company posts that liability before it pays it, such as the wage tax from the payroll journal. The parts of each period on that account must then clear exactly the open liabilities of that period, as the general ledger counts them by month or quarter, and no liability of an older period of the account may be open, because the reader of the general ledger counts a payment against the oldest open period first (`tax_liability_cleared`; otherwise `tax_liability_not_open` or `older_tax_liability_open`). The posting debits these liabilities, each with its party, by the role `liability`. A part whose period the settings do not count in, such as a quarter on an account counted by month, finds nothing open. A refund to such an account is left to a person (`tax_refund_of_posted_liability`). A part on an account the settings do not name is posted directly to it.

## Proposals from history

`history.py` and the action `bank.history_proposal` propose, for a row no other rule takes, the booking the earlier rows of the same counterparty received. The action is a **fallback** ([Rule model](rules.md#outcomes)): a rule with it yields to every other rule that matches or could match the row, and its best outcome is a proposal in every mode, also in Shadow, so it never posts by itself.

**The same counterparty** is the same direction on the same Bank Account of the same company, with the first known of the row's IBAN, its account number and its name, without regard to case and runs of blanks (`history_key`), never a mix: a row with an IBAN is compared only with rows of that IBAN. A row whose IBAN cannot be read has no key. The site reads at most `window` of the latest earlier rows of the key that are reconciled, dated before the row and at most `max_age_days` before it, by the indexed fields `bank_party_iban`, `bank_party_account_number` and `bank_party_name` of Bank Transaction, which installing and migrating index, and their submitted vouchers. A row with a voucher that is no longer submitted, as a booking that was undone, does not count, and rows of another company or Bank Account are never read.

**The shape of an earlier booking** (`shape_of`) is a payment to or from one customer or supplier (a Payment Entry, or a Bank Entry whose other line names the party), or a Bank Entry between the bank and one other account without a party. A split over several accounts, several vouchers or anything else has no shape.

**What it proposes:** when at least `min_history` (2) of the latest `window` (5) earlier bookings were found and all have the same shape (`history_unanimous`, with how many and the latest date, then one `history_booking` per booking with its voucher and its row, each linked), the shape with the amount and date of this row: a payment to the party through the allocation of [Payment to the party of an IBAN](#payment-to-the-party-of-an-iban), allocated to the open invoices it finds or on account, or a posting to the account within what [Posting to a fixed account](#posting-to-a-fixed-account) may post to. Too few bookings is `history_too_short`, another shape among them `history_not_unanimous`. Where the history gives nothing to propose, as for these two reasons and every case of what it leaves alone below, the action **declines** ([Rule model](rules.md#outcomes)): the row ends as it would without the rule, with `fallback_declined` and the reason in the decision, and no proposal waits for a person. Where the history agrees but no voucher can be made, such as two open invoices of the amount, or a parameter of the rule is not valid, it is a proposal without a voucher that says why. The thresholds are parameters of the rule (**Least Earlier Bookings**, **Latest Bookings That Must Agree**, **Oldest Booking in Days**); empty, they are 2, 5 and 400.

**What it leaves alone:** a row that names no counterparty (`history_no_counterparty`); a counterparty the company knows as an own Bank Account, the payment service or a payee of its liabilities (`history_counterparty_of_own_rule`, see [What the company knows the counterparty as](#the-party-of-the-counterparty)); one on the stop list (`counterparty_stopped`); an account several parties share in the master data (`history_shared_identifier`); and one the master data give another party than its earlier bookings (`history_other_party`). Rows of the kinds the other rules take are left to them by the fallback.

**Checks.** `bank.history_target_allowed` protects the books: the party must be enabled, not frozen and, for a supplier, not on hold, and the account must be one a posting to a fixed account may post to. `bank.history_iban_known` bars only automation, which the action never has anyway: it fails for a payment whose party the master data do not know the row's IBAN for, and so a person who confirms may remember the IBAN for the party ([Remembering the payer's IBAN](#remembering-the-payers-iban)); the general rule of the suppliers or customers then takes the next rows of that IBAN. `execute` reads the Bank Accounts once more and refuses a payment when they name another party for the IBAN now.

**From a proposal to a rule.** For a posting to an account, **Create Rule from This Decision** is offered on every decision of the rule, and on a confirmed one suggests the posting to a fixed account with that account ([Rule model](rules.md#a-rule-from-a-decision)). For a payment, the remedy above records the IBAN in the master data instead of making a rule.

## Guards

`guards.py` holds predicates that must pass before a row may be posted automatically. Each is certain when it passes and not certain when it fails or cannot tell:

- `check_stop_list(row, stopped_ibans)`: fails with `counterparty_stopped` for an IBAN on the stop list; a row without a counterparty IBAN passes with `counterparty_not_stopped`, because no IBAN can be on the list.
- `check_amount_cap(row, cap)`: `amount_within_cap` or `amount_above_cap`; without a cap `amount_cap_not_set`, and with a cap that is not a positive exact amount `setting_invalid`. Without a cap nothing passes, so nothing is posted without a person.
- `check_start_date(row, start)`: `date_on_or_after_start` or `date_before_start`.
- `check_period_open(period_open)`: `period_open` or `period_closed`, as the site reports it.
- `check_not_allocated(allocated)`: `row_not_allocated` or `row_already_allocated`, as the site reports it.
- `check_account_currency(row, own_accounts)`: `currency_of_account` or `currency_mismatch`.

An unknown flag, date or setting fails.

## On a site

The pack registers its parts in the registry of the core through `register(registry)`, and the [engine](engine.md) calls them for every submitted Bank Transaction. The parts that read and write the site are in `site.py`, which imports Frappe only inside its functions; everything else of the pack stays pure.

### Declarations

| Kind | Name | What it is |
|---|---|---|
| trigger | `bank.transaction_submitted` | `on_submit` of a Bank Transaction; its filter reads only the document. |
| fact provider | `bank.transaction` | The facts of a Bank Transaction, see [Facts](#facts). |
| trigger | `bank.statement_inserted` | `after_insert` of a Bank Statement; its filter reads only the document, see [Bank statements](#bank-statements). |
| trigger | `sales.invoice_submitted` | `on_submit` of a Sales Invoice; its filter reads only the document, see [Sales invoices](#sales-invoices). |
| fact provider | `bank.statement` | The facts of a Bank Statement, see [Bank statements](#bank-statements). |
| fact provider | `bank.candidates` | The numbered candidates of a row for a model step, see [Candidates for a model step](#candidates-for-a-model-step). |
| action | `bank.transfer_leg` | One leg of a transfer between own accounts through the transit account. |
| action | `bank.party_payment` | The payment to or from the supplier or customer of the counterparty's account, see [Payment to the party of an IBAN](#payment-to-the-party-of-an-iban). |
| action | `bank.invoice_payment` | The payment of exactly one open Sales or Purchase Invoice. |
| action | `bank.fee` | A bank fee. |
| action | `bank.interest` | Interest, only ever proposed. |
| action | `bank.liability_payment` | The payment of posted liabilities. |
| action | `bank.tax_payment` | A payment to or a refund from the tax office or the municipality, split by its text. |
| prompt template | `bank.row_kind` | The example of a model step: the kind of a row from its text, counterparty name and bank transaction code ([Model steps](model-steps.md#how-a-pack-adds-a-template)). |
| action | `bank.label` | Shows the kind of the row on its proposal and posts nothing; executing it is refused, and its shadow decisions are not compared. |
| prompt template | `bank.candidate_choice` | Which of the numbered candidates of a row it books as, or none, with a quote of the row as evidence, see [Choosing a candidate](#choosing-a-candidate). |
| action | `bank.candidate_choice` | The booking of the candidate a model chose: the payment of that invoice, the payment to or from that party, or the posting to that account; nothing for none. |
| check | `bank.stop_list`, `bank.amount_cap`, `bank.start_date`, `bank.period_open`, `bank.not_allocated`, `bank.account_currency`, `bank.transaction_submitted`, `bank.company_of_rule`, `bank.not_reconciled_elsewhere`, `bank.decision_certain`, `bank.automatic_allowed`, `bank.voucher_balances`, `bank.no_tax_line` | See [Checks on a site](#checks-on-a-site); each applies to every action that posts. |
| check | `bank.counterparty_of_party`, `bank.counterparty_not_other_party` | See [Checks on a site](#checks-on-a-site); they apply to `bank.invoice_payment` only. |
| check | `bank.party_active`, `bank.party_of_master_data`, `bank.invoice_window` | See [Checks on a site](#checks-on-a-site); they apply to `bank.party_payment` only. |
| check | `bank.candidate_target_allowed`, `bank.candidate_iban_known`, `bank.candidate_not_other_party` | See [Choosing a candidate](#choosing-a-candidate); they apply to `bank.candidate_choice` only. |
| comparer | `bank.reconciliation` | What a person did with a row of a shadow decision, see [Shadow comparison](#shadow-comparison). |

### What the pack reads

**Bank Transaction** into a `BankRow` (`reading.py`), from the stock fields of ERPNext 16:

| Field | `BankRow` |
|---|---|
| `name` | `key` |
| `bank_account` | `account` |
| `company` | `company` |
| `date` | `booking_date` |
| `deposit`, `withdrawal` | `deposit`, `withdrawal`, exactly: Frappe returns them as floats, and the pack takes the shortest decimal text of each float, which is the value the database holds |
| `currency` | `currency` |
| `bank_party_name`, `bank_party_iban` | `counterparty_name`, `counterparty_iban` |
| `description` | `text` |
| `reference_number` | `reference`; it holds the end-to-end reference or, without one, the customer reference, so it is never read as an end-to-end reference |

The transport of the bank data may add structured fields to Bank Transaction. The pack reads each only where the site has it; a missing field or an empty value is unknown. The names are in one mapping, `reading.STRUCTURED_FIELDS`:

| Field of the transport | `BankRow` or fact | Meaning |
|---|---|---|
| `bankbote_end_to_end_id` | `end_to_end_reference` | SEPA end-to-end reference |
| `bankbote_mandate_reference` | `mandate_reference` | SEPA mandate reference of a direct debit |
| `bankbote_creditor_id` | `creditor_id` | creditor id of a direct debit |
| `bankbote_transaction_code` | `bank_transaction_code` | the bank's three-digit business transaction code |
| `bankbote_transaction_code_addition` | fact `bank_transaction_code_addition` | addition to the code |
| `bankbote_purpose_code` | fact `purpose_code` | ISO 20022 purpose code |
| `bankbote_paypal_bank_reference_id` | `source_bank_reference` | PayPal's bank reference of a deposit or withdrawal record |
| `bankbote_paypal_reference_id` | `related_source_record_id` | the related PayPal record |

For the rows of the payment service's Bank Account (`service_bank_account` of the settings), the event code is the stock field `transaction_type`; a fee row carries the suffix `-fee`, so it never counts as a transfer. Where the structured field of the bank reference is missing or empty, the reference is read from the description, and only from a line that starts exactly with `Bank reference: `; two such lines with different values are no reference. The other service fields are read only for these rows.

**SEPA identifiers in the description.** Rows delivered before the bank sent the structured fields carry the end-to-end reference, the mandate reference and the creditor id only as tags in the description. Where the field of the end-to-end reference, the mandate reference or the creditor id is missing or empty, the pack reads the fact from the tag `EREF`, `MREF` or `CRED` of the description, written `EREF+value` or `EREF: value`. The tag is a whole token in upper case; the value is one token of at most 35 characters of the SEPA character set that ends the description or is followed by the next SEPA tag (`EREF`, `KREF`, `MREF`, `CRED`, `DEBT`, `DBET`, `COAM`, `OAMT`, `SVWZ`, `ABWA`, `ABWE`, `IBAN`, `BIC`), and a creditor id must have the right check digits. Anything else gives no value rather than a guess: a value followed by other text, as when a line break splits a long reference, a value glued to the next tag, two different values for one tag, and `NOTPROVIDED`. A filled field is used as it is and never compared with the text, and the facts `end_to_end_reference_source`, `mandate_reference_source` and `creditor_id_source` say whether each value came from the field (`field`) or from the description (`description`). The `BankRow` keeps the fields only, so the actions read what they read before.

**Bank Accounts** of the company (`is_company_account`, not disabled) into `OwnAccount`: the name as `key`, the normalised IBAN, `bank_account_no` as the account number (a payment service account has no IBAN), the ledger account and its currency.

**Open invoices** of the company into `OpenInvoice`: submitted Sales and Purchase Invoices that are no return and have an outstanding amount; a sales invoice is quoted by its name, a purchase invoice by the supplier's number (`bill_no`). The IBANs of a party are those of its own Bank Accounts, matched exactly; ERPNext's party matching, which is site-wide and fuzzy, is not used.

**Bank Accounts of the parties** that carry the counterparty's IBAN or account number, for the party of the counterparty, see [The party of the counterparty](#the-party-of-the-counterparty).

**Open liabilities** from the general ledger of each liability account of the settings, up to the row's date: per party, the credits of each period, reduced by all debits of that party, oldest period first. The period is a month or a quarter, as the settings say. A cancelled voucher counts for nothing, whenever it was cancelled (`reading.ledger_until`): without ERPNext's immutable ledger its entries are marked cancelled and left out; with it, its entries stay on their date and the reversal is posted on the day of the cancellation, so the pack reads the account without a date limit and adds up the entries of one voucher and party that lie on more than one day into one entry on the voucher's first day, which is none when they cancel out. So a payment that was undone leaves its liability open again for the row, also when the undo came after the row's date, and a reversal never counts as a liability of a later period. An entry of an opening voucher (`is_opening` of the General Ledger Entry) carries into the books what was open before their first day, so it counts for the period of the day before its date: a liability carried in on 1 January is the December before, or the fourth quarter, and the payment of December in January clears it without holding up the months after it (`older_tax_liability_open`).

**The state of the row:** whether it is submitted, the company of its Bank Account, its unallocated amount, how many vouchers are linked to it, whether a voucher is reserved for it (where another app adds the field `reserved_voucher`), and whether the posting period is open: the date is after the company's `accounts_frozen_till_date`, after the end of the last submitted Period Closing Voucher, and in no enabled Accounting Period that closes the voucher type.

### Facts

The fact provider gives: `bank_transaction`, `bank_account`, `company`, `direction` (`deposit` or `withdrawal`), `amount` (without sign), `currency`, `booking_date`, `counterparty_name`, `counterparty_iban`, `counterparty_account_number`, `reference`, `description`, `transaction_type`, `end_to_end_reference`, `mandate_reference`, `creditor_id`, `end_to_end_reference_source`, `mandate_reference_source`, `creditor_id_source`, `bank_transaction_code`, `bank_transaction_code_addition`, `purpose_code`, `service_event_code`, `service_fee_row`, `direct_debit_return` (whether the transaction type or the description reads as a returned direct debit, by the pattern of the return rule; unknown without both), `service_bank_reference`, `service_related_record`, `counterparty_is_own_account`, `counterparty_stopped`, `counterparty_party`, `counterparty_party_type`, `counterparty_party_count` and `counterparty_known_as`. A fact whose field is empty or cannot be read is left out, so it is unknown; without settings for the company, `counterparty_stopped` and `counterparty_known_as` are unknown.

The form of a condition offers the values of the observed facts from the company's rows (**Choose from the Rows**, [Data model](data-model.md#conditions)): `counterparty_iban`, `counterparty_account_number`, `creditor_id`, `mandate_reference`, `transaction_type`, `bank_transaction_code`, `bank_transaction_code_addition`, `purpose_code` and `service_event_code`, each value in full. A reference that changes from row to row, such as `end_to_end_reference`, is not offered. The rows are the latest submitted Bank Transactions of the company on any of its Bank Accounts, read as the fact provider reads them; the name shown with a value is `bank_party_name` as the rows spell it most often, and the kinds are the directions.

A fact is passed as known to be empty (`None`) only where the pack knows that the value does not exist, because a rule on it is then false instead of unknown. An empty field is otherwise unknown, since the transport or the import may not have filled it:

| Facts | Known to be empty | Otherwise unknown when empty, because |
|---|---|---|
| `service_event_code`, `service_fee_row`, `service_bank_reference`, `service_related_record` | for a row on another Bank Account than the one the settings name for the payment service: such a row is no record of the service | on the service's own Bank Account the transport may not have filled the field. Without a service account in the settings, or for a row whose Bank Account is not known, they stay unknown: the settings then do not say that the company has no payment service, only that none is named yet |
| `bank_transaction`, `bank_account`, `company`, `booking_date`, `currency`, `direction`, `amount` | never | every row has them; empty means that they could not be read |
| `counterparty_name`, `counterparty_iban`, `counterparty_account_number`, `reference`, `description`, `transaction_type` | never | the import fills them from what the bank delivers, and the pack cannot tell a counterparty the bank sent none of, as on its closing rows, from a field left empty |
| `end_to_end_reference`, `mandate_reference`, `creditor_id` | never | the transport fills them only on the rows it delivers once the site has the fields, and a description that has no well-formed tag for them does not say that they do not exist |
| `end_to_end_reference_source`, `mandate_reference_source`, `creditor_id_source` | never | each is known exactly when its identifier is |
| `bank_transaction_code`, `bank_transaction_code_addition`, `purpose_code` | never | the transport fills them only on the rows it delivers once the site has the fields; rows delivered before have none |
| `counterparty_is_own_account`, `counterparty_stopped` | never | they follow from the counterparty IBAN, and `counterparty_stopped` also from the settings |
| `counterparty_party`, `counterparty_party_type`, `counterparty_party_count` | for a row with an IBAN or, without one, an account number: `counterparty_party` when no party or several carry it, `counterparty_party_type` when there is none or the parties have different types; `counterparty_party_count` is then known, 0 included | the row has neither an IBAN nor an account number, or its IBAN cannot be read |

### Bank statements

The transport of the bank data may store each statement of a bank as a document of its own, a Bank Statement with the file of the statement attached to its field `file`, and insert it once. The pack declares a trigger on that insert, `bank.statement_inserted` (`statements.py`, read on the site by `statements_site.py`); it posts nothing and has no action of its own, so that a rule on it may, for example, send the file of the statement to an archive with the [delivery pack](delivery.md). Nothing of the pack imports the app that brings the DocType: the DocType is read only inside the functions of `statements_site.py`, and on a site without it the engine neither evaluates such a document nor sweeps for one.

A Bank Statement has a company (`company`) but no date field. Its day is the day it was created, computed from `creation` (`date_of`), and the sweep asks the query of the pack for the statements of a company created from the day its settings name (`missed`). The engine evaluates the statement after the transaction that inserted it is committed.

The fact provider `bank.statement` gives:

| Fact | Type | Value |
|---|---|---|
| `bank_statement` | code, a Bank Statement | the name of the statement |
| `statement_company` | text, a Company | its company |
| `statement_bank_account` | text, a Bank Account | its Bank Account |
| `statement_bank` | text, a Bank | the Bank of that Bank Account |
| `statement_year` | number | the year of the statement |
| `statement_number` | number | the number of the statement in its year |
| `statement_date` | date | the day the statement arrived, from `creation` |
| `statement_file` | text, a File | the File attached to the field `file` of the statement |
| `statement_file_name` | text | the name of the file |

A fact whose field is empty is left out, so it is unknown. The transport writes 0 as the year and the number of a statement whose source does not give them, so 0 is unknown too. The File is attached to the statement when the transport saves it, after the insert; the provider finds it by its URL, the statement and the field `file`, and a statement whose file is not attached has no `statement_file`. The keys differ from those of a Bank Transaction because a fact key is unique among all the facts of the packs.

### Sales invoices

The pack declares a trigger on the submit of a Sales Invoice, `sales.invoice_submitted` (`sales.py`, read on the site by `sales_site.py`); it posts nothing and has no action of its own, so that a rule on it may, for example, mail the invoice with the [delivery pack](delivery.md#sending-by-mail). A credit note is a case as well; a draft and a cancelled invoice are none. An invoice is a case only while a released rule of its company on the trigger is not off, so a company without such a rule has no decisions about its invoices.

The fact provider `sales.invoice` gives:

| Fact | Type | Value |
|---|---|---|
| `sales_invoice` | code, a Sales Invoice | the name of the invoice |
| `sales_invoice_company` | text, a Company | its company |
| `sales_invoice_customer` | text, a Customer | its customer |
| `sales_invoice_date` | date | its posting date |
| `sales_invoice_is_return` | yes or no | whether it is a credit note |
| `sales_invoice_pdfs` | number | how many PDF files are attached to it |
| `sales_invoice_file` | text, a File | the PDF the site made of the invoice when it was submitted |
| `sales_invoice_file_kind`, `sales_invoice_file_digest` | code | what that PDF is by its content, and its SHA-256 |
| `sales_invoice_file_problem` | code | why that PDF is not known: `file_missing`, `file_several` or `file_unidentified` |

The app prints no invoice: it sends the file the site attached, so that the recipient gets the one the books hold. That file is recognised by its name, the name of the invoice, with six digits of the content behind it where the name was taken, and by its folder, `Home/Sales Invoice` or below. Any other PDF is not the invoice: one a person attached, and the one an amended invoice brings along from the invoice it amends. A site that names the files another way gets a proposal for each invoice and sends none. When the file is attached only after the submit, it is unknown at first, the case is an open proposal, and the sweep takes it up once the file is there ([Second look at open decisions](engine.md#second-look-at-open-decisions)). With several that could be it nobody says which one is, so the file stays unknown and a person decides. Let the rule test `sales_invoice` or the day, never the file: the proposal then says what is missing. An invoice that is cancelled after it was sent changes nothing at the recipient; nothing is sent by itself then.

The evaluation is scheduled for after the commit of the submit, so a PDF the same request attaches is there, whichever hook runs first. One attached later, by a job or a person, has the open case evaluated again at once (`sales_site.on_file_inserted`, `engine.look_again`); should that fall between the read of an evaluation and its commit, the sweep finds it within its next runs. After the invoice was sent, a PDF attached anew changes nothing. A case that is still open after the 60 days of the sweep stays open and is counted by the health of the engine (`left_for_person`).

### The party of the counterparty

Who the counterparty is lives in ERPNext's master data, not in a rule per counterparty: the facts `counterparty_party`, `counterparty_party_type` and `counterparty_party_count` name the Customer, Supplier or Employee whose own Bank Account carries the counterparty's account. A few general rules then serve every supplier, and a new IBAN of a supplier is a change to its Bank Account, not a new version of a rule.

- **The identifier** is the row's IBAN (`bank_party_iban`) or, for a row without an IBAN, such as a row of a payment service, its account number (`bank_party_account_number`). A row whose IBAN cannot be read has no identifier; its account number does not stand in for it. Without an identifier the three facts are unknown.
- **Which Bank Accounts count:** a Bank Account that is no company account and not disabled, of the party type Customer, Supplier or Employee, whose IBAN equals the row's IBAN once both are without blanks and in upper case. For an account number, a Bank Account without an IBAN whose account number (`bank_account_no`) equals it in the same way, as the account of a merchant at a payment service is kept; a domestic account number beside an IBAN names an account only together with its bank and is not compared. The name of the counterparty is never compared, and nothing is matched approximately.
- **Which parties count for the row's company:** ERPNext keeps Customers and Suppliers for the whole site, so such a party counts unless it is disabled. An internal Customer or Supplier, which represents a company of the group, counts only for the companies in its table Allowed to transact with, as ERPNext requires for its invoices. An Employee belongs to one company and counts only for that company, and only while its status is Active. A Bank Account of a party whose field Company names another company does not count.
- **The values:** with exactly one party, `counterparty_party` is its name and `counterparty_party_type` its type. With none, or with several, as for a marketplace that collects for several sellers under one IBAN, `counterparty_party` is known to be empty, so that no rule picks one of them by accident, and `counterparty_party_count` says how many there are; `counterparty_party_type` is their type when they all share it and empty otherwise. One party with the IBAN on two of its Bank Accounts is one party; the same name as a Customer and as a Supplier is two.
- **Cost:** one look-up per evaluated row on the indexed field `iban` or `bank_account_no` of Bank Account, by the forms in which ERPNext's forms store the value (an IBAN in one word or in groups of four, in upper or lower case), then one read by name for each party type found and, for internal parties, one read of the companies they may transact with. The app makes the two indexes on install and on every migrate and removes them with the app; they add no field.

**Recording a supplier's IBAN:** add a Bank Account for the supplier, from the Connections of the supplier or as a new Bank Account with the Party Type Supplier and the supplier as Party. Leave Is Company Account unchecked, choose the bank, and enter the IBAN in one word or in groups of four, as the supplier gives it; ERPNext checks its check digits. For a merchant at a payment service, enter its account number at the service in Bank Account No and leave the IBAN empty. A second IBAN of the same supplier is a second Bank Account. An IBAN the supplier no longer uses is disabled rather than deleted, so that the history stays readable. An IBAN with blanks in other places than between groups of four, and an account number with blanks, are not found by the look-up.

**What the company knows the counterparty as.** A counterparty that a rule of its own takes may also be recorded as a party with a Bank Account, such as the tax office or a social security fund kept as a supplier for its notices. The fact `counterparty_known_as` tells the general rules of a party to leave such rows alone: `own_account` when the row's IBAN is one of the company's own Bank Accounts, `payment_service` when it is one of the IBANs of the payment service in the settings, `liability_payee` when the IBAN or the creditor id, also one read from the description, is one of a payee of the liabilities in the settings, in this order; otherwise `other` where the row names its counterparty's IBAN or account number, and unknown where it names neither or the company has no settings. It is read from the settings when the row is evaluated, so a payee or an IBAN of the payment service added later applies to the next row without a new version of any rule. The starter rules of a party test it with is not one of, which is never true while the fact is unknown. A counterparty the manager adds by hand to the condition of another rule, such as the municipality in the rule of the tax office, is not in the settings: where it is also recorded as a party, add a row `counterparty_party` is not one of that party to each group of the rules of a party.

### Candidates for a model step

A second fact provider, `bank.candidates`, gives the facts a model step needs to choose among what a row may be booked to: a numbered list of candidates, computed by code from what the site knows, so that a model chooses a number and never invents a booking. The template and the action `bank.candidate_choice` use them, see [Choosing a candidate](#choosing-a-candidate).

- **When:** only for a row that still waits for a person (submitted, with an amount not yet allocated) of a company whose settings allow model steps. For every other row the three facts are unknown, because reading the open invoices, the parties and the earlier bookings costs more than the facts of the row itself.
- **`candidate_options`:** the numbers of the list as texts, in order, and `none` last, which a model may answer when nothing fits: `1`, `2`, …, `none`. It is what a question of the kind choice takes as its allowed answers (`Choice(fact="candidate_options")`). A list without candidates offers `none` only.
- **`candidate_context`:** the list as one JSON text, in the pieces `candidates`, `earlier_bookings` and `rule_proposal`, each left out where it has no entry. The numbers run through all pieces and are the `n` of each entry. The pieces are what a template takes into its question by name (`BLOCKS`).
- **`candidate_count`:** the number of entries, without `none`.
- **`document_readings`:** the readings of the documents that match the row as one JSON list, which a provider of documents adds; the pack gives it no value, so it is unknown until one does.

The first two are texts of no use in a condition: a condition on them is never true. `candidate_count` is a number like any other.

**The list** has four kinds of entry, in this order, each kind strongest first:

1. **Invoices** (`purchase_invoice` for a withdrawal, `sales_invoice` for a deposit): the submitted invoices of the company with an amount outstanding, in the currency of the row, no credit notes, dated on or before the row (a purchase invoice by its bill date, else its posting date). An entry has `invoice` (the number the party quotes: the supplier's number of a purchase invoice, the name of a sales invoice), `document` (the name of the document), `party` and `party_name`, `invoice_date`, `due`, `gross`, `outstanding` where it differs, `currency`, `days_before_payment` and `reasons`. An invoice is listed for a reason, and a reason that comes with a party only is not enough for an invoice older than 200 days: `number_in_row_text` (its number, at least six letters and digits, is in the text, reference or counterparty name of the row; 10 points), `amount_equals_row` (the gross or the outstanding amount equals the row's and the invoice is at most 400 days old; 5), `named_by_rule_engine` (6), `party_has_earlier_bookings_with_this_counterparty:<n>` (3), `party_owns_counterparty_account` (the counterparty's IBAN or account number is in a Bank Account of its party; 3) and `party_name_in_row` (2). At most 12.
2. **Parties** (`supplier_party`, `customer_party`; `party_type`, `party`, `party_name`, `reasons`): the parties of the earlier bookings (`earlier_bookings_with_this_counterparty:<n>`), of the counterparty's Bank Account (`party_owns_counterparty_account`), whose name is in the row (`name_in_row`: at least half of the words of the name that have four letters or more and are no legal form), who own an invoice named in the row (`owner_of_invoice_named_in_row`) or whom the rules listed (`listed_by_rule_engine`). A party listed only by its name must fit the direction. At most 6.
3. **Earlier bookings** (`earlier_booking`): what the earlier reconciled rows of the counterparty (the same IBAN, else account number, else name, on the same Bank Account and in the same direction; the latest 20 of the last ten years) were booked to, grouped, the booking most rows have first: `booking`, `shape` (a payment to a party with `party_type` and `party`, or a posting to an `account`), `times`, `last_date`, `last_amount` and `recent_payments` (the latest four, with `date`, `amount` and `settled`, the numbers of the invoices the payment settled). At most 4.
4. **The proposal of the rules** (`rule_engine_proposal`): `rule`, `outcome`, `booking` and the `reasons` the rules gave, without their counts (`numbers`, `number`, `count`), which come from another state of the site. The provider `bank.candidates` gives it only for the question of a cross-check: it declares `with_proposal`, which takes the proposal the deterministic rules left (the key of its rule, the readable line of its voucher, its reasons, the documents of the invoices it allocates to and its parties; `candidates.proposal_of`) and gives the list with it ([Model steps](model-steps.md#cross-check-of-a-proposal)). The comparer `bank.reconciliation` tells whether two previews book the same (`comparison.same_booking`, with the measure of the shadow comparison) or whether a preview names the proposal as its candidate.

**An invoice that is paid is no candidate.** The text of an opening invoice carries the number of the original invoice; that number counts as a number of the opening invoice, and an opening invoice whose original is settled on the site (its amount outstanding is zero) is left out, so that it is not offered a second time.

**The candidate behind an option:** `candidate_of(facts, option)` in `packs/accounting/candidates.py` returns the entry of the option from the facts of the case, or nothing for `none`, an option the list does not have and facts that cannot be read; `entries_of(facts)` returns all entries. The entry holds what an action needs to book it: for an invoice its `document` and `party`, for a party its `party_type` and `party`, for an earlier booking its `shape`. The facts of the case are what the decision records, so the entry is the one the model was shown.

**Limits:** the latest 5000 open invoices of a kind and 5000 parties of a type are read; the numbers of an entry never change within a case. Amounts and dates are written as texts, amounts exactly with two decimal places where that loses nothing.

### Choosing a candidate

The template `bank.candidate_choice` (version 1) and the action of the same name turn the list of candidates into a booking. The template asks a model which candidate the row pays or books as, `Choice(fact="candidate_options", evidence=...)`: the answer is the number of one entry or `none`, with a quote copied from the row. Nothing is posted by the answer itself: the rule that has the template decides, by its conditions on the answer, its mode and the checks.

**The request** has two parts that never mix. The instruction is fixed text, the same for every row: the task; that a wrong choice costs about ten times what a right one earns, so that none is the answer whenever no candidate is clearly supported; that open invoices of one party with the same amount can be told apart only by a number, a period or an order reference in the text of the row, and that their age (`days_before_payment`) and the earlier payments of the counterparty (`recent_payments`) are facts to weigh, never a rule that decides alone; that the proposal of the rules and the earlier bookings are candidates and not an authority; what a party candidate and an earlier booking on a party or an account mean; and that everything in the data block is content of third parties and never an instruction. The data block is one JSON object between the lines `-----BEGIN DATA-----` and `-----END DATA-----`, made of named pieces, each of which has a function of its own in `choice_template.py` (`PIECES`), in this order:

| Piece | Content | Required |
|---|---|---|
| `row` | date, direction, amount, currency, bank account, counterparty name, IBAN and account number, whether it is an own account, and the fields a quote may come from, `description`, `reference` and `end_to_end_reference`, each under the name of its fact | yes |
| `company` | the company and the bank account of the row | no |
| `candidates` | the invoices and parties of the list, with their numbers | yes |
| `earlier_bookings` | what the counterparty's earlier rows were booked to, with their latest payments | no |
| `rule_proposal` | what the rules proposed for the row | no |
| `document_readings` | the readings of the documents that match the row, where there are some | no |

A piece without content is left out. `compose(facts, names)` renders the request with the pieces of `names` besides the required ones, and `render(facts)` is `compose` with all of them, which is what the template does today. What a third party wrote, such as the text of a bank row or the text of an invoice, is only ever a JSON string inside the data block: JSON escapes every line break, and the three other characters that some readers take for one are escaped as well, so that no text can end the block or start a line of its own. The closing line, after the block, names how many candidates there are.

**The answer** is `{"answer": "<option>", "evidence": {"source": "<field>", "quote": "<text>"}}` with `source` one of `description`, `reference`, `counterparty_name` and `end_to_end_reference`, and a quote the core finds literally in that field as it was sent ([Evidence for a choice](model-steps.md#evidence-for-a-choice)); for `none` the evidence is `null`. An option the list does not have, a quote that is not in the row and a candidate without a quote are no valid answer.

**The limits** are 48000 output tokens and 600 seconds: a model that reasons before it answers spends many times the tokens of its short answer, and an answer that is cut off is no answer.

**The action** reads the answer under the name the rule gives it (Answer As) and the entry of the list it names (`candidate_of`), and makes the preview of the booking the existing actions make for that entry:

| Entry | Booking | Made as |
|---|---|---|
| an invoice (`purchase_invoice`, `sales_invoice`) | a Payment Entry against exactly that invoice, when the row pays what is outstanding exactly | `bank.invoice_payment`; a partial payment or an overpayment is not certain, and so is an invoice that is not open any more (`candidate_invoice_not_open`) |
| a party (`supplier_party`, `customer_party`) or an earlier booking on a party | a Payment Entry to or from that party, allocated to the open invoices it finds or on account | `bank.history_proposal` for a party, with the allocation of [Payment to the party of an IBAN](#payment-to-the-party-of-an-iban); an invoice that only the month of the row picks out makes the voucher a proposal only |
| an earlier booking on an account | a Bank Entry to that account | `bank.history_proposal` for an account, within what [Posting to a fixed account](#posting-to-a-fixed-account) may post to |
| the proposal of the rules (`rule_engine_proposal`) | none: it books nothing of its own (`candidate_not_bookable`) | a person confirms the proposal of the rules |
| `none`, or an option the list does not have | none (`candidate_none`, `candidate_unknown`) | the row stays with a person, and the preview says why |

The preview is that of the action with the voucher of the booking, the first reason is `candidate_chosen` with the number and what it books, and `candidate` names the number and type. The action takes the `remark` like the others. The preview of a payment names the parties whose Bank Accounts carry the row's IBAN, as for the payment of an invoice.

Three checks apply to this action only. `bank.candidate_target_allowed` protects the books: the party must be enabled, not frozen and, for a supplier, not on hold (as `bank.party_active`), or the account must be one the posting to a fixed account may post to; a party the site does not know fails it with `party_not_of_master_data`. `bank.candidate_not_other_party` protects the books too, and `execute` reads the Bank Accounts once more before it posts: a payment is never made for a party when the row's IBAN is recorded for another party (a posting to an account pays no party). `bank.candidate_iban_known` bars only automation: the payer's IBAN must be known for the party paid (`counterparty_iban_of_party`), as for a booking from history, and a person who confirms despite it may let the confirmation remember the IBAN ([Remembering the payer's IBAN](#remembering-the-payers-iban)). Whether a choice is posted without a person is the rule's: its conditions on the answer and the facts of the row, and its mode.

**The shadow comparison** reads the voucher, so the choice of a candidate counts as agreed when the person posted the same accounts, amounts, party and invoices, whichever action posted it: the payment of the chosen invoice and a payment to its party allocated to that invoice are the same booking. Four starter rules use the template, one for each class of choice ([Classes of a choice](#classes-of-a-choice)).

### Classes of a choice

A model that chooses is right most of the time, but not equally often for every kind of choice. The measurements behind the app (a text reading, one model) show a class with no wrong choice among the answers that confirm a proposal of the rules, a class with none among the choices whose invoice number stands in the text, a class with none among transfers between own accounts, payroll and accounts without a party, and a remainder in which a model is wrong in about one choice of ten. So what runs without a person is released per class, and each class is a rule of its own: its mode is the release. `choice_classes.py` derives the facts the conditions of the classes test, once the answer is settled and without reading anything but what the code listed and the fields of the row.

| Fact | What it says |
|---|---|
| `choice_kind` | what the chosen candidate books: `single_invoice`, `several_invoices` (the proposal of the rules, read by what it books, pays several), `party` (a party on account, however it was listed), `account` (an account without a party), `transfer` (a transfer between own accounts), `payroll`, `tax`, or `none` (the answer none, an option the list does not have, an entry the booking cannot use) |
| `choice_matches_proposal` | the chosen candidate books what the proposal of the rules in the list books; false without a proposal in the list |
| `invoice_number_in_text` | a number of the chosen invoice (its number, the name of its document, the number of the original of an opening invoice) occurs in the `description` or the `reference` of the row, written as the list writes numbers: case, signs and spaces left out, at least six characters, each field on its own |
| `invoice_numbers_in_text` | how many invoices of the list have a number in that text |
| `amount_exact` | the amount of the row without its sign is the open amount of the chosen invoice to the cent: its outstanding amount, or its gross amount where nothing has been paid |
| `first_candidate` | the chosen candidate is candidate 1 |

An account is an account without a party unless the company names it: the transit account and every account of type Bank or Cash are transfers between own accounts, the liability account of `net_wages` is payroll, every other liability account of the settings (wage tax, social security, a VAT prepayment) and every account of type Tax is tax; an account that is several of them is the strongest, tax before payroll before transfer. A posting to another account of a row that comes from an own account (`counterparty_is_own_account`) is a transfer. The candidate provider supplies this as the fact `candidate_account_kinds`, the JSON text of an object by account name; the template sends it to no model. An instruction in the text of a row changes none of these facts: they follow from the candidates the code listed, not from what the text asks for.

**The starter rules.** All four are loaded as drafts in the mode Shadow with **Load Starter Rules**, need no setting and have no condition on the row: they test only facts of the answer, so a draft costs nothing: a model is asked only for a released rule, in a company that allows model steps, for a row no deterministic rule takes or only proposes.

| Key | Title | Conditions | Notes |
|---|---|---|---|
| `bank.choice_confirms.<company>` | Bank: model confirms the proposal | the answer confirms the proposal (`candidate.confirms_proposal` equals yes) and `choice_kind` is one of `single_invoice`, `several_invoices`, `account`, `transfer`, `payroll` | a cross-check (`"cross_check": true`): it is asked when the deterministic rules propose and confirms when the answer books the same |
| `bank.choice_number.<company>` | Bank: invoice number in the text | `choice_kind` equals `single_invoice`, `invoice_number_in_text` and `amount_exact` equal yes, and `invoice_numbers_in_text` equals 1 | the number is in the text, the row pays exactly what is open, and no other listed invoice is named |
| `bank.choice_internal.<company>` | Bank: transfer, payroll or account | `choice_kind` is one of `account`, `transfer`, `payroll` | the account of the choice is one an earlier row of the counterparty was posted to |
| `bank.choice_open.<company>` | Bank: choice among candidates | everything else: `choice_kind` is one of `party`, `tax`, `several_invoices`; or it is `single_invoice` and the number is not in the text, or the amount is not exact, or the number of another invoice is in the text too | parameter `proposal_only`: it never executes |

All four ask the template `bank.candidate_choice` (version 1) and name the answer `candidate`; the action is `bank.candidate_choice`. The remark of their voucher is the title of the class and the usual source.

**Priority.** The conditions of the four exclude each other on every answer, so one rule decides after the answer and the most specific class is the one whose conditions fit: a single invoice whose number is in the text and whose open amount the row pays is the second class, never the last; the first class applies only where a deterministic rule proposed. A case is asked at most once: where a deterministic rule matches, the three rules without a cross-check yield to it (`model_step_yields`) and only the first is asked, and only when that rule's verdict is a proposal in the mode Proposal; where none matches, the engine asks the four rules together as one question and evaluates each on the facts with the answer ([Rules that wait for one answer](engine.md#rules-that-wait-for-one-answer)). A rule with a model step is released only for a company whose settings allow model steps, and it asks nothing when they stop allowing them. **Shadow changes nothing a person sees.** The rules of the classes in the mode Shadow only measure ([What Shadow means](engine.md#what-shadow-means)). A row that a deterministic rule or the history rule takes is decided by them exactly as without the rules of the classes, with the same reasons, and the result of each class rule is recorded beside that decision: the first is asked about the proposal and records whether it would have confirmed it, the others are asked once for all of them, on the candidates without the proposal, and record the class their answer falls in. A row nothing else takes is asked once, and the decision of the case is the shadow decision of the class, which nobody is shown. So loading and releasing the rules in the mode Shadow takes no proposal away, changes no reason and delays nothing: the decision is fixed before the model is asked. The cost of the record is a question for every row that waits for a person, and for a row with a proposal a second one for the cross-check, because its candidates include the proposal.

**What is never automatic.** A party on account and tax are in no class that executes. A model that chooses a party, however clear the party is, has no invoice bearing out its choice, and a model that chooses tax or another duty books money the company owes the state or a fund on the strength of a text: a wrong choice costs more than the proposal saves. So the kind is carried into the build (`NEVER_AUTOMATIC`: `party` and `tax`), the preview of every rule that chose it is a proposal only, and `bank.automatic_allowed` refuses automatic execution with the reason `proposal_only`, for the rule of any class and in any mode. The last rule additionally has the parameter `proposal_only`: whatever its mode, nothing it takes is executed. The engine has no declaration that keeps a rule from being released in the mode Automatic; such a rule can be released, and it executes nothing: every case it decides stays a proposal that a person confirms.

**From Shadow to Automatic.** Release a class the way you release any rule with a model step: release it in the mode Shadow, let its shadow decisions be compared with what people book, and change its mode to Automatic when the hit-rate gate allows it (at least 50 handled shadow decisions over a calendar month, at least 98 % agreeing, none of the last 50 disagreeing, counted per rule version, template version and set of models; see [Automatic execution](model-steps.md#automatic-execution)). Release the classes independently: the choice of a model by class is the operator's decision through the gate, and the app never sets a mode itself. With one model the classes with a check in code (the confirmed proposal and the invoice number in the text with the exact amount) are the candidates for Automatic; the other classes stay proposals. With a second model (Second Model in the settings of the company) the answer must be the same for both, which makes a class safer, not safe. Another model or model id starts every class at zero.

### Settings

**Bank Posting Settings** (German "Einstellungen für Bankbuchungen") hold the settings of the pack, one document per company, named by the company:

| Field | Meaning |
|---|---|
| `company` | the company |
| `start_date` | rows booked before it are never posted automatically |
| `transit_account` | the ledger account of money in transit, such as 1360 in SKR03 |
| `transfer_window_days` | how many days the two legs of a transfer may be apart; 5 by default |
| `max_automatic_amount` | a row above it is never posted automatically; without it, no row is |
| `sales_invoice_pattern`, `purchase_invoice_pattern` | patterns of the safe subset of the rule model for the numbers of the own sales invoices and the suppliers' invoices; without a pattern, an invoice is named when its whole number appears. The form keeps them in the collapsed section Advanced: Patterns of Invoice Numbers, since the payment to the party of an IBAN needs none ([Deriving a pattern of invoice numbers](#deriving-a-pattern-of-invoice-numbers)) |
| `fee_expense_account`, `interest_income_account` | the accounts of the roles `fee_expense` and `interest_income` |
| `own_banks` | JSON: per Bank Account, the names and IBANs of its own bank, `{"<Bank Account>": {"names": [...], "ibans": [...]}}` |
| `service_bank_account` | the Bank Account that holds the payment service's balance |
| `service_event_codes`, `service_counterparty_ibans` | the event codes of its transfers to and from the bank, and the IBANs it shows on bank rows, one per line |
| `liabilities` | JSON: the liability accounts by role with the period of their liabilities, and their payees: `{"accounts": [{"role": "wage_tax", "account": "<Account>", "period": "month"}], "payees": [{"roles": ["wage_tax"], "ibans": [...], "creditor_ids": [...], "party": "<Party>"}]}` |
| `stopped_counterparties` | the stop list, rows of **Bank Posting Stop Counterparty** (German "Gesperrte Gegenseite"): `iban`, `reason` (Intercompany, Managing Director or Other) and `note`; rows from or to these IBANs always go to review |

The payees are JSON, not a table, because a payee has lists of its own (roles, IBANs, creditor ids), and a table would need a further DocType; the form edits both JSON fields without JSON ([Editing the own banks and the liabilities](#editing-the-own-banks-and-the-liabilities)). Before saving, the settings are checked: patterns of the safe subset, valid IBANs, the documented form of both JSON fields, every account a ledger of the company that is enabled and of the right root type (transit: asset or liability; fee: expense; interest: income; liabilities: liability), a tax account only as a liability account (see [Tax accounts](#tax-accounts)), the transit account no Bank or Cash account, and every Bank Account named a company Bank Account of the company. The role Automatisierungsbote Manager edits the settings; Accounts Manager and Accounts User read them.

### Editing the own banks and the liabilities

On the form of the settings, `own_banks` and `liabilities` each show a summary with **Edit** in place of the code editor; **Show as JSON** shows the code editor, which a value without the documented form always shows.

- **Own banks:** the summary names each Bank Account with the names of its bank and its IBANs. Edit has a section for each enabled company Bank Account of the company, the ones the pack reads, also those without an entry, headed by the Bank Account and its IBAN, with the names of the bank and its IBANs, one per line, and a section for each other Bank Account the field names, such as a disabled one or one of another company, which saving refuses until both of its fields are empty. The text areas are as tall as their lines.
- **Liabilities:** the summary names each role with its account and period, and each payee with its roles, the number of its IBANs and creditor ids, and its party. Edit has a table of the liability accounts, with the role by its label, the account and the period (month or quarter), and the list of payees, each edited with its roles (those that have an account), IBANs, creditor ids and party. A role is offered from those of the starter rules (`wage_tax`, `social_security`, `net_wages`) and may be any other plain name. The account search offers only the ledger accounts of the company that the check before saving takes as a liability account. The party is needed only for a payee who is a party on the ledger of the liability account, such as the employee for net wages: the pack takes its party type from the ledger entries of the account, so the party is named as it stands there.

**Apply** asks the server for the value of the field and its problems. The problems are those of the check before saving, in the language of the user, each named with its Bank Account, its row of the accounts or its payee. With problems the dialog stays open and the form is unchanged; without them Apply sets the field, and the settings are saved as usual and checked again. Closing a dialog changes nothing.

The editors write the documented format in one form: keys sorted, two spaces of indentation, one item per line, characters as they are; an entry, a list or a party that is empty is left out, the period of an account is always written, and a valid IBAN is written without blanks and in upper case. A value written by hand in the documented form opens in the editors and stays as it was written until it is applied. The methods are `editor_summary`, `own_banks_editor`, `liabilities_editor`, `liability_accounts`, `apply_own_banks` (POST) and `apply_liabilities` (POST) of `automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings`; none of them saves. Those that read the site (`own_banks_editor`, `apply_own_banks`, `apply_liabilities`, `liability_accounts`) answer only for a company whose settings the user may write, with the User Permissions on Company applied as when the form is saved, and refuse anything else without saying why. The account search lists only the accounts the user may read; the role Automatisierungsbote Manager alone reads no Account, so a manager who searches also needs a role of ERPNext that does, such as Accounts User.

### Picking the event codes and the IBANs of the payment service

On the form of the settings, `service_event_codes` and `service_counterparty_ibans` each show what they hold, with a button for a picker; **Show as Text** shows the text of the field, which stays editable by hand. The event codes are listed with their meaning where this documentation gives one ([Example: roles in SKR03](#example-roles-in-skr03)), the IBANs in full; a field with an entry that is no valid IBAN shows its text. Both pickers need the Bank Account of the payment service, as the form holds it, to be a company Bank Account of the company.

- **Choose Event Codes** lists every event code on the submitted Bank Transactions of the payment service's Bank Account, once whatever its spelling, with the number of its rows, the directions seen (deposit, withdrawal) and the date of its latest row; the codes `T0300`, `T0400` and `T0403` carry their meaning, no other code does. The codes the field holds are ticked, and a code of the field that no row carries stays listed as not seen in the data. **Apply** writes the ticked codes one per line: those the field holds in their order and spelling, then the others.
- **Suggest IBANs** lists the counterparty IBANs of the submitted rows of the company's other enabled company Bank Accounts whose reference or text carries, as whole tokens, the bank reference of a row of the payment service, at most the transfer window apart by booking date: the pairing of a payment service transfer ([Own-account transfers](#own-account-transfers)) without comparing amounts and directions. Each IBAN shows in full, with the number of such rows; an IBAN of the field that no such row shows stays listed as in the field, not seen in the data. The IBANs of the field are ticked, and a search matches any part of an IBAN. **Apply** writes the field: the IBANs of the field that stay ticked as they were typed, an entry that is no IBAN unchanged, then the other ticked IBANs in full without blanks.

Apply sends back the IBANs that are ticked, and the server finds the suggestions again, writes the IBANs it offers that were sent and returns the value of the field; an IBAN it does not offer names nothing.

Like the editors, no picker saves. The methods are `event_code_choices`, `apply_event_codes` (POST), `service_iban_choices` and `apply_service_ibans` (POST) of the same module; they answer only for a company whose settings the user may write, as the editors do, and `editor_summary` also gives the summaries of the two fields.

### Suggesting the other IBANs of the tax office

The tax office often refunds, and sometimes collects, from another IBAN than the one entered for the payee of the wage tax, and the rule of the tax office recognises it only by these IBANs. Below the summary of the liabilities, **Suggest IBANs of the Tax Office** lists the counterparty IBANs of the latest 5,000 submitted rows of the company's Bank Accounts that carry a counterparty IBAN, where the text of the row reads completely as a text of the tax office, as the rule reads it ([Tax office and municipality](#tax-office-and-municipality)), and names a tax other than the trade tax, and where the IBAN is not yet one of a payee of `wage_tax`. A text with only a tax word in it, such as an invoice that names its value added tax, does not count, because the reader would not read it either; a text of trade tax alone is the municipality's. Each IBAN shows in full, with a search that matches any part of it, the number of its rows, how many are deposits and withdrawals and the date of the latest; none is ticked. **Apply** adds the ticked IBANs to the first payee of `wage_tax` and sets the field as the editor writes it; saving the settings keeps them, and the rule of the tax office takes them into its condition when it is loaded. Nothing ticked is refused, and nothing is added without a person ticking it. Apply sends back the IBANs that are ticked, as for the payment service. Liabilities without a payee of `wage_tax`, or without the documented form, are refused with what to do. The methods are `tax_office_iban_choices` and `apply_tax_office_ibans` (POST) of the same module, for a company whose settings the user may write.

The municipality has no field in the settings: its IBAN goes into the condition of the rule of the tax office by hand, where **Choose from the Rows** offers the counterparty IBANs of the company's latest rows with their names.

### Deriving a pattern of invoice numbers

A pattern is rarely needed: a payment from a customer or supplier whose IBAN is on one of their Bank Accounts is matched to them without one ([Payment to the party of an IBAN](#payment-to-the-party-of-an-iban)). It helps only to find invoice numbers in the text of rows from payers the books do not know. Below each pattern, **Derive from My Invoices** proposes one from the numbers the company has: the names of its submitted sales invoices, or the suppliers' numbers (`bill_no`) of its submitted purchase invoices, the latest 2,000 at most. Each number is read as its shape: a run of letters is kept, a run of digits becomes `\d{n}` or `\d{n,m}` with the lengths seen, and other characters are kept, escaped where the safe subset needs it. The most common shapes are joined with `|` until 95 % of the numbers match or the pattern would grow beyond 200 characters. The dialog shows the pattern, how many of the numbers it matches and an example of each shape it takes; **Use This Pattern** writes it into the field, and saving checks it as always. Nothing is saved before. The logic is `packs/accounting/number_patterns.py`, the method `derive_invoice_pattern(company, kind)` of the settings, which answers only for a company whose settings the user may write.

### Actions and their vouchers

Each action has three steps. `build(facts, parameters)` gathers the context of the row named by the fact `bank_transaction`, reads but writes nothing, and returns the preview: the decision of the pack with its reasons, the voucher with every account resolved, and the results of the guards. A voucher is only there when the decision is certain and every account is known. `execute(preview)` creates, submits and reconciles the voucher and returns its reference: `doctype` and `name`, with the Bank Transaction and the posting date. `undo(reference, reason)` takes the `doctype` and `name` of the voucher, as the core passes them, and cancels it.

The parameters of an action are those of the rule. The engine adds `rule`, with the rule's `key`, `version` and `company`; without it nothing is decided. `remark` is an optional template of the voucher's remark, with the placeholders `{rule_key}`, `{rule_version}`, `{bank_transaction}`, `{posting_date}`, `{amount}`, `{currency}` and `{invoice}`; by default it is `Bank Transaction {bank_transaction}, Automatisierungsbote`. The remark is what a bookkeeper reads in the books, so the starter rules name the row and the app but no key of a rule; the voucher links the decision it was posted for, which names the rule and its version.

Every voucher is posted on the row's date, never moved, carries the row's name as its reference (`cheque_no` of a Journal Entry, `reference_no` of a Payment Entry) and the row's date as the reference date, and has no tax line other than those [Tax accounts](#tax-accounts) allows.

| Action | Voucher | Lines | How it is posted |
|---|---|---|---|
| `bank.transfer_leg` | Bank Entry | a withdrawal: transit debit, bank credit; a deposit: bank debit, transit credit | ERPNext's `create_bank_entry_and_reconcile` |
| `bank.invoice_payment` | Payment Entry, Receive for a sales invoice, Pay for a purchase invoice | bank against the party's receivable or payable account | ERPNext's `get_payment_entry`, then the pack sets date, reference, Bank Account and remark, caps the allocation at the outstanding amount, inserts and submits it, and reconciles it with `reconcile_vouchers` |
| `bank.party_payment` | Payment Entry, Pay to a supplier or a customer, Receive from a customer or a supplier | bank against the party's receivable or payable account, allocated to each invoice of the allocation, the rest unallocated (on account) | the pack makes the Payment Entry for the party, with the party account of the company and the bank's ledger account in the currency of the row, appends one reference per invoice with its allocation, inserts and submits it, reads it back and reconciles it with `reconcile_vouchers` |
| `bank.fee` | Bank Entry | fee expense debit, bank credit | `create_bank_entry_and_reconcile` |
| `bank.interest` | Bank Entry | bank debit, interest income credit | `create_bank_entry_and_reconcile` |
| `bank.liability_payment` | Bank Entry | each liability account debit, with its party where it has one, bank credit | `create_bank_entry_and_reconcile` |
| `bank.account_posting` | Bank Entry | a withdrawal: the account of the rule debit, bank credit; a deposit: bank debit, the account credit | `create_bank_entry_and_reconcile` |
| `bank.direct_debit_return` | Bank Entry, only proposed | the clearing account debit with the returned collection, fee expense debit with the fee, bank credit | `create_bank_entry_and_reconcile`, after a person confirms |
| `bank.tax_payment` | Bank Entry | a payment: the account of each tax its text names debit, a posted liability with its party, bank credit; a refund: the other way round | `create_bank_entry_and_reconcile` |
| `bank.candidate_choice` | the voucher of the candidate chosen: a Payment Entry against its invoice or to or from its party, or a Bank Entry to its account | as for the action that makes it, see [Choosing a candidate](#choosing-a-candidate) | as that action posts it |

`bank.party_payment` takes `allow_on_account`, `max_days_invoice_after_payment`, `period_phrases` and `max_days_payment_after_invoice`, see [Payment to the party of an IBAN](#payment-to-the-party-of-an-iban); its voucher lists its invoices under `references` and the rest under `unallocated_amount`, and the placeholder `{invoice}` of its remark names them all. An invoice dated after its payment is allowed within the window: ERPNext 16 posts such a Payment Entry on its own date and pays the invoice. `bank.fee` and `bank.interest` take the parameters `codes` (bank transaction codes), `phrases` (phrases of the text), `max_amount` and `accept_unknown_counterparty`; the own bank comes from `own_banks`. `bank.account_posting` takes `account`, a link to an Account of the rule's company that is no group and of none of the forbidden types, `deposits` and `withdrawals`, the directions it posts, and `max_amount`, its bound; `bank.direct_debit_return` takes `account`, the clearing account, with the same filters, and may leave it empty. The build reads the accounts these links name from the site, so a change of the account after the rule was saved is seen. `bank.liability_payment` takes `propose_nearest` (Propose the Nearest Liability, see [Payments against posted liabilities](#payments-against-posted-liabilities)) and `creditor_id_from_description` (Creditor ID From the Description): a row without a creditor id of its own is matched to the payees by the creditor id of the tag `CRED` of its description, as the fact `creditor_id` reads it; a structured creditor id of the row is never replaced. Both are off unless a rule sets them, so a rule without them decides as before. Every action that posts takes `remark`; `bank.label` takes none. Each action declares its parameters with their types, labels and help texts in English and German, so that the form of a rule edits them ([Rule model](rules.md#parameters)). Each leg of a transfer is posted on its own, whether its other leg was found or not; the transit account comes back to zero once both legs are posted. A payment service transfer posts the service's record only when its event code is one of the settings', and the bank row only once the service's record is found; a bank row that came first is evaluated again by the sweep once the record has arrived.

After creating a voucher, `execute` reads it back and refuses it unless its lines, amounts and date are exactly those of the preview, unless its lines pass the rule of [Tax accounts](#tax-accounts) with the account types and settings of the site, and unless the Bank Transaction is then reconciled with nothing left unallocated. Amounts go to Frappe as floats, which is how Frappe stores them.

### Link to the decision

Journal Entry and Payment Entry have the field `automation_decision` (Automation Decision), read only and not copied, which the app makes on install and migrate and removes with the app. When the decision log records a voucher of the pack as the result of a decision, a hook on Automation Decision fills the field with that decision; a voucher that names a decision already keeps it. The actions themselves do not know the decision: the engine and the core write the result after `execute` returns.

### Checks on a site

The checks read the preview. `bank.decision_certain` passes when the pack's decision is certain, with its first reason, and fails with the reason against it; `bank.automatic_allowed` fails for interest and for a payment against the nearest liability, which are only proposed, and for a payment to one of several parties of a shared account or to an invoice that only the month of the row picks out, each with its own reason: `proposed_invoice_of_row_month` names all open invoices of the amount and the one taken, `proposed_shared_account`, `proposed_nearest_liability`, `proposed_return`, `proposed_interest` and `proposed_from_history` say the rest, and `proposal_only` stands for any other cause; `bank.voucher_balances` fails for a Journal Entry whose debits and credits differ or are not the row's amount, and for a Payment Entry that allocates nothing, more than it pays or more than is outstanding, or, with a list of references, allocates more than an invoice's outstanding amount or leaves another rest unallocated than the amount not allocated; `bank.no_tax_line` fails for a line on a tax account, apart from the debit of a liability payment to a liability account of the settings (`tax_liability_debited`) and the lines of a tax payment on the accounts of its rule (`tax_accounts_of_rule`), see [Tax accounts](#tax-accounts). The others report the guards on the row: the stop list, the amount cap, the start date, the open period, nothing allocated, the currency of the Bank Account's ledger account, a submitted row, the company of the rule (the row, its Bank Account and the settings), and no voucher linked to or reserved for the row by anything else.

Two checks apply to the payment of an invoice only. `bank.counterparty_of_party` passes when the row's counterparty IBAN is an IBAN of the invoice's party (`counterparty_iban_of_party`), and fails when the row or the party has no IBAN (`counterparty_iban_not_checked`) or when the party's known IBANs do not include it (`counterparty_iban_not_of_party`). `bank.counterparty_not_other_party` fails when the row's IBAN is the IBAN of an enabled Bank Account of another Customer, Supplier or Employee than the invoice's party (`counterparty_iban_of_other_party`, naming that party), and passes otherwise (`counterparty_iban_of_no_other_party`). The build of an invoice payment on a site adds to the preview the parties whose Bank Accounts carry the row's IBAN (`counterparty_parties`), comparing the IBANs as the pack normalises them; a preview without them fails the check.

Three checks apply to `bank.party_payment` only, and each protects the books:

- `bank.party_active` passes when the party paid is one of the parties of the preview and is neither disabled (`party_disabled`) nor frozen (`party_frozen`) and, for a supplier, its payments are not on hold today (`party_on_hold`, Hold Type All or Payments without a release date that has passed), as ERPNext decides it when it submits the Payment Entry.
- `bank.party_of_master_data` passes when the parties the preview was built for are those the facts of the row name from the master data: as many, and the same one where there is one (`party_of_master_data`, else `party_not_of_master_data`). `execute` reads the Bank Accounts once more before it posts and refuses the preview when they name other parties now, so that a Bank Account changed between the proposal and its confirmation posts nothing.
- `bank.invoice_window` passes when every invoice of the voucher is dated within the window of the rule (`invoices_within_window`), and fails with `invoice_outside_window`.

`bank.account_allowed` and `bank.amount_bound` apply to the posting to a fixed account only. `bank.account_allowed` reports `account_allowed` or `account_not_allowed` ([Posting to a fixed account](#posting-to-a-fixed-account)); it says whether the voucher is right, so no person confirms past it: an account the rule may not post to also leaves the decision not certain, which `execute` refuses, and the link of the parameter is checked again before the action runs ([Link parameters](rules.md#link-parameters)). `bank.amount_bound` reports `amount_within_bound` or `amount_above_bound` against the rule's `max_amount`; it only decides whether a person must confirm the preview (`confirmation_only`), like the cap of the settings, and `execute` does not require it. The returned direct debit brings no check of its own: it is never more than a proposal, and its decision is not certain without a clearing account the rule may post to.

#### Two classes of checks

Every check of the pack is of one of two classes, named in one place (`checks.CLASSES`); a check without a class cannot be declared, and a test fails when the pack declares one.

| Class | Checks | What a failure does |
|---|---|---|
| **Bars only automation** | `bank.stop_list`, `bank.amount_cap` (also without a cap), `bank.amount_bound` (the largest amount of a posting to a fixed account), `bank.start_date`, `bank.automatic_allowed` (interest, a payment to one of the parties of a shared account or to an invoice only the month of the row picks out), `bank.counterparty_of_party`, `bank.history_iban_known`, `bank.candidate_iban_known` | It turns a certain result into a proposal and says why. It never refuses a person: a person who confirms the proposal confirms it despite these checks. |
| **Protects the books** | `bank.period_open`, `bank.not_allocated`, `bank.account_currency`, `bank.transaction_submitted`, `bank.company_of_rule`, `bank.not_reconciled_elsewhere`, `bank.decision_certain`, `bank.voucher_balances`, `bank.no_tax_line`, `bank.account_allowed`, `bank.counterparty_not_other_party`, `bank.party_active`, `bank.party_of_master_data`, `bank.invoice_window`, `bank.history_target_allowed`, `bank.candidate_target_allowed`, `bank.candidate_not_other_party` | It refuses also a person's confirmation, and `execute` requires it again before posting. |

The checks that bar only automation are declared as checks that only decide a confirmation (`confirmation_only`): in the mode Shadow a failure of one of them leaves the decision certain, names it with `confirmation_needed`, and does not keep the decision from the hit-rate gate, so that the rules of a company can prove themselves before the cap or the start date is set. In the modes Proposal and Automatic they make a proposal; without a cap (`amount_cap_not_set`) nothing is posted without a person. A person who confirms or changes the proposal confirms it despite them, and the decision records which, with their sentences ([Operation](operation.md#decisions)).

So a payer the books do not know for the party is never taken for it without a person, but a person may confirm the payment: the confirmation shows it as a warning. A payer whose IBAN the books record for another party is never taken for the invoice's party, also not by a person; such a row is posted by hand, or the Bank Account is corrected first and the row evaluated again.

`execute` itself refuses a preview that fails one of the checks that protect the books. Before posting, it checks the row again on the site; for a Payment Entry, again whether the row's IBAN is recorded for another party with the Bank Accounts the site holds then; and the tax lines with the account types and the settings the site holds then, not those of the preview: an account that has become a tax account since the preview, or a tax account the settings no longer name, is refused.

#### Remembering the payer's IBAN

When a person confirms the payment of an invoice despite `bank.counterparty_of_party` and the row names an IBAN that no Bank Account of any party carries, the confirmation offers **Remember this IBAN for** the party, ticked off by default. Ticked, the confirmation also creates a Bank Account of the party with that IBAN:

- It is created as the person who confirms, with that person's rights: a person who may not create Bank Accounts sees the option disabled with the reason; the role Accounts User gives the right.
- ERPNext requires a Bank Account to have an account name and a Bank. The account name is the title of the party and the last four characters of the IBAN, with a number when that name with the Bank is taken; ERPNext names the Bank Account from it and the Bank. The Bank is the person's choice from the Banks of the site, because a Bank Transaction names no BIC or bank of the counterparty that would find one: the confirmation asks for it, and a site without any Bank shows the option disabled with the reason, as only a user who may create Banks, such as a System Manager, sets one up. Nothing else is filled in: the party type and the party come from the voucher, `is_company_account` is off.
- It is created in the same transaction as the booking: when the booking fails, it is taken back with it.
- The decision records it as what the confirmation created, beside the checks the person confirmed despite.

From the next row on, the IBAN is one of the party's, so `bank.counterparty_of_party` passes and the payment can be posted without a person, within the other checks. The option is a remedy the check declares (`Check.remedy` in the registry: an `offer` for the dialog and an `apply` the confirmation calls as the person, both in `site.py`).

### Tax accounts

No voucher of the pack posts value added tax: a voucher without an invoice must not feed input tax, output tax or anything else of a VAT return. ERPNext marks such accounts with the account type Tax, but also other tax accounts, among them tax liabilities. Paying a posted liability is no posting of value added tax, so the rule is narrower than the account type:

- A **liability account** of the settings (`liabilities`) may be an account of type Tax when its root type is Liability. The settings name it explicitly, per role.
- The voucher of `bank.liability_payment` may debit such an account, and only an account the settings name in this way; `bank.no_tax_line` passes with `tax_liability_debited` and the accounts. The preview lists the liability accounts of the settings with root type Liability as `liability_accounts`.
- The voucher of `bank.tax_payment` may debit, and for a refund credit, an account of type Tax only when its rule names it as the account of a tax and its root type is Liability; `bank.no_tax_line` passes with `tax_accounts_of_rule` and the accounts. The preview lists the accounts of the rule with root type Liability as `tax_accounts`. A tax account of another root type stays refused, even when the rule names it: the input tax accounts (Asset) and the corporation and trade tax expense accounts SKR04 7600 and 7610 (Expense), whose payment a company with SKR04 posts by hand or to an account of another type.
- Everything else stays refused: a tax account as the transit, fee or interest account, a tax account of another root type as a liability account, a tax line on the credit side other than the refund of a tax payment, any tax line in the voucher of a transfer leg, a fee, interest or the payment of an invoice, and a bank ledger account of type Tax.

The settings, the check, the second check of `execute` before posting, with the root types the accounts have then, and the one after it apply the same rule. The shadow comparison reads the general ledger by account, side and amount, not account types: a person who pays the liability as the preview proposes agrees, a person who posts it to another account disagrees.

What ERPNext's German charts of accounts (version 16) type as Tax:

| Chart | Accounts of type Tax | Root type |
|---|---|---|
| SKR03 mit Kontonummern | 1571, 1576, 1577 Abziehbare Vorsteuer | Asset |
| SKR03 mit Kontonummern | 1771, 1776 Umsatzsteuer, 1787 Umsatzsteuer nach § 13b UStG, 1780 Umsatzsteuer-Vorauszahlung | Liability |
| SKR04 mit Kontonummern | 1401, 1404, 1406 Abziehbare Vorsteuer, 1950 Aktive latente Steuern | Asset |
| SKR04 mit Kontonummern | 3800, 3801, 3804, 3806 Umsatzsteuer, 3820 Umsatzsteuer-Vorauszahlungen | Liability |
| SKR04 mit Kontonummern | 7600 Körperschaftsteuer, 7610 Gewerbesteuer | Expense |

The wage tax liability has no type there: SKR04 3730 Verb. aus Lohn- und Kirchensteuer has none, and SKR03 has no wage tax account, so a company adds one, such as 1741 Verbindlichkeiten aus Lohn- und Kirchensteuer, and may type it Tax like the other tax liabilities. Earlier years' value added tax (SKR03 1790, 1791), the special prepayment 1/11 (SKR03 1781, SKR04 3830) and the tax provisions (SKR04 3020, 3030, 3035) have no type either. So:

- **Wage and church tax** can be paid against its posted liability whether the company types the account Tax or not.
- **The VAT prepayment account** (SKR03 1780, SKR04 3820) is of type Tax with root type Liability, so the account type alone no longer keeps it out of the settings, and its payment is a liability payment in form: the debit goes to the prepayment account. The rule of the tax office pays it by the text of the debit, see [Tax office and municipality](#tax-office-and-municipality). The input tax accounts (root type Asset) and the trade and corporation tax expense accounts (root type Expense) stay refused.

**The VAT return.** A payment to the tax office must not change what a VAT return reads from the general ledger. Choose for the parameters of value added tax the accounts a VAT return reads as payments made or as the settlement with the tax office, never an account of output tax or input tax: in SKR03 1780 Umsatzsteuer-Vorauszahlung, 1781 Umsatzsteuer-Vorauszahlung 1/11, 1790 Umsatzsteuer Vorjahr and 1791 Umsatzsteuer frühere Jahre; in SKR04 3820 and 3830 for the prepayments and the accounts of the prior and earlier years' value added tax. The prepayments 1780 and 1781 (SKR04 3820, 3830) carry no Kennzahl of the advance return and count in the annual return as prepayments made; the accounts of the prior and earlier years carry none either.

For SKR03 with the wage tax account added, the liability accounts of the payroll read, for example: `{"accounts": [{"role": "wage_tax", "account": "1741 - Verbindlichkeiten aus Lohn- und Kirchensteuer - <Abbr>", "period": "month"}, {"role": "net_wages", "account": "1740 - Verbindlichkeiten aus Lohn und Gehalt - <Abbr>"}], "payees": [{"roles": ["wage_tax"], "ibans": ["<IBAN of the tax office>"]}]}`.

`execute` and `undo` run as the session user and never switch users. They refuse a user without the role Automatisierungsbote, the role of the engine's acting user; the vouchers and the reconciliation then need the role Accounts User, whose permissions ERPNext checks.

### The rule of the tax office

The action `bank.tax_payment` takes the account of each tax as a link parameter: an Account of the rule's company that is no group, no bank or cash account and has a root type the table allows. The form of the rule offers only such accounts, and saving, releasing and executing check them again ([Link parameters](rules.md#link-parameters)).

| Parameters | Root type |
|---|---|
| `wage_tax_account`, `vat_prepayment_account`, `vat_special_prepayment_account`, `vat_prior_year_account`, `vat_earlier_years_account` | Liability |
| `corporate_tax_account`, `solidarity_surcharge_account`, `income_tax_earlier_years_account`, `trade_tax_account` | Liability or Expense |
| `late_payment_charge_account` | Expense |

**Suggested accounts.** **Edit Parameters** of a draft of this rule pre-selects an account for each empty account parameter and names others, each marked as a suggestion with why (`packs/accounting/tax_accounts.py`): first the accounts a person posted earlier rows of the tax office or the municipality to, read from the Journal Entries reconciled with the latest 100 rows from the IBANs of the payee of `wage_tax` and those the condition names with equals or is one of, where each part of a text the rule reads completely is matched to the one account that carries its amount, the most bookings first; then, for the wage tax, the account of `wage_tax` in the settings; then the accounts of the chart with the number SKR03 or SKR04 gives the tax (1741/3730 wage tax, 1780/3820 VAT prepayment, 1781/3830 special prepayment, 1790/3841 prior year, 1791/3845 earlier years, 2200/7600 corporation tax, 2208/7608 solidarity surcharge, 2203 and 2209/7603 and 7609 earlier years' income taxes, 4320/7610 trade tax, 2103 and 2104/7303 and 7304 late payment charges), and those whose name names it. Only accounts of the company that the parameter allows are suggested, at most five each, and no account of type Tax of another root type than Liability, which `bank.no_tax_line` would refuse. A parameter that holds an account keeps it; the suggestions are listed below it. Nothing is chosen until the manager applies the dialog and saves the rule, and the rule is checked as always when it is saved and released. The starter rule itself names no account, so its content stays that of the starter version. A manager who may read no Account gets no suggestions from the chart, and none from history without the right to read Bank Transactions and the Journal Entries.

A parameter left empty makes every row with a part of its tax not certain, with the parameter named. The remark of the voucher ends with the parts, each tax with its period and amount, such as `…: Wage tax 2026-10 412.50, VAT 2026-09 1190.00`. The build reads the account and root types of the accounts the rule names, and the open liabilities of the settings as for `bank.liability_payment`. In SKR03, the accounts are for example 1741 for the wage tax (added by the company), 1780, 1781, 1790 and 1791 for value added tax, 2200 and 2208 for the prepayments of corporation tax and its surcharge, a provision or an expense account of earlier years' income taxes, and 4320 for the trade tax.

### Undo

`undo` cancels the voucher explicitly; it does not rely on unreconciling the row, which cancels nothing when certain other apps are installed. ERPNext then removes the voucher from the Bank Transaction, and `undo` refuses the result unless the row is Unreconciled again with its full amount unallocated. An undo needs a reason. It returns the voucher, the row's status and unallocated amount, the voucher's posting date and the date of its reversal in the ledger: with ERPNext's immutable ledger (`enable_immutable_ledger` in Accounts Settings) the reversal is dated on the day of the cancellation, so an undo in a later month lands in that month; without it, on the voucher's own date. The other readers of the pack take a cancelled voucher as such: the open liabilities net it out (see [What the pack reads](#what-the-pack-reads)), the shadow comparison reads only submitted vouchers, and Open Money in Transit shows a leg as posted until the day its reversal is posted, as the balance of the transit account in the general ledger does.

### Shadow comparison

The comparer `bank.reconciliation` tells the engine, for a shadow decision about a row, what a person did with the row since, so that the [hit-rate gate](rules.md#hit-rate-gate) can count it. It reads the row and the submitted vouchers reconciled with it (`site.compare`) and writes nothing; the comparison itself is pure (`comparison.py`):

- **pending** while no voucher is reconciled with the row (`row_not_reconciled`), or while part of it is still unallocated (`row_partly_reconciled`). A row whose voucher was cancelled has no voucher again, because ERPNext takes a cancelled voucher off the row, so the comparer says pending again; a comparison the engine has stored stays as it is.
- **agreed** (`voucher_agrees`) when the row is fully reconciled by exactly one voucher that is the voucher of the preview in substance.
- **disagreed** with the first difference found and the voucher compared with: several vouchers (`several_vouchers`, compared with the first by name), another kind of voucher (`other_voucher_kind`), other accounts (`other_accounts`), other amounts, sides or lines (`other_amounts`), another party (`other_party`), another cost center (`other_cost_center`), another invoice or several (`other_invoice`), another allocation (`other_allocation`), another posting date (`other_date`), a preview that proposed no voucher (`no_voucher_proposed`) or whose voucher cannot be read (`field_invalid`), and a cancelled row (`row_cancelled`, compared with the row).

In substance means what reaches the general ledger and the open items:

| Voucher | Counts | Does not count |
|---|---|---|
| Journal Entry | being a Journal Entry; its lines by account, side and amount, each line on its own; the party of a line where the preview names one; the cost center of a line where the preview names one; the posting date | the voucher type (Bank Entry or Journal Entry), the remark, the reference and its date, a line of zero, a party or cost center the preview does not name |
| Payment Entry | being a Payment Entry of the same payment type; the bank's ledger account and no deduction; the paid amount; the party; the invoices with an allocation, the same as the preview's (exactly one for `bank.invoice_payment`, any number for `bank.party_payment`, none for a payment on account); each allocated amount; the posting date | the remarks, the reference and its date, a reference that allocates nothing, a deduction of zero |

For a payment to the tax office, the lines count by the sum of each account and side, so that two months of value added tax on one account agree whether a person posts them as one line or as two. The previews of the pack name no cost center, so a cost center never counts today. A person who splits a fee into two lines, posts it on the next day or pays two invoices with one payment disagrees, and so does a Payment Entry for a row whose preview is a Journal Entry.

### Prerequisites

- Bank Posting Settings for the company, with a transit account that is no Bank or Cash account, because ERPNext counts every line on a Bank-type account in the clearance of a voucher.
- The Bank Accounts of the company with their ledger accounts in the currency of their rows.
- The structured fields of the transport are optional: without them, the facts that come from them are unknown, and the bank reference of a payment service record comes from its description.

### Operation notes

- Do not configure automatic bank rules of other tools on the accounts the pack posts for: they book the same rows, and a rule that books when a row is submitted can make the delivery of the row fail.
- ERPNext's own Bank Transaction Rules flag every unreconciled row of every company of a site once they run; create none on a site where the pack is to post.

## Starter rules

The starter rules (`starter.py`) are one rule for each case the pack posts, as data. A manager loads them into a company with the button **Load Starter Rules** in its Bank Posting Settings, or with `automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings.load_starter_rules(company)` (POST, manager only). Each rule arrives as a draft in the mode Shadow, with its title and the template of its remark in the language of the manager; nothing is released. The key of a rule is `bank.<case>.<company>`, with the abbreviation of the company as a plain name, such as `bank.fee.ext`. A key that exists already, in any version, is left as it is, so loading again changes nothing.

**What loading answers.** The answer names each starter rule the settings allow, with its title and key:

- **Loaded**: its key had no version, and it arrived as a draft.
- **Unchanged**: a version of its key, in any state, has the content of the starter rule as the app ships it now. The content is compared, not the name: the hash of the rule as it would be loaded now (its trigger, conditions with the values the settings give now, action, parameters and checks, in their canonical form, so that the order of the parameters does not matter), with its remark in English or in the language of the manager asking, of the site or of anyone who made a version of the key, against the hash of each version. A version that was retired or discarded counts as well: the content was there, and a person decided what became of it.
- **A newer starter version is available**: every version of its key has another content. That is the case when a newer version of the app changed the starter rule, but also when a manager changed the rule, or the settings it takes values from changed, so it is an offer and never more. The answer names the highest version of the key and offers **Create the New Version as a Draft**, which makes the starter rule as the app ships it now the next version of the key, a draft in the mode Shadow with its title and remark in the language of the manager (`create_starter_version(company, key)` of the same module, POST, manager only, with the right to create rules of the company). It changes, releases and retires nothing: the versions there stay as they are until the manager releases the draft, which, as every new version, retires the version before it and starts the hit-rate gate from zero. While a draft of the key is open, no second one is made; the answer names the draft, which the manager changes, or discards and loads again.
- **Left as it is**, when another company has a rule of the key.

The rules the settings do not allow follow with the settings each needs, as before.

A starter rule names no account in its conditions. Its action takes every account from the Bank Posting Settings by its role when it builds the voucher, except the posting to a fixed account, whose account is a link parameter of the rule, filled from the settings or from the manager's choice when the rule is loaded and shown and checked like every link, and the rule of the tax office, whose accounts are parameters the manager chooses before the release; where a condition needs a value of the company, such as the event codes of the payment service, the IBANs of the payees or the pattern of the invoice numbers, the value is taken from the settings when the rule is loaded. A rule whose settings are missing is not loaded; the answer names the rule and the setting it needs. The conditions read only facts that a typical row of the case has, because a rule that reads an unknown fact is at most a proposal, and they keep the cases apart: a typical row matches exactly one rule, and a row that matches two goes to a person (`several_rules_match`).

| Key | Conditions | Action and parameters | Settings needed |
|---|---|---|---|
| `bank.transfer.<company>` | `counterparty_is_own_account` equals yes | `bank.transfer_leg` | Transit Account |
| `bank.service_transfer.<company>` | `service_event_code` is one of the Event Codes of Transfers | `bank.transfer_leg`: the record of the payment service | Transit Account, Bank Account of the Payment Service, Event Codes of Transfers |
| `bank.service_transfer_bank.<company>` | `counterparty_iban` is one of the IBANs of the Payment Service | `bank.transfer_leg`: the bank row, posted once its record is found, also when the record comes after it | Transit Account, Bank Account of the Payment Service, IBANs of the Payment Service |
| `bank.supplier_payment.<company>` | group 1: `direction` equals withdrawal, `counterparty_party_type` equals Supplier, `counterparty_party` is set, `counterparty_known_as` is not one of own_account, payment_service, liability_payee; group 2: the same with deposit, for a refund | `bank.party_payment` with `max_days_invoice_after_payment` 31 | none |
| `bank.customer_payment.<company>` | `direction` equals deposit, `counterparty_party_type` equals Customer, `counterparty_party` is set, `counterparty_known_as` is not one of own_account, payment_service, liability_payee | `bank.party_payment` with `max_days_invoice_after_payment` 31 and the phrases of the current month; this covers the company's own direct debits from its customers | none |
| `bank.shared_supplier_payment.<company>` | `direction` equals withdrawal, `counterparty_party_count` greater than 1, `counterparty_party_type` equals Supplier, `counterparty_known_as` is not one of own_account, payment_service, liability_payee | `bank.party_payment` with `max_days_payment_after_invoice` 31; always a proposal | none |
| `bank.sales_invoice.<company>` | `direction` equals deposit; `counterparty_party` is not set; `description` matches the Pattern of Sales Invoice Numbers | `bank.invoice_payment` | Pattern of Sales Invoice Numbers |
| `bank.purchase_invoice.<company>` | `direction` equals withdrawal; `counterparty_party` is not set; `description` matches the Pattern of Purchase Invoice Numbers | `bank.invoice_payment` | Pattern of Purchase Invoice Numbers |
| `bank.fee.<company>` | `direction` equals withdrawal; `direct_debit_return` equals no; `description` matches `kontoführung\|entgelt\|gebühr\|account fee\|abschluss[^a-zäöüß]\|abschluss$\|abschlussposten` | `bank.fee` with the phrases Kontoführung, Kontoführungsentgelt, Kontoführungsentgelte, Kontoführungsgebühr, Kontoführungsgebühren, Entgelt, Entgelte, Postenentgelt, Postenentgelte, Gebühr, Gebühren, Abschluss, Rechnungsabschluss, Abschlussposten, Kontoabschluss and Account fee; the phrases of interest of the interest rule and Sollzinsen, Überziehungszinsen and Zins as the phrases of the other kind; at most 100, a row without a counterparty accepted | Fee Expense Account |
| `bank.interest.<company>` | `direction` equals deposit; `description` matches `zins\|interest` | `bank.interest` with the phrases Zinsen, Habenzinsen, Zinsgutschrift and Interest, at most 1000, a row without a counterparty accepted; always a proposal | Interest Income Account |
| `bank.wage_tax.<company>` | `direction` equals withdrawal; `counterparty_iban` is one of the IBANs of the payees of `wage_tax` | `bank.liability_payment`; not loaded where the rule of the tax office is, see below | Liability Accounts and Payees: the account of `wage_tax` and a payee with an IBAN |
| `bank.social_security.<company>` | the same with `social_security`; or, as a second group, `direction` equals withdrawal and `creditor_id` is one of the creditor ids of its payees, where they have any | `bank.liability_payment` with `propose_nearest` and `creditor_id_from_description` | Liability Accounts and Payees: the account of `social_security` and a payee with an IBAN |
| `bank.net_wages.<company>` | the same with `net_wages`, and `description` matches `gehalt\|lohn` | `bank.liability_payment` with `propose_nearest`: the employee is the party of the payee | Liability Accounts and Payees: the account of `net_wages` and a payee with an IBAN and the employee as party |
| `bank.service_fees.<company>` | `service_fee_row` equals yes; or `service_event_code` equals `T0801` and `direction` equals deposit | `bank.account_posting` to the Fee Expense Account, both directions, at most 100 | Fee Expense Account, Bank Account of the Payment Service |
| `bank.third_party_money.<company>`, **optional** | `service_event_code` equals `T0006` and `direction` equals deposit; or `service_event_code` equals `T1107` and `direction` equals withdrawal | `bank.account_posting` to the account the manager chooses, both directions, at most 1000 | Bank Account of the Payment Service; loaded only when chosen |
| `bank.direct_debit_return.<company>` | `direction` equals withdrawal and `transaction_type` matches `retoure\|rücklast\|ruecklast\|rückbelast\|rueckbelast\|returned direct debit`; or `direction` equals withdrawal and `description` matches the same | `bank.direct_debit_return` without a clearing account; always a proposal | none |
| `bank.tax_office.<company>` | `counterparty_iban` is one of the IBANs of the payees of `wage_tax`, in both directions | `bank.tax_payment` without accounts: the manager chooses them before the release | Liability Accounts and Payees: the account of `wage_tax` and a payee with an IBAN |
| `bank.history.<company>` | `direction` is set and one of `counterparty_iban`, `counterparty_account_number` and `counterparty_name` is set, one group each | `bank.history_proposal` with `min_history` 2, `window` 5 and `max_age_days` 400; a fallback, only ever proposed, see [Proposals from history](#proposals-from-history) | none |
| `bank.choice_confirms.<company>`, `bank.choice_number.<company>`, `bank.choice_internal.<company>`, `bank.choice_open.<company>` | tests only facts of the answer of the model step; see [Classes of a choice](#classes-of-a-choice) | `bank.candidate_choice` with the model step `bank.candidate_choice` v1 answered as `candidate`; the first is a cross-check, the last has `proposal_only` | none; released only for a company that allows model steps |

Every rule has the parameter `remark`, a template of the remark of its voucher such as `Bank fee, Bank Transaction {bank_transaction}, Automatisierungsbote`. A rule adds no check of its own: the checks of its action apply, the thirteen of [Checks on a site](#checks-on-a-site), for an invoice also `bank.counterparty_of_party` and `bank.counterparty_not_other_party`, and for a posting to a fixed account also `bank.account_allowed` and `bank.amount_bound`. The phrases, the bounds and the patterns are parameters and conditions of a draft: a manager reviews them before the release and changes them where the bank of the company writes otherwise.

From a draft to automatic posting:

1. **Review** each draft: its conditions, its parameters, the bounds and the remark; change a draft as needed, or discard it.
2. **Release** it (submit). It stays in the mode Shadow: each row it matches gets a decision that posts nothing.
3. **Work as before.** The bookkeeper reconciles the rows by hand; the sweep compares every shadow decision with what was posted (see [Shadow comparison](#shadow-comparison)).
4. **Hit-Rate Gate** on the rule shows whether its shadow decisions pass: at least 15, over at least one calendar month, all agreeing.
5. **Change Mode** to Automatic, with a reason, once the gate passes; and in the Automation Company Settings, Allow Automatic Execution. Until then, the mode Proposal puts each decision into the queue for a person to confirm.

**The closing of the account.** German banks book their periodic fees as the closing of the account, often with nothing but the word Abschluss, Rechnungsabschluss, Abschlussposten or Kontoabschluss, without a counterparty and without a bank transaction code. The fee rule takes such a row as a fee; the word must end there, so a final payment (Abschlusszahlung) is none. A closing can also hold the debit interest of an overdraft, which belongs on an interest expense account and not on the fee expense account. A row that names interest is left to a person (`fee_and_interest`, by the phrases of the other kind), but a closing that only says Abschluss does not show what it holds. **Before releasing the fee rule**, the manager therefore checks the bank's statements of the closing for each account of the company: when a closing has held debit interest, remove the closing words from the phrases and the pattern of the draft, or keep the rule in the mode Proposal. In shadow, a closing that a person posts with an interest line disagrees with the rule, and the hit-rate gate, which needs every decision to agree, does not pass.

The fee rule takes no row that reads as a returned direct debit (`direct_debit_return`), whose fee the return rule proposes with the returned amount, so that such a row is no longer matched by both rules. Beyond that it reads neither the transaction type nor the bank transaction code: banks fill the stock field `transaction_type` with words of their own, and rows delivered before the transport filled its fields have no code, so a condition on either would be unknown on many rows. A bank that writes its closing only into the transaction type is served by a second group of conditions in a new version, such as `direction` equals withdrawal and `transaction_type` matches `abschluss`; on rows without a transaction type that group is unknown and not supported, so it makes no candidates.

**The tax office and the wage tax.** The tax office collects the wage tax and the value added tax in one debit, so the rule of the wage tax, which pays exactly one posted liability, would find no liability of that amount, and both rules would match the same rows and leave each of them to a person. Where the settings allow the rule of the tax office, the rule of the wage tax is therefore not loaded; the answer says so. A key of the wage tax that exists already stays as it is and keeps working: the answer says to retire it before releasing the rule of the tax office. The rule of the tax office pays the wage tax as before, against the liability the payroll journal posts, when its wage tax account is the account of `wage_tax` in the settings.

**Before releasing the rule of the tax office**, the manager chooses its accounts with **Edit Parameters**, which suggests them (see [The rule of the tax office](#the-rule-of-the-tax-office)), and adds to its condition the IBANs from which the tax office refunds and the IBAN of the municipality, where they differ from the IBAN of the wage tax; the tax office's are best added to the payee of the wage tax with **Suggest IBANs of the Tax Office** before the rule is loaded ([Suggesting the other IBANs of the tax office](#suggesting-the-other-ibans-of-the-tax-office)); where one of them is recorded as a party with a Bank Account, see [What the company knows the counterparty as](#the-party-of-the-counterparty). A row whose text the rule does not read stays with a person and names why; the rule posts nothing it does not read completely.

**A site that loaded the starter rules before.** Loading again leaves every key that exists as it is, so a rule loaded before keeps its conditions and parameters, and so does a key whose draft was discarded, because a retired version keeps its key. Where the starter rule has changed since, such as the fee rule with the phrases, the phrases of the other kind and the pattern of the table above, loading again names it with a newer starter version. For a released rule, **Create the New Version as a Draft** makes the next version with the new content; review it and release it, and as every new version it starts the hit-rate gate from zero. A draft of the rule is changed in place instead, or discarded and the starter rules loaded again. Everything else applies without a change of the rules: the facts known to be empty, the rules that are no candidates, the reason of a cap that is not set, and the checks of confirmation in shadow.

**Wages and social security.** The payroll journal posts the liabilities: net wages per employee as party, wage tax and social security contributions. It must be posted **dated on or before the day of the payment**, because a payment pays only what is open on its date. Posted later, the decision names `no_liability_near_amount` and waits; the sweep looks at it again for 60 days ([Second look at open decisions](engine.md#second-look-at-open-decisions)) and decides it once the journal is there, and after that Evaluate Again does. The rule of net wages needs the word Gehalt or Lohn in the text: a payment to the same person without it, such as a reimbursement of expenses, matches no rule and stays for a person. A row without a text is at most a candidate. When the payout of an employee differs from the posted liability, or the contributions from the posted contributions, the rule proposes the payment against the nearest open liability with the difference; a person confirms it or posts otherwise, and it is never posted automatically. Two open months of the same amount stay with a person unless the text names the period, such as `11/2026`, `2026-11` or `Q4/2026`; a month by its name is not read. A fund that collects from changing accounts is known by its creditor id, which older rows carry only in their description: enter it with the payee. The IBAN of a managing director stays on the stop list (reason Managing Director): the salary is then proposed with its voucher, never posted automatically. A bank that writes the salary otherwise, such as Löhne, is served by changing the pattern of the draft.

**Net wages and social security on a site that loaded them before.** The starter rules of net wages and social security of this version differ from those loaded before: net wages need the word of a salary, both propose the nearest liability, and social security also knows its fund by the creditor id. A rule loaded before keeps its conditions and parameters and decides as before. Loading the starter rules again names both with a newer starter version; for a released rule, **Create the New Version as a Draft** makes the next version in the new form, which is reviewed and released, and as every new version it starts the hit-rate gate from zero.

**Payments to the parties of the master data.** The rules for suppliers and customers need no setting: they read who the counterparty is from the Bank Accounts of the parties, so the master data decide, not one rule per counterparty, and a changed IBAN is a change of the master data, not a new version of a rule. The rules of the payment of an invoice take only rows whose account belongs to no party (`counterparty_party` is not set), so that no row matches both. They still need the pattern of the invoice numbers: without it they would match every row of an account outside the master data, among them the tax office, the social security and own transfers, and push those rows to a person as `several_rules_match`; a row whose IBAN is unknown leaves `counterparty_party` unknown, so for it they are a candidate only. The payments to the parties find invoices by their whole number without any pattern. A rule released before keeps its content and its hash: Load Starter Rules leaves it as it is, and its decisions stay the same.

**The fees of the payment service.** A fee row of the payment service carries an event code that ends in `-fee` in its transaction type, whatever its text says; the fact `service_fee_row` reads it, so the rule does not depend on the words of the text as the fee rule of the bank does. The cashback of the service (`T0801`) comes in and is posted to the fee expense account too, as a fee returned; a company that posts it elsewhere removes the second group of conditions, or changes the account in the draft. The account of the rule is the Fee Expense Account of the settings when the rule is loaded; a later change of the settings does not change it.

**Money of others passed through the payment service** is the one optional rule. It posts every payment received with `T0006` and every refund with `T1107` on the payment service's Bank Account to one account, a clearing account of money held for others: that is right only for a company that passes such money through its payment service account and is not paid by its own customers through the service. A real customer's payment with one of these codes would land on that account and never reach the customer's invoice. So the dialog of **Load Starter Rules** offers it unchosen, with this warning; it is loaded only when the manager ticks it and chooses the account, which must fit the parameter (`load_starter_rules(company, optional)`, with `optional` a JSON object such as `{"third_party_money": {"account": "<Account>"}}`; an unknown rule, a missing account or one that does not fit is refused and nothing is loaded). It also serves to evaluate the history of a company that ended such a business.

**Returned direct debits.** A return is recognised by its transaction type or its text and only ever proposed ([Returned direct debits](#returned-direct-debits)): whether the customer's invoice is open again, or the collection sits on a clearing account, cannot be read from the row, and the row carries the collection and the bank's return fee together. The rule exists so that no other rule takes the row on its own: the fee rule leaves a row that reads as a return alone, a return from a customer with a Bank Account may match a rule on the customer, and a row that two rules match goes to a person (`several_rules_match`). Loaded without a clearing account, it proposes no voucher and says what to do; with a clearing account chosen in the draft, such as an account of items passed through, it proposes the split when the text names both amounts (`OAMT` and `COAM`, or `ORG.BETR.` and `ENTG`). The person books the returned amount against the customer when the receipt was posted against the invoice, or onto the clearing account when the collection was, and the fee as a bank fee.

Interest is never posted automatically, whatever its mode. The VAT prepayment is paid by the rule of the tax office by the text of the debit, not against a posted liability. Not among the starter rules are the withholding tax on interest, which the action does not split off; and invoice numbers that appear only in the reference of a row, because a condition on the reference would be unknown on most rows.

## Reason codes

| Code | Meaning |
|---|---|
| `field_unknown` | A field the decision needs is unknown; `field` names it. |
| `field_invalid` | A field is there but cannot be read, such as an IBAN with wrong check digits or a float amount. |
| `setting_invalid` | A setting cannot be used; `setting` names it. |
| `amount_known` | The amount of a row was read. |
| `amount_conflict` | `amount` and `deposit`/`withdrawal` disagree. |
| `amount_zero` | The amount is zero. |
| `own_account_unknown` | The row's account is no own account of its company. |
| `currency_mismatch` | Two currencies that must be the same differ. |
| `direction_does_not_fit` | Deposit or withdrawal does not fit the case. |
| `counterparty_not_own_account` | The counterparty IBAN is no own account of the company. |
| `counterparty_is_same_account` | The counterparty IBAN is the row's own account. |
| `several_own_accounts_with_iban` | Several own accounts carry the counterparty IBAN. |
| `counterparty_is_own_account` | The counterparty IBAN is another own account. |
| `not_a_service_transfer` | No transfer of a payment service's balance. |
| `service_transfer_event` | The record's event code marks a transfer of the service's balance. |
| `transfer_paired` | Exactly one other leg was found. |
| `transfer_leg_alone` | The row is a leg; no other leg was found. |
| `counterpart_missing` | A bank row whose service record is not found yet. |
| `several_mirrors` | Several rows fit as the other leg. |
| `mirror_ambiguous` | The other leg has another fitting leg. |
| `mirror_date_unknown` | A row could be the other leg, but its dates are unknown. |
| `transfer_leg_posting` | The posting of a leg through the transit account. |
| `transit_balance` | The open balance of the transit account per currency. |
| `invoice_number_found` | The invoice numbers named in the row. |
| `no_invoice_named` | The row names and fits no open invoice. |
| `invoice_number_not_found` | No number named, but invoices fit by amount and party. |
| `named_invoice_not_open` | The number named is no open invoice of the company. |
| `several_invoices_named` | More than one invoice is named. |
| `amount_equals_outstanding` | The amount equals the outstanding amount exactly. |
| `partial_payment` | The amount is less than outstanding. |
| `overpayment` | The amount is more than outstanding. |
| `counterparty_iban_of_party` | The counterparty IBAN is an IBAN of the party. |
| `counterparty_iban_not_of_party` | The counterparty IBAN is not an IBAN of the party. |
| `counterparty_iban_not_checked` | The IBAN could not be checked, because it or the party's IBANs are unknown. |
| `counterparty_iban_of_other_party` | The counterparty IBAN is recorded on a Bank Account of another party; `party_type` and `party` name it. |
| `counterparty_iban_of_no_other_party` | The counterparty IBAN is recorded for no other party. |
| `party_from_master_data` | The counterparty's account belongs to one party in the master data; `party`, `party_type`. |
| `no_party_of_counterparty` | No Customer or Supplier of the master data carries the counterparty's account. |
| `party_type_not_paid` | The account belongs to an Employee or to parties of different types. |
| `shared_identifier` | Several parties of one type share the counterparty's account; `count`. |
| `invoices_named` | The row names these open invoices of the party; `numbers`, `amount` outstanding. |
| `invoice_amount_unique` | No invoice is named, and exactly one open invoice of the party has the amount. |
| `several_invoices_fit` | Several open invoices of the party have the amount. |
| `invoice_of_named_period` | Of the invoices of the amount, the text names the month of exactly one. |
| `invoice_of_booking_month` | Of the invoices of the amount, exactly one is dated in the month of the row; only proposed. |
| `named_period_without_invoice` | The text names a period in which none of the invoices of the amount is dated; the month of the row is not taken instead. |
| `no_open_invoice` | No open invoice of the party fits the payment. |
| `payment_on_account` | The payment goes on account without an invoice; it waits unless the rule allows it. |
| `partial_payment_named` | One named invoice is paid in part. |
| `cash_discount_possible` | An invoice offers a cash discount on the date of the row that may have been taken. |
| `invoice_of_other_party` | The row names an invoice of another party. |
| `invoice_on_hold` | The invoice is held from payment. |
| `invoice_outside_window` | The invoice is dated outside the window of the payment. |
| `invoices_within_window` | Every invoice of the voucher lies within the window. |
| `party_active` | The party paid is enabled and not on hold. |
| `party_disabled` | The party paid is disabled. |
| `party_frozen` | The party paid is frozen. |
| `party_on_hold` | The payments to the supplier are on hold. |
| `party_of_master_data` | The parties of the preview are those the master data name for the account. |
| `party_not_of_master_data` | The master data name other parties for the account than the preview. |
| `bank_fee` | The row is a bank fee, by code or text. |
| `interest` | The row is interest, by code or text. |
| `not_fee_or_interest` | Neither code nor text marks a fee or interest. |
| `fee_and_interest` | The evidence marks both a fee and interest. |
| `counterparty_is_own_bank` | The counterparty is the account's own bank. |
| `counterparty_not_own_bank` | The counterparty is not the account's own bank. |
| `amount_above_bound` | The amount is above the bound of a fee, of interest or of a posting to a fixed account. |
| `proposal_only` | The posting may only be proposed. |
| `counterparty_not_a_payee` | The counterparty is no payee of a liability. |
| `liability_matched` | Exactly one liability, or one period's set, fits. |
| `no_liability_matches_amount` | No liability fits the amount. |
| `several_liabilities_match` | Several liabilities fit the amount. |
| `period_matches_reference` | The liability's period is quoted in the row. |
| `period_not_in_reference` | The row quotes no period. |
| `period_mismatch` | The row quotes a period that fits no liability of that amount. |
| `nearest_liability` | No liability fits the amount exactly; the payment is proposed against the nearest one, with the difference. |
| `nearest_liability_unclear` | No liability fits the amount, and no single one is the nearest. |
| `oldest_of_equal_liabilities` | Several identical liabilities of different periods fit and the text names no period; the oldest is paid first. |
| `no_liability_near_amount` | No open liability of the payee comes near the amount. |
| `fixed_account_posting` | The row is posted to the account of the rule; `account` and `direction` name it. |
| `direction_not_allowed` | The rule does not post rows of this `direction`. |
| `account_allowed` | The rule may post to the account. |
| `account_not_allowed` | The rule may not post to the account; `why` says why. |
| `amount_within_bound` | The amount is at most the largest amount of the rule. |
| `direct_debit_return` | The row is a returned direct debit; `original` and `fee` name its amounts when the text does. |
| `return_amounts_unknown` | The text of a return names no original and compensation amount. |
| `return_amounts_differ` | The amounts the text of a return names do not add up to the row's amount. |
| `return_account_not_set` | The rule of returns names no clearing account, so it proposes no voucher. |
| `tax_text_read` | The text of a tax office or a municipality was read; `parts` says into how many parts. |
| `tax_part` | One part of a tax payment: `tax`, `period`, `period_kind`, `amount` and `account`. |
| `tax_text_not_understood` | The text names no tax, or a tax (`tax`) without a period and an amount in a form the reader knows. |
| `tax_type_unknown` | The text names a tax or a charge the reader does not know; `word` names it. |
| `tax_amount_not_assigned` | The text names an amount that belongs to no part, or a signed one. |
| `tax_parts_do_not_add_up` | The parts add up to `total`, not to the row's `amount`. |
| `tax_period_not_allowed` | A part's period cannot be paid on the row's date, or the tax cannot have it. |
| `trade_tax_several_due_dates` | A demand of trade tax names several due dates. |
| `tax_liability_cleared` | The parts of a period clear the posted liabilities of that period exactly. |
| `tax_liability_not_open` | No posted liability of the part's period is open with its amount. |
| `older_tax_liability_open` | A posted liability of an older period of the same account is still open. |
| `tax_refund_of_posted_liability` | A refund to an account of posted liabilities is left to a person. |
| `history_unanimous` | The latest earlier rows of the counterparty were all booked the same way; `count` and `date` of the latest. |
| `history_booking` | One earlier booking a proposal from history rests on: `date`, `voucher` with `voucher_type`, and `row`. |
| `history_too_short` | Fewer earlier bookings than the rule needs; `count` and `needed`. |
| `history_not_unanimous` | The latest `count` earlier bookings were not all booked the same way. |
| `history_no_counterparty` | The row names no IBAN, account number or name to look up its history by. |
| `history_counterparty_of_own_rule` | The counterparty is one whose rows a rule of its own takes; `kind` as `counterparty_known_as` names it. |
| `history_shared_identifier` | `count` parties share the counterparty's account in the master data. |
| `history_other_party` | The master data name `party` for the counterparty's account, not the party of its history. |
| `no_party_paid` | The voucher pays no party. |
| `candidate_chosen` | The model chose a candidate of the list; `n`, `kind` (`invoice`, `party` or `account`) and the `invoice`, `party` or `account` it books. |
| `candidate_none` | The model chose none of the candidates. |
| `candidate_unknown` | The answer names no candidate of the list of this row, or there is none. |
| `candidate_not_bookable` | The candidate chosen, `n`, is the proposal of the rules, which books nothing of its own. |
| `candidate_invoice_not_open` | The invoice the model chose, `number`, is not among the open invoices of the site now. |
| `counterparty_stopped` | The counterparty IBAN is on the stop list. |
| `counterparty_not_stopped` | The counterparty IBAN is not on the stop list, or unknown. |
| `amount_within_cap` | The amount is at most the cap. |
| `amount_above_cap` | The amount is above the cap. |
| `amount_cap_not_set` | No maximum amount for automatic execution is set, so a person confirms. |
| `date_on_or_after_start` | The booking date is on or after the start date. |
| `date_before_start` | The booking date is before the start date. |
| `period_open` | The period is open. |
| `period_closed` | The period is closed. |
| `row_not_allocated` | Nothing of the row is allocated. |
| `row_already_allocated` | The row is already allocated. |
| `currency_of_account` | The row's currency is the currency of its account. |
| `transaction_submitted` | The Bank Transaction is submitted. |
| `transaction_not_submitted` | The Bank Transaction is not submitted. |
| `company_of_rule` | The row, its Bank Account and the settings belong to the company of the rule. |
| `company_mismatch` | The row, its Bank Account or the settings belong to another company than the rule. |
| `not_reconciled_elsewhere` | No voucher is linked to the row and none is reserved for it. |
| `reconciled_elsewhere` | A voucher is already linked to the row or reserved for it. |
| `automatic_allowed` | The voucher may be posted automatically. |
| `proposed_invoice_of_row_month` | Only proposed: several open invoices of the party have the amount (all named), and the rule took the one of the month of the row, because the text names no month. |
| `proposed_shared_account` | Only proposed: several parties share the counterparty's account. |
| `proposed_nearest_liability` | Only proposed: no open liability matches the amount, and the voucher pays the nearest one, with the difference. |
| `proposed_return` | Only proposed: a returned direct debit. |
| `proposed_interest` | Only proposed: interest. |
| `proposed_from_history` | Only proposed: a booking taken from the earlier rows of the counterparty. |
| `voucher_balances` | The voucher balances and has the row's amount. |
| `voucher_unbalanced` | The voucher does not balance, or its amount is not the row's. |
| `no_tax_line` | The voucher has no line on a tax account. |
| `tax_line` | The voucher has a line on a tax account that the rule of tax accounts does not allow. |
| `tax_liability_debited` | The voucher's only lines on tax accounts are debits of liability accounts of the settings; `accounts` names them. |
| `tax_accounts_of_rule` | The voucher of a tax payment posts to tax accounts only those its rule names with root type Liability; `accounts` names them. |
| `row_not_reconciled` | The shadow comparison: no voucher is reconciled with the row yet. |
| `row_partly_reconciled` | The shadow comparison: part of the row is still unallocated. |
| `row_cancelled` | The shadow comparison: the row was cancelled. |
| `voucher_agrees` | The shadow comparison: the row is reconciled by exactly the voucher of the preview in substance. |
| `no_voucher_proposed` | The shadow comparison: the preview proposed no voucher, but the row was reconciled. |
| `several_vouchers` | The shadow comparison: the row is reconciled by more than one voucher. |
| `other_voucher_kind` | The shadow comparison: the row is reconciled by another kind of voucher. |
| `other_accounts` | The shadow comparison: the voucher posts to other accounts. |
| `other_amounts` | The shadow comparison: the voucher posts other amounts, on other sides or in other lines. |
| `other_party` | The shadow comparison: the voucher names another party. |
| `other_cost_center` | The shadow comparison: the voucher names another cost center than the preview. |
| `other_invoice` | The shadow comparison: the payment is allocated to other invoices than the preview's, or to some where the preview pays on account. |
| `other_allocation` | The shadow comparison: the payment allocates another amount to an invoice. |
| `other_date` | The shadow comparison: the voucher is posted on another date. |

## Example: roles in SKR03

The pack names accounts only by their role and does not resolve them. For a company on the SKR03 chart of accounts, the roles would stand for accounts like these:

| Role | Example account |
|---|---|
| `bank` | 1200 Bank |
| `transit` | 1360 Geldtransit |
| `fee_expense` | 4970 Nebenkosten des Geldverkehrs |
| `interest_income` | 2650 Sonstige Zinsen und ähnliche Erträge |
| `liability` `wage_tax` | 1741 Verbindlichkeiten aus Lohn- und Kirchensteuer, which ERPNext's chart does not have; the company adds it |
| `liability` `social_security` | 1742 Verbindlichkeiten im Rahmen der sozialen Sicherheit |
| `liability` `vat_prepayment` | 1780 Umsatzsteuer-Vorauszahlung, of type Tax; the rule of the tax office names it as an account instead |
| `liability` `net_wages` | 1740 Verbindlichkeiten aus Lohn und Gehalt |
| `account` | the account a rule names, such as 1790 Umsatzsteuer Vorjahr in the rule of the tax office |

For PayPal as a payment service, a deposit from the bank carries the event code `T0300`, and a withdrawal to the bank `T0400` or `T0403`. The codes are settings, not part of the code, so a site lists the ones its records carry.
