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

## Reconstruct events offline

Run from the repository root. The example uses four fictional observations and deterministic rules. It reads no ledger, invokes no model and opens no account.

```powershell
python -m scripts.event_demo
python -m scripts.event_demo --mask assistant
```

| Visible sources | Nodes | Edges | Candidate claims |
|---|---:|---:|---:|
| Chat, AI conversation, mail and photo | 4 | 3 | 1 |
| Chat, mail and photo | 3 | 1 | 0 |

The invitation leads to looking for a recipe. The recipe and a delivery are two possible inputs to the meal. Masking the AI conversation removes the recipe and its two incident edges. Only the delivery link remains. The photo input is a caption. This fixture tests the flow and cannot measure model accuracy.

1. Start with a single user's explicitly selected observations. The [adapter](../focusledger/services/timeline_events.py) accepts the output of `personal_timeline.show`. It keeps bank amounts and currencies, mail folder names, and display metadata. Preserve the separate `unavailable` list when reporting missing coverage. The adapter does not load message bodies or pixels.
2. [`extract_events`](../focusledger/services/events.py) filters by source and account before invoking the supplied extractor separately on each stream. An event cites records from its own stream. Record IDs are local to a stream. Event IDs must be unique across the graph.
3. `link_events` hands the linker labels, record references and observation times. It rejects unknown endpoints, duplicates, cycles and time contradictions. A date alone cannot establish a strict order within that day. A valid edge still needs independent evidence for its meaning. Observation time can differ from the time described in a message.
4. `profile_candidates` requires every claim to cite existing events. Claims stay in memory for review. The caller is responsible for keeping extractor output private and for creating isolated model contexts if models are used. This API does not grant account access or connect the graph to dashboard answers.

See the [example](../scripts/event_demo.py) and [contract tests](../tests/test_event_reconstruction.py).

## Extract event nodes locally

`events extract` runs Task 1 on demand. It reads the inputs you select and writes a JSON snapshot. It does not start collectors, infer links, update profiles or change dashboard answers.

Give each source and account a separate UTF-8 file. Use unique string IDs within each stream. For images, supply a text description. The example uses synthetic records.

```json
{"source":"Chat","records":[{"id":"c1","time":"2026-12-27T13:00:00-05:00","text":"Lunch was 18. Can you send me 9?"}]}
```

Save this file as `private/chat.json` and start the configured local Ollama model server. Run from the project root.

```powershell
python -m focusledger events extract --source chat@home=private/chat.json --zone America/New_York --out private/points.json
```

- Repeat `--source` to add streams. `--mask chat` skips all chat files before opening them. `--mask chat@home` skips only that account. Keep annotations and answers out of every record. Inputs only accept `source` (optional) and `records` containing `id`, `time`, `text`.
- Use ISO timestamps with offsets where possible. Supply `--year 2026` for inputs like `12-27 13:00:00`. A plain date keeps day precision. `--zone` resolves local times and day ordering. Use an explicit offset for ambiguous clocks.
- For an existing trusted local llama.cpp server, add `--llama-url http://127.0.0.1:18087 --model k2` with its actual port and model alias. Only loopback origins are accepted. You control the server's logging, network and GPU settings.
- Alternatively, use `python -m focusledger events extract --day 2026-12-27 --mail school --zone America/New_York --out private/day.json`. Select local aliases with `--mail` and `--bank`, or add `--screens`. The timeline adapter only supplies folder, amount/currency or display metadata and observation times. It cannot describe mail contents or screen pixels.

The [extractor](../focusledger/services/node_extraction.py) starts fresh contexts by source and account, with up to 48 records per request by default. Lower `--batch-size` for small contexts. It separates gaps of at least 15 minutes, date-only observations and recognized peer changes. For peer detection, set `--person` and use a sender or `sender → recipient` followed by U+3000 and the message. Independent singletons in a batch are described separately. Merged sessions are re-extracted in isolation. A long conversation may be split at a batch boundary.

`nodes` cite contiguous `refs` scoped to source and account. `start` and `asof` are the first and last observation times. IDs are local to this run. Check `audit` for batch cuts, repairs and retries, and `quoted_nodes` for short attributed transcripts used as labels. Check model descriptions and types against the evidence. A valid partition does not prove the text is accurate. Outputs may contain verbatim private data. Keep them under `private/`. Omitting `--out` prints the result to the terminal. Existing files are never overwritten.

