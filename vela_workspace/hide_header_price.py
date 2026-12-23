from pathlib import Path
import shutil,datetime
p=Path(r'C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE\vela_workspace\src\style.css')
b=p.parent.parent.parent/'backups'/('hide_header_price_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
b.mkdir(parents=True,exist_ok=True); shutil.copy2(p,b/'style.css')
p.write_text(p.read_text(encoding='utf-8')+'\n/* Header duplicate quote removed; chart quote remains untouched */\n.term-header__price { display: none !important; }\n',encoding='utf-8')
print('BACKUP='+str(b))
print('TOP_HEADER_PRICE_HIDDEN')
