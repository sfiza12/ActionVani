import { FormEvent, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Eye, EyeOff } from 'lucide-react';
import { Button } from '../components/common/Button';
import { FormField } from '../components/forms/FormField';
import { ACADEMIC_YEAR } from '../config/scholarshipSchemes';
import { useAuth } from '../context/AuthContext';

export function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();

  const [fullName, setFullName] = useState('');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [mobile, setMobile] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});

  const clearFieldError = (field: string) => {
    if (errors[field]) {
      setErrors((prev) => {
        const next = { ...prev };
        delete next[field];
        return next;
      });
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const result = await register({
      fullName,
      username,
      email,
      mobile,
      password,
      confirmPassword,
      acceptedTerms,
    });

    if (!result.success) {
      setErrors(result.errors ?? {});
      return;
    }

    navigate('/dashboard');
  };

  return (
    <div className="portal-container page-content-wrap">
      <div className="auth-card-wrap auth-card-wrap-wide">
        <section className="portal-section" aria-labelledby="register-heading">
          <div className="portal-section-header">
            <div>
              <h1 id="register-heading" className="portal-section-title">
                Student Account Registration
              </h1>
              <p className="section-subtitle-text">
                Create a demonstration student account for Academic Year {ACADEMIC_YEAR}
              </p>
            </div>
          </div>

          <div className="portal-section-body">
            <div className="notice-box notice-box-warning" role="note">
              <span className="notice-label notice-label-warning">Demonstration Notice:</span>
              Use fictional demonstration information only. Do not enter Aadhaar numbers, real
              passwords, or sensitive personal data. No OTP is required.
            </div>

            <form onSubmit={handleSubmit} noValidate>
              <div className="form-grid-2">
                <FormField
                  id="regFullName"
                  label="Full Name"
                  required
                  error={errors.fullName}
                >
                  <input
                    id="regFullName"
                    name="fullName"
                    type="text"
                    placeholder="e.g. Priya Nair (Demo)"
                    className={`form-control ${errors.fullName ? 'form-control-error' : ''}`}
                    value={fullName}
                    onChange={(e) => {
                      setFullName(e.target.value);
                      clearFieldError('fullName');
                    }}
                    aria-invalid={Boolean(errors.fullName)}
                  />
                </FormField>

                <FormField
                  id="regUsername"
                  label="Username"
                  required
                  error={errors.username}
                  hint="4–24 characters (letters, digits, ., _, -)"
                >
                  <input
                    id="regUsername"
                    name="username"
                    type="text"
                    autoComplete="username"
                    placeholder="e.g. priya.demo"
                    className={`form-control ${errors.username ? 'form-control-error' : ''}`}
                    value={username}
                    onChange={(e) => {
                      setUsername(e.target.value);
                      clearFieldError('username');
                    }}
                    aria-invalid={Boolean(errors.username)}
                  />
                </FormField>
              </div>

              <div className="form-grid-2">
                <FormField
                  id="regEmail"
                  label="Email Address"
                  required
                  error={errors.email}
                >
                  <input
                    id="regEmail"
                    name="email"
                    type="email"
                    autoComplete="email"
                    placeholder="student.demo@example.org"
                    className={`form-control ${errors.email ? 'form-control-error' : ''}`}
                    value={email}
                    onChange={(e) => {
                      setEmail(e.target.value);
                      clearFieldError('email');
                    }}
                    aria-invalid={Boolean(errors.email)}
                  />
                </FormField>

                <FormField
                  id="regMobile"
                  label="Mobile Number"
                  required
                  error={errors.mobile}
                  hint="10-digit Indian mobile format (demo)"
                >
                  <input
                    id="regMobile"
                    name="mobile"
                    type="tel"
                    inputMode="numeric"
                    maxLength={10}
                    placeholder="9876543210"
                    className={`form-control ${errors.mobile ? 'form-control-error' : ''}`}
                    value={mobile}
                    onChange={(e) => {
                      setMobile(e.target.value.replace(/\D/g, ''));
                      clearFieldError('mobile');
                    }}
                    aria-invalid={Boolean(errors.mobile)}
                  />
                </FormField>
              </div>

              <div className="form-grid-2">
                <FormField
                  id="regPassword"
                  label="Create Password"
                  required
                  error={errors.password}
                  hint="Min 8 chars with uppercase, lowercase, and a number"
                >
                  <div className="password-input-wrap">
                    <input
                      id="regPassword"
                      name="password"
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="new-password"
                      placeholder="Create demo password"
                      className={`form-control password-input-field ${
                        errors.password ? 'form-control-error' : ''
                      }`}
                      value={password}
                      onChange={(e) => {
                        setPassword(e.target.value);
                        clearFieldError('password');
                      }}
                      aria-invalid={Boolean(errors.password)}
                    />
                    <button
                      type="button"
                      className="password-toggle-btn"
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      onClick={() => setShowPassword((prev) => !prev)}
                    >
                      {showPassword ? (
                        <EyeOff size={18} aria-hidden="true" />
                      ) : (
                        <Eye size={18} aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </FormField>

                <FormField
                  id="regConfirmPassword"
                  label="Confirm Password"
                  required
                  error={errors.confirmPassword}
                >
                  <input
                    id="regConfirmPassword"
                    name="confirmPassword"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    placeholder="Re-enter demo password"
                    className={`form-control ${
                      errors.confirmPassword ? 'form-control-error' : ''
                    }`}
                    value={confirmPassword}
                    onChange={(e) => {
                      setConfirmPassword(e.target.value);
                      clearFieldError('confirmPassword');
                    }}
                    aria-invalid={Boolean(errors.confirmPassword)}
                  />
                </FormField>
              </div>

              <div className="form-group">
                <label className="checkbox-row" htmlFor="regAcceptedTerms">
                  <input
                    id="regAcceptedTerms"
                    name="acceptedTerms"
                    type="checkbox"
                    checked={acceptedTerms}
                    onChange={(e) => {
                      setAcceptedTerms(e.target.checked);
                      clearFieldError('acceptedTerms');
                    }}
                  />
                  <span>
                    I understand this is a standalone demonstration portal (not an official
                    government website) and accept the demonstration Terms and Conditions.{' '}
                    <span className="form-required">*</span>
                  </span>
                </label>
                {errors.acceptedTerms && (
                  <span className="field-error-text" role="alert">
                    {errors.acceptedTerms}
                  </span>
                )}
              </div>

              <div className="form-actions-row">
                <Button type="submit" variant="primary">
                  Register
                </Button>
                <span className="auth-switch-prompt">
                  Already have an account?{' '}
                  <Link to="/login" className="inline-action-link">
                    Login
                  </Link>
                </span>
              </div>
            </form>
          </div>
        </section>
      </div>
    </div>
  );
}
