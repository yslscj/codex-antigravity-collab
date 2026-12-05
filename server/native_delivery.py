"""Wake a Codex inbox via public CLI interfaces, keeping peer content in tool output."""
import json
import background_wake
import private_app_server
from contextlib import ExitStack, contextmanager
from functools import lru_cache, partial
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
import uuid

FLAGS = getattr(subprocess,'CREATE_NO_WINDOW',0)
QUEUE_WITHOUT_WAKE = 'Codex queued the notification but could not wake the chat.'
QUEUE_ONLY = 'Codex queued the notification. This CLI does not support automatic wake.'


def queue_wake_status(note):
    """Also recognize the diagnostic saved by the first 3.1.0 builds."""
    if note == QUEUE_ONLY:
        return 'unsupported'
    if note.startswith(QUEUE_WITHOUT_WAKE) or 'was queued, but could not resume thread' in note.lower():
        return 'failed'
    return 'unconfirmed'


class RpcError(ValueError):
    def __init__(self, method, error):
        self.code = error.get('code')
        super().__init__('Codex declined '+method+': '+str(error.get('message',''))[:200])


def observe_turn(observed, value):
    if value.get('method') in ('turn/started', 'turn/completed'):
        params = value.get('params', {})
        turn = params.get('turn', {})
        if params.get('threadId') and turn.get('id'):
            observed[params['threadId']] = (turn['id'], turn.get('status'))


class Rpc:
    """A short-lived client connection. Closing the proxy leaves its server running."""
    def __init__(self, command, timeout=4):
        self.command = command
        self.timeout = timeout

    def __enter__(self):
        self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,text=True,encoding='utf-8',creationflags=FLAGS)
        self.responses=queue.Queue()
        self.observed={}
        self.sequence=0
        def read():
            try:
                for line in self.process.stdout:
                    value=json.loads(line)
                    observe_turn(self.observed, value)
                    if 'id' in value and ('result' in value or 'error' in value):
                        self.responses.put(value)
            finally:
                self.responses.put(None)
        threading.Thread(target=read,daemon=True).start()
        try:
            self.call('initialize',{'clientInfo':{'name':'antigravity_collab','version':'3.2.3'}})
            self.write({'method':'initialized'})
        except BaseException:
            self.__exit__(None,None,None)
            raise
        return self

    def write(self,value):
        self.process.stdin.write(json.dumps(value,ensure_ascii=False)+'\n')
        self.process.stdin.flush()

    def call(self,method,params):
        self.sequence+=1
        self.write({'id':self.sequence,'method':method,'params':params})
        try:
            response=self.responses.get(timeout=self.timeout)
        except queue.Empty:
            raise TimeoutError('Codex control connection timed out.') from None
        if not response or response.get('id')!=self.sequence:
            raise OSError('Codex control connection is unavailable.')
        if 'error' in response:
            raise RpcError(method, response['error'])
        return response['result']

    def __exit__(self,*_):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=.5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=3)
        self.process.stdout.close()


def owner(sock=None):
    from codex_reader import executable
    cmd=[executable(),'app-server','proxy']
    if sock:
        if not Path(sock).is_absolute():
            raise ValueError('CODEX_PEER_CONTROL_SOCKET must be an absolute local socket path.')
        cmd.extend(['--sock',sock])
    return Rpc(cmd)


class PrivateRpc:
    def __init__(self, ws, timeout):
        self.ws = ws
        self.timeout = timeout
        self.sequence = 0
        self.observed = {}

    def call(self, method, params):
        self.sequence += 1
        self.ws.settimeout(self.timeout)
        self.ws.send(json.dumps({'id': self.sequence, 'method': method, 'params': params}))
        end = time.monotonic() + self.timeout
        while time.monotonic() < end:
            self.ws.settimeout(max(.001, end - time.monotonic()))
            value = json.loads(self.ws.recv())
            observe_turn(self.observed, value)
            if value.get('id') == self.sequence:
                if 'error' in value:
                    raise RpcError(method, value['error'])
                if 'result' in value:
                    return value['result']
        raise TimeoutError('Private app-server request timed out.')


@contextmanager
def private_owner(path):
    with private_app_server.control_connection(Path(path), timeout=4) as ws:
        client = PrivateRpc(ws, timeout=4)
        client.call('initialize', {'clientInfo': {'name': 'antigravity_collab', 'version': '3.2.3'}})
        ws.send(json.dumps({'method': 'initialized'}))
        yield client


