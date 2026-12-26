# 更新日志（CHANGELOG）

## [0.9.2] - 2026-12-26

### 变更
- 随 `markdown-kit v0.9.2` 全 15 仓严格锁步对齐发布（无功能行为变更）。

## [0.9.1] - 2026-12-26

### 变更
- 随 `markdown-kit v0.9.1` 全 15 仓严格锁步对齐发布（无功能行为变更）。

## [0.9.0] - 2026-12-23

### 变更
- 随 `markdown-kit v0.9.0` 全 15 仓严格锁步对齐发布（无功能行为变更）。

## [0.8.2] - 2026-12-19

### 变更
- 随 `markdown-kit v0.8.2` 全 14 仓严格锁步对齐发布。

## [0.8.1] - 2026-12-19

- 收紧 `httpx>=0.27,<1.0` 主版本上界，防止预发布依赖解析误拉 `httpx 1.0.dev*`。
- 全 14 仓锁步对齐 `v0.8.1`。

## [0.8.0] - 2026-12-19

### 新增与修复
- `RenderRequest` 新增 `breaks` 与 `enable_block_styler` 可选字段并同步透传至渲染载荷。
- `RenderJobInfo` 新增 `progress`、`page_count`、`render_ms`、`diagnostics`、`expires_at` 字段，解析器补充 `math.isfinite` 与 `bytearray` 防御。
- `normalize_themes_payload` 保留服务端新增扩展字段。

## [0.7.4] - 2026-12-18

- 补齐 PEP 561 `py.typed` 类型标记文件并验证打包 wheel 内包含该标记且保持 PEP 420 命名空间纯洁；
- 随 `markdown-kit` 全生态锁步统一升版至 `0.7.4`。

## [0.7.3] - 2026-12-18

- `MorphdocClient` 新增 `http_limits` 与 `verify` 参数并统一经 `_build_http_client()` 透传（覆盖 `loop_isolated_client=True` 模式）；
- 随 `markdown-kit` 全生态锁步统一升版至 `0.7.3`。

## [0.7.2] - 2026-12-17

- 随 `markdown-kit` 全生态锁步统一升版至 `0.7.2`。

## [0.7.1] - 2026-12-17

- 新增纯函数 `build_render_payload()`，并在 `MorphdocClient` 中增加构造级默认预设（`default_theme` / `locked_theme` / `default_margins` / `default_export_config` / `default_echarts_auto_polish` / `default_mermaid_auto_fallback`）及按事件循环隔离复用的 `loop_isolated_client` 选项；
- 加固 `loop_isolated_client=True` 多事件循环与多线程生命周期：引入 `threading.RLock()`、主动淘汰已关闭事件循环映射打破循环引用、同步止损释放已关闭循环底层套接字并安全投递活跃跨循环关闭；
- `get_capabilities(fallback_on_404=...)` 支持 404 回退，新增 `supports_async_jobs()` 异步任务端点探测；
- 随 `markdown-kit` 全生态锁步统一升版至 `0.7.1`。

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
