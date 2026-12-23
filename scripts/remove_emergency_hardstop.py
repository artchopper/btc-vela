from pathlib import Path
import re, shutil, datetime
p=Path(r"C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE\mql5\BTC_Vela_Executor.mq5")
s=p.read_text(encoding="utf-8-sig")
backup_dir=p.parent.parent/"backups"/("pre_remove_emergency_"+datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
backup_dir.mkdir(parents=True,exist_ok=True)
shutil.copy2(p,backup_dir/p.name)
def sub(pattern,repl,label,flags=re.S,count=1):
    global s
    s2,n=re.subn(pattern,repl,s,count=count,flags=flags)
    if n!=count: raise SystemExit(f"{label}: expected {count}, got {n}")
    s=s2
s=s.replace('No individual SL/TP; EA retains emergency basket hard-stop only.','No individual SL/TP; Python brain exclusively manages discretionary exits.')
s=s.replace('// Unlimited-level demo grid: broker margin/volume limits are the practical ceiling.\n// A hard basket stop remains mandatory; this is not an unlimited-loss system.\ndouble BasketTargetATR = 0.0; // Disabled: exits come only from Python brain.\ninput double BasketHardStopATR = 5.0;','// Basket target remains disabled; exits are directed by the Python brain.\ndouble BasketTargetATR = 0.0;')
s=s.replace('#define BASKET_HARD_LINE "VelaBasketHard"\n','')
s=s.replace('bool ProtectiveStopAccepted(const string side, const double hard, const MqlTick &tick);\n','')
s=s.replace('   ObjectDelete(0,BASKET_HARD_LINE);\n','')
s=s.replace('   double hard=0.0,tpDist=0.0,hardDist=0.0,px=0.0;','   double tpDist=0.0,px=0.0;')
s=s.replace('   BasketHardStopPrice(dir,hard);\n','')
s=s.replace('      if(hard>0.0) hardDist=MathAbs(hard-px);\n','')
s=s.replace('string text=StringFormat("BASKET %s  GRID L%d  POS %d\\nAVG %s  LOTS %s\\nFLOAT P/L %s %s\\nTP %s  DIST %s\\nHARD %s  DIST %s",','string text=StringFormat("BASKET %s  POS %d\\nAVG %s  LOTS %s\\nFLOAT P/L %s %s\\nTP %s  DIST %s",')
s=s.replace('                             DoubleToString(tp,digits),DoubleToString(tpDist,digits),\n                             DoubleToString(hard,digits),DoubleToString(hardDist,digits));','                             DoubleToString(tp,digits),DoubleToString(tpDist,digits));')
sub(r'   if\(hard>0\.0\)\s*\{.*?\n   \}\n\n   if\(ObjectFind\(0,BASKET_TP_LABEL\)', '   if(ObjectFind(0,BASKET_TP_LABEL)', "remove hard-stop chart line")
s=s.replace('StringFormat("BASKET %s  G%d  AVG %s  LOTS %s  P/L %s %s  TP %s (%s)  HARD %s (%s)",','StringFormat("BASKET %s  G%d  AVG %s  LOTS %s  P/L %s %s  TP %s (%s)",')
s=s.replace('                                 DoubleToString(tp,digits),DoubleToString(tpDist,digits),\n                                 DoubleToString(hard,digits),DoubleToString(hardDist,digits)));','                                 DoubleToString(tp,digits),DoubleToString(tpDist,digits)));')
sub(r'bool BasketHardStopPrice\(const int dir,double &hard\)\s*\{.*?\n\}\n\n', '', "remove hard-stop price function")
s=s.replace('double vol=0.0,avg=0.0,profit=0.0,tp=0.0,tpDist=0.0,hard=0.0,hardDist=0.0,px=0.0;','double vol=0.0,avg=0.0,profit=0.0,tp=0.0,tpDist=0.0,px=0.0;')
s=s.replace('   BasketHardStopPrice(dir,hard);\n','')
s=s.replace('   if(px>0.0 && hard>0.0) hardDist=MathAbs(hard-px);\n','')
s=s.replace('        "\\"hard_stop\\":" +DoubleToString(hard,digits)+",\"\n        "\\"hard_distance\\":" +DoubleToString(hardDist,digits)+",\"\n','')
# Handle the actual C++ concatenation spelling exactly.
s=s.replace('        "\\"hard_stop\\":" +DoubleToString(hard,digits)+",\"\n','')
s=s.replace('        "\\"hard_distance\\":" +DoubleToString(hardDist,digits)+",\"\n','')
s=s.replace('        "\\"hard_stop\\":" +DoubleToString(hard,digits)+",\"','')
s=s.replace('        "\\"hard_distance\\":" +DoubleToString(hardDist,digits)+",\"','')
# Remove the two exact JSON fields as stored in source.
s=re.sub(r'\s*"\\\\"hard_stop\\\\"[^\n]*\n','\n',s)
s=re.sub(r'\s*"\\\\"hard_distance\\\\"[^\n]*\n','\n',s)
sub(r'void ManageEmergencyStop\(\)\s*\{.*?\n\}\n\n(?=int GatewayRequest)', 
'''void ManageBasketStatus()
{
   double vol=0.0,avg=0.0;
   int dir=0;
   if(!GetBasket(vol,avg,dir) || vol<=0.0 || dir==0)
   {
      ResetGridState();
      RemoveBasketTakeProfit();
   }
   PushBasketStatus();
}

''', "replace emergency manager")
sub(r'bool ProtectiveStopAccepted\(const string side, const double hard, const MqlTick &tick\)\s*\{.*?\n\}\n\n', '', "remove protective stop validator")
old='''         double atr = CurrentATR();
         double volume = NormalizeVolume(Lots);
         if(atr <= 0.0 || volume <= 0.0)
            result = "REJECTED:atr_or_volume_unavailable";
         else
         {
            double entry = (side == "BUY") ? tick.ask : tick.bid;
            double hard = (side == "BUY") ? entry - atr * BasketHardStopATR : entry + atr * BasketHardStopATR;
            int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
            hard = NormalizeDouble(hard, digits);
            if(!ProtectiveStopAccepted(side, hard, tick))
               result = "REJECTED:emergency_risk_anchor_invalid";
            else
            {
               ArmPendingFill(id, side, eventTime, signalPrice, wanted);
               bool executed = (side == "BUY")
                               ? trade.Buy(volume, _Symbol, 0.0, 0.0, 0.0, "PYTHON BRAIN BUY")
                               : trade.Sell(volume, _Symbol, 0.0, 0.0, 0.0, "PYTHON BRAIN SELL");
               result = ClassifyEntry(executed, trade.ResultDeal(), trade.ResultOrder(), wanted);
               if(executed)
               {
                  basketDirection = (side == "BUY") ? 1 : -1;
                  gridLevel = 0;
                  baseVolume = volume;
                  basketStartPrice = entry;
                  lastGridPrice = entry;
                  basketATR = atr;
                  SaveGridState();
               }
               if(result == "FILLED")
                  detail = "deal=" + IntegerToString((long)trade.ResultDeal()) + " path=python_brain_entry";
               else if(result == "ORDER_SENT")
                  detail = "order=" + IntegerToString((long)trade.ResultOrder()) + " path=python_brain_entry";
               Print("Python brain entry side=", side, " lots=", volume,
                     " individual_sl=0 individual_tp=0 emergency_basket_stop=", DoubleToString(hard, digits),
                     " single_position=true status=", result);
            }
         }'''
new='''         double volume = NormalizeVolume(Lots);
         if(volume <= 0.0)
            result = "REJECTED:volume_unavailable";
         else
         {
            double entry = (side == "BUY") ? tick.ask : tick.bid;
            ArmPendingFill(id, side, eventTime, signalPrice, wanted);
            bool executed = (side == "BUY")
                            ? trade.Buy(volume, _Symbol, 0.0, 0.0, 0.0, "PYTHON BRAIN BUY")
                            : trade.Sell(volume, _Symbol, 0.0, 0.0, 0.0, "PYTHON BRAIN SELL");
            result = ClassifyEntry(executed, trade.ResultDeal(), trade.ResultOrder(), wanted);
            if(executed)
            {
               basketDirection = (side == "BUY") ? 1 : -1;
               gridLevel = 0;
               baseVolume = volume;
               basketStartPrice = entry;
               lastGridPrice = entry;
               basketATR = 0.0;
               SaveGridState();
            }
            if(result == "FILLED")
               detail = "deal=" + IntegerToString((long)trade.ResultDeal()) + " path=python_brain_entry";
            else if(result == "ORDER_SENT")
               detail = "order=" + IntegerToString((long)trade.ResultOrder()) + " path=python_brain_entry";
            Print("Python brain entry side=", side, " lots=", volume,
                  " individual_sl=0 individual_tp=0 hard_stop=OFF",
                  " single_position=true status=", result);
         }'''
if old not in s: raise SystemExit("entry hard-stop block not found")
s=s.replace(old,new,1)
s=s.replace('         / individual_sl_tp=OFF",','         / individual_sl_tp=OFF",')
s=s.replace('         " / exits=python_brain+emergency_basket_hard_stop");','         " / exits=python_brain_only / emergency_hard_stop=OFF");')
s=s.replace('   if(atrHandle==INVALID_HANDLE) { Print("Python brain risk anchor: ATR handle failed."); return INIT_FAILED; }\n','')
s=s.replace('   ManageEmergencyStop();','   ManageBasketStatus();')
s=s.replace('   // Python brain owns discretionary exits; this is emergency protection only.\n   ManageEmergencyStop();','   // Python brain exclusively decides exits; EA does not auto-close on a hard stop.\n   PushBasketStatus();')
if "BasketHardStopATR" in s or "ManageEmergencyStop" in s or "ProtectiveStopAccepted" in s or "BasketHardStopPrice" in s or "BASKET_HARD_LINE" in s:
    raise SystemExit("emergency references remain")
s="\n".join(line for line in s.splitlines() if "hard_stop" not in line and "hard_distance" not in line) + "\n"
if "BasketHardStopATR" in s or "ManageEmergencyStop" in s or "ProtectiveStopAccepted" in s or "BasketHardStopPrice" in s or "BASKET_HARD_LINE" in s or "emergency_basket_stop" in s or "emergency_risk_anchor_invalid" in s:
    raise SystemExit("emergency references remain after cleanup")
p.write_text(s,encoding="utf-8")
print("PATCH_OK")
print("BACKUP",backup_dir)
print("LINES",len(s.splitlines()))
