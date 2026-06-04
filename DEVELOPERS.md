# 开发文档 · 任务全景图

面向后续接手的开发者。读完这份文档，你应该能看懂整个项目的结构、数据如何流动，以及常见改动该动哪里。

---

## 1. 这是什么

一个**可视化的任务管理全景图**：把一条「客户旅程 / 服务角色 / 业务工具 / 后端服务 / 后端底座」的全景图画在一张可缩放的画布上，并支持：

- 在画布上**直接增删改**每个卡片；
- 三种分析视图：任务状态、负责人视图、版本排期；
- **后台设置**（齿轮按钮）：自定义品牌文案、5 个板块名称、负责人（含配色）、账户；
- **自托管 + SQLite** 存储，带登录与账户管理。

> 它本来是某个具体业务（影楼）的全景图，现已**抽象成通用模板**：所有业务名词都换成了占位符，板块名称 / 负责人 / 品牌都可在后台改。

---

## 2. 技术栈与设计取向

| 层 | 选型 | 为什么 |
|---|---|---|
| 后端 | **Python 3 标准库**（`http.server` + `sqlite3`），见 `server.py` | 零第三方依赖，公司服务器有 Python 就能跑，部署最省心 |
| 数据库 | **SQLite**（单文件 `data.db`） | 最小可行数据库，备份=拷文件 |
| 前端 | **单文件 `index.html`**（原生 JS，无框架、无构建） | 直接用浏览器打开就能跑；改动不需要 toolchain |
| 截图导出 | `html2canvas`（CDN 引入） | 导出 PNG |
| 字体 | Google Fonts（CDN） | — |

**核心设计取向**：能不引依赖就不引、能内联就内联。前端是一个自包含的 HTML 文件，后端是一个自包含的 Python 文件。改起来直接，不需要 npm / pip。

---

## 3. 文件结构

```
.
├── server.py        后端：HTTP 服务 + 鉴权 + 账户管理 + 数据读写（纯标准库）
├── index.html       前端主应用（结构 + 样式 + 逻辑全在这一个文件里）
├── login.html       登录页
├── data.json        初始种子数据（首次启动灌入数据库，之后不再读）
├── data.db          运行时生成的 SQLite（账户 + 全景图数据）· 已 gitignore
├── README.md        部署 / 运维说明（给运维 / 部署的人看）
└── DEVELOPERS.md    本文档（给开发者看）
```

`index.html` 内部分为三块：
1. `<style>`：全部 CSS；
2. `<body>` 里的静态 DOM：顶栏、画布骨架、各板块的**初始静态卡片**（占位符）、设置弹窗、编辑浮层；
3. 两个 `<script>` IIFE：第一个管缩放/平移，第二个是**应用主体**（状态、渲染、编辑、设置、与后端通信）。

---

## 4. 数据模型

### 4.1 前端的 state（也是存进 DB / 导出的 JSON 形状）

```jsonc
{
  "version": 4,
  "updatedAt": "ISO 时间",
  "config": {                          // 后台设置
    "brand":   { "title", "subtitle", "kicker", "version" },
    "sections":{ "journey":{cn,en}, "roles":{...}, "tools":{...}, "services":{...}, "foundation":{...} },
    "owners":  [ { "name", "bg", "fg", "border" }, ... ]   // 负责人 + 配色
  },
  "items": {                           // 五个板块，每个是卡片数组
    "journey":   [ Item, ... ],
    "roles":     [ Item, ... ],
    "tools":     [ Item, ... ],
    "services":  [ Item, ... ],
    "foundation":[ Item, ... ]
  }
}
```

`Item`（单张卡片）的字段（缺失字段会被 `normalizeItem` 补默认值）：

```jsonc
{
  "id":     "uuid",
  "title":  "标题",
  "meta":   "副标题 / 英文名",
  "desc":   "描述",
  "owner":  "负责人名（仅 tools/services/foundation 有意义）",
  "tag":    "状态标签 或 旅程序号",
  "variant":"样式变体（见 VARIANTS）",
  "scheme": "配色方案（由 variant/状态推导）",
  "column", "row", "span",   // 在网格中的位置与跨度
  "bg","fg","border","tagBg","tagFg",   // 颜色（多数由 scheme 推导）
  "plans":  [ { version, startDate, launchDate, updateSummary } ]  // 版本排期，仅任务板块
}
```

几个贯穿全局的常量（在 `index.html` 第二个 `<script>` 顶部）：

