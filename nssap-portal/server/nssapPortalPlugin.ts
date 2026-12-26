import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import type { IncomingMessage, ServerResponse } from 'http';
import type { Plugin, ViteDevServer } from 'vite';

interface StoredUser {
  id: string;
  fullName: string;
  username: string;
  email: string;
  mobile: string;
  academicYear: string;
  registeredAt: string;
  passwordHash: string;
  isDemo?: boolean;
}

interface PortalStoreData {
  users: Record<string, StoredUser>;
  sessions: Record<string, string>; // sid -> usernameLower
  drafts: Record<string, unknown>;
  submissions: Record<string, unknown[]>;
}

const DATA_DIR = path.resolve(process.cwd(), '.nssap-data');
const STORE_PATH = path.join(DATA_DIR, 'portal_store.json');

function hashPassword(password: string, saltHex?: string): string {
  const salt = saltHex ?? crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(password, salt, 64).toString('hex');
  return `${salt}:${derived}`;
}

function verifyPassword(password: string, storedHash: string): boolean {
  const parts = storedHash.split(':');
  if (parts.length !== 2) return false;
  const [salt, expectedHex] = parts;
  const actualBuf = crypto.scryptSync(password, salt, 64);
  const expectedBuf = Buffer.from(expectedHex, 'hex');
  if (actualBuf.length !== expectedBuf.length) return false;
  return crypto.timingSafeEqual(actualBuf, expectedBuf);
}

function loadStore(): PortalStoreData {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  if (fs.existsSync(STORE_PATH)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(STORE_PATH, 'utf8')) as PortalStoreData;
      if (parsed && parsed.users && parsed.sessions && parsed.drafts && parsed.submissions) {
        return parsed;
      }
    } catch {
      // fall through to initialize
    }
  }
  const initial: PortalStoreData = {
    users: {
      'rahul.demo': {
        id: 'STU-DEMO-101',
        fullName: 'Rahul Kumar (Demo)',
        username: 'rahul.demo',
        email: 'rahul.demo@nssap.example.org',
        mobile: '9876543210',
        academicYear: '2026-27',
        registeredAt: '2026-08-01T09:30:00.000Z',
        passwordHash: hashPassword('Demo@1234'),
        isDemo: true,
      },
      'ananya.demo': {
        id: 'STU-DEMO-102',
        fullName: 'Ananya Verma (Demo)',
        username: 'ananya.demo',
        email: 'ananya.demo@nssap.example.org',
        mobile: '9811122233',
        academicYear: '2026-27',
        registeredAt: '2026-08-02T10:15:00.000Z',
        passwordHash: hashPassword('Demo@1234'),
        isDemo: true,
      },
    },
    sessions: {},
    drafts: {},
    submissions: {},
  };
  saveStore(initial);
  return initial;
}

function saveStore(data: PortalStoreData): void {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  fs.writeFileSync(STORE_PATH, JSON.stringify(data, null, 2), 'utf8');
}

function publicStudent(u: StoredUser) {
  return {
    id: u.id,
    fullName: u.fullName,
    username: u.username,
    email: u.email,
    mobile: u.mobile,
    academicYear: u.academicYear,
    registeredAt: u.registeredAt,
  };
}

function parseCookies(req: IncomingMessage): Record<string, string> {
  const header = req.headers.cookie || '';
  const out: Record<string, string> = {};
  for (const part of header.split(';')) {
    const idx = part.indexOf('=');
    if (idx > 0) {
      out[part.slice(0, idx).trim()] = decodeURIComponent(part.slice(idx + 1).trim());
    }
  }
  return out;
}

function readJsonBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on('data', (c: Buffer) => chunks.push(c));
    req.on('end', () => {
      try {
        const raw = Buffer.concat(chunks).toString('utf8').trim();
        resolve(raw ? (JSON.parse(raw) as Record<string, unknown>) : {});
      } catch (err) {
        reject(err);
      }
    });
    req.on('error', reject);
  });
}

function sendJson(res: ServerResponse, status: number, payload: unknown, extraHeaders?: Record<string, string>): void {
  res.writeHead(status, {
    'Content-Type': 'application/json',
    'Cache-Control': 'no-store',
    ...(extraHeaders || {}),
  });
  res.end(JSON.stringify(payload));
}

function sanitizeDraft(draft: Record<string, unknown>): Record<string, unknown> {
  return {
    ...draft,
    bank: {
      accountHolderName: '',
      bankName: '',
      branchName: '',
      accountNumber: '',
      confirmAccountNumber: '',
      ifscCode: '',
      accountType: 'Savings',
      branchAddress: '',
    },
    lastSavedAt: new Date().toISOString(),
  };
}

