<!-- translated from docs/en/delivery.md sha256 86a6f429551a0937616cf0ed8f427a41563b637ff8c9672dc6b06d6e8e223e1d -->
# Paket Lieferung

[English](../en/delivery.md)

Das Paket Lieferung (`automatisierungsbote/packs/delivery/`) hat zwei Aktionen: `delivery.send_file` (Datei per HTTP senden) sendet eine Datei eines Falls als Formular per HTTP an ein [Lieferziel](operation.md#lieferziele), und `delivery.send_mail` (Datei per Mail senden) sendet eine als Anhang einer Mail ([Senden per Mail](#senden-per-mail)). Beide buchen nichts. Eine Regel jedes Auslösers, dessen Fakten eine Datei (File) nennen, kann die Aktionen verwenden; einen eigenen Auslöser hat das Paket für einen Beleg, der auch gebucht wird ([Ausgehende Belege](#ausgehende-belege)). Was die Aktionen ohne Frappe sind, steht in `sending.py` und `mailing.py`, die die Tests ohne Bench zu 100 % abdecken; was sie auf einer Site tun, in `delivery_site.py`.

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

## Senden per Mail

Auch `delivery.send_mail` erklärt `posts=False` und `compared=False`. Ihre Parameter:

| Parameter | Typ | Bedeutung |
|---|---|---|
| `target` | Verweis auf ein Lieferziel | ein Ziel mit dem Transport Mail: Sein E-Mail-Konto sendet, sein Empfänger empfängt |
| `file_fact` | Text, eine Zeile | der Fakt des Auslösers, der die zu sendende Datei (File) nennt |
| `source_fact` | Text, eine Zeile | der Fakt, der nennt, was geliefert wird, etwa die Rechnung, zu der eine Datei gehört; ohne ihn ist der Inhalt der Datei die Quelle |
| `not_before` | Text, `JJJJ-MM-TT` | der erste Tag, an dem etwas gesendet wird; ohne einen lesbaren Tag ist der Vorschlag nie sicher |

Jeder Parameter gehört allein der Regel: Wer einen Vorschlag prüft, bestätigt ihn oder lehnt ihn ab und kann nicht ändern, wohin, wann oder als was gesendet wird. Keine Bedingung der Regel darf den Fakt der Datei oder einen der drei prüfen, die zu ihm gehören ([Regelmodell](rules.md#trefferquoten-schwelle)).

Zum Fakt der Datei gehören zwei weitere desselben Namens: `<Fakt>_digest`, ihr SHA-256, und `<Fakt>_kind`; `<Fakt>_problem` kann sagen, warum die Datei nicht bekannt ist. Die Vorschau nennt das Ziel, die Datei, ihren SHA-256, die Quelle und den ersten Tag, nie den Empfänger. Vier Prüfungen sagen in jedem Modus, auch im Schatten, was das Senden verhindern würde:

| Prüfung | Scheitert, wenn |
|---|---|
| `delivery.mail_complete` | in der Regel oder den Fakten etwas fehlt oder die Datei von einer Art ist, die nie gesendet wird |
| `delivery.started` | der erste Tag noch nicht gekommen ist; der Fall wird an diesem Tag von selbst aufgenommen |
| `delivery.ready` | das Ziel, sein Konto oder sein Empfänger nicht verwendbar ist, das Konto weder SSL noch STARTTLS nutzt, die Site nicht sendet oder die Quelle schon an die Adresse gesendet wurde |
| `delivery.archived` | das Archiv der Regel es sagt ([Ein Archiv fragen](#ein-archiv-fragen)) |

**Welche Site sendet.** Eine Site sendet Dateien nur dann per Mail, wenn ihre Konfiguration sie selbst nennt: `bench --site <Site> set-config automatisierungsbote_mail_site <Site>`. Der Schlüssel liegt neben der Datenbank, sodass die Daten, in eine andere Site zurückgespielt, dort nicht senden. Eine vollständige Kopie einer Site unter demselben Namen samt Konfiguration wird nicht erkannt: Nehmen Sie den Schlüssel dort heraus. `mute_emails` wird ebenfalls beachtet.

**Die Verbindung.** Die Mail geht über SSL oder STARTTLS, und das Zertifikat des Servers wird gegen die Zertifizierungsstellen des Systems geprüft. Die Verbindung von Frappe prüft es nicht, deshalb öffnet das Paket eine eigene mit Server und Anmeldung des Kontos.

**Unmittelbar vor dem Senden** werden Dokument und Datei erneut gelesen ([Engine](engine.md#wenn-eine-aktion-nicht-beginnen-kann-oder-nicht-darf)). Eine stornierte Rechnung, eine fehlende Datei, eine andere Datei oder anderer Inhalt wird abgelehnt. Ein nicht erreichbarer Mailserver wird bis zu fünfmal erneut versucht, nur solange nichts übergeben wurde.

Gesendet wird nur ein PDF oder ein TIFF, beurteilt nach dem Inhalt und nicht nach dem Namen, und immer unverändert; jede andere Datei wird abgelehnt, und nichts wird umgewandelt. Für ein Bild kann stattdessen das PDF gesendet werden, das ein Archiv daraus gemacht hat ([Ein Archiv fragen](#ein-archiv-fragen)). Die Mail hat einen Empfänger und einen Anhang, dessen Name die Quelle trägt: den Namen des Dokuments oder die ersten 16 Stellen des SHA-256 der Datei.

**Eine Quelle erreicht eine Adresse einmal.** Der Schlüssel einer Lieferung ist der SHA-256 aus Adresse und Quelle. Er folgt weder den gesendeten Bytes, sodass eine neu gedruckte Rechnung dieselbe Lieferung ist, noch der Regel oder dem Lieferziel, sodass eine andere Regel oder ein neu angelegtes Ziel nicht ein zweites Mal sendet. Bevor die Mail übergeben wird, wird eine Markierung mit diesem Schlüssel über eine eigene Datenbankverbindung geschrieben und sofort festgeschrieben; ihr Name ist der Primärschlüssel ihrer Tabelle, sodass von zwei Workern nur einer sendet. Die Markierung ist ein Kommentar (Comment), der auf den DocType der Lieferziele verweist und Zustand, Ziel, Datei, Quelle und Regel enthält, aber keine Adresse. Wird die App entfernt, verschwinden die Markierungen.

- Der Server hat die Mail angenommen: Die Markierung sagt es, und die Entscheidung hält den Namen des Anhangs und die Message-ID fest.
- Der Server hat sie abgelehnt, nach dem Senden der Nachricht mit einem Code von 400 bis 599, oder es kam keine Verbindung zustande: Nichts ist hinausgegangen, keine Markierung bleibt, und sie kann später gesendet werden.
- Die Verbindung brach ab, nachdem die Mail übergeben war, die Antwort war weder ein Ja noch eine klare Ablehnung, oder der Worker starb: Sie kann angekommen sein. Die Markierung bleibt, und die Lieferung wird von da an mit dem Tag des Versuchs abgelehnt. Von selbst wird sie nie noch einmal gesendet.

**Eine Person klärt eine Mail, deren Ausgang nicht bekannt ist.** Eine Viertelstunde nachdem eine solche Mail übergeben wurde, sagt es das Formular ihrer Entscheidung einem Prüfer und bietet unter Mail zwei Schaltflächen an, jede mit einem Grund (`deliveries.py`):

- **Sie ist angekommen**: Die Markierung gilt von da an als gesendet, und die Lieferung wird als schon gesendet abgelehnt. Der Vorschlag selbst wird abgelehnt wie jeder andere.
- **Sie ist nicht angekommen**: Die Markierung wird freigegeben. Gesendet wird dadurch nichts; die nächste Bestätigung des Vorschlags sendet die Mail noch einmal, und von zwei Workern wieder nur einer. Das Formular sagt, dass der Empfänger den Beleg doppelt hat, falls sie doch angekommen ist.

Von zwei Prüfern, die dieselbe Mail gleichzeitig klären, tut es einer; dem anderen wird gesagt, dass sie geklärt ist.

Wer sie geklärt hat, wann und warum, bleibt in der Markierung erhalten, auch nachdem noch einmal gesendet wurde, und als Kommentar an der Entscheidung.

Die Mail geht direkt über die Verbindung des E-Mail-Kontos und nicht über die Warteschlange von Frappe, weil diese den Empfänger im Klartext speichert und eine Mail, die sie aus den Augen verloren hat, von selbst noch einmal sendet. Eine Meldung des Mailservers wird auf ihre Art und ihren Code gekürzt, weil ein Server die Adresse wiederholt, die er ablehnt.

## Ein Archiv fragen

Eine Datei kann lange nach ihrem Eingang auf die Site kommen, etwa wenn eine Site neu gefüllt wird; der Tag, an dem sie hier ankam, sagt deshalb nicht, ob sie noch zu senden ist. Eine Regel mit `delivery.send_mail` kann ein Archiv nennen, das nach dem Dokument mit dem SHA-256 der Datei gefragt wird und danach, wann es dieses aufgenommen hat (`archive.py`).

| Parameter | Typ | Bedeutung |
|---|---|---|
| `archive` | Verweis auf ein Lieferziel | das Archiv: ein Ziel mit dem Transport HTTP samt Header und Geheimnis; ohne eines wird nichts gefragt |
| `archive_path` | Text, eine Zeile | wo es sucht, unter seiner Basis-URL |
| `archive_field` | Text, eine Zeile | der Name, unter dem nach dem SHA-256 gefragt wird |
| `archive_file` | Text, eine Zeile | wo es sein PDF eines Bildes herausgibt, mit `{id}` für das Dokument; ohne ihn wird ein Bild abgelehnt |
| `archive_since` | Text, ein Zeitpunkt mit Zeitzone | was das Archiv ab dann aufgenommen hat, wird gesendet |
| `archive_left_out` | Zeilen | der SHA-256 jeder Datei, die nie gesendet wird |
| `archive_taken_in` | Zeilen | der SHA-256 jeder Datei, die gesendet wird, obwohl das Archiv sie vorher aufgenommen hat |

Die Antwort wird als JSON gelesen: `count` und in `results` ein Dokument mit `id` und `added`, das den SHA-256 in einem seiner Werte trägt. Ein Archiv, das das Feld der Suche nicht kennt, antwortet mit irgendeinem Dokument; dem wird nicht geglaubt. Die Prüfung `delivery.archived` fragt bei jeder Auswertung des Falls, liest nur, folgt keiner Weiterleitung und wartet höchstens 5 Sekunden auf die Verbindung und 20 auf die Antwort, die 8 MB groß sein darf. Ein Archiv, das zwei Fragen eines Jobs nicht beantwortet hat, wird in ihm nicht mehr gefragt. Ihre Gründe sind danach getrennt, was aus dem Fall wird:

| Grund | Was er bedeutet | Was geschieht |
|---|---|---|
| `archive_unreachable`, `archive_cut_short` | keine Antwort, oder 408, 425, 429 oder 5xx; oder ein PDF, das abbricht | vergeht von selbst: Der Fall bleibt ein offener Vorschlag, und der [Durchlauf](engine.md#der-durchlauf) fragt erneut |
| `archive_none`, `archive_several` | das Archiv hat kein Dokument zu der Datei oder mehr als eines | auch dann wird erneut gefragt, weil das Dokument noch kommen kann; nach 60 Tagen sieht eine Person nach |
| `archive_other` | das Dokument der Antwort trägt den SHA-256 nicht | eine Person berichtigt das Feld der Suche |
| `archive_no_pdf` | es gibt kein PDF eines Bildes heraus | eine Person sieht im Archiv nach |
| `archive_refused`, `archive_unreadable`, `archive_target_unusable` | es hat die Anfrage abgelehnt, seine Antwort lässt sich nicht lesen, oder das Ziel ist nicht verwendbar | eine Person berichtigt das Ziel oder die Regel |
| `archive_not_due`, `archive_left_out` | vor dem Zeitpunkt aufgenommen oder von der Regel ausgelassen | es wird nicht gesendet und nicht erneut angesehen; um es trotzdem zu senden, nennen Sie es in `archive_taken_in` einer neuen Version der Regel und drücken Erneut auswerten |

Ein Bild wird als das PDF gesendet, das das Archiv daraus gemacht hat, höchstens 25 MB groß; ob es eines gibt, zeigt schon die Prüfung. Geliefert wird weiterhin das Bild: Der Schlüssel und der Name des Anhangs folgen dem SHA-256 des Bildes, sodass ein PDF, das das Archiv mit anderen Bytes neu erzeugt, nicht ein zweites Mal gesendet wird.

## Ausgehende Belege

Die Engine trifft eine Entscheidung je Dokument, und zwei Regeln, die auf dasselbe Dokument passen, schlagen nur vor ([Ergebnisse](rules.md#ergebnisse)). Eine Regel, die eine Datei des Eingangs sendet, hielte deshalb die Regeln an, die sie buchen; darum nennt kein Fakt des Eingangs eine Datei (File), und eine solche Regel lässt sich nicht speichern. Ein Beleg, der gebucht und gesendet wird, liegt darum zweimal auf der Site: in `Home/Incoming Documents`, wo ihn die Regeln lesen, die buchen, und in `Home/Outgoing Documents`, wo es nur Regeln tun, die senden.

Der Auslöser `delivery.file_placed` (`outgoing.py`) ist das Einfügen einer Datei (File), die an keinem Datensatz hängt, in diesen Ordner oder darunter. Der Eingang nimmt eine solche Datei nie, und der Auslöser nimmt keine des Eingangs, also ist keine Datei ein Fall von beiden. Eine Kopie im einen Ordner ist keine Kopie einer Datei im anderen ([Welche Datei ein Fall ist](documents.md#welche-datei-ein-fall-ist)). Was eine Datei ist, bleibt, wie es die erste Entscheidung sagt, die die Fakten der Datei enthält; bis es eine gibt, sagt es ihr Ordner: Wer eine zu sendende Datei verschiebt, macht sie nicht zu einer zu buchenden und umgekehrt, und sie behält ihr Unternehmen.

Ein Unterordner mit dem Namen eines Unternehmens nennt das Unternehmen; für eine Datei im Ordner selbst ist es das Standardunternehmen der Person, die sie abgelegt hat. Eine Datei in einem Unterordner, der kein Unternehmen nennt, oder von einer Person ohne Standardunternehmen wandert nach `To Clarify` unter dem Ordner, mit einem Kommentar, der den Grund sagt, und wird nicht für ein anderes Unternehmen gesendet; auch eine Datei eines Unternehmens, das sie nicht auswertet, bekommt einen Kommentar. Die App legt die Ordner bei der Installation und mit einer Migration an und nimmt sie mit der App wieder weg, wenn sie leer sind.

| Fakt | Typ | Wert |
|---|---|---|
| `delivery_file` | Text, eine Datei (File) | die Datei |
| `delivery_file_name` | Text | ihr Dateiname |
| `delivery_company` | Text, ein Unternehmen | ihr Unternehmen |
| `delivery_date` | Datum | der Tag, an dem sie abgelegt wurde |
| `delivery_file_kind` | Code | `pdf`, `tiff`, `image` oder `other`, nach ihrem Inhalt |
| `delivery_file_digest` | Code | der SHA-256 ihres Inhalts |

Frappe speichert gleichen Inhalt für alle seine Datei-Datensätze einmal. Wird der eine gelöscht oder verschoben, behält der andere seinen Inhalt.
