import { cn } from "cn"

type Decision =
  | "book_induction"
  | "ask_more_info"
  | "decline"
  | null

export interface Draft {
  application_id: string
  tags: string[]
  summary: string
  suggested_areas: { area_id: string; reason: string }[]
  evidence: { field: string; quote: string }[]
  questions_for_staff: string[]
  needs_review: boolean
  review_reasons: string[]
  drafted_by: string
  model: string
}

export interface RuleCheck {
  area_id: string
  check: string
  result: "pass" | "fail" | "unclear"
  detail: string
}

export interface Application {
  application_id: string
  submitted_at: string
  channel: string
  applicant: {
    name: string
    email: string
    phone: string
    date_of_birth: string
    stated_age?: number | null
  }
  guardian: { name: string } | null
  requested_areas: string[]
  availability: {
    timezone: string
    windows: Array<{ day: string; from: string; to: string }>
    notes: string
  }
  experience: string
  project_idea: string
  inductions: Array<{ induction: string; completed_on: string }>
  emergency_contact: {
    name: string
    phone: string
    relationship: string
  }
}

export interface ListItem {
  application_id: string
  applicant_name: string
  requested_areas: string[]
  channel: string
  submitted_at: string
  needs_review: boolean
  rule_counts: { pass: number; fail: number; unclear: number }
  decision: Decision
  decided_by: string | null
  decided_at: string | null
  version: number
}

export interface DecisionPayload {
  application_id: string
  decision: "book_induction" | "ask_more_info" | "decline"
  reason: string | null
  note: string | null
  decided_by: string
  updated_at: string
  version: number
  previous_decision: string | null
}

async function request(path: string, init?: RequestInit): Promise<any> {
  const res = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    ...init,
  })
  if (!res.ok) {
    const text = (await res.text().catch(() => "")) || ""
    throw new Error(text || `Request failed: ${res.status}`)
  }
  const text = await res.text()
  return text ? JSON.parse(text) : null
}

export const api = {
  getMeta: () => request("/api/meta"),

  getAreas: () => request("/api/areas"),

  listApplications: (params?: URLSearchParams) => {
    const qs = params ? `?${params.toString()}` : ""
    return request(`/api/applications${qs}`) as Promise<{
      items: ListItem[]
      page: number
      page_size: number
      total: number
      pages: number
      sort: string
    }>
  },

  getApplication: (id: string) =>
    request(`/api/applications/${encodeURIComponent(id)}`) as Promise<{
      application: Application
      rule_checks: RuleCheck[]
      draft: Draft | null
      decision: DecisionPayload | null
      history: Array<{
        application_id: string
        decision: string
        reason: string | null
        note: string | null
        decided_by: string
        changed_at: string
        previous_decision: string | null
        version: number
      }>
    }>,

  saveDecision: (
    id: string,
    body: {
      decision: "book_induction" | "ask_more_info" | "decline"
      reason?: string | null
      note?: string | null
      decided_by: string
      version: number
    },
  ) =>
    request(`/api/applications/${encodeURIComponent(id)}/decision`, {
      method: "PUT",
      body: JSON.stringify(body),
    }) as Promise<{ decision: DecisionPayload; history: unknown[] }>,

  decisionsCsvUrl: () => "/api/decisions.csv",
}

export function resultBadgeVariant(result: string) {
  switch (result) {
    case "pass":
      return "secondary"
    case "fail":
      return "destructive"
    case "unclear":
      return "outline"
    default:
      return "outline"
  }
}

export function cnResultBadge(result: string) {
  const base =
    "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border"
  switch (result) {
    case "pass":
      return cn(base, "bg-green-50 text-green-700 border-green-200")
    case "fail":
      return cn(base, "bg-red-50 text-red-700 border-red-200")
    case "unclear":
      return cn(base, "bg-amber-50 text-amber-700 border-amber-200")
    default:
      return cn(base, "bg-muted text-muted-foreground border-border")
  }
}

export function decisionLabel(decision: string | null) {
  switch (decision) {
    case "book_induction":
      return "Book induction"
    case "ask_more_info":
      return "Ask for more info"
    case "decline":
      return "Decline"
    default:
      return "Undecided"
  }
}

export function decisionVariant(decision: string | null) {
  switch (decision) {
    case "book_induction":
      return "secondary"
    case "ask_more_info":
      return "outline"
    case "decline":
      return "destructive"
    default:
      return "outline"
  }
}
