# 仓库地图（自动生成）

> 本文件由 `tools/repo_map.py` 生成，**不要手工编辑**；改代码后运行 `.venv\Scripts\python.exe tools/repo_map.py` 更新，CI 用 `--check` 校验是否最新。

## 目录职责

| 目录 | 职责 |
|---|---|
| `avbook/` | 主程序包（HTTP 适配层、服务编排、领域模型、数据访问、纯视图） |
| `avbook/db/` | 主库只读查询（显式传参的查询函数 + CatalogRepo 编排） |
| `avbook/etl/` | 离线 ETL：解析 / 物化 / 增量 / 收尾 / LTX |
| `avbook/services/` | HTTP 无关业务用例编排与 ViewModel / ViewContext |
| `avbook/views/` | 纯 HTML 渲染（零 IO，不 import db/userdb/config） |
| `avbook/userdb/` | 用户库读写（UserCore + UserStore） |
| `avbook/static/` | 原生 CSS / JS（无构建步骤） |
| `avbook/taxonomy/` | 标签分类数据 TOML（panels / aliases / concepts） |
| `tools/` | 命令行工具（建库 / 构建 / 同步 / 补标 / 自检 / 预缓存 / 文档与门禁） |
| `tests/` | unittest 测试（临时目录夹具，不碰真实 data/） |
| `tests/js/` | Node 原生测试（node --test） |
| `docs/` | 文档（5 篇专题 + 自动生成的 MAP.md） |

## 文件清单（行数 / 职责）


### `.`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `启动.bat` | 130 | Windows 一键启动/重启 |
| `config.example.toml` | 62 | 站点与主题配置示例 |
| `pyproject.toml` | 52 | 打包配置、avbook 入口、ruff/mypy 配置 |
| `AGENTS.md` | 105 | AI agent 维护须知（仓库地图 / 必读路由 / 门禁） |
| `README.md` | 84 | 项目门面与文档导航 |

### `avbook`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/__init__.py` | 1 | AvBook —— 本地 SQLite 数据展示站（只读展示 data/javdb.db）。 |
| `avbook/app.py` | 112 | AppContext：一次站点运行（或一个独立测试用例）的应用上下文实例。 |
| `avbook/config.py` | 494 | 站点配置与主题：Settings（不可变路径与站点设置）+ config.toml 读取与主题生成。 |
| `avbook/constants.py` | 126 | 纯常量定义（不依赖 db / userdb / sqlite3，供数据层、视图层、服务层共同引用）。 |

### `avbook/db`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/db/__init__.py` | 9 | avbook/db/ —— 主库只读查询包。 |
| `avbook/db/actors.py` | 216 | 演员查询、类型计数与叠加用户覆盖后的演员标签统计（全部显式接收 con / ov / catalog / cache）。 |
| `avbook/db/cache.py` | 109 | 有界缓存 BoundedCache（LRU + TTL + 过期清理 + singleflight）。 |
| `avbook/db/connection.py` | 22 | 主库只读连接工厂。 |
| `avbook/db/detail.py` | 167 | 详情页数据查询：影片、演员、磁力、预览图、相关影片与播放源（全部显式接收 con）。 |
| `avbook/db/entities.py` | 121 | 厂商/系列/导演/片商实体名称与作品数查询（全部显式接收 con）。 |
| `avbook/db/filters.py` | 262 | 筛选条件 SQL 拼装（WhereClause / build_where）与有效标签子查询。 |
| `avbook/db/listing.py` | 438 | 影片列表查询：游标 keyset 分页、尾页反向取数、预算早停扫描回退、count 缓存与 LTX 候选。 |
| `avbook/db/repo.py` | 295 | CatalogRepo：绑定单个主库文件路径的只读查询仓储实例。 |
| `avbook/db/tags.py` | 184 | 标签展示视图查询（显式接收 con / 覆盖快照 ov / TagCatalog）。 |

### `avbook`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/errors.py` | 34 | 领域异常：替代用内建 KeyError / ValueError 表达业务 404/400/409 的做法。 |

