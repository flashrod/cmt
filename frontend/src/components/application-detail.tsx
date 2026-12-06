"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import { ArrowLeft, AlertTriangle, FileText, ShieldCheck, Timer, User, Clock } from "lucide-react"

import {
  Button,
  buttonVariants,
} from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import {
  api,
  cnResultBadge,
  decisionLabel,
  decisionVariant,
  type Application,
  type Draft,
  type RuleCheck,
} from "@/lib/api"
import { Toaster } from "@/components/ui/sonner"
import { toast } from "sonner"

interface ApplicationDetailProps {
  id: string
}

export function ApplicationDetail({ id }: ApplicationDetailProps) {
  const [application, setApplication] = useState<Application | null>(null)
  const [ruleChecks, setRuleChecks] = useState<RuleCheck[]>([])
  const [draft, setDraft] = useState<Draft | null>(null)
  const [decision, setDecision] = useState<{ decision: string; version: number } | null>(null)
  const [history, setHistory] = useState<Array<{ changed_at: string; previous_decision: string | null; decision: string; decided_by: string }>>([])
  const [reviewerName, setReviewerName] = useState("")
  const [selectedDecision, setSelectedDecision] = useState<"book_induction" | "ask_more_info" | "decline" | null>(null)
  const [reason, setReason] = useState("")
  const [note, setNote] = useState("")
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await api.getApplication(id)
      setApplication(data.application)
      setRuleChecks(data.rule_checks || [])
      setDraft(data.draft || null)
      if (data.decision) {
        setDecision({ decision: data.decision.decision, version: data.decision.version })
        setSelectedDecision(data.decision.decision as any)
        setReviewerName(data.decision.decided_by || "")
      }
      setHistory(
        (data.history || []).map((h: any) => ({
          changed_at: h.changed_at,
          previous_decision: h.previous_decision,
          decision: h.decision,
          decided_by: h.decided_by,
        })),
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load application")
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    load()
  }, [load])

  const checksByArea = useMemo(() => {
    const map = new Map<string, RuleCheck[]>()
    for (const check of ruleChecks) {
      const arr = map.get(check.area_id) || []
      arr.push(check)
      map.set(check.area_id, arr)
    }
    return map
  }, [ruleChecks])

  const areaIds = useMemo(
    () => application?.requested_areas || [],
    [application?.requested_areas],
  )

  const allPass =
    ruleChecks.length > 0 &&
    ruleChecks.every((c) => c.result === "pass")
  const hasFail = ruleChecks.some((c) => c.result === "fail")
  const hasUnclear = ruleChecks.some((c) => c.result === "unclear")

  const declineRequiresReason = selectedDecision === "decline"
  const isValid =
    !!selectedDecision &&
    reviewerName.trim().length > 0 &&
    (!declineRequiresReason || reason.trim().length > 0)

  const saveDecision = async () => {
    if (!isValid) return
    setSaving(true)
    try {
      const result = await api.saveDecision(id, {
        decision: selectedDecision!,
        reason: declineRequiresReason ? reason.trim() : null,
        note: note.trim() || null,
        decided_by: reviewerName.trim(),
        version: decision ? decision.version : 0,
      })
      setDecision({ decision: result.decision.decision, version: result.decision.version })
      setHistory(
        (result.history as any[]).map((h: any) => ({
          changed_at: h.changed_at,
          previous_decision: h.previous_decision,
          decision: h.decision,
          decided_by: h.decided_by,
        })),
      )
      setReason("")
      setNote("")
      toast.success("Decision saved")
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to save decision",
      )
      toast.error("Failed to save decision")
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px]">
        <p className="text-muted-foreground">Loading application…</p>
      </div>
    )
  }

  if (error) {
    return (
      <div className="rounded-md border border-destructive/50 bg-destructive/20 p-6 text-center">
        <AlertTriangle className="mx-auto h-6 w-6 text-destructive mb-2" />
        <h2 className="text-sm font-medium text-destructive">{error}</h2>
        <Button variant="outline" size="sm" onClick={load}>
          Try again
        </Button>
      </div>
    )
  }

  if (!application) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px]">
        <p className="text-muted-foreground">Application not found.</p>
      </div>
    )
  }

  const submittedDate = new Date(application.submitted_at).toLocaleString()

  return (
    <div className="space-y-6">
      <Toaster />
      <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Application {application.application_id}
          </h1>
          <p className="text-muted-foreground">
            {application.channel} channel &bull; submitted {submittedDate}
          </p>
        </div>
        <div className="flex items-end gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              window.location.href = "/application/"
            }}
          >
            <ArrowLeft className="mr-2 h-4 w-4" /> Back to list
          </Button>
        </div>
      </div>

      {/* Section 1: Application */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between py-3">
          <CardTitle className="flex items-center gap-2 text-sm font-medium">
            <FileText className="h-4 w-4" />
            Application
          </CardTitle>
          <div className="flex items-center gap-1">
            <span className="text-xs font-medium text-muted-foreground">Channel:</span>
            <Badge variant="outline">{application.channel}</Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Application ID</p>
              <p className="font-mono text-sm">{application.application_id}</p>
            </div>
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Applicant name</p>
              <p className="text-sm">{application.applicant.name}</p>
            </div>
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Email</p>
              <p className="text-sm">{application.applicant.email || "—"}</p>
            </div>
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Phone</p>
              <p className="text-sm">{application.applicant.phone || "—"}</p>
            </div>
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Date of birth</p>
              <p className="text-sm">
                {application.applicant.date_of_birth || "—"}
              </p>
            </div>
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Stated age</p>
              <p className="text-sm">
                {application.applicant.stated_age !== null &&
                application.applicant.stated_age !== undefined
                  ? application.applicant.stated_age
                  : "—"}
              </p>
            </div>
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Guardian</p>
              <p className="text-sm">
                {application.guardian?.name || "—"}
              </p>
            </div>
            <div className="bg-muted p-3 rounded-lg">
              <p className="text-xs text-muted-foreground">Emergency contact</p>
              <p className="text-sm">
                {application.emergency_contact?.name || "—"}
              </p>
            </div>
          </div>

          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">
              Requested areas
            </p>
            <div className="flex flex-wrap gap-2">
              {application.requested_areas.map((area) => (
                <Badge key={area} variant="secondary">
                  {area}
                </Badge>
              ))}
            </div>
          </div>

          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">
              Availability notes
            </p>
            <p className="text-sm whitespace-pre-wrap break-words">
              {application.availability?.notes || "—"}
            </p>
          </div>

          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">
              Experience
            </p>
            <p className="text-sm whitespace-pre-wrap break-words">
              {application.experience || "—"}
            </p>
          </div>

          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">
              Project idea
            </p>
            <p className="text-sm whitespace-pre-wrap break-words">
              {application.project_idea || "—"}
            </p>
          </div>

          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">
              Inductions on record
            </p>
            {application.inductions?.length ? (
              <ul className="text-sm space-y-1 list-disc list-inside text-muted-foreground">
                {application.inductions.map((ind, i) => (
                  <li key={i}>
                    {ind.induction} completed {ind.completed_on}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">None on record.</p>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Section 2: Rule results */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between py-3">
          <CardTitle className="flex items-center gap-2 text-sm font-medium">
            <ShieldCheck className="h-4 w-4" />
            Rule results (from code)
          </CardTitle>
          <div className="flex items-center gap-1">
            <Badge
              variant={
                hasFail ? "destructive" : hasUnclear ? "outline" : "secondary"
              }
            >
              {hasFail ? "Has failures" : hasUnclear ? "Has unclear" : "All pass"}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {areaIds.length === 0 ? (
            <p className="text-sm text-muted-foreground">No areas requested.</p>
          ) : (
            areaIds.map((areaId: string) => {
              const checks = checksByArea.get(areaId) || []
              return (
                <div key={areaId} className="border rounded-lg overflow-hidden">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead className="w-48">{areaId}</TableHead>
                        <TableHead className="w-24">Check</TableHead>
                        <TableHead className="w-20">Result</TableHead>
                        <TableHead>Detail</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {checks.map((check: RuleCheck) => (
                        <TableRow key={`${areaId}-${check.check}`}>
                          <TableCell colSpan={2}>
                            <span className="text-muted-foreground text-xs">
                              {check.check.replace(/_/g, " ")}
                            </span>
                          </TableCell>
                          <TableCell>
                            <span className={cnResultBadge(check.result)}>
                              {check.result}
                            </span>
                          </TableCell>
                          <TableCell className="text-sm text-muted-foreground">
                            {check.detail}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )
            })
          )}
        </CardContent>
      </Card>

      {/* Section 3: AI draft */}
      <Card className="border-l-4 border-blue-500">
        <CardHeader className="flex flex-row items-center justify-between py-3">
          <CardTitle className="flex items-center gap-2 text-sm font-medium">
            <Timer className="h-4 w-4" />
            AI draft &mdash; not a decision
          </CardTitle>
          <div className="flex items-center gap-2 text-xs">
            <Badge variant="outline">
              Drafted by: {draft?.drafted_by || "—"}
            </Badge>
            {draft?.model && (
              <Badge variant="secondary">
                {draft.model}
              </Badge>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {draft?.tags.length ? (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">
                Tags
              </p>
              <div className="flex flex-wrap gap-2">
                {draft.tags.map((tag) => (
                  <Badge key={tag} variant="secondary">
                    {tag.replace(/_/g, " ")}
                  </Badge>
                ))}
              </div>
            </div>
          ) : null}

          {draft?.summary && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">
                Summary
              </p>
              <p className="text-sm italic">{draft.summary}</p>
            </div>
          )}

          {draft?.suggested_areas?.length && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">
                Suggested areas
              </p>
              <div className="flex flex-wrap gap-2">
                {draft.suggested_areas.map((sa) => (
                  <Badge key={sa.area_id} variant="outline">
                    {sa.area_id}
                  </Badge>
                ))}
              </div>
            </div>
          )}

          {draft?.evidence?.length && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">
                Evidence
              </p>
              <ul className="text-sm space-y-2 list-disc list-inside text-muted-foreground">
                {draft.evidence.map((e, i) => (
                  <li key={i}>
                    <span className="font-mono text-xs text-foreground">
                      {`${e.field}: `}
                    </span>
                    “{e.quote}”
                  </li>
                ))}
              </ul>
            </div>
          )}

          {draft?.questions_for_staff?.length && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">
                Questions for staff
              </p>
              <ul className="text-sm space-y-2 list-disc list-inside text-muted-foreground">
                {draft.questions_for_staff.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ul>
            </div>
          )}

          {draft?.review_reasons?.length && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">
                Review reasons
              </p>
              <ul className="text-sm space-y-1 list-disc list-inside text-amber-700 dark:text-amber-400">
                {draft.review_reasons.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          )}

          {!draft && (
            <div className="rounded-md border border-dashed p-4 text-center">
              <p className="text-sm text-muted-foreground">No draft available.</p>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Decision form */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between py-3">
          <CardTitle className="flex items-center gap-2 text-sm font-medium">
            <User className="h-4 w-4" />
            Record decision
          </CardTitle>
          {decision && (
            <Badge variant={decisionVariant(decision.decision)}>
              {decisionLabel(decision.decision)} (v{decision.version})
            </Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <RadioGroup
              value={selectedDecision}
              onValueChange={setSelectedDecision}
              className="grid w-full gap-2"
            >
              <RadioGroupItem value="book_induction" id="rg-book_induction">
                Book induction
              </RadioGroupItem>
              <RadioGroupItem value="ask_more_info" id="rg-ask_more_info">
                Ask for more info
              </RadioGroupItem>
              <RadioGroupItem value="decline" id="rg-decline">
                Decline
              </RadioGroupItem>
            </RadioGroup>

            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                Reviewer name
              </label>
              <Input
                placeholder="Your name"
                value={reviewerName}
                onChange={(e) => setReviewerName(e.target.value)}
              />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                Reason
              </label>
              <Input
                placeholder="Reason for this decision"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
              {declineRequiresReason && !reason.trim() && (
                <p className="text-xs text-destructive">
                  Reason is required for decline
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Note (optional)
            </label>
            <Textarea
              placeholder="Additional context for the decision"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={2}
            />
          </div>

          <p className="text-xs text-muted-foreground">
            No decision is pre-selected. The draft is a suggestion only; this
            form records your own decision.
          </p>

          <Button
            onClick={saveDecision}
            disabled={saving || !isValid}
            className="w-full"
          >
            {saving ? "Saving…" : "Save decision"}
          </Button>
        </CardContent>

        {history.length > 0 && (
          <CardFooter className="border-t pt-4">
            <CardTitle className="text-xs font-medium text-muted-foreground mb-2">
              History
            </CardTitle>
            <div className="space-y-2">
              {history.map((h, i) => (
                <div key={i} className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>
                    {h.changed_at} &mdash; {h.decision}
                    {h.previous_decision && ` (from ${h.previous_decision})`}
                  </span>
                  <span>{h.decided_by}</span>
                </div>
              ))}
            </div>
          </CardFooter>
        )}
      </Card>
    </div>
  )
}
