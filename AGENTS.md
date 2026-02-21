Google Earth（尤其是 **Google Earth Pro 桌面版**）本身**没有“原生 MCP（Model Context Protocol）接口**：它没有公开一个让 LLM 直接“读/写场景”的编程 API。可行的做法是：**你自己做一个 MCP Server**，让模型通过 MCP 调用工具去**生成/更新 KML**，再利用 **KML NetworkLink** 让 Google Earth Pro **定时/按视图拉取**这些 KML——这就等价于“给 Google Earth Pro 接了 MCP”。（NetworkLink 的刷新、视图参数、节流等行为都是 KML 标准/Google Earth 支持的能力。） ([Google for Developers][1])

下面先把你问的 3 件事讲清楚，再给你一份可直接落地的 **SPEC Markdown**。

---

## 1) Network Link（KML）到底是什么？怎么“细说”？

### 1.1 它解决什么问题

NetworkLink 的核心是：**用户只需加载一次“入口 KML”（像书签），之后内容可由服务器随时更新**。Google Earth 会按照你设定的策略自动重拉。 ([Google][2])

典型场景：

* **实时数据**：用 `refreshMode + refreshInterval` 或 `NetworkLinkControl/expires` 按时间刷新。 ([Google][2])
* **大数据按需加载**：配合 `Region` + `viewRefreshMode=onRegion` 或 `viewRefreshMode=onStop`（视角停止后刷新），只拉取当前视野需要的子集。 ([Google][2])

### 1.2 关键元素（你实现 MCP 时最常用的那部分）

**A) `<NetworkLink>`**：一个 Feature，里面最重要的是 `<Link>`，以及两个常用开关：

* `refreshVisibility`：每次刷新时是否“重置”子要素可见性
* `flyToView`：加载/刷新时是否飞到新内容的视图 ([Google for Developers][1])

**B) `<Link>`**：真正定义“怎么拉取/什么时候拉取”的地方：

* `href`：KML URL（或本地文件）
* 时间刷新：`refreshMode`（`onChange|onInterval|onExpire`） + `refreshInterval`
* 视图刷新：`viewRefreshMode`（`never|onStop|onRequest|onRegion`） + `viewRefreshTime`
* 视图参数：`viewFormat`（把 BBOX、LookAt、Camera、FOV、像素大小等参数拼到 query string）
* 额外参数：`httpQuery`（可带客户端版本/语言等） ([Google for Developers][1])

> 细节很关键：如果 `href` 是本地文件，则 `viewFormat/httpQuery` 不生效。 ([Google for Developers][1])

**C) `<NetworkLinkControl>`**：服务器“反控客户端”的机制（非常适合做稳定的本地 MCP 集成）

* `minRefreshPeriod`：服务器声明“最小刷新间隔”，可强制节流
* `expires`：到期即刷新（且优先于 HTTP header 的过期策略）
* `message`：弹出提示
* `Update`：**增量更新**（Change/Create/Delete），不用每次整包重发 ([Google for Developers][1])

### 1.3 视图驱动刷新（NetworkLink 最“高级”的部分）

当 `viewRefreshMode=onStop` 或 `onRegion` 时，你可以让 Google Earth 把当前视图参数带给你的服务器：

* 默认会追加 `BBOX=[bboxWest],[bboxSouth],[bboxEast],[bboxNorth]`（如果你没写 `viewFormat` 且 `onStop`） ([Google for Developers][1])
* 你也可以自定义 `viewFormat`，使用这些占位符：`[lookatLon] [lookatLat] [cameraLon] [cameraAlt] [horizFov] [horizPixels] ...` 等等，并在请求时由 Google Earth 自动替换。 ([Google for Developers][1])

这意味着：你的本地服务可以做到“**我在地球上拖到哪儿，模型就把哪儿的要素生成出来**”。

---

## 2) Google Earth App（桌面/Pro） vs Google Earth Engine（GEE）

**Google Earth（含 Earth Pro 桌面版）**：主要是**可视化/标注/展示**，擅长导入 KML/KMZ 并在 3D 地球里浏览；Earth Pro 桌面版面向“高级需求”，强调 GIS 数据导入导出与历史影像等。 ([Google][3])

**Google Earth Engine（GEE）**：是 Google Cloud 上的**行星级地理空间计算平台**，提供多 PB 的遥感/地理数据目录和分布式计算能力，通过 JS/Python API 做大规模分析、导出结果、做 Web App 等。 ([Google for Developers][4])

一句话：**Earth = 看/讲故事/展示；GEE = 算/批处理/分析管线**。两者可以联动（GEE 产出矢量/栅格 → 导出为 KML/GeoJSON/tiles → Earth 展示），但产品定位不同。 ([Google for Developers][4])

---

