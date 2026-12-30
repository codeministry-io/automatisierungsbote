# Receivables pack

[Deutsch](../de/receivables.md)

The receivables pack (`automatisierungsbote/packs/receivables/`) decides which dunning levels of overdue Sales Invoices are made and sent, and which facts must hold for that. It owns no dunning of its own. The sister app **Forderungsbote** owns the claim: it finds the claims due for a level, keeps the levels on ERPNext's Dunning Type (days to wait, days to pay, flat sum, interest, actions), computes the charges and makes the Dunning. The sister app **Versandbote** sends the Dunning by a dispatch rule and keeps the record of every dispatch. The pack calls both through their interfaces and keeps the decision: the rules, the checks, the review queue and the decision log. The app books nothing itself: no fee, no interest, no voucher.

Everything the core offers applies: rule versions, the modes Shadow, Proposal and Automatic, the review queue with Confirm and Undo, the decision log, the reports and the rule sheet.

## What it does

- Forderungsbote's `due_reminders` names the cases due on a day: one invoice with the rows of its payment schedule that are due for the same level and share their latest Dunning, or an opening invoice without a payment schedule as a whole. Each case is decided on one document: the earliest of its rows while no level was reached, its latest Dunning once one was, and the opening invoice itself.
- The pack decides whether the Dunning of the level is made now, in which mode its rule runs and whether the facts of the decision hold (bank data, credits nobody assigned, the customer, the recipient, the days overdue, the least amount). Whether a level is due, what it claims, its deadline and whether its letter goes out automatically or by confirmation are Forderungsbote's levels.
- Executing a decision has Forderungsbote make and submit the Dunning (`make_dunning`) with the outstanding amount and the level reached that the decision saw, and then hands the Dunning to Versandbote (`versandbote.api.send`) by the dispatch rule each action of the level names. A note on the decision names each dispatch with its rule and status; the form of the Dunning shows its dispatches, as Versandbote shows them on every document it sends.
- Once the rows are paid, no further level follows: Forderungsbote finds no case due for them.

## Requirements

- **Forderungsbote** (`encircle360-oss/forderungsbote`) on the same site, with its interface of dunning by level (`forderungsbote.api.due_reminders`, `preview_dunning`, `make_dunning`, `dunning_actions`). The levels are Dunning Types with a level number; Load German Levels on the list of Dunning Types loads the agreed German scheme: a payment reminder five days after the due date, automatic, without charges, fourteen days to pay; a first dunning letter after that period with the flat sum of 40 euros and interest for businesses, a consumer variant without flat sum; a second letter likewise, the flat sum claimed once in total; the letters by confirmation.
- **Versandbote** (`encircle360-oss/versandbote`) on the same site, checked by its `describe()` (interface 1), and a dispatch rule for Dunning with the event Manual for each action of a level: it says to whom, from which account, with which e-mail template and which attachments the Dunning is sent. The pack calls `send`, `check_rule`, `rules_sending_by_itself`, `dispatches`, `rule_title` and `dunning_rule_options` of `versandbote.api`; a Versandbote whose `describe()` lacks one of them, or names another interface, counts as speaking another interface.
- **Forderungsbote's cases of one invoice** (`due_reminders(..., sales_invoice=...)`) serve the filters of the triggers and the facts of a case; only the sweep reads the company's whole list. Its declaration that a row is collected by the creditor (`collected_by_creditor` of a case, from the field of the same name on the mode of payment, which a SEPA direct debit mode always has) gives `receivables.collected_by_direct_debit`.
- **What the pack asks of Versandbote**: its check of a rule without sending (`check_rule`, the refusal code `send` would give), the other rules that send every Dunning by themselves on submit (`rules_sending_by_itself`), the dispatches of a Dunning with their status (`dispatches`, which say whether the latest Dunning of a case was sent), the readable title of a rule (`rule_title`), which an Accounts User who reads the Dunnings of the company reads too, and the rules on request a level may name (`dunning_rule_options`).
- **The dispatch rule of an action.** The pack sends a Dunning only by a dispatch rule, never through a bare channel, because Versandbote sends through a channel only with a subject and a text that the caller writes, which the pack does not have. The rule of an action is `dispatch_rule` of Forderungsbote's `Dunning Type Action`, as `dunning_level` (before the Dunning exists) and `dunning_actions` answer it; Load German Levels takes the rule of each level. Without a rule no decision of the pack is certain (`no_dispatch_rule`), and executing it is refused with the rules on request Versandbote offers for the level. The pack asks Versandbote's check of each rule when it decides, before it has a Dunning made and again for the Dunning just made.
- **A rule that sends by itself.** A dispatch rule for Dunning with the event Submit sends every Dunning when it is submitted, so it would send the Dunning a second time beside the rule of the level, and a letter by confirmation without one. Versandbote's check refuses the rule of a level that sends by itself (`rule_sends_by_itself`) and every rule of a level while another rule sends the Dunnings by itself (`another_rule_sends_by_itself`); the decision is then not certain, and executing it is refused before a Dunning is made, naming the other rules as `rules_sending_by_itself` gives them, asked with `ignore_permissions` because the pack has decided to send, so that they are named also where the user of the run may not read the Dunning.

