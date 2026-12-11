# Penna 插件:Nibbles 出图(规范见 Penna 的 docs/plugin-spec.md「出图后端」「界面上的按钮」)。
# 在右侧栏的 Nibbles 面板里打开「用 Nibbles 出图」后,Penna 出图时调这里的 hook_generate。
# nibbles.deepghs.org 要登录(账号靠邀请码注册),用网页同一套接口:登录拿到会话 cookie,
# 提交出图后它在网站的公平队列里排,这里每隔几秒问一次,出完把图下载回来。
# 一张常要等很久,所以清单里写了 "queue": "own":Penna 把它排在单独的队列里,不堵 ComfyUI。
# 面板上的「画廊」按钮调 ui_gallery,翻网站的画廊。只用 Python 标准库。
import base64
import concurrent.futures
import datetime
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
import urllib.parse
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
GALLERY = os.path.join(DATA, 'gallery')                 # 画廊的缩略图和点开的大图(只留 3 天)
COOKIES = os.path.join(DATA, 'cookies.txt')             # 会话 cookie,重启插件不用重新登录
ACCOUNT = os.path.join(DATA, 'account.txt')             # cookie 是哪个账号的(设置里换了账号要重新登录)
STYLES = os.path.join(DATA, 'style-images.json')        # 传过的参考图:文件的 sha256 → 网站上的 id
DONE = ('completed', 'failed', 'cancelled')

# 网页版的默认参数(它的前端写死的那一份),网站的工作区默认值、预设会盖上来。
DEFAULTS = {'prompt': '', 'negativePrompt': 'bad quality,worst quality', 'modelId': '', 'batchSize': 1, 'repeat': 1,
            'width': 1024, 'height': 1024, 'steps': 8, 'cfg': 1, 'rescaleCfg': 0, 'sampler': 'euler',
            'scheduler': 'simple', 'seed': -1, 'denoise': 1, 'thinking': 'off', 'enhanceMode': 'conservative',
            'inspiration': ''}
IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp'}


def say(zh, en, hant=None):
    """照 Penna 的界面语言挑一句:英文、日文用英文,繁体中文用 hant(没写用简体)。"""
    return en if EN else (hant or zh) if HANT else zh


def setting(s, key, default=''):
    v = s.get(key)
    return default if v is None or v == '' else v


def on(s, key):
    return setting(s, key, False) in (True, 'true')


def number(value, default, lo, hi):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return min(max(n, lo), hi)


