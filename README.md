<div align="center">

<img src="docs/bilder/automatisierungsbote-bote.svg" alt="The Automatisierungsbote: a messenger figure in green with a helmet, a mask and a cape, the mark of Automatisierungsbote on its chest and a card with a branching rule in its hand" width="200">

# Automatisierungsbote

**Automates business transactions in ERPNext 16 by rules and LLM steps, with fixed checks, a review queue and a decision log.**

Part of [ERP-Germany](https://github.com/encircle360-oss/erp-germany), the free ERP for German companies, built on ERPNext.

[![App](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/app.yml/badge.svg)](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/app.yml)
[![Linters](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/linters.yml/badge.svg)](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/linters.yml)
[![Security](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/security.yml/badge.svg)](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/security.yml)
[![Release](https://img.shields.io/github/v/release/encircle360-oss/automatisierungsbote?label=Release&color=blue)](https://github.com/encircle360-oss/automatisierungsbote/releases/latest)
[![Last commit](https://img.shields.io/github/last-commit/encircle360-oss/automatisierungsbote?label=Last%20commit)](https://github.com/encircle360-oss/automatisierungsbote/commits/main)
[![License](https://img.shields.io/github/license/encircle360-oss/automatisierungsbote?label=License)](LICENSE)
[![ERPNext 16](https://img.shields.io/badge/ERPNext-16-0089FF)](https://github.com/frappe/erpnext)
[![Matrix](https://img.shields.io/badge/Matrix-Join%20Chat-0dbd8b?logo=matrix&logoColor=white)](https://matrix.to/#/#oss:encircle360.com)

[A look inside](#a-look-inside) · [Installation](#installation) · [Documentation](#documentation) · [Contributing](#contributing) · [Deutsch](README.de.md)

</div>

<p align="center">
  <a href="docs/bilder/entscheidung-zahlungseingang.png"><img src="docs/bilder/entscheidung-zahlungseingang.png" width="820" alt="An open proposal for an incoming payment of 1,428.00 EUR from a customer: the bank row, the proposed payment against the open sales invoice, why (the IBAN belongs to the customer, the text names the invoice), 16 checks passed and the buttons Confirm, Change and Reject"></a>
</p>

<div align="center">

<table width="820">
  <tr>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/entscheidungen.png"><img src="docs/bilder/entscheidungen.png" width="195" alt="List of decisions: each bank row or document with its date, amount and counterparty, its status (open proposal, executed, rejected, undone, no rule matches, shadow not yet compared, shadow agrees or disagrees) and the mode and rule it was decided in"></a><br><sub>The decisions</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/entscheidung-eingangsrechnung.png"><img src="docs/bilder/entscheidung-eingangsrechnung.png" width="195" alt="An open proposal for an incoming PDF invoice of an office supplier: the document as read, the draft purchase invoice with supplier, dates, tax case, tax template, totals and an account for each line, the tax checked against what ERPNext works out, and the draft already made for a person to submit"></a><br><sub>An incoming document</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/regel.png"><img src="docs/bilder/regel.png" width="195" alt="A released rule in the mode Proposal: its key, title, company, version, state, mode and content hash, the trigger, the four conditions (incoming payment, the counterparty is a customer, the party is known, the account is no own account) and the action that makes the payment"></a><br><sub>A rule</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/schattenvergleich.png"><img src="docs/bilder/schattenvergleich.png" width="195" alt="Report Shadow Comparison from September to November 2026: per rule in Shadow the shadow decisions, how many agree with what a person posted, how many disagree with the basis of the comparison, how many are pending, and the state of the hit-rate gate"></a><br><sub>The shadow comparison</sub>
    </td>
  </tr>
</table>

</div>

<p align="center"><sub>All data shown is invented example data.</sub></p>

> **Status: before 1.0, first production use still ahead.** Try the app on a copy of your site first, and let its rules prove themselves in Shadow and Proposal before you rely on them. [More on the status](#status)

Automatisierungsbote automates business transactions in ERPNext by rules. Every decision passes fixed checks, lands in a review queue when it is not certain, and is recorded in a decision log. The rules decide what the data makes certain. Where a rule has to read a document or choose among candidates, it asks a large language model (LLM, a kind of AI) one bounded question: today an LLM reads an incoming invoice from its text and its page images into one record and proposes the account of each line. Every answer is read strictly and passes the fixed checks, what an LLM reads from a document it reads twice and the readings must agree (with a second model, all answers of both), a rule with an LLM step runs without a person only after its hit-rate gate, and every question and answer is recorded with the decision. The first pack books from bank and PayPal data: transfers between own accounts, the payment of an open invoice, fees, and payments to authorities and payroll against posted liabilities. The second pack turns incoming documents into draft purchase invoices.

"Bote" is German for messenger or courier, and the name follows the naming of its sibling projects.

## What exists today

- A Frappe app for Frappe 16 and ERPNext 16 with its module, a workspace, an entry in the sidebar and on the rail of the desk, and the block "About Automatisierungsbote" with the installed version.
- The registry of the core, into which packs declare triggers, fact providers with typed facts, actions, checks and prompt templates.
- The rule model of the core as pure Python: conditions evaluated in three values, rule versions with a hash, states and modes, outcome classes, the decision record and the hit-rate gate from shadow to automatic.
- The DocTypes of the core: rule versions that a manager writes, releases, suspends, retires and amends, and that keep their content once released; the decision log, which only the app writes and nobody can change, with confirm, change, reject and undo of a decision; and the settings of each company with its acting user, which they refuse when it cannot read the accounts of its company. The engine evaluates submitted documents in the background, records one decision per evaluation and executes only what is certain and automatic.
- The accounting pack: its decisions on bank data as pure functions, its settings per company, and the actions that post a transfer leg, an invoice payment, a fee, interest or a liability payment in ERPNext, reconcile it with its Bank Transaction and undo it; a voucher it posts links the decision it was posted for. The engine calls them when a person confirms a proposal and, in the mode Automatic, for a case that is certain ([Accounting pack](docs/en/accounting.md)).
- The documents pack: files that arrive in the incoming folder or are uploaded from the list of Purchase Invoices become cases of their company. Each document is read by a language model (LLM) from its text and from its page images, a document without a text layer twice from its page images, and the readings are settled into one record. An account is proposed for each line; with a second model, the two answers settle on what is booked. The pack drafts a purchase invoice with its original attached, attaches the document to an invoice that exists, or files it away. An invoice of a small amount gets its tax worked out from its gross total, and a document that prints no VAT becomes a proposal unless the document or the supplier's earlier invoices explain why. A document held for a reason of its readings shows the reason in words, with the field or check it concerns ([Documents pack](docs/en/documents.md)).
- The receivables pack: decides which dunning levels of overdue Sales Invoices are made and sent once a company switches it on. Forderungsbote finds the cases due and makes the Dunning with the charges of its level, Versandbote sends it by a dispatch rule; the rules say in which mode each level runs, a level marked "By Confirmation" is always proposed, and checks keep a Dunning from going out on its own when the bank data are stale, an unassigned payment could be the invoice's, a row is collected by direct debit or the customer is never dunned automatically ([Receivables pack](docs/en/receivables.md)).
- LLM steps (model steps): a rule may ask a language model (LLM) one bounded question through a Flow Model of Frappe's Flow module, optionally with a second model whose answer must agree; the answer is read strictly and recorded with the decision. The operator chooses the model, and with it its provider; a local model can be used, so that the data stays on the operator's own infrastructure. Without the Flow module of Frappe the app works with rules alone: model steps cannot be allowed, and a rule with one cannot be released ([Model steps](docs/en/model-steps.md)).
- The provider of rule proposals for the reconciliation workbench of Bankbote ([Interface](docs/en/bankbote-interface.md)).
- Four reports and a print format for the review and the documentation of the procedure: the automatic postings by month with their monthly list, the money open in transit, the shadow comparison, the rule register, and the rule sheet of a rule version ([Reports](docs/en/reports.md)).

What the app is meant to become is described in general words under [Architecture](docs/en/architecture.md).

## A look inside

The pictures show Automatisierungsbote with ERPNext 16 in German, with the invented data of [the pictures' seed](docs/en/development.md#pictures-of-the-readme): the company, its banks, IBANs, customers, suppliers, document numbers and amounts are made up, and no language model (LLM) was asked. A click on a picture opens it in full size.

<table>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidungen.png"><img src="docs/bilder/entscheidungen.png" width="280" alt="List of decisions: each bank row or document with its date, amount and counterparty, its status (open proposal, executed, rejected, undone, no rule matches, shadow not yet compared, shadow agrees or disagrees) and the mode and rule it was decided in"></a><br>
      The decisions: every bank row and document the rules looked at, with its status and the mode of its rule.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-zahlungseingang.png"><img src="docs/bilder/entscheidung-zahlungseingang.png" width="280" alt="An open proposal for an incoming payment of 1,428.00 EUR from a customer: the bank row, the proposed payment against the open sales invoice, why (the IBAN belongs to the customer, the text names the invoice), 16 checks passed and the buttons Confirm, Change and Reject"></a><br>
      An open proposal for a bank row: the row, the payment the rule proposes, why, and the checks; a person confirms, changes or rejects it.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-eingangsrechnung.png"><img src="docs/bilder/entscheidung-eingangsrechnung.png" width="280" alt="An open proposal for an incoming PDF invoice of an office supplier: the document as read, the draft purchase invoice with supplier, dates, tax case, tax template, totals and an account for each line, the tax checked against what ERPNext works out, and the draft already made for a person to submit"></a><br>
      An incoming document: what was read from it and the draft purchase invoice a rule made of it, with an account for each line, for a person to check and submit.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/regel.png"><img src="docs/bilder/regel.png" width="280" alt="A released rule in the mode Proposal: its key, title, company, version, state, mode and content hash, the trigger, the four conditions (incoming payment, the counterparty is a customer, the party is known, the account is no own account) and the action that makes the payment"></a><br>
      A rule: when it applies, what it does and in which mode it runs, Shadow, Proposal or Automatic; a released rule keeps its content.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/einstellungen.png"><img src="docs/bilder/einstellungen.png" width="280" alt="Automation Company Settings of a company: evaluation on, the day from which documents are evaluated, the main switch for automatic execution, the acting user, model steps allowed with an invented model called Model A, an optional second model, and the model set-up"></a><br>
      The settings of a company: from when documents are evaluated, the main switch for automatic execution, the acting user and the model of the model steps.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/schattenvergleich.png"><img src="docs/bilder/schattenvergleich.png" width="280" alt="Report Shadow Comparison from September to November 2026: per rule in Shadow the shadow decisions, how many agree with what a person posted, how many disagree with the basis of the comparison, how many are pending, and the state of the hit-rate gate"></a><br>
      The shadow comparison: how the decisions of each rule in Shadow compare with what a person posted, the measure of the hit-rate gate.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/belege-hochladen.png"><img src="docs/bilder/belege-hochladen.png" width="280" alt="The list of purchase invoices with the dialog Upload Documents open: the company and a field to drop or choose the files of incoming documents"></a><br>
      Upload Documents on the list of purchase invoices takes the files of incoming documents into the intake of a company.
    </td>
  </tr>
</table>

## Status

The app decides submitted bank transactions and incoming documents by rules, records every decision and executes only what its checks and the mode of its rule allow. The modules without Frappe are covered by unit tests with 100 % line and branch coverage. In the CI, the app is installed on a fresh Frappe site with ERPNext 16, migrated twice, tested there and removed again; the site tests run the engine end to end, among them a suite of invented bank rows from the submitted row through the decision to the posted and reconciled voucher and its undo, the documents pack from a file to a draft purchase invoice, and the interface for the reconciliation workbench of Bankbote. Rules, records and interfaces may still change before 1.0.

A new rule starts in the mode Shadow, in which it posts nothing and its decisions are compared with what a person posts. It can be set to Automatic only from Shadow and only when its hit-rate gate has passed: at least 15 compared shadow decisions over at least one calendar month, all agreeing, and for a rule with a model step at least 50 with at least 98 % agreeing and no disagreement among the last 50. Even then nothing is executed without a person until Allow Automatic Execution is turned on in the settings of the company, which is off by default; while it is off, every rule goes at most as far as a proposal. Try the app on a copy of your site first, and let its rules prove themselves in Shadow and Proposal before you rely on them ([Rule model](docs/en/rules.md#hit-rate-gate), [First steps](docs/en/first-steps.md)).

## Requirements

- Frappe 16 and ERPNext 16
- Python 3.14
- For the accounting pack: Bankbote 0.18.0 or later on the same site (the first version with `bankbote.interface` 1); the core and the other packs work without it
- For the receivables pack: Forderungsbote and Versandbote on the same site; the core and the other packs work without them

## Installation

To try it, first on a copy of a site:

```sh
bench get-app https://github.com/encircle360-oss/automatisierungsbote
bench --site <site> install-app automatisierungsbote
```

## Documentation

- [Documentation](docs/en/index.md)
- [Development](docs/en/development.md)
- [Interface for the Bankbote reconciliation workbench](docs/en/bankbote-interface.md)
- [Changelog](CHANGELOG.md)

## Contributing

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Security issues go through [SECURITY.md](SECURITY.md), not a public issue.

For questions and exchange with maintainers and users there is the Matrix room [#oss:encircle360.com](https://matrix.to/#/#oss:encircle360.com).

Who uses the projects is listed at ERP-Germany under [Used by](https://github.com/encircle360-oss/erp-germany/blob/main/ADOPTERS.md).

## Licence

Automatisierungsbote is free software under the [GNU Affero General Public License v3.0 or later](LICENSE), by encircle360 GmbH and all contributors.

Introduction, operation and support: [encircle360.com](https://encircle360.com/?ref=automatisierungsbote)

## Disclaimer

Automatisierungsbote comes without any warranty, as the licence says. It is before 1.0, and its first production use is still ahead. Whoever runs it remains responsible for every posting in their ERPNext, including those the app proposes or makes.
