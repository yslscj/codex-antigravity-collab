import importlib.util,json,os
from pathlib import Path
import sqlite3,tempfile,unittest
from contextlib import closing
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('portable_collab_installer',ROOT/'install.py')
installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.home=Path(cls.temp.name)/'朋友 空间'
        cls.home.mkdir()
        cls.node=installer.locate_node(os.environ.get('COLLAB_TEST_NODE'))[0]
        config=cls.home/'.gemini/config';config.mkdir(parents=True)
        (config/'mcp_config.json').write_text(json.dumps({'mcpServers':{'keep-service':{'command':'unchanged'}}}),encoding='utf-8')
        (config/'config.json').write_text(json.dumps({'otherSetting':17,'userSettings':{'globalPermissionGrants':{'allow':['existing-permission']}}}),encoding='utf-8')
        (cls.home/'.codex').mkdir()
        (cls.home/'.codex/AGENTS.md').write_text('# 原来的工作规则\n保留此内容。\n',encoding='utf-8')
        cls.result=installer.install(home=cls.home,node=cls.node,skip_background=True)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_fresh_install_keeps_existing_settings_and_has_both_directions(self):
        result=self.result
        self.assertEqual(result['result'],'passed')
        self.assertTrue(result['sidecarConfigured']);self.assertTrue(result['skillInstalled'])
        cfg=json.loads((self.home/'.gemini/config/mcp_config.json').read_text(encoding='utf-8'))
        self.assertEqual(cfg['mcpServers']['keep-service']['command'],'unchanged')
        self.assertEqual(set(cfg['mcpServers']['codex-reader']['enabledTools']),{'codex_conversations','codex_send_message'})
        self.assertTrue(Path(cfg['mcpServers']['codex-reader']['env']['CODEX_PEER_NODE']).is_file())
        settings=json.loads((self.home/'.gemini/config/config.json').read_text(encoding='utf-8'))
        self.assertEqual(settings['otherSetting'],17)
        self.assertIn('existing-permission',settings['userSettings']['globalPermissionGrants']['allow'])
        self.assertIn('保留此内容。',(self.home/'.codex/AGENTS.md').read_text(encoding='utf-8'))

    def test_reinstall_keeps_message_state_and_one_instruction_block(self):
        database=Path(self.result['installDir'])/'state/message-outbox.sqlite3'
        with closing(sqlite3.connect(database)) as db:
            db.execute('CREATE TABLE install_test_marker(value TEXT)')
            db.execute("INSERT INTO install_test_marker VALUES('preserved')")
            db.commit()
        config_path=self.home/'.gemini/config/mcp_config.json'
        config=json.loads(config_path.read_text(encoding='utf-8'))
        env=config['mcpServers']['codex-reader']['env']
        env.update(CODEX_PEER_OPEN_IDLE_CHAT='1',KEEP_CUSTOM='retained')
        config_path.write_text(json.dumps(config),encoding='utf-8')
        again=installer.install(home=self.home,node=self.node,skip_background=True)
        env=json.loads(config_path.read_text(encoding='utf-8'))['mcpServers']['codex-reader']['env']
        self.assertNotIn('CODEX_PEER_OPEN_IDLE_CHAT',env)
        self.assertEqual(env['KEEP_CUSTOM'],'retained')
        self.assertEqual(again['result'],'passed')
        with closing(sqlite3.connect(database)) as db:self.assertEqual(db.execute('SELECT value FROM install_test_marker').fetchone()[0],'preserved')
        agents=(self.home/'.codex/AGENTS.md').read_text(encoding='utf-8')
        self.assertEqual(agents.count(installer.MARK_START),1)
        self.assertIn('保留此内容。',agents)

    def test_invalid_json_is_not_overwritten(self):
        home=Path(self.temp.name)/'broken-settings'
        p=home/'.gemini/config/mcp_config.json';p.parent.mkdir(parents=True)
        p.write_text('{broken',encoding='utf-8')
        with self.assertRaises(ValueError):installer.install(home=home,node=self.node)
        self.assertEqual(p.read_text(encoding='utf-8'),'{broken')
        self.assertFalse((home/'AppData/Local/CodexAntigravityCollab').exists())

    def test_missing_runtime_does_not_change_user_settings(self):
        home=Path(self.temp.name)/'missing-node'
        with self.assertRaises(ValueError):installer.install(home=home,node=home/'not-installed-node.exe')
        self.assertFalse((home/'.gemini').exists())

    def test_private_mode_reinstall_preserves_choice_without_provisioning_managed_daemon(self):
        home=Path(self.temp.name)/'private-settings'
        cli=home/'codex.exe'
        with patch.object(installer.private_app_server,'require_dependencies'), \
                patch.object(installer.private_app_server,'websocket_client'), \
                patch.object(installer.private_app_server,'installed_cli',return_value=cli), \
                patch.object(installer.private_app_server,'ensure_running') as start, \
                patch.object(installer.private_app_server,'ready',return_value=True), \
                patch.object(installer.background_install,'setup_login') as setup, \
                patch.object(installer.background_install,'require_queue') as queue, \
                patch.object(installer.background_install,'provision') as managed:
            first=installer.install(home=home,node=self.node,private_background=True)
            second=installer.install(home=home,node=self.node)
        self.assertEqual(first['backgroundWake'],'private-ready')
        self.assertEqual(second['backgroundWake'],'private-ready')
        self.assertEqual(start.call_count,2)
        self.assertEqual(setup.call_args.args[2].name,'private_app_server.py')
        self.assertTrue(queue.call_args.kwargs['remote'])
        managed.assert_not_called()
        config=json.loads((home/'.gemini/config/mcp_config.json').read_text(encoding='utf-8'))
        env=config['mcpServers']['codex-reader']['env']
        self.assertNotIn('CODEX_PEER_MANAGE_DAEMON',env)
        self.assertEqual(Path(env[installer.private_app_server.SOCKET_ENV]),installer.private_app_server.socket_path(Path(first['installDir'])))

if __name__=='__main__':unittest.main()
