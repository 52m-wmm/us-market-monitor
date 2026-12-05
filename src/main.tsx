import { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import * as echarts from 'echarts/core';
import { LineChart, type LineSeriesOption } from 'echarts/charts';
import { GridComponent, TooltipComponent, AxisPointerComponent, DataZoomComponent, MarkLineComponent, MarkPointComponent, MarkAreaComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';
import './style.css';
import { breadthDisplay, qqqTradingRows, type Breadth, type Row } from './breadth';
echarts.use([LineChart, GridComponent, TooltipComponent, AxisPointerComponent, DataZoomComponent, MarkLineComponent, MarkPointComponent, MarkAreaComponent, SVGRenderer]);

type Metric = 'qqq' | 'vix' | 'sp500' | 'nasdaq100';
type Data = { start: string; end: string; updatedAt: string; lastSuccessfulUpdateAt?: string | null; metricUpdates?: Partial<Record<Metric, string>>; rows: Row[]; sources: { label: string; url: string }[] };
const metricLabels: Record<Metric, string> = { qqq: 'QQQ', vix: 'VIX', sp500: '标普500宽度', nasdaq100: '纳指100宽度' };
function updateTime(value?: string | null) {
  return value ? new Date(value).toLocaleString('zh-CN', { timeZone: 'America/Los_Angeles', hour12: false }) + ' PT' : '尚无成功记录';
}
const ranges = ['1M', '3M', '6M', 'YTD', '1Y', '2Y'] as const;
type Range = typeof ranges[number];
const num = (v: number | null | undefined, suffix = '') => v == null ? '缺失' : `${v.toFixed(2)}${suffix}`;

export function startDate(range: Range, end: string, first: string) {
  const d = new Date(end + 'T00:00:00Z');
  if (range === 'YTD') return `${end.slice(0, 4)}-01-01`;
  const months = { '1M': 1, '3M': 3, '6M': 6, '1Y': 12, '2Y': 24 }[range];
  const day = d.getUTCDate(); d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() - months);
  const lastDay = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate();
  d.setUTCDate(Math.min(day, lastDay));
  return [first, d.toISOString().slice(0, 10)].sort().at(-1)!;
}
function breadthText(label: string, b: Breadth | null) {
  if (!b) return `${label}：缺失（无当日记录）`;
  const display = breadthDisplay(b);
  const basis = display.mode === 'full' ? '完整比例（站上均线成员数 / 总成员数）· 棕色实线' : display.mode === 'partial' ? '可计算成员比例（站上均线成员数 / 有效成员数）· 棕色虚线，非完整比例' : '不展示 · 覆盖不足95%或数值缺失';
  return `${label}：${num(display.value, '%')}\n计算口径：${basis}\n覆盖率 ${num(b.coverage, '%')} · 有效成员 ${b.eligible} / 总成员 ${b.members}\n完整比例上下界 ${num(b.lower, '%')}–${num(b.upper, '%')}\n原始完整比例 ${num(b.value, '%')}${b.missing.length ? `\n未覆盖 ${b.missing.join('、')}` : ''}`;
}
function Charts({ rows, appearance }: { rows: Row[]; appearance: 'light' | 'dark' }) {
  const host = useRef<HTMLDivElement>(null);
  const zoom = useRef<{ rows: Row[]; start: number; end: number } | null>(null);
  useEffect(() => {
    const chart = echarts.init(host.current!, undefined, { renderer: 'svg' });
    const theme = getComputedStyle(document.documentElement);
    const color = (name: string) => theme.getPropertyValue(name).trim();
    const blue = color('--price'), amber = color('--indicator'), muted = color('--muted');
    const grids = [0, 1, 2].map(i => ({ top: 124 + i * 350, height: 187, left: 54, right: 48 }));
    const series = [0, 1, 2].flatMap<LineSeriesOption>(i => {
      const qqq: LineSeriesOption = { areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: color('--price-fill') }, { offset: 1, color: color('--price-fade') }]) }, name: 'QQQ · USD', type: 'line', xAxisIndex: i, yAxisIndex: i * 2, data: rows.map(r => r.qqq), showSymbol: false, connectNulls: false, lineStyle: { width: 2, color: blue }, itemStyle: { color: blue }, emphasis: { scale: true } };
      const indicator = { symbolSize: 5, type: 'line' as const, xAxisIndex: i, yAxisIndex: i * 2 + 1, connectNulls: false, itemStyle: { color: amber }, emphasis: { scale: true } };
      if (i === 2) return [qqq, { ...indicator, name: 'VIX · 点', data: rows.map(r => r.vix), markPoint: { silent: true, symbol: 'circle', symbolSize: 6, label: { show: false }, itemStyle: { color: amber, borderColor: color('--surface'), borderWidth: 1.5, shadowColor: amber, shadowBlur: 7 }, data: rows.filter(r => r.vix !== null && r.vix > 30).map(r => ({ name: r.date, coord: [r.date, r.vix!] })) }, markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: color('--reference'), type: [4, 4], width: 1 }, data: [{ yAxis: 30 }] }, showSymbol: false, lineStyle: { width: 1.6, color: amber, type: [4, 4] } }];
      return [qqq, ...(['full', 'partial'] as const).map<LineSeriesOption>(mode => ({ ...indicator,
        name: mode === 'full' ? `${i === 0 ? '纳指100' : '标普500'} · 完整%` : '可计算成员%',
        data: rows.map(r => { const d = breadthDisplay(i === 0 ? r.nasdaq100 : r.sp500); return d.mode === mode ? d.value : null; }),
        showSymbol: false, symbolSize: 5,
        ...(mode === 'full' ? { markArea: { silent: true, label: { show: false }, data: [
          [{ yAxis: 0, itemStyle: { color: color('--breadth-low') } }, { yAxis: 20 }],
          [{ yAxis: 80, itemStyle: { color: color('--breadth-high') } }, { yAxis: 100 }]
        ] } } : {}),
        lineStyle: { width: 1.6, color: amber, type: mode === 'full' ? 'solid' : [4, 4] }
      }))];
    });
    chart.setOption({ animation: false, grid: grids,
      legend: { show: false },
      textStyle: { fontFamily: 'ui-monospace, SFMono-Regular, monospace' },
      xAxis: grids.map((_, i) => ({ type: 'category', gridIndex: i, data: rows.map(r => r.date), boundaryGap: false,
        axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: muted, hideOverlap: true, formatter: (s: string) => s.slice(2) }, axisPointer: { show: true, snap: true } })),
      yAxis: grids.flatMap((_, i) => [
        { type: 'value', gridIndex: i, position: 'left', scale: true, name: 'USD', axisLine: { show: false }, axisTick: { show: false }, nameTextStyle: { color: muted, align: 'right', padding: [0, 8, 0, 0] }, axisLabel: { color: blue }, splitLine: { lineStyle: { color: color('--grid'), type: [3, 4] } } },
        { type: 'value', gridIndex: i, position: 'right', ...(i < 2 ? { min: 0, max: 100, interval: 25 } : { min: 0 }), name: i < 2 ? '%' : 'VIX', axisLine: { show: false }, axisTick: { show: false }, nameTextStyle: { color: muted, align: 'left', padding: [0, 0, 0, 8] }, axisLabel: { color: amber }, splitLine: { show: false } }
      ]),
      axisPointer: { link: [{ xAxisIndex: 'all' }], label: { backgroundColor: color('--text') } },
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, confine: true, backgroundColor: color('--tooltip-bg'), borderColor: color('--border'), extraCssText: 'backdrop-filter:blur(12px);border-radius:10px;box-shadow:0 8px 30px rgba(15,23,42,.12);', textStyle: { color: color('--text') },
        formatter: (params: unknown) => {
          const p = params as { dataIndex: number }[]; const r = rows[p[0]?.dataIndex];
          const el = document.createElement('div'); el.className = 'market-tooltip';
          if (!r) { el.textContent = '无数据'; return el; }
          const title = document.createElement('div'); title.className = 'tooltip-date'; title.textContent = r.date + ' · 研究版'; el.append(title);
          for (const [label, value] of [['QQQ', r.qqq == null ? '缺失' : '$' + r.qqq.toFixed(2)], ['VIX', num(r.vix, ' 点')]]) {
            const line = document.createElement('div'); line.className = 'tooltip-row';
            const name = document.createElement('span'); name.className = label === 'QQQ' ? 'price-dot' : 'indicator-dot'; name.textContent = label;
            const v = document.createElement('strong'); v.textContent = value; line.append(name, v); el.append(line);
          }
          for (const [label, breadth] of [['纳指100', r.nasdaq100], ['标普500', r.sp500]] as const) {
            const block = document.createElement('section'); block.className = 'tooltip-breadth';
            const heading = document.createElement('div'); heading.className = 'tooltip-row';
            const name = document.createElement('span'); name.className = 'indicator-dot'; name.textContent = label;
            const value = breadthDisplay(breadth).value;
            const v = document.createElement('strong'); v.textContent = value === null ? '缺失' : value.toFixed(1) + '%'; heading.append(name, v);
            const detail = document.createElement('div'); detail.className = 'tooltip-detail'; detail.textContent = breadthText(label, breadth).split('\n').slice(1).join('\n');
            block.append(heading, detail); el.append(block);
          }
          return el;
        } },
      dataZoom: [{ type: 'inside', xAxisIndex: [0, 1, 2], filterMode: 'none', zoomOnMouseWheel: false, moveOnMouseWheel: false },
        { type: 'slider', xAxisIndex: [0, 1, 2], bottom: 12, height: 14, borderRadius: 7, handleSize: 22, handleStyle: { color: color('--surface'), borderColor: color('--zoom-line') }, moveHandleSize: 0, showDetail: true, labelFormatter: (_value: number, date: string) => host.current!.clientWidth < 600 ? date.slice(5) : date, textStyle: { color: muted, fontFamily: 'ui-monospace, monospace', fontSize: 10 }, borderColor: color('--border'), fillerColor: color('--zoom-fill'), dataBackground: { lineStyle: { color: color('--zoom-line') } } }], series
    });
    if (zoom.current?.rows === rows) chart.dispatchAction({ type: 'dataZoom', start: zoom.current.start, end: zoom.current.end });
    const observer = new ResizeObserver(() => { chart.dispatchAction({ type: "hideTip" }); chart.resize(); }); observer.observe(host.current!);
    return () => { const option = chart.getOption() as { dataZoom?: { start: number; end: number }[] }; const z = option.dataZoom?.[0]; if (z) zoom.current = { rows, start: z.start, end: z.end }; observer.disconnect(); chart.dispose(); };
  }, [rows, appearance]);
  const last = rows.at(-1);
  return <div className="chart-stack">
    {['纳指100 · 市场宽度', '标普500 · 市场宽度', 'VIX · 波动率'].map((title, i) => <section className="chart-card" key={title} style={{ top: i * 350 }}>
      <div className="card-header"><div><span className="eyebrow">0{i + 1} / MARKET CONTEXT</span><h2>QQQ × {title}</h2><p>{i < 2 ? '站上100日均线的成员比例 · 20% / 80% 极值区域' : '价格走势与市场隐含波动率'}</p></div>
      <div className="custom-legend"><span><i className="line-key price" />QQQ <b>{last ? '$' + num(last.qqq) : '—'}</b></span><span><i className="line-key indicator" />{i < 2 ? '宽度' : 'VIX'} <b>{i < 2 ? num(breadthDisplay(i === 0 ? last?.nasdaq100 ?? null : last?.sp500 ?? null).value, '%') : num(last?.vix)}</b></span><small>{i < 2 ? '实线：完整 · 虚线：可计算成员' : '虚线 · VIX点数'}</small></div></div>
    </section>)}
    <div ref={host} className="charts" role="img" aria-label="QQQ与纳指100宽度、标普500宽度、VIX；日期、十字光标和缩放联动" />
  </div>;
}
function Summary({ rows }: { rows: Row[] }) {
  const latest = rows.at(-1), first = rows[0];
  const change = latest?.qqq != null && first?.qqq ? (latest.qqq / first.qqq - 1) * 100 : null;
  const metrics = ['nasdaq100', 'sp500', 'vix'] as const;
  return <section className="kpi-strip" aria-label="所选区间概览">
    <article className="kpi"><span className="eyebrow">QQQ / LATEST CLOSE</span><div className="kpi-value">{latest ? '$' + num(latest.qqq) : '—'}<span className={`status ${change !== null && change >= 0 ? 'up' : 'down'}`}>{change === null ? '缺失' : `${change >= 0 ? '+' : ''}${change.toFixed(2)}%`}</span></div><p>区间涨跌 · {latest?.date}</p></article>
    {metrics.map((key, i) => {
      const row = [...rows].reverse().find(r => key === 'vix' ? r.vix !== null : breadthDisplay(r[key]).value !== null);
      const value = row ? key === 'vix' ? row.vix : breadthDisplay(row[key]).value : null;
      const mode = row && key !== 'vix' ? breadthDisplay(row[key]).mode : null;
      return <article className="kpi" key={key}><span className="eyebrow">{['纳指100 / BREADTH', '标普500 / BREADTH', 'VIX / VOLATILITY'][i]}</span><div className="kpi-value">{value === null ? '—' : value.toFixed(1) + (key === 'vix' ? '' : '%')}{key !== 'vix' && value !== null && (value < 20 || value > 80) && <span className={`status ${value < 20 ? 'low' : 'high'}`}>{value < 20 ? '低位 / 超卖' : '高位 / 过热'}</span>}</div><p>{row?.date ?? '区间内无有效读数'} · {key === 'vix' ? '指数点数' : mode === 'full' ? '完整比例' : '可计算成员比例'}</p></article>;
    })}
  </section>;
}
function App() {
  const [appearance, setAppearance] = useState<'light' | 'dark'>(() => {
    let saved = 'light'; try { saved = localStorage.getItem('umm-theme') ?? 'light'; } catch {}
    const value = saved === 'dark' ? 'dark' : 'light'; document.documentElement.dataset.theme = value; return value;
  });
  function toggleTheme() {
    const value = appearance === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = value; setAppearance(value);
    try { localStorage.setItem('umm-theme', value); } catch {}
  }

  const [data, setData] = useState<Data | null>(null); const [error, setError] = useState(''); const [range, setRange] = useState<Range>('YTD');
  useEffect(() => { const c = new AbortController(); fetch('/api/market', { signal: c.signal }).then(r => { if (!r.ok) throw Error('本地数据加载失败'); return r.json(); }).then(setData).catch(e => { if (e.name !== 'AbortError') setError(e.message); }); return () => c.abort(); }, []);
  const start = data ? startDate(range, data.end, data.start) : '';
  const rows = useMemo(() => data ? qqqTradingRows(data.rows).filter(r => r.date >= start && r.date <= data.end) : [], [data, start]);
  return <main>
    <header className="sticky-header"><div className="brand"><h1>美股宏观观察</h1><span className="badge">US MARKET MONITOR · 研究版</span></div><div className="controls"><nav aria-label="时间范围">{ranges.map(r => <button key={r} aria-pressed={range === r} onClick={() => setRange(r)}>{r}</button>)}</nav><span className="dates" aria-live="polite">{rows[0]?.date ?? '加载中'} — {rows.at(-1)?.date ?? '—'}</span><button className="theme-toggle" onClick={toggleTheme} aria-label="切换黑白主题" aria-pressed={appearance === 'dark'}><span aria-hidden="true">◐</span> {appearance === 'light' ? '深色' : '浅色'}</button></div></header>
    {error ? <p role="alert">{error}，请检查本地 Worker API 与 D1 导入状态。</p> : !data ? <p role="status">正在读取本地真实数据…</p> : <>
      <Summary rows={rows} />
      <div className="section-label"><span className="eyebrow">PRICE, BREADTH & VOLATILITY</span><span>指针联动 · 底部滑块同步缩放</span></div>
      <Charts rows={rows} appearance={appearance} />
      <p className="note">两项宽度统一：100%覆盖用实线展示完整比例；95%至不足100%用虚线展示可计算成员比例（非完整比例）；低于95%或数值缺失留空。Tooltip列出计算口径、有效/总成员及完整比例上下界。三图以QQQ有效交易日对齐，原始VIX额外日期保留在数据中；不插值、不跨缺失连线。</p>
      <details><summary>查看每日数据与覆盖率（键盘可访问）</summary><div className="table-scroll"><table><thead><tr><th>日期</th><th>QQQ / USD</th><th>纳指100完整 / %</th><th>覆盖率</th><th>标普500完整 / %</th><th>覆盖率</th><th>标普上下界 / %</th><th>VIX</th></tr></thead><tbody>{rows.map(r => <tr key={r.date}><th>{r.date}</th><td>{num(r.qqq)}</td><td>{num(r.nasdaq100?.value)}</td><td>{num(r.nasdaq100?.coverage, '%')}</td><td>{num(r.sp500?.value)}</td><td>{num(r.sp500?.coverage, '%')}</td><td>{r.sp500 ? `${num(r.sp500.lower)}–${num(r.sp500.upper)}` : '缺失'}</td><td>{num(r.vix)}</td></tr>)}</tbody></table></div></details>
      <footer><p>数据截至 {data.end}（美国市场日期）</p><p>各指标最后成功更新：{(Object.keys(metricLabels) as Metric[]).map(metric => `${metricLabels[metric]} ${updateTime(data.metricUpdates?.[metric] ?? data.lastSuccessfulUpdateAt)}`).join(' · ')}</p><p>来源：{data.sources.map(s => <a key={s.url} href={s.url} target="_blank" rel="noreferrer">{s.label}</a>)}</p><p>历史成分经独立更正，完整性与原仓库许可仍待确认。此处为研究数据，非交易信号。</p></footer>
    </>}
  </main>;
}
createRoot(document.getElementById('root')!).render(<App />);
