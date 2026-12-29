<!-- translated from docs/en/receivables.md sha256 c849afd20a951d372580382861f4ef588b8a9de86879909a73c97592a9f8e936 -->
# Paket Forderungen

[English](../en/receivables.md)

Das Paket Forderungen (`automatisierungsbote/packs/receivables/`) verschickt Zahlungserinnerungen und Mahnungen zu überfälligen Ausgangsrechnungen (Sales Invoice). Regeln entscheiden, wann eine Mahnung hinausgeht; die Prüfungen des Pakets halten eine Mahnung davon ab, von selbst hinauszugehen, wo sie falsch sein könnte. Der Beleg einer Mahnung ist die Mahnung (Dunning) von ERPNext selbst: Das Paket erstellt sie mit der Funktion `create_dunning` von ERPNext, ERPNext zählt ihre Stufe, und die Mahnart (Dunning Type) der Regel legt Gebühr und Zinssatz fest. Die App bucht selbst nichts: keine Gebühr, keine Zinsen, keinen Beleg.

Alles, was der Kern bietet, gilt: Regelversionen, die Modi Schatten, Vorschlag und Automatisch, die Prüfliste mit Bestätigen und Rückgängig machen, das Entscheidungsprotokoll, die Auswertungen und das Regelblatt.

## Was es tut

- ERPNext führt die Fälligkeiten einer Rechnung in den Zeilen ihres Zahlungsplans und zählt die Stufe einer Mahnung je Zeile. Das Paket ebenso: Jede Zeile eines Zahlungsplans, die überfällig ist und einen offenen Betrag hat, ist ein eigener Fall, vom Tag nach ihrer Fälligkeit, bis an sie erinnert wurde. An eine Rechnung mit mehreren Raten wird für ihre erste Rate erinnert, sobald diese überfällig ist, und jede spätere Rate bekommt ihre eigene Zahlungserinnerung, wenn sie ihrerseits überfällig ist. Eine Eröffnungsrechnung ohne Zahlungsplan ist als Ganzes ein Fall; sie ist die einzige Rechnung ohne Zahlungsplan, an die `create_dunning` von ERPNext erinnert, daher ist keine andere Rechnung ohne Zahlungsplan ein Fall.
- Jede offene Mahnung ist ein eigener Fall. Die nächste Stufe folgt aus der Mahnung davor, für dieselben Zeilen, sodass jede Zeile höchstens einmal je Stufe gemahnt wird, und eine ausgeführte Entscheidung bleibt, was die Engine aus jeder ausgeführten Entscheidung macht: Für diesen Fall wird nichts mehr ausgeführt.
- Die Aktion erstellt die Mahnung für die Zeilen des Falls, bucht sie und schickt sie per E-Mail an den Kontakt der Rechnung, mit der Mahnung in ihrem Standard-Druckformat im Anhang und, wo die Regel es verlangt, einer Kopie der Rechnung.
- Sobald die Zeilen bezahlt sind, folgt keine weitere Stufe: Der Fall ist nicht mehr offen, und eine offene Mahnung, deren Rechnung nichts mehr offen hat, ist kein Fall. ERPNext lässt eine Mahnung offen, solange ihre Kosten unbezahlt sind, auch wenn die Rechnung bezahlt ist; an solche Kosten erinnert das Paket nicht.

## Einschalten

Das Paket tut für ein Unternehmen nichts, bis **An überfällige Rechnungen erinnern** in den Automatisierungs-Einstellungen des Unternehmens eingeschaltet ist (Abschnitt Forderungen). Solange es aus ist, ist keine Rechnung und keine Mahnung des Unternehmens ein Fall, und der Durchlauf findet keine; ein noch offener Vorschlag wird abgelehnt, wenn eine Person ihn bestätigt, und nichts wird verschickt.

**An Rechnungen erinnern, fällig ab** beschränkt das Paket auf Zeilen und Rechnungen, die an oder nach diesem Tag fällig sind. Jedes Mal, wenn das Paket eingeschaltet wird, wird der Tag auf diesen Tag gesetzt, auch wenn es aus- und wieder eingeschaltet wird, damit das Einschalten nicht an jede unbezahlte Rechnung gleich welchen Alters erinnert und auch nicht an alles, was fällig wurde, während es aus war; eine Person kann im selben Speichern oder später einen anderen Tag eintragen. Ohne Tag ist nichts ein Fall, auch bei eingeschaltetem Paket, wie es nach einem Schreiben vorkommen kann, das die Prüfung der Einstellungen umgeht.

