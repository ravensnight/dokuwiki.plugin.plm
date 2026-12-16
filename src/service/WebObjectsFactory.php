<?php

if (!defined('DOKU_INC')) {
    die();
}

class WebObjectsFactory {

    /**
     * @param Revision $rev
     */
    public static function buildRevisionData(Revision $rev) : ?array {

        if ($rev === null) return null;

        $db = PlmDB::get();

        $res = [
            "id" => $rev->pk,
            "revisionTag" => $rev->revisionTag,
            "statusId" => $rev->statusId,
            // RoHS/REACH compliance (manual + auto status). The BOM
            // aggregated status is attached separately by PlmMgrBOM
            // (rohsAgg/reachAgg) — never here, so plain revision
            // payloads stay BOM-independent.
            "rohsStatus" => $rev->rohsStatus,
            "reachStatus" => $rev->reachStatus,
            "rohsComment" => $rev->rohsComment,
            "reachComment" => $rev->reachComment,
        ];

        $p = $rev->fetchPart($db);
        $pd = WebObjectsFactory::buildPartData($p);

        foreach ($pd as $key => $val) {
            $res[ 'part_' . $key ] = $val;
        }

        return $res;
    }

    /**
     * 
     */
    public static function buildPartData(Part $part) : ?array {
        $db = PlmDB::get();

        /** @var PartManufacturer[] */
        $manu = $part->fetchManufacturers($db);
        $manuShort = [];

        if ($manu) {
            foreach ($manu as $m) {
                $manuShort[] = [
                    "manufacturerId" => $m->manufacturerId,
                    "mpn" => $m->mpn
                ];
            }
        }

        return [
            "id" => $part->pk,
            "ipn" => $part->ipn,
            "description" => $part->description,
            "categoryId" => $part->categoryId,
            "manufacturer" => $manuShort
        ];
    }

   /**
     * Creates an array representation of a version
     *
     * @param Revision $childVersion
     * @param ?int $parentKey
     * @return array
     */
    public static function buildBOMNodeData(Revision $childVersion, ?PartItemRef $itemRef = null, ?int $variantId = null): ?array
    {
        $db = PlmDB::get();

        /** @var Part */
        $part = $childVersion->fetchPart($db);

        /** @var Category */
        $category = $part->fetchCategory($db);

        $res = WebObjectsFactory::buildRevisionData($childVersion);
        $variantIDs = [];
        $quantity = 0;
        $designators = '';

        if ($itemRef !== null) {

            if (isset($itemRef->quantity)) $quantity = $itemRef->quantity;
            if (isset($itemRef->designators)) $designators = $itemRef->designators;

            /**
             * Round 9 — variant visibility (any-match semantics):
             *
             * A BOM item row is shown for the selected variant when at
             * least ONE of its variant assignments matches $variantId.
             * Rows without any variant assignment are visible for all
             * variants. Only when the row IS assigned to other variant(s)
             * but NOT to the selected one is it dropped (return null).
             *
             * The old loop returned null on the first non-matching row,
             * i.e. ALL assignments had to match — a part assigned to
             * variants A and B was wrongly hidden from variant A. The
             * server-side count query (PartItemRef::countBOM) implements
             * the same any-match rule, so counter and tree can't diverge.
             */
            /** @var Variant[]|null */
            $variants = $itemRef->fetchVariants($db);
            $match = false;
            foreach ($variants ?? [] as $var) {
                $variantIDs[] = $var->pk;
                if ($variantId !== null && (int)$var->pk === (int)$variantId) {
                    $match = true;
                }
            }

            if ($variantId !== null && count($variantIDs) > 0 && !$match) {
                return null;
            }

            $res["parentId"] = $itemRef->parentVersionId;
        }
        
        $res["quantity"] = $quantity;
        $res["designators"] = $designators;
        $res["variantIDs"] = $variantIDs;

        return $res;
    }

}
