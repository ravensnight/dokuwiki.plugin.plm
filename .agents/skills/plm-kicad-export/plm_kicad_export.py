#!/usr/bin/env python3
"""plm_kicad_export.py — KiCad *.kicad_sch → PLM export (skill: plm-kicad-export).

Step 1 of the two-step PLM PCB workflow.
Reads one or more KiCad schematic files, aggregates component instances into a
single export file <plm-plugin>/build/plm-kicad-export/<stem>-export.json (flat, named
after the source schematic file — multiple schematics never overwrite each other;
the KiCad project dir itself is never written to), optionally fetches per-part
datasheets and images (first the row's own `Datasheet` symbol property URL, then
the distributor providers Mouser, Farnell, Reichelt, Völkner — best effort, a
fetch failure never fails the export) into shared, MPN-named datasheets/ and
images/ sub-dirs, and embeds the asset references into the per-row entries of
the JSON (full BOM rows + assets in one file).

The row entries are written in the canonical PLM BOM format (the row dicts
of plm-parts-import) so the artifact can be imported without any field
mapping: `csv_row, references, value, description, mpn, ipn, manufacturer,
quantity, dnp, category, extra` plus `datasheet`/`image` as relative file
paths and `datasheet_url`/`image_url` as provenance (import-ignored).

Each row additionally carries a `compliance` object with the RoHS/REACH
findings per regulation — provider structured fields first (Mouser
ROHSStatus/REACH-SVHC, Farnell rohsStatusCode/SVHC attribute), then the
downloaded datasheet PDF classified via pdftotext, then scraped product
pages (low confidence) — plus a top-level `compliance_notes` list of
everything found but NOT auto-settable (non-conform, bare mentions,
pdftotext failures) for manual review. Only signal "conform" is auto-set
by the import, and only when the PLM revision status is still "unknown".

Step 2 (the plm-parts-import skill) reads the export JSON and imports everything into
the PLM through the plm CLI.

Python 3 standard library only. Never touches the PLM database or the media folder.
This skill itself talks to the PLM only through the plm CLI (tools/plm-cli,
driven as a subprocess) — and only for the two read-only checks in `init`
(auth probe + category list); the export itself is offline.

Exit codes:
  0  success (per-row fetch warnings are OK)
  1  parse/content error (bad s-expr, group collision, no instances, …)
  2  environment error (config missing, wiki unreachable, auth failed, bad input)
"""

import argparse
import copy
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

# ----------------------------------------------------------------------------
# Constants & defaults
# ----------------------------------------------------------------------------

SUPPORTED_VERSIONS = {20221018, 20240101, 20250114, 20260306}  # KiCad 7, 8, 9.0, 2026 dev
STD_PROPS = {"reference", "value", "footprint", "dnp"}
# MPN values that are placeholders, not part numbers (treated as missing).
MPN_SENTINELS = {"dnp", "n/a", "na", "tbd", "none", "-"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "svg", "bmp"}
USER_AGENT = "plm-kicad-export/1.0 (Python stdlib urllib)"

# www.mouser.com sits behind Akamai Bot Manager, which rejects requests with
# an incomplete header fingerprint (13.895-byte "Access to this page has been
# denied" HTML page instead of the file). A coherent Chrome header profile
# passes the edge check for direct file downloads (datasheets / images);
# product pages are still hard-denied (403), so no scraping fallback exists.
# Verified 2026-12-13 against live datasheet and image URLs.
_MOUSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
MOUSER_HEADERS_DOC = {
    "User-Agent": _MOUSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
              "image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "sec-ch-ua": '"Not/A)Brand";v="8", "Chromium";v="126", "Google Chrome";v="126"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}
MOUSER_HEADERS_IMG = {
    "User-Agent": _MOUSER_UA,
    "Accept": "image/avif,image/webp,image/png,image/svg+xml,image/*;q=0.8,"
              "*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
    "Sec-Fetch-Dest": "image",
    "Sec-Fetch-Mode": "no-cors",
    "Sec-Fetch-Site": "same-origin",
    "Referer": "https://www.mouser.com/",
    "sec-ch-ua": '"Not/A)Brand";v="8", "Chromium";v="126", "Google Chrome";v="126"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}

# Build layout: all artifacts live in the PLM plugin's build/ dir (never in the
# KiCad project dir). Exports are flat, named after the source schematic:
# <plugin>/build/plm-kicad-export/<stem>-export.json (full BOM rows + per-row
# datasheet/image references), with shared MPN-named datasheets/ and images/
# sub-dirs. Config: the global <plugin>/build/ plm-config.json (wiki/PLM-related,
# required) plus an optional per-project <plugin>/build/<projekt>/kicad-config.json
# (KiCad-specific field mappings).
PLUGIN_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "..", "..", ".."))
BUILD_DIR = os.path.join(PLUGIN_DIR, "build")
EXPORT_DIR = os.path.join(BUILD_DIR, "plm-kicad-export")
CONFIG_PATH = os.path.join(BUILD_DIR, "plm-config.json")
BUILD_SUBDIRS = ("plm-kicad-export", "plm-parts-import")

# Config split: wiki/PLM-related fields live in the global file, KiCad-specific
# fields (field names, foreign-BOM column mapping) in the per-project file.
GLOBAL_CONFIG_KEYS = ("wiki_url", "auth_file", "plm_cli", "default_category",
                      "datasheet_category", "company_type", "naming", "providers")
KICAD_CONFIG_KEYS = ("field_mapping", "column_mapping")


def project_kicad_config_path(project):
    """<plugin>/build/<projektordner>/kicad-config.json (optional, per project)."""
    name = os.path.basename(os.path.abspath(project).rstrip(os.sep))
    if name in BUILD_SUBDIRS:
        raise EnvError(f"project dir name {name!r} collides with the build "
                       f"sub-dir {name!r}")
    return os.path.join(BUILD_DIR, name, "kicad-config.json")

# Full default configuration (merge base). What actually gets written to disk:
#   global file    build/plm-config.json           → GLOBAL_CONFIG_KEYS
#   per-project    build/<projekt>/kicad-config.json → KICAD_CONFIG_KEYS
DEFAULT_CONFIG = {
    "wiki_url": "",
    "auth_file": "~/.config/dokuwiki/plm/credentials",
    # plm CLI location (default: <plugin>/tools/plm-cli, same repo) — used by
    # the two read-only PLM checks in `init` (auth probe + category list)
    "plm_cli": "",
    "default_category": "",
    "datasheet_category": "Datasheet",
    "company_type": "MAN",
    # KiCad symbol property name (casefolded) → canonical BOM field.
    # Everything not mapped here lands verbatim in the free-form `extra` field.
    "field_mapping": {"mpn": "mpn", "manufacturer": "manufacturer", "category": "category"},
    # Canonical-field → CSV-column map, used by plm-parts-import for foreign BOM CSVs.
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
    "providers": {
        "order": ["mouser", "farnell", "reichelt", "voelkner"],
        "keys": {"mouser": "", "farnell": ""},
        # No public API: config-based URL templates, best-effort page extraction.
        "urls": {"reichelt": "", "voelkner": ""},
        "delay": 1.0,
    },
}


class ExportError(Exception):
    """Parse/content error → exit 1."""


class EnvError(Exception):
    """Environment error (config/auth/wiki/input) → exit 2."""


class SkipProvider(Exception):
    """Provider unusable for this row (no key / no template / no hit)."""


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------

def collapse(text):
    return re.sub(r"\s+", " ", text or "").strip()


def slugify(text):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", text or "").strip("-")
    return s or "part"


def iso_now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def row_label(row):
    """Display label for a BOM row: MPN, else short description, value or
    references. The fetcher prefixes every note with '<label>: ' and the
    per-part summary groups on it — both must use this one function."""
    return row["mpn"] or row["description"][:24] \
        or row["value"][:24] or row["references"][:24]


def http_request(method, url, headers=None, data=None, timeout=20):
    """Returns (status, body_bytes). Network-level failures raise EnvError."""
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", USER_AGENT)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except urllib.error.URLError as e:
        raise EnvError(f"cannot reach {url}: {e.reason}")
    except OSError as e:  # includes read TimeoutError — not wrapped in URLError
        raise EnvError(f"cannot reach {url}: {e}")


def http_get(url, headers=None, timeout=20):
    return http_request("GET", url, headers=headers, timeout=timeout)


def http_post_json(url, payload, timeout=20):
    data = json.dumps(payload).encode("utf-8")
    return http_request("POST", url, headers={"Content-Type": "application/json"},
                        data=data, timeout=timeout)


def normalize_url(url, base):
    u = (url or "").strip()
    if not u:
        return None
    if u.startswith("http://") or u.startswith("https://"):
        return u
    if u.startswith("/"):
        return base.rstrip("/") + u
    return base.rstrip("/") + "/" + u


def _is_project_dir(d):
    """True if `d` holds a bare .kicad_pro or a named <project>.kicad_pro."""
    if not os.path.isdir(d):
        return False
    try:
        return any(name.endswith(".kicad_pro") for name in os.listdir(d))
    except OSError:
        return False


def find_project_dir(start):
    """Walk up from `start` until a KiCad project directory is found."""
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
                       "walking up from the input — pass --project DIR")
    return p


