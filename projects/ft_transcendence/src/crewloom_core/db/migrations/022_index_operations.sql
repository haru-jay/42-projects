-- An untagged projection predates rule-version tracking. It remains ineligible
-- for retrieval until a worker regenerates it from the immutable revision.
ALTER TABLE node_search_documents ADD COLUMN redaction_rule_version text;
