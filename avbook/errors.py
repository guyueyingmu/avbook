"""领域异常：替代用内建 KeyError / ValueError 表达业务 404/400/409 的做法。

- ValidationError：参数校验失败 → HTTP 400（继承 ValueError 以兼容直接捕获 ValueError 的离线调用方）；
- NotFoundError：资源不存在 → HTTP 404（不继承 KeyError，避免代码笔误 KeyError 被误判为 404）；
- ConflictError：资源状态冲突（如同名清单）→ HTTP 409。
本模块位于顶层，不 import 任何 HTTP 或数据库模块，userdb / services / server 均可共用。
"""
from __future__ import annotations


class DomainError(Exception):
    """领域错误基类。"""

    def __init__(self, message: str = "") -> None:
        super().__init__(message)
        self.message = message


class ValidationError(DomainError, ValueError):
    status_code = 400


class NotFoundError(DomainError):
    status_code = 404

    def __init__(self, message: str = "找不到资源", *, resource_id: str = "",
                 title_prefix: str = "找不到影片") -> None:
        super().__init__(message)
        self.resource_id = resource_id
        self.title_prefix = title_prefix


class ConflictError(DomainError, ValueError):
    status_code = 409
