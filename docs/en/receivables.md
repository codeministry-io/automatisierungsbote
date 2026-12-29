# Receivables pack

[Deutsch](../de/receivables.md)

The receivables pack (`automatisierungsbote/packs/receivables/`) sends payment reminders and dunning letters for overdue Sales Invoices. Rules decide when a reminder goes out; the checks of the pack keep a reminder from going out on its own where it could be wrong. The record of a reminder is ERPNext's own Dunning: the pack makes it with ERPNext's function `create_dunning`, ERPNext counts its level, and the Dunning Type of the rule sets the fee and the interest rate. The app books nothing itself: no fee, no interest, no voucher.

Everything the core offers applies: rule versions, the modes Shadow, Proposal and Automatic, the review queue with Confirm and Undo, the decision log, the reports and the rule sheet.

## What it does

- ERPNext keeps the due dates of an invoice in the rows of its payment schedule and counts the level of a reminder per row. So does the pack: each row of a payment schedule that is overdue and has an amount outstanding is a case of its own, from the day after its due date until it has been reminded. An invoice with several instalments is reminded for its first instalment as soon as that one is overdue, and each later instalment gets its own first reminder when it is overdue in turn. An opening invoice without a payment schedule is a case as a whole; it is the only invoice without one that ERPNext's `create_dunning` reminds, so no other invoice without a schedule is a case.
- Each unresolved reminder is a case of its own. The next level follows from the reminder before it, for the same rows, so that every row is reminded at most once per level, and an executed decision stays what the engine makes of any executed decision: nothing more is executed for that case.
- The action makes the Dunning for the rows of the case, submits it and sends it by e-mail to the contact of the invoice, with the Dunning in its default print format attached and, where the rule asks for it, a copy of the invoice.
- Once the rows are paid, no further level follows: the case is no longer open, and an unresolved Dunning whose invoice has nothing outstanding is no case. ERPNext leaves a Dunning unresolved while its charges are unpaid, even when the invoice is paid; the pack does not remind such charges.

## Switching it on

The pack does nothing for a company until **Remind of Overdue Invoices** is on in the company's Automation Company Settings (section Receivables). While it is off, no invoice and no reminder of the company is a case, and the sweep finds none; a proposal that is still open is refused when a person confirms it, and nothing is sent.

**Remind Invoices Due On or After** limits the pack to rows and invoices due on or after that day. Each time the pack is switched on, the day is set to that day, also when it is switched off and on again, so that switching it on does not remind every unpaid invoice however old, nor everything that fell due while it was off; a person may enter another day in the same save or later. Without a day nothing is a case, even with the switch on, as it may be after a write that skips the validation of the settings.

1. Make the Dunning Types of the company: one **without fee and interest** for the payment reminder, and one with the flat sum and the interest rate for the dunning letters. A Dunning Type with a fee needs an income account.
2. Make sure the outgoing e-mail account of the site works, or make an account for the reminders.
3. Give the acting user the permissions the pack needs (below).
4. Turn on Remind of Overdue Invoices, and check Remind Invoices Due On or After.
5. Press **Load Reminder Rules** in the Automation Company Settings. The four starter rules are loaded as drafts in the mode Shadow; nothing is released.
6. In each rule, choose the Dunning Type with Edit Parameters, then release the rule. Watch it in Shadow and move it to Proposal or Automatic as for any rule ([Operation](operation.md)).

### What the acting user needs

Besides the role Automatisierungsbote, the acting user of the company needs, through its roles: on Dunning read, write, create, submit, cancel (for Undo), e-mail and print; on Sales Invoice read, e-mail and print; on Customer read; and on Account read, which the settings ask of every acting user. Accounts User has all of these. A site test runs the first level with a user who has exactly these permissions and nothing of Accounts User.

## Cases that become due as time passes

