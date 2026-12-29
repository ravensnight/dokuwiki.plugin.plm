"""The 'help' command: all commands, or details for one."""

from ..session import emit
from .command import Command
from .errors import UsageError
from ..display import render_table

# NOTE: REGISTRY, find_command and match_command are defined in session.py
# *after* the `from .cmd import ...` line, so they must not be imported at
# module level here (the cmd package is imported while session.py is still
# initializing). Lazy import inside the handler instead.


def _command_json(cmd):
    return {
        "name": cmd.name,
        "aliases": list(cmd.aliases),
        "description": cmd.description,
        "usage": cmd.usage,
        "context": cmd.context,
        "flags": [
            {"name": f[0], "value": f[1], "default": f[2],
             **({"short": f[3]} if len(f) > 3 else {})}
            for f in cmd.flags
        ],
        "example": cmd.example,
        "write": cmd.write,
    }


def cmd_help(sess, args, flags):
    from ..session import REGISTRY, find_command, match_command

    if args:
        # match_command first: longest name wins, so 'help compliance set'
        # finds 'compliance set', not 'compliance'
        cmd, _rest = match_command(args)
        if cmd is None:
            cmd = find_command(args[0])
        if cmd is None:
            raise UsageError("unknown command '%s'" % " ".join(args), "try 'help' for the list")
        pal = sess.pal
        lines = [pal.bold(cmd.name) + pal.dim("  (aliases: %s)" % ", ".join(cmd.aliases) if cmd.aliases else "")]
        if cmd.usage:
            lines.append("  " + pal.blue(cmd.usage))
        if cmd.detail:
            lines.append("")
            lines.append(cmd.detail)
        if cmd.flags:
            lines.append("")
            lines.append(pal.bold("  flags:"))
            for f in cmd.flags:
                long_name, has_value, default = f[0], f[1], f[2]
                shown = "--%s %s" % (long_name, "<value>" if has_value else "")
                if len(f) > 3:
                    shown = "-%s, %s" % (f[3], shown)
                if default not in (None, False):
                    shown += pal.dim("  (default: %s)" % default)
                lines.append("    " + shown)
        if cmd.example:
            lines.append("")
            lines.append(pal.bold("  example:") + "\n" + pal.dim("    " + cmd.example))
        lines.append("")
        lines.append(
            pal.dim(
                "context: %s   write: %s"
                % (cmd.context, "yes" if cmd.write else "no")
            )
        )
        emit(sess, "\n".join(lines), json_data=_command_json(cmd))
        return
    pal = sess.pal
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
    emit(
        sess,
        render_table(pal, ["COMMAND", "ALIASES", "CONTEXT", "DESCRIPTION"], rows)
        + "\n"
        + pal.dim("'help <command>' for details"),
        json_data=[_command_json(c) for c in REGISTRY],
    )


COMMANDS = [
    Command(
        name="help",
        handler=cmd_help,
        description="show help: all commands, or details for one",
        aliases=("?",),
        usage="help [command]",
        example="help compliance set",
        detail=(
            "Without arguments: every command with its aliases, context and a "
            "short description. With a command name (or alias): usage, flags, "
            "description and example. Generated from the command registry, so "
            "it can never drift from the implementation."
        ),
        context="any",
    ),
]
