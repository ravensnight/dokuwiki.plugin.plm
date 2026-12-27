"""The 'ls'/'dir' command: list the contents of the current location."""

from ..commands import (
    Command,
    UsageError,
    _cat_name,
    _compliance_table,
    _root_label,
    _size,
    _status_name,
    emit,
)
from ..display import compliance_badge, kv_table, render_table
from ..location import ROOT_ENTRIES


def cmd_ls(sess, args, flags):
    pal, model, loc = sess.pal, sess.model, sess.location

    if loc.kind == "root":
        rows = [[pal.blue(name), desc] for name, desc in ROOT_ENTRIES]
        emit(
            sess,
            render_table(pal, ["FOLDER", "CONTENTS"], rows),
            json_data=[{"name": n, "description": d} for n, d in ROOT_ENTRIES],
        )
        return

    if loc.kind == "parts":
        parts = model.parts()
        rows = [
            [pal.blue(p.get("ipn") or ""), p.get("description") or "", _cat_name(model, p.get("categoryId"))]
            for p in parts
        ]
        emit(
            sess,
            render_table(pal, ["IPN", "DESCRIPTION", "CATEGORY"], rows),
            json_data=parts,
        )
        return

    if loc.kind == "part":
        part = sess.resolved["part"]
        text = pal.bold("Part ") + pal.blue(part.get("ipn"))
        text += "\n" + kv_table(
            pal,
            [
                ("IPN", part.get("ipn")),
                ("Description", part.get("description")),
                ("Category", _cat_name(model, part.get("categoryId"))),
                ("ID", part.get("id")),
            ],
        )
        revisions = [
            r for r in model.versions() if r.get("part_id") == part.get("id")
        ]
        rows = [
            [
                r.get("id"),
                pal.blue(r.get("revisionTag") or ""),
                _status_name(model, r.get("statusId")),
                compliance_badge(pal, r.get("rohsStatus")),
                compliance_badge(pal, r.get("reachStatus")),
            ]
            for r in revisions
        ]
        text += "\n\n" + pal.bold("Revisions")
        text += "\n" + render_table(
            pal, ["ID", "TAG", "STATUS", "ROHS", "REACH"], rows
        )
        text += "\n" + pal.dim("cd <id> to enter a revision")
        emit(sess, text, json_data=part)
        return

    if loc.kind == "revision":
        rev = sess.resolved["revision"]
        text = pal.bold("Revision ") + pal.blue(
            "%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag"))
        )
        text += "\n" + kv_table(
            pal,
            [
                ("Part", rev.get("part_ipn")),
                ("Description", rev.get("part_description")),
                ("Category", _cat_name(model, rev.get("part_categoryId"))),
                ("Revision Tag", rev.get("revisionTag")),
                ("Status", _status_name(model, rev.get("statusId"))),
                ("ID", rev.get("id")),
            ],
        )
        text += "\n\n" + pal.bold("Compliance")
        text += "\n" + _compliance_table(pal, model, rev)
        manufs = model.part_manufacturers(rev.get("part_id"))
        text += "\n\n" + pal.bold("Manufacturers (MPN)")
        text += "\n" + render_table(
            pal,
            ["MPN", "MANUFACTURER ID"],
            [[m.get("mpn") or "", m.get("manufacturerId")] for m in manufs],
        )
        suppliers = [
            s for m in manufs for s in model.mpn_suppliers(m.get("id"))
        ]
        text += "\n\n" + pal.bold("Suppliers (SPN)")
        text += "\n" + render_table(
            pal,
            ["SPN", "SUPPLIER ID"],
            [[s.get("spn") or "", s.get("supplierId")] for s in suppliers],
        )
        docs = model.documents(rev.get("id"))
        text += "\n\n" + pal.bold("Documents")
        text += "\n" + render_table(
            pal,
            ["NAME", "TYPE", "SIZE", "CATEGORY", "UPLOADED"],
            [
                [
                    pal.blue(d.get("fileName") or ""),
                    d.get("mimeType") or "",
                    _size(d.get("size")),
                    d.get("categoryName") or "",
                    d.get("created") or "",
                ]
                for d in docs
            ],
        )
        logo = model.logo(rev.get("id"))
        text += "\n\n" + pal.bold("Logo") + "  " + (
            logo.get("fileName") if logo else pal.gray("none")
        )
        text += "\n" + pal.dim("cd bom to explore the BOM of this revision")
        json_data = dict(rev)
        json_data["manufacturers"] = manufs
        json_data["suppliers"] = suppliers
        json_data["documents"] = docs
        json_data["logo"] = logo
        emit(sess, text, json_data=json_data)
        return

    if loc.kind == "products":
        products = model.products()
        rows = [
            [pal.blue(p.get("name") or ""), p.get("description") or ""]
            for p in products
        ]
        emit(
            sess,
            render_table(pal, ["NAME", "DESCRIPTION"], rows),
            json_data=products,
        )
        return

    if loc.kind in ("product", "variants"):
        product = sess.resolved["product"]
        variants = model.variants_for_product(product.get("id"))
        rows = [
            [pal.blue(v.get("name") or ""), _root_label(model, v), v.get("description") or ""]
            for v in variants
        ]
        table = render_table(pal, ["VARIANT", "ROOT PART", "DESCRIPTION"], rows)
        if loc.kind == "product":
            text = pal.bold("Product ") + pal.blue(product.get("name"))
            text += "\n" + kv_table(
                pal,
                [
                    ("Name", product.get("name")),
                    ("Description", product.get("description")),
                    ("ID", product.get("id")),
                ],
            )
            text += "\n\n" + pal.bold("Variants") + "\n" + table
            text += "\n" + pal.dim("cd <variant> to open a variant")
            json_data = dict(product, variants=variants)
        else:
            text = table
            json_data = variants
        emit(sess, text, json_data=json_data)
        return

    if loc.kind == "variant":
        variant = sess.resolved["variant"]
        root = model.revision_by_id(variant.get("revisionId"))
        text = pal.bold("Variant ") + pal.blue(variant.get("name"))
        text += "\n" + kv_table(
            pal,
            [
                ("Product", sess.resolved["product"].get("name")),
                ("Root Part", "%s/%s" % (root.get("part_ipn"), root.get("revisionTag"))),
                ("Root Revision ID", root.get("id")),
                ("Description", variant.get("description")),
                ("ID", variant.get("id")),
            ],
        )
        count = model.bom_count(variant.get("id")) or {}
        text += "\n\n" + pal.bold("BOM")
        text += "\n" + kv_table(
            pal,
            [
                ("Parts in BOM", count.get("count")),
                ("ROHS (aggregate)", compliance_badge(pal, count.get("rohsAgg"))),
                ("REACH (aggregate)", compliance_badge(pal, count.get("reachAgg"))),
            ],
        )
        text += "\n" + pal.dim("cd bom to explore the BOM")
        json_data = dict(variant, root=root, count=count)
        emit(sess, text, json_data=json_data)
        return

    if loc.kind == "bom":
        resolved = sess.resolved
        variant_id = resolved["variant_id"]
        parent_id = (
            resolved["bom_node"]["id"]
            if resolved["bom_node"] is not None
            else resolved["root_revision_id"]
        )
        children = model.bom_children(parent_id, variant_id)
        rows = []
        for child in children:
            qty = child.get("quantity")
            qty_text_cell = str(qty) if qty not in (None, 0) else "-"
            if qty not in (None, 0) and qty != 1:
                qty_text_cell = pal.orange(qty_text_cell)
            else:
                qty_text_cell = pal.gray(qty_text_cell)
            rows.append(
                [
                    child.get("id"),
                    pal.blue(child.get("part_ipn") or ""),
                    child.get("revisionTag") or "",
                    qty_text_cell,
                    child.get("designators") or "",
                    compliance_badge(pal, child.get("rohsAgg")),
                    compliance_badge(pal, child.get("reachAgg")),
                ]
            )
        title = "BOM children"
        if variant_id is not None:
            title += " (filtered by variant '%s')" % resolved["variant"].get("name")
        text = pal.bold(title)
        text += "\n" + render_table(
            pal,
            ["ID", "IPN", "TAG", "QTY", "DESIGNATORS", "ROHS", "REACH"],
            rows,
        )
        text += "\n" + pal.dim(
            "cd <ipn>/<id> to drill down, cd .. to go up, tree for the full tree"
        )
        emit(sess, text, json_data=children)
        return

    if loc.kind == "categories":
        rows = [
            [
                pal.blue(c.get("name") or ""),
                "yes" if c.get("rohsRequired") else "no",
                "yes" if c.get("reachRequired") else "no",
                c.get("iconName") or pal.gray("-"),
            ]
            for c in model.categories()
        ]
        emit(
            sess,
            render_table(
                pal, ["NAME", "ROHS REQUIRED", "REACH REQUIRED", "ICON"], rows
            ),
            json_data=model.categories(),
        )
        return

    if loc.kind == "companies":
        types = {t.get("id"): t.get("name") for t in model.company_types()}
        rows = [
            [
                pal.blue(c.get("name") or ""),
                types.get(c.get("typeId"), str(c.get("typeId"))),
                c.get("description") or "",
            ]
            for c in model.companies()
        ]
        emit(
            sess,
            render_table(pal, ["NAME", "TYPE", "DESCRIPTION"], rows),
            json_data=model.companies(),
        )
        return

    if loc.kind == "document-categories":
        rows = [
            [pal.blue(d.get("name") or ""), d.get("description") or ""]
            for d in model.doc_categories()
        ]
        emit(
            sess,
            render_table(pal, ["NAME", "DESCRIPTION"], rows),
            json_data=model.doc_categories(),
        )
        return

    if loc.kind == "statuses":
        rows = [
            [
                pal.blue(s.get("name") or ""),
                s.get("sortorder") or "",
                "yes" if s.get("active") else "no",
                s.get("description") or "",
            ]
            for s in model.statuses()
        ]
        emit(
            sess,
            render_table(
                pal, ["NAME", "SORT", "ACTIVE", "DESCRIPTION"], rows
            ),
            json_data=model.statuses(),
        )
        return

    raise UsageError("ls is not supported here")


COMMANDS = [
    Command(
        name="ls",
        handler=cmd_ls,
        description="list the contents of the current location",
        aliases=("dir",),
        path_first=True,
        example="ls",
        detail=(
            "Shows the entries of the current location as a table: root "
            "folders, all parts, part details (with revisions), a revision "
            "(attributes, compliance, MPN/SPN, documents, logo), products, "
            "variants, one level of BOM children, and the master data folders."
        ),
        context="any",
    ),
]