The pack looks both apps up at call time: an app counts as present when it is installed and its `api.describe()` names the interface number the pack speaks (1) and every function the pack calls; an app that is installed but speaks another interface is named as such (`forderungsbote_other_interface`, `versandbote_other_interface`), not as missing. Versandbote does not offer `describe()` yet; until it does, it counts as present when it offers `send` with the arguments the pack passes. Neither is imported when the app is imported.

## Switching it on

The pack does nothing for a company until **Remind of Overdue Invoices** is on in the company's Automation Company Settings (section Receivables). While it is off, no invoice and no Dunning of the company is a case, and the sweep finds none; a proposal that is still open is refused when a person confirms it, and nothing is made or sent.

**Remind Invoices Due On or After** limits the pack to cases due on or after that day. Each time the pack is switched on, the day is set to that day, also when it is switched off and on again, so that switching it on does not dun every unpaid invoice however old, nor everything that fell due while it was off; a person may enter another day in the same save or later. Without a day nothing is a case, even with the switch on, as it may be after a write that skips the validation of the settings.

1. Install Forderungsbote and Versandbote, and load or make the levels of the company in Forderungsbote.
2. In Versandbote, make a dispatch rule for Dunning with the event Manual for the letters, with its e-mail template and its attachment, and name it in the dispatch rule of each action of the levels.
3. Give the acting user the permissions the pack needs (below).
4. Turn on Remind of Overdue Invoices, and check Remind Invoices Due On or After.
5. Press **Load Reminder Rules** in the Automation Company Settings. The four starter rules are loaded as drafts in the mode Shadow; nothing is released.
6. Release the rules, watch them in Shadow and move them to Proposal or Automatic as for any rule ([Operation](operation.md)).

### What the acting user needs

Besides the role Automatisierungsbote, the acting user of the company needs, through its roles: on Dunning read, write, create, submit, cancel (for Undo), e-mail and print, which Forderungsbote and Versandbote ask for making and sending a Dunning; on Sales Invoice read; on Customer read; and on Account read, which the settings ask of every acting user. Accounts User has all of these. Forderungsbote and Versandbote may ask for more as their interfaces say; the site tests run with Accounts User.

## Cases that become due as time passes

