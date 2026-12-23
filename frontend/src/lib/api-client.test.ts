import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "./api-client";

afterEach(() => { vi.unstubAllGlobals(); });

describe("同一オリジンの API クライアント", () => {
  it("JSON を読み取り /api/v1 の同じオリジンだけを呼ぶ", async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({ id: 1 })); vi.stubGlobal("fetch", fetchMock);
    expect(await apiRequest<{ id: number }>("/articles/1")).toEqual({ id: 1 });
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/articles/1", expect.objectContaining({ headers: expect.objectContaining({ Accept: "application/json" }) }));
  });
  it("保存の JSON ヘッダーを付け、204 の削除成功では JSON を読まない", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 })); vi.stubGlobal("fetch", fetchMock);
    await expect(apiRequest<void>("/articles/1", { method: "DELETE", body: "{}" })).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ headers: expect.objectContaining({ "Content-Type": "application/json" }) }));
  });
  it("422 の項目・コード・説明・状態を型付き例外で保つ", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ error: { code: "validation_error", message: "確認してください", fields: [{ name: "title", message: "必須" }, null, {}] } }, { status: 422 })));
    await expect(apiRequest("/articles")).rejects.toMatchObject({ name: "ApiError", status: 422, code: "validation_error", message: "確認してください", fields: [{ name: "title", message: "必須" }] });
  });
  it.each([404, 500, 503])("HTTP %s を統一形式の例外にする", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ error: { code: "failure", message: "失敗" } }, { status })));
    await expect(apiRequest("/articles")).rejects.toMatchObject({ status, code: "failure", fields: [] });
  });
  it("中継先停止などの HTML 応答を型付き例外にする", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>Bad Gateway</html>", { status: 502 })));
    await expect(apiRequest("/articles")).rejects.toMatchObject({ status: 502, code: "invalid_response" });
  });
  it("成功ステータスでも非 JSON 応答を型付き例外にする", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("not-json")));
    await expect(apiRequest("/articles")).rejects.toBeInstanceOf(ApiError);
  });
  it("形の異なるエラー JSON に安全な説明を付ける", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ detail: "private backend trace" }, { status: 500 })));
    await expect(apiRequest("/articles")).rejects.toMatchObject({ code: "http_error", status: 500 });
  });
  it("通信失敗を HTTP エラーと区別できる例外にする", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(apiRequest("/articles")).rejects.toMatchObject({ name: "ApiError", code: "network_error", status: 0 });
  });
});
