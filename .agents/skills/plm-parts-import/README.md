# plm-parts-import — PLM-BOM → PLM (nur per plm-CLI)

**Step 2** des zwei-Schritte-PLM-PCB-Workflows. Importiert eine PLM-BOM
(entweder das `<stem>-export.json`-Artefakt aus Step 1 `plm-kicad-export`,
oder eine fremde BOM-CSV mit Spalten-Mapping) **ausschließlich über die
plm-CLI** (`tools/plm-cli` im selben Repo, als Subprocess aufgerufen) ins
PLM: MPN-first-Existenzcheck, generierte IPNs, Hersteller-
Firma + MPN-Link, Datasheet als Dokument, Image als Revision-Logo — und bei
Export-Artefakten die RoHS/REACH-Feststellungen als `auto_conform`-Status
auf der neuen Revision (nie über einen manuellen Status drüber) sowie
best-effort die Supplier-Produktseiten-Links (eine Zeile pro lieferndem
Provider, an die MPN-Zeile gehängt).

> Vollständige Doku, alle Regeln und die Feld-Details:
> [`SKILL.md`](./SKILL.md). Dieses README ist die kurze, nutzerorientierte
> Übersicht.

## Was es tut

- Prüft jede Zeile **MPN-first** (IPN/Description nur als Fallback) gegen das
  live PLM und teilt in **create / skip / DNP / error** auf.
