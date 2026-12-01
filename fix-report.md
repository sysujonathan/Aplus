# 图表未来空间基线核查

按任务书的停工条件，本轮在基线 1225bb8 暂停，生产代码未修改。此任务按 R2 核验，涉及图表视窗、绘图日期坐标与视图恢复的共享行为。

## 盘前看图的实际边界

- 生产组装使用 `gui/chart_shell.py`。载荷在 `gui/chart_bridge.py` 的 `_coordinate_dates()` 已生成未来轴日期。周、月线向末根 K 线以后生成五年的周五和月末周期标签。日线向后收录已确认的交易日，遇到首个未核实日期即停止。
- 用仓库内置日历核算，假设末根日 K 为 2026-11-30，轴上已有 23 个未来交易日，最远到 2026-12-31。按 204 根默认视窗及 12 根固定留白，`panLimits()` 下限为 −11，右侧最多约占绘图区 11%。若末根为 2026-12-01，则有 22 个未来交易日，下限为 −10。这个算例能解释日线为何只能拖出很窄的空白。周、月线有不同的边界，仍需用实际周期与历史长度复核 Vance 的场景。
- `chart-coordinates.js` 的 `dateAt()` 已能返回确认日历中的未来日期，越出范围会抛错。`capture()` 已保存日期，跨周期投影会优先匹配同一日期或周期。若要求日线半屏内每格均能锚定日期，半屏可能超出确认日历。任务需先明确超出确认日历的区间能否只供拖拽，或应采用何种能在行情到达后精确对齐的锚定规则。

## 验证状态

`node tests/chart_timeframe_regression.cjs` 在 1225bb8 通过，覆盖确认未来日期的日 → 周 → 月 → 日投影和超界抛错。日历核算用仓库的 `is_trading_day()`，未读取正式行情或数据库。Python 专项尝试未执行，系统 Python 缺少 pytest。

| 任务书失败形态 | 本轮状态 |
| --- | --- |
| ① 未来空间内滚轮缩放 | 待实现后对照验证 |
| ② 保存、重开、切周期、撤销与重做 | 基线通过日期锚定与跨周期投影子项，完整动作链待验证 |
| ③ 回放截点后的 K 线隔离 | 待验证 |
| ④ 切股重置与分钟图 | 待验证 |
| ⑤ 未来偏移保存与恢复 | 待验证 |

按停工条件无改动版本，渲染前后耗时对比、真实行情到达后的锚定、GitHub CI 和 Vance 桌面手感均未验收。并行策略标注任务同用 `prototype-interactions.js`，本轮只读，无变更冲突。

本地 `origin/main` 与 HEAD 均为 1225bb8。Git 工作树元数据只读，无法更新引用或建分支。独立查询远端主线也遇到代理连接失败。本轮无提交、无 PR。

<details>
<summary>基线已有的 Store 修复报告</summary>

# Store 崩溃后立即重启修复

盘前及其他 Store 入口在前一进程留下 SQLite 回滚日志时，可在首次启动中完成恢复。此次为 R2 持久化启动修复，基线为 `98a9c5a`，负责人为 Codex，Lord 负责验收和提 PR。

## 根因与改动

原版 `Store.__init__` 在进入初始化写事务前调用 `_pa_migration_backup()`。当崩溃留下 hot journal 时，SQLite 的第一条读查询需要先写回回滚页。原版以 `mode=ro` 执行该查询，因此在 `workbench/store.py:208` 当场退出，与任务提供的盘前日志一致。

对已有库，Store 先用 `mode=rw` 连接并执行 `PRAGMA schema_version`，让 SQLite 实际读取库并自行完成恢复。连接随后关闭，继续原版只读备份和版本检查。新库沿用原启动流程。恢复查询只读取 schema 版本，业务写入和迁移仍由原有代码执行。改动仅在启动路径，扫描和图表热路径没有变化。冻结策略和清单逐字节保留。

## 修前复现与修后验活

复现只使用临时目录里的合成 Store。测试通过子进程强制脏页落盘，再用 `os._exit(17)` 中断写事务。下一行初始化 Store，过程无等待或重试。将本次新增测试复制到基线检出后运行：

```sh
python -m pytest -q tests/test_store_restart_recovery.py --basetemp=/tmp/aplus-rofix-before
```

修改生产代码前实际输出：

```text
workbench/store.py:62: in __init__
    self._pa_migration_backup()
workbench/store.py:208: in _pa_migration_backup
    has_meta = source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
E   sqlite3.OperationalError: attempt to write a readonly database
1 failed, 2 passed in 0.36s
```

