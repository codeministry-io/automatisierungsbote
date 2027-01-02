# Documents pack

[Deutsch](../de/documents.md)

The documents pack (`automatisierungsbote/packs/documents/`) is the chain from a file that arrives in the incoming folder to a purchase invoice. This page describes the whole chain: the intake (the folders, how a file becomes a case, which company and which day it belongs to, how files that arrive together are one case), how the readings of a document are settled into a record, the account of each line, the two questions as one chain, and what the actions, the checks, the comparer and the starter rules make of it, with what a person sees at each outcome.

The pack is called "Documents" ("Belege" in German). It is registered in `packs/documents/__init__.py`, which names what each part of the chain declares in one function (`intake_declarations` for the intake), so that a part is added by naming its function in `declarations`. It declares the trigger `documents.file_received`, the fact providers `documents.intake` and `documents.document`, the prompt templates `documents.structure` and `documents.line_accounts` and the context blocks of both (`question_declarations`), and the actions that draft the invoice, attach a document and file it away, with their checks and the comparer (`action_declarations`: [Actions](#actions), [Checks](#checks), [The comparer](#the-comparer)); its rules are the [starter rules](#the-starter-rules) a company loads.

## The folders

The intake uses two folders of the file manager, both private. They are made when the app is installed and, on a site that had the app before, by the patch `make_incoming_folders` at the next migrate; a folder that exists is left as it is.

- **Incoming Documents** (German title "Belegeingang") is where files arrive.
- **To Clarify** (German title "Zu klären") lies in it and holds a file the intake could not place, with a comment on the file that says why. Nothing in it is a case. A person who moves a file back into the incoming folder has it picked up by the next sweep.

The folders are ordinary Files with `is_folder`; the app adds no DocType and no field. The German title comes from the translation of the folder name, not from a second folder. Removing the app removes the two folders when nothing lies in them, and leaves the documents of a person alone.

Below the incoming folder:

- a sub-folder named exactly like a company is the **folder of that company**;
- any other sub-folder, directly below the incoming folder or below the folder of a company, is one **bundle** ([below](#bundles));
- a file that lies in the incoming folder or in the folder of a company itself is a bundle of one.

## Which file is a case

A File inserted into the incoming folder starts an evaluation through the insert event (`after_insert`, [Engine](engine.md#the-hook)). The filter of the trigger reads the file's own fields: it is a case when it is no folder, is not attached to a record, and lies in the incoming folder or below it but not in To Clarify. The app never writes into the incoming folder; a page it renders or a file it attaches to a record is attached or lies elsewhere, and so is never a case. In a bundle folder the filter asks the database once, to find out whether the file leads its bundle.

## Company and day

A File has no company and no date, so the trigger computes both. The pack is active for the companies whose settings allow model steps; those are the **candidates**.

- **The company the document starts in.** With one candidate, that company. With several: the company whose folder the file lies in (a sub-folder of the incoming folder named exactly like the company, which the pack never makes by itself; the upload action of the pack stores into the folder of the company the person chose); else, for a file in the incoming folder and for an entry of the framework's upload queue, the default company of the person who uploaded it, which is the company ERPNext itself puts into a new purchase invoice of that person (their default, else the global default), provided it is a candidate. Where none of this names a company the document does not start: a file is moved to To Clarify when it is inserted, with a comment that names the reason (`company_unknown` or `company_none`), and an entry of the upload queue waits with a comment that says so; no evaluation starts.
- **The company the document belongs to.** After the reading, the fixed rules' comparison "addressed to the company" is made for every candidate (by VAT ID or by name, legal form aside). If the document is addressed to the company it started in, it stays, also where other candidates share that VAT ID (parallel-run copies of one legal entity). If it is addressed to exactly one other candidate, the case moves: it is evaluated again in that company, with its rules, accounts, tax templates, suppliers and history, and only that decision is recorded; it says which company the file was uploaded for and which it is addressed to (the row *Company of the document*). If it is addressed to several candidates by one shared VAT ID and the start is not among them, it is held (`addressee_ambiguous`) and the decision names the candidates. If it is addressed to none, the fixed rules hold it as before. A move is never silent.
- **The reading is not repeated.** The reading of a document is a fact about the document: it is used again in the other company where the models and their setup are the same (`PromptTemplate.company_facts` keeps the master data of the company the reading was asked in out of the comparison). Where the models of the two companies differ, the reading is asked again with the models of the company the document belongs to, because the gate of its rules counts the readings of those models. A document that is an e-invoice is read from its data and costs no reading at all, unless the company cross-checks its e-invoices ([below](#cross-checking-e-invoices)). A PDF without data is read once, in the company it started in, which is what lets the addressee decide.
- **Where the starting company has no rule that reads documents** the engine never gets as far as the reading, and the document is not moved.
- **Day:** the day the file arrived, the day it was made. The company's Evaluate From applies to it as to any document.

For the sweep the trigger names a query (`Trigger.missed`): the files that arrived from Evaluate From in the folder of the company and, where the company is a candidate, those in no folder of a company and the files of the upload queue; the engine adds the exclusion of the files that have a decision and asks the filter and the company again for each, so that the sweep of a company takes only the documents that start in it.

## Bundles

Files that arrive together are one case, not several: a PDF and a separate XML of the same invoice are one document. A bundle has no record of its own. It is the sub-folder and the files in it, and the **lead** is the first file of the folder by the time it was made and then its name, so that of two files with exactly the same time the one with the lower name leads. The hook, the job and the sweep all order the folder this way, so a bundle has one lead and gets one decision. Only the lead is a case; the evaluation reads the other files as its members and records them in the decision, so that one decision covers the bundle.

How files come to be in one folder:

- **Upload from the list of Purchase Invoices:** the action Upload Documents sends all files of one upload in one request, and the server stores them in a new sub-folder of the folder of the company, `Upload <date> <time> <token>`, in one transaction, so that the evaluation that follows the commit sees the whole bundle.
- **A sub-folder made by a person:** files put into one sub-folder one after another are one bundle; the lead is the first of them. Such a bundle is not evaluated while its files arrive: the hook schedules nothing for it, and it is evaluated only when no file has been added to the folder for 3 minutes (`SETTLE_SECONDS`), by the next sweep. A file that arrives after the lead was evaluated is a member of a bundle that has a decision already and is not evaluated again by itself.
- **Later, the attachments of one e-mail** ([below](#the-e-mail-path)).

### What each file of a bundle is

The decision records, for each file of the bundle, its File, its name, the SHA-256 of its content, its role and the reason where there is one (`bundle_files`). The reader of e-invoices (`einvoice.read`) decides the role:

- `data`: an XML file that is an e-invoice of EN 16931 (CII or UBL);
- `embedded_data`: a PDF that carries such an XML;
- `unreadable_data`: an XML file that cannot be read; the reason is that of the reader (`not_xml`, `doctype`, `not_an_einvoice`, `too_large`, or `no_content` for a file that was not read);
- `document`: a PDF without an XML, or an image; a PDF whose embedded XML cannot be read is a `document` too, with the reason of the reader (`not_xml`, `doctype`, `not_an_einvoice`), because the PDF is the document it shows and is read as such;
- `other`: anything else.

An XML file that cannot be read never lets the bundle pass silently: the bundle is held with the code `xml_unreadable`, which is the fact `bundle_hold`. A bundle with more than 50 files is read up to 50 and held with `bundle_too_large`. Pairing a PDF with its separate XML by number and totals, and what to do when they differ, belong to the parts that read and decide; the roles are what they start from.

### Facts

| Fact | Meaning |
|---|---|
| `intake_file_name` | The file name of the lead. |
| `bundle_size` | How many files the bundle has. |
| `bundle_data_files` | How many of them carry an e-invoice. |
| `bundle_files` | The files of the bundle as JSON, each with File, name, role, hash and reason. |
| `bundle_hold` | Why the bundle is held: `xml_unreadable` or `bundle_too_large`; empty otherwise. |

### Filing by hand

Make one sub-folder for each bundle of documents (the PDF and the XML of an invoice, or the attachments that belong together) and put its files in. The bundle is evaluated once the folder has been quiet for 3 minutes, and the sweep that takes it up runs every 15 minutes, so it is evaluated between 3 and 18 minutes after the last file arrived (on average about 10 minutes). Adding a file to the folder restarts the wait while the bundle has no decision. A single file put directly into the incoming folder or into the folder of a company, and an upload from the list of Purchase Invoices, are evaluated at once and do not wait.

## What happens to a file

1. The file is inserted into the incoming folder, by an upload, by the file manager or by a patch. If its company cannot be told, it moves to To Clarify with a comment, and nothing more happens.
2. Otherwise the hook schedules the evaluation for after the commit, for the company and the day computed as above, except for a bundle a person made, which waits to settle; the sweep schedules every 15 minutes the files the hook missed and the bundles that have settled.
3. The job reads the files of the bundle, gives the facts above to the engine and evaluates the rules of the company on the trigger `documents.file_received`.
4. With no rule released for the trigger, the result is the decision `none` with the reason `no_rule_matches`: a clean decision, not an error. It is recorded once for the file, and neither the sweep nor a second look at open decisions records another one while nothing changes.

Starter rules, templates and actions of the chain are added by the parts that build them; a rule on this trigger is written and released as for any other ([Rule model](rules.md)).

## Upload from the list of Purchase Invoices

The list of Purchase Invoices has the action **Upload Documents**. Its dialog asks for the company (the user's default is preset) and takes several files, chosen or dropped. One upload takes at most 50 files of the types PDF, XML, PNG, JPEG and WEBP, each at most 25 MB; a file that is not taken refuses the whole upload before anything is written. The method `automatisierungsbote.documents_upload.upload_documents` needs the right to make Purchase Invoices and to read the company, and stores the files as private Files in the new bundle folder.

## The upload queue of the framework

Frappe's own upload (the list of Purchase Invoices offers *Add Purchase Invoice, Upload*, and the review of the files that wait) puts a file in the DocType **Attachment Queue**: an entry with the target DocType, the file and, once it is filed, the document made from it (`created_document`). A waiting entry for a Purchase Invoice is an incoming document of the pack, a case like a file in the intake: the same trigger, readers, consensus, fixed rules, actions, modes and decisions. The source exists only where the framework has the DocType, which the pack finds by the data (a File attached to it, its table), not by a version.

- **Several companies.** Where several companies allow model steps, an entry starts in the default company of the person who uploaded it (see [Company and day](#company-and-day)) and the addressee of the document may move it to another candidate. Where that default is none of the candidates, the engine makes no decision for the entry and it stays untouched in the queue with one comment that says so, because a person who opens it through the framework's review finds the reason there. Where no company allows model steps the pack is off and the entry gets no comment.
- **One file.** An entry is one file; it has no bundle. The facts name it (`queue_entry`), and the decision of the document links the entry.
- **Company and day.** The queue has no company. The company of an entry is chosen as that of a file that lies in the intake itself, in no company folder: the one company that allows model steps ([Company and day](#company-and-day)). The day is the day the file was uploaded. The source is therefore active only where the intake is: for a company with evaluation switched on and model steps allowed.
- **Which hook.** The framework attaches the file to the entry when the entry is saved; the pack's hook on the entry's change runs after that and hands the file to the engine like a file that arrives in the intake. The sweep takes waiting entries without a decision as it takes files of the intake.
- **Filing.** Where a draft is made, or a document is attached to an invoice that exists, the pack files the entry through the framework's own `link_to_document` (never by writing `created_document`), so that the notice "n uploaded files are waiting for review", the picker and the claim stay true. The entry's File stays on the entry; the invoice gets a File record of its own for the same stored file, once. The pack does not move the file and does not make a second copy. An entry that a person filed meanwhile is refused with the framework's reason, and nothing is made.
- **A held document** leaves the entry waiting. The decision carries the reason and links the entry, and the entry gets a comment that says why, so a person who opens it through the framework's review finds it there. The review itself is the plain framework form, filled from the pack's reading: the supplier, the number and the date, only into fields that are empty (`public/js/purchase_invoice.js`, `documents_upload.queue_prefill`; it uses the entry in the route, which the framework itself reads, and nothing of the framework is patched).
- **A document that is no invoice** is not filed away: the framework has no way to dismiss an entry, and an upload of a person is never deleted without them. The entry stays in the queue with a comment that says it is no invoice, and the person deletes it or files it. Deleting an entry whose file the rules have read works: a decision keeps a document from being deleted while it exists, but the deletion of an entry deletes its own File first (`release_entry_file`), because deleting is the upload queue's only way to dismiss an entry. The decision stays and then points at a File that is gone: it gets a comment "The uploaded file was deleted on <date> by <user>", the sweep and the recheck skip it, the comparison of a shadow decision skips it (logged as `comparison_subject_gone`), asking for a new evaluation is refused with "The document File … of the decision does not exist", and a confirmation of a proposal that still names the file is refused with a sentence that the file was deleted.
- **A duplicate, or a document for an invoice that exists,** files the entry against that invoice through `link_to_document`.
- **A draft that a person deletes** returns the entry to the queue (the framework's hook on the deletion). The copy of the file goes with the draft, the entry's File stays, and the entry gets a comment that the draft was deleted and the upload waits. The case already has a decision, so the sweep does not read the entry again; it is read again only when a person asks (*Evaluate again* on the decision). The same holds where the rules discard a draft.
- **Undo** of an attachment to an invoice removes the copy and returns the entry to the queue (the framework offers no call for this; the pack puts back what the framework had written). An invoice that is booked and protects its attached files refuses the undo, as it does for a file of the intake.
- **Shadow.** The file of an entry is in the intake while it waits and on the invoice once it was filed, which is what the comparison of a rule in the mode Shadow reads.

The upload action of the pack (*Upload Documents*) stays: it takes XML and bundles, which the framework refuses. It stores the files in the folders of the intake and makes no entry, so no file is picked up twice.

## The e-mail path

An e-mail account for documents is not named or approved yet, and the app does not read mail. The seam it leaves is the bundle: the attachments of one e-mail are one bundle, so whatever collects them stores them in one sub-folder of the folder of the company, in one transaction, exactly as the upload does (`documents_upload.upload_documents` shows how), and the rest of the chain needs no change. The lead of such a bundle is its first attachment.

## Readings and the consensus

A document is read twice, from its text layer and from its page images, and the two readings are settled into one record. The pack asks the question once: `structure(load)` in `structure_templates.py` is the template `documents.structure` (version 1) with a text reading and a reading of the page images, `core_fields` from the structure definition, and the answer of `schema.record()`. The engine asks every reading of the model of the company and, where the company names a second one, of the second as well ([Model steps](model-steps.md#readings-and-a-second-model)). A file without a text layer, a scan, a photo or an image file (PNG, JPEG, WEBP), has no text reading (`document_text` is empty): it is read from its page images twice. With one model the second reading, `pages_again`, renders the pages at 1600 pixels on the long edge instead of 2000 (`pages.AGAIN_LONG_EDGE`) and its request says so after what it says of the images (`structure_templates.AGAIN_NOTE`), with the rules in the same order; with a second model each model reads the pages once (`pages#1`, `pages#2`). The readings say which reading was asked, so the call records which rendering each used. The consensus takes each of these readings as a kind of its own, so both must be usable and give every strict value, and the record names the data source `page_images`. The two single-reading templates, `documents.structure_text` and `documents.structure_pages`, stay as the parts the readings are made of; the pack declares `documents.structure`.

### What the engine does and what the consensus does

The engine settles the answers of one template, field by field: silence does not contradict a value, lists are compared entry by entry, and the settled answer takes the first value any reading gives. It compares what it is given exactly. So the template names to the engine only the fields whose text the instruction fixes (`consensus.ENGINE_FIELDS`: the document type, the issue date, the currency and the kind of the addressee); a reading that disagrees there is `readings_disagree` before anything else.

The rest is `consensus.py`, a module without Frappe that calls the engine's own function, `readings.settle`, so that the comparison is not written twice. What it adds is what a booking needs and a single question does not know. It first brings each reading to a canonical form: amounts to the cent without sign, rates without trailing zeros, identifiers and IBANs without blanks and punctuation, units to their group (`H87`, `EA` and `Stk` are one), names without case, accents and punctuation, the rows of the VAT breakdown in the order of their rates. The names of one party that contain each other (or are at least 92 % alike) are made one. Then `settle` compares the canonical readings in `CORE_FIELDS`: type, number, date, currency, the number of the preceding invoice, seller and buyer (name, VAT ID, tax number), the kind of the addressee, the debited account and mandate, the four totals and the VAT breakdown. A street, a reference, a note or an exemption wording never unsettles a document.

`settle_document(readings, reference, einvoice=None, bundle_hold=None)` takes the valid answers of the readings as the engine records them (`Given(label, facts)` with the labels `text`, `pages`, and `text#2`, `pages#2` for a second model; `given_of` makes one from a structure and `structure_of` turns facts back into one), the day the document is judged on, the structure of the e-invoice where the bundle has one and the `bundle_hold` of the intake. The result is a `Consensus` in one of four states.

| State | Meaning |
|---|---|
| `settled` | Core and lines are settled. `structure` is the record of the document. |
| `settled_without_lines` | Core, totals and VAT breakdown are settled, the lines are not ([below](#settled-without-lines)). |
| `held` | The document is held for a reason that is no question of agreement. |
| `not_settled` | The readings do not settle the document. |

### The rules

- **A reading that fails its checks is not usable** (`reading_checks`: the amounts are numbers, the lines add up, base times rate is the tax, net plus VAT is the gross total, the IBANs and VAT IDs are well formed, the dates are plausible, the further documents are counted). A reading that fails only the checks of its lines is used without them and the observation `reading_lines_dropped` says so. A reading must also have totals that add up: where net plus VAT cannot be compared with the gross total, the reading is not usable and the reason names it (`not_checkable.net_plus_vat_eq_gross`).
- **Rule A.** At least one usable text reading and one usable reading of the page images (for a document without a text layer: both readings of its page images), none of which contradicts another in a core field. Otherwise `no_reading`, `readings_unusable` (with the codes of the failed checks per reading, and `not_checkable.net_plus_vat_eq_gross` for a reading whose totals could not be compared), `reading_kind_missing` (which kind) or `readings_disagree` (which readings differ in which field, as the engine words it). With a second model all four readings must agree.
- **Confirmed values.** A money or identity value (number, date, the seller's VAT ID or else tax number, the four totals, the debited account, the kind of the addressee, the VAT breakdown) that only one kind of reading gives is not confirmed: `core_field_weak` with the field. Two of them are left out instead, because nothing that is booked reads them: an amount due or a debited account only one kind gives is dropped from the settled document with the observation `unconfirmed_value_dropped` and the field. VAT rows only one kind gives are taken, with the observation `vat_rows_from_one_kind`, where the totals are confirmed and the rows reproduce them (the taxes add up to the VAT total, the bases to the net total, and each row is base times rate) and no row names a category or an exemption wording by which the fixed rules decide the tax case (`reverse_charge`, `intra_community`, `export`); otherwise they hold the document as before. Another core value needs two readings. A value a booking cannot do without (number, date, net and gross total, seller name) that no reading gives is `core_field_missing`. A value no reading gives and a booking does without is silent. The settled document must itself pass its checks, or it is `settled_checks_failed`.
- **An invoice of a small amount** (§ 33 UStDV) may print its gross total and the rate alone. A reading of a domestic seller in EUR that prints a gross total above 0 and up to 250, one rate above 0 (on at most one VAT row and on its lines), and no net total, VAT total, base or tax is usable: the VAT is the gross total less the gross total divided by one plus the rate, to the cent, the net total is the rest, and the VAT row carries both. The record names them (`overrides`, `worked_out_from_gross`). The draft takes that tax as it is (a row of the type `Actual`), because ERPNext working it out from the net total may come to a cent more or less, and `documents.tax_rates_known` makes it a proposal (`tax_worked_out_from_gross`). Where the company carries its rates in item tax templates, ERPNext works the tax out, and a cent of difference fails `documents.totals_reproduce`. Above 250, with several rates or for a foreign seller nothing is worked out.
- **A document that prints no VAT** (no VAT total or one of 0, no VAT row and no line with a rate or a tax other than 0), such as the invoice of a seller of a third country or a small receipt, has totals that add up when it prints its gross total and its net total is absent or the gross total. Such a reading is usable, and the totals it does not print are given for the steps that follow: the net total is the gross total and the VAT total is 0. The record names each total no usable reading printed (`overrides`, `no_vat_printed`), so it never reads as printed. A net total that differs from the gross total of such a reading, or a gross total that is missing, leaves its totals uncompared and the reading unusable. What is booked follows the tax case as for any document: a reverse charge adds and deducts the German tax, a domestic seller without VAT books no input tax.
- **The e-invoice is the data where there is one**, standalone or embedded in a PDF. The checks of a standalone XML must pass, or the bundle is held with `xml_unreadable` and the codes of the failed checks; an XML is never treated as absent. An e-invoice embedded in a PDF that fails its checks gives way to the readings of the PDF, with the observation `embedded_xml_unusable` and the codes of the failed checks (`settle_document(..., embedded=True)`), and where the text layer of the PDF does not print the number or the total of its e-invoice the document is held with `xml_differs_from_text` and the fields (`text_differs`). Readings are then not needed. What the page says differently is an observation (`page_differs_from_xml`, the field and the reading), not an error, with one exception: when the page readings agree with each other (a text and an image reading, none contradicting) and contradict the e-invoice in the number, the date or one of the totals, the document is held with `xml_differs_from_page` and the fields. Where the page of a PDF that carries its e-invoice was read only to be compared with it (`settle_document(..., cross_check=True)`, [Cross-checking e-invoices](#cross-checking-e-invoices)), readings that give no comparison never hold the document: no reading, none usable, only one kind usable or readings that contradict each other leave the e-invoice the data as without them, and the observation `einvoice_cross_check_not_made` (field `readings`) names the reason the readings alone would have (`no_reading`, `readings_unusable`, `reading_kind_missing`, `readings_disagree`), followed by the reason the engine gave for the question where it gave one, such as `reading_kind_missing; model_timeout: pages`. The comparison is made only where a text reading and a reading of the page images are usable and agree with each other, as for the contradiction above, and two rules of the readings apply to a cross-check only then: further documents hold the document (`several_documents_in_file`) only where the comparison is made and every usable reading reports them, otherwise each reading that reports them is the observation `several_documents_not_confirmed`; and a printed direct-debit statement decides the payment method only where the comparison is made, otherwise the e-invoice's code stays. With a second model, a text reading and a reading of the page images of the first model that are usable and agree make the comparison although the second model gave no usable reading, so that their contradiction holds the document; the observation `second_model_reading_missing` then names the kinds of reading the second model gave none of, with the reason of the engine where there is one.
- **The payment method.** A printed direct-debit statement wins over the code of the e-invoice, and over a reading without one. A reading counts as printing it when it says `direct_debit` and prints the statement, the debited account or the mandate. The result is `direct_debit` and the record names the override (`overrides`, `payment_means_from_statement`).
- **Accounts.** An account only one kind of reading prints is dropped, with the observation `account_unconfirmed`; it never blocks.
- **Several documents in one file** hold the document with `several_documents_in_file`; the count is the largest any reading gives, and the reading that lists the most gives their kind, pages, number and total. Readings that are not usable count as well. A **bundle hold** of the intake (`xml_unreadable`, `bundle_too_large`) is the reason, before any other.

### Representation differences

The same fact written differently is no contradiction. Values are compared in the canonical form above. Lines are compared by quantity, unit price, net amount and VAT rate only; a quantity and a price whose product is the net amount stand aside for the net amount, so that a price per hundred and a price per piece are one fact; the unit, the position, the names and the descriptions are not compared. A line that one reading prints and another prints as a charge in the totals block (the net amount equals `totals.charges` and takes the readings to the same number of lines) is taken out of the reading that prints it as a line, and the observation `charge_printed_in_totals` says so; where the charge fits more than one line, nothing is guessed. The same pairing applies between the page and an e-invoice.

### Settled without lines

A document is not stuck only because of its lines. When the core, the totals and the VAT breakdown are settled and the lines are not (`lines_missing`: no reading has lines; `lines_not_confirmed`: only one kind has them; `lines_disagree`: the readings contradict each other in a line; `lines_checks_failed`: the settled lines do not add up to the totals), the state is `settled_without_lines`: the record has no lines, `reason` is the reason of the lines, and `rate_lines` holds one `RateLine(category, rate, net, tax)` per row of the VAT breakdown (for a document without VAT and with equal net and gross total, one line at rate 0). A later draft can book one line per tax rate and mark it as made from the totals. Where even that is impossible, the document is `not_settled` with `no_rate_lines`.

## The record

`record.py` makes the settled document and how it came about a JSON attachment of the case. `build(consensus, bundle_files)` makes the record as plain values, `dump` writes it as canonical JSON (sorted keys, no blanks), `load` reads one back and refuses a text that is no record of this layout, and `write(consensus, store, bundle_files)` hands the name `document-record.json` and the bytes to the `store(name, content)` of the caller, which attaches them as a private file. A record holds:

- `format` (the layout, 1), `state`, `settled`, `lines_settled` and `reason` (`code`, `detail`);
- `document`: the settled structure of `schema.py`, or none;
- `data_source` (`einvoice` or `readings`), `einvoice_fields` (the fields that came from the e-invoice) and `overrides` (the fields that came from elsewhere, such as `payment.means`, or the totals of a document that prints no VAT);
- `readings`: for each reading its label, whether it was usable, the codes of the core checks it failed (and `not_checkable.net_plus_vat_eq_gross` where its totals could not be compared) and whether its lines were left out, never its values;
- `observations`, `rate_lines`, `further_documents` and `further`, and `bundle_files` as the intake recorded them.

No reason and no observation carries a value of the document, only codes, fields and reading labels.

## Facts of a consensus

`facts.py` declares the scalar facts of a consensus for conditions (`FACTS`) and gives their values (`facts(consensus)`). A value the document does not give is empty, and so is every value of a document that is not settled.

| Fact | Meaning |
|---|---|
| `reading_settled`, `lines_settled` | Whether the document is settled, and whether its lines are. |
| `reading_state`, `reading_reason` | The state and the reason code. |
| `document_type`, `document_number`, `document_date`, `document_currency` | The type, number, issue date and currency. |
| `total_net`, `total_vat`, `total_gross` | The totals. |
| `seller_name`, `seller_vat_id`, `seller_tax_number` | The identity of the seller. |
| `addressee_kind`, `payment_means` | Who the document is addressed to and how it is paid. |
| `further_documents` | How many further documents the file holds. |
| `einvoice_present` | Whether the data are an e-invoice. |
| `observation_count` | How many observations the consensus recorded. |

The pack registers no provider for these facts. A consensus is made from the readings a decision has recorded, which no provider sees before the evaluation, so an action that settles the readings and writes the record calls `facts` and adds the result to the facts of the case.

## Account per line

`line_accounts.py` is the model step that assigns an account to each line of a settled document and names the tax case of the document: the prompt template `documents.line_accounts` (version 2). It books nothing. Its result is a structure of lines, `Assignment`, that the action `documents.draft_invoice` turns into a draft invoice. The template reads text only (one text reading, no images); the pack registers it as the follow-up of the structure ([below](#the-two-questions-as-one-chain)).

**Version 2 and the hit-rate gate.** Version 2 of this template asks for the most likely account of every line and whether the model is sure of it ([The answer](#the-answer)). The hit-rate gate counts the rule version, the version of `documents.structure`, the version of this follow-up and the models ([Model steps](model-steps.md#a-question-that-follows-a-question)), so decisions asked with version 1 of the follow-up do not count for a rule asked with version 2, and released rules stay valid. A decision with a line whose account is in doubt is no evidence under any rule: it fails `documents.accounts_sure`, a check whose failure keeps a decision out of the gate (`Check.counts_as_evidence`), although it only decides whether a person confirms. The gate therefore counts only decisions whose every line the answer settled, as the starter rule that may book takes only them (`lines_held` is 0 and every account is the majority account).

### What is decided before the model is asked

The fixed rules of `fixed_rules.py` run first: who the addressee is, the seat of the issuer and the VAT category the document prints ([The VAT category](#the-vat-category)) and with them the tax case or the tax cases the model may choose among (including `third_country_goods`), the lines that are devices of the ministry list (fixed assets with a useful life of one year whatever the amount) and the limit of 800 EUR net per piece for any other durable good. A document they hold (the addressee is not the company, the seat is unclear, the VAT is unreadable, a category contradicts the seat, goods are imported from a third country) is not asked and is held with the reason of the rule. A document that is not settled is not asked either.

### The request

The request is the fixed task, the guidance, the rule sheet and one marked data block. The template declares its pieces as context blocks (`CONTEXT_BLOCKS`), each made by one function: the rule sheet, which an operator can switch off, the lines, the fixed decisions and the chart, which cannot be switched off, and the rest, on by default. An operator's text extends or replaces the guidance, never the task. A test holds the request of the default setup to a golden text. Whatever a third party wrote is only ever a JSON string inside the block.

| Block | What it holds |
|---|---|
| `document_summary` | Type, number, date, currency, whether the lines are settled, the totals, the VAT rows and the first four notes. |
| `seller_party` | The seller as printed, whether the master data know it (`new seller` if not), and the kind of addressee. |
| `line_items` (required) | Each line with its name, description, quantity, unit, list price (`unit_net_price`), allowance, charge, net amount and VAT rate apart, marked `fixed` for a device and `not_settled` for a line that does not add up. |
| `supplier_history` | The latest 14 earlier lines of the supplier strictly before the date of the document, each as `date \| text \| account \| tax case \| net`. |
| `company_history` | How the company booked before: the 30 most used groups of account and tax case, with the count and the latest texts as examples. |
| `tax_decision` (required) | The tax case when it is fixed, or the cases to choose among, why, and what each case means. |
| `account_chart` (required) | The accounts the model may choose from, with the names the company gave them. |

By default the chart is limited to the postable expense accounts of the classes 3 and 4 and the fixed asset accounts 0010 to 0499, the numbering of the German standard chart SKR03. `ChartLimits` makes both a parameter, so that another chart offers its own range, or all of its postable expense accounts.

The request has the limits 32000 output tokens and 600 seconds: a model that reasons first needs far more than its answer.

### The answer

The answer is a tolerant record: the tax case (one of the values the rules allow, or `unknown`), a reason, and one entry per line with `line`, `account` (the key of the offered account the model finds most likely: its number, or its name where it has none), `sure` (`yes` or `no`: whether the model is sure of that account), `candidates` (where it is not sure, the keys of the other offered accounts it weighed), `asset` (`yes`, `no` or `unknown`: whether the line is a durable movable good; only the asset rule needs it) and a reason. The instruction asks for an account on every line that adds up, also where the record does not let the model decide it with confidence, and for `sure` "yes" only where an earlier line of the supplier for the same kind of purchase names that account or exactly one offered account fits what the line says; otherwise the model answers `sure` "no" and names the others, and a person checks the line. An entry without `sure` "yes" counts as not sure. `candidates` is a lenient text: a list is joined and a text over 200 characters is cut, each a repair ([Model steps](model-steps.md#how-an-answer-is-read)). A number given for a text and a word outside a closed list are repaired and recorded; every other deviation is no valid answer. With a second model the answers settle where they agree in the tax case and in the asset answer of every line; the reasons (`tax_reason` and the reason of each line) and the candidates do not count (`line_accounts.EXPLANATIONS`), and the settled answer keeps those of the first model. Where the models answer a line differently (another account, one sure and the other not, one without a usable account, or one without an entry for the line), the line is a line in doubt in every answer before they are compared (`line_accounts.comparable`): it takes the first model's account where the request offered it, else the offered account of the second, else the first model's answer, which then takes the default expense account; it is not sure, its candidates are the other model's account and the candidates both named, each once, and `models` keeps what each model said. Where the accounts differ, the asset answer goes with the account taken. Each answer records the repair `models_differ` with the line. A line both models answer alike and are both sure of stays sure. A difference in the tax case, or in the asset answer where both name the same account, is not settled: the follow-up has no answer (`readings_disagree`, with the field), the draft is not made, and the preview names `answer_missing`. Where the models differ in the asset answer of a line, "yes" against "no", and the asset rule books the line the same either way (its value per piece is at most the limit of a low-value good, 800 EUR net, `fixed_rules.LOW_VALUE_LIMIT`, so both are an expense; or it is a device of the ministry list, a fixed asset either way), the answers are compared as the rule books them (`line_accounts.comparable`): each takes the rule's answer, and the one that changed records the repair `asset_same_treatment` with the field. Above the limit, or where a price per piece cannot be told, a difference in the asset answer stays `readings_disagree`.

### Fixed rules after the answer

`apply_answer` applies the fixed rules to the answer again. An answer that contradicts them is held with the reason of the rule and nothing is booked from it:

- a tax case the rules do not allow, `unknown` or no tax case (`tax_case_contradicts_rule`, `answer_unknown`);
- goods of a foreign seller that prints domestic VAT, unless the answer is the domestic case and the invoice names a domestic tax number or VAT ID (`foreign_goods_domestic_vat`);
- an asset account on a line that is an expense, or an expense account on a line that is a fixed asset, by the asset rule with the flag of the answer (`asset_rule_contradicted`); a durable good without a price to apply the limit to is held (`asset_value_unknown`). The line that contradicts is held with the same code; an asset account on a line the asset rule decides is an expense takes the default expense account instead where the company has one ([below](#fixed-rules-after-the-answer)).

**A line whose account is in doubt.** The draft needs an account on every line, so a line whose account is in doubt keeps an account and says why (`BookedLine.doubt`, `line_accounts.DoubtCode`):

- A line the model is not sure of keeps the account it finds most likely, with the doubt `line_account_uncertain` and the other offered accounts it weighed (`candidates`; a key that is not offered, or the chosen account itself, is left out).
- A line the models answered differently keeps the account the comparison took, with the doubt `line_models_differ`, the candidates and what each model said (`models`: the position of the model, the account, and whether it was sure).
- A line the answer gives no usable account, because its entry names no account (`line_no_account`), names one that was not offered (`line_account_not_offered`), is missing (`line_not_answered`) or is given twice with different accounts (`line_answered_twice`), takes the company's default expense account (the field Default Expense Account of the Company), with the doubt `line_default_account` and that code as its reason (`doubt_reason`). So does a line whose account is an asset account where the asset rule decides the line is an expense (`asset_rule_contradicted`), and the document is not held for it. The default is taken only where it is an expense account of the chart that is neither a group nor disabled, and only for a line that may be booked to a general expense account: the model says it is no durable good, or it is a durable good, or the answer leaves it open, and its net price per piece is at most 250 EUR (`fixed_rules.RECORD_FREE_LIMIT`: a low-value good above that is kept on a record or account of its own, § 6 Abs. 2 Satz 4 EStG). A device of the ministry list, a durable good or an open answer above 250 EUR per piece, and a durable good without a price never take it; an asset account on such a line holds the document with `asset_rule_contradicted`.
- Where the company has no such default, or the line may not take it, the line is held without holding the document: its account is empty and its code is in `held`. A line that does not add up (`line_not_settled`) is always held, because its amount is in doubt and not its account.

A line with a doubt counts as held for the gate ([Gate facts](#gate-facts)), so that it never passes to automatic execution. The codes are part of the public contract.

### Line discounts

A line keeps what it prints apart: the list price (`price_list_rate`), the allowance, the charge and the net amount are separate values of `BookedLine`, and no allowance is folded into an amount. `line_check` tests quantity times price, less the allowance and plus the charge, against the net amount within two cents. A line that fails it is not settled: its account is held and `lines_settled` is false. Nothing is guessed: where the reading gives no allowance although quantity times price differs from the net amount, the line fails and a person decides. A line without a price or a net amount cannot be checked and is not marked. The instruction tells the model that a line that prints a list price and a discount shows both.

### A document settled without lines

For a document that is settled without lines (the totals and the VAT breakdown are settled, the lines are not) the question has one line per tax rate, named `Total at VAT rate <rate> %`, with the net amount of the rate; the request says that the lines are not settled. These lines are not devices, carry no quantity and cannot be checked; a durable good among them is held because the limit needs a price per piece. Their `lines_settled` is false, so a rule that asks for settled lines never lets such a document pass.

### The rule sheet

`rule_sheet.py` holds the guidance of the template: sixteen rules of tax and accounting, each marked `FIXED` (the program decided it and checks the answer) or `MODEL` (the model decides using the rule), with the statutes and guidance they rest on (UStG, UStAE, UStDV, VersStG, EStG, HGB and the letter of the Federal Ministry of Finance of 22 February 2022 on computer hardware). A rule of law names its statute or guidance; the two rules that rest on practice (the usual account of a supplier, conversion differences) say "practice of the company's books". The sheet states the seat of the issuer as the fixed rules decide it (the printed address; a VAT ID of another region than the address holds the document) and names both values for goods and services of a seller outside the EU that prints German VAT (`third_country_rc` and `third_country_goods`); a test derives every tax case the fixed rules can offer and asserts that the sheet or the instruction explains each. The sheet has a version, `sheet-2027-01-02-a`; a change of its text is a new version, and a test pins the version together with the SHA-256 of the text. The request names the version as the fact `rule_sheet_version`.

The sheet is the block `rule_sheet` (`SHEET_BLOCK`), on by default, so that an operator can tick it off for the question.

### Gate facts

`apply_answer` returns the facts a rule may test. A starter rule that expresses the production gate asks for the majority account, the tax case of the latest earlier lines and a settled reading: `account_is_majority` and `tax_case_is_latest` and `reading_settled`.

| Fact | Meaning |
|---|---|
| `account_is_majority` | Every chosen account is the supplier's majority account (`history.majority_account`: at least two thirds of at least two earlier lines). False with a held line or a line whose account is in doubt, with a tied history and for a supplier split over accounts that has no majority. |
| `tax_case_is_latest` | The tax case is the tax case of the supplier's latest earlier day (`history.latest_tax_case`), compared through the tax template of each case. False where that day has two cases, and without history. |
| `fixed_rules_respected` | Neither the rules before nor the check after held the document. |
| `lines_held` | The number of lines that are held, together with the lines whose account is in doubt (not sure, or the default expense account): none of them is an account the answer settled. |
| `supplier_new` | The supplier has fewer than two earlier lines before the date of the document. |
| `reading_settled`, `lines_settled` | From the consensus (see above); `lines_settled` is false too when a line does not add up. |

### What is still missing

The pack does not book in a foreign currency and does not make a supplier ([Actions](#actions)).

## The two questions as one chain

A model step asks one question per case, and a document needs two: its structure, then the account of each line. The second question is the follow-up of the first ([Model steps](model-steps.md#a-question-that-follows-a-question)): `documents.structure` names `documents.line_accounts` as its `then`, and `chain.py` is what lies between them. A rule takes `documents.structure` as its model step, with the answer named `reading`, and tests the facts of both answers.

### Facts of the document

The fact provider `documents.document` (`document_facts.py`, `chain_site.py`) gives what the first question sends and the stage needs:

| Fact | Meaning |
|---|---|
| `document_company` | The company the file belongs to. |
| `document_received` | The day it arrived, the day the readings are judged on. |
| `document_file` | The File that is read: the first file of the bundle that is a PDF or an image. |
| `document_text` | Its text layer, where that is a text and not the remains of a scan. |
| `page_total`, `page_count` | The pages the document has, and how many of them are sent as images (at most 8). |
| `einvoice_only` | Whether the bundle is an e-invoice and nothing else ([below](#an-e-invoice-alone)). |
| `einvoice_is_data` | Whether the e-invoice of the bundle is the data: an e-invoice alone, or the e-invoice that the PDF which is read carries and that passes its checks. |
| `einvoice_text_differs` | What the text layer of such a PDF contradicts of its e-invoice: `number`, `total_gross`, or both. |
| `cross_check_einvoices` | Whether the company cross-checks its e-invoices: the field Cross-check E-Invoices of its Automation Company Settings ([below](#cross-checking-e-invoices)). |
| `company_master_data` | The master data of the company the model is told of: its name, VAT ID, addresses and own bank accounts, and the other companies of its group: those under the same top parent company in ERPNext's tree of companies. The other companies of a site are not its group by being there, and a company without a parent and without children has none. |

A PDF without a text layer and an image file are read from their page images alone (see above). `chain_site.file_bytes` returns the bytes of a File for the template that reads the pages, and only for a user who may read the File or for the acting user of the company whose intake holds it, a waiting entry of the upload queue included (`engine_reads`): a file of the intake is private and belongs to whoever put it there, by the upload, the file manager or a patch, while the engine reads it as the acting user. A file outside the intake, in To Clarify, attached to a record or in the intake of a company the user does not act for is read only with the user's own right to read it.

### An e-invoice alone

A bundle that has a standalone XML which is an e-invoice, and no file that is its view, is an e-invoice and nothing else: the XML alone, or the XML with attachments that are no view of it. A PDF or image is the view of the XML when its text prints the number of the invoice, blanks, punctuation and case aside; any other file is an attachment. For such a bundle (`einvoice_only`) no model is asked for the structure: the template says so with `skip` ([Model steps](model-steps.md#a-question-that-follows-a-question)), the e-invoice is read by the pack's own reader as the data, and the consensus settles it without readings. The account of each line is asked as for any document. The draft invoice has the XML, and every other file of the bundle, attached as the original. An XML that is no e-invoice in a known syntax, or fails its checks, holds the bundle (`xml_unreadable`).

**A PDF that carries an e-invoice** (Factur-X, ZUGFeRD, or an XRechnung in a PDF, in either syntax the reader takes) is data in the same way: where its embedded XML reads and passes its checks, `einvoice_is_data` is true, no model is asked for the structure, the e-invoice is the data and the PDF is the original that is attached to the draft. One check without a model stands between the two: where the PDF has a text layer, it must print the number of the invoice (blanks, punctuation and case aside) and its total including VAT among the amounts it prints (`1.234,56`, `1,234.56`, `1 234,56`, `119.00`); otherwise the document is held with `xml_differs_from_text` and the fields it does not find (`document_facts.text_differs`). A scan without a text layer has nothing to compare and its e-invoice is the data. A PDF whose embedded XML cannot be read, or fails its checks, is read like any PDF, twice, and the reason is recorded: the reason of the reader with the file in `bundle_files`, the failed checks as the observation `embedded_xml_unusable` of the record. The account of each line is asked as for any document.

### Cross-checking e-invoices

A company may have the page of a PDF that carries its e-invoice read as well: the field **Cross-check E-Invoices** of its Automation Company Settings (off by default, shown where model steps are allowed). With it on, the structure of such a document is asked as for any document, a text reading and a reading of the page images of the company's model and, where the company names one, of its second model; a PDF without a text layer is read from its page images twice. The template says so with `optional` ([Model steps](model-steps.md#a-question-that-follows-a-question)), so the readings are given to the consensus beside the e-invoice, which stays the data: what the page says differently is an observation, readings that agree with each other and contradict the e-invoice in the number, the date or one of the totals hold the document with `xml_differs_from_page`, and a printed direct-debit statement makes the way of payment a direct debit ([The rules](#the-rules)). No reading overwrites a value of the e-invoice otherwise.

The cross-check is additional. A model that cannot be reached or gives no valid answer, readings that fail their checks, a single kind of reading and readings that contradict each other never hold the document, never hold it for further documents a reading reports and never change its payment method: it goes on as it would without the cross-check, and the observation `einvoice_cross_check_not_made` of the record says why, with the reason the engine gave; the decision form says it in the row How the document was read. The decision names the failed question with the reason `model_optional_failed`, which the health of the engine counts among the failures, and the use of the models counts its readings as failed requests. The readings are recorded and shown as for any document: each with its model, its answer, its duration, its tokens and which rendering it read.

What the switch does not change:

- **Off**, nothing is read: such a document asks only the account of each line, as before.
- **A PDF whose text already contradicts its e-invoice** (`einvoice_text_differs`) is held with `xml_differs_from_text` as before and not read.
- **An e-invoice alone** (`einvoice_only`) has no view to read, so it is not read whatever the switch. A bundle of a standalone XML and a PDF that prints its number and carries no e-invoice of its own has a view, and is read in any case, with the XML as the data.
- **The template** `documents.structure` keeps its version: its request does not change, only which documents are asked it. The hit-rate gate counts per rule version, template version and set of models, and a decision of such a document books the e-invoice with or without the cross-check; the cross-check can only add a hold. The decisions made before the switch was turned on therefore stay evidence for the gate, and a decision whose readings failed counts as any decision with a valid answer, because its booking did not depend on them.
- **Time and cost**: each such document costs the readings of a document, and the job may take as long as both questions ([Time and the cross-check](#time-and-the-cross-check)).

### The stage between the questions

When the readings of the structure are settled, the engine hands the stage (`chain.stage`) what each reading gave. It makes:

- the consensus of the readings, with the e-invoice of the bundle where there is one ([above](#readings-and-the-consensus)), and its facts;
- the supplier the seller is (`supplier`, `supplier_match`; the supplier is only read, never made or changed) and whether the document has been seen before (`duplicate_of`);
- the route of the document, `document_route`: `book` for an invoice, receipt or credit note, `attach` for one seen before, `propose_tax_change` for a credit note of the tax alone that names an invoice, `file_away` for what is no invoice (a proforma invoice, an order confirmation, a reminder, anything else) and `hold` for everything else, with `hold_reason`: a document of the type `other` that prints a gross total or an amount due other than 0, such as a fee or contribution notice, which is no invoice but asks for a payment (`no_invoice_asks_payment`, shown as "No invoice, but it asks for a payment: book it by hand"), a consensus that is not settled, an invoice and a credit note under one number, a document the fixed rules hold (the addressee is not the company, the seat of the issuer is unclear, the VAT is unreadable), a credit note of the tax alone without an invoice, and a type that is booked by no route, such as a correction. The type decides before the duplicate, so a reminder that prints the number of an invoice is filed away and not attached;
- for a document that is booked, the request of the second question, with the chart of the company, the earlier lines of the supplier and of the company, and the tax template of each tax case, and the company's default expense account for a line without a usable account.

The second question is asked only for a document that is booked. The addressee of a document is the company when the buyer it prints has the company's VAT ID or name (legal form aside), or the company's name with an addition in round or square brackets, such as the person to contact, at the street and postcode of one of the company's addresses (compared without case and blanks, "Straße", "Strasse" and "Str." alike); a buyer named as another entity of the group, or with another name that only begins like the company's, is not the company. The model's reading of the kind of addressee must say so as well. An e-invoice prints the buyer but not the kind of addressee, so where the e-invoice is the data and no reading gives the kind, the kind of addressee is what the master data say of the buyer (`company`, `other_group_entity`), and otherwise it stays unknown.

### What the answer concludes

After the second answer the fixed rules apply to it again (`line_accounts.apply_answer`), and the conclusion adds the gate facts (`account_is_majority`, `tax_case_is_latest`, `fixed_rules_respected`, `lines_held`, `supplier_new`, and `lines_settled`, which a line that does not add up makes false), the tax case (`tax_case`) with its template (`tax_template`) and the state of the assignment (`assignment_state`, `assignment_reason`). A document that is not booked has the gates only, all false. The settled record of the document (`document_record`) and the lines as assigned (`booked_lines`, each with what it prints apart, its account and why it is held) are facts too: the facts of a decision are the whole input of the action that drafts the invoice.

### The tax template

The pack names the tax case, the tax template and the item tax template of each line; ERPNext works out every tax and total from them, as it does for an invoice a person enters. Nothing of the pack works out a tax.

A tax template is never recognised by its name: a company may rename the templates, and the standard ones are named for their use, not for what they post. It is recognised by what its rows post (`site_values.py`): the accounts, whether a row adds or deducts, and the rates.

| Tax case | What the template posts |
|---|---|
| no tax | no template is needed |
| domestic (`domestic`) | input tax only: rows that add a rate on the net total to accounts of the root type Asset |
| intra-community acquisition of goods (`eu_goods`) | input tax added and the tax owed deducted at the same rates, on the accounts of the acquisition |
| service from the EU, service from a third country, domestic reverse charge (`eu_service_rc`, `third_country_rc`, `domestic_rc`) | input tax added and the tax owed deducted at the same rates, on the accounts of § 13b UStG |

The accounts of the acquisition and of § 13b UStG are known by their number in the standard German charts of ERPNext (SKR03, SKR04 and "Standard with numbers": `ACCOUNT_ROLES`), and by the words 13b and innergem. in their name where the number is no standard one. The import of goods with its import turnover tax, and anything else the rows do not say, is not identified.

**Where the rates lie.** ERPNext's generic charts carry the rate on the rows of the template. ERPNext's German set-up does not: there the rows of the Purchase Taxes and Charges Template name the tax accounts with the rate 0, and each item row names an Item Tax Template of the company ("19 %", "7 %", "0 %"), which maps each of those accounts to its rate; ERPNext derives the `item_tax_rate` of the item from it, and an invoice with only the document template and no item tax template gets a tax of 0.00. The pack reads the rate of such a row from what ERPNext computes with: the one rate other than 0 the company's item tax templates give its account (`site_values.with_item_rates`); an account they rate differently, such as the import turnover tax, has no rate and its template is not identified. The rate of an account (`Account.tax_rate`) is not read: ERPNext does not compute with it. A template whose rows all have the rate 0 is of the second kind (`site_values.rates_in_accounts`), and the item tax template of a rate is the one of the company that gives every account of the template the rate of its row where that row is at the rate, and 0 elsewhere (`site_values.item_templates`).

**Which template a case takes.** The decision records where its template comes from (`tax_template_source`):

| Source | When |
|---|---|
| `tax_rule` | a Tax Rule of ERPNext gives the supplier a template on the day of the document (ERPNext's own party details, with the supplier's group, tax category and addresses), and that template posts the tax case |
| `tax_category` | among templates that post the same, the one whose Tax Category is the supplier's Tax Category |
| `supplier` | among templates that post the same, the one the supplier's last invoice was booked with |
| `only` | among templates that post the same, the first by name |
| `rates` | the templates of the case post differently, and one way of posting has a row for every rate the document prints, such as one template per rate on a generic chart |

The order is the order of the table: a Tax Rule first; then, among the templates that post the same (those of the way of posting the rates choose, where the templates post differently), the Tax Category, the supplier's last invoice and the name. Templates that post the same book the same and fill the VAT return the same, but their name is on the invoice: ERPNext's German set-up has one for construction services under § 13b UStG and one for services from a third country with the same accounts, and the first by name would give a service from a third country the name of construction services. ERPNext ties a template to a kind of supplier by its Tax Category (the field Tax Category of the template and of the Supplier), so a company that keeps the template of each kind of supplier under a Tax Category and gives its suppliers that category gets the template that fits. The tax case names no template, neither in ERPNext nor in the pack, so after the Tax Category come the supplier's last invoice and the name. A template chosen by the Tax Category that is not the one of the supplier's last invoice makes `tax_case_is_latest` false, and the invoice a proposal, until an invoice has been booked with it.

Where none of these tells the templates of a case apart, or none posts the case, no invoice is made and the check `documents.tax_template_known` fails with the reason `tax_template_unknown` (the tax case), `tax_rate_unknown` (the rate) or `item_tax_template_unknown` (the rate, where the company carries its rates in item tax templates): the document is held with the reason that names what is missing, never booked with a tax of nil, and a person makes the template and has the document evaluated again. A wrong template is never chosen. The check protects the books: not even a person's confirmation makes the draft. On ERPNext's German set-up the cases domestic, intra-community acquisition and § 13b UStG are identified on SKR03, SKR04 and "Standard with numbers", the two services and the domestic reverse charge by the same template, because the standard templates post them identically.

**The tax rows.** Where the company carries its rates in item tax templates, the rows of the template stand as the company made them (rate 0, `On Net Total`) and each item gets the item tax template of its rate (`item_tax_template`; the document template is not enough). Where the rates lie on the rows, a document at one rate gets the row of the template at that rate (`On Net Total`) and ERPNext works out its tax; a document at several rates gets one row per rate at the tax the document prints for it (`Actual`), because one template cannot give lines different rates, and the check `documents.tax_rates_known` makes such a draft a proposal (`tax_taken_as_printed`). The items of a rate must add up to what the document taxes at it, each at cents as ERPNext keeps an item (an item at exactly half a cent counts as not adding up, because it may be rounded either way); otherwise the draft takes one item per rate where that is safe ([Actions](#actions)) and `vat_breakdown_differs` blocks the invoice where it is not. A line that prints no rate of its own on a document that prints exactly one VAT row takes the rate of that row, and the preview says so (`rate_sources`, source `vat_breakdown`); the check `documents.tax_rates_known` counts that rate as known. For a credit note the amounts are negative.

**A tax printed one cent off.** Where a document of one VAT row and one item prints a tax that differs from its base times its rate by one cent at cents and by at most one cent unrounded, the item carries the gross amount (net amount and printed tax) and the tax rows are included in it (`included_in_print_rate`; the preview says `tax_included` and keeps the net amount of the item in `net_amount`, which the decision form shows on the account). That is ERPNext's own way of booking a gross amount: it works out the net amount from the gross amount and the tax as the difference, which is the tax the document prints. It is done only where the net amount comes back from the gross amount whatever way it is rounded, so that ERPNext's totals are exactly the printed ones, which the check `documents.totals_reproduce` confirms. A tax further off, a document of several rows or items and a reverse charge keep the tax ERPNext works out, and the check names the difference. The tax of an invoice of a small amount, which the consensus works out from its gross total because nothing else is printed, is booked from that gross total in the same way where the company keeps its rates in item tax templates and the tax worked out is a cent off the net amount times the rate, so that ERPNext reproduces the net amount, the tax and the gross total worked out; where the rates lie on the rows it keeps its row of a fixed amount (`Actual`), which ERPNext does not include in a gross amount. Either way the check `documents.tax_rates_known` makes it a proposal (`tax_worked_out_from_gross`).

**The rate of a reverse charge.** A reverse charge prints the rate 0, but the company owes the German rate, 19 % or the reduced 7 %, and ERPNext takes it from the item tax template of each line. So each line gets the item tax template of its German rate, never of the rate printed (`reverse_charge.py`, the fact `tax_line_rates`):

| Where the rate comes from | When | The draft |
|---|---|---|
| the supplier's history (`history`) | every earlier line of the supplier on the same account, under a template of the same tax case, was booked with an item tax template of one rate | may be automatic |
| the reading (`reading`) | the reading gives the line a rate other than 0 | a proposal |
| the standard rate (`standard`) | nothing gives a rate | a proposal at 19 % |

A proposal fails the check `documents.tax_rates_known` with the reason `reverse_charge_rate_proposed`, which names each line and its rate and says that the reduced rate may apply: a person confirms the rate or corrects the item tax template in the draft. Where the rates lie on the rows, the template's rows at the one rate of the lines add and deduct the tax; lines at different rates cannot share them and hold the invoice (`reverse_charge_rates_mixed`). A reverse charge adds and deducts the same tax, so its totals are what the document prints whatever the tax is: the check `documents.reverse_charge_posts` therefore reads the rows ERPNext works out and protects the books where the input tax added and the tax owed deducted are not the same amount above 0 (`reverse_charge_not_posted`).

**VAT shown on a reverse charge.** A reverse charge whose document shows VAT other than 0 (a VAT row or the VAT total), whatever the seat of the seller and whatever the rate, is held: no invoice is made, and the check `documents.tax_template_known` fails with the reason `reverse_charge_vat_printed`, which names the net amount, the VAT and the amount payable as printed, with the currency of the document. The company as the recipient owes the tax of the reverse charge (§ 13b Abs. 5 UStG). German VAT a seller shows although the recipient owes the tax is owed by the seller (§ 14c Abs. 1 UStG) and can be corrected by a corrected invoice; how a foreign seller's own VAT is treated is for the company's tax adviser. The app therefore holds the document and books nothing: the invoice is booked by hand after the tax treatment is clarified, or the seller is asked for a corrected invoice. The check `documents.totals_reproduce` gives the same reason and is shown among the checks that could judge nothing, since no totals are worked out for such a document. Where the fixed rules hold the document before, as the domestic reverse charge that charges VAT (`vat_categories_mixed`) and goods of a foreign seller that prints VAT (`foreign_goods_domestic_vat`), their reason stands alone.

### The VAT category

The VAT category the document prints (`vat_breakdown.category`, and the categories of the lines where the breakdown names none) decides what the seat of the issuer leaves open (`fixed_rules.py`):

| Category | Issuer in Germany | Issuer in the EU | Issuer in a third country |
|---|---|---|---|
| standard (S, L, M) | domestic or no tax | domestic VAT of a foreign issuer: as by the seat | as by the seat |
| zero (Z), exempt (E) | domestic or no tax | as by the seat | service, reverse charge (`third_country_rc`) |
| reverse charge (AE), or the printed wording of § 13b UStG | domestic reverse charge (`domestic_rc`), fixed; held where the document also charges VAT (`vat_categories_mixed`) | as by the seat (`eu_goods` or `eu_service_rc`) | service, reverse charge (`third_country_rc`) |
| intra-community supply (K) | held (`vat_category_contradicts_seat`) | as by the seat (`eu_goods` or `eu_service_rc`) | held (`vat_category_contradicts_seat`) |
| export (G) | held (`vat_category_contradicts_seat`) | held (`vat_category_contradicts_seat`) | held: the company imports the goods and owes the import turnover tax to customs, which is not on the supplier's invoice (`third_country_goods_import_vat`) |
| not subject (O) | domestic or no tax | as by the seat | service, reverse charge (`third_country_rc`) |

"As by the seat" is the rule of the seat without a category: an issuer in the EU that prints no VAT leaves the model to tell goods (`eu_goods`) from a service (`eu_service_rc`); one that prints German VAT is held where the model answers goods. The domestic reverse charge is never offered to the model: only the rules fix it.

### Time and the cross-check

The job of an evaluation may take as long as the calls of both questions together: the limit of each template for each of its readings and each of the models of the company, so up to 2 400 + 1 200 seconds with the limits the two templates ship (`engine._longest_call`). A cross-check on `documents.structure` asks both questions.

## Actions

The three actions (`actions.py` declares them, `plans.py` makes their previews without Frappe, `actions_site.py` does them on a site) take their whole input from the facts of the decision. All three run as the acting user of the company.

**`documents.draft_invoice`** makes a Purchase Invoice with the docstatus 0 and nothing else:

- the supplier the master data name (a supplier is never made or changed), the supplier's number and date, the currency, the posting date by the rule (the parameter *Post on the day the document arrived*; the date of the document otherwise), the due date the document gives (the posting date otherwise) and its payment terms in the remarks;
- one item per line, with its account, and what the line prints kept apart: the list price (`price_list_rate`), the discount per unit (`discount_amount`) and the net price (`rate`), never an allowance folded into an amount. Where quantity, price and discount do not come to exactly the net amount at the precision of a rate, the line is one piece at its net amount and its description says what was printed. So is a line whose quantity has a fraction, such as 2.5 hours or 1250.5 kWh: every item has the one unit of the rule, Nos by default, which ERPNext allows in whole numbers only, and the readings do not compare the unit a line prints, so the draft never fails for a printed quantity; the description keeps the quantity, the unit and the price as printed (`quantity and price as printed: 1250.5 kWh x 0.20`). A line that prints no net amount comes to its quantity times its net price, less its allowance and plus its charge; an item never carries an amount the document does not support, and a line that prints neither a net amount nor a net price keeps the invoice from being made (`line_amount_missing`) unless the draft takes one item per rate. A charge on a line is named in its description. A discount of the whole document is the discount of the invoice (applied on the net total), which ERPNext spreads over every item in proportion to its net amount; a discount of a document whose lines have several rates belongs to one rate on an e-invoice and is not taken over (`document_discount_several_rates`), nor are a charge of the whole document and a discount on a credit note, which keep the invoice from being made;
- the tax rows of the tax case ([The tax template](#the-tax-template)), one per tax rate of the document, so that a document with several rates reproduces its breakdown;
- a credit note is a return: its quantities are negative, the sign comes from the type of the document and never from what is printed;
- a document settled without lines has one item per tax rate and account and the remark "The lines of the document were not taken over: one line per tax rate.";
- so has a document whose lines do not reproduce the base of a rate at cents, or one of whose lines prints no amount, where that is safe: one item per VAT row at the base the document prints, named `Total at VAT rate <rate> %` with the names of its lines as the description, provided the bases add up to the net total, the document has no discount or charge of its own, no line is held, every line has the rate of one row and the lines of each row share their account, their treatment as an asset or an expense and, for a reverse charge, their German rate. Otherwise the blocker stays; a held line is never folded into a line per rate;
- the original files of the bundle are attached to the invoice (they leave the intake as attached files) and the record of the document as `document-record.json`;
- the field `automation_decision` is set to the decision ([below](#the-field-on-the-purchase-invoice));
- a line whose account is in doubt ([Account per line](#fixed-rules-after-the-answer)) is an item with the account the assignment gives it like any other, so that the draft is complete and ERPNext works out its totals; the preview names each such line in `account_doubts` with its number and name, that account, its doubt, the other accounts the model weighed, the reason and what each model said. The draft gets a comment in its timeline that names each such line in the language of the acting user, and the form of a draft Purchase Invoice that a decision made shows the same lines at its top with a link to the decision (`documents_upload.draft_doubts`) until it is submitted; nothing blocks the submit.

ERPNext must work out exactly the totals the document prints: the net total, the tax and the gross total. When the chain concludes, the invoice of the decision is made without being saved and ERPNext computes it (`actions_site.erpnext_values`, the fact `tax_computed`); the preview holds what ERPNext worked out: the totals (`expected`), the tax of each rate (`tax_by_rate`) and the tax of each account (`tax_posted`), or what ERPNext said where it could not. The check `documents.totals_reproduce` fails with both amounts where they differ from what the document prints, also for the tax of a rate, and where the invoice cannot be made, so that ERPNext works out nothing, it fails with `totals_not_worked_out` and the codes of what keeps the invoice from being made (the blockers and the problem of the tax), never with a difference of totals; after the draft is made the totals ERPNext worked out are read back again, and where they differ the draft is not made and the reason names both amounts. No rounding line is ever made. The draft is submitted only in the mode Automatic, when every check passed (the draft mechanism of [the engine](engine.md#draft-actions)).

**`documents.attach_to_invoice`** attaches a document seen before (the copy of an invoice, the same invoice in another form, the receipt of a refund that prints the number of its credit note) to the invoice that exists, with the record of the document, instead of booking it. A credit note of the tax alone that names the invoice before it is attached to that invoice (the invoice of the same supplier with that number) and a comment says that its tax case is reverse charge by the seat of the issuer: a proposal at the invoice, never a change of it. The action changes no invoice, and an invoice that is booked least of all. Undoing it gives the files back, where the invoice lets them go.

**Discarding a draft.** A draft nobody changed is discarded when its decision is settled another way, such as when a person rejects the proposal ([Draft actions](engine.md#draft-actions)), as the acting user. The acting user has the roles the [operation](operation.md#the-settings-of-a-company) names, Automatisierungsbote and Accounts User, and ERPNext gives Accounts User no right to delete a purchase invoice. So a draft the acting user made and saved last, and that is still a draft, is deleted without that right: it holds nothing of anybody else. A draft another user saved last is not discarded at all, and one made by another user, such as the acting user before the settings named a new one, is deleted only with the rights of the acting user. The acting user needs no right beyond making the draft, so the health of the engine names nothing for it.

**Protected files.** A site may keep its accounting evidence unchangeable with the DocType property Protect Attached Files: a File that hangs on a submitted document of such a type can no longer be moved, changed or deleted, while a new File may still be added. So the originals are attached to the draft invoice while it is a draft, before any submit (a draft the engine discards gives them back while it is still a draft, and a draft a person submitted keeps them for good), and a document attached to an invoice that exists, usually a submitted one, becomes a new File of that invoice with the same content, and the copy in the intake, which hangs on no document, is deleted. Undoing such an attachment fails with a sentence that says the invoice protects its files, and changes nothing. The site tests run with the property off and on.

**`documents.file_away`** moves what is no invoice (a proforma invoice, an order confirmation, a reminder, anything else) to the folder Attachments with a comment that names the reason, and books nothing. Undoing it moves the files back.

Parameters of `documents.draft_invoice`: *Post on the day the document arrived*, *Only propose* (the rule never acts on its own, whatever its mode) and *Unit of measure* (Nos if empty; a quantity with a fraction is carried as one piece whatever the unit). The German rate of a reverse charge is no parameter: it comes from the supplier's history, else it is proposed ([The tax template](#the-tax-template)).

## Checks

Every check has a reason a person can act on, and a check whose input is missing fails. A check that **protects the books** also refuses a person's confirmation; a check that **only bars automation** turns a certain result into a proposal.

| Check | Fails with | Class |
|---|---|---|
| `documents.addressee_is_company` | `addressee_not_company` | books |
| `documents.supplier_matched` | `supplier_not_found`, `supplier_ambiguous`, `supplier_conflict` | books |
| `documents.not_a_duplicate` | `duplicate_document` | books |
| `documents.fixed_rules_respected` | `fixed_rules_not_respected` (with the code of the rule) | books |
| `documents.lines_assigned` | `lines_not_assigned` (with `no_lines`, `answer_missing`, `lines_held`, `line_amount_missing`, `document_charge`, `return_discount`, `vat_breakdown_differs` or `record_missing`) | books |
| `documents.totals_reproduce` | `totals_differ` (the amount printed and the amount worked out), `totals_not_worked_out` (what keeps the invoice from being made) | books |
| `documents.period_open` | `period_closed` (the day the books are closed through) | books |
| `documents.currency_is_company_currency` | `currency_differs` | books |
| `documents.bundle_not_held` (all three actions) | `bundle_held` (with the code of the hold) | books |
| `documents.attach_target_known` (attach) | `attach_target_missing` | books |
| `documents.tax_template_known` | `tax_template_unknown` (the tax case), `tax_rate_unknown` (the rate), `item_tax_template_unknown` (the rate), `reverse_charge_rates_mixed` (the rates), `reverse_charge_vat_printed` (the net amount, the VAT and the amount payable as printed) | books |
| `documents.reverse_charge_posts` | `reverse_charge_not_posted` (the input tax and the tax owed ERPNext works out) | books |
| `documents.tax_rates_known` | `reverse_charge_rate_proposed` (each line and its rate), `tax_taken_as_printed` (the rates), `tax_worked_out_from_gross` (the rate) | only automation |
| `documents.automatic_allowed` | `proposal_only_rule` | only automation |
| `documents.vat_printed` | `no_vat_printed` (the tax case) | only automation |
| `documents.recipient_printed` | `no_recipient_printed` | only automation |
| `documents.number_printed` | `no_number_printed` | only automation |
| `documents.accounts_sure` | `accounts_in_doubt` (each line whose account is in doubt: its number and name, the account of the draft and in brackets the other accounts weighed), `accounts_not_listed` (a decision made before the lines in doubt were listed) | only automation, no evidence |

`documents.vat_printed` guards a document whose record says it prints no VAT (`no_vat_printed`): where the tax case is not a reverse charge, both readings may have missed the VAT, and the gross amount would become an expense without its input tax. It passes where the document says why it charges none (a VAT row of the category `exempt` or `not_subject`, or the wording of an exemption) or where the case is `no_tax` and the supplier's latest invoices were booked without tax (`tax_case_is_latest`); otherwise a person confirms that no VAT is charged. The starter rule that books without a person tests only the gate, which a domestic supplier booked with domestic tax before passes for such a document, so this check is what keeps it a proposal.

**An invoice of a small amount** (§ 33 UStDV, `fixed_rules.small_amount`: an invoice or a receipt of a domestic seller in EUR with a gross total above 0 and up to 250) need name neither its recipient nor a number. One that prints no buyer and whose addressee is not printed is not held for the addressee: it is booked for the company whose documents it lies among, and `documents.addressee_is_company` passes (`recipient_not_printed_small_amount`), but `documents.recipient_printed` makes it a proposal (`no_recipient_printed`). One whose readings give no number is settled without one, and a number only one kind of reading gives is left out with the observation `unconfirmed_value_dropped`; the draft has no bill number and `documents.number_printed` makes it a proposal (`no_number_printed`). Such a document is seen before where an invoice of the same seller has the same date and the same grand total (`duplicates.find_duplicate`, which reads the bill date, else the posting date, and the grand total of every purchase invoice that is not cancelled). Above 250, for a foreign seller, or where a buyer is printed who is someone else, nothing changes.

`documents.accounts_sure` keeps every line whose account is in doubt from being booked without a person, whatever the rule: a rule of a company's own that books every invoice in the mode Automatic still makes such a draft a proposal. A person who confirms it confirms despite it, after checking the lines it names. Its failure also keeps the decision out of the evidence of the hit-rate gate (`counts_as_evidence=False`), in the mode Shadow and for a draft a person submitted. A reverse charge that shows VAT (`reverse_charge_vat_printed`) makes no draft whatever its lines, and its decision names that hold without the lines in doubt.

The period is closed through the later of the day frozen in the accounts settings and the end of the latest submitted period closing voucher of the company. A document in a foreign currency is held in this package. The reason codes are part of the public contract.

## The comparer

The comparer of the trigger tells the engine what a person did. For a draft a person submitted, `compare_draft` agrees where the invoice is the proposal and disagrees where it is not, with the fields that differ and both values each: the supplier, the number and the dates of the document, the currency, the tax template, the net total, the tax and the gross total, the number of items, and for each item its account and its amount. A decision records exactly what the person changed. For a shadow decision it looks at the file: an invoice the file is attached to is compared the same way; a file attached to the proposed invoice agrees for an attachment, and a file out of the intake with nothing booked agrees for a document filed away.

## The decision form

A person who opens a decision of the pack reads in words what the rule would do or did (`views.py`; the actions declare `describe`, the trigger describes the document):

- **The document:** its file, named by its file name in the head of the form and under The document, and linked only for a reader who may open it; its type, number, date, seller and total, what becomes of it (book, attach, propose the tax case, file away, hold for a person) and why it is held, and what is not known. A hold for a reason of the readings is named in words with the field or the check the record of the document gives (such as "A core value is given by too few readings: totals.total_vat"); the comment at an entry of the upload queue says the same. A document read from its page images alone says so in a line of its own (How the document was read), and so does an e-invoice whose page could not be compared with it ([Cross-checking e-invoices](#cross-checking-e-invoices)).
- **`documents.draft_invoice`:** the supplier (or the supplier to make, with the name and VAT ID the document prints), the number and the dates, the currency, the tax case and its template, the net total, the tax and the grand total, each line with its account and amount on the debit or credit side, each tax account with the tax ERPNext works out for it (also where the rates lie in item tax templates and the rows of the template carry none; a row no item's rate reaches is left out), the payable to the supplier on the other side, so that the voucher balances as ERPNext will post it, and in sentences the tax at each rate (what the document prints and what ERPNext works out, shown as failed where they differ), the item tax template the items of a rate get, each line whose account is in doubt (the line and its name, the account the draft takes, and the other accounts the model weighed, or that the draft takes the default expense account of the company and why the answer gave none), what keeps the invoice from being made, what is wrong with the tax, that the rule only proposes, and which original files and record are attached to the invoice.
- **`documents.attach_to_invoice`:** the invoice the document is added to and the files that are added, or the invoice a credit note of the tax alone names, with the sentence that its tax case is only proposed there.
- **`documents.file_away`:** the type of the document, that its files leave the intake and that nothing is booked.

The second question is visible on the decision beside the first: below the model step the form shows the follow-up question with its template and version, its model, the facts it sent (the document summary, the lines, the history of the supplier, the chart, the tax decision), its readings with their answers and its raw answer; the facts it added are among the facts the decision used.

## A person's change of a proposal

A proposal that made a draft ends in one of three ways, and the core's draft mechanism records each:

- The person **submits the draft as it is**: the comparer agrees, and the decision is confirmed.
- The person **corrects the draft and submits it**: the comparer disagrees and names every field that differs with both values. It compares every field the draft is made with: the supplier, the number and dates, the currency, the tax template, whether it is a return, the discount of the document, the remarks (only where the payment terms the draft wrote are gone from them), the totals, the number of items and for each item its name, quantity, unit, list price, discount, price, account, item tax template and amount, and the number of tax rows and for each its account, its effect and its amount (or its rate). The decision records the corrected draft as the person's change, which is what a rule is improved from and what the gate counts.
- The person **rejects the draft by deleting or cancelling it**: the core records the rejection (`draft_deleted`, `draft_cancelled`). Deleting a document deletes the files attached to it, and the draft holds the original documents, so a hook on the deletion of a Purchase Invoice (`release_files`) first gives the originals of a draft that a decision made back to the intake, where no decision waits for them; the record of the document goes with the draft. A cancelled invoice keeps its files. A draft that no decision made, and an invoice that is submitted, are left alone.

A draft that a person changed is never overwritten and never submitted by the engine, as the core says ([Draft actions](engine.md#draft-actions)).

## The starter rules

`documents_rules.load_starter_rules(company)` (POST, manager only; the button **Load Document Rules** of the Automation Company Settings) loads five rules as drafts in the mode Shadow with their titles in the language of the manager; nothing is released, and a key that exists, in any version, is left as it is. Each rule asks `documents.structure` as its model step (the answer is named `reading`).

| Rule | Conditions | Action |
|---|---|---|
| Documents: purchase invoice from a document | the route is `book`; the reading is settled, with its lines; the supplier is known and has earlier lines; every chosen account is the supplier's majority account; the tax case is that of the supplier's latest earlier lines; the fixed rules are respected; no line is held | `documents.draft_invoice` |
| Documents: purchase invoice proposed from a document | the route is `book`, the reading is settled, and one part of the gate above fails (a new supplier, an account that is not the majority, another tax case, lines that are not settled, such as a document settled without lines, a fixed rule that holds it, a held line or a line whose account is in doubt) | `documents.draft_invoice`, *Only propose* |
| Documents: attach a document seen before | the route is `attach` | `documents.attach_to_invoice` |
| Documents: credit note of the tax alone | the route is `propose_tax_change` | `documents.attach_to_invoice` |
| Documents: file away what is no invoice | the route is `file_away` | `documents.file_away` |

The two invoice rules exclude each other on every document. The second makes a draft a person confirms: a pre-filled draft instead of nothing, and never an action of its own (the check `documents.automatic_allowed` fails). A supplier the master data do not know is among the documents it takes, and is a hold: the check `documents.supplier_matched` fails, no draft is made, and the proposal holds the values to enter (the name, the VAT ID and the accounts the document prints are in its facts and in its record). Whatever else the rules leave, such as a document that is held, is a decision without a rule and with its reason (`hold_reason`), which is what the list of decisions with a reason shows.

The rules are delivered in the mode Shadow. A rule in Shadow makes nothing and changes nothing a person sees; its result is recorded and counts for its gate. A rule is promoted by a manager: to Proposal for the drafts, and to Automatic only after the hit-rate gate ([Model steps](model-steps.md#automatic-execution)) has the record of its template and model set.

## What a person sees at each outcome

| The file | What happens |
|---|---|
| An invoice of a supplier the books know, every part of the gate holds | A draft invoice with the original and the record attached; submitted by the engine only in the mode Automatic. |
| An e-invoice alone (an XML, with or without attachments) | Read as the data, no model asked for the structure; the same outcomes as above, with the XML attached as the original. |
| A PDF that carries its e-invoice, of a company that cross-checks its e-invoices | The page is read as well; the same outcomes as above where it agrees or cannot be compared, a hold where its readings agree on another number, date or total. |
| An invoice of a new supplier, another account or tax case, or settled without lines | A proposal with a draft pre-filled for the person to correct and submit; the comparison records what the person changed. |
| An invoice with a line whose account the model is not sure of, or gives none for | A proposal with a complete draft: the line has the account the model finds most likely, or the company's default expense account, and the decision names the line with the other accounts weighed, so that the person checks that field. Only a line without a usable account in a company without a default expense account keeps the draft from being made. |
| An invoice of a company with a second model, whose models name different accounts for a line | The same: a proposal with a complete draft; the line takes the first model's account and the decision says what each model answered. Where the models name different tax cases, no draft is made and the decision says that the readings do not agree on the tax case. |
| An invoice of a supplier the books do not know | A proposal without a draft, naming the supplier to make; after the supplier exists, Evaluate Again. |
| An invoice whose tax case has no identified template, or no row for a rate | A proposal that names the case or the rate, with a draft without tax rows for the person to complete. |
| An invoice the checks stop (totals that do not reproduce, a closed period, another currency, a held bundle) | A proposal that names the failed check and, where it has them, both amounts; no draft. |
| A copy or another form of an invoice that exists | The file and the record are attached to that invoice; the invoice is not changed. |
| A credit note of the tax alone | The file is attached to the invoice it names with a comment that proposes the tax case; the invoice is not changed. |
| A document that is no invoice | The file is moved out of the intake with its reason; nothing is booked. |
| Anything else, such as several documents in one file or readings that disagree | A decision without a rule with its reason; the file stays where it is. |

## The field on the purchase invoice

Purchase Invoice has the field `automation_decision` (Automation Decision), read only and not copied, which the app makes on install and migrate with the fields of the vouchers of the accounting pack, and removes with the app. A site that had the app before gets it at the next migrate. A hook on the decision log fills it when a decision names the invoice as its draft or its result; a decision in the mode Shadow names the invoice a person made, is no decision for it and links nothing, and an invoice that names a decision already keeps it.

## What is left

The review view of a draft (the fields against their readings, the page of the document) and the way in from a mailbox are not part of this page. A document in a foreign currency is held. The import of goods is held by the fixed rules and no template is identified for it.