### `avbook/etl`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/etl/__init__.py` | 4 | avbook/etl/ —— 展示库构建 ETL 包（解析 / 物化 / 增量 / 标签覆盖校验 / 管线编排）。 |
| `avbook/etl/ddl.py` | 110 | ETL DDL 与构建常量：表结构与索引唯一事实来源为包内 avbook/schema.sql。 |
| `avbook/etl/finalize.py` | 83 | ETL 收尾编排：标签词表/别名/面板/概念统一构建与 meta 写入。 |
| `avbook/etl/incremental.py` | 336 | 增量构建：基于现有主库只重解析变化影片（taxonomy 未变时）。 |
| `avbook/etl/ltx.py` | 173 | LTX 标签批量补标逻辑（供 ETL pipeline 与 tools/add_ltx_tag.py CLI 共用）。 |
| `avbook/etl/ltx_export.py` | 327 | LTX 破解下载链接导出（只读主库，输出 CSV 元信息表 + 纯链接 TXT）。 |
| `avbook/etl/materialize.py` | 264 | 物化阶段：parsed 库 + taxonomy 生成标签表与索引，产出纯净基座主库。 |
| `avbook/etl/overrides.py` | 303 | ETL 标签名/别名/面板映射构建与用户覆盖可解析性校验（主库不写用户覆盖）。 |
| `avbook/etl/parse.py` | 609 | 解析阶段：爬虫源库原始 JSON → javdb_parsed.db + raw_tags 旁路库（与 taxonomy 无关）。 |
| `avbook/etl/pipeline.py` | 82 | ETL 统一入口：全量 / from_parsed / 增量构建编排与 LTX 后处理钩子。 |
| `avbook/etl/util.py` | 241 | ETL 通用工具：JSON/zlib 解码、类型转换、表信息、raw_tags 写入器、磁力列回填与路径解析。 |

### `avbook`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/filter_url.py` | 323 | filter_url.py —— FilterSpec 与 URL Query / Cookie 的双向编解码，以及列表路由解析。 |
| `avbook/filtering.py` | 453 | avbook.filtering —— 筛选条件唯一不可变模型 FilterSpec 与游标编码。 |
| `avbook/giscus.py` | 71 | giscus 评论区配置（评论实体在 GitHub Discussions，本站只嵌 iframe）。 |
| `avbook/http_types.py` | 37 | HTTP 响应值对象：handler 只构造 HttpResponse，由 server 单一出口统一写出。 |
| `avbook/images.py` | 311 | avbook/images.py —— 封面/缩略图/预览图/头像代理：拉取 CDN 图片、XOR 解码、磁盘缓存。 |
| `avbook/paths.py` | 30 | 包内静态路径常量（不含可变的运行数据路径状态；运行路径统一由 config.Settings 解析）。 |
| `avbook/preview.py` | 106 | 预览图压缩 / 还原唯一实现（构建端 ETL 与展示端 db/detail 共用同一正则与规则）。 |
| `avbook/schema.sql` | 191 | — |
| `avbook/server.py` | 453 | avbook/server.py —— 本地媒体库展示站 HTTP 适配层（stdlib ThreadingHTTPServer）。 |

### `avbook/services`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/services/__init__.py` | 1 | 应用用例编排层（连接数据层 db/userdb 与纯视图层 views）。 |
| `avbook/services/catalog.py` | 296 | 目录/列表/详情/清单/设置页用例编排：通过 AppContext 实例读写数据，返回强类型 ViewModel。 |
| `avbook/services/library.py` | 89 | 个人库与站点设置用例（标记、清单、演员/实体收藏、导航栏/工具栏/喜欢的标签）：封装 UserStore 调用。 |
| `avbook/services/models.py` | 62 | 页面 ViewModel 强类型定义（不可变 dataclass）。 |
| `avbook/services/presenter.py` | 43 | 视图上下文组装：从 AppContext 的 repo / users 一次性读取数据，组装纯数据 ViewContext（不含任何回调）。 |
| `avbook/services/tags.py` | 156 | 标签覆盖与收藏标签用例：只写用户库覆盖表，查询侧通过覆盖快照实时叠加，主库严格只读。 |
| `avbook/services/theme.py` | 57 | 站点主题用例：读取/保存/清除设置页主题覆盖，组装当前生效主题信息。 |

### `avbook/static`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/static/comments.js` | 114 | 详情页评论区：giscus（评论实体在 GitHub Discussions，本站只嵌 iframe）。 |
| `avbook/static/core.js` | 106 | 前端公共基础：toast / 复制文本 / JSON API 封装（window.AVBook 命名空间） |
| `avbook/static/detail.js` | 368 | 详情页交互：磁链筛选/排序、预览图灯箱、预告片播放、详情 tabs、标签编辑弹窗 |
| `avbook/static/hls.min.js` | 2 | — |
| `avbook/static/list.js` | 73 | 列表页交互：筛选面板分类展开/收起、标签面板收起、排除模式开关 |
| `avbook/static/lists.js` | 346 | 个人库交互：想看/看过标记、存入清单弹窗、清单增删改、演员/实体收藏 |
| `avbook/static/settings.js` | 227 | 设置页交互：导航栏/工具栏链接编辑器、我喜欢的标签编辑弹窗与移除 |
| `avbook/static/style.css` | 1690 | JavDB 本地数据展示站 —— 列表页仿 javdb585.com/tags?c10=1（Bulma 风格），详情页沿用 JavDB 样式 |
| `avbook/static/tag_queue.js` | 96 | 详情页标签自动保存队列（纯逻辑，无 DOM 依赖；浏览器挂到 window.AVBook.TagQueue，Node 下可 require 做单测） |

