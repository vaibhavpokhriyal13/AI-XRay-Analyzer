import { Html, Head, Main, NextScript } from 'next/document';

export default function Document() {
  return (
    <Html lang="en" className="overflow-x-clip">
      <Head>
        <meta charSet="utf-8" />
        <meta name="theme-color" content="#f8f6f2" />
        <link rel="icon" type="image/svg+xml" href="/favicon.svg?v=2" />
        <link rel="icon" type="image/x-icon" href="/favicon.ico?v=2" />
        <link rel="shortcut icon" href="/favicon.ico?v=2" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Host+Grotesk:wght@400;500&family=Instrument+Serif:ital@0;1&family=Atkinson+Hyperlegible+Mono:wght@400;500&display=swap" />
      </Head>
      <body className="overflow-x-clip">
        <Main />
        <NextScript />
      </body>
    </Html>
  );
}
