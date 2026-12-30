"""The 'pwd' command: print the full current path."""

from ..display import colorize_path
from ..session import emit
from .command import Command
from .errors import UsageError


def cmd_pwd(sess, args, flags):
    if args:
        raise UsageError("pwd takes no arguments")
    # the segments carry their object-kind colors (plan 2026-12-30
    # object-colors); the JSON data object stays the plain path
    emit(sess, colorize_path(sess.pal, sess.location), json_data={"path": sess.location.path})


COMMANDS = [
    Command(
        name="pwd",
        handler=cmd_pwd,
        description="print the full current path",
        path_first=True,
        example="pwd",
        detail=(
            "The prompt abbreviates long paths to the last 3 segments; pwd "
            "always shows the full path."
        ),
        context="any",
    ),
]
