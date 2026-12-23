#property strict

#property version   "1.32"

#property description "Python UnifiedBrain executor (PU Prime BTCUSD DEMO). Independent hedged positions; per-ticket broker-side structure+ATR stop-loss and brain-directed profit exits."



#include <Trade/Trade.mqh>
#include "JAson.mqh"
#include "VelaEntryEvidence.mqh"



input string BridgeHost = "127.0.0.1";

input uint BridgePort = 8788;

input string BridgeKey = ""; // Set from the local .gateway_token file in MT5 EA inputs.

input double Lots = 0.03;

input double MaxSpreadUSD = 25.0;

input double MaxEntryDeviationUSD = 50.0;

input int PollMilliseconds = 250;

input int DeviationPoints = 100;

input long MagicNumber = 881217;

input string ExpectedServer = ""; // Blank = auto-detect the connected MT5 demo server.




CTrade trade;

string lastSignalId = "";

string gLastCloseRetcode = "";

string lastSignalStatus = "";

string handledIds[];

string handledStatus[];

bool bridgeWarningShown = false;

datetime lastHeartbeat = 0;
string gMarketContextJson = "";
VelaEvidence gVelaPriceAction,gVelaMarketStructure,gVelaFootprint,gVelaOrderFlow,gVelaVolumeProfile,gVelaLiquidity,gVelaRegime;
double gVelaPOC=0.0,gVelaVAH=0.0,gVelaVAL=0.0;

string gMarketContextReason = "not_polled";
bool gMarketContextReady = false;
double gMarketContextPublishedAt = 0.0;
uint gLastMarketContextPollMs = 0;

string eaSessionId = "";

string pendingFillEventId = "";

ulong pendingFillOrder = 0;

ulong lastConfirmedDeal = 0;

string pendingFillSide = "";

double pendingFillTime = 0.0;

double pendingFillPrice = 0.0;

ENUM_POSITION_TYPE pendingFillType = WRONG_VALUE;

string pendingExitEventId = "";

string pendingExitSide = "";

double pendingExitTime = 0.0;

double pendingExitPrice = 0.0;

ENUM_POSITION_TYPE pendingExitType = WRONG_VALUE;

ulong pendingExitPositionId = 0;

long pendingExitServerTime = 0;

ulong pendingExitTicket = 0;
ulong pendingExitOrder = 0;

uint pendingFillStartedMs = 0;

long pendingFillServerTime = 0;

uint pendingExitStartedMs = 0;

uint gLastRecoveryPollMs = 0;

#define PENDING_ACK_TIMEOUT_MS 10000

#define PENDING_RECOVERY_POLL_MS 2000



// Basket target remains disabled; exits are directed by the Python brain.

double BasketTargetATR = 0.0;

input int ATRPeriod = 14;

// Every new ticket must receive its own broker-side initial stop.
input int StopLossLookbackBars = 60;
input int StopLossATRPeriod = 14;
input double StopLossBufferATR = 0.50;
input double StopLossMinDistanceATR = 1.00;
input double StopLossMaxDistanceATR = 3.00;
input double StopLossFallbackATR = 2.20;

int atrHandle = INVALID_HANDLE;

int basketDirection = 0; // +1 buy, -1 sell, 0 flat

int gridLevel = 0;

double baseVolume = 0.0;

double lastGridPrice = 0.0;

double basketStartPrice = 0.0;

double basketATR = 0.0;



#define BASKET_TP_LINE  "VelaBasketTP"

#define BASKET_TP_LABEL "VelaBasketTPLabel"



void ArmPendingFill(const string id, const string side, const double eventTime, const double price, const ENUM_POSITION_TYPE type);

string ClassifyEntry(const bool accepted, const ulong deal, const ulong order, const ENUM_POSITION_TYPE type);



double CurrentATR()

{

   if(atrHandle == INVALID_HANDLE) return 0.0;

   double b[];

   ArraySetAsSeries(b,true);

   if(CopyBuffer(atrHandle,0,0,2,b) < 1) return 0.0;

   return b[0];

}



// Calculate an initial SL from the most recent confirmed M1 swing.
// Uses only closed broker candles and fails closed if a valid SL cannot be attached.
bool BuildInitialStopLoss(
   const ENUM_POSITION_TYPE positionType,
   const MqlTick &tick,
   const double entry,
   double &stopPrice,
   string &stopSource,
   double &distanceAtr
)
{
   stopPrice = 0.0;
   stopSource = "";
   distanceAtr = 0.0;

   int direction = (positionType == POSITION_TYPE_BUY) ? 1 :
                   (positionType == POSITION_TYPE_SELL) ? -1 : 0;
   if(direction == 0 || entry <= 0.0 || tick.bid <= 0.0 || tick.ask <= 0.0)
      return false;

   int lookback = (StopLossLookbackBars < 20) ? 20 : StopLossLookbackBars;
   int atrPeriod = (StopLossATRPeriod < 2) ? 2 : StopLossATRPeriod;
   int requested = ((lookback + 5) > (atrPeriod + 2)) ? (lookback + 5) : (atrPeriod + 2);

   MqlRates rates[];
   ArraySetAsSeries(rates, true);
   int copied = CopyRates(_Symbol, PERIOD_M1, 1, requested, rates);
   if(copied < atrPeriod + 5)
   {
      Print("Vela entry blocked: insufficient closed M1 bars for mandatory initial SL. copied=", copied);
      return false;
   }

   double atrSum = 0.0;
   for(int i = 0; i < atrPeriod; ++i)
   {
      double previousClose = rates[i + 1].close;
      double trueRange = MathMax(
         rates[i].high - rates[i].low,
         MathMax(MathAbs(rates[i].high - previousClose),
                 MathAbs(rates[i].low - previousClose))
      );
      atrSum += trueRange;
   }
   double atr = atrSum / atrPeriod;
   if(atr <= 0.0 || !MathIsValidNumber(atr))
      return false;

   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(tickSize <= 0.0) tickSize = point;
   if(point <= 0.0 || tickSize <= 0.0)
      return false;

   long stopLevelPoints = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL);
   double brokerMinDistance = (double)stopLevelPoints * point;

   bool foundSwing = false;
   int lastPivotIndex = ((copied - 3) < (lookback - 3)) ? (copied - 3) : (lookback - 3);

   // Series indexing: index 2 is the newest pivot that has two newer
   // and two older fully closed bars available to confirm it.
   for(int i = 2; i <= lastPivotIndex; ++i)
   {
      double candidate = 0.0;
      bool pivot = false;

      if(direction > 0)
      {
         double neighborMin = MathMin(
            MathMin(rates[i - 2].low, rates[i - 1].low),
            MathMin(rates[i + 1].low, rates[i + 2].low)
         );
         pivot = rates[i].low <= neighborMin && rates[i].low < entry;
         if(pivot)
            candidate = rates[i].low - StopLossBufferATR * atr;
      }
      else
      {
         double neighborMax = MathMax(
            MathMax(rates[i - 2].high, rates[i - 1].high),
            MathMax(rates[i + 1].high, rates[i + 2].high)
         );
         pivot = rates[i].high >= neighborMax && rates[i].high > entry;
         if(pivot)
            candidate = rates[i].high + StopLossBufferATR * atr;
      }

      if(!pivot || candidate <= 0.0)
         continue;

      double candidateDistanceAtr = (entry - candidate) * direction / atr;
      if(candidateDistanceAtr < StopLossMinDistanceATR ||
         candidateDistanceAtr > StopLossMaxDistanceATR)
         continue;

      bool brokerDistanceOk = (direction > 0)
         ? ((tick.bid - candidate) >= brokerMinDistance)
         : ((candidate - tick.ask) >= brokerMinDistance);
      if(!brokerDistanceOk)
         continue;

      stopPrice = candidate;
      distanceAtr = candidateDistanceAtr;
      stopSource = "CONFIRMED_SWING";
      foundSwing = true;
      break;
   }

   if(!foundSwing)
   {
      distanceAtr = StopLossFallbackATR;
      if(distanceAtr < StopLossMinDistanceATR || distanceAtr > StopLossMaxDistanceATR)
      {
         Print("Vela entry blocked: ATR fallback is outside configured SL risk envelope.");
         return false;
      }
      stopPrice = entry - direction * distanceAtr * atr;
      stopSource = "ATR_FALLBACK";
   }

   // Round outward so normalization never tightens the protective stop.
   if(direction > 0)
      stopPrice = MathFloor(stopPrice / tickSize + 1e-10) * tickSize;
   else
      stopPrice = MathCeil(stopPrice / tickSize - 1e-10) * tickSize;

   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   stopPrice = NormalizeDouble(stopPrice, digits);
   distanceAtr = (entry - stopPrice) * direction / atr;

   if(stopPrice <= 0.0 ||
      (direction > 0 && stopPrice >= tick.bid) ||
      (direction < 0 && stopPrice <= tick.ask) ||
      distanceAtr <= 0.0)
      return false;

   bool finalDistanceOk = (direction > 0)
      ? ((tick.bid - stopPrice) >= brokerMinDistance)
      : ((stopPrice - tick.ask) >= brokerMinDistance);
   if(!finalDistanceOk)
   {
      Print("Vela entry blocked: broker minimum stop distance is not satisfied. SL=",
            DoubleToString(stopPrice, digits));
      return false;
   }

   return true;
}



double NormalizeVolume(double v)

{

   double mn=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN);

   double mx=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MAX);

   double st=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);

   if(st<=0.0) return 0.0;

   v=MathMin(v,mx);

   v=MathFloor(v/st+1e-8)*st;

   int d=2;

   if(st>=1.0) d=0; else if(st>=0.1) d=1; else if(st>=0.01) d=2; else if(st>=0.001) d=3;

   return NormalizeDouble(v,d)>=mn ? NormalizeDouble(v,d) : 0.0;

}



bool GetBasket(double &vol,double &avg,int &dir)

