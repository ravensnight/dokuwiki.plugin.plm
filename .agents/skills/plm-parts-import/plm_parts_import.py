#!/usr/bin/env python3
"""plm_parts_import.py — canonical PLM BOM → PLM via the plm CLI (skill: plm-parts-import).

Step 2 of the two-step PLM PCB workflow.
Reads the canonical <stem>-export.json (full BOM rows with the per-row
datasheet/image asset references embedded) produced by the plm-kicad-export skill,
or a foreign BOM CSV with an explicit column mapping, and imports everything
into the PLM exclusively through the plm CLI (tools/plm-cli in the same repo,
driven as a subprocess) — no REST plumbing of its own, no database or
media-folder access anywhere.

The export artifact's rows are already in the canonical PLM BOM format (the
exact row dicts this script reads: csv_row, references, value, description,
mpn, ipn, manufacturer, quantity, dnp, category, extra), so importing an
export needs no field mapping — the KiCad→canonical mapping lives in the
export. Old-format exports (no csv_row / asset objects) are rejected: re-run
plm-kicad-export.

Two-phase, interactive by design:
  plan   → resolves every row (existence check MPN-first), builds the import
           proposal, writes <plugin>/build/plm-parts-import/<stem>-import-plan.json.
           Nothing is written to the PLM.
  apply  → executes an (optionally user-edited) plan. Refuses plans with
           errors, re-checks preconditions against the live PLM, and stops on
           the first failure (no partial-by-accident: state is idempotent per
           row, re-running is safe).
  apply --dry-run  → simulates apply (GETs only: no writes, no result file)
           and reports what would happen; exit 1 if any row would fail.

BOM link (optional, plan --parent-revision <rev>): when a parent part-revision
is given, every created/matched (non-DNP) row is also linked into it as a BOM
child — the import issues `plm assign /bom/<parentRev> <childRev>` with the
row's quantity and designators (the row's references). Created rows use their
auto-revision; matched rows default to the latest revision (editable in the
plan). Without the flag, no BOM links are created.

RoHS/REACH compliance (plm-kicad-export exports only): the export's per-row
`compliance` findings are turned into plan targets — an explicit `conform`
signal becomes an `auto_conform` status + composed comment for the
corresponding regulation on the new auto-revision (`plm set /bom/<rev>
rohsStatus=… rohsComment=…`, reach analogously). The auto-set happens
only when the revision's stored status is still `unknown`; a manual
reviewed_conform / non_conform is never overwritten (the skipped row is
reported). `non_conform`/`mention` signals are review notes only.

Python 3 standard library only (subprocess drives the plm CLI).

Exit codes:
  0  success (or dry-run with nothing to fail)
  1  content error (bad CSV, unresolved rows, precondition failed, PLM
     server error or wiki unreachable — the CLI reports both as its exit
     4, mapped here to ContentError) or dry-run with at least one
     would-fail row
  2  environment error (config missing, auth failed — the CLI's exit 2)
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
from datetime import datetime

SUPPORTED_VERSIONS_NOTE = "KiCad 7/8"  # informational, handled by plm-kicad-export

# Build layout: all artifacts live in the PLM plugin's build/ dir (never in the
# KiCad project dir) — same layout as the plm-kicad-export skill (single-file skills,
# so the constants are duplicated rather than shared). Exports are flat, named
# after the source schematic: build/plm-kicad-export/<stem>-export.json (full BOM
# rows + per-row datasheet/image references; shared, MPN-named datasheets/ and
# images/ sub-dirs). Import artifacts are named after the same stem:
# build/plm-parts-import/<stem>-import-plan.json / -source-export.json (or
# -source-bom.csv for a foreign CSV source) / -import-result.json.
# Config: the global build/plm-config.json (wiki/PLM-related, required) plus an
# optional per-project build/<projekt>/kicad-config.json (KiCad-specific field
# mappings).
PLUGIN_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "..", "..", ".."))
BUILD_DIR = os.path.join(PLUGIN_DIR, "build")
EXPORT_DIR = os.path.join(BUILD_DIR, "plm-kicad-export")
IMPORT_DIR = os.path.join(BUILD_DIR, "plm-parts-import")
CONFIG_PATH = os.path.join(BUILD_DIR, "plm-config.json")
BUILD_SUBDIRS = ("plm-kicad-export", "plm-parts-import")


def project_kicad_config_path(project):
    """<plugin>/build/<projektordner>/kicad-config.json (optional, per project)."""
    name = os.path.basename(os.path.abspath(project).rstrip(os.sep))
    if name in BUILD_SUBDIRS:
        raise EnvError(f"project dir name {name!r} collides with a build "
                       f"sub-dir {name!r}")
    return os.path.join(BUILD_DIR, name, "kicad-config.json")
CSV_COLUMNS = ["references", "value", "description", "mpn", "manufacturer",
               "quantity", "dnp", "category", "extra"]
# Merge base for load_config(); plm-kicad-export's init writes only the
# wiki/PLM-related subset to build/plm-config.json, field_mapping /
# column_mapping live in the optional per-project kicad-config.json.
DEFAULT_CONFIG = {
    "wiki_url": "",
    "auth_file": "~/.config/dokuwiki/plm/credentials",
    # plm CLI location (default: <plugin>/tools/plm-cli, same repo)
    "plm_cli": "",
    "default_category": "",
    "datasheet_category": "Datasheet",
    "company_type": "MAN",
    "skip_dnp": True,
    "field_mapping": {"mpn": "mpn", "manufacturer": "manufacturer", "category": "category"},
    "column_mapping": {},
    "naming": {
        "prefix": "ELP-",
        "templates": {
            "resistor": "{prefix}R{value}-{power}-{size}",
            "capacitor": "{prefix}C{value}-{size}",
            "default": "{prefix}{value}",
        },
        "normalization": {},
    },
}
SMD_SIZES = ["01005", "0201", "0402", "0504", "0603", "0805", "1206", "1210",
             "1806", "1812", "2010", "2512", "2816", "3216", "3225", "5127"]


class ContentError(Exception):
    """CSV/row/resolution error → exit 1."""


class EnvError(Exception):
    """Environment error (config/auth/wiki) → exit 2."""


def iso_now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def collapse(text):
    return re.sub(r"\s+", " ", text or "").strip()


def slugify(text):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", text or "").strip("-")
    return s or "part"


# ----------------------------------------------------------------------------
# PLM CLI wrapper — the skill's only PLM client
# ----------------------------------------------------------------------------

class PlmCli:
    """Thin subprocess wrapper around the plm CLI (tools/plm-cli, same repo).

    Every PLM read/write in this skill goes through here; the CLI is the
    single client implementation and its public interface is the contract.
    Verified invocation contract (WP0, 2026-12-31):
      - command: <cli>/plm --url U --user USER --no-color --json <cmd> [path] [flags]
        (flags outrank $PLM_CLI_URL/$PLM_CLI_USER/$PLM_CLI_CONFIG)
      - the password rides in the PLM_CLI_PASSWORD env (never argv)
      - stdout carries only JSON on success; empty output → {}
      - failure: exit != 0 with an `error:` (+ `hint:`) line on stderr
      - exit codes: 0 ok / 1 usage / 2 auth / 3 not found / 4 server-or-unreachable
    Exit 2 maps to EnvError (script exit 2), every other failure to
    ContentError (script exit 1) — the same split the old REST plumbing had
    (401/403 vs. any other error).
    """

    def __init__(self, cli_dir, wiki_url, user, password, timeout=180):
        launcher = os.path.join(cli_dir, "plm")
        if not os.path.isfile(launcher):
            raise EnvError(f"plm CLI launcher not found: {launcher} "
                           f"(config: plm_cli)")
        self.cmd = [sys.executable, launcher,
                    "--url", wiki_url, "--user", user,
                    "--no-color", "--json"]
        env = dict(os.environ)
        env["PLM_CLI_PASSWORD"] = password
        env.pop("PLM_CLI_CONFIG", None)  # flags outrank it; keep it deterministic
        self.env = env
        self.timeout = timeout

    def run(self, args):
        """Run one CLI command; → parsed JSON ({} when the CLI prints nothing)."""
        try:
            proc = subprocess.run(self.cmd + list(args), env=self.env,
                                  capture_output=True, text=True,
                                  timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise EnvError(f"plm CLI timed out after {self.timeout}s: "
                           f"{' '.join(args[:2])}")
        except OSError as e:
            raise EnvError(f"cannot run the plm CLI: {e}")
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            msg = err or f"exit {proc.returncode}"
            for ln in err.splitlines():
                if ln.startswith("error:"):
                    msg = ln[len("error:"):].strip()
                    break
            if proc.returncode == 2:
                raise EnvError(f"login failed — check the auth file ({msg})")
            raise ContentError(f"plm {args[0]}: {msg}")
        out = (proc.stdout or "").strip()
        if not out:
            return {}
        try:
            return json.loads(out)
        except json.JSONDecodeError as e:
            raise ContentError(f"plm {args[0]}: invalid JSON on stdout: {e}")

    # -- reads ---------------------------------------------------------------

    def status(self):
        """Reachability/auth probe (list the parts workspace; exit 0 = ok)."""
        return self.run(["list", "/parts"])

    def categories(self):
        return self.run(["get", "/masterdata/pcats"]) or []

    def doc_categories(self):
        return self.run(["get", "/masterdata/dcats"]) or []

    def companies(self):
        return self.run(["get", "/masterdata/firms"]) or []

    def company_types(self):
        return self.run(["get", "/masterdata/ctypes"]) or []

    def parts(self):
        """Raw part rows {id, ipn, description, categoryId, manufacturer[]}."""
        return self.run(["get", "/parts"]) or []

    def bom_node(self, rev_id):
        """Revision object by numeric revision id (exit 3 when missing)."""
        return self.run(["get", f"/bom/{rev_id}"])

    def part_revs(self, cat, ipn):
        return (self.run(["list", f"/parts/{cat}/{ipn}/revs"])
                or {}).get("revisions") or []

    def part_mpn_rows(self, cat, ipn):
        return self.run(["list", f"/parts/{cat}/{ipn}/mparts"]) or []

    def mpn_spn_rows(self, cat, ipn, mpn):
        return self.run(["list", f"/parts/{cat}/{ipn}/mparts/{mpn}/sparts"]) or []

    # -- writes ----------------------------------------------------------------

    def create_category(self, name):
        return self.run(["create", "/masterdata/pcats", name])

    def create_doc_category(self, name):
        return self.run(["create", "/masterdata/dcats", name])

    def create_company(self, name, type_name):
        return self.run(["create", "/masterdata/firms", name,
                         f"type={type_name}"])

    def create_part(self, cat, ipn, description=""):
        args = ["create", f"/parts/{cat}", ipn]
        if description:
            args.append(f"desc={description}")
        return self.run(args)

    def create_mpn(self, cat, ipn, mpn, company):
        return self.run(["create", f"/parts/{cat}/{ipn}/mparts", mpn,
                         f"company={company}"])

    def create_spn(self, cat, ipn, mpn, spn, supplier, url=None):
        args = ["create", f"/parts/{cat}/{ipn}/mparts/{mpn}/sparts", spn,
                f"supplier={supplier}"]
        if url:
            args.append(f"url={url}")
        return self.run(args)

    def set_part(self, cat, ipn, field, value):
        """Part edit: `set <path> <field>=<value>` (description/ipn/
        categoryId) — one call per field; the CLI merges the full part
        payload internally. Field-oriented set form (plm-cli hard cut
        2026-12-31: the old positional `desc <text>` form is gone)."""
        path = f"/parts/{cat}/{ipn}"
        return self.run(["set", path, f"{field}={value}"])

    def upload_document(self, rev_id, file_path, category):
        return self.run(["upload", f"/bom/{rev_id}",
                         f"category={category}", file_path])

    def set_logo(self, rev_id, file_path):
        return self.run(["set", f"/bom/{rev_id}", f"logo={file_path}"])

    def set_compliance(self, rev_id, reg, status, comment):
        """Compliance set: `set <path> <reg>Status=<status>
        <reg>Comment=<comment>` — field-oriented set form (plm-cli hard
        cut 2026-12-31: the old `<reg> status=… comment=…` subcommand
        form is gone)."""
        return self.run(["set", f"/bom/{rev_id}",
                         f"{reg}Status={status}",
                         f"{reg}Comment={comment}"])

    def assign_bom(self, parent_rev_id, child_rev_id, qty, designators=""):
        args = ["assign", f"/bom/{parent_rev_id}", str(child_rev_id),
                "--qty", str(qty)]
        if designators:
            args += ["--des", designators]
        return self.run(args)


# ----------------------------------------------------------------------------
# Config / auth / project
# ----------------------------------------------------------------------------

def _is_project_dir(d):
    """True if `d` holds a bare .kicad_pro or a named <project>.kicad_pro
    (same detection as the plm-kicad-export skill)."""
    if not os.path.isdir(d):
        return False
    try:
        return any(name.endswith(".kicad_pro") for name in os.listdir(d))
    except OSError:
        return False


def find_project_dir(start):
    d = os.path.abspath(start)
    if os.path.isfile(d):
        d = os.path.dirname(d)
    while True:
        if _is_project_dir(d):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def resolve_project(override=None, hint=None):
    if override:
        d = os.path.abspath(override)
        if _is_project_dir(d):
            return d
        raise EnvError(f"--project {d} is not a KiCad project directory "
                       f"(no .kicad_pro or *.kicad_pro file)")
    start = hint or os.getcwd()
    p = find_project_dir(start)
    if p is None:
        raise EnvError("no KiCad project dir (.kicad_pro / *.kicad_pro) found "
                       "walking up from the hint — pass --project DIR")
    return p


def load_config(project, override=None, kicad_override=None):
    """Merge: defaults < global config (required) < per-project KiCad config
    (optional, missing file → defaults)."""
    path = os.path.abspath(override) if override else CONFIG_PATH
    if not os.path.isfile(path):
        raise EnvError(f"no config at {path} — run the plm-kicad-export skill "
                       f"(`plm_kicad_export.py init`) first")
    with open(path, "r", encoding="utf-8") as f:
        gcfg = json.load(f)
    if not isinstance(gcfg, dict) or not gcfg.get("wiki_url"):
        raise EnvError(f"config {path} is incomplete (wiki_url missing)")
    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    merged.update(gcfg)
    kpath = os.path.abspath(kicad_override) if kicad_override \
        else project_kicad_config_path(project)
    if os.path.isfile(kpath):
        with open(kpath, "r", encoding="utf-8") as f:
            kcfg = json.load(f)
        if not isinstance(kcfg, dict):
            raise EnvError(f"config {kpath} is not a JSON object")
        merged.update(kcfg)
    return merged


def _candidates(suffix, directory):
    if not os.path.isdir(directory):
        return []
    return sorted(fn for fn in os.listdir(directory)
                  if fn.endswith(suffix) and os.path.isfile(os.path.join(directory, fn)))


def resolve_source(source, directory, suffix, what):
    """Resolve the per-source stem. An explicit --source <stem> wins; otherwise
    the artifacts matching <suffix> in <directory> must be unambiguous:
    exactly one → that stem, none → 'run plm-kicad-export first', several → hard
    error with the candidate list (never guess which BOM to import)."""
    if source:
        return source
    stems = [fn[:-len(suffix)] for fn in _candidates(suffix, directory)]
    if not stems:
        raise ContentError(f"no {what} found in {directory} — "
                           f"run the plm-kicad-export skill first")
    if len(stems) > 1:
        raise ContentError(
            f"ambiguous — multiple {what} in {directory}: "
            + ", ".join(f"--source {s}" for s in stems) + "\n"
            f"Pick one explicitly (e.g. --source {stems[0]}).")
    return stems[0]


def load_credentials(cfg):
    path = os.path.expanduser(cfg.get("auth_file") or "")
    if not path or not os.path.isfile(path):
        raise EnvError(f"auth file not found: {path!r} (config: auth_file)")
    with open(path, "r", encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f.readlines() if ln.strip()]
    if len(lines) < 2:
        raise EnvError(f"auth file {path} must contain two lines: "
                       "username / password")
    return path, lines[0].strip(), lines[1].strip()


def make_cli(cfg):
    _, user, password = load_credentials(cfg)
    cli_dir = (cfg.get("plm_cli") or "").strip() \
        or os.path.join(PLUGIN_DIR, "tools", "plm-cli")
    return PlmCli(cli_dir, cfg["wiki_url"], user, password)


# ----------------------------------------------------------------------------
# BOM reading
# ----------------------------------------------------------------------------

def parse_mapping(spec):
    """'mpn=PartNumber,manufacturer=Vendor' → {mpn: PartNumber, ...}."""
    mapping = {}
    for pair in (spec or "").split(","):
        pair = pair.strip()
        if not pair:
            continue
        if "=" not in pair:
            raise ContentError(f"bad --mapping entry {pair!r} (want field=column)")
        field, column = pair.split("=", 1)
        field, column = field.strip(), column.strip()
        if field not in CSV_COLUMNS:
            raise ContentError(f"unknown canonical field {field!r} in --mapping "
                               f"(valid: {', '.join(CSV_COLUMNS)})")
        mapping[field] = column
    return mapping


def read_bom(path, cfg):
    """→ (rows, notes). rows: canonical dicts with parsed quantity/dnp.

    Canonical header (== CSV_COLUMNS) is auto-detected; anything else is a
    foreign CSV and needs a column_mapping (config or --mapping)."""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        notes = []
        if header == CSV_COLUMNS:
            mapping = {}
        else:
            mapping = {k: v for k, v in (cfg.get("column_mapping") or {}).items()}
            if not mapping:
                raise ContentError(
                    f"{path}: header {header} is not the canonical BOM format "
                    f"({CSV_COLUMNS}) and no column_mapping is configured — "
                    f"pass --mapping 'mpn=PartNumber,manufacturer=Vendor,…' "
                    f"or set column_mapping in the config")
            for field, col in mapping.items():
                if col not in header:
                    raise ContentError(f"column {col!r} (mapped to {field!r}) "
                                       f"not in {path}: header is {header}")

        rows = []
        for i, raw in enumerate(reader, start=2):  # 2 = first data line
            def get(field):
                col = mapping.get(field, field)
                v = raw.get(col)
                return collapse(v) if isinstance(v, str) else ""

            value = get("value")
            mpn = get("mpn")
            ipn = get("ipn") if "ipn" in mapping else ""
            description = get("description") or collapse(value)
            qty_raw = get("quantity") or "1"
            try:
                qty = max(1, int(float(qty_raw)))
            except ValueError:
                notes.append(f"line {i}: quantity {qty_raw!r} not numeric — "
                             f"using 1")
                qty = 1
            dnp = get("dnp").casefold() in ("y", "yes", "true", "1")
            extra = {}
            try:
                extra_raw = get("extra")
                if extra_raw:
                    extra = json.loads(extra_raw)
            except json.JSONDecodeError:
                notes.append(f"line {i}: extra column is not valid JSON — ignored")
            if not value and not mpn and not ipn:
                notes.append(f"line {i}: no value/mpn/ipn — row skipped")
                continue
            rows.append({
                "csv_row": i,
                "references": get("references"),
                "value": value,
                "description": description,
                "mpn": mpn,
                "ipn": ipn,
                "manufacturer": get("manufacturer"),
                "category": get("category"),
                "quantity": qty,
                "dnp": dnp,
                "extra": extra,
            })
        return rows, notes


def read_export(path):
    """Canonical <stem>-export.json (plm-kicad-export) → (rows, notes).

    The export writes rows already in the canonical PLM BOM format (the exact
    row dicts read_bom() produces), so this is a strict reader — no field
    renaming or type coercion. `datasheet`/`image` are relative file paths,
    resolved absolute against the artifact dir; `datasheet_url`/`image_url`
    are provenance only and ignored. Old-format artifacts (missing `csv_row`,
    or asset objects) are rejected: re-run plm-kicad-export."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    base_dir = os.path.dirname(path)
    name = os.path.basename(path)
    rows, notes = [], []
    for raw in data.get("rows", []):
        if not isinstance(raw.get("csv_row"), int) or isinstance(raw.get("csv_row"), bool):
            raise ContentError(
                f"{name}: row {raw.get('row') or raw.get('csv_row') or '?'}: missing/invalid "
                f"'csv_row' — this export is in the old format, re-run plm-kicad-export")
        qty = raw.get("quantity")
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            raise ContentError(
                f"{name}: row {raw['csv_row']}: quantity {qty!r} is not a positive int "
                f"— malformed export")
        dnp = raw.get("dnp")
        if not isinstance(dnp, bool):
            raise ContentError(
                f"{name}: row {raw['csv_row']}: dnp {dnp!r} is not a bool — malformed export")
        row = {
            "csv_row": raw["csv_row"],
            "references": collapse(raw.get("references")),
            "value": collapse(raw.get("value")),
            "description": collapse(raw.get("description")),
            "mpn": collapse(raw.get("mpn")),
            "ipn": collapse(raw.get("ipn")),
            "manufacturer": collapse(raw.get("manufacturer")),
            "category": collapse(raw.get("category")),
            "quantity": qty,
            "dnp": dnp,
            "extra": raw.get("extra") or {},
            # RoHS/REACH findings from the export (None for foreign-CSV
            # sources / --no-fetch exports); see plan_compliance()
            "compliance": raw.get("compliance")
            if isinstance(raw.get("compliance"), dict) else None,
            # Supplier product-page links per provider that yielded data for
            # the row ({provider: {"url": str|None, "spn": str}}); see
            # plan_supplier_links()
            "links": raw.get("links") if isinstance(raw.get("links"), dict)
            else {},
            # Part specs from the export (power, voltage, tolerance, size,
            # metric, package, package_token, polarity); None for foreign
            # CSV sources / --no-fetch exports
            "specs": raw.get("specs") if isinstance(raw.get("specs"), dict)
            else None,
        }
        if not row["value"] and not row["mpn"] and not row["ipn"]:
            notes.append(f"row {row['csv_row']}: no value/mpn/ipn — row skipped")
            continue
        for kind in ("datasheet", "image"):
            ref = raw.get(kind)
            if isinstance(ref, str) and ref:
                row[kind] = os.path.join(base_dir, ref)
        rows.append(row)
    return rows, notes


