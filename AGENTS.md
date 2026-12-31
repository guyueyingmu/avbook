# AGENTS.md — AI agent 维护须知

AvBook 是本地 SQLite 媒体库展示站（Python 3.11+ 标准库 HTTP + sqlite3 + 原生 HTML/CSS/JS，运行时仅依赖 `requests`）。本文件是给 AI agent 的入口：**先读这里，按路由表只读需要的文件，改完跑一条门禁命令**。

## 1. 5 分钟仓库地图

| 路径 | 职责 |
|---|---|
| `avbook/server.py` | HTTP 适配层：`API_ROUTES` / `PAGE_ROUTES`、CSRF 校验、统一 `_send_response` |
| `avbook/app.py` | `AppContext`（聚合 `Settings` / `CatalogRepo` / `UserStore`）+ `use_app` / `resolve_app` |
| `avbook/services/` | HTTP 无关用例编排：`catalog.py`（页面 VM）、`library.py`（媒体库/设置 API）、`tags.py`（标签覆盖）、`theme.py`（站点主题覆盖）、`presenter.py`（`ViewContext`）、`models.py` |
| `avbook/db/` | 主库只读查询：`repo.py`（`CatalogRepo` 会话与编排）、`listing.py`（列表/分页）、`filters.py`（SQL 编译）、`detail.py`/`tags.py`/`actors.py`/`entities.py`/`connection.py`/`cache.py`。**全部函数显式接收 `con`/`ov`/`catalog`/`cache`/`stamp`** |
| `avbook/userdb/` | 用户库读写：`core.py`（`UserCore`：连接/迁移/校验/`_write_tx`/备份）、`store.py`（`UserStore`：全部用例） |
| `avbook/views/` | 纯 HTML 渲染（零 IO，禁止 import db/userdb/config）；`__init__.py` 不 re-export |
| `avbook/filtering.py` / `filter_url.py` | 唯一筛选模型 `FilterSpec` 与 URL/Cookie 双向编解码 |
| `avbook/tagcatalog.py` / `tags_overlay.py` | 词表快照 `TagCatalog`、覆盖快照 `TagOverrideSnapshot`（有效标签公式 `(Base−Remove)∪Add`） |
| `avbook/etl/` | 离线构建 ETL（parse/materialize/incremental/finalize/ltx/ltx_export），独立进程运行 |
| `avbook/taxonomy/` | 标签分类 SSOT TOML（`panels.toml` / `aliases.toml` / `concepts.toml`），由 `avbook/taxonomy.py` 加载校验 |
| `avbook/static/` | 原生 CSS 与按页面拆分的 JS：`core.js`、`list.js`、`lists.js`、`detail.js`、`comments.js`、`tag_queue.js`、`settings.js`、`style.css`、`hls.min.js` |
| `tools/` | CLI 工具与门禁：`check.py`、`repo_map.py`、`taxonomy_query.py`、`check_taxonomy.py`、`build_site_db.py`、`sync_db.py`、`add_ltx_tag.py`、`export_ltx_links.py`、`cache_list_images.py`、`init_db.py`、`make_favicon.py`、`pack_release.py`（打包 Windows 便携版 zip） |
| `tests/` | unittest（临时目录夹具，绝不碰真实 `data/`）+ `tests/js/*.cjs`（`node --test`） |
| `docs/` | 5 篇专题文档 + 自动生成的 `MAP.md`（文件清单/路由映射/表关系） |

完整文件清单（行数 + 一句话职责）见 [`docs/MAP.md`](docs/MAP.md)，**不要手工编辑它**。

## 2. 任务 → 必读 → 必跑

