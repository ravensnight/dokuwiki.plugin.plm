<?php

class PartItemRef extends DbObject {

    public int $parentVersionId;
    public int $childVersionId;
    public int $quantity;
    public ?string $designators = null;

    public function assign(array $fields) {
        $this->parentVersionId = $fields['parent_version_id'];
        $this->childVersionId = $fields['child_version_id'];
        $this->quantity = $fields['quantity'];
        $this->designators = $fields['designators'] ?? null;
    }

    public function createNew(int $parentVersionId, int $childVersionId, int $quantity = 1, ?string $designators = null) {
        return new self([
            'parent_version_id' => $parentVersionId,
            'child_version_id' => $childVersionId,
            'quantity' => $quantity,
            'designators' => $designators
        ]);
    }

    public static function byPK(PlmDB $db, int $pk) : ?static {
        /** @var string */
        $q = "SELECT * FROM plm_part_item WHERE id = :pk;";
        $result = $db->querySingle($q, [
            'pk' => $pk
        ]);

        if ($result) {
            return new self($result);
        }

        return null;
    }

    /**
     * @return PartItemRef[]
     */
    public static function byParentVersionId(PlmDB $db, int $parentVersionId): ?array
    {
        /** @var string */
        $q = "SELECT * FROM plm_part_item WHERE parent_version_id = :pk;";
        $result = $db->fetchAll($q, [
            'pk' => $parentVersionId
        ]);

        if ($result) {
            $res = [];
            foreach ($result as $row ) {
                $res[] = new self($row);
            }

            return $res;
        }

        return null;
    }

    /**
     * @return PartItemRef[]
     */
    public static function byChildVersionId(PlmDB $db, int $childVersionId): ?array
    {
        /** @var string */
        $q = "SELECT * FROM plm_part_item WHERE child_version_id = :pk;";
        $result = $db->fetchAll($q, [
            'pk' => $childVersionId
        ]);

        if ($result) {
            $res = [];
            foreach ($result as $row) {
                $res[] = new self($row);
            }

            return $res;
        }

        return null;
    }

    /**
     * @return PartItemRef[]
     */
    public static function entries(PlmDB $db): array {
        $rows = $db->fetchAll("SELECT * FROM plm_part_item ORDER BY id ASC;");
        $items = [];
        foreach ($rows as $row) {
            $items[] = new self($row);
        }
        return $items;
    }

    public static function addChild(PlmDB $db, int $parentId, int $childId, ?int $amount = null, ?string $designators = null) {
        // Check if the pair already exists
        if (static::hasChild($db, $parentId, $childId)) {
            // Insert a new child entry
            $q = "UPDATE plm_part_item SET quantity = :quantity, designators = :designators WHERE parent_version_id = :parent AND child_version_id = :child";
            $db->querySingle($q, [
                'parent' => $parentId,
                'child' => $childId,
                'quantity' => $amount === null ? 1 : $amount,
                'designators' => $designators
            ]);
        } else {
            // Insert a new child entry
            $q = "INSERT INTO plm_part_item (parent_version_id, child_version_id, quantity, designators) VALUES (:parent, :child, :amount, :designators)";
            $db->querySingle($q, [
                'parent' => $parentId,
                'child' => $childId,
                'amount' => $amount === null ? 1 : $amount,
                'designators' => $designators
            ]);
        }
    }

    public static function removeChild(PlmDB $db, int $parentId, int $childId) {
        // Delete the child entry if the pair exists
        $q = "DELETE FROM plm_part_item WHERE parent_version_id = :parent AND child_version_id = :child";
        $db->querySingle($q, [
            'parent' => $parentId,
            'child' => $childId
        ]);
    }

    /**
     * @var Variant[]
     */
    public function fetchVariants(PlmDB $db) : ?array {

        $q = 'SELECT pv.* FROM plm_product_variant pv JOIN plm_part_item_variant piv ON piv.variant_id = pv.id WHERE piv.part_item_id = :pk;';

        $result = $db->fetchAll($q, [
            'pk' => $this->pk
        ]);

        if ($result) {
            $res = [];
            foreach($result as $row) {
                $res[] = new Variant($row);
            }

            return $res;
        }

        return null;
    }

    /** Get the child item for this reference link */
    public function fetchChild(PlmDB $db) : Revision {
        return Revision::byPK($db, $this->childVersionId);
    }

    /**
     * Returns true, if this version shall be applied to given variant.
     */
    public function appliesToVariant(PlmDB $db, int $variantId) : bool {
        $q = 'SELECT count(*) as amount FROM plm_part_item_variant WHERE part_item_id = :pk AND variant_id = :variant_id;';

        $result = $db->querySingle($q, [
            'pk' => $this->pk,
            'variant_id' => $variantId
        ]);

        return $result["amount"] > 0;
    }

