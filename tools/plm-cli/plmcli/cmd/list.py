"""The 'list'/'ls'/'dir' command: the contents of the current location.

Per-location listings (round 2, plan 'Commands (Sequence 2)'), reworked
in round 5 (plan 'list-rework'): the standard listing is the plain list
of cd-able targets at the current location (one name per line); `-l` /
`--long` adds the detail table (first column NAME = the cd-able target
name, never the full path) plus the KV summary where the context has
one. `list **` (recursive, the only supported wildcard) and
`list assignable` are special modes with their own fixed output.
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
    ("pcats", "part categories"),
    ("firms", "companies (manufacturers + suppliers)"),
    ("ctypes", "company types"),
    ("dcats", "document categories"),
    ("stats", "revision statuses"),
]


def _emit_listing(sess, long, names, headers, rows, json_data,
                  footer=None, empty="no entries", prefix=None):
    """Render one listing in both modes (the round-5 `list` rework).

    Standard mode: one cd-able target name per line (no table).
    `-l`/`--long` mode: the detail table — first column `NAME` is the
    cd-able target name (never the full path), `prefix` (a KV summary,
    when the context has one) is shown above it.

    `names` and `rows` carry the same entries in the same order; the row's
    first cell is the cd name (blue)."""
    pal = sess.pal
    if long:
        text = (prefix + "\n\n") if prefix else ""
        text += render_table(pal, headers, rows) if rows else pal.dim(empty)
    else:
        text = (
            "\n".join(pal.blue(n) for n in names)
            if names
            else pal.dim(empty)
        )
    if footer:
        text += "\n" + pal.dim(footer)
    emit(sess, text, json_data=json_data)


# -- shared helpers ------------------------------------------------------------


def _seg(node):
    """The composite BOM-node segment of a revision-like node (sanitized)."""
    return composite_segment(
        str(node.get("part_ipn") or ""), str(node.get("revisionTag") or "")
    )


def _cat_seg(category):
    """The cd-able path segment of a part category (sanitized name)."""
    return sanitize_segment(str(category.get("name") or ""))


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
    counts, for the revision listing. Returns [(name, contents), ...]."""
    model = sess.model
    rev_id = model.current_revision_id(sess.resolved)
    children = model.bom_children(rev_id)
    docs = model.documents(rev_id)
    used = model.used_in(rev_id)
    return [
        (
            "bom/",
            "%d parts" % len(children)
            if children
            else "0 parts (no BOM children)",
        ),
        ("docs/", "%d document(s)" % len(docs)),
        (
            "used-in",
            "%d parent BOM(s)" % len(used)
            if used
            else "0 parent BOMs",
        ),
    ]


# -- per-kind listings ---------------------------------------------------------


def _list_parts(sess, long):
    pal, model = sess.pal, sess.model
    parts = model.parts()
    counts = {}
    for p in parts:
        cid = p.get("categoryId")
        counts[cid] = counts.get(cid, 0) + 1
    cats = sorted(model.categories(), key=lambda c: str(c.get("name") or "").casefold())
    # the cd-able form: the path segment is sanitized (names with spaces
    # are addressed by their sanitized segment)
    names = [_cat_seg(c) for c in cats]
    rows = [
        [pal.blue(_cat_seg(c)), str(counts.get(c.get("id"), 0))]
        for c in cats
    ]
    json_data = [
        {"name": c.get("name"), "count": counts.get(c.get("id"), 0)} for c in cats
    ]
    if counts.get(None, 0):
        names.append(UNCAT)
        rows.append([pal.blue(UNCAT), str(counts[None])])
        json_data.append({"name": UNCAT, "count": counts[None]})
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "PARTS"],
        rows,
        json_data,
        empty="no parts",
        footer="drill in: cd <category>",
    )


def _list_category(sess, long):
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
    names = [str(p.get("ipn") or "") for p in parts]
    rows = [[pal.blue(str(p.get("ipn") or "")), p.get("description") or ""] for p in parts]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "DESCRIPTION"],
        rows,
        [
            {
                "ipn": p.get("ipn"),
                "description": p.get("description"),
                "path": "/parts/%s/%s" % (sanitize_segment(str(cat_seg or UNCAT)), p.get("ipn")),
            }
            for p in parts
        ],
        empty="no parts in this category",
    )


