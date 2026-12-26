import { ACADEMIC_YEAR, getSchemeById } from '../config/scholarshipSchemes';
import {
  ApplicationFormData,
  ApplicationSectionId,
  DocumentKey,
  SubmittedApplicationRecord,
  ValidationErrors,
} from '../types/application';
import { StudentProfile } from '../types/student';
import { validateEmailFormat, validateIndianMobile } from './authService';

export interface SectionDefinition {
  id: ApplicationSectionId;
  shortLabel: string;
  title: string;
  stepCode: string;
}

export const APPLICATION_SECTIONS: SectionDefinition[] = [
  { id: 'personal', shortLabel: 'Personal', title: 'Section A: Personal Information', stepCode: 'A' },
  { id: 'address', shortLabel: 'Address', title: 'Section B: Address and Contact Information', stepCode: 'B' },
  { id: 'family', shortLabel: 'Family', title: 'Section C: Family and Income Details', stepCode: 'C' },
  { id: 'academic10', shortLabel: '10th Std', title: 'Section D: 10th Standard Academic Details', stepCode: 'D' },
  { id: 'academic12', shortLabel: '12th Std', title: 'Section E: 12th Standard Academic Details', stepCode: 'E' },
  { id: 'currentEducation', shortLabel: 'Current Edu', title: 'Section F: Current Education Details', stepCode: 'F' },
  { id: 'scholarship', shortLabel: 'Scholarship', title: 'Section G: Scholarship and Eligibility Details', stepCode: 'G' },
  { id: 'bank', shortLabel: 'Bank Details', title: 'Section H: Bank Account Details', stepCode: 'H' },
  { id: 'documents', shortLabel: 'Documents', title: 'Section I: Document Upload', stepCode: 'I' },
  { id: 'preview', shortLabel: 'Preview', title: 'Application Preview & Verification', stepCode: 'P' },
  { id: 'captcha', shortLabel: 'Submit', title: 'CAPTCHA Verification & Final Submission', stepCode: 'S' },
];

export interface DocumentSpec {
  key: DocumentKey;
  label: string;
  accept: string;
  acceptedDescription: string;
  maxSizeKb: number;
  required: boolean;
  conditionalNote?: string;
}

export function getDocumentSpecs(data: ApplicationFormData): DocumentSpec[] {
  const needsCaste = Boolean(
    data.personal.category && data.personal.category !== 'General'
  );
  const needsDisability = data.personal.disabilityStatus === 'Yes';

  return [
    {
      key: 'photograph',
      label: '1. Student Photograph',
      accept: '.jpg,.jpeg,.png',
      acceptedDescription: 'JPG or PNG, max 500 KB',
      maxSizeKb: 500,
      required: true,
    },
    {
      key: 'signature',
      label: '2. Student Signature',
      accept: '.jpg,.jpeg,.png',
      acceptedDescription: 'JPG or PNG, max 300 KB',
      maxSizeKb: 300,
      required: true,
    },
    {
      key: 'tenthMarksheet',
      label: '3. 10th Marksheet',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: true,
    },
    {
      key: 'twelfthMarksheet',
      label: '4. 12th Marksheet',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: true,
    },
    {
      key: 'incomeCertificate',
      label: '5. Income Certificate',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: true,
    },
    {
      key: 'casteCertificate',
      label: '6. Caste / Community Certificate',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: needsCaste,
      conditionalNote: needsCaste
        ? `Required because selected category is ${data.personal.category}.`
        : 'Conditional (required for OBC / SC / ST / EWS categories).',
    },
    {
      key: 'domicileCertificate',
      label: '7. Domicile Certificate',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: true,
    },
    {
      key: 'bonafideCertificate',
      label: '8. Bonafide Certificate',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: true,
    },
    {
      key: 'collegeIdCard',
      label: '9. College ID Card',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: true,
    },
    {
      key: 'bankPassbook',
      label: '10. Bank Passbook (First Page)',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: true,
    },
    {
      key: 'disabilityCertificate',
      label: '11. Disability Certificate',
      accept: '.pdf,.jpg,.jpeg,.png',
      acceptedDescription: 'PDF, JPG, or PNG, max 2 MB',
      maxSizeKb: 2048,
      required: needsDisability,
      conditionalNote: needsDisability
        ? 'Required because Disability Status is marked Yes.'
        : 'Conditional (required only if Disability Status is Yes).',
    },
  ];
}

