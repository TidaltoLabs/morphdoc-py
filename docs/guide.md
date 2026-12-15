# morphdoc-py 使用指南

本指南介绍 `tidaltolabs-morphdoc`（`0.1.1`）在服务端连接治理、HTML 预览净化及异步任务模式下的使用方式。

---

## 1. 客户端实例生命周期与并发限流

- **`async with MorphdocClient(...)` 或显式 `await client.aclose()`**：内部维护 `httpx.AsyncClient`（若未通过 `http_client=` 注入外部连接池，则退出时自动关闭）。
- **`max_concurrency`**：当下游 Chromium 无头渲染集群并发有限时，可通过 `MorphdocClient(..., max_concurrency=4)` 自动限制同进程内并发请求数，防止服务端 504 队列雪崩。

---

## 2. 预览 HTML 回环资源安全清洗 (`strip_loopback_assets`)

`morphdoc-server` 容器在开发或内网环境中渲染 HTML 预览时，CSS 可能包含指向容器自身回环端口的资源路径（如 `http://127.0.0.1:3000/renderer/assets/...`）。若直接透传给公网用户的浏览器，会触发请求挂起或阻塞页面加载：

- `MorphdocClient(..., strip_loopback_assets=True)`（默认开启）会在收到预览 HTML 后调用线性 O(N) 状态机 `strip_loopback_assets(html)`：
  - 移除指向 `http(s)://(127.0.0.1|localhost|[::1])(:port)?/renderer/assets/...` 的 `<link rel="stylesheet" ...>` / `<link as="font" ...>` 标签；
  - 清洗 `<style>` 与内联 `style="..."` 属性中的 `@font-face`、`@import`、`url(...)` 回环引用；
  - **状态机保护**：精准识别并跳过 `<script>`、`<pre>`、`<code>`、`<textarea>` 与 HTML 注释内部文本，**绝不误删正文示例代码或配置示范**。
- 也可在单次调用 `render_preview_html(req, strip_loopback=False)` 覆盖默认策略。

---

## 3. 同步直出 vs 异步 Job（`/api/v1/jobs`）

对于页数较多或含复杂图表的长文档：
1. **提交任务**：`job = await client.submit_job(request, output_format="pdf")`（返回 `RenderJobInfo(job_id, status, download_url, ...)`）；
2. **轮询状态**：`info = await client.get_job(job.job_id)`；需要时调用 `await client.cancel_job(job.job_id)` 取消；
3. **下载产物**：`raw_bytes = await client.download_job_artifact(job.job_id, consume=True)`（`consume=True` 可指示服务端在下载后立即回收临时产物）。
