-- ============================================================
-- Product-page URLs on manufacturer/supplier link rows
-- ============================================================
-- plm_manufacturer_part.url / plm_supplier_part.url:
--   Optional product-page URL for this specific part number
--   (MPN/SPN) at the respective company — e.g. a distributor's
--   product page for the supplier row. Nullable and additive:
--   existing rows keep NULL and can be set later via the UI.
--   Only http(s) URLs are accepted (validated in the service
--   layer, PlmMgrBase::normalizeUrl).
-- ============================================================

ALTER TABLE plm_manufacturer_part ADD COLUMN url TEXT;
ALTER TABLE plm_supplier_part ADD COLUMN url TEXT;
