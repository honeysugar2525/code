//+------------------------------------------------------------------+
//|                                               GoldOshiModori.mq5 |
//|   金(XAUUSD)専用・ポジションは1つだけ                                |
//|   上昇トレンド: その日に下げたら夜に買い、翌朝に決済(押し目買い)          |
//|   下落トレンド: その日に上げたら夕方に売り、夜に買い戻す(戻り売り)        |
//+------------------------------------------------------------------+
#property copyright "GoldOshiModori"
#property version   "1.10"
#property description "金専用・ポジション1つ。日足が150日線より上なら、23:52に当日がATRの0.5倍以上下げていて、直前60分も下げていれば買い、翌04:01に決済。"
#property description "150日線より下(50日線も150日線の下、150日線からATRの1倍以上下)なら、19:00に当日がATRの0.25倍以上上げていれば売り、23:00に買い戻し。損切りはATRの0.5倍。"
#property description "時刻はサーバー時間(XSはNY時間+7)。既定値は2016〜2026年の金の実データで検証した設定です。"

#include <Trade/Trade.mqh>

enum ENUM_LOT_MODE
  {
   LOT_FIXED     = 0, // 固定ロット
   LOT_PER_MONEY = 1, // 資金○ごとに0.01ロット
   LOT_RISK      = 2  // 損切りで資金の○%
  };

//--- 売買のルール
input group "◎ 売買のルール(時刻はサーバー時間)"
input bool          UseLong        = true;      // 押し目買いを使う(150日線より上の時)
input bool          UseShort       = true;      // 戻り売りを使う(150日線より下の時)
input int           TrendMAPeriod  = 150;       // トレンドを決める日足の移動平均(日数)
input int           ATRPeriod      = 14;        // ATR(日足)の日数
input double        LongDipATR     = 0.5;       // 買い: 前日終値からATRの何倍以上下げていたら買うか
input string        LongEntryTime  = "23:52";   // 買いを入れる時刻(月〜木)
input string        LongExitTime   = "04:01";   // 買いを決済する時刻(翌日)
input int           LongFallMinutes= 60;        // 買い: 入る前の何分間も下げている時だけ買う(0=見ない)
input double        LongFallMaxATR = 0.0;       // 買い: その間の動きがATRの何倍以下なら買うか(0=少しでも上げていたら見送り)
input double        ShortRallyATR  = 0.25;      // 売り: 前日終値からATRの何倍以上上げていたら売るか
input string        ShortEntryTime = "19:00";   // 売りを入れる時刻(月〜金)
input string        ShortExitTime  = "23:00";   // 売りを買い戻す時刻(同じ日)
input bool          ShortNeedFastMA= true;      // 売り: 短い移動平均が150日線より下の時だけ売る
input int           FastMAPeriod   = 50;        // 売りの確認に使う短い移動平均(日数)
input double        ShortBelowATR  = 1.0;       // 売り: 前日終値が150日線よりATRの何倍以上下の時だけ売る(0=見ない)
input double        StopATR        = 0.5;       // 損切り幅(ATRの何倍)
input double        TakeATR        = 0.0;       // 利確幅(ATRの何倍。0=なし、時刻で決済)
input int           EntryWindowMin = 5;         // 入る時刻から何分以内なら入るか(再起動などで遅れた時)

//--- ロット
input group "◎ ロット"
input ENUM_LOT_MODE LotMode        = LOT_PER_MONEY; // ロットの決め方
input double        FixedLot       = 0.01;      // 固定ロットの時のロット
input double        MoneyPer001    = 20000;     // 資金(口座の通貨)いくらごとに0.01ロット(v1.10から2万。v1.00は3万)
input double        RiskPct        = 10.0;      // 損切りになった時に失う資金の割合(%)
input bool          MinLotIfSmall  = true;      // 損切り%で計算したロットが最小未満の時、最小ロットで入る(false=見送り)
input double        MaxLot         = 1.0;       // ロットの上限

//--- 安全装置
input group "◎ 安全装置"
input double        MaxSpreadUSD   = 1.00;      // スプレッドがこれ(ドル)より広い時は入らない
input bool          SkipHolidays   = true;      // 米国の祝日・年末年始・聖金曜日とその前の夜は入らない
input long          MagicNumber    = 20261216;  // マジックナンバー
input int           SlippagePoints = 100;       // 許容する約定のずれ(ポイント)

//--- 表示・通知
input group "◎ 表示・通知"
input bool          ShowPanel      = true;      // 状態をチャート左上に表示
input bool          PushNotify     = true;      // 売買した時にスマホへ通知
input bool          WriteLog       = true;      // 売買の記録をファイルに書く(MQL5/Files)

//--- 内部
CTrade   trade;
int      g_longEntry=-1, g_longExit=-1, g_shortEntry=-1, g_shortExit=-1;   // 0時からの分
string   g_gvPrefix="";
string   g_note="";                 // 最後の判断(パネルに出す)
datetime g_lastPanel=0, g_lastPL=0, g_lastTry=0, g_lastCloseTry=0, g_lastSLTry=0;
double   g_todayPL=0.0, g_monthPL=0.0;
int      g_monthTrades=0;
long     g_flagL=-1, g_flagS=-1;    // テスターでは大域変数の代わりに使う
double   g_reqPrice=0.0;            // 注文を出した時の値(約定のずれを記録する)

