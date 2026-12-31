"""Read-only checks for the local timeline. Inspect handles without resolving account names."""

import ctypes as ct
from ctypes import wintypes as win
import os
import stat
import struct


_SYSTEM = "S-1-5-18"
_ADMINS = "S-1-5-32-544"
_OWNER_RIGHTS = "S-1-3-4"
_CREATOR_OWNER = "S-1-3-0"
# Generic read/execute, read control, synchronize, list, read EA, traverse and read attributes.
_READ_ONLY = 0xA01200A9


def _validate(user, owner, grants, *, directory, private):
    trusted = {user, _SYSTEM, _OWNER_RIGHTS}
    if directory:
        trusted.update((_ADMINS, _CREATOR_OWNER))
    if owner != user and not (directory and owner in (_SYSTEM, _ADMINS)):
        raise ValueError
    # Only outer directories may grant read or traverse access to other principals.
    allowed = _READ_ONLY if directory and not private else 0
    for trustee, mask in grants:
        if trustee not in trusted and mask & ~allowed:
            raise ValueError


def _check(handle, *, directory, private):
    api = ct.WinDLL("advapi32")
    free = ct.WinDLL("kernel32").LocalFree
    free.restype = win.HLOCAL

    def sid(pointer):
        text = win.LPWSTR()
        if not pointer or not api.ConvertSidToStringSidW(pointer, ct.byref(text)):
            raise OSError
        try:
            return text.value
        finally:
            if free(text):
                raise OSError

    def token_sid(kind):
        # The current process token pseudo-handle is borrowed. TOKEN_USER and TOKEN_OWNER
        # both start with a SID pointer. 128 bytes cover the header and maximum 68-byte SID.
        data = ct.create_string_buffer(128)
        if not api.GetTokenInformation(win.HANDLE(-4), kind, data, len(data), ct.byref(win.DWORD())):
            raise OSError
        return sid(win.LPVOID.from_buffer(data))

    owner, acl, descriptor = win.LPVOID(), win.LPVOID(), win.LPVOID()
    # SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    if api.GetSecurityInfo(win.HANDLE(handle), 1, 5, ct.byref(owner), None, ct.byref(acl), None,
                           ct.byref(descriptor)):
        raise OSError
    try:
        if not acl or not api.IsValidAcl(acl):
            raise ValueError
        user, holder = token_sid(1), sid(owner)
        # An elevated token can use Administrators as the default owner of its own files.
        if not directory and holder == _ADMINS and token_sid(4) == holder:
            holder = user
        sizes = (win.DWORD * 3)()  # ACL_SIZE_INFORMATION
        if not api.GetAclInformation(acl, sizes, ct.sizeof(sizes), 2):
            raise OSError
        grants = []
        for index in range(sizes[0]):
            ace = win.LPVOID()
            if not api.GetAce(acl, index, ct.byref(ace)) or not ace:
                raise OSError
            kind, _, size = struct.unpack("<BBH", ct.string_at(ace, 4))
            if kind == 1:  # ACCESS_DENIED_ACE cannot grant access.
                continue
            if kind != 0 or size < 16:  # Only ordinary ACCESS_ALLOWED_ACE is supported.
                raise ValueError
            mask = ct.c_uint32.from_address(ace.value + 4).value
            grants.append((sid(win.LPVOID(ace.value + 8)), mask))
        _validate(user, holder, grants, directory=directory, private=private)
    finally:
        if free(descriptor):
            raise OSError


def check_file(fd):
    import msvcrt
    _check(msvcrt.get_osfhandle(fd), directory=False, private=True)


def check_directory(path, info, *, private):
    import msvcrt
    kernel = ct.WinDLL("kernel32")
    kernel.CreateFileW.restype = win.HANDLE
    # READ_CONTROL | FILE_READ_ATTRIBUTES, share read/write, OPEN_EXISTING,
    # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT.
    handle = kernel.CreateFileW(str(path), 0x20080, 3, None, 3, 0x02200000, None)
    if handle == win.HANDLE(-1).value:
        raise OSError
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except BaseException:
        if not kernel.CloseHandle(win.HANDLE(handle)):
            raise OSError
        raise
    try:
        opened = os.fstat(fd)
        if (not os.path.samestat(opened, info) or not stat.S_ISDIR(opened.st_mode)
                or opened.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError
        _check(handle, directory=True, private=private)
    finally:
        os.close(fd)
