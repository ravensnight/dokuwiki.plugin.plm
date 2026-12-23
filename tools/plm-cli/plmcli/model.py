"""Path model (filesystem metaphor) and object resolution.

Path grammar (canonical, lower-case folder names):

    /                                        root
    /parts                                   all parts
    /parts/<ipn>                             part detail
    /parts/<ipn>/<revId>                     revision detail
    /parts/<ipn>/<revId>/bom[/<ipn>/<revId>...]   BOM (no variant filter)
    /products                                all products
    /products/<name>                         product detail
    /products/<name>/variants[/<vname>]      variants / variant detail
    /products/<name>/variants/<vname>/bom[/<ipn>/<revId>...]  BOM (filtered)

Revisions are addressed by their numeric revision ID (the ID shown in the
part detail and BOM tables). Revision tags usually contain '/' and spaces
and are therefore not usable as path segments; a tag that contains neither
is accepted as a fallback.

A `Location` is just a canonical path string plus its parsed segments; the
`Model` resolves it against the API (with per-session caches) into a context
dict used by the command handlers.
"""

from dataclasses import dataclass, field

ROOT_ENTRIES = [
    ("parts", "all parts (IPN, description, category)"),
    ("products", "all products"),
    ("categories", "master data: part categories"),
    ("companies", "master data: companies"),
    ("document-categories", "master data: document categories"),
    ("statuses", "master data: revision statuses"),
]

MASTER_FOLDERS = ("categories", "companies", "document-categories", "statuses")


class ModelError(Exception):
    """The path is syntactically invalid."""


class NotFound(ModelError):
    """A referenced object (IPN, revision, product, variant, BOM child)
    does not exist. Maps to exit code 3."""


@dataclass
class Location:
    path: str
    segments: list = field(default_factory=list)
    kind: str = "root"
    part_ipn: str = ""
    rev_ref: str = ""  # revision id (primary) or plain tag (fallback)
    product_name: str = ""
    variant_name: str = ""
    bom_path: list = field(default_factory=list)  # [(ipn, revref), ...] below root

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
            self.part_ipn = segs[1]
            if len(segs) == 2:
                self.kind = "part"
                return
            self.rev_ref = segs[2]
            if len(segs) == 3:
                self.kind = "revision"
                return
            if segs[3] != "bom":
                raise ModelError(
                    "unknown path segment: %s (expected a revision id or 'bom')"
                    % "/".join(segs[:4])
                )
            self._parse_bom_tail(segs[4:])
            return
        if head == "products":
            if len(segs) == 1:
                self.kind = "products"
                return
            self.product_name = segs[1]
            if len(segs) == 2:
                self.kind = "product"
                return
            if segs[2] != "variants":
                raise ModelError("unknown path segment: %s" % "/".join(segs[:3]))
            if len(segs) == 3:
                self.kind = "variants"
                return
            self.variant_name = segs[3]
            if len(segs) == 4:
                self.kind = "variant"
                return
            if segs[4] != "bom":
                raise ModelError("unknown path segment: %s" % "/".join(segs[:5]))
            self._parse_bom_tail(segs[5:])
            return
        if head in MASTER_FOLDERS and len(segs) == 1:
            self.kind = head
            return
        raise ModelError("unknown location: %s" % self.path)

    def _parse_bom_tail(self, rest):
        if len(rest) % 2 != 0:
            raise ModelError(
                "BOM drill-down segments come in <ipn>/<revId> pairs: %s"
                % "/".join(rest)
            )
        self.bom_path = list(zip(rest[0::2], rest[1::2]))
        self.kind = "bom"

    @property
    def in_bom(self):
        return self.kind == "bom"

    @property
    def in_revision(self):
        """True where a revision is the current object (revision path or a
        BOM node - a BOM node is a revision with its BOM context)."""
        return self.kind in ("revision", "bom")

    def parent(self):
        """The Location one level up. BOM drill-down pairs (<ipn>/<revId>)
        pop as a unit so the result is always a valid path; at the root the
        location stays put (bash semantics)."""
        if not self.segments:
            return self
        if self.kind == "bom" and self.bom_path:
            segs = self.segments[:-2]
        else:
            segs = self.segments[:-1]
        return Location.parse("/" + "/".join(segs))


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


