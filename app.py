# ===== Agent Şəbəkəsi — server (Python Flask + PostgreSQL), Railway üçün =====
import os, json, time, hmac, re
from flask import Flask, request, session, jsonify, send_from_directory
from sqlalchemy import create_engine, text

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-ozunuzunkunu-yazin')
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=os.environ.get('RAILWAY_ENVIRONMENT') is not None)
if os.environ.get('RAILWAY_ENVIRONMENT'):
    app.config['PREFERRED_URL_SCHEME'] = 'https'

DB = os.environ.get('DATABASE_URL', 'sqlite:///' + os.path.join(HERE, 'test.db'))
if DB.startswith('postgres://'):
    DB = 'postgresql://' + DB[len('postgres://'):]
eng = create_engine(DB, pool_pre_ping=True, future=True)
with eng.begin() as c:
    c.execute(text("CREATE TABLE IF NOT EXISTS an_rec (kind VARCHAR(8) NOT NULL, id INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY (kind, id))"))
    c.execute(text("CREATE TABLE IF NOT EXISTS an_meta (k VARCHAR(32) NOT NULL PRIMARY KEY, v BIGINT NOT NULL DEFAULT 0)"))

KINDS = {'users': 'u', 'docs': 'd', 'files': 'f', 'log': 'l', 'cfg': 'c', 'cars': 'k', 'camp': 'p'}

class Fail(Exception):
    def __init__(self, msg, code=400): super().__init__(msg); self.code = code

def ok(d): return jsonify(d)
def err(m, code=400): r = jsonify({'ok': False, 'err': m}); r.status_code = code; return r
def sw(s, p): return bool(p) and str(s or '').startswith(p)
def i(x):
    try: return int(x)
    except Exception: return 0
def U(s): return str(s or '').strip().upper()

def meta(c, k):
    v = c.execute(text('SELECT v FROM an_meta WHERE k=:k'), {'k': k}).scalar()
    return int(v) if v is not None else 0
def set_meta(c, k, v):
    c.execute(text('INSERT INTO an_meta (k, v) VALUES (:k, :v) ON CONFLICT (k) DO UPDATE SET v=excluded.v'), {'k': k, 'v': int(v)})
def rows(c, kind):
    return {int(r[0]): json.loads(r[1]) for r in c.execute(text('SELECT id, data FROM an_rec WHERE kind=:k ORDER BY id'), {'k': kind})}
def put(c, kind, rec):
    c.execute(text('INSERT INTO an_rec (kind, id, data) VALUES (:k, :i, :d) ON CONFLICT (kind, id) DO UPDATE SET data=excluded.data'),
              {'k': kind, 'i': int(rec['id']), 'd': json.dumps(rec, ensure_ascii=False)})
def delete(c, kind, id_):
    c.execute(text('DELETE FROM an_rec WHERE kind=:k AND id=:i'), {'k': kind, 'i': int(id_)})
def has_users(c):
    return c.execute(text("SELECT 1 FROM an_rec WHERE kind='users' LIMIT 1")).first() is not None
def isF(u): return bool(u) and u.get('role') == 'founder'
def me(c):
    rk = os.environ.get('ROBOT_KEY', '')
    if rk and hmac.compare_digest(request.headers.get('X-Robot-Key', ''), rk):  # İSB robotu: qurucu adından
        return next((u for u in rows(c, 'users').values() if u.get('role') == 'founder' and u.get('active')), None)
    uid = session.get('uid')
    if not uid: return None
    u = rows(c, 'users').get(int(uid))
    return u if u and u.get('active') else None


