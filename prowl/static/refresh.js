// Keep one state request in flight and refresh immediately when a hidden tab returns.
function watchState(load, live) {
  let timer, busy = false, again = false;
  async function refresh() {
    clearTimeout(timer);
    if (busy) { again = true; return; }
    busy = true;
    try { await load(); }
    finally {
      busy = false;
      if (again) { again = false; void refresh(); }
      else if (live && !document.hidden) timer = setTimeout(refresh, 1500);
    }
  }
  if (live) document.addEventListener("visibilitychange", () => {
    clearTimeout(timer);
    if (!document.hidden) void refresh();
  });
  return refresh;
}

// Ignore a slow response for an earlier selection. Static recordings are immutable.
function runLoader(fetchRun, apply, fail, recorded = false) {
  const cache = new Map();
  let current = null, request;
  return async (session, force = false) => {
    const key = session && JSON.stringify([session.id, session.revision]);
    if (!force && key === current) return;
    current = key;
    request?.abort();
    const controller = new AbortController();
    request = controller;
    if (!session) { apply(null); return; }
    try {
      const data = cache.get(key) || await fetchRun(session.id, controller.signal);
      if (controller.signal.aborted) return;
      if (recorded) cache.set(key, data);
      apply(data);
    } catch (error) {
      if (controller.signal.aborted) return;
      current = null;
      fail(error);
    }
  };
}

// Trace records and receipts can contain user-controlled strings.
function githubUrl(value) {
  if (typeof value !== "string") return "";
  try {
    const url = new URL(value);
    return url.origin === "https://github.com" && !url.username && !url.password ? url.href : "";
  } catch {
    return "";
  }
}
