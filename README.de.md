<!-- translated from README.md sha256 e688a357de1909418c54d083fc1bdbc416b5c2f3e8a79a4cd6381d1b5ccbde3f -->
<div align="center">

<img src="docs/bilder/automatisierungsbote-bote.svg" alt="Der Automatisierungsbote: eine Botenfigur in Grün mit Helm, Maske und Umhang, dem Zeichen von Automatisierungsbote auf der Brust und einer Karte mit einer sich verzweigenden Regel in der Hand" width="200">

# Automatisierungsbote

**Automatisiert Geschäftsvorfälle in ERPNext 16 mit Regeln und KI-Schritten (LLM), mit festen Prüfungen, Prüfliste und Entscheidungsprotokoll.**

Bestandteil von [ERP-Germany](https://github.com/encircle360-oss/erp-germany), dem freien ERP für deutsche Unternehmen auf Basis von ERPNext.

[![App](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/app.yml/badge.svg)](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/app.yml)
[![Linter](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/linters.yml/badge.svg)](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/linters.yml)
[![Sicherheit](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/security.yml/badge.svg)](https://github.com/encircle360-oss/automatisierungsbote/actions/workflows/security.yml)
[![Release](https://img.shields.io/github/v/release/encircle360-oss/automatisierungsbote?label=Release&color=blue)](https://github.com/encircle360-oss/automatisierungsbote/releases/latest)
[![Letzter Commit](https://img.shields.io/github/last-commit/encircle360-oss/automatisierungsbote?label=Letzter%20Commit)](https://github.com/encircle360-oss/automatisierungsbote/commits/main)
[![Lizenz](https://img.shields.io/github/license/encircle360-oss/automatisierungsbote?label=Lizenz)](LICENSE)
[![ERPNext 16](https://img.shields.io/badge/ERPNext-16-0089FF)](https://github.com/frappe/erpnext)
[![Matrix](https://img.shields.io/badge/Matrix-Chat%20beitreten-0dbd8b?logo=matrix&logoColor=white)](https://matrix.to/#/#oss:encircle360.com)

[Einblick](#einblick) · [Installation](#installation) · [Dokumentation](#dokumentation) · [Mitwirken](#mitwirken) · [English](README.md)

</div>

<p align="center">
  <a href="docs/bilder/entscheidung-zahlungseingang.png"><img src="docs/bilder/entscheidung-zahlungseingang.png" width="820" alt="Ein offener Vorschlag für einen Zahlungseingang über 1.428,00 EUR von einem Kunden: die Bankzeile, die vorgeschlagene Zahlung auf die offene Ausgangsrechnung, warum (die IBAN gehört dem Kunden, der Text nennt die Rechnung), 16 bestandene Prüfungen und die Schaltflächen Bestätigen, Ändern und Ablehnen"></a>
</p>

<div align="center">

<table width="820">
  <tr>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/entscheidungen.png"><img src="docs/bilder/entscheidungen.png" width="195" alt="Liste der Entscheidungen: jede Bankzeile und jeder Beleg mit Datum, Betrag und Gegenseite, dem Status (offener Vorschlag, ausgeführt, abgelehnt, rückgängig gemacht, keine Regel greift, Schatten noch nicht verglichen, Schatten stimmt überein oder weicht ab) und dem Modus und der Regel, in denen entschieden wurde"></a><br><sub>Die Entscheidungen</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/entscheidung-eingangsrechnung.png"><img src="docs/bilder/entscheidung-eingangsrechnung.png" width="195" alt="Ein offener Vorschlag zu einer eingegangenen PDF-Rechnung eines Bürobedarfslieferanten: der gelesene Beleg, der Entwurf der Eingangsrechnung mit Lieferant, Daten, Steuerfall, Steuervorlage, Summen und einem Konto je Position, die Steuer gegen die Rechnung von ERPNext geprüft und der schon angelegte Entwurf zum Einreichen durch eine Person"></a><br><sub>Ein eingegangener Beleg</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/regel.png"><img src="docs/bilder/regel.png" width="195" alt="Eine freigegebene Regel im Modus Vorschlag: Schlüssel, Titel, Unternehmen, Version, Zustand, Modus und Inhalts-Hash, der Auslöser, die vier Bedingungen (Zahlungseingang, die Gegenseite ist ein Kunde, die Partei ist bekannt, das Konto ist kein eigenes) und die Aktion, die die Zahlung anlegt"></a><br><sub>Eine Regel</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/bilder/schattenvergleich.png"><img src="docs/bilder/schattenvergleich.png" width="195" alt="Bericht Schattenvergleich von September bis November 2026: je Regel im Schatten die Schattenentscheidungen, wie viele mit der Buchung einer Person übereinstimmen, wie viele abweichen mit der Grundlage des Vergleichs, wie viele ausstehen, und der Stand der Trefferquoten-Schwelle"></a><br><sub>Der Schattenvergleich</sub>
    </td>
  </tr>
</table>

</div>

<p align="center"><sub>Alle gezeigten Daten sind erfundene Beispieldaten.</sub></p>

> **Stand: vor 1.0, der erste produktive Einsatz steht noch bevor.** Probieren Sie die App zuerst auf einer Kopie Ihrer Site aus und lassen Sie ihre Regeln sich im Schattenbetrieb und als Vorschlag bewähren, bevor Sie sich auf sie verlassen. [Mehr zum Stand](#stand)

Automatisierungsbote automatisiert Geschäftsvorfälle in ERPNext nach Regeln. Jede Entscheidung durchläuft feste Prüfungen, landet in einer Prüfliste, wenn sie nicht sicher ist, und wird in einem Entscheidungsprotokoll festgehalten. Was die Daten sicher machen, entscheiden die Regeln. Wo eine Regel einen Beleg lesen oder unter Kandidaten wählen muss, stellt sie einem großen Sprachmodell (LLM), also KI, eine begrenzte Frage: Heute liest ein LLM eine eingegangene Rechnung aus ihrem Text und ihren Seitenbildern zu einem Datensatz und schlägt das Konto jeder Position vor. Jede Antwort wird streng gelesen und durchläuft die festen Prüfungen, was ein LLM aus einem Beleg liest, liest es zweimal, und die Lesungen müssen übereinstimmen (mit einem zweiten Modell alle Antworten beider), eine Regel mit LLM-Schritt läuft ohne eine Person erst nach ihrer Trefferquoten-Schwelle, und jede Frage und Antwort wird mit der Entscheidung festgehalten. Das erste Paket bucht aus Bank- und PayPal-Daten: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren sowie Zahlungen an Behörden und Löhne gegen gebuchte Verbindlichkeiten. Das zweite Paket macht aus eingehenden Belegen Entwürfe von Eingangsrechnungen.

## Was es heute gibt

- Eine Frappe-App für Frappe 16 und ERPNext 16 mit ihrem Modul, einem Arbeitsbereich, einem Eintrag in der Seitenleiste und in der Leiste des Desks und dem Kasten „Über Automatisierungsbote“ mit der installierten Version.
- Das Register des Kerns, in das Pakete Auslöser, Faktenquellen mit typisierten Fakten, Aktionen, Prüfungen und Prompt-Vorlagen erklären.
- Das Regelmodell des Kerns als reines Python: Bedingungen mit drei Werten, Regelversionen mit Hash, Zustände und Modi, Ergebnisklassen, der Entscheidungsdatensatz und die Trefferquoten-Schwelle vom Schatten- in den automatischen Modus.
- Die DocTypes des Kerns: Regelversionen, die ein Manager schreibt, freigibt, aussetzt, außer Kraft setzt und fortschreibt und die ihren Inhalt nach der Freigabe behalten; das Entscheidungsprotokoll, das nur die App schreibt und niemand ändern kann, mit Bestätigen, Ändern, Ablehnen und Rückgängigmachen einer Entscheidung; und die Einstellungen jedes Unternehmens mit seinem handelnden Benutzer, die ihn ablehnen, wenn er die Konten seines Unternehmens nicht lesen kann. Die Engine wertet gebuchte Dokumente im Hintergrund aus, hält je Auswertung eine Entscheidung fest und führt nur aus, was sicher und automatisch ist.
- Das Paket Buchhaltung: seine Entscheidungen über Bankdaten als reine Funktionen, seine Einstellungen je Unternehmen und die Aktionen, die einen Teil einer Umbuchung, eine Rechnungszahlung, eine Gebühr, Zinsen oder eine Zahlung auf Verbindlichkeiten in ERPNext buchen, mit ihrer Banktransaktion abgleichen und rückgängig machen; ein Beleg, den es bucht, verweist auf die Entscheidung, für die er gebucht wurde. Die Engine ruft sie auf, wenn eine Person einen Vorschlag bestätigt, und im Modus Automatisch für einen Fall, der sicher ist ([Paket Buchhaltung](docs/de/accounting.md)).
- Das Paket Belege: Dateien, die im Eingangsordner ankommen oder aus der Liste der Eingangsrechnungen hochgeladen werden, werden Fälle ihres Unternehmens. Jeder Beleg wird von einem Sprachmodell (LLM) aus seinem Text und aus seinen Seitenbildern gelesen, ein Beleg ohne Textebene zweimal aus seinen Seitenbildern, und die Lesungen werden zu einem Datensatz gesichert. Für jede Zeile wird ein Konto vorgeschlagen; mit einem zweiten Modell einigen sich die beiden Antworten an dem, was gebucht wird. Das Paket entwirft eine Eingangsrechnung mit angehängtem Original, hängt den Beleg an eine bestehende Rechnung oder legt ihn ab. Bei einer Kleinbetragsrechnung wird die Steuer aus dem Bruttobetrag errechnet, und ein Beleg, der keine Umsatzsteuer ausweist, wird ein Vorschlag, wenn weder der Beleg noch die früheren Rechnungen des Lieferanten erklären, warum. Ein Beleg, der wegen seiner Lesungen angehalten wird, zeigt den Grund in Worten, mit dem Feld oder der Prüfung, um die es geht ([Paket Belege](docs/de/documents.md)).
- Das Paket Forderungen: entscheidet, welche Mahnstufen überfälliger Ausgangsrechnungen erstellt und verschickt werden, sobald ein Unternehmen es einschaltet. Forderungsbote findet die fälligen Fälle und erstellt die Mahnung mit den Kosten ihrer Stufe, Versandbote verschickt sie nach einer Versandregel; die Regeln sagen, in welchem Modus jede Stufe läuft, eine Stufe mit „Nach Bestätigung“ wird immer vorgeschlagen, und Prüfungen halten eine Mahnung davon ab, von selbst hinauszugehen, wenn die Bankdaten veraltet sind, ein nicht zugeordneter Zahlungseingang zur Rechnung gehören könnte, eine Zeile per Lastschrift eingezogen wird oder der Kunde nie automatisch gemahnt wird ([Paket Forderungen](docs/de/receivables.md)).
- KI-Schritte (Modellschritte): Eine Regel kann einem Sprachmodell (LLM) über ein Flow Model des Flow-Moduls von Frappe eine begrenzte Frage stellen, auf Wunsch mit einem zweiten Modell, dessen Antwort übereinstimmen muss; die Antwort wird streng gelesen und mit der Entscheidung festgehalten. Der Betreiber wählt das Modell und damit seinen Anbieter; ein lokales Modell kann verwendet werden, sodass die Daten auf der eigenen Infrastruktur des Betreibers bleiben. Ohne das Flow-Modul von Frappe arbeitet die App allein mit Regeln: Modellschritte lassen sich nicht erlauben, und eine Regel mit einem Modellschritt lässt sich nicht freigeben ([Modellschritte](docs/de/model-steps.md)).
- Der Anbieter von Regelvorschlägen für das Abgleichwerkzeug von Bankbote ([Schnittstelle](docs/de/bankbote-interface.md)).
- Vier Auswertungen und ein Druckformat für die Prüfung und die Dokumentation des Verfahrens: die automatischen Buchungen je Monat mit ihrer Monatsliste, das offene Geld im Transit, der Schattenvergleich, das Regelverzeichnis und das Regelblatt einer Regelversion ([Auswertungen](docs/de/reports.md)).

Was die App werden soll, beschreibt [Architektur](docs/de/architecture.md) in allgemeinen Worten.

## Einblick

Die Bilder zeigen Automatisierungsbote mit ERPNext 16 auf Deutsch, mit den erfundenen Daten des [Seeds der Bilder](docs/de/development.md#bilder-des-readme): Unternehmen, Banken, IBANs, Kunden, Lieferanten, Belegnummern und Beträge sind ausgedacht, und kein Sprachmodell (LLM) wurde gefragt. Ein Klick auf ein Bild öffnet es in voller Größe.

<table>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidungen.png"><img src="docs/bilder/entscheidungen.png" width="280" alt="Liste der Entscheidungen: jede Bankzeile und jeder Beleg mit Datum, Betrag und Gegenseite, dem Status (offener Vorschlag, ausgeführt, abgelehnt, rückgängig gemacht, keine Regel greift, Schatten noch nicht verglichen, Schatten stimmt überein oder weicht ab) und dem Modus und der Regel, in denen entschieden wurde"></a><br>
      Die Entscheidungen: jede Bankzeile und jeder Beleg, den die Regeln angesehen haben, mit seinem Status und dem Modus seiner Regel.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-zahlungseingang.png"><img src="docs/bilder/entscheidung-zahlungseingang.png" width="280" alt="Ein offener Vorschlag für einen Zahlungseingang über 1.428,00 EUR von einem Kunden: die Bankzeile, die vorgeschlagene Zahlung auf die offene Ausgangsrechnung, warum (die IBAN gehört dem Kunden, der Text nennt die Rechnung), 16 bestandene Prüfungen und die Schaltflächen Bestätigen, Ändern und Ablehnen"></a><br>
      Ein offener Vorschlag zu einer Bankzeile: die Zeile, die Zahlung, die die Regel vorschlägt, warum, und die Prüfungen; eine Person bestätigt, ändert oder lehnt ab.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-eingangsrechnung.png"><img src="docs/bilder/entscheidung-eingangsrechnung.png" width="280" alt="Ein offener Vorschlag zu einer eingegangenen PDF-Rechnung eines Bürobedarfslieferanten: der gelesene Beleg, der Entwurf der Eingangsrechnung mit Lieferant, Daten, Steuerfall, Steuervorlage, Summen und einem Konto je Position, die Steuer gegen die Rechnung von ERPNext geprüft und der schon angelegte Entwurf zum Einreichen durch eine Person"></a><br>
      Ein eingegangener Beleg: was aus ihm gelesen wurde und der Entwurf der Eingangsrechnung, den eine Regel daraus gemacht hat, mit einem Konto je Position, zum Prüfen und Einreichen durch eine Person.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/regel.png"><img src="docs/bilder/regel.png" width="280" alt="Eine freigegebene Regel im Modus Vorschlag: Schlüssel, Titel, Unternehmen, Version, Zustand, Modus und Inhalts-Hash, der Auslöser, die vier Bedingungen (Zahlungseingang, die Gegenseite ist ein Kunde, die Partei ist bekannt, das Konto ist kein eigenes) und die Aktion, die die Zahlung anlegt"></a><br>
      Eine Regel: wann sie greift, was sie tut und in welchem Modus sie läuft, Schatten, Vorschlag oder Automatisch; eine freigegebene Regel behält ihren Inhalt.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/einstellungen.png"><img src="docs/bilder/einstellungen.png" width="280" alt="Automatisierungs-Einstellungen eines Unternehmens: Auswertung an, der Tag, ab dem ausgewertet wird, der Hauptschalter für die automatische Ausführung, der handelnde Benutzer, Modellschritte erlaubt mit einem erfundenen Modell namens Model A, ein optionales zweites Modell und die Modell-Einrichtung"></a><br>
      Die Einstellungen eines Unternehmens: ab wann ausgewertet wird, der Hauptschalter für die automatische Ausführung, der handelnde Benutzer und das Modell der Modellschritte.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/schattenvergleich.png"><img src="docs/bilder/schattenvergleich.png" width="280" alt="Bericht Schattenvergleich von September bis November 2026: je Regel im Schatten die Schattenentscheidungen, wie viele mit der Buchung einer Person übereinstimmen, wie viele abweichen mit der Grundlage des Vergleichs, wie viele ausstehen, und der Stand der Trefferquoten-Schwelle"></a><br>
      Der Schattenvergleich: wie die Entscheidungen jeder Regel im Schatten zu dem stehen, was eine Person gebucht hat, das Maß der Trefferquoten-Schwelle.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/belege-hochladen.png"><img src="docs/bilder/belege-hochladen.png" width="280" alt="Die Liste der Eingangsrechnungen mit geöffnetem Dialog Belege hochladen: das Unternehmen und ein Feld, um die Dateien eingegangener Belege abzulegen oder zu wählen"></a><br>
      Belege hochladen in der Liste der Eingangsrechnungen bringt die Dateien eingegangener Belege in den Belegeingang eines Unternehmens.
    </td>
  </tr>
</table>

## Stand

Die App entscheidet gebuchte Banktransaktionen und eingehende Belege nach Regeln, hält jede Entscheidung fest und führt nur aus, was ihre Prüfungen und der Modus ihrer Regel erlauben. Die Module ohne Frappe sind durch Unit-Tests mit 100 % Zeilen- und Zweigabdeckung abgedeckt. In der CI wird die App auf einer frischen Frappe-Site mit ERPNext 16 installiert, zweimal migriert, dort getestet und wieder entfernt; die Site-Tests führen die Engine durchgehend aus, darunter eine Reihe erfundener Bankzeilen von der gebuchten Zeile über die Entscheidung bis zum gebuchten und abgeglichenen Beleg und seiner Rücknahme, das Paket Belege von der Datei bis zum Entwurf einer Eingangsrechnung und die Schnittstelle für das Abgleichwerkzeug von Bankbote. Regeln, Datensätze und Schnittstellen können sich vor 1.0 noch ändern.

Eine neue Regel beginnt im Modus Schatten, in dem sie nichts bucht und ihre Entscheidungen mit dem verglichen werden, was eine Person bucht. Auf Automatisch lässt sie sich nur aus dem Schattenbetrieb setzen und erst, wenn ihre Trefferquoten-Schwelle erreicht ist: mindestens 15 verglichene Schattenentscheidungen über mindestens einen Kalendermonat, alle übereinstimmend, und für eine Regel mit Modellschritt mindestens 50 mit mindestens 98 % Übereinstimmung und keiner Abweichung unter den letzten 50. Auch dann wird ohne eine Person nichts ausgeführt, bis in den Einstellungen des Unternehmens Automatische Ausführung erlauben eingeschaltet ist, das ab Werk aus ist; solange es aus ist, geht jede Regel höchstens bis zum Vorschlag. Probieren Sie die App zuerst auf einer Kopie Ihrer Site aus und lassen Sie ihre Regeln sich im Schattenbetrieb und als Vorschlag bewähren, bevor Sie sich auf sie verlassen ([Regelmodell](docs/de/rules.md#trefferquoten-schwelle), [Erste Schritte](docs/de/first-steps.md)).

## Voraussetzungen

- Frappe 16 und ERPNext 16
- Python 3.14
- Für das Paket Buchhaltung: Bankbote ab 0.18.0 auf derselben Site (die erste Version mit `bankbote.interface` 1); der Kern und die anderen Pakete arbeiten ohne Bankbote
- Für das Paket Forderungen: Forderungsbote und Versandbote auf derselben Site; der Kern und die anderen Pakete arbeiten ohne sie

## Installation

Zum Ausprobieren, zuerst auf einer Kopie einer Site:

```sh
bench get-app https://github.com/encircle360-oss/automatisierungsbote
bench --site <site> install-app automatisierungsbote
```

## Dokumentation

- [Dokumentation](docs/de/index.md)
- [Entwicklung](docs/de/development.md)
- [Schnittstelle für das Abgleichwerkzeug von Bankbote](docs/de/bankbote-interface.md)
- [Änderungen](CHANGELOG.de.md)

## Mitwirken

Issues und Pull Requests sind willkommen, siehe [CONTRIBUTING.md](CONTRIBUTING.md). Sicherheitslücken bitte nicht als öffentliches Issue melden, sondern wie in [SECURITY.md](SECURITY.md) beschrieben.

Für Fragen und den Austausch mit Maintainern und Nutzern gibt es den Matrix-Raum [#oss:encircle360.com](https://matrix.to/#/#oss:encircle360.com).

Wer die Projekte einsetzt, steht bei ERP-Germany unter [Im Einsatz bei](https://github.com/encircle360-oss/erp-germany/blob/main/ADOPTERS.md).

## Lizenz

Automatisierungsbote ist freie Software unter der [GNU Affero General Public License v3.0 oder später](LICENSE), von der encircle360 GmbH und allen Mitwirkenden.

Einführung, Betrieb und Unterstützung: [encircle360.com](https://encircle360.com/?ref=automatisierungsbote)

## Haftungsausschluss

Automatisierungsbote kommt ohne jede Gewähr, wie die Lizenz sagt. Sie steht vor 1.0, und ihr erster produktiver Einsatz steht noch bevor. Wer sie betreibt, bleibt für jede Buchung in seinem ERPNext verantwortlich, auch für die, die die App vorschlägt oder vornimmt.
