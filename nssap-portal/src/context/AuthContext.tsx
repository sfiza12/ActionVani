import { createContext, ReactNode, useContext, useEffect, useState } from 'react';
import {
  getActiveStudent,
  logoutDemoStudent,
} from '../services/authService';
import { saveCurrentSessionUsername } from '../services/storageService';
import { LoginCredentials, RegisterStudentInput, StudentProfile } from '../types/student';

interface AuthContextValue {
  student: StudentProfile | null;
  login: (credentials: LoginCredentials) => Promise<{ success: boolean; error?: string }>;
  register: (input: RegisterStudentInput) => Promise<{
    success: boolean;
    errors?: Record<string, string>;
  }>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);
const NSSAP_API_BASE = String(import.meta.env.VITE_NSSAP_API_BASE || '').replace(/\/$/, '');
const NSSAP_TOKEN_KEY = 'nssap_demo_session_token';

function getStoredToken(): string | null {
  try {
    return window.sessionStorage.getItem(NSSAP_TOKEN_KEY);
  } catch {
    return null;
  }
}

function setStoredToken(token: string | null): void {
  try {
    if (token) {
      window.sessionStorage.setItem(NSSAP_TOKEN_KEY, token);
    } else {
      window.sessionStorage.removeItem(NSSAP_TOKEN_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [student, setStudent] = useState<StudentProfile | null>(() => getActiveStudent());

  useEffect(() => {
    let active = true;
    const tok = getStoredToken();
    const headers: Record<string, string> = {};
    if (tok) headers.Authorization = `Bearer ${tok}`;
    fetch(`${NSSAP_API_BASE}/api/nssap/me`, { credentials: 'include', headers })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!active || !data) return;
        if (data.authenticated && data.student) {
          saveCurrentSessionUsername(data.student.username);
          setStudent(data.student);
        } else {
          setStoredToken(null);
          saveCurrentSessionUsername(null);
          setStudent(null);
        }
      })
      .catch(() => {
        // Keep local fallback only if server middleware is unreachable
      });
    return () => {
      active = false;
    };
  }, []);

  const login = async (credentials: LoginCredentials) => {
    try {
      const resp = await fetch(`${NSSAP_API_BASE}/api/nssap/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify(credentials),
      });
      const data = await resp.json();
      if (resp.ok && data.success && data.student) {
        if (data.session_token) setStoredToken(String(data.session_token));
        saveCurrentSessionUsername(data.student.username);
        setStudent(data.student);
        return { success: true };
      }
      return { success: false, error: data.detail || data.error || 'Unable to sign in.' };
    } catch {
      return { success: false, error: 'Unable to reach NSSAP authentication service.' };
    }
  };

  const register = async (input: RegisterStudentInput) => {
    try {
      const resp = await fetch(`${NSSAP_API_BASE}/api/nssap/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify(input),
      });
      const data = await resp.json();
      if (resp.ok && data.success && data.student) {
        if (data.session_token) setStoredToken(String(data.session_token));
        saveCurrentSessionUsername(data.student.username);
        setStudent(data.student);
        return { success: true };
      }
      return { success: false, errors: data.errors || {} };
    } catch {
      return {
        success: false,
        errors: { username: 'Unable to reach NSSAP registration service.' },
      };
    }
  };

  const logout = async () => {
    try {
      const tok = getStoredToken();
      const headers: Record<string, string> = {};
      if (tok) headers.Authorization = `Bearer ${tok}`;
      await fetch(`${NSSAP_API_BASE}/api/nssap/logout`, {
        method: 'POST',
        credentials: 'include',
        headers,
      });
    } catch {
      // ignore network error on logout
    }
    setStoredToken(null);
    logoutDemoStudent();
    saveCurrentSessionUsername(null);
    setStudent(null);
  };

  return (
    <AuthContext.Provider value={{ student, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