def load_config(project, override=None, kicad_override=None):
    """Merge: defaults < global config (required) < per-project KiCad config
    (optional, missing file → defaults)."""
    path = os.path.abspath(override) if override else CONFIG_PATH
    if not os.path.isfile(path):
        raise EnvError(f"no config at {path} — run first: python3 plm_kicad_export.py init")
    with open(path, "r", encoding="utf-8") as f:
        gcfg = json.load(f)
    if not isinstance(gcfg, dict) or not gcfg.get("wiki_url"):
        raise EnvError(f"config {path} is incomplete (wiki_url missing)")
    cfg = {**copy.deepcopy(DEFAULT_CONFIG), **gcfg}
    kpath = os.path.abspath(kicad_override) if kicad_override \
        else project_kicad_config_path(project)
    if os.path.isfile(kpath):
        with open(kpath, "r", encoding="utf-8") as f:
            kcfg = json.load(f)
        if not isinstance(kcfg, dict):
            raise EnvError(f"config {kpath} is not a JSON object")
        cfg = {**cfg, **kcfg}
    return cfg


# ----------------------------------------------------------------------------
# Strict S-expression parser
# ----------------------------------------------------------------------------

class _Tokenizer:
    def __init__(self, text):
        self.text = text
        self.pos = 0
        self.n = len(text)

    def error(self, msg):
        line = self.text.count("\n", 0, self.pos) + 1
        raise ExportError(f"s-expr parse error at line {line}: {msg}")

    def tokens(self):
        text, n = self.text, self.n
        while self.pos < n:
            c = text[self.pos]
            if c in " \t\r\n":
                self.pos += 1
            elif c == ";":  # comment to end of line
                while self.pos < n and text[self.pos] != "\n":
                    self.pos += 1
            elif c == "(":
                self.pos += 1
                yield "("
            elif c == ")":
                self.pos += 1
                yield ")"
            elif c == '"':
                self.pos += 1
                buf = []
                closed = False
                while self.pos < n:
                    ch = text[self.pos]
                    if ch == "\\":
                        if self.pos + 1 >= n:
                            self.error("dangling backslash in quoted string")
                        esc = text[self.pos + 1]
                        buf.append({"n": "\n", "t": "\t", "r": "\r",
                                    '"': '"', "\\": "\\"}.get(esc, esc))
                        self.pos += 2
                    elif ch == '"':
                        self.pos += 1
                        closed = True
                        break
                    else:
                        buf.append(ch)
                        self.pos += 1
                if not closed:
                    self.error("unterminated quoted string")
                s = "".join(buf)
                # KiCad escapes XML-style inside quoted strings (not backslash)
                for ent, ch in (("&quot;", '"'), ("&lt;", "<"), ("&gt;", ">"),
                                ("&amp;", "&")):
                    s = s.replace(ent, ch)
                yield s
            else:
                buf = []
                while self.pos < n and text[self.pos] not in " \t\r\n()\";":
                    buf.append(text[self.pos])
                    self.pos += 1
                if not buf:
                    self.error(f"unexpected character {c!r}")
                yield "".join(buf)


def s_expr_parse(text):
    """Parse s-expr text → nested list tree (atoms are str)."""
    toks = list(_Tokenizer(text).tokens())
    pos = [0]

    def value():
        if pos[0] >= len(toks):
            raise ExportError("unexpected end of file inside expression")
        t = toks[pos[0]]
        pos[0] += 1
        if t == "(":
            items = []
            while True:
                if pos[0] >= len(toks):
                    raise ExportError("unterminated expression (missing ')')")
                if toks[pos[0]] == ")":
                    pos[0] += 1
                    return items
                items.append(value())
        if t == ")":
            raise ExportError("unexpected ')'")
        return t

    root = []
    while pos[0] < len(toks):
        root.append(value())
    return root


# ----------------------------------------------------------------------------
# Schematic parsing
# ----------------------------------------------------------------------------

# KiCad ≥ 6 embeds the complete definition of every symbol used in the
# schematic itself (the (lib_symbols …) section). Instance nodes carry only
# overrides: the reference designator lives in the nested (instances …)
# block, and Value / Datasheet / custom fields come from the embedded
# library definition unless overridden on the instance.


def _attr(node, name):
    """Top-level attribute of a node: (node (name value …)) → value or None."""
    for item in node:
        if isinstance(item, list) and item and item[0] == name:
            return item[1] if len(item) > 1 else ""
    return None


def _first_string(node):
    """First direct string *child* (the lib_id of a symbol definition), else None.
    Skips node[0] — the head itself is also a string and must not count."""
    for item in node[1:]:
        if isinstance(item, str):
            return item
    return None


def _properties(node):
    """All direct (property "Name" "Value" …) / (custom_property …) children
    → {name: value} (first occurrence wins)."""
    props = {}
    for item in node:
        if isinstance(item, list) and item and \
                item[0] in ("property", "custom_property") and len(item) >= 3:
            name, val = item[1], item[2]
            if name not in props:
                props[name] = val
    return props


def _collect_refs(node):
    """Depth-first: all (reference "R1") values anywhere below node, in order.

    One symbol instance node may carry several (project …) entries (hierarchical
    designs) — each contributes its own reference."""
    out = []

    def walk(n):
        for it in n:
            if isinstance(it, list):
                if it and it[0] == "reference" and len(it) >= 2:
                    out.append(it[1])
                else:
                    walk(it)

    walk(node)
    return out


def parse_schematic(path):
    """→ (version, instances, warnings).

    instance = {ref, value, description, dnp, props} where props is the
    merged property set: embedded library definition + instance overrides."""
    with open(path, "r", encoding="utf-8-sig") as f:
        text = f.read()
    root = s_expr_parse(text)
    sch = None
    for item in root:
        if isinstance(item, list) and item and item[0] == "kicad_sch":
            sch = item
            break
    if sch is None:
        raise ExportError(f"{path}: no (kicad_sch …) root node")
    ver = _attr(sch, "version")
    if ver is None:
        raise ExportError(f"{path}: missing (version …) header")
    try:
        version = int(ver)
    except ValueError:
        raise ExportError(f"{path}: invalid version {ver!r}")

    warnings = []
    if version not in SUPPORTED_VERSIONS:
        warnings.append(f"{path}: schematic version {version} is not in the "
                        f"known set {sorted(SUPPORTED_VERSIONS)} — parsing "
                        f"anyway (best effort)")

    # embedded library definitions
    lib_props = {}
    for item in sch:
        if isinstance(item, list) and item and item[0] == "lib_symbols":
            for sym in item[1:]:
                if not (isinstance(sym, list) and sym and sym[0] == "symbol"):
                    continue
                lib_id = _first_string(sym) or _attr(sym, "lib_id") or ""
                if lib_id and lib_id not in lib_props:
                    lib_props[lib_id] = _properties(sym)
            break

    instances = []
    power_refs = []
    for item in sch:  # only direct children: nested (symbol …) are shape/pins
        if not (isinstance(item, list) and item and item[0] == "symbol"):
            continue
        lib_id = _first_string(item) or _attr(item, "lib_id") or ""
        base = dict(lib_props.get(lib_id, {}))
        if lib_id and lib_id not in lib_props:
            warnings.append(f"{path}: {lib_id or '?'} not found in the embedded "
                            f"lib_symbols — instance overrides only")
        base.update(_properties(item))  # instance overrides win

        refs = []
        for sub in item:
            if isinstance(sub, list) and sub and sub[0] == "instances":
                refs = _collect_refs(sub)
                break
        if not refs:
            warnings.append(f"{path}: symbol {lib_id or '?'} without reference "
                            f"skipped")
            continue
        value = (base.get("Value") or "").strip()
        description = (base.get("Description") or "").strip()
        dnp = _attr(item, "dnp") == "yes" or \
            (base.get("DNP", "") or "").strip().casefold() in ("yes", "true", "1")
        if _attr(item, "in_bom") == "no":
            warnings.append(f"{path}: {', '.join(refs)} has (in_bom no) — "
                            f"excluded from BOM")
            continue
        for ref in refs:
            ref = (ref or "").strip()
            if not ref:
                continue
            if ref.startswith("#"):
                # KiCad-generated power symbol (e.g. #PWR01) — never a part.
                power_refs.append(ref)
                continue
            instances.append({"ref": ref, "value": value,
                              "description": description, "dnp": dnp,
                              "lib_id": lib_id,
                              "props": dict(base)})
    if power_refs:
        warnings.append(f"{path}: excluded {len(power_refs)} power symbol(s) "
                        f"(#refs) from the BOM")
    return version, instances, warnings


# ----------------------------------------------------------------------------
# Aggregation
# ----------------------------------------------------------------------------

