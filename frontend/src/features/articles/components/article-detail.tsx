"use client";

import { useQuery } from "@tanstack/react-query";
import { getArticle } from "../api/articles";
import { ApiError } from "@/lib/api-client";
import { classification, formatDate, type Article } from "../model";
import { Modal } from "@/components/ui/modal";
import { ErrorMessage } from "@/components/ui/feedback";
import styles from "./articles.module.css";

/** 全文をテキストで表示し、編集と削除への操作を提供する。 */
export function ArticleDetail({ id, onClose, onEdit, onDelete, notice = "" }: { id: number; onClose: () => void; onEdit: (article: Article) => void; onDelete: (article: Article) => void; notice?: string }): React.JSX.Element {
  const detail = useQuery({ queryKey: ["article", id], queryFn: () => getArticle(id) });
  const article = detail.data;
  return <Modal titleId="detail-title" onClose={onClose} wide>
    <p className={notice ? styles.inlineNotice : "srOnly"} role="status" aria-live="polite" aria-atomic="true">{notice}</p>
    {detail.isPending && <><h2 id="detail-title">記事</h2><p role="status">記事を読み込み中</p></>}
    {detail.error && !article && <><h2 id="detail-title">{detail.error instanceof ApiError && detail.error.status === 404 ? "記事が見つかりません" : "記事を取得できませんでした"}</h2>{!(detail.error instanceof ApiError && detail.error.status === 404) && <ErrorMessage error={detail.error} retry={() => { void detail.refetch(); }} />}</>}
    {article && <article>
      {detail.error && <ErrorMessage error={detail.error} retry={() => { void detail.refetch(); }} />}
      <div className={styles.detailHeading}><span className="classification">{classification(article.category, article.id)}</span><h2 id="detail-title" tabIndex={-1}>{article.title}</h2>
        <dl className={styles.detailMetadata}><div><dt>著者</dt><dd>{article.author}</dd></div><div><dt>カテゴリ</dt><dd>{article.category}</dd></div><div><dt>公開日</dt><dd><time dateTime={article.published_at}>{formatDate(article.published_at)}</time></dd></div><div><dt>更新日</dt><dd><time dateTime={article.updated_at}>{formatDate(article.updated_at)}</time></dd></div></dl>
      </div>
      <div className={styles.body}>{article.content}</div>
      <div className={styles.actions}><button type="button" onClick={() => onEdit(article)}>編集する</button><button type="button" className="dangerText" onClick={() => onDelete(article)}>削除する</button></div>
    </article>}
  </Modal>;
}
