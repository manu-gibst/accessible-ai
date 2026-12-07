import type { Metadata, Viewport } from 'next';
import Script from 'next/script';
import '@fontsource-variable/plus-jakarta-sans';
import '@fontsource-variable/dm-sans';
import '@fontsource-variable/jetbrains-mono';
import './globals.css';

export const metadata: Metadata = {
  title: 'ClearLens AI',
  description:
    'High-contrast accessible mobile AI interface with camera capture and AI answers.',
  robots: { index: false, follow: false },
  icons: { icon: 'data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 32 32%22%3E%3Crect width=%2232%22 height=%2232%22 rx=%228%22 fill=%22%23FACC15%22/%3E%3Ccircle cx=%2216%22 cy=%2216%22 r=%226%22 fill=%22%23090A0D%22/%3E%3C/svg%3E' },
};

export const viewport: Viewport = {
  themeColor: '#090A0D',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className="dark"
    >
      <head>
        {/* KaTeX styles for math in answers; served by the app itself. */}
        <link rel="stylesheet" href="/vendor/katex.min.css" />
      </head>
      <body
        suppressHydrationWarning
        className="min-h-dvh bg-[#090A0D] font-[family-name:var(--font-sans)] text-[#F8FAFC] antialiased selection:bg-[#FACC15] selection:text-[#090A0D]"
      >
        {children}
        {/* Markdown + math renderer shared with the rest of the app. */}
        <Script src="/vendor/answer-renderer.js" strategy="afterInteractive" />
      </body>
    </html>
  );
}
