<?php

/**
 * Service for the ManufacturerPart <-> Supplier link (SPN).
 *
 * Backs the "Suppliers" tab on the Parts page. A row is one
 * (manufacturer-part, supplier) assignment carrying a Supplier Part
 * Number, and is scoped to a specific MPN row (mpn_id), not to the part.
 * Listing is MPN-scoped (?mpnId=...).
 */
class PlmMgrPartSupplier extends PlmMgrBase {

    #[Override]
    public function getData(array $params): ?array
    {
        $mpnId = $params['mpnId'] ?? null;
        if ($mpnId === null) {
            throw new Exception('MPN id is required.');
        }

        $db = PlmDB::get();
        $mpn = PartManufacturer::byPK($db, (int) $mpnId);
        if ($mpn === null) {
            throw new Exception('Manufacturer assignment not found for id: ' . $mpnId);
        }

        $rows = PartSupplier::byMpnId($db, $mpn->id);
        if ($rows === null) {
            return [];
        }

        $result = [];
        foreach ($rows as $row) {
            $result[] = $this->transform($db, $row);
        }
        return $result;
    }

    #[Override]
    public function create(array $data): array
    {
        $db = PlmDB::get();

        $mpnId = $data['mpnId'] ?? null;
        if ($mpnId === null) {
            throw new Exception('MPN id is required.');
        }

        $supplierId = $data['supplierId'] ?? null;
        if ($supplierId === null) {
            throw new Exception('Supplier is required.');
        }

        $spn = trim($data['spn'] ?? '');
        if ($spn === '') {
            throw new Exception('SPN is required.');
        }

        $mpn = PartManufacturer::byPK($db, (int) $mpnId);
        if ($mpn === null) {
            throw new Exception('Manufacturer assignment not found for id: ' . $mpnId);
        }

        $company = Company::byPK($db, (int) $supplierId);
        if ($company === null) {
            throw new Exception('Supplier company not found for id: ' . $supplierId);
        }

        $this->assertSpnFree($db, $company->pk, $spn, null);
        if (PartSupplier::hasSupplier($db, $mpn->id, $company->pk)) {
            throw new Exception('This supplier is already assigned to this manufacturer part.');
        }

        $link = PartSupplier::createNew(
            $mpn->id,
            $company->pk,
            $spn,
            $data['description'] ?? '',
            self::normalizeUrl($data['url'] ?? null)
        );
        $link->save($db);

        return $this->transform($db, $link);
    }

    #[Override]
    public function update(array $data, ?array $attrNames): array
    {
        $db = PlmDB::get();

        $id = $data['id'] ?? null;
        if ($id === null) {
            throw new Exception('Id is required.');
        }

        $link = PartSupplier::byPK($db, (int) $id);
        if ($link === null) {
            throw new Exception('Supplier assignment not found for id: ' . $id);
        }

        $supplierId = $data['supplierId'] ?? $link->supplierId;
        $company = Company::byPK($db, (int) $supplierId);
        if ($company === null) {
            throw new Exception('Supplier company not found for id: ' . $supplierId);
        }

        $spn = trim($data['spn'] ?? '');
        if ($spn === '') {
            throw new Exception('SPN is required.');
        }

        $this->assertSpnFree($db, $company->pk, $spn, $link->id);
        if ($company->pk !== $link->supplierId &&
            PartSupplier::hasSupplier($db, $link->mpnId, $company->pk)) {
            throw new Exception('This supplier is already assigned to this manufacturer part.');
        }

        $link->supplierId = $company->pk;
        $link->spn = $spn;
        $link->description = $data['description'] ?? $link->description;
        $link->url = self::normalizeUrl($data['url'] ?? $link->url);
        $link->save($db);

        return $this->transform($db, $link);
    }

    #[Override]
    public function delete(array $data): void
    {
        $db = PlmDB::get();

        $id = $data['id'] ?? null;
        if ($id === null) {
            throw new Exception('Id is required.');
        }

        $link = PartSupplier::byPK($db, (int) $id);
        if ($link === null) {
            throw new Exception('Supplier assignment not found for id: ' . $id);
        }

        $link->delete($db, true);
    }

    /**
     * Reject an SPN that this supplier already uses on another row.
     * spn is unique per (supplier_id, spn), not globally.
     *
     * @param ?int $ignoreId Exclude this row (the one being updated) from the check.
     */
    private function assertSpnFree(PlmDB $db, int $supplierId, string $spn, ?int $ignoreId): void
    {
        $q = "SELECT count(*) as amount FROM plm_supplier_part WHERE supplier_id = :supplier_id AND spn = :spn";
        $p = ['supplier_id' => $supplierId, 'spn' => $spn];
        if ($ignoreId !== null) {
            $q .= " AND id <> :id";
            $p['id'] = $ignoreId;
        }
        $result = $db->querySingle($q, $p);
        if ($result['amount'] > 0) {
            throw new Exception('Supplier already has this SPN: ' . $spn);
        }
    }

    /**
     * Create the JSON array representation of a supplier assignment.
     */
    private function transform(PlmDB $db, PartSupplier $link): array
    {
        $company = Company::byPK($db, $link->supplierId);
        return [
            "id" => $link->id,
            "mpnId" => $link->mpnId,
            "supplierId" => $link->supplierId,
            "supplierName" => $company ? $company->name : null,
            "spn" => $link->spn,
            "description" => $link->description,
            "url" => $link->url,
        ];
    }
}
