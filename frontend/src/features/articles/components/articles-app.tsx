"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Library, Plus } from "lucide-react";
import { getArticles, getOptions, articleQuery } from "../api/articles";
import { useArticleState } from "../hooks/use-article-state";
import { changeConditions, type Article } from "../model";
import { SearchForm } from "./search-form";
import { ArticleRow } from "./article-row";
import { ArticleDetail } from "./article-detail";
import { ArticleForm } from "./article-form";
import { DeleteConfirmation } from "./delete-confirmation";
import { ErrorMessage, LoadingRows } from "@/components/ui/feedback";
import { Modal } from "@/components/ui/modal";
import styles from "./articles.module.css";

/** 一覧の条件、詳細、投稿・削除後の更新をまとめる画面。 */
export function ArticlesApp(): React.JSX.Element {
  const client = useQueryClient();
  const categories = useQuery({ queryKey: ["categories"], queryFn: () => getOptions("categories") });
  const authors = useQuery({ queryKey: ["authors"], queryFn: () => getOptions("authors") });
  const { state, ready, navigate } = useArticleState(categories.data, authors.data);
  const query = articleQuery(state);
  const list = useQuery({ queryKey: ["articles", query], queryFn: () => getArticles(query), enabled: ready && !categories.isPending && !authors.isPending });
  const [form, setForm] = useState<Article | "new" | null>(null);
  const [deleting, setDeleting] = useState<Article | null>(null);
  const [notice, setNotice] = useState<{ message: string; serial: number; article: number | null }>({ message: "", serial: 0, article: null });
  const writeButton = useRef<HTMLButtonElement>(null);
  if (notice.message && notice.article !== state.article) setNotice({ ...notice, message: "" });
  useEffect(() => {
    if (!notice.message) return;
    if (notice.message === "削除しました") writeButton.current?.focus({ preventScroll: true });
    const timer = window.setTimeout(() => setNotice((previous) => ({ ...previous, message: "" })), 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);
  const pages = Math.max(1, Math.ceil((list.data?.total ?? 0) / (list.data?.per_page ?? 20)));
  const optionsError = categories.error ?? authors.error;
  /** 候補の取得失敗をまとめて再試行する。 */
  function retryOptions(): void { void categories.refetch(); void authors.refetch(); }
  /** 記事だけの変更を URL へ記録し、一覧のスクロールは保つ。 */
  function openArticle(id: number): void { navigate({ ...state, article: id }); }
  /** 詳細を閉じても検索とページは変えない。 */
  function closeArticle(): void { navigate({ ...state, article: null }); }
  /** 保存された記事を表示し、関連する取得結果を更新する。 */
  async function saved(article: Article): Promise<void> {
    client.setQueryData(["article", article.id], article);
    await Promise.all([
      client.invalidateQueries({ queryKey: ["articles"] }),
      client.invalidateQueries({ queryKey: ["article"] }),
      client.invalidateQueries({ queryKey: ["duplicates"] }),
      client.invalidateQueries({ queryKey: ["authors"] }),
    ]);
    setForm(null);
    navigate({ ...state, article: article.id });
    setNotice((previous) => ({ message: "保存しました", serial: previous.serial + 1, article: article.id }));
  }
  /** 削除した詳細を閉じ、範囲外のページでも戻れる一覧へ更新する。 */
  async function deleted(): Promise<void> {
    const id = deleting?.id;
    setDeleting(null);
    navigate({ ...state, article: null }, true);
    if (id !== undefined) client.removeQueries({ queryKey: ["article", id], exact: true });
    setNotice((previous) => ({ message: "削除しました", serial: previous.serial + 1, article: null }));
    void Promise.all([client.invalidateQueries({ queryKey: ["articles"] }), client.invalidateQueries({ queryKey: ["duplicates"] }), client.invalidateQueries({ queryKey: ["authors"] })]);
  }
  return <>
    <a href="#article-results" className="skipLink">記事一覧へ移動</a>
    <header className={styles.header}><div className={styles.headerInner}>
      <div className={styles.brand}><Library size={16} strokeWidth={1.5} aria-hidden="true" /><h1>TechInsight</h1><p>技術記事の目録</p></div>
      <SearchForm state={state} onSearch={(q, mode) => navigate(changeConditions(state, { q, mode }))} />
      <button ref={writeButton} className={styles.writeButton} type="button" onClick={() => setForm("new")}><Plus size={16} strokeWidth={1.5} aria-hidden="true" />記事を書く</button>
    </div></header>
    <main className={styles.main}>
      <aside className={styles.filters} aria-labelledby="filter-title"><h2 id="filter-title">絞り込み</h2>
        <div className={styles.filterFields}>
          <div><label htmlFor="category-filter">カテゴリ</label><select id="category-filter" value={state.category} disabled={!categories.data} onChange={(event) => navigate(changeConditions(state, { category: event.target.value }))}><option value="">すべてのカテゴリ</option>{categories.data?.map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}</select></div>
          <div><label htmlFor="author-filter">著者</label><select id="author-filter" value={state.author} disabled={!authors.data} onChange={(event) => navigate(changeConditions(state, { author: event.target.value }))}><option value="">すべての著者</option>{authors.data?.map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}</select></div>
        </div>
        {(state.category || state.author) && <button type="button" className={styles.resetFilters} onClick={() => navigate(changeConditions(state, { category: "", author: "" }))}>絞り込みを外す</button>}
        {(categories.isPending || authors.isPending) && <p className={styles.formHelp} role="status">絞り込みを読み込み中</p>}
        {optionsError && <ErrorMessage error={optionsError} retry={retryOptions} />}
      </aside>
      <section className={styles.results} id="article-results" tabIndex={-1} aria-labelledby="results-title" aria-busy={list.isFetching}>
        <div className={styles.resultHeading}><h2 id="results-title">{state.q ? "検索結果" : "記事一覧"}</h2><p role="status">{list.data && <>{state.q && state.mode === "semantic" ? "近い順に " : ""}<span className={styles.number}>{list.data.total}</span> 件</>}</p></div>
        {list.isPending && <LoadingRows />}
        {list.error && <ErrorMessage error={list.error} retry={() => { void list.refetch(); }} />}
        {list.data && <>
          {list.data.items.length > 0 ? <ul className={styles.articleList}>{list.data.items.map((article) => <ArticleRow key={article.id} article={article} searching={!!state.q} onOpen={openArticle} />)}</ul>
            : <div className={styles.empty}><h3>{state.page > pages ? "このページに記事がありません" : "該当する記事がありません"}</h3><p>{state.page > pages ? "前のページに戻るか、最初のページから確認してください。" : "言い方を変えるか、絞り込みを外してください。"}</p>{state.page > 1 && <button type="button" onClick={() => navigate({ ...state, page: 1 })}>最初のページへ戻る</button>}</div>}
          <nav className={styles.pagination} aria-label="記事一覧のページ"><button type="button" disabled={state.page <= 1} onClick={() => navigate({ ...state, page: Math.max(1, Math.min(state.page - 1, pages)) })}>前へ</button><span className={styles.number} aria-current="page">{state.page} / {pages}</span><button type="button" disabled={state.page >= pages} onClick={() => navigate({ ...state, page: state.page + 1 })}>次へ</button></nav>
        </>}
      </section>
    </main>
    {state.article !== null && <ArticleDetail key={state.article} id={state.article} onClose={closeArticle} onEdit={setForm} onDelete={setDeleting} notice={notice.article === state.article ? notice.message : ""} />}
    {form !== null && (categories.data && authors.data ? <ArticleForm article={form === "new" ? undefined : form} categories={categories.data} authors={authors.data} onClose={() => setForm(null)} onSaved={saved} /> : <Modal titleId="options-title" onClose={() => setForm(null)}><h2 id="options-title">{form === "new" ? "記事を書く" : "記事を編集する"}</h2>{optionsError ? <ErrorMessage error={optionsError} retry={retryOptions} /> : <p role="status">入力候補を読み込み中</p>}</Modal>)}
    {deleting && <DeleteConfirmation article={deleting} onClose={() => setDeleting(null)} onDeleted={deleted} />}
    <div className={notice.message && state.article === null ? styles.notice : "srOnly"} role="status" aria-live="polite" aria-atomic="true"><span key={notice.serial}>{state.article === null ? notice.message : ""}</span></div>
  </>;
}
