-- ============================================================
-- Per-revision logo
-- ============================================================
-- A single image (logo) per part revision, shown in the BOM detail
-- side pane when the revision is selected and attachable from the
-- Revision view.
--
-- One row per revision (revision_id UNIQUE, ON DELETE CASCADE):
-- re-uploading a logo replaces the stored file and updates the row.
-- The file bytes live on the filesystem under the DokuWiki media
-- folder (<media>/plm/logos/revision/<revisionId>/); only metadata
-- and the relative media path are kept here, mirroring plm_documents.
-- ============================================================

CREATE TABLE plm_revision_logo (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id INTEGER NOT NULL,
    media_path  TEXT NOT NULL,
    file_name   TEXT,
    mime_type   TEXT,
    size        INTEGER,
    uploaded_by TEXT,
    created_at  TEXT,

    UNIQUE (revision_id),

    FOREIGN KEY (revision_id)
        REFERENCES plm_part_revision(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

-- ============================================================
-- Drop the unused "reference" column from the revision object
-- ============================================================
-- The reference field was never used (every existing row holds an
-- empty string) and is removed from the revision object, the PHP
-- layer and the UI. No index references the column, so the DROP
-- is supported natively by SQLite 3.35+ (server runs 3.46.1).
-- update0001.sql (historical schema) is intentionally left as-is.
-- ============================================================

ALTER TABLE plm_part_revision DROP COLUMN reference;
