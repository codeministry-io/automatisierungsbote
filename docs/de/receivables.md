<!-- translated from docs/en/receivables.md sha256 93929ebfe1897e84c7bb86fef822a44545cb760c455416470ba168ef9266c08e -->
# Paket Forderungen

[English](../en/receivables.md)

Das Paket Forderungen (`automatisierungsbote/packs/receivables/`) entscheidet, welche Mahnstufen überfälliger Ausgangsrechnungen (Sales Invoice) erstellt und verschickt werden und welche Fakten dafür gelten müssen. Es hat kein eigenes Mahnwesen. Die Schwester-App **Forderungsbote** gehört die Forderung: Sie findet die Forderungen, die für eine Stufe fällig sind, führt die Stufen an der Mahnart (Dunning Type) von ERPNext (Wartetage, Zahlungsfrist, Pauschale, Zinsen, Aktionen), berechnet die Kosten und erstellt die Mahnung (Dunning). Die Schwester-App **Versandbote** verschickt die Mahnung nach einer Versandregel und hält jeden Versand fest. Das Paket ruft beide über ihre Schnittstellen auf und behält die Entscheidung: die Regeln, die Prüfungen, die Prüfliste und das Entscheidungsprotokoll. Die App bucht selbst nichts: keine Gebühr, keine Zinsen, keinen Beleg.

Alles, was der Kern bietet, gilt: Regelversionen, die Modi Schatten, Vorschlag und Automatisch, die Prüfliste mit Bestätigen und Rückgängig machen, das Entscheidungsprotokoll, die Auswertungen und das Regelblatt.

## Was es tut

- `due_reminders` von Forderungsbote nennt die an einem Tag fälligen Fälle: eine Rechnung mit den Zeilen ihres Zahlungsplans, die für dieselbe Stufe fällig sind und dieselbe letzte Mahnung haben, oder eine Eröffnungsrechnung ohne Zahlungsplan als Ganzes. Über jeden Fall wird an einem Dokument entschieden: an der frühesten seiner Zeilen, solange keine Stufe erreicht ist, an seiner letzten Mahnung, sobald eine erreicht ist, und an der Eröffnungsrechnung selbst.
- Das Paket entscheidet, ob die Mahnung der Stufe jetzt erstellt wird, in welchem Modus ihre Regel läuft und ob die Fakten der Entscheidung gelten (Bankdaten, nicht zugeordnete Gutschriften, der Kunde, der Empfänger, die Tage der Überfälligkeit, der Mindestbetrag). Ob eine Stufe fällig ist, was sie fordert, ihre Frist und ob ihr Schreiben automatisch oder nach Bestätigung hinausgeht, sind die Stufen von Forderungsbote.
- Eine Entscheidung auszuführen lässt Forderungsbote die Mahnung erstellen und buchen (`make_dunning`), mit dem offenen Betrag und der erreichten Stufe, die die Entscheidung gesehen hat, und übergibt die Mahnung dann Versandbote (`versandbote.api.send`) nach der Versandregel, die jede Aktion der Stufe nennt. Ein Vermerk an der Entscheidung nennt jeden Versand mit seiner Regel und seinem Status; das Formular der Mahnung zeigt ihre Versände, wie Versandbote sie an jedem Dokument zeigt, das es verschickt.
- Sobald die Zeilen bezahlt sind, folgt keine weitere Stufe: Forderungsbote findet für sie keinen fälligen Fall.

## Voraussetzungen