//+------------------------------------------------------------------+
//| 小さな部品                                                         |
//+------------------------------------------------------------------+
int ParseHM(string s)
  {
   int p=StringFind(s,":");
   if(p<1)
      return -1;
   int h=(int)StringToInteger(StringSubstr(s,0,p));
   int m=(int)StringToInteger(StringSubstr(s,p+1));
   if(h<0 || h>23 || m<0 || m>59)
      return -1;
   return h*60+m;
  }

datetime DayStart(datetime t) { long v=(long)t; return (datetime)(v-v%86400); }
long     DayNum(datetime t)   { return ((long)t)/86400; }

bool IsGoldSymbol()
  {
   string s=_Symbol;
   StringToUpper(s);
   return (StringFind(s,"XAU")>=0 || StringFind(s,"GOLD")>=0);
  }

datetime MakeDate(int y,int m,int d)
  {
   MqlDateTime t;
   ZeroMemory(t);
   t.year=y; t.mon=m; t.day=d;
   return StructToTime(t);
  }

int DowOf(datetime t)
  {
   MqlDateTime s;
   TimeToStruct(t,s);
   return s.day_of_week;          // 0=日曜
  }

int DaysInMonth(int y,int m)
  {
   if(m==2)
      return ((y%4==0 && y%100!=0) || y%400==0) ? 29 : 28;
   if(m==4 || m==6 || m==9 || m==11)
      return 30;
   return 31;
  }

datetime NthWeekday(int y,int m,int dow,int n)
  {
   int fd=DowOf(MakeDate(y,m,1));
   return MakeDate(y,m,1+((dow-fd+7)%7)+(n-1)*7);
  }

datetime LastWeekday(int y,int m,int dow)
  {
   int last=DaysInMonth(y,m);
   int ld=DowOf(MakeDate(y,m,last));
   return MakeDate(y,m,last-((ld-dow+7)%7));
  }

datetime Observed(datetime d)     // 土曜なら前の金曜、日曜なら次の月曜
  {
   int w=DowOf(d);
   if(w==6)
      return d-86400;
   if(w==0)
      return d+86400;
   return d;
  }

datetime GoodFriday(int y)
  {
   int a=y%19, b=y/100, c=y%100, d=b/4, e=b%4, f=(b+8)/25, g=(b-f+1)/3;
   int h=(19*a+b-d-g+15)%30, i=c/4, k=c%4, l=(32+2*e+2*i-h-k)%7, m=(a+11*h+22*l)/451;
   int mon=(h+l-7*m+114)/31, day=((h+l-7*m+114)%31)+1;
   return MakeDate(y,mon,day)-2*86400;
  }

// 金が終日休みの日(2016〜2026年の実データで確認)
bool IsFullClose(datetime d)
  {
   d=DayStart(d);
   MqlDateTime s;
   TimeToStruct(d,s);
   int y=s.year;
   if(d==MakeDate(y,1,1))
      return true;                                   // 元日
   if(DowOf(MakeDate(y,1,1))==0 && d==MakeDate(y,1,2))
      return true;                                   // 元日が日曜なら翌月曜
   if(d==GoodFriday(y))
      return true;                                   // 聖金曜日
   if(d==MakeDate(y,12,25) || d==Observed(MakeDate(y,12,25)))
      return true;                                   // クリスマス(土日なら前後の平日)
   return false;
  }

// 米国の祝日などで、金がNY時間の昼過ぎ(サーバー20〜21時台)に閉まる日
bool IsEarlyClose(datetime d)
  {
   d=DayStart(d);
   MqlDateTime s;
   TimeToStruct(d,s);
   int y=s.year;
   if(d==NthWeekday(y,1,1,3))
      return true;                                   // キング牧師の日
   if(d==NthWeekday(y,2,1,3))
      return true;                                   // 大統領の日
   if(d==LastWeekday(y,5,1))
      return true;                                   // 戦没者追悼記念日
   if(y>=2022 && d==Observed(MakeDate(y,6,19)))
      return true;                                   // ジューンティーンス
   if(d==Observed(MakeDate(y,7,4)))
      return true;                                   // 独立記念日
   if(d==NthWeekday(y,9,1,1))
      return true;                                   // レイバーデー
   datetime tg=NthWeekday(y,11,4,4);
   if(d==tg || d==tg+86400)
      return true;                                   // 感謝祭とその翌日
   if(s.mon==12 && (s.day==24 || s.day==31))
      return true;                                   // クリスマスイブ・大みそか
   return false;
  }

long GetFlag(string key)
  {
   if(MQLInfoInteger(MQL_TESTER))
      return (key=="L") ? g_flagL : g_flagS;
   string n=g_gvPrefix+key;
   if(!GlobalVariableCheck(n))
      return -1;
   return (long)GlobalVariableGet(n);
  }

void SetFlag(string key,long v)
  {
   if(MQLInfoInteger(MQL_TESTER))
     {
      if(key=="L")
         g_flagL=v;
      else
         g_flagS=v;
      return;
     }
   GlobalVariableSet(g_gvPrefix+key,(double)v);
  }

