export function Card({ title, children, actions }) {
  return (
    <section className="card">
      <header className="card-header">
        <h2>{title}</h2>
        <div className="card-actions">{actions}</div>
      </header>
      <div className="card-body">{children}</div>
    </section>
  )
}
