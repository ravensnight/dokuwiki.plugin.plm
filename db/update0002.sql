-- ============================================================
-- Documents
-- ============================================================
-- Attached documents for a part revision.
-- Stored file bytes live on the filesystem (plugin data dir);
-- only metadata and the relative media path are kept here.
-- ============================================================

CREATE TABLE plm_documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id INTEGER NOT NULL,
    media_path  TEXT NOT NULL,
    mime_type   TEXT,
    size        INTEGER,
    uploaded_by TEXT,
    created_at  TEXT,

    FOREIGN KEY (revision_id)
        REFERENCES plm_part_revision(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE INDEX idx_plm_documents_revision ON plm_documents(revision_id);
