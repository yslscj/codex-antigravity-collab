import os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import codex_messaging as messaging

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.node=self.root/'runtime/node/node.exe'
        self.node.parent.mkdir(parents=True)
        self.node.write_bytes(b'fixture')
        self.env=patch.dict(os.environ,{'PATH':'','CODEX_PEER_NODE':''})
        self.env.start()
        self.root_patch=patch.object(messaging,'ROOT',self.root);self.root_patch.start()
        messaging._NODE_CACHE=None
    def tearDown(self):
        self.root_patch.stop();self.env.stop();self.temp.cleanup()
    def test_empty_path_uses_local_runtime_and_caches_probe(self):
        with patch('codex_messaging.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout='v24.22.3\n')) as run:
            self.assertEqual(messaging.node_executable(),str(self.node.resolve()))
            self.assertEqual(messaging.node_executable(),str(self.node.resolve()))
            self.assertEqual(run.call_count,1)
    def test_removed_configured_store_path_falls_back_to_local(self):
        with patch.dict(os.environ,{'CODEX_PEER_NODE':str(self.root/'removed-store-version/node.exe')}),patch('codex_messaging.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout='v24.22.3\n')):
            self.assertEqual(messaging.node_executable(),str(self.node.resolve()))
    def test_old_configured_node_is_rejected(self):
        old=self.root/'old-node.exe';old.write_bytes(b'old')
        with patch.dict(os.environ,{'CODEX_PEER_NODE':str(old)}),patch('codex_messaging.subprocess.run',side_effect=[SimpleNamespace(returncode=0,stdout='v20.1.0\n'),SimpleNamespace(returncode=0,stdout='v24.22.3\n')]):
            self.assertEqual(messaging.node_executable(),str(self.node.resolve()))
    def test_inaccessible_windowsapps_gives_actionable_unsent_error(self):
        self.node.unlink()
        with patch('codex_messaging.shutil.which',return_value=None),patch.object(Path,'glob',side_effect=PermissionError('denied')):
            with self.assertRaisesRegex(RuntimeError,'no message was sent'):
                messaging.node_executable()

if __name__=='__main__':unittest.main()