1. Legen Sie die Mahnarten des Unternehmens an: eine **ohne Gebühr und Zinsen** für die Zahlungserinnerung und eine mit Pauschale und Zinssatz für die Mahnungen. Eine Mahnart mit Gebühr braucht ein Ertragskonto.
2. Stellen Sie sicher, dass das ausgehende E-Mail-Konto der Site funktioniert, oder legen Sie ein Konto für die Mahnungen an.
3. Geben Sie dem handelnden Benutzer die Rechte, die das Paket braucht (unten).
4. Schalten Sie An überfällige Rechnungen erinnern ein und prüfen Sie An Rechnungen erinnern, fällig ab.
5. Drücken Sie **Mahnregeln laden** in den Automatisierungs-Einstellungen. Die vier Startregeln werden als Entwürfe im Modus Schatten geladen; nichts ist freigegeben.
6. Wählen Sie in jeder Regel mit Parameter bearbeiten die Mahnart und geben Sie die Regel dann frei. Beobachten Sie sie im Schatten und setzen Sie sie auf Vorschlag oder Automatisch wie jede Regel ([Betrieb](operation.md)).

### Was der handelnde Benutzer braucht

Neben der Rolle Automatisierungsbote braucht der handelnde Benutzer des Unternehmens über seine Rollen: auf Mahnungen Lesen, Schreiben, Erstellen, Buchen, Stornieren (für Rückgängig machen), E-Mail und Drucken; auf Ausgangsrechnungen Lesen, E-Mail und Drucken; auf Kunden Lesen; und auf Konten Lesen, was die Einstellungen von jedem handelnden Benutzer verlangen. Accounts User hat all das. Ein Site-Test führt die erste Stufe mit einem Benutzer aus, der genau diese Rechte hat und nichts von Accounts User.

## Fälle, die mit der Zeit fällig werden