void Notify(string msg)
  {
   Print(msg);
   if(PushNotify && !MQLInfoInteger(MQL_TESTER))
      SendNotification(StringSubstr(msg,0,250));
  }

void LogLine(string line)
  {
   if(!WriteLog || MQLInfoInteger(MQL_TESTER))
      return;
   string fn="GoldOshiModori_"+IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))+".csv";
   int h=FileOpen(fn,FILE_READ|FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_SHARE_READ|FILE_SHARE_WRITE);
   if(h==INVALID_HANDLE)
      return;
   if(FileSize(h)==0)
      FileWriteString(h,"server_time,event,side,lots,bid,ask,spread,price,slip,sl,profit,note\r\n");
   FileSeek(h,0,SEEK_END);
   FileWriteString(h,line+"\r\n");
   FileClose(h);
  }

string Num(double v,int d) { return DoubleToString(v,d); }

// 市場が動いているか(最後の値が2分以内)
bool MarketLive(datetime now)
  {
   datetime last=(datetime)SymbolInfoInteger(_Symbol,SYMBOL_TIME);
   return (last>0 && now-last<=120);
  }

//+------------------------------------------------------------------+
//| 日足から 前日終値・ATR・移動平均 を出す(検証と同じ計算)               |
//| ATR = 前日までの14日の真の値幅の単純平均。移動平均 = 前日までの終値の単純平均 |
//+------------------------------------------------------------------+
bool DailyStats(datetime now,double &pc,double &atr,double &ma,double &maf,string &why)
  {
   int need=MathMax(MathMax(TrendMAPeriod,FastMAPeriod),ATRPeriod+1)+2;
   MqlRates r[];
   ArraySetAsSeries(r,true);
   int got=CopyRates(_Symbol,PERIOD_D1,0,need,r);
   if(got<need)
     {
      why="日足が足りません("+IntegerToString(got)+"/"+IntegerToString(need)+"本)。少し待つと読み込まれます";
      return false;
     }
   if(DayStart(r[0].time)!=DayStart(now))
     {
      why="今日の日足がまだありません(市場が閉まっています)";
      return false;
     }
   pc=r[1].close;
   double s=0.0;
   for(int i=1;i<=TrendMAPeriod;i++)
      s+=r[i].close;
   ma=s/TrendMAPeriod;
   s=0.0;
   for(int i=1;i<=FastMAPeriod;i++)
      s+=r[i].close;
   maf=s/FastMAPeriod;
   double a=0.0;
   for(int i=1;i<=ATRPeriod;i++)
     {
      double prevc=r[i+1].close;
      a+=MathMax(r[i].high,prevc)-MathMin(r[i].low,prevc);
     }
   atr=a/ATRPeriod;
   if(pc<=0.0 || atr<=0.0 || ma<=0.0 || maf<=0.0)
     {
      why="日足の値が読めません";
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
//| minutes 分前の値。検証と同じく、その分(秒は切り捨て)以降で最初の1分足の始値 |
//+------------------------------------------------------------------+
bool PriceMinutesAgo(datetime now,int minutes,double &p)
  {
   datetime t0=(datetime)(((long)now/60)*60-(long)minutes*60);
   MqlRates r[];
   ArraySetAsSeries(r,false);
   int got=CopyRates(_Symbol,PERIOD_M1,t0,now,r);
   if(got<=0 || r[0].time-t0>600)
      return false;
   p=r[0].open;
   return (p>0.0);
  }

//+------------------------------------------------------------------+
//| ポジション                                                         |
//+------------------------------------------------------------------+
bool FindPosition(ulong &ticket,long &type,datetime &opent,double &vol,double &openp,double &sl)
  {
   for(int i=PositionsTotal()-1;i>=0;i--)
     {
      ulong t=PositionGetTicket(i);
      if(t==0)
         continue;
      if(PositionGetString(POSITION_SYMBOL)!=_Symbol)
         continue;
      if(PositionGetInteger(POSITION_MAGIC)!=MagicNumber)
         continue;
      ticket=t;
      type=PositionGetInteger(POSITION_TYPE);
      opent=(datetime)PositionGetInteger(POSITION_TIME);
      vol=PositionGetDouble(POSITION_VOLUME);
      openp=PositionGetDouble(POSITION_PRICE_OPEN);
      sl=PositionGetDouble(POSITION_SL);
      return true;
     }
   return false;
  }

// 決済する時刻。買いは入った翌日の LongExitTime、売りは同じ日の ShortExitTime
datetime PlannedExit(long type,datetime opent)
  {
   datetime d0=DayStart(opent);
   int om=(int)((opent-d0)/60);
   int ex=(type==POSITION_TYPE_BUY) ? g_longExit : g_shortExit;
   datetime base=(om>=ex) ? d0+86400 : d0;
   return base+ex*60;
  }

//+------------------------------------------------------------------+
//| ロット                                                             |
//+------------------------------------------------------------------+
double NormalizeLot(double lots)
  {
   double mx=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MAX);
   double st=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);
   if(st<=0.0)
      st=0.01;
   lots=MathFloor(lots/st+1e-9)*st;
   if(MaxLot>0.0)
      lots=MathMin(lots,MaxLot);
   if(mx>0.0)
      lots=MathMin(lots,mx);
   return NormalizeDouble(lots,2);
  }

