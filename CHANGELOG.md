# 更新日志（CHANGELOG）

## [0.1.0] - 2026-12-11

### 新增
- 发布 `tidaltolabs-morphdoc` 首个正式版本，提供零 Agent 依赖的 `MorphdocClient` 异步 HTTP SDK；
- 完整支持 `morphdoc-server` 健康探活、能力查询、排版主题白名单过滤与边距归一化、同源分页预览 HTML、可搜索矢量 PDF（含 `%PDF-` 魔数校验）、DOCX（含 ZIP 魔数校验）以及 `/api/v1/jobs` 异步渲染任务管理；
- 提供公开 `RenderRequest.to_payload()` 与向后兼容别名 `PdfRenderClient` / `PdfRenderRequest`。
