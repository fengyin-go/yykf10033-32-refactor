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
    # 同一次「上报审批」重试（含迟到确认、并发确认）沿用同一个请求号，
    # 服务端据此接续同一实际派发，而不是再建一份审批。
    requestId: str | None = None
    request_id: str | None = None

    def request_key(self) -> str | None:
        return self.requestId or self.request_id


class DispatchPayload(BaseModel):
    """接续原上报：只带请求号，风险单号来自路径。"""
    requestId: str | None = None
    request_id: str | None = None

    def request_key(self) -> str | None:
        return self.requestId or self.request_id
