"""Path model (filesystem metaphor) and object resolution (round 2,
unified revision grammar 2026-12-30).

Path grammar (canonical):

    /                                            root
    /parts                                       parts workspace
    /parts/<category>                            one part category (its parts)
    /parts/<category>/<ipn>                      part (children: mparts/, revs/)
    /parts/<category>/<ipn>/mparts               MPN rows (manufacturer, MPN, URL)
    /parts/<category>/<ipn>/mparts/<mpn>         MPN object (details)
    /parts/<category>/<ipn>/mparts/<mpn>/sparts  SPN rows (supplier, SPN, URL)
    /parts/<category>/<ipn>/mparts/<mpn>/sparts/<spn>  SPN object (one supplier row)
    /parts/<category>/<ipn>/revs                 the part's revisions
    /parts/<category>/<ipn>/revs/<tag>           revision (tag primary, numeric ID fallback)
    /bom                                         discovery: all revisions with a BOM
    /bom/<seg>                                   revision (root of a standalone BOM, unfiltered)
    /bom/<seg>/assigned/<seg>[...]               nested revision BOMs (unfiltered)
    /products                                    products workspace
    /products/<name>                             product (its variants)
    /products/<name>/<variant>                   variant (its tree's variant filter)
    /products/<name>/<variant>/<seg>             revision (root revision, filtered)
    /products/<name>/<variant>/<seg>/assigned/<seg>[...]  nested (filtered)
    /masterdata                                  master data area
    /masterdata/<sub>                            pcats, firms, ctypes, dcats, stats
    /masterdata/<sub>/<name>                     one master data entry (enum row)

**One revision object everywhere.** A revision is the same object in the
parts tree, under /bom and under a product tree — and under EVERY revision
node the same sub-path vocabulary applies (plan 2026-12-30 §2.1):

    <rev>/assigned            BOM children (folder; cd-able children)
    <rev>/assigned/<seg>      the child revision over this unique edge
    <rev>/candidates          revisions you could assign (folder)
    <rev>/used-in             the parent BOMs (folder; reverse edges)
    <rev>/used-in/<seg>       the parent revision over this edge
    <rev>/docs/...            documents (unchanged docs grammar)
    <rev>/part                hard link -> /parts/<cat>/<ipn>

`assigned`/`used-in` nest arbitrarily: `<seg>/assigned/<seg>/assigned/<seg>`
is a valid three-level chain. The segments below a tree root and below
`assigned`/`used-in` are composite BOM segments `<IPN> - <Tag>` (tags are
not part-unique, so the path carries both). The variant filter is a
property of the tree root (/bom = unfiltered, /products/<name>/<variant> =
filtered), not of the node — it passes through every `assigned` step.

Hard cut (2026-12-30): the old forms are gone — the flat `/bom/<seg>/<seg>`
chains and the `<tag>/bom` hard link raise a ModelError pointing at the new
form.

In the **parts workspace** a revision is addressed by its **tag** (the
numeric revision ID is the fallback), resolved within the part's revisions.

Every path segment is the RAW display name (no padding, no collapsing):
`pwd`, `list`, `tree`, `used-in`, completion and error messages all show
the name verbatim. A name carrying whitespace is addressed by shell-
quoting it (`"Rev. A"`) or escaping the whitespace (`Rev.\\ A`) - the REPL
tokenizes with shlex, so both forms reach `Location.segments` verbatim;
`ls` renders such entries in double quotes (the shlex-compatible form,
directly re-typable). Only structurally unusable names are rejected
(`path_segment`): empty/whitespace-only, '.', '..', and names carrying
'/' - such an object is addressable by numeric ID instead.

Matching is raw-only (casefolded equality; hard cut 2026-12-31): the old
sanitized form ('Rev.-A') no longer addresses 'Rev. A' - see
`model.match_name`.

A `Location` is just a canonical path string plus its parsed segments; the
`Model` resolves it against the API (with per-session caches) into a context
dict used by the command handlers.
"""

from dataclasses import dataclass, field

ROOT_ENTRIES = [
    ("parts", "parts workspace: /parts/<category>/<ipn>/revs/<tag>"),
    ("bom", "BOM workspace: discovery + revision BOM trees (unfiltered)"),
    ("products", "products workspace: /products/<name>/<variant>"),
    ("masterdata", "master data: pcats, firms, ctypes, dcats, stats"),
]

# /masterdata subfolders: CLI short name -> (internal long-form label,
# content path). The long form is a pure internal dict key (used by
# _MD_ENTRY_FIELDS/_md_rows/find_md_entry) — since 2026-12-31 it no
# longer matches the API view name (the API took the CLI short names:
# content/pcats, content/firms, content/ctypes, content/dcats,
# content/stats).
MASTERDATA_SUBS = {
    "pcats": ("categories", "content/pcats"),
    "firms": ("companies", "content/firms"),
    "ctypes": ("companytypes", "content/ctypes"),
    "dcats": ("documentcategories", "content/dcats"),
    "stats": ("status", "content/stats"),
}

