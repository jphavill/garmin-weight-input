export interface Meta {
  history: {
    startDate?: string;
    endDate?: string;
    lastImportedAt?: string;
    sessionCount: number;
    reviewIssueCount: number;
  };
  sync: { status: string; lastSuccessfulSync?: string };
  grades: string[];
  capabilities: {
    hasAttempts: boolean;
    hasGrades: boolean;
    hasOutcomes: boolean;
  };
}
export interface Counts {
  totalAttempts: number;
  completedClimbs: number;
  sendRate: number;
  highestCompletedGrade?: string;
  averageCompletedGrade?: number;
  activeDurationSeconds: number;
}
export interface Session extends Counts {
  activityId: number;
  startTime: string;
  durationSeconds: number;
}
export interface Detail {
  activityName?: string;
  startTime: string;
  durationSeconds: number;
  summary: Counts;
  climbs: {
    grade: string;
    gradeIndex: number;
    sequence: number;
    durationSeconds: number;
    outcome: string;
  }[];
}
export interface Issue {
  activityId: number;
  fieldPath: string;
  reason: string;
  issueId: number;
}
export async function request<T>(path: string, method = 'GET'): Promise<T> {
  const response = await fetch('/api/v1/bouldering/' + path, {
    cache: 'no-store',
    redirect: 'error',
    method,
  });
  if (!response.ok)
    throw Error(
      (
        {
          404: 'Requested record unavailable.',
          503: 'Check the server storage and migrations.',
          409: 'A sync is already running.',
          429: 'Sync is cooling down. Try again later.',
        } as Record<number, string>
      )[response.status] ?? 'Request failed (' + response.status + ')',
    );
  return response.json();
}
export async function pages<T>(path: string) {
  let items: T[] = [];
  while (true) {
    const page = await request<{ items: T[]; total: number }>(
      path +
        (path.includes('?') ? '&' : '?') +
        'limit=200&offset=' +
        items.length,
    );
    items.push(...page.items);
    if (!page.items.length || items.length >= page.total) return items;
  }
}
