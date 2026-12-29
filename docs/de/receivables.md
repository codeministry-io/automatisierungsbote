<!-- translated from docs/en/receivables.md sha256 4c7aff2febd40181f7073110ea2f9e849618754ab08466b2c1bf709d33af30a0 -->
# Paket Forderungen

[English](../en/receivables.md)

Das Paket Forderungen (`automatisierungsbote/packs/receivables/`) verschickt Zahlungserinnerungen und Mahnungen zu überfälligen Ausgangsrechnungen (Sales Invoice). Regeln entscheiden, wann eine Mahnung hinausgeht; die Prüfungen des Pakets halten eine Mahnung davon ab, von selbst hinauszugehen, wo sie falsch sein könnte. Der Beleg einer Mahnung ist die Mahnung (Dunning) von ERPNext selbst: Das Paket erstellt sie mit der Funktion `create_dunning` von ERPNext, ERPNext zählt ihre Stufe, und die Mahnart (Dunning Type) der Regel legt Gebühr und Zinssatz fest. Die App bucht selbst nichts: keine Gebühr, keine Zinsen, keinen Beleg.

Alles, was der Kern bietet, gilt: Regelversionen, die Modi Schatten, Vorschlag und Automatisch, die Prüfliste mit Bestätigen und Rückgängig machen, das Entscheidungsprotokoll, die Auswertungen und das Regelblatt.

## Was es tut

- Eine Rechnung, die gebucht, keine Gutschrift ist und einen offenen Betrag hat, wird am Tag nach ihrer Fälligkeit ein Fall. Ihre erste Mahnung folgt aus der Rechnung.
- Jede offene Mahnung ist ein eigener Fall. Die nächste Stufe folgt aus der Mahnung davor, sodass jeder Fall höchstens einmal je Stufe gemahnt wird, und eine ausgeführte Entscheidung bleibt, was die Engine aus jeder ausgeführten Entscheidung macht: Für diesen Fall wird nichts mehr ausgeführt.
- Die Aktion erstellt die Mahnung der Rechnung, bucht sie und schickt sie per E-Mail an den Kontakt der Rechnung, mit der Mahnung in ihrem Standard-Druckformat im Anhang und, wo die Regel es verlangt, einer Kopie der Rechnung.
- Sobald die Rechnung bezahlt ist, folgt keine weitere Stufe: Die Rechnung ist nicht mehr offen, und ERPNext erledigt ihre Mahnung.

## Einschalten

Das Paket tut für ein Unternehmen nichts, bis **An überfällige Rechnungen erinnern** in den Automatisierungs-Einstellungen des Unternehmens eingeschaltet ist (Abschnitt Forderungen). Solange es aus ist, ist keine Rechnung und keine Mahnung des Unternehmens ein Fall, und der Durchlauf findet keine.

1. Legen Sie die Mahnarten des Unternehmens an: eine **ohne Gebühr und Zinsen** für die Zahlungserinnerung und eine mit Pauschale und Zinssatz für die Mahnungen. Eine Mahnart mit Gebühr braucht ein Ertragskonto.
2. Stellen Sie sicher, dass das ausgehende E-Mail-Konto der Site funktioniert, oder legen Sie ein Konto für die Mahnungen an.
3. Schalten Sie An überfällige Rechnungen erinnern ein.
4. Drücken Sie **Mahnregeln laden** in den Automatisierungs-Einstellungen. Die drei Startregeln werden als Entwürfe im Modus Schatten geladen; nichts ist freigegeben.
5. Wählen Sie in jeder Regel mit Parameter bearbeiten die Mahnart und geben Sie die Regel dann frei. Beobachten Sie sie im Schatten und setzen Sie sie auf Vorschlag oder Automatisch wie jede Regel ([Betrieb](operation.md)).

## Fälle, die mit der Zeit fällig werden

