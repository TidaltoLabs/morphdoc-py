# morphdoc-py 跨仓对接与集成契约

`morphdoc-py` 是 `TidaltoLabs/markdown-kit` 与 `TidaltoLabs/agent-kit`（特别是 `agent-plugins[pdf]` 与 `agent-plugins[report]`）之间唯一的 Python 排版渲染接缝包。

---

## 1. 上下游协作拓扑

```mermaid
flowchart LR
    AP["agent-plugins[pdf/report] (PdfRenderClient / DeepReportExecutor)"] -- "委托" --> MD["tidaltolabs-morphdoc>=0.8.1,<1.0 (MorphdocClient / strip_loopback_assets)"]
    MD -- "HTTP/JSON + 二进制魔数校验" --> SRV["morphdoc-server (paging-pdf + paging-engine + markdown-themes)"]
    MD -- "PreviewHtmlArtifact (纯净 HTML)" --> FE["业务前端 / agent-web-demo iframe"]
```

---

## 2. 对接 `agent-plugins[pdf]` 与 `agent-plugins[report]`

1. **统一回环清洗状态机**：
   - `agent-plugins` 中的 `PdfRenderClient` 已声明硬依赖 `tidaltolabs-morphdoc>=0.8.1,<1.0` 并直接透传 `strip_loopback_assets=True`，不再通过反射探测参数或维护自研正则，完全复用 `morphdoc.strip_loopback_assets` 状态机保证浏览器预览安全性。
2. **零额外转换的负载构建**：
   - `agent-plugins` 通过 `RenderRequest(...).to_payload()` 与主题锁定策略（`locked_theme`）向 `MorphdocClient` 发起预览或 PDF 渲染，直接拿到 `PdfArtifact` / `PreviewHtmlArtifact` 给异步任务存储与交付。
3. **DOCX 渲染扩展口**：
   - `MorphdocClient.render_docx_artifact` 与服务端 `markdown-docx` 无缝对应，未来上层报告插件支持直接导出 Word 时可零改动复用本客户端。