# ----------------------------------------------------------------------------
# PLM indexes
# ----------------------------------------------------------------------------

def fetch_indexes(cli):
    """Live read of everything the import needs. → dict of indexes."""
    cats = cli.categories()
    doc_cats = cli.doc_categories()
    companies = cli.companies()
    ctypes = cli.company_types()
    parts = cli.parts()

    def by_name(items, key="name"):
        idx = {}
        for item in items:
            nm = (item.get(key) or "").strip()
            if nm:
                idx.setdefault(nm.casefold(), item)
        return idx

    mpn_index = {}
    for p in parts:
        for m in (p.get("manufacturer") or []):
            mpn = (m.get("mpn") or "").strip()
            if mpn:
                mpn_index.setdefault(mpn.casefold(), p["id"])
    return {
        "categories": by_name(cats),
        "categories_by_id": { c["id"]: c for c in cats
                              if c.get("id") is not None },
        "doc_categories": by_name(doc_cats),
        "companies": by_name(companies),
        "company_types": by_name(ctypes),
        "parts_by_ipn": { (p.get("ipn") or "").casefold(): p for p in parts
                          if p.get("ipn") },
        "parts_by_id": { p["id"]: p for p in parts },
        "mpn_index": mpn_index,
    }


def part_path(idx, part_id):
    """→ (category_name, ipn) — the CLI path address of a part. The CLI
    addresses parts by category path, so a part whose category no longer
    exists cannot be addressed (ContentError)."""
    part = idx["parts_by_id"].get(part_id)
    if not isinstance(part, dict):
        raise ContentError(f"part {part_id} not found in the live parts index")
    cat = (idx["categories_by_id"].get(part.get("categoryId")) or {}).get("name")
    if not cat:
        raise ContentError(f"part {part_id} ({part.get('ipn') or '?'}): its "
                           f"category {part.get('categoryId')!r} no longer "
                           "exists — parts are addressed by category path")
    return cat, part.get("ipn") or ""


