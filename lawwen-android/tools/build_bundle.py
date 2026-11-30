"""Builds the offline bundle of «لوّن واكتشف» into app/src/main/assets (run from repo root)."""
import json, os, re, shutil, sys, time, urllib.request

SITE = os.environ.get('LAWWEN_SITE', 'https://rtstudio.store')
ROOT = os.getcwd()
ASSETS = os.path.join(ROOT, 'lawwen-android', 'app', 'src', 'main', 'assets')


def get(url, tries=20):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'lawwen-build'}), timeout=120) as r:
                return r.read()
        except Exception as exc:
            print(f'  retry {k + 1} {url}: {exc}', flush=True)
            time.sleep(15)
    sys.exit(f'failed to download {url}')


shutil.rmtree(ASSETS, ignore_errors=True)
os.makedirs(ASSETS)
for rel in ['static/kids/baloo.ttf', 'static/kids/yamen.webp', 'static/kids/sham.webp',
            'static/kids/color/icon-192.png', 'static/kids/color/apple-180.png']:
    dst = os.path.join(ASSETS, rel); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy(os.path.join(ROOT, rel), dst)
for d in ['pages', 'thumbs']:
    shutil.copytree(os.path.join(ROOT, 'static/kids/color', d), os.path.join(ASSETS, 'static/kids/color', d))

page = get(f'{SITE}/kids-world/color/').decode('utf-8')
m = re.search(r'window\.__AUDIO_CODES=(\[[^\]]*\])', page)
codes = json.loads(m.group(1)) if m else []
if len(codes) < int(os.environ.get('LAWWEN_MIN_CLIPS', '50')):
    sys.exit(f'only {len(codes)} voice clips listed — refusing to build an incomplete app')
adir = os.path.join(ASSETS, 'kids-world', 'audio'); os.makedirs(adir)
for c in codes:
    local = os.path.join(ROOT, 'static/kids/audio', f'{c}.mp3')
    if os.path.exists(local):
        shutil.copy(local, os.path.join(adir, f'{c}.mp3'))
    else:
        with open(os.path.join(adir, f'{c}.mp3'), 'wb') as fh:
            fh.write(get(f'{SITE}/kids-world/audio/{c}.mp3'))
print(f'{len(codes)} voice clips bundled')

html = open(os.path.join(ROOT, 'templates/lawwen_app.html'), encoding='utf-8').read()
html = html.replace('{% raw %}', '').replace('{% endraw %}', '')
html = html.replace('<script>', f'<script>window.__NATIVE=true;window.__AUDIO_CODES={json.dumps(codes)};</script>\n<script>', 1)
html = re.sub(r'<link rel="manifest"[^>]*>\n?', '', html)
open(os.path.join(ASSETS, 'index.html'), 'w', encoding='utf-8').write(html)
total = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(ASSETS) for f in fs)
print(f'bundle ready: {total // 1024} KB')
