import { FormEvent, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Eye, EyeOff } from 'lucide-react';
import { Button } from '../components/common/Button';
import { FormField } from '../components/forms/FormField';
import { ACADEMIC_YEAR } from '../config/scholarshipSchemes';
import { useAuth } from '../context/AuthContext';

export function LoginPage() {
  const { login, student } = useAuth();
  const navigate = useNavigate();

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrorMessage('');
    const result = await login({ username, password });
    if (!result.success) {
      setErrorMessage(result.error ?? 'Unable to sign in.');
      return;
    }
    navigate('/dashboard');
  };

  return (
    <div className="portal-container page-content-wrap">
      <div className="auth-card-wrap">
        <section className="portal-section" aria-labelledby="login-heading">
          <div className="portal-section-header">
            <div>
              <h1 id="login-heading" className="portal-section-title">
                Student Login
              </h1>
              <p className="section-subtitle-text">
                National Student Scholarship Assistance Portal · AY {ACADEMIC_YEAR}
              </p>
            </div>
          </div>

          <div className="portal-section-body">
            <div className="notice-box notice-box-info" role="note">
              <span className="notice-label notice-label-info">Demonstration Login:</span>
              Simulated local authentication only. Sample account: Username{' '}
              <strong>rahul.demo</strong> · Password <strong>Demo@1234</strong>.
            </div>

            {student && (
              <div className="notice-box notice-box-success" role="status">
                Signed in as <strong>{student.fullName}</strong>.{' '}
                <Link to="/dashboard">Open Student Dashboard</Link>
              </div>
            )}

            {errorMessage && (
              <div className="notice-box notice-box-error" role="alert">
                <span className="notice-label notice-label-error">Login Error:</span>
                {errorMessage}
              </div>
            )}

            <form onSubmit={handleSubmit} noValidate>
              <FormField id="loginUsername" label="Username" required>
                <input
                  id="loginUsername"
                  name="username"
                  type="text"
                  autoComplete="username"
                  placeholder="Enter your demo username"
                  className="form-control"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                />
              </FormField>

              <FormField id="loginPassword" label="Password" required>
                <div className="password-input-wrap">
                  <input
                    id="loginPassword"
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    placeholder="Enter your demo password"
                    className="form-control password-input-field"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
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

              <div className="auth-helper-row">
                <Link to="/forgot-password" className="inline-action-link">
                  Forgot Password?
                </Link>
              </div>

              <div className="auth-submit-stack">
                <Button type="submit" variant="primary" className="btn-full">
                  Login
                </Button>
                <div className="auth-switch-prompt">
                  New to NSSAP?{' '}
                  <Link to="/register" className="inline-action-link">
                    Register New Account
                  </Link>
                </div>
              </div>
            </form>

            <p className="auth-disclaimer-note">
              Demonstration Portal – Not an Official Government Website. Do not use real government
              portal credentials.
            </p>
          </div>
        </section>
      </div>
    </div>
  );
}
