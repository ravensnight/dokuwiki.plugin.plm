"""The 'create' command: new parts, revisions, products, variants,
companies, MPN/SPN links and master-data enums (round 5 rework, plan
2026-12-29 `plm-cli-create-shortform` R2 — strict mkdir semantics).

`create <target> [key=value …]` behaves like mkdir:

- the target path's LAST SEGMENT is the new object's name;
- the PARENT FOLDER is the context and decides the kind (it must exist —
  a missing parent exits 3 like every lookup);
- there is NO kind parameter of any form (no kind token, no `-o`, no
  `-k`) — the old forms fail naturally (K4: no migration help);
- relative targets resolve against the current location (REPL); a
  single-shot run starts at / (absolute targets work everywhere).

All creates go through `POST content/<view>` with a JSON body (ContentApi
strips any `id` key). Mandatory attributes the context cannot derive
(`category=` for a part outside /parts/<cat>, `company=` for an MPN,
`supplier=` for an SPN, `type=` for a company) are checked client-side
before any network round (exit 1 with the kind's exact syntax); names
are resolved against the loaded master data (`Model.find_*`, exit 3
with candidates on a miss); omitted optional attributes fall back to
the documented defaults — notably `active=1` for the enum kinds (the
server would default to inactive) and revision status id 1 (In
Progress, like the plugin's auto revision).

Keyword guards keep objects addressable: a revision tag `bom`/`docs`/
`used-in`/`assigned`/`candidates`/`part` and an MPN number `sparts`
would collide with sub-paths and are rejected (exit 1). The guards
compare the RAW name (casefolded).

Quoted names (R3 Change 4): a shell-quoted target segment carrying
whitespace is taken VERBATIM as the name (IPN, tag, product/variant/
company/enum/MPN/SPN name include the spaces) — `create /parts/MAN
"CLI Test Part"` and `create "/parts/MAN/CLI Test Part"` both work; the
leading positional tokens are joined into the target, the last one is
the name. A clean name keeps the sanitized-segment convention.

After a successful create: caches are cleared, the context is refreshed
and — where the new object has a path — the location is rewritten to it
('location now: …', no back-stack push; frozen §6 AGENTS.md). `create
part` additionally reports the server-side auto-created initial
revision 'Rev. A' (the location stays on the part, not on the auto
revision).

This module keeps the argument parsing, the derivation table, the
mandatory checks and the keyword guards; the per-kind POST handlers
live in the context modules (`contexts/<module>.py::do_create`,
dispatched via `_CREATE_MODULE` — plan 2026-12-30 create move, the
same contract as list/get/set/delete).
"""

from dataclasses import dataclass

from .. import contexts
from ..location import Location, ModelError, join_path
from ..session import emit
from .command import Command
from .errors import UsageError


# -- the kind table (single source of truth: handlers + help) ------------------


@dataclass(frozen=True)
class Kind:
    name: str
    syntax: str  # exact command syntax (help + bare-create overview)
    where: str  # parent folder (help)
    defaults: str  # omitted-attribute defaults (help)


