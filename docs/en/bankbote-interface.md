# Interface for the Bankbote reconciliation workbench

[Deutsch](../de/bankbote-interface.md)

Bankbote, the sister app that delivers bank statements into ERPNext, is meant to bring a reconciliation workbench: a page on which a person matches bank rows with vouchers. When Automatisierungsbote is installed on the same site, the workbench shows the open proposals of its rules beside its own candidates, lets a person confirm or reject them, and records in the decision log of this app what a person posted by hand. This page is the contract of that seam, interface version 1, as Automatisierungsbote provides it. It is written so that the consuming side and a fake provider for its tests can be built from it alone.

Automatisierungsbote owns its rules, the engine, the decision log, the checks, confirm and reject, and the drafting of a rule from a decision. The workbench owns its page, its candidates and their ranking, and the building, posting and reconciling of every voucher for a bank row, also those of the accounting pack, which it books through Bankbote's own interface ([Accounting pack](accounting.md#settings)). Nothing of Bankbote is imported here; the core and the other packs work the same without Bankbote, and the accounting pack says that it needs it.

## Finding the provider

- Automatisierungsbote names its provider in its `hooks.py`: `bankbote_reconciliation_providers = ["automatisierungsbote.integrations.bankbote.PROVIDER"]`. The workbench reads `frappe.get_hooks("bankbote_reconciliation_providers")` and resolves an entry with `frappe.get_attr`. Without Automatisierungsbote there is no entry.
- `PROVIDER` is an object with seven methods, which `describe` lists: `describe`, `proposals`, `confirm`, `reject`, `record_manual`, `record_undo` and `rule_draft`. They are Python calls in the same process, not methods of the desk or of REST; the workbench offers its own methods and calls the provider from them.
- The workbench calls `describe()` first and uses the provider only when `interface` is a version it supports. Otherwise it works without the provider for that request. A method that is not in `functions`, or that the provider object does not have, the workbench does not call; an older provider of interface 1 may lack one, such as `record_undo`.
- Without Bankbote nobody reads the hook; the entry is a string and loads nothing. No module of this app outside `automatisierungsbote/integrations/` imports the provider, and a test holds that.

## Calls, transactions and results

