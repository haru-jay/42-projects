CREATE TABLE rag_configuration_revisions (
    pool_id uuid NOT NULL REFERENCES knowledge_pools,
    revision integer NOT NULL CHECK (revision > 0),
    public_configuration jsonb NOT NULL,
    credential_reference text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (pool_id,revision)
);
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON rag_configuration_revisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();

CREATE TABLE node_search_documents (
    pool_id uuid NOT NULL,
    revision_id uuid NOT NULL,
    embedding_model text NOT NULL,
    search_text text NOT NULL,
    search_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED,
    embedding real[] NOT NULL,
    indexed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (pool_id,revision_id,embedding_model),
    FOREIGN KEY (pool_id,revision_id) REFERENCES node_revisions(pool_id,revision_id)
);
CREATE INDEX search_fts ON node_search_documents USING gin(search_tsv);

-- Standard PostgreSQL deployments can still rank exact cosine distances.
-- Extension-enabled deployments use native vector storage and operators.
CREATE FUNCTION rag_array_distance(a real[], b real[]) RETURNS double precision
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT 1 - sum(x::float8*y) / nullif(sqrt(sum(x::float8*x)) * sqrt(sum(y::float8*y)),0)
    FROM unnest(a,b) AS v(x,y)
$$;

-- Approximate word matching also works on installations without pg_trgm.
CREATE FUNCTION rag_trigrams(word text) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT array_agg(DISTINCT substr('  ' || word || ' ',i,3))
    FROM generate_series(1,length(word)+1) AS g(i)
$$;
CREATE FUNCTION rag_similarity(needle text, doc text) RETURNS real
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    WITH q AS (SELECT core.rag_trigrams(left(lower(needle),128)) AS trigrams),
    words AS (SELECT DISTINCT word FROM regexp_split_to_table(lower(doc),'[^[:alnum:]_]+') word
              WHERE length(word) >= 2 AND abs(length(word)-length(needle)) <= length(needle)/2+1),
    grams AS (SELECT core.rag_trigrams(left(word,128)) AS trigrams FROM words)
    SELECT coalesce(max(shared::real / greatest(cardinality(q.trigrams)+cardinality(g.trigrams)-shared,1)),0)
    FROM q CROSS JOIN grams g CROSS JOIN LATERAL (
        SELECT count(*)::int AS shared FROM unnest(g.trigrams) a WHERE a = ANY(q.trigrams)
    ) overlap
$$;
DO $migration$
BEGIN
    IF to_regtype('public.vector') IS NOT NULL THEN
        ALTER TABLE node_search_documents ALTER COLUMN embedding TYPE public.vector(1536) USING embedding::public.vector;
        CREATE INDEX search_vector ON node_search_documents USING hnsw(embedding public.vector_cosine_ops);
    ELSE
        ALTER TABLE node_search_documents ADD CHECK (
            array_ndims(embedding)=1 AND cardinality(embedding)=1536 AND array_position(embedding,NULL) IS NULL);
    END IF;
    IF to_regprocedure('public.word_similarity(text,text)') IS NOT NULL THEN
        CREATE INDEX search_trigram ON node_search_documents USING gin(search_text public.gin_trgm_ops);
        CREATE OR REPLACE FUNCTION core.rag_similarity(needle text, doc text) RETURNS real
        LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$ SELECT public.word_similarity(needle,doc) $$;
    END IF;
END
$migration$;
