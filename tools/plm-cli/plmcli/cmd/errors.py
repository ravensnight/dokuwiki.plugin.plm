"""Command error types: the CommandError hierarchy + the API error mapping.

Every command failure is a CommandError (or subclass) carrying an exit code
(0 ok / 1 usage / 2 auth / 3 not found / 4 API error); the REPL and the
single-shot mode both translate it into the process exit code.

Self-Containment rule (circular import): this module must NOT import
anything from `..commands`. It is imported by the `cmd/` modules while
`plmcli.commands` is still initializing (via `from .cmd import COMMANDS`
at the bottom of that module), and `commands.py` itself only imports from
here *after* that same line.
"""


class CommandError(Exception):
    """Base error with an exit code."""

    code = 1

    def __init__(self, message, hint=None):
        super().__init__(message)
        self.message = message
        self.hint = hint


class UsageError(CommandError):
    code = 1


class AuthError(CommandError):
    code = 2

    def __init__(self, message="authentication failed (HTTP 401)", hint=None):
        super().__init__(
            message, hint or "check --user/--password, $PLM_CLI_USER/$PLM_CLI_PASSWORD"
        )


class NotFoundError(CommandError):
    code = 3


class ApiFailure(CommandError):
    code = 4


class ExitRequested(CommandError):
    """Raised by 'exit'/'quit'; the shell treats it as a clean end."""

    code = 0


def raise_from_api(exc):
    """Map an api.ApiError to the matching CommandError."""
    if exc.status == 401:
        raise AuthError()
    if exc.status == 403:
        raise ApiFailure(
            exc.message,
            hint="this operation requires the 'plm_author' group (read-only user?)",
        )
    if exc.status == 404:
        raise NotFoundError(exc.message)
    raise ApiFailure(exc.message)
