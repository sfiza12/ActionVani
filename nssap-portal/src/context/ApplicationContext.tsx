import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { applyMappedFieldUpdate } from '../config/fieldMapping';
import {
  buildSubmittedRecord,
  createInitialApplicationData,
  isSectionComplete,
} from '../services/applicationService';
import { integrationAdapter } from '../services/integration/DemoAdapter';
import {
  IntegrationEventPayload,
  IntegrationEventType,
} from '../services/integration/integrationTypes';
import {
  clearApplicationDraft,
  loadApplicationDraft,
  loadSubmittedApplications,
  saveApplicationDraft,
  saveSubmittedApplication,
} from '../services/storageService';
import {
  ApplicationFormData,
  ApplicationSectionId,
  DocumentKey,
  SubmittedApplicationRecord,
  UploadedDocumentMeta,
} from '../types/application';
import { useAuth } from './AuthContext';

interface ApplicationContextValue {
  formData: ApplicationFormData;
  hasSavedDraft: boolean;
  lastSavedAt: string | null;
  highlightedFieldId: string;
  submissions: SubmittedApplicationRecord[];
  latestSubmission: SubmittedApplicationRecord | null;
  updateSection: <K extends keyof ApplicationFormData>(
    section: K,
    updater:
      | ApplicationFormData[K]
      | ((prev: ApplicationFormData[K]) => ApplicationFormData[K])
  ) => void;
  setDocumentFile: (key: DocumentKey, meta: UploadedDocumentMeta | null) => void;
  saveDraftNow: () => void;
  startFreshApplication: (presetSchemeId?: string) => void;
  submitFinalApplication: () => SubmittedApplicationRecord;
  getCompletionMap: () => Record<ApplicationSectionId, boolean>;
}

const ApplicationContext = createContext<ApplicationContextValue | null>(null);

