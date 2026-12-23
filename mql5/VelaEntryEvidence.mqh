#ifndef VELA_ENTRY_EVIDENCE_MQH
#define VELA_ENTRY_EVIDENCE_MQH
#include "JAson.mqh"

struct VelaEvidence
{
   string module;
   double bias;
   double confidence;
   string notes;
   string quality;
};

double VEClamp(double x,double lo,double hi){ return MathMax(lo,MathMin(hi,x)); }
double VENum(CJAVal &o,string k,double fallback=0.0)
{
   if(!o.HasKey(k) || !o[k].IsNumeric()) return fallback;
   return o[k].ToDbl();
}
string VEString(CJAVal &o,string k,string fallback="")
{
   if(!o.HasKey(k,jtSTR)) return fallback;
   return o[k].ToStr();
}
void VEAddNote(VelaEvidence &e,string note)
{
   if(StringLen(e.notes)>0) e.notes+="|";
   e.notes+=note;
}
double VEEMA(CJAVal &bars,int count,int period)
{
   if(count<period) return 0.0;
   double ema=0.0;
   for(int i=0;i<period;i++) ema+=VENum(bars[i],"close");
   ema/=period;
   double k=2.0/(period+1.0);
   for(int i=period;i<count;i++) ema=VENum(bars[i],"close")*k+ema*(1.0-k);
   return ema;
}
double VEATR(CJAVal &bars,int count,int period)
{
   if(count<period+1) return 0.0;
   double sum=0.0;
   int start=count-period;
   for(int i=start;i<count;i++)
   {
      double h=VENum(bars[i],"high"),l=VENum(bars[i],"low");
      double pc=VENum(bars[i-1],"close");
      sum+=MathMax(h-l,MathMax(MathAbs(h-pc),MathAbs(l-pc)));
   }
   return sum/period;
}
void VEInit(VelaEvidence &e,string name)
{
   e.module=name; e.bias=0.0; e.confidence=0.0; e.notes=""; e.quality="unavailable";
}

