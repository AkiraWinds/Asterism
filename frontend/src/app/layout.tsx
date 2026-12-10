import type { Metadata } from "next";
import { Inter, Newsreader, Source_Serif_4, Geist_Mono } from "next/font/google";
import "./globals.css";
import { NavBar } from "@/components/NavBar";
import { FontScaleProvider } from "@/components/FontScaleProvider";

const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

// Editorial serif for titles, list titles and agent replies.
const newsreader = Newsreader({
  variable: "--font-newsreader",
  subsets: ["latin"],
  style: ["normal", "italic"],
  axes: ["opsz"],
});

// A sturdier reading serif: clearer than Newsreader at text sizes on dark.
const sourceSerif = Source_Serif_4({
  variable: "--font-source-serif",
  subsets: ["latin"],
  style: ["normal", "italic"],
  axes: ["opsz"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Asterism",
  description:
    "A local-first personal knowledge base with an agent inside, built around a knowledge graph.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${inter.variable} ${newsreader.variable} ${sourceSerif.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="flex h-full flex-col">
        <FontScaleProvider>
          <NavBar />
          <div className="flex min-h-0 flex-1 flex-col">{children}</div>
        </FontScaleProvider>
      </body>
    </html>
  );
}
