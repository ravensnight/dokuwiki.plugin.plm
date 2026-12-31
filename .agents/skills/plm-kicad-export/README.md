# plm-kicad-export — KiCad-Schaltplan → PLM-Export

**Step 1** des zwei-Schritte-PLM-PCB-Workflows. Exportiert ein oder mehrere
KiCad-Schaltpläne (`*.kicad_sch`) in ein einziges Export-Artefakt
`<stem>-export.json` mit der kompletten BOM plus den Datasheet-/Image-
Referenzen pro Zeile.

> Vollständige Doku, alle Regeln und die Feld-Mappings:
> [`SKILL.md`](./SKILL.md). Dieses README ist die kurze, nutzerorientierte
> Übersicht.

## Was es tut

- Liest die Symboldaten aus `*.kicad_sch` und aggregiert sie zu BOM-Zeilen
  (Gruppierung nach MPN/Hersteller, Mengen aus den References).
- Holt **best-effort** Datasheets/Bilder von Mouser, Farnell, Reichelt und
  Völkner (geteilte, nach MPN benannte Dateien im selben Verzeichnis).
- Stellt **RoHS/REACH-Compliance-Ergebnisse** pro Zeile zusammen (aus
  Provider-Feldern + Datasheet-PDF per `pdftotext`) — `conform` wird später
  beim Import automatisch übernommen, alles andere landet in der
  Review-Liste `compliance_notes`.
- Sammelt **Supplier-Links** pro Zeile (`links`-Objekt):
  `{provider: {url, spn}}` für jeden Provider, der Daten geliefert hat
  (Mouser: Produktseiten-URL + Mouser-Teilenummer; Farnell: ohne URL,
  SPN = SKU; Reichelt/Völkner: Such-URL). Der Import legt daraus
  `plm_supplier_part`-Zeilen an.
- Schreibt alles **flach** unter `<plm-plugin>/build/plm-kicad-export/` —
  benannt nach dem Quelldiagramm, damit mehrere Schaltpläne eines Projekts
  sich nie überschreiben. Das KiCad-Projekt-Verzeichnis bleibt unangetastet.

`<stem>` = Dateiname ohne `.kicad_sch` (bei mehreren Eingaben in einem Lauf:
der Projektordner-Name).

## Voraussetzungen

- Python 3 (nur Standardbibliothek, keine Pakete).
- `pdftotext` (Poppler, Paket `poppler-utils`) für die RoHS/REACH-
  Klassifizierung der Datasheets — optional, ohne ihn wird nur der
  Datasheet-Fallback übersprungen (Hinweis statt Fehler).
- Die **plm-CLI** (`tools/plm-cli` im selben Repo) für die zwei
  Read-only-Checks in `init` (Login-Check + Kategorie-Liste) — der Export
  selbst läuft offline, ohne CLI nur mit Warnung.
- Einmaliges Setup (erstellt die globale Config + das Auth-File und prüft
  den Login über die plm-CLI):

  ```sh
  python3 plm_kicad_export.py init
  ```

  Die Config liegt danach unter `<plm-plugin>/build/plm-config.json`
  (geteilt von allen Projekten). Optional gibt es eine Projekt-Config
  `<plm-plugin>/build/<projekt>/kicad-config.json` für abweichende Feld-Mappings.

## Aufruf

```sh
# einmaliges Setup (Wizard)
python3 plm_kicad_export.py init

# BOM exportieren (Assets werden geholt)
python3 plm_kicad_export.py export my_sch.kicad_sch

# mehrere Diagramme in einem Lauf, ohne Asset-Fetch
python3 plm_kicad_export.py export a.kicad_sch b.kicad_sch --no-fetch
```

Wichtige Parameter von `export`:

| Parameter | Bedeutung |
|---|---|
| `files` | ein oder mehrere `*.kicad_sch` |
| `--project` | Projektordner (Default: nach oben suchen) |
| `--no-fetch` | Provider-Fetcher überspringen (keine Datasheets/Bilder, keine Compliance-Ergebnisse) |
| `--config` | Pfad-Override für die globale Config |
| `--kicad-config` | Override der optionalen Projekt-Config |

Vollständige Hilfe: `python3 plm_kicad_export.py export --help` (bzw.
`init --help`).

## Input / Output

- **Input:** `*.kicad_sch` (+ optional die Projekt-Konfiguration).
- **Output:** `<stem>-export.json` (komplette BOM-Zeilen im kanonischen
  PLM-Format, inkl. `compliance`- und `links`-Objekt pro Zeile und top-level
  `compliance_notes`) + die geteilten Asset-Dateien, beides unter
  `<plm-plugin>/build/plm-kicad-export/`.
- **Exit-Codes:** `0` ok · `1` Inhalt-/Zeilen-Fehler · `2` Umgebungsfehler
  (Config/Auth/Erreichbarkeit).

## Wichtige Regeln (Kurzfassung)

- **Nur `*.kicad_sch`** als Input — keine CSV, keine Board-Datei.
- **Nie Daten erfinden:** Fehlt ein Feld (MPN, Hersteller, Kategorie) auf dem
  Symbol, bleibt es leer.
- **Provider-Fehler sind nur Warnungen** — die Zeile wird trotzdem
  exportiert, das Asset bleibt `null`.
- **Nur `conform` wird automatisch übernommen** (und nur, wenn im PLM noch
  `unknown` steht); `non_conform`/`mention` sind reine Review-Notizen.
- **DNP-Parts werden nie exportiert** (harte Regel, kein Opt-in).
- **Power-Symbole** (`#PWR…`) werden ausgeschlossen.

## Nächster Schritt

Das Artefakt `<stem>-export.json` ist der direkte Input für **Step 2**,
den Skill [`plm-parts-import`](../plm-parts-import/README.md).
