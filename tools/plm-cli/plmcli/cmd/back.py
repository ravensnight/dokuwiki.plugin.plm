"""The 'back' command: return to the previously visited location."""

from .command import Command
from .cd import cmd_cd


def cmd_back(sess, args, flags):
    """'back' shares cmd_cd but is invoked without arguments - an empty
    target would be a bare 'cd' (to root). Delegate to the '-' branch."""
    cmd_cd(sess, ["-"], flags)


COMMANDS = [
    Command(
        name="back",
        handler=cmd_back,
        description="return to the previously visited location",
        usage="back",
        repl_only=True,
        example="back",
        detail="Alias for 'cd -' (location stack, like bash 'cd -').",
        context="any",
    ),
]