// Ported from src/brain/price_action.py. Inputs must be Binance exchange OHLCV bars.
void VEAnalyzePriceAction(CJAVal &bars,VelaEvidence &e)
{
   VEInit(e,"price_action");
   int n=bars.Size();
   if(n<30){ VEAddNote(e,"insufficient_exchange_bars"); return; }
   double ema8=VEEMA(bars,n,8),ema21=VEEMA(bars,n,21),atr=VEATR(bars,n,14);
   if(atr<=0.0){ VEAddNote(e,"indicators_unavailable"); return; }
   double price=VENum(bars[n-1],"close");
   double totalVol=0.0,vwapNum=0.0;
   int first=MathMax(0,n-40);
   for(int i=first;i<n;i++)
   {
      double vol=VENum(bars[i],"volume");
      totalVol+=vol;
      vwapNum+=((VENum(bars[i],"high")+VENum(bars[i],"low")+VENum(bars[i],"close"))/3.0)*vol;
   }
   if(totalVol<=0.0){ VEAddNote(e,"exchange_volume_unavailable"); return; }
   double vwap=vwapNum/totalVol;
   e.confidence=0.32;
   if(price>vwap && ema8>ema21){ e.bias+=0.45; VEAddNote(e,"trend_up"); }
   else if(price<vwap && ema8<ema21){ e.bias-=0.45; VEAddNote(e,"trend_down"); }
   else VEAddNote(e,"mixed_structure");
   double swingHigh=-DBL_MAX,swingLow=DBL_MAX;
   for(int i=n-6;i<n-1;i++){ swingHigh=MathMax(swingHigh,VENum(bars[i],"high")); swingLow=MathMin(swingLow,VENum(bars[i],"low")); }
   if(price>swingHigh){ e.bias+=0.25; VEAddNote(e,"break_structure_up"); e.confidence+=0.15; }
   else if(price<swingLow){ e.bias-=0.25; VEAddNote(e,"break_structure_down"); e.confidence+=0.15; }
   CJAVal last,prev; last=bars[n-1]; prev=bars[n-2];
   double o=VENum(last,"open"),h=VENum(last,"high"),l=VENum(last,"low"),c=VENum(last,"close");
   double body=MathMax(MathAbs(c-o),1e-9),upper=h-MathMax(c,o),lower=MathMin(c,o)-l,span=MathMax(h-l,1e-9);
   double loc=(c-l)/span;
   VEAddNote(e,c>=o?"candle_close_up":"candle_close_down");
   if(loc>=0.70) VEAddNote(e,"close_accepted_high"); else if(loc<=0.30) VEAddNote(e,"close_accepted_low");
   if(upper>body*1.8) VEAddNote(e,"rejection_wick_high");
   if(lower>body*1.8) VEAddNote(e,"rejection_wick_low");
   double pc=VENum(prev,"close");
   if(c>pc) VEAddNote(e,"follow_through_up"); else if(c<pc) VEAddNote(e,"follow_through_down");
   if(body>=atr*0.85) VEAddNote(e,"impulse_candle"); else if(body<=atr*0.35) VEAddNote(e,"weak_body_candle");
   if(pc>VENum(prev,"open") && c<VENum(prev,"low")) VEAddNote(e,"failed_upside_follow_through");
   if(pc<VENum(prev,"open") && c>VENum(prev,"high")) VEAddNote(e,"failed_downside_follow_through");
   double avgVol=0.0; for(int i=n-20;i<n;i++) avgVol+=VENum(bars[i],"volume"); avgVol/=20.0;
   if(avgVol>0.0 && VENum(last,"volume")>=avgVol*1.25){ VEAddNote(e,"exchange_volume_expansion"); e.confidence+=0.08; }
   double priorAtr=VEATR(bars,n-5,14);
   if(priorAtr>0.0 && atr/priorAtr>1.35){ VEAddNote(e,"volatility_shock"); e.confidence=MathMax(0.2,e.confidence-0.05); e.bias*=0.7; }
   e.bias=VEClamp(e.bias,-1.0,1.0); e.confidence=VEClamp(e.confidence,0.0,1.0);
   e.quality="verified_exchange_ohlcv_and_base_volume";
}

