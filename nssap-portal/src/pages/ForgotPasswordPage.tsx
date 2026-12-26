import { FormEvent, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '../components/common/Button';
import { FormField } from '../components/forms/FormField';
import { resetDemoPassword, verifyDemoAccountForReset } from '../services/authService';

export function ForgotPasswordPage() {
  const [step, setStep] = useState<'verify' | 'reset' | 'done'>('verify');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});

  const handleVerifyAccount = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrors({});
    const result = verifyDemoAccountForReset(username, email);
    if (!result.valid) {
      setErrors({ general: result.error ?? 'Account verification failed.' });
      return;
    }
    setStep('reset');
  };

  const handleResetPassword = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrors({});
    const result = resetDemoPassword({
      username,
      email,
      newPassword,
      confirmNewPassword,
    });
    if (!result.success) {
      setErrors(result.errors ?? {});
      return;
    }
    setStep('done');
  };

  return (
    <div className="portal-container page-content-wrap">
      <div className="auth-card-wrap">
        <section className="portal-section" aria-labelledby="forgot-heading">
          <div className="portal-section-header">
            <div>
              <h1 id="forgot-heading" className="portal-section-title">
                Forgot Password – Recovery Workflow
              </h1>
              <p className="section-subtitle-text">Simulated local demonstration password reset</p>
            </div>
          </div>

          <div className="portal-section-body">
            <div className="notice-box notice-box-info" role="note">
              <span className="notice-label notice-label-info">Simulated Workflow:</span>
              Verify your registered demo username and email (e.g. <strong>rahul.demo</strong> /{' '}
              <strong>rahul.demo@nssap.example.org</strong>) to reset your session demo password.
            </div>

            {errors.general && (
              <div className="notice-box notice-box-error" role="alert">
                {errors.general}
              </div>
            )}

            {step === 'verify' && (
              <form onSubmit={handleVerifyAccount} noValidate>
                <FormField id="forgotUsername" label="Registered Username" required>
                  <input
                    id="forgotUsername"
                    name="username"
                    type="text"
                    placeholder="e.g. rahul.demo"
                    className="form-control"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    required
                  />
                </FormField>

                <FormField id="forgotEmail" label="Registered Email Address" required>
                  <input
                    id="forgotEmail"
                    name="email"
                    type="email"
                    placeholder="e.g. rahul.demo@nssap.example.org"
                    className="form-control"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                  />
                </FormField>

                <div className="form-actions-row">
                  <Button type="submit" variant="primary">
                    Verify Demo Account
                  </Button>
                  <Link to="/login" className="btn btn-outline">
                    Return to Login
                  </Link>
                </div>
              </form>
            )}

            {step === 'reset' && (
              <form onSubmit={handleResetPassword} noValidate>
                <div className="notice-box notice-box-success" role="status">
                  Account verified for <strong>{username}</strong>. Set a new demonstration
                  password below.
                </div>

                <FormField
                  id="resetNewPassword"
                  label="New Password"
                  required
                  error={errors.newPassword}
                  hint="Min 8 chars with uppercase, lowercase, and a number"
                >
                  <input
                    id="resetNewPassword"
                    name="newPassword"
                    type="password"
                    className={`form-control ${errors.newPassword ? 'form-control-error' : ''}`}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                  />
                </FormField>

                <FormField
                  id="resetConfirmNewPassword"
                  label="Confirm New Password"
                  required
                  error={errors.confirmNewPassword}
                >
                  <input
                    id="resetConfirmNewPassword"
                    name="confirmNewPassword"
                    type="password"
                    className={`form-control ${
                      errors.confirmNewPassword ? 'form-control-error' : ''
                    }`}
                    value={confirmNewPassword}
                    onChange={(e) => setConfirmNewPassword(e.target.value)}
                  />
                </FormField>

                <div className="form-actions-row">
                  <Button type="submit" variant="primary">
                    Reset Password
                  </Button>
                  <Button variant="outline" onClick={() => setStep('verify')}>
                    Back
                  </Button>
                </div>
              </form>
            )}

            {step === 'done' && (
              <div>
                <div className="notice-box notice-box-success" role="status">
                  <span className="notice-label notice-label-success">Password Updated:</span>
                  Your demonstration password for <strong>{username}</strong> has been reset for this
                  browser session.
                </div>
                <Link to="/login" className="btn btn-primary">
                  Return to Login
                </Link>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