修后直接打开修前失败目录中 `workbench.sqlite3` 和 `workbench.sqlite3-journal` 的逐字节副本。以下命令可用于独立复核，先保留源样本，再从修后的检出运行。命令输出中的哈希按每次合成样本变化。

```sh
scratch=$(mktemp -d)
cp /tmp/aplus-rofix-before/test_restart_recovers_hot_jour0/workbench.sqlite3* "$scratch/"
sha256sum "$scratch"/workbench.sqlite3*
python - "$scratch" <<'PY'
import sys
from workbench.store import Store

store = Store(sys.argv[1])
assert store.rows('SELECT id, value FROM restart_probe') == [{'id': 1, 'value': 'committed'}]
assert store.rows('PRAGMA integrity_check') == [{'integrity_check': 'ok'}]
assert not (store.root / 'workbench.sqlite3-journal').exists()
assert not (store.root / 'backups').exists()
print('Store OK; committed row only; integrity_check=ok; journal removed; no v9 backup')
PY
```

实际样本的 SHA-256 分别为：

- 数据库 `20526b03c3bf6c0f5ba2cfa5054b0f41ffb5639218d56ac96545ef57788f8fd0`
- rollback journal `fd51816441383f765cb61e894f73e2c3f8d7729184ec52b977d7691e95e0a181`

副本首次启动成功。已提交行内容正确，临时更新和临时插入均已回滚，日志消失，完整性检查返回 `ok`。回归还验证了 v8 生成可读的 pre-pa 备份后升级、v9 无备份，以及未来版本拒绝时保留原始库字节和完整原错误文本。

## Store 启动耗时

Linux，Python 3.12.3，SQLite 3.45.1。使用上述恢复成功后的同一份 262,144 字节 v9 合成库。每次计时前复制同一份文件至同一路径，用 `perf_counter_ns()` 只包住 `Store(root)`，前后代码交替先跑，各测 11 次。

| 版本 | 样本（毫秒） | 中位数（毫秒） |
| --- | --- | ---: |
| 修前 | 1.885, 2.310, 1.643, 1.464, 1.417, 1.465, 1.715, 1.498, 1.467, 1.602, 1.418 | 1.498 |
| 修后 | 1.598, 1.499, 1.977, 1.587, 1.476, 2.052, 1.490, 1.432, 1.438, 1.475, 1.434 | 1.490 |

实测差值为 −0.008 ms，处于样本波动内。新增工作为一个短连接和一次 schema 读取。热日志恢复耗时取决于崩溃事务规模。

## 其他只读连接

以下是代码检查发现的候选点。若它们先于可写方读取带 hot journal 的库，也可能遭遇 SQLite 只读恢复错误。各调用路径的错误处理不同，本次未修改这些入口。

| 位置 | 读取对象 |
| --- | --- |
| `gui/background_status.py:96` | 桌面后台状态库查询 |
| `gui/startup_reads.py:17` | 桌面首屏后台读会话 |
| `workbench/watch_history.py:83` | 关注行情查询 |
| `workbench/premarket_store.py:51` | 盘前状态及检查点查询 |
| `workbench/snapshot.py:55` | 只读快照及案例导出适配器 |
| `workbench/acceleration_profile.py:63` | 加速配置状态查询 |
| `workbench/installed_data.py:57,170` | 安装版数据库识别及备份核验 |
| `workbench/installed_migration.py:17,55` | 安装版迁移的版本读取及影子库核验 |
| `workbench/installed_backup_rotation.py:125` | 安装版备份核验 |
| `workbench/version_update.py:1022,1069` | 升级前快照与数据库状态检查 |

工具入口也有直接的 `mode=ro` 查询，分布于 `tools/validate_three_k_fast_reject.py`、`tools/validate_mtr_shadow.py`、`tools/benchmark_tickflow_parallel.py`、`tools/benchmark_startup.py`、`tools/benchmark_h2_replay.py`、`tools/schema_migration_probe.py`、`tools/maintenance_update.py`、`tools/acceptance_stop_research.py` 和 `tools/acceptance_h2_replay.py`。其中影子库、备份和探针仅在其实际输入也带热日志时受影响。

## 回归与交付状态