    /**
     * Update or create an object
     */
    public function save(PlmDB $db): void {
        if (empty($this->pk)) {
            $q = "INSERT INTO plm_part_item (parent_version_id, child_version_id, quantity, designators) VALUES (:parent_version_id, :child_version_id, :quantity, :designators)";
            $db->querySingle($q, [
                'parent_version_id' => $this->parentVersionId,
                'child_version_id' => $this->childVersionId,
                'quantity' => $this->quantity,
                'designators' => $this->designators
            ]);
            $this->pk = $db->lastInsertedId('plm_part_item');
        } else {
            $q = "UPDATE plm_part_item SET parent_version_id = :parent_version_id, child_version_id = :child_version_id, quantity = :quantity, designators = :designators WHERE id = :id";
            $db->querySingle($q, [
                'id' => $this->pk,
                'parent_version_id' => $this->parentVersionId,
                'child_version_id' => $this->childVersionId,
                'quantity' => $this->quantity,
                'designators' => $this->designators // Fixed typo: was $this->designators
            ]);
        }
    }

    /**
     * Delete the referenced object
     */
    public function delete(PlmDB $db, bool $approve): void {
        if (!$approve || empty($this->pk)) {
            return;
        }
        $q = "DELETE FROM plm_part_item WHERE id = :id";
        $db->querySingle($q, ['id' => $this->pk]);
    }

    /** 
     * Check, if there is a given child assigned to parent 
     */
    public static function hasChild(PlmDB $db, int $parent, int $child) : bool {
        $q = "SELECT count(*) as amount FROM plm_part_item WHERE parent_version_id = :parentId AND child_version_id = :childId";

        $result = $db->querySingle($q, [
            "parentId" => $parent,
            "childId" => $child
        ]);
        
        /** @var bool */
        $res = ($result["amount"] > 0);
        return $res;
    }

    /** 
     * Check, if there is a given child assigned to parent 
     */
    public static function entry(PlmDB $db, int $parent, int $child): ?PartItemRef
    {
        $q = "SELECT * FROM plm_part_item WHERE parent_version_id = :parentId AND child_version_id = :childId";

        $result = $db->querySingle($q, [
            "parentId" => $parent,
            "childId" => $child
        ]);

        if ($result) {
            return new self($result);
        }

        return null;
    }

    /**
     * Get all ancestors of a given child ID (recursive)
     * This finds all parents (direct and indirect) of a specific child version ID
     *
     * Cycle guard: the visited path is a comma-delimited id list (","-wrapped
     * ids) and the child id must match as a WHOLE element:
     * NOT LIKE '%,' || id || ',' || '%'. The trailing wildcard is mandatory —
     * without it the pattern '%,id,' is end-anchored and the guard almost
     * never fires, so the recursion never terminates on cyclic data (no
     * depth cap protects it; see countBOM below, which carried exactly that
     * broken pattern until 2026-12-16). Element-wise matching also fixes the
     * old plain-substring guard (NOT LIKE '%' || id || '%'), which wrongly
     * pruned a child whose id is a substring of an already visited id
     * (e.g. 3 vs. 30). The guard alone guarantees termination — each
     * revision id can appear in the path at most once — so no separate
     * depth cap is needed (the former r.depth < 10 was removed 2026-12-16,
     * plan §19.8: it silently truncated the ancestor list for BOMs deeper
     * than 10 levels).
     *
     * @param PlmDB $db
     * @param int $childId
     * @return PartItemRef[]
     */
    public static function getAncestors(PlmDB $db, int $childId): ?array
    {
        /** @var string */
        $q = "
            WITH RECURSIVE_PARENT AS (
                SELECT
                    parent_version_id,
                    child_version_id,
                    0 as depth,
                    ',' || child_version_id || ',' as path
                FROM plm_part_item
                WHERE child_version_id = :child_id

                UNION ALL

                SELECT
                    p.parent_version_id,
                    p.child_version_id,
                    r.depth + 1,
                    r.path || p.child_version_id || ','
                FROM plm_part_item p
                JOIN RECURSIVE_PARENT r ON p.child_version_id = r.parent_version_id
                WHERE r.path NOT LIKE '%,' || p.child_version_id || ',' || '%'
            )

            SELECT DISTINCT parent_version_id, child_version_id, depth
            FROM RECURSIVE_PARENT
            ORDER BY depth;
        ";

        $result = $db->fetchAll($q, [
            'child_id' => $childId
        ]);

        if ($result) {
            $res = [];
            foreach ($result as $row) {
                $res[] = $row['parent_version_id'];
            }            
            return $res;
        }

        return null;
    }

