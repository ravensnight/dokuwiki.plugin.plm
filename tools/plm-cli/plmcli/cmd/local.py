"""The 'install' / 'uninstall' pair: manage the local 'plm' entry script."""

from ..session import emit
from .command import Command
from .errors import UsageError
from ..install import InstallError
from ..install import install as install_tool
from ..install import remove as remove_tool


def cmd_install(sess, args, flags):
    try:
        result = install_tool(target=flags.get("target") or None)
    except InstallError as exc:
        raise UsageError(exc.message, exc.hint)
    pal = sess.pal
    text = pal.green("installed ") + pal.blue(result.get("installed"))
    if result.get("pathWarning"):
        text += "\n" + pal.orange(result["pathWarning"])
    emit(sess, text, json_data=result)


def cmd_uninstall(sess, args, flags):
    try:
        result = remove_tool(target=flags.get("target") or None)
    except InstallError as exc:
        raise UsageError(exc.message, exc.hint)
    pal = sess.pal
    emit(sess, pal.green("removed ") + pal.blue(result.get("removed")), json_data=result)


COMMANDS = [
    Command(
        name="install",
        handler=cmd_install,
        description="install the 'plm' entry script (local only, no auth)",
        usage="install [--target DIR]",
        example="install --target ~/.local/bin",
        detail=(
            "Writes a small executable shim into the target directory "
            "(default ~/.local/bin) that points at this source tree and is "
            "executable as 'plm'. Purely a file operation - no server access "
            "and no configuration needed."
        ),
        flags=(("target", True, None),),
        local=True,
        context="any",
    ),
    Command(
        name="uninstall",
        handler=cmd_uninstall,
        description="uninstall the installed 'plm' entry script",
        usage="uninstall [--target DIR]",
        example="uninstall",
        detail="Deletes the installed shim (default ~/.local/bin/plm).",
        flags=(("target", True, None),),
        local=True,
        context="any",
    ),
]
