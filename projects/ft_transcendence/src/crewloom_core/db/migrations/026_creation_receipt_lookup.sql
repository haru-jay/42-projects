-- A retry may need a receipt written under an older spelling of the pool UUID.
CREATE INDEX idempotency_post_key_lookup
    ON idempotency_records (scope_key, principal, idempotency_key)
    WHERE method = 'POST';
