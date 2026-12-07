"""业务路由汇总：复查批次/光照复测路由与跨模块路由必须优先注册，避免被动态/{module}路由抢先匹配。"""
from __future__ import annotations

from app.routers import review, cross_module, resource

# review 提供 /api/pruning-review 与 /api/light-surveys 固定前缀，
# 必须排在通用资源路由（/api/{module}）之前。
ROUTERS = [review, cross_module, resource]