@contextmanager
def owning_session(thread, connection=None, expected=None):
    configured = os.environ.get('CODEX_PEER_CONTROL_SOCKET')
    candidates = [connection] if connection else [owner]
    private = os.environ.get(private_app_server.SOCKET_ENV)
    if connection is None and private:
        candidates.insert(0, partial(private_owner, private))
    if connection is None and configured:
        candidates.insert(0, partial(owner, configured))
    reached = False
    with ExitStack() as stack:
        fallback = None
        for connect in candidates:
            try:
                client = stack.enter_context(connect())
                has_thread = loaded(client, thread)
                reached = True
                if not has_thread:
                    continue
                current = state(client, thread)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
                continue
            if current['status'] == 'active' and (not expected or current['activeTurnId'] == expected):
                yield client
                return
            if fallback is None:
                fallback = client
        if not reached:
            raise OSError('No reachable Codex control connection.')
        yield fallback

def loaded(client,thread):
    cursor=None
    seen=set()
    while True:
        page=client.call('thread/loaded/list',{'cursor':cursor,'limit':100})
        if thread in page['data']:
            return True
        cursor=page.get('nextCursor')
        if not cursor:
            return False
        if cursor in seen:
            raise ValueError('Repeated loaded-chat cursor.')
        seen.add(cursor)


def state(client, thread):
    data=client.call('thread/read',{'threadId':thread,'includeTurns':False})['thread']
    if data.get('id')!=thread:
        raise ValueError('Codex returned a different conversation.')
    status=data.get('status',{}).get('type')
    result={'status':status or 'unknown','activeTurnId':None}
    if status=='active':
        if data.get('ephemeral'):
            current=getattr(client,'observed',{}).get(thread)
            if current and current[1]=='inProgress':
                result['activeTurnId']=current[0]
            return result
        latest=client.call('thread/turns/list',{'threadId':thread,'limit':1,'sortDirection':'desc','itemsView':'notLoaded'})['data']
        if latest and latest[0].get('status')=='inProgress':
            result['activeTurnId']=latest[0]['id']
    return result


def inspect(thread):
    try:
        with owning_session(thread) as client:
            if client is None:
                return {'status':'notLoaded','activeTurnId':None}
            return state(client,thread)
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.SubprocessError):
        return {'status':'owner_unavailable','activeTurnId':None}


def signal_text(delivery):
    # Only a bridge-generated UUID crosses the ordinary text queue.
    ident=str(uuid.UUID(delivery))
    return ('反重力协作插件的自动到件通知（编号 '+ident+'）。请从本聊天的反重力收件箱用 receive --delivery-id '
            +ident+' 领取同伴消息。按源用户已确认的范围处理，并用 reply 回信。')

def is_signal(text):
    if not isinstance(text,str) or not text.startswith('反重力协作插件的自动到件通知（编号 '):
        return False
    candidate=text.partition('编号 ')[2].partition('）')[0]
    try:
        return text==signal_text(candidate)
    except ValueError:
        return False


@lru_cache(maxsize=4)
def _queue_flags(exe, identity):
    # Successful probes are valid for this executable only. Transient failures
    # raise out of the cache so a restarted or upgraded installation is detected.
    result = subprocess.run([exe, 'queue', '--help'], capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=4, creationflags=FLAGS)
    if result.returncode:
        raise RuntimeError('Codex queue help is unavailable.')
    return frozenset(re.findall(r'--[a-z][a-z-]*', result.stdout))


def queue_command():
    from codex_reader import executable
    try:
        private = os.environ.get(private_app_server.SOCKET_ENV)
        if private:
            exe = str(private_app_server.installed_cli())
        elif os.environ.get('CODEX_PEER_MANAGE_DAEMON') == '1':
            exe = str(background_wake.managed_cli(os.environ['CODEX_HOME']))
        else:
            exe = executable()
        stamp = Path(exe).stat()
        flags = _queue_flags(exe, (stamp.st_mtime_ns, stamp.st_size, stamp.st_ino))
        if private and not {'--resume', '--remote'} <= flags:
            return None
        if {'--thread', '--message'} <= flags:
            return exe, '--resume' in flags
    except (KeyError, ValueError, RuntimeError, OSError, subprocess.SubprocessError):
        pass
    return None