export function createInitialApplicationData(student?: StudentProfile | null): ApplicationFormData {
  return {
    personal: {
      studentName: student?.fullName ?? '',
      dateOfBirth: '',
      gender: '',
      nationality: 'Indian',
      religion: '',
      category: '',
      casteCommunity: '',
      maritalStatus: 'Unmarried',
      disabilityStatus: 'No',
      disabilityPercentage: '',
      fatherName: '',
      motherName: '',
      guardianName: '',
      annualFamilyIncome: '',
      domicileState: '',
    },
    address: {
      communication: {
        houseNumber: '',
        street: '',
        villageCity: '',
        talukTehsil: '',
        district: '',
        state: '',
        pinCode: '',
      },
      mobileNumber: student?.mobile ?? '',
      alternateMobileNumber: '',
      emailAddress: student?.email ?? '',
      sameAsCommunication: false,
      permanent: {
        houseNumber: '',
        street: '',
        villageCity: '',
        district: '',
        state: '',
        pinCode: '',
      },
    },
    family: {
      fatherName: '',
      fatherOccupation: '',
      fatherAnnualIncome: '',
      motherName: '',
      motherOccupation: '',
      motherAnnualIncome: '',
      guardianOccupation: '',
      totalAnnualFamilyIncome: '',
      familyMembersCount: '',
      earningMembersCount: '',
      incomeCertificateNumber: '',
      issuingAuthority: '',
      issueDate: '',
    },
    academic10: {
      schoolName: '',
      boardName: '',
      schoolLocation: '',
      rollNumber: '',
      registrationNumber: '',
      yearOfPassing: '',
      gradingSystem: 'Marks',
      maximumMarks: '',
      marksObtained: '',
      calculatedPercentage: '',
      gradeOrCgpa: '',
      resultStatus: 'Passed',
    },
    academic12: {
      schoolCollegeName: '',
      educationBoard: '',
      stream: '',
      rollNumber: '',
      yearOfPassing: '',
      gradingSystem: 'Marks',
      maximumMarks: '',
      marksObtained: '',
      calculatedPercentage: '',
      gradeOrCgpa: '',
      resultStatus: 'Passed',
    },
    currentEducation: {
      institutionName: '',
      institutionType: '',
      institutionState: '',
      institutionDistrict: '',
      aisheCode: '',
      courseName: '',
      degreeType: '',
      departmentStream: '',
      currentAcademicYear: ACADEMIC_YEAR,
      currentSemester: '',
      admissionYear: '',
      enrollmentNumber: '',
      modeOfStudy: 'Regular',
      previousExamMarks: '',
      previousExamPercentage: '',
      currentAcademicStatus: 'Pursuing',
      hostelOrDayScholar: 'Day Scholar',
    },
    scholarship: {
      schemeId: 'merit',
      academicYear: ACADEMIC_YEAR,
      applicationType: 'Fresh',
      scholarshipCategory: 'Post-Matric / Higher Education',
      reasonForApplying: '',
      previousScholarshipReceived: 'No',
      previousScholarshipDetails: '',
    },
    bank: {
      accountHolderName: student?.fullName ?? '',
      bankName: '',
      branchName: '',
      accountNumber: '',
      confirmAccountNumber: '',
      ifscCode: '',
      accountType: 'Savings',
      branchAddress: '',
    },
    documents: {},
    reviewConfirmed: false,
    declarationAccepted: false,
    lastSavedAt: null,
  };
}

export function calculatePercentage(marksObtained: string, maximumMarks: string): string {
  const obtained = parseFloat(marksObtained);
  const max = parseFloat(maximumMarks);
  if (Number.isNaN(obtained) || Number.isNaN(max) || max <= 0 || obtained < 0 || obtained > max) {
    return '';
  }
  return ((obtained / max) * 100).toFixed(2);
}