// Ported from src/brain/market_structure.py.
void VEAnalyzeMarketStructure(CJAVal &bars,VelaEvidence &e)
{
   VEInit(e,"market_structure"); int n=bars.Size();
   if(n<40){ VEAddNote(e,"insufficient_bars"); e.quality="weak"; return; }
   double price=VENum(bars[n-1],"close"),fastH=-DBL_MAX,fastL=DBL_MAX,slowH=-DBL_MAX,slowL=DBL_MAX;
   double recentH=-DBL_MAX,recentL=DBL_MAX;
   for(int i=n-12;i<n-1;i++){ fastH=MathMax(fastH,VENum(bars[i],"high")); fastL=MathMin(fastL,VENum(bars[i],"low")); }
   for(int i=n-40;i<n-5;i++){ slowH=MathMax(slowH,VENum(bars[i],"high")); slowL=MathMin(slowL,VENum(bars[i],"low")); }
   for(int i=n-8;i<n-1;i++){ recentH=MathMax(recentH,VENum(bars[i],"high")); recentL=MathMin(recentL,VENum(bars[i],"low")); }
   bool hh=VENum(bars[n-1],"high")>recentH;
   double priorLow=DBL_MAX; for(int i=n-8;i<n-1;i++) priorLow=MathMin(priorLow,VENum(bars[i],"low"));
   bool hl=VENum(bars[n-1],"low")>priorLow && price>VENum(bars[n-4],"close");
   bool lh=VENum(bars[n-1],"high")<recentH && price<VENum(bars[n-4],"close");
   bool ll=VENum(bars[n-1],"low")<recentL;
   e.confidence=0.35;
   if(hh && hl){ e.bias+=0.4; VEAddNote(e,"higher_highs_higher_lows"); }
   else if(lh && ll){ e.bias-=0.4; VEAddNote(e,"lower_highs_lower_lows"); }
   else VEAddNote(e,"mixed_swings");
   if(price>slowH && price>fastH){ e.bias+=0.25; VEAddNote(e,"break_of_structure_up"); e.confidence+=0.15; }
   else if(price<slowL && price<fastL){ e.bias-=0.25; VEAddNote(e,"break_of_structure_down"); e.confidence+=0.15; }
   double priorDrift=VENum(bars[n-6],"close")-VENum(bars[n-20],"close");
   double recentDrift=price-VENum(bars[n-6],"close");
   if(priorDrift>0 && recentDrift<0 && MathAbs(recentDrift)>MathAbs(priorDrift)*0.35){ VEAddNote(e,"change_of_character_bearish"); e.bias-=0.2; e.confidence+=0.1; }
   else if(priorDrift<0 && recentDrift>0 && MathAbs(recentDrift)>MathAbs(priorDrift)*0.35){ VEAddNote(e,"change_of_character_bullish"); e.bias+=0.2; e.confidence+=0.1; }
   CJAVal last; last=bars[n-1];
   double o=VENum(last,"open"),h=VENum(last,"high"),l=VENum(last,"low"),c=VENum(last,"close");
   double body=MathMax(MathAbs(c-o),1e-9);
   if(h-MathMax(c,o)>body*1.8){ VEAddNote(e,"rejection_wick_high"); e.bias-=0.15; }
   if(MathMin(c,o)-l>body*1.8){ VEAddNote(e,"rejection_wick_low"); e.bias+=0.15; }
   double span=-DBL_MAX,minLow=DBL_MAX,avgSpan=0.0;
   for(int i=n-10;i<n;i++){ span=MathMax(span,VENum(bars[i],"high")); minLow=MathMin(minLow,VENum(bars[i],"low")); }
   for(int i=n-30;i<n-10;i++) avgSpan+=VENum(bars[i],"high")-VENum(bars[i],"low");
   avgSpan/=20.0;
   if(avgSpan>0.0 && span-minLow<avgSpan*0.55) VEAddNote(e,"compression");
   else if(avgSpan>0.0 && span-minLow>avgSpan*1.6) VEAddNote(e,"displacement");
   e.bias=VEClamp(e.bias,-1.0,1.0); e.confidence=VEClamp(e.confidence,0.0,1.0);
   e.quality="verified_exchange_ohlcv_structure";
}

// Ported from src/brain/liquidity.py (confirmed swings exclude the newest three bars).
void VEAnalyzeLiquidity(CJAVal &bars,VelaEvidence &e)
{
   VEInit(e,"liquidity"); int n=bars.Size();
   if(n<30){ VEAddNote(e,"insufficient_bars"); e.quality="weak"; return; }
   double swingHighs[256],swingLows[256]; int nh=0,nl=0;
   int begin=MathMax(3,n-250);
   for(int i=begin;i<n-3;i++)
   {
      double h=VENum(bars[i],"high"),l=VENum(bars[i],"low"); bool isH=true,isL=true;
      for(int j=i-3;j<=i+3;j++) if(j!=i){ if(VENum(bars[j],"high")>=h) isH=false; if(VENum(bars[j],"low")<=l) isL=false; }
      if(isH && nh<256) swingHighs[nh++]=h;
      if(isL && nl<256) swingLows[nl++]=l;
   }
   double price=VENum(bars[n-1],"close"); e.confidence=0.25; e.quality="verified_exchange_price_swings";
   if(nh>=2 && MathAbs(swingHighs[nh-1]-swingHighs[nh-2])/MathMax(swingHighs[nh-2],1.0)<0.0005){ VEAddNote(e,"equal_highs"); e.confidence+=0.1; }
   if(nl>=2 && MathAbs(swingLows[nl-1]-swingLows[nl-2])/MathMax(swingLows[nl-2],1.0)<0.0005){ VEAddNote(e,"equal_lows"); e.confidence+=0.1; }
   CJAVal last; last=bars[n-1];
   if(nh>0 && price>swingHighs[nh-1])
   {
      VEAddNote(e,"liquidity_sweep_high");
      if(price<swingHighs[nh-1]*1.0002 && price<VENum(last,"high")){ e.bias-=0.25; VEAddNote(e,"rejection_after_high_sweep"); }
      else { e.bias+=0.2; VEAddNote(e,"hold_above_swept_high"); }
      e.confidence+=0.15;
   }
   if(nl>0 && price<swingLows[nl-1])
   {
      VEAddNote(e,"liquidity_sweep_low");
      if(price>swingLows[nl-1]*0.9998){ e.bias+=0.25; VEAddNote(e,"rejection_after_low_sweep"); }
      else { e.bias-=0.2; VEAddNote(e,"hold_below_swept_low"); }
      e.confidence+=0.15;
   }
   if(e.notes==""){ VEAddNote(e,"no_clear_liquidity_event"); e.confidence=0.15; }
   VEAddNote(e,"no_hidden_institutional_orders_claimed");
   e.bias=VEClamp(e.bias,-1.0,1.0); e.confidence=VEClamp(e.confidence,0.0,1.0);
}

