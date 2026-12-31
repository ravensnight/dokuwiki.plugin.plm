<?php

/**
 * Per-revision logo management.
 *
 * Mirrors PlmMgrDocuments, specialised to a single image per revision:
 * re-uploading replaces the stored file (revision_id is UNIQUE), the
 * download route serves the bytes inline so they render in an <img>,
 * and only image files are accepted. Files live under the DokuWiki
 * media folder (<media>/plm/logos/revision/<revisionId>/); only
 * metadata + the relative media path are stored.
 */
class PlmMgrRevisionLogo extends PlmMgrBase {

    /** @var int Fallback max upload size in bytes when PHP's limits cannot be read. */
    private const DEFAULT_MAX_SIZE = 5 * 1024 * 1024; // 5 MB

    /** Characters allowed in the stored on-disk extension (a-z, 0-9). */
    private const STORED_EXT_PATTERN = '/[^a-z0-9]/';

    /** Path prefix (relative to the media base): logos/revision/<revisionId>/<name>. */
    private const STORED_ROOT = 'logos/revision';

    /** MIME type by extension for the stored image. */
    private const TYPE_MIME_BY_EXT = [
        'png'  => 'image/png',
        'jpg'  => 'image/jpeg',
        'jpeg' => 'image/jpeg',
        'gif'  => 'image/gif',
        'webp' => 'image/webp',
        'svg'  => 'image/svg+xml',
        'bmp'  => 'image/bmp',
    ];

    /**
     * The (single) logo for a revision, or null when none is attached.
     * The revision id arrives as $params['revisionId'].
     */
    #[Override]
    public function getData(array $params): ?array
    {
        $revisionId = $params['revisionId'] ?? $params['id'] ?? null;
        if ($revisionId === null) {
            throw new Exception('Revision id is required.');
        }
        $revisionId = (int) $revisionId;

        $db = PlmDB::get();
        $logo = RevisionLogo::byRevisionId($db, $revisionId);
        return $logo === null ? null : $this->transform($logo);
    }

    /**
     * Upload / replace the logo for a revision. Reads the file from
     * $_FILES['file'] (multipart), stores it under the media dir and
     * upserts the plm_revision_logo row.
     */
    #[Override]
    public function create(array $inputData): array
    {
        $revisionId = $inputData['revisionId'] ?? null;
        if ($revisionId === null) {
            throw new Exception('Revision id is required.');
        }
        $revisionId = (int) $revisionId;

        $db = PlmDB::get();
        $revision = Revision::byPK($db, $revisionId);
        if ($revision === null) {
            throw new Exception('Revision not found: ' . $revisionId);
        }

        $file = $_FILES['file'] ?? null;
        if ($file === null || !isset($file['tmp_name'])) {
            throw new Exception('No file uploaded.');
        }

        if (($file['error'] ?? UPLOAD_ERR_OK) !== UPLOAD_ERR_OK) {
            error_log('PLM logo upload: PHP upload error ' . $file['error']);
            throw new Exception($this->uploadErrorMessage($file['error']));
        }

        if (!is_uploaded_file($file['tmp_name'])) {
            throw new Exception('Invalid uploaded file.');
        }

        $originalName = trim($file['name'] ?? '');
        if ($originalName === '' || $originalName === '.' || $originalName === '..') {
            throw new Exception('File name is empty.');
        }

        $size = (int) ($file['size'] ?? 0);
        if ($size <= 0) {
            throw new Exception('File is empty.');
        }

        $maxSize = $this->maxUploadSize();
        if ($size > $maxSize) {
            throw new Exception('File exceeds the maximum size of ' . $this->formatSize($maxSize) . '.');
        }

        // Logos must be images. The extension drives the stored name and is
        // also the source of truth for the Content-Type; a disallowed type is
        // rejected so a non-image can never become a revision logo.
        $ext = strtolower(pathinfo($originalName, PATHINFO_EXTENSION));
        if (!isset(self::TYPE_MIME_BY_EXT[$ext])) {
            throw new Exception('Only image files are allowed (png, jpg, jpeg, gif, webp, svg, bmp).');
        }
        $mime = self::TYPE_MIME_BY_EXT[$ext];

        // Stored path: logos/revision/<revisionId>/<random-hex>.<ext>. The
        // on-disk name is a random id so concurrent re-uploads never collide;
        // the original name is kept in file_name for display / download.
        $storedName = bin2hex(random_bytes(16)) . '.' . $ext;
        $relativePath = self::STORED_ROOT . '/' . $revisionId . '/' . $storedName;
        $revDir = $this->revisionDir($revisionId);
        if ($revDir === null) {
            error_log('PLM logo upload: could not create directory for revision ' . $revisionId);
            throw new Exception('Storage area is not writable.');
        }
        $absolutePath = $revDir . '/' . $storedName;

        if (!move_uploaded_file($file['tmp_name'], $absolutePath)) {
            error_log('PLM logo upload: move_uploaded_file failed to ' . $absolutePath);
            throw new Exception('Failed to store the uploaded file.');
        }

        // Replace-on-reupload: a logo row already exists for this revision
        // (the UNIQUE constraint), so delete the old file + row before
        // inserting the new one.
        $existing = RevisionLogo::byRevisionId($db, $revisionId);
        if ($existing !== null) {
            $oldAbs = $this->resolve($existing->mediaPath);
            if ($oldAbs !== null && is_file($oldAbs)) {
                @unlink($oldAbs);
            }
            $existing->delete($db, true);
        }

        $logo = RevisionLogo::createNew(
            $revisionId,
            $relativePath,
            $originalName,
            $mime,
            $size,
            $this->currentUser(),
            date('c')
        );
        $logo->save($db);

        return $this->transform($logo);
    }