def _list_part(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    part = ctx["part"]
    rev_count = len(
        [r for r in model.versions() if r.get("part_id") == part.get("id")]
    )
    cat = ctx["category"]
    cat_name = (cat or {}).get("name") or UNCAT
    kv = [
        ("IPN", part.get("ipn") or ""),
        ("description", part.get("description") or ""),
        ("category", cat_name),
    ]
    mpn_count = len(model.part_manufacturers(part.get("id")))
    names = ["mparts/", "revs/"]
    rows = [
        ["mparts/", "%d row(s)" % mpn_count],
        ["revs/", "%d revision(s)" % rev_count],
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CONTENTS"],
        rows,
        {
            "part": part,
            "mpnCount": mpn_count,
            "revCount": rev_count,
        },
        empty="no entries",
        prefix=kv_table(pal, kv),
    )


def _list_revs(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    part = ctx["part"]
    revs = sorted(
        (r for r in model.versions() if r.get("part_id") == part.get("id")),
        key=lambda r: str(r.get("revisionTag") or "").casefold(),
    )
    cat = ctx["category"]
    cat_name = (cat or {}).get("name") or UNCAT
    kv = [
        ("IPN", part.get("ipn") or ""),
        ("category", cat_name),
    ]
    names = []
    rows = []
    for r in revs:
        try:
            ref = sanitize_segment(str(r.get("revisionTag") or ""))
        except ModelError:
            ref = str(r.get("id"))
        names.append(ref)
        rows.append(
            [
                pal.blue(ref),
                r.get("revisionTag") or "?",
                _status_name(model, r.get("statusId")),
            ]
        )
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "TAG", "STATUS"],
        rows,
        {
            "revisions": revs,
        },
        empty="no revisions",
        prefix=kv_table(pal, kv),
    )


def _list_revision(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev = model.revision_context(ctx)
    kv = [
        ("IPN", rev.get("part_ipn") or ""),
        ("tag", rev.get("revisionTag") or ""),
        ("status", _status_name(model, rev.get("statusId"))),
        ("compliance", "%s / %s" % (rev.get("rohsStatus") or "unknown", rev.get("reachStatus") or "unknown")),
    ]
    subs = _revision_subfolders(sess)
    names = [name for name, _count in subs]
    rows = [[pal.blue(name), count] for name, count in subs]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CONTENTS"],
        rows,
        {
            "revision": rev,
            "mpnCount": len(model.part_manufacturers(rev.get("part_id"))),
            "docCount": len(model.documents(rev.get("id"))),
        },
        empty="no entries",
        prefix=kv_table(pal, kv),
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


def _list_mparts(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rows = model.part_manufacturers(ctx["part"]["id"])
    names = [_mpn_seg(m) for m in rows]
    table = [
        [
            pal.blue(_mpn_seg(m)),
            m.get("manufacturerName") or "?",
            m.get("mpn") or "",
            m.get("url") or pal.dim("-"),
        ]
        for m in rows
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "MANUFACTURER", "MPN", "URL"],
        table,
        rows,
        empty="no MPN rows (manufacturer rows) for this part",
    )


def _list_mpn(sess, long):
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
    _emit_listing(
        sess,
        long,
        ["sparts/"],
        ["NAME", "CONTENTS"],
        [[pal.blue("sparts/"), "%d row(s)" % len(sparts)]],
        {"mpn": mpn, "supplierCount": len(sparts)},
        empty="no entries",
        prefix=kv_table(pal, kv),
    )


def _list_sparts(sess, long):
    pal, ctx, model = sess.pal, sess.resolved, sess.model
    rows = model.mpn_suppliers(ctx["mpn"]["id"])
    names = [_spn_seg(s) for s in rows]
    table = [
        [
            pal.blue(_spn_seg(s)),
            s.get("supplierName") or "?",
            s.get("spn") or "",
            s.get("url") or pal.dim("-"),
        ]
        for s in rows
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "SUPPLIER", "SPN", "URL"],
        table,
        rows,
        empty="no SPN rows (supplier rows) for this MPN",
    )


