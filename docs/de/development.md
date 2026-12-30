<!-- translated from docs/en/development.md sha256 825fd7be9fc950bf466c2f9fb9ce1175c389354ce1d7371d7eb327d38e43bddd -->
# Entwicklung

[English](../en/development.md)

## Einrichtung

Die App braucht Python 3.14. Die Tests ohne Bench, die Linter und die Sicherheitswerkzeuge kommen aus `requirements-dev.txt`:

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit install
```

`requirements-dev.txt` nennt einvoice-parser, den E-Rechnungs-Leser der App-Familie, mit demselben Commit wie `pyproject.toml`; pip holt ihn mit git von GitHub. Solange die Bibliothek keine Releases hat, behält ein neuerer Commit ihre Versionsnummer und pip behält die installierte, daher übernimmt eine bestehende Umgebung einen neueren Commit nur mit `pip install --force-reinstall --no-deps` und dieser Zeile, und eine Bench nach `bench update` mit `bench pip install --force-reinstall --no-deps` und der Zeile aus `pyproject.toml`. Dependabot aktualisiert keine Abhängigkeit, die auf einen Commit festgelegt ist; ein neuerer Commit ist eine Änderung von Hand in beiden Dateien.

## Tests

- **Ohne Bench:** `pytest --cov` führt die Tests der Module ohne Frappe aus (Kern, Pakete und der Kasten „Über Automatisierungsbote“) und die Tests, die die Dateien der App, das Menü, die Übersetzungen und die Dokumentation lesen. Zeilen und Zweige der Module ohne Frappe sind zu 100 % abgedeckt, und darunter schlägt der Lauf fehl. Ohne Bench laufen nur die Testdateien, die unter `testpaths` in `pyproject.toml` stehen; eine neue Testdatei eines Moduls ohne Frappe wird deshalb dort eingetragen.
- **Mit Bench:** `bench --site <site> run-tests --app automatisierungsbote` führt alle Tests aus, auch die des Desks in `automatisierungsbote/tests/test_desk.py`. Eine Bench braucht eine Datenbank und mehrere Gigabyte Speicher; der CI-Job „Frappe site (ERPNext v16)“ baut eine aus Frappe und ERPNext `version-16`, installiert die App auf einer frischen Site, migriert, führt die Tests aus, entfernt die App und prüft die Site ohne sie.
- **Ein Site-Test hinterlässt die Site, wie er sie vorgefunden hat.** Frappe rollt zurück, was eine Testklasse angelegt hat, erst am Ende der Klasse, und die Reihenfolge der Testmodule ist die, in der das Dateisystem sie auflistet, und die ist von Rechner zu Rechner verschieden. Jedes Modul mit Site-Tests erklärt deshalb `setUpModule, tearDownModule = helpers.site_guard()`: Das Modul schlägt fehl, wenn es Zeilen der DocTypes der App, der Dokumente, Dateien und Felder, die die Tests um sie herum anlegen, oder der Kommentare, Versionen und Fehlerprotokolle hinterlässt; `test_site_test_files.py` prüft, dass jedes Modul ihn erklärt. Ein Test, dessen Schritte committen, etwa eine Anfrage über die HTTP-Schicht oder ein Worker in einer eigenen Verbindung, rollt nach jedem Test seiner Klasse zurück (`helpers.roll_back_each_test`) und meldet jede Zeile, die er committet, an, sobald er sie anlegt (`helpers.remove_when_done`). Ein Fehlerprotokoll bleibt trotz Rollback bestehen, deshalb löscht ein Test, der eines auslöst, es wieder. Ein Test, der zählt, liest nur, was er selbst angelegt hat, seine eigene Firma, Regel oder sein eigenes Dokument, und nicht die ganze Tabelle. Eine Testklasse erbt nie die Tests einer anderen Testklasse: Frappe würde das Einrichten der zweiten Klasse und damit ihren Rollback überspringen; Tests, die zweimal laufen, etwa ohne und mit einer Eigenschaft, stehen in einer Klasse ohne Basis, die zwei Testklassen übernehmen.

## Linter

`pre-commit run --all-files` führt die Prüfungen aus `.pre-commit-config.yaml` aus, darunter `ruff` (Tabs, 110 Zeichen, doppelte Anführungszeichen, siehe `pyproject.toml`) und `zizmor` für die Workflows. Die CI führt zusätzlich die semgrep-Regeln von Frappe aus.

## Übersetzungen

Die Ausgangstexte der Oberfläche sind englisch. Jeder Text, den ein Benutzer liest, hat eine deutsche Zeile in `automatisierungsbote/translations/de.csv`; `test_translations.py` schlägt bei einem Text ohne Zeile fehl und bei einer Zeile, deren Text die App nicht mehr hat. Die Beschriftung jedes Felds der DocTypes der App hat eine zweite Zeile mit ihrem DocType als dritter Spalte, dem Kontext, in dem der Desk eine Beschriftung übersetzt: Frappe nimmt eine Zeile mit diesem Kontext vor einer Zeile ohne Kontext jeder App, sodass eine andere App neben dieser, die einen kurzen Text wie „Outcome“ für ihren eigenen Zweck übersetzt, die Beschriftung dieser App nie ändert. Der Test schlägt bei einem Feld ohne eine solche Zeile fehl. Die Sätze, mit denen eine Entscheidung dargestellt wird, stehen in `TEXTS` von `records/presentation.py` und der Ansichten eines Pakets (`packs/accounting/views.py`); ein benannter Platzhalter wie `{amount}` bleibt im deutschen Text erhalten, und jeder Grundcode eines Pakets und des Kerns hat einen Satz, was die Tests der Ansichten und der Darstellung prüfen.

Die Dokumentation gibt es auf Englisch (`docs/en/`, `README.md`, `CHANGELOG.md`) und auf Deutsch (`docs/de/`, `README.de.md`, `CHANGELOG.de.md`). `test_docs.py` hält beide gleich:

- Zu jeder englischen Seite gibt es eine deutsche Seite mit demselben Namen und umgekehrt.
- Beide haben dieselben Überschriften, in derselben Reihenfolge und auf denselben Ebenen.
- Jede Seite verlinkt ihren Spiegel.
- Die erste Zeile jeder deutschen Seite nennt die englische Seite, aus der sie übersetzt ist, und deren SHA-256, etwa `<!-- translated from docs/en/index.md sha256 … -->`. Jede Änderung an der englischen Seite ändert ihren SHA-256, und der Test schlägt fehl, bis die deutsche Seite nachgezogen ist und ihre erste Zeile den neuen SHA-256 trägt. Die Fehlermeldung zeigt die Zeile, die der Test erwartet.

Eine Änderung an der Dokumentation kommt deshalb mit beiden Sprachen im selben Pull Request. Erst die englische Seite schreiben, dann die deutsche, dann die erwartete erste Zeile aus dem fehlschlagenden Test übernehmen.

## Bilder des README

Die Bilder des README liegen unter `docs/bilder` und entstehen aus erfundenen Daten auf einer eigenen Site, durch die echte Engine. Zwei Skripte in `automatisierungsbote/tests/readme_pictures/` machen sie:

- `seed.py` baut den Stand auf einer Site, die ERPNext und die App hat und nichts von ihrem Unternehmen: das Unternehmen „Musterwerk Nord GmbH“ im Kontenrahmen SKR03 mit seinen Banken, Kunden, Lieferanten, Löhnen und Rechnungen, die Startregeln beider Pakete freigegeben in den Modi Schatten, Vorschlag und Automatisch, Bankzeilen, entschieden in jedem Zustand, dem eine Person begegnet (automatisch gebucht, ein offener Vorschlag, bestätigt, abgelehnt, rückgängig gemacht, ein Beinahe-Treffer, eine Zeile der Sperrliste, Schattenentscheidungen, mit denen die Buchung einer Person übereinstimmt oder nicht, sechzehn davon über der Trefferquoten-Schwelle einer Regel), eine eingegangene PDF-Rechnung mit dem Entwurf ihrer Eingangsrechnung und ein Beleg an ein anderes Unternehmen, der angehalten wird. Es setzt die deutschen Formate der Site und hebt die ersetzten auf. Kein Modell wird gefragt: `completion` des Adapters gibt die im Skript festgehaltenen Antworten, wie in den Tests der Engine, und jeder Job der Warteschlange läuft im Skript selbst. Jeder Name, jede Nummer, jede IBAN und jeder Betrag ist erfunden; die IBANs tragen die Bankleitzahl 12345678 und gültige Prüfziffern. Die Bilder werden als Benutzer `erika.muster@example.com` aufgenommen, dessen Berechtigung auf das Unternehmen alles andere auf der Site ausblendet.
- `shoot.py` meldet sich mit einem Chromium ohne Fenster als dieser Benutzer an (Python mit Playwright und Pillow), nimmt jedes Bild als den Teil seiner Seite auf, auf den es ankommt, ohne die Seitenleisten des Desks, bringt es auf 256 Farben, speichert es ohne Metadaten und schreibt es unter dem Namen, den das README verwendet.

```sh
bench --site <site> execute automatisierungsbote.tests.readme_pictures.seed.build --kwargs '{"password": "<ein Passwort nur für die Site>"}'
PICTURES_URL=http://<Desk der Site> PICTURES_PASSWORD_FILE=<Datei mit diesem Passwort> \
  python3 automatisierungsbote/tests/readme_pictures/shoot.py docs/bilder
bench --site <site> execute automatisierungsbote.tests.readme_pictures.seed.remove
```

`seed.remove` nimmt den Stand wieder von der Site und stellt die Formate zurück. Jedes Bild vor dem Commit in voller Größe ansehen. `test_readme_pictures.py` prüft, dass beide READMEs dieselben Bilder zeigen, dass jedes unter `docs/bilder` liegt und gezeigt wird, dass `shoot.py` genau sie aufnimmt und dass jedes ein PNG von höchstens 150 KB ohne Metadaten ist.

## Eine Änderung

- Test zuerst: ein Commit mit dem fehlschlagenden Test vor dem Commit, der ihn grün macht.
- Ein Pull Request, ein Thema, mit seiner Dokumentation in beiden Sprachen und seiner Zeile in beiden Changelogs.
- Vor einem Merge muss die CI grün sein: Tests mit und ohne Bench, Linter und die Sicherheitsprüfungen.

Die Regeln eines Beitrags stehen in [CONTRIBUTING.md](../../CONTRIBUTING.md) und [AGENTS.md](../../AGENTS.md).