    /**
     * Remove the logo of a revision if one exists: stored file + DB row.
     *
     * Called by the part/revision delete cascade (plan
     * 2026-12-31-plm-delete-cascade): SQLite FK enforcement is off, so the
     * delete path has to clean up itself. Best effort — a missing file
     * never aborts the cascade.
     */
    public function deleteForRevision(int $revisionId): void
    {
        $db = PlmDB::get();
        $logo = RevisionLogo::byRevisionId($db, $revisionId);
        if ($logo === null) {
            return;
        }

        $abs = $this->resolve($logo->mediaPath);
        if ($abs !== null && is_file($abs)) {
            @unlink($abs);
        }

        $logo->delete($db, true);

        // Best effort: drop the (now empty) per-revision directory.
        $dir = $this->dataDir() . '/' . self::STORED_ROOT . '/' . $revisionId;
        if (is_dir($dir)) {
            @rmdir($dir);
        }
    }

    /**
     * Remove the logo for a revision: stored file + DB row.
     */
    #[Override]
    public function delete(array $inputData): void
    {
        $revisionId = $inputData['revisionId'] ?? $inputData['id'] ?? null;
        if ($revisionId === null) {
            throw new Exception('Revision id is required.');
        }
        $revisionId = (int) $revisionId;

        $db = PlmDB::get();
        $logo = RevisionLogo::byRevisionId($db, $revisionId);
        if ($logo === null) {
            throw new Exception('No logo is attached to revision ' . $revisionId);
        }

        $abs = $this->resolve($logo->mediaPath);
        if ($abs !== null && is_file($abs)) {
            @unlink($abs);
        }

        $logo->delete($db, true);
    }

    /**
     * Streamable content for the stored logo, served inline so it can
     * render in an <img>.
     * @return array{headers: array<string,string>, body: string}
     */
    public function download(int $revisionId): array
    {
        $db = PlmDB::get();
        $logo = RevisionLogo::byRevisionId($db, $revisionId);
        if ($logo === null) {
            throw new Exception('No logo is attached to revision ' . $revisionId);
        }

        $abs = $this->resolve($logo->mediaPath);
        if ($abs === null || !is_file($abs)) {
            error_log('PLM logo download: file missing for revision ' . $revisionId);
            throw new Exception('Logo file is missing.');
        }

        $safeName = $this->safeFilename($logo->fileName());
        $contentType = $logo->mimeType
            ?? (self::TYPE_MIME_BY_EXT[strtolower(pathinfo($logo->fileName(), PATHINFO_EXTENSION))] ?? 'image/png');
        $headers = [
            'Content-Type' => $contentType,
            'Content-Disposition' => 'inline; filename="' . $safeName . '"',
            'Content-Length' => (string) filesize($abs),
        ];

        return ['headers' => $headers, 'body' => file_get_contents($abs)];
    }

    /**
     * Transform a RevisionLogo to a safe web representation.
     * Never expose the on-disk path.
     */
    private function transform(RevisionLogo $d): array
    {
        return [
            'id' => $d->pk,
            'revisionId' => $d->revisionId,
            'fileName' => $d->fileName(),
            'mimeType' => $d->mimeType,
            'size' => $d->size,
            'created' => $d->createdAt,
            'uploadedBy' => $d->uploadedBy,
            'url' => "/doku.php?plm=/api/v1/logo/{$d->revisionId}/download"
        ];
    }

