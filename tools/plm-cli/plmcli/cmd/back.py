"""The 'back' command: return to the previously visited location."""

from ..commands import Command
from .cd import cmd_cd

COMMANDS = [
    Command(
        name="back",
        handler=cmd_cd,
        description="return to the previously visited location",
        usage="back",
        repl_only=True,
        example="back",
        detail="Alias for 'cd -' (location stack, like bash 'cd -').",
        context="any",
    ),
]
