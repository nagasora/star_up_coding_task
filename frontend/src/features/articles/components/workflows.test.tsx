import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import type { ReactElement } from "react";
import { readFileSync } from "node:fs";
import { ArticlesApp } from "./articles-app";
import { ArticleForm } from "./article-form";
import { DeleteConfirmation } from "./delete-confirmation";
import { useArticleState } from "../hooks/use-article-state";
import type { Article } from "../model";

const article: Article = { id: 412, title: "PostgreSQL の設計", content: "最初の行\n<script>alert('表示のみ')</script>", author: "Ito", category: "Backend", published_at: "2026-12-22T16:30:47.123Z", updated_at: "2026-12-23T01:00:00Z", created_at: "2026-12-22T16:30:47.123Z", duplicate_count: 2 };
const categories = [{ id: 1, name: "Backend" }, { id: 2, name: "Frontend" }];
const authors = [{ id: 1, name: "Ito" }];

/** API を経由する部品テストに新しいキャッシュを渡す。 */
function renderWithQuery(element: ReactElement): ReturnType<typeof render> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
}

/** 共通の取得応答と個別の失敗・保存応答を fetch で差し替える。 */
function mockApi(override?: (url: string, options?: RequestInit) => Response | Promise<Response> | undefined): ReturnType<typeof vi.fn> {
  let current = article;
  const fetchMock = vi.fn(async (input: string | URL | Request, options?: RequestInit): Promise<Response> => {
    const url = String(input);
    const custom = override?.(url, options);
    if (custom) return custom;
    if (url.endsWith("/categories")) return Response.json(categories);
    if (url.endsWith("/authors")) return Response.json(authors);
    if (url.includes("/duplicates")) return Response.json({ items: [{ ...article, id: 413, title: "同じ内容の別の記事" }] });
    if (url.includes("/articles?")) return Response.json({ items: [{ ...article, excerpt: "データベース設計の手順" }], page: 1, per_page: 20, total: 21 });
    if (options?.method === "DELETE") return new Response(null, { status: 204 });
    if (options?.method === "PUT" || options?.method === "POST") {
      const values = JSON.parse(String(options.body)) as Partial<Article>;
      current = { ...article, ...values, published_at: values.published_at ?? article.published_at };
      return Response.json(current, { status: options.method === "POST" ? 201 : 200 });
    }
    return Response.json(current);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** 一覧取得の呼び出しだけを調べる。 */
function listRequests(fetchMock: ReturnType<typeof vi.fn>): string[] {
  return fetchMock.mock.calls.map((call) => String(call[0])).filter((url) => url.includes("/articles?"));
}

/** フォームのよく使う必須項目を入力する。 */
async function fillNewForm(): Promise<void> {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText(/^題名/), "新しい記事");
  await user.type(screen.getByLabelText(/^本文/), "新しい本文");
  await user.type(screen.getByLabelText("著者", { selector: "input" }), "Ito");
  await user.selectOptions(within(screen.getByRole("dialog")).getByLabelText("カテゴリ", { selector: "select" }), "Backend");
}

/** キー入力を取り消さなかった場合だけ、ブラウザの cancel と終了を再現する。 */
function pressEscape(dialog: HTMLDialogElement, cancelable: boolean = true): void {
  const key = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
  fireEvent(document.activeElement ?? dialog, key);
  if (key.defaultPrevented) return;
  const cancel = new Event("cancel", { cancelable });
  fireEvent(dialog, cancel);
  if (!cancel.defaultPrevented) { dialog.close(); fireEvent(dialog, new Event("close")); }
}

/** 押し始めと離した場所がともに背景となるクリックを再現する。 */
function clickBackdrop(dialog: HTMLElement): void {
  fireEvent.pointerDown(dialog, { clientX: -1, clientY: -1 });
  fireEvent.click(dialog, { clientX: -1, clientY: -1 });
}

describe("検索と URL の操作", () => {
  it("入力のたびには呼ばず、送信した検索語と意味検索を API と URL に渡す", async () => {
    const fetchMock = mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await screen.findByRole("button", { name: article.title });
    const count = listRequests(fetchMock).length;
    await user.type(screen.getByRole("textbox", { name: "検索語" }), "DB 設計");
    expect(listRequests(fetchMock)).toHaveLength(count);
    await user.click(screen.getByRole("button", { name: "探す" }));
    await waitFor(() => expect(listRequests(fetchMock).at(-1)).toContain("mode=semantic"));
    expect(new URLSearchParams(window.location.search).get("q")).toBe("DB 設計");
    expect(await screen.findByText(/近い順に/)).toHaveTextContent("近い順に 21 件");
  });

  it("日本語変換中の Enter を無視し、変換後の Enter で一度だけ送信する", async () => {
    const fetchMock = mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await screen.findByRole("button", { name: article.title });
    const input = screen.getByRole("textbox", { name: "検索語" });
    await user.type(input, "日本語"); const count = listRequests(fetchMock).length;
    fireEvent.compositionStart(input); await user.keyboard("{Enter}");
    expect(listRequests(fetchMock)).toHaveLength(count);
    fireEvent.compositionEnd(input); await user.keyboard("{Enter}");
    await waitFor(() => expect(listRequests(fetchMock)).toHaveLength(count + 1));
    expect(screen.getByRole("textbox", { name: "検索語" })).toBe(input);
    expect(input).toHaveFocus();
  });

  it("URL の検索語と探し方を入力へ同期し、それ以外の履歴変更では書きかけを保つ", async () => {
    mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await screen.findByRole("button", { name: article.title });
    const input = screen.getByRole("textbox", { name: "検索語" });
    await user.type(input, "書きかけ");
    await user.click(screen.getByLabelText("キーワード"));
    act(() => { window.history.pushState(null, "", "/?mode=semantic&page=2"); window.dispatchEvent(new PopStateEvent("popstate")); });
    expect(input).toHaveValue("書きかけ");
    expect(screen.getByLabelText("キーワード")).toBeChecked();
    act(() => { window.history.pushState(null, "", "/?q=API&mode=keyword"); window.dispatchEvent(new PopStateEvent("popstate")); });
    expect(input).toHaveValue("API");
    expect(screen.getByLabelText("キーワード")).toBeChecked();
    act(() => { window.history.back(); });
    await waitFor(() => expect(input).toHaveValue(""));
    expect(screen.getByLabelText("意味で探す")).toBeChecked();
    act(() => { window.history.forward(); });
    await waitFor(() => expect(input).toHaveValue("API"));
    expect(screen.getByLabelText("キーワード")).toBeChecked();
  });

  it("現在と同じ URL へ移る操作は履歴を追加も置換もしない", async () => {
    window.history.replaceState(null, "", "/?mode=semantic");
    const push = vi.spyOn(window.history, "pushState");
    const replace = vi.spyOn(window.history, "replaceState");
    /** 同じ条件で通常移動と置換を試すテスト用部品。 */
    function StateProbe(): React.JSX.Element {
      const { state, navigate } = useArticleState();
      return <><button onClick={() => navigate(state)}>同じ条件</button><button onClick={() => navigate(state, true)}>同じ条件で置換</button></>;
    }
    const user = userEvent.setup(); render(<StateProbe />);
    await user.click(screen.getByRole("button", { name: "同じ条件" }));
    await user.click(screen.getByRole("button", { name: "同じ条件で置換" }));
    expect(push).not.toHaveBeenCalled(); expect(replace).not.toHaveBeenCalled();
  });

  it("探し方の選択だけでは検索せず、送信時にキーワードへ切り替える", async () => {
    const fetchMock = mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await screen.findByRole("button", { name: article.title }); const count = listRequests(fetchMock).length;
    await user.click(screen.getByLabelText("キーワード"));
    expect(listRequests(fetchMock)).toHaveLength(count);
    await user.type(screen.getByRole("textbox", { name: "検索語" }), "PostgreSQL{Enter}");
    await waitFor(() => expect(listRequests(fetchMock).at(-1)).toContain("mode=keyword"));
  });

  it("絞り込みを変えると先頭ページへ戻り、詳細を閉じても条件は維持する", async () => {
    window.history.replaceState(null, "", "/?q=DB&mode=semantic&page=2&category=Backend");
    mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await user.click(await screen.findByRole("button", { name: article.title }));
    const dialog = await screen.findByRole("dialog");
    expect(window.location.search).toContain("article=412");
    await user.click(within(dialog).getByRole("button", { name: "閉じる" }));
    expect(window.location.search).toContain("page=2"); expect(window.location.search).toContain("q=DB");
    expect(screen.getByRole("button", { name: article.title })).toHaveFocus();
    await user.selectOptions(screen.getByLabelText("カテゴリ", { selector: "select" }), "Frontend");
    expect(new URLSearchParams(window.location.search).get("page")).toBeNull();
    expect(new URLSearchParams(window.location.search).get("category")).toBe("Frontend");
  });

  it("履歴の戻る・進むで検索語・ページ・詳細を再現する", async () => {
    /** URL の観測結果を表示するテスト用部品。 */
    function StateProbe(): React.JSX.Element {
      const { state, navigate } = useArticleState();
      return <><output>{JSON.stringify(state)}</output><button onClick={() => navigate({ ...state, q: "設計", page: 2, article: 412 })}>状態を変える</button></>;
    }
    const user = userEvent.setup(); render(<StateProbe />);
    await user.click(screen.getByRole("button"));
    expect(screen.getByRole("status")).toHaveTextContent('"article":412');
    act(() => { window.history.back(); });
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent('"article":null'));
    act(() => { window.history.forward(); });
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent('"q":"設計"'));
    expect(screen.getByRole("status")).toHaveTextContent('"page":2');
  });

  it("削除などでページが範囲外でも先頭と前のページへ戻れる", async () => {
    window.history.replaceState(null, "", "/?page=9");
    mockApi((url) => url.includes("/articles?") ? Response.json({ items: [], total: 0, page: 9, per_page: 20 }) : undefined);
    const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    expect(await screen.findByText("このページに記事がありません")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "前へ" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "次へ" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "前へ" }));
    expect(new URLSearchParams(window.location.search).get("page")).toBeNull();
  });
});

