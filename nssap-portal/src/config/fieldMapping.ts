import { ApplicationFormData, ApplicationSectionId } from '../types/application';

export interface FieldMappingEntry {
  fieldId: string;
  section: ApplicationSectionId;
  label: string;
  applyValue: (prev: ApplicationFormData, value: string | number | boolean) => ApplicationFormData;
}

/**
 * Stable field mapping contract connecting standardized ActionVani event fieldIds
 * (e.g., "studentName", "commDistrict", "bankIfsc") to centralized React form state.
 * External adapters dispatch FIELD_UPDATE / FIELD_CORRECTION events with these IDs
 * without touching the DOM directly.
 */
export const FIELD_MAPPING: Record<string, FieldMappingEntry> = {
  // Section A: Personal Information
  studentName: {
    fieldId: 'studentName',
    section: 'personal',
    label: 'Student Full Name',
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, studentName: String(val) },
    }),
  },
  dateOfBirth: {
    fieldId: 'dateOfBirth',
    section: 'personal',
    label: 'Date of Birth',
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, dateOfBirth: String(val) },
    }),
  },
  gender: {
    fieldId: 'gender',
    section: 'personal',
    label: 'Gender',
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, gender: String(val) },
    }),
  },
  nationality: {
    fieldId: 'nationality',
    section: 'personal',
    label: 'Nationality',
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, nationality: String(val) },
    }),
  },
  category: {
    fieldId: 'category',
    section: 'personal',
    label: 'Category',
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, category: String(val) },
    }),
  },
  fatherName: {
    fieldId: 'fatherName',
    section: 'personal',
    label: "Father's Full Name",
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, fatherName: String(val) },
      family: { ...prev.family, fatherName: String(val) },
    }),
  },
  motherName: {
    fieldId: 'motherName',
    section: 'personal',
    label: "Mother's Full Name",
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, motherName: String(val) },
      family: { ...prev.family, motherName: String(val) },
    }),
  },
  annualFamilyIncome: {
    fieldId: 'annualFamilyIncome',
    section: 'personal',
    label: 'Annual Family Income',
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, annualFamilyIncome: String(val) },
      family: { ...prev.family, totalAnnualFamilyIncome: String(val) },
    }),
  },
  domicileState: {
    fieldId: 'domicileState',
    section: 'personal',
    label: 'Domicile State',
    applyValue: (prev, val) => ({
      ...prev,
      personal: { ...prev.personal, domicileState: String(val) },
    }),
  },

  // Section B: Address & Contact
  commHouseNumber: {
    fieldId: 'commHouseNumber',
    section: 'address',
    label: 'Communication House Number',
    applyValue: (prev, val) => ({
      ...prev,
      address: {
        ...prev.address,
        communication: { ...prev.address.communication, houseNumber: String(val) },
      },
    }),
  },
  commStreet: {
    fieldId: 'commStreet',
    section: 'address',
    label: 'Communication Street / Locality',
    applyValue: (prev, val) => ({
      ...prev,
      address: {
        ...prev.address,
        communication: { ...prev.address.communication, street: String(val) },
      },
    }),
  },
  commVillageCity: {
    fieldId: 'commVillageCity',
    section: 'address',
    label: 'Communication Village / Town / City',
    applyValue: (prev, val) => ({
      ...prev,
      address: {
        ...prev.address,
        communication: { ...prev.address.communication, villageCity: String(val) },
      },
    }),
  },
  commDistrict: {
    fieldId: 'commDistrict',
    section: 'address',
    label: 'Communication District',
    applyValue: (prev, val) => ({
      ...prev,
      address: {
        ...prev.address,
        communication: { ...prev.address.communication, district: String(val) },
      },
    }),
  },
  commState: {
    fieldId: 'commState',
    section: 'address',
    label: 'Communication State',
    applyValue: (prev, val) => ({
      ...prev,
      address: {
        ...prev.address,
        communication: { ...prev.address.communication, state: String(val) },
      },
    }),
  },
  commPinCode: {
    fieldId: 'commPinCode',
    section: 'address',
    label: 'Communication PIN Code',
    applyValue: (prev, val) => ({
      ...prev,
      address: {
        ...prev.address,
        communication: { ...prev.address.communication, pinCode: String(val) },
      },
    }),
  },
  contactMobile: {
    fieldId: 'contactMobile',
    section: 'address',
    label: 'Mobile Number',
    applyValue: (prev, val) => ({
      ...prev,
      address: { ...prev.address, mobileNumber: String(val) },
    }),
  },
  contactEmail: {
    fieldId: 'contactEmail',
    section: 'address',
    label: 'Email Address',
    applyValue: (prev, val) => ({
      ...prev,
      address: { ...prev.address, emailAddress: String(val) },
    }),
  },

  // Section F: Current Education
  institutionName: {
    fieldId: 'institutionName',
    section: 'currentEducation',
    label: 'Current Institution Name',
    applyValue: (prev, val) => ({
      ...prev,
      currentEducation: { ...prev.currentEducation, institutionName: String(val) },
    }),
  },
  courseName: {
    fieldId: 'courseName',
    section: 'currentEducation',
    label: 'Course Name',
    applyValue: (prev, val) => ({
      ...prev,
      currentEducation: { ...prev.currentEducation, courseName: String(val) },
    }),
  },

  // Section G: Scholarship
  scholarshipSchemeId: {
    fieldId: 'scholarshipSchemeId',
    section: 'scholarship',
    label: 'Scholarship Scheme Selection',
    applyValue: (prev, val) => ({
      ...prev,
      scholarship: { ...prev.scholarship, schemeId: String(val) },
    }),
  },

  // Section H: Bank Details
  bankAccountHolderName: {
    fieldId: 'bankAccountHolderName',
    section: 'bank',
    label: 'Account Holder Name',
    applyValue: (prev, val) => ({
      ...prev,
      bank: { ...prev.bank, accountHolderName: String(val) },
    }),
  },
  bankName: {
    fieldId: 'bankName',
    section: 'bank',
    label: 'Bank Name',
    applyValue: (prev, val) => ({
      ...prev,
      bank: { ...prev.bank, bankName: String(val) },
    }),
  },
  bankIfscCode: {
    fieldId: 'bankIfscCode',
    section: 'bank',
    label: 'IFSC Code',
    applyValue: (prev, val) => ({
      ...prev,
      bank: { ...prev.bank, ifscCode: String(val).toUpperCase() },
    }),
  },
};

export function applyMappedFieldUpdate(
  prev: ApplicationFormData,
  fieldId: string,
  value: string | number | boolean | null
): ApplicationFormData {
  if (value === null) {
    return prev;
  }
  const entry = FIELD_MAPPING[fieldId];
  if (!entry) {
    return prev;
  }
  return entry.applyValue(prev, value);
}
