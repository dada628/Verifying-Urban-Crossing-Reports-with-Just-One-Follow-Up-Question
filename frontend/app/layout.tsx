import "leaflet/dist/leaflet.css";
import "./globals.css";
import "./desk.css";
import "./map-mode.css";
import "./custom.css";
import "./presentation.css";
import "./guide.css";
import "./field.css";
import "./atlas.css";
import "./atlas-map.css";
import "./atlas-intake.css";
import type { ReactNode } from "react";

export const metadata = { title: "只补问一句 · 城市过街设施报错高可信核验工作台" };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
