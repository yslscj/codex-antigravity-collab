"""Start the opt-in private Codex app server under a Windows normal-user token."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager

try:
    import msvcrt
    import ntsecuritycon
    import pywintypes
    import win32api
    import win32con
    import win32event
    import win32file
    import win32process
    import win32security
except ImportError:
    HAS_WINDOWS_SUPPORT = False
else:
    HAS_WINDOWS_SUPPORT = True


SOCKET_ENV = 'CODEX_PEER_PRIVATE_APP_SERVER'
SYSTEM32 = Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
SAFER_SCOPEID_USER = 2
SAFER_LEVELID_NORMALUSER = 0x20000
SAFER_LEVEL_OPEN = 1
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def socket_path(install_dir):
    return install_dir / 'state/private-app-server/control.sock'


def require_dependencies():
    if not HAS_WINDOWS_SUPPORT:
        raise ValueError('Private App Server needs Windows and pywin32 in the selected Python runtime.')


def websocket_client():
    try:
        from websocket import create_connection, WebSocketException
    except ImportError as error:
        raise ValueError('Install websocket-client in the Python environment used by codex-reader.') from error
    return create_connection, WebSocketException


@contextmanager
def control_connection(path, timeout):
    """Open a WebSocket over this user's Windows AF_UNIX endpoint only."""
    if not path.is_absolute() or not path.parent.is_dir():
        raise ValueError('Private app-server socket directory is unavailable.')
    prepare_directory(path.parent)
    connect_ws, websocket_error = websocket_client()
    # CPython on Windows can create AF_UNIX sockets but cannot marshal sockaddr_un.
    class UnixAddress(ctypes.Structure):
        _fields_ = [('family', ctypes.c_ushort), ('path', ctypes.c_char * 108)]

    encoded = os.fsencode(str(path))
    if len(encoded) >= 108 or b'\x00' in encoded:
        raise ValueError('Private socket path exceeds the Windows AF_UNIX path limit or contains NUL.')
    address = UnixAddress(1, encoded)
    winsock = ctypes.WinDLL('ws2_32')
    winsock.connect.argtypes = [ctypes.c_size_t, ctypes.POINTER(UnixAddress), ctypes.c_int]
    with socket.socket(1, socket.SOCK_STREAM) as stream:
        if winsock.connect(stream.fileno(), ctypes.byref(address), ctypes.sizeof(address)) != 0:
            raise ctypes.WinError(winsock.WSAGetLastError())
        stream.settimeout(timeout)
        try:
            ws = connect_ws('ws://localhost/', socket=stream, timeout=timeout,
                            suppress_origin=True, redirect_limit=0)
            try:
                yield ws
            finally:
                ws.shutdown()
        except websocket_error as error:
            raise OSError('Private app-server WebSocket connection failed.') from error


def prepare_directory(directory):
    require_dependencies()
    process_token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        user = win32security.GetTokenInformation(process_token, win32security.TokenUser)[0]
    finally:
        process_token.Close()
    acl = win32security.ACL()
    acl.AddAccessAllowedAceEx(win32security.ACL_REVISION, win32con.CONTAINER_INHERIT_ACE | win32con.OBJECT_INHERIT_ACE,
                              ntsecuritycon.FILE_ALL_ACCESS, user)
    descriptor = win32security.SECURITY_DESCRIPTOR()
    descriptor.SetSecurityDescriptorOwner(user, False)
    descriptor.SetSecurityDescriptorDacl(True, acl, False)
    descriptor.SetSecurityDescriptorControl(win32security.SE_DACL_PROTECTED, win32security.SE_DACL_PROTECTED)
    attributes = win32security.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR = descriptor
    try:
        try:
            win32file.CreateDirectory(str(directory), attributes)
        except pywintypes.error as error:
            if error.winerror != 183:
                raise
        if win32file.GetFileAttributes(str(directory)) & win32con.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('The private app-server socket directory cannot be a reparse point.')
        info = win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION
        existing = win32security.GetNamedSecurityInfo(str(directory), win32security.SE_FILE_OBJECT, info)
        dacl = existing.GetSecurityDescriptorDacl()
        if (existing.GetSecurityDescriptorOwner() != user or dacl is None or dacl.GetAceCount() != 1
                or dacl.GetAce(0) != acl.GetAce(0)
                or not existing.GetSecurityDescriptorControl()[0] & win32security.SE_DACL_PROTECTED):
            raise ValueError('The private app-server socket directory must belong only to the current Windows user.')
    except pywintypes.error as error:
        raise OSError('Could not secure the private app-server socket directory') from error


