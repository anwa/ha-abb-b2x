# ABB B21, B23 und B24 für Home Assistant

[English](https://github.com/anwa/ha-abb-b2x/blob/main/README.md) | **Deutsch**

Liest ABB-Stromzähler der B-Reihe (B21, B23 und B24) über einen
Modbus-TCP-Wandler aus. Eingerichtet wird alles in der Oberfläche, YAML ist
nicht nötig. Die Integration nutzt die gemeinsamen Modbus-Verbindungen von Home
Assistant: Alle Geräte an einem Wandler teilen sich eine Verbindung, auch die
anderer Integrationen, die sie nutzen.

Dies ist ein inoffizielles Projekt ohne Verbindung zu ABB.

> **Stand:** Version 0.1.0 läuft mit acht echten Zählern der Typen B23 112-100
> und B23 212-100 (Firmware B1.23.0 bis B1.30.0). B21 und B24 sind nur an einem
> nachgebildeten Zähler getestet.

## Voraussetzungen

- Home Assistant 2026.12 oder neuer
- Zähler mit RS485, eingestellt auf das Modbus-Protokoll (nicht EQ-Bus),
  jeder mit eigener Modbus-Adresse
- Ein Wandler von RS485 auf Modbus TCP (z. B. von Waveshare). Baudrate und
  Parität werden am Wandler eingestellt und müssen zum Zähler passen. Direkt
  angeschlossene serielle Adapter und „RTU over TCP“ werden nicht unterstützt.

## Installation

**Marketplace:** *Einstellungen → Marketplace* öffnen, oben rechts das
Hinzufügen per Link wählen (englisch *Add from link*) und
`https://github.com/anwa/ha-abb-b2x` eintragen. Danach das Projekt in der
Liste öffnen und installieren.

**Von Hand:** Den Ordner `custom_components/abb_b2x` nach
`<config>/custom_components/` kopieren und Home Assistant neu starten.

## Einrichtung

*Einstellungen → Geräte & Dienste → Integration hinzufügen → ABB B21/B23/B24*

Je Zähler wird ein Eintrag angelegt: ein Name, Host und Port des Wandlers und
die Modbus-Adresse. Ab dem zweiten Zähler sind der Wandler und die nächste
Adresse schon ausgefüllt. Erkannt wird ein Zähler an seiner Seriennummer.

- **Neu konfigurieren** ändert Host, Port oder Modbus-Adresse.
- **Konfigurieren** ändert das Abfrageintervall (5 s, möglich sind 2 bis
  300 s).

**Umstieg von YAML:** Ein Modbus-Hub in der YAML-Konfiguration hält eine
eigene Verbindung und teilt sie nicht. Am besten alle Geräte an einem Wandler
auf einmal umstellen und danach den Hub aus der YAML-Datei entfernen.

## Sensoren

| Sensor | Ab Werk eingeschaltet | Abfrage |
|---|---|---|
| Spannung und Strom je Phase | ja | bei jeder Abfrage |
| Leistung, gesamt und je Phase | ja | bei jeder Abfrage |
| Frequenz, Leistungsfaktor | ja | bei jeder Abfrage |
| Spannung zwischen den Phasen, Strom Neutralleiter | nein | bei jeder Abfrage |
| Blind- und Scheinleistung, gesamt und je Phase | nein | bei jeder Abfrage |
| Leistungsfaktor je Phase, Phasenwinkel, Quadrant | nein | bei jeder Abfrage |
| Energie Bezug, Energie Einspeisung | ja | alle 60 s |
| Energie Saldo (Bezug minus Einspeisung) | nein | alle 60 s |
| Blind- und Scheinenergie: Bezug, Einspeisung, Saldo | nein | alle 60 s |
| Energie Bezug je Phase | nein | alle 60 s |

Was ein Zähler misst, hängt von seiner Ausführung ab. Werte, die er beim
Einrichten als „nicht vorhanden“ meldet, werden nicht als Sensor angelegt. Für
das Energie-Dashboard „Energie Bezug“ und „Energie Einspeisung“ verwenden.
Tarifzähler, rücksetzbare Zähler sowie Ein- und Ausgänge werden nicht gelesen.

## Verhalten bei Störungen

- Eine verlorene Antwort wird sofort noch einmal angefragt.
- Schlagen Abfragen fehl, bleiben die letzten Werte bis zu zwei Abfragen lang
  stehen. Ab der dritten sind die Sensoren nicht verfügbar.
- Antwortet an der Adresse ein Zähler mit anderer Seriennummer, startet der
  Eintrag nicht. So vermischen sich nach einem Zählertausch die Verläufe
  zweier Zähler nicht.
- Geht beim Start eines Eintrags eine Antwort verloren, versucht Home Assistant
  es erneut. So fehlen keine Sensoren.
- Die Integration liest nur. Sie schreibt nie auf den Zähler.

## Entwicklung

Die Register stammen aus Kapitel 9 der [Anleitung zu B23 und B24](https://library.e.abb.com/public/6d7783fdb45ace75c1257c3f00474022/B23_B24_User_Manual.pdf.pdf)
(englisch).
Die Tests starten einen echten Home-Assistant-Kern mit einem nachgebildeten
Modbus-Wandler und brauchen Python 3.14:

```
pip install -r requirements-test.txt
pytest
```

## Lizenz

[MIT](https://github.com/anwa/ha-abb-b2x/blob/main/LICENSE)
