export type ApplicationSectionId =
  | 'personal'
  | 'address'
  | 'family'
  | 'academic10'
  | 'academic12'
  | 'currentEducation'
  | 'scholarship'
  | 'bank'
  | 'documents'
  | 'preview'
  | 'captcha';

export interface PersonalDetailsData {
  studentName: string;
  dateOfBirth: string;
  gender: string;
  nationality: string;
  religion: string;
  category: string;
  casteCommunity: string;
  maritalStatus: string;
  disabilityStatus: 'Yes' | 'No';
  disabilityPercentage: string;
  fatherName: string;
  motherName: string;
  guardianName: string;
  annualFamilyIncome: string;
  domicileState: string;
}

export interface AddressBlockData {
  houseNumber: string;
  street: string;
  villageCity: string;
  talukTehsil?: string;
  district: string;
  state: string;
  pinCode: string;
}

export interface AddressDetailsData {
  communication: AddressBlockData;
  mobileNumber: string;
  alternateMobileNumber: string;
  emailAddress: string;
  sameAsCommunication: boolean;
  permanent: AddressBlockData;
}

export interface FamilyDetailsData {
  fatherName: string;
  fatherOccupation: string;
  fatherAnnualIncome: string;
  motherName: string;
  motherOccupation: string;
  motherAnnualIncome: string;
  guardianOccupation: string;
  totalAnnualFamilyIncome: string;
  familyMembersCount: string;
  earningMembersCount: string;
  incomeCertificateNumber: string;
  issuingAuthority: string;
  issueDate: string;
}

export interface TenthAcademicData {
  schoolName: string;
  boardName: string;
  schoolLocation: string;
  rollNumber: string;
  registrationNumber: string;
  yearOfPassing: string;
  gradingSystem: 'Marks' | 'CGPA';
  maximumMarks: string;
  marksObtained: string;
  calculatedPercentage: string;
  gradeOrCgpa: string;
  resultStatus: string;
}

export interface TwelfthAcademicData {
  schoolCollegeName: string;
  educationBoard: string;
  stream: string;
  rollNumber: string;
  yearOfPassing: string;
  gradingSystem: 'Marks' | 'CGPA';
  maximumMarks: string;
  marksObtained: string;
  calculatedPercentage: string;
  gradeOrCgpa: string;
  resultStatus: string;
}

export interface CurrentEducationData {
  institutionName: string;
  institutionType: string;
  institutionState: string;
  institutionDistrict: string;
  aisheCode: string;
  courseName: string;
  degreeType: string;
  departmentStream: string;
  currentAcademicYear: string;
  currentSemester: string;
  admissionYear: string;
  enrollmentNumber: string;
  modeOfStudy: string;
  previousExamMarks: string;
  previousExamPercentage: string;
  currentAcademicStatus: string;
  hostelOrDayScholar: string;
}

export interface ScholarshipDetailsData {
  schemeId: string;
  academicYear: string;
  applicationType: 'Fresh' | 'Renewal';
  scholarshipCategory: string;
  reasonForApplying: string;
  previousScholarshipReceived: 'Yes' | 'No';
  previousScholarshipDetails: string;
}

export interface BankDetailsData {
  accountHolderName: string;
  bankName: string;
  branchName: string;
  accountNumber: string;
  confirmAccountNumber: string;
  ifscCode: string;
  accountType: 'Savings' | 'Other';
  branchAddress: string;
}

export interface UploadedDocumentMeta {
  documentKey: DocumentKey;
  fileName: string;
  fileSizeBytes: number;
  fileType: string;
  uploadedAt: string;
}

export type DocumentKey =
  | 'photograph'
  | 'signature'
  | 'tenthMarksheet'
  | 'twelfthMarksheet'
  | 'incomeCertificate'
  | 'casteCertificate'
  | 'domicileCertificate'
  | 'bonafideCertificate'
  | 'collegeIdCard'
  | 'bankPassbook'
  | 'disabilityCertificate';

export type DocumentUploadMap = Partial<Record<DocumentKey, UploadedDocumentMeta>>;

export interface ApplicationFormData {
  personal: PersonalDetailsData;
  address: AddressDetailsData;
  family: FamilyDetailsData;
  academic10: TenthAcademicData;
  academic12: TwelfthAcademicData;
  currentEducation: CurrentEducationData;
  scholarship: ScholarshipDetailsData;
  bank: BankDetailsData;
  documents: DocumentUploadMap;
  reviewConfirmed: boolean;
  declarationAccepted: boolean;
  lastSavedAt: string | null;
}

export interface SubmittedApplicationRecord {
  referenceNumber: string;
  username: string;
  studentName: string;
  schemeId: string;
  schemeName: string;
  academicYear: string;
  institutionName: string;
  submittedAt: string;
  status: 'Submitted';
  uploadedDocumentLabels: string[];
  declarationConfirmed: boolean;
  maskedBankAccount: string;
}

export type ValidationErrors = Record<string, string>;

export type EligibilityOutcome = 'eligible' | 'potentially-eligible' | 'criteria-not-met';

export interface EligibilityAssessment {
  outcome: EligibilityOutcome;
  label: string;
  explanation: string;
  checks: {
    label: string;
    passed: boolean;
    detail: string;
  }[];
}
