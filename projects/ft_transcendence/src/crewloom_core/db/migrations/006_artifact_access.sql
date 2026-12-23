-- Freeze the access floor at first import and recheck the live document on later reads.
CREATE TABLE artifact_documents (
    artifact_id TEXT NOT NULL REFERENCES artifact_catalog,
    node_id VARCHAR(128) NOT NULL,
    import_actor TEXT NOT NULL,
    min_role TEXT NOT NULL CHECK (min_role IN ('GUEST','DEVELOPER','REVIEWER','ADMIN','OWNER')),
    PRIMARY KEY (artifact_id, node_id)
);
CREATE INDEX redaction_artifact_reports ON redaction_reports(artifact_id,created_at DESC);
