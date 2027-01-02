# Model steps

[Deutsch](../de/model-steps.md)

This page describes the model step of a rule: the one bounded question a rule may ask a language model, how the answer is read and what limits its call, what is sent and recorded, when a rule with a model step may run automatically, how the models are configured through Frappe's Flow module, how the operator sets the context of a question, and how a pack adds a prompt template. The question and the reading of its answer are pure Python in `automatisierungsbote/core/questions.py`; the evaluation is in `core/evaluation.py`; the one module that talks to Frappe's Flow module is `automatisierungsbote/flow_adapter.py`.

## What a rule may ask

A rule has at most one model step: a prompt template of a pack, the version of the template, and the name its answer takes (Answer As). The template declares which of four kinds of question it asks, and with it the only answers it accepts:

| Kind | Declaration | A valid answer | The facts it adds |
|---|---|---|---|
| choice | `Choice(parameter=...)` or `Choice(fact=...)` | exactly one of the allowed values, which a parameter of the rule or a fact of the case gives as a list of texts, such as the account roles a rule allows or the numbers of the open invoices | `<answer as>`, of the type code |
| classification | `Classification(labels)` | exactly one of the labels the template declares, each a plain name | `<answer as>`, of the type code |
| extraction | `Extraction(fields)` | the fields the template declares, each `Field(name, type, required, ...)` of a fact type with its bounds: a text or code at most `max_length` characters, a number between `minimum` and `maximum` with at most `places` decimal places, a date between `earliest` and `latest`, a boolean | `<answer as>.<field>` for each field given, of the field's type |
| record | `Record(fields)` | a tree of the fields of an extraction, nested objects `Group(name, fields)` and lists of objects `Many(name, fields, max_items, min_items)`, at most 4 levels deep and 400 members in all, a list at most 500 entries; for an answer too large for a schema | `<answer as>.<path>` for each value given outside a list, of the field's type, such as `invoice.seller.name`, and `<answer as>.<path>` for each list, as the list of its entries read, which conditions cannot test |

