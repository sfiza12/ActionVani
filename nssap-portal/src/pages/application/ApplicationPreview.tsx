import { Pencil } from 'lucide-react';
import { Button } from '../../components/common/Button';
import { FormSection } from '../../components/forms/FormSection';
import { formatInr, getSchemeById } from '../../config/scholarshipSchemes';
import { useApplication } from '../../context/ApplicationContext';
import { getDocumentSpecs, maskAccountNumber } from '../../services/applicationService';
import { ApplicationSectionId, ValidationErrors } from '../../types/application';

interface ApplicationPreviewProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onEditSection: (sectionId: ApplicationSectionId) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onProceedToCaptcha: () => void;
}

function displayOrDash(value: string | undefined | null): string {
  return value && value.trim() ? value : '—';
}

export function ApplicationPreview({
  errors,
  draftFeedback,
  onClearError,
  onEditSection,
  onPrevious,
  onSaveDraft,
  onProceedToCaptcha,
}: ApplicationPreviewProps) {
  const { formData, updateSection } = useApplication();
  const scheme = getSchemeById(formData.scholarship.schemeId);
  const documentSpecs = getDocumentSpecs(formData);

  const renderPreviewBlock = (
    title: string,
    sectionId: ApplicationSectionId,
    rows: [string, string][]
  ) => (
    <div className="preview-block">
      <div className="preview-block-header">
        <h2 className="preview-block-title">{title}</h2>
        <Button variant="outline" size="sm" onClick={() => onEditSection(sectionId)}>
          <Pencil size={13} aria-hidden="true" />
          <span>Edit</span>
        </Button>
      </div>
      <div className="table-responsive">
        <table className="portal-table preview-table">
          <tbody>
            {rows.map(([label, val]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td>{displayOrDash(val)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );

  return (
    <FormSection
      title="Application Preview & Verification"
      subtitle="Carefully verify all entered details across Sections A to I before proceeding to CAPTCHA and final submission."
      stepIndicator="Review Step"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onProceedToCaptcha}
      continueLabel="Proceed to CAPTCHA & Submission"
    >
      {renderPreviewBlock('Section A: Personal Information', 'personal', [
        ['Student Full Name', formData.personal.studentName],
        ['Date of Birth', formData.personal.dateOfBirth],
        ['Gender / Nationality', `${displayOrDash(formData.personal.gender)} · ${displayOrDash(formData.personal.nationality)}`],
        ['Category / Caste', `${displayOrDash(formData.personal.category)}${formData.personal.casteCommunity ? ` (${formData.personal.casteCommunity})` : ''}`],
        ['Marital Status / Religion', `${displayOrDash(formData.personal.maritalStatus)}${formData.personal.religion ? ` · ${formData.personal.religion}` : ''}`],
        ['Disability Status', formData.personal.disabilityStatus === 'Yes' ? `Yes (${formData.personal.disabilityPercentage}%)` : 'No'],
        ["Father's / Mother's Name", `${displayOrDash(formData.personal.fatherName)} / ${displayOrDash(formData.personal.motherName)}`],
        ['Guardian Name', formData.personal.guardianName || 'Not Applicable'],
        ['Annual Family Income', formData.personal.annualFamilyIncome ? formatInr(Number(formData.personal.annualFamilyIncome)) : '—'],
        ['Domicile State', formData.personal.domicileState],
      ])}

      {renderPreviewBlock('Section B: Address & Contact Information', 'address', [
        [
          'Communication Address',
          [
            formData.address.communication.houseNumber,
            formData.address.communication.street,
            formData.address.communication.villageCity,
            formData.address.communication.talukTehsil,
            formData.address.communication.district,
            formData.address.communication.state,
            formData.address.communication.pinCode,
          ]
            .filter(Boolean)
            .join(', '),
        ],
        [
          'Contact Numbers & Email',
          `${displayOrDash(formData.address.mobileNumber)}${
            formData.address.alternateMobileNumber
              ? ` / Alt: ${formData.address.alternateMobileNumber}`
              : ''
          } · ${displayOrDash(formData.address.emailAddress)}`,
        ],
        [
          'Permanent Address',
          formData.address.sameAsCommunication
            ? 'Same as Communication Address'
            : [
                formData.address.permanent.houseNumber,
                formData.address.permanent.street,
                formData.address.permanent.villageCity,
                formData.address.permanent.district,
                formData.address.permanent.state,
                formData.address.permanent.pinCode,
              ]
                .filter(Boolean)
                .join(', '),
        ],
      ])}

      {renderPreviewBlock('Section C: Family and Income Details', 'family', [
        [
          "Father's Occupation & Income",
          `${displayOrDash(formData.family.fatherOccupation)} · ${
            formData.family.fatherAnnualIncome
              ? formatInr(Number(formData.family.fatherAnnualIncome))
              : '—'
          }`,
        ],
        [
          "Mother's Occupation & Income",
          `${displayOrDash(formData.family.motherOccupation)} · ${
            formData.family.motherAnnualIncome
              ? formatInr(Number(formData.family.motherAnnualIncome))
              : '—'
          }`,
        ],
        [
          'Total Annual Family Income',
          formData.family.totalAnnualFamilyIncome
            ? formatInr(Number(formData.family.totalAnnualFamilyIncome))
            : '—',
        ],
        [
          'Family / Earning Members',
          `${displayOrDash(formData.family.familyMembersCount)} total · ${displayOrDash(
            formData.family.earningMembersCount
          )} earning`,
        ],
        [
          'Income Certificate (Demo)',
          `${displayOrDash(formData.family.incomeCertificateNumber)} · Issued by ${displayOrDash(
            formData.family.issuingAuthority
          )} (${displayOrDash(formData.family.issueDate)})`,
        ],
      ])}

      {renderPreviewBlock('Section D: 10th Standard Academic Details', 'academic10', [
        ['School & Board', `${displayOrDash(formData.academic10.schoolName)} · ${displayOrDash(formData.academic10.boardName)}`],
        ['Location / Year', `${displayOrDash(formData.academic10.schoolLocation)} · ${displayOrDash(formData.academic10.yearOfPassing)}`],
        ['Roll / Registration No.', `${displayOrDash(formData.academic10.rollNumber)}${formData.academic10.registrationNumber ? ` / ${formData.academic10.registrationNumber}` : ''}`],
        [
          'Marks / Percentage / CGPA',
          formData.academic10.gradingSystem === 'Marks'
            ? `${displayOrDash(formData.academic10.marksObtained)} / ${displayOrDash(
                formData.academic10.maximumMarks
              )} (${formData.academic10.calculatedPercentage || '—'}%)`
            : `CGPA: ${displayOrDash(formData.academic10.gradeOrCgpa)}`,
        ],
        ['Result Status', formData.academic10.resultStatus],
      ])}

      {renderPreviewBlock('Section E: 12th Standard Academic Details', 'academic12', [
        ['School / College & Board', `${displayOrDash(formData.academic12.schoolCollegeName)} · ${displayOrDash(formData.academic12.educationBoard)}`],
        ['Stream / Year / Roll No.', `${displayOrDash(formData.academic12.stream)} · ${displayOrDash(formData.academic12.yearOfPassing)} · Roll: ${displayOrDash(formData.academic12.rollNumber)}`],
        [
          'Marks / Percentage / CGPA',
          formData.academic12.gradingSystem === 'Marks'
            ? `${displayOrDash(formData.academic12.marksObtained)} / ${displayOrDash(
                formData.academic12.maximumMarks
              )} (${formData.academic12.calculatedPercentage || '—'}%)`
            : `CGPA: ${displayOrDash(formData.academic12.gradeOrCgpa)}`,
        ],
        ['Result Status', formData.academic12.resultStatus],
      ])}

      {renderPreviewBlock('Section F: Current Education Details', 'currentEducation', [
        ['Institution Name & Type', `${displayOrDash(formData.currentEducation.institutionName)} (${displayOrDash(formData.currentEducation.institutionType)})`],
        ['Institution Location & AISHE', `${displayOrDash(formData.currentEducation.institutionDistrict)}, ${displayOrDash(formData.currentEducation.institutionState)} · Code: ${displayOrDash(formData.currentEducation.aisheCode)}`],
        ['Course / Degree / Department', `${displayOrDash(formData.currentEducation.courseName)} · ${displayOrDash(formData.currentEducation.degreeType)} · ${displayOrDash(formData.currentEducation.departmentStream)}`],
        ['Semester / Admission Year', `${displayOrDash(formData.currentEducation.currentSemester)} · Admitted ${displayOrDash(formData.currentEducation.admissionYear)}`],
        ['Enrollment / Mode / Residence', `${displayOrDash(formData.currentEducation.enrollmentNumber)} · ${displayOrDash(formData.currentEducation.modeOfStudy)} · ${displayOrDash(formData.currentEducation.hostelOrDayScholar)}`],
        ['Previous Exam Record', `${displayOrDash(formData.currentEducation.previousExamMarks)} (${displayOrDash(formData.currentEducation.previousExamPercentage)}%) · ${displayOrDash(formData.currentEducation.currentAcademicStatus)}`],
      ])}

      {renderPreviewBlock('Section G: Scholarship Scheme Details', 'scholarship', [
        ['Selected Scheme', scheme ? `${scheme.name} (${scheme.code})` : '—'],
        ['Academic Year / Application Type', `${formData.scholarship.academicYear} · ${formData.scholarship.applicationType}`],
        ['Scholarship Category', formData.scholarship.scholarshipCategory],
        ['Reason for Applying', formData.scholarship.reasonForApplying],
        [
          'Previous Scholarship',
          formData.scholarship.previousScholarshipReceived === 'Yes'
            ? `Yes – ${formData.scholarship.previousScholarshipDetails}`
            : 'No',
        ],
      ])}

      {renderPreviewBlock('Section H: Bank Account Details (Masked)', 'bank', [
        ['Account Holder Name', formData.bank.accountHolderName],
        ['Bank & Branch Name', `${displayOrDash(formData.bank.bankName)} · ${displayOrDash(formData.bank.branchName)}`],
        ['Masked Account Number', maskAccountNumber(formData.bank.accountNumber)],
        ['IFSC Code / Account Type', `${displayOrDash(formData.bank.ifscCode)} · ${formData.bank.accountType}`],
        ['Branch Address', formData.bank.branchAddress],
      ])}

      {/* Uploaded Documents Summary */}
      <div className="preview-block">
        <div className="preview-block-header">
          <h2 className="preview-block-title">Section I: Uploaded Documents</h2>
          <Button variant="outline" size="sm" onClick={() => onEditSection('documents')}>
            <Pencil size={13} aria-hidden="true" />
            <span>Edit</span>
          </Button>
        </div>
        <div className="table-responsive">
          <table className="portal-table">
            <thead>
              <tr>
                <th scope="col">Document</th>
                <th scope="col">Requirement</th>
                <th scope="col">Attached File</th>
              </tr>
            </thead>
            <tbody>
              {documentSpecs.map((spec) => {
                const uploaded = formData.documents[spec.key];
                return (
                  <tr key={spec.key}>
                    <td>{spec.label}</td>
                    <td>{spec.required ? 'Required' : 'Optional'}</td>
                    <td>
                      {uploaded ? (
                        <span className="status-text-success">{uploaded.fileName}</span>
                      ) : (
                        <span className="text-muted">Not Uploaded</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Mandatory Review Confirmation */}
      <div className="notice-box notice-box-info">
        <label className="checkbox-row" htmlFor="reviewConfirmedCheckbox">
          <input
            id="reviewConfirmedCheckbox"
            name="reviewConfirmed"
            type="checkbox"
            checked={formData.reviewConfirmed}
            onChange={(e) => {
              updateSection('reviewConfirmed', e.target.checked);
              onClearError('reviewConfirmed');
            }}
          />
          <span>
            I have reviewed all sections of my demonstration scholarship application above and
            confirm that the entered information is accurate.{' '}
            <span className="form-required">*</span>
          </span>
        </label>
        {errors.reviewConfirmed && (
          <span className="field-error-text" role="alert">
            {errors.reviewConfirmed}
          </span>
        )}
      </div>
    </FormSection>
  );
}
