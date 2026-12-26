/**
 * Standardized integration contract for the ActionVani Assistant.
 * Kept fully independent of React presentation components so future
 * transport adapters can be swapped without modifying UI code.
 */

export enum IntegrationEventType {
  FIELD_UPDATE = 'FIELD_UPDATE',
  FIELD_CORRECTION = 'FIELD_CORRECTION',
  ASSISTANT_STATUS = 'ASSISTANT_STATUS',
  SECTION_COMPLETED = 'SECTION_COMPLETED',
  CONNECTION_STATUS = 'CONNECTION_STATUS',
}

export enum AssistantStatus {
  IDLE = 'Idle',
  LISTENING = 'Listening',
  PROCESSING = 'Processing',
}

export enum ConnectionStatus {
  DEMO_MODE = 'Demo Mode',
  DISCONNECTED = 'Disconnected',
  CONNECTED = 'Connected',
}

/**
 * Consistent event payload shared across all integration adapters.
 */
export interface IntegrationEventPayload {
  event: IntegrationEventType;
  sessionId: string;
  fieldId: string;
  value: string | number | boolean | null;
  timestamp: string;
  /** Optional display metadata for UI activity feedback without coupling transport logic. */
  fieldLabel?: string;
  message?: string;
  sectionName?: string;
}

export type IntegrationEventListener = (payload: IntegrationEventPayload) => void;

export interface DemoSimulationStep {
  delayMs: number;
  assistantStatus: AssistantStatus;
  event: IntegrationEventType;
  fieldId: string;
  fieldLabel: string;
  value: string | number | boolean | null;
  message: string;
  sectionName?: string;
}

export interface AssistantRuntimeState {
  sessionId: string;
  connectionStatus: ConnectionStatus;
  assistantStatus: AssistantStatus;
  isRunning: boolean;
  isPaused: boolean;
  currentMessage: string;
  activeFieldId: string;
  activeFieldLabel: string;
  activeFieldValue: string;
  activeEventType: IntegrationEventType | null;
  completedSteps: number;
  totalSteps: number;
  recentEvents: IntegrationEventPayload[];
}