def env_settings():
    """插件卡片里的设置(Penna 启动插件时放进环境变量):按钮的工具拿不到 settings 参数时用它登录。"""
    return {k[len('PENNA_SETTING_'):].lower(): v for k, v in os.environ.items() if k.startswith('PENNA_SETTING_')}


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
        url = path if path.startswith('http') else BASE + ('' if path.startswith('/') else '/') + path
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method, headers={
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
        catalog.clear()
        _prefs['at'] = 0
        try:
            os.makedirs(DATA, exist_ok=True)
            self.jar.save(ignore_discard=True, ignore_expires=True)
            with open(ACCOUNT, 'w', encoding='utf-8') as f:
                f.write(user)
        except OSError as e:
            print('cookie 没存上:', e)

    def send(self, method, path, s, body=None, timeout=30):
        """发一个请求。没登录过或换了账号先登录;会话过期(401)重新登录再发一次。"""
        with self.lock:
            if self.user != str(setting(s, 'username')).strip():
                self.login(s)
        got = self.raw(method, path, body, timeout)
        if got[0] == 401:
            with self.lock:
                self.login(s)
            got = self.raw(method, path, body, timeout)
        if got[0] >= 400:
            raise RuntimeError(why(got[0], got[1]))
        return got

    def call(self, method, path, s, body=None, timeout=30):
        """发一个请求,返回 JSON。"""
        _, data, _ = self.send(method, path, s, body, timeout)
        try:
            return json.loads(data or b'{}')
        except ValueError:
            raise RuntimeError(say('Nibbles 返回的不是 JSON', 'Nibbles did not return JSON',
                                   'Nibbles 傳回的不是 JSON')) from None

    def save(self, url, s, stem):
        """把图下载成 stem 加照类型定的扩展名,返回路径;已经有了就不再下。"""
        for ext in ('.png', '.jpg', '.webp'):
            if os.path.exists(stem + ext):
                return stem + ext
        _, data, kind = self.send('GET', url, s, timeout=120)
        ext = '.webp' if 'webp' in kind else '.jpg' if 'jpeg' in kind else '.png'
        os.makedirs(os.path.dirname(stem), exist_ok=True)
        with open(stem + ext, 'wb') as f:
            f.write(data)
        return stem + ext


def why(code, body):
    """把网站的错误说成人话:它回 {"error": "...", "code": "..."}。"""
    try:
        j = json.loads(body or b'{}')
    except ValueError:
        j = {}
    text = str(j.get('error') or j.get('message') or '').strip()[:200] if isinstance(j, dict) else ''
    if code == 401:
        return text or say('用户名或密码不对', 'Wrong username or password', '使用者名稱或密碼不對')
    if code == 403:
        return text or say('这个账号没有出图资格', 'This account is not allowed to generate', '這個帳號沒有出圖資格')
    if code == 409:
        return text or say('已经有一样的出图在排队', 'The same generation is already queued', '已經有一樣的出圖在排隊')
    if code == 429:
        return text or say('请求太频繁,稍后再试', 'Too many requests, try again later', '請求太頻繁,稍後再試')
    return text or f'HTTP {code}'


# ---------------------------------------------------------------- 网站上有什么(模型、预设、画风档案)

class Catalog:
    """模型、能力、预设、画风档案:面板每次改设置都要问,30 秒内用记着的。"""

    def __init__(self):
        self.at, self.data = 0, None

    def clear(self):
        self.at, self.data = 0, None

    def get(self, s):
        if self.data and time.time() - self.at < 30:
            return self.data
        # 先问要登录的模型(会话过期时在这里重新登录),免得下面三个一起去登录。
        data = {'models': site.call('GET', '/api/models', s)}
        jobs = {'caps': '/api/capabilities', 'presets': '/api/presets', 'profiles': '/api/style-profiles'}
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            got = {k: pool.submit(site.call, 'GET', p, s) for k, p in jobs.items()}
            for k, f in got.items():
                try:
                    data[k] = f.result()
                except RuntimeError:
                    if k == 'presets':
                        raise
                    data[k] = {}                         # 画风档案、能力问不到不耽误出图
        self.at, self.data = time.time(), data
        return data


catalog = Catalog()
_prefs = {'at': 0, 'value': {}}
site = Site()


def models_of(cat):
    return [m for m in cat['models'].get('models') or [] if isinstance(m, dict)]


def edit_models_of(cat):
    """能做图像编辑的模型:网页版是「编辑专用的模型 + 普通模型」里被点名能编辑的那些。"""
    caps = cat['caps']
    allowed = {str(i) for i in ((caps.get('referenceModels') or {}).get('edit') or [])}
    pool = [m for m in (caps.get('editModels') or []) if isinstance(m, dict)] + models_of(cat)
    seen, out = set(), []
    for m in pool:
        mid = str(m.get('id'))
        if mid in allowed and mid not in seen:
            seen.add(mid)
            out.append(m)
    return out


def pick(models, wanted, preferred, what):
    """面板里选的(模型 id);没选用网站的偏好,再不行用第一个。选的不在了就报错列出能用的。"""
    if wanted not in (None, ''):
        for m in models:
            if str(m.get('id')) == str(wanted):
                return m
        raise RuntimeError(say(f'{what}已经不在了,可用的有:', f'The {what} is no longer available. Available: ',
                               f'{what}已經不在了,可用的有:') + '、'.join(str(m.get('name')) for m in models))
    for m in models:
        if preferred is not None and str(m.get('id')) == str(preferred):
            return m
    return models[0] if models else None


def preset_of(cat, s):
    presets = cat['presets']
    wanted = setting(s, 'preset') or presets.get('activePresetId')
    return next((p for p in presets.get('presets') or [] if str(p.get('id')) == str(wanted)), None)


def choices(cat):
    """给 Penna 面板下拉框用的选项(规范 hook_backend_status 的 choices)。
    没选过的(空的)写成网站眼下会用的那个的名字,不写「网站默认」(2026-12-11 用户要求)。"""
    def listed(items, default):
        if default is None:
            return []
        return [{'value': '', 'label': str(default.get('name'))}] + [
            {'value': str(m['id']), 'label': str(m.get('name'))} for m in items if m is not default]

    presets = cat['presets'].get('presets') or []
    active = next((x for x in presets if str(x.get('id')) == str(cat['presets'].get('activePresetId'))), None)
    out = {
        'model': listed(models_of(cat), pick(models_of(cat), '', cat['presets'].get('preferredModelId'), '')),
        'editModel': listed(edit_models_of(cat), pick(edit_models_of(cat), '', None, '')),
        'preset': listed(presets, active or {'name': say('默认参数', 'Default parameters', '預設參數')}),
    }
    profiles = [p for p in (cat['profiles'].get('profiles') or []) if isinstance(p, dict)]
    if profiles:
        # 空的(默认)就是第一个档案。
        out['styleProfile'] = [{'value': '', 'label': str(profiles[0].get('name'))}] + [
            {'value': str(p['id']), 'label': str(p.get('name'))} for p in profiles[1:]]
    for key, cap in (('sampler', 'samplers'), ('scheduler', 'schedulers')):
        if cat['caps'].get(cap):
            out[key] = [str(x) for x in cat['caps'][cap]]
    return out


# ---------------------------------------------------------------- 出图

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
    """Penna 给了尺寸(区域控制按画板)就用它;没给用面板里选的。取 64 的倍数。"""
    if not (width and height):
        size = str(setting(s, 'size', '832x1216'))
        if size == 'custom':
            width = number(setting(s, 'width', 896), 896, 256, 2560)
            height = number(setting(s, 'height', 1536), 1536, 256, 2560)
        else:
            w, _, h = size.partition('x')
            width, height = number(w, 1024, 256, 2560), number(h, 1024, 256, 2560)
    return max(256, round(width / 64) * 64), max(256, round(height / 64) * 64)


def data_url(path, what):
    """本机的图读成网页版上传用的 data URL。"""
    mime = IMAGE_TYPES.get(os.path.splitext(path)[1].lower())
    if not mime:
        raise RuntimeError(say(f'{what}要是 PNG、JPEG 或 WebP', f'The {what} must be PNG, JPEG or WebP',
                               f'{what}要是 PNG、JPEG 或 WebP'))
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError:
        raise RuntimeError(say(f'{what}读不了:', f'Cannot read the {what}: ', f'{what}讀不了:') + path) from None
    if len(data) > 10 * 1024 * 1024:
        raise RuntimeError(say(f'{what}不能超过 10 MB', f'The {what} must be under 10 MB', f'{what}不能超過 10 MB'))
    return f'data:{mime};base64,' + base64.b64encode(data).decode(), data


def style_ref(s, cat):
    """画风参考:上传的图(传过的按文件内容记着 id,网站上没了再传)或画风档案。"""
    mode = setting(s, 'styleMode', 'off')
    if mode == 'profile':
        profiles = [p for p in (cat['profiles'].get('profiles') or []) if isinstance(p, dict)]
        wanted = setting(s, 'styleProfile')
        profile = next((p for p in profiles if str(p.get('id')) == str(wanted)), profiles[0] if profiles else None)
        if profile is None:
            raise RuntimeError(say('还没有画风档案:先在 Nibbles 网站上建一个', 'No style profiles yet: create one on the '
                                   'Nibbles site first', '還沒有畫風檔案:先在 Nibbles 網站上建一個'))
        return {'mode': 'profiles', 'images': [], 'fidelity': 1,
                'profile': {'id': profile['id'], 'name': profile.get('name')}}
    if mode != 'images':
        return None
    entries = [e for e in (s.get('styleImages') or []) if isinstance(e, dict) and e.get('_on') is not False
               and str(e.get('image') or '').strip()][:4]
    if not entries:
        return None
    try:
        with open(STYLES, encoding='utf-8') as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    loaded = []
    for e in entries:
        url, data = data_url(str(e['image']), say('参考图', 'reference image', '參考圖'))
        loaded.append((e, url, hashlib.sha256(data).hexdigest()))
    ids = [known[h]['id'] for _, _, h in loaded if h in known]
    alive = set()
    if ids:
        alive = {str(i) for i in site.call('POST', '/api/style-images/check', s, {'ids': ids}).get('available') or []}
    images = []
    for e, url, h in loaded:
        name = os.path.basename(str(e['image']))
        if h not in known or str(known[h]['id']) not in alive:
            # 网站要一张缩略图(长边 256 的 WebP):Penna 在 thumbs 里交来;旧版 Penna 没给就拿原图凑。
            thumb = (s.get('_thumbs') or {}).get(str(e['image'])) or url
            image = site.call('POST', '/api/style-images', s, {'image': url, 'thumb': thumb, 'name': name},
                              timeout=120).get('image') or {}
            if 'id' not in image:
                raise RuntimeError(say('参考图没传上去', 'The reference image was not uploaded', '參考圖沒傳上去'))
            known[h] = {'id': image['id'], 'name': image.get('name') or name}
        images.append({'id': known[h]['id'], 'name': known[h]['name'],
                       'strength': number(e.get('strength', 1), 1, 0, 3)})
    try:
        with open(STYLES, 'w', encoding='utf-8') as f:
            json.dump(known, f)
    except OSError as err:
        print('参考图记录没存上:', err)
    return {'mode': 'images', 'images': images, 'fidelity': number(setting(s, 'fidelity', 1), 1, 0, 1),
            'profile': None}


def priority(body, s):
    if on(s, 'priority'):
        # 网页版同一份参数配同一个 requestKey,重发不会扣两次优先次数。
        body['usePriority'] = True
        body['requestKey'] = str(uuid.UUID(hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32]))
    return body


