"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { ApiError } from "@/lib/api-client";
import { Modal } from "@/components/ui/modal";
import { ErrorMessage } from "@/components/ui/feedback";
import { saveArticle } from "../api/articles";
import { classification, characterCount, initialForm, formPayload, validateForm, mapFieldErrors, type Article, type FormValues, type FieldName, type FieldErrors, type NamedItem } from "../model";
import styles from "./articles.module.css";

/** 投稿と編集に必要な候補と保存後の処理。 */
type ArticleFormProps = { article?: Article; categories: NamedItem[]; authors: NamedItem[]; onClose: () => void; onSaved: (article: Article) => Promise<void> };

/** DOM の並び順で最初の不正項目へフォーカスする。 */
function focusFirst(form: HTMLFormElement | null, errors: FieldErrors): void {
  const first = (["title", "content", "author", "category", "published_at"] as const).find((field) => errors[field]);
  if (first) form?.querySelector<HTMLElement>(`[name="${first}"]`)?.focus();
}

/** 入力を保持し、検査と未保存の確認を行う投稿・編集フォーム。 */
export function ArticleForm({ article, categories, authors, onClose, onSaved }: ArticleFormProps): React.JSX.Element {
  const [initial] = useState(() => initialForm(article));
  const [values, setValues] = useState<FormValues>(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const dateTouched = useRef(false);
  const lock = useRef(false);
  const form = useRef<HTMLFormElement>(null);
  const dirty = (Object.keys(initial) as FieldName[]).some((field) => values[field] !== initial[field]);
  const mutation = useMutation({ mutationFn: () => saveArticle(formPayload(values, article, dateTouched.current), article?.id), onSuccess: onSaved, onSettled: () => { lock.current = false; } });
  useEffect(() => {
    /** タブを閉じるなど、ブラウザからの離脱でも入力を保護する。 */
    function beforeUnload(event: BeforeUnloadEvent): void { event.preventDefault(); event.returnValue = ""; }
    if (dirty || mutation.isPending) window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty, mutation.isPending]);
  useEffect(() => {
    if (!mutation.isPending && mutation.error instanceof ApiError && mutation.error.status === 422) {
      focusFirst(form.current, mapFieldErrors(mutation.error));
    }
  }, [mutation.isPending, mutation.error]);
  /** 保存中以外は、未保存の変更を確認して閉じる。 */
  function close(): void { if (!lock.current && (!dirty || window.confirm("未保存の変更があります。変更を破棄して閉じますか。"))) onClose(); }
  /** 項目を更新し、その項目に残った古いエラーを取り除く。 */
  function update(field: FieldName, value: string): void {
    if (field === "published_at") dateTouched.current = true;
    setValues((current) => ({ ...current, [field]: value }));
    setErrors((current) => ({ ...current, [field]: undefined }));
  }
  /** 画面の検査と API の 422 を同じ入力欄へ表示する。 */
  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    if (lock.current) return;
    const next = validateForm(values, categories, !!article);
    setErrors(next);
    if (Object.keys(next).length) { focusFirst(form.current, next); return; }
    lock.current = true;
    mutation.mutate(undefined, { onError: (error) => {
      if (error instanceof ApiError && error.status === 422) { const fields = mapFieldErrors(error); setErrors(fields); }
    } });
  }
  /** ラベルと項目別エラーを関連付ける属性を作る。 */
  function fieldAttributes(field: FieldName): { id: string; name: FieldName; "aria-invalid": boolean; "aria-describedby": string | undefined } {
    return { id: `form-${field}`, name: field, "aria-invalid": !!errors[field], "aria-describedby": errors[field] ? `error-${field}` : undefined };
  }
  /** 項目の直下へ日本語の検査結果を置く。 */
  function fieldError(field: FieldName): React.JSX.Element | null { return errors[field] ? <p className="fieldError" id={`error-${field}`}>{errors[field]}</p> : null; }
  return <Modal titleId="form-title" onClose={close} initialFocus="#form-title-input" wide>
    {article && <span className="classification">{classification(article.category, article.id)}</span>}
    <h2 id="form-title">{article ? "記事を編集する" : "記事を書く"}</h2>
    <p className={styles.formHelp}>{article ? "すべての項目が必須です。" : "公開日時以外はすべて必須です。"}</p>
    <form ref={form} onSubmit={submit} noValidate className={styles.form}>
      <fieldset disabled={mutation.isPending} className={styles.formFields}>
        <div><label htmlFor="form-title-input">題名 <span className={styles.counter}>{characterCount(values.title.trim())} / 200</span></label><input {...fieldAttributes("title")} id="form-title-input" required value={values.title} onChange={(event) => update("title", event.target.value)} />{fieldError("title")}</div>
        <div><label htmlFor="form-content">本文 <span className={styles.counter}>{characterCount(values.content)} / 20,000</span></label><textarea {...fieldAttributes("content")} required rows={9} value={values.content} onChange={(event) => update("content", event.target.value)} />{fieldError("content")}</div>
        <div className={styles.formColumns}>
          <div><label htmlFor="form-author">著者</label><input {...fieldAttributes("author")} required list="author-candidates" value={values.author} onChange={(event) => update("author", event.target.value)} /><datalist id="author-candidates">{authors.map((item) => <option key={item.id} value={item.name} />)}</datalist>{fieldError("author")}</div>
          <div><label htmlFor="form-category">カテゴリ</label><select {...fieldAttributes("category")} required value={values.category} onChange={(event) => update("category", event.target.value)}><option value="">選択してください</option>{categories.map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}</select>{fieldError("category")}</div>
        </div>
        <div><label htmlFor="form-published_at">公開日時（日本時間）</label><input {...fieldAttributes("published_at")} type="datetime-local" required={!!article} value={values.published_at} onChange={(event) => update("published_at", event.target.value)} />{!article && <p className={styles.formHelp}>空欄の場合は保存時の日時になります。</p>}{fieldError("published_at")}</div>
      </fieldset>
      {mutation.error && <ErrorMessage error={mutation.error} />}
      <div className={styles.actions}><button type="button" disabled={mutation.isPending} onClick={close}>やめる</button><button type="submit" className="primary" disabled={mutation.isPending}>{mutation.isPending ? "保存中" : "保存する"}</button></div>
    </form>
  </Modal>;
}