describe("一覧と詳細", () => {
  it("検索時だけ重複の操作を出し、展開して初めて取得し各記事を開ける", async () => {
    window.history.replaceState(null, "", "/?q=DB");
    const fetchMock = mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    const toggle = await screen.findByRole("button", { name: /同じ内容の記事 他 2 件/ });
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("duplicates"))).toBe(false);
    await user.click(toggle);
    await user.click(await screen.findByRole("button", { name: "同じ内容の別の記事" }));
    expect(new URLSearchParams(window.location.search).get("article")).toBe("413");
  });

  it("通常一覧は重複の操作と類似度を出さず、日本時間の日付を表示する", async () => {
    mockApi(); renderWithQuery(<ArticlesApp />);
    await screen.findByRole("button", { name: article.title });
    expect(screen.queryByRole("button", { name: /同じ内容の記事/ })).not.toBeInTheDocument();
    expect(screen.getByText("2026-12-23")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
  });

  it("詳細は本文を HTML として解釈せず、Esc と背景クリックで閉じる", async () => {
    mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await user.click(await screen.findByRole("button", { name: article.title }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/<script>/)).toHaveTextContent("<script>alert('表示のみ')</script>");
    expect(dialog.querySelector("script")).toBeNull();
    expect(document.documentElement.style.overflow).toBe("hidden");
    fireEvent(dialog, new Event("cancel", { cancelable: true }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(document.documentElement.style.overflow).not.toBe("hidden");
    await user.click(screen.getByRole("button", { name: article.title }));
    clickBackdrop(await screen.findByRole("dialog"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("本文から背景へドラッグして離しても閉じず、背景で押し始めた場合だけ閉じる", async () => {
    mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await user.click(await screen.findByRole("button", { name: article.title }));
    const dialog = await screen.findByRole("dialog");
    const body = await within(dialog).findByText(/<script>/);
    fireEvent.pointerDown(body);
    fireEvent.click(dialog, { clientX: -1, clientY: -1 });
    expect(dialog).toHaveAttribute("open");
    vi.spyOn(dialog, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 100, 100));
    fireEvent.pointerDown(dialog, { clientX: 50, clientY: 50 });
    fireEvent.click(dialog, { clientX: -1, clientY: -1 });
    expect(dialog).toHaveAttribute("open");
    clickBackdrop(dialog);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("存在しない記事を URL で開くと日本語の説明を出す", async () => {
    window.history.replaceState(null, "", "/?article=999");
    mockApi((url) => url.endsWith("/articles/999") ? Response.json({ error: { code: "not_found", message: "見つかりません" } }, { status: 404 }) : undefined);
    renderWithQuery(<ArticlesApp />);
    expect(await screen.findByRole("heading", { name: "記事が見つかりません" })).toBeInTheDocument();
  });

  it("一覧の取得エラーを表示し、再試行で一覧へ復帰する", async () => {
    let failed = true;
    mockApi((url) => url.includes("/articles?") && failed ? Response.json({ error: { code: "unavailable", message: "一時停止中" } }, { status: 503 }) : undefined);
    const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    expect(await screen.findByRole("alert")).toHaveTextContent("一時停止中");
    failed = false;
    await user.click(screen.getByRole("button", { name: "再試行する" }));
    expect(await screen.findByRole("button", { name: article.title })).toBeInTheDocument();
  });

  it("0 件のときに次の操作を示す", async () => {
    mockApi((url) => url.includes("/articles?") ? Response.json({ items: [], page: 1, per_page: 20, total: 0 }) : undefined);
    renderWithQuery(<ArticlesApp />);
    expect(await screen.findByText("該当する記事がありません")).toBeInTheDocument();
    expect(screen.getByText("言い方を変えるか、絞り込みを外してください。")).toBeInTheDocument();
  });
});

describe("投稿・編集と未保存の確認", () => {
  it("422 の説明を項目下へ出し最初の項目へ移り、入力を保持する", async () => {
    mockApi((_url, options) => options?.method === "POST" ? Response.json({ error: { code: "validation_error", message: "入力を確認してください", fields: [{ name: "author", message: "著者を確認" }, { name: "title", message: "題名を確認" }] } }, { status: 422 }) : undefined);
    const user = userEvent.setup(); renderWithQuery(<ArticleForm categories={categories} authors={authors} onClose={vi.fn()} onSaved={vi.fn()} />);
    await fillNewForm(); await user.click(screen.getByRole("button", { name: "保存する" }));
    expect(await screen.findByText("題名を確認")).toBeInTheDocument();
    expect(screen.getByLabelText(/^題名/)).toHaveFocus();
    expect(screen.getByLabelText(/^題名/)).toHaveValue("新しい記事");
    expect(screen.getByLabelText("著者", { selector: "input" })).toHaveAccessibleDescription("著者を確認");
  });

  it("必須の不備は送信前に示し、最初の題名へフォーカスする", async () => {
    const fetchMock = mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticleForm categories={categories} authors={authors} onClose={vi.fn()} onSaved={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "保存する" }));
    expect(screen.getByLabelText(/^題名/)).toHaveFocus(); expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByLabelText(/^題名/)).toHaveAttribute("aria-invalid", "true");
  });

  it.each(["閉じる", "Esc", "背景"])("未保存の %s 操作で破棄を確認し、やめた場合は入力を残す", async (method) => {
    const onClose = vi.fn(); const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup(); renderWithQuery(<ArticleForm categories={categories} authors={authors} onClose={onClose} onSaved={vi.fn()} />);
    await user.type(screen.getByLabelText(/^題名/), "書きかけ");
    const dialog = screen.getByRole("dialog");
    /** 各終了経路を同じ確認処理へ通す。 */
    function attemptClose(): void {
      if (method === "Esc") fireEvent(dialog, new Event("cancel", { cancelable: true }));
      else if (method === "背景") clickBackdrop(dialog);
      else fireEvent.click(screen.getByRole("button", { name: "閉じる" }));
    }
    attemptClose(); expect(confirm).toHaveBeenCalledTimes(1); expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText(/^題名/)).toHaveValue("書きかけ");
    confirm.mockReturnValue(true); attemptClose(); expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("未保存の Esc を連打して毎回キャンセルしても開いたまま入力と操作を保つ", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup(); mockApi(); renderWithQuery(<ArticlesApp />);
    await user.click(screen.getByRole("button", { name: "記事を書く" }));
    const input = await screen.findByLabelText(/^題名/);
    await user.type(input, "書きかけ");
    const dialog = screen.getByRole<HTMLDialogElement>("dialog");
    pressEscape(dialog); pressEscape(dialog, false); pressEscape(dialog, false);
    expect(confirm).toHaveBeenCalledTimes(3);
    expect(dialog).toHaveAttribute("open"); expect(input).toHaveFocus();
    await user.type(input, "を続ける"); expect(input).toHaveValue("書きかけを続ける");
    confirm.mockReturnValue(true); pressEscape(dialog, false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "記事を書く" })).toHaveFocus();
  });

  it("IME 変換中の Esc は閉じる確認を出さず、予期せぬネイティブ終了は再表示する", async () => {
    const onClose = vi.fn(); const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup(); renderWithQuery(<ArticleForm categories={categories} authors={authors} onClose={onClose} onSaved={vi.fn()} />);
    const input = screen.getByLabelText(/^題名/); await user.type(input, "変換中");
    fireEvent.keyDown(input, { key: "Escape", isComposing: true });
    fireEvent.keyDown(input, { key: "Escape", keyCode: 229 });
    expect(confirm).not.toHaveBeenCalled(); expect(onClose).not.toHaveBeenCalled();
    const dialog = screen.getByRole<HTMLDialogElement>("dialog");
    act(() => { dialog.close(); fireEvent(dialog, new Event("close")); });
    expect(dialog).toHaveAttribute("open");
    expect(input).toHaveValue("変換中");
    expect(document.documentElement.style.overflow).toBe("hidden");
    pressEscape(dialog, false); expect(confirm).toHaveBeenCalledOnce();
  });

  it("変更がある場合だけページ離脱を警告する", async () => {
    const user = userEvent.setup(); const view = renderWithQuery(<ArticleForm categories={categories} authors={authors} onClose={vi.fn()} onSaved={vi.fn()} />);
    const clean = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(clean); expect(clean.defaultPrevented).toBe(false);
    await user.type(screen.getByLabelText(/^題名/), "変更");
    const dirty = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(dirty); expect(dirty.defaultPrevented).toBe(true);
    view.unmount(); const after = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(after); expect(after.defaultPrevented).toBe(false);
  });

  it("保存中の二重送信を止め、未変更の公開日時の秒を保持する", async () => {
    let complete: (response: Response) => void = () => {};
    const fetchMock = mockApi((_url, options) => options?.method === "PUT" ? new Promise<Response>((resolve) => { complete = resolve; }) : undefined);
    const onSaved = vi.fn(); const user = userEvent.setup(); renderWithQuery(<ArticleForm article={article} categories={categories} authors={authors} onClose={vi.fn()} onSaved={onSaved} />);
    await user.dblClick(screen.getByRole("button", { name: "保存する" }));
    expect(fetchMock.mock.calls.filter((call) => call[1]?.method === "PUT")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "保存中" })).toBeDisabled();
    const request = fetchMock.mock.calls[0][1] as RequestInit;
    expect(JSON.parse(String(request.body)).published_at).toBe(article.published_at);
    await act(async () => { complete(Response.json(article)); });
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(article, undefined, undefined, expect.anything()));
  });

  it.each(["保存", "削除"])("%s 中に Esc を連打してもダイアログを閉じない", async (operation) => {
    let complete: (response: Response) => void = () => {};
    mockApi((_url, options) => options?.method === (operation === "保存" ? "PUT" : "DELETE") ? new Promise<Response>((resolve) => { complete = resolve; }) : undefined);
    const onClose = vi.fn(); const confirm = vi.spyOn(window, "confirm"); const user = userEvent.setup();
    renderWithQuery(operation === "保存"
      ? <ArticleForm article={article} categories={categories} authors={authors} onClose={onClose} onSaved={vi.fn()} />
      : <DeleteConfirmation article={article} onClose={onClose} onDeleted={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: `${operation}する` }));
    const dialog = screen.getByRole<HTMLDialogElement>("dialog");
    pressEscape(dialog); pressEscape(dialog, false); pressEscape(dialog, false);
    expect(dialog).toHaveAttribute("open"); expect(onClose).not.toHaveBeenCalled(); expect(confirm).not.toHaveBeenCalled();
    await act(async () => { complete(operation === "保存" ? Response.json(article) : new Response(null, { status: 204 })); });
  });

  it("保存後に一覧と著者を更新し、保存記事の詳細と通知を表示する", async () => {
    const fetchMock = mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await screen.findByRole("button", { name: article.title });
    await user.click(screen.getByRole("button", { name: "記事を書く" })); await fillNewForm();
    await user.click(screen.getByRole("button", { name: "保存する" }));
    expect(await screen.findByText("保存しました")).toBeInTheDocument();
    expect(new URLSearchParams(window.location.search).get("article")).toBe("412");
    expect(await screen.findByRole("heading", { name: "新しい記事" })).toBeInTheDocument();
    expect(listRequests(fetchMock).length).toBeGreaterThan(1);
    expect(fetchMock.mock.calls.filter((call) => String(call[0]).endsWith("/authors")).length).toBeGreaterThan(1);
  });

  it.each(["閉じる", "別の記事"])("保存通知は %s 操作で消え、履歴で保存記事に戻っても再表示しない", async (operation) => {
    mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await screen.findByRole("button", { name: article.title });
    await user.click(screen.getByRole("button", { name: "記事を書く" })); await fillNewForm();
    await user.click(screen.getByRole("button", { name: "保存する" }));
    await screen.findByText("保存しました");
    if (operation === "閉じる") await user.click(screen.getByRole("button", { name: "閉じる" }));
    else act(() => { window.history.pushState(null, "", "/?mode=semantic&article=413"); window.dispatchEvent(new PopStateEvent("popstate")); });
    expect(screen.queryByText("保存しました")).not.toBeInTheDocument();
    act(() => { window.history.back(); });
    await waitFor(() => expect(new URLSearchParams(window.location.search).get("article")).toBe("412"));
    expect(screen.queryByText("保存しました")).not.toBeInTheDocument();
  });

  it.each(["保存", "削除"])("%s 通知は5秒後に消え、再表示されない", async (operation) => {
    mockApi(); const user = userEvent.setup(); const timers = vi.spyOn(window, "setTimeout");
    renderWithQuery(<ArticlesApp />);
    await user.click(await screen.findByRole("button", { name: article.title }));
    if (operation === "保存") {
      await user.click(screen.getByRole("button", { name: "編集する" }));
      await user.click(screen.getByRole("button", { name: "保存する" }));
    } else {
      await user.click(screen.getByRole("button", { name: "削除する" }));
      await user.click(within(screen.getByRole("dialog", { name: "記事を削除しますか" })).getByRole("button", { name: "削除する" }));
    }
    await screen.findByText(`${operation}しました`);
    const timer = [...timers.mock.calls].reverse().find((call) => call[1] === 5000);
    expect(timer).toBeDefined();
    act(() => { if (typeof timer?.[0] === "function") timer[0](); });
    expect(screen.queryByText(`${operation}しました`)).not.toBeInTheDocument();
  });
});

