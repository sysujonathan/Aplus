"""Read filesystem targets from Windows shell links without resolving or launching them."""
from contextlib import contextmanager
import ctypes as c
from uuid import UUID


class _GUID(c.Structure):
    _fields_ = [
        ('data1', c.c_uint32), ('data2', c.c_uint16), ('data3', c.c_uint16),
        ('data4', c.c_ubyte * 8),
    ]


def _guid(value):
    return _GUID.from_buffer_copy(UUID(value).bytes_le)


def _checked(result):
    if result < 0:
        raise OSError(f'Shell Link COM HRESULT 0x{result & 0xffffffff:08x}')
    return result


def _call(pointer, slot, argtypes, *args, result_type=c.c_long):
    address = c.cast(pointer, c.POINTER(c.POINTER(c.c_void_p))).contents[slot]
    return c.WINFUNCTYPE(result_type, c.c_void_p, *argtypes)(address)(pointer, *args)


@contextmanager
def _shell_link():
    ole = c.WinDLL('ole32')
    ole.CoInitializeEx.argtypes = [c.c_void_p, c.c_uint32]
    ole.CoInitializeEx.restype = c.c_long
    ole.CoCreateInstance.argtypes = [
        c.POINTER(_GUID), c.c_void_p, c.c_uint32, c.POINTER(_GUID), c.POINTER(c.c_void_p),
    ]
    ole.CoCreateInstance.restype = c.c_long
    ole.CoUninitialize.argtypes = []
    ole.CoUninitialize.restype = None
    initialized = ole.CoInitializeEx(None, 2)
    if initialized != -2147417850:  # RPC_E_CHANGED_MODE: use the existing COM apartment.
        _checked(initialized)
    shell, persist = c.c_void_p(), c.c_void_p()
    try:
        clsid = _guid('00021401-0000-0000-c000-000000000046')
        shell_id = _guid('000214f9-0000-0000-c000-000000000046')  # IShellLinkW
        _checked(ole.CoCreateInstance(c.byref(clsid), None, 1, c.byref(shell_id), c.byref(shell)))
        persist_id = _guid('0000010b-0000-0000-c000-000000000046')  # IPersistFile
        _checked(_call(shell, 0, (c.POINTER(_GUID), c.POINTER(c.c_void_p)),
                       c.byref(persist_id), c.byref(persist)))
        yield shell, persist
    finally:
        if persist.value:
            _call(persist, 2, (), result_type=c.c_ulong)
        if shell.value:
            _call(shell, 2, (), result_type=c.c_ulong)
        if initialized >= 0:
            ole.CoUninitialize()


def read_target(path):
    # IPersistFile.Load in read mode, then IShellLinkW.GetPath(SLGP_RAWPATH).
    # Do not call Resolve, read arguments, or invoke the target.
    with _shell_link() as (shell, persist):
        _checked(_call(persist, 5, (c.c_wchar_p, c.c_uint32), str(path), 0))
        target = c.create_unicode_buffer(32768)
        result = _checked(_call(shell, 3, (c.c_wchar_p, c.c_int, c.c_void_p, c.c_uint32),
                                target, len(target), None, 4))
        return target.value if result == 0 else ''
