# Receivables pack

[Deutsch](../de/receivables.md)

The receivables pack (`automatisierungsbote/packs/receivables/`) sends payment reminders and dunning letters for overdue Sales Invoices. Rules decide when a reminder goes out; the checks of the pack keep a reminder from going out on its own where it could be wrong. The record of a reminder is ERPNext's own Dunning: the pack makes it with ERPNext's function `create_dunning`, ERPNext counts its level, and the Dunning Type of the rule sets the fee and the interest rate. The app books nothing itself: no fee, no interest, no voucher.

Everything the core offers applies: rule versions, the modes Shadow, Proposal and Automatic, the review queue with Confirm and Undo, the decision log, the reports and the rule sheet.

## What it does

- An invoice that is submitted, no return and has an amount outstanding becomes a case on the day after its due date. Its first reminder follows from the invoice.
- Each unresolved reminder is a case of its own. The next level follows from the reminder before it, so that every case is reminded at most once per level, and an executed decision stays what the engine makes of any executed decision: nothing more is executed for that case.
- The action makes the Dunning of the invoice, submits it and sends it by e-mail to the contact of the invoice, with the Dunning in its default print format attached and, where the rule asks for it, a copy of the invoice.
- Once the invoice is paid, no further level follows: the invoice is no longer open, and ERPNext resolves its Dunning.

## Switching it on

The pack does nothing for a company until **Remind of Overdue Invoices** is on in the company's Automation Company Settings (section Receivables). While it is off, no invoice and no reminder of the company is a case, and the sweep finds none.

1. Make the Dunning Types of the company: one **without fee and interest** for the payment reminder, and one with the flat sum and the interest rate for the dunning letters. A Dunning Type with a fee needs an income account.
2. Make sure the outgoing e-mail account of the site works, or make an account for the reminders.
3. Turn on Remind of Overdue Invoices.
4. Press **Load Reminder Rules** in the Automation Company Settings. The three starter rules are loaded as drafts in the mode Shadow; nothing is released.
5. In each rule, choose the Dunning Type with Edit Parameters, then release the rule. Watch it in Shadow and move it to Proposal or Automatic as for any rule ([Operation](operation.md)).

## Cases that become due as time passes

