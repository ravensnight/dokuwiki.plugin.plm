"""CLI entry point: argument parsing, REPL bootstrap, single-shot dispatch.

Two modes (plan §1):
  plm                          -> interactive shell (persistent location)
  plm <command> [path] [flags] -> single-shot (same command logic, no state)

The global flags are parsed by argparse; the command line itself (name +
path + command flags) is handed to the shared `dispatch()` from session.py,
which is also what the REPL uses. For path_first commands the first
positional argument of the single-shot line is the location path
(consumed here, resolved against the root); the remaining tokens are the
command's own arguments.

Local commands (install/uninstall) run before config/auth is touched (plan
§5): they are pure file operations.
"""

import argparse
import sys

from . import __version__
from .api import ApiError
# Order matters (circular import): `.session` first — it pulls in the cmd
# package (and with it `.cmd.errors`); importing `.cmd.errors` before
# `.session` would start the cmd package while session.py has not run yet.
from .session import REGISTRY, Session, dispatch, find_command, match_command
from .cmd.errors import (
    CommandError,
    NotFoundError,
    UsageError,
    raise_from_api,
)
from .config import Config, ConfigError, load as load_config
from .display import Palette, build_palette, render_table
from .location import Location, ModelError, NotFound, join_path
from .model import Model

PROG = "plm"


# -- help (generated from the command registry, same as `help` in the shell) --


def _command_rows(pal):
    """Same rows as `help` in the shell (mirrors cmd_help, kept in sync)."""
    rows = []
    for cmd in REGISTRY:
        row = [pal.blue(cmd.name)]
        if cmd.aliases:
            row.append(", ".join(cmd.aliases))
        else:
            row.append("")
        row.append(cmd.context)
        row.append(cmd.description)
        rows.append(row)
    return rows


def _help_text(pal):
    table = render_table(
        pal, ["COMMAND", "ALIASES", "CONTEXT", "DESCRIPTION"], _command_rows(pal)
    )
    return (
        "%s %s - PLM console client\n" % (PROG, __version__)
        + "\n"
        + "A filesystem-style console for the PLM REST API: navigate parts, "
        "products,\n"
        + "variants and BOMs like directories; list and read data; search.\n"
        + "\n"
        + "usage:\n"
        + "  %s                    start the interactive shell\n" % PROG
        + "  %s <command> [path] [flags]   run one command and exit "
        "(single-shot)\n" % PROG
        + "\n"
        + "  path: the location to operate on, e.g. "
        "/parts/<category>/<ipn>/revs/<tag> (absolute, or\n"
        + "  relative to /). For path_first commands it comes before the "
        "command's\n"
        + "  own arguments (e.g. %s get \"/parts/ELP/IPN-A1/revs/Rev. A\" "
        "part_ipn).\n"
        % PROG
        + "\n"
        + "global flags:\n"
        + "  -h, --help         show this help (generated from the command "
        "registry)\n"
        + "  --config <file>    config file (default: $PLM_CLI_CONFIG or "
        "~/.config/plm-cli/config.json)\n"
        + "  --url <url>        wiki base URL (default: $PLM_CLI_URL or the "
        "config file)\n"
        + "  --user <user>      user name (default: $PLM_CLI_USER or the "
        "config file)\n"
        + "  --password <pass>  password - visible in the process list! "
        "prefer $PLM_CLI_PASSWORD\n"
        + "  --json             raw JSON output instead of formatted text\n"
        + "  --no-color         disable ANSI colors\n"
        + "  --insecure         skip TLS certificate verification (local "
        "self-signed wikis)\n"
        + "\n"
        + "commands:\n"
        + table
        + "\n"
        + "\n"
        + "%s help <command>  for details on one command\n" % PROG
        + "exit codes: 0 ok · 1 usage · 2 auth (401) · 3 not found · "
        "4 API error"
    )


class _HelpAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        pal = Palette(enabled=sys.stdout.isatty())
        print(_help_text(pal))
        raise SystemExit(0)


