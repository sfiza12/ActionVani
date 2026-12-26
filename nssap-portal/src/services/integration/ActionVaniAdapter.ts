import { IntegrationAdapter } from './IntegrationAdapter';
import {
  AssistantRuntimeState,
  AssistantStatus,
  ConnectionStatus,
  IntegrationEventListener,
  IntegrationEventPayload,
} from './integrationTypes';

/**
 * FUTURE IMPLEMENTATION PLACEHOLDER: ActionVaniAdapter
 *
 * Architectural target (deferred — not connected in this standalone build):
 * - Laptop runs NSSAP React scholarship website.
 * - Android device runs ActionVani Flutter voice application.
 * - Future shared backend coordinates temporary, single-use QR pairing tokens
 *   (never encoding personal student information) and WebSocket field relays.
 * - Incoming FIELD_UPDATE / FIELD_CORRECTION events update centralized React
 *   form state through stable fieldIds defined in src/config/fieldMapping.ts.
 */
export class ActionVaniAdapter implements IntegrationAdapter {
  public readonly adapterName = 'ActionVaniAdapter (Future WebSocket Placeholder)';
  private readonly sessionId: string;
  private readonly listeners = new Set<IntegrationEventListener>();
  private readonly stateListeners = new Set<(state: AssistantRuntimeState) => void>();

  constructor(sessionId = 'AV_SESSION_UNCONNECTED') {
    this.sessionId = sessionId;
  }

  public getSessionId(): string {
    return this.sessionId;
  }

  public getConnectionStatus(): ConnectionStatus {
    return ConnectionStatus.DISCONNECTED;
  }

  public getAssistantStatus(): AssistantStatus {
    return AssistantStatus.IDLE;
  }

  public getStateSnapshot(): AssistantRuntimeState {
    return {
      sessionId: this.sessionId,
      connectionStatus: ConnectionStatus.DISCONNECTED,
      assistantStatus: AssistantStatus.IDLE,
      isRunning: false,
      isPaused: false,
      currentMessage:
        'ActionVani mobile pairing is deferred in this standalone website release.',
      activeFieldId: '',
      activeFieldLabel: 'None',
      activeFieldValue: '',
      activeEventType: null,
      completedSteps: 0,
      totalSteps: 0,
      recentEvents: [],
    };
  }

  public connect(): void {
    // Future: establish WebSocket connection using temporary single-use pairing token.
  }

  public disconnect(): void {
    // Future: close active WebSocket session cleanly.
  }

  public startDemo(): void {
    // No-op in production placeholder.
  }

  public pauseDemo(): void {
    // No-op in production placeholder.
  }

  public resetDemo(): void {
    // No-op in production placeholder.
  }

  public setRouteContext(): void {
    // Future: notify companion mobile app of active form section.
  }

  public emitEvent(payload: IntegrationEventPayload): void {
    this.listeners.forEach((listener) => listener(payload));
  }

  public subscribe(listener: IntegrationEventListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  public subscribeState(listener: (state: AssistantRuntimeState) => void): () => void {
    this.stateListeners.add(listener);
    listener(this.getStateSnapshot());
    return () => {
      this.stateListeners.delete(listener);
    };
  }
}
