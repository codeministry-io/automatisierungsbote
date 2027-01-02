# Reports

[Deutsch](../de/reports.md)

This page describes the four reports of the app and the rule sheet: what each shows, how each figure is defined, and what it does not show. They are in the workspace under the card Reports and in the sidebar under the section Reports; the rule sheet opens from the button Rule Sheet on the form of a rule and from its print dialog. Nothing of it writes anything: a report only reads the decision log, the rules, their history and the general ledger. A column Rule shows the title of the rule version and opens it.

The figures are computed by pure functions over plain records (`records/reports.py`, `records/sheet.py` and `packs/accounting/transit.py`), which the tests without a bench cover; `automatisierungsbote/reports.py` reads the site into these records.

## Who sees what

- A report opens for the roles that may report on its DocType: Automatisierungsbote Manager, Automatisierungsbote Reviewer, Accounts Manager, Auditor and System Manager. Accounts User and the acting user's role Automatisierungsbote read decisions and rules but report on neither, so the reports do not open for them.
- Every report asks for a company. It shows that company only when the user may read its decisions (the Rule Register: its rules), with the User Permissions on Company applied as Frappe applies them to a document of that company. A user restricted to another company, or a company that does not exist, gets an empty report and no message. Open Money in Transit also needs the right to read the general ledger (GL Entry) of the company.
- Amounts are exact decimals, added up as `Decimal`, and the desk formats each in its own currency. Nothing is ever added across currencies: a total is one row per currency.
- Texts, labels and the words of states, modes and executions are in the language of the user.

## Automatic Postings by Month

The filters are the company, From Month and To Month, and List the Postings. The range is widened to whole months, from the first day of the month of From Month to the last day of the month of To Month; without them it is the previous and the current month.

