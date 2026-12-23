"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { getDuplicates } from "../api/articles";
import { classification, formatDate, type ArticleItem } from "../model";
import { ErrorMessage } from "@/components/ui/feedback";
import styles from "./articles.module.css";

/** 記事一件と、要求時に取得する重複記事を表示する。 */
export function ArticleRow({ article, searching, onOpen }: { article: ArticleItem; searching: boolean; onOpen: (id: number) => void }): React.JSX.Element {
  const [expanded, setExpanded] = useState(false);
  const duplicates = useQuery({ queryKey: ["duplicates", article.id], queryFn: () => getDuplicates(article.id), enabled: searching && expanded });
  return <li className={styles.row}>
    <span className="classification">{classification(article.category, article.id)}</span>
    <div className={styles.rowContent}>
      <h2><button type="button" className={styles.titleButton} onClick={() => onOpen(article.id)}>{article.title}</button></h2>
      <p className={styles.excerpt}>{article.excerpt}</p>
      <div className={styles.metadata}><span>{article.author}</span><time dateTime={article.published_at}>{formatDate(article.published_at)}</time></div>
      {searching && article.duplicate_count > 0 && <>
        <button type="button" className={styles.duplicateToggle} aria-expanded={expanded} aria-controls={`duplicates-${article.id}`} onClick={() => setExpanded(!expanded)}><ChevronDown size={16} strokeWidth={1.5} className={expanded ? styles.rotated : ""} aria-hidden="true" />同じ内容の記事 他 {article.duplicate_count} 件</button>
        {expanded && <div id={`duplicates-${article.id}`} className={styles.duplicates}>
          {duplicates.isPending && <p role="status">同じ内容の記事を読み込み中</p>}
          {duplicates.error && <ErrorMessage error={duplicates.error} retry={() => { void duplicates.refetch(); }} />}
          {duplicates.data && <ul>{duplicates.data.items.map((item) => <li key={item.id}><span className="classification">{classification(item.category, item.id)}</span><button type="button" className={styles.titleButton} onClick={() => onOpen(item.id)}>{item.title}</button><div className={styles.metadata}><span>{item.author}</span><time dateTime={item.published_at}>{formatDate(item.published_at)}</time></div></li>)}</ul>}
        </div>}
      </>}
    </div>
  </li>;
}
