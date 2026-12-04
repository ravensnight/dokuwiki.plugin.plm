<?php

class Document extends DbObject {

    public int $revisionId;
    public string $mediaPath;
    public ?string $fileName;
    public ?string $mimeType;
    public ?int $size;
    public ?string $uploadedBy;
    public ?string $createdAt;
    public ?int $categoryId = null;

    public function assign(array $fields) {
        $this->revisionId = $fields['revision_id'];
        $this->mediaPath = $fields['media_path'];
        $this->fileName = $fields['file_name'] ?? null;
        $this->mimeType = $fields['mime_type'];
        $this->size = $fields['size'];
        $this->uploadedBy = $fields['uploaded_by'];
        $this->createdAt = $fields['created_at'];
        $this->categoryId = $fields['category_id'] ?? null;
    }

    public static function createNew(int $revisionId, string $mediaPath, ?string $fileName, ?string $mimeType, int $size, ?string $uploadedBy, string $createdAt, ?int $categoryId = null): self {
        return new self([
            'revision_id' => $revisionId,
            'media_path' => $mediaPath,
            'file_name' => $fileName,
            'mime_type' => $mimeType,
            'size' => $size,
            'uploaded_by' => $uploadedBy,
            'created_at' => $createdAt,
            'category_id' => $categoryId
        ]);
    }

    public static function byPK(PlmDB $db, int $pk): ?static {
        $result = $db->querySingle("SELECT * FROM plm_documents WHERE id = :pk;", [
            'pk' => $pk
        ]);

        if ($result) {
            return new self($result);
        }

        return null;
    }

    /**
     * @return Document[]
     */
    public static function byRevisionId(PlmDB $db, int $revisionId): array {
        $result = $db->fetchAll("SELECT * FROM plm_documents WHERE revision_id = :revision_id ORDER BY created_at DESC, id DESC;", [
            'revision_id' => $revisionId
        ]);

        $res = [];
        foreach ($result as $row) {
            $res[] = new self($row);
        }
        return $res;
    }

    /**
     * @return Document[]
     */
    public static function entries(PlmDB $db): array {
        $rows = $db->fetchAll("SELECT * FROM plm_documents ORDER BY id ASC;");
        $items = [];
        foreach ($rows as $row) {
            $items[] = new self($row);
        }
        return $items;
    }

    /**
     * The original upload file name.
     * Prefers the stored file_name column; falls back to the basename of the
     * media path for legacy rows created before the column existed.
     */
    public function fileName(): string {
        if (!empty($this->fileName)) {
            return $this->fileName;
        }
        return basename($this->mediaPath);
    }

    /**
     * Update or create an object
     */
    public function save(PlmDB $db): void {
        if (empty($this->pk)) {
            $q = "INSERT INTO plm_documents (revision_id, media_path, file_name, mime_type, size, uploaded_by, created_at, category_id)
                  VALUES (:revision_id, :media_path, :file_name, :mime_type, :size, :uploaded_by, :created_at, :category_id)";
            $db->querySingle($q, [
                'revision_id' => $this->revisionId,
                'media_path' => $this->mediaPath,
                'file_name' => $this->fileName,
                'mime_type' => $this->mimeType,
                'size' => $this->size,
                'uploaded_by' => $this->uploadedBy,
                'created_at' => $this->createdAt,
                'category_id' => $this->categoryId
            ]);
            $this->pk = $db->lastInsertedId('plm_documents');
        } else {
            $q = "UPDATE plm_documents
                  SET media_path = :media_path, file_name = :file_name, mime_type = :mime_type, size = :size, uploaded_by = :uploaded_by, created_at = :created_at, category_id = :category_id
                  WHERE id = :id";
            $db->querySingle($q, [
                'id' => $this->pk,
                'media_path' => $this->mediaPath,
                'file_name' => $this->fileName,
                'mime_type' => $this->mimeType,
                'size' => $this->size,
                'uploaded_by' => $this->uploadedBy,
                'created_at' => $this->createdAt,
                'category_id' => $this->categoryId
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
        $q = "DELETE FROM plm_documents WHERE id = :id";
        $db->querySingle($q, ['id' => $this->pk]);
    }
}