def _list_spn(sess):
    pal, ctx = sess.pal, sess.resolved
    row = ctx["spn"]
    kv = [
        ("supplier", row.get("supplierName") or ""),
        ("SPN", row.get("spn") or ""),
        ("url", row.get("url") or ""),
    ]
    emit(sess, kv_table(pal, kv), json_data=row)


def _list_bom(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    node = ctx["bom_node"] if ctx["bom_node"] is not None else ctx["bom_root_node"]
    parent_id = node.get("id")
    variant_id = ctx["variant_id"]
    children = model.bom_children(parent_id, variant_id)
    names = [_seg(c) for c in children]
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
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "QTY", "DESIGNATORS", "CATEGORY", "VARIANTS"],
        rows,
        {
            "node": node,
            "children": children,
            "variantId": variant_id,
        },
        footer=footer,
        empty="no BOM children",
        prefix=pal.bold(
            "%s  (%s)" % (node.get("part_ipn") or "?", node.get("revisionTag") or "?")
        ),
    )


def _list_bom_root(sess, long):
    pal, model = sess.pal, sess.model
    nodes = model.bom_discovery()
    names = [_seg(n) for n in nodes]
    rows = [
        [
            pal.blue(_seg(n)),
            _cat_name(model, n.get("part_categoryId")),
        ]
        for n in nodes
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CATEGORY"],
        rows,
        [
            {"path": "/bom/" + _seg(n), "ipn": n.get("part_ipn"), "tag": n.get("revisionTag")}
            for n in nodes
        ],
        empty="no revisions with a BOM",
        footer="%d revision(s) with a BOM (sorted by IPN, then tag)" % len(nodes),
    )


def _list_products(sess, long):
    pal, model = sess.pal, sess.model
    prods = sorted(model.products(), key=lambda p: str(p.get("name") or "").casefold())
    names = [sanitize_segment(str(p.get("name") or "")) for p in prods]
    rows = [
        [
            pal.blue(sanitize_segment(str(p.get("name") or ""))),
            p.get("description") or "",
            str(len(model.variants_for_product(p.get("id")))),
        ]
        for p in prods
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "DESCRIPTION", "VARIANTS"],
        rows,
        [
            {"name": p.get("name"), "description": p.get("description"), "variantCount": len(model.variants_for_product(p.get("id")))}
            for p in prods
        ],
        empty="no products",
    )


def _list_product(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    product = ctx["product"]
    variants = model.variants_for_product(product.get("id"))
    kv = [
        ("name", product.get("name") or ""),
        ("description", product.get("description") or ""),
        ("variants", "%d variant(s)" % len(variants)),
    ]
    names = [str(v.get("name") or "") for v in variants]
    rows = [
        [
            pal.blue(str(v.get("name") or "")),
            _root_label(model, v),
            str((model.bom_count(v.get("id")) or {}).get("count")),
        ]
        for v in variants
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "ROOT", "BOM COUNT"],
        rows,
        dict(product, variants=variants),
        empty="no variants",
        prefix=kv_table(pal, kv),
    )


