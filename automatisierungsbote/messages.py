"""The messages of the server, in English as the source texts that translations/de.csv translates.

The core and the records name what is wrong by a code; this module gives each code its text. A text that takes
values has placeholders {0}, {1}, which survive the translation. No text holds a brace of its own, because each is
formatted."""

# The fields of a rule document (records.rules.FieldProblem), with the label of the field as {0} and the value as {1}.
FIELD_PROBLEMS = {
	"name_invalid": "{0}: {1} is not a plain name of lower case words joined by _ and by dots.",
	"version_invalid": "The version of a rule is a whole number from 1 up.",
	"parameters_invalid": "The parameters are not a JSON object whose numbers are exact.",
	"cross_check_invalid": "The parameter cross_check is either true or not there.",
	"cross_check_without_model_step": "Only a rule with a model step can be a cross-check.",
	"checks_invalid": "Additional Checks: {1} is not a plain name, or it is named twice.",
	"model_step_incomplete": "A model step needs its prompt template, the version of the template and the name "
	"of its answer.",
}

# The parameters of a rule as its form edits them (records.parameters.ParameterProblem), with the label of the
# parameter as {0}, the value at fault as {1} and, for a document that does not meet a filter, what the parameter
# takes as {2}.
PARAMETER_PROBLEMS = {
	"number_invalid": "{0}: {1} is not a number; write digits with at most one decimal point or comma.",
	"check_invalid": "{0}: {1} is neither on nor off.",
	"lines_invalid": "{0} is not a list of lines.",
	"text_invalid": "{0} is not a text.",
	"placeholder_unknown": "{0}: {1} is not one of the placeholders.",
	"brace_invalid": "{0} has a brace that is not part of a placeholder.",
	"parameter_unknown": "The action declares no parameter {0}.",
	"other_invalid": "{0} is not a JSON object whose numbers are exact.",
	"other_repeats": "{0} repeat {1}, which has a field of its own.",
	"link_invalid": "{0}: {1} is not the name of a document; choose one from the list.",
	"links_invalid": "{0} is not a list of different names of documents; choose them from the list.",
	"link_missing": "{0}: {1} does not exist; choose one from the list.",
	"link_disabled": "{0}: {1} is disabled; enable it or choose another one from the list.",
	"link_unfit": "{0}: {1} does not fit, because the parameter takes only {2}; choose another one from the list.",
}
LINK_UNREADABLE = "You may not read {0}, so the list offers nothing to choose. Ask your administrator for one of the roles that may read {0}: {1}."
LINKS_AT_EXECUTION = "Nothing was executed, because a document the parameters name no longer fits; correct the rule in a new version, or use Change to execute with own values: {0}"
OTHER_PARAMETERS = "Other Parameters"
PARAMETERS_UNREADABLE = "The parameters are not a JSON object whose numbers are exact; correct them as JSON."

# The rows of the condition table (records.conditions.RowProblem), with the row as {0} and what it is about as {1}.
ROW_PROBLEMS = {
	"group_invalid": "Condition row {0}: the group is a whole number from 1 up.",
	"fact_unknown": "Condition row {0}: the trigger declares no fact {1}.",
	"operator_unknown": "Condition row {0}: {1} is not a comparison.",
	"operator_not_for_type": "Condition row {0}: the comparison {1} does not fit the type of the fact.",
	"value_missing": "Condition row {0}: the comparison needs a value.",
	"value_not_allowed": "Condition row {0}: is set and is not set take no value.",
	"second_value_missing": "Condition row {0}: between needs the highest value as its second value.",
	"second_value_not_allowed": "Condition row {0}: only between takes a second value.",
	"value_invalid": "Condition row {0}: {1} does not fit the type of the fact.",
	"between_order": "Condition row {0}: between takes the lowest value first.",
	"pattern_invalid": "Condition row {0}: the pattern cannot be used ({1}).",
}

# Choosing the value of a condition from the rows (rules.observed_values, rules.apply_observed).
OBSERVED_NOT_OFFERED = "The values of {0} are not offered from the rows; type the value."
OBSERVED_COMPARISON = (
	"Values are chosen from the rows for a comparison that takes one value or one per line, not for {0}."
)
OBSERVED_NONE_CHOSEN = "Tick a value, or close the list and type the value."
OBSERVED_ONE_ONLY = "{0} takes one value: tick only one."

