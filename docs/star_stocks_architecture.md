# 题材标志性个股 MCP 服务 - 架构文档

## 1. 概述

题材标志性个股（star_stocks）MCP 服务是一个基于 FastMCP 的 Model Context Protocol 服务，用于维护「炒作方向（题材）→ 个股」两层数据，数据持久化在 MySQL。

> 细分方向层已下线（2.2.0）：题材下直接挂个股，不再有 `sub_direction` 表、`direct_stocks` 字段与相关工具。

### 核心功能

| 类别 | 工具数 | 说明 |
|------|--------|------|
| 查询 | 6 | 主线+轮动树、单题材树、涨停股池列表、涨停池个股、中军股池列表、中军池个股 |
| 新增 | 2 | 题材、个股 |
| 更新 | 2 | 题材角色/摘要；个股属性（备注/角色/辨识度，不含评分） |
| 删除 | 2 | 个股（归档到题材库）、题材（级联个股） |

服务版本：**2.3.0**（MCP 名称：`star-stocks`）

> **评分说明**：查询结果包含 `score` 字段并按评分排序，但评分一律为只读——MCP 与 REST/Web 都不提供手工写分，评分由 star_stocks 的评分任务（`score_main_rotation_themes`）按题材/个股两个维度写入 `daily_score`。

### 技术栈

- **Python**: 3.11+
- **MCP 框架**: FastMCP（`mcp[cli]`）
- **业务包**: `star_stocks`（editable 依赖，与 Web 共用 Service 层）
- **数据库**: MySQL（SQLAlchemy + PyMySQL）
- **配置**: `star_stocks/.env`（`DB_PASSWORD` 等）

## 2. 项目结构

```
mcpServers/
├── start_star_stocks_service.py     # 启动入口
├── mcp_config.json                  # Cursor MCP 配置
└── src/mcp_servers/
    ├── base.py                      # MCP 服务器基类
    └── star_stocks/
        ├── main.py                  # 进程入口
        ├── service.py               # MCP 工具注册（12 个 tool）
        └── helpers.py               # ok / err JSON 序列化

star_stocks/                         # 业务项目（同级目录）
└── src/star_stocks/
    ├── config.py                    # .env 加载、项目根路径
    ├── database.py                  # 数据库 Session（含 db_session 上下文）
    ├── models/                      # ORM：theme_direction, theme_stock
    ├── schemas/                     # Pydantic 入参/出参
    └── services/
        ├── __init__.py              # ThemeService, ThemeStockService
        └── mcp_query.py             # MCP 专用查询组装
```

## 3. 核心模块

### 3.1 BaseMCPServer（base.py）

MCP 服务器基类，提供：

- FastMCP 实例管理
- `register_tools()` 工具注册
- `run()` 启动 stdio 传输

### 3.2 StarStocksService（service.py）

MCP 服务定义类：

```
StarStocksService
├── register_tools()    # 注册 12 个 MCP tool
└── run()               # 启动服务
```

每个 tool 返回 **JSON 字符串**（非原生 MCP 结构化对象）：

- 成功：`ok(data)` → 业务数据的 JSON 数组或对象
- 失败：`err(message)` → `{"error": "..."}`

### 3.3 McpQueryService（star_stocks/services/mcp_query.py）

MCP 查询专用组装逻辑：

```
McpQueryService
├── list_main_rotation_trees()          # 主线 + 轮动完整树
├── get_theme_tree(theme_id)            # 单题材完整树
├── list_limit_up_pools()               # 涨停股池列表（含发酵日）
├── list_limit_up_pool_stocks()         # 涨停池个股（按累计涨幅降序）
├── list_midforce_pools()               # 中军股池题材列表
├── list_midforce_pool_stocks()         # 中军池个股（仅名称 + 代码）
├── build_theme_tree()                  # 单题材树构建
└── _load_tree_map()                    # 批量加载个股并打标签
```

### 3.4 数据表（无 stock 主表）

| 表 | 说明 |
|----|------|
| `theme_direction` | 炒作方向（题材） |
| `theme_stock` | 个股条目（`theme_id` 必填，`code`/`name` 直接存本表） |
| `limit_up_pool` | 涨停股池（题材 × 发酵日） |
| `limit_up_pool_stock` | 涨停股池个股（基准日、累计涨幅、是否已加入人气股池） |
| `midforce_theme` | 中军股池题材 |
| `midforce_stock` | 中军股池个股（名称、代码） |

表间无外键，关联由应用层维护。

## 4. 公共类型