def _list_variant(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    variant = ctx["variant"]
    root = model.revision_by_id(variant.get("revisionId"))
    count = (model.bom_count(variant.get("id")) or {}).get("count")
    kv = [
        ("name", variant.get("name") or ""),
        ("root", _root_label(model, variant)),
        ("bom count", str(count)),
    ]
    seg = _seg(root)
    rows = [
        [
            pal.blue(seg),
            root.get("revisionTag") or "",
        ]
    ]
    _emit_listing(
        sess,
        long,
        [seg],
        ["NAME", "TAG"],
        rows,
        dict(variant, root=root, count=count),
        empty="no root revision",
        prefix=kv_table(pal, kv)
        + "\n\n"
        + pal.dim("entries: the variant's root revision - the tree below it is the filtered BOM"),
    )


def _list_masterdata(sess, long):
    pal, model = sess.pal, sess.model
    counts = {
        "pcats": len(model.categories()),
        "firms": len(model.companies()),
        "ctypes": len(model.company_types()),
        "dcats": len(model.doc_categories()),
        "stats": len(model.statuses()),
    }
    names = ["%s/" % sub for sub, _desc in MD_SUB_DESC]
    rows = [
        [pal.blue("%s/" % sub), desc, str(counts[sub])]
        for sub, desc in MD_SUB_DESC
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CONTENTS", "ROWS"],
        rows,
        [{"name": s, "count": counts[s]} for s, _d in MD_SUB_DESC],
        empty="no entries",
    )


def _list_masterdata_sub(sess, sub, rows, long):
    pal = sess.pal
    if sub == "categories":
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        names = [str(c.get("name") or "") for c in items]
        table = [
            [pal.blue(str(c.get("name") or ""))]
            for c in items
        ]
        headers = ["NAME"]
        json_data = [
            {"name": c.get("name"), "iconUrl": c.get("iconUrl")} for c in items
        ]
    elif sub == "companies":
        types = {
            t.get("id"): t.get("name")
            for t in sess.model.company_types()
        }
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        names = [str(c.get("name") or "") for c in items]
        table = [
            [
                pal.blue(str(c.get("name") or "")),
                types.get(c.get("typeId"), c.get("typeId") or ""),
            ]
            for c in items
        ]
        headers = ["NAME", "TYPE"]
        json_data = [
            {"name": c.get("name"), "type": types.get(c.get("typeId"))}
            for c in items
        ]
    elif sub == "documentcategories":
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        names = [str(c.get("name") or "") for c in items]
        table = [
            [pal.blue(str(c.get("name") or ""))]
            for c in items
        ]
        headers = ["NAME"]
        json_data = [{"name": c.get("name")} for c in items]
    else:  # status, companytypes (same NAME/DESCRIPTION shape)
        items = sorted(rows, key=lambda s: str(s.get("name") or "").casefold())
        names = [str(s.get("name") or "") for s in items]
        table = [
            [
                pal.blue(str(s.get("name") or "")),
                s.get("description") or "",
            ]
            for s in items
        ]
        headers = ["NAME", "DESCRIPTION"]
        json_data = [
            {"name": s.get("name"), "description": s.get("description")}
            for s in items
        ]
    _emit_listing(
        sess,
        long,
        names,
        headers,
        table,
        json_data,
        empty="no rows",
    )


def _list_docs(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev_id = ctx["revision"].get("id")
    docs = model.documents(rev_id)
    by_cat = {}
    for d in docs:
        by_cat.setdefault(d.get("categoryId"), []).append(d)
    ordered = sorted(by_cat, key=lambda c: (c is None, str(c)))
    names = []
    rows = []
    json_data = []
    for cat_id in ordered:
        cat = model.find_doc_category(
            UNCAT if cat_id is None else str(cat_id)
        )
        name = cat.get("name") if cat else UNCAT
        seg = UNCAT if cat is None else sanitize_segment(str(name or ""))
        names.append(seg)
        rows.append([pal.blue(seg), str(len(by_cat[cat_id]))])
        json_data.append({"name": name or UNCAT, "count": len(by_cat[cat_id])})
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "DOCS"],
        rows,
        json_data,
        empty="no documents for this revision",
    )


def _list_docs_cat(sess, long):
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
    names = [sanitize_segment(str(d.get("fileName") or "")) for d in in_cat]
    rows = [
        [
            pal.blue(sanitize_segment(str(d.get("fileName") or ""))),
            d.get("mimeType") or "?",
            _size(d.get("size")),
        ]
        for d in in_cat
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "MIME", "SIZE"],
        rows,
        [
            {
                "fileName": d.get("fileName"),
                "mimeType": d.get("mimeType"),
                "size": d.get("size"),
            }
            for d in in_cat
        ],
        empty="no documents in this category",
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