// Ported from src/brain/regime.py. This evidence is descriptive, not an entry trigger.
void VEAnalyzeRegime(CJAVal &bars,VelaEvidence &pa,VelaEvidence &fp,VelaEvidence &e)
{
   VEInit(e,"regime"); int n=bars.Size();
   if(n<40){ VEAddNote(e,"insufficient_bars"); e.quality="weak"; return; }
   double atr=VEATR(bars,n,14),prior=0.0;
   if(n>40) prior=VEATR(bars,n-10,14);
   e.confidence=0.4; e.quality="verified_exchange_ohlcv";
   double maxClose=-DBL_MAX,minClose=DBL_MAX;
   for(int i=n-20;i<n;i++){ double c=VENum(bars[i],"close"); maxClose=MathMax(maxClose,c); minClose=MathMin(minClose,c); }
   if(atr>0.0)
   {
      double compression=(maxClose-minClose)/atr;
      if(compression<1.2){ VEAddNote(e,"compression"); e.confidence+=0.1; }
      else if(compression>3.5){ VEAddNote(e,"expansion"); e.confidence+=0.1; }
      if(prior>0.0 && atr/prior>1.4) VEAddNote(e,"volatility_expansion");
      else if(prior>0.0 && atr/prior<0.75) VEAddNote(e,"volatility_contraction");
   }
   if(StringFind(pa.notes,"trend_up")>=0){ e.bias+=0.35; VEAddNote(e,StringFind(pa.notes,"break_structure_up")>=0?"strong_bullish_trend":"weak_bullish_trend"); }
   else if(StringFind(pa.notes,"trend_down")>=0){ e.bias-=0.35; VEAddNote(e,StringFind(pa.notes,"break_structure_down")>=0?"strong_bearish_trend":"weak_bearish_trend"); }
   else VEAddNote(e,"range_or_transition");
   if(StringFind(pa.notes,"volatility_shock")>=0 || StringFind(fp.notes,"volatility_shock")>=0){ VEAddNote(e,"unstable_noisy"); e.confidence=MathMax(0.2,e.confidence-0.15); e.bias*=0.5; }
   if(StringFind(fp.notes,"balanced_aggressor_delta")>=0 && StringFind(pa.notes,"price_inside_value_area")>=0){ VEAddNote(e,"range"); e.bias*=0.4; }
   e.bias=VEClamp(e.bias,-1.0,1.0); e.confidence=VEClamp(e.confidence,0.0,1.0);
}