export function maskAccountNumber(accountNumber: string): string {
  const clean = accountNumber.trim();
  if (!clean) {
    return 'Not Provided';
  }
  if (clean.length <= 4) {
    return 'XXXX';
  }
  return `${'X'.repeat(clean.length - 4)}${clean.slice(-4)}`;
}

export function getQualifyingPercentage(data: ApplicationFormData): number | null {
  const candidates = [
    data.currentEducation.previousExamPercentage,
    data.academic12.calculatedPercentage,
    data.academic10.calculatedPercentage,
  ];
  for (const raw of candidates) {
    const num = parseFloat(raw);
    if (!Number.isNaN(num) && num > 0) {
      return num;
    }
  }
  if (data.academic12.gradingSystem === 'CGPA' && data.academic12.gradeOrCgpa) {
    const cgpa = parseFloat(data.academic12.gradeOrCgpa);
    if (!Number.isNaN(cgpa) && cgpa > 0 && cgpa <= 10) {
      return Number((cgpa * 9.5).toFixed(2));
    }
  }
  return null;
}

export function getEffectiveFamilyIncome(data: ApplicationFormData): number | null {
  const raw = data.family.totalAnnualFamilyIncome || data.personal.annualFamilyIncome;
  if (!raw) {
    return null;
  }
  const num = parseFloat(raw);
  return Number.isNaN(num) ? null : num;
}

