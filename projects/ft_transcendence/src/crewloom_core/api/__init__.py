"""Crewloom's internal HTTP application."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from crewloom_core.api.pools import error, router
from crewloom_core.api.access import DomainError
from crewloom_core.api.membership import router as membership
from crewloom_core.api.knowledge import router as knowledge
from crewloom_core.api.tasks import router as tasks
from crewloom_core.api.packs import router as packs
from crewloom_core.api.repositories import router as repositories
from crewloom_core.api.artifacts import router as artifacts
from crewloom_core.api.visible_events import router as visible_events
from crewloom_core.api.verification import router as verification
from crewloom_core.api.runs import router as runs
from crewloom_core.api.reviews import router as reviews
from crewloom_core.api.merges import router as merges
from crewloom_core.api.idempotency import router as idempotency
from crewloom_core.api.jobs import router as jobs
from crewloom_core.api.views import router as views
from crewloom_core.api.rag import router as rag
from crewloom_core.api.analysis import router as analysis
from crewloom_core.api.deletions import router as deletions
from crewloom_core.api.change_relevance import router as change_relevance
from crewloom_core.api.activity import router as activity
from crewloom_core.api.operations import install_operations
from crewloom_core.contracts.shared_schemas import ErrorCode


app = FastAPI(title="Crewloom Core", docs_url=None, redoc_url=None, openapi_url=None)
install_operations(app)
app.include_router(router)
app.include_router(membership)
app.include_router(knowledge)
app.include_router(tasks)
app.include_router(packs)
app.include_router(repositories)
app.include_router(artifacts)
app.include_router(visible_events)
app.include_router(verification)
app.include_router(runs)
app.include_router(reviews)
app.include_router(merges)
app.include_router(idempotency)
app.include_router(jobs)
app.include_router(views)
app.include_router(rag)
app.include_router(analysis)
app.include_router(deletions)
app.include_router(change_relevance)
app.include_router(activity)


@app.exception_handler(DomainError)
async def domain_error(request, exc):
    return error(exc.status, exc.code, str(exc), retryable=exc.retryable, details=exc.details)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return error(422, ErrorCode.VALIDATION_ERROR, "Invalid request")


@app.get("/healthz")
async def health() -> dict[str, str]:
    """Report process liveness independently of databases and workers."""
    return {"status": "ok"}
