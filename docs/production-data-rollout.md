# 生产数据上线与回滚

当前仅开放审阅。数据许可配置默认关闭，生产历史 D1 尚未导入，Actions 定时任务未启用。

## 许可复核（2026-12-05）

适用范围为本人非商业投资研究、仅本人登录的网页、公开仓库只含代码。官方条款已经覆盖的用途可直接使用。按来源与用途记录禁止、允许和有实质疑义的部分。

| 来源 | 已有个人用途依据 | 明确限制或实质疑义 |
| --- | --- | --- |
| QQQ、成分股行情（现存文件为 SIP） | Alpaca 通用条款把行情/API 纳入个人非商业使用。个人密钥可程序化查询其获准的数据，Paper Only 明列 IEX。本机实测已有 Paper 密钥请求 IEX QQQ 日线返回 HTTP 200，覆盖 2026-11-30 至 12-04 的 5 个交易日，读取后未保留行情。[Alpaca 通用条款](https://files.alpaca.markets/disclosures/library/TermsAndConditions.pdf)、[Paper Trading](https://docs.alpaca.markets/us/docs/paper-trading) | 通用条款限制为发布、分发或商业用途复制或传输数据，私用不能被自动归为公开分发。FAQ 说明部分用户可查询至少延迟 15 分钟的历史 SIP，UTP 也对延迟/日终数据在特定交付条件下免收订户协议，但 Paper Only 文档只授予 IEX，券商客户协议第 30 节还另列未经书面同意不得复制行情。仅凭旧 SIP 请求成功无法判断实际账户 entitlement，也不能直接放行现有 SIP 数据和 200 日缓存。IEX 是单交易所行情，不能替换已有 SIP 序列而仍标作 SIP 或综合收盘。[Alpaca FAQ](https://docs.alpaca.markets/us/docs/market-data-faq)、[客户协议第 30 节](https://files.alpaca.markets/disclosures/library/AcctAppMarginAndCustAgmt.pdf#page=16)、[UTP 政策](https://utpplan.com/DOC/Datapolicies.pdf#page=8) |
| VIX（Cboe 历史 CSV） | Cboe 网站条款允许范围内的个人非商业查看及保留版权声明的一份下载。[Cboe 第 2 节](https://www.cboe.com/terms) | 第 2 节明确限制除此以外的复制及电子存储，有许可或适用例外时另论。增量自动采集并入私有数据库超出已确认的一份下载范围。延时报价网页另有明确禁止自动提取的规则，该规则针对报价表，不能把它当成历史 CSV 本身的自动化禁令。[报价表页面](https://www.cboe.com/delayedquote/default.aspx) |
| 标普500、纳指100宽度 | 可阅览公开仓库。用有权使用的成员数据进行比较和计算可沿用本项目的算法。 | 现有历史名单源未找到明确授权条款。名单的特定编排及来源权利、日更使用、每个交易日的成员审计覆盖仍需分别核对。只显示计算比例降低暴露，但不自动解决处理名单或保留原始价格的问题。[名单仓库](https://github.com/thuningxu/sp500nq100)、[GitHub 许可说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-a-repository/licensing-a-repository) |

最小版本优先 QQQ 一项。先在实际 Alpaca 账户的订阅或协议页核对是不是 Paper Only、是否覆盖历史 SIP，以及适用的存储条款。若适用条款已覆盖使用方式，即可按指标导入，无需另申请批准。现有 IEX 个人读取可继续使用，生产存储仍需按实际账户条款判断。许可状态保留在现有 `config/update-sources.json` 中，不增加审批流程。生产凭证的动作顺序如下。

1. 在 GitHub 仓库 Settings → Environments 核对已配置的 `market-production`。当前已验证唯一部署规则为 Branch `main`，环境 Secrets 数量为 0，Actions 仍禁用。保护 `main`，禁止外部贡献者写入及不可信工作流变更直接进入主分支。生产凭证仅放在这个环境的 Secrets，不放到 Repository Secrets。可先配置人工审批作为手动验收屏障。参考 [GitHub 环境保护](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)。
2. 对生产 D1 写入，先核对 Token 可否限定到独立库。若只能使用账户级 D1 Edit，它可能覆盖其他项目的 D1，不能视为硬隔离。未明确处理该边界前不要把写 Token 放入 Actions。验收时所需环境 Secret 名称是 `CLOUDFLARE_ACCOUNT_ID`、`CLOUDFLARE_D1_DATABASE_ID`、`CLOUDFLARE_D1_WRITE_TOKEN`，以及 QQQ 用的 `APCA_API_KEY_ID`、`APCA_API_SECRET_KEY`。生产网页密码继续保存在 Worker Secret。
3. 对指定项目库应用迁移 0004，再部署同版本 Worker。对允许的指标在本地执行 `python3 scripts/d1_daily.py --local-oauth --history public/data/market.json --metric qqq`，替换为已获许可的指标。仅导入所选指标，不覆盖其他指标，逐批比较数据库回读和本地来源，再提交成功时间。重复导入应保持行数及回执不变。成分股缓存单独授权后按原 6 个 UTC 日切片导入，每片最多 20,000 条，按每条 3 次写入预留预算。读取或写入预计超过本项目共享保护线 450 万或 8 万即停止，平台 Free 硬上限仍有效。
4. 完成 VIX 及两项宽度的增量适配和缓存滚动清理后，才在受保护的主分支启用手动 Actions 验收。检查实际 D1 读写用量、标准 Linux runner、四项回执、重复运行、权限与异常情况下保留上次成功数据。公开日志不得包含行情行、凭证或其他数据库内容。
5. 手动完整验收通过后才添加 `cron: '0 20 * * 1-5'` 和 `timezone: America/New_York` 的 schedule 项。运行仍依赖交易日历和实际收盘时间过滤休市或过早触发。调度按时区处理夏令时，GitHub 可能延迟触发。参考 [schedule 文档](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)。

回滚时先停用工作流或移除定时触发，再撤销环境凭证。恢复上一版 Worker，保留 D1 附加表和已验证观测，避免因回滚代码删除历史。排查成功回执和共享额度后再恢复任务。
