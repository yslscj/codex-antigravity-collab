"""Install the Windows collaboration bridge and its local background worker."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

PACKAGE = Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE / 'server'))
sys.path.insert(0, str(PACKAGE / 'scripts'))
import background_install
import background_wake
import private_app_server

VERSION = '3.2.3'
MARK_START = '<!-- codex-antigravity-collab:start -->'
MARK_END = '<!-- codex-antigravity-collab:end -->'
CREATE_FLAGS = getattr(subprocess,'CREATE_NO_WINDOW',0)
SERVER_FILES = ['codex_reader.py','codex_messaging.py','local_codex_store.py','delivery_guard.py',
                'codex-peer.mjs','conversation-text.mjs','send-cli.mjs','antigravity_bridge.py','peer_inbox.py','native_delivery.py','background_wake.py','private_app_server.py']

def execute(args, timeout=10, input=None, env=None):
    return subprocess.run([str(a) for a in args],input=input,text=True,encoding='utf-8',
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,env=env,creationflags=CREATE_FLAGS)

def verify_runtime(path):
    path=Path(path).expanduser().resolve()
    if not path.is_file(): raise ValueError('Node path does not exist: '+str(path))
    p=execute([path,'--version'])
    m=re.fullmatch(r'v(\d+)\.\d+\.\d+\s*',p.stdout)
    if p.returncode or not m or int(m[1])<22: raise ValueError('Node 22+ is required: '+str(path))
    feature=execute([path,'--input-type=module','-e',
        "import {createConnection} from 'node:net'; import {createHash} from 'node:crypto'; if (!Promise.withResolvers || !AbortSignal.any) process.exit(2); console.log('ready')"])
    if feature.returncode or feature.stdout.strip()!='ready': raise ValueError('Node feature check failed: '+str(path))
    return path,p.stdout.strip()

def appx_locations():
    if os.name!='nt': return []
    shell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    script="Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' -ErrorAction Stop | Select-Object -ExpandProperty InstallLocation | ConvertTo-Json -Compress"
    try:
        p=execute([shell,'-NoProfile','-NonInteractive','-Command',script],timeout=15)
        values=json.loads(p.stdout) if p.returncode==0 and p.stdout.strip() else []
        return [Path(v) for v in (values if isinstance(values,list) else [values]) if isinstance(v,str)]
    except (OSError,ValueError,subprocess.TimeoutExpired): return []

def locate_node(explicit=None, installed=None):
    if explicit: return verify_runtime(explicit)
    paths=[installed,PACKAGE/'runtime/node/node.exe',os.environ.get('CODEX_PEER_NODE'),shutil.which('node.exe'),shutil.which('node')]
    for location in appx_locations(): paths.append(location/'dependencies/node/bin/node.exe')
    windows_apps=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'WindowsApps'
    try: paths.extend(sorted(windows_apps.glob('OpenAI.CodexPrimaryRuntime.*/dependencies/node/bin/node.exe'),reverse=True))
    except OSError: pass
    tried=set()
    for path in paths:
        if not path or str(path) in tried: continue
        tried.add(str(path))
        try: return verify_runtime(path)
        except (OSError,ValueError,subprocess.TimeoutExpired): pass
    raise ValueError('Cannot locate Node 22+. Use Install.ps1 -NodePath C:\\path\\node.exe or install Node.js 22+ and retry.')

def load_json(path):
    if not path.exists(): return {}
    value=json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(value,dict): raise ValueError('Expected a JSON object: '+str(path))
    return value

def write_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.collab-tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    os.replace(temporary,path)

def ps_quote(value): return str(value).replace("'","''")

def render(text,python,bridge,install_dir):
    return (text.replace('{{PYTHON}}',ps_quote(python)).replace('{{BRIDGE}}',ps_quote(bridge))
            .replace('{{INBOX}}',ps_quote(bridge.with_name('peer_inbox.py'))).replace('{{INSTALL_DIR}}',str(install_dir)))

def verify_package():
    manifest=PACKAGE/'SHA256SUMS.txt'
    if not manifest.exists(): raise ValueError('SHA256SUMS.txt missing. Extract the complete package first.')
    for line in manifest.read_text(encoding='utf-8').splitlines():
        if not line: continue
        expected,relative=line.split('  ',1)
        candidate=(PACKAGE/relative).resolve()
        if not candidate.is_relative_to(PACKAGE.resolve()): raise ValueError('Invalid manifest path.')
        if hashlib.sha256(candidate.read_bytes()).hexdigest()!=expected: raise ValueError('Package checksum mismatch: '+relative)

def paths_for(home=None,install_dir=None):
    base=Path(home).expanduser().resolve() if home else Path.home()
    codex=base/'.codex' if home else Path(os.environ.get('CODEX_HOME') or base/'.codex')
    local=base/'AppData/Local' if home else Path(os.environ.get('LOCALAPPDATA') or base/'AppData/Local')
    return base,codex,Path(install_dir).expanduser().resolve() if install_dir else local/'CodexAntigravityCollab'

def check(home=None,install_dir=None):
    base,codex,target=paths_for(home,install_dir)
    config=load_json(base/'.gemini/config/mcp_config.json')
    mcp=config.get('mcpServers',{}).get('codex-reader',{})
    if not mcp: raise ValueError('codex-reader is not installed.')
    node,version=verify_runtime(mcp.get('env',{}).get('CODEX_PEER_NODE',''))
    server=Path(mcp['args'][-1]); bridge=target/'server/antigravity_bridge.py'
    if not server.is_file() or not bridge.is_file(): raise ValueError('Installed bridge files missing.')
    env=dict(os.environ)
    env.update(mcp.get('env',{}))
    request=''.join(json.dumps(r)+'\n' for r in [
        {'jsonrpc':'2.0','id':1,'method':'initialize','params':{}},
        {'jsonrpc':'2.0','id':2,'method':'tools/list'}])
    smoke=execute([mcp['command'],*mcp['args']],input=request,env=env,timeout=15)
    if smoke.returncode: raise ValueError('MCP startup failed: '+smoke.stderr[-800:])
    answers=[json.loads(line) for line in smoke.stdout.splitlines()]
    names=[t['name'] for t in answers[1]['result']['tools']]
    if set(names)!={'codex_conversations','codex_send_message'}: raise ValueError('MCP tool definitions incorrect.')
    env = mcp.get('env', {})
    managed = env.get('CODEX_PEER_MANAGE_DAEMON') == '1'
    private = env.get(private_app_server.SOCKET_ENV)
    if private:
        private_app_server.require_dependencies()
        private_app_server.websocket_client()
        if managed or Path(private) != private_app_server.socket_path(target):
            raise ValueError('Private app-server configuration does not match this installation.')
        background_install.setup_login(base, codex, server.parent/'private_app_server.py', home is not None, check=True)
        background_install.require_queue(codex, private_app_server.installed_cli(), remote=True)
        if not private_app_server.ready(Path(private)):
            raise ValueError('The private local app server is not responding. Re-run Install.ps1 -PrivateAppServer.')
    if managed:
        if not (server.parent/'background_wake.py').is_file():
            raise ValueError('Background login helper missing. Re-run Install.ps1.')
        background_install.setup_login(base, codex, server.parent/'background_wake.py', home is not None, check=True)
        background_install.require_queue(codex)
        if background_wake.status(background_wake.managed_cli(codex), codex).get('status') != 'running':
            raise ValueError('Login shortcut is installed but the local worker is not responding. Re-run Install.ps1.')
    return {'result':'passed','backgroundWake':'private-ready' if private else 'ready' if managed else 'not-configured',
            'version':answers[0]['result']['serverInfo']['version'],'nodeVersion':version,
            'tools':names,'node':str(node),'sidecarConfigured':(base/'.gemini/config/sidecars/codex-collab/sidecar.json').exists(),
            'skillInstalled':(codex/'skills/codex-antigravity-collab/SKILL.md').exists()}

def install(home=None,install_dir=None,node=None,global_instructions=True,skip_background=False,private_background=False):
    if sys.version_info<(3,10): raise ValueError('Python 3.10+ required.')
    verify_package()
    base,codex,target=paths_for(home,install_dir)
    source_node,node_version=locate_node(node,target/'server/runtime/node/node.exe')
    config_path=base/'.gemini/config/mcp_config.json'
    settings_path=base/'.gemini/config/config.json'
    config=load_json(config_path);settings=load_json(settings_path)
    if not isinstance(config.setdefault('mcpServers',{}),dict): raise ValueError('mcpServers must be an object.')
    user_settings=settings.setdefault('userSettings',{})
    grants=user_settings.setdefault('globalPermissionGrants',{})
    if not isinstance(grants,dict) or not isinstance(grants.get('allow',[]),list): raise ValueError('Invalid permission grants format.')
    previous_env = config['mcpServers'].get('codex-reader', {}).get('env', {})
    if private_background and skip_background:
        raise ValueError('Choose either -PrivateAppServer or -SkipBackgroundWake.')
    private = private_background or bool(previous_env.get(private_app_server.SOCKET_ENV))
    was_managed = previous_env.get('CODEX_PEER_MANAGE_DAEMON') == '1'
    if private and was_managed:
        raise ValueError('A managed daemon is already configured. Keep that mode or remove its configuration before changing modes.')
    managed = not private and (not skip_background or was_managed)
    if private:
        private_app_server.require_dependencies()
        private_app_server.websocket_client()
        background_install.require_queue(codex, private_app_server.installed_cli(), remote=True)
    if managed:
        background_install.provision(codex)
    rule_path=base/'.gemini/config/rules/codex-conversations.md'
    sidecar_path=base/'.gemini/config/sidecars/codex-collab/sidecar.json'
    skill_dir=codex/'skills/codex-antigravity-collab'
    agents_path=codex/'AGENTS.md'
    originals=[config_path,settings_path,rule_path,sidecar_path,skill_dir/'SKILL.md',skill_dir/'references/usage.md']
    if global_instructions: originals.append(agents_path)
    backup=target/'backups'/datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup.mkdir(parents=True)
    backup_manifest=[]
    for i,path in enumerate(originals):
        entry={'path':str(path),'existed':path.exists()}
        if path.exists():
            saved=backup/(str(i).zfill(2)+'-'+path.name);shutil.copy2(path,saved);entry['backup']=str(saved)
        backup_manifest.append(entry)
    write_json(backup/'restore-manifest.json',backup_manifest_as_dict(backup_manifest))
    server_dir=target/'server'; server_dir.mkdir(parents=True,exist_ok=True)
    for name in SERVER_FILES:
        shutil.copy2(PACKAGE/'server'/name,server_dir/name)
    if private:
        socket = private_app_server.socket_path(target)
        socket.parent.parent.mkdir(exist_ok=True)
        codex.mkdir(parents=True, exist_ok=True)
        private_app_server.ensure_running(codex, socket)
        background_install.setup_login(base, codex, server_dir/'private_app_server.py', home is not None)
    if managed:
        background_install.setup_login(base, codex, server_dir/'background_wake.py', home is not None)
    runtime=server_dir/'runtime/node';runtime.mkdir(parents=True,exist_ok=True)
    runtime_hashes={}
    for item in source_node.parent.iterdir():
        if not item.is_file() or (item.name.lower()!='node.exe' and item.suffix.lower()!='.dll'): continue
        destination=runtime/item.name
        source_digest=hashlib.sha256(item.read_bytes()).hexdigest()
        if item.resolve()!=destination.resolve() and (not destination.exists() or hashlib.sha256(destination.read_bytes()).hexdigest()!=source_digest):
            shutil.copy2(item,destination)
        digest=hashlib.sha256(destination.read_bytes()).hexdigest()
        if digest!=hashlib.sha256(item.read_bytes()).hexdigest(): raise ValueError('Runtime copy mismatch: '+item.name)
        runtime_hashes[item.name]=digest
    installed_node,installed_version=verify_runtime(runtime/'node.exe')
    python=Path(sys.executable).resolve();bridge=server_dir/'antigravity_bridge.py'
    skill_dir.mkdir(parents=True,exist_ok=True);(skill_dir/'references').mkdir(exist_ok=True)
    for relative in ('SKILL.md','references/usage.md'):
        text=(PACKAGE/'skill'/relative).read_text(encoding='utf-8')
        (skill_dir/relative).write_text(render(text,python,bridge,target),encoding='utf-8')
    rule_path.parent.mkdir(parents=True,exist_ok=True)
    rule_path.write_text((PACKAGE/'rules/codex-conversations.md').read_text(encoding='utf-8'),encoding='utf-8')
    mcp=config['mcpServers'].setdefault('codex-reader',{})
    env=mcp.setdefault('env',{})
    env.pop('CODEX_PEER_OPEN_IDLE_CHAT', None)
    if managed:
        env['CODEX_PEER_MANAGE_DAEMON'] = '1'
    if private:
        env[private_app_server.SOCKET_ENV] = str(socket)
    env.update({'CODEX_READER_POLICY_VERSION':VERSION,'CODEX_PEER_NODE':str(installed_node),
        'CODEX_READER_STATE':str(target/'state/delivery-state.sqlite3'),
        'CODEX_MESSAGING_STATE':str(target/'state/message-outbox.sqlite3'),
        'CODEX_HOME':str(codex),'ANTIGRAVITY_BRAIN':str(base/'.gemini/antigravity/brain')})
    (target/'state').mkdir(exist_ok=True)
    mcp.update(command=str(python),args=['-X','utf8','-u',str(server_dir/'codex_reader.py')],
        timeoutSeconds=60,enabledTools=['codex_conversations','codex_send_message'],
        tools={'codex_conversations':{'eager':True},'codex_send_message':{'eager':True}})
    allow=grants.setdefault('allow',[])
    for name in ('codex_conversations','codex_send_message'):
        value='mcp(codex-reader/'+name+')'
        if value not in allow: allow.append(value)
    write_json(config_path,config);write_json(settings_path,settings)
    write_json(sidecar_path,{'command':str(python),'args':['-X','utf8','-u',str(bridge),'serve'],
        'restart_policy':'on-failure','display_name':'Codex 协作桥',
        'description':'Receive local Codex requests in Antigravity conversations.'})
    if global_instructions:
        original=agents_path.read_text(encoding='utf-8-sig') if agents_path.exists() else ''
        managed=MARK_START+'\n'+render((PACKAGE/'rules/codex-entry.md').read_text(encoding='utf-8'),python,bridge,target).strip()+'\n'+MARK_END
        pattern=re.escape(MARK_START)+r'[\s\S]*?'+re.escape(MARK_END)
        text=re.sub(pattern,lambda _:managed,original,count=1) if MARK_START in original else managed+'\n\n'+original
        agents_path.parent.mkdir(parents=True,exist_ok=True);agents_path.write_text(text,encoding='utf-8')
    write_json(target/'installation.json',{'version':VERSION,'python':str(python),'node':str(installed_node),
        'nodeVersion':installed_version,'runtimeHashes':runtime_hashes,'backup':str(backup)})
    result=check(home,install_dir)
    result.update(installDir=str(target),backup=str(backup),next='Restart codex-reader in Antigravity MCP settings, then restart Antigravity once to load the sidecar. Start a new Codex turn to load the skill.')
    return result

def backup_manifest_as_dict(entries): return {'files':entries}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home');parser.add_argument('--install-dir');parser.add_argument('--node')
    parser.add_argument('--check',action='store_true');parser.add_argument('--no-global-instructions',action='store_true')
    parser.add_argument('--skip-background-wake', action='store_true', help='Install without provisioning a new local worker.')
    parser.add_argument('--private-app-server', action='store_true', help='Use a reduced-privilege Windows app server on a user-private local socket.')
    args=parser.parse_args()
    try:
        result=check(args.home,args.install_dir) if args.check else install(args.home,args.install_dir,args.node,not args.no_global_instructions,args.skip_background_wake,args.private_app_server)
    except Exception as exc:
        print('ERROR: '+str(exc),file=sys.stderr);return 1
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0

if __name__=='__main__':raise SystemExit(main())
