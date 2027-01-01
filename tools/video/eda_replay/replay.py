import json, os, pathlib, subprocess, sys, time, shutil

D = pathlib.Path(os.environ.get('PINPILOT_DEMO_DIR',
                                str(pathlib.Path.home() / 'WorkBuddy' / 'pinpilot_board_demo')))
CLI = os.environ.get('LCEDA_PRO_CLI', r'D:\Program Files\lceda-pro\lceda-pro.exe')
SID = (D / 'session.txt').read_text().strip()
OUT = D / 'rec_replay'
STOP = D / 'stop_replay.flag'
LOG = D / 'replay_log.txt'
LIB = '0819f05c4eef4c71ace90d822a990e87'

logf = open(LOG, 'w', encoding='utf-8')


def log(msg):
    line = f'[{time.strftime("%H:%M:%S")}] {msg}'
    print(line, flush=True)
    logf.write(line + '\n'); logf.flush()


def invoke(js, timeout=120, tag='', allow_fail=False):
    tmp = D / '_step.js'
    tmp.write_text(js, encoding='utf-8')
    t0 = time.time()
    try:
        r = subprocess.run([CLI, 'invoke', '--session', SID, '--code-file', str(tmp), '--timeout', str(int(timeout * 1000))],
                           capture_output=True, timeout=timeout + 40)
        out = r.stdout.decode('utf-8', 'replace')
    except subprocess.TimeoutExpired:
        out = ''
    i = out.rfind('{"ok"')
    if i < 0:
        res = {'ok': False, 'raw': out[-300:]}
    else:
        try:
            res = json.loads(out[i:].strip().splitlines()[0])
        except Exception as e:
            res = {'ok': False, 'raw': out[i:i + 300], 'parse': str(e)}
    log(f'{time.time()-t0:5.1f}s {tag} ok={res.get("ok")} {json.dumps(res.get("value", res.get("error", res.get("raw"))), ensure_ascii=False)[:260]}')
    if not res.get('ok') and not allow_fail:
        raise RuntimeError(f'{tag} failed: {json.dumps(res, ensure_ascii=False)[:500]}')
    return res


CTX = """const p = await eda.dmt_Project.getCurrentProjectInfo();
const ctx = { projectId: p.uuid, schematicName: p.data[0].schematic.name, pageName: p.data[0].schematic.page[0].name };
"""

PARTS = [
    ('U1', 'ESP32-C3-WROOM-02D-N4', 620, 430),
    ('U2', 'AMS1117-3.3_C6186', 330, 200),
    ('USB1', 'TYPE-C-31-M-12', 120, 250),
    ('C1', 'CL10A106KP8NNNC', 200, 110),
    ('C2', 'CL10B105KA8NNNC', 470, 110),
    ('C3', 'CC0603KRX7R9BB104', 330, 110),
    ('C4', 'CL10B105KA8NNNC', 340, 260),
    ('R1', '0603WAF5101T5E', 200, 360),
    ('R2', '0603WAF5101T5E', 200, 400),
    ('R3', '0603WAF1002T5E', 450, 260),
    ('R4', '0603WAF1001T5E', 200, 460),
    ('LED1', 'KT-0603R', 320, 460),
    ('SW1', 'TS-1088-02016', 340, 380),
    ('SW2', 'TS-1088-02016', 340, 320),
    ('J1', 'PZ254V-11-04P', 830, 470),
]

# ---- original part names (must match lib exactly) ----
PARTS[12] = ('SW1', 'TS-1088-AR02016', 340, 380)
PARTS[13] = ('SW2', 'TS-1088-AR02016', 340, 320)

NETS = {
    'U1:1': '3V3', 'U1:2': 'EN', 'U1:7': 'LED', 'U1:8': 'BOOT', 'U1:9': 'GND',
    'U1:11': 'RXD', 'U1:12': 'TXD', 'U1:13': 'USB_DN', 'U1:14': 'USB_DP', 'U1:19': 'GND',
    'U2:1': 'GND', 'U2:2': '3V3', 'U2:3': '5V', 'U2:4': '3V3',
    'USB1:A1B12': 'GND', 'USB1:A4B9': '5V', 'USB1:A5': 'CC1', 'USB1:B7': 'USB_DN',
    'USB1:A6': 'USB_DP', 'USB1:A7': 'USB_DN', 'USB1:B6': 'USB_DP', 'USB1:B5': 'CC2',
    'USB1:B4A9': '5V', 'USB1:B1A12': 'GND',
    'USB1:1': 'GND', 'USB1:2': 'GND', 'USB1:3': 'GND', 'USB1:4': 'GND',
    'C1:1': '5V', 'C1:2': 'GND', 'C2:1': '3V3', 'C2:2': 'GND', 'C3:1': '3V3', 'C3:2': 'GND',
    'C4:1': 'EN', 'C4:2': 'GND',
    'R1:1': 'CC1', 'R1:2': 'GND', 'R2:1': 'CC2', 'R2:2': 'GND', 'R3:1': '3V3', 'R3:2': 'EN',
    'R4:1': 'LED', 'R4:2': 'LEDA',
    'LED1:1': 'LEDA', 'LED1:2': 'GND',
    'SW1:1': 'BOOT', 'SW1:2': 'GND', 'SW2:1': 'EN', 'SW2:2': 'GND',
    'J1:1': '3V3', 'J1:2': 'GND', 'J1:3': 'TXD', 'J1:4': 'RXD',
}

