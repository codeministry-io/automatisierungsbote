<!-- translated from docs/en/rules.md sha256 7fe508331b2e76a31ef7c46973fa5f6dfe440ddb5dbf4ad32aaf6c6c786bebfa -->
# Regelmodell

[English](../en/rules.md)

Diese Seite beschreibt, wie der Kern eine Regel abbildet, auswertet und das Ergebnis festhält. All das ist reines Python in `automatisierungsbote/core/` und durch die Tests ohne Bench abgedeckt. Wie eine Site Regeln und Entscheidungen speichert, beschreibt [Datenmodell](data-model.md), und wie die Engine damit Dokumente auswertet, [Engine](engine.md).

## Fakten

Ein Fakt ist, was über einen Fall bekannt ist, etwa der Betrag oder die IBAN der Gegenseite einer Banktransaktion. Eine Faktenquelle eines Pakets erklärt ihre Fakten mit Schlüssel, Typ und Bezeichnung und liefert sie nach Schlüssel. Der Typ stammt aus einer festen Menge:

| Typ | Wert | Verglichen |
|---|---|---|
| Text (`text`) | eine Zeichenkette | ohne Rücksicht auf Groß- und Kleinschreibung, jede Folge von Leerraum als ein Leerzeichen |
| Code (`code`) | eine Zeichenkette, etwa eine IBAN oder eine Referenz | ohne Rücksicht auf Groß- und Kleinschreibung und ohne jeden Leerraum |
| Zahl (`number`) | ein `Decimal` oder ein `int` | nach ihrem exakten Wert; ein Float ist nie eine Zahl |
| Datum (`date`) | ein `datetime.date`, kein Datetime | nach dem Tag |
| Wahrheitswert (`boolean`) | `True` oder `False` | wie er ist |

Eine Faktenquelle lässt einen Fakt weg, für den sie nicht einstehen kann: Ein Feld, das die Quelle vielleicht nicht füllt, wird weggelassen, wenn es leer ist. `None` liefert sie nur, wenn sie weiß, dass der Wert leer ist; eine Regel, die einen solchen Fakt prüft, ist dann falsch statt unbekannt, wartet also weder als Kandidat noch schickt sie den Fall zu einem Menschen.

## Bedingungen

Die Bedingungen einer Regel sind Gruppen von Zeilen. Die Zeilen einer Gruppe sind mit UND verbunden, die Gruppen mit ODER. Eine Zeile prüft einen Fakt mit einem Operator und einem Wert:

| Operator | Wert | Typen |
|---|---|---|
| `equals` | ein Wert | alle |
| `not_equals` | ein Wert; wahr nur für einen bekannten Wert, der sich unterscheidet, nie für einen, der bekannt leer ist | Text, Code, Zahl, Datum |
| `in` | eine Liste von Werten | Text, Code, Zahl, Datum |
| `not_in` | eine Liste von Werten; wahr nur für einen bekannten Wert, der keiner von ihnen ist, nie für einen, der bekannt leer ist | Text, Code, Zahl, Datum |
| `starts_with`, `ends_with`, `contains` | eine Zeichenkette | Text, Code |
| `regex` | ein Muster der sicheren Teilmenge | Text, Code |
| `between` | der kleinste und der größte Wert, beide eingeschlossen | Zahl, Datum |
| `greater_than`, `less_than` | ein Wert, echt größer oder kleiner | Zahl, Datum |
| `is_set`, `is_not_set` | keiner | alle |

Bedingungen werden gegen die Typen der Fakten übersetzt, die die Faktenquellen für den Auslöser der Regel erklären. Ein Fakt, den der Auslöser nicht erklärt, ein Operator, der nicht zum Typ passt, oder ein Wert, der nicht zum Operator passt, ist ein Fehler bei der Freigabe der Regel, nie bei der Auswertung eines Falls. Die Auswertung übersetzter Bedingungen wirft nie einen Fehler, gleich was die Fakten eines Falls enthalten.

## Muster

Eine Zeile mit `regex` nutzt eine sichere Teilmenge regulärer Ausdrücke (`core/pattern.py`), die in einer Zeit linear zur Länge des Textes prüft, so dass kein Muster die Auswertung anhalten kann:

