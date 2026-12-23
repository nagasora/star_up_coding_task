"""記事と共有本文の SQL をまとめる。"""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import exists, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.content import escape_like, keyword_terms
from app.core.schemas import SearchParams
from app.models.tables import Article, Author, Category, DataImport, SearchDocument

JOINS = "JOIN authors au ON au.id = a.author_id JOIN categories ca ON ca.id = a.category_id"
SUMMARY = "a.id, a.title, au.name AS author, ca.name AS category, a.published_at"
EXCERPT = "left(a.content, 160) || CASE WHEN char_length(a.content)>160 THEN '…' ELSE '' END"
DUPLICATE_COUNT = "(SELECT count(*) - 1 FROM articles d WHERE d.content_hash=a.content_hash)"


class ArticleRepository:
    """トランザクションを開始せず、呼出し元のセッションで操作する。"""

    def __init__(self, session: Session) -> None:
        """業務処理が所有するセッションを受け取る。"""
        self.session = session

    def article(self, article_id: int, lock: bool = False) -> Optional[Article]:
        """必要なら更新対象の記事をロックして取得する。"""
        statement = select(Article).where(Article.id == article_id)
        if lock:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def detail(self, article_id: int) -> Optional[Dict[str, Any]]:
        """参照件数を含む詳細を一つの問い合わせで読む。"""
        row = (
            self.session.execute(
                text(
                    f"SELECT {SUMMARY}, a.content, a.created_at, a.updated_at, "
                    f"{DUPLICATE_COUNT} AS duplicate_count FROM articles a {JOINS} WHERE a.id=:id"
                ),
                {"id": article_id},
            )
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None

    def duplicates(self, article: Article) -> List[Dict[str, Any]]:
        """同じ内容の他の記事を公開日の降順で読む。"""
        rows = self.session.execute(
            text(
                f"SELECT {SUMMARY} FROM articles a {JOINS} "
                "WHERE a.content_hash=:hash AND a.id<>:id ORDER BY a.published_at DESC,a.id DESC"
            ),
            {"hash": article.content_hash, "id": article.id},
        ).mappings()
        return [dict(row) for row in rows]

    def names(self, kind: str) -> List[Dict[str, Any]]:
        """定義済みの分類、または記事のある著者を名前順に読む。"""
        model = Category if kind == "categories" else Author
        statement = select(model.id, model.name).order_by(model.name)
        if model is Author:
            # 記事の削除で著者の行を消さないのは、同じ著者への同時投稿と競合させないため
            statement = statement.where(exists().where(Article.author_id == Author.id))
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def category_id(self, name: str) -> Optional[int]:
        """既存分類の識別子を探す。"""
        return self.session.scalar(select(Category.id).where(Category.name == name))

    def register_name(self, name: str, category: bool = False) -> int:
        """辞書の一意制約で同時登録を調停する。"""
        model = Category if category else Author
        existing = self.session.scalar(select(model.id).where(model.name == name))
        if existing is not None:
            return existing
        statement = insert(model).values(name=name)
        return int(
            self.session.execute(
                statement.on_conflict_do_update(
                    index_elements=[model.name], set_={"name": statement.excluded.name}
                ).returning(model.id)
            ).scalar_one()
        )

    def document(self, key: str) -> Optional[SearchDocument]:
        """再計算を省略できる共有本文を探す。"""
        return self.session.get(SearchDocument, key)

    def upsert_document(self, key: str, embedding: List[float], model_name: str) -> None:
        """競合時も UPDATE して共有本文の行ロックを取る。"""
        statement = insert(SearchDocument).values(
            content_hash=key, embedding=embedding, model_name=model_name
        )
        self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[SearchDocument.content_hash],
                set_={
                    "embedding": statement.excluded.embedding,
                    "model_name": statement.excluded.model_name,
                },
            )
        )

    def update_document(self, key: str, embedding: List[float], model_name: str) -> int:
        """再生成中に削除された本文は復活させず、存在する行だけを更新する。"""
        result = self.session.execute(
            update(SearchDocument)
            .where(SearchDocument.content_hash == key)
            .values(embedding=embedding, model_name=model_name)
            .returning(SearchDocument.content_hash)
        )
        return len(result.all())

    def cleanup_document(self, key: str) -> None:
        """行ロック後の別文で参照を数え、未使用の本文だけを削除する。"""
        document = self.session.scalar(
            select(SearchDocument).where(SearchDocument.content_hash == key).with_for_update()
        )
        if document is None:
            return
        referenced = self.session.scalar(select(exists().where(Article.content_hash == key)))
        if not referenced:
            self.session.delete(document)
            self.session.flush()

    def add_article(self, article: Article) -> None:
        """新規記事を書き込み、採番を確定する。"""
        self.session.add(article)
        self.session.flush()

    def delete_article(self, article: Article) -> None:
        """参照の解除を DB に反映する。"""
        self.session.delete(article)
        self.session.flush()

    def filters(self, params: SearchParams) -> Tuple[str, Dict[str, Any]]:
        """利用者の文字列を SQL へ連結せず、絞り込みを組み立てる。"""
        conditions = ["TRUE"]
        values: Dict[str, Any] = {}
        if params.category is not None:
            conditions.append("ca.name=:category")
            values["category"] = params.category
        if params.author is not None:
            conditions.append("au.name=:author")
            values["author"] = params.author
        return " AND ".join(conditions), values

    def listing(self, params: SearchParams) -> Tuple[List[Dict[str, Any]], int]:
        """本文を切り出して一覧し、語があれば内容ごとの代表にまとめる。"""
        filters, values = self.filters(params)
        matches: List[str] = []
        title_matches: List[str] = []
        for index, term in enumerate(keyword_terms(params.q or "")):
            name = f"term{index}"
            values[name] = "%" + escape_like(term) + "%"
            title = f"a.title ILIKE :{name} ESCAPE E'\\\\'"
            matches.append(f"({title} OR a.content ILIKE :{name} ESCAPE E'\\\\')")
            title_matches.append(title)
        priority = " AND ".join(title_matches) or "FALSE"
        where = " AND ".join([filters, *matches])
        candidates = (
            f"SELECT a.id,a.content_hash,a.published_at,({priority}) AS title_match "
            f"FROM articles a {JOINS} WHERE {where}"
        )
        if params.q:
            candidates = (
                "SELECT DISTINCT ON (content_hash) * FROM (" + candidates + ") matched "
                "ORDER BY content_hash,published_at DESC,id DESC"
            )
        common = "WITH candidates AS (" + candidates + ") "
        total = int(
            self.session.execute(
                text(common + "SELECT count(*) FROM candidates"), values
            ).scalar_one()
        )
        values.update(limit=params.per_page, offset=(params.page - 1) * params.per_page)
        rows = self.session.execute(
            text(
                common + f"SELECT {SUMMARY}, {EXCERPT} AS excerpt, "
                f"{DUPLICATE_COUNT} AS duplicate_count, NULL::float AS score "
                f"FROM candidates c JOIN articles a ON a.id=c.id {JOINS} "
                "ORDER BY c.title_match DESC,a.published_at DESC,a.id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            values,
        ).mappings()
        return [dict(row) for row in rows], total

    def semantic(
        self, params: SearchParams, vector: List[float]
    ) -> Tuple[List[Dict[str, Any]], int]:
        """条件に合う本文を距離順で50件選び、その条件内の代表記事を読む。"""
        self.session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        self.session.execute(text("SET LOCAL hnsw.ef_search = 100"))
        filters, values = self.filters(params)
        values["vector"] = "[" + ",".join(str(value) for value in vector) + "]"
        rows = self.session.execute(
            text(
                "WITH nearest AS MATERIALIZED ("
                "SELECT sd.content_hash, sd.embedding <=> CAST(:vector AS vector) AS distance "
                "FROM search_documents sd WHERE EXISTS ("
                f"SELECT 1 FROM articles a {JOINS} "
                f"WHERE a.content_hash=sd.content_hash AND {filters}) "
                "ORDER BY sd.embedding <=> CAST(:vector AS vector) LIMIT 50) "
                f"SELECT {SUMMARY}, {EXCERPT} AS excerpt, "
                f"{DUPLICATE_COUNT} AS duplicate_count, 1-nearest.distance AS score "
                "FROM nearest JOIN LATERAL ("
                f"SELECT a.id FROM articles a {JOINS} "
                f"WHERE a.content_hash=nearest.content_hash AND {filters} "
                "ORDER BY a.published_at DESC,a.id DESC LIMIT 1"
                f") representative ON TRUE JOIN articles a ON a.id=representative.id {JOINS} "
                "ORDER BY nearest.distance,a.published_at DESC,a.id DESC"
            ),
            values,
        ).mappings()
        items = [dict(row) for row in rows]
        offset = (params.page - 1) * params.per_page
        return items[offset : offset + params.per_page], len(items)

    def lock_import(self) -> None:
        """同時起動の初回投入をトランザクション単位で直列化する。"""
        self.session.execute(text("SELECT pg_advisory_xact_lock(739201001)"))

    def import_record(self) -> Optional[DataImport]:
        """ファイル名の変更でも再投入しない固定の記録を読む。"""
        return self.session.get(DataImport, "articles.csv")

    def record_import(self, digest: str, count: int) -> None:
        """全件投入が成功した記録を同じトランザクションに加える。"""
        self.session.add(DataImport(name="articles.csv", file_sha256=digest, row_count=count))
        self.session.flush()

    def reset_identity(self) -> None:
        """既存の最大 ID の次から新規採番する。"""
        self.session.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('articles','id'), "
                "COALESCE((SELECT max(id) FROM articles),0)+1, false)"
            )
        )

    def document_texts(
        self, model_name: str, after: str, limit: int, force: bool = False
    ) -> List[Tuple[str, str]]:
        """未更新の本文をハッシュ昇順で少量ずつ読み、途中再開できるようにする。"""
        statement = (
            select(Article.content_hash, func.min(Article.title + "\n" + Article.content))
            .join(SearchDocument, SearchDocument.content_hash == Article.content_hash)
            .where(Article.content_hash > after)
            .group_by(Article.content_hash)
            .order_by(Article.content_hash)
            .limit(limit)
        )
        if not force:
            statement = statement.where(SearchDocument.model_name != model_name)
        rows = self.session.execute(statement)
        return [(row[0], row[1].strip()) for row in rows]

    def synthetic_offset(self) -> int:
        """生成した合成記事だけを数え、最大番号の続きを返す。"""
        return int(
            self.session.execute(
                text(
                    "SELECT COALESCE(max(substring(a.title FROM '^Load article ([0-9]{1,9}):')"
                    f"::bigint), -1) + 1 FROM articles a {JOINS} "
                    "WHERE au.name='Load Generator' AND ca.name='Benchmark'"
                )
            ).scalar_one()
        )
