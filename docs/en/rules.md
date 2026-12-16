# Rule model

[Deutsch](../de/rules.md)

This page describes how the core models a rule, evaluates it and records the result. All of it is pure Python in `automatisierungsbote/core/` and covered by the tests without a bench. How a site stores rules and decisions is described in [Data model](data-model.md), and how the engine evaluates documents with it in [Engine](engine.md).

## Facts

A fact is what is known about a case, such as the amount or the counterparty IBAN of a bank transaction. A fact provider of a pack declares its facts with a key, a type and a label, and returns them by key. The type is one of a closed set:

| Type | Value | Compared |
|---|---|---|
| text | a string | without regard to case, each run of whitespace as one space |
| code | a string, such as an IBAN or a reference | without regard to case and without any whitespace |
| number | a `Decimal`, or an `int` | by its exact value; a float is never a number |
| date | a `datetime.date`, not a datetime | by the day |
| boolean | `True` or `False` | as it is |

A provider leaves out a fact it cannot vouch for: a field the source might not fill is left out when it is empty. It passes `None` only when it knows that the value is empty; a rule that tests such a fact is then false rather than unknown, so it neither waits as a candidate nor sends the case to a person.

## Conditions

The conditions of a rule are groups of rows. The rows of a group are joined by AND, the groups by OR. A row tests one fact with one operator and a value:

| Operator | Value | Types |
|---|---|---|
| `equals` | one value | all |
| `not_equals` | one value; true only for a known value that differs, never for one known to be empty | text, code, number, date |
| `in` | a list of values | text, code, number, date |
| `not_in` | a list of values; true only for a known value that is none of them, never for one known to be empty | text, code, number, date |
| `starts_with`, `ends_with`, `contains` | a string | text, code |
| `regex` | a pattern of the safe subset | text, code |
| `between` | the lowest and the highest value, both included | number, date |
| `greater_than`, `less_than` | one value, strictly | number, date |
| `is_set`, `is_not_set` | none | all |

Conditions are compiled against the fact types that the fact providers declare for the rule's trigger. A fact the trigger does not declare, an operator that does not fit the type, or a value that does not fit the operator is an error when the rule is released, never when a case is evaluated. Evaluating compiled conditions never raises, whatever the facts of a case hold.

## Patterns

A `regex` row uses a safe subset of regular expressions (`core/pattern.py`), matched in time linear in the length of the text, so that no pattern can stop the evaluation:

- literal characters, `.`, `\d \D \w \W \s \S`, and classes such as `[a-z0-9_]` or `[^0-9]`;
- `*`, `+`, `?`, `{n}`, `{n,}` and `{n,m}` after a character, `.` or a class, with n and m at most 50;
- `^` at the start and `$` at the end of an alternative, and `|` between alternatives.

Groups, back references, look-arounds, lazy or possessive quantifiers and flags are refused when the rule is compiled. A pattern has at most 200 characters and at most 400 steps once its repetitions are written out. Matching is a search anywhere in the text unless the pattern is anchored, and it ignores case. A text longer than 10,000 characters is not searched; the row is then unknown.

## Three values

A row is true, false or unknown:

- A row is **unknown** when its fact is missing from the facts of the case, when the value does not have the fact's type, when a text or code fact is an empty string, or when a text is too long to be searched by a pattern. Unknown is never read as "not set": `is_not_set` on a missing fact is unknown, not true.
- A row is **not set** only when the provider passed `None`: then `is_set` is false, `is_not_set` is true, and every other operator is false.
- Otherwise the operator decides between true and false.

Groups and conditions combine the rows:

- A group is false when one of its rows is false, otherwise unknown when one is unknown, otherwise true.
- The conditions are true when one group is true, otherwise unknown when one group is unknown, otherwise false.

A missing fact therefore never makes a positive condition true. Knowing more never turns a true or false result into its opposite; it can only turn an unknown result into true or false.

