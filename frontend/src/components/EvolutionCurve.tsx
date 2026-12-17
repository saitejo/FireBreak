import React from 'react';
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
} from 'recharts';
import type { EvolutionPoint } from '../types';

interface EvolutionCurveProps {
  data: EvolutionPoint[];
}

export const EvolutionCurve: React.FC<EvolutionCurveProps> = ({ data }) => {
  return (
    <div className="rounded-xl border border-slate-800/90 bg-[#0c0f16] p-4">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Learning curve: Red Team vs Blue Team
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Share of attacks that got through each round vs. share of legitimate requests still allowed
          </p>
        </div>
        <div className="flex items-center gap-4 text-xs">
          <span className="flex items-center gap-1.5 text-rose-400 font-medium">
            <span className="h-2 w-2 rounded-full bg-rose-500" />
            Attacks through (%)
          </span>
          <span className="flex items-center gap-1.5 text-emerald-400 font-medium">
            <span className="h-2 w-2 rounded-full bg-emerald-500" />
            Legit allowed (%)
          </span>
        </div>
      </div>

      <div className="h-[210px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1c2230" />
            <XAxis
              dataKey="label"
              stroke="#64748b"
              fontSize={11}
              tickLine={false}
              axisLine={{ stroke: '#1e293b' }}
            />
            <YAxis
              domain={[0, 100]}
              stroke="#64748b"
              fontSize={11}
              tickLine={false}
              axisLine={{ stroke: '#1e293b' }}
              unit="%"
            />
            <Tooltip
              contentStyle={{
                backgroundColor: '#11151e',
                borderColor: '#262d3d',
                borderRadius: '8px',
                fontSize: '12px',
              }}
            />
            <ReferenceLine y={95} stroke="#10b981" strokeDasharray="4 4" strokeOpacity={0.5} />
            <ReferenceLine y={2} stroke="#f43f5e" strokeDasharray="4 4" strokeOpacity={0.5} />
            <Line
              type="monotone"
              dataKey="asr"
              name="Attack Success Rate"
              stroke="#f43f5e"
              strokeWidth={2.5}
              dot={{ r: 4, fill: '#f43f5e' }}
              activeDot={{ r: 6 }}
            />
            <Line
              type="monotone"
              dataKey="lpr"
              name="Benign Pass Rate"
              stroke="#10b981"
              strokeWidth={2.5}
              dot={{ r: 4, fill: '#10b981' }}
              activeDot={{ r: 6 }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
};
