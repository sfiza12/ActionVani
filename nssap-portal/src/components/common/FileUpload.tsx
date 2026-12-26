import { ChangeEvent, useRef, useState } from 'react';
import { CheckCircle2, FileText, Trash2, Upload } from 'lucide-react';
import { DocumentKey, UploadedDocumentMeta } from '../../types/application';

interface FileUploadProps {
  id: string;
  documentKey: DocumentKey;
  label: string;
  accept: string;
  acceptedDescription: string;
  maxSizeKb: number;
  required?: boolean;
  conditionalNote?: string;
  value?: UploadedDocumentMeta;
  error?: string;
  onChange: (meta: UploadedDocumentMeta | null) => void;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const kb = bytes / 1024;
  if (kb < 1024) {
    return `${kb.toFixed(1)} KB`;
  }
  return `${(kb / 1024).toFixed(2)} MB`;
}

export function FileUpload({
  id,
  documentKey,
  label,
  accept,
  acceptedDescription,
  maxSizeKb,
  required = false,
  conditionalNote,
  value,
  error,
  onChange,
}: FileUploadProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [localError, setLocalError] = useState<string>('');
  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [isSimulating, setIsSimulating] = useState<boolean>(false);

  const allowedExtensions = accept
    .split(',')
    .map((ext) => ext.trim().toLowerCase())
    .filter(Boolean);

  const handleFileSelected = (event: ChangeEvent<HTMLInputElement>) => {
    setLocalError('');
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }

    const lowerName = file.name.toLowerCase();
    const validExt = allowedExtensions.some((ext) => lowerName.endsWith(ext));
    if (!validExt) {
      setLocalError(`Unsupported file format. Allowed: ${acceptedDescription}.`);
      event.target.value = '';
      return;
    }

    const sizeKb = file.size / 1024;
    if (sizeKb > maxSizeKb) {
      setLocalError(
        `File exceeds maximum allowed size (${maxSizeKb >= 1024 ? `${maxSizeKb / 1024} MB` : `${maxSizeKb} KB`}).`
      );
      event.target.value = '';
      return;
    }

    // Local simulated upload progress (no external server upload)
    setIsSimulating(true);
    setUploadProgress(35);
    window.setTimeout(() => {
      setUploadProgress(75);
    }, 150);
    window.setTimeout(() => {
      setUploadProgress(100);
      setIsSimulating(false);
      onChange({
        documentKey,
        fileName: file.name,
        fileSizeBytes: file.size,
        fileType: file.type || 'application/octet-stream',
        uploadedAt: new Date().toISOString(),
      });
    }, 340);
  };

  const handleRemove = () => {
    setLocalError('');
    setUploadProgress(0);
    if (inputRef.current) {
      inputRef.current.value = '';
    }
    onChange(null);
  };

  const displayError = localError || error;

  return (
    <div className={`file-upload-row ${displayError ? 'file-upload-row-error' : ''}`}>
      <div className="file-upload-info">
        <label htmlFor={id} className="file-upload-label">
          <span>{label}</span>
          {required ? (
            <span className="form-required" aria-label="required">
              *
            </span>
          ) : (
            <span className="file-upload-optional"> (Optional)</span>
          )}
        </label>
        <div className="file-upload-meta">
          <span>Allowed: {acceptedDescription}</span>
          {conditionalNote && <span> · {conditionalNote}</span>}
        </div>

        {isSimulating && (
          <div className="file-progress-wrap" role="status" aria-live="polite">
            <span className="file-progress-text">Attaching locally ({uploadProgress}%)...</span>
            <div className="file-progress-track">
              <div className="file-progress-fill" style={{ width: `${uploadProgress}%` }} />
            </div>
          </div>
        )}

        {!isSimulating && value && (
          <div className="file-attached-summary">
            <CheckCircle2 size={15} className="file-status-ok" aria-hidden="true" />
            <FileText size={14} aria-hidden="true" />
            <span className="file-attached-name">{value.fileName}</span>
            <span className="file-attached-size tabular-nums">
              ({formatFileSize(value.fileSizeBytes)})
            </span>
          </div>
        )}

        {displayError && (
          <p className="field-error-text" role="alert">
            {displayError}
          </p>
        )}
      </div>

      <div className="file-upload-actions">
        <input
          ref={inputRef}
          id={id}
          name={documentKey}
          type="file"
          accept={accept}
          className="sr-only"
          onChange={handleFileSelected}
        />
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => inputRef.current?.click()}
        >
          <Upload size={14} aria-hidden="true" />
          <span>{value ? 'Replace' : 'Choose File'}</span>
        </button>

        {value && (
          <button
            type="button"
            className="btn btn-outline btn-sm"
            aria-label={`Remove ${label}`}
            onClick={handleRemove}
          >
            <Trash2 size={14} aria-hidden="true" />
            <span>Remove</span>
          </button>
        )}
      </div>
    </div>
  );
}
