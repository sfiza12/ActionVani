import { Link } from 'react-router-dom';
import { ACADEMIC_YEAR } from '../../config/scholarshipSchemes';

export function Footer() {
  return (
    <footer className="portal-footer no-print" role="contentinfo">
      <div className="portal-container footer-grid">
        <section aria-labelledby="footer-about-heading">
          <h2 id="footer-about-heading" className="footer-heading">
            About
          </h2>
          <p className="footer-text">
            National Student Scholarship Assistance Portal (NSSAP) is a standalone demonstration
            portal illustrating structured scholarship application workflows for Academic Year{' '}
            {ACADEMIC_YEAR}.
          </p>
        </section>

        <section aria-labelledby="footer-links-heading">
          <h2 id="footer-links-heading" className="footer-heading">
            Important Links
          </h2>
          <ul className="footer-links">
            <li>
              <Link to="/">Home</Link>
            </li>
            <li>
              <Link to="/#scholarships">Available Schemes</Link>
            </li>
            <li>
              <Link to="/#guidelines">Application Guidelines</Link>
            </li>
            <li>
              <Link to="/login">Student Login</Link>
            </li>
            <li>
              <Link to="/register">Student Registration</Link>
            </li>
          </ul>
        </section>

        <section aria-labelledby="footer-contact-heading">
          <h2 id="footer-contact-heading" className="footer-heading">
            Contact
          </h2>
          <p className="footer-text">Demo Helpdesk: 1800-000-0123 (Fictional)</p>
          <p className="footer-text">Email: helpdesk-demo@nssap.example.org</p>
          <p className="footer-text">
            Student Services Wing, Demo Secretariat, New Delhi – 110001 (Fictional)
          </p>
        </section>

        <section aria-labelledby="footer-privacy-heading">
          <h2 id="footer-privacy-heading" className="footer-heading">
            Privacy Policy
          </h2>
          <p className="footer-text">
            This demonstration runs entirely in your browser. Do not enter real Aadhaar numbers,
            passwords, or actual banking details. Bank information is never stored in browser
            LocalStorage.
          </p>
        </section>
      </div>

      <div className="footer-bottom">
        <div className="portal-container footer-bottom-inner">
          <span>
            <strong>Demonstration Portal – Not an Official Government Website.</strong>
          </span>
          <span>NSSAP · Academic Year {ACADEMIC_YEAR}</span>
        </div>
      </div>
    </footer>
  );
}
