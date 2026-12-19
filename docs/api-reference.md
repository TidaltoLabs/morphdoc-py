# morphdoc-py 完整 API 与参数参考

本文档列出 `tidaltolabs-morphdoc==0.8.1` 的全部导出符号（含向后兼容别名 `PdfRenderClient` / `PdfRenderRequest` / `RenderedPdf` / `RenderedPreviewHtml` / `ReportThemeSummary`）、默认值与异常。

---

## 1. 客户端与清洗函数 (`client.py`)

### 1.1 `MorphdocClient`（别名：`PdfRenderClient`）

- **`__init__(self, base_url: str, *, api_key: str | None = None, http_client: httpx.AsyncClient | None = None, timeout_seconds: float = 60.0, max_concurrency: int | None = None, strip_loopback_assets: bool = True) -> None`**
- **核心异步方法**：

| 方法 | 参数默认值 | 返回值 | 说明 |
|---|---|---|---|
| `health_check()` | — | `bool` | 探测 `/health/ready` 就绪状态（Fail-Open 返回布尔） |
| `get_capabilities(*, timeout_seconds=5.0)` | `timeout_seconds: float = 5.0` | `dict[str, Any]` | 获取服务端能力、默认导出参数与特性声明 |
| `list_themes(*, allowed_theme_ids=None, fallback_themes=None, timeout_seconds=5.0)` | `allowed_theme_ids: Sequence[str] \| None = None`, `fallback_themes=None` | `list[dict[str, Any]]` | 获取并按白名单筛选可用排版主题 |
| `render_preview_html(request, *, timeout_seconds=None, strip_loopback=None)` | `request: RenderRequest` | `PreviewHtmlArtifact` | 渲染可嵌入浏览器的分页预览 HTML |
| `render_pdf_artifact(request, *, timeout_seconds=None)` | `request: RenderRequest` | `PdfArtifact` | 渲染 PDF 并校验 `%PDF-` 魔数与提取页数响应头 |
| `render_pdf(request, *, timeout_seconds=None)` | `request: RenderRequest` | `bytes` | 快捷返回纯 PDF 字节流 |
| `render_docx_artifact(request, *, timeout_seconds=None)` | `request: RenderRequest` | `DocxArtifact` | 渲染 Word DOCX 并校验 `PK\x03\x04` 魔数 |
| `render_mermaid(request, *, timeout=None)` | `request: MermaidRenderRequest` | `ImageAssetArtifact` | 将 Mermaid 源码渲染为超分 PNG/WebP/JPEG/SVG 并校验魔数 |
| `render_echarts(request, *, timeout=None)` | `request: EChartsRenderRequest` | `ImageAssetArtifact` | 将 ECharts YAML 契约渲染为超分 PNG/WebP/JPEG/SVG 并校验魔数 |
| `validate_mermaid(code, *, theme=None, layout=None)` | `code: str` | `AssetValidationResult` | 零浏览器静态校验 Mermaid 源码、预设与布局 |
| `validate_echarts(yaml, *, theme=None, ...)` | `yaml: str` | `AssetValidationResult` | 零浏览器静态校验 ECharts YAML 契约并获取推荐几何规格 |
| `submit_job(request, *, output_format='pdf', timeout_seconds=None)` | `output_format: str = 'pdf'` | `RenderJobInfo` | 提交异步渲染作业 |
| `get_job(job_id, *, timeout_seconds=10.0)` | `timeout_seconds: float = 10.0` | `RenderJobInfo` | 查询作业进度与状态 |
| `cancel_job(job_id, *, timeout_seconds=10.0)` | `timeout_seconds: float = 10.0` | `dict[str, Any]` | 取消异步渲染作业 |
| `download_job_artifact(job_id, *, consume=None, timeout_seconds=None)` | `consume: bool \| None = None` | `bytes` | 下载作业产出二进制文件 |
| `aclose()` | — | `None` | 关闭自管连接池 |

### 1.2 HTML 安全工具

- `strip_loopback_assets(html: str) -> str`：线性扫描 HTML 文本，剥离 `/renderer/assets/` 回环引用并保留正文代码块原样。

---

## 2. 请求、响应数据模型与辅助函数 (`models.py`)

