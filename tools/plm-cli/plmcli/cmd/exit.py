"""The 'exit'/'quit' command: leave the interactive shell."""

from ..commands import Command
from .errors import ExitRequested


def cmd_exit(sess, args, flags):
    raise ExitRequested()


COMMANDS = [
    Command(
        name="exit",
        handler=cmd_exit,
        description="leave the interactive shell",
        aliases=("quit",),
        repl_only=True,
        example="exit",
        context="any",
    ),
]
