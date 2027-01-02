<!-- translated from docs/en/data-model.md sha256 f2e8161e44949c2281720f5282900ea58666e8c1cd251a11198ac30cc4646177 -->
# Datenmodell

[English](../en/data-model.md)

Diese Seite beschreibt die DocTypes des Kerns: wofür jeder da ist, wer was mit ihm tun darf, wie eine Regelversion freigegeben und fortgeschrieben wird und was das Entscheidungsprotokoll festhält. Das Regelmodell dahinter beschreibt [Regelmodell](rules.md).

## Die DocTypes

| DocType | Deutsch | Art | Wofür |
|---|---|---|---|
| Automation Rule | Regel | buchbar, Änderungen protokolliert | Eine Version einer Regel. |
| Automation Rule Condition | Bedingung | Untertabelle von Automation Rule | Eine Zeile der Bedingungen einer Regel. |
| Automation Decision | Entscheidung | nur von der App geschrieben, Änderungen protokolliert | Das Protokoll einer Auswertung eines Dokuments. |
| Automation Decision Check | Prüfung | Untertabelle von Automation Decision | Das Ergebnis einer Prüfung einer Entscheidung. |
| Automation Company Settings | Automatisierungs-Einstellungen | eine je Unternehmen, Änderungen protokolliert | Ob und wie die Dokumente eines Unternehmens ausgewertet werden und in wessen Namen die App handelt. |

Die DocTypes gehören zum Modul Automatisierungsbote und sind in seiner Seitenleiste und seinem Arbeitsbereich verlinkt. Die App fügt keinem DocType von Frappe oder ERPNext ein Feld hinzu.

## Automation Rule

Ein Regeldokument ist eine Version einer Regel, benannt nach Schlüssel und Version, etwa `bank.fees-v2`.

