"""Command handlers, one file per command.

Each module defines its handler function(s) plus a `COMMANDS` list of
`Command` specs (the `Command` dataclass lives in the self-contained
`.command` module); `__init__` aggregates them into the `COMMANDS` list
imported by `plmcli.session` (the original registry order is preserved
so the help output is unchanged).

Import rule: a module in this package may import shared names from
`..session`, but only those defined *above* the `from .cmd import ...`
line in `session.py` (the cmd package is imported while that module is
still initializing). The error types (the CommandError hierarchy) live in
the self-contained `.errors` module and are imported from there, not from
`..session`.
"""

from .list import COMMANDS as _LIST
from .cd import COMMANDS as _CD
from .back import COMMANDS as _BACK
from .pwd import COMMANDS as _PWD
from .get import COMMANDS as _GET
from .tree import COMMANDS as _TREE
from .set import COMMANDS as _SET
from .create import COMMANDS as _CREATE
from .delete import COMMANDS as _DELETE
from .upload import COMMANDS as _UPLOAD
from .assign import COMMANDS as _ASSIGN
from .search import COMMANDS as _SEARCH
from .refresh import COMMANDS as _REFRESH
from .config_cmd import COMMANDS as _CONFIG
from .local import COMMANDS as _LOCAL
from .help import COMMANDS as _HELP
from .exit import COMMANDS as _EXIT

COMMANDS = (
    _LIST
    + _CD
    + _BACK
    + _PWD
    + _GET
    + _TREE
    + _SET
    + _CREATE
    + _DELETE
    + _UPLOAD
    + _ASSIGN
    + _SEARCH
    + _REFRESH
    + _CONFIG
    + _LOCAL
    + _HELP
    + _EXIT
)
