# 市場調査とセットアップ候補(2026-11-30 00:20 UTC 時点)

## 0. 読み方

- **[一次]** 取引所・オンチェーン集計の生データから、このリポジトリのスクリプトで計算した数字。
- **[二次]** ニュース・集計サイトの記事。出典と日付を付けています。食い違いがあるものは両方書いています。
- **[推定]** 一次データから計算した推定値。計算方法を書いています。
- **[憶測]** 起きるかどうか分からないこと。テーゼの根拠にはせず、Jev に渡す時も「未確認」として渡します。
- **未取得** は、今回の環境で取れなかったデータです。数字を作らずに空けています。

### データの出所と時点

| データ | 出所 | 時点 |
|---|---|---|
| BTC・ETH・SOL 日足(現物) | Binance 公開アーカイブ `data.binance.vision/data/spot/.../klines/*/1d` | 2026-11-28 の終値まで |
| 先物日足・出来高 | `data.binance.vision/data/futures/um/.../klines/*/1d` | 2026-11-28 まで |
| ファンディング | `.../futures/um/monthly/fundingRate` | 2026-10-31 16:00 UTC まで(11月分は未公開) |
| 11月のプレミアム | `.../futures/um/daily/premiumIndexKlines/*/1d` | 2026-11-01〜11-28 |
| 建玉(OI) | `.../futures/um/daily/metrics` | 2026-11-28 まで(Binance のみ) |
| 時価総額・ドミナンス | CoinGecko `/api/v3/global`, `/coins/markets` | 2026-11-30 00:12 / 00:19 UTC |
| 手数料・保有者収益 | DefiLlama `/overview/fees`(`dataType=dailyHoldersRevenue` も) | 直近30日(2026-11-29 まで) |
| ステーブルコイン | DefiLlama `stablecoins.llama.fi` | 2026-11-29 |

再計算は `crypto_agent/research/fetch_binance.py` と `regime_stats.py` で行えます。

---

## 1. 市場レジームの判定

### 1.1 指標