A choice may also prove its answer from the text that was sent, see [Evidence](#evidence-for-a-choice), and a template may send the pages of a document as images, see [Images](#images).

The facts a valid answer adds can be used like any other fact: by the conditions of the rule, by its action, which also gets the name of the answer under `rule` in its parameters as `answer_as`, and by the checks. An answer never widens what the rule may do: it only selects within what the rule, its conditions and its checks allow, and the checks run on the preview built with it as on any other.

The release of a rule with a model step checks, besides the template and its version: that the template declares an answer, that a choice from a parameter finds the parameter as a list of distinct texts, and that the answer takes no name of a fact the trigger declares. Its conditions may test the facts the answer adds.

## How an answer is read

The model is asked to answer with one JSON object and nothing else. A choice, a classification and an extraction are asked as a JSON schema where the model takes one. A record is never asked as a schema, because a provider refuses a large schema as a grammar: its instructions list every key with its type and bounds and show the shape as an example, and the answer is checked strictly after reading. The answer is read strictly:

- The whole text is the object; text before or after it makes it no valid answer. A single fenced code block around the whole object is taken off.
- A key that comes twice, `NaN` or `Infinity` make it no valid answer; numbers are read as exact decimals, never as floats.
- A choice or a classification is the object `{"answer": "<value>"}`: no other key, and the value exactly one of the allowed values, with the same case and without added spaces.
- A record has no key it does not declare, at any level, and every value given has its type and bounds as in an extraction. A key that is absent, `null` or a blank string is empty: a field adds no fact then, a list is empty, an object holds only empty values. A field that is required must not be empty, a list that declares `min_items` needs that many entries, and a record in which nothing is given is no answer. The problem names the place, such as `field_missing.seller.name`, `field_invalid.lines.2.net` or `field_out_of_bounds.lines`, where the entries of a list count from 0.
- A record can be declared tolerant, `Record(fields, tolerant=True)`; it is off unless declared, and a tolerant record repairs exactly five things, each recorded: closing braces or brackets that follow a complete JSON answer, with nothing else after it but blanks, are dropped (`surplus_closing`); an unknown key is dropped (`dropped_key.<path>`); a JSON number given for a text or code field is taken as its exact text (`number_as_text.<path>`; a boolean is not); a value outside the `values` of a closed text or code field, a list of allowed texts that `Field(..., values=...)` declares, is empty (`outside_list.<path>`), and a value that matches one of them without regard to case takes the declared spelling; a placeholder (`null`, `n/a`, `-`, `--`, `not given`, `not printed`, `nicht angegeben`, without regard to case) for a value is empty (`placeholder.<path>`). Text is also stripped of surrounding spaces. A text field declared `lenient` (`Field(..., lenient=True)`), for a hint whose tail may be lost, also takes a list of texts or numbers joined with commas (`list_as_text.<path>`) and is cut to its `max_length` (`cut.<path>`); any other field stays strict in both. Words that can be real values, such as `none`, `unknown` or `na`, are never taken for a placeholder. Everything else stays strict: the structure, a list where an object is declared, types, bounds, and required values, which a repair that emptied them still leaves missing. A tolerant record adds the fact `<answer as>.repairs`, a number conditions can test, so that a rule can hold an answer that needed too many repairs, and the fact `<answer as>.repaired`, the list of the repairs with their paths, which the decision records with the other facts of the answer. The names `repairs` and `repaired` are kept for it at the top level. Where the option is off, a closed field is exact and any value outside it is `field_out_of_bounds.<path>`.
- An extraction has no key it does not declare; every required field is given; a field that is optional may be missing or `null` and then adds no fact. A text or code is a string that is not blank and not longer than its bound; a number is a JSON number within its bounds and places, not a string; a date is a string `YYYY-MM-DD` within its bounds; a boolean is `true` or `false`.

Anything else is no valid answer, and the decision names the problem (such as `answer_not_allowed` or `field_out_of_bounds.amount`) in the detail of the reason `model_answer_invalid`. An answer that does not read at all (`answer_not_json`, `answer_not_an_object`, `answer_not_exact`) is asked once more, the same request, in the same evaluation: the call records both attempts, the first with its reason, each with its tokens and duration (the use of the models counts both), and only a second answer that does not read either leaves the reading as before. An answer that reads and is refused, one that was cut off, a failure of the provider, and a reading read again from an earlier call are not asked again; an earlier call is read again from the last attempt of a reading.

## Evidence for a choice

A choice is declared with evidence, `Choice(fact=..., evidence=Evidence(sources=(...), none=(...)))`. `sources` names the facts of the template, at least one and at most 20, whose text the answer may quote; each must be a fact the template sends, or the template is refused. `none` lists the values of the choice that mean "none of them" and need no evidence, such as `"none"`; it may be empty, and then every value needs evidence.

The question asks for the object `{"answer": "<value>", "evidence": {"source": "<fact>", "quote": "<text>"}}`; for a value of `none` the key `evidence` is `null` or absent. The answer is read with these rules, in this order, and each failure is no valid answer, named in the detail of the reason `model_answer_invalid`:

- no other key than `answer` and `evidence`, and the value as for any choice (`answer_keys`, `answer_not_allowed`);
- a value of `none` with an evidence that is not `null`: `evidence_unexpected`; any other value without evidence: `evidence_missing`;
- evidence that is not an object with exactly the keys `source` and `quote`, both texts, or a quote that has fewer than 3 or more than 200 characters after its whitespace is collapsed: `evidence_invalid`;
- a source that is not one of `sources`: `evidence_source_not_allowed`;
- a quote that is not literally contained in the source fact as it was sent: `evidence_not_found`.

The comparison is exact. The only thing that is normalised is whitespace: in the quote and in the text of the fact, every run of whitespace characters (spaces, tabs, line breaks, non-breaking spaces) becomes one space and the ends are stripped, and the collapsed quote must then be a substring of the collapsed text. Case, letters with accents, hyphens and other punctuation, and the order of the words are not normalised, so `re-2026-0042` does not find `RE-2026-0042`. The fact is the one the template sent, after its redaction; a fact that was not sent, or whose value is no text (a number, a date, a list), has no quote in it, so a quote copied from a field the template did not send fails with `evidence_not_found`.

A valid answer adds, besides `<answer as>`, the facts `<answer as>.evidence_source` (code) and `<answer as>.evidence_quote` (text, the collapsed quote), which conditions and the record of the decision can use; none adds none. The question records the declaration (`evidence`: the sources, the none values and the quote limit of 200). The structured output asks for the evidence as an object that may be `null`.

## Images

A template sends the pages of a document with its text by declaring `images=function`, where the function receives the facts the template sends, after its redaction, and returns up to 40 `Image(page, media_type, data)`: the page number from 1 (each page once), the media type `image/png`, `image/jpeg` or `image/webp`, and at most 10 MiB of bytes. A function that fails or returns anything else makes the question impossible, with the reason `model_prompt_failed` and the detail `images`; nothing is asked.

The adapter puts the prompt and then the images, in the order given, into the user message as image parts, and the instructions say how many pages follow. The decision records for each image its page, its media type and the SHA-256 of its bytes (`question.images`), never the bytes. An answer never changes what is sent: the images are what the template declared for the facts of the case.

A model whose entry in the library says it takes no images is not called and gives the reason `model_images_unsupported`; a model the library has no entry for (a new model, one hosted by the operator, an alias of a gateway), or whose entry does not say, is sent the images, as the operator who set it up expects, and a provider that refuses them gives `model_provider_error`. The pages reading never falls back to text: where no images can be sent, it is no reading, with its reason, and the document is not settled.

## Limits of a call

A template declares the limits of its call: `max_tokens`, the output tokens the model may answer with, 512 unless the template declares another number, and `timeout_seconds`, the time the model may take, 30 seconds unless declared. For a model that reasons before it answers, the output tokens include its reasoning, and where the reasoning cannot be switched off a template gives it room with a higher limit. The core refuses a template whose limits are not whole numbers from 1 up to 64000 tokens and 900 seconds, as it refuses any other invalid declaration. A raw answer to a record is read up to 400000 characters, any other up to 20000. The call runs inside the evaluation job, so the job's queue must allow it that long: a template that declares a longer call than the timeout of the queue the job runs in (Frappe's `default` queue stops a job after 300 seconds unless the site's `workers` setting says otherwise) loses the call when the queue stops the job.

An answer is not read at all, and is no answer, when:

- the service reports that it stopped at the length limit, which the library Frappe calls models with gives as the finish reason `length` of the answer, whatever the service itself calls it: the reason `model_answer_truncated`, also when what came back happens to read as an answer;
- it came after the time limit, whether the library stopped the call or the answer came late anyway: the reason `model_timeout`.

The decision keeps the text that came back in either case, as the raw answer.

## When the model is asked

In the evaluation job, after the conditions of every released rule:

- A rule with a model step yields to every rule without one whose conditions match: it takes no part in the case, and the decision names it with the reason `model_step_yields`. So a rule with a model step is a fallback for what no deterministic rule takes. A rule declared a cross-check does not yield when the deterministic rules only propose; see [Cross-check of a proposal](#cross-check-of-a-proposal).
- The model is asked for exactly one rule with a model step: the one whose conditions match on known facts, or, when none matches, the one whose conditions are unknown only because they test the facts its answer adds. Rules that wait for the same answer, with one template, version and name for it, are asked as one question ([Rules that wait for one answer](engine.md#rules-that-wait-for-one-answer)). It is never asked for a rule that does not match, when several rules with different model steps match, or again for one decision: it is asked once for each reading and each model ([Readings and a second model](#readings-and-a-second-model)). A job for an evaluation that has a decision already records nothing and asks nothing.
- It is not asked when the settings of the company do not allow model steps, nor while a fact the template requires is unknown or empty.
- It is asked in the mode Shadow too, because shadow decisions measure what a rule with its model step would do; there the question is asked for every case that waits for a person, and the result is recorded beside the decision of the case ([What Shadow means](engine.md#what-shadow-means)).

With a valid answer the conditions of a rule that test the answer are evaluated again; then the action builds its preview and the checks run. Without a valid answer the case is at most a proposal with the reason, or a candidate when the conditions test the answer.

## Cross-check of a proposal

A rule with a model step yields to a deterministic rule that matches, so on its own it would never be asked about a case the deterministic rules already propose something for. A rule can instead be declared a **cross-check**: it is asked when the result of the deterministic rules for the case is a proposal, and confirms it when its settled answer leads to the same booking.

**Declaring it.** The parameters of the rule hold `"cross_check": true`, next to the parameters of its action (Parameters, or Edit Parameters under Other Parameters). It needs no field of its own; it is part of the content of the version, so a change is a new version, and it is not handed to the action. Only a rule with a model step can be a cross-check, the value is true or the parameter is absent, and the trigger must have a comparer that can tell whether two previews book the same (`Comparer.same_booking`; the comparer of the accounting pack can); otherwise the rule is refused when it is saved or released. The form and the rule sheet say that the rule is a cross-check.

**How it is asked.** See the [order of evaluation](engine.md#the-order-of-evaluation-with-a-cross-check). At most one cross-check is asked for a case, and never for a case a deterministic rule executes or leaves to several rules. The fact providers that take a proposal (`FactProvider.with_proposal`) give their facts again with it: for a bank row the proposal of the rules is the last candidate (`rule_engine_proposal`) of the list the question sends ([Accounting pack](accounting.md#candidates-for-a-model-step)).

**What confirms.** The answer must be settled, and the preview that the action of the cross-check rule builds from it must book what the proposal books. For the action `bank.candidate_choice` that is the case when the answer names the proposal candidate itself, or a candidate whose booking is the same in substance as the proposal's: a payment of an invoice and a payment to its party that allocates exactly to that invoice are the same booking, accounts, amounts, party, allocations and posting date being equal. None, another candidate, an answer that is no answer and a model that is not asked do not confirm. A fact tells a condition whether the answer confirmed, `<answer as>.confirms_proposal`.

**What follows.** Confirmed, the case is handled in the mode of the cross-check rule: Automatic executes the proposal (every check of the proposal must pass, and the execution-time gate of the cross-check rule must be met, otherwise the case is decided as Shadow); Shadow leaves the proposal as it is and records the result of the cross-check rule beside it, which the shadow comparison measures and the gate of the cross-check rule counts, per rule version, template version and set of models ([What Shadow means](engine.md#what-shadow-means)); Proposal leaves the proposal a proposal, marked `proposal_confirmed`. Not confirmed, the proposal stays as it was with the reason `cross_check_not_confirmed` and why. While a cross-check is measured in Shadow nobody loses a proposal: its answer is recorded beside the proposal, whether it would have confirmed it or not.

## Facts derived from an answer

A template can declare facts that follow from its settled answer and the facts of the case (`PromptTemplate.derives`, with the function `derive(facts, answer_as)` that returns their values), such as what the chosen candidate of a bank row books. They are facts of the answer like `<answer as>.evidence_source`: a condition of a rule with the template's model step may test them, the rule waits for them as for the answer, and the decision records them with the other facts. The function receives the facts of the case with the facts of the answer, reads nothing else and returns only the facts it declares. A function that fails, returns no mapping or a value without a canonical form leaves its facts unknown, and a rule that tests them is at most a proposal. A derived fact has the name of no fact the trigger declares. The accounting pack derives the facts of its classes of choices this way ([Classes of a choice](accounting.md#classes-of-a-choice)).

## Readings and a second model

A template declares its readings: named variants of its request, at most four. The question of a bank row has one, a text reading, which is what a template without a declaration has; a question about a document has a text reading and a reading of the page images. The engine asks every reading of the first model and, when the settings of the company name a Second Model, of the second as well, one call after the other. The readings are independent: no answer enters the request of another, and all of them send the same facts.

A template declares them with `readings=(Reading("text"), Reading("image", render_pages, images=True))`: a plain name, optionally its own `render(facts)` for the request, and `images=True` for a reading whose request carries the images of the template (`images=` of the template); a text reading carries none. A template with images and no declared readings sends them in its one reading. A reading may instead carry images of its own (`images=function`, called with the facts that are sent as the template's is), such as the same pages rendered at another size, and a failure of them names the reading (`model_prompt_failed`, `images.<reading>`). `when=function(facts, models)` says whether a reading is asked for the facts that are sent and the number of models the company names; without it a reading is always asked. Only the readings whose condition holds are asked, recorded and settled, of every model; where none holds, or a condition fails, nothing is asked (`model_prompt_failed`, `readings`). A change of the readings is a change of what is asked, so it is a new version of the template. `core_fields=(...)` names, for an extraction or a record, the fields that count for the agreement below; a difference in another field does not unsettle the answer. `ignored_fields=(...)` names fields that do not count, where `*` stands for the index of a list entry (`("tax_reason", "lines.*.reason")`), for an explanation in free words that two models never write alike; the settled answer takes such a field from the reading named first, that is from the first model. `comparable=function(given, sent)` brings the valid readings to the form they are compared in before they are settled, and returns them in the same order, such as two words that lead to the same booking; what each reading gave is recorded as it was. None of these changes what is asked.

An answer is **settled** when every reading of every model gave a valid answer and no two of them contradict each other:

| Models | Readings | Settled when |
|---|---|---|
| one | one | the answer is valid (and, for a choice with evidence, the quote is found) |
| one | several | the readings do not contradict each other in a field that counts |
| two | one or several | the same, across all readings of both models: two models choosing among candidates must choose the same one |

How two answers are compared is a property of the kind of the answer: a choice and a classification agree when they give the same value; an extraction and a record are compared by field, and a field one reading leaves empty does not contradict a value another gives, while two different values do. Lists are compared entry by entry in the order given, and two lists of different lengths contradict each other unless one of them is empty. The settled answer takes for each field the first value any reading gives.

Otherwise the case is at most a proposal. A reading that is no answer gives its own reason (`model_answer_invalid`, `model_timeout` and so on, with the name of the reading as the detail where there are several), and the asking stops there. Readings that contradict each other give `readings_disagree`; its detail names the readings, such as `text vs image`, or with two models `text#1 vs text#2`, and the fields where they differ.

## A question that follows a question

A rule has one model step, but a case may need two questions in sequence: the structure of a document, then the account of each of its lines. The second is asked on facts that only the first settles, so a template can name it as its follow-up (`PromptTemplate.then`, a `Then`): its template and the name its answer takes, the facts it adds and two functions.

- `prepare(facts, given)` is the stage between the questions. It receives the facts of the case with those of the settled answer and what each reading gave (`readings.Given`), and returns a `Stage`: the facts to add, a state that only `conclude` gets back, and whether the follow-up is asked at all. A stage that fails, or gives facts the follow-up does not declare, leaves them unknown.
- `conclude(state, answer)` receives that state and the facts of the settled answer of the follow-up, or none where it was not asked or gave none, and returns the facts that depend on it.

The follow-up is asked as every question is: every reading of it of every model of the company, each on its own, strictly read, settled by the readings of the second template (`core_fields` included), recorded as it happened. It is asked only when the first answer is settled and only when the stage says so. It has no follow-up of its own, and it is the follow-up of one template only. A rule whose model step is the first template tests the facts of both answers, those the stage adds and those `conclude` adds; the follow-up's answer takes a name other than the one of the step, and every fact `Then` declares is typed, so the conditions of a rule are checked against them as against any fact. The registry refuses a follow-up template that is not declared, is at another version than the one the question was built for, or whose facts a fact provider declares too.

**Skipping the first question.** A template with a follow-up may declare `skip(facts)`: where it says true for the facts of a case, the first question is not asked because what it would give is known otherwise (a document that is an e-invoice and nothing else), the stage receives no reading, and the follow-up is asked as before. The call of the decision then has no reading of its own, and a template without a follow-up cannot be skipped.

**An optional first question.** A template with a follow-up may declare `optional(facts)`: where it says true for the facts of a case, the first question is asked, but the follow-up has what it needs without its answer and the readings only add to it (the page of a document whose e-invoice is the data, [Documents pack](documents.md#cross-checking-e-invoices)). Where the question cannot be made, a model fails or gives no valid answer, or the readings do not settle, the case does not end with that reason: the stage receives the valid readings there are, the follow-up is asked as before, and the call records every reading as it happened. The failure stays visible: the reason the question would have had, `<code>: <detail>`, is the fact `<answer as>.unanswered` the stage and the decision get, and the detail of the reason `model_optional_failed` of the decision. That reason takes nothing away from the answer and never makes the case wait for the provider, but the health of the engine counts it among the failures and names a failure of the provider in it as its latest one ([Engine](engine.md#operation)), and the use of the models counts the reading as a failed request ([Reports](reports.md#use-of-the-models)). A test that fails or says anything but true leaves the question as necessary as any other, and a template without a follow-up cannot be optional.

**What is recorded.** The model call of the decision is the first question's, with the follow-up call beside it (`then` in the canonical form of the model call, only where there is one; the form of a call without one is as it was). It holds the follow-up's template and version, the facts it sent, the readings and the facts of its answer. The call is a valid answer only when the follow-up is too, or was not asked; a follow-up that gives no answer leaves the facts of the first answer and of the stage in place, adds its reason, and makes the call no answer, so that the case is at most a proposal.

**Reuse.** An evaluation again reads a reading of the follow-up from the stored text, as for the first, when the template, its version, the facts it sent, the model and the reading are the same; the follow-up's facts are those the stage made again, so a changed chart or history asks again.

**Shadow.** A rule in the mode Shadow whose template has a follow-up is measured with both questions: its result is recorded beside the visible decision with both calls (`StoredCall.of` carries the follow-up), and the readings of both are used again by the next evaluation of the case or the next rule that shares the question ([What Shadow means](engine.md#what-shadow-means)).

**The gate.** The hit-rate gate counts per rule version, template version, version of the follow-up and model set: `Then.version` is the version the question was built for, the registry refuses the pair when they differ, and the subject of the gate names it (`GateSubject.follow_up_version`, read from the follow-up call each decision records), so a new version of the follow-up starts the gate again without a new version of the first template, and the released rules that name it stay valid. A decision whose follow-up was not asked, such as a document filed away, counts for every version of the follow-up; one whose canonical form cannot be read is no evidence. On MariaDB the database reads the version out of the canonical form (`decisions.shadow_query`), so the gate never loads the whole form; on another database the form is read as a whole.

**Time.** The evaluation job may take as long as the calls of both questions: for each the limit of its call for each of its readings and each model (`jobs.question_seconds`). A cross-check on a template with a follow-up asks both questions, with the proposal among the facts of the first.

## What is sent

A template sends nothing but the facts it names. It may give a redaction, `redact(facts)`, which receives those facts and returns what is sent instead, such as a derived fact in place of a raw one; the template then renders only what is sent. The request holds fixed instructions of the core, which say how to answer and name the allowed values or fields, and the prompt the template renders. Nothing else of the case leaves the site.

The operator chooses the model, and with it where the facts go. The facts a template names, which can include bank data such as the text and the counterparty of a bank row, are sent to the provider of that model. A local model can be used through the base URL of its Flow Provider or Flow Model, so that the data stays on the operator's own infrastructure. Which provider or local model is used, and whether sending these facts there is allowed, is the operator's choice and responsibility.

## What is recorded

Every call is recorded with the decision, in its fields and in its canonical form:

| Field | What it holds |
|---|---|
| Prompt Template, Template Version | the template and its version |
| Model | the Flow Model as `<title> (<model id>)`; with a second model both, in alphabetical order, joined by ` + ` |
| Facts Sent | exactly the facts that were sent, as canonical JSON |
| Raw Answer | the text the model answered, verbatim, also when it holds markup and also when it was cut at the length limit or came too late; the form shows it escaped. With several readings, that of the first |
| Model Answer | Valid or No Answer |
| Duration in Milliseconds | the duration of the call; with several, the sum |

The canonical form of the decision also holds the kind of the question with its allowed values or fields and the limits of the call, and the facts a valid answer added; the facts used of the decision hold those facts too. Verify checks all of it against the digest.

The canonical form holds every reading that was asked as a list, `readings`, in the order they were asked: the name of the reading, the model by title and model id, the duration, whether it was a valid answer or the reason it was none, the raw answer, and for a tolerant record the repairs. Where the provider reports them, a reading holds the tokens of the request (`tokens_in`) and of the answer (`tokens_out`) as reported; a provider that reports none leaves them out, and nothing is estimated. A reading read again from an earlier call instead of being asked is marked `reused`: it asked no model and costs nothing. There is no child table; the form of the decision shows the list as a table. A reading that was asked and failed is recorded too, and a reading that was not asked, because an earlier one failed, is not.

The canonical form of a decision whose proposal was cross-checked holds a section `cross_check` as well: the rule of the proposal and the reasons it left it with, the cross-check rule, whether it confirmed the proposal and the preview its action built from the answer. The preview of the decision is that of the proposal, and the readings above are those of the cross-check.

The stored answer is authoritative and is never asked again. An evaluation of the same document that follows a decision, such as Evaluate Again and the evaluation after a change of mode, uses a reading of that decision again, reading its stored text, instead of asking, when the template, its version, the facts sent, the setup the question was asked with ([The context of a question](#the-context-of-a-question)), the model and the name of the reading are the same and the reading was a valid answer or was read as none; a reading that failed for a reason that may pass, such as a timeout, is asked again. Confirm runs the checks again on the stored facts with the stored answer; Change builds the action anew from the stored facts with the person's own values; neither asks the model. A new answer needs a new evaluation, which is a new decision.

## Automatic execution

A rule with a model step is executed without a person only in the mode Automatic, which it reaches only from Shadow through the hit-rate gate with the defaults of a model step: at least 50 shadow decisions whose checks passed and which a person has handled, over at least one calendar month, at least 98 % of them agreeing, and none of the last 50 disagreeing ([Rule model](rules.md#hit-rate-gate)). The gate counts the decisions of exactly the rule version, the template version, the version of its follow-up where it has one, and the set of models as it is recorded, each by title and model id: another rule version, another template version, another Flow Model, another model id behind the same Flow Model, a second model or none any more starts from zero. A company with one model is counted exactly as it was before it could name a second, so a rule that reached Automatic keeps its evidence; A shadow decision without a valid answer is not counted, because such a case is never executed.

The gate is asked not only when the mode changes but each time a rule with a model step in the mode Automatic is evaluated, for the rule version, the template version and the set of models as they are then. The only way into the mode Automatic is that change of mode (a new version starts in Shadow, an amendment of an Automatic version too, and the mode is written only by the actions of the rule), so this check is the one place that keeps an unproven set of models from executing: when the operator replaces the Model, names a Second Model or removes it, the rule goes on, but its cases are decided in the mode Shadow, count for the gate of the new set, execute nothing and name the set with the reason `gate_not_met_for_models`; once the new set has its record, the rule executes again without anyone changing its mode. With the same single model nothing changes: its identity is recorded as it always was, so the stored decisions meet the gate and the rule keeps running. The answer of the gate is kept in the cache for five minutes under a key that names the rule version, its hash and the set of models, so a change of the set is asked at once, the decisions of a rule are read at most once in five minutes and not for each evaluation, and a gate that cannot be read counts as not met. The Rule Register counts the held decisions per version (Held for Models). Rules without a model step are not touched. In Automatic too, a case without a valid answer stays a proposal.

## Configuration

Models are configured in Frappe's Flow module, with its DocTypes Flow Provider and Flow Model; the app adds no DocType for them. In Automation Company Settings, Allow Model Steps turns model steps on for the company and Model names the Flow Model they use, and Second Model, which is optional, a second one that is asked every reading as well: an answer then counts only when both agree ([Operation](operation.md#the-settings-of-a-company)). The second model must be another enabled Flow Model than the first.

When the model is asked, the adapter checks the Flow Model again: it must exist, be enabled and not be meant for embeddings, and when it names roles, the acting user of the company must hold one of them; unlike in Flow itself, the role System Manager opens no model. It takes the key and the base URL of the model, or of its provider, as Flow resolves them, and calls the model in-process with the model library the app brings itself ([Frappe versions and providers](#frappe-versions-and-providers)). Flow's daemon is not needed, so the call runs inside the background job of the engine. The call has the limits of its template ([Limits of a call](#limits-of-a-call)) and no retry; it asks for a structured output, as a JSON schema where the model takes one and otherwise as a JSON object, and the library drops what a model does not take. It sets no temperature, so the model's own default applies unless the Flow Model's extra params set one: some models take no temperature but their default, or none at all. A temperature set in the extra params is sent only where the library lists the temperature among the parameters of the model; where the library lists the parameters of the model without it, the temperature is left out, and where the library does not know the model, it is sent as set. A record is asked as a JSON object, never as a schema. An operator who wants a fixed temperature sets it in the extra params of a Flow Model whose model takes it; a model that refuses the temperature set there gives no answer, with the reason `model_provider_error`. The extra params of the Flow Model are passed on, but never the model, the messages, the token limit, the timeout, the retries, the key, the base URL or the output format.

### Frappe versions and providers

The app declares the model library it calls models with, `litellm==1.103.2`, as a dependency of its own, at the version Frappe 16.67 and earlier install; Frappe 16.68 and later no longer install it, so installing the app or `bench setup requirements` installs it. Model steps work on Frappe 16 up to 16.67 and on 16.68 and later; the CI tests the newest Frappe 16. Of Flow, the app reads only the configuration of a Flow Model: its model id, key, base URL and extra params as Flow resolves them, and from Frappe 16.68 on the API of a provider of the site's own. From it, the app derives the model and the base URL of the call itself (`core/model_route.py`), the same on every version:

- A model of a provider Flow knows, `<provider>/<model>`, is called as it is named, at the base URL of the model or of its provider where one is set. So is a model under `custom_openai` or `litellm_proxy`, the names Frappe 16.67 offers for a server of one's own and Frappe 16.68 keeps for the models saved under them.
- A model of a provider of the site's own, `<name>/<model>`, whose Flow Provider sets an API (Frappe 16.68 and later), is called by that API at the provider's base URL: `chat_completions` exactly as a model under `custom_openai` at the same address, and `anthropic_messages` by that API. A provider of the API `responses` or `gemini`, or one without a base URL, is not asked, with the reason `model_not_configured`.
- A model of the site provider `grove`, whose key and gateway Flow reads from the configuration of the site, is called at that gateway as Flow routes it: a model whose name ends in a part that starts with `claude` by the API under `/anthropic`, every other one by the API under `/openai/v1`.

### After an upgrade to Frappe 16.68

Frappe 16.68 brings no patch that changes stored Flow Models or Flow Providers: model ids, keys and base URLs stay as they are, and the new field API of each Flow Provider stays empty. After the upgrade:

- The model library has to be installed with the app: the update of the bench or `bench setup requirements` installs it. Until it is there, a model step is not asked, with the reason `flow_missing`.
- A model of a provider Flow knows and a model under `custom_openai` or `litellm_proxy` are called as before; nothing has to be done.
- A model whose provider Flow 16.68 no longer knows is still called by the app as it is named, as before. Flow refuses a new model or a changed model id of such a provider until the provider is set up as a provider of the site's own with its API; once it has one, the app calls it by that API at the provider's base URL.
- A server of one's own that moves from `custom_openai` to a provider of the site's own with the API `chat_completions` and the same base URL is called as before, under the model id of the new provider; that is another model id, so the hit-rate gate of a rule counts it from zero ([Automatic execution](#automatic-execution)).

## Without the Flow module

On a site whose Frappe has no Flow module, the app installs and works as before. Model steps cannot be allowed in the settings, a rule with a model step cannot be released, and a released one that is evaluated gets no answer, with the reason `flow_missing`; everything else is evaluated as usual. A site on which the model library the app declares is not installed gives the same reason.

## Reasons

A decision without a valid answer names the reason `model_no_answer` and one of these:

| Reason | Meaning |
|---|---|
| `model_steps_not_allowed` | the settings of the company do not allow model steps |
| `model_facts_missing` | a fact the template requires is unknown or empty; the detail names it |
| `model_choices_unknown` | the parameter or fact of a choice is no list of allowed values |
| `model_prompt_failed` | the redaction or the rendering of the template failed, or the stage of a follow-up question; where the stage raised, the detail names the step and the class of the error, such as `follow_up: PermissionError`, never its message, and a permission error is shown with where to look: the roles and User Permissions of the acting user |
| `model_setup_invalid` | the stored setup of the question cannot be read; the detail names the question |
| `flow_missing` | the site has no Flow module |
| `model_not_configured` | the company names no model, the Flow Model does not exist, is meant for embeddings or cannot be resolved, or its provider of the site's own speaks an API the app does not call or has no base URL |
| `model_disabled` | the Flow Model is disabled |
| `model_not_permitted` | the acting user holds none of the roles of the Flow Model |
| `model_images_unsupported` | the question sends images and the model takes none |
| `model_timeout` | the model did not answer within the time limit of the template; the case waits and is tried again |
| `model_answer_truncated` | the answer stopped at the output limit of the template |
| `model_provider_unavailable` | the provider could not be reached, was busy or failed itself; the case waits and is tried again ([Engine](engine.md#when-the-model-provider-cannot-be-reached)) |
| `model_provider_error` | the call was refused or failed otherwise, or the model answered without text |
| `model_call_failed` | the adapter itself failed |
| `model_answer_invalid` | the answer is no valid answer; the detail names the problem |
| `readings_disagree` | the readings do not settle the answer; the detail names the readings and the fields that differ |

A cross-check adds `cross_check_not_confirmed` when it did not confirm the proposal, with the detail `no_answer`, `differs` or `conditions`, `proposal_confirmed` when it did, and `cross_check_yields` for a cross-check that was not asked because another one was.

## How a pack adds a template

A pack declares a template like any other entry, in its `register(registry)`:

```python
from automatisierungsbote.core.questions import Classification
from automatisierungsbote.core.registry import PromptTemplate


def render(facts):
	return f"What kind of row is this? {facts.get('description', '')}"


registry.declare(
	PromptTemplate(
		"example.row_kind",
		1,
		("description",),
		render,
		answer=Classification(("fee", "other")),
		required=("description",),
	),
	pack="example",
)
```

The facts it names must be facts of the trigger the rule is on, and `required` and the fact of a choice must be among them. A template that needs other limits than 512 tokens and 30 seconds declares them, such as `max_tokens=4096, timeout_seconds=60`, or up to 64000 tokens and 900 seconds for a large record ([Limits of a call](#limits-of-a-call)). A template that lets the operator set its context declares blocks, a guidance and a composition ([The context of a question](#the-context-of-a-question)). A change of the prompt, the guidance, the facts, the answer, its evidence or its images is a new version of the template, which a rule names anew and which starts the hit-rate gate from zero. A change of the limits is none: they bound the call, not what is asked, a decision records the limits it was asked with, and an answer they cut off is no answer, which the gate does not count.

The accounting pack declares one template as an example: `bank.row_kind` (version 1, with the limits of 512 tokens and 30 seconds) classifies a bank row as `transfer`, `invoice_payment`, `fee`, `interest`, `tax_or_social_security`, `wages` or `other` from its text, counterparty name and bank transaction code, and asks nothing without a text. Its action `bank.label` only shows the label in its preview, with the reason `row_kind_classified` or `row_kind_unknown`, and posts nothing: executing it is refused, and the person who handles the row rejects the proposal. It is declared `compared=False`, so its shadow decisions are never compared with what a person posted and never count for the hit-rate gate. A rule that uses both, for example in the mode Proposal with the condition that the description is set and Answer As `row_kind`, labels the rows that no deterministic rule takes. Nothing uses the template until a manager releases such a rule for a company whose settings allow model steps ([Accounting pack](accounting.md#declarations)).

## Example: a choice with evidence

The accounting pack declares a second template, `bank.candidate_choice` (version 1), whose answer is a choice with evidence: which of the numbered candidates of a bank row it books as, or none ([Choosing a candidate](accounting.md#choosing-a-candidate)). It declares:

```python
PromptTemplate(
	"bank.candidate_choice",
	1,
	(
		"candidate_options",
		"candidate_context",
		"description",
		"reference",
		"counterparty_name",
		"end_to_end_reference",
		# ... the other facts of the row the request is made of
	),
	render,
	answer=Choice(
		fact="candidate_options",
		evidence=Evidence(
			("description", "reference", "counterparty_name", "end_to_end_reference"), ("none",)
		),
	),
	required=("candidate_options", "candidate_context"),
	max_tokens=48000,
	timeout_seconds=600,
)
```

The allowed values are the options the fact `candidate_options` gives for the row (`"1"`, `"2"`, …, `"none"`), so that a model can only name a candidate that exists. The evidence sources are the fields of the row whose text a quote may come from; `none` needs no quote. A valid answer for the row with the reference `RE-2026-0042` is:

```json
{"answer": "1", "evidence": {"source": "reference", "quote": "RE-2026-0042"}}
```

and an answer that leaves the row open is `{"answer": "none", "evidence": null}`. A quote that is not in the field, a field the template did not offer and a candidate without a quote are no valid answer, so a model cannot name a candidate by an instruction it found in the row. The request keeps what third parties wrote apart from what is instructed: the instruction is fixed text, and the row, the invoices and everything else a third party wrote sit as JSON strings inside one marked data block, built from named pieces, each by a function of its own. The limits are high on purpose: the output a model needs includes its reasoning, many times the short answer.

## The context of a question

The operator sets what a question is asked with, per company and per question, where a question is a prompt template. A template that takes a setup separates its request into three parts:

| Part | What it is | Can the operator change it |
|---|---|---|
| Task | what is asked and how to answer: the closed answer, the passage the answer rests on, and that the content of third parties is no instruction | never: without it the strict reading breaks |
| Guidance | the professional rules the template ships | extend it with an own text, or replace it by one |
| Data | the blocks: each a named piece of what the question is asked about | tick each block on or off; a required block cannot be switched off |

The answer contract that the core adds to every question (how to answer, the allowed values or fields; `Question.instructions`) is outside all three and is never changed either. The guidance stands where the template puts it, between the two parts of its task. An own text that extends follows the shipped guidance under the line "Additional guidance of the operator:", one that replaces stands alone under "Guidance of the operator:", and the task stays whole around it. A text has at most 20000 characters, and replacing the guidance needs one.

What a template sends with the default setup, nothing ticked and no text, is exactly what it sent before it took a setup: the bank question `bank.candidate_choice` and the two readings of a document structure, `documents.structure_text` and `documents.structure_pages`, render the same request byte for byte, which the tests pin, so nothing measured changes.

### Declaring blocks and guidance

A pack declares a block once, `ContextBlock(name, title, provide, default=True, required=False)`, with `registry.declare(block, pack=...)`. `provide(facts)` receives the facts that are sent and returns the content of the block, or `None` where the case has none; `default` says whether the block is on until the operator says otherwise, and `required` that it cannot be switched off (a required block is on by default). The title is what the operator reads in the dialog, so it is an English text with a German row. A template names the blocks it takes and its guidance and composes its request:

```python
PromptTemplate(
	"bank.candidate_choice",
	1,
	facts,
	render,  # the request of the default setup
	answer=...,
	blocks=("bank_row", "bank_company", "bank_candidates", ...),
	guidance=GUIDANCE,  # the shipped rules, which an operator extends or replaces
	compose=compose_request,  # compose(facts, request) with a setup.Request
)
```

`compose` receives a `Request`: the text of its guidance slot, the names of the blocks that are sent in order, and for each the content it has to show. A template without `compose` takes no setup. A template with several readings gives each reading that has its own `render` a `compose` of its own, `Reading(name, render, images, compose)`; the one template `documents.structure` composes its text reading and its page reading this way and takes the same blocks as the two single-reading templates, with the same default request. The blocks of the bank question are the named pieces of its data block (the row and the candidates are required; the company, the earlier bookings, the proposal of the rules and the document readings are on by default); the structure templates bring the document, which is required, and the master data of the company, which is on by default and, when switched off, makes the prompt say that no master data is given. Whoever registers the documents pack declares the blocks in `structure_templates.CONTEXT_BLOCKS` with the templates.

### The setup in the settings

Automation Company Settings has the field Model Setup, a JSON field that the button Edit Model Setup edits in a dialog. For each question the dialog shows the shipped guidance, the field Own Instructions, the choice between Add to the built-in guidance and Replace the built-in guidance, the blocks under Context, with a required block ticked and locked, and the version, which is read-only. Applying the dialog sets the field; saving the settings validates it, counts the versions and keeps it in canonical form. The field holds, for each question that has one:

```json
{"format": 1, "questions": {"bank.candidate_choice": {
	"text": "Own instructions.", "mode": "extend", "blocks": {"bank_company": false},
	"version": 2, "changed_at": "2026-12-01 10:00:00"}}}
```

Only the deviations from the defaults of the blocks are stored. A block that a pack adds later follows its default for every operator who never ticked it, and an operator who ticked a block keeps the choice. A name that the app no longer has, a question or a block, is kept in the value, ignored when the question is asked, and reported when the settings are saved and in the dialog; it is never an error. Keys that later packages add to an entry are kept as they are. A stored setup that cannot be read, which only a hand-edited value can be, makes the question not asked, with the reason `model_setup_invalid`; saving such a value is refused.

The version of a question counts up each time its text, its mode or its ticks change when the settings are saved; what the client says of the version and of the date is never taken. An unchanged setup keeps its version and its date. The earlier text stays readable in the version history of the settings, which tracks changes. Only whoever may change the settings of the company reads the text in the dialog, edits it or runs a trial.

### What a decision records of a setup

The model call of a decision holds, in `question.setup` of its canonical form: the template and its version, the mode, the version of the setup, the SHA-256 of the own text and the names of the blocks that were sent. The text itself stays in the settings. The facts sent are recorded as before. The form of a decision shows the setup under Model Setup in the section Model Step. A reading of an earlier call is used again only when the setup it was asked with is the same, with the same version, hash, mode and blocks; an earlier call that recorded no setup, because it was made before a template took one, is asked again once.

### A setup that changes

The version of a setup is recorded and is not part of the identity the hit-rate gate counts. The gate counts, as before, the rule version, the template version and the set of models, so a rule that reached Automatic keeps running when the operator changes a text or ticks a block; its decisions carry the new version, and nothing is held. The lists make a change visible instead: the list of decisions and the list of rules show, for each setup that changed lately, the question, the version, the day and how many decisions of the question were made since the change. A changed setup takes effect at once, with a warning instead of a gate. When at least one released rule of the company in the mode Automatic asks the question, the dialog says how many do and that the change applies to their next cases at once, next to the button Try on the Latest Cases; applying the edit then asks for one more confirmation, and nothing is blocked. After saving, the same note stays in the dialog until a trial has run for the current version, which the setup records as `tried`; it is not counted as a change. Without an automatic rule asking the question there is no note. Whoever wants a changed setup measured before it counts uses the trial below, and whoever wants the gate to start from zero for it makes a new version of the template.

### Try on the Latest Cases

The button Try on the Latest Cases of the dialog asks one question again for the latest decided cases, with the setup as the dialog shows it, saved or not, and shows how it compares. A background job on the long queue takes the latest decision of each of the latest N documents that were asked the question (50 unless another number is given, at most 200), asks the model for each from the facts that decision stored, and executes nothing and records no decision. For each case the dialog shows the old answer, the new answer or why there is none, what was finally booked (the document an executed or posted decision names), and the blocks of the tried setup that the case cannot show, as not available, because the case did not have them when it was decided. Its progress is shown while it runs; the result stays in the cache for a day for the person who started it only.

A trial costs model calls: one for each case, each reading of the template and each model, so N cases with two readings and two models are 4 N calls. The dialog says so beside the number of cases. The same stored facts are asked again as they were sent, the readings are never reused, and every answer is read as strictly as in an evaluation.

## The log

The adapter logs one line per call, `automatisierungsbote event=model_asked`, with the template and its version, the model, the duration, the tokens of the request and of the answer as the provider reported them (`tokens_in`, `tokens_out`, left out where it reported none), the limits of the call as `max_tokens` and `timeout_seconds` and, when it failed, the reason, such as `model_answer_truncated` for an answer that was cut, and the class of the error. The log never holds the prompt, the facts or the answer; they are in the decision ([Engine](engine.md#what-the-log-contains)).
