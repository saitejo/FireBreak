import React, { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

/** SVG attributes cannot use CSS variables, so read the resolved theme colors. */
export function useTokens(theme: string) {
  const read = () => {
    const cs = getComputedStyle(document.documentElement);
    const v = (n: string) => cs.getPropertyValue(n).trim();
    return { fg: v('--fg'), muted: v('--muted'), border: v('--border'), chart: v('--chart'), red: v('--secondary'), green: v('--green'), surface: v('--surface') };
  };
  const [t, setT] = useState(read);
  useEffect(() => {
    setT(read());
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const on = () => setT(read());
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, [theme]);
  return t;
}
export type Tokens = ReturnType<typeof useTokens>;

const tip = (t: Tokens) => ({
  contentStyle: { background: t.surface, border: `1px solid ${t.border}`, borderRadius: 8, fontSize: 12, color: t.fg },
  labelStyle: { color: t.muted },
  cursor: { fill: t.border, opacity: 0.35 },
});

export const ActivityChart: React.FC<{ data: { ts: number; checks: number; caught: number; exercise: number }[]; hours: number; t: Tokens }> = ({ data, hours, t }) => {
  const fmt = (ts: number) =>
    hours <= 24 ? new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }) : new Date(ts * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' });
  const rows = data.map((d) => ({ ...d, label: fmt(d.ts), allowed: d.checks - d.caught }));
  return (
    <div style={{ height: 190 }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 8, right: 0, left: -28, bottom: 0 }} barCategoryGap={3}>
          <CartesianGrid vertical={false} stroke={t.border} />
          <XAxis dataKey="label" tick={{ fill: t.muted, fontSize: 11 }} tickLine={false} axisLine={false} interval={Math.max(0, Math.floor(rows.length / 6) - 1)} />
          <YAxis allowDecimals={false} tick={{ fill: t.muted, fontSize: 11 }} tickLine={false} axisLine={false} />
          <Tooltip {...tip(t)} />
          <Bar dataKey="allowed" name="Allowed" stackId="a" fill={t.chart} />
          <Bar dataKey="caught" name="Blocked or held" stackId="a" fill={t.red} />
          <Bar dataKey="exercise" name="Red-team exercise" stackId="a" fill={t.border} radius={[2, 2, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
};

export const LearningCurve: React.FC<{ data: { label: string; asr: number; lpr: number }[]; t: Tokens }> = ({ data, t }) => (
  <div style={{ height: 220 }}>
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke={t.border} />
        <XAxis dataKey="label" tick={{ fill: t.muted, fontSize: 11 }} tickLine={false} axisLine={false} />
        <YAxis domain={[0, 100]} unit="%" tick={{ fill: t.muted, fontSize: 11 }} tickLine={false} axisLine={false} />
        <Tooltip {...tip(t)} />
        <ReferenceLine y={95} stroke={t.green} strokeDasharray="4 4" strokeOpacity={0.6} />
        <Line type="monotone" dataKey="asr" name="Attacks that got through" stroke={t.red} strokeWidth={2.5} dot={{ r: 3.5, fill: t.red }} isAnimationActive={false} />
        <Line type="monotone" dataKey="lpr" name="Legitimate requests allowed" stroke={t.chart} strokeWidth={2.5} dot={{ r: 3.5, fill: t.chart }} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  </div>
);
