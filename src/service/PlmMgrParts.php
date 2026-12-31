<?php

class PlmMgrParts extends PlmMgrBase
{

    #[Override]
    public function getData(array $params): ?array {
        $db = PlmDB::get();
        $key = PlmMgrBase::id($params);

        if ($key === null) {

            // filtered?
            $partId = $params['partId'] ?? null;
            if ($partId === null) {
                /** @var Part[] $parts */
                $parts = Part::entries($db);
            } 
            else {
                $parts = [
                    Part::byPK($db, $partId)
                ];
            }

            $result = [];
            foreach ($parts as $p) {
                $result[] = WebObjectsFactory::buildPartData($p);
            }
        } else {
            $p = Part::byPk($db, $key);
            if ($p === null) {
                return null;
            }

            return WebObjectsFactory::buildPartData($p);
        }

        return $result;
    }

    /**
     * Create a new part
     *
     * @param array $data
     * @return array
     */
    #[Override]
    public function create(array $data): array  {
        $db = PlmDB::get();

        // Validate required fields
        if (!isset($data['ipn']) || trim($data['ipn']) === '') {
            throw new Exception('IPN is required');
        }

        // Fetch the category.
        $cat = Category::byPK($db, $data['categoryId']);
        if (!$cat) {
            throw new Exception("Category not found for id " . $data['categoryId']);
        }

        // create part
        $part = Part::createNew($cat, $data['ipn'], $data['description'] ?? '');
        $part->save($db);

        // create a new version object.
        try {
            $status = Status::byPk($db, 1); 
            // Auto-revision tag: plain "Rev. A" — no IPN prefix (tag convention
// 2026-12-24: tags are IPN-free and slash-free, see Revision::save()).
$version = Revision::createNew($part, $status, 'Rev. A', null);
            $version->save($db);

        } catch (Exception $e) {
            error_log('Failed to create default version for part: ' . $e->getMessage(), 0);
        }

        return WebObjectsFactory::buildPartData($part);
    }

    /**
     * Update an existing part
     *
     * @param array $data
     * @return array
     */
    #[Override]
    public function update(array $data, ?array $attrNames): array
    {
        $db = PlmDB::get();

        // Find the part
        $part = Part::byPk($db, $data['id']);
        if ($part === null) {
            throw new Exception('Part not found for id: ' . $data['id']);
        }

        // Validate required fields
        if (!isset($data['ipn']) || trim($data['ipn']) === '') {
            throw new Exception('IPN is required');
        }

        // Update the part
        $part->ipn = $data['ipn'];
        $part->description = $data['description'] ?? '';
        $part->categoryId = $data['categoryId'] ?? 1;

        // Save to database
        $part->save($db);

        return WebObjectsFactory::buildPartData($part);
    }

    /**
     * Update an existing part
     * @param array $data
     */
    #[Override]
    public function delete(array $data): void
    {
        $db = PlmDB::get();

        // Find the part
        $part = Part::byPk($db, $data['id']);
        if ($part === null) {
            throw new Exception('Part not found for id: ' . $data['id']);
        }

        // Sourcing cascade (plan 2026-12-31-plm-delete-cascade): remove the
        // supplier rows of every MPN row first, then the MPN rows themselves
        // (same explicit order as PlmMgrPartManufacturer::delete — the
        // declared RESTRICT is not enforced, SQList never enables FKs).
        $mpnLinks = PartManufacturer::byPartId($db, (int) $part->pk);
        if ($mpnLinks !== null) {
            foreach ($mpnLinks as $link) {
                $suppliers = PartSupplier::byMpnId($db, $link->id);
                if ($suppliers !== null) {
                    foreach ($suppliers as $supplier) {
                        $supplier->delete($db, true);
                    }
                }
                $link->delete($db, true);
            }
        }

        // Substitute links (both directions) — pure link data, cascade it.
        $q = "DELETE FROM plm_part_substitutes
              WHERE parent_ipn_id = :id OR substitute_ipn_id = :id";
        $db->querySingle($q, ['id' => (int) $part->pk]);

        // Per-revision data: documents + logo (DB rows AND stored files)
        // before the revision rows — the persistence layer never touches
        // the filesystem, so this has to happen here. (Direct instantiation,
        // like PlmMgrService::getSubService does internally.)
        $docsService = new PlmMgrDocuments();
        $logoService = new PlmMgrRevisionLogo();

        $versions = $part->fetchVersions($db);
        foreach ($versions as $v) {
            $docsService->deleteForRevision((int) $v->pk);
            $logoService->deleteForRevision((int) $v->pk);
            $v->delete($db, true) ;
        }

        // Save to database
        $part->delete($db, true);
    }
}
