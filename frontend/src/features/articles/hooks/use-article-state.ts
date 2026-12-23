"use client";

import { useSyncExternalStore } from "react";
import { parseArticleState, serializeArticleState, type ArticleState, type NamedItem } from "../model";

/** ブラウザの履歴とアプリ内の URL 変更を購読する。 */
function subscribe(listener: () => void): () => void {
  window.addEventListener("popstate", listener);
  window.addEventListener("article-navigation", listener);
  return () => { window.removeEventListener("popstate", listener); window.removeEventListener("article-navigation", listener); };
}
/** 現在のクエリ文字列を読む。 */
function snapshot(): string { return window.location.search; }
/** サーバー描画中はブラウザの URL が未確定であることを示す。 */
function serverSnapshot(): null { return null; }

/** URL を唯一の確定済み状態にして、履歴移動でも再現する。 */
export function useArticleState(categories?: NamedItem[], authors?: NamedItem[]): {
  state: ArticleState; ready: boolean; navigate: (next: ArticleState, replace?: boolean) => void;
} {
  const search = useSyncExternalStore(subscribe, snapshot, serverSnapshot);
  const state = parseArticleState(search ?? "", categories, authors);
  /** スクロールを動かさず履歴と購読者へ変更を伝える。 */
  function navigate(next: ArticleState, replace: boolean = false): void {
    const url = `${window.location.pathname}${serializeArticleState(next)}`;
    if (url === `${window.location.pathname}${window.location.search}`) return;
    if (replace) window.history.replaceState(null, "", url);
    else window.history.pushState(null, "", url);
    window.dispatchEvent(new Event("article-navigation"));
  }
  return { state, ready: search !== null, navigate };
}
