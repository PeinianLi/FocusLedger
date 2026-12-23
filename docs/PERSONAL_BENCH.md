# Personal backtesting and multiple mailboxes

[简体中文](PERSONAL_BENCH_ZH.md) · [Project overview](../README.md) · [CLI guide](CLI_USAGE.md)

Desktop backtesting asks how well earlier behavior predicts another day. Mail statistics track incoming and outgoing messages by account. They run independently. Starting desktop collection or opening the dashboard does not trigger an Outlook read.

## Connect through the dashboard

```powershell
python -m focusledger report
```

![Weekly counts for two fictional accounts in the Mail view](images/workspace-mail.png)

1. Sign in through classic Outlook on Windows. Open **Mail** (电子邮件) and allow **Manual access to classic Outlook** (手动访问经典版 Outlook). The default is off. Loading or refreshing the dashboard reads local counts.
2. Select **Add account** (添加账号). The menu lists Outlook names and existing aliases. Assign one alias to each store. Be mindful of account names during screen sharing.
3. Select 7, 14, 28 or 90 days. Choose **Sync all** (同步全部) or **Sync** (同步) for one row. Filter by alias to compare daily counts and four six-hour periods. The chart uses local calendar days including today. The CLI uses rolling windows, so the first day can differ. Changing filters does not retrieve missing days.
4. If an IMAP account is missing, check that Outlook mounted it as a distinct store and downloaded its messages. An eligible mounted non-Exchange store needs an email label and no local data-file path. Save your work before reopening Outlook if necessary.
5. In Permissions, disabling local mail history also blocks dashboard access to Outlook and account removal. To keep local counts, revoke only manual access. Removing an account requires its alias and deletes local records. CLI access is managed separately.

### Developer entry points

- [Sensor registry](../focusledger/services/sensors.py) defines status, summaries, detail and allowed actions. Use `Registry.register()` and declare permissions. Operations that change the same sensor are serialized within one dashboard process.
- [Dashboard API](../focusledger/server/app.py) exposes `GET /api/overview`, `GET /api/sensors`, `GET /api/sensors/mail?days=7` and `POST /api/sensors/{id}/{action}`. The loopback server validates Host and checks JSON content type and browser-supplied Origin for changes.
- [Workspace](../focusledger/server/static/workspace.js) lists registered sensors on the management and permissions pages. Specialized charts need their own components. [Activity and analysis](../focusledger/server/static/app.js) handles timelines, chat and snapshots.

## Connect one mailbox from the CLI