def generate_body(prompt, width, height, s, cat):
    presets = cat['presets']
    params = {**DEFAULTS, **(presets.get('defaultParams') or {})}
    preset = preset_of(cat, s)
    if preset:
        params.update({'rescaleCfg': 0, **(preset.get('params') or {})})
    model = pick(models_of(cat), setting(s, 'model'), presets.get('preferredModelId', params.get('modelId')),
                 say('选的模型', 'selected model', '選的模型'))
    if model is None:
        raise RuntimeError(say('这个账号没有能用的模型(可能还没有出图资格)', 'No models available for this account '
                               '(it may not be allowed to generate yet)', '這個帳號沒有能用的模型(可能還沒有出圖資格)'))
    w, h = size_of(width, height, s)
    thinking = str(setting(s, 'thinking', 'off'))
    body = {**params, 'prompt': plain_prompt(prompt), 'modelId': model.get('id'), 'width': w, 'height': h,
            'batchSize': int(number(setting(s, 'batch', 1), 1, 1, 8)), 'repeat': 1, 'thinking': thinking,
            'enhanceMode': str(setting(s, 'enhance', 'conservative')),
            'inspiration': str(setting(s, 'inspiration', '')) if thinking != 'off' else '',
            'styleRef': style_ref(s, cat)}
    if str(setting(s, 'negative', '')).strip():
        body['negativePrompt'] = str(s['negative']).strip()
    if on(s, 'custom'):
        body.update({'steps': int(number(setting(s, 'steps', 28), 28, 1, 50)),
                     'cfg': number(setting(s, 'cfg', 4), 4, 0, 30),
                     'rescaleCfg': number(setting(s, 'rescaleCfg', 0.3), 0.3, 0, 1),
                     'sampler': str(setting(s, 'sampler', 'er_sde')),
                     'scheduler': str(setting(s, 'scheduler', 'sgm_uniform')),
                     'denoise': number(setting(s, 'denoise', 1), 1, 0, 1),
                     'seed': int(number(setting(s, 'seed', -1), -1, -1, 4294967295))})
    return priority(body, s), model