KINDS = (
    Kind(
        name="part",
        syntax="create <ipn> [desc=…] [category=<name|id>]",
        where="/parts/<category> (category auto) — or /parts with "
        "category=<name|id>",
        defaults="description=''",
    ),
    Kind(
        name="revision",
        syntax="create <tag> [status=<name|id>]",
        where="inside a part's revs/ folder (/parts/<cat>/<ipn>/revs) — "
        "the tag is the target's last segment (a quoted tag keeps its "
        "spaces verbatim)",
        defaults="status=1 (In Progress)",
    ),
    Kind(
        name="product",
        syntax="create <name> [desc=…]",
        where="/products (the product's name is the target)",
        defaults="description=''",
    ),
    Kind(
        name="variant",
        syntax="create <name> [desc=…] [root=<segment|<ipn>/<tag>>]",
        where="inside a product (/products/<name>) — product auto",
        defaults="description=''; root=null (no root revision)",
    ),
    Kind(
        name="company",
        syntax="create <name> type=<name|id> [desc=…]",
        where="/masterdata/firms (the company's name is the target)",
        defaults="type required; description=''",
    ),
    Kind(
        name="mpn",
        syntax="create <mpn> company=<name|id> [desc=…] [url=…]",
        where="inside a part's mparts/ folder (/parts/<cat>/<ipn>/mparts)",
        defaults="company required; description=''; url=null",
    ),
    Kind(
        name="spn",
        syntax="create <spn> supplier=<name|id> [desc=…] [url=…]",
        where="inside an MPN's sparts/ folder (.../mparts/<mpn>/sparts)",
        defaults="supplier required; description=''; url=null",
    ),
    Kind(
        name="category",
        syntax="create <name> [desc=…] [active=0|1] [composite=0|1]",
        where="/masterdata/pcats (the entry's name is the target)",
        defaults="description=''; active=1; composite=0; sortorder=0",
    ),
    Kind(
        name="status",
        syntax="create <name> [desc=…] [active=0|1]",
        where="/masterdata/stats (the entry's name is the target)",
        defaults="description=''; active=1; sortorder=0",
    ),
    Kind(
        name="company-type",
        syntax="create <name> [desc=…] [active=0|1]",
        where="/masterdata/ctypes (the entry's name is the target)",
        defaults="description=''; active=1; sortorder=0",
    ),
    Kind(
        name="doc-category",
        syntax="create <name> [desc=…] [active=0|1]",
        where="/masterdata/dcats (the entry's name is the target)",
        defaults="description=''; active=1; sortorder=0",
    ),
)

# Allowed KEY=VALUE tokens per kind. The name comes from the target's last
# segment, so it is never a KV (C1: a revision takes no tag= — the tag IS
# the target; C2: mpn/spn take company=/supplier= as mandatory KVs).
_KV_KEYS = {
    "part": ("desc", "category"),
    "revision": ("status",),
    "product": ("desc",),
    "variant": ("desc", "root"),
    "company": ("type", "desc"),
    "mpn": ("company", "desc", "url"),
    "spn": ("supplier", "desc", "url"),
    "category": ("desc", "active", "composite"),
    "status": ("desc", "active"),
    "company-type": ("desc", "active"),
    "doc-category": ("desc", "active"),
}

# Help/rendering table: (parent folder, kind, last-segment meaning,
# mandatory KVs) — the derivation contract in one place (plan R2, K2).
_DERIVE_TABLE = (
    ("/parts, /parts/<cat>", "part", "IPN", "category= (outside /parts/<cat>)"),
    (".../<ipn>/revs", "revision", "tag", "- (part auto)"),
    (".../<ipn>/mparts", "mpn", "MPN number", "company="),
    (".../mparts/<mpn>/sparts", "spn", "SPN number", "supplier="),
    ("/products", "product", "name", "-"),
    ("/products/<name>", "variant", "name", "- (product auto)"),
    ("/masterdata/pcats", "category", "name", "-"),
    ("/masterdata/firms", "company", "name", "type="),
    ("/masterdata/ctypes", "company-type", "name", "-"),
    ("/masterdata/dcats", "doc-category", "name", "-"),
    ("/masterdata/stats", "status", "name", "-"),
)


# -- parsing helpers -----------------------------------------------------------


def _parse_kv(tokens, allowed, kind):
    """Parse KEY=VALUE tokens; unknown/duplicate keys and bare tokens are
    usage errors (exit 1)."""
    out = {}
    for tok in tokens:
        if "=" not in tok:
            raise UsageError(
                "expected KEY=VALUE, got '%s'" % tok,
                "create %s takes: %s"
                % (kind, ", ".join("%s=…" % k for k in allowed)),
            )
        key, value = tok.split("=", 1)
        if key not in allowed:
            raise UsageError(
                "unknown key '%s' for 'create %s'" % (key, kind),
                "valid keys: %s" % ", ".join(allowed),
            )
        if key in out:
            raise UsageError("duplicate key '%s'" % key)
        out[key] = value
    return out


