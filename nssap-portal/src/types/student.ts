export interface StudentProfile {
  id: string;
  fullName: string;
  username: string;
  email: string;
  mobile: string;
  academicYear: string;
  registeredAt: string;
}

export interface RegisterStudentInput {
  fullName: string;
  username: string;
  email: string;
  mobile: string;
  password: string;
  confirmPassword: string;
  acceptedTerms: boolean;
}

export interface LoginCredentials {
  username: string;
  password: string;
}

export interface PasswordResetInput {
  username: string;
  email: string;
  newPassword: string;
  confirmNewPassword: string;
}