double CalcLot(ENUM_ORDER_TYPE ot,double price,double sl,string &note)
  {
   double mn=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN);
   double st=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);
   if(st<=0.0)
      st=0.01;
   double eq=AccountInfoDouble(ACCOUNT_EQUITY);
   double lots=mn;
   if(LotMode==LOT_FIXED)
      lots=FixedLot;
   else
      if(LotMode==LOT_PER_MONEY)
         lots=MathFloor(eq/MoneyPer001+1e-9)*0.01;
      else
        {
         double pr=0.0;
         if(!OrderCalcProfit(ot,_Symbol,1.0,price,sl,pr) || pr>=0.0)
           {
            note="損切りの時の損失を計算できません";
            return 0.0;
           }
         lots=eq*RiskPct/100.0/MathAbs(pr);
        }
   double n=NormalizeLot(lots);
   if(n<mn)
     {
      if(LotMode==LOT_RISK && !MinLotIfSmall)
        {
         note="計算したロットが最小ロットに届かないので見送り";
         return 0.0;
        }
      n=mn;
     }
   // 証拠金が足りなければ下げる
   double m=0.0, fm=AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   if(OrderCalcMargin(ot,_Symbol,n,price,m) && m>0.0)
     {
      while(n>mn && m>fm*0.9)
        {
         n=NormalizeLot(n-st);
         if(!OrderCalcMargin(ot,_Symbol,n,price,m))
            break;
        }
      if(m>fm)
        {
         note="証拠金が足りないので見送り";
         return 0.0;
        }
     }
   return n;
  }

//+------------------------------------------------------------------+
//| 入る                                                               |
//+------------------------------------------------------------------+
void MarkDone(bool isLong,datetime now) { SetFlag(isLong ? "L" : "S",DayNum(now)); }

void TryEntry(bool isLong,datetime now,double pc,double atr)
  {
   string leg=isLong ? "買い" : "売り";
   if(g_lastTry>0 && now-g_lastTry<10)
      return;                                         // 失敗した時は10秒あけて出し直す
   g_lastTry=now;
   double bid=SymbolInfoDouble(_Symbol,SYMBOL_BID), ask=SymbolInfoDouble(_Symbol,SYMBOL_ASK);
   if(bid<=0.0 || ask<=0.0)
      return;
   double spread=ask-bid;
   if(spread>MaxSpreadUSD)
     {
      g_note=leg+": スプレッドが広いので待っています("+Num(spread,2)+"ドル)";
      return;
     }
   int    digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);
   double tick=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   if(tick<=0.0)
      tick=_Point;
   double minDist=(double)SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL)*_Point;
   double stopDist=StopATR*atr, takeDist=TakeATR*atr;
   double sl=0.0, tp=0.0;
   // 損切り・利確は検証と同じく売値(Bid)の動きで決める。売りの損切りは買値で判定されるのでスプレッド分を足す
   if(isLong)
     {
      sl=bid-stopDist;
      if(bid-sl<minDist)
         sl=bid-minDist;
      if(TakeATR>0.0)
         tp=bid+takeDist;
     }
   else
     {
      sl=ask+stopDist;
      if(sl-ask<minDist)
         sl=ask+minDist;
      if(TakeATR>0.0)
         tp=ask-takeDist;
     }
   sl=NormalizeDouble(MathRound(sl/tick)*tick,digits);
   if(tp>0.0)
      tp=NormalizeDouble(MathRound(tp/tick)*tick,digits);
   ENUM_ORDER_TYPE ot=isLong ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   string note="";
   double lot=CalcLot(ot,isLong ? ask : bid,sl,note);
   if(lot<=0.0)
     {
      MarkDone(isLong,now);
      g_note=leg+": "+note;
      Notify("GoldOshiModori "+leg+"の合図が出ましたが見送りました: "+note);
      return;
     }
   string cmt=isLong ? "GOM L" : "GOM S";
   g_reqPrice=isLong ? ask : bid;
   bool ok=isLong ? trade.Buy(lot,_Symbol,0.0,sl,tp,cmt) : trade.Sell(lot,_Symbol,0.0,sl,tp,cmt);
   uint rc=trade.ResultRetcode();
   if(!ok || (rc!=TRADE_RETCODE_DONE && rc!=TRADE_RETCODE_DONE_PARTIAL && rc!=TRADE_RETCODE_PLACED))
     {
      if(rc==TRADE_RETCODE_INVALID_STOPS)
        {
         // 損切りを付けて出せない口座: 先に入ってから付ける(ManagePositionで付け直す)
         ok=isLong ? trade.Buy(lot,_Symbol,0.0,0.0,0.0,cmt) : trade.Sell(lot,_Symbol,0.0,0.0,0.0,cmt);
         rc=trade.ResultRetcode();
        }
      if(!ok || (rc!=TRADE_RETCODE_DONE && rc!=TRADE_RETCODE_DONE_PARTIAL && rc!=TRADE_RETCODE_PLACED))
        {
         g_note=leg+": 注文が通りませんでした(コード "+IntegerToString((int)rc)+")。入る時間内なら出し直します";
         Print("GoldOshiModori: ",g_note," ",trade.ResultRetcodeDescription());
         return;
        }
     }
   MarkDone(isLong,now);
   double fill=trade.ResultPrice();
   double slip=isLong ? fill-g_reqPrice : g_reqPrice-fill;     // プラス=不利にずれた
   string cur=AccountInfoString(ACCOUNT_CURRENCY);
   double loss=0.0;
   OrderCalcProfit(ot,_Symbol,lot,fill>0.0 ? fill : g_reqPrice,sl,loss);
   g_note=leg+" "+Num(lot,2)+"ロット @"+Num(fill,digits)+" 損切り "+Num(sl,digits);
   Notify("GoldOshiModori "+leg+" "+Num(lot,2)+"ロット @"+Num(fill,digits)+"(前日比 "+StringFormat("%+.2f",(bid-pc)/atr)+
          "ATR) 損切り "+Num(sl,digits)+"(約"+Num(loss,0)+cur+") 決済予定 "+(isLong ? "翌"+LongExitTime : ShortExitTime));
   LogLine(TimeToString(now,TIME_DATE|TIME_SECONDS)+",entry,"+(isLong ? "buy" : "sell")+","+Num(lot,2)+","+Num(bid,digits)+","+Num(ask,digits)+","+
           Num(spread,digits)+","+Num(fill,digits)+","+Num(slip,digits)+","+Num(sl,digits)+",,move_atr="+StringFormat("%.3f",(bid-pc)/atr));
  }