describe("削除確認", () => {
  it("分類記号と題名を示し、やめるを初期フォーカスにして取消時には削除しない", async () => {
    const fetchMock = mockApi(); const onClose = vi.fn(); const user = userEvent.setup(); renderWithQuery(<DeleteConfirmation article={article} onClose={onClose} onDeleted={vi.fn()} />);
    expect(screen.getByText("BE-0412")).toBeInTheDocument(); expect(screen.getByText(article.title)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "やめる" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "やめる" })); expect(onClose).toHaveBeenCalledOnce(); expect(fetchMock).not.toHaveBeenCalled();
  });

  it("削除失敗をダイアログ内に出して再操作できる", async () => {
    mockApi(() => Response.json({ error: { code: "unavailable", message: "削除できませんでした" } }, { status: 503 }));
    const onDeleted = vi.fn(); const user = userEvent.setup(); renderWithQuery(<DeleteConfirmation article={article} onClose={vi.fn()} onDeleted={onDeleted} />);
    await user.click(screen.getByRole("button", { name: "削除する" }));
    expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent("削除できませんでした");
    expect(onDeleted).not.toHaveBeenCalled(); expect(screen.getByRole("button", { name: "削除する" })).toBeEnabled();
  });

  it("削除成功で詳細を閉じて一覧を更新し、aria-live で通知する", async () => {
    const fetchMock = mockApi(); const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await user.click(await screen.findByRole("button", { name: article.title }));
    await user.click(await screen.findByRole("button", { name: "削除する" }));
    const confirmation = screen.getByRole("dialog", { name: "記事を削除しますか" });
    await user.click(within(confirmation).getByRole("button", { name: "削除する" }));
    const message = await screen.findByText("削除しました"); expect(message.closest('[aria-live="polite"]')).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(new URLSearchParams(window.location.search).get("article")).toBeNull();
    expect(fetchMock.mock.calls.filter((call) => call[1]?.method === "DELETE")).toHaveLength(1);
    expect(listRequests(fetchMock).length).toBeGreaterThan(1);
    expect(document.documentElement.style.overflow).not.toBe("hidden");
  });

  it("削除後の一覧取得が応答待ちでも通知し、記事を書くボタンへ先にフォーカスを戻す", async () => {
    let requests = 0;
    let complete: (response: Response) => void = () => {};
    mockApi((url) => url.includes("/articles?") && ++requests > 1 ? new Promise<Response>((resolve) => { complete = resolve; }) : undefined);
    const user = userEvent.setup(); renderWithQuery(<ArticlesApp />);
    await user.click(await screen.findByRole("button", { name: article.title }));
    await user.click(await screen.findByRole("button", { name: "削除する" }));
    await user.click(within(screen.getByRole("dialog", { name: "記事を削除しますか" })).getByRole("button", { name: "削除する" }));
    expect(await screen.findByText("削除しました")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "記事を書く" })).toHaveFocus();
    expect(screen.getByRole("region", { name: "記事一覧" })).toHaveAttribute("aria-busy", "true");
    await act(async () => { complete(Response.json({ items: [], total: 0, page: 1, per_page: 20 })); });
  });
});