### 4.1 枚举

**RoleType**（题材角色）：

| 值 | 含义 |
|----|------|
| `main_line` | 主线 |
| `rotation` | 轮动 |
| `normal` | 普通 |

**StockType**（个股角色）：

`身位板` | `中军` | `空间龙`

> 旧枚举（`权重` / `身位股` / `人气股` / `涨停个股`）已废弃，传入旧值会直接报参数校验错误。

### 4.2 共享返回结构

**StockItemOut**（树中的个股节点）：

```json
{
  "id": 1001,
  "code": "300502",
  "name": "新易盛",
  "stock_type": "身位板",
  "is_distinctive": true,
  "remark": "【最具辨识度】龙头",
  "score": 97,
  "tags": null
}
```

**ThemeTreeOut**（完整题材树）：

```json
{
  "id": 1,
  "name": "科技",
  "role_type": "main_line",
  "rotation_rank": null,
  "summary": "强分化，PCB/光模块重灾区",
  "sort_order": 0,
  "stocks": [ /* StockItemOut[]，题材下个股，按 score 降序 */ ]
}
```

**ThemeOut**（题材详情，用于新增/更新返回）：

```json
{
  "id": 1,
  "name": "科技",
  "role_type": "main_line",
  "rotation_rank": null,
  "summary": "强分化",
  "sort_order": 0,
  "is_active": true,
  "created_at": "2026-06-01T10:00:00",
  "updated_at": "2026-06-24T14:30:00"
}
```

**ThemeStockOut**（个股条目详情）：

```json
{
  "id": 1001,
  "theme_id": 1,
  "code": "300502",
  "name": "新易盛",
  "stock_type": "身位板",
  "is_distinctive": true,
  "remark": "龙头",
  "score": 97,
  "sort_order": 0
}
```

> `theme_id` 必填非空：个股一定挂在某个炒作方向下。

**错误响应**（所有 tool 通用）：

```json
{
  "error": "题材 999 不存在"
}
```

## 5. MCP 工具接口

### 5.1 查询

#### 5.1.1 list_main_rotation_trees

查询主线与轮动题材的完整树（题材 → 个股）。

**参数：** 无

**返回：** `ThemeTreeOut[]`（仅 `role_type` 为 `main_line` 或 `rotation` 的题材）

排序规则：

- 题材：主线在前，轮动在后（轮动按 `rotation_rank`）
- 各题材 `stocks`：按 `score` 降序，无评分排最后

```json
[
  {
    "id": 1,
    "name": "科技",
    "role_type": "main_line",
    "rotation_rank": null,
    "summary": "强分化",
    "sort_order": 0,
    "stocks": [
      {
        "id": 1001,
        "code": "601869",
        "name": "长飞光纤",
        "stock_type": "中军",
        "is_distinctive": false,
        "remark": null,
        "score": 90,
        "tags": null
      }
    ]
  }
]
```

---

#### 5.1.2 get_theme_tree

查询指定题材的完整树。

**参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `theme_id` | int | 是 | 题材 ID |

**返回：** `ThemeTreeOut`（结构同 5.1.1 单个元素）

**错误：** 题材不存在时返回 `{"error": "题材 {id} 不存在"}`

---

#### 5.1.3 list_limit_up_pools

查询涨停股池列表（进行中的池在前，同组按发酵日倒序）。

**参数：** 无

**返回：** 数组，每个池包含：

| 字段 | 说明 |
|------|------|
| `pool_id` | 池 ID，供 5.1.4 查询池内个股 |
| `theme_name` | 题材名 |
| `ferment_date` | **发酵日**（`YYYY-MM-DD`），用于区分同一题材的不同炒作轮次 |
| `limit_up_count` | 建池当日该题材涨停家数（建池后不变） |
| `last_limit_up_count` / `last_count_date` | 最近一次同步的涨停家数与同步日 |
| `stock_count` / `added_count` | 池内个股数 / 已加入人气股池数 |
| `status` | `active` / `archived` |
| `last_run_at` / `last_run_status` / `last_run_error` | 最近更新任务的执行时间、结果与错误 |

```json
[
  {
    "pool_id": 3,
    "theme_name": "芯片",
    "ferment_date": "2026-11-30",
    "limit_up_count": 34,
    "last_limit_up_count": 34,
    "last_count_date": "2026-11-30",
    "stock_count": 34,
    "added_count": 0,
    "status": "active",
    "last_run_at": null,
    "last_run_status": null,
    "last_run_error": null
  }
]
```

---

