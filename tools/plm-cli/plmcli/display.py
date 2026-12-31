"""ANSI colors (plugin theme), table rendering, tree rendering, badges.

Object-kind colors (plan 2026-12-30 `plm-cli-object-colors`): every object
kind has ONE color, consistent across the prompt, `pwd` and every listing;
all structure/virtual folders are dim gray. The defaults live in
`KIND_COLORS` (the single source of truth); the config file's optional
`colors` block overrides single groups (`build_kind_colors`)."""

import re
from typing import Dict, Optional, Tuple

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# Theme colors (match the PLM web UI)
BLUE = "\033[38;2;87;157;255m"      # #579DFF  paths, links, headers
ORANGE = "\033[38;2;237;131;13m"    # #ED830D  accents, warnings, unknown
GREEN = "\033[38;2;46;125;50m"      # conform
GREEN_LIGHT = "\033[38;2;102;187;106m"  # #66BB6A  revisions (readable on dark terminals)
RED = "\033[38;2;211;47;47m"        # non-conform
GRAY = "\033[38;2;130;130;130m"     # muted, not applicable
VIOLET = "\033[38;2;174;140;255m"   # #AE8CFF  part categories
MAGENTA = "\033[38;2;186;104;200m"  # #BA68C8  products
TEAL = "\033[38;2;38;166;154m"      # #26A69A  variants
YELLOW = "\033[38;2;253;216;53m"    # #FDD835  manufacturer part numbers
TAN = "\033[38;2;200;159;111m"      # #C89F6F  master-data entries
WHITE = "\033[38;2;224;224;224m"    # #E0E0E0  documents
BOLD = "\033[1m"
DIM = "\033[2m"
ITALIC = "\033[3m"
RESET = "\033[0m"

# The color names usable in the config file's `colors` block (besides
# "#RRGGBB" hex strings).
NAMED_COLORS = {
    "blue": BLUE,
    "orange": ORANGE,
    "green": GREEN,
    "red": RED,
    "gray": GRAY,
    "violet": VIOLET,
    "magenta": MAGENTA,
    "teal": TEAL,
    "yellow": YELLOW,
    "tan": TAN,
    "white": WHITE,
}

# One KIND_COLORS entry: (ANSI truecolor code or None, dim flag). The code
# is None when a group is disabled via the config `colors` block (plain
# rendering); the defaults below never contain that case, so without this
# annotation a type checker infers tuple[str, bool] from the literal and
# rejects the (None, False) that _parse_color_spec returns for a disabled
# group.
KindSpec = Tuple[Optional[str], bool]

# The default object-kind colors (plan 2026-12-30 object-colors §1): one
# color per object kind, the same everywhere (prompt, pwd, listings).
# spec = (ANSI code or None, dim flag); None = render plain. Every
# structure/virtual folder is dim gray — in a listing only the objects
# should jump out. The config file's `colors` block overrides single
# groups (build_kind_colors); a group set to null renders plain.
KIND_COLORS: Dict[str, KindSpec] = {
    "category": (VIOLET, False),
    "part": (BLUE, False),
    "revision": (GREEN_LIGHT, False),
    "product": (MAGENTA, False),
    "variant": (TEAL, False),
    "mpn": (YELLOW, False),
    "spn": (YELLOW, True),
    "document": (WHITE, False),
    "md": (TAN, False),
    "folder": (GRAY, True),
}

# The KIND_COLORS group of the ENTRIES below a location kind (the plain
# `ls` and `list *` source): what the children of each kind ARE. Kinds
# missing here list folders (or nothing) -> "folder".
CHILD_COLOR_KEYS = {
    "parts": "category",
    "category": "part",
    "mparts": "mpn",
    "revs": "revision",
    "assigned": "revision",
    "candidates": "revision",
    "used-in": "revision",
    "docs-cat": "document",
    "bom-root": "revision",
    "products": "product",
    "product": "variant",
    "variant": "revision",
    "sparts": "spn",
}


def hex_rgb(value):
    """'#RRGGBB' -> the truecolor ANSI code. Raises ValueError otherwise."""
    v = value.strip()
    if v.startswith("#"):
        v = v[1:]
    if len(v) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in v):
        raise ValueError("'%s' is not a #RRGGBB color" % value)
    return "\033[38;2;%d;%d;%dm" % (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))


