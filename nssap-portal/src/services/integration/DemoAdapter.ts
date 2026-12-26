import { IntegrationAdapter } from './IntegrationAdapter';
import {
  AssistantRuntimeState,
  AssistantStatus,
  ConnectionStatus,
  DemoSimulationStep,
  IntegrationEventListener,
  IntegrationEventPayload,
  IntegrationEventType,
} from './integrationTypes';

function getApplicationDemoScript(): DemoSimulationStep[] {
  return [
    {
      delayMs: 700,
      assistantStatus: AssistantStatus.LISTENING,
      event: IntegrationEventType.ASSISTANT_STATUS,
      fieldId: 'studentName',
      fieldLabel: 'Student Full Name',
      value: AssistantStatus.LISTENING,
      message: 'Listening for spoken student name...',
    },
    {
      delayMs: 1100,
      assistantStatus: AssistantStatus.PROCESSING,
      event: IntegrationEventType.FIELD_UPDATE,
      fieldId: 'studentName',
      fieldLabel: 'Student Full Name',
      value: 'Rahul Kumar',
      message: 'Updated Student Full Name via React state: Rahul Kumar.',
    },
    {
      delayMs: 1100,
      assistantStatus: AssistantStatus.PROCESSING,
      event: IntegrationEventType.FIELD_UPDATE,
      fieldId: 'gender',
      fieldLabel: 'Gender',
      value: 'Male',
      message: 'Updated Gender: Male.',
    },
    {
      delayMs: 1100,
      assistantStatus: AssistantStatus.PROCESSING,
      event: IntegrationEventType.FIELD_UPDATE,
      fieldId: 'domicileState',
      fieldLabel: 'Domicile State',
      value: 'Karnataka',
      message: 'Updated Domicile State: Karnataka.',
    },
    {
      delayMs: 1100,
      assistantStatus: AssistantStatus.PROCESSING,
      event: IntegrationEventType.FIELD_CORRECTION,
      fieldId: 'annualFamilyIncome',
      fieldLabel: 'Annual Family Income',
      value: '185000',
      message: 'Applied voice correction to Annual Family Income: 185000.',
    },
    {
      delayMs: 1000,
      assistantStatus: AssistantStatus.IDLE,
      event: IntegrationEventType.SECTION_COMPLETED,
      fieldId: 'personal',
      fieldLabel: 'Section A: Personal Information',
      value: 'completed',
      sectionName: 'Personal Information',
      message: 'Simulated developer field sequence complete.',
    },
  ];
}

/**
 * Local standalone DemoAdapter implementing IntegrationAdapter.
 * Used by the developer-only event simulator to verify that external
 * FIELD_UPDATE and FIELD_CORRECTION events update centralized React state.
 */
export class DemoAdapter implements IntegrationAdapter {
  public readonly adapterName = 'DemoAdapter (Local Developer Event Simulator)';
  private readonly sessionId: string;
  private readonly eventListeners = new Set<IntegrationEventListener>();
  private readonly stateListeners = new Set<(state: AssistantRuntimeState) => void>();

  private currentRoute = '/';
  private currentScript: DemoSimulationStep[] = getApplicationDemoScript();
  private stepIndex = 0;
  private timerId: number | null = null;
  private state: AssistantRuntimeState;

  constructor(sessionId = 'AV_SESSION_001') {
    this.sessionId = sessionId;
    this.state = {
      sessionId: this.sessionId,
      connectionStatus: ConnectionStatus.DEMO_MODE,
      assistantStatus: AssistantStatus.IDLE,
      isRunning: false,
      isPaused: false,
      currentMessage: 'Developer event simulator ready in local Demo Mode.',
      activeFieldId: '',
      activeFieldLabel: 'None',
      activeFieldValue: '—',
      activeEventType: null,
      completedSteps: 0,
      totalSteps: this.currentScript.length,
      recentEvents: [],
    };
  }

  public getSessionId(): string {
    return this.sessionId;
  }

  public getConnectionStatus(): ConnectionStatus {
    return this.state.connectionStatus;
  }

  public getAssistantStatus(): AssistantStatus {
    return this.state.assistantStatus;
  }

  public getStateSnapshot(): AssistantRuntimeState {
    return {
      ...this.state,
      recentEvents: [...this.state.recentEvents],
    };
  }

  public connect(): void {
    this.updateState({ connectionStatus: ConnectionStatus.DEMO_MODE });
    this.emitEvent({
      event: IntegrationEventType.CONNECTION_STATUS,
      sessionId: this.sessionId,
      fieldId: 'system.connection',
      value: ConnectionStatus.DEMO_MODE,
      timestamp: new Date().toISOString(),
      message: 'Local DemoAdapter active.',
    });
  }

  public disconnect(): void {
    this.clearScheduledStep();
    this.updateState({
      isRunning: false,
      isPaused: false,
      assistantStatus: AssistantStatus.IDLE,
    });
  }

  public setRouteContext(routePath: string): void {
    this.currentRoute = routePath;
  }

