# Delivery pack

[Deutsch](../de/delivery.md)

The delivery pack (`automatisierungsbote/packs/delivery/`) has one action, `delivery.send_file` (Send File via HTTP): it sends one file of a case as a form over HTTP to a [delivery target](operation.md#delivery-targets) and posts nothing in the books. The pack declares no trigger of its own; a rule of any trigger whose facts name a File may use the action. What the action is without Frappe is `sending.py`, covered to 100 % by the tests without a bench; what it does on a site is `delivery_site.py`.

## The action

The action declares `posts=False` and `compared=False` ([Rule model](rules.md#hit-rate-gate)): its shadow decisions are never compared, and its rule goes from Shadow to Automatic without the hit-rate gate. Its parameters:

| Parameter | Type | Meaning |
|---|---|---|
| `target` | link to Automation Delivery Target | where the file is sent; a disabled target is not offered |
| `file_fact` | text, one line | the fact of the trigger that names the File to send; saving the rule refuses a fact the trigger does not declare with the document type File |
| `file_field` | text | the form field that carries the file, `file` if empty |
| `path` | text | appended to the path of the base URL, such as `api/documents/`; it may use the facts of the trigger as `{fact}` |
| `fields` | text | one form field per line as `name: value`; a value may use the facts of the trigger as `{fact}` |

A rule on the trigger of an inserted Bank Statement of the [accounting pack](accounting.md#bank-statements) names `statement_file` as `file_fact`, and may file the statement by its facts, such as the path `{statement_company}/{statement_year}/` and the field `bank: {statement_bank}`.

The placeholders of `path` and `fields` are the facts of the trigger of the rule; saving the rule refuses one the trigger does not declare and a brace that is not part of a placeholder ([Rule model](rules.md#parameters)). A date is written as `2026-11-30`, a number exactly, a check as `true` or `false`.

## The preview and the check

The preview names the target, the File, the form field of the file, the path and the form fields with the facts put in, and the key of the rule; it never holds the header or the secret of the target. What is not known is a blocker: no target, no fact of the file or a fact without a value, a placeholder whose fact is not known, a path that would leave the base URL, a line that is no `name: value`. The check `delivery.complete` (What is sent where is known) fails with the first blocker, so such a case is at best a proposal, and a person cannot confirm it either. A person reads the proposal as "the file … to …", with the path and the form fields below it.

A path stays below the base URL: it is relative and holds no scheme, no step `.` or `..`, no empty step, no query or fragment, no backslash and no encoded dot, slash or backslash. The address is compared with the base URL at its boundary, as scheme, host, port and a path that starts with the base path up to a slash, never as a prefix of the text, so that `https://archive.example.com.example.net` is no part of `https://archive.example.com`.

## Sending

Executing the action sends as its very last step. Before, it refuses with a sentence that says nothing was sent when the preview has a blocker, the target no longer exists or is disabled, the path does not stay below the base URL the target has now, the target names a header but holds no secret, or a decision of the same rule that is executed and not undone has sent the same File already. The secret is read only then, sent in the header the target names and in no other place: neither the preview, the note, a message nor a log names it.

The request is a `multipart/form-data` POST with the file and the form fields, the header `Idempotency-Key` (the SHA-256 of the key of the rule and the SHA-256 of the content of the file), TLS verification, a connect timeout of 10 and a read timeout of 60 seconds, and without following a redirect. An answer of 2xx is a delivery. While certainly nothing reached the target, because no connection was made or it answered 429 or 503, the action tries again after 2, 5 and 10 seconds; any other answer, a timeout while the answer was awaited and every other error fail at once and are not tried again, because the file may have arrived. A failed delivery says that the file may have arrived all the same and to check at the target before confirming again; the engine records it as `execution_failed`, and a person decides.

## What the decision keeps

The executed decision names the File it sent as what it created, and its answer as a comment: the HTTP status and, where the target returns one, the id it gave the file, as the body of its answer or as its field `id`. An id that holds the secret or is part of it is left out. The decision reads in the words of sending: "Sent: …", "Would be sent: …" in Shadow, and "nothing was sent".

A delivery cannot be taken back here: Undo refuses, the decision stays executed, and the file is removed at the target.
