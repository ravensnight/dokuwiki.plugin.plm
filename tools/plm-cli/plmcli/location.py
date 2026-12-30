"""Path model (filesystem metaphor) and object resolution (round 2).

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
    /parts/<category>/<ipn>/revs/<tag>/bom       hard link -> /bom/<seg> (the canonical path)
    /parts/<category>/<ipn>/revs/<tag>/docs      the revision's document categories
    /parts/<category>/<ipn>/revs/<tag>/docs/<doc-category>
    /parts/<category>/<ipn>/revs/<tag>/docs/<doc-category>/<doc>
    /parts/<category>/<ipn>/revs/<tag>/used-in   the parent BOMs of the revision
    /bom                                         discovery: all revisions with a BOM
    /bom/<seg>[/<seg>...]                        standalone part BOMs (always unfiltered)
    /products                                    products workspace
    /products/<name>                             product (its variants)
    /products/<name>/<variant>                   variant (its root-revision entry)
    /products/<name>/<variant>/<seg>[/<seg>...]  filtered variant BOMs
    /masterdata                                  master data area
    /masterdata/<sub>                            pcats, firms, ctypes, dcats, stats
    /masterdata/<sub>/<name>                     one master data entry (enum row)

In the **parts workspace** a revision is addressed by its **tag** (the
numeric revision ID is the fallback), resolved within the part's revisions.
In the **BOM workspaces** a node is **one composite segment**
`<IPN> - <Tag>`: the schema enforces uniqueness of the IPN but not of the
tag, so the BOM path carries both.

Every path segment is the *sanitized* form (shell-safe, no quoting needed)
used **everywhere** - `pwd`, `list`, `tree`, `used-in`, completion, error
messages. The CLI always compares computed vs. computed and never
string-splits user input. A revision whose tag contains `/` is unaddressable
by tag (numeric ID only); two revisions whose segments collide after
sanitization are never resolved silently.

Exception (quoted names): a shell-quoted segment that carries whitespace
(`"CLI Test Part"`) reaches `Location.segments` **verbatim** - the resolvers
match a segment against a display name in both forms (raw casefolded, or
equal to the display name's sanitized segment; see `model.match_name`), so
objects created with a quoted name stay addressable by that name.

A `Location` is just a canonical path string plus its parsed segments; the
`Model` resolves it against the API (with per-session caches) into a context
dict used by the command handlers.
"""

import re
from dataclasses import dataclass, field

ROOT_ENTRIES = [
    ("parts", "parts workspace: /parts/<category>/<ipn>/revs/<tag>"),
    ("bom", "BOM workspace: discovery + standalone part BOMs (unfiltered)"),
    ("products", "products workspace: /products/<name>/<variant>"),
    ("masterdata", "master data: pcats, firms, ctypes, dcats, stats"),
]

# /masterdata subfolders: CLI short name -> (API sub-service, content path)
MASTERDATA_SUBS = {
    "pcats": ("categories", "content/categories"),
    "firms": ("companies", "content/companies"),
    "ctypes": ("companytypes", "content/companytypes"),
    "dcats": ("documentcategories", "content/documentcategories"),
    "stats": ("status", "content/status"),
}

# the folder name for objects without a (document) category
UNCAT = "_uncategorized"


class ModelError(Exception):
    """The path is syntactically invalid."""


class NotFound(ModelError):
    """A referenced object does not exist. Maps to exit code 3."""


# -- segment forms ---------------------------------------------------------


def sanitize_segment(value):
    """Display form -> shell-safe path segment.

    Rule: 1. `/` and all whitespace -> `-`; 2. collapse consecutive `-` and
    strip leading/trailing `-`; 3. a result of `.`, `..` or empty is
    rejected.
    """
    seg = re.sub(r"[\s/]+", "-", value)
    seg = re.sub(r"-{2,}", "-", seg).strip("-")
    if not seg or seg in (".", ".."):
        raise ModelError("cannot derive a path segment from '%s'" % value)
    return seg


def composite_segment(ipn, tag):
    """The single composite BOM-node segment for a (part, revision) pair:
    `EXAMPLE-IPN - Rev. A` -> `EXAMPLE-IPN-Rev.-A`."""
    return sanitize_segment("%s - %s" % (ipn, tag))


@dataclass
class Location:
    path: str
    segments: list = field(default_factory=list)
    kind: str = "root"
    # /parts tree
    category: str = ""
    part_ipn: str = ""
    rev_ref: str = ""  # sanitized tag (primary) or numeric revision ID
    mpn: str = ""
    spn: str = ""  # SPN number (raw segment) of a single supplier row
    doc_cat: str = ""  # sanitized doc-category name, numeric ID or _uncategorized
    doc: str = ""  # sanitized file name or numeric docId
    # BOM (both /bom and the product trees)
    bom_path: list = field(default_factory=list)  # composite segments below the BOM root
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
            if len(segs) == 5:
                self.kind = "revision"
                return
            if segs[5] == "bom":
                if len(segs) == 6:
                    self.kind = "rev-bom"
                    return
                raise ModelError(
                    "the BOM lives at the canonical path /bom/<seg>[/<seg>...] "
                    "(the 'bom' entry under a revision only links to it)"
                )
            if segs[5] == "docs":
                if len(segs) == 6:
                    self.kind = "docs"
                    return
                self.doc_cat = segs[6]
                if len(segs) == 7:
                    self.kind = "docs-cat"
                    return
                self.doc = segs[7]
                if len(segs) == 8:
                    self.kind = "document"
                    return
                raise ModelError("unknown path segment: %s" % "/".join(segs[8:]))
            if segs[5] == "used-in":
                if len(segs) == 6:
                    self.kind = "used-in"
                    return
                raise ModelError("used-in has no children")
            raise ModelError(
                "unknown path segment: %s (expected 'bom', 'docs' or 'used-in')"
                % segs[5]
            )
        if head == "bom":
            if len(segs) == 1:
                self.kind = "bom-root"
                return
            self.bom_path = list(segs[1:])
            self.kind = "bom"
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
            self.bom_path = list(segs[3:])
            self.kind = "bom"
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

    @property
    def in_bom(self):
        return self.kind in ("bom", "rev-bom")

    @property
    def in_revision(self):
        """True where a revision is the current object (docs/used-in are
        below the revision, a BOM node is a revision with its BOM context)."""
        return self.kind in (
            "revision",
            "rev-bom",
            "docs",
            "docs-cat",
            "document",
            "used-in",
            "bom",
        )

    def parent(self):
        """The Location one level up (at the root the location stays put -
        bash semantics)."""
        if not self.segments:
            return self
        return Location.parse("/" + "/".join(self.segments[:-1]))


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
