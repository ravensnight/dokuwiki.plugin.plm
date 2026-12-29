"""ANSI colors (plugin theme), table rendering, tree rendering, badges."""

import re

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# Theme colors (match the PLM web UI)
BLUE = "\033[38;2;87;157;255m"      # #579DFF  paths, links, headers
ORANGE = "\033[38;2;237;131;13m"    # #ED830D  accents, warnings, unknown
GREEN = "\033[38;2;46;125;50m"      # conform
RED = "\033[38;2;211;47;47m"        # non-conform
GRAY = "\033[38;2;130;130;130m"     # muted, not applicable
BOLD = "\033[1m"
DIM = "\033[2m"
ITALIC = "\033[3m"
RESET = "\033[0m"


class Palette:
    def __init__(self, enabled=True):
        self.enabled = enabled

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


def _visible_length(text):
    # ANSI SGR escapes must NOT count towards column width: render_table
    # pads pre-colored cells with this, so counting the escape codes would
    # shift every column after a colored cell (found in the round-3 test).
    return len(_ANSI_RE.sub("", str(text)))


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
