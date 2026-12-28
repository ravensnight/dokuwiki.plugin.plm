"""The 'refresh' command: clear the session caches."""

from ..session import emit
from .command import Command
from .errors import UsageError


def cmd_refresh(sess, args, flags):
    if args:
        raise UsageError("refresh takes no arguments")
    sess.model.client.clear_caches()
    emit(sess, "caches cleared", json_data={"cleared": True})


COMMANDS = [
    Command(
        name="refresh",
        handler=cmd_refresh,
        description="clear the session caches",
        repl_only=True,
        example="refresh",
        detail=(
            "Drops all cached list fetches (parts, revisions, products, ...) "
            "so the next command reads fresh data from the server."
        ),
        context="any",
    ),
]
