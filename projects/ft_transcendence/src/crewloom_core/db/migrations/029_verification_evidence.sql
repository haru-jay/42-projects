-- Keep every attestation immutable. A replacement can only extend the same chain once.
ALTER TABLE manual_evidence
    DROP CONSTRAINT manual_evidence_run_id_check_id_key,
    ADD COLUMN replaces_evidence_id uuid UNIQUE,
    ADD COLUMN scope_hash text GENERATED ALWAYS AS (payload->>'attested_scope_hash') STORED NOT NULL,
    ADD UNIQUE (run_id, check_id, scope_hash, evidence_id),
    ADD FOREIGN KEY (run_id, check_id, scope_hash, replaces_evidence_id)
        REFERENCES manual_evidence(run_id, check_id, scope_hash, evidence_id),
    ADD CHECK (replaces_evidence_id <> evidence_id),
    ADD CHECK (replaces_evidence_id IS NULL OR reused_from_evidence_id IS NULL);
CREATE UNIQUE INDEX manual_evidence_initial ON manual_evidence(run_id, check_id)
    WHERE replaces_evidence_id IS NULL;
CREATE INDEX manual_evidence_artifact ON manual_evidence ((payload->>'evidence_artifact_id'));

-- A committed submission is enough to schedule scanning even if the runner disconnects.
ALTER TABLE artifact_catalog ADD COLUMN evidence_scan_due_at timestamptz;
CREATE INDEX pending_evidence_scans ON artifact_catalog (evidence_scan_due_at)
    WHERE evidence_scan_due_at IS NOT NULL;
UPDATE artifact_catalog a SET evidence_scan_due_at = now()
WHERE a.kind IN ('EVIDENCE','TEST_LOG') AND a.redaction_state <> 'QUARANTINED' AND EXISTS (
    SELECT FROM verification_runs r
    LEFT JOIN verification_results v USING (run_id)
    WHERE r.pool_id=a.pool_id AND r.state IN ('RUNNING','QUEUED','WAITING_EVIDENCE') AND
        (v.result->>'log_artifact_id'=a.artifact_id
         OR v.result->'checks' @> jsonb_build_array(jsonb_build_object('evidence_artifact_id',a.artifact_id))
         OR EXISTS (SELECT FROM manual_evidence e WHERE e.run_id=r.run_id
                    AND e.payload->>'evidence_artifact_id'=a.artifact_id))
);