# The refusals of a change of state or mode (core.lifecycle.TransitionRefused.code).
TRANSITION_REFUSALS = {
	"state_change_not_allowed": "The rule cannot make this change from its present state.",
	"role_not_allowed": "Your roles do not allow this change of a rule.",
	"reason_missing": "This change of a rule needs a reason.",
	"state_not_allowed": "The mode of a retired rule cannot change.",
	"mode_change_not_allowed": "The rule cannot change from its present mode to this one.",
	"gate_not_passed": "A rule becomes automatic only from Shadow and only once its shadow decisions pass the "
	"hit-rate gate.",
	"fallback_not_automatic": "The action of this rule is a fallback, which is only ever proposed, so the rule "
	"never runs in the mode Automatic. Choose Proposal or Shadow.",
}

# The reasons of the hit-rate gate (core.gate).
GATE_REASONS = {
	"too_few_decisions": "Too few shadow decisions have been handled by a person.",
	"period_too_short": "The shadow decisions do not yet span the required calendar months.",
	"agreement_too_low": "Too few shadow decisions agree with what the person did.",
	"disagreement_in_last_decisions": "One of the latest shadow decisions disagrees with what the person did.",
}

# Why a person cannot handle a decision (records.decisions).
DECISION_PROBLEMS = {
	"not_a_proposal": "Only an open proposal can be handled this way.",
	"already_reviewed": "A person has handled this decision already.",
	"already_executed": "This decision is executed already.",
	"no_preview": "This decision has no proposed action to execute.",
	"no_single_rule": "This decision rests on more than one rule; handle its document by hand.",
	"not_executed": "Only an executed decision can be undone.",
	"no_result": "The decision names no document it created.",
	"already_undone": "This decision is undone already.",
	"superseded": "A later evaluation of the document supersedes this decision.",
	"subject_handled": "Another decision about the document was executed and is not undone.",
	"done_by_hand": "A decision done by hand is not undone here: cancel or unreconcile its voucher where it was posted.",
}
DRAFT_NOT_OPEN = "The draft {0} {1} is no longer an open draft, so the proposal cannot be confirmed."
DRAFT_CHANGED = "A person changed the draft {0} {1}. Open it, check it and submit it there."
DRAFT_CHANGE_REFUSED = "The proposal is a draft. Open the draft, correct it and submit it there."
DRAFT_NOTE = "Automatisierungsbote made this draft for the decision {0}."
DRAFT_DISCARD_REJECTED = "The proposal was rejected."
DRAFT_DISCARD_BY_HAND = "A person handled the document by hand."
DRAFT_DISCARD_SETTLED = "The rule no longer proposes it."
DRAFT_DISCARD_CHANGED = "The case changed since the proposal."
DRAFT_NOT_DISCARDED = "The proposal is rejected, but its draft {0} could not be removed and stays with the decision. Reason: {1}. Delete the draft by hand."
SUPERSEDED_BY = "A newer decision about the document supersedes this one: {0}. Handle that decision instead."

# Why a user cannot act for the app (records.settings), with the user as {0}.
ACTING_USER_PROBLEMS = {
	"user_missing": "The acting user {0} does not exist.",
	"administrator_not_allowed": "The Administrator and the Guest cannot be the acting user.",
	"user_disabled": "The acting user {0} is disabled.",
	"not_a_system_user": "The acting user {0} is not a system user.",
	"engine_role_missing": "The acting user {0} lacks the role Automatisierungsbote.",
}

# The acting user {0} may not read the account {1} of the company {2}.
ACCOUNT_UNREADABLE = (
	"The acting user {0} may not read the account {1} of the company {2}, which the engine reads for every invoice "
	"and payment it prepares. Give the user a role that reads accounts, such as Accounts User, and where User "
	"Permissions restrict the user to other companies, a User Permission for {2} or no restriction."
)

