export function ScenarioPicker({ scenarios, selected, onSelect, seed, onSeed, speed, onSpeed, onRun, onToggle, onBatch, running, paused, finished, batching }) {
  return <aside className="lab-controls card">
    <div className="card-header"><h2>Simulation setup</h2></div>
    <div className="card-body lab-control-body">
      <label>Scenario<select value={selected} onChange={(event) => onSelect(event.target.value)}>{scenarios.map((scenario) => <option key={scenario.key} value={scenario.key}>{scenario.title}</option>)}</select></label>
      {scenarios.find((scenario) => scenario.key === selected)?.description && <p className="scenario-description">{scenarios.find((scenario) => scenario.key === selected).description}</p>}
      <label>Seed<input type="number" value={seed} onChange={(event) => onSeed(Number(event.target.value))} /></label>
      <label>Speed<select value={speed} onChange={(event) => onSpeed(Number(event.target.value))}><option value={30}>30 sim-min / sec</option><option value={60}>60 sim-min / sec</option><option value={120}>120 sim-min / sec</option><option value={240}>240 sim-min / sec</option></select></label>
      <button className="button-primary" type="button" onClick={onRun}>{running ? 'Restart run' : 'Run both'}</button>
      <button type="button" onClick={onToggle} disabled={!running || finished}>{paused ? 'Resume' : 'Pause'}</button>
      <button type="button" onClick={onBatch} disabled={batching}>{batching ? 'Running 20 seeds…' : 'Run 20 seeds'}</button>
    </div>
  </aside>
}
