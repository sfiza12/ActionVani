import { Link, useParams } from 'react-router-dom';
import { CheckCircle2, Download, Printer } from 'lucide-react';
import { Button } from '../../components/common/Button';
import { useApplication } from '../../context/ApplicationContext';
import { downloadAcknowledgementPdf } from '../../services/applicationService';

export function AcknowledgementPage() {
  const { referenceNumber } = useParams<{ referenceNumber?: string }>();
  const { submissions, latestSubmission } = useApplication();

  const record =
    (referenceNumber
      ? submissions.find((item) => item.referenceNumber === referenceNumber)
      : latestSubmission) ?? latestSubmission;

  if (!record) {
    return (
      <div className="portal-container page-content-wrap">
        <section className="portal-section" aria-labelledby="no-receipt-heading">
          <div className="portal-section-header">
            <h1 id="no-receipt-heading" className="portal-section-title">
              Acknowledgement Receipt Not Found
            </h1>
          </div>
          <div className="portal-section-body">
            <p>
              No submitted demonstration application receipt was found for your current session.
            </p>
            <Link to="/dashboard" className="btn btn-primary">
              Return to Dashboard
            </Link>
          </div>
        </section>
      </div>
    );
  }

  const formattedSubmissionTime = new Date(record.submittedAt).toLocaleString('en-IN', {
    dateStyle: 'long',
    timeStyle: 'medium',
  });

  return (
    <div className="portal-container page-content-wrap">
      <article className="portal-section receipt-card" aria-labelledby="receipt-heading">
        <div className="receipt-banner">
          <div className="receipt-banner-title">
            National Student Scholarship Assistance Portal (NSSAP)
          </div>
          <div className="receipt-banner-subtitle">
            Application Acknowledgement Receipt · Academic Year {record.academicYear}
          </div>
          <div className="receipt-banner-demo">
            Demonstration Submission Only – Not an Official Government Application
          </div>
        </div>

        <div className="portal-section-body">
          <div className="notice-box notice-box-success" role="status">
            <CheckCircle2 size={16} className="inline-icon" aria-hidden="true" />{' '}
            <span className="notice-label notice-label-success">Submission Confirmed:</span>
            Your demonstration scholarship application has been recorded locally with Reference
            Number <strong className="tabular-nums">{record.referenceNumber}</strong>.
          </div>

          <h1 id="receipt-heading" className="receipt-section-heading">
            Application Summary
          </h1>

          <div className="table-responsive">
            <table className="portal-table preview-table">
              <tbody>
                <tr>
                  <th scope="row">Application Reference Number</th>
                  <td className="tabular-nums">
                    <strong>{record.referenceNumber}</strong>
                  </td>
                </tr>
                <tr>
                  <th scope="row">Application Status</th>
                  <td>
                    <strong className="status-text-success">{record.status}</strong>
                  </td>
                </tr>
                <tr>
                  <th scope="row">Student Name</th>
                  <td>{record.studentName}</td>
                </tr>
                <tr>
                  <th scope="row">Scholarship Scheme</th>
                  <td>{record.schemeName}</td>
                </tr>
                <tr>
                  <th scope="row">Academic Year</th>
                  <td className="tabular-nums">{record.academicYear}</td>
                </tr>
                <tr>
                  <th scope="row">Institution Name</th>
                  <td>{record.institutionName}</td>
                </tr>
                <tr>
                  <th scope="row">Submission Date &amp; Time</th>
                  <td className="tabular-nums">{formattedSubmissionTime}</td>
                </tr>
                <tr>
                  <th scope="row">Masked Bank Account</th>
                  <td className="tabular-nums">{record.maskedBankAccount}</td>
                </tr>
                <tr>
                  <th scope="row">Declaration Confirmation</th>
                  <td>
                    {record.declarationConfirmed
                      ? 'Confirmed by Applicant prior to submission'
                      : 'Pending'}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <h2 className="receipt-section-heading mt-md">Document Submission Summary</h2>
          {record.uploadedDocumentLabels.length === 0 ? (
            <p className="text-muted">No documents were attached in this demonstration record.</p>
          ) : (
            <ul className="guidelines-list">
              {record.uploadedDocumentLabels.map((doc) => (
                <li key={doc}>{doc}</li>
              ))}
            </ul>
          )}

          <div className="notice-box notice-box-warning mt-md" role="note">
            <span className="notice-label notice-label-warning">Explicit Disclaimer:</span>
            This acknowledgement receipt is generated solely for demonstration of the NSSAP student
            portal workflow. No official government scholarship application has been filed and no
            disbursement will occur.
          </div>

          <div className="form-actions-row no-print">
            <Button variant="primary" onClick={() => window.print()}>
              <Printer size={16} aria-hidden="true" />
              <span>Print Acknowledgement</span>
            </Button>
            <Button variant="secondary" onClick={() => downloadAcknowledgementPdf(record)}>
              <Download size={16} aria-hidden="true" />
              <span>Download Acknowledgement as PDF</span>
            </Button>
            <Link to="/dashboard" className="btn btn-outline">
              Return to Dashboard
            </Link>
          </div>
        </div>
      </article>
    </div>
  );
}
