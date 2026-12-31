-- AvBook 展示库 schema v3（data/javdb.db）
-- 唯一 DDL 事实来源：avbook/etl/ddl.py 直接从本文件切分核心表/标签表 DDL 与索引。
-- 标签模型：按 type 分区的词表（tag_id = 't{type}:{目标站标签 id}'）+ 面板项表 + 别名表 + 跨类型概念桥
-- 用法（创建空库）：
--   python tools/init_db.py
-- 或手动执行：
--   sqlite3 data/javdb.db < avbook/schema.sql
-- 说明：展示库只读使用（mode=ro + query_only=1）；空库可正常启动站点，但没有影片数据。

PRAGMA journal_mode = DELETE;

-- 元数据：schema 版本、构建时间、来源库、行数统计
CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT
) WITHOUT ROWID;

-- 影片主表：列表/详情共用的标量字段 + 高频筛选/排序冗余
CREATE TABLE movies (
    id                      TEXT NOT NULL PRIMARY KEY,
    number                  TEXT NOT NULL,
    number_letter           TEXT,
    title                   TEXT,
    origin_title            TEXT,
    summary                 TEXT,              -- 详情简介（可选展示）
    cover_url               TEXT,
    thumb_url               TEXT,
    duration                INTEGER,           -- 分钟
    release_date            TEXT,              -- 统一 YYYY-MM-DD；缺失为 NULL
    score                   REAL,              -- 由接口字符串转 REAL，排序正确
    type                    INTEGER NOT NULL DEFAULT 0,  -- 0有码 1无码 2欧美 3FC2 4动漫
    want_watch_count        INTEGER NOT NULL DEFAULT 0,
    watched_count           INTEGER NOT NULL DEFAULT 0,
    reviews_count           INTEGER NOT NULL DEFAULT 0,
    comments_count          INTEGER NOT NULL DEFAULT 0,
    magnets_count           INTEGER NOT NULL DEFAULT 0,
    magnets_latest_at       TEXT,              -- 该影片 magnets 全部行（magnet+ed2k）的 MAX(created_at)，YYYY-MM-DD；无磁力为 NULL
    has_cnsub               INTEGER NOT NULL DEFAULT 0,
    has_preview_video       INTEGER NOT NULL DEFAULT 0,
    has_preview_images      INTEGER NOT NULL DEFAULT 0,
    can_play                INTEGER NOT NULL DEFAULT 0,
    play_subtitle           INTEGER NOT NULL DEFAULT 0,
    preview_video_url       TEXT,              -- 官方试看 m3u8（注意时效签名）
    maker_id                TEXT,
    publisher_id            TEXT,
    series_id               TEXT,
    director_id             TEXT,
    updated_at              INTEGER
) WITHOUT ROWID;

-- 实体字典：片商/发行商/系列/导演
CREATE TABLE entities (
    kind      TEXT NOT NULL CHECK (kind IN ('maker', 'publisher', 'series', 'director')),
    entity_id TEXT NOT NULL,
    name      TEXT NOT NULL,
    PRIMARY KEY (kind, entity_id)
) WITHOUT ROWID;

-- 演员字典 + 关系（保留接口返回顺序）
CREATE TABLE actors (
    actor_id   TEXT NOT NULL PRIMARY KEY,
    name       TEXT,
    gender     INTEGER,
    avatar_url TEXT
) WITHOUT ROWID;

CREATE TABLE movie_actors (
    movie_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    seq      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (movie_id, actor_id)
) WITHOUT ROWID;

-- 标签词表（按 type 分区；tag_id = 't{type}:{目标站标签 id}'，无原始 id 的本地标签回退 't{type}:{规范名}'）
CREATE TABLE tags (
    tag_id      TEXT NOT NULL PRIMARY KEY,     -- 例：'t0:23'、't1:8'；无原始 id 时如 't3:LTX破解'
    type        INTEGER NOT NULL CHECK (type BETWEEN 0 AND 4),
    name        TEXT NOT NULL,                 -- 该 type 下的规范名（面板规范名优先，否则原始名归一后的众数）
    movie_count INTEGER NOT NULL DEFAULT 0     -- 冗余计数：面板隐藏零项 / 查询选择性判断
) WITHOUT ROWID;

-- 原始名 → 标签（构建期观测别名 + taxonomy 兜底；用户覆盖重放 / tag= 查询用）
CREATE TABLE tag_aliases (
    type     INTEGER NOT NULL,
    raw_name TEXT NOT NULL,
    tag_id   TEXT NOT NULL,
    PRIMARY KEY (type, raw_name)
) WITHOUT ROWID;

-- 影片-标签（tag_id = 't{type}:{目标站标签 id}'）
CREATE TABLE movie_tags (
    movie_id TEXT NOT NULL,
    tag_id   TEXT NOT NULL,
    PRIMARY KEY (movie_id, tag_id)
) WITHOUT ROWID;