export function validateSection(
  sectionId: ApplicationSectionId,
  data: ApplicationFormData
): ValidationErrors {
  const errors: ValidationErrors = {};

  if (sectionId === 'personal') {
    const p = data.personal;
    if (!p.studentName.trim()) errors.studentName = 'Student Full Name is required.';
    if (!p.dateOfBirth) errors.dateOfBirth = 'Date of Birth is required.';
    if (!p.gender) errors.gender = 'Select gender.';
    if (!p.nationality.trim()) errors.nationality = 'Nationality is required.';
    if (!p.category) errors.category = 'Select social category.';
    if (p.category && p.category !== 'General' && !p.casteCommunity.trim()) {
      errors.casteCommunity = 'Caste / Community is required for the selected category.';
    }
    if (!p.maritalStatus) errors.maritalStatus = 'Select marital status.';
    if (p.disabilityStatus === 'Yes') {
      const pct = parseFloat(p.disabilityPercentage);
      if (Number.isNaN(pct) || pct < 1 || pct > 100) {
        errors.disabilityPercentage = 'Enter a valid disability percentage between 1 and 100.';
      }
    }
    if (!p.fatherName.trim()) errors.fatherName = "Father's Full Name is required.";
    if (!p.motherName.trim()) errors.motherName = "Mother's Full Name is required.";
    if (!p.annualFamilyIncome || Number(p.annualFamilyIncome) < 0) {
      errors.annualFamilyIncome = 'Enter valid Annual Family Income (INR).';
    }
    if (!p.domicileState) errors.domicileState = 'Select Domicile State.';
  }

  if (sectionId === 'address') {
    const a = data.address;
    if (!a.communication.houseNumber.trim()) errors.commHouseNumber = 'House / Door Number is required.';
    if (!a.communication.street.trim()) errors.commStreet = 'Street / Locality is required.';
    if (!a.communication.villageCity.trim()) errors.commVillageCity = 'Village / Town / City is required.';
    if (!a.communication.talukTehsil?.trim()) errors.commTaluk = 'Taluk / Tehsil is required.';
    if (!a.communication.district.trim()) errors.commDistrict = 'District is required.';
    if (!a.communication.state) errors.commState = 'State is required.';
    if (!/^\d{6}$/.test(a.communication.pinCode.trim())) {
      errors.commPinCode = 'Enter a valid 6-digit PIN Code.';
    }

    if (!validateIndianMobile(a.mobileNumber)) {
      errors.contactMobile = 'Enter a valid 10-digit mobile number starting with 6–9.';
    }
    if (a.alternateMobileNumber.trim() && !validateIndianMobile(a.alternateMobileNumber)) {
      errors.contactAltMobile = 'Enter a valid 10-digit alternate mobile number.';
    }
    if (!validateEmailFormat(a.emailAddress)) {
      errors.contactEmail = 'Enter a valid email address.';
    }

    if (!a.sameAsCommunication) {
      if (!a.permanent.houseNumber.trim()) errors.permHouseNumber = 'Permanent House Number is required.';
      if (!a.permanent.street.trim()) errors.permStreet = 'Permanent Street is required.';
      if (!a.permanent.villageCity.trim()) errors.permVillageCity = 'Permanent Village / City is required.';
      if (!a.permanent.district.trim()) errors.permDistrict = 'Permanent District is required.';
      if (!a.permanent.state) errors.permState = 'Permanent State is required.';
      if (!/^\d{6}$/.test(a.permanent.pinCode.trim())) {
        errors.permPinCode = 'Enter a valid 6-digit Permanent PIN Code.';
      }
    }
  }

  if (sectionId === 'family') {
    const f = data.family;
    if (!f.fatherName.trim()) errors.familyFatherName = "Father's Name is required.";
    if (!f.fatherOccupation.trim()) errors.fatherOccupation = "Father's Occupation is required.";
    if (f.fatherAnnualIncome === '' || Number(f.fatherAnnualIncome) < 0) {
      errors.fatherAnnualIncome = "Enter Father's Annual Income (0 if not earning).";
    }
    if (!f.motherName.trim()) errors.familyMotherName = "Mother's Name is required.";
    if (!f.motherOccupation.trim()) errors.motherOccupation = "Mother's Occupation is required.";
    if (f.motherAnnualIncome === '' || Number(f.motherAnnualIncome) < 0) {
      errors.motherAnnualIncome = "Enter Mother's Annual Income (0 if not earning).";
    }
    if (data.personal.guardianName.trim() && !f.guardianOccupation.trim()) {
      errors.guardianOccupation = 'Guardian Occupation is required when Guardian Name is entered.';
    }

    const fatherInc = Number(f.fatherAnnualIncome) || 0;
    const motherInc = Number(f.motherAnnualIncome) || 0;
    const totalInc = Number(f.totalAnnualFamilyIncome);
    if (f.totalAnnualFamilyIncome === '' || Number.isNaN(totalInc) || totalInc < 0) {
      errors.totalAnnualFamilyIncome = 'Total Annual Family Income is required.';
    } else if (totalInc < fatherInc + motherInc) {
      errors.totalAnnualFamilyIncome = `Total family income cannot be less than Father + Mother income (₹${(
        fatherInc + motherInc
      ).toLocaleString('en-IN')}).`;
    }

    const members = Number(f.familyMembersCount);
    const earners = Number(f.earningMembersCount);
    if (!f.familyMembersCount || members < 1) {
      errors.familyMembersCount = 'Enter total number of family members (minimum 1).';
    }
    if (f.earningMembersCount === '' || earners < 0) {
      errors.earningMembersCount = 'Enter number of earning members.';
    } else if (members > 0 && earners > members) {
      errors.earningMembersCount = 'Earning members cannot exceed total family members.';
    }
    if (!f.incomeCertificateNumber.trim()) {
      errors.incomeCertificateNumber = 'Demo Income Certificate Number is required.';
    }
    if (!f.issuingAuthority.trim()) {
      errors.issuingAuthority = 'Issuing Authority is required.';
    }
    if (!f.issueDate) {
      errors.issueDate = 'Income Certificate Issue Date is required.';
    }
  }

  if (sectionId === 'academic10') {
    const a10 = data.academic10;
    if (!a10.schoolName.trim()) errors.tenthSchoolName = '10th School Name is required.';
    if (!a10.boardName.trim()) errors.tenthBoardName = 'Board Name is required.';
    if (!a10.schoolLocation.trim()) errors.tenthSchoolLocation = 'School Location is required.';
    if (!a10.rollNumber.trim()) errors.tenthRollNumber = '10th Roll Number is required.';
    if (!/^\d{4}$/.test(a10.yearOfPassing.trim())) {
      errors.tenthYearOfPassing = 'Enter a valid 4-digit Year of Passing.';
    }

    if (a10.gradingSystem === 'Marks') {
      const max = parseFloat(a10.maximumMarks);
      const obt = parseFloat(a10.marksObtained);
      if (Number.isNaN(max) || max <= 0) errors.tenthMaxMarks = 'Enter valid Maximum Marks.';
      if (Number.isNaN(obt) || obt < 0) {
        errors.tenthMarksObtained = 'Enter valid Marks Obtained.';
      } else if (!Number.isNaN(max) && obt > max) {
        errors.tenthMarksObtained = 'Marks Obtained cannot exceed Maximum Marks.';
      }
    } else {
      const cgpa = parseFloat(a10.gradeOrCgpa);
      if (Number.isNaN(cgpa) || cgpa <= 0 || cgpa > 10) {
        errors.tenthGradeOrCgpa = 'Enter a valid CGPA between 0.1 and 10.0.';
      }
    }
    if (!a10.resultStatus) errors.tenthResultStatus = 'Select Result Status.';
  }

  if (sectionId === 'academic12') {
    const a12 = data.academic12;
    if (!a12.schoolCollegeName.trim()) errors.twelfthSchoolName = '12th School / College Name is required.';
    if (!a12.educationBoard.trim()) errors.twelfthBoard = 'Education Board is required.';
    if (!a12.stream) errors.twelfthStream = 'Select 12th Stream.';
    if (!a12.rollNumber.trim()) errors.twelfthRollNumber = '12th Roll Number is required.';
    if (!/^\d{4}$/.test(a12.yearOfPassing.trim())) {
      errors.twelfthYearOfPassing = 'Enter a valid 4-digit Year of Passing.';
    }

    if (a12.gradingSystem === 'Marks') {
      const max = parseFloat(a12.maximumMarks);
      const obt = parseFloat(a12.marksObtained);
      if (Number.isNaN(max) || max <= 0) errors.twelfthMaxMarks = 'Enter valid Maximum Marks.';
      if (Number.isNaN(obt) || obt < 0) {
        errors.twelfthMarksObtained = 'Enter valid Marks Obtained.';
      } else if (!Number.isNaN(max) && obt > max) {
        errors.twelfthMarksObtained = 'Marks Obtained cannot exceed Maximum Marks.';
      }
    } else {
      const cgpa = parseFloat(a12.gradeOrCgpa);
      if (Number.isNaN(cgpa) || cgpa <= 0 || cgpa > 10) {
        errors.twelfthGradeOrCgpa = 'Enter a valid CGPA between 0.1 and 10.0.';
      }
    }
    if (!a12.resultStatus) errors.twelfthResultStatus = 'Select Result Status.';
  }

  if (sectionId === 'currentEducation') {
    const c = data.currentEducation;
    if (!c.institutionName.trim()) errors.institutionName = 'Current Institution Name is required.';
    if (!c.institutionType) errors.institutionType = 'Select Institution Type.';
    if (!c.institutionState) errors.institutionState = 'Select Institution State.';
    if (!c.institutionDistrict.trim()) errors.institutionDistrict = 'Institution District is required.';
    if (!c.aisheCode.trim()) errors.aisheCode = 'Institution ID / Demo AISHE Code is required.';
    if (!c.courseName.trim()) errors.courseName = 'Course Name is required.';
    if (!c.degreeType) errors.degreeType = 'Select Degree / Diploma Type.';
    if (!c.departmentStream.trim()) errors.departmentStream = 'Department / Stream is required.';
    if (!c.currentSemester) errors.currentSemester = 'Select Current Semester / Year.';
    if (!/^\d{4}$/.test(c.admissionYear.trim())) {
      errors.admissionYear = 'Enter valid 4-digit Admission Year.';
    }
    if (!c.enrollmentNumber.trim()) errors.enrollmentNumber = 'Enrollment Number is required.';
    if (!c.modeOfStudy) errors.modeOfStudy = 'Select Mode of Study.';
    if (!c.previousExamMarks.trim()) errors.previousExamMarks = 'Enter Previous Examination Marks.';
    const prevPct = parseFloat(c.previousExamPercentage);
    if (Number.isNaN(prevPct) || prevPct < 0 || prevPct > 100) {
      errors.previousExamPercentage = 'Enter valid Previous Examination Percentage (0–100).';
    }
    if (!c.currentAcademicStatus) errors.currentAcademicStatus = 'Select Current Academic Status.';
    if (!c.hostelOrDayScholar) errors.hostelOrDayScholar = 'Select Hostel or Day Scholar.';
  }

  if (sectionId === 'scholarship') {
    const s = data.scholarship;
    if (!s.schemeId) errors.scholarshipSchemeId = 'Select a scholarship scheme.';
    if (!s.applicationType) errors.applicationType = 'Select Fresh or Renewal application.';
    if (!s.scholarshipCategory.trim()) errors.scholarshipCategory = 'Enter Scholarship Category.';
    if (!s.reasonForApplying.trim() || s.reasonForApplying.trim().length < 15) {
      errors.reasonForApplying = 'Provide a brief reason for applying (minimum 15 characters).';
    }
    if (s.previousScholarshipReceived === 'Yes' && !s.previousScholarshipDetails.trim()) {
      errors.previousScholarshipDetails = 'Enter details of the previous scholarship received.';
    }
  }

  if (sectionId === 'bank') {
    const b = data.bank;
    if (!b.accountHolderName.trim()) {
      errors.bankAccountHolderName = 'Account Holder Name is required.';
    }
    if (!b.bankName.trim()) errors.bankName = 'Bank Name is required.';
    if (!b.branchName.trim()) errors.branchName = 'Branch Name is required.';
    if (!/^\d{9,18}$/.test(b.accountNumber.trim())) {
      errors.bankAccountNumber = 'Enter a fictional 9–18 digit demo account number.';
    }
    if (!b.confirmAccountNumber.trim()) {
      errors.bankConfirmAccountNumber = 'Confirm Account Number is required.';
    } else if (b.accountNumber.trim() !== b.confirmAccountNumber.trim()) {
      errors.bankConfirmAccountNumber = 'Account numbers do not match.';
    }
    if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(b.ifscCode.trim().toUpperCase())) {
      errors.bankIfscCode = 'Enter a valid 11-character IFSC format (e.g. DEMO0001234).';
    }
    if (!b.accountType) errors.bankAccountType = 'Select Account Type.';
    if (!b.branchAddress.trim()) errors.bankBranchAddress = 'Bank Branch Address is required.';
    if (!data.documents.bankPassbook) {
      errors.bankPassbook = 'Upload a sample Bank Passbook file (PDF/JPG/PNG).';
    }
  }

  if (sectionId === 'documents') {
    const specs = getDocumentSpecs(data);
    for (const spec of specs) {
      if (spec.required && !data.documents[spec.key]) {
        errors[`doc_${spec.key}`] = `${spec.label} is required.`;
      }
    }
  }

  if (sectionId === 'preview') {
    if (!data.reviewConfirmed) {
      errors.reviewConfirmed = 'Please confirm that you have reviewed all entered sections.';
    }
  }

  return errors;
}

