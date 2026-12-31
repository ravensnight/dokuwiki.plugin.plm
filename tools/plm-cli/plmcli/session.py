"""Session infrastructure, command registry and dispatch.

The handlers live in the `plmcli.cmd` package (one file per command), the
error types (the CommandError hierarchy + `raise_from_api`) live in
`plmcli.cmd.errors`, and the `Command` dataclass (the command spec) lives
in `plmcli.cmd.command`. This module is the switch around them: the
`Session` data structure, flag parsing, output emission, the confirm
helpers for state-changing requests, the render helpers shared by several
handlers, and the `dispatch` shared by the REPL and the single-shot mode.
The REGISTRY (assembled at the bottom) is the single source of truth for
the help output, the tab completer, the context validation and the
dispatch — a command without a registry entry does not exist.

Import rules:
- Every name the `cmd/` modules import from here must be defined *above*
  the `from .cmd import ...` block at the bottom of this file (the cmd
  modules are imported while this module is still initializing).
- The error types are NOT imported from here by the `cmd/` modules —
  they come from `.cmd.errors` (self-contained, see that module's
  docstring). The `from .cmd.errors import ...` line below must stay
  *after* `from .cmd import COMMANDS`: importing the errors submodule
  first would trigger the `cmd` package __init__, which imports the
  command modules, which need the names defined above.
- The `Command` dataclass is deliberately NOT imported here: this module
  only *uses* command objects (from the REGISTRY) and never references
  the class, so importing it would add nothing but a cycle risk.
"""

import json
import os
from dataclasses import dataclass

from .api import ApiError
from .display import compliance_badge, render_table
from .location import ModelError, NotFound


# -- session data structure --------------------------------------------------


@dataclass
class Session:
    model: object
    pal: object
    config: object
    location: object
    resolved: dict
    json_out: bool = False
    confirm: object = None  # REPL passes a confirmation callable, single-shot None
    repl: bool = False  # True in the interactive shell (gates repl-only commands)
    back_stack: list = None  # location history for 'cd -'/'back' (REPL only)
    target_peek: bool = False  # True while a `set <target>` peek runs (the
    # session stays put: rename fields report the new path instead of
    # rewriting the location — cmd/set.py, plan 2026-12-31 set-fields)


def emit(sess, text=None, json_data=None):
    """Print raw JSON in --json mode (when json_data is available),
    otherwise the formatted text."""
    if sess.json_out and json_data is not None:
        print(json.dumps(json_data, indent=2, ensure_ascii=False))
        return
    if text is not None:
        print(text)
    elif json_data is not None:
        print(json.dumps(json_data, indent=2, ensure_ascii=False))


def parse_flags(cmd, tokens):
    """Split tokens into (positional_args, flags_dict) per the command's
    flag schema. Raises UsageError on unknown flags or missing values."""
    specs = {f[0]: f for f in cmd.flags}
    shorts = {f[3]: f for f in cmd.flags if len(f) > 3}
    args = []
    flags = {f[0]: f[2] for f in cmd.flags}
    end_flag = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not end_flag and tok == "--":
            end_flag = True
        elif (
            not end_flag
            and tok.startswith("-")
            and not tok.startswith("--")
            and len(tok) == 2
        ):
            # short alias: -l (single letter, no dashes-prefix collision)
            spec = shorts.get(tok[1])
            if spec is None:
                raise UsageError(
                    "unknown flag %s for '%s'" % (tok, cmd.name),
                    "try 'help %s'" % cmd.name,
                )
            if spec[1]:
                i += 1
                if i >= len(tokens):
                    raise UsageError("flag --%s needs a value" % spec[0])
                flags[spec[0]] = tokens[i]
            else:
                flags[spec[0]] = True
        elif not end_flag and tok.startswith("--") and len(tok) > 2:
            name = tok[2:]
            has_eq = "=" in name
            if has_eq:
                name, value = name.split("=", 1)
            spec = specs.get(name)
            if spec is None:
                raise UsageError(
                    "unknown flag --%s for '%s'" % (name, cmd.name),
                    "try 'help %s'" % cmd.name,
                )
            if spec[1]:
                if has_eq:
                    flags[name] = value
                else:
                    i += 1
                    if i >= len(tokens):
                        raise UsageError("flag --%s needs a value" % name)
                    flags[name] = tokens[i]
            else:
                if has_eq:
                    raise UsageError("flag --%s takes no value" % name)
                flags[name] = True
        else:
            args.append(tok)
        i += 1
    return args, flags