# The problems of a rule against the registry (core.rules.RuleProblem), with what it is about as {0}; a problem of
# the conditions is put into CONDITION_PLACE with its group and row.
RELEASE_PROBLEMS = {
	"trigger_unknown": "No pack declares the trigger {0}.",
	"action_unknown": "No pack declares the action {0}.",
	"check_unknown": "No pack declares the check {0}.",
	"check_not_for_action": "The check {0} does not apply to the action of the rule.",
	"template_unknown": "No pack declares the prompt template {0}.",
	"template_version": "The prompt template is at version {0}, not at the version the rule names.",
	"template_fact_unknown": "The prompt template sends the fact {0}, which the trigger does not declare.",
	"template_without_answer": "The prompt template {0} declares no answer, so no rule can ask it.",
	"choice_parameter_invalid": "The parameter {0} is not a list of the values the model may choose from.",
	"cross_check_unsupported": "The trigger {0} has no comparer that tells whether two proposals book the same, so "
	"no rule on it can be a cross-check.",
	"answer_as_taken": "The answer cannot take the name {0}, because the trigger declares a fact of that name.",
	"conditions_empty": "A rule needs at least one group of conditions.",
	"group_empty": "Condition group {0} has no rows.",
	"not_a_row": "this is not a row of conditions.",
	"fact_unknown": "the trigger declares no fact {0}.",
	"fact_type_unknown": "the fact {0} has no known type.",
	"operator_unknown": "{0} is not a comparison.",
	"operator_not_for_type": "the comparison {0} does not fit the type of the fact.",
	"value_not_allowed": "the comparison {0} takes no value.",
	"pattern_invalid": "the pattern {0} cannot be used.",
	"list_needed": "the comparison {0} takes a list of values.",
	"between_needs_two": "between takes two values, the lowest and the highest.",
	"between_order": "between takes the lowest value first.",
	"value_invalid": "{0} does not fit the type of the fact.",
}
CONDITION_PLACE = "Condition group {0}, row {1}: {2}"
RULE_NOT_WELL_FORMED = "The rule is not well formed."

# Why a stored decision does not verify (records.decisions.IntegrityProblem), with the field as {0}.
INTEGRITY_PROBLEMS = {
	"canonical_missing": "The decision has no canonical form or no digest.",
	"digest_mismatch": "The digest does not match the canonical form.",
	"canonical_invalid": "The canonical form is not a decision.",
	"field_differs": "The field {0} differs from the canonical form.",
}

# Why a shadow comparison cannot be recorded (records.decisions.comparison_problem).
COMPARISON_PROBLEMS = {
	"not_in_shadow": "Only a decision in the mode Shadow is compared.",
	"already_executed": "An executed decision is not compared.",
	"already_compared": "This decision has been compared already; another result needs the compared document to be cancelled or deleted.",
}

KEY_TAKEN = "A rule with the key {0} exists already; amend its latest version to change it."
NAME_MISMATCH = "The name of this rule version is its key and version, {0}."
NEW_NOT_AUTOMATIC = "A new rule never starts in the mode Automatic."
NOT_A_DRAFT = "Only a draft rule can be changed; amend a released rule to make a new version."
USE_THE_ACTIONS = (
	"The state and the mode of a rule change only through the actions of the rule, with a reason."
)
CONTENT_CHANGED = "The content of a released rule cannot change; amend it to make a new version."
CANNOT_CANCEL = "A released rule is not cancelled; retire it, or amend it to make a new version."
CANNOT_DELETE = "Only a draft rule can be deleted."
TRIGGER_UNKNOWN = "No pack declares the trigger {0}."
RELEASE_REFUSED = "The rule cannot be released: {0}"
MODEL_STEPS_NOT_ALLOWED = "The settings of the company {0} do not allow model steps."
ANSWER_FACT = "Answer of the model step: {0}"
CHANGE_UNKNOWN = "{0} is not an action of a rule."
STATE_CHANGED = "Rule state changed from {0} to {1}: {2}"
MODE_CHANGED = "Rule mode changed from {0} to {1}: {2}"
REPLACED = "Replaced by version {0}"
DRAFT_EXISTS = "Version {0} of this rule is a draft already; change that draft."
AMEND_DRAFT = "A draft is changed, not amended."
GATE_COUNTS = "{0} shadow decisions counted, {1} of them agree with what the person did."
GATE_COUNT_ONE = "1 shadow decision counted; {1} of 1 agrees with what the person did."
GATE_PASSED = "The shadow decisions pass the hit-rate gate."
REPORT_GATE_COUNTS = "{1} of {0} agree"
REPORT_GATE_PASSED = "passed"

