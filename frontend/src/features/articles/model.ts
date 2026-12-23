import type { components } from "@/lib/api-types";
import { ApiError } from "@/lib/api-client";

/** 生成した記事詳細の型。 */
export type Article = components["schemas"]["ArticleDetail"];
/** 生成した一覧項目の型。 */
export type ArticleItem = components["schemas"]["ArticleItem"];
/** 生成した選択肢の型。 */
export type NamedItem = components["schemas"]["NamedItem"];
/** URL に保持する一覧と詳細の状態。 */
export type ArticleState = {
  q: string; mode: "semantic" | "keyword"; category: string; author: string; page: number; article: number | null;
};
/** 入力中のフォーム値。 */
export type FormValues = { title: string; content: string; author: string; category: string; published_at: string };
/** フォーム項目名。 */
export type FieldName = keyof FormValues;
/** 項目ごとの検査結果。 */
export type FieldErrors = Partial<Record<FieldName, string>>;

/** Unicode コードポイント単位の文字数を数える。 */
export function characterCount(value: string): number { return Array.from(value).length; }

/** API が受け付けない制御文字とサロゲートを検出する。 */
function hasUnsafeText(value: string): boolean { return /[\u0000\uD800-\uDFFF]/u.test(value); }

/** 分類名と記事番号を目録の分類記号にする。 */
export function classification(category: string, id: number): string {
  const codes = new Map<string, string>([["AI/ML", "AI"], ["Backend", "BE"], ["Frontend", "FE"], ["DevOps", "DO"]]);
  return `${codes.get(category) ?? Array.from(category).slice(0, 2).join("").toUpperCase()}-${String(id).padStart(4, "0")}`;
}

/** URL の文字列を長さと使用可能文字で検査する。 */
function queryText(value: string | null, maximum: number): string {
  return value && characterCount(value) <= maximum && !hasUnsafeText(value) ? value : "";
}

/** URL の整数を上限付きで解釈する。 */
function positiveInteger(value: string | null, maximum: number): number | null {
  if (!value || !/^[1-9]\d*$/.test(value)) return null;
  const number = Number(value);
  return Number.isSafeInteger(number) && number <= maximum ? number : null;
}

/** 不正な URL 値を既定へ戻し、必要なら選択肢の存在も確認する。 */
export function parseArticleState(search: string, categories?: NamedItem[], authors?: NamedItem[]): ArticleState {
  const params = new URLSearchParams(search);
  const category = queryText(params.get("category"), 50);
  const author = queryText(params.get("author"), 100);
  return {
    q: queryText(params.get("q")?.trim() ?? null, 200),
    mode: params.get("mode") === "keyword" ? "keyword" : "semantic",
    category: categories && !categories.some((item) => item.name === category) ? "" : category,
    author: authors && !authors.some((item) => item.name === author) ? "" : author,
    page: positiveInteger(params.get("page"), 2147483647) ?? 1,
    article: positiveInteger(params.get("article"), Number.MAX_SAFE_INTEGER),
  };
}

/** 状態から共有・履歴用のクエリ文字列を作る。 */
export function serializeArticleState(state: ArticleState): string {
  const params = new URLSearchParams();
  if (state.q) params.set("q", state.q);
  params.set("mode", state.mode);
  if (state.category) params.set("category", state.category);
  if (state.author) params.set("author", state.author);
  if (state.page > 1) params.set("page", String(state.page));
  if (state.article !== null) params.set("article", String(state.article));
  return `?${params.toString()}`;
}

/** 検索・絞り込みの変更で先頭ページへ戻す。 */
export function changeConditions(state: ArticleState, changes: Partial<Pick<ArticleState, "q" | "mode" | "category" | "author">>): ArticleState {
  return { ...state, ...changes, page: 1 };
}

/** 日本時間の日付を桁の揃った形式で返す。 */
export function formatDate(value: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(value));
  return ["year", "month", "day"].map((type) => parts.find((part) => part.type === type)?.value).join("-");
}

/** 元の時刻を日本時間の datetime-local 値へ変換する。 */
export function toDatetimeLocal(value: string): string {
  const date = new Date(new Date(value).getTime() + 9 * 60 * 60 * 1000);
  return date.toISOString().slice(0, 16);
}

/** 実在する日本時間の日時か検査する。 */
export function isValidDatetimeLocal(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value) || value.startsWith("0000")) return false;
  const date = new Date(`${value}:00+09:00`);
  return !Number.isNaN(date.getTime()) && toDatetimeLocal(date.toISOString()) === value;
}

/** 入力値を API と同じ文字数規則で検査する。 */
export function validateForm(values: FormValues, categories: NamedItem[], editing: boolean): FieldErrors {
  const errors: FieldErrors = {};
  const limits = { title: 200, content: 20000, author: 100 } as const;
  for (const field of ["title", "content", "author"] as const) {
    const value = field === "title" ? values[field].trim() : values[field];
    if (characterCount(value) < 1 || characterCount(value) > limits[field]) errors[field] = `1〜${limits[field].toLocaleString("ja-JP")}文字で入力してください。`;
    else if (hasUnsafeText(value)) errors[field] = "使用できない文字が含まれています。";
  }
  if (!categories.some((item) => item.name === values.category)) errors.category = "カテゴリを選択してください。";
  if ((editing && !values.published_at) || (values.published_at && !isValidDatetimeLocal(values.published_at))) errors.published_at = "正しい公開日時を入力してください。";
  return errors;
}

/** 422 の既知の項目だけを入力欄へ対応付ける。 */
export function mapFieldErrors(error: ApiError): FieldErrors {
  const errors: FieldErrors = {};
  for (const field of error.fields) {
    if (["title", "content", "author", "category", "published_at"].includes(field.name)) errors[field.name as FieldName] = field.message;
  }
  return errors;
}

/** 編集対象または空の値から入力欄を初期化する。 */
export function initialForm(article?: Article): FormValues {
  return article ? { title: article.title, content: article.content, author: article.author, category: article.category, published_at: toDatetimeLocal(article.published_at) }
    : { title: "", content: "", author: "", category: "", published_at: "" };
}

/** 未変更の日時は元の精度を保ち、変更した日時には日本時間を付ける。 */
export function formPayload(values: FormValues, original?: Article, dateTouched: boolean = false): components["schemas"]["ArticleCreate"] {
  const published = original && !dateTouched ? original.published_at : values.published_at ? `${values.published_at}:00+09:00` : undefined;
  return { ...values, title: values.title.trim(), published_at: published };
}
