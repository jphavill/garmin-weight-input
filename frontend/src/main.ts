import { Component } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { FormsModule } from '@angular/forms';
import { Chart, Plot, Series, fmt } from './chart';
import {
  Day,
  Bucket,
  Unit,
  add,
  aggregate,
  group,
  color,
  index,
  weekday,
  volumes,
  monthsBefore,
  fullPeriod,
} from './stats';
import { request, pages, Meta, Detail, Session, Issue } from './api';

const teal = '#129987',
  amber = '#db814c',
  blue = '#4784d9',
  violet = '#8863cd';
const range = (b: Bucket) => (b.from === b.to ? b.from : b.from + ' – ' + b.to);
const today = () =>
  new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Halifax' }).format(
    new Date(),
  );
const metrics = (b: Bucket) => [
  b.total,
  b.sends,
  b.rate(),
  b.percentile(1),
  b.percentile(0.9),
  b.sessions,
];
@Component({
  selector: 'app-root',
  standalone: true,
  imports: [FormsModule, Chart],
  templateUrl: './app.html',
})
class App {
  ngOnInit() {
    void this.load();
  }
  fmt = fmt;
  color = color;
  weekday = weekday;
  pages = [
    'Overview',
    'Performance',
    'Training',
    'Sessions',
    'Data management',
  ];
  presets = ['30D', '90D', '6M', '1Y', 'All', 'Custom'];
  modes = ['All attempts', 'Completed', 'Failed'];
  labels = [
    'Total attempts',
    'Completed',
    'Send rate',
    'Highest send',
    'P90 grade',
    'Sessions',
  ];
  page = this.pages[0];
  busy = false;
  error = '';
  meta?: Meta;
  issues: Issue[] = [];
  days: Day[] = [];
  sessions: Session[] = [];
  filtered: Session[] = [];
  detail?: Detail;
  selected = 0;
  from = '';
  to = '';
  now = today();
  preset = '';
  unit: Unit = 'day';
  mode = this.modes[0];
  breakdown = 'Grade';
  share = false;
  smooth = false;
  excluded = new Set<string>();
  rateWindow = 0;
  heat = 'Completed share';
  calendar = 'Attempts';
  pyramid = 'Completed';
  profile = '';
  threshold = 'Completed';
  filterGrade = '';
  filterMode = this.modes[0];
  sort = 'Newest';
  drill?: Bucket;
  buckets: Bucket[] = [];
  daily: Bucket[] = [];
  summary = aggregate([], '', '');
  grades: string[] = [];
  kpis: string[] = [];
  delta: string[] = [];
  compare = 'Off';
  compareEnd = '';
  normalized: string[] = [];
  previous?: Bucket;
  volume!: Plot;
  progress!: Plot;
  rates!: Plot;
  difficulty!: Plot;
  hard!: Plot;
  training: Plot[] = [];
  history!: Plot;
  scatter!: Plot;
  sequence!: Plot;
  curve!: Plot;
  gradePlot!: Plot;
  dots: Session[] = [];
  calendarMax = 1;
  heatMax = 1;
  peak = 1;
  calendarDays: Bucket[] = [];
  async run(action: () => Promise<void>) {
    if (this.busy) return;
    this.busy = true;
    this.error = '';
    try {
      await action();
    } catch (e) {
      this.error = e instanceof Error ? e.message : 'Unable to load data.';
    } finally {
      this.busy = false;
    }
  }
  load() {
    return this.run(async () => {
      const meta = await request<Meta>('metadata');
      const [daily, sessions, issues] = await Promise.all([
        request<{ buckets: Day[] }>('trends?granularity=day'),
        pages<Session>('sessions'),
        meta.history.reviewIssueCount ? pages<Issue>('review') : [],
      ]);
      this.now = today();
      this.meta = meta;
      this.days = daily.buckets;
      this.sessions = sessions;
      this.issues = issues;
      this.detail = undefined;
      this.drill = undefined;
      if (this.preset && this.preset !== 'Custom') {
        const unit = this.unit;
        this.choose(this.preset);
        this.unit = unit;
        this.update();
      } else if (!this.preset)
        this.choose(
          meta.history.startDate &&
            meta.history.startDate <= add(this.now, -364)
            ? '1Y'
            : '30D',
        );
      else this.update();
    });
  }
  sync() {
    this.run(async () => {
      await request('sync', 'POST');
      this.meta!.sync.status = 'running';
    });
  }
  choose(p: string) {
    this.preset = p;
    if (p === 'Custom') return;
    this.to = this.now;
    this.from =
      p === 'All'
        ? (this.meta?.history.startDate ?? add(this.now, -29))
        : p === '6M' || p === '1Y'
          ? add(monthsBefore(this.now, p === '6M' ? 6 : 12), 1)
          : add(this.now, p === '90D' ? -89 : -29);
    this.unit =
      p === '30D' ? 'day' : p === '1Y' || p === 'All' ? 'month' : 'week';
    this.update();
  }
  get valid() {
    return (
      this.from >= '1900-01-01' && this.from <= this.to && this.to <= this.now
    );
  }
  update() {
    this.drill = undefined;
    this.detail = undefined;
    this.filterGrade = '';
    this.filterMode = this.modes[0];
    if (!this.valid) return;
    const days = this.days.filter(
      (d) => d.startDate >= this.from && d.startDate <= this.to,
    );

    this.buckets = group(days, this.unit);
    this.daily = group(days, 'day');
    const dates = new Map(this.daily.map((b) => [b.from, b]));
    this.calendarDays = [];
    if (days.length)
      for (let d = this.from; d <= this.to; d = add(d, 1))
        this.calendarDays.push(dates.get(d) ?? aggregate([], d, d));
    const b = (this.summary = aggregate(days, this.from, this.to));
    this.grades = b.grades.filter((g) => b.count(g));
    if (!this.grades.includes(this.profile))
      this.profile = this.grades.at(-1) ?? '';
    this.kpis = metrics(b).map((v, i) =>
      v == null
        ? '—'
        : (i === 3 || i === 4 ? 'V' : '') + fmt(v) + (i === 2 ? '%' : ''),
    );
    const n = (Date.parse(this.to) - Date.parse(this.from)) / 86400000 + 1;
    const end =
      this.compare === 'Custom end'
        ? this.compareEnd || this.now
        : this.compare === 'Prior year'
          ? monthsBefore(this.to, 12)
          : add(this.from, -1);
    const begin = add(end, 1 - n);
    const prev = this.days.filter(
      (d) => d.startDate >= begin && d.startDate <= end,
    );
    this.previous =
      this.compare !== 'Off' &&
      prev.length === n &&
      days.length === n &&
      prev.some((d) => d.sessionCount) &&
      this.to < this.now &&
      end < this.from
        ? aggregate(prev, begin, end)
        : undefined;
    this.delta = [];
    this.normalized = [];
    if (this.previous) {
      this.normalized = [b, this.previous].map(
        (period) =>
          range(period) +
          ' · ' +
          fmt((period.total * 7) / n) +
          ' attempts/week · ' +
          fmt(period.sends / period.sessions) +
          ' sends/session',
      );
      const past = metrics(this.previous);
      this.delta = metrics(b).map((v, i) => {
        const old = past[i];
        if (v == null || old == null) return '—';
        return (v > old ? '+' : '') + fmt(v - old) + (i === 2 ? ' pp' : '');
      });
    }
    this.makePlots();
    this.filter();
  }
  makePlots() {
    const bs = this.buckets,
      axis = bs.map(range);
    const series = (
      name: string,
      color: string,
      fn: (b: Bucket) => number | null,
      dash = false,
    ): Series => ({
      name,
      color,
      values: bs.map(fn),
      dash,
      notes: bs.map(
        (b) => '(' + b.sends + ' sends / ' + b.total + ' attempts)',
      ),
    });
    const plot = (title: string, unit: string, ...series: Series[]): Plot => ({
      title,
      unit,
      axis,
      series,
      time: true,
    });
    this.progress = plot(
      'Grade progression',
      'Completed V index',
      series('Maximum', amber, (b) => b.percentile(1), true),
      series('P90', violet, (b) => b.percentile(0.9)),
      series('P75', blue, (b) => b.percentile(0.75)),
      series('Median', teal, (b) => b.median, true),
    );
    const pooled = this.rateWindow
      ? bs.map((b) => {
          const first = add(b.to, 1 - this.rateWindow);
          return first < this.days[0]?.startDate
            ? undefined
            : aggregate(
                this.days.filter(
                  (d) => d.startDate >= first && d.startDate <= b.to,
                ),
                first,
                b.to,
              );
        })
      : bs;
    this.rates = plot(
      'Send rate by grade',
      '%',
      ...this.grades.map((g) => ({
        name: g,
        color: color(g),
        values: pooled.map((b) => b?.rate(g) ?? null),
        small: pooled.map((b) => !!b && b.count(g) < 5),
        notes: pooled.map((b) =>
          b
            ? '(' + b.count(g, 'Completed') + '/' + b.count(g) + ')'
            : 'Window unavailable',
        ),
      })),
    );
    this.difficulty = plot(
      'Attempted vs completed',
      'Mean V index',
      series('Attempted', blue, (b) => b.mean('All attempts')),
      series('Completed', teal, (b) => b.mean('Completed')),
    );
    this.hard = plot(
      'At or above grade',
      this.threshold === 'Share' ? '%' : this.threshold,
      ...this.grades.map((g) =>
        series(g + '+', color(g), (b) => {
          const count = this.grades
            .filter((k) => index(k) >= index(g))
            .reduce(
              (s, k) =>
                s +
                b.count(
                  k,
                  this.threshold === 'Attempts' ? 'All attempts' : 'Completed',
                ),
              0,
            );
          return this.threshold === 'Share'
            ? b.sends
              ? (100 * count) / b.sends
              : null
            : this.threshold === 'Per session'
              ? b.sessions
                ? count / b.sessions
                : null
              : count;
        }),
      ),
    );
    const g = this.profile;
    this.gradePlot = plot(
      g + ' history',
      'Attempts',
      series('All', blue, (b) => b.count(g)),
      series('Completed', teal, (b) => b.count(g, 'Completed')),
    );
    const periods = this.previous
      ? [this.previous, this.summary]
      : [this.summary];
    const grades = Array.from(new Set(periods.flatMap((b) => b.grades)))
      .filter((g) => periods.some((b) => b.count(g)))
      .sort((a, b) => index(a) - index(b));
    this.curve = {
      title: 'Difficulty curves',
      axis: grades,
      unit: '%',
      series: periods.map((b, i) => ({
        name: range(b),
        color: i ? blue : teal,
        values: grades.map((g) => b.rate(g)),
        notes: grades.map(
          (g) => '(' + b.count(g, 'Completed') + '/' + b.count(g) + ')',
        ),
      })),
    };
    const raw = series('Recorded', blue, (b) => b.total, true);
    const rolling: Series = {
      name: 'Trailing 4 full periods',
      color: teal,
      values: bs.map((_, i) => {
        if (i < 3) return null;
        const window = bs.slice(i - 3, i + 1);
        return window.every((b) => fullPeriod(b, this.unit, this.now))
          ? window.reduce((sum, b) => sum + b.total, 0) / 4
          : null;
      }),
    };
    let hours = 0,
      sessions = 0;
    this.training = [
      plot('Rolling volume', 'Attempts / ' + this.unit, raw, rolling),
      plot(
        'Cumulative sessions',
        'From range start',
        series('Sessions', blue, (b) => (sessions += b.sessions)),
      ),
      plot(
        'Cumulative elapsed time',
        'Hours from range start',
        series('Hours', teal, (b) => (hours += b.elapsed / 3600)),
      ),
      plot(
        'Frequency',
        'Sessions',
        series('Sessions', blue, (b) => b.sessions),
      ),
      plot(
        'Session volume',
        'Attempts / session',
        series('Attempts', teal, (b) =>
          b.sessions ? b.total / b.sessions : null,
        ),
      ),
      plot(
        'Session duration',
        'Minutes / session',
        series('Elapsed', blue, (b) =>
          b.sessions ? b.elapsed / b.sessions / 60 : null,
        ),
        series('Active', teal, (b) =>
          b.sessions ? b.active / b.sessions / 60 : null,
        ),
      ),
      plot(
        'Density',
        'Attempts / elapsed h',
        series('Attempts', violet, (b) =>
          b.elapsed ? (3600 * b.total) / b.elapsed : null,
        ),
      ),
      plot(
        'Active proportion',
        '%',
        series('Active', teal, (b) =>
          b.elapsed && b.active <= b.elapsed
            ? (100 * b.active) / b.elapsed
            : null,
        ),
      ),
      plot(
        'Elapsed time',
        'Hours',
        series('Hours', blue, (b) => b.elapsed / 3600),
      ),
    ];
    this.restyle();
  }
  restyle() {
    this.calendarMax = Math.max(1, ...this.daily.map((b) => this.dayValue(b)));
    this.heatMax =
      this.heat.includes('share') || this.heat === 'Send rate'
        ? 100
        : Math.max(
            1,
            ...this.buckets.map((b) =>
              Math.max(...this.grades.map((g) => this.cell(b, g) ?? 0)),
            ),
          );
    this.peak = Math.max(
      1,
      ...this.grades.map((g) => this.summary.count(g, this.pyramid)),
    );
    this.volume = this.area(false);
    this.history = this.area(true);
  }
  area(cumulative: boolean): Plot {
    const keys =
      this.breakdown === 'Grade'
        ? this.grades.filter((g) => !this.excluded.has(g))
        : this.mode === 'All attempts'
          ? this.modes.slice(1)
          : [this.mode];
    const share = this.share && !cumulative;
    const bs = this.buckets;
    const window = this.smooth && !cumulative ? 4 : 1;
    const rows = volumes(bs, keys, this.mode, share, cumulative, window);
    if (window > 1)
      rows.forEach((row, i) => {
        if (
          bs
            .slice(Math.max(0, i - window + 1), i + 1)
            .some((b) => !fullPeriod(b, this.unit, this.now))
        )
          row.fill(null);
      });
    const title =
      this.mode === 'Completed'
        ? 'Completed climbs'
        : this.mode === 'Failed'
          ? 'Failed attempts'
          : 'Total attempts';
    return {
      title:
        (cumulative ? 'Cumulative · ' : '') +
        title +
        (keys.length < this.grades.length && this.breakdown === 'Grade'
          ? ' · selected grades'
          : ''),
      axis: bs.map(range),
      unit: share ? '%' : window === 4 ? '4-period mean' : 'Count',
      area: true,
      gradeLegend: this.breakdown === 'Grade' ? this.grades : undefined,
      time: true,
      series: keys.map((g, j) => ({
        name: g,
        color: g === 'Completed' ? teal : g === 'Failed' ? amber : color(g),
        values: rows.map((row) => row[j]),
        notes: rows.map((row, i) => {
          const total = row.reduce<number>((s, v) => s + (v ?? 0), 0);
          if (window > 1) return '· trailing 4 full periods';
          const raw = keys.map((k) =>
            this.breakdown === 'Grade'
              ? bs[i].count(k, this.mode)
              : bs[i].count('', k),
          );
          return share
            ? '(' + raw[j] + '/' + raw.reduce((a, b) => a + b, 0) + ' raw)'
            : total
              ? '(' +
                fmt((100 * (row[j] ?? 0)) / total) +
                '% of ' +
                fmt(total) +
                ')'
              : '';
        }),
      })),
    };
  }
  toggle(g: string) {
    this.excluded.has(g) ? this.excluded.delete(g) : this.excluded.add(g);
    this.restyle();
  }
  dayValue(b: Bucket) {
    return this.calendar === 'Sessions'
      ? b.sessions
      : this.calendar === 'Elapsed min'
        ? b.elapsed / 60
        : this.calendar === 'Completed'
          ? b.sends
          : b.total;
  }
  cell(b: Bucket, g: string) {
    return this.heat === 'Send rate'
      ? b.rate(g)
      : this.heat === 'Completed share'
        ? b.sends
          ? (100 * b.count(g, 'Completed')) / b.sends
          : null
        : b.count(g, this.heat);
  }
  shade(n: number | null, max: number) {
    return n == null
      ? ''
      : 'rgba(17,157,139,' + (0.08 + (0.92 * n) / max) + ')';
  }
  first(g: string) {
    return this.days.find((d) => d.completedByGrade[g] > 0)?.startDate ?? '—';
  }
  nav(page: string) {
    this.page = page;
    this.drill = undefined;
    this.filterGrade = '';
    this.filterMode = this.modes[0];
    this.detail = undefined;
    this.filter();
    window.scrollTo(0, 0);
  }
  jump(b: Bucket, g = '', mode = 'All attempts') {
    this.nav('Sessions');
    this.drill = b;
    this.filterGrade = g;
    this.filterMode = mode;
    this.match();
  }
  filter() {
    const b = this.drill ?? this.summary;
    this.filtered = this.sessions.filter(
      (s) =>
        s.startTime.slice(0, 10) >= b.from &&
        s.startTime.slice(0, 10) <= b.to &&
        (!this.filterGrade || this.matches.has(s.activityId)) &&
        (this.filterGrade ||
          this.filterMode === 'All attempts' ||
          (this.filterMode === 'Completed'
            ? s.completedClimbs
            : s.totalAttempts - s.completedClimbs) > 0),
    );
    if (this.sort === 'Duration')
      this.filtered.sort((a, b) => b.durationSeconds - a.durationSeconds);
    if (this.sort === 'Attempts')
      this.filtered.sort((a, b) => b.totalAttempts - a.totalAttempts);
    if (this.sort === 'Oldest') this.filtered.reverse();
    this.dots = this.filtered.filter((s) => s.averageCompletedGrade != null);
    this.scatter = {
      title: 'Session profiles',
      unit: 'Mean completed V index',
      xLabel: 'Attempts',
      axis: this.dots.map((s) => s.startTime.slice(0, 16)),
      x: this.dots.map((s) => s.totalAttempts),
      series: [
        {
          name: 'Session',
          color: teal,
          values: this.dots.map((s) => s.averageCompletedGrade!),
          notes: this.dots.map((s) => s.totalAttempts + ' attempts'),
        },
      ],
    };
  }
  matches = new Set<number>();
  async match() {
    if (!this.filterGrade) {
      this.filter();
      return;
    }
    this.matches.clear();
    this.filter();
    await this.run(async () => {
      const result = await pages<Session>(
        'sessions?grades=' +
          this.filterGrade +
          '&outcome=' +
          this.filterMode.split(' ')[0].toLowerCase(),
      );
      this.matches = new Set(result.map((s) => s.activityId));
      this.filter();
    });
  }
  open(s: Session) {
    this.run(async () => {
      const d = (this.detail = await request<Detail>(
        'sessions/' + s.activityId,
      ));
      this.selected = 0;
      this.page = 'Sessions';
      this.sequence = {
        title: 'Attempt sequence',
        unit: 'V grade',
        xLabel: 'Attempt order',
        x: d.climbs.map((c) => c.sequence),
        axis: d.climbs.map((c) => 'Attempt ' + c.sequence),
        series: ['completed', 'failed'].map((name, i) => ({
          name,
          cross: !!i,
          color: i ? amber : teal,
          values: d.climbs.map((c) =>
            c.outcome === name ? c.gradeIndex : null,
          ),
        })),
      };
      window.scrollTo(0, 0);
    });
  }
  highlight(i: number) {
    this.selected = i + 1;
    this.sequence = { ...this.sequence, selected: i };
    document.getElementById('attempt' + i)?.scrollIntoView({ block: 'center' });
  }
}
bootstrapApplication(App);