def company_type_name(idx, name):
    """Validate a company type name against the live enum → canonical name."""
    item = idx["company_types"].get((name or "MAN").casefold())
    if item is None:
        raise ContentError(f"company type {name!r} not found (live list: "
                           f"{sorted(idx['company_types'])})")
    return item.get("name") or name


# ----------------------------------------------------------------------------
# IPN generation + description building
# ----------------------------------------------------------------------------

def _fmt(tpl, kw):
    return re.sub(r"\{(\w+)\}", lambda m: str(kw.get(m.group(1), "")), tpl)


def _extract_attrs(text):
    """→ (value, power, size) extracted from the (normalized) source text.

    power: fractional ('1/10 W' → '0.1W') or absolute ('1 W' → '1W') wattage;
    the expression is removed from the remainder.
    size:  first SMD code found (digit-bounded), removed from the remainder.
    value: everything that remains, collapsed (the '{value}' template token)."""
    t = text
    power = ""
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)\s*W\b", t, re.I)
    if m:  # fractional wattage: 1/10 W → 0.1W, 1/4 W → 0.25W
        den = float(m.group(2).replace(",", "."))
        if den:
            power = "%gW" % (float(m.group(1).replace(",", ".")) / den)
        t = t[:m.start()] + t[m.end():]
    else:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*W\b", t, re.I)
        if m:
            power = m.group(1).replace(",", ".") + "W"
            t = t[:m.start()] + t[m.end():]
    size = ""
    for s in SMD_SIZES:
        if re.search(r"(?<!\d)" + s + r"(?!\d)", t):
            size = s
            t = re.sub(r"(?<!\d)" + s + r"(?!\d)", "", t)
            break
    return collapse(t), power, size


# Designator-prefix → kind mapping (primary source for kind_of)
_REF_KIND = {
    "r": "resistor", "c": "capacitor", "l": "inductor", "d": "diode",
    "u": "ic", "q": "transistor", "j": "connector", "x": "crystal",
    "f": "fuse", "t": "transformer", "k": "thermistor",
}


def kind_of(row):
    """Determine the part kind (template key) from the row.

    Primary: designator prefix of the first reference (R→resistor, C→capacitor,
    L→inductor, D→diode, U→ic, SW/S→switch, …).
    Secondary: text keywords in value/description.
    Special: capacitor + specs.polarity == 'polar' → 'electrolytic'.
    Fallback: 'default'."""
    refs = (row.get("references") or "").split(",")
    first_ref = refs[0].strip().upper() if refs else ""
    # Switch detection: SW prefix or S alone (but not S followed by a digit
    # that looks like a resistor ref like "S1" — actually SW is the convention)
    if first_ref.startswith("SW") or first_ref.startswith("S") and \
            len(first_ref) > 1 and not first_ref[1].isdigit():
        return "switch"
    if first_ref:
        prefix = first_ref[0].lower()
        if prefix in _REF_KIND:
            kind = _REF_KIND[prefix]
            # electrolytic: capacitor + polar
            if kind == "capacitor":
                specs = row.get("specs") or {}
                if specs.get("polarity") == "polar":
                    return "electrolytic"
            return kind
    # Fallback: text keywords
    text = (row.get("value", "") or row.get("description", ""))
    if re.search(r"resistor|ohm|Ω", text, re.I):
        return "resistor"
    if re.search(r"capacitor|µf|uf|nf|pf|farad", text, re.I):
        specs = row.get("specs") or {}
        return "electrolytic" if specs.get("polarity") == "polar" else "capacitor"
    if re.search(r"inductor|µh|uh\b", text, re.I):
        return "inductor"
    if re.search(r"diode", text, re.I):
        return "diode"
    return "default"


def ipn_value(row, kind):
    """→ compact IPN value token for the given kind.

    Passive types (resistor/capacitor/inductor/electrolytic): the value with
    separators → 'n' (4,7nF → 4n7, 100nF → 100n, 10µH → 10uH, 10k → 10k).
    IC: MPN if available, else the value.
    Text types (diode/switch/default): words joined with '-'.
    """
    specs = row.get("specs") or {}
    value = (row.get("value") or "").strip()
    mpn = (row.get("mpn") or "").strip()

    if kind == "ic":
        # IC: MPN is the value token (e.g. ATMEGA8A-AU)
        return re.sub(r"\s+", "", mpn or value)

    if kind in ("diode", "switch", "transistor", "connector", "crystal",
                "fuse", "transformer", "thermistor", "default"):
        # Text types: use MPN for diode, value words for switch, etc.
        if kind == "diode" and mpn:
            return re.sub(r"\s+", "", mpn)
        # switch/default: join value words with '-'
        words = re.findall(r"[A-Za-z0-9]+", value or mpn or "")
        return "-".join(words)

    # Passive types: compact value with separators → n
    v = value.replace("µ", "u")  # µH → uH, µF → uF (ASCII-safe)
    if kind in ("capacitor", "electrolytic"):
        # '4,7nF' → '4n7' (decimal separator takes the unit letter),
        # '100nF' → '100n', '10uF' → '10u', '470F' → '470'
        m = re.match(r"^([\d,.]+)\s*([nup])?f$", v, re.I)
        if m:
            digits, unit = m.group(1), (m.group(2) or "").lower()
            if re.search(r"[,.]", digits):
                return re.sub(r"[,.]", unit or "n", digits)
            return digits + unit
    # decimal separator: 4,7 → 4n7
    v = re.sub(r"(\d)[,.](\d)", r"\1n\2", v)
    # remove spaces
    v = re.sub(r"\s+", "", v)
    return v


