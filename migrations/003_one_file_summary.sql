-- At most one file summary per file (protects against overlapping catch-up runs).
-- Remove any duplicates first, keeping the newest, so the index can be created.
DELETE FROM documents d
USING documents newer
WHERE d.level = 'file' AND newer.level = 'file'
  AND d.source_path = newer.source_path AND d.id < newer.id;

CREATE UNIQUE INDEX IF NOT EXISTS documents_one_file_summary ON documents (source_path) WHERE level = 'file';
