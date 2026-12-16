import { LevelBadge } from './LevelBadge.jsx'

export function PatientCard({ patient }) {
  return <article className="cr-patient">
    <div className="cr-patient-top"><strong>P-{patient.id}</strong><LevelBadge level={patient.level} /></div>
    <span>{patient.waited ?? 0} min waiting</span>
    {patient.over_target && <span className="cr-over-target">Over target</span>}
  </article>
}