- 定向命令 `python -m pytest -q tests/test_store_restart_recovery.py tests/test_pa_growth_store.py`，20 项全部通过。
- 扩展命令 `python -m pytest -q tests/test_store_restart_recovery.py tests/test_workbench.py tests/test_pa_growth_store.py tests/test_premarket_*.py tests/test_startup_*.py tests/test_installed_data_recovery.py tests/test_installed_schema_bridge.py`，265 通过、20 跳过、26 失败。两项 Windows 运行目录预期在原版 `98a9c5a` 的 Linux 环境也复现失败。另有 18 项 Tk 用例因无显示会话失败，6 项安装交接用例因 Linux 无 `ctypes.windll` 失败。尝试 Xvfb 后 Tk 仍无法连接显示。
- Linux 可运行的 workbench、盘前和只读启动集通过 182 项、跳过 3 项、排除 2 项已在基线复现的 Windows 路径用例。命令见下方。
- 本地证据全部来自合成数据。真实盘前运行、Windows 桌面验收、GitHub CI 和跨交易日验收待执行。
- GitHub 连接器确认远端 `main` 为 `98a9c5a`，相关 Store 活动 PR 查询为空。原工作树的 Git 元数据为只读，无法创建 `index.lock`。交付提交使用同基线临时克隆，原工作树保留三个交付文件。
- 分支推送受环境阻断。Git HTTPS 代理无法连接，GitHub 连接器写入因当前审批策略被拒绝。交付包 `/tmp/aplus-rofix-delivery.bundle` 包含指定分支上的提交，前置基线为 `98a9c5a`。Lord 可在原工作树的 Git 元数据可写时取用。没有创建 PR。

```sh
python -m pytest -q tests/test_store_restart_recovery.py tests/test_pa_growth_store.py \
  tests/test_workbench.py tests/test_premarket_checkpoints.py tests/test_premarket_daily_first.py \
  tests/test_premarket_flow.py tests/test_premarket_resume.py tests/test_premarket_snapshot.py \
  tests/test_premarket_validation_speed.py tests/test_startup_reads.py \
  -k 'not test_default_runtime_is_stable_per_user_without_configuration and not test_default_runtime_preserves_existing_checkout_data'
```

## P2 修复（评审后）

原修复在版本检查前无条件以可写方式读取 schema，SQLite 可在关闭连接时将已提交的 WAL checkpoint 到主库，导致未来版本虽被拒绝，文件却已改变。

现在先用 `mode=ro` 检查版本。只有 SQLite 抛出包含 `attempt to write a readonly database` 的 `OperationalError`，才关闭失败的只读连接，用 `mode=rw` 执行 `PRAGMA schema_version` 触发恢复，关闭后重新只读检查一次。其他操作错误和重检错误直接抛出，版本拒绝与备份逻辑沿用原实现。

### 未来版本 WAL 红绿验证

子进程将版本 999 提交进 WAL 后用 `os._exit(17)` 退出。父进程先保存主库与非空 WAL 的字节，再检查 Store 的拒绝原文和两个文件的原字节。红绿均运行 `python -m pytest -q tests/test_store_restart_recovery.py -k committed_wal`。

红，`804c668`，拒绝提示断言已通过，随后主库字节断言失败：

```text
>       assert path.read_bytes() == original_db
E       AssertionError: assert b'SQLite form...0\x00\x00\x00' == b'SQLite form...0\x00\x00\x00'
E         At index 4102 diff: b'\xea' != b'\xec'
FAILED tests/test_store_restart_recovery.py::test_restart_preserves_future_version_with_committed_wal
1 failed, 3 deselected in 0.60s
```

绿，P2 修后，拒绝提示、主库和 WAL 字节断言全部通过：

```text
.                                                                        [100%]
1 passed, 3 deselected in 1.06s
```

### 回归与启动耗时

- 定向命令沿用上文，21 项通过（原 20 项加 1 项 WAL 回归）。原有 3 项重启测试、17 项 PA Store 测试均通过。
- 扩展命令沿用上文，266 项通过、20 项跳过、26 项失败，用时 140.27 秒。失败类型和原报告一致，分别为 2 项 Windows 路径预期、18 项无显示会话的 Tk 测试、6 项 Linux 缺少 `ctypes.windll` 的安装交接测试。
- 上文 Linux 可运行集复跑通过 183 项、跳过 3 项、排除 2 项，用时 108.22 秒。
- 临时连接探针确认普通 `OperationalError` 保留原异常，只发起一次只读连接。触发恢复后若重检失败，按只读、可写、只读各打开一次，并直接抛出重检异常。

耗时沿用上文口径。Linux、Python 3.12.3、SQLite 3.45.1，使用 hot journal 测试恢复成功后生成的同一份 262,144 字节 v9 合成库。每次计时前将该文件复制到同一路径并清除上次测量留下的 SQLite 旁文件。用 `perf_counter_ns()` 只计 `Store(root)`，两版交替先跑，各 11 次。扩展测试同时运行时的预跑中位数为 1.647 ms 和 1.873 ms，正式对比在扩展测试结束后单独执行。

