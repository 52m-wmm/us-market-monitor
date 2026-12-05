# 生产数据上线与回滚

当前仅开放审阅。数据许可配置默认关闭，生产历史 D1 尚未导入，Actions 定时任务未启用。

| 来源 | 待满足条件 |
| --- | --- |
| QQQ、成分股行情 | 核对实际订阅适用的市场数据协议。Alpaca 的 [Terms and Conditions](https://files.alpaca.markets/disclosures/library/TermsAndConditions.pdf) 有个人非商业使用依据，还要求适用的账户和第三方协议一并遵守。现有证据不足以确认 SIP 数据通过托管 runner 处理及保留在私有 D1。 |
| VIX | [Cboe 网站条款第 2 节](https://www.cboe.com/terms)允许特定个人用途下载一份，对其他复制和存储另有限制。需取得适用于日终自动获取和私有持久存储的明确许可，并确认增量接口。 |
| 标普500、纳指100宽度 | 需确认[历史名单](https://github.com/thuningxu/sp500nq100)的许可和每个目标日的审计覆盖，同时确认 Alpaca 成分股行情和缓存的权限。名单公开可见不足以解锁。 |

获得适用条款或书面许可后，在 `config/update-sources.json` 对对应来源单独记录证据和核验日期。保持其余来源 disabled。生产凭证的动作顺序如下。

1. 在 GitHub 仓库 Settings → Environments 新建 `market-production`。Deployment branches and tags 选择 Selected branches and tags，只添加 Branch `main`，不允许 tags 或 PR refs。保护 `main`，禁止外部贡献者写入及不可信工作流变更直接进入主分支。生产凭证仅放在这个环境的 Secrets，不放到 Repository Secrets。可先配置人工审批作为手动验收屏障。参考 [GitHub 环境保护](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)。
2. 对生产 D1 写入，先核对 Token 可否限定到独立库。若只能使用账户级 D1 Edit，它可能覆盖其他项目的 D1，不能视为硬隔离。未明确处理该边界前不要把写 Token 放入 Actions。验收时所需环境 Secret 名称是 `CLOUDFLARE_ACCOUNT_ID`、`CLOUDFLARE_D1_DATABASE_ID`、`CLOUDFLARE_D1_WRITE_TOKEN`，以及 QQQ 用的 `APCA_API_KEY_ID`、`APCA_API_SECRET_KEY`。生产网页密码继续保存在 Worker Secret。
3. 对指定项目库应用迁移 0004，再部署同版本 Worker。对允许的指标在本地执行 `python3 scripts/d1_daily.py --local-oauth --history public/data/market.json --metric qqq`，替换为已获许可的指标。仅导入所选指标，不覆盖其他指标，逐批比较数据库回读和本地来源，再提交成功时间。重复导入应保持行数及回执不变。成分股缓存单独授权后按原 6 个 UTC 日切片导入，每片最多 20,000 条，按每条 3 次写入预留预算。读取或写入预计超过本项目共享保护线 450 万或 8 万即停止，平台 Free 硬上限仍有效。
4. 完成 VIX 及两项宽度的增量适配和缓存滚动清理后，才在受保护的主分支启用手动 Actions 验收。检查实际 D1 读写用量、标准 Linux runner、四项回执、重复运行、权限与异常情况下保留上次成功数据。公开日志不得包含行情行、凭证或其他数据库内容。
5. 手动完整验收通过后才添加 `cron: '0 20 * * 1-5'` 和 `timezone: America/New_York` 的 schedule 项。运行仍依赖交易日历和实际收盘时间过滤休市或过早触发。调度按时区处理夏令时，GitHub 可能延迟触发。参考 [schedule 文档](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)。

回滚时先停用工作流或移除定时触发，再撤销环境凭证。恢复上一版 Worker，保留 D1 附加表和已验证观测，避免因回滚代码删除历史。排查成功回执和共享额度后再恢复任务。
