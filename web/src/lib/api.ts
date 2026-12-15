import type {
  LocalBranch,
  LocalBranchDetail,
  PullRequest,
  PullRequestDetail,
  ReviewDetail,
  Status,
} from '../types'
import { reviewRequestOptions } from './reviewOptions'

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: { accept: 'application/json' } })
  if (!response.ok) {
    let detail = response.statusText
    try {
      const body = await response.json()
      detail = body?.detail ?? body?.error ?? detail
    } catch {
      // not JSON; the status text is the best message we have
    }
    throw new ApiError(response.status, `${response.status} ${detail}`)
  }
  return response.json() as Promise<T>
}

export function getStatus(): Promise<Status> {
  return getJson<Status>('/api/status')
}

export function getPullRequests(): Promise<PullRequest[]> {
  return getJson<PullRequest[]>('/api/prs?scope=all')
}

export function getPullRequest(repo: string, prId: number): Promise<PullRequestDetail> {
  return getJson<PullRequestDetail>(`/api/prs/${repo}/${prId}`)
}

export function getLocalBranches(): Promise<LocalBranch[]> {
  return getJson<LocalBranch[]>('/api/local/branches')
}

export function getLocalBranch(repo: string, branch: string): Promise<LocalBranchDetail> {
  const params = new URLSearchParams({ repo, branch })
  return getJson<LocalBranchDetail>(`/api/local/branch?${params.toString()}`)
}

export function getReview(reviewId: number): Promise<ReviewDetail> {
  return getJson<ReviewDetail>(`/api/reviews/${reviewId}`)
}

// startReview and startLocalReview send the model and effort picked in the
// sidebar (lib/reviewOptions.ts), so every start, re-run and retry carries them.
export interface ReviewStart {
  /** 200 = a finished run already exists, 202 = a new run was queued, 409 = one is in flight. */
  status: number
  review_id?: number
  review?: ReviewDetail
}

export async function startReview(
  repo: string,
  prId: number,
  force: boolean,
): Promise<ReviewStart> {
  const response = await fetch(`/api/prs/${repo}/${prId}/review`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'application/json' },
    body: JSON.stringify({ force, ...reviewRequestOptions() }),
  })
  if (response.status === 200 || response.status === 202 || response.status === 409) {
    const body = await response.json().catch(() => ({}))
    return { status: response.status, ...body }
  }
  let detail = response.statusText
  try {
    const body = await response.json()
    detail = body?.detail ?? body?.error ?? detail
  } catch {
    // not JSON
  }
  throw new ApiError(response.status, `${response.status} ${detail}`)
}

export async function startLocalReview(
  repo: string,
  branch: string,
  base: string,
  force: boolean,
): Promise<ReviewStart> {
  const response = await fetch('/api/local/reviews', {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'application/json' },
    body: JSON.stringify({ repo, branch, base, force, ...reviewRequestOptions() }),
  })
  if (response.status === 200 || response.status === 202 || response.status === 409) {
    const body = await response.json().catch(() => ({}))
    return { status: response.status, ...body }
  }
  let detail = response.statusText
  try {
    const body = await response.json()
    detail = body?.detail ?? body?.error ?? detail
  } catch {
    // not JSON
  }
  throw new ApiError(response.status, `${response.status} ${detail}`)
}

export async function refreshPolls(): Promise<{ changed: number }> {
  const response = await fetch('/api/refresh', {
    method: 'POST',
    headers: { accept: 'application/json' },
  })
  if (!response.ok) throw new ApiError(response.status, `${response.status} ${response.statusText}`)
  return response.json() as Promise<{ changed: number }>
}
