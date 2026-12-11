-- ============================================================
-- Part category icons
-- ============================================================
-- A single image (icon) per part category, shown in the BOM
-- tree (plmbom2) in the node-row type-glyph slot when the
-- category has one, and assignable from the Master Data
-- Categories tab.
--
-- One row per category (category_id UNIQUE, ON DELETE CASCADE):
-- re-uploading an icon replaces the stored file and updates the
-- row; deleting the category removes the row (the file is
-- removed by the service layer, as for the revision logo).
-- The file bytes live on the filesystem under the DokuWiki
-- media folder (<media>/plm/icons/partcategories/<categoryId>/);
-- only metadata and the relative media path are kept here,
-- mirroring plm_revision_logo (update0005.sql).
-- ============================================================

CREATE TABLE plm_category_icon (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL,
    media_path  TEXT NOT NULL,
    file_name   TEXT,
    mime_type   TEXT,
    size        INTEGER,
    uploaded_by TEXT,
    created_at  TEXT,

    UNIQUE (category_id),

    FOREIGN KEY (category_id)
        REFERENCES plm_categories(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);
