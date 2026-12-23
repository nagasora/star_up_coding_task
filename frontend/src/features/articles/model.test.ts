import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api-client";
import { articleQuery } from "./api/articles";
import { classification, parseArticleState, serializeArticleState, changeConditions, formatDate, toDatetimeLocal, isValidDatetimeLocal, validateForm, mapFieldErrors, formPayload, initialForm, type Article, type FormValues } from "./model";

const categories = [{ id: 1, name: "Backend" }];
const valid: FormValues = { title: "題名", content: "本文", author: "Ito", category: "Backend", published_at: "2026-12-23T09:30" };
const article: Article = { id: 412, ...valid, published_at: "2026-12-23T00:30:47.123Z", created_at: "2026-12-23T00:30:47.123Z", updated_at: "2026-12-23T00:30:47.123Z", duplicate_count: 0 };

describe("分類記号", () => {
  it.each([["AI/ML", "AI"], ["Backend", "BE"], ["Frontend", "FE"], ["DevOps", "DO"], ["Security", "SE"], ["constructor", "CO"]])("%s の略号を %s とし番号を4桁にする", (name, code) => { expect(classification(name, 12)).toBe(`${code}-0012`); });
  it("5桁以上の番号を切り落とさない", () => { expect(classification("Backend", 12345)).toBe("BE-12345"); });
});

describe("URL の状態", () => {
  it("既定の探し方を意味検索にする", () => { expect(parseArticleState("")).toEqual({ q: "", mode: "semantic", category: "", author: "", page: 1, article: null }); });
  it("検索・絞り込み・ページ・詳細を生成と解釈で保つ", () => {
    const state = { q: "DB 設計", mode: "keyword" as const, category: "Backend", author: "伊藤 & Ito", page: 4, article: 412 };
    expect(parseArticleState(serializeArticleState(state))).toEqual(state);
  });
  it.each(["0", "-1", "2.3", "1e3", "abc", "2147483648"])("ページ %s を先頭へ戻す", (page) => { expect(parseArticleState(`?page=${page}`).page).toBe(1); });
  it("不正な検索語・探し方・記事番号・候補外の絞り込みを無視する", () => {
    expect(parseArticleState(`?q=${"a".repeat(201)}&mode=hybrid&article=1.5&category=unknown&author=unknown`, categories, [])).toEqual(parseArticleState(""));
    expect(parseArticleState("?q=%00&category=%00&author=%00&article=9007199254740992")).toEqual(parseArticleState(""));
  });
  it("条件変更ではページだけ先頭へ戻し詳細の状態を保つ", () => {
    const state = parseArticleState("?page=5&article=2");
    expect(changeConditions(state, { q: "DB" })).toEqual({ ...state, q: "DB", page: 1 });
  });
  it("検索語があるときは既定と異なる意味検索の mode も必ず API に送る", () => {
    const query = new URLSearchParams(articleQuery(parseArticleState("?q=DB")));
    expect(query.get("mode")).toBe("semantic");
    expect(new URLSearchParams(articleQuery(parseArticleState(""))).has("mode")).toBe(false);
  });
});

describe("日本時間の日時", () => {
  it("UTC の日付境界を日本時間の YYYY-MM-DD へ変換する", () => { expect(formatDate("2026-12-22T16:00:00Z")).toBe("2026-12-23"); });
  it("datetime-local に利用端末のタイムゾーンを混ぜない", () => { expect(toDatetimeLocal("2026-12-22T16:30:59Z")).toBe("2026-12-23T01:30"); });
  it.each(["2026-02-30T10:00", "2026-12-23T25:00", "0000-01-01T00:00", "no-date"])("不正な日時 %s を拒否する", (value) => { expect(isValidDatetimeLocal(value)).toBe(false); });
  it("変更した公開日時を +09:00 付きで送る", () => { expect(formPayload(valid, article, true).published_at).toBe("2026-12-23T09:30:00+09:00"); });
  it("編集で公開日時に触らなければ元の秒と精度を維持する", () => { expect(formPayload(initialForm(article), article).published_at).toBe(article.published_at); });
  it("新規の公開日時は空欄なら省略する", () => { expect(JSON.parse(JSON.stringify(formPayload({ ...valid, published_at: "" })))).not.toHaveProperty("published_at"); });
});

describe("フォーム検査と 422", () => {
  it("必須項目のエラーを項目別に返す", () => { expect(Object.keys(validateForm(initialForm(), categories, false))).toEqual(["title", "content", "author", "category"]); });
  it("題名は空白を除去しコードポイントで200文字まで受け付ける", () => {
    expect(validateForm({ ...valid, title: ` ${"😀".repeat(200)} ` }, categories, false)).toEqual({});
    expect(validateForm({ ...valid, title: "😀".repeat(201) }, categories, false)).toHaveProperty("title");
    expect(validateForm({ ...valid, title: "  " }, categories, false)).toHaveProperty("title");
    expect(formPayload({ ...valid, title: " 題名 " }).title).toBe("題名");
  });
  it("本文と著者の上限をコードポイントで検査する", () => {
    expect(validateForm({ ...valid, content: "😀".repeat(20000), author: "😀".repeat(100) }, categories, false)).toEqual({});
    expect(validateForm({ ...valid, content: "a".repeat(20001), author: "a".repeat(101) }, categories, false)).toHaveProperty("content");
    expect(validateForm({ ...valid, author: "a".repeat(101) }, categories, false)).toHaveProperty("author");
  });
  it("本文と著者の空白は API と同様に保持する", () => { expect(validateForm({ ...valid, content: " ", author: " " }, categories, false)).toEqual({}); });
  it("使用できない文字、未知のカテゴリ、編集の空日時を拒否する", () => {
    expect(validateForm({ ...valid, content: "\u0000", author: "\uD800", category: "不明", published_at: "" }, categories, true)).toMatchObject({ content: expect.any(String), author: expect.any(String), category: expect.any(String), published_at: expect.any(String) });
  });
  it("422 の既知項目を対応付け、未知項目を入力欄に混ぜない", () => {
    expect(mapFieldErrors(new ApiError("確認", 422, "validation_error", [{ name: "title", message: "長すぎます" }, { name: "published_at", message: "日時を確認" }, { name: "unknown", message: "不明" }]))).toEqual({ title: "長すぎます", published_at: "日時を確認" });
  });
});
