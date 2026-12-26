import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { AudioLines, Pause, Play, RotateCcw, X } from 'lucide-react';
import { IntegrationAdapter } from '../../services/integration/IntegrationAdapter';
import {
  AssistantRuntimeState,
  AssistantStatus,
} from '../../services/integration/integrationTypes';

interface AssistantPanelProps {
  adapter: IntegrationAdapter;
}

function formatEventTime(isoTimestamp: string): string {
  try {
    const date = new Date(isoTimestamp);
    return date.toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return '--:--:--';
  }
}

export function AssistantPanel({ adapter }: AssistantPanelProps) {
  const location = useLocation();
  const [state, setState] = useState<AssistantRuntimeState>(() => adapter.getStateSnapshot());
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    const unsubscribe = adapter.subscribeState((nextState) => {
      setState(nextState);
    });
    adapter.connect();
    return () => {
      unsubscribe();
      adapter.disconnect();
    };
  }, [adapter]);

  useEffect(() => {
    adapter.setRouteContext(location.pathname);
  }, [adapter, location.pathname]);

  useEffect(() => {
    if (!drawerOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setDrawerOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [drawerOpen]);

  const progressPercent =
    state.totalSteps > 0 ? Math.round((state.completedSteps / state.totalSteps) * 100) : 0;

  const handleStart = () => {
    adapter.startDemo(location.pathname);
  };

  const handlePause = () => {
    adapter.pauseDemo();
  };

  const handleReset = () => {
    adapter.resetDemo(location.pathname);
  };

  const renderPanelContent = (isDrawer: boolean) => (
    <div className="assistant-panel" aria-label="ActionVani Assistant Panel">
      <div className="assistant-panel-header">
        <div className="assistant-identity">
          <div className="assistant-avatar" aria-hidden="true">
            <AudioLines size={20} />
          </div>
          <div>
            <h2 className="assistant-name">ActionVani Assistant</h2>
            <div className="assistant-connection">
              Status: {state.connectionStatus}
            </div>
          </div>
        </div>

        {isDrawer && (
          <button
            type="button"
            className="assistant-close-btn"
            aria-label="Close ActionVani Assistant drawer"
            onClick={() => setDrawerOpen(false)}
          >
            <X size={18} aria-hidden="true" />
          </button>
        )}
      </div>

      <div className="assistant-body">
        {/* Listening, Processing, and Idle State Indicators */}
        <div>
          <div className="assistant-section-label">
            <span>Assistant State</span>
            <span className="tabular-nums">{state.assistantStatus}</span>
          </div>
          <div className="assistant-state-bar" role="status" aria-live="polite">
            <div
              className={`assistant-state-cell ${
                state.assistantStatus === AssistantStatus.IDLE ? 'is-active-idle' : ''
              }`}
            >
              Idle
            </div>
            <div
              className={`assistant-state-cell ${
                state.assistantStatus === AssistantStatus.LISTENING ? 'is-active-listening' : ''
              }`}
            >
              Listening
            </div>
            <div
              className={`assistant-state-cell ${
                state.assistantStatus === AssistantStatus.PROCESSING ? 'is-active-processing' : ''
              }`}
            >
              Processing
            </div>
          </div>
        </div>

        {/* Start Demo & Pause Demo Controls */}
        <div className="assistant-controls">
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={handleStart}
            disabled={state.isRunning}
          >
            <Play size={15} aria-hidden="true" />
            <span>Start Demo</span>
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handlePause}
            disabled={!state.isRunning}
          >
            <Pause size={15} aria-hidden="true" />
            <span>Pause Demo</span>
          </button>
        </div>

        {/* Current Assistant Message */}
        <div className="assistant-message-box" aria-live="polite">
          <div className="assistant-section-label">
            <span>Current Assistant Message</span>
            {(state.completedSteps > 0 || state.isPaused) && (
              <button
                type="button"
                className="assistant-reset-btn"
                onClick={handleReset}
              >
                <RotateCcw size={12} aria-hidden="true" />
                <span>Reset</span>
              </button>
            )}
          </div>
          <p className="assistant-message-text">{state.currentMessage}</p>
        </div>

        {/* Simulated Field-Filling Activity Indicator */}
        <div className="assistant-activity-box" aria-label="Simulated field-filling activity">
          <div className="assistant-section-label">
            <span>Simulated Field Activity</span>
            <span className="tabular-nums">
              {state.completedSteps}/{state.totalSteps}
            </span>
          </div>

          <div className="assistant-activity-row">
            <span className="assistant-activity-key">Target Field</span>
            <span className="assistant-activity-val">{state.activeFieldLabel}</span>
          </div>
          <div className="assistant-activity-row">
            <span className="assistant-activity-key">Event Type</span>
            <span className="assistant-activity-val">{state.activeEventType ?? 'Idle'}</span>
          </div>
          <div className="assistant-activity-row">
            <span className="assistant-activity-key">Simulated Value</span>
            <span className="assistant-activity-val">{state.activeFieldValue}</span>
          </div>

          <div
            className="assistant-progress-track"
            role="progressbar"
            aria-label="Simulated demo progress"
            aria-valuenow={progressPercent}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div className="assistant-progress-fill" style={{ width: `${progressPercent}%` }} />
          </div>
        </div>

        {/* Recent Adapter Event Stream (Standardized Contract Preview) */}
        <div className="assistant-event-log">
          <div className="assistant-section-label">
            <span>Adapter Event Log</span>
            <span className="tabular-nums">{state.recentEvents.length}</span>
          </div>
          {state.recentEvents.length === 0 ? (
            <p className="assistant-empty-text">
              No simulated events emitted yet. Press Start Demo to test the integration adapter.
            </p>
          ) : (
            <ul className="assistant-event-list">
              {state.recentEvents.map((ev, index) => (
                <li key={`${ev.timestamp}-${index}`} className="assistant-event-item">
                  <div>
                    <span className="assistant-event-type">{ev.event}</span>
                    <span className="assistant-event-meta">
                      {' '}
                      · {formatEventTime(ev.timestamp)}
                    </span>
                  </div>
                  <div className="assistant-event-meta">
                    Field: {ev.fieldId}
                    {ev.value !== null ? ` · Value: ${String(ev.value)}` : ''}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        <p className="assistant-footnote">
          Simulated Demo Mode only. Microphone capture, speech recognition, AI calls, and external
          connections are disabled in this milestone.
        </p>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop & Laptop (>= 1024px): Persistent Right-Side Panel */}
      <aside className="assistant-desktop-rail" aria-label="ActionVani Assistant Sidebar">
        {renderPanelContent(false)}
      </aside>

      {/* Mobile & Tablet (< 1024px): Floating Button + Bottom Drawer */}
      <div className="assistant-fab-wrap">
        <button
          type="button"
          className="assistant-fab"
          aria-expanded={drawerOpen}
          aria-controls="actionvani-mobile-drawer"
          onClick={() => setDrawerOpen(true)}
        >
          <AudioLines size={18} aria-hidden="true" />
          <span>ActionVani ({state.assistantStatus})</span>
        </button>
      </div>

      {drawerOpen && (
        <div
          id="actionvani-mobile-drawer"
          className="assistant-drawer-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="ActionVani Assistant Drawer"
          onClick={(event) => {
            if (event.target === event.currentTarget) {
              setDrawerOpen(false);
            }
          }}
        >
          <div className="assistant-drawer-sheet">{renderPanelContent(true)}</div>
        </div>
      )}
    </>
  );
}