def _compact_power(val):
    """'0.125 W' → '0.125W', '150 V' → '150V' (strip space for IPN)."""
    if not val:
        return ""
    return re.sub(r"\s+", "", val)


def generate_ipn(row, cfg):
    """Generate the IPN for a row using kind detection + specs (export rows)
    or the legacy text-extraction path (foreign CSV rows without specs).

    Template tokens: {prefix} {value} {size} {power} {voltage} {tolerance}
    {package}. Empty segments are cleaned up (consecutive dashes collapsed,
    leading/trailing dashes stripped)."""
    naming = cfg.get("naming", {}) or {}
    templates = naming.get("templates", {}) or {}
    specs = row.get("specs")

    if specs:
        # Export row with specs → use kind_of + ipn_value + specs fields
        kind = kind_of(row)
        tpl = templates.get(kind) or templates.get("default") or "{prefix}{value}"
        value = ipn_value(row, kind)
        # {size}: footprint size, falling back to the package token for
        # non-SMD packages (SOD123, DO41, …)
        size = specs.get("size") or specs.get("package_token") or ""
        power = _compact_power(specs.get("power"))
        voltage = _compact_power(specs.get("voltage"))
        tolerance = _compact_power(specs.get("tolerance"))
        package_token = specs.get("package_token") or ""
        ipn = _fmt(tpl, {
            "prefix": naming.get("prefix", ""),
            "value": value,
            "size": size,
            "power": power,
            "voltage": voltage,
            "tolerance": tolerance,
            "package": package_token,
        }).strip("-_ ")
        ipn = re.sub(r"-{2,}", "-", ipn).strip("-_ ")
        return ipn
    else:
        # Foreign CSV (no specs) → legacy text-extraction path
        text = row.get("value", "") or row.get("description", "")
        for old, new in (naming.get("normalization") or {}).items():
            text = text.replace(old, new)
        value, power, size = _extract_attrs(text)
        compact = re.sub(r"\s+", "", value)
        ref = (row.get("references") or "").split(",")[0].strip().casefold()
        kind = kind_of(row)
        tpl = templates.get(kind) or templates.get("default") or "{prefix}{value}"
        ipn = _fmt(tpl, {"prefix": naming.get("prefix", ""), "value": compact,
                         "power": power, "size": size, "voltage": "",
                         "tolerance": "", "package": ""}).strip("-_ ")
        ipn = re.sub(r"-{2,}", "-", ipn).strip("-_ ")
        return ipn


# Type words for description building
_TYPE_WORDS = {
    "resistor": "Resistor",
    "capacitor": "Capacitor",
    "electrolytic": "Electrolytic capacitor",
    "inductor": "Inductor",
    "diode": "Diode",
    "ic": "IC",
    "switch": "Switch",
    "transistor": "Transistor",
    "connector": "Connector",
    "crystal": "Crystal",
    "fuse": "Fuse",
    "transformer": "Transformer",
    "thermistor": "Thermistor",
}


def _display_value(row, kind):
    """→ human-readable value with unit for the description.

    Resistor: '22 Ohm' (if no unit in value), '10 kOhm'
    Capacitor/Inductor: as-is ('4.7 nF', '10 µH')
    Diode/IC/Switch: MPN or value
    """
    value = (row.get("value") or "").strip()
    mpn = (row.get("mpn") or "").strip()
    if kind == "ic":
        return mpn or value
    if kind == "diode":
        return mpn or value
    if kind == "switch":
        return value or mpn
    # Passive: human-readable value with unit
    if kind == "resistor":
        v = value.replace(",", ".")
        m = re.match(r"^(\d+(?:\.\d+)?)([kKM])?$", v)
        if m:
            num, suffix = m.group(1), m.group(2)
            if suffix is None:
                return f"{num} Ohm"
            return f"{num} {'kOhm' if suffix.lower() == 'k' else 'MOhm'}"
        return value
    # capacitor/inductor/electrolytic: '4,7nF' → '4.7 nF', '10µH' → '10 µH'
    v = value.replace(",", ".")
    return re.sub(r"(\d)([A-Za-zµ])", r"\1 \2", v)


def build_description(row, kind):
    """Build the English part description.

    Passive types: '<TypeWord> <value>, <power>, <voltage>, <tolerance>,
    <polarity>, <package>' (only present attributes, comma-separated).
    Text types (diode/ic/switch/…): '<TypeWord> <value/MPN>' + normalized
    KiCad description (if it adds info beyond the type word + value) +
    package (only if not already in the description).
    No specs (CSV): return row['description'] as-is."""
    specs = row.get("specs")
    if not specs:
        return (row.get("description") or "").strip()

    type_word = _TYPE_WORDS.get(kind, "")
    display_val = _display_value(row, kind)

    # Text types: type word + value + normalized KiCad description
    if kind in ("diode", "ic", "switch", "transistor", "connector",
                "crystal", "fuse", "transformer", "thermistor", "default"):
        parts = f"{type_word} {display_val}".strip()
        # Append the original KiCad description (normalized) if it adds info
        desc = (row.get("description") or "").strip()
        if desc:
            # Normalize: lowercase first letter, space before a standalone
            # V/A after a digit ('75V 0.15A' → '75 V 0.15 A')
            d = desc[0].lower() + desc[1:] if desc[0].isalpha() else desc
            d = re.sub(r"(\d)\s*([VA])\b", r"\1 \2", d)
            # Remove a trailing type word (e.g. "…switch", "…diode")
            d = re.sub(r"\s+\b(" + re.escape(type_word.lower()) + r")\s*$",
                       "", d, flags=re.I)
            # Remove leading value/MPN if it duplicates display_val
            d = re.sub(r"^\s*" + re.escape(display_val.lower()) + r"[,\s]*",
                       "", d)
            d = d.strip().lstrip(", ")
            if d and d.lower() != display_val.lower().replace(" ", ""):
                parts = f"{parts}, {d}"
        # Package (only if not already in description)
        pkg = specs.get("package") or ""
        if pkg:
            pkg_base = pkg.split("(")[0].strip()  # "TQFP-32" from "TQFP-32 (…)"
            if pkg_base.lower() not in parts.lower():
                parts = f"{parts}, {pkg}"
        return parts

    # Passive types: type word + value + attributes
    attrs = []
    if specs.get("power"):
        attrs.append(specs["power"])
    if specs.get("voltage"):
        attrs.append(specs["voltage"])
    if specs.get("tolerance"):
        attrs.append(specs["tolerance"])
    if specs.get("polarity"):
        attrs.append(specs["polarity"])
    if specs.get("package"):
        attrs.append(specs["package"])
    parts = f"{type_word} {display_val}"
    if attrs:
        parts += ", " + ", ".join(attrs)
    return parts


# ----------------------------------------------------------------------------
# plan command
# ----------------------------------------------------------------------------

def latest_revision(cli, idx, part_id):
    """→ (revisionId, revisionTag) of the highest-pk revision of a part, or
    (None, None) when the part has no revision (a part always gets an
    auto-revision on create, so this should not happen for created parts)."""
    cat, ipn = part_path(idx, part_id)
    revs = cli.part_revs(cat, ipn)
    if not revs:
        return None, None
    latest = max(revs, key=lambda v: v["id"])
    return latest["id"], latest.get("revisionTag")


def _compliance_comment(source, value, date):
    """Compose the auto-set comment (convention: 'Auto: <quelle>, <datum>: <befund>')."""
    c = f"Auto: {source}"
    if date:
        c += f", {date}"
    c += f": {value or 'positiv gefunden'}"
    return c


def plan_compliance(comp):
    """Export row's compliance object → (plan compliance dict or None, notes).

    Only an explicit `conform` signal becomes an `auto_conform` target with a
    composed comment; `non_conform`/`mention` are review notes only (never
    auto-set — the user decides, see the PLM revision compliance tab)."""
    notes = []
    if not isinstance(comp, dict):
        return None, notes
    out = {}
    for reg in ("rohs", "reach"):
        entry = comp.get(reg)
        if not isinstance(entry, dict):
            continue
        signal = entry.get("signal")
        source = collapse(entry.get("source")) or "?"
        value = collapse(entry.get("value"))
        date = collapse(entry.get("date"))
        if signal == "conform":
            out[reg] = {"target": "auto_conform",
                        "comment": _compliance_comment(source, value, date)}
        elif signal in ("non_conform", "mention"):
            notes.append(f"compliance: {reg}={signal} ({source}) — review "
                         "required, not auto-set")
    return (out or None), notes