| 版本 | 样本（毫秒） | 中位数（毫秒） |
| --- | --- | ---: |
| `804c668` | 2.122, 1.725, 1.691, 1.832, 1.737, 1.878, 1.714, 1.851, 1.751, 1.860, 1.797 | 1.797 |
| P2 修后 | 1.976, 1.690, 1.964, 2.057, 1.741, 1.585, 1.581, 1.655, 1.713, 1.831, 1.781 | 1.741 |

单独实测中位数减少 0.056 ms。连接探针显示，正常库由一次可写恢复探测、一次只读检查及一次常规初始化连接，减为一次只读检查及一次常规初始化连接。

扩展套件自动追加了启动日志，已移除测试追加内容并核对运行前的 Git blob 哈希。以上验证使用合成数据，Windows 桌面、真实盘前和 GitHub CI 验收待执行。

## CI 修复（更新器兼容检查）

- 根因一句话：`test_sync_hardlink_fallback_keeps_source_update_migration_disabled` 要求 `store.py` 自基线 `47fd109` 的演变能被静态检查器证明兼容；`_pa_migration_backup` 只要有任何改动，检查器就全文重扫该方法，其存量代码（`sqlite3.connect` 直连、SQL 字面量含 `schema_version`）都在禁列，必然判不兼容。
- 路线：B（哈希钉住，非一般放宽）。先证实 A 走不通：恢复必须在 Store 方法内做一次读写打开，而检查器禁一切非 `self` 的 `sqlite3.connect` 调用，任何整形都会被重扫拖下水。B 的收窄方式：在 `compatible_store_extension` 里只给 `_pa_migration_backup` 加一处特判——方法改动时必须前后 AST 摘要分别等于钉住的两个哈希（基线形态与本 PR 形态），否则仍判不兼容；其余方法与未验证改动仍走原扫描。
- 配套收口：`_read_pa_schema_version` 改为 `_pa_migration_backup` 内的嵌套 `read_version()`（不再是带装饰器的 Store 方法）；版本号查询改为参数化（SQL 字面量不再含 `schema_version`）；触发回滚的读由 `PRAGMA schema_version` 改为 `SELECT 1 FROM sqlite_master`；新增反向测试 `test_pa_recovery_exception_rejects_unreviewed_backup_changes`，4 组变体（模式改写、SQL 改 ALTER、改 exec 等）均须仍判不兼容。
- 红绿：失败测试在 `9be4be2` 上复现失败（1 failed / 11.19s）；修后单项通过；`tests/test_store_update_compatibility.py`、`tests/test_version_update.py`、`tests/test_store_restart_recovery.py`、`tests/test_pa_growth_store.py` 四文件共 165 通过、4 跳过。
- 扩展回归沿用上文命令：266 通过、20 跳过、26 失败，与 P2 轮数字一致（2 项 Windows 路径预期、18 项 Tk 无显示、6 项 Linux 缺 `ctypes.windll`）。
- 启动耗时：正常 v9 库 `Store(root)` 11 次中位数 1.614ms，与 P2 轮 1.741ms 同带，无回退。

## 2026-12-01 看图区策略标注开关第二轮核对

拟交付的是 R1 看图区显示入口。原灰色装饰拨片位于标的标题行、D 左侧，确认没有事件绑定。按 Vance 的落位决定，拟原位改为带「策略标注」标签的开关，沿用眼睛菜单和对象树使用的 `indicatorSettings.strategy_visible`。

### 切股口径与任务书不同，按事实差异条款停止

基线为工作树及缓存的 `origin/main` `1225bb8415eff3387011e8450e7c3a6a2afd34c5`。原工作树 Git 元数据只读，命令行无法刷新远端引用。已在临时副本对齐该基线并建本地分支，GitHub 连接器的开放 PR 查询未返回条目。

生产切股由 `production-controls.js` 调用 `activate_context()`，`gui/chart_embed.py` 随即调用 `refresh_workspace_boot()`，再重新加载页面。该函数在 `gui/chart_bridge.py` 按新标的（含来源、复权）读取图表文档，独立图表取 `web_state`，工作区取该文档中的 `pane_states[layout:pane]`。生产页初始化使用新标的的设置，缺少 `strategy_visible` 时默认开。因此仅新增入口无法同时沿用当前持久化口径并保证关掉后切股仍关。

### 验收证据

