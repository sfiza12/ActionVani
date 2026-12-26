import { useState } from 'react';
import { CheckCircle2, RefreshCw } from 'lucide-react';
import { Button } from '../../components/common/Button';
import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import { getSchemeById } from '../../config/scholarshipSchemes';
import { useApplication } from '../../context/ApplicationContext';
import { getDocumentSpecs, maskAccountNumber } from '../../services/applicationService';

interface CaptchaPageProps {
  onPrevious: () => void;
  onConfirmSubmit: () => void;
}

const CAPTCHA_CHARS = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';

function generateChallenge(): string {
  let result = '';
  for (let i = 0; i < 6; i += 1) {
    result += CAPTCHA_CHARS[Math.floor(Math.random() * CAPTCHA_CHARS.length)];
  }
  return result;
}

export function CaptchaPage({ onPrevious, onConfirmSubmit }: CaptchaPageProps) {
  const { formData, updateSection } = useApplication();
  const [challenge, setChallenge] = useState<string>(() => generateChallenge());
  const [answer, setAnswer] = useState<string>('');
  const [verified, setVerified] = useState<boolean>(false);
  const [captchaMessage, setCaptchaMessage] = useState<string>('');
  const [submitError, setSubmitError] = useState<string>('');

  const scheme = getSchemeById(formData.scholarship.schemeId);
  const uploadedCount = getDocumentSpecs(formData).filter((s) =>
    Boolean(formData.documents[s.key])
  ).length;

  const handleRefresh = () => {
    setChallenge(generateChallenge());
    setAnswer('');
    setVerified(false);
    setCaptchaMessage('');
  };

  const handleVerify = () => {
    if (!answer.trim()) {
      setVerified(false);
      setCaptchaMessage('Enter the characters displayed in the demonstration challenge box.');
      return;
    }
    if (answer.trim().toUpperCase() === challenge) {
      setVerified(true);
      setCaptchaMessage('Demonstration CAPTCHA verified successfully.');
      setSubmitError('');
    } else {
      setVerified(false);
      setCaptchaMessage('Entered text does not match the challenge. Try again or refresh.');
    }
  };

  const handleFinalSubmit = () => {
    if (!verified) {
      setSubmitError('Complete and verify the demonstration CAPTCHA challenge first.');
      return;
    }
    if (!formData.declarationAccepted) {
      setSubmitError('You must check the Applicant Declaration box before confirming submission.');
      return;
    }
    setSubmitError('');
    onConfirmSubmit();
  };

  return (
    <FormSection
      title="CAPTCHA Verification & Final Submission"
      subtitle="Verify the local demonstration CAPTCHA, accept the declaration, and explicitly confirm submission."
      stepIndicator="Final Step"
      onPrevious={onPrevious}
    >
      <div className="notice-box notice-box-warning" role="note">
        <span className="notice-label notice-label-warning">Demonstration CAPTCHA Notice:</span>
        This is a local browser-based demonstration CAPTCHA, not a real government verification
        system. Your application is submitted only after you click{' '}
        <strong>Confirm Submission</strong>.
      </div>

      {/* Simulated CAPTCHA Box */}
      <fieldset className="form-fieldset">
        <legend className="form-legend">Simulated Security Verification (CAPTCHA)</legend>

        <div className="captcha-row">
          <div className="captcha-display" aria-label={`Demonstration challenge code: ${challenge.split('').join(' ')}`}>
            {challenge}
          </div>
          <Button variant="outline" size="sm" onClick={handleRefresh}>
            <RefreshCw size={15} aria-hidden="true" />
            <span>Refresh Challenge</span>
          </Button>
        </div>

        <div className="captcha-input-row">
          <FormField id="captchaAnswerInput" label="Enter Challenge Code" required>
            <input
              id="captchaAnswerInput"
              name="captchaAnswer"
              type="text"
              autoComplete="off"
              maxLength={8}
              placeholder="Type the 6 characters above"
              className="form-control tabular-nums"
              value={answer}
              onChange={(e) => {
                setAnswer(e.target.value.toUpperCase());
                if (verified) {
                  setVerified(false);
                }
              }}
            />
          </FormField>

          <div className="captcha-verify-wrap">
            <Button variant="secondary" onClick={handleVerify}>
              Verify
            </Button>
          </div>
        </div>

        {captchaMessage && (
          <div
            className={`notice-box ${verified ? 'notice-box-success' : 'notice-box-error'} mb-0`}
            role="status"
          >
            {verified && <CheckCircle2 size={15} className="inline-icon" aria-hidden="true" />}{' '}
            {captchaMessage}
          </div>
        )}
      </fieldset>

      {/* Final Application Summary */}
      <fieldset className="form-fieldset">
        <legend className="form-legend">Final Application Summary</legend>
        <div className="table-responsive">
          <table className="portal-table preview-table">
            <tbody>
              <tr>
                <th scope="row">Applicant Name</th>
                <td>{formData.personal.studentName || 'Demo Applicant'}</td>
              </tr>
              <tr>
                <th scope="row">Selected Scholarship Scheme</th>
                <td>{scheme ? scheme.name : 'Merit-Based Student Scholarship'}</td>
              </tr>
              <tr>
                <th scope="row">Academic Year</th>
                <td className="tabular-nums">{formData.scholarship.academicYear}</td>
              </tr>
              <tr>
                <th scope="row">Current Institution</th>
                <td>{formData.currentEducation.institutionName || 'Not Specified'}</td>
              </tr>
              <tr>
                <th scope="row">Masked Bank Account</th>
                <td className="tabular-nums">{maskAccountNumber(formData.bank.accountNumber)}</td>
              </tr>
              <tr>
                <th scope="row">Attached Documents</th>
                <td className="tabular-nums">{uploadedCount} file(s) attached locally</td>
              </tr>
            </tbody>
          </table>
        </div>
      </fieldset>

      {/* Applicant Declaration */}
      <fieldset className="form-fieldset">
        <legend className="form-legend">Applicant Declaration</legend>
        <p className="declaration-text">
          I hereby declare that all details entered in this scholarship application are true to the
          best of my knowledge for demonstration purposes, and I acknowledge that this submission is
          simulated locally in the National Student Scholarship Assistance Portal (NSSAP)
          demonstration website and is not an official government scholarship filing.
        </p>

        <label className="checkbox-row" htmlFor="finalDeclarationCheckbox">
          <input
            id="finalDeclarationCheckbox"
            name="declarationAccepted"
            type="checkbox"
            checked={formData.declarationAccepted}
            onChange={(e) => {
              updateSection('declarationAccepted', e.target.checked);
              if (e.target.checked) {
                setSubmitError('');
              }
            }}
          />
          <span>
            I agree to the Applicant Declaration above and confirm my demonstration submission.{' '}
            <span className="form-required">*</span>
          </span>
        </label>
      </fieldset>

      {submitError && (
        <div className="notice-box notice-box-error" role="alert">
          <span className="notice-label notice-label-error">Cannot Submit:</span>
          {submitError}
        </div>
      )}

      <div className="final-submit-bar">
        <Button
          variant="primary"
          onClick={handleFinalSubmit}
          disabled={!verified || !formData.declarationAccepted}
        >
          Confirm Submission
        </Button>
      </div>
    </FormSection>
  );
}
