import { useState } from 'react';

const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });

export default function Budget() {
  const [daily, setDaily] = useState('2400');
  const [burst, setBurst] = useState('600');
  const [unknown, setUnknown] = useState('300');
  const [minutes, setMinutes] = useState(15);
  const [d, b, u] = [daily, burst, unknown].map(value => /^\d{1,6}$/.test(value) ? Number(value) * 100 : 0);
  const valid = d > 0 && b > 0 && b <= d && u > 0;
  const fields = [
    { label: 'Daily limit', value: daily, change: setDaily },
    { label: 'Burst capacity', value: burst, change: setBurst },
    { label: 'Unresolved limit', value: unknown, change: setUnknown },
  ];
  return <section id="budget" className="budget wrap">
    <div className="section-heading">
      <div className="eyebrow"><span className="eyeline"/> OPTIONAL / STRIPE REFUNDS</div>
      <h2>Size Stripe refund limits.</h2>
      <p>For the specialized Stripe refund workflow, set your limits in whole US dollars. Check how much the gateway could admit during a busy period, even across midnight. These calculations stay in your browser.</p>
    </div>
    <div className="budget-grid">
      <div>
        <div className="money-inputs">{fields.map(field =>
          <label key={field.label}>{field.label}<input inputMode="numeric" value={field.value} maxLength={6} onChange={e => field.change(e.target.value)} /></label>
        )}</div>
        <label className="duration">Time window <strong>{minutes} min</strong>
          <input type="range" min="1" max="120" value={minutes} onChange={e => setMinutes(Number(e.target.value))}/>
        </label>
        <p>Every new reservation spends burst capacity. It refills continuously at the daily limit divided by 24 hours. Unresolved requests have their own ceiling until a receipt arrives or a preflight check fails.</p>
      </div>
      <div className="bound" aria-live="polite">
        {valid ? <>
          <span>GROSS ADMISSION UPPER BOUND</span>
          <strong>{usd.format((b + Math.floor(d * minutes / 1440)) / 100)}</strong>
          <p>With a full bucket and sufficient grants. Other limits can reduce actual admissions. At most {usd.format(u / 100)} can be pending or unknown at once.</p>
          <pre>{'FB_DAILY_LIMIT_CENTS=' + d + '\nFB_BURST_CENTS=' + b + '\nFB_UNRESOLVED_LIMIT_CENTS=' + u}</pre>
        </> : <p>Use positive whole dollars up to $999,999. Burst capacity cannot exceed your daily limit.</p>}
      </div>
    </div>
  </section>;
}
