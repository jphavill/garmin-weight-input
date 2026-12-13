import {
  Component,
  Input,
  Output,
  EventEmitter,
  ElementRef,
  ViewChild,
  NgZone,
} from '@angular/core';
import { color } from './stats';
import * as ec from 'echarts/core';
import { LineChart, ScatterChart } from 'echarts/charts';
import {
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  AriaComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
ec.use([
  LineChart,
  ScatterChart,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  AriaComponent,
  CanvasRenderer,
]);
export interface Series {
  name: string;
  color: string;
  values: (number | null)[];
  notes?: string[];
  dash?: boolean;
  cross?: boolean;
  small?: boolean[];
}
export interface Plot {
  title: string;
  axis: string[];
  series: Series[];
  unit: string;
  area?: boolean;
  gradeLegend?: string[];
  x?: number[];
  xLabel?: string;
  selected?: number;
  time?: boolean;
}
export const fmt = (v: number | null | undefined) =>
  v == null ? '—' : Number(v.toFixed(2)).toLocaleString();
@Component({
  selector: 'trend',
  standalone: true,
  template: ` <article [class.large]="large">
    <div class="row">
      <h2>{{ plot.title }}</h2>
      <small>{{ plot.unit }}</small>
      @if (!plot.x && plot.axis.length >= 5) {
        <button class="push" (click)="reset()">Reset zoom</button>
      }
      <button (click)="expand()" aria-label="Toggle expanded chart">
        {{ large ? 'Close' : '⤢' }}
      </button>
    </div>
    <ng-content />
    @if (plot.gradeLegend) {
      <div class="legend">
        @for (g of plot.gradeLegend; track g) {
          <button
            [attr.aria-pressed]="visible(g)"
            (click)="gradeChange.emit(g)"
          >
            <i [style.background]="color(g)"></i>{{ g }}
          </button>
        }
      </div>
    } @else {
      <div class="legend">
        @for (s of plot.series; track s.name) {
          <button
            [disabled]="plot.area"
            [attr.aria-pressed]="!hidden.has(s.name)"
            (click)="toggle(s.name)"
          >
            <i [style.background]="s.color"></i>{{ s.cross ? '× ' : ''
            }}{{ s.name }}
          </button>
        }
      </div>
    }
    <div
      #canvas
      class="canvas"
      role="img"
      [attr.aria-label]="
        plot.title + ' in ' + plot.unit + '. See data table below.'
      "
    ></div>
    <details>
      <summary>Chart data</summary>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>{{ plot.xLabel || 'Period' }}</th>
              @for (s of plot.series; track s.name) {
                <th>{{ s.name }}</th>
              }
            </tr>
          </thead>
          <tbody>
            @for (a of plot.axis; track $index; let j = $index) {
              <tr>
                <td>
                  <button (click)="pick.emit({ index: j, key: '' })">
                    {{ a }}
                  </button>
                </td>
                @for (s of plot.series; track s.name) {
                  <td>{{ fmt(s.values[j]) }} {{ s.notes?.[j] }}</td>
                }
              </tr>
            }
          </tbody>
        </table>
      </div>
    </details>
  </article>`,
})
export class Chart {
  @Input({ required: true }) plot!: Plot;
  @Output() gradeChange = new EventEmitter<string>();
  @Output() pick = new EventEmitter<{ index: number; key: string }>();
  @ViewChild('canvas') canvas!: ElementRef<HTMLDivElement>;
  instance?: ec.ECharts;
  observer?: ResizeObserver;
  large = false;
  hidden = new Set<string>();
  fmt = fmt;
  color = color;
  visible(g: string) {
    return this.plot.series.some((s) => s.name === g);
  }
  constructor(private zone: NgZone) {}
  reset() {
    this.instance?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 });
  }
  expand() {
    this.large = !this.large;
  }
  toggle(key: string) {
    this.hidden.has(key) ? this.hidden.delete(key) : this.hidden.add(key);
    this.draw();
  }
  ngOnChanges() {
    this.hidden.clear();
    this.draw();
  }
  ngAfterViewInit() {
    this.zone.runOutsideAngular(() => {
      const el = this.canvas.nativeElement;
      const chart = (this.instance = ec.init(el));
      this.observer = new ResizeObserver(() => chart.resize());
      this.observer.observe(el);
      chart.on('click', (p) => {
        if (this.plot.area || !Number.isInteger(p.dataIndex)) return;
        this.zone.run(() =>
          this.pick.emit({ index: p.dataIndex, key: p.seriesName ?? '' }),
        );
      });
      // Areas have no individual ECharts data index. Resolve the bucket and
      // find the selected band using its cumulative upper boundary.
      chart.getZr().on('click', (e) => {
        const plot = this.plot;
        if ((e.target && !plot.area) || plot.x || !plot.series.length) return;
        const point = [e.offsetX, e.offsetY];
        if (!chart.containPixel('grid', point)) return;
        const index = chart.convertFromPixel({ xAxisIndex: 0 }, point[0]);
        if (!plot.axis[index]) return;
        let key = '';
        if (plot.area) {
          const y = chart.convertFromPixel({ yAxisIndex: 0 }, point[1]);
          let top = 0;
          for (const s of plot.series) {
            const value = s.values[index] ?? 0;
            top += value;
            if (value > 0 && top >= y) {
              key = s.name;
              break;
            }
          }
        }
        this.zone.run(() => this.pick.emit({ index, key }));
      });
      this.draw();
    });
  }
  ngOnDestroy() {
    this.observer?.disconnect();
    this.instance?.dispose();
  }
  draw() {
    const c = this.instance;
    if (!c) return;
    const p = this.plot;
    const shown = p.series.filter((s) => !this.hidden.has(s.name));
    const ink = getComputedStyle(this.canvas.nativeElement).color;
    c.group = p.time ? 'dates' : '';
    if (p.time) ec.connect('dates');
    const axis = {
      axisLabel: { color: ink, hideOverlap: true },
      nameTextStyle: { color: ink },
      axisLine: { show: false },
      axisTick: { show: false },
    };
    this.zone.runOutsideAngular(() =>
      c.setOption(
        {
          animation: false,
          aria: { enabled: true },
          grid: { left: 46, right: 24, top: 14, bottom: p.x ? 48 : 54 },
          tooltip: {
            trigger: p.x ? 'item' : 'axis',
            confine: true,
            renderMode: 'richText',
            formatter: (event: any) => {
              const first = Array.isArray(event) ? event[0] : event;
              if (!first || first.dataIndex == null) return '';
              const i = first.dataIndex;
              const lines = p.x ? [shown[first.seriesIndex]] : shown;
              return [
                p.axis[i],
                ...lines.map(
                  (s) =>
                    s.name +
                    '   ' +
                    fmt(s.values[i]) +
                    (p.unit === '%' && s.values[i] != null ? '%' : '') +
                    '  ' +
                    (s.notes?.[i] ?? ''),
                ),
              ].join('\n');
            },
          },
          dataZoom:
            p.x || p.axis.length < 5
              ? []
              : [
                  {
                    type: 'slider',
                    height: 13,
                    bottom: 4,
                    showDetail: false,
                    brushSelect: true,
                    showDataShadow: false,
                  },
                ],
          xAxis: p.x
            ? {
                ...axis,
                type: 'value',
                name: p.xLabel,
                nameLocation: 'middle',
                nameGap: 26,
                minInterval: 1,
              }
            : {
                ...axis,
                type: 'category',
                data: p.axis,
                boundaryGap: p.axis.length === 1,
                axisLabel: {
                  ...axis.axisLabel,
                  formatter: (label: string) => label.split(' – ')[0],
                },
              },
          yAxis: {
            ...axis,
            type: 'value',
            max: p.unit === '%' ? 100 : undefined,
            splitNumber: 4,
            splitLine: { lineStyle: { color: '#8997aa33' } },
          },
          series: shown.map((s) => ({
            name: s.name,
            type: p.x ? 'scatter' : 'line',
            color: s.color,
            stack: p.area ? 'volume' : undefined,
            areaStyle: p.area ? { opacity: 0.92 } : undefined,
            lineStyle: {
              width: p.area ? 1 : s.dash ? 1.6 : 2.6,
              type: s.dash ? 'dashed' : 'solid',
            },
            symbol: s.cross
              ? 'path://M0 2L2 0L5 3L8 0L10 2L7 5L10 8L8 10L5 7L2 10L0 8L3 5Z'
              : 'circle',
            symbolSize: p.x ? 11 : p.area && p.axis.length > 1 ? 3 : 6,
            showAllSymbol: true,
            data: s.values.map((v, i) =>
              p.x
                ? { value: [p.x[i], v], symbolSize: i === p.selected ? 20 : 11 }
                : s.small?.[i]
                  ? { value: v, symbol: 'emptyCircle', symbolSize: 8 }
                  : v,
            ),
          })),
        },
        true,
      ),
    );
  }
}