WRITTEN_ONCE = "The canonical form and the digest of a decision are written once."
COMPARISON_INVALID = "A shadow comparison says agreed or disagreed and gives its basis as a reason."
COMPARED_MISSING = "The compared document does not exist."
ONLY_THE_APP = "Decisions are written only by Automatisierungsbote itself; nobody can make or change one."
KEEP_DECISION = "A decision is kept while its document or the document it created exists."
SUBJECT_MISSING = "The document {0} {1} of the decision does not exist."
COMPANY_MISSING = "The company {0} does not exist."
RULE_MISMATCH = (
	"The decision rests on version {1} of the rule {0} with another content than the released one."
)
DECISION_EXISTS = "This document already has a decision for this evaluation."
RULE_NOT_RELEASED = "The rule {0} is not released, so its proposals are not executed."
ACTION_UNKNOWN = "No pack declares the action {0}."
CHECK_UNKNOWN = "No pack declares the check {0}."
CHECKS_FAILED = (
	"Not posted, because checks that protect the books do not pass: {0}. Evaluate the document again once the cause "
	"is resolved, or post it by hand."
)
REMEDY_NOT_OFFERED = "Nothing of this is offered with the confirmation: {0}."
REMEDIES_INVALID = "The choices of the confirmation are not a JSON object."
REFERENCE_INVALID = "The action did not name the document it created."
REASON_NEEDED = "A reason is needed."
VALUES_INVALID = "The own values are not a JSON object whose numbers are exact."
PREVIEW_INVALID = "The action built no preview with exact values."

SUMMARIES_INVALID = "Summaries are given for a list of the names of at most {0} decisions."

REEVALUATION_REFUSED = "The document has an executed decision that is not undone; undo it before the document is evaluated again."
NOT_A_CASE = "No trigger of a pack applies to the document {0} {1}."

NO_SETTINGS = "The company {0} has no settings for Automatisierungsbote."
NO_ACTING_USER = "The settings of the company {0} name no acting user."
EVALUATION_NEEDS = "Evaluating documents needs an acting user and the day from which documents are evaluated."
FLOW_MISSING = "This site has no Flow module, so model steps cannot be allowed and no model can be chosen."
MODEL_MISSING = "Allowing model steps needs a model."
MODEL_UNKNOWN = "{0} is not an enabled Flow Model of this site."
SECOND_MODEL_SAME = "The second model must be another Flow Model than the first."
PRINTED_NAME_SHORT = (
	"The further name {0} has only one word, which would name others as well. Enter the name in full."
)
PRINTED_NAME_TAKEN = "The further name {0} is the name of the company {1}."
PRINTED_NAME_TAKEN_UNNAMED = "The further name {0} is the name of another company."

STARTER_NO_SETTINGS = "The company {0} has no Bank Posting Settings."
STARTER_NO_KEY = "The abbreviation of the company {0} gives no plain name for the keys of its rules."
STARTER_ROLE = "{0} ({1})"
STARTER_BANKBOTE_SETTING = "{0} in Bankbote's Reconciliation Settings"
BANKBOTE_TRANSIT_ACCOUNT = "Transit account"
BANKBOTE_FEE_ACCOUNT = "Bank fee account"
BANKBOTE_SALES_PATTERN = "Pattern for sales invoice numbers"
BANKBOTE_PURCHASE_PATTERN = "Pattern for purchase invoice numbers"
STARTER_NOT_OFFERED = (
	"{0} is no starter rule that the Bank Posting Settings of the company allow; load the starter rules again to see "
	"what each needs."
)
STARTER_OTHER_COMPANY = "The key {0} belongs to a rule of another company, so no version of it is made here."
STARTER_UNCHANGED = (
	"A version of {0} already has the content of the starter rule, so no new version is made; load the starter "
	"rules again to see what is offered."
)
STARTER_VERSION_MADE = (
	"Made from the starter rule as this version of the app ships it. The versions before stay as they are until "
	"this draft is released."
)
STARTER_OPTIONAL_INVALID = (
	"The optional starter rules chosen cannot be read: open Load Starter Rules again and choose them there."
)
STARTER_OPTIONAL_MISSING = "{0} needs {1}: choose it, or do not choose the rule."
STARTER_SUPERSEDED = "{0} ({1}) is not loaded, because {2} ({3}) takes over its rows."
STARTER_SUPERSEDED_KEPT = (
	"{0} ({1}) stays as it is and keeps working. {2} ({3}) takes over its rows: retire {1} before you release {3}, "
	"or both rules match the same rows and leave each of them to a person."
)
OWN_BANK_PLACE = "{0}: {1}"
LIABILITY_ACCOUNT_PLACE = "Liability account {0}: {1}"
PAYEE_PLACE = "Payee {0}: {1}"
SETTING_UNREADABLE = "{0} does not have the documented form; correct it as JSON."
SERVICE_ACCOUNT_MISSING = "Choose the Bank Account of the Payment Service first."
TAX_OFFICE_PAYEE_MISSING = (
	"Add a payee of the wage tax with the IBAN of the tax office to the liabilities first; the other IBANs of the tax "
	"office are added to that payee."
)
TAX_OFFICE_NONE_CHOSEN = "Tick at least one IBAN, or close the list to add none."
SERVICE_ACCOUNT_INVALID = (
	"The Bank Account of the Payment Service is not a company Bank Account of the company."
)

