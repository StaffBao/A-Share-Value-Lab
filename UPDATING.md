# 怎样更新研究台

先看[工作台顶部](https://staffbao.github.io/A-Share-Value-Lab/)的收盘日，再看个股详情里的报告期。比如星期六有公司发年报，财报可以变，收盘价仍应标着星期五。两处日期都按实际取得的数据填写。

## 在 GitHub 运行一次

仓库维护者可以在 [Actions 的「更新收盘行情和财报」](https://github.com/StaffBao/A-Share-Value-Lab/actions/workflows/refresh.yml) 选择 **Run workflow**，保留 `main` 分支，再点运行。即使数据没变也想让 Pages 重新发布，可以勾选对应选项。无需把账号密码、行情密钥或私人令牌交给页面。

程序会把新数据写进 `index.html` 和 [data/status.json](data/status.json)，运行检查，确认有变化再提交。Pages 使用 `main` 根目录。工作流使用临时的仓库令牌提交后，会[主动请求重建 Pages](https://docs.github.com/en/rest/pages/pages#request-a-github-pages-build)，再从公开网址读回两个文件并核对 SHA-256。如果发布失败，查看 Actions 的失败步骤。仓库提交成功与网页已经更新是两回事。

## 定时配置

GitHub Actions 按北京时间在以下时段检查行情和财报，电脑关机也能运行。需要立即补查时，仍可手动运行。可在 [Actions 的定时运行记录](https://github.com/StaffBao/A-Share-Value-Lab/actions/workflows/refresh.yml?query=event%3Aschedule) 查看每次检查的结果。如果没有新数据，工作流不会生成新的数据提交。

| 预计时间 | 检查什么 |
| --- | --- |
| 周一至周五 17:17 | 当日收盘行情、市值、估值、分红和新财报 |
| 周一至周五 21:17 | 再查延迟的行情和当晚新入库的报告 |
| 每天 07:23 | 补查夜间及周末公告，股价沿用最近交易日 |

时间表达式按 UTC 填写。GitHub 可能延迟执行，公开仓库长期无活动时会停用定时运行，规则见 [GitHub Actions 的 schedule 说明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)。如果下载不完整，保留前一份可用文件。财报要等公开数据源入库，无法保证与公告同时出现。

## 本地复核

在项目根目录用 Python 3.10 或更高版本执行，不需要安装第三方库。

```sh
python tools/refresh.py --dry-run
python tools/refresh.py
python tools/refresh.py --verify
python tools/test_refresh.py
```

第一条只试算。第二条会重建本地网页及数据摘要。最后两条在断网时也能跑。对比已发布网页可执行 `python tools/check_site.py --once`。本地运行不会自行上传。

## 取数和核对

- [东方财富估值表](https://data.eastmoney.com/gzfx/list.html)提供沪深北证券的收盘价、总市值、市盈率和市净率。按日期向前查找最近交易日。正式收盘前不采用当天行情。网络失败、重复代码、日期混杂、分页条数变化或样本大幅减少都会停止写入。
- [分红送转](https://data.eastmoney.com/yjfp/)只计过去一年内已实施的除息，按之后的送转股调整每股派息。
- [资产负债表](https://data.eastmoney.com/bbsj/zcfz.html)、[现金流量表](https://data.eastmoney.com/bbsj/xjll.html)和[利润表](https://data.eastmoney.com/bbsj/lrb.html)按证券代码及报告期匹配，只用已披露的人民币报表。更正数据会重读。新报表未齐时保留上次可比期，缺项单列。金融企业的专用报表没有可比科目时不套用普通企业的债务公式。滚动利润按本期累计加上年全年、减上年同期计算，年报直接取全年值。
- 研究台继续使用原来的八项有息负债估算和固定资产折扣。对资产、负债和现金使用整数分核算。估值分位、月度历史、机构股东、指数成分和白马的多年指标保留在各自的历史日期。新增股票缺少原有历史资料时显示待核。
- [教学快照](https://staffbao.github.io/A-Share-Value-Lab/?sample=20261217)保存在同一个 HTML 的四份原始数据块里。更新前后会核对这些数据，因此以后仍能按 README 里的例子重算。