def plan_supplier_links(row, idx):
    """Export row's `links` ({provider: {"url", "spn"}}) → the plan row's
    `supplier_links` list — one entry per provider that yielded data for the
    row (plm-kicad-export: D2 all providers, D3 Farnell rows carry
    SPN=SKU but url=None). The provider key maps to the supplier company
    name by capitalizing it (mouser → Mouser, voelkner → Voelkner); unknown
    companies are flagged `exists: False` so build_plan() can schedule their
    creation with company type SUP. → (list, notes)."""
    links = row.get("links")
    if not isinstance(links, dict) or not links:
        return [], []
    out, notes = [], []
    for prov, entry in links.items():
        if not isinstance(entry, dict):
            continue
        spn = collapse(entry.get("spn"))
        if not spn:
            notes.append(f"supplier link {prov}: no SPN in export — skipped")
            continue
        name = prov[:1].upper() + prov[1:]
        comp = idx["companies"].get(name.casefold())
        out.append({"provider": prov, "company": name,
                    "company_id": comp["id"] if comp else None,
                    "exists": bool(comp), "spn": spn,
                    "url": entry.get("url") or None})
        if entry.get("url") is None:
            notes.append(f"supplier link {prov}: no URL provided by the "
                         "provider — link created without URL, fill it in "
                         "via the PLM UI later")
    return out, notes


def find_mpn_row(cli, idx, part_id, mpn, man_name):
    """→ the plm_manufacturer_part row (dict, incl. its id) a supplier link
    attaches to on an existing part: MPN match first, then manufacturer-name
    match, else None (the part carries no matching MPN row → no supplier
    links possible for this row)."""
    if part_id is None:
        return None
    cat, ipn = part_path(idx, part_id)
    rows = cli.part_mpn_rows(cat, ipn)
    if mpn and str(mpn).strip():
        hit = next((m for m in rows
                    if (m.get("mpn") or "").strip().casefold()
                    == str(mpn).strip().casefold()), None)
        if hit is not None:
            return hit
    if man_name and str(man_name).strip():
        hit = next((m for m in rows
                    if (m.get("manufacturerName") or "").strip().casefold()
                    == str(man_name).strip().casefold()), None)
        if hit is not None:
            return hit
    return None


def build_plan(project, cfg, cli, rows, notes, parent_revision=None,
               parent_tag=None, parent_ipn=None):
    idx = fetch_indexes(cli)
    default_category = (cfg.get("default_category") or "").strip()
    if not default_category:
        raise ContentError("config: default_category is empty — no fallback "
                           "category for parts without a category")
    datasheet_category = (cfg.get("datasheet_category") or "Datasheet").strip()

    to_create_cats = []
    to_create_companies = []
    to_create_suppliers = []
    plan_rows = []
    # casefolded IPN → owning part id (existing part, int) or "new" (planned
    # create) — collision check for IPN migrations on skip rows
    planned_ipns = {}
    for row in rows:
        if row["dnp"] and cfg.get("skip_dnp", True):
            plan_rows.append({**_row_base(row), "action": "skip-dnp",
                              "notes": ["all instances DNP"]})
            continue

        notes_row = []
        # category
        cat_name = row["category"] or default_category
        if cat_name.casefold() not in idx["categories"]:
            if cat_name not in to_create_cats:
                to_create_cats.append(cat_name)

        # manufacturer
        man_name = row["manufacturer"]
        man_entry = None
        if man_name:
            comp = idx["companies"].get(man_name.casefold())
            if comp:
                man_entry = {"name": man_name, "company_id": comp["id"],
                             "exists": True}
            else:
                man_entry = {"name": man_name, "exists": False}
                if man_name not in to_create_companies:
                    to_create_companies.append(man_name)

        # existence check — MPN first
        part_id, match = None, None
        if row["mpn"]:
            hit = idx["mpn_index"].get(row["mpn"].casefold())
            if hit is not None:
                part_id, match = hit, "mpn"
        if part_id is None and row["ipn"]:
            hit = idx["parts_by_ipn"].get(row["ipn"].casefold())
            if hit is not None:
                part_id, match = hit["id"], "ipn"

        # assets are embedded in the row by read_export() (absolute paths);
        # foreign-CSV rows carry no assets at all.
        assets = {k: row[k] for k in ("datasheet", "image") if k in row}
        base = _row_base(row)
        pc, pc_notes = plan_compliance(row.get("compliance"))
        supplier_links, sl_notes = plan_supplier_links(row, idx)
        for sl in supplier_links:
            if not sl["exists"] and sl["company"] not in to_create_suppliers:
                to_create_suppliers.append(sl["company"])
        if part_id is not None:
            bom = {}
            if parent_revision is not None:
                rev_id, tag = latest_revision(cli, idx, part_id)
                bom = {"bom_child_revision": rev_id, "bom_child_revision_tag": tag}
                if rev_id is None:
                    notes_row.append(f"part {part_id} has no revision — "
                                     "cannot plan a BOM link for this row")
                else:
                    notes_row.append(f"BOM link → revision {rev_id} "
                                     f"({tag or 'untagged'}) — editable in the plan")
            if pc is not None:
                notes_row.append(f"compliance: {'+'.join(pc)} conform found — "
                                 "part already exists, not auto-set")
            notes_row += pc_notes
            # description/IPN enrichment — only for export rows carrying
            # specs (foreign-CSV rows keep the old behavior: no updates).
            updates = {}
            row_error = False
            if row.get("specs"):
                live = idx["parts_by_id"].get(part_id) or {}
                new_ipn = (row["ipn"] or generate_ipn(row, cfg)).strip()
                if not row["ipn"] and not (row.get("value") or
                                           row.get("description")).strip():
                    notes_row.append("no IPN derivable (no value/description) "
                                     "— IPN update skipped")
                elif new_ipn and live.get("ipn", "") != new_ipn:
                    # collision: the planned IPN is already used by another
                    # part — live (idx) or planned elsewhere in this run
                    owner_id = planned_ipns.get(new_ipn.casefold())
                    if owner_id is None:
                        live_owner = idx["parts_by_ipn"].get(new_ipn.casefold())
                        owner_id = (live_owner["id"] if live_owner
                                    else None)
                    if owner_id is not None and owner_id != part_id:
                        notes_row.append(
                            f"planned IPN {new_ipn!r} already used by part "
                            f"{owner_id} — row flagged as error, IPN update "
                            "skipped")
                        row_error = True
                    else:
                        updates["ipn"] = {"old": live.get("ipn") or "",
                                          "new": new_ipn}
                        notes_row.append(f"IPN: {updates['ipn']['old'] or '—'}"
                                         f" → {new_ipn}")
                        planned_ipns[new_ipn.casefold()] = part_id
                new_desc = build_description(row, kind_of(row))
                if new_desc and (live.get("description") or "") != new_desc:
                    updates["description"] = {"old": live.get("description") or "",
                                              "new": new_desc}
                    notes_row.append(f"description: "
                                     f"{updates['description']['old'] or '—'}"
                                     f" → {new_desc}")
            plan_rows.append({
                **base, "action": "skip", "match": match,
                "existing_part_id": part_id,
                **bom,
                # fields to migrate on apply (None when nothing changed)
                "updates": updates or None,
                "error": row_error,
                "supplier_links": supplier_links,
                "notes": [f"part already exists (matched by {match})"]
                          + notes_row + sl_notes,
            })
            continue

        # create path
        ipn = row["ipn"] or generate_ipn(row, cfg)
        # a generated IPN is only usable when there was a value/description to
        # derive it from; an empty source yields a prefix-only IPN ("ELP") which
        # the user must replace — flag the row instead of creating a junk IPN.
        if not row["ipn"] and not (row.get("value") or row.get("description")).strip():
            notes_row.append("no IPN derivable (no value/description) — row needs manual IPN")
        elif ipn.casefold() in idx["parts_by_ipn"]:
            notes_row.append(f"IPN {ipn!r} already used by part "
                             f"{idx['parts_by_ipn'][ipn.casefold()]['id']} "
                             f"but no MPN match — row flagged as error")
        bom = {}
        if parent_revision is not None:
            # created part → its auto-revision is created on apply; the link is
            # issued against it there. bom_child_revision stays null in the plan.
            bom = {"bom_child_revision": None, "bom_child_revision_tag": None}
            notes_row.append("BOM link → auto-revision (created on apply)")
        plan_rows.append({
            **base, "action": "create",
            "ipn": ipn,
            "description": build_description(row, kind_of(row)),
            "category": cat_name,
            "manufacturer": man_entry,
            "assets": {k: v for k, v in assets.items()
                       if os.path.isfile(v)},
            "assets_missing": [v for k, v in assets.items()
                               if not os.path.isfile(v)],
            # RoHS/REACH auto-conform targets for the new auto-revision
            # (None when no regulation resolved to an explicit conform)
            "compliance": pc,
            # supplier product-page links to attach to the MPN row on apply
            "supplier_links": supplier_links,
            **bom,
            "notes": notes_row + pc_notes + sl_notes,
            "error": any("needs manual IPN" in n or "already used by part" in n
                         for n in notes_row),
        })

    flagged = [r for r in plan_rows if r.get("error")]
    plan = {
        "generated": iso_now(),
        "project": project,
        "wiki_url": cfg["wiki_url"],
        "bom": None,  # source copy path, set by cmd_plan once known
        "parent_revision": parent_revision,
        "parent_revision_tag": parent_tag,
        "parent_ipn": parent_ipn,
        "datasheet_category": datasheet_category,
        "company_type": cfg.get("company_type", "MAN"),
        "create_categories": to_create_cats,
        "create_companies": to_create_companies,
        # supplier companies for the per-row supplier links (created with
        # company type SUP, not the manufacturer type)
        "create_suppliers": to_create_suppliers,
        "rows": plan_rows,
        "summary": {
            "total": len(plan_rows),
            "create": sum(1 for r in plan_rows if r["action"] == "create"),
            "skip_existing": sum(1 for r in plan_rows if r["action"] == "skip"),
            "skip_dnp": sum(1 for r in plan_rows if r["action"] == "skip-dnp"),
            "errors": len(flagged),
        },
    }
    return plan, idx


