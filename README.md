# connection-e2e-python

FastAPIとPostgreSQLを使ったプロジェクト・タスク管理APIです。

## 開発起動

Python 3.11、Docker（Compose対応）が必要です。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
docker compose up -d --wait
export DATABASE_URL=postgresql://connection:connection@127.0.0.1:5433/connection
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- PostgreSQLはサポート中の安定版18.7に固定しています。
- 初回起動で `app/schema.sql` を適用します。今後のスキーマ変更は移行SQLを追加してください。
- API仕様: http://127.0.0.1:8000/docs
- DB接続を含む起動確認: `GET /api/health`
- 開発用DBの停止: `docker compose down`。データを削除する場合のみ `docker compose down -v`。
- 認証は実装していません。ローカル開発・E2E用として使用します。

## API

| メソッド | パス | 動作 |
| --- | --- | --- |
| GET / POST | `/api/projects` | 一覧 / 作成 |
| GET / PUT / DELETE | `/api/projects/{project_id}` | 取得 / 名前・説明の更新 / 削除（タスク・コメントも削除） |
| GET / POST | `/api/projects/{project_id}/tasks` | 一覧 / 作成 |
| GET / PUT / DELETE | `/api/projects/{project_id}/tasks/{task_id}` | 詳細取得 / 全項目更新 / 削除（コメントも削除） |
| GET / POST | `/api/projects/{project_id}/tasks/{task_id}/comments` | コメント一覧 / 作成 |
| DELETE | `/api/projects/{project_id}/tasks/{task_id}/comments/{comment_id}` | コメント削除 |

タスク一覧は `q`、`status=todo/doing/done`、`priority=low/medium/high`、`sort=created/title/priority` に対応します。不正入力は422、存在しないIDは404です。

コメント本文は空白のみを拒否し、最大1000文字です。コメントは作成順で返し、別プロジェクトのタスクを指定したアクセスは404を返します。
既存の開発用DBにも、APIの再起動時に `comments` テーブルとインデックスを追加します。

## E2E

3リポジトリを同じ親ディレクトリに配置して、E2Eリポジトリの共通コマンドを実行します。開発用DBとは別の実行専用DBを自動作成・破棄します。

```bash
cd ../connection-e2e-test
python3 -m venv .venv
source .venv/bin/activate
python scripts/run.py --mode parallel
python scripts/run.py --skip-install --mode parallel --workers 4
# 調査用
python scripts/run.py --skip-install --mode serial
python scripts/run.py --skip-install --mode individual --test tests/test_e2e.py::test_create_task
```

GitHub Actionsは `main` 向けPRの作成・追加push・再オープン・レビュー準備完了時、`main` へのpush、手動実行で共通E2Eワークフローを呼びます。`main` pushの検証は、複数リポジトリの取り込み後の組み合わせの不整合を検出するためです。PRでは、APIは変更をマージ先へ仮に取り込んだコミット（`github.sha`）、UI・E2Eは取得時点の最新 `main` で実行します。共通ワークフローも `@main` を使い、固定SHAの更新は不要です。

手動実行で `api_ref` が空欄なら選択ブランチの実行SHA、`ui_ref` が空欄なら最新 `main` を使います。ブランチ名・タグ・コミットSHAも指定できます。`e2e_ref` でrunnerコードを指定でき、既定は `main` です。共通workflow自体は `@main` のままなので、workflowの変更はE2Eリポジトリの変更ブランチで **Verify shared E2E** を手動実行し、`ui_ref` / `api_ref` に対象SHAを指定して検証します。結果はPRのChecksで確認でき、失敗時は修正をpushすると再実行されます。GitHub側で `main` の必須チェックを `e2e / e2e`（GitHub Actions）に設定し、マージ先の最新状態での成功を管理者にも要求しています。手動実行の詳細と非公開リポジトリの認証設定はUIリポジトリのREADMEを参照してください。

## 自動マージ

リポジトリの自動マージを有効にしています。同じリポジトリ内の非Draft PRは `.github/workflows/auto-merge.yml` が自動マージを設定し、必須E2Eの成功後にマージコミットで `main` へ取り込みます。Draftはレビュー準備完了時に設定します。forkからのPRは自動設定の対象外で、メンテナーが確認して手動でマージまたは自動マージを有効化します。

自動マージのworkflowは `pull_request` を使い、PRのコードをcheckoutせず、GitHub CLIで対象のhead SHAを照合して設定します。書き込み権限を持つこのworkflowは同じリポジトリ内のPRだけで実行します。E2Eは読み取り権限の別workflowで実行します。

## E2Eの並列実行と時間短縮

ローカル・GitHub Actionsとも全150ケースを既定4並列で実行します。手動実行のworkers入力で並列数を変更できます。同じPRへの追加pushでは、以前のE2Eをキャンセルします。
改善内容と準備・後片付けを含む計測結果は [E2E全体時間の改善](https://github.com/mergelog/connection-e2e-test/blob/main/docs/e2e-performance.md) を参照してください。`artifacts/timings.json` とActionsの実行サマリーに段階別の時間を記録します。

実行基盤の調査・失敗ケース再実行・期限・成果物の指定は、[E2E運用手順](https://github.com/mergelog/connection-e2e-test/blob/main/README.md)を参照してください。

## 運用パターン用API

`/api/projects/{project_id}` 配下に次を追加しています。

| メソッド | パス | 動作 |
| --- | --- | --- |
| GET / PUT | `/notes` | 共有メモの取得 / version一致時のみ保存、競合409 |
| POST | `/batch-status` | idsのタスクを一括変更、対象不整合時は全件取り消し |
| POST | `/import-csv` | content文字列のCSVを1〜100件一括取込 |
| GET | `/export-csv` | プロジェクトのタスクをCSVダウンロード |
| POST | `/external-import` | sourceのカタログを外部HTTPから取得し一括取込 |

外部連携は `EXTERNAL_API_URL` を信頼する固定サービスURLに設定します。`GET /catalog?source=...`、`X-Project-ID`ヘッダーを使用し、JSON配列（id, titleおよび任意のタスク項目）を受け取ります。HTTP待機は5秒、最大100KB/100件です。同じsourceはプロジェクト単位で重複登録しません。外部待機中はDBトランザクションを保持せず、保存時だけ直列化します。未設定時は503です。E2EではrunnerがローカルmockのURLを設定します。

`project_notes` と `external_imports` は起動時に追加され、プロジェクト削除で連鎖削除されます。