describe("目録の表示指定", () => {
  it("抜粋は通常2行・720px未満3行に制限し、記事行の上下余白を16pxに収める", () => {
    const style = document.createElement("style");
    style.textContent = readFileSync("src/features/articles/components/articles.module.css", "utf8");
    document.head.append(style);
    try {
      const rules = Array.from(style.sheet?.cssRules ?? []);
      const excerpt = rules.find((rule): rule is CSSStyleRule => rule instanceof CSSStyleRule && rule.selectorText === ".excerpt");
      const row = rules.find((rule): rule is CSSStyleRule => rule instanceof CSSStyleRule && rule.selectorText === ".row");
      expect(excerpt?.style.getPropertyValue("-webkit-line-clamp")).toBe("2");
      expect(excerpt?.style.overflow).toBe("hidden");
      expect(row?.style.padding).toBe("16px 20px");
      const mobile = rules.find((rule): rule is CSSMediaRule => rule instanceof CSSMediaRule && rule.conditionText === "(max-width: 719px)");
      const mobileExcerpt = Array.from(mobile?.cssRules ?? []).find((rule): rule is CSSStyleRule => rule instanceof CSSStyleRule && rule.selectorText === ".excerpt");
      expect(mobileExcerpt?.style.getPropertyValue("-webkit-line-clamp")).toBe("3");
    } finally { style.remove(); }
  });

  it("製品アイコンと製品名を同じ行に置き、副題は次の行に配置する", () => {
    mockApi(); renderWithQuery(<ArticlesApp />);
    const heading = screen.getByRole("heading", { name: "TechInsight" });
    const brand = heading.parentElement;
    expect(heading.previousElementSibling?.tagName.toLowerCase()).toBe("svg");
    expect(heading.nextElementSibling).toHaveTextContent("技術記事の目録");
    const style = document.createElement("style");
    style.textContent = readFileSync("src/features/articles/components/articles.module.css", "utf8");
    document.head.append(style);
    try {
      const rules = Array.from(style.sheet?.cssRules ?? []);
      const brandRule = rules.find((rule): rule is CSSStyleRule => rule instanceof CSSStyleRule && rule.selectorText === ".brand");
      const subtitle = rules.find((rule): rule is CSSStyleRule => rule instanceof CSSStyleRule && rule.selectorText === ".brand p");
      expect(brand?.children).toHaveLength(3);
      expect(brandRule?.style.display).toBe("grid");
      expect(brandRule?.style.alignItems).toBe("center");
      expect(subtitle?.style.gridColumn).toBe("2");
    } finally { style.remove(); }
  });
});
