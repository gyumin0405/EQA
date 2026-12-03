"""Desktop launcher: open the EQA app on the code as it is now on disk.

Run with the venv's pythonw.exe so no console window appears (the shortcuts made by
make_shortcut.py do this). Before opening the browser (2026-11-11, the user: the shortcut kept
showing an old build):
- the screens are rebuilt (npm run build) when frontend/ changed after the last build;
- a running server is restarted when the backend code changed after it started, or when it was
  not started by this launcher (then which code it runs is unknown). Agent runs in progress are
  stopped by a restart; the app marks them interrupted when it starts again.
`--stop` ends the server listening on the app port. Server output goes to data/server.log,
build output to data/build.log.
"""
import ctypes
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = 'http://127.0.0.1:8765'
PID_FILE = ROOT / 'data' / 'server.pid'
STAMP_FILE = ROOT / 'data' / 'server.stamp'   # the backend's code stamp the running server started with
LOG_FILE = ROOT / 'data' / 'server.log'
BUILD_LOG = ROOT / 'data' / 'build.log'
FRONTEND = ROOT / 'frontend'
WAIT_SECONDS = 30
BUILD_SECONDS = 300
HIDDEN = subprocess.CREATE_NO_WINDOW


def newest(paths):
    """The latest modification time among files (directories are searched), 0 when none."""
    times = [0.0]
    for path in paths:
        if path.is_dir():
            times += [f.stat().st_mtime for f in path.rglob('*') if f.is_file() and '__pycache__' not in f.parts]
        elif path.exists():
            times.append(path.stat().st_mtime)
    return max(times)


def backend_stamp():
    return '%.0f' % newest([ROOT / 'backend' / 'eqa', ROOT / 'backend' / 'pyproject.toml'])


def frontend_stale():
    built = FRONTEND / 'dist' / 'index.html'
    if not built.exists():
        return True
    sources = [FRONTEND / 'src', FRONTEND / 'index.html', FRONTEND / 'package.json', FRONTEND / 'package-lock.json',
               FRONTEND / 'vite.config.ts', FRONTEND / 'tsconfig.app.json', FRONTEND / 'public']
    return newest(sources) > built.stat().st_mtime


def build():
    """Rebuild the screens. (ok, message)."""
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    if not npm:
        return False, '화면을 새로 빌드하려면 Node.js(npm)가 필요합니다.'
    with open(BUILD_LOG, 'wb') as log:
        try:
            done = subprocess.run([npm, 'run', 'build'], cwd=FRONTEND, stdout=log, stderr=log,
                                  stdin=subprocess.DEVNULL, timeout=BUILD_SECONDS, creationflags=HIDDEN)
        except subprocess.TimeoutExpired:
            return False, '화면 빌드가 %d초 안에 끝나지 않았습니다.' % BUILD_SECONDS
    if done.returncode != 0:
        return False, '화면을 빌드하지 못했습니다.'
    return True, ''


def running():
    try:
        with urllib.request.urlopen(URL + '/api/health', timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def notify(message, flags=0x10):
    ctypes.windll.user32.MessageBoxW(0, message, 'EQA', flags)


def listening_pid():
    """PID of whatever listens on the app port (covers a server not started by this launcher)."""
    out = subprocess.run(['netstat', '-ano', '-p', 'TCP'], capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    for line in out.decode('ascii', 'ignore').splitlines():   # the header is in the console's code page
        parts = line.split()
        if len(parts) >= 5 and parts[1] == '127.0.0.1:8765' and parts[3] == 'LISTENING':
            return parts[4]
    return None


def start():
    (ROOT / 'data').mkdir(exist_ok=True)
    stamp = backend_stamp()   # taken before starting, so an edit made meanwhile counts as newer
    python = ROOT / '.venv' / 'Scripts' / 'python.exe'
    log = open(LOG_FILE, 'ab')
    proc = subprocess.Popen(
        [str(python), '-X', 'utf8', '-m', 'eqa.web'], cwd=ROOT / 'backend',
        stdout=log, stderr=log, stdin=subprocess.DEVNULL,
        # Not DETACHED_PROCESS: that makes the venv's python.exe open its own console (a Windows
        # Terminal window). CREATE_NO_WINDOW gives it a hidden one that outlives this launcher.
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    PID_FILE.write_text(str(proc.pid))
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if running():
            STAMP_FILE.write_text(stamp)
            return True
        if proc.poll() is not None:
            return False
        time.sleep(0.3)
    return False


def stop():
    """End the server and its child processes. True if one was running."""
    pid = listening_pid()
    PID_FILE.unlink(missing_ok=True)
    STAMP_FILE.unlink(missing_ok=True)
    if not pid:
        return False
    subprocess.run(['taskkill', '/PID', pid, '/T', '/F'], capture_output=True, creationflags=HIDDEN)
    deadline = time.monotonic() + 10   # the port is free before a new server takes it
    while listening_pid() and time.monotonic() < deadline:
        time.sleep(0.2)
    return True


def server_stale():
    """A running server started on older backend code, or by something other than this launcher."""
    started = STAMP_FILE.read_text().strip() if STAMP_FILE.exists() else None
    return started != backend_stamp()


def main():
    if '--stop' in sys.argv:
        notify('서버를 껐습니다.' if stop() else '실행 중인 서버가 없습니다.', 0x40)
        return
    (ROOT / 'data').mkdir(exist_ok=True)
    if frontend_stale():
        ok, why = build()
        if not ok:
            notify(f'{why}\n로그: {BUILD_LOG}')
            return
    if running() and server_stale():
        stop()
    if not running() and not start():
        notify(f'서버를 시작하지 못했습니다.\n로그: {LOG_FILE}')
        return
    built = FRONTEND / 'dist' / 'index.html'
    webbrowser.open('%s/?build=%d' % (URL, built.stat().st_mtime if built.exists() else 0))


if __name__ == '__main__':
    main()
