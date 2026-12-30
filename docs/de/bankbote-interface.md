<!-- translated from docs/en/bankbote-interface.md sha256 044a80b2781589b4c6e2805fa037b1127904b5802da7a9f8027f152e436287cd -->
# Schnittstelle für das Abgleichwerkzeug von Bankbote

[English](../en/bankbote-interface.md)

Bankbote, die Schwester-App, die Kontoauszüge in ERPNext liefert, soll ein Abgleichwerkzeug bekommen: eine Seite, auf der eine Person Bankzeilen mit Belegen abgleicht. Ist Automatisierungsbote auf derselben Site installiert, zeigt das Werkzeug neben seinen eigenen Kandidaten die offenen Vorschläge der Regeln dieser App, lässt eine Person sie bestätigen oder ablehnen und hält im Entscheidungslog dieser App fest, was eine Person von Hand gebucht hat. Diese Seite ist der Vertrag dieser Naht, Schnittstellenversion 1, wie Automatisierungsbote sie anbietet. Sie ist so geschrieben, dass die nutzende Seite und ein Testanbieter für deren Tests allein aus ihr gebaut werden können.

Automatisierungsbote besitzt seine Regeln, die Engine, das Entscheidungslog, die Prüfungen, Bestätigen und Ablehnen und den Entwurf einer Regel aus einer Entscheidung. Das Werkzeug besitzt seine Seite, seine Kandidaten und deren Rangfolge und den Aufbau, das Buchen und Abgleichen jedes Belegs für eine Bankzeile, auch derer des Pakets Buchhaltung, das sie über die eigene Schnittstelle von Bankbote bucht ([Paket Buchhaltung](accounting.md#einstellungen)). Von Bankbote wird hier nichts importiert; der Kern und die anderen Pakete arbeiten ohne Bankbote genauso, und das Paket Buchhaltung sagt, dass es Bankbote braucht.

## Den Anbieter finden

- Automatisierungsbote nennt seinen Anbieter in seiner `hooks.py`: `bankbote_reconciliation_providers = ["automatisierungsbote.integrations.bankbote.PROVIDER"]`. Das Werkzeug liest `frappe.get_hooks("bankbote_reconciliation_providers")` und löst einen Eintrag mit `frappe.get_attr` auf. Ohne Automatisierungsbote gibt es keinen Eintrag.
- `PROVIDER` ist ein Objekt mit sieben Methoden, die `describe` aufzählt: `describe`, `proposals`, `confirm`, `reject`, `record_manual`, `record_undo` und `rule_draft`. Es sind Python-Aufrufe im selben Prozess, keine Methoden des Desks oder von REST; das Werkzeug bietet eigene Methoden an und ruft aus ihnen den Anbieter auf.
- Das Werkzeug ruft zuerst `describe()` auf und nutzt den Anbieter nur, wenn `interface` eine Version ist, die es unterstützt. Sonst arbeitet es für diese Anfrage ohne den Anbieter. Eine Methode, die nicht in `functions` steht oder die das Anbieterobjekt nicht hat, ruft das Werkzeug nicht auf; einem älteren Anbieter von Schnittstelle 1 kann eine fehlen, etwa `record_undo`.
- Ohne Bankbote liest niemand den Hook; der Eintrag ist eine Zeichenkette und lädt nichts. Kein Modul dieser App außerhalb von `automatisierungsbote/integrations/` importiert den Anbieter, und ein Test hält das fest.

## Aufrufe, Transaktionen und Ergebnisse

- **Als die Person.** Jede Methode läuft im Request der angemeldeten Person (`frappe.session.user`) und prüft deren Rechte. Bestätigen bucht den Beleg als handelnder Benutzer des Unternehmens, wie das Bestätigen im Desk ([Betrieb](operation.md)).
- **In der Transaktion des Aufrufers.** Keine Methode schreibt die Transaktion fest oder rollt sie zurück. Wo eine Methode schreibt, nutzt sie eigene Sicherungspunkte und rollt nur bis zu ihnen zurück: Was das Werkzeug gebucht und was der Anbieter festgehalten hat, wird mit dem Request des Werkzeugs gemeinsam festgeschrieben oder zurückgerollt.
- **Sperren.** `confirm` und `reject` sperren die Entscheidung und die Entscheidungen zu ihrer Zeile bis zum Ende des Requests (`SELECT … FOR UPDATE`); `record_manual` und `record_undo` sperren die Banktransaktion und die Entscheidungen zu ihr.
- **Argumente** sind Python-Werte, wie bei jeder Methode beschrieben, kein JSON-Text.
- **Ergebnisse** sind Dicts, die `json.dumps` so schreibt, wie sie sind: Zeichenketten, ganze Zahlen, Wahrheitswerte, `None`, Listen und Dicts. Jedes hat den Schlüssel `ok`, außer dem Ergebnis von `describe`. Ein Erfolg hat `"ok": True` und die Schlüssel seiner Methode.
- **Ablehnungen.** Eine Methode, die ablehnt, gibt `{"ok": False, "reason": <Code>, "message": <Satz>}` zurück und hat nichts geändert. `reason` ist ein fester Code aus der [Tabelle unten](#grundcodes); `message` ist ein Satz in der Sprache der Person, der sagt, was falsch ist und was zu tun ist, auf Englisch oder Deutsch. Nur `record_manual` und `record_undo` lösen eine Ausnahme aus, statt eine Ablehnung zurückzugeben (siehe dort).
- **Texte** eines Ergebnisses (Kopfzeile, Beleg, Gründe, Prüfungen, Hinweise) sind in der Sprache der Person, mit den Datums- und Zahlenformaten der Site. Sie sind zum Anzeigen da, nicht zum Rechnen.

## describe()

Keine Argumente. Lehnt nie ab und braucht kein Recht.

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `app` | str | immer `"automatisierungsbote"` |
| `version` | str | die Version der installierten App, etwa `"0.3.1"` |
| `interface` | int | die Schnittstellenversion, die der Anbieter spricht: `1` |
| `functions` | list of str | die Namen der Methoden, die der Anbieter anbietet, sortiert, etwa `"record_undo"`; heute alle sieben |

## proposals(bank_transactions)

Die offenen Vorschläge der Regeln zu Bankzeilen. Liest nur, bis auf den Eintrag im Error Log für einen Vorschlag, der sich nicht zeigen lässt (unten).

**Argument.** `bank_transactions`: eine Liste (oder ein Tupel) der Namen von Banktransaktionen, höchstens 200 Einträge, jeder eine nicht leere Zeichenkette. Ein doppelt genannter Name wird einmal beantwortet.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `rows` | dict | für jede genannte Banktransaktion, die es gibt und die die Person lesen darf: ihr Name als Schlüssel und als Wert der Vorschlag (unten) oder `None` |

Eine Zeile, die es nicht gibt oder die die Person nicht lesen darf, steht nicht in `rows`. Der Wert ist `None`, wenn die Zeile keinen Vorschlag hat, der auf eine Person wartet, oder wenn die Person die Entscheidung nicht lesen darf. Ein Vorschlag wartet auf eine Person, wenn die Regel ihn im Modus Vorschlag entschieden hat, er nicht ausgeführt ist, niemand ihn bestätigt, geändert oder abgelehnt hat und keine spätere Entscheidung zur Zeile ihn ersetzt, auch keine von Hand. Eine Zeile hat höchstens einen.

**Ein Vorschlag** ist ein Dict:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `decision` | str | der Name der Entscheidung, für `confirm` und `reject` |
| `bank_transaction` | str | der Name der Zeile |
| `generation` | int | die Zählung der Auswertung der Zeile, ab 1 |
| `rule` | dict | die Regelversion, auf der er beruht: `name` (str, der Name der Regel), `key` (str), `version` (int), `title` (str, kann leer sein). Für einen Vorschlag, auf den mehrere Regeln zutreffen, sind `name`, `key` und `title` `""` und `version` ist `0`; die Überschrift nennt die Regeln. Wo es die Regel nicht mehr gibt, sind `name`, `key` und `version` das, was die Entscheidung gespeichert hat, und `title` ist `""` |
| `preview_digest` | str or None | 64 kleine Hexadezimalzeichen: der SHA-256 der gespeicherten Vorschau der Entscheidung; wird unverändert an `confirm` zurückgegeben. `None` für einen Vorschlag ohne Vorschau, etwa einen, auf den mehrere Regeln zutreffen, den `confirm` mit `no_preview` ablehnt |
| `shown` | bool | `True` für einen Vorschlag in seiner lesbaren Form; `False` für einen, der sich nicht zeigen lässt (unten). Hinzugekommen in 0.5.1 |
| `headline` | list of str | zwei Sätze: was die Zeile ist und was vorgeschlagen wird |
| `voucher` | dict or None | der Beleg, der gebucht würde (unten), oder `None`, wenn der Vorschlag keinen hat |
| `no_voucher` | str | warum es keinen Beleg gibt, wenn `voucher` `None` ist; sonst `""` |
| `reasons` | list of str | warum die Regel diesen Beleg vorschlägt, je ein Satz |
| `reason_items` | list of dict | dieselben Gründe, jeder ein dict mit `text` (str, der Satz aus `reasons` an derselben Stelle) und `state` (str): `passed` für einen Grund, der für den Vorschlag spricht, `failed` für einen, der dagegen spricht und den ein Verbraucher nie abgehakt zeigt, und `info` für einen Hinweis. Hinzugekommen in 0.5.1; ein Verbraucher, der es nicht kennt, liest `reasons` wie bisher |
| `notes` | list of str | warum eine Person entscheidet, etwa „Die Regel läuft im Modus Vorschlag, daher bestätigt ein Mensch.“; je ein Satz |
| `checks` | dict | die Prüfungen der Entscheidung in drei Gruppen, jede eine Liste: `failed`, `not_evaluated` (konnte nichts beurteilen, weil nichts vorgeschlagen wurde), `passed`; jede Prüfung ist ein Dict mit `name` (str, der einfache Name der Prüfung), `title` (str) und `text` (str, der Satz ihres Ergebnisses) |
| `actions` | dict | was die Person tun darf: `confirm` und `reject`, jedes ein Dict mit `allowed` (bool), `reason` (str oder None, der Grundcode, wenn nicht erlaubt) und `message` (str oder None, sein Satz) |

**Der Beleg** ist ein Dict:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `title` | str | die Art des Belegs, etwa „Bankbuchung“ |
| `rows` | list of dict | seine Felder, jedes mit `label` (str) und `value` (str) |
| `lines` | list of dict | seine Zeilen, jede mit `account`, `debit`, `credit` und `party` (je str; eine leere Zeichenkette, wo die Zeile keins hat) |
| `totals` | dict or None | `debit` und `credit` (je str) oder `None` |
| `remark` | str | seine Bemerkung oder `""` |

`actions.confirm.allowed` ist `False` mit `role_missing` für eine Person, die weder die Rolle Automatisierungsbote Prüfer noch Automatisierungsbote Manager hat, mit `no_preview` für einen Vorschlag ohne Vorschau, mit `no_single_rule` für einen, auf den mehrere Regeln zutreffen, und mit `rule_not_released`, wenn die Regel inzwischen ausgesetzt, stillgelegt oder ersetzt wurde, auch durch eine neuere Startversion, oder es sie nicht mehr gibt. `actions.reject.allowed` ist `False` mit `role_missing` für eine Person ohne eine der beiden Rollen. Prüfungen, die erst im Moment des Bestätigens scheitern, sind erst dann bekannt: `confirm` kann einen erlaubten Vorschlag noch ablehnen.

**Ein Vorschlag, der sich nicht zeigen lässt.** Scheitert die lesbare Form eines Vorschlags, wird diese Zeile mit einem Vorschlag mit denselben Schlüsseln beantwortet, der das sagt, und die anderen Zeilen des Aufrufs behalten ihren: `shown` ist `False`; `headline` enthält den Satz, dass sich der Vorschlag der Entscheidung nicht zeigen lässt und was zu tun ist, und einen leeren zweiten Satz; `no_voucher` enthält denselben Satz; `generation` ist `0`, `rule` ist leer wie bei mehreren Regeln, `preview_digest` ist `None`, `voucher` ist `None`, `reasons`, `reason_items` und `notes` sind leere Listen, und jede Gruppe von `checks` ist eine leere Liste. Beide Aktionen sind nicht erlaubt, mit dem Grund `proposal_not_shown` und diesem Satz, denn eine Person entscheidet nur über das, was gezeigt wurde. Die Ursache steht nie in der Antwort: Sie geht ins Error Log der Site, unter dem Titel „Automatisierungsbote proposal for Bankbote not shown: “ gefolgt vom Namen der Entscheidung, als Klasse des Fehlers und Stelle, an der er auftrat, ohne seine Meldung, die Werte der Zeile tragen kann. Die Entscheidung selbst bleibt unverändert und lässt sich im Desk öffnen. Nur ein Fehler, der die ganze Transaktion des Aufrufs beendet hat, etwa eine Verklemmung, wird geworfen.

**Ablehnungen.** `invalid_input`, wenn das Argument keine Liste nicht leerer Zeichenketten ist; `too_many_rows`, wenn es mehr als 200 Einträge hat.

**Rechte.** Lesen auf jeder Banktransaktion, Lesen auf Entscheidung für den Vorschlag.

## confirm(decision, preview_digest)

Bucht den Beleg eines offenen Vorschlags über das eigene Bestätigen der App (die Schaltfläche Bestätigen im Desk): Die Prüfungen laufen erneut, die Aktion bucht den Beleg und gleicht ihn ab, als handelnder Benutzer des Unternehmens, und die Entscheidung hält fest, wer sie wann bestätigt hat.

**Argumente.** `decision`: der Name aus einem Vorschlag. `preview_digest`: das `preview_digest` dieses Vorschlags, wie er gezeigt wurde.

**Genau das Gezeigte.** Unter der Sperre berechnet der Anbieter die Prüfsumme der gespeicherten Vorschau neu und bucht nur, wenn sie `preview_digest` gleicht. Die gespeicherte Vorschau einer Entscheidung ändert sich nie; eine andere Prüfsumme heißt, dass die Person die Vorschau einer anderen Entscheidung gesehen hat, und der Aufruf wird mit `preview_changed` abgelehnt.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | der Name der Entscheidung |
| `voucher` | dict | der gebuchte Beleg: `doctype` (str, etwa `"Journal Entry"` oder `"Payment Entry"`) und `name` (str) |

**Ablehnungen,** in dieser Reihenfolge geprüft: `invalid_input` (`decision` ist keine nicht leere Zeichenkette oder `preview_digest` keine Zeichenkette), `role_missing`, `decision_not_found`, `not_a_proposal`, `already_reviewed`, `already_executed`, `no_single_rule`, `no_preview`, `superseded`, `subject_handled`, `preview_changed`, `rule_not_released`, `confirmation_failed`. Bei `confirmation_failed` wurde die Buchung bis zum Sicherungspunkt des Anbieters zurückgerollt, und nichts ist gebucht; die Meldung endet mit dem Satz der Ablehnung der App, etwa einer Prüfung, die jetzt scheitert, oder einem handelnden Benutzer, der nicht gültig ist.

**Rechte.** Die Rolle Automatisierungsbote Prüfer oder Automatisierungsbote Manager und Lesen auf der Entscheidung. Die Person braucht kein Recht auf Belegen: Der handelnde Benutzer bucht.

## reject(decision, reason)

Lehnt einen offenen Vorschlag oder Kandidaten über das eigene Ablehnen der App ab. Nichts wird gebucht; die Zeile bleibt für eine Person.

**Argumente.** `decision`: der Name aus einem Vorschlag. `reason`: eine nicht leere Zeichenkette, gespeichert als Begründung der Bearbeitung.

**Ergebnis.** `{"ok": True, "decision": <str>}`.

**Ablehnungen,** in dieser Reihenfolge: `invalid_input`, `role_missing`, `decision_not_found`, `not_a_proposal`, `already_reviewed`, `already_executed`, `reason_missing`.

**Rechte.** Die Rolle Automatisierungsbote Prüfer oder Automatisierungsbote Manager und Lesen auf der Entscheidung.

## record_manual(bank_transaction, result, shown)

Hält im Entscheidungslog fest, dass die Person für eine Zeile einen Beleg von Hand gebucht oder zugeordnet hat: eine Entscheidung von Hand ([Datenmodell](data-model.md#entscheidungen-von-hand)). Das Werkzeug ruft es auf, nachdem es den Beleg gebucht oder abgeglichen hat, in derselben Transaktion.

**Argumente.**

- `bank_transaction`: der Name der Zeile.
- `result`: der Beleg, den die Person angelegt oder zugeordnet hat, als `{"doctype": <str>, "name": <str>}` (ein Paar `(doctype, name)` wird auch genommen). Er muss gebucht sein, von der Person lesbar und mit der Zeile abgeglichen: Eine Zeile ihrer Tabelle Bank Transaction Payments nennt ihn.
- `shown`: was die Person gesehen hat, ein Dict mit genau diesen Schlüsseln:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `candidates` | list of dict | die Kandidaten, die der Person gezeigt wurden, höchstens 50, in der gezeigten Reihenfolge |
| `chosen` | int, list of int or None | der Index in `candidates` des Kandidaten, den die Person gewählt hat, ab 0; eine Liste der verschiedenen Indizes, wenn sie mehrere gewählt hat, etwa die Rechnungen, die eine Zahlung bezahlt, in der gewählten Reihenfolge, mindestens einer; `None`, wenn sie keinen davon gewählt hat, etwa bei einer Buchung auf ein Konto. Jeder gewählte Kandidat wird festgehalten und in der Lesefassung der Entscheidung als gewählt gekennzeichnet |
| `preview_digest` | str | die Prüfsumme der Vorschau, die die Person vor dem Buchen gesehen hat, 1 bis 128 Zeichen; wie das Werkzeug sie berechnet, legt es selbst fest |

Jeder Kandidat ist ein Dict mit genau diesen Schlüsseln:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `rank` | int | sein Rang, ab 1; gleichrangige Kandidaten haben denselben |
| `kind` | str | was er ist, als einfacher Name: kleine Wörter, verbunden mit `_`, in Gruppen, verbunden mit `.`, etwa `invoice`, `voucher` oder `bank.fee` |
| `reference` | dict or None | das Dokument, das er nennt, `{"doctype": <str>, "name": <str>}`, oder `None` |
| `reasons` | list of str | seine Gründe, wie die Person sie gelesen hat, höchstens 20, jeder 1 bis 500 Zeichen |

Ein hier nicht genannter Schlüssel wird abgelehnt.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | der Name der Entscheidung von Hand, die den Beleg festhält |
| `created` | bool | `True`, wenn sie jetzt festgehalten wurde; `False`, wenn eine stehende Entscheidung von Hand diesen Beleg zur Zeile schon festhält, die dann zurückgegeben und gelassen wird, wie sie ist |

**Was es tut.** Es hält eine Entscheidung von Hand als nächste Generation der Zeile fest, mit den Fakten der Zeile, wie das Paket Buchhaltung sie liest, dem Beleg, dem, was die Person gezeigt bekam, der Person und der Zeit. Ein offener Vorschlag der Zeile wird im selben Schritt von ihr ersetzt: Er ist nicht mehr offen, `proposals` gibt für die Zeile `None`, `confirm` lehnt ihn mit `superseded` ab, und sein Formular sagt, dass eine Person es von Hand erledigt hat. Ein zweiter Aufruf mit demselben Beleg hält nichts fest und gibt dieselbe Entscheidung zurück; ein Aufruf mit einem anderen Beleg, etwa dem zweiten Beleg einer in zwei Schritten abgeglichenen Zeile, hält eine neue Entscheidung fest.

**Im Zweifel nichts.** `record_manual` gibt nichts zurück, was es nicht festhalten kann: Es löst eine Ausnahme aus. Eine Ablehnung löst `frappe.ValidationError` aus (die Unterklasse `automatisierungsbote.integrations.bankbote.Refused`), deren Attribut `reason` der Grundcode und deren Meldung sein Satz ist; das Werkzeug liest `getattr(error, "reason", None)` und muss die Klasse nicht importieren. Jede andere Ausnahme, etwa eine der Datenbank, kann ebenso kommen. Was auch immer ausgelöst wird: Nichts wurde festgehalten, und das Werkzeug rollt seine eigene Buchung zurück, etwa bis zu dem Sicherungspunkt, den es vor dem Buchen gesetzt hat, damit kein Beleg ohne den Eintrag im Log stehen bleibt.

**Ablehnungen,** in dieser Reihenfolge: `invalid_input` (`bank_transaction` ist keine nicht leere Zeichenkette), `row_not_found`, `row_not_writable`, `result_invalid`, `voucher_not_found`, `voucher_not_on_row`, `shown_invalid` (die Meldung nennt den Teil, der falsch ist: `shown`, `candidates`, `chosen` oder `preview_digest`), `recorded_meanwhile` (im selben Moment wurde eine andere Entscheidung zur Zeile festgehalten; erneut versuchen).

**Rechte.** Lesen und Schreiben auf der Banktransaktion und Lesen auf dem Beleg. Keine Rolle von Automatisierungsbote: Wer die Zeile von Hand abgleichen darf, bekommt es festgehalten.

## record_undo(bank_transaction, result, reason)

Hält im Entscheidungslog fest, dass die Person einen Beleg, den eine Entscheidung von Hand für eine Zeile festhält, dort rückgängig gemacht hat, wo er gebucht wurde: Der Beleg wurde storniert, oder er wurde von der Zeile gelöst. Das Werkzeug ruft es auf, nachdem es den Beleg storniert oder seinen Abgleich aufgehoben hat, in derselben Transaktion. Danach ist die Zeile wieder offen für die Engine ([Datenmodell](data-model.md#entscheidungen-von-hand)).

**Argumente.**

- `bank_transaction`: der Name der Zeile.
- `result`: der Beleg, der rückgängig gemacht wurde, als `{"doctype": <str>, "name": <str>}` (ein Paar `(doctype, name)` wird auch genommen): der Beleg, den ein Aufruf von `record_manual` für die Zeile genannt hat.
- `reason`: eine nicht leere Zeichenkette, warum der Beleg rückgängig gemacht wurde; gespeichert als Begründung des Rückgängigmachens, ohne die Leerzeichen um sie herum.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | der Name der Entscheidung von Hand, die den Beleg festhält |
| `recorded` | bool | `True`, wenn das Rückgängigmachen jetzt festgehalten wurde; `False`, wenn die Entscheidung von Hand dieses Belegs schon als rückgängig gemacht festgehalten ist, die dann zurückgegeben und gelassen wird, wie sie ist, mit Person, Zeit und Begründung des ersten Aufrufs |

**Was es prüft.** Unter der Sperre der Zeile prüft es, was ihm gesagt wird: Die Person darf die Zeile lesen und schreiben; der Beleg ist storniert, existiert nicht mehr oder ist nicht mehr mit der Zeile abgeglichen (keine Zeile seiner Tabelle Bank Transaction Payments nennt ihn); die Person darf den Beleg lesen, wo es ihn noch gibt; und eine Entscheidung von Hand zur Zeile hält genau diesen Beleg fest. Halten zwei Entscheidungen von Hand den Beleg fest, etwa eine nach einem Rückgängigmachen erneut festgehaltene, wird die stehende rückgängig gemacht.

**Was es tut.** Es kennzeichnet die Entscheidung von Hand als rückgängig gemacht, mit der Person, der Zeit und der Begründung, in den Feldern Rückgängig gemacht von, Rückgängig gemacht am und Begründung der Rücknahme, wie das eigene Rückgängig der App eine Entscheidung einer Regel kennzeichnet. Sonst ändert sich an der Entscheidung nichts: Ihre kanonische Form und ihre Prüfsumme bleiben, wie sie getroffen wurden, und Überprüfen findet sie weiter gültig. Die Entscheidung bleibt ausgeführt und behält ihren Beleg, damit das Protokoll zeigt, was gebucht und dass es zurückgenommen wurde. Von da an zählt sie für die Zeile nicht mehr als ausgeführt:

- Die Zeile ist wieder offen für die Engine. Der Durchlauf plant ihre nächste Auswertung innerhalb seines Takts von 15 Minuten ein, in der Generation nach der höchsten der Zeile ([Engine](engine.md#der-durchlauf)), und Erneut auswerten ist wieder erlaubt; diese Auswertung folgt den Regeln jeder Auswertung, im Modus Automatisch kann sie buchen. Ein Vorschlag, den sie festhält, ist offen: `proposals` gibt ihn, `confirm` bucht ihn, und der Durchlauf sieht ihn wieder an wie jede offene Entscheidung.
- Ein Vorschlag der Zeile, den die Entscheidung von Hand ersetzt hat, bleibt ersetzt: Er wird nie bestätigt, und `proposals` gibt für die Zeile `None` bis zur nächsten Auswertung.
- Eine Zeile, auf der je eine Entscheidung einer Regel ausgeführt wurde, auch eine inzwischen rückgängig gemachte, nimmt der Durchlauf nicht von sich aus auf, wie bei jeder Zeile: Eine Person fordert es mit Erneut auswerten an.
- Die Entscheidung zeigt Von Hand erledigt, rückgängig gemacht, mit der Kopfzeile „Von Hand erledigt und rückgängig gemacht“ und unter Was geschah, wer sie wann und warum rückgängig gemacht hat. Sie ist weder eine automatische Buchung noch ein offener Vorschlag: Die Auswertungen lassen Entscheidungen von Hand aus, und die Prüfliste enthält nie eine.

`record_manual` mit demselben Beleg hält danach eine neue Entscheidung von Hand fest, da der Beleg wieder mit der Zeile abgeglichen wurde.

**Im Zweifel nichts.** Wie `record_manual` löst `record_undo` für alles, was es nicht festhalten kann, `Refused` aus, und das Werkzeug rollt sein eigenes Rückgängigmachen zurück, damit kein Beleg ohne den Eintrag im Log zurückgenommen wird.

**Ablehnungen,** in dieser Reihenfolge: `invalid_input` (`bank_transaction` ist keine nicht leere Zeichenkette), `row_not_found`, `row_not_writable`, `result_invalid`, `reason_missing`, `voucher_not_found` (den Dokumenttyp gibt es nicht, oder die Person darf den Beleg nicht lesen), `voucher_still_on_row`, `not_recorded_by_hand`.

**Rechte.** Lesen und Schreiben auf der Banktransaktion und Lesen auf dem Beleg, wo es ihn gibt. Keine Rolle von Automatisierungsbote, wie bei `record_manual`.

## rule_draft(decision)

Speichert den Entwurf einer Regel aus einer Entscheidung, über das eigene Entwerfen der App (Regel daraus anlegen): eine Regel des Unternehmens der Entscheidung im Modus Schatten, auf dem Auslöser der Zeile, mit Bedingungen auf den Fakten, die die Zeile erkennen lassen (ihre Richtung und der Parteityp der Gegenseite, und das erste bekannte von Partei, IBAN, Gläubiger-ID, Mandatsreferenz und Name der Gegenseite), der Aktion, die der Beleg nahelegt, und einem Schlüssel. Ihre Parameter bleiben leer bis auf die, die der Beleg nahelegt, etwa das Konto einer Buchung auf ein festes Konto, und ihr Titel ist „Aus Entscheidung … angelegt“ mit dem Namen der Entscheidung. Nichts wird freigegeben.

**Argument.** `decision`: der Name einer Entscheidung, bei der keine Regel zutraf oder deren Zeile eine Person gebucht hat, etwa der Entscheidung, die `record_manual` zurückgibt.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `rule` | str | der Name der neuen Regel, um ihr Formular zu öffnen |
| `notes` | list of str | Sätze für die Person, etwa ein Fakt, der keine Bedingung ist, aber helfen kann |

**Ablehnungen,** in dieser Reihenfolge: `invalid_input`, `role_missing`, `decision_not_found`, `rule_not_permitted`, `rule_draft_refused`, `no_trigger`, `no_action` (der Beleg legt keine Aktion des Pakets nahe; die Person legt die Regel aus dem Formular der Entscheidung an und wählt die Aktion dort), `draft_invalid` (die Regel konnte nicht gespeichert werden; die Meldung endet mit dem Grund).

**Rechte.** Die Rolle Automatisierungsbote Prüfer oder Automatisierungsbote Manager, Lesen auf der Entscheidung und Anlegen von Regeln des Unternehmens. Nur ein Manager gibt den Entwurf frei.

## Grundcodes

| Code | Methoden | Was falsch ist |
|---|---|---|
| `invalid_input` | alle außer `describe` | ein Argument hat nicht die hier beschriebene Form |
| `too_many_rows` | `proposals` | mehr als 200 Namen |
| `role_missing` | `confirm`, `reject`, `rule_draft`; `actions` eines Vorschlags | die Person hat weder die Rolle Automatisierungsbote Prüfer noch Automatisierungsbote Manager |
| `decision_not_found` | `confirm`, `reject`, `rule_draft` | die Entscheidung gibt es nicht, oder die Person darf sie nicht lesen |
| `not_a_proposal` | `confirm`, `reject` | die Entscheidung ist kein offener Vorschlag (bei `reject`: kein Vorschlag und kein Kandidat) |
| `already_reviewed` | `confirm`, `reject` | eine Person hat sie schon bestätigt, geändert oder abgelehnt |
| `already_executed` | `confirm`, `reject` | sie ist schon ausgeführt |
| `no_preview` | `confirm`; `actions` eines Vorschlags | sie hat keinen Beleg zum Buchen |
| `no_single_rule` | `confirm`; `actions` eines Vorschlags | sie beruht auf mehr als einer Regel |
| `superseded` | `confirm` | eine spätere Entscheidung zur Zeile ersetzt sie, etwa eine von Hand |
| `subject_handled` | `confirm` | eine andere Entscheidung zur Zeile wurde ausgeführt und ist nicht rückgängig gemacht |
| `preview_changed` | `confirm` | `preview_digest` ist nicht die Prüfsumme der gespeicherten Vorschau |
| `rule_not_released` | `confirm`; `actions` eines Vorschlags | die Regel ist nicht mehr mit dem Hash freigegeben, den die Entscheidung nennt |
| `confirmation_failed` | `confirm` | das Bestätigen der App hat abgelehnt oder ist gescheitert; nichts wurde gebucht |
| `reason_missing` | `reject`, `record_undo` | die Begründung ist leer |
| `row_not_found` | `record_manual`, `record_undo` | die Banktransaktion gibt es nicht, oder die Person darf sie nicht lesen |
| `row_not_writable` | `record_manual`, `record_undo` | die Person darf die Banktransaktion nicht schreiben |
| `result_invalid` | `record_manual`, `record_undo` | `result` nennt keinen Dokumenttyp und Namen |
| `voucher_not_found` | `record_manual`, `record_undo` | den Beleg gibt es nicht, er ist nicht gebucht, oder die Person darf ihn nicht lesen; bei `record_undo`: seinen Dokumenttyp gibt es nicht, oder die Person darf ihn nicht lesen |
| `voucher_not_on_row` | `record_manual` | der Beleg ist nicht mit der Zeile abgeglichen |
| `shown_invalid` | `record_manual` | `shown` hat nicht die hier beschriebene Form |
| `recorded_meanwhile` | `record_manual` | im selben Moment wurde eine andere Entscheidung zur Zeile festgehalten |
| `voucher_still_on_row` | `record_undo` | der Beleg ist gebucht und noch mit der Zeile abgeglichen |
| `not_recorded_by_hand` | `record_undo` | keine Entscheidung von Hand zur Zeile hält den Beleg fest |
| `rule_draft_refused` | `rule_draft` | eine Regel traf auf die Entscheidung zu, und keine Person hat ihre Zeile gebucht |
| `no_trigger` | `rule_draft` | kein Auslöser eines Pakets liest Dokumente vom Typ der Entscheidung |
| `no_action` | `rule_draft` | der Beleg legt keine Aktion nahe |
| `rule_not_permitted` | `rule_draft` | die Person darf keine Regeln des Unternehmens anlegen |
| `draft_invalid` | `rule_draft` | der Entwurf konnte nicht gespeichert werden |
| `proposal_not_shown` | `actions` eines Vorschlags | der Vorschlag lässt sich nicht zeigen, daher wird er hier weder bestätigt noch abgelehnt |

Die Sätze sind die englischen Quelltexte in `automatisierungsbote/messages.py` (`PROVIDER_REFUSALS`) mit ihren deutschen Zeilen in `translations/de.csv`.

## Was Bestätigen braucht

Bestätigen und Ablehnen brauchen die Rolle Automatisierungsbote Prüfer oder Automatisierungsbote Manager, wie im Desk. Der Prüfer ist für eine Buchhalterin oder einen Buchhalter gedacht, die Vorschläge abarbeiten: Die Rolle bestätigt, ändert, lehnt ab und macht Entscheidungen rückgängig, lässt Zeilen erneut auswerten und speichert Entwürfe von Regeln, schreibt aber keine Regel, gibt keine frei, legt keine still und ändert keinen Modus und keine Einstellungen ([Betrieb](operation.md#rollen), [Datenmodell](data-model.md#wer-was-tun-darf)). Der Manager kann all das ebenso. Ohne eine der beiden Rollen zeigt das Werkzeug den Vorschlag mit gesperrten Tasten und dem Satz von `role_missing`, der beide Rollen nennt. Buchen von Hand, `record_manual` und `record_undo` brauchen keine Rolle von Automatisierungsbote.

## Versionen

- Der Anbieter spricht genau eine Schnittstellenversion und sagt in `describe`, welche. Das Werkzeug führt die Menge der Versionen, die es unterstützt, und nutzt den Anbieter nur bei einer davon.
- **Innerhalb von Schnittstelle 1** kann ein Ergebnis Schlüssel hinzubekommen, und eine Ablehnung kann einen Grundcode tragen, den diese Seite noch nicht nennt; das Werkzeug übergeht Schlüssel, die es nicht kennt, und zeigt die `message` eines Codes, den es nicht kennt. Eine Methode kann auch ein Argument in einer Form annehmen, die sie vorher abgelehnt hat. Eine Methode kann hinzukommen: Sie ist optional, `describe` zählt sie in `functions` auf, und eine nutzende Seite kommt ohne sie aus, wie bei einem Anbieter, der sie noch nicht hat. Sonst ändert sich innerhalb von Schnittstelle 1 nichts.
- **Schnittstelle 2** braucht alles andere: einen Schlüssel entfernen oder umbenennen, seinen Typ oder seine Bedeutung ändern, einen Wert, den er nicht mehr hat, ein neues Pflichtargument, eine entfernte oder umbenannte Methode, ablehnen, was angenommen wurde, oder eine andere Transaktionssemantik. Das Werkzeug sendet nur die Schlüssel, die diese Seite nennt, damit ein Anbieter von Schnittstelle 1 sie nie ablehnt.

## Ein Testanbieter

Ein Test des Werkzeugs kann unter dem Hook einen eigenen Anbieter eintragen, etwa diesen, der jede Methode in den Formen oben beantwortet:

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

Ein Vorschlag in `rows` eines solchen Testanbieters hat die Schlüssel der Tabelle unter [proposals](#proposalsbank_transactions); ein Testanbieter von `record_manual` oder `record_undo`, der ablehnt, löst eine Ausnahme mit dem Attribut `reason` aus.
