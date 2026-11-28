(function () {
  const TOKEN_KEY = "skybound_token";
  const USER_KEY = "skybound_user";

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function getApiBase() {
    return (window.SKYBOUND_API_URL || "http://localhost:8081").replace(/\/+$/, "");
  }

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || "";
  }

  function setAuth(token, user) {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  }

  function clearAuth() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }

  function getUser() {
    try {
      return JSON.parse(localStorage.getItem(USER_KEY) || "null");
    } catch {
      return null;
    }
  }

  async function apiRequest(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    const token = getToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }

    let cleanPath = path;
    if (cleanPath.startsWith("/api/")) {
      const [base, query] = cleanPath.split("?");
      cleanPath = (base.endsWith("/") ? base : `${base}/`) + (query ? `?${query}` : "");
    }

    const res = await fetch(`${getApiBase()}${cleanPath}`, {
      method: options.method || "GET",
      headers,
      body: options.body ? JSON.stringify(options.body) : undefined,
    });

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `Request failed (${res.status})`);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  async function syncSession() {
    if (!getToken()) return null;
    try {
      const data = await apiRequest("/api/auth/me");
      setAuth(getToken(), data.user);
      return data.user;
    } catch {
      clearAuth();
      return null;
    }
  }

  async function logout(redirectTo = "/index.html") {
    try {
      if (getToken()) {
        await apiRequest("/api/auth/logout", { method: "POST" });
      }
    } catch {
      // Ignore network errors on logout
    }
    clearAuth();
    window.location.href = redirectTo;
  }

  function renderNavbar(active) {
    const nav = document.getElementById("skybound-nav");
    if (!nav) return;
    const user = getUser();
    const linkClass = (name) =>
      active === name
        ? "font-['Space_Grotesk'] text-sm tracking-widest uppercase text-[#6366f1] border-b-2 border-[#6366f1] pb-1 font-bold transition-all no-underline"
        : "font-['Space_Grotesk'] text-sm tracking-widest uppercase text-white/60 hover:text-white pb-1 font-bold transition-all no-underline";

    nav.innerHTML = `
      <div class="flex items-center gap-2">
        <a href="/index.html" class="text-2xl font-bold tracking-tighter text-[#6366f1] font-['Space_Grotesk'] no-underline">SKYBOUND</a>
      </div>
      <div class="hidden md:flex items-center gap-8">
        <a class="${linkClass('home')}" href="/index.html">Home</a>
        <a class="${linkClass('search')}" href="/search.html">Flights</a>
        <a class="${linkClass('about')}" href="/about.html">About</a>
        <a class="${linkClass('contact')}" href="/contact.html">Contact</a>
        ${user ? `<a class="${linkClass('my_bookings')}" href="/my-bookings.html">My Bookings</a>` : ""}
        ${user && user.is_staff ? `<a class="${linkClass('admin')}" href="/admin/dashboard.html">Admin Dashboard</a>` : ""}
      </div>
      <div class="flex items-center gap-4">
        ${
          user
            ? `<div class="flex items-center gap-3">
                 <span class="text-xs font-bold text-slate-400 uppercase tracking-widest hidden lg:block">${escapeHtml(user.username)}</span>
                 <button id="nav-logout-btn" type="button" title="Logout" class="p-2 hover:bg-white/10 rounded-full transition-all text-slate-400 hover:text-rose-400">
                   <span class="material-symbols-outlined">logout</span>
                 </button>
               </div>`
            : `<a href="/login.html" class="text-sm font-bold text-white/60 hover:text-white uppercase tracking-widest no-underline">Login</a>
               <a href="/register.html" class="bg-[#6366f1] text-white px-5 py-2 rounded-full text-sm font-bold uppercase tracking-widest hover:bg-indigo-500 transition-all no-underline">Join</a>`
        }
      </div>
    `;
    const btn = document.getElementById("nav-logout-btn");
    if (btn) btn.addEventListener("click", () => logout("/index.html"));
  }

  function renderAdminShell(active) {
    const header = document.getElementById("admin-header");
    const sidebar = document.getElementById("admin-sidebar");
    const user = getUser();
    const navCls = (name) =>
      active === name
        ? "px-5 py-2.5 rounded-full text-xs font-bold tracking-widest uppercase text-cyan-950 bg-cyan-400 no-underline flex items-center gap-2"
        : "px-5 py-2.5 rounded-full text-xs font-bold tracking-widest uppercase text-white/60 hover:text-white no-underline flex items-center gap-2";

    if (header) {
      header.innerHTML = `
        <a href="/index.html" class="text-2xl font-bold tracking-tighter text-cyan-400 font-['Space_Grotesk'] no-underline">SKYBOUND ADMIN</a>
        <nav class="hidden md:flex items-center gap-2 p-1.5 bg-black/40 rounded-full border border-white/10">
          <a class="${navCls('dashboard')}" href="/admin/dashboard.html">Operations</a>
          <a class="${navCls('fleet')}" href="/admin/fleet.html">Fleet</a>
          <a class="${navCls('bookings')}" href="/admin/bookings.html">Reservations</a>
          <a class="${navCls('users')}" href="/admin/users.html">Users</a>
          <a class="${navCls('messages')}" href="/admin/messages.html">Messages</a>
          <a class="px-5 py-2.5 rounded-full text-xs font-bold tracking-widest uppercase text-white/40 hover:text-white no-underline" href="/index.html">Portal</a>
        </nav>
        <div class="flex items-center gap-3">
          <span class="text-[10px] font-black text-slate-400 uppercase tracking-widest">${escapeHtml(user ? user.username : "")}</span>
          <button id="admin-logout-btn" type="button" class="p-2 hover:bg-white/10 rounded-full text-slate-400 hover:text-rose-400">
            <span class="material-symbols-outlined">logout</span>
          </button>
        </div>
      `;
      const btn = document.getElementById("admin-logout-btn");
      if (btn) btn.addEventListener("click", () => logout("/login.html"));
    }

    if (sidebar) {
      const sideCls = (name) =>
        active === name
          ? "flex items-center gap-4 p-4 rounded-2xl bg-cyan-400/10 text-cyan-400 border border-cyan-400/20 font-bold no-underline text-xs uppercase tracking-widest"
          : "flex items-center gap-4 p-4 rounded-2xl text-white/40 hover:bg-white/5 hover:text-white font-bold no-underline text-xs uppercase tracking-widest";
      sidebar.innerHTML = `
        <div class="flex flex-col gap-3">
          <p class="text-[10px] font-black text-slate-600 uppercase tracking-[0.3em] mb-2 px-3">Main Terminal</p>
          <a class="${sideCls('dashboard')}" href="/admin/dashboard.html">Operations</a>
          <a class="${sideCls('fleet')}" href="/admin/fleet.html">Fleet Mgmt</a>
          <a class="${sideCls('bookings')}" href="/admin/bookings.html">Reservations</a>
          <a class="${sideCls('users')}" href="/admin/users.html">User Access</a>
          <a class="${sideCls('messages')}" href="/admin/messages.html">Messages</a>
        </div>
      `;
    }
  }

  async function requireAuth(adminOnly = false) {
    const user = await syncSession();
    if (!user) {
      window.location.href = "/login.html";
      return null;
    }
    if (adminOnly && !user.is_staff) {
      window.location.href = "/index.html";
      return null;
    }
    return user;
  }

  window.SkyBound = {
    escapeHtml,
    apiRequest,
    setAuth,
    clearAuth,
    getUser,
    getToken,
    syncSession,
    logout,
    renderNavbar,
    renderAdminShell,
    requireAuth,
  };
})();
