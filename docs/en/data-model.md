# Data model

[Deutsch](../de/data-model.md)

This page describes the DocTypes of the core: what each is for, who may do what with it, how a rule version is released and amended, and what the decision log records. The rule model behind them is described in [Rule model](rules.md).

## The DocTypes

| DocType | German | Kind | What it is for |
|---|---|---|---|
| Automation Rule | Regel | submittable, changes tracked | One version of one rule. |
| Automation Rule Condition | Bedingung | child table of Automation Rule | One row of the conditions of a rule. |
| Automation Decision | Entscheidung | written only by the app, changes tracked | The log of one evaluation of one document. |
| Automation Decision Check | Prüfung | child table of Automation Decision | The result of one check of a decision. |
| Automation Company Settings | Automatisierungs-Einstellungen | one per company, changes tracked | Whether and how the documents of a company are evaluated, and under whose name the app acts. |

The DocTypes belong to the module Automatisierungsbote and are linked in its sidebar and workspace. The app adds no field to a DocType of Frappe or ERPNext.

## Automation Rule

A rule document is one version of one rule, named by its key and version, such as `bank.fees-v2`.

| Field | Meaning |
|---|---|
| Rule Key | the stable key, a plain name such as `bank.fees`; set once and kept by every version |
| Version | the version, from 1 up; set by the app |
| Title, Company | what the rule is called and the company it belongs to; the company is set once |
| Rule State | Draft, Released, Suspended or Retired; changed only by the actions of the rule |
| Rule Mode | Off, Shadow, Proposal or Automatic; chosen when the rule is made, then changed only by the action Change Mode |
| Content Hash | the SHA-256 of the canonical content |
| Reason for the Last Change | the reason given with the last change of state or mode; written only by those changes |
| Trigger | the trigger a pack declares, offered in words, such as When a Bank Transaction is submitted |
| Conditions | the rows of Automation Rule Condition |
| Action, Parameters | the action a pack declares, offered by its title with what it produces, and its parameters as a JSON object; numbers are read exactly; the form edits the parameters the action declares, a link by choosing the document ([Rule model](rules.md#link-parameters)) |
| Additional Checks | the checks the rule depends on, one name per line; the form shows them by title and offers them under Choose Checks. Naming a check adds none, because the checks of the action run in any case: it is a safeguard that keeps the rule from being released, or from working, should the check no longer exist for its action |
| Prompt Template, Template Version, Answer As | the model step, if the rule has one: the template, its version and the name its answer takes |

The content of a rule is its trigger, its conditions, its action with its parameters, its additional checks and its model step. The hash covers exactly the content; the title, the state and the mode are not part of it.

### Conditions

A row of the conditions has a group number, a fact of the trigger, a comparison, a value and a second value. The rows of a group must all hold; one of the groups must hold. The form offers the facts the trigger declares and shows each with its label. **Add Condition** and **Edit Condition** below the table (the latter for the one row ticked) open a dialog with the group, the fact by its label, the comparisons that fit its kind, and a control for the value that follows the fact and the comparison: a choice for a fact with a closed set of values, such as the direction, with its values translated; a link for a fact that names a document, such as the Bank Account; a date field, a number field, or Yes and No for a boolean; boxes to tick or one value per line for is one of and is not one of; a lowest and a highest value for between; and no value for is set and is not set. The comparisons follow the kind of the fact: for a fact with a closed set of values or one that names a document, equals, is not, is one of, is not one of, is set and is not set; for a text, the comparisons of a text; for a number or a date, the ordered ones; for a boolean, equals, is set and is not set. A stored condition with a comparison the dialog no longer offers for its fact keeps it, shows it, and is evaluated as before. Apply writes the row as the table holds it, and saving checks it as always. The table shows a value the fact offers by its label, and a row can still be typed into the table, where a test of presence clears its value.

**Choose from the Rows.** For a fact that its pack declares observed, the dialog shows **Choose from the Rows** below the value of a comparison that takes one value or one per line. It lists the values of the fact on the latest 5,000 submitted documents of the rule's company that the trigger evaluates, each read as the engine reads it: at most 500 values, the most frequent first, each with the number of its rows, the kinds of row seen (for a Bank Transaction its directions), the date of its latest row and, where the rows name one, the counterparty's name as the rows spell it most often. A value the condition holds that the rows lack is listed as in the condition, not seen in the rows. A search narrows the list by what it shows; is one of and is not one of have boxes to tick, the other comparisons one choice, and the values the condition holds are ticked. **Apply** writes the value: for is one of and is not one of the values of the condition that stay ticked, as they were typed, then the other ticked values; for the others the one chosen. The value can still be typed by hand, and saving checks it as always.

Every value is listed in full, whatever the fact: an IBAN, an account number, a creditor id or an event code. Apply sends back the values that are ticked; the server reads the rows again, takes the values it offers that were sent, and returns the value of the condition, so a value the rows do not show and the condition does not hold names nothing. The list has a search that matches any part of a value or of the name shown with it ([Accounting](accounting.md#facts)).

The methods are `observed_values` and `apply_observed` (POST) of `automatisierungsbote.rules`. They answer only a person who may write or create a rule of the company and read the trigger's documents of the company, both judged by a new document of the company so that the User Permissions on Company apply, and refuse anyone else without naming the company; they save nothing.

| Comparison | Value | Second value |
|---|---|---|
| equals, is not, starts with, ends with, contains, greater than, less than | one value | none |
| is one of, is not one of | one value per line | none |
| matches pattern | a pattern of the safe subset ([Rule model](rules.md#patterns)) | none |
| between | the lowest value | the highest value |
| is set, is not set | none | none |

A value is read in the type of its fact: a number with a point or a comma as its decimal separator, such as `12.50` or `12,50`, without thousands separators; a date as `YYYY-MM-DD`; a boolean as yes or no (also true or false, 1 or 0, ja or nein); a text or code as written.

### Saving, releasing and amending

- **Saving a draft** checks it against the facts its trigger declares: a trigger no pack declares, a fact the trigger lacks, a comparison that does not fit the type of the fact, or a value that does not fit is refused with the row it is in. A document a link parameter names must exist, be enabled and meet the filters of its parameter ([Rule model](rules.md#link-parameters)). A draft may still lack conditions, and its action and checks are not yet checked.
- **Releasing** is submitting the draft. Only the role Automatisierungsbote Manager may do it. The release checks the rule against everything the packs declare, as the core does before a release: the trigger, the action, the additional checks and whether they apply to the action, the prompt template at the version the rule names, at least one group of conditions, and once more the documents its link parameters name. A rule with a model step is released only when the settings of its company allow model steps. On release the hash of the content is stored, and the state becomes Released.
- **A released version keeps its content.** No field but the state and the mode can change after the release, and those two change only through the actions of the rule. This holds for the form, for REST, for `frappe.client.set_value` and for Data Import, and for the Administrator too. A released version cannot be cancelled or deleted; it is retired.
- **A change is a new version.** The action New Version makes a draft with the same key, the next version number and the content of the version it starts from. Its mode is that of the version it starts from, except Automatic, which becomes Shadow: a new hash has to pass the hit-rate gate again. A key has at most one draft at a time. When the new version is released, every released or suspended version of the same key is retired in the same transaction, with the reason "Replaced by version n".
- **A draft** can be changed, deleted, or discarded with the action Discard, which retires it.

### States and modes

The actions Suspend, Resume, Retire and Discard change the state, and Change Mode changes the mode, as the tables of the core allow ([Rule model](rules.md#states-and-modes)). Each asks for a reason, except Discard. The reason is written into the field Reason for the Last Change together with the new state or mode, so the history of the rule (its Version log) records every change with its reason, who made it and when; nobody can change the field otherwise, and nobody but the Administrator can delete an entry of the history. The reason is also shown in the timeline of the rule. A rule reaches Automatic only from Shadow, only when it is released or suspended, and only when the hit-rate gate passes for it; the action Hit-Rate Gate shows the verdict with the reasons for each condition not met.

## Automation Decision

A decision is the log of one evaluation of one document, as the core decides it ([Rule model](rules.md#decision-record)), and of what a person did with it afterwards.

| Fields | What they record |
|---|---|
| Document Type, Document, Company, Evaluation | the document the decision is about, its company, and the count of the evaluation |
| Origin | Rule when the rules decided, through the engine; Person when a person did it by hand and the app recorded it ([Decisions by hand](#decisions-by-hand)) |
| Outcome, Effective Mode, Executed | the class of the case, the mode it was decided in, and whether its action was executed |
| Rule, Rule Key, Version, Content Hash | the rule version the decision rests on, when it rests on exactly one |
| Result Type, Result Document | the document the executed action created |
| Facts Used, Check Results, Preview, Reasons | the facts, the result of each check with its reason code and detail, what the action would do, and the reasons of the outcome |
| Prompt Template, Template Version, Model, Model Answer, Duration in Milliseconds, Facts Sent, Raw Answer | the model call, for a rule with a model step: the template and its version, the model by title and model id (both, joined by ` + `, with a second model), whether the answer was valid, the duration, the facts sent and the raw answer as it came ([Model steps](model-steps.md#what-is-recorded)). The canonical form also lists every reading with its model, duration, validity or reason, raw answer and repairs, and the form shows them as a table |
| Handling, Reviewed By, Reviewed At, Own Values, Reason for the Review | whether a person confirmed, changed or rejected the decision, who and when, the values the person chose, and the reason of a rejection; for a confirmation or a change, what the person confirmed despite and what the confirmation created, as JSON: `{"despite": [{"check", "code", "detail", "text"}], "remedied": [{"check", "doctype", "name"}]}`, the text being the sentence the person read |
| Undone By, Undone At, Reason for the Undo | who took an executed decision back, when and why; for a decision by hand, who undid its voucher where it was posted |
| Shadow Agreement, Compared At, Basis of the Comparison, Compared Document Type, Compared Document | for a decision in shadow, whether what the rule would have done agreed with what was done, when that was found, on what basis and against which document; for a decision of an action that works on a draft, the draft it waits for until a person submits, deletes or cancels it, and then the same comparison ([Drafts](#drafts)) |
| Canonical Form, Digest | the decision as the core made it, as canonical JSON with every rule it rests on, and its SHA-256 |

A decision that rests on several rules, because several match or several could, links none of them; its canonical form holds every one with its key, version and hash.

### Nobody can edit the decision log

The decision log is the record of what the app decided and why. So that it can be relied on, only the app's own code writes it:

- A decision is made and changed only inside a guard of the app. Every other insert or save is refused, whoever makes it and however: in the desk, through REST, with `frappe.client.set_value` or with Data Import, the Administrator and the System Manager included. No role has the right to create, write or delete a decision.
- There is one decision per document and evaluation. A unique index of the database holds it, so a second decision for the same evaluation is refused even when two connections write it at the same moment.
- A decision is not deleted while the document it is about or the document it created exists. Frappe in turn refuses to delete those documents while a decision links them.
- The changes the app makes to a decision, such as a person's confirmation or an undo, are recorded in its history.
- The canonical form and the digest are written when the decision is made and never again, not even by the app.

Removing the app drops its tables, decisions included; the guard does not stand in the way of that.

### Verifying a decision

The button Verify on a decision, open to everyone who may read it, checks the decision against its canonical form: the digest must be the SHA-256 of the canonical form, and every field the decision was made with (its origin, document, evaluation, outcome, mode, rule, facts, checks, preview, reasons and model call) must say what the canonical form says. Each field that differs is named. What happened to the decision later, such as an execution, a review, an undo or a shadow comparison, is not part of the canonical form and is not checked against it.

### Shadow comparison

A decision made in the mode Shadow says what the rule would have done, without doing it. Whether that agreed with what was done instead is recorded once on the decision: Unknown until it is compared, then Agreed or Disagreed, with the time, a reason code as the basis of the comparison, and the document it was compared with. The comparison is recorded only by the code of the app, the engine and the packs; there is no button for it and no method of the desk or of REST. Only a shadow decision that was not executed is compared. The same comparison a second time changes nothing; another result is refused unless the compared document has since been cancelled or deleted, which allows a new comparison. The compared document is named, not linked, so that it can be deleted as usual.

Where another rule decides the case, the result of a rule in Shadow is a decision of its own whose subject is the decision of the case (Document Type Automation Decision), so that it never counts as a decision about the document; the comparison reads the document of that decision. The hit-rate gate counts only shadow decisions that are Agreed or Disagreed and whose checks passed, apart from the checks that only decide whether a person confirms (`Check.confirmation_only`); a decision that is still Unknown is not counted.

### Drafts

An action that works on a draft makes a document that is not submitted yet, which is the proposal itself ([Engine](engine.md#draft-actions)). The decision records it without a field of its own: while it waits for the draft, the decision is a proposal that is not executed, reviewed or compared, and Compared Document Type and Compared Document name the draft, as a name and not as a link, so that a person can delete the draft. A comment on the draft names the decision with a link. At most one decision of a document names a draft: a newer decision takes it over, and a draft left behind stays with the decision that named it last.

What the decision records once the draft is settled:

- **Submitted:** executed, with the submitted document as Result Document; reviewed as Confirmed by the person who submitted it when the draft agrees with the proposal, and as Changed when it does not, with the fields that differ as Own Values (`{"differences": [{"field", "proposed", "submitted"}]}`, which the form lists); and the comparison, Agreed or Disagreed with its basis and the submitted document as the compared document. Confirm submits an untouched draft as it stands and records the same result; a draft a person changed is submitted from the draft itself, and Change is refused for the action.
- **Deleted or cancelled:** reviewed as Rejected by the acting user with the reason "The draft ... was deleted." or "... was cancelled.", the comparison Disagreed with the basis `draft_deleted` or `draft_cancelled`, and no document named.
- **Rejected by a person, or the case handled by hand or no longer proposed:** a draft nobody changed is discarded and no longer named; any other draft stays, and the decision keeps naming it.

The hit-rate gate counts the decisions of a draft action that were compared, as it counts shadow decisions.

### Decisions by hand

A decision by hand records that a person posted or assigned a voucher for a document by hand, outside the rules. The app records it when the reconciliation workbench of Bankbote asks it to ([Interface for the Bankbote reconciliation workbench](bankbote-interface.md#record_manualbank_transaction-result-shown)); there is no button for it in the desk. It is one more entry of the same log, under the same guard:

- Its origin is Person. It rests on no rule, ran no check and asked no model: its outcome is None, its effective mode Off, its rule fields and check results are empty, and its first reason is `recorded_by_hand`, followed by `fact_provider_failed` for a fact provider that could not be read.
- It is the next generation of its document. Its facts are those of the document as the triggers of its type declare them, read when it is recorded. Its preview holds the voucher (`result`, with its document type and name) and what the person was shown (`shown`: the candidates with rank, kind, document and reasons, the index of the chosen one or the indexes of several chosen ones, and the digest of the preview the person saw).
- It is stored as executed, with the voucher as Result Type and Result Document, and with the person and the time as Reviewed By and Reviewed At; Handling stays empty. The voucher, when it is a Journal Entry or Payment Entry, links it in its field Automation Decision like a voucher the app posted.
- Its canonical form holds its origin, the voucher and what was shown, so that Verify checks them like the fields of any other decision. A decision of a rule has no origin in its canonical form, which therefore reads as it always has; a decision without a stored origin is one of a rule.
- Because it is the latest generation and executed, it supersedes an open proposal of the document in the same step: that proposal can no longer be confirmed or changed, and its form shows Done by Hand with a link to the decision by hand. The engine and its sweep do not evaluate the document again while the decision by hand stands, and nothing more is executed for it.
- The same voucher for the same document is recorded once: asking again returns the decision that records it. Another voucher for the same document, such as the second of a row reconciled in two steps, is a new decision.
- It is not undone through the app: Undo refuses it, and its voucher is cancelled or unreconciled where it was posted. The workbench then tells the app ([`record_undo`](bankbote-interface.md#record_undobank_transaction-result-reason)), which checks that the voucher is cancelled or off the row and records on the decision by hand who undid it, when and why, in Undone By, Undone At and Reason for the Undo, as Undo does for a decision of a rule. Its canonical form and digest stay as they were made. It then reads Done by Hand, Undone, no longer counts as executed for the document, and the document is open for the engine again: the sweep schedules its next evaluation, and Evaluate Again is allowed ([Engine](engine.md#the-sweep)). A proposal it superseded stays superseded.
- It is not counted as a posting of the app in the report Automatic Postings by Month ([Reports](reports.md)), undone or not.

## Automation Company Settings

One document per company, named by the company.

| Field | Meaning |
|---|---|
| Evaluate Documents | whether the documents of the company are evaluated at all |
| Evaluate From | documents dated before this day are not evaluated |
| Allow Automatic Execution | the master switch: while it is off, every rule of the company goes at most as far as a proposal |
| Acting User | the user under whose name the app creates documents; the field offers only the users who may act |
| Remind of Overdue Invoices, Remind Invoices Due On or After | whether overdue Sales Invoices of the company are cases of the receivables pack, and from which due date on; the day is filled with the day the pack is switched on ([Receivables pack](receivables.md#switching-it-on)) |
| Allow Model Steps, Model | whether rules with a model step may be released, and the Flow Model they use, picked from the list of the site's models |
| Second Model | optional: a second Flow Model that is asked every reading as well, so that an answer counts only when both models agree; empty means one model ([Model steps](model-steps.md#readings-and-a-second-model)) |
| Cross-check E-Invoices | off by default: whether the page of a PDF that carries its e-invoice is read as well and compared with the e-invoice, which stays the data ([Documents pack](documents.md#cross-checking-e-invoices)) |
| Model Setup | optional, JSON: per model question the own instructions of the operator and whether they add to or replace the built-in guidance, the deviations from the defaults of its blocks, and a version that the server counts when the setup changes; edited with Edit Model Setup, which only whoever may change the settings can use ([Model steps](model-steps.md#the-context-of-a-question)) |
| Further Names on Documents | optional: names incoming documents print for the company besides its own, one per line, such as the name of the owner ([Documents pack](documents.md#further-names-of-the-company)) |

Evaluating documents needs an acting user and the day from which documents are evaluated. The acting user is an enabled system user with the role Automatisierungsbote; the Administrator and the Guest are refused. The acting user is checked again each time the app acts, so a user who was disabled or lost the role since the settings were saved no longer acts. The acting user must also be able to read the default payable and receivable accounts of the company: ERPNext checks that permission of the session user when the engine reads the account of a party, also where the app asks it to ignore permissions. The settings refuse a user who cannot, with a message that names the account and the company; the usual causes are a missing role such as Accounts User, or User Permissions that restrict the user to other companies, which need a User Permission for this company too or no restriction. Permissions change after the settings were saved, so the form of the settings says it above the fields whenever the acting user can no longer read them, and the health of the engine names the company (`accounts_unreadable`).

The model, and the second model, is a Flow Model of Frappe's Flow module that is enabled and not meant for embeddings; the second must be another one than the first, and needs the first. The fields Model and Second Model list these as soon as it is shown, on a new document as well; when the site has none, its description says so. On a site whose Frappe has no Flow module, the app installs and works as before, but model steps cannot be allowed and no model can be chosen.

## Who may do what

| Role | Automation Rule | Automation Decision | Automation Company Settings |
|---|---|---|---|
| Automatisierungsbote Manager | read, create, write and delete drafts, release, change state and mode, make a new version | read; confirm, change, reject and undo | read, create, write |
| Automatisierungsbote Reviewer | read, report, export, print; save a draft, which it cannot change afterwards | read, report, export, print; confirm, change, reject and undo | read, report, print |
| Automatisierungsbote | read; suspend | read | read |
| Accounts Manager | read, report, export, print | read, report, export, print | – |
| Accounts User | read, print | read, print | – |
| Auditor | read, report, export, print | read, report, export, print | – |
| System Manager | read, report, export, print | read, report, export, print | read |

The reviewer reads the Bank Posting Settings as Accounts User does and changes nothing there; the manager keeps them. Nobody cancels or amends a rule through Frappe's own buttons, imports rules or decisions, or creates, writes or deletes a decision. A decision by hand is recorded for whoever may read and write the Bank Transaction and read the voucher, without a role of Automatisierungsbote; the provider for Bankbote checks these rights and records it through the app's own code ([Interface for the Bankbote reconciliation workbench](bankbote-interface.md)).

Where User Permissions on Company restrict a user to some companies, the methods of the app apply them as Frappe applies them to a document of the company, and answer for another company what they answer for a decision, a document or a company that does not exist. Confirm, Change, Reject and Undo handle only a decision the person may read; this is judged for the person asking, before anything runs as the acting user. Evaluate Again takes only a document the person may read, or, for a person whose roles do not read its document type, one the User Permissions allow. Sweep now and the retry of the model provider take only a company whose settings the manager may read, and the health refuses any other company and, without a company, covers only those. The form of a rule offers model steps only for a company whose rules the person may read, and applying the controls of the parameters, like loading the starter rules of the accounting pack, refuses a company the person may not work with. A later decision that supersedes one is named, on the form, in the list and in the refusal of Confirm, only to a reader who may read it; any other reader is told that a later evaluation supersedes the decision. The review form of an upload is filled only from a decision the person may read. For a user without such a restriction, and for the Administrator, nothing changes. The refusal of a further name of a company that is the name of another company names that company only to a person the User Permissions do not keep from it. A decision the person may not read, and its document, are not locked.
