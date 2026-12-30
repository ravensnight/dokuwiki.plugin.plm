"""Interactive REPL (persistent path state).

Prompt: `plm:<path>$` with the path abbreviated to its last 3 segments
(prefixed by `…`) when it has more than 3 segments; `pwd` always shows the
full path. Tab-completion is driven by the command registry (first word)
and the entries of the current location (later words); a later word
carrying a `/` is completed at EVERY depth against the location its own
prefix implies — absolute (`/…`) against the prefix from `/`, relative
against the prefix joined onto the current location (so `ls revs/R<tab>`
completes to `revs/Rev.-A` from a part, tab-tab descends level by level).
`cd -` / `back` use a location stack. State-changing
commands are confirmed by the handlers (`Proceed? [y/N]`).
"""

import os
import shlex

import readline

from . import __version__
# Order matters (circular import): `.session` first — it pulls in the cmd
# package (and with it `.cmd.errors`); see the note in cli.py.
from .session import REGISTRY, Session, dispatch
from .cmd.errors import CommandError, ExitRequested, UsageError
from .location import (
    MASTERDATA_SUBS,
    ROOT_ENTRIES,
    UNCAT,
    Location,
    ModelError,
    composite_segment,
    join_path,
    sanitize_segment,
)
from .model import Model


HISTORY_PATH = os.path.join(
    os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")),
    "plm-cli",
    "history",
)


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
        from .display import build_palette

        # the config file's `colors` overrides are merged over the
        # KIND_COLORS defaults (the warnings were printed once in cli.py)
        return build_palette(enabled=self.config.color, colors=self.config.colors)[0]

    def _setup_readline(self):
        try:
            readline.set_completer_delims(" \t\n;:")
            readline.set_completer(self._complete)
            # the readline module does not bind Tab by default - without
            # this the completer never fires (verified via pty test)
            readline.parse_and_bind("tab: complete")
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
        tokens = self._entry_tokens_for(loc, self.sess.resolved)
        self._entry_cache = (loc.path, tokens)
        return tokens

    def _entry_tokens_for(self, loc, resolved):
        """Candidate path tokens for an arbitrary location (no caching -
        used for absolute-path completion, where the prefix location is
        usually not the current one)."""
        model = self.model
        tokens = []
        try:
            kind = loc.kind
            if kind == "root":
                tokens = [name for name, _desc in ROOT_ENTRIES]
            elif kind == "parts":
                tokens = [
                    sanitize_segment(str(c.get("name") or ""))
                    for c in model.categories()
                    if c.get("name")
                ]
                if any(p.get("categoryId") is None for p in model.parts()):
                    tokens.append(UNCAT)
            elif kind == "category":
                cat = resolved["category"]
                cat_id = cat.get("id") if cat else None
                tokens = [
                    p.get("ipn")
                    for p in model.parts()
                    if (cat_id is None and p.get("categoryId") is None)
                    or p.get("categoryId") == cat_id
                ]
            elif kind == "part":
                tokens = ["mparts", "revs"]
            elif kind == "revs":
                # revisions: the sanitized tag is primary, the numeric ID
                # the fallback - offer both
                part = resolved["part"]
                tokens = []
                for r in model.versions():
                    if r.get("part_id") != part.get("id"):
                        continue
                    try:
                        ref = sanitize_segment(str(r.get("revisionTag") or ""))
                    except ModelError:
                        ref = str(r.get("id"))
                    for tok in dict.fromkeys((ref, str(r.get("id")))):
                        if tok and tok not in tokens:
                            tokens.append(tok)
            elif kind == "mparts":
                # MPN rows: sanitized MPN primary, numeric row ID fallback
                for m in model.part_manufacturers(resolved["part"].get("id")):
                    try:
                        ref = sanitize_segment(str(m.get("mpn") or ""))
                    except ModelError:
                        ref = str(m.get("id"))
                    for tok in dict.fromkeys((ref, str(m.get("id")))):
                        if tok and tok not in tokens:
                            tokens.append(tok)
            elif kind == "mpn":
                tokens = ["sparts"]
            elif kind == "revision":
                # the unified sub-path vocabulary below a revision node
                # (plan 2026-12-30 §2.1); edge nodes (<rev>/assigned/<seg>)
                # are revisions again, so they offer the same entries.
                # `candidates` is a leaf folder (no child tokens below it).
                tokens = ["assigned", "candidates", "used-in", "docs", "part"]
            elif kind == "assigned":
                # the BOM children of the folder's revision (the tree's
                # variant filter passes through)
                parent_id = resolved["revision"].get("id")
                variant_id = resolved["variant_id"]
                tokens = [
                    composite_segment(
                        str(c.get("part_ipn") or ""), str(c.get("revisionTag") or "")
                    )
                    for c in model.bom_children(parent_id, variant_id)
                    if c.get("part_ipn") and c.get("revisionTag")
                ]
            elif kind == "used-in":
                # the parent revisions over the reverse link
                rev_id = resolved["revision"].get("id")
                tokens = [
                    composite_segment(
                        str(p.get("part_ipn") or ""), str(p.get("revisionTag") or "")
                    )
                    for p in model.used_in(rev_id)
                    if p.get("part_ipn") and p.get("revisionTag")
                ]
            elif kind == "bom-root":
                tokens = [
                    composite_segment(
                        str(n.get("part_ipn") or ""), str(n.get("revisionTag") or "")
                    )
                    for n in model.bom_discovery()
                    if n.get("part_ipn") and n.get("revisionTag")
                ]
            elif kind == "docs":
                docs = model.documents(resolved["revision"].get("id"))
                for d in docs:
                    cid = d.get("categoryId")
                    if cid is None:
                        cat_name = UNCAT
                    else:
                        cat = model.find_doc_category(str(cid))
                        cat_name = (cat or {}).get("name") or UNCAT
                    ref = sanitize_segment(str(cat_name))
                    if ref not in tokens:
                        tokens.append(ref)
            elif kind == "docs-cat":
                cat = resolved["doc_category"]
                for d in model.documents(resolved["revision"].get("id")):
                    if (cat is None and d.get("categoryId") is None) or (
                        cat is not None
                        and str(d.get("categoryId")) == str(cat.get("id"))
                    ):
                        try:
                            ref = sanitize_segment(str(d.get("fileName") or ""))
                        except ModelError:
                            ref = str(d.get("id"))
                        if ref not in tokens:
                            tokens.append(ref)
            elif kind == "products":
                tokens = [
                    sanitize_segment(str(p.get("name") or ""))
                    for p in model.products()
                    if p.get("name")
                ]
            elif kind == "product":
                tokens = [
                    sanitize_segment(str(v.get("name") or ""))
                    for v in model.variants_for_product(
                        resolved["product"].get("id")
                    )
                    if v.get("name")
                ]
            elif kind == "variant":
                root = model.revision_by_id(resolved["variant"].get("revisionId"))
                tokens = [
                    composite_segment(
                        str(root.get("part_ipn") or ""),
                        str(root.get("revisionTag") or ""),
                    )
                ]
            elif kind == "masterdata":
                tokens = sorted(MASTERDATA_SUBS)
            else:
                tokens = []
        except Exception:
            # completion must never crash the shell; an empty list is fine
            tokens = []
        return tokens

    def _absolute_candidates(self, text):
        """Candidates for an absolute-path word: complete the last segment
        against the entries of its parent directory, returned as full paths
        (readline replaces the whole word, the leading '/' must survive)."""
        idx = text.rfind("/")
        dir_part, base = text[:idx], text[idx + 1:]
        try:
            loc = Location.parse(join_path("/", dir_part))
            resolved = self.model.resolve(loc)
        except Exception:
            # unknown/dead prefix: completion offers nothing, never crashes
            return []
        prefix = dir_part + "/" if dir_part else "/"
        return [prefix + tok for tok in self._entry_tokens_for(loc, resolved)]

    def _relative_candidates(self, text):
        """Candidates for a relative-path word (a later word carrying a
        '/'): complete the last segment against the entries of the location
        its own prefix implies — the prefix joined onto the CURRENT location
        (`join_path` resolves '.'/'..'). Mirrors `_absolute_candidates`, but
        anchored at the session location instead of '/'. Returns full words
        (prefix + token) so readline replaces the whole word; tab-tab
        descends level by level because each tab splits at the new last
        '/'. A dead prefix offers nothing, never crashes."""
        idx = text.rfind("/")
        dir_part, base = text[:idx], text[idx + 1:]
        try:
            loc = Location.parse(join_path(self.sess.location.path, dir_part))
            resolved = self.model.resolve(loc)
        except Exception:
            return []
        prefix = dir_part + "/"
        return [prefix + tok for tok in self._entry_tokens_for(loc, resolved)]

    def _complete(self, text, state):
        line = readline.get_line_buffer()
        # the current word is the line's suffix; something non-blank before
        # it means a command word is already there (later word)
        before = line[: len(line) - len(text)]
        if before.strip():
            if text.startswith("/"):
                # later word, absolute path: complete against the prefix's
                # location (any depth, independent of the current one)
                candidates = self._absolute_candidates(text)
            elif "/" in text:
                # later word, relative path with depth: complete against
                # the location the prefix implies from the current one
                # (so `ls revs/R<tab>` finds `revs/Rev.-A` from a part)
                candidates = self._relative_candidates(text)
            else:
                # later word, single segment: path-segment completion
                # against the current location
                candidates = list(self._entry_tokens())
        else:
            # first word: command names + aliases (prefix match)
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
        from .display import colorize_path

        # the path segments carry their object-kind colors (plan
        # 2026-12-30 object-colors); the abbreviation logic lives in
        # colorize_path (last=3 segments, `…/` prefix)
        return "plm:%s$ " % colorize_path(self.pal, self.sess.location, last=3)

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
                # POSIX tokenization (quotes!) so values with spaces can be
                # passed: `set tag="Rev. B"`, `set fileName="my doc.pdf"`.
                # A plain split() broke every single-value setter whose
                # value contained a space (the revision-tag convention
                # "Rev. A" always does).
                try:
                    tokens = shlex.split(line)
                except ValueError as exc:
                    raise UsageError("cannot parse the command line: %s" % exc)
                dispatch(self.sess, tokens)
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
        # write_history_file rewrites the whole in-memory history (loaded
        # at startup + this session's entries), so repeated sessions never
        # duplicate entries. The previous manual append loop called the
        # nonexistent readline.get_history() - the AttributeError was
        # swallowed and the history file stayed empty (no cross-session
        # cursor-up recall).
        try:
            readline.write_history_file(HISTORY_PATH)
        except Exception:
            pass
        return self._last_code