| Feld | Bedeutung |
|---|---|
| Regelschlüssel | der feste Schlüssel, ein einfacher Name wie `bank.fees`; einmal gesetzt und von jeder Version behalten |
| Version | die Version, ab 1; von der App gesetzt |
| Titel, Unternehmen | wie die Regel heißt und zu welchem Unternehmen sie gehört; das Unternehmen wird einmal gesetzt |
| Regelzustand | Entwurf, Freigegeben, Suspendiert oder Außer Kraft; nur über die Aktionen der Regel geändert |
| Regelmodus | aus, Schatten, Vorschlag oder Automatisch; beim Anlegen gewählt, danach nur über die Aktion Modus ändern geändert |
| Inhalts-Hash | der SHA-256 des kanonischen Inhalts |
| Begründung der letzten Änderung | die Begründung der letzten Änderung von Zustand oder Modus; nur von diesen Änderungen geschrieben |
| Auslöser | der Auslöser, den ein Paket erklärt, in Worten angeboten, etwa Wenn ein Dokument vom Typ Banktransaktion gebucht wird |
| Bedingungen | die Zeilen von Automation Rule Condition |
| Aktion, Parameter | die Aktion, die ein Paket erklärt, mit ihrem Titel und dem, was sie erzeugt, angeboten, und ihre Parameter als JSON-Objekt; Zahlen werden exakt gelesen; das Formular bearbeitet die Parameter, die die Aktion erklärt, einen Verweis durch die Wahl des Dokuments ([Regelmodell](rules.md#verweis-parameter)) |
| Zusätzliche Prüfungen | die Prüfungen, von denen die Regel abhängt, ein Name je Zeile; das Formular zeigt sie mit ihrem Titel und bietet sie unter Prüfungen wählen an. Eine genannte Prüfung kommt nicht hinzu, denn die Prüfungen der Aktion laufen in jedem Fall: Sie ist eine Absicherung, die verhindert, dass die Regel freigegeben wird oder weiterarbeitet, wenn es die Prüfung für ihre Aktion nicht mehr gibt |
| Prompt-Vorlage, Version der Vorlage, Antwort als | der Modellschritt, wenn die Regel einen hat: die Vorlage, ihre Version und der Name, den ihre Antwort erhält |

Der Inhalt einer Regel ist ihr Auslöser, ihre Bedingungen, ihre Aktion mit Parametern, ihre zusätzlichen Prüfungen und ihr Modellschritt. Der Hash deckt genau den Inhalt ab; Titel, Zustand und Modus gehören nicht dazu.

### Bedingungen

Eine Zeile der Bedingungen hat eine Gruppennummer, einen Fakt des Auslösers, einen Vergleich, einen Wert und einen zweiten Wert. Alle Zeilen einer Gruppe müssen zutreffen; eine der Gruppen muss zutreffen. Das Formular bietet die Fakten an, die der Auslöser erklärt, und zeigt jeden mit seiner Bezeichnung. **Bedingung hinzufügen** und **Bedingung bearbeiten** unter der Tabelle (letzteres für die eine angehakte Zeile) öffnen einen Dialog mit der Gruppe, dem Fakt mit seiner Bezeichnung, den Vergleichen, die zu seiner Art passen, und einem Eingabefeld für den Wert, das dem Fakt und dem Vergleich folgt: eine Auswahl für einen Fakt mit einer festen Menge von Werten, etwa die Richtung, mit übersetzten Werten; eine Verknüpfung für einen Fakt, der ein Dokument nennt, etwa das Bankkonto; ein Datumsfeld, ein Zahlenfeld oder Ja und Nein für einen Wahrheitswert; Kästchen zum Anhaken oder ein Wert je Zeile für ist einer von und ist keiner von; ein niedrigster und ein höchster Wert für zwischen; und kein Wert für ist gesetzt und ist nicht gesetzt. Die Vergleiche folgen der Art des Fakts: für einen Fakt mit einer festen Menge von Werten oder einen, der ein Dokument nennt, ist gleich, ist nicht, ist einer von, ist keiner von, ist gesetzt und ist nicht gesetzt; für einen Text die Vergleiche eines Textes; für eine Zahl oder ein Datum die geordneten; für einen Wahrheitswert ist gleich, ist gesetzt und ist nicht gesetzt. Eine gespeicherte Bedingung mit einem Vergleich, den der Dialog für ihren Fakt nicht mehr anbietet, behält ihn, zeigt ihn und wird ausgewertet wie bisher. Übernehmen schreibt die Zeile so, wie die Tabelle sie hält, und das Speichern prüft sie wie immer. Die Tabelle zeigt einen Wert, den der Fakt anbietet, mit seiner Bezeichnung, und eine Zeile lässt sich weiter direkt in die Tabelle tippen, wobei ein Test auf Vorhandensein ihren Wert leert.

**Aus den Zeilen wählen.** Für einen Fakt, den sein Paket als beobachtet erklärt, zeigt der Dialog unter dem Wert eines Vergleichs, der einen Wert oder einen Wert je Zeile nimmt, **Aus den Zeilen wählen**. Es listet die Werte des Fakts auf den letzten 5.000 gebuchten Dokumenten des Unternehmens der Regel, die der Auslöser auswertet, jedes so gelesen, wie die Engine es liest: höchstens 500 Werte, die häufigsten zuerst, jeder mit der Zahl seiner Zeilen, den Arten von Zeilen, auf denen er vorkam (bei einer Banktransaktion ihre Richtungen), dem Datum seiner letzten Zeile und, wo die Zeilen eine nennen, dem Namen der Gegenseite, wie die Zeilen ihn am häufigsten schreiben. Ein Wert der Bedingung, den die Zeilen nicht zeigen, steht als in der Bedingung, in den Zeilen nicht gesehen in der Liste. Eine Suche grenzt die Liste nach dem ein, was sie zeigt; ist einer von und ist keiner von haben Kästchen zum Anhaken, die übrigen Vergleiche eine Auswahl, und die Werte der Bedingung sind angehakt. **Übernehmen** schreibt den Wert: für ist einer von und ist keiner von die Werte der Bedingung, die angehakt bleiben, so wie sie getippt waren, dann die übrigen angehakten Werte; für die übrigen Vergleiche den einen gewählten. Der Wert lässt sich weiter von Hand tippen, und das Speichern prüft ihn wie immer.

Jeder Wert wird vollständig angeboten, gleich welcher Fakt: eine IBAN, eine Kontonummer, eine Gläubiger-ID oder ein Ereigniscode. Übernehmen schickt die angehakten Werte zurück; der Server liest die Zeilen erneut, nimmt die Werte, die er anbietet und die geschickt wurden, und gibt den Wert der Bedingung zurück, sodass ein Wert, den weder die Zeilen zeigen noch die Bedingung enthält, nichts nennt. Die Liste hat eine Suche, die auf jeden Teil eines Werts oder des dazu gezeigten Namens passt ([Paket Buchhaltung](accounting.md#fakten)).

Die Methoden sind `observed_values` und `apply_observed` (POST) von `automatisierungsbote.rules`. Sie antworten nur einer Person, die eine Regel des Unternehmens schreiben oder anlegen und die Dokumente des Auslösers des Unternehmens lesen darf, beides beurteilt an einem neuen Dokument des Unternehmens, sodass die Benutzerberechtigungen auf Unternehmen gelten, und lehnen jede andere ab, ohne das Unternehmen zu nennen; sie speichern nichts.

| Vergleich | Wert | Zweiter Wert |
|---|---|---|
| ist gleich, ist nicht, beginnt mit, endet mit, enthält, größer als, kleiner als | ein Wert | keiner |
| ist einer von, ist keiner von | ein Wert je Zeile | keiner |
| passt auf Muster | ein Muster der sicheren Teilmenge ([Regelmodell](rules.md#muster)) | keiner |
| zwischen | der niedrigste Wert | der höchste Wert |
| ist gesetzt, ist nicht gesetzt | keiner | keiner |

Ein Wert wird im Typ seines Fakts gelesen: eine Zahl mit Punkt oder Komma als Dezimaltrennzeichen, etwa `12.50` oder `12,50`, ohne Tausendertrennzeichen; ein Datum als `JJJJ-MM-TT`; ein Wahrheitswert als ja oder nein (auch yes oder no, true oder false, 1 oder 0); ein Text oder Code so, wie er geschrieben ist.

### Speichern, Freigeben und Fortschreiben

- **Beim Speichern eines Entwurfs** wird er gegen die Fakten geprüft, die sein Auslöser erklärt: ein Auslöser, den kein Paket erklärt, ein Fakt, den der Auslöser nicht hat, ein Vergleich, der nicht zum Typ des Fakts passt, oder ein Wert, der nicht passt, wird mit der Zeile zurückgewiesen, in der er steht. Ein Dokument, das ein Verweis-Parameter nennt, muss es geben, es muss aktiviert sein und die Filter seines Parameters erfüllen ([Regelmodell](rules.md#verweis-parameter)). Ein Entwurf darf noch ohne Bedingungen sein, und seine Aktion und Prüfungen werden noch nicht geprüft.
- **Freigeben** ist das Buchen des Entwurfs. Nur die Rolle Automatisierungsbote Manager darf es. Die Freigabe prüft die Regel gegen alles, was die Pakete erklären, so wie der Kern vor einer Freigabe: den Auslöser, die Aktion, die zusätzlichen Prüfungen und ob sie für die Aktion gelten, die Prompt-Vorlage in der Version, die die Regel nennt, mindestens eine Gruppe von Bedingungen und noch einmal die Dokumente, die ihre Verweis-Parameter nennen. Eine Regel mit Modellschritt wird nur freigegeben, wenn die Einstellungen ihres Unternehmens Modellschritte erlauben. Bei der Freigabe wird der Hash des Inhalts gespeichert, und der Zustand wird Freigegeben.
- **Eine freigegebene Version behält ihren Inhalt.** Nach der Freigabe kann sich kein Feld außer Zustand und Modus ändern, und diese beiden ändern sich nur über die Aktionen der Regel. Das gilt für das Formular, für REST, für `frappe.client.set_value` und für den Datenimport, und auch für den Administrator. Eine freigegebene Version kann weder storniert noch gelöscht werden; sie wird außer Kraft gesetzt.
- **Eine Änderung ist eine neue Version.** Die Aktion Neue Version legt einen Entwurf mit demselben Schlüssel, der nächsten Versionsnummer und dem Inhalt der Version an, von der sie ausgeht. Ihr Modus ist der dieser Version, außer Automatisch, das zu Schatten wird: Ein neuer Hash muss die Trefferquoten-Schwelle erneut passieren. Ein Schlüssel hat höchstens einen Entwurf zugleich. Wird die neue Version freigegeben, wird jede freigegebene oder ausgesetzte Version desselben Schlüssels in derselben Transaktion außer Kraft gesetzt, mit der Begründung „Ersetzt durch Version n“.
- **Ein Entwurf** kann geändert, gelöscht oder mit der Aktion Verwerfen verworfen werden, die ihn außer Kraft setzt.

### Zustände und Modi

Die Aktionen Aussetzen, Fortsetzen, Außer Kraft setzen und Verwerfen ändern den Zustand, Modus ändern ändert den Modus, so wie die Tabellen des Kerns es erlauben ([Regelmodell](rules.md#zustände-und-modi)). Jede fragt nach einer Begründung, außer Verwerfen. Die Begründung wird zusammen mit dem neuen Zustand oder Modus in das Feld Begründung der letzten Änderung geschrieben, so dass die Historie der Regel (ihr Versionsprotokoll) jede Änderung mit Begründung festhält, wer sie vorgenommen hat und wann; anders kann niemand das Feld ändern, und einen Eintrag der Historie kann nur der Administrator löschen. Die Begründung steht außerdem im Verlauf der Regel. Eine Regel wird nur aus Schatten automatisch, nur wenn sie freigegeben oder ausgesetzt ist und nur, wenn die Trefferquoten-Schwelle für sie passiert; die Aktion Trefferquoten-Schwelle zeigt das Urteil mit den Gründen für jede nicht erfüllte Bedingung.

## Automation Decision

Eine Entscheidung ist das Protokoll einer Auswertung eines Dokuments, so wie der Kern sie trifft ([Regelmodell](rules.md#entscheidungsdatensatz)), und dessen, was eine Person danach damit getan hat.

| Felder | Was sie festhalten |
|---|---|
| Dokumententyp, Dokument, Unternehmen, Auswertung | das Dokument, um das es geht, sein Unternehmen und die laufende Nummer der Auswertung |
| Herkunft | Regel, wenn die Regeln über die Engine entschieden haben; Person, wenn eine Person es von Hand erledigt und die App es festgehalten hat ([Entscheidungen von Hand](#entscheidungen-von-hand)) |
| Ergebnisklasse, Wirksamer Modus, Ausgeführt | die Klasse des Falls, der Modus, in dem er entschieden wurde, und ob seine Aktion ausgeführt wurde |
| Regel, Regelschlüssel, Version, Inhalts-Hash | die Regelversion, auf der die Entscheidung beruht, wenn sie auf genau einer beruht |
| Typ des erzeugten Dokuments, Erzeugtes Dokument | das Dokument, das die ausgeführte Aktion erzeugt hat |
| Verwendete Fakten, Prüfergebnisse, Vorschau, Begründungen | die Fakten, das Ergebnis jeder Prüfung mit Begründungscode und Detail, was die Aktion tun würde, und die Gründe des Ergebnisses |
| Prompt-Vorlage, Version der Vorlage, Modell, Antwort des Modells, Dauer in Millisekunden, Gesendete Fakten, Rohantwort | der Modellaufruf, bei einer Regel mit Modellschritt: die Vorlage und ihre Version, das Modell nach Titel und Modellkennung (mit einem zweiten Modell beide, mit ` + ` verbunden), ob die Antwort gültig war, die Dauer, die gesendeten Fakten und die Rohantwort, wie sie kam ([Modellschritte](model-steps.md#was-festgehalten-wird)). Die kanonische Form listet außerdem jede Lesung mit Modell, Dauer, Gültigkeit oder Grund, Rohantwort und Reparaturen, und das Formular zeigt sie als Tabelle |
| Bearbeitung, Bearbeitet von, Bearbeitet am, Eigene Werte, Begründung der Prüfung | ob eine Person die Entscheidung bestätigt, geändert oder abgelehnt hat, wer und wann, die Werte, die die Person gewählt hat, und die Begründung einer Ablehnung; bei einer Bestätigung oder Änderung, trotz welcher Prüfungen die Person bestätigt hat und was die Bestätigung angelegt hat, als JSON: `{"despite": [{"check", "code", "detail", "text"}], "remedied": [{"check", "doctype", "name"}]}`, wobei der Text der Satz ist, den die Person gelesen hat |
| Rückgängig gemacht von, Rückgängig gemacht am, Begründung der Rücknahme | wer eine ausgeführte Entscheidung zurückgenommen hat, wann und warum; bei einer Entscheidung von Hand, wer ihren Beleg dort rückgängig gemacht hat, wo er gebucht wurde |
| Übereinstimmung im Schattenbetrieb, Verglichen am, Grundlage des Vergleichs, Typ des verglichenen Dokuments, Verglichenes Dokument | für eine Entscheidung im Schattenbetrieb, ob das, was die Regel getan hätte, mit dem übereinstimmt, was getan wurde, wann das festgestellt wurde, auf welcher Grundlage und mit welchem Dokument verglichen; bei einer Entscheidung einer Aktion, die an einem Entwurf arbeitet, der Entwurf, auf den sie wartet, bis eine Person ihn einreicht, löscht oder storniert, und danach derselbe Vergleich ([Entwürfe](#entwürfe)) |
| Kanonische Form, Prüfsumme | die Entscheidung, wie der Kern sie getroffen hat, als kanonisches JSON mit jeder Regel, auf der sie beruht, und ihr SHA-256 |

Eine Entscheidung, die auf mehreren Regeln beruht, weil mehrere passen oder passen könnten, verlinkt keine davon; ihre kanonische Form hält jede mit Schlüssel, Version und Hash fest.

### Niemand kann das Entscheidungsprotokoll bearbeiten

Das Entscheidungsprotokoll hält fest, was die App entschieden hat und warum. Damit man sich darauf verlassen kann, schreibt es nur der eigene Code der App:

- Eine Entscheidung wird nur innerhalb einer Sperre der App angelegt und geändert. Jedes andere Anlegen oder Speichern wird zurückgewiesen, wer es auch versucht und wie: im Desk, über REST, mit `frappe.client.set_value` oder mit dem Datenimport, den Administrator und den System Manager eingeschlossen. Keine Rolle hat das Recht, eine Entscheidung anzulegen, zu schreiben oder zu löschen.
- Es gibt eine Entscheidung je Dokument und Auswertung. Ein eindeutiger Index der Datenbank sorgt dafür, so dass eine zweite Entscheidung für dieselbe Auswertung auch dann zurückgewiesen wird, wenn zwei Verbindungen sie im selben Moment schreiben.
- Eine Entscheidung wird nicht gelöscht, solange das Dokument, um das es geht, oder das Dokument, das sie erzeugt hat, existiert. Frappe wiederum weist das Löschen dieser Dokumente zurück, solange eine Entscheidung sie verlinkt.
- Die Änderungen, die die App an einer Entscheidung vornimmt, etwa die Bestätigung durch eine Person oder ein Rückgängigmachen, hält ihre Historie fest.
- Die kanonische Form und die Prüfsumme werden geschrieben, wenn die Entscheidung entsteht, und danach nie wieder, auch nicht von der App.

Wird die App entfernt, werden ihre Tabellen gelöscht, die Entscheidungen eingeschlossen; die Sperre steht dem nicht im Weg.

### Eine Entscheidung überprüfen

Die Schaltfläche Überprüfen einer Entscheidung, die jeder nutzen kann, der sie lesen darf, prüft die Entscheidung gegen ihre kanonische Form: Die Prüfsumme muss der SHA-256 der kanonischen Form sein, und jedes Feld, mit dem die Entscheidung entstanden ist (ihre Herkunft, ihr Dokument, ihre Auswertung, Ergebnisklasse, Modus, Regel, Fakten, Prüfungen, Vorschau, Begründungen und Modellaufruf), muss sagen, was die kanonische Form sagt. Jedes abweichende Feld wird genannt. Was später mit der Entscheidung geschah, etwa eine Ausführung, eine Bearbeitung, ein Rückgängigmachen oder ein Schattenvergleich, gehört nicht zur kanonischen Form und wird nicht dagegen geprüft.

### Schattenvergleich

Eine Entscheidung im Modus Schatten sagt, was die Regel getan hätte, ohne es zu tun. Ob das mit dem übereinstimmt, was stattdessen getan wurde, wird einmal an der Entscheidung festgehalten: Unbekannt, bis verglichen wurde, dann Übereinstimmend oder Abweichend, mit der Zeit, einem Begründungscode als Grundlage des Vergleichs und dem Dokument, mit dem verglichen wurde. Den Vergleich hält nur der Code der App, der Engine und der Pakete fest; es gibt dafür keine Schaltfläche und keine Methode des Desks oder von REST. Nur eine Schattenentscheidung, die nicht ausgeführt wurde, wird verglichen. Derselbe Vergleich ein zweites Mal ändert nichts; ein anderes Ergebnis wird zurückgewiesen, es sei denn, das verglichene Dokument wurde inzwischen storniert oder gelöscht, was einen neuen Vergleich erlaubt. Das verglichene Dokument wird genannt, nicht verlinkt, so dass es wie gewohnt gelöscht werden kann.

Wo eine andere Regel den Fall entscheidet, ist das Ergebnis einer Regel im Schatten eine eigene Entscheidung, deren Gegenstand die Entscheidung des Falls ist (Dokumenttyp Automation Decision), sodass sie nie als Entscheidung über das Dokument zählt; der Vergleich liest das Dokument dieser Entscheidung. Die Trefferquoten-Schwelle zählt nur Schattenentscheidungen, die Übereinstimmend oder Abweichend sind und deren Prüfungen bestanden haben, abgesehen von den Prüfungen, die nur entscheiden, ob ein Mensch bestätigt (`Check.confirmation_only`); eine Entscheidung, die noch Unbekannt ist, zählt nicht.

### Entwürfe

Eine Aktion, die an einem Entwurf arbeitet, legt ein Dokument an, das noch nicht eingereicht ist und der Vorschlag selbst ist ([Engine](engine.md#entwurfs-aktionen)). Die Entscheidung hält ihn ohne eigenes Feld fest: Solange sie auf den Entwurf wartet, ist sie ein Vorschlag, der nicht ausgeführt, geprüft oder verglichen ist, und Typ des verglichenen Dokuments und Verglichenes Dokument nennen den Entwurf, als Name und nicht als Verweis, damit eine Person den Entwurf löschen kann. Ein Kommentar am Entwurf nennt die Entscheidung mit einem Link. Höchstens eine Entscheidung eines Dokuments nennt einen Entwurf: Eine neuere übernimmt ihn, und ein zurückgelassener Entwurf bleibt bei der Entscheidung, die ihn zuletzt genannt hat.

Was die Entscheidung festhält, sobald der Entwurf erledigt ist:

- **Eingereicht:** ausgeführt, mit dem eingereichten Dokument als Erzeugtem Dokument; geprüft als Bestätigt von der Person, die eingereicht hat, wenn der Entwurf mit dem Vorschlag übereinstimmt, und als Geändert, wenn nicht, mit den Feldern, die abweichen, als Eigenen Werten (`{"differences": [{"field", "proposed", "submitted"}]}`, die das Formular auflistet); und der Vergleich, Übereinstimmend oder Abweichend mit seiner Grundlage und dem eingereichten Dokument als verglichenem Dokument. Bestätigen reicht einen unberührten Entwurf ein, wie er dasteht, und hält dasselbe Ergebnis fest; einen Entwurf, den eine Person geändert hat, reicht sie am Entwurf selbst ein, und Ändern wird für die Aktion abgelehnt.
- **Gelöscht oder storniert:** geprüft als Abgelehnt durch den handelnden Benutzer mit der Begründung „The draft ... was deleted.“ oder „... was cancelled.“, der Vergleich Abweichend mit der Grundlage `draft_deleted` oder `draft_cancelled`, und kein Dokument genannt.
- **Von einer Person abgelehnt, oder der Fall von Hand erledigt oder nicht mehr vorgeschlagen:** Ein Entwurf, den niemand geändert hat, wird verworfen und nicht mehr genannt; jeder andere Entwurf bleibt, und die Entscheidung nennt ihn weiter.

Die Trefferquoten-Schwelle zählt die Entscheidungen einer Entwurfs-Aktion, die verglichen wurden, wie sie Schattenentscheidungen zählt.

### Entscheidungen von Hand

Eine Entscheidung von Hand hält fest, dass eine Person für ein Dokument einen Beleg von Hand gebucht oder zugeordnet hat, außerhalb der Regeln. Die App hält sie fest, wenn das Abgleichwerkzeug von Bankbote sie darum bittet ([Schnittstelle für das Abgleichwerkzeug von Bankbote](bankbote-interface.md#record_manualbank_transaction-result-shown)); im Desk gibt es dafür keine Schaltfläche. Sie ist ein weiterer Eintrag desselben Protokolls, unter derselben Sperre:

- Ihre Herkunft ist Person. Sie beruht auf keiner Regel, hat keine Prüfung ausgeführt und kein Modell gefragt: Ihre Ergebnisklasse ist Keine, ihr wirksamer Modus Aus, ihre Regelfelder und Prüfergebnisse sind leer, und ihre erste Begründung ist `recorded_by_hand`, gefolgt von `fact_provider_failed` für einen Faktenlieferanten, der nicht gelesen werden konnte.
- Sie ist die nächste Generation ihres Dokuments. Ihre Fakten sind die des Dokuments, wie die Auslöser seines Typs sie erklären, gelesen, wenn sie festgehalten wird. Ihre Vorschau hält den Beleg (`result`, mit Dokumenttyp und Namen) und das, was die Person gezeigt bekam (`shown`: die Kandidaten mit Rang, Art, Dokument und Gründen, den Index des gewählten oder die Indizes mehrerer gewählter und die Prüfsumme der Vorschau, die die Person sah).
- Sie wird als ausgeführt gespeichert, mit dem Beleg als Typ des erzeugten Dokuments und Erzeugtes Dokument und mit der Person und der Zeit als Bearbeitet von und Bearbeitet am; Bearbeitung bleibt leer. Der Beleg verlinkt sie, wenn er ein Buchungssatz oder eine Zahlung ist, in seinem Feld Automation Decision wie einen Beleg, den die App gebucht hat.
- Ihre kanonische Form hält ihre Herkunft, den Beleg und das Gezeigte, so dass Überprüfen sie wie die Felder jeder anderen Entscheidung prüft. Eine Entscheidung einer Regel hat keine Herkunft in ihrer kanonischen Form, die deshalb so lautet wie immer; eine Entscheidung ohne gespeicherte Herkunft ist eine einer Regel.
- Weil sie die neueste Generation und ausgeführt ist, ersetzt sie im selben Schritt einen offenen Vorschlag des Dokuments: Dieser kann nicht mehr bestätigt oder geändert werden, und sein Formular zeigt Von Hand erledigt mit einem Link auf die Entscheidung von Hand. Die Engine und ihr Durchlauf werten das Dokument nicht erneut aus, solange die Entscheidung von Hand steht, und für es wird nichts mehr ausgeführt.
- Derselbe Beleg zum selben Dokument wird einmal festgehalten: Eine erneute Anfrage gibt die Entscheidung zurück, die ihn festhält. Ein anderer Beleg zum selben Dokument, etwa der zweite einer in zwei Schritten abgeglichenen Zeile, ist eine neue Entscheidung.
- Sie wird nicht über die App rückgängig gemacht: Rückgängig lehnt sie ab, und ihr Beleg wird dort storniert oder vom Abgleich gelöst, wo er gebucht wurde. Das Werkzeug sagt es dann der App ([`record_undo`](bankbote-interface.md#record_undobank_transaction-result-reason)), die prüft, dass der Beleg storniert oder von der Zeile gelöst ist, und an der Entscheidung von Hand festhält, wer ihn wann und warum rückgängig gemacht hat, in Rückgängig gemacht von, Rückgängig gemacht am und Begründung der Rücknahme, wie Rückgängig es bei einer Entscheidung einer Regel tut. Ihre kanonische Form und Prüfsumme bleiben, wie sie getroffen wurden. Sie zeigt dann Von Hand erledigt, rückgängig gemacht, zählt für das Dokument nicht mehr als ausgeführt, und das Dokument ist wieder offen für die Engine: Der Durchlauf plant seine nächste Auswertung ein, und Erneut auswerten ist erlaubt ([Engine](engine.md#der-durchlauf)). Ein Vorschlag, den sie ersetzt hat, bleibt ersetzt.
- In der Auswertung Automatische Buchungen je Monat zählt sie nicht als Buchung der App ([Auswertungen](reports.md)), rückgängig gemacht oder nicht.

## Automation Company Settings

Ein Dokument je Unternehmen, benannt nach dem Unternehmen.

| Feld | Bedeutung |
|---|---|
| Dokumente auswerten | ob die Dokumente des Unternehmens überhaupt ausgewertet werden |
| Auswerten ab | Dokumente mit einem Datum vor diesem Tag werden nicht ausgewertet |
| Automatische Ausführung erlauben | der Hauptschalter: Solange er aus ist, geht jede Regel des Unternehmens höchstens bis zu einem Vorschlag |
| Handelnder Benutzer | der Benutzer, in dessen Namen die App Dokumente erzeugt; das Feld bietet nur die Benutzer an, die handeln dürfen |
| An überfällige Rechnungen erinnern, An Rechnungen erinnern, fällig ab | ob überfällige Ausgangsrechnungen des Unternehmens Fälle des Pakets Forderungen sind, und ab welcher Fälligkeit; der Tag wird mit dem Tag gefüllt, an dem das Paket eingeschaltet wird ([Paket Forderungen](receivables.md#einschalten)) |
| Modellschritte erlauben, Modell | ob Regeln mit Modellschritt freigegeben werden dürfen und welches Flow Model sie verwenden, gewählt aus der Liste der Modelle der Site |
| Zweites Modell | optional: ein zweites Flow Model, dem jede Lesung ebenfalls gestellt wird, so dass eine Antwort nur zählt, wenn beide Modelle übereinstimmen; leer heißt ein Modell ([Modellschritte](model-steps.md#lesungen-und-ein-zweites-modell)) |
| E-Rechnungen gegenlesen | vorgegeben aus: ob die Seite eines PDF, das seine E-Rechnung trägt, ebenfalls gelesen und mit der E-Rechnung verglichen wird, die die Daten bleibt ([Belege](documents.md#gegenlesen-von-e-rechnungen)) |
| Modell-Einrichtung | optional, JSON: je Modellfrage die eigenen Anweisungen des Betreibers und ob sie die mitgelieferte Anleitung ergänzen oder ersetzen, die Abweichungen von den Standardwerten ihrer Bausteine und eine Version, die der Server beim Ändern der Einrichtung zählt; bearbeitet mit Modell-Einrichtung bearbeiten, was nur kann, wer die Einstellungen ändern darf ([Modellschritte](model-steps.md#der-kontext-einer-frage)) |
| Weitere Namen auf Belegen | optional: Namen, die eingehende Belege für das Unternehmen neben seinem eigenen drucken, einer je Zeile, etwa der Name der Inhaberin ([Paket Belege](documents.md#weitere-namen-des-unternehmens)) |

Um Dokumente auszuwerten, braucht es einen handelnden Benutzer und den Tag, ab dem ausgewertet wird. Der handelnde Benutzer ist ein aktiver Systembenutzer mit der Rolle Automatisierungsbote; der Administrator und der Gast werden zurückgewiesen. Der handelnde Benutzer wird jedes Mal neu geprüft, wenn die App handelt, so dass ein Benutzer, der seit dem Speichern der Einstellungen deaktiviert wurde oder die Rolle verloren hat, nicht mehr handelt. Der handelnde Benutzer muss außerdem das Standard-Verbindlichkeitenkonto und das Standard-Forderungskonto des Unternehmens lesen dürfen: ERPNext prüft diese Berechtigung des Sitzungsbenutzers, wenn die Engine das Konto einer Partei liest, auch wo die App es bittet, Berechtigungen zu übergehen. Die Einstellungen weisen einen Benutzer zurück, der das nicht darf, mit einer Meldung, die das Konto und das Unternehmen nennt; die üblichen Ursachen sind eine fehlende Rolle wie Accounts User oder Benutzerberechtigungen, die den Benutzer auf andere Unternehmen beschränken und dann auch eine Benutzerberechtigung für dieses Unternehmen oder keine Beschränkung brauchen. Berechtigungen ändern sich nach dem Speichern der Einstellungen, daher sagt das Formular der Einstellungen über den Feldern, wann immer der handelnde Benutzer sie nicht mehr lesen kann, und der Zustand der Engine nennt das Unternehmen (`accounts_unreadable`).

Das Modell und das zweite Modell sind je ein Flow Model des Flow-Moduls von Frappe, das aktiv ist und nicht für Embeddings gedacht; das zweite muss ein anderes sein als das erste und braucht das erste. Die Felder Modell und Zweites Modell listen diese auf, sobald es sichtbar ist, auch bei einem neuen Dokument; hat die Site keines, sagt seine Beschreibung das. Auf einer Site, deren Frappe kein Flow-Modul hat, lässt sich die App installieren und arbeitet wie sonst, aber Modellschritte können nicht erlaubt und kein Modell gewählt werden.

## Wer was tun darf

| Rolle | Automation Rule | Automation Decision | Automation Company Settings |
|---|---|---|---|
| Automatisierungsbote Manager | lesen, Entwürfe anlegen, schreiben und löschen, freigeben, Zustand und Modus ändern, neue Version anlegen | lesen; bestätigen, ändern, ablehnen und rückgängig machen | lesen, anlegen, schreiben |
| Automatisierungsbote Prüfer | lesen, Bericht, Export, Druck; einen Entwurf speichern, den die Rolle danach nicht ändern kann | lesen, Bericht, Export, Druck; bestätigen, ändern, ablehnen und rückgängig machen | lesen, Bericht, Druck |
| Automatisierungsbote | lesen; aussetzen | lesen | lesen |
| Accounts Manager | lesen, Bericht, Export, Druck | lesen, Bericht, Export, Druck | – |
| Accounts User | lesen, Druck | lesen, Druck | – |
| Auditor | lesen, Bericht, Export, Druck | lesen, Bericht, Export, Druck | – |
| System Manager | lesen, Bericht, Export, Druck | lesen, Bericht, Export, Druck | lesen |

Der Prüfer liest die Einstellungen für Bankbuchungen wie Accounts User und ändert dort nichts; der Manager pflegt sie. Niemand storniert oder berichtigt eine Regel über die eigenen Schaltflächen von Frappe, importiert Regeln oder Entscheidungen oder legt eine Entscheidung an, schreibt oder löscht sie. Eine Entscheidung von Hand wird für jeden festgehalten, der die Banktransaktion lesen und schreiben und den Beleg lesen darf, ohne Rolle von Automatisierungsbote; der Anbieter für Bankbote prüft diese Rechte und hält sie über den eigenen Code der App fest ([Schnittstelle für das Abgleichwerkzeug von Bankbote](bankbote-interface.md)).

Wo Benutzerberechtigungen auf Unternehmen einen Benutzer auf einige Unternehmen beschränken, wenden die Methoden der App sie an, wie Frappe sie auf ein Dokument des Unternehmens anwendet, und antworten für ein anderes Unternehmen, was sie für eine Entscheidung, ein Dokument oder ein Unternehmen antworten, das es nicht gibt. Bestätigen, Ändern, Ablehnen und Rückgängig machen behandeln nur eine Entscheidung, die die Person lesen darf; das wird für die fragende Person beurteilt, bevor irgendetwas als handelnder Benutzer läuft. Erneut auswerten nimmt nur ein Dokument, das die Person lesen darf, oder, für eine Person, deren Rollen seinen Dokumenttyp nicht lesen, eines, das die Benutzerberechtigungen zulassen. Sofort durchgehen und das erneute Anfragen beim Modellanbieter nehmen nur ein Unternehmen, dessen Einstellungen der Manager lesen darf, und der Zustand lehnt jedes andere Unternehmen ab und umfasst ohne Unternehmen nur diese. Das Formular einer Regel bietet Modellschritte nur für ein Unternehmen an, dessen Regeln die Person lesen darf, und das Übernehmen der Felder der Parameter lehnt, wie das Laden der Startregeln des Buchhaltungspakets, ein Unternehmen ab, mit dem die Person nicht arbeiten darf. Eine spätere Entscheidung, die eine ersetzt, wird im Formular, in der Liste und in der Ablehnung von Bestätigen nur einem Leser genannt, der sie lesen darf; jedem anderen Leser wird gesagt, dass eine spätere Auswertung die Entscheidung ersetzt. Das Prüfformular eines Hochladens wird nur aus einer Entscheidung gefüllt, die die Person lesen darf. Für einen Benutzer ohne solche Beschränkung und für den Administrator ändert sich nichts. Die Ablehnung eines weiteren Namens eines Unternehmens, der der Name eines anderen Unternehmens ist, nennt dieses nur einer Person, die die Benutzerberechtigungen nicht davon fernhalten. Eine Entscheidung, die die Person nicht lesen darf, und ihr Beleg werden nicht gesperrt.