FINAL_LAYOUT = {
    'U1': [1370, 560], 'USB1': [250, 600], 'U2': [560, 1010], 'C1': [600, 700], 'R1': [600, 600],
    'R2': [600, 500], 'C2': [850, 880], 'C3': [850, 780], 'R3': [850, 660], 'C4': [850, 1020],
    'SW1': [1260, 190], 'SW2': [960, 190], 'R4': [1520, 190], 'LED1': [1680, 190], 'J1': [600, 300],
}
LAYOUT_ORDER = ['U1', 'USB1', 'U2', 'C1', 'R1', 'R2', 'C2', 'C3', 'R3', 'C4', 'SW1', 'SW2', 'R4', 'LED1', 'J1']


def main():
    # 0) reset output
    if OUT.exists():
        shutil.rmtree(OUT)
    STOP.unlink(missing_ok=True)
    state = {}

    # 1) start recorder
    py = sys.executable
    rec = subprocess.Popen([py, str(D / 'recorder.py'), str(OUT), str(STOP), '0.25'], cwd=str(D))
    log(f'recorder started pid={rec.pid}')
    time.sleep(2.2)

    # 2) place components one by one
    placed = []
    for idx, (ref, name, x, y) in enumerate(PARTS):
        js = CTX + f"""
const r = await eda.sch_SourcePrimitiveComponent.add({{ ...ctx, libraryUuid: '{LIB}', name: '{name}', x: {x}, y: {y}, designator: '{ref}', rotation: 0, mirror: false }});
if (!r.ok) throw new Error(JSON.stringify(r.error));
const geo = await eda.sch_SourcePin.getGeometry({{ ...ctx, primitiveId: r.value.primitiveId }});
if (!geo.ok) throw new Error(JSON.stringify(geo.error));
await eda.sch_SourceDocument.waitForPersistReady({{ projectId: ctx.projectId, timeoutMs: 30000 }});
return {{ ref: '{ref}', id: r.value.primitiveId, pins: geo.value.map(q => ({{ num: q.pinNumber, x: q.x, y: q.y, side: q.side, pinId: q.pinId }})) }};
"""
        res = invoke(js, timeout=40, tag=f'place {ref}')
        placed.append(res['value'])
        time.sleep(0.42)

    (D / 'replay_placed.json').write_text(json.dumps(placed, ensure_ascii=False, indent=1), encoding='utf-8')
    log(f'placed {len(placed)} parts')

    # zoom to content
    invoke(CTX + "await eda.sch_SourceDocument.waitForPersistReady({ projectId: ctx.projectId, timeoutMs: 30000 });\nawait eda.dmt_EditorControl.zoomToAllPrimitives();\nreturn 'zoomed';", tag='zoom sch')
    time.sleep(1.2)

    # 3) wires + NC (single script with internal pacing)
    wire_actions = []
    nc_actions = []
    stub = 15
    for c in placed:
        for p in c['pins']:
            net = NETS.get(f"{c['ref']}:{p['num']}")
            if net:
                x2, y2 = p['x'], p['y']
                if p['side'] == 'left': x2 = p['x'] - stub
                elif p['side'] == 'right': x2 = p['x'] + stub
                elif p['side'] == 'bottom': y2 = p['y'] - stub
                elif p['side'] == 'top': y2 = p['y'] + stub
                wire_actions.append({'ref': c['ref'], 'pin': p['num'], 'net': net, 'line': [p['x'], p['y'], x2, y2]})
            else:
                nc_actions.append({'ref': c['ref'], 'id': c['id'], 'pinId': p['pinId'], 'pin': p['num']})
    log(f'wires={len(wire_actions)} nc={len(nc_actions)}')

    js_wire = CTX + f"""
const W = {json.dumps(wire_actions)};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let n = 0;
for (const w of W) {{
  const r = await eda.sch_SourcePrimitiveWire.add({{ ...ctx, line: w.line, net: w.net }});
  if (!r.ok) throw new Error(w.ref + ':' + w.pin + ' ' + JSON.stringify(r.error));
  n++;
  await sleep(240);
}}
await eda.sch_SourceDocument.waitForPersistReady({{ projectId: ctx.projectId, timeoutMs: 60000 }});
return {{ wires: n }};
"""
    invoke(js_wire, timeout=120, tag='wires')

    js_nc = CTX + f"""
const N = {json.dumps(nc_actions)};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let n = 0;
for (const q of N) {{
  const r = await eda.sch_SourcePin.setNoConnect({{ ...ctx, primitiveId: q.id, pinId: q.pinId, noConnect: true }});
  if (!r.ok) throw new Error(q.ref + ':' + q.pin + ' ' + JSON.stringify(r.error));
  n++;
  await sleep(110);
}}
await eda.sch_SourceDocument.waitForPersistReady({{ projectId: ctx.projectId, timeoutMs: 60000 }});
await eda.dmt_EditorControl.zoomToAllPrimitives();
return {{ nc: n }};
"""
    invoke(js_nc, timeout=60, tag='nc')
    time.sleep(1.0)

    # 4) fix C3 Name attr (as in original flow), then DRC + netlist
    c3 = next(c for c in placed if c['ref'] == 'C3')
    js_fix = CTX + f"""
const pid = '{c3['id']}';
const g = await eda.sch_SourcePrimitiveComponent.get({{ ...ctx, primitiveId: pid }});
const reserved = ['Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices', 'Footprint', 'FootprintName', 'Footprints', 'Unique ID'];
const props = {{}};
for (const [k, v] of Object.entries(g.value.properties || {{}})) {{ if (!reserved.includes(k)) props[k] = v; }}
props['Name'] = '={{Value}}';
const u = await eda.sch_SourcePrimitiveComponent.update({{ ...ctx, primitiveId: pid, properties: props }});
if (!u.ok) throw new Error(JSON.stringify(u.error));
await eda.sch_Document.save();
await eda.sch_SourceDocument.waitForPersistReady({{ projectId: ctx.projectId, timeoutMs: 60000 }});
await eda.sch_Document.waitForAllDocsConsistent({{ timeoutMs: 60000 }});
return 'c3 fixed';
"""
    invoke(js_fix, timeout=60, tag='fix C3')

    js_drc = """let v = [];
let ui = 'ui';
try { v = await eda.sch_Drc.check(true, true, true) || []; } catch (e) { ui = 'ERR ' + String(e); try { v = await eda.sch_Drc.check(true, false, true) || []; } catch (e2) { v = [{ err: String(e2) }]; } }
let pass = null;
try { pass = await eda.sch_Drc.check(true, false, false); } catch (e) { pass = String(e); }
return { ui, vCount: v.length, v: v.slice(0, 8), pass };"""
    invoke(js_drc, timeout=60, tag='sch DRC', allow_fail=True)
    time.sleep(0.8)

    js_net = CTX + """const f = await eda.sch_ManufactureData.getNetlistFile('PinPilot_Ctl_Net', 'Protel2');
const txt = await f.text();
return { netSize: txt.length, head: txt.slice(0, 120) };"""
    res_net = invoke(js_net, timeout=60, tag='netlist', allow_fail=True)
    time.sleep(1.4)

    # 5) switch to PCB
    js_pcb = """const pcb = (await eda.dmt_Pcb.getAllPcbsInfo())[0];
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
await eda.dmt_EditorControl.activateDocument(tabId);
await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
return { pcbUuid: pcb.uuid, tabId };"""
    invoke(js_pcb, timeout=60, tag='open PCB')
    time.sleep(1.6)

    js_imp = """const imp = await eda.pcb_Document.importChanges(undefined, true);
await eda.pcb_Document.save();
await eda.dmt_EditorControl.zoomToAllPrimitives();
const comps = await eda.pcb_PrimitiveComponent.getAll();
return { imp: 'ok', count: comps.length, comps: comps.map(c => [c.getState_Designator(), Math.round(c.getState_X()), Math.round(c.getState_Y())]) };"""
    r = invoke(js_imp, timeout=60, tag='import changes')
    time.sleep(1.8)

    # 6) board outline
    js_outline = """const poly = eda.pcb_MathPolygon.createPolygon(['R', 0, 1200, 1800, 1200, 0, 0]);
const line = await eda.pcb_PrimitivePolyline.create('', 11, poly, 10, false);
await eda.pcb_Document.save();
await eda.dmt_EditorControl.zoomToAllPrimitives();
return { outline: line ? (line.getState_PrimitiveId ? line.getState_PrimitiveId() : 'created') : null };"""
    invoke(js_outline, timeout=60, tag='outline')
    time.sleep(1.6)

    # 7) layout: move one by one
    moves = [{'d': d, 'x': FINAL_LAYOUT[d][0], 'y': FINAL_LAYOUT[d][1]} for d in LAYOUT_ORDER]
    js_layout = f"""
const M = {json.dumps(moves)};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const all = await eda.pcb_PrimitiveComponent.getAll();
const byD = {{}};
for (const c of all) byD[c.getState_Designator()] = c;
let n = 0;
for (const m of M) {{
  const c = byD[m.d];
  if (!c) continue;
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {{ x: m.x, y: m.y, rotation: 0 }});
  n++;
  await sleep(430);
}}
await eda.pcb_Document.save();
await eda.pcb_Document.zoomToBoardOutline();
return {{ moved: n }};
"""
    invoke(js_layout, timeout=60, tag='layout')
    time.sleep(1.8)

    # 8) autoroute (blocking poll inside one invoke)
    js_route = """
const job = await eda.pcb_Document.startAutoRouting({
  optimization: EPCB_AutoRoutingOptimization.COMPLETION,
  existingPrimitiveMode: EPCB_AutoRoutingExistingPrimitiveMode.REMOVE,
  engineConfig: { layers: [{ id: 1 }, { id: 2 }] },
});
if (!job || !job.jobId) throw new Error('no job');
let st = null;
for (let i = 0; i < 220; i++) {
  await new Promise(r => setTimeout(r, 1000));
  st = await eda.pcb_Document.getAutoJobStatus(job.jobId);
  if (st && /completed|failed|cancelled|error/i.test(st.state || '')) break;
}
await eda.pcb_Document.save();
const v = await eda.pcb_Drc.check(true, false, true);
const flat = [];
const walk = (g) => { if (!g) return; if (g.list) { for (const c of g.list) walk(c); } else if (g.errorType) flat.push([g.errorType, g.errorObjType, g.net || ''].join(' | ')); };
for (const g of (v || [])) walk(g);
return { job: st, drcCount: flat.length, drc: flat.slice(0, 12) };
"""
    invoke(js_route, timeout=260, tag='autoroute')
    invoke("await eda.pcb_Document.zoomToBoardOutline(); return 'z';", timeout=30, tag='zoom board')
    time.sleep(1.8)

    # 9) pour
    js_pour = """const poly = eda.pcb_MathPolygon.createPolygon(['R', 0, 1200, 1800, 1200, 0, 0]);
const p1 = await eda.pcb_PrimitivePour.create('GND', 2, poly, 'solid', false, 'GND铺铜_底层', 1, 10, false);
await eda.pcb_Document.save();
const reb = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
return { pour: p1 ? (p1.getState_PrimitiveId ? p1.getState_PrimitiveId() : 'ok') : null, reb: reb ? 'ok' : reb };"""
    invoke(js_pour, timeout=60, tag='pour')
    time.sleep(1.2)
    invoke("await eda.pcb_Document.zoomToBoardOutline(); return 'z';", timeout=30, tag='zoom board2')
    time.sleep(1.8)

    # 10) final DRC (with UI if possible) and hold
    js_final = """let v = null; let ui = 'ui';
try { v = await eda.pcb_Drc.check(true, true, true); } catch (e) { ui = 'ERR ' + String(e); v = await eda.pcb_Drc.check(true, false, true); }
const flat = [];
const walk = (g) => { if (!g) return; if (g.list) { for (const c of g.list) walk(c); } else if (g.errorType) flat.push([g.errorType, g.errorObjType, g.net || ''].join(' | ')); };
for (const g of (v || [])) walk(g);
return { ui, drcCount: flat.length, drc: flat.slice(0, 10) };"""
    invoke(js_final, timeout=60, tag='final DRC', allow_fail=True)
    time.sleep(3.2)

    # 11) stop recorder
    STOP.write_text('stop')
    rec.wait(timeout=20)
    log('DONE frames=' + str(len(list(OUT.glob('*.jpg')))))


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        log('FAILED: ' + repr(e))
        STOP.write_text('stop')