def _row_base(row):
    return {
        "csv_row": row["csv_row"],
        "references": row["references"],
        "value": row["value"],
        "quantity": row["quantity"],
        "mpn": row["mpn"],
        "ipn": row["ipn"] or None,
        "category": row["category"] or None,
        "manufacturer": row["manufacturer"] or None,
    }


def print_plan(plan, stem):
    s = plan["summary"]
    print(f"Import proposal — {plan['project']}")
    if plan.get("parent_revision") is not None:
        print(f"  parent revision: {plan.get('parent_ipn') or '?'} / "
              f"Rev. {plan.get('parent_revision_tag') or 'untagged'} "
              f"(id {plan['parent_revision']}) — rows are linked as BOM children")
    print(f"  rows: {s['total']} total | {s['create']} create | "
          f"{s['skip_existing']} already exist | {s['skip_dnp']} DNP | "
          f"{s['errors']} error(s)")
    if plan["create_companies"]:
        print(f"  new companies:   {', '.join(plan['create_companies'])}")
    if plan.get("create_suppliers"):
        print(f"  new supplier companies (type SUP): "
              f"{', '.join(plan['create_suppliers'])}")
    if plan["create_categories"]:
        print(f"  new categories:  {', '.join(plan['create_categories'])}")
    print()
    hdr = f"{'line':>4}  {'action':<13} {'IPN':<28} {'MPN':<24} {'cat':<16} {'mfr':<16} assets"
    print(hdr)
    print("-" * len(hdr))
    for r in plan["rows"]:
        if r["action"] == "skip-dnp":
            print(f"{r['csv_row']:>4}  {'skip-dnp':<13} {r['value'][:28]:<28} "
                  f"{r['mpn'][:24]:<24}")
            continue
        act = r["action"] + (" *" if r.get("error") else "")
        # skip rows with a planned IPN migration show the target IPN
        planned_ipn = (r.get("updates") or {}).get("ipn", {}).get("new")
        ipn = (planned_ipn or r.get("ipn") or "—")[:28]
        mfr = r["manufacturer"]
        if isinstance(mfr, dict):  # create rows carry the plan's mfr entry
            mfr = mfr.get("name") or "—"
        mfr = (mfr or "—")[:16]
        assets = []
        if r.get("assets", {}).get("datasheet"):
            assets.append("datasheet")
        if r.get("assets", {}).get("image"):
            assets.append("image")
        if r.get("assets_missing"):
            assets.append("MISSING:" + ",".join(
                os.path.basename(p) for p in r["assets_missing"]))
        pc = r.get("compliance")
        if isinstance(pc, dict):
            regs = [reg for reg in ("rohs", "reach")
                    if isinstance(pc.get(reg), dict)
                    and pc[reg].get("target") == "auto_conform"]
            if regs:
                assets.append("compliance:" + "+".join(regs))
        sl = r.get("supplier_links")
        if sl:
            assets.append("links:" + ",".join(s["provider"] for s in sl))
        print(f"{r['csv_row']:>4}  {act:<13} {ipn:<28} {r['mpn'][:24]:<24} "
              f"{(r.get('category') or '—')[:16]:<16} {mfr:<16} {' '.join(assets)}")
    for r in plan["rows"]:
        for n in r.get("notes", []):
            print(f"  note line {r['csv_row']}: {n}")
    print()
    print("Edit the plan file to modify rows (action → skip, ipn, category, …), "
          "then run:")
    print(f"  python3 plm_parts_import.py apply --source {stem}")


def _artifact_stem(filename, suffix, fallback_suffix=".csv"):
    """Stem of a named artifact: the filename without its recognized suffix."""
    if filename.endswith(suffix):
        return filename[:-len(suffix)]
    if filename.endswith(fallback_suffix):
        return filename[:-len(fallback_suffix)]
    return os.path.splitext(filename)[0]


def cmd_plan(args):
    project = resolve_project(args.project, hint=args.bom)
    cfg = load_config(project, args.config, args.kicad_config)
    if args.mapping:
        cfg["column_mapping"] = parse_mapping(args.mapping)
    if args.bom:
        bom = os.path.abspath(args.bom)
    else:
        stem = resolve_source(args.source, EXPORT_DIR, "-export.json", "export")
        bom = os.path.join(EXPORT_DIR, f"{stem}-export.json")
    if not os.path.isfile(bom):
        raise ContentError(f"BOM not found: {bom} (run plm-kicad-export first)")
    stem = _artifact_stem(os.path.basename(bom), "-export.json")
    is_export = bom.endswith(".json")

    if is_export:
        rows, notes = read_export(bom)
    else:  # foreign BOM CSV (no embedded assets)
        rows, notes = read_bom(bom, cfg)
    if not rows:
        raise ContentError(f"no usable rows in {bom}")

    cli = make_cli(cfg)  # raises EnvError on bad auth
    cli.status()  # probe: fail closed before planning

    # optional BOM parent: validate the revision before planning (a missing
    # revision id makes the CLI exit 3 → ContentError with its candidates)
    parent_revision, parent_tag, parent_ipn = None, None, None
    if args.parent_revision is not None:
        rev = cli.bom_node(args.parent_revision)
        if not isinstance(rev, dict) or rev.get("id") is None:
            raise ContentError(
                f"parent revision {args.parent_revision} not found "
                f"(check the id, or pick the revision in the PLM UI)")
        parent_revision = rev["id"]
        parent_tag = rev.get("revisionTag")
        parent_ipn = rev.get("part_ipn") or "?"

    plan, _ = build_plan(project, cfg, cli, rows, notes,
                         parent_revision=parent_revision,
                         parent_tag=parent_tag, parent_ipn=parent_ipn)
    for n in notes:
        print(f"note: {n}")

    outdir = IMPORT_DIR
    os.makedirs(outdir, exist_ok=True)
    # keep the source next to the plan so the plan is self-contained
    src_copy = os.path.join(outdir,
                            f"{stem}-source-export.json" if is_export
                            else f"{stem}-source-bom.csv")
    with open(bom, "r", encoding="utf-8-sig") as f:
        src = f.read()
    with open(src_copy, "w", encoding="utf-8") as f:
        f.write(src)
    plan["bom"] = src_copy
    plan_path = os.path.join(outdir, f"{stem}-import-plan.json")
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print_plan(plan, stem)
    print(f"\nplan written: {plan_path}")
    if plan["summary"]["errors"]:
        print("\nERROR: flagged rows above — fix the plan or the BOM, then "
              "re-run plan.")
        return 1
    return 0


# ----------------------------------------------------------------------------
# apply command
# ----------------------------------------------------------------------------

