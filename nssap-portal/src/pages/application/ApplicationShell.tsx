import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Button } from '../../components/common/Button';
import { ProgressTracker } from '../../components/forms/ProgressTracker';
import { useApplication } from '../../context/ApplicationContext';
import { useAuth } from '../../context/AuthContext';
import { APPLICATION_SECTIONS, validateSection } from '../../services/applicationService';
import { demoAdapter } from '../../services/integration/DemoAdapter';
import { IntegrationEventType } from '../../services/integration/integrationTypes';
import { ApplicationSectionId, ValidationErrors } from '../../types/application';
import { AcademicDetails } from './AcademicDetails';
import { AddressDetails } from './AddressDetails';
import { ApplicationPreview } from './ApplicationPreview';
import { BankDetails } from './BankDetails';
import { CaptchaPage } from './CaptchaPage';
import { CurrentEducation } from './CurrentEducation';
import { DocumentUpload } from './DocumentUpload';
import { FamilyDetails } from './FamilyDetails';
import { PersonalDetails } from './PersonalDetails';
import { ScholarshipDetails } from './ScholarshipDetails';

const SECTION_ORDER: ApplicationSectionId[] = APPLICATION_SECTIONS.map((s) => s.id);

export function ApplicationShell() {
  const { student } = useAuth();
  const {
    formData,
    lastSavedAt,
    saveDraftNow,
    submitFinalApplication,
    getCompletionMap,
  } = useApplication();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  const [activeSection, setActiveSection] = useState<ApplicationSectionId>('personal');
  const [errors, setErrors] = useState<ValidationErrors>({});
  const [draftFeedback, setDraftFeedback] = useState<string>('');

  // Developer-only event simulator is strictly hidden on normal student-facing UI
  // and enabled ONLY when explicitly requested via ?dev=simulator
  const isDevSimulatorEnabled = searchParams.get('dev') === 'simulator';
  const [devFieldId, setDevFieldId] = useState('studentName');
  const [devFieldValue, setDevFieldValue] = useState('Rahul Kumar');

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, [activeSection]);

  if (!student) {
    return (
      <div className="portal-container page-content-wrap">
        <div className="auth-card-wrap">
          <section className="portal-section" aria-labelledby="apply-auth-heading">
            <div className="portal-section-header">
              <h1 id="apply-auth-heading" className="portal-section-title">
                Student Login Required to Apply
              </h1>
            </div>
            <div className="portal-section-body">
              <p>
                Please sign in with your demonstration student account (or register a new account)
                to complete and save your scholarship application.
              </p>
              <div className="form-actions-row">
                <Link to="/login" className="btn btn-primary">
                  Student Login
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

  const completionMap = getCompletionMap();
  const currentIndex = SECTION_ORDER.indexOf(activeSection);

  const handleClearError = (field: string) => {
    if (errors[field]) {
      setErrors((prev) => {
        const next = { ...prev };
        delete next[field];
        return next;
      });
    }
  };

  const handleSaveDraft = () => {
    saveDraftNow();
    setDraftFeedback(
      'Application progress saved to local browser storage (bank account details are excluded for security).'
    );
    window.setTimeout(() => {
      setDraftFeedback('');
    }, 4000);
  };

  const handleSelectSection = (target: ApplicationSectionId) => {
    setErrors({});
    setDraftFeedback('');
    setActiveSection(target);
  };

  const handlePrevious = () => {
    if (currentIndex > 0) {
      handleSelectSection(SECTION_ORDER[currentIndex - 1]);
    }
  };

  const handleSaveAndContinue = () => {
    const validationErrors = validateSection(activeSection, formData);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      setDraftFeedback('');
      return;
    }

    setErrors({});
    saveDraftNow();
    if (currentIndex < SECTION_ORDER.length - 1) {
      setActiveSection(SECTION_ORDER[currentIndex + 1]);
    }
  };

  const handleConfirmFinalSubmission = () => {
    const record = submitFinalApplication();
    navigate(`/acknowledgement/${encodeURIComponent(record.referenceNumber)}`);
  };

  return (
    <div className="portal-container page-content-wrap">
      <nav className="breadcrumb-bar" aria-label="Breadcrumb">
        <Link to="/">Home</Link>
        <span aria-hidden="true">/</span>
        <Link to="/dashboard">Student Dashboard</Link>
        <span aria-hidden="true">/</span>
        <span aria-current="page">Scholarship Application Form</span>
      </nav>

      <ProgressTracker
        activeSection={activeSection}
        completionMap={completionMap}
        onSelectSection={handleSelectSection}
        lastSavedAt={lastSavedAt}
      />

      {isDevSimulatorEnabled && (
        <section className="portal-section" aria-label="Developer Event Simulator">
          <div className="portal-section-header">
            <h2 className="portal-section-title">
              Developer-Only ActionVani Event Simulator (Local DemoAdapter)
            </h2>
            <span className="portal-section-meta">Session: {demoAdapter.getSessionId()}</span>
          </div>
          <div className="portal-section-body">
            <div className="form-grid-3">
              <div className="form-group">
                <label htmlFor="devSimFieldId" className="form-label">
                  Target Field ID
                </label>
                <select
                  id="devSimFieldId"
                  className="form-control"
                  value={devFieldId}
                  onChange={(e) => setDevFieldId(e.target.value)}
                >
                  <option value="studentName">studentName</option>
                  <option value="gender">gender</option>
                  <option value="domicileState">domicileState</option>
                  <option value="annualFamilyIncome">annualFamilyIncome</option>
                  <option value="commDistrict">commDistrict</option>
                  <option value="institutionName">institutionName</option>
                  <option value="scholarshipSchemeId">scholarshipSchemeId</option>
                </select>
              </div>
              <div className="form-group">
                <label htmlFor="devSimValue" className="form-label">
                  Simulated Value
                </label>
                <input
                  id="devSimValue"
                  type="text"
                  className="form-control"
                  value={devFieldValue}
                  onChange={(e) => setDevFieldValue(e.target.value)}
                />
              </div>
              <div className="form-group dev-sim-actions">
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() =>
                    demoAdapter.simulateFieldEvent(
                      devFieldId,
                      devFieldValue,
                      IntegrationEventType.FIELD_UPDATE
                    )
                  }
                >
                  Dispatch FIELD_UPDATE
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => demoAdapter.startDemo('/apply')}
                >
                  Run Sequence
                </Button>
              </div>
            </div>
          </div>
        </section>
      )}

      {activeSection === 'personal' && (
        <PersonalDetails
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'address' && (
        <AddressDetails
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'family' && (
        <FamilyDetails
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'academic10' && (
        <AcademicDetails
          level="10th"
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'academic12' && (
        <AcademicDetails
          level="12th"
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'currentEducation' && (
        <CurrentEducation
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'scholarship' && (
        <ScholarshipDetails
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'bank' && (
        <BankDetails
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'documents' && (
        <DocumentUpload
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onSaveAndContinue={handleSaveAndContinue}
        />
      )}

      {activeSection === 'preview' && (
        <ApplicationPreview
          errors={errors}
          draftFeedback={draftFeedback}
          onClearError={handleClearError}
          onEditSection={handleSelectSection}
          onPrevious={handlePrevious}
          onSaveDraft={handleSaveDraft}
          onProceedToCaptcha={handleSaveAndContinue}
        />
      )}

      {activeSection === 'captcha' && (
        <CaptchaPage
          onPrevious={handlePrevious}
          onConfirmSubmit={handleConfirmFinalSubmission}
        />
      )}
    </div>
  );
}
