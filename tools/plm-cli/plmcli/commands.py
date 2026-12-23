"""Command registry and handlers.

Every command is a `Command` object; the registry (REGISTRY) is the single
source of truth for the help output, the REPL tab-completer, the context
validation and the single-shot dispatch. A command without a registry
entry does not exist.
"""

import json
import os
import sys
import tempfile
import urllib.error
from dataclasses import dataclass, field

from .api import ApiError

from .display import (
    compliance_badge,
    error,
    kv_table,
    qty_text,
    render_table,
    status_cell,
    warning,
)
from .install import InstallError
from .install import install as install_tool
from .install import remove as remove_tool
from .model import MASTER_FOLDERS, Location, ModelError, NotFound, ROOT_ENTRIES, join_path


# -- errors ---------------------------------------------------------------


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


# -- command / session data structures -------------------------------------

_UNSET = object()


@dataclass
class Command:
    name: str
    handler: object
    description: str = ""
    aliases: tuple = ()
    usage: str = ""
    detail: str = ""
    example: str = ""
    context: str = "any"  # any | revision | bom
    flags: tuple = ()  # ((long, has_value, default), ...)
    path_first: bool = False  # single-shot: first positional arg is the path
    write: bool = False  # state-changing -> confirm in the REPL
    local: bool = False  # no API/config needed
    repl_only: bool = False


@dataclass
class Session:
    model: object
    pal: object
    config: object
    location: object
    resolved: dict
    json_out: bool = False
    confirm: object = None  # REPL passes a confirmation callable, single-shot None
    repl: bool = False  # True in the interactive shell (gates repl-only commands)
    back_stack: list = None  # location history for 'cd -'/'back' (REPL only)


def emit(sess, text=None, json_data=None):
    """Print raw JSON in --json mode (when json_data is available),
    otherwise the formatted text."""
    if sess.json_out and json_data is not None:
        print(json.dumps(json_data, indent=2, ensure_ascii=False))
        return
    if text is not None:
        print(text)
    elif json_data is not None:
        print(json.dumps(json_data, indent=2, ensure_ascii=False))


def parse_flags(cmd, tokens):
    """Split tokens into (positional_args, flags_dict) per the command's
    flag schema. Raises UsageError on unknown flags or missing values."""
    specs = {f[0]: f for f in cmd.flags}
    args = []
    flags = {f[0]: f[2] for f in cmd.flags}
    end_flag = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not end_flag and tok == "--":
            end_flag = True
        elif not end_flag and tok.startswith("--") and len(tok) > 2:
            name = tok[2:]
            has_eq = "=" in name
            if has_eq:
                name, value = name.split("=", 1)
            spec = specs.get(name)
            if spec is None:
                raise UsageError(
                    "unknown flag --%s for '%s'" % (name, cmd.name),
                    "try 'help %s'" % cmd.name,
                )
            if spec[1]:
                if has_eq:
                    flags[name] = value
                else:
                    i += 1
                    if i >= len(tokens):
                        raise UsageError("flag --%s needs a value" % name)
                    flags[name] = tokens[i]
            else:
                if has_eq:
                    raise UsageError("flag --%s takes no value" % name)
                flags[name] = True
        else:
            args.append(tok)
        i += 1
    return args, flags


# -- small render helpers ---------------------------------------------------


def _size(value):
    try:
        size = int(value)
    except (TypeError, ValueError):
        return "-"
    if size < 1024:
        return "%d B" % size
    if size < 1024 * 1024:
        return "%.1f KiB" % (size / 1024.0)
    return "%.1f MiB" % (size / (1024.0 * 1024.0))


def _cat_name(model, category_id):
    cat = model.category_by_id(category_id)
    return cat.get("name") if cat else ""


def _status_name(model, status_id):
    for status in model.statuses():
        if status.get("id") == status_id:
            return status.get("name")
    return status_id or ""


def _root_label(model, variant):
    try:
        root = model.revision_by_id(variant.get("revisionId"))
        return "%s/%s" % (root.get("part_ipn"), root.get("revisionTag"))
    except NotFound:
        return "id %s" % variant.get("revisionId")


