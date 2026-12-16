import { PatientCard } from './PatientCard.jsx'

export function UnitColumn({ column }) {
  const ratio = column.capacity ? Math.min(100, (column.used / column.capacity) * 100) : 0
  return <section className="cr-unit" aria-label={`${column.label} unit`}>
    <header className="cr-unit-heading"><strong>{column.label}</strong><span>{column.unit === 'WAITING' ? column.used : `${column.used}/${column.capacity ?? '–'}`}</span></header>
    {column.unit !== 'WAITING' && <><div className="cr-capacity"><span style={{ width: `${ratio}%` }} /></div><small>{column.used} {column.used === 1 ? "patient" : "patients"}</small></>}
    {column.patients.map((patient) => <PatientCard key={patient.id} patient={patient} />)}
  </section>
}
