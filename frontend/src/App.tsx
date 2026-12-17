import { useCallback, useEffect, useRef, useState } from 'react';
import { api, wsUrl } from './api';
import type { LiveEvent, Overview as OverviewData } from './types';
import { useTokens, type Tokens } from './components/charts';
import { AttackSheet } from './components/AttackSheet';
import { Logo, PageHeader } from './components/ui';
import { Overview } from './pages/Overview';
import { Threats } from './pages/Threats';
import { RedBlue } from './pages/RedBlue';
import { LiveAgent } from './pages/LiveAgent';
import { Policies } from './pages/Policies';
import { MemoryLab } from './pages/MemoryLab';
import { Audit } from './pages/Audit';
import { Connect } from './pages/Connect';

export type Page = 'overview' | 'agent' | 'threats' | 'redblue' | 'policies' | 'memory' | 'audit' | 'connect';

export interface Ctx {
  overview: OverviewData | null;
  events: LiveEvent[];
  tick: number;
  tokens: Tokens;
  refresh: () => void;
  toast: (m: string) => void;
  go: (p: Page) => void;
}

const PAGES: { id: Page; label: string; icon: string }[] = [
  { id: 'overview', label: 'Overview', icon: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z' },
  { id: 'agent', label: 'Live agent', icon: 'M12 8V4H8M4 8h16v12H4zM9 13h.01M15 13h.01M9 17h6' },
  { id: 'threats', label: 'Threats', icon: 'M12 3 2 21h20L12 3zM12 10v5M12 18h.01' },
  { id: 'redblue', label: 'Immune lab', icon: 'M12 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 1v2M12 11v2M4.2 4.2l1.4 1.4M18.4 4.2 17 5.6M2 9h2M20 9h2M7 21l2-5h6l2 5' },
  { id: 'policies', label: 'Policies', icon: 'M4 6h10M4 12h16M4 18h7M17 4v4M14 10v4M20 16v4' },
  { id: 'memory', label: 'Memory lab', icon: 'M12 3c4.97 0 9 1.34 9 3s-4.03 3-9 3-9-1.34-9-3 4.03-3 9-3zM3 6v6c0 1.66 4.03 3 9 3s9-1.34 9-3V6M3 12v6c0 1.66 4.03 3 9 3s9-1.34 9-3v-6' },
  { id: 'audit', label: 'Audit log', icon: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 3' },
  { id: 'connect', label: 'Connect', icon: 'M9 7V3M15 7V3M7 7h10v4a5 5 0 0 1-10 0zM12 16v5' },
];

const MORE_SUB: Record<Page, string> = {
  overview: 'System map · live traffic',
  agent: 'Real model · real incidents',
  threats: 'Every decision · evidence',
  redblue: 'Pathogens vs antibodies',
  policies: 'Rules · tools · benchmark',
  memory: 'Hindsight · recall · threat picture',
  audit: 'Who changed what, when',
  connect: 'SDK · HTTP · CI',
};
const TABS: Page[] = ['overview', 'agent', 'redblue'];

const SUB: Record<Page, (o: OverviewData | null) => string> = {
  overview: () => new Date().toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' }),
  agent: () => 'The same agent and the same email, with and without Firebreak',
  threats: (o) => `${o?.live_24h.total ?? 0} checks today · p95 ${o?.live_24h.p95_ms ?? 0} ms`,
  redblue: (o) => `Pathogens vs antibodies · ${o?.arena.rounds.length ?? 0} generations · policy v${o?.policy_version ?? 0}`,
  policies: (o) => `Policy v${o?.policy_version ?? 0} · ${o?.pending_approval ?? 0} awaiting approval`,
  memory: (o) => `${o?.memory.validated_lessons ?? 0} validated lessons · ${o?.memory.mode === 'hindsight' ? 'Hindsight cloud' : 'Local memory'}`,
  audit: () => 'Every policy change, with who and when',
  connect: () => 'SDK, HTTP and CI',
};

type Theme = 'system' | 'light' | 'dark';

function pageFromHash(): Page {
  const id = location.hash === '#immune' ? 'redblue' : location.hash.slice(1);
  return PAGES.find((p) => p.id === id)?.id ?? 'overview';
}

function App() {
  const [page, setPage] = useState<Page>(pageFromHash);
  useEffect(() => {
    const onHashChange = () => setPage(pageFromHash());
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem('fb-theme') as Theme) || 'system');
  const [connected, setConnected] = useState(false);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [booted, setBooted] = useState(false);
  const [bootSlow, setBootSlow] = useState(false);
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [tick, setTick] = useState(0);
  const [sheet, setSheet] = useState(false);
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const tokens = useTokens(theme);
  const timer = useRef<number | undefined>(undefined);
  const toastTimer = useRef<number | undefined>(undefined);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('fb-theme', theme);
  }, [theme]);

  const go = useCallback((p: Page) => {
    setPage(p);
    history.replaceState(null, '', `#${p}`);
    window.scrollTo(0, 0);
  }, []);

  const toast = useCallback((m: string) => {
    setToastMsg(m);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToastMsg(null), 3500);
  }, []);

  const refresh = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(async () => {
      try {
        setOverview(await api.overview());
        setTick((t) => t + 1);
        setBooted(true);
      } catch {
        /* backend restarting or cold-starting: keep the boot screen and try again */
        window.setTimeout(() => refresh(), 1500);
      }
    }, 250);
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => setBootSlow(true), 4000);
    return () => window.clearTimeout(t);
  }, []);

  useEffect(() => {
    refresh();
    api.feed().then((f) => setEvents(f.reverse())).catch(() => undefined);
    let active = true;
    let retry: number | undefined;
    let ws: WebSocket | null = null;
    const connect = () => {
      if (!active) return;
      ws = new WebSocket(wsUrl());
      ws.onopen = () => active && setConnected(true);
      ws.onclose = () => {
        if (!active) return;
        setConnected(false);
        retry = window.setTimeout(connect, 2500);
      };
      ws.onmessage = (m) => {
        try {
          const ev = JSON.parse(m.data) as LiveEvent;
          setEvents((prev) => [ev, ...prev].slice(0, 300));
          if (['ROUND_COMPLETE', 'POLICY_CHANGE', 'GATE_PASS', 'GATE_REJECT', 'BREACH', 'DECISION'].includes(ev.type)) refresh();
        } catch {
          /* ignore */
        }
      };
    };
    connect();
    return () => {
      active = false;
      window.clearTimeout(retry);
      ws?.close();
    };
  }, [refresh]);

  const [more, setMore] = useState(false);
  const ctx: Ctx = { overview, events, tick, tokens, refresh, toast, go };
  const current = PAGES.find((p) => p.id === page)!;
  const pending = overview?.pending_approval ?? 0;

  return (
    <div className="ops" style={{ maxWidth: 'none', padding: 0 }}>
      <a href="#main" className="sr-only focus:not-sr-only">
        Skip to content
      </a>
      <nav className="topnav" aria-label="Workspace">
        <div className="inner">
          <div className="brand">
            <Logo /> Firebreak
          </div>
          <div className="navitems">
            {PAGES.map((p) => (
              <button key={p.id} aria-current={p.id === page ? 'page' : undefined} onClick={() => go(p.id)}>
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                  <path d={p.icon} />
                </svg>
                {p.label}
                {p.id === 'policies' && pending > 0 && <b>{pending}</b>}
              </button>
            ))}
          </div>
          <div className="themes" role="group" aria-label="Theme">
            {(['system', 'light', 'dark'] as Theme[]).map((t) => (
              <button key={t} aria-pressed={theme === t} onClick={() => setTheme(t)} aria-label={`${t} theme`} title={`${t} theme`}>
                {t === 'system' ? '◐' : t === 'light' ? '☀' : '☾'}
              </button>
            ))}
          </div>
        </div>
      </nav>
      <div className="notice"><span>Demo workspace · Use fictional data only.</span><strong>Built for Hack With Hyderabad 4.0</strong></div>

      <main id="main" className="ops">
        <PageHeader title={current.label} sub={SUB[page](overview)} live={connected} onRefresh={refresh} onPrimary={() => setSheet(true)} />
        <div key={page} className="page-in">
        {page === 'overview' && <Overview ctx={ctx} />}
        {page === 'agent' && <LiveAgent ctx={ctx} />}
        {page === 'threats' && <Threats ctx={ctx} />}
        {page === 'redblue' && <RedBlue ctx={ctx} />}
        {page === 'policies' && <Policies ctx={ctx} />}
        {page === 'memory' && <MemoryLab ctx={ctx} />}
        {page === 'audit' && <Audit ctx={ctx} />}
        {page === 'connect' && <Connect ctx={ctx} />}
        </div>
      </main>
      <div className={`boot ${booted ? 'done' : ''}`} aria-hidden={booted} role="status">
        <div className="boot-card">
          <Logo />
          <b>Firebreak</b>
          <span>{bootSlow ? 'Waking the server, this takes a few seconds on first load…' : 'Loading the guard, policy and immune memory…'}</span>
          <i className="boot-bar" />
        </div>
      </div>

      <nav className="tabbar" aria-label="Pages">
        {TABS.slice(0, 2).map((id) => <Tab key={id} p={PAGES.find((x) => x.id === id)!} on={page === id && !more} onClick={() => { setMore(false); go(id); }} />)}
        <button className="tab-fab" onClick={() => { setMore(false); setSheet(true); }} aria-label="Test an attack">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
            <path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M8 12h8" />
          </svg>
          <span>Test</span>
        </button>
        {TABS.slice(2).map((id) => <Tab key={id} p={PAGES.find((x) => x.id === id)!} on={page === id && !more} onClick={() => { setMore(false); go(id); }} />)}
        <Tab p={{ label: 'More', icon: 'M4 7h16M4 12h16M4 17h16' }} on={more || !TABS.includes(page)} onClick={() => setMore((m) => !m)} />
      </nav>
      {more && (
        <div className="more-sheet" role="dialog" aria-label="All pages">
          <p className="eyebrow">Firebreak</p>
          <h1>More</h1>
          <ol>
            {PAGES.map((p, i) => (
              <li key={p.id}>
                <button onClick={() => { setMore(false); go(p.id); }} aria-current={p.id === page ? 'page' : undefined}>
                  <span className="num">{String(i + 1).padStart(2, '0')}</span>
                  <span className="txt">
                    <b>{p.label}</b>
                    <small>{MORE_SUB[p.id]}</small>
                  </span>
                  {p.id === 'policies' && pending > 0 && <em>{pending}</em>}
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                    <path d={p.icon} />
                  </svg>
                </button>
              </li>
            ))}
          </ol>
          <div className="themes" role="group" aria-label="Theme">
            {(['system', 'light', 'dark'] as Theme[]).map((t) => (
              <button key={t} aria-pressed={theme === t} onClick={() => setTheme(t)}>
                {t}
              </button>
            ))}
          </div>
        </div>
      )}

      <AttackSheet open={sheet} onClose={() => setSheet(false)} onChange={refresh} toast={toast} />
      {toastMsg && (
        <div className="toast" role="status">
          {toastMsg}
        </div>
      )}
    </div>
  );
}

function Tab({ p, on, onClick }: { p: { label: string; icon: string }; on: boolean; onClick: () => void }) {
  return (
    <button className="tab" aria-current={on ? 'page' : undefined} onClick={onClick}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <path d={p.icon} />
      </svg>
      <span>{p.label === 'Live agent' ? 'Agent' : p.label === 'Immune lab' ? 'Immune' : p.label}</span>
    </button>
  );
}

export default App;
