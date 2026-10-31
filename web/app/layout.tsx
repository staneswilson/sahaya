import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Sahaya",
  description: "Cited disaster guidance for Kerala in Malayalam and English",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
