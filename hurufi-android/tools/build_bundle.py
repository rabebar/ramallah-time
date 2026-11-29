"""Builds the offline bundle of «حروفي» into app/src/main/assets.

Run from the repository root (CI does this before Gradle):
    python hurufi-android/tools/build_bundle.py
The page comes from templates/kids_app.html; pictures/fonts from static/kids;
voice clips are downloaded from the live site (bundled + uploaded ones).
"""
import json, os, re, shutil, sys, time, urllib.request

SITE = os.environ.get('HURUFI_SITE', 'https://rtstudio.store')
ROOT = os.getcwd()
ASSETS = os.path.join(ROOT, 'hurufi-android', 'app', 'src', 'main', 'assets')


def get(url, tries=6):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'hurufi-build'}), timeout=120) as r:
                return r.read()
        except Exception as exc:  # the free server may be asleep: wait and retry
            print(f'  retry {k + 1} {url}: {exc}', flush=True)
            time.sleep(15)
    sys.exit(f'failed to download {url}')


shutil.rmtree(ASSETS, ignore_errors=True)
os.makedirs(ASSETS)

# 1) static files
for rel in ['static/kids/baloo.ttf', 'static/kids/yamen.webp', 'static/kids/sham.webp',
            'static/kids/pwa/icon-192.png', 'static/kids/pwa/apple-180.png']:
    dst = os.path.join(ASSETS, rel); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy(os.path.join(ROOT, rel), dst)
shutil.copytree(os.path.join(ROOT, 'static/kids/pics'), os.path.join(ASSETS, 'static/kids/pics'))

# 2) voice clips — the live page lists every available code
page = get(f'{SITE}/kids-world/app').decode('utf-8')
m = re.search(r'window\.__AUDIO_CODES=(\[[^\]]*\])', page)
codes = json.loads(m.group(1)) if m else []
if len(codes) < int(os.environ.get('HURUFI_MIN_CLIPS', '100')):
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

# 3) the page itself, in "native" mode
html = open(os.path.join(ROOT, 'templates/kids_app.html'), encoding='utf-8').read()
html = html.replace('{% raw %}', '').replace('{% endraw %}', '')
html = html.replace('<script>', f'<script>window.__NATIVE=true;window.__AUDIO_CODES={json.dumps(codes)};</script>\n<script>', 1)
html = re.sub(r'<link rel="manifest"[^>]*>\n?', '', html)
open(os.path.join(ASSETS, 'index.html'), 'w', encoding='utf-8').write(html)
total = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(ASSETS) for f in fs)
print(f'bundle ready: {total // 1024} KB')
