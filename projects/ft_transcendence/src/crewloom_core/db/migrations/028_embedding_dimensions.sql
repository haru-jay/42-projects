-- Existing projections were generated without the optional dimensions parameter.
-- Keep immutable configuration revisions intact and tag each new projection on write.
ALTER TABLE node_search_documents ADD COLUMN send_embedding_dimensions boolean NOT NULL DEFAULT false;