{

   vol=0.0; avg=0.0; dir=0;

   double weighted=0.0;

   for(int i=PositionsTotal()-1;i>=0;--i)

   {

      ulong t=PositionGetTicket(i);

      if(t==0 || !PositionSelectByTicket(t)) continue;

      if(PositionGetString(POSITION_SYMBOL)!=_Symbol ||

         (long)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;

      int d=((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE)==POSITION_TYPE_BUY)?1:-1;

      if(dir!=0 && dir!=d) return false;

      dir=d;

      double v=PositionGetDouble(POSITION_VOLUME);

      vol+=v; weighted+=v*PositionGetDouble(POSITION_PRICE_OPEN);

   }

   if(vol>0.0) avg=weighted/vol;

   return true;

}



int VolumeDigits()

{

   double st=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);

   if(st>=1.0) return 0;

   if(st>=0.1) return 1;

   if(st>=0.01) return 2;

   if(st>=0.001) return 3;

   return 4;

}



// Basket profit at one exit price is direction * volume * (exit - average).

// The ATR distance is therefore applied to the volume-weighted average,

// which already accounts for every open lot and the basket direction.

bool BasketTargetPrice(const double avg,const int dir,double &tp)

{

   tp=0.0;

   if(avg<=0.0 || dir==0 || basketATR<=0.0 || BasketTargetATR<=0.0) return false;

   double distance=basketATR*BasketTargetATR;

   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);

   tp=NormalizeDouble((dir>0)?avg+distance:avg-distance,digits);

   return tp>0.0;

}



double BasketFloatingProfit()

{

   double profit=0.0;

   for(int i=PositionsTotal()-1;i>=0;--i)

   {

      ulong t=PositionGetTicket(i);

      if(t==0 || !PositionSelectByTicket(t)) continue;

      if(PositionGetString(POSITION_SYMBOL)!=_Symbol ||

         (long)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;

      profit+=PositionGetDouble(POSITION_PROFIT)+PositionGetDouble(POSITION_SWAP);

   }

   return profit;

}



void RemoveBasketTakeProfit()

{

   ObjectDelete(0,BASKET_TP_LINE);

   ObjectDelete(0,BASKET_TP_LABEL);

   Comment("");

   ChartRedraw(0);

}



void DrawBasketTakeProfit(const double vol,const double avg,const int dir,const double profit,const double tp)

{

   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);

   string side=(dir>0)?"BUY":"SELL";

   string currency=AccountInfoString(ACCOUNT_CURRENCY);

   double tpDist=0.0,px=0.0;

   MqlTick q;

   if(SymbolInfoTick(_Symbol,q) && q.bid>0.0 && q.ask>0.0)

   {

      px=(dir>0)?q.bid:q.ask;

      if(tp>0.0) tpDist=MathAbs(tp-px);

   }

   string text=StringFormat("BASKET %s  POS %d\nAVG %s  LOTS %s\nFLOAT P/L %s %s\nTP %s  DIST %s",

                             side,gridLevel,CountBasketPositions(dir),

                             DoubleToString(avg,digits),

                             DoubleToString(vol,VolumeDigits()),

                             DoubleToString(profit,2),currency,

                             DoubleToString(tp,digits),DoubleToString(tpDist,digits));

   color ink=(dir>0)?clrDeepSkyBlue:clrOrange;

   if(ObjectFind(0,BASKET_TP_LINE)<0)

   {

      if(!ObjectCreate(0,BASKET_TP_LINE,OBJ_HLINE,0,0,tp))

      {

         Print("Vela BASKET TP line create failed: ",GetLastError());

         return;

      }

   }

   ObjectSetDouble(0,BASKET_TP_LINE,OBJPROP_PRICE,tp);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_COLOR,ink);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_STYLE,STYLE_SOLID);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_WIDTH,2);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_BACK,false);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_SELECTABLE,false);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_SELECTED,false);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_HIDDEN,false);

   ObjectSetInteger(0,BASKET_TP_LINE,OBJPROP_TIMEFRAMES,OBJ_ALL_PERIODS);

   ObjectSetString(0,BASKET_TP_LINE,OBJPROP_TEXT,"BASKET TP "+side+" "+DoubleToString(tp,digits));

   ObjectSetString(0,BASKET_TP_LINE,OBJPROP_TOOLTIP,text);

   if(ObjectFind(0,BASKET_TP_LABEL)<0)

   {

      if(!ObjectCreate(0,BASKET_TP_LABEL,OBJ_LABEL,0,0,0))

      {

         Print("Vela BASKET TP label create failed: ",GetLastError());

         return;

      }

   }

   ObjectSetInteger(0,BASKET_TP_LABEL,OBJPROP_CORNER,CORNER_LEFT_UPPER);

   ObjectSetInteger(0,BASKET_TP_LABEL,OBJPROP_XDISTANCE,8);

   ObjectSetInteger(0,BASKET_TP_LABEL,OBJPROP_YDISTANCE,18);

   ObjectSetInteger(0,BASKET_TP_LABEL,OBJPROP_COLOR,ink);

   ObjectSetInteger(0,BASKET_TP_LABEL,OBJPROP_FONTSIZE,10);

   ObjectSetString(0,BASKET_TP_LABEL,OBJPROP_FONT,"Consolas");

   ObjectSetInteger(0,BASKET_TP_LABEL,OBJPROP_SELECTABLE,false);

   ObjectSetInteger(0,BASKET_TP_LABEL,OBJPROP_HIDDEN,false);

   ObjectSetString(0,BASKET_TP_LABEL,OBJPROP_TEXT,

                    StringFormat("BASKET %s  G%d  AVG %s  LOTS %s  P/L %s %s  TP %s (%s)",

                                 side,gridLevel,

                                 DoubleToString(avg,digits),

                                 DoubleToString(vol,VolumeDigits()),

                                 DoubleToString(profit,2),currency,

                                 DoubleToString(tp,digits),DoubleToString(tpDist,digits)));

   ObjectSetString(0,BASKET_TP_LABEL,OBJPROP_TOOLTIP,text);

   Comment(text);

   ChartRedraw(0);

}



// Draws the live basket TP from open Tickmill positions. Individual position

// TPs stay unset; reaching this price closes every basket ticket together.

bool UpdateBasketTakeProfit(const bool closeIfReached)

{

   static bool busy=false;

   static double shownTp=0.0;

   if(busy) return false;

   busy=true;



   double vol=0.0,avg=0.0;

   int dir=0;

   if(!GetBasket(vol,avg,dir) || vol<=0.0 || dir==0 || avg<=0.0)

   {

      shownTp=0.0;

      RemoveBasketTakeProfit();

      busy=false;

      return false;

   }



   double tp=0.0;

   if(!BasketTargetPrice(avg,dir,tp))

   {

      shownTp=0.0;

      RemoveBasketTakeProfit();

      busy=false;

      return false;

   }



   double profit=BasketFloatingProfit();

   DrawBasketTakeProfit(vol,avg,dir,profit,tp);

   if(tp!=shownTp)

   {

      Print("Vela BASKET TP line ",(dir>0)?"BUY":"SELL",

            " avg=",DoubleToString(avg,(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS)),

            " lots=",DoubleToString(vol,VolumeDigits()),

            " float=",DoubleToString(profit,2),

            " tp=",DoubleToString(tp,(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS)));

      shownTp=tp;

   }



   bool closed=false;

   if(false && closeIfReached) // HARD-DISABLED: basket-wide automatic closing is forbidden.

   {

      MqlTick q;

      if(SymbolInfoTick(_Symbol,q) && q.bid>0.0 && q.ask>0.0)

      {

         double px=(dir>0)?q.bid:q.ask;

         bool hit=(dir>0 && px>=tp) || (dir<0 && px<=tp);

         if(hit)

         {

            ENUM_POSITION_TYPE type=(dir>0)?POSITION_TYPE_BUY:POSITION_TYPE_SELL;

            Print("Vela BASKET TP reached. Close all ",(dir>0)?"BUY":"SELL",

                  " tickets. avg=",avg," lots=",vol," float=",profit," tp=",tp," px=",px);

            bool partial=false;

            CloseBasketPositions(type,partial);

            double vol2=0.0,avg2=0.0;

            int dir2=0;

            if(!GetBasket(vol2,avg2,dir2) || vol2<=0.0)

            {

               ResetGridState();

               shownTp=0.0;

               RemoveBasketTakeProfit();

               closed=true;

            }

            else

            {

               double tp2=0.0;

               double profit2=BasketFloatingProfit();

               if(BasketTargetPrice(avg2,dir2,tp2))

               {

                  DrawBasketTakeProfit(vol2,avg2,dir2,profit2,tp2);

                  shownTp=tp2;

               }

            }

         }

      }

   }

   busy=false;

   return closed;

}



string GridVarKey(const string suffix)

{

   return "VG_"+IntegerToString((int)AccountInfoInteger(ACCOUNT_LOGIN))+"_"+_Symbol+"_"+IntegerToString((int)MagicNumber)+"_"+suffix;

}



void SaveGridState()

{

   GlobalVariableSet(GridVarKey("dir"),basketDirection);

   GlobalVariableSet(GridVarKey("level"),gridLevel);

   GlobalVariableSet(GridVarKey("base"),baseVolume);

   GlobalVariableSet(GridVarKey("last"),lastGridPrice);

   GlobalVariableSet(GridVarKey("start"),basketStartPrice);

   GlobalVariableSet(GridVarKey("atr"),basketATR);

   GlobalVariableSet(GridVarKey("stamp"),(double)TimeGMT());

}



void LoadGridState()