| 你要做的事 | 先读 | 改完必跑 |
|---|---|---|
| 新增/修改 JSON API | `avbook/server.py` 的 `API_ROUTES`、`avbook/services/library.py` 或 `tags.py`、`docs/架构与契约.md` 第 3 节 | `tools/check.py`；更新 `docs/架构与契约.md` 速查表（`test_docs_contract.py` 会卡） |
| 新增/修改页面路由或视图 | `avbook/server.py` `PAGE_ROUTES`、`avbook/services/catalog.py`、`avbook/views/*`、`docs/架构与契约.md` 第 2 节 | `tools/check.py`；必要时按 §5 更新 Golden |
| 改筛选/URL/Cookie/`ex` | `avbook/filtering.py`、`avbook/filter_url.py`、`avbook/db/filters.py`、`docs/架构与契约.md` 第二部分 | `python -m unittest tests.test_filtering tests.test_filter_url_and_errors tests.test_golden_filters` |
| 改标签覆盖/用户库 | `avbook/userdb/store.py`、`avbook/userdb/core.py`、`avbook/tags_overlay.py`、`docs/数据与ETL.md` 第一部分 | `tools/check.py` |
| 改 `taxonomy/*.toml` | 用 `python tools/taxonomy_query.py find/panel/show` 查结构，**不要整读 TOML**；规则见 `docs/数据与ETL.md` | `python tools/check_taxonomy.py`、全量测试（改 taxonomy 后 `--incremental` 会拒绝执行） |
| 改 ETL / 建库流程 | `avbook/etl/pipeline.py`、`incremental.py`、`materialize.py`、`docs/数据与ETL.md` 第二部分 | `tools/check.py` |
| 改前端 JS/CSS | 对应 `avbook/static/*.js`、`style.css` 顶部目录；标签保存队列逻辑在 `tag_queue.js` | `tools/check.py`（含 `node --check` 与 `node --test`） |
| 改文档 / README | `docs/` 当前 5 篇 + `docs/MAP.md` | `python tools/repo_map.py` 后 `tools/check.py` |
| 改主库表结构 | **只改 `avbook/schema.sql`** + `avbook/etl/ddl.py` 归类；见 `docs/开发与测试.md` 第 6 节 | `tools/check.py` |
| 只是想查东西 | `docs/MAP.md`、`docs/架构与契约.md`、用 `taxonomy_query.py` | — |

## 3. 核心不变量（不可破坏）

1. **主库运行期严格只读**：主库连接只能经 `avbook/db/connection.py:open_readonly`（`mode=ro` + `PRAGMA query_only=1`）；运行期服务绝不 `ATTACH` 用户库。
2. **用户数据只写用户库** `data/javdb_user.db`；主库 `movie_tags` 是纯净基座，用户覆盖在内存快照实时叠加。
3. **db 层显式传参**：`avbook/db/*.py` 不读 ContextVar/全局变量；`CatalogRepo` 负责 `session()` 与编排。
4. **`FilterSpec` 是唯一筛选模型**：URL/Cookie/视图/SQL 共享同一 frozen 实例。
5. **视图层纯函数零 IO**：`avbook/views/` 禁止 import `db`/`userdb`/`config`、禁止 `open()`、`ViewContext` 字段零 `Callable`（`test_views_pure.py` 用 AST 强制）。
6. **业务错误用领域异常**：`ValidationError`(400) / `NotFoundError`(404) / `ConflictError`(409)；内部 `KeyError` 必须冒泡为 500。
7. **用户库写事务走 `_write_tx()`**：锁内 `BEGIN IMMEDIATE` → COMMIT → 锁内 `_write_seq += 1`。
8. **`views/__init__.py` 不 re-export 渲染函数**（避免遮蔽同名子模块）。
9. **所有测试不碰真实 `data/`**：用 `tests/support.py` 的 `TempDbCase` / `TempPathsCase` / `HttpFixtureCase`；测试 `setUp` 会关闭离线兜底 `AppContext`。

## 4. 命令清单