# ✅ SPEC: Google Earth Pro（macOS）NetworkLink 驱动的 MCP Server（Gemini CLI / Codex 兼容）

> 文件名建议：`GEARTH_MCP_SPEC.md`
> 目标：在 macOS 本地运行一个 MCP Server（STDIO），让 Gemini CLI / Codex 调用工具生成/更新 KML；Google Earth Pro 通过 NetworkLink 从本地 HTTP 拉取并刷新显示。

---

## 0. 术语

* **MCP**：Model Context Protocol。Server 暴露 tools/resources，供 LLM 客户端调用。 ([Model Context Protocol][5])
* **Google Earth Pro**：桌面版 Google Earth（macOS 可用）。 ([Google][3])
* **NetworkLink**：KML 机制，使 Google Earth 从 URL/本地文件拉取 KML，并按时间/视图刷新。 ([Google for Developers][1])

---

## 1. 设计目标（Goals）

1. **本地可运行**：macOS 上启动 MCP Server（STDIO）+ 本地 HTTP(KML feed)。
2. **Earth Pro 无需插件**：只做一次“Add Network Link”，之后自动刷新。
3. **可被 Gemini CLI / Codex 调用**：提供明确的 tools schema、配置示例。
4. **安全默认**：HTTP 仅监听 `127.0.0.1`；文件写入有根目录限制；不暴露用户隐私目录。

### 非目标（Non-goals）

* 不保证从 Google Earth Pro 读取当前相机/图层状态（Earth Pro 没有稳定公开 API）。
* 不做 GUI 自动化（AppleScript/UI Scripting）作为必选项；可作为扩展。

---

## 2. 总体架构

```
Gemini CLI / Codex (MCP Client)
        │  (STDIO)
        ▼
GEARTH MCP Server  ──┬── Local State (features.json, styles.json)
                     └── Local HTTP Server (127.0.0.1:PORT)
                               │
                               ▼
                      Google Earth Pro NetworkLink
                  (定时 refresh / 视图驱动 refresh)
```

### 关键机制：NetworkLink 刷新

* 时间刷新：`refreshMode=onInterval` + `refreshInterval=N` ([Google for Developers][1])
* 视图刷新：`viewRefreshMode=onStop|onRegion` + `viewFormat`（BBOX/Camera 等） ([Google for Developers][1])
* 服务器节流：`NetworkLinkControl/minRefreshPeriod` ([Google for Developers][1])
* 增量更新（可选）：`NetworkLinkControl/Update(Change|Create|Delete)` ([Google for Developers][1])

---

## 3. 本地 HTTP 接口（给 Google Earth Pro 拉取）

### 3.1 绑定与端口

* 监听：`127.0.0.1`（只允许本机访问）
* 默认端口：`8765`（可配置）

### 3.2 Endpoint 列表（MUST）

1. `GET /bootstrap.kml`
   返回一个很小的 KML，里面只包含一个 `<NetworkLink>` 指向 `/live.kml`（像“书签入口”）。 ([Google][2])

2. `GET /live.kml`
   返回实际显示内容（Document/Folder/Placemark/Overlays…），可带 `NetworkLinkControl` 用于节流/过期/增量更新等。 ([Google for Developers][1])

### 3.3 Query 参数（SHOULD）

当启用视图驱动刷新时，Google Earth 会把 `viewFormat` 拼到 query string（例如 `BBOX=...` 或自定义 CAMERA/VIEW 参数）。Server SHOULD：

* 解析 `BBOX`（west,south,east,north）
* 可选解析 LookAt/Camera/FOV/像素大小等占位符输出（由 `viewFormat` 定义） ([Google for Developers][1])

---

## 4. KML 模板（规范建议）

### 4.1 bootstrap.kml（示例）

```xml
<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>GEARTH MCP (bootstrap)</name>

    <NetworkLink>
      <name>GEARTH MCP Live</name>
      <refreshVisibility>0</refreshVisibility>
      <flyToView>0</flyToView>
      <Link>
        <href>http://127.0.0.1:8765/live.kml</href>
        <refreshMode>onInterval</refreshMode>
        <refreshInterval>2</refreshInterval>
        <viewRefreshMode>never</viewRefreshMode>
      </Link>
    </NetworkLink>

  </Document>
</kml>
```

相关字段含义见 KML Reference（`NetworkLink`, `Link`, `refreshMode`, `viewRefreshMode` 等）。 ([Google for Developers][1])

### 4.2 live.kml（带节流与到期刷新，示例）

```xml
<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <NetworkLinkControl>
    <minRefreshPeriod>1</minRefreshPeriod>
    <!-- 可选：<expires>2026-02-21T12:34:56Z</expires> -->
  </NetworkLinkControl>

  <Document>
    <name>GEARTH MCP (live)</name>
    <!-- 这里放 Folder/Placemark/Overlay/Model 等 -->
  </Document>
</kml>
```