**The month of a decision** is the month of the date of the document it is about, by the date field its trigger names: for a Bank Transaction its date, which is also the posting date of every voucher of the accounting pack. A decision about a document type without such a field, or whose trigger computes the date of its documents (`date_of`), belongs to the day it was made, because a query cannot read a computed date; such decisions are listed and counted, by that day. A decision by hand, which records a voucher a person posted ([Data model](data-model.md#decisions-by-hand)), is no posting of the app and is neither counted nor listed.

### The counts

Without List the Postings there is one row per month, rule key, version and currency. The currency and the amount are those of the document, as its pack describes it for the list of decisions; a decision whose document has no amount counts under an empty currency. A decision that rests on several rules or on none is counted under "No single rule".

| Column | Definition |
|---|---|
| Decisions | every decision of the month, rule version and currency, whatever its outcome and mode |
| Executed Automatically | executed, and no person confirmed or changed it |
| Confirmed, Changed | executed after a person confirmed it, or changed it with own values |
| Rejected | a person rejected it |
| Undone | executed and undone since; it counts also under how it was executed |
| Executed Amount | the sum of the amounts of the executed decisions, without their sign, undone ones included; empty when none was executed or none has an amount |
| Model Answers | for a rule with a model step: the decisions whose model gave a valid answer |
| Answers Agreed in Shadow | of these, the decisions in the mode Shadow whose comparison agreed |

A row Total per currency adds up each column over all months and rules of that currency.

### The list of postings

With List the Postings the report lists every executed decision of the range, also those undone since, by posting date, time of the execution and name of the decision. This is the monthly list of the automatic postings:

| Column | Definition |
|---|---|
| Posting Date | the posting date of the voucher, or the date of the document where the voucher has none |
| Voucher, Document | the document the action created and the document the decision is about, as links |
| Amount, Currency | the amount of the document with its sign (a withdrawal below zero) and its currency |
| Rule Key, Version, Content Hash | the rule version the decision rests on; the hash shortened to its first 12 characters |
| Executed | Automatic, Confirmed or Changed |
| Executed By, Executed At | for a decision a person executed, that person and the time of the review; otherwise the user who created the voucher, the acting user, and the time it was created |
| Undone, Undone By, Undone At, Reason for the Undo | whether, by whom, when and why it was undone |
| Decision | the decision, as a link |

The list does not show decisions that were not executed, and it does not show the lines of a voucher: the voucher itself and the general ledger hold them.

## Open Money in Transit

The filters are the company, the Key Date (today by default), and Month Ends From and Month Ends To (the previous and the current month by default). The report needs Bank Posting Settings with a transit account; without one it says so and shows nothing.

**A leg** is a Journal Entry that an executed decision of the action `bank.transfer_leg` created for a Bank Transaction. On a day, a leg is **posted** when the lines of its voucher on the transit account up to that day do not add up to zero: a cancelled voucher has no lines left or, with ERPNext's immutable ledger, lines that take it back on the day of the cancellation. A posted leg is **open** unless the pack's own pairing, the same as when a leg is built (`actions.transfer_leg.pair_leg`), finds its other leg among the other legs posted on that day. A leg alone, a leg whose other leg was posted by hand, and a leg whose pairing is not certain stay open.

The report shows first a row Open leg for each leg open on the key date: its Bank Transaction and Bank Account, the day its first line was posted, its direction, its amount on the transit account (debit positive, so a withdrawal leg is above zero), its currency, the days it has been open, its voucher and its decision. Then, for the key date and for each month end of the range, four rows per currency:

| Row | Definition |
|---|---|
| Open legs | the lines of the open legs on the transit account up to the day, added up by the pack (`transfers.open_transit_balance`) |
| Posted by hand or by something else | the balance up to the day of the lines on the transit account of vouchers that no executed decision of the company created |
| Balance in the general ledger | the balance up to the day of all lines on the transit account that are not cancelled, debit positive |
| Difference | the balance in the general ledger less the open legs and less what was posted by hand or otherwise |

The database adds up the lines of the general ledger exactly and gives each sum as text. A difference other than zero means that the vouchers of the decisions do not add up to the legs the pairing sees open, for example because of two legs the pairing cannot tell apart; it is shown, never hidden. The report does not show which vouchers make up the row of what was posted by hand: the general ledger of the transit account lists them.

## Shadow Comparison

The filters are the company, From Month and To Month as above, and List the Disagreements. The report reads the decisions of the range in the mode Shadow that rest on one rule version, the results of rules in Shadow recorded beside the decision of a case among them; they name the document of that case.

Without List the Disagreements there is one row per rule key and version:

| Column | Definition |
|---|---|
| Shadow Decisions | the shadow decisions of the version in the range |
| Agreed, Disagreed | those whose comparison agreed or disagreed with what was done |
| Pending | those not compared yet, or whose comparison was taken back |
| Hit-Rate Gate, Why Not | the verdict of the gate for the version as the action Hit-Rate Gate on the rule decides it, over all its shadow decisions and not only those of the range, in short words that fit the column (passed, or how many of how many agree), and the reason of each condition that is not met |

Below each version follows a row per basis of its disagreeing decisions, the most frequent first, with the sentence the comparer of the pack gives for it (its code where it gives none) and the number of decisions.

With List the Disagreements the report lists each disagreeing shadow decision by the time it was made: the document, the rule version, what was proposed in the sentence of its proposal, the document compared with (Posted Instead), the first difference in words, and when it was compared.

The gate counts only decisions whose checks passed, apart from those that only decide whether a person confirms such as the cap, and that a person handled; the columns of the report count every shadow decision of the range, so they may differ from the counts of the gate.

## Rule Register

The filter is the company. The report lists every rule version of the company, by key and version:

| Column | Definition |
|---|---|
| Rule, Rule Key, Version, Title | the version and what it is called |
| Rule State, Rule Mode | its state and mode now |
| Trigger, Action | what starts it and what it does |
| Content Hash | the SHA-256 of its content, in full |
| Created By, Created At | who made the document of the version, and when |
| Released By, Released At | who submitted it, and when, from its Version log |
| Suspended or Retired, Suspended or Retired At, Reason | for a version that is suspended or retired now, the change that brought it there, with its time and the reason given, such as "Replaced by version 2" for a version that a newer release retired |
| Decisions, First Decision, Last Decision | the decisions that rest on the version alone, and the days the first and the last were made |
| Held for Models | how many of them were held because the models of the company had no record for the hit-rate gate yet (`gate_not_met_for_models`, [Model steps](model-steps.md#automatic-execution)) |

The history comes from the Version log of the rule, which records every change of state and mode with the reason given, who made it and when ([Data model](data-model.md#states-and-modes)). The log writes a state or a mode in the language of whoever changed it; the report reads the words of English, of the language of the site and of the reader, and of the languages of the people who changed the rules, back to the state or mode. A decision that rests on several rules counts for none of them.

## Rule Sheet

The rule sheet is the print format Rule Sheet on Automation Rule. A person prints it or saves it as PDF from the print view and files it with the documentation of the procedure. It is laid out for A4 without the theme of the desk and loads nothing from outside. Whoever may print a rule may print its sheet; the method `automatisierungsbote.reports.rule_sheet(rule)` gives the same content to whoever may read the rule.

The sheet holds, in the language of the reader:

- the title, key, version, company, state, mode and content hash;
- **what starts it**: the document type and the event of its trigger;
- **the conditions in words**, group by group: each row as a sentence with the label of the fact, the phrase of its comparison and the values as written in the condition table, a value the fact offers by its label, such as "Direction (deposit or withdrawal) is “Withdrawal” and Description matches the pattern “kontoführung|entgelt”"; the rows of a group must all hold, and one of the groups must hold;
- **what it does**: the action, what it produces in general terms where its pack says so (such as the Bank Entry of a fee with its debit and credit), and each parameter the action declares by its label with its value; the other parameters as JSON;
- **the checks** that apply to the action and those the rule adds, by their titles;
- **the model step**, where the rule has one: the template, its version, the name of its answer, the facts it sends, the answers it allows and the text of its question with each fact as a placeholder, where the template renders one;
- **the history** of the version: its creation, its release, and each change of mode and of state with its reason;
- **the versions of the key**, with their states, modes and shortened hashes;
- the time it was printed and by whom.

## Use of the models

`automatisierungsbote.reports.model_use(company, from_date, to_date)` gives, for whoever may read the decisions of the company, the use of the models by the decisions made in a range of days (the previous and the current month by default), from the readings each decision recorded ([Model steps](model-steps.md#what-is-recorded)), one row per day the decision was made, rule key, version and model:

| Column | Definition |
|---|---|
| Decisions | the decisions of the day and rule version that asked the model |
| Requests | the readings asked of the model, of the model step and of the question that follows it; a reading read again from an earlier call asked nothing and is not counted |
| Requests Without Tokens | the requests whose provider reported no tokens |
| Failed Requests (`requests_failed`) | the requests that gave no valid answer, whether or not the case needed the answer |
| Tokens In, Tokens Out | the tokens of the requests and of the answers as the providers reported them, added up; empty where none reported any, never estimated |
| Seconds | how long the requests took |

The figures are computed by `records.reports.model_use`. It reads at most 10,000 decisions and says when there were more.

## Bounds and empty reports

A report reads at most 10,000 decisions, rules or transfer legs in one run. Beyond that it shows the first ones in its own order and says in its message and in a first row that it is cut; the totals of a cut report are not those of the range, so narrow the filters. In Open Money in Transit the balance in the general ledger and what was posted by hand are always exact sums of the database; the bound applies only to the legs, the latest first. A report with nothing to show is empty.

## For the procedure documentation

German bookkeeping rules (GoBD) ask that a procedure that posts automatically is documented, that its rules are versioned, that each automatic posting can be traced to the rule and version it came from, and that its results are reviewed. With this app a company files:

- **the Rule Register**, as the list of every rule version with its hash, release and end;
- **a rule sheet of each released version**, filed when it is released and again when its mode changes;
- **the monthly list of the automatic postings** (Automatic Postings by Month with List the Postings), reviewed each month, and Open Money in Transit at each month end.

What remains the company's own duty: the documentation of the procedure as a whole (its purpose, who is responsible, the settings and roles, the internal controls and how a review is done), keeping the reviews and their results, the retention of the filed documents and of the books, and the decision which rules may post automatically. The reports show what the app recorded; they do not judge whether a posting is right.