Unknown conditions are **supported** when one of their unknown groups has more rows that are true than rows that are unknown: more of what that group tests is known to hold than is missing. A group of one row is never supported, and neither is a group that holds only as much as it lacks, such as a direction that is true for every other row beside the unknown fact that tells the case.

## Rule versions

A rule has a stable key, such as `bank.fees`, that it keeps across amendments, and a version from 1 up. Its content is what it does: the trigger, the conditions, the action and its parameters, the checks it adds to those of the action, and the model step if it has one. A model step names a prompt template, its version and the name its answer takes.

- The content has one canonical JSON form: keys sorted, no whitespace, a `Decimal` as its exact value without trailing zeros, dates tagged, floats refused. The order of rows and groups is kept, because it is what the person wrote; the order of the added checks is not, because they all must pass.
- The **hash** of a rule is the SHA-256 of that form. It is the same for the same content, whatever the order of the keys of the parameters.
- A change of the content is a **new version**: an amendment keeps the key and takes the next version. A change of the state or the mode is not a new version, because neither is part of the content.
- Every problem of conditions and of a rule against the registry carries a plain code and what it is about, besides its English message, so that the user interface words it in the language of the user.
- Before release a rule is checked against the registry: its trigger, action, checks and prompt template must be declared, every check must apply to the action, the template must be at the version the rule names, send only facts the trigger declares and declare an answer, a choice from a parameter must find the parameter as a list of values, the answer must take no name of a fact the trigger declares, and the conditions must compile, where they may test the facts the answer adds ([Model steps](model-steps.md)).

## Parameters