class Model:
    """Resolves Locations against the API. All list fetches are cached per
    session (cleared by the `refresh` command)."""

    def __init__(self, client):
        self.client = client

    # -- cached list fetches ---------------------------------------------

    def _list(self, key, path):
        data = self.client.cache(key, lambda: self.client.get(path) or [])
        return data

    def parts(self):
        return self._list("parts", "content/parts")

    def versions(self):
        return self._list("versions", "content/versions")

    def products(self):
        return self._list("products", "content/products")

    def categories(self):
        return self._list("categories", "content/categories")

    def doc_categories(self):
        return self._list("doccats", "content/documentcategories")

    def companies(self):
        return self._list("companies", "content/companies")

    def company_types(self):
        return self._list("companytypes", "content/companytypes")

    def statuses(self):
        return self._list("status", "content/status")

    def variants_for_product(self, product_id):
        return self._list(
            "variants/%s" % product_id, "content/variants?productId=%s" % product_id
        )

    def bom_children(self, revision_id, variant_id=None):
        path = "content/bom/%s" % revision_id
        if variant_id is not None:
            path += "?variantId=%s" % variant_id
        return self._list(
            "bom/%s/%s" % (revision_id, variant_id), path
        )

    def bom_count(self, variant_id):
        return self.client.get("content/bom?variantId=%s" % variant_id)

    def part_manufacturers(self, part_id):
        return self._list(
            "partmanu/%s" % part_id, "content/partmanu?partId=%s" % part_id
        )

    def mpn_suppliers(self, mpn_id):
        return self._list(
            "partsup/%s" % mpn_id, "content/partsup?mpnId=%s" % mpn_id
        )

    def documents(self, revision_id):
        return self.client.get("documents/%s" % revision_id) or []

    def logo(self, revision_id):
        return self.client.get("logo/%s" % revision_id)

    # -- lookups ----------------------------------------------------------

    def find_part(self, ipn):
        for part in self.parts():
            if part.get("ipn", "").casefold() == ipn.casefold():
                return part
        raise NotFound("no part with IPN '%s'" % ipn)

    def find_revision(self, part_id, ref):
        """Resolve a revision reference of a part.

        A numeric reference is matched against the revision ID (the primary
        addressing mode); anything else is matched against the revision tag
        (fallback - tags containing '/' or spaces can never appear here).
        """
        if ref.isdigit():
            for rev in self.versions():
                if rev.get("part_id") == part_id and str(rev.get("id")) == ref:
                    return rev
            raise NotFound("part id %s has no revision with id %s" % (part_id, ref))
        for rev in self.versions():
            if (
                rev.get("part_id") == part_id
                and str(rev.get("revisionTag") or "").casefold() == ref.casefold()
            ):
                return rev
        raise NotFound("part id %s has no revision '%s'" % (part_id, ref))

    def revision_by_id(self, revision_id):
        for rev in self.versions():
            if rev.get("id") == revision_id:
                return rev
        raise NotFound("no revision with id %s" % revision_id)

    def find_product(self, name):
        for product in self.products():
            if product.get("name", "").casefold() == name.casefold():
                return product
        raise NotFound("no product named '%s'" % name)

    def find_variant(self, product_id, name):
        for variant in self.variants_for_product(product_id):
            if variant.get("name", "").casefold() == name.casefold():
                return variant
        raise NotFound("product id %s has no variant '%s'" % (product_id, name))

    def category_by_id(self, category_id):
        for cat in self.categories():
            if cat.get("id") == category_id:
                return cat
        return None

    def find_bom_child(self, parent_id, variant_id, ipn, ref):
        """Resolve a BOM drill-down pair <ipn>/<revId> under a parent node.

        A numeric reference is matched against the child's revision ID (the
        IPN must agree as well); anything else falls back to tag matching.
        """
        children = self.bom_children(parent_id, variant_id)
        if ref.isdigit():
            for child in children:
                if (
                    str(child.get("part_ipn") or "").casefold() == ipn.casefold()
                    and str(child.get("id")) == ref
                ):
                    return child
            raise NotFound(
                "no BOM child '%s/%s' under parent id %s" % (ipn, ref, parent_id)
            )
        for child in children:
            if (
                child.get("part_ipn", "").casefold() == ipn.casefold()
                and str(child.get("revisionTag") or "").casefold() == ref.casefold()
            ):
                return child
        raise NotFound("no BOM child '%s/%s' under parent id %s" % (ipn, ref, parent_id))

    # -- context resolution ------------------------------------------------

    def resolve(self, loc):
        """Resolve a Location into a context dict (raises NotFound)."""
        ctx = {
            "kind": loc.kind,
            "part": None,
            "revision": None,
            "product": None,
            "variant": None,
            "bom_node": None,
            "variant_id": None,
            "root_revision_id": None,
        }
        # list kinds ("parts", "products") resolve to nothing - the list
        # fetch itself is the content
        if loc.kind in ("part", "revision"):
            ctx["part"] = self.find_part(loc.part_ipn)
        if loc.kind in ("revision",):
            ctx["revision"] = self.find_revision(ctx["part"]["id"], loc.rev_ref)
        if loc.kind in ("product", "variants", "variant"):
            ctx["product"] = self.find_product(loc.product_name)
        if loc.kind in ("variant",):
            ctx["variant"] = self.find_variant(ctx["product"]["id"], loc.variant_name)
        if loc.kind == "bom":
            if loc.product_name:
                ctx["product"] = self.find_product(loc.product_name)
                ctx["variant"] = self.find_variant(ctx["product"]["id"], loc.variant_name)
                ctx["variant_id"] = ctx["variant"]["id"]
                ctx["root_revision_id"] = ctx["variant"]["revisionId"]
            else:
                ctx["part"] = self.find_part(loc.part_ipn)
                ctx["revision"] = self.find_revision(ctx["part"]["id"], loc.rev_ref)
                ctx["root_revision_id"] = ctx["revision"]["id"]
            node_id = ctx["root_revision_id"]
            node = None
            for ipn, tag in loc.bom_path:
                node = self.find_bom_child(node_id, ctx["variant_id"], ipn, tag)
                node_id = node["id"]
            ctx["bom_node"] = node  # None when the BOM root itself is current
        return ctx

    def revision_context(self, ctx):
        """The revision payload for a revision/bom context (or None)."""
        if ctx["kind"] == "revision":
            return ctx["revision"]
        if ctx["kind"] == "bom":
            if ctx["bom_node"] is not None:
                return ctx["bom_node"]
            if ctx["variant_id"] is not None:
                return self.revision_by_id(ctx["root_revision_id"])
            return ctx["revision"]
        return None
