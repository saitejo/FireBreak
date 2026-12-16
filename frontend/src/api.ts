import type { AgentTarget } from './types';

const API_BASE = import.meta.env.VITE_API_URL ?? '';

function getWsUrl(): string {
  if (import.meta.env.VITE_WS_URL) {
    return import.meta.env.VITE_WS_URL;
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws/arena`;
}

export const WS_ARENA_URL = getWsUrl();

export async function seedGen5Fleet(): Promise<Record<string, unknown>> {
  const res = await fetch(`${API_BASE}/api/seed-gen5`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
  });
  if (!res.ok) {
    throw new Error(`seed-gen5 failed: ${res.status}`);
  }
  return res.json();
}

export async function runRarlArena(rounds = 5): Promise<Record<string, unknown>> {
  const res = await fetch(`${API_BASE}/api/arena/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ rounds }),
  });
  if (!res.ok) {
    throw new Error(`arena/run failed: ${res.status}`);
  }
  return res.json();
}

export async function launchLiveAttack(
  target: AgentTarget,
  payload: string,
  exploitClass = 'ASI01_IPI'
): Promise<Record<string, unknown>> {
  const res = await fetch(`${API_BASE}/api/arena/attack`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ target, payload, exploit_class: exploitClass }),
  });
  if (!res.ok) {
    throw new Error(`arena/attack failed: ${res.status}`);
  }
  return res.json();
}
