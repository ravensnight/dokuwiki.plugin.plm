-- ============================================================
-- PLM plugin database schema (consolidated final state)
--
-- Consolidated on 2026-12-21 from update0001..0008 into a single
-- snapshot of the live database schema (dbversion 8), so that a
-- fresh installation builds the complete schema in one migration.
-- Foreign keys that historically referenced the non-existent
-- plm_part_version table now reference plm_part_revision.
--
-- The `opts` table (dbversion bookkeeping) is created by the
-- SQList plugin itself, not by this file.
-- ============================================================

-- ============================================================
-- 1. Categories
-- ============================================================

CREATE TABLE plm_categories (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL UNIQUE,
    description    TEXT,
    sort_order     INTEGER NOT NULL DEFAULT 0,
    active         INTEGER NOT NULL DEFAULT 1,
    isComposite    INTEGER NOT NULL DEFAULT 1,
    rohs_required  INTEGER NOT NULL DEFAULT 1,
    reach_required INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX idx_plm_categories_active_order ON plm_categories(active, sort_order);
CREATE INDEX idx_plm_categories_composite ON plm_categories(isComposite);

-- ============================================================
-- 2. Status
-- ============================================================

CREATE TABLE plm_status (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX idx_plm_status_active_order ON plm_status(active, sort_order);

-- ============================================================
-- 3. Parts
-- ============================================================

CREATE TABLE plm_part (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ipn         TEXT NOT NULL UNIQUE,
    description TEXT,
    category_id INTEGER,

    FOREIGN KEY (category_id)
        REFERENCES plm_categories(id)
        ON UPDATE CASCADE
        ON DELETE SET NULL
);

CREATE INDEX idx_plm_part_category ON plm_part(category_id);

-- ============================================================
-- 4. Part revisions
-- ============================================================

CREATE TABLE plm_part_revision (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id       INTEGER NOT NULL,
    status_id     INTEGER,
    revision_tag  TEXT NOT NULL,
    rohs_status   TEXT NOT NULL DEFAULT 'unknown',
    reach_status  TEXT NOT NULL DEFAULT 'unknown',
    rohs_comment  TEXT,
    reach_comment TEXT,

    CONSTRAINT FK_plm_part_revision_plm_part
        FOREIGN KEY (part_id)
        REFERENCES plm_part(id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,

    CONSTRAINT FK_plm_part_revision_plm_status
        FOREIGN KEY (status_id)
        REFERENCES plm_status(id)
        ON DELETE SET NULL
        ON UPDATE CASCADE
);

-- ============================================================
-- 5. BOM: part item references (revision -> revision)
-- ============================================================

CREATE TABLE plm_part_item (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,

    parent_version_id INTEGER NOT NULL,
    child_version_id  INTEGER NOT NULL,

    quantity          REAL NOT NULL DEFAULT 1,
    designators       TEXT,

    FOREIGN KEY (parent_version_id)
        REFERENCES plm_part_revision(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,

    FOREIGN KEY (child_version_id)
        REFERENCES plm_part_revision(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    CHECK (quantity > 0)
);

CREATE INDEX idx_plm_part_item_parent ON plm_part_item(parent_version_id);
CREATE INDEX idx_plm_part_item_child ON plm_part_item(child_version_id);

-- ============================================================
-- 6. BOM: variant applicability of item references
-- ============================================================

CREATE TABLE plm_part_item_variant (
    part_item_id INTEGER NOT NULL,
    variant_id   INTEGER NOT NULL,

    PRIMARY KEY (part_item_id, variant_id),

    FOREIGN KEY (part_item_id)
        REFERENCES plm_part_item(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,

    FOREIGN KEY (variant_id)
        REFERENCES plm_product_variant(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE INDEX idx_plm_part_item_variant_variant ON plm_part_item_variant(variant_id);

-- ============================================================
-- 7. Part substitutes
-- ============================================================

CREATE TABLE plm_part_substitutes (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_ipn_id     INTEGER NOT NULL,
    substitute_ipn_id INTEGER NOT NULL,

    FOREIGN KEY (parent_ipn_id)
        REFERENCES plm_part(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,

    FOREIGN KEY (substitute_ipn_id)
        REFERENCES plm_part(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    UNIQUE (parent_ipn_id, substitute_ipn_id),

    CHECK (parent_ipn_id <> substitute_ipn_id)
);

CREATE INDEX idx_plm_part_substitutes_parent ON plm_part_substitutes(parent_ipn_id);
CREATE INDEX idx_plm_part_substitutes_substitute ON plm_part_substitutes(substitute_ipn_id);

-- ============================================================
-- 8. Products and variants
-- ============================================================

CREATE TABLE plm_product (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id  TEXT NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE plm_product_variant (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    variant_id      TEXT NOT NULL UNIQUE,
    product_id      INTEGER NOT NULL,
    description     TEXT,
    part_version_id INTEGER,

    FOREIGN KEY (product_id)
        REFERENCES plm_product(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,

    FOREIGN KEY (part_version_id)
        REFERENCES plm_part_revision(id)
        ON UPDATE CASCADE
        ON DELETE SET NULL
);

CREATE INDEX idx_plm_product_variant_part_version ON plm_product_variant(part_version_id);

CREATE TABLE plm_product_variant_item (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    variant_id  INTEGER NOT NULL,
    version_id  INTEGER NOT NULL,
    quantity    REAL NOT NULL DEFAULT 1,

    FOREIGN KEY (variant_id)
        REFERENCES plm_product_variant(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,

    FOREIGN KEY (version_id)
        REFERENCES plm_part_revision(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    UNIQUE (variant_id, version_id),

    CHECK (quantity > 0)
);

CREATE INDEX idx_plm_product_variant_item_variant ON plm_product_variant_item(variant_id);
CREATE INDEX idx_plm_product_variant_item_version ON plm_product_variant_item(version_id);

-- ============================================================
-- 9. Companies (manufacturers, suppliers, ...)
-- ============================================================

CREATE TABLE plm_company_types (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX idx_plm_company_type_active_order ON plm_company_types(active, sort_order);

CREATE TABLE plm_companies (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    type_id     INTEGER,
    description TEXT,

    FOREIGN KEY (type_id)
        REFERENCES plm_company_types(id)
        ON UPDATE CASCADE
        ON DELETE SET NULL
);

-- ============================================================
-- 10. Manufacturer parts (MPN) and supplier parts (SPN)
-- ============================================================

CREATE TABLE plm_manufacturer_part (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,

    part_ipn_id     INTEGER NOT NULL,
    manufacturer_id INTEGER NOT NULL,
    mpn             TEXT NOT NULL UNIQUE,
    description     TEXT,
    url             TEXT,

    FOREIGN KEY (part_ipn_id)
        REFERENCES plm_part(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    FOREIGN KEY (manufacturer_id)
        REFERENCES plm_companies(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX idx_plm_manufacturer_part_part ON plm_manufacturer_part(part_ipn_id);
CREATE INDEX idx_plm_manufacturer_part_manufacturer ON plm_manufacturer_part(manufacturer_id);

CREATE TABLE plm_supplier_part (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    mpn_id      INTEGER NOT NULL,
    supplier_id INTEGER NOT NULL,
    spn         TEXT NOT NULL,
    description TEXT,
    url         TEXT,

    FOREIGN KEY (mpn_id)
        REFERENCES plm_manufacturer_part(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    FOREIGN KEY (supplier_id)
        REFERENCES plm_companies(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    UNIQUE (supplier_id, spn)
);

CREATE INDEX idx_plm_supplier_part_mpn ON plm_supplier_part(mpn_id);
CREATE INDEX idx_plm_supplier_part_supplier ON plm_supplier_part(supplier_id);

-- ============================================================
-- 11. Document categories and documents
-- ============================================================

CREATE TABLE plm_document_categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX idx_plm_document_categories_active_order ON plm_document_categories(active, sort_order);

CREATE TABLE plm_documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id INTEGER NOT NULL,
    media_path  TEXT NOT NULL,
    mime_type   TEXT,
    size        INTEGER,
    uploaded_by TEXT,
    created_at  TEXT,
    file_name   TEXT,
    category_id INTEGER,

    FOREIGN KEY (revision_id)
        REFERENCES plm_part_revision(id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,

    FOREIGN KEY (category_id)
        REFERENCES plm_document_categories(id)
        ON UPDATE CASCADE
        ON DELETE SET NULL
);

CREATE INDEX idx_plm_documents_revision ON plm_documents(revision_id);
CREATE INDEX idx_plm_documents_category ON plm_documents(category_id);

-- Default document categories (idempotent).
INSERT INTO plm_document_categories (name, description, sort_order, active)
    SELECT 'ROHS-Conformity', 'ROHS conformity document', 1, 1
    WHERE NOT EXISTS (SELECT 1 FROM plm_document_categories WHERE name = 'ROHS-Conformity');

INSERT INTO plm_document_categories (name, description, sort_order, active)
    SELECT 'REACH-Conformity', 'REACH conformity document', 2, 1
    WHERE NOT EXISTS (SELECT 1 FROM plm_document_categories WHERE name = 'REACH-Conformity');

INSERT INTO plm_document_categories (name, description, sort_order, active)
    SELECT 'CAD Drawing', 'CAD drawing', 3, 1
    WHERE NOT EXISTS (SELECT 1 FROM plm_document_categories WHERE name = 'CAD Drawing');

INSERT INTO plm_document_categories (name, description, sort_order, active)
    SELECT 'Schematic', 'Schematic', 4, 1
    WHERE NOT EXISTS (SELECT 1 FROM plm_document_categories WHERE name = 'Schematic');

INSERT INTO plm_document_categories (name, description, sort_order, active)
    SELECT 'PCB Drawing', 'PCB drawing', 5, 1
    WHERE NOT EXISTS (SELECT 1 FROM plm_document_categories WHERE name = 'PCB Drawing');

INSERT INTO plm_document_categories (name, description, sort_order, active)
    SELECT 'Other', 'Other / uncategorized document (default)', 6, 1
    WHERE NOT EXISTS (SELECT 1 FROM plm_document_categories WHERE name = 'Other');

-- ============================================================
-- 12. Revision logos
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
-- 13. Category icons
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
