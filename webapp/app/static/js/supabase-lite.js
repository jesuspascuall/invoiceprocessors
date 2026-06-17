const STORAGE_PREFIX = 'sb-lite-session';
const TOKEN_REFRESH_MARGIN = 30; // segundos
const GLOBAL_I18N = (typeof window !== 'undefined' && window.APP_I18N) ? window.APP_I18N : null;
const SUPABASE_I18N = (GLOBAL_I18N && GLOBAL_I18N.supabase) || {};
const supabaseText = (key, fallback) => SUPABASE_I18N[key] || fallback;

function nowSeconds() {
  return Math.floor(Date.now() / 1000);
}

function normalizeBaseUrl(url) {
  if (!url) {
    throw new Error(supabaseText('url_required', 'Supabase URL requerido'));
  }
  return String(url).replace(/\/$/, '');
}

function readStoredSession(storageKey) {
  if (typeof window === 'undefined' || !window.localStorage) {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(storageKey);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw);
    return parsed?.session ?? parsed?.currentSession ?? null;
  } catch (err) {
    return null;
  }
}

function persistSession(storageKey, session) {
  if (typeof window === 'undefined' || !window.localStorage) {
    return;
  }
  try {
    if (!session) {
      window.localStorage.removeItem(storageKey);
      return;
    }
    window.localStorage.setItem(storageKey, JSON.stringify({ session }));
  } catch (err) {
    /* ignore quota errors */
  }
}

function parseAuthFragment(fragment) {
  if (!fragment) {
    return null;
  }
  const raw = fragment.startsWith('#') || fragment.startsWith('?')
    ? fragment.slice(1)
    : fragment;
  if (!raw) {
    return null;
  }
  const params = new URLSearchParams(raw);
  const data = {};
  params.forEach((value, key) => {
    data[key] = value;
  });
  return data;
}

function buildSessionFromPayload(payload) {
  if (!payload) {
    return null;
  }
  if (payload.session) {
    const session = { ...payload.session };
    if (!session.expires_at && session.expires_in) {
      session.expires_at = nowSeconds() + Number(session.expires_in);
    }
    return session;
  }
  if (payload.access_token) {
    const expiresIn = Number(payload.expires_in ?? 3600);
    return {
      access_token: payload.access_token,
      refresh_token: payload.refresh_token ?? null,
      token_type: payload.token_type ?? 'bearer',
      expires_in: expiresIn,
      expires_at: payload.expires_at ?? (nowSeconds() + expiresIn),
      user: payload.user ?? null,
    };
  }
  return null;
}

function createError(message, status) {
  const err = new Error(message || supabaseText('request_failed', 'Solicitud fallida'));
  if (status) {
    err.status = status;
  }
  return err;
}

