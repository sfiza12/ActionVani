import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import { useApplication } from '../../context/ApplicationContext';
import { calculatePercentage } from '../../services/applicationService';
import { ValidationErrors } from '../../types/application';

interface AcademicDetailsProps {
  level: '10th' | '12th';
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function AcademicDetails({
  level,
  errors,
  draftFeedback,
  onClearError,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
}: AcademicDetailsProps) {
  const { formData, updateSection } = useApplication();

  if (level === '10th') {
    const data = formData.academic10;

    const update10th = (key: keyof typeof data, value: string, errorKey: string) => {
      updateSection('academic10', (prev) => {
        const next = { ...prev, [key]: value };
        if (key === 'marksObtained' || key === 'maximumMarks') {
          next.calculatedPercentage = calculatePercentage(
            key === 'marksObtained' ? value : prev.marksObtained,
            key === 'maximumMarks' ? value : prev.maximumMarks
          );
        }
        if (key === 'gradingSystem' && value === 'CGPA') {
          next.maximumMarks = '';
          next.marksObtained = '';
          next.calculatedPercentage = '';
        }
        return next;
      });
      onClearError(errorKey);
    };

    return (
      <FormSection
        title="Section D: 10th Standard Academic Details"
        subtitle="Enter matriculation (Class 10) board examination details. Percentage calculates automatically from marks."
        stepIndicator="Section 4 of 9"
        errorSummaryCount={Object.keys(errors).length}
        draftFeedback={draftFeedback}
        onPrevious={onPrevious}
        onSaveDraft={onSaveDraft}
        onSaveAndContinue={onSaveAndContinue}
      >
        <div className="form-grid-2">
          <FormField
            id="tenthSchoolName"
            label="10th School Name"
            required
            error={errors.tenthSchoolName}
          >
            <input
              id="tenthSchoolName"
              name="tenthSchoolName"
              type="text"
              className={`form-control ${errors.tenthSchoolName ? 'form-control-error' : ''}`}
              value={data.schoolName}
              onChange={(e) => update10th('schoolName', e.target.value, 'tenthSchoolName')}
            />
          </FormField>

          <FormField
            id="tenthBoardName"
            label="Board Name"
            required
            error={errors.tenthBoardName}
          >
            <input
              id="tenthBoardName"
              name="tenthBoardName"
              type="text"
              placeholder="e.g. CBSE / State Secondary Board"
              className={`form-control ${errors.tenthBoardName ? 'form-control-error' : ''}`}
              value={data.boardName}
              onChange={(e) => update10th('boardName', e.target.value, 'tenthBoardName')}
            />
          </FormField>
        </div>

        <div className="form-grid-3">
          <FormField
            id="tenthSchoolLocation"
            label="School Location (City / District)"
            required
            error={errors.tenthSchoolLocation}
          >
            <input
              id="tenthSchoolLocation"
              name="tenthSchoolLocation"
              type="text"
              className={`form-control ${errors.tenthSchoolLocation ? 'form-control-error' : ''}`}
              value={data.schoolLocation}
              onChange={(e) => update10th('schoolLocation', e.target.value, 'tenthSchoolLocation')}
            />
          </FormField>

          <FormField
            id="tenthRollNumber"
            label="10th Roll Number"
            required
            error={errors.tenthRollNumber}
          >
            <input
              id="tenthRollNumber"
              name="tenthRollNumber"
              type="text"
              className={`form-control ${errors.tenthRollNumber ? 'form-control-error' : ''}`}
              value={data.rollNumber}
              onChange={(e) => update10th('rollNumber', e.target.value, 'tenthRollNumber')}
            />
          </FormField>

          <FormField id="tenthRegistrationNumber" label="Registration Number (Optional)">
            <input
              id="tenthRegistrationNumber"
              name="tenthRegistrationNumber"
              type="text"
              className="form-control"
              value={data.registrationNumber}
              onChange={(e) =>
                update10th('registrationNumber', e.target.value, 'tenthRegistrationNumber')
              }
            />
          </FormField>
        </div>

        <div className="form-grid-3">
          <FormField
            id="tenthYearOfPassing"
            label="Year of Passing"
            required
            error={errors.tenthYearOfPassing}
          >
            <input
              id="tenthYearOfPassing"
              name="tenthYearOfPassing"
              type="text"
              inputMode="numeric"
              maxLength={4}
              placeholder="e.g. 2022"
              className={`form-control ${errors.tenthYearOfPassing ? 'form-control-error' : ''}`}
              value={data.yearOfPassing}
              onChange={(e) =>
                update10th('yearOfPassing', e.target.value.replace(/\D/g, ''), 'tenthYearOfPassing')
              }
            />
          </FormField>

          <FormField id="tenthGradingSystem" label="Evaluation System" required>
            <select
              id="tenthGradingSystem"
              name="tenthGradingSystem"
              className="form-control"
              value={data.gradingSystem}
              onChange={(e) =>
                update10th('gradingSystem', e.target.value as 'Marks' | 'CGPA', 'tenthGradingSystem')
              }
            >
              <option value="Marks">Marks &amp; Percentage</option>
              <option value="CGPA">Grade / CGPA System</option>
            </select>
          </FormField>

          <FormField
            id="tenthResultStatus"
            label="Result Status"
            required
            error={errors.tenthResultStatus}
          >
            <select
              id="tenthResultStatus"
              name="tenthResultStatus"
              className={`form-control ${errors.tenthResultStatus ? 'form-control-error' : ''}`}
              value={data.resultStatus}
              onChange={(e) => update10th('resultStatus', e.target.value, 'tenthResultStatus')}
            >
              <option value="Passed">Passed</option>
              <option value="Passed with Distinction">Passed with Distinction</option>
              <option value="Compartment Cleared">Compartment Cleared</option>
            </select>
          </FormField>
        </div>

        {data.gradingSystem === 'Marks' ? (
          <div className="form-grid-3">
            <FormField
              id="tenthMaxMarks"
              label="Maximum Marks"
              required
              error={errors.tenthMaxMarks}
            >
              <input
                id="tenthMaxMarks"
                name="tenthMaxMarks"
                type="number"
                min={1}
                placeholder="e.g. 500"
                className={`form-control ${errors.tenthMaxMarks ? 'form-control-error' : ''}`}
                value={data.maximumMarks}
                onChange={(e) => update10th('maximumMarks', e.target.value, 'tenthMaxMarks')}
              />
            </FormField>

            <FormField
              id="tenthMarksObtained"
              label="Marks Obtained"
              required
              error={errors.tenthMarksObtained}
            >
              <input
                id="tenthMarksObtained"
                name="tenthMarksObtained"
                type="number"
                min={0}
                placeholder="e.g. 425"
                className={`form-control ${errors.tenthMarksObtained ? 'form-control-error' : ''}`}
                value={data.marksObtained}
                onChange={(e) => update10th('marksObtained', e.target.value, 'tenthMarksObtained')}
              />
            </FormField>

            <FormField
              id="tenthPercentage"
              label="Calculated Percentage (%)"
              hint="Formula: (Marks Obtained / Maximum Marks) × 100"
            >
              <input
                id="tenthPercentage"
                name="tenthPercentage"
                type="text"
                readOnly
                className="form-control form-control-readonly tabular-nums"
                value={data.calculatedPercentage ? `${data.calculatedPercentage}%` : '—'}
              />
            </FormField>
          </div>
        ) : (
          <div className="form-grid-2">
            <FormField
              id="tenthGradeOrCgpa"
              label="CGPA (out of 10)"
              required
              error={errors.tenthGradeOrCgpa}
            >
              <input
                id="tenthGradeOrCgpa"
                name="tenthGradeOrCgpa"
                type="number"
                step="0.01"
                min={0.1}
                max={10}
                placeholder="e.g. 8.6"
                className={`form-control ${errors.tenthGradeOrCgpa ? 'form-control-error' : ''}`}
                value={data.gradeOrCgpa}
                onChange={(e) => update10th('gradeOrCgpa', e.target.value, 'tenthGradeOrCgpa')}
              />
            </FormField>
          </div>
        )}

        {data.gradingSystem === 'Marks' && (
          <div className="form-grid-2">
            <FormField id="tenthOptionalGrade" label="Grade / CGPA (Where Applicable)">
              <input
                id="tenthOptionalGrade"
                name="tenthOptionalGrade"
                type="text"
                placeholder="Optional, e.g. A1 / First Division"
                className="form-control"
                value={data.gradeOrCgpa}
                onChange={(e) => update10th('gradeOrCgpa', e.target.value, 'tenthOptionalGrade')}
              />
            </FormField>
          </div>
        )}
      </FormSection>
    );
  }

  // Section E: 12th Standard Academic Details
  const data12 = formData.academic12;

  const update12th = (key: keyof typeof data12, value: string, errorKey: string) => {
    updateSection('academic12', (prev) => {
      const next = { ...prev, [key]: value };
      if (key === 'marksObtained' || key === 'maximumMarks') {
        next.calculatedPercentage = calculatePercentage(
          key === 'marksObtained' ? value : prev.marksObtained,
          key === 'maximumMarks' ? value : prev.maximumMarks
        );
      }
      if (key === 'gradingSystem' && value === 'CGPA') {
        next.maximumMarks = '';
        next.marksObtained = '';
        next.calculatedPercentage = '';
      }
      return next;
    });
    onClearError(errorKey);
  };

  return (
    <FormSection
      title="Section E: 12th Standard Academic Details"
      subtitle="Enter higher secondary (Class 12 / Pre-University) details. Supports both Marks and CGPA grading systems."
      stepIndicator="Section 5 of 9"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
    >
      <div className="form-grid-2">
        <FormField
          id="twelfthSchoolName"
          label="12th School / College Name"
          required
          error={errors.twelfthSchoolName}
        >
          <input
            id="twelfthSchoolName"
            name="twelfthSchoolName"
            type="text"
            className={`form-control ${errors.twelfthSchoolName ? 'form-control-error' : ''}`}
            value={data12.schoolCollegeName}
            onChange={(e) => update12th('schoolCollegeName', e.target.value, 'twelfthSchoolName')}
          />
        </FormField>

        <FormField id="twelfthBoard" label="Education Board" required error={errors.twelfthBoard}>
          <input
            id="twelfthBoard"
            name="twelfthBoard"
            type="text"
            placeholder="e.g. CBSE / ISC / State PU Board"
            className={`form-control ${errors.twelfthBoard ? 'form-control-error' : ''}`}
            value={data12.educationBoard}
            onChange={(e) => update12th('educationBoard', e.target.value, 'twelfthBoard')}
          />
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField id="twelfthStream" label="Stream" required error={errors.twelfthStream}>
          <select
            id="twelfthStream"
            name="twelfthStream"
            className={`form-control ${errors.twelfthStream ? 'form-control-error' : ''}`}
            value={data12.stream}
            onChange={(e) => update12th('stream', e.target.value, 'twelfthStream')}
          >
            <option value="">-- Select Stream --</option>
            <option value="Science">Science</option>
            <option value="Commerce">Commerce</option>
            <option value="Arts">Arts</option>
            <option value="Other">Other</option>
          </select>
        </FormField>

        <FormField
          id="twelfthRollNumber"
          label="12th Roll Number"
          required
          error={errors.twelfthRollNumber}
        >
          <input
            id="twelfthRollNumber"
            name="twelfthRollNumber"
            type="text"
            className={`form-control ${errors.twelfthRollNumber ? 'form-control-error' : ''}`}
            value={data12.rollNumber}
            onChange={(e) => update12th('rollNumber', e.target.value, 'twelfthRollNumber')}
          />
        </FormField>

        <FormField
          id="twelfthYearOfPassing"
          label="Year of Passing"
          required
          error={errors.twelfthYearOfPassing}
        >
          <input
            id="twelfthYearOfPassing"
            name="twelfthYearOfPassing"
            type="text"
            inputMode="numeric"
            maxLength={4}
            placeholder="e.g. 2024"
            className={`form-control ${errors.twelfthYearOfPassing ? 'form-control-error' : ''}`}
            value={data12.yearOfPassing}
            onChange={(e) =>
              update12th('yearOfPassing', e.target.value.replace(/\D/g, ''), 'twelfthYearOfPassing')
            }
          />
        </FormField>
      </div>

      <div className="form-grid-2">
        <FormField id="twelfthGradingSystem" label="Evaluation System" required>
          <select
            id="twelfthGradingSystem"
            name="twelfthGradingSystem"
            className="form-control"
            value={data12.gradingSystem}
            onChange={(e) =>
              update12th(
                'gradingSystem',
                e.target.value as 'Marks' | 'CGPA',
                'twelfthGradingSystem'
              )
            }
          >
            <option value="Marks">Marks &amp; Percentage</option>
            <option value="CGPA">CGPA System (instead of Marks)</option>
          </select>
        </FormField>

        <FormField
          id="twelfthResultStatus"
          label="Result Status"
          required
          error={errors.twelfthResultStatus}
        >
          <select
            id="twelfthResultStatus"
            name="twelfthResultStatus"
            className={`form-control ${errors.twelfthResultStatus ? 'form-control-error' : ''}`}
            value={data12.resultStatus}
            onChange={(e) => update12th('resultStatus', e.target.value, 'twelfthResultStatus')}
          >
            <option value="Passed">Passed</option>
            <option value="Passed with Distinction">Passed with Distinction</option>
            <option value="Compartment Cleared">Compartment Cleared</option>
          </select>
        </FormField>
      </div>

      {data12.gradingSystem === 'Marks' ? (
        <>
          <div className="form-grid-3">
            <FormField
              id="twelfthMaxMarks"
              label="Maximum Marks"
              required
              error={errors.twelfthMaxMarks}
            >
              <input
                id="twelfthMaxMarks"
                name="twelfthMaxMarks"
                type="number"
                min={1}
                placeholder="e.g. 500"
                className={`form-control ${errors.twelfthMaxMarks ? 'form-control-error' : ''}`}
                value={data12.maximumMarks}
                onChange={(e) => update12th('maximumMarks', e.target.value, 'twelfthMaxMarks')}
              />
            </FormField>

            <FormField
              id="twelfthMarksObtained"
              label="Marks Obtained"
              required
              error={errors.twelfthMarksObtained}
            >
              <input
                id="twelfthMarksObtained"
                name="twelfthMarksObtained"
                type="number"
                min={0}
                placeholder="e.g. 410"
                className={`form-control ${
                  errors.twelfthMarksObtained ? 'form-control-error' : ''
                }`}
                value={data12.marksObtained}
                onChange={(e) =>
                  update12th('marksObtained', e.target.value, 'twelfthMarksObtained')
                }
              />
            </FormField>

            <FormField
              id="twelfthPercentage"
              label="Calculated Percentage (%)"
              hint="Formula: (Marks Obtained / Maximum Marks) × 100"
            >
              <input
                id="twelfthPercentage"
                name="twelfthPercentage"
                type="text"
                readOnly
                className="form-control form-control-readonly tabular-nums"
                value={data12.calculatedPercentage ? `${data12.calculatedPercentage}%` : '—'}
              />
            </FormField>
          </div>

          <div className="form-grid-2">
            <FormField id="twelfthOptionalGrade" label="Grade / Division (Where Applicable)">
              <input
                id="twelfthOptionalGrade"
                name="twelfthOptionalGrade"
                type="text"
                placeholder="Optional, e.g. First Division"
                className="form-control"
                value={data12.gradeOrCgpa}
                onChange={(e) => update12th('gradeOrCgpa', e.target.value, 'twelfthOptionalGrade')}
              />
            </FormField>
          </div>
        </>
      ) : (
        <div className="form-grid-2">
          <FormField
            id="twelfthGradeOrCgpa"
            label="CGPA (out of 10)"
            required
            error={errors.twelfthGradeOrCgpa}
            hint="Used when your board awards CGPA instead of raw marks"
          >
            <input
              id="twelfthGradeOrCgpa"
              name="twelfthGradeOrCgpa"
              type="number"
              step="0.01"
              min={0.1}
              max={10}
              placeholder="e.g. 8.4"
              className={`form-control ${errors.twelfthGradeOrCgpa ? 'form-control-error' : ''}`}
              value={data12.gradeOrCgpa}
              onChange={(e) => update12th('gradeOrCgpa', e.target.value, 'twelfthGradeOrCgpa')}
            />
          </FormField>
        </div>
      )}
    </FormSection>
  );
}
