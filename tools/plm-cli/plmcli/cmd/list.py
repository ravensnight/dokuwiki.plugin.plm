"""The 'list'/'ls'/'dir' command: the contents of the current location.

Per-location listings (round 2, plan 'Commands (Sequence 2)'): the four
workspaces at the root, the parts tree (category -> part -> revision ->
docs/used-in/bom), the BOM workspaces (discovery + node children), the
products tree (product -> variant -> filtered BOM tree), and the master
data. `list **` (recursive, the only supported wildcard) and
`list assignable` add two special modes.
"""

from ..session import (
    COMPLIANCE_STATUSES,
    _cat_name,
    _compliance_table,
    _root_label,
    _size,
    _status_name,
    emit,
)
from ..display import compliance_badge, kv_table, qty_text, render_table
from .command import Command
from .errors import NotFoundError, UsageError
from ..location import (
    ROOT_ENTRIES,
    UNCAT,
    ModelError,
    composite_segment,
    sanitize_segment,
)

MD_SUB_DESC = [
    ("part-cats", "part categories"),
    ("firms", "companies (manufacturers + suppliers)"),
    ("doc-cats", "document categories"),
    ("stats", "revision statuses"),
]


# -- shared helpers ------------------------------------------------------------


def _seg(node):
    """The composite BOM-node segment of a revision-like node (sanitized)."""
    return composite_segment(
        str(node.get("part_ipn") or ""), str(node.get("revisionTag") or "")
    )


def _bom_target_path(model, node):
    """The canonical cd-able target path of a BOM node (the used-in view):
    '/bom/<seg>...' for standalone nodes, '/products/<name>/<variant>/<seg>...'
    for variant-assigned nodes (all variants -> the first one)."""
    seg = _seg(node)
    variant_ids = node.get("variantIDs") or []
    if variant_ids:
        variant = model.variant_by_id(variant_ids[0])
        product_name = None
        if variant is not None:
            product = model.product_by_id(variant.get("productId"))
            if product is not None:
                product_name = product.get("name")
        if variant is not None and product_name:
            return "/products/%s/%s/%s" % (
                product_name,
                variant.get("name"),
                seg,
            )
    return "/bom/%s" % seg


def _revision_subfolders(sess):
    """The subfolders of a revision (bom/ link, docs/, used-in) with their
    counts, for the compact revision listing."""
    pal, model = sess.pal, sess.model
    rev_id = model.current_revision_id(sess.resolved)
    rows = []
    children = model.bom_children(rev_id)
    rows.append(
        [pal.blue("bom/"), "%d parts" % len(children)]
        if children
        else [pal.gray("bom/  " + pal.dim("(no BOM children)")), "0 parts"]
    )
    docs = model.documents(rev_id)
    rows.append([pal.blue("docs/"), "%d document(s)" % len(docs)])
    used = model.used_in(rev_id)
    rows.append(
        [pal.blue("used-in"), "%d parent BOM(s)" % len(used)]
        if used
        else [pal.gray("used-in"), "0 parent BOMs"]
    )
    return rows


def _cat_rows(pal, model, parts):
    """The /parts listing: every part category (plus _uncategorized when
    needed) with its part count. Returns (rows, json_data)."""
    counts = {}
    for p in parts:
        cid = p.get("categoryId")
        counts[cid] = counts.get(cid, 0) + 1
    cats = sorted(model.categories(), key=lambda c: str(c.get("name") or "").casefold())
    rows = [
        [
            pal.blue("/parts/" + sanitize_segment(str(c.get("name") or ""))),
            c.get("name") or "",
            str(counts.get(c.get("id"), 0)),
        ]
        for c in cats
    ]
    json_data = [{"name": c.get("name"), "count": counts.get(c.get("id"), 0)} for c in cats]
    if counts.get(None, 0):
        rows.append([pal.blue("/parts/" + UNCAT), UNCAT, str(counts[None])])
        json_data.append({"name": UNCAT, "count": counts[None]})
    return rows, json_data


# -- per-kind listings ---------------------------------------------------------


def _list_parts(sess):
    pal, model = sess.pal, sess.model
    parts = model.parts()
    rows, json_data = _cat_rows(pal, model, parts)
    emit(
        sess,
        render_table(pal, ["PATH", "CATEGORY", "PARTS"], rows)
        + "\n"
        + pal.dim("drill in: cd /parts/<category>"),
        json_data=json_data,
    )


