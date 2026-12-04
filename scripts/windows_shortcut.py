"""Read/write Windows shortcuts using the Unicode Shell Link and PersistFile APIs."""
from contextlib import contextmanager
import ctypes as c
from pathlib import Path
import uuid

PTR = c.c_void_p
TEXT = c.c_wchar_p
GUID = c.c_ubyte * 16


def guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def startup_directory():
    path = c.create_unicode_buffer(260)
    c.OleDLL("shell32").SHGetFolderPathW(None, 7, None, 0, path)
    return Path(path.value)


def method(obj, slot, *argtypes):
    table = c.cast(obj, c.POINTER(c.POINTER(PTR))).contents
    return c.WINFUNCTYPE(c.HRESULT, PTR, *argtypes)(table[slot])


def release(obj):
    table = c.cast(obj, c.POINTER(c.POINTER(PTR))).contents
    c.WINFUNCTYPE(c.c_ulong, PTR)(table[2])(obj)


@contextmanager
def shell_link(path=None):
    ole = c.WinDLL("ole32")
    initialized = ole.CoInitialize(None)
    # A caller may already have selected another COM apartment.
    if initialized < 0 and initialized != -2147417850:
        raise OSError(f"COM initialization failed ({initialized})")
    link, persist = PTR(), PTR()
    try:
        create = c.OleDLL("ole32").CoCreateInstance
        create(c.byref(guid("00021401-0000-0000-C000-000000000046")), None, 1,
               c.byref(guid("000214F9-0000-0000-C000-000000000046")), c.byref(link))
        method(link, 0, PTR, PTR)(link, c.byref(guid("0000010b-0000-0000-C000-000000000046")), c.byref(persist))
        if path:
            method(persist, 5, TEXT, c.c_ulong)(persist, str(path), 0)
        yield link, persist
    finally:
        if persist:
            release(persist)
        if link:
            release(link)
        if initialized >= 0:
            ole.CoUninitialize()


def read(path):
    with shell_link(path) as (link, _):
        buf = c.create_unicode_buffer(32768)
        method(link, 3, TEXT, c.c_int, PTR, c.c_ulong)(link, buf, len(buf), None, 4)
        target = Path(buf.value)
        method(link, 10, TEXT, c.c_int)(link, buf, len(buf))
        arguments = buf.value
        method(link, 6, TEXT, c.c_int)(link, buf, len(buf))
        return target, arguments, buf.value


def write(path, target, arguments, working_dir, owner):
    with shell_link() as (link, persist):
        for slot, value in [(20, target), (11, arguments), (9, working_dir), (7, owner)]:
            method(link, slot, TEXT)(link, str(value))
        method(persist, 6, TEXT, c.c_int)(persist, str(path), 1)
