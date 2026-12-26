import {
  AssistantRuntimeState,
  AssistantStatus,
  ConnectionStatus,
  IntegrationEventListener,
  IntegrationEventPayload,
} from './integrationTypes';

/**
 * Core adapter contract separating external/simulated assistant communication
 * from React presentation components.
 */
export interface IntegrationAdapter {
  readonly adapterName: string;
  getSessionId(): string;
  getConnectionStatus(): ConnectionStatus;
  getAssistantStatus(): AssistantStatus;
  getStateSnapshot(): AssistantRuntimeState;
  connect(): void;
  disconnect(): void;
  startDemo(routePath?: string): void;
  pauseDemo(): void;
  resetDemo(routePath?: string): void;
  setRouteContext(routePath: string): void;
  emitEvent(payload: IntegrationEventPayload): void;
  subscribe(listener: IntegrationEventListener): () => void;
  subscribeState(listener: (state: AssistantRuntimeState) => void): () => void;
}
