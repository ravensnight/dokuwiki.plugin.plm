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
// NOTE: do NOT name any of these `Api` — the eval'd BomNode.js resolves
// bare identifiers through the module scope chain first, and a module-level
// `Api` would shadow global.Api for the whole file. The real app loads Api
// as a true global (separate script), so keep the harness names distinct.
class Api1 {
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
    // composites: 1, 2, 5 ; components: 3, 4, 6
    return { id, part_categoryId: id === 3 || id === 4 || id === 6 ? 2 : 1, part_description: 'P' + id, part_ipn: 'IPN' + id };
}
global.PageFragment = PageFragment;
global.Api = Api1;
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
    // (Round 9 removed countNodes — the part count is now server-side;
    // covered by the PHP harness, not here.)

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

    console.log('ALL PASS — expandAll: fetches unloaded composites, idempotent, leaves untouched, search-interplay safe');

    // --- Scenario 5: refreshLoaded (Round 8 §18.3 A1) ---
    // Setup state:
    //   root(1): open, loaded (children n2, n3)
    //   n2(2):   composite, CLOSED, loaded (children n4 leaf, n5 composite)
    //   n3(3):   leaf, closed, never loaded
    //   n4(4):   leaf, closed
    //   n5(5):   composite, closed, UNLOADED (subnodes == null)
    // Expected after refresh:
    //   - refetched exactly 1 and 2 (the loaded composites); 3/4/5 untouched
    //   - open flags preserved: root open, n2 closed, n4 closed, n5 closed
    //   - n2's children are the SAME objects (Round 10 §20.3 A1: in-place
    //     reuse, not re-creation)
    //   - n5 (composite, closed) still unloaded (refresh does not fetch it)
    let refreshFetches = [];
    class Api2 {
        constructor(route) { this.route = route; }
        async get(id, params) {
            refreshFetches.push(id);
            const children = { 1: [node(2), node(3)], 2: [node(4), node(5)] };
            return children[id] || null;
        }
    }
    global.Api = Api2;
    delete global.BomNode;
    global.BomNode = eval(src + '; BomNode');

    refreshFetches = [];
    const rootR = new BomNode(true, control);
    await rootR.assign(node(1));            // fetches 1 (open composite)
    const [n2r, n3r] = rootR.subnodes;
    await n2r.openClose();                  // fetches 2, n2 open
    const [n4r, n5r] = n2r.subnodes;
    n2r.open = false;                       // user collapsed n2 (caches children)
    assert(n2r.open === false && n2r.subnodes.length === 2, 'n2 closed, children cached');
    assert(n5r.open === false && n5r.subnodes == null, 'n5 closed + unloaded');

    refreshFetches = [];
    await rootR.refreshLoaded();
    assert(refreshFetches.join(',') === '1,2', 'refresh refetched exactly 1+2, got ' + refreshFetches);
    assert(rootR.open === true, 'root stays open');
    const [n2x] = rootR.subnodes;
    assert(n2x === n2r, 'Round 10 A1: child object REUSED in place (no fresh object)');
    assert(n2x.open === false, 'n2 stays closed (state lives on the reused object)');
    assert(n2x.subnodes.length === 2, 'n2 children kept');
    const [n4b, n5b] = n2x.subnodes;
    assert(n4b === n4r && n5b === n5r, 'Round 10 A1: reused grandchildren are the same objects');
    assert(n4b.open === false && n5b.open === false, 'closed children stay closed');
    assert(n5b.subnodes == null, 'unloaded composite n5 NOT fetched by refresh');

    // refresh again: still only 1+2, state unchanged
    refreshFetches = [];
    await rootR.refreshLoaded();
    assert(refreshFetches.join(',') === '1,2', 'second refresh refetches same set, got ' + refreshFetches);
    assert(rootR.open === true && rootR.subnodes[0].open === false, 'state stable across repeated refreshes');

    // A branch the user expanded AFTER a refresh must also survive the next
    // refresh (open flag on a node that was never part of a refetch carry)
    const n2c = rootR.subnodes[0];
    await n2c.openClose();                  // n2 was loaded → open just flips open
    assert(n2c.open === true, 'n2 re-opened');
    refreshFetches = [];
    await rootR.refreshLoaded();
    assert(refreshFetches.join(',') === '1,2', 'refresh still 1+2, got ' + refreshFetches);
    assert(rootR.subnodes[0].open === true, 're-opened n2 stays open across refresh');

    // --- Scenario 6: refresh must recurse through loaded grandchildren ---
    // 3-level tree: 1 -> [2, 3] ; 2 -> [4, 5] ; 5 (composite, OPEN, loaded)
    // -> [6, leaf]. A naive implementation re-fetches only the root's direct
    // children because acquireSubNodes() rebuilds the fresh child nodes with
    // subnodes == null, so the recursion stops at level 1. Expected: n5's
    // children (6) are re-fetched too.
    let deepFetches = [];
    class Api3 {
        constructor(route) { this.route = route; }
        async get(id, params) {
            deepFetches.push(id);
            const children = { 1: [node(2), node(3)], 2: [node(4), node(5)], 5: [node(6)] };
            return children[id] || null;
        }
    }
    global.Api = Api3;
    delete global.BomNode;
    global.BomNode = eval(src + '; BomNode');

    deepFetches = [];
    const rootD = new BomNode(true, control);
    await rootD.assign(node(1));          // fetch 1
    await rootD.subnodes[0].openClose();  // fetch 2
    const n5d = rootD.subnodes[0].subnodes[1];
    await n5d.openClose();                // fetch 5, n5 open
    assert(n5d.open === true && n5d.subnodes.length === 1, 'n5 open + loaded');

    deepFetches = [];
    await rootD.refreshLoaded();
    assert(deepFetches.join(',') === '1,2,5', 'deep refresh refetches 1+2+5 (loaded only), got ' + deepFetches.join(','));
    assert(rootD.open === true, 'root stays open');
    const n2d = rootD.subnodes[0];
    assert(n2d.open === true, 'n2 stays open');
    const n5b2 = n2d.subnodes[1];
    assert(n5b2.open === true, 'n5 stays open (flag carried 2 levels down)');
    assert(n5b2.subnodes.length === 1, 'n5 children rebuilt');
    assert(n5b2.subnodes[0].revision.id === 6, 'grandchild n6 present');

    // --- Scenario 7: the reported bug (Round 10, §20) — scope identity ---
    // After a refresh the controller-side graph must hold the SAME objects
    // the rows are bound to (in-place reuse), so toolbar actions that walk
    // the graph (Expand all / Collapse all / search) are visible in the DOM.
    // The old build-fresh implementation broke exactly this: rows kept the
    // pre-refresh objects, the controller the new ones → [+] / [-] dead.
    let scenario7Fetches = [];
    const payload7 = { 1: [node(2), node(3)], 2: [node(4), node(5)] };
    class Api4 {
        constructor(route) { this.route = route; }
        async get(id, params) {
            scenario7Fetches.push(id);
            return payload7[id] || null;
        }
    }
    global.Api = Api4;
    delete global.BomNode;
    global.BomNode = eval(src + '; BomNode');

    scenario7Fetches = [];
    const rootS7 = new BomNode(true, control);
    await rootS7.assign(node(1));          // fetch 1
    const [n2s7, n3s7] = rootS7.subnodes;
    await n2s7.openClose();                // fetch 2, n2 open
    const [n4s7, n5s7] = n2s7.subnodes;

    scenario7Fetches = [];
    await rootS7.refreshLoaded();          // controller refreshAll() minus the count
    assert(scenario7Fetches.join(',') === '1,2', 'S7 refresh fetches 1+2, got ' + scenario7Fetches);

    // Identity invariant — the whole point of the fix:
    assert(rootS7.subnodes[0] === n2s7 && rootS7.subnodes[1] === n3s7,
        'S7: root children are the pre-refresh objects (scope identity)');
    assert(n2s7.subnodes[0] === n4s7 && n2s7.subnodes[1] === n5s7,
        'S7: grandchildren are the pre-refresh objects (scope identity)');

    // Collapse all (controller code path, BomControl.collapseAll verbatim):
    rootS7.open = true;
    rootS7.subnodes.forEach(n => n.toggleAll(false));
    assert(rootS7.open === true, 'S7: root stays open after collapse-all');
    assert(n2s7.open === false && n3s7.open === false, 'S7: level 1 collapsed on the rendered objects');
    assert(n4s7.open === false && n5s7.open === false, 'S7: level 2 collapsed on the rendered objects');

    // A second refresh after collapsing: the collapsed branch keeps its
    // CACHED children (collapse never unloads), so its children are still
    // "loaded" and get refetched too — refresh semantics are loaded-state,
    // not open-state.
    scenario7Fetches = [];
    await rootS7.refreshLoaded();
    assert(scenario7Fetches.join(',') === '1,2', 'S7: refresh after collapse refetches loaded branch 1+2, got ' + scenario7Fetches);
    assert(rootS7.subnodes[0] === n2s7, 'S7: identity preserved across the post-collapse refresh');

    // Expand all (controller code path, BomControl.expandAll verbatim) must
    // also reach the rendered objects — this is the reported dead button.
    scenario7Fetches = [];
    await rootS7.expandAll();              // n5 is an unloaded composite → fetch 5
    assert(scenario7Fetches.join(',') === '5', 'S7: expandAll after refresh fetches the one unloaded composite, got ' + scenario7Fetches);
    assert(rootS7.open && n2s7.open && n3s7.open, 'S7: expandAll opened the rendered objects (level 1)');
    assert(n5s7.open === true && Array.isArray(n5s7.subnodes) && n5s7.subnodes.length === 0,
        'S7: n5 opened and fetched (its payload has no children → empty list, still the same object)');

    // Search after refresh (same divergence class): the hit must land on the
    // object the graph holds, which is the object the row renders.
    rootS7.saveSearchState();
    rootS7.applySearch('p4');
    assert(n4s7.searchHit === true, 'S7: search hit set on the graph/rendered object (n4)');
    assert(n4s7.searchVisible === true && n2s7.searchVisible === true && rootS7.searchVisible === true, 'S7: hit + ancestors visible');
    assert(n3s7.searchVisible === false, 'S7: non-matching sibling dimmed');
    rootS7.clearSearch();
    assert(n4s7.searchHit === false && n4s7.searchVisible === true, 'S7: clearSearch resets the marks');

    // BOM growth on a later refresh: a new child is created fresh, existing
    // slots keep their identity (index keying, §20.4).
    payload7[1] = [node(2), node(3), node(6)];
    scenario7Fetches = [];
    await rootS7.refreshLoaded();
    assert(rootS7.subnodes.length === 3, 'S7: tree grew to 3 children');
    assert(rootS7.subnodes[0] === n2s7 && rootS7.subnodes[1] === n3s7, 'S7: existing slots keep identity after growth');
    const n6s7 = rootS7.subnodes[2];
    assert(n6s7 !== n2s7 && n6s7 !== n3s7, 'S7: new slot is a fresh object');
    assert(n6s7.revision.id === 6 && n6s7.open === false && n6s7.depth === 1, 'S7: new slot assigned, closed, depth kept');
    payload7[1] = [node(2), node(3)];      // restore for teardown
    assert(rootS7.subnodes[0] === n2s7 && rootS7.subnodes[1] === n3s7, 'S7: identity preserved');

    console.log('ALL PASS — expandAll + refreshLoaded + scope identity (Round 10): fetch-then-open, idempotent, leaves untouched, search-interplay safe, refresh preserves open state AND object identity, expand/collapse/search after refresh operate on the rendered objects');
})().catch(e => { console.error(e.message); process.exit(1); });