# the folder name for objects without a (document) category
UNCAT = "_uncategorized"

# The sub-path vocabulary under EVERY revision node (plan 2026-12-30 §2.1):
# the same entry points wherever a revision appears in a tree. The keyword
# guards in cmd/create.py keep new objects from colliding with these names.
REV_SUBPATHS = ("assigned", "candidates", "used-in", "docs", "part")


class ModelError(Exception):
    """The path is syntactically invalid."""


class NotFound(ModelError):
    """A referenced object does not exist. Maps to exit code 3."""


# -- segment forms ---------------------------------------------------------


def path_segment(value):
    """Display name -> path segment (RAW form).

    The segment IS the display name - no whitespace collapsing, no
    `-` padding, no quoting (2026-12-31 raw-segments hard cut). Only
    structurally unusable names are rejected: empty/whitespace-only,
    '.', '..', and names carrying '/' (the path separator; such an
    object is addressable by numeric ID instead).
    """
    seg = str(value)
    if not seg.strip():
        raise ModelError("cannot use '%s' as a path segment (empty)" % value)
    if seg in (".", ".."):
        raise ModelError("cannot use '%s' as a path segment" % value)
    if "/" in seg:
        raise ModelError(
            "cannot use '%s' as a path segment ('/' is the path separator)" % value
        )
    return seg


def composite_segment(ipn, tag):
    """The single composite BOM-node segment for a (part, revision) pair:
    `EXAMPLE-IPN - Rev. A` (raw form - the ' - ' separator is literal,
    names with whitespace stay verbatim)."""
    return "%s - %s" % (ipn, tag)


def quote_segment(name):
    """The `ls` display form of a name: double-quoted when it carries
    whitespace (shlex-compatible - the rendered entry is directly
    re-typable as a command argument). Names without whitespace stay
    bare; an embedded double quote is backslash-escaped inside the
    quotes."""
    seg = str(name)
    if not seg or any(c.isspace() for c in seg) or '"' in seg:
        return '"' + seg.replace('"', '\\"') + '"'
    return seg


