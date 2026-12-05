import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from io import StringIO
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import background_install as setup
import background_wake as wake
import native_delivery
import private_app_server


class BackgroundWake(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.exe = wake.managed_cli(self.home)
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()

    @unittest.skipUnless(os.name == "nt", "Windows login shortcut")
    def test_real_login_shortcut_runs_silent_python_and_survives_reinstall(self):
        profile = self.home / "登录 Windows"
        helper = profile / "background_wake.py"
        profile.mkdir()
        helper.write_text("from pathlib import Path\nimport sys\n"
                          "Path(sys.argv[1], 'ok').write_text(Path(sys.executable).name)\n", encoding="utf-8")
        for check in [False, False, True]:
            setup.setup_login(profile, profile, helper, isolated=True, check=check)
        links = list(profile.rglob("*.lnk"))
        self.assertEqual(len(links), 1)
        os.startfile(str(links[0]))
        marker = profile / "ok"
        for _ in range(100):
            if marker.is_file() and marker.stat().st_size:
                break
            time.sleep(.05)
        self.assertEqual(marker.read_text().lower(), "pythonw.exe")
        links[0].unlink()
        with self.assertRaisesRegex(ValueError, "login shortcut"):
            setup.setup_login(profile, profile, helper, isolated=True, check=True)

    def test_healthy_worker_is_reused_without_start(self):
        with patch.object(wake, "status", return_value={"status": "running"}) as status, patch.object(wake, "run") as run:
            self.assertEqual(wake.ensure_running(self.home)["status"], "running")
            status.assert_called_once_with(self.exe, self.home)
            run.assert_not_called()

    @unittest.skipUnless(private_app_server.HAS_WINDOWS_SUPPORT, 'Windows with pywin32')
    def test_private_login_shortcut_imports_real_worker_dependencies(self):
        helper = self.home / 'private_app_server.py'
        worker = Path(private_app_server.__file__).resolve()
        helper.write_text(
            "import runpy, sys\nfrom pathlib import Path\n"
            f"module = runpy.run_path({str(worker)!r})\n"
            "module['require_dependencies']()\n"
            "Path(sys.argv[1], 'ready').write_text(str(sys.flags.isolated))\n", encoding='utf-8')
        setup.setup_login(self.home, self.home, helper, isolated=True)
        link, = self.home.rglob('*.lnk')
        os.startfile(str(link))
        marker = self.home / 'ready'
        for _ in range(100):
            if marker.exists() and marker.stat().st_size:
                break
            time.sleep(.05)
        self.assertEqual(marker.read_text(), '1')

    def test_denied_private_directory_is_never_used_for_error_logging(self):
        socket = self.home / 'control.sock'
        with patch.object(private_app_server, 'socket_path', return_value=socket), \
                patch.object(private_app_server, 'require_dependencies'), \
                patch.object(private_app_server, 'prepare_directory', side_effect=ValueError('directory rejected')), \
                patch.object(sys, 'argv', ['private_app_server.py', str(self.home)]), \
                patch.object(sys, 'stderr', new_callable=StringIO) as diagnostic:
            self.assertEqual(private_app_server.main(), 1)
            self.assertIn('directory rejected', diagnostic.getvalue())
        self.assertFalse((self.home / 'startup-error.log').exists())

    def test_cold_start_requires_an_independent_health_response(self):
        with patch.object(wake, "status", side_effect=[{}, {"status": "running"}]), patch.object(wake, "run", return_value=Mock(returncode=0)) as run:
            wake.ensure_running(self.home)
            run.assert_called_once_with([self.exe, "app-server", "daemon", "start"], self.home, timeout=45)
        with patch.object(wake, "status", return_value={}), patch.object(wake, "run", return_value=Mock(returncode=0)):
            with self.assertRaisesRegex(ValueError, "did not report running"):
                wake.ensure_running(self.home)

    def test_provision_skips_network_for_managed_worker(self):
        with patch.object(wake, "ensure_running") as ready, patch.object(setup, "require_queue") as probe, patch.object(setup, "winget_package") as discover:
            setup.provision(self.home)
            ready.assert_called_once_with(self.home)
            probe.assert_called_once_with(self.home)
            discover.assert_not_called()

    def test_official_package_discovery_rejects_path_escape(self):
        (self.home / "codex.exe").touch()
        manifest = self.home / "codex-package.json"
        for name, expected in [("codex.exe", self.home/"codex.exe"), ("../codex.exe", None)]:
            manifest.write_text(json.dumps({"variant":"codex", "entrypoint":name}), encoding="utf-8")
            self.assertEqual(setup.package_entry(self.home), expected)

    def test_fresh_provision_validates_winget_result(self):
        self.exe.unlink()
        with patch.object(setup, "winget_package", side_effect=[None, None]), patch.object(setup.shutil, "which", return_value="winget.exe"), patch.object(wake, "run", return_value=Mock(returncode=0)) as run, patch.object(wake, "ensure_running") as ready:
            with self.assertRaisesRegex(ValueError, "did not provision"):
                setup.provision(self.home)
            self.assertIn("OpenAI.Codex", run.call_args.args[0])
            ready.assert_not_called()

    def test_old_queue_cli_rejected(self):
        with patch.object(wake, "run", return_value=Mock(returncode=0, stdout="--thread --message")):
            with self.assertRaisesRegex(ValueError, "--resume"):
                setup.require_queue(self.home)

    def test_failure_before_queue_creates_no_duplicate(self):
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home), "CODEX_PEER_MANAGE_DAEMON": "1"}), patch.object(wake, "ensure_running", side_effect=ValueError("worker down")), patch.object(native_delivery, "queue_command") as queue:
            self.assertEqual(native_delivery.cli_queue("test", "notice")[0], "unavailable")
            queue.assert_not_called()

    def test_resume_submitted_once_even_on_ambiguous_timeout(self):
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home), "CODEX_PEER_MANAGE_DAEMON": "1"}), patch.object(wake, "ensure_running") as start, patch.object(native_delivery, "queue_command", return_value=(str(self.exe), True)), patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("queue", 12)) as submit:
            self.assertEqual(native_delivery.cli_queue("test", "notice")[0], "uncertain")
            start.assert_called_once_with(self.home)
            self.assertEqual(submit.call_args.args[0][-1], "--resume")
            self.assertEqual(submit.call_count, 1)

    def test_private_socket_is_ready_before_queueing_and_uses_remote_resume(self):
        socket = self.home / 'private socket' / 'control.sock'
        env = {'CODEX_HOME': str(self.home), private_app_server.SOCKET_ENV: str(socket)}
        with patch.dict(os.environ, env), patch.object(private_app_server, 'ensure_running') as start, patch.object(native_delivery, 'queue_command', return_value=(str(self.exe), True)), patch.object(subprocess, 'run', return_value=Mock(returncode=0, stderr='')) as submit:
            self.assertEqual(native_delivery.cli_queue('thread', 'notice')[0], 'native_queued')
            start.assert_called_once_with(self.home, socket)
            self.assertEqual(submit.call_args.args[0][-3:], ['--resume', '--remote', 'unix://' + socket.as_posix()])
            self.assertEqual(submit.call_count, 1)

    def test_private_socket_failure_does_not_submit_to_queue(self):
        socket = self.home / 'private' / 'control.sock'
        env = {'CODEX_HOME': str(self.home), private_app_server.SOCKET_ENV: str(socket)}
        with patch.dict(os.environ, env), patch.object(private_app_server, 'ensure_running', side_effect=ValueError('server down')), patch.object(native_delivery, 'queue_command', return_value=(str(self.exe), True)), patch.object(subprocess, 'run') as submit:
            self.assertEqual(native_delivery.cli_queue('thread', 'notice')[0], 'unavailable')
            submit.assert_not_called()

    @unittest.skipUnless(private_app_server.HAS_WINDOWS_SUPPORT, 'Windows with optional pywin32')
    def test_private_directory_creation_does_not_rewrite_existing_permissions(self):
        private = self.home / 'private'
        private_app_server.prepare_directory(private)
        private_app_server.prepare_directory(private)
        unrelated = self.home / 'unrelated'
        unrelated.mkdir()
        with self.assertRaisesRegex(ValueError, 'current Windows user'):
            private_app_server.prepare_directory(unrelated)
