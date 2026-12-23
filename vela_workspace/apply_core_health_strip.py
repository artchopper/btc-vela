from pathlib import Path
import shutil, datetime

root = Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\vela_workspace")
html = root / "index.html"
ts = root / "src" / "main.ts"
css = root / "src" / "style.css"
backup = root.parent / "backups" / ("top_system_health_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
backup.mkdir(parents=True, exist_ok=False)
for f in (html, ts, css):
    shutil.copy2(f, backup / f.name)

h = html.read_text(encoding="utf-8")
anchor = "  </header>\n\n  <main class=\"workstation\" id=\"trading\">"
panel = """  </header>

  <section class="system-health" aria-label="Critical system health">
    <div class="system-health__label"><i></i><span>CORE SYSTEMS</span></div>
    <div class="system-health__items">
      <div class="system-health__item" data-health="ea"><span>EA HEARTBEAT</span><b id="top-ea" class="is-warn">CHECKING</b></div>
      <div class="system-health__item" data-health="gateway"><span>GATEWAY</span><b id="top-gateway" class="is-warn">CHECKING</b></div>
      <div class="system-health__item" data-health="brain"><span>PYTHON BRAIN</span><b id="top-brain" class="is-warn">CHECKING</b></div>
      <div class="system-health__item" data-health="mt5"><span>MT5 TERMINAL</span><b id="top-mt5" class="is-warn">CHECKING</b></div>
      <div class="system-health__item" data-health="feed"><span>MARKET FEED</span><b id="top-feed" class="is-warn">CHECKING</b></div>
      <div class="system-health__item" data-health="queue"><span>SIGNAL QUEUE</span><b id="top-queue" class="is-neutral">—</b></div>
    </div>
    <div class="system-health__stamp" id="top-health-updated">LIVE STATUS</div>
  </section>

  <main class="workstation" id="trading">"""
assert h.count(anchor) == 1, "HTML insertion anchor mismatch"
html.write_text(h.replace(anchor, panel), encoding="utf-8")

s = ts.read_text(encoding="utf-8")
old = """  node.textContent = value;

}"""
new = """  node.textContent = value;
  const mirrorIds: Record<string, string> = {
    'queue-live': 'top-queue',
  };
  const mirrorId = mirrorIds[id];
  if (mirrorId) {
    const mirror = document.getElementById(mirrorId);
    if (mirror) {
      mirror.textContent = value;
      mirror.className = 'is-neutral';
      const n = Number(value);
      if (Number.isFinite(n) && n > 0) mirror.className = 'is-warn';
      else if (Number.isFinite(n) && n === 0) mirror.className = 'is-good';
    }
  }

}"""
assert s.count(old) >= 1, "setText anchor missing"
s = s.replace(old, new, 1)

old = """  node.textContent = text;

  if (ok === true) node.className = 'good';

  else if (ok === false) node.className = 'warn';

  else node.className = '';

}"""
new = """  node.textContent = text;

  if (ok === true) node.className = 'good';

  else if (ok === false) node.className = 'warn';

  else node.className = '';

  const mirrorIds: Record<string, string> = {
    'ea-status': 'top-ea',
    'gateway-status': 'top-gateway',
    'brain-controller': 'top-brain',
    'mt5-status': 'top-mt5',
    'exchange-status': 'top-feed',
  };
  const mirrorId = mirrorIds[id];
  if (mirrorId) {
    const mirror = document.getElementById(mirrorId);
    if (mirror) {
      mirror.textContent = text;
      mirror.className = ok === true ? 'is-good' : ok === false ? 'is-bad' : 'is-neutral';
      const stamp = document.getElementById('top-health-updated');
      if (stamp) stamp.textContent = 'UPDATED ' + new Date().toLocaleTimeString();
    }
  }

}"""
assert s.count(old) == 1, "setStatus anchor mismatch"
ts.write_text(s.replace(old, new, 1), encoding="utf-8")

c = css.read_text(encoding="utf-8")
c += """
/* Always-visible core system health strip */
.system-health{position:relative;z-index:8;display:flex;align-items:center;gap:clamp(12px,2vw,28px);min-height:42px;padding:6px clamp(12px,2vw,22px);border-bottom:1px solid rgba(128,151,190,.2);background:linear-gradient(90deg,rgba(8,13,24,.97),rgba(13,18,33,.94) 52%,rgba(8,13,24,.97));box-shadow:0 5px 18px rgba(0,0,0,.2)}
.system-health__label{display:flex;align-items:center;gap:7px;flex:none;color:var(--dim);font:700 9px var(--mono);letter-spacing:.12em;white-space:nowrap}
.system-health__label i{width:6px;height:6px;border-radius:50%;background:var(--cyan);box-shadow:0 0 9px rgba(0,229,255,.7)}
.system-health__items{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));align-items:center;gap:8px;flex:1;min-width:0}
.system-health__item{display:flex;align-items:center;justify-content:center;gap:7px;min-width:0;padding:5px 8px;border-left:1px solid rgba(128,151,190,.15)}
.system-health__item>span{overflow:hidden;color:var(--dim);font:600 8px var(--mono);letter-spacing:.055em;text-overflow:ellipsis;white-space:nowrap}
.system-health__item>b{font:700 9px var(--mono);letter-spacing:.04em;white-space:nowrap}
.system-health__item b.is-good{color:#36d6a0}.system-health__item b.is-bad{color:#ff647c}.system-health__item b.is-warn{color:#e9b75e}.system-health__item b.is-neutral{color:var(--muted)}
.system-health__stamp{flex:none;color:var(--dim);font:500 8px var(--mono);letter-spacing:.04em;white-space:nowrap}
@media(max-width:1050px){.system-health{gap:10px;padding:6px 10px}.system-health__items{grid-template-columns:repeat(3,minmax(0,1fr));gap:3px 6px}.system-health__item{justify-content:flex-start;padding:3px 5px}.system-health__stamp{display:none}}
@media(max-width:600px){.system-health{align-items:flex-start;gap:8px;padding:7px 9px}.system-health__label{padding-top:5px;font-size:8px}.system-health__items{grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 4px}.system-health__item{gap:5px;padding:4px 5px}.system-health__item>span{font-size:7px}.system-health__item>b{font-size:8px}}
"""
css.write_text(c, encoding="utf-8")
print("PATCH_OK")
print("BACKUP=" + str(backup))