// Verified Binance aggregate-trade footprint. Mirrors src/brain/footprint.py.
void VEAnalyzeFootprint(CJAVal &fp,VelaEvidence &e)
{
   VEInit(e,"footprint"); int n=fp.Size();
   if(n<1){ VEAddNote(e,"no_exchange_trade_tape"); return; }
   double ratios[8],deltas[8]; int used=0; double totalVolume=0.0;
   int first=MathMax(0,n-8);
   for(int i=first;i<n;i++)
   {
      CJAVal bar; bar=fp[i]; CJAVal levels; levels=bar["levels"];
      double buy=0.0,sell=0.0;
      for(int j=0;j<levels.Size();j++){ buy+=VENum(levels[j],"buyVolume"); sell+=VENum(levels[j],"sellVolume"); }
      double total=buy+sell;
      if(total>0.0 && used<8){ deltas[used]=buy-sell; ratios[used]=(buy-sell)/total; totalVolume+=total; used++; }
   }
   if(used<3){ VEAddNote(e,"insufficient_real_trade_bars"); e.quality="unavailable"; return; }
   double lastRatio=ratios[used-1],cum=0.0,cumAbs=0.0;
   for(int i=0;i<used;i++){ cum+=deltas[i]; cumAbs+=MathAbs(deltas[i]); }
   double cumulativeScore=VEClamp(cum/MathMax(cumAbs,1.0),-1.0,1.0);
   e.bias=0.55*lastRatio+0.45*cumulativeScore;
   e.confidence=MathMin(0.95,0.30+MathAbs(lastRatio)*0.40+MathAbs(cumulativeScore)*0.25+MathMin(used,8)*0.025);
   CJAVal last; last=fp[n-1];
   double high=VENum(last,"high"),low=VENum(last,"low"),close=VENum(last,"close");
   int trades=(int)VENum(last,"trade_count");
   double closeLoc=(high>low)?(close-low)/(high-low):-1.0;
   if(lastRatio>0.12) VEAddNote(e,"aggressive_buy_taker_volume");
   else if(lastRatio< -0.12) VEAddNote(e,"aggressive_sell_taker_volume");
   else VEAddNote(e,"balanced_aggressor_delta");
   if(closeLoc>=0.0 && trades>=10)
   {
      if(lastRatio>0.12 && closeLoc>=0.55){ VEAddNote(e,"buy_aggression_with_upward_acceptance"); e.bias=MathMax(e.bias,MathMin(1.0,0.22+lastRatio*0.45)); }
      else if(lastRatio< -0.12 && closeLoc<=0.45){ VEAddNote(e,"sell_aggression_with_downward_acceptance"); e.bias=MathMin(e.bias,MathMax(-1.0,-0.22+lastRatio*0.45)); }
      else if(lastRatio>=0.20 && closeLoc<=0.40){ VEAddNote(e,"possible_sell_absorption_of_buyers"); VEAddNote(e,"failed_upward_progress"); e.bias=MathMin(e.bias,MathMax(-1.0,e.bias*0.55-0.18)); e.confidence=MathMin(0.95,e.confidence+0.04); }
      else if(lastRatio<=-0.20 && closeLoc>=0.60){ VEAddNote(e,"possible_buy_absorption_of_sellers"); VEAddNote(e,"failed_downward_progress"); e.bias=MathMax(e.bias,MathMin(1.0,e.bias*0.55+0.18)); e.confidence=MathMin(0.95,e.confidence+0.04); }
   }
   if(lastRatio*cumulativeScore<0.0 && MathAbs(cumulativeScore)>=0.20) VEAddNote(e,"last_bar_aggressor_diverges_from_cumulative_delta");
   int same=0; for(int i=MathMax(0,used-3);i<used;i++) if((lastRatio>0.0 && ratios[i]>0.08)||(lastRatio<0.0 && ratios[i]<-0.08)) same++;
   if(same==3 && MathAbs(lastRatio)>0.08)
   {
      VEAddNote(e,"three_bar_stacked_aggressor_imbalance"); e.confidence=MathMin(0.98,e.confidence+0.08);
      bool accepted=(StringFind(e.notes,"buy_aggression_with_upward_acceptance")>=0 && lastRatio>0.0)||(StringFind(e.notes,"sell_aggression_with_downward_acceptance")>=0 && lastRatio<0.0);
      if(accepted || closeLoc<0.0) e.bias=VEClamp(e.bias*1.08,-1.0,1.0);
   }
   VEAddNote(e,"buyer_maker_flag_taker_side_classification");
   VEAddNote(e,"real_aggtrade_volume_btc="+DoubleToString(totalVolume,4));
   e.quality="verified_exchange_aggtrade_base_volume";
}