A claim does not become due by being saved, so a document event would never evaluate it at the right moment. The triggers of the pack therefore name, as a query, the documents that decide a case Forderungsbote finds due on a day (`Trigger.due`, [Engine](engine.md#documents-that-become-due)):

- **`receivables.instalment_overdue`** (Payment Schedule): the earliest row of a case that has reached no level.
- **`receivables.invoice_overdue`** (Sales Invoice): an opening invoice without a payment schedule that is due as a whole.
- **`receivables.reminder_unresolved`** (Dunning): the latest Dunning of rows due for their next level.

All three keep to Remind Invoices Due On or After. The sweep evaluates such a document for the first time when it has no decision yet, and every sweep takes a second look at its decision while it is open. A proposal waits in the review queue while its case is open: for a row, while its invoice and the row itself still have an amount outstanding as ERPNext computes it. The filters of the triggers and the facts of a case ask Forderungsbote for the cases of the one invoice where it answers for one invoice; only the sweep's queries read the company's whole list. What it answers is kept for the request or job and forgotten when a Dunning is made or undone.

## Facts

| Fact | Meaning |
|---|---|
| `receivables.invoice`, `receivables.case_rows` | the invoice and the rows of its payment schedule the case is about |
| `receivables.customer`, `receivables.customer_name`, `receivables.customer_disabled`, `receivables.customer_type` | the customer, its name, whether it is disabled, and its type in ERPNext (company, individual, partnership) |
| `receivables.language`, `receivables.modes_of_payment` | the language of the invoice and the modes of payment of the case rows |
| `receivables.recipient` | the contact e-mail address of the invoice; for rules only, since the dispatch rule decides the recipients |
| `receivables.bank_data_date`, `receivables.bank_data_age` | the date of the newest bank row of the company bank account whose newest row is the oldest, and its age in days |
| `receivables.possible_payments`, `receivables.possible_payment_names` | the credits nobody has assigned that could be this invoice's payment (see the checks) |
| `receivables.forderungsbote_installed`, `receivables.versandbote_installed`, `receivables.forderungsbote_status`, `receivables.versandbote_status` | whether each sister app speaks the interface of this app, and its state: present, missing, or installed with another interface |
| `receivables.evaluated_on` | the day of the evaluation, for which Forderungsbote computed the charges |
| `receivables.due_date`, `receivables.days_overdue` | the earliest due date of the case, from Forderungsbote, and the days since it |
| `receivables.outstanding`, `receivables.currency` | what Forderungsbote counts as outstanding on the case, in the currency of the receivable account |
| `receivables.reminder_level`, `receivables.next_level`, `receivables.dunning_type` | the level reached, the number of the level due and its Dunning Type |
| `receivables.customer_kind` | Business or Consumer, as Forderungsbote reads the customer |
| `receivables.collected_by_direct_debit` | whether Forderungsbote says a row of the case is collected by the creditor, such as by SEPA direct debit |
| `receivables.due_since`, `receivables.last_reminder`, `receivables.days_since_reminder` | the day the level became due, the latest Dunning of the case and the days since it |
| `receivables.previous_dispatches` | the dispatches of the latest Dunning with their status, where Versandbote can say |
| `receivables.flat_sum`, `receivables.interest`, `receivables.total`, `receivables.payment_deadline`, `receivables.interest_periods`, `receivables.charges_note`, `receivables.interest_problem` | what Forderungsbote's `preview_dunning` computes for the Dunning on the day of the evaluation |
| `receivables.refusal` | the code with which Forderungsbote would not make the Dunning |
| `receivables.level_actions`, `receivables.dispatch_refusals` | the actions of the level with the dispatch rule each names, and why Versandbote would not send by a rule |

Without Forderungsbote only the facts of the invoice, the customer, the bank and the state of the sister apps are known; a document that decides no case due now has no facts of the claim. Facts of the earlier pack that have no meaning any more: the state of the invoice (Forderungsbote names only open cases and holds back written-off ones), the date of the first reminder and whether a later reminder exists (Forderungsbote decides the start of default and groups by the latest Dunning), the default Dunning Type and the Dunning Types with fee and rate (the level is Forderungsbote's), and the flat sums claimed and paid before (Forderungsbote computes the flat sum).

## The levels

The starter rules say only what is a decision:

| Rule | Case | Conditions |
|---|---|---|
| Receivables: payment reminder | the earliest row of a case | level due 1, more than 4.99 outstanding |
| Receivables: payment reminder of an invoice without payment schedule | an opening invoice as a whole | the same |
| Receivables: first dunning letter | the latest Dunning of a case | level due 2, more than 4.99 outstanding |
| Receivables: second dunning letter | the latest Dunning of a case | level due 3, more than 4.99 outstanding |

The level number and the least amount are the values of the conditions, which the form of a rule edits like any condition. The business and the consumer variant of a level have the same number, so one rule decides both. The two rules of the first level make and send on their own only for a case overdue for at most 60 days (Automatic at most so many days overdue); an older case is a proposal.

The parameters of the action, edited in Edit Parameters:

| Parameter | Meaning |
|---|---|
| Bank data at most so many days old | see the checks; 3 if empty |
| Customers never dunned automatically | see the checks |
| Credits up to this amount are ignored | see the checks; 4.99 if empty, as the least outstanding amount of the starter rules |
| Automatic at most so many days overdue | see the checks; empty: no limit |

### What moved out of the rule

The rule decides whether and in which mode; what a letter claims and how it is sent is set where it belongs, once per level or per dispatch rule instead of once per automation rule:

| Was a parameter of the rule | Is now configured in |
|---|---|
| Dunning Type to use | the level itself: Forderungsbote finds the level due for the case, and the business and consumer variants are Dunning Types of their own |
| Payment deadline in days | Days to Pay of the level (Forderungsbote's Dunning Type) |
| Interest from the due date | Start of Default of the level (Forderungsbote's Dunning Type), with its rate series and spread |
| Sender of the e-mail | Sender Account of the dispatch rule (Versandbote) |
| Blind copy to | BCC of the dispatch rule (Versandbote) |
| Subject and text of the e-mail | the e-mail template of the dispatch rule (Versandbote); the letter itself is the Dunning Letter Text of the level in ERPNext |
| Attach a copy of the invoice | the linked attachments of the dispatch rule (Versandbote): the print, or the stored PDF, of each invoice of the Dunning |
| Modes of payment the company collects itself | the field Collected by the Creditor of the mode of payment in Forderungsbote (a SEPA direct debit mode always has it), read as `receivables.collected_by_direct_debit` |

## What is made and sent

When a decision is executed, by the engine or by a person who confirms, the pack:

1. refuses when the pack is switched off for the company, or when Forderungsbote or Versandbote is missing or speaks another interface;
2. treats a preview computed for another day as a changed case (below);
3. reads the actions of the level and refuses, before anything is made, a level without an action, an action that names no dispatch rule (naming the rules on request Versandbote offers for the level), and a rule Versandbote's check refuses for Dunnings, such as one beside a rule that sends every Dunning on submit (naming that rule);
4. has Forderungsbote make and submit the Dunning of the case rows at the level of the decision, dated today, with the outstanding amount and the level reached of the decision (`make_dunning` with `expected_outstanding` and `expected_level_reached`);
5. asks Versandbote's check of each rule for the Dunning just made and refuses with its code; the Dunning is then rolled back with the rest of the execution;
6. hands the Dunning to Versandbote by the dispatch rule of each action of its level (`versandbote.api.send`), with the print format the action names; a failure that raises rolls the Dunning back, while a failure of the channel is Versandbote's: it records the dispatch as Failed with its reason and offers Send Again, and the next level waits for a person (check `receivables.previous_dunning_dispatched`);
7. notes each dispatch, with its rule and status, on the decision.

**A case that changed since the decision** is evaluated again instead of being executed: a preview computed for another day, and the refusals of Forderungsbote that say so (`outstanding_changed`, `level_changed`, `level_not_due`, `rows_differ`, `draft_exists`, `booked_after_date`). The engine records the decision again as a proposal with the reason `case_changed` and the code, which the sweep looks at again like any open decision, so that the case is dunned once it is due again; a person's confirmation executes nothing, has the case evaluated again and says so, and the person confirms the new proposal with its new figures. `concurrent_change`, where the database ended the whole transaction because another job made the Dunning at the same moment, is raised as the deadlock it is: nothing of the transaction stands, and the engine evaluates the case again in a new one as after any deadlock. A draft Dunning Forderungsbote holds back for a person (`letter_outdated`, `letter_incomplete`, `draft_edited`, `draft_other_date`) leaves the decision in the review queue with a sentence that says what to do with the draft. Any other refusal of Forderungsbote (such as `rate_unknown` or `wrong_kind`) is recorded with `execution_failed` and its code and waits for a person.

A second execution for the same case on the same day finds the Dunning the first made, and Versandbote finds the dispatch by the same rule; nothing is made or sent twice. A level with an automatic and a by-confirmation action becomes one proposal, and confirming it runs all its actions.

In the mode Proposal, the review queue shows the customer and its kind, the level reached, the outstanding amount, what Forderungsbote computed for the day named as "Computed for" (the flat sum, each interest period with its days, rate and amount, the interest, the total, the payment deadline, the notes on charges not carried forward and why interest cannot be computed), the recipient of the invoice, and each action of the level with how it runs and its dispatch rule, by the title Versandbote gives the rule (`versandbote.api.rule_title`) and by its name where the user may not see the title; the note on the decision names the rule the same way. Numbers are shown in the format of the user's language, and the values of options (kind of customer, action, how it runs) in its words. What is computed for the day is no part of the substance of the decision, so an open proposal whose case stays the same gets no new generation every day; confirmed on a later day, it is evaluated again first. The letter texts are the Dunning Letter Texts of the level in ERPNext, the e-mail texts those of the dispatch rule in Versandbote.

## The checks

| Check | Reason codes | Class |
|---|---|---|
| `receivables.dunning_possible`: Forderungsbote speaks the interface of this app, would make the Dunning of the case (`preview_dunning`, which refuses what `make_dunning` refuses) and can compute its interest | `dunning_possible`, `forderungsbote_missing`, `forderungsbote_other_interface`, `dunning_refused` (with Forderungsbote's code), `interest_unknown` | refuses also a person |
| `receivables.dispatch_ready`: Versandbote speaks the interface of this app, the level has actions, each names a dispatch rule, and Versandbote's check of each rule passes (it refuses, for example, a rule that sends by itself on submit, or any rule while another sends every Dunning on submit) | `dispatch_ready`, `versandbote_missing`, `versandbote_other_interface`, `no_action`, `no_dispatch_rule`, `dispatch_refused` (with Versandbote's code, worded for the reader; a rule Versandbote does not know is `rule_unknown`; a code this app does not know is shown as it is) | refuses also a person |
| `receivables.sent_automatically`: every action of the level runs automatically; one marked "By Confirmation", or one that says nothing, waits for a person | `actions_automatic`, `action_by_confirmation` | bars automation |
| `receivables.previous_dunning_dispatched`: the case has no earlier Dunning, or Versandbote reports every dispatch of its latest Dunning sent; a dispatch that waits, is queued, failed or was not sent, a Dunning never handed to dispatch, and a Versandbote that cannot say leave the next letter to a person, who sees why in the review queue | `no_previous_dunning`, `previous_sent`, `previous_not_sent`, `previous_not_dispatched`, `dispatch_state_unknown` | bars automation |
| `receivables.bank_data_fresh`: every company bank account with bank rows has one no older than Bank data at most so many days old; the newest row of the stalest account counts, so a fresh secondary account never hides a stale main account, and an account without any row is left out | `bank_data_fresh`, `bank_data_stale` | bars automation |
| `receivables.no_unassigned_payment`: no unreconciled incoming bank row of the company whose party is the customer, whose amount is the outstanding amount of the case or whose text or reference names the invoice; and no payment, credit note or journal entry of the customer whose credit on the receivable account is not allocated, as the payment ledger shows it. A credit of at most Credits up to this amount are ignored does not count, nor a payment that names a Sales Order, which is an advance for that order. The reason names each credit that counts with its amount and date. | `no_unassigned_payment`, `unassigned_payment` | bars automation |
| `receivables.not_collected_by_company`: Forderungsbote says no row of the case is collected by the creditor, such as by SEPA direct debit | `not_collected_by_company`, `collected_by_company` | bars automation |
| `receivables.customer_not_excluded`: the customer is not one of Customers never dunned automatically | `customer_not_excluded`, `customer_excluded` | bars automation |
| `receivables.customer_enabled`: the customer is not disabled | `customer_enabled`, `customer_disabled` | bars automation |
| `receivables.within_automatic_days`: the case is overdue for no longer than Automatic at most so many days overdue | `within_automatic_days`, `overdue_too_long` | bars automation |

A check whose input is not known fails with `input_missing`. A check that bars automation turns a certain result into a proposal; a person may confirm it and make and send the Dunning despite it. What Forderungsbote enforces itself is not checked again: that the invoice is submitted, open and no return, that a later Dunning of the rows does not exist, that no charges are claimed before the customer is in default (the German preset's payment reminder claims nothing), and that a consumer is charged no flat sum and no more than the consumer spread. The recipients are the dispatch rule's (the contact of the Dunning, a field or fixed addresses); Versandbote checks them when it sends.

## Automatic and approval

A rule in the mode Automatic makes and sends its Dunning without a person when the case is certain, every check passed and the company's Allow Automatic Execution is on. A level whose action Forderungsbote marks "By Confirmation" is never made by a rule on its own, whatever the mode of the rule: the check `receivables.sent_automatically` turns it into a proposal that a person confirms. In the German scheme the payment reminder runs automatically and the dunning letters by confirmation. A level with one automatic and one by-confirmation action becomes one proposal, and confirming it runs all its actions.

As for every rule, Automatic is reached from Shadow only through the hit-rate gate: the comparers of the pack count a shadow decision as agreed when a person made a Dunning of that level or a higher one for the case rows (the level of a Dunning is the level of its Dunning Type in Forderungsbote), and as disagreed when the case was settled before a person did.

## Shadow and the hit-rate gate

A shadow decision is certain only where the Dunning would really be made and sent: Forderungsbote's preview of the case and Versandbote's readiness are checks that refuse, so a case Forderungsbote would refuse, a level without a dispatch rule, or a site without Versandbote leaves a shadow decision that is not certain, and the gate does not count it as one the rule would have executed.

## Without the sister apps

Without Forderungsbote nothing is known of a claim: the sweep finds no case, a document evaluated anyway (Evaluate Again, a Dunning a person submits) has only the facts of the invoice, the customer and the bank, the rules that test a fact of the claim are not evaluated and the decision names the facts not known, and `execute` refuses: nothing is made. A Forderungsbote that is installed but speaks another interface is treated the same and named as such. Without Versandbote the decision is not certain (`versandbote_missing`), and `execute` refuses before a Dunning is made, so that no Dunning is made that could not be sent. The core and the other packs work without either app; a CI job runs them on a site without the sister apps, and a site test there proves this path.

## Undo

Undo cancels the Dunning. **A sent letter cannot be recalled**; the review queue says so beside every Dunning, and the dispatches stay as the record of what was sent. A Dunning that is cancelled counts for no level in Forderungsbote, and a case whose Dunning was undone stays with a person, as for any undone decision: the engine does not make it again by itself. Evaluate Again evaluates it once more.

## Limitations

- Whether the channel of an action and the channel of its dispatch rule agree is not checked: the rule decides how the Dunning is sent.
- One Dunning per case. A customer with several overdue invoices gets one Dunning for each invoice, because a decision of the engine is about one document.
- The case of a row of a payment schedule is a row of a child table, which has no form of its own. The field Document of the decision names that row; the description of the document in the form and in the list of decisions names its invoice and its due date and links the invoice. How the review queue shows this has not been looked at in a browser.
- Advances booked to a separate advance account are not seen by the credit check: with Book Advance Payments in Separate Party Account, ERPNext books them to an account of the type Payable for a customer, and the check reads the receivable account only. This follows from ERPNext's code and is not tested.
- The rights the acting user needs are tested with Accounts User only, not with a user who has exactly those listed.