def _build_parser():
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="PLM console client (filesystem-style navigation)",
        add_help=False,
    )
    parser.add_argument(
        "-h",
        "--help",
        action=_HelpAction,
        nargs=0,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--config",
        metavar="FILE",
        help="config file (default: $PLM_CLI_CONFIG or "
        "~/.config/plm-cli/config.json)",
    )
    parser.add_argument(
        "--url",
        metavar="URL",
        help="wiki base URL (default: $PLM_CLI_URL or the config file)",
    )
    parser.add_argument(
        "--user", metavar="USER", help="user name (default: $PLM_CLI_USER "
        "or the config file)"
    )
    parser.add_argument(
        "--password",
        metavar="PASSWORD",
        help="password (visible in the process list! prefer "
        "$PLM_CLI_PASSWORD)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="raw JSON output instead of formatted text",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable ANSI colors",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="skip TLS certificate verification (local self-signed wikis)",
    )
    # No `command` positional on purpose: argparse with a nargs="*" positional
    # drops the remaining positionals when a global flag appears anywhere in
    # the command line (verified: parse_args(['get','--json','/parts/x'])
    # fails, parse_args(['get','/parts/x']) works). We therefore parse only
    # the global flags with parse_known_args() and keep every other token,
    # in order, as the command line (see main()).
    return parser


# -- single-shot helpers ------------------------------------------------------


def _extract_path(cmd, rest):
    """For path_first commands: the first positional token of `rest` is the
    location path (documented grammar: `<command> [path] [flags]`). We scan
    so that a value belonging to a preceding flag is never mistaken for the
    path. Returns (path or None, tokens_without_path)."""
    specs = {f[0]: f for f in cmd.flags}
    shorts = {f[3]: f for f in cmd.flags if len(f) > 3}
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == "--":
            # everything after `--` is positional (mirrors parse_flags)
            i += 1
            if i < len(rest):
                return rest[i], rest[:i] + rest[i + 1:]
            return None, rest
        if tok.startswith("--") and len(tok) > 2:
            name = tok[2:].split("=", 1)[0]
            spec = specs.get(name)
            if spec is not None and spec[1] and "=" not in tok:
                i += 2  # flag takes a value: skip flag and value
                continue
            i += 1
            continue
        if (
            tok.startswith("-")
            and not tok.startswith("--")
            and len(tok) == 2
        ):
            # short flag (e.g. -l, -o part): never a path (a leading '-'
            # token is a flag, never a location); parse_flags validates/raises
            # on it. A value-taking short flag (-o part) must skip its
            # value too, or the value would be mistaken for the path.
            spec = shorts.get(tok[1])
            i += 2 if (spec is not None and spec[1]) else 1
            continue
        if tok in ("*", "**"):
            # the stars are arguments, never paths (`plm list '*'`,
            # plan 2026-12-30-plm-cli-ls-targets §3.7); other path_first
            # commands receive them in args and raise their normal usage
            # errors — for `list '**'` this is the hard-cut message
            return None, rest
        return tok, rest[:i] + rest[i + 1:]
    return None, rest


def _resolve_target(model, path):
    """Resolve a single-shot path argument into (Location, context).
    Relative paths are taken against the root location."""
    try:
        target = join_path("/", path)
        location = Location.parse(target)
        return location, model.resolve(location)
    except ApiError as exc:
        # path resolution triggers list fetches; map auth/API failures to the
        # shared error handling (401 -> exit 2, 403/500 -> exit 4, ...)
        raise_from_api(exc)
    except NotFound as exc:
        raise NotFoundError(str(exc))
    except ModelError as exc:
        raise UsageError(
            str(exc), "locations start with /parts, /bom, /products or a "
            "master data folder (see 'list /')"
        )


