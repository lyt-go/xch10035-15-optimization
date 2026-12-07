"""修剪复查批次与光照复测作业的 HTTP 接口。

路由在 ``app.routers`` 中先于通用资源路由注册，避免 ``/api/{module}``
的动态段抢先匹配 ``/api/light-surveys`` 这类固定前缀。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.schemas import (
    BatchConfirmPayload,
    BatchCreatePayload,
    CorrectionPayload,
    SurveyBookPayload,
    SurveyClaimPayload,
    SurveyMeasurePayload,
    SurveyReturnPayload,
)
from app.services.light_survey import light_survey_service
from app.services.review_batch import ReviewError, review_batch_service

router = APIRouter(prefix="/api", tags=["修剪复查批次"])


def _raise_review_error(exc: ReviewError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


# ============================================================ 剪口台账
@router.get("/pruning-review/cuts")
def list_cuts(tree_code: str | None = Query(default=None)) -> dict:
    return {"items": review_batch_service.list_cuts(tree_code=tree_code)}


# ============================================================ 复查批次
@router.get("/pruning-review/batches")
def list_batches() -> dict:
    return {"items": review_batch_service.list_batches()}


@router.post("/pruning-review/batches")
def create_batch(payload: BatchCreatePayload) -> dict:
    try:
        return review_batch_service.create_batch(
            cut_codes=payload.cut_codes,
            maintainer=payload.maintainer,
            remark=payload.remark,
        )
    except ReviewError as exc:
        _raise_review_error(exc)


@router.get("/pruning-review/batches/{batch_no}")
def get_batch(batch_no: str) -> dict:
    batch = review_batch_service.get_batch(batch_no)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"复查批次 {batch_no} 不存在")
    return batch


@router.post("/pruning-review/batches/{batch_no}/confirm")
def confirm_batch(batch_no: str, payload: BatchConfirmPayload) -> dict:
    try:
        return review_batch_service.confirm_batch(
            batch_no,
            findings=[item.model_dump() for item in payload.items] if payload.items else None,
            checker=payload.checker,
            checked_at=payload.checked_at,
        )
    except ReviewError as exc:
        _raise_review_error(exc)


@router.post("/pruning-review/batches/{batch_no}/continue")
def continue_batch(batch_no: str, payload: BatchConfirmPayload) -> dict:
    try:
        return review_batch_service.continue_batch(
            batch_no,
            findings=[item.model_dump() for item in payload.items] if payload.items else None,
            checker=payload.checker,
            checked_at=payload.checked_at,
        )
    except ReviewError as exc:
        _raise_review_error(exc)


@router.post("/pruning-review/batches/{batch_no}/corrections")
def register_correction(batch_no: str, payload: CorrectionPayload) -> dict:
    try:
        return review_batch_service.register_correction(
            batch_no, payload.model_dump()
        )
    except ReviewError as exc:
        _raise_review_error(exc)


# ============================================================ 光照复测作业
@router.get("/light-surveys")
def list_surveys(
    status: str | None = Query(default=None),
    tree_code: str | None = Query(default=None),
    batch_no: str | None = Query(default=None),
    receipt_no: str | None = Query(default=None),
) -> dict:
    return {
        "items": light_survey_service.list_orders(
            status=status, tree_code=tree_code, batch_no=batch_no, receipt_no=receipt_no
        )
    }


@router.post("/light-surveys/book")
def book_survey(payload: SurveyBookPayload) -> dict:
    try:
        return light_survey_service.book(payload.model_dump())
    except ReviewError as exc:
        _raise_review_error(exc)


# 固定路径必须放在 /{order_no} 动态路径之前注册（此处函数顺序即注册顺序）。
@router.get("/light-surveys/{order_no}")
def get_survey(order_no: str) -> dict:
    order = light_survey_service.get_order(order_no)
    if order is None:
        raise HTTPException(status_code=404, detail=f"复测作业单 {order_no} 不存在")
    return order


@router.post("/light-surveys/{order_no}/claim")
def claim_survey(order_no: str, payload: SurveyClaimPayload) -> dict:
    try:
        return light_survey_service.claim(order_no, payload.model_dump())
    except ReviewError as exc:
        _raise_review_error(exc)


@router.post("/light-surveys/{order_no}/return-cut")
def return_survey_cut(order_no: str, payload: SurveyReturnPayload) -> dict:
    try:
        return light_survey_service.return_cut(
            order_no,
            cut_code=payload.cut_code,
            reason=payload.reason,
            returned_by=payload.returned_by,
        )
    except ReviewError as exc:
        _raise_review_error(exc)


@router.post("/light-surveys/{order_no}/measure")
def measure_survey(order_no: str, payload: SurveyMeasurePayload) -> dict:
    try:
        return light_survey_service.measure(order_no, payload.model_dump())
    except ReviewError as exc:
        _raise_review_error(exc)