export function ApplicationProvider({ children }: { children: ReactNode }) {
  const { student } = useAuth();
  const activeUsername = student?.username ?? 'guest.demo';

  const [formData, setFormData] = useState<ApplicationFormData>(() => {
    const saved = loadApplicationDraft(activeUsername);
    return saved ?? createInitialApplicationData(student);
  });
  const [hasSavedDraft, setHasSavedDraft] = useState<boolean>(() =>
    Boolean(loadApplicationDraft(activeUsername))
  );
  const [lastSavedAt, setLastSavedAt] = useState<string | null>(() => {
    const saved = loadApplicationDraft(activeUsername);
    return saved?.lastSavedAt ?? null;
  });
  const [submissions, setSubmissions] = useState<SubmittedApplicationRecord[]>(() =>
    loadSubmittedApplications(activeUsername)
  );
  const [latestSubmission, setLatestSubmission] = useState<SubmittedApplicationRecord | null>(
    () => loadSubmittedApplications(activeUsername)[0] ?? null
  );
  const [highlightedFieldId, setHighlightedFieldId] = useState<string>('');
  const isHydratingRef = useRef(true);

  // Reload draft and submissions whenever signed-in student changes
  useEffect(() => {
    let active = true;
    isHydratingRef.current = true;
    if (!student) {
      setFormData(createInitialApplicationData(null));
      setHasSavedDraft(false);
      setLastSavedAt(null);
      setSubmissions([]);
      setLatestSubmission(null);
      window.setTimeout(() => {
        isHydratingRef.current = false;
      }, 0);
      return () => {
        active = false;
      };
    }

    Promise.all([
      fetch('/api/nssap/draft', { credentials: 'include' }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch('/api/nssap/submissions', { credentials: 'include' }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([draftRes, subRes]) => {
      if (!active) return;
      const serverDraft = draftRes?.draft as ApplicationFormData | null | undefined;
      if (serverDraft) {
        setFormData(serverDraft);
        setHasSavedDraft(true);
        setLastSavedAt(serverDraft.lastSavedAt ?? null);
      } else {
        setFormData(createInitialApplicationData(student));
        setHasSavedDraft(false);
        setLastSavedAt(null);
      }
      const subs = (subRes?.submissions as SubmittedApplicationRecord[] | undefined) ?? [];
      setSubmissions(subs);
      setLatestSubmission(subs[0] ?? null);
      window.setTimeout(() => {
        isHydratingRef.current = false;
      }, 0);
    });
    return () => {
      active = false;
    };
  }, [activeUsername, student]);

  // Auto-save non-sensitive draft values cleanly to server-enforced user draft
  useEffect(() => {
    if (isHydratingRef.current || !student) {
      return;
    }
    const timer = window.setTimeout(() => {
      saveApplicationDraft(activeUsername, formData);
      fetch('/api/nssap/draft', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ draft: formData }),
      }).catch(() => {});
      setHasSavedDraft(true);
      setLastSavedAt(new Date().toISOString());
    }, 700);
    return () => window.clearTimeout(timer);
  }, [activeUsername, formData, student]);

  // Subscribe to ActionVani integration adapter so external/simulated events update React state directly
  useEffect(() => {
    const unsubscribe = integrationAdapter.subscribe((payload: IntegrationEventPayload) => {
      if (
        payload.event !== IntegrationEventType.FIELD_UPDATE &&
        payload.event !== IntegrationEventType.FIELD_CORRECTION
      ) {
        return;
      }
      setFormData((prev) => applyMappedFieldUpdate(prev, payload.fieldId, payload.value));
      setHighlightedFieldId(payload.fieldId);
      window.setTimeout(() => {
        setHighlightedFieldId((current) => (current === payload.fieldId ? '' : current));
      }, 2200);
    });
    return unsubscribe;
  }, []);

  const updateSection = useCallback(
    <K extends keyof ApplicationFormData>(
      section: K,
      updater:
        | ApplicationFormData[K]
        | ((prev: ApplicationFormData[K]) => ApplicationFormData[K])
    ) => {
      setFormData((prev) => ({
        ...prev,
        [section]:
          typeof updater === 'function'
            ? (updater as (v: ApplicationFormData[K]) => ApplicationFormData[K])(prev[section])
            : updater,
      }));
    },
    []
  );

  const setDocumentFile = useCallback((key: DocumentKey, meta: UploadedDocumentMeta | null) => {
    setFormData((prev) => {
      const nextDocs = { ...prev.documents };
      if (meta) {
        nextDocs[key] = meta;
      } else {
        delete nextDocs[key];
      }
      return {
        ...prev,
        documents: nextDocs,
      };
    });
  }, []);

  const saveDraftNow = useCallback(() => {
    const timestamp = new Date().toISOString();
    const updated = { ...formData, lastSavedAt: timestamp };
    saveApplicationDraft(activeUsername, updated);
    if (student) {
      fetch('/api/nssap/draft', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ draft: updated }),
      }).catch(() => {});
    }
    setHasSavedDraft(true);
    setLastSavedAt(timestamp);
  }, [activeUsername, formData, student]);

  const startFreshApplication = useCallback(
    (presetSchemeId?: string) => {
      clearApplicationDraft(activeUsername);
      if (student) {
        fetch('/api/nssap/draft', {
          method: 'DELETE',
          credentials: 'include',
        }).catch(() => {});
      }
      const fresh = createInitialApplicationData(student);
      if (
        presetSchemeId === 'merit' ||
        presetSchemeId === 'post-matric' ||
        presetSchemeId === 'financial'
      ) {
        fresh.scholarship.schemeId = presetSchemeId;
      }
      setFormData(fresh);
      setHasSavedDraft(false);
      setLastSavedAt(null);
    },
    [activeUsername, student]
  );

  const submitFinalApplication = useCallback((): SubmittedApplicationRecord => {
    const record = buildSubmittedRecord(activeUsername, formData);
    const updated = saveSubmittedApplication(activeUsername, record);
    if (student) {
      fetch('/api/nssap/submissions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ submission: record }),
      }).catch(() => {});
    }
    setSubmissions(updated);
    setLatestSubmission(record);
    clearApplicationDraft(activeUsername);
    setHasSavedDraft(false);
    setLastSavedAt(null);
    setFormData(createInitialApplicationData(student));
    return record;
  }, [activeUsername, formData, student]);

  const getCompletionMap = useCallback((): Record<ApplicationSectionId, boolean> => {
    return {
      personal: isSectionComplete('personal', formData),
      address: isSectionComplete('address', formData),
      family: isSectionComplete('family', formData),
      academic10: isSectionComplete('academic10', formData),
      academic12: isSectionComplete('academic12', formData),
      currentEducation: isSectionComplete('currentEducation', formData),
      scholarship: isSectionComplete('scholarship', formData),
      bank: isSectionComplete('bank', formData),
      documents: isSectionComplete('documents', formData),
      preview: isSectionComplete('preview', formData),
      captcha: isSectionComplete('captcha', formData),
    };
  }, [formData]);

  const value = useMemo<ApplicationContextValue>(
    () => ({
      formData,
      hasSavedDraft,
      lastSavedAt,
      highlightedFieldId,
      submissions,
      latestSubmission,
      updateSection,
      setDocumentFile,
      saveDraftNow,
      startFreshApplication,
      submitFinalApplication,
      getCompletionMap,
    }),
    [
      formData,
      hasSavedDraft,
      lastSavedAt,
      highlightedFieldId,
      submissions,
      latestSubmission,
      updateSection,
      setDocumentFile,
      saveDraftNow,
      startFreshApplication,
      submitFinalApplication,
      getCompletionMap,
    ]
  );

  return <ApplicationContext.Provider value={value}>{children}</ApplicationContext.Provider>;
}

export function useApplication(): ApplicationContextValue {
  const ctx = useContext(ApplicationContext);
  if (!ctx) {
    throw new Error('useApplication must be used inside ApplicationProvider');
  }
  return ctx;
}