def _parse_color_spec(key, spec):
    """One `colors.<key>` override value -> (code-or-None, dim). Raises
    ValueError with a human-readable message on anything invalid."""
    if spec is None:
        return (None, False)  # the group is disabled -> plain text
    dim = False
    color = spec
    if isinstance(spec, dict):
        color = spec.get("color")
        dim = bool(spec.get("dim", False))
        if color is None:
            raise ValueError("colors.%s: 'color' is missing" % key)
    if not isinstance(color, str):
        raise ValueError(
            "colors.%s: expected a color string or {color, dim}, got %r" % (key, color)
        )
    text = color.strip()
    if text.startswith("#"):
        code = hex_rgb(text)
    elif text.casefold() in NAMED_COLORS:
        code = NAMED_COLORS[text.casefold()]
    else:
        raise ValueError(
            "colors.%s: unknown color '%s' (names: %s, or #RRGGBB)"
            % (key, color, ", ".join(sorted(NAMED_COLORS)))
        )
    return (code, dim)


def build_kind_colors(overrides):
    """Merge the config file's `colors` overrides over the KIND_COLORS
    defaults. Returns (specs, warnings): specs maps EVERY group key to
    (code-or-None, dim); warnings are human-readable problems — an
    invalid override keeps its default (the display path must never
    die over a config typo)."""
    specs = dict(KIND_COLORS)
    warnings = []
    if not overrides:
        return specs, warnings
    for key in sorted(overrides):
        if key not in KIND_COLORS:
            warnings.append(
                "unknown color group '%s' (known: %s)"
                % (key, ", ".join(sorted(KIND_COLORS)))
            )
            continue
        try:
            specs[key] = _parse_color_spec(key, overrides[key])
        except ValueError as exc:
            warnings.append(str(exc))
    return specs, warnings


def build_palette(enabled=True, colors=None):
    """(Palette, warnings): the palette with the config file's `colors`
    overrides merged over the KIND_COLORS defaults (plan 2026-12-30
    object-colors §3). `colors` is the raw block (dict or None); a
    missing/empty block silently yields the defaults. Single invalid
    specs keep their default and surface in `warnings` — the caller
    prints them to stderr."""
    specs, warnings = build_kind_colors(colors)
    return Palette(enabled=enabled, colors=specs), warnings


def color_key(kind, masterdata_sub=""):
    """The KIND_COLORS group of a LOCATION kind (the prompt/pwd segments).
    A /masterdata/pcats entry IS a part category (category color), every
    other master-data entry is an md entry; everything else that is not
    an object kind is a folder."""
    if kind == "masterdata-entry":
        return "category" if masterdata_sub == "pcats" else "md"
    if kind in KIND_COLORS and kind != "folder":
        return kind
    return "folder"


def child_color_key(kind, masterdata_sub=""):
    """The KIND_COLORS group of the entries below a location kind (the
    plain `ls` / `list *` names)."""
    if kind == "masterdata-sub":
        return "category" if masterdata_sub == "pcats" else "md"
    return CHILD_COLOR_KEYS.get(kind, "folder")


class Palette:
    def __init__(self, enabled=True, colors=None):
        self.enabled = enabled
        # kind group -> (ANSI code or None, dim); the config overrides
        # are merged in by build_kind_colors (build_palette wires it)
        self.colors = dict(KIND_COLORS) if colors is None else colors

    def c(self, code, text):
        if not self.enabled:
            return text
        return code + text + RESET

    def blue(self, text):
        return self.c(BLUE, text)

    def orange(self, text):
        return self.c(ORANGE, text)

    def green(self, text):
        return self.c(GREEN, text)

    def red(self, text):
        return self.c(RED, text)

    def gray(self, text):
        return self.c(GRAY, text)

    def bold(self, text):
        return self.c(BOLD, text)

    def dim(self, text):
        return self.c(DIM, text)

    def italic(self, text):
        return self.c(ITALIC, text)

    def for_kind(self, kind, text):
        """Render `text` in the color of a KIND_COLORS group. Unknown
        kinds and disabled groups (code None) render plain."""
        spec = self.colors.get(kind)
        if not spec:
            return text
        code, dim = spec
        if code is None:
            return text
        return self.c(code + (DIM if dim else ""), text)


def colorize_path(pal, loc, last=None):
    """Render a location path segment by segment in the object-kind
    colors (the prompt / `pwd` source). `last` (not None) abbreviates to
    the last N segments with a `…/` prefix (the REPL prompt). The kinds
    come from `Location.seg_kinds()`; a missing/short list leaves the
    segment plain."""
    segs = loc.segments
    if not segs:
        return "/"
    kinds = list(loc.seg_kinds())
    prefix = ""
    if last is not None and len(segs) > last:
        prefix = "…/"
        segs = segs[-last:]
        kinds = kinds[-last:]
    else:
        prefix = "/"
    kinds += [None] * (len(segs) - len(kinds))
    return prefix + "/".join(
        pal.for_kind(k, s) if k else s for k, s in zip(kinds, segs)
    )