| 失败形态 | 本轮结果 |
| --- | --- |
| ① 关掉后切股 | 基线实证失败。用临时 Store 和合成 K 线保存 A 的 `strategy_visible=false`，重读 A 仍为 false。通过真实 `ChartSessionBridge.activate_context()` 切到无历史设置的 B 后，`state.indicators={}`，按前端默认值重新开启。独立图表与多图同一图格各复现一次。 |
| ② 周线、月线往返 | 核对基线证据周期门控。新入口未实施，修后待验。 |
| ③ 回放 | 核对基线渲染门。新入口未实施，回放进度的修后验收待做。 |
| ④ 多图 | 同一图格切股已复现 ①。跨图格的基线保存按图表文档内的布局和图格键隔离，新入口作用范围待验。 |
| ⑤ 分钟周期 | 日线证据的基线渲染门要求周期一致。分钟图上的新入口与其他功能待验。 |

成功标准 1 和 3 的开关操作待验。成功标准 2 的跨标的保持已证实与基线冲突，同标的重开已验证能读取保存值，三个入口联动待验。此次仅执行切股专项复现，未运行定向套件或 Linux 全量失败集合对照。真实行情、Windows 桌面视觉、长期使用与 GitHub CI 均未验证。

此次仅在根目录追加本地交付记录。生产代码、冻结文件与并行拖拽工作树均无本次改动，重绘与性能路径无变化。并行工作树也修改根目录 `fix-report.md`，后续提交应保留双方记录。当前无提交和 PR。需先明确切股时由当前图格沿用开关值的规则，包括切到已有相反保存值的标的时以哪一个值为准。

## 2026-12-01 看图区策略标注开关第三轮交付

**PR 标题**　Aplus：问题修复-图表-恢复策略标注开关并保持切股状态

### 改动与使用影响

标的标题行原装饰拨片原位、D 左侧现为「策略标注」开关。开关、眼睛菜单的「策略证据」项、对象树的「策略证据」勾选共用 `indicatorSettings.strategy_visible` 和原有重绘入口。标题行和对象树操作保留眼睛按钮本体上次选择的隐藏范围。眼睛菜单用勾号表示当前状态，初始开关外观由页面载入的保存值同步。

切股前沿用原有保存握手，切股重载带入当前图格的显隐。Store 在现有图表保存事务中持久化该偏好。多图沿用既有布局和图格边界，独立图表共用独立看图偏好。尚无偏好时可读取旧标的文档里的值，新旧标的保存值与当前图格状态相反时，以当前图格状态为准。EMA 等其他指标继续按标的、来源、复权及原图格口径保存。策略计算、证据周期、回放边界和正式交易数据的写入路径保持原样。风险等级为 R2。

拨动复用原有一次重绘和保存队列，增加图表初始化时的偏好查询和偏好变更时事务内的一条元数据写入，无新增轮询、定时器或扫描计算。首次保存也可将旧值录入偏好。

### 验收记录

| 失败形态 | 本地证据 |
| --- | --- |
| ① 切股跳档 | 真实 `ChartSessionBridge.activate_context()` 配合临时 Store 和合成 K 线。基线同标的重开仍关，独立图表与多图同图格切到无历史值和相反历史值各失败一次，共 4 红。修后覆盖同标的重开、无历史值、反向历史值、开着切到曾保存关的标的以及重启后读偏好。 |
| ② 周/月线往返 | 真实渲染器预检关着切周、月、日仍不画，打开后按证据周期门控。现有周期套件另外执行实际周期切换函数，比较 K 线聚合与回放日期。 |
| ③ 回放 | 新入口通过真实渲染器预检，打开但回放进度未到时无本例的缺口、证据标签及计划价位，进度到位后显示，再关即隐藏。现有 MTR 回放套件也覆盖未来证据门控。 |
| ④ 多图 | 临时 Store 验证同一图格切股继续使用当前状态，相邻图格沿用原有作用范围和缺省状态。工作区 JS 套件验证既有同步范围。 |
| ⑤ 分钟 | 分钟周期来回拨动均无策略证据，绘图渲染仍执行，分钟与日线切换相关预检通过。 |

前端新增回归在基线上因缺少标题行入口而失败。修后验证三个入口的即时同步，以及开关对 BO、H1、Gap、Gap Floor、缺口框、计划线与价签的控制。关时仍绘制 K 线、EMA、用户绘图、提醒线和持仓价签。Linux 预检使用合成样本与 DOM/Canvas 替身，Vance 桌面视觉、真实行情和长期使用待验。

## 2026-12-01 PR #198 评审修改：复制布局继承策略标注

「复制当前布局」后，打开副本时每格的策略标注保持源图格的开关状态，EMA 等图格设置继续继承。本次为 R2 持久化修复。