# -- small render helpers shared by several handlers -----------------------


def _size(value):
    try:
        size = int(value)
    except (TypeError, ValueError):
        return "-"
    if size < 1024:
        return "%d B" % size
    if size < 1024 * 1024:
        return "%.1f KiB" % (size / 1024.0)
    return "%.1f MiB" % (size / (1024.0 * 1024.0))


def _cat_name(model, category_id):
    cat = model.category_by_id(category_id)
    return cat.get("name") if cat else ""


def _status_name(model, status_id):
    for status in model.statuses():
        if status.get("id") == status_id:
            return status.get("name")
    return status_id or ""


def _root_label(model, variant):
    try:
        root = model.revision_by_id(variant.get("revisionId"))
        return "%s/%s" % (root.get("part_ipn"), root.get("revisionTag"))
    except NotFound:
        return "id %s" % variant.get("revisionId")


def _compliance_table(pal, model, rev, node=None):
    """Status + comment per regulation; `node` (BOM context) adds the
    calculated aggregate column."""
    cat = model.category_by_id(rev.get("part_categoryId"))
    rows = []
    for i, reg in enumerate(("rohs", "reach")):
        required = "yes" if (cat or {}).get(reg + "Required", 1) else "no"
        status = rev.get(reg + "Status") or "unknown"
        comment = rev.get(reg + "Comment") or ""
        row = [
            reg.upper(),
            required,
            compliance_badge(pal, status),
            pal.dim(comment) if comment else pal.gray("-"),
        ]
        if node is not None:
            row.append(compliance_badge(pal, node.get(reg + "Agg")))
        rows.append(row)
    headers = ["REGULATION", "REQUIRED", "STATUS", "COMMENT"]
    if node is not None:
        headers.append("CALCULATED")
    return render_table(pal, headers, rows)


def _require_revision(sess):
    """The revision object of the current location (UsageError outside a
    revision context, NotFoundError when no revision object is resolved)."""
    if not sess.location.in_revision:
        raise UsageError(
            "this command needs a revision context",
            "cd into /parts/<category>/<ipn>/revs/<tag>, <rev>/assigned, "
            "<rev>/used-in or a BOM/product tree revision first",
        )
    rev = sess.model.revision_context(sess.resolved)
    if rev is None:
        raise NotFoundError("no revision object for the current location")
    return rev


def _resolve_doc_category(model, value):
    """Name -> id via the documentcategories cache; numeric ids pass through.
    Unknown names are an error with the list of available categories (no
    silent fallback to 'Other')."""
    value = value.strip()
    if value.isdigit():
        return int(value)
    cats = model.doc_categories()
    for cat in cats:
        if (cat.get("name") or "").casefold() == value.casefold():
            return cat.get("id")
    raise UsageError(
        "unknown document category '%s'" % value,
        "available: %s" % ", ".join(c.get("name") or "" for c in cats),
    )


# -- confirm helpers (state-changing requests) ------------------------------


