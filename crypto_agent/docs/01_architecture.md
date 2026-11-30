# フェーズ2: アーキテクチャ

## 1ローソク足の流れ(`loop.py` の `TradingLoop.step`)

```
取引所(REST で数秒ごと)          feeds.py: CcxtPollingFeed
        │  板・約定(受信時刻つき)
        ▼
StateEngine(銘柄ごと)             state_engine.py   ← 受信順に取り込む。過去に戻る時刻は拒否
        │  ローソク足の境目 T で snapshot(T)
        │  (T より後のデータを取り込み済みなら LookaheadError)
        ▼
口座の更新                         loop.py: AccountTracker(最高値と日初の資産をディスクに保存)
リスク層の更新                     risk.py: 15% でキルスイッチ → 全決済して終了
バリアの確認                       利確 / 損切り / 時間切れ → 縮小専用の注文
BRAIN の判断の受け取り             brain.py: Escalator.poll → 縮小・決済だけ
        │
        ▼
Jev に1回だけ問い合わせ            jev_client.py: POST https://api.typesafe.ai/v1/systemone
  state = {t, BTC:{…}, ETH:{…}, …}   全候補 × 5問 = 30問
        │  失敗・タイムアウト → その足は何もしない
        ▼
型付きの答え                       jev_schema.py: 想定外の値はその候補だけ見送り
        ▼
ポリシー                           policy.py: ゲート → 3通りの結果のケリー × 0.25 × 候補の倍率
        ▼
サイズの切り詰め                   loop.py: 注文・ポジション・総額の上限まで
        ▼
リスク層の確認(毎回)              risk.py: RiskLayer.check → 封印つきの ApprovedOrder
        ▼
ブローカー                         broker.py: 封印を確認してから約定(ペーパー / ccxt)
        ▼
記録                               journal.py: 1日1ファイルの追記専用 JSONL
```

## 誰が何を変えられるか

| もの | 決めるのは | モデルが触れるか |
|---|---|---|
| `config/risk.toml` | オペレーター | いいえ。コードの上限(15% など)より緩い値では起動しない |
| `config/agent.toml` のしきい値 | オペレーター | いいえ。0.80・2・0.25 より緩い値では起動しない |
| `config/schemas/*.json` の質問文・テーゼ | BRAIN が書き直し案を出す | 案だけ。選択肢の名前・数、型は変えられない。出荷はゲートを通す |
| `state/calibration.json` | 夜間レビュー(コード) | いいえ(実績からの計算)。勝ちの確率を下げる方向にしか使わない |
| `state/fundamentals.json` | コード(DefiLlama から決まったルールで) | いいえ |
| `state/operator_flags.json` | オペレーター | いいえ |
| キルスイッチ | リスク層が落とす / オペレーターが上げる | いいえ |

## 失敗したとき

| 起きたこと | 動き |
|---|---|
| Jev がエラー・タイムアウト | その足は新しい取引をしない。既存ポジションのバリアは動く |
| Jev の答えが壊れている | その候補だけ見送り |
| スナップショットが400トークンを超える | その候補を見送り |
| データが5秒以上古い | `stale_data` を立て、新しい取引をしない |
| BRAIN がエラー・拒否・タイムアウト | 「維持」とみなす。その銘柄は、判断が返るまで新しい取引をしない |
| ブローカーのエラーが3回続く | キルスイッチが落ちる |
| 再起動 | 最高値・日初の資産・バリアをディスクから読み直す。バリアのないポジションは決済する |
| `state/KILL` ファイルを置く | 次の確認でキルスイッチが落ち、全決済 |

## BRAIN の呼び出し

- `client.beta.messages.create(model="claude-opus-5-5", thinking={"type": "adaptive"}, output_config={"effort": "high", "format": {"type": "json_schema", ...}}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")`
- 拒否(`stop_reason == "refusal"`)は「維持」として扱います。
- 返ってきた値は `sanitize_verdict` で、維持・縮小・決済と 0〜1 の割合に丸めます。
