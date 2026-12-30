<?php

class PlmMgrBOM extends PlmMgrBase {

    #[Override]
    public function getData(array $params): ?array
    {
        $db = PlmDB::get();

        // plm-cli round 2+3: reverse BOM (used-in). Query-parameter form —
        // the path form content/bom/usedin/<id> is not addressable with the
        // generic ContentApi grammar (nodePath[1] is always mapped to 'id').
        // Checked before the id/parentId/variantId branches.
        $usedin = $params['usedin'] ?? null;
        if ($usedin !== null && $usedin !== '') {
            return $this->getUsedIn($db, (int)$usedin);
        }

        $key = $params['parentId'];
        $pid = $this->id($params);
        $variantId = $params['variantId'] ?? null;

        if ($pid !== null) {
            return $this->getChildren($db, $pid, $variantId);
        }
        elseif ($key !== null) {
            return $this->getAssignableRevisions($db, $key);
        }
        elseif ($variantId !== null) {
            // Round 9: full-BOM part count for the variant's tree.
            // GET content/bom?variantId=<pk>  ->  {"count": N}
            return $this->countBOM($db, (int)$variantId);
        }
        else {
            return $this->getAll($db);
        }
    }

    /**
     * Round 9: number of BOM occurrences for one variant, server-side.
     *
     * Replaces the former client-side walk (BomNode::countNodes), which
     * only counted nodes that had been loaded into the tree, so the
     * footer number drifted with open/close/refresh state. The BOM
     * view now fetches this on init and on "Refresh" and renders it as
     * "N parts in tree". The variant filter semantics match
     * WebObjectsFactory::buildBOMNodeData (any-match), so the count
     * always agrees with what the tree can show.
     *
     * @param int $variantId product variant pk (plm_product_variant.id)
     * @return array{"count": int}
     */
    protected function countBOM(PlmDB $db, int $variantId): array
    {
        $variant = Variant::byPk($db, $variantId);
        if ($variant === null || $variant->revisionId === null) {
            // Unknown variant (or variant without a top revision):
            // empty BOM, not an error — the view just shows "0 parts".
            return ['count' => 0, 'rohsAgg' => 'not_applicable', 'reachAgg' => 'not_applicable'];
        }

        // RoHS/REACH aggregate of the whole variant BOM (root seed only) —
        // the BOM view fetches this together with the part count and uses
        // it for the root node, whose payload otherwise comes from the
        // BOM-independent content/versions endpoint.
        $agg = PartItemRef::compliancePairs($db, $variant->revisionId, $variantId);
        $pair = $agg[$variant->revisionId] ?? null;

        return [
            'count' => PartItemRef::countBOM($db, $variant->revisionId, $variantId),
            'rohsAgg' => $pair['rohs'] ?? 'not_applicable',
            'reachAgg' => $pair['reach'] ?? 'not_applicable'
        ];
    }

    protected function getAll(PlmDB $db) : array {
        /** @var Revision[] $versions */
        $versions = Revision::entries($db);

        $result = [];
        foreach ($versions as $rev) {
            $result[] = WebObjectsFactory::buildBOMNodeData($rev);
        }

        return $result;
    }

    /**
     * Find all revisions that can be assigned to the given $parentKey
     */
    protected function getChildren(PlmDB $db, int $parentId, ?int $variantId = null) : ?array {

        $db = PlmDB::get();

        /** @var Revision */
        $parentVersion = Revision::byPk($db, $parentId);
        if ($parentVersion === null) {
            return null;
        }

        /** @var PartItemRef[] */
        $childrenRef = $parentVersion->fetchChildren($db);

        if ($childrenRef !== null) {
            // RoHS/REACH: one recursive Pairs-CTE before the node loop,
            // seeds = root revision + all its direct children (the CTE
            // applies the same any-match variant filter as the node list
            // below). Gives every node the aggregate of its whole subtree.
            $childIds = [];
            foreach ($childrenRef as $child) {
                $childIds[] = $child->childVersionId;
            }
            $agg = PartItemRef::compliancePairs($db, $parentId, $variantId, $childIds);

            $res = [];
            foreach ($childrenRef as $child) {

                try {

                    $rev = $child->fetchChild($db);
                    if ($rev === null) continue;

                    $node = WebObjectsFactory::buildBOMNodeData($rev, $child, $variantId);
                    if ($node === null) continue;

                    // Missing seed (should not happen — the child was in
                    // the seed list) degrades to 'unknown', never to an
                    // implicit conform.
                    $pair = $agg[$rev->pk] ?? null;
                    $node['rohsAgg'] = $pair['rohs'] ?? 'unknown';
                    $node['reachAgg'] = $pair['reach'] ?? 'unknown';

                    $res[] = $node;

                } catch (Throwable $e) {
                    throw new Exception("Failed to build bom node data for " . $child->childVersionId, 0,$e);
                }
            }

            return $res;
        }

        return NULL;
    }    
    /**
     * plm-cli round 2+3: reverse BOM — every BOM item row that uses the
     * given revision as a child (GET content/bom?usedin=<revisionId>).
     *
     * One payload object per parent item row, built with
     * WebObjectsFactory::buildBOMNodeData (no variant filter — the CLI
     * wants every usage; product/variant names are resolved client-side
     * from the variant/product caches, the variant payload carries the
     * productId).
     *
     * @param int $childRevId plm_part_revision.id of the queried revision
     * @return array list of BOM node objects (empty when the revision is
     *               used by no parent BOM)
     */
    protected function getUsedIn(PlmDB $db, int $childRevId) : array {

        /** @var PartItemRef[]|null */
        $itemRefs = PartItemRef::byChildVersionId($db, $childRevId);
        if ($itemRefs === null) {
            return [];
        }

        $res = [];
        foreach ($itemRefs as $itemRef) {

            /** @var Revision|null */
            $parent = Revision::byPk($db, $itemRef->parentVersionId);
            if ($parent === null) {
                continue;
            }

            $res[] = WebObjectsFactory::buildBOMNodeData($parent, $itemRef);
        }

        return $res;
    }