REPORT_CUT = (
	"Only the first {0} records are shown: narrow the filters to see the rest, and do not add up these rows."
)
NO_TRANSIT_ACCOUNT = "Bankbote's Reconciliation Settings of {0} name no transit account."

# Making a rule from a decision.
RULE_DRAFT_REFUSED = (
	"A rule is made only from a decision on which no rule matched, whose document a person posted, or that proposed "
	"what earlier rows of the counterparty received."
)
RULE_DRAFT_NO_TRIGGER = "No trigger the packs declare reads documents of the type {0}."

# The refusals of interface 1 to the reconciliation workbench of Bankbote (integrations.bankbote), by reason code;
# each says what is wrong and what to do.
PROVIDER_REFUSALS = {
	"invalid_input": "The call does not have the form interface 1 describes: check the arguments of the call.",
	"too_many_rows": "At most {0} rows are asked for at once: ask for fewer rows.",
	"role_missing": "Only the roles Automatisierungsbote Reviewer and Automatisierungsbote Manager handle the proposals of the rules: ask for one of them, or leave the row to someone who has it.",
	"decision_not_found": "The decision does not exist or you may not read it: reload the list.",
	"not_a_proposal": "The decision is no open proposal of a rule: reload the list.",
	"already_reviewed": "A person has handled this proposal already: reload the list.",
	"already_executed": "The proposal is executed already: reload the list.",
	"no_preview": "The proposal has no voucher to post: handle the row by hand.",
	"no_single_rule": "The proposal rests on more than one rule: handle the row by hand.",
	"superseded": "A later decision about the row supersedes this proposal: reload the list.",
	"subject_handled": "A voucher for the row was posted already: reload the list.",
	"preview_changed": "The proposal is not the one that was shown: reload the row and check the proposal again.",
	"rule_not_released": "The rule of this proposal is no longer released: handle the row by hand, or release the rule again.",
	"confirmation_failed": "The proposal could not be confirmed, and nothing was posted: {0}",
	"reason_missing": "Rejecting a proposal or recording an undo needs a reason: enter one.",
	"row_not_found": "The bank transaction does not exist or you may not read it: reload the list.",
	"row_not_writable": "You may not change this bank transaction, so nothing can be recorded for it: ask for the right to write it.",
	"result_invalid": "The voucher is not named by its document type and name: name the voucher that was posted or assigned.",
	"voucher_not_found": "The voucher does not exist, is not submitted, or you may not read it: submit the voucher first.",
	"voucher_not_on_row": "The voucher is not reconciled with this bank transaction: reconcile it with the row first.",
	"shown_invalid": "What was shown does not have the form interface 1 describes ({0}): send the candidates, the chosen one and the digest of the preview.",
	"voucher_still_on_row": "The voucher is still reconciled with this bank transaction and not cancelled: cancel it or take it off the row first.",
	"not_recorded_by_hand": "No decision by hand records this voucher for this bank transaction: reload the row.",
	"recorded_meanwhile": "Another decision about the bank transaction was recorded at the same moment: reload the row and try again.",
	"rule_draft_refused": "A rule is made only from a decision on which no rule matched, or whose row a person posted: choose such a decision.",
	"no_trigger": "No trigger of a pack reads this kind of document, so no rule can be made from it: make the rule by hand.",
	"no_action": "The voucher suggests no action of a rule: open the decision and create the rule from there, choosing its action.",
	"rule_not_permitted": "You may not create rules of this company: ask for the right to create its rules.",
	"draft_invalid": "The draft of the rule could not be saved: {0}",
	"proposal_not_shown": "The proposal of decision {0} cannot be shown here: open the decision, or handle the row by hand.",
}
RULE_DRAFT_TITLE = "Made from decision {0}"
REVIEWER_ROLE = "Automatisierungsbote Reviewer"
"""The name of the role that handles decisions, which a refusal of Frappe names translated
(`core.lifecycle.REVIEWER`)."""
NOT_RECORDED_BY_HAND = "No decision by hand about the document records this voucher."
INVOICE_KIND_UNKNOWN = "Patterns are derived from sales or purchase invoices only, not from {0}."