def aggregate(instances, field_mapping):
    """Group instances → canonical rows.

    → (rows, errors, warnings). Grouping key: casefolded MPN when present, else
    casefolded value. MPN placeholder values (DNP, N/A, …) are treated as
    missing. A value-text mismatch inside the same group is notation drift —
    a warning (first value wins), not an error. The `description` column
    carries the symbol's Description property (first non-empty wins, mismatch
    → warning); empty when no instance in the group has one.
    """
    fm = {str(k).casefold(): v for k, v in (field_mapping or {}).items()}
    groups = {}
    errors = []
    warnings = []
    sentinel = {}

    for inst in instances:
        mpn = manufacturer = category = ""
        extra = {}
        for name, val in inst["props"].items():
            if val is None or val == "":
                continue
            target = fm.get(name.casefold())
            if target == "mpn":
                mpn = val.strip()
                if mpn.casefold() in MPN_SENTINELS:
                    sentinel.setdefault(val, []).append(inst["ref"])
                    mpn = ""
            elif target == "manufacturer":
                manufacturer = val.strip()
            elif target == "category":
                category = val.strip()
            else:
                extra[name] = val
        key = ("m", mpn.casefold()) if mpn else ("v", inst["value"].casefold())
        g = groups.get(key)
        if g is None:
            groups[key] = g = {
                "value": inst["value"], "description": inst["description"],
                "lib_id": inst["lib_id"],
                "mpn": mpn, "manufacturer": manufacturer,
                "category": category, "refs": [], "qty": 0,
                "dnp_count": 0, "extra": dict(extra),
            }
        else:
            if g["value"].casefold() != inst["value"].casefold():
                warnings.append(
                    f"{inst['ref']}: value {inst['value']!r} differs from "
                    f"{g['value']!r} in the same group (MPN {g['mpn'] or '—'}) — "
                    f"keeping {g['value']!r}")
            if not g["description"] and inst["description"]:
                g["description"] = inst["description"]
            elif g["description"] and inst["description"] and \
                    g["description"].casefold() != inst["description"].casefold():
                warnings.append(
                    f"{inst['ref']}: description {inst['description']!r} differs "
                    f"from {g['description']!r} in the same group (MPN "
                    f"{g['mpn'] or '—'}) — keeping {g['description']!r}")
            if not g["lib_id"] and inst["lib_id"]:
                g["lib_id"] = inst["lib_id"]
            elif g["lib_id"] and inst["lib_id"] and \
                    g["lib_id"].casefold() != inst["lib_id"].casefold():
                warnings.append(
                    f"{inst['ref']}: lib_id {inst['lib_id']!r} differs from "
                    f"{g['lib_id']!r} in the same group (MPN {g['mpn'] or '—'}) — "
                    f"keeping {g['lib_id']!r}")
            for field in ("manufacturer", "category"):
                if not g[field] and locals()[field]:
                    g[field] = locals()[field]
                elif g[field] and locals()[field] and \
                     g[field].casefold() != locals()[field].casefold():
                    warnings.append(f"{inst['ref']}: {field} {locals()[field]!r} "
                                    f"differs from {g[field]!r} in the same group — "
                                    f"keeping {g[field]!r}")
            for name, val in extra.items():
                if name not in g["extra"]:
                    g["extra"][name] = val
        g["refs"].append(inst["ref"])
        g["qty"] += 1
        if inst["dnp"]:
            g["dnp_count"] += 1

    for val, refs in sorted(sentinel.items()):
        warnings.append(f"{', '.join(refs)}: MPN {val!r} is a placeholder — "
                        f"treated as missing (grouped by value)")

    rows = []
    for g in groups.values():
        if g["dnp_count"] == g["qty"]:
            dnp = "Y"
        elif g["dnp_count"] > 0:
            dnp = "N"
            warnings.append(f"{', '.join(g['refs'][:5])}: {g['dnp_count']} of "
                            f"{g['qty']} instances are DNP — exported as in-use")
        else:
            dnp = "N"
        rows.append({
            "references": ", ".join(g["refs"]),
            "value": g["value"],
            "description": collapse(g["description"]),
            "lib_id": g["lib_id"],
            "mpn": g["mpn"],
            "manufacturer": g["manufacturer"],
            "quantity": g["qty"],
            "dnp": dnp,
            "category": g["category"],
            "extra": g["extra"],
        })
    return rows, errors, warnings


# ----------------------------------------------------------------------------
# Footprint parsing + symbol polarity (specs for the import skill)
# ----------------------------------------------------------------------------

# Package base names like SOD-123, TQFP-32, SOIC-8, TO-220, BGA, QFN-48.
_PKG_BASE_RE = re.compile(r"^[A-Z]{2,6}(-?\d+)?$")
# Standalone 4–5 digit SMD size codes (0805, 0603, 2010, 5127, 01005, …).
_SMD_SIZE_RE = re.compile(r"(?<![\d.])(\d{4,5})(?![\d.])")


def parse_footprint(fp):
    """Footprint name (``Library:Name``) →
    ``{"size", "metric", "package", "package_token"}``.

    - ``size``/``metric``: SMD size codes (``R_0805_2012Metric_Pad…`` →
      size ``0805``, metric ``2012``).
    - ``package``: human-readable package name (``SOD-123``,
      ``TQFP-32 (7×7 mm, P0.8 mm)``, ``0805 (2012 Metric)``).
    - ``package_token``: IPN-safe form (``SOD123``, ``TQFP32``, ``0805``).

    Custom footprints (e.g. ``Kailh:SW_Hotswap_Kailh_MX_1.00u``) yield
    package/token ``None`` — never guessed."""
    name = (fp or "").strip().split(":")[-1]
    out = {"size": None, "metric": None, "package": None, "package_token": None}
    if not name:
        return out
    mm = re.search(r"(\d{3,4})\s*Metric", name, re.I)
    if mm:
        out["metric"] = mm.group(1)
    rest = re.sub(r"\d{3,4}\s*Metric", "", name, flags=re.I)
    m = _SMD_SIZE_RE.search(rest)
    if m:
        out["size"] = m.group(1)
    if out["size"]:
        out["package"] = (f"{out['size']} ({out['metric']} Metric)"
                          if out["metric"] else out["size"])
        out["package_token"] = out["size"]
        return out
    base = name
    seg = re.match(r"^[A-Z]{1,3}_(.+)$", base)  # type prefix R_/D_/C_/SW_/…
    if seg:
        base = seg.group(1)
    segments = base.split("_")
    head = segments[0]
    if _PKG_BASE_RE.match(head):
        parts = []
        for s in segments[1:]:
            if s.lower().startswith("pad"):
                continue
            dm = re.match(r"^(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)\s*mm$", s, re.I)
            pm = re.match(r"^P(\d+(?:\.\d+)?)\s*mm$", s, re.I)
            if dm:
                parts.append(f"{dm.group(1)}×{dm.group(2)} mm")
            elif pm:
                parts.append(f"P{pm.group(1)} mm")
        out["package"] = head if not parts else f"{head} ({', '.join(parts)})"
        out["package_token"] = re.sub(r"[^A-Za-z0-9]", "", head)
    return out


def symbol_polarity(description, lib_id):
    """→ ``"polar"`` | ``"unpolar"`` | ``None``.

    From the symbol Description first ("Unpolarized capacitor, small symbol"
    — checked before "polarized" because it contains it), then from the
    lib_id base name (``Device:C`` → unpolar, ``Device:CP`` → polar).
    Symbol types without polarity information → ``None`` (not guessed)."""
    d = (description or "").casefold()
    if "unpolarized" in d:
        return "unpolar"
    if "polarized" in d:
        return "polar"
    base = (lib_id or "").strip().split(":")[-1]
    if base == "C":
        return "unpolar"
    if base.upper().startswith("CP"):
        return "polar"
    return None


# ----------------------------------------------------------------------------
# RoHS/REACH compliance classification
#
# Signals: "conform" (explicit positive statement — the import may auto-set
# the PLM status to auto_conform), "mention" (keyword found but no explicit
# statement — review note only), "non_conform" (provider says not compliant —
# review note only). Provider structured fields are the primary source; the
# downloaded datasheet PDF (via pdftotext) is the secondary fallback; scraped
# product pages are low-confidence and never yield "conform".
# ----------------------------------------------------------------------------

# Date formats seen in provider attributes and datasheets.
_DATE_FORMATS = ("%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y", "%d.%m.%Y",
                 "%Y-%m-%d", "%m/%d/%Y")


