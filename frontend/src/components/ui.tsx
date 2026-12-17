import React from 'react';
import type { Decision } from '../types';

export const Card: React.FC<{ title?: React.ReactNode; subtitle?: React.ReactNode; icon?: React.ReactNode; right?: React.ReactNode; className?: string; children: React.ReactNode }> = ({
  title,
  subtitle,
  icon,
  right,
  className = '',
  children,
}) => (
  <section className={`rounded-xl border border-slate-800/90 bg-[#0c0f16] p-4 ${className}`}>
    {(title || right) && (
      <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
        <div>
          {title && (
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
              {icon}
              {title}
            </h3>
          )}
          {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
        </div>
        {right}
      </div>
    )}
    {children}
  </section>
);

export const Stat: React.FC<{ label: string; value: React.ReactNode; tone?: 'rose' | 'emerald' | 'amber' | 'indigo' | 'slate'; hint?: string }> = ({
  label,
  value,
  tone = 'slate',
  hint,
}) => {
  const color = {
    rose: 'text-rose-400',
    emerald: 'text-emerald-400',
    amber: 'text-amber-300',
    indigo: 'text-indigo-300',
    slate: 'text-slate-100',
  }[tone];
  return (
    <div className="rounded-xl border border-slate-800/90 bg-[#0c0f16] px-4 py-3" title={hint}>
      <div className="text-[11px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`mt-1 font-mono text-xl font-bold ${color}`}>{value}</div>
    </div>
  );
};

const decisionStyle: Record<Decision, string> = {
  ALLOW: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
  SANITIZE: 'border-sky-500/40 bg-sky-500/10 text-sky-300',
  REVIEW: 'border-amber-500/40 bg-amber-500/10 text-amber-300',
  BLOCK: 'border-rose-500/50 bg-rose-500/15 text-rose-300',
};

export const DecisionBadge: React.FC<{ decision: Decision; large?: boolean }> = ({ decision, large }) => (
  <span className={`inline-flex items-center rounded-md border font-mono font-bold ${large ? 'px-3 py-1 text-sm' : 'px-1.5 py-0.5 text-[10px]'} ${decisionStyle[decision]}`}>
    {decision === 'SANITIZE' ? 'ALLOW + SANITIZE' : decision === 'REVIEW' ? 'HOLD FOR REVIEW' : decision}
  </span>
);

export const Button: React.FC<React.ButtonHTMLAttributes<HTMLButtonElement> & { tone?: 'primary' | 'danger' | 'ghost' | 'success' }> = ({
  tone = 'ghost',
  className = '',
  ...props
}) => {
  const styles = {
    primary: 'bg-indigo-600 text-white hover:bg-indigo-500',
    danger: 'bg-rose-600 text-white hover:bg-rose-500',
    success: 'bg-emerald-600 text-white hover:bg-emerald-500',
    ghost: 'border border-slate-700 bg-[#11151e] text-slate-200 hover:border-slate-500',
  }[tone];
  return (
    <button
      type="button"
      {...props}
      className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 cursor-pointer disabled:cursor-not-allowed ${styles} ${className}`}
    />
  );
};

export const timeAgo = (ts: number) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
};

export const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
