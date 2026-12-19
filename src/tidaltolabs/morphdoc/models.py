"""MorphDoc 渲染请求与产物强类型数据模型（兼容 morphdoc-server v0.6.0+ HTTP 契约）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

AssetFormat = Literal["png", "webp", "jpeg", "svg"]
MermaidLayoutMode = Literal["auto", "elk", "dagre"]
MermaidFitMode = Literal["intrinsic", "width", "contain"]
AssetPresetName = Literal["im-card", "hd", "slide-16x9", "print-300dpi", "uhd-4k"]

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


def safe_float(value: Any, default: float = 0.0) -> float:
    """安全将任意值解析为浮点数，空串或非法值回退默认值。"""
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(value)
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
    for ext in (".md", ".yaml", ".yml", ".mmd", ".mermaid", ".png", ".webp", ".jpeg", ".jpg", ".svg", ".pdf", ".docx"):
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


def normalize_asset_filename(
    source_file_name: str | None,
    default_base: str = "chart",
    target_ext: str = "png",
) -> str:
    """将资产文件名清洗为安全下载文件名。"""
    return _normalize_export_filename(
        source_file_name,
        default_base,
        target_ext=target_ext,
        default_base=default_base,
    )


def deep_merge_config(
    base: Mapping[str, Any] | None,
    override: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """递归深合并嵌套配置字典（不修改入参，标量与列表由 override 覆盖）。"""
    merged: dict[str, Any] = {}
    if base is not None:
        for k, v in base.items():
            merged[str(k)] = deep_merge_config(v, None) if isinstance(v, Mapping) else v
    if override is not None:
        for k, v in override.items():
            key = str(k)
            prev = merged.get(key)
            if isinstance(prev, Mapping) and isinstance(v, Mapping):
                merged[key] = deep_merge_config(prev, v)
            elif isinstance(v, Mapping):
                merged[key] = deep_merge_config(v, None)
            else:
                merged[key] = v
    return merged


@dataclass(frozen=True)
class RenderRequest:
    """同源分页 HTML / PDF / DOCX 渲染请求参数。"""

    markdown: str
    title: str = "专项报告"
    theme: str | None = None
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
    locked_theme: str | None = None
    breaks: bool | None = None
    enable_block_styler: bool | None = None

    def to_payload(
        self,
        *,
        omit_empty_theme: bool = False,
        default_ext: str = "pdf",
    ) -> dict[str, Any]:
        """构造发送给 `morphdoc-server` 的标准 CamelCase 请求载荷。"""
        return build_render_payload(
            self,
            omit_empty_theme=omit_empty_theme,
            default_ext=default_ext,
        )


def build_render_payload(
    request: RenderRequest,
    *,
    default_theme: str | None = None,
    locked_theme: str | None = None,
    default_margins: Mapping[str, str] | None = None,
    default_export_config: Mapping[str, Any] | None = None,
    default_echarts_auto_polish: bool | None = None,
    default_mermaid_auto_fallback: bool | None = None,
    omit_empty_theme: bool = False,
    default_ext: str = "pdf",
) -> dict[str, Any]:
    """无客户端实例化依赖地组装 `morphdoc-server` CamelCase 请求载荷。

    主题优先级：`locked_theme`（参数优先于请求内字段） > 显式 `request.theme` > `default_theme` > `"formal-report"`。
    """
    payload: dict[str, Any] = {
        "markdown": request.markdown,
        "paperSize": request.paper_size or request.page_size or "A4",
    }

    locked = (locked_theme or "").strip() or (request.locked_theme or "").strip()
    clean_req_theme = (request.theme or "").strip()
    clean_default_theme = (default_theme or "").strip()
    explicit_blank_theme = request.theme is not None and not clean_req_theme

    if locked:
        payload["theme"] = locked
        payload["lockedTheme"] = locked
    elif clean_req_theme:
        payload["theme"] = clean_req_theme
    elif explicit_blank_theme and omit_empty_theme:
        pass
    elif clean_default_theme:
        payload["theme"] = clean_default_theme
    elif not omit_empty_theme:
        payload["theme"] = "formal-report"

    if request.orientation:
        payload["orientation"] = request.orientation

    effective_margins = request.margins if request.margins is not None else default_margins
    if effective_margins is not None:
        payload["margins"] = {str(k): str(v) for k, v in effective_margins.items()}

    if request.include_cover is not None:
        payload["includeCover"] = bool(request.include_cover)
    if request.scale is not None:
        payload["scale"] = float(request.scale)

    if request.file_name:
        payload["fileName"] = request.file_name
    elif request.title:
        payload["fileName"] = _normalize_export_filename(
            request.file_name or request.title,
            request.title,
            target_ext=default_ext,
        )

    if default_export_config is not None or request.export_config is not None:
        payload["exportConfig"] = deep_merge_config(default_export_config, request.export_config)

    effective_polish = (
        request.echarts_auto_polish
        if request.echarts_auto_polish is not None
        else default_echarts_auto_polish
    )
    if effective_polish is not None:
        payload["echartsAutoPolish"] = bool(effective_polish)

    effective_fallback = (
        request.mermaid_auto_fallback
        if request.mermaid_auto_fallback is not None
        else default_mermaid_auto_fallback
    )
    if effective_fallback is not None:
        payload["mermaidAutoFallback"] = bool(effective_fallback)

    if request.extra_css:
        payload["extraCss"] = request.extra_css
    if request.header_text:
        payload["headerText"] = request.header_text
    if request.footer_text:
        payload["footerText"] = request.footer_text
    if request.breaks is not None:
        payload["breaks"] = bool(request.breaks)
    if request.enable_block_styler is not None:
        payload["enableBlockStyler"] = bool(request.enable_block_styler)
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
    locked: bool = False


def parse_theme_summary(raw: Mapping[str, Any]) -> ThemeSummary:
    """将归一化后的主题字典转换为强类型 `ThemeSummary` 对象。"""
    tid = str(raw.get("id") or "").strip()
    profiles_raw = raw.get("compatibleProfiles")
    profiles = (
        tuple(str(p) for p in profiles_raw)
        if isinstance(profiles_raw, Sequence) and not isinstance(profiles_raw, (str, bytes))
        else ()
    )
    raw_margins = raw.get("defaultMargins")
    margins = {str(k): str(v) for k, v in raw_margins.items()} if isinstance(raw_margins, Mapping) else None
    return ThemeSummary(
        id=tid,
        name=str(raw.get("name") or tid),
        description=str(raw.get("description") or ""),
        compatible_profiles=profiles,
        default_margins=margins,
        default_cover=bool(raw.get("defaultCover", False)),
        locked=bool(raw.get("locked", False)),
    )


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
    progress: int | None = None
    page_count: int | None = None
    render_ms: int | None = None
    diagnostics: tuple[Any, ...] = ()
    expires_at: str | None = None


@dataclass(frozen=True)
class MermaidRenderRequest:
    """Mermaid 源码高清超分图 / 矢量 SVG 直出请求参数。"""

    code: str
    theme: str | None = None
    layout: MermaidLayoutMode | None = None
    fit: MermaidFitMode | None = None
    format: AssetFormat | None = None
    preset: AssetPresetName | None = None
    width: int | None = None
    height: int | None = None
    output_width: int | None = None
    output_height: int | None = None
    scale: float | None = None
    padding: int | None = None
    min_width: int | None = None
    background: str | None = None
    quality: int | None = None
    font_family: str | None = None
    font_size: str | None = None
    file_name: str | None = None

    def to_payload(self) -> dict[str, Any]:
        """构造发送给 `/api/v1/render/mermaid` 的请求载荷（省略 None 以触发服务端默认值兜底）。"""
        payload: dict[str, Any] = {"code": self.code}
        if self.theme is not None:
            payload["theme"] = self.theme
        if self.layout is not None:
            payload["layout"] = self.layout
        if self.fit is not None:
            payload["fit"] = self.fit
        if self.format is not None:
            payload["format"] = self.format
        if self.preset is not None:
            payload["preset"] = self.preset
        if self.width is not None:
            payload["width"] = int(self.width)
        if self.height is not None:
            payload["height"] = int(self.height)
        if self.output_width is not None:
            payload["outputWidth"] = int(self.output_width)
        if self.output_height is not None:
            payload["outputHeight"] = int(self.output_height)
        if self.scale is not None:
            payload["scale"] = float(self.scale)
        if self.padding is not None:
            payload["padding"] = int(self.padding)
        if self.min_width is not None:
            payload["minWidth"] = int(self.min_width)
        if self.background is not None:
            payload["background"] = self.background
        if self.quality is not None:
            payload["quality"] = int(self.quality)
        if self.font_family is not None:
            payload["fontFamily"] = self.font_family
        if self.font_size is not None:
            payload["fontSize"] = self.font_size
        if self.file_name is not None:
            payload["fileName"] = self.file_name
        return payload


@dataclass(frozen=True)
class EChartsRenderRequest:
    """ECharts YAML 契约高清超分图 / 矢量 SVG 直出请求参数。"""

    yaml: str
    theme: str | None = None
    format: AssetFormat | None = None
    preset: AssetPresetName | None = None
    width: int | None = None
    height: int | None = None
    output_width: int | None = None
    output_height: int | None = None
    scale: float | None = None
    padding: int | None = None
    background: str | None = None
    quality: int | None = None
    auto_expand: bool | None = None
    layout_mode: Literal["card", "expanded"] | None = None
    file_name: str | None = None

    def to_payload(self) -> dict[str, Any]:
        """构造发送给 `/api/v1/render/echarts` 的请求载荷（省略 None 以触发服务端默认值兜底）。"""
        payload: dict[str, Any] = {"yaml": self.yaml}
        if self.theme is not None:
            payload["theme"] = self.theme
        if self.format is not None:
            payload["format"] = self.format
        if self.preset is not None:
            payload["preset"] = self.preset
        if self.width is not None:
            payload["width"] = int(self.width)
        if self.height is not None:
            payload["height"] = int(self.height)
        if self.output_width is not None:
            payload["outputWidth"] = int(self.output_width)
        if self.output_height is not None:
            payload["outputHeight"] = int(self.output_height)
        if self.scale is not None:
            payload["scale"] = float(self.scale)
        if self.padding is not None:
            payload["padding"] = int(self.padding)
        if self.background is not None:
            payload["background"] = self.background
        if self.quality is not None:
            payload["quality"] = int(self.quality)
        if self.auto_expand is not None:
            payload["autoExpand"] = bool(self.auto_expand)
        if self.layout_mode is not None:
            payload["layoutMode"] = self.layout_mode
        if self.file_name is not None:
            payload["fileName"] = self.file_name
        return payload


@dataclass(frozen=True)
class ImageAssetArtifact:
    """单图图表资产（PNG/WebP/JPEG/SVG）渲染产物。"""

    data: bytes
    asset_format: str
    content_type: str
    file_name: str
    width: int
    height: int
    scale: float
    theme_id: str
    render_ms: int
    blocked_requests: int = 0
    layout_used: str | None = None


@dataclass(frozen=True)
class AssetValidationResult:
    """零浏览器静态校验端点响应模型。"""

    valid: bool
    theme: str | None = None
    diagram_type: str | None = None
    layout: str | None = None
    series_types: tuple[str, ...] = ()
    recommended_geometry: Mapping[str, Any] | None = None
    error_code: str | None = None
    error: str | None = None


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
        item: dict[str, Any] = {
            "id": tid,
            "name": str(raw.get("name") or tid),
            "description": str(raw.get("description") or ""),
            "compatibleProfiles": profiles,
            "defaultMargins": margins,
            "defaultCover": bool(raw.get("defaultCover", False)),
        }
        # 保留 0.8.0+ 服务端主题扩展字段（如 bundled / source / category），不再静默裁剪
        for key, value in raw.items():
            if key not in item:
                item[str(key)] = value
        out.append(item)
    if order_map is not None:
        out.sort(key=lambda item: order_map[str(item["id"])])
    return out


# 向后兼容别名（平滑衔接原 agent-plugins.pdf 命名）
PdfRenderRequest = RenderRequest
ReportThemeSummary = ThemeSummary
RenderedPreviewHtml = PreviewHtmlArtifact
RenderedPdf = PdfArtifact