- **Forderungsbote** (`encircle360-oss/forderungsbote`) auf derselben Site, mit seiner Schnittstelle des Mahnens nach Stufen (`forderungsbote.api.due_reminders`, `preview_dunning`, `make_dunning`, `dunning_actions`). Die Stufen sind Mahnarten mit einer Stufennummer; Deutsche Mahnstufen laden in der Liste der Mahnarten lädt das vereinbarte deutsche Schema: eine Zahlungserinnerung fünf Tage nach Fälligkeit, automatisch, ohne Kosten, vierzehn Tage Frist; eine 1. Mahnung nach dieser Frist mit der Pauschale von 40 Euro und Zinsen für Unternehmer, eine Variante für Verbraucher ohne Pauschale; eine 2. Mahnung ebenso, die Pauschale insgesamt einmal gefordert; die Mahnungen nach Bestätigung.
- **Versandbote** (`encircle360-oss/versandbote`) auf derselben Site, mit `versandbote.api.send`, und eine Versandregel für Mahnungen mit dem Ereignis Von Hand für jede Aktion einer Stufe: Sie sagt, an wen, von welchem Konto, mit welcher E-Mail-Vorlage und welchem Anhang die Mahnung verschickt wird.
- **Die Versandregel einer Aktion.** Das Paket verschickt eine Mahnung nur nach einer Versandregel, nie über einen bloßen Kanal, weil Versandbote über einen Kanal nur mit einem Betreff und einem Text verschickt, die der Aufrufer schreibt und die das Paket nicht hat. Die Regel einer Aktion ist das Feld `dispatch_rule` von `Dunning Type Action` von Forderungsbote, wie `dunning_actions` und `dunning_level` es liefern. Forderungsbote bekommt dieses Feld gerade; der Commit, den die CI festlegt, hat es noch nicht, und dort liest das Paket das Feld über seinen Namen, wo die Site es hat (der CI-Job legt ein Ersatzfeld an). Ohne Regel ist keine Entscheidung des Pakets sicher (`no_dispatch_rule`). Wo Versandbote eine Prüfung einer Regel ohne Versand anbietet (`versandbote.api.check_rule(rule, doctype, name=None)`, der Ablehnungscode, den `send` geben würde), fragt das Paket sie beim Entscheiden; sonst prüft Versandbote die Regel erst beim Versand.

Das Paket sucht beide Apps zur Laufzeit: Eine App gilt als vorhanden, wenn sie installiert ist und ihr `api.describe()` die Schnittstellennummer nennt, die das Paket spricht (1), und jede Funktion, die das Paket aufruft; ein Commit einer App ohne `describe()` gilt als vorhanden, wenn er die Funktionen, die das Paket aufruft, mit den Argumenten anbietet, die das Paket übergibt. Keine von beiden wird importiert, wenn die App importiert wird.

## Einschalten

Das Paket tut für ein Unternehmen nichts, bis **An überfällige Rechnungen erinnern** in den Automatisierungs-Einstellungen des Unternehmens eingeschaltet ist (Abschnitt Forderungen). Solange es aus ist, ist keine Rechnung und keine Mahnung des Unternehmens ein Fall, und der Durchlauf findet keine; ein noch offener Vorschlag wird abgelehnt, wenn eine Person ihn bestätigt, und nichts wird erstellt oder verschickt.

**An Rechnungen erinnern, fällig ab** beschränkt das Paket auf Fälle, die an oder nach diesem Tag fällig sind. Jedes Mal, wenn das Paket eingeschaltet wird, wird der Tag auf diesen Tag gesetzt, auch wenn es aus- und wieder eingeschaltet wird, damit das Einschalten nicht jede unbezahlte Rechnung gleich welchen Alters mahnt und auch nicht alles, was fällig wurde, während es aus war; eine Person kann im selben Speichern oder später einen anderen Tag eintragen. Ohne Tag ist nichts ein Fall, auch bei eingeschaltetem Paket, wie es nach einem Schreiben vorkommen kann, das die Prüfung der Einstellungen umgeht.