```bat
:: 一键门禁（ruff / mypy / compileall / node check / node --test / unittest / taxonomy / MAP 校验）
.venv\Scripts\python.exe tools\check.py

:: 快速静态检查（跳过全量测试）
.venv\Scripts\python.exe tools\check.py --skip-tests

:: 单个测试文件 / 单个用例
.venv\Scripts\python.exe -m unittest tests.test_xxx
.venv\Scripts\python.exe -m unittest tests.test_xxx.ClassName.test_name

:: 更新 / 校验仓库地图
.venv\Scripts\python.exe tools\repo_map.py
.venv\Scripts\python.exe tools\repo_map.py --check

:: 只读查询 taxonomy（省 token，别整读 panels.toml）
.venv\Scripts\python.exe tools\taxonomy_query.py find 巨乳 --type 0
.venv\Scripts\python.exe tools\taxonomy_query.py panel 0 --kind tag
.venv\Scripts\python.exe tools\taxonomy_query.py show t0:390
.venv\Scripts\python.exe tools\taxonomy_query.py validate

:: 数据构建 / 增量更新 / 同步（详见 docs/数据与ETL.md）
.venv\Scripts\python.exe tools\build_site_db.py --src <爬虫库> --dst data\javdb.db --incremental
.venv\Scripts\python.exe tools\sync_db.py
```

macOS/Linux 把 `.venv\Scripts\python.exe` 换成 `.venv/bin/python`。

## 5. 不要整读 / 谨慎修改

- **不要整读**：`avbook/taxonomy/panels.toml`（用 `taxonomy_query.py`）、`avbook/static/hls.min.js`（压缩第三方库）、`data/` 下数据库与缓存、`docs/MAP.md` 全文（按需 grep 行）。
- **谨慎修改**：`tests/golden_urls.json` 是外部行为基线——普通重构必须零 diff；确需更新按 `docs/开发与测试.md` 第 5 节流程（`UPDATE_GOLDEN=1` 后逐行 review diff）。
- **改代码后记得** `python tools/repo_map.py` 刷新 `docs/MAP.md`，否则 `check.py` 会失败。
- **文档契约**：新增 API 路径/方法、CLI 选项、`JAVDB_*` 环境变量必须同步 `docs/`，`tests/test_docs_contract.py` 会校验；文档中不得残留已删除的模块名/旧字段（同测试的 `StaleDocsTests`）。
- **测试数基线**：26 个 Python 测试文件共 136 个用例 + `tests/js/tag_queue.test.cjs` 8 个 Node 用例（新增/删改测试时同步 `docs/开发与测试.md` 第 3 节表格）。

## 6. 文档导航

| 文档 | 何时读 |
|---|---|
| [`docs/使用与运维.md`](docs/使用与运维.md) | 使用操作、FAQ、部署启动、CLI/环境变量、`config.toml`、备份恢复与安全 |
| [`docs/数据与ETL.md`](docs/数据与ETL.md) | 主库/用户库 schema、标签身份与 TOML 词表、覆盖公式、ETL 构建与工具 |
| [`docs/架构与契约.md`](docs/架构与契约.md) | 分层架构、连接与缓存、纯视图、筛选与 URL 契约、HTTP 路由与 API |
| [`docs/开发与测试.md`](docs/开发与测试.md) | 环境、门禁、测试夹具、Golden 流程、改动同步清单、代码与提交规范 |
| [`docs/工具命令行参考.md`](docs/工具命令行参考.md) | `tools/` 各脚本的命令行用法、参数与默认值速查 |
| [`docs/MAP.md`](docs/MAP.md) | 自动生成的文件清单、路由→处理函数、表关系 |

## 7. 提交约定

- Conventional Commits + 中文摘要：`fix(scope): ...` / `refactor(scope): ...` / `feat(...)` / `test(...)` / `docs: ...` / `chore(...)`；正文用要点说明改了什么、边界、测试情况。
- 逻辑独立的改动分开 commit；提交前 `tools/check.py` 全绿，且 `git status --short` 不含 `config.toml`、`data/`、缓存或临时文件。
