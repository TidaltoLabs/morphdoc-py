"""tidaltolabs-morphdoc Mermaid/ECharts 单图渲染与零浏览器校验单元测试。"""

from __future__ import annotations

import json

import httpx
import pytest

from tidaltolabs.morphdoc import (
    EChartsRenderRequest,
    MermaidRenderRequest,
    MorphdocClient,
    MorphdocError,
    normalize_asset_filename,
)
from tidaltolabs.morphdoc.models import AssetFormat


def test_asset_requests_and_filename_helpers() -> None:
    """验证资产文件名清洗及 Mermaid / ECharts 载荷构造。"""
    cleaned = normalize_asset_filename("arch/flow:v1?.mmd", default_base="mermaid", target_ext="png")
    assert cleaned == "arch_flow_v1_.png"
    assert normalize_asset_filename("", default_base="chart", target_ext="webp") == "chart.webp"

    mmd_req = MermaidRenderRequest(
        code="flowchart TD\nA-->B",
        theme="midnight-glass",
        layout="elk",
        fit="width",
        format="png",
        preset="im-card",
        width=800,
        height=500,
        output_width=1600,
        output_height=1000,
        scale=2.0,
        padding=20,
        min_width=960,
        background="transparent",
        quality=90,
        font_family="Noto Sans SC",
        font_size="14px",
        file_name="架构图",
    )
    mmd_payload = mmd_req.to_payload()
    assert mmd_payload["theme"] == "midnight-glass"
    assert mmd_payload["outputWidth"] == 1600
    assert mmd_payload["outputHeight"] == 1000
    assert mmd_payload["minWidth"] == 960
    assert mmd_payload["fontFamily"] == "Noto Sans SC"
    assert mmd_payload["fontSize"] == "14px"

    minimal_echarts = EChartsRenderRequest(yaml="version: 1\noption:\n  series: []")
    assert minimal_echarts.to_payload() == {"yaml": "version: 1\noption:\n  series: []"}

    full_echarts = EChartsRenderRequest(
        yaml="version: 1\noption:\n  series:\n    - type: bar\n      data: [1, 2]",
        theme="aurora-glass",
        format="webp",
        preset="hd",
        width=1200,
        height=675,
        output_width=2400,
        output_height=1350,
        scale=2.0,
        padding=16,
        background="#ffffff",
        quality=92,
        auto_expand=False,
        layout_mode="expanded",
        file_name="营收柱图",
    )
    ec_payload = full_echarts.to_payload()
    assert ec_payload["autoExpand"] is False
    assert ec_payload["layoutMode"] == "expanded"
    assert ec_payload["outputWidth"] == 2400


async def test_render_mermaid_and_echarts_with_magic_checks() -> None:
    """验证 render_mermaid / render_echarts 的 PNG/WebP/JPEG/SVG 魔数校验与响应头提取。"""
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    webp_bytes = b"RIFF\x24\x00\x00\x00WEBPVP8 "
    jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF"
    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"></svg>'

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/render/mermaid":
            body = json.loads(request.content.decode("utf-8"))
            fmt = body.get("format", "png")
            content = {
                "png": png_bytes,
                "webp": webp_bytes,
                "jpeg": jpeg_bytes,
                "svg": svg_bytes,
            }[fmt]
            return httpx.Response(
                200,
                content=content,
                headers={
                    "Content-Type": "image/svg+xml" if fmt == "svg" else f"image/{fmt}",
                    "X-Image-Width": "1920",
                    "X-Image-Height": "1080",
                    "X-Image-Scale": "2",
                    "X-Asset-Format": fmt,
                    "X-Theme-Id": body.get("theme", "aurora-glass"),
                    "X-Layout-Used": "elk",
                    "X-Render-Ms": "120",
                    "X-Blocked-Requests": "0",
                },
            )
        if request.url.path == "/api/v1/render/echarts":
            return httpx.Response(
                200,
                content=png_bytes,
                headers={
                    "Content-Type": "image/png",
                    "X-Image-Width": "2400",
                    "X-Image-Height": "1350",
                    "X-Image-Scale": "2",
                    "X-Asset-Format": "png",
                    "X-Theme-Id": "midnight-glass",
                    "X-Render-Ms": "180",
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as hc:
        client = MorphdocClient("http://morphdoc.local", http_client=hc)

        formats: tuple[AssetFormat, ...] = ("png", "webp", "jpeg", "svg")
        for fmt in formats:
            art = await client.render_mermaid(
                MermaidRenderRequest(code="flowchart TD\nA-->B", format=fmt)
            )
            assert art.asset_format == fmt
            assert art.width == 1920
            assert art.height == 1080
            assert art.scale == 2.0
            assert art.layout_used == "elk"
            assert art.file_name.endswith(f".{fmt}")

        ec_art = await client.render_echarts(
            EChartsRenderRequest(yaml="version: 1\noption: {}", theme="midnight-glass")
        )
        assert ec_art.width == 2400
        assert ec_art.height == 1350
        assert ec_art.theme_id == "midnight-glass"


async def test_render_asset_rejects_corrupted_magic_bytes() -> None:
    """验证魔数损坏或非法格式响应触发 MorphdocError。"""
    bad_payloads = [b"", b"NOTPNG", b"RIFF0000XXXX", b"NOJPEG", b"<div>not svg</div>"]
    idx = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal idx
        fmt = ["png", "png", "webp", "jpeg", "svg"][idx]
        data = bad_payloads[idx]
        idx += 1
        return httpx.Response(
            200,
            content=data,
            headers={"X-Asset-Format": fmt, "Content-Type": "application/octet-stream"},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as hc:
        client = MorphdocClient("http://morphdoc.local", http_client=hc)
        for _ in range(len(bad_payloads)):
            with pytest.raises(MorphdocError) as exc_info:
                await client.render_mermaid(MermaidRenderRequest(code="flowchart TD\nA-->B"))
            assert exc_info.value.error_code == "MORPHDOC_INVALID_ARTIFACT"


async def test_validate_mermaid_and_echarts() -> None:
    """验证 validate_mermaid 与 validate_echarts 的正常与错误解析。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/validate/mermaid":
            body = json.loads(request.content.decode("utf-8"))
            assert body["theme"] == "print"
            return httpx.Response(
                200,
                json={
                    "valid": True,
                    "diagramType": "flowchart",
                    "theme": "print",
                    "layout": "elk",
                },
            )
        if request.url.path == "/api/v1/validate/echarts":
            body = json.loads(request.content.decode("utf-8"))
            assert body["outputWidth"] == 2400
            return httpx.Response(
                200,
                json={
                    "valid": False,
                    "code": "INVALID_PROTOCOL",
                    "error": "缺少 option.series",
                    "seriesTypes": ["bar"],
                    "recommendedGeometry": {"outputWidth": 2400, "outputHeight": 1350},
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as hc:
        client = MorphdocClient("http://morphdoc.local", http_client=hc)

        mmd_res = await client.validate_mermaid("flowchart TD\nA-->B", theme="print", layout="elk")
        assert mmd_res.valid is True
        assert mmd_res.diagram_type == "flowchart"
        assert mmd_res.layout == "elk"

        ec_res = await client.validate_echarts(
            "version: 1\noption: {}",
            theme="aurora-glass",
            width=1200,
            height=675,
            output_width=2400,
            output_height=1350,
            scale=2.0,
            padding=16,
            auto_expand=True,
        )
        assert ec_res.valid is False
        assert ec_res.error_code == "INVALID_PROTOCOL"
        assert ec_res.series_types == ("bar",)
        assert ec_res.recommended_geometry == {"outputWidth": 2400, "outputHeight": 1350}