def _put_with_confirm(sess, path, payload):
    if sess.confirm is not None:
        print("PUT %s  %s" % (path, json.dumps(payload)))
        answer = input("Proceed? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise UsageError("aborted")
    try:
        return sess.model.client.put_json(path, payload)
    except ApiError as exc:
        raise_from_api(exc)


def _post_json_with_confirm(sess, path, payload):
    """JSON POST with the same confirm gate as _put_with_confirm (the
    create route shape: POST content/<view> with a JSON body)."""
    if sess.confirm is not None:
        print("POST %s  %s" % (path, json.dumps(payload)))
        answer = input("Proceed? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise UsageError("aborted")
    try:
        return sess.model.client.post_json(path, payload)
    except ApiError as exc:
        raise_from_api(exc)


def _delete_with_confirm(sess, path, prompt=None):
    """DELETE content/<view>/<id> with the confirm gate (REPL). The caller
    builds the question (what is deleted, cascade note); prompt=None skips
    the gate (single-shot with --yes, or --yes given in the REPL)."""
    if sess.confirm is not None and prompt is not None:
        print(prompt)
        answer = input("Proceed? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise UsageError("aborted")
    try:
        return sess.model.client.delete(path)
    except ApiError as exc:
        raise_from_api(exc)


def _post_with_confirm(sess, path, file_path, fields, display_name):
    if sess.confirm is not None:
        try:
            size = os.path.getsize(file_path)
        except OSError:
            size = "?"
        extra = "  category=%s" % fields["category"] if fields else ""
        print("POST %s  file=%s (%s bytes)%s" % (path, display_name, size, extra))
        answer = input("Proceed? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise UsageError("aborted")
    try:
        return sess.model.client.post_multipart(
            path, file_path, fields, filename=display_name
        )
    except ApiError as exc:
        raise_from_api(exc)


def _refresh_resolved(sess):
    """Re-resolve the current location into sess.resolved after a write.

    The context dict is a snapshot taken when the location was entered
    (cd / single-shot resolve); client.clear_caches() alone would leave
    `get` showing the pre-write state until the next cd. Failures keep
    the old context - the write itself already succeeded."""
    try:
        sess.resolved = sess.model.resolve(sess.location)
    except (ModelError, ApiError):
        pass


# -- registry (assembled from the cmd/ package) -----------------------------
# NOTE: every name the cmd/ modules import from this module is defined above
# this line. Keep it that way.

# RoHS/REACH status enum (mirrors the plugin's plm_part_revision values).
# The compliance commands (round 3) and the compliance table builder share
# this tuple.
COMPLIANCE_STATUSES = ("unknown", "auto_conform", "reviewed_conform", "non_conform")


from .cmd import COMMANDS  # noqa: E402

# Import rule (see module docstring): the error types come from the cmd
# package and this line must stay *after* `from .cmd import COMMANDS`.
from .cmd.errors import (  # noqa: E402
    NotFoundError,
    UsageError,
    raise_from_api,
)

REGISTRY = list(COMMANDS)


# -- dispatch helpers (REPL + single-shot share these) ----------------------


def find_command(name):
    for cmd in REGISTRY:
        if name == cmd.name or name in cmd.aliases:
            return cmd
    return None


def match_command(tokens):
    """Match a token list against the registry (longest name wins).
    Returns (cmd, rest_tokens) or (None, None)."""
    best = None
    best_len = 0
    for cmd in REGISTRY:
        for name in (cmd.name,) + tuple(cmd.aliases):
            parts = name.split(" ")
            if len(parts) <= len(tokens) and tokens[: len(parts)] == parts:
                if len(parts) > best_len:
                    best, best_len = cmd, len(parts)
    if best is None:
        return None, None
    return best, tokens[best_len:]


def check_context(cmd, sess):
    """Validate the current location against the command's context."""
    if cmd.context == "revision" and not sess.location.in_revision:
        raise UsageError(
            "'%s' needs a revision context" % cmd.name,
            "cd into /parts/<category>/<ipn>/revs/<tag>, <rev>/assigned, "
            "<rev>/used-in or a BOM/product tree revision first",
        )


def dispatch(sess, tokens):
    """Match + validate + run one command line. Shared by the REPL and the
    single-shot mode. `tokens` is the full typed command (name + rest).
    Raises a CommandError (or subclass) on failure; `ExitRequested` is a
    CommandError with code 0 (clean shell exit)."""
    if not tokens:
        return
    cmd, rest = match_command(tokens)
    if cmd is None:
        raise UsageError(
            "unknown command '%s'" % tokens[0],
            "commands: %s" % ", ".join(sorted(c.name for c in REGISTRY)),
        )
    # `<cmd> --help|-h` routes to that command's own detail help — the
    # same rewrite as cli.py::_route_command_help (which only covers the
    # single-shot mode, where argparse would swallow --help first). No
    # command defines its own -h/--help flag, so the rewrite is
    # conflict-free; `help --help` shows help for help (same rewrite as
    # the single-shot `_route_command_help`, which maps it to
    # `help help`).
    if rest and any(t in ("-h", "--help") for t in rest):
        cmd, rest = match_command(["help", cmd.name])
    if cmd.repl_only and not sess.repl:
        raise UsageError(
            "'%s' is only available in the interactive shell" % cmd.name,
            "run 'plm' without arguments for the REPL",
        )
    args, flags = parse_flags(cmd, rest)
    check_context(cmd, sess)
    try:
        cmd.handler(sess, args, flags)
    except ApiError as exc:
        raise_from_api(exc)
    except NotFound as exc:
        raise NotFoundError(str(exc))
    except ModelError as exc:
        raise UsageError(str(exc), "try 'list' to see where you can go")