# ---------- İSB şəhadətnaməsi PDF-indən məlumat (Çıxarış) ----------
def parse_pol(data_url):
    import base64, io
    try:
        from pypdf import PdfReader
        raw = base64.b64decode(str(data_url).split(',', 1)[1])
        pages = PdfReader(io.BytesIO(raw)).pages[:2]
        try: t = '\n'.join((p.extract_text(extraction_mode='layout') or '') for p in pages)  # etiket və dəyər ayrı qatdadır — mövqeyə görə
        except TypeError: t = '\n'.join((p.extract_text() or '') for p in pages)
        t = '\n'.join(re.sub(r'[ \t]{2,}', ' ', l).strip() for l in t.splitlines())
    except Exception:
        return None
    def g(rx):
        m = re.search(rx, t, re.I | re.M)
        v = (m.group(1).strip() if m else '')
        return '' if v in ('-', '—') else v
    def num(v):
        try: return float(re.sub(r'[^\d.]', '', str(v).replace(' ', '').replace(',', '.')) or 0)
        except Exception: return 0
    pol = {
        'pat': g(r'Şəhadətnamə\s*№\s*([A-Z]{2,5}\d+)'),
        'start': g(r'minmə tarixi və vaxtı\s*:[ \t]*([\d.]+\s[\d:]+)'), 'end': g(r'düşmə tarixi və vaxtı\s*:[ \t]*([\d.]+\s[\d:]+)'),
        'company': g(r'4\.1\.\s*Adı:[ \t]*(.+)$'), 'agent': g(r'5\.1\.\s*Adı:[ \t]*(.+)$'),
        'name': g(r'6\.1\.\s*Adı:[ \t]*(.+)$'), 'fin': g(r'6\.2\.\s*FİN:[ \t]*(\S+)'), 'dl': g(r'6\.3\.[^:]*:[ \t]*(.+)$'),
        'address': g(r'6\.4\.\s*Ünvanı:[ \t]*(.+)$'), 'phone': g(r'6\.5\.[^:]*:[ \t]*(\S+)'),
        'dqn': g(r'7\.2\.[^:]*:[ \t]*(\S+)'), 'make': g(r'7\.3\.\s*Marka:[ \t]*(.+)$'), 'model': g(r'7\.4\.\s*Model:[ \t]*(.+)$'),
        'kind': g(r'7\.5\.\s*Növü:[ \t]*(.+)$'), 'vin': g(r'7\.6\.[^:]*:[ \t]*(\S+)'), 'year': g(r'7\.9\.[^:]*:[ \t]*(\d{4})'),
        'cc': g(r'7\.10\.[^:]*:[ \t]*([\d.,]+)'), 'kg': g(r'7\.11\.[^:]*:[ \t]*([\d.,]+)'), 'seats': g(r'7\.12\.[^:]*:[ \t]*(\d+)'),
        'owners': g(r'^8\.[^:]*sayı:[ \t]*(\d+)'), 'legal': g(r'hüquqi şəxs olması:[ \t]*(\S+)'),
        'premium': g(r'11-2\.\s*Yekun sığorta haqqı \(manat\)[ \t]*:[ \t]*([\d .,]+)') or g(r'^11\.\s*Sığorta haqqı \(manat\)[ \t]*:[ \t]*([\d .,]+)'),
    }
    pol['premium'] = round(num(pol['premium']), 2)
    for k in ('cc', 'kg', 'seats', 'year'): pol[k] = int(num(pol[k])) if pol[k] else 0
    return pol if (pol['pat'] or pol['dqn']) else None

def attach_pol(c):
    docs = rows(c, 'docs'); files = None
    for d in docs.values():
        if d.get('pdf_file') and (not d.get('pol') or d.get('pol_f') != d.get('pdf_file')):
            files = files or rows(c, 'files'); f = files.get(i(d['pdf_file']))
            pol = parse_pol(f.get('data')) if f else None
            d = dict(d); d['pol'] = pol or {}; d['pol_f'] = d.get('pdf_file'); d.pop('comm', None); put(c, 'docs', d)

def earn_for(V, users, docs):
    """Qazanc: hər kəs sənədi öz faizi ilə görür; öz sənədindən tam faiz, altındakılardan faiz fərqi."""
    def cs(uid):  # yuxarıdan çıxılan cəm faiz (qurucu 0)
        u = users.get(i(uid)); 
        return sum(float((users.get(i(a)) or {}).get('cut') or 0) for a in str((u or {}).get('path', '')).split('/') if a) if u and not isF(u) else 0
    def pct(base, uid):
        return base if base <= 0 else max(0.0, round(base - cs(uid), 2))
    out, vid, vp = [], i(V['id']), str(V.get('path', ''))
    for d in docs.values():
        cm = d.get('comm') or {}
        if d.get('status') != 'tesdiq' or cm.get('base') is None: continue
        owner = users.get(i(d.get('user_id'))); op = str((owner or {}).get('path') or d.get('path') or '')
        if not (isF(V) or (op.startswith(vp) and vp)): continue
        if isF(V) and not op: op = vp
        base, prem = float(cm['base']), float(cm.get('prem') or 0)
        pv = pct(base, vid)
        if i(d.get('user_id')) == vid or not owner: share = pv
        else:
            rest = [x for x in op[len(vp):].split('/') if x] if op.startswith(vp) else []
            share = pv - (pct(base, rest[0]) if rest else 0)
        out.append({'id': i(d['id']), 'dqn': d.get('dqn'), 'owner': (owner or {}).get('name') or d.get('from_name') or '', 'own': i(d.get('user_id')) == vid,
                    'at': d.get('reviewed_at') or d.get('created_at'), 'co': cm.get('co'), 'prem': prem, 'pct': pv,
                    'amt': round(prem * pv / 100, 2), 'share': round(prem * share / 100, 2), 'sharePct': round(share, 2)})
    return out

def has_code(d):
    return bool(d.get('isb_code')) or bool(re.search(r'\bPAT\d{8,}', str(d.get('review_note') or '')))