1. Add accounts to the same classic Outlook profile. Wait for Inbox and Sent Items to sync. The bridge uses the [Outlook Object Model](https://support.microsoft.com/en-us/outlook/getstarted/feature-comparison-between-new-outlook-and-classic-outlook).
2. Complete [Gmail](https://support.microsoft.com/en-us/outlook/getstarted/add-a-gmail-account-to-outlook-for-windows) authorization with Google, or use the Microsoft or organization sign-in for Microsoft 365 and Outlook.com. For [QQ Mail](https://support.microsoft.com/zh-cn/outlook/add-a-qqmail-account-to-outlook), configure the required services and client authorization code in Outlook. Keep credentials out of FocusLedger.
3. Leave classic Outlook running and list distinct delivery stores. The output can contain account names. Recognized stores shared across accounts are skipped.

```powershell
python -m focusledger mail outlook-list
```

Replace `CODE1` with the 16-character store digest shown in the `code` column. This identifies a local Outlook store. It is unrelated to the provider's login code.

```powershell
python -m focusledger mail link gmail CODE1
python -m focusledger mail sync --account gmail --days 7
python -m focusledger mail overview --days 7
```

## Add more accounts

Use one unique local alias per store, up to 48 lowercase letters, digits, hyphens or underscores, beginning with a letter or digit. Avoid email addresses. Two Gmail stores can be `gmail` and `gmail2`. Linking alone does not read message rows.

```powershell
python -m focusledger mail link school CODE2
python -m focusledger mail link qq CODE3
python -m focusledger mail link gmail2 CODE4
python -m focusledger mail sync
python -m focusledger mail overview
python -m focusledger mail brief school --days 7
```

- Run `mail sync` before `mail overview`. The default window is 28 days. Supported values for `--days` are 1–366. Expanding the summary period does not fill gaps.
- `empty_cache` means no entries were visible in either default folder. `read` counts scanned items and `added` counts new ones. Repeated EntryIDs do not increase totals. `unavailable` identifies an inaccessible account. Check `partial` for failed folders or more than 10,000 rows in a folder. Other accessible stores can still sync.
- `last_complete_outlook_read_utc` marks a completed local read. Offline or expired sessions may still expose old cached messages. Check the original client, renew login there and retry `mail sync --account school`. An organization may enforce [sign-in frequency](https://learn.microsoft.com/en-us/entra/identity/conditional-access/concept-session-lifetime).
- Changing account order within a profile keeps the binding. Recreating the profile or store may change its identifier. Verify the listed stores again before relinking.
- Counts cover visible default Inbox and Sent Items. Moves, deletion, filtering, forwarding and copies across accounts affect them. The local history retains prior observations. Counts cannot establish read status or pending tasks.

## Ask about mail

1. With classic Outlook signed in, open **Permissions → Mail**. Enable local mail history, manual Outlook access and read-only AI mail access. The last two default to off. Syncing counts alone does not grant message access.
2. Ask “What emails did I get yesterday?” in **AI Analysis**, or specify an alias such as `gmail2`. Lists show sender, subject and time. **Read this message** (读这封) retrieves a plain-text excerpt of up to 6,500 characters. Filtering common quotes, links and addresses can leave personal details behind.
3. For a conversation, ask about correspondence with a contact in one alias, including older notices they mention. Check direction, date and source number in the original cards. Confirm decisions, bills and deadlines in the original messages.
4. Authorized lists and excerpts work without a running model. Without permission or access to classic Outlook, only permitted local statistics are available. If an old tray process is running, start `python -m focusledger report` from another terminal to load new code.

Lists default to seven days, keyword queries to 30 and correspondence to 365. An explicit date or range may span up to 366 local days. Scans cover up to 10,000 rows per default folder. Matching relies mostly on contacts and subjects. Up to 60 direct matches can appear. Content questions can read excerpts from the first 10. To follow a reference to an older notice, the reader can check up to 32 additional candidates in the same account and select up to three references.

Mail questions do not open URLs or attachments, write to the mailbox, call activity tools or enter saved chat and long-term memory. The server keeps up to 20 recent analysis jobs in memory. Completed mail references expire on access after ten minutes. Removing an account or revoking permissions invalidates server references. Refresh to clear content already displayed. Model requests go to the local loopback service. Its logging behavior depends on your runtime.

### Compare two models on fictional mail

[mail_compare.py](../benchmarks/mail_compare.py) uses seven fictional questions and fixed evidence. It reads the generic prompt from source, keeps scoring criteria out of prompts and does not load personal mail, settings or activity. This experiment tests generation separately from live retrieval.

```powershell
python benchmarks/mail_compare.py --output "$env:TEMP\mail-local.jsonl"
# Optional paid run with fictional messages. Enter the key at the hidden prompt.
python benchmarks/mail_compare.py --deepseek --output "$env:TEMP\mail-cloud.jsonl"
```

The local default is `qwen3.5:9b` on port 11434. The optional comparison uses `deepseek-flash`. Both disable thinking, set temperature to zero and limit output to 1,400 tokens. Each result includes inputs, responses, timing and checks. Choose a new filename for each run. Inspect factual mismatches, uncertainty and references. One run per model is exploratory.

## Import without classic Outlook

Use authorized local exports with separate aliases.

```powershell
python -m focusledger mail import archive "D:\Exports\sent.mbox" --folder sent --preview
python -m focusledger mail import archive "D:\Exports\sent.mbox" --folder sent
python -m focusledger mail import archive "D:\Exports\inbox" --folder inbox
python -m focusledger mail brief archive
```

The importer accepts an EML file, a folder directly containing EML files or a traditional mbox file. Omit `--folder` for mixed exports to record `unknown` direction. Preview checks the current batch in memory without comparing it to stored rows. The importer uses the Date header and skips oversized headers and timestamps without a time zone. It scans mbox boundaries without parsing bodies or attachments. Reply headers only indicate references.

## Stored data and removal

- `mail/metadata.sqlite3` stores aliases, per-account random keys, store and message digests, direction, timestamps, import time and optional header flags. Ordinary Outlook sync takes item identifiers, message types and times. The metadata database excludes display names, raw addresses, subjects, bodies, attachments and credentials.
- These limits come from application code. Outlook's API has broader permissions. The database and reports have no extra application-level encryption. Keep them out of repositories, shared folders and public backups.
- `python -m focusledger mail forget school --yes` removes that alias, binding and history locally. The source mailbox, Outlook configuration, exports and backups remain. Revoke provider access separately.

## Backtest desktop history

```powershell
python -m focusledger profile-bench
python -m focusledger profile-bench --model qwen3:8b --holdout 14
python -m focusledger profile-bench --help
```

The first command runs offline rules. The second needs the requested model installed in local Ollama on the default loopback endpoint. It makes two independent requests per date. The default holdout is 14 eligible days. Use `--holdout 3` for a shorter sample (range 1–365) and `--before YYYY-MM-DD` to exclude that date and later days. Open the offline `report.html` printed by the command.

### Four prediction tasks per day

1. The read-only extract excludes window titles, paths and manual labels. It aligns app categories and attention weights by second in the collection time zone. Conflicts and unknown attention are omitted. Mixed devices, ambiguous time zones, less than 240 minutes of overlap or less than 60 weighted minutes disqualify the day. Missing days remain missing.
2. Predict each date using only the preceding 28 calendar days, including at least seven eligible days. Earlier holdout days can become history for later predictions. Score one point each for the peak period, main app category, weighted duration band and whether development tools reached 30 minutes. Duration cutoffs are 180 and 360 whole minutes.
3. Compare the last eligible day against majority votes from the last seven eligible days, the full window and similar weekdays or weekends. Optional local runs compare daily labels with frequency profiles. Inputs omit real dates, raw titles, emails and answers. Invalid or missing structured output counts as wrong.
4. Additional checks probe recent modes, unknown preferences, explicit preferences and negation, and unsupported guesses about occupation. Preference statements are synthetic. Manual annotations can be downloaded separately and stay out of automatic scores.

### Interpret a profile comparison

Compare accuracy, mean class recall, input length and per-day wins on identical dates. Overlapping histories from one person do not represent independent users. Check classification coverage if “Other” dominates. Evening activity alone does not establish a preference for evening work or interruptions.

Each run creates `benchmarks/footprints-v1/<run time>/` under the data directory. Inspect `manifest.json` for prompts and snapshot metadata, `days.json` for summaries, `inputs.json` for blind inputs, `gold.json` for targets, `trials.json` for outputs and `scores.json` for results. Keep all files private.

The desktop backtest currently excludes mail. For future comparisons, use only aggregates available before each prediction cutoff. Historical imports cannot establish what a live collector knew at the time.
