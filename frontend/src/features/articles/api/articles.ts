import { apiRequest } from "@/lib/api-client";
import type { components } from "@/lib/api-types";
import type { Article, ArticleState, NamedItem } from "../model";

/** 一覧・検索の API 引数を生成する。 */
export function articleQuery(state: ArticleState): string {
  const params = new URLSearchParams({ page: String(state.page), per_page: "20" });
  if (state.q) { params.set("q", state.q); params.set("mode", state.mode); }
  if (state.category) params.set("category", state.category);
  if (state.author) params.set("author", state.author);
  return params.toString();
}

/** 記事一覧を取得する。 */
export function getArticles(query: string): Promise<components["schemas"]["ArticlePage"]> { return apiRequest(`/articles?${query}`); }
/** 記事全文を取得する。 */
export function getArticle(id: number): Promise<Article> { return apiRequest(`/articles/${id}`); }
/** 同じ内容の他の記事を取得する。 */
export function getDuplicates(id: number): Promise<components["schemas"]["DuplicatePage"]> { return apiRequest(`/articles/${id}/duplicates`); }
/** カテゴリまたは著者の選択肢を取得する。 */
export function getOptions(kind: "categories" | "authors"): Promise<NamedItem[]> { return apiRequest(`/${kind}`); }
/** 記事を作成または全項目更新する。 */
export function saveArticle(values: components["schemas"]["ArticleCreate"], id?: number): Promise<Article> {
  return apiRequest(id ? `/articles/${id}` : "/articles", { method: id ? "PUT" : "POST", body: JSON.stringify(values) });
}
/** 記事を削除する。 */
export function deleteArticle(id: number): Promise<void> { return apiRequest(`/articles/${id}`, { method: "DELETE" }); }
