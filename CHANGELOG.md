# 更新日志（CHANGELOG）

## [0.7.0] - 2026-12-17

- 新增 `deep_merge_config`、请求模型 `RenderRequest.locked_theme`、`parse_theme_summary`、`list_theme_summaries()`、`wait_for_job()`、统一二进制魔数校验 `_validate_binary_magic()` 与增强 HTTP 状态码映射。
- 随 `markdown-kit` 与 `morphdoc-server` 锁步统一升版至 `0.7.0`。

## [0.6.0] - 2026-12-15

### 新增与锁步对齐

- 随 `markdown-kit` 全生态与 `morphdoc-server` 锁步统一升级版本号至 `0.6.0`；
- 新增 `MermaidRenderRequest`、`EChartsRenderRequest`、`ImageAssetArtifact`、`AssetValidationResult` 数据模型及 `normalize_asset_filename()` 辅助函数；
- `MorphdocClient` 新增 `render_mermaid()`、`render_echarts()`、`validate_mermaid()` 与 `validate_echarts()` 异步方法，支持超分 PNG/WebP/JPEG/SVG 直出、响应头宽高/倍率提取及 PNG/WebP/JPEG/SVG 二进制魔数强校验。

## [0.1.1] - 2026-12-14

### 新增与优化
- 新增公开工具 `strip_loopback_assets(html)`，精确剥离预览 HTML 中指向 `127.0.0.1` / `localhost` / `[::1]` 任意端口的 `/renderer/assets/` 样式资产引用（`@font-face`、`<link>`、CSS `url(...)`），不误伤 Data URI、相对路径、外部 CDN 与正文文本 URL；
- `MorphdocClient` 新增 `strip_loopback_assets: bool = True` 默认开关及 `render_preview_html(..., strip_loopback=...)` 单次覆盖支持。

## [0.1.0] - 2026-12-11

### 新增
- 发布 `tidaltolabs-morphdoc` 首个正式版本，提供零 Agent 依赖的 `MorphdocClient` 异步 HTTP SDK；
- 完整支持 `morphdoc-server` 健康探活、能力查询、排版主题白名单过滤与边距归一化、同源分页预览 HTML、可搜索矢量 PDF（含 `%PDF-` 魔数校验）、DOCX（含 ZIP 魔数校验）以及 `/api/v1/jobs` 异步渲染任务管理；
- 提供公开 `RenderRequest.to_payload()` 与向后兼容别名 `PdfRenderClient` / `PdfRenderRequest`。
