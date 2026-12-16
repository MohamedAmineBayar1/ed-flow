export function NavBar({ tabs, activeTab, onTabChange }) {
  return (
    <nav className="nav-bar" aria-label="Main navigation">
      {tabs.map((tab) => (
        <button
          className="nav-tab"
          type="button"
          key={tab.id}
          aria-current={activeTab === tab.id ? 'page' : undefined}
          onClick={() => onTabChange(tab.id)}
        >
          {tab.label}
        </button>
      ))}
    </nav>
  )
}