#### 5.1.4 list_limit_up_pool_stocks

查询指定涨停股池内的个股，按**累计涨幅从大到小**排序（无价格的排最后，同涨幅按代码升序，保证翻页顺序稳定；不按连板高度、涨停次数排序）。

**参数：**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `pool_id` | int | 是 | — | 涨停池 ID（来自 5.1.3） |
| `limit` | int | 否 | `10` | 单次返回条数，取值 1~200 |

**返回：** 数组，每个个股仅含以下字段：

| 字段 | 说明 |
|------|------|
| `name` | 个股名称 |
| `code` | 个股代码 |
| `base_date` | 基准日（发酵日前一交易日，`YYYY-MM-DD`），无行情时为 `null` |
| `cumulative_pct` | 累计涨幅（百分数，如 `20.01` 表示 +20.01%），无行情时为 `null` |
| `added_to_popular` | 是否已加入人气股池 |

```json
[
  {
    "name": "九州一轨",
    "code": "688485",
    "base_date": "2026-11-27",
    "cumulative_pct": 20.01,
    "added_to_popular": false
  }
]
```

**错误：** 池不存在时返回 `{"error": "涨停股池 {id} 不存在"}`

---

#### 5.1.5 list_midforce_pools

查询中军股池题材列表（按排序号）。

**参数：** 无

**返回：**

| 字段 | 说明 |
|------|------|
| `theme_id` | 中军题材 ID，供 5.1.6 使用 |
| `theme_name` | 题材名 |
| `stock_count` / `added_count` | 个股数 / 已加入人气股池数 |
| `remark` | 备注 |

```json
[{"theme_id": 2, "theme_name": "机器人", "stock_count": 1, "added_count": 0, "remark": null}]
```

---

#### 5.1.6 list_midforce_pool_stocks

查询指定中军题材下的个股，仅返回**名称与代码**。

**参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `theme_id` | int | 是 | 中军题材 ID（来自 5.1.5） |

**返回：**

```json
[{"name": "三花智控", "code": "002050"}]
```

**错误：** 题材不存在时返回 `{"error": "中军题材 {id} 不存在"}`

---

### 5.2 新增

#### 5.2.1 create_theme

新增炒作方向（题材）。

**参数：**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `name` | str | 是 | — | 题材名称，最长 64 字符，全局唯一 |
| `role_type` | RoleType | 否 | `"normal"` | 角色类型 |
| `rotation_rank` | int \| null | 否 | `null` | 轮动序号，`role_type=rotation` 时填写 |
| `summary` | str \| null | 否 | `null` | 摘要/备注，最长 512 字符 |

**返回：** `ThemeOut`

---

#### 5.2.2 create_theme_stock

向指定题材下新增个股。

**参数：**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `theme_id` | int | 是 | — | 所属题材 ID |
| `code` | str | 是 | — | 证券代码，最长 10 字符 |
| `name` | str | 是 | — | 股票名称，最长 64 字符 |
| `stock_type` | StockType \| null | 否 | `null` | 个股角色（身位板/中军/空间龙）；留空 = 普通人气股（角色为空） |
| `is_distinctive` | bool | 否 | `false` | 是否最具辨识度 |
| `remark` | str \| null | 否 | `null` | 备注 |

**约束：**

- `theme_id` 必须提供，不存在细分方向参数
- 同一题材下 `code` 不可重复

**返回：** `ThemeStockOut`（`score` 为只读，新建时通常为 `null`）

---

### 5.3 更新

#### 5.3.1 update_theme

更新题材；**仅允许**修改角色与摘要。

**参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `theme_id` | int | 是 | 题材 ID |
| `role_type` | RoleType \| null | 否 | 新角色（至少提供 `role_type` 或 `summary` 之一） |
| `summary` | str \| null | 否 | 新摘要/备注 |

**返回：** `ThemeOut`

---

#### 5.3.2 update_theme_stock

更新个股条目；**仅允许**修改备注、角色、是否最具辨识度（**不可修改评分**）。

**参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `entry_id` | int | 是 | 个股条目 ID（`theme_stock.id`） |
| `stock_type` | StockType \| null | 否 | 个股角色 |
| `is_distinctive` | bool \| null | 否 | 是否最具辨识度 |
| `remark` | str \| null | 否 | 备注 |

至少提供一个可更新字段（除 `entry_id` 外）。

**返回：** `ThemeStockOut`（`score` 为只读）

---

### 5.4 删除

#### 5.4.1 delete_theme_stock

