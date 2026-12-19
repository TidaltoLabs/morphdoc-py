"""TidaltoLabs morphdoc-server 异步 Python HTTP 客户端实现。"""

from __future__ import annotations

import asyncio
import re
import ssl
import threading
import weakref
from collections.abc import Mapping, Sequence
from types import TracebackType
from typing import Any

import httpx

from tidaltolabs.morphdoc.errors import MorphdocError
from tidaltolabs.morphdoc.models import (
    AssetValidationResult,
    DocxArtifact,
    EChartsRenderRequest,
    ImageAssetArtifact,
    MermaidRenderRequest,
    PdfArtifact,
    PreviewHtmlArtifact,
    RenderJobInfo,
    RenderRequest,
    ThemeSummary,
    build_render_payload,
    deep_merge_config,
    normalize_asset_filename,
    normalize_docx_filename,
    normalize_pdf_filename,
    normalize_themes_payload,
    parse_theme_summary,
    safe_float,
    safe_int,
)

_LOOPBACK_ASSETS_PREFIX_RE = re.compile(
    r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/renderer/assets/",
    re.IGNORECASE,
)
_LOOPBACK_ASSETS_SEARCH_RE = re.compile(
    r"https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/renderer/assets/",
    re.IGNORECASE,
)
_CSS_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^{}]*\}", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(
    r"@import\s+(?:url\([^()]*\)|\"[^\"]*\"|'[^']*')[^;{}]*;?",
    re.IGNORECASE,
)
_CSS_URL_FUNC_RE = re.compile(r"url\(([^()]*)\)", re.IGNORECASE)
_LINK_HREF_ATTR_RE = re.compile(
    r"""(?:^|[\s/])href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""",
    re.IGNORECASE,
)
_INLINE_STYLE_ATTR_RE = re.compile(
    r"""([\s/]style\s*=\s*)(?:"([^"]*)"|'([^']*)')""",
    re.IGNORECASE,
)
_PROTECTED_CLOSE_RES: dict[str, re.Pattern[str]] = {
    "script": re.compile(r"</script\s*>", re.IGNORECASE),
    "pre": re.compile(r"</pre\s*>", re.IGNORECASE),
    "code": re.compile(r"</code\s*>", re.IGNORECASE),
    "textarea": re.compile(r"</textarea\s*>", re.IGNORECASE),
}
_STYLE_CLOSE_RE = re.compile(r"</style\s*>", re.IGNORECASE)
_TAG_NAME_RE = re.compile(r"([A-Za-z][A-Za-z0-9:-]*)(?=[\s/>])")


