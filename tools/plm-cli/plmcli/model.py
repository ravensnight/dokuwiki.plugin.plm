"""Resolves Locations against the API (round-2 path model).

All list fetches are cached per session (cleared by the `refresh`
command and after every write). The path grammar, the `Location`
class, the sanitization helpers and the error types live in
`plmcli.location`.
"""

from .location import (
    MASTERDATA_SUBS,
    UNCAT,
    ModelError,
    NotFound,
    composite_segment,
    sanitize_segment,
)


def match_name(segment, display):
    """True when a path segment addresses a display name.

    Two forms match: the raw casefolded equality (a quoted name keeps its
    spaces - 'CLI Test Part' addresses the object of that exact name) or
    the sanitized-segment equality ('Rev.-B' addresses 'Rev. B', the
    pre-quoting convention). Names that cannot be sanitized ('/', only
    whitespace, '-') are only matchable in raw form."""
    display = str(display or "")
    if segment.casefold() == display.casefold():
        return True
    try:
        return sanitize_segment(display).casefold() == segment.casefold()
    except ModelError:
        return False


class Model:
    """Resolves Locations against the API. All list fetches are cached per
    session (cleared by the `refresh` command and after every write)."""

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

    def all_variants(self):
        return self._list("variants/all", "content/variants")

    def bom_children(self, revision_id, variant_id=None):
        path = "content/bom/%s" % revision_id
        if variant_id is not None:
            path += "?variantId=%s" % variant_id
        return self._list("bom/%s/%s" % (revision_id, variant_id), path)

    def bom_all(self):
        """Every revision as a BOM node (the /bom discovery source, the
        `getAll` branch of the BOM API)."""
        return self._list("bom/all", "content/bom")

    def bom_count(self, variant_id):
        return self.client.get("content/bom?variantId=%s" % variant_id)

    def assignable(self, parent_id):
        """The revisions assignable to a parent (server-side cycle guard:
        ancestors + self are excluded; already-assigned rows are included)."""
        return self._list(
            "assignable/%s" % parent_id, "content/bom?parentId=%s" % parent_id
        )

    def used_in(self, child_revision_id):
        """The parent BOMs of a revision (the reverse BOM; one payload per
        parent item row, carrying the parent's `variantIDs`)."""
        return self._list(
            "usedin/%s" % child_revision_id,
            "content/bom?usedin=%s" % child_revision_id,
        )

    def part_manufacturers(self, part_id):
        return self._list(
            "partmanu/%s" % part_id, "content/partmanu?partId=%s" % part_id
        )

    def mpn_suppliers(self, mpn_id):
        return self._list("partsup/%s" % mpn_id, "content/partsup?mpnId=%s" % mpn_id)

    def documents(self, revision_id):
        return self._list("docs/%s" % revision_id, "documents/%s" % revision_id)

    def logo(self, revision_id):
        return self.client.get("logo/%s" % revision_id)

    # -- composite listings ------------------------------------------------

    def bom_discovery(self):
        """All revisions that have at least one BOM child (unfiltered),
        sorted by IPN then tag - the /bom discovery listing."""
        rows = [n for n in self.bom_all() if self.bom_children(n.get("id"))]
        rows.sort(
            key=lambda n: (
                str(n.get("part_ipn") or "").casefold(),
                str(n.get("revisionTag") or "").casefold(),
            )
        )
        return rows

    # -- lookups ----------------------------------------------------------

    def find_category(self, ref):
        """Resolve a part category: name (raw or sanitized segment form,
        casefolded) or numeric ID. `_uncategorized` (a part without
        category) resolves to None."""
        if ref is None or ref == UNCAT:
            return None
        cats = self.categories()
        hits = [c for c in cats if match_name(ref, c.get("name"))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "part category '%s' is ambiguous (candidates: %s)"
                % (ref, ", ".join("%s (id %s)" % (c.get("name"), c.get("id")) for c in hits))
            )
        if ref.isdigit():
            for c in cats:
                if str(c.get("id")) == ref:
                    return c
        raise NotFound(
            "no part category named '%s' (known: %s)"
            % (ref, ", ".join(str(c.get("name")) for c in cats))
        )

    def find_part(self, ipn):
        for part in self.parts():
            if match_name(ipn, part.get("ipn")):
                return part
        raise NotFound("no part with IPN '%s'" % ipn)

    def find_part_in_category(self, category_id, ipn):
        """The parts workspace is category-first: the part must belong to
        the given category (an authoritative master data attribute, not
        derivable from the IPN)."""
        for part in self.parts():
            if match_name(ipn, part.get("ipn")):
                if part.get("categoryId") == category_id:
                    return part
                cat = self.category_by_id(part.get("categoryId"))
                cat_name = cat.get("name") if cat else "?"
                raise NotFound(
                    "part '%s' exists but belongs to category '%s' - use /parts/%s/%s"
                    % (ipn, cat_name, cat_name, ipn)
                )
        raise NotFound("no part with IPN '%s' in this category" % ipn)

    def find_revision(self, part_id, ref):
        """Resolve a revision of a part: the tag is primary (raw or
        sanitized segment form, casefolded), the numeric revision ID the
        fallback. A tag containing '/' can never be addressed (numeric ID
        only); two revisions whose tags collide after sanitization are
        never resolved silently."""
        revs = [r for r in self.versions() if r.get("part_id") == part_id]
        hits = []
        for r in revs:
            tag = str(r.get("revisionTag") or "")
            if not tag or "/" in tag:
                continue
            if match_name(ref, tag):
                hits.append(r)
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "revision '%s' is ambiguous (candidates: %s)"
                % (ref, self._revision_candidates(hits))
            )
        if ref.isdigit():
            for r in revs:
                if str(r.get("id")) == ref:
                    return r
            raise NotFound("part id %s has no revision with id %s" % (part_id, ref))
        raise NotFound(
            "part id %s has no revision '%s' (known: %s)"
            % (part_id, ref, self._revision_candidates(revs))
        )

    @staticmethod
    def _revision_candidates(revs):
        return ", ".join(
            "%s (id %s)" % (r.get("revisionTag"), r.get("id")) for r in revs
        )

    def revision_by_id(self, revision_id):
        for rev in self.versions():
            if rev.get("id") == revision_id:
                return rev
        raise NotFound("no revision with id %s" % revision_id)

    def part_by_id(self, part_id):
        for part in self.parts():
            if str(part.get("id")) == str(part_id):
                return part
        raise NotFound("no part with id %s" % part_id)

    def find_product(self, name):
        for product in self.products():
            if match_name(name, product.get("name")):
                return product
        raise NotFound("no product named '%s'" % name)

    def find_variant(self, product_id, name):
        variants = self.variants_for_product(product_id)
        hits = [v for v in variants if match_name(name, v.get("name"))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "variant '%s' under product id %s is ambiguous (candidates: %s)"
                % (name, product_id, ", ".join("%s (id %s)" % (v.get("name"), v.get("id")) for v in hits))
            )
        raise NotFound(
            "product id %s has no variant '%s' (known: %s)"
            % (
                product_id,
                name,
                ", ".join(str(v.get("name")) for v in variants) or "-"),
        )

    def product_by_id(self, product_id):
        for p in self.products():
            if str(p.get("id")) == str(product_id):
                return p
        return None

    def variant_by_id(self, variant_id):
        for v in self.all_variants():
            if str(v.get("id")) == str(variant_id):
                return v
        return None

    def variant_labels(self, variant_ids):
        """'<product>/<variant>' labels for a list of variant IDs. The
        lookups ride the cached all_variants()/products() lists (no extra
        round trip once warm); unresolvable IDs fall back to '#<id>' so a
        stale ID never fails a listing."""
        if not variant_ids:
            return []
        products = {
            str(p.get("id")): str(p.get("name") or "?")
            for p in self.products()
        }
        labels = []
        for vid in variant_ids:
            v = self.variant_by_id(vid)
            if v is None:
                labels.append("#%s" % vid)
                continue
            product = products.get(str(v.get("productId")), "?")
            labels.append("%s/%s" % (product, v.get("name") or "?"))
        return labels

    def category_by_id(self, category_id):
        for cat in self.categories():
            if cat.get("id") == category_id:
                return cat
        return None

    def find_bom_node(self, parent_id, variant_id, seg):
        """Resolve one composite BOM segment under a parent node: casefolded
        match against the sanitized composites computed from the live data
        (computed vs. computed), the numeric revision ID as fallback.
        Collisions after sanitization are an error with the candidate list."""
        children = self.bom_children(parent_id, variant_id)
        hits = [
            c
            for c in children
            if composite_segment(
                str(c.get("part_ipn") or ""), str(c.get("revisionTag") or "")
            ).casefold()
            == seg.casefold()
        ]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "BOM node '%s' under parent id %s is ambiguous (candidates: %s)"
                % (seg, parent_id, self._bom_node_candidates(hits))
            )
        if seg.isdigit():
            for c in children:
                if str(c.get("id")) == seg:
                    return c
            raise NotFound(
                "no BOM child '%s' under parent id %s (candidates: %s)"
                % (seg, parent_id, self._bom_node_candidates(children))
            )
        raise NotFound(
            "no BOM child '%s' under parent id %s (candidates: %s)"
            % (seg, parent_id, self._bom_node_candidates(children))
        )

    def find_bom_root_node(self, seg):
        """Resolve the first segment of a /bom path: the root revision of a
        standalone (unfiltered) part BOM."""
        nodes = self.bom_all()
        hits = [
            n
            for n in nodes
            if composite_segment(
                str(n.get("part_ipn") or ""), str(n.get("revisionTag") or "")
            ).casefold()
            == seg.casefold()
        ]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "BOM root '%s' is ambiguous (candidates: %s)"
                % (seg, self._bom_node_candidates(hits))
            )
        if seg.isdigit():
            for n in nodes:
                if str(n.get("id")) == seg:
                    return n
            raise NotFound(
                "no BOM root with id %s (candidates: %s)"
                % (seg, self._bom_node_candidates(nodes))
            )
        raise NotFound(
            "no BOM root '%s' (candidates: %s)"
            % (seg, self._bom_node_candidates(nodes))
        )

    def find_used_in_parent(self, rows, seg, child_ref):
        """Resolve one composite segment among the parent rows of a
        reverse-BOM listing (the `used-in/<seg>` direction; mirrors
        `find_bom_node` for the `assigned` direction). The rows are the
        `used_in()` payloads (parent BOM nodes carrying the edge
        attributes)."""
        hits = [
            p
            for p in rows
            if composite_segment(
                str(p.get("part_ipn") or ""), str(p.get("revisionTag") or "")
            ).casefold()
            == seg.casefold()
        ]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "parent '%s' of revision id %s is ambiguous (candidates: %s)"
                % (seg, child_ref, self._bom_node_candidates(hits))
            )
        if seg.isdigit():
            for p in rows:
                if str(p.get("id")) == seg:
                    return p
            raise NotFound(
                "no parent '%s' of revision id %s (candidates: %s)"
                % (seg, child_ref, self._bom_node_candidates(rows))
            )
        raise NotFound(
            "no parent '%s' of revision id %s (candidates: %s)"
            % (seg, child_ref, self._bom_node_candidates(rows))
        )

    @staticmethod
    def _edge_of(parent_id, child_id, node):
        """The edge context of one BOM link (plan 2026-12-30 §2.5): the
        link attributes come from the node payload (quantity/designators/
        variantIDs of exactly this parent->child row)."""
        return {
            "parent_id": parent_id,
            "child_id": child_id,
            "link": {
                "quantity": node.get("quantity"),
                "designators": node.get("designators"),
                "variantIDs": node.get("variantIDs"),
            },
        }

    @staticmethod
    def _bom_node_candidates(nodes):
        return ", ".join(
            "%s (id %s)"
            % (
                composite_segment(
                    str(n.get("part_ipn") or ""), str(n.get("revisionTag") or "")
                ),
                n.get("id"),
            )
            for n in nodes
        )

    def find_doc_category(self, ref):
        """Resolve a document category reference: `_uncategorized` means no
        category, a numeric ID is matched first, then the category name
        (raw or sanitized segment form, casefolded)."""
        if ref == UNCAT:
            return None
        cats = self.doc_categories()
        if ref.isdigit():
            for c in cats:
                if str(c.get("id")) == ref:
                    return c
        hits = [c for c in cats if match_name(ref, c.get("name"))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "document category '%s' is ambiguous (candidates: %s)"
                % (ref, ", ".join("%s (id %s)" % (c.get("name"), c.get("id")) for c in hits))
            )
        raise NotFound(
            "no document category named '%s' (known: %s, %s)"
            % (ref, ", ".join(str(c.get("name")) for c in cats), UNCAT)
        )

    def find_document(self, docs, ref):
        """Resolve a document within a category's document list: the file
        name (raw or sanitized segment form, casefolded) is primary, the
        numeric docId the fallback."""
        hits = [d for d in docs if match_name(ref, d.get("fileName"))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "document '%s' is ambiguous (candidates: %s)"
                % (
                    ref,
                    ", ".join(
                        "%s (id %s)" % (d.get("fileName"), d.get("id")) for d in hits
                    ),
                )
            )
        if ref.isdigit():
            for d in docs:
                if str(d.get("id")) == ref:
                    return d
            raise NotFound("no document with id %s" % ref)
        raise NotFound(
            "no document named '%s' (known: %s)"
            % (ref, ", ".join(str(d.get("fileName")) for d in docs) or "-")
        )

    def find_mpn(self, rows, ref):
        """Resolve an MPN row of a part: the MPN number (raw or sanitized
        segment form, casefolded) is primary, the numeric row ID the
        fallback."""
        hits = [m for m in rows if match_name(ref, m.get("mpn"))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "MPN '%s' is ambiguous (candidates: %s)"
                % (
                    ref,
                    ", ".join("%s (id %s)" % (m.get("mpn"), m.get("id")) for m in hits),
                )
            )
        if ref.isdigit():
            for m in rows:
                if str(m.get("id")) == ref:
                    return m
            raise NotFound("no MPN row with id %s" % ref)
        raise NotFound(
            "no MPN '%s' (known: %s)"
            % (ref, ", ".join(str(m.get("mpn")) for m in rows) or "-")
        )

    def find_spn(self, rows, ref):
        """Resolve an SPN row of an MPN: the SPN number (raw or sanitized
        segment form, casefolded) is primary, the numeric row ID the
        fallback (mirrors find_mpn)."""
        hits = [s for s in rows if match_name(ref, s.get("spn"))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "SPN '%s' is ambiguous (candidates: %s)"
                % (
                    ref,
                    ", ".join("%s (id %s)" % (s.get("spn"), s.get("id")) for s in hits),
                )
            )
        if ref.isdigit():
            for s in rows:
                if str(s.get("id")) == ref:
                    return s
            raise NotFound("no SPN row with id %s" % ref)
        raise NotFound(
            "no SPN '%s' (known: %s)"
            % (ref, ", ".join(str(s.get("spn")) for s in rows) or "-")
        )

    def find_md_entry(self, sub, ref):
        """Resolve one master-data enum entry (the /masterdata/<sub>/<name>
        location): the display name (raw or sanitized segment form,
        casefolded) first, the numeric ID the fallback."""
        fetch = {
            "categories": self.categories,
            "companies": self.companies,
            "companytypes": self.company_types,
            "documentcategories": self.doc_categories,
            "status": self.statuses,
        }[MASTERDATA_SUBS[sub][0]]
        rows = fetch()
        hits = [r for r in rows if match_name(ref, r.get("name"))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise NotFound(
                "master data entry '%s' is ambiguous (candidates: %s)"
                % (
                    ref,
                    ", ".join(
                        "%s (id %s)" % (r.get("name"), r.get("id")) for r in hits
                    ),
                )
            )
        if ref.isdigit():
            for r in rows:
                if str(r.get("id")) == ref:
                    return r
        raise NotFound(
            "no master data entry named '%s' in /masterdata/%s (known: %s)"
            % (ref, sub, ", ".join(str(r.get("name")) for r in rows) or "-")
        )

    # -- context resolution ------------------------------------------------

    # Kinds where a revision is the current object (or hangs below it) -
    # the same set in every tree (plan 2026-12-30 §2.4).
    REV_KINDS = (
        "revision",
        "assigned",
        "candidates",
        "used-in",
        "docs",
        "docs-cat",
        "document",
        "rev-part",
    )

    def resolve(self, loc):
        """Resolve a Location into a context dict (raises NotFound).

        A revision-bearing location resolves in three steps (plan
        2026-12-30 §4.2): the TREE ROOT (parts: category+part+revision
        from the path; /bom: the root node; /products/<name>/<variant>:
        the variant's root revision, with the root-segment mismatch
        check), then the `edge_steps` walk (`assigned`/`used-in` chains -
        the variant filter is a property of the tree root and passes
        through every step), then the kind-specific additions (documents,
        master data, MPN/SPN rows).
        """
        ctx = {
            "kind": loc.kind,
            "category": None,
            "part": None,
            "revision": None,
            "product": None,
            "variant": None,
            "variant_id": None,
            "root_revision_id": None,
            "edge": None,
            "doc_category": None,
            "document": None,
            "mpn": None,
            "spn": None,
            "masterdata_sub": None,
            "md_entry": None,
        }
        head = loc.segments[0] if loc.segments else ""
        if head == "parts":
            self._resolve_parts_tree(ctx, loc)
        elif head == "bom" and loc.kind in self.REV_KINDS:
            self._resolve_bom_tree(ctx, loc)
        elif head == "products":
            if loc.kind in ("product", "variant"):
                ctx["product"] = self.find_product(loc.product_name)
                if loc.kind == "variant":
                    ctx["variant"] = self.find_variant(
                        ctx["product"]["id"], loc.variant_name
                    )
            elif loc.kind in self.REV_KINDS:
                self._resolve_product_tree(ctx, loc)
        if loc.kind in self.REV_KINDS and loc.edge_steps:
            self._walk_edges(ctx, loc)
        if loc.kind in self.REV_KINDS and ctx["revision"] is not None:
            # below a BOM/product tree the part is not in the path - it
            # comes from the current revision (the `part` hard link and
            # the delete fallback need it)
            if ctx["part"] is None:
                part = self.part_by_id(ctx["revision"].get("part_id"))
                ctx["part"] = part
                ctx["category"] = self.category_by_id(part.get("categoryId"))
        if loc.kind in ("docs-cat", "document"):
            ctx["doc_category"] = self.find_doc_category(loc.doc_cat)
        if loc.kind == "document":
            cat = ctx["doc_category"]
            in_cat = [
                d
                for d in self.documents(ctx["revision"]["id"])
                if (cat is None and d.get("categoryId") is None)
                or (cat is not None and d.get("categoryId") == cat.get("id"))
            ]
            ctx["document"] = self.find_document(in_cat, loc.doc)
        if loc.kind == "masterdata-sub":
            ctx["masterdata_sub"] = MASTERDATA_SUBS[loc.masterdata_sub][0]
        if loc.kind == "masterdata-entry":
            ctx["masterdata_sub"] = MASTERDATA_SUBS[loc.masterdata_sub][0]
            ctx["md_entry"] = self.find_md_entry(loc.masterdata_sub, loc.entry)
        return ctx

    def _resolve_parts_tree(self, ctx, loc):
        """The /parts tree: category + part from the path, the MPN/SPN
        rows, and the revision of a `revs/<tag>` node (tag primary,
        numeric ID fallback). The bare `parts` workspace has no category
        in its path — nothing to resolve."""
        if loc.kind == "parts":
            return
        ctx["category"] = self.find_category(loc.category)
        if loc.kind == "category":
            return
        ctx["part"] = self.find_part_in_category(
            ctx["category"]["id"], loc.part_ipn
        )
        if loc.kind in ("mparts", "mpn", "sparts", "spn"):
            rows = self.part_manufacturers(ctx["part"]["id"])
            if loc.kind in ("mpn", "sparts", "spn"):
                ctx["mpn"] = self.find_mpn(rows, loc.mpn)
            if loc.kind == "spn":
                ctx["spn"] = self.find_spn(
                    self.mpn_suppliers(ctx["mpn"].get("id")), loc.spn
            )
        if loc.kind in self.REV_KINDS:
            ctx["revision"] = self.find_revision(ctx["part"]["id"], loc.rev_ref)
            ctx["root_revision_id"] = ctx["revision"].get("id")

    def _resolve_bom_tree(self, ctx, loc):
        """The /bom tree (unfiltered): the root segment addresses the root
        revision of a standalone BOM; the canonical revision payload (the
        versions() shape - identical to the parts-tree object) rides in
        `revision`."""
        node = self.find_bom_root_node(loc.root_seg)
        ctx["root_revision_id"] = node.get("id")
        if loc.kind in self.REV_KINDS:
            ctx["revision"] = self.revision_by_id(node.get("id"))

    def _resolve_product_tree(self, ctx, loc):
        """The /products/<name>/<variant> tree (variant-filtered): the
        first segment below the variant must be the variant's root
        revision (a mismatch points at the actual root); the variant id
        is the tree filter that passes through every `assigned` step."""
        ctx["product"] = self.find_product(loc.product_name)
        ctx["variant"] = self.find_variant(ctx["product"]["id"], loc.variant_name)
        ctx["variant_id"] = ctx["variant"]["id"]
        root_id = ctx["variant"].get("revisionId")
        ctx["root_revision_id"] = root_id
        if loc.kind not in self.REV_KINDS:
            return
        root = self.revision_by_id(root_id)
        expected = composite_segment(
            str(root.get("part_ipn") or ""), str(root.get("revisionTag") or "")
        )
        seg = loc.root_seg
        if seg.casefold() != expected.casefold() and seg != str(root_id):
            raise NotFound(
                "variant BOM root mismatch: the tree under "
                "'/products/%s/%s' starts at the variant's root revision "
                "'%s', not '%s'"
                % (loc.product_name, loc.variant_name, expected, seg)
            )
        ctx["revision"] = root

    def _walk_edges(self, ctx, loc):
        """Walk the `edge_steps` chain below the tree root (plan §2.5).

        Each `assigned` step resolves the child over the unique parent->
        child link (`find_bom_node`, variant-filtered); each `used-in`
        step resolves the parent over the reverse link (`used_in` +
        `find_used_in_parent`). The final node becomes the current
        revision; the LAST step's link is the `edge` context (a chain of
        steps stands on its last edge)."""
        current_id = ctx["revision"].get("id")
        edge = None
        for direction, seg in loc.edge_steps:
            if direction == "assigned":
                node = self.find_bom_node(current_id, ctx["variant_id"], seg)
                edge = self._edge_of(current_id, node.get("id"), node)
                current_id = node.get("id")
            else:  # "used-in"
                rows = self.used_in(current_id)
                node = self.find_used_in_parent(rows, seg, current_id)
                edge = self._edge_of(node.get("id"), current_id, node)
                current_id = node.get("id")
        ctx["revision"] = self.revision_by_id(current_id)
        ctx["edge"] = edge

    def revision_context(self, ctx):
        """The revision payload for a revision context (or None): the
        same object in every tree (plan 2026-12-30 §2.4)."""
        if ctx["kind"] in ("revision", "assigned", "candidates", "used-in", "rev-part"):
            return ctx["revision"]
        return None

    def current_revision_id(self, ctx):
        """The revision id of the current object - the revision itself,
        the folders below it (assigned/used-in/docs) or a document
        (None where there is no revision)."""
        if ctx["kind"] in (
            "revision",
            "assigned",
            "candidates",
            "used-in",
            "rev-part",
            "docs",
            "docs-cat",
            "document",
        ):
            return ctx["revision"].get("id")
        return None
