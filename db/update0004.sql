-- ============================================================
-- Document categories (plmadmin masterdata enumeration)
-- ============================================================
-- Dedicated enumeration for document categories, mirroring the
-- plm_company_types pattern (id, name UNIQUE, description,
-- sort_order, active).
--
-- A document's category lives on plm_documents.category_id
-- (added below), referencing this table with ON DELETE SET NULL so
-- that deleting a category degrades the stored value to NULL
-- instead of breaking the document row.
-- ============================================================

CREATE TABLE plm_document_categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX idx_plm_document_categories_active_order ON plm_document_categories(active, sort_order);

-- ============================================================
-- Seed the initial values.
-- ============================================================
-- Guarded by a name existence check so the migration stays
-- idempotent when replayed (the SQList splitter executes each
-- INSERT as a separate statement).
-- ============================================================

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
-- Store the category on the document row
-- ============================================================
-- Nullable: legacy rows created before this column exist stay
-- NULL ("uncategorized"), and deleting a category sets NULL
-- (see FK above). Task 4 (editable name + category) reuses
-- this column.
-- ============================================================

ALTER TABLE plm_documents ADD COLUMN category_id INTEGER REFERENCES plm_document_categories(id) ON UPDATE CASCADE ON DELETE SET NULL;

CREATE INDEX idx_plm_documents_category ON plm_documents(category_id);