- `SECTIONS = ['journey','roles','tools','services','foundation']` —— 五个板块的内部 key（**不要改**，改的是显示名 `config.sections`）。
- `STATUS_SECTIONS / OWNER_SECTIONS / TASK_SECTIONS = ['tools','services','foundation']` —— 哪些板块有「状态/负责人/排期」。
- `STATUS_TAGS = ['萌芽想法','待启动','刚开始','进行中','即将完成','已完成']` —— 状态枚举。
- `DEFAULTS` —— 每个板块新建卡片时的默认值。
- `VARIANTS` —— 每个板块允许的样式变体。
- `DEFAULT_BRAND / DEFAULT_SECTION_LABELS / DEFAULT_OWNER_NAMES(['A','B','C']) / OWNER_COLOR_PALETTE` —— 后台设置的出厂默认值。

### 4.2 SQLite 表（`server.py` 里 `init_db()`）

```sql
users(id, username, password_hash, is_admin, created_at)   -- 账户，密码 PBKDF2 哈希
sessions(token, user_id, expires_at)                        -- 登录会话
app_state(id=1, json, updated_at)                           -- 整个 state，只有一行 JSON
```

> 全景图数据是**整团 JSON 存一行**（`app_state`）。这是刻意的简化：数据量很小、读写都是整体替换，没必要拆表。如果以后要做协作/字段级查询，再考虑拆。

---

## 5. 后端 `server.py`

一个 `ThreadingHTTPServer` + 自定义 `Handler`。约 200 行，分区清晰：

- **数据库**：`get_db / init_db / hash_password / verify_password`。首次启动自动建默认管理员 `admin/admin` 并把 `data.json` 灌入 `app_state`。
- **会话**：`create_session / session_user`，随机 token 存 DB，下发 HttpOnly Cookie（名 `tlp_session`）。
- **路由**：`do_GET` / `do_POST`。
  - 非 `/api/*` 的页面请求：未登录 → 302 跳 `/login.html`；登录后用 `_serve_static` 提供静态文件（带扩展名白名单 + 防目录穿越）。
  - `/api/*`：见下表。

| 方法 | 路径 | 鉴权 | 说明 |
|---|---|---|---|
| POST | `/api/login` | 公开 | `{username,password}` → 校验、下发 Cookie |
| POST | `/api/logout` | 登录 | 删除会话 |
| GET  | `/api/me` | 登录 | 当前用户 `{username,is_admin}` |
| GET  | `/api/state` | 登录 | 读取整团 state JSON |
| POST | `/api/state` | 登录 | `{state}`，校验后整体覆盖 |
| GET  | `/api/users` | 管理员 | 账户列表 |
| POST | `/api/users` | 管理员 | 新建账户 |
| POST | `/api/users/<id>/update` | 管理员/本人 | 改密码 / 设管理员 |
| POST | `/api/users/<id>/delete` | 管理员 | 删除账户 |

**业务约束**（在对应 handler 里）：不能删当前登录账号、必须至少保留一名管理员、用户名唯一。

环境变量：`PORT`（或命令行 `python3 server.py 8080`）、`SESSION_DAYS`、`FORCE_SECURE_COOKIE`（HTTPS 下置 1，让 Cookie 仅走 HTTPS）。

---

## 6. 前端 `index.html`（应用主体）

### 6.1 启动流程（IIFE 末尾）

```
readInitialState()      // 从静态 DOM 解析出 originalState（占位符；离线/兜底用）
  → state = normalizeState(本地缓存 || originalState)
render()                // 首屏渲染
loadServerState()       // 向 /api/state 拉取服务端数据，覆盖渲染（401 则跳登录）
loadCurrentUser()       // 拉 /api/me，决定是否显示「账户管理」
```

> 服务端 `app_state` 是**唯一权威数据源**。`loadServerState()` 拉到后会 `applyLoadedState` 覆盖本地。

### 6.2 渲染主线

`render()` 做的事：
1. `applyConfigToDom()` —— 把 `config.brand / config.sections` 写进顶栏、标题、板块标签、页脚、印章；
2. `renderOwnerFilterBar()` —— 根据 `config.owners` 重建右上角「负责人」下拉；
3. 清空并按 `state.items` 重新生成每个板块的卡片（`createItem`）；
4. `renderInsightViews()` —— 渲染任务状态 / 负责人 / 版本排期三个分析视图；
5. 同步画布高度、对齐线、缩放。

视图切换由 `setActiveView('landscape'|'status'|'owner'|'timeline')` 控制，`syncViewVisibility()` 负责显示/隐藏对应的 `.insight-frame`。

### 6.3 编辑与保存

- 点卡片 → `selectItem` → `fillEditor` 弹出编辑浮层（`#editPopover`）；表单改动走 `saveEditorDraft / commitEditor`。
- 所有写操作最终调用 **`persist()` 或 `persistSilent()`**，它们：
  1. `storeState()` 写本地（localStorage / history / window.name 多重兜底）；
  2. `scheduleServerSave()` —— 防抖 ~0.7s 后 `POST /api/state` 自动存服务器。