{

   if(!GlobalVariableCheck(GridVarKey("dir"))) return;

   basketDirection=(int)GlobalVariableGet(GridVarKey("dir"));

   if(GlobalVariableCheck(GridVarKey("level"))) gridLevel=(int)GlobalVariableGet(GridVarKey("level"));

   if(GlobalVariableCheck(GridVarKey("base"))) baseVolume=GlobalVariableGet(GridVarKey("base"));

   if(GlobalVariableCheck(GridVarKey("last"))) lastGridPrice=GlobalVariableGet(GridVarKey("last"));

   if(GlobalVariableCheck(GridVarKey("start"))) basketStartPrice=GlobalVariableGet(GridVarKey("start"));

   if(GlobalVariableCheck(GridVarKey("atr"))) basketATR=GlobalVariableGet(GridVarKey("atr"));

}



void ResetGridState()

{

   basketDirection=0; gridLevel=0; baseVolume=0.0;

   lastGridPrice=0.0; basketStartPrice=0.0; basketATR=0.0;

   SaveGridState();

}



void DropUnscopedGridKeys()

{

   string legacy="VelaGrid_"+IntegerToString((int)AccountInfoInteger(ACCOUNT_LOGIN))+"_";

   string names[6]={"dir","level","base","last","start","atr"};

   for(int i=0;i<6;++i)

      if(GlobalVariableCheck(legacy+names[i])) GlobalVariableDel(legacy+names[i]);

}



void ValidateGridStateOnInit()

{

   DropUnscopedGridKeys();

   LoadGridState();

   double vol=0.0,avg=0.0;

   int dir=0;

   if(!GetBasket(vol,avg,dir) || vol<=0.0 || dir==0)

   {

      if(basketDirection!=0 || gridLevel!=0)

      {

         Print("Vela grid state discarded: no live basket for ",_Symbol," magic=",MagicNumber);

         ResetGridState();

      }

      return;

   }

   if(basketDirection!=0 && basketDirection!=dir)

   {

      Print("Vela grid state direction mismatch; resyncing from live basket without adding from the stale price.");

      basketDirection=dir;

      basketStartPrice=avg;

      lastGridPrice=avg;

      if(basketATR<=0.0) basketATR=CurrentATR();

      SaveGridState();

      return;

   }

   if(basketDirection==0)

   {

      basketDirection=dir;

      basketStartPrice=avg;

      lastGridPrice=avg;

      basketATR=(basketATR>0.0)?basketATR:CurrentATR();

      if(baseVolume<=0.0) baseVolume=vol;

      SaveGridState();

   }

}



int CountBasketPositions(const int dir)

{

   ENUM_POSITION_TYPE type=(dir>0)?POSITION_TYPE_BUY:POSITION_TYPE_SELL;

   int count=0;

   for(int i=PositionsTotal()-1;i>=0;--i)

   {

      ulong ticket=PositionGetTicket(i);

      if(ticket==0 || !PositionSelectByTicket(ticket)) continue;

      if(PositionGetString(POSITION_SYMBOL)!=_Symbol) continue;

      if((long)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;

      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE)==type) count++;

   }

   return count;

}






int CountOurPositions()

{

   return CountPositions(POSITION_TYPE_BUY) + CountPositions(POSITION_TYPE_SELL);

}



void SyncBasketAfterClose()

{

   double vol=0.0,avg=0.0;

   int dir=0;

   if(!GetBasket(vol,avg,dir) || vol<=0.0)

      ResetGridState();

   UpdateBasketTakeProfit(false);

   PushBasketStatus();

}



string U64Text(const ulong value)

{

   return StringFormat("%I64u", value);

}



void CollectBasketTickets(const int dir,string &ticketsCsv,datetime &openedAt)

{

   ticketsCsv="";

   openedAt=0;

   for(int i=PositionsTotal()-1;i>=0;--i)

   {

      ulong t=PositionGetTicket(i);

      if(t==0 || !PositionSelectByTicket(t)) continue;

      if(PositionGetString(POSITION_SYMBOL)!=_Symbol ||

         (long)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;

      int d=((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE)==POSITION_TYPE_BUY)?1:-1;

      if(dir!=0 && d!=dir) continue;

      datetime ot=(datetime)PositionGetInteger(POSITION_TIME);

      // POSITION_TIME is trade-server time; convert to GMT unix for Python age.

      int serverOffset=(int)(TimeCurrent()-TimeGMT());

      if(ot>0) ot=ot-serverOffset;

      if(openedAt==0 || (ot>0 && ot<openedAt)) openedAt=ot;

      if(StringLen(ticketsCsv)>0) ticketsCsv+=",";

      // Keep the full MT5 position ticket. Do not cast through 32-bit int.

      ticketsCsv+=U64Text(t);

   }

}



void PushBasketStatus()

{

   // Multi-position status: one JSON entry per open ticket (hedging-safe).

   string positionsJson = "";

   int posCount = 0;

   double totalLots = 0.0;

   double totalProfit = 0.0;

   int buyCount = 0;

   int sellCount = 0;

   datetime openedAt = 0;

   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);

   for(int i = PositionsTotal() - 1; i >= 0; --i)

   {

      ulong t = PositionGetTicket(i);

      if(t == 0 || !PositionSelectByTicket(t)) continue;

      if(PositionGetString(POSITION_SYMBOL) != _Symbol ||

         (long)PositionGetInteger(POSITION_MAGIC) != MagicNumber) continue;

      ENUM_POSITION_TYPE ptype = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);

      double v = PositionGetDouble(POSITION_VOLUME);

      double openPrice = PositionGetDouble(POSITION_PRICE_OPEN);

      double pprofit = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);

      datetime ot = (datetime)PositionGetInteger(POSITION_TIME);

      int serverOffset = (int)(TimeCurrent() - TimeGMT());

      if(ot > 0) ot = ot - serverOffset;

      if(openedAt == 0 || (ot > 0 && ot < openedAt)) openedAt = ot;

      totalLots += v;

      totalProfit += pprofit;

      if(ptype == POSITION_TYPE_BUY) buyCount++; else sellCount++;

      if(StringLen(positionsJson) > 0) positionsJson += ",";

      ulong positionIdentifier = (ulong)PositionGetInteger(POSITION_IDENTIFIER);

      positionsJson += "{"

         "\"ticket\":" + U64Text(t) + ","

         "\"position_id\":" + U64Text(positionIdentifier) + ","


         "\"side\":\"" + ((ptype == POSITION_TYPE_BUY) ? "BUY" : "SELL") + "\","

         "\"lots\":" + DoubleToString(v, VolumeDigits()) + ","

         "\"avg_entry\":" + DoubleToString(openPrice, digits) + ","

         "\"open_time_unix\":" + IntegerToString((long)ot) + ","

         "\"profit\":" + DoubleToString(pprofit, 2) +

         "}";

      posCount++;

   }

   string sideLabel = "FLAT";

   if(posCount > 0)

      sideLabel = (buyCount > 0 && sellCount > 0) ? "MIXED" : ((buyCount > 0) ? "BUY" : "SELL");

   string body = "{"

      "\"symbol\":\"BTCUSD\","

      "\"magic\":" + IntegerToString((int)MagicNumber) + ","

      "\"flat\":" + ((posCount == 0) ? "true" : "false") + ","

      "\"side\":\"" + sideLabel + "\","

      "\"grid_level\":" + IntegerToString(gridLevel) + ","

      "\"position_count\":" + IntegerToString(posCount) + ","

      "\"total_lots\":" + DoubleToString(totalLots, VolumeDigits()) + ","

      "\"avg_entry\":0,"

      "\"floating_pl\":" + DoubleToString(totalProfit, 2) + ","

      "\"tickets\":\"\","

      "\"open_time_unix\":" + IntegerToString((long)openedAt) + ","

      "\"currency\":\"" + AccountInfoString(ACCOUNT_CURRENCY) + "\","

      "\"reported_at\":" + DoubleToString((double)TimeGMT(), 0) + ","

      "\"positions\":[" + positionsJson + "]}";

   string responseText;

   GatewayRequest("POST", "/basket-status", body, responseText);

}



void ManageBasketStatus()

{

   if(CountOurPositions() == 0)

   {

      ResetGridState();

      RemoveBasketTakeProfit();

   }

   PushBasketStatus();

}



int GatewayRequest(const string method, const string path, const string bodyText, string &responseText)

{

   responseText = "";

   int socket = SocketCreate();

   if(socket == INVALID_HANDLE)

   {

      Print("Vela socket create failed: ", GetLastError());

      return -1;

   }

   if(!SocketConnect(socket, BridgeHost, BridgePort, 1200))

   {

      int err = GetLastError();

      Print("Vela socket connect failed to ", BridgeHost, ":", BridgePort, " error=", err);

      SocketClose(socket);

      return -1;

   }



   string request = method + " " + path + " HTTP/1.1\r\n";

   request += "Host: " + BridgeHost + ":" + IntegerToString((int)BridgePort) + "\r\n";

   request += "X-Bridge-Key: " + BridgeKey + "\r\n";

   request += "Connection: keep-alive\r\n";

   if(method == "POST")

   {

      string contentType = (path == "/basket-status") ? "application/json" : "text/plain";

      request += "Content-Type: " + contentType + "\r\nContent-Length: " + IntegerToString(StringLen(bodyText)) + "\r\n";

   }

   request += "\r\n" + bodyText;



   uchar outgoing[];

   int bytes = StringToCharArray(request, outgoing, 0, WHOLE_ARRAY, CP_UTF8);

   if(bytes > 0) ArrayResize(outgoing, bytes - 1);

   int sent = SocketSend(socket, outgoing, ArraySize(outgoing));

   if(sent != ArraySize(outgoing))

   {

      Print("Vela socket send failed: sent=", sent, " expected=", ArraySize(outgoing), " error=", GetLastError());

      SocketClose(socket);

      return -1;

   }



   uint started = GetTickCount();

   int headerEnd = -1;

   int expectedBody = -1;

   while(GetTickCount() - started < 1800 && !IsStopped())

   {

      uint available = SocketIsReadable(socket);

      if(available > 0)

      {

         uchar incoming[];

         int got = SocketRead(socket, incoming, MathMin(available, 4096), 250);

         if(got > 0)

            responseText += CharArrayToString(incoming, 0, got, CP_UTF8);

         else if(got < 0)

            break;



         headerEnd = StringFind(responseText, "\r\n\r\n");

         if(headerEnd >= 0)

         {

            string headerText = StringSubstr(responseText, 0, headerEnd);

            int clPos = StringFind(headerText, "Content-Length: ");

            if(clPos >= 0)

            {

               int valueStart = clPos + StringLen("Content-Length: ");

               int valueEnd = StringFind(headerText, "\r\n", valueStart);

               string value = (valueEnd >= 0) ? StringSubstr(headerText, valueStart, valueEnd - valueStart)

                                               : StringSubstr(headerText, valueStart);

               expectedBody = (int)StringToInteger(value);

            }

            int receivedBody = StringLen(responseText) - (headerEnd + 4);

            if(expectedBody >= 0 && receivedBody >= expectedBody)

               break;

         }

      }

      else

      {

         if(!SocketIsConnected(socket)) break;

         Sleep(5);

      }

   }



   SocketClose(socket);

   if(headerEnd < 0)

   {

      Print("Vela socket response incomplete: ", responseText);

      return -1;

   }

   int firstSpace = StringFind(responseText, " ");

   if(firstSpace < 0 || StringLen(responseText) < firstSpace + 4) return -1;

   return (int)StringToInteger(StringSubstr(responseText, firstSpace + 1, 3));

}




