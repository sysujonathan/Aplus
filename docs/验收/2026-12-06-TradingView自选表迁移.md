# TradingView 自选表分组与 TXT 迁移验收

右侧自选表名称菜单提供「新建分组」「导入 TradingView 自选表」和「导出 TradingView TXT」。原有 CSV 入口仍在三点菜单。

1. 导入含 `SSE:513000,SZSE:159570,###海外,BINANCE:BTCUSDT,CME_MINI:ES1!` 的 UTF-8 TXT，检查预览标的数和分组数。确认名称后自动切到新表，保留已有自选表、已关注标的的原顺序与备注。
2. 加入重复标的和 `HKEX:700`。确认预览分别显示合并重复与无法转换的标的，取消时没有任何新增关注或列表。继续导入时，只写入可识别的代码，重复标的保留第一次出现的位置。
3. 对新表进行搜索筛选后导出，检查 TXT 仍包含全表及其手动顺序。具名分组按首次出现顺序写出，未分组的标的写在第一组之前。将 TXT 导入 TradingView 查看标的与分组。
4. 导出包含北交所兼容代码的「全部关注」，确认会先列出无法转换的代码。选择取消时不生成文件；确认后导出其他已支持标的。
5. 两个窗口同时加载自选表时，先在另一窗口修改列表，再确认导入。版本冲突时不会写入任何新代码，重新读取后可再试。

6. 使用名称菜单创建空组，右键组标题重命名并上移或下移。拖动标的到另一组标题或其中一行，核对成员与顺序。点表头排序时，分组顺序保持固定。
7. 移除有成员的分组，确认标的移至未分组，仍在自选表中。导出含空组的列表并重新导入，检查空组及组顺序。

TXT 交换包括沪深交易所标的、币安 BTC/USDT 现货及 CME ES 主连。其余交易所的标的需有明确映射和对应行情入口后才能加入。TradingView 的 `BSE` 指孟买交易所，北交所的本地代码可继续使用 CSV。TXT 携带标的和分组。参考 [TradingView 自选表导入导出](https://www.tradingview.com/support/solutions/43000487233-how-to-import-or-export-a-watchlist/)、[分组导出说明](https://www.tradingview.com/support/solutions/43000771546-watchlist-advanced-view-mode/) 和 [分组分隔符示例](https://playthetrade.com/tradingview/tradingview-divide-a-watchlist-into-sections/)。