### 2.1 常量与文件名工具

- `DEFAULT_MARGINS`：默认页边距映射。
- `normalize_pdf_filename(source_file_name: str | None, fallback_title: str | None = None) -> str`
- `normalize_docx_filename(source_file_name: str | None, fallback_title: str | None = None) -> str`
- `normalize_themes_payload(raw_themes: Sequence[Any], *, allowed_theme_ids: Sequence[str] | None = None) -> list[dict[str, Any]]`

### 2.2 `RenderRequest`（别名：`PdfRenderRequest`）全字段

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `markdown` | `str` | 必填 | 待排版渲染的 Markdown 原文（支持 ECharts/Mermaid 围栏） |
| `title` | `str` | `'专项报告'` | 文档/封面标题 |
| `theme` | `str` | `'formal-report'` | 排版主题 ID |
| `page_size` | `str` | `'A4'` | 纸张规格 |
| `header_text` / `footer_text` | `str` | `""` | 页眉与页脚文字 |
| `paper_size` / `orientation` | `str \| None` | `None` | 可选扩展纸张大小与方向（如 `'portrait'`/`'landscape'`） |
| `margins` | `Mapping[str, str] \| None` | `None` | 四边页边距（如 `{'top': '22mm', ...}`） |
| `include_cover` | `bool \| None` | `None` | 是否渲染封面页 |
| `scale` | `float \| None` | `None` | 打印缩放比例 |
| `file_name` | `str \| None` | `None` | 预期产出文件名 |
| `export_config` | `Mapping[str, Any] \| None` | `None` | 透传导出高级配置 |
| `echarts_auto_polish` | `bool \| None` | `None` | 是否自动润色 ECharts 图表尺寸与颜色适配纸张 |
| `mermaid_auto_fallback` | `bool \| None` | `None` | Mermaid 渲染异常时是否启用文本回退防白屏 |
| `extra_css` | `str \| None` | `None` | 追加自定义打印样式 |

方法：`to_payload(self, *, omit_empty_theme: bool = False, default_ext: str = 'pdf') -> dict[str, Any]`。

### 2.3 产物与摘要模型

- `ThemeSummary`（`ReportThemeSummary`）：`id`, `name`, `description=''`, `compatible_profiles=()`, `default_margins=None`, `default_cover=False`
- `PreviewHtmlArtifact`（`RenderedPreviewHtml`）：`html`, `page_count`, `body_page_count`, `theme_id`, `render_ms`, `blocked_requests`, `diagnostics`
- `PdfArtifact`（`RenderedPdf`）：`pdf_bytes`, `file_name`, `page_count`, `body_page_count`, `theme_id`, `render_ms`
- `DocxArtifact`：`docx_bytes`, `file_name`, `theme_id`, `render_ms`
- `MermaidRenderRequest`：`code`, `theme=None`, `layout=None`, `fit=None`, `format=None`, `preset=None`, `width=None`, `height=None`, `output_width=None`, `output_height=None`, `scale=None`, `padding=None`, `min_width=None`, `background=None`, `quality=None`, `font_family=None`, `font_size=None`, `file_name=None`
- `EChartsRenderRequest`：`yaml`, `theme=None`, `format=None`, `preset=None`, `width=None`, `height=None`, `output_width=None`, `output_height=None`, `scale=None`, `padding=None`, `background=None`, `quality=None`, `auto_expand=None`, `layout_mode=None`, `file_name=None`
- `ImageAssetArtifact`：`data`, `asset_format`, `content_type`, `file_name`, `width`, `height`, `scale`, `theme_id`, `render_ms`, `blocked_requests=0`, `layout_used=None`
- `AssetValidationResult`：`valid`, `theme=None`, `diagram_type=None`, `layout=None`, `series_types=()`, `recommended_geometry=None`, `error_code=None`, `error=None`
- `RenderJobInfo`：`job_id`, `status`, `output_format`, `theme_id`, `error_message=None`, `download_url=None`

---

## 3. 异常 (`errors.py`)

- `MorphdocError(error_code: str, message: str, *, status_code: int = 502, retryable: bool = False)`：HTTP 错误、超时、连接异常或魔数校验失败时统一抛出的异常。