// Read-only market-context consumer. This function cannot create, modify, or close orders.
bool PollMarketContext()
{
   uint nowMs=GetTickCount();
   if(gMarketContextReady && ((double)TimeGMT()-gMarketContextPublishedAt)>2.5)
   {
      gMarketContextReady=false; gMarketContextJson=""; gMarketContextReason="cached_context_expired";
   }
   if(gLastMarketContextPollMs>0 && (uint)(nowMs-gLastMarketContextPollMs)<1000) return gMarketContextReady;
   gLastMarketContextPollMs=nowMs;
   gMarketContextReady=false;
   gMarketContextJson="";
   gMarketContextPublishedAt=0.0;

   string responseText="";
   int httpStatus=GatewayRequest("GET","/market-context","",responseText);
   if(httpStatus!=200)
   {
      gMarketContextReady=false;
      gMarketContextReason="gateway_http_"+IntegerToString(httpStatus);
      return false;
   }
   int headerEnd=StringFind(responseText,"\r\n\r\n");
   if(headerEnd<0)
   {
      gMarketContextReady=false;
      gMarketContextReason="http_body_missing";
      return false;
   }
   string payload=StringSubstr(responseText,headerEnd+4);
   StringTrimLeft(payload);
   StringTrimRight(payload);

   CJAVal root;
   if(!root.Deserialize(payload) || root.type!=jtOBJ)
   {
      gMarketContextReady=false;
      gMarketContextReason="invalid_json";
      return false;
   }
   if(!root.HasKey("ok",jtBOOL) || !root["ok"].ToBool())
   {
      gMarketContextReady=false;
      gMarketContextReason="gateway_not_ok";
      return false;
   }
   if(!root.HasKey("market_context",jtOBJ))
   {
      gMarketContextReady=false;
      gMarketContextReason="context_missing_or_stale";
      return false;
   }

   CJAVal context;
   context=root["market_context"];
   if(context.type!=jtOBJ ||
      !context.HasKey("schema",jtSTR) || context["schema"].ToStr()!="vela.market_context.v1" ||
      !context.HasKey("symbol",jtSTR) || context["symbol"].ToStr()!="BTCUSDT" ||
      !context.HasKey("venue",jtSTR) || context["venue"].ToStr()!="BINANCE_USDM_FUTURES")
   {
      gMarketContextReady=false;
      gMarketContextReason="schema_symbol_or_venue_rejected";
      return false;
   }
   if(!context.HasKey("published_at") || !context["published_at"].IsNumeric())
   {
      gMarketContextReady=false;
      gMarketContextReason="published_at_invalid";
      return false;
   }
   double publishedAt=context["published_at"].ToDbl();
   double age=(double)TimeGMT()-publishedAt;
   if(age>2.5 || age< -2.0)
   {
      gMarketContextReady=false;
      gMarketContextReason="market_context_stale_or_future";
      return false;
   }
   if(!context.HasKey("eligible",jtBOOL) || !context["eligible"].ToBool())
   {
      gMarketContextReady=false;
      gMarketContextReason="context_not_eligible";
      return false;
   }
   if(!context.HasKey("bars",jtARRAY) || context["bars"].Size()<30 ||
      !context.HasKey("footprint_bars",jtARRAY) || context["footprint_bars"].Size()<3 ||
      !context.HasKey("order_book",jtOBJ))
   {
      gMarketContextReady=false;
      gMarketContextReason="market_history_incomplete";
      return false;
   }
   CJAVal book;
   book=context["order_book"];
   if(book.type!=jtOBJ || !book.HasKey("bids",jtARRAY) || !book.HasKey("asks",jtARRAY) ||
      book["bids"].Size()<1 || book["asks"].Size()<1)
   {
      gMarketContextReady=false;
      gMarketContextReason="order_book_incomplete";
      return false;
   }
   if(!context.HasKey("broker_quote",jtOBJ) ||
      !context["broker_quote"].HasKey("bid") || !context["broker_quote"]["bid"].IsNumeric() ||
      !context["broker_quote"].HasKey("ask") || !context["broker_quote"]["ask"].IsNumeric() ||
      context["broker_quote"]["bid"].ToDbl()<=0.0 ||
      context["broker_quote"]["ask"].ToDbl()<=context["broker_quote"]["bid"].ToDbl())
   {
      gMarketContextReady=false;
      gMarketContextReason="broker_quote_invalid";
      return false;
   }
   // Analysis-only module execution: no entry/exit or trade calls.
   VEAnalyzePriceAction(context["bars"],gVelaPriceAction);
   VEAnalyzeMarketStructure(context["bars"],gVelaMarketStructure);
   VEAnalyzeFootprint(context["footprint_bars"],gVelaFootprint);
   VEAnalyzeOrderFlow(context["order_book"],context["broker_quote"],gVelaOrderFlow);
   double marketPrice=VENum(context,"market_mid");
   VEAnalyzeVolumeProfile(context["footprint_bars"],marketPrice,gVelaVolumeProfile,gVelaPOC,gVelaVAH,gVelaVAL);
   VEAnalyzeLiquidity(context["bars"],gVelaLiquidity);
   VEAnalyzeRegime(context["bars"],gVelaPriceAction,gVelaFootprint,gVelaRegime);
   gMarketContextJson=payload;
   gMarketContextPublishedAt=publishedAt;
   gMarketContextReady=true;
   gMarketContextReason="ok";
   return true;
}
string DealReportSuffix(const ulong deal)

{

   if(deal==0) return "";

   HistorySelect(0, TimeCurrent()+5);

   if(!HistoryDealSelect(deal))

      return "";

   double px=HistoryDealGetDouble(deal,DEAL_PRICE);

   double vol=HistoryDealGetDouble(deal,DEAL_VOLUME);

   double profit=HistoryDealGetDouble(deal,DEAL_PROFIT)+HistoryDealGetDouble(deal,DEAL_COMMISSION)+HistoryDealGetDouble(deal,DEAL_SWAP)+HistoryDealGetDouble(deal,DEAL_FEE);

   long when=(long)HistoryDealGetInteger(deal,DEAL_TIME);

   long dtype=HistoryDealGetInteger(deal,DEAL_TYPE);

   string eside="UNKNOWN";

   if(dtype==DEAL_TYPE_BUY) eside="BUY";

   else if(dtype==DEAL_TYPE_SELL) eside="SELL";

   ulong orderId=(ulong)HistoryDealGetInteger(deal,DEAL_ORDER);

   ulong positionId=(ulong)HistoryDealGetInteger(deal,DEAL_POSITION_ID);

   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);

   return "|"+U64Text(deal)

          +"|"+DoubleToString(px,digits)

          +"|"+IntegerToString(when)

          +"|"+DoubleToString(vol,VolumeDigits())

          +"|"+DoubleToString(profit,2)

          +"|"+eside

          +"|"+U64Text(orderId)

          +"|"+U64Text(positionId);

}



ulong DealIdFromDetail(const string detail)

{

   int p=StringFind(detail,"deal=");

   if(p<0) return 0;

   string rest=StringSubstr(detail,p+5);

   int sp=StringFind(rest," ");

   if(sp>=0) rest=StringSubstr(rest,0,sp);

   return (ulong)StringToInteger(rest);

}



void AckSignal(const string id, const string status, const string dealSuffix="")

{

   if(id == "") return;

   string responseText;

   GatewayRequest("POST", "/ack", id + "|" + status + dealSuffix, responseText);

}



double NormalizeRequestedVolume(const double requested)

{

   double minLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);

   double maxLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);

   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);

   if(requested <= 0.0 || minLot <= 0.0 || maxLot < minLot || step <= 0.0)

      return 0.0;

   if(requested < minLot - 1e-9 || requested > maxLot + 1e-9)

      return 0.0;

   double units = requested / step;

   double roundedUnits = MathRound(units);

   // Never silently change a requested fixed entry lot to a different size.

   if(MathAbs(units - roundedUnits) > 1e-6)

      return 0.0;

   int digits = 2;

   if(step >= 1.0) digits = 0;

   else if(step >= 0.1) digits = 1;

   else if(step >= 0.01) digits = 2;

   else if(step >= 0.001) digits = 3;

   return NormalizeDouble(roundedUnits * step, digits);

}


double NormalizeLots()

{

   return NormalizeRequestedVolume(Lots);

}



int CountPositions(const ENUM_POSITION_TYPE type)

