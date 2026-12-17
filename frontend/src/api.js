const API_BASE = '/api'

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
  })
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const body = await response.json()
      detail = body.detail ?? detail
    } catch { /* Response may have no JSON body. */ }
    const error = new Error(detail)
    error.status = response.status
    throw error
  }
  if (response.status === 204) return null
  return response.json()
}

function post(path, body) {
  return request(path, { method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
}

export const getScenarios = () => request('/scenarios')
export const createLab = (body) => post('/runs/lab', body)
export const createControl = (body) => post('/runs/control', body)
export const pause = (id) => post(`/runs/${encodeURIComponent(id)}/pause`)
export const resume = (id) => post(`/runs/${encodeURIComponent(id)}/resume`)
export const setSpeed = (id, speed) => post(`/runs/${encodeURIComponent(id)}/speed`, { speed })
export const decide = (id, sid, accept) => post(`/runs/${encodeURIComponent(id)}/suggestions/${encodeURIComponent(sid)}`, { accept })
export const startBatch = (body) => post('/batch', body)
export const getBatch = (id) => request(`/batch/${encodeURIComponent(id)}`)
export const getBenchmark = () => request('/benchmark')

export function openStream(id, onTick, onClose) {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:'
  const socket = new WebSocket(`${scheme}//${location.host}/api/runs/${encodeURIComponent(id)}/stream`)
  socket.addEventListener('message', (event) => {
    try { onTick(JSON.parse(event.data)) } catch (error) { console.error('Invalid run stream message', error) }
  })
  socket.addEventListener('close', (event) => onClose?.(event.code))
  return { close: () => socket.close() }
}