    /**
     * Find all revisions that can be assigned to the given $parentKey
     */
    protected function getAssignableRevisions(PlmDB $db, int $parentKey) : ?array {

        $db = PlmDB::get();

        /** @var Revision */
        $parentVersion = Revision::byPK($db, $parentKey);
        if ($parentVersion === null) {
            return null;
        }

        $parents = PartItemRef::getAncestors($db, $parentVersion->pk);

        // add myself to the list of exclusions
        if ($parents !== null) {
            $parents[] = $parentVersion->pk;
        } else {
            $parents = [ $parentVersion->pk ];
        }

        /** @var Revision[] */
        $children = $parentVersion->fetchAllExcept($db, $parents);
        if ($children !== null) {
            $res = [];
            foreach ($children as $child) {
                $itemRef = PartItemRef::entry($db, $parentVersion->pk, $child->pk);
                $res[] = WebObjectsFactory::buildBOMNodeData($child, $itemRef);
            }

            return $res;
        }

        return null;
    }

    #[Override]
    public function update(array $inputData, ?array $attrNames): array
    {
        $db = PlmDB::get();

        $childId = static::id($inputData);
        if ($childId === null) {
            throw new Exception("Child Key/ID must not be NULL to update a bom element.");
        }

        if (!isset($inputData['parentId'])) {
            throw new Exception("Parent Key/ID must not be NULL to update a bom element.");
        }

        $parentId = $inputData['parentId'];

        // Assign quantity and/or designators.
        //
        // Both keys are optional. When a key is absent, the existing row's
        // value is preserved — a client that only updates the quantity must
        // not wipe the designators (addChild defaults to NULL). An empty
        // string explicitly clears the column.
        $quantity = $inputData['quantity'] ?? null;
        $designators = $inputData['designators'] ?? null;

        if ($quantity !== null && $quantity > 0) {
            // Keep the current designators when the client did not send the key.
            if ($designators === null) {
                $existing = PartItemRef::entry($db, $parentId, $childId);
                if ($existing !== null) {
                    $designators = $existing->designators;
                }
            }
            PartItemRef::addChild($db, $parentId, $childId, $quantity, $designators);
        }
        elseif ($quantity !== null) {
            PartItemRef::removeChild($db, $parentId, $childId);
        }
        elseif ($designators !== null) {
            // No quantity change: update only the designators of the existing row.
            $itemRef = PartItemRef::entry($db, $parentId, $childId);
            if ($itemRef === null) {
                throw new Exception("No bom element to assign designators to.");
            }
            $itemRef->designators = $designators;
            $itemRef->save($db);
        }

        // assign variant IDs
        $variantIDs = $inputData['variantIDs'];
        if ($variantIDs !== null) {
            // First remove all existing variant assignments for this part item
            $itemRef = PartItemRef::entry($db, $parentId, $childId);
            if ($itemRef !== null) {
            
                // Get all current variants for this part item
                $currentVariants = $itemRef->fetchVariants($db);
                if ($currentVariants !== null) {
                    foreach ($currentVariants as $currentVariant) {
                        PartItemVariant::removeVariant($db, $itemRef->pk, $currentVariant->pk);
                    }
                }

                // Then assign new variants
                foreach ($variantIDs as $variantId) {
                    PartItemVariant::assignVariant($db, $itemRef->pk, $variantId);
                }
            }
        }

        return $inputData;
    }
}
?>