- 修复前，在 `c245f87` 通过真实 `ChartBridge.save_state()` 关闭源布局首格标注并保存 EMA 33，经 `Store.save_ui_preferences(..., layout_copy=...)` 复制后新建 Store 打开副本。启动数据仅有 `{'ema_length': 33}`，页面按默认值重新显示标注，新增回归报 `True is False`。相同用例在 `1225bb8` 上通过。
- `workbench/store.py` 在现有布局复制事务内用目标布局 ID 写入各图格标注偏好，保留图格编号和值。原有图格文档复制、切股及页面载入路径继续沿用。冻结区已逐字节比对，无新增轮询或定时器。
- `tests/test_chart_embedded_workflow.py` 的 `test_copy_layout_reopens_with_each_panes_saved_indicators` 断言副本首格关闭并保留 EMA 33、第二格显式打开并保留 EMA 44、无源设置的格子继续用缺省值，模拟末尾布局保存失败时副本不残留设置。

### 本地验证

Linux 使用同一 Python 虚拟环境对照修后工作树和 `1225bb8`。Python 定向集复跑第三轮 10 个文件，并按 Store 相邻契约加入 `test_flows.py`。Linux 扩展集沿用第三轮的 Store 恢复、Workbench、PA 成长、盘前、启动和安装恢复测试。

```bash
python -m pytest -q tests/{test_chart_annotations,test_chart_evidence,test_chart_embedded_workflow,test_chart_switch_transport,test_tv_workspace_prototype,test_chart_review_round2,test_chart_review_round3,test_workspace_watchlist_ux,test_watch_history_refresh,test_store_update_compatibility,test_flows}.py
python -m pytest -q tests/test_store_restart_recovery.py tests/test_workbench.py tests/test_pa_growth_store.py tests/test_premarket_*.py tests/test_startup_*.py tests/test_installed_data_recovery.py tests/test_installed_schema_bridge.py
```

Node 两边各 8 个脚本通过：`workspace_controls`、`switch_regression`、`tools_regression`、`readout_layout`、`timeframe_regression`、`mtr_regression`、`live_regression`、`intraday_drawings`（运行 `node tests/chart_<名称>.cjs`）。修后版 `tools_regression` 保留第三轮新增的三个入口共用状态和载入外观断言，Python 定向集保留独立图表和多图的真实切股链路断言。

| 套件 | 基线 `1225bb8` | 修后工作树 | 对照 |
| --- | --- | --- | --- |
| Python 定向 | 207 通过、4 跳过、2 失败 | 212 通过、4 跳过、2 失败 | 新增 1 个副本回归通过，第三轮 4 个切股回归通过。失败集合逐项一致，均为 Tk 无显示会话。 |
| Linux 扩展 | 266 通过、20 跳过、26 失败 | 266 通过、20 跳过、26 失败 | 失败集合逐项一致。2 项 Windows 运行目录、18 项 Tk 无显示会话、6 项 Linux 缺少 `ctypes.windll`。 |

本地验证使用临时 Store、合成行情和前端替身。Windows 桌面真机、真实行情、长期使用与本轮 GitHub CI 待验。原工作树 Git 元数据只读，推送试探因 GitHub 代理不可达而失败。本轮改动保留在原工作树，并在临时克隆的同名分支提交，供 Lord 补推。
</details>

## 第二轮核查（2026-12-01）

按第二轮任务书的事实不符停工条款，在基线 `1225bb8` 暂停。交易员当前仍只能拖出原有的日历范围。本轮为 R2，预计涉及共享图表坐标、绘图与视图恢复。

### 与任务书不同的基线行为

- 任务书把趋势线、射线、通道线描述为共用 `view.futureSpace`。实际在 `prototype-interactions.js:839–844`，趋势线向右延伸时直接用像素边界 `plotRight`；在 870–873 行，水平射线也直接用 `plotRight`。通道线才使用 `view.end + view.futureSpace`，而且仅在两个锚点投影到不同 K 线时使用。930–935 行保留同根 K 线时的退化处理，只画两点线段，避免跨周期聚合后伪造斜率。若成功标准第 3 条也要求这种通道延伸到右缘，就会与现有跨周期契约冲突。
- TradingView 对标场景还包括把最后一根 K 线拖出左缘。Aplus 的渲染在视窗无真实 K 线时会清空图层、置空 `canvas._view` 并提前返回（519–526 行），时间轴和绘图也随之消失。若允许整屏未来区，现有留白和延伸机制不足以支撑这一状态。

### 验证与交付状态

基线 `node tests/chart_timeframe_regression.cjs` 通过，覆盖已确认未来日期的跨周期锚定和超界抛错。期望修改后被替换的原断言是第 100 行对日线索引 16 的抛错检查；本轮未替换该断言。① 缩放、② 完整绘图保存重开及撤销重做、③ 回放、④ 切股与分钟、⑤ 视图状态恢复均未做改后验证。生产代码无变更，未做渲染耗时前后对比、真实标的验收或桌面验收。

