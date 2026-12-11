"""MorphDoc SDK 异常定义。"""

from __future__ import annotations


class MorphdocError(Exception):
    """MorphDoc 服务通信与渲染契约异常。"""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        status_code: int = 502,
        retryable: bool = False,
    ) -> None:
        self.error_code = error_code
        self.message = message
        self.status_code = int(status_code)
        self.retryable = bool(retryable)
        super().__init__(f"[{self.error_code}] {self.message}")
