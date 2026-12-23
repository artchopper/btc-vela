from pathlib import Path
import shutil,datetime
root=Path(r'C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE\vela_workspace')
htmlf=root/'index.html'; tsf=root/'src'/'main.ts'; cssf=root/'src'/'style.css'
backup=root.parent/'backups'/('ui_tradeflow_redesign_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
backup.mkdir(parents=True,exist_ok=False)
for f in (htmlf,tsf,cssf): shutil.copy2(f,backup/f.name)
print('BACKUP='+str(backup))
h=htmlf.read_text(encoding='utf-8')
old='''  <div class="brain-strip" id="chart-action-feed" data-tone="neutral" aria-live="polite">
    <span class="brain-strip__dot" aria-hidden="true"></span>
    <div class="brain-strip__main">
      <b data-intent-title>SCANNING MARKET</b>
      <small data-intent-detail>Waiting for verified Python Brain decision…</small>
    </div>
    <div class="brain-strip__meta">
      <span>CONF <b class="mono" data-intent-confidence>—</b></span>
      <span>SYS <b id="system-state">WAITING</b></span>
    </div>
  </div>

'''
assert h.count(old)==1
h=h.replace(old,'')
anchor='''        </div>
        <div class="chart-toolbar">
'''
panel='''        </div>
        <section class="brain-strip trade-radar" id="chart-action-feed" data-tone="neutral" data-stage="scan" aria-live="polite" aria-label="Live trade status">
          <div class="trade-radar__headline">
            <span class="brain-strip__dot" aria-hidden="true"></span>
            <div class="brain-strip__main"><b data-intent-title>SCANNING MARKET</b><small data-intent-detail>Waiting for verified Python Brain decision…</small></div>
            <div class="trade-radar__telemetry">
              <span>CONF <b class="mono" data-intent-confidence>—</b></span>
              <span>SYS <b id="system-state">WAITING</b></span>
              <span>MODE <b id="trade-mode">EXIT ONLY</b></span>
            </div>
          </div>
          <div class="trade-radar__steps">
            <div class="radar-step is-active" data-radar-step="scan"><span class="radar-step__num">01</span><span class="radar-step__body"><b>MARKET SCAN</b><small data-step-scan>LIVE FEED</small></span><i></i></div>
            <div class="radar-step" data-radar-step="validate"><span class="radar-step__num">02</span><span class="radar-step__body"><b>THESIS VALIDATION</b><small data-step-validate>AWAITING EVIDENCE</small></span><i></i></div>
            <div class="radar-step is-locked" data-radar-step="execute"><span class="radar-step__num">03</span><span class="radar-step__body"><b>EXECUTION GATE</b><small data-step-execute>ENTRY LOCKED · EXIT ONLY</small></span><i></i></div>
            <div class="trade-radar__tail"><span class="trade-radar__pulse"></span><b data-radar-summary>WAITING FOR EDGE</b><small data-radar-sub>NO ORDER SENT</small></div>
          </div>
        </section>
        <div class="chart-toolbar">
'''
assert h.count(anchor)==1
htmlf.write_text(h.replace(anchor,panel),encoding='utf-8')

s=tsf.read_text(encoding='utf-8')
old='''function paintBotIntent(state: string, action: string, reason: string, confidence: number, ctrl: {
  allow_entries?: boolean; allow_exits?: boolean; execution_policy?: string; execute_enabled?: boolean;
}): void {
'''
new='''function paintBotIntent(state: string, action: string, reason: string, confidence: number, ctrl: {
  allow_entries?: boolean; allow_exits?: boolean; execution_policy?: string; execute_enabled?: boolean;
  opportunity?: string; data_quality?: string; last_block_reason?: string;
}): void {
'''
assert s.count(old)==1
s=s.replace(old,new)
old='''  const feed = document.getElementById('chart-action-feed');
  if (feed) {
    feed.dataset.tone = tone;
    const heading = feed.querySelector('[data-intent-title]');
    const body = feed.querySelector('[data-intent-detail]');
    const conf = feed.querySelector('[data-intent-confidence]');
    if (heading) heading.textContent = title;
    if (body) body.textContent = detail;
    if (conf) conf.textContent = Math.round(confidence * 100) + '%';
  }
'''
new='''  const feed = document.getElementById('chart-action-feed');
  if (feed) {
    feed.dataset.tone = tone;
    const heading = feed.querySelector('[data-intent-title]');
    const body = feed.querySelector('[data-intent-detail]');
    const conf = feed.querySelector('[data-intent-confidence]');
    if (heading) heading.textContent = title;
    if (body) body.textContent = detail;
    if (conf) conf.textContent = Math.round(confidence * 100) + '%';

    const opportunity = String(ctrl.opportunity || '').toUpperCase();
    const quality = String(ctrl.data_quality || '').toUpperCase();
    const block = String(ctrl.last_block_reason || '').trim();
    const blockedReason = block || reason;
    const isAction = ['BUY','SELL','STRONG_BUY','STRONG_SELL'].includes(normalized) ||
      actionUpper === 'BUY' || actionUpper === 'SELL';
    const isExit = normalized === 'EXIT' || actionUpper.includes('EXIT');
    const isHold = normalized === 'HOLD';
    const hasConflict = /CONFLICT|INSUFFICIENT|NO_ACTIONABLE|MISSING|STALE|UNAVAILABLE|SPREAD|BLOCK|INVALID/i.test(blockedReason);
    const readyState = /READY|IMMINENT|ACTIONABLE/i.test(normalized) || /READY|IMMINENT/i.test(opportunity);
    const stage = isExit ? 'execute' : isAction && entriesAllowed ? 'execute' :
      (isHold || hasConflict || readyState || (opportunity && opportunity !== 'NONE')) ? 'validate' : 'scan';
    feed.dataset.stage = stage;
    const setStep = (name: string, textValue: string, status: string) => {
      const node = feed.querySelector<HTMLElement>('[data-radar-step="' + name + '"]');
      if (!node) return;
      node.classList.remove('is-done','is-active','is-blocked','is-locked');
      if (status !== 'idle') node.classList.add('is-' + status);
      const small = node.querySelector('small');
      if (small) small.textContent = textValue;
    };
    setStep('scan', quality && quality !== 'MIXED' ? 'FEED ' + quality : 'LIVE MARKET FEED', 'done');
    if (isHold || hasConflict || readyState || (opportunity && opportunity !== 'NONE')) {
      const validationText = hasConflict ? 'BLOCKED · ' + blockedReason.replaceAll('_',' ').slice(0,42) :
        readyState ? 'SETUP READY · BRAIN CONFIRMED' :
        opportunity ? 'SETUP ' + opportunity.replaceAll('_',' ') : 'WAITING · EVIDENCE NOT ALIGNED';
      setStep('validate', validationText, hasConflict ? 'blocked' : 'active');
    } else setStep('validate','AWAITING ACTIONABLE EVIDENCE','idle');

    const summary = feed.querySelector('[data-radar-summary]');
    const sub = feed.querySelector('[data-radar-sub]');
    if (isExit) {
      setStep('execute','EXIT REQUEST · AWAITING MT5','active');
      if (summary) summary.textContent='EXIT IN PROGRESS';
      if (sub) sub.textContent='WAITING FOR BROKER DEAL CONFIRMATION';
    } else if (isAction && !entriesAllowed) {
      setStep('execute','BLOCKED · ' + String(ctrl.execution_policy || 'EXIT ONLY').replaceAll('_',' '),'blocked');
      if (summary) summary.textContent='ENTRY BLOCKED BY POLICY';
      if (sub) sub.textContent='NO NEW POSITION WILL BE OPENED';
    } else if (isAction && entriesAllowed) {
      setStep('execute','ACTIONABLE · ROUTING TO GATEWAY','active');
      if (summary) summary.textContent='NEXT TRADE · EXECUTION CHECK';
      if (sub) sub.textContent='BRAIN SIGNAL IS NOT A FILL';
    } else {
      setStep('execute',entriesAllowed ? 'ARMED · WAITING FOR BRAIN' : 'ENTRY LOCKED · EXIT ONLY',entriesAllowed ? 'idle' : 'locked');
      if (summary) summary.textContent=hasConflict ? 'BLOCKED · WAITING FOR CLEAN EVIDENCE' :
        isHold ? 'WAITING · THESIS STILL UNDER REVIEW' : 'SCANNING FOR NEXT SETUP';
      if (sub) sub.textContent=entriesAllowed ? 'NO ACTIONABLE COMMAND' : 'ENTRY POLICY DISABLED · EXIT PATH AVAILABLE';
    }
    const mode = feed.querySelector('#trade-mode');
    if (mode) mode.textContent=entriesAllowed ? 'ENTRY + EXIT' : 'EXIT ONLY';
  }
'''
assert s.count(old)==1
s=s.replace(old,new)
old='''      execute_enabled: ctrl.execute_enabled === true,
    },
'''
new='''      execute_enabled: ctrl.execute_enabled === true,
      opportunity: String(d.opportunity || ''),
      data_quality: String(d.data_quality || ''),
      last_block_reason: String(ctrl.last_block_reason || ''),
    },
'''
assert s.count(old)==1
tsf.write_text(s.replace(old,new),encoding='utf-8')

css=cssf.read_text(encoding='utf-8')
css += """
/* VELA live trade radar — docked directly beneath the P/L rail */
.trade-radar{display:block;margin:0;padding:10px 14px 11px;border:0;border-bottom:1px solid var(--border);border-left:2px solid var(--cyan);border-radius:0;background:linear-gradient(90deg,rgba(0,229,255,.075),transparent 36%),linear-gradient(180deg,rgba(255,255,255,.045),rgba(7,8,20,.48));box-shadow:inset 0 1px 0 rgba(255,255,255,.055),0 8px 22px rgba(0,0,0,.18)}
.trade-radar[data-tone=buy]{border-left-color:var(--bull)}.trade-radar[data-tone=sell]{border-left-color:var(--bear)}.trade-radar[data-tone=blocked]{border-left-color:var(--amber)}.trade-radar[data-tone=exit]{border-left-color:var(--cyan)}
.trade-radar__headline{display:grid;grid-template-columns:9px minmax(220px,1fr) auto;align-items:center;gap:11px}
.trade-radar__telemetry{display:flex;align-items:center;justify-content:flex-end;gap:15px;color:var(--dim);font:600 9px var(--mono);letter-spacing:.09em;white-space:nowrap}.trade-radar__telemetry b{color:var(--text);margin-left:4px}
.trade-radar__steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr)) minmax(170px,.9fr);gap:7px;margin:10px 0 0 20px}
.radar-step{position:relative;display:flex;align-items:center;gap:9px;min-width:0;padding:7px 10px;border:1px solid rgba(157,78,221,.18);border-radius:5px;background:rgba(8,10,24,.56);transition:border-color .2s,background .2s,box-shadow .2s}
.radar-step__num{display:grid;place-items:center;flex:0 0 25px;width:25px;height:25px;border:1px solid rgba(148,163,184,.28);border-radius:50%;color:var(--dim);font:600 10px var(--mono)}
.radar-step__body{display:flex;flex-direction:column;gap:3px;min-width:0}.radar-step__body b{color:var(--muted);font:700 9px var(--mono);letter-spacing:.08em;white-space:nowrap}.radar-step__body small{overflow:hidden;color:var(--dim);font:500 8px var(--mono);letter-spacing:.045em;text-overflow:ellipsis;white-space:nowrap}
.radar-step>i{width:5px;height:5px;flex:none;margin-left:auto;border-radius:50%;background:rgba(148,163,184,.3)}
.radar-step.is-done{border-color:rgba(0,229,255,.24);background:rgba(0,229,255,.045)}.radar-step.is-done .radar-step__num{color:var(--cyan);border-color:rgba(0,229,255,.42)}.radar-step.is-done .radar-step__body b{color:var(--cyan)}.radar-step.is-done>i{background:var(--cyan);box-shadow:0 0 9px rgba(0,229,255,.7)}
.radar-step.is-active{border-color:rgba(0,229,255,.55);background:linear-gradient(100deg,rgba(0,229,255,.11),rgba(0,229,255,.025));box-shadow:inset 0 0 18px rgba(0,229,255,.045),0 0 12px rgba(0,229,255,.07)}.radar-step.is-active .radar-step__num{color:#06121a;background:var(--cyan);border-color:var(--cyan)}.radar-step.is-active .radar-step__body b{color:var(--text)}.radar-step.is-active>i{background:var(--cyan);box-shadow:0 0 11px rgba(0,229,255,.8);animation:status-breathe 1.4s ease-in-out infinite}
.radar-step.is-blocked{border-color:rgba(212,162,74,.48);background:rgba(212,162,74,.075)}.radar-step.is-blocked .radar-step__num{color:#1b1205;background:var(--amber);border-color:var(--amber)}.radar-step.is-blocked .radar-step__body b,.radar-step.is-blocked .radar-step__body small{color:var(--amber)}.radar-step.is-blocked>i{background:var(--amber);box-shadow:0 0 9px rgba(212,162,74,.65)}
.radar-step.is-locked{opacity:.68}.radar-step.is-locked .radar-step__num{border-style:dashed}
.trade-radar__tail{display:flex;flex-direction:column;justify-content:center;gap:4px;padding-left:13px;border-left:1px solid rgba(157,78,221,.24);min-width:0}.trade-radar__tail b{overflow:hidden;color:var(--text);font:700 9px var(--mono);letter-spacing:.06em;text-overflow:ellipsis;white-space:nowrap}.trade-radar__tail small{color:var(--dim);font:500 8px var(--mono);letter-spacing:.04em}.trade-radar__pulse{display:none;width:6px;height:6px;border-radius:50%;background:var(--cyan);box-shadow:0 0 10px var(--cyan)}
.trade-radar[data-stage=scan] .trade-radar__pulse,.trade-radar[data-stage=validate] .trade-radar__pulse,.trade-radar[data-stage=execute] .trade-radar__pulse{display:block}
@media(max-width:1050px){.trade-radar__steps{grid-template-columns:repeat(3,minmax(0,1fr))}.trade-radar__tail{grid-column:1/-1;padding:7px 10px 0 0;border-left:0;border-top:1px solid rgba(157,78,221,.18)}}
@media(max-width:680px){.trade-radar{padding:9px 10px}.trade-radar__headline{grid-template-columns:8px minmax(0,1fr)}.trade-radar__telemetry{grid-column:2;justify-content:flex-start;flex-wrap:wrap;gap:6px 12px}.trade-radar__steps{grid-template-columns:1fr;margin-left:0}.trade-radar__tail{grid-column:auto}}
"""
cssf.write_text(css,encoding='utf-8')
print('PATCH_APPLIED')