def _check_mandatory(kind, kind_name, parent, kv):
    """The mandatory attributes the context cannot derive, checked BEFORE
    any network round (plan R2); the error carries the kind's exact
    syntax. Revision/variant need no check — the derivation guarantees
    the part/product context."""
    if kind_name == "part":
        if parent.kind != "category" and not (kv.get("category") or "").strip():
            raise UsageError(
                "create part needs a category",
                "syntax: %s — create inside /parts/<category> or pass "
                "category=<name|id> (parts are never created without a "
                "category)" % kind.syntax,
            )
    elif kind_name == "mpn" and not (kv.get("company") or "").strip():
        raise UsageError(
            "create mpn needs company=<name|id>",
            "syntax: %s" % kind.syntax,
        )
    elif kind_name == "spn" and not (kv.get("supplier") or "").strip():
        raise UsageError(
            "create spn needs supplier=<name|id>",
            "syntax: %s" % kind.syntax,
        )
    elif kind_name == "company" and not (kv.get("type") or "").strip():
        raise UsageError(
            "create company needs type=<name|id>",
            "syntax: %s — the known types are listed under "
            "/masterdata/ctypes (e.g. type=MAN)" % kind.syntax,
        )


# -- dispatch ------------------------------------------------------------------


# create kind -> the context module owning its `do_create` hook (the kind
# logic lives in the contexts; this module keeps the parsing, the
# derivation and the guards — plan 2026-12-30, create move).
_CREATE_MODULE = {
    "part": "part",
    "revision": "revision",
    "product": "product",
    "variant": "product",
    "company": "masterdata",
    "mpn": "part",
    "spn": "supplier",
    "category": "masterdata",
    "status": "masterdata",
    "company-type": "masterdata",
    "doc-category": "masterdata",
}


_KIND_BY_NAME = {k.name: k for k in KINDS}

# parent folder kind -> derived create kind (the parent decides the kind —
# strict mkdir semantics; the /masterdata/* folders are keyed by their
# masterdata_sub below)
_DERIVE_BY_KIND = {
    "parts": "part",
    "category": "part",
    "revs": "revision",
    "mparts": "mpn",
    "sparts": "spn",
    "products": "product",
    "product": "variant",
}

_DERIVE_BY_MD_SUB = {
    "pcats": "category",
    "firms": "company",
    "ctypes": "company-type",
    "dcats": "doc-category",
    "stats": "status",
}


def _derive_kind(parent):
    """The create kind a parent folder implies, or None when it implies
    none (hard cut — never guess; the error message points at
    'create --help')."""
    if parent.kind == "masterdata-sub":
        return _DERIVE_BY_MD_SUB.get(parent.masterdata_sub)
    return _DERIVE_BY_KIND.get(parent.kind)


def _context_note(sess, kind_name):
    """What the current location derives automatically for the kind (the
    bare-create overview's note); None when there is nothing to mark."""
    ctx = sess.resolved or {}
    if kind_name == "part":
        cat = ctx.get("category")
        return (
            "category auto: %s" % cat.get("name")
            if cat
            else "category= required at /parts"
        )
    if kind_name in ("revision", "mpn"):
        part = ctx.get("part")
        return "part auto: %s" % part.get("ipn") if part else None
    if kind_name == "variant":
        product = ctx.get("product")
        return "product auto: %s" % product.get("name") if product else None
    if kind_name == "spn":
        mpn = ctx.get("mpn")
        return "mpn auto: %s" % mpn.get("mpn") if mpn else None
    return None


def _show_context_overview(sess):
    """Bare `create` (K2): the syntax for the CURRENT location only —
    the kind derived from the location with its auto-context note.
    Locations without an implied kind point at 'create --help'."""
    pal = sess.pal
    kind_name = _derive_kind(sess.location)
    if kind_name is None:
        emit(
            sess,
            "nothing to create at %s — run 'create --help' for the "
            "derivation table (the parent folder decides the kind)"
            % sess.location.path,
            json_data={"location": sess.location.path, "derivable": False},
        )
        return
    kind = _KIND_BY_NAME[kind_name]
    note = _context_note(sess, kind_name)
    lines = [
        pal.bold("create at %s:" % sess.location.path),
        "  " + pal.blue(kind.syntax),
    ]
    if note:
        lines.append("      " + pal.dim("(%s)" % note))
    lines.append("")
    lines.append(
        pal.dim("'help create' for every context and the derivation table")
    )
    emit(
        sess,
        "\n".join(lines),
        json_data={
            "location": sess.location.path,
            "kind": kind_name,
            "syntax": kind.syntax,
            "note": note,
        },
    )


