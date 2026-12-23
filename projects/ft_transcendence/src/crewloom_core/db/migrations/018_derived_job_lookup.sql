-- Keep a stable Phase C resource ID after an idempotency record's response expires.
CREATE OR REPLACE FUNCTION retain_idempotency_result_id() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.result_resource_id := COALESCE(NEW.result_resource_id,
        CASE split_part(NEW.canonical_path,'/',6)
            WHEN 'drift-analyses' THEN NEW.response_body->>'analysis_id'
            WHEN 'index-jobs' THEN NEW.response_body->>'job_id'
            WHEN 'operator-jobs' THEN NEW.response_body->>'job_id'
            WHEN 'reviews' THEN NEW.response_body->>'explanation_id'
            WHEN 'rag' THEN split_part(NEW.canonical_path,'/',5)
            WHEN 'views' THEN NEW.response_body->>'pool_id'
        END, core.idempotency_result_id(NEW.canonical_path,NEW.response_body));
    NEW.lookup_scope := COALESCE(NEW.lookup_scope,
        core.idempotency_lookup_scope(NEW.canonical_path,NEW.response_body));
    RETURN NEW;
END;
$$;

CREATE FUNCTION publish_derived_job_change() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    subject text;
    event text;
    body jsonb;
BEGIN
    IF NEW.state='RUNNING' OR (TG_OP='UPDATE' AND
        (NEW.state=OLD.state OR (OLD.state='RUNNING' AND NEW.state='QUEUED'))) THEN
        RETURN NEW;
    END IF;
    IF NEW.kind='INDEX' THEN
        SELECT min(id) INTO subject FROM jsonb_object_keys(NEW.payload->'targets') AS targets(id);
        event := 'INDEX_CHANGED';
        body := jsonb_build_object('node_id',subject,'job_id',NEW.job_id);
    ELSIF NEW.kind='DRIFT' THEN
        subject := NEW.payload->>'task_node_id';
        event := 'TASK_CHANGED';
        body := jsonb_build_object('task_node_id',subject,'resource_id',NEW.job_id);
    ELSE
        SELECT task_node_id INTO subject FROM core.review_packages
            WHERE pool_id=NEW.pool_id AND review_id=(NEW.payload->>'review_id')::uuid;
        event := 'REVIEW_CHANGED';
        body := jsonb_build_object('task_node_id',subject,'resource_id',NEW.payload->>'review_id');
    END IF;
    IF subject IS NOT NULL THEN
        INSERT INTO core.outbox_events(pool_id,pool_revision,event_type,payload)
        SELECT NEW.pool_id,pool_revision+1,event,body || jsonb_build_object('event_type',event)
        FROM core.knowledge_pools WHERE pool_id=NEW.pool_id;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER derived_job_notification AFTER INSERT OR UPDATE OF state ON derived_jobs
FOR EACH ROW EXECUTE FUNCTION publish_derived_job_change();