Eine Rechnung wird nicht dadurch überfällig, dass sie gespeichert wird; ein Ereignis des Dokuments würde sie nie im richtigen Moment auswerten. Beide Auslöser des Pakets nennen deshalb die Dokumente, die an einem Tag für einen Blick fällig sind (`Trigger.due`, [Engine](engine.md#dokumente-die-fällig-werden)):

- **`receivables.invoice_overdue`** (Sales Invoice): die überfälligen Rechnungen des Unternehmens mit offenem Betrag und noch ohne Mahnung.
- **`receivables.reminder_unresolved`** (Dunning): die offenen Mahnungen des Unternehmens.

Der Durchlauf wertet ein solches Dokument zum ersten Mal aus, wenn es noch keine Entscheidung hat, und jeder Durchlauf wirft einen zweiten Blick auf seine offene Entscheidung: Eine Entscheidung, auf die noch keine Regel passte, etwa bei einer seit zwei Tagen überfälligen Rechnung, wird erneut ausgewertet, bis die Tage einer Regel vergangen sind, und dann in der nächsten Generation erfasst. Eine Mahnung zu mehr als einer Rechnung ist kein Fall; das Paket erstellt nie eine.

## Fakten

| Fakt | Bedeutung |
|---|---|
| `receivables.invoice` | die Rechnung |
| `receivables.customer` | ihr Kunde |
| `receivables.invoice_state` | offen, bezahlt, eine Gutschrift, abgeschrieben (eine Abschreibungsbuchung nennt sie) oder storniert |
| `receivables.due_date`, `receivables.days_overdue` | das Fälligkeitsdatum und die Tage seit der frühesten Zeile des Zahlungsplans, die noch offen ist |
| `receivables.outstanding`, `receivables.currency` | was offen ist |
| `receivables.reminder_level` | die bisher erreichte Stufe: für die Rechnung die höchste ihrer Mahnungen (0 ohne Mahnung), für eine Mahnung ihre eigene Stufe |
| `receivables.last_reminder`, `receivables.days_since_reminder` | die letzte Mahnung, für eine Mahnung die Mahnung selbst, und die Tage seit ihrem Versand |
| `receivables.first_reminder_date` | das Datum der ersten Mahnung der Rechnung |
| `receivables.later_reminder` | ob es eine spätere Mahnung der Rechnung gibt |
| `receivables.recipient`, `receivables.language` | die E-Mail-Adresse des Kontakts und die Sprache der Rechnung |
| `receivables.modes_of_payment` | die Zahlungsarten des Zahlungsplans |
| `receivables.default_dunning_type` | die Standard-Mahnart des Unternehmens |
| `receivables.bank_data_date`, `receivables.bank_data_age` | das Datum der neuesten gebuchten Bankbuchung der Bankkonten des Unternehmens und ihr Alter in Tagen |
| `receivables.possible_payments`, `receivables.possible_payment_names` | die Zahlungseingänge, die niemand zugeordnet hat und die zu dieser Rechnung gehören könnten (siehe die Prüfungen) |

## Die Stufen

Die Startregeln geben drei Stufen:

| Regel | Fall | Bedingungen | Kosten |
|---|---|---|---|
| Forderungen: Zahlungserinnerung | die Rechnung | offen, Stufe 0, mehr als 4 Tage überfällig (ab dem fünften Tag nach Fälligkeit) | keine: Ihre Mahnart darf keine Gebühr und keine Zinsen haben |
| Forderungen: 1. Mahnung | eine Mahnung der Stufe 1 | offen, mehr als 13 Tage seit dem Versand (ab dem vierzehnten Tag) | die Pauschale und Verzugszinsen ab dem Tag nach der ersten Mahnung |
| Forderungen: 2. Mahnung | eine Mahnung der Stufe 2 | offen, mehr als 13 Tage seit dem Versand | die Pauschale bleibt einmal gefordert, die Zinsen laufen weiter |

Die Tage sind die Werte der Bedingungen, die das Formular einer Regel wie jede Bedingung bearbeitet. Die Zahlungsfrist, die jedes Schreiben nennt, ist der Parameter Zahlungsfrist in Tagen (14 in den Startregeln); die nächste Stufe sollte mindestens so lange warten. Die Mahnung von ERPNext hat kein Feld für eine Frist; das Paket schreibt sie deshalb in die E-Mail und zählt die Tage der nächsten Stufe ab dem Datum, an dem die Mahnung verschickt wurde.

## Was verschickt wird

Die Parameter der Aktion, bearbeitet mit Parameter bearbeiten:

| Parameter | Bedeutung |
|---|---|
| Zu verwendende Mahnart | legt Gebühr und Zinssatz fest; leer: die Standard-Mahnart des Unternehmens. Eine Zahlungserinnerung (Stufe 1), deren Mahnart eine Gebühr oder einen Zinssatz hat, wird beim Versand abgelehnt, mit dem Grund in der Entscheidung. |
| Zahlungsfrist in Tagen | das Schreiben bittet den Kunden, innerhalb so vieler Tage nach dem Versand zu zahlen; 14, wenn leer |
| Zinsen ab Fälligkeit | nur wo die Fälligkeiten vertraglich vereinbart sind; sonst laufen Zinsen ab dem Tag nach der ersten Mahnung |
| Absender der E-Mail | das E-Mail-Konto, von dem sie verschickt wird; leer: das Standard-Ausgangskonto der Site |
| Blindkopie an | Adressen, die eine Blindkopie erhalten |
| Rechnungskopie anhängen | ein PDF der Rechnung in ihrem Standard-Druckformat neben der Mahnung |
| Betreff der E-Mail, Text der E-Mail | leer: die Texte der Stufe in der Sprache der Rechnung, Deutsch oder Englisch; Platzhalter `{customer}`, `{invoice}`, `{due_date}`, `{outstanding}`, `{total}`, `{deadline}`, `{level}`, `{company}` |
| Bankdaten höchstens so viele Tage alt | siehe die Prüfungen; 3, wenn leer |
| Zahlungsarten, die das Unternehmen selbst einzieht | siehe die Prüfungen |
| Kunden, die nie automatisch gemahnt werden | siehe die Prüfungen |

Der Standardtext der Zahlungserinnerung bittet freundlich, den offenen Betrag der Rechnung zu zahlen, und nennt ihre Nummer, den Betrag und das Datum, bis zu dem gezahlt werden soll; die Mahnungen nennen den Gesamtbetrag der Mahnung mit ihren Kosten. Empfänger ist die E-Mail-Adresse des Kontakts der Rechnung.

Die E-Mail kommt in die E-Mail-Warteschlange der Site, mit der Mahnung in ihrem Standard-Druckformat im Anhang und, wo verlangt, der Rechnung; beide PDFs entstehen, wenn die Warteschlange die E-Mail verschickt. Eine Kommunikation (Communication) an der Mahnung hält fest, was verschickt wurde.

Im Modus Vorschlag zeigt die Prüfliste, was an wen verschickt würde: den Kunden, den offenen Betrag, den Empfänger, die Blindkopien, den Absender, die Mahnart, ob die Rechnung angehängt wird, die Zahlungsfrist, ab wann Zinsen laufen, den Betreff und den Text. Bestätigen verschickt sie.

## Kosten

Die Mahnart legt Beträge und Satz fest; das Paket entscheidet nur zweierlei, beides in `packs/receivables/charges.py`:

- **Zinsen ab dem Tag nach der ersten Mahnung.** ERPNext lässt die Zinsen jeder Zeile einer Mahnung ab der Fälligkeit der Rechnung laufen, oder ab dem Datum einer früheren Mahnung, deren Kosten bezahlt wurden. Eine Mahnung nach der Fälligkeit setzt den Kunden in Verzug, wo die Fälligkeit nicht vertraglich vereinbart ist; das Paket lässt die Zinsen deshalb ab dem Tag nach der ersten Mahnung der Rechnung laufen. Mit Zinsen ab Fälligkeit behält die Regel den Tag von ERPNext. Zinsen beginnen nie vor dem Tag, den ERPNext berechnet hat, sodass Zinsen bis zu einer bezahlten Mahnung nicht zweimal gefordert werden.
- **Die Pauschale einmal.** ERPNext nimmt für jede neue Mahnung die Gebühr der Mahnart. Ein späteres Schreiben wiederholt, was das frühere gefordert hat und noch offen ist, sodass die Zahlung des letzten die früheren erledigt: ERPNext markiert eine frühere Mahnung als abgelöst durch eine bezahlte spätere, die mindestens so viel fordert. Das Paket lässt deshalb das erste Schreiben mit Gebühr die Gebühr seiner Mahnart fordern, ein späteres nur, was von der zuvor geforderten Pauschale noch offen ist, höchstens die Gebühr seiner eigenen Mahnart, und nichts mehr, sobald sie bezahlt ist. Eine Zahlung der Kosten einer früheren Mahnung zählt zuerst auf ihre Pauschale. So fordert die 1. Mahnung die Pauschale, die 2. Mahnung dieselbe Pauschale noch einmal als offen, nie eine zweite, und der Gesamtbetrag der 2. Mahnung ist der offene Betrag, eine Pauschale und die bisherigen Zinsen.

ERPNext berechnet Zinsen und Summen einer Mahnung bei jeder Validierung. Das Paket nennt seine beiden Entscheidungen deshalb in den Flags der Mahnung im Speicher, während es sie speichert und bucht, und ein Hook auf die Validierung einer Mahnung (`hooks.doc_events`, `site.charge_from_reminder`) wendet sie nach ERPNext an und berechnet die Summen neu. Der Hook tut für jede Mahnung ohne dieses Flag nichts: Eine Mahnung, die eine Person erstellt, gehört ERPNext allein. Die App ändert kein Feld von ERPNext und fügt keines hinzu.

## Die Prüfungen

| Prüfung | Grundcodes | Klasse |
|---|---|---|
| `receivables.invoice_open`: Die Rechnung ist gebucht, offen und keine Gutschrift | `invoice_open`, `invoice_not_open` | lehnt auch eine Person ab |
| `receivables.latest_reminder`: Es gibt keine spätere Mahnung der Rechnung | `latest_reminder`, `later_reminder_exists` | lehnt auch eine Person ab |
| `receivables.recipient_known`: Die Rechnung nennt eine E-Mail-Adresse eines Kontakts | `recipient_known`, `recipient_missing` | lehnt auch eine Person ab |
| `receivables.bank_data_fresh`: Die neueste Bankbuchung der Bankkonten des Unternehmens ist nicht älter als Bankdaten höchstens so viele Tage alt | `bank_data_fresh`, `bank_data_stale` | sperrt nur die Automatik |
| `receivables.no_unassigned_payment`: kein nicht abgeglichener Zahlungseingang des Unternehmens, dessen Partei der Kunde ist, dessen Betrag der offene Betrag ist oder dessen Text oder Referenz die Rechnung nennt, und keine Zahlung (Payment Entry) des Kunden mit nicht zugeordnetem Betrag | `no_unassigned_payment`, `unassigned_payment` | sperrt nur die Automatik |
| `receivables.not_collected_by_company`: Keine Zahlungsart des Zahlungsplans ist eine der Zahlungsarten, die das Unternehmen selbst einzieht, etwa eine Lastschrift | `not_collected_by_company`, `collected_by_company` | sperrt nur die Automatik |
| `receivables.customer_not_excluded`: Der Kunde ist keiner der Kunden, die nie automatisch gemahnt werden | `customer_not_excluded`, `customer_excluded` | sperrt nur die Automatik |

Eine Prüfung, deren Eingabe nicht bekannt ist, scheitert mit `input_missing`. Eine Prüfung, die nur die Automatik sperrt, macht aus einem sicheren Ergebnis einen Vorschlag; eine Person darf ihn bestätigen und die Mahnung trotzdem verschicken.

Wenn die Mahnung verschickt wird, von der Engine oder von einer Person, die bestätigt, liest die Aktion die Rechnung erneut und lehnt ab, wenn sie nicht mehr gebucht oder eine Gutschrift geworden ist, wenn ihr offener Betrag nicht der ist, den die Entscheidung gesehen hat, oder wenn sich ihre Mahnstufe seitdem geändert hat; die Entscheidung wird dann ein Vorschlag mit dem Grund, und nichts wird verschickt.

## Automatisch und Freigabe

Eine Regel im Modus Automatisch verschickt ihre Mahnung ohne Person, wenn der Fall sicher ist, jede Prüfung bestanden hat und Automatische Ausführung erlauben des Unternehmens eingeschaltet ist. Wie für jede Regel wird Automatisch aus dem Schatten nur über die Trefferquoten-Schwelle erreicht: Die Vergleicher des Pakets zählen eine Schattenentscheidung als übereinstimmend, wenn eine Person eine Mahnung dieser oder einer höheren Stufe verschickt hat, und als abweichend, wenn die Rechnung beglichen wurde, bevor eine Person es tat.

Jede Stufe ist eine eigene Regel, sodass die Stufen verschiedene Modi haben können: Um Zahlungserinnerungen automatisch zu verschicken und die Mahnungen zur Freigabe zu behalten, setzen Sie die Regel der Zahlungserinnerung auf Automatisch und die beiden Mahnregeln auf Vorschlag. Ihre Mahnungen warten dann in der Prüfliste, und eine Person bestätigt oder lehnt jede ab.

## Rückgängig

Rückgängig machen storniert die Mahnung. **Eine verschickte E-Mail lässt sich nicht zurückholen**; die Prüfliste sagt das neben jeder Mahnung. Eine stornierte Mahnung zählt ERPNext nicht mehr, und eine Rechnung, deren Mahnung rückgängig gemacht wurde, bleibt bei einer Person, wie bei jeder rückgängig gemachten Entscheidung: Die Engine verschickt sie nicht von selbst noch einmal.

## Grenzen

- Eine Mahnung je Rechnung. Ein Kunde mit mehreren überfälligen Rechnungen bekommt für jede eine E-Mail, weil eine Entscheidung der Engine ein Dokument betrifft. Die Mahnung von ERPNext könnte mehrere Rechnungen auflisten, aber eine für alle zu verschicken bräuchte eine Entscheidung über den Kunden, die die Engine nicht hat.
- Die Zahlungsfrist eines Schreibens wird nicht an der Mahnung gespeichert, die kein Feld dafür hat; die nächste Stufe zählt ab dem Datum, an dem die Mahnung verschickt wurde.
- Eine Mahnung zu mehreren Rechnungen, die eine Person erstellt hat, ist kein Fall des Pakets.
