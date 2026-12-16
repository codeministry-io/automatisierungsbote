# Delivery pack

[Deutsch](../de/delivery.md)

The delivery pack (`automatisierungsbote/packs/delivery/`) has two actions: `delivery.send_file` (Send File via HTTP) sends one file of a case as a form over HTTP to a [delivery target](operation.md#delivery-targets), and `delivery.send_mail` (Send File by Mail) sends one as the attachment of a mail ([Sending by mail](#sending-by-mail)). Both post nothing in the books. A rule of any trigger whose facts name a File may use the actions; the pack has one trigger of its own, for a document that is also booked ([Outgoing documents](#outgoing-documents)). What the actions are without Frappe is `sending.py` and `mailing.py`, covered to 100 % by the tests without a bench; what they do on a site is `delivery_site.py`.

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

## Sending by mail

`delivery.send_mail` declares `posts=False` and `compared=False` as well. Its parameters:

| Parameter | Type | Meaning |
|---|---|---|
| `target` | link to Automation Delivery Target | a target of the transport Mail: its email account sends, its recipient receives |
| `file_fact` | text, one line | the fact of the trigger that names the File to send |
| `source_fact` | text, one line | the fact that names what is delivered, such as the invoice a file belongs to; without it the content of the file is the source |
| `not_before` | text, `YYYY-MM-DD` | the first day on which anything is sent; without a day that reads, the proposal is never certain |

Every parameter is the rule's alone: a person who reviews a proposal confirms or rejects it and cannot change where, when or as what it is sent. No condition of the rule may test the fact of the file or one of the three that go with it ([Rule model](rules.md#hit-rate-gate)).

The fact of the file comes with two others of the same name: `<fact>_digest`, its SHA-256, and `<fact>_kind`; `<fact>_problem` may say why the file is not known. The preview names the target, the File, its SHA-256, the source and the first day, never the recipient. Four checks say in every mode, also in Shadow, what would keep it from being sent:

| Check | Fails when |
|---|---|
| `delivery.mail_complete` | something is missing in the rule or the facts, or the file is of a kind that is never sent |
| `delivery.started` | the first day has not come; the case is taken up by itself on that day |
| `delivery.ready` | the target, its account or its recipient cannot be used, the account neither uses SSL nor STARTTLS, the site does not send, or the source was sent to the address before |
| `delivery.archived` | the archive the rule names says so ([Asking an archive](#asking-an-archive)) |

**Which site sends.** A site sends files by mail only when its configuration names the site itself: `bench --site <site> set-config automatisierungsbote_mail_site <site>`. The key lies beside the database, so the data restored into another site do not send there. A complete copy of a site under the same name, with its configuration, is not recognised: take the key out of it. `mute_emails` is respected as well.

**The connection.** The mail goes over SSL or STARTTLS, and the certificate of the server is checked against the authorities of the system. Frappe's own connection does not check it, so the pack opens its own with the account's server and login.

**Right before sending** the document and the file are read again ([Engine](engine.md#when-an-action-cannot-begin-or-must-not)). A cancelled invoice, a file that is gone, another file or other content is refused. A mail server that cannot be reached is tried again up to five times, only as long as nothing was handed over.

Only a PDF or a TIFF is sent, judged by the content and not by the name, and always unchanged; any other file is refused, and nothing is converted. For a picture the PDF an archive made of it may be sent instead ([Asking an archive](#asking-an-archive)). The mail has one recipient and one attachment, whose name carries the source: the name of the document, or the first 16 digits of the SHA-256 of the file.

**A source reaches an address once.** The key of a delivery is the SHA-256 of the address and the source. It follows neither the bytes that are sent, so that an invoice printed anew is the same delivery, nor the rule or the delivery target, so that another rule or a target made again does not send a second time. Before the mail is handed over, a mark with this key is written on a database connection of its own and committed at once; its name is the primary key of its table, so of two workers only one sends. The mark is a Comment that refers to the DocType of the delivery targets and holds the state, the target, the File, the source and the rule, but no address. Removing the app removes the marks.

- The server took the mail: the mark says so, and the decision keeps the name of the attachment and the Message-ID.
- The server refused it, with a code from 400 to 599 once the message was sent, or no connection was made: nothing left, no mark stays, and it can be sent later.
- The connection broke after the mail was handed over, the answer was neither a yes nor a clear refusal, or the worker died: it may have arrived. The mark stays, and the delivery is refused from then on, with the day of the attempt. It is never sent again by itself.

**A person settles a mail whose end is not known.** A quarter of an hour after such a mail was handed over, the form of its decision says so to a reviewer and offers two buttons under Mail, each with a reason (`deliveries.py`):

- **It Arrived**: the mark counts as sent from then on, and the delivery is refused as sent already. The proposal itself is rejected as any other.
- **It Did Not Arrive**: the mark is released. Nothing is sent by that; the next confirmation of the proposal sends the mail once more, and of two workers again only one. The form says that the recipient has the document twice if it did arrive after all.

Of two reviewers who settle the same mail at the same time one does; the other is told that it is settled.

Who settled it, when and why is kept in the mark, also after it was sent again, and as a comment on the decision.

The mail goes straight over the connection of the email account and not through Frappe's queue, because the queue keeps the recipient in clear text and sends a mail again by itself that it lost sight of. A message of the mail server is reduced to its kind and its code, since a server repeats the address it refuses.

## Asking an archive

A file may come to the site long after it was received, such as when a site is filled again, so the day it arrived here does not say whether it is still to be sent. A rule of `delivery.send_mail` may name an archive, which is asked for the document with the SHA-256 of the file and for the moment it took that in (`archive.py`).

| Parameter | Type | Meaning |
|---|---|---|
| `archive` | link to Automation Delivery Target | the archive: a target of the transport HTTP with its header and secret; without one nothing is asked |
| `archive_path` | text, one line | where it searches, below its base URL |
| `archive_field` | text, one line | the name under which the SHA-256 is asked for |
| `archive_file` | text, one line | where it hands out its PDF of a picture, with `{id}` for the document; without it a picture is refused |
| `archive_since` | text, a moment with its time zone | what the archive took in from then on is sent |
| `archive_left_out` | lines | the SHA-256 of each file that is never sent |
| `archive_taken_in` | lines | the SHA-256 of each file that is sent although the archive took it in before |

The answer is read as JSON: `count`, and in `results` one document with `id` and `added` that carries the SHA-256 in one of its values. An archive that does not know the field of the search answers with any document; that one is not believed. The check `delivery.archived` asks each time the case is evaluated, reads only, follows no redirect and waits at most 5 seconds for the connection and 20 for the answer, which may hold 8 MB. An archive that left two questions of a job without an answer is not asked again in it. Its reasons are kept apart by what becomes of the case:

| Reason | What it means | What happens |
|---|---|---|
| `archive_unreachable`, `archive_cut_short` | no answer, or 408, 425, 429 or 5xx; or a PDF that breaks off | passes by itself: the case stays an open proposal, and the [sweep](engine.md#the-sweep) asks again |
| `archive_none`, `archive_several` | the archive holds no document of the file, or more than one | it is asked again as well, since the document may still come; after 60 days a person looks |
| `archive_other` | the document it answered with does not carry the SHA-256 | a person corrects the field of the search |
| `archive_no_pdf` | it hands out no PDF of a picture | a person looks at the archive |
| `archive_refused`, `archive_unreadable`, `archive_target_unusable` | it refused the question, its answer does not read, or the target cannot be used | a person corrects the target or the rule |
| `archive_not_due`, `archive_left_out` | taken in before the moment, or left out by the rule | it is not sent and not looked at again; to send it all the same, name it in `archive_taken_in` of a new version of the rule and press Evaluate Again |

A picture is sent as the PDF the archive made of it, of at most 25 MB; whether there is one shows with the check. What is delivered is still the picture: the key and the name of the attachment follow the SHA-256 of the picture, so a PDF the archive makes anew with other bytes is not sent a second time.

## Outgoing documents

The engine makes one decision per document, and two rules that match the same document only propose ([Outcomes](rules.md#outcomes)). A rule that sends a file of the intake would therefore stop the rules that book it, which is why no fact of the intake names a File and such a rule cannot be saved. So a document that is booked and sent is put on the site twice: into `Home/Incoming Documents`, where the rules that book read it, and into `Home/Outgoing Documents`, where only rules that send do.

The trigger `delivery.file_placed` (`outgoing.py`) is the insert of a File that is not attached to a record in that folder or below it. The intake never takes such a file, and the trigger takes none of the intake, so no file is a case of both. What a file is stays as the first decision says that holds the facts of the file; until there is one, its folder says it: a person who moves a file to be sent does not make it one to book, nor the other way round, and it keeps its company. A copy in the one folder is no copy of a file in the other ([Which file is a case](documents.md#which-file-is-a-case)).

A sub-folder with the name of a company names the company; for a file in the folder itself it is the default company of the person who placed it. A file in a sub-folder that names no company, or of a person without a default company, moves to `To Clarify` below the folder with a comment that says why, and is not sent for another company; a file of a company that does not evaluate it gets a comment as well. The app makes the folders on install and with a migration, and takes them away with the app when they are empty.

| Fact | Type | Value |
|---|---|---|
| `delivery_file` | text, a File | the file |
| `delivery_file_name` | text | its file name |
| `delivery_company` | text, a Company | its company |
| `delivery_date` | date | the day it was placed |
| `delivery_file_kind` | code | `pdf`, `tiff`, `image` or `other`, by its content |
| `delivery_file_digest` | code | the SHA-256 of its content |

Frappe keeps equal content once for all its File records. Deleting or moving the one leaves the content of the other.