- **As the person.** Every method runs in the request of the person logged in (`frappe.session.user`) and checks that person's rights. Confirm posts the voucher as the acting user of the company, as confirming in the desk does ([Operation](operation.md)).
- **In the caller's transaction.** No method commits or rolls back the transaction. Where a method writes, it uses savepoints of its own and rolls back only to them: what the workbench posted and what the provider recorded are committed or rolled back together by the workbench's request.
- **Locks.** `confirm` and `reject` lock the decision and the decisions about its row for the rest of the request (`SELECT … FOR UPDATE`); `record_manual` and `record_undo` lock the Bank Transaction and the decisions about it.
- **Arguments** are Python values as described for each method, not JSON text.
- **Results** are dicts that `json.dumps` writes as they are: strings, integers, booleans, `None`, lists and dicts. Each has the key `ok`, except the result of `describe`. A success has `"ok": True` and the keys of its method.
- **Refusals.** A method that refuses returns `{"ok": False, "reason": <code>, "message": <sentence>}` and has changed nothing. `reason` is a stable code from the [table below](#reason-codes); `message` is a sentence in the language of the person that says what is wrong and what to do, in English or German. Only `record_manual` and `record_undo` raise instead of returning a refusal (see there).
- **Texts** of a result (headline, voucher, reasons, checks, notes) are in the language of the person, formatted with the site's date and number formats. They are for showing, not for computing.

## describe()

No arguments. Never refuses and needs no right.

| Key | Type | Meaning |
|---|---|---|
| `app` | str | always `"automatisierungsbote"` |
| `version` | str | the version of the installed app, such as `"0.3.1"` |
| `interface` | int | the interface version the provider speaks: `1` |
| `functions` | list of str | the names of the methods the provider offers, sorted, such as `"record_undo"`; today all seven |

## proposals(bank_transactions)

The open proposals of the rules for bank rows. It only reads, apart from the entry in the Error Log for a proposal that cannot be shown (below).

**Argument.** `bank_transactions`: a list (or tuple) of the names of Bank Transactions, at most 200 entries, each a non-empty string. A name given twice is answered once.

**Result.**

| Key | Type | Meaning |
|---|---|---|
| `ok` | bool | `True` |
| `rows` | dict | for each named Bank Transaction that exists and that the person may read: its name as the key, and as the value the proposal (below) or `None` |

A row that does not exist or that the person may not read is not in `rows`. The value is `None` when the row has no proposal that waits for a person, or when the person may not read the decision. A proposal waits for a person when the rule decided it in the mode Proposal, it is not executed, nobody confirmed, changed or rejected it, and no later decision about the row supersedes it, also not a decision by hand. A row has at most one.

**A proposal** is a dict:

| Key | Type | Meaning |
|---|---|---|
| `decision` | str | the name of the Automation Decision, for `confirm` and `reject` |
| `bank_transaction` | str | the name of the row |
| `generation` | int | the count of the evaluation of the row, from 1 |
| `rule` | dict | the rule version it rests on: `name` (str, the name of the Automation Rule), `key` (str), `version` (int), `title` (str, may be empty). For a proposal on which several rules match, `name`, `key` and `title` are `""` and `version` is `0`; the headline names the rules. Where the Automation Rule no longer exists, `name`, `key` and `version` are what the decision stored and `title` is `""` |
| `preview_digest` | str or None | 64 lower-case hexadecimal characters: the SHA-256 of the stored preview of the decision; passed back to `confirm` unchanged. `None` for a proposal without a preview, such as one on which several rules match, which `confirm` refuses with `no_preview` |
| `shown` | bool | `True` for a proposal in its readable form; `False` for one that cannot be shown (below). Added in 0.5.1 |
| `headline` | list of str | two sentences: what the row is, and what is proposed |
| `voucher` | dict or None | the voucher that would be posted (below), or `None` when the proposal has none |
| `no_voucher` | str | why there is no voucher when `voucher` is `None`; otherwise `""` |
| `reasons` | list of str | why the rule proposes this voucher, one sentence each |
| `reason_items` | list of dict | the same reasons, each a dict with `text` (str, the sentence of `reasons` at the same place) and `state` (str): `passed` for a reason that speaks for the proposal, `failed` for one that speaks against it, which a consumer never shows ticked, and `info` for a note. Added in 0.5.1; a consumer that does not know it reads `reasons` as before |
| `notes` | list of str | why a person decides, such as "The rule runs in the mode Proposal, so a person confirms."; one sentence each |
| `checks` | dict | the checks of the decision in three groups, each a list: `failed`, `not_evaluated` (could judge nothing, because nothing was proposed), `passed`; each check is a dict with `name` (str, the plain name of the check), `title` (str) and `text` (str, the sentence of its result) |
| `actions` | dict | what the person may do: `confirm` and `reject`, each a dict with `allowed` (bool), `reason` (str or None, the reason code when not allowed) and `message` (str or None, its sentence) |

**The voucher** is a dict:

| Key | Type | Meaning |
|---|---|---|
| `title` | str | the kind of voucher, such as "Bank Entry" |
| `rows` | list of dict | its fields, each with `label` (str) and `value` (str) |
| `lines` | list of dict | its lines, each with `account`, `debit`, `credit` and `party` (str each; an empty string where the line has none) |
| `totals` | dict or None | `debit` and `credit` (str each), or `None` |
| `remark` | str | its remark, or `""` |

`actions.confirm.allowed` is `False` with `role_missing` for a person with neither the role Automatisierungsbote Reviewer nor Automatisierungsbote Manager, with `no_preview` for a proposal without a preview, with `no_single_rule` for one on which several rules match, and with `rule_not_released` when the rule was suspended, retired or replaced since, also by a newer starter version, or no longer exists. `actions.reject.allowed` is `False` with `role_missing` for a person with neither role. Checks that fail at the moment of confirming are only known then: `confirm` can still refuse an allowed proposal.

**A proposal that cannot be shown.** When the readable form of one proposal fails, that row is answered with a proposal of the same keys that says so, and the other rows of the call keep theirs: `shown` is `False`; `headline` holds the sentence that the proposal of the decision cannot be shown and what to do, and an empty second sentence; `no_voucher` holds the same sentence; `generation` is `0`, `rule` is empty as for several rules, `preview_digest` is `None`, `voucher` is `None`, `reasons`, `reason_items` and `notes` are empty lists, and each group of `checks` is an empty list. Both actions are not allowed, with the reason `proposal_not_shown` and that sentence, since a person decides only on what was shown. The cause is never in the answer: it goes to the Error Log of the site, under the title "Automatisierungsbote proposal for Bankbote not shown: " followed by the name of the decision, as the class of the error and where it was raised, without its message, which may carry values of the row. The decision itself is unchanged and can be opened in the desk. Only a failure that ended the whole transaction of the call, such as a deadlock, is raised.

**Refusals.** `invalid_input` when the argument is not a list of non-empty strings; `too_many_rows` when it has more than 200 entries.

**Rights.** Read on each Bank Transaction, read on Automation Decision for the proposal.

## confirm(decision, preview_digest)

Posts the voucher of an open proposal through the app's own confirmation (the button Confirm in the desk): the checks run again, the action posts and reconciles the voucher as the acting user of the company, and the decision records who confirmed it and when.

**Arguments.** `decision`: the name from a proposal. `preview_digest`: the `preview_digest` of that proposal as it was shown.

**Exactly what was shown.** Under the lock the provider computes the digest of the stored preview again and posts only when it equals `preview_digest`. The stored preview of a decision never changes; a different digest means the person saw another decision's preview, and the call is refused with `preview_changed`.

**Result.**

| Key | Type | Meaning |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | the name of the decision |
| `voucher` | dict | the posted voucher: `doctype` (str, such as `"Journal Entry"` or `"Payment Entry"`) and `name` (str) |

**Refusals,** checked in this order: `invalid_input` (`decision` is not a non-empty string or `preview_digest` is not a string), `role_missing`, `decision_not_found`, `not_a_proposal`, `already_reviewed`, `already_executed`, `no_single_rule`, `no_preview`, `superseded`, `subject_handled`, `preview_changed`, `rule_not_released`, `confirmation_failed`. With `confirmation_failed` the posting was rolled back to the provider's savepoint and nothing is posted; its message ends with the sentence of the app's refusal, such as a check that fails now or an acting user that is not valid.

**Rights.** The role Automatisierungsbote Reviewer or Automatisierungsbote Manager and read on the decision. The person needs no right on vouchers: the acting user posts.

## reject(decision, reason)

Rejects an open proposal or candidate through the app's own rejection. Nothing is posted; the row stays for a person.

**Arguments.** `decision`: the name from a proposal. `reason`: a non-empty string, stored as the reason of the review.

**Result.** `{"ok": True, "decision": <str>}`.

**Refusals,** in this order: `invalid_input`, `role_missing`, `decision_not_found`, `not_a_proposal`, `already_reviewed`, `already_executed`, `reason_missing`.

**Rights.** The role Automatisierungsbote Reviewer or Automatisierungsbote Manager and read on the decision.

## record_manual(bank_transaction, result, shown)

Records in the decision log that the person posted or assigned a voucher for a row by hand: a decision by hand ([Data model](data-model.md#decisions-by-hand)). The workbench calls it after it posted or reconciled the voucher, in the same transaction.

**Arguments.**

- `bank_transaction`: the name of the row.
- `result`: the voucher the person created or assigned, as `{"doctype": <str>, "name": <str>}` (a pair `(doctype, name)` is taken too). It must be submitted, readable by the person, and reconciled with the row: a row of its table Bank Transaction Payments names it.
- `shown`: what the person saw, a dict with exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `candidates` | list of dict | the candidates the person was shown, at most 50, in the order shown |
| `chosen` | int, list of int or None | the index in `candidates` of the one the person chose, from 0; a list of the distinct indexes when the person chose several, such as the invoices one payment pays, in the order chosen, at least one; `None` when the person chose none of them, such as a posting to an account. Every chosen candidate is recorded and marked as chosen in the readable form of the decision |
| `preview_digest` | str | the digest of the preview the person saw before posting, 1 to 128 characters; the workbench defines how it computes it |

Each candidate is a dict with exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `rank` | int | its rank, from 1; candidates of equal rank have the same |
| `kind` | str | what it is, as a plain name: lower-case words joined by `_`, in groups joined by `.`, such as `invoice`, `voucher` or `bank.fee` |
| `reference` | dict or None | the document it names, `{"doctype": <str>, "name": <str>}`, or `None` |
| `reasons` | list of str | its reasons as the person read them, at most 20, each 1 to 500 characters |

A key not named here is refused.

**Result.**

| Key | Type | Meaning |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | the name of the decision by hand that records the voucher |
| `created` | bool | `True` when it was recorded now; `False` when a decision by hand that stands already records this voucher for the row, which is returned and left as it was |

**What it does.** It records a decision by hand as the next generation of the row, with the facts of the row as the accounting pack reads them, the voucher, what the person was shown, the person and the time. An open proposal of the row is superseded by it in the same step: it is no longer open, `proposals` gives `None` for the row, `confirm` refuses it with `superseded`, and its form says that a person did it by hand. A second call with the same voucher records nothing and returns the same decision; a call with another voucher, such as the second voucher of a row reconciled in two steps, records a new decision.

**Fail closed.** `record_manual` returns nothing it cannot record: it raises. A refusal raises `frappe.ValidationError` (the subclass `automatisierungsbote.integrations.bankbote.Refused`) whose attribute `reason` is the reason code and whose message is its sentence; the workbench reads `getattr(error, "reason", None)` and need not import the class. Any other exception, such as one of the database, can be raised too. Whatever is raised, nothing was recorded, and the workbench rolls back its own posting, for example to the savepoint it took before posting, so that no voucher stands without the entry in the log.

**Refusals,** in this order: `invalid_input` (`bank_transaction` is not a non-empty string), `row_not_found`, `row_not_writable`, `result_invalid`, `voucher_not_found`, `voucher_not_on_row`, `shown_invalid` (its message names the part that is wrong: `shown`, `candidates`, `chosen` or `preview_digest`), `recorded_meanwhile` (another decision about the row was recorded at the same moment; try again).

**Rights.** Read and write on the Bank Transaction and read on the voucher. No role of Automatisierungsbote: whoever may reconcile the row by hand has it recorded.

## record_undo(bank_transaction, result, reason)

Records in the decision log that the person undid, where it was posted, a voucher that a decision by hand records for a row: the voucher was cancelled, or it was taken off the row. The workbench calls it after it cancelled or unreconciled the voucher, in the same transaction. Afterwards the row is open for the engine again ([Data model](data-model.md#decisions-by-hand)).

**Arguments.**

- `bank_transaction`: the name of the row.
- `result`: the voucher that was undone, as `{"doctype": <str>, "name": <str>}` (a pair `(doctype, name)` is taken too): the voucher a call of `record_manual` named for the row.
- `reason`: a non-empty string, why the voucher was undone; stored as the reason for the undo, without the spaces around it.

**Result.**

| Key | Type | Meaning |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | the name of the decision by hand that records the voucher |
| `recorded` | bool | `True` when the undo was recorded now; `False` when the decision by hand of this voucher was recorded as undone already, which is returned and left as it was, with the person, time and reason of the first call |

**What it checks.** Under the lock of the row it checks what it is told: the person may read and write the row; the voucher is cancelled, does not exist any more, or is no longer reconciled with the row (no row of its table Bank Transaction Payments names it); the person may read the voucher where it still exists; and a decision by hand about the row records exactly this voucher. Where two decisions by hand record the voucher, such as one recorded again after an undo, the one that stands is the one undone.

**What it does.** It marks the decision by hand as undone with the person, the time and the reason, in the fields Undone By, Undone At and Reason for the Undo, as the app's own Undo marks a decision of a rule. Nothing else of the decision changes: its canonical form and digest stay as they were made, and Verify still finds it valid. The decision stays executed and keeps its voucher, so that the log shows what was posted and that it was taken back. From then on it no longer counts as executed for the row:

- The row is open for the engine again. The sweep schedules its next evaluation within its period of 15 minutes, in the generation after the highest one of the row ([Engine](engine.md#the-sweep)), and Evaluate Again is allowed again; that evaluation follows the rules of any evaluation, in Automatic it may post. A proposal it records is open: `proposals` gives it, `confirm` posts it, and the sweep looks at it again as at any open decision.
- A proposal of the row that the decision by hand superseded stays superseded: it is never confirmed, and `proposals` gives `None` for the row until the next evaluation.
- A row on which a decision of a rule was ever executed, also one undone since, is not taken up by the sweep by itself, as for any row: a person asks for it with Evaluate Again.
- The decision reads Done by Hand, Undone, with the headline "Done by hand and undone" and who undid it, when and why under What happened. It is neither an automatic posting nor an open proposal: the reports leave decisions by hand out, and the review queue never holds one.

`record_manual` with the same voucher afterwards records a new decision by hand, as the voucher was reconciled with the row again.

**Fail closed.** Like `record_manual`, `record_undo` raises `Refused` for whatever it cannot record, and the workbench rolls back its own undo, so that no voucher is taken back without the entry in the log.

**Refusals,** in this order: `invalid_input` (`bank_transaction` is not a non-empty string), `row_not_found`, `row_not_writable`, `result_invalid`, `reason_missing`, `voucher_not_found` (the document type does not exist, or the person may not read the voucher), `voucher_still_on_row`, `not_recorded_by_hand`.

**Rights.** Read and write on the Bank Transaction and read on the voucher where it exists. No role of Automatisierungsbote, as for `record_manual`.

## rule_draft(decision)

Saves a draft of a rule made from a decision, through the app's own drafting (Create Rule from This Decision): a rule of the decision's company in the mode Shadow, on the trigger of the row, with conditions on the facts that identify the row (its direction and the party type of the counterparty, and the first known of the counterparty's party, IBAN, creditor id, mandate reference and name), the action the voucher suggests and a key. Its parameters stay empty apart from those the voucher suggests, such as the account of a posting to a fixed account, and its title is "Made from decision" with the name of the decision. Nothing is released.

**Argument.** `decision`: the name of a decision on which no rule matched, or whose row a person posted, such as the decision returned by `record_manual`.

**Result.**

| Key | Type | Meaning |
|---|---|---|
| `ok` | bool | `True` |
| `rule` | str | the name of the new Automation Rule, to open its form |
| `notes` | list of str | sentences for the person, such as a fact that is no condition but may help |

**Refusals,** in this order: `invalid_input`, `role_missing`, `decision_not_found`, `rule_not_permitted`, `rule_draft_refused`, `no_trigger`, `no_action` (the voucher suggests no action of the pack; the person makes the rule from the form of the decision and chooses the action there), `draft_invalid` (the rule could not be saved; the message ends with the reason).

**Rights.** The role Automatisierungsbote Reviewer or Automatisierungsbote Manager, read on the decision and create on rules of the company. Only a manager releases the draft.

## Reason codes

| Code | Methods | What is wrong |
|---|---|---|
| `invalid_input` | all but `describe` | an argument does not have the form described here |
| `too_many_rows` | `proposals` | more than 200 names |
| `role_missing` | `confirm`, `reject`, `rule_draft`; `actions` of a proposal | the person has neither the role Automatisierungsbote Reviewer nor Automatisierungsbote Manager |
| `decision_not_found` | `confirm`, `reject`, `rule_draft` | the decision does not exist or the person may not read it |
| `not_a_proposal` | `confirm`, `reject` | the decision is no open proposal (for `reject`: no proposal or candidate) |
| `already_reviewed` | `confirm`, `reject` | a person confirmed, changed or rejected it already |
| `already_executed` | `confirm`, `reject` | it is executed already |
| `no_preview` | `confirm`; `actions` of a proposal | it has no voucher to post |
| `no_single_rule` | `confirm`; `actions` of a proposal | it rests on more than one rule |
| `superseded` | `confirm` | a later decision about the row supersedes it, such as a decision by hand |
| `subject_handled` | `confirm` | another decision about the row was executed and is not undone |
| `preview_changed` | `confirm` | `preview_digest` is not the digest of the stored preview |
| `rule_not_released` | `confirm`; `actions` of a proposal | the rule is no longer released with the hash the decision names |
| `confirmation_failed` | `confirm` | the app's confirmation refused or failed; nothing was posted |
| `reason_missing` | `reject`, `record_undo` | the reason is empty |
| `row_not_found` | `record_manual`, `record_undo` | the Bank Transaction does not exist or the person may not read it |
| `row_not_writable` | `record_manual`, `record_undo` | the person may not write the Bank Transaction |
| `result_invalid` | `record_manual`, `record_undo` | `result` names no document type and name |
| `voucher_not_found` | `record_manual`, `record_undo` | the voucher does not exist, is not submitted, or the person may not read it; for `record_undo`: its document type does not exist, or the person may not read it |
| `voucher_not_on_row` | `record_manual` | the voucher is not reconciled with the row |
| `shown_invalid` | `record_manual` | `shown` does not have the form described here |
| `recorded_meanwhile` | `record_manual` | another decision about the row was recorded at the same moment |
| `voucher_still_on_row` | `record_undo` | the voucher is submitted and still reconciled with the row |
| `not_recorded_by_hand` | `record_undo` | no decision by hand about the row records the voucher |
| `rule_draft_refused` | `rule_draft` | a rule matched the decision, and no person posted its row |
| `no_trigger` | `rule_draft` | no trigger of a pack reads documents of the decision's type |
| `no_action` | `rule_draft` | the voucher suggests no action |
| `rule_not_permitted` | `rule_draft` | the person may not create rules of the company |
| `draft_invalid` | `rule_draft` | the draft could not be saved |
| `proposal_not_shown` | `actions` of a proposal | the proposal cannot be shown, so it is neither confirmed nor rejected here |

The sentences are the English source texts in `automatisierungsbote/messages.py` (`PROVIDER_REFUSALS`), with their German rows in `translations/de.csv`.

## What confirming needs

Confirming and rejecting need the role Automatisierungsbote Reviewer or Automatisierungsbote Manager, as in the desk. The reviewer is meant for a bookkeeper who works through proposals: it confirms, changes, rejects and undoes decisions, has rows evaluated again and saves drafts of rules, but writes, releases and retires no rule, changes no mode and no settings ([Operation](operation.md#roles), [Data model](data-model.md#who-may-do-what)). The manager can do all of that too. Without either role the workbench shows the proposal with its buttons closed and the sentence of `role_missing`, which names both roles. Posting by hand, `record_manual` and `record_undo` need no role of Automatisierungsbote.

## Versioning

- The provider speaks exactly one interface version and says which in `describe`. The workbench keeps the set of versions it supports and uses the provider only for one of them.
- **Within interface 1** a result may gain keys, and a refusal may come with a reason code this page does not name yet; the workbench ignores keys it does not know and shows the `message` of a code it does not know. A method may also accept an argument in a form it refused before. A method may be added: it is optional, `describe` lists it in `functions`, and a consumer tolerates its absence, as with a provider that does not have it yet. Nothing else changes within interface 1.
- **Interface 2** is needed for anything else: removing or renaming a key, changing its type or meaning, a value it no longer has, a new required argument, a method removed or renamed, refusing what was accepted, or other transaction semantics. The workbench sends only the keys this page names, so that a provider of interface 1 never refuses them.

## A fake provider for tests

A test of the workbench can register a provider of its own under the hook, such as this one, which answers every method in the shapes above:

```python
class FakeProvider:
	def describe(self):
		return {
			"app": "automatisierungsbote",
			"version": "0.0.0",
			"interface": 1,
			"functions": [
				"confirm",
				"describe",
				"proposals",
				"record_manual",
				"record_undo",
				"reject",
				"rule_draft",
			],
		}

	def proposals(self, bank_transactions):
		if len(bank_transactions) > 200:
			return {"ok": False, "reason": "too_many_rows", "message": "At most 200 rows."}
		return {"ok": True, "rows": dict.fromkeys(bank_transactions)}

	def confirm(self, decision, preview_digest):
		return {"ok": True, "decision": decision, "voucher": {"doctype": "Journal Entry", "name": "JV-1"}}

	def reject(self, decision, reason):
		return {"ok": True, "decision": decision}

	def record_manual(self, bank_transaction, result, shown):
		return {"ok": True, "decision": "decision-1", "created": True}

	def record_undo(self, bank_transaction, result, reason):
		return {"ok": True, "decision": "decision-1", "recorded": True}

	def rule_draft(self, decision):
		return {"ok": True, "rule": "bank.example-1", "notes": []}
```

A proposal in `rows` of such a fake has the keys of the table under [proposals](#proposalsbank_transactions); a fake of `record_manual` or `record_undo` that refuses raises an exception with the attribute `reason`.
