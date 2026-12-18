import "@openuidev/react-ui/defaults.css";
import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Invoice Reader — Operations & Live Dashboards",
  description:
    "Upload, validate, and review GST invoices alongside live AI-generated spending dashboards powered by OpenUI and Gemini.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