export function isSectionComplete(
  sectionId: ApplicationSectionId,
  data: ApplicationFormData
): boolean {
  if (sectionId === 'captcha') {
    return data.declarationAccepted;
  }
  return Object.keys(validateSection(sectionId, data)).length === 0;
}

export function generateDemoReferenceNumber(): string {
  const randomSeq = String(Math.floor(100000 + Math.random() * 900000));
  return `AVSCH-2026-${randomSeq}`;
}

export function buildSubmittedRecord(
  username: string,
  data: ApplicationFormData
): SubmittedApplicationRecord {
  const scheme = getSchemeById(data.scholarship.schemeId);
  const specs = getDocumentSpecs(data);
  const uploadedLabels = specs
    .filter((spec) => Boolean(data.documents[spec.key]))
    .map((spec) => `${spec.label}: ${data.documents[spec.key]?.fileName ?? ''}`);

  return {
    referenceNumber: generateDemoReferenceNumber(),
    username,
    studentName: data.personal.studentName || 'Demo Applicant',
    schemeId: data.scholarship.schemeId,
    schemeName: scheme?.name ?? 'Merit-Based Student Scholarship',
    academicYear: data.scholarship.academicYear || ACADEMIC_YEAR,
    institutionName: data.currentEducation.institutionName || 'Demonstration Institution',
    submittedAt: new Date().toISOString(),
    status: 'Submitted',
    uploadedDocumentLabels: uploadedLabels,
    declarationConfirmed: data.declarationAccepted,
    maskedBankAccount: maskAccountNumber(data.bank.accountNumber),
  };
}

