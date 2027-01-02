<!-- translated from docs/en/reports.md sha256 343ac9e0f3c9fe7ecd981de03c8202d242cea0cc7e56f30832e8d6321457a127 -->
# Auswertungen

[English](../en/reports.md)

Diese Seite beschreibt die vier Auswertungen der App und das Regelblatt: was jede zeigt, wie jede Zahl bestimmt ist und was sie nicht zeigt. Sie stehen im Arbeitsbereich unter der Karte Auswertungen und in der Seitenleiste im Abschnitt Auswertungen; das Regelblatt öffnet sich über die Schaltfläche Regelblatt im Formular einer Regel und über ihren Druckdialog. Nichts davon schreibt etwas: Eine Auswertung liest nur das Entscheidungsprotokoll, die Regeln, ihren Verlauf und das Hauptbuch. Eine Spalte Regel zeigt den Titel der Regelversion und öffnet sie.

Die Zahlen berechnen reine Funktionen über einfachen Datensätzen (`records/reports.py`, `records/sheet.py` und `packs/accounting/transit.py`), die die Tests ohne Bench abdecken; `automatisierungsbote/reports.py` liest die Site in diese Datensätze.

## Wer was sieht

- Eine Auswertung öffnet sich für die Rollen, die über ihren DocType berichten dürfen: Automatisierungsbote Manager, Automatisierungsbote Prüfer, Accounts Manager, Auditor und System Manager. Accounts User und die Rolle Automatisierungsbote des handelnden Benutzers lesen Entscheidungen und Regeln, berichten aber über keine, daher öffnen sich die Auswertungen für sie nicht.
- Jede Auswertung fragt nach einem Unternehmen. Sie zeigt dieses Unternehmen nur, wenn der Benutzer dessen Entscheidungen lesen darf (das Regelverzeichnis: dessen Regeln), mit den Benutzerberechtigungen auf Unternehmen so angewandt, wie Frappe sie auf ein Dokument dieses Unternehmens anwendet. Ein Benutzer, der auf ein anderes Unternehmen beschränkt ist, oder ein Unternehmen, das es nicht gibt, bekommt eine leere Auswertung und keine Meldung. Geldtransit offen braucht zusätzlich das Recht, das Hauptbuch (GL Entry) des Unternehmens zu lesen.
- Beträge sind genaue Dezimalzahlen, als `Decimal` addiert, und der Desk formatiert jeden in seiner eigenen Währung. Nie wird über Währungen hinweg addiert: Eine Summe ist eine Zeile je Währung.
- Texte, Beschriftungen und die Wörter für Zustände, Modi und Ausführungen stehen in der Sprache des Benutzers.

## Automatische Buchungen je Monat

Die Filter sind das Unternehmen, Ab Monat und Bis Monat sowie Buchungen auflisten. Der Zeitraum wird auf ganze Monate erweitert, vom ersten Tag des Monats von Ab Monat bis zum letzten Tag des Monats von Bis Monat; ohne sie ist er der Vormonat und der laufende Monat.