def _strip_loopback_from_css(css: str) -> str:
    """在单段 CSS 上下文中按 `@font-face` -> `@import` -> `url(...)` 顺序线性清洗环回资产。"""
    if not css or not _LOOPBACK_ASSETS_SEARCH_RE.search(css):
        return css

    cleaned = _CSS_FONT_FACE_RE.sub(
        lambda m: "" if _LOOPBACK_ASSETS_SEARCH_RE.search(m.group(0)) else m.group(0),
        css,
    )
    cleaned = _CSS_IMPORT_RE.sub(
        lambda m: "" if _LOOPBACK_ASSETS_SEARCH_RE.search(m.group(0)) else m.group(0),
        cleaned,
    )

    def _replace_url(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if (inner.startswith('"') and inner.endswith('"')) or (
            inner.startswith("'") and inner.endswith("'")
        ):
            inner = inner[1:-1].strip()
        if _LOOPBACK_ASSETS_PREFIX_RE.match(inner):
            return "none"
        return match.group(0)

    return _CSS_URL_FUNC_RE.sub(_replace_url, cleaned)


def _should_strip_link_tag(tag_text: str) -> bool:
    """判断 `<link ...>` 标签的真实 `href` 属性是否指向环回 `/renderer/assets/`。"""
    for m in _LINK_HREF_ATTR_RE.finditer(tag_text):
        href = m.group(1) if m.group(1) is not None else (m.group(2) if m.group(2) is not None else m.group(3))
        if href and _LOOPBACK_ASSETS_PREFIX_RE.match(href.strip()):
            return True
    return False


def _clean_tag_inline_style(tag_text: str) -> str:
    """仅清洗 HTML 标签 `style="..."` / `style='...'` 内联样式属性中的环回资产。"""
    if "style" not in tag_text.lower() or not _LOOPBACK_ASSETS_SEARCH_RE.search(tag_text):
        return tag_text

    def _repl(match: re.Match[str]) -> str:
        prefix = match.group(1)
        if match.group(2) is not None:
            return f'{prefix}"{_strip_loopback_from_css(match.group(2))}"'
        val = match.group(3) or ""
        return f"{prefix}'{_strip_loopback_from_css(val)}'"

    return _INLINE_STYLE_ATTR_RE.sub(_repl, tag_text)


def _find_tag_end(html: str, start: int) -> int:
    """扫描单枚 HTML 标签结束位置 `>`（正确跳过属性引号，线性 O(N)）。"""
    n = len(html)
    quote: str | None = None
    i = start
    while i < n:
        ch = html[i]
        if quote is not None:
            if ch == quote:
                quote = None
        else:
            if ch in ('"', "'"):
                quote = ch
            elif ch == ">":
                return i
            elif ch == "<" and i > start:
                # 遇未闭合标签起始符时提前止损，避免吞噬后续标签
                return i - 1
        i += 1
    return -1


def strip_loopback_assets(html: str) -> str:
    """移除预览 HTML 中指向渲染容器回环地址的 `/renderer/assets/` 样式引用。

    采用线性 HTML 上下文分区扫描：仅清理 `<link>` 外链、`style="..."` 内联样式及
    `<style>...</style>` 内的 `@font-face`/`@import`/`url(...)` 环回资产，跳过
    `<script>`/`<pre>`/`<code>`/`<textarea>` 及常规正文文本，彻底杜绝 ReDoS、跨块吞噬与正文误伤。
    """
    if not html:
        return html
    low = html.lower()
    if "/renderer/assets/" not in low or (
        "127.0.0.1" not in low and "localhost" not in low and "[::1]" not in low
    ):
        return html

    out: list[str] = []
    n = len(html)
    pos = 0
    while pos < n:
        lt = html.find("<", pos)
        if lt == -1:
            out.append(html[pos:])
            break
        if lt > pos:
            out.append(html[pos:lt])

        if html.startswith("<!--", lt):
            end_comment = html.find("-->", lt + 4)
            if end_comment == -1:
                out.append(html[lt:])
                break
            out.append(html[lt : end_comment + 3])
            pos = end_comment + 3
            continue

        tag_match = _TAG_NAME_RE.match(html, lt + 1)
        if tag_match is None:
            out.append("<")
            pos = lt + 1
            continue

        tag_name = tag_match.group(1).lower()
        tag_end = _find_tag_end(html, tag_match.end())
        if tag_end == -1:
            out.append(html[lt:])
            break
        # 若 `_find_tag_end` 因遇到下一个 `<` 而退回一位，保留截断前文本直接前进
        if html[tag_end] != ">":
            out.append(html[lt : tag_end + 1])
            pos = tag_end + 1
            continue

        tag_text = html[lt : tag_end + 1]
        next_pos = tag_end + 1

        if tag_name in _PROTECTED_CLOSE_RES:
            close_m = _PROTECTED_CLOSE_RES[tag_name].search(html, next_pos)
            if close_m is None:
                out.append(html[lt:])
                break
            out.append(html[lt : close_m.end()])
            pos = close_m.end()
            continue

        if tag_name == "style":
            close_m = _STYLE_CLOSE_RE.search(html, next_pos)
            out.append(_clean_tag_inline_style(tag_text))
            if close_m is None:
                out.append(_strip_loopback_from_css(html[next_pos:]))
                break
            out.append(_strip_loopback_from_css(html[next_pos : close_m.start()]))
            out.append(html[close_m.start() : close_m.end()])
            pos = close_m.end()
            continue

        if tag_name == "link":
            if not _should_strip_link_tag(tag_text):
                out.append(_clean_tag_inline_style(tag_text))
            pos = next_pos
            continue

        out.append(_clean_tag_inline_style(tag_text))
        pos = next_pos

    return "".join(out)


def _validate_binary_magic(data: bytes, target_format: str) -> None:
    """强校验文档或图表产物二进制魔数（PDF / DOCX ZIP / PNG / WebP / JPEG / SVG）。"""
    fmt = target_format.strip().lower()
    if not data:
        raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", f"{fmt.upper()} 渲染返回空内容", status_code=502)
    if fmt == "pdf":
        if not data.startswith(b"%PDF-"):
            raise MorphdocError(
                "MORPHDOC_INVALID_ARTIFACT",
                "PDF 渲染容器未返回有效 `%PDF-` 文件流",
                status_code=502,
            )
        return
    if fmt == "docx":
        if not data.startswith(b"PK\x03\x04"):
            raise MorphdocError(
                "MORPHDOC_INVALID_ARTIFACT",
                "DOCX 渲染容器未返回有效的 OOXML ZIP 文件流",
                status_code=502,
            )
        return
    if fmt == "png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "图表产物未通过 PNG 魔数校验", status_code=502)
        return
    if fmt == "webp":
        if len(data) < 12 or not (data.startswith(b"RIFF") and data[8:12] == b"WEBP"):
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "图表产物未通过 WebP 魔数校验", status_code=502)
        return
    if fmt in ("jpeg", "jpg"):
        if not data.startswith(b"\xff\xd8\xff"):
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "图表产物未通过 JPEG 魔数校验", status_code=502)
        return
    if fmt == "svg":
        head = data[:1024].decode("utf-8", errors="ignore").lower()
        if "<svg" not in head:
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "图表产物未包含有效 <svg> 根标签", status_code=502)
        return
    raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", f"不支持校验的产物格式：{fmt}", status_code=502)


