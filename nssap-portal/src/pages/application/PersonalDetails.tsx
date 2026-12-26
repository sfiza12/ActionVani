import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import { INDIAN_STATES_AND_UTS } from '../../config/scholarshipSchemes';
import { useApplication } from '../../context/ApplicationContext';
import { ValidationErrors } from '../../types/application';

interface SectionStepProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function PersonalDetails({
  errors,
  draftFeedback,
  onClearError,
  onSaveDraft,
  onSaveAndContinue,
}: SectionStepProps) {
  const { formData, updateSection, highlightedFieldId } = useApplication();
  const data = formData.personal;

  const setField = <K extends keyof typeof data>(key: K, value: (typeof data)[K]) => {
    updateSection('personal', (prev) => ({
      ...prev,
      [key]: value,
      ...(key === 'category' && value === 'General' ? { casteCommunity: '' } : {}),
      ...(key === 'disabilityStatus' && value === 'No' ? { disabilityPercentage: '' } : {}),
    }));

    // Keep shared parent names & family income in sync with Section C
    if (key === 'fatherName') {
      updateSection('family', (prev) => ({ ...prev, fatherName: String(value) }));
    } else if (key === 'motherName') {
      updateSection('family', (prev) => ({ ...prev, motherName: String(value) }));
    } else if (key === 'annualFamilyIncome') {
      updateSection('family', (prev) => ({
        ...prev,
        totalAnnualFamilyIncome: prev.totalAnnualFamilyIncome || String(value),
      }));
    }
    onClearError(String(key));
  };

  const showCasteField = Boolean(data.category && data.category !== 'General');

  return (
    <FormSection
      title="Section A: Personal Information"
      subtitle="Enter student identity, category, parent details, and domicile information (fictional demo values only)."
      stepIndicator="Section 1 of 9"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
    >
      <div className="notice-box notice-box-info" role="note">
        <span className="notice-label notice-label-info">Privacy Rule:</span>
        Aadhaar numbers and official identity IDs are intentionally not collected on this
        demonstration portal.
      </div>

      <div className="form-grid-2">
        <FormField
          id="studentName"
          label="Student Full Name"
          required
          error={errors.studentName}
          highlighted={highlightedFieldId === 'studentName'}
        >
          <input
            id="studentName"
            name="studentName"
            type="text"
            placeholder="As printed on 10th marksheet"
            className={`form-control ${errors.studentName ? 'form-control-error' : ''}`}
            value={data.studentName}
            onChange={(e) => setField('studentName', e.target.value)}
          />
        </FormField>

        <FormField
          id="dateOfBirth"
          label="Date of Birth"
          required
          error={errors.dateOfBirth}
          highlighted={highlightedFieldId === 'dateOfBirth'}
        >
          <input
            id="dateOfBirth"
            name="dateOfBirth"
            type="date"
            className={`form-control ${errors.dateOfBirth ? 'form-control-error' : ''}`}
            value={data.dateOfBirth}
            onChange={(e) => setField('dateOfBirth', e.target.value)}
          />
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="gender"
          label="Gender"
          required
          error={errors.gender}
          highlighted={highlightedFieldId === 'gender'}
        >
          <select
            id="gender"
            name="gender"
            className={`form-control ${errors.gender ? 'form-control-error' : ''}`}
            value={data.gender}
            onChange={(e) => setField('gender', e.target.value)}
          >
            <option value="">-- Select Gender --</option>
            <option value="Female">Female</option>
            <option value="Male">Male</option>
            <option value="Third Gender">Third Gender</option>
          </select>
        </FormField>

        <FormField
          id="nationality"
          label="Nationality"
          required
          error={errors.nationality}
          highlighted={highlightedFieldId === 'nationality'}
        >
          <input
            id="nationality"
            name="nationality"
            type="text"
            className={`form-control ${errors.nationality ? 'form-control-error' : ''}`}
            value={data.nationality}
            onChange={(e) => setField('nationality', e.target.value)}
          />
        </FormField>

        <FormField id="religion" label="Religion (Optional)">
          <select
            id="religion"
            name="religion"
            className="form-control"
            value={data.religion}
            onChange={(e) => setField('religion', e.target.value)}
          >
            <option value="">-- Prefer not to specify --</option>
            <option value="Hindu">Hindu</option>
            <option value="Muslim">Muslim</option>
            <option value="Christian">Christian</option>
            <option value="Sikh">Sikh</option>
            <option value="Buddhist">Buddhist</option>
            <option value="Jain">Jain</option>
            <option value="Other">Other</option>
          </select>
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="category"
          label="Category"
          required
          error={errors.category}
          highlighted={highlightedFieldId === 'category'}
        >
          <select
            id="category"
            name="category"
            className={`form-control ${errors.category ? 'form-control-error' : ''}`}
            value={data.category}
            onChange={(e) => setField('category', e.target.value)}
          >
            <option value="">-- Select Category --</option>
            <option value="General">General</option>
            <option value="OBC">OBC</option>
            <option value="SC">SC</option>
            <option value="ST">ST</option>
            <option value="EWS">EWS</option>
          </select>
        </FormField>

        {showCasteField && (
          <FormField
            id="casteCommunity"
            label="Caste / Community"
            required
            error={errors.casteCommunity}
          >
            <input
              id="casteCommunity"
              name="casteCommunity"
              type="text"
              placeholder="Enter community name (demo)"
              className={`form-control ${errors.casteCommunity ? 'form-control-error' : ''}`}
              value={data.casteCommunity}
              onChange={(e) => setField('casteCommunity', e.target.value)}
            />
          </FormField>
        )}

        <FormField
          id="maritalStatus"
          label="Marital Status"
          required
          error={errors.maritalStatus}
        >
          <select
            id="maritalStatus"
            name="maritalStatus"
            className={`form-control ${errors.maritalStatus ? 'form-control-error' : ''}`}
            value={data.maritalStatus}
            onChange={(e) => setField('maritalStatus', e.target.value)}
          >
            <option value="Unmarried">Unmarried</option>
            <option value="Married">Married</option>
            <option value="Other">Other</option>
          </select>
        </FormField>
      </div>

      <div className="form-grid-2">
        <FormField id="disabilityStatus" label="Disability Status" required>
          <select
            id="disabilityStatus"
            name="disabilityStatus"
            className="form-control"
            value={data.disabilityStatus}
            onChange={(e) => setField('disabilityStatus', e.target.value as 'Yes' | 'No')}
          >
            <option value="No">No</option>
            <option value="Yes">Yes</option>
          </select>
        </FormField>

        {data.disabilityStatus === 'Yes' && (
          <FormField
            id="disabilityPercentage"
            label="Disability Percentage (%)"
            required
            error={errors.disabilityPercentage}
            hint="Enter numeric percentage between 1 and 100"
          >
            <input
              id="disabilityPercentage"
              name="disabilityPercentage"
              type="number"
              min={1}
              max={100}
              placeholder="e.g. 40"
              className={`form-control ${errors.disabilityPercentage ? 'form-control-error' : ''}`}
              value={data.disabilityPercentage}
              onChange={(e) => setField('disabilityPercentage', e.target.value)}
            />
          </FormField>
        )}
      </div>

      <div className="form-grid-3">
        <FormField
          id="fatherName"
          label="Father's Full Name"
          required
          error={errors.fatherName}
          highlighted={highlightedFieldId === 'fatherName'}
        >
          <input
            id="fatherName"
            name="fatherName"
            type="text"
            className={`form-control ${errors.fatherName ? 'form-control-error' : ''}`}
            value={data.fatherName}
            onChange={(e) => setField('fatherName', e.target.value)}
          />
        </FormField>

        <FormField
          id="motherName"
          label="Mother's Full Name"
          required
          error={errors.motherName}
          highlighted={highlightedFieldId === 'motherName'}
        >
          <input
            id="motherName"
            name="motherName"
            type="text"
            className={`form-control ${errors.motherName ? 'form-control-error' : ''}`}
            value={data.motherName}
            onChange={(e) => setField('motherName', e.target.value)}
          />
        </FormField>

        <FormField id="guardianName" label="Guardian Name (If Applicable)">
          <input
            id="guardianName"
            name="guardianName"
            type="text"
            placeholder="Leave blank if not applicable"
            className="form-control"
            value={data.guardianName}
            onChange={(e) => setField('guardianName', e.target.value)}
          />
        </FormField>
      </div>

      <div className="form-grid-2">
        <FormField
          id="annualFamilyIncome"
          label="Annual Family Income (INR)"
          required
          error={errors.annualFamilyIncome}
          highlighted={highlightedFieldId === 'annualFamilyIncome'}
          hint="Used for illustrative scheme eligibility preview"
        >
          <input
            id="annualFamilyIncome"
            name="annualFamilyIncome"
            type="number"
            min={0}
            placeholder="e.g. 180000"
            className={`form-control ${errors.annualFamilyIncome ? 'form-control-error' : ''}`}
            value={data.annualFamilyIncome}
            onChange={(e) => setField('annualFamilyIncome', e.target.value)}
          />
        </FormField>

        <FormField
          id="domicileState"
          label="Domicile State / UT"
          required
          error={errors.domicileState}
          highlighted={highlightedFieldId === 'domicileState'}
        >
          <select
            id="domicileState"
            name="domicileState"
            className={`form-control ${errors.domicileState ? 'form-control-error' : ''}`}
            value={data.domicileState}
            onChange={(e) => setField('domicileState', e.target.value)}
          >
            <option value="">-- Select Domicile State / UT --</option>
            {INDIAN_STATES_AND_UTS.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
        </FormField>
      </div>
    </FormSection>
  );
}