An invoice does not become overdue by being saved, so a document event would never evaluate it at the right moment. Both triggers of the pack therefore name the documents that are due for a look on a day (`Trigger.due`, [Engine](engine.md#documents-that-become-due)):

- **`receivables.invoice_overdue`** (Sales Invoice): the overdue invoices of the company with an amount outstanding and no reminder yet.
- **`receivables.reminder_unresolved`** (Dunning): the unresolved Dunnings of the company.

The sweep evaluates such a document for the first time when it has no decision yet, and every sweep takes a second look at its open decision: a decision on which no rule matched yet, such as an invoice overdue for two days, is evaluated again until the days of a rule have passed, and then recorded in the next generation. A Dunning that is about more than one invoice is no case; the pack never makes one.

## Facts

| Fact | Meaning |
|---|---|
| `receivables.invoice` | the invoice |
| `receivables.customer` | its customer |
| `receivables.invoice_state` | open, paid, a return, written off (a Write Off Entry names it) or cancelled |
| `receivables.due_date`, `receivables.days_overdue` | the due date, and the days since the earliest row of the payment schedule that is still outstanding |
| `receivables.outstanding`, `receivables.currency` | what is outstanding |
| `receivables.reminder_level` | the level reached so far: for the invoice the highest of its reminders (0 without one), for a reminder its own level |
| `receivables.last_reminder`, `receivables.days_since_reminder` | the latest reminder, for a reminder the reminder itself, and the days since it was sent |
| `receivables.first_reminder_date` | the date of the first reminder of the invoice |
| `receivables.later_reminder` | whether a later reminder of the invoice exists |
| `receivables.recipient`, `receivables.language` | the contact e-mail address and the language of the invoice |
| `receivables.modes_of_payment` | the modes of payment of the payment schedule |
| `receivables.default_dunning_type` | the default Dunning Type of the company |
| `receivables.bank_data_date`, `receivables.bank_data_age` | the date of the newest submitted bank row of the company's bank accounts and its age in days |
| `receivables.possible_payments`, `receivables.possible_payment_names` | the incoming payments nobody has assigned that could be this invoice's (see the checks) |

## The levels

The starter rules give three levels:

| Rule | Case | Conditions | Charges |
|---|---|---|---|
| Receivables: payment reminder | the invoice | open, level 0, more than 4 days overdue (from the fifth day after the due date) | none: its Dunning Type must have no fee and no interest |
| Receivables: first dunning letter | a reminder of level 1 | open, more than 13 days since it was sent (from the fourteenth day) | the flat sum and default interest from the day after the first reminder |
| Receivables: second dunning letter | a reminder of level 2 | open, more than 13 days since it was sent | the flat sum stays claimed once, interest keeps running |

The days are the values of the conditions, which the form of a rule edits like any condition. The payment deadline each letter names is the parameter Payment deadline in days (14 in the starter rules); the next level should wait at least that long. ERPNext's Dunning has no field for a deadline, so the pack writes it into the e-mail and counts the days of the next level from the date the reminder was sent.

## What is sent

The parameters of the action, edited in Edit Parameters:

| Parameter | Meaning |
|---|---|
| Dunning Type to use | sets the fee and the interest rate; empty: the default Dunning Type of the company. A payment reminder (level 1) whose type has a fee or an interest rate is refused when it is sent, with the reason in the decision. |
| Payment deadline in days | the letter asks the customer to pay within so many days after it is sent; 14 if empty |
| Interest from the due date | only where the due dates are agreed by contract; otherwise interest runs from the day after the first reminder |
| Sender of the e-mail | the e-mail account it is sent from; empty: the site's default outgoing account |
| Blind copy to | addresses that receive a blind copy |
| Attach a copy of the invoice | a PDF of the invoice in its default print format beside the Dunning |
| Subject of the e-mail, Text of the e-mail | empty: the texts of the level in the language of the invoice, German or English; placeholders `{customer}`, `{invoice}`, `{due_date}`, `{outstanding}`, `{total}`, `{deadline}`, `{level}`, `{company}` |
| Bank data at most so many days old | see the checks; 3 if empty |
| Modes of payment the company collects itself | see the checks |
| Customers never reminded automatically | see the checks |

The default text of the payment reminder asks in a friendly tone to pay the outstanding amount of the invoice, naming its number, the amount and the date by which to pay; the dunning letters name the total of the Dunning with its charges. The recipient is the contact e-mail address of the invoice.

The e-mail is put into the e-mail queue of the site with the Dunning as an attachment in its default print format, and the invoice where asked; both PDFs are made when the queue sends the e-mail. A Communication on the Dunning records what was sent.

In the mode Proposal, the review queue shows what would be sent to whom: the customer, the outstanding amount, the recipient, the blind copies, the sender, the Dunning Type, whether the invoice is attached, the payment deadline, from when interest runs, the subject and the text. Confirming sends it.

## Charges

The Dunning Type sets the amounts and the rate; the pack decides only two things, both in `packs/receivables/charges.py`:

- **Interest from the day after the first reminder.** ERPNext lets the interest of each row of a Dunning run from the due date of the invoice, or from the date of an earlier Dunning whose charges were paid. A reminder sent after the due date is what puts the customer in default where the due date was not agreed by contract, so the pack lets interest run from the day after the first reminder of the invoice. With Interest from the due date the rule keeps ERPNext's day. Interest never starts before the day ERPNext computed, so interest up to a paid Dunning is not charged twice.
- **The flat sum once.** ERPNext takes the fee of the Dunning Type for every new Dunning. A later letter repeats what the earlier one claimed and is still unpaid, so that paying the latest settles the earlier ones: ERPNext marks an earlier Dunning as superseded by a paid later one that claims at least as much. The pack therefore lets the first letter with a fee claim the fee of its type, and a later one only what is left unpaid of the flat sum claimed before, at most the fee of its own type, and nothing once it has been paid. A payment of the charges of an earlier Dunning counts towards its flat sum first. So the first dunning letter claims the flat sum, the second claims the same flat sum again as still owed, never a second one, and the total of the second letter is the outstanding amount, one flat sum and the interest so far.

ERPNext works out the interest and the totals of a Dunning each time it is validated. The pack therefore names its two decisions in the flags of the Dunning in memory while it saves and submits it, and a hook on the validation of a Dunning (`hooks.doc_events`, `site.charge_from_reminder`) applies them after ERPNext and works out the totals again. The hook does nothing for any Dunning without that flag: a Dunning a person makes is ERPNext's alone. The app changes no field of ERPNext and adds none.

## The checks

| Check | Reason codes | Class |
|---|---|---|
| `receivables.invoice_open`: the invoice is submitted, open and no return | `invoice_open`, `invoice_not_open` | refuses also a person |
| `receivables.latest_reminder`: no later reminder of the invoice exists | `latest_reminder`, `later_reminder_exists` | refuses also a person |
| `receivables.recipient_known`: the invoice names a contact e-mail address | `recipient_known`, `recipient_missing` | refuses also a person |
| `receivables.bank_data_fresh`: the newest bank row of the company's bank accounts is no older than Bank data at most so many days old | `bank_data_fresh`, `bank_data_stale` | bars automation |
| `receivables.no_unassigned_payment`: no unreconciled incoming bank row of the company whose party is the customer, whose amount is the outstanding amount or whose text or reference names the invoice, and no Payment Entry of the customer with an amount not allocated | `no_unassigned_payment`, `unassigned_payment` | bars automation |
| `receivables.not_collected_by_company`: no mode of payment of the payment schedule is one of Modes of payment the company collects itself, such as a direct debit | `not_collected_by_company`, `collected_by_company` | bars automation |
| `receivables.customer_not_excluded`: the customer is not one of Customers never reminded automatically | `customer_not_excluded`, `customer_excluded` | bars automation |

A check whose input is not known fails with `input_missing`. A check that bars automation turns a certain result into a proposal; a person may confirm it and send the reminder despite it.

When the reminder is sent, by the engine or by a person who confirms, the action reads the invoice again and refuses when it is no longer submitted or has become a return, when its outstanding amount is not the one the decision saw, or when its reminder level has changed since; the decision then becomes a proposal with the reason, and nothing is sent.

## Automatic and approval

A rule in the mode Automatic sends its reminder without a person when the case is certain, every check passed and the company's Allow Automatic Execution is on. As for every rule, Automatic is reached from Shadow only through the hit-rate gate: the comparers of the pack count a shadow decision as agreed when a person sent a reminder of that level or a higher one, and as disagreed when the invoice was settled before a person did.

Each level is a rule of its own, so the levels can have different modes: to send payment reminders automatically and keep the dunning letters on approval, put the rule of the payment reminder in Automatic and the two dunning rules in Proposal. Their reminders then wait in the review queue, and a person confirms or rejects each.

## Undo

Undo cancels the Dunning. **The e-mail cannot be recalled once it is sent**; the review queue says so beside every reminder. A Dunning that is cancelled is no longer counted by ERPNext, and an invoice whose reminder was undone stays with a person, as for any undone decision: the engine does not send it again by itself.

## Limitations

- One reminder per invoice. A customer with several overdue invoices gets one e-mail for each, because a decision of the engine is about one document. ERPNext's Dunning could list several invoices, but sending one for all of them would need a decision about the customer, which the engine does not have.
- The payment deadline of a letter is not stored on the Dunning, which has no field for it; the next level counts from the date the reminder was sent.
- A Dunning about several invoices, which a person made, is no case of the pack.
