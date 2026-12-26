import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { Modal } from '../components/common/Modal';
import { Button } from '../components/common/Button';
import {
  ACADEMIC_YEAR,
  formatInr,
  SCHOLARSHIP_SCHEMES,
  ScholarshipSchemeConfig,
} from '../config/scholarshipSchemes';
import { useAuth } from '../context/AuthContext';
import { useApplication } from '../context/ApplicationContext';

export function LandingPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { student } = useAuth();
  const { startFreshApplication } = useApplication();
  const [selectedScheme, setSelectedScheme] = useState<ScholarshipSchemeConfig | null>(null);

  useEffect(() => {
    if (!location.hash) {
      return;
    }
    const targetId = location.hash.replace('#', '');
    const element = document.getElementById(targetId);
    if (element) {
      element.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [location.hash]);

  const handleApplyScheme = (schemeId?: string) => {
    if (student) {
      if (schemeId) {
        startFreshApplication(schemeId);
      }
      navigate('/apply');
    } else {
      navigate('/login');
    }
  };

  return (
    <div className="portal-container page-content-wrap">
      {/* D. Clean, Focused Hero Section */}
      <section className="hero-banner hero-banner-simple" aria-labelledby="hero-heading">
        <div className="hero-content">
          <div className="hero-kicker">
            National Student Scholarship Assistance Portal · Academic Year {ACADEMIC_YEAR}
          </div>
          <h1 id="hero-heading">Scholarship Assistance for Students</h1>
          <p className="hero-description">
            Apply for educational scholarships through a simple and structured application process.
          </p>
          <div className="hero-actions">
            <Button variant="primary" onClick={() => handleApplyScheme()}>
              <span>Apply for Scholarship</span>
              <ArrowRight size={16} aria-hidden="true" />
            </Button>
            <Link to={student ? '/dashboard' : '/login'} className="btn btn-secondary">
              {student ? 'Go to Student Dashboard' : 'Student Login'}
            </Link>
          </div>
        </div>
      </section>

      {/* E. Available Scholarship Schemes */}
      <section id="scholarships" className="portal-section" aria-labelledby="schemes-heading">
        <div className="portal-section-header">
          <h2 id="schemes-heading" className="portal-section-title">
            Available Scholarship Schemes
          </h2>
          <span className="portal-section-meta">Academic Year {ACADEMIC_YEAR}</span>
        </div>
        <div className="portal-section-body">
          <div className="schemes-grid">
            {SCHOLARSHIP_SCHEMES.map((scheme) => (
              <article key={scheme.id} className="scheme-card">
                <div className="scheme-card-header">
                  <div className="scheme-card-kicker">{scheme.code}</div>
                  <h3 className="scheme-card-title">{scheme.name}</h3>
                </div>
                <div className="scheme-card-body">
                  <p className="scheme-card-desc">{scheme.shortDescription}</p>
                  <p className="scheme-eligibility-summary">
                    <strong>Eligibility:</strong> {scheme.eligibilitySummary}
                  </p>
                  <div className="scheme-card-footer">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setSelectedScheme(scheme)}
                    >
                      View Details
                    </Button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* F. Important Instructions */}
      <section id="guidelines" className="portal-section" aria-labelledby="instructions-heading">
        <div className="portal-section-header">
          <h2 id="instructions-heading" className="portal-section-title">
            Important Instructions
          </h2>
          <span className="portal-section-meta">Before You Apply</span>
        </div>
        <div className="portal-section-body">
          <div className="instructions-grid">
            <div className="instruction-block">
              <h3>Required Documents</h3>
              <ul className="guidelines-list">
                <li>Recent passport photograph and student signature (JPG/PNG).</li>
                <li>10th and 12th standard marksheets and current bonafide certificate.</li>
                <li>Family income certificate, domicile certificate, and college ID card.</li>
                <li>Bank passbook first page (and caste/disability certificate where applicable).</li>
              </ul>
            </div>

            <div className="instruction-block">
              <h3>Eligibility Information</h3>
              <ul className="guidelines-list">
                <li>
                  Merit-Based: Minimum 75% in qualifying exam and family income up to ₹3,00,000.
                </li>
                <li>
                  Post-Matric: Minimum 50% in qualifying exam and family income up to ₹2,50,000.
                </li>
                <li>
                  Financial Assistance: Minimum 45% in qualifying exam and income up to ₹2,00,000.
                </li>
                <li>All eligibility thresholds above are fictional demonstration criteria.</li>
              </ul>
            </div>

            <div className="instruction-block">
              <h3>Application Guidelines</h3>
              <ul className="guidelines-list">
                <li>Register a student demo account or sign in using demo credentials.</li>
                <li>Complete all sections (A to I) carefully; non-sensitive drafts auto-save.</li>
                <li>Review your masked application preview and complete the local CAPTCHA check.</li>
                <li>Do not enter real Aadhaar numbers, passwords, or real banking information.</li>
              </ul>
            </div>
          </div>
        </div>
      </section>

      {/* Concise About & Contact Reference for Navigation Anchors */}
      <div className="landing-info-row">
        <section id="about" className="portal-section" aria-labelledby="about-heading">
          <div className="portal-section-header">
            <h2 id="about-heading" className="portal-section-title">
              About NSSAP
            </h2>
          </div>
          <div className="portal-section-body">
            <p className="mb-0">
              The National Student Scholarship Assistance Portal (NSSAP) is an independent
              demonstration portal designed to model structured Indian student scholarship workflows.
              It operates standalone in your browser and is architected to support future voice-based
              form filling via the separate ActionVani Android application.
            </p>
          </div>
        </section>

        <section id="contact" className="portal-section" aria-labelledby="contact-heading">
          <div className="portal-section-header">
            <h2 id="contact-heading" className="portal-section-title">
              Help &amp; Contact (Demo)
            </h2>
          </div>
          <div className="portal-section-body">
            <p>
              <strong>Student Helpdesk:</strong> 1800-000-0123 (Fictional)
            </p>
            <p>
              <strong>Support Email:</strong> helpdesk-demo@nssap.example.org
            </p>
            <p className="mb-0">
              <strong>Demo Login Account:</strong> Username <code>rahul.demo</code> · Password{' '}
              <code>Demo@1234</code>
            </p>
          </div>
        </section>
      </div>

      {/* Scheme View Details Modal */}
      <Modal
        isOpen={Boolean(selectedScheme)}
        title={selectedScheme ? selectedScheme.name : ''}
        onClose={() => setSelectedScheme(null)}
        footer={
          <>
            <Button variant="outline" onClick={() => setSelectedScheme(null)}>
              Close
            </Button>
            {selectedScheme && (
              <Button
                variant="primary"
                onClick={() => {
                  const id = selectedScheme.id;
                  setSelectedScheme(null);
                  handleApplyScheme(id);
                }}
              >
                Apply Under This Scheme
              </Button>
            )}
          </>
        }
      >
        {selectedScheme && (
          <div>
            <p>{selectedScheme.shortDescription}</p>
            <div className="table-responsive">
              <table className="portal-table">
                <tbody>
                  <tr>
                    <th>Scheme Code</th>
                    <td className="tabular-nums">{selectedScheme.code}</td>
                  </tr>
                  <tr>
                    <th>Minimum Qualifying Percentage</th>
                    <td className="tabular-nums">{selectedScheme.minPercentage}%</td>
                  </tr>
                  <tr>
                    <th>Maximum Annual Family Income</th>
                    <td className="tabular-nums">{formatInr(selectedScheme.maxFamilyIncome)}</td>
                  </tr>
                  <tr>
                    <th>Indicative Annual Support</th>
                    <td>{selectedScheme.indicativeAnnualSupport}</td>
                  </tr>
                  <tr>
                    <th>Application Deadline (Demo)</th>
                    <td className="tabular-nums">{selectedScheme.applicationDeadline}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <h3 className="mt-sm mb-sm">Key Demonstration Criteria</h3>
            <ul className="guidelines-list">
              {selectedScheme.requiredHighlights.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
            <p className="form-hint mt-sm mb-0">
              Note: Criteria shown are fictional demonstration rules and do not represent an
              official government scheme.
            </p>
          </div>
        )}
      </Modal>
    </div>
  );
}
