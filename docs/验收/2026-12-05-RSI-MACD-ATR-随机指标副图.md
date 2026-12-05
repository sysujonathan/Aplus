# RSI、MACD、ATR 和随机指标副图验收

在桌面图表工作区选择活动图格，打开顶部「指标」菜单。依次开启所需指标。各副图共用 K 线时间轴，纵轴各自独立，可与成交量及比较副图同时使用。

| 指标 | 默认计算与参数 |
| --- | --- |
| RSI | 14 周期、收盘价、Wilder 平滑，默认 30 和 70 水平线 |
| MACD | 快线 12、慢线 26、信号 9，默认 EMA，主线与信号均可改为 SMA |
| ATR | 14 周期的真实波幅，默认 RMA，也可选 SMA、EMA 或 WMA |
| 随机指标 | 回看 14，%K 和 %D 默认各平滑 3 周期，默认 20 和 80 水平线 |

1. 双击副图或从右键菜单打开「指标设置」，修改周期和线色。十字线移入副图时，右侧读数取该时间对应的指标首要数值。MACD 的信号与柱值、随机指标的 %D 同时列在各自副图的末柱图例。
2. 切换日线、周线和已有分钟周期，确认同一图格保留设置并按新周期计算。关闭再打开图表，核对已保存参数。可从对象树显隐，或从副图右键菜单移除并撤销。
3. 进入历史回放，将截止日期推进几根 K 线。核对副图数值与图中已暴露的行情一致，未来 K 线不参与当前回放的计算或刻度。数据不足时显示空值。RSI 的平均涨幅和平均跌幅同时为零时显示 50。
4. 保持主图为日线，为 RSI 选择周线并勾选「等待高周期收盘」。十字线只在周线收盘位置有该周的读数，节假日休市周以交易日历确定收盘位置。取消勾选后，历史柱沿用此前已确认的数值。实时有数据源提供的未收盘周线时，末柱可显示该值。回放沿用截止时点以前的已确认值。选择低周期时，每根图表 K 线显示所属区间内末个已收盘的指标值。
5. 从「指标 → 指标模板」保存组合，修改任一指标设置，再应用模板。核对四个副图、计算周期、收盘确认、参数和线色。应用早期只含均线或成交量的模板时，副图随模板恢复为关闭。

指标使用图表已有的行情周期。尚未载入的周期显示状态提示。模板保存到本机，可在其他图格应用。RSI 背离、专用技术提醒和 TradingView 的预设指标组合仍待覆盖。

对标参考 [多周期指标](https://www.tradingview.com/support/solutions/43000591555-leveraging-multi-timeframe-analysis/)、[指标模板](https://www.tradingview.com/support/solutions/43000543048-what-are-indicator-templates/)、[RSI](https://www.tradingview.com/support/solutions/43000502338-relative-strength-index-rsi/)、[MACD](https://www.tradingview.com/support/solutions/43000502344-moving-average-convergence-divergence-macd-indicator/)、[ATR](https://www.tradingview.com/support/solutions/43000501823-average-true-range-atr/) 和 [随机指标](https://www.tradingview.com/support/solutions/43000502332-stochastic-stoch/)。
