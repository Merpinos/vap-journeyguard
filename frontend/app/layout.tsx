import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { ReactNode } from "react";

import "./globals.css";
import { Providers } from "./providers";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });
const jetbrainsMono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains-mono" });

export const metadata: Metadata = {
  title: "VAP JourneyGuard — AI Hospital Receptionist Reliability Console",
  description:
    "Patient journey reliability, failure simulation lab, and deterministic recovery console for Team VAP.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${jetbrainsMono.variable}`}>
      <body className="min-h-screen antialiased bg-[#F3F8FD] text-[#101828]">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