def cli_queue(thread,notice):
    from codex_reader import redact
    if os.environ.get('CODEX_PEER_MANAGE_DAEMON') == '1':
        try:
            background_wake.ensure_running(Path(os.environ['CODEX_HOME']))
        except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
            return 'unavailable', 'Local worker unavailable before queueing. ' + redact(str(exc))[-240:]
    command = queue_command()
    if command is None:
        return 'unavailable','Codex queue could not be located or started.'
    exe, can_resume = command
    args = [exe,'queue','--thread',thread,'--message',notice]
    if can_resume:
        args.append('--resume')
    if socket := os.environ.get(private_app_server.SOCKET_ENV):
        if not can_resume:
            return 'unavailable', 'The Codex CLI does not support resuming queued chats.'
        try:
            path = Path(socket)
            private_app_server.ensure_running(Path(os.environ['CODEX_HOME']), path)
        except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            return 'unavailable', 'Private app server unavailable before queueing. ' + redact(str(exc))[-240:]
        args.extend(['--remote', 'unix://' + path.as_posix()])
    try:
        p=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=12,creationflags=FLAGS)
    except OSError:
        return 'unavailable','Codex queue could not be started.'
    except subprocess.TimeoutExpired:
        return 'uncertain','Timed out after launching Codex queue; no automatic retry.'
    if p.returncode:
        detail=redact(p.stderr.strip() or p.stdout.strip())[-260:]
        return 'uncertain','Codex queue returned an error; no automatic retry. '+detail
    diagnostic = redact(p.stderr.strip())[-260:]
    if '--resume' not in args:
        return 'native_queued', QUEUE_ONLY
    if re.search(r'could not resume thread|failed to resume thread|unable to resume thread', p.stderr, re.I):
        return 'native_queued', QUEUE_WITHOUT_WAKE + ' ' + diagnostic
    warning=bool(re.search(r'(?:warn|fail|unable|could not|couldn.t)',p.stderr,re.I))
    return 'native_queued',('Codex accepted the notification; automatic wake has not been confirmed. '+redact(p.stderr.strip())[-260:]
                            if warning else 'Codex accepted the notification. Waiting for pickup.')


def deliver(row, *, connection=None, enqueue=cli_queue, on_interrupt=None):
    thread=row['thread']
    notice=signal_text(row['message_id'])
    expected=row.get('interrupt_turn')
    phase='inspect'
    try:
        with owning_session(thread,connection,expected) as client:
            current=state(client,thread) if client is not None else {'status':'notLoaded','activeTurnId':None}
            if expected:
                if current['activeTurnId']!=expected:
                    return 'interrupt_not_applied','The specified turn is no longer active on the connected server.'
                phase='interrupt'
                client.call('turn/interrupt',{'threadId':thread,'turnId':expected})
                for _ in range(12):
                    current=state(client,thread)
                    if current['status']=='idle':
                        break
                    if current['status']!='active' or current['activeTurnId'] not in (None,expected):
                        break
                    time.sleep(.15)
                if current['status']!='idle':
                    return 'interrupt_pending','Interrupt acknowledged; replacement was not started. Check the original receipt.'
                observed=getattr(client,'observed',{}).get(thread)
                if observed!=(expected,'interrupted'):
                    recent=client.call('thread/turns/list',{'threadId':thread,'limit':2,'sortDirection':'desc','itemsView':'notLoaded'})['data']
                    if not any(t.get('id')==expected and t.get('status')=='interrupted' for t in recent):
                        return 'interrupt_not_applied','The requested turn was not confirmed interrupted.'
                if on_interrupt:
                    on_interrupt()
            if current['status']=='idle':
                phase='start'
                value=client.call('turn/start',{'threadId':thread,'input':[],
                    'toolOutput':{'name':'peer_inbox_notification','namespace':'antigravity_collab','output':notice}})
                if not value.get('turn',{}).get('id'):
                    raise ValueError('Missing turn acknowledgement.')
                return 'started','Codex acknowledged the new turn. Waiting for pickup.'
    except RpcError as exc:
        if phase == 'start' and not expected and exc.code in (-32601,-32602):
            # The server explicitly rejected this method/input before starting a turn.
            return enqueue(thread,notice)
        if phase != 'inspect':
            return 'uncertain','Codex did not confirm '+phase+'; no second dispatch was made.'
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.SubprocessError):
        if phase!='inspect':
            return 'uncertain','Codex did not confirm '+phase+'; no second dispatch was made.'
    if expected:
        return 'interrupt_unavailable','The owning server is unreachable; no interrupt or replacement was issued.'
    return enqueue(thread,notice)