def _list_used_in(sess, long):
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
    # Sonderfall: die Zeilen sind Fremdknoten - der cd-Target ist zwingend
    # der (kanonische, sanitisierte) Vollpfad, nicht ein lokaler Name.
    targets = [_bom_target_path(model, p) for p in parents]
    names = targets
    rows = [
        [
            pal.blue(targets[i]),
            qty_text(pal, p.get("quantity")),
            p.get("designators") or "",
            ", ".join(model.variant_labels(p.get("variantIDs"))) or pal.dim("-"),
        ]
        for i, p in enumerate(parents)
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["TARGET", "QTY", "DESIGNATORS", "VARIANTS"],
        rows,
        [
            {
                "target": targets[i],
                "parent": p.get("part_ipn"),
                "tag": p.get("revisionTag"),
            }
            for i, p in enumerate(parents)
        ],
        empty="not used in any BOM",
        footer="the target paths are cd-able (canonical, sanitized); "
        "'- ' in VARIANTS = all variants",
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
            "cd into /parts/<category>/<ipn>/revs/<tag> or a BOM node first",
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
    long = bool(flags.get("long"))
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
        names = ["%s/" % name for name, _desc in ROOT_ENTRIES]
        rows = [[pal.blue("%s/" % name), desc] for name, desc in ROOT_ENTRIES]
        _emit_listing(
            sess,
            long,
            names,
            ["NAME", "CONTENTS"],
            rows,
            [{"name": n, "description": d} for n, d in ROOT_ENTRIES],
            empty="no entries",
        )
        return
    if kind == "parts":
        _list_parts(sess, long)
        return
    if kind == "category":
        _list_category(sess, long)
        return
    if kind == "part":
        _list_part(sess, long)
        return
    if kind == "revs":
        _list_revs(sess, long)
        return
    if kind == "revision":
        _list_revision(sess, long)
        return
    if kind == "mparts":
        _list_mparts(sess, long)
        return
    if kind == "mpn":
        _list_mpn(sess, long)
        return
    if kind == "sparts":
        _list_sparts(sess, long)
        return
    if kind == "spn":
        _list_spn(sess)
        return
    if kind == "bom-root":
        _list_bom_root(sess, long)
        return
    if kind == "bom":
        _list_bom(sess, long)
        return
    if kind == "products":
        _list_products(sess, long)
        return
    if kind == "product":
        _list_product(sess, long)
        return
    if kind == "variant":
        _list_variant(sess, long)
        return
    if kind == "masterdata":
        _list_masterdata(sess, long)
        return
    if kind == "masterdata-sub":
        sub = sess.resolved["masterdata_sub"]
        rows = {
            "categories": model.categories(),
            "companies": model.companies(),
            "companytypes": model.company_types(),
            "documentcategories": model.doc_categories(),
            "status": model.statuses(),
        }[sub]
        _list_masterdata_sub(sess, sub, rows, long)
        return
    if kind == "docs":
        _list_docs(sess, long)
        return
    if kind == "docs-cat":
        _list_docs_cat(sess, long)
        return
    if kind == "document":
        _list_document(sess)
        return
    if kind == "used-in":
        _list_used_in(sess, long)
        return
    raise UsageError("list is not supported here")


COMMANDS = [
    Command(
        name="list",
        handler=cmd_list,
        description="list the contents of the current location",
        aliases=("ls", "dir"),
        usage="list | list -l | list ** | list assignable",
        flags=(("long", False, False, "l"),),
        path_first=True,
        example="list  ...  list -l  ...  list /bom  ...  list **  ...  list assignable",
        detail=(
            "The contents of the current location. Standard mode: the plain "
            "list of cd-able targets at the location (one name per line - "
            "details via 'get'). '-l'/'--long' adds the detail table (first "
            "column NAME is the cd-able target name, never the full path) "
            "plus the summary of the current object. Contexts: the "
            "workspaces at the root, categories/parts (mparts/, revs/)/"
            "revisions in the parts tree (a revision shows its subfolders "
            "bom/, docs/, used-in), MPN/SPN rows, the BOM children of a node (or the "
            "discovery listing at /bom), products/variants (a variant lists "
            "exactly one entry: its root revision), master data, and "
            "documents. 'list **' lists everything below the location in one "
            "table with a level column (only /parts and a revision's docs/"
            "are supported); 'list assignable' shows the assignable revisions "
            "of the current revision/BOM node (cycle guard: ancestors + self "
            "excluded; already-assigned rows are marked with quantity, "
            "designators and the VARIANTS column (<product>/<variant> "
            "labels) - empty = all variants). Special case 'used-in': the "
            "targets are foreign BOM nodes, so its listing shows canonical "
            "full paths (the cd-able targets) in both modes."
        ),
        context="any",
    ),
]