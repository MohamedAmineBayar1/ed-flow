import { useState } from 'react'
import { Card } from './components/Card.jsx'
import { NavBar } from './components/NavBar.jsx'
import { ControlRoom } from './pages/ControlRoom.jsx'

const tabs = [
  { id: 'lab', label: 'Simulation Lab', task: 16 },
  { id: 'control', label: 'Control Room', task: 17 },
  { id: 'benchmark', label: 'Benchmark report', task: 18 },
]

export default function App() {
  const [activeTab, setActiveTab] = useState('lab')
  const active = tabs.find((tab) => tab.id === activeTab)

  return (
    <main className="app-shell">
      <header className="page-header">
        <div>
          <p className="eyebrow">Emergency department operations</p>
          <h1>ED Flow</h1>
        </div>
        <span className="status-pill"><span className="status-dot" />Simulation workspace</span>
      </header>
      <NavBar tabs={tabs} activeTab={activeTab} onTabChange={setActiveTab} />
      <section className="page-content" aria-live="polite">
        {activeTab === 'control' ? <ControlRoom /> : <Card title={active.label}><p className="placeholder-copy">Coming in Task {active.task}</p></Card>}
      </section>
    </main>
  )
}
