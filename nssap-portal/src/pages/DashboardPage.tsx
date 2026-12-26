import { Link, useNavigate } from 'react-router-dom';
import { FileCheck2, FilePlus2, FolderOpen, LogOut } from 'lucide-react';
import { Button } from '../components/common/Button';
import { ACADEMIC_YEAR } from '../config/scholarshipSchemes';
import { useApplication } from '../context/ApplicationContext';
import { useAuth } from '../context/AuthContext';

export function DashboardPage() {
  const { student, logout } = useAuth();
  const { hasSavedDraft, lastSavedAt, submissions, startFreshApplication } = useApplication();
  const navigate = useNavigate();

  if (!student) {
    return (
      <div className="portal-container page-content-wrap">
        <div className="auth-card-wrap">
          <section className="portal-section" aria-labelledby="login-required-heading">
            <div className="portal-section-header">
              <h1 id="login-required-heading" className="portal-section-title">
                Student Login Required
              </h1>
            </div>
            <div className="portal-section-body">
              <p>
                Please sign in with your demonstration student account to access the Student
                Dashboard and scholarship application form.
              </p>
              <div className="form-actions-row">
                <Link to="/login" className="btn btn-primary">
                  Proceed to Student Login
                </Link>
                <Link to="/register" className="btn btn-secondary">
                  Register New Account
                </Link>
              </div>
            </div>
          </section>
        </div>
      </div>
    );
  }

  const handleStartNew = () => {
    startFreshApplication();
    navigate('/apply');
  };

  const handleLogout = () => {
    logout();
    navigate('/');
  };

  const currentStatusText = hasSavedDraft
    ? 'Draft in Progress (Saved Locally)'
    : submissions.length > 0
      ? `Submitted (${submissions[0].referenceNumber})`
      : 'Not Started';

  return (
    <div className="portal-container page-content-wrap">
      {/* Welcome & Logout Bar */}
      <section className="portal-section" aria-labelledby="dashboard-welcome-heading">
        <div className="portal-section-header">
          <div>
            <h1 id="dashboard-welcome-heading" className="portal-section-title">
              Welcome, {student.fullName}
            </h1>
            <p className="section-subtitle-text">
              Student Dashboard · Academic Year {ACADEMIC_YEAR}
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={handleLogout}>
            <LogOut size={15} aria-hidden="true" />
            <span>Logout</span>
          </Button>
        </div>

        <div className="portal-section-body">
          <div className="dashboard-summary-grid">
            <div className="summary-tile">
              <div className="summary-tile-label">Academic Year</div>
              <div className="summary-tile-value">{ACADEMIC_YEAR}</div>
            </div>
            <div className="summary-tile">
              <div className="summary-tile-label">Application Status</div>
              <div className="summary-tile-value summary-tile-value-sm">{currentStatusText}</div>
            </div>
            <div className="summary-tile">
              <div className="summary-tile-label">Submitted Applications</div>
              <div className="summary-tile-value tabular-nums">{submissions.length}</div>
            </div>
          </div>

          <div className="dashboard-actions-bar">
            {hasSavedDraft && (
              <Link to="/apply" className="btn btn-primary">
                <FolderOpen size={16} aria-hidden="true" />
                <span>Continue Saved Application</span>
              </Link>
            )}
            <Button
              variant={hasSavedDraft ? 'secondary' : 'primary'}
              onClick={handleStartNew}
            >
              <FilePlus2 size={16} aria-hidden="true" />
              <span>Start New Application</span>
            </Button>
          </div>

          {hasSavedDraft && lastSavedAt && (
            <p className="form-hint mt-sm mb-0">
              Last draft auto-saved on{' '}
              {new Date(lastSavedAt).toLocaleString('en-IN', {
                dateStyle: 'medium',
                timeStyle: 'short',
              })}
              . Note: Bank account details are intentionally excluded from LocalStorage drafts.
            </p>
          )}
        </div>
      </section>

      <div className="dashboard-two-col">
        {/* Previously Submitted Applications */}
        <section className="portal-section" aria-labelledby="submitted-apps-heading">
          <div className="portal-section-header">
            <h2 id="submitted-apps-heading" className="portal-section-title">
              Previously Submitted Applications
            </h2>
            <span className="portal-section-meta tabular-nums">{submissions.length} record(s)</span>
          </div>
          <div className="portal-section-body">
            {submissions.length === 0 ? (
              <p className="mb-0">
                No scholarship applications submitted yet in this demonstration account. Select{' '}
                <strong>Start New Application</strong> above to begin.
              </p>
            ) : (
              <div className="table-responsive">
                <table className="portal-table portal-table-stack">
                  <thead>
                    <tr>
                      <th scope="col">Reference No.</th>
                      <th scope="col">Scheme</th>
                      <th scope="col">Submitted On</th>
                      <th scope="col">Status</th>
                      <th scope="col">Receipt</th>
                    </tr>
                  </thead>
                  <tbody>
                    {submissions.map((item) => (
                      <tr key={item.referenceNumber}>
                        <td data-label="Reference No." className="tabular-nums">
                          <strong>{item.referenceNumber}</strong>
                        </td>
                        <td data-label="Scheme">{item.schemeName}</td>
                        <td data-label="Submitted On" className="tabular-nums">
                          {new Date(item.submittedAt).toLocaleDateString('en-IN')}
                        </td>
                        <td data-label="Status">
                          <span className="status-text-success">{item.status}</span>
                        </td>
                        <td data-label="Receipt">
                          <Link
                            to={`/acknowledgement/${encodeURIComponent(item.referenceNumber)}`}
                            className="inline-action-link"
                          >
                            <FileCheck2 size={14} aria-hidden="true" /> View Receipt
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>

        {/* Student Profile Information */}
        <section className="portal-section" aria-labelledby="profile-info-heading">
          <div className="portal-section-header">
            <h2 id="profile-info-heading" className="portal-section-title">
              Profile Information
            </h2>
          </div>
          <div className="portal-section-body">
            <dl className="profile-dl">
              <div className="profile-dl-row">
                <dt>Full Name</dt>
                <dd>{student.fullName}</dd>
              </div>
              <div className="profile-dl-row">
                <dt>Username</dt>
                <dd>{student.username}</dd>
              </div>
              <div className="profile-dl-row">
                <dt>Email Address</dt>
                <dd>{student.email}</dd>
              </div>
              <div className="profile-dl-row">
                <dt>Mobile Number</dt>
                <dd className="tabular-nums">{student.mobile}</dd>
              </div>
              <div className="profile-dl-row">
                <dt>Academic Year</dt>
                <dd className="tabular-nums">{student.academicYear}</dd>
              </div>
            </dl>
          </div>
        </section>
      </div>
    </div>
  );
}
