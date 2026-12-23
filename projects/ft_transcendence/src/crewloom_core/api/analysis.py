"""Pool-scoped analysis requests and their immutable review explanations."""

from uuid import UUID

from fastapi import APIRouter, Request

from crewloom_core.api.access import access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import analysis

router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


@router.post("/drift-analyses", response_model=s.DriftAnalysisView, status_code=202)
def request_drift(pool_id: UUID, payload: s.DriftAnalysisRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER", delegated_caller="service-api") as ctx:
        return ctx.mutate(
            payload,
            lambda: analysis.request_drift(ctx, payload),
            status=202,
            on_replay=lambda saved: analysis.read_drift(ctx, saved["analysis_id"]),
            result_id_field="analysis_id",
            creation_collection="drift-analyses",
        )


@router.get("/drift-analyses/{analysis_id}", response_model=s.DriftAnalysisView)
def read_drift(pool_id: UUID, analysis_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return analysis.read_drift(ctx, analysis_id)


@router.post("/reviews/{review_id}/explanations", response_model=s.ReviewExplanationView, status_code=202)
def request_explanation(
    pool_id: UUID, review_id: UUID, payload: s.ReviewExplanationRequest, request: Request
):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(
            payload,
            lambda: analysis.request_explanation(ctx, review_id, payload),
            status=202,
            on_replay=lambda saved: analysis.read_explanation(ctx, saved["explanation_id"]),
        )


@router.get("/review-explanations/{explanation_id}", response_model=s.ReviewExplanationView)
def read_explanation(pool_id: UUID, explanation_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return analysis.read_explanation(ctx, explanation_id)