1. Installieren Sie Forderungsbote und Versandbote und laden oder erstellen Sie die Stufen des Unternehmens in Forderungsbote.
2. Erstellen Sie in Versandbote eine Versandregel für Mahnungen mit dem Ereignis Von Hand, mit ihrer E-Mail-Vorlage und ihrem Anhang, und nennen Sie sie in der Versandregel jeder Aktion der Stufen.
3. Geben Sie dem handelnden Benutzer die Rechte, die das Paket braucht (unten).
4. Schalten Sie An überfällige Rechnungen erinnern ein und prüfen Sie An Rechnungen erinnern, fällig ab.
5. Drücken Sie **Mahnregeln laden** in den Automatisierungs-Einstellungen. Die vier Startregeln werden als Entwürfe im Modus Schatten geladen; nichts ist freigegeben.
6. Geben Sie die Regeln frei, beobachten Sie sie im Schatten und setzen Sie sie auf Vorschlag oder Automatisch wie jede Regel ([Betrieb](operation.md)).

### Was der handelnde Benutzer braucht

Neben der Rolle Automatisierungsbote braucht der handelnde Benutzer des Unternehmens über seine Rollen: auf Mahnungen Lesen, Schreiben, Erstellen, Buchen, Stornieren (für Rückgängig machen), E-Mail und Drucken, was Forderungsbote und Versandbote zum Erstellen und Verschicken einer Mahnung verlangen; auf Ausgangsrechnungen Lesen; auf Kunden Lesen; und auf Konten Lesen, was die Einstellungen von jedem handelnden Benutzer verlangen. Accounts User hat all das. Forderungsbote und Versandbote können mehr verlangen, wie ihre Schnittstellen sagen; die Site-Tests laufen mit Accounts User.

## Fälle, die mit der Zeit fällig werden

