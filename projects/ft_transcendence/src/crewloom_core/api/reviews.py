"""Pool-scoped review packages and append-only human feedback."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access, missing
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import reviews


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


@router.post("/reviews", response_model=s.ReviewPackageView, status_code=201)
def create_review(pool_id: UUID, payload: s.ReviewCreateRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER", delegated_caller="service-api") as ctx:
        return ctx.mutate(
            payload,
            lambda: reviews.create(ctx, payload),
            status=201,
            on_replay=lambda saved: reviews.authorize_replay(ctx, saved),
        )


@router.get("/reviews", response_model=s.ReviewListResponse)
def list_reviews(pool_id: UUID, query: Annotated[s.ListQuery, Query()], request: Request):
    with access(request, pool_id, capability="integration-read", allow_user=True, delegated_caller="service-api") as ctx:
        return reviews.list_reviews(ctx, query)


@router.get("/reviews/{review_id}", response_model=s.ReviewPackageView)
def read_review(pool_id: UUID, review_id: UUID, request: Request):
    with access(request, pool_id, capability="integration-read", allow_user=True, delegated_caller="service-api") as ctx:
        return reviews.read_review(ctx, review_id)


@router.post("/reviews/{review_id}/decision", response_model=s.ReviewPackageView)
def decide(pool_id: UUID, review_id: UUID, payload: s.ReviewDecisionRequest, request: Request):
    with access(request, pool_id, minimum="REVIEWER") as ctx:
        return ctx.mutate(
            payload,
            lambda: reviews.decide(ctx, review_id, payload),
            on_replay=lambda saved: reviews.authorize_replay(ctx, saved),
        )


@router.post("/reviews/{review_id}/comments", response_model=s.ReviewCommentView)
def comment(pool_id: UUID, review_id: UUID, payload: s.ReviewCommentRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:

        def replay(saved):
            review = reviews.read_review(ctx, review_id)
            if not any(str(item.comment_id) == saved["comment_id"] for item in review.comments):
                raise missing()

        return ctx.mutate(payload, lambda: reviews.comment(ctx, review_id, payload), on_replay=replay)