    /**
     * Count the BOM occurrences reachable below a top-level revision.
     *
     * Round 9: server-side replacement for the former client-side node
     * count ("N parts in tree"). The client walked only the *loaded* tree
     * nodes, so the number drifted with open/close/refresh state; this
     * counts the full BOM in one query.
     *
     * Semantics (must stay in sync with WebObjectsFactory::buildBOMNodeData):
     * - An item row is visible for $variantId when it has NO variant
     *   assignments at all, or at least ONE assignment for $variantId
     *   (any-match: an item assigned to variants A and B is shown for A).
     *   When $variantId is null the filter is inactive (all rows visible).
     * - Each plm_part_item row counts as one occurrence, so a part used
     *   twice appears twice (matches what an expanded tree would render).
     * - The root revision itself is included (it is the "TOP" tree row).
     *
     * The cycle guard matches the child id as a whole element of a
     * delimited path (","-wrapped ids): NOT LIKE '%,' || id || ',' || '%'.
     * The trailing wildcard is mandatory (an end-anchored '%,id,' never
     * fires in practice and the recursion hangs on cyclic data — this
     * method carried exactly that broken pattern until 2026-12-16, plan
     * §19.8). Element-wise matching also avoids the old substring form's
     * false positive, where a child whose id is a substring of an
     * ancestor's (e.g. 3 vs 30) was wrongly pruned. getAncestors above
     * uses the same guard (aligned 2026-12-16).
     *
     * @param int $rootRevisionId top-level revision id of the variant BOM
     * @param ?int $variantId product variant pk, or null for no filtering
     * @return int number of BOM rows including the root
     */
    public static function countBOM(PlmDB $db, int $rootRevisionId, ?int $variantId): int
    {
        $q = "
            WITH RECURSIVE bom(node_id, rev_id, path) AS (
                SELECT :root, :root, ',' || :root || ','
                UNION
                SELECT i.id, i.child_version_id, b.path || i.child_version_id || ','
                FROM bom b
                JOIN plm_part_item i ON i.parent_version_id = b.rev_id
                WHERE b.path NOT LIKE '%,' || i.child_version_id || ',' || '%'
                  AND (";

        if ($variantId === null) {
            // No variant filter: every item row is visible.
            $q .= "1 = 1";
        }
        else {
            // Any-match variant filter: keep the row when it has no variant
            // assignments at all, or at least one assignment for :variant.
            $q .= "
                      NOT EXISTS (SELECT 1 FROM plm_part_item_variant v WHERE v.part_item_id = i.id)
                      OR EXISTS (SELECT 1 FROM plm_part_item_variant v
                                 WHERE v.part_item_id = i.id AND v.variant_id = :variant)";
        }

        $q .= "
                )
            )
            SELECT count(*) FROM bom;";

        $params = ['root' => $rootRevisionId];
        if ($variantId !== null) {
            $params['variant'] = $variantId;
        }

        $result = $db->querySingle($q, $params);
        return (int)$result['count(*)'];
    }