- 关闭页面时 `beforeunload` 用 `navigator.sendBeacon` 兜底再存一次。
- `serverSave()` 遇 401 会跳登录；遇错弹 toast。

> **想加一个会改数据的功能时**：改完 `state` 后调用 `persist()`（要 toast）或 `persistSilent()`（静默）再 `render()`，自动保存就接上了。

### 6.4 后台设置（齿轮）

- `openSettings()` 填充表单：品牌、5 个板块名、负责人行、（管理员才显示的）账户区。
- `applySettings()` 收集 → `normalizeConfig` 规整 → 写回 `state.config`，并**迁移负责人**：重命名→相关任务的 owner 跟着改；删除→其任务改派给第一位负责人。
- 账户管理是**独立于 state 的**，直接打 `/api/users*` 接口，即时生效（不走「保存」按钮）。

---

## 7. 常见改动指引

| 你想做的 | 改哪里 |
|---|---|
| 改板块**显示名** | 不用改代码 —— 后台「设置 → 板块名称」。出厂默认在 `DEFAULT_SECTION_LABELS`。 |
| 改/加**负责人** | 后台「设置 → 负责人」。出厂默认 `DEFAULT_OWNER_NAMES = ['A','B','C']`，配色取自 `OWNER_COLOR_PALETTE`。 |
| 改**状态枚举** | `STATUS_TAGS` + `STATUS_SCHEME_BY_TAG` + `STATUS_PROGRESS` + `TASK_SORT_PRIORITY`（四处保持一致）。 |
| 改**配色方案** | `schemeColors()` 里的色板；状态色在那里，负责人色在 `config.owners`。 |
| 改**新建卡片默认值** | `DEFAULTS[section]`。 |
| 改**初始种子数据** | `data.json`（首次启动才会读；改完要删 `data.db` 重新播种）。 |
| 加一个**新分析视图** | 仿照 `renderOwnerView`：加 tab 按钮（`data-view-tab`）、加 `.insight-frame` 容器、在 `setActiveView` 的白名单和 `insightViews` 里登记、在 `renderInsightViews` 里调用。 |
| 改**鉴权方式** | 全在 `server.py` 的 `_handle_login / session_user`。前端登录在 `login.html`。 |
| 加**后端接口** | `server.py` 的 `do_GET/do_POST` 里加分支。 |

> ⚠️ `SECTIONS` 的五个 key 与 `app_state.json` 结构、`is_valid_state()` 校验强绑定。**增减板块**要同时改：前端 `SECTIONS`/容器 DOM/`rowLabels`/`DEFAULTS`/`VARIANTS`，以及 `server.py` 的 `SECTIONS`。属于大改，谨慎。

---

## 8. 本地开发与调试

```bash
python3 server.py 8000        # 启动；浏览器开 http://localhost:8000/
# 默认账号 admin / admin
```

- 改前端：直接编辑 `index.html` / `login.html`，刷新浏览器即可（无需重启，server 只是静态托管 + API）。
- 改后端：编辑 `server.py` 后**重启进程**。
- 想重置数据：停服务 → 删 `data.db*` → 重启（会重新建 admin 并从 `data.json` 播种）。
- 也可以 `file://` 直接打开 `index.html` 预览界面（此时无后端：不登录、不自动保存、用本地缓存 + 导入/导出）。

---

## 9. 数据流（一图）

```
浏览器编辑 ──persist()──► storeState()（本地兜底）
                       └► scheduleServerSave() ──防抖──► POST /api/state ──► SQLite app_state
页面加载 ──► GET /api/state ──► 覆盖 state ──► render()
后台设置 ──► state.config 改写 + POST /api/state；账户改动 ──► /api/users*
```

---

## 10. 已知限制 / 后续可优化点

- **并发写**：`app_state` 整体覆盖，多人同时编辑是「最后写入者赢」。小团队够用；要协作得做字段级合并或加版本号乐观锁。
- **无 HTTPS**：`server.py` 只跑 HTTP，对外暴露请在前面挂 Caddy/Nginx（见 `README.md`）。
- **会话清理**：过期会话在校验时才删，没有定时清理任务（量小可忽略）。
- **静态卡片与种子重复**：占位符同时存在于 `index.html` 静态 DOM（离线兜底）和 `data.json`（DB 种子）。改占位符时两边都要改才完全一致。
- **负责人视图**：已改为横向一排（不换行、可横向滚动）。若负责人非常多，可考虑给面板加虚拟滚动。

---

有疑问先全局搜函数名（本文档提到的函数名都能在 `index.html` / `server.py` 里直接搜到）。
