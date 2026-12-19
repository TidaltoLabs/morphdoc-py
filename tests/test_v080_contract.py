"""morphdoc-py v0.8.0 契约扩展单元测试：主题扩展字段保留、任务进度诊断与渲染开关透传。"""

from __future__ import annotations

import httpx

from tidaltolabs.morphdoc import (
    MorphdocClient,
    RenderRequest,
    build_render_payload,
    normalize_themes_payload,
)


def test_render_request_and_normalize_themes_preserve_v080_fields() -> None:
    payload = build_render_payload(
        RenderRequest(
            markdown="# Hi",
            breaks=True,
            enable_block_styler=False,
        )
    )
    assert payload["breaks"] is True
    assert payload["enableBlockStyler"] is False

    themes = normalize_themes_payload(
        [
            {
                "id": "local-corp",
                "name": "企业主题",
                "bundled": False,
                "source": "local",
                "category": "report",
            }
        ]
    )
    assert themes[0]["id"] == "local-corp"
    assert themes[0]["bundled"] is False
    assert themes[0]["source"] == "local"
    assert themes[0]["category"] == "report"


async def test_client_parses_extended_job_info_fields() -> None:
    def _handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "jobId": "job_080",
                "status": "succeeded",
                "outputFormat": "pdf",
                "themeId": "formal-report",
                "progress": 100,
                "pageCount": 12,
                "renderMs": 850,
                "diagnostics": [{"level": "warn", "code": "FONT_FALLBACK"}],
                "expiresAt": "2026-12-19T08:30:00Z",
                "artifact": {"downloadUrl": "/api/v1/jobs/job_080/artifact"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http:
        client = MorphdocClient(base_url="http://mock.morphdoc", http_client=http)
        info = await client.get_job("job_080")
        assert info.progress == 100
        assert info.page_count == 12
        assert info.render_ms == 850
        assert len(info.diagnostics) == 1
        assert info.expires_at == "2026-12-19T08:30:00Z"
