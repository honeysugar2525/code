# 承認ゲート

このフォルダの `<ゲート名>.approved.json` が、オペレーターの承認の記録です。
`python3 -m jevtrader gate approve <ゲート名> --operator <名前>` で作られます。手で作らないでください。

ファイルには、承認した時点の成果物のハッシュが入ります。承認後に成果物が変わると、そのゲートは未承認に戻ります。

| ゲート | 対象 | これがないと |
|---|---|---|
| `phase1-spec` | `docs/00_spec.md` | — |
| `phase2-architecture` | `docs/01_architecture.md` | — |
| `phase3-plan` | `docs/02_plan.md` | — |
| `phase4-build` | `src/`, `tests/` | — |
| `phase5-review` | `docs/04_review.md` | — |
| `phase6-ship` | `config/risk.toml`, `src/` | `live` が起動しない |
| `nightly-schema` | `config/risk.toml` | 夜間のスキーマ書き直しが自動で出荷されない(案のまま残る) |