| 項目 | 値 | 種別 |
|---|---|---|
| BTC 終値(11-28) | 59,373 | [一次] |
| BTC 50日平均 / 200日平均 | 73,880 / 71,765(200日平均は20日前の 73,224 から下向き) | [一次] |
| BTC 7日 / 30日 / 90日 / 365日 | −1.4% / −23.9% / −23.6% / −34.7% | [一次] |
| BTC 高値(2024年以降) | 126,200(2025-10-06)、そこから −53.0% | [一次] |
| BTC 先物の11月安値 | 55,126.7(11-21) | [一次] |
| BTC 実現ボラ(30日、年率) | 45% | [一次] |
| ETH 終値 / 高値からの下落 | 1,647 / −66.8%(高値 4,957、2025-08-24) | [一次] |
| ETH 30日 / 実現ボラ | −26.9% / 63% | [一次] |
| ETH/BTC | 0.0277(11-28)。11月の最高は 0.0301(11-04) | [一次] |
| SOL 終値 / 高値からの下落 | 70.53 / −76.2% | [一次] |
| 暗号資産の時価総額合計 | 2.058兆ドル(24時間 −3.16%) | [一次] CoinGecko |
| ドミナンス | BTC 58.67%、ETH 9.84%、USDT 8.43% | [一次] CoinGecko |
| ステーブルコイン合計 | 2,807.5億ドル(11-29)。30日前 2,972.1億(−5.5%)、6月 3,093.3億 | [一次] DefiLlama |
| 主要ステーブル(前月比) | USDT 1,734.8億(−3.8%)、USDC 694.2億(−2.9%)、DAI −22.2%、USDS −52.3%、USD1 −35.3%、PYUSD −24.8%、USDe 49.2億(+8.5%) | [一次] DefiLlama |
| ファンディング(10月、年率換算) | BTC 30日平均 +4.7%、ETH +3.2%、SOL +4.4% | [一次] |
| ファンディング(11月) | ほぼゼロ〜わずかにマイナス。BTC のプレミアム指数の11月平均は −0.0453%/8h、直近7日 −0.0525%。Binance の式 `F = P + clamp(0.01% − P, ±0.05%)` に入れると +0.005%〜−0.003%/8h | [推定] |
| 建玉(Binance、USD) | BTC 59.0億(30日 −19.8%、90日 −28.5%)、ETH 39.7億(−24.1%)、SOL 5.4億(−39.8%) | [一次] |
| 現物 BTC ETF の11月の資金流出 | −53.9億〜−57.8億ドル(集計元で違う)。IBIT が約84% | [二次] [KuCoin](https://www.kucoin.com/news/flash/u-s-spot-bitcoin-etfs-record-5-39-billion-outflows-in-november-2026), [NFT Evening](https://nftevening.com/us-bitcoin-etf-outflows-reach-record-5-78b-november-ibit/), [Cointelegraph](https://cointelegraph.com/markets/bitcoin-etfs-third-largest-weekly-outflows-1-8-billion) |
| ETF 平均取得価格との差 | BTC は ETF 入金の平均取得価格より約25%下 | [二次] Bitfinex(Investing.com 経由、[記事](https://ph.investing.com/news/cryptocurrency-news/bitcoin-price-today-falls-below-60k-as-whales-buy-dip-etf-outflows-mount-2724326)) |
| ETH ETF の11月の資金流出 | 約 −13億ドル | [二次] [Investing.com](https://www.investing.com/analysis/ethereum-trails-bitcoin-as-ethbtc-breaks-below-a-key-longterm-level-200692474)(1本のみ) |
| FOMC(12月8〜9日、発表は9日) | 0.25%の**利上げ**(3.75〜4.00% → 4.00〜4.25%)が94〜99%織り込み済み。10月のコア PCE は 3.3%(予想 3.2%) | [二次] [Motley Fool 11-29](https://www.fool.com/investing/2026/11/29/federal-reserve-guarantee-hike-rates-december-good-news-for-investors/), [CryptoBriefing](https://cryptobriefing.com/polymarket-december-fed-hike-odds-95/), [The National 11-29](https://thenationalnews.com/business/economy/2026/11/29/us-fed-enters-quiet-period-as-policymakers-see-inflation-broadening) |
| 米雇用統計 | 12-04 | [二次] OKX のメモ([リンク](https://www.okx.com/en-us/orbit/insight/94002986546912)) |

### 1.2 ナラティブのローテーション(手数料の前月比、DefiLlama [一次])

| 分野 | 例 | 30日の手数料 | 前の30日との比較 |
|---|---|---|---|
| オンチェーンの先物取引所 | Hyperliquid | 1億164万ドル | **+21.3%** |
| | Lighter / Aster | 736万 / 489万 | +21.9% / +19.5% |
| ミームコイン発行 | pump.fun | 1億96万 | −41.6% |
| L1 | Solana / Ethereum | 1,257万 / 1,358万 | −46.1% / −26.7% |
| ステーブル発行・融資 | Sky / Ethena | 2,714万 / 1,969万 | −4.6% / −4.6% |

手数料が増えているのは、オンチェーンの先物取引所だけです。下げ相場で先物の売買が増えている、という形です。
発行系(ミーム)と L1 の手数料は大きく減っています。ステーブル発行体は、発行残高そのものが減っています(USDS −52%)。

### 1.3 判定

**レジーム: `trending`(下向き)。値動きが大きくなる局面(`high_vol`)が混ざる。`crisis` ではない。**

- 下向きのトレンド: BTC・ETH は50日・200日平均の大きく下にあり、200日平均自体が下を向いている [一次]。
- 流動性は縮小中: ステーブルコイン合計が30日で −5.5% [一次]。週足は7週連続の下げで、8週目も濃厚という記事あり [二次] [cryptoticker](https://cryptoticker.io/en/bitcoin-price-59500-eighth-losing-week-weekly-close)。ETF も記録的な流出 [二次]。
- ポジションの整理は進んでいるが、投げ売りまでは出ていない: 建玉は −20〜−40% で整理が進んだ。一方、ファンディングはゼロ前後で、マイナスが続くほどの総悲観ではない [一次][推定]。
- マクロは逆風: 利上げの再開がほぼ確定 [二次]。織り込み済みなので、発表そのものより、その後の見通し(ドット・記者会見)の方が値動きの材料になる [憶測]。
- `crisis` の条件(コード側で定義、`src/jevtrader/state_engine.py` の `crisis_flags`): BTC の24時間の下落が −15% 以下、主要ステーブルのペッグ外れが 2% 超、使っている取引所の停止。11-28 までのデータでは、どれも起きていません [一次]。

---

## 2. 最終候補(6つ)

各候補のスキーマは `config/schemas/candidates.v1.json`、Jev に送るリクエストは `python -m jevtrader compile` で出力できます(4節)。
「無効化」の条件は、すべてコードが計算します。Jev には判定させません(TypeSafe の資料が、数字や日付の比較を Jev にさせないよう勧めているため [一次] [Model jaggedness](https://docs.typesafe.ai/model-jaggedness.md))。

### F1. BTC — 利上げ発表をはさむ、両方向のセットアップ

| | |
|---|---|
| 銘柄 | BTCUSDT 無期限先物(30日平均の出来高 132億ドル/日 [一次]) |
| 方針 | 方向は決めない。トレンド継続の売りと、投げ売り後の買い戻しの両方をスコアリングする |
| テーゼ | 利上げは94〜99%織り込み済み [二次]。建玉は −20%、ETF 保有者は平均で約25%の含み損 [二次]。織り込み済みのイベントを通過すると、整理済みのポジションで反発が起きやすい [憶測]。一方、トレンドは明確に下向きで、ETF 保有者の損失確定売りが上値を抑える |
| 確定しているカタリスト | 12-04 雇用統計、12-09 FOMC 発表 [二次] |
| 憶測のカタリスト | MSCI がデジタル資産を持つ企業(Strategy など)を指数から外すかどうか。資料が食い違っていて未確定 [二次] [The Block 10-15](https://www.theblock.co/news/business/2026-10-15-msci-rules-could-exclude-strategy-mstr-from-indexes-418729), [Blofin](https://blofin.com/en/academy/education/mstr/mstr-msci-exclusion) |
| 供給・アンロック | 流通 2,012万 BTC / 上限 2,100万(96%) [一次] |
| 価値の帰属 | 該当なし(手数料はマイナーへ) |
| 反対側の論拠(買いに対して) | ETF の流出は月を追うごとに大きくなっている。2026年は ETF が通年で流出超になる初めての年になりそう [二次]。利上げの後も「さらに利上げ」の見通しが出れば、もう一段下げる |
| 反対側の論拠(売りに対して) | 大口の押し目買いの報道あり [二次] [Lookonchain](https://www.lookonchain.com/feeds/84402)。建玉は整理済みで、ファンディングもゼロ前後。踏み上げの燃料は少ないが、売りの燃料も少ない |
| 無効化(コード) | 売り方向: 日足終値が50日平均(73,880)を上回る。買い方向: 11月安値 55,126.7 を日足終値で割る |
| 確信度 | 中(方向ではなく、イベント前後に値動きが大きくなる点について) |

### F2. ETH/BTC — 相対的な弱さ(ETH 売り寄り)

| | |
|---|---|
| 銘柄 | ETHUSDT 無期限先物(82億ドル/日 [一次])。BTC との相対で判断する |
| テーゼ | ETH/BTC は 0.0277 で、11月だけで 0.0301 → 0.0277 [一次]。長期の節目を割ったという分析もあり [二次]。ETH の手数料は30日で −26.7%、バーン(保有者への還元)は30日で340万ドル、年率で約4,100万ドル。時価総額2,027億ドルに対して0.02% [一次][推定]。ETF も流出 [二次] |
| 確定しているカタリスト | Glamsterdam アップグレードのテストネット(Hoodi)が 12-15 19:12 UTC 予定。ただしクライアントの公開待ち [二次] [Decrypt](https://decrypt.co/384104/ethereum-sets-december-15-date-for-delayed-glamsterdam-testnet-upgrade), [CryptoBriefing](https://cryptobriefing.com/ethereum-glamsterdam-hoodi-testnet-december-15/) |
| 憶測のカタリスト | Glamsterdam のメインネットは最短で2027年1月中旬。遅れが続く [二次] [KuCoin](https://www.kucoin.com/news/flash/glamsterdam-ethereum-upgrade-targeted-for-mid-january-2027-at-earliest) |
| 供給 | 流通 1.223億 ETH、上限なし [一次] |
| 価値の帰属 | 弱い。バーンが小さく、手数料の大半は L2 に流れている |
| 反対側の論拠 | ETH/BTC は数年来の安値圏で、売られすぎ。テストネットの成功や ETF への資金流入の再開で、短期間に大きく戻しうる。ショートが偏れば踏み上げになる |
| 無効化(コード) | ETH/BTC の日足終値が 0.0301 を上回る。または BTC のレジームが `crisis`(相関が1に寄って相対取引が意味を失う) |
| 確信度 | 中 |

### F3. HYPE — アンロックと本物の収益

| | |
|---|---|
| 銘柄 | HYPEUSDT 無期限先物(6.47億ドル/日 [一次]) |
| テーゼ | 暗号資産の中で一番大きい、保有者に還元される本物の収益: 30日の保有者収益 7,822万ドル(前月比 +17.4%)、手数料 1億164万ドル(+21.3%) [一次]。年率で約9.5億ドル、時価総額156.9億ドルに対して6.1%、完全希薄化後627億ドルに対して1.5% [推定]。収益の97〜99%を自動で HYPE の買い戻しに回している [二次] |
| 確定しているカタリスト | **12-06 にコア貢献者向けアンロック 9,916,667 HYPE**(Tokenomist [二次] [リンク](https://tokenomist.ai/hyperliquid), [Coin Republic 11-29](https://www.thecoinrepublic.com/2026/11/29/crypto-token-unlocks-750m-in-altcoin-releases-loom-in-december/))。66ドルで約6.5億ドル、流通量の約4.2% [推定]。11-29 に 14,175,778 という別の数字を出しているトラッカーもある [二次] |
| 憶測のカタリスト | 受け取った人が売るかどうか。チームが Flowdesk(マーケットメイカー)に送ったという報道あり [二次] [BigGo](https://finance.biggo.com/news/4cb0fbab-3c66-40dc-ba61-129abd171ffa) |
| 供給 | 流通 2.376億 / 上限10億(24%)、完全希薄化後と時価総額の比 4.0倍 [一次] |
| TVL | ブリッジ 56.9億ドル、Earn 15.2億、HLP 1.5億 [一次] |
| 価値の帰属 | 強い(買い戻し)。ただし完全希薄化後で見ると、まだ高い |
| アンロックと買い戻しの比較 | 買い戻しは1日約261万ドル。アンロックはその約250日分 [推定] |
| 反対側の論拠 | 下げ相場で売買が減れば手数料も減る。Lighter・Aster との競争 [二次] [Blockworks](https://blockworks.co/news/perps-wars-heating-up)。24か月の毎月アンロックが2029年まで続く [二次]。保有者の集中度は**未取得** |
| 方針 | アンロック前(12-06 まで)は新しい買いを止め、売りだけをスコアリングする。アンロック後、アンロック前の安値を割らずに推移したら(=吸収された)、買いを解禁する |
| 無効化(コード) | 買い方向: 日足終値が11月安値 55.80 を割る。売り方向: アンロック後に日足終値が 70 を上回る(吸収済みと見なす。11-29 以降の値動きで見直す) |
| 確信度 | 中〜高(収益は本物。アンロックの影響の大きさは不確か) |

### F4. PUMP — 買い戻しの利回り と 収益の減り方

| | |
|---|---|
| 銘柄 | PUMPUSDT 無期限先物(9,800万ドル/日 [一次]) |
| テーゼ | 保有者収益は年率で時価総額の約22%(30日 1,696万ドル、時価総額9.4億ドル) [一次][推定]。ただし手数料は前月比 −41.6%、保有者収益も −41.0% [一次] |
| 確定しているカタリスト | 純収益の50%を買い戻し・バーン [二次] [Bitcoin.com](https://news.bitcoin.com/pump-fun-burns-370-million-pump-tokens-revenue-buyback/)。11月中旬のアンロック(6.875B PUMP)は通過済み。ただし時期を8月とする記事もあり、食い違っている [二次] |
| 憶測のカタリスト | ミームの売買が戻るかどうか |
| 供給 | 流通 3,518億 / 上限1兆(35%)、完全希薄化後と時価総額の比 2.33倍 [一次] |
| TVL | PumpSwap 2.5億ドル [一次] |
| 価値の帰属 | あり。ただし会社の判断でいつでも止められる、という記述あり [二次] |
| 反対側の論拠 | 手数料が月4割減るペースなら、利回りは数か月で半分以下になる。法的リスク(集団訴訟の報道) [二次] [spaziocrypto](https://en.spaziocrypto.com/crypto-guide/pump-fun-pump-token-how-it-works-revenue-legal-risks/) |
| 方針 | 手数料の減少が止まった(週次で前週比 −10% より良い状態が2週続く。BRAIN が毎晩更新)時だけ、買いを解禁。それまでは、どちらの方向も小さいサイズ |
| 無効化(コード) | 買い方向: 11月安値 0.002182 を日足終値で割る。または週次手数料がさらに −30% |
| 確信度 | 低〜中 |

### F5. SKY — 見かけの利回り(インセンティブで作られた還元)

| | |
|---|---|
| 銘柄 | SKYUSDT 無期限先物(**1,500万ドル/日**で薄い [一次]) |
| テーゼ | 保有者収益は30日で +93.9% に見えるが [一次]、手数料は −4.6% で、増えた分は 11-20〜27 の緊急買い戻し(1日75万 USDS × 7日 = 525万 USDS)によるもの [二次] [HTX](https://www.htx.com/news/sky-token-falls-over-40-in-a-month-sky-urgently-launches-525-34ZmIcVD)。DefiLlama では、保有者への配分後の収益が 11-20 にマイナスになったという報道 [二次] [cryptonews](https://cryptonews.net/news/finance/33786986/)。USDS の発行残高は前月比 −52.3%(31.1億ドル)、DAI −22.2%(37.1億) [一次] |
| 確定しているカタリスト | 緊急買い戻しは 11-27 で終了。準備金で4,000万〜5,000万ドル分の SKY を買う提案(11-24)は**未採択** [二次] [KuCoin](https://www.kucoin.com/news/flash/sky-protocol-proposes-40m-50m-sky-buyback-to-ease-stusds-withdrawal-issues) |
| 供給 | ほぼ全量が流通済み(99%)。アンロックの重しはない [一次] |
| TVL | Sky Lending 30.7億ドル [一次] |
| 価値の帰属 | 形の上ではある。ただし今の還元は収益を上回っていて、続かない |
| 反対側の論拠 | 全量流通済みでアンロックがない。第3四半期は総収益9,929万ドル、純収益3,719万ドル(6四半期連続でプラス) [二次] [CoinMarketCap](https://coinmarketcap.com/cmc-ai/sky/latest-updates/)。追加の買い戻しが採択されれば、急な踏み上げになる |
| 方針 | 売りだけ。サイズは他の候補の1/4、さらに出来高の0.1%以内(流動性の上限、コードで固定) |
| 無効化(コード) | USDS と DAI の合計残高の減少が止まる(BRAIN が毎晩更新)。または追加の買い戻しの採択(オペレーターが手で設定) |
| 確信度 | 中(テーゼ)。ただし執行は難しい(薄い) |

### F6. ENA — 眠っている価値還元のオプション

| | |
|---|---|
| 銘柄 | ENAUSDT 無期限先物(1.84億ドル/日 [一次]) |
| テーゼ | 手数料をトークンに回す仕組み(フィースイッチ)は2026-09 の投票で承認済み。ただし USDe の残高がしきい値に届くまで動かない [二次] [Blockworks](https://blockworks.co/news/ethena-foundation-prepares-ena-fee-switch), [The Defiant](https://thedefiant.io/ethena-foundation-seeks-to-activate-fee-switch)。DefiLlama 上の保有者収益は 0 [一次]。USDe の残高は 49.2億ドルで、前月比 +8.5%(他のステーブルが減る中で増えている) [一次] |
| しきい値 | 60億ドル(DefiLlama の記載)と75億ドル(KuCoin)で食い違い [二次] [KuCoin](https://www.kucoin.com/news/flash/ethena-fee-switch-ena-buyback-to-start-when-usde-circulating-supply-hits-7-5-billion) |
| 確定しているカタリスト | 12-01 のアンロック(約2,790万ドル、時価総額の約2%) [二次] [Coin Republic](https://www.thecoinrepublic.com/2026/11/29/crypto-token-unlocks-750m-in-altcoin-releases-loom-in-december/) |
| 憶測のカタリスト | USDe がしきい値を超えて、フィースイッチが動くこと |
| 供給 | 流通 135億 / 上限150億(90%) [一次] |
| TVL | USDe 49.3億ドル [一次] |
| 価値の帰属 | 今はない |
| 反対側の論拠 | 利上げで国債の利回りが上がり、ファンディングはゼロ前後。sUSDe の利回りが国債に負ければ、USDe はまた減るはず。今回の +8.5% の理由は分からない |
| 方針 | 取引しない(スコアリングだけ)。USDe が60億ドルを超えたら、BRAIN が買いを解禁する |
| 無効化(コード) | USDe の残高が45億ドルを下回る |
| 確信度 | 低 |

### 外した候補

| 候補 | 外した理由 |
|---|---|
| AERO・ORE | 保有者利回りが100%超に見えるが、ロック分(veAERO など)が流通量に入っていないためで、時価総額が実態より小さく出ている。数字が信用できない |
| GMX | 保有者利回り34.5%、30日 +8.6% と強い。ただし時価総額9,000万ドルで、このシステムの注文サイズでは滑りでエッジが消える |
| WLFI | 30日で −69%。政治的なリスクと保有の集中が大きく、収益の中身を確認できない |
| SOL | 手数料が前月比 −46%。テーゼを作れるほどの乖離が見つからない |
| LIT・ASTER | 出来高に対する建玉の比率が高く、インセンティブで作られた出来高だという指摘がある [二次](未検証) |

---

## 3. 取れなかったデータ

- **保有者の集中度**(上位10アドレスの保有比率など): オンチェーンの探索 API を使えなかったため未取得です。HYPE は Hyperliquid の API、PUMP・SKY・ENA は各チェーンのエクスプローラーで取れます。
- **アクティブユーザー数**: DefiLlama の該当 API が今回の範囲外でした。未取得です。
- **11月のファンディングの実績値**: 月次ファイルが未公開のため、プレミアム指数から推定しました。
- **板の最良気配(スプレッド)の履歴**: Binance のアーカイブに `bookTicker` がありません。バックテストでは、スプレッドを仮定値(と明記)にしています。

---

## 4. Jev スキーマ

`config/schemas/candidates.v1.json` が、6つの候補の元データです。`src/jevtrader/jev_schema.py` がこれを Jev のリクエストに変換します。
1回のリクエストに、全候補 × 5問(`regime`, `direction`, `toxic_flow`, `setup_quality`, `risk_state`)をまとめて送ります。
各質問は `state.<銘柄>` だけを見るように書いてあります(TypeSafe の資料が、関係ない状態が多いと精度が落ちると書いているため)。

コンパイル済みの例は `docs/research/compiled_request_example.json` にあります。