# The setup of the model questions of a company (model_setup.py).
MODEL_SETUP_UNREADABLE = (
	"Model Setup does not have the documented form; correct it as JSON, or choose Edit Model Setup."
)
MODEL_SETUP_ENTRY_INVALID = "The setup of {0} cannot be read: the text has at most 20000 characters, replacing the guidance needs a text, and a block is on or off."
MODEL_SETUP_GONE = "Ignored, because the app does not have it (any more): {0}"
MODEL_SETUP_NO_QUESTION = "{0} is no question whose setup you can change."
TRIAL_NO_MODEL = "Choose the Model of the company before you try a setup on the latest cases."
TRIAL_NOT_FOUND = "This trial does not exist any more, or it is not yours: start it again."

DOCUMENT_RULES_NO_KEY = "The abbreviation of the company {0} gives no plain name for the keys of its rules."
DOCUMENT_RULES_LOADED = "{0} rules for documents were loaded as drafts in the mode Shadow, {1} were there already. Nothing is released."

CASE_CHANGED = "The case changed since this proposal ({0}: {1}), so nothing was executed. It is evaluated again; confirm the new proposal with its new figures."

# The receivables pack (packs/receivables/site.py, receivables_rules.py).
REMINDER_RULES_LOADED = "{0} rules for dunning levels were loaded as drafts in the mode Shadow, {1} were there already. Nothing is released."
REMINDER_SWITCHED_OFF = "Dunning is switched off for the company {0}, so nothing is made or sent."
REMINDER_NO_FORDERUNGSBOTE = "Forderungsbote is not available ({0}), so no Dunning is made."
REMINDER_NO_VERSANDBOTE = "Versandbote is not available ({0}), so no Dunning is made that could not be sent."
REMINDER_ANOTHER_DAY = "The proposal was computed for {0}, and it is {1} now."
REMINDER_HELD = {
	"letter_outdated": "Forderungsbote holds the draft Dunning of this case back ({0}): its letter text was edited by hand and no longer follows what it claims. Open the draft, change its words and save it, confirm it with Letter Checked, or replace it with Render Letter Again; then evaluate the case again.",
	"letter_incomplete": "Forderungsbote holds the draft Dunning of this case back ({0}): its letter text lacks a value its level prints. Open the draft, complete its words or render the letter again, save it, then evaluate the case again.",
	"draft_edited": "Forderungsbote holds the draft Dunning of this case back ({0}): its letter text was edited by hand. Open the draft, check it and submit it there, or delete it; then evaluate the case again.",
	"draft_other_date": "Forderungsbote holds the draft Dunning of this case back ({0}): it is dated another day. Open it and submit or delete it; then evaluate the case again.",
}
REMINDER_DISPATCH_REFUSED = (
	"Versandbote refuses to send the Dunning by the rules of its level ({0}), so it is not made."
)
REMINDER_REFUSED = "Forderungsbote refuses the Dunning ({0}): {1} Evaluate the case again."
REMINDER_NO_ACTION = (
	"The level {0} has no action, so the Dunning would not be sent. Add an action to the Dunning Type."
)
REMINDER_NO_RULE = "The actions {0} of the level name no dispatch rule of Versandbote, so the Dunning would not be sent. Rules on request the level may name: {1}."
REMINDER_NO_RULE_OFFERED = "The actions {0} of the level name no dispatch rule of Versandbote, so the Dunning would not be sent. Versandbote offers no rule on request for the level; make a dispatch rule for Dunning with the event Manual."
REMINDER_DISPATCHED = "Handed to Versandbote: {0}."

ARRIVALS = {
	"guest": "Log in to ask which of your files arrived.",
	"malformed": "Each hash must be the MD5 of a file: 32 hexadecimal digits.",
	"too_many": "Ask for at most {0} hashes at a time.",
}

DELIVERY_GONE = "The delivery pack is no longer part of this app; another app sends files now."

TEXTS = tuple(
	text
	for name, value in list(globals().items())
	if name.isupper()
	for text in (value.values() if isinstance(value, dict) else (value,))
)
"""Every text of this module, for the test of the translations."""
