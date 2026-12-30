"""The 'config' command: show the effective configuration (password masked)."""

from ..session import emit
from .command import Command
from .errors import UsageError
from ..display import kv_table


def cmd_config(sess, args, flags):
    if args:
        raise UsageError("config takes no arguments")
    pal, cfg = sess.pal, sess.config
    text = kv_table(
        pal,
        [
            ("url", cfg.url or "(not set)"),
            ("user", cfg.user or "(not set)"),
            ("password", cfg.password_masked if cfg.password else "(not set)"),
            ("config file", cfg.config_file or "(none)"),
            ("insecure", "yes" if cfg.insecure else "no"),
            ("json", "yes" if cfg.json_output else "no"),
        ],
    )
    emit(
        sess,
        text,
        json_data={
            "url": cfg.url,
            "user": cfg.user,
            "password": cfg.password_masked if cfg.password else None,
            "config_file": cfg.config_file,
            "insecure": cfg.insecure,
            "json": cfg.json_output,
        },
    )


COMMANDS = [
    Command(
        name="config",
        handler=cmd_config,
        description="show the effective configuration (password masked)",
        path_first=True,
        example="config",
        detail=(
            "The merged result of CLI arguments, PLM_CLI_* environment "
            "variables and the config file (precedence: CLI > env > file). "
            "The password is never shown in plain text."
        ),
        context="any",
    ),
]
