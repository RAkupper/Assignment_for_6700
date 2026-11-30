-- Headings, visa tags and the parent move with the text (#57, cause 5): a 2023
-- version of 8 CFR 214.2(f)(5)(iv) keeps its 2023 heading after the 2026 rule
-- renumbered (f)(5). Expand only: older code reads provisions and ignores these.
ALTER TABLE provision_versions ADD COLUMN parent_id TEXT;
ALTER TABLE provision_versions ADD COLUMN heading TEXT;
ALTER TABLE provision_versions ADD COLUMN heading_path TEXT;
ALTER TABLE provision_versions ADD COLUMN visa_types TEXT;  -- JSON array
ALTER TABLE provision_versions ADD COLUMN visa_types_rule TEXT;
ALTER TABLE provision_versions ADD COLUMN ordinal INTEGER;
CREATE INDEX versions_by_parent ON provision_versions (parent_id);
