<p align="center"><img src="avbook/static/logo.png"></p>

JavDB本地镜像站，面向个人本地SQLite 媒体库展示站，收藏影片的浏览、多维筛选、搜索、详情查看与个性化整理。

![界面截图](docs/screenshot.png)

## 带运行时的开箱即用版本（Windows 便携版打包）

解压双击 `启动.bat` 即可使用：

```bat
::.venv\Scripts\python.exe tools\pack_release.py
:: 生成 dist\avbook_portable_win10_<YYYYMMDD>.zip（默认密码 gyym.avbook.01）
```
```
//|file|avbook_portable_win10_20261231.zip|707731804|95DF96A50E2D1A0421A68DBF55F70D1E|/
```

## 2 分钟快速开始

### 方式一：Windows 双击启动（最省事）

1. 确认已安装 Python 3.11+，并在项目根目录准备好依赖环境（若已有 `.venv` 可跳过）：
   ```bat
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. 准备主库 `data\javdb.db`：
   - 已有符合 schema v3 的展示库：放到 `data\javdb.db`；
   - 想先看界面（空列表）：手动运行一次 `.venv\Scripts\python.exe tools\init_db.py`；
   - 有配套爬虫库：见[数据与ETL](docs/数据与ETL.md)（`启动.bat` 在缺少主库时也会自动调用 `init_db.py` 创建空库）。
3. 双击项目根目录的 **`启动.bat`**：
   - 若 8765 / 8766 / 8767 上已有 AvBook 在跑，会自动停掉旧实例并重启（加载新代码）；
   - 自动打开浏览器访问 `http://127.0.0.1:<端口>/`；
   - **关闭这个命令行窗口即停止服务**。

> 改代码后想让 8765 上正在运行的站点生效，直接重新双击 `启动.bat` 即可，不用手动找 PID。

### 方式二：命令行源码运行（跨平台）

Windows（cmd / PowerShell）：

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe tools\init_db.py
.venv\Scripts\python.exe -m avbook.server --port 8765
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python tools/init_db.py
python -m avbook.server --port 8765
```

启动后访问 <http://127.0.0.1:8765/>，按 `Ctrl+C` 停止。

## 文档导航

| 文档 | 适合谁看 | 内容 |
|---|---|---|
| [使用与运维](docs/使用与运维.md) | 使用者 / 部署维护者 | 页面与功能操作、分享链接、主题配色、FAQ；`启动.bat`、CLI 与环境变量、`config.toml` 全参考、数据目录、备份恢复与安全 |
| [数据与ETL](docs/数据与ETL.md) | 数据维护者 / 开发 | 主库 schema v3 与用户库结构、TOML 词表与 tag_id 规则、有效标签覆盖；上游源库、构建模式、`sync_db.py`、LTX 补标、图片预缓存、自检 |
| [架构与契约](docs/架构与契约.md) | 开发者 / 集成者 | 分层架构与不变量、缓存与连接生命周期、纯视图；`FilterSpec` 与 URL/Cookie/`ex` 契约；全部页面路由与 20 个路径 23 个 JSON 接口、图片代理 |
| [开发与测试](docs/开发与测试.md) | 开发者 / 贡献者 | 开发环境、`tools/check.py` 门禁、测试夹具与 Golden 快照、改动同步清单、代码规范与提交约定 |
| [工具命令行参考](docs/工具命令行参考.md) | 使用者 / 维护者 / 开发 | `tools/` 下全部脚本的用法速查：用途、参数表、默认值、环境变量与示例 |
| [仓库地图](docs/MAP.md) | 开发者 / AI agent | 自动生成：目录与文件清单（行数/职责）、路由→处理函数映射、主库表关系 |

按角色推荐阅读顺序：

- **只想用站点**：本 README → [使用与运维](docs/使用与运维.md)。
- **负责构建/更新主库**：本 README → [使用与运维](docs/使用与运维.md) → [数据与ETL](docs/数据与ETL.md)。
- **做二次开发 / AI agent**：本 README → [AGENTS.md](AGENTS.md) → [架构与契约](docs/架构与契约.md) → [开发与测试](docs/开发与测试.md)，按需查 [数据与ETL](docs/数据与ETL.md) 与 [仓库地图](docs/MAP.md)。

## TG付费群：
 - 分享我用 AI 创作的内容、方法和实战经验。¥99。想加入联系 gyymfans@gmail.com 。

## License

- 代码：[MIT + No Capture License (MITNC-1.1)](LICENSE)