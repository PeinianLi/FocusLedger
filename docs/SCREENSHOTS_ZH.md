# Windows 本地截图与双屏回看

[English](SCREENSHOTS.md) · [项目介绍](../README_ZH.md) · [CLI 手册](CLI_USAGE_ZH.md)

**首次使用**　在看板打开「感知器管理 → 屏幕截图」，确认屏幕列表和采集范围，点击「开启本机截图」并阅读确认提示。新装和已有用户默认都关闭。桌面采集器运行时才会采样，开关和上限在本机持久保存。选择「所有屏幕」也会包含之后接入的显示器。只需要一个屏幕时选「仅主屏」。

**升级旧进程**　运行中的旧版托盘和采集器不会热加载 Python。先用托盘右键「退出并停止采集」，再从项目目录执行 `python -m focusledger tray`，打开新托盘里的看板。使用独立后台采集的用户可停止旧进程，再按 README 开头的两条命令启动。请同时重开旧版看板服务。

**回看**　从 Windows 托盘点「回看本机截图」，也可以在项目目录执行下面的命令。左右键翻页，选择屏幕可过滤历史，点击「最新」刷新，Esc 关闭。回看页可见时采集器会尝试跳过，已打开的图片需要手动关闭。

```powershell
python -m focusledger.services.screen_viewer
```

## 哪些内容会存下来

- 只在采集循环中工作，不运行额外自启服务。每轮重新枚举显示器，按物理像素处理缩放、负坐标和热插拔。所有屏幕模式在内存中获取一次虚拟桌面后分屏裁剪，不保留拼接图。仅主屏模式调用主屏抓取。
- 默认每 30 秒尝试一次。备选 1、5、15、30、60、120 秒。1 秒模式下，桌面采集周期也为 1 秒时，截图与压缩时间计入周期。工作过慢时跳过错过的帧，不排队补拍。桌面采集周期更长时受它限制。按屏与上次保存的画面比较。把预览图长边缩到最多 640 像素，每块 16 × 16 像素。静止时只更新观察时间。小变化累计到 5 分钟会保存，大面积变化或跨多个块的局部文字改动可提前保存。隐私跳过、长时间中断或旧帧已淘汰后重新记录。短暂操作和细小改动仍可能遗漏。最后观察时间不代表用户持续看着该屏幕。
- 每张图片等比缩至最长边不超过 1600 像素，优先 WebP 质量 80。缺少 WebP 编码支持时回退 JPEG 质量 76。旧图不会批量转换，可在同一回看器打开。图像字节由 Windows 当前账户 DPAPI 保护，直接写入独立的 `<data_dir>/screenshots/frames.sqlite3`，默认在 `%LOCALAPPDATA%\FocusLedger` 下。屏幕编号、采样时间、位置、尺寸、占用及偏好是明文元数据。DPAPI 无法阻止当前 Windows 用户下其他有权限的程序解密。迁移账户可能无法打开图片。
- 截图不进入大模型、MCP、搜索、邮件、HTML 报告或自动上传。本地看板仅提供状态和控制，不提供原图下载接口。移动数据目录或备份时请注意排除截图目录，避免存入云盘。
- 采集器暂停、连续空闲达到 3 分钟（若项目的空闲阈值更短则从短）、锁屏、屏保、部分可识别的隐私窗口、密码管理器等会跳过。依靠窗口标题的检测存在漏报和误报。操作密码、支付、病历或保密资料前请主动暂停。副屏中的信息和短暂弹窗也可能被录入。

## 存储预算与删除

默认最多 7 天、2 GiB，两个屏幕共享上限。保留天数可选 1、3、7、14，容量可选 256、512、1024、2048、4096 MiB 和 64 GiB。使用双屏 1 秒模式且每天备份一次时，推荐 7 天或 64 GiB。缩小设置会立即清理旧帧。达到上限时先清理最早的画面。可用空间低于 1 GiB 时跳过采样。数据库事务会临时占用额外空间。

假设每屏每帧 100 KiB，每天使用 8 小时，间隔 30 秒，双屏每天最多约 188 MiB 图片，7 天约 1.28 GiB。这里的 100 KiB 仅是估算，视频、照片、代码和静态文档的实际占用差异很大，查看看板上的实测用量更可靠。

- **暂停桌面采集** 同时暂停截图。定时暂停到期后，启用的截图会恢复。
- **停止截图** 单独关闭截图，不影响活动元数据。已存图片继续按保留期限清理。
- **停止并清空截图** 要求再次确认，关闭截图并删除截图表数据，保留空库及设置。已打开的回看窗口、系统备份和外部副本不会被远程抹除。
- 到期清理在采集进程运行期间约每 15 分钟检查一次，关闭进程期间没有独立清理服务。重新启动后会补做。卸载前如需清除，先用看板执行清空。

## 整理事件与本机笔记

