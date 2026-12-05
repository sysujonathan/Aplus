# Issue #201 交付报告

## G12 动手前的键位冲突表

| 键位或场景 | 冲突核对与处理 |
| --- | --- |
| T / H / F / R | 趋势线 / 水平射线 / 斐波那契回撤 / 矩形。只处理无修饰键的首次按下。 |
| Ctrl+Z/Y、Alt+R、Alt+A、Ctrl+Shift+S、Ctrl+K | 保留现有分派。R 与 Alt+R 按修饰键区分。 |
| 方向键、Delete、Esc | 保留原路径。 |
| 日期和其他输入框、下拉框、可编辑区域、弹窗、输入法 | 单键跳过编辑区、弹窗和输入法组字。 |
| Windows / WebView2 系统键 | 跳过 Win/Meta、Alt、Ctrl、Shift 组合和功能键。F 与 F11 分开。 |

TradingView 的趋势线是 Alt+T，水平线是 Alt+H，水平射线是 Alt+J，斐波那契回撤是 Alt+F，矩形是 Alt+Shift+R。Aplus 按任务要求使用字母单键，H 对应现有的水平射线工具。 [TradingView 官方快捷键](https://in.tradingview.com/support/shortcuts/)

## 范围与基线

六件均在 `lord/tv-chart-bundle` 工作树，风险 R2，涉及 K 线横向坐标、绘图及键盘共用路径。生产加载入口仍是 `gui/chart_shell.py`。本机 `origin/main` 与 GitHub main 均为 `1225bb8415eff3387011e8450e7c3a6a2afd34c5`。基线用 `git archive origin/main` 展开在临时目录。Shell 直连 GitHub 的代理不可用，远端 SHA、Issue 和相邻 PR 状态通过 GitHub 连接器查证。代码留在工作树，未提交、推送或开 PR。 [Issue #201](https://github.com/sysujonathan/Aplus/issues/201)

用两份相邻 PR 的本地跟踪版本对共享文件做了只读三方比对。#198 的共享文件可自动合并。#199 与本单在时间轴渲染、视口构造处有两个文本冲突，时间轴可采用 #199 的日期读取方式，视口继续使用本单的精确横坐标和可调留白。#199 的未来轴位决定可拖范围，本单的边缘手势决定留白宽度，两件可并存。当前测试在 main 基线上进行，没有将两只 PR 的内容带入。 [PR #198](https://github.com/sysujonathan/Aplus/pull/198) · [PR #199](https://github.com/sysujonathan/Aplus/pull/199)

## 逐项核验

下表的测试命令从仓库根目录运行。所有 Windows 复验使用同一标的、周期、复权方式和截图比例。价格契约复验需用交互图与同口径快照图逐值核对 K 线 OHLC 和计划 Entry、SL、SL1、MM、2R，另核持仓、绘图及提醒原价。合成数据自验记录见下表，Windows 真实行情价格对拍仍待执行。

| 差距 | 交易员操作与文件 | 本地自验命令及结果 | Windows WebView2 截图／录屏 |
| --- | --- | --- | --- |
| G4 滚轮锚光标 | `prototype-interactions.js` 同步 K 线、EMA、时间轴、绘图和光标的横坐标，普通滚轮以光标为锚，Ctrl/Meta 以右边缘为锚。 | `node tests/chart_tools_regression.cjs` 通过。检查三个位置、半根 K 线舍入，未触及边界时横坐标误差小于 10⁻⁹。实际滚轮分派覆盖普通、Ctrl、Shift 及价格轴，价格轴仍优先。 | 在左、中、右选实体 K 线缩放前后叠图，覆盖缩入、缩出、连续滚轮及触控板。用 Shift 平移和价格轴滚轮复验旧路径。另录历史起点、已确认未来日历边界和回放截点。 |
| G6 惯性平移 | `index.html`、`prototype.css`、`prototype-interactions.js`。中下部视图工具栏开关默认开启，浏览器按图表身份记忆，快拖松手衰减到停。 | `node tests/chart_tv_bundle_regression.cjs` 通过。同一手势松手偏移为 53 根，开启快拖后停在 134.9823，慢拖、关闭和松手前停顿 80 ms 均停在 53。 | 录快拖、慢拖、拖完停一下再松手、关闭再拖、新拖动打断滑行。覆盖靠历史起点、右侧边界及滑行中切股或切周期。 |
| G7 十字光标弱磁吸 | `prototype-interactions.js`。现有磁铁开启后，十字线在距离 OHLC 不超过 6 CSS 像素时贴到最近值。纵向画线及读数统一。 | `node tests/chart_tv_bundle_regression.cjs` 通过。23 附近贴到 23，远离保持 21.8，关闭时保持 22.7，原始 OHLC 序列化字节一致。`node tests/chart_tools_regression.cjs` 通过，原绘图契约继续受回归覆盖。 | 同屏录开关、近价、远价以及留白处，分别核对开高低收。用已保存趋势线验证端点吸附与实际价格，覆盖高 DPI。 |
| G11 跳转到日期 | `index.html`、`prototype-interactions.js`。工具栏或 Alt+G 打开日期框。日／分钟定位当天首根或下一个可用交易日，周／月优先同一周期。早期行情复用既有分页，回放受截点约束。 | `node tests/chart_tv_bundle_regression.cjs` 通过。输入 2025-02-30 提示「请输入有效日期」，只提交一次即通过合成分页跳至 2025-02-25，并保持普通浏览模式。回放中晚于截点的日期被拒绝，回放索引保持原值。 | 截信号日落点及无效输入提示。录一次提交触发生产 IPC 补载早期日线，兼验休市日、分钟缺数据、周/月和回放截点。 |
| G8 右侧留白 | `index.html`、`prototype.css`、`prototype-interactions.js`。绘图区右边缘内侧 8 CSS 像素可拖，向左增大留白。Alt+R、重置按钮或双击时间轴恢复默认。 | `node tests/chart_tv_bundle_regression.cjs` 通过。拖动后留白 12 → 22，Alt+R 恢复 12，提示「右侧留白已恢复默认」。`node tests/chart_tools_regression.cjs` 测得最后一根 K 到价格轴的间距随留白增大，重置后恢复。 | 前后截图显示最后一根 K 与价签间距，核价签显示值。录边缘拖动、邻近价格轴拖动、缩放、取消拖动以及重置提示，兼验窄窗口。 |
| G12 单键绘图 | `prototype-interactions.js`。T 趋势线、H 水平射线、F 斐波那契回撤、R 矩形，复用原工具入口。 | `node tests/chart_tv_bundle_regression.cjs` 通过。验证四件工具及 Ctrl+Z/Y、Alt+R/A、Ctrl+Shift+S、Ctrl+K、方向键、Delete、Esc 的分派。覆盖编辑区、输入法组字、修饰键和按住重复事件。 | 录四个单键落点及旧快捷键，覆盖工作台搜索、截图、提醒和撤销／重做。分别在日期、绘图文字和中文输入法中确认输入保持正常。 |

重置指引同步到 `docs/prototypes/tv-workspace/README.md`、`docs/使用说明.md` 和 `docs/TradingView图表重构方案.md`。历史实机验收记录保留当时实测。留白属于当前图表页的视图状态。滚轮锚定受当前可用历史区间、回放及已确认日历的平移边界约束，触及边界时视图会夹紧。旧的 TradingView 实测文档记录当时普通滚轮靠右缩放，本次按 Issue 明示的产品决定对调 Aplus 滚轮行为。 [旧实测记录](../docs/TV真实操作差异对照.md)

## 测试与冻结校验

| 验证 | origin/main | 工作树 |
| --- | --- | --- |
| 全部 `tests/chart*.cjs` 逐个执行 | 8 个全过 | 9 个全过，新增六件套脚本 |
| 图表 Python 对照 | 287 通过、8 跳过、10 失败 | 287 通过、8 跳过、10 失败 |
| 最终代码的生产原型、分页、切股、跨周期绘图定向复跑 | — | 42 通过、4 跳过 |
| `verify_frozen()` | — | 通过，返回 `185541a4c226af123a36d113ca741c1b207a5413cd6fb6b4fd980381f0ff312c` |

Python 对照使用同一个 Python 3.12 虚拟环境。两边的失败名和跳过原因逐项相同。10 个失败均为 Tk 无法连接显示会话，使用 Xvfb 重试时两边仍同样失败。8 个跳过依赖 Windows 原生能力。定向复跑的 4 个跳过同样为 Windows 条件。最终代码的冻结目录和清单与基线逐字节一致。

```sh
for script in tests/chart*.cjs; do node "$script" || exit; done
xvfb-run -a python -m pytest -q -rs tests/test_*chart*.py tests/test_intraday_drawings.py tests/test_workspace_toolbar.py tests/test_tv_workspace_prototype.py
python -m pytest -q -rs tests/test_tv_workspace_prototype.py tests/test_chart_history_paging.py tests/test_chart_switch_transport.py tests/test_intraday_drawings.py
python -c 'from workbench.strategies import verify_frozen; print(verify_frozen())'
git diff --exit-code -- core/strategies frozen_manifest.json
git diff --check
```

价格校验覆盖合成 OHLC 原值、回放边界、绘图坐标与已有关联 Python 用例。正式行情、真实桌面长时间使用、GitHub CI 及人工合并验收尚待后续执行。

## 同口径性能对比

沿用 #199 的 `tests/chart_future_pan_regression.cjs` 中的 Canvas 桩基准。每边同一组 720 根合成日 K、1200×680 图表、初始可见 204 根。Node v24.22.1 固定到同一逻辑 CPU，按基线 → 工作树 → 工作树 → 基线串行执行。每场景先热身 300 帧，再测 9 组，每组 300 帧，取组均值的中位数。下表保留两轮数字，单位为 ms／帧。每项工作树的两轮均低于基线对应两轮。 [#199 基准](https://github.com/sysujonathan/Aplus/blob/2e11e16/tests/chart_future_pan_regression.cjs)

| 场景 | 基线两轮 | 工作树两轮 |
| --- | ---: | ---: |
| 完整渲染，偏移 0 | 1.7434 / 2.4738 | 1.1131 / 1.2441 |
| 完整渲染，偏移 −11 | 1.7601 / 1.7637 | 1.1474 / 1.1652 |
| 完整渲染，偏移 −163 | 0.7488 / 0.5818 | 0.4477 / 0.4484 |
| 平移计算和完整渲染 | 2.0027 / 1.9138 | 1.2300 / 1.4420 |
| 光标缩放计算和完整渲染 | 1.6317 / 1.7612 | 1.2119 / 1.4633 |

复现完整渲染时，从 #199 的提交提取探针，再分别传入基线和工作树绝对路径。偏移 −163 是探针直接注入的对照场景，保留原基准口径。两边的平移和缩放沿用相同探针、夹具及计时循环，初始偏移固定为 80。平移帧先恢复该偏移，再调用 `panViewFromGesture` 水平移动 32 CSS 像素，渲染一帧。缩放帧先恢复可见根数 204 和偏移 80，再调用 `zoomAround(.9, .57, false, true)` 同步渲染，基线仍按原整根偏移计算。

```sh
probe_dir=$(mktemp -d)
git show 2e11e16:tests/chart_future_pan_regression.cjs > "$probe_dir/bench.cjs"
APLUS_BENCHMARK=1 APLUS_CHART_SOURCE="<基线或工作树绝对路径>" taskset -c 3 node "$probe_dir/bench.cjs"
```

此结果测量生产图表 JavaScript 在 Canvas 桩上的计算和绘制调用。WebView2 原生合成、帧调度、触控板手感和真实行情长时操作仍须 Windows 复验。