_MONTHS = {m.lower(): i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def parse_date(s):
    """→ ISO date (YYYY-MM-DD) or None. Accepts '21-Jan-2025', '21/01/2025', …
    — either as the whole string or embedded in a longer value
    (e.g. "No SVHC (21-Jan-2025)")."""
    s = (s or "").strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    # d-mmm-yyyy  (21-Jan-2025, "21 Jan 2025")
    m = re.search(r"(\d{1,2})[- ]([A-Za-z]{3,9})[- ](\d{2,4})", s)
    if m:
        mo = _MONTHS.get(m.group(2)[:3].lower())
        d, y = int(m.group(1)), int(m.group(3))
        if mo:
            if y < 100:
                y += 2000
            try:
                return datetime(y, mo, d).strftime("%Y-%m-%d")
            except ValueError:
                pass
    # numeric d/m/y, d.m.y, d-m-y
    m = re.search(r"(\d{1,2})[-./](\d{1,2})[-./](\d{2,4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return None
    return None


def _excerpt(text, pos, limit=200):
    """Collapsed sentence containing the hit at `pos`, truncated to `limit`."""
    start = max(text.rfind(". ", 0, pos), text.rfind("! ", 0, pos),
                text.rfind("? ", 0, pos), text.rfind("\n", 0, pos), -1) + 1
    end_m = re.search(r"[.!?]\s", text[pos:])
    end = pos + end_m.end() if end_m else min(len(text), pos + limit)
    return collapse(text[start:end]).strip()[:limit]


def _find_date(text, start, end=None):
    """Date in the ~100/200-char window around a keyword hit, or None."""
    end = end if end is not None else start
    window = text[max(0, start - 100): min(len(text), end + 200)]
    return parse_date(window)


# Explicitly positive phrasing → "conform". A RoHS/REACH keyword on its own
# is only a "mention" (many datasheets quote the directives without a
# statement about this part).
ROHS_POSITIVE = re.compile(
    r"\brohs\b[\s\S]{0,120}?"
    r"(?:compliant|complies|comply|conform|conformity|"
    r"statement of conformity|declaration of conformity)|"
    r"(?:compliant|conformity|conform)\s+(?:with\s+)?[\s\S]{0,80}?\brohs\b",
    re.I)
ROHS_MENTION = re.compile(r"\brohs\b|2011/65/|2015/863|\bexempt(?:ion|ed)?\b", re.I)
REACH_POSITIVE = re.compile(
    r"\bno\s+svhc\b|\bdoes\s+not\s+contain(?:\s+any)?\s+svhc|"
    r"\breach\b[\s\S]{0,120}?(?:compliant|complies|conform|conformity)|"
    r"(?:compliant|conformity|conform)\s+(?:with\s+)?[\s\S]{0,80}?\breach\b",
    re.I)
# Note: bare "0.1%" is NOT a mention keyword — passive datasheets quote
# tolerance specs like "±0.1%" all the time. The SVHC threshold phrasing is
# already covered by "svhc" / "candidate list".
REACH_MENTION = re.compile(r"\breach\b|1907/2006|\bsvhc\b|candidate list", re.I)


def _negated(text, m):
    """True if the matched statement is negated — "NOT RoHS compliant"
    (negation before the keyword) or "RoHS non-compliant" (negation between
    keyword and qualifier)."""
    prefix = text[max(0, m.start() - 15):m.start()]
    if re.search(r"\b(?:not|no|non)\s*$", prefix, re.I):
        return True
    return bool(re.search(r"\b(?:not|no|non-?)\b[\s\S]{0,20}?"
                          r"(?:compliant|conform|comply)", text[m.start():m.end()], re.I))


def classify_text_compliance(text):
    """Keyword classification of plain text (datasheet / provider text pool).

    → {"rohs": {"signal", "value", "date"}|None, "reach": …}. Only explicit
    positive phrasing yields "conform"; a bare mention yields "mention"."""
    out = {"rohs": None, "reach": None}
    for reg, positive, mention in (
        ("rohs", ROHS_POSITIVE, ROHS_MENTION),
        ("reach", REACH_POSITIVE, REACH_MENTION),
    ):
        m = positive.search(text)
        if m:
            signal = "non_conform" if _negated(text, m) else "conform"
            out[reg] = {"signal": signal,
                        "value": _excerpt(text, m.start()),
                        "date": _find_date(text, m.start(), m.end())}
            continue
        m = mention.search(text)
        if m:
            out[reg] = {"signal": "mention",
                        "value": _excerpt(text, m.start()),
                        "date": _find_date(text, m.start(), m.end())}
    return out


def pdf_text(pdf_path):
    """Run pdftotext on a PDF → (text|None, [error notes]). Failures are not
    fatal — they are returned as notes, not raised."""
    try:
        exe = shutil.which("pdftotext") or "/usr/bin/pdftotext"
        proc = subprocess.run([exe, "-q", pdf_path, "-"],
                              capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return None, [f"pdftotext failed: {type(e).__name__}: {e}"]
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()
        return None, [f"pdftotext failed (exit {proc.returncode}): {err[:200]}"]
    text = proc.stdout.decode("utf-8", "replace")
    if not text.strip():
        return None, ["pdftotext: no text extracted (image-only PDF?)"]
    return text, []


def classify_compliance(pdf_path):
    """Run pdftotext on a datasheet PDF and classify RoHS/REACH keywords.

    → ({"rohs": entry|None, "reach": entry|None}, [error notes]). The `source`
    field is added by the caller ("doc:<file name>"). pdftotext failures are
    not fatal — they are returned as notes, not raised."""
    text, notes = pdf_text(pdf_path)
    if text is None:
        return {"rohs": None, "reach": None}, notes
    return classify_text_compliance(text), []


# Zero-width joiners/spaces (U+200B..U+200F, U+FEFF): some vendors (YAGEO)
# embed them between letters ("P\u200Bo\u200Bw\u200Be\u200Br", "1\u200B%"),
# which breaks keyword and value regexes — strip them before spec extraction.
_INVISIBLE = re.compile(r"[\u200b\u200c\u200d\u200e\u200f\ufeff]")

# Window spec extraction, calibrated 2026-12-16 line-exactly against the
# seven EXAMPLE-PRODUCT datasheets:
#   YAGEO resistor  Resistance Tolerance(67)→1%(69)  Power(75)→0.125 W(77)
#                   Voltage DC(95)→150 V(97)
#   MCC 1N4148W-TP  Voltage(53)→100V(57)  Power Dissipation(96)→400mW(100)
#   KEMET C0805…    family sheet: only range enumerations ("6.3 V, 10 V, …",
#                   "±5%, ±10%, and ±20%") → all None
#   Murata LQM      "Power : 20 W / l max." (ultrasonic cleaner spec, value on
#                   the label line) must NOT match; bare "Tolerance ±20%" is a
#                   DCR tolerance, not a part tolerance
# Design rules:
#  * the first label line anchors the attribute; the value must appear on the
#    label line itself or within the next _SPEC_WINDOW lines (first match wins)
#  * a line with 2+ value matches is ambiguous (a family sheet enumerating
#    ranges) — skipped as a value line and never accepted as a label line
#  * power "W / l" (ultrasonic power per liter) is excluded by lookahead
#  * tolerance only on the composite labels "resistance tolerance" /
#    "capacitance tolerance" — a bare "Tolerance" is too weak (DCR, frequency,
#    …) and must not match
_SPEC_WINDOW = 6
_POW_LABEL = re.compile(r"\bpower\b|\bwattage\b", re.I)
_POW_VAL = re.compile(
    r"(\d+)/(\d+)\s*W\b"          # "1/8 W"
    r"|(\d+\.?\d*)\s*mW\b"        # "400mW"
    r"|(\d+\.?\d*)\s*W(?!\s*/\s*l\b)")  # "0.125 W" — not "20 W / l max."
_VOL_LABEL = re.compile(r"voltage|VRRM|VRM", re.I)
_VOL_VAL = re.compile(r"(\d+\.?\d*)\s*V\b")
_TOL_LABEL = re.compile(r"(?:resistance|capacitance)\s+tolerance", re.I)
_TOL_VAL = re.compile(r"±?\s*(\d+\.?\d*)\s*%")


def _pow_fmt(m):
    if m.group(1) is not None:
        return f"{int(m.group(1)) / int(m.group(2)):g} W"
    if m.group(3) is not None:
        return f"{float(m.group(3)) / 1000:g} W"
    return f"{float(m.group(4)):g} W"


def _first_in_window(lines, label_idx, val_re, fmt):
    """First non-ambiguous value match in lines[label_idx .. label_idx+6]
    → formatted value or None. Lines with 2+ value matches are ambiguous and
    skipped — never guess which of several values applies to this part."""
    end = min(len(lines), label_idx + _SPEC_WINDOW + 1)
    for ln in lines[label_idx:end]:
        matches = list(val_re.finditer(ln))
        if len(matches) == 1:
            return fmt(matches[0])
    return None


def extract_pdf_specs(text):
    """Conservative power / voltage / tolerance extraction from a datasheet's
    plain text (pdftotext output). Label-anchored window extraction: the
    first non-ambiguous label line determines the attribute, the value must
    appear on that line or within the next six lines; no match → ``None`` —
    the attribute is omitted downstream, never guessed.

    Zero-width characters are stripped first (see ``_INVISIBLE``).

    → {"power": str|None, "voltage": str|None, "tolerance": str|None}
    (e.g. ``"0.125 W"``, ``"50 V"``, ``"1 %"``; mW values are converted)."""
    lines = [_INVISIBLE.sub("", ln) for ln in (text or "").splitlines()]
    out = {"power": None, "voltage": None, "tolerance": None}
    for key, label_re, val_re, fmt in (
            ("power", _POW_LABEL, _POW_VAL, _pow_fmt),
            ("voltage", _VOL_LABEL, _VOL_VAL,
             lambda m: f"{float(m.group(1)):g} V"),
            ("tolerance", _TOL_LABEL, _TOL_VAL,
             lambda m: f"{float(m.group(1)):g} %")):
        for i, ln in enumerate(lines):
            if not label_re.search(ln):
                continue
            if len(list(val_re.finditer(ln))) > 1:
                continue  # ambiguous label line (range enumeration) — not a label
            out[key] = _first_in_window(lines, i, val_re, fmt)
            break
    return out


def _map_rohs_status(value):
    """Provider RoHS status string → "conform"|"non_conform"|"mention"|None.

    Observed live (2026-12-16): Mouser `ROHSStatus` = "RoHS Compliant"
    (→ conform) / "RoHS Compliant By Exemption" (→ mention — deliberate,
    exempt parts go to review, never auto-set); Farnell `rohsStatusCode` =
    "YES" (→ conform) / "Y-EX" (→ mention). Unknown values stay "mention"."""
    v = (value or "").strip().casefold()
    if not v:
        return None
    if v in ("yes", "y", "compliant", "conform", "conformant",
             "rohs compliant", "pass"):
        return "conform"
    if v in ("no", "n", "non-compliant", "noncompliant", "not compliant",
             "not rohs compliant", "fail"):
        return "non_conform"
    if v in ("na", "n/a", "n.a.", "not applicable", "unknown"):
        return None
    return "mention"


def _parse_svhc(value):
    """SVHC field (Mouser 'REACH-SVHC', Farnell 'SVHC' attribute) →
    (signal, date). Absent (None) → (None, None) = no information.
    Empty string → ("conform", None). 'No SVHC (<datum>)' → ("conform", date).
    A non-empty SVHC list → ("mention", date) — review, never auto-set."""
    if value is None:
        return None, None
    v = str(value).strip()
    if not v:
        return "conform", None
    date = parse_date(v)
    if re.match(r"^no\s*svhc\b", v, re.I):
        return "conform", date
    return "mention", date


# ----------------------------------------------------------------------------
# Provider fetcher (datasheet + image + compliance per row, best effort)
# ----------------------------------------------------------------------------

class Fetcher:
    def __init__(self, cfg, outdir):
        prov = cfg.get("providers", {}) or {}
        self.order = list(prov.get("order", DEFAULT_CONFIG["providers"]["order"]))
        self.keys = prov.get("keys", {}) or {}
        self.url_templates = prov.get("urls", {}) or {}
        self.delay = float(prov.get("delay", 1.0))
        self.outdir = outdir
        self.notes = []
        self.compliance_notes = []
        self._reqs = 0

    # -- plumbing ----------------------------------------------------------

    def _polite(self):
        if self._reqs:
            time.sleep(self.delay)
        self._reqs += 1

    def _row_label(self, row):
        return row_label(row)

    def direct_datasheet_url(self, row):
        """The row's verbatim KiCad `Datasheet` symbol property (in `extra`)
        as a download URL, if it is one. Non-URL values are a note, not an
        error — the providers still run."""
        extra = row["extra"] or {}
        val = next((v for k, v in extra.items() if str(k).casefold() == "datasheet"),
                   None)
        if val is None:
            return None
        val = str(val).strip()
        if not val:
            return None
        if not val.lower().startswith(("http://", "https://")):
            self.notes.append(f"{self._row_label(row)}: Datasheet property "
                              f"{val!r} is not a URL — ignored")
            return None
        return val

    def _merge_compliance(self, prov, comp, prov_comp):
        """Merge a provider's findings into `comp` — first hit per
        regulation wins, so the configured provider order decides precedence
        (default: mouser > farnell > scrape)."""
        for reg in ("rohs", "reach"):
            entry = (prov_comp or {}).get(reg)
            if entry is None or comp[reg] is not None:
                continue
            entry = dict(entry)
            entry["source"] = prov
            comp[reg] = entry

    def _compliance_notes_for(self, label, comp):
        """Note everything found but NOT auto-settable (review required)."""
        for reg in ("rohs", "reach"):
            entry = comp[reg]
            if not entry or entry["signal"] == "conform":
                continue
            kind = "NON-CONFORM" if entry["signal"] == "non_conform" else "mention"
            self.compliance_notes.append(
                f"{label}: {reg.upper()} {kind} per {entry['source']} "
                f"({collapse(entry['value'])[:160]}) — review required")

    def fetch_row(self, row):
        """→ (datasheet_entry|None, image_entry|None, compliance_dict, links,
        pdf_specs);
        never raises for provider failures — those are recorded in self.notes.
        `compliance` is {"rohs": entry|None, "reach": entry|None} with
        entries {"signal", "source", "value", "date"}.
        `links` is {provider: {"url": str|None, "spn": str}} for every
        provider that yielded data for the row — the basis for the import
        skill's supplier link rows (D2: one supplier row per providing
        provider; D3: Farnell rows carry SPN=SKU but url=None).

        The row's own `Datasheet` symbol property (in `extra`) is tried first
        — it is the part designer's explicit choice. On failure (dead URL,
        not a PDF, a .zip, …) the providers take over.

        Providers are tried in order and the loop keeps running until BOTH a
        datasheet and an image are found (or the provider list is exhausted).
        This keeps the datasheet fallback working when an earlier provider
        yields only an image (e.g. Mouser serves a WebP thumbnail but its
        specsheets URL is stale → Farnell still provides the PDF).

        Compliance: provider structured fields first (precedence = provider
        order), then — for regulations no provider resolved — the downloaded
        datasheet PDF is classified via pdftotext (source "doc:<name>").

        ``pdf_specs`` = {"power", "voltage", "tolerance"} (each str|None)
        extracted from the same PDF text — the basis for the import skill's
        IPN/description enrichment. Empty dict without a datasheet."""
        label = self._row_label(row)
        entry_ds = None
        entry_img = None
        comp = {"rohs": None, "reach": None}
        # Supplier links per provider that yielded data for this row:
        # {provider: {"url": str|None, "spn": str}} — the import skill
        # turns each entry into an plm_supplier_part row.
        links = {}
        ds_url = self.direct_datasheet_url(row)
        if ds_url:
            entry_ds = self._download(row, "datasheets", ds_url, "pdf")
        for prov in self.order:
            method = getattr(self, f"_search_{prov}", None)
            if method is None:
                self.notes.append(f"{label}: provider {prov!r} not implemented — skipped")
                continue
            try:
                ds_url, img_url, prov_comp, prov_link = method(row)
            except SkipProvider as e:
                self.notes.append(f"{label}: {prov}: {e}")
                continue
            except Exception as e:
                self.notes.append(f"{label}: {prov}: {type(e).__name__}: {e} — skipped")
                continue
            self._merge_compliance(prov, comp, prov_comp)
            if prov_link:
                links[prov] = prov_link
            # Providers may return a list of candidate datasheet URLs (same
            # MPN listed under several SKUs, different URLs, some dead); try
            # them in order until one delivers.
            ds_urls = ds_url if isinstance(ds_url, list) else ([ds_url] if ds_url else [])
            if not ds_urls and not img_url:
                self.notes.append(f"{label}: {prov}: no hit — trying next provider")
                continue
            if entry_ds is None and ds_urls:
                for u in ds_urls:
                    entry_ds = self._download(row, "datasheets", u, "pdf")
                    if entry_ds:
                        break
                if entry_ds is None:
                    self.notes.append(f"{label}: {prov}: datasheet download "
                                      f"failed ({len(ds_urls)} URL(s) tried)")
            if entry_img is None and img_url:
                entry_img = self._download(row, "images", img_url, "image")
                if entry_img is None:
                    self.notes.append(f"{label}: {prov}: image download failed")
            if entry_ds is not None and entry_img is not None:
                break
        # Secondary source: the downloaded datasheet PDF is always read
        # (pdftotext runs once per datasheet) — both for the compliance
        # classification of the regulations no provider resolved and for the
        # part specs (power/voltage/tolerance) the import skill needs for
        # IPN/description enrichment.
        pdf_specs = {}
        if entry_ds is not None:
            pdf = os.path.join(self.outdir, entry_ds["file"])
            text, pdf_notes = pdf_text(pdf)
            for note in pdf_notes:
                self.notes.append(f"{label}: {note}")
            if text is not None:
                src = "doc:" + os.path.basename(pdf)
                doc_comp = classify_text_compliance(text)
                for reg in ("rohs", "reach"):
                    if comp[reg] is None and doc_comp.get(reg) is not None:
                        entry = dict(doc_comp[reg])
                        entry["source"] = src
                        comp[reg] = entry
                pdf_specs = extract_pdf_specs(text)
        self._compliance_notes_for(label, comp)
        return entry_ds, entry_img, comp, links, pdf_specs

    @staticmethod
    def _host_headers(url, kind):
        """Extra headers for bot-protected download hosts (None = default UA)."""
        host = urllib.parse.urlsplit(url).netloc.lower()
        if host.startswith("www.mouser."):
            return dict(MOUSER_HEADERS_IMG if kind == "image"
                        else MOUSER_HEADERS_DOC)
        return None

    def _download(self, row, subdir, url, kind):
        # MPNs can contain path-unsafe characters (e.g. "MCP1826S-3302E/DB");
        # slugify keeps [A-Za-z0-9._-] so the file name cannot escape the
        # output directory.
        name = slugify(row["mpn"] or row["value"])
        self._polite()
        try:
            status, body = http_get(url, headers=self._host_headers(url, kind),
                                    timeout=30)
        except EnvError as e:
            self.notes.append(f"{self._row_label(row)}: download {url}: {e}")
            return None
        if status != 200 or not body:
            self.notes.append(f"{self._row_label(row)}: download {url}: HTTP {status}")
            return None
        if kind == "pdf":
            if body[:5] != b"%PDF-":
                self.notes.append(f"{self._row_label(row)}: {url} is not a PDF — discarded")
                return None
            ext = "pdf"
        else:
            path = urllib.parse.urlsplit(url).path
            ext = os.path.splitext(path)[1].lstrip(".").lower()
            if ext not in IMAGE_EXTS:
                self.notes.append(f"{self._row_label(row)}: {url} has extension "
                                  f"{ext!r} (not in {sorted(IMAGE_EXTS)}) — discarded")
                return None
            if not self._is_image(body, ext):
                # The content may be a different valid image type (Mouser
                # serves WebP thumbnails for .jpg URLs, verified); accept it
                # under its real extension instead of discarding.
                real = self._detect_image_ext(body)
                if real is None:
                    self.notes.append(f"{self._row_label(row)}: {url} content does "
                                      f"not match extension {ext} — discarded")
                    return None
                self.notes.append(f"{self._row_label(row)}: {url} content is "
                                  f"{real}, not {ext} — saved as {real}")
                ext = real
        os.makedirs(os.path.join(self.outdir, subdir), exist_ok=True)
        dest = os.path.join(self.outdir, subdir, f"{name}.{ext}")
        rel = f"{subdir}/{name}.{ext}"
        if os.path.isfile(dest) and os.path.getsize(dest) > 0:
            return {"url": url, "file": rel, "cached": True}
        with open(dest, "wb") as f:
            f.write(body)
        return {"url": url, "file": rel}

    @staticmethod
    def _is_image(body, ext):
        if ext == "png":
            return body[:8] == b"\x89PNG\r\n\x1a\n"
        if ext in ("jpg", "jpeg"):
            return body[:3] == b"\xff\xd8\xff"
        if ext == "webp":
            return body[:4] == b"RIFF" and body[8:12] == b"WEBP"
        if ext == "svg":
            head = body[:4096].lstrip().lower()
            return head.startswith(b"<") and b"<svg" in head
        if ext == "bmp":
            return body[:2] == b"BM"
        return False

    @staticmethod
    def _detect_image_ext(body):
        """→ image extension from content magic, or None if not an image."""
        if body[:8] == b"\x89PNG\r\n\x1a\n":
            return "png"
        if body[:3] == b"\xff\xd8\xff":
            return "jpg"
        if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
            return "webp"
        if body[:2] == b"BM":
            return "bmp"
        head = body[:4096].lstrip().lower()
        if head.startswith(b"<") and b"<svg" in head:
            return "svg"
        return None

    # -- providers ---------------------------------------------------------

    def _search_mouser(self, row):
        key = (self.keys.get("mouser") or "").strip()
        if not key:
            raise SkipProvider("no API key configured (providers.keys.mouser)")
        self._polite()
        if row["mpn"]:
            url = "https://api.mouser.com/api/v1/search/partnumber?apiKey=" + \
                urllib.parse.quote(key)
            payload = {"SearchByPartRequest":
                       {"mouserPartNumber": row["mpn"], "partSearchOptions": "Exact"}}
        else:
            url = "https://api.mouser.com/api/v1/search/keyword?apiKey=" + \
                urllib.parse.quote(key)
            payload = {"SearchByKeywordRequest": {"keywords": row["value"]}}
        status, raw = http_post_json(url, payload, timeout=30)
        if status != 200:
            raise SkipProvider(f"HTTP {status}")
        data = json.loads(raw.decode("utf-8", "replace"))
        parts = (data.get("SearchResults") or {}).get("Parts") or []
        if not parts:
            raise SkipProvider("no hit")
        p = parts[0]
        ds = p.get("DataSheetUrl") or None
        img = normalize_url(p.get("ImagePath") or "", "https://www.mouser.com")

        # Compliance (structured, primary source). Key presence matters:
        # "REACH-SVHC" present-but-empty means "no SVHC found" → conform;
        # an absent key is no information.
        comp = {"rohs": None, "reach": None}
        today = datetime.now().strftime("%Y-%m-%d")
        if "ROHSStatus" in p:
            signal = _map_rohs_status(p.get("ROHSStatus"))
            if signal:
                comp["rohs"] = {"signal": signal,
                                "value": str(p.get("ROHSStatus") or "").strip(),
                                "date": today}
        if "REACH-SVHC" in p:
            signal, date = _parse_svhc(p.get("REACH-SVHC"))
            if signal:
                comp["reach"] = {"signal": signal,
                                 "value": (p.get("REACH-SVHC") or "").strip()
                                 or None,
                                 "date": date}
        # Free-text fields as a keyword pool (low confidence — only fills a
        # regulation the structured fields left unresolved).
        pool = " ".join(str(p.get(k) or "") for k in
                        ("ProductCompliance", "RestrictionMessage"))
        if pool.strip():
            text_comp = classify_text_compliance(pool)
            for reg in ("rohs", "reach"):
                if comp[reg] is None and text_comp[reg] is not None:
                    comp[reg] = text_comp[reg]
        # Supplier link: the product-page URL is stored as delivered — the
        # ?qs= parameter is a long-lived signed token (verified 2026-12-16:
        # HEAD 200 with it, 403 without). SPN is Mouser's own part number.
        link = None
        detail_url = p.get("ProductDetailUrl")
        if detail_url:
            link = {"url": detail_url,
                    "spn": str(p.get("MouserPartNumber")
                               or row["mpn"] or row["value"])}
        return ds, img, comp, link

    @staticmethod
    def _farnell_asset_url(u):
        """Normalize API asset URLs: https only; www.farnell.com is
        unreachable from this host, de.farnell.com serves the same files."""
        u = (u or "").strip()
        if not u:
            return None
        parts = urllib.parse.urlsplit(u)
        if parts.scheme == "http":
            parts = parts._replace(scheme="https")
        if parts.netloc.lower() in ("farnell.com", "www.farnell.com"):
            parts = parts._replace(netloc="de.farnell.com")
        return urllib.parse.urlunsplit(parts)

    def _search_farnell(self, row):
        key = (self.keys.get("farnell") or "").strip()
        if not key:
            raise SkipProvider("no API key configured (providers.keys.farnell)")
        self._polite()
        term = f"manuPartNum:{row['mpn']}" if row["mpn"] else f"any:{row['value']}"
        params = {
            "term": term,
            "storeInfo.id": "de.farnell.com",
            "resultsSettings.offset": "0",
            "resultsSettings.numberOfResults": "10",
            "resultsSettings.responseGroup": "large",
            "callInfo.responseDataFormat": "json",
            "callInfo.apiKey": key,
        }
        url = "https://api.element14.com/catalog/products?" + urllib.parse.urlencode(params)
        status, raw = http_get(url, timeout=30)
        if status != 200:
            raise SkipProvider(f"HTTP {status}")
        data = json.loads(raw.decode("utf-8", "replace"))
        # Search results are wrapped in an envelope that depends on the term
        # type: manufacturerPartNumberSearchReturn (manuPartNum:) or
        # keywordSearchReturn (any:).
        envelope = (data.get("manufacturerPartNumberSearchReturn")
                    or data.get("keywordSearchReturn") or {})
        prods = envelope.get("products") or []
        if not prods:
            raise SkipProvider("no hit")

        # The same MPN can be listed under several SKUs; keep the rows whose
        # manufacturer part number matches exactly (case-insensitive).
        if row["mpn"]:
            exact = [p for p in prods
                     if str(p.get("translatedManufacturerPartNumber") or "").strip()
                     .lower() == row["mpn"].strip().lower()]
            if exact:
                prods = exact
        p = prods[0]

        # Datasheets: the `large` response group carries a list of
        # {type, description, url} per SKU row, and different SKU rows of the
        # same MPN point at different URLs (some dead, some live). Return
        # them all, in API order — fetch_row tries them until one delivers.
        ds_urls = []
        for prod in prods:
            for d in prod.get("datasheets") or []:
                u = self._farnell_asset_url(d.get("url") or "")
                if u and u not in ds_urls:
                    ds_urls.append(u)
        # Image: official URL pattern (Element14 partner docs)
        # https://<store>/productimages/standard/<locale>/<baseName>;
        # vrntPath "nio/" → en_US, everything else (farnell/) → en_GB.
        img = None
        image = p.get("image") or {}
        base_name = str(image.get("baseName") or "").strip().lstrip("/")
        if base_name:
            locale = ("en_US"
                      if str(image.get("vrntPath") or "").startswith("nio/")
                      else "en_GB")
            img = f"https://de.farnell.com/productimages/standard/{locale}/{base_name}"

        # Compliance (structured, primary source).
        comp = {"rohs": None, "reach": None}
        today = datetime.now().strftime("%Y-%m-%d")
        rohs_code = p.get("rohsStatusCode")
        if rohs_code:
            signal = _map_rohs_status(rohs_code)
            if signal:
                comp["rohs"] = {"signal": signal,
                                "value": str(rohs_code).strip(),
                                "date": today}
        elif p.get("rohsPhthalatesCompliant") in ("Yes", "yes", "Y", True):
            # No overall RoHS code, but the phthalates flag is positive.
            comp["rohs"] = {"signal": "conform",
                            "value": "rohsPhthalatesCompliant=Yes",
                            "date": today}
        svhc = self._farnell_attribute(p, "svhc")
        if svhc is not None:
            signal, date = _parse_svhc(svhc)
            if signal:
                comp["reach"] = {"signal": signal, "value": svhc or None,
                                 "date": date}
        # Supplier link (D3=B): the API yields no derivable product-page URL
        # (all URL patterns 404 — verified 2026-12-16), so the row carries
        # SPN=SKU with url=None; the URL can be added later via the UI.
        link = ({"url": None, "spn": str(p.get("sku"))}
                if p.get("sku") else None)
        return ds_urls, img, comp, link

    @staticmethod
    def _farnell_attribute(p, name):
        """Best-effort read of a product attribute by name.

        Observed live (2026-12-16, responseGroup=large): `attributes` is a
        list of {"attributeLabel": …, "attributeValue": …} — e.g.
        {"attributeLabel": "SVHC", "attributeValue": "No SVHC (04-Feb-2026)"}.
        The dict form {label: value|{value}} and other list key variants are
        kept as defensive fallbacks. → value (str) or None if absent."""
        attrs = p.get("attributes")
        if isinstance(attrs, dict):
            for k, v in attrs.items():
                if str(k).casefold() == name:
                    if isinstance(v, dict):
                        return str(v.get("value") or "")
                    return str(v or "")
        for key in ("attributes", "attributeList", "attribute"):
            sub = p.get(key)
            if isinstance(sub, list):
                for a in sub:
                    if isinstance(a, dict) and \
                            str(a.get("attributeLabel")
                                or a.get("name")
                                or a.get("attributeName") or "")\
                            .casefold() == name:
                        return str(a.get("attributeValue")
                                   or a.get("value") or "")
        return None

    def _search_reichelt(self, row):
        return self._scrape("reichelt", row)

    def _search_voelkner(self, row):
        return self._scrape("voelkner", row)

    def _scrape(self, name, row):
        """Best-effort product-page extraction. Search pages that are
        JS-rendered shells yield no hit — that is expected and not an error."""
        tpl = (self.url_templates.get(name) or "").strip()
        if not tpl:
            raise SkipProvider("no URL template configured (providers.urls.%s)" % name)
        self._polite()
        url = tpl.format(mpn=row["mpn"], value=row["value"])
        status, raw = http_get(url, headers={"Accept": "text/html"}, timeout=30)
        if status != 200:
            raise SkipProvider(f"HTTP {status}")
        html_text = raw.decode("utf-8", "replace")
        ds_m = re.search(r'href=["\']([^"\'<>]+?\.pdf)["\']', html_text, re.I)
        img_m = re.search(
            r'<img[^>]+src=["\']([^"\'<>]+?\.(?:png|jpe?g|webp|svg|bmp))["\']',
            html_text, re.I)
        ds = urllib.parse.urljoin(url, ds_m.group(1)) if ds_m else None
        img = urllib.parse.urljoin(url, img_m.group(1)) if img_m else None
        if not ds and not img:
            raise SkipProvider("no product data on page (JS-rendered shell?)")
        # Best-effort compliance scan of the page text (low confidence:
        # nav/footer mentions are noise, so the signal is capped at
        # "mention" — never auto-settable).
        comp = {"rohs": None, "reach": None}
        text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", html_text, flags=re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        for reg, mention in (("rohs", ROHS_MENTION), ("reach", REACH_MENTION)):
            m = mention.search(text)
            if m:
                comp[reg] = {"signal": "mention",
                             "value": _excerpt(text, m.start()),
                             "date": None}
        # Supplier link: the only page URL available is the search URL; SPN
        # is the manufacturer part number (the scraper has no distributor
        # part number of its own).
        return ds, img, comp, {"url": url, "spn": row["mpn"] or row["value"]}


# ----------------------------------------------------------------------------
# init wizard (first-run config)
# ----------------------------------------------------------------------------

def _ask(prompt, default=""):
    try:
        val = input(prompt).strip()
    except EOFError:
        return default
    return val or default


def _ask_secret(prompt, default=""):
    if sys.stdin.isatty():
        try:
            return getpass.getpass(prompt) or default
        except (EOFError, KeyboardInterrupt):
            return default
    return default


def _write_auth_file(path, user, password):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{user}\n{password}\n")
    os.chmod(path, 0o600)


class PlmCli:
    """Lightweight subprocess wrapper around the plm CLI (tools/plm-cli,
    same repo) — the export skill's only PLM client.

    The export itself works offline (KiCad project + provider websites);
    the CLI is used for the two read-only PLM checks in `init` (auth probe
    + category list), so this copy only carries what those need. The full
    wrapper lives in plm-parts-import (skills stay self-contained by
    decision — no cross-skill import). Invocation contract (WP0,
    2026-12-31): password via PLM_CLI_PASSWORD env (never argv), stdout
    carries only JSON on success, failure = exit != 0 with an `error:`
    line on stderr (exit 2 = auth, 4 = server/unreachable).
    """

    def __init__(self, cli_dir, wiki_url, user, password, timeout=30):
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
            raise EnvError(f"plm CLI timed out after {self.timeout}s")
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
            raise ExportError(f"plm {args[0]}: {msg}")
        out = (proc.stdout or "").strip()
        if not out:
            return {}
        try:
            return json.loads(out)
        except json.JSONDecodeError as e:
            raise ExportError(f"plm {args[0]}: invalid JSON on stdout: {e}")

    def status(self):
        """Reachability/auth probe (list the parts workspace; exit 0 = ok)."""
        return self.run(["list", "/parts"])

    def categories(self):
        return self.run(["get", "/masterdata/pcats"]) or []


def _plm_cli_dir(cfg):
    return (cfg.get("plm_cli") or "").strip() \
        or os.path.join(PLUGIN_DIR, "tools", "plm-cli")


def _api_status(wiki_url, user, password, cli_dir):
    """→ (ok: bool, message). Probes the PLM through the plm CLI."""
    try:
        PlmCli(cli_dir, wiki_url, user, password).status()
    except EnvError as e:
        return False, str(e)
    except ExportError as e:
        return False, str(e)
    return True, "auth OK"


def cmd_init(args):
    cfg_path = os.path.abspath(args.config) if args.config else CONFIG_PATH
    if os.path.exists(cfg_path) and not args.force:
        print(f"config already exists: {cfg_path}")
        print("(use --force to re-run the wizard and overwrite it)")
        return 2

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    wiki = (args.wiki_url or _ask("Wiki URL (…/doku.php): ")).strip()
    if not wiki:
        print("ERROR: wiki_url is required")
        return 2
    try:
        status, _ = http_get(wiki.rstrip("/") + "?do=index", timeout=15)
    except EnvError as e:
        print(f"ERROR: wiki unreachable: {e}")
        return 2
    if status >= 400:
        print(f"WARNING: reachability check returned HTTP {status}")

    auth_file = os.path.expanduser(args.auth_file or cfg["auth_file"])
    user = (args.username or _ask("DokuWiki username: ")).strip()
    if not user:
        print("ERROR: username is required")
        return 2
    if args.password is not None:
        password = args.password
    elif args.password_file:
        with open(args.password_file, "r", encoding="utf-8") as f:
            password = f.readline().strip()
    else:
        password = _ask_secret("DokuWiki password: ")
    if not password:
        print("ERROR: password is required")
        return 2

    _write_auth_file(auth_file, user, password)
    print(f"auth file written: {auth_file} (chmod 600)")

    ok, msg = _api_status(wiki, user, password, _plm_cli_dir(cfg))
    if ok:
        print(f"login verified: {msg}")
    else:
        print(f"WARNING: {msg}")
        print("continuing anyway (the export works offline; fix the plm CLI "
              "access or credentials before importing)")

    # default part category
    category = (args.category or "").strip()
    if category:
        name = category
    else:
        try:
            cats = PlmCli(_plm_cli_dir(cfg), wiki, user, password).categories()
        except (EnvError, ExportError) as e:
            cats = None
            print(f"WARNING: cannot list categories ({e})")
        if cats:
            print("Available part categories:")
            for i, c in enumerate(cats, 1):
                print(f"  {i}: {c.get('name')}")
            pick = _ask("Default part category (number or name): ")
            if pick.isdigit() and 1 <= int(pick) <= len(cats):
                name = cats[int(pick) - 1]["name"]
            elif any(c.get("name", "").casefold() == pick.casefold() for c in cats):
                name = pick
            else:
                print(f"ERROR: unknown category {pick!r}")
                return 2
        else:
            print("enter the name manually")
            name = _ask("Default part category name (exact, e.g. ELP): ")
            if not name:
                print("ERROR: default_category is required")
                return 2

    prefix = (args.prefix or _ask("IPN prefix [ELP-]: ", "ELP-")).strip() or "ELP-"
    mouser_key = (args.mouser_key or _ask_secret("Mouser API key (empty = none): ")).strip()
    farnell_key = (args.farnell_key or _ask_secret("Farnell API key (empty = none): ")).strip()
    reichelt_url = (args.reichelt_url or
                    _ask("Reichelt search URL template, e.g. "
                         "https://www.reichelt.de/search.html?query={mpn} (empty = none): ")).strip()
    voelkner_url = (args.voelkner_url or
                    _ask("Völkner search URL template (empty = none): ")).strip()

    cfg["wiki_url"] = wiki
    cfg["auth_file"] = auth_file
    cfg["default_category"] = name
    cfg["naming"]["prefix"] = prefix
    cfg["providers"]["keys"]["mouser"] = mouser_key
    cfg["providers"]["keys"]["farnell"] = farnell_key
    cfg["providers"]["urls"]["reichelt"] = reichelt_url
    cfg["providers"]["urls"]["voelkner"] = voelkner_url

    gcfg = {k: cfg[k] for k in GLOBAL_CONFIG_KEYS}
    os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(gcfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"\nconfig written: {cfg_path} (global — all projects share it)")
    print("KiCad-specific field mappings live in an optional per-project file: "
          "build/<projekt>/kicad-config.json (field_mapping, column_mapping).")
    print("naming templates / normalization / provider order: edit the JSON by hand "
          "as needed (defaults are shown in the file).")
    print(f"next step: python3 plm_kicad_export.py export <file.kicad_sch> …")
    return 0


# ----------------------------------------------------------------------------
# export command
# ----------------------------------------------------------------------------

def export_stem(files, project):
    """Output stem: the single source file's name without .kicad_sch, or the
    project dir name when multiple files are exported in one run."""
    if len(files) == 1:
        return os.path.splitext(os.path.basename(files[0]))[0]
    return os.path.basename(os.path.abspath(project).rstrip(os.sep))


def group_fetch_notes(rows, notes):
    """Group fetcher notes by part. Every fetcher note starts with
    '<label>: ' where label == row_label(row); → ({label: [note, …]} with the
    prefix kept, [notes that match no row])."""
    by_part, general = {}, []
    for n in notes:
        for er in rows:
            label = row_label(er)
            if n.startswith(label + ": "):
                by_part.setdefault(label, []).append(n)
                break
        else:
            general.append(n)
    return by_part, general


def cmd_export(args):
    for f in args.files:
        if not f.endswith(".kicad_sch"):
            print(f"ERROR: not a .kicad_sch file: {f}")
            return 2
        if not os.path.isfile(f):
            print(f"ERROR: file not found: {f}")
            return 2
    project = resolve_project(args.project, hint=args.files[0])
    cfg = load_config(project, args.config, args.kicad_config)
    stem = export_stem(args.files, project)
    outdir = EXPORT_DIR
    os.makedirs(outdir, exist_ok=True)

    instances, warnings = [], []
    for f in args.files:
        version, inst, warns = parse_schematic(f)
        instances.extend(inst)
        warnings.extend(warns)
    if not instances:
        print("ERROR: no symbol instances found in the input file(s)")
        return 1

    rows, errors, warns = aggregate(instances, cfg.get("field_mapping"))
    warnings.extend(warns)
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        return 1

    # Hard rule: DNP rows are never exported (no opt-in).
    exported = [r for r in rows if r["dnp"] != "Y"]
    skipped = [r for r in rows if r["dnp"] == "Y"]

    # KiCad has no category field — fall back to the config default.
    default_category = (cfg.get("default_category") or "").strip()
    for r in exported:
        if not r["category"]:
            r["category"] = default_category
    n_nocat = sum(1 for r in exported if not r["category"])
    if n_nocat:
        warnings.append(f"{n_nocat} row(s) have no category — set "
                        f"default_category in the config")

    # Single export artifact: full BOM rows with the per-row asset references
    # embedded (no separate CSV, no positional manifest join).
    fetcher = None if args.no_fetch else Fetcher(cfg, outdir)
    export_rows = []
    n_ds = n_img = 0
    for i, r in enumerate(exported, 1):
        # Part specs for the import skill's IPN/description enrichment:
        # footprint-derived fields (size/metric/package/package_token — always
        # computed) + symbol polarity (Description/lib_id) + PDF-derived
        # fields (power/voltage/tolerance — only with a fetched datasheet).
        fp = next((str(v) for k, v in (r["extra"] or {}).items()
                   if str(k).casefold() == "footprint"), "")
        specs = dict(parse_footprint(fp))
        specs["polarity"] = symbol_polarity(r.get("description"),
                                            r.get("lib_id"))
        specs["power"] = specs["voltage"] = specs["tolerance"] = None
        # Rows are written in the canonical PLM BOM format (the row dicts of
        # plm-parts-import's read_bom/read_export) so the artifact is
        # importable without any field mapping: `datasheet`/`image` are the
        # relative file paths (relative to the artifact dir), `*_url` is
        # provenance only and ignored by the import, `ipn` stays empty (the
        # import generates it).
        er = {
            "specs": specs,
            "csv_row": i,
            "references": r["references"],
            "value": r["value"],
            "description": r["description"],
            "mpn": r["mpn"],
            "ipn": "",
            "manufacturer": r["manufacturer"],
            "quantity": r["quantity"],
            "dnp": r["dnp"] == "Y",
            "category": r["category"],
            "extra": r["extra"] or {},
            "datasheet": None,
            "datasheet_url": None,
            "image": None,
            "image_url": None,
            # RoHS/REACH compliance per regulation:
            # {"signal": "conform"|"non_conform"|"mention", "source", "value",
            #  "date"} or null. Only "conform" is auto-settable by the
            # import (and only when the PLM status is still unknown).
            # --no-fetch leaves both null.
            "compliance": {"rohs": None, "reach": None},
            # Supplier product-page links per provider that yielded data:
            # {provider: {"url": str|null, "spn": str}}. The import skill
            # turns each entry into an plm_supplier_part row (D2: one row
            # per providing provider, D3: Farnell url=null). --no-fetch
            # leaves the dict empty.
            "links": {},
        }
        if fetcher is not None:
            ds, img, comp, links, pdf_specs = fetcher.fetch_row(r)
            er["compliance"] = comp
            er["links"] = links
            specs.update(pdf_specs)
            if ds is not None:
                er["datasheet"] = ds["file"]
                er["datasheet_url"] = ds["url"]
                n_ds += 1
            if img is not None:
                er["image"] = img["file"]
                er["image_url"] = img["url"]
                n_img += 1
        export_rows.append(er)
    if fetcher is not None:
        warnings.extend(fetcher.notes)

    export = {
        "source": [os.path.relpath(f, project) for f in args.files],
        "generated": iso_now(),
        "rows": export_rows,
        # Everything found but NOT auto-settable (non-conform, mentions,
        # pdftotext failures) — the review list for the user.
        "compliance_notes": fetcher.compliance_notes if fetcher is not None
        else [],
    }
    export_path = os.path.join(outdir, f"{stem}-export.json")
    with open(export_path, "w", encoding="utf-8") as f:
        json.dump(export, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(f"KiCad export — {project}")
    print(f"  input:    {len(args.files)} file(s), {len(instances)} symbol instances")
    print(f"  rows:     {len(exported)} exported"
          + (f", {len(skipped)} skipped (DNP)" if skipped else ""))
    if not args.no_fetch:
        n_comp = sum(1 for er in export_rows
                     if er["compliance"]["rohs"] or er["compliance"]["reach"])
        print(f"  fetch:    {n_ds} datasheets, {n_img} images, "
              f"{len(fetcher.notes)} note(s), {n_comp} part(s) with "
              f"compliance data, {len(fetcher.compliance_notes)} "
              f"compliance note(s)")
    print(f"  export:   {export_path}")
    fetch_notes = set(fetcher.notes) if fetcher is not None else set()
    general = [w for w in warnings if w not in fetch_notes]
    if general:
        print("  notes:")
        for w in general:
            print(f"    - {w}")
    if fetcher is not None and fetcher.compliance_notes:
        print("  compliance (review required, not auto-set):")
        for n in fetcher.compliance_notes:
            print(f"    - {n}")

    by_part, _ = group_fetch_notes(export_rows, fetcher.notes) \
        if fetcher is not None else ({}, [])
    if export_rows:
        total_refs = sum(r["quantity"] for r in exported)
        print()
        print(f"per-part summary ({len(exported)} parts, {total_refs} references):")
        width = max(len(row_label(er)) for er in export_rows)
        print(f"  {'part':<{width}}   qty  datasheet  image")
        for er in export_rows:
            label = row_label(er)
            print(f"  {label:<{width}}   {er['quantity']:>4}  "
                  f"{'✓' if er['datasheet'] else '—':>4}  "
                  f"{'✓' if er['image'] else '—':>4}")
            for n in by_part.get(label, []):
                print(f"    - {n[len(label) + 2:]}")
    print(f"next step: plm-parts-import skill → python3 plm_parts_import.py plan --source {stem}")
    return 0


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(
        description=(
            "KiCad *.kicad_sch → PLM export (skill: plm-kicad-export).\n"
            "Step 1 of the two-step PLM PCB workflow: parse and aggregate one "
            "or more KiCad schematics into a single export file\n"
            "  <plugin>/build/plm-kicad-export/<stem>-export.json\n"
            "containing the full BOM rows plus the per-row datasheet/image "
            "references (shared, MPN-named asset files in the same directory) "
            "and the per-row RoHS/REACH compliance findings (provider data + "
            "datasheet PDF via pdftotext). See SKILL.md for the full "
            "documentation."),
        epilog=(
            "examples:\n"
            "  python3 plm_kicad_export.py init                        one-time "
            "setup wizard (global config + auth)\n"
            "  python3 plm_kicad_export.py export my_sch.kicad_sch     parse + "
            "fetch assets → my_sch-export.json\n"
            "  python3 plm_kicad_export.py export a.kicad_sch b.kicad_sch --no-fetch"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="first-run wizard: create the global "
                                          "<plugin>/build/plm-config.json")
    p_init.add_argument("--config", help="global config path (default "
                                          "<plugin>/build/plm-config.json)")
    p_init.add_argument("--force", action="store_true", help="overwrite existing config")
    p_init.add_argument("--wiki-url", help="wiki doku.php URL (skip prompt)")
    p_init.add_argument("--username", help="DokuWiki username (skip prompt)")
    p_init.add_argument("--password", help="DokuWiki password (skip prompt)")
    p_init.add_argument("--password-file", help="file whose first line is the password")
    p_init.add_argument("--auth-file", help="credentials file path (skip default)")
    p_init.add_argument("--category", help="default part category name (skip prompt)")
    p_init.add_argument("--prefix", help="IPN prefix (default ELP-)")
    p_init.add_argument("--mouser-key", help="Mouser API key (skip prompt)")
    p_init.add_argument("--farnell-key", help="Farnell API key (skip prompt)")
    p_init.add_argument("--reichelt-url", help="Reichelt search URL template")
    p_init.add_argument("--voelkner-url", help="Völkner search URL template")

    p_exp = sub.add_parser("export",
                           help="parse + aggregate + fetch → <stem>-export.json")
    p_exp.add_argument("files", nargs="+", help="*.kicad_sch file(s)")
    p_exp.add_argument("--project", help="PCB project dir (default: walk up from input)")
    p_exp.add_argument("--config",
                       help="global config path override (default <plugin>/build/plm-config.json)")
    p_exp.add_argument("--kicad-config",
                       help="per-project KiCad config override (default <plugin>/build/"
                            "<projekt>/kicad-config.json, optional)")
    p_exp.add_argument("--no-fetch", action="store_true",
                       help="skip the provider fetcher (no datasheets/images, "
                            "no compliance findings)")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "init":
            return cmd_init(args)
        return cmd_export(args)
    except EnvError as e:
        print(f"ENV ERROR: {e}")
        return 2
    except ExportError as e:
        print(f"ERROR: {e}")
        return 1
    except KeyboardInterrupt:
        print("interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
