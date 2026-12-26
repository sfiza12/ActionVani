import { ApplicationFormData, SubmittedApplicationRecord } from '../types/application';
import { StudentProfile } from '../types/student';

const KEYS = {
  STUDENT_PROFILES: 'nssap_demo_student_profiles_v2',
  CURRENT_SESSION_USER: 'nssap_demo_current_user_v2',
  DRAFT_PREFIX: 'nssap_demo_application_draft_v2_',
  SUBMISSIONS_PREFIX: 'nssap_demo_submissions_v2_',
} as const;

function safeReadJson<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) {
      return fallback;
    }
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function safeWriteJson<T>(key: string, value: T): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore quota or storage restriction errors in demo mode
  }
}

export function loadStudentProfiles(): StudentProfile[] {
  return safeReadJson<StudentProfile[]>(KEYS.STUDENT_PROFILES, []);
}

export function saveStudentProfiles(profiles: StudentProfile[]): void {
  safeWriteJson(KEYS.STUDENT_PROFILES, profiles);
}

export function loadCurrentSessionUsername(): string | null {
  try {
    return window.localStorage.getItem(KEYS.CURRENT_SESSION_USER);
  } catch {
    return null;
  }
}

export function saveCurrentSessionUsername(username: string | null): void {
  try {
    if (username) {
      window.localStorage.setItem(KEYS.CURRENT_SESSION_USER, username);
    } else {
      window.localStorage.removeItem(KEYS.CURRENT_SESSION_USER);
    }
  } catch {
    // Ignore storage restriction errors
  }
}

/**
 * Strips all bank account details before persisting a draft to LocalStorage.
 * Security rule: Never save actual bank account details in LocalStorage.
 */
export function saveApplicationDraft(username: string, data: ApplicationFormData): void {
  const sanitizedDraft: ApplicationFormData = {
    ...data,
    bank: {
      accountHolderName: '',
      bankName: '',
      branchName: '',
      accountNumber: '',
      confirmAccountNumber: '',
      ifscCode: '',
      accountType: 'Savings',
      branchAddress: '',
    },
    lastSavedAt: new Date().toISOString(),
  };
  safeWriteJson(`${KEYS.DRAFT_PREFIX}${username.toLowerCase()}`, sanitizedDraft);
}

export function loadApplicationDraft(username: string): ApplicationFormData | null {
  return safeReadJson<ApplicationFormData | null>(
    `${KEYS.DRAFT_PREFIX}${username.toLowerCase()}`,
    null
  );
}

export function clearApplicationDraft(username: string): void {
  try {
    window.localStorage.removeItem(`${KEYS.DRAFT_PREFIX}${username.toLowerCase()}`);
  } catch {
    // Ignore storage errors
  }
}

export function loadSubmittedApplications(username: string): SubmittedApplicationRecord[] {
  return safeReadJson<SubmittedApplicationRecord[]>(
    `${KEYS.SUBMISSIONS_PREFIX}${username.toLowerCase()}`,
    []
  );
}

export function saveSubmittedApplication(
  username: string,
  record: SubmittedApplicationRecord
): SubmittedApplicationRecord[] {
  const existing = loadSubmittedApplications(username);
  const updated = [record, ...existing];
  safeWriteJson(`${KEYS.SUBMISSIONS_PREFIX}${username.toLowerCase()}`, updated);
  return updated;
}