def apply_plan(plan, cfg, cli):
    # precondition re-check
    idx = fetch_indexes(cli)
    company_type = company_type_name(idx, plan.get("company_type", "MAN"))
    supplier_type = company_type_name(idx, cfg.get("supplier_company_type", "SUP"))
    datasheet_category = plan.get("datasheet_category", "Datasheet")

    # resolve / create shared entities
    def resolve_category(name):
        if not (name or "").strip():
            raise ContentError("plan row has no category")
        item = idx["categories"].get(name.casefold())
        if item:
            return item, False
        created = cli.create_category(name)
        idx["categories"][name.casefold()] = created
        return created, True

    def resolve_doc_category(name):
        item = idx["doc_categories"].get((name or "").casefold())
        if item:
            return item["id"], False
        created = cli.create_doc_category(name)
        idx["doc_categories"][name.casefold()] = created
        return created["id"], True

    def resolve_company(name):
        item = idx["companies"].get((name or "").casefold())
        if item:
            return item["id"], False
        created = cli.create_company(name, company_type)
        idx["companies"][name.casefold()] = created
        return created["id"], True

    def resolve_supplier_company(name):
        """As resolve_company, but for supplier link companies (type SUP)."""
        item = idx["companies"].get((name or "").casefold())
        if item:
            return item["id"], False
        created = cli.create_company(name, supplier_type)
        idx["companies"][name.casefold()] = created
        return created["id"], True

    resolve_doc_category(datasheet_category)
    for name in plan.get("create_categories", []):
        resolve_category(name)
    for name in plan.get("create_companies", []):
        resolve_company(name)
    for name in plan.get("create_suppliers", []):
        resolve_supplier_company(name)

    def attach_supplier_links(line, part, mpn_row, supplier_links,
                              mpn_error=None):
        """Best-effort attach of a row's supplier links to one MPN row
        (plm_manufacturer_part): dedupe check against the MPN row's sparts
        list, then `create spn`. Conflicts (supplier already assigned to the
        MPN row, SPN already used by the supplier) and other CLI errors are
        logged, never raised — the links are a convenience, never part of
        the import itself. → per-link result dicts (result JSON)."""
        results = []
        for sl in supplier_links:
            res = {"provider": sl.get("provider"),
                   "company": sl.get("company"), "spn": sl.get("spn"),
                   "url": sl.get("url"), "created": False, "note": None}
            if mpn_row is None:
                res["note"] = mpn_error or (
                    "no MPN row on the part (no matching manufacturer "
                    "assignment) — skipped")
            else:
                try:
                    sup_id, _ = resolve_supplier_company(sl["company"])
                    cat, ipn = part_path(idx, part["id"])
                    mpn_seg = mpn_row.get("mpn") or ""
                    existing = cli.mpn_spn_rows(cat, ipn, mpn_seg)
                    already = any(e.get("supplierId") == sup_id
                                  and (e.get("spn") or "").strip().casefold()
                                  == (sl.get("spn") or "").casefold()
                                  for e in existing)
                    if already:
                        res["note"] = "already exists (deduplicated)"
                    else:
                        cli.create_spn(cat, ipn, mpn_seg, sl["spn"],
                                       sl["company"], url=sl.get("url"))
                        res["created"] = True
                except (ContentError, EnvError) as e:
                    res["note"] = f"skipped: {e}"
            print(f"  line {line}: supplier link {sl.get('company') or '?'} "
                  f"(SPN {sl.get('spn')}): "
                  + ("created" if res["created"] else res["note"] or "?"))
            results.append(res)
        return results

    created, skipped, failed = [], [], []
    supplier_link_results = []
    for r in plan["rows"]:
        line = r["csv_row"]
        try:
            if r["action"] in ("skip", "skip-dnp"):
                # description/IPN migration (export rows with specs): the CLI
                # `set` does the full-payload merge internally (GET live +
                # merge + PUT), so only the changed field is passed. Desc
                # first — the path still carries the old IPN.
                if r.get("updates"):
                    part_id = r.get("existing_part_id")
                    live = idx["parts_by_id"].get(part_id)
                    if not isinstance(live, dict):
                        raise ContentError(f"line {line}: part {part_id} not "
                                           "found while applying updates")
                    upd = r["updates"]
                    new_ipn = (upd.get("ipn") or {}).get("new")
                    new_desc = (upd.get("description") or {}).get("new")
                    if not (new_ipn or live.get("ipn")):
                        raise ContentError(f"line {line}: no IPN available for "
                                           f"part {part_id}")
                    if upd.get("description"):
                        cli.set_part(*part_path(idx, part_id), "description",
                                     new_desc or "")
                    if upd.get("ipn"):
                        cli.set_part(*part_path(idx, part_id), "ipn", new_ipn)
                    for field in ("ipn", "description"):
                        if upd.get(field):
                            print(f"  line {line}: part {part_id} "
                                  f"{field}: {upd[field]['old'] or '—'} → "
                                  f"{upd[field]['new']}")
                    # refresh the local indexes so a later row can't plan
                    # into the IPN that was just migrated
                    if upd.get("ipn"):
                        idx["parts_by_ipn"].pop(upd["ipn"]["old"].casefold(),
                                                None)
                        idx["parts_by_ipn"][new_ipn.casefold()] = {
                            "id": part_id, "ipn": new_ipn}
                        live["ipn"] = new_ipn
                    if upd.get("description"):
                        live["description"] = new_desc or ""
                skipped.append(r)
                # supplier links attach to the part's existing MPN row
                # (best-effort; DNP rows carry none)
                sl = r.get("supplier_links") or []
                if sl:
                    part = idx["parts_by_id"].get(r.get("existing_part_id"))
                    mpn_row, mpn_err = None, None
                    try:
                        mpn_row = find_mpn_row(
                            cli, idx, r.get("existing_part_id"),
                            r.get("mpn"), r.get("manufacturer"))
                    except (ContentError, EnvError) as e:
                        mpn_err = str(e)
                    for res in attach_supplier_links(line, part, mpn_row, sl,
                                                     mpn_err):
                        supplier_link_results.append({"csv_row": line, **res})
                continue

            # precondition: IPN still free
            ipn = (r.get("ipn") or "").strip()
            if not ipn:
                raise ContentError(f"line {line}: plan row has no ipn")
            if ipn.casefold() in idx["parts_by_ipn"]:
                raise ContentError(f"line {line}: IPN {ipn!r} now exists "
                                   f"(part {idx['parts_by_ipn'][ipn.casefold()]['id']}) — "
                                   f"change the plan (action → skip) and re-apply")

            # part (create also creates the auto-revision "Rev. A")
            cat, cat_created = resolve_category(r.get("category"))
            cat_name = cat.get("name")
            part = cli.create_part(cat_name, ipn,
                                   r.get("description") or r.get("value", ""))
            part_id = part["id"]
            idx["parts_by_ipn"][ipn.casefold()] = part
            idx["parts_by_id"][part_id] = part

            # auto-revision (status 1)
            revs = cli.part_revs(cat_name, ipn)
            rev = next((v for v in revs if v.get("statusId") == 1), None)
            if rev is None:
                raise ContentError(f"line {line}: no active revision for new "
                                   f"part {part_id}")
            rev_id = rev["id"]

            # manufacturer + MPN link (create rows carry the plan's dict
            # entry; tolerate a plain name string for hand-edited plans —
            # same defensive handling as dry_run_plan)
            man_entry = r.get("manufacturer")
            man_name = (man_entry.get("name") if isinstance(man_entry, dict)
                        else man_entry) or ""
            mpn_row = None
            if man_name and r.get("mpn"):
                resolve_company(man_name)  # ensures the company exists
                mpn_row = cli.create_mpn(cat_name, ipn, r["mpn"], man_name)
                idx["mpn_index"][r["mpn"].casefold()] = part_id

            # supplier product-page links (best-effort, attach to the MPN
            # row just linked — a row without MPN is logged + skipped)
            sl = r.get("supplier_links") or []
            sl_results = attach_supplier_links(line, part, mpn_row, sl) if sl \
                else []
            for res in sl_results:
                supplier_link_results.append({"csv_row": line, **res})

            # assets
            doc_id = None
            ds = r.get("assets", {}).get("datasheet")
            if ds and os.path.isfile(ds):
                resp = cli.upload_document(rev_id, ds, datasheet_category)
                doc = resp[0] if isinstance(resp, list) and resp else resp
                doc_id = doc.get("id") if isinstance(doc, dict) else None
            logo = r.get("assets", {}).get("image")
            logo_ok = False
            if logo and os.path.isfile(logo):
                cli.set_logo(rev_id, logo)
                logo_ok = True

            # RoHS/REACH auto-conform: `set` the compliance target onto the
            # new auto-revision — but only for regulations whose *current*
            # stored status is still unknown (fresh parts always are; a
            # re-run against an existing part can never overwrite a manual
            # reviewed_conform / non_conform). `rev` above is the live revs
            # payload (carries rohsStatus/reachStatus).
            comp_applied, comp_skipped = [], []
            pc = r.get("compliance")
            if isinstance(pc, dict):
                targets = {}
                for reg in ("rohs", "reach"):
                    target = pc.get(reg)
                    if not (isinstance(target, dict)
                            and target.get("target") == "auto_conform"):
                        continue
                    current = (rev.get(reg + "Status") or "unknown").lower()
                    if current != "unknown":
                        comp_skipped.append(f"{reg} — manueller Status vorhanden "
                                            f"({current})")
                        continue
                    targets[reg] = target
                if targets:
                    for reg, target in targets.items():
                        cli.set_compliance(rev_id, reg, "auto_conform",
                                           target.get("comment") or "")
                    comp_applied = [reg for reg in ("rohs", "reach")
                                    if reg in targets]
            for s in comp_skipped:
                print(f"  line {line}: compliance: übersprungen ({s})")

            created.append({"csv_row": line, "ipn": ipn, "part_id": part_id,
                            "revision_id": rev_id, "mpn": r.get("mpn"),
                            "document_id": doc_id, "logo": logo_ok,
                            "compliance": comp_applied or None,
                            "compliance_skipped": comp_skipped or None,
                            "category_created": cat_created,
                            "supplier_links": sl_results or None})
        except (ContentError, EnvError) as e:
            failed.append({"csv_row": line, "error": str(e)})
            print(f"FAILED line {line}: {e}")
            print("Stopping — fix the cause, adjust the plan if needed, "
                  "and re-run apply (already-created rows are detected as "
                  "existing on the next pass).")
            break

    # BOM links — last step, only when a parent revision is planned and
    # nothing above failed. Upserts only (`assign`); rows are processed in
    # CSV order, created rows use their auto-revision, matched rows use the
    # plan's bom_child_revision. No delete — removing a link stays manual.
    parent_rev = plan.get("parent_revision")
    bom_links = 0
    if parent_rev is not None and not failed:
        rev_by_line = {c["csv_row"]: c["revision_id"] for c in created}
        for r in plan["rows"]:
            line = r["csv_row"]
            if r["action"] == "skip-dnp":
                continue  # DNP rows are never linked
            try:
                if r["action"] == "skip":
                    child_rev = r.get("bom_child_revision")
                    if child_rev is None:
                        raise ContentError(
                            f"line {line}: plan has no bom_child_revision "
                            f"for the BOM link (set it in the plan)")
                else:  # create
                    child_rev = rev_by_line.get(line)
                    if child_rev is None:
                        raise ContentError(
                            f"line {line}: no created revision available "
                            f"for the BOM link")
                cli.assign_bom(parent_rev, child_rev,
                               r.get("quantity") or 1,
                               r.get("references") or "")
                bom_links += 1
            except (ContentError, EnvError) as e:
                failed.append({"csv_row": line, "error": str(e)})
                print(f"FAILED line {line}: {e}")
                print("Stopping — fix the cause and re-run apply (BOM links "
                      "are upserts; already-linked rows converge).")
                break

    return created, skipped, failed, idx, bom_links, supplier_link_results