{

   int count = 0;

   for(int i = PositionsTotal() - 1; i >= 0; --i)

   {

      ulong ticket = PositionGetTicket(i);

      if(ticket == 0 || !PositionSelectByTicket(ticket)) continue;

      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;

      if((long)PositionGetInteger(POSITION_MAGIC) != MagicNumber) continue;

      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) == type) count++;

   }

   return count;

}



int CountSignalEntries(const ENUM_POSITION_TYPE type)

{

   int count = 0;

   for(int i = PositionsTotal() - 1; i >= 0; --i)

   {

      ulong ticket = PositionGetTicket(i);

      if(ticket == 0 || !PositionSelectByTicket(ticket)) continue;

      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;

      if((long)PositionGetInteger(POSITION_MAGIC) != MagicNumber) continue;

      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) != type) continue;

      string comment = PositionGetString(POSITION_COMMENT);

      if(StringFind(comment, "VELA BTC GRID START") == 0 ||

         StringFind(comment, "VELA BTC STACK") == 0)

         count++;

   }

   return count;

}

bool CloseBasketPositions(const ENUM_POSITION_TYPE type,bool &partial)

{

   // HARD-DISABLED: per-ticket Python brain exits are the only authorized close

   // path. A basket-wide close must never touch sibling positions.

   partial = true;

   Print("Vela executor refused basket-wide close: disabled; type=", EnumToString(type));

   return false;

}



bool ClosePositions(const ENUM_POSITION_TYPE type)

{

   bool partial=false;

   return CloseBasketPositions(type,partial);

}



void SendHeartbeat()

{

   string responseText;

   string body = "EA|BTCUSD|" + AccountInfoString(ACCOUNT_SERVER) + "|" + eaSessionId;

   int status = GatewayRequest("POST", "/heartbeat", body, responseText);

   if(status != 200)

      Print("Vela heartbeat failed: status=", status, " response=", responseText);

}



int FindHandled(const string id)

{

   for(int i=ArraySize(handledIds)-1; i>=0; --i)

      if(handledIds[i]==id) return i;

   return -1;

}



void RememberSignal(const string id, const string status)

{

   lastSignalId=id;

   lastSignalStatus=status;

   PersistHandled(id,status);

   int found=FindHandled(id);

   if(found>=0)

   {

      handledStatus[found]=status;

      return;

   }

   int n=ArraySize(handledIds);

   if(n>=32)

   {

      for(int i=1; i<n; ++i)

      {

         handledIds[i-1]=handledIds[i];

         handledStatus[i-1]=handledStatus[i];

      }

      handledIds[n-1]=id;

      handledStatus[n-1]=status;

      return;

   }

   ArrayResize(handledIds,n+1);

   ArrayResize(handledStatus,n+1);

   handledIds[n]=id;

   handledStatus[n]=status;

}



void PipelineLog(const string id, const string side, const double eventTime, const double price, const string stage, const string reason)

{

   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);

   Print("Vela pipeline id=",id,

         " side=",side,

         " time=",DoubleToString(eventTime,3),

         " price=",DoubleToString(price,digits),

         " stage=",stage,

         (reason==""?"":" reason="+reason));

}



void CompleteSignal(const string id, const string side, const double eventTime, const double price, const string status, const string detail)

{

   string wire=status;

   StringReplace(wire,"|","/");

   string stage=wire;

   string reason=detail;

   if(StringFind(wire,"REJECTED:")==0)

   {

      stage="REJECTED";

      reason=StringSubstr(wire,9);

      if(detail!="") reason=reason+" "+detail;

   }

   PipelineLog(id,side,eventTime,price,stage,reason);

   string dealSuffix="";

   if(wire=="FILLED")

      dealSuffix=DealReportSuffix(DealIdFromDetail(detail));

   AckSignal(id,wire,dealSuffix);

   RememberSignal(id,wire);

   UpdateBasketTakeProfit(false); // draw only ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â never auto-close; brain owns exits

   PushBasketStatus();

}




string Hex64(ulong value)
{
   string digits = "0123456789ABCDEF";
   string out = "";
   for(int i = 15; i >= 0; --i)
   {
      int shift = i * 4;
      int nibble = (int)((value >> shift) & 15);
      out += StringSubstr(digits, nibble, 1);
   }
   return out;
}

ulong Fnv1a64(const string text)
{
   ulong h = 1469598103934665603;
   int n = StringLen(text);
   for(int i = 0; i < n; ++i)
   {
      h ^= (ulong)((uchar)StringGetCharacter(text, i));
      h *= 1099511628211;
   }
   return h;
}

string HandledVarName(const string id)
{
   return "VH_" + IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN)) + "_" + Hex64(Fnv1a64(id));
}

int HandledStatusCode(const string status)
{
   string upper = status;
   StringToUpper(upper);
   if(StringFind(upper, "FILLED") == 0) return 3;
   if(StringFind(upper, "ORDER_SENT") == 0) return 2;
   if(StringFind(upper, "REJECT") == 0) return 4;
   return 1;
}

string HandledStatusFromCode(const int code)
{
   if(code == 3) return "FILLED";
   if(code == 2) return "ORDER_SENT";
   if(code == 4) return "REJECTED:already_handled_before_restart";
   return "RECEIVED";
}

void PersistHandled(const string id, const string status)
{
   if(id == "") return;
   GlobalVariableSet(HandledVarName(id), (double)HandledStatusCode(status));
   GlobalVariablesFlush();
}

string RecallHandled(const string id)
{
   if(id == "") return "";
   string name = HandledVarName(id);
   if(!GlobalVariableCheck(name)) return "";
   return HandledStatusFromCode((int)GlobalVariableGet(name));
}

ulong FindRecoveredEntryDeal(const string eventId)
{
   if(eventId == "") return 0;
   if(!HistorySelect(0, TimeCurrent() + 5)) return 0;
   string tag = BuildSignalComment(eventId);
   int total = HistoryDealsTotal();
   int checked = 0;
   for(int i = total - 1; i >= 0 && checked < 1000; --i, ++checked)
   {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0 || deal == lastConfirmedDeal) continue;
      // HistorySelect(0, ...) already loaded this deal; do not reset the list here.
      if(HistoryDealGetString(deal, DEAL_SYMBOL) != _Symbol) continue;
      if((long)HistoryDealGetInteger(deal, DEAL_MAGIC) != MagicNumber) continue;
      if(HistoryDealGetDouble(deal, DEAL_VOLUME) <= 0.0) continue;
      long entry = HistoryDealGetInteger(deal, DEAL_ENTRY);
      if(entry != DEAL_ENTRY_IN && entry != DEAL_ENTRY_INOUT) continue;
      if(StringFind(HistoryDealGetString(deal, DEAL_COMMENT), tag) != 0) continue;
      long dealType = HistoryDealGetInteger(deal, DEAL_TYPE);
      if(dealType != DEAL_TYPE_BUY && dealType != DEAL_TYPE_SELL) continue;
      return deal;
   }
   return 0;
}
ulong FindEntryDeal(const ENUM_POSITION_TYPE type, const ulong orderTicket, const string eventId)
{
   datetime historyFrom = (pendingFillServerTime > 0)
                          ? (datetime)MathMax(0, pendingFillServerTime - 5)
                          : (datetime)MathMax(0, TimeCurrent() - 180);
   if(!HistorySelect(historyFrom, TimeCurrent() + 5)) return 0;
   string tag = BuildSignalComment(eventId);
   int total = HistoryDealsTotal();
   ulong candidates[];
   int candidateCount = 0;
   // Cache deal tickets before EntryDealConfirms selects an individual deal
   // (HistoryDealSelect changes the terminal's current history selection).
   for(int i = total - 1; i >= 0 && i >= total - 60; --i)
   {
      ulong candidate = HistoryDealGetTicket(i);
      if(candidate == 0) continue;
      ArrayResize(candidates, candidateCount + 1);
      candidates[candidateCount++] = candidate;
   }
   for(int i = 0; i < candidateCount; ++i)
   {
      ulong deal = candidates[i];
      if(deal == lastConfirmedDeal) continue;
      if(!EntryDealConfirms(deal, type, orderTicket)) continue;
      if(orderTicket == 0 && eventId != "")
      {
         string comment = HistoryDealGetString(deal, DEAL_COMMENT);
         if(StringFind(comment, tag) != 0) continue;
      }
      return deal;
   }
   return 0;
}

void ClearPendingFill()
{
   pendingFillEventId = "";
   pendingFillOrder = 0;
   pendingFillStartedMs = 0;
   pendingFillServerTime = 0;
}

void ClearPendingExit()
{
   pendingExitEventId = "";
   pendingExitSide = "";
   pendingExitPositionId = 0;
   pendingExitServerTime = 0;
   pendingExitTicket = 0;
   pendingExitOrder = 0;pendingExitStartedMs = 0;
}

void CompletePendingFill(const ulong deal)
{
   if(pendingFillEventId == "") return;
   if(deal == 0) return;
   if(!SelectHistoryDeal(deal)) return;
   string id = pendingFillEventId;
   string side = pendingFillSide;
   double eventTime = pendingFillTime;
   double signalPrice = pendingFillPrice;
   double price = HistoryDealGetDouble(deal, DEAL_PRICE);
   double volume = HistoryDealGetDouble(deal, DEAL_VOLUME);
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   lastConfirmedDeal = deal;
   ClearPendingFill();
   PipelineLog(id, side, eventTime, signalPrice, "FILLED",
               "signal_price=" + DoubleToString(signalPrice, digits)
               + " deal=" + U64Text(deal)
               + " deal_price=" + DoubleToString(price, digits)
               + " volume=" + DoubleToString(volume, VolumeDigits()));
   AckSignal(id,"FILLED",DealReportSuffix(deal));
   RememberSignal(id, "FILLED");
   UpdateBasketTakeProfit(false);
   PushBasketStatus();
}

