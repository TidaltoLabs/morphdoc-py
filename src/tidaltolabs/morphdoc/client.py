"""TidaltoLabs morphdoc-server 异步 Python HTTP 客户端实现。"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from types import TracebackType
from typing import Any

import httpx

from tidaltolabs.morphdoc.errors import MorphdocError
from tidaltolabs.morphdoc.models import (
    DocxArtifact,
    PdfArtifact,
    PreviewHtmlArtifact,
    RenderJobInfo,
    RenderRequest,
    normalize_docx_filename,
    normalize_pdf_filename,
    normalize_themes_payload,
    safe_int,
)


class MorphdocClient:
    """对接 `TidaltoLabs/morphdoc-server` v0.5.0+ HTTP API 的异步客户端。"""

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 60.0,
        max_concurrency: int | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = (api_key or "").strip()
        self._timeout_seconds = float(timeout_seconds)
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=self._timeout_seconds)
        self._sem: asyncio.Semaphore | None = (
            asyncio.Semaphore(max(1, int(max_concurrency))) if max_concurrency is not None else None
        )

    async def __aenter__(self) -> MorphdocClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        _ = (exc_type, exc_val, exc_tb)
        await self.aclose()

    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            return {}
        return {
            "Authorization": f"Bearer {self._api_key}",
            "X-API-Key": self._api_key,
        }

    @staticmethod
    def _extract_error_message(resp: httpx.Response, default_msg: str) -> str:
        try:
            data = resp.json()
            if isinstance(data, Mapping) and data.get("message"):
                return str(data["message"])
        except Exception:
            pass
        return default_msg

    @classmethod
    def _map_upstream_error(cls, resp: httpx.Response) -> MorphdocError:
        st = int(resp.status_code)
        if st in (400, 422):
            return MorphdocError(
                "MORPHDOC_INVALID_PARAMS",
                cls._extract_error_message(resp, "报告排版参数非法"),
                status_code=400,
                retryable=False,
            )
        if st == 401:
            return MorphdocError(
                "MORPHDOC_UNAUTHORIZED",
                cls._extract_error_message(resp, "MorphDoc 服务鉴权失败"),
                status_code=401,
                retryable=False,
            )
        if st == 404:
            return MorphdocError(
                "MORPHDOC_NOT_FOUND",
                cls._extract_error_message(resp, "请求的 MorphDoc 资源或任务不存在"),
                status_code=404,
                retryable=False,
            )
        if st == 413:
            return MorphdocError(
                "MORPHDOC_PAYLOAD_TOO_LARGE",
                "报告 Markdown 正文体积过大，无法执行渲染",
                status_code=413,
                retryable=False,
            )
        if st == 429:
            return MorphdocError(
                "MORPHDOC_QUEUE_FULL",
                "MorphDoc 渲染服务当前排队较满，请稍后再试",
                status_code=429,
                retryable=True,
            )
        if st == 504:
            return MorphdocError(
                "MORPHDOC_RENDER_TIMEOUT",
                "报告分页渲染超时，请适当缩减篇幅或稍后重试",
                status_code=504,
                retryable=True,
            )
        return MorphdocError(
            "MORPHDOC_RENDER_FAILED",
            cls._extract_error_message(resp, f"MorphDoc 服务返回异常状态 HTTP {st}"),
            status_code=502,
            retryable=st >= 500,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        use_semaphore: bool = True,
    ) -> httpx.Response:
        url = f"{self._base_url}{path}"
        eff_timeout = float(timeout_seconds if timeout_seconds is not None else self._timeout_seconds)

        async def _send() -> httpx.Response:
            return await self._client.request(
                method,
                url,
                json=json_body,
                headers=self._headers(),
                timeout=eff_timeout,
            )

        try:
            if use_semaphore and self._sem is not None:
                async with self._sem:
                    resp = await _send()
            else:
                resp = await _send()
        except httpx.TimeoutException as exc:
            raise MorphdocError(
                "MORPHDOC_RENDER_TIMEOUT",
                f"调用 MorphDoc 服务超时: {exc}",
                status_code=504,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise MorphdocError(
                "MORPHDOC_SERVICE_UNAVAILABLE",
                f"连接 MorphDoc 服务失败: {exc}",
                status_code=503,
                retryable=True,
            ) from exc

        if resp.status_code >= 400:
            raise self._map_upstream_error(resp)
        return resp

    async def health_check(self) -> bool:
        """检查 MorphDoc 服务是否健康就绪（GET /health/ready）。"""
        try:
            resp = await self._client.get(
                f"{self._base_url}/health/ready",
                headers=self._headers(),
                timeout=5.0,
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def get_capabilities(self, *, timeout_seconds: float = 5.0) -> dict[str, Any]:
        """读取服务端支持格式、并发限制与默认导出配置（GET /api/v1/capabilities）。"""
        resp = await self._request(
            "GET",
            "/api/v1/capabilities",
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        try:
            data = resp.json()
        except Exception as exc:
            raise MorphdocError(
                "MORPHDOC_INVALID_RESPONSE",
                "MorphDoc 能力声明响应不是合法 JSON",
                status_code=502,
            ) from exc
        if not isinstance(data, Mapping):
            raise MorphdocError("MORPHDOC_INVALID_RESPONSE", "MorphDoc 能力声明响应格式无效", status_code=502)
        return dict(data)

    async def list_themes(
        self,
        *,
        allowed_theme_ids: Sequence[str] | None = None,
        fallback_themes: Sequence[Mapping[str, Any]] | None = None,
        timeout_seconds: float = 5.0,
    ) -> list[dict[str, Any]]:
        """获取可用排版主题列表（支持白名单排序过滤、边距归一化与静态兜底）。"""
        try:
            resp = await self._client.get(
                f"{self._base_url}/api/v1/themes",
                headers=self._headers(),
                timeout=timeout_seconds,
            )
            if resp.status_code == 200:
                data = resp.json()
                raw_themes = data.get("themes") if isinstance(data, Mapping) else None
                if isinstance(raw_themes, Sequence) and not isinstance(raw_themes, (str, bytes)):
                    normalized = normalize_themes_payload(
                        raw_themes,
                        allowed_theme_ids=allowed_theme_ids,
                    )
                    if normalized:
                        return normalized
        except Exception:
            pass
        if fallback_themes is not None:
            return [dict(item) for item in fallback_themes]
        return []

    async def render_preview_html(
        self,
        request: RenderRequest,
        *,
        timeout_seconds: float | None = None,
    ) -> PreviewHtmlArtifact:
        """调用 `morphdoc-server` 生成同源独立分页预览 HTML。"""
        resp = await self._request(
            "POST",
            "/api/v1/render/preview-html",
            json_body=request.to_payload(),
            timeout_seconds=timeout_seconds,
        )
        try:
            data = resp.json()
        except Exception as exc:
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "报告分页预览响应格式无效", status_code=502) from exc

        if not isinstance(data, Mapping):
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "报告分页预览响应格式无效", status_code=502)

        html = str(data.get("html") or "")
        if not html:
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "未能生成有效的分页预览 HTML", status_code=502)

        raw_diags = data.get("diagnostics")
        diags = (
            tuple(dict(d) for d in raw_diags if isinstance(d, Mapping))
            if isinstance(raw_diags, Sequence) and not isinstance(raw_diags, (str, bytes))
            else ()
        )
        return PreviewHtmlArtifact(
            html=html,
            page_count=max(1, safe_int(data.get("pageCount"), 1)),
            body_page_count=max(1, safe_int(data.get("bodyPageCount") or data.get("pageCount"), 1)),
            theme_id=str(data.get("themeId") or request.theme),
            render_ms=max(0, safe_int(data.get("renderMs"), 0)),
            blocked_requests=max(0, safe_int(data.get("blockedRequests"), 0)),
            diagnostics=diags,
        )

    async def render_pdf_artifact(
        self,
        request: RenderRequest,
        *,
        timeout_seconds: float | None = None,
    ) -> PdfArtifact:
        """生成可搜索矢量 PDF 并强校验 `%PDF-` 魔数与页数响应头。"""
        target_name = normalize_pdf_filename(request.file_name or request.title, request.title)
        payload = request.to_payload(default_ext="pdf")
        payload["fileName"] = target_name
        resp = await self._request(
            "POST",
            "/api/v1/render/pdf",
            json_body=payload,
            timeout_seconds=timeout_seconds,
        )

        pdf_bytes = bytes(resp.content)
        if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
            raise MorphdocError(
                "MORPHDOC_INVALID_ARTIFACT",
                "PDF 渲染容器未返回有效 `%PDF-` 文件流",
                status_code=502,
            )

        hdrs = resp.headers
        return PdfArtifact(
            pdf_bytes=pdf_bytes,
            file_name=target_name,
            page_count=max(1, safe_int(hdrs.get("x-page-count"), 1)),
            body_page_count=max(1, safe_int(hdrs.get("x-body-page-count") or hdrs.get("x-page-count"), 1)),
            theme_id=str(hdrs.get("x-theme-id") or request.theme),
            render_ms=max(0, safe_int(hdrs.get("x-render-ms"), 0)),
        )

    async def render_pdf(self, request: RenderRequest, *, timeout_seconds: float | None = None) -> bytes:
        """将 Markdown 正文渲染为同源分页 PDF 二进制字节流。"""
        artifact = await self.render_pdf_artifact(request, timeout_seconds=timeout_seconds)
        return artifact.pdf_bytes

    async def render_docx_artifact(
        self,
        request: RenderRequest,
        *,
        timeout_seconds: float | None = None,
    ) -> DocxArtifact:
        """将 Markdown 正文渲染为 DOCX 二进制文件并校验 ZIP/OOXML 魔数。"""
        target_name = normalize_docx_filename(request.file_name or request.title, request.title)
        payload = request.to_payload(default_ext="docx")
        payload["fileName"] = target_name
        resp = await self._request(
            "POST",
            "/api/v1/render/docx",
            json_body=payload,
            timeout_seconds=timeout_seconds,
        )

        docx_bytes = bytes(resp.content)
        if not docx_bytes or not docx_bytes.startswith(b"PK\x03\x04"):
            raise MorphdocError(
                "MORPHDOC_INVALID_ARTIFACT",
                "DOCX 渲染容器未返回有效的 OOXML ZIP 文件流",
                status_code=502,
            )

        hdrs = resp.headers
        return DocxArtifact(
            docx_bytes=docx_bytes,
            file_name=target_name,
            theme_id=str(hdrs.get("x-theme-id") or request.theme),
            render_ms=max(0, safe_int(hdrs.get("x-render-ms"), 0)),
        )

    @staticmethod
    def _parse_job_info(data: Mapping[str, Any], *, fallback_format: str = "pdf") -> RenderJobInfo:
        artifact = data.get("artifact")
        dl_url = (
            str(artifact.get("downloadUrl"))
            if isinstance(artifact, Mapping) and artifact.get("downloadUrl")
            else None
        )
        return RenderJobInfo(
            job_id=str(data.get("jobId") or ""),
            status=str(data.get("status") or "queued"),
            output_format=str(data.get("outputFormat") or data.get("format") or fallback_format),
            theme_id=str(data.get("themeId") or ""),
            error_message=str(data["errorMessage"]) if data.get("errorMessage") else None,
            download_url=dl_url or (str(data["downloadUrl"]) if data.get("downloadUrl") else None),
        )

    async def submit_job(
        self,
        request: RenderRequest,
        *,
        output_format: str = "pdf",
        timeout_seconds: float | None = None,
    ) -> RenderJobInfo:
        """提交异步渲染任务（POST /api/v1/jobs）。"""
        fmt = output_format.strip().lower() or "pdf"
        payload = request.to_payload(default_ext="docx" if fmt == "docx" else "pdf")
        payload["format"] = fmt
        resp = await self._request(
            "POST",
            "/api/v1/jobs",
            json_body=payload,
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        data = resp.json()
        if not isinstance(data, Mapping) or not data.get("jobId"):
            raise MorphdocError("MORPHDOC_INVALID_RESPONSE", "提交异步任务响应缺少 jobId", status_code=502)
        return self._parse_job_info(data, fallback_format=fmt)

    async def get_job(self, job_id: str, *, timeout_seconds: float = 10.0) -> RenderJobInfo:
        """查询异步渲染任务状态（GET /api/v1/jobs/{jobId}）。"""
        resp = await self._request(
            "GET",
            f"/api/v1/jobs/{job_id}",
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        data = resp.json()
        if not isinstance(data, Mapping):
            raise MorphdocError("MORPHDOC_INVALID_RESPONSE", "任务详情响应格式无效", status_code=502)
        return self._parse_job_info(data)

    async def cancel_job(self, job_id: str, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
        """取消或清理异步渲染任务（DELETE /api/v1/jobs/{jobId}）。"""
        resp = await self._request(
            "DELETE",
            f"/api/v1/jobs/{job_id}",
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        data = resp.json() if resp.content else {}
        return dict(data) if isinstance(data, Mapping) else {}

    async def download_job_artifact(
        self,
        job_id: str,
        *,
        consume: bool | None = None,
        timeout_seconds: float | None = None,
    ) -> bytes:
        """下载异步渲染任务产物字节流（GET /api/v1/jobs/{jobId}/artifact）。"""
        suffix = ""
        if consume is not None:
            suffix = f"?consume={'true' if consume else 'false'}"
        resp = await self._request(
            "GET",
            f"/api/v1/jobs/{job_id}/artifact{suffix}",
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        return bytes(resp.content)

    async def aclose(self) -> None:
        """释放自持的异步 HTTP 连接池。"""
        if self._owns_client:
            await self._client.aclose()


# 向后兼容别名
PdfRenderClient = MorphdocClient
