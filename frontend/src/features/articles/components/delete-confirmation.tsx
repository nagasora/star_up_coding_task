"use client";

import { useRef } from "react";
import { useMutation } from "@tanstack/react-query";
import { deleteArticle } from "../api/articles";
import { classification, type Article } from "../model";
import { Modal } from "@/components/ui/modal";
import { ErrorMessage } from "@/components/ui/feedback";
import styles from "./articles.module.css";

/** 誤操作を避ける初期フォーカス付きの削除確認。 */
export function DeleteConfirmation({ article, onClose, onDeleted }: { article: Article; onClose: () => void; onDeleted: () => Promise<void> }): React.JSX.Element {
  const lock = useRef(false);
  const mutation = useMutation({ mutationFn: () => deleteArticle(article.id), onSuccess: onDeleted, onSettled: () => { lock.current = false; } });
  /** 応答待ちの二重送信を同期的に防ぐ。 */
  function submit(): void { if (lock.current) return; lock.current = true; mutation.mutate(); }
  return <Modal titleId="delete-title" initialFocus="[data-cancel]" onClose={() => { if (!lock.current) onClose(); }}>
    <span className="classification">{classification(article.category, article.id)}</span>
    <h2 id="delete-title">記事を削除しますか</h2><p className={styles.confirmTitle}>{article.title}</p><p>削除した記事は元に戻せません。</p>
    {mutation.error && <ErrorMessage error={mutation.error} />}
    <div className={styles.actions}><button type="button" data-cancel onClick={onClose} disabled={mutation.isPending}>やめる</button><button type="button" className="danger" disabled={mutation.isPending} onClick={submit}>{mutation.isPending ? "削除中" : "削除する"}</button></div>
  </Modal>;
}
