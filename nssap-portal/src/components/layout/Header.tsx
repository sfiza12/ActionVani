import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ACADEMIC_YEAR } from '../../config/scholarshipSchemes';
import { useAuth } from '../../context/AuthContext';

type FontScale = 'sm' | 'md' | 'lg';

const FONT_SCALE_STORAGE_KEY = 'nssap_demo_font_scale';
const CONTRAST_STORAGE_KEY = 'nssap_demo_high_contrast';

export function Header() {
  const { student, logout } = useAuth();
  const navigate = useNavigate();

  const [fontScale, setFontScale] = useState<FontScale>(() => {
    try {
      const saved = window.localStorage.getItem(FONT_SCALE_STORAGE_KEY);
      if (saved === 'sm' || saved === 'md' || saved === 'lg') {
        return saved;
      }
    } catch {
      // Ignore storage restrictions
    }
    return 'md';
  });

  const [highContrast, setHighContrast] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(CONTRAST_STORAGE_KEY) === 'true';
    } catch {
      return false;
    }
  });

  useEffect(() => {
    const root = document.documentElement;
    root.classList.remove('font-scale-sm', 'font-scale-md', 'font-scale-lg');
    root.classList.add(`font-scale-${fontScale}`);
    try {
      window.localStorage.setItem(FONT_SCALE_STORAGE_KEY, fontScale);
    } catch {
      // Ignore storage restrictions
    }
  }, [fontScale]);

  useEffect(() => {
    const root = document.documentElement;
    if (highContrast) {
      root.classList.add('high-contrast');
    } else {
      root.classList.remove('high-contrast');
    }
    try {
      window.localStorage.setItem(CONTRAST_STORAGE_KEY, String(highContrast));
    } catch {
      // Ignore storage restrictions
    }
  }, [highContrast]);

  const handleLogout = () => {
    logout();
    navigate('/');
  };

  return (
    <header className="no-print">
      <a href="#main-content" className="skip-link">
        Skip to Main Content
      </a>

      {/* A. Compact Utility Bar */}
      <div className="utility-bar" role="region" aria-label="Portal utility and accessibility controls">
        <div className="portal-container utility-bar-inner">
          <div className="utility-group">
            <a href="#main-content" className="utility-link">
              Skip to Main Content
            </a>
            <span className="utility-divider" aria-hidden="true">
              |
            </span>
            <div className="utility-control-group" role="group" aria-label="Screen font size controls">
              <span className="sr-only">Font size:</span>
              <button
                type="button"
                className="utility-btn"
                aria-label="Decrease font size"
                aria-pressed={fontScale === 'sm'}
                onClick={() => setFontScale('sm')}
              >
                A-
              </button>
              <button
                type="button"
                className="utility-btn"
                aria-label="Standard font size"
                aria-pressed={fontScale === 'md'}
                onClick={() => setFontScale('md')}
              >
                A
              </button>
              <button
                type="button"
                className="utility-btn"
                aria-label="Increase font size"
                aria-pressed={fontScale === 'lg'}
                onClick={() => setFontScale('lg')}
              >
                A+
              </button>
            </div>
            <button
              type="button"
              className="utility-btn"
              aria-pressed={highContrast}
              onClick={() => setHighContrast((prev) => !prev)}
            >
              {highContrast ? 'Standard Contrast' : 'High Contrast'}
            </button>
          </div>

          <div className="utility-group">
            <Link to="/#contact" className="utility-link">
              Help
            </Link>
            <span className="utility-divider" aria-hidden="true">
              |
            </span>
            {student ? (
              <>
                <Link to="/dashboard" className="utility-link">
                  Dashboard ({student.username})
                </Link>
                <span className="utility-divider" aria-hidden="true">
                  |
                </span>
                <button type="button" className="utility-text-btn" onClick={handleLogout}>
                  Logout
                </button>
              </>
            ) : (
              <>
                <Link to="/login" className="utility-link">
                  Login
                </Link>
                <span className="utility-divider" aria-hidden="true">
                  |
                </span>
                <Link to="/register" className="utility-link">
                  Register
                </Link>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Explicit Demonstration Disclaimer */}
      <div className="demo-disclaimer-strip" role="note">
        Demonstration Portal – Not an Official Government Website
      </div>

      {/* B. Portal Header */}
      <div className="portal-header">
        <div className="portal-container portal-header-inner">
          <Link to="/" className="portal-brand" aria-label="National Student Scholarship Assistance Portal Home">
            <div className="nssap-emblem" aria-hidden="true">
              <span className="nssap-emblem-code">NSSAP</span>
              <span className="nssap-emblem-sub">PORTAL</span>
            </div>
            <div className="portal-brand-text">
              <p className="portal-title">National Student Scholarship Assistance Portal</p>
              <p className="portal-subtitle">Scholarship Application and Student Services</p>
            </div>
          </Link>

          <div className="academic-year-box" aria-label={`Academic Year ${ACADEMIC_YEAR}`}>
            <span className="academic-year-label">Academic Year</span>
            <span className="academic-year-value">{ACADEMIC_YEAR}</span>
          </div>
        </div>
      </div>
    </header>
  );
}
