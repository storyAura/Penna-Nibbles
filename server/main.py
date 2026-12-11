# Penna 插件:Nibbles 出图(规范见 Penna 的 docs/plugin-spec.md「出图后端」)。
# 在右侧栏的 Nibbles 面板里打开「用 Nibbles 出图」后,Penna 出图时调这里的 hook_generate。
# nibbles.deepghs.org 要登录(账号靠邀请码注册),用网页同一套接口:登录拿到会话 cookie,
# 提交出图后它在网站的公平队列里排,这里每隔几秒问一次,出完把图下载回来。
# 一张常要等很久,所以清单里写了 "queue": "own":Penna 把它排在单独的队列里,不堵 ComfyUI。
# 只用 Python 标准库。
import hashlib
import http.cookiejar
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid

# stdout 只给 MCP 用,别的输出都进插件日志。
_mcp_out, sys.stdout = sys.stdout, sys.stderr

# 测试时换成假的服务器(server/check.py)。
BASE = os.environ.get('NIBBLES_BASE_URL', 'https://nibbles.deepghs.org').rstrip('/')
POLL = float(os.environ.get('NIBBLES_POLL', '3'))      # 隔几秒问一次进度
LANG = os.environ.get('PENNA_LANG', 'zh')
EN = LANG in ('en', 'ja')
HANT = LANG == 'zh-Hant'
DATA = os.environ.get('PENNA_DATA_DIR') or os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(DATA, 'out')
COOKIES = os.path.join(DATA, 'cookies.txt')             # 会话 cookie,重启插件不用重新登录
ACCOUNT = os.path.join(DATA, 'account.txt')             # cookie 是哪个账号的(设置里换了账号要重新登录)
DONE = ('completed', 'failed', 'cancelled')

# 网页版的默认参数(它的前端写死的那一份),网站的工作区默认值会盖上来。
DEFAULTS = {'prompt': '', 'negativePrompt': 'bad quality,worst quality', 'modelId': '', 'batchSize': 1, 'repeat': 1,
            'width': 1024, 'height': 1024, 'steps': 8, 'cfg': 1, 'rescaleCfg': 0, 'sampler': 'euler',
            'scheduler': 'simple', 'seed': -1, 'denoise': 1, 'thinking': 'off', 'enhanceMode': 'conservative',
            'inspiration': ''}


def say(zh, en, hant=None):
    """照 Penna 的界面语言挑一句:英文、日文用英文,繁体中文用 hant(没写用简体)。"""
    return en if EN else (hant or zh) if HANT else zh


def setting(s, key, default=''):
    v = s.get(key)
    return default if v is None or v == '' else v


def number(value, default, lo, hi):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return min(max(n, lo), hi)


# ---------------------------------------------------------------- 和网站说话

