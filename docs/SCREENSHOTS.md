# Windows screen capture and local playback

[Simplified Chinese](SCREENSHOTS_ZH.md) · [Project overview](../README.md) · [CLI guide](CLI_USAGE.md)

**First use.** Open **Sensors → Screenshots**. Check the display list, choose all displays or primary only and review the confirmation before enabling capture. The default is off, including for upgrades. Sampling runs only while the desktop collector runs. The all-displays setting also includes monitors connected later.

**After an upgrade.** Exit the old tray app and stop collection, then run `python -m focusledger tray` from the project folder. For a standalone collector, stop the old process and follow the [two startup commands](../README.md#start-the-collector-and-open-the-dashboard). Restart old dashboard servers too.

**Review.** Choose **Review local screenshots** from the tray or run the following command. Use the arrow keys to navigate, filter by monitor, click **Latest** to refresh or press Esc to close. The collector attempts to skip the visible viewer. Close any already displayed images yourself.

```powershell
python -m focusledger.services.screen_viewer
```

## What gets saved

- The collector rechecks the physical display layout each time, including scaling, negative coordinates and monitors added or removed. All-displays mode crops a single in-memory desktop image into separate frames. Primary-only mode captures the primary display directly.
- The default interval is 30 seconds. Options are 1, 5, 15, 30, 60 or 120 seconds. Capture and encoding count toward the interval. Slow cycles skip missed frames. The desktop collector's own interval can also limit sampling.
- Each display is compared to its last saved image using tiles of 16 × 16 pixels in a preview at most 640 pixels on its longest side. A static screen updates only the last observation time. Small changes can accumulate for five minutes. Large changes or edits across several tiles can trigger an earlier save. Sampling resumes with a new baseline after a privacy skip, a long gap or eviction. Short-lived details may be missed. An observation time does not measure how long you looked at a screen.
- Saved frames keep their aspect ratio and fit within 1,600 pixels on the longest side. Encoding prefers WebP quality 80 and falls back to JPEG quality 76. The viewer also handles older images. Windows DPAPI protects image bytes in `<data_dir>/screenshots/frames.sqlite3`. The data directory normally lives under `%LOCALAPPDATA%\FocusLedger`. Times, positions, dimensions, display IDs, sizes and settings remain visible. Other programs running as the same Windows user may decrypt images. A different account may be unable to open them.
- Model access is off by default. The optional on-device review below can use local frames. Images stay out of MCP, search, mail, HTML reports and automatic uploads. The dashboard has no raw image endpoint. Keep the screenshot folder out of shared backups and cloud drives.
- Capture skips pauses, lock screens, screen savers, recognized private windows and password managers, and idle periods of at least three minutes or a shorter configured threshold. Title checks can miss sensitive content. **Pause capture before working with passwords, payments or confidential material.** Other displays and notifications can be visible too.

## Read-only screen reviews

Enable capture and grant **Permissions → Screenshots → Read-only AI screen review** separately. Choose an installed local Ollama model with vision support such as `qwen3.5:9b` and use the visual recap shortcut in **AI Analysis**. The dashboard recognizes Chinese requests for today, yesterday, a daypart or a time range. The privacy switch revokes access without deleting captures.

The dashboard selects at most 12 cached frames from occupied five-minute intervals across displays. It skips marked absences and never queries the external archive. A separate local request receives downscaled images and fixed instructions with no tools. Another request combines observations by time of day. Expand the evidence to check each timestamp and display. Samples may miss short tasks, show private information or be misread. A visible window cannot establish attention, completion or duration.

Visual interpretations are temporary. They disappear on reload or after about ten minutes. Only the question and ordinary activity recap or a placeholder enter conversation history. No images or interpretations enter long-term memory, MCP or exports. Missing frames or a model without vision support produce a notice with no cloud fallback.

## Storage and deletion

The default shared limit is seven days or 2 GiB across all monitors. Choose 1, 3, 7 or 14 days and 256, 512, 1,024, 2,048 or 4,096 MiB, or 64 GiB. The oldest frames go first. Reducing a limit can evict images immediately. Capture skips when free space drops below 1 GiB. Transactions temporarily need extra disk space.

At 100 KiB per saved frame, two displays over eight hours at 30-second intervals would produce up to about 188 MiB a day or 1.28 GiB per week. Check actual usage on the dashboard. For one-second sampling with daily backups, consider seven days and 64 GiB.

- Pausing the desktop collector also pauses screen capture. A timed pause resumes enabled sensors when it ends.
- Turning off screenshots leaves activity metadata collection running. Retention still applies to stored frames.
- Stopping and clearing screenshots requires confirmation and clears the local frame table. Settings, open images, external backups and notes have their own lifetimes.
- The collector checks expiry roughly every 15 minutes while running and catches up after a restart. Clear frames before uninstalling if needed.

## Event review and local notes

In the viewer, select **Review events** to check foreground apps around frames in the preceding five minutes. Simultaneous displays count once. Matching uses the previous three seconds on this device and splits gaps longer than 150 seconds. The foreground app may be on a different display. These records cannot prove that you read a document or submitted a form.

Choose **Recognize text in this frame** for local Windows OCR on one frame. It prefers Simplified Chinese and falls back to an available user language. OCR text is for inspection. It neither runs instructions nor automatically populates a note. Closing a draft saves nothing.

Only **Save local note** saves the edited text (1–500 characters), time and frame reference. Windows DPAPI protects note text in `screenshots/event-notes.sqlite3`, a separate database without images. **Deleting or expiring frames leaves notes intact.** Delete individual notes in **Event notes**. Notes have no automatic expiry and stay out of chats, profiles, search and reports.

## Local replay

```powershell
python -m benchmarks.replay_screens --limit 120
```

The replay compares stored JPEG bytes with simulated WebP sizes by display. Already encoded WebP frames contribute to actual counts and encrypted storage totals. Re-encoding JPEGs cannot recover skipped frames or predict exact future storage. The script exports neither images nor text.

## Source code

[Display bounds](../focusledger/platform/screen_windows.py) · [Storage and change detection](../focusledger/services/screenshots.py) · [Sampling](../focusledger/agent/runner.py) · [Viewer](../focusledger/services/screen_viewer.py) · [Tests](../tests/test_screenshots.py)

Related APIs include [Pillow ImageGrab](https://pillow.readthedocs.io/en/stable/reference/ImageGrab.html), [Windows display enumeration](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-enumdisplaymonitors) and [CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata).

## Optional external archive

Installation leaves drives unbound and does not schedule archiving. After saving at least one local frame, check the target drive under the same Windows account. This example uses D. Adjust both the drive letter and root path if needed.

~~~powershell
Get-Volume -DriveLetter D | Format-List DriveLetter,FileSystemLabel,Size,UniqueId
~~~

Confirm the label, capacity and volume identity first. Keep the drive connected. The folder `FocusLedger\screenshots` at the volume root must not already exist.

~~~powershell
$volumeId = (Get-Volume -DriveLetter D).UniqueId
python -m focusledger.services.screen_archive bind --drive D:\ --volume $volumeId
python -m focusledger.services.screen_archive status
~~~

The initial sync can copy existing frames. For a daily check, add a Windows Task Scheduler task such as `FocusLedgerScreenArchive` running only when the current user is logged in. Set the program to the absolute path of the virtual environment's `python.exe`, arguments to `-B -m focusledger.services.screen_archive sync` and working directory to the project root. For example, run at 21:00, allow missed runs to catch up and prevent overlapping instances. Preserve any custom `FOCUSLEDGER_DATA_DIR`.

Sync copies new frames and updates last observation times. Both the volume identity and marker must match. Another drive using the same letter is skipped. Local capture continues when the drive is disconnected. Reconnection can recover only frames still in the local cache.

Run these from the project root. The archive viewer is read-only and disables local notes to avoid mixing frame IDs.

```powershell
.\.venv\Scripts\python.exe -B -m focusledger.services.screen_archive status
.\.venv\Scripts\python.exe -B -m focusledger.services.screen_archive sync
.\.venv\Scripts\python.exe -B -m focusledger.services.screen_archive view
```

The archive stores DPAPI-protected image bytes and visible indexes such as time, display and dimensions. Keep `D:\FocusLedger\screenshots\archive.sqlite3` in place. An absent drive reports `not-connected`. Each sync enforces 365 days or 1 TB (1,000,000,000,000 bytes), whichever comes first. It stops appending below 1 GiB of free space. With capture off, a connected sync still enforces retention but copies no new images. **Clearing the dashboard cache leaves archived copies and exported videos intact.** Exported MP4 files have no DPAPI protection.

Disabling the scheduled task also suspends its cleanup runs. After an upgrade, reopen the tray dashboard and refresh without starting a duplicate collector.

## Daily observations

Use `python -m focusledger observations show --day 2026-12-31 --screens` to inspect local change times without decrypting images. See [daily observations](OBSERVATIONS.md) to include mail or bank records.
