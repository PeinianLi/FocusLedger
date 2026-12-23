# Compare bank, mail and screen records on one day

[Simplified Chinese](OBSERVATIONS_ZH.md) · [Project overview](../README.md) · [CLI guide](CLI_USAGE.md)

Run these examples from the project root in Windows PowerShell. Start with a fictional statement. Check the preview counts before adding `--apply`.

```powershell
.\.venv\Scripts\python.exe -m focusledger observations import-bank checking .\statement.csv
.\.venv\Scripts\python.exe -m focusledger observations import-bank checking .\statement.csv --apply
.\.venv\Scripts\python.exe -m focusledger observations show --day 2026-12-31 --bank checking --mail school --screens
```

Use UTF-8 and a stable transaction ID. Keep the same ID on subsequent imports, even if you generated it yourself. Use positive numbers for income and negative numbers for spending. Leave currency symbols and thousands separators out of the amount. The description is optional.

```csv
transaction_id,date,amount,currency,description
TX17,2026-12-31,-2000.00,CNY,Shared rent
```

- **Import.** FocusLedger reads an exported file without signing in to a bank. Only `--apply` writes to `bank/observations.sqlite3`. Use a different alias for each account. The alias and transaction ID identify duplicates. If the same ID has different content, the whole batch is rejected.
- **Storage.** Windows DPAPI protects the record contents, including amount, currency and description, for the current Windows user. The account alias, date and an index derived from the transaction ID remain visible. Protect the original CSV separately.
- **Choose sources.** To import a mailbox, try `python -m focusledger mail import school .\mail.mbox --folder inbox`. The observations command reads local mail timestamps and folder metadata. For screens it reads the display ID and time of each saved change, without opening images or external archives. Repeat `--mail` or `--bank` for multiple aliases. Omitted sources stay out.
- **Read the result.** `timed` contains entries ordered by local time. `day_only` keeps transactions with only a date separate. A transaction did not necessarily occur at midnight. `unavailable` means a source file is missing. Check the import if an alias returns an empty list. Nearby timestamps alone cannot explain why a payment happened.
- **Remove an account.** `python -m focusledger observations forget-bank checking --confirm` removes the stored records for that alias. The original CSV remains. Results are private and available only through the CLI. The dashboard, MCP and cloud models do not receive this output automatically.
