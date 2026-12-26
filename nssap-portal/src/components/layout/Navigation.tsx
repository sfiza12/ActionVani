import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Menu, X } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';

interface NavItemConfig {
  label: string;
  to: string;
  hash?: string;
}

const BASE_NAV_ITEMS: NavItemConfig[] = [
  { label: 'Home', to: '/' },
  { label: 'About', to: '/#about', hash: '#about' },
  { label: 'Scholarships', to: '/#scholarships', hash: '#scholarships' },
  { label: 'Guidelines', to: '/#guidelines', hash: '#guidelines' },
  { label: 'Contact', to: '/#contact', hash: '#contact' },
];

export function Navigation() {
  const { student } = useAuth();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const location = useLocation();

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [location.pathname, location.hash]);

  const navItems: NavItemConfig[] = student
    ? [
        ...BASE_NAV_ITEMS,
        { label: 'Dashboard', to: '/dashboard' },
        { label: 'Application Form', to: '/apply' },
      ]
    : BASE_NAV_ITEMS;

  const isNavActive = (item: NavItemConfig): boolean => {
    if (item.hash) {
      return location.pathname === '/' && location.hash === item.hash;
    }
    if (item.to === '/') {
      return location.pathname === '/' && !location.hash;
    }
    return location.pathname.startsWith(item.to);
  };

  return (
    <nav className="main-nav no-print" aria-label="Main Portal Navigation">
      <div className="portal-container">
        <div className="main-nav-mobile-bar">
          <span className="main-nav-mobile-label">Navigation Menu</span>
          <button
            type="button"
            className="nav-toggle-btn"
            aria-expanded={mobileMenuOpen}
            aria-controls="primary-navigation-list"
            onClick={() => setMobileMenuOpen((prev) => !prev)}
          >
            {mobileMenuOpen ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
            <span>{mobileMenuOpen ? 'Close' : 'Menu'}</span>
          </button>
        </div>

        <ul
          id="primary-navigation-list"
          className={`nav-list ${mobileMenuOpen ? 'is-open' : ''}`}
        >
          {navItems.map((item) => (
            <li key={item.label} className="nav-item">
              <Link
                to={item.to}
                className={`nav-link ${isNavActive(item) ? 'is-active' : ''}`}
                aria-current={isNavActive(item) ? 'page' : undefined}
              >
                {item.label}
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </nav>
  );
}
