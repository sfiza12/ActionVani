import { ReactNode } from 'react';
import { ArrowLeft, ArrowRight, Save } from 'lucide-react';
import { Button } from '../common/Button';

interface FormSectionProps {
  title: string;
  subtitle?: string;
  stepIndicator?: string;
  errorSummaryCount?: number;
  draftFeedback?: string;
  onPrevious?: () => void;
  onSaveDraft?: () => void;
  onSaveAndContinue?: () => void;
  continueLabel?: string;
  children: ReactNode;
}

export function FormSection({
  title,
  subtitle,
  stepIndicator,
  errorSummaryCount = 0,
  draftFeedback,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
  continueLabel = 'Save and Continue',
  children,
}: FormSectionProps) {
  return (
    <section className="portal-section" aria-labelledby="active-form-section-title">
      <div className="portal-section-header">
        <div>
          <h1 id="active-form-section-title" className="portal-section-title">
            {title}
          </h1>
          {subtitle && <p className="section-subtitle-text">{subtitle}</p>}
        </div>
        {stepIndicator && <span className="portal-section-meta tabular-nums">{stepIndicator}</span>}
      </div>

      <div className="portal-section-body">
        <p className="mandatory-legend">
          Fields marked with <span className="form-required">*</span> are mandatory.
        </p>

        {errorSummaryCount > 0 && (
          <div className="notice-box notice-box-error" role="alert">
            <span className="notice-label notice-label-error">Validation Required:</span>
            Please correct the {errorSummaryCount} highlighted{' '}
            {errorSummaryCount === 1 ? 'field' : 'fields'} below before continuing.
          </div>
        )}

        {draftFeedback && (
          <div className="notice-box notice-box-success" role="status">
            <span className="notice-label notice-label-success">Draft Saved:</span>
            {draftFeedback}
          </div>
        )}

        {children}

        <div className="form-section-footer">
          <div className="form-section-footer-left">
            {onPrevious && (
              <Button variant="outline" onClick={onPrevious}>
                <ArrowLeft size={16} aria-hidden="true" />
                <span>Previous</span>
              </Button>
            )}
            {onSaveDraft && (
              <Button variant="secondary" onClick={onSaveDraft}>
                <Save size={16} aria-hidden="true" />
                <span>Save as Draft</span>
              </Button>
            )}
          </div>

          {onSaveAndContinue && (
            <Button variant="primary" onClick={onSaveAndContinue}>
              <span>{continueLabel}</span>
              <ArrowRight size={16} aria-hidden="true" />
            </Button>
          )}
        </div>
      </div>
    </section>
  );
}
