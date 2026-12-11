# 自检:起一个假的 Nibbles 网站,像 Penna 一样经 stdio 调 main.py 的钩子。
# 不联网、不用真账号。运行:python server/check.py,最后打印 ok。
import base64
import http.server
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading

# 1×1 的 PNG。
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')
sessions = set()
logins = []
generated = []
cancelled = []
polls = {}


class FakeNibbles(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, body, kind='application/json', cookie=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def signed_in(self):
        sid = (self.headers.get('Cookie') or '').partition('sid=')[2].split(';')[0]
        if sid in sessions:
            return True
        self.reply(401, {'error': 'Authentication required', 'code': 'AUTH_REQUIRED'})
        return False

    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')

    def do_POST(self):
        body = self.body()
        if self.path == '/api/auth/login':
            if body != {'username': 'alice', 'password': 'right'}:
                return self.reply(401, {'error': 'Invalid credentials', 'code': 'INVALID_CREDENTIALS'})
            assert self.headers.get('Origin'), '写请求要带来源'
            sid = f's{len(logins)}'
            logins.append(sid)
            sessions.add(sid)
            return self.reply(200, {'user': {'id': 1, 'username': 'alice'}}, cookie=f'sid={sid}; Path=/; HttpOnly')
        if not self.signed_in():
            return
        if self.path == '/api/generations':
            generated.append(body)
            bid = f'b{len(generated)}'
            polls[bid] = body
            return self.reply(200, {'batches': [{'id': bid, 'status': 'queued', 'images': []}]})
        if self.path.startswith('/api/batches/') and self.path.endswith('/cancel'):
            cancelled.append(self.path.split('/')[3])
            return self.reply(200, {})
        self.reply(404, {'error': 'Not found'})

    def do_GET(self):
        if self.path.startswith('/api/images/'):
            if self.signed_in():
                self.reply(200, PNG, 'image/png')
            return
        if not self.signed_in():
            return
        if self.path == '/api/models':
            return self.reply(200, {'models': [{'id': 3, 'name': 'Nibbles v1'}, {'id': 5, 'name': 'Cheese XL'}]})
        if self.path == '/api/presets':
            return self.reply(200, {'defaultParams': {'steps': 20, 'cfg': 5, 'negativePrompt': 'lowres'},
                                    'preferredModelId': 5})
        if self.path == '/api/generation-priority':
            return self.reply(200, {'remaining': 2})
        if self.path == '/api/queue?section=active':
            return self.reply(200, {'items': [{'key': 'batch:x'}]})
        if self.path.startswith('/api/queue/batch/'):
            bid = self.path.rsplit('/', 1)[1]
            body = polls[bid]
            n = body['_n'] = body.get('_n', 0) + 1
            # 提示词是 slow 的一直在出(等 Penna 停下);别的问到第二次出完。
            if body['prompt'] == 'slow' or n < 2:
                return self.reply(200, {'detail': {'id': bid, 'status': 'running', 'images': [], 'pendingImages': 1}})
            return self.reply(200, {'detail': {'id': bid, 'status': 'completed', 'pendingImages': 0,
                                               'images': [{'id': 'i1', 'url': '/api/images/i1', 'seed': 42}]}})
        self.reply(404, {'error': 'Not found'})


class Plugin:
    """像 Penna 一样起插件程序,一行一条 JSON-RPC。"""

    def __init__(self, base, data):
        here = os.path.dirname(os.path.abspath(__file__))
        env = {**os.environ, 'NIBBLES_BASE_URL': base, 'NIBBLES_POLL': '0.05', 'PENNA_DATA_DIR': data,
               'PENNA_LANG': 'zh', 'NO_PROXY': '*', 'PYTHONIOENCODING': 'utf-8'}
        self.p = subprocess.Popen([sys.executable, os.path.join(here, 'main.py')], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, env=env)
        self.got = {}
        self.cv = threading.Condition()
        threading.Thread(target=self.read, daemon=True).start()
        self.n = 0

    def read(self):
        for line in self.p.stdout:
            msg = json.loads(line)
            with self.cv:
                self.got[msg.get('id')] = msg
                self.cv.notify_all()

    def send(self, msg):
        self.p.stdin.write((json.dumps(msg) + '\n').encode())
        self.p.stdin.flush()

    def start(self, method, params=None):
        self.n += 1
        self.send({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params or {}})
        return self.n

    def wait(self, mid):
        with self.cv:
            assert self.cv.wait_for(lambda: mid in self.got, timeout=20), f'等不到 {mid} 的回复'
            return self.got.pop(mid)

    def tool(self, name, args):
        r = self.wait(self.start('tools/call', {'name': name, 'arguments': args}))['result']
        return r['isError'], r['content'][0]['text']

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)


