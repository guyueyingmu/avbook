# 数据与ETL

面向数据维护者与开发者：主库 schema v3 与用户库结构、标签身份与 TOML 词表（SSOT）、有效标签覆盖原理，以及上游源库要求、构建模式、LTX 补标与图片预缓存。

## 目录

- [第一部分：数据库与标签体系](#第一部分数据库与标签体系)
- [第二部分：数据构建与 ETL](#第二部分数据构建与-etl)

---

## 第一部分：数据库与标签体系

面向开发者与数据维护者：说明展示主库（schema v3）与用户库的表结构、索引、标签身份规则、TOML 分类数据源（SSOT），以及「有效标签」如何在运行期不改主库的前提下实时叠加用户覆盖。

### 1. 双库总览

| 维度 | 展示主库 `data/javdb.db` | 用户状态库 `data/javdb_user.db` |
|---|---|---|
| 职责 | 影片元数据、演员/实体字典与关系、标签基座与词表、磁力、预览图、播放源、相关推荐 | 个人标记、自定义清单、收藏、影片标签覆盖、导航/工具栏/喜欢标签设置 |
| Schema 版本 | `meta.schema_version = '3'`（ETL 构建写入） | `PRAGMA user_version = 2`（`USER_DB_VERSION = 2`） |
| DDL 事实来源 | 包内 [`avbook/schema.sql`](../avbook/schema.sql)（ETL 的 `ddl.py` 直接从它切分语句） | `avbook/userdb/core.py`（`_SCHEMA_V1_DDL` + 按 `PRAGMA user_version` 版本化迁移 `_migrate_schema`） |
| 写入方 | 仅离线 ETL 构建脚本与维护工具（`add_ltx_tag.py --apply`） | `UserStore`（HTTP 服务、用户操作） |
| 运行期连接 | `file:...?mode=ro`（URI）+ `PRAGMA query_only=1` + `cache_size=-64000` + `temp_store=MEMORY` + `busy_timeout=8000` | 读写连接（`timeout=10`、`check_same_thread=False`）+ `PRAGMA journal_mode=WAL` + `synchronous=NORMAL` + `foreign_keys=ON` + `busy_timeout=8000` |
| Journal 模式 | `DELETE`（不需要持久 `-wal`） | `WAL`（读写并发更友好，运行时有 `-wal`/`-shm`） |
| 表存储组织 | 全部 `WITHOUT ROWID`（主键即聚簇键，省空间、按主键范围查快） | 普通 rowid 表（`lists` 使用 `AUTOINCREMENT`） |
| 运行期 ATTACH | **运行期服务绝不 ATTACH 用户库**（标签覆盖用快照生成纯主库 SQL 叠加） | 独立连接访问，每次写操作配 `threading.RLock` 保护 |

**解耦收益**：主库可以自由删除重建、原子替换或换文件，用户的清单/收藏/标记/标签覆盖完全不受影响；主库在任何运行期 SQL 下都不可能被误写。

### 2. 主库 Schema v3（15 张表 + 21 个普通索引）

```mermaid
erDiagram
    movies ||--o{ movie_actors : "id = movie_id"
    actors ||--o{ movie_actors : "actor_id"
    movies ||--o{ movie_tags : "id = movie_id"
    tags ||--o{ movie_tags : "tag_id"
    tags ||--o{ tag_aliases : "tag_id"
    tags ||--o{ panel_items : "tag_id"
    tags ||--o{ concept_tags : "tag_id"
    concepts ||--o{ concept_tags : "concept_id"
    movies ||--o{ magnets : "id = movie_id"
    movies ||--o{ preview_images : "id = movie_id"
    movies ||--o{ play_sources : "id = movie_id"
    movies ||--o{ related_movies : "id = movie_id"
    movies }o--|| entities : "maker/publisher/series/director_id"

    tags {
        text tag_id PK "t{type}:{标签id或规范名}"
        int type "0..4"
        text name "规范名（面板优先）"
        int movie_count "基座影片计数"
    }
    panel_items {
        int type PK
        text param PK "c0..c7"
        text value PK "面板值（URL句柄）"
        text label "繁体/面板显示名"
        text tag_id "t{type}:{value}"
        int sort
    }
```

> 注：SQLite 外键在 `schema.sql` 中未声明 `FOREIGN KEY` 约束（主库只读、由构建期保证一致性，去掉 FK 可加快物化批量写入）。逻辑引用关系如上图。所有 `related_movies.rel_id` 指向关联影片 ID，不强制在库内存在对应行（展示层 `get_movies_by_ids` 自动过滤掉本地缺库的推荐项）。

#### 2.1 各表字段说明

##### `meta` — 元数据键值表（PK `key`）
ETL 构建（`etl/finalize.py:write_meta`）写入的键包括：`schema_version`(`'3'`)、`built_at`、`source_db`、`movie_count`、`missing_detail_count`、`bad_json_count`、`tag_count`、`movie_tag_count`、`tag_alias_count`、`panel_item_count`、`panel_item_dropped_count`、`concept_count`、`concept_tag_count`、`tag_overrides_resolvable`、`tag_overrides_skipped`、`actor_count`、`movie_actor_count`、`entity_count`、`preview_image_count`、`play_source_count`、`related_count`、`magnet_app_count`、`magnet_web_count`、`taxonomy_digest`、`last_mode`(`full`/`from_parsed`/`incremental`)、`changed_movies`、`deleted_movies`、`parsed_at`、`raw_tags_built_at`。

##### `movies` — 影片主表（PK `id`，29 列）
| 列 | 类型 / 默认 | 说明 |
|---|---|---|
| `id` | TEXT PK | 目标站影片 ID（`[A-Za-z0-9]{2,16}`） |
| `number` | TEXT NOT NULL | 番号（如 `ABC-123`） |
| `number_letter` | TEXT | 番号字母前缀（`video_code` 页精确匹配用） |
| `title` / `origin_title` | TEXT | 标题（常含番号前缀）/ 原始标题 |
| `summary` | TEXT | 简介（可选展示） |
| `cover_url` / `thumb_url` | TEXT | 封面大图 / 列表缩略图 URL |
| `duration` | INTEGER | 时长（分钟） |
| `release_date` | TEXT | 发行日期，统一 `YYYY-MM-DD`（缺失为 NULL） |
| `score` | REAL | 评分（原始接口字符串转 REAL，保证数值排序正确） |
| `type` | INTEGER NOT NULL DEFAULT 0 | 类别：`0` 有码、`1` 无码、`2` 欧美、`3` FC2、`4` 动漫 |
| `want_watch_count` / `watched_count` | INTEGER DEFAULT 0 | 目标站想看人数 / 看过人数（**站点统计，不是本地用户标记**） |
| `reviews_count` / `comments_count` | INTEGER DEFAULT 0 | 评价数 / 短评数 |
| `magnets_count` | INTEGER DEFAULT 0 | 磁力数量（驱动「含磁链」`c10=1` 过滤） |
| `magnets_latest_at` | TEXT | 该影片全部磁力/ED2K 行的最大 `created_at`（`YYYY-MM-DD`），用于磁力更新排序 |
| `has_cnsub` | INTEGER DEFAULT 0 | 是否含中文字幕（驱动「字幕」筛选） |
| `has_preview_video` / `has_preview_images` | INTEGER DEFAULT 0 | 是否有官方试看 / 预览图 |
| `can_play` | INTEGER DEFAULT 0 | 是否可在线播放（驱动「可播放」筛选） |
| `play_subtitle` | INTEGER DEFAULT 0 | 播放源字幕标记 |
| `preview_video_url` | TEXT | 官方试看 m3u8（带时效签名，可能过期） |
| `maker_id` / `publisher_id` / `series_id` / `director_id` | TEXT | 四个实体 ID（名称存 `entities` 表，主表不冗余名称） |
| `updated_at` | INTEGER | 源库抓取时间戳最大值（增量构建对比用） |

##### `entities` — 实体字典（PK `(kind, entity_id)`，`WITHOUT ROWID`）
- `kind`：CHECK 限制为 `'maker'`（片商）、`'publisher'`（发行商）、`'series'`（系列）、`'director'`（导演）。
- `entity_id`、`name`（NOT NULL）。
- 普通索引：`idx_entities_name(kind, name)`（支持按名称模糊搜实体）。

##### `actors` 与 `movie_actors` — 演员字典与关系
- `actors`：PK `actor_id`；`name`、`gender`、`avatar_url`。索引 `idx_actors_name(name)`。
- `movie_actors`：PK `(movie_id, actor_id)`；`seq` 保留接口返回的演员顺序（详情页按 `seq` 排）。反向索引 `idx_movie_actors_actor(actor_id, movie_id)`（服务演员作品页与演员影片数统计）。

##### `tags`、`tag_aliases`、`movie_tags` — 标签三表
- **`tags`**（PK `tag_id`）：`tag_id`（如 `t0:23`）、`type`（CHECK `0..4`）、`name`（该 type 下的规范名）、`movie_count`（**基座**影片数冗余，默认 0）。注意 v3 **故意不设 `UNIQUE(type, name)`**：不同标签 ID 可能同名，名称只作展示与别名解析入口，身份只认 `tag_id`。
- **`tag_aliases`**（PK `(type, raw_name)`）：`tag_id` 指向对应标签。存「构建期观测到的原始 `tags[].name` → tag_id 众数映射」与 `aliases.toml` 兜底，供 `tag=原始名` 和 `ex=原始名` 解析。
- **`movie_tags`**（PK `(movie_id, tag_id)`）：影片-标签基座关系，只存纯净基座（含 LTX 维护补标，不含用户覆盖）。
  - 普通索引：`idx_movie_tags_tag(tag_id, movie_id)`（反向按标签查影片的覆盖索引，与 PK 双向覆盖）。

##### `panel_items` — 筛选面板项物化表
- 列：`type`、`param`（`c0`–`c7` 等）、`value`（面板值，即目标站标签 ID，兼作 URL 兼容句柄）、`label`（该类别下的显示名，常为繁体）、`tag_id`、`sort`（面板顺序）。
- 约束：PK `(type, param, value)` + **`UNIQUE (type, tag_id)`**（同一类别同一标签在面板里最多出现一次）。
- 普通索引：`idx_panel_items_tag(type, tag_id)`。
- 构建期过滤：只收 `kind="tag"` 的项，`tag_id = t{type}:{value}` 必须在库中真实存在且该类别影片数 > 0，否则丢弃并计入 `panel_item_dropped_count`（通过 `UNIQUE` 去重失败的后者也丢弃）。因此**空库或稀疏夹具库里，面板只会渲染库中实际存在非空标签的项**。

##### `concepts` 与 `concept_tags` — 跨类型概念桥
- `concepts`（PK `concept_id`）：`concept_id` 即概念名（如 `'单体作品'`、`'LTX破解'`），`name` 同 `concept_id`。
- `concept_tags`（PK `(concept_id, tag_id)`）：每个概念在各 type 下对应的 `tag_id`。普通索引 `idx_concept_tags_tag(tag_id)`。
- 生成规则（`etl/overrides.py:import_concepts`）：遍历 `tags` 每一行，用 `taxonomy.concept_of(type, name)` 求 `concept_id` 后插入——**`concept_of` 优先取 `concepts.toml` 的显式映射，未列出时「同名即同概念」**。
- 使用边界：**只服务例外场景**（演员页 `t=k/s/l` 芯片与统计、`c10` 里的 `single`/`ltx_playable`、搜索/实体页 `f=single` Tab）。普通类别标签筛选不做跨类型展开，只按当前类别 `tag_id` 过滤。

##### `magnets` — 统一磁力表（PK `(movie_id, seq)`）
| 列 | 说明 |
|---|---|
| `movie_id`, `seq` | 影片 ID 与接口顺序序号（web 占位行可为 -1） |
| `type` | `'magnet'` 或 `'ed2k'`（CHECK） |
| `name` / `hash` / `size` | 文件名 / 哈希 / 大小（MB，INTEGER） |
| `cnsub` / `hd` / `files_count` | 字幕标记 / 高清标记 / 文件数 |
| `created_at` | 磁力发布日期 `YYYY-MM-DD` |
| `url` | **仅 ed2k 存真实链接**；magnet 一律为 NULL（展示端按 `hash` 拼 `magnet:?xt=urn:btih:{hash}`） |
| `pikpak_url` | **导入时一律置空**（展示站不使用） |
| `tags_json` | JSON 数组文本（如 `["高清","字幕"]`） |
| `locked` | 兼容 `web_ed2k` 登录墙占位行标记（默认 0） |
| `source` | `'app'`（接口）或 `'web'`（`web_ed2k` 导入） |

##### `preview_images`、`play_sources`、`related_movies` — 其他影片子表
- `preview_images`（PK `(movie_id, seq)`）：`url` 存 **large 大图**地址，可能经过压缩（见 2.3 节）。
- `play_sources`（PK `(movie_id, sid)`）：`name` 播放源名称。
- `related_movies`（PK `(movie_id, kind, seq)`）：`kind` CHECK 为 `'actor'`（演员相关作品）或 `'relative'`（你可能也喜欢），`rel_id` 为推荐影片 ID，`seq` 保留接口顺序。普通索引 `idx_related_rel(rel_id)`。

#### 2.2 主库 21 个普通索引全清单

除上述各表 `PRIMARY KEY` / `UNIQUE` 自动索引外，`schema.sql` 显式创建 21 个普通索引：

| 表 | 索引名（列，顺序即定义顺序） |
|---|---|
| `entities` | `idx_entities_name(kind, name)` |
| `actors` | `idx_actors_name(name)` |
| `movie_actors` | `idx_movie_actors_actor(actor_id, movie_id)` |
| `movie_tags` | `idx_movie_tags_tag(tag_id, movie_id)` |
| `panel_items` | `idx_panel_items_tag(type, tag_id)` |
| `concept_tags` | `idx_concept_tags_tag(tag_id)` |
| `related_movies` | `idx_related_rel(rel_id)` |
| `movies`（14 个） | `idx_movies_date(release_date DESC)`、`idx_movies_number_nc(number COLLATE NOCASE)`、`idx_movies_number_letter_nc(number_letter COLLATE NOCASE)`（番号前缀匹配：`/video_codes/<code>` 与 `/lists` 收藏番号计数，避免 `UPPER()` 导致全表扫描）、`idx_movies_magnets_at(magnets_latest_at DESC)`；类别复合：`idx_movies_type_date(type, release_date DESC)`、`idx_movies_type_score(type, score DESC)`、`idx_movies_type_want(type, want_watch_count DESC)`、`idx_movies_type_watched(type, watched_count DESC)`、`idx_movies_type_reviews(type, reviews_count DESC)`、`idx_movies_type_magnets_at(type, magnets_latest_at DESC)`；实体页复合：`idx_movies_maker(maker_id, release_date DESC)`、`idx_movies_publisher(publisher_id, release_date DESC)`、`idx_movies_series(series_id, release_date DESC)`、`idx_movies_director(director_id, release_date DESC)` |

**刻意不建的索引**（查询性能考虑）：
- 不给 `duration`、`can_play`、`has_cnsub` 等低选择性布尔列单独建索引；`filters.py` 时长条件写作 `+m.duration>...` 刻意用一元 `+` 让 SQLite 放弃误选时长索引全量排序，改走 `(type, release_date DESC)` 索引扫描并提前 LIMIT（注释实测 0–30ms）。
- `magnets` 的按日期筛 LTX 走 `movies.magnets_latest_at` 或磁力子表关联。

#### 2.3 预览图压缩约定（`avbook/preview.py`）

预览图往往几十张 URL 只差末尾数字（如 `..._l_0.jpg` ~ `..._l_11.jpg`），逐行存很占空间：

- **正则**：`PREVIEW_URL_RE = ^(.*?)(\d+)(\.[A-Za-z0-9]+)$`，把 URL 拆成 `(前缀, 数字编号, 扩展名)`。
- **压缩规则** `compact_preview_rows`：一组按 `seq` 升序的行，必须满足**行数 > 1、`seq` 恰好从 0 连续递增、前缀和扩展名全部一致、数字编号从某个 `base_num` 起逐张 +1**，才只保留 **`seq` 最大（即最后一张）的一行**；任何一项不满足（跳号、seq 不从 0 起、前缀混用）就保留全部行。
- **还原规则** `expand_preview_rows`：当查询出的行**只有 1 行且 `seq > 0`** 时视为压缩行，用 `derive_preview_urls(seq, url)` 以 `start = num - seq`（`start >= 0`）反推出 `seq` 为 `0..seq` 的完整 `seq + 1` 个 URL；否则原样返回各行 URL。
- **构建与展示共用**：ETL 在物化时调用 `compact_preview_table` 建新表替换旧表；展示端 `db/detail.py:get_preview_images` 调 `expand_preview_rows` 还原。两处共用同一个模块，保证永不失配。列表缩略图则由展示层按 `_l_ → _s_` 规则从大图 URL 派生。

### 3. 用户库 Schema（7 张业务表，`user_version = 2`）

#### 3.1 表结构

| 表名 | 主键 | 列（含默认值） | 普通索引与说明 |
|---|---|---|---|
| `movie_marks` | `movie_id` | `want`(0)、`watched`(0)、`want_at`、`watched_at`、`updated_at` | `idx_user_marks_want(want, movie_id)`、`idx_user_marks_watched(watched, movie_id)`；`want`/`watched` 各自独立 0/1，时间戳为 Unix **毫秒** |
| `lists` | `id`（`INTEGER PRIMARY KEY AUTOINCREMENT`） | `name`（`UNIQUE COLLATE NOCASE`）、`created_at`、`updated_at` | 名称大小写不敏感唯一；长度 ≤ 50 字 |
| `list_items` | `(list_id, movie_id)` | `added_at` | 外键 `list_id REFERENCES lists(id) ON DELETE CASCADE`（代码删除清单时也显式先删 `list_items` 并放在同一事务）；索引 `idx_user_items_movie(movie_id)`、`idx_user_items_list_added(list_id, added_at DESC)` |
| `actor_favorites` | `actor_id` | `created_at` | `idx_user_actor_favs_created(created_at DESC)` |
| `entity_favorites` | `(kind, entity_id)` | `created_at` | `idx_user_entity_favs_created(created_at DESC)`；`kind` 代码层白名单 `userdb.constants.ENTITY_KINDS = ('director', 'maker', 'series', 'video_code')` |
| `movie_tag_overrides` | `(movie_id, tag_id)` | `tag_name`（默认 `''`）、`action`（CHECK `IN ('add','remove')`）、`created_at`、`updated_at` | `idx_user_tag_overrides_movie(movie_id)`、`idx_user_tag_overrides_tag(tag_id, movie_id, action)`（v2 新增） |
| `site_settings` | `key` | `value`（JSON 文本）、`updated_at` | 键固定三种：`navbar_items`、`toolbar_buttons`、`favorite_tags` |

另有一张 SQLite 自动生成的系统表 `sqlite_sequence`（因 `lists.id AUTOINCREMENT` 而产生，不属于业务表，所以常看到 8 张表）。

#### 3.2 版本化迁移与事务模型（`userdb/core.py`）

- **连接模型**：每个 `UserStore` 实例继承 `UserCore`，内部持有 `self._con`（首次访问惰性打开并迁移）与一把 **`threading.RLock`**。由于 HTTP 服务是多线程 `ThreadingHTTPServer` 而用户库连接是单实例共享（`check_same_thread=False`），所有读写都在 `with store._lock:` 下串行进入；多步写操作显式 `BEGIN IMMEDIATE` → `COMMIT`，异常 `ROLLBACK` 保证原子性。
- **迁移流程** `_migrate_schema(con)`：
  - `ver < 1`：执行 `_SCHEMA_V1_DDL`（`CREATE TABLE IF NOT EXISTS` 全部 7 张表与索引），若 `movie_tag_overrides` 缺 `tag_name` 列则 `ALTER TABLE` 补上，`user_version = 1`；
  - `ver < 2`：`CREATE INDEX IF NOT EXISTS idx_user_tag_overrides_tag ON movie_tag_overrides(tag_id, movie_id, action)`，`user_version = 2`；
  - 有推进时写回 `PRAGMA user_version=N`（`_migrate_schema` 中 `if ver != current_user_version` 判断写回）。
- **写事务与版本号**：所有多步写操作走 `UserCore._write_tx()`——在 `self._lock` 内 `BEGIN IMMEDIATE` → 提交 → **锁内把进程内 `_write_seq` 加 1**，异常 `ROLLBACK`；避免「先提交后加版本号」被并发读插入导致读到旧快照。`user_data_version()` 返回四元组 `(str(db_path), _write_seq, PRAGMA data_version, 文件是否存在)`：
  - 同进程写入 → `_write_seq` 变化；
  - 外部进程写同一个用户库 → SQLite `PRAGMA data_version` 变化（其他连接提交时递增）；
  - 用户库文件原本不存在、后来被创建/写入 → 第 4 个元素从 `False` 变 `True`，下次 `build_override_snapshot` 检测到文件存在立即读取（有专门测试 `test_user_db_created_after_warmup_is_reflected_on_existing_repo` 覆盖）。
  - 这个版本元组作为 `TagOverrideSnapshot` 缓存键的一部分，**保证用户修改后下一次查询立刻用新快照**，不需要重启服务。

### 4. 标签身份与 TOML 词表（SSOT）

#### 4.1 核心原则

1. **数据即配置**：面板结构、别名、跨类型概念全部定义在仓库随包分发的三个 TOML 文件中，不再写死在 Python 字面量里。`avbook/taxonomy.py` 在 import 时加载校验并用 `MappingProxyType` 包装为顶层只读。
2. **身份确定且与类别绑定**：`tag_id = 't{type}:{目标站标签 id}'`（`type` ∈ 0..4，如 `t0:23`、`t1:8`）。
   - **为什么带 `type` 前缀？** 因为目标站标签数值 ID 在不同类别含义不同（例如 `id=15` 在 type 0/1/2/3 可能是熟女/乳液/Cumshot/模特儿），裸数字 ID 跨类别无法全局唯一。
   - **本地无数字 ID 的回退**：对于没有原始数字 ID 的本地/维护标签，回退为 `t{type}:{规范名}`（例如某些类别下 LTX 补标的 `t3:LTX破解`）。
   - **解析工具函数**：`taxonomy.tag_id(t, s)` 只是拼 `f"t{int(t)}:{s}"`；`taxonomy.parse_tag_id(s)` 按 `^t(\d+):(.+)$` 规则拆成 `(int_type, 后缀字符串)`（注意拆出来的是冒号后的后缀，可能是数字字符串也可能是中文名）。
3. **构建期做重活，运行期做轻活**：别名归并、简繁归一、众数投票、空面板剔除、概念桥生成全部在 ETL 构建期完成并落库；运行期只查 `tag_id` 并生成 `EXISTS` / `NOT EXISTS` SQL，**不再在每次查询时做字符串同义展开**。

#### 4.2 `tags[].id` → `tag_id` 与 `tags.name` 命名规则

- **`tag_id`**：原始详情 JSON 的 `tags[].id` 存在时就是 `t{type}:{tags[].id}`；若同一片同一 `tag_id` 重复出现会去重。
- **`tags.name`（显示规范名）**：
  1. **面板规范名优先**：若该 `(type, 数字id)` 命中 `panels.toml` 当前类别的某个 `kind="tag"` 项（`value == id`），`tags.name` 取该项的 `tag` 字段（面板声明的规范名）。这能自动纠正爬虫未翻译或误译的 `tags[].name`（例如 `id=330` 原始名是「业余地面商品」，面板规范名是「素人作品」）。注意取的是 item 的 **`tag`**（用于匹配），页面按钮上渲染的文案是 item 的 **`label`**（可为繁体/英文）。
  2. **非面板项众数命名**：不在面板中的标签，对该 `(type, id)` 下所有原始 `tags[].name` 先用 `aliases.toml` 的 `canonical(type, name)` 归一，取出现次数最多的名字作为 `tags.name`（**票数并列时取字典序较小者**，保证可重现）。
- **`tag_aliases`**：把观测到的原始名 → `tag_id` 投票结果与 `aliases.toml` 映射写入，方便旧名称解析。

#### 4.3 三个 TOML 文件的真实格式（与旧设计稿示例不同，以此为准！）

##### `avbook/taxonomy/panels.toml`

使用 **`categories`** 和 **`items`**（都是复数键名）：

```toml
[type."0"]
name = "有碼"
path = "/tags"

[[type."0".categories]]
cid = 10
param = "c10"
label = "基本"
kind = "basic"

[[type."0".categories.items]]
value = "6"
label = "可播放"
filter = "playable"        # kind="basic" 必填：语义 filter key

[[type."0".categories.items]]
value = "1"
label = "含磁鏈"
filter = "magnets"

[[type."0".categories]]
cid = 1
param = "c1"
label = "主題"
kind = "tag"

[[type."0".categories.items]]
value = "23"
label = "淫亂真實"          # 面板按钮显示文案
tag = "淫乱真实"            # 规范匹配名（用于命名 tags.name 和匹配），必填

[[type."0".categories]]
cid = 11
param = "c11"
label = "年份"
kind = "year"
[[type."0".categories.items]]
value = "2026"
label = "2026"
# 另有 kind = "duration"，param = "c9"，items 的 value 为 lt-45 / 45-90 / 90-120 / gt-120
```

- `kind` 只能是 **`basic`、`year`、`duration`、`tag`** 四种。
- `kind = "basic"` 的 item 必须带 `filter` 字段，且必须在白名单 `BASIC_FILTER_KEYS` 内：
  `playable`、`cnsub_playable`、`magnets`、`cnsub`、`preview_images`、`preview_video`、`ltx_playable`、`single`。
  - 前 6 个映射 `BASIC_FILTER_SQL` 的影片标量条件（`magnets` 即 `m.magnets_count>0`）；
  - `ltx_playable` 和 `single` 属于 `BASIC_FILTER_CONCEPTS`，分别走 `LTX破解` 和 `单体作品` **概念桥标签**过滤。这就是为什么动漫页 `c10=1`（label 叫「可下載」但 `filter = "magnets"`）实际按含磁链筛选——**改 label 文案不影响筛选逻辑**。
- `year` / `duration` 的 item 只需 `value` 和 `label`；URL 解析时年份要求 `19xx`/`20xx`，时长用 `taxonomy.DURATION_MAP`（`lt-45→lt45`、`45-90→45_90`、`90-120→90_120`、`gt-120→gt120`）映射到 SQL 区间。

##### `avbook/taxonomy/aliases.toml`

```toml
[type."1".alias]
"美脚" = "美腳"
"パイパン" = "白虎"
"後入" = "背後插入"
```

- 结构是 `[type."<type值>".alias]` 字典（**注意也是嵌套在 `type` 下的 `alias` 表，不是顶层 `alias` 表**）。
- `canonical(t, raw_name)` 只做**一次映射查找**：`ALIASES.get(t, {}).get(raw_name, raw_name)`，未命中原样返回。
- **严禁别名链**：例如 `"A" = "B"` 且 `"B" = "C"` 是不允许的，`taxonomy.validate()` 会报「别名链」错误，必须直接写 `"A" = "C"`。也不允许指向自身（`"A" = "A"`）或空字符串。

##### `avbook/taxonomy/concepts.toml`

```toml
[concept."中出"]
3 = "中出し"
4 = "中出し"

[concept."美臀"]
1 = "漂亮屁股"
```

- 格式为 `[concept."<concept_id>"]` 表，键是类别数字字符串（`"0"`..`"4"`，tomllib 解析后 `taxonomy` 转为 int 键），值为**该类别下的规范名**。
- **只需列出跨类型规范名不同的情况**：`concept_of(t, name)` 若 `(t, name)` 没显式出现在 `concepts.toml` 映射里，就返回 `name` 本身（同名即同概念）。例如 `0="单体作品", 1="单体作品"` 同名不用写（写了也无妨），而欧美 type 2 的「美臀」如果规范名不同才需要在这里桥接。
- **注意同一个 `(type, name)` 不要被多个不同 `concept_id` 重复映射成不同概念**，否则 `_CONCEPT_OF` 字典后者覆盖前者，语义含糊（虽然 `validate()` 只查未知 type 和空名，维护时也应保持一一对应）。

#### 4.4 `taxonomy.validate()` 静态校验规则全清单

`tools/check_taxonomy.py` 第 `[1]` 步以及 `TaxonomyStaticTests` 调用，任何一条不通过都会进入错误列表（CI 失败）：

- 同类别内 `param` 不能重复；`kind` 必须是四种合法值之一；
- item 的 `value` 非空且同一 category 内不重复，`label` 非空白；
- `kind="tag"`：额外要求**同一 `type` 下 `value` 全局唯一**（即使分属不同 `param` 也不能撞数值 ID），且 `tag` 字段非空且**同一 `type` 下 `tag` 不重复**；
- `kind="basic"`：`filter` 必须在 `BASIC_FILTER_KEYS` 8 个语义键内；
- 别名：raw/canon 非空、`raw != canon`、无二级别名链；
- 概念：`concept_id` 非空、键 `t` 是合法 `0..4` 类别、name 非空。

### 5. `TagCatalog`：主库词表的运行期不可变快照

`avbook/tagcatalog.py` 的 `TagCatalog` 从当前主库只读连接一次性读出 `tags`、`panel_items`、`tag_aliases`、`concept_tags` 四张表，构建内存索引并用 `MappingProxyType` / `tuple` / `frozenset` 封装（外部不可修改）：

- `tag_id_to_name()`、`tag_counts()`：全量 `tag_id → name` 和基座 `tag_id → movie_count` 映射；
- `resolve_tag_id(mtype, name_or_tid)` **解析优先级（`ex` 和 `tag` 都走它）**：
  1. 若输入本身就是合法的 `tag_id` 且其 `type` 等于当前 `mtype`（`self._id_to_type.get(raw) == t_int`），**直接返回它**——这就是 `ex=t0:45` 能被原生解析的原因；
  2. 用 `taxonomy.canonical(mtype, raw)` 做单次别名归一，在 `(type, 名称)` 索引 `_by_key` 里查（`_by_key` 构建时同名多 id 取 **`movie_count` 最大、并列取 `tag_id` 字典序小**者；随后面板规范名会覆盖指向该面板项的 `tag_id`）；
  3. 还找不到则依次查 `tag_aliases`：先看 `(t_int, raw)`，再看 `(t_int, canon)`；
  4. 都没有返回 `None`（上层静默忽略该排除项/标签项；对 `tag=` 解析不到结果时查询层短路返回空列表，不会退化成全库查询）。
- `resolve_panel_value(t, param, value)` / `panel_value_tag(t, value)` / `panel0_value_tag(value)`：分别按 `(type, param, value)` 精确面板项、`(type, value)` 面板值、以及回退 panel 0 的 `value` 解析。
- **缓存与刷新**：由 `CatalogRepo` 实例持有缓存，键包含主库文件 stamp `(路径, mtime_ns, size)`（`db/connection.py:db_cache_key_for`）。主库被原子替换或更新大小/mtime 改变时，下一次 `repo.catalog()` 自动重新构建快照，不会把旧库词表套在新库上；加载失败直接抛异常，**绝不伪造空词表顶替**（保护后续规范化不误删用户覆盖）。
- `view_lookup_tables()`：导出 `PanelLookup` 所需的 5 个纯查表 dict（供 `ViewContext` 使用，视图层零函数回调）。

### 6. 用户标签覆盖与有效标签原理（不 ATTACH 的正确实现）

#### 6.1 有效标签公式与快照数据结构

对影片 `m`：

$$\text{Eff}(m) = (\text{Base}(m) - \text{Remove}(m)) \cup \text{Add}(m)$$

- 主库 `movie_tags` 存的就是 $\text{Base}(m)$；用户库 `movie_tag_overrides` 因主键 `(movie_id, tag_id)` 保证同一片同一 `tag_id` 只有一行、`action` 非 `'add'` 即 `'remove'`（保存时同一事务内对该影片先删后插，保证同标签唯一动作）。
- `TagOverrideSnapshot`（frozen dataclass）预先把所有用户覆盖记录解析为当前主库合法 `tag_id`（通过 `resolve_override_tid`），构建四张只读映射：
  - `by_movie_add[movie_id] -> frozenset[tag_id]`、`by_movie_remove[movie_id] -> frozenset[tag_id]`（按片查，供详情页内存差并）；
  - `by_tag_add[tag_id] -> frozenset[movie_id]`、`by_tag_remove[tag_id] -> frozenset[movie_id]`（按标签反查，供 SQL 生成）。
- 加载细节（`build_override_snapshot`）：
  - 若用户库文件不存在（`user_data_version()[3]` 为 `False`）直接当空覆盖，且**不触发隐式建库文件**；
  - 影片的 `type` 通过主库 `SELECT id, type FROM movies WHERE id IN (...)` 每批 **500** 个 ID 预取；
  - 无法在当前主库解析的覆盖记录**本次快照跳过不生效，但用户库原记录保留不动**（以后换回含该标签的主库时又会自动生效）；
  - 快照缓存版本为 `(id(catalog), user_data_version())`：主库词表快照换了（`id(catalog)` 变）或用户库版本变了，都会重建新快照。

#### 6.2 SQL 生成：纯主库单表参数绑定（绝不 ATTACH）

`tags_overlay.py` 的三个函数生成纯主库 SQL：

- **包含条件** `tag_include_sql(ids, ov)`（语义为「有效标签与 `ids` 至少有一个交集」，组内 OR）：
  ```sql
  EXISTS (
      SELECT 1 FROM movie_tags mt
      WHERE mt.movie_id = m.id AND mt.tag_id IN (?, ...)
        AND (mt.movie_id, mt.tag_id) NOT IN (VALUES (?,?), (?,?) ...)  -- 仅在有相关 remove 时拼接
  )
  OR m.id IN (?, ...)                                                 -- 仅在有相关 add 时拼接
  ```
  数学含义正好是 $(\text{Base} \setminus \text{Remove}) \cup \text{Add}$ 与组集合有交集。`NOT IN` 列表里的 `movie_id` 来自内存快照 `by_tag_remove`，`m.id IN (...)` 列表来自 `by_tag_add`——**把内存中属于该标签的用户增删影片 ID 内联为绑定参数**，主库 SQL 只查 `movie_tags` 单表，完全不 `ATTACH` 用户库。
- **排除条件** `tag_exclude_sql(ids, ov)`：就是包含条件的精确逻辑非 `NOT ( ... )`（当包含集合为空时退化为常量 `(1)`，排除条件 `(1)` 恒真）。因为 `ex_tag_ids` 逐个标签调用 `tag_exclude_sql` 并各自 AND 拼接，多个排除标签之间是「每个都不能有」的 AND NOT。
- **多组交集** `tag_intersect_subquery(tag_groups, ov)`：为稀疏标签组合生成 `SELECT movie_id FROM (SELECT DISTINCT movie_id FROM (... UNION ...)) INTERSECT ...` 子查询（`build_where` 用 `id IN (<子查询>)` 引用）。

`db/filters.py:build_where` 把每个包含组（来自 `c_params` 解析出的 `tag_id`、或 `tag` 解析出的 `tag_id`）放进 `tag_groups`，每组生成一个包含子句；`ex_tag_ids` 放进 `exclude_groups` / `exclude_ids` 用 `tag_exclude_sql` 拼接排除子句。有专门测试 `test_no_attach_and_sql_python_equivalence` 校验「SQL 查出的结果」与「Python 集合公式 `(Base - Remove) | Add` 算出的结果」完全一致，并检查运行期 SQL 中不含 `ATTACH` / `udb.`。

#### 6.3 单条覆盖解析规则 `resolve_override_tid(tid, nm, mtype, catalog)`

用户库一条记录怎么对应到新主库 `tag_id`（规则按优先级从高到低）：

1. **当前 `tag_id` 有效且类别匹配**：默认采信它；**但如果 `tag_name` 按名字查到了本类别另一个现存标签**（例如源站重建后数字 ID 被复用给别的标签），**优先改按 `tag_name` 指向的新 `tag_id`**（防覆盖贴错标签）。
2. **`t{纯数字}:{纯数字}` 格式但 `tag_id` 已不存在**：视为源站数字 ID 已删除，返回 `None` **不做名字猜测**（防止误贴到同名片上）。
3. **按名称解析**：先用保存的 `tag_name` 经 `catalog.name_lookup_tid(nm, mtype)` 查；查不到再尝试从 `tag_id` 自身用 `taxonomy.parse_tag_id` 拆出后半段当名字查（限同类别）；仍查不到且 `mtype` 有效时，把 `tid` 当旧版「纯数字面板值」按 `catalog.panel_value_tag(t_int, tid)` 兜底解析。
4. 找到的目标 `tag_id` 若 `type` 与影片类别 `mtype` 不一致，返回 `None`（跨类别防串号）。

#### 6.4 启动时的非破坏式规范化 `normalize_user_overrides`

每次服务启动（`server.main` 调 `app.normalize_user_overrides()`）执行：

1. 主库词表 `catalog.tag_id_to_name()` **为空直接返回 0 跳过**（`app.py` 外层读取主库异常也打日志返回 0）——绝不在词表损坏/空库时批量重写用户数据；
2. 遍历用户库所有覆盖，按影片分组：
   - 影片已不在当前主库（`mid not in movie_types`）：**整组跳过原样保留**；
   - 每行算出目标 `target`：解析不了（`None`）或已是规范 `tag_id` 的放入保留集；能映射到新 `tag_id` 的放入映射集；
   - 合并顺序 `direct_rows + kept_rows + mapped_rows` 后按目标 `tag_id` 字典序去重（保留先出现的动作），比较新旧 `(tag_id, action)` 指纹，只有指纹真的变了才列入待改写；
3. 有待改写记录时：先调 **`user_store.backup(keep=5)`** 用 SQLite 在线备份 API 备份到 `<用户库目录>/backups/`（仅保留最近 5 份），再在**单事务**里批量重写这些影片的覆盖行；
4. **永不删无法解析的记录**——即使某条历史记录在新主库里永远解析不出来，它也留在用户库里原样不动（有专门测试 `test_partial_unresolvable_rows_are_preserved_and_backup_created`、`test_broken_vocab_never_deletes_user_overrides` 保证）。

### 7. 面板、详情页与演员页展示时的标签规则

- **列表筛选面板渲染**（`views/components.py:_tags_panel`）：分组与显示顺序读 TOML `taxonomy.panel(t_int)["categories"]`（按钮文案用 TOML item 的 `label`），`kind="tag"` 的每个 item 通过 `ctx.panel_tid(t_int, val)`（背后是主库 `panel_items` 的 `PanelLookup.tid_by_value` 映射）解析 `tag_id`：**解析不到、`tag_id` 不在主库 `tag_id_to_name` 中、或同一 `tag_id` 本面板已显示过（`seen_tids` 去重）就跳过不显示**。因为 ETL 写入 `panel_items` 时已保证只收存在且 `movie_count>0` 的项，视图靠这一步查表即可精确隐藏空项（单测 `test_tags_panel_shows_only_existing_tags` 验证）。`basic`/`year`/`duration` 项不做标签存在性过滤；`cid==10`（基本）或当前有选中项的分组默认展开，其余折叠。只有 `kind="tag"` 项渲染 `⊘` 排除按钮；`tag_id` 在 `spec.ex_tag_ids` 中时渲染红色删除线与取消排除链接。
- **详情页标签胶囊链接**（`views/links.py:tag_href`）：优先在当前影片类别 `mtype` 的面板里查该 `tag_id` 对应的 `(param, value)`，查到输出 `/tags/...?cN=value`；查不到输出 `/tags/...?tag=<quote(名称)>`。**不会跳到别的类别面板**。
- **详情页标签编辑弹窗**：候选项来自 `repo.detail_tag_categories(movie.type, 当前有效 tag_ids, 基座 base_tag_ids)`（本类别面板项 + 本片已有标签），顶部另由 `tag_svc.resolve_favorite_tags` 生成「我喜欢的标签」快捷分组（仅当前类别）；勾选即自动保存，前端按单标签净差异提交 `add` / `remove` 的 `tag_id` 列表给 `apply_movie_tag_overrides(mid, add_ids, remove_ids, base_ids, tag_names)`：已在基座里且没被移除的不用写 `add`，不在基座里也不需 `remove` 的省略——只把与基座的**净差异**存进用户库，简洁且便于跨主库复用。保存接口返回 `stored_in: "user_db"`（主库从未被写）。
- **演员页标签芯片与计数**：`db/actors.py` 的 `actor_label_counts(aid, mtype)` 统计该演员在指定类别 `mtype` 下的作品按当前类别标签分布的数量，并**用同一个 `TagOverrideSnapshot` 修正基座聚合结果**（把用户 remove 掉的减掉、把用户 add 进来的按概念桥对应到当前类别 tag_id 加上）；跨类别演员切换 `type` 时按 `concept_tags` 找到对应类别 `tag_id` 归并计数。这就是为什么本地演员页标签计数与目标站演员页缓存聚合会有差异（本地忠实按详情页标签汇总，详见[使用与运维](使用与运维.md#4-演员页标签计数与目标站不一致统计口径说明)）。

---

## 第二部分：数据构建与 ETL

面向数据维护者：如何把上游爬虫抓下来的原始库转换成展示站使用的 schema v3 主库（`data/javdb.db`），以及如何增量更新、调整标签分类、补 LTX 标签、预缓存图片和自检词表。

> **一句话记住边界**：ETL 和 `tools/add_ltx_tag.py` 是**唯一直接写主库**的维护入口；展示站 HTTP 服务运行期间对主库严格只读。用户个人修改（标签增删等）**从不写入主库**，只存用户库 `javdb_user.db`。

### 1. 整体流程与两阶段设计

```mermaid
flowchart LR
    A["上游爬虫主库<br/>src: javdb.db"] -->|"离线只读 ATTACH<br/>mode=ro"| B["阶段一：解析 parse<br/>parse.py"]
    T["标签词表 TOML<br/>taxonomy/*.toml"] --> M["阶段二：物化 materialize<br/>materialize.py"]
    B --> P["javdb_parsed.db<br/>核心表 + 核心索引"]
    B --> R["javdb_parsed.db.tags<br/>raw_tags 原始标签旁路库"]
    P --> M
    R --> M
    M --> F["词表收尾 finalize.py<br/>tags/aliases/panel/concepts<br/>+ 用户覆盖可解析性校验<br/>+ meta 写入"]
    F --> V["ANALYZE / optimize<br/>integrity_check"]
    V -->|".building 原子替换"| D["展示主库 data/javdb.db<br/>纯净基座标签"]
    D --> L["LTX 后处理钩子（默认开启）<br/>ltx.py 直接补写基座 movie_tags"]
    U["用户库 javdb_user.db<br/>只读校验，不写入主库"] -.-> F
```

为什么要拆成两个阶段？

- **阶段一（解析 `parse_source`）很重**：要解压数百万条 zlib 压缩的详情 JSON（`detail_z`）和磁力 JSON（`raw_z`），做字段抽取、预览图 URL 压缩、磁力汇总，且**完全不依赖 `taxonomy/*.toml`**。
- **阶段二（物化 `materialize_from_parsed`）很快**：复制 parsed 核心库，直接读旁路库 `raw_tags` 里的原始 `[id, name]` 标签对，结合当前 `taxonomy` 生成 6 张标签相关表（`tags` / `tag_aliases` / `movie_tags` / `panel_items` / `concepts` / `concept_tags`）与标签索引。
- 因此：**只改了面板/别名/概念 TOML 时，跑 `--from-parsed` 几分钟甚至几十秒即可**，不需要重新解压全部详情 JSON；同时 `--parse-only` 也可以只提前刷新 parsed 产物而不动线上正在用的主库。

### 2. 上游爬虫源库契约

源库由配套爬虫项目生成（**不在本仓库内**）。构建脚本全程以 `mode=ro` **离线只读 `ATTACH`** 源库（代码内均有「离线构建专用」注释），绝不修改爬虫库。

#### 2.1 必需的表

解析与增量构建都会检查以下三张表是否存在，缺任意一张直接报错退出（`源库缺少表 xxx，不是爬虫主库？`）：

- `movies`
- `movie_raw`
- `magnets`

可选表：

- **`web_ed2k`**（历史网页抓取的 ED2K）：**仅当影片没有任何 app 磁力时**才导入（`WHERE NOT EXISTS (SELECT 1 FROM main.magnets m WHERE m.movie_id = w.movie_id)`），标为 `source='web'`、`type='ed2k'`。表不存在时打印 `(无 web_ed2k 表)` 并跳过。

#### 2.2 源表读取的列与规则

| 源表 | 读取的列 | 用途与兜底规则 |
|---|---|---|
| `movies`（别名 `m`） | `id, number, number_letter, title, origin_title, summary, cover_url, thumb_url, duration, release_date, score, type, want_watch_count, watched_count, reviews_count, comments_count, magnets_count, has_cnsub, has_preview_video, has_preview_images, can_play, play_subtitle, maker_id, maker_name, publisher_id, publisher_name, series_id, series_name, director_id, director_name, preview_video_url` + 时间戳 `preview_video_fetched_at, detail_fetched_at, magnets_fetched_at, list_seen_at` | 标量字段来源；`maker_name`/`publisher_name`/`series_name`/`director_name` 写入 `entities` 字典表（主表只存 ID）；`updated_at` 取 `detail_fetched_at` 等抓取时间戳合成 |
| `movie_raw`（别名 `mr`） | `movie_id`、`detail_z`（zlib 压缩的详情 JSON） | `LEFT JOIN`：当 `detail_z` 可正常解压解析为 JSON 对象时，用详情里的丰富结构（标签、演员、预览图、播放源、相关影片、摘要、评分等）补充/覆盖；`detail_z` 为 NULL 或解析失败时保留源 `movies` 标量列并计入 `missing_detail` / `bad_json` 统计 |
| `magnets`（别名 `g`） | `movie_id, seq, name, hash, size, cnsub, hd, files_count, created_at`；若存在 `raw_z` 列则一并读取解压 | 导入 `source='app'`、`type='magnet'`。有 `raw_z` 时从 JSON 提取精确名称/大小/标签/哈希等字段，无 `raw_z` 或解码失败时用现有列兜底 |

**磁力清洗与 `magnets_latest_at` 回填**：

- `magnets` 表统一存 `magnet` 与 `ed2k`：导入时会执行清洗（`_scrub_magnet_urls`）——把 **`pikpak_url` 一律置空**，把 **`type <> 'ed2k'`（即 magnet）行的 `url` 一律置空**（展示端按 `hash` 派生 `magnet:?xt=urn:btih:...`），ED2K 保留真实 `url`。
- `movies.magnets_latest_at` 由该影片全部 `magnets` 行（含 magnet 与 ed2k）的 `MAX(NULLIF(TRIM(created_at), ''))` 计算回填（`YYYY-MM-DD`，无磁力为 `NULL`），用于「磁力更新」排序。
- `movies.magnets_count` 不信任源库 `movies.magnets_count`，导入后按 `magnets` 表实际行数（magnet+ed2k 全部行）重算（`_backfill_magnets_counts`）：源库计数为 0 但有磁力行（磁力后到、源库电影表未同步）→ 改为实际行数；源库计数 > 0 但 `magnets` 无行或行数不等 → 改为实际行数（无行归 0，不再被「含磁链」筛出、不再显示错误磁力数）。全量解析、物化旧 parsed 库、增量（每次全表兜底重算）三处都会执行。

#### 2.3 明确不进入展示主库的内容

- 爬虫调度与抓取状态（如 `sources`、`fetch_log`、`related_seed` 等表，时间戳仅用于内部 `updated_at` 计算）；
- 大体积原始 JSON（`detail_z`、`list_json`、`raw_z`）——除非显式传 `--keep-raw` 另存一份独立 raw 备份库；
- 用户个人覆盖——用户覆盖只留在用户库 `movie_tag_overrides`（见第 6 节）。

### 3. `tools/build_site_db.py`：四种构建模式

#### 3.1 命令参数全表

`tools/build_site_db.py` 是薄 CLI，核心编排在 `avbook/etl/pipeline.py:build_site_db()`。

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--src` | 环境变量 `JAVDB_CRAWLER_DB` > `<项目根>/data/javdb_crawler.db` | 上游爬虫源库路径 |
| `--dst` | 环境变量 `JAVDB_SITE_DB` > `<项目根>/data/javdb.db` | 输出展示主库路径 |
| `--parsed-db` | `<dst 所在目录>/javdb_parsed.db` | parsed 主产物路径；旁路库自动为 `<parsed_db>.tags` |
| `--from-parsed` | 关 | 跳过解析阶段，直接用现有 parsed 产物重跑物化（改 taxonomy 后用） |
| `--parse-only` | 关 | 只跑解析阶段更新 `javdb_parsed.db` 与 `.tags`，**不动 `--dst` 目标主库** |
| `--incremental` | 关 | 基于现有 `--dst` 工作副本只重解析变化/删除影片 |
| `--keep-raw PATH` | 不输出 | 额外把源库原始 `detail_z/list_json` 和 `magnets.raw_z` 复制到指定独立 raw 库（原子替换） |
| `--user-db PATH` | 环境变量 `JAVDB_SITE_USER_DB` > `<dst 同目录>/javdb_user.db` | 仅用于构建期**只读**校验用户标签覆盖的可解析性 |
| `--no-user-db` | 关 | 构建时完全不读用户库校验覆盖（等价代码内 `user_db=""`） |
| `--vacuum` | 关（跳过） | 构建完成后执行 `VACUUM`（新库无碎片，默认跳过省时间；增量删片多时可考虑开启） |
| `--no-ltx-tag` | 关（默认自动补标） | 关闭构建完成后的自动 LTX 基座补标钩子 |

**互斥规则**：`--from-parsed`、`--parse-only`、`--incremental` 三个模式**最多只能传一个**，否则 argparse 报错退出（退出码 2）。不带这三者即为默认的**完整全量构建**。

#### 3.2 四种模式对比与适用场景

| 模式 | 做什么 | 前置条件 | 完成后自动补 LTX 吗 | 典型场景 |
|---|---|---|---|---|
| 默认全量（不带模式开关） | `parse` 全量解析源库 → `materialize` 生成标签表 → 原子替换 `dst` | `--src` 必须存在且含三张必需表 | **是** | 首次建库、原始解析规则改动、源库大改版、主库损坏修复 |
| `--parse-only` | 只更新 `javdb_parsed.db` 和 `.tags` 旁路库（同样走 `.building` + `integrity_check` + `os.replace`） | `--src` 存在 | 否（不动主库） | 先把源库解析产物刷新好，稍后或低谷期再物化 |
| `--from-parsed` | 用已有 `javdb_parsed.db` + `.tags` 重跑物化 → 原子替换 `dst` | parsed 与旁路库存在且 `meta.raw_tags_built_at` 配对一致；taxonomy 无需不变（本来就是为了改 taxonomy 用） | **是** | 改了 `panels.toml` / `aliases.toml` / `concepts.toml`、调整词表映射 |
| `--incremental` | 把 `dst` 复制为 `dst.building`，只重解析源库中变化的影片（含磁力表差异影片），删除已消失的影片，重算标签计数与词表收尾 | `dst` 已存在且 `meta.schema_version='3'`；**`meta.taxonomy_digest` 必须与当前 TOML 摘要完全一致** | 仅当本次有变化（非 `unchanged`）时执行 | 爬虫日常增量抓了新片/重抓了磁力后同步到展示库 |

#### 3.3 增量模式的判定逻辑（`etl/incremental.py`）

增量非常透明，核心是两张临时表 `temp.changed` 和 `temp.deleted`：

1. **前置硬校验**：
   - 目标库 `meta.schema_version` 必须等于 `'3'`（否则退出提示无法增量）；
   - 当前 taxonomy 三个 TOML 计算的摘要 `_taxonomy_digest()` 必须与目标库 `meta.taxonomy_digest` 相等（否则退出并明确提示改用 `--from-parsed` 或全量，**不会带着错误词表硬跑**）。
2. **兼容修补**：若旧目标库缺 `magnets_latest_at` 列或对应索引则先补齐并整表回填（这种情况下即使无影片变化也会继续完成构建）；若磁力表还有残留的 `pikpak_url` 或非 ed2k 的 `url` 也会触发清洗重写。
3. **变化影片（`changed`）**：源库 `src.movies s` 左连目标库 `main.movies m`，满足 `m.id IS NULL`（新片）或源库四时间戳最大值 `MAX(COALESCE(detail_fetched_at,0), COALESCE(magnets_fetched_at,0), COALESCE(list_seen_at,0), COALESCE(preview_video_fetched_at,0))`（全 0 视为 NULL）与目标 `m.updated_at` 不相等（`IS NOT`）的影片。
4. **磁力表差异（`_mark_changed_magnets`）**：每次增量都会按 `movie_id` 聚合比对源库磁力表（`src.magnets`，以及无 app 磁力的影片的 `src.web_ed2k`）与目标 `main.magnets` 的指纹（行数、最新 `created_at`、`hash`/`name` 长度和、`size` 和），把不一致或目标多出/源库已删的影片（仅限 `src.movies` 仍存在的）并入 `temp.changed`。这样即使爬虫只往磁力表加/删行、没有更新 `src.movies` 的时间戳或 `magnets_count`，也能被增量带入，重导磁力并回填 `magnets_latest_at` 与 `magnets_count`（按实际行数重算）。增量在写入阶段还会全表兜底重算 `magnets_count`，旧库中「标有磁力但无行」或计数不符的影片会在一次增量后自动修正。真实主库 265 万磁力行按片聚合耗时约 1 秒，全表计数重算约 2 秒。
5. **删除影片（`deleted`）**：目标库有、但源库 `src.movies` 里已不存在的 `id`。删除时会清理对应的 `movies` 及关联子表行，并重建词表收尾。
6. **无变化短路**：若 `changed=0`、`deleted=0` 且无需补列/清洗、也无需重算磁力计数（`magnets_count` 与 `magnets` 实际行数一致），直接删除临时工作副本并返回 `unchanged=True`，**不重写目标文件，也不跑 LTX 钩子**（目标库 mtime 不变，在线展示站缓存不受影响）。

#### 3.4 原子替换与失败安全

- 解析阶段：先写 `javdb_parsed.db.building` 和 `javdb_parsed.db.tags.building`，分别执行 `ANALYZE`、`PRAGMA optimize`、`PRAGMA integrity_check`（非 `ok` 直接 `SystemExit`），全部通过后 `os.replace` 正式替换 parsed 产物。
- 物化与增量：都在 **`dst.building`** 工作副本上完成全部 DDL/DML、标签收尾、`ANALYZE`、`PRAGMA optimize` 和 `PRAGMA integrity_check`，通过后才执行 `os.replace(tmp, dst)`。
- 写库速度优化：构建工作副本期间使用 `PRAGMA journal_mode=OFF`、`synchronous=OFF`、大页缓存与内存临时表；源库连接严格 `mode=ro`。
- **Windows 文件占用问题**：如果展示站正在运行并打开着 `dst`，`os.replace` 替换 `data/javdb.db` 可能抛 `PermissionError`。`build_site_db.py` 文件头明确提示：**请先停止展示站服务，或先用 `--dst` 输出到新文件验证后再手动替换**。物化异常失败时不会破坏旧目标库。

#### 3.5 标准日常更新操作手册

场景：爬虫跑完一轮抓取，要把新片更新到 `data/javdb.db`。

```bash
# 1) 若改过 avbook/taxonomy/*.toml，必须先跑自检（见第 8 节）
.venv\Scripts\python.exe tools\check_taxonomy.py

# 2) 建议先输出到新文件或先停展示站，避免 Windows 文件占用（推荐显式 --src）
# 方式 A：未改 taxonomy，走增量
.venv\Scripts\python.exe tools\build_site_db.py \
  --src "D:\path\to\javdb_fetcher\output\javdb.db" \
  --dst "D:\pathto\avbook\data\javdb.db" --incremental

# 方式 B：改过 taxonomy（未改解析逻辑），走 --from-parsed（若 parsed 也是旧解析规则需先全量/parse-only）
.venv\Scripts\python.exe tools\build_site_db.py \
  --src "D:\path\to\javdb_fetcher\output\javdb.db" \
  --dst "D:\pathto\avbook\data\javdb.db" --from-parsed
```

在 macOS / Linux 上把路径斜杠与续行符 `\` 换成对应 shell 语法即可。

**替换后重启**：`data/javdb.db` 内容更新后，词表快照 `TagCatalog` 会按文件大小和 mtime 变化自动重载，但推荐重启一次 `启动.bat` 以确保所有缓存干净（同时用户覆盖自动在新基座上叠加生效，无需重放）。

### 4. `tools/sync_db.py`：便捷同步脚本

`sync_db.py` 是面向「把爬虫库同步过来」习惯的封装脚本：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--mode` | `slim` | `slim` = 调用 `pipeline.build_site_db(...)` 走全量两阶段构建展示库；`full` = 用 SQLite `backup` API 全量备份原始爬虫库 |
| `--src` | 环境变量 `JAVDB_CRAWLER_DB` > `<项目根>/data/javdb_crawler.db` | 源库 |
| `--dst` | 环境变量 `JAVDB_SITE_DB` 或默认路径：`slim` 为 `data/javdb.db`，`full` 为 `data/javdb_full.db` | 目标库 |
| `--user-db` / `--no-user-db` | 同 `build_site_db.py` | 仅 `slim` 模式生效 |

**重点注意 `--mode full`**：

- `full` 用 `s.backup(d)` 复制爬虫库的原始 schema（写到 `*.syncing` 临时文件后 `os.replace`），只用于**原始库备份**，生成的 `data/javdb_full.db` **不能直接给展示站当 `javdb.db` 用**（表结构不是展示 schema v3）。
- `full` 模式若目标文件被占用导致 `os.replace` 失败，会提示备份文件留在 `<dst>.syncing` 并让你停服后手动替换。
- 想让展示站用上最新数据，用默认 `--mode slim`（注意它目前内部调用的是全量 `build_site_db` 而非 `--incremental`；想要快速增量请直接用上一节的 `tools/build_site_db.py --incremental`）。

### 5. `tools/init_db.py`：创建空展示库

```bash
.venv\Scripts\python.exe tools\init_db.py                      # 在 data/javdb.db 不存在时创建空库
.venv\Scripts\python.exe tools\init_db.py --dst /tmp/test.db   # 指定路径
.venv\Scripts\python.exe tools\init_db.py --force              # 已存在时删除重建（危险！）
```

- DDL 直接来自 `avbook/schema.sql`（表结构为完整 schema v3，21 个非主键普通索引、`meta` 齐全；旧库在增量/物化构建时按 `COMPAT_INDEX_SQL` 幂等补建 `idx_movies_number_letter_nc`）。
- 目标文件已存在且未加 `--force` 时打印提示并返回退出码 **`2`**（不会误覆盖现有数据）；加 `--force` 会先 `unlink` 删除旧文件再建空库。
- 空库 `meta` 会写入 `source='empty'`，且当前脚本把 `meta.schema_version` 写成 `'1'`（表本身仍是 schema v3 结构；`--incremental` 校验 `schema_version='3'` 会拒绝以这种空库为基准做增量，空库本来也没数据，直接跑正式构建即可）。

### 6. 标签覆盖在构建期的处理（「可解析性校验」而非「重放」）

这是 v3 架构的关键设计，不要和早期方案稿混淆：

- **主库 `movie_tags` 只存纯净基座标签**（源站原始标签 + 默认开启的 LTX 补标），**绝不把用户库 `movie_tag_overrides` 写进主库**。
- `--user-db` 传给构建的唯一作用是 `validate_user_tag_overrides(...)`：
  - 读取用户库里的覆盖记录，按每批 **500 个** `tag_id` 批量预取影片 `type`（避免逐行查询）；
  - 结合当前 `tags`、`tag_aliases` 与名称索引检查这些历史覆盖的 `tag_id` / `tag_name` 在新基座词表中能否解析到合法标签，统计 `tag_overrides_resolvable`（可解析条数）与 `tag_overrides_skipped`（跳过条数）写入 `meta`；
  - **主库里的覆盖效果为零改动**。运行期真正生效靠 `TagOverrideSnapshot` 在查询时实时叠加（详见[数据与ETL](数据与ETL.md)）。
- 好处：重建或替换主库后，用户标签增删**天然继续生效**，不会出现「重放覆盖把 `add`/`remove` 烧死进基座，之后重置标签也回不去原始状态」的问题。

### 7. LTX 基座补标（构建钩子与 `tools/add_ltx_tag.py`）

LTX 有**两条完全不同的链路**，务必分清：

1. **基座补标（写主库 `movie_tags`）**：由 `avbook/etl/ltx.py:apply_ltx_tag` 实现。全量 / `--from-parsed` / 有变化的 `--incremental` 默认会自动执行（可用 `--no-ltx-tag` 关闭）。因为它直接写的是主库基座，**每次重新全量构建主库后需要重新执行一次**（构建钩子默认自动做了这件事）。若关闭钩子或手动对旧库补标，可单独运行：
   ```bash
   # 默认只预览，绝不写库
   .venv\Scripts\python.exe tools\add_ltx_tag.py --db data/javdb.db

   # 确认预览数字后实际写入（会先建 .building 外的单事务 BEGIN IMMEDIATE 写入）
   .venv\Scripts\python.exe tools\add_ltx_tag.py --db data/javdb.db --apply

   # 限定日期与试点数量
   .venv\Scripts\python.exe tools\add_ltx_tag.py --db data/javdb.db --since 2026-06-01 --limit 500 --apply
   ```
   参数说明：
   - `--since`：`magnets.created_at` **严格大于**（`>`）该日期（`YYYY-MM-DD`），留空默认 `2026-01-01`（常量 `LTX_MAGNET_SINCE`）。注意与 `/ltx` 网页参数不同：网页参数非法会静默回退默认，而 CLI `--since` 非法会报参数错误并返回退出码 **2**。
   - `--limit`：只处理候选列表前 N 部（默认 0 = 全部）。
   - 候选条件与 `/ltx` 页一致：存在 `created_at > since` 且 `name` 含 `LTX`（LIKE 转义通配符、ASCII 大小写不敏感）的磁力，且影片**有效标签**不含 `LTX破解`（候选筛选时会只读参考同目录 `javdb_user.db` 的覆盖快照，但**绝不修改用户库**）。
   - 写入内容（单事务）：给候选影片 `INSERT OR IGNORE INTO movie_tags` 补上目标 `tag_id`（`resolve_tag_id(mtype, "LTX破解")` 或回退 `taxonomy.tag_id`），若该 `tag_id` 不在 `tags` 表中则自动补建词表行，并重新计算对应 `tags.movie_count`。
   - 写库后运行中的展示站进程会根据主库文件大小/mtime 变化自动刷新词表（但注意：如果补标后需要 `tag_aliases`/`panel_items` 同步新词，完整物化流程更彻底；`--apply` 主要补 `movie_tags` 和 `tags.movie_count`）。
2. **用户库覆盖加标签（写用户库）**：用户在详情页手动加 `LTX破解` 标签，只写 `movie_tag_overrides`。立即生效、从 `/ltx` 候选中消失，但不改主库基座。

### 8. 词表自检 `tools/check_taxonomy.py`

```bash
# 默认检查 <项目根>/data/javdb.db，静态 + 库内检查（若主库存在且具备标签表）
.venv\Scripts\python.exe tools\check_taxonomy.py

# 指定库、每类多显示一些未覆盖高频标签、严格模式（被丢弃面板项也算失败）
.venv\Scripts\python.exe tools\check_taxonomy.py --db data/javdb.db --top 20 --strict
```

输出 5 组内容与退出码规则：

| 分组 | 检查内容 | 是否影响退出码 |
|---|---|---|
| `[1] taxonomy 静态校验` | `taxonomy.validate()`：同 `(type, param)` 参数重复、同 type `value` 重复或 `tag` 重复、别名指向自身/空值/别名链、概念引用不存在 type 或空名 | **是**（有 1 个就退出码 1） |
| `[2] panel_items 完整性` | 指向不存在的 `tag_id`、`panel_items.type` 与 `tags.type` 不一致、`tag_id != t{type}:{value}`、面板声明但库中被丢弃的项（库中无该标签或 0 部影片） | 前三项属 **hard** 影响退出码；「被丢弃项」属 **soft**，仅 `--strict` 时影响退出码 |
| `[3] 别名与概念引用` | `tag_aliases` / `concept_tags` 指向不存在的 `tag_id` | **是**（hard） |
| `[4] 零影片计数` | `tags.movie_count <= 0` 的标签、`panel_items` 指向 0 部影片的标签 | 否（`panel_items` 零项计入 soft，供 `--strict` 用） |
| `[5] 未覆盖高频标签` | 各类别不在 `panel_items` 中的标签按 `movie_count` 取前 N（提示可能漏配别名或简繁变体） | 否（仅供参考，需要人工判断是否补 `aliases.toml`） |

- **跳过条件**：主库文件不存在，或缺少 `tags`/`tag_aliases`/`panel_items`/`concepts`/`concept_tags`/`movie_tags` 六张表时，只做 `[1]` 静态检查并跳过库内检查。
- **空库现象**：对 `init_db.py` 创建的空库跑自检，因为库内一张面板项都没有，「面板声明但构建期被丢弃的项」会显示全部声明项数量——非 `--strict` 下退出码仍是 **0**，属正常现象。
- `check_taxonomy.py` 本身已加入 CI（`.github/workflows/ci.yml` 用夹具/默认路径跑非 strict 检查）。

### 9. 图片预缓存 `tools/cache_list_images.py`

提前把某个列表页（翻到最后）下所有影片详情页用到的图片（封面、预览图、演员头像、相关推荐缩略图）拉下来解码存到磁盘缓存，之后浏览秒开。

```bash
# 1. 先 dry-run 统计要下载多少张（不下载）
.venv\Scripts\python.exe tools\cache_list_images.py "http://127.0.0.1:8765/tags?c7=390&page=1" --dry-run

# 2. 正式缓存（默认 SQL 模式直接查主库，不需要 8765 服务在线！）
.venv\Scripts\python.exe tools\cache_list_images.py "http://127.0.0.1:8765/tags?c7=390&page=1" --workers 6

# 3. 特殊列表（如自定义清单 /lists/1）用 --http 模式从运行中的站点抓 HTML 翻页
.venv\Scripts\python.exe tools\cache_list_images.py "http://127.0.0.1:8765/lists/1" --http
```

| 参数 | 默认值 | 说明 |
|---|---|---|
| `url`（位置参数） | 必填 | 列表页起始 URL（必须 `http(s)://`）。**URL 里的域名端口仅作起始来源标识；SQL 模式不请求该地址**，而是解析它的 path + query |
| `--db` | `<数据根>/javdb.db`（受 `JAVDB_SITE_DATA` 影响） | 展示主库路径（只读） |
| `--cache-dir` | `<数据根>/site_cache/img` | 图片缓存输出目录，需与服务实际使用的缓存目录一致 |
| `--max-pages` | `0`（到最后一页） | 只处理前 N 页（每页 40 部） |
| `--limit-movies` | `0`（不限） | 只处理前 N 部影片 |
| `--workers` | `4` | 下载并发线程数（内部仍受 `images.py` 全局信号量 8 限制） |
| `--batch-size` | `2000` | SQL 模式每批查询影片数量 |
| `--http` | 关 | 改用抓取 `url` 所在服务器的列表 HTML、跟随 `<a rel="next">` 提取 `/v/<id>` 翻页（适合 `/lists` 等 SQL 模式不支持的路径） |
| `--no-related` | 关 | 不缓存「相关推荐」缩略图 |
| `--no-avatars` | 关 | 不缓存演员头像 |
| `--dry-run` | 关 | 只打印列表页数与图片 URL 数，不下载 |
| `--quiet` | 关 | 只输出最终结果 |

**使用注意**：

- SQL 模式支持的列表路径有限（走 `filtering`/`listing` 解析），遇到 `/lists/...` 或自定义路径报 `暂不支持的列表页路径` 时加 `--http`。
- `--http` 模式下如果你的服务跑在别的端口（例如 `启动.bat` 自动选了 8766），URL 里的端口要写成**实际运行端口**（因为 `--http` 真的去请求这个 URL）。SQL 模式只借 URL 解析筛选参数，服务没开或端口不对也不影响。
- 下载走 `images.py` 同一套白名单/XOR 解码/缓存逻辑，存到缓存目录后展示站直接命中磁盘文件。

### 10. `tools/make_favicon.py`：重新生成站点图标

```bash
.venv\Scripts\python.exe -m pip install Pillow   # 仅此工具需要 Pillow
.venv\Scripts\python.exe tools\make_favicon.py
.venv\Scripts\python.exe tools\make_favicon.py --preview 256 --out-preview /tmp/icon-preview.png
```

修改 `tools/make_favicon.py` 中的 `SVG` 或 `render()` 坐标后重跑，会覆盖生成 `avbook/static/favicon.ico` 与 `avbook/static/favicon.svg`。站点运行时不依赖 Pillow，`/favicon.ico` 直接读静态文件（缺失时返回 HTTP 204）。

### 11. 推荐的安全重建演练与回滚流程

针对 3GB 级生产主库，推荐「旁路构建、验收后替换」：

1. **备份当前用户库**：按[使用与运维](使用与运维.md#72-用户库备份的正确做法) 用在线备份 API 备份 `javdb_user.db`（或确认 `data/backups/` 有可用快照）。
2. **旁路输出到新文件**（不动正在运行的站点）：
   ```bash
   .venv\Scripts\python.exe tools\build_site_db.py \
     --src "D:\path\to\crawler\javdb.db" \
     --dst "D:\pathto\avbook\data\javdb_new.db"
   ```
   这样 parsed 产物也会生成在 `data/` 下默认 `javdb_parsed.db`（若想完全隔离，加 `--parsed-db D:\tmp\javdb_parsed.db`）。
3. **离线自检新库**：
   ```bash
   .venv\Scripts\python.exe tools\check_taxonomy.py --db data/javdb_new.db --top 20
   ```
   再用独立高端口（如 `--port 18765`）临时启动验证新库（**不要停用户的 8765 正式服务，除非你就是要替换它**）：
   ```bash
   .venv\Scripts\python.exe -m avbook.server --port 18765 --db data/javdb_new.db --user-db /tmp/user_copy.db --data-dir /tmp/avbook_verify
   ```
   （`--user-db` 请先用备份副本路径，`--data-dir` 指向临时目录避免图片缓存混在一起；`Ctrl+C` 关闭验证实例。）
4. **替换上线**：确认新库没问题后，关闭 8765 服务窗口 → 把旧 `data/javdb.db` 改名为 `data/javdb.db.bak_<日期>` → 把 `data/javdb_new.db` 改名为 `data/javdb.db` → 重新双击 `启动.bat`。
5. **回滚**：若新库有问题，停服 → 删掉/移走 `javdb.db` → 把 `javdb.db.bak_<日期>` 改回 `javdb.db` → 重启。用户库在整个过程中没有被写入或覆盖，个人数据完好。

> **严禁**：手动用 SQLite 工具或脚本直接往 `data/javdb.db` 里 `INSERT/UPDATE/DELETE`，也不要在运行期对展示主库做 `ATTACH javdb_user.db` 持久化写入。主库的任何人工基座调整都应该走 ETL 或受控维护工具，保证可重现。

---

### 12. 导出 LTX 下载链接（`tools/export_ltx_links.py`）

把主库中所有「LTX 破解」下载链接导出成文件（只读主库 `mode=ro`，不写任何数据库、不读用户库；服务运行期间也可执行）。与 `/ltx` 候选页不同：**不限制 `created_at`**（覆盖 2024 年以来的全部历史 LTX 链接）、**不排除**已打「LTX破解」标签的影片。

**识别规则**：`magnets.name` 含 `LTX`（忽略大小写），排除 `AdultXXX` 里的 `ltx` 子串误匹配（正则 `(?i)(?<!adu)ltx(?!xx)`）。不能用 `\bLTX\b` 词边界——会漏掉 `restoredLTX模型.mp4`、`LTXrestored.mp4`、`v6LTXmax.mp4` 等紧贴字母的真 LTX。每部电影只导出满足条件的 LTX 链接，普通磁力/ed2k 一律跳过；`magnet` 链接按 `magnet:?xt=urn:btih:{hash}` 派生；`ed2k` 用数据库 `url` 并清理文件名扩展名后的 `%20LTX` 后缀（如 `.mp4%20LTX` → `.mp4`，与详情页展示共用 `avbook/db/detail.py:clean_ed2k_url`；文件名中间的 `LTX` 如 `IPX-506_LTX.mp4` 保留）。核心逻辑在 `avbook/etl/ltx_export.py`。

```bash
# 默认：导出全部 LTX 链接到 <项目根>/exports/（CSV 带元信息 + TXT 纯链接）
.venv\Scripts\python.exe tools\export_ltx_links.py

# 每部只取最新一条（可用 --prefer magnet|ed2k 指定优先类型）
.venv\Scripts\python.exe tools\export_ltx_links.py --one-per-movie --prefer ed2k

# 只要 magnet 链接、只输出纯链接 TXT、按磁力日期过滤（含边界）
.venv\Scripts\python.exe tools\export_ltx_links.py --type magnet --format txt --since 2026-06-01 --until 2026-12-31

# 额外输出「带 LTX破解 标签但库中没有任何 LTX 链接」的影片清单
.venv\Scripts\python.exe tools\export_ltx_links.py --report-unmatched
```

| 选项 | 默认 | 说明 |
|---|---|---|
| `--db` | `<数据根>/javdb.db` | 展示主库路径（只读打开） |
| `--out-dir` | `<项目根>/exports` | 输出目录（`exports/` 已在 `.gitignore` 中忽略） |
| `--format` | `both` | `csv`（带元信息）/ `txt`（纯链接每行一条）/ `both` |
| `--type` | `all` | 链接类型过滤：`all` / `magnet` / `ed2k` |
| `--one-per-movie` | 关 | 每部电影只导出最新一条 LTX 链接（默认导出该片全部 LTX 链接） |
| `--prefer` | 无 | 配合 `--one-per-movie`：优先 `magnet` 或 `ed2k`，没有该类型时退回最新一条 |
| `--since` / `--until` | 不限 | 按 `magnets.created_at` 过滤（`YYYY-MM-DD`，含当天边界） |
| `--report-unmatched` | 关 | 额外输出 `ltx_tagged_without_ltx_links.csv`（带「LTX破解」标签但库中没有 LTX 链接的影片及该片全部磁力） |
| `--quiet` | 关 | 不打印统计报告 |

**输出文件**（文件名带当天日期 `YYYYMMDD`）：
- `exports/ltx_links_<YYYYMMDD>.csv`：UTF-8 带 BOM（Excel 可直接打开），列为 `movie_id, number, title, release_date, link_type, link, name, size_mb, created_at, seq, source`。
- `exports/ltx_links_<YYYYMMDD>.txt`：纯链接每行一条，可直接粘贴进下载器 / 115 / aria2。
- `exports/ltx_tagged_without_ltx_links.csv`（仅 `--report-unmatched`）：`movie_id, number, title, release_date, magnet_count, candidates`，`candidates` 为该片全部磁力的 `[类型] 名称 => 链接`（` | ` 分隔）。
- 目标文件被其他程序占用（如 Excel 正打开着）时，不覆盖也不报错，自动改存为同目录下的 `_2`、`_3`… 后缀文件，终端报告会显示实际写入路径。

**当前真实主库实测**：导出 **10,638 条**（magnet 2,368 / ed2k 8,270）涉及 **9,055 部**影片；1,230 部有 2~11 条 LTX 链接；排除 `AdultXXX` 误匹配 1 条；另有 **351 部**带「LTX破解」标签但链接名/url 均无 LTX 字样（默认不混入正式导出，`--report-unmatched` 单独列出）。统计数字为编写文档时快照，随主库更新会变化。
