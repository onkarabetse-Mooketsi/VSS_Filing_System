-- AUTHOR: ONKARABETSE MOOKETSI
-- VSS_Filing_System  001_backup_columns.sql
-- Adds columns required for backup verification, versioning and POPIA retention.


BEGIN;

-- 1. Version support (re-filing the same title/date doesn't collide)
ALTER TABLE document
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;

-- 2. Integrity hash (restore drills can verify byte-for-byte)
ALTER TABLE document
    ADD COLUMN IF NOT EXISTS file_hash TEXT;

-- 3. POPIA retention anchor
ALTER TABLE document
    ADD COLUMN IF NOT EXISTS retention_until DATE;

ALTER TABLE document
    ADD COLUMN IF NOT EXISTS retention_basis TEXT;

-- 4. Soft delete (the register remembers what existed)
ALTER TABLE document
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;

ALTER TABLE document
    ADD COLUMN IF NOT EXISTS deleted_by INTEGER
        REFERENCES app_user(user_id) ON UPDATE CASCADE ON DELETE RESTRICT;

-- 5. Uniqueness: one ACTIVE document per (company, subfolder, title, date, version)
CREATE UNIQUE INDEX IF NOT EXISTS uq_doc_active_version
    ON document (company_id, subfolder_id, title, doc_date, version)
    WHERE deleted_at IS NULL;

-- 6. Indexing to make filtered register queries fast
CREATE INDEX IF NOT EXISTS idx_doc_status  ON document(status);
CREATE INDEX IF NOT EXISTS idx_doc_deleted ON document(deleted_at);

-- 7. Rebuilding the view to expose the new columns
CREATE OR REPLACE VIEW vw_document_register AS
SELECT d.document_id,
       c.filing_code,
       c.name        AS company_name,
       s.code        AS subfolder_code,
       s.description AS subfolder_name,
       d.title,
       d.file_name,
       d.file_path,
       d.doc_date,
       u.full_name   AS filed_by,
       d.status,
       d.version,
       d.file_hash,
       d.retention_until,
       d.created_at,
       d.deleted_at
FROM document d
JOIN company   c ON c.company_id   = d.company_id
JOIN subfolder s ON s.subfolder_id = d.subfolder_id
JOIN app_user  u ON u.user_id      = d.filed_by;

COMMIT;