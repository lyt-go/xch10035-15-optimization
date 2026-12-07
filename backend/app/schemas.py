"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


# ===== 修剪记录逐笔复查批次 =====

class BatchCreatePayload(BaseModel):
    cut_codes: list[str] = Field(default_factory=list)
    maintainer: str | None = None
    remark: str | None = None


class ItemFinding(BaseModel):
    cut_code: str
    passed: bool
    conclusion: str = ""
    failure_reason: str | None = None
    checker: str | None = None
    corrected_code: str | None = None


class BatchConfirmPayload(BaseModel):
    checker: str | None = None
    checked_at: str | None = None
    # 为空时由领域服务按剪口台账自动逐笔核查（B 的编号不符会判错号）。
    items: list[ItemFinding] | None = None


class CorrectionPayload(BaseModel):
    cut_code: str
    kind: str = "healing_poor"  # healing_poor / number_fix / other
    title: str = ""
    detail: str = ""
    arrived_by: str | None = None
    correction_no: str | None = None
    corrected_code: str | None = None


class SurveyBookPayload(BaseModel):
    receipt_no: str
    booker: str | None = None
    cut_codes: list[str] | None = None
    planned_date: str | None = None
    remark: str | None = None


class SurveyClaimPayload(BaseModel):
    team: str
    leader: str | None = None
    claimed_by: str | None = None


class SurveyReturnPayload(BaseModel):
    cut_code: str
    reason: str
    returned_by: str | None = None


class SurveyReading(BaseModel):
    cut_code: str
    light_intensity: str
    shade: str | None = None
    note: str | None = None


class SurveyMeasurePayload(BaseModel):
    measured_by: str | None = None
    measured_at: str | None = None
    readings: list[SurveyReading] = Field(default_factory=list)