// その日の合図を1回だけ判断する
void CheckLeg(bool isLong,datetime now,MqlDateTime &t)
  {
   string key=isLong ? "L" : "S";
   string leg=isLong ? "買い" : "売り";
   if(GetFlag(key)==DayNum(now))
      return;                                         // 今日はもう判断した
   int entryMin=isLong ? g_longEntry : g_shortEntry;
   int mins=t.hour*60+t.min;
   if(mins<entryMin || mins>=entryMin+EntryWindowMin)
      return;
   if(isLong && (t.day_of_week<1 || t.day_of_week>4))
     {
      MarkDone(isLong,now);
      return;
     }
   if(!isLong && (t.day_of_week<1 || t.day_of_week>5))
     {
      MarkDone(isLong,now);
      return;
     }
   datetime d0=DayStart(now);
   if(SkipHolidays && (IsFullClose(d0) || IsEarlyClose(d0) || (isLong && IsFullClose(d0+86400))))
     {
      MarkDone(isLong,now);
      g_note=leg+": 祝日・年末年始の前後なので休み";
      return;
     }
   if(!MarketLive(now))
     {
      g_note=leg+": 値が動いていないので待っています";
      return;
     }
   if(SymbolInfoInteger(_Symbol,SYMBOL_TRADE_MODE)!=SYMBOL_TRADE_MODE_FULL)
     {
      g_note=leg+": この銘柄は今は取引できません";
      return;
     }
   double pc=0.0, atr=0.0, ma=0.0, maf=0.0;
   string why="";
   if(!DailyStats(now,pc,atr,ma,maf,why))
     {
      g_note=why;
      return;
     }
   double bid=SymbolInfoDouble(_Symbol,SYMBOL_BID);
   double mv=(bid-pc)/atr;
   bool up=(pc>=ma);
   string mvs=StringFormat("%+.2f",mv)+"ATR";
   if(isLong)
     {
      if(!up)
        {
         MarkDone(isLong,now);
         g_note="買い: "+IntegerToString(TrendMAPeriod)+"日線の下なので見送り(今日 "+mvs+")";
         return;
        }
      if(mv>-LongDipATR)
        {
         MarkDone(isLong,now);
         g_note="買い: 今日の下げが足りないので見送り(今日 "+mvs+"、条件 "+StringFormat("%.2f",-LongDipATR)+"ATR以下)";
         return;
        }
      if(LongFallMinutes>0)
        {
         double p0=0.0;
         if(!PriceMinutesAgo(now,LongFallMinutes,p0))
           {
            g_note="買い: "+IntegerToString(LongFallMinutes)+"分前の値が読めないので待っています";
            return;                                   // 入る時間内なら読めるまで待つ
           }
         double fm=(bid-p0)/atr;
         if(fm>LongFallMaxATR)
           {
            MarkDone(isLong,now);
            g_note="買い: 直前"+IntegerToString(LongFallMinutes)+"分で戻しているので見送り(直前 "+StringFormat("%+.2f",fm)+"ATR、条件 "+
                   StringFormat("%+.2f",LongFallMaxATR)+"ATR以下。今日 "+mvs+")";
            return;
           }
        }
     }
   else
     {
      if(up)
        {
         MarkDone(isLong,now);
         g_note="売り: "+IntegerToString(TrendMAPeriod)+"日線の上なので見送り(今日 "+mvs+")";
         return;
        }
      if(ShortNeedFastMA && maf>=ma)
        {
         MarkDone(isLong,now);
         g_note="売り: "+IntegerToString(FastMAPeriod)+"日線が"+IntegerToString(TrendMAPeriod)+"日線より上なので見送り(今日 "+mvs+")";
         return;
        }
      if(ShortBelowATR>0.0 && pc>ma-ShortBelowATR*atr)
        {
         MarkDone(isLong,now);
         g_note="売り: "+IntegerToString(TrendMAPeriod)+"日線に近いので見送り(前日終値が "+StringFormat("%.2f",(ma-pc)/atr)+"ATR下、条件 "+
                StringFormat("%.2f",ShortBelowATR)+"ATR以上下。今日 "+mvs+")";
         return;
        }
      if(mv<ShortRallyATR)
        {
         MarkDone(isLong,now);
         g_note="売り: 今日の上げが足りないので見送り(今日 "+mvs+"、条件 +"+StringFormat("%.2f",ShortRallyATR)+"ATR以上)";
         return;
        }
     }
   TryEntry(isLong,now,pc,atr);
  }

