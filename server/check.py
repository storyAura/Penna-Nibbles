# 自检:起一个假的 Nibbles 网站,像 Penna 一样经 stdio 调 main.py 的钩子和画廊。
# 不联网、不用真账号。运行:python server/check.py,最后打印 ok。
import base64
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.parse

# 1×1 的 PNG。
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')
sessions = set()
logins = []
generated = []
cancelled = []
uploads = []
mine = {'queued': False, 'etaSeconds': 200}
gallery_asks = []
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
        if self.path == '/api/style-images':
            assert body['image'].startswith('data:image/png;base64,'), body
            if not str(body.get('thumb') or '').startswith('data:image/'):
                return self.reply(400, {'error': 'Thumbnail is required'})      # 真网站就是这么回的
            uploads.append((body['name'], body['thumb']))
            return self.reply(200, {'image': {'id': f'st{len(uploads)}', 'name': body['name']}})
        if self.path == '/api/style-images/check':
            return self.reply(200, {'available': body['ids']})
        if self.path.startswith('/api/batches/') and self.path.endswith('/cancel'):
            cancelled.append(self.path.split('/')[3])
            return self.reply(200, {})
        self.reply(404, {'error': 'Not found'})

    def do_GET(self):
        if self.path == '/api/session':
            sid = (self.headers.get('Cookie') or '').partition('sid=')[2].split(';')[0]
            user = {'username': 'alice', 'preferences': {'showAdultGalleryThumbnails': False}}
            return self.reply(200, {'user': user if sid in sessions else None})
        if self.path.startswith('/api/images/') or self.path.startswith('/thumbs/'):
            if self.signed_in():
                self.reply(200, PNG, 'image/png')
            return
        if not self.signed_in():
            return
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        if url.path == '/api/models':
            return self.reply(200, {'models': [{'id': 3, 'name': 'Nibiru 9EP'}, {'id': 5, 'name': 'NIBBLES Preview'}]})
        if url.path == '/api/capabilities':
            return self.reply(200, {'editModels': [{'id': 9, 'name': 'Nibiru 5EP Edit'}],
                                    'referenceModels': {'edit': [9], 'style': [3]},
                                    'samplers': ['euler', 'er_sde'], 'schedulers': ['simple', 'sgm_uniform']})
        if url.path == '/api/presets':
            return self.reply(200, {'defaultParams': {'steps': 20, 'cfg': 5, 'negativePrompt': 'lowres'},
                                    'presets': [{'id': 7, 'name': '默认参数', 'params': {'steps': 28, 'sampler': 'er_sde'}}],
                                    'activePresetId': None, 'preferredModelId': 5})
        if url.path == '/api/style-profiles':
            return self.reply(200, {'profiles': [{'id': 'p1', 'name': '水彩'}]})
        if url.path == '/api/generation-priority':
            return self.reply(200, {'remaining': 2})
        if url.path == '/api/load':
            return self.reply(200, {'level': 2, 'users': 9})
        if url.path == '/api/load/detail':
            return self.reply(200, {'queuedImages': 51, 'users': 9, 'mine': dict(mine)})
        if url.path.startswith('/api/queue/batch/'):
            bid = url.path.rsplit('/', 1)[1]
            body = polls[bid]
            n = body['_n'] = body.get('_n', 0) + 1
            # 提示词是 slow 的一直在出(等 Penna 停下);别的问到第二次出完,每批几张就出几张。
            if body['prompt'] == 'slow' or n < 2:
                return self.reply(200, {'detail': {'id': bid, 'status': 'running', 'images': [], 'pendingImages': 1}})
            images = [{'id': f'i{k}', 'url': f'/api/images/{bid}-{k}', 'seed': 40 + k} for k in range(body.get('batchSize', 1))]
            return self.reply(200, {'detail': {'id': bid, 'status': 'completed', 'pendingImages': 0, 'images': images}})
        if url.path == '/api/gallery/topics':
            return self.reply(200, {'topics': [{'id': 'furry', 'label': 'furry'}, {'id': 'tentacle', 'label': '触手'}]})
        if url.path in ('/api/gallery', '/api/gallery/mine', '/api/gallery/favorites'):
            gallery_asks.append((url.path, q))
            start = int(q.get('cursor') or 0)
            posts = [{'id': f'g{k}', 'username': 'leaf', 'text': f'第 {k} 张', 'prompt': f'1girl, {k}',
                      'createdAt': '2026-12-11T04:02:00Z', 'modelName': 'Nibiru 9EP',
                      'thumbnailUrl': f'/thumbs/g{k}.png', 'imageUrl': f'/api/images/g{k}',
                      'isAdult': k == 1, 'contentRating': 'r18' if k == 1 else 'safe'} for k in range(start, start + 2)]
            return self.reply(200, {'posts': posts, 'nextCursor': '2' if start == 0 else None,
                                    'modelOptions': ['Nibiru 9EP']})
        if url.path.startswith('/api/gallery/'):
            pid = url.path.rsplit('/', 1)[1]
            return self.reply(200, {'post': {'id': pid, 'imageUrl': f'/api/images/{pid}', 'prompt': '1girl'}})
        self.reply(404, {'error': 'Not found'})


