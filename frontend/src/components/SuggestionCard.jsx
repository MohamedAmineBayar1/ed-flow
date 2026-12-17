import { useState } from 'react'
import { decide } from '../api.js'
import { expiresIn, moveTitle } from '../controlFormat.js'

export function SuggestionCard({ suggestion, runId, time, onDecided }) {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const move = suggestion.move ?? {}
  async function submit(accept) {
    setBusy(true)
    try {
      const response = await decide(runId, suggestion.sid, accept)
      const status = response?.ok ? (accept ? 'Applied' : 'Rejected') : (response?.reason || 'Request failed')
      setResult({ text: status, error: !response?.ok })
      onDecided?.(suggestion.sid, accept, response)
    } catch (error) { setResult({ text: error.message || 'Request failed', error: true }) }
    finally { setBusy(false) }
  }
  return <article className="cr-suggestion">
    <h3>{moveTitle(move.kind)}</h3><p>{suggestion.explanation ?? move.reason}</p>
    {!!move.patient_ids?.length && <p><strong>Patients:</strong> {move.patient_ids.map((id) => `P-${id}`).join(', ')}</p>}
    {!!move.triggers?.length && <p><strong>Triggers:</strong> {move.triggers.join(', ')}</p>}
    <small>Expires in {expiresIn(suggestion.created_t, time)} sim-min</small>
    <div className="cr-actions"><button disabled={busy || !!result} onClick={() => submit(true)}>Accept</button><button disabled={busy || !!result} onClick={() => submit(false)}>Reject</button></div>
    {result && <p className={result.error ? 'cr-error' : 'cr-result'} role="status">{result.text}</p>}
  </article>
}
