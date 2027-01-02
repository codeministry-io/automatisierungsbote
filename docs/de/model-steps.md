<!-- translated from docs/en/model-steps.md sha256 7bf26e4f4218add24685af0c609af2464f18a1025c5c3c73f24760776a30b9fe -->
# Modellschritte

[English](../en/model-steps.md)

Diese Seite beschreibt den Modellschritt einer Regel: die eine begrenzte Frage, die eine Regel einem Sprachmodell stellen darf, wie die Antwort gelesen wird und was ihren Aufruf begrenzt, was gesendet und festgehalten wird, wann eine Regel mit Modellschritt automatisch laufen darf, wie die Modelle über das Flow-Modul von Frappe eingerichtet werden, wie der Betreiber den Kontext einer Frage einstellt und wie ein Paket eine Prompt-Vorlage hinzufügt. Die Frage und das Lesen ihrer Antwort sind reines Python in `automatisierungsbote/core/questions.py`; die Auswertung steht in `core/evaluation.py`; das eine Modul, das mit dem Flow-Modul von Frappe spricht, ist `automatisierungsbote/flow_adapter.py`.

## Was eine Regel fragen darf

Eine Regel hat höchstens einen Modellschritt: eine Prompt-Vorlage eines Pakets, die Version der Vorlage und den Namen, den ihre Antwort erhält (Antwort als). Die Vorlage legt fest, welche von vier Arten von Frage sie stellt, und damit die einzigen Antworten, die sie annimmt:

| Art | Erklärung | Eine gültige Antwort | Die Fakten, die sie hinzufügt |
|---|---|---|---|
| Auswahl | `Choice(parameter=...)` oder `Choice(fact=...)` | genau einer der erlaubten Werte, die ein Parameter der Regel oder ein Fakt des Falls als Liste von Texten gibt, etwa die Kontorollen, die eine Regel erlaubt, oder die Nummern der offenen Rechnungen | `<Antwort als>`, vom Typ Code |
| Einordnung | `Classification(labels)` | genau eine der Bezeichnungen, die die Vorlage festlegt, jede ein einfacher Name | `<Antwort als>`, vom Typ Code |
| Auszug | `Extraction(fields)` | die Felder, die die Vorlage festlegt, jedes `Field(name, type, required, ...)` von einem Typ der Fakten mit seinen Grenzen: ein Text oder Code höchstens `max_length` Zeichen, eine Zahl zwischen `minimum` und `maximum` mit höchstens `places` Nachkommastellen, ein Datum zwischen `earliest` und `latest`, ein Wahrheitswert | `<Antwort als>.<Feld>` für jedes gegebene Feld, vom Typ des Felds |
| Datensatz | `Record(fields)` | ein Baum aus den Feldern eines Auszugs, verschachtelten Objekten `Group(name, fields)` und Listen von Objekten `Many(name, fields, max_items, min_items)`, höchstens 4 Ebenen tief und 400 Glieder insgesamt, eine Liste höchstens 500 Einträge; für eine Antwort, die für ein Schema zu groß ist | `<Antwort als>.<Pfad>` für jeden gegebenen Wert außerhalb einer Liste, vom Typ des Felds, etwa `invoice.seller.name`, und `<Antwort als>.<Pfad>` für jede Liste, als Liste ihrer gelesenen Einträge, die Bedingungen nicht prüfen können |