def installed_cli():
    command = "(Get-AppxPackage -Name OpenAI.Codex -ErrorAction Stop | Select-Object -First 1).InstallLocation"
    result = subprocess.run(
        [str(SYSTEM32 / 'WindowsPowerShell/v1.0/powershell.exe'), '-NoProfile', '-NonInteractive', '-Command', command],
        capture_output=True, text=True, timeout=15, creationflags=CREATE_NO_WINDOW, check=True,
    )
    directory = Path(result.stdout.strip())
    exe = directory / 'app/resources/codex.exe'
    if not re.fullmatch(r'OpenAI\.Codex_[\d.]+_x64__2p2nqsd0c76g0', directory.name) or not exe.is_file():
        raise FileNotFoundError('OpenAI Codex Desktop executable not found')
    return exe


def normal_user_token():
    api = ctypes.WinDLL('advapi32', use_last_error=True)
    api.SaferCreateLevel.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.LPVOID)
    api.SaferComputeTokenFromLevel.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, wintypes.LPVOID)
    api.SaferCloseLevel.argtypes = (wintypes.HANDLE,)
    level = wintypes.HANDLE()
    if not api.SaferCreateLevel(SAFER_SCOPEID_USER, SAFER_LEVELID_NORMALUSER, SAFER_LEVEL_OPEN, ctypes.byref(level), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        reduced = wintypes.HANDLE()
        if not api.SaferComputeTokenFromLevel(level, None, ctypes.byref(reduced), 0, None):
            raise ctypes.WinError(ctypes.get_last_error())
        token = pywintypes.HANDLE(reduced.value)
    finally:
        api.SaferCloseLevel(level)
    medium = win32security.ConvertStringSidToSid('S-1-16-8192')
    win32security.SetTokenInformation(token, win32security.TokenIntegrityLevel, (medium, 0x20))
    admin = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid)
    impersonation = win32security.DuplicateToken(token, win32security.SecurityIdentification)
    try:
        if win32security.CheckTokenMembership(impersonation, admin):
            raise RuntimeError('Refusing to start the app server with administrator membership')
    finally:
        impersonation.Close()
    return token


def ready(socket):
    if not socket.exists():
        return False
    result = subprocess.run(
        [str(SYSTEM32 / 'curl.exe'), '--noproxy', '*', '--unix-socket', str(socket), '--max-time', '1',
         '--silent', '--output', 'NUL', '--write-out', '%{http_code}',
         '-H', 'Connection: Upgrade', '-H', 'Upgrade: websocket', '-H', 'Sec-WebSocket-Version: 13',
         '-H', 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==', 'http://localhost/'],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=3, creationflags=CREATE_NO_WINDOW,
    )
    return result.stdout == b'101'


def start(codex_home, socket):
    exe = installed_cli()
    args = [str(exe), 'app-server', '--listen', 'unix://' + socket.as_posix()]
    env = {**os.environ, 'CODEX_HOME': str(codex_home)}
    for key in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
        env.pop(key, None)
    inherit = win32security.SECURITY_ATTRIBUTES()
    inherit.bInheritHandle = True
    with ExitStack() as handles:
        token = normal_user_token()
        handles.callback(token.Close)
        output = win32file.CreateFile(str(socket.parent / 'server.log'), win32con.GENERIC_WRITE, win32con.FILE_SHARE_READ,
                                      inherit, win32con.CREATE_ALWAYS, win32con.FILE_ATTRIBUTE_NORMAL, None)
        handles.callback(output.Close)
        receiver = win32file.CreateFile('NUL', win32con.GENERIC_READ, win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE,
                                        inherit, win32con.OPEN_EXISTING, 0, None)
        handles.callback(receiver.Close)
        startup = win32process.STARTUPINFO()
        startup.dwFlags = win32con.STARTF_USESTDHANDLES
        startup.hStdInput, startup.hStdOutput, startup.hStdError = receiver, output, output
        process, thread, pid, _ = win32process.CreateProcessAsUser(
            token, str(exe), subprocess.list2cmdline(args), None, None, True,
            win32con.DETACHED_PROCESS | CREATE_BREAKAWAY_FROM_JOB, env, str(codex_home), startup,
        )
        handles.callback(process.Close)
        handles.callback(thread.Close)
        for _ in range(12):
            if win32event.WaitForSingleObject(process, 250) == win32event.WAIT_OBJECT_0:
                raise RuntimeError(f'Codex app server exited with status {win32process.GetExitCodeProcess(process)}')
            if ready(socket):
                return pid
        raise TimeoutError('Private Codex app server did not respond')


def ensure_running(codex_home, socket):
    require_dependencies()
    if not socket.is_absolute():
        raise ValueError('Private app-server socket must have an absolute path.')
    prepare_directory(socket.parent)
    with (socket.parent / 'startup.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        try:
            if ready(socket):
                return None
            try:
                return start(codex_home, socket)
            except pywintypes.error as error:
                raise OSError('Could not start the private Codex app server') from error
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def main():
    socket = socket_path(Path(__file__).resolve().parents[1])
    try:
        if len(sys.argv) != 2:
            raise ValueError('Usage: private_app_server.py CODEX_HOME')
        ensure_running(Path(sys.argv[1]), socket)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        if sys.stderr is not None:
            print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
