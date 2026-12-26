import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import { INDIAN_STATES_AND_UTS } from '../../config/scholarshipSchemes';
import { useApplication } from '../../context/ApplicationContext';
import { ValidationErrors } from '../../types/application';

interface CurrentEducationProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function CurrentEducation({
  errors,
  draftFeedback,
  onClearError,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
}: CurrentEducationProps) {
  const { formData, updateSection, highlightedFieldId } = useApplication();
  const data = formData.currentEducation;

  const setField = (key: keyof typeof data, value: string) => {
    updateSection('currentEducation', (prev) => ({ ...prev, [key]: value }));
    onClearError(String(key));
  };

  return (
    <FormSection
      title="Section F: Current Education Details"
      subtitle="Provide your currently enrolled institution, course, academic standing, and previous examination record."
      stepIndicator="Section 6 of 9"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
    >
      <div className="form-grid-2">
        <FormField
          id="institutionName"
          label="Current Institution Name"
          required
          error={errors.institutionName}
          highlighted={highlightedFieldId === 'institutionName'}
        >
          <input
            id="institutionName"
            name="institutionName"
            type="text"
            placeholder="e.g. Government Engineering College (Demo)"
            className={`form-control ${errors.institutionName ? 'form-control-error' : ''}`}
            value={data.institutionName}
            onChange={(e) => setField('institutionName', e.target.value)}
          />
        </FormField>

        <FormField
          id="institutionType"
          label="Institution Type"
          required
          error={errors.institutionType}
        >
          <select
            id="institutionType"
            name="institutionType"
            className={`form-control ${errors.institutionType ? 'form-control-error' : ''}`}
            value={data.institutionType}
            onChange={(e) => setField('institutionType', e.target.value)}
          >
            <option value="">-- Select Institution Type --</option>
            <option value="Government">Government</option>
            <option value="Private">Private</option>
            <option value="Other">Other</option>
          </select>
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="institutionState"
          label="Institution State / UT"
          required
          error={errors.institutionState}
        >
          <select
            id="institutionState"
            name="institutionState"
            className={`form-control ${errors.institutionState ? 'form-control-error' : ''}`}
            value={data.institutionState}
            onChange={(e) => setField('institutionState', e.target.value)}
          >
            <option value="">-- Select State / UT --</option>
            {INDIAN_STATES_AND_UTS.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
        </FormField>

        <FormField
          id="institutionDistrict"
          label="Institution District"
          required
          error={errors.institutionDistrict}
        >
          <input
            id="institutionDistrict"
            name="institutionDistrict"
            type="text"
            className={`form-control ${errors.institutionDistrict ? 'form-control-error' : ''}`}
            value={data.institutionDistrict}
            onChange={(e) => setField('institutionDistrict', e.target.value)}
          />
        </FormField>

        <FormField
          id="aisheCode"
          label="Institution ID / AISHE Code (Demo)"
          required
          error={errors.aisheCode}
          hint="Fictional format e.g. C-10245-DEMO"
        >
          <input
            id="aisheCode"
            name="aisheCode"
            type="text"
            placeholder="e.g. C-10245-DEMO"
            className={`form-control ${errors.aisheCode ? 'form-control-error' : ''}`}
            value={data.aisheCode}
            onChange={(e) => setField('aisheCode', e.target.value)}
          />
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="courseName"
          label="Course Name"
          required
          error={errors.courseName}
          highlighted={highlightedFieldId === 'courseName'}
        >
          <input
            id="courseName"
            name="courseName"
            type="text"
            placeholder="e.g. B.Tech / B.Sc / B.Com / Diploma"
            className={`form-control ${errors.courseName ? 'form-control-error' : ''}`}
            value={data.courseName}
            onChange={(e) => setField('courseName', e.target.value)}
          />
        </FormField>

        <FormField
          id="degreeType"
          label="Degree / Diploma Type"
          required
          error={errors.degreeType}
        >
          <select
            id="degreeType"
            name="degreeType"
            className={`form-control ${errors.degreeType ? 'form-control-error' : ''}`}
            value={data.degreeType}
            onChange={(e) => setField('degreeType', e.target.value)}
          >
            <option value="">-- Select Degree / Diploma --</option>
            <option value="Higher Secondary (Class 11–12)">Higher Secondary (Class 11–12)</option>
            <option value="Diploma / Polytechnic">Diploma / Polytechnic</option>
            <option value="Undergraduate Degree">Undergraduate Degree</option>
            <option value="Postgraduate Degree">Postgraduate Degree</option>
            <option value="Professional Course">Professional Course</option>
          </select>
        </FormField>

        <FormField
          id="departmentStream"
          label="Department / Stream"
          required
          error={errors.departmentStream}
        >
          <input
            id="departmentStream"
            name="departmentStream"
            type="text"
            placeholder="e.g. Computer Science / Commerce"
            className={`form-control ${errors.departmentStream ? 'form-control-error' : ''}`}
            value={data.departmentStream}
            onChange={(e) => setField('departmentStream', e.target.value)}
          />
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField id="currentAcademicYear" label="Current Academic Year" required>
          <input
            id="currentAcademicYear"
            name="currentAcademicYear"
            type="text"
            readOnly
            className="form-control form-control-readonly tabular-nums"
            value={data.currentAcademicYear}
          />
        </FormField>

        <FormField
          id="currentSemester"
          label="Current Semester / Year"
          required
          error={errors.currentSemester}
        >
          <select
            id="currentSemester"
            name="currentSemester"
            className={`form-control ${errors.currentSemester ? 'form-control-error' : ''}`}
            value={data.currentSemester}
            onChange={(e) => setField('currentSemester', e.target.value)}
          >
            <option value="">-- Select Semester / Year --</option>
            <option value="Semester 1 / Year 1">Semester 1 / Year 1</option>
            <option value="Semester 2 / Year 1">Semester 2 / Year 1</option>
            <option value="Semester 3 / Year 2">Semester 3 / Year 2</option>
            <option value="Semester 4 / Year 2">Semester 4 / Year 2</option>
            <option value="Semester 5 / Year 3">Semester 5 / Year 3</option>
            <option value="Semester 6 / Year 3">Semester 6 / Year 3</option>
            <option value="Semester 7 / Year 4">Semester 7 / Year 4</option>
            <option value="Semester 8 / Year 4">Semester 8 / Year 4</option>
          </select>
        </FormField>

        <FormField
          id="admissionYear"
          label="Admission Year"
          required
          error={errors.admissionYear}
        >
          <input
            id="admissionYear"
            name="admissionYear"
            type="text"
            inputMode="numeric"
            maxLength={4}
            placeholder="e.g. 2024"
            className={`form-control ${errors.admissionYear ? 'form-control-error' : ''}`}
            value={data.admissionYear}
            onChange={(e) => setField('admissionYear', e.target.value.replace(/\D/g, ''))}
          />
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="enrollmentNumber"
          label="Enrollment / Registration Number"
          required
          error={errors.enrollmentNumber}
        >
          <input
            id="enrollmentNumber"
            name="enrollmentNumber"
            type="text"
            placeholder="e.g. ENR-2024-0198"
            className={`form-control ${errors.enrollmentNumber ? 'form-control-error' : ''}`}
            value={data.enrollmentNumber}
            onChange={(e) => setField('enrollmentNumber', e.target.value)}
          />
        </FormField>

        <FormField id="modeOfStudy" label="Mode of Study" required error={errors.modeOfStudy}>
          <select
            id="modeOfStudy"
            name="modeOfStudy"
            className={`form-control ${errors.modeOfStudy ? 'form-control-error' : ''}`}
            value={data.modeOfStudy}
            onChange={(e) => setField('modeOfStudy', e.target.value)}
          >
            <option value="Regular">Regular</option>
            <option value="Distance">Distance</option>
          </select>
        </FormField>

        <FormField
          id="hostelOrDayScholar"
          label="Hostel / Day Scholar"
          required
          error={errors.hostelOrDayScholar}
        >
          <select
            id="hostelOrDayScholar"
            name="hostelOrDayScholar"
            className={`form-control ${errors.hostelOrDayScholar ? 'form-control-error' : ''}`}
            value={data.hostelOrDayScholar}
            onChange={(e) => setField('hostelOrDayScholar', e.target.value)}
          >
            <option value="Day Scholar">Day Scholar</option>
            <option value="Hosteller">Hosteller</option>
          </select>
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="previousExamMarks"
          label="Previous Examination Marks"
          required
          error={errors.previousExamMarks}
          hint="e.g. 420 / 500 or 8.4 SGPA"
        >
          <input
            id="previousExamMarks"
            name="previousExamMarks"
            type="text"
            placeholder="e.g. 420 / 500"
            className={`form-control ${errors.previousExamMarks ? 'form-control-error' : ''}`}
            value={data.previousExamMarks}
            onChange={(e) => setField('previousExamMarks', e.target.value)}
          />
        </FormField>

        <FormField
          id="previousExamPercentage"
          label="Previous Examination Percentage (%)"
          required
          error={errors.previousExamPercentage}
        >
          <input
            id="previousExamPercentage"
            name="previousExamPercentage"
            type="number"
            step="0.01"
            min={0}
            max={100}
            placeholder="e.g. 82.5"
            className={`form-control ${errors.previousExamPercentage ? 'form-control-error' : ''}`}
            value={data.previousExamPercentage}
            onChange={(e) => setField('previousExamPercentage', e.target.value)}
          />
        </FormField>

        <FormField
          id="currentAcademicStatus"
          label="Current Academic Status"
          required
          error={errors.currentAcademicStatus}
        >
          <select
            id="currentAcademicStatus"
            name="currentAcademicStatus"
            className={`form-control ${errors.currentAcademicStatus ? 'form-control-error' : ''}`}
            value={data.currentAcademicStatus}
            onChange={(e) => setField('currentAcademicStatus', e.target.value)}
          >
            <option value="Pursuing">Pursuing (Promoted)</option>
            <option value="First Year Admitted">First Year Admitted</option>
            <option value="Result Awaited">Result Awaited</option>
          </select>
        </FormField>
      </div>
    </FormSection>
  );
}
