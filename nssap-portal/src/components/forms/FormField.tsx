import { ReactNode } from 'react';

interface FormFieldProps {
  id: string;
  label: string;
  required?: boolean;
  error?: string;
  hint?: string;
  highlighted?: boolean;
  children: ReactNode;
}

export function FormField({
  id,
  label,
  required = false,
  error,
  hint,
  highlighted = false,
  children,
}: FormFieldProps) {
  return (
    <div className={`form-group ${highlighted ? 'form-group-assistant-highlight' : ''}`}>
      <label htmlFor={id} className="form-label">
        {label}
        {required && (
          <span className="form-required" aria-hidden="true">
            *
          </span>
        )}
      </label>
      {children}
      {hint && !error && <span className="form-hint">{hint}</span>}
      {error && (
        <span id={`${id}-error`} className="field-error-text" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