### Compare segmentation modes

The CLI now defaults to `--granularity semantic`. Run the two commands on identical files with different output paths.

```powershell
python -m focusledger events extract --source chat@home=private/chat.json --zone America/New_York --person Sam --granularity rules --out private/rules.json
python -m focusledger events extract --source chat@home=private/chat.json --zone America/New_York --person Sam --granularity semantic --out private/semantic.json
```

- `rules` groups by day precision, pauses and peer changes. It never calls a model. Its labels are placeholders. It ignores inference batch limits.
- `semantic` starts with the same groups. It asks the local model to identify changes of intent inside each group. In a two-person transcript with at least three messages and an explicit sender/recipient arrow, a separate pass looks for a dispute, alternative and decision, or verification of a past expense followed by a new allocation. The model selects evidence positions. The program checks bounds, chronological order and speaker alternation before splitting. Ordinary replies may remain in the same node. When there is no verified pattern the model can still classify and split the segment. Long inputs can also cause technical cuts.
- `session` runs the previous batch extractor. Direct Python callers retain this default for compatibility. Pass `granularity="semantic"` to opt in.

Compare the source, account and ordered `refs`, since node IDs can change. Look for `semantic_split` in `audit` and inspect `split_before`, `types` and any supporting `evidence`. An `invalid_probe` indicates that a specialized reply could not be used. A `chunk_boundary` is a technical cut. Semantic refinement never joins sessions across peers. An acceptance records agreement, without establishing subsequent execution. This mode adds model calls and can miss implicit agreements.

### Link and query a frozen event graph

`events link` reads one labeled Task 1 file. The rules-only baseline has no semantic labels and cannot be linked. A separate call to `events ask` reads a saved graph in a new context. Both commands require a new output path. They do not change the observations or write to memory.

```powershell
python -m focusledger events link --points private/points.json --out private/dag.json
python -m focusledger events ask --dag private/dag.json --question "What changed in the plan?" --out private/answer.json
```

For llama.cpp add the same local `--llama-url` and `--model` to each command. One graph can combine accounts. Only include sources you agree to process together. The local model sees the observation ID, source, last observation time, type and label, which can contain a direct quote. It does not receive record references, account aliases, extraction audits, a reference graph, the question during linking, or a separate copy of the raw files.

For each node after the first, the [linker](../focusledger/services/event_linking.py) considers all earlier observations in a fresh request. Candidates are ordered by observation time, then start and ID. A tie-break does not establish causality. The model can select up to six direct parents across corroboration, updates, preparation, enabling, responses and settlement. The application rejects unknown, backward, self and duplicate links, validates the graph and records the topological order. Inspect `audit` for rejected proposals and retries. A valid DAG does not prove the relationships are true. Requests exceeding the local character budget fail without silently removing evidence. Use small snapshots.

For a controlled comparison, use `--view nodes` to omit links, `--view graph` (default) to include all nodes with link types and strengths, or `--view focus --focus E003` to keep just that ID and its directed ancestors and descendants. Use an actual ID from the saved graph. The answer records its visible IDs and graph hash. No view forwards the model's edge explanations as independent evidence. Keep all outputs private.

### Reconstruct a settlement

Use a small Chinese-language Task 1 snapshot to test one CNY transfer between two people. Replace both names and the receipt ID with values from the file.

```powershell
python -m focusledger events derive --points private/points.json --payer Alice --payee Bob --target E014 --out private/settlement.json
```

The local model identifies individual amounts, revisions, currency trades and earlier payments. Python applies a receipt only if a second record confirms the original and paid amounts and the match is unique. The model selects outstanding items before seeing the target transfer or later conversation. Python computes in integer fen and applies a proposed reduction only on evidence of acceptance.

Inspect `pre_transfer`, `trace`, `amounts`, `derived_nodes` and `derived_edges`. The output retains the input evidence and is private. It is a separate computation graph over Task 1 observations. Task 2 links are not used. A balanced result is a hypothesis. Check the underlying evidence, especially when a payment is ambiguous or an inferred reply is short. Use one short window with distinct times. This experiment handles one prior payment per item, one replaced item per revision and one subsequent adjustment. No money is moved and no ledger entries are changed.
