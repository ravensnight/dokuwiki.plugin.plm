"""The Command dataclass: the spec of one command in the registry.

Every cmd/ module defines its COMMANDS list of Command specs; the cmd
package __init__ aggregates them and plmcli.session turns that into the
REGISTRY (help output, tab completer, context validation, dispatch).

Self-Containment rule (circular import): this module must NOT import
anything from `..session`. It is imported by the `cmd/` modules while
`plmcli.session` is still initializing (via `from .cmd import COMMANDS`
at the bottom of that module).
"""

from dataclasses import dataclass


@dataclass
class Command:
    name: str
    handler: object
    description: str = ""
    aliases: tuple = ()
    usage: str = ""
    detail: str = ""
    example: str = ""
    context: str = "any"  # any | revision | bom
    # ((name, has_value, default) | (name, has_value, default, short), ...) -
    # the flag name carries NO leading dashes ("qty" for --qty; parse_flags
    # strips "--" before the lookup). The optional 4th element "short" is the
    # single-letter alias WITHOUT the dash ("l" for -l).
    flags: tuple = ()
    path_first: bool = False  # single-shot: first positional arg is the path
    write: bool = False  # state-changing -> confirm in the REPL
    local: bool = False  # no API/config needed
    repl_only: bool = False
