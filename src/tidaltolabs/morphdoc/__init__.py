"""TidaltoLabs morphdoc-server Python SDK 公开导出入口。"""

from __future__ import annotations

from tidaltolabs.morphdoc.client import MorphdocClient, PdfRenderClient, strip_loopback_assets
from tidaltolabs.morphdoc.errors import MorphdocError
from tidaltolabs.morphdoc.models import (
    DEFAULT_MARGINS,
    AssetValidationResult,
    DocxArtifact,
    EChartsRenderRequest,
    ImageAssetArtifact,
    MermaidRenderRequest,
    PdfArtifact,
    PdfRenderRequest,
    PreviewHtmlArtifact,
    RenderedPdf,
    RenderedPreviewHtml,
    RenderJobInfo,
    RenderRequest,
    ReportThemeSummary,
    ThemeSummary,
    build_render_payload,
    deep_merge_config,
    normalize_asset_filename,
    normalize_docx_filename,
    normalize_pdf_filename,
    normalize_themes_payload,
    parse_theme_summary,
)

__version__ = "0.8.0"

__all__ = [
    "__version__",
    "AssetValidationResult",
    "DEFAULT_MARGINS",
    "DocxArtifact",
    "EChartsRenderRequest",
    "ImageAssetArtifact",
    "MermaidRenderRequest",
    "MorphdocClient",
    "MorphdocError",
    "PdfArtifact",
    "PdfRenderClient",
    "PdfRenderRequest",
    "PreviewHtmlArtifact",
    "RenderJobInfo",
    "RenderRequest",
    "RenderedPdf",
    "RenderedPreviewHtml",
    "ReportThemeSummary",
    "ThemeSummary",
    "build_render_payload",
    "deep_merge_config",
    "normalize_asset_filename",
    "normalize_docx_filename",
    "normalize_pdf_filename",
    "normalize_themes_payload",
    "parse_theme_summary",
    "strip_loopback_assets",
]