回看时点「整理事件」，查看选中画面前 5 分钟内、各个截图时刻附近的前台应用。两屏同一时刻只算一次。只匹配本设备截图前 3 秒内的记录，间隔超过 150 秒即分开。前台应用可能在另一块屏幕，不能由此断定正在阅读、已经发送或完成提交。

可点「识别本张截图的文字」调用 Windows 本机 OCR。优先使用简体中文语言包，缺少时使用系统可用的用户语言。OCR 只供核对，不自动执行识别出的指令，也不会自动填入笔记。关闭草稿不会写入任何笔记。

仅点击「确认保存本机笔记」后才保存可编辑框内的文字（1–500 字）及对应时间和截图编号。正文由当前 Windows 用户的 DPAPI 加密，记录保存在独立的 `screenshots/event-notes.sqlite3`，不包含图片。**清空截图、图片过期或达到容量上限都不会删除笔记。** 在回看器的「事件笔记」中选择要删除的条目。笔记没有自动过期机制，不加入对话、长期画像、搜索或报告。

## 本机回放

```powershell
python -m benchmarks.replay_screens --limit 120
```

只读取最近的截图，分屏统计原图片与模拟 WebP 的字节数。已存 WebP 只计入实存数量和加密字节总数。模拟对已压缩的 JPEG 重新编码，不能还原之前丢弃的帧或推算精确的长期容量。脚本不导出图片和文字。

## 实现入口

[Windows 屏幕边界](../focusledger/platform/screen_windows.py) · [存储和去重](../focusledger/services/screenshots.py) · [采样时机](../focusledger/agent/runner.py) · [本机回看](../focusledger/services/screen_viewer.py) · [测试](../tests/test_screenshots.py)

参考 [Pillow ImageGrab](https://pillow.readthedocs.io/en/stable/reference/ImageGrab.html)、[Windows 多显示器](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-enumdisplaymonitors) 和 [CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)。

## 可选外置归档

外置归档是可选项。安装程序不会自动绑定硬盘或注册计划任务。未配置时 `status` 返回 `unbound`。先在本机开启截图并至少完成一次采样，再使用当前 Windows 账号执行以下操作。下面用 D 盘举例，其他盘符请同时替换两处。

~~~powershell
Get-Volume -DriveLetter D | Format-List DriveLetter,FileSystemLabel,Size,UniqueId
~~~

核对卷标、容量与目标盘。确认无误后，保持硬盘连接，在同一终端执行。目标卷根目录的 `FocusLedger\screenshots` 必须尚不存在，程序不会覆盖已有归档。

~~~powershell
$volumeId = (Get-Volume -DriveLetter D).UniqueId
python -m focusledger.services.screen_archive bind --drive D:\ --volume $volumeId
python -m focusledger.services.screen_archive status
~~~

绑定后首次同步可能复制已有截图。若需要每天自动检查，可在 Windows 任务计划程序新建当前用户登录时才运行的任务，例如 `FocusLedgerScreenArchive`。程序填项目虚拟环境中 `python.exe` 的绝对路径，参数填 `-B -m focusledger.services.screen_archive sync`，起始目录填仓库根目录。建议每天 21:00 触发，允许错过后补跑，不启动并发实例。若自定义了数据目录，请让任务使用同一 `FOCUSLEDGER_DATA_DIR`。

同步只复制新增图片并更新重复画面的最后观察时间。SSD 缓存仍按自身上限清理。目标卷标识和标记文件都必须匹配，同盘符的其他设备会跳过。拔盘不影响本机采样，下次连接后同步时只可补复制本机仍保留的帧。

在项目根目录运行下面的命令查看归档状态、主动同步或打开只读回看器。外置回看停用本机笔记按钮，以免混用两个库的截图 ID。

```powershell
.\.venv\Scripts\python.exe -B -m focusledger.services.screen_archive status
.\.venv\Scripts\python.exe -B -m focusledger.services.screen_archive sync
.\.venv\Scripts\python.exe -B -m focusledger.services.screen_archive view
```

归档只复制当前 Windows 账号保护的图像字节。截图时间、屏幕、尺寸等索引仍是明文。文件为 `D:\FocusLedger\screenshots\archive.sqlite3`，不要单独移动或改名。盘未接入时显示 not-connected。每次同步按 365 天或 1 TB（1,000,000,000,000 字节）先到的上限清理，SQLite 事务会临时使用额外空间。空间余量小于 1 GiB 时停止追加。截图关闭时不复制，归档清理仍会在连接时进行。**看板清空只影响本机缓存，不会清除已归档的副本或导出的 MP4。** 导出的视频不受 DPAPI 保护。

如已配置自动同步，可在 Windows 任务计划程序禁用或启用对应任务。禁用后自动清理也会暂停。若托盘正在使用旧进程，重新打开托盘看板后刷新页面。无需开启另一套采集器。

## 观察时间轴

用 `python -m focusledger observations show --day 2026-12-31 --screens` 检查本机变化帧的时间和来源，不解密图片。按需加入邮件和银行流水的方式见[单人观察时间轴](OBSERVATIONS_ZH.md)。
