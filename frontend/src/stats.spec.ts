import { expect, it } from 'vitest';
import {
  aggregate,
  group,
  volumes,
  Day,
  add,
  monthsBefore,
  fullPeriod,
} from './stats';
const days: Day[] = [
  '2024-03-10',
  '2024-03-11',
  '2024-03-12',
  '2024-03-13',
].map((startDate, i) => ({
  startDate,
  sessionCount: i === 2 ? 0 : 1,
  activeDurationSeconds: 30,
  durationSeconds: 100,
  completedByGrade: { V0: i === 0 ? 1 : 0, V4: i === 1 ? 3 : 0 },
  failedByGrade: { V4: i === 0 ? 1 : 0, V10: i === 3 ? 2 : 0 },
}));
const rows = group(days, 'day');
const all = aggregate(days, days[0].startDate, days[3].startDate);
it('pools attempts, including repeats, before division', () => {
  expect(all.grades).toEqual(['V0', 'V4', 'V10']);
  expect(all.rate('V4')).toBe(75);
  expect(all.count('V4', 'Failed')).toBe(1);
  expect(all.sends).toBe(4);
  expect(all.total).toBe(7);
  expect(all.mean('Completed')).toBe(3);
  expect(all.mean('All attempts')).toBeCloseTo(36 / 7);
});
it('keeps V0, zero rates and missing samples distinct', () => {
  expect(rows[0].percentile(0.9)).toBe(0);
  expect(rows[0].rate('V4')).toBe(0);
  expect(rows[2].rate()).toBeNull();
  expect(rows[3].percentile(0.9)).toBeNull();
  expect(rows[3].median).toBeNull();
});
it('uses nearest rank and fractional median', () => {
  const pair = aggregate(
    [{ ...days[0], completedByGrade: { V0: 1, V3: 1 } }],
    '',
    '',
  );
  expect(pair.median).toBe(1.5);
  expect(pair.percentile(0.75)).toBe(3);
});
it('groups local dates across DST by Monday and preserves leap days', () => {
  expect(group(days, 'week').map((b) => b.total)).toEqual([2, 5]);
  expect(add('2024-03-01', -1)).toBe('2024-02-29');
});
it('stacks selected grades and mutually exclusive outcomes', () => {
  expect(volumes(rows, all.grades, 'All attempts', false)[0]).toEqual([
    1, 1, 0,
  ]);
  expect(
    volumes(rows, ['Completed', 'Failed'], 'All attempts', true)[0],
  ).toEqual([50, 50]);
  expect(volumes(rows, ['V4'], 'All attempts', true)[0]).toEqual([100]);
  expect(volumes(rows, ['V4'], 'Completed', true)[0]).toEqual([null]);
  expect(volumes(rows, ['V4'], 'Failed', false, true).at(-1)).toEqual([1]);
});
it('requires a full window and computes shares from pooled counts', () => {
  expect(volumes(rows, ['V0', 'V4'], 'All attempts', true, false, 4)).toEqual([
    [null, null],
    [null, null],
    [null, null],
    [20, 80],
  ]);
});
it('clamps month-end ranges and excludes partial rolling buckets', () => {
  expect(monthsBefore('2024-02-29', 12)).toBe('2023-02-28');
  expect(fullPeriod(group(days, 'week')[0], 'week', '2025-01-01')).toBe(false);
  expect(fullPeriod(rows[0], 'day', '2024-03-10')).toBe(false);
  expect(fullPeriod(rows[0], 'day', '2024-03-11')).toBe(true);
});