def _validate_asset_magic(data: bytes, asset_format: str) -> None:
    """强校验图表图像产物二进制魔数或 SVG 根标签（兼容旧签名）。"""
    _validate_binary_magic(data, asset_format)


class MorphdocClient:
    """对接 `TidaltoLabs/morphdoc-server` v0.6.0+ HTTP API 的异步客户端。"""

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 60.0,
        max_concurrency: int | None = None,
        strip_loopback_assets: bool = True,
        default_theme: str | None = None,
        locked_theme: str | None = None,
        default_margins: Mapping[str, str] | None = None,
        default_export_config: Mapping[str, Any] | None = None,
        default_echarts_auto_polish: bool | None = None,
        default_mermaid_auto_fallback: bool | None = None,
        loop_isolated_client: bool = False,
        http_limits: httpx.Limits | None = None,
        verify: bool | str | ssl.SSLContext = True,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = (api_key or "").strip()
        self._timeout_seconds = float(timeout_seconds)
        self._http_limits = http_limits
        self._verify: bool | str | ssl.SSLContext = verify
        self._owns_client = http_client is None
        self._loop_isolated_client = bool(loop_isolated_client and http_client is None)
        self._pool_lock = threading.RLock()
        self._loop_clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = (
            weakref.WeakKeyDictionary()
        )
        self._client: httpx.AsyncClient | None = (
            http_client
            if http_client is not None
            else (None if self._loop_isolated_client else self._build_http_client())
        )
        self._max_concurrency = max(1, int(max_concurrency)) if max_concurrency is not None else None
        self._sem: asyncio.Semaphore | None = (
            asyncio.Semaphore(self._max_concurrency)
            if (self._max_concurrency is not None and not self._loop_isolated_client)
            else None
        )
        self._loop_sems: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
            weakref.WeakKeyDictionary()
        )
        self._strip_loopback_assets = bool(strip_loopback_assets)
        self._default_theme = default_theme
        self._locked_theme = locked_theme
        self._default_margins = dict(default_margins) if default_margins is not None else None
        self._default_export_config = (
            deep_merge_config(default_export_config, None) if default_export_config is not None else None
        )
        self._default_echarts_auto_polish = default_echarts_auto_polish
        self._default_mermaid_auto_fallback = default_mermaid_auto_fallback

    def _collect_closed_loop_clients_locked(self) -> list[httpx.AsyncClient]:
        """在持锁状态下清理已关闭事件循环的连接池与信号量映射，打破循环强引用并收集待释放客户端。"""
        closed_loops = [
            lp
            for lp in (set(self._loop_clients.keys()) | set(self._loop_sems.keys()))
            if lp.is_closed()
        ]
        stale_clients: list[httpx.AsyncClient] = []
        for lp in closed_loops:
            stale_client = self._loop_clients.pop(lp, None)
            self._loop_sems.pop(lp, None)
            if stale_client is not None and not stale_client.is_closed:
                stale_clients.append(stale_client)
        return stale_clients

    @staticmethod
    def _abort_closed_loop_client(client: httpx.AsyncClient) -> None:
        """同步强制释放绑定于已关闭循环的 `AsyncClient` 底层套接字，避免跨 loop 报错。"""
        if client.is_closed:
            return
        try:
            transport = getattr(client, "_transport", None)
            pool = getattr(transport, "_pool", None)
            conns = getattr(pool, "_connections", None)
            if isinstance(conns, list):
                for conn in list(conns):
                    try:
                        inner = getattr(conn, "_connection", conn)
                        ns = getattr(inner, "_network_stream", None)
                        stream = getattr(ns, "_stream", None)
                        raw_tr = getattr(stream, "_transport", None)
                        if raw_tr is not None:
                            sock = getattr(raw_tr, "get_extra_info", lambda _k: None)("socket")
                            if sock is not None:
                                sock.close()
                    except Exception:
                        pass
                conns.clear()
            client_cls_state = getattr(getattr(client, "_state", None), "__class__", None)
            closed_state = getattr(client_cls_state, "CLOSED", None)
            if closed_state is not None:
                client._state = closed_state
        except Exception:
            pass

    @staticmethod
    async def _safe_aclose_client(client: httpx.AsyncClient) -> None:
        """在所属活跃循环中安全关闭客户端，屏蔽重复关闭异常。"""
        if client.is_closed:
            return
        try:
            await client.aclose()
        except Exception:
            pass

    def _schedule_loop_close(
        self,
        lp: asyncio.AbstractEventLoop,
        client: httpx.AsyncClient,
    ) -> bool:
        """尝试将另一活跃循环的客户端关闭任务投递回所属事件循环线程执行。"""
        if client.is_closed or lp.is_closed():
            return False

        def _enqueue() -> None:
            if not client.is_closed:
                lp.create_task(self._safe_aclose_client(client))

        try:
            lp.call_soon_threadsafe(_enqueue)
            return True
        except RuntimeError:
            return False

    def _build_http_client(self) -> httpx.AsyncClient:
        """按客户端统一超时、连接池上限与 TLS 校验参数构造异步 HTTP 客户端。"""
        kwargs: dict[str, Any] = {
            "timeout": self._timeout_seconds,
            "verify": self._verify,
        }
        if self._http_limits is not None:
            kwargs["limits"] = self._http_limits
        return httpx.AsyncClient(**kwargs)

    def _resolve_http_client(self) -> httpx.AsyncClient:
        """获取当前运行上下文可用的 `httpx.AsyncClient`（支持按事件循环隔离复用并主动回收已关闭循环）。"""
        if not self._loop_isolated_client:
            assert self._client is not None
            return self._client
        stale_clients: list[httpx.AsyncClient] = []
        with self._pool_lock:
            if self._loop_clients or self._loop_sems:
                stale_clients = self._collect_closed_loop_clients_locked()
            loop = asyncio.get_running_loop()
            existing = self._loop_clients.get(loop)
            if existing is None or existing.is_closed:
                existing = self._build_http_client()
                self._loop_clients[loop] = existing
        for stale in stale_clients:
            self._abort_closed_loop_client(stale)
        return existing

    def _resolve_semaphore(self) -> asyncio.Semaphore | None:
        """获取当前事件循环可用的并发控制信号量，避免多循环复用触发跨 loop 异常与泄漏。"""
        if self._max_concurrency is None:
            return None
        if not self._loop_isolated_client:
            return self._sem
        stale_clients: list[httpx.AsyncClient] = []
        with self._pool_lock:
            if self._loop_clients or self._loop_sems:
                stale_clients = self._collect_closed_loop_clients_locked()
            loop = asyncio.get_running_loop()
            sem = self._loop_sems.get(loop)
            if sem is None:
                sem = asyncio.Semaphore(self._max_concurrency)
                self._loop_sems[loop] = sem
        for stale in stale_clients:
            self._abort_closed_loop_client(stale)
        return sem

    def build_render_payload(
        self,
        request: RenderRequest,
        *,
        omit_empty_theme: bool = False,
        default_ext: str = "pdf",
    ) -> dict[str, Any]:
        """结合客户端构造级默认预设与单次 `RenderRequest` 生成请求载荷。"""
        return build_render_payload(
            request,
            default_theme=self._default_theme,
            locked_theme=self._locked_theme,
            default_margins=self._default_margins,
            default_export_config=self._default_export_config,
            default_echarts_auto_polish=self._default_echarts_auto_polish,
            default_mermaid_auto_fallback=self._default_mermaid_auto_fallback,
            omit_empty_theme=omit_empty_theme,
            default_ext=default_ext,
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
    def _extract_error_detail(resp: httpx.Response, default_msg: str) -> tuple[str | None, str]:
        try:
            data = resp.json()
            if isinstance(data, Mapping):
                raw_code = data.get("code") or data.get("errorCode")
                code_str = str(raw_code).strip() if raw_code else None
                msg = str(data["message"]) if data.get("message") else default_msg
                return code_str, msg
        except Exception:
            pass
        return None, default_msg

    @staticmethod
    def _extract_error_message(resp: httpx.Response, default_msg: str) -> str:
        _, msg = MorphdocClient._extract_error_detail(resp, default_msg)
        return msg

    @classmethod
    def _map_upstream_error(cls, resp: httpx.Response) -> MorphdocError:
        st = int(resp.status_code)
        upstream_code, msg = cls._extract_error_detail(resp, f"MorphDoc 服务返回异常状态 HTTP {st}")
        if st in (400, 422):
            return MorphdocError(
                upstream_code or "MORPHDOC_INVALID_PARAMS",
                msg if upstream_code or msg != f"MorphDoc 服务返回异常状态 HTTP {st}" else "报告排版参数非法",
                status_code=400,
                retryable=False,
            )
        if st == 401:
            return MorphdocError(
                upstream_code or "MORPHDOC_UNAUTHORIZED",
                msg if msg != f"MorphDoc 服务返回异常状态 HTTP {st}" else "MorphDoc 服务鉴权失败",
                status_code=401,
                retryable=False,
            )
        if st == 403:
            return MorphdocError(
                upstream_code or "MORPHDOC_FORBIDDEN",
                msg if msg != f"MorphDoc 服务返回异常状态 HTTP {st}" else "当前凭证无权限访问 MorphDoc 资源",
                status_code=403,
                retryable=False,
            )
        if st == 404:
            return MorphdocError(
                upstream_code or "MORPHDOC_NOT_FOUND",
                msg if msg != f"MorphDoc 服务返回异常状态 HTTP {st}" else "请求的 MorphDoc 资源或任务不存在",
                status_code=404,
                retryable=False,
            )
        if st in (408, 504):
            return MorphdocError(
                upstream_code or "MORPHDOC_RENDER_TIMEOUT",
                "报告分页渲染超时，请适当缩减篇幅或稍后重试",
                status_code=st,
                retryable=True,
            )
        if st == 413:
            return MorphdocError(
                upstream_code or "MORPHDOC_PAYLOAD_TOO_LARGE",
                "报告 Markdown 正文体积过大，无法执行渲染",
                status_code=413,
                retryable=False,
            )
        if st == 429:
            return MorphdocError(
                upstream_code or "MORPHDOC_QUEUE_FULL",
                "MorphDoc 渲染服务当前排队较满，请稍后再试",
                status_code=429,
                retryable=True,
            )
        return MorphdocError(
            upstream_code or "MORPHDOC_RENDER_FAILED",
            msg,
            status_code=st if 500 <= st < 600 else 502,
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
            http_client = self._resolve_http_client()
            return await http_client.request(
                method,
                url,
                json=json_body,
                headers=self._headers(),
                timeout=eff_timeout,
            )

        try:
            sem = self._resolve_semaphore()
            if use_semaphore and sem is not None:
                async with sem:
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
            http_client = self._resolve_http_client()
            resp = await http_client.get(
                f"{self._base_url}/health/ready",
                headers=self._headers(),
                timeout=5.0,
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def get_capabilities(
        self,
        *,
        timeout_seconds: float = 5.0,
        fallback_on_404: bool = False,
    ) -> dict[str, Any]:
        """读取服务端支持格式、并发限制与默认导出配置（GET /api/v1/capabilities）。"""
        try:
            resp = await self._request(
                "GET",
                "/api/v1/capabilities",
                timeout_seconds=timeout_seconds,
                use_semaphore=False,
            )
        except MorphdocError as exc:
            if fallback_on_404 and exc.status_code == 404:
                return {
                    "service": "morphdoc-server",
                    "formats": ["pdf"],
                    "asyncJobs": False,
                    "fallback": True,
                }
            raise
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

    async def supports_async_jobs(self, *, timeout_seconds: float = 5.0) -> bool:
        """探测服务端是否支持 `/api/v1/jobs` 异步任务端点（404 兼容回退为 `False`）。"""
        caps = await self.get_capabilities(timeout_seconds=timeout_seconds, fallback_on_404=True)
        async_jobs = caps.get("asyncJobs")
        if isinstance(async_jobs, bool):
            return async_jobs
        if isinstance(async_jobs, Mapping):
            return bool(async_jobs.get("enabled", True))
        if isinstance(caps.get("jobs"), bool):
            return bool(caps["jobs"])
        if isinstance(caps.get("jobs"), Mapping):
            return bool(caps["jobs"].get("enabled", True))
        features = caps.get("features")
        if isinstance(features, Sequence) and not isinstance(features, (str, bytes)):
            return "asyncJobs" in features or "jobs" in features
        return False

    async def list_themes(
        self,
        *,
        allowed_theme_ids: Sequence[str] | None = None,
        fallback_themes: Sequence[Mapping[str, Any]] | None = None,
        timeout_seconds: float = 5.0,
    ) -> list[dict[str, Any]]:
        """获取可用排版主题列表（支持白名单排序过滤、边距归一化与静态兜底）。"""
        try:
            http_client = self._resolve_http_client()
            resp = await http_client.get(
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

    async def list_theme_summaries(
        self,
        *,
        allowed_theme_ids: Sequence[str] | None = None,
        fallback_themes: Sequence[Mapping[str, Any]] | None = None,
        timeout_seconds: float = 5.0,
    ) -> list[ThemeSummary]:
        """获取强类型 `ThemeSummary` 列表（委托 `list_themes` 解析与兜底）。"""
        raw_list = await self.list_themes(
            allowed_theme_ids=allowed_theme_ids,
            fallback_themes=fallback_themes,
            timeout_seconds=timeout_seconds,
        )
        return [parse_theme_summary(item) for item in raw_list if item.get("id")]

    async def render_preview_html(
        self,
        request: RenderRequest,
        *,
        timeout_seconds: float | None = None,
        strip_loopback: bool | None = None,
    ) -> PreviewHtmlArtifact:
        """调用 `morphdoc-server` 生成同源独立分页预览 HTML。"""
        payload = self.build_render_payload(request)
        resp = await self._request(
            "POST",
            "/api/v1/render/preview-html",
            json_body=payload,
            timeout_seconds=timeout_seconds,
        )
        try:
            data = resp.json()
        except Exception as exc:
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "报告分页预览响应格式无效", status_code=502) from exc

        if not isinstance(data, Mapping):
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "报告分页预览响应格式无效", status_code=502)

        html = str(data.get("html") or "")
        if not html.strip():
            raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "未能生成有效的分页预览 HTML", status_code=502)
        should_strip = self._strip_loopback_assets if strip_loopback is None else bool(strip_loopback)
        if should_strip:
            html = strip_loopback_assets(html)
            if not html.strip():
                raise MorphdocError("MORPHDOC_INVALID_ARTIFACT", "未能生成有效的分页预览 HTML", status_code=502)

        raw_diags = data.get("diagnostics")
        diags = (
            tuple(dict(d) for d in raw_diags if isinstance(d, Mapping))
            if isinstance(raw_diags, Sequence) and not isinstance(raw_diags, (str, bytes))
            else ()
        )
        fallback_theme = str(payload.get("theme") or "formal-report")
        return PreviewHtmlArtifact(
            html=html,
            page_count=max(1, safe_int(data.get("pageCount"), 1)),
            body_page_count=max(1, safe_int(data.get("bodyPageCount") or data.get("pageCount"), 1)),
            theme_id=str(data.get("themeId") or fallback_theme),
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
        payload = self.build_render_payload(request, default_ext="pdf")
        payload["fileName"] = target_name
        resp = await self._request(
            "POST",
            "/api/v1/render/pdf",
            json_body=payload,
            timeout_seconds=timeout_seconds,
        )

        pdf_bytes = bytes(resp.content)
        _validate_binary_magic(pdf_bytes, "pdf")

        hdrs = resp.headers
        fallback_theme = str(payload.get("theme") or "formal-report")
        return PdfArtifact(
            pdf_bytes=pdf_bytes,
            file_name=target_name,
            page_count=max(1, safe_int(hdrs.get("x-page-count"), 1)),
            body_page_count=max(1, safe_int(hdrs.get("x-body-page-count") or hdrs.get("x-page-count"), 1)),
            theme_id=str(hdrs.get("x-theme-id") or fallback_theme),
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
        payload = self.build_render_payload(request, default_ext="docx")
        payload["fileName"] = target_name
        resp = await self._request(
            "POST",
            "/api/v1/render/docx",
            json_body=payload,
            timeout_seconds=timeout_seconds,
        )

        docx_bytes = bytes(resp.content)
        _validate_binary_magic(docx_bytes, "docx")

        hdrs = resp.headers
        fallback_theme = str(payload.get("theme") or "formal-report")
        return DocxArtifact(
            docx_bytes=docx_bytes,
            file_name=target_name,
            theme_id=str(hdrs.get("x-theme-id") or fallback_theme),
            render_ms=max(0, safe_int(hdrs.get("x-render-ms"), 0)),
        )

    @staticmethod
    def _parse_asset_response(
        resp: httpx.Response,
        *,
        fallback_format: str,
        fallback_theme: str,
        fallback_name: str,
    ) -> ImageAssetArtifact:
        hdrs = resp.headers
        asset_format = str(hdrs.get("x-asset-format") or fallback_format).strip().lower() or "png"
        data = bytes(resp.content)
        _validate_asset_magic(data, asset_format)
        content_type = str(hdrs.get("content-type") or f"image/{asset_format}")
        layout_used = str(hdrs["x-layout-used"]).strip() if hdrs.get("x-layout-used") else None
        return ImageAssetArtifact(
            data=data,
            asset_format=asset_format,
            content_type=content_type,
            file_name=normalize_asset_filename(fallback_name, default_base="chart", target_ext=asset_format),
            width=max(1, safe_int(hdrs.get("x-image-width"), 1)),
            height=max(1, safe_int(hdrs.get("x-image-height"), 1)),
            scale=max(0.1, safe_float(hdrs.get("x-image-scale"), 2.0)),
            theme_id=str(hdrs.get("x-theme-id") or fallback_theme),
            render_ms=max(0, safe_int(hdrs.get("x-render-ms"), 0)),
            blocked_requests=max(0, safe_int(hdrs.get("x-blocked-requests"), 0)),
            layout_used=layout_used,
        )

    async def render_mermaid(
        self,
        request: MermaidRenderRequest,
        *,
        timeout: float | None = None,
        timeout_seconds: float | None = None,
    ) -> ImageAssetArtifact:
        """将 Mermaid 源码渲染为高清超分 PNG/WebP/JPEG 或矢量 SVG 产物。"""
        eff_timeout = timeout if timeout is not None else timeout_seconds
        fmt = (request.format or "png").strip().lower()
        target_name = normalize_asset_filename(request.file_name, default_base="mermaid", target_ext=fmt)
        payload = request.to_payload()
        payload["fileName"] = target_name
        resp = await self._request(
            "POST",
            "/api/v1/render/mermaid",
            json_body=payload,
            timeout_seconds=eff_timeout,
        )
        return self._parse_asset_response(
            resp,
            fallback_format=fmt,
            fallback_theme=request.theme or "aurora-glass",
            fallback_name=target_name,
        )

    async def render_echarts(
        self,
        request: EChartsRenderRequest,
        *,
        timeout: float | None = None,
        timeout_seconds: float | None = None,
    ) -> ImageAssetArtifact:
        """将 ECharts YAML 契约渲染为高清超分 PNG/WebP/JPEG 或矢量 SVG 产物。"""
        eff_timeout = timeout if timeout is not None else timeout_seconds
        fmt = (request.format or "png").strip().lower()
        target_name = normalize_asset_filename(request.file_name, default_base="echarts", target_ext=fmt)
        payload = request.to_payload()
        payload["fileName"] = target_name
        resp = await self._request(
            "POST",
            "/api/v1/render/echarts",
            json_body=payload,
            timeout_seconds=eff_timeout,
        )
        return self._parse_asset_response(
            resp,
            fallback_format=fmt,
            fallback_theme=request.theme or "document",
            fallback_name=target_name,
        )

    @staticmethod
    def _parse_validation_response(resp: httpx.Response) -> AssetValidationResult:
        try:
            data = resp.json()
        except Exception as exc:
            raise MorphdocError("MORPHDOC_INVALID_RESPONSE", "图表校验响应格式无效", status_code=502) from exc
        if not isinstance(data, Mapping):
            raise MorphdocError("MORPHDOC_INVALID_RESPONSE", "图表校验响应格式无效", status_code=502)
        raw_series = data.get("seriesTypes")
        series_types = (
            tuple(str(item) for item in raw_series)
            if isinstance(raw_series, Sequence) and not isinstance(raw_series, (str, bytes))
            else ()
        )
        raw_geom = data.get("recommendedGeometry")
        recommended_geometry = dict(raw_geom) if isinstance(raw_geom, Mapping) else None
        return AssetValidationResult(
            valid=bool(data.get("valid", False)),
            theme=str(data["theme"]) if data.get("theme") else None,
            diagram_type=str(data["diagramType"]) if data.get("diagramType") else None,
            layout=str(data["layout"]) if data.get("layout") else None,
            series_types=series_types,
            recommended_geometry=recommended_geometry,
            error_code=str(data["code"]) if data.get("code") else None,
            error=str(data["error"]) if data.get("error") else None,
        )

    async def validate_mermaid(
        self,
        code: str,
        *,
        theme: str | None = None,
        layout: str | None = None,
        timeout_seconds: float = 10.0,
    ) -> AssetValidationResult:
        """零浏览器静态校验 Mermaid 源码、预设与布局策略。"""
        payload: dict[str, Any] = {"code": code}
        if theme is not None:
            payload["theme"] = theme
        if layout is not None:
            payload["layout"] = layout
        resp = await self._request(
            "POST",
            "/api/v1/validate/mermaid",
            json_body=payload,
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        return self._parse_validation_response(resp)

    async def validate_echarts(
        self,
        yaml: str,
        *,
        theme: str | None = None,
        width: int | None = None,
        height: int | None = None,
        output_width: int | None = None,
        output_height: int | None = None,
        scale: float | None = None,
        padding: int | None = None,
        auto_expand: bool | None = None,
        timeout_seconds: float = 10.0,
    ) -> AssetValidationResult:
        """零浏览器静态校验 ECharts YAML 契约并计算推荐渲染几何规格。"""
        payload: dict[str, Any] = {"yaml": yaml}
        if theme is not None:
            payload["theme"] = theme
        if width is not None:
            payload["width"] = int(width)
        if height is not None:
            payload["height"] = int(height)
        if output_width is not None:
            payload["outputWidth"] = int(output_width)
        if output_height is not None:
            payload["outputHeight"] = int(output_height)
        if scale is not None:
            payload["scale"] = float(scale)
        if padding is not None:
            payload["padding"] = int(padding)
        if auto_expand is not None:
            payload["autoExpand"] = bool(auto_expand)
        resp = await self._request(
            "POST",
            "/api/v1/validate/echarts",
            json_body=payload,
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        return self._parse_validation_response(resp)

    @staticmethod
    def _parse_job_info(data: Mapping[str, Any], *, fallback_format: str = "pdf") -> RenderJobInfo:
        artifact = data.get("artifact")
        dl_url = (
            str(artifact.get("downloadUrl"))
            if isinstance(artifact, Mapping) and artifact.get("downloadUrl")
            else None
        )
        raw_diag = data.get("diagnostics")
        import math

        diagnostics = (
            tuple(raw_diag)
            if isinstance(raw_diag, Sequence) and not isinstance(raw_diag, (str, bytes, bytearray))
            else ()
        )
        raw_progress = data.get("progress")
        raw_pages = data.get("pageCount")
        raw_ms = data.get("renderMs")

        def _opt_int(val: Any) -> int | None:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                return None
            if isinstance(val, float) and not math.isfinite(val):
                return None
            return int(val)

        return RenderJobInfo(
            job_id=str(data.get("jobId") or ""),
            status=str(data.get("status") or "queued"),
            output_format=str(data.get("outputFormat") or data.get("format") or fallback_format),
            theme_id=str(data.get("themeId") or ""),
            error_message=str(data["errorMessage"]) if data.get("errorMessage") else None,
            download_url=dl_url or (str(data["downloadUrl"]) if data.get("downloadUrl") else None),
            progress=_opt_int(raw_progress),
            page_count=_opt_int(raw_pages),
            render_ms=_opt_int(raw_ms),
            diagnostics=diagnostics,
            expires_at=str(data["expiresAt"]) if data.get("expiresAt") else None,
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
        payload = self.build_render_payload(request, default_ext="docx" if fmt == "docx" else "pdf")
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

    async def wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval_seconds: float = 0.5,
        timeout_seconds: float = 120.0,
        raise_on_failure: bool = True,
    ) -> RenderJobInfo:
        """轮询等待异步渲染任务到达终态（completed/failed/cancelled）。"""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.1, float(timeout_seconds))
        interval = max(0.01, float(poll_interval_seconds))
        while True:
            info = await self.get_job(job_id)
            st = info.status.strip().lower()
            if st in ("completed", "succeeded", "done"):
                return info
            if st in ("failed", "error", "cancelled", "canceled"):
                if raise_on_failure:
                    raise MorphdocError(
                        "MORPHDOC_JOB_FAILED",
                        info.error_message or f"异步渲染任务 {job_id} 结束于异常状态：{info.status}",
                        status_code=502,
                        retryable=False,
                    )
                return info
            if loop.time() >= deadline:
                raise MorphdocError(
                    "MORPHDOC_RENDER_TIMEOUT",
                    f"等待异步渲染任务 {job_id} 超时（last status={info.status}）",
                    status_code=504,
                    retryable=True,
                )
            await asyncio.sleep(interval)

    async def download_job_artifact(
        self,
        job_id: str,
        *,
        consume: bool | None = None,
        expected_format: str | None = None,
        timeout_seconds: float | None = None,
    ) -> bytes:
        """下载异步渲染任务产物字节流（GET /api/v1/jobs/{jobId}/artifact），可选校验二进制魔数。"""
        suffix = ""
        if consume is not None:
            suffix = f"?consume={'true' if consume else 'false'}"
        resp = await self._request(
            "GET",
            f"/api/v1/jobs/{job_id}/artifact{suffix}",
            timeout_seconds=timeout_seconds,
            use_semaphore=False,
        )
        raw = bytes(resp.content)
        if expected_format is not None:
            _validate_binary_magic(raw, expected_format)
        return raw

    async def aclose(self) -> None:
        """释放自持的异步 HTTP 连接池（当前循环异步关闭、已关闭循环同步止损释放、其他活跃循环投递回原线程关闭）。"""
        if self._owns_client and self._client is not None:
            await self._safe_aclose_client(self._client)
        if self._loop_isolated_client:
            running_loop = asyncio.get_running_loop()
            current_client: httpx.AsyncClient | None = None
            stale_closed: list[httpx.AsyncClient] = []
            other_active: list[tuple[asyncio.AbstractEventLoop, httpx.AsyncClient]] = []
            with self._pool_lock:
                current_client = self._loop_clients.pop(running_loop, None)
                self._loop_sems.pop(running_loop, None)
                stale_closed = self._collect_closed_loop_clients_locked()
                for lp in list(self._loop_clients.keys()):
                    other_client = self._loop_clients.pop(lp, None)
                    self._loop_sems.pop(lp, None)
                    if other_client is not None and not other_client.is_closed:
                        other_active.append((lp, other_client))
            if current_client is not None:
                await self._safe_aclose_client(current_client)
            for stale in stale_closed:
                self._abort_closed_loop_client(stale)
            for lp, other_client in other_active:
                if not self._schedule_loop_close(lp, other_client):
                    self._abort_closed_loop_client(other_client)


# 向后兼容别名
PdfRenderClient = MorphdocClient
