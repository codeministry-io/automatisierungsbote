# Notes for coding agents

Coding agents may work on this project, for maintainers and contributors alike. The person who opens a pull request remains responsible for it and must understand the change. This file is the entry point; the rules are in [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/en/development.md](docs/en/development.md) and apply to people and agents alike.

## What an agent needs to know

- **Project:** a Frappe app for Frappe 16 and ERPNext 16 at the root of the repository, Python 3.14, tabs, `ruff`. It is meant to automate business transactions in ERPNext by rules; today it has the rule model, the DocTypes of the core, the accounting pack and the engine that evaluates submitted documents ([docs/en/index.md](docs/en/index.md)).
- **Structure:** `automatisierungsbote/core/` is the domain-neutral core and imports no Frappe; `automatisierungsbote/packs/` holds the packs, which register fact providers, actions and checks into the registry of the core (`core/registry.py`); the packs are `packs/accounting/` and `packs/documents/` (documented in [docs/en/documents.md](docs/en/documents.md)). The Frappe side is `hooks.py`, the module `automatisierungsbote/automatisierungsbote/` with workspace, sidebar and the DocTypes of the core (`doctype/`), `rules.py` and `decisions.py` with the actions on rules and decisions, `parameter_links.py` with the check of the documents a link parameter names, which saving, releasing and executing a rule ask, `engine.py` with the hook, the evaluation job and the sweep (its pure part is `core/evaluation.py`), `flow_adapter.py`, the one module that asks a Flow Model of Frappe the question of a model step (its pure parts are `core/questions.py` and `core/model_route.py`, which derives the route of the call from the configuration Flow gives), `model_setup.py`, which reads and writes the setup of the model questions of a company (its pure parts are `core/context.py`, `core/setups.py` and `core/trial.py`), `guard.py` for what only the app writes, `transactions.py`, which rolls back to a savepoint of the app also when the database has ended the transaction, `access.py`, the one place that checks the roles of the reviewer and the manager, `records/` (the stored form of the core's values, without Frappe and covered to 100 %), `site_registry.py`, `messages.py`, `dock/`, the block "About Automatisierungsbote" (`about.py`, `about_block.py`, `fixtures/`), `install.py` with the roles, `integrations/` with what the app provides to other apps through a hook (the provider for the reconciliation workbench of Bankbote, [docs/en/bankbote-interface.md](docs/en/bankbote-interface.md)), which nothing else of the app imports, and `translations/de.csv`. See [docs/en/architecture.md](docs/en/architecture.md) and [docs/en/data-model.md](docs/en/data-model.md). See [docs/en/architecture.md](docs/en/architecture.md).
- **Tests:** in `automatisierungsbote/tests/`. The tests without a bench run with `pytest --cov` and cover the modules without Frappe to 100 %; the tests of the desk and the DocTypes (`test_desk.py`, `test_automation_*.py`, `test_roles.py`, with the test-only pack `tests/pack.py`) and the steps around them (`tests/ci.py`) run with a bench, which the CI provides (`.github/workflows/app.yml`). Do not build a bench locally when memory is short; `pytest --cov` and `pre-commit run --all-files` are enough locally.
- **Languages:** code, comments, commit messages and pull requests are English. The user interface has English source texts and a complete German translation in `translations/de.csv`. The documentation is English with a German mirror; `test_docs.py` fails when they drift apart (see [Translations](docs/en/development.md#translations)).
- **Commits:** English, imperative, lower case, without prefixes and without trailers, completing "If applied, this commit will …".

## Guard rails

1. **Test first, visible in the history.** First a commit with the failing test, then the commit that makes it pass. No test is weakened, skipped or deleted to get green. The modules without Frappe stay at 100 % line and branch coverage.
2. **Fail closed.** Nothing that is not certain is posted automatically. A case the checks cannot settle goes to review, never into the books.
3. **Money is exact.** Amounts are `Decimal`, never `float`, and are never rounded silently.
4. **No real data.** No real names, companies, IBANs, amounts, references, addresses, credentials or host names in code, tests, fixtures, logs, issues, commits or pull requests. Test data is invented; addresses use `example.com`.
5. **No secrets.** An agent never asks for, reads, stores or logs a password, API key, token or certificate of a real system.
6. **One pull request, one topic.** Documentation in both languages and the changelog entry in both changelogs come in the same pull request.
7. **Nothing unreviewed on `main`.** Every change reaches `main` through a pull request with green CI.
8. **Pinned dependencies.** Whatever is added is pinned exactly and justified; actions by commit SHA with the version as a comment.
9. **New DocTypes and custom fields only with the maintainer's approval.** Propose them in an issue or pull request description first; do not add them, or fields on stock DocTypes, on your own.
10. **No mention of AI tools.** Code, documentation, commits and pull requests do not name AI tools, coding agents or assistants as authors of or contributors to a change, not even in trailers or footers.
11. **Name only what the app builds on.** Frappe and ERPNext may be named; other products are not. Other projects may inspire; code is written independently.
12. **The documentation describes what exists.** Planned behaviour is not described as if it were built.

## Recurring tasks

- **A text in the user interface:** English source text in the code, its German row in `translations/de.csv`; `test_translations.py` checks both directions.
- **A page of the documentation:** the English page under `docs/en/`, the German page of the same name under `docs/de/` with the same headings and a link to each other, and the first line of the German page as the failing `test_docs.py` shows it.
- **An entry of a pack:** a test in the pack's tests, the callable in the pack, and its registration in the pack's `register(registry)` under a plain name that is unique within its kind.
