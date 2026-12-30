# Development

[Deutsch](../de/development.md)

## Set-up

The app needs Python 3.14. The tests without a bench, the linters and the security tools come from `requirements-dev.txt`:

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit install
```

`requirements-dev.txt` names einvoice-parser, the e-invoice reader of the app family, at the same commit as `pyproject.toml`; pip fetches it with git from GitHub. Until the library has releases, a newer commit keeps its version number and pip keeps the installed one, so an existing environment takes a newer commit only with `pip install --force-reinstall --no-deps` and that line, and a bench with `bench pip install --force-reinstall --no-deps` and the line from `pyproject.toml` after `bench update`. Dependabot does not update a dependency pinned to a commit; a newer commit is an update by hand in both files.

## Tests

- **Without a bench:** `pytest --cov` runs the tests of the modules without Frappe (the core, the packs and the block "About Automatisierungsbote") and the tests that read the files of the app, the menu, the translations and the documentation. Lines and branches of the modules without Frappe are covered to 100 %, and the run fails below that. Only the test files listed under `testpaths` in `pyproject.toml` run without a bench, so a new test file of a module without Frappe is added there.
- **With a bench:** `bench --site <site> run-tests --app automatisierungsbote` runs every test, including those of the desk in `automatisierungsbote/tests/test_desk.py`. A bench needs a database and several gigabytes of memory; the CI job "Frappe site (ERPNext v16)" builds one from Frappe and ERPNext `version-16`, installs the app on a fresh site, migrates, runs the tests, removes the app and checks the site without it.
- **A site test leaves the site as it found it.** Frappe rolls back what a test class made only when the class ends, and the order of the test modules is the order in which the file system lists them, which differs from one machine to the next. Every module of site tests therefore declares `setUpModule, tearDownModule = helpers.site_guard()`: the module fails when it leaves rows of the app's DocTypes, of the documents, files and fields the tests make around them, or of the comments, versions and error logs behind; `test_site_test_files.py` checks that every module declares it. A test whose steps commit, such as a request through the HTTP layer or a worker in a connection of its own, rolls back after each test of its class (`helpers.roll_back_each_test`) and registers each row it commits as it makes it (`helpers.remove_when_done`). An error log stays despite a rollback, so a test that causes one deletes it. A test that counts reads only what it made, its own company, rule or document, and not the whole table. A test class never inherits the tests of another test class: Frappe would skip the set-up of the second class and with it its rollback; tests that run twice, such as with and without a property, live in a class without a base that two test classes take.

## Linters

`pre-commit run --all-files` runs the checks of `.pre-commit-config.yaml`, among them `ruff` (tabs, 110 characters, double quotes, see `pyproject.toml`) and `zizmor` for the workflows. The CI also runs the semgrep rules of Frappe.

## Translations

The source texts of the user interface are English. Every text a user reads has a German row in `automatisierungsbote/translations/de.csv`; `test_translations.py` fails for a text without one, and for a row whose text the app no longer has. The label of each field of the app's DocTypes has a second row with its DocType as the third column, the context the desk translates a label in: Frappe takes a row with that context before a row without one of any app, so another app installed beside this one that translates a short text such as "Outcome" for its own purpose never changes this app's label. The test fails for a field without such a row. The sentences a decision is presented with are listed in `TEXTS` of `records/presentation.py` and of the views of a pack (`packs/accounting/views.py`); a named placeholder such as `{amount}` stays in the German text, and every reason code of a pack and of the core has a sentence, which the tests of the views and of the presentation check.

The documentation exists in English (`docs/en/`, `README.md`, `CHANGELOG.md`) and German (`docs/de/`, `README.de.md`, `CHANGELOG.de.md`). `test_docs.py` keeps them in step:

- Every English page has a German page of the same name and the other way round.
- Both have the same headings, in the same order and at the same levels.
- Each page links its mirror.
- The first line of each German page names the English page it was translated from and the SHA-256 of that page, such as `<!-- translated from docs/en/index.md sha256 … -->`. Any change to the English page changes its SHA-256, and the test fails until the German page is updated and its first line carries the new SHA-256. The failure message shows the line the test expects.

A change to the documentation therefore comes with both languages in the same pull request. Write the English page first, then the German one, then copy the expected first line from the failing test.

## Pictures of the README

The pictures of the README lie under `docs/bilder` and are made from invented data on a site of their own, through the real engine. Two scripts in `automatisierungsbote/tests/readme_pictures/` make them:

- `seed.py` builds the state on a site that has ERPNext and the app and nothing of its company: the company "Musterwerk Nord GmbH" on the chart SKR03 with its banks, customers, suppliers, payroll and invoices, the starter rules of both packs released in the modes Shadow, Proposal and Automatic, bank rows decided in every state a person meets (posted automatically, an open proposal, confirmed, rejected, undone, a near miss, a row of the stop list, shadow decisions a person's posting agrees or disagrees with, sixteen of them passing the hit-rate gate of one rule), an incoming PDF invoice with its draft purchase invoice, and a document addressed to another company that is held. It sets the German formats of the site and keeps the ones it replaced. No model is asked: the adapter's `completion` gives the answers recorded in the script, as the tests of the engine do, and every job of the queue runs in the script itself. Every name, number, IBAN and amount is invented; the IBANs carry the bank code 12345678 and valid check digits. The pictures are taken as the user `erika.muster@example.com`, whose permission on the company hides whatever else the site holds.
- `shoot.py` logs in as that user with a headless Chromium (Python with Playwright and Pillow), takes each picture as the part of its page that matters without the sidebars of the desk, brings it to 256 colours, saves it without metadata and writes it under the name the README uses.

```sh
bench --site <site> execute automatisierungsbote.tests.readme_pictures.seed.build --kwargs '{"password": "<a password for the site only>"}'
PICTURES_URL=http://<desk of the site> PICTURES_PASSWORD_FILE=<file with that password> \
  python3 automatisierungsbote/tests/readme_pictures/shoot.py docs/bilder
bench --site <site> execute automatisierungsbote.tests.readme_pictures.seed.remove
```

`seed.remove` takes the state off the site again and puts the formats back. Look at every picture in full size before it is committed. `test_readme_pictures.py` checks that both READMEs show the same pictures, that each lies under `docs/bilder` and is shown, that `shoot.py` takes exactly them, and that each is a PNG of at most 150 KB without metadata.

## A change

- Test first: a commit with the failing test before the commit that makes it pass.
- One pull request, one topic, with its documentation in both languages and its row in both changelogs.
- The CI must be green before a merge: tests with and without a bench, linters and the security checks.

See [CONTRIBUTING.md](../../CONTRIBUTING.md) and [AGENTS.md](../../AGENTS.md) for the rules of a contribution.
