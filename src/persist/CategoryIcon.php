<?php

/**
 * A single icon image attached to a part category.
 *
 * One row per category (plm_category_icon.category_id is UNIQUE,
 * ON DELETE CASCADE): re-uploading an icon replaces the stored file
 * and updates the row. Only metadata and the relative media path are
 * stored; the file bytes live under the DokuWiki media folder.
 */
class CategoryIcon extends DbObject {

    public int $categoryId;
    public string $mediaPath;
    public ?string $fileName;
    public ?string $mimeType;
    public ?int $size;
    public ?string $uploadedBy;
    public ?string $createdAt;

    public function assign(array $fields) {
        $this->categoryId = $fields['category_id'];
        $this->mediaPath = $fields['media_path'];
        $this->fileName = $fields['file_name'] ?? null;
        $this->mimeType = $fields['mime_type'] ?? null;
        $this->size = $fields['size'] ?? null;
        $this->uploadedBy = $fields['uploaded_by'] ?? null;
        $this->createdAt = $fields['created_at'] ?? null;
    }

    public static function createNew(int $categoryId, string $mediaPath, ?string $fileName, ?string $mimeType, int $size, ?string $uploadedBy, string $createdAt): self {
        return new self([
            'category_id' => $categoryId,
            'media_path' => $mediaPath,
            'file_name' => $fileName,
            'mime_type' => $mimeType,
            'size' => $size,
            'uploaded_by' => $uploadedBy,
            'created_at' => $createdAt
        ]);
    }

    public static function byPK(PlmDB $db, int $pk): ?static {
        $result = $db->querySingle("SELECT * FROM plm_category_icon WHERE id = :pk;", [
            'pk' => $pk
        ]);

        if ($result) {
            return new self($result);
        }

        return null;
    }

    /**
     * The (single) icon for a category, or null when none is attached.
     */
    public static function byCategoryId(PlmDB $db, int $categoryId): ?self {
        $result = $db->querySingle("SELECT * FROM plm_category_icon WHERE category_id = :category_id;", [
            'category_id' => $categoryId
        ]);

        if ($result) {
            return new self($result);
        }

        return null;
    }

    /**
     * The original upload file name; falls back to the on-disk name.
     */
    public function fileName(): string {
        if (!empty($this->fileName)) {
            return $this->fileName;
        }
        return basename($this->mediaPath);
    }

    /**
     * Update or create an object.
     */
    public function save(PlmDB $db): void {
        if (empty($this->pk)) {
            $q = "INSERT INTO plm_category_icon (category_id, media_path, file_name, mime_type, size, uploaded_by, created_at)
                  VALUES (:category_id, :media_path, :file_name, :mime_type, :size, :uploaded_by, :created_at)";
            $db->querySingle($q, [
                'category_id' => $this->categoryId,
                'media_path' => $this->mediaPath,
                'file_name' => $this->fileName,
                'mime_type' => $this->mimeType,
                'size' => $this->size,
                'uploaded_by' => $this->uploadedBy,
                'created_at' => $this->createdAt
            ]);
            $this->pk = $db->lastInsertedId('plm_category_icon');
        } else {
            $q = "UPDATE plm_category_icon
                  SET media_path = :media_path, file_name = :file_name, mime_type = :mime_type, size = :size, uploaded_by = :uploaded_by, created_at = :created_at
                  WHERE id = :id";
            $db->querySingle($q, [
                'id' => $this->pk,
                'media_path' => $this->mediaPath,
                'file_name' => $this->fileName,
                'mime_type' => $this->mimeType,
                'size' => $this->size,
                'uploaded_by' => $this->uploadedBy,
                'created_at' => $this->createdAt
            ]);
        }
    }

    /**
     * Delete the referenced object.
     */
    public function delete(PlmDB $db, bool $approve): void {
        if (!$approve || empty($this->pk)) {
            return;
        }
        $q = "DELETE FROM plm_category_icon WHERE id = :id";
        $db->querySingle($q, ['id' => $this->pk]);
    }
}