def state_for(c, V):
    base = {'ok': True, 'hasUsers': has_users(c), 'rev': meta(c, 'rev'), 'uid': int(V['id']) if V else 0}
    if not V:
        base['state'] = {'users': [], 'docs': [], 'files': [], 'log': [], 'cfg': [], 'cars': [], 'seq': {k: 0 for k in KINDS.values()}}
        return base
    users, docs, files, log = rows(c, 'users'), rows(c, 'docs'), rows(c, 'files'), rows(c, 'log')
    vid = int(V['id']); anc = [i(x) for x in str(V.get('path', '')).split('/') if x]
    UU = []
    for id_, u in users.items():
        u = dict(u)
        if id_ != vid: u.pop('pw', None)
        if id_ == vid and not isF(V): u.pop('cut', None)  # öz çıxılan faizini görmür
        if isF(V) or sw(u.get('path'), V.get('path')): UU.append(u)
        elif id_ in anc:
            UU.append({'id': id_, 'name': u.get('name'), 'role': u.get('role'), 'path': u.get('path'), 'depth': u.get('depth', 1),
                       'parent_id': u.get('parent_id'), 'active': True, 'code': ''})
    D = [d for d in docs.values() if isF(V) or i(d.get('user_id')) == vid]
    ids = {i(d['id']) for d in D}
    base['state'] = {'users': UU, 'docs': D,
                     'files': [f for f in files.values() if i(f.get('document_id')) in ids],
                     'log': [l for l in log.values() if i(l.get('document_id')) in ids],
                     'founderPreset': meta(c, 'founderPreset'),
                     'cfg': list(rows(c, 'cfg').values()),
                     'camp': list(rows(c, 'camp').values()),
                     'cars': [k for k in rows(c, 'cars').values() if isF(V) or i(k.get('user_id')) == vid or k.get('ok')],
                     'earn': earn_for(V, users, docs),
                     'quotes': [],
                     'myCut': 0 if isF(V) else sum(float(users.get(a, {}).get('cut') or 0) for a in anc),
                     'seq': {k: meta(c, 'seq_' + k) for k in KINDS.values()}}
    return base

@app.route('/')
@app.route('/index.html')
def index():
    r = send_from_directory(HERE, 'index.html'); r.headers['Cache-Control'] = 'no-cache'; return r

@app.route('/app.apk')
def apk():
    p = os.path.join(HERE, 'app.apk')
    if not os.path.exists(p): return ('APK hələ yüklənməyib', 404)
    return send_from_directory(HERE, 'app.apk', mimetype='application/vnd.android.package-archive', as_attachment=True, download_name='AgentSebekesi.apk')

@app.route('/.well-known/assetlinks.json')
def assetlinks():
    p = os.path.join(HERE, 'assetlinks.json')
    if not os.path.exists(p): return ('[]', 200, {'Content-Type': 'application/json'})
    return send_from_directory(HERE, 'assetlinks.json', mimetype='application/json')

import base64, re as _re
@app.route('/media/<int:mid>')
def media(mid):
    with eng.connect() as c:
        if not me(c): return ('Daxil olun', 401)
        rec = rows_one(c, 'media', mid)
    if not rec: return ('Tapılmadı', 404)
    m = _re.match(r'data:([^;]+);base64,(.*)$', rec.get('data', ''), _re.S)
    if not m: return ('Səhv fayl', 500)
    from flask import Response
    raw = base64.b64decode(m.group(2))
    rng = request.headers.get('Range')
    if rng:  # video üçün hissə-hissə yükləmə
        a, _, b = rng.replace('bytes=', '').partition('-'); a = int(a or 0); b = int(b) if b else len(raw) - 1; b = min(b, len(raw) - 1)
        r = Response(raw[a:b + 1], 206, mimetype=m.group(1)); r.headers['Content-Range'] = f'bytes {a}-{b}/{len(raw)}'
    else:
        r = Response(raw, mimetype=m.group(1))
    r.headers['Accept-Ranges'] = 'bytes'; r.headers['Cache-Control'] = 'private, max-age=86400'
    return r

def rows_one(c, kind, id_):
    v = c.execute(text('SELECT data FROM an_rec WHERE kind=:k AND id=:i'), {'k': kind, 'i': int(id_)}).scalar()
    return json.loads(v) if v else None

@app.route('/manifest.json')
@app.route('/sw.js')
@app.route('/icon-192.png')
@app.route('/icon-512.png')
@app.route('/apple-touch-icon.png')
def pwa_files():
    name = request.path.lstrip('/')
    r = send_from_directory(HERE, name)
    if name == 'sw.js': r.headers['Cache-Control'] = 'no-cache'; r.headers['Service-Worker-Allowed'] = '/'
    if name == 'manifest.json': r.headers['Content-Type'] = 'application/manifest+json'
    return r

