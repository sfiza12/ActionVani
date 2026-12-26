import { Check } from 'lucide-react';
import { APPLICATION_SECTIONS } from '../../services/applicationService';
import { ApplicationSectionId } from '../../types/application';

interface ProgressTrackerProps {
  activeSection: ApplicationSectionId;
  completionMap: Record<ApplicationSectionId, boolean>;
  onSelectSection: (sectionId: ApplicationSectionId) => void;
  lastSavedAt: string | null;
}

export function ProgressTracker({
  activeSection,
  completionMap,
  onSelectSection,
  lastSavedAt,
}: ProgressTrackerProps) {
  const formOnlySections = APPLICATION_SECTIONS.filter(
    (s) => s.id !== 'preview' && s.id !== 'captcha'
  );
  const completedCount = formOnlySections.filter((s) => completionMap[s.id]).length;
  const percent = Math.round((completedCount / formOnlySections.length) * 100);

  const formattedSavedTime = lastSavedAt
    ? new Date(lastSavedAt).toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
      })
    : null;

  return (
    <div className="progress-tracker" aria-label="Scholarship application sections and progress">
      <div className="progress-tracker-top">
        <div>
          <span className="progress-tracker-heading">Application Progress</span>
          <span className="progress-tracker-stats tabular-nums">
            {completedCount} of {formOnlySections.length} sections complete ({percent}%)
          </span>
        </div>
        <div className="progress-autosave-meta">
          {formattedSavedTime
            ? `Auto-saved locally at ${formattedSavedTime}`
            : 'Draft auto-save active (bank details excluded)'}
        </div>
      </div>

      <div
        className="progress-bar-track"
        role="progressbar"
        aria-label="Overall application completion"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className="progress-bar-fill" style={{ width: `${percent}%` }} />
      </div>

      <nav className="section-nav-grid" aria-label="Application form section navigation">
        {APPLICATION_SECTIONS.map((section) => {
          const isActive = section.id === activeSection;
          const isComplete = completionMap[section.id];

          return (
            <button
              key={section.id}
              type="button"
              className={`section-nav-btn ${isActive ? 'is-active' : ''} ${
                isComplete ? 'is-complete' : ''
              }`}
              aria-current={isActive ? 'step' : undefined}
              onClick={() => onSelectSection(section.id)}
            >
              <span className="section-nav-code" aria-hidden="true">
                {isComplete && !isActive ? <Check size={12} /> : section.stepCode}
              </span>
              <span className="section-nav-label">{section.shortLabel}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}
