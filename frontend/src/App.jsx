import { useState } from 'react'
import { NavBar } from './components/NavBar.jsx'
import Lab from './pages/Lab.jsx'
import { ControlRoom } from './pages/ControlRoom.jsx'
import Benchmark from './pages/Benchmark.jsx'

const tabs = [
  { id: 'lab', label: 'Simulation Lab' },
  { id: 'control', label: 'Control Room' },
  { id: 'benchmark', label: 'Benchmark report' },
]

const pages = { lab: Lab, control: ControlRoom, benchmark: Benchmark }

export default function App() {
  const [activeTab, setActiveTab] = useState('lab')
  const Page = pages[activeTab]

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
        <Page />
      </section>
    </main>
  )
}
