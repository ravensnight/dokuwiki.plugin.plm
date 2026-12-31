<?php

class PlmMgrVariants extends PlmMgrBase {

    #[Override]
    public function getData(array $params): ?array
    {
        $db = PlmDB::get();
        $key = PlmMgrBase::id($params);

        if ($key === null) {
            $prodId = PlmMgrBase::productId($params);
            $varName = PlmMgrBase::variantName($params);

            if ($prodId !== null) {
                return $this->forProductId($db, $prodId);
            }
            elseif ($varName !== null) {
                return $this->forVariantName($db, $varName);
            }
            else {
                return $this->getAll($db);
            }
        }
        else {
            return $this->forPk($db, $key);
        }
    }

    public function getAll(PlmDB $db) : array {
        /** @var Variant[] $versions */
        $versions = Variant::entries($db);

        $result = [];
        foreach ($versions as $v) {
            $result[] = $this->createVariantData($v);
        }

        return $result;
    }

    public function forPk(PlmDB $db, int $key) : ?array {
        $v = Variant::byPk($db, $key);
        if ($v === null) {
            return null;
        }
        return $this->createVariantData($v);
    }

    public function forProductId(PlmDB $db, int $prodId) : ?array {
        $variants = Variant::byProductId($db, $prodId);
        $result = [];

        if ($variants !== null) {
            foreach ($variants as $v) {
                $result[] = $this->createVariantData($v);
            }
        }

        return $result;
    }

    public function forVariantName(PlmDB $db, string $variantName) : ?array {
        $v = Variant::byName($db, $variantName);

        if ($v === null) {
            return null;
        }

        return $this->createVariantData($v);
    }

    /**
     * Creates an array representation of a version
     *
     * @param Variant $v
     * @return array
     */
    private function createVariantData($v): array
    {
        /** @var PlmDB */
        $db = PlmDB::get();

        /** @var Revision */
        $pv = $v->fetchRevision($db);

        return [
            "id" => $v->pk,
            "name" => $v->name,
            "description" => $v->description,
            "productId" => $v->productId,
            "revisionId" => $v->revisionId,
            "revisionTag" => $pv === null ? 'n/a' : $pv->revisionTag
        ];
    }

    public function delete(array $inputData): void
    {
        $db = PlmDB::get();

        $id = isset($inputData['id']) ? $inputData['id'] : null;
        if ($id === null) {
            throw new Exception(("Version Id must not be empty."));
        }

        $v = Variant::byPK($db, $id);
        if ($v === null) {
            throw new Exception(("Version not found for id: " . $id));
        }

        // Variant-link cascade (plan 2026-12-31-plm-delete-cascade) — the
        // declared ON DELETE CASCADE is not enforced (SQList never enables
        // FKs), so the link rows must go first.
        self::deleteLinksForVariant($db, (int) $v->pk);

        $v->delete($db, true);
    }

    /**
     * Delete the link rows of one product variant:
     *  - plm_product_variant_item (the variant's BOM item rows)
     *  - plm_part_item_variant  (variant scoping of BOM item rows)
     *
     * Shared by PlmMgrVariants::delete (standalone variant delete) and
     * PlmMgrProducts::delete (variant cascade under the product).
     */
    public static function deleteLinksForVariant(PlmDB $db, int $variantId): void
    {
        $params = ['id' => $variantId];

        $q = "DELETE FROM plm_product_variant_item WHERE variant_id = :id";
        $db->querySingle($q, $params);

        $q = "DELETE FROM plm_part_item_variant WHERE variant_id = :id";
        $db->querySingle($q, $params);
    }

    #[Override]
    public function update(array $inputData, ?array $attrNames): array
    {
        $db = PlmDB::get();

        $id = isset($inputData['id']) ? $inputData['id'] : null;
        if ($id === null) {
            throw new Exception("Variant Id must not be empty.");
        }

        $v = Variant::byPK($db, $id);
        if ($v === null) {
            throw new Exception("Variant not found for id: " . $id);
        }

        // Update the version fields
        if (isset($inputData['productId'])) {
            $product = Product::byPK($db, $inputData['productId']);
            if ($product === null) {
                throw new Exception("Product ID not found: " . $inputData['productId']);
            }
            $v->productId = $product->pk;
        }

        if (isset($inputData['name'])) {
            $name = $inputData['name'];
            if ($name === null || $name === '') {
                throw new Exception("Variant name must not be empty.");
            }

            $v->name = $name;
        }

        if (isset($inputData['description'])) {
            $v->description = $inputData['description'];
        }

        if (isset($inputData['revisionId'])) {
            $v->revisionId = $inputData['revisionId'];
        }

        // Save the updated version
        $v->save($db);

        // Return the updated version data
        return $this->createVariantData($v);
    }

    #[Override]
    public function create(array $inputData): array
    {
        $db = PlmDB::get();

        $product = Product::byPK($db, $inputData['productId']);
        if ($product === null) {
            throw new Exception("Product ID not found: " . $inputData['productId']);
        }

        $name = isset($inputData['name']) ? $inputData['name'] : null;
        if ($name === null) {
            throw new Exception("Variant name must not be empty.");
        }

        $desc = isset($inputData['description']) ? $inputData['description'] : '';
        $part = isset($inputData['revisionId']) ? $inputData['revisionId'] : null;

        $variant = Variant::createNew($product, $name, $desc, $part);
        $variant->save($db);

        return $this->createVariantData($variant);
    }

    
}