Eine Forderung wird nicht dadurch fällig, dass sie gespeichert wird; ein Ereignis des Dokuments würde sie nie im richtigen Moment auswerten. Die Auslöser des Pakets nennen deshalb als Abfrage die Dokumente, an denen über einen Fall entschieden wird, den Forderungsbote an einem Tag fällig findet (`Trigger.due`, [Engine](engine.md#dokumente-die-fällig-werden)):

- **`receivables.instalment_overdue`** (Payment Schedule): die früheste Zeile eines Falls, der noch keine Stufe erreicht hat.
- **`receivables.invoice_overdue`** (Sales Invoice): eine Eröffnungsrechnung ohne Zahlungsplan, die als Ganzes fällig ist.
- **`receivables.reminder_unresolved`** (Dunning): die letzte Mahnung von Zeilen, die für ihre nächste Stufe fällig sind.

Alle drei halten sich an An Rechnungen erinnern, fällig ab. Der Durchlauf wertet ein solches Dokument zum ersten Mal aus, wenn es noch keine Entscheidung hat, und jeder Durchlauf wirft einen zweiten Blick auf seine Entscheidung, solange sie offen ist. Ein Vorschlag wartet in der Prüfliste, solange sein Fall offen ist: für eine Zeile, solange ihre Rechnung und die Zeile selbst nach der Berechnung von ERPNext noch einen offenen Betrag haben. Die Antwort von Forderungsbote wird einmal je Anfrage oder Job gelesen und vergessen, wenn eine Mahnung erstellt wird.

## Fakten

| Fakt | Bedeutung |
|---|---|
| `receivables.invoice`, `receivables.case_rows` | die Rechnung und die Zeilen ihres Zahlungsplans, um die es im Fall geht |
| `receivables.customer`, `receivables.customer_name`, `receivables.customer_disabled` | der Kunde, sein Name und ob er deaktiviert ist |
| `receivables.recipient` | die Kontakt-E-Mail-Adresse der Rechnung |
| `receivables.bank_data_date`, `receivables.bank_data_age` | das Datum der neuesten Bankbuchung des Bankkontos des Unternehmens, dessen neueste Buchung die älteste ist, und ihr Alter in Tagen |
| `receivables.possible_payments`, `receivables.possible_payment_names` | die Gutschriften, die niemand zugeordnet hat und die die Zahlung dieser Rechnung sein könnten (siehe die Prüfungen) |
| `receivables.forderungsbote_installed`, `receivables.versandbote_installed` | ob die Schwester-Apps antworten |
| `receivables.due_date`, `receivables.days_overdue` | die früheste Fälligkeit des Falls, von Forderungsbote, und die Tage seitdem |
| `receivables.outstanding`, `receivables.currency` | was Forderungsbote im Fall als offen zählt, in der Währung des Forderungskontos |
| `receivables.reminder_level`, `receivables.next_level`, `receivables.dunning_type` | die erreichte Stufe, die Nummer der fälligen Stufe und ihre Mahnart |
| `receivables.customer_kind` | Unternehmer oder Verbraucher, wie Forderungsbote den Kunden liest |
| `receivables.collected_by_direct_debit` | ob Forderungsbote sagt, dass eine Zeile des Falls per SEPA-Lastschrift eingezogen wird |
| `receivables.due_since`, `receivables.last_reminder`, `receivables.days_since_reminder` | der Tag, an dem die Stufe fällig wurde, die letzte Mahnung des Falls und die Tage seitdem |
| `receivables.flat_sum`, `receivables.interest`, `receivables.total`, `receivables.payment_deadline`, `receivables.interest_periods`, `receivables.charges_note`, `receivables.interest_problem` | was `preview_dunning` von Forderungsbote für die Mahnung berechnet |
| `receivables.refusal` | der Code, mit dem Forderungsbote die Mahnung nicht erstellen würde |
| `receivables.level_actions`, `receivables.dispatch_refusals` | die Aktionen der Stufe mit der Versandregel, die jede nennt, und warum Versandbote nach einer Regel nicht verschicken würde, wo es eine Prüfung anbietet |

Ohne Forderungsbote sind nur die Fakten der Rechnung, des Kunden und der Bank bekannt; ein Dokument, an dem über keinen jetzt fälligen Fall entschieden wird, hat keine Fakten der Forderung.

## Die Stufen

Die Startregeln sagen nur, was eine Entscheidung ist:

| Regel | Fall | Bedingungen |
|---|---|---|
| Forderungen: Zahlungserinnerung | die früheste Zeile eines Falls | fällige Stufe 1, mehr als 4,99 offen |
| Forderungen: Zahlungserinnerung zu einer Rechnung ohne Zahlungsplan | eine Eröffnungsrechnung als Ganzes | dieselben |
| Forderungen: 1. Mahnung | die letzte Mahnung eines Falls | fällige Stufe 2, mehr als 4,99 offen |
| Forderungen: 2. Mahnung | die letzte Mahnung eines Falls | fällige Stufe 3, mehr als 4,99 offen |

Die Stufennummer und der Mindestbetrag sind die Werte der Bedingungen, die das Formular einer Regel wie jede Bedingung bearbeitet. Die Variante für Unternehmer und die für Verbraucher einer Stufe haben dieselbe Nummer, daher entscheidet eine Regel über beide. Die beiden Regeln der ersten Stufe erstellen und verschicken von selbst nur für einen Fall, der höchstens 60 Tage überfällig ist (Automatisch höchstens so viele Tage überfällig); ein älterer Fall ist ein Vorschlag.

Die Parameter der Aktion, bearbeitet mit Parameter bearbeiten:

| Parameter | Bedeutung |
|---|---|
| Bankdaten höchstens so viele Tage alt | siehe die Prüfungen; 3, wenn leer |
| Kunden, die nie automatisch gemahnt werden | siehe die Prüfungen |
| Gutschriften bis zu diesem Betrag werden nicht beachtet | siehe die Prüfungen; 4,99, wenn leer, wie der Mindestbetrag der Startregeln |
| Automatisch höchstens so viele Tage überfällig | siehe die Prüfungen; leer: keine Grenze |

## Was erstellt und verschickt wird

Wenn eine Entscheidung ausgeführt wird, von der Engine oder von einer Person, die bestätigt, dann:

1. lehnt das Paket ab, wenn es für das Unternehmen ausgeschaltet ist oder Forderungsbote oder Versandbote fehlt;
2. lässt es Forderungsbote die Mahnung der Zeilen des Falls auf der Stufe der Entscheidung erstellen und buchen, mit dem heutigen Datum, dem offenen Betrag und der erreichten Stufe der Entscheidung (`make_dunning` mit `expected_outstanding` und `expected_level_reached`). Forderungsbote lehnt einen Fall, der sich seitdem geändert hat, mit seinem Code ab (`outstanding_changed`, `level_changed`, `level_not_due`, `rows_differ`, `rate_unknown`, `draft_exists`, `booked_after_date` und die anderen, die seine Schnittstelle nennt). Die Ablehnung wird zum Grund der Entscheidung: Die Entscheidung der Engine wird erneut als Vorschlag mit `execution_failed` und dem Code festgehalten, die Bestätigung einer Person schlägt damit fehl, nichts wird erstellt, und nichts wird von selbst erneut versucht; Neu bewerten entscheidet den Fall neu;
3. übergibt es die Mahnung Versandbote nach der Versandregel jeder Aktion ihrer Stufe (`dunning_actions` und die Versandregel jeder Aktion). Eine Stufe ohne Aktion oder eine Aktion ohne Versandregel wird abgelehnt, und die Mahnung bleibt nicht bestehen. Ein Fehler des Kanals ist Sache von Versandbote: Es hält den Versand als Fehlgeschlagen mit seinem Grund fest und bietet Erneut senden an;
4. vermerkt es jeden Versand mit seiner Regel und seinem Status an der Entscheidung.

Eine zweite Ausführung für denselben Fall am selben Tag findet die Mahnung, die die erste erstellt hat, und Versandbote findet den Versand nach derselben Regel; nichts wird zweimal erstellt oder verschickt.

Im Modus Vorschlag zeigt die Prüfliste, was Forderungsbote am Tag der Bewertung für die Mahnung berechnet: den Kunden und seine Art, die erreichte Stufe, den offenen Betrag, die Pauschale, jeden Zinszeitraum mit Tagen, Zinssatz und Betrag, die Zinsen, den Gesamtbetrag, die Zahlungsfrist, die Hinweise auf nicht übernommene Kosten und warum Zinsen nicht berechnet werden können, den Empfänger und jede Aktion der Stufe mit ihrer Ausführung und ihrer Versandregel. Kosten und Frist hängen vom Tag ab, daher wird ein wartender Vorschlag an einem späteren Tag erneut bewertet, und der neuere ersetzt ihn. Die Texte der Schreiben sind die Mahntexte (Dunning Letter Text) der Stufe in ERPNext, die E-Mail-Texte die der Versandregel in Versandbote.

## Die Prüfungen

| Prüfung | Begründungscodes | Art |
|---|---|---|
| `receivables.dunning_possible`: Forderungsbote ist installiert, würde die Mahnung des Falls erstellen (`preview_dunning`) und kann ihre Zinsen berechnen | `dunning_possible`, `forderungsbote_missing`, `dunning_refused` (mit dem Code von Forderungsbote), `interest_unknown` | lehnt auch eine Person ab |
| `receivables.dispatch_ready`: Versandbote ist installiert, die Stufe hat Aktionen, jede nennt eine Versandregel, und die Prüfung jeder Regel durch Versandbote besteht, wo es eine anbietet | `dispatch_ready`, `versandbote_missing`, `no_action`, `no_dispatch_rule`, `dispatch_refused` | lehnt auch eine Person ab |
| `receivables.recipient_known`: die Rechnung nennt eine Kontakt-E-Mail-Adresse | `recipient_known`, `recipient_missing` | lehnt auch eine Person ab |
| `receivables.sent_automatically`: jede Aktion der Stufe läuft automatisch; eine mit „Nach Bestätigung“ oder eine, die nichts sagt, wartet auf eine Person | `actions_automatic`, `action_by_confirmation` | sperrt die Automatik |
| `receivables.bank_data_fresh`: jedes Bankkonto des Unternehmens mit Bankbuchungen hat eine, die nicht älter ist als Bankdaten höchstens so viele Tage alt; es zählt die neueste Buchung des veraltetsten Kontos, sodass ein frisches Nebenkonto nie ein veraltetes Hauptkonto verdeckt, und ein Konto ohne Buchung bleibt außen vor | `bank_data_fresh`, `bank_data_stale` | sperrt die Automatik |
| `receivables.no_unassigned_payment`: keine nicht abgeglichene eingehende Bankbuchung des Unternehmens, deren Partei der Kunde ist, deren Betrag der offene Betrag des Falls ist oder deren Text oder Referenz die Rechnung nennt; und keine Zahlung, Gutschrift oder Buchung des Kunden, deren Guthaben auf dem Forderungskonto nicht zugeordnet ist, wie das Zahlungsbuch es zeigt. Eine Gutschrift bis Gutschriften bis zu diesem Betrag werden nicht beachtet zählt nicht, auch keine Zahlung, die einen Kundenauftrag nennt, denn sie ist eine Anzahlung für diesen Auftrag. Der Grund nennt jede zählende Gutschrift mit Betrag und Datum. | `no_unassigned_payment`, `unassigned_payment` | sperrt die Automatik |
| `receivables.not_collected_by_company`: Forderungsbote sagt, dass keine Zeile des Falls per SEPA-Lastschrift eingezogen wird | `not_collected_by_company`, `collected_by_company` | sperrt die Automatik |
| `receivables.customer_not_excluded`: der Kunde ist keiner der Kunden, die nie automatisch gemahnt werden | `customer_not_excluded`, `customer_excluded` | sperrt die Automatik |
| `receivables.customer_enabled`: der Kunde ist nicht deaktiviert | `customer_enabled`, `customer_disabled` | sperrt die Automatik |
| `receivables.within_automatic_days`: der Fall ist nicht länger überfällig als Automatisch höchstens so viele Tage überfällig | `within_automatic_days`, `overdue_too_long` | sperrt die Automatik |

Eine Prüfung, deren Eingabe nicht bekannt ist, schlägt mit `input_missing` fehl. Eine Prüfung, die die Automatik sperrt, macht aus einem sicheren Ergebnis einen Vorschlag; eine Person kann ihn bestätigen und die Mahnung trotzdem erstellen und verschicken. Was Forderungsbote selbst durchsetzt, wird nicht noch einmal geprüft: dass die Rechnung gebucht, offen und keine Gutschrift ist, dass es keine spätere Mahnung der Zeilen gibt, dass eine Zahlungserinnerung keine Kosten fordert und dass von einem Verbraucher keine Pauschale und nicht mehr als der Zinsaufschlag für Verbraucher gefordert wird.

## Automatisch und Freigabe

Eine Regel im Modus Automatisch erstellt und verschickt ihre Mahnung ohne Person, wenn der Fall sicher ist, jede Prüfung bestanden ist und Automatische Ausführung erlauben des Unternehmens eingeschaltet ist. Eine Stufe, deren Aktion Forderungsbote mit „Nach Bestätigung“ kennzeichnet, wird nie von einer Regel von selbst erstellt, gleich in welchem Modus die Regel ist: Die Prüfung `receivables.sent_automatically` macht daraus einen Vorschlag, den eine Person bestätigt. Im deutschen Schema läuft die Zahlungserinnerung automatisch und die Mahnungen nach Bestätigung.

Wie für jede Regel ist Automatisch vom Schatten aus nur über die Trefferquote erreichbar: Die Vergleicher des Pakets zählen eine Schattenentscheidung als übereinstimmend, wenn eine Person eine Mahnung dieser oder einer höheren Stufe für die Zeilen des Falls erstellt hat (die Stufe einer Mahnung ist die Stufe ihrer Mahnart in Forderungsbote), und als abweichend, wenn der Fall beglichen wurde, bevor eine Person es getan hat.

## Schatten und Trefferquote

Eine Schattenentscheidung ist nur dort sicher, wo die Mahnung wirklich erstellt und verschickt würde: Die Vorschau von Forderungsbote für den Fall und die Bereitschaft von Versandbote sind Prüfungen, die ablehnen, daher hinterlässt ein Fall, den Forderungsbote ablehnen würde, eine Stufe ohne Versandregel oder eine Site ohne Versandbote eine Schattenentscheidung, die nicht sicher ist, und die Trefferquote zählt sie nicht als eine, die die Regel ausgeführt hätte.

## Ohne die Schwester-Apps

Ohne Forderungsbote ist über eine Forderung nichts bekannt: Der Durchlauf findet keinen Fall, ein trotzdem bewertetes Dokument (Neu bewerten, eine Mahnung, die eine Person bucht) hat nur die Fakten der Rechnung, des Kunden und der Bank, die Regeln, die einen Fakt der Forderung prüfen, werden nicht ausgewertet und die Entscheidung nennt die unbekannten Fakten, und `execute` lehnt ab: Nichts wird erstellt. Ohne Versandbote ist die Entscheidung nicht sicher (`versandbote_missing`), und `execute` lehnt ab, bevor eine Mahnung erstellt wird, damit keine Mahnung entsteht, die nicht verschickt werden könnte. Der Kern und die anderen Pakete arbeiten ohne beide Apps; ein CI-Job führt sie auf einer Site ohne die Schwester-Apps aus, und ein Site-Test dort weist diesen Weg nach.

## Rückgängig machen

Rückgängig storniert die Mahnung. **Ein verschicktes Schreiben lässt sich nicht zurückholen**; die Prüfliste sagt das neben jeder Mahnung, und die Versände bleiben als Nachweis dessen, was verschickt wurde. Eine stornierte Mahnung zählt in Forderungsbote für keine Stufe, und ein Fall, dessen Mahnung rückgängig gemacht wurde, bleibt bei einer Person, wie bei jeder rückgängig gemachten Entscheidung: Die Engine erstellt sie nicht von selbst erneut. Neu bewerten wertet ihn noch einmal aus.

## Grenzen

- Die Versandregel einer Aktion wird aus einem Feld gelesen, das Forderungsbote noch nicht hat (siehe Voraussetzungen); bis es das hat, ist keine Entscheidung des Pakets sicher.
- Ob der Kanal einer Aktion und der Kanal ihrer Versandregel übereinstimmen, wird nicht geprüft: Die Regel entscheidet, wie die Mahnung verschickt wird.
- Eine Mahnung je Fall. Ein Kunde mit mehreren überfälligen Rechnungen bekommt eine Mahnung je Rechnung, weil eine Entscheidung der Engine ein Dokument betrifft.
- Der Fall einer Zeile eines Zahlungsplans ist eine Zeile einer Untertabelle, die kein eigenes Formular hat. Das Feld Dokument der Entscheidung nennt diese Zeile; die Beschreibung des Dokuments im Formular und in der Liste der Entscheidungen nennt ihre Rechnung und ihre Fälligkeit und verlinkt die Rechnung. Wie die Prüfliste das zeigt, wurde nicht im Browser angesehen.
- Anzahlungen, die auf ein eigenes Anzahlungskonto gebucht sind, sieht die Prüfung der Gutschriften nicht: Mit Book Advance Payments in Separate Party Account bucht ERPNext sie für einen Kunden auf ein Konto der Art Verbindlichkeit, und die Prüfung liest nur das Forderungskonto. Das folgt aus dem Code von ERPNext und ist nicht getestet.
- Die Rechte, die der handelnde Benutzer braucht, sind nur mit Accounts User getestet, nicht mit einem Benutzer, der genau die genannten hat.
