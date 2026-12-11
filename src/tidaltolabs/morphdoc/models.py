"""MorphDoc 渲染请求与产物强类型数据模型（兼容 morphdoc-server v0.5.0+ HTTP 契约）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

DEFAULT_MARGINS: dict[str, str] = {
    "top": "16mm",
    "right": "16mm",
    "bottom": "16mm",
    "left": "16mm",
}


def safe_int(value: Any, default: int = 0) -> int:
    """安全将任意值解析为整数，空串或非法值回退默认值。"""
    try:
        if value is None or str(value).strip() == "":
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _normalize_export_filename(
    source_file_name: str | None,
    fallback_title: str | None,
    *,
    target_ext: str,
    default_base: str = "专项报告",
) -> str:
    """将源文件名或标题清洗为无路径穿越字符的安全导出文件名。"""
    raw = (source_file_name or fallback_title or default_base).strip()
    low = raw.lower()
    for ext in (".md", ".pdf", ".docx"):
        if low.endswith(ext):
            raw = raw[: -len(ext)]
            break
    cleaned = "".join("_" if ch in '\\/:*?"<>|\r\n' else ch for ch in raw).strip()
    clean_ext = target_ext.lstrip(".").lower()
    return f"{cleaned or default_base}.{clean_ext}"


def normalize_pdf_filename(source_file_name: str | None, fallback_title: str | None = None) -> str:
    """将源 `.md` 文件名或标题清洗为安全的 `.pdf` 下载文件名。"""
    return _normalize_export_filename(source_file_name, fallback_title, target_ext="pdf")


def normalize_docx_filename(source_file_name: str | None, fallback_title: str | None = None) -> str:
    """将源 `.md` 文件名或标题清洗为安全的 `.docx` 下载文件名。"""
    return _normalize_export_filename(source_file_name, fallback_title, target_ext="docx")


@dataclass(frozen=True)
class RenderRequest:
    """同源分页 HTML / PDF / DOCX 渲染请求参数。"""

    markdown: str
    title: str = "专项报告"
    theme: str = "formal-report"
    page_size: str = "A4"
    header_text: str = ""
    footer_text: str = ""
    paper_size: str | None = None
    orientation: str | None = None
    margins: Mapping[str, str] | None = None
    include_cover: bool | None = None
    scale: float | None = None
    file_name: str | None = None
    export_config: Mapping[str, Any] | None = None
    echarts_auto_polish: bool | None = None
    mermaid_auto_fallback: bool | None = None
    extra_css: str | None = None

    def to_payload(self, *, omit_empty_theme: bool = False, default_ext: str = "pdf") -> dict[str, Any]:
        """构造发送给 `morphdoc-server` 的标准 CamelCase 请求载荷。"""
        payload: dict[str, Any] = {
            "markdown": self.markdown,
            "paperSize": self.paper_size or self.page_size or "A4",
        }
        clean_theme = (self.theme or "").strip()
        if clean_theme or not omit_empty_theme:
            payload["theme"] = clean_theme or "formal-report"
        if self.orientation:
            payload["orientation"] = self.orientation
        if self.margins is not None:
            payload["margins"] = {str(k): str(v) for k, v in self.margins.items()}
        if self.include_cover is not None:
            payload["includeCover"] = bool(self.include_cover)
        if self.scale is not None:
            payload["scale"] = float(self.scale)
        if self.file_name:
            payload["fileName"] = self.file_name
        elif self.title:
            payload["fileName"] = _normalize_export_filename(self.title, self.title, target_ext=default_ext)
        if self.export_config is not None:
            payload["exportConfig"] = dict(self.export_config)
        if self.echarts_auto_polish is not None:
            payload["echartsAutoPolish"] = bool(self.echarts_auto_polish)
        if self.mermaid_auto_fallback is not None:
            payload["mermaidAutoFallback"] = bool(self.mermaid_auto_fallback)
        if self.extra_css:
            payload["extraCss"] = self.extra_css
        if self.header_text:
            payload["headerText"] = self.header_text
        if self.footer_text:
            payload["footerText"] = self.footer_text
        return payload


@dataclass(frozen=True)
class ThemeSummary:
    """报告排版主题摘要元数据。"""

    id: str
    name: str
    description: str = ""
    compatible_profiles: tuple[str, ...] = ()
    default_margins: Mapping[str, str] | None = None
    default_cover: bool = False


@dataclass(frozen=True)
class PreviewHtmlArtifact:
    """同源分页预览 HTML 渲染产物。"""

    html: str
    page_count: int
    body_page_count: int
    theme_id: str
    render_ms: int
    blocked_requests: int
    diagnostics: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class PdfArtifact:
    """可搜索同源分页 PDF 二进制渲染产物。"""

    pdf_bytes: bytes
    file_name: str
    page_count: int
    body_page_count: int
    theme_id: str
    render_ms: int


@dataclass(frozen=True)
class DocxArtifact:
    """Word DOCX 二进制渲染产物。"""

    docx_bytes: bytes
    file_name: str
    theme_id: str
    render_ms: int


@dataclass(frozen=True)
class RenderJobInfo:
    """MorphDoc 异步渲染任务状态信息。"""

    job_id: str
    status: str
    output_format: str
    theme_id: str
    error_message: str | None = None
    download_url: str | None = None


def normalize_themes_payload(
    raw_themes: Sequence[Any],
    *,
    allowed_theme_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """将服务端主题响应归一化（支持白名单筛选、排序与默认边距补全）。"""
    order_map: dict[str, int] | None = (
        {tid: idx for idx, tid in enumerate(allowed_theme_ids)} if allowed_theme_ids is not None else None
    )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_themes:
        if not isinstance(raw, Mapping):
            continue
        tid = str(raw.get("id") or "").strip()
        if not tid or tid in seen:
            continue
        if order_map is not None and tid not in order_map:
            continue
        seen.add(tid)

        raw_margins = raw.get("defaultMargins")
        if not isinstance(raw_margins, Mapping):
            page_defaults = raw.get("pageDefaults")
            if isinstance(page_defaults, Mapping) and isinstance(page_defaults.get("margins"), Mapping):
                raw_margins = page_defaults["margins"]
        margins = dict(DEFAULT_MARGINS)
        if isinstance(raw_margins, Mapping):
            for edge in ("top", "right", "bottom", "left"):
                val = raw_margins.get(edge)
                if val is not None and str(val).strip():
                    margins[edge] = str(val).strip()

        raw_profiles = raw.get("compatibleProfiles")
        profiles = (
            [str(p) for p in raw_profiles]
            if isinstance(raw_profiles, Sequence) and not isinstance(raw_profiles, (str, bytes))
            else []
        )
        out.append(
            {
                "id": tid,
                "name": str(raw.get("name") or tid),
                "description": str(raw.get("description") or ""),
                "compatibleProfiles": profiles,
                "defaultMargins": margins,
                "defaultCover": bool(raw.get("defaultCover", False)),
            }
        )
    if order_map is not None:
        out.sort(key=lambda item: order_map[str(item["id"])])
    return out


# 向后兼容别名（平滑衔接原 agent-plugins.pdf 命名）
PdfRenderRequest = RenderRequest
ReportThemeSummary = ThemeSummary
RenderedPreviewHtml = PreviewHtmlArtifact
RenderedPdf = PdfArtifact