### `avbook`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/tagcatalog.py` | 244 | 主库标签词表不可变快照（TagCatalog）。 |
| `avbook/tags_overlay.py` | 285 | 有效标签唯一真相源：用户覆盖不可变快照（TagOverrideSnapshot）与有效标签 SQL 生成。 |

### `avbook/taxonomy`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/taxonomy/aliases.toml` | 484 | — |
| `avbook/taxonomy/concepts.toml` | 253 | — |
| `avbook/taxonomy/panels.toml` | 4038 | — |

### `avbook`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/taxonomy.py` | 304 | avbook/taxonomy.py —— 标签分类数据（面板 / 别名 / 跨类型概念）加载与校验。 |

### `avbook/userdb`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/userdb/__init__.py` | 24 | avbook/userdb/ —— 用户状态库包（WAL 模式独立 SQLite 库）。 |
| `avbook/userdb/core.py` | 297 | 用户库基座：常量、参数校验、连接生命周期、写事务与版本化迁移。 |
| `avbook/userdb/store.py` | 547 | UserStore：绑定单个用户库文件的实例，承载全部个人库用例。 |

### `avbook/views`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `avbook/views/__init__.py` | 5 | avbook/views/ —— 纯 HTML 视图包（不 import db / userdb / config，零文件 IO）。 |
| `avbook/views/components.py` | 309 | 列表页通用组件：卡片、tabs、筛选面板、工具栏、分页、小卡片。 |
| `avbook/views/constants.py` | 39 | 纯视图 UI 常量（导航类型、筛选 tabs、排序按钮、SVG 图标等）。 |
| `avbook/views/context.py` | 92 | 纯视图上下文与演员统计模型：只包含纯数据与内存查表方法，无任何回调/IO/配置读取。 |
| `avbook/views/detail_page.py` | 593 | 影片详情页模板与磁力/标签编辑弹窗组件（纯渲染）。 |
| `avbook/views/formatting.py` | 72 | 纯格式化与图片/番号 URL 辅助函数（无数据层依赖）。 |
| `avbook/views/layout.py` | 84 | 页面框架：顶部导航、搜索栏、页脚。 |
| `avbook/views/links.py` | 124 | 筛选链接与标签链接生成（纯函数 + ViewContext 只读映射，直接消费 FilterSpec）。 |
| `avbook/views/list_page.py` | 346 | 列表/搜索/演员/LTX/404 页面模板（纯渲染）。 |
| `avbook/views/lists_page.py` | 234 | 清单页、收藏/想看等集合页模板（纯渲染）。 |
| `avbook/views/settings_page.py` | 234 | 站点设置页模板（导航栏/工具栏快捷按钮/我喜欢的标签编辑）。 |

