# DB 設計書

PostgreSQL 17 + pgvector 1.0.0（イメージ `pgvector/pgvector:1.0.0-pg17`）。拡張は `vector` と `pg_trgm`。
文字コードは UTF-8、ロケールは `en_US.utf8`（`C` ロケールでは pg_trgm が日本語を索引化できない）。

## 1. ER 図

```mermaid
erDiagram
    categories ||--o{ articles : has
    authors ||--o{ articles : writes
    search_documents ||--o{ articles : "shares content"

    categories {
        smallint id PK
        text name UK
    }
    authors {
        bigint id PK
        text name UK
    }
    articles {
        bigint id PK
        text title
        text content
        bigint author_id FK
        smallint category_id FK
        text content_hash FK
        timestamptz published_at
        timestamptz created_at
        timestamptz updated_at
    }
    search_documents {
        text content_hash PK
        vector embedding
        text model_name
        timestamptz created_at
    }
    data_imports {
        text name PK
        text file_sha256
        int row_count
        timestamptz imported_at
    }
```

## 2. テーブル

すべての列は NOT NULL。

| テーブル | 列 | 型 | 制約・補足 |
|---|---|---|---|
| categories | id | smallint identity | PK |
| | name | text | UNIQUE、1〜50 文字 |
| authors | id | bigint identity | PK |
| | name | text | UNIQUE、1〜100 文字 |
| articles | id | bigint identity (by default) | PK。CSV の id を引き継ぐ |
| | title | text | 1〜200 文字 |
| | content | text | 1〜20,000 文字 |
| | author_id | bigint | FK → authors |
| | category_id | smallint | FK → categories |
| | content_hash | text | FK → search_documents。SHA-256(title + "\n" + content) |
| | published_at | timestamptz | CSV の値は日本時間として解釈 |
| | created_at / updated_at | timestamptz | 既定 now() |
| search_documents | content_hash | text | PK |
| | embedding | vector(384) | 正規化済み |
| | model_name | text | 生成に使ったモデルと版 |
| | created_at | timestamptz | 既定 now() |
| data_imports | name | text | PK。初回投入の記録 |
| | file_sha256 / row_count / imported_at | | |

## 3. 索引

| 対象 | 索引 | 用途 |
|---|---|---|
| articles (published_at DESC, id DESC) | B-tree | 一覧の既定の並び |
| articles (category_id, published_at DESC, id DESC) | B-tree | カテゴリ絞り込み |
| articles (author_id, published_at DESC, id DESC) | B-tree | 著者絞り込み |
| articles (content_hash) | B-tree | 同一内容のまとめ、参照件数の確認 |
| articles title / content | GIN `gin_trgm_ops` | キーワードの部分一致（`ILIKE`） |
| search_documents embedding | HNSW `vector_cosine_ops` | 意味検索 |

## 4. 設計の判断

### 埋め込みを記事から分け、内容のハッシュで持つ
提供データは 1,000 件のうちタイトル＋本文が 449 通りしかない。記事ごとにベクトルを持つと、同じ計算を繰り返し、検索の上位が同じ内容で埋まる。内容単位にすると計算は 1 回で、検索結果は自然に重複しない。記事そのもの（著者・日時）は全件残す。

### 整合性
- 作成・更新は 1 トランザクションで `search_documents` の upsert → `articles` の保存を行う。upsert は `ON CONFLICT DO UPDATE` とし、行ロックを取る。
- 更新・削除で参照されなくなった本文は、行を `FOR UPDATE` でロックしてから、参照が 0 件なら削除する。同時実行でも FK 違反にならない。
- 削除は物理削除。

### 意味検索の問い合わせ
コサイン距離（`<=>`）の近い順に本文を最大 50 件取り、各本文から最も新しい記事を代表として返す。カテゴリ・著者の条件は `EXISTS` で距離順の段階に掛ける。条件で候補が減っても件数が欠けないよう、HNSW の反復走査（pgvector 1.0 では既定で有効）を使う。

### 1 万件への備え
- 一覧は索引順に読む。ページ番号方式（OFFSET）は 1 万件では十分速い。件数がさらに増えたらカーソル方式に切り替える。
- 2 文字以下のキーワードは trigram 索引が効かず全走査になる。1 万件では許容し、問題になれば PGroonga などを検討する。
- 長い本文はモデルの上限（512 トークン）で打ち切られる。長文が増えたら `search_documents` に分割番号を加えて分割して埋め込む。

## 5. 移行とデータ投入

1. `alembic upgrade head`
2. `data_imports` に記録がなければ CSV を投入する（全体を 1 トランザクション。不正な行があれば行番号と理由を出して全体を取り消す）
3. 埋め込みは内容の種類ごとに 1 回、まとめて計算する
4. `articles.id` の採番を `max(id)` の次に合わせる

記録があれば何もしないので、再起動で編集内容が戻ったり、削除した記事が復活したりしない。
