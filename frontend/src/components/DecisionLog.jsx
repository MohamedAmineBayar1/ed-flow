import { mapLogRows, formatSimTime } from '../labFormat.js'

export function DecisionLog({ events = [] }) {
  const rows = mapLogRows(events)
  return <section className="card decision-card"><div className="card-header"><h2>Agent decision log</h2><span className="muted-copy">Newest first · up to 200 events</span></div><div className="decision-scroll"><table className="decision-table"><thead><tr><th>Sim time</th><th>Agent</th><th>Action</th><th>Reason</th></tr></thead><tbody>{rows.map((row) => <tr key={row.id} className={row.rejected ? 'rejected-row' : ''}><td>{formatSimTime(row.time)}</td><td>{row.agent}</td><td>{row.action}</td><td>{row.reason}</td></tr>)}{!rows.length && <tr><td colSpan="4" className="empty-log">Decision events will appear here.</td></tr>}</tbody></table></div></section>
}