`minRefreshPeriod`/`expires` 的行为与优先级见 KML Reference。 ([Google for Developers][1])

### 4.3 视图驱动刷新（示例）

当需要“拖动视图后再生成内容”，bootstrap 中可这样设：

```xml
<viewRefreshMode>onStop</viewRefreshMode>
<viewRefreshTime>0.5</viewRefreshTime>
<viewFormat>BBOX=[bboxWest],[bboxSouth],[bboxEast],[bboxNorth]</viewFormat>
```

BBOX 默认/占位符列表与 onStop 行为见 KML Reference。 ([Google for Developers][1])

---

## 5. MCP Server（STDIO）规范

### 5.1 Server 能力

* **Transport**：STDIO（MUST，确保 Codex 可用；Gemini CLI 也可用） ([OpenAI Developers][6])
* **Tools**：提供下述工具（MUST）
* **Resources**：可暴露只读资源（可选）

### 5.2 Tools 列表（MUST）

> 命名空间建议：`gearth.*`
> 所有工具返回结构化 JSON（UTF-8），并在出错时返回带 `error.code`/`error.message` 的对象。

#### 5.2.1 `gearth.status`

**用途**：检查 MCP/HTTP 状态、当前配置、NetworkLink URL。
**Input**：`{}`
**Output**：

```json
{
  "http": {"host":"127.0.0.1","port":8765,"bootstrap_url":"http://127.0.0.1:8765/bootstrap.kml","live_url":"http://127.0.0.1:8765/live.kml"},
  "refresh": {"mode":"onInterval","interval_s":2,"view_mode":"never","view_time_s":0},
  "content": {"feature_count":42,"last_updated":"2026-02-21T20:10:00Z"}
}
```

#### 5.2.2 `gearth.bootstrap.write`

**用途**：把 `bootstrap.kml` 写入本地文件（方便双击导入 Earth Pro）。
**Input**：

```json
{"path":"/Users/<you>/Downloads/gearth-mcp-bootstrap.kml"}
```

**Output**：

```json
{"ok":true,"path":"...","hint":"Double-click to open in Google Earth Pro"}
```

#### 5.2.3 `gearth.content.set_kml`

**用途**：直接替换 live.kml 的 `<Document>`（全量渲染模式）。
**Input**：

```json
{"kml_document_xml":"<Document>...</Document>","min_refresh_period_s":1}
```

**Output**：`{"ok":true,"feature_count":123}`

> 说明：`NetworkLinkControl/minRefreshPeriod` 用于节流。 ([Google for Developers][1])

#### 5.2.4 `gearth.feature.add_placemark`

**用途**：添加点位（Server 内部维护 state，然后重渲染 live.kml）。
**Input**：

```json
{
  "id":"pm_001",
  "name":"Hello",
  "lon":116.391, "lat":39.907, "alt":0,
  "description":"<b>Beijing</b>",
  "style": {"icon_href":"https://example/icon.png","label_scale":1.0}
}
```

**Output**：`{"ok":true,"id":"pm_001"}`

#### 5.2.5 `gearth.feature.upsert_geometry`

**用途**：添加/更新 LineString / Polygon（同样 state → live.kml）。
**Input**（示例：LineString）：

```json
{
  "id":"ln_001",
  "type":"LineString",
  "name":"Route A",
  "coordinates":[[lon,lat,alt],[lon,lat,alt]],
  "style":{"line_width":3,"line_color":"ff0000ff"}
}
```

**Output**：`{"ok":true,"id":"ln_001"}`

#### 5.2.6 `gearth.feature.delete`

**用途**：删除要素
**Input**：`{"id":"pm_001"}`
**Output**：`{"ok":true}`

#### 5.2.7 `gearth.refresh.configure`

**用途**：配置 NetworkLink 刷新策略（时间刷新/视图刷新）
**Input**：

```json
{
  "refreshMode":"onInterval",
  "refreshInterval_s":2,
  "viewRefreshMode":"never",
  "viewRefreshTime_s":0,
  "viewFormat":null
}
```

**Output**：`{"ok":true}`

可用枚举与行为定义遵循 KML Reference 中的 `Link` 说明。 ([Google for Developers][1])

#### 5.2.8（可选增强）`gearth.update.push_delta`

**用途**：生成 `NetworkLinkControl/Update` 增量更新（避免整包刷新）。
**Input**：

```json
{
  "targetHref":"http://127.0.0.1:8765/live.kml",
  "changes":[
    {"op":"Change","targetId":"pm_001","kml_fragment":"<Point><coordinates>...</coordinates></Point>"},
    {"op":"Delete","targetId":"pm_002"}
  ]
}
```

