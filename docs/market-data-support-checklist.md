# 行情许可客服确认清单与本地增量

## 已核对的权限边界

[Alpaca Market Data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq) 区分了历史 REST 和 latest/Snapshot 等端点。显式使用 `feed=sip` 时，无实时订阅的历史查询须让 `end` 至少早于当前 15 分钟。实时 SIP、latest/Snapshot 的 SIP 数据需要相应订阅。未指定 feed 时由 Alpaca 选择，不能用默认值推定是 SIP。

[Alpaca JS SDK 的 Market Data 文档](https://alpacahq.github.io/alpaca-trade-api-js/market-data/#feeds-and-the-free-tier-delay) 说明 `paper` 只切换交易主机，行情 REST 和流仍走 Market Data 服务，权限由端点、行情 feed 和订阅决定。用了 Paper Trading 密钥不等于用的是模拟行情，也不等于拥有实时 SIP。另有 [Paper Trading 文档](https://docs.alpaca.markets/us/docs/paper-trading) 提到 Paper Only 账户的 IEX entitlement。请客服解释这句话对已支持历史 SIP 查询的账户是否另有限定。

本项目已有延迟历史 SIP 日线的实测证据，宽度继续使用同一 SIP 和拆股复权逻辑。过去返回 HTTP 200 证明端点在技术上可用；是否可将原价、成员窗口及衍生比例存到托管平台应根据适用条款分别判断。源代码开源，行情和名单留在本人控制范围内。

## 同一轮发给各来源的问题

- **Alpaca**（[Support](https://alpaca.markets/support)）。本人非商业研究使用已有 Paper 凭证查询美股历史日线，显式指定 SIP，结束时间距请求至少 15 分钟，无实时 SIP 或外部用户。请确认此账户的历史 SIP 权限、Paper Only 文档中 IEX 限制是否覆盖这类历史请求，以及实际适用协议和条款版本。请分别确认本机定时调用与计算、GitHub 托管 runner 临时处理、仅本人可访问的 D1 保存 QQQ 收盘和两项宽度，以及在 D1 滚动保存 200 个交易日的拆股复权成分股收盘。请指出保留上限、删除要求、展示标注及第三方处理限制。若券商客户协议第 30 节适用，请指出它对上述个人存储和处理的具体范围。
- **Cboe**（[Terms，第 2 节](https://www.cboe.com/terms)）。只询问 VIX 历史页的官方 CSV，不涉及延时报价网页。请分别确认是否允许本人定期程序化获取、只保存实际日终收盘到私有 D1、在仅本人登录的非商业研究页展示，以及相应频率、保留和来源标注规则。若 CSV 有独立条款，请提供链接。已有一份本地 CSV 的个人查看使用与持续自动入库分别判断。
- **成员名单来源**（[原仓库](https://github.com/thuningxu/sp500nq100)）。请维护者提供数据历史文件适用的许可与上游署名、再使用要求，或指向现有公告。确认本人本地计算和托管 runner 临时读取、以日期为准计算两指数的成员比例并在私有 D1 只保存比例及覆盖率。源名单不进入公开仓库。许可回复不能替代交易日成员变动的独立核验。

答复只需保存条款链接或适用段落及日期。没有额外书面批准本身不构成禁止。有现成条款覆盖用途时直接记录依据。以上为待确认问题，本项目未代发。

## 本地运行

`scripts/local_increment.py` 仅生成一个新目录，保留输入快照和缓存。VIX 可单独运行，读取已经取得的官方 CSV，按 VIX 自身日期水位追加到目标日，包括来源明确给出的非 QQQ 交易日。不自动获取 Cboe CSV。

```sh
python3 scripts/local_increment.py --baseline public/data/market.json \
  --day YYYY-MM-DD --vix path/to/already-obtained-vix.csv --out .local/increment-vix
```

宽度按交易日逐日追加。提供权威交易日历 JSON、两份当日有效的历史成分表、已知错误日期 JSON（无已知错误可用 `{}`），以及本轮真实审计覆盖截止日。`--episode-start` 默认采用现有归档的 2024-12-04 锚点。同一历史序列的 episode 锚点应保持一致。可同时加 `--vix`。

```sh
python3 scripts/local_increment.py --baseline public/data/market.json \
  --day YYYY-MM-DD --cache data/cache/constituent-closes.csv \
  --calendar path/to/exchange-calendar.json --members path/to/audited-members \
  --membership-blocks path/to/membership-blocks.json --membership-through YYYY-MM-DD \
  --bars path/to/recorded-sip-bars.csv --out .local/increment-breadth
```

`--bars` 回放真实的 SIP 拆股复权 episode CSV。要从获准使用的历史 SIP REST 读取，改用 `--fetch-sip`，在本地 shell 提供现有 Alpaca 凭证。任务在实际收盘一小时后才可计算，并限制 REST 结束时间，留出超过 15 分钟的延迟。先拉上一交易日与目标日两天，按重叠收盘校验复权基准，只对新 episode 或重叠不符的成员重拉 200 日窗口。两项宽度使用既有逐成员 100 个预期交易日规则，真实缺价照常计入覆盖率。输出的滚动缓存只保留最后 200 个日历交易时段，不修改原始归档。

完成后，若要在本机网页预览，可运行 `python3 scripts/import_history.py --input .local/increment-breadth/market.json --local`，再打开本机 Worker。下一次以该目录中的快照和缓存作为输入。超出成员审计日、缺少连续交易日或计算失败时，不生成成功快照。
