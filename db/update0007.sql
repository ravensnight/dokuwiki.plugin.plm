-- ============================================================
-- RoHS / REACH compliance
-- ============================================================
-- Adds per-revision compliance status for the two EU
-- regulations RoHS (2011/65/EU) and REACH (EC 1907/2006),
-- plus the per-category "is this regulation relevant" flags
-- that drive the BOM-wide aggregation.
--
-- plm_part_revision:
--   rohs_status / reach_status: enum-like TEXT, one of
--     'unknown', 'auto_conform', 'reviewed_conform',
--     'non_conform'. Default 'unknown' — every existing
--     revision starts without a compliance statement.
--     'non_conform' is never set automatically (import /
--     parser only ever produce auto_conform or unknown).
--   rohs_comment / reach_comment: free text, two separate
--     columns because the evidence and the re-review
--     triggers differ (RoHS: ROHSStatus/declaration; REACH:
--     SVHC declaration with candidate-list date). Convention:
--       Auto:     Auto: <quelle>, <datum>: <befund>
--       Reviewed: Reviewed <datum> (<user>): <kommentar>
--
-- plm_categories:
--   rohs_required / reach_required: 1 = the regulation applies
--   to this part category (default 1 for both — existing
--   categories start with both regulations required; switch
--   off via the Master Data UI). Parts of a category with
--   required = 0 are excluded from the BOM aggregation for
--   that regulation.
--
-- Existing rows are filled with the column DEFAULTs by
-- SQLite's ALTER TABLE ... ADD COLUMN.
-- ============================================================

ALTER TABLE plm_part_revision ADD COLUMN rohs_status TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE plm_part_revision ADD COLUMN reach_status TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE plm_part_revision ADD COLUMN rohs_comment TEXT;
ALTER TABLE plm_part_revision ADD COLUMN reach_comment TEXT;

ALTER TABLE plm_categories ADD COLUMN rohs_required INTEGER NOT NULL DEFAULT 1;
ALTER TABLE plm_categories ADD COLUMN reach_required INTEGER NOT NULL DEFAULT 1;