本地 HEAD 与缓存的 `origin/main` 均为 `1225bb8`。Git 元数据只读，无法更新引用或创建分支；本地 GitHub CLI 的代理连接也被沙箱禁止。本轮无提交、无 PR、无 GitHub CI。

## 2026-12-01 看图区未来空间第三轮交付（Lord 补完验收）

Codex 会话在第三轮执行中因虚拟机替换中断（09:16 CST），改动完整留在工作树；本节由 Lord 在工作树现状上补完验收、耗时对比与交付记录，前两轮核查节未动。

### 轴位生成方式与上限

`chart-coordinates.js` 新增 `futureAxis(last, timeframe)`：已确认日历（verified dates）仍是轴的第一段，日线已确认交易日到 2026-12-31 不变；超出已确认段之后，轴按显示周期步进外推——日线按工作日（周一至周五、每周 5 格）、周线按 7 天、月线按月末——计数上限到 9999 年，实际使用碰不到顶。`bounds()` 的 max 计入 `future.count`，拖拽上限不再由日历尽头决定；分钟轴同口径延伸。未来轴位只是坐标，不进 K 线数据、不参与 EMA20 与策略计算。

### 端点锚定在行情到达后的对位方式

画线端点按日期锚定保存。日期在已确认段内时走原有 rank 表对位；在未来段时由 `futureAxis` 的步进口径算出位置（日线 `offset(day)` 与已确认段连续衔接）。等那一天的真实 K 线到达、该日期进入已确认段后，同一日期改走 rank 表对位到那一天本身——锚的是日期，不是格子序号，所以线落在那一天上。

### 两处定案（Lord 2026-12-01 定，依据已定成功标准）

- 退化通道：跨周期聚合后两锚点落同一 K 线的通道没有可延伸的方向，保持现有两点线段渲染，不伸到右缘；有明确方向的趋势线/射线/通道线设了向右延伸的，伸进空白区画到绘图区右边缘（回归第 4 项实证到 exact plot edge）。
- 拖拽深度：本轮做到最新 K 线落在左半屏、右侧至少半屏空白；末根 K 线完全拖出左缘（整屏空白）不在本轮，留作后续跟进。

### 五种失败形态逐条

新增回归 `tests/chart_future_pan_regression.cjs`（生产渲染器＋Canvas 桩）5/5 通过：①拖出状态下滚轮缩放保持指针下日期不跳变（wheel zoom retains the date under the pointer in future space）；②未来区拖拽、返回与日期往返一致，视图状态保存后按同一 revision 恢复未来偏移（drag, return and dates beyond the calendar；saveViewState restores the future offset）；③回放不渲染未来 K 线实体、不使用未来 OHLC（replay never renders future bodies or uses future OHLC）；④切周期（daily/weekly/monthly/m5 在同一回归内逐一走拖拽与日期往返）与右延画线到右边缘均通过；⑤深拖偏移下限实证（offset 可达 -163 量级、最新 K 线仍在左半屏内）。另：9 个 Node 图表回归脚本全过；六文件 pytest 工作树 103 通过、4 跳过，基线（origin/main 1225bb8 的 /tmp 对照树）102 通过、4 跳过，差 +1 为新增的未来状态重开断言，无回退。

### 渲染耗时对比（同口径）

用同一回归的 benchmark 模式（APLUS_BENCHMARK=1，合成 720 根日线、Canvas 桩渲染器，9 组×300 帧取中位数）在基线与工作树各跑一遍：偏移 0：基线 1.8344 ms/帧 → 新版 1.4265 ms/帧；偏移 -11：1.7362 → 1.3347；偏移 -163：0.5885 → 0.3793。三个偏移下新版均不慢于基线，无回退。口径说明：这是 Node 桩渲染的 JS 渲染路径计时（正是本次改动触及的部分）；`tests/chart_feedback_probe.py` 需要真实 WebView2 窗口、Linux 虚拟机跑不了，整窗耗时留待真机确认时一并看。

### 交付状态

分支 `lord/chart-future-pan-r2-report`（含前两轮核查报告提交 8cc9419 与本轮代码提交）；与 PR #198（标注开关，同改 prototype-interactions.js）的合并顺序：先合 #198，本分支随后 rebase。Windows 桌面真机手感（拖到半屏空白、画延长线、保存重开、切换周期）待 Vance 更新桌面版后确认。

## 2026-12-01 PR #199 评审修改：重开图表按所属周期恢复视图