void CompletePendingExit(const ulong deal)
{
   if(pendingExitEventId == "") return;
   if(deal == 0) return;
   string id = pendingExitEventId;
   string side = pendingExitSide;
   double eventTime = pendingExitTime;
   double signalPrice = pendingExitPrice;
   ClearPendingExit();
   lastConfirmedDeal = deal;
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   PipelineLog(id, side, eventTime, signalPrice, "FILLED",
               "broker_exit_deal=" + U64Text(deal) + " deal_price=" +
               DoubleToString(HistoryDealGetDouble(deal, DEAL_PRICE), digits));
   AckSignal(id, "FILLED", DealReportSuffix(deal));
   RememberSignal(id, "FILLED");
   PushBasketStatus();
}

bool BrokerOrderDefinitivelyRejected(const ulong orderTicket)
{
   if(orderTicket == 0) return false;
   if(OrderSelect(orderTicket)) return false;
   if(!HistoryOrderSelect(orderTicket)) return false;
   ENUM_ORDER_STATE state = (ENUM_ORDER_STATE)HistoryOrderGetInteger(orderTicket, ORDER_STATE);
   return (state == ORDER_STATE_CANCELED ||
           state == ORDER_STATE_REJECTED ||
           state == ORDER_STATE_EXPIRED);
}
void ReconcilePendingBrokerState()
{
   if(pendingFillEventId != "")
   {
      ulong deal = FindEntryDeal(pendingFillType, pendingFillOrder, pendingFillEventId);
      if(deal != 0)
      {
         CompletePendingFill(deal);
      }
      else if(BrokerOrderDefinitivelyRejected(pendingFillOrder))
      {
         string id = pendingFillEventId;
         string side = pendingFillSide;
         double eventTime = pendingFillTime;
         double signalPrice = pendingFillPrice;
         ClearPendingFill();
         string reason = "REJECTED:broker_order_terminal";
         AckSignal(id, reason);
         RememberSignal(id, reason);
         PipelineLog(id, side, eventTime, signalPrice, "REJECTED", reason);
         PushBasketStatus();
      }
      else if(GetTickCount() - pendingFillStartedMs >= PENDING_ACK_TIMEOUT_MS)
      {
         Print("Vela broker confirmation still pending; event=", pendingFillEventId,
               " order=", U64Text(pendingFillOrder), " no retry/no false rejection.");
         pendingFillStartedMs = GetTickCount();
      }
      return;
   }
   if(pendingExitEventId != "")
   {
      ulong deal = FindRecentExitDeal(pendingExitType, pendingExitPositionId, pendingExitServerTime);
      if(deal != 0)
      {
         CompletePendingExit(deal);
      }
      else if(BrokerOrderDefinitivelyRejected(pendingExitOrder))
      {
         string id = pendingExitEventId;
         string side = pendingExitSide;
         double eventTime = pendingExitTime;
         double signalPrice = pendingExitPrice;
         ClearPendingExit();
         string reason = "REJECTED:broker_exit_order_terminal";
         AckSignal(id, reason);
         RememberSignal(id, reason);
         PipelineLog(id, side, eventTime, signalPrice, "REJECTED", reason);
         PushBasketStatus();
      }
      else if(GetTickCount() - pendingExitStartedMs >= PENDING_ACK_TIMEOUT_MS)
      {
         Print("Vela exit confirmation still pending; event=", pendingExitEventId,
               " ticket=", U64Text(pendingExitTicket), " position_id=", U64Text(pendingExitPositionId),
               " order=", U64Text(pendingExitOrder), " no retry/no false rejection.");
         pendingExitStartedMs = GetTickCount();
      }
   }
}

void ReconcileGatewayRecovery()
{
   if(GetTickCount() - gLastRecoveryPollMs < PENDING_RECOVERY_POLL_MS) return;
   gLastRecoveryPollMs = GetTickCount();
   string responseText;
   int status = GatewayRequest("GET", "/recovery?symbol=BTCUSD", "", responseText);
   if(status != 200) return;
   int headerEnd = StringFind(responseText, "\r\n\r\n");
   string body = (headerEnd >= 0) ? StringSubstr(responseText, headerEnd + 4) : "";
   StringTrimLeft(body);
   StringTrimRight(body);
   if(body == "" || body == "NONE") return;
   string lines[];
   int count = StringSplit(body, StringGetCharacter("\n", 0), lines);
   for(int i = 0; i < count; ++i)
   {
      string line = lines[i];
      StringTrimLeft(line);
      StringTrimRight(line);
      if(line == "") continue;
      string fields[];
      if(StringSplit(line, StringGetCharacter("|", 0), fields) < 2) continue;
      string id = fields[0];
      if(id == "") continue;
      // Never reconcile an acknowledgement the live EA is still tracking.
      if(id == pendingFillEventId || id == pendingExitEventId) continue;
      string saved = RecallHandled(id);
      ulong recoveredDeal = FindRecoveredEntryDeal(id);
      if(recoveredDeal != 0 && HistoryDealSelect(recoveredDeal))
      {
         string recoveredSide = (HistoryDealGetInteger(recoveredDeal, DEAL_TYPE) == DEAL_TYPE_BUY) ? "BUY" : "SELL";
         double recoveredTime = (double)HistoryDealGetInteger(recoveredDeal, DEAL_TIME);
         double recoveredPrice = HistoryDealGetDouble(recoveredDeal, DEAL_PRICE);
         lastConfirmedDeal = recoveredDeal;
         AckSignal(id, "FILLED", DealReportSuffix(recoveredDeal));
         RememberSignal(id, "FILLED");
         PipelineLog(id, recoveredSide, recoveredTime, recoveredPrice, "RECOVERY_BROKER_DEAL_CONFIRMED",
                     "deal=" + U64Text(recoveredDeal) + " recovered_after_restart");
         continue;
      }
      // Interrupted RECEIVED/ORDER_SENT (or a dispatched event with no local
      // marker) is ambiguous until broker history proves its outcome.
      // Never convert missing evidence into REJECTED and never replay it.
      if(saved == "" || saved == "RECEIVED" || saved == "ORDER_SENT" || saved == "FILLED")
         continue;
      string settled = saved;
      AckSignal(id, settled);
      RememberSignal(id, settled);
      PipelineLog(id, "-", 0.0, 0.0, "RECOVERY_RECONCILED", settled);
   }
   PushBasketStatus();
}

bool SelectHistoryDeal(const ulong deal)
{
   if(deal == 0) return false;
   datetime historyFrom = (datetime)MathMax(0, TimeCurrent() - 180);
   if(pendingFillEventId != "" && pendingFillServerTime > 0)
      historyFrom = (datetime)MathMax(0, pendingFillServerTime - 5);
   else if(pendingExitEventId != "" && pendingExitServerTime > 0)
      historyFrom = (datetime)MathMax(0, pendingExitServerTime - 5);
   HistorySelect(historyFrom, TimeCurrent() + 5);
   return HistoryDealSelect(deal);
}



bool EntryDealConfirms(const ulong deal, const ENUM_POSITION_TYPE type, const ulong orderTicket)

{

   if(deal==0 || deal==lastConfirmedDeal) return false;

   if(!SelectHistoryDeal(deal)) return false;

   if(HistoryDealGetString(deal,DEAL_SYMBOL)!=_Symbol) return false;

   if((long)HistoryDealGetInteger(deal,DEAL_MAGIC)!=MagicNumber) return false;

   if(HistoryDealGetDouble(deal,DEAL_VOLUME)<=0.0) return false;

   long entry=HistoryDealGetInteger(deal,DEAL_ENTRY);

   if(entry!=DEAL_ENTRY_IN && entry!=DEAL_ENTRY_INOUT) return false;

   long dealType=HistoryDealGetInteger(deal,DEAL_TYPE);

   if(type==POSITION_TYPE_BUY && dealType!=DEAL_TYPE_BUY) return false;

   if(type==POSITION_TYPE_SELL && dealType!=DEAL_TYPE_SELL) return false;

   string comment=HistoryDealGetString(deal,DEAL_COMMENT);

   if(StringFind(comment,"VELA GRID")==0) return false;

   ulong order=(ulong)HistoryDealGetInteger(deal,DEAL_ORDER);

   if(orderTicket!=0 && order!=0 && order!=orderTicket) return false;

   if(orderTicket==0 && StringFind(comment,"VELA BTC")!=0 && StringFind(comment,"VELA-")!=0) return false;

   return true;

}



ulong FindPositionIdentifier(const ulong ticket)

{

   if(ticket==0 || !PositionSelectByTicket(ticket)) return 0;

   if(PositionGetString(POSITION_SYMBOL)!=_Symbol) return 0;

   if((long)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) return 0;

   return (ulong)PositionGetInteger(POSITION_IDENTIFIER);

}

bool ExitDealConfirms(const ulong deal, const ENUM_POSITION_TYPE closedType,

                      const ulong expectedPositionId=0, const long minimumServerTime=0)

{

   if(!SelectHistoryDeal(deal)) return false;

   if(HistoryDealGetString(deal,DEAL_SYMBOL)!=_Symbol) return false;

   if((long)HistoryDealGetInteger(deal,DEAL_MAGIC)!=MagicNumber) return false;

   if(HistoryDealGetDouble(deal,DEAL_VOLUME)<=0.0) return false;

   if(expectedPositionId>0 && (ulong)HistoryDealGetInteger(deal,DEAL_POSITION_ID)!=expectedPositionId) return false;

   if(minimumServerTime>0 && (long)HistoryDealGetInteger(deal,DEAL_TIME)<minimumServerTime-2) return false;

   long entry=HistoryDealGetInteger(deal,DEAL_ENTRY);

   if(entry!=DEAL_ENTRY_OUT && entry!=DEAL_ENTRY_INOUT) return false;

   long dealType=HistoryDealGetInteger(deal,DEAL_TYPE);

   if(closedType==POSITION_TYPE_BUY && dealType!=DEAL_TYPE_SELL) return false;

   if(closedType==POSITION_TYPE_SELL && dealType!=DEAL_TYPE_BUY) return false;

   return true;

}



