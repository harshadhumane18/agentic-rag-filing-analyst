import type { Metadata } from "next";
import { JetBrains_Mono, Public_Sans, Source_Serif_4 } from "next/font/google";
import type { ReactNode } from "react";

import "./globals.css";
import { Providers } from "./providers";

const sans = Public_Sans({ subsets: ["latin"], variable: "--font-public-sans", display: "swap" });
const serif = Source_Serif_4({ subsets: ["latin"], variable: "--font-source-serif", display: "swap" });
const mono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains", display: "swap" });

export const metadata: Metadata = {
  title: "Filing Analyst",
  description: "Verified, cited answers from SEC filings and your team's notes.",
};

const CONTRACT = `<!-- impeccable direction cbe155d7
THESIS: an answer is a marked-up filing: every figure carries its tick and its source; refuses the chat-bubble assistant.
OWN-WORLD: the analyst's annotated 10-K: white sheets on a cool desk, Public Sans for the apparatus, Source Serif for the text, marker yellow reserved for evidence, auditor green for verified, red pencil for removed, annotation blue for private notes.
FIRST VIEWPORT: a sheet with the question as its heading, verified claims with numbered citations, and the working papers (agent steps) alongside.
SIGNATURE: a citation opens the passage with its span swept in marker.
RISK: reading as a PDF; held off by product chrome and familiar controls. -->`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${serif.variable} ${mono.variable}`}>
      <body>
        <div hidden dangerouslySetInnerHTML={{ __html: CONTRACT }} />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