// Top-20 Binance L2 notional imbalance; explicitly does not infer spoofing.
void VEAnalyzeOrderFlow(CJAVal &book,CJAVal &quote,VelaEvidence &e)
{
   VEInit(e,"order_flow");
   if(book.type!=jtOBJ){ VEAddNote(e,"exchange_l2_unavailable"); return; }
   double age=VENum(book,"age_seconds",999.0);
   if(age>2.0){ VEAddNote(e,"exchange_l2_stale"); return; }
   CJAVal bids,asks; bids=book["bids"]; asks=book["asks"];
   if(bids.Size()<1 || asks.Size()<1){ VEAddNote(e,"exchange_l2_empty"); return; }
   double bidNotional=0.0,askNotional=0.0;
   // L2 levels are [price, quantity] arrays.
   bidNotional=0.0; askNotional=0.0;
   for(int i=0;i<MathMin(20,bids.Size());i++) bidNotional+=bids[i][0].ToDbl()*bids[i][1].ToDbl();
   for(int i=0;i<MathMin(20,asks.Size());i++) askNotional+=asks[i][0].ToDbl()*asks[i][1].ToDbl();
   double total=bidNotional+askNotional;
   if(total<=0.0){ VEAddNote(e,"exchange_l2_zero_depth"); return; }
   double imbalance=(bidNotional-askNotional)/total;
   e.bias=VEClamp(imbalance*0.9,-1.0,1.0);
   e.confidence=MathMin(0.85,0.30+MathAbs(imbalance)*0.55);
   VEAddNote(e,"binance_top20_l2_notional_imbalance");
   if(imbalance>0.08) VEAddNote(e,"bid_depth_dominant");
   else if(imbalance< -0.08) VEAddNote(e,"ask_depth_dominant");
   else VEAddNote(e,"balanced_top20_depth");
   double spread=VENum(quote,"spread");
   if(spread>25.0) VEAddNote(e,"tickmill_execution_spread_wide");
   else if(spread>0.0) VEAddNote(e,"tickmill_execution_spread_observed");
   VEAddNote(e,"spoofing_not_inferred_from_aggregated_depth");
   e.quality="verified_exchange_l2_top20_notional";
}

struct VEProfileLevel { double price; double buy; double sell; };
void VEProfileBuildValidIndices(CJAVal &fp,int &valid[])
{
   ArrayResize(valid,0);
   for(int i=0;i<fp.Size();i++)
   {
      CJAVal bar; bar=fp[i]; CJAVal levels; levels=bar["levels"];
      if(levels.Size()>0){ int n=ArraySize(valid); ArrayResize(valid,n+1); valid[n]=i; }
   }
}
void VEProfileAggregate(CJAVal &fp,int &valid[],int first,int last,VEProfileLevel &out[],int &count)
{
   ArrayResize(out,0); count=0;
   int validCount=ArraySize(valid); first=MathMax(0,first); last=MathMin(validCount,last);
   for(int k=first;k<last;k++)
   {
      int i=valid[k]; CJAVal bar; bar=fp[i]; CJAVal levels; levels=bar["levels"];
      for(int j=0;j<levels.Size();j++)
      {
         double price=VENum(levels[j],"price"); if(price<=0.0) continue;
         int found=-1; for(int m=0;m<count;m++) if(out[m].price==price){ found=m; break; }
         if(found<0){ found=count++; ArrayResize(out,count); out[found].price=price; out[found].buy=0.0; out[found].sell=0.0; }
         out[found].buy+=VENum(levels[j],"buyVolume"); out[found].sell+=VENum(levels[j],"sellVolume");
      }
   }
   for(int i=0;i<count;i++) for(int j=i+1;j<count;j++) if(out[j].price<out[i].price){ VEProfileLevel t=out[i]; out[i]=out[j]; out[j]=t; }
}
bool VEProfileCalc(VEProfileLevel &levels[],int count,double &poc,double &vah,double &val,double &total)
{
   total=0.0; poc=0.0; vah=0.0; val=0.0; if(count<1) return false;
   int pocIdx=-1; double maxVol=-1.0;
   for(int i=0;i<count;i++){ double v=levels[i].buy+levels[i].sell; if(v>0.0){ total+=v; if(v>maxVol){ maxVol=v; pocIdx=i; } } }
   if(total<=0.0 || pocIdx<0) return false;
   int lo=pocIdx,hi=pocIdx; double covered=maxVol,target=total*0.70;
   while(covered<target && (lo>0 || hi<count-1))
   {
      double below=(lo>0)?levels[lo-1].buy+levels[lo-1].sell:-1.0;
      double above=(hi<count-1)?levels[hi+1].buy+levels[hi+1].sell:-1.0;
      if(above>=below){ hi++; covered+=levels[hi].buy+levels[hi].sell; }
      else { lo--; covered+=levels[lo].buy+levels[lo].sell; }
   }
   poc=levels[pocIdx].price; vah=levels[hi].price; val=levels[lo].price; return true;
}