@app.route('/api.php', methods=['GET', 'POST'])
def api():
    a = request.args.get('a', '')
    inp = request.get_json(silent=True) or {}
    try:
        if a == 'state':
            with eng.connect() as c:
                V = me(c)
                if 'rev' in request.args and i(request.args['rev']) == meta(c, 'rev') and V and i(request.args.get('uid')) == int(V['id']):
                    return ok({'ok': True, 'same': True})
                return ok(state_for(c, V))

        if a == 'login':
            code, pw = U(inp.get('code')), str(inp.get('pw') or '')
            with eng.connect() as c:
                for u in rows(c, 'users').values():
                    if code and (U(u.get('code')) == code or U(u.get('username')) == code) and u.get('active') \
                            and hmac.compare_digest(str(u.get('pw') or ''), pw):
                        session.clear(); session['uid'] = int(u['id']); session.permanent = False
                        return ok(state_for(c, u))
            time.sleep(0.8); return err('Kod və ya parol səhvdir.', 401)

        if a == 'logout':
            session.clear(); return ok({'ok': True})

        if a == 'upload':
            with eng.begin() as c:
                V = me(c)
                if not isF(V): return err('Yalnız qurucu fayl yükləyə bilər', 403)
                data = str(inp.get('data') or '')
                if not data.startswith('data:') or len(data) > 30_000_000: return err('Fayl çox böyükdür (maks. ~20 MB)')
                n = c.execute(text('INSERT INTO an_meta (k, v) VALUES (:k, 1) ON CONFLICT (k) DO UPDATE SET v=an_meta.v+1 RETURNING v'), {'k': 'seq_m'}).scalar()
                put(c, 'media', {'id': int(n), 'name': str(inp.get('name') or '')[:120], 'data': data})
            return ok({'ok': True, 'id': int(n), 'url': f'/media/{int(n)}'})

        # ---------- Qiymət yoxlama: agent sorğu göndərir, robot İSB-də imzaya qədər doldurub qiyməti və maşın məlumatını oxuyur ----------
        if a == 'quoteadd':  # qiymət yoxlama = Sənədlər növbəsində xüsusi sənəd (robot imzaya qədər doldurur, imzalamır)
            with eng.begin() as c:
                V = me(c)
                if not V: return err('Giriş lazımdır', 401)
                docs = rows(c, 'docs')
                mine = [d for d in docs.values() if d.get('quote') and i(d.get('user_id')) == i(V['id']) and d.get('status') in ('yeni', 'baxilir')]
                if len(mine) >= 3: return err('Növbədə artıq 3 qiymət sorğunuz var — cavab gəlsin')
                did = int(c.execute(text('INSERT INTO an_meta (k, v) VALUES (:k, 1) ON CONFLICT (k) DO UPDATE SET v=an_meta.v+1 RETURNING v'), {'k': 'seq_d'}).scalar())
                while did in docs: did = int(c.execute(text("UPDATE an_meta SET v=v+1 WHERE k='seq_d' RETURNING v")).scalar())
                d = {k: inp.get(k) for k in ('dqn', 'texpasport', 'fin', 'birth', 'id_card', 'license', 'no_license', 'person', 'voen', 'customer_phone')}
                if not re.fullmatch(r'\d{2}[A-Z]{2}\d{3}', re.sub(r'[^A-Z0-9]', '', U(d.get('dqn')))): return err('DQN düzgün deyil (məs. 77FF777)')
                d.update(id=did, user_id=i(V['id']), path=V['path'], quote=True, q_status='yeni', status='yeni', title=f"{d.get('dqn') or ''} — 🔎 Qiymət yoxlama",
                         doc_type='', company='', note='', review_note='', created_at=time.strftime('%Y-%m-%d %H:%M', time.gmtime(time.time() + 4 * 3600)), ts=time.time())
                put(c, 'docs', d)
                lid = int(c.execute(text('INSERT INTO an_meta (k, v) VALUES (:k, 1) ON CONFLICT (k) DO UPDATE SET v=an_meta.v+1 RETURNING v'), {'k': 'seq_l'}).scalar())
                put(c, 'log', {'id': lid, 'document_id': did, 'user_id': i(V['id']), 'action': 'qiymət yoxlaması istədi', 'note': '', 'created_at': d['created_at']})
                set_meta(c, 'rev', meta(c, 'rev') + 1)
            return ok({'ok': True, 'id': did})
        if a == 'premset':  # robot: İSB-də imza səhifəsindəki sığorta haqqı
            with eng.begin() as c:
                if not isF(me(c)): return err('Yalnız robot', 403)
                d = rows_one(c, 'docs', i(inp.get('id')))
                try: pr = round(float(inp.get('premium')), 2)
                except Exception: pr = 0
                if not d or not (5 <= pr <= 20000): return ok({'ok': False})
                d = dict(d); d['isb_premium'] = pr; put(c, 'docs', d); set_meta(c, 'rev', meta(c, 'rev') + 1)
            return ok({'ok': True})
        if a == 'quoteres':
            with eng.begin() as c:
                if not isF(me(c)): return err('Yalnız robot', 403)
                d = rows_one(c, 'docs', i(inp.get('id')))
                if not d or not d.get('quote'): return ok({'ok': False})
                d = dict(d); d.update(status='qiymet', q_status='hazir' if inp.get('ok') else 'xeta', premium=inp.get('premium'), info=inp.get('info') or [], raw=str(inp.get('raw') or '')[:6000], err=str(inp.get('err') or '')[:300],
                                      done_at=time.strftime('%Y-%m-%d %H:%M', time.gmtime(time.time() + 4 * 3600)))
                put(c, 'docs', d); set_meta(c, 'rev', meta(c, 'rev') + 1)
            return ok({'ok': True})
        if a == 'claim':  # robot sənədə başlamazdan əvvəl: "bu sənədi mən vururam" — iki robot eyni sənədi vurmasın
            with eng.begin() as c:
                if not isF(me(c)): return err('Yalnız robot', 403)
                if eng.dialect.name == 'postgresql': c.execute(text('SELECT pg_advisory_xact_lock(:k)'), {'k': 770000 + i(inp.get('id'))})  # eyni anda iki robot gəlsə — növbə ilə
                d = rows_one(c, 'docs', i(inp.get('id')))
                if not d: return ok({'ok': False, 'err': 'yoxdur'})
                who, key, nowt = str(inp.get('who') or ''), str(inp.get('key') or ''), time.time()
                cl = d.get('claim') or {}
                if d.get('status') == 'tesdiq': return ok({'ok': False, 'err': 'artıq təsdiqlənib'})
                if d.get('quote'):  # qiymət yoxlamasını yalnız imzalamayan yeni robot (v7.33+) götürə bilər
                    try: vv = tuple(int(x) for x in str(inp.get('v') or '0').split('.')[:2])
                    except Exception: vv = (0,)
                    if vv < (7, 33): return ok({'ok': False, 'err': 'köhnə robot — qiymət yoxlaması üçün v7.33+ lazımdır'})
                if cl.get('who') and cl.get('who') != who and cl.get('key') == key and nowt - float(cl.get('t') or 0) < 900:
                    return ok({'ok': False, 'err': 'başqa robot vurur', 'by': cl.get('co')})
                d = dict(d); d['claim'] = {'who': who, 'co': str(inp.get('co') or ''), 'key': key, 't': nowt}; put(c, 'docs', d)
            return ok({'ok': True})
        if a == 'pdferr':  # robot: İSB PDF verməyəndə (məs. "Ödəniş edilməmiş müqavilə çap edilə bilməz") — agentə xəbər
            with eng.begin() as c:
                V = me(c)
                if not isF(V): return err('Yalnız robot', 403)
                N = lambda x: re.sub(r'[^A-Z0-9]', '', U(x)); dqn = N(inp.get('dqn')); msg = str(inp.get('msg') or '')[:300]
                docs = rows(c, 'docs')
                cand = [d for d in docs.values() if d.get('status') == 'tesdiq' and d.get('pdf_req') and not d.get('pdf_file') and N(d.get('dqn')) == dqn]
                if not cand or not msg: return ok({'ok': False})
                d = dict(sorted(cand, key=lambda x: str(x.get('pdf_req') or ''))[-1])
                if d.get('pdf_err') == msg and d.get('unpaid') and not d.get('pdf_req'): return ok({'ok': True, 'same': True})
                ts = time.strftime('%Y-%m-%d %H:%M', time.gmtime(time.time() + 4 * 3600))
                d.update(pdf_err=msg, pdf_err_at=ts, unpaid=True, paid='', pdf_req='', pdf_req_prev=1); put(c, 'docs', d)  # istək bağlanır: "Ödənilməyib"
                lid = int(c.execute(text('INSERT INTO an_meta (k, v) VALUES (:k, 1) ON CONFLICT (k) DO UPDATE SET v=an_meta.v+1 RETURNING v'), {'k': 'seq_l'}).scalar())
                put(c, 'log', {'id': lid, 'document_id': int(d['id']), 'user_id': int(V['id']), 'action': 'PDF alınmadı — Ödənilməyib', 'note': msg, 'created_at': ts})
                set_meta(c, 'rev', meta(c, 'rev') + 1)
            return ok({'ok': True, 'doc': int(d['id'])})
        if a == 'pdfarm':  # robot: "Çıxarış" hansı sətirdə basıldı (Endirilənlər proqramı üçün)
            with eng.begin() as c:
                if not isF(me(c)): return err('Yalnız robot', 403)
                put(c, 'arm', {'id': 1, 'dqn': str(inp.get('dqn') or ''), 'pat': str(inp.get('pat') or ''), 't': time.time()})
            return ok({'ok': True})
        if a == 'pdfpending':  # Endirilənlər proqramı: PDF gözləyən sənədlər + son "Çıxarış" sətri
            with eng.begin() as c:
                if not isF(me(c)): return err('Yalnız robot', 403)
                arm = rows_one(c, 'arm', 1) or {}
                pend = [{'id': d['id'], 'dqn': d.get('dqn'), 'pat': str(d.get('isb_code') or '') + ' ' + str(d.get('review_note') or '')[:200]}
                        for d in rows(c, 'docs').values() if d.get('status') == 'tesdiq' and d.get('pdf_req') and not d.get('pdf_file')]
            return ok({'ok': True, 'pending': pend, 'arm': arm if time.time() - float(arm.get('t') or 0) < 300 else None})
        if a == 'pdf':  # Robot İSB-dən "Çıxarış" PDF-ini tutub göndərir → PDF istənilən sənədə bağlanır
            with eng.begin() as c:
                V = me(c)
                if not isF(V): return err('Yalnız qurucu/robot', 403)
                data = str(inp.get('data') or '')
                if not data.startswith('data:application/pdf') or len(data) > 8_000_000: return err('PDF deyil və ya çox böyükdür')
                N = lambda x: re.sub(r'[^A-Z0-9]', '', U(x))
                dqn, pat = N(inp.get('dqn')), N(inp.get('pat'))
                pp = parse_pol(data) or {}  # PDF-in içindən DQN və şəhadətnamə № — ən etibarlı mənbə
                if pp.get('dqn'): dqn = N(pp['dqn'])
                if pp.get('pat'): pat = N(pp['pat'])
                docs = rows(c, 'docs')
                cand = [d for d in docs.values() if d.get('status') == 'tesdiq' and d.get('pdf_req') and not d.get('pdf_file')
                        and ((dqn and N(d.get('dqn')) == dqn) or (pat and pat in N(str(d.get('isb_code') or '') + str(d.get('review_note') or ''))))]
                if pat:
                    exact = [d for d in cand if pat in N(str(d.get('isb_code') or '') + str(d.get('review_note') or ''))]
                    cand = exact or cand
                if not cand: return ok({'ok': False, 'none': True, 'error': 'Bu sənəd üçün PDF istəyi yoxdur'})
                d = sorted(cand, key=lambda x: str(x.get('pdf_req') or ''))[-1]
                nx = lambda k: int(c.execute(text('INSERT INTO an_meta (k, v) VALUES (:k, 1) ON CONFLICT (k) DO UPDATE SET v=an_meta.v+1 RETURNING v'), {'k': 'seq_' + k}).scalar())
                fid, lid, ts = nx('f'), nx('l'), time.strftime('%Y-%m-%d %H:%M', time.gmtime(time.time() + 4 * 3600))
                name = (str(inp.get('name') or '') or f"{d.get('dqn')}-cixaris.pdf")[:120]
                put(c, 'files', {'id': fid, 'document_id': int(d['id']), 'name': name, 'mime': 'application/pdf', 'size': len(data) * 3 // 4, 'data': data, 'pdf': True})
                d = dict(d); d.update(pdf_file=fid, pdf_at=ts, pdf_seen=False); put(c, 'docs', d)
                put(c, 'log', {'id': lid, 'document_id': int(d['id']), 'user_id': int(V['id']), 'action': 'PDF yüklədi (robot)', 'note': name, 'created_at': ts})
                attach_pol(c); set_meta(c, 'rev', meta(c, 'rev') + 1)
            return ok({'ok': True, 'doc': int(d['id']), 'dqn': d.get('dqn')})

        if a == 'nid':
            k = request.args.get('k', '')
            if k not in KINDS.values(): return err('Səhv sorğu')
            with eng.begin() as c:
                if not me(c) and has_users(c): return err('Daxil olun', 401)
                n = c.execute(text('INSERT INTO an_meta (k, v) VALUES (:k, 1) ON CONFLICT (k) DO UPDATE SET v=an_meta.v+1 RETURNING v'), {'k': 'seq_' + k}).scalar()
            return ok({'ok': True, 'id': int(n)})

        if a == 'sync':
            with eng.begin() as c:
                sync(c, inp); attach_pol(c)
            with eng.connect() as c:
                return ok(state_for(c, me(c)))
    except Fail as e:
        return err(str(e), e.code)
    return err('Naməlum sorğu', 404)

def sync(c, inp):
    V = me(c); boot = False
    if not V:
        if has_users(c): raise Fail('Sessiya bitib — yenidən daxil olun.', 401)
        boot = True
    ch, dl, mt = inp.get('ch') or {}, inp.get('del') or {}, inp.get('meta') or {}
    users, docs, files, log = rows(c, 'users'), rows(c, 'docs'), rows(c, 'files'), rows(c, 'log')
    # --- istifadəçilər ---
    for r in ch.get('users') or []:
        id_ = i(r.get('id'))
        if id_ <= 0: raise Fail('Səhv istifadəçi')
        old = users.get(id_)
        if boot:
            if old or len(ch.get('users')) != 1 or r.get('role') != 'founder': raise Fail('İcazə yoxdur')
            r.update(path=f'/{id_}/', parent_id=None, depth=1, active=True)
        elif old:
            if not isF(V) and not sw(old.get('path'), V.get('path')): raise Fail('Bu istifadəçini dəyişməyə icazə yoxdur')
            if not r.get('pw'): r['pw'] = old.get('pw', '')
            for f in ('role', 'path', 'parent_id', 'depth'): r[f] = old.get(f)
            if id_ == int(V['id']): r['active'] = old.get('active', True); r['cut'] = old.get('cut', 0)
        else:
            p = users.get(i(r.get('parent_id')))
            if not p or (not isF(V) and not sw(p.get('path'), V.get('path'))): raise Fail('İcazə yoxdur')
            if r.get('role') == 'founder': raise Fail('İcazə yoxdur')
            r['path'] = p['path'] + f'{id_}/'; r['depth'] = i(p.get('depth') or 1) + 1
        cd = U(r.get('code'))
        if cd and any(oid != id_ and (U(o.get('code')) == cd or U(o.get('username')) == cd) for oid, o in users.items()):
            raise Fail('Bu kod artıq başqasındadır.')
        users[id_] = r; put(c, 'users', r)
        if boot: session.clear(); session['uid'] = id_; V = r
    if not V: raise Fail('Daxil olun', 401)
    vid = int(V['id'])
    own = lambda d: bool(d) and (isF(V) or i(d.get('user_id')) == vid)
    # --- sənədlər ---
    for r in ch.get('docs') or []:
        id_ = i(r.get('id'))
        if id_ <= 0: raise Fail('Səhv sənəd')
        old = docs.get(id_)
        if not old:
            if i(r.get('user_id')) != vid: raise Fail('İcazə yoxdur')
            r['path'] = V['path']
            if not isF(V): r.update(status='yeni', review_note='', isb_code=None, reviewed_by=None)
            dq = re.sub(r'[^A-Z0-9]', '', U(r.get('dqn')))
            if dq and not r.get('quote') and any(not x.get('quote') and re.sub(r'[^A-Z0-9]', '', U(x.get('dqn'))) == dq and x.get('status') in ('yeni', 'baxilir') and i(x.get('user_id')) == vid for x in docs.values()):
                continue  # eyni DQN artıq növbədədir — ikinci sənəd yaradılmır
            if dq and not re.fullmatch(r'\d{2}[A-Z]{2}\d{3}', dq): raise Fail('DQN düzgün deyil (məs. 77FF777)')
        else:
            if not own(old): raise Fail('Bu sənədi dəyişməyə icazə yoxdur')
            if not isF(V):
                r['user_id'] = old['user_id']; r['path'] = old.get('path')
                if r.get('status') not in (old.get('status'), 'yeni'): r['status'] = old.get('status')
                if (r.get('review_note') or '') not in ('', old.get('review_note') or ''): r['review_note'] = old.get('review_note') or ''
                r['isb_code'] = old.get('isb_code'); r['reviewed_by'] = old.get('reviewed_by')
                for k in ('pdf_file', 'pdf_at', 'pol', 'pol_f', 'comm', 'premium', 'info', 'q_status', 'err', 'isb_premium'): r[k] = old.get(k)  # PDF-i yalnız qurucu yükləyir
                if old.get('quote') and old.get('status') == 'qiymet' and r.get('status') == 'yeni' and not r.get('quote'): pass  # qiymətdən birbaşa imzaya göndərmə
                if r.get('pdf_req') != old.get('pdf_req'):  # yeni PDF istəyi
                    recent = time.time() - float(old.get('pdf_req_ts') or 0) < 60  # eyni sənəd: 1 dəqiqədə 1 dəfə
                    if old.get('pdf_file') or recent:  # PDF artıq verilib, və ya 1 dəqiqə keçməyib — istək qəbul edilmir
                        for k in ('pdf_req', 'pdf_req_by', 'pdf_tries', 'pdf_auto'): r[k] = old.get(k)
                    else: r['pdf_req_ts'] = time.time(); r['unpaid'] = False
                r['pdf_err'] = '' if r.get('pdf_req') != old.get('pdf_req') else old.get('pdf_err', '')  # yeni PDF istəyi köhnə xətanı silir
            else:  # qurucunun köhnə nüsxəsi serverin oxuduğu PDF məlumatını silməsin
                for k in ('pol', 'pol_f', 'isb_premium'):
                    if k in old and k not in r: r[k] = old[k]
                if 'comm' in old and 'comm' not in r and r.get('pdf_file') == old.get('pdf_file'): r['comm'] = old['comm']
            if 'claim' in old and 'claim' not in r: r['claim'] = old['claim']
            # İSB kodu verilmiş sənəd "Rədd edildi"yə (və ya geri "Yeni"yə) çevrilə bilməz
            if old.get('status') == 'tesdiq' and has_code(old) and r.get('status') in ('redd', 'yeni', 'baxilir'):
                for k in ('status', 'review_note', 'isb_code', 'reviewed_by', 'reviewed_at'): r[k] = old.get(k)
        docs[id_] = r; put(c, 'docs', r)
    # --- fayllar ---
    for r in ch.get('files') or []:
        id_ = i(r.get('id'))
        if id_ <= 0 or not own(docs.get(i(r.get('document_id')))): raise Fail('Fayl üçün icazə yoxdur')
        if len(str(r.get('data') or '')) > 6_000_000: raise Fail('Fayl çox böyükdür')
        files[id_] = r; put(c, 'files', r)
    # --- jurnal (yalnız əlavə) ---
    for r in ch.get('log') or []:
        id_ = i(r.get('id'))
        if id_ <= 0 or (id_ in log and not isF(V)) or not own(docs.get(i(r.get('document_id')))): continue
        if not isF(V): r['user_id'] = vid
        if id_ not in log and 'geri qaytardı' in str(r.get('action') or ''):
            dd = docs.get(i(r.get('document_id'))) or {}
            if dd.get('status') == 'tesdiq' and has_code(dd): continue  # kodu olan sənədə "rədd" yazısı düşməsin
        if id_ not in log:  # eyni sənədə eyni yazı təkrar düşməsin (robot bir neçə tabdan göndərəndə)
            did = i(r.get('document_id'))
            if str(r.get('action') or '').startswith('Robot') and any(i(l.get('document_id')) == did and l.get('action') == r.get('action') and (l.get('note') or '') == (r.get('note') or '') for l in log.values()): continue
        log[id_] = r; put(c, 'log', r)
    # --- kampaniyalar (yalnız qurucu yazır/silir) ---
    camps = rows(c, 'camp')
    for r in ch.get('camp') or []:
        if not isF(V): raise Fail('Kampaniyanı yalnız qurucu əlavə edə bilər')
        if i(r.get('id')) <= 0: raise Fail('Səhv kampaniya')
        put(c, 'camp', r)
    for id_ in dl.get('camp') or []:
        if not isF(V): raise Fail('İcazə yoxdur')
        k = camps.get(i(id_))
        if k:
            for m in (k.get('media') or []): delete(c, 'media', i(m.get('id')))
            delete(c, 'camp', i(id_))
    # --- tariflər (yalnız qurucu) ---
    cfg, cars = rows(c, 'cfg'), rows(c, 'cars')
    for r in ch.get('cfg') or []:
        if not isF(V): raise Fail('Tarifləri yalnız qurucu dəyişə bilər')
        if i(r.get('id')) <= 0: raise Fail('Səhv tarif')
        put(c, 'cfg', r)
    # --- agentlərin əlavə etdiyi marka/model ---
    for r in ch.get('cars') or []:
        id_ = i(r.get('id')); old = cars.get(id_)
        if id_ <= 0: raise Fail('Səhv marka')
        if old and not isF(V) and i(old.get('user_id')) != vid: raise Fail('İcazə yoxdur')
        if not old: r['user_id'] = vid
        if not isF(V): r['ok'] = (old or {}).get('ok', False)
        if len(str(r.get('make', ''))) > 60 or len(str(r.get('model', ''))) > 60: raise Fail('Ad çox uzundur')
        put(c, 'cars', r)
    for id_ in dl.get('cfg') or []:
        if isF(V): delete(c, 'cfg', i(id_))
    for id_ in dl.get('cars') or []:
        k = cars.get(i(id_))
        if k and (isF(V) or i(k.get('user_id')) == vid): delete(c, 'cars', i(id_))
    # --- silinmələr ---
    for id_ in dl.get('docs') or []:
        id_ = i(id_); d = docs.get(id_)
        if not d: continue
        if not own(d): raise Fail('Silməyə icazə yoxdur')
        delete(c, 'docs', id_)
        for fid, f in files.items():
            if i(f.get('document_id')) == id_: delete(c, 'files', fid)
        for lid, l in log.items():
            if i(l.get('document_id')) == id_: delete(c, 'log', lid)
    for id_ in dl.get('files') or []:
        f = files.get(i(id_))
        if f and own(docs.get(i(f.get('document_id')))): delete(c, 'files', i(id_))
    for id_ in dl.get('log') or []:
        if i(id_) in log and isF(V): delete(c, 'log', i(id_))
    for id_ in dl.get('users') or []:
        t = users.get(i(id_))
        if not t or i(id_) == vid: continue
        if not isF(V) and not sw(t.get('path'), V.get('path')): raise Fail('Silməyə icazə yoxdur')
        # Silinən şəxsin altındakılar bir pillə yuxarı (onun rəhbərinə) keçir; göndərdiyi sənədlər qurucuda qalır
        tp, par = str(t.get('path') or ''), users.get(i(t.get('parent_id')))
        if not par: raise Fail('Qurucunu silmək olmaz')
        pp = str(par.get('path') or '')
        for oid, o in users.items():
            if oid != i(id_) and tp and str(o.get('path') or '').startswith(tp):
                o = dict(o); o['path'] = pp + str(o['path'])[len(tp):]; o['depth'] = max(2, i(o.get('depth') or 2) - 1)
                if i(o.get('parent_id')) == i(id_): o['parent_id'] = i(par['id'])
                users[oid] = o; put(c, 'users', o)
        for did, d in docs.items():
            ch_ = False; d = dict(d)
            if tp and str(d.get('path') or '').startswith(tp): d['path'] = pp + str(d['path'])[len(tp):]; ch_ = True
            if i(d.get('user_id')) == i(id_) and not d.get('from_name'): d['from_name'] = t.get('name'); ch_ = True
            if ch_: docs[did] = d; put(c, 'docs', d)
        delete(c, 'users', i(id_))
    if isF(V) and 'founderPreset' in mt: set_meta(c, 'founderPreset', i(mt['founderPreset']))
    for kind, k in KINDS.items():
        mx = c.execute(text('SELECT MAX(id) FROM an_rec WHERE kind=:k'), {'k': kind}).scalar() or 0
        if int(mx) > meta(c, 'seq_' + k): set_meta(c, 'seq_' + k, int(mx))
    set_meta(c, 'rev', meta(c, 'rev') + 1)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 8000)))