**Output**：`{"ok":true,"note":"delta will be emitted in next live.kml response"}`
`Update` 的约束（必须通过 NetworkLink 加载过、目标要素需有 id/targetId 等）见 KML Reference。 ([Google for Developers][1])

---

## 6. macOS + Google Earth Pro 侧的一次性操作（MUST）

两种任选其一：

### 方案 A：在 Earth Pro 里 Add Network Link（推荐）

1. 启动 MCP Server（让它同时启动本地 HTTP）。
2. 打开 Google Earth Pro：`Add` → `Network Link`
3. URL 填：`http://127.0.0.1:8765/bootstrap.kml`
4. 确认保存到 “My Places”。
   之后 MCP 改内容 → Earth Pro 自动刷新。

### 方案 B：生成 bootstrap.kml 并双击打开

1. 调用 `gearth.bootstrap.write` 写到 `~/Downloads/...kml`
2. 双击该文件导入 Earth Pro。

---

## 7. MCP 客户端配置示例（Gemini CLI / Codex）

### 7.1 Gemini CLI（JSON）

Gemini CLI 使用 `settings.json` 里的 `mcpServers` 配置。 ([Gemini CLI][7])

示例（`~/.gemini/settings.json`）：

```json
{
  "mcpServers": {
    "gearth": {
      "command": "python3",
      "args": ["-m", "gearth_mcp", "--port", "8765"],
      "env": {
        "GEARTH_BIND": "127.0.0.1"
      }
    }
  }
}
```

### 7.2 Codex（TOML）

Codex 的 MCP 配置在 `~/.codex/config.toml`（也可项目级 `.codex/config.toml`）。 ([OpenAI Developers][8])

示例（`~/.codex/config.toml`）：

```toml
[mcp_servers.gearth]
command = "python3"
args = ["-m", "gearth_mcp", "--port", "8765"]
env = { "GEARTH_BIND" = "127.0.0.1" }
```

Codex 支持 MCP（CLI 与 IDE extension 共用配置）。 ([OpenAI Developers][6])

---

## 8. 安全与可靠性建议（SHOULD）

1. **只监听 localhost**：`127.0.0.1`，避免局域网访问。
2. **限制文件写入根目录**：例如只允许 `~/.gearth-mcp/` 或项目目录。
3. **节流**：在 `live.kml` 中返回 `NetworkLinkControl/minRefreshPeriod`，即使客户端要求 1s 刷新也可被服务器抬高到更安全的频率。 ([Google for Developers][1])
4. **缓存控制**：可加 `Cache-Control: no-store`；并优先用 `NetworkLinkControl/expires`/`onExpire` 做可控刷新。 ([Google for Developers][1])
5. **增量更新优先**（高级）：减少闪烁/气泡关闭等副作用（NetworkLink 全量刷新可能打断 UI），可用 `Update`。 ([Google for Developers][1])

---

## 9. 参考资料（实现时建议优先读）

* KML 是 OGC 标准；Google 提供 KML Reference（含 NetworkLink/Link/NetworkLinkControl/Update 细节）。 ([Google for Developers][1])
* Google Earth Outreach：NetworkLink 的真实用例（书签入口、按需加载、大图 Superoverlay、实时刷新）。 ([Google][2])
* Earth Pro vs 其他 Earth 版本（官方版本页）。 ([Google][3])
* Earth Engine 官方介绍（平台定位与能力）。 ([Google for Developers][4])
* Gemini CLI MCP 配置（`mcpServers`）。 ([Gemini CLI][7])
* Codex MCP 配置（`~/.codex/config.toml`）。 ([OpenAI Developers][8])

---

如果你愿意，我也可以基于这份 SPEC 直接给你一个**最小可用的实现骨架**（Python FastMCP/Node 任一），包含：STDIO MCP + 内置 HTTP KML feed + state 渲染器 + 例子工具（add_placemark、upsert_geometry、configure_refresh）。

[1]: https://developers.google.com/kml/documentation/kmlreference "KML Reference  |  Keyhole Markup Language  |  Google for Developers"
[2]: https://www.google.com/earth/outreach/learn/using-network-links-effectively/ "Using Network Links Effectively – Google Earth Outreach"
[3]: https://www.google.com/earth/about/versions/ "
Earth Versions – Google Earth
    "
[4]: https://developers.google.com/earth-engine/guides "About Google Earth Engine  |  Google for Developers"
[5]: https://modelcontextprotocol.io/specification/2025-06-18/server/tools?utm_source=chatgpt.com "Tools"
[6]: https://developers.openai.com/codex/mcp/ "Model Context Protocol"
[7]: https://geminicli.com/docs/tools/mcp-server/ "MCP servers with the Gemini CLI | Gemini CLI"
[8]: https://developers.openai.com/codex/mcp/?utm_source=chatgpt.com "Model Context Protocol"

