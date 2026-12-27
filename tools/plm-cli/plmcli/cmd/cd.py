"""The 'cd' command (absolute or relative paths, 'cd -' back-stack)."""

from ..commands import Command, UsageError
from ..location import Location, ModelError, join_path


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


COMMANDS = [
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
]