def _compliance_table(pal, model, rev, node=None):
    """Status + comment per regulation; `node` (BOM context) adds the
    calculated aggregate column."""
    cat = model.category_by_id(rev.get("part_categoryId"))
    rows = []
    for i, reg in enumerate(("rohs", "reach")):
        required = "yes" if (cat or {}).get(reg + "Required", 1) else "no"
        status = rev.get(reg + "Status") or "unknown"
        comment = rev.get(reg + "Comment") or ""
        row = [
            reg.upper(),
            required,
            compliance_badge(pal, status),
            pal.dim(comment) if comment else pal.gray("-"),
        ]
        if node is not None:
            row.append(compliance_badge(pal, node.get(reg + "Agg")))
        rows.append(row)
    headers = ["REGULATION", "REQUIRED", "STATUS", "COMMENT"]
    if node is not None:
        headers.append("CALCULATED")
    return render_table(pal, headers, rows)


# -- ls ---------------------------------------------------------------------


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


# -- pwd / get ---------------------------------------------------------------


def cmd_pwd(sess, args, flags):
    if args:
        raise UsageError("pwd takes no arguments")
    emit(sess, sess.location.path, json_data={"path": sess.location.path})


def _current_json(sess):
    """The full JSON object for the current location."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind == "root":
        return [{"name": n, "description": d} for n, d in ROOT_ENTRIES]
    if kind == "parts":
        return model.parts()
    if kind == "part":
        return resolved["part"]
    if kind == "revision":
        rev = resolved["revision"]
        manufs = model.part_manufacturers(rev.get("part_id"))
        data = dict(rev)
        data["manufacturers"] = manufs
        data["suppliers"] = [
            s for m in manufs for s in model.mpn_suppliers(m.get("id"))
        ]
        data["documents"] = model.documents(rev.get("id"))
        data["logo"] = model.logo(rev.get("id"))
        return data
    if kind == "products":
        return model.products()
    if kind == "product":
        return dict(resolved["product"], variants=model.variants_for_product(resolved["product"].get("id")))
    if kind == "variants":
        return model.variants_for_product(resolved["product"].get("id"))
    if kind == "variant":
        variant = resolved["variant"]
        count = model.bom_count(variant.get("id")) or {}
        return dict(
            variant,
            root=model.revision_by_id(variant.get("revisionId")),
            count=count,
        )
    if kind == "bom":
        variant_id = resolved["variant_id"]
        parent_id = (
            resolved["bom_node"]["id"]
            if resolved["bom_node"] is not None
            else resolved["root_revision_id"]
        )
        data = {
            "node": resolved["bom_node"]
            if resolved["bom_node"] is not None
            else model.revision_by_id(parent_id),
            "children": model.bom_children(parent_id, variant_id),
            "variantId": variant_id,
        }
        return data
    if kind == "categories":
        return model.categories()
    if kind == "companies":
        return model.companies()
    if kind == "document-categories":
        return model.doc_categories()
    if kind == "statuses":
        return model.statuses()
    raise UsageError("get is not supported here")


def cmd_get(sess, args, flags):
    data = _current_json(sess)
    if not args:
        emit(sess, None, json_data=data)
        return
    if not isinstance(data, dict):
        raise UsageError(
            "field selection only works in single-object contexts "
            "(part, revision, product, variant, BOM node)"
        )
    missing = [key for key in args if key not in data]
    if missing:
        raise UsageError(
            "unknown field(s): %s" % ", ".join(missing),
            "available: %s" % ", ".join(sorted(data)),
        )
    if len(args) == 1:
        value = data[args[0]]
        if isinstance(value, (dict, list)):
            print(json.dumps(value, indent=2, ensure_ascii=False))
        else:
            print(value)
    else:
        print(json.dumps({key: data[key] for key in args}, indent=2, ensure_ascii=False))


# -- tree ---------------------------------------------------------------------


def cmd_tree(sess, args, flags):
    loc, resolved = sess.location, sess.resolved
    if loc.kind not in ("bom", "variant"):
        raise UsageError(
            "tree needs a BOM context",
            "cd into a BOM first (…/bom or …/variants/<v>/bom)",
        )
    pal, model = sess.pal, sess.model
    max_depth = int(flags.get("depth") or 3)
    variant_id = resolved["variant_id"]
    if loc.kind == "variant":
        root_id = resolved["root_revision_id"]
    else:
        root_id = (
            resolved["bom_node"]["id"]
            if resolved["bom_node"] is not None
            else resolved["root_revision_id"]
        )

    lines = []
    counter = {"nodes": 0, "truncated": 0}

    def walk(revision_id, prefix, level):
        children = model.bom_children(revision_id, variant_id)
        for i, child in enumerate(children):
            counter["nodes"] += 1
            last = i == len(children) - 1
            connector = "└── " if last else "├── "
            label = "%s %s%s" % (
                child.get("part_ipn") or "?",
                child.get("revisionTag") or "?",
                qty_text(pal, child.get("quantity")),
            )
            if child.get("designators"):
                label += " " + pal.dim("(%s)" % child.get("designators"))
            lines.append(prefix + pal.blue(connector) + label)
            has_children = bool(model.bom_children(child.get("id"), variant_id))
            if has_children and level >= max_depth:
                counter["truncated"] += 1
                continue
            if has_children:
                extension = "    " if last else "│   "
                walk(child.get("id"), prefix + extension, level + 1)

    root_label = "BOM"
    if variant_id is not None:
        root_label += " of variant '%s'" % resolved["variant"].get("name")
    lines.append(pal.bold(root_label))
    walk(root_id, "", 1)

    text = "\n".join(lines)
    # count footer
    if variant_id is not None:
        count = model.bom_count(variant_id) or {}
        text += "\n" + pal.dim(
            "%s parts in BOM (server count)" % count.get("count")
        )
        json_data = dict(count)
    else:
        text += "\n" + pal.dim(
            "%s nodes shown%s (no variant filter - no server count)"
            % (
                counter["nodes"],
                ", %s deeper levels not fetched" % counter["truncated"]
                if counter["truncated"]
                else "",
            )
        )
        json_data = {"count": counter["nodes"], "truncated": counter["truncated"]}
    if counter["truncated"]:
        text += "\n" + pal.dim("(depth limit %d - use --depth for more)" % max_depth)
    emit(sess, text, json_data=json_data)
    return


# -- search ---------------------------------------------------------------------


def cmd_search(sess, args, flags):
    if not args:
        raise UsageError("search needs a text argument")
    needle = args[0].casefold()
    pal, model = sess.pal, sess.model
    rows = []
    for part in model.parts():
        haystack = " ".join(
            [part.get("ipn") or "", part.get("description") or ""]
        ).casefold()
        if needle in haystack:
            rows.append([pal.blue("/parts/" + part.get("ipn")), "part", part.get("description") or ""])
    for product in model.products():
        haystack = " ".join(
            [product.get("name") or "", product.get("description") or ""]
        ).casefold()
        if needle in haystack:
            rows.append([pal.blue("/products/" + product.get("name")), "product", product.get("description") or ""])
    if not rows:
        emit(sess, pal.dim("no match for '%s'" % args[0]), json_data=[])
        return
    emit(
        sess,
        render_table(pal, ["PATH", "KIND", "DESCRIPTION"], rows),
        json_data=[{"path": r[0], "kind": r[1], "description": r[2]} for r in rows],
    )


# -- compliance ---------------------------------------------------------------

COMPLIANCE_STATUSES = ("unknown", "auto_conform", "reviewed_conform", "non_conform")


def _require_revision(sess):
    if not sess.location.in_revision:
        raise UsageError(
            "this command needs a revision context",
            "cd into /parts/<ipn>/<revId> or a BOM node first",
        )
    rev = sess.model.revision_context(sess.resolved)
    if rev is None:
        raise NotFoundError("no revision object for the current location")
    return rev


def cmd_compliance(sess, args, flags):
    rev = _require_revision(sess)
    node = sess.resolved.get("bom_node") if sess.location.in_bom else None
    pal = sess.pal
    text = pal.bold("Compliance ") + pal.blue(
        "%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag"))
    )
    text += "\n" + _compliance_table(pal, sess.model, rev, node=node)
    if node is not None:
        text += "\n" + pal.dim(
            "calculated = aggregate over the BOM children of this node "
            "(only categories with the flag set count)"
        )
    emit(sess, text, json_data=dict(rev, node=node))


def cmd_compliance_set(sess, args, flags):
    if not args:
        raise UsageError("usage: compliance set <rohs|reach> [<status>] [--comment TEXT]")
    reg = args[0].lower()
    if reg not in ("rohs", "reach"):
        raise UsageError(
            "unknown regulation '%s'" % args[0], "valid: rohs, reach"
        )
    status = args[1].lower() if len(args) > 1 else None
    comment = flags.get("comment", _UNSET)
    if comment is None:
        comment = _UNSET  # flag default None means "not provided"
    if status is not None and status not in COMPLIANCE_STATUSES:
        raise UsageError(
            "invalid status '%s'" % status,
            "valid: %s" % ", ".join(COMPLIANCE_STATUSES),
        )
    rev = _require_revision(sess)
    existing_comment = (rev.get(reg + "Comment") or "").strip()
    new_comment = existing_comment
    if comment is not _UNSET:
        new_comment = str(comment).strip()
    if status in ("reviewed_conform", "non_conform") and not new_comment:
        raise UsageError(
            "status '%s' requires a comment" % status,
            "pass --comment TEXT (server-side rule)",
        )
    payload = {}
    if status is not None:
        payload[reg + "Status"] = status
    if comment is not _UNSET and new_comment != existing_comment:
        payload[reg + "Comment"] = new_comment
    if not payload:
        raise UsageError("nothing to change (status and comment already match)")

    result = _put_with_confirm(sess, "content/versions/%s" % rev.get("id"), payload)
    pal = sess.pal
    emit(
        sess,
        pal.green("updated ")
        + pal.blue("%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag")))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in payload.items()),
        json_data=result,
    )


def _put_with_confirm(sess, path, payload):
    if sess.confirm is not None:
        print("PUT %s  %s" % (path, json.dumps(payload)))
        answer = input("Proceed? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise UsageError("aborted")
    try:
        return sess.model.client.put_json(path, payload)
    except ApiError as exc:
        raise_from_api(exc)


# -- cd ---------------------------------------------------------------------


def _expand_bom_shortcut(model, target):
    """`/products/<name>/bom` (variant omitted, plan §3): exactly one variant
    resolves directly, anything else raises with the variant list."""
    segments = [s for s in target.split("/") if s]
    if len(segments) == 3 and segments[0] == "products" and segments[2] == "bom":
        name = segments[1]
        product = model.find_product(name)  # NotFound -> exit 3
        variants = model.variants_for_product(product.get("id"))
        if len(variants) == 1:
            return "/".join([segments[0], name, "variants", variants[0].get("name")])
        names = ", ".join("'%s'" % v.get("name") for v in variants)
        raise UsageError(
            "product '%s' has %d variants - pick one" % (name, len(variants)),
            "use cd /products/%s/variants/<name>; available: %s" % (name, names),
        )
    return target


def cmd_cd(sess, args, flags):
    if sess.back_stack is None:
        raise UsageError(
            "cd only works in the interactive shell",
            "in single-shot mode pass the path directly, e.g. 'plm ls /parts/IPN'",
        )
    target = " ".join(args).strip()
    if target in ("-", "back"):
        if not sess.back_stack:
            raise UsageError("no previous location to go back to")
        sess.location, sess.resolved = sess.back_stack.pop()
        return
    if not target:
        target = "/"
    if ".." in target.split("/"):
        # '..' pops one Location level per segment, and BOM drill-down pairs
        # pop as a unit (Location.parent); trailing segments are re-joined
        # relative to the result
        base = sess.location
        rest = []
        for seg in target.split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                if base.segments:
                    base = base.parent()
            else:
                rest.append(seg)
        target = join_path(base.path, "/".join(rest))
    else:
        # relative targets resolve against the current location (join_path
        # leaves absolute targets unchanged)
        target = join_path(sess.location.path, target)
    target = _expand_bom_shortcut(sess.model, target)
    try:
        loc = Location.parse(target)
    except ModelError as exc:
        raise UsageError(str(exc), "try 'ls' to see where you can cd to")
    # validate before moving: a dead path is an error, not a new location
    ctx = sess.model.resolve(loc)
    sess.back_stack.append((sess.location, sess.resolved))
    sess.location = loc
    sess.resolved = ctx


# -- doc import ---------------------------------------------------------------


def _resolve_doc_category(model, value):
    """Name -> id via the documentcategories cache; numeric ids pass through.
    Unknown names are an error with the list of available categories (no
    silent fallback to 'Other')."""
    value = value.strip()
    if value.isdigit():
        return int(value)
    cats = model.doc_categories()
    for cat in cats:
        if (cat.get("name") or "").casefold() == value.casefold():
            return cat.get("id")
    raise UsageError(
        "unknown document category '%s'" % value,
        "available: %s" % ", ".join(c.get("name") or "" for c in cats),
    )


def _post_with_confirm(sess, path, file_path, fields, display_name):
    if sess.confirm is not None:
        try:
            size = os.path.getsize(file_path)
        except OSError:
            size = "?"
        extra = "  category=%s" % fields["category"] if fields else ""
        print("POST %s  file=%s (%s bytes)%s" % (path, display_name, size, extra))
        answer = input("Proceed? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise UsageError("aborted")
    try:
        return sess.model.client.post_multipart(path, file_path, fields)
    except ApiError as exc:
        raise_from_api(exc)


def cmd_doc_import(sess, args, flags):
    if not args:
        raise UsageError("usage: doc import <src>… [--category NAME|ID]")
    rev = _require_revision(sess)
    pal, model = sess.pal, sess.model
    category_id = None
    if flags.get("category"):
        category_id = _resolve_doc_category(model, str(flags["category"]))
    revision_id = rev.get("id")
    uploaded = []
    for src in args:
        tmp_path = None
        display_name = os.path.basename(src)
        try:
            if src.startswith(("http://", "https://")):
                try:
                    data, display_name = model.client.fetch_file(src)
                except urllib.error.URLError as exc:
                    # URLError covers connection refused/reset and HTTP
                    # error responses (HTTPError is a subclass)
                    reason = getattr(exc, "reason", None) or str(exc)
                    raise UsageError("cannot fetch %s: %s" % (src, reason))
                suffix = os.path.splitext(display_name)[1]
                tmp = tempfile.NamedTemporaryFile(
                    prefix="plmcli-", suffix=suffix, delete=False
                )
                try:
                    tmp.write(data)
                finally:
                    tmp.close()
                tmp_path = tmp.name
            else:
                if not os.path.isfile(src):
                    raise UsageError("file not found: %s" % src)
                tmp_path = src
            fields = (
                {"category": str(category_id)} if category_id is not None else None
            )
            uploaded.append(
                _post_with_confirm(
                    sess, "documents/%s" % revision_id, tmp_path, fields, display_name
                )
            )
        finally:
            if tmp_path is not None and tmp_path != src and os.path.exists(tmp_path):
                os.unlink(tmp_path)
    text = pal.green("imported %d document(s) to " % len(uploaded)) + pal.blue(
        "%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag"))
    )
    for doc in uploaded:
        text += (
            "\n  "
            + pal.blue(doc.get("fileName") or "?")
            + "  "
            + pal.dim(
                "%s, %s, category: %s"
                % (
                    doc.get("mimeType") or "?",
                    _size(doc.get("size")),
                    doc.get("categoryName") or "(server default)",
                )
            )
        )
    emit(sess, text, json_data=uploaded)


# -- refresh / config ---------------------------------------------------------


def cmd_refresh(sess, args, flags):
    if args:
        raise UsageError("refresh takes no arguments")
    sess.model.client.clear_caches()
    emit(sess, "caches cleared", json_data={"cleared": True})


def cmd_config(sess, args, flags):
    if args:
        raise UsageError("config takes no arguments")
    pal, cfg = sess.pal, sess.config
    text = kv_table(
        pal,
        [
            ("url", cfg.url or "(not set)"),
            ("user", cfg.user or "(not set)"),
            ("password", cfg.password_masked if cfg.password else "(not set)"),
            ("config file", cfg.config_file or "(none)"),
            ("insecure", "yes" if cfg.insecure else "no"),
            ("json", "yes" if cfg.json_output else "no"),
        ],
    )
    emit(
        sess,
        text,
        json_data={
            "url": cfg.url,
            "user": cfg.user,
            "password": cfg.password_masked if cfg.password else None,
            "config_file": cfg.config_file,
            "insecure": cfg.insecure,
            "json": cfg.json_output,
        },
    )


# -- install / remove (local, no auth) ----------------------------------------


def cmd_install(sess, args, flags):
    try:
        result = install_tool(target=flags.get("target") or None)
    except InstallError as exc:
        raise UsageError(exc.message, exc.hint)
    pal = sess.pal
    text = pal.green("installed ") + pal.blue(result.get("installed"))
    if result.get("pathWarning"):
        text += "\n" + pal.orange(result["pathWarning"])
    emit(sess, text, json_data=result)


def cmd_remove(sess, args, flags):
    try:
        result = remove_tool(target=flags.get("target") or None)
    except InstallError as exc:
        raise UsageError(exc.message, exc.hint)
    pal = sess.pal
    emit(sess, pal.green("removed ") + pal.blue(result.get("removed")), json_data=result)


# -- help / exit ----------------------------------------------------------------


def cmd_help(sess, args, flags):
    if args:
        # match_command first: longest name wins, so 'help compliance set'
        # finds 'compliance set', not 'compliance'
        cmd, _rest = match_command(args)
        if cmd is None:
            cmd = find_command(args[0])
        if cmd is None:
            raise UsageError("unknown command '%s'" % " ".join(args), "try 'help' for the list")
        pal = sess.pal
        lines = [pal.bold(cmd.name) + pal.dim("  (aliases: %s)" % ", ".join(cmd.aliases) if cmd.aliases else "")]
        if cmd.usage:
            lines.append("  " + pal.blue(cmd.usage))
        if cmd.detail:
            lines.append("")
            lines.append(cmd.detail)
        if cmd.flags:
            lines.append("")
            lines.append(pal.bold("  flags:"))
            for long_name, has_value, default in cmd.flags:
                shown = "--%s %s" % (long_name, "<value>" if has_value else "")
                if default not in (None, False):
                    shown += pal.dim("  (default: %s)" % default)
                lines.append("    " + shown)
        if cmd.example:
            lines.append("")
            lines.append(pal.bold("  example:") + "\n" + pal.dim("    " + cmd.example))
        lines.append("")
        lines.append(
            pal.dim(
                "context: %s   write: %s"
                % (cmd.context, "yes" if cmd.write else "no")
            )
        )
        emit(sess, "\n".join(lines), json_data=_command_json(cmd))
        return
    pal = sess.pal
    rows = []
    for cmd in REGISTRY:
        row = [pal.blue(cmd.name)]
        if cmd.aliases:
            row.append(", ".join(cmd.aliases))
        else:
            row.append("")
        row.append(cmd.context)
        row.append(cmd.description)
        rows.append(row)
    emit(
        sess,
        render_table(pal, ["COMMAND", "ALIASES", "CONTEXT", "DESCRIPTION"], rows)
        + "\n"
        + pal.dim("'help <command>' for details"),
        json_data=[_command_json(c) for c in REGISTRY],
    )


def cmd_exit(sess, args, flags):
    raise ExitRequested()


# -- registry (single source of truth) ------------------------------------------


def _command_json(cmd):
    return {
        "name": cmd.name,
        "aliases": list(cmd.aliases),
        "description": cmd.description,
        "usage": cmd.usage,
        "context": cmd.context,
        "flags": [
            {"name": long, "value": has_value, "default": default}
            for long, has_value, default in cmd.flags
        ],
        "example": cmd.example,
        "write": cmd.write,
    }


REGISTRY = [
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
    Command(
        name="cd",
        handler=cmd_cd,
        description="change location (absolute or relative path)",
        usage="cd <path> | cd -",
        repl_only=True,
        example="cd /parts/IPN-A1  ...  cd -",
        detail=(
            "Absolute paths start with '/', relative paths resolve against the "
            "current location ('..' goes up). 'cd -' returns to the previous "
            "location (location stack, like bash). A dead path is an error - "
            "the location only changes when the target exists. '/products/"
            "<name>/bom' without a variant resolves directly when exactly one "
            "variant exists, otherwise the variant list is shown."
        ),
        context="any",
    ),
    Command(
        name="back",
        handler=cmd_cd,
        description="return to the previously visited location",
        usage="back",
        repl_only=True,
        example="back",
        detail="Alias for 'cd -' (location stack, like bash 'cd -').",
        context="any",
    ),
    Command(
        name="pwd",
        handler=cmd_pwd,
        description="print the full current path",
        path_first=True,
        example="pwd",
        detail=(
            "The prompt abbreviates long paths to the last 3 segments; pwd "
            "always shows the full path."
        ),
        context="any",
    ),
    Command(
        name="get",
        handler=cmd_get,
        description="show the full JSON (or selected fields) of the current location",
        usage="get [field ...]",
        path_first=True,
        example="get  ...  get part_ipn description",
        detail=(
            "Without arguments: the complete JSON object of the current "
            "location (pretty printed). With field names: only those fields "
            "(single-object contexts only: part, revision, product, variant, "
            "BOM node)."
        ),
        context="any",
    ),
    Command(
        name="tree",
        handler=cmd_tree,
        description="recursive BOM tree",
        usage="tree [--depth N]",
        path_first=True,
        example="tree --depth 5",
        detail=(
            "Walks the BOM below the current node, one level per indentation. "
            "Needs a BOM context (a .../bom path or a variant). The footer "
            "shows the server-side part count (variant BOMs)."
        ),
        flags=(("depth", True, "3"),),
        context="bom",
    ),
    Command(
        name="search",
        handler=cmd_search,
        description="search parts and products by IPN/name/description",
        usage="search <text>",
        example="search capacitor",
        detail=(
            "Client-side substring search over all part IPNs/descriptions "
            "and product names. Results are cd-able paths."
        ),
        context="any",
    ),
    Command(
        name="compliance",
        handler=cmd_compliance,
        description="show RoHS/REACH status and comments",
        path_first=True,
        example="compliance",
        detail=(
            "Status and comment per regulation for the current revision, "
            "plus the category requirement flags. In a BOM context the "
            "calculated aggregate over the node's children is shown as well."
        ),
        context="revision",
    ),
    Command(
        name="compliance set",
        handler=cmd_compliance_set,
        description="change RoHS/REACH status and/or comment",
        usage="compliance set <rohs|reach> [<status>] [--comment TEXT]",
        path_first=True,
        write=True,
        example="compliance set rohs auto_conform --comment 'Mouser ROHS=Yes'",
        detail=(
            "Partial PUT to the revision. Status is one of: unknown, "
            "auto_conform, reviewed_conform, non_conform (client-side check "
            "with a clear error). reviewed_conform and non_conform require a "
            "comment (kept from the existing one when not given). Confirmed "
            "before the PUT in the interactive shell."
        ),
        flags=(("comment", True, None),),
        context="revision",
    ),
    Command(
        name="doc import",
        handler=cmd_doc_import,
        description="import a document (local file or http(s) URL) into the current revision",
        usage="doc import <src>... [--category NAME|ID]",
        path_first=True,
        write=True,
        example="doc import datasheet.pdf --category 'Datasheet'",
        detail=(
            "Uploads the given local files / URLs as documents of the current "
            "revision (multipart POST). --category takes a category name "
            "(resolved client-side; unknown names are an error with the list "
            "of available categories) or a numeric id; without the flag the "
            "server default applies. Confirmed before the POST in the "
            "interactive shell."
        ),
        flags=(("category", True, None),),
        context="revision",
    ),
    Command(
        name="refresh",
        handler=cmd_refresh,
        description="clear the session caches",
        repl_only=True,
        example="refresh",
        detail=(
            "Drops all cached list fetches (parts, revisions, products, ...) "
            "so the next command reads fresh data from the server."
        ),
        context="any",
    ),
    Command(
        name="config",
        handler=cmd_config,
        description="show the effective configuration (password masked)",
        path_first=True,
        example="config",
        detail=(
            "The merged result of CLI arguments, PLM_CLI_* environment "
            "variables and the config file (precedence: CLI > env > file). "
            "The password is never shown in plain text."
        ),
        context="any",
    ),
    Command(
        name="install",
        handler=cmd_install,
        description="install the 'plm' entry script (local only, no auth)",
        usage="install [--target DIR]",
        example="install --target ~/.local/bin",
        detail=(
            "Writes a small executable shim into the target directory "
            "(default ~/.local/bin) that points at this source tree and is "
            "executable as 'plm'. Purely a file operation - no server access "
            "and no configuration needed."
        ),
        flags=(("target", True, None),),
        local=True,
        context="any",
    ),
    Command(
        name="remove",
        handler=cmd_remove,
        description="remove the installed 'plm' entry script",
        usage="remove [--target DIR]",
        example="remove",
        detail="Deletes the installed shim (default ~/.local/bin/plm).",
        flags=(("target", True, None),),
        local=True,
        context="any",
    ),
    Command(
        name="help",
        handler=cmd_help,
        description="show help: all commands, or details for one",
        aliases=("?",),
        usage="help [command]",
        example="help compliance set",
        detail=(
            "Without arguments: every command with its aliases, context and a "
            "short description. With a command name (or alias): usage, flags, "
            "description and example. Generated from the command registry, so "
            "it can never drift from the implementation."
        ),
        context="any",
    ),
    Command(
        name="exit",
        handler=cmd_exit,
        description="leave the interactive shell",
        aliases=("quit",),
        repl_only=True,
        example="exit",
        context="any",
    ),
]


# -- dispatch helpers (REPL + single-shot share these) --------------------------


def find_command(name):
    for cmd in REGISTRY:
        if name == cmd.name or name in cmd.aliases:
            return cmd
    return None


def match_command(tokens):
    """Match a token list against the registry (longest name wins, so
    'compliance set' beats 'compliance'). Returns (cmd, rest_tokens) or
    (None, None)."""
    best = None
    best_len = 0
    for cmd in REGISTRY:
        for name in (cmd.name,) + tuple(cmd.aliases):
            parts = name.split(" ")
            if len(parts) <= len(tokens) and tokens[: len(parts)] == parts:
                if len(parts) > best_len:
                    best, best_len = cmd, len(parts)
    if best is None:
        return None, None
    return best, tokens[best_len:]


def check_context(cmd, sess):
    """Validate the current location against the command's context."""
    if cmd.context == "revision" and not sess.location.in_revision:
        raise UsageError(
            "'%s' needs a revision context" % cmd.name,
            "cd into /parts/<ipn>/<revId> or a BOM node first",
        )
    if cmd.context == "bom" and sess.location.kind not in ("bom", "variant"):
        raise UsageError(
            "'%s' needs a BOM context" % cmd.name,
            "cd into a .../bom or .../variants/<v>/bom path first",
        )


def dispatch(sess, tokens):
    """Match + validate + run one command line. Shared by the REPL and the
    single-shot mode. `tokens` is the full typed command (name + rest).
    Raises a CommandError (or subclass) on failure; `ExitRequested` is a
    CommandError with code 0 (clean shell exit)."""
    if not tokens:
        return
    cmd, rest = match_command(tokens)
    if cmd is None:
        raise UsageError(
            "unknown command '%s'" % tokens[0],
            "commands: %s" % ", ".join(sorted(c.name for c in REGISTRY)),
        )
    if cmd.repl_only and not sess.repl:
        raise UsageError(
            "'%s' is only available in the interactive shell" % cmd.name,
            "run 'plm' without arguments for the REPL",
        )
    args, flags = parse_flags(cmd, rest)
    check_context(cmd, sess)
    try:
        cmd.handler(sess, args, flags)
    except ApiError as exc:
        raise_from_api(exc)
    except NotFound as exc:
        raise NotFoundError(str(exc))
    except ModelError as exc:
        raise UsageError(str(exc), "try 'ls' to see where you can go")
