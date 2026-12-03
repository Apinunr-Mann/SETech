"""Apply the 'TBU Sales Deck' sheet status to leads in TBU Sales Desk.

Usage: python3 -I build_tbu_update.py <tbu_deck.tsv> <live-export-dir> <out-dir>
Writes one JSON per changed document plus _writes.json (ArtifactData batch entries).
"""
import csv, json, sys, glob, os, re, datetime

tsv, live, out = sys.argv[1:4]
rows = [{k: (v or '') for k, v in r.items()} for r in csv.DictReader(open(tsv, encoding='utf8'), delimiter='\t')]


def load(c):
    return {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob(f'{live}/{c}/*.json')}


deals, accs = load('deals'), load('accounts')


def norm(s):
    return re.sub(r'[^a-z0-9ก-๙]', '', s.lower())


NOW = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
TODAY, PLUS7 = '2026-12-03', '2026-12-10'
OWN = {'Bee': 'Bee', 'Ning': 'Nungning', 'Mann': 'Mann'}
ALIAS = {norm('G H Bank (ธอส.)'): norm('GH Bank (ธนาคารอาคารสงเคราะห์)'),
         norm('Tim Hortons Thailand'): norm('Tim Hortons')}
accByName = {norm(a['name']): i for i, a in accs.items()}
OPEN = {'Prospect', 'Lead In', 'Proposal Sent', 'Quotation Sent', 'Negotiation'}
ACT = {'First Call': 'โทรครั้งแรกแล้ว', 'First Mail Credential': 'ส่งอีเมล Credential แล้ว',
       'Meet Credential': 'นัดนำเสนอ Credential', 'Meet Brief': 'ประชุมรับบรีฟแล้ว',
       'No Action': 'ยังไม่ได้ติดต่อ', '': ''}
RANK = ['No Action', '', 'First Call', 'First Mail Credential', 'Meet Credential', 'Meet Brief']


def dl(d):
    y, m, dd = d.split('-')
    return f"{int(dd)}/{int(m)}"


groups = {}
for r in rows:
    if r['sales'] == 'Mann':
        continue
    k = (OWN[r['sales']], ALIAS.get(norm(r['brand']), norm(r['brand'])))
    groups.setdefault(k, []).append(r)


def plan(rs):
    r = max(rs, key=lambda x: (bool(x['date']), RANK.index(x['activity'])))
    upd = ' / '.join(dict.fromkeys(x['update'] for x in rs if x['update'] and x['update'] != '-'))
    status = next((x['status'] for x in rs if x['status']), '')
    return r, upd, status


def apply(d, r, upd, status, isnew=False):
    act, date, stage = r['activity'], r['date'], d['stage']
    if act in ('Meet Credential', 'Meet Brief') and stage == 'Prospect':
        stage = 'Lead In'
    if status:
        d['temp'] = status
    if date:
        d['nextStep'] = {'Meet Credential': 'นัดนำเสนอ Credential', 'First Mail Credential': 'ส่งอีเมล Credential',
                         'No Action': 'ติดต่อทีม MKT ตามนัด'}.get(act, act) + f" ({dl(date)})"
        d['nextDate'] = date
    elif act == 'Meet Brief':
        d['nextStep'], d['nextDate'] = 'ติดตามแพลนการตลาดปีหน้า หลังรับบรีฟ', PLUS7
    elif act in ('First Call', 'First Mail Credential'):
        d['nextStep'] = f"ติดตามผลหลัง{ACT[act].replace('แล้ว', '').strip()} (รอบ +7 วัน)"
        d['nextDate'] = PLUS7
    elif isnew and not act:
        d['nextStep'], d['nextDate'] = 'เตรียม pitch สำหรับปีหน้า', PLUS7
    elif not d.get('nextDate') or d['nextDate'] < TODAY:
        d['nextDate'] = TODAY
    line = (f"[อัปเดต 3 ธ.ค. 69 จาก TBU Sales Deck] สถานะ: {upd or '-'} · กิจกรรมล่าสุด: {ACT.get(act, act) or '-'}"
            + (f" · นัด {dl(date)}" if date else ''))
    d['note'] = line + ('\n' + d['note'] if d.get('note') else '')
    if stage != d['stage']:
        d['history'] = (d.get('history') or []) + [{'at': NOW, 'from': d['stage'], 'to': stage}]
        d['stageAt'], d['stage'], d['prob'] = NOW, stage, max(20, d.get('prob', 0))
    d['updatedAt'], d['updatedBy'] = NOW, None
    return d


