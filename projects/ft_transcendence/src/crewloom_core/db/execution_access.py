"""Find a granted run that uses this exact input and is still readable by its requester."""

from crewloom_core.api.access import DomainError, forbidden, missing
from crewloom_core.db import runs


def input_reader(ctx, kind, identifier):
    if ctx.service_identity is None:
        return ctx
    grant = ctx.settings.phase_b_credentials[ctx.service_identity]
    conditions = {
        "pack": "r.pack_id=%s",
        "plan": "r.plan_id=%s",
        "suite": """EXISTS (SELECT 1 FROM core.verification_plan_checks c
                     WHERE (c.pool_id,c.plan_id)=(r.pool_id,r.plan_id) AND c.suite_version_id=%s)""",
        "repository": "r.repository_id=%s",
    }
    candidates = ctx.db.execute(
        f"""
        SELECT r.run_id, r.requested_by FROM core.verification_runs r
        WHERE r.pool_id=%s AND r.run_id::text=ANY(%s)
            AND {conditions[kind]} ORDER BY r.run_id
    """,
        (ctx.pool_id, list(grant.resource_ids), identifier),
    ).fetchall()
    if not candidates:
        raise forbidden()
    for run_id, requester in candidates:
        try:
            runs.read_run(ctx, run_id)
            return ctx.as_user(requester, minimum="DEVELOPER")
        except DomainError as exc:
            if exc.status not in (403, 404):
                raise
    raise missing()
