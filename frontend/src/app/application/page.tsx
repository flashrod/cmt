"use client"

import { useEffect, useState } from "react"
import { ApplicationList } from "@/components/application-list"
import { ApplicationDetail } from "@/components/application-detail"

export default function ApplicationPage() {
  const [searchParams, setSearchParams] = useState<URLSearchParams | null>(null)

  useEffect(() => {
    if (typeof window !== "undefined") {
      setSearchParams(new URLSearchParams(window.location.search))
    }
  }, [])

  if (searchParams === null) {
    return null
  }

  const id = searchParams.get("id")

  if (id) {
    return <ApplicationDetail id={id} />
  }

  return <ApplicationList />
}