def edit_body(prompt, s, cat):
    """图像编辑:Penna 的提示词当编辑指令,主图(和辅助图)在面板里选。"""
    model = pick(edit_models_of(cat), setting(s, 'editModel'), None,
                 say('选的编辑模型', 'selected edit model', '選的編輯模型'))
    if model is None:
        raise RuntimeError(say('这个账号没有能用的编辑模型', 'No edit models available for this account',
                               '這個帳號沒有能用的編輯模型'))
    main = str(setting(s, 'mainImage', '')).strip()
    if not main:
        raise RuntimeError(say('图像编辑要先在 Nibbles 面板里选一张主图', 'Pick a main image in the Nibbles panel first',
                               '圖像編輯要先在 Nibbles 面板裡選一張主圖'))
    side = int(number(setting(s, 'longestSide', 1024), 1024, 256, 2560)) // 16 * 16
    body = {'modelId': model.get('id'), 'prompt': plain_prompt(prompt),
            'negativePrompt': str(setting(s, 'negative', '')).strip(), 'longestSide': side, 'seed': -1, 'steps': 30,
            'cfg': 3.5, 'strength': number(setting(s, 'strength', 1), 1, 0, 100), 'generationType': 'image_edit',
            'mainImage': {'image': data_url(main, say('主图', 'main image', '主圖'))[0], 'name': os.path.basename(main)}}
    aux = str(setting(s, 'auxImage', '')).strip()
    if aux:
        body['auxiliaryImage'] = {'image': data_url(aux, say('辅助图', 'auxiliary image', '輔助圖'))[0],
                                  'name': os.path.basename(aux)}
    if on(s, 'custom'):
        body.update({'steps': int(number(setting(s, 'steps', 30), 30, 1, 50)),
                     'cfg': number(setting(s, 'cfg', 3.5), 3.5, 0, 50),
                     'seed': int(number(setting(s, 'seed', -1), -1, -1, 4294967295))})
    return priority(body, s), model


