"""Windows Start shortcuts for user-selected Doom Anki names."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes as ct
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import uuid

_MARKER = "Managed by Doom Anki (app name)"
_APP_ID = "DoomAnki.Desktop"
_ANKI_LINKS = (Path("Anki.lnk"), Path("Anki/Anki.lnk"))


def validate_app_name(name: str) -> str:
    name = name.strip()
    reserved = re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", name.split(".")[0].rstrip())
    if not name or len(name) > 80 or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or reserved:
        raise ValueError("Enter a valid app name of 1–80 characters, with no filename punctuation or trailing period.")
    return name


def _guid(value: str):
    return (ct.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)


def _check(result: int) -> None:
    if result < 0:
        raise OSError(f"Windows shortcut operation failed (0x{result & 0xFFFFFFFF:08X}).")


def _method(interface, slot, returns, *arguments):
    table = ct.cast(interface, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
    return ct.WINFUNCTYPE(returns, ct.c_void_p, *arguments)(table[slot])


@contextmanager
def _release(interface):
    try:
        yield interface
    finally:
        _method(interface, 2, ct.c_ulong)(interface)


@contextmanager
def _shell_link():
    link = ct.c_void_p()
    clsid = _guid("00021401-0000-0000-C000-000000000046")
    iid = _guid("000214F9-0000-0000-C000-000000000046")  # IShellLinkW
    _check(ct.windll.ole32.CoCreateInstance(ct.byref(clsid), None, 1, ct.byref(iid), ct.byref(link)))
    with _release(link):
        persist = ct.c_void_p()
        iid = _guid("0000010B-0000-0000-C000-000000000046")  # IPersistFile
        query = _method(link, 0, ct.c_long, ct.c_void_p, ct.POINTER(ct.c_void_p))
        _check(query(link, ct.byref(iid), ct.byref(persist)))
        with _release(persist):
            yield link, persist


def _read_link(path: Path) -> tuple[str, str, str, str, str, int]:
    with _shell_link() as (link, persist):
        _check(_method(persist, 5, ct.c_long, ct.c_wchar_p, ct.c_ulong)(persist, str(path), 0))
        buffer = ct.create_unicode_buffer(32768)
        _check(_method(link, 3, ct.c_long, ct.c_wchar_p, ct.c_int, ct.c_void_p, ct.c_ulong)(
            link, buffer, len(buffer), None, 0))
        values = [buffer.value]
        for slot in (6, 8, 10):  # Description, working directory, arguments.
            _check(_method(link, slot, ct.c_long, ct.c_wchar_p, ct.c_int)(link, buffer, len(buffer)))
            values.append(buffer.value)
        index = ct.c_int()
        _check(_method(link, 16, ct.c_long, ct.c_wchar_p, ct.c_int, ct.POINTER(ct.c_int))(
            link, buffer, len(buffer), ct.byref(index)))
        return values[0], values[1], values[2], values[3], buffer.value, index.value


def _write_link(path: Path, executable: str, directory: str, arguments: str, icon: Path | None, icon_index: int = 0) -> None:
    with _shell_link() as (link, persist):
        for slot, value in ((20, executable), (7, _MARKER), (9, directory), (11, arguments)):
            _check(_method(link, slot, ct.c_long, ct.c_wchar_p)(link, value))
        if icon is not None:
            _check(_method(link, 17, ct.c_long, ct.c_wchar_p, ct.c_int)(link, str(icon), icon_index))
        _check(_method(persist, 6, ct.c_long, ct.c_wchar_p, ct.c_int)(persist, str(path), 1))


def _programs_folder(folder_id: str) -> Path:
    path = ct.c_wchar_p()
    shell = ct.windll.shell32.SHGetKnownFolderPath
    shell.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_void_p, ct.POINTER(ct.c_wchar_p)]
    _check(shell(ct.byref(_guid(folder_id)), 0, None, ct.byref(path)))
    try:
        return Path(path.value)
    finally:
        ct.windll.ole32.CoTaskMemFree(path)


def _set_app_id(path: Path) -> None:
    class PropertyKey(ct.Structure):
        _fields_ = [("fmtid", ct.c_ubyte * 16), ("pid", ct.c_uint32)]

    class PropVariant(ct.Structure):
        _fields_ = [
            ("vt", ct.c_ushort), ("reserved", ct.c_ushort * 3),
            ("text", ct.c_wchar_p), ("unused", ct.c_void_p),
        ]

    store = ct.c_void_p()
    get_store = ct.windll.shell32.SHGetPropertyStoreFromParsingName
    get_store.argtypes = [ct.c_wchar_p, ct.c_void_p, ct.c_int, ct.c_void_p, ct.POINTER(ct.c_void_p)]
    iid = _guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
    _check(get_store(str(path), None, 2, ct.byref(iid), ct.byref(store)))
    with _release(store):
        key = PropertyKey(_guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 5)
        value = PropVariant(31, (ct.c_ushort * 3)(), _APP_ID, None)
        set_value = _method(store, 6, ct.c_long, ct.POINTER(PropertyKey), ct.POINTER(PropVariant))
        _check(set_value(store, ct.byref(key), ct.byref(value)))
        _check(_method(store, 7, ct.c_long)(store))


def _launch_command(executable: str, programs: Path, backups: Path) -> tuple[str, str, str, str, int]:
    exe = Path(executable)
    if exe.is_file() and re.fullmatch(r"anki.*\.exe", exe.name, re.IGNORECASE):
        return str(exe), str(exe.parent), "", "", 0
    # Some Anki distributions start an embedded Python interpreter.
    common = _programs_folder("0139D44E-6AFE-49F2-8690-3DAFCAE6FFB8")
    for folder in (programs, backups, common):
        for path in folder.rglob("Anki.lnk"):
            target, _, directory, arguments, icon, icon_index = _read_link(path)
            if target and Path(target).is_file():
                return target, directory, arguments, icon, icon_index
    raise OSError("Could not find an installed Anki launcher.")


def update_start_shortcut(name: str | None, icon: Path | None, *, executable: str = sys.executable) -> None:
    if sys.platform != "win32":
        return
    if name is not None:
        name = validate_app_name(name)
    ole = ct.windll.ole32
    initialized = ole.CoInitialize(None)
    if initialized != -2147417850:  # COM already initialized with another apartment model.
        _check(initialized)
    try:
        _update_start_shortcut(name, icon, executable)
    finally:
        if initialized >= 0:
            ole.CoUninitialize()


def _update_start_shortcut(name: str | None, icon: Path | None, executable: str) -> None:
    programs = _programs_folder("A77F5D77-2E2B-44C3-A6A2-ABA601054A51")
    folder = programs / "Doom Anki"
    backups = Path(os.environ["LOCALAPPDATA"]) / "Doom Anki" / "Original Start shortcuts"
    managed = {path for path in folder.glob("*.lnk") if _read_link(path)[1] == _MARKER}
    target = None
    if name is None:
        for relative in _ANKI_LINKS:
            saved, original = backups / relative, programs / relative
            if saved.is_file() and not original.exists():
                original.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(saved, original)
    else:
        target = folder / f"{name}.lnk"
        if target.exists() and target not in managed:
            raise FileExistsError(f"A shortcut named {name!r} already exists in the Doom Anki Start menu folder.")
        launcher, directory, arguments, original_icon, icon_index = _launch_command(executable, programs, backups)
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=programs) as temporary:
            stage = Path(temporary) / "DoomAnki.lnk"
            _write_link(stage, launcher, directory, arguments,
                        icon or (Path(original_icon) if original_icon else None), 0 if icon else icon_index)
            _set_app_id(stage)
            stage.replace(target)
        for relative in _ANKI_LINKS:
            original, saved = programs / relative, backups / relative
            if original.is_file() and not saved.exists() and Path(_read_link(original)[0]) == Path(launcher):
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(original, saved)
    for old in managed - {target}:
        old.unlink(missing_ok=True)
    notify = ct.windll.shell32.SHChangeNotify
    for changed in (programs, programs / "Anki", folder):
        if changed.is_dir():
            notify(0x1000, 0x1005, ct.c_wchar_p(str(changed)), None)
    if target is not None:
        notify(0x2000, 0x1005, ct.c_wchar_p(str(target)), None)