Eine Zeile wird nicht dadurch überfällig, dass sie gespeichert wird; ein Ereignis des Dokuments würde sie nie im richtigen Moment auswerten. Die Auslöser des Pakets nennen deshalb als Abfrage die Dokumente, die an einem Tag für einen Blick fällig sind (`Trigger.due`, [Engine](engine.md#dokumente-die-fällig-werden)):

- **`receivables.instalment_overdue`** (Payment Schedule): die überfälligen Zeilen mit offenem Betrag der gebuchten Rechnungen des Unternehmens, die keine Gutschrift sind und noch einen offenen Betrag haben, noch ohne Mahnung.
- **`receivables.invoice_overdue`** (Sales Invoice): die überfälligen Eröffnungsrechnungen ohne Zahlungsplan und ohne Mahnung.

Ein Vorschlag wartet in der Prüfliste, solange sein Fall offen ist: für eine Zeile, solange ihre Rechnung und die Zeile selbst noch einen offenen Betrag haben, wie ERPNext ihn berechnet, indem es die Zahlungen der Rechnung zuerst den ältesten Zeilen zuordnet. Der an einer Zeile gespeicherte offene Betrag genügt nicht, denn ERPNext senkt ihn nur für eine Zahlung, die ihre Zahlungsbedingung nennt.
- **`receivables.reminder_unresolved`** (Dunning): die offenen Mahnungen des Unternehmens, deren Rechnung noch einen offenen Betrag hat.

Alle drei halten sich an An Rechnungen erinnern, fällig ab. Der Durchlauf wertet ein solches Dokument zum ersten Mal aus, wenn es noch keine Entscheidung hat, und jeder Durchlauf wirft einen zweiten Blick auf seine Entscheidung, solange sie offen ist: Eine Entscheidung, auf die noch keine Regel passte, etwa bei einer seit zwei Tagen überfälligen Zeile, wird erneut ausgewertet, bis die Tage einer Regel vergangen sind, und dann in der nächsten Generation erfasst. Eine Mahnung zu mehr als einer Rechnung ist kein Fall; das Paket erstellt nie eine.

## Fakten

| Fakt | Bedeutung |
|---|---|
| `receivables.invoice`, `receivables.case_rows` | die Rechnung und die Zeilen ihres Zahlungsplans, um die es im Fall geht |
| `receivables.customer`, `receivables.customer_name`, `receivables.customer_type`, `receivables.customer_disabled` | der Kunde, sein Name, ob er ein Unternehmen, eine Privatperson oder eine Personengesellschaft ist, und ob er deaktiviert ist |
| `receivables.invoice_state` | offen, bezahlt, eine Gutschrift, abgeschrieben (eine Abschreibungsbuchung nennt sie) oder storniert |
| `receivables.due_date`, `receivables.days_overdue` | die früheste Fälligkeit der noch offenen Zeilen des Falls und die Tage seither |
| `receivables.outstanding`, `receivables.currency` | was auf den Zeilen des Falls offen ist, so wie ERPNext Zahlungen zuerst den ältesten Zeilen zuordnet, in der Währung des Forderungskontos |
| `receivables.reminder_level` | die bisher erreichte Stufe: für eine Zeile oder eine Rechnung die höchste ihrer Mahnungen (0 ohne Mahnung), für eine Mahnung ihre eigene Stufe |
| `receivables.last_reminder`, `receivables.days_since_reminder` | die letzte Mahnung der Zeilen des Falls, für eine Mahnung die Mahnung selbst, und die Tage seit ihrem Versand |
| `receivables.first_reminder_date`, `receivables.later_reminder` | das Datum der ersten Mahnung der Zeilen des Falls und ob es eine spätere Mahnung von ihnen gibt |
| `receivables.recipient`, `receivables.language` | die E-Mail-Adresse des Kontakts und die Sprache der Rechnung |
| `receivables.modes_of_payment` | die Zahlungsarten der Zeilen des Falls |
| `receivables.default_dunning_type`, `receivables.dunning_types` | die Standard-Mahnart des Unternehmens und jede Mahnart des Unternehmens mit Gebühr und Zinssatz |
| `receivables.flat_sum_claimed`, `receivables.flat_sum_paid`, `receivables.flat_sum_other_rows` | die zuvor für die Zeilen des Falls geforderte Pauschale und was von diesen Kosten bezahlt wurde, und die zuvor für andere Zeilen der Rechnung geforderte Pauschale |
| `receivables.bank_data_date`, `receivables.bank_data_age` | das Datum der neuesten Bankbuchung des Bankkontos des Unternehmens, dessen neueste Buchung die älteste ist, und ihr Alter in Tagen |
| `receivables.possible_payments`, `receivables.possible_payment_names` | die Gutschriften und Zahlungen, die niemand zugeordnet hat und die die Zahlung dieser Rechnung sein könnten (siehe die Prüfungen) |

## Die Stufen

Die Startregeln geben drei Stufen, die erste in zwei Regeln:

| Regel | Fall | Bedingungen | Kosten |
|---|---|---|---|
| Forderungen: Zahlungserinnerung | eine Zeile eines Zahlungsplans | offen, Stufe 0, mehr als 4,99 offen, mehr als 4 Tage überfällig (ab dem fünften Tag nach Fälligkeit) | keine: Ihre Mahnart darf keine Gebühr und keine Zinsen haben |
| Forderungen: Zahlungserinnerung zu einer Rechnung ohne Zahlungsplan | eine Rechnung ohne Zahlungsplan | dieselben | keine |
| Forderungen: 1. Mahnung | eine Mahnung der Stufe 1 | offen, mehr als 4,99 offen, mehr als 13 Tage seit dem Versand (ab dem vierzehnten Tag) | die Pauschale und Verzugszinsen ab dem Tag nach der ersten Mahnung jeder Zeile |
| Forderungen: 2. Mahnung | eine Mahnung der Stufe 2 | dieselben, Stufe 2 | die Pauschale bleibt einmal gefordert, die Zinsen laufen weiter |

Die Tage und der Mindestbetrag sind die Werte der Bedingungen, die das Formular einer Regel wie jede Bedingung bearbeitet; eine Regel mit einem anderen Mindestbetrag schreibt ihn dort hinein. Die Zahlungsfrist, die jedes Schreiben nennt, ist der Parameter Zahlungsfrist in Tagen (14 in den Startregeln); die nächste Stufe sollte mindestens so lange warten. Die beiden Regeln der ersten Stufe verschicken von selbst nur für einen Fall, der höchstens 60 Tage überfällig ist (Automatisch höchstens so viele Tage überfällig); ein älterer Fall ist ein Vorschlag. Die Mahnung von ERPNext hat kein Feld für eine Frist; das Paket schreibt sie deshalb in die E-Mail und zählt die Tage der nächsten Stufe ab dem Datum, an dem die Mahnung verschickt wurde.

## Was verschickt wird

Die Parameter der Aktion, bearbeitet mit Parameter bearbeiten:

| Parameter | Bedeutung |
|---|---|
| Zu verwendende Mahnart | legt Gebühr und Zinssatz fest; leer: die Standard-Mahnart des Unternehmens. Eine Zahlungserinnerung, deren Mahnart eine Gebühr oder einen Zinssatz hat, wird abgelehnt (Prüfung `receivables.first_reminder_without_charges` und noch einmal beim Versand). |
| Zahlungsfrist in Tagen | das Schreiben bittet den Kunden, innerhalb so vieler Tage nach dem Versand zu zahlen; 14, wenn leer |
| Zinsen ab Fälligkeit | nur wo die Fälligkeiten vertraglich vereinbart sind; sonst laufen Zinsen ab dem Tag nach der ersten Mahnung |
| Absender der E-Mail | das E-Mail-Konto, von dem sie verschickt wird; leer: das Standard-Ausgangskonto der Site |
| Blindkopie an | Adressen, die eine Blindkopie erhalten |
| Rechnungskopie anhängen | ein PDF der Rechnung in ihrem Standard-Druckformat neben der Mahnung |
| Betreff der E-Mail, Text der E-Mail | leer: die Texte der Stufe in der Sprache der Rechnung, Deutsch oder Englisch; Platzhalter `{customer}`, `{invoice}`, `{due_date}`, `{outstanding}`, `{total}`, `{deadline}`, `{level}`, `{company}`. Ein Text mit einem anderen Platzhalter oder einer Klammer, die zu keinem gehört, wird beim Speichern der Regel abgelehnt. |
| Bankdaten höchstens so viele Tage alt | siehe die Prüfungen; 3, wenn leer |
| Zahlungsarten, die das Unternehmen selbst einzieht | siehe die Prüfungen |
| Kunden, die nie automatisch gemahnt werden | siehe die Prüfungen |
| Gutschriften bis zu diesem Betrag werden nicht beachtet | siehe die Prüfungen; 4,99, wenn leer, wie der Mindestbetrag der Startregeln |
| Automatisch höchstens so viele Tage überfällig | siehe die Prüfungen; leer: keine Grenze |

Der Standardtext der Zahlungserinnerung bittet freundlich, den offenen Betrag zu zahlen, und nennt die Rechnungsnummer, den Betrag und das Datum, bis zu dem gezahlt werden soll; die Mahnungen nennen den Gesamtbetrag der Mahnung mit ihren Kosten. Empfänger ist die E-Mail-Adresse des Kontakts der Rechnung.

Die E-Mail kommt in die E-Mail-Warteschlange der Site, mit der Mahnung in ihrem Standard-Druckformat im Anhang und, wo verlangt, der Rechnung; beide PDFs entstehen, wenn die Warteschlange die E-Mail verschickt. Eine Kommunikation (Communication) an der Mahnung hält fest, was verschickt wurde.

Im Modus Vorschlag zeigt die Prüfliste, was an wen verschickt würde und was vom Kunden gefordert wird: den Kunden, den offenen Betrag, die Pauschale, die die Mahnung voraussichtlich fordert, ab wann Zinsen laufen, den Jahreszinssatz, die Zinsen je Tag auf den Cent gerundet, den Gesamtbetrag ohne Zinsen, den Empfänger, die Blindkopien, den Absender, die Mahnart, ob die Rechnung angehängt wird, die Zahlungsfrist und Betreff und Text, gefüllt mit dem, was vor dem Versand bekannt ist: Die Frist lautet Versanddatum plus die Tage, und der Gesamtbetrag nennt die Zinsen, die ERPNext am Tag des Versands berechnet. Bestätigen verschickt sie.

## Kosten

Die Mahnart legt Beträge und Satz fest; das Paket entscheidet nur zweierlei, beides in `packs/receivables/charges.py`:

- **Zinsen ab dem Tag nach der ersten Mahnung.** In jeder Zeile einer Mahnung nennt ERPNext in `interest_from` den letzten Tag ohne Zinsen: Die Zinstage sind das Datum der Mahnung abzüglich dieses Tages. ERPNext nimmt die Fälligkeit der Zeile oder das Datum einer früheren Mahnung, deren Kosten bezahlt wurden. Eine Mahnung nach der Fälligkeit setzt den Kunden in Verzug, wo die Fälligkeit nicht vertraglich vereinbart ist, und der erste Tag des Verzugs ist der Tag nach der Mahnung. Das Paket setzt `interest_from` jeder Zeile deshalb auf das Datum der ersten Mahnung dieser Zeile; eine Zeile, deren erste Mahnung diese Mahnung ist, trägt keine Zinsen. Mit Zinsen ab Fälligkeit behält die Regel den Tag von ERPNext. Zinsen beginnen nie vor dem Tag, den ERPNext berechnet hat, sodass Zinsen bis zu einer bezahlten Mahnung nicht zweimal gefordert werden.
- **Die Pauschale einmal.** ERPNext nimmt für jede neue Mahnung die Gebühr der Mahnart. Das Paket lässt die erste Mahnung mit Gebühr die Gebühr ihrer Mahnart fordern, eine spätere Mahnung derselben Zeilen nur, was von der für sie geforderten Pauschale noch offen ist, höchstens die Gebühr ihrer eigenen Mahnart, und nichts mehr, sobald sie bezahlt ist; eine Mahnung anderer Zeilen einer Rechnung, für die schon eine Pauschale gefordert wurde, fordert keine. Eine Zahlung der Kosten einer früheren Mahnung zählt zuerst auf ihre Pauschale. So fordert die 1. Mahnung die Pauschale, die 2. Mahnung dieselbe Pauschale noch einmal als offen, nie eine zweite, und der Gesamtbetrag der 2. Mahnung ist der offene Betrag, eine Pauschale und die bisherigen Zinsen.

**Wie es sich zu einer Prüfung des Zulässigen verhält.** Eine unabhängige Prüfung der Zinsen, die ein Mahnschreiben bucht, etwa die der App Briefbote, nimmt als ersten Verzugstag den Tag nach einer Mahnung, die nach der Fälligkeit verschickt wurde, oder einen früheren Tag, wo das Gesetz den Schuldner ohne Mahnung in Verzug setzt, und zählt die Zinstage von diesem ersten Tag bis zum Datum des Schreibens, beide mitgezählt. Die Zählung des Pakets ist dieselbe: ERPNext zählt vom Tag nach `interest_from`, also dem Datum der ersten Mahnung, bis zum Datum der Mahnung, beide mitgezählt; für dieselben Daten stimmen die Tage überein, und wo das Gesetz den Schuldner früher in Verzug setzt, ist der Beginn des Pakets der spätere und fordert weniger. Der Satz ist der der Mahnart, den das Unternehmen festlegt; die Pauschale wird höchstens einmal je Rechnung und erst ab der zweiten Stufe gefordert, und nie automatisch von einer Privatperson (Prüfung `receivables.no_charges_for_consumers`).

ERPNext berechnet Zinsen und Summen einer Mahnung bei jeder Validierung. Das Paket nennt seine beiden Entscheidungen deshalb in den Flags der Mahnung im Speicher, während es sie speichert und bucht, und ein Hook auf die Validierung einer Mahnung (`hooks.doc_events`, `site.charge_from_reminder`) wendet sie nach ERPNext an und berechnet die Summen neu. Der Hook tut für jede Mahnung ohne dieses Flag nichts: Eine Mahnung, die eine Person erstellt, gehört ERPNext allein. Die App ändert kein Feld von ERPNext und fügt keines hinzu.

**Wo ERPNext eine frühere Mahnung nicht erledigt.** ERPNext behandelt eine frühere Mahnung nur dann als durch eine spätere erledigt, wenn die spätere bezahlt ist, jede Zeile der früheren über ihre Zeile des Zahlungsplans nennt und mindestens so viel Zinsen und Gebühr fordert. Zwei Fälle fallen heraus, und das Paket umgeht ERPNext dort nicht: Wenn die Kosten der früheren Mahnung teilweise bezahlt wurden, fordert die spätere nur den Rest der Pauschale und damit weniger als die frühere; und eine Rechnung ohne Zahlungsplan hat keine Zeilen eines Plans, die sich vergleichen ließen. In beiden Fällen bleibt die frühere Mahnung nach der Zahlung der späteren offen, mit dem, was ERPNext als ihre unbezahlten Kosten zählt, bis eine Person sie erledigt.

## Die Prüfungen

| Prüfung | Grundcodes | Klasse |
|---|---|---|
| `receivables.invoice_open`: Die Rechnung ist gebucht, offen und keine Gutschrift, mit offenem Betrag auf dem Fall | `invoice_open`, `invoice_not_open` | lehnt auch eine Person ab |
| `receivables.latest_reminder`: Es gibt keine spätere Mahnung der Zeilen des Falls | `latest_reminder`, `later_reminder_exists` | lehnt auch eine Person ab |
| `receivables.recipient_known`: Die Rechnung nennt eine E-Mail-Adresse eines Kontakts | `recipient_known`, `recipient_missing` | lehnt auch eine Person ab |
| `receivables.first_reminder_without_charges`: Eine Zahlungserinnerung verwendet eine Mahnart ohne Gebühr und Zinsen | `first_reminder_without_charges`, `first_reminder_with_charges` | lehnt auch eine Person ab |
| `receivables.bank_data_fresh`: Jedes Bankkonto des Unternehmens mit Bankbuchungen hat eine, die nicht älter ist als Bankdaten höchstens so viele Tage alt; es zählt die neueste Buchung des am wenigsten aktuellen Kontos, sodass ein aktuelles Nebenkonto nie ein veraltetes Hauptkonto verdeckt, und ein Konto ohne jede Buchung bleibt außen vor | `bank_data_fresh`, `bank_data_stale` | sperrt nur die Automatik |
| `receivables.no_unassigned_payment`: kein nicht abgeglichener Zahlungseingang des Unternehmens, dessen Partei der Kunde ist, dessen Betrag der offene Betrag des Falls ist oder dessen Text oder Referenz die Rechnung nennt; und keine Zahlung, Gutschrift (eine Gutschrift ohne Rechnung, gegen die sie gebucht ist, oder eine, die ihren eigenen offenen Betrag führt) oder Buchung des Kunden, deren Haben auf dem Forderungskonto nicht zugeordnet ist, wie das Zahlungsbuch (Payment Ledger) es zeigt. Eine Gutschrift von höchstens Gutschriften bis zu diesem Betrag werden nicht beachtet zählt nicht, auch keine Zahlung, die einen Kundenauftrag nennt und damit eine Anzahlung für diesen Auftrag ist. Der Grund nennt jede Gutschrift, die zählt, mit Betrag und Datum. | `no_unassigned_payment`, `unassigned_payment` | sperrt nur die Automatik |
| `receivables.not_collected_by_company`: Keine Zahlungsart der Zeilen des Falls ist eine der Zahlungsarten, die das Unternehmen selbst einzieht, etwa eine Lastschrift | `not_collected_by_company`, `collected_by_company` | sperrt nur die Automatik |
| `receivables.customer_not_excluded`: Der Kunde ist keiner der Kunden, die nie automatisch gemahnt werden | `customer_not_excluded`, `customer_excluded` | sperrt nur die Automatik |
| `receivables.customer_enabled`: Der Kunde ist nicht deaktiviert | `customer_enabled`, `customer_disabled` | sperrt nur die Automatik |
| `receivables.no_charges_for_consumers`: Der Kunde ist keine Privatperson, oder die Mahnart hat keine Gebühr und keinen Zinssatz: Pauschale und Unternehmerzins gelten nur gegenüber einem Schuldner, der kein Verbraucher ist | `no_charges_for_consumers`, `charges_for_consumer` | sperrt nur die Automatik |
| `receivables.within_automatic_days`: Der Fall ist nicht länger überfällig als Automatisch höchstens so viele Tage überfällig | `within_automatic_days`, `overdue_too_long` | sperrt nur die Automatik |

Eine Prüfung, deren Eingabe nicht bekannt ist, scheitert mit `input_missing`. Eine Prüfung, die nur die Automatik sperrt, macht aus einem sicheren Ergebnis einen Vorschlag; eine Person darf ihn bestätigen und die Mahnung trotzdem verschicken.

Wenn die Mahnung verschickt wird, von der Engine oder von einer Person, die bestätigt, liest die Aktion die Rechnung erneut und lehnt ab, wenn das Paket für das Unternehmen ausgeschaltet ist, wenn die Rechnung nicht mehr gebucht oder eine Gutschrift geworden ist, wenn der offene Betrag des Falls nicht der ist, den die Entscheidung gesehen hat, wenn sich die Mahnstufe der Zeilen des Falls seitdem geändert hat oder wenn die Pauschale, die sie fordern würde, nicht die ist, die die Prüfliste gezeigt hat, etwa bei der zweiten von zwei Raten, deren Mahnungen nebeneinander warteten und deren erste die Pauschale gefordert hat; die Entscheidung wird dann ein Vorschlag mit dem Grund, oder die Bestätigung scheitert mit ihm, und nichts wird verschickt; der nächste Durchlauf wertet den Fall erneut aus.

## Automatisch und Freigabe

Eine Regel im Modus Automatisch verschickt ihre Mahnung ohne Person, wenn der Fall sicher ist, jede Prüfung bestanden hat und Automatische Ausführung erlauben des Unternehmens eingeschaltet ist. Wie für jede Regel wird Automatisch aus dem Schatten nur über die Trefferquoten-Schwelle erreicht: Die Vergleicher des Pakets zählen eine Schattenentscheidung als übereinstimmend, wenn eine Person eine Mahnung dieser oder einer höheren Stufe für die Zeilen des Falls verschickt hat, und als abweichend, wenn der Fall beglichen wurde, bevor eine Person es tat.

Jede Stufe ist eine eigene Regel, sodass die Stufen verschiedene Modi haben können: Um Zahlungserinnerungen automatisch zu verschicken und die Mahnungen zur Freigabe zu behalten, setzen Sie die Regeln der Zahlungserinnerung auf Automatisch und die beiden Mahnregeln auf Vorschlag. Ihre Mahnungen warten dann in der Prüfliste, und eine Person bestätigt oder lehnt jede ab.

## Rückgängig

Rückgängig machen storniert die Mahnung. **Eine verschickte E-Mail lässt sich nicht zurückholen**; die Prüfliste sagt das neben jeder Mahnung. Eine stornierte Mahnung zählt ERPNext nicht mehr, und ein Fall, dessen Mahnung rückgängig gemacht wurde, bleibt bei einer Person, wie bei jeder rückgängig gemachten Entscheidung: Die Engine verschickt sie nicht von selbst noch einmal. Erneut auswerten wertet ihn noch einmal aus, und eine neue Zahlungserinnerung folgt, wo die Regeln es sagen.

## Grenzen

- Eine Mahnung je Zeile. Eine Rechnung mit mehreren überfälligen Raten bekommt für jede eine E-Mail und eine eigene Kette von Stufen, auch wenn zwei Raten am selben Tag fällig werden, und ein Kunde mit mehreren überfälligen Rechnungen eine je Rechnung, weil eine Entscheidung der Engine ein Dokument betrifft. Die Mahnung von ERPNext könnte mehrere auflisten, aber eine für alle zu verschicken bräuchte eine Entscheidung über den Kunden, die die Engine nicht hat.
- Die Zahlungsfrist eines Schreibens wird nicht an der Mahnung gespeichert, die kein Feld dafür hat; die nächste Stufe zählt ab dem Datum, an dem die Mahnung verschickt wurde.
- Eine Mahnung zu mehreren Rechnungen, die eine Person erstellt hat, ist kein Fall des Pakets.
- Der Fall einer Zeile eines Zahlungsplans ist eine Zeile einer Untertabelle, die kein eigenes Formular hat. Das Feld Dokument der Entscheidung nennt diese Zeile; die Beschreibung des Dokuments im Formular und in der Liste der Entscheidungen nennt ihre Rechnung und ihre Fälligkeit und verlinkt die Rechnung. Wie die Prüfliste das zeigt, wurde nicht im Browser angesehen.
- Anzahlungen, die auf ein eigenes Anzahlungskonto gebucht werden, sieht die Prüfung der Gutschriften nicht: Mit Book Advance Payments in Separate Party Account bucht ERPNext sie für einen Kunden auf ein Konto vom Typ Payable, und die Prüfung liest nur das Forderungskonto. Das folgt aus dem Code von ERPNext und ist nicht getestet.
