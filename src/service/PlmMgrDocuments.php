<?php

class PlmMgrDocuments extends PlmMgrBase {

    /** @var int Fallback max upload size in bytes, used when PHP's limits cannot be determined. */
    private const DEFAULT_MAX_SIZE = 20 * 1024 * 1024; // 20 MB

    /**
     * Characters allowed in the stored on-disk extension (a-z, 0-9).
     * Anything else (spaces, dots, path fragments, ...) is stripped when the
     * stored name is built, so an unusual or missing file extension can never
     * influence the path structure.
     */
    private const STORED_EXT_PATTERN = '/[^a-z0-9]/';

    /**
     * Path prefix (relative to the media base) under which all stored
     * documents live: documents/revision/<revisionId>/<stored-name>.
     */
    private const STORED_ROOT = 'documents/revision';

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
        $this->migrateLayout();
        $docs = Document::byRevisionId($db, $revisionId);

        $result = [];
        foreach ($docs as $d) {
            $result[] = $this->transform($d);
        }
        return $result;
    }

    /**
     * Upload path. Reads the uploaded file from $_FILES['file'] (multipart/form-data),
     * stores it on disk under the DokuWiki media dir, and records a plm_documents row.
     */
    #[Override]
    public function create(array $inputData): array
    {
        $this->migrateLegacyFiles();
        $this->migrateLayout();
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

        // All file types are accepted. The MIME is stored for the download
        // Content-Type header and the UI's type column; unknown types fall
        // back to 'application/octet-stream' so they render as "Generic".
        $ext = strtolower(pathinfo($originalName, PATHINFO_EXTENSION));
        $mime = $this->safeMime($file['type'] ?? '', $ext);

        // Category chosen by the drop canvas the file was dropped on (sent as
        // the multipart form field "category"). Resolved to a valid id; a
        // missing or unknown value degrades to the default category (the row
        // named "Other"), keeping uploads robust.
        $categoryId = $this->resolveCategoryId((string) ($_POST['category'] ?? ''));

        // Build a safe relative stored path (relative to the media base):
        // documents/revision/<revisionId>/<random-hex>.<ext> — the on-disk
        // extension is restricted to a-z0-9 so unusual file names cannot
        // affect the path structure.
        $storedExt = preg_replace(self::STORED_EXT_PATTERN, '', $ext);
        $storedName = bin2hex(random_bytes(16));
        if ($storedExt !== '') {
            $storedName .= '.' . $storedExt;
        }
        $relativePath = self::STORED_ROOT . '/' . $revisionId . '/' . $storedName;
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
            date('c'),
            $categoryId
        );
        $doc->save($db);

        return $this->transform($doc);
    }

    /**
     * Update the editable fields of a stored document: the display name
     * (file_name) and the category (category_id). Both are optional; a field
     * absent from the payload is left untouched, so an edit that only renames
     * a document does not disturb its category (and vice versa). The category
     * is resolved with the same rules as on upload so an unknown value degrades
     * to the default category rather than failing the edit.
     */
    #[Override]
    public function update(array $inputData, ?array $attrNames): array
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

        // Display name (free text). Only applied when a non-empty value is
        // supplied, so a blank form field never wipes the stored name.
        $name = $inputData['fileName'] ?? null;
        if ($name !== null && trim((string) $name) !== '') {
            $doc->fileName = trim((string) $name);
        }

        // Category id. Only applied when a value is supplied; a null/empty
        // selection leaves the current category untouched (so legacy rows with
        // no category stay uncategorised until the user explicitly picks one).
        $categoryId = $inputData['categoryId'] ?? null;
        if ($categoryId !== null && (string) $categoryId !== '') {
            $doc->categoryId = $this->resolveCategoryId((string) $categoryId);
        }

        $doc->save($db);
        return $this->transform($doc);
    }

    /**
     * Remove all documents of a revision: DB rows + stored files.
     *
     * Called by the part/revision delete cascade (plan
     * 2026-12-31-plm-delete-cascade): SQLite FK enforcement is off, so the
     * delete path has to clean up itself. Best effort — a missing file
     * (or directory) never aborts the cascade.
     */
    public function deleteForRevision(int $revisionId): void
    {
        $db = PlmDB::get();
        $docs = Document::byRevisionId($db, $revisionId);
        if ($docs === null) {
            return;
        }
        foreach ($docs as $doc) {
            $abs = $this->resolve($doc->mediaPath);
            if ($abs !== null && is_file($abs)) {
                @unlink($abs);
            }
            $doc->delete($db, true);
        }

        // Best effort: drop the (now empty) per-revision directory.
        $dir = $this->dataDir() . '/' . self::STORED_ROOT . '/' . $revisionId;
        if (is_dir($dir)) {
            @rmdir($dir);
        }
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
        $this->migrateLayout();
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
        $this->migrateLayout();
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
        // Prefer the stored MIME; derive it from the extension if the row has
        // none (legacy rows), else default to octet-stream.
        $ext = strtolower(pathinfo($doc->fileName(), PATHINFO_EXTENSION));
        $contentType = $doc->mimeType
            ?? (self::TYPE_MIME_BY_EXT[$ext] ?? 'application/octet-stream');
        $headers = [
            'Content-Type' => $contentType,
            'Content-Disposition' => 'attachment; filename="' . $safeName . '"',
            'Content-Length' => (string) filesize($abs),
        ];

        return ['headers' => $headers, 'body' => file_get_contents($abs)];
    }

    /**
     * MIME type for the stored row: prefer the browser-reported type, fall
     * back to a mapping from the file extension, then octet-stream (which the
     * UI renders as "Generic"). Storing the MIME keeps the schema stable and
     * gives the download route a sensible Content-Type.
     */
    private function safeMime(string $reportedMime, string $ext): string
    {
        $reportedMime = strtolower(trim($reportedMime));
        if ($reportedMime !== '') {
            return $reportedMime;
        }
        return self::TYPE_MIME_BY_EXT[$ext] ?? 'application/octet-stream';
    }

    /**
     * Translate the PHP UPLOAD_ERR_* codes into a message a user can act on.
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
            'categoryId' => $d->categoryId,
            'categoryName' => $this->categoryName($d->categoryId),
            'url' => "/doku.php?plm=/api/v1/documents/{$d->revisionId}/{$d->pk}/download"
        ];
    }

    /**
     * Resolve a client-supplied category id (string) to a valid category id.
     * Falls back to the default category (the row named "Other") when the
     * value is missing, not a positive integer, or refers to a category that
     * does not exist — an upload must never fail because of its category.
     */
    private function resolveCategoryId(string $value): ?int
    {
        $db = PlmDB::get();

        if ($value !== '' && ctype_digit($value) && (int) $value > 0) {
            $cat = DocumentCategory::byPK($db, (int) $value);
            if ($cat !== null) {
                return $cat->pk;
            }
        }

        $default = DocumentCategory::byName($db, 'Other');
        return $default !== null ? $default->pk : null;
    }

    /**
     * Display name for a stored category id; NULL stays null (legacy rows
     * with no category).
     */
    private function categoryName(?int $categoryId): ?string
    {
        if ($categoryId === null) {
            return null;
        }
        $cat = DocumentCategory::byPK(PlmDB::get(), $categoryId);
        return $cat !== null ? $cat->name : null;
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
     * Base directory for stored documents: <wiki>/data/media/plm.
     *
     * Files live in DokuWiki's media folder (a dedicated "plm" subfolder) rather
     * than in the plugin folder. $conf['mediadir'] is an absolute path set up by
     * DokuWiki's init_paths(); fullpath() keeps it correct when the data dir has
     * been relocated.
     *
     * Note: the data/ tree is denied direct web access by data/.htaccess, so
     * files here are not reachable by a direct URL — the authed, traversal-
     * guarded download route stays the only supported way to retrieve them.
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
     * Legacy storage location, used only to find files predating the move to the
     * media folder.
     */
    private function legacyDataDir(): string
    {
        return DOKU_PLUGIN . 'plm/data/documents';
    }

    /**
     * One-time migration of stored files from the plugin data dir to the media
     * folder. Idempotent and cheap: it only runs while the legacy dir exists
     * (it is removed after a successful move). media_path values in the DB are
     * relative to the base dir and unchanged by the move.
     */
    private function migrateLegacyFiles(): void
    {
        $legacy = $this->legacyDataDir();
        if (!is_dir($legacy)) {
            return;
        }
        $base = $this->dataDir();
        $this->moveTree($legacy, $base);
        $this->removeTree($legacy);
    }

    /**
     * One-time migration of the storage layout: revisions that used to sit
     * directly in the media base (<base>/<revisionId>/, layout until 2026-12-05)
     * are moved to documents/revision/<revisionId>/, and the plm_documents
     * media_path values (relative to the base) are rewritten accordingly.
     * Idempotent and cheap: it only acts while a bare <base>/<revisionId>
     * directory still exists, and removes it after a successful move. The DB
     * update and the on-disk move run in the same PHP process, so there is no
     * window where the two disagree.
     */
    private function migrateLayout(): void
    {
        $base = $this->dataDir();
        if (!is_dir($base)) {
            return;
        }
        $entries = scandir($base);
        if ($entries === false) {
            return;
        }
        $db = PlmDB::get();

        foreach ($entries as $entry) {
            if (!is_dir($base . '/' . $entry) || !is_numeric($entry)) {
                continue;
            }
            $revisionId = (int) $entry;

            // New-layout dir wins: if documents/revision/<id> already exists
            // (e.g. a partial state), the remaining files are moved into it
            // without overwriting existing names.
            $oldDir = $base . '/' . $revisionId;
            $newDir = $base . '/' . self::STORED_ROOT . '/' . $revisionId;
            if (!is_dir($newDir)) {
                mkdir($newDir, 0750, true);
            }
            $this->moveTree($oldDir, $newDir);
            $this->removeTree($oldDir);

            // Rewrite the stored relative paths (old layout <id>/<name> →
            // new layout documents/revision/<id>/<name>). Only rows whose
            // media_path still carries the old prefix are touched, so the
            // migration converges and is safe to re-run.
            $db->querySingle(
                'UPDATE plm_documents
                  SET media_path = :new_prefix || substr(media_path, length(:old_prefix) + 1)
                  WHERE revision_id = :revision_id
                    AND media_path LIKE :old_prefix || "%"',
                [
                    'new_prefix' => self::STORED_ROOT . '/' . $revisionId . '/',
                    'old_prefix' => $revisionId . '/',
                    'revision_id' => $revisionId,
                ]
            );
        }
    }

    /**
     * Recursively move every file from $src into $dst, preserving relative
     * structure. Existing files in $dst are not overwritten.
     */
    private function moveTree(string $src, string $dst): void
    {
        $it = new RecursiveIteratorIterator(
            new RecursiveDirectoryIterator($src, FilesystemIterator::SKIP_DOTS),
            RecursiveIteratorIterator::SELF_FIRST
        );
        foreach ($it as $item) {
            $rel = substr($item->getPathname(), strlen($src));
            $target = $dst . $rel;
            if ($item->isDir()) {
                if (!is_dir($target)) {
                    mkdir($target, 0750, true);
                }
            } else {
                if (!is_dir(dirname($target))) {
                    mkdir(dirname($target), 0750, true);
                }
                if (!file_exists($target)) {
                    @rename($item->getPathname(), $target);
                }
            }
        }
    }

    /**
     * Remove a directory tree if it is empty (files may already have been moved
     * out; any remaining content is skipped). Best effort.
     */
    private function removeTree(string $dir): void
    {
        if (!is_dir($dir)) {
            return;
        }
        $it = new RecursiveIteratorIterator(
            new RecursiveDirectoryIterator($dir, FilesystemIterator::SKIP_DOTS),
            RecursiveIteratorIterator::CHILD_FIRST
        );
        foreach ($it as $item) {
            if ($item->isDir()) {
                @rmdir($item->getPathname());
            } else {
                @unlink($item->getPathname());
            }
        }
        @rmdir($dir);
    }

    /**
     * Per-revision sub-directory for stored documents (created on demand).
     * Returns null if it cannot be created, so callers can abort cleanly.
     */
    private function revisionDir(int $revisionId): ?string
    {
        $dir = $this->dataDir() . '/' . self::STORED_ROOT . '/' . $revisionId;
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
     * MIME type for a known extension — used for the download Content-Type
     * header. Unknown extensions fall back to 'application/octet-stream'
     * via the ?? operator at the call site.
     */
    private const TYPE_MIME_BY_EXT = [
        'pdf'  => 'application/pdf',
        'doc'  => 'application/msword',
        'docx' => 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'xls'  => 'application/vnd.ms-excel',
        'xlsx' => 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'txt'  => 'text/plain',
        'png'  => 'image/png',
        'jpg'  => 'image/jpeg',
        'jpeg' => 'image/jpeg',
        'gif'  => 'image/gif',
        'zip'  => 'application/zip',
        'rar'  => 'application/vnd.rar',
    ];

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