    /**
     * RoHS/REACH compliance aggregation (update0007.sql).
     *
     * One recursive Pairs-CTE per BOM fetch (no per-node queries): it
     * generates (seed, node) pairs for the whole subtree of every seed —
     * the root revision plus, optionally, its direct children — then
     * aggregates each seed's subtree with MAX(CASE ...) over the node's
     * own revision status and its part category's requirement flags.
     * The cycle guard (element-wise path match) and the any-match variant
     * filter are identical to countBOM(), so the aggregated tree always
     * matches what the BOM view can show.
     *
     * Combine rule per regulation (per seed): the aggregate is always the
     * WORST status of the counted nodes (severity order non_conform >
     * unknown > auto_conform > reviewed_conform):
     *   - only nodes whose category requires the regulation count;
     *   - no such node            -> 'not_applicable'
     *   - any 'non_conform'       -> 'non_conform'
     *   - else any 'unknown'      -> 'unknown'
     *   - else any 'auto_conform' -> 'auto_conform'
     *   - else                    -> 'reviewed_conform'
     *
     * @param int $rootRevisionId top-level revision id of the variant BOM
     * @param ?int $variantId product variant pk, or null for no filtering
     * @param ?array $extraRoots additional seeds (the root's direct children)
     * @return array<int, array{rohs: string, reach: string}> keyed by seed revision id
     */
    public static function compliancePairs(PlmDB $db, int $rootRevisionId, ?int $variantId = null, ?array $extraRoots = null): array
    {
        $seeds = array_values(array_unique(array_merge([$rootRevisionId], $extraRoots ?? [])));
        if ($seeds === []) {
            return [];
        }

        // Anchor: one row per seed (deduped), each seeded with itself.
        $params = [];
        $anchor = '';
        foreach ($seeds as $i => $seedId) {
            $anchor .= ($i > 0 ? ' UNION ' : '') . "SELECT :seed{$i}, :seed{$i}, ',' || :seed{$i} || ','";
            $params["seed{$i}"] = $seedId;
        }

        $variantFilter = "1 = 1";
        if ($variantId !== null) {
            $variantFilter = "
                      NOT EXISTS (SELECT 1 FROM plm_part_item_variant v WHERE v.part_item_id = i.id)
                      OR EXISTS (SELECT 1 FROM plm_part_item_variant v
                                 WHERE v.part_item_id = i.id AND v.variant_id = :variant)";
            $params['variant'] = $variantId;
        }

        $q = "
            WITH RECURSIVE pairs(root, node, path) AS (
                {$anchor}
                UNION
                SELECT p.root, i.child_version_id, p.path || i.child_version_id || ','
                FROM pairs p
                JOIN plm_part_item i ON i.parent_version_id = p.node
                WHERE p.path NOT LIKE '%,' || i.child_version_id || ',' || '%'
                  AND ({$variantFilter})
            )
            SELECT p.root AS root,
                   MAX(CASE WHEN COALESCE(c.rohs_required, 1) = 1 AND COALESCE(r.rohs_status, 'unknown') = 'non_conform' THEN 1 ELSE 0 END) AS rohs_non,
                   MAX(CASE WHEN COALESCE(c.rohs_required, 1) = 1 AND COALESCE(r.rohs_status, 'unknown') = 'unknown' THEN 1 ELSE 0 END) AS rohs_unk,
                   MAX(CASE WHEN COALESCE(c.rohs_required, 1) = 1 AND COALESCE(r.rohs_status, 'unknown') = 'auto_conform' THEN 1 ELSE 0 END) AS rohs_auto,
                   MAX(CASE WHEN COALESCE(c.rohs_required, 1) = 1 AND COALESCE(r.rohs_status, 'unknown') = 'reviewed_conform' THEN 1 ELSE 0 END) AS rohs_rev,
                   MAX(CASE WHEN COALESCE(c.rohs_required, 1) = 1 THEN 1 ELSE 0 END) AS rohs_any,
                   MAX(CASE WHEN COALESCE(c.reach_required, 1) = 1 AND COALESCE(r.reach_status, 'unknown') = 'non_conform' THEN 1 ELSE 0 END) AS reach_non,
                   MAX(CASE WHEN COALESCE(c.reach_required, 1) = 1 AND COALESCE(r.reach_status, 'unknown') = 'unknown' THEN 1 ELSE 0 END) AS reach_unk,
                   MAX(CASE WHEN COALESCE(c.reach_required, 1) = 1 AND COALESCE(r.reach_status, 'unknown') = 'auto_conform' THEN 1 ELSE 0 END) AS reach_auto,
                   MAX(CASE WHEN COALESCE(c.reach_required, 1) = 1 AND COALESCE(r.reach_status, 'unknown') = 'reviewed_conform' THEN 1 ELSE 0 END) AS reach_rev,
                   MAX(CASE WHEN COALESCE(c.reach_required, 1) = 1 THEN 1 ELSE 0 END) AS reach_any
            FROM pairs p
            JOIN plm_part_revision r ON r.id = p.node
            LEFT JOIN plm_part pt ON pt.id = r.part_id
            LEFT JOIN plm_categories c ON c.id = pt.category_id
            GROUP BY p.root;";

        $rows = $db->fetchAll($q, $params);

        $res = [];
        foreach ($rows as $row) {
            $res[(int)$row['root']] = [
                'rohs' => self::combineCompliance((int)$row['rohs_any'], (int)$row['rohs_non'], (int)$row['rohs_unk'], (int)$row['rohs_auto'], (int)$row['rohs_rev']),
                'reach' => self::combineCompliance((int)$row['reach_any'], (int)$row['reach_non'], (int)$row['reach_unk'], (int)$row['reach_auto'], (int)$row['reach_rev']),
            ];
        }

        return $res;
    }

    /**
     * Combine the MAX(CASE ...) counts of one subtree into the aggregated
     * status for one regulation (see compliancePairs() for the rule): the
     * result is always the worst status present in the counted nodes.
     */
    private static function combineCompliance(int $any, int $non, int $unknown, int $auto, int $reviewed): string
    {
        if ($any === 0) {
            return 'not_applicable';
        }
        if ($non > 0) {
            return 'non_conform';
        }
        if ($unknown > 0) {
            return 'unknown';
        }
        if ($auto > 0) {
            return 'auto_conform';
        }
        // $any > 0 and every counted node holds one of the four enum values,
        // so at least one reviewed_conform node is guaranteed here.
        return 'reviewed_conform';
    }
}