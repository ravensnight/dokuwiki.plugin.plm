"""The 'tree' command: recursive BOM tree below the current node."""

from ..commands import Command, UsageError, emit
from ..display import qty_text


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


COMMANDS = [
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
]
