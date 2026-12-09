# Issue #244 · TickFlow 盘前退市档案核对

旧档案里的空退市日曾让科创板缺股挡住沪深主板日 K 更新。修复后，TickFlow 用证券档案逐只解释目录缺股。确认退市已在目标行情日生效后，目录更新继续，历史行情和关注记录保留。只要还有一只缺股待核对，候选活动目录和日期快照保持原样。

## 决策与范围

- 本地证券档案优先。若仍有缺股，仅尝试一次 BaoStock `query_stock_basic`，沿用独立子进程、连接锁、停止信号及 BaoStock 冷却。登录上限 5 秒，档案查询上限 15 秒，退出另有既有上限。目录一致或本地证据已足够时走原路径，免网络档案查询。价格来源仍为 TickFlow。BaoStock 查询超时或不可达时，可单独补入经核验的档案至当前运行目录 `directories/YYYY-MM-DD-basics.csv`，按实际档案日期命名后重试。
- 新查询的证据须对应同一证券代码，类型为股票、状态为退市，上市日和摘牌日有效，摘牌日不晚于目标行情日。旧目录有上市日时，还核对上市日一致。较新的本地档案可以证明更早已生效的退市。候选目录总数增加时仍逐只核对。
- 成功的同步子任务回执保留「已确认退市」、代码、档案日期和证据路径。现场查询取得的档案保存于 TickFlow 运行目录，文件名含 CSV 的 SHA-256。仍有缺股时，失败消息和事件标明「缺股待核对」、缺股代码、本地及查询档案日期和重试操作。
- R2。生产改动集中在 `workbench/readiness.py` 和 `workbench/tickflow_service.py` 的目录校验与回执。未修改 Store、策略或冻结文件，未触碰正式数据库。使用说明见 `docs/行情恢复与数据源.md`。

## 三项验收与证据

| Issue 验收项 | 本地结果 |
| --- | --- |
| 核对最新可追溯证据，已生效退市可更新目录，保留历史与关注 | 2026-10-27 口径档案留空，目录缺 `sh.688121`。档案查询返回 2026-12-04 已摘牌后，成功更新目录，断言「已确认退市」、档案日期、CSV 路径及 SHA-256。对照读取原退市股历史快照和关注记录。另验证 2026-12-08 的本地档案可证明 2026-12-07 行情日之前已生效的退市，且无需查询供应商。 |
| 在市、未来生效、无证据继续拦截，回执可区分 | 新目录总数增加时仍拦截在市、档案无该代码、摘牌日在目标日之后、查询失败、档案重复以及一只确认退市但另一只无证据六种情况。逐案比对活动目录、日期快照文件集合和字节，并核对目录日期未变、日 K 请求次数为零。目录一致组无需档案查询，仍进入主板日 K。 |
| 用旧档案复现并进入主板日 K 更新 | 调用真实 `Service.submit('premarket', …)` 及同步子任务。替身供应商记录实际进入 TickFlow 批次请求，仅收到沪深主板样本 `sh.600000`。生产同步写入该代码截至 2026-12-07 的日 K 快照。原版在目录校验处失败，批次请求为零。Windows 安装版验收待 Lord 执行。 |