**Der Monat einer Entscheidung** ist der Monat des Datums des Dokuments, um das es geht, nach dem Datumsfeld, das ihr Auslöser nennt: bei einer Banktransaktion ihr Datum, das zugleich das Buchungsdatum jedes Belegs des Pakets Buchhaltung ist. Eine Entscheidung über einen Dokumententyp ohne ein solches Feld oder dessen Auslöser das Datum seiner Dokumente berechnet (`date_of`) gehört zu dem Tag, an dem sie getroffen wurde, weil eine Abfrage ein berechnetes Datum nicht lesen kann; solche Entscheidungen werden mit diesem Tag aufgelistet und gezählt. Eine Entscheidung von Hand, die einen Beleg festhält, den eine Person gebucht hat ([Datenmodell](data-model.md#entscheidungen-von-hand)), ist keine Buchung der App und wird weder gezählt noch aufgelistet.

### Die Zählung

Ohne Buchungen auflisten gibt es eine Zeile je Monat, Regelschlüssel, Version und Währung. Währung und Betrag sind die des Dokuments, wie sein Paket es für die Liste der Entscheidungen beschreibt; eine Entscheidung, deren Dokument keinen Betrag hat, zählt unter einer leeren Währung. Eine Entscheidung, die auf mehreren Regeln oder auf keiner beruht, zählt unter „Keine einzelne Regel“.

| Spalte | Bestimmung |
|---|---|
| Entscheidungen | jede Entscheidung des Monats, der Regelversion und der Währung, welches Ergebnis und welchen Modus sie auch hat |
| Automatisch ausgeführt | ausgeführt, ohne dass ein Mensch sie bestätigt oder geändert hat |
| Bestätigt, Geändert | ausgeführt, nachdem ein Mensch sie bestätigt oder mit eigenen Werten geändert hat |
| Abgelehnt | ein Mensch hat sie abgelehnt |
| Rückgängig gemacht | ausgeführt und seither rückgängig gemacht; sie zählt auch unter der Art, wie sie ausgeführt wurde |
| Ausgeführter Betrag | die Summe der Beträge der ausgeführten Entscheidungen ohne Vorzeichen, rückgängig gemachte eingeschlossen; leer, wenn keine ausgeführt wurde oder keine einen Betrag hat |
| Modellantworten | bei einer Regel mit Modellschritt: die Entscheidungen, deren Modell eine gültige Antwort gab |
| Davon im Schatten übereinstimmend | von diesen die Entscheidungen im Modus Schatten, deren Vergleich übereinstimmte |

Eine Zeile Summe je Währung addiert jede Spalte über alle Monate und Regeln dieser Währung.

### Die Liste der Buchungen

Mit Buchungen auflisten zeigt die Auswertung jede ausgeführte Entscheidung des Zeitraums, auch die seither rückgängig gemachten, nach Buchungsdatum, Zeit der Ausführung und Name der Entscheidung. Das ist die Monatsliste der automatischen Buchungen:

| Spalte | Bestimmung |
|---|---|
| Buchungsdatum | das Buchungsdatum des Belegs, oder das Datum des Dokuments, wo der Beleg keines hat |
| Beleg, Dokument | das Dokument, das die Aktion erzeugt hat, und das Dokument, um das es in der Entscheidung geht, als Verweise |
| Betrag, Währung | der Betrag des Dokuments mit Vorzeichen (ein Ausgang unter null) und seine Währung |
| Regelschlüssel, Version, Inhalts-Hash | die Regelversion, auf der die Entscheidung beruht; der Hash gekürzt auf seine ersten 12 Zeichen |
| Ausgeführt | Automatisch, Bestätigt oder Geändert |
| Ausgeführt von, Ausgeführt am | bei einer Entscheidung, die ein Mensch ausgeführt hat, dieser Mensch und die Zeit der Prüfung; sonst der Benutzer, der den Beleg angelegt hat, also der handelnde Benutzer, und die Zeit, zu der er angelegt wurde |
| Rückgängig gemacht, Rückgängig gemacht von, Rückgängig gemacht am, Begründung der Rücknahme | ob, von wem, wann und warum sie rückgängig gemacht wurde |
| Entscheidung | die Entscheidung, als Verweis |

Die Liste zeigt keine Entscheidungen, die nicht ausgeführt wurden, und nicht die Zeilen eines Belegs: Die halten der Beleg selbst und das Hauptbuch.

## Geldtransit offen

Die Filter sind das Unternehmen, der Stichtag (standardmäßig heute) sowie Monatsenden ab und Monatsenden bis (standardmäßig der Vormonat und der laufende Monat). Die Auswertung braucht Einstellungen für Bankbuchungen mit einem Geldtransitkonto; ohne eines sagt sie das und zeigt nichts.

**Ein Teil** ist ein Buchungssatz, den eine ausgeführte Entscheidung der Aktion `bank.transfer_leg` für eine Banktransaktion erzeugt hat. An einem Tag ist ein Teil **gebucht**, wenn die Zeilen seines Belegs auf dem Geldtransitkonto bis zu diesem Tag nicht null ergeben: Ein stornierter Beleg hat keine Zeilen mehr oder, mit dem unveränderlichen Hauptbuch von ERPNext, Zeilen, die ihn am Tag der Stornierung zurücknehmen. Ein gebuchter Teil ist **offen**, wenn die eigene Paarbildung des Pakets, dieselbe wie beim Bauen eines Teils (`actions.transfer_leg.pair_leg`), sein Gegenstück nicht unter den anderen an diesem Tag gebuchten Teilen findet. Ein Teil allein, ein Teil, dessen Gegenstück von Hand gebucht wurde, und ein Teil, dessen Paarbildung nicht sicher ist, bleiben offen.

Die Auswertung zeigt zuerst eine Zeile Offener Teil für jeden am Stichtag offenen Teil: seine Banktransaktion und sein Bankkonto, den Tag, an dem seine erste Zeile gebucht wurde, seine Richtung, seinen Betrag auf dem Geldtransitkonto (Soll positiv, ein Ausgang liegt also über null), seine Währung, die Tage, die er offen ist, seinen Beleg und seine Entscheidung. Danach folgen für den Stichtag und für jedes Monatsende des Zeitraums vier Zeilen je Währung:

| Zeile | Bestimmung |
|---|---|
| Offene Teile | die Zeilen der offenen Teile auf dem Geldtransitkonto bis zu dem Tag, vom Paket addiert (`transfers.open_transit_balance`) |
| Von Hand oder anders gebucht | der Saldo bis zu dem Tag der Zeilen auf dem Geldtransitkonto von Belegen, die keine ausgeführte Entscheidung des Unternehmens erzeugt hat |
| Saldo im Hauptbuch | der Saldo bis zu dem Tag aller nicht stornierten Zeilen auf dem Geldtransitkonto, Soll positiv |
| Differenz | der Saldo im Hauptbuch abzüglich der offenen Teile und abzüglich dessen, was von Hand oder anders gebucht wurde |

Die Datenbank addiert die Zeilen des Hauptbuchs genau und gibt jede Summe als Text. Eine Differenz ungleich null bedeutet, dass die Belege der Entscheidungen nicht die Teile ergeben, die die Paarbildung offen sieht, etwa wegen zweier Teile, die die Paarbildung nicht unterscheiden kann; sie wird gezeigt, nie verborgen. Die Auswertung zeigt nicht, welche Belege die Zeile des von Hand Gebuchten bilden: Die listet das Hauptbuch des Geldtransitkontos.

## Schattenvergleich

Die Filter sind das Unternehmen, Ab Monat und Bis Monat wie oben sowie Abweichungen auflisten. Die Auswertung liest die Entscheidungen des Zeitraums im Modus Schatten, die auf einer Regelversion beruhen, darunter die Ergebnisse von Regeln im Schatten, die neben der Entscheidung eines Falls festgehalten sind; sie nennen das Dokument dieses Falls.

Ohne Abweichungen auflisten gibt es eine Zeile je Regelschlüssel und Version:

| Spalte | Bestimmung |
|---|---|
| Schattenentscheidungen | die Schattenentscheidungen der Version im Zeitraum |
| Übereinstimmend, Abweichend | die, deren Vergleich mit dem Getanen übereinstimmte oder abwich |
| Ausstehend | die noch nicht verglichenen und die, deren Vergleich zurückgenommen wurde |
| Trefferquoten-Schwelle, Warum nicht | das Urteil der Schwelle für die Version, wie die Aktion Trefferquoten-Schwelle an der Regel es fällt, über alle ihre Schattenentscheidungen und nicht nur die des Zeitraums, in kurzen Worten, die in die Spalte passen (bestanden, oder wie viele von wie vielen übereinstimmen), und der Grund jeder Bedingung, die nicht erfüllt ist |

Unter jeder Version folgt eine Zeile je Grundlage ihrer abweichenden Entscheidungen, die häufigste zuerst, mit dem Satz, den der Vergleicher des Pakets für sie gibt (ihrem Code, wo er keinen gibt), und der Zahl der Entscheidungen.

Mit Abweichungen auflisten zeigt die Auswertung jede abweichende Schattenentscheidung nach der Zeit, zu der sie getroffen wurde: das Dokument, die Regelversion, was vorgeschlagen wurde, im Satz ihres Vorschlags, das verglichene Dokument (Stattdessen gebucht), die erste Abweichung in Worten und wann verglichen wurde.

Die Schwelle zählt nur Entscheidungen, deren Prüfungen bestanden sind, abgesehen von denen, die nur entscheiden, ob ein Mensch bestätigt, wie die Obergrenze, und die ein Mensch bearbeitet hat; die Spalten der Auswertung zählen jede Schattenentscheidung des Zeitraums und können daher von den Zahlen der Schwelle abweichen.

## Regelverzeichnis

Der Filter ist das Unternehmen. Die Auswertung zeigt jede Regelversion des Unternehmens, nach Schlüssel und Version:

| Spalte | Bestimmung |
|---|---|
| Regel, Regelschlüssel, Version, Titel | die Version und wie sie heißt |
| Regelzustand, Regelmodus | ihr Zustand und ihr Modus jetzt |
| Auslöser, Aktion | was sie auslöst und was sie tut |
| Inhalts-Hash | der SHA-256 ihres Inhalts, vollständig |
| Angelegt von, Angelegt am | wer das Dokument der Version angelegt hat, und wann |
| Freigegeben von, Freigegeben am | wer sie gebucht hat, und wann, aus ihrem Versionsprotokoll |
| Suspendiert oder außer Kraft, Suspendiert oder außer Kraft am, Grund | bei einer Version, die jetzt suspendiert oder außer Kraft ist, die Änderung, die sie dorthin gebracht hat, mit ihrer Zeit und dem angegebenen Grund, etwa „Ersetzt durch Version 2“ bei einer Version, die eine neuere Freigabe außer Kraft gesetzt hat |
| Entscheidungen, Erste Entscheidung, Letzte Entscheidung | die Entscheidungen, die allein auf der Version beruhen, und die Tage, an denen die erste und die letzte getroffen wurden |
| Gehalten für Modelle | wie viele davon gehalten wurden, weil die Modelle des Unternehmens noch kein Protokoll für die Trefferquoten-Schwelle hatten (`gate_not_met_for_models`, [Modellschritte](model-steps.md#automatische-ausführung)) |

Der Verlauf kommt aus dem Versionsprotokoll der Regel, das jede Änderung von Zustand und Modus mit dem angegebenen Grund festhält, wer sie vorgenommen hat und wann ([Datenmodell](data-model.md#zustände-und-modi)). Das Protokoll schreibt einen Zustand oder Modus in der Sprache dessen, der ihn geändert hat; die Auswertung liest die Wörter des Englischen, der Sprache der Site und des Lesers sowie der Sprachen der Menschen, die die Regeln geändert haben, zurück in den Zustand oder Modus. Eine Entscheidung, die auf mehreren Regeln beruht, zählt für keine von ihnen.

## Regelblatt

Das Regelblatt ist das Druckformat Regelblatt an Regel. Ein Mensch druckt es oder speichert es aus der Druckansicht als PDF und legt es zur Dokumentation des Verfahrens ab. Es ist für A4 ohne das Design des Desks gesetzt und lädt nichts von außen. Wer eine Regel drucken darf, darf ihr Regelblatt drucken; die Methode `automatisierungsbote.reports.rule_sheet(rule)` gibt denselben Inhalt jedem, der die Regel lesen darf.

Das Blatt enthält, in der Sprache des Lesers:

- Titel, Schlüssel, Version, Unternehmen, Zustand, Modus und Inhalts-Hash;
- **was sie auslöst**: den Dokumententyp und das Ereignis ihres Auslösers;
- **die Bedingungen in Worten**, Gruppe für Gruppe: jede Zeile als Satz mit der Beschriftung des Fakts, der Wendung ihres Vergleichs und den Werten, wie sie in der Tabelle der Bedingungen stehen, einen Wert, den der Fakt anbietet, mit seiner Bezeichnung, etwa: Richtung (Eingang oder Ausgang) ist „Ausgang“ und Beschreibung passt auf das Muster „kontoführung|entgelt“; die Zeilen einer Gruppe müssen alle zutreffen, und eine der Gruppen muss zutreffen;
- **was sie tut**: die Aktion, was sie allgemein erzeugt, wo ihr Paket es sagt (etwa die Bankbuchung einer Gebühr mit Soll und Haben), und jeden Parameter, den die Aktion erklärt, mit seiner Beschriftung und seinem Wert; die übrigen Parameter als JSON;
- **die Prüfungen**, die für die Aktion gelten, und die, die die Regel hinzufügt, mit ihren Titeln;
- **den Modellschritt**, wo die Regel einen hat: die Vorlage, ihre Version, den Namen ihrer Antwort, die Fakten, die sie sendet, die Antworten, die sie zulässt, und den Text ihrer Frage mit jedem Fakt als Platzhalter, wo die Vorlage einen erzeugt;
- **den Verlauf** der Version: ihr Anlegen, ihre Freigabe und jede Änderung von Modus und Zustand mit ihrem Grund;
- **die Versionen des Schlüssels**, mit ihren Zuständen, Modi und gekürzten Hashes;
- die Zeit, zu der es gedruckt wurde, und von wem.

## Nutzung der Modelle

`automatisierungsbote.reports.model_use(company, from_date, to_date)` liefert jedem, der die Entscheidungen des Unternehmens lesen darf, die Nutzung der Modelle durch die Entscheidungen eines Zeitraums von Tagen (standardmäßig der vorige und der laufende Monat), aus den Lesungen, die jede Entscheidung festgehalten hat ([Modellschritte](model-steps.md#was-festgehalten-wird)), eine Zeile je Tag der Entscheidung, Regelschlüssel, Version und Modell:

| Spalte | Definition |
|---|---|
| Entscheidungen | die Entscheidungen des Tages und der Regelversion, die das Modell gefragt haben |
| Anfragen | die Lesungen, die das Modell gefragt wurde, im Modellschritt und in der Frage, die ihm folgt; eine Lesung, die aus einem früheren Aufruf wieder gelesen wurde, hat nichts gefragt und zählt nicht |
| Anfragen ohne Tokens | die Anfragen, deren Anbieter keine Tokens meldete |
| Gescheiterte Anfragen (`requests_failed`) | die Anfragen, die keine gültige Antwort gaben, ob der Fall die Antwort brauchte oder nicht |
| Tokens der Anfrage, Tokens der Antwort | die Tokens der Anfragen und der Antworten, wie die Anbieter sie meldeten, addiert; leer, wo keiner welche meldete, nie geschätzt |
| Sekunden | wie lange die Anfragen dauerten |

Die Zahlen berechnet `records.reports.model_use`. Es liest höchstens 10.000 Entscheidungen und sagt, wenn es mehr gab.

## Grenzen und leere Auswertungen

Eine Auswertung liest in einem Lauf höchstens 10.000 Entscheidungen, Regeln oder Teile von Umbuchungen. Darüber hinaus zeigt sie die ersten in ihrer eigenen Reihenfolge und sagt in ihrer Meldung und in einer ersten Zeile, dass sie abgeschnitten ist; die Summen einer abgeschnittenen Auswertung sind nicht die des Zeitraums, grenzen Sie also die Filter ein. In Geldtransit offen sind der Saldo im Hauptbuch und das von Hand Gebuchte immer genaue Summen der Datenbank; die Grenze gilt nur für die Teile, die neuesten zuerst. Eine Auswertung ohne etwas zu zeigen ist leer.

## Für die Verfahrensdokumentation

Die deutschen Buchführungsregeln (GoBD) verlangen, dass ein Verfahren, das automatisch bucht, dokumentiert ist, dass seine Regeln versioniert sind, dass sich jede automatische Buchung auf die Regel und Version zurückführen lässt, aus der sie stammt, und dass seine Ergebnisse geprüft werden. Mit dieser App legt ein Unternehmen ab:

- **das Regelverzeichnis**, als Liste jeder Regelversion mit ihrem Hash, ihrer Freigabe und ihrem Ende;
- **ein Regelblatt jeder freigegebenen Version**, abgelegt, wenn sie freigegeben wird, und erneut, wenn sich ihr Modus ändert;
- **die Monatsliste der automatischen Buchungen** (Automatische Buchungen je Monat mit Buchungen auflisten), jeden Monat durchgesehen, und Geldtransit offen zu jedem Monatsende.

Was die eigene Pflicht des Unternehmens bleibt: die Dokumentation des Verfahrens als Ganzes (sein Zweck, wer verantwortlich ist, die Einstellungen und Rollen, die internen Kontrollen und wie eine Prüfung abläuft), das Aufbewahren der Prüfungen und ihrer Ergebnisse, die Aufbewahrung der abgelegten Unterlagen und der Bücher und die Entscheidung, welche Regeln automatisch buchen dürfen. Die Auswertungen zeigen, was die App festgehalten hat; sie urteilen nicht darüber, ob eine Buchung richtig ist.