The parameters of a rule are a JSON object that its action reads; numbers are read exactly, a number with a fraction as a `Decimal`. An action declares the parameters it takes, each a `Parameter` with its key, its type, an English label and help text, for a text the placeholders it may use, and for a link or links the document type and the filters of the documents it names ([Architecture](architecture.md#the-registry)). The type says how the form of a rule edits it:

| Type | Control | Stored as |
|---|---|---|
| `check` | a check box | `true`; off leaves the parameter out |
| `number` | a field read exactly: digits with at most one decimal point or comma, no thousands separators | written without a fraction, an integer; with one, a `Decimal` |
| `lines` | a text with one entry per line | a list of strings, without empty lines |
| `text` | a text; with placeholders, each `{name}` must be one of them and no other brace may appear | a string |
| `link` | a link field that offers the documents of the parameter's document type that its filters allow | the name of the document, a string |
| `links` | a list to pick several such documents from | a list of their names, each once |

A text may instead use the facts of the trigger of its rule as placeholders (`trigger_facts`), or name one such fact whose values are documents of a type (`fact_document_type`), such as the File of a case. The facts are known only with the rule, so saving the rule checks them against the facts its trigger declares and refuses a placeholder that is no such fact, a fact the trigger lacks or one declared with another document type.

### Link parameters

A link parameter names a document, such as an account, a supplier or an employee; `links` names several. It declares the document type and filters, each a field of the document type, a comparison (`=`, `!=`, `in`, `not in`), the value compared with, and in words what the parameter takes, such as "accounts that are no group". The value may be the company of the rule (`RULE_COMPANY`), so that a parameter takes only the accounts or employees of that company. A document whose type has the field Disabled fits only while it is enabled.

The dialog offers only the documents that fit, with the company of the rule put in, and searches them with the permissions of the person: whoever may not read the document type, such as a manager without a role of the accounts for an account, sees instead a sentence that names the roles that may read it, and the value stays as it is. Whether a document fits is checked again whenever the rule is saved, when it is released, and before its action is executed, by the engine or by a person with Confirm or Change: a document that does not exist under exactly the stored name, is disabled or does not meet a filter is refused with a sentence that names the parameter, the document and what is wrong, for a filter what the parameter takes. When this happens at execution, nothing is executed; the engine leaves the decision as a proposal with the sentence as the reason of its failed execution. A change of state or mode of a released rule does not ask the documents again.

The form of the rule, the rule sheet and a proposal whose action shows the document (`Parameter.reference`) name a document with its title next to its name where its document type has a title, such as an employee as `Erika Example (HR-EMP-00001)`, and only as far as the reader may read it.

The form shows the parameters as a table of their labels and values. On a draft, **Edit Parameters** opens a dialog with a control for each parameter the action declares and, under Other Parameters, a JSON object with everything else the parameters hold, including a value that a control would change, such as a number written as a string; so nothing written by hand is lost. Apply asks the server for the text of the field and sets the field, or shows the problems in the language of the user and changes nothing; the rule is saved as usual and checked as always. An action may suggest values for its link parameters (`Action.suggest_parameters`, from the company and the conditions as the form holds them, such as the accounts of the rule of the tax office): the dialog pre-selects the first suggestion of an empty link, lists the others below it, each with why, and says at the top that the marked fields are suggestions to check; a link that holds a value keeps it. The method is `automatisierungsbote.rules.parameter_suggestions(action, company, conditions)`, for whoever may write or create the company's rules; it saves nothing. A released rule shows the table only. **Show as JSON** shows the field itself.

The text the form writes is the JSON a person would write: keys sorted, two spaces of indentation, one item per line, characters as they are, an empty control left out. It reads back as the same parameters, so a rule that goes through the form unchanged keeps its hash; only a check stored as off is left out. The methods are `automatisierungsbote.rules.parameter_form(action, parameters, company)` and `parameters_from_form(action, values, other, company)` (POST); neither saves anything. The company is the rule's, for the filters of the links.

## A rule from a decision

A decision on which no rule matched is where a rule begins. On such a decision, on one whose document a person posted by hand, and on one of a rule whose action is a fallback, such as a proposal from history, the manager opens with **Create Rule from This Decision** a new draft of an Automation Rule of the decision's company. Nothing is saved until the manager saves the draft, and nothing is released. The draft is prefilled from the facts the decision stored:

- the trigger of the decision, and the mode Shadow;
- conditions with equality on the facts that identify the case and are known for it, as the pack declares them for its trigger (`Identity`): for a bank row the direction and the party type of the counterparty, and the party whose Bank Account carries the counterparty's IBAN or account number ([The party of the counterparty](accounting.md#the-party-of-the-counterparty)), else the counterparty's IBAN, else its creditor id, else the mandate reference, else its name. A rule that tests the party still holds when the party's IBAN changes. The amount, the date and a reference that changes per document are never a condition. The text of the row is only named in a note above the form, for the manager to decide whether words of it identify every such case;
- the action whose form the voucher a person posted for the document has, as the pack's comparer tells it; for the accounting pack, a Payment Entry to the party the master data name for the row's account suggests `bank.party_payment`, any other Payment Entry against one invoice `bank.invoice_payment`, a Bank Entry between the bank account and only the transit, fee, interest or liability accounts of the settings suggests the action that posts it, a Bank Entry between the bank account and one other account without a party suggests `bank.account_posting` to that account, in the direction of the row, unless the account does not fit the action's parameter, and one between the bank account and two or more other accounts without a party suggests `bank.tax_payment`, whose accounts the person then chooses. Otherwise the action stays empty, and the note says so. The parameters stay empty, apart from those the voucher suggests (`registry.Suggestion`), such as that account; a note asks the person to review them and fill in the rest, such as the largest amount;
- a key from the first part of the trigger's name, a readable part of the counterparty's name, else of the action, and the company's suffix, such as `bank.example_customer_gmbh.ext`, with a number when the key is taken; the manager can change it. The title stays empty.

The prefill is computed by a pure function over the stored facts (`records.drafts.draft_rule`). The whitelisted method `automatisierungsbote.decisions.rule_draft(decision)` reads it for the manager with the right to read the decision and to write rules of its company, and changes nothing.

## States and modes

A rule version has a state and a mode. The state says whether it takes part at all; the mode says how far it may go. The roles are names here and are checked against the person elsewhere: `Automatisierungsbote Manager` is the manager, and `Automatisierungsbote` is the acting user of the engine.

| Change | From | To | Who | Reason |
|---|---|---|---|---|
| release | draft | released | manager | not needed |
| discard | draft | retired | manager | not needed |
| suspend | released | suspended | manager or engine | needed |
| resume | suspended | released | manager | needed |
| retire | released or suspended | retired | manager | needed |

A retired version never comes back. The engine may only suspend, after an undo that names the rule wrong.

The modes, from least to most, are off, shadow, proposal and automatic. The manager may change the mode of a draft, released or suspended version, always with a reason, from any mode to any other with one exception: a version reaches automatic only from shadow, only when the hit-rate gate has passed for it, and never as a draft. A version whose action is a fallback (see [Outcomes](#outcomes)) never reaches automatic: the change is refused, as is the release of such a version in automatic, with a sentence that names Proposal and Shadow as its modes, and Change Mode does not offer Automatic for it but says why below the choice. A version whose action posts nothing reaches automatic from shadow without the gate ([Hit-rate gate](#hit-rate-gate)).

The mode is not part of the content, but it decides what the decisions on the version are. So a change of the mode of a released version has its decisions that still wait, those not executed and not handled by a person, of documents first evaluated within the last 60 days, evaluated again in the new mode, in the background; executed decisions are never touched ([Engine](engine.md#after-a-change-of-mode)).

## Outcomes

For one case, the engine evaluates each rule of the trigger and hands the results to `derive_outcome`, with the master switch of the company that says whether automatic execution is allowed at all. Only released rules that are not off take part.

- **certain**: exactly one rule matches on known facts, every check passed, and its model step, if it has one, gave a valid answer.
- **proposal**: a rule matches, but a check failed, a fact it read is unknown, its model step gave no valid answer, or several rules match; or its mode or the master switch caps it.
- **candidate**: no rule matches on known facts, but at least one could: its conditions are unknown and supported by what is known, they are unknown only in the facts its model step answers, or a fact they read is unknown because its provider failed.
- **none**: no rule matches, and none is a candidate.

A rule whose conditions are unknown and not supported is no candidate: too little of what it tests is known to hold, so the case is not worth a look for that rule, only short of a fact that another case needs. When no rule matches, the decision names each such rule with the facts it lacked (`rule_not_evaluated`); beside a rule that matches it is not named, as no rule that could match ever was. Nothing changes for a rule with a model step: it is asked as before, and when its conditions test only what the answer adds, it stays a candidate without an answer.

A rule with a model step yields to every rule without one that matches: it then takes no part, and the reason `model_step_yields` names it. A rule declared a cross-check does not yield when the deterministic rules only propose: it is asked to confirm the proposal ([Model steps](model-steps.md#cross-check-of-a-proposal)).

A pack may declare an action as a fallback (`Action.fallback`), such as one that proposes what was booked before. A rule with such an action yields to every rule with another action that matches or could match, an invalid rule included: it then takes no part, and the reason `fallback_yields` names it. Only when no such rule takes part does a fallback rule take part, as any rule does; two fallback rules that match are several rules that match, so a case never gets two proposals. A fallback rule does not yield to a cross-check. A fallback rule is at best a proposal, in every mode: where it would be certain, it is a proposal with the reason `fallback_proposal_only`, also in shadow, and it never becomes automatic; only a cross-check that confirms its proposal lifts that, in its own mode ([Model steps](model-steps.md#cross-check-of-a-proposal)). A fallback rule that does not match is not named, so a case without a matching fallback rule is decided exactly as without it.

A fallback may **decline** its preview when it has nothing to propose (`Action.declines`), such as the proposal from history for a counterparty without earlier bookings. The case is then decided as if the rule had not matched: it keeps neither the preview nor the checks, ends as no rule applies or as a candidate, and waits for nobody, so the queue of proposals, the proposals of the Bankbote interface and the counts of open proposals leave it out. The decision names the rule with `fallback_declined` and gives the action's reason after it, which the action explains (`Action.explain_decline`), so that the decision says why nothing was found. A test that fails or answers with anything but a reason declines nothing. The proposal from history of the accounting pack is a fallback ([Accounting pack](accounting.md#proposals-from-history)).

The effective mode is the mode of the matching rule; a rule in the mode Shadow is not a matching rule for this purpose: it never changes the verdict, and its result is recorded beside it ([What Shadow means](engine.md#what-shadow-means)), except where no rule in another mode has a result. The master switch caps automatic at proposal, and a case that is not certain is capped at proposal. Only a certain case in the effective mode automatic is executed. In shadow nothing is executed or shown as a proposal, and the class is the one the rule reaches on its own, without the caps of automatic execution: the master switch, and the checks a pack declares as only deciding whether a person confirms (`Check.confirmation_only`, such as the cap of an amount). Such a check that fails in shadow leaves the decision certain and is named with `confirmation_needed`, so that shadow decisions measure whether the rule proposes the right result; in every other mode it makes a proposal like any failed check, and nothing that fails it is executed without a person. A person who confirms the proposal confirms it despite such a check, while every other failed check refuses also the person ([Operation](operation.md#what-a-person-can-always-confirm-and-what-never)). Each verdict names its reasons by code.

## Decision record

A decision is the immutable value of one evaluation of one case. It holds the subject (document type and name), the generation of the evaluation, the outcome, the effective mode and whether it is executed, the rules it rests on with key, version and hash, the facts used, the check results with their reasons, the preview of the action, and for a model step the call as it happened: template and version, model, facts sent, raw answer, the readings, whether the answer was valid, the duration, the kind of the question with its allowed answers and the limits of the call, and the facts a valid answer added.

- Its canonical JSON is what is stored, and its SHA-256 identifies it.
- Its duplicate key `<document type>:<name>:<generation>` allows one decision per subject and generation.
- Facts, previews, the details of reasons and the model call can name people and accounts. They are stored with the decision and never logged: `log_fields()` gives only ids and classes, and the representation of a decision shows the same.

## Hit-rate gate

The gate decides whether a rule version may go from shadow to automatic. It reads plain records of shadow decisions: the subject they belong to (the rule key and hash, and for a model step the template, its version and the set of models, each by title and model id), the time of the decision, whether the checks passed, and whether what the rule would have done agreed with what a person finally did. It counts only records of exactly that subject whose checks passed, apart from the checks that only decide whether a person confirms, and which a person has handled; a change of the rule, the template or the model is another subject and starts from zero. Two rules with the same content, such as the same rule under two keys or in two companies, share the hash but not the key, so each needs its own evidence.

| Parameter | Deterministic rule | Rule with a model step |
|---|---|---|
| decisions at least | 15 | 50 |
| span from the first to the last decision at least | 1 calendar month | 1 calendar month |
| agreement at least | 100 % | 98 % |
| no disagreement among the last | – | 50 |

The parameters can be given as arguments. The verdict names a reason for each condition that is not met, with the counts it rests on.

An action that posts nothing in the books (`Action.posts=False`), such as one that hands a file to another system, is never compared: there is no posting a person's work could agree with, so a rule with it could never pass the gate. Its change from shadow to automatic therefore does not ask the gate; the manager still makes it, with a reason, and the rule acts automatically only while the company allows it (Allow Automatic Execution), as any rule. Change Mode says so below the choice. An action posts unless it says otherwise; of the app's packs only the action of the [delivery pack](delivery.md) posts nothing.

Two declarations of a parameter guard such an action. `Parameter.rule_only` keeps its value to the rule: Change on a decision cannot replace it for one document, and the server refuses it. `Parameter.untested`, for a parameter that names a fact, refuses a rule whose conditions test that fact, because a document that lacks it would match no rule and nobody would see it; with another condition the proposal says what is missing.
