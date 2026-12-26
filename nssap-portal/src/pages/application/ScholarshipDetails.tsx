import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import {
  evaluateSchemeEligibility,
  formatInr,
  SCHOLARSHIP_SCHEMES,
} from '../../config/scholarshipSchemes';
import { useApplication } from '../../context/ApplicationContext';
import {
  getEffectiveFamilyIncome,
  getQualifyingPercentage,
} from '../../services/applicationService';
import { ValidationErrors } from '../../types/application';

interface ScholarshipDetailsProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function ScholarshipDetails({
  errors,
  draftFeedback,
  onClearError,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
}: ScholarshipDetailsProps) {
  const { formData, updateSection, highlightedFieldId } = useApplication();
  const data = formData.scholarship;

  const setField = <K extends keyof typeof data>(key: K, value: (typeof data)[K], errorKey?: string) => {
    updateSection('scholarship', (prev) => ({
      ...prev,
      [key]: value,
      ...(key === 'previousScholarshipReceived' && value === 'No'
        ? { previousScholarshipDetails: '' }
        : {}),
    }));
    onClearError(errorKey ?? String(key));
  };

  const qualifyingPercentage = getQualifyingPercentage(formData);
  const annualFamilyIncome = getEffectiveFamilyIncome(formData);
  const assessment = evaluateSchemeEligibility({
    schemeId: data.schemeId,
    qualifyingPercentage,
    annualFamilyIncome,
    category: formData.personal.category,
  });

  const outcomeClass =
    assessment.outcome === 'eligible'
      ? 'notice-box-success'
      : assessment.outcome === 'criteria-not-met'
        ? 'notice-box-error'
        : 'notice-box-warning';

  const outcomeLabelClass =
    assessment.outcome === 'eligible'
      ? 'notice-label-success'
      : assessment.outcome === 'criteria-not-met'
        ? 'notice-label-error'
        : 'notice-label-warning';

  return (
    <FormSection
      title="Section G: Scholarship and Eligibility Details"
      subtitle="Select your demonstration scholarship scheme and review the illustrative eligibility summary."
      stepIndicator="Section 7 of 9"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
    >
      <div className="form-grid-2">
        <FormField
          id="scholarshipSchemeId"
          label="Scholarship Scheme Selection"
          required
          error={errors.scholarshipSchemeId}
          highlighted={highlightedFieldId === 'scholarshipSchemeId'}
        >
          <select
            id="scholarshipSchemeId"
            name="scholarshipSchemeId"
            className={`form-control ${errors.scholarshipSchemeId ? 'form-control-error' : ''}`}
            value={data.schemeId}
            onChange={(e) => setField('schemeId', e.target.value, 'scholarshipSchemeId')}
          >
            {SCHOLARSHIP_SCHEMES.map((scheme) => (
              <option key={scheme.id} value={scheme.id}>
                {scheme.name} (Min {scheme.minPercentage}% · Max {formatInr(scheme.maxFamilyIncome)})
              </option>
            ))}
          </select>
        </FormField>

        <FormField id="scholarshipAcademicYear" label="Academic Year" required>
          <input
            id="scholarshipAcademicYear"
            name="academicYear"
            type="text"
            readOnly
            className="form-control form-control-readonly tabular-nums"
            value={data.academicYear}
          />
        </FormField>
      </div>

      <div className="form-grid-2">
        <FormField
          id="applicationType"
          label="Application Type (Fresh / Renewal)"
          required
          error={errors.applicationType}
        >
          <select
            id="applicationType"
            name="applicationType"
            className={`form-control ${errors.applicationType ? 'form-control-error' : ''}`}
            value={data.applicationType}
            onChange={(e) => setField('applicationType', e.target.value as 'Fresh' | 'Renewal')}
          >
            <option value="Fresh">Fresh Application</option>
            <option value="Renewal">Renewal Application</option>
          </select>
        </FormField>

        <FormField
          id="scholarshipCategory"
          label="Scholarship Category"
          required
          error={errors.scholarshipCategory}
        >
          <select
            id="scholarshipCategory"
            name="scholarshipCategory"
            className={`form-control ${errors.scholarshipCategory ? 'form-control-error' : ''}`}
            value={data.scholarshipCategory}
            onChange={(e) => setField('scholarshipCategory', e.target.value)}
          >
            <option value="Post-Matric / Higher Education">Post-Matric / Higher Education</option>
            <option value="Merit-Based Academic">Merit-Based Academic</option>
            <option value="Need-Based Financial Assistance">Need-Based Financial Assistance</option>
          </select>
        </FormField>
      </div>

      <FormField
        id="reasonForApplying"
        label="Reason for Applying"
        required
        error={errors.reasonForApplying}
        hint="Briefly explain how this scholarship supports your academic goals (minimum 15 characters)."
      >
        <textarea
          id="reasonForApplying"
          name="reasonForApplying"
          rows={3}
          placeholder="Describe your educational plans and need for scholarship assistance..."
          className={`form-control form-textarea ${
            errors.reasonForApplying ? 'form-control-error' : ''
          }`}
          value={data.reasonForApplying}
          onChange={(e) => setField('reasonForApplying', e.target.value)}
        />
      </FormField>

      <div className="form-grid-2">
        <FormField
          id="previousScholarshipReceived"
          label="Previous Scholarship Received?"
          required
        >
          <select
            id="previousScholarshipReceived"
            name="previousScholarshipReceived"
            className="form-control"
            value={data.previousScholarshipReceived}
            onChange={(e) =>
              setField('previousScholarshipReceived', e.target.value as 'Yes' | 'No')
            }
          >
            <option value="No">No</option>
            <option value="Yes">Yes</option>
          </select>
        </FormField>

        {data.previousScholarshipReceived === 'Yes' && (
          <FormField
            id="previousScholarshipDetails"
            label="Previous Scholarship Details"
            required
            error={errors.previousScholarshipDetails}
          >
            <input
              id="previousScholarshipDetails"
              name="previousScholarshipDetails"
              type="text"
              placeholder="Scheme name, year, and amount (demo)"
              className={`form-control ${
                errors.previousScholarshipDetails ? 'form-control-error' : ''
              }`}
              value={data.previousScholarshipDetails}
              onChange={(e) => setField('previousScholarshipDetails', e.target.value)}
            />
          </FormField>
        )}
      </div>

      {/* Illustrative Eligibility Assessment Panel (Never Auto-Rejects) */}
      <div className={`notice-box ${outcomeClass}`} role="region" aria-label="Illustrative eligibility summary">
        <div className="eligibility-header-row">
          <span className={`notice-label ${outcomeLabelClass}`}>{assessment.label}</span>
          <span className="portal-section-meta">Illustrative Demonstration Check Only</span>
        </div>
        <p className="mt-sm mb-sm">{assessment.explanation}</p>

        {assessment.checks.length > 0 && (
          <div className="table-responsive">
            <table className="portal-table">
              <thead>
                <tr>
                  <th scope="col">Criteria</th>
                  <th scope="col">Entered Data</th>
                  <th scope="col">Check Status</th>
                </tr>
              </thead>
              <tbody>
                {assessment.checks.map((check) => (
                  <tr key={check.label}>
                    <td>{check.label}</td>
                    <td className="tabular-nums">{check.detail}</td>
                    <td>
                      <strong className={check.passed ? 'status-text-success' : 'status-text-warning'}>
                        {check.passed ? 'Met' : 'Needs Review'}
                      </strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="form-hint mt-sm mb-0">
          Note: Criteria shown are fictional demonstration rules, not official government norms.
          Applicants are not automatically blocked from continuing.
        </p>
      </div>
    </FormSection>
  );
}