def _help_detail():
    """Static `help create` detail: the mkdir contract, the derivation
    table, per-context examples and the post-create behaviour (plan R2,
    K2). Generated from _DERIVE_TABLE + KINDS so it cannot drift."""
    lines = [
        "Creates a new object — mkdir-style: the target path's LAST SEGMENT",
        "is the new object's name and its PARENT FOLDER decides the kind.",
        "",
        "  create <target> [key=value ...]",
        "",
        "Target rules:",
        "  - the last segment is the name, the parent folder is the context",
        "    (it must exist - a missing parent exits 3 like every lookup)",
        "  - relative targets resolve against the current location (REPL);",
        "    a single-shot run starts at / (use absolute targets there)",
        "  - the target must end with a name segment: '.', '..' and a bare",
        "    'create' are rejected (exit 1)",
        "  - a name is one path segment: 'Rev.-B' (sanitized form) - or",
        "    shell-quoted with spaces, which is then taken VERBATIM:",
        '    create /parts/MAN "CLI Test Part" stores the IPN exactly as',
        "    typed (spaces included); the leading tokens are joined into",
        "    the target, the last one is the name",
        "  - KEY=VALUE tokens follow the target; unknown keys are rejected",
        "",
        "Derivation table (parent folder -> kind, last segment, required):",
    ]
    for parent, kind_name, seg, mandatory in _DERIVE_TABLE:
        lines.append(
            "  %-26s -> %-13s %-11s %s" % (parent, kind_name, seg, mandatory)
        )
    lines.append("")
    lines.append("Examples:")
    lines.append('  in /parts/MAN:        create "CLI Test Part" desc=\'10k 1%\'')
    lines.append("  in /parts/MAN:        create CLI-PART desc='10k 1%'")
    lines.append("  in .../revs:          create Rev.-B status=In Progress")
    lines.append("  in .../mparts:        create ABC-123 company=Acme")
    lines.append("  in .../mparts/<mpn>:  create SPN-99 supplier=Digi-Key")
    lines.append("  in /products:         create MC1210F-V2")
    lines.append("  in /products/<prod>:  create variant-a root=<ipn>/<tag>")
    lines.append("  in /masterdata/firms: create Acme type=MAN")
    lines.append(
        "  absolute anywhere:    create /parts/ELP/ELP-R10k-0805 desc='...'"
    )
    lines.append("")
    lines.append(
        "After a successful create the caches are cleared and, where the new "
        "object has a path (part, revision, product, variant, MPN), the "
        "location is rewritten to it ('location now: …'). 'create part' "
        "reports the server-created initial revision 'Rev. A' (the location "
        "stays on the part). Bare 'create' shows the syntax for the current "
        "location."
    )
    lines.append("")
    lines.append(
        "Changed 2026-12-29: the kind forms are gone - 'create part X', "
        "'create -o part X' and 'create revision tag=X' no longer work; the "
        "target path now carries the kind context. Reserved names: a "
        "revision tag 'bom'/'docs'/'used-in'/'assigned'/'candidates'/'part' "
        "and an MPN number 'sparts' are rejected (they would collide with "
        "sub-paths). "
        "Creating a revision below an 'assigned' folder (create + assign in "
        "one step) is not supported - create under .../revs, then 'assign'."
    )
    return "\n".join(lines)


