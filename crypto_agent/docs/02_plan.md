# フェーズ3: 構築計画(6フェーズ)

AgenKit の6フェーズ(仕様 → アーキテクチャ → 計画 → テストファーストの構築 → レビュー → 出荷)に合わせています。
AgenKit そのものは入れていません(有料・この環境から接続不可)。後で AgenKit を入れる場合は、各フェーズの成果物として下のファイルを渡してください。

| フェーズ | 成果物(パスはすべて `crypto_agent/` から) | 承認ゲート | 状態 |
|---|---|---|---|
| 1 仕様 | `docs/00_spec.md`、`docs/research/2026-11-30_market_regime.md` | `phase1-spec` | 作成済み・未承認 |
| 2 アーキテクチャ | `docs/01_architecture.md` | `phase2-architecture` | 作成済み・未承認 |
| 3 計画 | `docs/02_plan.md`(このファイル) | `phase3-plan` | 作成済み・未承認 |
| 4 構築(テスト先行) | `src/jevtrader/*.py`、`tests/*.py`、`docs/03_tests.md` | `phase4-build`(`src` と `tests` のハッシュ) | 77件のテストが通過・未承認 |
| 5 レビュー | `docs/04_review.md`、`docs/research/2026-11-30_cost_survival.md` | `phase5-review` | 作成済み・未承認 |
| 6 出荷 | `docs/05_ship.md`、`config/risk.toml` | `phase6-ship`(`risk.toml` と `src` のハッシュ。ライブ取引の前提) | 未承認 |
| 毎晩 | `state/reviews/<日付>/`、`config/schemas/candidates.v<N>.json` | `nightly-schema`(書き直し案の自動出荷を事前に許可) | 未承認 |

ゲートの承認:

```
cd crypto_agent
PYTHONPATH=src python3 -m jevtrader gate approve <ゲート名> --operator <名前> --note "<確認した内容>"
PYTHONPATH=src python3 -m jevtrader gate check
```

承認ファイル(`docs/gates/<ゲート名>.approved.json`)には、承認した時点のファイルのハッシュが入ります。
承認後にファイルが変わると、そのゲートは「未承認」に戻ります(ライブ取引は起動しません)。

## ファイル一覧

| パス | 役割 |
|---|---|
| `config/risk.toml` | ハードリスク上限(オペレーターだけが変える) |
| `config/agent.toml` | 動作モード、Jev・BRAIN の設定、しきい値、コスト |
| `config/schemas/candidates.v1.json` | 6つの候補と、Jev への5つの質問のひな形 |
| `config/schemas/ACTIVE` | 出荷済みスキーマの指し先(夜間の出荷で作られる) |
| `src/jevtrader/types.py` | 列挙型とデータ型 |
| `src/jevtrader/config.py` | 設定の読み込みと、コードの上限・下限 |
| `src/jevtrader/state_engine.py` | 状態エンジン(R1, R2) |
| `src/jevtrader/candidates.py` | 候補の方向ルール、無効化、イベントの近さ |
| `src/jevtrader/jev_schema.py` | 質問のコンパイルと答えの検証(R3) |
| `src/jevtrader/jev_client.py` | TypeSafe の HTTP クライアント、テスト用の偽物 |
| `src/jevtrader/calibration.py` | 較正マップ |
| `src/jevtrader/policy.py` | ゲートとケリー(R4, R5, R7) |
| `src/jevtrader/risk.py` | ハードリスク層とキルスイッチ(R6) |
| `src/jevtrader/broker.py` | ペーパーと ccxt のブローカー |
| `src/jevtrader/brain.py` | Opus 5.5 のエスカレーションと書き直し(R7, R8) |
| `src/jevtrader/fundamentals.py` | DefiLlama からのフラグ |
| `src/jevtrader/feeds.py` | 履歴の再生と、ライブのポーリング |
| `src/jevtrader/loop.py` | 1ローソク足の処理 |
| `src/jevtrader/journal.py` | 追記専用の記録 |
| `src/jevtrader/review.py` | 夜間レビュー(R8) |
| `src/jevtrader/gates.py` | 承認ゲートとスキーマの出荷(R9) |
| `src/jevtrader/backtest.py` | コストの検証 |
| `src/jevtrader/__main__.py` | コマンドライン |
| `research/fetch_binance.py`, `research/regime_stats.py` | 調査の数字の再計算 |
