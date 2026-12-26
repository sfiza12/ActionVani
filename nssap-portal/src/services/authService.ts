import { ACADEMIC_YEAR } from '../config/scholarshipSchemes';
import {
  LoginCredentials,
  PasswordResetInput,
  RegisterStudentInput,
  StudentProfile,
} from '../types/student';
import {
  loadCurrentSessionUsername,
  loadStudentProfiles,
  saveCurrentSessionUsername,
  saveStudentProfiles,
} from './storageService';

/**
 * Pre-seeded fictional demonstration accounts.
 * Credentials are kept strictly in memory (never saved as passwords in LocalStorage).
 */
const DEFAULT_DEMO_PROFILES: StudentProfile[] = [
  {
    id: 'STU-DEMO-001',
    fullName: 'Rahul Kumar (Demo)',
    username: 'rahul.demo',
    email: 'rahul.demo@nssap.example.org',
    mobile: '9876543210',
    academicYear: ACADEMIC_YEAR,
    registeredAt: '2026-08-01T09:30:00.000Z',
  },
  {
    id: 'STU-DEMO-002',
    fullName: 'Ananya Sharma (Demo)',
    username: 'ananya.demo',
    email: 'ananya.demo@nssap.example.org',
    mobile: '9123456780',
    academicYear: ACADEMIC_YEAR,
    registeredAt: '2026-08-02T11:15:00.000Z',
  },
];

// In-memory verifier map (never persisted to LocalStorage)
const inMemoryDemoVerifiers = new Map<string, string>([
  ['rahul.demo', 'Demo@1234'],
  ['ananya.demo', 'Demo@1234'],
]);

function getAllProfiles(): StudentProfile[] {
  const stored = loadStudentProfiles();
  const merged = [...DEFAULT_DEMO_PROFILES];
  for (const profile of stored) {
    const exists = merged.some(
      (item) => item.username.toLowerCase() === profile.username.toLowerCase()
    );
    if (!exists) {
      merged.push(profile);
    }
  }
  return merged;
}

export function validateEmailFormat(email: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());
}

export function validateIndianMobile(mobile: string): boolean {
  return /^[6-9]\d{9}$/.test(mobile.trim());
}

export function validatePasswordStrength(password: string): string | null {
  if (password.length < 8) {
    return 'Password must be at least 8 characters long.';
  }
  if (!/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/\d/.test(password)) {
    return 'Password must include uppercase, lowercase, and at least one numeric digit.';
  }
  return null;
}

export function getActiveStudent(): StudentProfile | null {
  const username = loadCurrentSessionUsername();
  if (!username) {
    return null;
  }
  return (
    getAllProfiles().find((p) => p.username.toLowerCase() === username.toLowerCase()) ?? null
  );
}

export function loginDemoStudent(credentials: LoginCredentials): {
  success: boolean;
  student?: StudentProfile;
  error?: string;
} {
  const usernameKey = credentials.username.trim().toLowerCase();
  const password = credentials.password;

  if (!usernameKey || !password) {
    return {
      success: false,
      error: 'Please enter both your username and password.',
    };
  }

  const profile = getAllProfiles().find((p) => p.username.toLowerCase() === usernameKey);
  if (!profile) {
    return {
      success: false,
      error:
        'Demo account not found. Use demo username "rahul.demo" (password: Demo@1234) or register a new demo account.',
    };
  }

  const expectedVerifier = inMemoryDemoVerifiers.get(usernameKey);
  // If user registered in a previous browser session (since passwords are never persisted to LocalStorage),
  // accept any valid-strength demo password for that non-seeded profile in demonstration mode.
  if (expectedVerifier && expectedVerifier !== password) {
    return {
      success: false,
      error: 'Incorrect password for this demonstration account. Please try again.',
    };
  }

  if (!expectedVerifier && password.length < 8) {
    return {
      success: false,
      error: 'Please enter a valid demo password (minimum 8 characters).',
    };
  }

  saveCurrentSessionUsername(profile.username);
  return { success: true, student: profile };
}

