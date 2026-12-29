"""The 'cd' command (absolute or relative paths, 'cd -' back-stack,
'cd bom' / 'cd part' workspace shortcuts)."""

from .command import Command
from .errors import UsageError
from ..location import (
    Location,
    ModelError,
    UNCAT,
    composite_segment,
    join_path,
    sanitize_segment,
)


def _go(sess, target):
    """Parse + validate the target path and move to it. A dead path is an
    error, not a new location; the back-stack entry is pushed only for a
    successful move. A '<tag>/bom' hard link is normalized to the canonical
    /bom/<seg> path before the move is made."""
    try:
        loc = Location.parse(target)
    except ModelError as exc:
        raise UsageError(str(exc), "try 'list' to see where you can cd to")
    ctx = sess.model.resolve(loc)
    if loc.kind == "rev-bom":
        rev = ctx["revision"]
        seg = composite_segment(
            str(rev.get("part_ipn") or ""), str(rev.get("revisionTag") or "")
        )
        loc = Location.parse("/bom/" + seg)
        ctx = sess.model.resolve(loc)
    sess.back_stack.append((sess.location, sess.resolved))
    sess.location = loc
    sess.resolved = ctx


def _cd_bom(sess):
    """'cd bom' (from a variant): the variant's BOM tree, addressed at
    '/products/<name>/<variant>/<seg>' (no separate 'bom' segment under
    products). From a revision the relative join already yields the '<tag>/bom'
    hard link, which _go normalizes."""
    ctx = sess.resolved
    model = sess.model
    root = model.revision_by_id(ctx["root_revision_id"])
    seg = composite_segment(
        str(root.get("part_ipn") or ""), str(root.get("revisionTag") or "")
    )
    _go(
        sess,
        "/products/%s/%s/%s"
        % (
            sanitize_segment(str(ctx["product"].get("name") or "")),
            sanitize_segment(str(ctx["variant"].get("name") or "")),
            seg,
        ),
    )


def _cd_part(sess):
    """'cd part' (from a BOM node, standalone or in a product tree): the
    parts-workspace path of the current node,
    '/parts/<cat>/<ipn>/revs/<tag>' (numeric ID when the tag is
    unaddressable)."""
    ctx = sess.resolved
    model = sess.model
    node = ctx["bom_node"] if ctx["bom_node"] is not None else ctx["bom_root_node"]
    if node is None:
        raise UsageError("no BOM node at the current location")
    cat = model.category_by_id(node.get("part_categoryId"))
    cat_name = (cat or {}).get("name") or UNCAT
    try:
        tag_seg = sanitize_segment(str(node.get("revisionTag") or ""))
    except ModelError:
        tag_seg = str(node.get("id"))
    _go(
        sess,
        "/parts/%s/%s/revs/%s"
        % (sanitize_segment(str(cat_name)), node.get("part_ipn"), tag_seg),
    )


def cmd_cd(sess, args, flags):
    if sess.back_stack is None:
        raise UsageError(
            "cd only works in the interactive shell",
            "in single-shot mode pass the path directly, e.g. 'plm list /parts/<category>'",
        )
    target = " ".join(args).strip()
    if target in ("-", "back"):
        if not sess.back_stack:
            raise UsageError("no previous location to go back to")
        sess.location, sess.resolved = sess.back_stack.pop()
        return
    if not target:
        target = "/"
    if target == "bom" and sess.location.kind == "variant":
        _cd_bom(sess)
        return
    if target == "part" and sess.location.in_bom:
        _cd_part(sess)
        return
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
    _go(sess, target)


COMMANDS = [
    Command(
        name="cd",
        handler=cmd_cd,
        description="change location (absolute or relative path)",
        usage="cd <path> | cd - | cd bom | cd part",
        repl_only=True,
        example="cd /parts/ELP/IPN-A1/revs/Rev.-A  ...  cd -",
        detail=(
            "Absolute paths start with '/', relative paths resolve against the "
            "current location ('..' goes up). 'cd -' returns to the previous "
            "location (location stack, like bash). A dead path is an error - "
            "the location only changes when the target exists. '<tag>/bom' "
            "under a revision is a hard link to the canonical '/bom/<seg>' "
            "path (cd normalizes it). 'cd bom' from a variant jumps to its "
            "BOM tree; 'cd part' from any BOM node jumps to the node's "
            "parts-workspace path."
        ),
        context="any",
    ),
]
