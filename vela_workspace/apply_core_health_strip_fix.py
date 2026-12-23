from pathlib import Path
import shutil, datetime
root=Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\vela_workspace")
ts=root/"src"/"main.ts"; css=root/"src"/"style.css"
backup=root.parent/"backups"/("top_system_health_fix_"+datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
backup.mkdir(parents=True,exist_ok=False)
for f in (ts,css): shutil.copy2(f,backup/f.name)
s=ts.read_text(encoding="utf-8")
old="""  if (node) node.textContent = value;

}"""
new="""  if (node) node.textContent = value;
  const mirrorIds: Record<string, string> = { 'queue-live': 'top-queue' };
  const mirrorId = mirrorIds[id];
  if (mirrorId) {
    const mirror = document.getElementById(mirrorId);
    if (mirror) {
      mirror.textContent = value;
      const n = Number(value);
      mirror.className = !Number.isFinite(n) ? 'is-neutral' : n > 0 ? 'is-warn' : 'is-good';
    }
  }

}"""
assert s.count(old)==1, "setText exact anchor mismatch"
s=s.replace(old,new,1)
old="""  node.textContent = text;

  if (ok === true) node.className = 'good';

  else if (ok === false) node.className = 'warn';

  else node.className = '';

}"""
new="""  node.textContent = text;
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
assert s.count(old)==1, "setStatus exact anchor mismatch"
ts.write_text(s.replace(old,new,1),encoding="utf-8")
c=css.read_text(encoding="utf-8")
c+="""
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
css.write_text(c,encoding="utf-8")
print("PATCH_OK")
print("BACKUP="+str(backup))