- einzelne Zeichen, `.`, `\d \D \w \W \s \S` und Klassen wie `[a-z0-9_]` oder `[^0-9]`;
- `*`, `+`, `?`, `{n}`, `{n,}` und `{n,m}` nach einem Zeichen, `.` oder einer Klasse, mit n und m höchstens 50;
- `^` am Anfang und `$` am Ende einer Alternative und `|` zwischen Alternativen.

Gruppen, Rückverweise, Vorausschau und Rückschau, genügsame oder besitzergreifende Quantoren und Schalter werden beim Übersetzen der Regel zurückgewiesen. Ein Muster hat höchstens 200 Zeichen und höchstens 400 Schritte, wenn seine Wiederholungen ausgeschrieben sind. Ein Muster sucht überall im Text, wenn es nicht verankert ist, und achtet nicht auf Groß- und Kleinschreibung. Ein Text mit mehr als 10.000 Zeichen wird nicht durchsucht; die Zeile ist dann unbekannt.

## Drei Werte

Eine Zeile ist wahr, falsch oder unbekannt:

- Eine Zeile ist **unbekannt**, wenn ihr Fakt in den Fakten des Falls fehlt, wenn der Wert nicht den Typ des Fakts hat, wenn ein Text- oder Code-Fakt eine leere Zeichenkette ist oder wenn ein Text zu lang ist, um von einem Muster durchsucht zu werden. Unbekannt wird nie als „nicht gesetzt“ gelesen: `is_not_set` auf einem fehlenden Fakt ist unbekannt, nicht wahr.
- Eine Zeile ist nur dann **nicht gesetzt**, wenn die Faktenquelle `None` geliefert hat: Dann ist `is_set` falsch, `is_not_set` wahr und jeder andere Operator falsch.
- Sonst entscheidet der Operator zwischen wahr und falsch.

Gruppen und Bedingungen verbinden die Zeilen:

- Eine Gruppe ist falsch, wenn eine ihrer Zeilen falsch ist, sonst unbekannt, wenn eine unbekannt ist, sonst wahr.
- Die Bedingungen sind wahr, wenn eine Gruppe wahr ist, sonst unbekannt, wenn eine Gruppe unbekannt ist, sonst falsch.

Ein fehlender Fakt macht eine positive Bedingung daher nie wahr. Mehr zu wissen dreht ein wahres oder falsches Ergebnis nie in sein Gegenteil; es kann nur ein unbekanntes Ergebnis wahr oder falsch machen.

Unbekannte Bedingungen sind **gestützt**, wenn eine ihrer unbekannten Gruppen mehr wahre als unbekannte Zeilen hat: Von dem, was diese Gruppe prüft, ist mehr als zutreffend bekannt, als fehlt. Eine Gruppe aus einer Zeile ist nie gestützt, und ebenso wenig eine Gruppe, die nur so viel erfüllt, wie ihr fehlt, etwa eine Richtung, die für jede zweite Zeile wahr ist, neben dem unbekannten Fakt, der den Fall erkennen lässt.

## Regelversionen

Eine Regel hat einen festen Schlüssel wie `bank.fees`, den sie über Änderungen hinweg behält, und eine Version ab 1. Ihr Inhalt ist, was sie tut: der Auslöser, die Bedingungen, die Aktion und ihre Parameter, die Prüfungen, die sie zu denen der Aktion hinzufügt, und der Modellschritt, wenn sie einen hat. Ein Modellschritt nennt eine Prompt-Vorlage, deren Version und den Namen, den seine Antwort annimmt.

- Der Inhalt hat eine kanonische JSON-Form: Schlüssel sortiert, kein Leerraum, ein `Decimal` als sein exakter Wert ohne nachgestellte Nullen, Daten gekennzeichnet, Floats zurückgewiesen. Die Reihenfolge der Zeilen und Gruppen bleibt erhalten, weil sie das ist, was der Mensch geschrieben hat; die Reihenfolge der hinzugefügten Prüfungen nicht, weil sie alle bestehen müssen.
- Der **Hash** einer Regel ist der SHA-256 dieser Form. Er ist für denselben Inhalt derselbe, gleich in welcher Reihenfolge die Schlüssel der Parameter stehen.
- Eine Änderung des Inhalts ist eine **neue Version**: Eine Änderung behält den Schlüssel und bekommt die nächste Version. Eine Änderung des Zustands oder des Modus ist keine neue Version, weil keiner von beiden zum Inhalt gehört.
- Jedes Problem von Bedingungen und einer Regel gegen das Register trägt neben seiner englischen Meldung einen einfachen Code und das, worum es geht, so dass die Benutzeroberfläche es in der Sprache des Benutzers formuliert.
- Vor der Freigabe wird eine Regel gegen das Register geprüft: Ihr Auslöser, ihre Aktion, ihre Prüfungen und ihre Prompt-Vorlage müssen erklärt sein, jede Prüfung muss für die Aktion gelten, die Vorlage muss die Version haben, die die Regel nennt, darf nur Fakten senden, die der Auslöser erklärt, und muss eine Antwort festlegen, eine Auswahl aus einem Parameter muss den Parameter als Liste von Werten finden, die Antwort darf keinen Namen eines Fakts erhalten, den der Auslöser erklärt, und die Bedingungen müssen sich übersetzen lassen, wobei sie die Fakten prüfen dürfen, die die Antwort hinzufügt ([Modellschritte](model-steps.md)).