def main():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeNibbles)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'
    data = tempfile.mkdtemp()
    good = {'username': 'alice', 'password': 'right'}

    p = Plugin(base, data)
    assert 'protocolVersion' in p.wait(p.start('initialize'))['result']
    tools = {t['name'] for t in p.wait(p.start('tools/list'))['result']['tools']}
    assert tools == {'hook_generate', 'hook_backend_status'}, tools

    # 没填账号、密码不对:说清楚去哪填、网站说了什么。
    failed, text = p.tool('hook_backend_status', {'settings': {}})
    assert failed and '用户名和密码' in text, text
    failed, text = p.tool('hook_backend_status', {'settings': {'username': 'alice', 'password': 'wrong'}})
    assert failed and 'Invalid credentials' in text, text

    # 面板顶上那一行:账号、默认模型(网站的偏好模型)、优先次数、网站上排着几单。
    failed, text = p.tool('hook_backend_status', {'settings': good})
    status = json.loads(text)
    assert not failed and status['text'] == 'alice · Cheese XL · 优先 2 次 · 网站上排着 1 单', status

    # 出图:按名字找模型(写一部分也行),尺寸取 64 的倍数,没填的用网站的默认值,开了优先带上 requestKey。
    failed, text = p.tool('hook_generate', {'prompt': 'a cat', 'width': 830, 'height': 1210,
                                            'settings': {**good, 'model': 'nibbles', 'steps': 0, 'priority': True}})
    assert not failed, text
    [path] = json.loads(text)['images']
    assert open(path, 'rb').read() == PNG and path.endswith('.png') and '-s42-' in path, path
    sent = generated[-1]
    assert (sent['modelId'], sent['width'], sent['height'], sent['steps'], sent['cfg'], sent['negativePrompt'],
            sent['seed'], sent['usePriority']) == (3, 832, 1216, 20, 5, 'lowres', -1, True), sent
    assert len(sent['requestKey']) == 36 and sent['thinking'] == 'off' and sent['inspiration'] == '', sent

    # 区域控制交来的布局 JSON 连成一段;网站上的会话过期了自动重新登录。
    sessions.clear()
    layout = json.dumps({'summary': {'caption': 'two girls, park'},
                         'items': [{'label': 'character', 'caption': 'girl in red', 'bbox': [0, 0, 1, 1]}]})
    failed, text = p.tool('hook_generate', {'prompt': layout, 'settings': {**good, 'negative': 'bad hands',
                                                                           'thinking': 'low', 'enhance': 'aggressive',
                                                                           'inspiration': 'moody'}})
    assert not failed, text
    sent = generated[-1]
    assert (sent['prompt'], sent['modelId'], sent['width'], sent['negativePrompt'], sent['thinking'],
            sent['enhanceMode'], sent['inspiration']) == (
        'two girls, park, girl in red', 5, 1024, 'bad hands', 'low', 'aggressive', 'moody'), sent
    assert 'usePriority' not in sent and len(logins) == 2, (sent, logins)

    # 没有这个模型:列出能用的。
    failed, text = p.tool('hook_generate', {'prompt': 'x', 'settings': {**good, 'model': 'sdxl'}})
    assert failed and 'Nibbles v1' in text and 'Cheese XL' in text, text

    # Penna 停下正在出的一张:插件撤掉网站上的那一单,回「已取消」。
    mid = p.start('tools/call', {'name': 'hook_generate', 'arguments': {'prompt': 'slow', 'settings': good}})
    while len(generated) < 3:
        threading.Event().wait(0.02)
    p.send({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {'requestId': mid}})
    r = p.wait(mid)['result']
    assert r['isError'] and r['content'][0]['text'] == '已取消', r
    assert cancelled == ['b3'], cancelled
    p.close()

    # 重开插件:用存下的会话,不再登录。
    p = Plugin(base, data)
    failed, text = p.tool('hook_backend_status', {'settings': good})
    assert not failed and len(logins) == 2, (text, logins)
    p.close()
    server.shutdown()
    print('ok')


if __name__ == '__main__':
    main()