void VEAnalyzeVolumeProfile(CJAVal &fp,double price,VelaEvidence &e,double &pocOut,double &vahOut,double &valOut)
{
   VEInit(e,"volume_profile"); pocOut=0.0; vahOut=0.0; valOut=0.0;
   int valid[]; VEProfileBuildValidIndices(fp,valid);
   int usable=ArraySize(valid);
   if(usable<5){ VEAddNote(e,"insufficient_real_trade_profile_coverage"); e.quality="unavailable"; return; }
   int start=MathMax(0,usable-48); VEProfileLevel levels[]; int count=0;
   VEProfileAggregate(fp,valid,start,usable,levels,count);
   double total=0.0;
   if(!VEProfileCalc(levels,count,pocOut,vahOut,valOut,total) || price<=0.0){ VEAddNote(e,"profile_incomplete"); return; }
   e.confidence=0.38;
   if(price>vahOut){ e.bias+=0.30; VEAddNote(e,"price_above_value_area"); }
   else if(price<valOut){ e.bias-=0.30; VEAddNote(e,"price_below_value_area"); }
   else { VEAddNote(e,"price_inside_value_area"); e.confidence=0.28; }
   if(MathAbs(price-pocOut)/MathMax(price,1.0)<0.0004){ VEAddNote(e,"price_near_poc"); e.confidence+=0.08; e.bias*=0.5; }
   VEProfileLevel recent[],prior[]; int nr=0,np=0;
   VEProfileAggregate(fp,valid,MathMax(0,usable-12),usable,recent,nr);
   VEProfileAggregate(fp,valid,MathMax(0,usable-24),MathMax(0,usable-12),prior,np);
   double rp=0.0,rvh=0.0,rvl=0.0,rt=0.0,pp=0.0,pvh=0.0,pvl=0.0,pt=0.0;
   bool rok=VEProfileCalc(recent,nr,rp,rvh,rvl,rt),pok=VEProfileCalc(prior,np,pp,pvh,pvl,pt);
   if(rok && pok){ if(rp>pp){ e.bias+=0.18; VEAddNote(e,"poc_migrating_up"); e.confidence+=0.08; } else if(rp<pp){ e.bias-=0.18; VEAddNote(e,"poc_migrating_down"); e.confidence+=0.08; } }
   VEAddNote(e,"profile_levels="+IntegerToString(count));
   VEAddNote(e,"executed_base_volume_btc="+DoubleToString(total,4));
   e.bias=VEClamp(e.bias,-1.0,1.0); e.confidence=VEClamp(e.confidence,0.0,1.0);
   e.quality="verified_exchange_aggtrade_volume_profile";
}
#endif