def eta(seconds):
    if seconds is None:
        return say('暂无足够数据', 'not enough data yet', '暫無足夠資料')
    seconds = int(seconds)
    if seconds < 60:
        return say(f'约 {seconds} 秒', f'~{seconds} sec', f'約 {seconds} 秒')
    return say(f'约 {seconds // 60} 分钟', f'~{seconds // 60} min', f'約 {seconds // 60} 分鐘')


LEVELS = (('空闲', 'Idle', '空閒'), ('顺畅', 'Light', '順暢'), ('一般', 'Moderate', '一般'),
          ('繁忙', 'Busy', '繁忙'), ('拥挤', 'Very busy', '擁擠'))


def hook_backend_status(settings=None, **_):
    """面板顶上一行:账号、模型、网站忙不忙、排队多久、优先次数;还交回面板下拉框的选项。"""
    s = settings or {}
    cat = catalog.get(s)
    edit = setting(s, 'mode', 'generate') == 'edit'
    models = edit_models_of(cat) if edit else models_of(cat)
    if not models:
        return {'text': say('这个账号还没有出图资格', 'This account cannot generate yet', '這個帳號還沒有出圖資格'),
                'warn': True, 'choices': choices(cat),
                'items': [{'text': site.user or '', 'tone': ''},
                          {'text': say('还没有出图资格', 'Not allowed to generate yet', '還沒有出圖資格'), 'tone': 'warn'}]}
    items = [(site.user or '', '')]
    try:
        key = 'editModel' if edit else 'model'
        model = pick(models, setting(s, key), None if edit else cat['presets'].get('preferredModelId'), '')
        items.append((str(model.get('name')), ''))
    except RuntimeError:
        items.append((say('选的模型不在了', 'Model unavailable', '選的模型不在了'), 'warn'))
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        asks = {k: pool.submit(site.call, 'GET', p, s) for k, p in
                (('load', '/api/load'), ('detail', '/api/load/detail'), ('left', '/api/generation-priority'))}
        got = {}
        for k, f in asks.items():
            try:
                got[k] = f.result()
            except RuntimeError:
                got[k] = None
    load, detail = got['load'] or {}, got['detail'] or {}
    wait = None
    if load.get('online') is False:
        items.append((say('生成服务未连接', 'Service offline', '生成服務未連接'), 'warn'))
    elif load.get('level'):
        items.append((say(*LEVELS[min(5, max(1, int(load['level']))) - 1]), ''))
    if detail:
        n, people = detail.get('queuedImages', 0), detail.get('users', 0)
        items.append((say(f'排队 {n} 张 / {people} 人', f'{n} queued / {people} people', f'排隊 {n} 張 / {people} 人'), ''))
        mine = detail.get('mine') or {}
        lead = (say('我的下一张', 'My next image', '我的下一張') if mine.get('queued')
                else say('现在提交', 'If submitted now', '現在提交'))
        items.append((f'{lead} {eta(mine.get("etaSeconds"))}', ''))
        if mine.get('queued') and isinstance(mine.get('etaSeconds'), (int, float)):
            wait = mine['etaSeconds']        # Penna 的出图队列里显示「预计还要约 N 分钟」
    left = (got['left'] or {}).get('remaining')
    if left is not None:
        items.append((say(f'优先 {left} 次', f'{left} priority left', f'優先 {left} 次'),
                      'warn' if on(s, 'priority') and not left else ''))
    return {'text': ' · '.join(t for t, _ in items if t), 'warn': any(tone == 'warn' for _, tone in items),
            'items': [{'text': t, 'tone': tone} for t, tone in items if t], 'choices': choices(cat), 'eta': wait}


