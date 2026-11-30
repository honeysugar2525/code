# フェーズ6: 出荷の手順

## 0. 準備

```
cd crypto_agent
pip install -e ".[brain,exchange,dev]"
python3 -m pytest -q
```

鍵はすべて環境変数で渡します。ファイルには書きません。

| 変数 | 用途 | 注意 |
|---|---|---|
| `TYPESAFE_API_KEY` | Jev(console.typesafe.ai で発行) | |
| `ANTHROPIC_API_KEY`(または `ant auth login`) | BRAIN(Opus 5.5) | なくても動く。エスカレーションは記録だけになる |
| `EXCHANGE_API_KEY`, `EXCHANGE_API_SECRET` | ライブ取引だけ | **出金の権限は付けない**。IP を制限する |

## 1. ゲート1〜5を承認する

各ドキュメントを読んでから:

```
export PYTHONPATH=src
python3 -m jevtrader gate approve phase1-spec --operator <名前>
python3 -m jevtrader gate approve phase2-architecture --operator <名前>
python3 -m jevtrader gate approve phase3-plan --operator <名前>
python3 -m jevtrader gate approve phase4-build --operator <名前>
python3 -m jevtrader gate approve phase5-review --operator <名前>
```

## 2. ペーパー取引(最低14日)

```
python3 -m jevtrader flags refresh
python3 -m jevtrader arm --operator <名前> --reason "paper start"
python3 -m jevtrader paper --exchange binanceusdm --equity 100000
```

毎晩(UTC 01:15。前日の最後の判定の結果が、60分後に確定するのを待つ):

```
15 1 * * *  cd /path/to/crypto_agent && PYTHONPATH=src python3 -m jevtrader flags refresh && PYTHONPATH=src python3 -m jevtrader review --ship
```

`--ship` は、書き直し案が古いスキーマよりブライアスコアで 0.005 以上良く、結果の確定した判定が200件以上ある時だけ出荷します。
`nightly-schema` ゲートがない間は、出荷されずに案として `state/reviews/<日付>/` に残ります。
自動で出荷してよいと判断したら、`gate approve nightly-schema` を承認してください。

## 3. ライブに進む条件

すべて満たした時だけ:

1. 結果の確定した判定が2,000件以上。
2. direction のブライアスコアが、過去の頻度で答えた場合より良い(スキルがプラス)状態が、2週続けて出ている。
3. 確率の一番高い帯で、的中率が平均確率から5ポイント以内(自信過剰でない)。
4. ペーパーの損益が、手数料込みでプラス。
5. リスク層の想定外の動き(拒否されるはずの注文が通る等)がゼロ。

## 4. 小さく始める

`config/risk.toml` を締めてから承認します(緩めることはできません):

```
max_position_notional_pct = 5.0
max_gross_notional_pct = 10.0
max_order_notional_pct = 5.0
```

```
# config/agent.toml の mode を "live" にする
python3 -m jevtrader gate approve phase6-ship --operator <名前> --note "canary 5%"
python3 -m jevtrader arm --operator <名前> --reason "canary"
python3 -m jevtrader live --exchange binanceusdm
```

`live` は、`phase6-ship` の承認後に `config/risk.toml` か `src/` が変わっていると起動しません。

## 5. 止める・戻す

| やりたいこと | 方法 |
|---|---|
| すぐ止めて全決済 | `python3 -m jevtrader kill --reason "..."`(または `state/KILL` ファイルを置く) |
| キルスイッチの後に再開 | `state/KILL` を消してから `arm`。ドローダウンの上限で止まった場合は、原因を確認してから `reset-hwm --operator <名前> --reason "..."` も必要 |
| ドローダウン9%で止まった | 新しい取引は止まったまま。原因を確認し、続けるなら `reset-hwm` |
| スキーマを前の版に戻す | `config/schemas/ACTIVE` の中身を前のファイル名に書き換える |
| 状態の確認 | `python3 -m jevtrader status` |
