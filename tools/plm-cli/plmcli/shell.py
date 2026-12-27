"""Interactive REPL (persistent path state).

Prompt: `plm:<path>$` with the path abbreviated to its last 3 segments
(prefixed by `…`) when it has more than 3 segments; `pwd` always shows the
full path. Tab-completion is driven by the command registry (first word) and
the entries of the current location (later words). `cd -` / `back` use a
location stack. State-changing commands are confirmed by the handlers
(`Proceed? [y/N]`).
"""

import os

import readline

from . import __version__
from .commands import (
    REGISTRY,
    CommandError,
    ExitRequested,
    Session,
    dispatch,
)
from .location import ROOT_ENTRIES, Location
from .model import Model


HISTORY_PATH = os.path.join(
    os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")),
    "plm-cli",
    "history",
)


def _short_path(path):
    """Abbreviate to the last 3 segments with a `.../` prefix (plan §3)."""
    segments = [s for s in path.split("/") if s]
    if len(segments) <= 3:
        return path
    return "…/" + "/".join(segments[-3:])


class Shell:
    def __init__(self, config):
        self.config = config
        self.client = None
        self.model = None
        self.sess = None
        self._entry_cache = None  # (location.path -> entry tokens)
        self._last_code = 0

    # -- setup ------------------------------------------------------------

    def start(self):
        # Imported here so that PlmClient (which needs cfg.api_base and thus
        # the effective URL) is only built once the config is final.
        from .api import PlmClient

        self.client = PlmClient(self.config)
        self.model = Model(self.client)
        location = Location.parse("/")
        ctx = self.model.resolve(location)  # root: no API traffic
        self.sess = Session(
            model=self.model,
            pal=self.pal,
            config=self.config,
            location=location,
            resolved=ctx,
            json_out=self.config.json_output,
            confirm=True,  # handlers confirm state-changing requests
            repl=True,
            back_stack=[],
        )
        self._setup_readline()
        print(
            "plm-cli %s - interactive PLM console (type 'help' for commands, "
            "'exit' to leave)" % __version__
        )

    @property
    def pal(self):
        from .display import Palette

        return Palette(enabled=self.config.color)

    def _setup_readline(self):
        try:
            readline.set_completer_delims(" \t\n;:")
            readline.set_completer(self._complete)
        except Exception:
            pass  # no tty / no readline: completion disabled, still usable
        try:
            os.makedirs(os.path.dirname(HISTORY_PATH), exist_ok=True)
            if os.path.exists(HISTORY_PATH):
                readline.read_history_file(HISTORY_PATH)
        except Exception:
            pass

    # -- completion ---------------------------------------------------------

    def _entry_tokens(self):
        """Candidate path tokens for the current location (cached per
        location; the model's list caches make repeated calls cheap)."""
        loc = self.sess.location
        if self._entry_cache is not None and self._entry_cache[0] == loc.path:
            return self._entry_cache[1]
        model = self.model
        tokens = []
        try:
            kind = loc.kind
            if kind == "root":
                tokens = [name for name, _desc in ROOT_ENTRIES]
            elif kind == "parts":
                tokens = [p.get("ipn") for p in model.parts() if p.get("ipn")]
            elif kind == "part":
                # revisions are addressed by their numeric id (tags contain
                # '/' and are not valid path segments)
                part = self.sess.resolved["part"]
                tokens = [
                    str(r.get("id"))
                    for r in model.versions()
                    if r.get("part_id") == part.get("id") and r.get("id") is not None
                ]
                tokens.append("bom")
            elif kind == "revision":
                tokens = ["bom"]
            elif kind == "product":
                tokens = [
                    v.get("name")
                    for v in model.variants_for_product(
                        self.sess.resolved["product"].get("id")
                    )
                    if v.get("name")
                ]
                tokens.append("variants")
            elif kind == "variants":
                tokens = []
            elif kind == "variant":
                tokens = ["bom"]
            elif kind == "bom":
                resolved = self.sess.resolved
                parent_id = (
                    resolved["bom_node"]["id"]
                    if resolved["bom_node"] is not None
                    else resolved["root_revision_id"]
                )
                tokens = [
                    "%s/%s" % (c.get("part_ipn"), c.get("id"))
                    for c in model.bom_children(parent_id, resolved["variant_id"])
                    if c.get("part_ipn") and c.get("id") is not None
                ]
            else:
                tokens = []
        except Exception:
            # completion must never crash the shell; an empty list is fine
            tokens = []
        self._entry_cache = (loc.path, tokens)
        return tokens

    def _complete(self, text, state):
        line = readline.get_line_buffer()
        if line.startswith(" "):
            # later word: path-segment completion against the current location
            candidates = list(self._entry_tokens())
            if not line.strip():
                candidates.append("..")
        else:
            # first word: command names + aliases (prefix match, so
            # 'compliance' also offers 'compliance set')
            candidates = []
            for cmd in REGISTRY:
                for name in (cmd.name,) + tuple(cmd.aliases):
                    if name.startswith(text):
                        candidates.append(name)
            candidates = sorted(candidates)
        matches = [c for c in candidates if c.startswith(text)]
        if state < len(matches):
            return matches[state]
        return None

    # -- prompt / loop -------------------------------------------------------

    def _prompt(self):
        path = self.sess.location.path
        return "plm:%s$ " % self.pal.blue(_short_path(path) or "/")

    def run(self):
        self.start()
        while True:
            try:
                line = input(self._prompt())
            except EOFError:
                print()
                self._last_code = 0
                break
            except KeyboardInterrupt:
                print()
                continue
            line = line.strip()
            if not line:
                continue
            # an explicit exit/quit (and Ctrl-D) is a clean termination:
            # the error of the last command was already reported, the
            # shell itself exits 0 (bash semantics)
            if line in ("exit", "quit"):
                self._last_code = 0
                break
            try:
                dispatch(self.sess, line.split())
                self._last_code = 0
            except ExitRequested:
                self._last_code = 0
                break
            except CommandError as exc:
                self._last_code = exc.code
                pal = self.pal
                print(pal.red("error: %s" % exc.message))
                if exc.hint:
                    print(pal.dim("  hint: %s" % exc.hint))
            finally:
                self._entry_cache = None  # location may have changed
        try:
            with open(HISTORY_PATH, "a", encoding="utf-8") as fh:
                for entry in readline.get_history():
                    fh.write(entry + "\n")
        except Exception:
            pass
        return self._last_code
