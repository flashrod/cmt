import type { Metadata } from "next"
import React from "react"
import "./globals.css"

export const metadata: Metadata = {
  title: "Brasswork Makerspace — Application Review",
  description: "Review application drafts and record decisions.",
}

export default function RootLayout({
  children,
}: React.PropsWithChildren) {
  return (
    <html lang="en">
      <body className="min-h-full bg-background text-foreground">{children}</body>
    </html>
  )
}
