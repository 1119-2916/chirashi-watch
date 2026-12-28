# chirashi-watch

近所のスーパーのチラシを収集し、世間相場と比べて本当に安いかを判定してLINEで通知する、小さな個人用サービス。

- 要件・実装方針・手順・テスト計画は [docs/PLAN.md](docs/PLAN.md) を参照。
- 対象店舗などの設定はリポジトリに含めない。`config.example.json` をコピーして `config.local.json`（gitignore済み）を作り、そこに書く。
- 状態と価格履歴はローカル保存（gitignore済み）。