  public simulateFieldEvent(
    fieldId: string,
    value: string | number | boolean,
    eventType:
      | IntegrationEventType.FIELD_UPDATE
      | IntegrationEventType.FIELD_CORRECTION = IntegrationEventType.FIELD_UPDATE
  ): void {
    const payload: IntegrationEventPayload = {
      event: eventType,
      sessionId: this.sessionId,
      fieldId,
      value,
      timestamp: new Date().toISOString(),
      fieldLabel: fieldId,
      message: `Dispatched ${eventType} for ${fieldId} = ${String(value)}`,
    };
    this.updateState({
      activeFieldId: fieldId,
      activeFieldLabel: fieldId,
      activeFieldValue: String(value),
      activeEventType: eventType,
      currentMessage: payload.message ?? '',
    });
    this.emitEvent(payload);
  }

  public startDemo(routePath?: string): void {
    if (routePath) {
      this.currentRoute = routePath;
    }
    if (this.state.isRunning) {
      return;
    }
    if (this.stepIndex >= this.currentScript.length) {
      this.stepIndex = 0;
    }
    this.updateState({
      isRunning: true,
      isPaused: false,
      assistantStatus: AssistantStatus.LISTENING,
      currentMessage: `Running developer simulation on ${this.currentRoute}...`,
    });
    this.scheduleNextStep();
  }

  public pauseDemo(): void {
    if (!this.state.isRunning) {
      return;
    }
    this.clearScheduledStep();
    this.updateState({
      isRunning: false,
      isPaused: true,
      assistantStatus: AssistantStatus.IDLE,
      currentMessage: 'Developer simulation paused.',
    });
  }

  public resetDemo(): void {
    this.clearScheduledStep();
    this.stepIndex = 0;
    this.updateState({
      isRunning: false,
      isPaused: false,
      assistantStatus: AssistantStatus.IDLE,
      currentMessage: 'Developer event simulator ready in local Demo Mode.',
      activeFieldId: '',
      activeFieldLabel: 'None',
      activeFieldValue: '—',
      activeEventType: null,
      completedSteps: 0,
      totalSteps: this.currentScript.length,
      recentEvents: [],
    });
  }

  public emitEvent(payload: IntegrationEventPayload): void {
    const updatedEvents = [payload, ...this.state.recentEvents].slice(0, 10);
    this.updateState({ recentEvents: updatedEvents });
    this.eventListeners.forEach((listener) => listener(payload));
  }

  public subscribe(listener: IntegrationEventListener): () => void {
    this.eventListeners.add(listener);
    return () => {
      this.eventListeners.delete(listener);
    };
  }

  public subscribeState(listener: (state: AssistantRuntimeState) => void): () => void {
    this.stateListeners.add(listener);
    listener(this.getStateSnapshot());
    return () => {
      this.stateListeners.delete(listener);
    };
  }

  private scheduleNextStep(): void {
    this.clearScheduledStep();
    if (this.stepIndex >= this.currentScript.length) {
      this.updateState({
        isRunning: false,
        isPaused: false,
        assistantStatus: AssistantStatus.IDLE,
      });
      return;
    }

    const step = this.currentScript[this.stepIndex];
    this.timerId = window.setTimeout(() => {
      this.stepIndex += 1;
      const isFinal = this.stepIndex >= this.currentScript.length;
      const payload: IntegrationEventPayload = {
        event: step.event,
        sessionId: this.sessionId,
        fieldId: step.fieldId,
        value: step.value,
        timestamp: new Date().toISOString(),
        fieldLabel: step.fieldLabel,
        message: step.message,
        sectionName: step.sectionName,
      };
      this.updateState({
        assistantStatus: step.assistantStatus,
        isRunning: !isFinal,
        isPaused: false,
        currentMessage: step.message,
        activeFieldId: step.fieldId,
        activeFieldLabel: step.fieldLabel,
        activeFieldValue: step.value !== null ? String(step.value) : '—',
        activeEventType: step.event,
        completedSteps: this.stepIndex,
        totalSteps: this.currentScript.length,
      });
      this.emitEvent(payload);
      if (!isFinal) {
        this.scheduleNextStep();
      }
    }, step.delayMs);
  }

  private clearScheduledStep(): void {
    if (this.timerId !== null) {
      window.clearTimeout(this.timerId);
      this.timerId = null;
    }
  }

  private updateState(partial: Partial<AssistantRuntimeState>): void {
    this.state = { ...this.state, ...partial };
    const snapshot = this.getStateSnapshot();
    this.stateListeners.forEach((listener) => listener(snapshot));
  }
}

export const demoAdapter = new DemoAdapter('AV_SESSION_001');
export const integrationAdapter: IntegrationAdapter = demoAdapter;

// Expose developer-only testing hook on window without altering student UI
if (typeof window !== 'undefined') {
  (window as unknown as Record<string, unknown>).__nssapDemoAdapter = demoAdapter;
}
