export type Counts = Record<string, number>;
export interface Day {
  startDate: string;
  sessionCount: number;
  durationSeconds: number;
  activeDurationSeconds: number;
  completedByGrade: Counts;
  failedByGrade: Counts;
}
export type Unit = 'day' | 'week' | 'month' | 'year';
export const index = (g: string) => Number(g.slice(1));
const colors = [
  '#64748b',
  '#94a3b8',
  '#44b5ac',
  '#5095da',
  '#7873d1',
  '#b26acb',
  '#e3944b',
  '#cc6969',
  '#a15b83',
  '#9d6553',
  '#667b43',
  '#367d7d',
];
export const color = (g: string) =>
  colors[index(g)] ?? 'hsl(' + ((index(g) * 137) % 360) + ',55%,48%)';
export const add = (d: string, n: number) =>
  new Date(Date.parse(d) + n * 86400000).toISOString().slice(0, 10);
export const weekday = (d: string) => (new Date(d).getUTCDay() + 6) % 7;
export function start(d: string, u: Unit) {
  switch (u) {
    case 'day':
      return d;
    case 'week':
      return add(d, -weekday(d));
    case 'month':
      return d.slice(0, 7) + '-01';
    case 'year':
      return d.slice(0, 4) + '-01-01';
  }
}
export function aggregate(days: Day[], from: string, to: string) {
  const sent: Counts = {},
    missed: Counts = {};
  let sessions = 0,
    elapsed = 0,
    active = 0;
  for (const d of days) {
    sessions += d.sessionCount;
    elapsed += d.durationSeconds;
    active += d.activeDurationSeconds;
    for (const [g, n] of Object.entries(d.completedByGrade))
      sent[g] = (sent[g] ?? 0) + n;
    for (const [g, n] of Object.entries(d.failedByGrade))
      missed[g] = (missed[g] ?? 0) + n;
  }
  const grades = [
    ...new Set([...Object.keys(sent), ...Object.keys(missed)]),
  ].sort((a, b) => index(a) - index(b));
  function count(g = '', mode = 'All attempts') {
    const sum = (c: Counts) =>
      g ? (c[g] ?? 0) : Object.values(c).reduce((a, b) => a + b, 0);
    return (
      (mode === 'Failed' ? 0 : sum(sent)) +
      (mode === 'Completed' ? 0 : sum(missed))
    );
  }
  const sends = count('', 'Completed'),
    total = count();
  function rank(n: number) {
    let cumulative = 0;
    for (const g of grades) {
      cumulative += sent[g] ?? 0;
      if (n > 0 && cumulative >= n) return index(g);
    }
    return null;
  }
  function mean(mode: string) {
    return count('', mode)
      ? grades.reduce((s, g) => s + index(g) * count(g, mode), 0) /
          count('', mode)
      : null;
  }
  const percentile = (p: number) => rank(Math.ceil(sends * p));
  const rate = (g = '') =>
    count(g) ? (100 * count(g, 'Completed')) / count(g) : null;
  return {
    from,
    to,
    grades,
    count,
    sessions,
    elapsed,
    active,
    sends,
    total,
    rate,
    mean,
    percentile,
    median: sends
      ? (rank(Math.ceil(sends / 2))! + rank(Math.floor(sends / 2) + 1)!) / 2
      : null,
  };
}
export type Bucket = ReturnType<typeof aggregate>;
export function group(days: Day[], unit: Unit) {
  const buckets = new Map<string, Day[]>();
  for (const day of days) {
    const key = start(day.startDate, unit);
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key)!.push(day);
  }
  return Array.from(buckets.values(), (ds) =>
    aggregate(ds, ds[0].startDate, ds.at(-1)!.startDate),
  );
}
export function volumes(
  buckets: Bucket[],
  keys: string[],
  mode: string,
  share: boolean,
  cumulative = false,
  window = 1,
) {
  const rows = buckets.map((b) =>
    keys.map((g) =>
      ['Completed', 'Failed'].includes(g) ? b.count('', g) : b.count(g, mode),
    ),
  );
  const totals = keys.map(() => 0);
  return rows.map((row, i) => {
    const values = row.map((v, j) => {
      totals[j] += v;
      if (cumulative) return totals[j];
      if (window === 1) return v;
      return (
        rows.slice(i - window + 1, i + 1).reduce((s, r) => s + r[j], 0) / window
      );
    });
    const sum = values.reduce((a, b) => a + b, 0);
    return values.map((v) =>
      i + 1 < window || (share && !sum) ? null : share ? (100 * v) / sum : v,
    );
  });
}

// Work with local date strings as calendar coordinates, independent of the browser's timezone.
export function monthsBefore(day: string, months: number) {
  const date = new Date(day);
  const first = new Date(
    Date.UTC(date.getUTCFullYear(), date.getUTCMonth() - months, 1),
  );
  const last = new Date(
    Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0),
  );
  first.setUTCDate(Math.min(date.getUTCDate(), last.getUTCDate()));
  return first.toISOString().slice(0, 10);
}
export function fullPeriod(b: Bucket, unit: Unit, today: string) {
  const next = add(b.to, 1);
  return (
    b.from === start(b.from, unit) && next === start(next, unit) && b.to < today
  );
}
