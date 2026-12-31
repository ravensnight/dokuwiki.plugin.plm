<?php

class PlmMgrVersions extends PlmMgrBase {

    #[Override]
    public function getData(array $params): ?array
    {
        $db = PlmDB::get();
        $key = PlmMgrBase::id($params);

        if ($key === null) {
            $partId = PlmMgrBase::partId($params);

            if ($partId === null) {
                return $this->getAll($db);
            }
            else {
                return $this->forPartId($db, $partId);
            }
        }
        else {
            return $this->forPk($db, $key);
        }
    }

    protected function getAll(PlmDB $db) : array {
        /** @var Revision[] $versions */
        $versions = Revision::entries($db);

        $result = [];
        foreach ($versions as $v) {
            $result[] = WebObjectsFactory::buildRevisionData($v);
        }

        return $result;
    }

    protected function forPk(PlmDB $db, int $key) : ?array {
        $v = Revision::byPk($db, $key);
        if ($v === null) {
            return null;
        }

        return WebObjectsFactory::buildRevisionData($v);
    }

    protected function forPartId(PlmDB $db, int $partId) : ?array {
        $versions = Revision::byPartId($db, $partId);
        $result = [];

        if ($versions !== null) {
            foreach ($versions as $v) {
                $result[] = WebObjectsFactory::buildRevisionData($v);
            }
        }

        return $result;
    }

    public function delete(array $inputData): void
    {
        $db = PlmDB::get();

        $id = isset($inputData['id']) ? $inputData['id'] : null;
        if ($id === null) {
            throw new Exception(("Version Id must not be empty."));
        }

        $v = Revision::byPK($db, $id);
        if ($v === null) {
            throw new Exception(("Version not found for id: " . $id));
        }

        // Per-revision file-backed data (documents + logo) before the
        // revision row — see plan 2026-12-31-plm-delete-cascade. The
        // revision's BOM-link cascade itself lives in Revision::delete().
        (new PlmMgrDocuments())->deleteForRevision((int) $v->pk);
        (new PlmMgrRevisionLogo())->deleteForRevision((int) $v->pk);

        $v->delete($db, true);
    }

    #[Override]
    public function update(array $inputData, ?array $attrNames): array
    {
        $db = PlmDB::get();

        $id = isset($inputData['id']) ? $inputData['id'] : null;
        if ($id === null) {
            throw new Exception("Version Id must not be empty.");
        }

        $v = Revision::byPK($db, $id);
        if ($v === null) {
            throw new Exception("Version not found for id: " . $id);
        }

        // Update the version fields
        if (isset($inputData['partId'])) {
            $part = Part::byPK($db, $inputData['partId']);
            if ($part === null) {
                throw new Exception("Part ID not found: " . $inputData['partId']);
            }
            $v->partId = $part->pk;
        }

        if (isset($inputData['statusId'])) {
            $stat = Status::byPK($db, $inputData['statusId']);
            if ($stat === null) {
                throw new Exception("Status ID not found: " . $inputData['statusId']);
            }
            $v->statusId = $stat->pk;
        }

        if (isset($inputData['revisionTag'])) {
            $v->revisionTag = $inputData['revisionTag'];
        }

        // RoHS/REACH compliance (update0007.sql): validate the status
        // enum and the comment-required rule for manual statuses.
        $validStatuses = ['unknown', 'auto_conform', 'reviewed_conform', 'non_conform'];
        foreach (['rohs', 'reach'] as $reg) {
            if (isset($inputData[$reg . 'Status'])) {
                $status = $inputData[$reg . 'Status'];
                if (!in_array($status, $validStatuses, true)) {
                    throw new Exception($reg . 'Status must be one of: ' . implode(', ', $validStatuses));
                }
                $v->{$reg . 'Status'} = $status;
            }
            if (isset($inputData[$reg . 'Comment'])) {
                $comment = trim((string)$inputData[$reg . 'Comment']);
                $v->{$reg . 'Comment'} = ($comment !== '') ? $comment : null;
            }

            if (in_array($v->{$reg . 'Status'}, ['reviewed_conform', 'non_conform'], true)
                && ($v->{$reg . 'Comment'} === null || $v->{$reg . 'Comment'} === '')) {
                throw new Exception($reg . 'Comment is required when ' . $reg . 'Status is "reviewed_conform" or "non_conform".');
            }
        }

        // Save the updated version
        $v->save($db);

        // Return the updated version data
        return WebObjectsFactory::buildRevisionData($v);
    }

    #[Override]
    public function create(array $inputData): array
    {
        $db = PlmDB::get();

        $part = Part::byPK($db, $inputData['partId']);
        if ($part === null) {
            throw new Exception("Part ID not found: " . $inputData['partId']);
        }

        $stat = Status::byPK($db, $inputData['statusId']);
        if ($stat === null) {
            throw new Exception("Status ID not found: " . $inputData['statusId']);
        }

        if ($inputData['revisionTag'] === null) {
            throw new Exception("Revision tag is not set.");
        }
        $revisionTag = $inputData['revisionTag'];

        $createdVersion = Revision::createNew($part, $stat, $revisionTag);
        $createdVersion->save($db);

        return WebObjectsFactory::buildRevisionData($createdVersion);
    }

    
}