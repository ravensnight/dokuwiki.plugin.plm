-- ============================================================
-- Documents: store the original upload file name
-- ============================================================
-- On-disk files are stored under a random hex name so they cannot
-- collide or be guessed. The original upload name is kept in the
-- new file_name column so the UI can display it. Legacy rows (no
-- file_name) fall back to the basename of media_path in the DAO.
-- ============================================================

ALTER TABLE plm_documents ADD COLUMN file_name TEXT;
