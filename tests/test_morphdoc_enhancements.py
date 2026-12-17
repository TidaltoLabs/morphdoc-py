"""tidaltolabs-morphdoc 0.7.0 新增契约：深合并、主题锁定、ThemeSummary 与异步任务轮询测试。"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from tidaltolabs.morphdoc import (
    MorphdocClient,
    MorphdocError,
    RenderRequest,
    ThemeSummary,
    build_render_payload,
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


def test_build_render_payload_and_client_presets() -> None:
    """验证 build_render_payload 与客户端构造级默认预设及优先级语义。"""
    cli = MorphdocClient(
        "https://morphdoc.local",
        default_theme="slate",
        default_margins={"top": "18mm", "bottom": "18mm"},
        default_export_config={"echarts": {"theme": "document", "scale": 2}, "footer": {"show": True}},
        default_echarts_auto_polish=True,
        default_mermaid_auto_fallback=False,
    )
    # 1. request 未指定 theme 时回退到 default_theme
    p1 = cli.build_render_payload(
        RenderRequest(
            markdown="# 测试",
            export_config={"echarts": {"scale": 3}},
        )
    )
    assert p1["theme"] == "slate"
    assert p1["margins"] == {"top": "18mm", "bottom": "18mm"}
    assert p1["exportConfig"] == {"echarts": {"theme": "document", "scale": 3}, "footer": {"show": True}}
    assert p1["echartsAutoPolish"] is True
    assert p1["mermaidAutoFallback"] is False

    # 2. request 显式指定 theme / polish / margins 时覆盖客户端默认
    p2 = cli.build_render_payload(
        RenderRequest(
            markdown="# 覆写",
            theme="academic-paper",
            margins={"top": "24mm"},
            echarts_auto_polish=False,
            mermaid_auto_fallback=True,
        )
    )
    assert p2["theme"] == "academic-paper"
    assert p2["margins"] == {"top": "24mm"}
    assert p2["echartsAutoPolish"] is False
    assert p2["mermaidAutoFallback"] is True

    # 3. 客户端 locked_theme 优先级最高
    cli_locked = MorphdocClient(
        "https://morphdoc.local",
        default_theme="slate",
        locked_theme="formal-feasibility",
    )
    p3 = cli_locked.build_render_payload(
        RenderRequest(markdown="# 强制锁", theme="academic-paper", locked_theme="other")
    )
    assert p3["theme"] == "formal-feasibility"
    assert p3["lockedTheme"] == "formal-feasibility"

    # 4. 纯函数无实例依赖构造与显式空串 omit
    p4 = build_render_payload(RenderRequest(markdown="# Bare", theme=""), omit_empty_theme=True)
    assert "theme" not in p4


async def test_capabilities_fallback_and_async_job_negotiation() -> None:
    """验证 404 能力协商回退（兼容 server 0.5.0）、异常 JSON 校验与 supports_async_jobs 各种结构判断。"""
    mode: dict[str, object] = {"caps": 404}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/capabilities":
            if mode["caps"] == 404:
                return httpx.Response(404, json={"message": "not found"})
            if mode["caps"] == "bad-json":
                return httpx.Response(200, content=b"not-json")
            if mode["caps"] == "not-mapping":
                return httpx.Response(200, json=["bad"])
            if mode["caps"] == "v6":
                return httpx.Response(200, json={"service": "morphdoc-server", "asyncJobs": True})
            if mode["caps"] == "async-obj-false":
                return httpx.Response(200, json={"asyncJobs": {"enabled": False}})
            if mode["caps"] == "jobs-bool":
                return httpx.Response(200, json={"asyncJobs": None, "jobs": True})
            if mode["caps"] == "jobs-obj":
                return httpx.Response(200, json={"jobs": {"enabled": False}})
            if mode["caps"] == "empty":
                return httpx.Response(200, json={})
            return httpx.Response(200, json={"service": "morphdoc-server", "features": ["jobs"]})
        return httpx.Response(404)

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with MorphdocClient("https://morphdoc.local", http_client=async_http) as cli:
        with pytest.raises(MorphdocError) as exc_404:
            await cli.get_capabilities()
        assert exc_404.value.status_code == 404

        fallback = await cli.get_capabilities(fallback_on_404=True)
        assert fallback["fallback"] is True
        assert fallback["asyncJobs"] is False
        assert await cli.supports_async_jobs() is False

        mode["caps"] = "bad-json"
        with pytest.raises(MorphdocError, match="MORPHDOC_INVALID_RESPONSE"):
            await cli.get_capabilities()

        mode["caps"] = "not-mapping"
        with pytest.raises(MorphdocError, match="MORPHDOC_INVALID_RESPONSE"):
            await cli.get_capabilities()

        mode["caps"] = "v6"
        assert await cli.supports_async_jobs() is True

        mode["caps"] = "async-obj-false"
        assert await cli.supports_async_jobs() is False

        mode["caps"] = "jobs-bool"
        assert await cli.supports_async_jobs() is True

        mode["caps"] = "jobs-obj"
        assert await cli.supports_async_jobs() is False

        mode["caps"] = "empty"
        assert await cli.supports_async_jobs() is False

        mode["caps"] = "features"
        assert await cli.supports_async_jobs() is True
    await async_http.aclose()


def test_loop_isolated_client_with_semaphore_across_event_loops(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证 loop_isolated_client 与 max_concurrency 联用时在多事件循环并发下无跨 loop 异常。"""
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"service": "morphdoc-server", "asyncJobs": True})

    real_async_client = httpx.AsyncClient

    def _mock_async_client(*args: object, **kwargs: object) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(httpx, "AsyncClient", _mock_async_client)

    cli = MorphdocClient(
        "https://morphdoc.local",
        max_concurrency=1,
        loop_isolated_client=True,
    )
    seen_clients: list[httpx.AsyncClient] = []
    seen_sems: list[asyncio.Semaphore] = []

    async def _run_once() -> None:
        http_client = cli._resolve_http_client()
        sem = cli._resolve_semaphore()
        assert sem is not None
        seen_clients.append(http_client)
        seen_sems.append(sem)
        # 同时并发触发 use_semaphore=True 的真实请求路径，验证不会触发跨 loop Semaphore RuntimeError
        results = await asyncio.gather(
            cli._request("GET", "/api/v1/capabilities", use_semaphore=True),
            cli._request("GET", "/api/v1/capabilities", use_semaphore=True),
            cli.supports_async_jobs(),
        )
        assert results[0].status_code == 200
        assert results[1].status_code == 200
        assert results[2] is True
        await cli.aclose()

    asyncio.run(_run_once())
    asyncio.run(_run_once())
    assert len(seen_clients) == 2
    assert seen_clients[0] is not seen_clients[1]
    assert seen_clients[0].is_closed is True
    assert seen_clients[1].is_closed is True
    assert seen_sems[0] is not seen_sems[1]