R2。按日线装载页面、恢复保存的周线再切日线时，启动阶段现在先切到保存周期，再应用该周期的窗口根数、偏移、价格缩放和价格中心。保存周期不可用时保留启动周期的默认视图。生产和原型启动共用这段恢复逻辑，正常切周期仍缓存各自的未来区视图。

### 红绿对照

`tests/chart_future_pan_regression.cjs` 新增「reopening a saved weekly view does not seed the daily view」。用生产的视图保存、同 revision 加载、顶层视图初始化、`applyProductionContext` 和 `switchProductionTimeframe`，在 Canvas/DOM 桩和合成日、周 K 线上复查。周线保存值按窗口根数、偏移、价格缩放、价格中心顺序为 `96 / -32 / 1.7 / 0.35`。

| 版本 | 重开后的周线 | 随后切到日线 |
| --- | --- | --- |
| 修复前 `b3475a2`（红） | 96 / -32 / 1.7 / 0.35 | 96 / -32 / 1.7 / 0.35 |
| 主线基线 `1225bb8` | 96 / -32 / 1.7 / 0.35 | 204 / 0 / 1 / 0 |
| 修复后（绿） | 96 / -32 / 1.7 / 0.35 | 204 / 0 / 1 / 0 |

本轮代码只改 `docs/prototypes/tv-workspace/prototype-interactions.js` 的初始化入口及新增 Node 回归。K 线数据、EMA20 与策略计算路径沿用原实现。已核对 `core/strategies/`、`frozen_manifest.json` 与 `1225bb8` 无差异。

### 图表回归

- 修复后 9 个 Node 图表脚本全过，包含新增的重开切日线和第三轮 5 项未来空间断言。主线现有 8 个 Node 图表脚本全过，新增重开断言单独对照同样通过。
- 六文件 pytest 沿用第三轮命令，覆盖 `test_chart_annotations.py`、`test_chart_evidence.py`、`test_chart_embedded_workflow.py`、`test_chart_switch_transport.py`、`test_intraday_drawings.py`、`test_tv_workspace_prototype.py`。修后 103 通过、4 跳过，主线 102 通过、4 跳过。失败集合均为空，跳过的 4 项均为相同的 Windows 专项。

### 渲染耗时

Node v24.22.1，`APLUS_BENCHMARK=1 node tests/chart_future_pan_regression.cjs`。沿用第三轮的合成 720 根日线和 Canvas 桩，每个偏移先热身 300 帧，再测 9 组 × 300 帧。修前、修后、修后、修前依次运行，再跑主线对照。以下为各次运行的中位数，单位 ms/帧。

| 版本 | 偏移 0 | 偏移 -11 | 偏移 -163 |
| --- | ---: | ---: | ---: |
| 第三轮记录主线 `1225bb8` | 1.8344 | 1.7362 | 0.5885 |
| 第三轮记录分支 `b3475a2` | 1.4265 | 1.3347 | 0.3793 |
| 本轮修前第 1 次 | 5.3177 | 5.6408 | 1.4002 |
| 本轮修后第 1 次 | 4.2648 | 4.6008 | 1.6677 |
| 本轮修后第 2 次 | 4.9332 | 7.9417 | 1.3331 |
| 本轮修前第 2 次 | 4.4161 | 4.3057 | 1.3879 |
| 本轮主线 `1225bb8` | 5.9904 | 6.2851 | 1.9960 |

本轮墙钟样本有波动，修后两个样本的 `-11` 中位数相差 3.3409 ms。当前环境的绝对耗时与第三轮历史值相差较大。逐字节核对确认 benchmark 使用的渲染、窗口、平移限位和时间轴函数与修前相同。初始化仍调用一次原有切周期路径，改动仅把保存视图的应用移到目标周期就绪后。Windows WebView2 整窗耗时与真实标的手感待桌面验收。

### Linux 扩展回归与交付

- 沿用本报告前文扩展 pytest 命令，在独立目录对照 `1225bb8` 与修后代码。两边均为 266 通过、20 跳过、26 失败。按测试 ID 排序比较，26 项失败逐项相同（2 项 Windows 路径预期、18 项 Tk 无显示、6 项 Linux 缺少 `ctypes.windll`）。
- 与 #198 的 `c245f87` 试合仅 `fix-report.md` 有内容冲突，图表代码可自动合并。合并时须保留双方有效记录。本轮报告在原文件末尾追加，原有 21,222 字节完整保留。
- 原工作树 Git 元数据只读且 Git 网络代理不可达。提交在同名分支的可写隔离副本生成，原工作树保留修改供 Lord 核对和补推。GitHub CI、真实行情和 Windows WebView2 人工验收待执行。