Eine Auswahl kann ihre Antwort auch aus dem gesendeten Text belegen, siehe [Belegstelle einer Auswahl](#belegstelle-einer-auswahl), und eine Vorlage kann die Seiten eines Dokuments als Bilder senden, siehe [Bilder](#bilder).

Die Fakten, die eine gültige Antwort hinzufügt, lassen sich wie jeder andere Fakt verwenden: von den Bedingungen der Regel, von ihrer Aktion, die den Namen der Antwort außerdem unter `rule` in ihren Parametern als `answer_as` bekommt, und von den Prüfungen. Eine Antwort erweitert nie, was die Regel tun darf: Sie wählt nur innerhalb dessen aus, was die Regel, ihre Bedingungen und ihre Prüfungen erlauben, und die Prüfungen laufen auf der damit gebauten Vorschau wie auf jeder anderen.

Die Freigabe einer Regel mit Modellschritt prüft neben der Vorlage und ihrer Version: dass die Vorlage eine Antwort festlegt, dass eine Auswahl aus einem Parameter den Parameter als Liste verschiedener Texte findet und dass die Antwort keinen Namen eines Fakts erhält, den der Auslöser kennt. Ihre Bedingungen dürfen die Fakten prüfen, die die Antwort hinzufügt.

## Wie eine Antwort gelesen wird

Das Modell wird gebeten, mit einem JSON-Objekt und sonst nichts zu antworten. Eine Auswahl, eine Einordnung und ein Auszug werden als JSON-Schema gefragt, wo das Modell eines nimmt. Ein Datensatz wird nie als Schema gefragt, weil ein Anbieter ein großes Schema als Grammatik ablehnt: Seine Anweisung nennt jeden Schlüssel mit Typ und Grenzen und zeigt die Form als Beispiel, und die Antwort wird nach dem Lesen streng geprüft. Die Antwort wird streng gelesen:

- Der ganze Text ist das Objekt; Text davor oder danach macht sie zu keiner gültigen Antwort. Ein einzelner umzäunter Codeblock um das ganze Objekt wird abgenommen.
- Ein Schlüssel, der zweimal vorkommt, `NaN` oder `Infinity` machen sie zu keiner gültigen Antwort; Zahlen werden als genaue Dezimalzahlen gelesen, nie als Gleitkommazahlen.
- Eine Auswahl oder eine Einordnung ist das Objekt `{"answer": "<Wert>"}`: kein anderer Schlüssel, und der Wert genau einer der erlaubten Werte, in derselben Schreibung und ohne zusätzliche Leerzeichen.
- Ein Datensatz hat auf keiner Ebene einen Schlüssel, den er nicht festlegt, und jeder gegebene Wert hat seinen Typ und seine Grenzen wie in einem Auszug. Ein Schlüssel, der fehlt, `null` oder eine leere Zeichenkette ist, gilt als leer: Ein Feld fügt dann keinen Fakt hinzu, eine Liste ist leer, ein Objekt enthält nur leere Werte. Ein Pflichtfeld darf nicht leer sein, eine Liste mit `min_items` braucht so viele Einträge, und ein Datensatz, in dem nichts gegeben ist, ist keine Antwort. Das Problem nennt die Stelle, etwa `field_missing.seller.name`, `field_invalid.lines.2.net` oder `field_out_of_bounds.lines`, wobei die Einträge einer Liste ab 0 zählen.
- Ein Datensatz kann als nachsichtig erklärt werden, `Record(fields, tolerant=True)`; ohne Erklärung ist die Option aus, und ein nachsichtiger Datensatz bessert genau fünf Dinge aus, jedes festgehalten: Schließende geschweifte oder eckige Klammern, die einer vollständigen JSON-Antwort folgen, ohne dass danach außer Leerzeichen noch etwas steht, werden weggelassen (`surplus_closing`); Ein unbekannter Schlüssel wird weggelassen (`dropped_key.<Pfad>`); eine JSON-Zahl für ein Text- oder Codefeld wird als ihr genauer Text genommen (`number_as_text.<Pfad>`; ein Wahrheitswert nicht); ein Wert außerhalb der `values` eines geschlossenen Text- oder Codefelds, einer Liste erlaubter Texte, die `Field(..., values=...)` festlegt, ist leer (`outside_list.<Pfad>`), und ein Wert, der ohne Rücksicht auf die Schreibung zu einem davon passt, erhält die erklärte Schreibung; ein Platzhalter (`null`, `n/a`, `-`, `--`, `not given`, `not printed`, `nicht angegeben`, ohne Rücksicht auf die Schreibung) für einen Wert ist leer (`placeholder.<Pfad>`). Text wird außerdem von umgebenden Leerzeichen befreit. Ein als `lenient` erklärtes Textfeld (`Field(..., lenient=True)`), für einen Hinweis, dessen Ende verloren gehen darf, nimmt außerdem eine Liste von Texten oder Zahlen, mit Kommas verbunden (`list_as_text.<Pfad>`), und wird auf seine `max_length` gekürzt (`cut.<Pfad>`); jedes andere Feld bleibt in beidem streng. Wörter, die echte Werte sein können, etwa `none`, `unknown` oder `na`, gelten nie als Platzhalter. Alles andere bleibt streng: die Struktur, eine Liste, wo ein Objekt erklärt ist, Typen, Grenzen und Pflichtwerte, die eine Ausbesserung, die sie geleert hat, weiterhin fehlen lässt. Ein nachsichtiger Datensatz fügt den Fakt `<Antwort als>.repairs` hinzu, eine Zahl, die Bedingungen prüfen können, damit eine Regel eine Antwort halten kann, die zu viele Ausbesserungen brauchte, und den Fakt `<Antwort als>.repaired`, die Liste der Ausbesserungen mit ihren Pfaden, die die Entscheidung mit den anderen Fakten der Antwort festhält. Die Namen `repairs` und `repaired` sind dafür auf oberster Ebene reserviert. Ist die Option aus, ist ein geschlossenes Feld genau, und jeder Wert außerhalb ist `field_out_of_bounds.<Pfad>`.
- Ein Auszug hat keinen Schlüssel, den er nicht festlegt; jedes Pflichtfeld ist gegeben; ein freiwilliges Feld darf fehlen oder `null` sein und fügt dann keinen Fakt hinzu. Ein Text oder Code ist eine Zeichenkette, die nicht leer und nicht länger als ihre Grenze ist; eine Zahl ist eine JSON-Zahl innerhalb ihrer Grenzen und Stellen, keine Zeichenkette; ein Datum ist eine Zeichenkette `YYYY-MM-DD` innerhalb seiner Grenzen; ein Wahrheitswert ist `true` oder `false`.

Alles andere ist keine gültige Antwort, und die Entscheidung nennt das Problem (etwa `answer_not_allowed` oder `field_out_of_bounds.amount`) im Detail des Grundes `model_answer_invalid`. Eine Antwort, die sich gar nicht lesen lässt (`answer_not_json`, `answer_not_an_object`, `answer_not_exact`), wird noch einmal gefragt, dieselbe Anfrage, in derselben Auswertung: Der Aufruf hält beide Versuche fest, den ersten mit seinem Grund, jeden mit seinen Tokens und seiner Dauer (die Nutzung der Modelle zählt beide), und erst eine zweite Antwort, die sich auch nicht lesen lässt, lässt die Lesung wie bisher. Eine Antwort, die sich liest und abgelehnt wird, eine abgeschnittene Antwort, ein Fehler des Anbieters und eine Lesung, die aus einem früheren Aufruf wieder gelesen wird, werden nicht noch einmal gefragt; ein früherer Aufruf wird aus dem letzten Versuch einer Lesung wieder gelesen.

## Belegstelle einer Auswahl

Eine Auswahl wird mit Belegstelle erklärt, `Choice(fact=..., evidence=Evidence(sources=(...), none=(...)))`. `sources` nennt die Fakten der Vorlage, mindestens einen und höchstens 20, aus deren Text die Antwort zitieren darf; jeder muss ein Fakt sein, den die Vorlage sendet, sonst wird die Vorlage abgelehnt. `none` listet die Werte der Auswahl, die „keiner davon“ bedeuten und keine Belegstelle brauchen, etwa `"none"`; die Liste darf leer sein, dann braucht jeder Wert eine Belegstelle.

Die Frage verlangt das Objekt `{"answer": "<Wert>", "evidence": {"source": "<Fakt>", "quote": "<Text>"}}`; bei einem Wert aus `none` ist der Schlüssel `evidence` `null` oder fehlt. Die Antwort wird nach diesen Regeln in dieser Reihenfolge gelesen, und jeder Verstoß ist keine gültige Antwort und steht im Detail des Grundes `model_answer_invalid`:

- kein anderer Schlüssel als `answer` und `evidence`, und der Wert wie bei jeder Auswahl (`answer_keys`, `answer_not_allowed`);
- ein Wert aus `none` mit einer Belegstelle, die nicht `null` ist: `evidence_unexpected`; jeder andere Wert ohne Belegstelle: `evidence_missing`;
- eine Belegstelle, die kein Objekt mit genau den Schlüsseln `source` und `quote` ist, beide Texte, oder ein Zitat mit weniger als 3 oder mehr als 200 Zeichen, nachdem sein Leerraum zusammengezogen ist: `evidence_invalid`;
- eine Quelle, die keine der `sources` ist: `evidence_source_not_allowed`;
- ein Zitat, das nicht wörtlich im Quellfakt steht, so wie er gesendet wurde: `evidence_not_found`.

Der Vergleich ist genau. Das Einzige, was angeglichen wird, ist der Leerraum: Im Zitat und im Text des Fakts wird jede Folge von Leerraumzeichen (Leerzeichen, Tabulatoren, Zeilenumbrüche, geschützte Leerzeichen) zu einem Leerzeichen und die Enden werden abgeschnitten, und das zusammengezogene Zitat muss dann eine Teilzeichenkette des zusammengezogenen Textes sein. Groß- und Kleinschreibung, Buchstaben mit Akzenten, Bindestriche und andere Satzzeichen und die Reihenfolge der Wörter werden nicht angeglichen, also findet `re-2026-0042` kein `RE-2026-0042`. Der Fakt ist der, den die Vorlage gesendet hat, nach ihrer Schwärzung; ein Fakt, der nicht gesendet wurde oder dessen Wert kein Text ist (eine Zahl, ein Datum, eine Liste), enthält kein Zitat, also scheitert ein Zitat aus einem Feld, das die Vorlage nicht gesendet hat, mit `evidence_not_found`.

Eine gültige Antwort fügt neben `<Antwort als>` die Fakten `<Antwort als>.evidence_source` (Code) und `<Antwort als>.evidence_quote` (Text, das zusammengezogene Zitat) hinzu, die Bedingungen und die Aufzeichnung der Entscheidung nutzen können; ein Wert aus `none` fügt keine hinzu. Die Frage hält die Erklärung fest (`evidence`: die Quellen, die none-Werte und die Zitatgrenze von 200). Die strukturierte Ausgabe verlangt die Belegstelle als Objekt, das `null` sein darf.

## Bilder

Eine Vorlage sendet die Seiten eines Dokuments mit ihrem Text, indem sie `images=Funktion` erklärt; die Funktion bekommt die Fakten, die die Vorlage sendet, nach ihrer Schwärzung, und gibt bis zu 40 `Image(page, media_type, data)` zurück: die Seitennummer ab 1 (jede Seite einmal), den Medientyp `image/png`, `image/jpeg` oder `image/webp` und höchstens 10 MiB Bytes. Eine Funktion, die scheitert oder etwas anderes zurückgibt, macht die Frage unmöglich, mit dem Grund `model_prompt_failed` und dem Detail `images`; es wird nichts gefragt.

Der Adapter legt den Prompt und danach die Bilder in der gegebenen Reihenfolge als Bildteile in die Benutzernachricht, und die Anweisung sagt, wie viele Seiten folgen. Die Entscheidung hält von jedem Bild die Seite, den Medientyp und den SHA-256 seiner Bytes fest (`question.images`), nie die Bytes. Eine Antwort ändert nie, was gesendet wird: Die Bilder sind das, was die Vorlage für die Fakten des Falls erklärt hat.

Ein Modell, dessen Eintrag in der Bibliothek sagt, dass es keine Bilder nimmt, wird nicht aufgerufen und gibt den Grund `model_images_unsupported`; ein Modell, für das die Bibliothek keinen Eintrag hat (ein neues Modell, eines, das der Betreiber selbst betreibt, ein Alias eines Gateways), oder dessen Eintrag es nicht sagt, bekommt die Bilder, wie der Betreiber es erwartet, der es eingerichtet hat, und ein Anbieter, der sie ablehnt, gibt `model_provider_error`. Die Lesung der Seiten weicht nie auf den Text aus: Wo keine Bilder gesendet werden können, ist sie keine Lesung, mit ihrem Grund, und der Beleg ist nicht geklärt.

## Grenzen eines Aufrufs

Eine Vorlage erklärt die Grenzen ihres Aufrufs: `max_tokens`, die Tokens der Ausgabe, mit denen das Modell antworten darf, 512, sofern die Vorlage keine andere Zahl erklärt, und `timeout_seconds`, die Zeit, die das Modell brauchen darf, 30 Sekunden, sofern nicht anders erklärt. Bei einem Modell, das vor seiner Antwort nachdenkt, gehört dieses Nachdenken zu den Tokens der Ausgabe, und wo es sich nicht abschalten lässt, gibt eine Vorlage ihm mit einer höheren Grenze Raum. Der Kern weist eine Vorlage zurück, deren Grenzen keine ganzen Zahlen von 1 bis 64000 Tokens und 900 Sekunden sind, wie er jede andere ungültige Deklaration zurückweist. Eine Rohantwort auf einen Datensatz wird bis zu 400000 Zeichen gelesen, jede andere bis zu 20000. Der Aufruf läuft im Auswertungsauftrag, also muss die Warteschlange des Auftrags ihm so lange Zeit lassen: Eine Vorlage, die einen längeren Aufruf erklärt als die Zeitgrenze der Warteschlange, in der der Auftrag läuft (die Warteschlange `default` von Frappe bricht einen Auftrag nach 300 Sekunden ab, sofern die Einstellung `workers` der Site nichts anderes sagt), verliert den Aufruf, wenn die Warteschlange den Auftrag abbricht.

Eine Antwort wird gar nicht gelesen und ist keine Antwort, wenn:

- der Dienst meldet, dass sie an der Längengrenze endete, was die Bibliothek, mit der Frappe Modelle aufruft, als Abschlussgrund `length` der Antwort angibt, wie auch immer der Dienst selbst ihn nennt: der Grund `model_answer_truncated`, auch wenn das Zurückgekommene zufällig als Antwort lesbar ist;
- sie nach der Zeitgrenze kam, ob die Bibliothek den Aufruf abgebrochen hat oder die Antwort trotzdem verspätet kam: der Grund `model_timeout`.

Die Entscheidung behält in beiden Fällen den Text, der zurückkam, als Rohantwort.

## Wann das Modell gefragt wird

Im Auftrag der Auswertung, nach den Bedingungen jeder freigegebenen Regel:

- Eine Regel mit Modellschritt tritt hinter jede Regel ohne Modellschritt zurück, deren Bedingungen zutreffen: Sie nimmt an dem Fall nicht teil, und die Entscheidung nennt sie mit dem Grund `model_step_yields`. Eine Regel mit Modellschritt ist also ein Rückfall für das, was keine deterministische Regel nimmt. Eine Regel, die als Gegenprobe erklärt ist, tritt nicht zurück, wenn die deterministischen Regeln nur vorschlagen; siehe [Gegenprobe zu einem Vorschlag](#gegenprobe-zu-einem-vorschlag).
- Das Modell wird für genau eine Regel mit Modellschritt gefragt: die, deren Bedingungen auf bekannten Fakten zutreffen, oder, wenn keine zutrifft, die, deren Bedingungen nur deshalb unbekannt sind, weil sie die Fakten prüfen, die ihre Antwort hinzufügt. Regeln, die auf dieselbe Antwort warten, mit einer Vorlage, Version und einem Namen dafür, werden als eine Frage gefragt ([Regeln, die auf dieselbe Antwort warten](engine.md#regeln-die-auf-dieselbe-antwort-warten)). Es wird nie für eine Regel gefragt, die nicht zutrifft, nicht, wenn mehrere Regeln mit verschiedenen Modellschritten zutreffen, und nicht noch einmal für eine Entscheidung: Es wird einmal je Lesung und je Modell gefragt ([Lesungen und ein zweites Modell](#lesungen-und-ein-zweites-modell)). Ein Auftrag für eine Auswertung, die schon eine Entscheidung hat, hält nichts fest und fragt nichts.
- Es wird nicht gefragt, wenn die Einstellungen des Unternehmens keine Modellschritte erlauben, und nicht, solange ein Fakt, den die Vorlage verlangt, unbekannt oder leer ist.
- Es wird auch im Modus Schatten gefragt, weil Schattenentscheidungen messen, was eine Regel mit ihrem Modellschritt tun würde; dort wird die Frage für jeden Fall gestellt, der auf eine Person wartet, und das Ergebnis neben der Entscheidung des Falls festgehalten ([Was Schatten bedeutet](engine.md#was-schatten-bedeutet)).

Mit einer gültigen Antwort werden die Bedingungen einer Regel, die die Antwort prüfen, noch einmal ausgewertet; dann baut die Aktion ihre Vorschau, und die Prüfungen laufen. Ohne gültige Antwort ist der Fall höchstens ein Vorschlag mit dem Grund, oder ein Kandidat, wenn die Bedingungen die Antwort prüfen.

## Gegenprobe zu einem Vorschlag

Eine Regel mit Modellschritt tritt hinter eine zutreffende deterministische Regel zurück, würde also für einen Fall, zu dem die deterministischen Regeln schon etwas vorschlagen, von selbst nie gefragt. Eine Regel kann stattdessen als **Gegenprobe** erklärt werden: Sie wird gefragt, wenn das Ergebnis der deterministischen Regeln für den Fall ein Vorschlag ist, und bestätigt ihn, wenn ihre gesicherte Antwort zur selben Buchung führt.

**Erklären.** Die Parameter der Regel enthalten `"cross_check": true`, neben den Parametern ihrer Aktion (Parameter, oder Parameter bearbeiten unter Weitere Parameter). Dafür braucht es kein eigenes Feld; der Parameter gehört zum Inhalt der Version, eine Änderung ist also eine neue Version, und er wird der Aktion nicht übergeben. Nur eine Regel mit Modellschritt kann eine Gegenprobe sein, der Wert ist true oder der Parameter fehlt, und der Auslöser muss einen Vergleicher haben, der sagen kann, ob zwei Vorschauen dasselbe buchen (`Comparer.same_booking`; der Vergleicher des Buchhaltungspakets kann es); sonst wird die Regel beim Speichern oder Freigeben abgelehnt. Das Formular und das Regelblatt sagen, dass die Regel eine Gegenprobe ist.

**Wie gefragt wird.** Siehe die [Reihenfolge der Auswertung](engine.md#die-reihenfolge-der-auswertung-mit-einer-gegenprobe). Für einen Fall wird höchstens eine Gegenprobe gefragt, und nie für einen Fall, den eine deterministische Regel ausführt oder mehreren Regeln überlässt. Die Faktenlieferanten, die einen Vorschlag nehmen (`FactProvider.with_proposal`), geben ihre Fakten mit ihm noch einmal: Bei einer Bankzeile ist der Vorschlag der Regeln der letzte Kandidat (`rule_engine_proposal`) der Liste, die die Frage sendet ([Buchhaltungspaket](accounting.md#kandidaten-für-einen-modellschritt)).

**Was bestätigt.** Die Antwort muss gesichert sein, und die Vorschau, die die Aktion der Gegenprobe-Regel aus ihr baut, muss buchen, was der Vorschlag bucht. Für die Aktion `bank.candidate_choice` ist das der Fall, wenn die Antwort den Vorschlags-Kandidaten selbst nennt oder einen Kandidaten, dessen Buchung im Wesentlichen dieselbe ist wie die des Vorschlags: Eine Zahlung einer Rechnung und eine Zahlung an ihre Partei, die genau dieser Rechnung zugeordnet ist, sind dieselbe Buchung, wenn Konten, Beträge, Partei, Zuordnungen und Buchungsdatum gleich sind. Keine Wahl, ein anderer Kandidat, eine Antwort, die keine ist, und ein Modell, das nicht gefragt wird, bestätigen nicht. Ein Fakt sagt einer Bedingung, ob die Antwort bestätigt hat: `<Antwort als>.confirms_proposal`.

**Was folgt.** Bestätigt, wird der Fall im Modus der Gegenprobe-Regel behandelt: Automatisch führt den Vorschlag aus (jede Prüfung des Vorschlags muss bestehen, und die Schwelle der Gegenprobe-Regel zur Zeit der Ausführung muss erfüllt sein, sonst wird der Fall als Schatten entschieden); Schatten lässt den Vorschlag, wie er ist, und hält das Ergebnis der Gegenprobe-Regel neben ihm fest, das der Schattenvergleich misst und die Schwelle der Gegenprobe-Regel zählt, je Regelversion, Version der Vorlage und Menge der Modelle ([Was Schatten bedeutet](engine.md#was-schatten-bedeutet)); Vorschlag lässt den Vorschlag einen Vorschlag sein, mit `proposal_confirmed` markiert. Nicht bestätigt, bleibt der Vorschlag, wie er war, mit dem Grund `cross_check_not_confirmed` und warum. Solange eine Gegenprobe im Schatten gemessen wird, verliert niemand einen Vorschlag: Ihre Antwort wird neben dem Vorschlag festgehalten, ob sie ihn bestätigt hätte oder nicht.

## Aus einer Antwort abgeleitete Fakten

Eine Vorlage kann Fakten deklarieren, die aus ihrer gesicherten Antwort und den Fakten des Falls folgen (`PromptTemplate.derives`, mit der Funktion `derive(facts, answer_as)`, die ihre Werte liefert), etwa was der gewählte Kandidat einer Bankzeile bucht. Sie sind Fakten der Antwort wie `<Antwort als>.evidence_source`: Eine Bedingung einer Regel mit dem Modellschritt der Vorlage darf sie prüfen, die Regel wartet auf sie wie auf die Antwort, und die Entscheidung hält sie mit den anderen Fakten fest. Die Funktion erhält die Fakten des Falls mit den Fakten der Antwort, liest sonst nichts und liefert nur die Fakten, die sie deklariert. Eine Funktion, die scheitert, keine Zuordnung oder einen Wert ohne kanonische Form liefert, lässt ihre Fakten unbekannt, und eine Regel, die sie prüft, ist höchstens ein Vorschlag. Ein abgeleiteter Fakt trägt den Namen keines Fakts, den der Auslöser deklariert. Das Paket Buchhaltung leitet die Fakten seiner Klassen von Wahlen auf diese Weise ab ([Klassen einer Wahl](accounting.md#klassen-einer-wahl)).

## Lesungen und ein zweites Modell

Eine Vorlage erklärt ihre Lesungen: benannte Varianten ihrer Anfrage, höchstens vier. Die Frage zu einer Bankzeile hat eine, eine Textlesung, und das ist es, was eine Vorlage ohne Erklärung hat; eine Frage zu einem Beleg hat eine Textlesung und eine Lesung der Seitenbilder. Die Maschine fragt jede Lesung beim ersten Modell und, wenn die Einstellungen des Unternehmens ein Zweites Modell nennen, auch beim zweiten, einen Aufruf nach dem anderen. Die Lesungen sind unabhängig: Keine Antwort geht in die Anfrage einer anderen ein, und alle senden dieselben Fakten.

Eine Vorlage erklärt sie mit `readings=(Reading("text"), Reading("image", render_pages, images=True))`: ein schlichter Name, wahlweise eine eigene `render(facts)` für die Anfrage, und `images=True` für eine Lesung, deren Anfrage die Bilder der Vorlage trägt (`images=` der Vorlage); eine Textlesung trägt keine. Eine Vorlage mit Bildern und ohne erklärte Lesungen sendet sie in ihrer einen Lesung. Eine Lesung kann stattdessen eigene Bilder tragen (`images=Funktion`, mit den gesendeten Fakten aufgerufen wie die der Vorlage), etwa dieselben Seiten in anderer Größe gerendert, und ein Fehlschlag dabei nennt die Lesung (`model_prompt_failed`, `images.<Lesung>`). `when=Funktion(facts, models)` sagt, ob eine Lesung für die gesendeten Fakten und die Zahl der Modelle, die das Unternehmen nennt, gefragt wird; ohne sie wird eine Lesung immer gefragt. Nur die Lesungen, deren Bedingung gilt, werden gefragt, festgehalten und abgeglichen, bei jedem Modell; wo keine gilt oder eine Bedingung scheitert, wird nichts gefragt (`model_prompt_failed`, `readings`). Eine Änderung der Lesungen ist eine Änderung dessen, was gefragt wird, also eine neue Version der Vorlage. `core_fields=(...)` nennt bei einer Extraktion oder einem Datensatz die Felder, die für die Übereinstimmung unten zählen; ein Unterschied in einem anderen Feld macht die Antwort nicht ungesichert. `ignored_fields=(...)` nennt Felder, die nicht zählen, wobei `*` für den Index eines Listeneintrags steht (`("tax_reason", "lines.*.reason")`), für eine Begründung in freien Worten, die zwei Modelle nie gleich schreiben; die gesicherte Antwort nimmt ein solches Feld aus der zuerst genannten Lesung, also vom ersten Modell. `comparable=Funktion(given, sent)` bringt die gültigen Lesungen in die Form, in der sie verglichen werden, bevor sie gesichert werden, und gibt sie in derselben Reihenfolge zurück, etwa zwei Wörter, die zur selben Buchung führen; was jede Lesung gab, wird festgehalten, wie es war. Nichts davon ändert, was gefragt wird.

Eine Antwort ist **gesichert**, wenn jede Lesung jedes Modells eine gültige Antwort gab und keine zwei einander widersprechen:

| Modelle | Lesungen | Gesichert, wenn |
|---|---|---|
| eines | eine | die Antwort gültig ist (und bei einer Auswahl mit Belegstelle das Zitat gefunden wird) |
| eines | mehrere | die Lesungen einander in keinem Feld widersprechen, das zählt |
| zwei | eine oder mehrere | dasselbe über alle Lesungen beider Modelle: Zwei Modelle, die unter Kandidaten wählen, müssen denselben wählen |

Wie zwei Antworten verglichen werden, ist eine Eigenschaft der Art der Antwort: Eine Auswahl und eine Klassifikation stimmen überein, wenn sie denselben Wert geben; eine Extraktion und ein Datensatz werden je Feld verglichen, und ein Feld, das eine Lesung leer lässt, widerspricht keinem Wert, den eine andere gibt, während zwei verschiedene Werte widersprechen. Listen werden Eintrag für Eintrag in der gegebenen Reihenfolge verglichen, und zwei Listen verschiedener Länge widersprechen einander, außer eine ist leer. Die gesicherte Antwort nimmt für jedes Feld den ersten Wert, den eine Lesung gibt.

Sonst ist der Fall höchstens ein Vorschlag. Eine Lesung, die keine Antwort ist, gibt ihren eigenen Grund (`model_answer_invalid`, `model_timeout` und so weiter, bei mehreren mit dem Namen der Lesung als Detail), und das Fragen endet dort. Lesungen, die einander widersprechen, geben `readings_disagree`; sein Detail nennt die Lesungen, etwa `text vs image`, bei zwei Modellen `text#1 vs text#2`, und die Felder, in denen sie sich unterscheiden.

## Eine Frage, die einer Frage folgt

Eine Regel hat einen Modellschritt, ein Fall kann aber zwei Fragen nacheinander brauchen: die Struktur eines Belegs, dann das Konto jeder Zeile. Die zweite wird auf Fakten gestellt, die erst die erste sichert; deshalb kann eine Vorlage sie als Folgefrage nennen (`PromptTemplate.then`, ein `Then`): ihre Vorlage und der Name, den ihre Antwort trägt, die Fakten, die sie hinzufügt, und zwei Funktionen.

- `prepare(facts, given)` ist die Stufe zwischen den Fragen. Sie bekommt die Fakten des Falls mit denen der gesicherten Antwort und was jede Lesung gab (`readings.Given`) und gibt eine `Stage` zurück: die Fakten, die hinzukommen, einen Stand, den nur `conclude` zurückbekommt, und ob die Folgefrage überhaupt gestellt wird. Eine Stufe, die scheitert oder Fakten gibt, die die Folgefrage nicht erklärt, lässt sie unbekannt.
- `conclude(state, answer)` bekommt diesen Stand und die Fakten der gesicherten Antwort der Folgefrage, oder keine, wo sie nicht gestellt wurde oder keine gab, und gibt die Fakten zurück, die von ihr abhängen.

Die Folgefrage wird gestellt wie jede Frage: jede Lesung von ihr an jedes Modell des Unternehmens, jede für sich, streng gelesen, nach den Lesungen der zweiten Vorlage gesichert (`core_fields` eingeschlossen) und festgehalten, wie sie geschah. Sie wird nur gestellt, wenn die erste Antwort gesichert ist und die Stufe es sagt. Sie hat keine eigene Folgefrage und folgt nur einer Vorlage. Eine Regel, deren Modellschritt die erste Vorlage ist, prüft die Fakten beider Antworten, die die Stufe hinzufügt und die `conclude` hinzufügt; die Antwort der Folgefrage trägt einen anderen Namen als den des Schritts, und jeder Fakt, den `Then` erklärt, hat einen Typ, sodass die Bedingungen einer Regel gegen sie geprüft werden wie gegen jeden Fakt. Das Register lehnt eine Folgevorlage ab, die nicht erklärt ist, in einer anderen Version steht als der, für die die Frage gebaut wurde, oder deren Fakten auch eine Faktenquelle erklärt.

**Die erste Frage überspringen.** Eine Vorlage mit Folgefrage kann `skip(facts)` erklären: Sagt es für die Fakten eines Falls wahr, wird die erste Frage nicht gestellt, weil das, was sie gäbe, anders bekannt ist (ein Beleg, der eine E-Rechnung und sonst nichts ist), die Stufe bekommt keine Lesung, und die Folgefrage wird wie bisher gestellt. Der Aufruf der Entscheidung hat dann keine eigene Lesung, und eine Vorlage ohne Folgefrage kann nicht übersprungen werden.

**Eine erste Frage, deren Antwort nicht nötig ist.** Eine Vorlage mit Folgefrage kann `optional(facts)` erklären: Sagt es für die Fakten eines Falls wahr, wird die erste Frage gestellt, aber die Folgefrage hat, was sie braucht, auch ohne ihre Antwort, und die Lesungen kommen nur hinzu (die Seite eines Belegs, dessen E-Rechnung die Daten sind, [Belege](documents.md#gegenlesen-von-e-rechnungen)). Wo die Frage nicht gebildet werden kann, ein Modell scheitert oder keine gültige Antwort gibt oder die Lesungen sich nicht einigen, endet der Fall nicht mit diesem Grund: Die Stufe bekommt die gültigen Lesungen, die es gibt, die Folgefrage wird wie bisher gestellt, und der Aufruf hält jede Lesung fest, wie sie geschah. Das Scheitern bleibt sichtbar: Der Grund, den die Frage gehabt hätte, `<code>: <detail>`, ist der Fakt `<answer as>.unanswered`, den die Stufe und die Entscheidung bekommen, und das Detail des Grundes `model_optional_failed` der Entscheidung. Dieser Grund nimmt der Antwort nichts und lässt den Fall nie auf den Anbieter warten, aber der Zustand der Maschine zählt ihn unter den Fehlern und nennt einen Fehler des Anbieters darin als seinen letzten ([Maschine](engine.md#betrieb)), und die Nutzung der Modelle zählt die Lesung als gescheiterte Anfrage ([Berichte](reports.md#nutzung-der-modelle)). Ein Test, der scheitert oder etwas anderes als wahr sagt, lässt die Frage so nötig wie jede andere, und eine Vorlage ohne Folgefrage kann nicht so erklärt werden.

**Was festgehalten wird.** Der Modellaufruf der Entscheidung ist der der ersten Frage, mit dem Aufruf der Folgefrage daneben (`then` in der kanonischen Form des Modellaufrufs, nur wo es einen gibt; die Form eines Aufrufs ohne ihn ist wie sie war). Er hält Vorlage und Version der Folgefrage, die gesendeten Fakten, die Lesungen und die Fakten ihrer Antwort. Der Aufruf ist nur dann eine gültige Antwort, wenn es die Folgefrage auch ist oder sie nicht gestellt wurde; eine Folgefrage ohne Antwort lässt die Fakten der ersten Antwort und der Stufe stehen, fügt ihren Grund hinzu und macht den Aufruf zu keiner Antwort, sodass der Fall höchstens ein Vorschlag ist.

**Wiederverwendung.** Eine erneute Auswertung liest eine Lesung der Folgefrage aus dem gespeicherten Text, wie bei der ersten, wenn Vorlage, Version, gesendete Fakten, Modell und Lesung dieselben sind; die Fakten der Folgefrage sind die, die die Stufe neu gemacht hat, sodass ein geänderter Kontenplan oder eine geänderte Historie neu fragt.

**Schatten.** Eine Regel im Modus Schatten, deren Vorlage eine Folgefrage hat, wird mit beiden Fragen gemessen: Ihr Ergebnis wird mit beiden Aufrufen neben der sichtbaren Entscheidung festgehalten (`StoredCall.of` trägt die Folgefrage), und die Lesungen beider verwendet die nächste Auswertung des Falls oder die nächste Regel, die die Frage teilt, wieder ([Was Schatten bedeutet](engine.md#was-schatten-bedeutet)).

**Das Tor.** Das Trefferquoten-Tor zählt je Regelversion, Vorlagenversion, Version der Folgefrage und Modellsatz: `Then.version` ist die Version, für die die Frage gebaut wurde, das Register lehnt das Paar ab, wenn sie sich unterscheiden, und der Gegenstand des Tors nennt sie (`GateSubject.follow_up_version`, gelesen aus dem Aufruf der Folgefrage, den jede Entscheidung festhält), sodass eine neue Version der Folgefrage das Tor von vorn beginnen lässt, ohne neue Version der ersten Vorlage, und die freigegebenen Regeln, die sie nennen, gültig bleiben. Eine Entscheidung, deren Folgefrage nicht gestellt wurde, etwa ein abgelegter Beleg, zählt für jede Version der Folgefrage; eine, deren kanonische Form sich nicht lesen lässt, ist kein Beleg. Auf MariaDB liest die Datenbank die Version aus der kanonischen Form (`decisions.shadow_query`), sodass das Tor nie die ganze Form lädt; auf einer anderen Datenbank wird die Form als Ganzes gelesen.

**Zeit.** Der Auswertungsjob darf so lange dauern wie die Aufrufe beider Fragen: für jede die Grenze ihres Aufrufs für jede ihrer Lesungen und jedes Modell (`jobs.question_seconds`). Eine Gegenprobe an einer Vorlage mit Folgefrage stellt beide Fragen, mit dem Vorschlag unter den Fakten der ersten.

## Was gesendet wird

Eine Vorlage sendet nichts als die Fakten, die sie nennt. Sie kann eine Schwärzung angeben, `redact(facts)`, die diese Fakten bekommt und zurückgibt, was stattdessen gesendet wird, etwa einen abgeleiteten Fakt anstelle eines rohen; die Vorlage gibt dann nur das Gesendete wieder. Die Anfrage enthält feste Anweisungen des Kerns, die sagen, wie zu antworten ist, und die erlaubten Werte oder Felder nennen, und den Prompt, den die Vorlage erzeugt. Sonst verlässt nichts vom Fall die Site.

Der Betreiber wählt das Modell und damit, wohin die Fakten gehen. Die Fakten, die eine Vorlage nennt, und die Bankdaten wie den Text und die Gegenseite einer Bankzeile enthalten können, werden an den Anbieter dieses Modells gesendet. Ein lokales Modell lässt sich über die Basis-URL seines Flow Providers oder Flow Models verwenden, so dass die Daten auf der eigenen Infrastruktur des Betreibers bleiben. Welcher Anbieter oder welches lokale Modell verwendet wird und ob diese Fakten dorthin gesendet werden dürfen, ist Wahl und Verantwortung des Betreibers.

## Was festgehalten wird

Jeder Aufruf wird mit der Entscheidung festgehalten, in ihren Feldern und in ihrer kanonischen Form:

| Feld | Was es enthält |
|---|---|
| Prompt-Vorlage, Version der Vorlage | die Vorlage und ihre Version |
| Modell | das Flow Model als `<Titel> (<Modellkennung>)`; mit einem zweiten Modell beide, alphabetisch geordnet und mit ` + ` verbunden |
| Gesendete Fakten | genau die Fakten, die gesendet wurden, als kanonisches JSON |
| Rohantwort | der Text, den das Modell geantwortet hat, wörtlich, auch wenn er Markup enthält und auch wenn er an der Längengrenze abgeschnitten wurde oder zu spät kam; das Formular zeigt ihn maskiert. Bei mehreren Lesungen die der ersten |
| Antwort des Modells | Gültig oder Keine Antwort |
| Dauer in Millisekunden | die Dauer des Aufrufs; bei mehreren die Summe |

Die kanonische Form der Entscheidung enthält außerdem die Art der Frage mit ihren erlaubten Werten oder Feldern und den Grenzen des Aufrufs und die Fakten, die eine gültige Antwort hinzugefügt hat; auch die verwendeten Fakten der Entscheidung enthalten diese Fakten. Überprüfen prüft all das gegen die Prüfsumme.

Die kanonische Form enthält jede Lesung, die gefragt wurde, als Liste, `readings`, in der Reihenfolge, in der gefragt wurde: den Namen der Lesung, das Modell nach Titel und Modellkennung, die Dauer, ob sie eine gültige Antwort war oder den Grund, warum sie keine war, die Rohantwort und bei einem toleranten Datensatz die Reparaturen. Wo der Anbieter sie meldet, enthält eine Lesung die Tokens der Anfrage (`tokens_in`) und der Antwort (`tokens_out`) wie gemeldet; ein Anbieter, der keine meldet, lässt sie weg, und nichts wird geschätzt. Eine Lesung, die aus einem früheren Aufruf wieder gelesen statt gefragt wurde, ist als `reused` markiert: Sie hat kein Modell gefragt und kostet nichts. Es gibt keine Kindtabelle; das Formular der Entscheidung zeigt die Liste als Tabelle. Eine Lesung, die gefragt wurde und scheiterte, wird auch festgehalten, eine, die nicht gefragt wurde, weil eine frühere scheiterte, nicht.

Die kanonische Form einer Entscheidung, deren Vorschlag gegengeprüft wurde, enthält außerdem einen Abschnitt `cross_check`: die Regel des Vorschlags und die Gründe, mit denen sie ihn hinterließ, die Gegenprobe-Regel, ob sie den Vorschlag bestätigt hat, und die Vorschau, die ihre Aktion aus der Antwort baute. Die Vorschau der Entscheidung ist die des Vorschlags, und die Lesungen oben sind die der Gegenprobe.

Die gespeicherte Antwort ist maßgeblich und wird nie noch einmal erfragt. Eine Auswertung desselben Dokuments, die auf eine Entscheidung folgt, etwa Erneut auswerten und die Auswertung nach einem Wechsel des Modus, nimmt eine Lesung dieser Entscheidung noch einmal, liest ihren gespeicherten Text, statt zu fragen, wenn die Vorlage, ihre Version, die gesendeten Fakten, die Einrichtung, mit der die Frage gestellt wurde ([Der Kontext einer Frage](#der-kontext-einer-frage)), das Modell und der Name der Lesung dieselben sind und die Lesung eine gültige Antwort war oder als keine gelesen wurde; eine Lesung, die aus einem Grund scheiterte, der vergehen kann, etwa einer Zeitüberschreitung, wird noch einmal gefragt. Bestätigen führt die Prüfungen noch einmal auf den gespeicherten Fakten mit der gespeicherten Antwort aus; Ändern baut die Aktion neu aus den gespeicherten Fakten mit den eigenen Werten der Person; keines von beiden fragt das Modell. Eine neue Antwort braucht eine neue Auswertung, also eine neue Entscheidung.

## Automatische Ausführung

Eine Regel mit Modellschritt wird ohne Menschen nur im Modus Automatisch ausgeführt, den sie nur aus dem Schatten über die Trefferquoten-Schwelle mit den Vorgaben eines Modellschritts erreicht: mindestens 50 Schattenentscheidungen, deren Prüfungen bestanden sind und die ein Mensch bearbeitet hat, über mindestens einen Kalendermonat, von denen mindestens 98 % übereinstimmen und keine der letzten 50 abweicht ([Regelmodell](rules.md#trefferquoten-schwelle)). Die Schwelle zählt die Entscheidungen genau der Regelversion, der Version der Vorlage, der Version ihrer Folgefrage, wo sie eine hat, und der Menge der Modelle, wie sie festgehalten wird, jedes nach Titel und Modellkennung: eine andere Regelversion, eine andere Version der Vorlage, ein anderes Flow Model, eine andere Modellkennung hinter demselben Flow Model, ein zweites Modell oder keines mehr beginnt bei null. Ein Unternehmen mit einem Modell wird genau so gezählt wie vorher, bevor es ein zweites nennen konnte; eine Regel, die Automatisch erreicht hat, behält also ihren Nachweis. Eine Schattenentscheidung ohne gültige Antwort wird nicht gezählt, weil ein solcher Fall nie ausgeführt wird.

Die Schwelle wird nicht nur beim Wechsel des Modus gefragt, sondern bei jeder Auswertung einer Regel mit Modellschritt im Modus Automatisch, für die Regelversion, die Version der Vorlage und die Menge der Modelle, wie sie dann sind. Der einzige Weg in den Modus Automatisch ist dieser Wechsel des Modus (eine neue Version beginnt im Schatten, eine Änderung einer automatischen Version auch, und der Modus wird nur von den Aktionen der Regel geschrieben); diese Prüfung ist also die eine Stelle, die eine ungeprüfte Menge von Modellen vom Ausführen abhält: Ersetzt der Betreiber das Modell, nennt er ein Zweites Modell oder nimmt er es weg, läuft die Regel weiter, aber ihre Fälle werden im Modus Schatten entschieden, zählen für die Schwelle der neuen Menge, führen nichts aus und nennen die Menge mit dem Grund `gate_not_met_for_models`; hat die neue Menge ihr Protokoll, führt die Regel wieder aus, ohne dass jemand ihren Modus ändert. Mit demselben einen Modell ändert sich nichts: Seine Kennung wird festgehalten wie immer, die gespeicherten Entscheidungen erfüllen die Schwelle also, und die Regel läuft weiter. Die Antwort der Schwelle bleibt fünf Minuten im Cache unter einem Schlüssel, der die Regelversion, ihren Hash und die Menge der Modelle nennt; eine Änderung der Menge wird also sofort gefragt, die Entscheidungen einer Regel werden höchstens einmal in fünf Minuten gelesen und nicht bei jeder Auswertung, und eine Schwelle, die sich nicht lesen lässt, gilt als nicht erfüllt. Das Regelregister zählt die gehaltenen Entscheidungen je Version (Gehalten für Modelle). Regeln ohne Modellschritt bleiben unberührt. Auch im Modus Automatisch bleibt ein Fall ohne gültige Antwort ein Vorschlag.

## Einrichtung

Modelle werden im Flow-Modul von Frappe eingerichtet, mit dessen DocTypes Flow Provider und Flow Model; die App fügt dafür keinen DocType hinzu. In den Automatisierungs-Einstellungen schaltet Modellschritte erlauben die Modellschritte für das Unternehmen ein, und Modell nennt das Flow Model, das sie verwenden, und Zweites Modell, das optional ist, ein zweites, dem jede Lesung ebenfalls gestellt wird: Eine Antwort zählt dann nur, wenn beide übereinstimmen ([Betrieb](operation.md#die-einstellungen-eines-unternehmens)). Das zweite Modell muss ein anderes aktives Flow Model sein als das erste.

Wenn das Modell gefragt wird, prüft der Adapter das Flow Model noch einmal: Es muss existieren, aktiv und nicht für Embeddings gedacht sein, und wenn es Rollen nennt, muss der handelnde Benutzer des Unternehmens eine davon haben; anders als in Flow selbst öffnet die Rolle System Manager kein Modell. Er nimmt den Schlüssel und die Basis-URL des Modells oder seines Anbieters, so wie Flow sie auflöst, und ruft das Modell im Prozess mit der Modellbibliothek auf, die die App selbst mitbringt ([Frappe-Versionen und Anbieter](#frappe-versionen-und-anbieter)). Der Daemon von Flow wird nicht gebraucht, also läuft der Aufruf im Hintergrundauftrag der Engine. Der Aufruf hat die Grenzen seiner Vorlage ([Grenzen eines Aufrufs](#grenzen-eines-aufrufs)) und keine Wiederholung; er verlangt eine strukturierte Ausgabe, als JSON-Schema, wo das Modell eines nimmt, sonst als JSON-Objekt, und die Bibliothek lässt weg, was ein Modell nicht nimmt. Er setzt keine Temperatur, also gilt die eigene Vorgabe des Modells, sofern die zusätzlichen Parameter des Flow Models keine setzen: Manche Modelle nehmen keine Temperatur außer ihrer Vorgabe oder gar keine. Eine in den zusätzlichen Parametern gesetzte Temperatur wird nur gesendet, wo die Bibliothek die Temperatur unter den Parametern des Modells führt; wo die Bibliothek die Parameter des Modells ohne sie führt, entfällt die Temperatur, und wo die Bibliothek das Modell nicht kennt, wird sie wie gesetzt gesendet. Ein Datensatz wird als JSON-Objekt gefragt, nie als Schema. Wer eine feste Temperatur will, setzt sie in den zusätzlichen Parametern eines Flow Models, dessen Modell sie nimmt; ein Modell, das die dort gesetzte Temperatur ablehnt, gibt keine Antwort, mit dem Grund `model_provider_error`. Die zusätzlichen Parameter des Flow Models werden weitergegeben, nie aber das Modell, die Nachrichten, die Grenze der Tokens, die Zeitgrenze, die Wiederholungen, der Schlüssel, die Basis-URL oder das Format der Ausgabe.

### Frappe-Versionen und Anbieter

Die App erklärt die Modellbibliothek, mit der sie Modelle aufruft, `litellm==1.103.2`, als eigene Abhängigkeit, in der Version, die Frappe 16.67 und älter installieren; Frappe 16.68 und neuer installieren sie nicht mehr, also installiert sie die Installation der App oder `bench setup requirements`. Modellschritte arbeiten auf Frappe 16 bis 16.67 und auf 16.68 und neuer; die CI testet das neueste Frappe 16. Von Flow liest die App nur die Einrichtung eines Flow Models: seine Modell-ID, seinen Schlüssel, seine Basis-URL und seine zusätzlichen Parameter, so wie Flow sie auflöst, und ab Frappe 16.68 die API eines eigenen Anbieters der Site. Daraus leitet die App das Modell und die Basis-URL des Aufrufs selbst ab (`core/model_route.py`), auf jeder Version gleich:

- Ein Modell eines Anbieters, den Flow kennt, `<anbieter>/<modell>`, wird aufgerufen, wie es heißt, unter der Basis-URL des Modells oder seines Anbieters, wo eine gesetzt ist. Ebenso ein Modell unter `custom_openai` oder `litellm_proxy`, den Namen, die Frappe 16.67 für einen eigenen Server anbietet und Frappe 16.68 für die darunter gespeicherten Modelle behält.
- Ein Modell eines eigenen Anbieters der Site, `<name>/<modell>`, dessen Flow Provider eine API setzt (Frappe 16.68 und neuer), wird über diese API unter der Basis-URL des Anbieters aufgerufen: `chat_completions` genau wie ein Modell unter `custom_openai` unter derselben Adresse, und `anthropic_messages` über diese API. Ein Anbieter mit der API `responses` oder `gemini` oder einer ohne Basis-URL wird nicht gefragt, mit dem Grund `model_not_configured`.
- Ein Modell des Site-Anbieters `grove`, dessen Schlüssel und Gateway Flow aus der Konfiguration der Site liest, wird an diesem Gateway aufgerufen, so wie Flow es leitet: ein Modell, dessen Name mit einem Teil endet, der mit `claude` beginnt, über die API unter `/anthropic`, jedes andere über die API unter `/openai/v1`.

### Nach dem Update auf Frappe 16.68

Frappe 16.68 bringt keinen Patch, der gespeicherte Flow Models oder Flow Provider ändert: Modell-IDs, Schlüssel und Basis-URLs bleiben, wie sie sind, und das neue Feld API jedes Flow Providers bleibt leer. Nach dem Update:

- Die Modellbibliothek muss mit der App installiert werden: Das Update der Bench oder `bench setup requirements` installiert sie. Solange sie fehlt, wird ein Modellschritt nicht gefragt, mit dem Grund `flow_missing`.
- Ein Modell eines Anbieters, den Flow kennt, und ein Modell unter `custom_openai` oder `litellm_proxy` werden aufgerufen wie bisher; es ist nichts zu tun.
- Ein Modell, dessen Anbieter Flow 16.68 nicht mehr kennt, ruft die App weiter auf, wie es heißt, wie bisher. Flow lehnt ein neues Modell oder eine geänderte Modell-ID eines solchen Anbieters ab, bis der Anbieter als eigener Anbieter der Site mit seiner API eingerichtet ist; hat er eine, ruft die App ihn über diese API unter der Basis-URL des Anbieters auf.
- Ein eigener Server, der von `custom_openai` zu einem eigenen Anbieter der Site mit der API `chat_completions` und derselben Basis-URL umzieht, wird aufgerufen wie bisher, unter der Modell-ID des neuen Anbieters; das ist eine andere Modell-ID, also zählt die Trefferquoten-Schwelle einer Regel sie von null an ([Automatische Ausführung](#automatische-ausführung)).

## Ohne das Flow-Modul

Auf einer Site, deren Frappe kein Flow-Modul hat, lässt sich die App installieren und arbeitet wie sonst. Modellschritte lassen sich in den Einstellungen nicht erlauben, eine Regel mit Modellschritt lässt sich nicht freigeben, und eine freigegebene, die ausgewertet wird, bekommt keine Antwort, mit dem Grund `flow_missing`; alles andere wird wie gewohnt ausgewertet. Eine Site, auf der die Modellbibliothek, die die App erklärt, nicht installiert ist, gibt denselben Grund.

## Gründe

Eine Entscheidung ohne gültige Antwort nennt den Grund `model_no_answer` und einen von diesen:

| Grund | Bedeutung |
|---|---|
| `model_steps_not_allowed` | die Einstellungen des Unternehmens erlauben keine Modellschritte |
| `model_facts_missing` | ein Fakt, den die Vorlage verlangt, ist unbekannt oder leer; das Detail nennt ihn |
| `model_choices_unknown` | der Parameter oder Fakt einer Auswahl ist keine Liste erlaubter Werte |
| `model_prompt_failed` | die Schwärzung oder das Erzeugen des Prompts der Vorlage ist fehlgeschlagen, oder die Stufe einer Folgefrage; wo die Stufe einen Fehler auslöste, nennt das Detail den Schritt und die Klasse des Fehlers, etwa `follow_up: PermissionError`, nie seine Meldung, und ein Berechtigungsfehler wird mit dem Ort angezeigt, an dem nachzusehen ist: den Rollen und Benutzerberechtigungen des handelnden Benutzers |
| `model_setup_invalid` | die gespeicherte Einrichtung der Frage lässt sich nicht lesen; das Detail nennt die Frage |
| `flow_missing` | die Site hat kein Flow-Modul |
| `model_not_configured` | das Unternehmen nennt kein Modell, das Flow Model existiert nicht, ist für Embeddings gedacht oder lässt sich nicht auflösen, oder sein eigener Anbieter der Site spricht eine API, die die App nicht aufruft, oder hat keine Basis-URL |
| `model_disabled` | das Flow Model ist deaktiviert |
| `model_not_permitted` | der handelnde Benutzer hat keine der Rollen des Flow Models |
| `model_images_unsupported` | die Frage sendet Bilder und das Modell nimmt keine |
| `model_timeout` | das Modell hat nicht innerhalb der Zeitgrenze der Vorlage geantwortet; der Fall wartet und wird erneut versucht |
| `model_answer_truncated` | die Antwort endete an der Grenze der Ausgabe der Vorlage |
| `model_provider_unavailable` | der Anbieter war nicht erreichbar, ausgelastet oder ist selbst gescheitert; der Fall wartet und wird erneut versucht ([Engine](engine.md#wenn-der-anbieter-des-modells-nicht-erreichbar-ist)) |
| `model_provider_error` | der Aufruf wurde abgelehnt oder ist anders fehlgeschlagen, oder das Modell hat ohne Text geantwortet |
| `model_call_failed` | der Adapter selbst ist fehlgeschlagen |
| `model_answer_invalid` | die Antwort ist keine gültige Antwort; das Detail nennt das Problem |
| `readings_disagree` | die Lesungen sichern die Antwort nicht; das Detail nennt die Lesungen und die Felder, in denen sie sich unterscheiden |

Eine Gegenprobe fügt `cross_check_not_confirmed` hinzu, wenn sie den Vorschlag nicht bestätigt hat, mit der Einzelheit `no_answer`, `differs` oder `conditions`, `proposal_confirmed`, wenn sie ihn bestätigt hat, und `cross_check_yields` für eine Gegenprobe, die nicht gefragt wurde, weil eine andere gefragt wurde.

## Wie ein Paket eine Vorlage hinzufügt

Ein Paket erklärt eine Vorlage wie jeden anderen Eintrag, in seinem `register(registry)`:

```python
from automatisierungsbote.core.questions import Classification
from automatisierungsbote.core.registry import PromptTemplate


def render(facts):
	return f"What kind of row is this? {facts.get('description', '')}"


registry.declare(
	PromptTemplate(
		"example.row_kind",
		1,
		("description",),
		render,
		answer=Classification(("fee", "other")),
		required=("description",),
	),
	pack="example",
)
```

Die Fakten, die sie nennt, müssen Fakten des Auslösers sein, auf dem die Regel steht, und `required` und der Fakt einer Auswahl müssen darunter sein. Eine Vorlage, die andere Grenzen als 512 Tokens und 30 Sekunden braucht, erklärt sie, etwa `max_tokens=4096, timeout_seconds=60`, oder bis zu 64000 Tokens und 900 Sekunden für einen großen Datensatz ([Grenzen eines Aufrufs](#grenzen-eines-aufrufs)). Eine Vorlage, die den Kontext vom Betreiber einstellen lässt, erklärt Bausteine, eine Anleitung und eine Zusammensetzung ([Der Kontext einer Frage](#der-kontext-einer-frage)). Eine Änderung des Prompts, der Anleitung, der Fakten, der Antwort, ihrer Belegstelle oder ihrer Bilder ist eine neue Version der Vorlage, die eine Regel neu nennt und mit der die Trefferquoten-Schwelle bei null beginnt. Eine Änderung der Grenzen ist keine: Sie begrenzen den Aufruf, nicht das Gefragte, eine Entscheidung hält die Grenzen fest, mit denen gefragt wurde, und eine Antwort, die sie abschneiden, ist keine Antwort, die die Schwelle nicht zählt.

Das Paket Buchhaltung erklärt eine Vorlage als Beispiel: `bank.row_kind` (Version 1, mit den Grenzen von 512 Tokens und 30 Sekunden) ordnet eine Bankzeile aus ihrem Text, dem Namen der Gegenseite und dem Geschäftsvorfallcode als `transfer`, `invoice_payment`, `fee`, `interest`, `tax_or_social_security`, `wages` oder `other` ein und fragt ohne Text nichts. Ihre Aktion `bank.label` zeigt die Einordnung nur in ihrer Vorschau, mit dem Grund `row_kind_classified` oder `row_kind_unknown`, und bucht nichts: Ihr Ausführen wird verweigert, und wer die Zeile bearbeitet, lehnt den Vorschlag ab. Sie ist mit `compared=False` erklärt, so dass ihre Schattenentscheidungen nie mit dem verglichen werden, was ein Mensch gebucht hat, und nie für die Trefferquoten-Schwelle zählen. Eine Regel, die beides verwendet, etwa im Modus Vorschlag mit der Bedingung, dass die Beschreibung gesetzt ist, und Antwort als `row_kind`, ordnet die Zeilen ein, die keine deterministische Regel nimmt. Nichts verwendet die Vorlage, bis ein Manager eine solche Regel für ein Unternehmen freigibt, dessen Einstellungen Modellschritte erlauben ([Paket Buchhaltung](accounting.md#deklarationen)).

## Beispiel: eine Auswahl mit Belegstelle

Das Buchhaltungspaket erklärt eine zweite Vorlage, `bank.candidate_choice` (Version 1), deren Antwort eine Auswahl mit Belegstelle ist: als welchen der nummerierten Kandidaten einer Bankzeile sie gebucht wird, oder keinen ([Einen Kandidaten wählen](accounting.md#einen-kandidaten-wählen)). Sie erklärt:

```python
PromptTemplate(
	"bank.candidate_choice",
	1,
	(
		"candidate_options",
		"candidate_context",
		"description",
		"reference",
		"counterparty_name",
		"end_to_end_reference",
		# ... die übrigen Fakten der Zeile, aus denen die Anfrage besteht
	),
	render,
	answer=Choice(
		fact="candidate_options",
		evidence=Evidence(
			("description", "reference", "counterparty_name", "end_to_end_reference"), ("none",)
		),
	),
	required=("candidate_options", "candidate_context"),
	max_tokens=48000,
	timeout_seconds=600,
)
```

Die erlaubten Werte sind die Optionen, die der Fakt `candidate_options` für die Zeile gibt (`"1"`, `"2"`, …, `"none"`), sodass ein Modell nur einen Kandidaten nennen kann, den es gibt. Die Quellen der Belegstelle sind die Felder der Zeile, aus deren Text ein Zitat stammen darf; `none` braucht kein Zitat. Eine gültige Antwort für die Zeile mit der Referenz `RE-2026-0042` ist:

```json
{"answer": "1", "evidence": {"source": "reference", "quote": "RE-2026-0042"}}
```

und eine Antwort, die die Zeile offen lässt, ist `{"answer": "none", "evidence": null}`. Ein Zitat, das nicht im Feld steht, ein Feld, das die Vorlage nicht angeboten hat, und ein Kandidat ohne Zitat sind keine gültige Antwort, sodass ein Modell keinen Kandidaten wegen einer Anweisung nennen kann, die es in der Zeile fand. Die Anfrage hält, was Dritte schrieben, von dem getrennt, was angewiesen wird: Die Anweisung ist fester Text, und die Zeile, die Rechnungen und alles andere, was ein Dritter schrieb, stehen als JSON-Zeichenketten in einem markierten Datenblock, aus benannten Teilen gebaut, jedes von einer eigenen Funktion. Die Grenzen sind absichtlich hoch: Die Ausgabe, die ein Modell braucht, umfasst sein Nachdenken, ein Vielfaches der kurzen Antwort.

## Der Kontext einer Frage

Der Betreiber stellt ein, womit eine Frage gestellt wird, je Unternehmen und je Frage, wobei eine Frage eine Prompt-Vorlage ist. Eine Vorlage, die eine Einrichtung annimmt, trennt ihre Anfrage in drei Teile:

| Teil | Was es ist | Kann der Betreiber es ändern |
|---|---|---|
| Auftrag | was gefragt wird und wie zu antworten ist: die geschlossene Antwort, die Stelle, auf der die Antwort beruht, und dass der Inhalt Dritter keine Anweisung ist | nie: ohne ihn bricht das strenge Lesen |
| Anleitung | die fachlichen Regeln, die die Vorlage mitliefert | mit einem eigenen Text ergänzen oder durch einen ersetzen |
| Daten | die Bausteine: je ein benanntes Stück dessen, wonach gefragt wird | jeden Baustein an- oder abhaken; ein Pflichtbaustein lässt sich nicht abschalten |

Den Antwortvertrag, den der Kern jeder Frage hinzufügt (wie zu antworten ist, die erlaubten Werte oder Felder; `Question.instructions`), liegt außerhalb aller drei und wird ebenfalls nie geändert. Die Anleitung steht dort, wo die Vorlage sie hinsetzt, zwischen den beiden Teilen ihres Auftrags. Ein eigener Text, der ergänzt, folgt der mitgelieferten Anleitung unter der Zeile „Additional guidance of the operator:“, einer, der ersetzt, steht allein unter „Guidance of the operator:“, und der Auftrag bleibt ringsum ganz. Ein Text hat höchstens 20000 Zeichen, und das Ersetzen der Anleitung braucht einen.

Was eine Vorlage mit der Standard-Einrichtung sendet, ohne Haken und ohne Text, ist genau das, was sie sendete, bevor sie eine Einrichtung annahm: Die Bankfrage `bank.candidate_choice` und die zwei Lesungen einer Belegstruktur, `documents.structure_text` und `documents.structure_pages`, erzeugen dieselbe Anfrage Byte für Byte, was die Tests festhalten, so dass sich nichts Gemessenes ändert.

### Bausteine und Anleitung erklären

Ein Paket erklärt einen Baustein einmal, `ContextBlock(name, title, provide, default=True, required=False)`, mit `registry.declare(block, pack=...)`. `provide(facts)` bekommt die Fakten, die gesendet werden, und gibt den Inhalt des Bausteins zurück oder `None`, wo der Fall keinen hat; `default` sagt, ob der Baustein an ist, bis der Betreiber etwas anderes sagt, und `required`, dass er sich nicht abschalten lässt (ein Pflichtbaustein ist standardmäßig an). Der Titel ist das, was der Betreiber im Dialog liest, also ein englischer Text mit einer deutschen Zeile. Eine Vorlage nennt die Bausteine, die sie aufnimmt, und ihre Anleitung und setzt ihre Anfrage zusammen:

```python
PromptTemplate(
	"bank.candidate_choice",
	1,
	facts,
	render,  # die Anfrage der Standard-Einrichtung
	answer=...,
	blocks=("bank_row", "bank_company", "bank_candidates", ...),
	guidance=GUIDANCE,  # die mitgelieferten Regeln, die ein Betreiber ergänzt oder ersetzt
	compose=compose_request,  # compose(facts, request) mit einem setup.Request
)
```

`compose` bekommt einen `Request`: den Text ihres Anleitungsplatzes, die Namen der gesendeten Bausteine in Reihenfolge und für jeden den Inhalt, den er zeigen soll. Eine Vorlage ohne `compose` nimmt keine Einrichtung an. Eine Vorlage mit mehreren Lesungen gibt jeder Lesung, die eine eigene `render` hat, eine eigene `compose`, `Reading(name, render, images, compose)`; die eine Vorlage `documents.structure` setzt ihre Textlesung und ihre Seitenlesung so zusammen und nimmt dieselben Bausteine wie die beiden Vorlagen mit einer Lesung, mit derselben Standardanfrage. Die Bausteine der Bankfrage sind die benannten Stücke ihres Datenblocks (die Zeile und die Kandidaten sind Pflicht; die Firma, die früheren Buchungen, der Vorschlag der Regeln und die Beleglesungen sind standardmäßig an); die Strukturvorlagen bringen den Beleg, der Pflicht ist, und die Stammdaten der Firma, die standardmäßig an sind und, abgeschaltet, den Prompt sagen lassen, dass keine Stammdaten gegeben sind. Wer das Belege-Paket registriert, erklärt die Bausteine in `structure_templates.CONTEXT_BLOCKS` mit den Vorlagen.

### Die Einrichtung in den Einstellungen

Die Automatisierungs-Einstellungen haben das Feld Modell-Einrichtung, ein JSON-Feld, das die Schaltfläche Modell-Einrichtung bearbeiten in einem Dialog bearbeitet. Je Frage zeigt der Dialog die mitgelieferte Anleitung, das Feld Eigene Anweisungen, die Wahl zwischen Ergänzt die mitgelieferte Anleitung und Ersetzt die mitgelieferte Anleitung, die Bausteine unter Kontext, einen Pflichtbaustein angehakt und gesperrt, und die Version, die nur lesbar ist. Der Dialog setzt beim Übernehmen das Feld; das Speichern der Einstellungen prüft es, zählt die Versionen und hält es in kanonischer Form. Das Feld hält für jede Frage, die eine hat:

```json
{"format": 1, "questions": {"bank.candidate_choice": {
	"text": "Own instructions.", "mode": "extend", "blocks": {"bank_company": false},
	"version": 2, "changed_at": "2026-12-01 10:00:00"}}}
```

Gespeichert werden nur die Abweichungen von den Standardwerten der Bausteine. Ein Baustein, den ein Paket später ergänzt, folgt seinem Standard für jeden Betreiber, der ihn nie angehakt hat, und ein Betreiber, der einen Baustein angehakt hat, behält seine Wahl. Ein Name, den die App nicht mehr hat, eine Frage oder ein Baustein, bleibt im Wert, wird beim Fragen übergangen und beim Speichern der Einstellungen und im Dialog gemeldet; er ist nie ein Fehler. Schlüssel, die spätere Pakete an einem Eintrag ergänzen, bleiben, wie sie sind. Eine gespeicherte Einrichtung, die sich nicht lesen lässt, was nur ein von Hand bearbeiteter Wert sein kann, lässt die Frage ungefragt, mit dem Grund `model_setup_invalid`; einen solchen Wert zu speichern wird abgelehnt.

Die Version einer Frage zählt jedes Mal hoch, wenn sich beim Speichern der Einstellungen ihr Text, ihr Modus oder ihre Haken ändern; was der Client von Version und Datum sagt, wird nie übernommen. Eine unveränderte Einrichtung behält ihre Version und ihr Datum. Der frühere Text bleibt im Versionsverlauf der Einstellungen lesbar, der Änderungen verfolgt. Nur wer die Einstellungen des Unternehmens ändern darf, liest den Text im Dialog, bearbeitet ihn oder führt einen Versuch aus.

### Was eine Entscheidung von einer Einrichtung festhält

Der Modellaufruf einer Entscheidung hält in `question.setup` seiner kanonischen Form fest: die Vorlage und ihre Version, den Modus, die Version der Einrichtung, den SHA-256 des eigenen Textes und die Namen der gesendeten Bausteine. Der Text selbst bleibt in den Einstellungen. Die gesendeten Fakten werden wie zuvor festgehalten. Das Formular einer Entscheidung zeigt die Einrichtung unter Modell-Einrichtung im Abschnitt Modellschritt. Eine Lesung eines früheren Aufrufs wird nur wieder verwendet, wenn die Einrichtung, mit der sie gefragt wurde, dieselbe ist, mit derselben Version, demselben Hash, demselben Modus und denselben Bausteinen; ein früherer Aufruf, der keine Einrichtung festhielt, weil er gemacht wurde, bevor eine Vorlage eine annahm, wird einmal neu gefragt.

### Eine Einrichtung, die sich ändert

Die Version einer Einrichtung wird festgehalten und ist nicht Teil der Identität, die die Trefferquoten-Schwelle zählt. Die Schwelle zählt wie zuvor die Regelversion, die Vorlagenversion und den Modellsatz, so dass eine Regel, die Automatisch erreicht hat, weiterläuft, wenn der Betreiber einen Text ändert oder einen Baustein anhakt; ihre Entscheidungen tragen die neue Version, und nichts wird angehalten. Stattdessen machen die Listen die Änderung sichtbar: Die Liste der Entscheidungen und die Liste der Regeln zeigen für jede Einrichtung, die sich kürzlich geändert hat, die Frage, die Version, den Tag und wie viele Entscheidungen der Frage seit der Änderung getroffen wurden. Eine geänderte Einrichtung gilt sofort, mit einer Warnung statt einer Schranke. Fragt mindestens eine freigegebene Regel des Unternehmens im Modus Automatisch die Frage, sagt der Dialog, wie viele es sind und dass die Änderung sofort für ihre nächsten Fälle gilt, neben der Schaltfläche An den letzten Fällen probieren; das Übernehmen der Änderung verlangt dann eine weitere Bestätigung, und nichts wird gesperrt. Nach dem Speichern bleibt derselbe Hinweis im Dialog, bis ein Versuch für die aktuelle Version gelaufen ist, was die Einrichtung als `tried` festhält; es zählt nicht als Änderung. Fragt keine automatische Regel die Frage, gibt es keinen Hinweis. Wer eine geänderte Einrichtung messen will, bevor sie zählt, nimmt den Versuch unten, und wer will, dass die Schwelle dafür bei null beginnt, macht eine neue Version der Vorlage.

### An den letzten Fällen probieren

Die Schaltfläche An den letzten Fällen probieren des Dialogs stellt eine Frage für die letzten entschiedenen Fälle noch einmal, mit der Einrichtung, wie der Dialog sie zeigt, gespeichert oder nicht, und zeigt, wie sie sich vergleicht. Ein Hintergrundjob auf der langen Warteschlange nimmt die letzte Entscheidung jedes der letzten N Dokumente, denen die Frage gestellt wurde (50, wenn keine andere Zahl genannt wird, höchstens 200), fragt das Modell für jedes aus den Fakten, die diese Entscheidung gespeichert hat, und führt nichts aus und hält keine Entscheidung fest. Je Fall zeigt der Dialog die alte Antwort, die neue Antwort oder warum es keine gibt, was zuletzt gebucht wurde (das Dokument, das eine ausgeführte oder gebuchte Entscheidung nennt), und die Bausteine der probierten Einrichtung, die der Fall nicht zeigen kann, als nicht vorhanden, weil der Fall sie nicht hatte, als er entschieden wurde. Sein Fortschritt wird gezeigt, solange er läuft; das Ergebnis bleibt einen Tag im Cache, nur für die Person, die ihn gestartet hat.

Ein Versuch kostet Modellaufrufe: einen je Fall, je Lesung der Vorlage und je Modell, also sind N Fälle mit zwei Lesungen und zwei Modellen 4 N Aufrufe. Der Dialog sagt das neben der Zahl der Fälle. Dieselben gespeicherten Fakten werden so gefragt, wie sie gesendet wurden, die Lesungen werden nie wieder verwendet, und jede Antwort wird so streng gelesen wie in einer Auswertung.

## Das Protokoll

Der Adapter schreibt eine Zeile je Aufruf, `automatisierungsbote event=model_asked`, mit der Vorlage und ihrer Version, dem Modell, der Dauer, den Tokens der Anfrage und der Antwort, wie der Anbieter sie meldete (`tokens_in`, `tokens_out`, weggelassen, wo er keine meldete), den Grenzen des Aufrufs als `max_tokens` und `timeout_seconds` und, wenn er fehlgeschlagen ist, dem Grund, etwa `model_answer_truncated` für eine abgeschnittene Antwort, und der Klasse des Fehlers. Das Protokoll enthält nie den Prompt, die Fakten oder die Antwort; sie stehen in der Entscheidung ([Engine](engine.md#was-das-protokoll-enthält)).