writes, log, newn = [], [], 0


def emit(col, i, doc, ver=None):
    p = f'{out}/{i}.json'
    json.dump(doc, open(p, 'w'), ensure_ascii=False)
    w = {'op': 'set', 'collection': col, 'doc_id': i, 'file_path': p}
    if ver:
        w['if_version'] = ver
    writes.append(w)


for (owner, key), rs in groups.items():
    r, upd, status = plan(rs)
    aid = accByName.get(key)
    cands = [(i, d) for i, d in deals.items() if d['stage'] in OPEN and
             (norm(d.get('customer', '')) == key or (aid and d.get('accountId') == aid))]
    if cands:
        for i, d in cands:
            d = apply(dict(d), r, upd, status)
            emit('deals', i, d, 1)
            log.append(('UPD', i, owner, d['customer'], d['stage'], d['temp'], d['nextDate'], d['nextStep'][:45]))
        continue
    newn += 1
    did = 'T%03d' % newn
    if not aid:
        aid = 'TA%03d' % newn
        a = {'name': rs[0]['brand'], 'owner': owner, 'industry': '', 'lists': ['TBU Sales Deck'], 'stage': 'Prospect',
             'temp': status, 'remark': upd, 'contacts': [], 'existing': False, 'createdAt': NOW, 'updatedAt': NOW,
             'updatedBy': None}
        emit('accounts', aid, a)
    else:
        a = dict(accs[aid])
        a['owner'] = owner
        a['lists'] = sorted(set((a.get('lists') or []) + ['TBU Sales Deck']))
        a['updatedAt'] = NOW
        emit('accounts', aid, a, 2 if aid == 'a204' else 1)
    d = {'customer': a['name'], 'accountId': aid, 'product': '', 'bu': '', 'billing': 0, 'gp': 0, 'stage': 'Prospect',
         'prob': 10, 'temp': status or 'Warm', 'channel': 'Call', 'leadMonth': '2026-12', 'closeMonth': '',
         'owner': owner, 'nextStep': 'ส่งอีเมลแนะนำ + โทรตาม', 'nextDate': TODAY, 'action': '',
         'note': f"Tier {r['tier']}" if r['tier'] else '', 'lostReason': '', 'gpMonth': '', 'spread': 1, 'fcat': '',
         'history': [], 'createdAt': NOW, 'stageAt': NOW, 'updatedAt': NOW, 'updatedBy': None,
         'source': 'TBU Sales Deck'}
    d = apply(d, r, upd, status, isnew=True)
    emit('deals', did, d)
    log.append(('NEW', did, owner, d['customer'], d['stage'], d['temp'], d['nextDate'], d['nextStep'][:45], aid))

mn = 0
for r in rows:
    if r['sales'] != 'Mann' or r['update'] == 'ซ้ำ':
        continue
    key = norm(r['brand'])
    if key.startswith('cpmeiji'):
        log.append(('SKIP-MANN', r['brand']))
        continue
    if key in accByName:
        log.append(('MANN-EXISTS', r['brand']))
        continue
    mn += 1
    emit('accounts', 'TM%03d' % mn, {'name': r['brand'], 'owner': 'Mann', 'industry': '', 'lists': ['TBU Sales Deck'],
                                     'stage': 'Closed Lost', 'temp': '',
                                     'remark': f"คัดออกจาก TBU Sales Deck (Tier {r['tier']}): {r['update']}",
                                     'contacts': [], 'existing': False, 'createdAt': NOW, 'updatedAt': NOW,
                                     'updatedBy': None})
    log.append(('MANN-ACC', r['brand'], r['update']))

json.dump(writes, open(out + '/_writes.json', 'w'))
for l in log:
    print(*l, sep=' | ')
print(len(writes), 'writes')
