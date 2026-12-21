-- ============================================================
-- 2. Index delta (2026-12-21, consolidation)
-- ============================================================
-- Adds the three indexes that exist in the migration history
-- (update0001/update0004) but were never present in the live
-- database (the v2 incident, see .agents/plans/plm-enhancements-
-- plan.md §10.2), so that fresh and live installations converge:
--   * idx_plm_part_revision_part     (part_id)
--   * idx_plm_part_revision_status   (status_id)
--   * idx_plm_product_variant_product (product_id)
-- ============================================================

CREATE INDEX idx_plm_part_revision_part
    ON plm_part_revision(part_id);

CREATE INDEX idx_plm_part_revision_status
    ON plm_part_revision(status_id);

CREATE INDEX idx_plm_product_variant_product
    ON plm_product_variant(product_id);