A row does not become overdue by being saved, so a document event would never evaluate it at the right moment. The triggers of the pack therefore name, as a query, the documents that are due for a look on a day (`Trigger.due`, [Engine](engine.md#documents-that-become-due)):

- **`receivables.instalment_overdue`** (Payment Schedule): the overdue rows with an amount outstanding of the company's submitted invoices that are no return and still have an amount outstanding, without a reminder yet.
- **`receivables.invoice_overdue`** (Sales Invoice): the overdue opening invoices without a payment schedule and without a reminder.

A proposal waits in the review queue while its case is open: for a row, while its invoice and the row itself still have an amount outstanding as ERPNext computes it, applying the payments of the invoice to the oldest rows first. The outstanding amount stored on a row is not enough, because ERPNext lowers it only for a payment that names its payment term.
- **`receivables.reminder_unresolved`** (Dunning): the unresolved Dunnings of the company whose invoice still has an amount outstanding.

All three keep to Remind Invoices Due On or After. The sweep evaluates such a document for the first time when it has no decision yet, and every sweep takes a second look at its decision while it is open: a decision on which no rule matched yet, such as a row overdue for two days, is evaluated again until the days of a rule have passed, and then recorded in the next generation. A Dunning that is about more than one invoice is no case; the pack never makes one.

## Facts

| Fact | Meaning |
|---|---|
| `receivables.invoice`, `receivables.case_rows` | the invoice and the rows of its payment schedule the case is about |
| `receivables.customer`, `receivables.customer_name`, `receivables.customer_type`, `receivables.customer_disabled` | the customer, its name, whether it is a company, an individual or a partnership, and whether it is disabled |
| `receivables.invoice_state` | open, paid, a return, written off (a Write Off Entry names it) or cancelled |
| `receivables.due_date`, `receivables.days_overdue` | the earliest due date of the case rows still outstanding, and the days since it |
| `receivables.outstanding`, `receivables.currency` | what is outstanding on the case rows, as ERPNext applies the payments to the oldest rows first, in the currency of the receivable account |
| `receivables.reminder_level` | the level reached so far: for a row or an invoice the highest of its reminders (0 without one), for a reminder its own level |
| `receivables.last_reminder`, `receivables.days_since_reminder` | the latest reminder of the case rows, for a reminder the reminder itself, and the days since it was sent |
| `receivables.first_reminder_date`, `receivables.later_reminder` | the date of the first reminder of the case rows, and whether a later reminder of them exists |
| `receivables.recipient`, `receivables.language` | the contact e-mail address and the language of the invoice |
| `receivables.modes_of_payment` | the modes of payment of the case rows |
| `receivables.default_dunning_type`, `receivables.dunning_types` | the default Dunning Type of the company, and every Dunning Type of the company with its fee and rate |
| `receivables.flat_sum_claimed`, `receivables.flat_sum_paid`, `receivables.flat_sum_other_rows` | the flat sum claimed before for the case rows and what was paid of those charges, and the flat sum claimed before for other rows of the invoice |
| `receivables.bank_data_date`, `receivables.bank_data_age` | the date of the newest bank row of the company bank account whose newest row is the oldest, and its age in days |
| `receivables.possible_payments`, `receivables.possible_payment_names` | the credits nobody has assigned that could be this invoice's payment (see the checks) |

## The levels

The starter rules give three levels, the first in two rules:

| Rule | Case | Conditions | Charges |
|---|---|---|---|
| Receivables: payment reminder | a row of a payment schedule | open, level 0, more than 4.99 outstanding, more than 4 days overdue (from the fifth day after the due date) | none: its Dunning Type must have no fee and no interest |
| Receivables: payment reminder of an invoice without payment schedule | an invoice without a payment schedule | the same | none |
| Receivables: first dunning letter | a reminder of level 1 | open, more than 4.99 outstanding, more than 13 days since it was sent (from the fourteenth day) | the flat sum, and default interest from the day after the first reminder of each row |
| Receivables: second dunning letter | a reminder of level 2 | the same, level 2 | the flat sum stays claimed once, interest keeps running |

The days and the least amount are the values of the conditions, which the form of a rule edits like any condition; a rule with another least amount writes it there. The payment deadline each letter names is the parameter Payment deadline in days (14 in the starter rules); the next level should wait at least that long. The two rules of the first level send on their own only for a case overdue for at most 60 days (Automatic at most so many days overdue); an older case is a proposal. ERPNext's Dunning has no field for a deadline, so the pack writes it into the e-mail and counts the days of the next level from the date the reminder was sent.

## What is sent

The parameters of the action, edited in Edit Parameters:

| Parameter | Meaning |
|---|---|
| Dunning Type to use | sets the fee and the interest rate; empty: the default Dunning Type of the company. A first reminder whose type has a fee or an interest rate is refused (check `receivables.first_reminder_without_charges`, and again when it is sent). |
| Payment deadline in days | the letter asks the customer to pay within so many days after it is sent; 14 if empty |
| Interest from the due date | only where the due dates are agreed by contract; otherwise interest runs from the day after the first reminder |
| Sender of the e-mail | the e-mail account it is sent from; empty: the site's default outgoing account |
| Blind copy to | addresses that receive a blind copy |
| Attach a copy of the invoice | a PDF of the invoice in its default print format beside the Dunning |
| Subject of the e-mail, Text of the e-mail | empty: the texts of the level in the language of the invoice, German or English; placeholders `{customer}`, `{invoice}`, `{due_date}`, `{outstanding}`, `{total}`, `{deadline}`, `{level}`, `{company}`. A text with another placeholder or a brace that is not part of one is refused when the rule is saved. |
| Bank data at most so many days old | see the checks; 3 if empty |
| Modes of payment the company collects itself | see the checks |
| Customers never reminded automatically | see the checks |
| Credits up to this amount are ignored | see the checks; 4.99 if empty, as the least outstanding amount of the starter rules |
| Automatic at most so many days overdue | see the checks; empty: no limit |

The default text of the payment reminder asks in a friendly tone to pay the outstanding amount, naming the invoice number, the amount and the date by which to pay; the dunning letters name the total of the Dunning with its charges. The recipient is the contact e-mail address of the invoice.

The e-mail is put into the e-mail queue of the site with the Dunning as an attachment in its default print format, and the invoice where asked; both PDFs are made when the queue sends the e-mail. A Communication on the Dunning records what was sent.

In the mode Proposal, the review queue shows what would be sent to whom and what the customer will be asked for: the customer, the outstanding amount, the flat sum the Dunning is expected to claim, from when interest runs, the yearly rate, the interest per day rounded to the cent, the total without interest, the recipient, the blind copies, the sender, the Dunning Type, whether the invoice is attached, the payment deadline, and the subject and the text filled with what is known before sending: the deadline reads as the date of sending plus the days, and the total names the interest, which ERPNext works out on the day of sending. Confirming sends it.

## Charges

The Dunning Type sets the amounts and the rate; the pack decides only two things, both in `packs/receivables/charges.py`:

- **Interest from the day after the first reminder.** In each row of a Dunning, ERPNext names in `interest_from` the last day without interest: the days of interest are the date of the Dunning less that day. ERPNext takes the due date of the row, or the date of an earlier Dunning whose charges were paid. A reminder sent after the due date is what puts the customer in default where the due date was not agreed by contract, and the first day of default is the day after the reminder. So the pack sets `interest_from` of each row to the date of that row's own first reminder; a row whose first reminder is this Dunning carries no interest. With Interest from the due date the rule keeps ERPNext's day. Interest never starts before the day ERPNext computed, so interest up to a paid Dunning is not charged twice.
- **The flat sum once.** ERPNext takes the fee of the Dunning Type for every new Dunning. The pack lets the first Dunning with a fee claim the fee of its type; a later Dunning of the same rows only what is left unpaid of the flat sum claimed for them, at most the fee of its own type, and nothing once it has been paid; and a Dunning of other rows of an invoice that has had a flat sum claimed none. A payment of the charges of an earlier Dunning counts towards its flat sum first. So the first dunning letter claims the flat sum, the second claims the same flat sum again as still owed, never a second one, and the total of the second letter is the outstanding amount, one flat sum and the interest so far.

**How it compares with a check of what is lawful.** An independent check of the interest a dunning letter books, such as the one of the app Briefbote, takes the first day of default as the day after a reminder sent after the due date, or earlier where the law puts the debtor in default without a reminder, and counts the days of interest from that first day to the date of the letter, both counted. The pack's count is the same: ERPNext counts from the day after `interest_from`, which is the date of the first reminder, to the date of the Dunning, both counted, so for the same dates the days agree, and where the law puts the debtor in default earlier, the pack's start is the later one and claims less. The rate is the one of the Dunning Type, which the company sets; the flat sum is claimed at most once per invoice and only from the second level, and never automatically from an individual (check `receivables.no_charges_for_consumers`).

ERPNext works out the interest and the totals of a Dunning each time it is validated. The pack therefore names its two decisions in the flags of the Dunning in memory while it saves and submits it, and a hook on the validation of a Dunning (`hooks.doc_events`, `site.charge_from_reminder`) applies them after ERPNext and works out the totals again. The hook does nothing for any Dunning without that flag: a Dunning a person makes is ERPNext's alone. The app changes no field of ERPNext and adds none.

**Where ERPNext does not settle an earlier Dunning.** ERPNext treats an earlier Dunning as settled by a later one only when the later one is paid, names every row of the earlier one by its row of the payment schedule, and claims at least as much interest and fee. Two cases fall outside that, and the pack does not work around ERPNext there: when the charges of the earlier Dunning were partly paid, the later one claims only the rest of the flat sum and so less than the earlier one; and an invoice without a payment schedule has no rows of a schedule to compare. In both cases the earlier Dunning stays unresolved after the later one is paid, with what ERPNext counts as its unpaid charges, until a person resolves it.

## The checks

| Check | Reason codes | Class |
|---|---|---|
| `receivables.invoice_open`: the invoice is submitted, open and no return, with an amount outstanding on the case | `invoice_open`, `invoice_not_open` | refuses also a person |
| `receivables.latest_reminder`: no later reminder of the case rows exists | `latest_reminder`, `later_reminder_exists` | refuses also a person |
| `receivables.recipient_known`: the invoice names a contact e-mail address | `recipient_known`, `recipient_missing` | refuses also a person |
| `receivables.first_reminder_without_charges`: a first reminder uses a Dunning Type without fee and interest | `first_reminder_without_charges`, `first_reminder_with_charges` | refuses also a person |
| `receivables.bank_data_fresh`: every company bank account with bank rows has one no older than Bank data at most so many days old; the newest row of the stalest account counts, so a fresh secondary account never hides a stale main account, and an account without any row is left out | `bank_data_fresh`, `bank_data_stale` | bars automation |
| `receivables.no_unassigned_payment`: no unreconciled incoming bank row of the company whose party is the customer, whose amount is the outstanding amount of the case or whose text or reference names the invoice; and no payment, credit note (a return without an invoice it returns against, or one that updates its own outstanding amount) or journal entry of the customer whose credit on the receivable account is not allocated, as the payment ledger shows it. A credit of at most Credits up to this amount are ignored does not count, nor a payment that names a Sales Order, which is an advance for that order. The reason names each credit that counts with its amount and date. | `no_unassigned_payment`, `unassigned_payment` | bars automation |
| `receivables.not_collected_by_company`: no mode of payment of the case rows is one of Modes of payment the company collects itself, such as a direct debit | `not_collected_by_company`, `collected_by_company` | bars automation |
| `receivables.customer_not_excluded`: the customer is not one of Customers never reminded automatically | `customer_not_excluded`, `customer_excluded` | bars automation |
| `receivables.customer_enabled`: the customer is not disabled | `customer_enabled`, `customer_disabled` | bars automation |
| `receivables.no_charges_for_consumers`: the customer is not an individual, or the Dunning Type has no fee and no interest rate: the flat sum and the business rate apply only towards a debtor who is no consumer | `no_charges_for_consumers`, `charges_for_consumer` | bars automation |
| `receivables.within_automatic_days`: the case is overdue for no longer than Automatic at most so many days overdue | `within_automatic_days`, `overdue_too_long` | bars automation |

A check whose input is not known fails with `input_missing`. A check that bars automation turns a certain result into a proposal; a person may confirm it and send the reminder despite it.

When the reminder is sent, by the engine or by a person who confirms, the action reads the invoice again and refuses when the pack is switched off for the company, when the invoice is no longer submitted or has become a return, when the outstanding amount of the case is not the one the decision saw, when the reminder level of the case rows has changed since, or when the flat sum it would claim is not the one the review showed, such as for the second of two instalments whose dunning letters waited side by side, where the first one claimed the flat sum; the decision then becomes a proposal with the reason, or the confirmation fails with it, and nothing is sent; the next sweep evaluates the case again.

## Automatic and approval

A rule in the mode Automatic sends its reminder without a person when the case is certain, every check passed and the company's Allow Automatic Execution is on. As for every rule, Automatic is reached from Shadow only through the hit-rate gate: the comparers of the pack count a shadow decision as agreed when a person sent a reminder of that level or a higher one for the case rows, and as disagreed when the case was settled before a person did.

Each level is a rule of its own, so the levels can have different modes: to send payment reminders automatically and keep the dunning letters on approval, put the rules of the payment reminder in Automatic and the two dunning rules in Proposal. Their reminders then wait in the review queue, and a person confirms or rejects each.

## Undo

Undo cancels the Dunning. **The e-mail cannot be recalled once it is sent**; the review queue says so beside every reminder. A Dunning that is cancelled is no longer counted by ERPNext, and a case whose reminder was undone stays with a person, as for any undone decision: the engine does not send it again by itself. Evaluate Again evaluates it once more, and a new first reminder follows where the rules say so.

## Limitations

- One reminder per row. An invoice with several overdue instalments gets one e-mail and one chain of levels for each, also when two instalments fall due on the same day, and a customer with several overdue invoices one for each invoice, because a decision of the engine is about one document. ERPNext's Dunning could list several, but sending one for all of them would need a decision about the customer, which the engine does not have.
- The payment deadline of a letter is not stored on the Dunning, which has no field for it; the next level counts from the date the reminder was sent.
- A Dunning about several invoices, which a person made, is no case of the pack.
- The case of a row of a payment schedule is a row of a child table, which has no form of its own. The field Document of the decision names that row; the description of the document in the form and in the list of decisions names its invoice and its due date and links the invoice. How the review queue shows this has not been looked at in a browser.
- Advances booked to a separate advance account are not seen by the credit check: with Book Advance Payments in Separate Party Account, ERPNext books them to an account of the type Payable for a customer, and the check reads the receivable account only. This follows from ERPNext's code and is not tested.