_cancels = {}       # MCP 请求编号 → 取消用的 Event(Penna 停下这一单时发 notifications/cancelled)


def hook_generate(prompt='', width=None, height=None, settings=None, thumbs=None, _request=None, **_):
    s = {**(settings or {}), '_thumbs': thumbs or {}}
    stop = _cancels.get(_request) or threading.Event()
    cat = catalog.get(s)
    if setting(s, 'mode', 'generate') == 'edit':
        body, model = edit_body(prompt, s, cat)
    else:
        body, model = generate_body(prompt, width, height, s, cat)
    batches = site.call('POST', '/api/generations', s, body, timeout=120).get('batches') or []
    if not batches:
        raise RuntimeError(say('Nibbles 没有接下这一单', 'Nibbles did not accept the request', 'Nibbles 沒有接下這一單'))
    bid = batches[0].get('id')
    print(f'已提交 {bid}:{model.get("name")} {body.get("generationType", "generate")}')
    detail = batches[0]
    while not (detail.get('status') in DONE and not detail.get('pendingImages')):
        if stop.wait(POLL):
            # Penna 那边停下了:撤掉网站上还没出完的。
            try:
                site.call('POST', f'/api/batches/{bid}/cancel', s, {})
                print(f'已撤单 {bid}(网站上已经在画的那张会画完)')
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
    stamp = time.strftime('%Y%m%d-%H%M%S')
    paths = [site.save(image['url'], s, os.path.join(OUT, f'nibbles-{stamp}-s{image.get("seed", "")}-{i}'))
             for i, image in enumerate(detail.get('images') or []) if isinstance(image, dict) and image.get('url')]
    if not paths:
        raise RuntimeError(say('Nibbles 没有出图', 'Nibbles returned no image', 'Nibbles 沒有出圖'))
    return {'images': paths}


# ---------------------------------------------------------------- 画廊

def gallery_prefs(s):
    """网站「偏好设置 → 画廊」里的开关(直接显示 R18 缩略图这类);一分钟内用记着的。"""
    if time.time() - _prefs['at'] > 60:
        user = site.call('GET', '/api/session', s).get('user') or {}
        _prefs.update(at=time.time(), value=user.get('preferences') or {})
    return _prefs['value']


def when(text):
    try:
        return datetime.datetime.fromisoformat(str(text).replace('Z', '+00:00')).astimezone().strftime('%m-%d %H:%M')
    except ValueError:
        return ''


def safe(name):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in str(name))[:80]


def gallery_filters(page, s):
    names = {'furry': 'Furry', 'male_male': say('男男向', 'Male–male', '男男向')}
    try:
        topics = site.call('GET', '/api/gallery/topics', s).get('topics') or []
    except RuntimeError:
        topics = []

    def options(pairs):
        return [{'value': v, 'label': label} for v, label in pairs]

    return [
        {'key': 'topic', 'options': options([('', say('全部题材', 'All topics', '全部題材'))] + [
            (str(t.get('id')), names.get(t.get('id'), str(t.get('label')))) for t in topics if isinstance(t, dict)])},
        {'key': 'rating', 'options': options([
            ('', say('全部分级', 'All ratings', '全部分級')), ('safe', say('全年龄', 'All ages', '全年齡')),
            ('r18', 'R18'), ('r18g', 'R18G'), ('unrated', say('未分级', 'Unrated', '未分級'))])},
        {'key': 'model', 'options': options([('', say('全部模型', 'All models', '全部模型'))] + [
            (str(m), str(m)) for m in page.get('modelOptions') or []])},
        {'key': 'sort', 'options': options([
            ('latest', say('最新发布', 'Newest', '最新發布')), ('rating', say('评分最高', 'Highest rated', '評分最高')),
            ('views', say('最多查看', 'Most viewed', '最多查看')),
            ('downloads', say('最多下载', 'Most downloaded', '最多下載')),
            ('comments', say('最多评论', 'Most commented', '最多評論'))])},
    ]