def _run(sess, tokens):
    """Dispatch one command line; return the exit code."""
    try:
        dispatch(sess, tokens)
        return 0
    except CommandError as exc:
        pal = sess.pal
        if exc.code != 0:  # ExitRequested: clean end (REPL-only in practice)
            print(pal.red("error: %s" % exc.message), file=sys.stderr)
            if exc.hint:
                print(pal.dim("hint: %s" % exc.hint), file=sys.stderr)
        return exc.code


# -- main ---------------------------------------------------------------------


def _route_command_help(argv):
    """`<command> --help|-h` routes to that command's own detail help.

    Without this, argparse swallows --help anywhere in the line and shows
    the global help (verified: `plm create --help` printed the global
    help). Only applies when the first token is not a global flag;
    multi-word command names are matched via match_command. The line is
    rewritten to `help <command>` — the normal help path, config handling
    included."""
    if not argv or argv[0].startswith("-"):
        return argv
    cmd, rest = match_command(argv)
    if cmd is not None and rest and any(t in ("-h", "--help") for t in rest):
        return ["help", cmd.name]
    return argv


def main(argv=None):
    """CLI entry point; returns the process exit code."""
    if argv is None:
        argv = sys.argv[1:]
    argv = _route_command_help(argv)
    args, unknown = _build_parser().parse_known_args(argv)
    pal = Palette(enabled=sys.stdout.isatty() and not args.no_color)

    if args.password:
        print(
            pal.orange(
                "warning: --password is visible in the process list (ps); "
                "prefer $PLM_CLI_PASSWORD"
            ),
            file=sys.stderr,
        )

    tokens = unknown

    # local commands (install/remove): pure file operations, run before
    # any config/auth handling (plan §5)
    cmd = find_command(tokens[0]) if tokens else None
    if cmd is not None and cmd.local:
        cfg = Config(json_output=args.json, color=pal.enabled)
        sess = Session(
            model=None,
            pal=pal,
            config=cfg,
            location=Location.parse("/"),
            resolved={},
            json_out=cfg.json_output,
            confirm=None,
            repl=False,
            back_stack=None,
        )
        return _run(sess, tokens)

    try:
        cfg = load_config(args)
    except ConfigError as exc:
        print(pal.red("error: ") + str(exc), file=sys.stderr)
        return 1

    # the config file's `colors` block overrides single object-kind color
    # groups (plan 2026-12-30 object-colors §3); invalid single specs keep
    # their default and warn here (once, before any command runs)
    pal, color_warnings = build_palette(enabled=cfg.color, colors=cfg.colors)
    for warning in color_warnings:
        print("warning: %s" % warning, file=sys.stderr)

    if not tokens:
        # interactive shell
        from .shell import Shell

        try:
            return Shell(cfg).run()
        except ConfigError as exc:
            print(pal.red("error: ") + str(exc), file=sys.stderr)
            return 1

    # single-shot: client + model (lazy API, root resolution is free)
    from .api import PlmClient

    try:
        client = PlmClient(cfg)
    except ConfigError as exc:
        print(pal.red("error: ") + str(exc), file=sys.stderr)
        return 1
    model = Model(client)
    location = Location.parse("/")
    resolved = model.resolve(location)

    # path_first commands: the first positional argument is the location
    # (match_command, not find_command - multi-word command names)
    matched, rest = match_command(tokens)
    if matched is not None and matched.path_first:
        path, rest = _extract_path(matched, rest)
        if path is not None:
            try:
                location, resolved = _resolve_target(model, path)
            except CommandError as exc:
                print(pal.red("error: %s" % exc.message), file=sys.stderr)
                if exc.hint:
                    print(pal.dim("hint: %s" % exc.hint), file=sys.stderr)
                return exc.code
        tokens = matched.name.split(" ") + rest

    sess = Session(
        model=model,
        pal=pal,
        config=cfg,
        location=location,
        resolved=resolved,
        json_out=cfg.json_output,
        confirm=None,  # single-shot: run directly (no confirmation)
        repl=False,
        back_stack=None,
    )
    return _run(sess, tokens)