function attachMiddleware(middlewares: ViteDevServer['middlewares']): void {
  middlewares.use(async (req, res, next) => {
    const url = (req.url || '').split('?')[0];
    if (!url.startsWith('/api/nssap/')) {
      return next();
    }

    const store = loadStore();
    const cookies = parseCookies(req);
    const sid = cookies['nssap_sid'];
    const sessionUserKey = sid ? store.sessions[sid] : undefined;
    const sessionUser = sessionUserKey ? store.users[sessionUserKey] : undefined;

    try {
      if (url === '/api/nssap/me' && req.method === 'GET') {
        if (!sessionUser) {
          return sendJson(res, 200, { authenticated: false, student: null });
        }
        return sendJson(res, 200, { authenticated: true, student: publicStudent(sessionUser) });
      }

      if (url === '/api/nssap/register' && req.method === 'POST') {
        const body = await readJsonBody(req);
        const fullName = String(body.fullName || '').trim();
        const username = String(body.username || '').trim();
        const email = String(body.email || '').trim();
        const mobile = String(body.mobile || '').trim();
        const password = String(body.password || '');
        const confirmPassword = String(body.confirmPassword || '');
        const acceptedTerms = Boolean(body.acceptedTerms);

        const errors: Record<string, string> = {};
        if (fullName.length < 3) errors.fullName = 'Enter your full name (minimum 3 characters).';
        if (!/^[a-zA-Z0-9._-]{4,24}$/.test(username)) {
          errors.username = 'Username must be 4–24 characters using letters, numbers, dots, underscores, or hyphens.';
        } else if (store.users[username.toLowerCase()]) {
          errors.username = 'This username is already registered. Choose another.';
        }
        if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
          errors.email = 'Enter a valid email address.';
        }
        if (!/^[6-9]\d{9}$/.test(mobile)) {
          errors.mobile = 'Enter a valid 10-digit mobile number starting with 6–9.';
        }
        if (password.length < 8) {
          errors.password = 'Password must be at least 8 characters.';
        }
        if (password !== confirmPassword) {
          errors.confirmPassword = 'Passwords do not match.';
        }
        if (!acceptedTerms) {
          errors.acceptedTerms = 'You must accept the demonstration Terms and Conditions to register.';
        }
        if (Object.keys(errors).length > 0) {
          return sendJson(res, 400, { success: false, errors });
        }

        const key = username.toLowerCase();
        const newUser: StoredUser = {
          id: `STU-${crypto.randomBytes(3).toString('hex').toUpperCase()}`,
          fullName,
          username,
          email,
          mobile,
          academicYear: '2026-27',
          registeredAt: new Date().toISOString(),
          passwordHash: hashPassword(password),
          isDemo: false,
        };
        store.users[key] = newUser;
        const newSid = crypto.randomBytes(24).toString('hex');
        store.sessions[newSid] = key;
        saveStore(store);
        return sendJson(
          res,
          201,
          { success: true, student: publicStudent(newUser) },
          { 'Set-Cookie': `nssap_sid=${newSid}; HttpOnly; SameSite=Lax; Path=/` },
        );
      }

      if (url === '/api/nssap/login' && req.method === 'POST') {
        const body = await readJsonBody(req);
        const username = String(body.username || '').trim().toLowerCase();
        const password = String(body.password || '');
        const user = store.users[username];
        if (!user || !verifyPassword(password, user.passwordHash)) {
          return sendJson(res, 401, {
            success: false,
            error: 'Invalid portal username or password.',
          });
        }
        const newSid = crypto.randomBytes(24).toString('hex');
        store.sessions[newSid] = username;
        saveStore(store);
        return sendJson(
          res,
          200,
          { success: true, student: publicStudent(user) },
          { 'Set-Cookie': `nssap_sid=${newSid}; HttpOnly; SameSite=Lax; Path=/` },
        );
      }

      if (url === '/api/nssap/logout' && req.method === 'POST') {
        if (sid && store.sessions[sid]) {
          delete store.sessions[sid];
          saveStore(store);
        }
        return sendJson(
          res,
          200,
          { success: true },
          { 'Set-Cookie': 'nssap_sid=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0' },
        );
      }

      if (url === '/api/nssap/draft') {
        if (!sessionUser || !sessionUserKey) {
          return sendJson(res, 401, { error: 'Authentication required.' });
        }
        if (req.method === 'GET') {
          return sendJson(res, 200, { draft: store.drafts[sessionUserKey] ?? null });
        }
        if (req.method === 'PUT') {
          const body = await readJsonBody(req);
          const draft = (body.draft && typeof body.draft === 'object') ? (body.draft as Record<string, unknown>) : body;
          store.drafts[sessionUserKey] = sanitizeDraft(draft);
          saveStore(store);
          return sendJson(res, 200, { saved: true, draft: store.drafts[sessionUserKey] });
        }
        if (req.method === 'DELETE') {
          delete store.drafts[sessionUserKey];
          saveStore(store);
          return sendJson(res, 200, { deleted: true });
        }
      }

      if (url === '/api/nssap/submissions') {
        if (!sessionUser || !sessionUserKey) {
          return sendJson(res, 401, { error: 'Authentication required.' });
        }
        if (req.method === 'GET') {
          return sendJson(res, 200, { submissions: store.submissions[sessionUserKey] ?? [] });
        }
        if (req.method === 'POST') {
          const body = await readJsonBody(req);
          const rec = (body.submission && typeof body.submission === 'object') ? body.submission : body;
          const existing = store.submissions[sessionUserKey] ?? [];
          store.submissions[sessionUserKey] = [rec, ...existing];
          delete store.drafts[sessionUserKey];
          saveStore(store);
          return sendJson(res, 201, { saved: true, submissions: store.submissions[sessionUserKey] });
        }
      }

      return sendJson(res, 404, { error: 'Unknown NSSAP API route.' });
    } catch (err) {
      return sendJson(res, 500, { error: err instanceof Error ? err.message : 'Server error' });
    }
  });
}

export function nssapPortalPlugin(): Plugin {
  return {
    name: 'nssap-portal-auth-and-drafts',
    configureServer(server) {
      attachMiddleware(server.middlewares);
    },
    configurePreviewServer(server) {
      attachMiddleware(server.middlewares);
    },
  };
}
