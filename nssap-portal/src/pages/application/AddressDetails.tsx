import { FormField } from '../../components/forms/FormField';
import { FormSection } from '../../components/forms/FormSection';
import { INDIAN_STATES_AND_UTS } from '../../config/scholarshipSchemes';
import { useApplication } from '../../context/ApplicationContext';
import { AddressBlockData, ValidationErrors } from '../../types/application';

interface AddressDetailsProps {
  errors: ValidationErrors;
  draftFeedback: string;
  onClearError: (field: string) => void;
  onPrevious: () => void;
  onSaveDraft: () => void;
  onSaveAndContinue: () => void;
}

export function AddressDetails({
  errors,
  draftFeedback,
  onClearError,
  onPrevious,
  onSaveDraft,
  onSaveAndContinue,
}: AddressDetailsProps) {
  const { formData, updateSection, highlightedFieldId } = useApplication();
  const data = formData.address;

  const updateCommField = (key: keyof AddressBlockData, value: string, errorKey: string) => {
    updateSection('address', (prev) => {
      const nextComm = { ...prev.communication, [key]: value };
      return {
        ...prev,
        communication: nextComm,
        permanent: prev.sameAsCommunication
          ? {
              houseNumber: nextComm.houseNumber,
              street: nextComm.street,
              villageCity: nextComm.villageCity,
              district: nextComm.district,
              state: nextComm.state,
              pinCode: nextComm.pinCode,
            }
          : prev.permanent,
      };
    });
    onClearError(errorKey);
  };

  const updatePermField = (key: keyof AddressBlockData, value: string, errorKey: string) => {
    updateSection('address', (prev) => ({
      ...prev,
      permanent: { ...prev.permanent, [key]: value },
    }));
    onClearError(errorKey);
  };

  const handleToggleSameAddress = (checked: boolean) => {
    updateSection('address', (prev) => ({
      ...prev,
      sameAsCommunication: checked,
      permanent: checked
        ? {
            houseNumber: prev.communication.houseNumber,
            street: prev.communication.street,
            villageCity: prev.communication.villageCity,
            district: prev.communication.district,
            state: prev.communication.state,
            pinCode: prev.communication.pinCode,
          }
        : prev.permanent,
    }));
    if (checked) {
      ['permHouseNumber', 'permStreet', 'permVillageCity', 'permDistrict', 'permState', 'permPinCode'].forEach(
        onClearError
      );
    }
  };

  return (
    <FormSection
      title="Section B: Address and Contact Information"
      subtitle="Provide complete communication address, contact numbers, and permanent residential address."
      stepIndicator="Section 2 of 9"
      errorSummaryCount={Object.keys(errors).length}
      draftFeedback={draftFeedback}
      onPrevious={onPrevious}
      onSaveDraft={onSaveDraft}
      onSaveAndContinue={onSaveAndContinue}
    >
      {/* Communication Address */}
      <fieldset className="form-fieldset">
        <legend className="form-legend">Communication Address</legend>

        <div className="form-grid-2">
          <FormField
            id="commHouseNumber"
            label="House Number / Door Number"
            required
            error={errors.commHouseNumber}
            highlighted={highlightedFieldId === 'commHouseNumber'}
          >
            <input
              id="commHouseNumber"
              name="commHouseNumber"
              type="text"
              placeholder="e.g. No. 14, 2nd Floor"
              className={`form-control ${errors.commHouseNumber ? 'form-control-error' : ''}`}
              value={data.communication.houseNumber}
              onChange={(e) => updateCommField('houseNumber', e.target.value, 'commHouseNumber')}
            />
          </FormField>

          <FormField
            id="commStreet"
            label="Street / Locality"
            required
            error={errors.commStreet}
            highlighted={highlightedFieldId === 'commStreet'}
          >
            <input
              id="commStreet"
              name="commStreet"
              type="text"
              placeholder="e.g. Vidya Nagar Main Road"
              className={`form-control ${errors.commStreet ? 'form-control-error' : ''}`}
              value={data.communication.street}
              onChange={(e) => updateCommField('street', e.target.value, 'commStreet')}
            />
          </FormField>
        </div>

        <div className="form-grid-2">
          <FormField
            id="commVillageCity"
            label="Village / Town / City"
            required
            error={errors.commVillageCity}
            highlighted={highlightedFieldId === 'commVillageCity'}
          >
            <input
              id="commVillageCity"
              name="commVillageCity"
              type="text"
              className={`form-control ${errors.commVillageCity ? 'form-control-error' : ''}`}
              value={data.communication.villageCity}
              onChange={(e) => updateCommField('villageCity', e.target.value, 'commVillageCity')}
            />
          </FormField>

          <FormField id="commTaluk" label="Taluk / Tehsil" required error={errors.commTaluk}>
            <input
              id="commTaluk"
              name="commTaluk"
              type="text"
              className={`form-control ${errors.commTaluk ? 'form-control-error' : ''}`}
              value={data.communication.talukTehsil ?? ''}
              onChange={(e) => updateCommField('talukTehsil', e.target.value, 'commTaluk')}
            />
          </FormField>
        </div>

        <div className="form-grid-3">
          <FormField
            id="commDistrict"
            label="District"
            required
            error={errors.commDistrict}
            highlighted={highlightedFieldId === 'commDistrict'}
          >
            <input
              id="commDistrict"
              name="commDistrict"
              type="text"
              className={`form-control ${errors.commDistrict ? 'form-control-error' : ''}`}
              value={data.communication.district}
              onChange={(e) => updateCommField('district', e.target.value, 'commDistrict')}
            />
          </FormField>

          <FormField
            id="commState"
            label="State / UT"
            required
            error={errors.commState}
            highlighted={highlightedFieldId === 'commState'}
          >
            <select
              id="commState"
              name="commState"
              className={`form-control ${errors.commState ? 'form-control-error' : ''}`}
              value={data.communication.state}
              onChange={(e) => updateCommField('state', e.target.value, 'commState')}
            >
              <option value="">-- Select State / UT --</option>
              {INDIAN_STATES_AND_UTS.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </FormField>

          <FormField
            id="commPinCode"
            label="PIN Code"
            required
            error={errors.commPinCode}
            highlighted={highlightedFieldId === 'commPinCode'}
          >
            <input
              id="commPinCode"
              name="commPinCode"
              type="text"
              inputMode="numeric"
              maxLength={6}
              placeholder="6-digit PIN"
              className={`form-control ${errors.commPinCode ? 'form-control-error' : ''}`}
              value={data.communication.pinCode}
              onChange={(e) =>
                updateCommField('pinCode', e.target.value.replace(/\D/g, ''), 'commPinCode')
              }
            />
          </FormField>
        </div>
      </fieldset>

      {/* Contact Details */}
      <fieldset className="form-fieldset">
        <legend className="form-legend">Contact Details</legend>
        <div className="form-grid-3">
          <FormField
            id="contactMobile"
            label="Mobile Number"
            required
            error={errors.contactMobile}
            highlighted={highlightedFieldId === 'contactMobile'}
          >
            <input
              id="contactMobile"
              name="contactMobile"
              type="tel"
              inputMode="numeric"
              maxLength={10}
              placeholder="10-digit mobile"
              className={`form-control ${errors.contactMobile ? 'form-control-error' : ''}`}
              value={data.mobileNumber}
              onChange={(e) => {
                updateSection('address', (prev) => ({
                  ...prev,
                  mobileNumber: e.target.value.replace(/\D/g, ''),
                }));
                onClearError('contactMobile');
              }}
            />
          </FormField>

          <FormField
            id="contactAltMobile"
            label="Alternate Mobile Number (Optional)"
            error={errors.contactAltMobile}
          >
            <input
              id="contactAltMobile"
              name="contactAltMobile"
              type="tel"
              inputMode="numeric"
              maxLength={10}
              placeholder="Optional 10-digit number"
              className={`form-control ${errors.contactAltMobile ? 'form-control-error' : ''}`}
              value={data.alternateMobileNumber}
              onChange={(e) => {
                updateSection('address', (prev) => ({
                  ...prev,
                  alternateMobileNumber: e.target.value.replace(/\D/g, ''),
                }));
                onClearError('contactAltMobile');
              }}
            />
          </FormField>

          <FormField
            id="contactEmail"
            label="Email Address"
            required
            error={errors.contactEmail}
            highlighted={highlightedFieldId === 'contactEmail'}
          >
            <input
              id="contactEmail"
              name="contactEmail"
              type="email"
              className={`form-control ${errors.contactEmail ? 'form-control-error' : ''}`}
              value={data.emailAddress}
              onChange={(e) => {
                updateSection('address', (prev) => ({ ...prev, emailAddress: e.target.value }));
                onClearError('contactEmail');
              }}
            />
          </FormField>
        </div>
      </fieldset>

      {/* Permanent Address */}
      <fieldset className="form-fieldset">
        <legend className="form-legend">Permanent Address</legend>

        <div className="form-group">
          <label className="checkbox-row" htmlFor="sameAsCommunication">
            <input
              id="sameAsCommunication"
              name="sameAsCommunication"
              type="checkbox"
              checked={data.sameAsCommunication}
              onChange={(e) => handleToggleSameAddress(e.target.checked)}
            />
            <span>Same as Communication Address</span>
          </label>
        </div>

        <div className="form-grid-2">
          <FormField
            id="permHouseNumber"
            label="House Number"
            required
            error={errors.permHouseNumber}
          >
            <input
              id="permHouseNumber"
              name="permHouseNumber"
              type="text"
              disabled={data.sameAsCommunication}
              className={`form-control ${errors.permHouseNumber ? 'form-control-error' : ''}`}
              value={data.permanent.houseNumber}
              onChange={(e) => updatePermField('houseNumber', e.target.value, 'permHouseNumber')}
            />
          </FormField>

          <FormField id="permStreet" label="Street" required error={errors.permStreet}>
            <input
              id="permStreet"
              name="permStreet"
              type="text"
              disabled={data.sameAsCommunication}
              className={`form-control ${errors.permStreet ? 'form-control-error' : ''}`}
              value={data.permanent.street}
              onChange={(e) => updatePermField('street', e.target.value, 'permStreet')}
            />
          </FormField>
        </div>

        <div className="form-grid-2">
          <FormField
            id="permVillageCity"
            label="Village / City"
            required
            error={errors.permVillageCity}
          >
            <input
              id="permVillageCity"
              name="permVillageCity"
              type="text"
              disabled={data.sameAsCommunication}
              className={`form-control ${errors.permVillageCity ? 'form-control-error' : ''}`}
              value={data.permanent.villageCity}
              onChange={(e) => updatePermField('villageCity', e.target.value, 'permVillageCity')}
            />
          </FormField>

          <FormField id="permDistrict" label="District" required error={errors.permDistrict}>
            <input
              id="permDistrict"
              name="permDistrict"
              type="text"
              disabled={data.sameAsCommunication}
              className={`form-control ${errors.permDistrict ? 'form-control-error' : ''}`}
              value={data.permanent.district}
              onChange={(e) => updatePermField('district', e.target.value, 'permDistrict')}
            />
          </FormField>
        </div>

        <div className="form-grid-2">
          <FormField id="permState" label="State / UT" required error={errors.permState}>
            <select
              id="permState"
              name="permState"
              disabled={data.sameAsCommunication}
              className={`form-control ${errors.permState ? 'form-control-error' : ''}`}
              value={data.permanent.state}
              onChange={(e) => updatePermField('state', e.target.value, 'permState')}
            >
              <option value="">-- Select State / UT --</option>
              {INDIAN_STATES_AND_UTS.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </FormField>

          <FormField id="permPinCode" label="PIN Code" required error={errors.permPinCode}>
            <input
              id="permPinCode"
              name="permPinCode"
              type="text"
              inputMode="numeric"
              maxLength={6}
              disabled={data.sameAsCommunication}
              className={`form-control ${errors.permPinCode ? 'form-control-error' : ''}`}
              value={data.permanent.pinCode}
              onChange={(e) =>
                updatePermField('pinCode', e.target.value.replace(/\D/g, ''), 'permPinCode')
              }
            />
          </FormField>
        </div>
      </fieldset>
    </FormSection>
  );
}
