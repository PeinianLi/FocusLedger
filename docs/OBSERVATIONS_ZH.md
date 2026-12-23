# 把流水、邮件和双屏记录放到同一天

[English](OBSERVATIONS.md) · [项目介绍](../README_ZH.md) · [CLI 手册](CLI_USAGE_ZH.md)

在项目目录的 Windows PowerShell 里执行。先导入一份虚构的 CSV，检查输出后再决定是否使用自己的导出文件。

```powershell
.\.venv\Scripts\python.exe -m focusledger observations import-bank checking .\statement.csv
.\.venv\Scripts\python.exe -m focusledger observations import-bank checking .\statement.csv --apply
.\.venv\Scripts\python.exe -m focusledger observations show --day 2026-12-31 --bank checking --mail school --screens
```

CSV 使用 UTF-8，表头如下。金额按收入正、支出负填写，不带货币符号和千位分隔。description 可省略。transaction_id 使用来源的稳定交易号。没有交易号时请先整理一份稳定编号，多次导入保持不变。

```csv
transaction_id,date,amount,currency,description
TX17,2026-12-31,-2000.00,CNY,合租对账
```

- 不接网银、不要求密码。预览只显示计数。加 --apply 才写入本机 bank/observations.sqlite3。每个账户使用不同别名。重复导入按别名和交易号去重，同一编号内容改变会拒绝整批。金额、币种及描述等记录内容经 Windows 当前用户 DPAPI 保护。账户别名、日期和交易编号衍生的索引可见。原始 CSV 需单独保管。
- 邮件可使用已有的 `python -m focusledger mail import school .\mail.mbox --folder inbox`。观察命令只读邮件时间和文件夹等元数据。截图只读本机已保存变化帧的时间与屏幕标识，不打开图片或外置归档。--mail 和 --bank 可以重复指定别名。未选择的源不加入结果。
- timed 按本地日期查询并按实际时刻排序。day_only 单列只有账单日期的流水，不推断午夜付款。unavailable 表示源文件缺失。某个别名返回空列表时应核对是否导入成功。无法从流水和截图时间相近直接推断动机。
- 显示结果包含私人数据，仅在本地查看。没有接入云模型、MCP 或看板。删除该别名的已存银行记录可执行 `python -m focusledger observations forget-bank checking --confirm`，原始 CSV 仍在。
