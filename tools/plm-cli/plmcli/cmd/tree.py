"""The 'tree' command: recursive BOM tree below the current revision."""

from ..session import emit
from .command import Command
from .errors import UsageError
from ..display import qty_text
from ..location import composite_segment


def cmd_tree(sess, args, flags):
    loc, resolved = sess.location, sess.resolved
    if loc.kind not in ("revision", "assigned", "candidates", "used-in"):
        raise UsageError(
            "tree needs a revision context",
            "cd into a revision first (/parts/<cat>/<ipn>/revs/<tag>, "
            "/bom/<seg>, a product tree root, <rev>/assigned or "
            "<rev>/used-in)",
        )
    pal, model = sess.pal, sess.model
    max_depth = int(flags.get("depth") or 3)
    variant_id = resolved["variant_id"]
    root_id = resolved["revision"].get("id")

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

    node = resolved["revision"]
    root_label = "BOM of '%s'" % composite_segment(
        str(node.get("part_ipn") or ""), str(node.get("revisionTag") or "")
    )
    if resolved["variant"] is not None:
        root_label += " (variant '%s')" % resolved["variant"].get("name")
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
            "Walks the BOM below the current revision, one level per "
            "indentation. Needs a revision context (a revision in any tree "
            "— /parts/<cat>/<ipn>/revs/<tag>, /bom/<seg>, a product tree "
            "root — or its assigned//used-in folder; /bom trees are "
            "unfiltered, product trees carry the variant filter). The "
            "footer shows the server-side part count for variant BOMs."
        ),
        flags=(("depth", True, "3"),),
        context="revision",
    ),
]
