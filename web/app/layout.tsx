import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "Dota Coach", referrer: "no-referrer" };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

/** Sets the theme before the first paint so the page never flashes. */
const theme = `try{document.documentElement.dataset.theme=localStorage.theme||(matchMedia("(prefers-color-scheme: light)").matches?"light":"dark")}catch(e){}`;

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: theme }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