def _list_category(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    cat = ctx["category"]  # None for _uncategorized
    cat_id = cat.get("id") if cat else None
    cat_seg = cat.get("name") if cat else UNCAT
    parts = [
        p
        for p in model.parts()
        if (cat_id is None and p.get("categoryId") is None)
        or p.get("categoryId") == cat_id
    ]
    parts.sort(key=lambda p: str(p.get("ipn") or "").casefold())
    if not parts:
        emit(
            sess,
            pal.dim("no parts in this category"),
            json_data=[],
        )
        return
    rows = [
        [
            pal.blue("/parts/%s/%s" % (sanitize_segment(str(cat_seg or UNCAT)), p.get("ipn"))),
            p.get("ipn") or "",
            p.get("description") or "",
        ]
        for p in parts
    ]
    emit(
        sess,
        render_table(pal, ["PATH", "IPN", "DESCRIPTION"], rows),
        json_data=[
            {
                "ipn": p.get("ipn"),
                "description": p.get("description"),
                "path": "/parts/%s/%s" % (sanitize_segment(str(cat_seg or UNCAT)), p.get("ipn")),
            }
            for p in parts
        ],
    )


def _list_part(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    part = ctx["part"]
    revs = sorted(
        (r for r in model.versions() if r.get("part_id") == part.get("id")),
        key=lambda r: str(r.get("revisionTag") or "").casefold(),
    )
    cat = ctx["category"]
    cat_name = (cat or {}).get("name") or UNCAT
    cat_seg = sanitize_segment(str(cat_name))
    kv = [
        ("IPN", part.get("ipn") or ""),
        ("description", part.get("description") or ""),
        ("category", cat_name),
    ]
    text = kv_table(pal, kv)
    text += "\n\n" + pal.bold("entries")
    rows = []
    if revs:
        for r in revs:
            try:
                ref = sanitize_segment(str(r.get("revisionTag") or ""))
            except ModelError:
                ref = str(r.get("id"))
            rows.append(
                [
                    pal.blue("/parts/%s/%s/%s" % (cat_seg, part.get("ipn"), ref)),
                    ref,
                    r.get("revisionTag") or "?",
                    _status_name(model, r.get("statusId")),
                ]
            )
    rows.insert(
        0, [pal.blue("mparts/"), "mparts", "", "%d row(s)" % len(model.part_manufacturers(part.get("id")))]
    )
    text += "\n" + render_table(pal, ["PATH", "TAG/ID", "TAG", "STATUS"], rows)
    emit(
        sess,
        text,
        json_data={
            "part": part,
            "revisions": revs,
            "mpnCount": len(model.part_manufacturers(part.get("id"))),
        },
    )


def _list_revision(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev = model.revision_context(ctx)
    kv = [
        ("IPN", rev.get("part_ipn") or ""),
        ("tag", rev.get("revisionTag") or ""),
        ("status", _status_name(model, rev.get("statusId"))),
        ("compliance", "%s / %s" % (rev.get("rohsStatus") or "unknown", rev.get("reachStatus") or "unknown")),
    ]
    text = kv_table(pal, kv)
    text += "\n\n" + pal.bold("entries")
    text += "\n" + render_table(pal, ["ENTRY", "CONTENTS"], _revision_subfolders(sess))
    emit(
        sess,
        text,
        json_data={
            "revision": rev,
            "mpnCount": len(model.part_manufacturers(rev.get("part_id"))),
            "docCount": len(model.documents(rev.get("id"))),
        },
    )


def _mpn_seg(m):
    """The MPN path segment: sanitized MPN, numeric row ID as fallback."""
    try:
        return sanitize_segment(str(m.get("mpn") or ""))
    except ModelError:
        return str(m.get("id"))


def _spn_seg(s):
    """The SPN path segment (display-only, rows are not addressable):
    sanitized SPN or '-'."""
    try:
        return sanitize_segment(str(s.get("spn") or ""))
    except ModelError:
        return "-"


def _parts_prefix(ctx):
    """The '/parts/<category>/<ipn>' prefix of the current part (the
    _uncategorized form when the part has no category)."""
    cat_name = (ctx.get("category") or {}).get("name") or UNCAT
    return "/parts/%s/%s" % (sanitize_segment(str(cat_name)), ctx["part"].get("ipn"))


def _list_mparts(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rows = model.part_manufacturers(ctx["part"]["id"])
    if not rows:
        emit(sess, pal.dim("no MPN rows (manufacturer rows) for this part"), json_data=[])
        return
    table = [
        [
            pal.blue(_parts_prefix(ctx) + "/mparts/" + _mpn_seg(m)),
            m.get("manufacturerName") or "?",
            m.get("mpn") or "",
            m.get("url") or pal.dim("-"),
        ]
        for m in rows
    ]
    emit(sess, render_table(pal, ["PATH", "MANUFACTURER", "MPN", "URL"], table), json_data=rows)


def _list_mpn(sess):
    pal, ctx = sess.pal, sess.resolved
    mpn = ctx["mpn"]
    sparts = sess.model.mpn_suppliers(mpn.get("id"))
    kv = [
        ("manufacturer", mpn.get("manufacturerName") or ""),
        ("MPN", mpn.get("mpn") or ""),
        ("description", mpn.get("description") or ""),
        ("url", mpn.get("url") or ""),
        ("spn rows", "%d row(s)" % len(sparts)),
    ]
    text = kv_table(pal, kv)
    text += "\n\n" + pal.bold("entries")
    text += "\n" + render_table(
        pal, ["ENTRY", "CONTENTS"], [[pal.blue("sparts/"), "%d row(s)" % len(sparts)]]
    )
    emit(sess, text, json_data={"mpn": mpn, "supplierCount": len(sparts)})


def _list_sparts(sess):
    pal, ctx, model = sess.pal, sess.resolved, sess.model
    rows = model.mpn_suppliers(ctx["mpn"]["id"])
    if not rows:
        emit(sess, pal.dim("no SPN rows (supplier rows) for this MPN"), json_data=[])
        return
    table = [
        [
            pal.blue(_parts_prefix(ctx) + "/mparts/" + _mpn_seg(ctx["mpn"]) + "/sparts/" + _spn_seg(s)),
            s.get("supplierName") or "?",
            s.get("spn") or "",
            s.get("url") or pal.dim("-"),
        ]
        for s in rows
    ]
    emit(sess, render_table(pal, ["PATH", "SUPPLIER", "SPN", "URL"], table), json_data=rows)


def _list_bom(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    node = ctx["bom_node"] if ctx["bom_node"] is not None else ctx["bom_root_node"]
    parent_id = node.get("id")
    variant_id = ctx["variant_id"]
    children = model.bom_children(parent_id, variant_id)
    header = [
        pal.bold("%s  (%s)" % (node.get("part_ipn") or "?", node.get("revisionTag") or "?")),
        "",
        "",
        "",
        "",
    ]
    rows = [
        [
            pal.blue(_seg(c)),
            qty_text(pal, c.get("quantity")),
            c.get("designators") or "",
            _cat_name(model, c.get("part_categoryId")),
            ", ".join(model.variant_labels(c.get("variantIDs")))
            or pal.dim("-  (all variants)"),
        ]
        for c in children
    ]
    footer = (
        "%d children (variant-filtered: any-match of '%s')"
        % (len(children), ctx["variant"].get("name"))
        if variant_id is not None
        else "%d children (unfiltered)" % len(children)
    )
    emit(
        sess,
        "\n".join(header)
        + "\n"
        + (
            render_table(
                pal,
                ["SEGMENT", "QTY", "DESIGNATORS", "CATEGORY", "VARIANTS"],
                rows,
            )
            if rows
            else pal.dim("no BOM children")
        )
        + "\n"
        + pal.dim(footer),
        json_data={
            "node": node,
            "children": children,
            "variantId": variant_id,
        },
    )


def _list_bom_root(sess):
    pal, model = sess.pal, sess.model
    rows = [
        [
            pal.blue("/bom/" + _seg(n)),
            n.get("part_ipn") or "",
            n.get("revisionTag") or "",
            _cat_name(model, n.get("part_categoryId")),
        ]
        for n in model.bom_discovery()
    ]
    emit(
        sess,
        render_table(pal, ["PATH", "IPN", "TAG", "CATEGORY"], rows)
        + "\n"
        + pal.dim(
            "%d revision(s) with a BOM (sorted by IPN, then tag)"
            % len(model.bom_discovery())
        ),
        json_data=[
            {"path": "/bom/" + _seg(n), "ipn": n.get("part_ipn"), "tag": n.get("revisionTag")}
            for n in model.bom_discovery()
        ],
    )


def _list_products(sess):
    pal, model = sess.pal, sess.model
    prods = sorted(model.products(), key=lambda p: str(p.get("name") or "").casefold())
    rows = [
        [pal.blue("/products/" + sanitize_segment(str(p.get("name") or ""))), p.get("name") or "", p.get("description") or "", str(len(model.variants_for_product(p.get("id"))))]
        for p in prods
    ]
    emit(
        sess,
        render_table(pal, ["PATH", "NAME", "DESCRIPTION", "VARIANTS"], rows),
        json_data=[
            {"name": p.get("name"), "description": p.get("description"), "variantCount": len(model.variants_for_product(p.get("id")))}
            for p in prods
        ],
    )


def _list_product(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    product = ctx["product"]
    variants = model.variants_for_product(product.get("id"))
    kv = [
        ("name", product.get("name") or ""),
        ("description", product.get("description") or ""),
        ("variants", "%d variant(s)" % len(variants)),
    ]
    rows = [
        [
            pal.blue("/products/%s/%s" % (sanitize_segment(str(product.get("name") or "")), v.get("name"))),
            v.get("name") or "",
            _root_label(model, v),
            str((model.bom_count(v.get("id")) or {}).get("count")),
        ]
        for v in variants
    ]
    text = kv_table(pal, kv) + "\n\n" + pal.bold("variants")
    text += "\n" + render_table(pal, ["PATH", "VARIANT", "ROOT", "BOM COUNT"], rows)
    emit(sess, text, json_data=dict(product, variants=variants))


def _list_variant(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    variant = ctx["variant"]
    root = model.revision_by_id(variant.get("revisionId"))
    count = (model.bom_count(variant.get("id")) or {}).get("count")
    kv = [
        ("name", variant.get("name") or ""),
        ("root", _root_label(model, variant)),
        ("bom count", str(count)),
    ]
    rows = [
        [
            pal.blue(
                "/products/%s/%s/%s"
                % (
                    sanitize_segment(str(ctx["product"].get("name") or "")),
                    variant.get("name"),
                    _seg(root),
                )
            ),
            _seg(root),
            root.get("revisionTag") or "",
        ]
    ]
    text = kv_table(pal, kv) + "\n\n" + pal.bold("entries (the variant's root revision - the tree below it is the filtered BOM)")
    text += "\n" + render_table(pal, ["PATH", "SEGMENT", "TAG"], rows)
    emit(sess, text, json_data=dict(variant, root=root, count=count))


def _list_masterdata(sess):
    pal, model = sess.pal, sess.model
    counts = {
        "part-cats": len(model.categories()),
        "firms": len(model.companies()),
        "doc-cats": len(model.doc_categories()),
        "stats": len(model.statuses()),
    }
    rows = [
        [pal.blue("/masterdata/" + sub), desc, str(counts[sub])]
        for sub, desc in MD_SUB_DESC
    ]
    emit(
        sess,
        render_table(pal, ["PATH", "CONTENTS", "ROWS"], rows),
        json_data=[{"name": s, "count": counts[s]} for s, _d in MD_SUB_DESC],
    )


def _list_masterdata_sub(sess, sub, rows):
    pal = sess.pal
    if sub == "categories":
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        rows = [
            [
                pal.blue("/masterdata/part-cats/" + sanitize_segment(str(c.get("name") or ""))),
                c.get("name") or "",
                c.get("iconUrl") or "",
            ]
            for c in items
        ]
        headers = ["PATH", "NAME", "ICON"]
        json_data = [
            {"name": c.get("name"), "iconUrl": c.get("iconUrl")} for c in items
        ]
    elif sub == "companies":
        types = {
            t.get("id"): t.get("name")
            for t in sess.model.company_types()
        }
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        rows = [
            [
                pal.blue("/masterdata/firms/" + sanitize_segment(str(c.get("name") or ""))),
                c.get("name") or "",
                types.get(c.get("typeId"), c.get("typeId") or ""),
            ]
            for c in items
        ]
        headers = ["PATH", "NAME", "TYPE"]
        json_data = [
            {"name": c.get("name"), "type": types.get(c.get("typeId"))}
            for c in items
        ]
    elif sub == "documentcategories":
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        rows = [
            [
                pal.blue("/masterdata/doc-cats/" + sanitize_segment(str(c.get("name") or ""))),
                c.get("name") or "",
            ]
            for c in items
        ]
        headers = ["PATH", "NAME"]
        json_data = [{"name": c.get("name")} for c in items]
    else:  # status
        items = sorted(rows, key=lambda s: str(s.get("name") or "").casefold())
        rows = [
            [
                pal.blue("/masterdata/stats/" + sanitize_segment(str(s.get("name") or ""))),
                s.get("name") or "",
                s.get("description") or "",
            ]
            for s in items
        ]
        headers = ["PATH", "NAME", "DESCRIPTION"]
        json_data = [
            {"name": s.get("name"), "description": s.get("description")}
            for s in items
        ]
    emit(
        sess,
        render_table(pal, headers, rows)
        if rows
        else pal.dim("no rows"),
        json_data=json_data,
    )


def _list_docs(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev_id = ctx["revision"].get("id")
    docs = model.documents(rev_id)
    by_cat = {}
    for d in docs:
        by_cat.setdefault(d.get("categoryId"), []).append(d)
    rows = []
    for cat_id in sorted(by_cat, key=lambda c: (c is None, str(c))):
        cat = model.find_doc_category(
            UNCAT if cat_id is None else str(cat_id)
        )
        name = cat.get("name") if cat else UNCAT
        seg = UNCAT if cat is None else sanitize_segment(str(cat.get("name") or ""))
        rows.append([pal.blue("docs/" + seg), name or UNCAT, str(len(by_cat[cat_id]))])
    if not rows:
        emit(sess, pal.dim("no documents for this revision"), json_data=[])
        return
    emit(
        sess,
        render_table(pal, ["PATH", "CATEGORY", "DOCS"], rows),
        json_data=[
            {"name": (model.find_doc_category(UNCAT if cid is None else str(cid)) or {}).get("name") or UNCAT, "count": len(by_cat[cid])}
            for cid in sorted(by_cat, key=lambda c: (c is None, str(c)))
        ],
    )


def _list_docs_cat(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev_id = ctx["revision"].get("id")
    cat = ctx["doc_category"]
    docs = model.documents(rev_id)
    in_cat = [
        d
        for d in docs
        if (cat is None and d.get("categoryId") is None)
        or (cat is not None and d.get("categoryId") == cat.get("id"))
    ]
    if not in_cat:
        emit(sess, pal.dim("no documents in this category"), json_data=[])
        return
    rows = [
        [
            pal.blue(
                "/parts/%s/%s/%s/docs/%s/%s"
                % (
                    sanitize_segment(str((ctx.get("category") or {}).get("name") or UNCAT)),
                    ctx["part"].get("ipn"),
                    sanitize_segment(str(ctx["revision"].get("revisionTag") or "")),
                    UNCAT if cat is None else sanitize_segment(str(cat.get("name") or "")),
                    sanitize_segment(str(d.get("fileName") or "")),
                )
            ),
            d.get("fileName") or "?",
            d.get("mimeType") or "?",
            _size(d.get("size")),
        ]
        for d in in_cat
    ]
    emit(
        sess,
        render_table(pal, ["PATH", "FILE", "MIME", "SIZE"], rows),
        json_data=[
            {
                "fileName": d.get("fileName"),
                "mimeType": d.get("mimeType"),
                "size": d.get("size"),
            }
            for d in in_cat
        ],
    )


def _list_document(sess):
    pal, ctx = sess.pal, sess.resolved
    doc = ctx["document"]
    rev_id = ctx["revision"].get("id")
    cat = ctx["doc_category"]
    kv = [
        ("file", doc.get("fileName") or ""),
        ("category", cat.get("name") if cat else UNCAT),
        ("mime", doc.get("mimeType") or ""),
        ("size", _size(doc.get("size"))),
        ("uploaded by", doc.get("uploadedBy") or ""),
        ("uploaded", str(doc.get("created") or "")[:10]),
    ]
    url = "documents/%s/%s/download" % (rev_id, doc.get("id"))
    text = kv_table(pal, kv) + "\n" + pal.dim("download (authed): %s" % url)
    emit(sess, text, json_data=dict(doc, downloadUrl=url))


def _list_used_in(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev_id = ctx["revision"].get("id")
    parents = model.used_in(rev_id)
    if not parents:
        emit(
            sess,
            pal.dim("not used in any BOM"),
            json_data=[],
        )
        return
    rows = [
        [
            pal.blue(_bom_target_path(model, p)),
            p.get("part_ipn") or "?",
            p.get("revisionTag") or "?",
            qty_text(pal, p.get("quantity")),
            p.get("designators") or "",
            ", ".join(model.variant_labels(p.get("variantIDs"))) or pal.dim("-"),
        ]
        for p in parents
    ]
    emit(
        sess,
        render_table(pal, ["TARGET", "PARENT IPN", "PARENT TAG", "QTY", "DESIGNATORS", "VARIANTS"], rows)
        + "\n"
        + pal.dim(
            "the target paths are cd-able (canonical, sanitized); "
            "'- ' in VARIANTS = all variants"
        ),
        json_data=[
            {
                "target": _bom_target_path(model, p),
                "parent": p.get("part_ipn"),
                "tag": p.get("revisionTag"),
            }
            for p in parents
        ],
    )


# -- special modes -------------------------------------------------------------


def _list_recursive(sess):
    pal, model = sess.pal, sess.model
    loc = sess.location
    if loc.kind == "parts":
        parts = model.parts()
        rows = []
        for p in sorted(
            parts,
            key=lambda p: (
                str(_cat_name(model, p.get("categoryId")) or UNCAT).casefold(),
                str(p.get("ipn") or "").casefold(),
            ),
        ):
            cat_name = _cat_name(model, p.get("categoryId")) or UNCAT
            rows.append(
                [
                    "1",
                    pal.blue(
                        "/parts/%s/%s"
                        % (sanitize_segment(cat_name), p.get("ipn"))
                    ),
                    cat_name,
                    p.get("ipn") or "",
                    p.get("description") or "",
                ]
            )
        emit(
            sess,
            render_table(pal, ["LEVEL", "PATH", "CATEGORY", "IPN", "DESCRIPTION"], rows)
            if rows
            else pal.dim("no parts"),
            json_data=[
                {"category": _cat_name(model, p.get("categoryId")) or UNCAT, "ipn": p.get("ipn"), "description": p.get("description")}
                for p in parts
            ],
        )
        return
    if loc.kind in ("revision", "docs"):
        rev_id = model.current_revision_id(sess.resolved)
        docs = model.documents(rev_id)
        rows = []
        for d in sorted(
            docs,
            key=lambda d: (
                d.get("categoryId") is None,
                str(d.get("fileName") or "").casefold(),
            ),
        ):
            cat = model.find_doc_category(
                UNCAT if d.get("categoryId") is None else str(d.get("categoryId"))
            )
            cat_name = cat.get("name") if cat else UNCAT
            rows.append(
                [
                    "1",
                    pal.blue(
                        "docs/%s/%s"
                        % (
                            UNCAT if d.get("categoryId") is None else sanitize_segment(cat_name),
                            sanitize_segment(str(d.get("fileName") or "")),
                        )
                    ),
                    cat_name,
                    d.get("fileName") or "?",
                    _size(d.get("size")),
                ]
            )
        emit(
            sess,
            render_table(pal, ["LEVEL", "PATH", "CATEGORY", "FILE", "SIZE"], rows)
            if rows
            else pal.dim("no documents"),
            json_data=[
                {
                    "category": (model.find_doc_category(UNCAT if d.get("categoryId") is None else str(d.get("categoryId"))) or {}).get("name") or UNCAT,
                    "fileName": d.get("fileName"),
                    "size": d.get("size"),
                }
                for d in docs
            ],
        )
        return
    raise UsageError(
        "list ** is only supported in the /parts workspace and under a "
        "revision's docs/",
        "cd to /parts or to .../docs first",
    )


def _list_assignable(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    if not (sess.location.kind in ("revision", "rev-bom") or sess.location.in_bom):
        raise UsageError(
            "list assignable needs a revision or BOM-node context",
            "cd into /parts/<category>/<ipn>/<tag> or a BOM node first",
        )
    parent_id = model.current_revision_id(ctx)
    rows = model.assignable(parent_id)
    table = [
        [
            pal.blue(_seg(c)),
            c.get("part_ipn") or "?",
            c.get("revisionTag") or "?",
            _cat_name(model, c.get("part_categoryId")),
            qty_text(pal, c.get("quantity")) or pal.dim("-"),
            c.get("designators") or pal.dim("-"),
            ", ".join(model.variant_labels(c.get("variantIDs"))) or pal.dim("-  (all variants)"),
        ]
        for c in rows
    ]
    emit(
        sess,
        render_table(
            pal,
            ["SEGMENT", "IPN", "TAG", "CATEGORY", "QTY", "DESIGNATORS", "VARIANTS"],
            table,
        )
        + "\n"
        + pal.dim(
            "%d assignable revision(s) (ancestors + this node are excluded "
            "server-side); QTY/DESIGNATORS are set when already assigned; "
            "empty VARIANTS = all variants"
            % len(rows)
        ),
        json_data=rows,
    )


# -- dispatch -------------------------------------------------------------------


def cmd_list(sess, args, flags):
    pal, model, loc = sess.pal, sess.model, sess.location
    if args:
        if args == ["**"]:
            _list_recursive(sess)
            return
        if args == ["assignable"]:
            _list_assignable(sess)
            return
        raise UsageError(
            "list takes no arguments (except '**' or 'assignable')"
        )

    kind = loc.kind
    if kind == "root":
        rows = [[pal.blue(name), desc] for name, desc in ROOT_ENTRIES]
        emit(
            sess,
            render_table(pal, ["FOLDER", "CONTENTS"], rows),
            json_data=[{"name": n, "description": d} for n, d in ROOT_ENTRIES],
        )
        return
    if kind == "parts":
        _list_parts(sess)
        return
    if kind == "category":
        _list_category(sess)
        return
    if kind == "part":
        _list_part(sess)
        return
    if kind == "revision":
        _list_revision(sess)
        return
    if kind == "mparts":
        _list_mparts(sess)
        return
    if kind == "mpn":
        _list_mpn(sess)
        return
    if kind == "sparts":
        _list_sparts(sess)
        return
    if kind == "bom-root":
        _list_bom_root(sess)
        return
    if kind == "bom":
        _list_bom(sess)
        return
    if kind == "products":
        _list_products(sess)
        return
    if kind == "product":
        _list_product(sess)
        return
    if kind == "variant":
        _list_variant(sess)
        return
    if kind == "masterdata":
        _list_masterdata(sess)
        return
    if kind == "masterdata-sub":
        sub = sess.resolved["masterdata_sub"]
        rows = {
            "categories": model.categories(),
            "companies": model.companies(),
            "documentcategories": model.doc_categories(),
            "status": model.statuses(),
        }[sub]
        _list_masterdata_sub(sess, sub, rows)
        return
    if kind == "docs":
        _list_docs(sess)
        return
    if kind == "docs-cat":
        _list_docs_cat(sess)
        return
    if kind == "document":
        _list_document(sess)
        return
    if kind == "used-in":
        _list_used_in(sess)
        return
    raise UsageError("list is not supported here")


COMMANDS = [
    Command(
        name="list",
        handler=cmd_list,
        description="list the contents of the current location",
        aliases=("ls", "dir"),
        usage="list | list ** | list assignable",
        path_first=True,
        example="list  ...  list /bom  ...  list **  ...  list assignable",
        detail=(
            "The contents of the current location: the workspaces at the "
            "root, categories/parts/revisions in the parts tree (a revision "
            "shows its subfolders bom/, docs/, used-in plus a compact "
            "summary), MPN/SPN rows, the BOM children of a node (or the "
            "discovery listing at /bom), products/variants (a variant lists "
            "exactly one entry: its root revision), master data, and "
            "documents. 'list **' lists everything below the location in one "
            "table with a level column (only /parts and a revision's docs/"
            "are supported); 'list assignable' shows the assignable revisions "
            "of the current revision/BOM node (cycle guard: ancestors + self "
            "excluded; already-assigned rows are marked with quantity, "
            "designators and the VARIANTS column (<product>/<variant> "
            "labels) - empty = all variants)."
        ),
        context="any",
    ),
]