function escapePdfText(text: string): string {
  return text
    .replace(/[^\x20-\x7E]/g, ' ')
    .replace(/\\/g, '\\\\')
    .replace(/\(/g, '\\(')
    .replace(/\)/g, '\\)');
}

/**
 * Generates and downloads a valid, standalone PDF 1.4 acknowledgement document
 * purely in the browser with zero external library dependencies.
 */
export function downloadAcknowledgementPdf(record: SubmittedApplicationRecord): void {
  const submittedDate = new Date(record.submittedAt).toLocaleString('en-IN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  });

  const lines: string[] = [
    'NATIONAL STUDENT SCHOLARSHIP ASSISTANCE PORTAL (NSSAP)',
    'Scholarship Application and Student Services - Academic Year ' + record.academicYear,
    'DEMONSTRATION PORTAL - NOT AN OFFICIAL GOVERNMENT WEBSITE',
    '--------------------------------------------------------------------------',
    'APPLICATION ACKNOWLEDGEMENT RECEIPT (DEMONSTRATION ONLY)',
    '--------------------------------------------------------------------------',
    `Application Reference Number : ${record.referenceNumber}`,
    `Application Status           : ${record.status}`,
    `Submission Date and Time     : ${submittedDate}`,
    `Student Name                 : ${record.studentName}`,
    `Scholarship Scheme           : ${record.schemeName}`,
    `Academic Year                : ${record.academicYear}`,
    `Institution Name             : ${record.institutionName}`,
    `Masked Bank Account          : ${record.maskedBankAccount}`,
    `Declaration Confirmation     : ${record.declarationConfirmed ? 'Confirmed by Applicant' : 'Pending'}`,
    '--------------------------------------------------------------------------',
    'DOCUMENT SUBMISSION SUMMARY:',
    ...(record.uploadedDocumentLabels.length > 0
      ? record.uploadedDocumentLabels.map((doc) => `  - ${doc}`)
      : ['  - No documents attached in this demonstration submission.']),
    '--------------------------------------------------------------------------',
    'IMPORTANT NOTICE:',
    'This acknowledgement is generated locally by the standalone NSSAP',
    'demonstration portal for interface and workflow preview only.',
    'It is NOT an official government scholarship receipt.',
  ];

  const streamLines = [
    'BT',
    '/F1 11 Tf',
    '50 770 Td',
    '16 TL',
    ...lines.map((line, idx) => `${idx === 0 ? '' : 'T* '}(${escapePdfText(line)}) Tj`),
    'ET',
  ].join('\n');

  const objects: string[] = [
    '1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n',
    '2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n',
    '3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n',
    '4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n',
    `5 0 obj\n<< /Length ${streamLines.length} >>\nstream\n${streamLines}\nendstream\nendobj\n`,
  ];

  let pdf = '%PDF-1.4\n';
  const offsets: number[] = [0];
  for (const obj of objects) {
    offsets.push(pdf.length);
    pdf += obj;
  }

  const xrefOffset = pdf.length;
  pdf += `xref\n0 ${objects.length + 1}\n`;
  pdf += '0000000000 65535 f \n';
  for (let i = 1; i <= objects.length; i += 1) {
    pdf += `${String(offsets[i]).padStart(10, '0')} 00000 n \n`;
  }

  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF`;

  const blob = new Blob([pdf], { type: 'application/pdf' });
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${record.referenceNumber}-Acknowledgement.pdf`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(url);
}