真实资料独立核对。只读取了本机 2026-12-07 BaoStock 档案 CSV，共 9,067 条记录，SHA-256 为 `c926e98c15dd19fa6107c29f2e39ecc0764c7b98fb7c573f4fddeadc54692f2d`。`sh.688121` 的 `outDate` 为 2026-12-04，`type=1`、`status=0`。上交所公布终止上市决定，港交所通告列明 12 月 4 日生效。运行时按 BaoStock 档案逐代码判断，测试使用现场代码复现。[Issue #244](https://github.com/sysujonathan/Aplus/issues/244) · [上交所决定](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/announcement/listing/stock/c/c_20261127_10839297.shtml) · [港交所通告](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Circulars-and-Notices/Participant-and-Members-Circulars/SEHK/2026/cc_SEHK_CTCSC_187_2026.pdf#page=1)

## 测试命令

```bash
python -m pytest tests/test_readiness.py -q
xvfb-run -a python -m pytest tests/test_readiness.py tests/test_tickflow_scan_readiness.py tests/test_tickflow_integrity.py tests/test_premarket_flow.py tests/test_tencent_history.py -q -rs
python -m pytest tests/test_tickflow_integrity.py -k premarket_directory_refresh -q --tb=short
git diff --check
git diff --exit-code HEAD -- core/strategies frozen_manifest.json workbench/store.py
```

测试使用现有 Python 3.12 虚拟环境。选测覆盖目录保存、同步回执、盘前入口与共用过滤器的腾讯调用方。

| 检查 | 基线 `fc7e614` | 修复后 |
| --- | --- | --- |
| 必跑 `tests/test_readiness.py` | 包含于基线选测 | **12 passed，退出码 0** |
| 五文件选测 | 80 passed，4 skipped，4 warnings，29.90 秒，退出码 0 | **89 passed，4 skipped，4 warnings，28.86 秒，退出码 0** |
| 新增九组盘前回归，原样放到基线重跑 | 8 failed，1 passed，退出码 1。退市和较新本地档案组未进入日 K，拦截组缺少新回执，目录一致组已通过 | 九组通过，包含于五文件选测 |
| Git 差异检查 | — | `git diff --check` 通过，策略目录、冻结清单和 Store 对 HEAD 无差异 |

两次选测均无失败。四项跳过为 `test_tickflow_integrity.py:211` 的 Windows 原生 Tk 窗口及 `test_premarket_flow.py:402` 的三个 Windows Tk 布局用例。四条警告均为同样的 pandas resample 弃用提示。未运行全仓 pytest，本报告的失败集合对照仅覆盖上述五文件。

## 盘前首环节耗时

Linux 本机同进程交错运行基线和修复版，每组每版预热一轮、记录 11 轮，每轮使用新建的隔离 Store。目录模拟现场 5,583 → 5,584 只或保持 5,583 只，只有一个主板目标。档案使用本机真实 9,067 行 CSV，旧档案复现件将目标行的退市日清空并恢复在市状态。两个行情接口和策略扫描使用替身。计时取一键盘前回执的 `sync_seconds`，含目录核对、日 K 请求及快照入库。

| 输入 | 基线中位数 | 修复后中位数 | 结果 |
| --- | ---: | ---: | --- |
| 目录一致 | 163.96 ms | 169.96 ms | 两版均进入主板日 K，档案网络调用 0 次 |
| 本地档案已确认退市 | 165.14 ms | 162.10 ms | 两版均进入主板日 K，档案网络调用 0 次 |
| 旧档案缺退市日，新目录缺该股 | 44.75 ms | 186.58 ms | 基线提前拦截，修复后查询一次档案并保存主板日 K |

两条既有成功路径的样本区间重叠，目录一致组中位数慢 6.00 ms，本地已确认组中位数快 3.04 ms。此组样本不足以确认轻微差值是否稳定，也不足以判定真实联网首环节耗时验收通过。旧档案组修复后完成了额外工作，样本只给两天日 K，因此正常进入下载并写入后，子任务仍按既有质量规则显示「部分标的未就绪」。

## 交付与待验收

- GitHub 连接器回读 Issue 并确认远端 `main` 与 `fc7e614f85049eea40cd062a37f4ce2ec86c5e7d` 一致。本地 `git fetch` 因共享 Git 目录只读失败，`gh` 因沙箱代理限制失败。交付位于 `codex/issue-244-delisted-archive` 工作树，改动未提交、推送或创建 PR。由 Lord 独立复核后按「Aplus：改动摘要」提交并开 PR。
- 本机验证读了真实档案，行情和网络响应由替身提供。BaoStock 实时可达性、15 秒档案查询窗口能否覆盖安装版实际响应，以及正式主板日 K 耗时尚未实测。BaoStock 查询失败时继续保护目录，可用经核验的单独证券档案恢复。
- GitHub 必需 CI 和人工评审尚未开始。合并并发布新安装包后，Lord 用滞后档案副本在 Windows 上运行「一键盘前 → TickFlow → 沪深主板」。核对实际主板日 K 请求及目标日快照保存、后续阶段继续，以及子任务回执中的有效退市和档案日期。再做仍在市或无证据的对照，核对目录原字节和完整联网耗时。
