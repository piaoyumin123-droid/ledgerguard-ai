import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "LedgerGuard — Multimodal 3-Way AP Reconciliation Agent",
  description:
    "Powered by Nebius Token Factory (NVIDIA Nemotron-3.5-Super-VL), Tavily real-time grounding, and Composio human-in-the-loop RPA.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-slate-950 text-slate-100 antialiased selection:bg-teal-500/30">
        {children}
      </body>
    </html>
  );
}