def ui_gallery(tab='', filters=None, cursor=None, open=None, **_):
    """Penna 画廊窗口(规范第 8 节 view: gallery):列一页,或点开一张(open)。
    隐藏 R18、Furry 这类照网站的偏好设置(网站按账号筛好再给);R18 缩略图要不要先糊着也照它。"""
    s = env_settings()
    if open:
        post = site.call('GET', f'/api/gallery/{urllib.parse.quote(str(open))}', s).get('post') or {}
        if not post.get('imageUrl'):
            raise RuntimeError(say('这张图取不到', 'This image is unavailable', '這張圖取不到'))
        return {'image': site.save(post['imageUrl'], s, os.path.join(GALLERY, 'full', safe(open))),
                'prompt': post.get('prompt') or ''}
    tabs = [{'value': 'all', 'label': say('全部分享', 'All shares', '全部分享')},
            {'value': 'mine', 'label': say('我的分享', 'My shares', '我的分享')},
            {'value': 'favorites', 'label': say('我的收藏', 'My favorites', '我的收藏')}]
    tab = tab if tab in ('all', 'mine', 'favorites') else 'all'
    f = filters or {}
    query = {'limit': '30'}
    if cursor:
        query['cursor'] = cursor
    if tab == 'all':
        query.update({k: f[k] for k in ('model', 'topic', 'rating') if f.get(k)})
        if f.get('sort') and f['sort'] != 'latest':
            query['sort'] = f['sort']
    path = {'all': '/api/gallery', 'mine': '/api/gallery/mine', 'favorites': '/api/gallery/favorites'}[tab]
    page = site.call('GET', f'{path}?{urllib.parse.urlencode(query)}', s)
    show_adult = gallery_prefs(s).get('showAdultGalleryThumbnails') is True
    posts = [p for p in page.get('posts') or [] if isinstance(p, dict) and p.get('id') is not None]

    def thumb(p):
        url = p.get('thumbnailUrl') or p.get('imageUrl')
        try:
            return site.save(url, s, os.path.join(GALLERY, 'thumbs', safe(p['id']))) if url else ''
        except RuntimeError as e:
            print('缩略图没下下来:', e)
            return ''

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        thumbs = list(pool.map(thumb, posts))
    items = []
    for p, t in zip(posts, thumbs):
        title = str(p.get('text') or '').strip() or str(p.get('prompt') or '').strip()[:60]
        byline = (str(p.get('username') or ''), when(p.get('createdAt')))
        items.append({'id': str(p['id']), 'thumb': t, 'title': title, 'subtitle': ' · '.join(x for x in byline if x),
                      'badge': ('R18G' if p.get('contentRating') == 'r18g' else 'R18') if p.get('isAdult') else '',
                      'blur': bool(p.get('isAdult')) and not show_adult, 'prompt': p.get('prompt') or ''})
    return {'tabs': tabs, 'items': items, 'next': page.get('nextCursor') or None,
            'filters': gallery_filters(page, s) if tab == 'all' else []}


def tidy_gallery():
    """画廊的图只是看看:插件启动时删掉 3 天前的。"""
    cutoff = time.time() - 3 * 86400
    for root, _, files in os.walk(GALLERY):
        for name in files:
            path = os.path.join(root, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass


TOOLS = {
    'hook_backend_status': (hook_backend_status, '侧栏面板顶上的账号、排队和优先次数(Penna 调用,Agent 看不到)。', {
        'settings': {'type': 'object'},
    }),
    'hook_generate': (hook_generate, '替 Penna 出图(Penna 调用,Agent 看不到)。', {
        'prompt': {'type': 'string'}, 'width': {'type': 'integer'}, 'height': {'type': 'integer'},
        'settings': {'type': 'object'}, 'draft': {'type': 'string'},
    }),
    'ui_gallery': (ui_gallery, '面板上的「画廊」:列一页 Nibbles 画廊,或取一张大图(Penna 调用)。', {
        'tab': {'type': 'string'}, 'filters': {'type': 'object'}, 'cursor': {'type': 'string'},
        'open': {'type': 'string'},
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
                  'capabilities': {'tools': {}}, 'serverInfo': {'name': 'nibbles', 'version': '1.0.1'}}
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
    threading.Thread(target=tidy_gallery, daemon=True).start()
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
