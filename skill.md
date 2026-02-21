# Google Earth Pro NetworkLink + MCP（STDIO）开发心得

> 目标：用 **MCP Server** 生成/更新 **KML**，再用 **Google Earth Pro 的 NetworkLink** 从本地 HTTP 拉取 `live.kml`，实现“Earth Pro 被模型驱动刷新显示”。

## 关键认知

- **Earth Pro 没有原生 MCP / 场景读写 API**：现实可行路径是“模型→MCP tools→服务端生成 KML→Earth Pro NetworkLink 拉取”。
- NetworkLink 的价值是“**只加载一次 bootstrap**，后续内容可由服务端随时更新”，Earth Pro 按策略自动刷新。
- 视图驱动生成的核心是：`viewRefreshMode=onStop/onRegion` + `viewFormat` 让 Earth Pro 把 BBOX/Camera 等参数带回服务器（本 repo 先实现了 BBOX 解析与记录）。

## 实现分层（推荐结构）

1) **State（持久化 + 线程安全）**
   - 用一个 `State` 对象保存：
     - refresh 配置（refreshMode/interval、viewRefreshMode/time/format）
     - `minRefreshPeriod_s`（服务端节流）
     - `custom_kml_document_xml`（整包 `<Document>` 覆盖模式）
     - `features`（结构化要素集合：Placemark/LineString/Polygon）
     - `last_view`（最近一次 `/live.kml` 请求里带回的视图参数/BBOX）
   - 线程模型：HTTP server 线程 + MCP stdio 主线程并发读写 state，务必用锁。
   - 持久化：每次写入后保存到 `state.json`（便于重启后保留内容）。

2) **KML 渲染（纯函数）**
   - `bootstrap.kml`：只包含一个 `<NetworkLink>` 指向 `/live.kml`。
   - `live.kml`：返回 `<NetworkLinkControl><minRefreshPeriod>...</minRefreshPeriod></NetworkLinkControl>` + `<Document>...</Document>`。
   - 增量 Update（`NetworkLinkControl/Update`）很强但复杂：MVP 先用全量刷新。
   - **ID 约束**：Placemark 的 `id` 建议限制到简单安全的 XML id 子集（例如 `^[A-Za-z_][A-Za-z0-9_.-]*$`），避免 Earth Pro 解析/Update targetId 时踩坑。

3) **HTTP KML Feed（127.0.0.1 only）**
   - 端点最少两条：
     - `GET /bootstrap.kml`
     - `GET /live.kml`
   - 建议：
     - `Content-Type: application/vnd.google-earth.kml+xml; charset=utf-8`
     - `Cache-Control: no-store`（避免本地缓存导致“看起来不刷新”）
     - 用 `ThreadingMixIn` 支持并发请求。
   - 视图参数：
     - `viewRefreshMode` 非 `never` 时，Earth Pro 会把 `viewFormat` 的占位符替换后拼到 query string；
     - 如果 `viewFormat` 没写且 `onStop`，通常会附加 `BBOX=...`（不同版本行为会有差异，服务端要容错）。
     - **注意**：如果 NetworkLink 的 `href` 是本地文件路径，`viewFormat/httpQuery` 不生效；做本地集成优先用 `http://127.0.0.1:...`。

4) **MCP Server（STDIO）**
   - 选型：Python 的 `mcp` 包内置 `FastMCP`，`mcp.run(transport="stdio")` 可直接跑。
   - Tool 入参建议用“**普通函数参数**”而不是“单个 Pydantic model 参数”：
     - FastMCP 会根据函数签名生成 JSON Schema；
     - 用普通参数更符合 MCP client 的调用习惯，也更少踩序列化/校验边界。
   - 错误返回建议统一结构：`{ok:false, error:{code,message,...}}`，便于客户端稳定处理。

## NetworkLink 刷新策略（经验）

- 时间刷新（最稳）：`refreshMode=onInterval` + `refreshInterval=1~5s`。
- 视图刷新（高级）：`viewRefreshMode=onStop` + `viewRefreshTime=0.3~1.0s` + `viewFormat=BBOX=[bboxWest],[bboxSouth],[bboxEast],[bboxNorth]`。
- 服务端节流：即使客户端/用户把 interval 设很小，也要通过 `NetworkLinkControl/minRefreshPeriod` 限制最低刷新频率，避免 CPU 飙升和 Earth Pro 卡顿。