export function createSupabaseClient(url, anonKey) {
  const baseUrl = normalizeBaseUrl(url);
  const apiKey = anonKey || '';
  const storageKey = `${STORAGE_PREFIX}:${btoa(baseUrl).replace(/=+$/g, '')}`;
  const listeners = new Set();
  let session = readStoredSession(storageKey);

  function notify(eventName) {
    listeners.forEach((cb) => {
      try {
        cb(eventName, { session });
      } catch (err) {/* ignore listener errors */ }
    });
  }

  function setSession(next, eventName) {
    session = next || null;
    persistSession(storageKey, session);
    const evt = eventName || (session ? 'SIGNED_IN' : 'SIGNED_OUT');
    notify(evt);
  }

  async function request(path, { method = 'GET', body, token, headers } = {}) {
    const target = `${baseUrl}${path}`;
    const finalHeaders = new Headers(headers || {});
    finalHeaders.set('apikey', apiKey);
    if (token) {
      finalHeaders.set('Authorization', `Bearer ${token}`);
    } else if (session?.access_token) {
      finalHeaders.set('Authorization', `Bearer ${session.access_token}`);
    }
    let payload;
    if (body !== undefined) {
      finalHeaders.set('Content-Type', 'application/json');
      payload = JSON.stringify(body);
    }
    const resp = await fetch(target, {
      method,
      headers: finalHeaders,
      body: payload,
      credentials: 'omit',
    });
    let data = null;
    try {
      data = await resp.json();
    } catch (err) {
      data = null;
    }
    if (!resp.ok) {
      const message = data?.error_description || data?.error || data?.message || resp.statusText;
      throw createError(message, resp.status);
    }
    return data;
  }

  function isSessionStale(current) {
    if (!current || !current.expires_at) {
      return false;
    }
    return (current.expires_at - TOKEN_REFRESH_MARGIN) <= nowSeconds();
  }

  async function refreshSession() {
    if (!session || !session.refresh_token) {
      return session;
    }
    try {
      const data = await request('/auth/v1/token?grant_type=refresh_token', {
        method: 'POST',
        body: { refresh_token: session.refresh_token },
      });
      const nextSession = buildSessionFromPayload(data);
      if (nextSession) {
        // Keep the refresh token if the response doesn't include it
        if (!nextSession.refresh_token) {
          nextSession.refresh_token = session.refresh_token;
        }
        setSession(nextSession, 'TOKEN_REFRESHED');
      }
      return session;
    } catch (err) {
      setSession(null, 'SIGNED_OUT');
      return null;
    }
  }

  async function ensureSessionFresh() {
    if (!session) {
      return null;
    }
    if (!isSessionStale(session)) {
      return session;
    }
    return await refreshSession();
  }

  async function signInWithPassword({ email, password }) {
    try {
      const data = await request('/auth/v1/token?grant_type=password', {
        method: 'POST',
        body: { email, password },
      });
      const nextSession = buildSessionFromPayload(data);
      setSession(nextSession, 'SIGNED_IN');
      return { data: { user: nextSession?.user ?? null, session: nextSession }, error: null };
    } catch (error) {
      return { data: { user: null, session: null }, error };
    }
  }

  async function signUp({ email, password, options }) {
    try {
      const body = { email, password };
      if (options && options.emailRedirectTo) {
        body.data = body.data || {};
        body.redirect_to = options.emailRedirectTo;
      }
      const data = await request('/auth/v1/signup', {
        method: 'POST',
        body,
      });
      const nextSession = buildSessionFromPayload(data);
      if (nextSession) {
        setSession(nextSession, 'SIGNED_IN');
      } else {
        setSession(null, 'SIGNED_OUT');
      }
      return {
        data: {
          user: data?.user ?? nextSession?.user ?? null,
          session: nextSession ?? null,
        },
        error: null,
      };
    } catch (error) {
      return { data: { user: null, session: null }, error };
    }
  }

  async function signOut({ scope } = {}) {
    const current = session;
    if (scope !== 'local' && current?.access_token) {
      try {
        await request('/auth/v1/logout', {
          method: 'POST',
          token: current.access_token,
        });
      } catch (err) {
        // Ignore logout errors so local session cleanup still runs
      }
    }
    setSession(null, 'SIGNED_OUT');
    return { error: null };
  }

  async function getSession() {
    await ensureSessionFresh();
    return { data: { session }, error: null };
  }

  function onAuthStateChange(callback) {
    if (typeof callback !== 'function') {
      return { data: { subscription: { unsubscribe() { } } }, error: null };
    }
    listeners.add(callback);
    return {
      data: {
        subscription: {
          unsubscribe() {
            listeners.delete(callback);
          },
        },
      },
      error: null,
    };
  }

  function signInWithOAuth({ provider, options } = {}) {
    if (!provider) {
      return Promise.resolve({ data: null, error: createError('Proveedor requerido') });
    }
    const redirectTo = options?.redirectTo || window.location.href;
    const urlObject = new URL(`${baseUrl}/auth/v1/authorize`);
    urlObject.searchParams.set('provider', provider);
    urlObject.searchParams.set('redirect_to', redirectTo);
    if (options?.scopes) {
      urlObject.searchParams.set('scopes', options.scopes);
    }
    const extra = options?.queryParams || {};
    Object.entries(extra).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        urlObject.searchParams.set(key, value);
      }
    });
    window.location.assign(urlObject.toString());
    return Promise.resolve({ data: { provider }, error: null });
  }

  async function resetPasswordForEmail(email, options = {}) {
    try {
      const body = { email };
      if (options.redirectTo) {
        body.redirect_to = options.redirectTo;
      }
      await request('/auth/v1/recover', {
        method: 'POST',
        body,
      });
      return { data: {}, error: null };
    } catch (error) {
      return { data: {}, error };
    }
  }

  async function updateUser(attributes) {
    try {
      if (!session || !session.access_token) {
        throw createError(supabaseText('no_session', 'No active session'));
      }
      const data = await request('/auth/v1/user', {
        method: 'PUT',
        body: attributes,
        token: session.access_token,
      });
      // Update user in current session if response includes user data
      if (data && data.email) {
        const updatedSession = { ...session, user: data };
        setSession(updatedSession, 'USER_UPDATED');
      }
      return { data: { user: data }, error: null };
    } catch (error) {
      return { data: { user: null }, error };
    }
  }

  async function importSessionFromFragment(fragment) {
    const parsed = parseAuthFragment(fragment);
    if (!parsed || !parsed.access_token) {
      return { data: { session: null }, error: createError('missing_token') };
    }
    const expiresIn = parsed.expires_in ? Number(parsed.expires_in) : 3600;
    let user = null;
    try {
      user = await request('/auth/v1/user', { token: parsed.access_token });
    } catch (err) {
      user = null;
    }
    const payload = {
      access_token: parsed.access_token,
      refresh_token: parsed.refresh_token || null,
      token_type: parsed.token_type || 'bearer',
      expires_in: expiresIn,
      expires_at: parsed.expires_at ? Number(parsed.expires_at) : (nowSeconds() + expiresIn),
      user,
    };
    const nextSession = buildSessionFromPayload(payload);
    setSession(nextSession, 'SIGNED_IN');
    return { data: { session: nextSession }, error: null };
  }

  return {
    auth: {
      getSession,
      signInWithPassword,
      signInWithOAuth,
      signUp,
      signOut,
      onAuthStateChange,
      resetPasswordForEmail,
      updateUser,
      importSessionFromURL: importSessionFromFragment,
    },
  };
}

export const createClient = createSupabaseClient;

if (typeof window !== 'undefined') {
  window.SupabaseLite = { createSupabaseClient, createClient: createSupabaseClient };
}