ulong FindRecentExitDeal(const ENUM_POSITION_TYPE closedType, const ulong expectedPositionId=0,
                         const long minimumServerTime=0)
{
   datetime historyFrom = (minimumServerTime > 0)
                          ? (datetime)MathMax(0, minimumServerTime - 5)
                          : (datetime)MathMax(0, TimeCurrent() - 180);
   if(!HistorySelect(historyFrom, TimeCurrent() + 5)) return 0;
   int total = HistoryDealsTotal();
   ulong candidates[];
   int candidateCount = 0;
   // Cache tickets before ExitDealConfirms selects a single history deal.
   for(int i = total - 1; i >= 0 && i >= total - 100; --i)
   {
      ulong candidate = HistoryDealGetTicket(i);
      if(candidate == 0) continue;
      ArrayResize(candidates, candidateCount + 1);
      candidates[candidateCount++] = candidate;
   }
   for(int i = 0; i < candidateCount; ++i)
   {
      ulong deal = candidates[i];
      if(ExitDealConfirms(deal, closedType, expectedPositionId, minimumServerTime))
         return deal;
   }
   return 0;
}



string BrokerRejectText()

{

   string why=IntegerToString((int)trade.ResultRetcode())+" "+trade.ResultRetcodeDescription();

   StringReplace(why,"|","/");

   return "REJECTED:order_failed ret="+why;

}



// Does NOT attach a broker SL to the ticket ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Â ÃƒÂ¢Ã¢â€šÂ¬Ã¢â€žÂ¢ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã¢â‚¬Â¦Ãƒâ€šÃ‚Â¡ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â emergency basket hard-stop is software-managed.

string ClassifyEntry(const bool accepted, const ulong deal, const ulong order, const ENUM_POSITION_TYPE type)

{

   if(!accepted)

   {

      ClearPendingFill();

      return BrokerRejectText();

   }

   pendingFillOrder=order;

   if(deal!=0 && deal==lastConfirmedDeal)

   {

      ClearPendingFill();

      return "FILLED";

   }

   if(EntryDealConfirms(deal,type,order))

   {

      lastConfirmedDeal=deal;

      ClearPendingFill();

      return "FILLED";

   }

   return "ORDER_SENT";

}



void ArmPendingFill(const string id, const string side, const double eventTime, const double price, const ENUM_POSITION_TYPE type)

{

   pendingFillEventId=id;

   pendingFillStartedMs=GetTickCount();

   pendingFillServerTime=(long)TimeCurrent();

   pendingFillOrder=0;

   pendingFillType=type;

   pendingFillSide=side;

   pendingFillTime=eventTime;

   pendingFillPrice=price;

}



string BuildSignalComment(const string eventId)
{
   int length = StringLen(eventId);
   int start = (length > 25) ? length - 25 : 0;
   return "VELA-" + StringSubstr(eventId, start, 25);
}


void ProcessSignal(const string payload)

{
   // Keep unresolved broker acknowledgements serialized. The gateway retains
   // later commands until the current event is confirmed, so IDs cannot cross.
   if(pendingFillEventId != "" || pendingExitEventId != "") return;

   string fields[];

   ushort sep = StringGetCharacter("|", 0);

   int n = StringSplit(payload, sep, fields);

   if(n < 7)

   {

      Print("Vela pipeline id= side= time=0.000 price=0 stage=REJECTED reason=malformed_signal");

      return;

   }



   string id = fields[0];

   string side = fields[1];

   string symbol = fields[2];

   double signalPrice = StringToDouble(fields[3]);

   // fields[4]/fields[5] are legacy SL/TP slots ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Â ÃƒÂ¢Ã¢â€šÂ¬Ã¢â€žÂ¢ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã¢â‚¬Â¦Ãƒâ€šÃ‚Â¡ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â ignored. Collective basket owns exits.

   double eventTime = StringToDouble(fields[6]);
   // Optional field 8: exact requested entry volume. Field 7 remains exit ticket.
   double requestedVolume = (n >= 9) ? StringToDouble(fields[8]) : Lots;
   if(requestedVolume <= 0.0) requestedVolume = Lots;



   if(id == "")

   {

      PipelineLog("-", side, eventTime, signalPrice, "REJECTED", "missing_signal_id");

      return;

   }

   string durablePrior=RecallHandled(id);

   if(durablePrior!="")

   {

      PipelineLog(id,side,eventTime,signalPrice,"DUPLICATE_SKIPPED","persisted_handled_as_"+durablePrior);

      AckSignal(id,durablePrior);

      return;

   }

   int prior = FindHandled(id);

   if(prior >= 0)

   {

      string kept = handledStatus[prior];

      PipelineLog(id, side, eventTime, signalPrice, "DUPLICATE_SKIPPED", "already handled as "+kept);

      AckSignal(id, kept);

      return;

   }

   int quoteDigits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);

   PipelineLog(id, side, eventTime, signalPrice, "MT5_RECEIVED",

               "individual_sl=0 individual_tp=0 basket_managed=1 wire_sl="+fields[4]+" wire_tp="+fields[5]);

   AckSignal(id, "RECEIVED");

   RememberSignal(id, "RECEIVED");



   if(symbol != "BTCUSD" || _Symbol != "BTCUSD")

   {

      CompleteSignal(id, side, eventTime, signalPrice, "REJECTED:symbol_rejected", "");

      return;

   }

   if(MathAbs((double)TimeGMT() - eventTime) > 5.0)

   {

      CompleteSignal(id, side, eventTime, signalPrice, "REJECTED:stale_signal", "");

      return;

   }



   MqlTick tick;

   if(!SymbolInfoTick(_Symbol, tick) || tick.ask <= 0.0 || tick.bid <= 0.0)

   {

      CompleteSignal(id, side, eventTime, signalPrice, "REJECTED:no_quote", "");

      return;

   }

   if((tick.ask - tick.bid) > MaxSpreadUSD)

   {

      CompleteSignal(id, side, eventTime, signalPrice, "REJECTED:spread_rejected",

                     "spread="+DoubleToString(tick.ask-tick.bid, quoteDigits));

      return;

   }

   bool buySide = (side == "BUY");

   bool sellSide = (side == "SELL");

   double liveEntryPrice = buySide ? tick.ask : (sellSide ? tick.bid : signalPrice);

   if((buySide || sellSide) &&

      MathAbs(liveEntryPrice - signalPrice) > MaxEntryDeviationUSD)

   {

      CompleteSignal(id, side, eventTime, signalPrice, "REJECTED:price_moved_away",

                     "live="+DoubleToString(liveEntryPrice, quoteDigits));

      return;

   }



   if(side != "BUY" && side != "SELL" && side != "EXIT_LONG" && side != "EXIT_SHORT")

   {

      CompleteSignal(id, side, eventTime, signalPrice, "REJECTED:legacy_strategy_disabled", "Python brain is the only authorized signal source");

      return;

   }



   string result = "REJECTED:ignored";

   string detail = "";

   if(side == "EXIT_LONG" || side == "EXIT_SHORT")

   {

      ENUM_POSITION_TYPE closing = (side == "EXIT_LONG") ? POSITION_TYPE_BUY : POSITION_TYPE_SELL;

      // Optional 8th field: target ticket for independent per-trade exits.

      ulong targetTicket = (n >= 8) ? (ulong)StringToInteger(fields[7]) : 0;

      if(targetTicket > 0)

      {

         if(!PositionSelectByTicket(targetTicket) ||

            PositionGetString(POSITION_SYMBOL) != _Symbol ||

            (long)PositionGetInteger(POSITION_MAGIC) != MagicNumber ||

            (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) != closing)

         {

            result = "REJECTED:no_matching_position";

            detail = "ticket=" + U64Text(targetTicket);

         }

         else

         {

            pendingExitPositionId = FindPositionIdentifier(targetTicket);
            if(pendingExitPositionId == 0)
            {
               result = "REJECTED:position_identifier_unavailable";
               detail = "ticket=" + U64Text(targetTicket);
            }
            else
            {
            pendingExitEventId = id;

            pendingExitSide = side;

            pendingExitTime = eventTime;

            pendingExitPrice = signalPrice;

            pendingExitType = closing;

            pendingExitServerTime = (long)TimeCurrent();

            pendingExitTicket = targetTicket;

            pendingExitOrder = 0;pendingExitStartedMs = GetTickCount();

            gLastCloseRetcode = "";

            bool closedOne = trade.PositionClose(targetTicket);

            pendingExitOrder = trade.ResultOrder();ulong deal = FindRecentExitDeal(closing, pendingExitPositionId, pendingExitServerTime);

            if(closedOne && CountPositions(closing) >= 0 &&

               ExitDealConfirms(deal, closing, pendingExitPositionId, pendingExitServerTime)

               )

            {

               result = "FILLED";

               detail = "deal=" + U64Text(deal) + " path=python_brain_exit ticket=" + U64Text(targetTicket);

               pendingExitEventId = "";

               pendingExitSide = "";

               pendingExitPositionId = 0;

               pendingExitServerTime = 0;

               pendingExitTicket = 0;

               pendingExitOrder = 0;pendingExitStartedMs = 0;

            }

            else if(closedOne)

            {

               result = "ORDER_SENT";

               detail = "ticket=" + U64Text(targetTicket);

            }

            else

            {

               result = (StringFind(gLastCloseRetcode, "10018") == 0 ||

                         StringFind(gLastCloseRetcode, "market closed") >= 0)

                        ? "REJECTED:market_closed" : "REJECTED:close_failed";

               if(StringLen(gLastCloseRetcode) > 0)

                  detail = "ret=" + gLastCloseRetcode + " ticket=" + U64Text(targetTicket);

               pendingExitEventId = "";

               pendingExitSide = "";

               pendingExitPositionId = 0;

               pendingExitServerTime = 0;

               pendingExitTicket = 0;

               pendingExitOrder = 0;pendingExitStartedMs = 0;

            }

            SyncBasketAfterClose();
            }


         }

      }

      else
      {
         result = "REJECTED:missing_position_ticket";
         detail = "Per-position exits require an exact ticket; basket close is disabled.";
      }

   }

   else

   {

      ENUM_POSITION_TYPE wanted = (side == "BUY") ? POSITION_TYPE_BUY : POSITION_TYPE_SELL;

      {

         double volume = NormalizeRequestedVolume(requestedVolume);

         if(volume <= 0.0)
         {
            result = "REJECTED:volume_invalid_or_step_mismatch";
            detail = "requested=" + DoubleToString(requestedVolume, 4) +
                     " min=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), 4) +
                     " step=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP), 4) +
                     " max=" + DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX), 4);
         }

         else

         {
            double requiredMargin = 0.0;
            ENUM_ORDER_TYPE marginType = (side == "BUY") ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
            double marginPrice = (side == "BUY") ? tick.ask : tick.bid;
            if(!OrderCalcMargin(marginType, _Symbol, volume, marginPrice, requiredMargin) ||
               requiredMargin <= 0.0 || requiredMargin > AccountInfoDouble(ACCOUNT_MARGIN_FREE))
            {
               result = "REJECTED:insufficient_free_margin";
            }
            else
            {
            double entry = (side == "BUY") ? tick.ask : tick.bid;
            double initialSL = 0.0;
            double slDistanceATR = 0.0;
            string slSource = "";

            if(!BuildInitialStopLoss(wanted, tick, entry, initialSL, slSource, slDistanceATR))
            {
               result = "REJECTED:initial_stop_loss_unavailable";
               detail = "Entry blocked: mandatory broker-side swing+ATR SL could not be calculated or validated.";
               Print("Python brain entry blocked: no valid individual SL. side=", side);
            }
            else
            {
               ArmPendingFill(id, side, eventTime, signalPrice, wanted);

               bool executed = (side == "BUY")
                               ? trade.Buy(volume, _Symbol, 0.0, initialSL, 0.0, BuildSignalComment(id))
                               : trade.Sell(volume, _Symbol, 0.0, initialSL, 0.0, BuildSignalComment(id));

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

               int priceDigits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
               if(result == "FILLED")
                  detail = "deal=" + IntegerToString((long)trade.ResultDeal()) +
                           " path=python_brain_entry sl=" + DoubleToString(initialSL, priceDigits) +
                           " sl_source=" + slSource +
                           " sl_atr=" + DoubleToString(slDistanceATR, 2);
               else if(result == "ORDER_SENT")
                  detail = "order=" + IntegerToString((long)trade.ResultOrder()) +
                           " path=python_brain_entry sl=" + DoubleToString(initialSL, priceDigits) +
                           " sl_source=" + slSource +
                           " sl_atr=" + DoubleToString(slDistanceATR, 2);

               Print("Python brain entry side=", side, " lots=", volume,
                     " requested_lots=", requestedVolume,
                     " sl=", DoubleToString(initialSL, priceDigits),
                     " sl_source=", slSource,
                     " sl_atr=", DoubleToString(slDistanceATR, 2),
                     " status=", result);
            }
            }
         }

      }

   }



   CompleteSignal(id, side, eventTime, signalPrice, result, detail);

}



