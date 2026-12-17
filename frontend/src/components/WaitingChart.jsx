import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { formatSimTime } from '../labFormat.js'

export function WaitingChart({ series = [] }) {
  return <section className="card chart-card"><div className="card-header"><h2>Patients waiting over time</h2></div><div className="card-body chart-body"><ResponsiveContainer width="100%" height="100%"><LineChart data={series} margin={{ top: 8, right: 16, bottom: 6, left: 0 }}><CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0"/><XAxis dataKey="t" tickFormatter={formatSimTime} minTickGap={32}/><YAxis allowDecimals={false}/><Tooltip labelFormatter={formatSimTime}/><Line type="monotone" dataKey="fixedWaiting" name="Fixed rules" stroke="#94a3b8" dot={false} connectNulls/><Line type="monotone" dataKey="agentsWaiting" name="AI agents" stroke="#0284c7" dot={false} connectNulls/></LineChart></ResponsiveContainer></div></section>
}