## Parameter

Die Parameter einer Regel sind ein JSON-Objekt, das ihre Aktion liest; Zahlen werden exakt gelesen, eine Zahl mit Nachkommastellen als `Decimal`. Eine Aktion erklärt die Parameter, die sie nimmt, jeden als `Parameter` mit seinem Schlüssel, seinem Typ, einer englischen Beschriftung und Hilfe, bei einem Text den Platzhaltern, die er verwenden darf, und bei einem Verweis oder Verweisen dem Dokumenttyp und den Filtern der Dokumente, die er nennt ([Architektur](architecture.md#das-register)). Der Typ sagt, wie das Formular einer Regel ihn bearbeitet:

| Typ | Feld | Gespeichert als |
|---|---|---|
| `check` | ein Ankreuzfeld | `true`; nicht angekreuzt fehlt der Parameter |
| `number` | ein Feld, das exakt gelesen wird: Ziffern mit höchstens einem Dezimalpunkt oder Dezimalkomma, ohne Tausendertrennzeichen | ohne Nachkommastellen geschrieben eine ganze Zahl, mit Nachkommastellen ein `Decimal` |
| `lines` | ein Text mit einem Eintrag je Zeile | eine Liste von Zeichenketten, ohne leere Zeilen |
| `text` | ein Text; mit Platzhaltern muss jedes `{name}` einer von ihnen sein, und keine andere geschweifte Klammer darf vorkommen | eine Zeichenkette |
| `link` | ein Verknüpfungsfeld, das die Dokumente des Dokumenttyps des Parameters anbietet, die seine Filter zulassen | der Name des Dokuments, eine Zeichenkette |
| `links` | eine Liste, aus der mehrere solche Dokumente gewählt werden | eine Liste ihrer Namen, jeder einmal |

Ein Text kann stattdessen die Fakten des Auslösers seiner Regel als Platzhalter verwenden (`trigger_facts`) oder einen solchen Fakt nennen, dessen Werte Dokumente eines Typs sind (`fact_document_type`), etwa die Datei (File) eines Falls. Die Fakten sind erst mit der Regel bekannt; das Speichern der Regel prüft sie deshalb gegen die Fakten, die ihr Auslöser erklärt, und lehnt einen Platzhalter ab, der kein solcher Fakt ist, einen Fakt, den der Auslöser nicht hat, und einen, der mit einem anderen Dokumenttyp erklärt ist.

### Verweis-Parameter

Ein Verweis-Parameter nennt ein Dokument, etwa ein Konto, einen Lieferanten oder einen Mitarbeiter; `links` nennt mehrere. Er erklärt den Dokumenttyp und Filter, jeden mit einem Feld des Dokumenttyps, einem Vergleich (`=`, `!=`, `in`, `not in`), dem Wert, mit dem verglichen wird, und in Worten, was der Parameter nimmt, etwa „Konten, die keine Gruppe sind“. Der Wert darf das Unternehmen der Regel sein (`RULE_COMPANY`), sodass ein Parameter nur die Konten oder Mitarbeiter dieses Unternehmens nimmt. Ein Dokument, dessen Typ das Feld Deaktiviert hat, passt nur, solange es aktiviert ist.

Der Dialog bietet nur die Dokumente an, die passen, mit dem Unternehmen der Regel eingesetzt, und sucht sie mit den Berechtigungen der Person: Wer den Dokumenttyp nicht lesen darf, etwa ein Manager ohne eine Rolle der Buchhaltung bei einem Konto, sieht stattdessen einen Satz, der die Rollen nennt, die ihn lesen dürfen, und der Wert bleibt, wie er ist. Ob ein Dokument passt, wird bei jedem Speichern der Regel, bei ihrer Freigabe und vor dem Ausführen ihrer Aktion erneut geprüft, durch die Engine oder durch einen Menschen mit Bestätigen oder Ändern: Ein Dokument, das es unter genau dem gespeicherten Namen nicht gibt, das deaktiviert ist oder einen Filter nicht erfüllt, wird mit einem Satz zurückgewiesen, der den Parameter, das Dokument und das Problem nennt, bei einem Filter, was der Parameter nimmt. Geschieht das beim Ausführen, wird nichts ausgeführt; die Engine lässt die Entscheidung als Vorschlag stehen, mit dem Satz als Grund der fehlgeschlagenen Ausführung. Eine Änderung von Zustand oder Modus einer freigegebenen Regel fragt die Dokumente nicht erneut.

Das Formular der Regel, das Regelblatt und ein Vorschlag, dessen Aktion das Dokument zeigt (`Parameter.reference`), nennen ein Dokument mit seinem Titel neben seinem Namen, wo sein Dokumenttyp einen Titel hat, etwa einen Mitarbeiter als `Erika Example (HR-EMP-00001)`, und nur, soweit der Leser es lesen darf.

Das Formular zeigt die Parameter als Tabelle ihrer Beschriftungen und Werte. Bei einem Entwurf öffnet **Parameter bearbeiten** einen Dialog mit einem Feld für jeden Parameter, den die Aktion erklärt, und unter Weitere Parameter einem JSON-Objekt mit allem anderen, was die Parameter enthalten, auch einem Wert, den ein Feld verändern würde, etwa einer Zahl, die als Zeichenkette geschrieben ist; so geht nichts verloren, was von Hand geschrieben wurde. Übernehmen fragt den Server nach dem Text des Feldes und setzt das Feld, oder es zeigt die Probleme in der Sprache des Benutzers und ändert nichts; die Regel wird wie gewohnt gespeichert und wie immer geprüft. Eine Aktion darf Werte für ihre Verweis-Parameter vorschlagen (`Action.suggest_parameters`, aus dem Unternehmen und den Bedingungen, wie das Formular sie hält, etwa die Konten der Regel des Finanzamts): Der Dialog wählt den ersten Vorschlag eines leeren Verweises vor, listet die anderen darunter, jeden mit Begründung, und sagt oben, dass die markierten Felder zu prüfende Vorschläge sind; ein Verweis, der einen Wert enthält, behält ihn. Die Methode ist `automatisierungsbote.rules.parameter_suggestions(action, company, conditions)`, für jeden, der Regeln des Unternehmens schreiben oder anlegen darf; sie speichert nichts. Eine freigegebene Regel zeigt nur die Tabelle. **Als JSON anzeigen** zeigt das Feld selbst.

Der Text, den das Formular schreibt, ist das JSON, das ein Mensch schreiben würde: Schlüssel sortiert, zwei Leerzeichen Einrückung, ein Eintrag je Zeile, Zeichen, wie sie sind, ein leeres Feld weggelassen. Er liest sich als dieselben Parameter zurück, sodass eine Regel, die unverändert durch das Formular geht, ihren Hash behält; nur ein Ankreuzfeld, das als nicht angekreuzt gespeichert ist, fällt weg. Die Methoden sind `automatisierungsbote.rules.parameter_form(action, parameters, company)` und `parameters_from_form(action, values, other, company)` (POST); keine von ihnen speichert etwas. Das Unternehmen ist das der Regel, für die Filter der Verweise.

## Eine Regel aus einer Entscheidung

Eine Entscheidung, auf die keine Regel zutraf, ist der Ort, an dem eine Regel beginnt. Auf einer solchen Entscheidung, auf einer, zu deren Dokument ein Mensch von Hand einen Beleg gebucht hat, und auf einer einer Regel, deren Aktion ein Rückfall ist, etwa ein Vorschlag aus der Historie, öffnet der Manager mit **Regel daraus anlegen** einen neuen Entwurf einer Regel des Unternehmens der Entscheidung. Nichts wird gespeichert, bis der Manager den Entwurf speichert, und nichts wird freigegeben. Der Entwurf ist aus den Fakten vorbelegt, die die Entscheidung gespeichert hat:

- der Auslöser der Entscheidung und der Modus Schatten;
- Bedingungen mit Gleichheit auf den Fakten, die den Fall erkennen und für ihn bekannt sind, wie das Paket sie für seinen Auslöser erklärt (`Identity`): bei einer Bankzeile die Richtung und der Parteityp der Gegenseite, und die Partei, deren Bankkonto die IBAN oder Kontonummer der Gegenseite trägt ([Die Partei der Gegenseite](accounting.md#die-partei-der-gegenseite)), sonst die IBAN der Gegenseite, sonst ihre Gläubiger-ID, sonst die Mandatsreferenz, sonst ihr Name. Eine Regel, die die Partei prüft, gilt weiter, wenn sich die IBAN der Partei ändert. Betrag, Datum und eine Referenz, die sich je Dokument ändert, sind nie eine Bedingung. Der Text der Zeile wird nur in einem Hinweis über dem Formular genannt, damit der Manager entscheidet, ob Wörter daraus jeden solchen Fall erkennen;
- die Aktion, deren Form der Beleg hat, den ein Mensch zu dem Dokument gebucht hat, wie der Vergleicher des Pakets es sagt; beim Buchhaltungspaket legt eine Zahlung an die Partei, die die Stammdaten für das Konto der Zeile nennen, `bank.party_payment` nahe, jede andere Zahlung gegen eine Rechnung `bank.invoice_payment`, eine Bankbuchung zwischen dem Bankkonto und nur den Geldtransit-, Gebühren-, Zins- oder Verbindlichkeitskonten der Einstellungen die Aktion, die sie bucht, eine Bankbuchung zwischen dem Bankkonto und einem anderen Konto ohne Partei `bank.account_posting` auf dieses Konto, in der Richtung der Zeile, es sei denn, das Konto passt nicht zum Parameter der Aktion, und eine zwischen dem Bankkonto und zwei oder mehr anderen Konten ohne Partei `bank.tax_payment`, dessen Konten die Person dann wählt. Sonst bleibt die Aktion leer, und der Hinweis sagt es. Die Parameter bleiben leer, bis auf die, die der Beleg nahelegt (`registry.Suggestion`), etwa dieses Konto; ein Hinweis bittet den Menschen, sie zu prüfen und den Rest auszufüllen, etwa den Höchstbetrag;
- ein Schlüssel aus dem ersten Teil des Namens des Auslösers, einem lesbaren Teil des Namens der Gegenseite, sonst der Aktion, und dem Kürzel des Unternehmens, etwa `bank.example_customer_gmbh.ext`, mit einer Nummer, wenn der Schlüssel vergeben ist; der Manager kann ihn ändern. Der Titel bleibt leer.

Die Vorbelegung berechnet eine reine Funktion über den gespeicherten Fakten (`records.drafts.draft_rule`). Die freigegebene Methode `automatisierungsbote.decisions.rule_draft(decision)` liest sie für den Manager, der die Entscheidung lesen und Regeln ihres Unternehmens schreiben darf, und ändert nichts.

## Zustände und Modi

Eine Regelversion hat einen Zustand und einen Modus. Der Zustand sagt, ob sie überhaupt teilnimmt; der Modus sagt, wie weit sie gehen darf. Die Rollen sind hier Namen und werden anderswo gegen die Person geprüft: `Automatisierungsbote Manager` ist der Verwalter, und `Automatisierungsbote` ist der handelnde Benutzer der Engine.

| Wechsel | Von | Nach | Wer | Grund |
|---|---|---|---|---|
| freigeben (`release`) | Entwurf | freigegeben | Verwalter | nicht nötig |
| verwerfen (`discard`) | Entwurf | stillgelegt | Verwalter | nicht nötig |
| aussetzen (`suspend`) | freigegeben | ausgesetzt | Verwalter oder Engine | nötig |
| fortsetzen (`resume`) | ausgesetzt | freigegeben | Verwalter | nötig |
| stilllegen (`retire`) | freigegeben oder ausgesetzt | stillgelegt | Verwalter | nötig |

Eine stillgelegte Version kommt nie zurück. Die Engine darf nur aussetzen, nach einem Rückgängigmachen, das die Regel als falsch benennt.

Die Modi, vom geringsten zum stärksten, sind aus, Schatten, Vorschlag und automatisch. Der Verwalter darf den Modus einer Version im Entwurf, freigegeben oder ausgesetzt ändern, immer mit Grund, von jedem Modus in jeden anderen mit einer Ausnahme: Automatisch erreicht eine Version nur aus dem Schattenmodus, nur wenn die Trefferquoten-Schwelle für sie bestanden ist, und nie als Entwurf. Eine Version, deren Aktion ein Rückfall ist (siehe [Ergebnisse](#ergebnisse)), erreicht automatisch nie: Die Änderung wird abgelehnt, ebenso die Freigabe einer solchen Version im Modus automatisch, mit einem Satz, der Vorschlag und Schatten als ihre Modi nennt, und Modus ändern bietet für sie Automatisch nicht an, sagt aber unter der Auswahl, warum. Eine Version, deren Aktion nichts bucht, erreicht automatisch aus dem Schattenmodus ohne die Schwelle ([Trefferquoten-Schwelle](#trefferquoten-schwelle)).

Der Modus gehört nicht zum Inhalt, aber er entscheidet, was die Entscheidungen auf der Version sind. Ein Wechsel des Modus einer freigegebenen Version lässt darum ihre Entscheidungen, die noch warten, also nicht ausgeführt und von keiner Person bearbeitet sind, zu Dokumenten, die innerhalb der letzten 60 Tage zum ersten Mal ausgewertet wurden, im neuen Modus im Hintergrund erneut auswerten; ausgeführte Entscheidungen werden nie angerührt ([Engine](engine.md#nach-einem-wechsel-des-modus)).

## Ergebnisse

Für einen Fall wertet die Engine jede Regel des Auslösers aus und gibt die Ergebnisse an `derive_outcome`, zusammen mit dem Hauptschalter des Unternehmens, der sagt, ob automatisches Ausführen überhaupt erlaubt ist. Nur freigegebene Regeln, die nicht aus sind, nehmen teil.

- **sicher** (`certain`): Genau eine Regel trifft auf bekannten Fakten zu, jede Prüfung ist bestanden, und ihr Modellschritt, wenn sie einen hat, hat eine gültige Antwort gegeben.
- **Vorschlag** (`proposal`): Eine Regel trifft zu, aber eine Prüfung ist nicht bestanden, ein Fakt, den sie liest, ist unbekannt, ihr Modellschritt hat keine gültige Antwort gegeben, oder mehrere Regeln treffen zu; oder ihr Modus oder der Hauptschalter begrenzt sie.
- **Kandidat** (`candidate`): Keine Regel trifft auf bekannten Fakten zu, aber mindestens eine könnte: Ihre Bedingungen sind unbekannt und durch das Bekannte gestützt, sie sind nur in den Fakten unbekannt, die ihr Modellschritt beantwortet, oder ein Fakt, den sie lesen, ist unbekannt, weil seine Faktenquelle fehlgeschlagen ist.
- **keine** (`none`): Keine Regel trifft zu, und keine ist Kandidat.

Eine Regel, deren Bedingungen unbekannt und nicht gestützt sind, ist kein Kandidat: Zu wenig von dem, was sie prüft, ist als zutreffend bekannt, so dass der Fall für diese Regel keinen Blick lohnt, sondern nur ein Fakt fehlt, den ein anderer Fall braucht. Trifft keine Regel zu, nennt die Entscheidung jede solche Regel mit den Fakten, die ihr fehlten (`rule_not_evaluated`); neben einer zutreffenden Regel wird sie nicht genannt, wie eine Regel, die zutreffen könnte, nie genannt wurde. Für eine Regel mit Modellschritt ändert sich nichts: Sie wird gefragt wie bisher, und wenn ihre Bedingungen nur prüfen, was die Antwort hinzufügt, bleibt sie ohne Antwort ein Kandidat.

Eine Regel mit Modellschritt tritt hinter jede zutreffende Regel ohne Modellschritt zurück: Sie nimmt dann nicht teil, und der Grund `model_step_yields` nennt sie. Eine Regel, die als Gegenprobe erklärt ist, tritt nicht zurück, wenn die deterministischen Regeln nur vorschlagen: Sie wird gefragt, den Vorschlag zu bestätigen ([Modellschritte](model-steps.md#gegenprobe-zu-einem-vorschlag)).

Ein Paket kann eine Aktion als Rückfall erklären (`Action.fallback`), etwa eine, die vorschlägt, was früher gebucht wurde. Eine Regel mit einer solchen Aktion tritt hinter jede Regel mit einer anderen Aktion zurück, die zutrifft oder zutreffen könnte, eine ungültige Regel eingeschlossen: Sie nimmt dann nicht teil, und der Grund `fallback_yields` nennt sie. Nur wenn keine solche Regel teilnimmt, nimmt eine Rückfallregel teil, wie jede Regel; zwei zutreffende Rückfallregeln sind mehrere zutreffende Regeln, so dass ein Fall nie zwei Vorschläge bekommt. Eine Rückfallregel tritt nicht hinter eine Gegenprobe zurück. Eine Rückfallregel ist höchstens ein Vorschlag, in jedem Modus: Wo sie sicher wäre, ist sie ein Vorschlag mit dem Grund `fallback_proposal_only`, auch im Schattenmodus, und sie wird nie automatisch; nur eine Gegenprobe, die ihren Vorschlag bestätigt, hebt das auf, in ihrem eigenen Modus ([Modellschritte](model-steps.md#gegenprobe-zu-einem-vorschlag)). Eine Rückfallregel, die nicht zutrifft, wird nicht genannt, so dass ein Fall ohne zutreffende Rückfallregel genau so entschieden wird wie ohne sie.

Ein Rückfall kann seine Vorschau **ablehnen**, wenn er nichts vorzuschlagen hat (`Action.declines`), etwa der Vorschlag aus der Historie für eine Gegenseite ohne frühere Buchungen. Der Fall wird dann entschieden, als hätte die Regel nicht zugetroffen: Er behält weder Vorschau noch Prüfungen, endet als keine Regel trifft zu oder als Kandidat und wartet auf niemanden, sodass die Liste der Vorschläge, die Vorschläge der Bankbote-Schnittstelle und die Zahlen offener Vorschläge ihn auslassen. Die Entscheidung nennt die Regel mit `fallback_declined` und gibt danach den Grund der Aktion, den die Aktion erklärt (`Action.explain_decline`), sodass die Entscheidung sagt, warum nichts gefunden wurde. Ein Test, der fehlschlägt oder etwas anderes als einen Grund liefert, lehnt nichts ab. Der Vorschlag aus der Historie des Buchhaltungspakets ist ein Rückfall ([Paket Buchhaltung](accounting.md#vorschläge-aus-der-historie)).

Der wirksame Modus ist der Modus der zutreffenden Regel; eine Regel im Modus Schatten ist dafür keine zutreffende Regel: Sie ändert nie das Urteil, und ihr Ergebnis wird neben ihm festgehalten ([Was Schatten bedeutet](engine.md#was-schatten-bedeutet)), außer wo keine Regel in einem anderen Modus ein Ergebnis hat. Der Hauptschalter begrenzt automatisch auf Vorschlag, und ein Fall, der nicht sicher ist, wird auf Vorschlag begrenzt. Nur ein sicherer Fall im wirksamen Modus automatisch wird ausgeführt. Im Schattenmodus wird nichts ausgeführt oder als Vorschlag gezeigt, und die Klasse ist die, die die Regel aus sich heraus erreicht, ohne die Begrenzungen des automatischen Ausführens: den Hauptschalter und die Prüfungen, die ein Paket als solche erklärt, die nur entscheiden, ob ein Mensch bestätigt (`Check.confirmation_only`, etwa die Obergrenze eines Betrags). Eine solche Prüfung, die im Schattenmodus nicht besteht, lässt die Entscheidung sicher und wird mit `confirmation_needed` genannt, so dass Schattenentscheidungen messen, ob die Regel das richtige Ergebnis vorschlägt; in jedem anderen Modus macht sie wie jede nicht bestandene Prüfung einen Vorschlag, und nichts, was sie nicht besteht, wird ohne einen Menschen ausgeführt. Wer den Vorschlag bestätigt, bestätigt ihn trotz einer solchen Prüfung, während jede andere nicht bestandene Prüfung auch den Menschen ablehnt ([Betrieb](operation.md#was-ein-mensch-immer-bestätigen-kann-und-was-nie)). Jedes Urteil nennt seine Gründe mit Code.

## Entscheidungsdatensatz

Eine Entscheidung ist der unveränderliche Wert einer Auswertung eines Falls. Sie enthält den Gegenstand (Dokumenttyp und Name), die Generation der Auswertung, das Ergebnis, den wirksamen Modus und ob ausgeführt wird, die Regeln, auf denen sie beruht, mit Schlüssel, Version und Hash, die verwendeten Fakten, die Prüfergebnisse mit ihren Gründen, die Vorschau der Aktion und für einen Modellschritt den Aufruf, wie er geschah: Vorlage und Version, Modell, gesendete Fakten, Rohantwort, die Lesungen, ob die Antwort gültig war, die Dauer, die Art der Frage mit ihren erlaubten Antworten und den Grenzen des Aufrufs und die Fakten, die eine gültige Antwort hinzugefügt hat.

- Ihr kanonisches JSON wird gespeichert, und ihr SHA-256 kennzeichnet sie.
- Ihr Duplikatschlüssel `<Dokumenttyp>:<Name>:<Generation>` erlaubt eine Entscheidung je Gegenstand und Generation.
- Fakten, Vorschauen, die Einzelheiten der Gründe und der Modellaufruf können Personen und Konten nennen. Sie werden mit der Entscheidung gespeichert und nie protokolliert: `log_fields()` liefert nur Kennungen und Klassen, und die Darstellung einer Entscheidung zeigt dasselbe.

## Trefferquoten-Schwelle

Die Schwelle entscheidet, ob eine Regelversion vom Schatten- in den automatischen Modus wechseln darf. Sie liest einfache Datensätze von Schattenentscheidungen: den Gegenstand, zu dem sie gehören (Schlüssel und Hash der Regel und für einen Modellschritt die Vorlage, deren Version und die Menge der Modelle, jedes nach Titel und Modellkennung), die Zeit der Entscheidung, ob die Prüfungen bestanden sind und ob das, was die Regel getan hätte, mit dem übereinstimmt, was ein Mensch am Ende getan hat. Sie zählt nur Datensätze genau dieses Gegenstands, deren Prüfungen bestanden sind, abgesehen von den Prüfungen, die nur entscheiden, ob ein Mensch bestätigt, und die ein Mensch bearbeitet hat; eine Änderung der Regel, der Vorlage oder des Modells ist ein anderer Gegenstand und beginnt bei null. Zwei Regeln mit demselben Inhalt, etwa dieselbe Regel unter zwei Schlüsseln oder in zwei Unternehmen, teilen den Hash, nicht aber den Schlüssel, so dass jede ihre eigenen Belege braucht.

| Parameter | Deterministische Regel | Regel mit Modellschritt |
|---|---|---|
| Entscheidungen mindestens | 15 | 50 |
| Spanne von der ersten bis zur letzten Entscheidung mindestens | 1 Kalendermonat | 1 Kalendermonat |
| Übereinstimmung mindestens | 100 % | 98 % |
| keine Abweichung unter den letzten | – | 50 |

Die Parameter können als Argumente übergeben werden. Das Urteil nennt für jede nicht erfüllte Bedingung einen Grund, mit den Zahlen, auf denen es beruht.

Eine Aktion, die nichts bucht (`Action.posts=False`), etwa eine, die eine Datei an ein anderes System übergibt, wird nie verglichen: Es gibt keine Buchung, mit der die Arbeit eines Menschen übereinstimmen könnte, also könnte eine Regel mit ihr die Schwelle nie bestehen. Ihr Wechsel vom Schatten- in den automatischen Modus fragt die Schwelle deshalb nicht; der Verwalter nimmt ihn weiter vor, mit Grund, und die Regel handelt nur automatisch, solange das Unternehmen es erlaubt (Automatische Ausführung erlauben), wie jede Regel. Modus ändern sagt das unter der Auswahl. Eine Aktion bucht, solange sie nichts anderes sagt; von den Paketen der App bucht nur die Aktion des [Pakets Lieferung](delivery.md) nichts.

Zwei Erklärungen eines Parameters schützen eine solche Aktion. `Parameter.rule_only` behält seinen Wert der Regel vor: Ändern an einer Entscheidung kann ihn nicht für ein einzelnes Dokument ersetzen, und der Server lehnt es ab. `Parameter.untested`, für einen Parameter, der einen Fakt nennt, lehnt eine Regel ab, deren Bedingungen diesen Fakt prüfen, weil ein Dokument ohne ihn auf keine Regel passte und niemand es sähe; mit einer anderen Bedingung sagt der Vorschlag, was fehlt.