class Site:
    """一个登录会话:cookie 存进插件数据文件夹;收到 401 时用设置里的账号重新登录一次。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.jar = http.cookiejar.MozillaCookieJar(COOKIES)
        try:
            self.jar.load(ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError):
            pass
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        try:
            with open(ACCOUNT, encoding='utf-8') as f:
                self.user = f.read().strip() or None     # 登录的是哪个账号
        except OSError:
            self.user = None

    def raw(self, method, path, body=None, timeout=30):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(BASE + path, data=data, method=method, headers={
            'Content-Type': 'application/json', 'Accept': 'application/json',
            # 网站只认自己网页发来的写请求,照网页带上来源。
            'Origin': BASE, 'Referer': BASE + '/', 'User-Agent': 'Penna-Nibbles/1.0'})
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return r.status, r.read(), r.headers.get('Content-Type', '')
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers.get('Content-Type', '')
        except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
            raise RuntimeError(say('连不上 Nibbles,检查网络或代理:', 'Cannot reach Nibbles; check the network or proxy: ',
                                   '連不上 Nibbles,檢查網路或代理:') + str(getattr(e, 'reason', e))) from None

    def login(self, s):
        user = str(setting(s, 'username')).strip()
        password = str(setting(s, 'password', os.environ.get('PENNA_SETTING_PASSWORD', '')))
        if not user or not password:
            raise RuntimeError(say('在「设置 → 实验性功能 → 插件」的 Nibbles 卡片里填用户名和密码',
                                   'Enter the username and password in the Nibbles card under Settings → Experimental → Plugins',
                                   '在「設定 → 實驗性功能 → 外掛」的 Nibbles 卡片裡填使用者名稱和密碼'))
        code, body, _ = self.raw('POST', '/api/auth/login', {'username': user, 'password': password})
        if code != 200:
            raise RuntimeError(say('Nibbles 登录失败:', 'Nibbles sign-in failed: ', 'Nibbles 登入失敗:') + why(code, body))
        self.user = user
        try:
            os.makedirs(DATA, exist_ok=True)
            self.jar.save(ignore_discard=True, ignore_expires=True)
            with open(ACCOUNT, 'w', encoding='utf-8') as f:
                f.write(user)
        except OSError as e:
            print('cookie 没存上:', e)

    def call(self, method, path, s, body=None, timeout=30):
        """发一个请求,返回 JSON。没登录过或换了账号先登录;会话过期(401)重新登录再发一次。"""
        with self.lock:
            if self.user != str(setting(s, 'username')).strip():
                self.login(s)
        code, data, _ = self.raw(method, path, body, timeout)
        if code == 401:
            with self.lock:
                self.login(s)
            code, data, _ = self.raw(method, path, body, timeout)
        if code >= 400:
            raise RuntimeError(why(code, data))
        try:
            return json.loads(data or b'{}')
        except ValueError:
            raise RuntimeError(say('Nibbles 返回的不是 JSON', 'Nibbles did not return JSON',
                                   'Nibbles 傳回的不是 JSON')) from None

    def download(self, url, s):
        url = url if url.startswith('/') else '/' + url
        code, data, kind = self.raw('GET', url, timeout=120)
        if code == 401:
            with self.lock:
                self.login(s)
            code, data, kind = self.raw('GET', url, timeout=120)
        if code != 200:
            raise RuntimeError(say('图下载失败:', 'Image download failed: ', '圖下載失敗:') + why(code, data))
        return data, kind


def why(code, body):
    """把网站的错误说成人话:它回 {"error": "...", "code": "..."}。"""
    try:
        j = json.loads(body or b'{}')
    except ValueError:
        j = {}
    text = str(j.get('error') or j.get('message') or '').strip()[:200]
    if code == 401:
        return text or say('用户名或密码不对', 'Wrong username or password', '使用者名稱或密碼不對')
    if code == 403:
        return text or say('这个账号没有出图资格', 'This account is not allowed to generate', '這個帳號沒有出圖資格')
    if code == 409:
        return text or say('已经有一样的出图在排队', 'The same generation is already queued', '已經有一樣的出圖在排隊')
    if code == 429:
        return text or say('请求太频繁,稍后再试', 'Too many requests, try again later', '請求太頻繁,稍後再試')
    return text or f'HTTP {code}'


site = Site()


# ---------------------------------------------------------------- 出图

def models_of(s):
    return site.call('GET', '/api/models', s).get('models') or []


def pick_model(models, wanted, preferred):
    """设置里写了名字就按名字找(不分大小写,写一部分也行);没写用网站的偏好模型,再不行用第一个。"""
    wanted = str(wanted or '').strip().lower()
    if wanted:
        for exact in (True, False):
            for m in models:
                name = str(m.get('name', '')).lower()
                if (name == wanted) if exact else (wanted in name):
                    return m
        raise RuntimeError(say(f'Nibbles 上没有叫「{wanted}」的模型,可用的有:',
                               f'No Nibbles model named "{wanted}". Available: ',
                               f'Nibbles 上沒有叫「{wanted}」的模型,可用的有:')
                           + '、'.join(str(m.get('name')) for m in models))
    for m in models:
        if preferred is not None and str(m.get('id')) == str(preferred):
            return m
    return models[0] if models else None


def plain_prompt(prompt):
    """区域控制交来的是布局 JSON:取 summary.caption 和每一块的描述连成一段(Nibbles 不认框)。"""
    text = prompt.strip()
    if not text.startswith('{'):
        return prompt
    try:
        j = json.loads(text)
    except ValueError:
        return prompt
    summary = j.get('summary') if isinstance(j, dict) else None
    if not isinstance(summary, dict):
        return prompt
    parts = [str(summary.get('caption') or '')]
    parts += [str(i.get('caption') or '') for i in j.get('items') or [] if isinstance(i, dict)]
    return ', '.join(p.strip().strip(',') for p in parts if p.strip())


def size_of(width, height, s):
    """Penna 给了尺寸(区域控制按画板)就用它,取 64 的倍数;没给用设置里选的。"""
    if width and height:
        return max(64, round(width / 64) * 64), max(64, round(height / 64) * 64)
    w, _, h = str(setting(s, 'size', '1024x1024')).partition('x')
    try:
        return int(w), int(h)
    except ValueError:
        return 1024, 1024


def payload(prompt, width, height, s, models, presets):
    params = {**DEFAULTS, **(presets.get('defaultParams') or {})}
    model = pick_model(models, setting(s, 'model'), presets.get('preferredModelId', params.get('modelId')))
    if model is None:
        raise RuntimeError(say('这个账号没有能用的模型(可能还没有出图资格)', 'No models available for this account '
                               '(it may not be allowed to generate yet)', '這個帳號沒有能用的模型(可能還沒有出圖資格)'))
    w, h = size_of(width, height, s)
    thinking = str(setting(s, 'thinking', 'off'))
    body = {**params, 'prompt': plain_prompt(prompt), 'modelId': model.get('id'), 'width': w, 'height': h,
            'batchSize': 1, 'repeat': 1, 'styleRef': None, 'thinking': thinking,
            'enhanceMode': str(setting(s, 'enhance', 'conservative')),
            'inspiration': str(setting(s, 'inspiration', '')) if thinking != 'off' else ''}
    negative = str(setting(s, 'negative', '')).strip()
    if negative:
        body['negativePrompt'] = negative
    steps = int(number(setting(s, 'steps', 0), 0, 0, 100))
    if steps:
        body['steps'] = steps
    cfg = number(setting(s, 'cfg', 0), 0, 0, 30)
    if cfg:
        body['cfg'] = cfg
    seed = int(number(setting(s, 'seed', 0), 0, 0, 4294967295))
    body['seed'] = seed or -1
    if setting(s, 'priority', False) in (True, 'true'):
        # 网页版同一份参数配同一个 requestKey,重发不会扣两次优先次数。
        body['usePriority'] = True
        body['requestKey'] = str(uuid.UUID(hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32]))
    return body, model


def hook_backend_status(settings=None, **_):
    """Penna 右侧栏 Nibbles 面板顶上的一行:登录的账号、用哪个模型、优先次数还剩几次、排着几单。"""
    s = settings or {}
    models = models_of(s)
    if not models:
        return {'text': say('这个账号还没有出图资格', 'This account cannot generate yet', '這個帳號還沒有出圖資格'),
                'warn': True,
                'items': [{'text': site.user or '', 'tone': ''},
                          {'text': say('还没有出图资格', 'Not allowed to generate yet', '還沒有出圖資格'), 'tone': 'warn'}]}
    presets = site.call('GET', '/api/presets', s)
    items = [(site.user or '', '')]
    try:
        model = pick_model(models, setting(s, 'model'), presets.get('preferredModelId'))
        items.append((str(model.get('name')), ''))
    except RuntimeError as e:
        items.append((str(e)[:60], 'warn'))
    try:
        left = site.call('GET', '/api/generation-priority', s).get('remaining')
        if left is not None:
            tone = 'warn' if setting(s, 'priority', False) in (True, 'true') and not left else ''
            items.append((say(f'优先 {left} 次', f'{left} priority left', f'優先 {left} 次'), tone))
    except RuntimeError:
        pass
    try:
        active = site.call('GET', '/api/queue?section=active', s).get('items') or []
        if active:
            items.append((say(f'网站上排着 {len(active)} 单', f'{len(active)} queued on the site',
                              f'網站上排著 {len(active)} 單'), ''))
    except RuntimeError:
        pass
    return {'text': ' · '.join(t for t, _ in items if t), 'warn': any(tone == 'warn' for _, tone in items),
            'items': [{'text': t, 'tone': tone} for t, tone in items if t]}


_cancels = {}       # MCP 请求编号 → 取消用的 Event(Penna 停下这一单时发 notifications/cancelled)


def hook_generate(prompt='', width=None, height=None, settings=None, _request=None, **_):
    s = settings or {}
    stop = _cancels.get(_request) or threading.Event()
    models = models_of(s)
    presets = site.call('GET', '/api/presets', s)
    body, model = payload(prompt, width, height, s, models, presets)
    batches = site.call('POST', '/api/generations', s, body).get('batches') or []
    if not batches:
        raise RuntimeError(say('Nibbles 没有接下这一单', 'Nibbles did not accept the request', 'Nibbles 沒有接下這一單'))
    bid = batches[0].get('id')
    print(f'已提交 {bid}:{model.get("name")} {body["width"]}x{body["height"]}')
    detail = batches[0]
    while not (detail.get('status') in DONE and not detail.get('pendingImages')):
        if stop.wait(POLL):
            # Penna 那边停下了:撤掉网站上还没开始的。
            try:
                site.call('POST', f'/api/batches/{bid}/cancel', s, {})
            except RuntimeError as e:
                print('撤单失败:', e)
            raise RuntimeError(say('已取消', 'Cancelled', '已取消'))
        try:
            detail = site.call('GET', f'/api/queue/batch/{bid}', s).get('detail') or {}
        except RuntimeError as e:
            print('问进度失败,接着等:', e)       # 偶尔断一下不算失败
    if detail.get('status') == 'cancelled' and not detail.get('images'):
        raise RuntimeError(say('这一单在网站上被取消了', 'The request was cancelled on the site', '這一單在網站上被取消了'))
    if detail.get('status') == 'failed' and not detail.get('images'):
        raise RuntimeError(str(detail.get('error') or say('Nibbles 出图失败', 'Nibbles generation failed',
                                                          'Nibbles 出圖失敗'))[:300])
    os.makedirs(OUT, exist_ok=True)
    paths = []
    for i, image in enumerate(detail.get('images') or []):
        url = image.get('url') if isinstance(image, dict) else None
        if not url:
            continue
        data, kind = site.download(url, s)
        ext = '.webp' if 'webp' in kind else '.jpg' if 'jpeg' in kind else '.png'
        seed = image.get('seed', '')
        path = os.path.join(OUT, f'nibbles-{time.strftime("%Y%m%d-%H%M%S")}-s{seed}-{i}{ext}')
        with open(path, 'wb') as f:
            f.write(data)
        paths.append(path)
    if not paths:
        raise RuntimeError(say('Nibbles 没有出图', 'Nibbles returned no image', 'Nibbles 沒有出圖'))
    return {'images': paths}


TOOLS = {
    'hook_backend_status': (hook_backend_status, '侧栏面板顶上的账号和优先次数(Penna 调用,Agent 看不到)。', {
        'settings': {'type': 'object'},
    }),
    'hook_generate': (hook_generate, '替 Penna 出图(Penna 调用,Agent 看不到)。', {
        'prompt': {'type': 'string'}, 'width': {'type': 'integer'}, 'height': {'type': 'integer'},
        'settings': {'type': 'object'}, 'draft': {'type': 'string'},
    }),
}


# ---------------------------------------------------------------- MCP(stdio,一行一条 JSON-RPC)

_out = threading.Lock()


def send(msg):
    with _out:
        _mcp_out.write(json.dumps(msg, ensure_ascii=False) + '\n')
        _mcp_out.flush()


def call(mid, params):
    try:
        name = params.get('name')
        fn = TOOLS[name][0]
        args = dict(params.get('arguments') or {})
        if name == 'hook_generate':
            args['_request'] = mid
        text, failed = json.dumps(fn(**args), ensure_ascii=False), False
    except Exception as e:
        if not isinstance(e, RuntimeError):
            traceback.print_exc()
        text, failed = str(e)[:300] or type(e).__name__, True
    finally:
        _cancels.pop(mid, None)
    send({'jsonrpc': '2.0', 'id': mid,
          'result': {'content': [{'type': 'text', 'text': text}], 'isError': failed}})


def handle(msg):
    method, mid = msg.get('method'), msg.get('id')
    if method == 'notifications/cancelled':
        event = _cancels.get((msg.get('params') or {}).get('requestId'))
        if event:
            event.set()
        return
    if mid is None:
        return                                      # 别的通知(initialized)不用回
    if method == 'tools/call':
        _cancels[mid] = threading.Event()
        threading.Thread(target=call, args=(mid, msg.get('params') or {}), daemon=True).start()
        return
    if method == 'initialize':
        result = {'protocolVersion': (msg.get('params') or {}).get('protocolVersion', '2025-06-18'),
                  'capabilities': {'tools': {}}, 'serverInfo': {'name': 'nibbles', 'version': '1.0.0'}}
    elif method == 'tools/list':
        result = {'tools': [{'name': n, 'description': d, 'inputSchema': {'type': 'object', 'properties': props}}
                            for n, (_, d, props) in TOOLS.items()]}
    elif method == 'ping':
        result = {}
    else:
        send({'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': f'unknown method {method}'}})
        return
    send({'jsonrpc': '2.0', 'id': mid, 'result': result})


def main():
    for line in sys.stdin.buffer:
        line = line.strip()
        if not line:
            continue
        try:
            handle(json.loads(line))
        except Exception:
            traceback.print_exc()


if __name__ == '__main__':
    main()
