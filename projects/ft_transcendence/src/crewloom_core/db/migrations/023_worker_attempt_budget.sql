ALTER TABLE derived_jobs
    ADD COLUMN automatic_attempts integer NOT NULL DEFAULT 0 CHECK (automatic_attempts >= 0);
