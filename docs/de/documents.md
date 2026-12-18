<!-- translated from docs/en/documents.md sha256 048b75110381929ddc1739becc535a2fccb4fda4555da5c5778b51ae2c1ac306 -->
# Paket Belege

[English](../en/documents.md)

Das Paket Belege (`automatisierungsbote/packs/documents/`) ist die Kette von einer Datei, die im Eingangsordner ankommt, bis zur Eingangsrechnung. Diese Seite beschreibt die ganze Kette: den Eingang (die Ordner, wie eine Datei zum Fall wird, zu welchem Unternehmen und welchem Tag sie gehört, wie Dateien, die zusammen ankommen, ein Fall sind), wie die Lesungen eines Belegs zu einem Datensatz gesichert werden, das Konto jeder Zeile, die zwei Fragen als eine Kette und was die Aktionen, die Prüfungen, der Vergleicher und die Starterregeln daraus machen, mit dem, was eine Person bei jedem Ausgang sieht.

Das Paket heißt „Documents“ („Belege“ auf Deutsch). Es ist in `packs/documents/__init__.py` registriert, das in einer Funktion je Teil der Kette nennt, was der Teil erklärt (`intake_declarations` für den Eingang), sodass ein Teil hinzukommt, indem seine Funktion in `declarations` genannt wird. Es erklärt den Auslöser `documents.file_received`, die Faktenquellen `documents.intake` und `documents.document`, die Prompt-Vorlagen `documents.structure` und `documents.line_accounts` und die Kontextbausteine beider (`question_declarations`), und die Aktionen, die die Rechnung entwerfen, einen Beleg anhängen und ihn ablegen, mit ihren Prüfungen und dem Vergleicher (`action_declarations`: [Aktionen](#aktionen), [Prüfungen](#prüfungen), [Der Vergleicher](#der-vergleicher)); seine Regeln sind die [Starterregeln](#die-starterregeln), die ein Unternehmen lädt.

## Die Ordner

Der Eingang nutzt zwei Ordner des Dateimanagers, beide privat. Sie entstehen bei der Installation der App und, auf einer Site, die die App schon vorher hatte, durch den Patch `make_incoming_folders` bei der nächsten Migration; ein vorhandener Ordner bleibt, wie er ist.

- **Incoming Documents** (deutscher Titel „Belegeingang“) ist der Ort, an dem Dateien ankommen.
- **To Clarify** (deutscher Titel „Zu klären“) liegt darin und nimmt eine Datei auf, die der Eingang nicht einordnen konnte, mit einem Kommentar an der Datei, der den Grund nennt. Nichts darin ist ein Fall. Wer eine Datei zurück in den Eingangsordner legt, lässt sie vom nächsten Durchlauf aufnehmen.

Die Ordner sind gewöhnliche Files mit `is_folder`; die App fügt weder einen DocType noch ein Feld hinzu. Der deutsche Titel kommt aus der Übersetzung des Ordnernamens, nicht aus einem zweiten Ordner. Wird die App entfernt, nimmt sie die beiden Ordner mit, wenn nichts darin liegt, und lässt die Dokumente einer Person unangetastet.

Unter dem Eingangsordner gilt:

- ein Unterordner, der genau so heißt wie ein Unternehmen, ist der **Ordner dieses Unternehmens**;
- jeder andere Unterordner, direkt unter dem Eingangsordner oder unter dem Ordner eines Unternehmens, ist ein **Bündel** ([unten](#bündel));
- eine Datei, die im Eingangsordner oder im Ordner eines Unternehmens selbst liegt, ist ein Bündel aus einer Datei.

## Welche Datei ein Fall ist

Ein File, das in den Eingangsordner eingefügt wird, startet über das Einfüge-Ereignis (`after_insert`, [Engine](engine.md#der-hook)) eine Auswertung. Der Filter des Auslösers liest nur die eigenen Felder der Datei: Sie ist ein Fall, wenn sie kein Ordner ist, an keinem Datensatz hängt und im Eingangsordner oder darunter liegt, aber nicht in To Clarify. Die App schreibt nie in den Eingangsordner; eine Seite, die sie erzeugt, oder eine Datei, die sie an einen Datensatz hängt, hängt dort oder liegt woanders und ist daher nie ein Fall. In einem Bündelordner fragt der Filter einmal die Datenbank, um zu erfahren, ob die Datei ihr Bündel anführt.

Eine Datei, die ein Bündel aus einer Datei ist, ist kein Fall, wenn sie eine frühere Datei kopiert (`intake_site.copy_of`): eine Datei desselben Inhalts (ihr Inhalts-Hash), vor ihr angelegt, die ohne Anhang im selben Ordner liegt oder Gegenstand einer Entscheidung ist. Wird ein Dokument zweimal geschickt, wie es ein erneut auslösender Webhook oder eine Person tut, die es noch einmal hochlädt, entsteht so ein Fall und nicht zwei. Die Kopie bleibt, wo sie ist, mit einem Kommentar, der die frühere Datei nennt, und der Nachlauf lässt sie liegen. Eine Kopie in einem anderen Ordner einer Datei ohne Entscheidung ist ein eigener Fall, damit dieselbe Datei in den Ordnern zweier Unternehmen beide erreicht.

## Unternehmen und Tag

Ein File hat weder ein Unternehmen noch ein Datum, daher berechnet der Auslöser beides. Das Paket ist für die Unternehmen aktiv, deren Einstellungen Modellschritte erlauben; sie sind die **Kandidaten**.

- **Das Unternehmen, in dem der Beleg beginnt.** Bei einem Kandidaten dieses Unternehmen. Bei mehreren: das Unternehmen, in dessen Ordner die Datei liegt (ein Unterordner des Eingangsordners, der genau so heißt wie das Unternehmen und den das Paket nie selbst anlegt; die Upload-Aktion des Pakets legt in den Ordner des Unternehmens ab, das die Person gewählt hat); sonst, für eine Datei im Eingangsordner und für einen Eintrag der Upload-Warteschlange des Frameworks, das Standardunternehmen der Person, die hochgeladen hat, also das Unternehmen, das ERPNext selbst in eine neue Eingangsrechnung dieser Person einträgt (ihr Standard, sonst der globale Standard), sofern es ein Kandidat ist. Nennt nichts davon ein Unternehmen, beginnt der Beleg nicht: Eine Datei wird beim Einfügen nach To Clarify verschoben, mit einem Kommentar, der den Grund nennt (`company_unknown` oder `company_none`), und ein Eintrag der Upload-Warteschlange wartet mit einem Kommentar, der das sagt; keine Auswertung beginnt.
- **Das Unternehmen, zu dem der Beleg gehört.** Nach der Lesung wird der Vergleich „an das Unternehmen gerichtet“ der festen Regeln für jeden Kandidaten gemacht (nach USt-IdNr. oder Namen, Rechtsform beiseite). Ist der Beleg an das Unternehmen gerichtet, in dem er begann, bleibt er, auch wo andere Kandidaten diese USt-IdNr. teilen (parallel geführte Kopien einer Rechtseinheit). Ist er an genau einen anderen Kandidaten gerichtet, zieht der Fall um: Er wird in diesem Unternehmen noch einmal ausgewertet, mit dessen Regeln, Konten, Steuervorlagen, Lieferanten und Historie, und nur diese Entscheidung wird festgehalten; sie sagt, für welches Unternehmen die Datei hochgeladen wurde und an welches sie gerichtet ist (die Zeile *Unternehmen des Belegs*). Ist er durch eine gemeinsame USt-IdNr. an mehrere Kandidaten gerichtet und der Anfang gehört nicht dazu, wird er gehalten (`addressee_ambiguous`), und die Entscheidung nennt die Kandidaten. Ist er an keinen gerichtet, hält ihn die festen Regeln wie bisher. Ein Umzug geschieht nie still. Ein [weiterer Name](#weitere-namen-des-unternehmens) ist für ein Unternehmen hinterlegt: Ein Beleg, dessen gedruckten Namen ein anderer Kandidat hinterlegt hat, bleibt nicht bei einem Unternehmen, das nur ebenso heißt und dazu eine Rechtsform trägt oder den Namen auch hinterlegt hat; er wird als mehrdeutig angehalten, außer beide teilen sich die USt-IdNr.
- **Die Lesung wird nicht wiederholt.** Die Lesung eines Belegs ist eine Tatsache über den Beleg: Sie wird im anderen Unternehmen wieder verwendet, wo die Modelle und ihre Einstellung gleich sind (`PromptTemplate.company_facts` hält die Stammdaten des Unternehmens, in dem die Lesung gefragt wurde, aus dem Vergleich heraus). Wo die Modelle der beiden Unternehmen sich unterscheiden, wird die Lesung mit den Modellen des Unternehmens, zu dem der Beleg gehört, noch einmal gefragt, weil das Tor seiner Regeln die Lesungen dieser Modelle zählt. Ein Beleg, der eine E-Rechnung ist, wird aus seinen Daten gelesen und kostet keine Lesung. Ein PDF ohne Daten wird einmal gelesen, in dem Unternehmen, in dem es begann, und das ermöglicht, dass der Empfänger entscheidet.
- **Hat das Unternehmen, in dem der Beleg beginnt, keine Regel, die Belege liest,** kommt die Maschine nie bis zur Lesung, und der Beleg zieht nicht um.
- **Tag:** der Tag, an dem die Datei ankam, also an dem sie angelegt wurde. Für ihn gilt die Einstellung Auswerten ab des Unternehmens wie für jedes Dokument.

Für den Durchlauf nennt der Auslöser eine Abfrage (`Trigger.missed`): die Dateien, die ab dem Tag in Auswerten ab im Ordner des Unternehmens angekommen sind und, wo das Unternehmen ein Kandidat ist, die in keinem Ordner eines Unternehmens und die Dateien der Upload-Warteschlange; die Engine fügt den Ausschluss der Dateien mit Entscheidung hinzu und fragt Filter und Unternehmen für jede noch einmal, sodass der Durchlauf eines Unternehmens nur die Belege nimmt, die in ihm beginnen.

## Bündel

Dateien, die zusammen ankommen, sind ein Fall, nicht mehrere: Ein PDF und eine getrennte XML-Datei derselben Rechnung sind ein Beleg. Ein Bündel hat keinen eigenen Datensatz. Es ist der Unterordner mit den Dateien darin, und der **Anführer** ist die erste Datei des Ordners nach dem Zeitpunkt, zu dem sie angelegt wurde, und dann nach ihrem Namen; von zwei Dateien mit genau demselben Zeitpunkt führt also die mit dem niedrigeren Namen. Hook, Auftrag und Durchlauf ordnen den Ordner so, daher hat ein Bündel einen Anführer und bekommt eine Entscheidung. Nur der Anführer ist ein Fall; die Auswertung liest die anderen Dateien als seine Mitglieder und hält sie in der Entscheidung fest, sodass eine Entscheidung das Bündel abdeckt.

Wie Dateien in einen Ordner kommen:

- **Hochladen von der Liste der Eingangsrechnungen:** Die Aktion Belege hochladen sendet alle Dateien eines Hochladens in einer Anfrage, und der Server legt sie in einer Transaktion in einem neuen Unterordner des Ordners des Unternehmens ab, `Upload <Datum> <Uhrzeit> <Kennung>`, sodass die Auswertung, die auf das Commit folgt, das ganze Bündel sieht.
- **Ein Unterordner, den eine Person anlegt:** Dateien, die nacheinander in einen Unterordner gelegt werden, sind ein Bündel; der Anführer ist die erste davon. Ein solches Bündel wird nicht ausgewertet, während seine Dateien ankommen: Der Hook plant nichts dafür ein, und es wird erst ausgewertet, wenn 3 Minuten lang keine Datei in den Ordner gekommen ist (`SETTLE_SECONDS`), und zwar vom nächsten Durchlauf. Eine Datei, die nach der Auswertung des Anführers ankommt, gehört zu einem Bündel, das schon eine Entscheidung hat, und wird nicht von selbst noch einmal ausgewertet.
- **Später die Anhänge einer E-Mail** ([unten](#der-e-mail-weg)).

### Was jede Datei eines Bündels ist

Die Entscheidung hält zu jeder Datei des Bündels ihr File, ihren Namen, den SHA-256 ihres Inhalts, ihre Rolle und, wo es einen gibt, den Grund fest (`bundle_files`). Die Rolle bestimmt der Leser für E-Rechnungen (`einvoice.read`):

- `data`: eine XML-Datei, die eine E-Rechnung nach EN 16931 ist (CII oder UBL);
- `embedded_data`: ein PDF, das eine solche XML trägt;
- `unreadable_data`: eine XML-Datei, die nicht gelesen werden kann; der Grund ist der des Lesers (`not_xml`, `doctype`, `not_an_einvoice`, `too_large` oder `no_content` für eine Datei, die nicht gelesen wurde);
- `document`: ein PDF ohne XML oder ein Bild; ein PDF, dessen eingebettete XML nicht gelesen werden kann, ist ebenfalls ein `document`, mit dem Grund des Lesers (`not_xml`, `doctype`, `not_an_einvoice`), weil das PDF der Beleg ist, den es zeigt, und als solcher gelesen wird;
- `other`: alles andere.

Eine XML-Datei, die nicht gelesen werden kann, lässt das Bündel nie stillschweigend durch: Das Bündel wird mit dem Code `xml_unreadable` gehalten, das ist der Fakt `bundle_hold`. Ein Bündel mit mehr als 50 Dateien wird bis 50 gelesen und mit `bundle_too_large` gehalten. Ein PDF mit seiner getrennten XML nach Nummer und Summen zu paaren und was zu tun ist, wenn sie abweichen, gehört zu den Teilen, die lesen und entscheiden; die Rollen sind ihr Ausgangspunkt.

### Fakten

| Fakt | Bedeutung |
|---|---|
| `intake_file_name` | Der Dateiname des Anführers. |
| `bundle_size` | Wie viele Dateien das Bündel hat. |
| `bundle_data_files` | Wie viele davon eine E-Rechnung tragen. |
| `bundle_files` | Die Dateien des Bündels als JSON, je mit File, Name, Rolle, Hash und Grund. |
| `bundle_hold` | Warum das Bündel gehalten wird: `xml_unreadable` oder `bundle_too_large`; sonst leer. |

### Von Hand ablegen

Legen Sie für jedes Bündel von Belegen einen eigenen Unterordner an (das PDF und die XML einer Rechnung oder die Anhänge, die zusammengehören) und legen Sie seine Dateien hinein. Das Bündel wird ausgewertet, sobald der Ordner 3 Minuten ruhig war, und der Durchlauf, der es aufnimmt, läuft alle 15 Minuten, sodass es zwischen 3 und 18 Minuten nach der letzten angekommenen Datei ausgewertet wird (im Mittel etwa 10 Minuten). Kommt eine Datei in den Ordner, beginnt das Warten von vorn, solange das Bündel noch keine Entscheidung hat. Eine einzelne Datei, die direkt in den Eingangsordner oder in den Ordner eines Unternehmens gelegt wird, und ein Hochladen von der Liste der Eingangsrechnungen werden sofort ausgewertet und warten nicht.

## Was mit einer Datei geschieht

1. Die Datei wird in den Eingangsordner eingefügt, durch ein Hochladen, durch den Dateimanager oder durch einen Patch. Kopiert sie eine frühere Datei, bekommt sie einen Kommentar, der diese Datei nennt, und mehr geschieht nicht. Lässt sich ihr Unternehmen nicht bestimmen, wird sie mit einem Kommentar nach To Clarify verschoben, und mehr geschieht nicht.
2. Sonst plant der Hook die Auswertung für nach dem Commit ein, für das Unternehmen und den Tag, die wie oben berechnet sind, außer für ein Bündel, das eine Person angelegt hat und das sich erst setzen muss; der Durchlauf plant alle 15 Minuten die Dateien ein, die der Hook verpasst hat, und die Bündel, die sich gesetzt haben.
3. Der Auftrag liest die Dateien des Bündels, gibt der Engine die obigen Fakten und wertet die Regeln des Unternehmens auf dem Auslöser `documents.file_received` aus.
4. Ist für den Auslöser keine Regel freigegeben, ist das Ergebnis die Entscheidung `none` mit dem Grund `no_rule_matches`: eine saubere Entscheidung, kein Fehler. Sie wird einmal für die Datei festgehalten, und weder der Durchlauf noch ein zweiter Blick auf offene Entscheidungen hält eine weitere fest, solange sich nichts ändert.

Startregeln, Vorlagen und Aktionen der Kette kommen mit den Teilen hinzu, die sie bauen; eine Regel auf diesem Auslöser wird wie jede andere geschrieben und freigegeben ([Regelmodell](rules.md)).

## Hochladen von der Liste der Eingangsrechnungen

Die Liste der Eingangsrechnungen hat die Aktion **Belege hochladen**. Ihr Dialog fragt nach dem Unternehmen (das Standardunternehmen des Benutzers ist voreingestellt) und nimmt mehrere Dateien, gewählt oder hineingezogen. Ein Hochladen nimmt höchstens 50 Dateien der Typen PDF, XML, PNG, JPEG und WEBP, jede höchstens 25 MB; eine Datei, die nicht angenommen wird, weist das ganze Hochladen ab, bevor etwas geschrieben wird. Die Methode `automatisierungsbote.documents_upload.upload_documents` braucht das Recht, Eingangsrechnungen anzulegen und das Unternehmen zu lesen, und legt die Dateien als private Files im neuen Bündelordner ab.

## Welche Dateien eines Absenders angekommen sind

Ein Absender, der der Site Dokumente übergibt, etwa ein Dokumentenarchiv, das jedes per Webhook hochlädt, kann später fragen, welche davon angekommen sind, um die zu nennen, die nie kamen. Die Methode `automatisierungsbote.arrivals.arrived` (GET) nimmt höchstens 100 Inhalts-Hashes (MD5, der `content_hash` eines File) und antwortet je Hash mit den Ordnern, in denen eine Datei dieses Inhalts angekommen ist, sortiert, oder mit einer leeren Liste. Sie zählt nur Dateien, die der aufrufende Benutzer angelegt hat; ein unbekannter Hash liest sich also wie der einer Datei eines anderen Benutzers, und sie nennt nichts außer Hashes und Ordnern. Eine Datei zählt weiter, nachdem sie an ein Dokument gehängt wurde, und nachdem das Paket sie durch eine Kopie an einer Eingangsrechnung ersetzt hat: Frappe hebt das gelöschte Original als Deleted Document mit Besitzer, Ordner und Hash auf, und es zählt, solange eine Datei desselben Inhalts an einem Dokument hängt. Eine Datei, die eine Person ohne eine solche Kopie gelöscht hat, zählt nicht. Keine Rolle gibt die Methode frei; jeder angemeldete Benutzer darf fragen, nur nach seinen eigenen Dateien.

## Die Upload-Warteschlange des Frameworks

Der eigene Upload von Frappe (die Liste der Eingangsrechnungen bietet *Eingangsrechnung hinzufügen, Hochladen*, und die Prüfung der wartenden Dateien) legt eine Datei im DocType **Attachment Queue** ab: ein Eintrag mit dem Ziel-DocType, der Datei und, sobald er abgelegt ist, dem daraus gemachten Beleg (`created_document`). Ein wartender Eintrag für eine Eingangsrechnung ist ein eingehender Beleg des Pakets, ein Fall wie eine Datei im Eingang: derselbe Auslöser, dieselben Leser, derselbe Konsens, dieselben festen Regeln, Aktionen, Modi und Entscheidungen. Die Quelle gibt es nur, wo das Framework den DocType hat, was das Paket an den Daten erkennt (eine daran hängende Datei, seine Tabelle), nicht an einer Version.

- **Mehrere Unternehmen.** Erlauben mehrere Unternehmen Modellschritte, beginnt ein Eintrag im Standardunternehmen der Person, die ihn hochgeladen hat (siehe [Unternehmen und Tag](#unternehmen-und-tag)), und der Empfänger des Belegs kann ihn zu einem anderen Kandidaten verschieben. Ist dieser Standard keiner der Kandidaten, macht die Maschine keine Entscheidung für den Eintrag, und er bleibt unberührt in der Warteschlange mit einem Kommentar, der das sagt, weil eine Person, die ihn über die Prüfung des Frameworks öffnet, den Grund dort findet. Erlaubt kein Unternehmen Modellschritte, ist das Paket aus, und der Eintrag bekommt keinen Kommentar.
- **Eine Datei.** Ein Eintrag ist eine Datei und hat kein Bündel. Die Fakten nennen ihn (`queue_entry`), und die Entscheidung des Belegs verlinkt den Eintrag.
- **Unternehmen und Tag.** Die Warteschlange hat kein Unternehmen. Das Unternehmen eines Eintrags wird gewählt wie das einer Datei, die im Eingang selbst liegt, in keinem Unternehmensordner: das eine Unternehmen, das Modellschritte erlaubt ([Unternehmen und Tag](#unternehmen-und-tag)). Der Tag ist der Tag des Uploads. Die Quelle ist also nur dort aktiv, wo der Eingang es ist: bei einem Unternehmen mit eingeschalteter Auswertung und erlaubten Modellschritten.
- **Welcher Hook.** Das Framework hängt die Datei an den Eintrag, wenn der Eintrag gespeichert wird; der Hook des Pakets bei der Änderung des Eintrags läuft danach und übergibt die Datei der Maschine wie eine Datei, die im Eingang ankommt. Der Sweep nimmt wartende Einträge ohne Entscheidung wie Dateien des Eingangs.
- **Ablegen.** Wo ein Entwurf gemacht wird oder ein Beleg an eine vorhandene Rechnung angehängt wird, legt das Paket den Eintrag über das eigene `link_to_document` des Frameworks ab (nie durch Schreiben von `created_document`), damit der Hinweis „n hochgeladene Dateien warten auf Prüfung“, die Auswahl und die Beanspruchung stimmen. Die Datei des Eintrags bleibt am Eintrag; die Rechnung bekommt einmal einen eigenen File-Datensatz für dieselbe gespeicherte Datei. Das Paket verschiebt die Datei nicht und macht keine zweite Kopie. Ein Eintrag, den eine Person inzwischen abgelegt hat, wird mit dem Grund des Frameworks abgelehnt, und nichts wird gemacht.
- **Ein gehaltener Beleg** lässt den Eintrag warten. Die Entscheidung trägt den Grund und verlinkt den Eintrag, und der Eintrag bekommt einen Kommentar, der sagt, warum, sodass eine Person, die ihn über die Prüfung des Frameworks öffnet, ihn dort findet. Die Prüfung selbst ist das schlichte Formular des Frameworks, gefüllt aus der Lesung des Pakets: Lieferant, Nummer und Datum, nur in leere Felder (`public/js/purchase_invoice.js`, `documents_upload.queue_prefill`; es nutzt den Eintrag in der Route, den das Framework selbst liest, und am Framework wird nichts verändert).
- **Ein Beleg, der keine Rechnung ist,** wird nicht abgelegt: Das Framework kennt kein Verwerfen eines Eintrags, und ein Upload einer Person wird nie ohne sie gelöscht. Der Eintrag bleibt in der Warteschlange mit einem Kommentar, dass er keine Rechnung ist, und die Person löscht ihn oder legt ihn ab. Einen Eintrag zu löschen, dessen Datei die Regeln gelesen haben, geht: Eine Entscheidung hindert das Löschen eines Belegs, solange er besteht, aber das Löschen eines Eintrags löscht zuerst seine eigene Datei (`release_entry_file`), weil Löschen der einzige Weg der Upload-Warteschlange ist, einen Eintrag zu verwerfen. Die Entscheidung bleibt und zeigt dann auf eine Datei, die es nicht mehr gibt: Sie bekommt einen Kommentar „Die hochgeladene Datei wurde am <Datum> von <Benutzer> gelöscht“, der Sweep und die Nachprüfung überspringen sie, der Vergleich einer Shadow-Entscheidung überspringt sie (protokolliert als `comparison_subject_gone`), eine neue Auswertung wird mit „Der Beleg File … der Entscheidung existiert nicht“ abgelehnt, und die Bestätigung eines Vorschlags, der die Datei noch nennt, wird mit einem Satz abgelehnt, dass die Datei gelöscht wurde.
- **Ein Duplikat oder ein Beleg zu einer vorhandenen Rechnung** legt den Eintrag über `link_to_document` an dieser Rechnung ab.
- **Ein Entwurf, den eine Person löscht,** gibt den Eintrag an die Warteschlange zurück (der Hook des Frameworks beim Löschen). Die Kopie der Datei geht mit dem Entwurf, die Datei des Eintrags bleibt, und der Eintrag bekommt einen Kommentar, dass der Entwurf gelöscht wurde und der Upload wartet. Der Fall hat schon eine Entscheidung, also liest der Sweep den Eintrag nicht wieder; er wird nur gelesen, wenn eine Person darum bittet (*Erneut auswerten* an der Entscheidung). Dasselbe gilt, wo die Regeln einen Entwurf verwerfen.
- **Rückgängig** machen eines Anhängens an eine Rechnung entfernt die Kopie und gibt den Eintrag an die Warteschlange zurück (das Framework bietet dafür keinen Aufruf; das Paket stellt wieder her, was das Framework geschrieben hatte). Eine gebuchte Rechnung, die ihre angehängten Dateien schützt, verweigert das Rückgängigmachen wie bei einer Datei des Eingangs.
- **Shadow.** Die Datei eines Eintrags liegt im Eingang, solange er wartet, und an der Rechnung, sobald er abgelegt wurde, und das liest der Vergleich einer Regel im Modus Shadow.

Die Upload-Aktion des Pakets (*Belege hochladen*) bleibt: Sie nimmt XML und Bündel, die das Framework ablehnt. Sie legt die Dateien in den Ordnern des Eingangs ab und macht keinen Eintrag, sodass keine Datei zweimal aufgenommen wird.

## Der E-Mail-Weg

Ein E-Mail-Konto für Belege ist noch nicht benannt oder freigegeben, und die App liest keine E-Mails. Die Nahtstelle, die sie lässt, ist das Bündel: Die Anhänge einer E-Mail sind ein Bündel, also legt, was sie einsammelt, sie in einer Transaktion in einem Unterordner des Ordners des Unternehmens ab, genau wie das Hochladen (`documents_upload.upload_documents` zeigt, wie), und der Rest der Kette braucht keine Änderung. Der Anführer eines solchen Bündels ist sein erster Anhang.

## Lesungen und Konsens

Ein Beleg wird zweimal gelesen, aus der Textebene und aus den Seitenbildern, und die beiden Lesungen werden zu einem Datensatz gesichert. Das Paket stellt die Frage einmal: `structure(load)` in `structure_templates.py` ist die Vorlage `documents.structure` (Version 1) mit einer Textlesung und einer Lesung der Seitenbilder, `core_fields` aus der Strukturdefinition und der Antwort von `schema.record()`. Die Maschine fragt jede Lesung beim Modell der Firma und, wo die Firma ein zweites nennt, auch beim zweiten ([Modellschritte](model-steps.md#lesungen-und-ein-zweites-modell)). Eine Datei ohne Textebene, ein Scan, ein Foto oder eine Bilddatei (PNG, JPEG, WEBP), hat keine Textlesung (`document_text` ist leer): Sie wird zweimal aus ihren Seitenbildern gelesen. Mit einem Modell rendert die zweite Lesung, `pages_again`, die Seiten mit 1600 statt 2000 Pixeln an der langen Kante (`pages.AGAIN_LONG_EDGE`), und ihre Anfrage sagt das nach dem, was sie über die Bilder sagt (`structure_templates.AGAIN_NOTE`), mit den Regeln in derselben Reihenfolge; mit einem zweiten Modell liest jedes Modell die Seiten einmal (`pages#1`, `pages#2`). Die Lesungen sagen, welche Lesung gefragt wurde, sodass der Aufruf festhält, welche Darstellung jede nutzte. Der Konsens nimmt jede dieser Lesungen als eigene Art, sodass beide verwendbar sein und jeden strengen Wert geben müssen, und der Datensatz nennt die Datenquelle `page_images`. Die beiden Vorlagen mit einer Lesung, `documents.structure_text` und `documents.structure_pages`, bleiben als die Teile, aus denen die Lesungen gemacht sind; das Paket erklärt `documents.structure`.

### Was die Maschine tut und was der Konsens tut

Die Maschine sichert die Antworten einer Vorlage Feld für Feld: Schweigen widerspricht keinem Wert, Listen werden Eintrag für Eintrag verglichen, und die gesicherte Antwort nimmt den ersten Wert, den eine Lesung gibt. Sie vergleicht genau das, was sie bekommt. Deshalb nennt die Vorlage der Maschine nur die Felder, deren Text die Anweisung festlegt (`consensus.ENGINE_FIELDS`: die Belegart, das Ausstellungsdatum, die Währung und die Art des Adressaten); eine Lesung, die dort abweicht, ist `readings_disagree`, bevor etwas anderes geprüft wird.

Der Rest ist `consensus.py`, ein Modul ohne Frappe, das die eigene Funktion der Maschine, `readings.settle`, aufruft, damit der Vergleich nicht zweimal geschrieben steht. Es fügt hinzu, was eine Buchung braucht und eine einzelne Frage nicht kennt. Zuerst bringt es jede Lesung in eine kanonische Form: Beträge auf den Cent ohne Vorzeichen, Sätze ohne nachgestellte Nullen, Kennungen und IBANs ohne Leerzeichen und Satzzeichen, Einheiten auf ihre Gruppe (`H87`, `EA` und `Stk` sind eine), Namen ohne Groß- und Kleinschreibung, Akzente und Satzzeichen, die Zeilen der Steueraufteilung in der Reihenfolge ihrer Sätze. Die Namen einer Partei, die einander enthalten (oder zu mindestens 92 % gleich sind), werden zu einem Namen gemacht. Dann vergleicht `settle` die kanonischen Lesungen in `CORE_FIELDS`: Art, Nummer, Datum, Währung, die Nummer der Bezugsrechnung, Verkäufer und Käufer (Name, USt-IdNr., Steuernummer), die Art des Adressaten, das belastete Konto und das Mandat, die vier Summen und die Steueraufteilung. Eine Straße, ein Verweis, eine Bemerkung oder ein Befreiungstext macht einen Beleg nie ungesichert.

`settle_document(readings, reference, einvoice=None, bundle_hold=None)` nimmt die gültigen Antworten der Lesungen, wie die Maschine sie festhält (`Given(label, facts)` mit den Bezeichnungen `text`, `pages` und `text#2`, `pages#2` für ein zweites Modell; `given_of` macht eine aus einer Struktur und `structure_of` macht aus Fakten wieder eine), den Tag, an dem der Beleg beurteilt wird, die Struktur der E-Rechnung, wo das Bündel eine hat, und das `bundle_hold` des Eingangs. Das Ergebnis ist ein `Consensus` in einem von vier Zuständen.

| Zustand | Bedeutung |
|---|---|
| `settled` | Kern und Zeilen sind gesichert. `structure` ist der Datensatz des Belegs. |
| `settled_without_lines` | Kern, Summen und Steueraufteilung sind gesichert, die Zeilen nicht ([unten](#gesichert-ohne-zeilen)). |
| `held` | Der Beleg wird aus einem Grund gehalten, der keine Frage der Übereinstimmung ist. |
| `not_settled` | Die Lesungen sichern den Beleg nicht. |

### Die Regeln

- **Eine Lesung, die ihre Prüfungen nicht besteht, ist nicht verwendbar** (`reading_checks`: die Beträge sind Zahlen, die Zeilen summieren sich, Basis mal Satz ist die Steuer, Netto plus Steuer ist Brutto, IBANs und USt-IdNr. sind wohlgeformt, die Daten sind plausibel, die weiteren Belege sind gezählt). Eine Lesung, die nur die Prüfungen ihrer Zeilen nicht besteht, wird ohne sie verwendet, und die Beobachtung `reading_lines_dropped` sagt das. Eine Lesung muss außerdem Summen haben, die aufgehen: Wo Netto plus Steuer nicht mit Brutto verglichen werden kann, ist die Lesung nicht verwendbar, und der Grund nennt das (`not_checkable.net_plus_vat_eq_gross`).
- **Regel A.** Mindestens eine verwendbare Textlesung und eine verwendbare Lesung der Seitenbilder (bei einem Beleg ohne Textebene: beide Lesungen seiner Seitenbilder), von denen keine einer anderen in einem Kernfeld widerspricht. Sonst `no_reading`, `readings_unusable` (mit den Codes der gescheiterten Prüfungen je Lesung und `not_checkable.net_plus_vat_eq_gross` für eine Lesung, deren Summen nicht verglichen werden konnten), `reading_kind_missing` (welche Art) oder `readings_disagree` (welche Lesungen in welchem Feld abweichen, wie die Maschine es formuliert). Mit einem zweiten Modell müssen alle vier Lesungen übereinstimmen.
- **Bestätigte Werte.** Ein Geld- oder Identitätswert (Nummer, Datum, USt-IdNr. oder sonst Steuernummer des Verkäufers, die vier Summen, das belastete Konto, die Art des Adressaten, die Steueraufteilung), den nur eine Art von Lesung gibt, ist nicht bestätigt: `core_field_weak` mit dem Feld. Zwei davon werden stattdessen weggelassen, weil nichts, was gebucht wird, sie liest: Ein offener Betrag oder ein belastetes Konto, das nur eine Art gibt, wird mit der Beobachtung `unconfirmed_value_dropped` und dem Feld aus dem gesicherten Beleg weggelassen. Steuerzeilen, die nur eine Art gibt, werden mit der Beobachtung `vat_rows_from_one_kind` übernommen, wo die Summen bestätigt sind und die Zeilen sie wiedergeben (die Steuern ergeben die Steuersumme, die Basen die Nettosumme, und jede Zeile ist Basis mal Satz) und keine Zeile eine Kategorie oder einen Befreiungswortlaut nennt, nach dem die festen Regeln den Steuerfall entscheiden (`reverse_charge`, `intra_community`, `export`); sonst halten sie den Beleg wie bisher. Eine solche Zeile wird trotzdem genommen, weil sie nicht mehr sagt als der Sitz des Verkäufers: ein `reverse_charge` zum Satz 0, dessen Wortlaut, falls gedruckt, die Steuerschuldnerschaft des Leistungsempfängers nennt, von einem Verkäufer, dessen USt-IdNr. aus einem anderen Mitgliedstaat beide Arten von Lesung liefern, wo keine Lesung eine Anschrift druckt, die dem widerspricht: Jedes Land, das eine Lesung nennt, muss der ISO-Code eines anderen Mitgliedstaats sein, und ein ausgeschriebener Ländername wird nicht gelesen. Eine solche Rechnung druckt oft gar keine Umsatzsteuer, weder eine Steuersumme noch eine Steuer in der Zeile; beide zählen dann für diese Prüfungen als 0, aber nur, wo keine Lesung irgendwo eine Steuersumme, eine Steuer oder einen Satz über 0 druckt. Die Steuerfälle, unter denen das Modell wählen darf, sind dann mit der Zeile dieselben wie ohne sie. Eine Steuerschuldnerschaft bei einem inländischen Verkäufer oder bei unsicherem Sitz wird angehalten. Ein anderer Kernwert braucht zwei Lesungen. Ein Wert, ohne den eine Buchung nicht auskommt (Nummer, Datum, Netto- und Bruttosumme, Name des Verkäufers), den keine Lesung gibt, ist `core_field_missing`. Ein Wert, den keine Lesung gibt und den eine Buchung nicht braucht, ist stumm. Der gesicherte Beleg muss selbst seine Prüfungen bestehen, sonst ist er `settled_checks_failed`.
- **Eine Kleinbetragsrechnung** (§ 33 UStDV) darf ihre Bruttosumme und den Steuersatz allein ausweisen. Eine Lesung eines inländischen Verkäufers in EUR, die eine Bruttosumme über 0 und bis 250, einen Satz über 0 (auf höchstens einer Steuerzeile und auf ihren Positionen) und keine Nettosumme, Steuersumme, Basis oder Steuer ausweist, ist verwendbar: Die Umsatzsteuer ist die Bruttosumme abzüglich der Bruttosumme geteilt durch eins plus den Satz, auf den Cent, die Nettosumme ist der Rest, und die Steuerzeile trägt beide. Der Datensatz nennt sie (`overrides`, `worked_out_from_gross`). Der Entwurf übernimmt diese Steuer, wie sie ist (eine Zeile der Art `Actual`), weil ERPNext sie aus der Nettosumme um einen Cent anders errechnen kann, und `documents.tax_rates_known` macht ihn zum Vorschlag (`tax_worked_out_from_gross`). Wo das Unternehmen seine Sätze in Artikel-Steuervorlagen führt, errechnet ERPNext die Steuer, und ein Cent Unterschied lässt `documents.totals_reproduce` scheitern. Über 250, bei mehreren Sätzen oder bei einem ausländischen Verkäufer wird nichts errechnet.
- **Ein Beleg, der keine Umsatzsteuer ausweist** (keine Steuersumme oder eine von 0, keine Steuerzeile und keine Position mit einem Satz oder einer Steuer außer 0), etwa die Rechnung eines Verkäufers aus einem Drittland oder eine kleine Quittung, hat Summen, die aufgehen, wenn er seine Bruttosumme ausweist und die Nettosumme fehlt oder die Bruttosumme ist. Eine solche Lesung ist verwendbar, und die Summen, die sie nicht ausweist, werden für die folgenden Schritte gegeben: Die Nettosumme ist die Bruttosumme und die Steuersumme 0. Der Datensatz nennt jede Summe, die keine verwendbare Lesung ausgewiesen hat (`overrides`, `no_vat_printed`), damit sie nie als gedruckt gilt. Eine Nettosumme, die von der Bruttosumme einer solchen Lesung abweicht, oder eine fehlende Bruttosumme lässt ihre Summen unverglichen und die Lesung unverwendbar. Was gebucht wird, folgt wie bei jedem Beleg dem Steuerfall: Ein Reverse Charge setzt die deutsche Steuer hinzu und zieht sie ab, ein inländischer Verkäufer ohne Umsatzsteuer bucht keine Vorsteuer.
- **Die E-Rechnung sind die Daten, wo es eine gibt**, allein oder in ein PDF eingebettet. Die Prüfungen einer eigenständigen XML müssen bestehen, sonst wird das Bündel mit `xml_unreadable` und den Codes der gescheiterten Prüfungen gehalten; ein XML wird nie als nicht vorhanden behandelt. Eine in ein PDF eingebettete E-Rechnung, die ihre Prüfungen nicht besteht, weicht den Lesungen des PDF, mit der Beobachtung `embedded_xml_unusable` und den Codes der gescheiterten Prüfungen (`settle_document(..., embedded=True)`), und wo die Textebene des PDF Nummer oder Gesamtbetrag seiner E-Rechnung nicht druckt, wird der Beleg mit `xml_differs_from_text` und den Feldern gehalten (`text_differs`). Lesungen sind dann nicht nötig. Was die Seite anders sagt, ist eine Beobachtung (`page_differs_from_xml`, das Feld und die Lesung), kein Fehler, mit einer Ausnahme: Stimmen die Seitenlesungen untereinander überein (eine Text- und eine Bildlesung, keine widerspricht) und widersprechen sie der E-Rechnung in der Nummer, im Datum oder in einer der Summen, wird der Beleg mit `xml_differs_from_page` und den Feldern gehalten.
- **Die Zahlungsart.** Ein gedruckter Lastschrift-Satz gewinnt über den Code der E-Rechnung und über eine Lesung ohne ihn. Eine Lesung gilt als Drucker des Satzes, wenn sie `direct_debit` sagt und den Satz, das belastete Konto oder das Mandat druckt. Das Ergebnis ist `direct_debit`, und der Datensatz nennt die Übersteuerung (`overrides`, `payment_means_from_statement`).
- **Konten.** Ein Konto, das nur eine Art von Lesung druckt, wird mit der Beobachtung `account_unconfirmed` verworfen; es blockiert nie.
- **Mehrere Belege in einer Datei** halten den Beleg mit `several_documents_in_file`; die Zahl ist die größte, die eine Lesung angibt, und die Lesung, die die meisten aufführt, gibt ihre Art, Seiten, Nummer und Summe. Auch nicht verwendbare Lesungen zählen. Ein **Halten des Bündels** durch den Eingang (`xml_unreadable`, `bundle_too_large`) ist der Grund, vor jedem anderen.

### Darstellungsunterschiede

Dieselbe Tatsache anders geschrieben ist kein Widerspruch. Werte werden in der kanonischen Form von oben verglichen. Zeilen werden nur nach Menge, Einzelpreis, Nettobetrag und Steuersatz verglichen; Menge und Preis, deren Produkt der Nettobetrag ist, treten hinter den Nettobetrag zurück, sodass ein Preis je hundert und ein Preis je Stück eine Tatsache sind; Einheit, Position, Namen und Beschreibungen werden nicht verglichen. Eine Zeile, die eine Lesung druckt und eine andere als Zuschlag im Summenblock druckt (der Nettobetrag ist gleich `totals.charges` und bringt die Lesungen auf dieselbe Zeilenzahl), wird aus der Lesung genommen, die sie als Zeile druckt, und die Beobachtung `charge_printed_in_totals` sagt das; passt der Zuschlag auf mehr als eine Zeile, wird nichts geraten. Dieselbe Paarung gilt zwischen der Seite und einer E-Rechnung.

### Gesichert ohne Zeilen

Ein Beleg bleibt nicht allein wegen seiner Zeilen hängen. Sind Kern, Summen und Steueraufteilung gesichert und die Zeilen nicht (`lines_missing`: keine Lesung hat Zeilen; `lines_not_confirmed`: nur eine Art hat sie; `lines_disagree`: die Lesungen widersprechen sich in einer Zeile; `lines_checks_failed`: die gesicherten Zeilen ergeben nicht die Summen), ist der Zustand `settled_without_lines`: Der Datensatz hat keine Zeilen, `reason` ist der Grund der Zeilen, und `rate_lines` hält je Zeile der Steueraufteilung eine `RateLine(category, rate, net, tax)` (für einen Beleg ohne Steuer mit gleicher Netto- und Bruttosumme eine Zeile zum Satz 0). Ein späterer Entwurf kann eine Zeile je Steuersatz buchen und sie als aus den Summen gemacht kennzeichnen. Wo auch das nicht geht, ist der Beleg `not_settled` mit `no_rate_lines`.

## Der Datensatz

`record.py` macht den gesicherten Beleg und sein Zustandekommen zu einem JSON-Anhang des Falls. `build(consensus, bundle_files)` macht den Datensatz als einfache Werte, `dump` schreibt ihn als kanonisches JSON (sortierte Schlüssel, keine Leerzeichen), `load` liest einen zurück und weist einen Text ab, der kein Datensatz dieses Aufbaus ist, und `write(consensus, store, bundle_files)` gibt den Namen `document-record.json` und die Bytes an das `store(name, content)` des Aufrufers, der sie als privates File anhängt. Ein Datensatz hält:

- `format` (den Aufbau, 1), `state`, `settled`, `lines_settled` und `reason` (`code`, `detail`);
- `document`: die gesicherte Struktur von `schema.py` oder nichts;
- `data_source` (`einvoice` oder `readings`), `einvoice_fields` (die Felder, die aus der E-Rechnung kamen) und `overrides` (die Felder, die von anderswo kamen, etwa `payment.means`, oder die Summen eines Belegs, der keine Umsatzsteuer ausweist);
- `readings`: je Lesung ihre Bezeichnung, ob sie verwendbar war, die Codes der Kernprüfungen, die sie nicht bestand (und `not_checkable.net_plus_vat_eq_gross`, wo ihre Summen nicht verglichen werden konnten), und ob ihre Zeilen weggelassen wurden, nie ihre Werte;
- `observations`, `rate_lines`, `further_documents` und `further` sowie `bundle_files`, wie der Eingang sie festgehalten hat.

Kein Grund und keine Beobachtung trägt einen Wert des Belegs, nur Codes, Felder und Bezeichnungen von Lesungen.

## Fakten eines Konsens

`facts.py` erklärt die skalaren Fakten eines Konsens für Bedingungen (`FACTS`) und gibt ihre Werte (`facts(consensus)`). Ein Wert, den der Beleg nicht gibt, ist leer, und so ist jeder Wert eines Belegs, der nicht gesichert ist.

| Fakt | Bedeutung |
|---|---|
| `reading_settled`, `lines_settled` | Ob der Beleg gesichert ist und ob seine Zeilen es sind. |
| `reading_state`, `reading_reason` | Der Zustand und der Grund-Code. |
| `document_type`, `document_number`, `document_date`, `document_currency` | Art, Nummer, Ausstellungsdatum und Währung. |
| `total_net`, `total_vat`, `total_gross` | Die Summen. |
| `seller_name`, `seller_vat_id`, `seller_tax_number` | Die Identität des Verkäufers. |
| `addressee_kind`, `payment_means` | An wen der Beleg gerichtet ist und wie er bezahlt wird. |
| `addressee_by_name_alone` | Ob der Adressat allein durch einen [weiteren Namen](#weitere-namen-des-unternehmens) das Unternehmen ist, was eine Person bestätigt. |
| `further_documents` | Wie viele weitere Belege die Datei hält. |
| `einvoice_present` | Ob die Daten eine E-Rechnung sind. |
| `observation_count` | Wie viele Beobachtungen der Konsens festgehalten hat. |

Das Paket registriert keine Faktenquelle für diese Fakten. Ein Konsens wird aus den Lesungen gemacht, die eine Entscheidung festgehalten hat, und keine Faktenquelle sieht sie vor der Auswertung; eine Aktion, die die Lesungen sichert und den Datensatz schreibt, ruft deshalb `facts` auf und fügt das Ergebnis den Fakten des Falls hinzu.

## Konto je Zeile

`line_accounts.py` ist der Modellschritt, der jeder Zeile eines gesicherten Belegs ein Konto zuordnet und den Steuerfall des Belegs nennt: die Prompt-Vorlage `documents.line_accounts` (Version 1). Er bucht nichts. Sein Ergebnis ist eine Struktur aus Zeilen, `Assignment`, aus der die Aktion `documents.draft_invoice` einen Rechnungsentwurf macht. Die Vorlage liest nur Text (eine Textlesung, keine Bilder); das Pack registriert sie als Folgefrage der Struktur ([unten](#die-zwei-fragen-als-eine-kette)).

### Was vor der Frage an das Modell feststeht

Zuerst laufen die festen Regeln aus `fixed_rules.py`: wer der Adressat ist, der Sitz des Ausstellers und die Umsatzsteuerkategorie, die der Beleg druckt ([Die Umsatzsteuerkategorie](#die-umsatzsteuerkategorie)), und mit ihnen der Steuerfall oder die Steuerfälle, unter denen das Modell wählen darf (auch `third_country_goods`), die Zeilen, die Geräte der Ministeriumsliste sind (Anlagevermögen mit einem Jahr Nutzungsdauer, gleich welcher Betrag), und die Grenze von 800 EUR netto je Stück für jedes andere langlebige Gut. Ein Beleg, den sie halten (der Adressat ist nicht die Firma, der Sitz ist unklar, die Umsatzsteuer ist nicht lesbar, eine Kategorie widerspricht dem Sitz, Ware wird aus einem Drittland eingeführt), wird nicht gefragt, sondern mit dem Grund der Regel gehalten. Ein Beleg, der nicht gesichert ist, wird ebenfalls nicht gefragt.

### Die Anfrage

Die Anfrage besteht aus der festen Aufgabe, der Anleitung, dem Regelblatt und einem markierten Datenblock. Die Vorlage erklärt ihre Teile als Kontext-Bausteine (`CONTEXT_BLOCKS`), jeder von einer eigenen Funktion gemacht: das Regelblatt, das ein Betreiber abwählen kann, die Zeilen, die festen Vorgaben und den Kontenplan, die nicht abwählbar sind, und den Rest, standardmäßig an. Der Text eines Betreibers ergänzt oder ersetzt die Anleitung, nie die Aufgabe. Ein Test hält die Anfrage der Standardeinstellung an einen Golden-Text. Was Dritte geschrieben haben, steht immer nur als JSON-Text im Block.

| Baustein | Inhalt |
|---|---|
| `document_summary` | Art, Nummer, Datum, Währung, ob die Zeilen gesichert sind, die Summen, die Steuerzeilen und die ersten vier Hinweise. |
| `seller_party` | Der Verkäufer wie gedruckt, ob die Stammdaten ihn kennen (sonst `new seller`) und die Art des Adressaten. |
| `line_items` (Pflicht) | Jede Zeile mit Name, Beschreibung, Menge, Einheit, Listenpreis (`unit_net_price`), Rabatt, Zuschlag, Nettobetrag und Steuersatz getrennt, als `fixed` markiert für ein Gerät und als `not_settled` für eine Zeile, die nicht aufgeht. |
| `supplier_history` | Die letzten 14 früheren Zeilen des Lieferanten strikt vor dem Belegdatum, je als `Datum \| Text \| Konto \| Steuerfall \| Netto`. |
| `company_history` | Wie die Firma bisher gebucht hat: die 30 meistgenutzten Gruppen aus Konto und Steuerfall mit der Anzahl und den neuesten Texten als Beispiele. |
| `tax_decision` (Pflicht) | Der Steuerfall, wenn er feststeht, oder die Fälle zur Wahl, warum, und was jeder Fall bedeutet. |
| `account_chart` (Pflicht) | Die Konten, unter denen das Modell wählen darf, mit den Namen, die die Firma ihnen gegeben hat. |

Der Kontenplan ist standardmäßig auf die buchbaren Aufwandskonten der Klassen 3 und 4 und die Anlagekonten 0010 bis 0499 beschränkt, die Nummerierung des deutschen Standardkontenrahmens SKR03. `ChartLimits` macht beides zu einem Parameter, damit ein anderer Kontenplan seinen eigenen Bereich oder alle buchbaren Aufwandskonten anbietet.

Die Anfrage hat die Grenzen 32000 Ausgabe-Token und 600 Sekunden: Ein Modell, das erst nachdenkt, braucht weit mehr als seine Antwort.

### Die Antwort

Die Antwort ist ein toleranter Record: der Steuerfall (einer der Werte, die die Regeln erlauben, oder `unknown`), eine Begründung und je Zeile ein Eintrag mit `line`, `account` (der Schlüssel eines angebotenen Kontos: seine Nummer, oder sein Name, wo es keine hat; leer hält die Zeile), `asset` (`yes`, `no` oder `unknown`: ob die Zeile ein langlebiges bewegliches Gut ist; nur die Anlagenregel braucht es) und eine Begründung. Eine Zahl für einen Text und ein Wort außerhalb einer geschlossenen Liste werden repariert und festgehalten; jede andere Abweichung ist keine gültige Antwort. Mit einem zweiten Modell sichern sich die Antworten, wo sie im Steuerfall und in Nummer, Konto und Anlage-Antwort jeder Zeile übereinstimmen; die Begründungen (`tax_reason` und die Begründung jeder Zeile) zählen nicht (`line_accounts.EXPLANATIONS`), und die gesicherte Antwort behält die des ersten Modells. Wo die Modelle in der Anlage-Antwort einer Zeile abweichen, „yes“ gegen „no“, und die Anlagenregel die Zeile so oder so gleich bucht (ihr Wert je Stück liegt höchstens bei der Grenze eines geringwertigen Wirtschaftsguts, 800 EUR netto, `fixed_rules.LOW_VALUE_LIMIT`, sodass beides Aufwand ist; oder sie ist ein Gerät der Liste des Ministeriums, so oder so Anlagevermögen), werden die Antworten verglichen, wie die Regel sie bucht (`line_accounts.comparable`): Jede nimmt die Antwort der Regel, und die geänderte hält die Ausbesserung `asset_same_treatment` mit dem Feld fest. Über der Grenze oder wo sich ein Preis je Stück nicht bestimmen lässt, bleibt ein Unterschied in der Anlage-Antwort `readings_disagree`.

### Feste Regeln nach der Antwort

`apply_answer` wendet die festen Regeln noch einmal auf die Antwort an. Eine Antwort, die ihnen widerspricht, wird mit dem Grund der Regel gehalten, und nichts wird daraus gebucht:

- ein Steuerfall, den die Regeln nicht erlauben, `unknown` oder kein Steuerfall (`tax_case_contradicts_rule`, `answer_unknown`);
- Waren eines ausländischen Verkäufers, der inländische Umsatzsteuer druckt, außer die Antwort ist der inländische Fall und die Rechnung nennt eine inländische Steuernummer oder USt-IdNr. (`foreign_goods_domestic_vat`);
- ein Anlagekonto auf einer Zeile, die Aufwand ist, oder ein Aufwandskonto auf einer Zeile, die Anlagevermögen ist, nach der Anlagenregel mit dem Kennzeichen der Antwort (`asset_rule_contradicted`); ein langlebiges Gut ohne Preis, auf den die Grenze angewandt werden kann, wird gehalten (`asset_value_unknown`). Die widersprechende Zeile wird mit demselben Code gehalten.

Eine Zeile wird gehalten, ohne den Beleg zu halten, wenn ihr Eintrag kein Konto nennt (`line_no_account`), eines nennt, das nicht angeboten war (`line_account_not_offered`), fehlt (`line_not_answered`), doppelt mit verschiedenen Konten vorkommt (`line_answered_twice`) oder nicht aufgeht (`line_not_settled`). Die Codes sind Teil des öffentlichen Vertrags.

### Positionsrabatte

Eine Zeile hält auseinander, was sie druckt: Listenpreis (`price_list_rate`), Rabatt, Zuschlag und Nettobetrag sind getrennte Werte von `BookedLine`, und kein Rabatt wird in einen Betrag eingerechnet. `line_check` prüft Menge mal Preis, abzüglich des Rabatts und zuzüglich des Zuschlags, gegen den Nettobetrag auf zwei Cent genau. Eine Zeile, die das nicht besteht, ist nicht gesichert: ihr Konto wird gehalten, und `lines_settled` ist falsch. Nichts wird erraten: Gibt die Lesung keinen Rabatt an, obwohl Menge mal Preis vom Nettobetrag abweicht, besteht die Zeile nicht, und eine Person entscheidet. Eine Zeile ohne Preis oder Nettobetrag lässt sich nicht prüfen und wird nicht markiert. Die Anweisung sagt dem Modell, dass eine Zeile, die einen Listenpreis und einen Rabatt druckt, beide zeigt.

### Ein Beleg, gesichert ohne Zeilen

Für einen Beleg, der ohne Zeilen gesichert ist (Summen und Steueraufteilung sind gesichert, die Zeilen nicht), hat die Frage eine Zeile je Steuersatz, genannt `Total at VAT rate <Satz> %`, mit dem Nettobetrag des Satzes; die Anfrage sagt, dass die Zeilen nicht gesichert sind. Diese Zeilen sind keine Geräte, haben keine Menge und lassen sich nicht prüfen; ein langlebiges Gut darunter wird gehalten, weil die Grenze einen Preis je Stück braucht. Ihr `lines_settled` ist falsch, sodass eine Regel, die gesicherte Zeilen verlangt, einen solchen Beleg nie durchlässt.

### Das Regelblatt

`rule_sheet.py` enthält die Anleitung der Vorlage: sechzehn Regeln zu Steuer und Buchhaltung, je als `FIXED` (das Programm hat entschieden und prüft die Antwort) oder `MODEL` (das Modell entscheidet mit der Regel) gekennzeichnet, mit den Gesetzen und Richtlinien, auf denen sie beruhen (UStG, UStAE, UStDV, VersStG, EStG, HGB und das Schreiben des Bundesfinanzministeriums vom 22. Februar 2022 zur Computerhardware). Eine Rechtsregel nennt ihr Gesetz oder ihre Richtlinie; die zwei Regeln, die auf der Praxis beruhen (das übliche Konto eines Lieferanten, Umrechnungsdifferenzen), sagen „practice of the company's books“. Das Blatt nennt den Sitz des Ausstellers so, wie die festen Regeln ihn bestimmen (die gedruckte Anschrift; eine USt-IdNr. aus einer anderen Region als die Anschrift hält den Beleg), und nennt beide Werte für Waren und Leistungen eines Verkäufers außerhalb der EU, der deutsche Umsatzsteuer druckt (`third_country_rc` und `third_country_goods`); ein Test leitet jeden Steuerfall ab, den die festen Regeln anbieten können, und prüft, dass das Blatt oder die Anweisung jeden erklärt. Das Blatt hat eine Version, `sheet-2026-12-02-c`; die Änderung seines Textes ist eine neue Version, und ein Test hält die Version zusammen mit dem SHA-256 des Textes fest. Die Anfrage nennt die Version als Fakt `rule_sheet_version`.

Das Blatt ist der Baustein `rule_sheet` (`SHEET_BLOCK`), standardmäßig an, damit ein Betreiber ihn für die Frage abwählen kann.

### Bedingungs-Fakten

`apply_answer` gibt die Fakten zurück, die eine Regel prüfen darf. Eine Starterregel, die das Produktionstor ausdrückt, verlangt das Mehrheitskonto, den Steuerfall der letzten früheren Zeilen und eine gesicherte Lesung: `account_is_majority` und `tax_case_is_latest` und `reading_settled`.

| Fakt | Bedeutung |
|---|---|
| `account_is_majority` | Jedes gewählte Konto ist das Mehrheitskonto des Lieferanten (`history.majority_account`: mindestens zwei Drittel von mindestens zwei früheren Zeilen). Falsch bei einer gehaltenen Zeile, bei Gleichstand in der Historie und bei einem Lieferanten mit geteilten Konten ohne Mehrheit. |
| `tax_case_is_latest` | Der Steuerfall ist der Steuerfall des letzten früheren Tages des Lieferanten (`history.latest_tax_case`), verglichen über die Steuervorlage jedes Falls. Falsch, wo dieser Tag zwei Fälle hat, und ohne Historie. |
| `fixed_rules_respected` | Weder die Regeln vorher noch die Prüfung nachher haben den Beleg gehalten. |
| `lines_held` | Die Zahl der gehaltenen Zeilen. |
| `supplier_new` | Der Lieferant hat weniger als zwei frühere Zeilen vor dem Belegdatum. |
| `reading_settled`, `lines_settled` | Aus dem Konsens (siehe oben); `lines_settled` ist auch falsch, wenn eine Zeile nicht aufgeht. |

### Was noch fehlt

Das Pack bucht nicht in Fremdwährung und legt keinen Lieferanten an ([Aktionen](#aktionen)).

## Die zwei Fragen als eine Kette

Ein Modellschritt stellt je Fall eine Frage, und ein Beleg braucht zwei: seine Struktur, dann das Konto jeder Zeile. Die zweite Frage ist die Folgefrage der ersten ([Modellschritte](model-steps.md#eine-frage-die-einer-frage-folgt)): `documents.structure` nennt `documents.line_accounts` als sein `then`, und `chain.py` liegt dazwischen. Eine Regel nimmt `documents.structure` als Modellschritt, mit der Antwort namens `reading`, und prüft die Fakten beider Antworten.

### Fakten des Belegs

Die Faktenquelle `documents.document` (`document_facts.py`, `chain_site.py`) gibt, was die erste Frage sendet und die Stufe braucht:

| Fakt | Bedeutung |
|---|---|
| `document_company` | Das Unternehmen, zu dem die Datei gehört. |
| `document_received` | Der Tag des Eingangs, der Tag, an dem die Lesungen beurteilt werden. |
| `document_file` | Die File, die gelesen wird: die erste Datei des Bündels, die ein PDF oder ein Bild ist. |
| `document_text` | Ihre Textebene, wenn sie ein Text ist und nicht der Rest eines Scans. |
| `page_total`, `page_count` | Die Seiten des Belegs und wie viele davon als Bilder gesendet werden (höchstens 8). |
| `einvoice_only` | Ob das Bündel eine E-Rechnung und sonst nichts ist ([unten](#eine-e-rechnung-allein)). |
| `einvoice_is_data` | Ob die E-Rechnung des Bündels die Daten sind: eine E-Rechnung allein oder die E-Rechnung, die das gelesene PDF trägt und die ihre Prüfungen besteht. |
| `einvoice_text_differs` | Worin die Textebene eines solchen PDF seiner E-Rechnung widerspricht: `number`, `total_gross` oder beides. |
| `company_master_data` | Die Stammdaten des Unternehmens, die dem Modell gesagt werden: Name, USt-IdNr., Anschriften und eigene Bankkonten, dazu die anderen Unternehmen seiner Gruppe: die unter demselben obersten Mutterunternehmen im Baum der Unternehmen von ERPNext. Die anderen Unternehmen einer Site sind nicht schon deshalb seine Gruppe, und ein Unternehmen ohne Mutter und ohne Töchter hat keine. |
| `company_printed_names` | Die [weiteren Namen](#weitere-namen-des-unternehmens) des Unternehmens auf Belegen, einer je Zeile; leer, wo keiner eingetragen ist. |

Ein PDF ohne Textebene und eine Bilddatei werden allein aus ihren Seitenbildern gelesen (siehe oben). `chain_site.file_bytes` gibt die Bytes einer File für die Vorlage zurück, die die Seiten liest, und nur einem Benutzer, der die File lesen darf, oder dem handelnden Benutzer des Unternehmens, in dessen Eingang sie liegt, ein wartender Eintrag der Upload-Warteschlange eingeschlossen (`engine_reads`): Eine Datei des Eingangs ist privat und gehört dem, der sie dort abgelegt hat, durch das Hochladen, die Dateiverwaltung oder einen Patch, während die Engine sie als handelnder Benutzer liest. Eine Datei außerhalb des Eingangs, in Zu klären, an einem Datensatz oder im Eingang eines Unternehmens, für das der Benutzer nicht handelt, wird nur mit dem eigenen Leserecht des Benutzers gelesen.

### Eine E-Rechnung allein

Ein Bündel, das eine eigenständige XML-Datei hat, die eine E-Rechnung ist, und keine Datei, die ihre Ansicht ist, ist eine E-Rechnung und sonst nichts: die XML allein oder die XML mit Anhängen, die keine Ansicht von ihr sind. Ein PDF oder Bild ist die Ansicht der XML, wenn sein Text die Nummer der Rechnung druckt, Leerzeichen, Satzzeichen und Schreibweise beiseite; jede andere Datei ist ein Anhang. Für ein solches Bündel (`einvoice_only`) wird kein Modell nach der Struktur gefragt: Die Vorlage sagt es mit `skip` ([Modellschritte](model-steps.md#eine-frage-die-einer-frage-folgt)), die E-Rechnung wird vom eigenen Leser des Pakets als Daten gelesen, und der Konsens sichert sie ohne Lesungen. Das Konto jeder Zeile wird gefragt wie bei jedem Beleg. Der Rechnungsentwurf hat die XML und jede andere Datei des Bündels als Original angehängt. Eine XML, die keine E-Rechnung in bekannter Syntax ist oder ihre Prüfungen nicht besteht, hält das Bündel (`xml_unreadable`).

**Ein PDF, das eine E-Rechnung trägt** (Factur-X, ZUGFeRD oder eine XRechnung in einem PDF, in jeder der beiden Syntaxen, die der Leser nimmt), ist auf dieselbe Weise Daten: Wo seine eingebettete XML gelesen wird und ihre Prüfungen besteht, ist `einvoice_is_data` wahr, kein Modell wird nach der Struktur gefragt, die E-Rechnung sind die Daten und das PDF ist das Original, das an den Entwurf angehängt wird. Eine Prüfung ohne Modell steht zwischen beiden: Wo das PDF eine Textebene hat, muss sie die Nummer der Rechnung (Leerzeichen, Satzzeichen und Schreibweise beiseite) und ihren Bruttobetrag unter den gedruckten Beträgen zeigen (`1.234,56`, `1,234.56`, `1 234,56`, `119.00`); sonst wird der Beleg mit `xml_differs_from_text` und den nicht gefundenen Feldern gehalten (`document_facts.text_differs`). Ein Scan ohne Textebene hat nichts zu vergleichen, und seine E-Rechnung sind die Daten. Ein PDF, dessen eingebettete XML nicht gelesen werden kann oder ihre Prüfungen nicht besteht, wird wie jedes PDF zweimal gelesen, und der Grund wird festgehalten: der Grund des Lesers mit der Datei in `bundle_files`, die gescheiterten Prüfungen als Beobachtung `embedded_xml_unusable` des Datensatzes. Das Konto jeder Zeile wird gefragt wie bei jedem Beleg.

### Die Stufe zwischen den Fragen

Sind die Lesungen der Struktur gesichert, übergibt die Maschine der Stufe (`chain.stage`), was jede Lesung gab. Sie macht:

- den Konsens der Lesungen, mit der E-Rechnung des Bündels, wo es eine gibt ([oben](#lesungen-und-konsens)), und seine Fakten;
- den Lieferanten, der der Verkäufer ist (`supplier`, `supplier_match`; der Lieferant wird nur gelesen, nie angelegt oder geändert), und ob der Beleg schon gesehen wurde (`duplicate_of`);
- den gebuchten Beleg, an dem eine Datei desselben Inhalts schon hängt (`posted_document`): eine eingereichte Eingangsrechnung oder ein eingereichter Buchungssatz der Firma, nach Frappes Inhalts-Hash der Datei, etwa der Beleg, den eine Person aus dem Eingang von Hand gebucht hat. Ein Entwurf oder ein stornierter Beleg zählt nicht;
- die Route des Belegs, `document_route`: vor allem anderen `file_away` für eine Datei an einem gebuchten Beleg (`posted_document`), was sie auch liest, damit sie nie ein zweites Mal entworfen wird; sonst `book` für Rechnung, Quittung oder Gutschrift, `attach` für einen schon gesehenen, `propose_tax_change` für eine reine Steuer-Gutschrift, die eine Rechnung nennt, `file_away` für alles, was keine Rechnung ist (Proforma-Rechnung, Auftragsbestätigung, Mahnung, alles andere) und `hold` für den Rest, mit `hold_reason`: ein Beleg der Art `other`, der eine Bruttosumme oder einen offenen Betrag außer 0 ausweist, etwa ein Gebühren- oder Beitragsbescheid, der keine Rechnung ist, aber eine Zahlung fordert (`no_invoice_asks_payment`, angezeigt als „Keine Rechnung, aber sie fordert eine Zahlung: Buchen Sie sie von Hand“), ein Konsens, der nicht gesichert ist, eine Rechnung und eine Gutschrift unter einer Nummer, ein Beleg, den die festen Regeln halten (der Adressat ist nicht die Firma, der Sitz des Ausstellers ist unklar, die Umsatzsteuer ist unlesbar), eine reine Steuer-Gutschrift ohne Rechnung und eine Art, die keine Route bucht, etwa eine Korrektur. Die Art entscheidet vor der Dublette, sodass eine Mahnung, die die Nummer einer Rechnung druckt, abgelegt und nicht angehängt wird;
- für einen Beleg, der gebucht wird, die Anfrage der zweiten Frage, mit dem Kontenplan des Unternehmens, den früheren Zeilen des Lieferanten und des Unternehmens und der Steuervorlage jedes Steuerfalls.

Die zweite Frage wird nur für einen Beleg gestellt, der gebucht wird. Der Adressat eines Belegs ist das Unternehmen, wenn der gedruckte Käufer die USt-IdNr. oder den Namen des Unternehmens hat (Rechtsform beiseite) oder einen seiner [weiteren Namen](#weitere-namen-des-unternehmens) oder den Namen des Unternehmens mit einem Zusatz in runden oder eckigen Klammern, etwa dem Ansprechpartner, an Straße und Postleitzahl einer Adresse des Unternehmens (verglichen ohne Groß- und Kleinschreibung und Leerzeichen, „Straße“, „Strasse“ und „Str.“ gleich); ein Käufer, der als andere Einheit der Gruppe genannt ist oder mit einem anderen Namen, der nur so beginnt wie der des Unternehmens, ist nicht das Unternehmen. Auch die Lesung des Modells von der Art des Adressaten muss das sagen. Eine E-Rechnung druckt den Käufer, aber nicht die Art des Adressaten; wo die E-Rechnung die Daten sind und keine Lesung die Art gibt, ist die Art des Adressaten daher, was die Stammdaten über den Käufer sagen (`company`, `other_group_entity`), sonst bleibt sie unbekannt.

### Weitere Namen des Unternehmens

Belege drucken oft einen Namen, den das Unternehmen in ERPNext nicht trägt, etwa den der Inhaberin eines Einzelunternehmens. Das Feld **Weitere Namen auf Belegen** (`printed_names`) der Automation Company Settings nimmt sie auf, einen je Zeile, jeden so, wie er gedruckt ist. `addressee.py` vergleicht sie, und ein leeres Feld ändert nichts. Mit den weiteren Namen „Erika Beispielfrau“ und „Erika Beispielfrau Freiberufliche Softwareentwicklerin“:

| Gedruckt | Das Unternehmen |
|---|---|
| „ERIKA BEISPIELFRAU“, „Frau Erika Beispielfrau“ | ja: Großschreibung, Akzente, ausgeschriebene Umlaute, Satzzeichen und eine Anrede zählen nicht |
| „Beispielfrau, Erika“ | ja: der Nachname zuerst, mit Komma |
| „Erika Beispielfrau, Freiberufliche Softwareentwicklerin“ | ja, weil auch dieser Name eingetragen ist |
| „Erika Beispielfrau Consulting“ oder ein Beruf, der nicht eingetragen ist | nein: Jedes Wort zählt, und ein Beruf wird nie erraten |
| „Erika Beispielfrau GmbH“, „Beispielfrau Holding GmbH“ | nein: Eine Rechtsform ist ein Wort wie jedes andere |
| „Max Beispielfrau“, „Beispielfrau“, „E. Beispielfrau“, „Erika, Beispielfrau“ | nein |
| „Erika Beispielfrau“ mit einer USt-IdNr., die nicht die des Unternehmens ist | nein, auch wenn das Unternehmen in ERPNext keine USt-IdNr. hat |

- **Jede Lesung** muss einen solchen Namen liefern, für den Käufer und, wo sie ihn nennt, für den Namen des Adressaten; eine Rechtsform, die nur eine Lesung gesehen hat, hält den Beleg an.
- **Ein anderes Unternehmen unter dem Namen.** „Erika Beispielfrau“ mit „Beispielfrau Holding GmbH“ in der nächsten Zeile ist an die GmbH gerichtet. Der Name zählt deshalb nicht, wo die Straße, die zweite Anschriftenzeile oder der Ort des Käufers oder die Zeile, auf der die Lesung des Adressaten beruht, eine Rechtsform oder den Namen eines anderen Unternehmens der Gruppe oder der Site enthält, in irgendeiner Lesung oder in der E-Rechnung. Der eigene Name des Unternehmens an dieser Stelle, eine Person nach „c/o“, ein Stockwerk („1. UG“) und ein Gebäude stören nicht; ein Unternehmen, das weder eine Rechtsform noch einen der Site bekannten Namen druckt, wird nicht erkannt.
- **Die Art des Adressaten.** Wo der Name sie klärt, meint eine Lesung, die keine Art nennt oder den Adressaten eine Person nennt, das Unternehmen, so dass zwei Lesungen, die nur darin abweichen, sich nicht widersprechen. Nur eine Lesung, die den Namen druckt, wird so verstanden; eine, die keinen Käufer nennt, bestätigt nichts. Eine Lesung, die ein anderes Unternehmen, ein anderes Unternehmen der Gruppe oder keinen Adressaten nennt, wird nicht überstimmt: Der Beleg wird angehalten.
- **Eine Person bestätigt**, wo der Name allein entscheidet: Eine Lesung nannte eine Person oder nichts, oder eine E-Rechnung liefert nichts als den Namen (der Fakt `addressee_by_name_alone`). Die Prüfung `documents.addressee_confirmed` macht den Entwurf dann zum Vorschlag (`addressee_by_name_alone`), weil der Beleg ein privater Einkauf sein kann, dessen Vorsteuer nicht abgezogen werden darf.
- **Dem Modell** werden die weiteren Namen mit den Stammdaten gesagt. Eine Lesung aus der Zeit davor wird wiederverwendet, wenn der Beleg erneut ausgewertet wird; eine Änderung der Modell-Einrichtung der Frage lässt ihn neu lesen. Das Feld zu füllen, zu ändern oder zu leeren ändert den Prompt beider Lesungen, während die Version der Vorlage bleibt: Eine Entscheidung zeigt vorher und nachher dieselbe Version, und die Trefferquote einer Regel beginnt nicht neu.
- **Das Speichern** lehnt einen Namen aus einem Wort ab und den Namen eines anderen Unternehmens der Site, außer beide teilen sich die USt-IdNr.
- Ein privater Einkauf der Inhaberin trägt denselben Namen. Die App kann ihn nicht von einem des Unternehmens unterscheiden, wo jede Lesung, die die weiteren Namen kennt, das Unternehmen nennt; was in den Eingang kommt, entscheidet, wer es ablegt.

### Was die Antwort schließt

Nach der zweiten Antwort gelten die festen Regeln wieder für sie (`line_accounts.apply_answer`), und der Schluss fügt die Tor-Fakten hinzu (`account_is_majority`, `tax_case_is_latest`, `fixed_rules_respected`, `lines_held`, `supplier_new` und `lines_settled`, das eine Zeile, die nicht aufgeht, falsch macht), den Steuerfall (`tax_case`) mit seiner Vorlage (`tax_template`) und den Stand der Zuordnung (`assignment_state`, `assignment_reason`). Ein Beleg, der nicht gebucht wird, hat nur die Tore, alle falsch. Der gesicherte Datensatz des Belegs (`document_record`) und die Zeilen, wie sie zugeordnet sind (`booked_lines`, jede mit dem, was sie getrennt druckt, ihrem Konto und warum sie gehalten wird), sind ebenfalls Fakten: Die Fakten einer Entscheidung sind die ganze Eingabe der Aktion, die die Rechnung entwirft.

### Die Steuervorlage

Das Paket nennt den Steuerfall, die Steuervorlage und die Artikelsteuervorlage jeder Zeile; ERPNext rechnet daraus jede Steuer und jede Summe aus, wie bei einer Rechnung, die eine Person erfasst. Nichts im Paket rechnet eine Steuer aus.

Eine Steuervorlage wird nie an ihrem Namen erkannt: Ein Unternehmen kann die Vorlagen umbenennen, und die Standardvorlagen heißen nach ihrem Gebrauch, nicht nach dem, was sie buchen. Sie wird an dem erkannt, was ihre Zeilen buchen (`site_values.py`): die Konten, ob eine Zeile addiert oder abzieht, und die Sätze.

| Steuerfall | Was die Vorlage bucht |
|---|---|
| ohne Steuer | keine Vorlage nötig |
| inländisch (`domestic`) | nur Vorsteuer: Zeilen, die einen Satz auf die Nettosumme zu Konten der Wurzelart Asset addieren |
| innergemeinschaftlicher Erwerb von Waren (`eu_goods`) | Vorsteuer addiert und geschuldete Steuer abgezogen zu denselben Sätzen, auf den Konten des Erwerbs |
| Leistung aus der EU, Leistung aus einem Drittland, inländischer Reverse Charge (`eu_service_rc`, `third_country_rc`, `domestic_rc`) | Vorsteuer addiert und geschuldete Steuer abgezogen zu denselben Sätzen, auf den Konten des § 13b UStG |

Die Konten des Erwerbs und des § 13b UStG sind an ihrer Nummer in den deutschen Standardkontenrahmen von ERPNext erkannt (SKR03, SKR04 und „Standard with numbers“: `ACCOUNT_ROLES`) und, wo die Nummer keine Standardnummer ist, an den Wörtern 13b und innergem. in ihrem Namen. Die Einfuhr von Waren mit ihrer Einfuhrumsatzsteuer und alles andere, was die Zeilen nicht sagen, wird nicht erkannt.

**Wo die Sätze liegen.** Die allgemeinen Kontenrahmen von ERPNext führen den Satz an den Zeilen der Vorlage. Die deutsche Einrichtung von ERPNext nicht: Dort nennen die Zeilen der Einkaufssteuer-Vorlage die Steuerkonten mit dem Satz 0, und jede Artikelzeile nennt eine Artikelsteuervorlage des Unternehmens („19 %“, „7 %“, „0 %“), die jedes dieser Konten auf seinen Satz abbildet; ERPNext leitet daraus den `item_tax_rate` des Artikels ab, und eine Rechnung nur mit der Belegvorlage und ohne Artikelsteuervorlage bekommt eine Steuer von 0,00. Das Paket liest den Satz einer solchen Zeile aus dem, womit ERPNext rechnet: dem einen Satz außer 0, den die Artikelsteuervorlagen des Unternehmens ihrem Konto geben (`site_values.with_item_rates`); ein Konto, das sie verschieden besteuern, wie die Einfuhrumsatzsteuer, hat keinen Satz, und seine Vorlage wird nicht erkannt. Der Satz eines Kontos (`Account.tax_rate`) wird nicht gelesen: ERPNext rechnet nicht mit ihm. Eine Vorlage, deren Zeilen alle den Satz 0 haben, ist von der zweiten Art (`site_values.rates_in_accounts`), und die Artikelsteuervorlage eines Satzes ist die des Unternehmens, die jedem Konto der Vorlage den Satz seiner Zeile gibt, wo diese Zeile zu dem Satz gehört, und sonst 0 (`site_values.item_templates`).

**Welche Vorlage ein Fall nimmt.** Die Entscheidung hält fest, woher ihre Vorlage kommt (`tax_template_source`):

| Herkunft | Wann |
|---|---|
| `tax_rule` | eine Steuerregel von ERPNext gibt dem Lieferanten am Tag des Belegs eine Vorlage (ERPNexts eigene Parteidaten, mit Gruppe, Steuerkategorie und Adressen des Lieferanten), und diese Vorlage bucht den Steuerfall; für den inländischen Fall nur, wo sie eine Zeile für jeden Satz hat, den der Beleg druckt, oder wo alle inländischen Vorlagen gleich buchen |
| `supplier` | unter Vorlagen, die dasselbe buchen, die, mit der die letzte Rechnung des Lieferanten gebucht wurde |
| `only` | unter Vorlagen, die dasselbe buchen, die erste nach Namen |
| `rates` | die Vorlagen des Falls buchen Verschiedenes, und eine Art zu buchen hat eine Zeile für jeden Satz, den der Beleg druckt, etwa eine Vorlage je Satz auf einem allgemeinen Kontenrahmen |

Der inländische Fall wird zu den Sätzen besteuert, die der Beleg druckt, also wählen die Sätze seine Vorlage vor allem anderen. Eine Steuerregel, die die Vorlage für 19 % gibt, hält einen Beleg zu 7 % nicht von der Vorlage fern, die diesen Satz hat. Unter den inländischen Vorlagen, die jeden gedruckten Satz haben, kommen die mit genau diesen Sätzen zuerst: Ein Beleg zu 7 % nimmt die Vorlage für 7 % und nicht eine für 19 % und 7 %, und ein Beleg mit beiden Sätzen nimmt die für beide. Wo diese noch Verschiedenes buchen, wird die genommen, mit der die letzte Rechnung des Lieferanten gebucht wurde (`supplier`), sonst keine. Eine Steuerschuldumkehr wird zum deutschen Satz jeder Zeile besteuert und nicht zu dem, was der Verkäufer druckt, also ändert ein Satz auf dem Beleg ihre Vorlage nicht.

Wo nichts davon die Vorlagen eines Falls unterscheidet oder keine den Fall bucht, wird keine Rechnung gemacht, und die Prüfung `documents.tax_template_known` schlägt fehl mit dem Grund `tax_template_unknown` (der Steuerfall), `tax_rate_unknown` (der Satz) oder `item_tax_template_unknown` (der Satz, wo das Unternehmen seine Sätze in Artikelsteuervorlagen führt): Der Beleg wird gehalten mit dem Grund, der nennt, was fehlt, und nie mit einer Steuer von null gebucht; eine Person legt die Vorlage an und lässt den Beleg neu bewerten. Eine falsche Vorlage wird nie gewählt. Die Prüfung schützt die Bücher: Auch die Bestätigung einer Person macht den Entwurf nicht. Auf der deutschen Einrichtung von ERPNext sind die Fälle inländisch, innergemeinschaftlicher Erwerb und § 13b UStG auf SKR03, SKR04 und „Standard with numbers“ erkannt, die beiden Leistungen und der inländische Reverse Charge durch dieselbe Vorlage, weil die Standardvorlagen sie gleich buchen.

**Die Steuerzeilen.** Führt das Unternehmen seine Sätze in Artikelsteuervorlagen, stehen die Zeilen der Vorlage, wie das Unternehmen sie gemacht hat (Satz 0, `On Net Total`), und jede Position bekommt die Artikelsteuervorlage ihres Satzes (`item_tax_template`; die Belegvorlage genügt nicht). Liegen die Sätze an den Zeilen, bekommt ein Beleg zu einem Satz die Zeile der Vorlage zu diesem Satz (`On Net Total`), und ERPNext rechnet ihre Steuer aus; ein Beleg zu mehreren Sätzen bekommt eine Zeile je Satz zu der Steuer, die der Beleg für ihn druckt (`Actual`), weil eine Vorlage Zeilen keine verschiedenen Sätze geben kann, und die Prüfung `documents.tax_rates_known` macht einen solchen Entwurf zum Vorschlag (`tax_taken_as_printed`). Die Positionen eines Satzes müssen sich zu dem addieren, was der Beleg zu ihm besteuert, jede auf Cent, wie ERPNext eine Position führt (eine Position auf genau einem halben Cent gilt als nicht passend, weil sie in beide Richtungen gerundet werden kann); sonst nimmt der Entwurf eine Position je Satz, wo das sicher ist ([Aktionen](#aktionen)), und `vat_breakdown_differs` verhindert die Rechnung, wo es das nicht ist. Eine Zeile ohne eigenen Satz auf einem Beleg, der genau eine Zeile der Steueraufstellung druckt, bekommt den Satz dieser Zeile, und die Vorschau sagt es (`rate_sources`, Quelle `vat_breakdown`); die Prüfung `documents.tax_rates_known` zählt diesen Satz als bekannt. Bei einer Gutschrift sind die Beträge negativ.

**Eine Steuer, um einen Cent anders gedruckt.** Druckt ein Beleg mit einer Zeile der Steueraufstellung und einer Position eine Steuer, die von seiner Bemessungsgrundlage mal seinem Satz auf Cent um einen Cent und ungerundet um höchstens einen Cent abweicht, trägt die Position den Bruttobetrag (Nettobetrag und gedruckte Steuer), und die Steuerzeilen sind in ihm enthalten (`included_in_print_rate`; die Vorschau sagt `tax_included` und behält den Nettobetrag der Position in `net_amount`, den das Formular der Entscheidung auf dem Konto zeigt). So bucht ERPNext selbst einen Bruttobetrag: es rechnet den Nettobetrag aus dem Bruttobetrag aus und die Steuer als Differenz, also die Steuer, die der Beleg druckt. Das geschieht nur, wo der Nettobetrag aus dem Bruttobetrag zurückkommt, gleich wie gerundet wird, sodass die Summen von ERPNext genau die gedruckten sind, was die Prüfung `documents.totals_reproduce` bestätigt. Eine Steuerschuldumkehr und ein Beleg mit mehreren Zeilen der Steueraufstellung behalten die Steuer, die ERPNext ausrechnet, und die Prüfung nennt die Differenz. Die Steuer einer Kleinbetragsrechnung, die der Konsens aus ihrer Bruttosumme ausrechnet, weil sonst nichts gedruckt ist, wird ebenso aus dieser Bruttosumme gebucht, wo das Unternehmen seine Sätze in Artikelsteuervorlagen führt und die ausgerechnete Steuer um einen Cent vom Nettobetrag mal Satz abweicht, sodass ERPNext Nettobetrag, Steuer und Bruttosumme wie ausgerechnet ergibt; liegen die Sätze an den Zeilen, behält sie ihre Zeile mit festem Betrag (`Actual`), die ERPNext nicht in einen Bruttobetrag einschließt. In beiden Fällen macht die Prüfung `documents.tax_rates_known` sie zum Vorschlag (`tax_worked_out_from_gross`).

**Eine Rundungsdifferenz.** Ein Verkäufer, der die Steuer jeder Zeile rundet oder sie aus ungerundeten Preisen rechnet, druckt eine Steuer, die um einen oder zwei Cent von Nettosumme mal Satz abweicht, und das auf jeder Rechnung. Druckt ein Beleg mit einem inländischen Satz eine solche Steuer und wird er nicht wie oben aus seinem Bruttobetrag gebucht, nimmt seine Steuerzeile die Steuer wie gedruckt (`Actual`), und der Entwurf sagt das in seinen Bemerkungen und die Entscheidung in einer Zeile (`tax_note`): „Die Steuer wird gebucht, wie der Beleg sie ausweist: Sie weicht um eine Rundungsdifferenz des Verkäufers von Nettosumme mal Steuersatz ab.“ Die Nettosumme muss die des Belegs sein, was `documents.totals_reproduce` wie immer prüft. Wie weit die Steuer abweichen darf, folgt aus der Zahl der Zeilen zu dem Satz (`plans.rounding_bound`): Die auf Cent gerundete Steuer einer Zeile liegt höchstens einen halben Cent daneben, also erklären eine oder zwei Zeilen einen Cent und drei oder mehr zwei; mehr als zwei Cent sind nie eine Rundung, wie viele Zeilen es auch sind, und lassen die Prüfung mit beiden Beträgen fehlschlagen. Das geschieht nur, wo der Satz an der Zeile der Vorlage liegt, weil eine Zeile mit festem Betrag nicht zu Artikelsteuervorlagen passt; ein Unternehmen, das seine Sätze in Artikelsteuervorlagen führt, bucht einen solchen Beleg mit einer Vorlage, die den Satz an der Zeile hat, wo es eine hat ([Welche Vorlage ein Fall nimmt](#die-steuervorlage)), und sonst schlägt die Prüfung fehl wie bisher. Es geschieht nie bei einer Steuerschuldumkehr, deren Steuer der Beleg nicht druckt: Ein Verkäufer aus einem anderen Mitgliedstaat, der deutsche Umsatzsteuer druckt, lässt die Prüfung weiter fehlschlagen.

**Der Satz eines Reverse Charge.** Ein Reverse Charge druckt den Satz 0, aber das Unternehmen schuldet den deutschen Satz, 19 % oder den ermäßigten von 7 %, und ERPNext nimmt ihn aus der Artikelsteuervorlage jeder Zeile. Darum bekommt jede Zeile die Artikelsteuervorlage ihres deutschen Satzes, nie die des gedruckten (`reverse_charge.py`, die Tatsache `tax_line_rates`):

| Woher der Satz kommt | Wann | Der Entwurf |
|---|---|---|
| die Geschichte des Lieferanten (`history`) | jede frühere Zeile des Lieferanten auf demselben Konto, unter einer Vorlage desselben Steuerfalls, wurde mit einer Artikelsteuervorlage eines Satzes gebucht | darf automatisch sein |
| die Lesung (`reading`) | die Lesung gibt der Zeile einen Satz außer 0 | ein Vorschlag |
| der Regelsatz (`standard`) | nichts gibt einen Satz | ein Vorschlag zu 19 % |

Ein Vorschlag lässt die Prüfung `documents.tax_rates_known` mit dem Grund `reverse_charge_rate_proposed` fehlschlagen, der jede Zeile und ihren Satz nennt und sagt, dass der ermäßigte Satz gelten kann: Eine Person bestätigt den Satz oder korrigiert die Artikelsteuervorlage im Entwurf. Liegen die Sätze an den Zeilen, addieren und ziehen die Zeilen der Vorlage zu dem einen Satz der Positionen die Steuer ab; Positionen zu verschiedenen Sätzen können sie nicht teilen und halten die Rechnung (`reverse_charge_rates_mixed`). Ein Reverse Charge addiert und zieht dieselbe Steuer ab, darum sind seine Summen, was der Beleg druckt, welche Steuer es auch sei: Die Prüfung `documents.reverse_charge_posts` liest deshalb die Zeilen, die ERPNext ausrechnet, und schützt die Bücher, wo die addierte Vorsteuer und die abgezogene geschuldete Steuer nicht derselbe Betrag über 0 sind (`reverse_charge_not_posted`).

### Die Umsatzsteuerkategorie

Die Umsatzsteuerkategorie, die der Beleg druckt (`vat_breakdown.category`, und die Kategorien der Zeilen, wo die Aufstellung keine nennt), entscheidet, was der Sitz des Ausstellers offen lässt (`fixed_rules.py`):

| Kategorie | Aussteller in Deutschland | Aussteller in der EU | Aussteller in einem Drittland |
|---|---|---|---|
| Regelsatz (S, L, M) | inländisch oder ohne Steuer | inländische Umsatzsteuer eines ausländischen Ausstellers: wie nach dem Sitz | wie nach dem Sitz |
| null (Z), befreit (E) | inländisch oder ohne Steuer | wie nach dem Sitz | Leistung, Reverse Charge (`third_country_rc`) |
| Reverse Charge (AE) oder der gedruckte Wortlaut des § 13b UStG | inländischer Reverse Charge (`domestic_rc`), fest; gehalten, wo der Beleg auch Umsatzsteuer berechnet (`vat_categories_mixed`) | wie nach dem Sitz (`eu_goods` oder `eu_service_rc`) | Leistung, Reverse Charge (`third_country_rc`) |
| innergemeinschaftliche Lieferung (K) | gehalten (`vat_category_contradicts_seat`) | wie nach dem Sitz (`eu_goods` oder `eu_service_rc`) | gehalten (`vat_category_contradicts_seat`) |
| Ausfuhr (G) | gehalten (`vat_category_contradicts_seat`) | gehalten (`vat_category_contradicts_seat`) | gehalten: Das Unternehmen führt die Ware ein und schuldet die Einfuhrumsatzsteuer dem Zoll, die nicht auf der Rechnung des Lieferanten steht (`third_country_goods_import_vat`) |
| nicht steuerbar (O) | inländisch oder ohne Steuer | wie nach dem Sitz | Leistung, Reverse Charge (`third_country_rc`) |

„Wie nach dem Sitz“ ist die Regel des Sitzes ohne Kategorie: Ein Aussteller in der EU, der keine Umsatzsteuer druckt, überlässt dem Modell, Ware (`eu_goods`) von Leistung (`eu_service_rc`) zu unterscheiden; einer, der deutsche Umsatzsteuer druckt, wird gehalten, wo das Modell Ware antwortet. Der inländische Reverse Charge wird dem Modell nie angeboten: Nur die Regeln legen ihn fest.

### Zeit und Gegenprobe

Der Job einer Auswertung darf so lange dauern wie die Aufrufe beider Fragen zusammen: die Grenze jeder Vorlage für jede ihrer Lesungen und jedes der Modelle des Unternehmens, also bis zu 2 400 + 1 200 Sekunden mit den Grenzen, die die beiden Vorlagen mitbringen (`engine._longest_call`). Eine Gegenprobe an `documents.structure` stellt beide Fragen.

## Aktionen

Die drei Aktionen (`actions.py` erklärt sie, `plans.py` macht ihre Vorschauen ohne Frappe, `actions_site.py` führt sie auf einer Site aus) nehmen ihre ganze Eingabe aus den Fakten der Entscheidung. Alle drei laufen als handelnder Benutzer des Unternehmens.

**`documents.draft_invoice`** macht eine Eingangsrechnung mit dem Dokumentstatus 0 und sonst nichts:

- der Lieferant, den die Stammdaten nennen (ein Lieferant wird nie angelegt oder geändert), Nummer und Datum des Lieferanten, die Währung, das Buchungsdatum nach der Regel (der Parameter *Am Tag des Belegeingangs buchen*; sonst das Datum des Belegs), die Fälligkeit, die der Beleg nennt (sonst das Buchungsdatum), und seine Zahlungsbedingungen in den Bemerkungen;
- eine Position je Zeile, mit ihrem Konto, und was die Zeile getrennt druckt: der Listenpreis (`price_list_rate`), der Rabatt je Einheit (`discount_amount`) und der Nettopreis (`rate`), nie ein Rabatt, der in einem Betrag versteckt ist. Ergeben Menge, Preis und Rabatt nicht genau den Nettobetrag in der Genauigkeit eines Preises, ist die Zeile ein Stück zu ihrem Nettobetrag, und ihre Beschreibung sagt, was gedruckt war. Eine Zeile, die keinen Nettobetrag druckt, ergibt ihre Menge mal ihren Nettopreis, abzüglich ihres Rabatts und zuzüglich ihres Zuschlags; eine Position trägt nie einen Betrag, den der Beleg nicht stützt, und eine Zeile, die weder Nettobetrag noch Nettopreis druckt, verhindert die Rechnung (`line_amount_missing`), außer der Entwurf nimmt eine Position je Satz. Ein Zuschlag auf einer Zeile steht in ihrer Beschreibung. Ein Rabatt des ganzen Belegs ist der Rabatt der Rechnung (auf die Nettosumme angewandt), den ERPNext auf jede Position im Verhältnis zu ihrem Nettobetrag verteilt; ein Rabatt eines Belegs, dessen Zeilen mehrere Sätze haben, gehört auf einer E-Rechnung zu einem Satz und wird nicht übernommen (`document_discount_several_rates`), ebenso wenig ein Zuschlag des ganzen Belegs und ein Rabatt auf einer Gutschrift, die verhindern, dass die Rechnung gemacht wird;
- die Steuerzeilen des Steuerfalls ([Die Steuervorlage](#die-steuervorlage)), eine je Steuersatz des Belegs, sodass ein Beleg mit mehreren Sätzen seine Aufteilung wiedergibt;
- eine Gutschrift ist eine Rücksendung: ihre Mengen sind negativ, das Vorzeichen kommt aus der Art des Belegs und nie aus dem Gedruckten;
- ein Beleg, gesichert ohne Zeilen, hat eine Position je Steuersatz und Konto und die Bemerkung „Die Zeilen des Belegs wurden nicht übernommen: eine Zeile je Steuersatz.“;
- ebenso ein Beleg, dessen Zeilen die Bemessungsgrundlage eines Satzes auf Cent nicht ergeben oder von dessen Zeilen eine keinen Betrag druckt, wo das sicher ist: eine Position je Zeile der Steueraufstellung zu der Bemessungsgrundlage, die der Beleg druckt, benannt `Total at VAT rate <Satz> %`, mit den Namen ihrer Zeilen als Beschreibung, sofern die Bemessungsgrundlagen die Nettosumme ergeben, der Beleg keinen eigenen Rabatt oder Zuschlag hat, keine Zeile zurückgehalten ist, jede Zeile den Satz einer Zeile der Steueraufstellung hat und die Zeilen jeder Steuerzeile ihr Konto, ihre Behandlung als Anlage oder Aufwand und bei einer Steuerschuldumkehr ihren deutschen Satz teilen. Sonst bleibt die Sperre; eine zurückgehaltene Zeile geht nie in einer Position je Satz auf;
- die Originaldateien des Bündels werden an die Rechnung gehängt (sie verlassen den Eingang als angehängte Dateien) und der Datensatz des Belegs als `document-record.json`;
- das Feld `automation_decision` wird auf die Entscheidung gesetzt ([unten](#das-feld-an-der-eingangsrechnung)).

ERPNext muss genau die Summen ausrechnen, die der Beleg druckt: Nettosumme, Steuer und Bruttosumme. Wenn die Kette schließt, wird die Rechnung der Entscheidung gemacht, ohne sie zu speichern, und ERPNext rechnet sie aus (`actions_site.erpnext_values`, die Tatsache `tax_computed`); die Vorschau hält, was ERPNext ausgerechnet hat: die Summen (`expected`), die Steuer jedes Satzes (`tax_by_rate`) und die Steuer jedes Kontos (`tax_posted`), oder was ERPNext gesagt hat, wo es nicht rechnen konnte. Die Prüfung `documents.totals_reproduce` schlägt mit beiden Beträgen fehl, wo sie von dem abweichen, was der Beleg druckt, auch für die Steuer eines Satzes; nach dem Entwurf werden die Summen, die ERPNext ausgerechnet hat, noch einmal zurückgelesen, und wo sie abweichen, wird der Entwurf nicht gemacht und der Grund nennt beide Beträge. Eine Rundungszeile wird nie gemacht. Eingereicht wird der Entwurf nur im Modus Automatisch, wenn jede Prüfung bestanden ist (der Entwurfsmechanismus [der Maschine](engine.md#entwurfs-aktionen)).

**`documents.attach_to_invoice`** hängt einen schon gesehenen Beleg (die Kopie einer Rechnung, dieselbe Rechnung in anderer Form, den Erstattungsbeleg, der die Nummer seiner Gutschrift druckt) mit dem Datensatz des Belegs an die vorhandene Rechnung, statt ihn zu buchen. Eine reine Steuer-Gutschrift, die die Rechnung davor nennt, wird an diese Rechnung gehängt (die Rechnung desselben Lieferanten mit dieser Nummer), und ein Kommentar sagt, dass ihr Steuerfall Reverse Charge nach dem Sitz des Ausstellers ist: ein Vorschlag an der Rechnung, nie eine Änderung. Die Aktion ändert keine Rechnung, eine gebuchte erst recht nicht. Rückgängig gibt sie die Dateien zurück, wo die Rechnung sie hergibt.

**Geschützte Dateien.** Eine Site kann ihre Buchführungsnachweise mit der DocType-Eigenschaft Protect Attached Files unveränderlich halten: Eine File, die an einem eingereichten Beleg einer solchen Art hängt, kann nicht mehr verschoben, geändert oder gelöscht werden, während eine neue File noch hinzukommen darf. Deshalb werden die Originale an die Rechnung gehängt, solange sie ein Entwurf ist, vor jedem Einreichen (einen Entwurf, den die Maschine verwirft, gibt sie zurück, solange er noch Entwurf ist, und ein Entwurf, den eine Person eingereicht hat, behält sie für immer), und ein Beleg, der an eine vorhandene, meist eingereichte Rechnung angehängt wird, wird eine neue File dieser Rechnung mit demselben Inhalt, und die Kopie im Eingang, die an keinem Beleg hängt, wird gelöscht. Ein Rückgängig einer solchen Anhängung schlägt mit einem Satz fehl, der sagt, dass die Rechnung ihre Dateien schützt, und ändert nichts. Die Site-Tests laufen mit der Eigenschaft aus und an.

**`documents.file_away`** verschiebt, was keine Rechnung ist (Proforma-Rechnung, Auftragsbestätigung, Mahnung, alles andere), und eine Datei an einem gebuchten Beleg in den Ordner Attachments mit einem Kommentar, der den Grund nennt (die Art oder den gebuchten Beleg), und bucht nichts. Rückgängig verschiebt sie die Dateien zurück.

Parameter von `documents.draft_invoice`: *Am Tag des Belegeingangs buchen*, *Nur vorschlagen* (die Regel handelt nie von selbst, welchen Modus sie auch hat) und *Mengeneinheit* (Nos, wenn leer). Der deutsche Satz eines Reverse Charge ist kein Parameter: Er kommt aus der Geschichte des Lieferanten, sonst wird er vorgeschlagen ([Die Steuervorlage](#die-steuervorlage)).

## Prüfungen

Jede Prüfung hat einen Grund, mit dem eine Person etwas anfangen kann, und eine Prüfung, deren Eingabe fehlt, schlägt fehl. Eine Prüfung, die **die Bücher schützt**, verweigert auch die Bestätigung einer Person; eine Prüfung, die **nur die Automatik sperrt**, macht aus einem sicheren Ergebnis einen Vorschlag.

| Prüfung | Schlägt fehl mit | Klasse |
|---|---|---|
| `documents.addressee_is_company` | `addressee_not_company` | Bücher |
| `documents.supplier_matched` | `supplier_not_found`, `supplier_ambiguous`, `supplier_conflict` | Bücher |
| `documents.not_a_duplicate` | `duplicate_document` | Bücher |
| `documents.fixed_rules_respected` | `fixed_rules_not_respected` (mit dem Code der Regel) | Bücher |
| `documents.lines_assigned` | `lines_not_assigned` (mit `no_lines`, `lines_held`, `line_amount_missing`, `document_charge`, `return_discount`, `vat_breakdown_differs` oder `record_missing`) | Bücher |
| `documents.totals_reproduce` | `totals_differ` (der gedruckte und der ausgerechnete Betrag) | Bücher |
| `documents.period_open` | `period_closed` (der Tag, bis zu dem die Bücher geschlossen sind) | Bücher |
| `documents.currency_is_company_currency` | `currency_differs` | Bücher |
| `documents.bundle_not_held` (alle drei Aktionen) | `bundle_held` (mit dem Code des Haltens) | Bücher |
| `documents.attach_target_known` (Anhängen) | `attach_target_missing` | Bücher |
| `documents.tax_template_known` | `tax_template_unknown` (der Steuerfall), `tax_rate_unknown` (der Satz), `item_tax_template_unknown` (der Satz), `reverse_charge_rates_mixed` (die Sätze) | Bücher |
| `documents.reverse_charge_posts` | `reverse_charge_not_posted` (die Vorsteuer und die geschuldete Steuer, die ERPNext ausrechnet) | Bücher |
| `documents.tax_rates_known` | `reverse_charge_rate_proposed` (jede Zeile und ihr Satz), `tax_taken_as_printed` (die Sätze), `tax_worked_out_from_gross` (der Satz) | nur Automatik |
| `documents.automatic_allowed` | `proposal_only_rule` | nur Automatik |
| `documents.vat_printed` | `no_vat_printed` (der Steuerfall) | nur Automatik |
| `documents.recipient_printed` | `no_recipient_printed` | nur Automatik |
| `documents.number_printed` | `no_number_printed` | nur Automatik |
| `documents.addressee_confirmed` | `addressee_by_name_alone` | nur Automatik |

`documents.vat_printed` schützt einen Beleg, dessen Datensatz sagt, dass er keine Umsatzsteuer ausweist (`no_vat_printed`): Wo der Steuerfall kein Reverse Charge ist, können beide Lesungen die Umsatzsteuer übersehen haben, und der Bruttobetrag würde ohne seine Vorsteuer zum Aufwand. Sie besteht, wo der Beleg sagt, warum er keine berechnet (eine Steuerzeile der Kategorie `exempt` oder `not_subject` oder der Wortlaut einer Befreiung), oder wo der Fall `no_tax` ist und die letzten Rechnungen des Lieferanten ohne Steuer gebucht wurden (`tax_case_is_latest`); sonst bestätigt eine Person, dass keine Umsatzsteuer berechnet wird. Die Startregel, die ohne Person bucht, prüft nur die Schwelle, die ein inländischer Lieferant, der zuvor mit inländischer Steuer gebucht wurde, für einen solchen Beleg besteht; diese Prüfung ist es, die ihn zum Vorschlag macht.

**Eine Kleinbetragsrechnung** (§ 33 UStDV, `fixed_rules.small_amount`: eine Rechnung oder Quittung eines inländischen Verkäufers in EUR mit einer Bruttosumme über 0 und bis 250) muss weder ihren Empfänger noch eine Nummer nennen. Eine, die keinen Käufer ausweist und deren Adressat nicht gedruckt ist, wird nicht für den Adressaten gehalten: Sie wird für das Unternehmen gebucht, bei dessen Belegen sie liegt, und `documents.addressee_is_company` besteht (`recipient_not_printed_small_amount`), aber `documents.recipient_printed` macht sie zum Vorschlag (`no_recipient_printed`). Eine, deren Lesungen keine Nummer geben, wird ohne gesichert, und eine Nummer, die nur eine Art von Lesung gibt, wird mit der Beobachtung `unconfirmed_value_dropped` weggelassen; der Entwurf hat keine Rechnungsnummer des Lieferanten, und `documents.number_printed` macht ihn zum Vorschlag (`no_number_printed`). Ein solcher Beleg ist schon gesehen, wo eine Rechnung desselben Verkäufers dasselbe Datum und dieselbe Gesamtsumme hat (`duplicates.find_duplicate`, das das Rechnungsdatum, sonst das Buchungsdatum, und die Gesamtsumme jeder nicht stornierten Eingangsrechnung liest). Über 250, bei einem ausländischen Verkäufer oder wo ein Käufer gedruckt ist, der jemand anderes ist, ändert sich nichts.

Der Zeitraum ist geschlossen bis zum späteren aus dem Tag, der in den Konteneinstellungen gesperrt ist, und dem Ende des letzten eingereichten Periodenabschlusses des Unternehmens. Ein Beleg in Fremdwährung wird in diesem Paket gehalten. Die Codes der Gründe sind Teil des öffentlichen Vertrags.

## Der Vergleicher

Der Vergleicher des Auslösers sagt der Maschine, was eine Person getan hat. Für einen Entwurf, den eine Person eingereicht hat, stimmt `compare_draft` zu, wo die Rechnung der Vorschlag ist, und widerspricht, wo nicht, mit den Feldern, die sich unterscheiden, und je beiden Werten: Lieferant, Nummer und Daten des Belegs, Währung, Steuervorlage, Nettosumme, Steuer und Bruttosumme, Zahl der Positionen und je Position ihr Konto und ihr Betrag. Die Entscheidung hält fest, was die Person genau geändert hat. Für eine Schattenentscheidung sieht er auf die Datei: Eine Rechnung, an der die Datei hängt, wird ebenso verglichen; eine Datei an der vorgeschlagenen Rechnung stimmt für ein Anhängen zu, und eine Datei außerhalb des Eingangs ohne Buchung stimmt für einen abgelegten Beleg zu.

## Das Entscheidungsformular

Wer eine Entscheidung des Pakets öffnet, liest in Worten, was die Regel tun würde oder getan hat (`views.py`; die Aktionen erklären `describe`, der Auslöser beschreibt den Beleg):

- **Der Beleg:** seine Datei, im Kopf des Formulars und unter Das Dokument mit ihrem Dateinamen genannt und nur für jemanden verlinkt, der sie öffnen darf; seine Art, Nummer, Datum, Verkäufer und Summe, was aus ihm wird (buchen, anhängen, den Steuerfall vorschlagen, ablegen, für eine Person halten) und warum er gehalten wird, und was nicht bekannt ist. Ein Halt aus einem Grund der Lesungen wird in Worten genannt, mit dem Feld oder der Prüfung, die der Datensatz des Belegs angibt (etwa „Ein Kernwert wird von zu wenigen Lesungen gegeben: totals.total_vat“); der Kommentar an einem Eintrag der Upload-Warteschlange sagt dasselbe. Ein Beleg, der allein aus seinen Seitenbildern gelesen wurde, sagt das in einer eigenen Zeile (Wie der Beleg gelesen wurde).
- **`documents.draft_invoice`:** der Lieferant (oder der anzulegende Lieferant, mit Name und USt-IdNr., die der Beleg druckt), Nummer und Daten, die Währung, der Steuerfall und seine Vorlage, Nettosumme, Steuer und Gesamtsumme, jede Zeile mit ihrem Konto und Betrag auf der Soll- oder Haben-Seite, jedes Steuerkonto mit der Steuer, die ERPNext dafür rechnet (auch wo die Sätze in Artikelsteuervorlagen liegen und die Zeilen der Vorlage keinen tragen; eine Zeile, die der Satz keiner Position erreicht, fehlt), die Verbindlichkeit an den Lieferanten auf der anderen Seite, sodass der Beleg aufgeht, wie ERPNext ihn buchen wird, und in Sätzen die Steuer zu jedem Satz (was der Beleg druckt und was ERPNext rechnet, als fehlgeschlagen gezeigt, wo beides abweicht), die Artikelsteuervorlage, die die Positionen eines Satzes bekommen, was die Rechnung verhindert, was mit der Steuer nicht stimmt, dass die Regel nur vorschlägt und welche Originaldateien und welcher Datensatz an die Rechnung gehängt werden.
- **`documents.attach_to_invoice`:** die Rechnung, der der Beleg hinzugefügt wird, und die Dateien, die hinzukommen, oder die Rechnung, die eine reine Steuer-Gutschrift nennt, mit dem Satz, dass ihr Steuerfall dort nur vorgeschlagen wird.
- **`documents.file_away`:** die Art des Belegs, dass seine Dateien den Eingang verlassen und dass nichts gebucht wird.

Die zweite Frage ist an der Entscheidung neben der ersten sichtbar: Unter dem Modellschritt zeigt das Formular die Folgefrage mit Vorlage und Version, Modell, den gesendeten Fakten (die Belegübersicht, die Zeilen, die Historie des Lieferanten, der Kontenplan, die Steuerentscheidung), ihren Lesungen mit den Antworten und ihrer Rohantwort; die Fakten, die sie hinzugefügt hat, stehen unter den Fakten, die die Entscheidung verwendet hat.

## Die Änderung eines Vorschlags durch eine Person

Ein Vorschlag, der einen Entwurf gemacht hat, endet auf einem von drei Wegen, und der Entwurfsmechanismus des Kerns hält jeden fest:

- Die Person **reicht den Entwurf unverändert ein**: Der Vergleicher stimmt zu, und die Entscheidung ist bestätigt.
- Die Person **korrigiert den Entwurf und reicht ihn ein**: Der Vergleicher widerspricht und nennt jedes Feld, das sich unterscheidet, mit beiden Werten. Er vergleicht jedes Feld, mit dem der Entwurf gemacht ist: Lieferant, Nummer und Daten, Währung, Steuervorlage, ob es eine Rücksendung ist, den Rabatt des Belegs, die Bemerkungen (nur wo die Zahlungsbedingungen, die der Entwurf schrieb, nicht mehr darin stehen), die Summen, die Zahl der Positionen und je Position Name, Menge, Einheit, Listenpreis, Rabatt, Preis, Konto, Artikelsteuervorlage und Betrag, und die Zahl der Steuerzeilen und je Zeile ihr Konto, ihre Wirkung und ihren Betrag (oder ihren Satz). Die Entscheidung hält den korrigierten Entwurf als Änderung der Person fest, woraus eine Regel verbessert wird und was das Tor zählt.
- Die Person **verwirft den Entwurf durch Löschen oder Stornieren**: Der Kern hält die Ablehnung fest (`draft_deleted`, `draft_cancelled`). Das Löschen eines Belegs löscht die Dateien, die an ihm hängen, und der Entwurf hält die Originalbelege; deshalb gibt ein Hook beim Löschen einer Eingangsrechnung (`release_files`) die Originale eines Entwurfs, den eine Entscheidung gemacht hat, zuerst dem Eingang zurück, wo keine Entscheidung mehr auf sie wartet; der Datensatz des Belegs geht mit dem Entwurf. Eine stornierte Rechnung behält ihre Dateien. Ein Entwurf, den keine Entscheidung gemacht hat, und eine eingereichte Rechnung bleiben unberührt.

Ein Entwurf, den eine Person geändert hat, wird von der Maschine nie überschrieben und nie eingereicht, wie der Kern sagt ([Entwurfs-Aktionen](engine.md#entwurfs-aktionen)).

## Die Starterregeln

`documents_rules.load_starter_rules(company)` (POST, nur Manager; der Knopf **Belegregeln laden** der Automatisierungs-Einstellungen) lädt fünf Regeln als Entwürfe im Modus Schatten mit ihren Titeln in der Sprache des Managers; nichts wird freigegeben, und ein Schlüssel, der in irgendeiner Version besteht, bleibt, wie er ist. Jede Regel fragt `documents.structure` als Modellschritt (die Antwort heißt `reading`).

| Regel | Bedingungen | Aktion |
|---|---|---|
| Belege: Eingangsrechnung aus Beleg | die Route ist `book`; die Lesung ist gesichert, mit ihren Zeilen; der Lieferant ist bekannt und hat frühere Zeilen; jedes gewählte Konto ist das Mehrheitskonto des Lieferanten; der Steuerfall ist der der letzten früheren Zeilen des Lieferanten; die festen Regeln sind eingehalten; keine Zeile wird gehalten | `documents.draft_invoice` |
| Belege: Eingangsrechnung als Vorschlag aus Beleg | die Route ist `book`, die Lesung ist gesichert, und ein Teil des Tors oben schlägt fehl (ein neuer Lieferant, ein Konto, das nicht das Mehrheitskonto ist, ein anderer Steuerfall, Zeilen, die nicht gesichert sind, etwa ein Beleg, gesichert ohne Zeilen, eine feste Regel, die hält, eine gehaltene Zeile) | `documents.draft_invoice`, *Nur vorschlagen* |
| Belege: Schon gesehenen Beleg anhängen | die Route ist `attach` | `documents.attach_to_invoice` |
| Belege: Reine Steuer-Gutschrift | die Route ist `propose_tax_change` | `documents.attach_to_invoice` |
| Belege: Ablegen, was keine Rechnung ist | die Route ist `file_away` | `documents.file_away` |

Die zwei Rechnungsregeln schließen sich bei jedem Beleg aus. Die zweite macht einen Entwurf, den eine Person bestätigt: einen vorbefüllten Entwurf statt nichts und nie eine Handlung von selbst (die Prüfung `documents.automatic_allowed` schlägt fehl). Ein Lieferant, den die Stammdaten nicht kennen, gehört zu den Belegen, die sie nimmt, und ist ein Halten: Die Prüfung `documents.supplier_matched` schlägt fehl, es wird kein Entwurf gemacht, und der Vorschlag hält die einzutragenden Werte (Name, USt-IdNr. und Konten, die der Beleg druckt, stehen in seinen Fakten und in seinem Datensatz). Was die Regeln sonst übrig lassen, etwa ein Beleg, der gehalten wird, ist eine Entscheidung ohne Regel und mit ihrem Grund (`hold_reason`), was die Liste der Entscheidungen mit Grund zeigt.

Die Regeln werden im Modus Schatten geliefert. Eine Regel im Schatten macht nichts und ändert nichts, was eine Person sieht; ihr Ergebnis wird festgehalten und zählt für ihr Tor. Eine Regel befördert ein Manager: auf Vorschlag für die Entwürfe und auf Automatisch erst, wenn das Trefferquoten-Tor ([Modellschritte](model-steps.md#automatische-ausführung)) den Nachweis ihrer Vorlage und ihres Modellsatzes hat.

## Was eine Person bei jedem Ausgang sieht

| Die Datei | Was geschieht |
|---|---|
| Eine Rechnung eines Lieferanten, den die Bücher kennen, jeder Teil des Tors hält | Ein Rechnungsentwurf mit Original und Datensatz; von der Maschine nur im Modus Automatisch eingereicht. |
| Eine E-Rechnung allein (eine XML, mit oder ohne Anhänge) | Als Daten gelesen, kein Modell nach der Struktur gefragt; dieselben Ausgänge wie oben, mit der XML als Original angehängt. |
| Eine Rechnung eines neuen Lieferanten, mit anderem Konto oder Steuerfall oder gesichert ohne Zeilen | Ein Vorschlag mit einem vorbefüllten Entwurf, den die Person korrigiert und einreicht; der Vergleich hält fest, was die Person geändert hat. |
| Eine Rechnung eines Lieferanten, den die Bücher nicht kennen | Ein Vorschlag ohne Entwurf, der den anzulegenden Lieferanten nennt; ist er angelegt, Erneut auswerten. |
| Eine Rechnung, deren Steuerfall keine erkannte Vorlage oder keine Zeile für einen Satz hat | Ein Vorschlag, der den Fall oder den Satz nennt, mit einem Entwurf ohne Steuerzeilen, den die Person vervollständigt. |
| Eine Rechnung, die die Prüfungen stoppen (Summen, die nicht aufgehen, ein geschlossener Zeitraum, eine andere Währung, ein gehaltenes Bündel) | Ein Vorschlag, der die fehlgeschlagene Prüfung und, wo er sie hat, beide Beträge nennt; kein Entwurf. |
| Eine Kopie oder andere Form einer vorhandenen Rechnung | Datei und Datensatz werden an diese Rechnung gehängt; die Rechnung wird nicht geändert. |
| Eine reine Steuer-Gutschrift | Die Datei wird an die Rechnung gehängt, die sie nennt, mit einem Kommentar, der den Steuerfall vorschlägt; die Rechnung wird nicht geändert. |
| Ein Beleg, der keine Rechnung ist | Die Datei wird mit ihrem Grund aus dem Eingang verschoben; nichts wird gebucht. |
| Alles andere, etwa mehrere Belege in einer Datei oder Lesungen, die sich widersprechen | Eine Entscheidung ohne Regel mit ihrem Grund; die Datei bleibt, wo sie ist. |

## Das Feld an der Eingangsrechnung

Die Eingangsrechnung hat das Feld `automation_decision` (Automation Decision), schreibgeschützt und nicht kopiert, das die App bei Installation und Migration mit den Feldern der Belege des Pakets Buchhaltung anlegt und mit der App entfernt. Eine Site, die die App schon hatte, bekommt es bei der nächsten Migration. Ein Hook am Entscheidungsprotokoll füllt es, wenn eine Entscheidung die Rechnung als ihren Entwurf oder ihr Ergebnis nennt; eine Entscheidung im Modus Schatten nennt die Rechnung, die eine Person gemacht hat, ist keine Entscheidung für sie und verknüpft nichts, und eine Rechnung, die schon eine Entscheidung nennt, behält sie.

## Was noch bleibt

Die Prüfansicht eines Entwurfs (die Felder gegen ihre Lesungen, die Seite des Belegs) und der Weg aus einem Postfach gehören nicht zu dieser Seite. Ein Beleg in Fremdwährung wird gehalten. Die Einfuhr von Waren halten die festen Regeln, und für sie wird keine Vorlage erkannt.