- Erstellt fehlende Parts (+ Auto-Revision), die Hersteller-Firma, den MPN-
  Link; lädt das Datasheet als Dokument (Kategorie „Datasheet") und das Image
  als Revision-Logo.
- **RoHS/REACH (nur Export-Artefakte):** Ein expliziter `conform`-Signal in
  der Export-Zeile wird beim `apply` als `auto_conform` + Kommentar auf der
  neuen Auto-Revision gesetzt — nur solange der gespeicherte Status noch
  `unknown` ist (manueller Status wird nie überschrieben); `non_conform`/
  `mention` erscheinen nur als Review-Hinweise im Plan.
- **Supplier-Links (nur Export-Artefakte mit `links`):** Pro lieferndem
  Provider (Mouser, Farnell, Reichelt, Völkner) wird beim `apply` eine
  Supplier-Zeile mit SPN + Produktseiten-URL an die MPN-Zeile gehängt
  (Supplier-Firmen werden bei Bedarf als Typ `SUP` angelegt, z. B.
  „Mouser", „Farnell"). Farnell hat keine ableitbare Produktseiten-URL
  → URL bleibt leer und ist später per UI nachpflegbar. Best-effort:
  Konflikte/Errors werden pro Link geloggt und brechen den Import **nie**
  ab; Re-Applies konvergieren (Dedupe).
- Verlinkt optional **jede non-DNP-Zeile als BOM-Kind** einer Parent-
  Revision (`plan --parent-revision <rev>`): Menge + Designators = die
  KiCad-References.
- Alle Artefakte sind **pro Source** benannt (`<stem>-…`); mit `--source`
  wird die Quelle gewählt, wenn mehrere Exports im Build-Verzeichnis liegen.

## Voraussetzungen

- Python 3 (nur Standardbibliothek).
- Die **plm-CLI** (`tools/plm-cli` im selben Repo — der Skill hat kein
  eigenes REST-Plumbing mehr; Aufruf als Subprocess, Passwort über das
  `PLM_CLI_PASSWORD`-Env; Override per Config-Key `plm_cli`).
- Globale Config `<plm-plugin>/build/plm-config.json` (wird vom
  [`plm-kicad-export`](../plm-kicad-export/README.md) `init`-Wizard angelegt:
  `wiki_url`, `auth_file`, `default_category`, …) + lesbares Auth-File
  (zwei Zeilen: User / Passwort, chmod 600).

## Workflow (immer so)

```sh
# 1. Vorschlag bauen — schreibt NICHTS ins PLM
python3 plm_parts_import.py plan --source <stem> [--parent-revision <rev>]

# 2. Vorschlag zeigen, Zeilen ggfs. im Plan-JSON anpassen

# 3. Vorab-Check (nur GETs, keine Schreibungen; exit 1 bei would-fail-Zeilen)
python3 plm_parts_import.py apply --source <stem> --dry-run

# 4. erst nach Akzept ausführen
python3 plm_parts_import.py apply --source <stem>
```

Wichtige Parameter:

| Subkommando | Parameter | Bedeutung |
|---|---|---|
| `plan` / `apply` | `--source` | Source-Name (zwingend, wenn mehrere Exports existieren) |
| `plan` / `apply` | `--project` | Projektordner (enthält `.kicad_pro`) |
| `plan` | `--bom` | BOM-Datei (Default `<stem>-export.json`; fremde CSV mit `--mapping`) |
| `plan` | `--mapping` | Spalten-Mapping für fremde CSV: `mpn=PartNumber,…` |
| `plan` | `--parent-revision` | alle non-DNP-Zeilen als BOM-Kind dieser Revision verlinken |
| `apply` | `--plan` | Plan-Datei (Default `<stem>-import-plan.json`) |
| `apply` | `--dry-run` | Simulation, keine Schreibungen, exit 1 bei would-fail |

Vollständige Hilfe: `python3 plm_parts_import.py plan --help` bzw.
`apply --help`.

## Input / Output

- **Input:** das Export-Artefakt `<stem>-export.json` (bzw. fremde CSV mit
  `--mapping`) + Config + Auth-File.
- **Output (unter `<plm-plugin>/build/plm-parts-import/`):**
  `<stem>-import-plan.json` (der Vorschlag, editierbar),
  `<stem>-source-export.json` (Snapshot der Quelle) und nach `apply`
  `<stem>-import-result.json` (was erstellt/gelinkt wurde, inkl.
  `supplier_links`-Outcomes pro Part und gesamt).
- **Exit-Codes:** `0` ok (bzw. dry-run ohne would-fail) · `1` Fehler /
  would-fail-Zeile · `2` Umgebungsfehler (Config/Auth, CLI-Login-Fehler).

## Wichtige Regeln (Kurzfassung)

- **Immer erst `plan`,** den Vorschlag zeigen — **erst nach expliziter
  Akzept** `apply`.
- **MPN-first:** Die Existenzprüfung läuft über das MPN; IPN/Description nur
  als Fallback.
- **Fail closed:** Fehlende Config, unlesbares Auth oder CLI-Login-Fehler
  (CLI exit 2) → Abbruch mit exit 2, nie mit geratenem Login.
- **CSRF:** Die PLM-API schützt sessionbasierte Schreib-Requests mit dem
  Header `X-Plm-Csrf` (seit 2026-12-15). Die plm-CLI authentifiziert sich
  per **Basic Auth** und ist davon strukturell **befreit** — kein Header
  nötig, keine Anpassung (Doku: `AGENTS.md` §3.8 im Plugin).
- **Stop on first failure** während `apply`; der Lauf ist **idempotent**
  (schon erstellte Parts werden erkannt und übersprungen) → Ursache beheben
  und einfach erneut `apply`en.
- **Compliance nie überschreiben:** Das Auto-Set greift nur, wenn der
  gespeicherte RoHS/REACH-Status der Revision noch `unknown` ist; übersprungene
  Regulatoriken werden pro Zeile im Report genannt.
- **Supplier-Links sind best-effort:** Sie brechen einen `apply` nie ab
  (Fehler werden pro Link geloggt); ohne MPN-Zeile in einer BOM-Zeile wird
  deren Link übersprungen, nicht geraten.
- **Nie Daten erfinden:** Leere BOM-Felder bleiben leer; eine Zeile ohne
  auflösbaren IPN wird als Fehler markiert, nicht geraten.