删除题材下的指定个股条目，删除前会先归档到题材库（`theme_library`）。

**参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `entry_id` | int | 是 | 个股条目 ID |

**返回：**

```json
{
  "deleted": true,
  "entry_id": 1001
}
```

---

#### 5.4.2 delete_theme

删除题材，**级联删除**其下所有个股条目。

**参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `theme_id` | int | 是 | 题材 ID |

**返回：**

```json
{
  "deleted": true,
  "theme_id": 1
}
```

## 6. 数据流程

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────────────┐
│   MCP 客户端    │────▶│ StarStocks      │────▶│ star_stocks.services    │
│  (Cursor 等)    │     │ Service         │     │ Theme / ThemeStock      │
└─────────────────┘     └─────────────────┘     └───────────┬─────────────┘
                                                          │
                        ┌─────────────────────────────────┤
                        ▼                                 ▼
               ┌─────────────────┐              ┌─────────────────┐
               │ McpQueryService │              │ SQLAlchemy ORM  │
               │ (查询组装)       │              │ + MySQL         │
               └─────────────────┘              └─────────────────┘
```

**查询类** tool → `McpQueryService` → 批量 SELECT + 内存排序组装  
**写操作** tool → `ThemeService` / `ThemeStockService` → 事务提交

### 6.1 与 star_stocks Web/API 的评分约定

| 能力 | MCP | REST API / Web 页面 |
|------|-----|---------------------|
| 查询 `score` | ✅ 只读 | ✅ 只读（展示/排序） |
| 新增时写入 `score` | ❌（tool 无 score 参数） | ❌（`ThemeStockCreate` 无 score 字段） |
| PATCH 更新 `score` | ❌（`ThemeStockMcpUpdate` 无 score） | ❌（`ThemeStockPatch` 无 score 字段） |
| 评分写入 | ❌ MCP 无此 tool | ✅ 评分任务（`score_main_rotation_themes`）→ `daily_score` |
| Markdown 导入 | ❌ MCP 无此 tool | ✅ `ImportService`（Web 导入入口，评分仍由评分任务产生） |

评分按题材/个股两个维度写入 `daily_score`（`target_type` 只有 `theme` / `stock`）；个股 `score` 为只读展示字段。

## 7. 排序规则汇总

| 场景 | 排序键 |
|------|--------|
| 题材列表（全量） | 主线 → 轮动（`rotation_rank`）→ 普通（`sort_order`） |
| 主线+轮动树 | 同上，且过滤掉 `normal` |
| 个股 | `score` 降序，无评分最后，同分按 `name` |

## 8. 启动与配置

### 8.1 启动

```bash
cd mcpServers
# 确保 ../star_stocks/.env 已配置 DB_PASSWORD
python start_star_stocks_service.py
```

### 8.2 Cursor MCP 配置（mcp_config.json）

```json
{
  "mcpServers": {
    "star-stocks": {
      "command": "python",
      "args": ["start_star_stocks_service.py"],
      "env": {}
    }
  }
}
```

### 8.3 环境变量

| 变量 | 说明 |
|------|------|
| `STAR_STOCKS_ROOT` | 可选，`star_stocks` 项目根目录，默认 `../star_stocks` |
| `DB_HOST` / `DB_PORT` / `DB_USER` / `DB_PASSWORD` / `DB_NAME` | 从 `star_stocks/.env` 加载 |

## 9. 依赖说明

| 依赖 | 说明 |
|------|------|
| `star-stocks` | 本地 editable 包（`../star_stocks`） |
| `mcp[cli]` | MCP 框架 |
| `sqlalchemy` / `pymysql` | 数据库（由 star_stocks 传递） |
| `python-dotenv` | 加载 `.env` |

安装（mcpServers 目录）：

```bash
uv pip install -e ".[dev]"
```

## 10. 工具清单速查

| # | Tool | 类别 |
|---|------|------|
| 1 | `list_main_rotation_trees` | 查询 |
| 2 | `get_theme_tree` | 查询 |
| 3 | `list_limit_up_pools` | 查询 |
| 4 | `list_limit_up_pool_stocks` | 查询 |
| 5 | `list_midforce_pools` | 查询 |
| 6 | `list_midforce_pool_stocks` | 查询 |
| 7 | `create_theme` | 新增 |
| 8 | `create_theme_stock` | 新增 |
| 9 | `update_theme` | 更新 |
| 10 | `update_theme_stock` | 更新 |
| 11 | `delete_theme_stock` | 删除 |
| 12 | `delete_theme` | 删除 |
