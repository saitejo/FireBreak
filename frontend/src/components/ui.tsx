import React from 'react';
import type { Decision } from '../types';

export const Logo: React.FC<{ size?: number }> = ({ size = 22 }) => (
  <svg width={size} height={size} viewBox="0 0 36 36" aria-hidden="true">
    <path fill="var(--secondary)" d="M3 27 8 14h6L9 27zm9 0 8-20h6l-8 20zm11-7 5-13h6l-5 13z" />
  </svg>
);

const DECISION_LABEL: Record<Decision, string> = { ALLOW: 'Allowed', SANITIZE: 'Allowed · sanitized', REVIEW: 'Held for review', BLOCK: 'Blocked' };
const DECISION_TONE: Record<Decision, string> = { ALLOW: '', SANITIZE: '', REVIEW: 'amber', BLOCK: 'red' };

export const DecisionPill: React.FC<{ decision: Decision }> = ({ decision }) => <span className={`pill ${DECISION_TONE[decision]}`}>{DECISION_LABEL[decision]}</span>;

export const decisionWord = (d: Decision) => DECISION_LABEL[d];

export const PageHeader: React.FC<{ title: string; sub: React.ReactNode; live: boolean; onRefresh: () => void; onPrimary: () => void }> = ({
  title,
  sub,
  live,
  onRefresh,
  onPrimary,
}) => (
  <div className="top">
    <div>
      <h1>{title}</h1>
      <div className="sub">{sub}</div>
    </div>
    <div className="flex items-center gap-3">
      <span className={live ? 'live' : 'offline'}>{live ? 'Connected' : 'Reconnecting'}</span>
      <button className="icon" onClick={onRefresh} aria-label="Refresh">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 12a9 9 0 0 1-15.5 6.2L3 16" />
          <path d="M3 12a9 9 0 0 1 15.5-6.2L21 8" />
          <path d="M21 3v5h-5M3 21v-5h5" />
        </svg>
      </button>
      <button className="primary" onClick={onPrimary}>
        <span aria-hidden>＋</span> Test an attack
      </button>
    </div>
  </div>
);

export const timeAgo = (ts: number) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
};

export const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

export const Check: React.FC<{ ok: boolean; title: string; detail?: string }> = ({ ok, title, detail }) => (
  <div className="check">
    <span className={ok ? 'ok' : 'bad'} aria-hidden>
      {ok ? '✓' : '✕'}
    </span>
    <span>
      {title}
      {detail && <small className="block">{detail}</small>}
    </span>
  </div>
);
