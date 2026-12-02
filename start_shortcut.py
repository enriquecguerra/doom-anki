"""Windows Start shortcuts for user-selected Doom Anki names."""

from __future__ import annotations

import base64
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

_MARKER = "Managed by Doom Anki (app name)"
_APP_ID = "DoomAnki.Desktop"
# A separate AppUserModelID prevents Start from collapsing the alias into Anki's entry.
_SHELL_SCRIPT = r"""
[Console]::InputEncoding = [Text.Encoding]::UTF8
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json
$ws = New-Object -ComObject WScript.Shell
$programs = [Environment]::GetFolderPath('Programs')
if (!$programs) { throw 'Windows Start menu folder is unavailable.' }
$folder = Join-Path $programs 'Doom Anki'
if ($data.operation -eq 'inspect') {
    $managed = @(Get-ChildItem -LiteralPath $folder -Filter '*.lnk' -File -ErrorAction SilentlyContinue | Where-Object {
        $ws.CreateShortcut($_.FullName).Description -eq $data.marker
    } | ForEach-Object FullName)
    $originals = @(
        foreach ($relative in @('Anki.lnk', 'Anki/Anki.lnk')) {
            $path = Join-Path $programs $relative
            if (Test-Path -LiteralPath $path -PathType Leaf) {
                @{relative=$relative;target=$ws.CreateShortcut($path).TargetPath}
            }
        }
    )
    @{folder=$folder;managed=@($managed);originals=$originals} | ConvertTo-Json -Compress -Depth 4
    return
}
$link = $ws.CreateShortcut($data.stage)
$target = $data.executable
$link.WorkingDirectory = Split-Path -Parent $target
if ((Split-Path -Leaf $target) -notmatch '^anki.*\.exe$') {
    # Some official Anki installs run Python behind the installed launcher.
    $original = $null
    foreach ($root in @($programs, [Environment]::GetFolderPath('CommonPrograms'))) {
        if (!$root) { continue }
        foreach ($file in (Get-ChildItem -LiteralPath $root -Filter 'Anki.lnk' -File -Recurse -ErrorAction SilentlyContinue)) {
            $candidate = $ws.CreateShortcut($file.FullName)
            if ($candidate.TargetPath -and (Test-Path -LiteralPath $candidate.TargetPath -PathType Leaf)) {
                $original = $candidate
                break
            }
        }
        if ($original) { break }
    }
    if (!$original) {
        foreach ($relative in @('Anki.lnk', 'Anki/Anki.lnk')) {
            $backup = Join-Path $data.backup $relative
            if (Test-Path -LiteralPath $backup -PathType Leaf) {
                $candidate = $ws.CreateShortcut($backup)
                if ($candidate.TargetPath -and (Test-Path -LiteralPath $candidate.TargetPath -PathType Leaf)) {
                    $original = $candidate
                    break
                }
            }
        }
    }
    if (!$original) { throw 'Could not find an installed Anki launcher.' }
    $target = $original.TargetPath
    $link.Arguments = $original.Arguments
    $link.WorkingDirectory = $original.WorkingDirectory
    $link.IconLocation = $original.IconLocation
}
$link.TargetPath = $target
if ($data.icon) { $link.IconLocation = $data.icon + ',0' }
$link.Description = $data.marker
$link.Save()
$link.TargetPath
"""


def validate_app_name(name: str) -> str:
    name = name.strip()
    reserved = re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", name.split(".")[0].rstrip())
    if not name or len(name) > 80 or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or reserved:
        raise ValueError("Enter a valid app name of 1–80 characters, with no filename punctuation or trailing period.")
    return name


def _run_shell(operation: str, **options: str) -> str:
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    encoded = base64.b64encode(_SHELL_SCRIPT.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        input=json.dumps(dict(options, operation=operation, marker=_MARKER)).encode("utf-8"),
        capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise OSError("Windows could not read or create the Start menu shortcut.")
    return result.stdout.decode("utf-8-sig")


def _set_app_id(path: Path) -> None:
    def guid(value: str):
        return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)

    class PropertyKey(ctypes.Structure):
        _fields_ = [("fmtid", ctypes.c_ubyte * 16), ("pid", ctypes.c_uint32)]

    class PropVariant(ctypes.Structure):
        _fields_ = [
            ("vt", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3),
            ("text", ctypes.c_wchar_p), ("unused", ctypes.c_void_p),
        ]

    def check(code: int) -> None:
        if code < 0:
            raise OSError(f"Windows could not set the shortcut app ID (0x{code & 0xFFFFFFFF:08X}).")

    ole = ctypes.windll.ole32
    initialized = ole.CoInitialize(None)
    if initialized != -2147417850:  # COM already initialized with another apartment model.
        check(initialized)
    try:
        store = ctypes.c_void_p()
        get_store = ctypes.windll.shell32.SHGetPropertyStoreFromParsingName
        get_store.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        check(get_store(str(path), None, 2, ctypes.byref(guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")), ctypes.byref(store)))
        table = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])
        try:
            set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PropertyKey), ctypes.POINTER(PropVariant))(table[6])
            commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(table[7])
            key = PropertyKey(guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 5)
            value = PropVariant(31, (ctypes.c_ushort * 3)(), _APP_ID, None)
            check(set_value(store, ctypes.byref(key), ctypes.byref(value)))
            check(commit(store))
        finally:
            release(store)
    finally:
        if initialized >= 0:
            ole.CoUninitialize()


def update_start_shortcut(name: str | None, icon: Path | None, *, executable: str = sys.executable) -> None:
    if sys.platform != "win32":
        return
    if name is not None:
        name = validate_app_name(name)
    state = json.loads(_run_shell("inspect"))
    folder = Path(state["folder"])
    managed = set(map(Path, state["managed"]))
    target = None
    programs = folder.parent
    backups = Path(os.environ["LOCALAPPDATA"]) / "Doom Anki" / "Original Start shortcuts"
    original_names = (Path("Anki.lnk"), Path("Anki/Anki.lnk"))
    if name is None:
        for relative in original_names:
            saved = backups / relative
            original = programs / relative
            if saved.is_file() and not original.exists():
                original.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(saved, original)
    if name is not None:
        target = folder / f"{name}.lnk"
        if target.exists() and target not in managed:
            raise FileExistsError(f"A shortcut named {name!r} already exists in the Doom Anki Start menu folder.")
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as temporary:
            stage = Path(temporary) / "DoomAnki.lnk"
            launcher = _run_shell("create", stage=str(stage), executable=executable,
                                  icon=str(icon) if icon else "", backup=str(backups)).strip()
            _set_app_id(stage)
            stage.replace(target)
        for entry in state["originals"]:
            relative = Path(entry["relative"])
            if relative in original_names and Path(entry["target"]) == Path(launcher):
                original = programs / relative
                saved = backups / relative
                if original.is_file() and not saved.exists():
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(original, saved)
    for old in managed - {target}:
        old.unlink(missing_ok=True)
    # Tell Start that the folder's contents or an existing shortcut changed.
    notify = ctypes.windll.shell32.SHChangeNotify
    for changed in (programs, programs / "Anki", folder):
        if changed.is_dir():
            notify(0x1000, 0x1005, ctypes.c_wchar_p(str(changed)), None)
    if target is not None:
        notify(0x2000, 0x1005, ctypes.c_wchar_p(str(target)), None)
