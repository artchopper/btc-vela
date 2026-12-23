from pathlib import Path
import shutil,datetime
p=Path(r'C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE\vela_workspace\src\main.ts')
b=p.parent.parent.parent/'backups'/('ui_pipeline_stage_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
b.mkdir(parents=True,exist_ok=True); shutil.copy2(p,b/'main.ts')
s=p.read_text(encoding='utf-8')
needle='  pushDiag(line);\n'
insert='''  const radar = document.getElementById('chart-action-feed');
  if (radar) {
    const summary = radar.querySelector('[data-radar-summary]');
    const sub = radar.querySelector('[data-radar-sub]');
    const execute = radar.querySelector('[data-radar-step="execute"]');
    const executeSmall = execute?.querySelector('small');
    const phase = phaseOf(stage);
    if (phase === 'queued') {
      if (summary) summary.textContent = 'TRADE 1/3 · GATEWAY QUEUED';
      if (sub) sub.textContent = side + ' REQUEST ACCEPTED BY GATEWAY';
      if (executeSmall) executeSmall.textContent = '01/03 · QUEUED';
      execute?.classList.add('is-active');
    } else if (phase === 'received' || phase === 'order_sent') {
      if (summary) summary.textContent = phase === 'received' ? 'TRADE 2/3 · MT5 RECEIVED' : 'TRADE 2/3 · ORDER SENT';
      if (sub) sub.textContent = 'WAITING FOR BROKER FILL CONFIRMATION';
      if (executeSmall) executeSmall.textContent = phase === 'received' ? '02/03 · MT5 RECEIVED' : '02/03 · ORDER SENT';
      execute?.classList.add('is-active');
    } else if (phase === 'filled') {
      if (summary) summary.textContent = 'TRADE 3/3 · FILLED';
      if (sub) sub.textContent = 'BROKER EXECUTION CONFIRMED';
      if (executeSmall) executeSmall.textContent = '03/03 · FILLED';
      execute?.classList.remove('is-active','is-blocked');
      execute?.classList.add('is-done');
    } else if (phase === 'rejected') {
      if (summary) summary.textContent = 'TRADE BLOCKED · NO FILL';
      if (sub) sub.textContent = reason || stage;
      if (executeSmall) executeSmall.textContent = 'BLOCKED · ' + (reason || stage).replaceAll('_',' ').slice(0,42);
      execute?.classList.remove('is-active','is-done');
      execute?.classList.add('is-blocked');
    }
  }
'''
assert s.count(needle)==1
p.write_text(s.replace(needle,insert+needle),encoding='utf-8')
print('LIVE_EXECUTION_STAGES_ADDED')