    /**
     * Translate the PHP UPLOAD_ERR_* codes into an actionable message.
     */
    private function uploadErrorMessage(int $code): string
    {
        return match ($code) {
            UPLOAD_ERR_INI_SIZE, UPLOAD_ERR_FORM_SIZE =>
                'File exceeds the maximum size of ' . $this->formatSize($this->maxUploadSize())
                . ' — please reduce the file size and try again.',
            UPLOAD_ERR_PARTIAL =>
                'The file could only be uploaded partially — please try uploading it again.',
            UPLOAD_ERR_NO_FILE =>
                'No file was received — please choose a file before submitting.',
            UPLOAD_ERR_NO_TMP_DIR, UPLOAD_ERR_CANT_WRITE =>
                'The server could not save the uploaded file — please try again, and contact support if the problem persists.',
            default =>
                'The file could not be uploaded (error code ' . $code . ') — please try again.',
        };
    }

    /**
     * Absolute, traversal-guarded path for a relative media path.
     * Returns null if the resolved path escapes the data dir.
     */
    private function resolve(string $relativePath): ?string
    {
        $dataDir = $this->dataDir();
        $abs = realpath($dataDir . '/' . $relativePath);
        $base = realpath($dataDir);

        if ($abs === false || $base === false) {
            return null;
        }
        if (!str_starts_with($abs, $base . DIRECTORY_SEPARATOR) && $abs !== $base) {
            return null;
        }
        return $abs;
    }

    /**
     * Base directory for stored logos: <wiki>/data/media/plm.
     */
    private function dataDir(): string
    {
        global $conf;
        $dir = fullpath($conf['mediadir'] . '/plm');
        if (!is_dir($dir)) {
            mkdir($dir, 0750, true);
        }
        return $dir;
    }

    /**
     * Per-revision sub-directory for stored logos (created on demand).
     * Returns null if it cannot be created, so callers can abort cleanly.
     */
    private function revisionDir(int $revisionId): ?string
    {
        $dir = $this->dataDir() . '/' . self::STORED_ROOT . '/' . $revisionId;
        if (!is_dir($dir) && !mkdir($dir, 0755, true) && !is_dir($dir)) {
            return null;
        }
        return $dir;
    }

    /**
     * Maximum allowed upload size in bytes, derived from the active PHP limits.
     */
    private function maxUploadSize(): int
    {
        $uploadMax = self::parseSize(ini_get('upload_max_filesize'));
        $postMax = self::parseSize(ini_get('post_max_size'));

        $candidates = array_filter([$uploadMax, $postMax, self::DEFAULT_MAX_SIZE]);
        return min($candidates);
    }

    /**
     * Convert a PHP size directive (e.g. "8M", "0") to bytes.
     * Returns null when missing/invalid; 0 when unlimited.
     */
    private static function parseSize(string $value): ?int
    {
        $value = trim($value);
        if ($value === '') {
            return null;
        }

        $units = ['b' => 1, 'k' => 1024, 'm' => 1024 * 1024, 'g' => 1024 * 1024 * 1024];
        $multiplier = 1;
        $last = strtolower($value[strlen($value) - 1]);
        if (isset($units[$last])) {
            $multiplier = $units[$last];
            $value = rtrim($value, $value[strlen($value) - 1]);
        }

        if (!ctype_digit($value)) {
            return null;
        }

        return (int) $value * $multiplier;
    }

    /**
     * Human-readable size for error messages (e.g. "2 MB").
     */
    private static function formatSize(int $bytes): string
    {
        if ($bytes < 1024) {
            return $bytes . ' B';
        }
        if ($bytes < 1024 * 1024) {
            return round($bytes / 1024, 1) . ' KB';
        }
        return round($bytes / (1024 * 1024), 1) . ' MB';
    }

    /**
     * A safe ASCII file name for the Content-Disposition header.
     */
    private function safeFilename(string $name): string
    {
        $name = preg_replace('/[^\x20-\x7e]/', '_', $name);
        $name = str_replace('"', '', $name);
        return $name === '' ? 'logo' : $name;
    }

    /**
     * Current DokuWiki user (for the uploaded_by column).
     */
    private function currentUser(): ?string
    {
        global $INPUT;
        $user = $INPUT->server->str('REMOTE_USER');
        return $user === '' ? null : $user;
    }
}