def dry_run_plan(plan, idx, cli):
    """Simulate apply_plan: CLI reads only (indexes + per-row MPN rows
    for supplier links), no writes at all.

    Prints the per-row "would-…" report (incl. the planned BOM links and
    supplier links) and returns (would_create, would_skip, would_fail) —
    lists of csv_row numbers. A row counted as would-fail is not counted in
    the other two."""
    parent_rev = plan.get("parent_revision")
    parent_tag = plan.get("parent_revision_tag")
    parent_ipn = plan.get("parent_ipn") or "?"
    would_create, would_skip, would_fail = [], [], []
    for r in plan["rows"]:
        line = r["csv_row"]
        if r["action"] == "skip-dnp":
            print(f"  line {line:>4}: would skip (DNP)")
            would_skip.append(line)
            continue
        if r["action"] == "skip":
            print(f"  line {line:>4}: would skip (exists: part "
                  f"{r.get('existing_part_id')}, matched by {r.get('match')})")
            for field in ("ipn", "description"):
                upd = (r.get("updates") or {}).get(field)
                if upd:
                    print(f"  line {line:>4}: would update {field}: "
                          f"{upd['old'] or '—'} → {upd['new']}")
            would_skip.append(line)
            sl = r.get("supplier_links") or []
            if sl:
                mpn_row, mpn_err = None, None
                try:
                    mpn_row = find_mpn_row(
                        cli, idx, r.get("existing_part_id"), r.get("mpn"),
                        r.get("manufacturer"))
                except (ContentError, EnvError) as e:
                    mpn_err = str(e)
                if mpn_err:
                    print(f"  line {line:>4}: would not attach supplier "
                          f"links — {mpn_err}")
                elif mpn_row is None:
                    print(f"  line {line:>4}: would skip supplier links — "
                          f"no MPN row on part {r.get('existing_part_id')}")
                else:
                    for s in sl:
                        print(f"  line {line:>4}: would attach supplier link "
                              f"{s['company']} (SPN {s['spn']}) to MPN row "
                              f"{mpn_row['id']}"
                              + ("" if s.get("url") else " (no URL)"))
        else:  # create
            ipn = (r.get("ipn") or "").strip()
            if not ipn:
                print(f"  line {line:>4}: WOULD FAIL — plan row has no ipn")
                would_fail.append(line)
                continue
            if ipn.casefold() in idx["parts_by_ipn"]:
                print(f"  line {line:>4}: WOULD FAIL — IPN {ipn!r} now exists "
                      f"(part {idx['parts_by_ipn'][ipn.casefold()]['id']}) — "
                      f"change the plan (action → skip) and re-apply")
                would_fail.append(line)
                continue
            cat = r.get("category") or "—"
            if cat.casefold() not in idx["categories"]:
                cat += " [new]"
            man_entry = r.get("manufacturer")
            if isinstance(man_entry, dict):  # create rows carry the mfr entry
                man = man_entry.get("name") or "—"
                if not man_entry.get("exists"):
                    man += " [new]"
            else:
                man = man_entry or "—"
            ds = r.get("assets", {}).get("datasheet")
            img = r.get("assets", {}).get("image")
            ds_ok = bool(ds) and os.path.isfile(ds)
            img_ok = bool(img) and os.path.isfile(img)
            print(f"  line {line:>4}: would create part {ipn} "
                  f"(category {cat}, mfr {man} + MPN {r.get('mpn') or '—'}, "
                  f"assets: datasheet {'✓' if ds_ok else '✗'}, "
                  f"image {'✓' if img_ok else '✗'}) + auto-revision")
            pc = r.get("compliance")
            if isinstance(pc, dict):
                regs = [reg for reg in ("rohs", "reach")
                        if isinstance(pc.get(reg), dict)
                        and pc[reg].get("target") == "auto_conform"]
                if regs:
                    print(f"  line {line:>4}: would set compliance "
                          f"({'/'.join(regs)}) → auto_conform on the "
                          f"auto-revision (skipped at apply when a manual "
                          f"status is present)")
            for s in r.get("supplier_links") or []:
                extra = "" if s.get("exists") else " [new supplier company]"
                print(f"  line {line:>4}: would create supplier link "
                      f"{s['company']} (SPN {s['spn']}){extra}"
                      + ("" if s.get("url") else " (no URL — fill in later)"))
            would_create.append(line)
        # planned BOM link for this row (create → auto-revision, matched →
        # the plan's bom_child_revision)
        if parent_rev is not None:
            if r["action"] == "skip":
                child_rev = r.get("bom_child_revision")
                child_tag = r.get("bom_child_revision_tag")
                if child_rev is None:
                    print(f"  line {line:>4}: WOULD FAIL — no bom_child_"
                          f"revision planned for the BOM link")
                    if line in would_skip:
                        would_skip.remove(line)
                    would_fail.append(line)
                    continue
                child = f"revision {child_rev} ({child_tag or 'untagged'})"
            else:
                child = "auto-revision (created on apply)"
            print(f"  line {line:>4}: would link BOM: parent {parent_rev} "
                  f"({parent_ipn} / {parent_tag or 'untagged'}), "
                  f"child {child}, qty {r.get('quantity') or 1}, "
                  f"designators {r.get('references') or ''!r}")
    print()
    print(f"would create {len(would_create)}, would skip {len(would_skip)}, "
          f"would fail {len(would_fail)} — dry-run made no changes")
    return would_create, would_skip, would_fail


def cmd_apply(args):
    project = resolve_project(args.project, hint=args.plan)
    cfg = load_config(project, args.config, args.kicad_config)
    if args.plan:
        plan_path = os.path.abspath(args.plan)
    else:
        stem = resolve_source(args.source, IMPORT_DIR, "-import-plan.json",
                              "import plan")
        plan_path = os.path.join(IMPORT_DIR, f"{stem}-import-plan.json")
    if not os.path.isfile(plan_path):
        raise ContentError(f"plan not found: {plan_path} (run plan first)")
    stem = _artifact_stem(os.path.basename(plan_path), "-import-plan.json",
                          fallback_suffix=".json")
    with open(plan_path, "r", encoding="utf-8") as f:
        plan = json.load(f)
    flagged = [r for r in plan.get("rows", []) if r.get("error")]
    if flagged:
        raise ContentError(f"plan has {len(flagged)} flagged row(s) "
                           f"(lines {', '.join(str(r['csv_row']) for r in flagged)}) — "
                           f"fix them in the plan first")

    cli = make_cli(cfg)
    cli.status()

    if args.dry_run:
        # simulation only: CLI reads + report, nothing written (no result file)
        idx = fetch_indexes(cli)
        print(f"Dry-run — {plan['project']} (plan: {os.path.basename(plan_path)})")
        created, skipped, failed = dry_run_plan(plan, idx, cli)
        return 1 if failed else 0

    (created, skipped, failed, idx, bom_links,
     supplier_links) = apply_plan(plan, cfg, cli)

    result = {
        "applied": iso_now(),
        "plan": plan_path,
        "created": created,
        "skipped": [r["csv_row"] for r in skipped],
        "failed": failed,
        "bom_links": bom_links,
        "supplier_links": supplier_links,
    }
    outdir = IMPORT_DIR
    os.makedirs(outdir, exist_ok=True)
    result_path = os.path.join(outdir, f"{stem}-import-result.json")
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
        f.write("\n")

    n_updates = sum(1 for r in skipped if r.get("updates"))
    print()
    print(f"Applied: {len(created)} part(s) created, "
          f"{len(skipped)} skipped ({n_updates} with description/IPN "
          f"updates), {len(failed)} failed")
    if plan.get("parent_revision") is not None:
        print(f"BOM links: {bom_links} linked into parent revision "
              f"{plan['parent_revision']} ({plan.get('parent_ipn') or '?'} / "
              f"Rev. {plan.get('parent_revision_tag') or 'untagged'})")
    for c in created:
        bits = [f"part {c['part_id']} rev {c['revision_id']} ({c['ipn']})"]
        if c.get("mpn"):
            bits.append(f"mpn {c['mpn']}")
        if c.get("document_id"):
            bits.append(f"document {c['document_id']}")
        if c.get("logo"):
            bits.append("logo")
        if c.get("compliance"):
            bits.append("compliance " + "/".join(c["compliance"]))
        if c.get("compliance_skipped"):
            bits.append("compliance skipped: "
                        + ", ".join(c["compliance_skipped"]))
        print(f"  line {c['csv_row']}: " + ", ".join(bits))
    if supplier_links:
        ok = sum(1 for s in supplier_links if s.get("created"))
        print(f"supplier links: {ok}/{len(supplier_links)} created "
              f"(the rest deduplicated or skipped — see result file)")
    print(f"result: {result_path}")
    return 1 if failed else 0


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Canonical PLM BOM → PLM via the plm CLI (see SKILL.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project",
                        help="PCB project dir (contains .kicad_pro / *.kicad_pro)")
    common.add_argument("--config", help="global config path override "
                                         "(default <plugin>/build/plm-config.json)")
    common.add_argument("--kicad-config",
                        help="per-project KiCad config override (default "
                             "<plugin>/build/<projekt>/kicad-config.json, optional)")
    common.add_argument("--source", help="source stem (e.g. the schematic file "
                                         "name without .kicad_sch; default: the "
                                         "only export/plan in the build dir)")

    p_plan = sub.add_parser("plan", parents=[common],
                            help="build the import proposal (no writes)")
    p_plan.add_argument("--bom", help="BOM file (default <plugin>/build/"
                                      "plm-kicad-export/<source>-export.json; a "
                                       "foreign CSV works with --mapping)")
    p_plan.add_argument("--mapping",
                        help="foreign CSV column mapping: 'mpn=PartNumber,…'")

    p_plan.add_argument("--parent-revision", type=int, metavar="REV",
                        help="link all created/matched (non-DNP) rows into this "
                             "part-revision as BOM children (quantity + "
                             "designators=references; PUTs issued on apply, "
                             "child revisions planned per row)")

    p_apply = sub.add_parser("apply", parents=[common],
                             help="execute the (possibly edited) plan")
    p_apply.add_argument("--plan",
                         help="plan file (default <plugin>/build/plm-parts-import/"
                              "<source>-import-plan.json)")

    p_apply.add_argument("--dry-run", action="store_true",
                         help="simulate the apply (GETs only: no writes, no "
                              "result file) and report what would happen; "
                              "exit 1 if any row would fail")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            return cmd_plan(args)
        return cmd_apply(args)
    except EnvError as e:
        print(f"ENV ERROR: {e}")
        return 2
    except ContentError as e:
        print(f"ERROR: {e}")
        return 1
    except KeyboardInterrupt:
        print("interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
