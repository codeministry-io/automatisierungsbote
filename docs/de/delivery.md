<!-- translated from docs/en/delivery.md sha256 89e975b316d850b760244dcb54ad050b663ba46f3d04c51714fb388d946711d2 -->
# Paket Lieferung

[English](../en/delivery.md)

Das Paket Lieferung (`automatisierungsbote/packs/delivery/`) hat eine Aktion, `delivery.send_file` (Datei per HTTP senden): Sie sendet eine Datei eines Falls als Formular per HTTP an ein [Lieferziel](operation.md#lieferziele) und bucht nichts. Das Paket erklärt keinen eigenen Auslöser; eine Regel jedes Auslösers, dessen Fakten eine Datei (File) nennen, kann die Aktion verwenden. Was die Aktion ohne Frappe ist, steht in `sending.py`, das die Tests ohne Bench zu 100 % abdecken; was sie auf einer Site tut, in `delivery_site.py`.

## Die Aktion

Die Aktion erklärt `posts=False` und `compared=False` ([Regelmodell](rules.md#trefferquoten-schwelle)): Ihre Schattenentscheidungen werden nie verglichen, und ihre Regel geht ohne die Trefferquoten-Schwelle von Schatten nach Automatisch. Ihre Parameter:

| Parameter | Typ | Bedeutung |
|---|---|---|
| `target` | Verweis auf ein Lieferziel | wohin die Datei gesendet wird; ein deaktiviertes Ziel wird nicht angeboten |
| `file_fact` | Text, eine Zeile | der Fakt des Auslösers, der die zu sendende Datei nennt; das Speichern der Regel lehnt einen Fakt ab, den der Auslöser nicht mit dem Dokumenttyp File erklärt |
| `file_field` | Text | das Formularfeld, das die Datei trägt, `file`, wenn leer |
| `path` | Text | wird an den Pfad der Basis-URL angehängt, etwa `api/documents/`; er darf die Fakten des Auslösers als `{fact}` verwenden |
| `fields` | Text | ein Formularfeld je Zeile als `name: wert`; ein Wert darf die Fakten des Auslösers als `{fact}` verwenden |

Eine Regel auf dem Auslöser eines eingefügten Kontoauszugs des [Pakets Buchhaltung](accounting.md#kontoauszüge) nennt `statement_file` als `file_fact` und kann den Auszug nach seinen Fakten ablegen, etwa mit dem Pfad `{statement_company}/{statement_year}/` und dem Feld `bank: {statement_bank}`.

Die Platzhalter von `path` und `fields` sind die Fakten des Auslösers der Regel; das Speichern der Regel lehnt einen ab, den der Auslöser nicht erklärt, und eine geschweifte Klammer, die nicht zu einem Platzhalter gehört ([Regelmodell](rules.md#parameter)). Ein Datum wird als `2026-11-30` geschrieben, eine Zahl exakt, ein Ankreuzwert als `true` oder `false`.

## Die Vorschau und die Prüfung

Die Vorschau nennt das Ziel, die Datei, das Formularfeld der Datei, den Pfad und die Formularfelder mit eingesetzten Fakten und den Schlüssel der Regel; den Header und das Geheimnis des Ziels enthält sie nie. Was nicht bekannt ist, ist ein Hindernis: kein Ziel, kein Fakt der Datei oder ein Fakt ohne Wert, ein Platzhalter, dessen Fakt nicht bekannt ist, ein Pfad, der die Basis-URL verlassen würde, eine Zeile, die kein `name: wert` ist. Die Prüfung `delivery.complete` (Bekannt ist, was wohin gesendet wird) scheitert am ersten Hindernis; ein solcher Fall ist also höchstens ein Vorschlag, und auch ein Mensch kann ihn nicht bestätigen. Ein Mensch liest den Vorschlag als „die Datei … an …“, darunter den Pfad und die Formularfelder.

Ein Pfad bleibt unterhalb der Basis-URL: Er ist relativ und enthält kein Schema, keinen Schritt `.` oder `..`, keinen leeren Schritt, keine Abfrage und kein Fragment, keinen Backslash und keinen kodierten Punkt, Schrägstrich oder Backslash. Die Adresse wird mit der Basis-URL an ihrer Grenze verglichen, als Schema, Host, Port und ein Pfad, der mit dem Basispfad bis zu einem Schrägstrich beginnt, nie als Anfang des Textes, sodass `https://archive.example.com.example.net` kein Teil von `https://archive.example.com` ist.

## Senden

Das Ausführen der Aktion sendet als allerletzten Schritt. Vorher lehnt sie mit einem Satz ab, der sagt, dass nichts gesendet wurde, wenn die Vorschau ein Hindernis hat, das Ziel nicht mehr existiert oder deaktiviert ist, der Pfad nicht unterhalb der Basis-URL bleibt, die das Ziel jetzt hat, das Ziel einen Header nennt, aber kein Geheimnis hat, oder eine ausgeführte, nicht rückgängig gemachte Entscheidung derselben Regel dieselbe Datei schon gesendet hat. Das Geheimnis wird erst dann gelesen, im Header gesendet, den das Ziel nennt, und an keiner anderen Stelle: Weder die Vorschau noch die Notiz, eine Meldung oder ein Log nennt es.

Die Anfrage ist ein `multipart/form-data`-POST mit der Datei und den Formularfeldern, dem Header `Idempotency-Key` (der SHA-256 des Schlüssels der Regel und des SHA-256 des Inhalts der Datei), TLS-Prüfung, einer Verbindungszeitgrenze von 10 und einer Lesezeitgrenze von 60 Sekunden, und ohne einer Weiterleitung zu folgen. Eine Antwort 2xx ist eine Lieferung. Solange sicher nichts beim Ziel ankam, weil keine Verbindung zustande kam oder es mit 429 oder 503 antwortete, versucht es die Aktion nach 2, 5 und 10 Sekunden erneut; jede andere Antwort, eine Zeitüberschreitung beim Warten auf die Antwort und jeder andere Fehler scheitern sofort und werden nicht wiederholt, weil die Datei angekommen sein kann. Eine gescheiterte Lieferung sagt, dass die Datei vielleicht trotzdem angekommen ist und dass vor einem erneuten Bestätigen beim Ziel zu prüfen ist; die Engine hält sie als `execution_failed` fest, und ein Mensch entscheidet.

## Was die Entscheidung festhält

Die ausgeführte Entscheidung nennt die gesendete Datei als das, was sie angelegt hat, und ihre Antwort als Kommentar: den HTTP-Status und, wo das Ziel eine zurückgibt, die ID, die es der Datei gegeben hat, als Rumpf seiner Antwort oder als dessen Feld `id`. Eine ID, die das Geheimnis enthält oder Teil davon ist, wird weggelassen. Die Entscheidung liest sich in den Worten des Sendens: „Gesendet: …“, im Schatten „Würde gesendet: …“ und „Es wurde nichts gesendet“.

Eine Lieferung lässt sich hier nicht zurücknehmen: Rückgängig lehnt ab, die Entscheidung bleibt ausgeführt, und die Datei wird beim Ziel entfernt.
