<?php

class PlmMgrDocuments extends PlmMgrBase {

    /** @var int Fallback max upload size in bytes, used when PHP's limits cannot be determined. */
    private const DEFAULT_MAX_SIZE = 20 * 1024 * 1024; // 20 MB

    /** @var string[] Allowed file extensions (lowercase, no dot). */
    private const ALLOWED_EXTENSIONS = [
        'pdf', 'doc', 'docx', 'xls', 'xlsx', 'txt', 'png', 'jpg', 'jpeg', 'gif', 'zip', 'rar'
    ];

    /**
     * List documents for a revision.
     * The revision id arrives as $params['revisionId'] (set by the API) or $params['id'].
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
        $docs = Document::byRevisionId($db, $revisionId);

        $result = [];
        foreach ($docs as $d) {
            $result[] = $this->transform($d);
        }
        return $result;
    }

    /**
     * Upload path. Reads the uploaded file from $_FILES['file'] (multipart/form-data),
     * stores it on disk under the plugin data dir, and records a plm_documents row.
     */
    #[Override]
    public function create(array $inputData): array
    {
        $revisionId = $inputData['revisionId'] ?? null;
        if ($revisionId === null) {
            throw new Exception('Revision id is required.');
        }
        $revisionId = (int) $revisionId;

        // Target revision must exist.
        $db = PlmDB::get();
        $revision = Revision::byPK($db, $revisionId);
        if ($revision === null) {
            throw new Exception('Revision not found: ' . $revisionId);
        }

        // Locate the uploaded file.
        $file = $_FILES['file'] ?? null;
        if ($file === null || !isset($file['tmp_name'])) {
            throw new Exception('No file uploaded.');
        }

        if (($file['error'] ?? UPLOAD_ERR_OK) !== UPLOAD_ERR_OK) {
            error_log('PLM document upload: PHP upload error ' . $file['error']);
            throw new Exception('File could not be uploaded.');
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

        // Validate extension + MIME against the whitelist.
        $ext = strtolower(pathinfo($originalName, PATHINFO_EXTENSION));
        if (!in_array($ext, self::ALLOWED_EXTENSIONS, true)) {
            throw new Exception('File type is not allowed.');
        }

        $mime = $file['type'] ?? '';
        if ($mime === '' || !$this->mimeMatchesExt($mime, $ext)) {
            throw new Exception('File type is not allowed.');
        }

        // Build a safe relative stored path: <revisionId>/<random-hex>.<ext>
        $storedName = bin2hex(random_bytes(16)) . '.' . $ext;
        $relativePath = $revisionId . '/' . $storedName;
        $revDir = $this->revisionDir($revisionId);
        if ($revDir === null) {
            error_log('PLM document upload: could not create directory for revision ' . $revisionId);
            throw new Exception('Storage area is not writable.');
        }
        $absolutePath = $revDir . '/' . $storedName;

        if (!move_uploaded_file($file['tmp_name'], $absolutePath)) {
            error_log('PLM document upload: move_uploaded_file failed to ' . $absolutePath);
            throw new Exception('Failed to store the uploaded file.');
        }

        $doc = Document::createNew(
            $revisionId,
            $relativePath,
            $originalName,
            $mime,
            $size,
            $this->currentUser(),
            date('c')
        );
        $doc->save($db);

        return $this->transform($doc);
    }

    /**
     * Remove a document: DB row + stored file.
     */
    #[Override]
    public function delete(array $inputData): void
    {
        $id = $inputData['id'] ?? null;
        if ($id === null) {
            throw new Exception('Document id is required.');
        }
        $id = (int) $id;

        $db = PlmDB::get();
        $doc = Document::byPK($db, $id);
        if ($doc === null) {
            throw new Exception('Document not found: ' . $id);
        }

        // Remove the stored file (best effort) before the DB row.
        $abs = $this->resolve($doc->mediaPath);
        if ($abs !== null && is_file($abs)) {
            @unlink($abs);
        }

        $doc->delete($db, true);
    }

    /**
     * Streamable content for a stored document.
     * @return array{headers: array<string,string>, body: string} | null
     */
    public function download(int $docId): ?array
    {
        $db = PlmDB::get();
        $doc = Document::byPK($db, $docId);
        if ($doc === null) {
            throw new Exception('Document not found: ' . $docId);
        }

        $abs = $this->resolve($doc->mediaPath);
        if ($abs === null || !is_file($abs)) {
            error_log('PLM document download: file missing for id ' . $docId);
            throw new Exception('Document file is missing.');
        }

        $safeName = $this->safeFilename($doc->fileName());
        $headers = [
            'Content-Type' => $doc->mimeType ?: 'application/octet-stream',
            'Content-Disposition' => 'attachment; filename="' . $safeName . '"',
            'Content-Length' => (string) filesize($abs),
        ];

        return ['headers' => $headers, 'body' => file_get_contents($abs)];
    }

    /**
     * Transform a Document to a safe web representation.
     * Never expose the on-disk path.
     */
    private function transform(Document $d): array
    {
        return [
            'id' => $d->pk,
            'revisionId' => $d->revisionId,
            'fileName' => $d->fileName(),
            'mimeType' => $d->mimeType,
            'size' => $d->size,
            'created' => $d->createdAt,
            'uploadedBy' => $d->uploadedBy,
            'url' => "/doku.php?plm=/api/v1/documents/{$d->revisionId}/{$d->pk}/download"
        ];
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
     * Plugin data directory for stored documents (created on demand).
     */
    private function dataDir(): string
    {
        $dir = DOKU_PLUGIN . 'plm/data/documents';
        if (!is_dir($dir)) {
            mkdir($dir, 0750, true);
        }
        return $dir;
    }

    /**
     * Per-revision sub-directory for stored documents (created on demand).
     * Returns null if it cannot be created, so callers can abort cleanly.
     */
    private function revisionDir(int $revisionId): ?string
    {
        $dir = $this->dataDir() . '/' . $revisionId;
        if (!is_dir($dir) && !mkdir($dir, 0750, true) && !is_dir($dir)) {
            return null;
        }
        return $dir;
    }

    /**
     * Maximum allowed upload size in bytes, derived from the active PHP limits
     * (upload_max_filesize and post_max_size) so the app never advertises a cap
     * the server would silently reject. Falls back to DEFAULT_MAX_SIZE when the
     * values cannot be determined or are unlimited.
     */
    private function maxUploadSize(): int
    {
        $uploadMax = self::parseSize(ini_get('upload_max_filesize'));
        $postMax = self::parseSize(ini_get('post_max_size'));

        // The effective cap is the smallest finite limit.
        $candidates = array_filter([$uploadMax, $postMax, self::DEFAULT_MAX_SIZE]);
        return min($candidates);
    }

    /**
     * Convert a PHP size directive (e.g. "8M", "512K", "0", "1048576") to bytes.
     * Returns null when the value is missing/invalid, or 0 when unlimited.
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

        $bytes = (int) $value * $multiplier;
        // PHP uses 0 to mean "unlimited".
        return $bytes;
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
     * Loose MIME/extension compatibility check so a client can't easily
     * pass a mismatched type. Falls back to extension-only on mismatch.
     */
    private function mimeMatchesExt(string $mime, string $ext): bool
    {
        $mime = strtolower(trim($mime));
        $map = [
            'pdf' => ['application/pdf'],
            'doc' => ['application/msword'],
            'docx' => ['application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
            'xls' => ['application/vnd.ms-excel'],
            'xlsx' => ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
            'txt' => ['text/plain', 'text/plain; charset=utf-8'],
            'png' => ['image/png'],
            'jpg' => ['image/jpeg'],
            'jpeg' => ['image/jpeg'],
            'gif' => ['image/gif'],
            'zip' => ['application/zip', 'application/x-zip-compressed'],
            'rar' => ['application/x-rar-compressed', 'application/vnd.rar', 'application/rar']
        ];

        if (!isset($map[$ext])) {
            return false;
        }
        return in_array($mime, $map[$ext], true);
    }

    /**
     * A safe ASCII file name for the Content-Disposition header.
     */
    private function safeFilename(string $name): string
    {
        $name = preg_replace('/[^\x20-\x7e]/', '_', $name);
        $name = str_replace('"', '', $name);
        return $name === '' ? 'download' : $name;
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