def cmd_create(sess, args, flags):
    # 1. bare create -> context-dependent overview (K2)
    if not args:
        _show_context_overview(sess)
        return

    # 2. the leading positional tokens form the target path; the first
    #    KEY=VALUE token starts the attribute section. A shell-quoted name
    #    with spaces is its own token (R3 Change 4): `create /parts/MAN
    #    "CLI Test Part"` joins to the target /parts/MAN/CLI Test Part and
    #    the name segment is taken verbatim (spaces included).
    tparts = []
    i = 0
    while i < len(args) and "=" not in args[i]:
        tparts.append(args[i])
        i += 1
    rest = args[i:]
    if not tparts:
        raise UsageError(
            "the first argument is the target path",
            "KEY=VALUE tokens come after the target, e.g. "
            "'create <path> desc=…'",
        )
    target = tparts[0] if len(tparts) == 1 else "/".join(tparts)

    # 3. the target must end with a name segment: '.', '..' and bare
    #    targets add no name (mkdir has nothing to create)
    tsegs = [s for s in target.split("/") if s]
    if not tsegs or tsegs[-1] in (".", ".."):
        raise UsageError(
            "the create target must end with a name segment",
            "e.g. 'create /parts/MAN/CLI-PART' or, inside /parts/MAN, "
            "'create CLI-PART'",
        )

    # 4. join onto the current location; the result is the new object's
    #    path and the parent folder decides the kind
    joined = join_path(sess.location.path, target)
    jsegs = [s for s in joined.split("/") if s]
    if not jsegs or joined == sess.location.path:
        raise UsageError(
            "the create target must name a new object",
            "'%s' resolves to the current location (%s)"
            % (target, sess.location.path),
        )
    name = jsegs[-1]
    try:
        parent = Location.parse("/" + "/".join(jsegs[:-1]))
    except ModelError as exc:
        raise UsageError(str(exc))

    kind_name = _derive_kind(parent)
    kind = _KIND_BY_NAME.get(kind_name) if kind_name else None
    if kind is None:
        if parent.kind in ("assigned", "candidates", "used-in", "rev-part"):
            # creating a revision AND assigning it in one step is explicitly
            # out of scope (plan 2026-12-30 §5) - point at the two steps
            raise UsageError(
                "no create kind derivable at %s" % parent.path,
                "creating and assigning a revision in one step is not "
                "supported - create it under .../revs first, then 'assign "
                "<node>' from the parent revision",
            )
        raise UsageError(
            "no create kind derivable at %s" % parent.path,
            "the parent folder decides the kind - see 'create --help' "
            "for the derivation table",
        )

    # 5. keyword guards: a name that collides with a sub-path would make
    #    the object unaddressable (client-side only). 'bom' stays guarded
    #    as a historical name (the link is gone, the tag would still be
    #    confusing); 'assigned'/'part' guard the sub-path vocabulary.
    #    'assignable' stays guarded as a historical name too (the folder
    #    was renamed to 'candidates' on 2026-12-30).
    if kind_name == "revision" and name.casefold() in (
        "bom",
        "docs",
        "used-in",
        "assigned",
        "candidates",
        "assignable",
        "part",
    ):
        raise UsageError(
            "the revision tag '%s' is reserved" % name,
            "it would collide with the <rev>/assigned|candidates|used-in|"
            "docs|part sub-paths - the new revision would not be "
            "addressable",
        )
    if kind_name == "mpn" and name.casefold() == "sparts":
        raise UsageError(
            "the MPN number '%s' is reserved" % name,
            "it would collide with the .../mparts/<mpn>/sparts sub-path",
        )

    # 6. KEY=VALUE tokens (allowed keys per kind) + the mandatory
    #    attributes the context cannot derive (before any network round)
    kv = _parse_kv(rest, _KV_KEYS[kind_name], kind_name)
    _check_mandatory(kind, kind_name, parent, kv)

    # 7. the parent must exist (NotFound -> exit 3); the context module's
    #    do_create hook receives (name, resolved parent context, parsed kv)
    ctx = sess.model.resolve(parent)
    contexts.module(_CREATE_MODULE[kind_name]).do_create(
        sess, kind, name, ctx, kv
    )


COMMANDS = [
    Command(
        name="create",
        handler=cmd_create,
        description="create a new object - mkdir-style: the target path's "
        "last segment is the name, the parent folder decides the kind",
        usage="create <target> [key=value …]",
        write=True,
        context="any",
        example=(
            "in /parts/MAN: create CLI-PART desc='10k 1%'  ·  "
            "in .../revs: create Rev.-B status=In Progress  ·  "
            "in .../mparts: create ABC-123 company=Acme  ·  "
            "absolute: create /masterdata/pcats/RES desc='resistors'"
        ),
        detail=_help_detail(),
    ),
]