from __future__ import annotations
import json, urllib.request, urllib.error
from pathlib import Path

ROOT=Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN")
TOKEN=(ROOT/".gateway_token").read_text(encoding="utf-8").strip()

def get(url, headers=None):
    req=urllib.request.Request(url,headers=headers or {})
    with urllib.request.urlopen(req,timeout=4) as r:
        raw=r.read().decode("utf-8",errors="replace")
        try:return json.loads(raw)
        except Exception:return raw

def pick(d, keys):
    return {k:d.get(k) for k in keys if k in d}

base="http://127.0.0.1"
try:
    h=get(base+":8787/health")
    print("WEBHOOK_HEALTH",json.dumps(pick(h,["ok","mt5_connected","mt5_quote_age_seconds","mt5_reconnect_count","mode","signal_only","allow_orders","market_feed_ok","mt5_error"]),ensure_ascii=False))
    c=h.get("brain_controller") or {}
    print("BRAIN_CONTROLLER",json.dumps(pick(c,["running","healthy","execute_enabled","allow_entries","allow_exits","execution_policy","brain_age_seconds","last_block_reason","position_pnl","operational_risk"]),ensure_ascii=False))
    mf=h.get("market_feed") or {}
    print("MARKET_FEED",json.dumps(pick(mf,["healthy","tape_healthy","book_healthy","trade_ws_connected","book_feed_connected","last_trade_age_seconds","last_book_age_seconds","bars","footprint_bars","last_error"]),ensure_ascii=False))
except Exception as e: print("WEBHOOK_ERROR",repr(e))

headers={"X-Bridge-Key":TOKEN}
for path in ("/health","/basket-status?symbol=BTCUSD","/recovery?symbol=BTCUSD","/activity"):
    try:
        x=get(base+":8788"+path,headers)
        if path=="/health":
            out=pick(x,["ok","gateway_ok","queue","queue_counts_by_symbol","overflow_count","recovery_required_count","ea_connected","ea_heartbeat_age_seconds","ea_heartbeat_count","ea_reconnects","ea_session_id","basket_reported","ea_by_symbol"])
        elif path.startswith("/basket"):
            out=x
        elif path.startswith("/recovery"):
            out={"response":x}
        else:
            ev=x.get("events",[]) if isinstance(x,dict) else []
            out={"ok":x.get("ok") if isinstance(x,dict) else None,
                 "recent_event_count":len(ev),
                 "recent":[pick(e,["event_id","side","status","reason","deal_id","deal_price","position_id","updated_at"]) for e in ev[:8]]}
        print("GATEWAY"+path,json.dumps(out,ensure_ascii=False))
    except Exception as e: print("GATEWAY"+path,"ERROR",repr(e))

try:
    r=get(base+":8787/runtime")
    print("RUNTIME_IDENTITY",json.dumps(pick(r,["ok","application_version","pid","process_start_unix","project_root","loaded_engine_sha256","disk_engine_sha256","runtime_matches_disk"]),ensure_ascii=False))
except Exception as e: print("RUNTIME_ERROR",repr(e))
