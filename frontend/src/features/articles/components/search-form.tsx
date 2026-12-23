"use client";

import { useRef, useState, type FormEvent } from "react";
import { Search } from "lucide-react";
import { characterCount, type ArticleState } from "../model";
import styles from "./articles.module.css";

/** 確定した検索語と探し方を受け取る検索欄。 */
export function SearchForm({ state, onSearch }: { state: ArticleState; onSearch: (q: string, mode: ArticleState["mode"]) => void }): React.JSX.Element {
  const [q, setQ] = useState(state.q);
  const [mode, setMode] = useState(state.mode);
  const [error, setError] = useState("");
  const [source, setSource] = useState({ q: state.q, mode: state.mode });
  const composing = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  if (source.q !== state.q || source.mode !== state.mode) {
    setSource({ q: state.q, mode: state.mode });
    setQ(state.q);
    setMode(state.mode);
    setError("");
  }
  /** 変換中の Enter を除外し、送信時だけ検索を確定する。 */
  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    if (composing.current) return;
    if (characterCount(q.trim()) > 200 || /[\u0000\uD800-\uDFFF]/u.test(q)) {
      setError("検索語は200文字以内の使用できる文字で入力してください。"); input.current?.focus(); return;
    }
    setError(""); onSearch(q.trim(), mode);
  }
  return <form className={styles.search} onSubmit={submit} role="search">
    <div className={styles.searchLine}>
      <label className="srOnly" htmlFor="search-query">検索語</label>
      <div className={styles.searchInput}><Search size={16} strokeWidth={1.5} aria-hidden="true" /><input ref={input} id="search-query" value={q} placeholder="技術名や、知りたいことを入力" aria-invalid={!!error} aria-describedby={error ? "search-error" : undefined}
        onChange={(event) => setQ(event.target.value)} onCompositionStart={() => { composing.current = true; }} onCompositionEnd={() => { composing.current = false; }}
        onKeyDown={(event) => { if (event.key === "Enter" && (composing.current || event.nativeEvent.isComposing || event.keyCode === 229)) event.preventDefault(); }} /></div>
      <button type="submit" className="primary">探す</button>
    </div>
    <fieldset className={styles.modes}><legend className="srOnly">探し方</legend>
      <label><input type="radio" name="mode" value="semantic" checked={mode === "semantic"} onChange={() => setMode("semantic")} />意味で探す</label>
      <label><input type="radio" name="mode" value="keyword" checked={mode === "keyword"} onChange={() => setMode("keyword")} />キーワード</label>
    </fieldset>
    {error && <p className="fieldError" id="search-error" role="alert">{error}</p>}
  </form>;
}
