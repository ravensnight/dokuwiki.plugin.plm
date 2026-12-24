<?php

class Revision extends DbObject {

    public string $revisionTag;
    public int $partId;
    public int $statusId;

    // RoHS/REACH compliance (update0007.sql):
    // 'unknown' | 'auto_conform' | 'reviewed_conform' | 'non_conform'
    public string $rohsStatus = 'unknown';
    public string $reachStatus = 'unknown';
    public ?string $rohsComment = null;
    public ?string $reachComment = null;

    public function assign(array $fields) {
        $this->revisionTag = $fields['revision_tag'];
        $this->partId = $fields['part_id'];
        $this->statusId = $fields['status_id'];
        $this->rohsStatus = $fields['rohs_status'] ?? 'unknown';
        $this->reachStatus = $fields['reach_status'] ?? 'unknown';
        $this->rohsComment = $fields['rohs_comment'] ?? null;
        $this->reachComment = $fields['reach_comment'] ?? null;
    }

    public static function createNew(Part $part, Status $status, string $revisionTag) : self {
        return new self([
            'revision_tag' => $revisionTag,
            'part_id' => $part->pk,
            'status_id' => $status->pk
        ]);
    }

    public static function byPK(PlmDB $db, int $pk): ?static
    {
        $result = $db->querySingle("SELECT * FROM  plm_part_revision WHERE id = :pk;", [
            'pk' => $pk
        ]);

        if ($result) {
            return new Revision($result);
        }

        return null;
    }

    public static function byRevisionTag(PlmDB $db, string $revisionTag): ?self
    {

        $result = $db->querySingle("SELECT * FROM  plm_part_revision WHERE revision_tag = :revision_tag;", [
            'revision_tag' => $revisionTag
        ]);

        if ($result) {
            return new Revision($result);
        }

        return null;
    }

    /**
     * @return Revision[]
     */
    public static function entries(PlmDB $db): array
    {
        $rows = $db->fetchAll("SELECT * FROM plm_part_revision ORDER BY revision_tag ASC;");
        $res = [];
        foreach ($rows as $row) {
            $res[] = new Revision($row);
        }
        return $res;
    }

    /**
     * @return Revision[]
     */
    public static function byPartId(PlmDB $db, int $partId): ?array {

        $result = $db->fetchAll("SELECT * FROM  plm_part_revision WHERE part_id = :part_id;", [
            'part_id' => $partId
        ]);

        if ($result) {
            $res = [];
            foreach ($result as $row) {
                $res[] = new Revision($row);
            }
            return $res;
        }

        return null;
    }

    /**
     * @return Revision[]
     */
    public static function fetchAllExcept(PlmDB $db, ?array $keys): ?array
    {

        if ($keys === null || empty($keys)) {
            return static::entries($db);
        }

        // Create parameter placeholders for the IN clause
        $placeholders = implode(',', array_fill(0, count($keys), '?'));
        $query = "SELECT * FROM plm_part_revision WHERE id NOT IN ($placeholders) ORDER BY revision_tag ASC";

        $result = $db->fetchAll($query, $keys);

        if ($result) {
            $res = [];
            foreach ($result as $row) {
                $res[] = new Revision($row);
            }
            return $res;
        }

        return null;
    }

    public function isChildOf(PlmDB $db, int $parent) : bool {
        return PartItemRef::hasChild($db, $parent, $this->pk);
    }

    /**
     * @return PartItemRef[]
     */
    public function fetchChildren(PlmDB $db) : ?array {
        return PartItemRef::byParentVersionId($db, $this->pk);
    }

    /**
     * @return PartItemRef[]
     */
    public function fetchParents(PlmDB $db): ?array
    {
        return PartItemRef::byChildVersionId($db, $this->pk);
    }

    /**
     * The part this version belongs to
     */
    public function fetchPart(PlmDB $db) : Part {
        return Part::byPK($db, $this->partId);
    }

    /**
     * The part this version belongs to
     */
    public function fetchStatus(PlmDB $db): Status
    {
        return Status::byPK($db, $this->statusId);
    }

    /**
     * Update or create an object
     */
    public function save(PlmDB $db): void
    {
        // Tag convention (2026-12-24): tags must be addressable as a single
        // path segment — reject "/" on every write (create + update).
        if (str_contains($this->revisionTag, '/')) {
            throw new Exception('Revision tag must not contain "/" (path-addressing convention).');
        }

        if (empty($this->pk)) {
            // Create new part version - get a new ID and insert
            $q = "INSERT INTO plm_part_revision (revision_tag, part_id, status_id, rohs_status, reach_status, rohs_comment, reach_comment)
                  VALUES (:revision_tag, :part_id, :status_id, :rohs_status, :reach_status, :rohs_comment, :reach_comment)";

            $db->querySingle($q, [
                'revision_tag' => $this->revisionTag,
                'part_id' => $this->partId,
                'status_id' => $this->statusId,
                'rohs_status' => $this->rohsStatus,
                'reach_status' => $this->reachStatus,
                'rohs_comment' => $this->rohsComment,
                'reach_comment' => $this->reachComment
            ]);

            // Get the newly created ID and assign it to this object
            $this->pk = $db->lastInsertedId('plm_part_revision');
        } else {
            // Update existing part version
            $q = "UPDATE plm_part_revision
                  SET revision_tag = :revision_tag, part_id = :part_id, status_id = :status_id,
                      rohs_status = :rohs_status, reach_status = :reach_status,
                      rohs_comment = :rohs_comment, reach_comment = :reach_comment
                  WHERE id = :id";

            $db->querySingle($q, [
                'id' => $this->pk,
                'revision_tag' => $this->revisionTag,
                'part_id' => $this->partId,
                'status_id' => $this->statusId,
                'rohs_status' => $this->rohsStatus,
                'reach_status' => $this->reachStatus,
                'rohs_comment' => $this->rohsComment,
                'reach_comment' => $this->reachComment
            ]);
        }
    }

    /**
     * Delete the referenced object
     */
    public function delete(PlmDB $db, bool $approve): void
    {
        if (!$approve || empty($this->pk)) {
            return;
        }
        $q = "DELETE FROM plm_part_revision WHERE id = :id";
        $db->querySingle($q, ['id' => $this->pk]);
    }
}

?>