import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import { formatInr } from '../../config/scholarshipSchemes';
import { useApplication } from '../../context/ApplicationContext';
import { ValidationErrors } from '../../types/application';

interface FamilyDetailsProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function FamilyDetails({
  errors,
  draftFeedback,
  onClearError,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
}: FamilyDetailsProps) {
  const { formData, updateSection } = useApplication();
  const data = formData.family;
  const hasGuardian = Boolean(formData.personal.guardianName.trim());

  const setField = (key: keyof typeof data, value: string, errorKey?: string) => {
    updateSection('family', (prev) => {
      const next = { ...prev, [key]: value };
      if (key === 'fatherAnnualIncome' || key === 'motherAnnualIncome') {
        const fInc = Number(key === 'fatherAnnualIncome' ? value : prev.fatherAnnualIncome) || 0;
        const mInc = Number(key === 'motherAnnualIncome' ? value : prev.motherAnnualIncome) || 0;
        const computedSum = String(fInc + mInc);
        next.totalAnnualFamilyIncome = computedSum;
      }
      return next;
    });

    if (key === 'totalAnnualFamilyIncome') {
      updateSection('personal', (prev) => ({ ...prev, annualFamilyIncome: value }));
    } else if (key === 'fatherAnnualIncome' || key === 'motherAnnualIncome') {
      const fInc = Number(key === 'fatherAnnualIncome' ? value : data.fatherAnnualIncome) || 0;
      const mInc = Number(key === 'motherAnnualIncome' ? value : data.motherAnnualIncome) || 0;
      updateSection('personal', (prev) => ({
        ...prev,
        annualFamilyIncome: String(fInc + mInc),
      }));
    }

    onClearError(errorKey ?? String(key));
  };

  const componentSum =
    (Number(data.fatherAnnualIncome) || 0) + (Number(data.motherAnnualIncome) || 0);

  return (
    <FormSection
      title="Section C: Family and Income Details"
      subtitle="Enter parent occupations, annual income components, household size, and demonstration income certificate details."
      stepIndicator="Section 3 of 9"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
    >
      <div className="notice-box notice-box-info" role="note">
        <span className="notice-label notice-label-info">Eligibility Note:</span>
        Scholarship income eligibility is evaluated dynamically according to the demonstration
        scheme selected in Section G (Merit-Based: up to ₹3,00,000 · Post-Matric: up to ₹2,50,000 ·
        Financial Assistance: up to ₹2,00,000).
      </div>

      <div className="form-grid-3">
        <FormField
          id="familyFatherName"
          label="Father's Name"
          required
          error={errors.familyFatherName}
        >
          <input
            id="familyFatherName"
            name="familyFatherName"
            type="text"
            className={`form-control ${errors.familyFatherName ? 'form-control-error' : ''}`}
            value={data.fatherName}
            onChange={(e) => setField('fatherName', e.target.value, 'familyFatherName')}
          />
        </FormField>

        <FormField
          id="fatherOccupation"
          label="Father's Occupation"
          required
          error={errors.fatherOccupation}
        >
          <input
            id="fatherOccupation"
            name="fatherOccupation"
            type="text"
            placeholder="e.g. Agriculture / Private Service"
            className={`form-control ${errors.fatherOccupation ? 'form-control-error' : ''}`}
            value={data.fatherOccupation}
            onChange={(e) => setField('fatherOccupation', e.target.value)}
          />
        </FormField>

        <FormField
          id="fatherAnnualIncome"
          label="Father's Annual Income (INR)"
          required
          error={errors.fatherAnnualIncome}
        >
          <input
            id="fatherAnnualIncome"
            name="fatherAnnualIncome"
            type="number"
            min={0}
            placeholder="0 if not earning"
            className={`form-control ${errors.fatherAnnualIncome ? 'form-control-error' : ''}`}
            value={data.fatherAnnualIncome}
            onChange={(e) => setField('fatherAnnualIncome', e.target.value)}
          />
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="familyMotherName"
          label="Mother's Name"
          required
          error={errors.familyMotherName}
        >
          <input
            id="familyMotherName"
            name="familyMotherName"
            type="text"
            className={`form-control ${errors.familyMotherName ? 'form-control-error' : ''}`}
            value={data.motherName}
            onChange={(e) => setField('motherName', e.target.value, 'familyMotherName')}
          />
        </FormField>

        <FormField
          id="motherOccupation"
          label="Mother's Occupation"
          required
          error={errors.motherOccupation}
        >
          <input
            id="motherOccupation"
            name="motherOccupation"
            type="text"
            placeholder="e.g. Homemaker / Self-Employed"
            className={`form-control ${errors.motherOccupation ? 'form-control-error' : ''}`}
            value={data.motherOccupation}
            onChange={(e) => setField('motherOccupation', e.target.value)}
          />
        </FormField>

        <FormField
          id="motherAnnualIncome"
          label="Mother's Annual Income (INR)"
          required
          error={errors.motherAnnualIncome}
        >
          <input
            id="motherAnnualIncome"
            name="motherAnnualIncome"
            type="number"
            min={0}
            placeholder="0 if not earning"
            className={`form-control ${errors.motherAnnualIncome ? 'form-control-error' : ''}`}
            value={data.motherAnnualIncome}
            onChange={(e) => setField('motherAnnualIncome', e.target.value)}
          />
        </FormField>
      </div>

      {hasGuardian && (
        <FormField
          id="guardianOccupation"
          label={`Guardian Occupation (${formData.personal.guardianName})`}
          required
          error={errors.guardianOccupation}
        >
          <input
            id="guardianOccupation"
            name="guardianOccupation"
            type="text"
            className={`form-control ${errors.guardianOccupation ? 'form-control-error' : ''}`}
            value={data.guardianOccupation}
            onChange={(e) => setField('guardianOccupation', e.target.value)}
          />
        </FormField>
      )}

      <div className="form-grid-3">
        <FormField
          id="totalAnnualFamilyIncome"
          label="Total Annual Family Income (INR)"
          required
          error={errors.totalAnnualFamilyIncome}
          hint={`Sum of Father + Mother income: ${formatInr(componentSum)}`}
        >
          <input
            id="totalAnnualFamilyIncome"
            name="totalAnnualFamilyIncome"
            type="number"
            min={0}
            className={`form-control ${errors.totalAnnualFamilyIncome ? 'form-control-error' : ''}`}
            value={data.totalAnnualFamilyIncome}
            onChange={(e) => setField('totalAnnualFamilyIncome', e.target.value)}
          />
        </FormField>

        <FormField
          id="familyMembersCount"
          label="Number of Family Members"
          required
          error={errors.familyMembersCount}
        >
          <input
            id="familyMembersCount"
            name="familyMembersCount"
            type="number"
            min={1}
            max={30}
            className={`form-control ${errors.familyMembersCount ? 'form-control-error' : ''}`}
            value={data.familyMembersCount}
            onChange={(e) => setField('familyMembersCount', e.target.value)}
          />
        </FormField>

        <FormField
          id="earningMembersCount"
          label="Number of Earning Members"
          required
          error={errors.earningMembersCount}
        >
          <input
            id="earningMembersCount"
            name="earningMembersCount"
            type="number"
            min={0}
            max={20}
            className={`form-control ${errors.earningMembersCount ? 'form-control-error' : ''}`}
            value={data.earningMembersCount}
            onChange={(e) => setField('earningMembersCount', e.target.value)}
          />
        </FormField>
      </div>

      <fieldset className="form-fieldset">
        <legend className="form-legend">Family Income Certificate Details (Demo)</legend>
        <div className="form-grid-3">
          <FormField
            id="incomeCertificateNumber"
            label="Income Certificate Number (Demo)"
            required
            error={errors.incomeCertificateNumber}
          >
            <input
              id="incomeCertificateNumber"
              name="incomeCertificateNumber"
              type="text"
              placeholder="e.g. INC-DEMO-2026-4412"
              className={`form-control ${
                errors.incomeCertificateNumber ? 'form-control-error' : ''
              }`}
              value={data.incomeCertificateNumber}
              onChange={(e) => setField('incomeCertificateNumber', e.target.value)}
            />
          </FormField>

          <FormField
            id="issuingAuthority"
            label="Issuing Authority"
            required
            error={errors.issuingAuthority}
          >
            <input
              id="issuingAuthority"
              name="issuingAuthority"
              type="text"
              placeholder="e.g. Tehsildar / Revenue Office (Demo)"
              className={`form-control ${errors.issuingAuthority ? 'form-control-error' : ''}`}
              value={data.issuingAuthority}
              onChange={(e) => setField('issuingAuthority', e.target.value)}
            />
          </FormField>

          <FormField
            id="issueDate"
            label="Income Certificate Issue Date"
            required
            error={errors.issueDate}
          >
            <input
              id="issueDate"
              name="issueDate"
              type="date"
              className={`form-control ${errors.issueDate ? 'form-control-error' : ''}`}
              value={data.issueDate}
              onChange={(e) => setField('issueDate', e.target.value)}
            />
          </FormField>
        </div>
      </fieldset>
    </FormSection>
  );
}
