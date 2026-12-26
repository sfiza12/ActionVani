import { FileUpload } from '../../components/common/FileUpload';
import { FormSection } from '../../components/forms/FormSection';
import { useApplication } from '../../context/ApplicationContext';
import { getDocumentSpecs } from '../../services/applicationService';
import { ValidationErrors } from '../../types/application';

interface DocumentUploadProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function DocumentUpload({
  errors,
  draftFeedback,
  onClearError,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
}: DocumentUploadProps) {
  const { formData, setDocumentFile } = useApplication();
  const specs = getDocumentSpecs(formData);
  const uploadedCount = specs.filter((s) => Boolean(formData.documents[s.key])).length;

  return (
    <FormSection
      title="Section I: Document Upload"
      subtitle="Attach sample PDF, JPG, or PNG files locally in your browser. No files are uploaded to any external server."
      stepIndicator={`Section 9 of 9 · ${uploadedCount}/${specs.length} attached`}
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
      continueLabel="Save and Preview Application"
    >
      <div className="notice-box notice-box-info" role="note">
        <span className="notice-label notice-label-info">Local Browser Simulation:</span>
        Files selected here are validated for extension and file size directly in your browser and
        are never transmitted to an external server. Please use sample placeholder files rather than
        sensitive personal records.
      </div>

      <div className="document-upload-list">
        {specs.map((spec) => (
          <FileUpload
            key={spec.key}
            id={`doc_upload_${spec.key}`}
            documentKey={spec.key}
            label={spec.label}
            accept={spec.accept}
            acceptedDescription={spec.acceptedDescription}
            maxSizeKb={spec.maxSizeKb}
            required={spec.required}
            conditionalNote={spec.conditionalNote}
            value={formData.documents[spec.key]}
            error={errors[`doc_${spec.key}`]}
            onChange={(meta) => {
              setDocumentFile(spec.key, meta);
              onClearError(`doc_${spec.key}`);
            }}
          />
        ))}
      </div>
    </FormSection>
  );
}
