# tidaltolabs-morphdoc

`TidaltoLabs/morphdoc-server` 的官方异步 Python SDK，零 Agent 框架依赖，仅依赖 `httpx`，供任意 Python 后端、FastAPI/Django 服务或脚本直接调用同源分页预览、矢量 PDF、DOCX 与异步渲染任务接口。

## 安装

```bash
pip install tidaltolabs-morphdoc
```

## 快速开始

```python
import asyncio
from tidaltolabs.morphdoc import MorphdocClient, RenderRequest

async def main() -> None:
    async with MorphdocClient("http://report-pdf-service:3000", api_key="your-key") as client:
        ready = await client.health_check()
        themes = await client.list_themes(allowed_theme_ids=("formal-feasibility", "slate"))
        pdf = await client.render_pdf_artifact(
            RenderRequest(
                markdown="# 专项分析报告\n\n正文内容……",
                title="季度运营分析报告",
                theme="formal-feasibility",
                include_cover=True,
            )
        )
        print(ready, len(themes), pdf.file_name, pdf.page_count, len(pdf.pdf_bytes))

asyncio.run(main())
```

## 核心能力

- **零 Agent 依赖**：仅需 `httpx>=0.27`，可被任何常规 Python 服务单独引入；
- **完整契约覆盖**：支持 `/health/ready`、`/api/v1/capabilities`、`/api/v1/themes`、`/api/v1/render/preview-html`、`/api/v1/render/pdf`、`/api/v1/render/docx` 与 `/api/v1/jobs` 全套端点；
- **产物与安全护栏**：内建 `%PDF-` / OOXML ZIP `PK\x03\x04` 魔数强校验、文件名路径注入清洗与可重试错误码映射（`MorphdocError`）。

## 许可证

[Apache-2.0](LICENSE)