//+------------------------------------------------------------------+
//| 持っているポジションの決済・損切りの付け直し                          |
//+------------------------------------------------------------------+
void ManagePosition(datetime now)
  {
   ulong tk=0;
   long type=0;
   datetime ot=0;
   double vol=0.0, op=0.0, sl=0.0;
   if(!FindPosition(tk,type,ot,vol,op,sl))
      return;
   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);
   // 損切りが付いていなければ付ける(入った時のATRの代わりに今のATRを使う)
   if(sl==0.0 && (g_lastSLTry==0 || now-g_lastSLTry>=10))
     {
      g_lastSLTry=now;
      double pc=0.0, atr=0.0, ma=0.0, maf=0.0;
      string why="";
      if(DailyStats(now,pc,atr,ma,maf,why))
        {
         double tick=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
         if(tick<=0.0)
            tick=_Point;
         double nsl=(type==POSITION_TYPE_BUY) ? op-StopATR*atr : op+StopATR*atr;
         nsl=NormalizeDouble(MathRound(nsl/tick)*tick,digits);
         if(!trade.PositionModify(tk,nsl,0.0))
            Print("GoldOshiModori: 損切りを付けられませんでした ",trade.ResultRetcodeDescription());
        }
     }
   datetime ex=PlannedExit(type,ot);
   if(now<ex)
      return;
   if(g_lastCloseTry>0 && now-g_lastCloseTry<10)
      return;
   g_lastCloseTry=now;
   if(!MarketLive(now))
     {
      g_note="決済の時刻ですが市場が閉まっています。開いたらすぐ決済します";
      return;
     }
   double bid=SymbolInfoDouble(_Symbol,SYMBOL_BID), ask=SymbolInfoDouble(_Symbol,SYMBOL_ASK);
   g_reqPrice=(type==POSITION_TYPE_BUY) ? bid : ask;
   if(!trade.PositionClose(tk,(ulong)SlippagePoints))
     {
      g_note="時間で決済しようとしましたが通りませんでした(コード "+IntegerToString((int)trade.ResultRetcode())+")。出し直します";
      Print("GoldOshiModori: ",g_note," ",trade.ResultRetcodeDescription());
      return;
     }
   double fill=trade.ResultPrice();
   double slip=(type==POSITION_TYPE_BUY) ? g_reqPrice-fill : fill-g_reqPrice;   // プラス=不利にずれた
   LogLine(TimeToString(now,TIME_DATE|TIME_SECONDS)+",exit_time,"+(type==POSITION_TYPE_BUY ? "buy" : "sell")+","+Num(vol,2)+","+
           Num(bid,digits)+","+Num(ask,digits)+","+Num(ask-bid,digits)+","+Num(fill,digits)+","+Num(slip,digits)+","+Num(sl,digits)+",,");
  }

//+------------------------------------------------------------------+
//| 損益(このEAの分だけ)                                                |
//+------------------------------------------------------------------+
void CalcPL(datetime now)
  {
   MqlDateTime t;
   TimeToStruct(now,t);
   datetime d0=DayStart(now), m0=MakeDate(t.year,t.mon,1);
   g_todayPL=0.0; g_monthPL=0.0; g_monthTrades=0;
   if(!HistorySelect(m0,now+86400))
      return;
   int n=HistoryDealsTotal();
   for(int i=0;i<n;i++)
     {
      ulong tk=HistoryDealGetTicket(i);
      if(tk==0)
         continue;
      if(HistoryDealGetInteger(tk,DEAL_MAGIC)!=MagicNumber || HistoryDealGetString(tk,DEAL_SYMBOL)!=_Symbol)
         continue;
      double v=HistoryDealGetDouble(tk,DEAL_PROFIT)+HistoryDealGetDouble(tk,DEAL_SWAP)+HistoryDealGetDouble(tk,DEAL_COMMISSION);
      datetime dt=(datetime)HistoryDealGetInteger(tk,DEAL_TIME);
      g_monthPL+=v;
      if(dt>=d0)
         g_todayPL+=v;
      long e=HistoryDealGetInteger(tk,DEAL_ENTRY);
      if(e==DEAL_ENTRY_OUT || e==DEAL_ENTRY_OUT_BY)
         g_monthTrades++;
     }
  }

