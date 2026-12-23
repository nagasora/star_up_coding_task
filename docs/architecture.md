# 構成と実装方針

## 1. 全体構成

```mermaid
flowchart LR
    B[ブラウザ] -->|:3000| W[web: Next.js]
    W -->|/api/* を中継| A[api: FastAPI + 埋め込みモデル]
    A --> D[(db: PostgreSQL + pgvector)]
    M[migrate: 移行と初回投入] --> D
```

| サービス | 役割 | 起動条件 |
|---|---|---|
| `db` | PostgreSQL。データは名前付きボリューム | — |
| `migrate` | `alembic upgrade head` と CSV 投入を行って終了（api と同じイメージ） | db が healthy |
| `api` | REST API。`:8000`（API 仕様の確認用） | migrate が成功終了 |
| `web` | 画面。`:3000` | api が healthy |

ブラウザは同じオリジンの `/api/*` だけを呼ぶので、CORS の設定が要らない。DB のポートは外に公開しない。

## 2. 埋め込み

| 項目 | 内容 |
|---|---|
| モデル | `intfloat/multilingual-e5-small`（MIT、384 次元、最大 512 トークン） |
| 版 | `614241f622f53c4eeff9890bdc4f31cfecc418b3` に固定 |
| 実行 | ONNX Runtime + tokenizers（`onnx/model.onnx` 約 470MB）。平均プーリング後に正規化 |
| 取得 | Docker のビルド時にイメージへ含める。起動後は通信しない |

PyTorch を使わないのはイメージを小さくするため。量子化版は CPU の命令セットに依存するため使わない。
`Embedder` インターフェースで分離し、テストでは偽の実装に差し替える。モデルを変えるときは、次元の移行と全件再生成（`python -m app.cli.reembed`）を行う。

## 3. ディレクトリ

```
.
├── compose.yaml
├── .env.example
├── data/articles.csv
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml / uv.lock
│   ├── migrations/            # Alembic
│   ├── app/
│   │   ├── main.py
│   │   ├── core/              # 設定・DB 接続・ログ・例外・入出力スキーマ
│   │   ├── api/               # ルーターとエラー応答
│   │   ├── services/          # 業務ロジック（トランザクション単位）
│   │   ├── repositories/      # SQL
│   │   ├── models/            # ORM
│   │   ├── embedding/         # Embedder と実装
│   │   └── cli/               # seed, reembed, 性能測定用データ生成
│   └── tests/                 # unit / integration
├── frontend/
│   ├── Dockerfile
│   └── src/
│       ├── app/               # ページ
│       ├── features/articles/ # 一覧・検索・詳細・フォーム
│       ├── components/ui/     # 汎用部品
│       └── lib/               # API クライアントと生成した型
└── docs/
```

依存の向きは `api → services → repositories → models`。逆向きの参照はしない。

## 4. 品質の確認

| 対象 | 内容 |
|---|---|
| backend | ruff、mypy（strict）、pytest。単体は偽の Embedder、結合は本物の PostgreSQL |
| frontend | ESLint、`tsc --noEmit`、主要な部品のテスト（Vitest） |
| 型の整合 | OpenAPI から画面の型を生成する |
| 検索 | 日本語を含む代表的な質問で、期待する技術・テーマの記事が上位に出るかを確認 |
| 性能 | 合成した 1 万件で一覧・検索の応答時間を測る |
| 起動 | ボリュームを消した状態から `docker compose up` |

## 5. 実装の順序

| # | 内容 | 完了の確認 |
|---|---|---|
| 1 | Compose、スキーマ移行、CSV 投入、埋め込み | `docker compose up` で 1,000 件と 449 本文が入る |
| 2 | 検索・CRUD API とテスト | テストが通り、日本語の質問で期待する記事が出る |
| 3 | 画面の方向性を決め（`DESIGN.md`）、画面を実装 | 要件の U1〜U6 を画面で通せる |
| 4 | 性能測定、README、提出文書 | 要件の完了条件をすべて満たす |

必須がそろってから、ハイブリッド検索、検索評価の自動化、CI 定義の順に追加する。
