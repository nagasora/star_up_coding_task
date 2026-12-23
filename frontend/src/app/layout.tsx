import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@fontsource/biz-udpgothic/400.css";
import "@fontsource/biz-udpgothic/700.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/500.css";
import "./globals.css";
import { Providers } from "./providers";

export const metadata: Metadata = { title: "TechInsight | 技術記事の目録", description: "社内の技術記事を意味やキーワードで探し、読み、記録するための技術記事の目録。" };

/** 日本語の文書と共通のデータ取得環境を用意する。 */
export default function RootLayout({ children }: { children: ReactNode }): React.JSX.Element {
  return <html lang="ja"><body><Providers>{children}</Providers></body></html>;
}