//+------------------------------------------------------------------+
//| 表示                                                               |
//+------------------------------------------------------------------+
void DrawPanel(datetime now)
  {
   string cur=AccountInfoString(ACCOUNT_CURRENCY);
   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);
   string s="GoldOshiModori v1.10  "+_Symbol+"  "+cur+"  サーバー "+TimeToString(now,TIME_MINUTES)+"\n";
   double pc=0.0, atr=0.0, ma=0.0, maf=0.0;
   string why="";
   bool okStats=DailyStats(now,pc,atr,ma,maf,why);
   if(okStats)
     {
      double bid=SymbolInfoDouble(_Symbol,SYMBOL_BID);
      bool up=(pc>=ma);
      s+="相場の向き: "+(up ? "上昇" : "下落")+"(前日終値 "+Num(pc,digits)+(up ? " ≧ " : " < ")+IntegerToString(TrendMAPeriod)+"日線 "+Num(ma,digits)+
         "、"+IntegerToString(FastMAPeriod)+"日線 "+Num(maf,digits)+")\n";
      s+="ATR(日足"+IntegerToString(ATRPeriod)+"日): "+Num(atr,2)+"ドル   今日の動き: "+StringFormat("%+.2f",(bid-pc)/atr)+"ATR("+StringFormat("%+.2f",bid-pc)+"ドル)\n";
      string fall=(LongFallMinutes>0 ? "、直前"+IntegerToString(LongFallMinutes)+"分も下げていれば" : "");
      bool shortOk=(!ShortNeedFastMA || maf<ma) && (ShortBelowATR<=0.0 || pc<=ma-ShortBelowATR*atr);
      if(up)
         s+=(UseLong ? "次の合図: 買い "+LongEntryTime+"(月〜木。今日が "+StringFormat("%.2f",-LongDipATR)+"ATR以下で"+fall+")→ 翌"+LongExitTime+"に決済"
                     : "押し目買いはオフです")+"\n";
      else if(!UseShort)
         s+="戻り売りはオフです\n";
      else if(!shortOk)
         s+="次の合図: なし(売りは"+(ShortNeedFastMA ? IntegerToString(FastMAPeriod)+"日線も"+IntegerToString(TrendMAPeriod)+"日線より下で、" : "")+
            (ShortBelowATR>0.0 ? IntegerToString(TrendMAPeriod)+"日線から"+StringFormat("%.2f",ShortBelowATR)+"ATR以上下の時だけ。今は "+StringFormat("%.2f",(ma-pc)/atr)+"ATR下" : "")+")\n";
      else
         s+="次の合図: 売り "+ShortEntryTime+"(月〜金。今日が +"+StringFormat("%.2f",ShortRallyATR)+"ATR以上なら)→ "+ShortExitTime+"に買い戻し\n";
      // 次のロットと、損切りになった時の損失
      ENUM_ORDER_TYPE ot=up ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      double ask=SymbolInfoDouble(_Symbol,SYMBOL_ASK);
      double price=up ? ask : bid;
      double sl=up ? bid-StopATR*atr : ask+StopATR*atr;
      string note="";
      double lot=CalcLot(ot,price,sl,note);
      double loss=0.0;
      if(lot>0.0)
         OrderCalcProfit(ot,_Symbol,lot,price,sl,loss);
      s+="次のロット: "+(lot>0.0 ? Num(lot,2)+"(損切り幅 "+Num(StopATR*atr,2)+"ドル、損切りなら約 "+Num(loss,0)+cur+")" : note)+"\n";
     }
   else
      s+=why+"\n";
   ulong tk=0;
   long type=0;
   datetime ot2=0;
   double vol=0.0, op=0.0, psl=0.0;
   if(FindPosition(tk,type,ot2,vol,op,psl))
     {
      double pr=PositionGetDouble(POSITION_PROFIT)+PositionGetDouble(POSITION_SWAP);
      s+="ポジション: "+(type==POSITION_TYPE_BUY ? "買い " : "売り ")+Num(vol,2)+"ロット @"+Num(op,digits)+"  損切り "+Num(psl,digits)+
         "  含み損益 "+Num(pr,0)+cur+"  決済予定 "+TimeToString(PlannedExit(type,ot2),TIME_DATE|TIME_MINUTES)+"\n";
     }
   else
      s+="ポジション: なし\n";
   s+="損益(このEAの分): 今日 "+Num(g_todayPL,0)+cur+"   今月 "+Num(g_monthPL,0)+cur+"("+IntegerToString(g_monthTrades)+"回)\n";
   if(g_note!="")
      s+="最後の判断: "+g_note+"\n";
   Comment(s);
  }

//+------------------------------------------------------------------+
//| 毎回の処理                                                         |
//+------------------------------------------------------------------+
void Step()
  {
   datetime now=TimeTradeServer();
   if(now<=0)
      now=TimeCurrent();
   MqlDateTime t;
   TimeToStruct(now,t);
   ManagePosition(now);
   ulong tk=0;
   long type=0;
   datetime ot=0;
   double vol=0.0, op=0.0, sl=0.0;
   if(!FindPosition(tk,type,ot,vol,op,sl))
     {
      if(UseShort)
         CheckLeg(false,now,t);
      if(UseLong)
         CheckLeg(true,now,t);
     }
   // テスター(画面なし)では表示と損益の集計を省いて速くする
   bool show=(!MQLInfoInteger(MQL_TESTER) || MQLInfoInteger(MQL_VISUAL_MODE));
   if(show && (g_lastPL==0 || now-g_lastPL>=30))
     {
      CalcPL(now);
      g_lastPL=now;
     }
   if(show && ShowPanel && (g_lastPanel==0 || now-g_lastPanel>=2))
     {
      DrawPanel(now);
      g_lastPanel=now;
     }
  }