def _visible_length(text):
    # ANSI SGR escapes must NOT count towards column width: render_table
    # pads pre-colored cells with this, so counting the escape codes would
    # shift every column after a colored cell (found in the round-3 test).
    return len(_ANSI_RE.sub("", str(text)))


def readline_wrap(text):
    """Wrap every ANSI SGR escape in `text` with readline's non-printing
    markers (\\001 ... \\002) so readline measures the string at its
    VISIBLE width.

    readline (unlike the terminal) does not know that escape bytes produce
    no columns: an unmarked colored prompt is counted at its RAW length, so
    every later redisplay — history recall (UP), arrow-key editing, line
    wrapping — is positioned against the wrong width and leaves stale
    characters on screen (the 2026-12-31 history-recall garble: the
    recalled entry appeared appended to the old line instead of replacing
    it, while the executed buffer was always correct). ONLY for strings
    handed to readline as a prompt — \\001/\\002 are control characters
    and must never reach ordinary output (`pwd`, listings, tables)."""
    return _ANSI_RE.sub(lambda m: "\001" + m.group(0) + "\002", text)


def render_table(pal, headers, rows):
    """Fixed-width table; cells are pre-colored strings (colors do not count
    towards column width - pass plain text for width calc via `plain` rows)."""
    if not rows:
        return pal.dim("(empty)")
    plain = [[str(cell) for cell in row] for row in rows]
    widths = []
    for i, header in enumerate(headers):
        width = len(header)
        for row in plain:
            if i < len(row):
                width = max(width, _visible_length(row[i]))
        widths.append(width)

    def line(cells):
        parts = []
        for i, cell in enumerate(cells):
            # fixed one-space separator + full column padding: a cell that
            # exactly fills its column must still be separated (the old
            # max(pad, 1) let it swallow the separator and shifted the
            # following columns by one)
            if i < len(widths):
                pad = widths[i] - _visible_length(cell) + 1
            else:
                pad = 1
            parts.append(str(cell) + " " * pad)
        return "".join(parts).rstrip()

    out = [pal.blue(pal.bold(line(headers)))]
    for row in rows:
        out.append(line(row))
    return "\n".join(out)


COMPLIANCE_COLORS = {
    "reviewed_conform": "green",
    "auto_conform": "green",
    "conform": "green",  # legacy aggregate value, defensive mapping
    "unknown": "orange",
    "non_conform": "red",
    "not_applicable": "gray",
}


def compliance_badge(pal, status):
    status = status or "unknown"
    color = COMPLIANCE_COLORS.get(status, "orange")
    mark = {"green": "●", "orange": "○", "red": "✖", "gray": "-"}.get(color, "?")
    return getattr(pal, color)(mark + " " + status)


def status_cell(pal, value):
    """Color helper for generic status-ish strings (unknown = orange)."""
    if value in (None, "", 0):
        return pal.gray("-")
    text = str(value)
    if text.casefold() == "unknown":
        return pal.orange(text)
    return text


def qty_text(pal, quantity):
    try:
        qty = float(quantity)
    except (TypeError, ValueError):
        return ""
    if qty == 1:
        return ""
    label = ("%g" % qty).replace(".", ",")
    return " " + pal.orange("×" + label)


def render_tree(pal, lines):
    return "\n".join(lines)


def kv_table(pal, pairs, italic_keys=None):
    """Attribute table with a fixed label column (like the web detail pane).
    Keys listed in `italic_keys` render entirely in italic — `get` uses this
    for inherited/read-only fields (id, part_ipn, mimeType, …); everything
    else keeps the gray-label + plain-value look."""
    italic_keys = italic_keys or ()
    pairs = [(str(k), v if v not in (None, "") else pal.gray("-")) for k, v in pairs]
    width = max([len(k) for k, _ in pairs] + [10])
    out = []
    for key, value in pairs:
        if key in italic_keys:
            out.append(pal.italic(key.ljust(width) + "  " + str(value)))
        else:
            out.append(pal.gray(key.ljust(width)) + "  " + str(value))
    return "\n".join(out)


def error(pal, message):
    return pal.red("error: ") + message


def warning(pal, message):
    return pal.orange("warning: ") + message