void OnTradeTransaction(const MqlTradeTransaction &trans,const MqlTradeRequest &request,const MqlTradeResult &result)

{

   if(trans.type != TRADE_TRANSACTION_DEAL_ADD) return;

   ulong deal = trans.deal;

   if(pendingExitEventId != "" &&

      ExitDealConfirms(deal,pendingExitType,pendingExitPositionId,pendingExitServerTime))

   {

      CompletePendingExit(deal);

      return;

   }

   if(pendingFillEventId == "") return;

   if(!EntryDealConfirms(deal, pendingFillType, pendingFillOrder)) return;

   CompletePendingFill(deal);

}



int OnInit()

{
   if((ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE) != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
   {
      Print("Vela executor disabled: independent BUY/SELL positions require a hedging MT5 account.");
      return INIT_FAILED;
   }

   if(StringLen(BridgeKey) < 48)
   {
      Print("Vela executor disabled: set the local gateway key in EA inputs (BridgeKey).");
      return INIT_PARAMETERS_INCORRECT;
   }

   if(StopLossLookbackBars < 20 || StopLossATRPeriod < 2 ||
      StopLossBufferATR < 0.0 ||
      StopLossMinDistanceATR <= 0.0 ||
      StopLossMaxDistanceATR < StopLossMinDistanceATR ||
      StopLossFallbackATR < StopLossMinDistanceATR ||
      StopLossFallbackATR > StopLossMaxDistanceATR)
   {
      Print("Vela executor disabled: invalid mandatory initial SL parameters.");
      return INIT_PARAMETERS_INCORRECT;
   }

if(_Symbol != "BTCUSD")

   {

      Print("Python brain executor refused: attach to exact BTCUSD only.");

      return INIT_FAILED;

   }

   string server = AccountInfoString(ACCOUNT_SERVER);

   long mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);

   bool serverAllowed = (StringLen(ExpectedServer) == 0 || server == ExpectedServer);
   if(!serverAllowed || mode != ACCOUNT_TRADE_MODE_DEMO)

   {

      Print("Python brain executor DEMO-ONLY refusal. server=", server, " trade_mode=", mode);

      return INIT_FAILED;

   }

   Print("VELA broker auto-detected: ", server, " | DEMO ONLY");

   if(!TerminalInfoInteger(TERMINAL_CONNECTED) || !TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ||

      !MQLInfoInteger(MQL_TRADE_ALLOWED))

   {

      Print("Python brain executor refused: terminal or EA trading permission is disabled.");

      return INIT_FAILED;

   }



   atrHandle=iATR(_Symbol,PERIOD_M1,ATRPeriod);
   if(atrHandle == INVALID_HANDLE)
   {
      Print("Vela executor disabled: M1 ATR indicator could not be created.");
      return INIT_FAILED;
   }

   ValidateGridStateOnInit();

   trade.SetExpertMagicNumber(MagicNumber);

   trade.SetDeviationInPoints(DeviationPoints);

   trade.SetTypeFillingBySymbol(_Symbol);

   trade.SetAsyncMode(false);

   EventSetMillisecondTimer(MathMax(100, PollMilliseconds));

   ReconcileGatewayRecovery();

   eaSessionId = IntegerToString((int)TimeLocal()) + "-" + IntegerToString((int)GetTickCount());

   SendHeartbeat();

   lastHeartbeat = TimeLocal();


   Print("Python brain executor started: ", server, " / BTCUSD / lots=", NormalizeLots(),

         " / magic=", MagicNumber,

         " / session=", eaSessionId,

         " / policy=independent_hedged_positions",

         " / stack=independent / grid=OFF",

         " / max spread USD=", MaxSpreadUSD,
         " / initial_sl=confirmed_swing_plus_atr",
         " / sl_buffer_atr=", StopLossBufferATR,
         " / sl_min_atr=", StopLossMinDistanceATR,
         " / sl_max_atr=", StopLossMaxDistanceATR,
         " / sl_fallback_atr=", StopLossFallbackATR,
         " / broker_side_sl=REQUIRED");

   Print("Python brain executor policy: independent hedged entries; fixed requested lot; broker-side individual SL required; profitable exits remain per-ticket.");
   Print("Required MT5 socket permission: ", BridgeHost, ":", BridgePort);

   return INIT_SUCCEEDED;

}



void OnDeinit(const int reason)

{

   EventKillTimer();

   RemoveBasketTakeProfit();

   pendingFillEventId = "";

   pendingExitEventId = "";

   if(atrHandle!=INVALID_HANDLE) IndicatorRelease(atrHandle);

}



void OnTimer()

{

   // Heartbeat even if the broker feed is briefly down so VELA can detect EA life

   // after Tickmill terminal restarts / EA reinitialization.

   if(TimeLocal() - lastHeartbeat >= 2)

   {

      SendHeartbeat();

      lastHeartbeat = TimeLocal();

   }

   if(!TerminalInfoInteger(TERMINAL_CONNECTED)) return;

   ManageBasketStatus();

   PushBasketStatus();

   ReconcilePendingBrokerState();

   ReconcileGatewayRecovery();

   // /next dequeues one item. Never call it while a broker acknowledgement is
   // unresolved, otherwise a later signal would be removed before ProcessSignal
   // can accept it. Keep the gateway queue intact until the current event settles.
   if(pendingFillEventId == "" && pendingExitEventId == "")
   {
      string responseText;

      int status = GatewayRequest("GET", "/next", "", responseText);

      if(status != 200)
      {
         if(!bridgeWarningShown)
         {
            Print("Python brain executor cannot reach local signal gateway over TCP socket. status=",
                  status, " response=", responseText, " host=", BridgeHost, " port=", BridgePort);
            bridgeWarningShown = true;
         }
      }
      else
      {
         bridgeWarningShown = false;
         int headerEnd = StringFind(responseText, "\r\n\r\n");
         string payload = (headerEnd >= 0) ? StringSubstr(responseText, headerEnd + 4) : "";
         StringTrimLeft(payload);
         StringTrimRight(payload);
         if(payload != "" && payload != "NONE")
            ProcessSignal(payload);
      }
   }

   // Read-only context poll continues while an acknowledgement is pending.
   PollMarketContext();

}



void OnTick()

{

   // Status sync only ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â no EA auto-exit / hard-stop / basket-TP close.

   // Python brain EXIT_LONG / EXIT_SHORT are the sole discretionary exit path.

   ManageBasketStatus();

}







