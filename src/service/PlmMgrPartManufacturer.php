<?php

/**
 * Service for the Part <-> Manufacturer link (MPN).
 *
 * Backs the "Manufacturers" tab on the Parts page. A row is one
 * (part, manufacturer) assignment carrying a Manufacturer Part Number.
 * Listing is part-scoped (?partId=...), mirroring the versions container.
 */
class PlmMgrPartManufacturer extends PlmMgrBase {

    #[Override]
    public function getData(array $params): ?array
    {
        $partId = PlmMgrBase::partId($params);
        if ($partId === null) {
            throw new Exception('Part id is required.');
        }

        $db = PlmDB::get();
        $part = Part::byPK($db, (int) $partId);
        if ($part === null) {
            throw new Exception('Part not found for id: ' . $partId);
        }

        $rows = PartManufacturer::byPartId($db, $part->pk);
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

        $partId = $data['partId'] ?? null;
        if ($partId === null) {
            throw new Exception('Part id is required.');
        }

        $manufacturerId = $data['manufacturerId'] ?? null;
        if ($manufacturerId === null) {
            throw new Exception('Manufacturer is required.');
        }

        $mpn = trim($data['mpn'] ?? '');
        if ($mpn === '') {
            throw new Exception('MPN is required.');
        }

        $part = Part::byPK($db, (int) $partId);
        if ($part === null) {
            throw new Exception('Part not found for id: ' . $partId);
        }

        $company = Company::byPK($db, (int) $manufacturerId);
        if ($company === null) {
            throw new Exception('Manufacturer company not found for id: ' . $manufacturerId);
        }

        $this->assertMpnFree($db, $mpn, null);
        if (PartManufacturer::hasManufacturer($db, $part->pk, $company->pk)) {
            throw new Exception('This manufacturer is already assigned to the part.');
        }

        $link = PartManufacturer::createNew(
            $part->pk,
            $company->pk,
            $mpn,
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

        $link = PartManufacturer::byPK($db, (int) $id);
        if ($link === null) {
            throw new Exception('Manufacturer assignment not found for id: ' . $id);
        }

        $manufacturerId = $data['manufacturerId'] ?? $link->manufacturerId;
        $company = Company::byPK($db, (int) $manufacturerId);
        if ($company === null) {
            throw new Exception('Manufacturer company not found for id: ' . $manufacturerId);
        }

        $mpn = trim($data['mpn'] ?? '');
        if ($mpn === '') {
            throw new Exception('MPN is required.');
        }

        $this->assertMpnFree($db, $mpn, $link->id);
        if ($company->pk !== $link->manufacturerId &&
            PartManufacturer::hasManufacturer($db, $link->partId, $company->pk)) {
            throw new Exception('This manufacturer is already assigned to the part.');
        }

        $link->manufacturerId = $company->pk;
        $link->mpn = $mpn;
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

        $link = PartManufacturer::byPK($db, (int) $id);
        if ($link === null) {
            throw new Exception('Manufacturer assignment not found for id: ' . $id);
        }

        // plm_supplier_part.mpn_id is ON DELETE RESTRICT, so the supplier rows
        // under this MPN row must be removed explicitly before the MPN row itself
        // (works whether SQLite FK enforcement is on or off, and never orphans
        // a supplier row with a dangling mpn_id).
        $suppliers = PartSupplier::byMpnId($db, $link->id);
        if ($suppliers !== null) {
            foreach ($suppliers as $supplier) {
                $supplier->delete($db, true);
            }
        }

        $link->delete($db, true);
    }

    /**
     * Reject an MPN that is already used by another row.
     *
     * @param ?int $ignoreId Exclude this row (the one being updated) from the check.
     */
    private function assertMpnFree(PlmDB $db, string $mpn, ?int $ignoreId): void
    {
        $q = "SELECT count(*) as amount FROM plm_manufacturer_part WHERE mpn = :mpn";
        $p = ['mpn' => $mpn];
        if ($ignoreId !== null) {
            $q .= " AND id <> :id";
            $p['id'] = $ignoreId;
        }
        $result = $db->querySingle($q, $p);
        if ($result['amount'] > 0) {
            throw new Exception('MPN already in use: ' . $mpn);
        }
    }

    /**
     * Create the JSON array representation of a manufacturer assignment.
     */
    private function transform(PlmDB $db, PartManufacturer $link): array
    {
        $company = Company::byPK($db, $link->manufacturerId);
        return [
            "id" => $link->id,
            "partId" => $link->partId,
            "manufacturerId" => $link->manufacturerId,
            "manufacturerName" => $company ? $company->name : null,
            "mpn" => $link->mpn,
            "description" => $link->description,
            "url" => $link->url,
        ];
    }
}
