# TechInsight

技術記事 1,000 件を対象にしたナレッジベースです。記事の登録・編集・削除と、言葉が一致しなくても意味の近い記事を探せる検索ができます。日本語で質問して、英語の記事を引けます。

## 起動

必要なもの: Docker（Compose v2）。API キーは要りません。

```bash
git clone https://github.com/nagasora/star_up_coding_task.git
cd star_up_coding_task
docker compose up --build
```

| 画面・仕様 | URL |
|---|---|
| 画面 | http://localhost:3000 |
| API 仕様（Swagger UI） | http://localhost:8000/docs |

- 初回のビルドでは埋め込みモデル（約 490MB）を取得するため、時間がかかります。
- 起動時にスキーマの移行と CSV の投入が自動で実行されます。投入は初回だけで、再起動しても編集内容は残ります。
- ポートが使用中のときは `API_PORT=8001 WEB_PORT=3001 docker compose up` のように変えられます。設定の一覧は [.env.example](.env.example) です。
- データを最初の状態に戻すには `docker compose down -v` を実行します。

## できること

| 操作 | 内容 |
|---|---|
| 一覧 | 公開日の新しい順。カテゴリと著者で絞り込み |
| 意味で探す | 文章で質問する。近い順に最大 50 件 |
| キーワード | 空白区切りの AND 検索（題名と本文の部分一致） |
| 読む | 一覧から詳細を開く。URL で同じ記事を共有できる |
| 書く・直す・消す | 画面のフォームから。保存した直後から検索に反映される |

提供データは、題名と本文の組が 449 通りです。検索では同じ内容を 1 件にまとめ、「同じ内容の記事 他 N 件」から開けます。一覧では全件を表示します。

## 構成

```mermaid
flowchart LR
    B[ブラウザ] -->|:3000| W[web: Next.js]
    W -->|/api/* を中継| A[api: FastAPI + 埋め込みモデル]
    A --> D[(db: PostgreSQL 17 + pgvector)]
    M[migrate: 移行と初回投入] --> D
```

- Backend: Python 3.12 / FastAPI / SQLAlchemy 2 / Alembic
- Frontend: Next.js 16 / React 19 / TypeScript / TanStack Query
- 埋め込み: [intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small)（384 次元、MIT）を ONNX Runtime で実行。版を固定してイメージに含める

## 開発

### テスト

```bash
docker compose run --rm --build test
```

単体テストに加え、本物の PostgreSQL を使う結合テストと、実際のモデルで日本語の質問の結果を確かめるテストが走ります。結合テストは別のデータベース `techinsight_test` を使うので、登録した記事は消えません。

### 手元で静的検査を実行する

```bash
cd backend && uv sync && uv run ruff check . && uv run mypy app tests && uv run pytest
```

```bash
cd frontend && npm ci && npm run lint && npm run typecheck && npm test
```

### API を変えたとき

画面の型は OpenAPI から生成します。

```bash
cd backend && uv run python -m app.cli.export_openapi > ../frontend/openapi.json
```

```bash
cd frontend && npm run gen:api
```

### 運用コマンド

| 目的 | コマンド |
|---|---|
| モデルを変えた後に埋め込みを作り直す（稼働中に実行できる） | `docker compose exec api python -m app.cli.reembed` |
| 性能測定用の記事を追加する（例: 9,000 件。分類 `Benchmark` と著者 `Load Generator` が増える。元に戻すには `docker compose down -v`） | `docker compose exec api python -m app.cli.generate_load --count 9000` |

## 性能

記事 1 万件（提供の 1,000 件と合成の 9,000 件、本文は 9,449 通り）で、API の応答時間を各 30 回測りました。目標は検索の 95 パーセンタイルが 500ms 未満、一覧が 200ms 未満です。

| 操作 | 該当件数 | 中央値 (ms) | 95% (ms) |
|---|---|---|---|
| 一覧 1 ページ目 | 10,000 | 7 | 11 |
| 一覧 最後のページ | 10,000 | 52 | 56 |
| 一覧 カテゴリで絞り込み | 246 | 14 | 15 |
| 一覧 著者で絞り込み | 127 | 13 | 16 |
| 詳細 | 1 | 2 | 3 |
| キーワード検索（1 語） | 1,531 | 16 | 20 |
| キーワード検索（2 語） | 5 | 7 | 9 |
| キーワード検索（日本語 2 文字、索引が効かない場合） | 0 | 88 | 91 |
| 意味検索 | 50 | 46 | 66 |
| 意味検索（カテゴリと著者で絞り込み） | 29 | 68 | 110 |

測定環境は Apple M5 上の Docker（CPU 10、メモリ約 8GB）で、ほかの作業も動いている状態です。合成記事の本文は短い定型文なので、長い本文では値が変わります。

## ディレクトリ

```
backend/   api → services → repositories → models の順に依存する
frontend/  src/features/articles に記事の画面、src/lib に API クライアント
data/      提供された articles.csv
docs/      要件定義、DB 設計、API 設計、構成、実装の説明
DESIGN.md  画面の方向性と基本値
```

## ドキュメント

- [要件定義](docs/requirements.md)
- [DB 設計書](docs/db-design.md)
- [API 設計書](docs/api-design.md)
- [構成と実装方針](docs/architecture.md)
- [実装の説明と工夫した点](docs/implementation.md)

## 今回の範囲外

認証と権限管理、AI による回答文の生成、画像や Markdown の添付、クラウドへの公開。方針は[実装の説明](docs/implementation.md#今後の拡張)に書いています。
