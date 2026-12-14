"""tidaltolabs-morphdoc 异步客户端、请求构造与异常映射单元测试。"""

from __future__ import annotations

import json

import httpx
import pytest

from tidaltolabs.morphdoc import (
    DEFAULT_MARGINS,
    MorphdocClient,
    MorphdocError,
    PdfRenderClient,
    PdfRenderRequest,
    RenderRequest,
    normalize_docx_filename,
    normalize_pdf_filename,
    normalize_themes_payload,
    strip_loopback_assets,
)


def test_filename_and_payload_helpers() -> None:
    """验证文件名清洗、默认边距、可选 theme 省略与全量请求载荷构造。"""
    assert normalize_pdf_filename("深度分析.md") == "深度分析.pdf"
    assert normalize_pdf_filename("a/b:c*?.pdf") == "a_b_c__.pdf"
    assert normalize_pdf_filename("", "项目周报") == "项目周报.pdf"
    assert normalize_docx_filename("可研报告.md") == "可研报告.docx"

    req = RenderRequest(
        markdown="# 标题",
        title="月度运营分析",
        theme="",
        orientation="landscape",
        margins=DEFAULT_MARGINS,
        include_cover=True,
        scale=1.1,
        export_config={"echartsTheme": "aurora-glass"},
        echarts_auto_polish=True,
        mermaid_auto_fallback=True,
        extra_css="body { color: #111; }",
        header_text="页眉",
        footer_text="页脚",
    )
    omit_payload = req.to_payload(omit_empty_theme=True)
    assert "theme" not in omit_payload
    assert omit_payload["fileName"] == "月度运营分析.pdf"
    assert omit_payload["orientation"] == "landscape"
    assert omit_payload["includeCover"] is True
    assert omit_payload["echartsAutoPolish"] is True
    assert omit_payload["mermaidAutoFallback"] is True
    assert omit_payload["extraCss"] == "body { color: #111; }"

    full_payload = req.to_payload(omit_empty_theme=False, default_ext="docx")
    assert full_payload["theme"] == "formal-report"
    assert full_payload["fileName"] == "月度运营分析.docx"

    assert PdfRenderClient is MorphdocClient
    assert PdfRenderRequest is RenderRequest


def test_normalize_themes_payload() -> None:
    """验证主题白名单过滤、按顺序重排与 pageDefaults.margins 回退解析。"""
    raw = [
        {"id": "extra", "name": "其他"},
        {
            "id": "slate",
            "name": "石板蓝灰",
            "pageDefaults": {"margins": {"top": "18mm"}},
            "compatibleProfiles": ["project-report"],
        },
        {
            "id": "formal-feasibility",
            "name": "可研正式版",
            "defaultMargins": {"top": "20mm", "left": "18mm"},
            "defaultCover": True,
        },
        {"id": "formal-feasibility", "name": "重复项"},
    ]
    out = normalize_themes_payload(raw, allowed_theme_ids=("formal-feasibility", "slate"))
    assert [item["id"] for item in out] == ["formal-feasibility", "slate"]
    assert out[0]["defaultCover"] is True
    assert out[0]["defaultMargins"]["top"] == "20mm"
    assert out[1]["defaultMargins"]["top"] == "18mm"
    assert out[1]["defaultMargins"]["right"] == "16mm"


async def test_client_health_capabilities_themes_and_preview() -> None:
    """验证健康探活、能力声明、主题筛选与同源分页 HTML 预览。"""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer sec-key"
        assert request.headers.get("x-api-key") == "sec-key"
        if request.url.path == "/health/ready":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/api/v1/capabilities":
            return httpx.Response(200, json={"service": "morphdoc-server", "formats": ["pdf", "docx"]})
        if request.url.path == "/api/v1/themes":
            return httpx.Response(
                200,
                json={"themes": [{"id": "slate", "name": "Slate"}, {"id": "formal-report", "name": "Formal"}]},
            )
        if request.url.path == "/api/v1/render/preview-html":
            body = json.loads(request.content.decode("utf-8"))
            assert body["paperSize"] == "A4"
            return httpx.Response(
                200,
                json={
                    "html": "<html><body>预览页</body></html>",
                    "pageCount": 3,
                    "bodyPageCount": 2,
                    "themeId": "slate",
                    "renderMs": 85,
                    "blockedRequests": 0,
                    "diagnostics": [{"type": "info"}],
                },
            )
        return httpx.Response(404)

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with MorphdocClient(
        "https://morphdoc.local",
        api_key="sec-key",
        http_client=async_http,
        max_concurrency=2,
    ) as cli:
        assert await cli.health_check() is True
        caps = await cli.get_capabilities()
        assert caps["service"] == "morphdoc-server"
        themes = await cli.list_themes(allowed_theme_ids=("formal-report", "slate"))
        assert [t["id"] for t in themes] == ["formal-report", "slate"]
        preview = await cli.render_preview_html(RenderRequest(markdown="# Hi", theme="slate"))
        assert preview.page_count == 3
        assert preview.body_page_count == 2
        assert preview.theme_id == "slate"
        assert len(preview.diagnostics) == 1
    await async_http.aclose()


