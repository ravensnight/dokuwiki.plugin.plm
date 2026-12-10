// Behavioral test for BomNode.expandAll() (Round 8, §18.3 B1)
// Loads the REAL BomNode.js source with stubbed PageFragment/Api globals.
const fs = require('fs');
const path = require('path');

const src = fs.readFileSync(path.join(__dirname, '../../../res/js/plm/BomNode.js'), 'utf8');

// --- stubs ---
let fetchCount = 0;
class PageFragment {
    constructor(name) { this._name = name; }
}
class Api {
    constructor(route) { this.route = route; }
    // Tree: 1(root, composite) -> 2(composite) -> 4(leaf) ; 3(leaf)
    async get(id, params) {
        fetchCount++;
        if (this.route !== 'content/bom') throw new Error('unexpected route ' + this.route);
        if (params.variantId !== 7) throw new Error('variantId not forwarded');
        const children = {
            1: [node(2), node(3)],
            2: [node(4)],
        };
        return children[id] || null; // 3 and 4: leaves; null = empty
    }
}
function node(id) {
    return { id, part_categoryId: id === 3 || id === 4 ? 2 : 1, part_description: 'P' + id, part_ipn: 'IPN' + id };
}
global.PageFragment = PageFragment;
global.Api = Api;
global.BomNode = eval(src + '; BomNode');

const control = {
    getVariantId: () => 7,
    isComposite: (catId) => catId === 1, // categories 1 = composite, 2 = component
    selectedNodeId: null,
    searching: false,
};

(async () => {
    const assert = (cond, msg) => { if (!cond) throw new Error('FAIL: ' + msg); };

    // --- Scenario 1: the real app state ---
    // Root is built open (new BomNode(true, control)) and assign() auto-fetches
    // an open composite's children — so the root's direct children are loaded
    // by construction. A composite deeper in the tree is closed, hence
    // UNLOADED (subnodes === null). The old expandAll (toggleAll) would open
    // that unloaded composite as an empty slot; the new expandAll must fetch
    // it.
    fetchCount = 0;
    const root = new BomNode(true, control);
    root.isRoot = true;
    root.depth = 0;
    await root.assign(node(1)); // load() = fetch + assign; assign covers the unit under test
    assert(fetchCount === 1, 'root auto-fetch on assign (open composite), got ' + fetchCount);
    assert(root.subnodes && root.subnodes.length === 2, 'root has 2 children');
    const [n2, n3] = root.subnodes;
    assert(n2.isComposite && n2.open === false && n2.subnodes == null, 'n2 closed + unloaded (the buggy case)');
    assert(n3.subnodes == null && n3.open === false, 'n3 closed leaf');

    fetchCount = 0;
    await root.expandAll();

    assert(fetchCount === 1, 'expandAll fetched exactly the one unloaded composite (n2), got ' + fetchCount);
    assert(root.open === true, 'root open');
    assert(n2.open === true, 'n2 open after expandAll');
    assert(n2.subnodes && n2.subnodes.length === 1, 'n2 now populated');
    const n4 = n2.subnodes[0];
    assert(!n4.isComposite && n4.open === true && n4.subnodes == null, 'leaf n4: open flag set, never fetched');
    assert(n3.open === true && n3.subnodes == null, 'leaf n3: open flag set, never fetched');
    assert(root.countNodes() === 4, 'countNodes = 4, got ' + root.countNodes());

    // --- Scenario 2: idempotency — second click fetches nothing, stays open ---
    fetchCount = 0;
    await root.expandAll();
    assert(fetchCount === 0, 'second expandAll fetches nothing, got ' + fetchCount);
    assert(root.open && n2.open && n3.open, 'still fully open');

    // --- Scenario 3: the old behavior (toggleAll) would have left n2 EMPTY ---
    const root2 = new BomNode(true, control);
    await root2.assign(node(1));
    const n2b = root2.subnodes[0];
    n2b.open = true; // simulate old expandAll: only flips open, no fetch
    assert(n2b.open === true && n2b.subnodes == null, 'old toggleAll leaves unloaded composite open-but-empty (reproduces the bug)');

    // --- Scenario 4: expand while a search is active ---
    // Search is on (searching=true), user hits Expand all; the tree must end
    // up fully open. The snapshot for restore is then taken by the NEXT
    // setSearch() call (setSearch snapshots only when !searching), so the
    // snapshot must reflect the post-expand state.
    const root3 = new BomNode(true, control);
    await root3.assign(node(1));
    root3.searching = true; // search active
    await root3.expandAll();
    assert(root3.open && root3.subnodes[0].open && root3.subnodes[0].subnodes[0].open, 'fully open after expand during search');
    // user clears the search (clearSearch restores nothing — no snapshot was
    // taken by expandAll, so open flags stay as they are: fully open)
    root3.clearSearch();
    assert(root3.open && root3.subnodes[0].open, 'clearSearch after expand keeps tree open (no stale collapse restore)');
    // user collapses one node, starts a new search, clears it → restored to
    // the post-collapse state (new snapshot)
    root3.subnodes[0].open = false;
    root3.saveSearchState(); // what setSearch() does when starting a new search
    root3.subnodes[0].open = true; // search revealed it
    root3.clearSearch();
    assert(root3.subnodes[0].open === false, 'clearSearch restores the pre-search (collapsed) state');

    console.log('ALL PASS — expandAll fetches unloaded composites, idempotent, leaves untouched, search-interplay safe');
})().catch(e => { console.error(e.message); process.exit(1); });