export function registerDemoStudent(input: RegisterStudentInput): {
  success: boolean;
  student?: StudentProfile;
  errors?: Record<string, string>;
} {
  const errors: Record<string, string> = {};
  const trimmedName = input.fullName.trim();
  const trimmedUsername = input.username.trim();
  const trimmedEmail = input.email.trim();
  const trimmedMobile = input.mobile.trim();

  if (!trimmedName || trimmedName.length < 3) {
    errors.fullName = 'Enter your full name (minimum 3 characters).';
  }

  if (!trimmedUsername || !/^[a-zA-Z0-9._-]{4,24}$/.test(trimmedUsername)) {
    errors.username =
      'Username must be 4–24 characters using letters, numbers, dots, underscores, or hyphens.';
  } else {
    const existing = getAllProfiles().some(
      (p) => p.username.toLowerCase() === trimmedUsername.toLowerCase()
    );
    if (existing) {
      errors.username = 'This username is already registered in demo accounts. Choose another.';
    }
  }

  if (!trimmedEmail || !validateEmailFormat(trimmedEmail)) {
    errors.email = 'Enter a valid email address (e.g. student.demo@example.org).';
  }

  if (!trimmedMobile || !validateIndianMobile(trimmedMobile)) {
    errors.mobile = 'Enter a valid 10-digit mobile number starting with 6–9.';
  }

  const pwdError = validatePasswordStrength(input.password);
  if (pwdError) {
    errors.password = pwdError;
  }

  if (!input.confirmPassword) {
    errors.confirmPassword = 'Confirm your password.';
  } else if (input.password !== input.confirmPassword) {
    errors.confirmPassword = 'Passwords do not match.';
  }

  if (!input.acceptedTerms) {
    errors.acceptedTerms = 'You must accept the demonstration Terms and Conditions to register.';
  }

  if (Object.keys(errors).length > 0) {
    return { success: false, errors };
  }

  const newProfile: StudentProfile = {
    id: `STU-DEMO-${Math.floor(100 + Math.random() * 900)}`,
    fullName: trimmedName,
    username: trimmedUsername,
    email: trimmedEmail,
    mobile: trimmedMobile,
    academicYear: ACADEMIC_YEAR,
    registeredAt: new Date().toISOString(),
  };

  const existingStored = loadStudentProfiles();
  saveStudentProfiles([...existingStored, newProfile]);
  inMemoryDemoVerifiers.set(trimmedUsername.toLowerCase(), input.password);
  saveCurrentSessionUsername(newProfile.username);

  return { success: true, student: newProfile };
}

export function verifyDemoAccountForReset(
  username: string,
  email: string
): { valid: boolean; error?: string } {
  const u = username.trim().toLowerCase();
  const e = email.trim().toLowerCase();
  if (!u || !e) {
    return { valid: false, error: 'Enter both registered username and registered email address.' };
  }
  const match = getAllProfiles().find(
    (p) => p.username.toLowerCase() === u && p.email.toLowerCase() === e
  );
  if (!match) {
    return {
      valid: false,
      error:
        'No matching demonstration account found. Example demo account: username "rahul.demo" and email "rahul.demo@nssap.example.org".',
    };
  }
  return { valid: true };
}

export function resetDemoPassword(input: PasswordResetInput): {
  success: boolean;
  errors?: Record<string, string>;
} {
  const errors: Record<string, string> = {};
  const check = verifyDemoAccountForReset(input.username, input.email);
  if (!check.valid) {
    errors.general = check.error ?? 'Account verification failed.';
  }

  const pwdError = validatePasswordStrength(input.newPassword);
  if (pwdError) {
    errors.newPassword = pwdError;
  }

  if (input.newPassword !== input.confirmNewPassword) {
    errors.confirmNewPassword = 'New password and confirmation do not match.';
  }

  if (Object.keys(errors).length > 0) {
    return { success: false, errors };
  }

  inMemoryDemoVerifiers.set(input.username.trim().toLowerCase(), input.newPassword);
  return { success: true };
}

export function logoutDemoStudent(): void {
  saveCurrentSessionUsername(null);
}
