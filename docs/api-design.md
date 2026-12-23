# API 設計書

ベースパスは `/api/v1`。入出力は JSON。定義の正本は FastAPI が生成する OpenAPI（`/docs`、`/openapi.json`）で、画面側の型はそこから自動生成する。

## 1. 一覧

| メソッド | パス | 内容 | 成功 |
|---|---|---|---|
| GET | `/api/v1/articles` | 一覧・検索 | 200 |
| GET | `/api/v1/articles/{id}` | 詳細 | 200 |
| GET | `/api/v1/articles/{id}/duplicates` | 同じ内容の他の記事 | 200 |
| POST | `/api/v1/articles` | 作成 | 201 |
| PUT | `/api/v1/articles/{id}` | 更新（全項目） | 200 |
| DELETE | `/api/v1/articles/{id}` | 削除 | 204 |
| GET | `/api/v1/categories` | カテゴリ一覧 | 200 |
| GET | `/api/v1/authors` | 著者一覧（記事のある著者だけ） | 200 |
| GET | `/health/live` | プロセスの生存 | 200 |
| GET | `/health/ready` | DB 接続とモデル読み込みの完了 | 200 / 503 |

## 2. 一覧・検索 `GET /api/v1/articles`

| パラメータ | 型 | 既定 | 内容 |
|---|---|---|---|
| `q` | string（200 文字まで） | なし | 検索語。空なら一覧 |
| `mode` | `keyword` \| `semantic` | `keyword` | `q` があるときだけ使う |
| `category` | string | なし | カテゴリ名 |
| `author` | string | なし | 著者名 |
| `page` | int ≥ 1 | 1 | |
| `per_page` | int 1〜100 | 20 | |

| 場合 | 並び順 | 同一内容 | `total` |
|---|---|---|---|
| `q` なし | 公開日の新しい順 | まとめない（全件管理できる） | 条件に合う記事数 |
| `keyword` | タイトル一致を先、次に新しい順 | まとめる | まとめた後の件数 |
| `semantic` | 類似度の高い順 | まとめる | 最大 50 |

- `keyword` は空白区切りの AND。各語をタイトルまたは本文に部分一致（大文字小文字を区別しない）。`%` と `_` は文字として扱う。
- `semantic` は質問に `query: `、記事に `passage: ` を付けて埋め込む（multilingual-e5 の指定）。
- `score` は並びの確認用。モデルの値は高めに偏るため、画面では一致率のように表示しない。

```json
{
  "items": [
    {
      "id": 1,
      "title": "Implementing PostgreSQL: Database schema design and query optimization",
      "excerpt": "In this article, we will focus on implementing PostgreSQL. ...",
      "author": "Ito",
      "category": "Backend",
      "published_at": "2025-09-19T22:00:00+09:00",
      "duplicate_count": 2,
      "score": 0.87
    }
  ],
  "page": 1,
  "per_page": 20,
  "total": 50
}
```

`duplicate_count` は同じ内容の他の記事数。`score` は `semantic` 以外では `null`。

## 3. 詳細

`GET /api/v1/articles/{id}` は一覧の項目の `excerpt`・`score` の代わりに `content`、`created_at`、`updated_at` を返す。

`GET /api/v1/articles/{id}/duplicates` は `{ "items": [ {id, title, author, category, published_at} ] }` を新しい順に返す。

## 4. 作成・更新

```json
{
  "title": "Designing FastAPI: ...",
  "content": "...",
  "author": "Ito",
  "category": "Backend",
  "published_at": "2026-12-22T10:00:00+09:00"
}
```

| 項目 | 規則 |
|---|---|
| `title` | 必須、前後の空白を除いて 1〜200 文字 |
| `content` | 必須、1〜20,000 文字 |
| `author` | 必須、1〜100 文字。未登録なら追加する |
| `category` | 必須、登録済みの名前 |
| `published_at` | 作成では省略可（現在時刻）、更新では必須。タイムゾーン付き |

応答は詳細と同じ形。保存が返った時点で検索に反映されている（埋め込みは同じリクエスト内で計算する）。

## 5. エラー

```json
{
  "error": {
    "code": "validation_error",
    "message": "入力内容を確認してください。",
    "fields": [{ "name": "title", "message": "1〜200 文字で入力してください。" }]
  }
}
```

| 状態 | code | 場面 |
|---|---|---|
| 404 | `not_found` | 記事がない |
| 422 | `validation_error` | 入力・パラメータの不正、未登録のカテゴリ |
| 503 | `unavailable` | DB やモデルが使えない |
| 500 | `internal_error` | 想定外。詳細はログにだけ出し、応答に含めない |

応答には `X-Request-ID` を付け、ログと突き合わせられるようにする。