async def test_client_pdf_docx_and_jobs_lifecycle() -> None:
    """验证 PDF/DOCX 渲染魔数校验与异步 Job 全生命周期。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/render/pdf":
            return httpx.Response(
                200,
                content=b"%PDF-1.7\n...",
                headers={
                    "x-page-count": "5",
                    "x-body-page-count": "4",
                    "x-theme-id": "formal-feasibility",
                    "x-render-ms": "210",
                },
            )
        if request.url.path == "/api/v1/render/docx":
            return httpx.Response(
                200,
                content=b"PK\x03\x04docx-zip",
                headers={"x-theme-id": "slate", "x-render-ms": "120"},
            )
        if request.url.path == "/api/v1/jobs" and request.method == "POST":
            return httpx.Response(
                202,
                json={"jobId": "job_123", "status": "queued", "outputFormat": "pdf", "themeId": "slate"},
            )
        if request.url.path == "/api/v1/jobs/job_123" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "jobId": "job_123",
                    "status": "succeeded",
                    "outputFormat": "pdf",
                    "themeId": "slate",
                    "artifact": {"downloadUrl": "/api/v1/jobs/job_123/artifact"},
                },
            )
        if request.url.path == "/api/v1/jobs/job_123/artifact":
            assert request.url.query == b"consume=false"
            return httpx.Response(200, content=b"%PDF-1.7\nasync")
        if request.url.path == "/api/v1/jobs/job_123" and request.method == "DELETE":
            return httpx.Response(200, json={"cancelled": True})
        return httpx.Response(404)

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cli = MorphdocClient("https://morphdoc.local", http_client=async_http)

    pdf_art = await cli.render_pdf_artifact(RenderRequest(markdown="# 测试", title="年度汇报"))
    assert pdf_art.file_name == "年度汇报.pdf"
    assert pdf_art.page_count == 5
    assert pdf_art.body_page_count == 4
    assert await cli.render_pdf(RenderRequest(markdown="# 测试")) == b"%PDF-1.7\n..."

    docx_art = await cli.render_docx_artifact(RenderRequest(markdown="# Word"))
    assert docx_art.file_name == "专项报告.docx"
    assert docx_art.docx_bytes.startswith(b"PK\x03\x04")

    job = await cli.submit_job(RenderRequest(markdown="# Async"), output_format="pdf")
    assert job.job_id == "job_123"
    detail = await cli.get_job("job_123")
    assert detail.status == "succeeded"
    assert detail.download_url == "/api/v1/jobs/job_123/artifact"
    blob = await cli.download_job_artifact("job_123", consume=False)
    assert blob.startswith(b"%PDF-1.7")
    del_res = await cli.cancel_job("job_123")
    assert del_res["cancelled"] is True
    await async_http.aclose()


@pytest.mark.parametrize(
    ("status_code", "expected_code", "expected_http", "retryable"),
    [
        (400, "MORPHDOC_INVALID_PARAMS", 400, False),
        (401, "MORPHDOC_UNAUTHORIZED", 401, False),
        (404, "MORPHDOC_NOT_FOUND", 404, False),
        (413, "MORPHDOC_PAYLOAD_TOO_LARGE", 413, False),
        (422, "MORPHDOC_INVALID_PARAMS", 400, False),
        (429, "MORPHDOC_QUEUE_FULL", 429, True),
        (502, "MORPHDOC_RENDER_FAILED", 502, True),
        (504, "MORPHDOC_RENDER_TIMEOUT", 504, True),
    ],
)
async def test_client_error_mapping(
    status_code: int,
    expected_code: str,
    expected_http: int,
    retryable: bool,
) -> None:
    """验证各类上游 HTTP 状态码精确映射为 MorphdocError 与可重试标记。"""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"message": f"err-{status_code}"})

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cli = MorphdocClient("https://morphdoc.local", http_client=async_http)
    with pytest.raises(MorphdocError) as exc_info:
        await cli.render_pdf(RenderRequest(markdown="# Error"))
    err = exc_info.value
    assert err.error_code == expected_code
    assert err.status_code == expected_http
    assert err.retryable is retryable
    await async_http.aclose()


async def test_client_network_timeout_and_invalid_artifacts() -> None:
    """验证超时、网络错误、非法 PDF/DOCX 魔数、主题静态兜底行为。"""

    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    async_timeout = httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler))
    cli_timeout = MorphdocClient("https://morphdoc.local", http_client=async_timeout)
    assert await cli_timeout.health_check() is False
    fallback = await cli_timeout.list_themes(fallback_themes=[{"id": "slate", "name": "Slate"}])
    assert fallback == [{"id": "slate", "name": "Slate"}]
    with pytest.raises(MorphdocError) as exc_to:
        await cli_timeout.render_pdf(RenderRequest(markdown="# Timeout"))
    assert exc_to.value.error_code == "MORPHDOC_RENDER_TIMEOUT"
    assert exc_to.value.retryable is True
    await async_timeout.aclose()

    def bad_artifact_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/render/pdf":
            return httpx.Response(200, content=b"NOT_A_PDF")
        if request.url.path == "/api/v1/render/docx":
            return httpx.Response(200, content=b"NOT_A_ZIP")
        return httpx.Response(200, json={"html": ""})

    async_bad = httpx.AsyncClient(transport=httpx.MockTransport(bad_artifact_handler))
    cli_bad = MorphdocClient("https://morphdoc.local", http_client=async_bad)
    with pytest.raises(MorphdocError, match="MORPHDOC_INVALID_ARTIFACT"):
        await cli_bad.render_pdf(RenderRequest(markdown="# Bad PDF"))
    with pytest.raises(MorphdocError, match="MORPHDOC_INVALID_ARTIFACT"):
        await cli_bad.render_docx_artifact(RenderRequest(markdown="# Bad DOCX"))
    with pytest.raises(MorphdocError, match="MORPHDOC_INVALID_ARTIFACT"):
        await cli_bad.render_preview_html(RenderRequest(markdown="# Empty HTML"))
    await async_bad.aclose()


def test_strip_loopback_assets_precision() -> None:
    """验证环回 /renderer/assets/ 清理覆盖多种地址且绝不误伤 Data URI、CDN、相对路径与正文文本。"""
    sample = (
        "<html><head>"
        "<link rel=\"stylesheet\" href=\"http://127.0.0.1:3000/renderer/assets/themes/slate.css\">"
        "<link rel=stylesheet href=http://127.0.0.1:3000/renderer/assets/unquoted.css>"
        "<link data-href=\"http://127.0.0.1:3000/renderer/assets/keep-data.css\">"
        "<link rel=\"stylesheet\" href=\"https://cdn.example.com/renderer/assets/keep.css\">"
        "<link rel=\"stylesheet\" href=\"http://127.0.0.1.evil.com/renderer/assets/evil.css\">"
        "<link rel=\"stylesheet\" href=\"/renderer/assets/local.css\">"
        "<style>"
        "@import url(\"http://127.0.0.1:3000/renderer/assets/import1.css\");"
        "@import \"http://localhost:3000/renderer/assets/import2.css\";"
        "@font-face{font-family:'F';src:url('http://127.0.0.1:3000/renderer/assets/shared/font.woff2');}"
        "@font-face{font-family:'L';src:url(\"https://localhost:8443/renderer/assets/a.woff2\")}"
        "@font-face{font-family:'V6';src:url(http://[::1]:9000/renderer/assets/v6.woff2)}"
        "@font-face{font-family:'Data';src:url('data:font/woff2;base64,AAA')}"
        ".bg{background-image:url('http://localhost/renderer/assets/bg.png');}"
        ".safe{background-image:url('/static/logo.png');}"
        "</style></head><body>"
        "<div style=\"background:url('http://127.0.0.1:3000/renderer/assets/in.png')\"></div>"
        "<p>文本 @font-face { 示例 url('http://127.0.0.1:3000/renderer/assets/doc.woff2')</p>"
        "<p>测试正文链接 http://127.0.0.1:3000/renderer/assets/doc 与 http://127.0.0.1:8080/api</p>"
        "<code>background:url('http://127.0.0.1:3000/renderer/assets/code.png')</code>"
        "<script>const s = \"<link href='http://127.0.0.1:3000/renderer/assets/js.css'>\";</script>"
        "<a href=\"http://127.0.0.1:8080/other\">保留链接</a>"
        "</body></html>"
    )
    cleaned = strip_loopback_assets(sample)
    assert "themes/slate.css" not in cleaned
    assert "unquoted.css" not in cleaned
    assert "import1.css" not in cleaned
    assert "import2.css" not in cleaned
    assert "@import none" not in cleaned
    assert "shared/font.woff2" not in cleaned
    assert "localhost:8443/renderer/assets/a.woff2" not in cleaned
    assert "[::1]:9000/renderer/assets/v6.woff2" not in cleaned
    assert "in.png" not in cleaned
    assert "background-image:none;" in cleaned
    # 防误伤校验（data-href、伪造域名、CDN、Data URI、正文、code、script、未闭合文本）
    assert "keep-data.css" in cleaned
    assert "127.0.0.1.evil.com/renderer/assets/evil.css" in cleaned
    assert "https://cdn.example.com/renderer/assets/keep.css" in cleaned
    assert "href=\"/renderer/assets/local.css\"" in cleaned
    assert "data:font/woff2;base64,AAA" in cleaned
    assert "/static/logo.png" in cleaned
    assert "文本 @font-face { 示例 url('http://127.0.0.1:3000/renderer/assets/doc.woff2')" in cleaned
    assert "<code>background:url('http://127.0.0.1:3000/renderer/assets/code.png')</code>" in cleaned
    assert "<script>const s = \"<link href='http://127.0.0.1:3000/renderer/assets/js.css'>\";</script>" in cleaned
    assert "测试正文链接 http://127.0.0.1:3000/renderer/assets/doc 与 http://127.0.0.1:8080/api" in cleaned
    assert "http://127.0.0.1:8080/other" in cleaned
    assert strip_loopback_assets("") == ""

    # 防 ReDoS 线性性能验证（大量未闭合结构与空白串下仍在毫秒级完成）
    huge_unclosed = "<style>@font-face {" + "http://127.0.0.1/renderer/assets/a " * 2000 + "</style>"
    assert "http://127.0.0.1/renderer/assets/a" in strip_loopback_assets(huge_unclosed)
    huge_url_spaces = "<style>http://127.0.0.1/renderer/assets/x url(" + (" " * 4000) + "</style>"
    assert "url(" in strip_loopback_assets(huge_url_spaces)


async def test_client_strip_loopback_assets_switches() -> None:
    """验证 MorphdocClient 默认启用环回清洗并支持实例级与单次调用级关闭及空白拦截。"""
    raw_html = (
        "<html><style>@font-face{src:url('http://127.0.0.1:3100/renderer/assets/x.woff2')}</style>"
        "<body>OK</body></html>"
    )
    only_loopback_link = "<link rel=\"stylesheet\" href=\"http://127.0.0.1:3100/renderer/assets/only.css\">"

    mode = {"payload": raw_html}

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"html": mode["payload"], "pageCount": 1})

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cli_default = MorphdocClient("https://morphdoc.local", http_client=async_http)
    art1 = await cli_default.render_preview_html(RenderRequest(markdown="# Hi"))
    assert "127.0.0.1:3100" not in art1.html
    assert "<body>OK</body>" in art1.html

    art2 = await cli_default.render_preview_html(RenderRequest(markdown="# Hi"), strip_loopback=False)
    assert "127.0.0.1:3100" in art2.html

    cli_disabled = MorphdocClient(
        "https://morphdoc.local",
        http_client=async_http,
        strip_loopback_assets=False,
    )
    art3 = await cli_disabled.render_preview_html(RenderRequest(markdown="# Hi"))
    assert "127.0.0.1:3100" in art3.html
    art4 = await cli_disabled.render_preview_html(RenderRequest(markdown="# Hi"), strip_loopback=True)
    assert "127.0.0.1:3100" not in art4.html

    mode["payload"] = only_loopback_link
    with pytest.raises(MorphdocError, match="MORPHDOC_INVALID_ARTIFACT"):
        await cli_default.render_preview_html(RenderRequest(markdown="# Only loopback"))

    mode["payload"] = "   \n  "
    with pytest.raises(MorphdocError, match="MORPHDOC_INVALID_ARTIFACT"):
        await cli_disabled.render_preview_html(RenderRequest(markdown="# Blank"))
    await async_http.aclose()