class Plugin:
    """像 Penna 一样起插件程序,一行一条 JSON-RPC。"""

    def __init__(self, base, data, env=None):
        here = os.path.dirname(os.path.abspath(__file__))
        env = {**os.environ, 'NIBBLES_BASE_URL': base, 'NIBBLES_POLL': '0.05', 'PENNA_DATA_DIR': data,
               'PENNA_LANG': 'zh', 'NO_PROXY': '*', 'PYTHONIOENCODING': 'utf-8', **(env or {})}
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
    style = os.path.join(data, 'style.png')
    with open(style, 'wb') as f:
        f.write(PNG)

    p = Plugin(base, data)
    assert 'protocolVersion' in p.wait(p.start('initialize'))['result']
    tools = {t['name'] for t in p.wait(p.start('tools/list'))['result']['tools']}
    assert tools == {'hook_generate', 'hook_backend_status', 'ui_gallery'}, tools

    # 没填账号、密码不对:说清楚去哪填、网站说了什么。
    failed, text = p.tool('hook_backend_status', {'settings': {}})
    assert failed and '用户名和密码' in text, text
    failed, text = p.tool('hook_backend_status', {'settings': {'username': 'alice', 'password': 'wrong'}})
    assert failed and 'Invalid credentials' in text, text

    # 面板顶上那一行:账号、默认模型、忙不忙、排队、预计多久、优先次数;下拉框的选项也交回来。
    failed, text = p.tool('hook_backend_status', {'settings': good})
    status = json.loads(text)
    assert status['eta'] is None, status           # 自己没有排着的,不给预计时间
    assert not failed and status['text'] == ('alice · NIBBLES Preview · 顺畅 · 排队 51 张 / 9 人 · 现在提交 约 3 分钟'
                                             ' · 优先 2 次'), status
    c = status['choices']
    # 没选过的那项写网站眼下会用的模型的名字,不写「网站默认」。
    assert c['model'] == [{'value': '', 'label': 'NIBBLES Preview'}, {'value': '3', 'label': 'Nibiru 9EP'}], c
    assert c['editModel'] == [{'value': '', 'label': 'Nibiru 5EP Edit'}] and c['sampler'] == ['euler', 'er_sde'], c
    assert c['preset'][1] == {'value': '7', 'label': '默认参数'} and c['styleProfile'][0]['label'] == '水彩', c
    mine['queued'] = 1                              # 自己有一张在排:给预计时间(秒),Penna 队列里显示
    status = json.loads(p.tool('hook_backend_status', {'settings': good})[1])
    assert status['eta'] == 200 and '我的下一张 约 3 分钟' in status['text'], status
    mine['queued'] = False
    failed, text = p.tool('hook_backend_status', {'settings': {**good, 'mode': 'edit'}})
    assert 'Nibiru 5EP Edit' in json.loads(text)['text'], text

    # 文生图:选的模型、预设、每批 2 张、尺寸取 64 的倍数、开了优先带 requestKey、画风参考传图。
    failed, text = p.tool('hook_generate', {'prompt': 'a cat', 'width': 830, 'height': 1210, 'settings': {
        **good, 'model': '3', 'preset': '7', 'batch': '2', 'priority': True, 'styleMode': 'images', 'fidelity': 0.5,
        'styleImages': [{'image': style, 'strength': 2}, {'image': style, '_on': False}]},
        'thumbs': {style: 'data:image/webp;base64,AAAA'}})
    assert not failed, text
    paths = json.loads(text)['images']
    assert len(paths) == 2 and open(paths[0], 'rb').read() == PNG and '-s40-' in paths[0], paths
    sent = generated[-1]
    assert (sent['modelId'], sent['width'], sent['height'], sent['steps'], sent['sampler'], sent['cfg'],
            sent['negativePrompt'], sent['batchSize'], sent['usePriority']) == (
        3, 832, 1216, 28, 'er_sde', 5, 'lowres', 2, True), sent
    assert sent['styleRef'] == {'mode': 'images', 'images': [{'id': 'st1', 'name': 'style.png', 'strength': 2}],
                                'fidelity': 0.5, 'profile': None}, sent['styleRef']
    # 缩略图用 Penna 交来的那张。
    assert len(sent['requestKey']) == 36 and uploads == [('style.png', 'data:image/webp;base64,AAAA')], (sent, uploads)

    # 同一张参考图再用不再传;画风档案;自己设采样参数;区域控制的布局 JSON 连成一段;会话过期自动重登。
    sessions.clear()
    layout = json.dumps({'summary': {'caption': 'two girls, park'},
                         'items': [{'label': 'character', 'caption': 'girl in red', 'bbox': [0, 0, 1, 1]}]})
    failed, text = p.tool('hook_generate', {'prompt': layout, 'settings': {
        **good, 'size': 'custom', 'width': 900, 'height': 1500, 'custom': True, 'steps': 12, 'seed': 7,
        'negative': 'bad hands', 'thinking': 'low', 'enhance': 'aggressive', 'inspiration': 'moody',
        'styleMode': 'profile'}})
    assert not failed, text
    sent = generated[-1]
    assert (sent['prompt'], sent['modelId'], sent['width'], sent['height'], sent['steps'], sent['seed'],
            sent['negativePrompt'], sent['thinking'], sent['enhanceMode'], sent['inspiration']) == (
        'two girls, park, girl in red', 5, 896, 1472, 12, 7, 'bad hands', 'low', 'aggressive', 'moody'), sent
    assert sent['styleRef']['profile'] == {'id': 'p1', 'name': '水彩'} and 'usePriority' not in sent, sent
    assert len(logins) == 2, logins

    # 图像编辑:主图、辅助图读成 data URL,最长边取 16 的倍数;没选主图说清楚。
    failed, text = p.tool('hook_generate', {'prompt': '把外套换成蓝色', 'settings': {**good, 'mode': 'edit'}})
    assert failed and '主图' in text, text
    failed, text = p.tool('hook_generate', {'prompt': '把外套换成蓝色', 'settings': {
        **good, 'mode': 'edit', 'mainImage': style, 'auxImage': style, 'longestSide': 1000, 'strength': 0.8}})
    assert not failed, text
    sent = generated[-1]
    assert (sent['modelId'], sent['generationType'], sent['longestSide'], sent['steps'], sent['cfg'],
            sent['strength'], sent['mainImage']['name']) == (9, 'image_edit', 992, 30, 3.5, 0.8, 'style.png'), sent
    assert sent['mainImage']['image'].startswith('data:image/png;base64,') and 'auxiliaryImage' in sent, sent

    # 选的模型不在了:列出能用的。
    failed, text = p.tool('hook_generate', {'prompt': 'x', 'settings': {**good, 'model': '99'}})
    assert failed and 'Nibiru 9EP' in text and 'NIBBLES Preview' in text, text

    # Penna 停下正在出的一张:插件撤掉网站上的那一单,回「已取消」。
    mid = p.start('tools/call', {'name': 'hook_generate', 'arguments': {'prompt': 'slow', 'settings': good}})
    count = len(generated)
    while len(generated) == count:
        threading.Event().wait(0.02)
    p.send({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {'requestId': mid}})
    r = p.wait(mid)['result']
    assert r['isError'] and r['content'][0]['text'] == '已取消', r
    assert cancelled == [f'b{len(generated)}'], cancelled
    p.close()

    # 画廊:按钮的工具拿不到 settings,用环境变量里的账号;R18 照网站偏好糊着;翻页、筛选、点开一张。
    p = Plugin(base, data, {'PENNA_SETTING_USERNAME': 'alice', 'PENNA_SETTING_PASSWORD': 'right'})
    failed, text = p.tool('ui_gallery', {'tab': '', 'filters': {}, 'cursor': None})
    page = json.loads(text)
    assert not failed and [t['value'] for t in page['tabs']] == ['all', 'mine', 'favorites'], page
    first, adult = page['items']
    assert (first['title'], first['subtitle'], first['badge'], first['blur']) == (
        '第 0 张', f'leaf · {first["subtitle"].split(" · ")[1]}', '', False), first
    assert (adult['badge'], adult['blur'], page['next']) == ('R18', True, '2'), (adult, page)
    assert open(first['thumb'], 'rb').read() == PNG, first
    assert [f['key'] for f in page['filters']] == ['topic', 'rating', 'model', 'sort'], page['filters']
    assert page['filters'][0]['options'][1]['label'] == 'Furry', page['filters'][0]
    failed, text = p.tool('ui_gallery', {'tab': 'all', 'filters': {'rating': 'safe', 'sort': 'views', 'topic': ''},
                                         'cursor': '2'})
    assert not failed and json.loads(text)['next'] is None, text
    assert gallery_asks[-1] == ('/api/gallery', {'limit': '30', 'cursor': '2', 'rating': 'safe', 'sort': 'views'}), gallery_asks
    failed, text = p.tool('ui_gallery', {'tab': 'favorites', 'filters': {'rating': 'r18'}})
    assert not failed and json.loads(text)['filters'] == [] and gallery_asks[-1] == (
        '/api/gallery/favorites', {'limit': '30'}), gallery_asks
    failed, text = p.tool('ui_gallery', {'open': 'g1'})
    opened = json.loads(text)
    assert not failed and open(opened['image'], 'rb').read() == PNG and opened['prompt'] == '1girl', opened
    p.close()
    server.shutdown()
    print('ok')


if __name__ == '__main__':
    main()
