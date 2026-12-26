import { FileUpload } from '../../components/common/FileUpload';
import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import { useApplication } from '../../context/ApplicationContext';
import { ValidationErrors } from '../../types/application';

interface BankDetailsProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function BankDetails({
  errors,
  draftFeedback,
  onClearError,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
}: BankDetailsProps) {
  const { formData, updateSection, setDocumentFile, highlightedFieldId } = useApplication();
  const data = formData.bank;

  const setField = <K extends keyof typeof data>(key: K, value: (typeof data)[K], errorKey: string) => {
    updateSection('bank', (prev) => ({ ...prev, [key]: value }));
    onClearError(errorKey);
  };

  return (
    <FormSection
      title="Section H: Bank Account Details"
      subtitle="Enter fictional demonstration bank account details for direct benefit workflow preview."
      stepIndicator="Section 8 of 9"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
    >
      <div className="notice-box notice-box-warning" role="note">
        <span className="notice-label notice-label-warning">Security &amp; Demo Rule:</span>
        Use <strong>fictional demonstration bank details only</strong> (for example Account Number{' '}
        <code>123456789012</code> and IFSC <code>DEMO0001234</code>). Never enter real banking
        information. Bank account details are kept strictly in browser memory for this session and
        are <strong>never saved in LocalStorage</strong>.
      </div>

      <div className="form-grid-2">
        <FormField
          id="bankAccountHolderName"
          label="Account Holder Name"
          required
          error={errors.bankAccountHolderName}
          highlighted={highlightedFieldId === 'bankAccountHolderName'}
        >
          <input
            id="bankAccountHolderName"
            name="bankAccountHolderName"
            type="text"
            placeholder="As printed on bank passbook"
            className={`form-control ${errors.bankAccountHolderName ? 'form-control-error' : ''}`}
            value={data.accountHolderName}
            onChange={(e) => setField('accountHolderName', e.target.value, 'bankAccountHolderName')}
          />
        </FormField>

        <FormField
          id="bankName"
          label="Bank Name"
          required
          error={errors.bankName}
          highlighted={highlightedFieldId === 'bankName'}
        >
          <input
            id="bankName"
            name="bankName"
            type="text"
            placeholder="e.g. Demo National Bank"
            className={`form-control ${errors.bankName ? 'form-control-error' : ''}`}
            value={data.bankName}
            onChange={(e) => setField('bankName', e.target.value, 'bankName')}
          />
        </FormField>
      </div>

      <div className="form-grid-2">
        <FormField id="branchName" label="Branch Name" required error={errors.branchName}>
          <input
            id="branchName"
            name="branchName"
            type="text"
            placeholder="e.g. Vidya Nagar Branch (Demo)"
            className={`form-control ${errors.branchName ? 'form-control-error' : ''}`}
            value={data.branchName}
            onChange={(e) => setField('branchName', e.target.value, 'branchName')}
          />
        </FormField>

        <FormField
          id="bankIfscCode"
          label="IFSC Code"
          required
          error={errors.bankIfscCode}
          highlighted={highlightedFieldId === 'bankIfscCode'}
          hint="11-character format: 4 letters, 0, then 6 alphanumeric (e.g. DEMO0001234)"
        >
          <input
            id="bankIfscCode"
            name="bankIfscCode"
            type="text"
            maxLength={11}
            placeholder="DEMO0001234"
            className={`form-control tabular-nums ${
              errors.bankIfscCode ? 'form-control-error' : ''
            }`}
            value={data.ifscCode}
            onChange={(e) => setField('ifscCode', e.target.value.toUpperCase(), 'bankIfscCode')}
          />
        </FormField>
      </div>

      <div className="form-grid-3">
        <FormField
          id="bankAccountNumber"
          label="Account Number (Fictional Demo)"
          required
          error={errors.bankAccountNumber}
        >
          <input
            id="bankAccountNumber"
            name="bankAccountNumber"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            maxLength={18}
            placeholder="9 to 18 digits (demo)"
            className={`form-control tabular-nums ${
              errors.bankAccountNumber ? 'form-control-error' : ''
            }`}
            value={data.accountNumber}
            onChange={(e) =>
              setField('accountNumber', e.target.value.replace(/\D/g, ''), 'bankAccountNumber')
            }
          />
        </FormField>

        <FormField
          id="bankConfirmAccountNumber"
          label="Confirm Account Number"
          required
          error={errors.bankConfirmAccountNumber}
        >
          <input
            id="bankConfirmAccountNumber"
            name="bankConfirmAccountNumber"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            maxLength={18}
            placeholder="Re-enter demo account number"
            className={`form-control tabular-nums ${
              errors.bankConfirmAccountNumber ? 'form-control-error' : ''
            }`}
            value={data.confirmAccountNumber}
            onChange={(e) =>
              setField(
                'confirmAccountNumber',
                e.target.value.replace(/\D/g, ''),
                'bankConfirmAccountNumber'
              )
            }
          />
        </FormField>

        <FormField
          id="bankAccountType"
          label="Account Type"
          required
          error={errors.bankAccountType}
        >
          <select
            id="bankAccountType"
            name="bankAccountType"
            className={`form-control ${errors.bankAccountType ? 'form-control-error' : ''}`}
            value={data.accountType}
            onChange={(e) =>
              setField('accountType', e.target.value as 'Savings' | 'Other', 'bankAccountType')
            }
          >
            <option value="Savings">Savings</option>
            <option value="Other">Other</option>
          </select>
        </FormField>
      </div>

      <FormField
        id="bankBranchAddress"
        label="Bank Branch Address"
        required
        error={errors.bankBranchAddress}
      >
        <input
          id="bankBranchAddress"
          name="bankBranchAddress"
          type="text"
          placeholder="Complete branch address (fictional demo)"
          className={`form-control ${errors.bankBranchAddress ? 'form-control-error' : ''}`}
          value={data.branchAddress}
          onChange={(e) => setField('branchAddress', e.target.value, 'bankBranchAddress')}
        />
      </FormField>

      <div className="mt-sm">
        <FileUpload
          id="bankPassbookInlineUpload"
          documentKey="bankPassbook"
          label="Bank Passbook Upload (First Page)"
          accept=".pdf,.jpg,.jpeg,.png"
          acceptedDescription="PDF, JPG, or PNG, max 2 MB"
          maxSizeKb={2048}
          required
          value={formData.documents.bankPassbook}
          error={errors.bankPassbook}
          onChange={(meta) => {
            setDocumentFile('bankPassbook', meta);
            onClearError('bankPassbook');
          }}
        />
      </div>
    </FormSection>
  );
}
