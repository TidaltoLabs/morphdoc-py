"""tidaltolabs-morphdoc 0.7.0 新增契约：深合并、主题锁定、ThemeSummary 与异步任务轮询测试。"""

from __future__ import annotations

import httpx
import pytest

from tidaltolabs.morphdoc import (
    MorphdocClient,
    MorphdocError,
    RenderRequest,
    ThemeSummary,
    deep_merge_config,
    parse_theme_summary,
)


def test_deep_merge_config_and_locked_theme() -> None:
    """验证配置深合并不会篡改原字典，且 locked_theme 优先生效。"""
    base: dict[str, object] = {"echarts": {"theme": "document", "scale": 2}, "margin": "16mm"}
    override: dict[str, object] = {"echarts": {"scale": 3, "width": 800}}
    merged = deep_merge_config(base, override)
    assert merged == {"echarts": {"theme": "document", "scale": 3, "width": 800}, "margin": "16mm"}
    assert merged["echarts"]["scale"] == 3

    req = RenderRequest(
        markdown="# 锁定主题测试",
        theme="slate",
        locked_theme="formal-feasibility",
        export_config=merged,
    )
    payload = req.to_payload(omit_empty_theme=True)
    assert payload["theme"] == "formal-feasibility"
    assert payload["lockedTheme"] == "formal-feasibility"
    assert payload["exportConfig"]["echarts"]["scale"] == 3

    summary = parse_theme_summary(
        {
            "id": "formal-feasibility",
            "name": "可研正式版",
            "compatibleProfiles": ["report"],
            "defaultMargins": {"top": "20mm"},
            "defaultCover": True,
            "locked": True,
        }
    )
    assert isinstance(summary, ThemeSummary)
    assert summary.locked is True
    assert summary.compatible_profiles == ("report",)


async def test_wait_for_job_themes_and_error_mapping() -> None:
    """验证 wait_for_job 轮询完成/失败/超时、强类型主题摘要、魔数校验及状态码映射。"""
    polls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/themes":
            return httpx.Response(200, json={"themes": [{"id": "slate", "name": "Slate"}]})
        if request.url.path == "/api/v1/jobs/job-ok":
            polls["count"] += 1
            status = "running" if polls["count"] == 1 else "completed"
            return httpx.Response(200, json={"jobId": "job-ok", "status": status, "format": "pdf"})
        if request.url.path == "/api/v1/jobs/job-ok/artifact":
            return httpx.Response(200, content=b"%PDF-1.7\n...")
        if request.url.path == "/api/v1/jobs/job-fail":
            return httpx.Response(200, json={"jobId": "job-fail", "status": "failed", "errorMessage": "渲染崩了"})
        if request.url.path == "/api/v1/jobs/job-hang":
            return httpx.Response(200, json={"jobId": "job-hang", "status": "queued"})
        if request.url.path == "/api/v1/jobs/job-403":
            return httpx.Response(403, json={"code": "CUSTOM_FORBIDDEN", "message": "无权查看"})
        if request.url.path == "/api/v1/jobs/job-408":
            return httpx.Response(408, json={})
        return httpx.Response(500)

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with MorphdocClient("https://morphdoc.local", http_client=async_http) as cli:
        summaries = await cli.list_theme_summaries()
        assert len(summaries) == 1 and summaries[0].id == "slate"

        done = await cli.wait_for_job("job-ok", poll_interval_seconds=0.01, timeout_seconds=1.0)
        assert done.status == "completed"
        pdf_bytes = await cli.download_job_artifact("job-ok", expected_format="pdf")
        assert pdf_bytes.startswith(b"%PDF-")

        with pytest.raises(MorphdocError, match="渲染崩了"):
            await cli.wait_for_job("job-fail", poll_interval_seconds=0.01)

        no_raise = await cli.wait_for_job("job-fail", poll_interval_seconds=0.01, raise_on_failure=False)
        assert no_raise.status == "failed"

        with pytest.raises(MorphdocError) as exc_to:
            await cli.wait_for_job("job-hang", poll_interval_seconds=0.02, timeout_seconds=0.05)
        assert exc_to.value.error_code == "MORPHDOC_RENDER_TIMEOUT"

        with pytest.raises(MorphdocError) as exc_403:
            await cli.get_job("job-403")
        assert exc_403.value.error_code == "CUSTOM_FORBIDDEN"
        assert exc_403.value.status_code == 403

        with pytest.raises(MorphdocError) as exc_408:
            await cli.get_job("job-408")
        assert exc_408.value.retryable is True
    await async_http.aclose()
