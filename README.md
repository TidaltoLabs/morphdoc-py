# tidaltolabs-morphdoc (`morphdoc-py`)

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

`TidaltoLabs/morphdoc-server` 的官方异步 Python SDK（PEP 420 原生命名空间包 `tidaltolabs.morphdoc`，当前锁步版本 `0.8.1`），**零 Agent 框架依赖**（仅依赖 `httpx>=0.27,<1.0`），为任意 Python 后端或 `agent-kit` 提供同源分页预览 HTML、矢量 PDF、DOCX 导出、Mermaid/ECharts 高清超分出图与异步任务渲染能力。

## 核心能力

- **轻量零 Agent 耦合**：仅依赖 `httpx>=0.27,<1.0`，可独立用于 FastAPI / Django / Celery / 脚本服务；
- **全端点契约覆盖**：支持 `/health/ready`、`/api/v1/capabilities`、`/api/v1/themes`、`/api/v1/render/preview-html`、`/api/v1/render/pdf`、`/api/v1/render/docx`、`/api/v1/render/mermaid`、`/api/v1/render/echarts`、`/api/v1/validate/mermaid`、`/api/v1/validate/echarts` 与 `/api/v1/jobs`；
- **Mermaid & ECharts 超分图像直出与校验（`0.6.0` 新增）**：支持 `render_mermaid()` / `render_echarts()` 输出超分 PNG/WebP/JPEG/SVG 并校检 PNG/WebP/JPEG/SVG 魔数，提供 `validate_mermaid()` / `validate_echarts()` 零浏览器预检；
- **O(N) 预览回环资产安全净化（`0.1.1` 新增）**：内置线性状态机 `strip_loopback_assets(html)`，自动剔除指向 `127.0.0.1` / `localhost` / `[::1]` `/renderer/assets/` 的静态样式表/字体链接与内联规则，且精准跳过 `<script>` / `<pre>` / `<code>` / `<textarea>` 正文区块；
- **二进制魔数强校与路径防注入**：强制校验 `%PDF-` 与 OOXML ZIP `PK\x03\x04` 魔数，`normalize_pdf_filename` / `normalize_docx_filename` 清洗非法路径字符，透明向后兼容 `PdfRenderClient` / `PdfRenderRequest` 别名导出。

## 安装

```bash
pip install "tidaltolabs-morphdoc>=0.8.1,<1.0"
# 或使用 uv
uv add "tidaltolabs-morphdoc>=0.8.1,<1.0"
```

## 快速开始

```python
import asyncio
from tidaltolabs.morphdoc import MorphdocClient, RenderRequest

async def main() -> None:
    async with MorphdocClient(
        "http://report-pdf-service:3000",
        api_key="your-key",
        strip_loopback_assets=True,
    ) as client:
        ready = await client.health_check()
        themes = await client.list_themes(allowed_theme_ids=("formal-feasibility", "slate"))
        preview = await client.render_preview_html(
            RenderRequest(markdown="# 季度运营分析\n\n核心结论……", title="季度报告", theme="formal-feasibility")
        )
        pdf = await client.render_pdf_artifact(
            RenderRequest(markdown="# 季度运营分析\n\n核心结论……", title="季度报告", theme="formal-feasibility", include_cover=True)
        )
        print(ready, len(themes), preview.page_count, pdf.file_name, len(pdf.pdf_bytes))

# asyncio.run(main())
```

## 文档导航

| 文档 | 内容摘要 | 适用读者 |
|---|---|---|
| [使用指南](docs/guide.md) | 连接池复用、异步长耗时 Job 提交与轮询、预览回环清理与主题筛选 | 后端接入工程师 |
| [完整 API 与参数参考](docs/api-reference.md) | `MorphdocClient` 全方法签名、`RenderRequest` 全字段、产物模型、`strip_loopback_assets` 与 `MorphdocError` | SDK 深度使用研发 |
| [跨仓对接契约](docs/integration.md) | 与 `agent-plugins[pdf]`、`agent-plugins[report]` 及 `morphdoc-server` 的接口对齐与迁移说明 | 全栈集成研发 |

## 本地验证

```bash
uv run --extra dev ruff check .
uv run --extra dev mypy src tests
uv run --extra dev pytest --cov=tidaltolabs.morphdoc --cov-fail-under=85 -q
```

## 开源协议

[Apache-2.0](LICENSE)