### `tools`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `tools/add_ltx_tag.py` | 26 | tools/add_ltx_tag.py —— 薄 CLI：给 /ltx 条件命中的影片批量添加「LTX破解」标签。 |
| `tools/build_site_db.py` | 84 | tools/build_site_db.py —— 展示站只读库构建 CLI（薄封装，核心实现位于 avbook/etl/）。 |
| `tools/cache_list_images.py` | 409 | tools/cache_list_images.py —— 预缓存某个列表页（到最后一页）所有影片详情页用到的图片。 |
| `tools/check.py` | 92 | tools/check.py —— 一键质量门禁（本地与 CI 共用）。 |
| `tools/check_taxonomy.py` | 170 | tools/check_taxonomy.py —— 标签分类数据自检（taxonomy TOML 静态校验 + 展示库 v3 数据校验）。 |
| `tools/export_ltx_links.py` | 27 | tools/export_ltx_links.py —— 薄 CLI：导出主库中所有 LTX 破解下载链接。 |
| `tools/init_db.py` | 61 | tools/init_db.py —— 用 avbook/schema.sql 创建空的展示库 data/javdb.db（schema v3）。 |
| `tools/make_favicon.py` | 79 | tools/make_favicon.py —— 生成站点 favicon（ico + svg）。 |
| `tools/pack_release.py` | 358 | tools/pack_release.py —— 打包 Windows 开箱即用便携版 zip（内置 Python 运行时 + 数据库）。 |
| `tools/repo_map.py` | 191 | tools/repo_map.py —— 生成 docs/MAP.md（仓库地图：文件清单、路由映射、数据表关系）。 |
| `tools/sync_db.py` | 93 | tools/sync_db.py —— 把爬虫项目的主库同步到展示站 data/javdb.db。 |
| `tools/taxonomy_query.py` | 179 | tools/taxonomy_query.py —— 只读查询 avbook/taxonomy/*.toml（无需整读 TOML 文件，省 token）。 |

### `tests/js`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `tests/js/tag_queue.test.cjs` | 160 | — |

### `tests`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `tests/support.py` | 415 | 测试共享支撑：富夹具数据库构建、临时库隔离、本地 HTTP 测试服务。 |
| `tests/test_api_userdb.py` | 181 | 用户库标记/清单/收藏标签/导航栏与工具栏设置接口数据层测试。 |
| `tests/test_bounded_cache.py` | 122 | 有界缓存 BoundedCache 与实例缓存键空间治理测试（容量、TTL、singleflight、版本失效）。 |
| `tests/test_comments.py` | 197 | 评论区（giscus）测试：配置优先级/开关/term、详情页评论区块渲染与脚本引用。 |
| `tests/test_connections.py` | 128 | 实例隔离、会话连接生命周期、只读保护与版本化用户库迁移测试。 |
| `tests/test_docs_contract.py` | 167 | 文档契约测试：代码中的对外契约必须在 docs/ 中有对应描述。 |
| `tests/test_effective_tags_consistency.py` | 281 | 有效标签单一真相源验证（阶段 7）：SQL ↔ Python 集合对拍、去 ATTACH、统计一致性。 |
| `tests/test_empty_db_and_etl.py` | 123 | 空库查询、TagCatalog 只读缓存与 ETL 词表收尾/用户覆盖可解析性校验测试。 |
| `tests/test_etl_magnet_sync.py` | 281 | 磁力计数重算与增量磁力差异检测测试。 |
| `tests/test_exceptions_and_schema.py` | 65 | 用户设置损坏回退、游标/词表非法输入与 DDL 单一事实来源测试。 |
| `tests/test_filter_url_and_errors.py` | 262 | 阶段 10 专项验收：FilterSpec/URL 往返、领域异常 HTTP 映射、多 Set-Cookie 下发。 |
| `tests/test_filtering.py` | 105 | FilterSpec 纯模型、语义 basic filter（去中文 label）与跨入口一致性测试。 |
| `tests/test_fixture_filters.py` | 100 | 夹具库筛选行为测试：标签筛选仅类别页生效、query_movies 标签条件、tag_id v3 与旧覆盖解析。 |
| `tests/test_golden_filters.py` | 154 | 筛选/分页外部行为 Golden 快照测试。 |
| `tests/test_http_actor_ltx.py` | 167 | 演员页类型面板与 LTX 候选页 HTTP 测试。 |
| `tests/test_http_pages.py` | 312 | 页面渲染与 HTTP 冒烟测试：标签面板隐藏不存在标签、ED2K 链接清理、空库与设置/收藏接口。 |
| `tests/test_http_pagination.py` | 227 | 列表分页 HTTP 行为测试：尾页 lastpage 计数跳转与游标 keyset 翻页。 |
| `tests/test_ltx_and_lists.py` | 166 | LTX 默认工具栏动态解析与清单总览批量查询（N+1 消除）测试。 |
| `tests/test_ltx_export.py` | 276 | LTX 下载链接导出工具测试（avbook/etl/ltx_export.py 与 tools/export_ltx_links.py）。 |
| `tests/test_preview_and_sort.py` | 127 | 磁力更新时间排序（回填 + 游标分页）与预览图压缩测试。 |
| `tests/test_safety_guards.py` | 216 | 数据安全护栏、纯视图默认参数与连接生命周期回归测试（阶段 6 新增）。 |
| `tests/test_tag_modal_favorite.py` | 123 | 详情页标签编辑弹窗（我喜欢的标签快捷分组 + 自动保存）与前端模块化静态资源测试。 |
| `tests/test_tag_overrides_readonly.py` | 240 | 阶段 3 测试：标签覆盖只写用户库，主库严格只读，查询侧实时叠加覆盖。 |
| `tests/test_theme_and_static.py` | 409 | 主题配置、CSS 变量默认值一致性、taxonomy 静态校验与图片域名白名单测试。 |
| `tests/test_tools_cli.py` | 184 | 命令行工具测试：add_ltx_tag 补标与 cache_list_images 辅助函数。 |
| `tests/test_video_code_lookup.py` | 104 | 番号前缀匹配（video_code）SQL 语义等价性与索引走查测试。 |
| `tests/test_views_pure.py` | 167 | 纯视图渲染与契约测试：零数据库、零临时文件、零文件 IO 即可完成全部页面渲染。 |

### `docs`

| 文件 | 行数 | 职责 |
|---|---:|---|
| `docs/使用与运维.md` | 646 | 使用与运维 |
| `docs/工具命令行参考.md` | 283 | 工具命令行参考 |
| `docs/开发与测试.md` | 233 | 开发与测试 |
| `docs/数据与ETL.md` | 734 | 数据与ETL |
| `docs/架构与契约.md` | 977 | 架构与契约 |

## 路由 → 用例 / 处理函数映射

### JSON API（`API_ROUTES`）

| 路径 | 方法 | 处理函数 |
|---|---|---|
| `/api/mark` | GET | `avbook.services.library.mark_get` |
| `/api/mark` | POST | `avbook.services.library.mark_set` |
| `/api/movie_tags` | GET | `avbook.server`（lambda 内联调用 service） |
| `/api/movie_tags/save` | POST | `avbook.server`（lambda 内联调用 service） |
| `/api/movie_tags/reset` | POST | `avbook.server`（lambda 内联调用 service） |
| `/api/actor_favorite` | GET | `avbook.services.library.actor_favorite_get` |
| `/api/actor_favorite` | POST | `avbook.services.library.actor_favorite_set` |
| `/api/entity_favorite` | GET | `avbook.services.library.entity_favorite_get` |
| `/api/entity_favorite` | POST | `avbook.services.library.entity_favorite_set` |
| `/api/settings/navbar` | GET | `avbook.services.library.navbar_get` |
| `/api/settings/navbar/save` | POST | `avbook.services.library.navbar_save` |
| `/api/settings/toolbar` | GET | `avbook.services.library.toolbar_get` |
| `/api/settings/toolbar/save` | POST | `avbook.services.library.toolbar_save` |
| `/api/settings/favorite_tags` | GET | `avbook.services.library.favorite_tags_get` |
| `/api/settings/favorite_tags/save` | POST | `avbook.services.library.favorite_tags_save` |
| `/api/settings/theme` | GET | `avbook.services.theme.theme_get` |
| `/api/settings/theme/save` | POST | `avbook.services.theme.theme_save` |
| `/api/settings/theme/reset` | POST | `avbook.services.theme.theme_reset` |
| `/api/lists` | GET | `avbook.services.library.lists_index` |
| `/api/lists/create` | POST | `avbook.services.library.list_create` |
| `/api/lists/toggle` | POST | `avbook.services.library.list_toggle_item` |
| `/api/lists/rename` | POST | `avbook.services.library.list_rename` |
| `/api/lists/delete` | POST | `avbook.services.library.list_delete` |

### 页面与资源路由（`PAGE_ROUTES`）

| 方法 | 正则 | 处理函数 |
|---|---|---|
| GET | `/v/(?P<mid>[^/]+)/?` | `avbook.server.Handler._ep_detail` |
| GET | `/lists` | `avbook.server.Handler._ep_lists` |
| GET | `/lists/(?P<key>.+)` | `avbook.server.Handler._ep_collection` |
| GET | `/ltx` | `avbook.server.Handler._ep_ltx` |
| GET | `/setting` | `avbook.server.Handler._ep_setting` |
| GET | `/img` | `avbook.server.Handler._ep_image` |
| GET | `/theme\.css` | `avbook.server.Handler._ep_theme_css` |
| GET | `/static/(?P<name>[^/]+)` | `avbook.server.Handler._ep_static` |
| GET | `/favicon\.ico` | `avbook.server.Handler._ep_favicon` |
| GET | `/api/status` | `avbook.server.Handler._ep_status` |

## 主库数据表关系（`avbook/schema.sql`）

共 1 张表：`meta`。

外键引用关系：

- （schema 未声明外键，关系由查询代码维护）

用户库表见 `avbook/userdb/core.py`（`_SCHEMA_V1_DDL`），独立文件 `data/javdb_user.db`，与主库不 ATTACH。