## 安全默认（本地集成底线）

- HTTP 只监听 `127.0.0.1`（避免局域网访问）。
- 文件写入工具必须有 **write root** 限制（只允许写到受控目录，例如 `~/.gearth-mcp/`）。
- 不要回显/暴露用户本机的敏感路径、文件列表等；工具只做 KML 相关最小能力。

## 调试技巧

- 不开 Earth Pro 也能验证：
  - `curl http://127.0.0.1:8765/bootstrap.kml`
  - `curl "http://127.0.0.1:8765/live.kml?BBOX=-122.5,37.7,-122.3,37.85"`
- Earth Pro 侧常见“没刷新”原因：
  - 被缓存：加 `Cache-Control: no-store`，或在 KML 里用 `onExpire/expires`。
  - 刷新间隔被节流：服务端 `minRefreshPeriod` 生效。
  - NetworkLink 指向本地文件：导致 view 参数不回传。
  - **内容为空**：`live.kml` 只有 `<Document>` 没有 `<Placemark>` 时，看起来就像“没动”；先用 tool 写入一个点再验证。

### 本次踩坑记录（2026-02-21）

- **Python 3.10 的时区坑**：`datetime.UTC` 仅在 Python 3.11+ 存在；3.10 需要用 `datetime.timezone.utc`（否则启动时报 `AttributeError: module 'datetime' has no attribute 'UTC'`）。
- **STDIO 不是给人手打的**：FastMCP 的 `transport="stdio"` 期望 stdin 每行都是 JSON-RPC；在终端里按回车会送入 `\n`，触发 `Invalid JSON: EOF`。
  - 解决：不要在交互终端里“手动输入”；让 Codex/Gemini 作为 MCP client 启动它。
  - 兜底（便于人肉调试）：stdio reader 忽略空行/非 JSON（仅在 `isatty()` 时启用）。
- **“不动”但其实在刷新**：看终端 HTTP access log 是否有 `GET /live.kml 200`；如果有，说明 NetworkLink 工作正常，下一步就检查 `live.kml` 是否确实包含要素。
- **bootstrap 也可能带 query**：Earth Pro 有时会请求 `/bootstrap.kml?BBOX=...`（即便你没启用 view refresh）；服务端对未知 query 要容错/忽略即可。
- **curl 502 / 走代理**：如果环境变量里有 `http_proxy/https_proxy/all_proxy`，`curl http://127.0.0.1:8765/...` 可能被代理接管导致 502；用 `curl --noproxy '*' ...` 直连本机。
- **端口被占用**：`OSError: [Errno 48] Address already in use` → `lsof -nP -iTCP:8765 -sTCP:LISTEN` 找 PID 后 kill，或换端口。

### 用 Python 作为 MCP client 驱动（用于本地自测）

当你需要“模型/客户端调用 tool”来更新 KML（而不是只看 HTTP）时，可用 mcp 自带的 stdio client 做最小驱动：

```bash
python3 - <<'PY'
import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

async def main():
    params = StdioServerParameters(command="python3", args=["-m","gearth_mcp","--port","8765"])
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            await session.call_tool("gearth.feature.add_placemark", {
                "id":"pm_demo",
                "lon":-118.4483, "lat":33.9776, "alt":0,
                "name":"Fisherman's Village (LA)",
                "description":"Double-click to fly here.",
                "style":{"label_scale":1.2},
            })
            print("ok")

anyio.run(main)
PY
```

## 这份 repo 的最小落地形态（对照）

- `gearth_mcp/state.py`：state + 持久化
- `gearth_mcp/kml.py`：bootstrap/live + 要素渲染
- `gearth_mcp/http_kml.py`：本地 HTTP feed + BBOX 解析记录
- `gearth_mcp/app.py`：FastMCP tools + 启动 HTTP + stdio transport
- `README.md`：启动与 Earth Pro 配置入口
