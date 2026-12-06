"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import { ArrowUpDown, Filter, List, Search, User, Clock } from "lucide-react"

import {
  Button,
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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { cn } from "@/lib/utils"
import {
  api,
  cnResultBadge,
  decisionLabel,
  decisionVariant,
  type ListItem,
} from "@/lib/api"

const AREA_FILTER_ALL = ""
const STATUS_FILTER_ALL = ""
const RESULT_FILTER_ALL = ""

export function ApplicationList() {
  const [items, setItems] = useState<ListItem[]>([])
  const [areas, setAreas] = useState<string[]>([])
  const [areaFilter, setAreaFilter] = useState(AREA_FILTER_ALL)
  const [statusFilter, setStatusFilter] = useState(STATUS_FILTER_ALL)
  const [resultFilter, setResultFilter] = useState(RESULT_FILTER_ALL)
  const [search, setSearch] = useState("")
  const [sort, setSort] = useState("submitted_desc")
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const params = new URLSearchParams()
      if (areaFilter) params.set("area", areaFilter)
      if (statusFilter) params.set("status", statusFilter)
      if (resultFilter) params.set("result", resultFilter)
      if (search) params.set("q", search)
      params.set("sort", sort)
      params.set("page", String(page))

      const data = await api.listApplications(params)
      setItems(data.items)
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load applications")
    } finally {
      setLoading(false)
    }
  }, [areaFilter, statusFilter, resultFilter, search, sort, page])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    api.getAreas().then((data: any) => {
      const areaIds = (data.areas || []).map((a: any) => a.area_id)
      setAreas(areaIds)
    })
  }, [])

  const pages = Math.max(1, Math.ceil(total / 25))

  const filteredCount = items.length

  return (
    <div className="space-y-6">
      <div className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Applications</h1>
          <p className="text-muted-foreground">
            {total} application{total === 1 ? "" : "s"} loaded from the pipeline
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            onClick={() => {
              window.location.href = "/api/decisions.csv"
            }}
          >
            <List className="mr-2 h-4 w-4" /> Export decisions
          </Button>
        </div>
      </div>

      {error && (
        <div className="rounded-md border border-destructive/50 bg-destructive/20 p-4">
          <span className="text-destructive">{error}</span>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-4 space-y-4">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between py-3">
              <CardTitle className="text-sm font-medium">Filters</CardTitle>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setAreaFilter(AREA_FILTER_ALL)
                  setStatusFilter(STATUS_FILTER_ALL)
                  setResultFilter(RESULT_FILTER_ALL)
                  setSearch("")
                }}
              >
                Reset
              </Button>
            </CardHeader>
            <CardContent>
              <div className="space-y-3">
                <div className="flex items-center gap-2 text-sm font-medium">
                  <Filter className="h-4 w-4" /> Areas
                </div>
                <Select
                  value={areaFilter ?? ""}
                  onValueChange={(value) => setAreaFilter(value ?? "")}
                  defaultValue={AREA_FILTER_ALL}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder="All areas" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={AREA_FILTER_ALL}>All areas</SelectItem>
                    {areas.map((area) => (
                      <SelectItem key={area} value={area}>
                        {area}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>

                <div className="flex items-center gap-2 text-sm font-medium">
                  Decision status
                </div>
                <Select
                  value={statusFilter ?? ""}
                  onValueChange={(value) => setStatusFilter(value ?? "")}
                  defaultValue={STATUS_FILTER_ALL}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder="All statuses" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={STATUS_FILTER_ALL}>
                      All statuses
                    </SelectItem>
                    <SelectItem value="undecided">Undecided</SelectItem>
                    <SelectItem value="book_induction">Book induction</SelectItem>
                    <SelectItem value="ask_more_info">
                      Ask for more info
                    </SelectItem>
                    <SelectItem value="decline">Decline</SelectItem>
                  </SelectContent>
                </Select>

                <div className="flex items-center gap-2 text-sm font-medium">
                  Rule result
                </div>
                <Select
                  value={resultFilter ?? ""}
                  onValueChange={(value) => setResultFilter(value ?? "")}
                  defaultValue={RESULT_FILTER_ALL}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder="All results" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={RESULT_FILTER_ALL}>
                      All results
                    </SelectItem>
                    <SelectItem value="has_fail">Has fail</SelectItem>
                    <SelectItem value="has_unclear">
                      Has unclear
                    </SelectItem>
                    <SelectItem value="all_pass">All pass</SelectItem>
                  </SelectContent>
                </Select>

                <div className="flex items-center gap-2 text-sm font-medium">
                  Search
                </div>
                <Input
                  placeholder="Search name, ID, text…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-sm font-medium">Summary</CardTitle>
              <CardDescription>
                Rule results across all applications
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">All pass</span>
                <Badge variant="secondary">{items.filter((i) => i.rule_counts.fail === 0 && i.rule_counts.unclear === 0).length}</Badge>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">Has unclear</span>
                <Badge variant="outline">{items.filter((i) => i.rule_counts.fail === 0 && i.rule_counts.unclear > 0).length}</Badge>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">Has fail</span>
                <Badge variant="destructive">{items.filter((i) => i.rule_counts.fail > 0).length}</Badge>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">Needs review</span>
                <Badge variant="outline">{items.filter((i) => i.needs_review).length}</Badge>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">Undecided</span>
                <Badge variant="outline">{items.filter((i) => !i.decision).length}</Badge>
              </div>
            </CardContent>
          </Card>
        </div>

        <div className="lg:col-span-8">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between py-3">
              <CardTitle className="text-sm font-medium">Application list</CardTitle>
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                Showing {filteredCount} of {total}
              </div>
            </CardHeader>
            <CardContent>
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="w-24">ID</TableHead>
                      <TableHead>Applicant</TableHead>
                      <TableHead className="w-32">Requested areas</TableHead>
                      <TableHead className="w-20">Channel</TableHead>
                      <TableHead className="w-32">
                        <Button variant="ghost" size="sm" onClick={() => setSort(sort === "submitted_desc" ? "submitted_asc" : "submitted_desc")}>
                          Submitted
                          <ArrowUpDown className="ml-1 h-3 w-3" />
                        </Button>
                      </TableHead>
                      <TableHead className="w-20">Needs review</TableHead>
                      <TableHead className="w-32">Rule results</TableHead>
                      <TableHead className="w-40">Decision</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {items.map((item) => (
                      <TableRow
                        key={item.application_id}
                        onClick={() => {
                          window.location.href = `/application/?id=${item.application_id}`
                        }}
                        className="cursor-pointer hover:bg-muted transition-colors"
                      >
                        <TableCell className="font-medium">
                          {item.application_id}
                        </TableCell>
                        <TableCell>
                          <div className="flex items-center gap-2">
                            <User className="h-3 w-3 text-muted-foreground" />
                            <span>{item.applicant_name}</span>
                          </div>
                        </TableCell>
                        <TableCell>
                          {item.requested_areas.join(", ") || "—"}
                        </TableCell>
                        <TableCell>
                          <Badge variant="outline">
                            {item.channel}
                          </Badge>
                        </TableCell>
                        <TableCell>
                          <Clock className="h-3 w-3 text-muted-foreground mr-1" />
                          {new Date(item.submitted_at).toLocaleDateString()}
                        </TableCell>
                        <TableCell>
                          {item.needs_review ? (
                            <Badge variant="outline">Yes</Badge>
                          ) : (
                            <Badge variant="secondary">No</Badge>
                          )}
                        </TableCell>
                        <TableCell>
                          <div className="flex gap-1">
                            {item.rule_counts.fail > 0 && (
                              <Badge variant="destructive" title="Failures">
                                {item.rule_counts.fail}
                              </Badge>
                            )}
                            {item.rule_counts.unclear > 0 && (
                              <Badge variant="outline" title="Unclear">
                                {item.rule_counts.unclear}
                              </Badge>
                            )}
                            {item.rule_counts.pass > 0 && (
                              <Badge variant="secondary" title="Passes">
                                {item.rule_counts.pass}
                              </Badge>
                            )}
                          </div>
                        </TableCell>
                        <TableCell>
                          {item.decision ? (
                            <Badge variant={decisionVariant(item.decision)}>
                              {decisionLabel(item.decision)}
                            </Badge>
                          ) : (
                            <span className="text-muted-foreground text-xs">—</span>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>

              {pages > 1 && (
                <CardFooter className="flex items-center justify-between border-t pt-4">
                  <div className="text-xs text-muted-foreground">
                    Page {page} of {pages}
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page === 1}
                      onClick={() => setPage(page - 1)}
                    >
                      Previous
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page === pages}
                      onClick={() => setPage(page + 1)}
                    >
                      Next
                    </Button>
                  </div>
                </CardFooter>
              )}
            </CardContent>
          </Card>

          {loading && (
            <div className="h-32 flex items-center justify-center">
              <p className="text-muted-foreground">Loading…</p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