@dataclass
class Location:
    path: str
    segments: list = field(default_factory=list)
    kind: str = "root"
    # /parts tree
    category: str = ""
    part_ipn: str = ""
    rev_ref: str = ""  # raw tag (primary) or numeric revision ID
    mpn: str = ""
    spn: str = ""  # SPN number (raw segment) of a single supplier row
    doc_cat: str = ""  # raw doc-category name, numeric ID or _uncategorized
    doc: str = ""  # raw file name or numeric docId
    # BOM/product trees: root_seg is the composite <IPN> - <Tag> segment
    # directly below the tree root (/bom/<root_seg> or
    # /products/<name>/<variant>/<root_seg>); edge_steps carries the
    # <rev>/assigned|used-in/<seg> chain below it as (direction, composite
    # segment) pairs in path order (direction ∈ {"assigned", "used-in"}).
    root_seg: str = ""
    edge_steps: list = field(default_factory=list)
    # /products tree
    product_name: str = ""
    variant_name: str = ""
    # /masterdata
    masterdata_sub: str = ""
    entry: str = ""  # raw segment of a masterdata-entry (may carry spaces)

    @classmethod
    def parse(cls, path):
        segments = [s for s in path.split("/") if s]
        loc = cls(path="/" + "/".join(segments), segments=segments)
        loc._classify()
        return loc

    def _classify(self):
        segs = self.segments
        if not segs:
            self.kind = "root"
            return
        head = segs[0]
        if head == "parts":
            self._classify_parts(segs)
            return
        if head == "bom":
            if len(segs) == 1:
                self.kind = "bom-root"
                return
            self.root_seg = segs[1]
            self.kind = "revision"
            self._revision_subtree(segs[2:], flat_base=True)
            return
        if head == "products":
            if len(segs) == 1:
                self.kind = "products"
                return
            self.product_name = segs[1]
            if len(segs) == 2:
                self.kind = "product"
                return
            self.variant_name = segs[2]
            if len(segs) == 3:
                self.kind = "variant"
                return
            self.root_seg = segs[3]
            self.kind = "revision"
            self._revision_subtree(segs[4:], flat_base=True)
            return
        if head == "masterdata":
            if len(segs) == 1:
                self.kind = "masterdata"
                return
            if segs[1] not in MASTERDATA_SUBS:
                raise ModelError(
                    "unknown masterdata subfolder: %s (known: %s)"
                    % ("/".join(segs[1:]), ", ".join(sorted(MASTERDATA_SUBS)))
                )
            self.masterdata_sub = segs[1]
            if len(segs) == 2:
                self.kind = "masterdata-sub"
                return
            self.entry = segs[2]
            if len(segs) == 3:
                self.kind = "masterdata-entry"
                return
            raise ModelError(
                "masterdata entries have no children: %s" % "/".join(segs[3:])
            )
        raise ModelError("unknown location: %s" % self.path)

    def _classify_parts(self, segs):
        """The /parts tree: category / part / mparts chain (unchanged) plus
        the revs/ revision node and its unified sub-path subtree."""
        if len(segs) == 1:
            self.kind = "parts"
            return
        self.category = segs[1]
        if len(segs) == 2:
            self.kind = "category"
            return
        self.part_ipn = segs[2]
        if len(segs) == 3:
            self.kind = "part"
            return
        if segs[3] == "mparts":
            if len(segs) == 4:
                self.kind = "mparts"
                return
            self.mpn = segs[4]
            if len(segs) == 5:
                self.kind = "mpn"
                return
            if segs[5] != "sparts":
                raise ModelError("unknown path segment: %s" % "/".join(segs[5:]))
            if len(segs) == 6:
                self.kind = "sparts"
                return
            self.spn = segs[6]
            if len(segs) == 7:
                self.kind = "spn"
                return
            raise ModelError("an SPN row has no children: %s" % "/".join(segs[7:]))
        if segs[3] != "revs":
            raise ModelError(
                "unknown path segment: %s (expected 'mparts' or 'revs')" % segs[3]
            )
        if len(segs) == 4:
            self.kind = "revs"
            return
        self.rev_ref = segs[4]
        self.kind = "revision"
        self._revision_subtree(segs[5:], flat_base=False)

    def _revision_subtree(self, rest, flat_base):
        """Walk the sub-path vocabulary under a revision node (plan §2.1):
        `assigned` / `candidates` / `used-in` / `docs` / `part`, nesting
        arbitrarily.

        `assigned`/`used-in` are folders when they end the path (or are
        followed by nothing); followed by a non-vocabulary segment they take
        that segment as an edge child and the walk continues under the edge
        node (a revision again). The folders themselves are leaves.
        `candidates` is a leaf folder (the revisions you could assign —
        its contents are a listing, never path segments).

        `flat_base` marks the /bom and product trees, whose OLD flat
        `<seg>/<seg>` chains (a child segment directly below the root) get
        the hard-cut error instead of the generic unknown-segment one.
        """
        i = 0
        n = len(rest)
        while i < n:
            seg = rest[i]
            if seg == "bom":
                raise ModelError(
                    "the 'bom' link is gone - a revision's BOM children live "
                    "at 'assigned' (use '<rev>/assigned/<child>')"
                )
            if seg == "assigned":
                i += 1
                if i < n and rest[i] not in REV_SUBPATHS:
                    self.edge_steps.append(("assigned", rest[i]))
                    i += 1
                    continue
                if i != n:
                    raise ModelError(
                        "the 'assigned' folder has no sub-folders "
                        "(expected 'assigned', 'candidates', 'used-in', "
                        "'docs' or 'part')"
                    )
                self.kind = "assigned"
                return
            if seg == "assignable":
                # hard cut 2026-12-30 (plan plm-cli-rename-assignable-
                # candidates): `assigned`/`assignable` shared the prefix
                # `assign`, so tab-completion was never unique — the folder
                # is `candidates` now (hint instead of a bare unknown-segment)
                raise ModelError(
                    "the 'assignable' folder is now 'candidates' "
                    "(use '<rev>/candidates')"
                )
            if seg == "candidates":
                if i + 1 != n:
                    raise ModelError(
                        "the 'candidates' folder has no children: %s"
                        % "/".join(rest[i + 1 :])
                    )
                self.kind = "candidates"
                return
            if seg == "used-in":
                i += 1
                if i < n and rest[i] not in REV_SUBPATHS:
                    self.edge_steps.append(("used-in", rest[i]))
                    i += 1
                    continue
                if i != n:
                    raise ModelError(
                        "the 'used-in' folder has no sub-folders "
                        "(expected 'assigned', 'candidates', 'used-in', "
                        "'docs' or 'part')"
                    )
                self.kind = "used-in"
                return
            if seg == "docs":
                self._classify_docs(rest[i:])
                return
            if seg == "part":
                if i + 1 != n:
                    raise ModelError(
                        "the 'part' link has no children: %s" % "/".join(rest[i + 1 :])
                    )
                self.kind = "rev-part"
                return
            # not part of the vocabulary
            if flat_base and i == 0 and not self.edge_steps:
                raise ModelError(
                    "the flat '%s/%s' chain is gone - use '%s/assigned/%s'"
                    % (self.root_seg, seg, self.root_seg, seg)
                )
            raise ModelError(
                "unknown path segment: %s (expected 'assigned', 'candidates', "
                "'used-in', 'docs' or 'part')" % seg
            )

    def _classify_docs(self, segs):
        """The docs grammar under a revision node (unchanged): docs,
        docs/<doc-category>, docs/<doc-category>/<doc> - terminal."""
        if len(segs) == 1:
            self.kind = "docs"
            return
        self.doc_cat = segs[1]
        if len(segs) == 2:
            self.kind = "docs-cat"
            return
        self.doc = segs[2]
        if len(segs) == 3:
            self.kind = "document"
            return
        raise ModelError("unknown path segment: %s" % "/".join(segs[3:]))

    @property
    def in_revision(self):
        """True where a revision is the current object: the revision itself
        (with or without edge steps), the folders below it (assigned/,
        candidates/, used-in/, docs/) and the documents. `rev-part` is a
        hard link to a PART, not to a revision context."""
        return self.kind in (
            "revision",
            "assigned",
            "candidates",
            "used-in",
            "docs",
            "docs-cat",
            "document",
        )

    def parent(self):
        """The Location one level up (at the root the location stays put -
        bash semantics)."""
        if not self.segments:
            return self
        return Location.parse("/" + "/".join(self.segments[:-1]))

    # -- color keys (plan 2026-12-30 object-colors) -----------------------

    def seg_kinds(self):
        """The color key of EVERY path segment, parallel to `segments`
        (the prompt / `pwd` coloring source). The keys are the KIND_COLORS
        groups from display.py ("folder", "category", "part", "revision",
        "product", "variant", "mpn", "spn", "document", "md"); the walk
        mirrors `_classify` and the REV_SUBPATHS vocabulary — kept next to
        the parse grammar so both change together."""
        keys = []
        segs = self.segments
        if not segs:
            return keys
        head = segs[0]
        if head == "parts":
            keys.append("folder")  # parts
            if len(segs) >= 2:
                keys.append("category")
            if len(segs) >= 3:
                keys.append("part")
            if len(segs) >= 4:
                if segs[3] == "mparts":
                    keys.append("folder")  # mparts
                    if len(segs) >= 5:
                        keys.append("mpn")
                    if len(segs) >= 6:
                        keys.append("folder")  # sparts
                        if len(segs) >= 7:
                            keys.append("spn")
                else:  # revs
                    keys.append("folder")  # revs
                    if len(segs) >= 5:
                        keys.append("revision")
                        self._subtree_kind_keys(segs[5:], keys)
            return keys
        if head == "bom":
            keys.append("folder")  # bom
            if len(segs) >= 2:
                keys.append("revision")
                self._subtree_kind_keys(segs[2:], keys)
            return keys
        if head == "products":
            keys.append("folder")  # products
            if len(segs) >= 2:
                keys.append("product")
            if len(segs) >= 3:
                keys.append("variant")
            if len(segs) >= 4:
                keys.append("revision")
                self._subtree_kind_keys(segs[4:], keys)
            return keys
        if head == "masterdata":
            keys.append("folder")  # masterdata
            if len(segs) >= 2:
                keys.append("folder")  # the subfolder itself
            if len(segs) >= 3:
                # a pcats entry IS a part category; every other entry is
                # plain master data
                keys.append("category" if segs[1] == "pcats" else "md")
            return keys
        return ["folder"] * len(segs)

    @staticmethod
    def _subtree_kind_keys(rest, keys):
        """Append the color keys of the sub-path vocabulary under a
        revision node (mirrors `_revision_subtree`): folders stay folders,
        edge children are revisions, `part` is the part hard link."""
        i = 0
        n = len(rest)
        while i < n:
            seg = rest[i]
            if seg in ("assigned", "used-in"):
                keys.append("folder")
                i += 1
                if i < n and rest[i] not in REV_SUBPATHS:
                    keys.append("revision")  # the edge child
                    i += 1
                continue
            if seg == "candidates":
                keys.append("folder")
                i += 1
                continue
            if seg == "docs":
                keys.append("folder")  # docs
                i += 1
                if i < n:
                    keys.append("folder")  # doc category
                    i += 1
                    if i < n:
                        keys.append("document")
                        i += 1
                continue
            if seg == "part":
                keys.append("part")  # hard link to the part
                i += 1
                continue
            # not reachable for a parsed location (parse would have raised)
            keys.append("revision")
            i += 1


def join_path(current, target):
    """Join a relative target onto the current path; resolves '.' and '..'."""
    if not target or target == ".":
        return current
    if target.startswith("/"):
        segments = target.split("/")
    else:
        segments = current.split("/") + target.split("/")
    out = []
    for seg in segments:
        if not seg or seg == ".":
            continue
        if seg == "..":
            if out:
                out.pop()
        else:
            out.append(seg)
    return "/" + "/".join(out)