def test_loop_isolated_keepalive_no_leak_across_loops_and_threads() -> None:
    """验证真实 HTTP/1.1 keep-alive 多轮 asyncio.run 与多线程并发下无泄漏、无竞态。"""
    import concurrent.futures
    import gc
    import http.server
    import socketserver
    import threading
    import weakref

    class _KeepAliveHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            body = b'{"service":"morphdoc-server","asyncJobs":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            _ = (format, args)

    class _Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    srv = _Server(("127.0.0.1", 0), _KeepAliveHandler)
    port = srv.server_address[1]
    srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
    srv_thread.start()

    try:
        cli = MorphdocClient(
            f"http://127.0.0.1:{port}",
            max_concurrency=2,
            loop_isolated_client=True,
        )
        loop_refs: list[weakref.ref[asyncio.AbstractEventLoop]] = []

        async def _hit() -> bool:
            loop_refs.append(weakref.ref(asyncio.get_running_loop()))
            return await cli.supports_async_jobs()

        # 连续 5 轮独立 asyncio.run，中途不调用 aclose()
        for _ in range(5):
            assert asyncio.run(_hit()) is True

        # 主动淘汰已关闭循环后，驻留条目至多保留最后 1 个，且更早循环可被 GC 回收
        assert len(cli._loop_clients) <= 1
        assert len(cli._loop_sems) <= 1
        gc.collect()
        alive_early_loops = sum(1 for ref in loop_refs[:-1] if ref() is not None)
        assert alive_early_loops == 0

        # 多线程并发调用后再于新线程/循环执行 aclose()
        def _worker() -> bool:
            return asyncio.run(_hit())

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_worker) for _ in range(6)]
            for fut in futs:
                assert fut.result() is True

        asyncio.run(cli.aclose())
        assert len(cli._loop_clients) == 0
        assert len(cli._loop_sems) == 0
    finally:
        srv.shutdown()
        srv.server_close()


def test_http_limits_and_verify_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证单客户端与 loop_isolated_client=True 模式下均透传 http_limits 与 verify。"""
    import ssl

    captured: list[dict[str, Any]] = []
    real_async_client = httpx.AsyncClient

    def _capture_client(*args: object, **kwargs: object) -> httpx.AsyncClient:
        captured.append(dict(kwargs))
        kwargs["transport"] = httpx.MockTransport(lambda _r: httpx.Response(200, json={"service": "morphdoc-server"}))
        kwargs.pop("verify", None)
        return real_async_client(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(httpx, "AsyncClient", _capture_client)
    limits = httpx.Limits(max_connections=16, max_keepalive_connections=8)
    ssl_ctx = ssl.create_default_context()

    cli_single = MorphdocClient(
        "https://morphdoc.local",
        timeout_seconds=12.5,
        http_limits=limits,
        verify=False,
    )
    assert captured[0]["timeout"] == 12.5
    assert captured[0]["limits"] == limits
    assert captured[0]["verify"] is False
    asyncio.run(cli_single.aclose())

    cli_iso = MorphdocClient(
        "https://morphdoc.local",
        loop_isolated_client=True,
        http_limits=limits,
        verify=ssl_ctx,
    )

    async def _use_iso() -> None:
        _ = cli_iso._resolve_http_client()
        await cli_iso.aclose()

    asyncio.run(_use_iso())
    assert captured[1]["limits"] == limits
    assert captured[1]["verify"] is ssl_ctx
