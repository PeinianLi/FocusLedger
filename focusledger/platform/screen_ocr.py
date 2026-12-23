"""On-demand Windows OCR for the local viewer. Image bytes only travel over stdin."""
from __future__ import annotations

import io
import os
import subprocess
from pathlib import Path


# Windows PowerShell 5 exposes WinRT without a pip dependency. Both image input
# and recognized output use anonymous pipes. Neither is part of the command.
_RECOGNIZE = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$convert = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetGenericArguments().Count -eq 1
} | Select-Object -First 1
function Get-OperationResult($op, $type) {
    $task = $convert.MakeGenericMethod($type).Invoke($null,@($op))
    $task.GetAwaiter().GetResult()
}
$lang = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages |
    Where-Object {$_.LanguageTag -like 'zh-Hans*'} | Select-Object -First 1
if ($lang) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
} else {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if (-not $engine) { exit 2 }
$raw = [IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($raw)
$mem = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer = [Windows.Storage.Streams.DataWriter]::new($mem)
$writer.WriteBytes($raw.ToArray())
$null = Get-OperationResult $writer.StoreAsync() ([uint32])
$null = $writer.DetachStream()
$mem.Seek(0)
$decoder = Get-OperationResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($mem)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Get-OperationResult $decoder.GetSoftwareBitmapAsync() ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Get-OperationResult $engine.RecognizeAsync($bitmap) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
foreach ($line in $result.Lines) { [Console]::WriteLine($line.Text) }
"""


def read_lines(image_bytes: bytes) -> list[str]:
    from PIL import Image

    # Windows may not have a native WebP decoder. Send a PNG in memory.
    with Image.open(io.BytesIO(image_bytes)) as image, io.BytesIO() as buf:
        image.save(buf, "PNG")
        png = buf.getvalue()
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(exe), "-NoProfile", "-NonInteractive", "-Command", _RECOGNIZE],
        input=png, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=18, check=True,
    )
    return [s.strip() for s in result.stdout.decode("utf8").splitlines() if s.strip()]