//+------------------------------------------------------------------+
int OnInit()
  {
   if(!IsGoldSymbol())
     {
      Alert("GoldOshiModori: 金(XAUUSD / GOLD)専用です。この銘柄(",_Symbol,")では動きません");
      return INIT_FAILED;
     }
   g_longEntry=ParseHM(LongEntryTime);
   g_longExit=ParseHM(LongExitTime);
   g_shortEntry=ParseHM(ShortEntryTime);
   g_shortExit=ParseHM(ShortExitTime);
   if(g_longEntry<0 || g_longExit<0 || g_shortEntry<0 || g_shortExit<0 || g_shortExit==g_shortEntry || g_longExit==g_longEntry)
     {
      Alert("GoldOshiModori: 時刻は 23:52 のように「時:分」で入れてください");
      return INIT_PARAMETERS_INCORRECT;
     }
   if(TrendMAPeriod<2 || FastMAPeriod<2 || ATRPeriod<1 || StopATR<=0.0 || LongDipATR<0.0 || ShortRallyATR<0.0 || TakeATR<0.0 ||
      LongFallMinutes<0 || LongFallMinutes>600 || ShortBelowATR<0.0 ||
      EntryWindowMin<1 || EntryWindowMin>60 || FixedLot<=0.0 || MoneyPer001<=0.0 || RiskPct<=0.0 || MaxSpreadUSD<=0.0)
     {
      Alert("GoldOshiModori: パラメータが不正です。値を見直してください");
      return INIT_PARAMETERS_INCORRECT;
     }
   g_gvPrefix="GOM_"+IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))+"_"+IntegerToString(MagicNumber)+"_";
   trade.SetExpertMagicNumber((ulong)MagicNumber);
   trade.SetDeviationInPoints((ulong)SlippagePoints);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetAsyncMode(false);
   if(!MQLInfoInteger(MQL_TESTER))
      EventSetTimer(1);            // 値が来ない時間でも決済の時刻を見逃さないように
   Step();
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   Comment("");
  }

void OnTick()  { Step(); }
void OnTimer() { Step(); }

// 決済(時間・損切り・手動)をスマホに知らせる
void OnTradeTransaction(const MqlTradeTransaction &trans,const MqlTradeRequest &request,const MqlTradeResult &result)
  {
   if(trans.type!=TRADE_TRANSACTION_DEAL_ADD)
      return;
   if(!HistoryDealSelect(trans.deal))
      return;
   if(HistoryDealGetInteger(trans.deal,DEAL_MAGIC)!=MagicNumber || HistoryDealGetString(trans.deal,DEAL_SYMBOL)!=_Symbol)
      return;
   long entry=HistoryDealGetInteger(trans.deal,DEAL_ENTRY);
   if(entry!=DEAL_ENTRY_OUT && entry!=DEAL_ENTRY_OUT_BY)
      return;
   double pl=HistoryDealGetDouble(trans.deal,DEAL_PROFIT)+HistoryDealGetDouble(trans.deal,DEAL_SWAP)+HistoryDealGetDouble(trans.deal,DEAL_COMMISSION);
   long reason=HistoryDealGetInteger(trans.deal,DEAL_REASON);
   string why="手動などで決済", code="other";
   if(reason==DEAL_REASON_SL)
     { why="損切り"; code="sl"; }
   else
      if(reason==DEAL_REASON_TP)
        { why="利確"; code="tp"; }
      else
         if(reason==DEAL_REASON_EXPERT)
           { why="時間で決済"; code="time"; }
         else
            if(reason==DEAL_REASON_SO)
              { why="ロスカット"; code="stopout"; }
   // 決済の約定が売りなら、持っていたのは買い
   string side=(HistoryDealGetInteger(trans.deal,DEAL_TYPE)==DEAL_TYPE_SELL) ? "買い" : "売り";
   double price=HistoryDealGetDouble(trans.deal,DEAL_PRICE);
   double vol=HistoryDealGetDouble(trans.deal,DEAL_VOLUME);
   string cur=AccountInfoString(ACCOUNT_CURRENCY);
   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);
   g_note=side+"を"+why+" @"+Num(price,digits)+"  損益 "+Num(pl,0)+cur;
   Notify("GoldOshiModori "+side+"を"+why+" "+Num(vol,2)+"ロット @"+Num(price,digits)+"  損益 "+StringFormat("%+.0f",pl)+cur);
   if(reason!=DEAL_REASON_EXPERT)
      LogLine(TimeToString((datetime)HistoryDealGetInteger(trans.deal,DEAL_TIME),TIME_DATE|TIME_SECONDS)+",exit_"+code+","+
              (side=="買い" ? "buy" : "sell")+","+Num(vol,2)+",,,,"+Num(price,digits)+",,,"+Num(pl,0)+",");
   g_lastPL=0;   // パネルの損益をすぐ計算し直す
  }
//+------------------------------------------------------------------+