-- 面板项：每个 type 的面板只指向本 type 的 tag_id（= t{type}:{value}）；value 即目标站标签 id（兼 URL 兼容句柄）
CREATE TABLE panel_items (
    type   INTEGER NOT NULL,
    param  TEXT NOT NULL,                      -- 'c0'..'c7'
    value  TEXT NOT NULL,                      -- 目标站值（旧链接兼容）
    label  TEXT NOT NULL,                      -- 该 type 下的显示名
    tag_id TEXT NOT NULL,
    sort   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (type, param, value),
    UNIQUE (type, tag_id)                      -- 同 type 同标签只出现一次
) WITHOUT ROWID;

-- 跨类型概念桥（只服务演员页标签芯片 / f=single 两个例外）
CREATE TABLE concepts (
    concept_id TEXT NOT NULL PRIMARY KEY,      -- 规范名，如 '单体作品'
    name       TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE concept_tags (
    concept_id TEXT NOT NULL,
    tag_id     TEXT NOT NULL,
    PRIMARY KEY (concept_id, tag_id)
) WITHOUT ROWID;

-- 统一磁力表：magnet/ed2k 同表，app/web 来源用 source 区分
CREATE TABLE magnets (
    movie_id    TEXT NOT NULL,
    seq         INTEGER NOT NULL,              -- 接口返回顺序；web 占位行可为 -1
    type        TEXT NOT NULL DEFAULT 'magnet' CHECK (type IN ('magnet', 'ed2k')),
    name        TEXT,
    hash        TEXT,
    size        INTEGER,                       -- MB
    cnsub       INTEGER NOT NULL DEFAULT 0,
    hd          INTEGER NOT NULL DEFAULT 0,
    files_count INTEGER,
    created_at  TEXT,                          -- YYYY-MM-DD
    url         TEXT,                          -- ed2k 真实链接；magnet 一律留空（展示层按 hash 派生 magnet:?xt=urn:btih:{hash}）
    pikpak_url  TEXT,                          -- 展示站不使用，导入时一律置空
    tags_json   TEXT,                          -- JSON 数组，如 ["高清","字幕"]
    locked      INTEGER NOT NULL DEFAULT 0,    -- 兼容 web_ed2k 登录墙占位行
    source      TEXT NOT NULL DEFAULT 'app' CHECK (source IN ('app', 'web')),
    PRIMARY KEY (movie_id, seq)
) WITHOUT ROWID;

-- 预览图（存 large_url；缩略图由展示层按 _l_ -> _s_ 规则派生）
-- 压缩约定：URL 编号随 seq 连续的可推导影片只存 seq 最大的一行，展示层反推其余；
-- 不符合规律的影片保留全部行（get_preview_images 按「单行且 seq>0」识别压缩行）
CREATE TABLE preview_images (
    movie_id TEXT NOT NULL,
    seq      INTEGER NOT NULL,
    url      TEXT NOT NULL,
    PRIMARY KEY (movie_id, seq)
) WITHOUT ROWID;

-- 播放源
CREATE TABLE play_sources (
    movie_id TEXT NOT NULL,
    sid      TEXT NOT NULL,
    name     TEXT,
    PRIMARY KEY (movie_id, sid)
) WITHOUT ROWID;

-- 相关推荐（保留接口顺序，展示按 seq 取前 N）
CREATE TABLE related_movies (
    movie_id TEXT NOT NULL,
    kind     TEXT NOT NULL CHECK (kind IN ('actor', 'relative')),
    seq      INTEGER NOT NULL,
    rel_id   TEXT NOT NULL,
    PRIMARY KEY (movie_id, kind, seq)
) WITHOUT ROWID;

-- 展示查询索引
CREATE INDEX idx_entities_name ON entities(kind, name);
CREATE INDEX idx_actors_name ON actors(name);
CREATE INDEX idx_movie_actors_actor ON movie_actors(actor_id, movie_id);
CREATE INDEX idx_movie_tags_tag ON movie_tags(tag_id, movie_id);
CREATE INDEX idx_panel_items_tag ON panel_items(type, tag_id);
CREATE INDEX idx_concept_tags_tag ON concept_tags(tag_id);
CREATE INDEX idx_related_rel ON related_movies(rel_id);
CREATE INDEX idx_movies_date ON movies(release_date DESC);
CREATE INDEX idx_movies_type_date ON movies(type, release_date DESC);
CREATE INDEX idx_movies_type_score ON movies(type, score DESC);
CREATE INDEX idx_movies_type_want ON movies(type, want_watch_count DESC);
CREATE INDEX idx_movies_type_watched ON movies(type, watched_count DESC);
CREATE INDEX idx_movies_type_reviews ON movies(type, reviews_count DESC);
CREATE INDEX idx_movies_type_magnets_at ON movies(type, magnets_latest_at DESC);
CREATE INDEX idx_movies_magnets_at ON movies(magnets_latest_at DESC);
CREATE INDEX idx_movies_number_nc ON movies(number COLLATE NOCASE);
CREATE INDEX idx_movies_number_letter_nc ON movies(number_letter COLLATE NOCASE);
CREATE INDEX idx_movies_maker ON movies(maker_id, release_date DESC);
CREATE INDEX idx_movies_publisher ON movies(publisher_id, release_date DESC);
CREATE INDEX idx_movies_series ON movies(series_id, release_date DESC);
CREATE INDEX idx_movies_director ON movies(director_id, release_date DESC);

INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', '3');
