// the Manuscript CMS — SPA front-end
// Single page app: router + fetch helpers + view renderers.
// Every data interaction goes through /api/v1/* endpoints.

const view = document.getElementById('view');
const navLinks = document.getElementById('nav-links');

let currentUser = null;

// ---------------------------------------------------------------------------
// Fetch helpers
// ---------------------------------------------------------------------------

async function apiGet(path) {
  const r = await fetch(path, { credentials: 'include' });
  if (!r.ok) throw await r.json().catch(() => ({ error: r.statusText }));
  return r.json();
}

async function apiSend(path, body, method = 'POST') {
  const r = await fetch(path, {
    method,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw data;
  return data;
}

function escape(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

// ---------------------------------------------------------------------------
// Auth state — fetched once at startup, refreshed on login/logout
// ---------------------------------------------------------------------------

async function refreshAuth() {
  try {
    currentUser = await apiGet('/api/v1/users/me');
  } catch (_) {
    currentUser = null;
  }
  renderNav();
}

function renderNav() {
  if (currentUser) {
    navLinks.innerHTML = `
      <a href="/post/new" data-link>New Post</a>
      <a href="/profile" data-link>${escape(currentUser.display_name || currentUser.username)}</a>
      ${currentUser.is_admin ? '<a href="/admin" data-link>Admin</a>' : ''}
      <a href="#" id="logout-link">Logout</a>
    `;
    document.getElementById('logout-link').addEventListener('click', async (e) => {
      e.preventDefault();
      await apiSend('/api/v1/auth/logout', {});
      await refreshAuth();
      navigate('/');
    });
  } else {
    navLinks.innerHTML = `
      <a href="/login" data-link>Login</a>
      <a href="/register" data-link>Register</a>
    `;
  }
}

// ---------------------------------------------------------------------------
// Router
// ---------------------------------------------------------------------------

const routes = [
  { re: /^\/$/,                        view: viewIndex },
  { re: /^\/search\/?$/,               view: viewSearch },
  { re: /^\/post\/new\/?$/,            view: viewNewPost },
  { re: /^\/post\/(\d+)\/?$/,          view: viewPost },
  { re: /^\/user\/([A-Za-z0-9_\-]+)\/?$/, view: viewUser },
  { re: /^\/login\/?$/,                view: viewLogin },
  { re: /^\/register\/?$/,             view: viewRegister },
  { re: /^\/profile\/?$/,              view: viewProfile },
  { re: /^\/admin\/?$/,                view: viewAdmin },
  { re: /^\/admin\/reports\/?$/,       view: viewAdminReports },
];

function navigate(path) {
  if (location.pathname + location.search !== path) {
    history.pushState({}, '', path);
  }
  router();
}

function router() {
  const path = location.pathname;
  for (const route of routes) {
    const m = path.match(route.re);
    if (m) {
      try {
        route.view(m, new URLSearchParams(location.search));
      } catch (err) {
        view.innerHTML = `<div class="card alert-error">Render error: ${escape(err.message || err)}</div>`;
      }
      return;
    }
  }
  view.innerHTML = `
    <div class="card" style="text-align:center;padding:3rem 1.5rem;">
      <h1 style="font-size:4rem;color:#1a1a2e;">404</h1>
      <h2 style="color:#555;">It's in the Dark Place.</h2>
      <p style="color:#777;max-width:480px;margin:0 auto 1rem;">
        The page you're looking for is a nightmare outside of logic.
      </p>
      <p style="color:#999;font-size:.85rem;font-style:italic;">— Alan Wake, manuscript page 42</p>
      <hr style="margin:2rem 0;">
      <a href="/" data-link class="btn btn-primary">Return to Bright Falls</a>
    </div>`;
}

// Intercept clicks on internal <a data-link> links → client-side nav
document.addEventListener('click', (e) => {
  const a = e.target.closest('a[data-link]');
  if (!a) return;
  const href = a.getAttribute('href');
  if (!href || href.startsWith('http')) return;
  e.preventDefault();
  navigate(href);
});

window.addEventListener('popstate', router);

// Nav search bar uses SPA navigation
document.getElementById('nav-search').addEventListener('submit', (e) => {
  e.preventDefault();
  const q = new FormData(e.target).get('q') || '';
  navigate('/search?q=' + encodeURIComponent(q));
});

// ---------------------------------------------------------------------------
// Views
// ---------------------------------------------------------------------------

async function viewIndex() {
  view.innerHTML = `
    <div class="card welcome">
      <h2>Welcome to Bright Falls</h2>
      <p>"Stephen King once wrote that nightmares exist outside of logic, and there's
        little fun to be had in explanations. They're antithetical to the poetry of fear."
        &mdash; Alan Wake</p>
      <p class="footnote">Powered by the Manuscript CMS &middot; Cauldron Lake servers &middot; KBF-AM 640</p>
    </div>
    <div id="post-list"><p style="color:#999;">Loading manuscript pages…</p></div>`;

  try {
    const posts = await apiGet('/api/v1/posts?limit=10');
    const list = document.getElementById('post-list');
    if (!posts.length) {
      list.innerHTML = `<div class="card"><p style="color:#666;">No posts yet — the well-lit room is quiet tonight.</p></div>`;
      return;
    }
    list.innerHTML = posts.map(p => `
      <div class="card">
        <h3 class="post-title"><a href="/post/${p.id}" data-link>${escape(p.title)}</a></h3>
        <p class="post-meta">${escape(p.author_display || p.author || p.author_username)} &middot; ${escape(p.category)} &middot; ${escape(p.created_at)}</p>
        <p>${escape((p.content || '').slice(0, 180))}${(p.content || '').length > 180 ? '…' : ''}</p>
        <a href="/post/${p.id}" data-link>Read more →</a>
      </div>`).join('');
  } catch (err) {
    document.getElementById('post-list').innerHTML =
      `<div class="card alert-error">${escape(err.error || 'Failed to load posts')}</div>`;
  }
}

async function viewSearch(_, params) {
  const q = params.get('q') || '';
  const category = params.get('category') || '';
  const sort = params.get('sort') || 'created_at';

  view.innerHTML = `
    <div class="card">
      <h2 style="margin-bottom:.2rem;">Search Posts</h2>
      <p style="color:#888;font-size:.85rem;font-style:italic;margin-bottom:1rem;">
        Search the manuscript pages scattered around Cauldron Lake.
      </p>
      <form id="search-form" style="display:flex;gap:.6rem;flex-wrap:wrap;">
        <input name="q" value="${escape(q)}" placeholder="Keywords… (try: 'departure', 'return')" style="flex:1;min-width:180px;">
        <select name="category" style="width:160px;">
          <option value="">All categories</option>
          ${['general', 'tech', 'news', 'tutorial'].map(c =>
            `<option value="${c}"${c === category ? ' selected' : ''}>${c[0].toUpperCase() + c.slice(1)}</option>`).join('')}
        </select>
        <select name="sort" style="width:140px;">
          ${[['created_at', 'Newest first'], ['views', 'Most viewed'], ['title', 'Alphabetical']].map(([v, l]) =>
            `<option value="${v}"${v === sort ? ' selected' : ''}>${l}</option>`).join('')}
        </select>
        <button type="submit" class="btn btn-primary">Search</button>
      </form>
    </div>
    <div id="search-results"></div>`;

  document.getElementById('search-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const qs = new URLSearchParams();
    for (const [k, v] of f.entries()) if (v) qs.set(k, v);
    navigate('/search?' + qs.toString());
  });

  if (!q) return;

  const results = document.getElementById('search-results');
  try {
    const qs = new URLSearchParams({ q, category, sort });
    const posts = await apiGet('/api/v1/posts/search?' + qs.toString());
    results.innerHTML = `
      <p style="margin-bottom:1rem;color:#555;">
        Results for: <strong>${escape(q)}</strong> (${posts.length} found)
      </p>
      ${posts.length === 0
        ? '<div class="card"><p style="color:#666;">No posts matched your query.</p></div>'
        : posts.map(p => `
          <div class="card">
            <h3 class="post-title"><a href="/post/${p.id}" data-link>${escape(p.title)}</a></h3>
            <p class="post-meta">${escape(p.author_display || p.author || p.author_username)} &middot; ${escape(p.category)} &middot; ${escape(p.created_at)}</p>
            <p>${escape((p.content || '').slice(0, 180))}${(p.content || '').length > 180 ? '…' : ''}</p>
          </div>`).join('')}`;
  } catch (err) {
    results.innerHTML = `<div class="card alert-error">${escape(err.error || 'Search failed')}</div>`;
  }
}

async function viewPost(m) {
  const postId = m[1];
  view.innerHTML = `<div class="card"><p style="color:#999;">Loading…</p></div>`;
  try {
    const [post, comments] = await Promise.all([
      apiGet(`/api/v1/posts/${postId}`),
      apiGet(`/api/v1/posts/${postId}/comments`),
    ]);

    view.innerHTML = `
      <div class="card">
        <h1>${escape(post.title)}</h1>
        <p class="post-meta">
          By <strong>${escape(post.author_display || post.author || post.author_username)}</strong>
          &middot; ${escape(post.category)} &middot; ${escape(post.created_at)}
          &middot; ${escape(post.views)} views
        </p>
        <div style="line-height:1.7;">${escape(post.content)}</div>
      </div>

      <div class="card">
        <h3>Comments (${comments.length})</h3>
        <div id="comments">
          ${comments.length === 0
            ? '<p style="color:#999;">No comments yet — the well-lit room is quiet tonight.</p>'
            : comments.map(c => `
              <div style="border-top:1px solid #eee;padding:.9rem 0;">
                <p style="font-size:.85rem;color:#777;margin-bottom:.4rem;">
                  <strong>${escape(c.author_name)}</strong> &middot; ${escape(c.created_at)}
                </p>
                <div class="comment-body">${escape(c.content)}</div>
              </div>`).join('')}
        </div>
      </div>

      <div class="card">
        <h3>Leave a Comment</h3>
        <form id="comment-form">
          ${currentUser ? '' : `
            <div class="field"><label>Name</label>
              <input name="name" placeholder="Your name" required></div>`}
          <div class="field"><label>Comment</label>
            <textarea name="content" rows="4" placeholder="Write your comment…" required></textarea></div>
          <button type="submit" class="btn btn-primary">Post Comment</button>
          <span id="comment-msg" style="margin-left:1rem;"></span>
        </form>
      </div>

      ${currentUser ? `
      <div class="card">
        <h3>Report this post</h3>
        <p style="color:#888;font-size:.85rem;margin-bottom:.6rem;">
          Send a report to the moderation team. Rich-text markup is supported in the description.
        </p>
        <form id="report-form">
          <div class="field"><label>Reason</label>
            <select name="reason">
              <option value="spam">Spam</option>
              <option value="abuse">Abuse</option>
              <option value="copyright">Copyright</option>
              <option value="other">Other</option>
            </select></div>
          <div class="field"><label>Description <span style="color:#999;">(rich text supported)</span></label>
            <textarea name="description" rows="3" placeholder="What's wrong with this post?"></textarea></div>
          <button type="submit" class="btn btn-danger">Submit Report</button>
          <span id="report-msg" style="margin-left:1rem;"></span>
        </form>
      </div>` : ''}`;

    document.getElementById('comment-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target));
      const msg = document.getElementById('comment-msg');
      try {
        await apiSend(`/api/v1/posts/${postId}/comments`, body);
        msg.innerHTML = '<span style="color:#065f46;">Comment posted.</span>';
        viewPost(m);  // refresh
      } catch (err) {
        msg.innerHTML = `<span style="color:#b91c1c;">${escape(err.error || 'Failed')}</span>`;
      }
    });

    const reportForm = document.getElementById('report-form');
    if (reportForm) {
      reportForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(e.target));
        body.target_post_id = parseInt(postId, 10);
        const msg = document.getElementById('report-msg');
        try {
          await apiSend('/api/v1/reports/submit', body);
          msg.innerHTML = '<span style="color:#065f46;">Report sent to moderators.</span>';
          reportForm.reset();
        } catch (err) {
          msg.innerHTML = `<span style="color:#b91c1c;">${escape(err.error || 'Failed')}</span>`;
        }
      });
    }

  } catch (err) {
    view.innerHTML = `<div class="card alert-error">${escape(err.error || 'Post not found')}</div>`;
  }
}

function viewNewPost() {
  if (!currentUser) {
    view.innerHTML = `<div class="card alert-error">You must be logged in to write a manuscript page.
      <br><a href="/login" data-link>Sign in</a>.</div>`;
    return;
  }
  view.innerHTML = `
    <div class="card" style="max-width:640px;margin:0 auto;">
      <h2 style="margin-bottom:.2rem;">New Post</h2>
      <p style="color:#888;font-size:.85rem;font-style:italic;margin-bottom:1.2rem;">
        Write your page. The lake is listening.
      </p>
      <form id="new-post-form">
        <div class="field"><label>Title</label>
          <input name="title" required maxlength="200"></div>
        <div class="field"><label>Category</label>
          <select name="category">
            <option value="general">General</option>
            <option value="tech">Tech</option>
            <option value="news">News</option>
            <option value="tutorial">Tutorial</option>
          </select></div>
        <div class="field"><label>Content</label>
          <textarea name="content" rows="10" required placeholder="A writer uses his imagination to create something new…"></textarea></div>
        <button type="submit" class="btn btn-primary">Publish</button>
        <span id="new-post-msg" style="margin-left:1rem;"></span>
      </form>
    </div>`;

  document.getElementById('new-post-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    const msg = document.getElementById('new-post-msg');
    try {
      const result = await apiSend('/api/v1/posts', body);
      navigate('/post/' + result.id);
    } catch (err) {
      msg.innerHTML = `<span style="color:#b91c1c;">${escape(err.error || 'Failed to publish')}</span>`;
    }
  });
}

async function viewUser(m) {
  const username = m[1];
  view.innerHTML = `<div class="card"><p style="color:#999;">Loading manuscript page…</p></div>`;
  try {
    const u = await apiGet('/api/v1/users/by-username/' + encodeURIComponent(username));
    const bioHtml = u.bio || '<em style="color:#999;">No bio yet.</em>';
    view.innerHTML = `
      <div class="card" style="max-width:640px;margin:0 auto;">
        <h2>${escape(u.display_name || u.username)}</h2>
        <p style="color:#888;font-size:.9rem;margin-bottom:1rem;">
          @${escape(u.username)} &middot; <em>${escape(u.role)}</em> &middot; member since ${escape(u.created_at)}
        </p>
        <h3 style="margin-bottom:.4rem;">Bio</h3>
        <div id="user-bio" class="user-bio" style="line-height:1.6;"></div>
      </div>`;
    document.getElementById('user-bio').innerHTML = bioHtml;
  } catch (err) {
    view.innerHTML = `<div class="card alert-error">${escape(err.error || 'User not found')}</div>`;
  }
}

function viewLogin(_, params) {
  if (currentUser) { navigate('/'); return; }
  const next = params.get('next') || '/';
  view.innerHTML = `
    <div class="card" style="max-width:420px;margin:2rem auto;">
      <h2 style="margin-bottom:.2rem;">Sign In</h2>
      <p style="color:#888;font-size:.85rem;font-style:italic;margin-bottom:1.2rem;">
        "Wake up, writer." &mdash; The Lady of the Light
      </p>
      <div id="login-error"></div>
      <form id="login-form">
        <div class="field"><label>Username</label>
          <input name="username" autocomplete="username" required></div>
        <div class="field"><label>Password</label>
          <input type="password" name="password" autocomplete="current-password" required></div>
        <button type="submit" class="btn btn-primary" style="width:100%;margin-top:.8rem;">Login</button>
      </form>
      <p style="margin-top:1rem;text-align:center;font-size:.9rem;">
        No account? <a href="/register" data-link>Register here</a>
      </p>
    </div>`;

  document.getElementById('login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    try {
      await apiSend('/api/v1/auth/login', body);
      await refreshAuth();
      navigate(next);
    } catch (err) {
      document.getElementById('login-error').innerHTML =
        `<div class="alert-error">${escape(err.error || 'Login failed')}</div>`;
    }
  });
}

function viewRegister() {
  if (currentUser) { navigate('/'); return; }
  view.innerHTML = `
    <div class="card" style="max-width:440px;margin:2rem auto;">
      <h2 style="margin-bottom:.2rem;">Create Account</h2>
      <p style="color:#888;font-size:.85rem;font-style:italic;margin-bottom:1.2rem;">
        Sign in at the Bright Falls Visitor Center &mdash; coffee is on Pat Maine.
      </p>
      <div id="register-error"></div>
      <form id="register-form">
        <div class="field"><label>Username</label>
          <input name="username" minlength="3" maxlength="30" required></div>
        <div class="field"><label>Display Name <span style="color:#999;">(optional)</span></label>
          <input name="display_name" maxlength="80"></div>
        <div class="field"><label>Email</label>
          <input type="email" name="email" required></div>
        <div class="field"><label>Password <span style="color:#999;">(min 8 chars)</span></label>
          <input type="password" name="password" minlength="8" required></div>
        <button type="submit" class="btn btn-primary" style="width:100%;margin-top:.8rem;">Create Account</button>
      </form>
      <p style="margin-top:1rem;text-align:center;font-size:.9rem;">
        Already have an account? <a href="/login" data-link>Sign in</a>
      </p>
    </div>`;

  document.getElementById('register-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    try {
      await apiSend('/api/v1/auth/register', body);
      await refreshAuth();
      navigate('/');
    } catch (err) {
      const errs = err.errors || [err.error || 'Registration failed'];
      document.getElementById('register-error').innerHTML =
        `<div class="alert-error"><ul style="margin-left:1rem;">${errs.map(e => `<li>${escape(e)}</li>`).join('')}</ul></div>`;
    }
  });
}

async function viewProfile() {
  if (!currentUser) { navigate('/login?next=' + encodeURIComponent('/profile')); return; }
  let me;
  try { me = await apiGet('/api/v1/users/me'); }
  catch { navigate('/login'); return; }

  view.innerHTML = `
    <div class="card" style="max-width:560px;margin:0 auto;">
      <h2 style="margin-bottom:1.2rem;">My Profile</h2>
      <div id="profile-msg"></div>
      <form id="profile-form">
        <div class="field"><label>Username <span style="color:#999;">(cannot change)</span></label>
          <input value="${escape(me.username)}" disabled style="background:#f0f0f0;"></div>
        <div class="field"><label>Display Name</label>
          <input name="display_name" value="${escape(me.display_name || '')}" maxlength="80"></div>
        <div class="field"><label>Email</label>
          <input type="email" name="email" value="${escape(me.email)}"></div>
        <div class="field"><label>Bio <span style="color:#999;">(a page from your manuscript)</span></label>
          <textarea name="bio" rows="4" placeholder="A writer uses his imagination to create something new…">${escape(me.bio || '')}</textarea></div>
        <button type="submit" class="btn btn-primary">Save Changes</button>
      </form>
      <hr style="margin:1.5rem 0;">
      <h3>API Key</h3>
      <code style="background:#f0f0f0;padding:.4rem .8rem;border-radius:4px;display:block;word-break:break-all;">${escape(me.api_key || 'No API key assigned')}</code>
      <p style="font-size:.82rem;color:#888;margin-top:.4rem;">
        Use this key in the <code>X-API-Key</code> header for programmatic access.
        Guard it like a manuscript page &mdash; you don't want it ending up in the Dark Place.
      </p>
    </div>`;

  document.getElementById('profile-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    const msg = document.getElementById('profile-msg');
    try {
      await apiSend('/api/v1/users/me/profile', body);
      msg.innerHTML = `<div class="alert-success">Profile updated.</div>`;
    } catch (err) {
      msg.innerHTML = `<div class="alert-error">${escape(err.error || 'Save failed')}</div>`;
    }
  });
}

async function viewAdmin() {
  if (!currentUser || !currentUser.is_admin) {
    view.innerHTML = `<div class="card alert-error">Forbidden — admin only.</div>`;
    return;
  }

  view.innerHTML = `
    <h2 style="margin-bottom:.2rem;">Administration</h2>
    <p style="color:#888;font-size:.85rem;font-style:italic;margin-bottom:1.5rem;">
      Bright Falls Sheriff's Station &mdash; back office. Mind the deer crossing.
    </p>
    <p style="margin-bottom:1.5rem;">
      <a href="/admin/reports" data-link class="btn btn-primary">Open Moderation Queue →</a>
    </p>
    <div id="stats-grid" class="stats-grid"></div>

    <div class="card">
      <h3>Log Viewer</h3>
      <form id="log-form" style="display:flex;gap:.6rem;flex-wrap:wrap;margin-bottom:1rem;">
        <select name="file" style="width:160px;">
          <option value="app.log">app.log</option>
          <option value="error.log">error.log</option>
          <option value="access.log">access.log</option>
        </select>
        <input name="search" placeholder="Search term…" style="flex:1;min-width:200px;">
        <button type="submit" class="btn btn-primary">View</button>
      </form>
      <pre id="log-output" class="console"></pre>
    </div>

    <div class="card">
      <h3>Activity Search</h3>
      <form id="act-form" style="display:flex;gap:.6rem;">
        <input name="display_name" placeholder="Display name…" style="flex:1;">
        <button type="submit" class="btn btn-primary">Search</button>
      </form>
      <pre id="act-output" style="background:#f5f5f5;padding:1rem;border-radius:4px;max-height:200px;overflow:auto;font-size:.8rem;margin-top:1rem;"></pre>
    </div>

    <div class="card">
      <h3>Network Diagnostics</h3>
      <form id="ping-form" style="display:flex;gap:.6rem;flex-wrap:wrap;align-items:flex-end;">
        <div><label>Host</label><input name="host" placeholder="8.8.8.8" style="width:200px;"></div>
        <div><label>Count</label><input name="count" value="4" style="width:70px;"></div>
        <button type="submit" class="btn btn-primary">Ping</button>
      </form>
      <pre id="ping-output" class="console" style="margin-top:1rem;max-height:200px;"></pre>
    </div>

    <div class="card">
      <h3>Database Backup</h3>
      <form id="backup-form" style="display:flex;gap:.6rem;align-items:flex-end;">
        <div style="flex:1;"><label>Label</label><input name="label" value="manual"></div>
        <button type="submit" class="btn btn-primary">Create Backup</button>
      </form>
      <p id="backup-msg" style="margin-top:.5rem;color:#666;font-size:.85rem;"></p>
    </div>`;

  try {
    const stats = await apiGet('/admin/stats');
    document.getElementById('stats-grid').innerHTML =
      [['Users', stats.users], ['Posts', stats.posts], ['Comments', stats.comments]]
        .map(([l, v]) => `<div class="card"><div class="stat-value">${v}</div><div class="stat-label">${l}</div></div>`)
        .join('');
  } catch (_) {
    document.getElementById('stats-grid').innerHTML =
      `<div class="card alert-error">Failed to load stats</div>`;
  }

  document.getElementById('log-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const qs = new URLSearchParams(new FormData(e.target)).toString();
    try {
      const d = await apiGet('/admin/logs?' + qs);
      document.getElementById('log-output').textContent = (d.lines || []).join('\n') || '(empty)';
    } catch (err) {
      document.getElementById('log-output').textContent = err.error || 'Failed';
    }
  });

  document.getElementById('act-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const qs = new URLSearchParams(new FormData(e.target)).toString();
    try {
      const d = await apiGet('/admin/activity/search?' + qs);
      document.getElementById('act-output').textContent = JSON.stringify(d.results, null, 2);
    } catch (err) {
      document.getElementById('act-output').textContent = err.error || 'Failed';
    }
  });

  document.getElementById('ping-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = new URLSearchParams(new FormData(e.target));
    try {
      const r = await fetch('/admin/diag/ping', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body,
      });
      const d = await r.json();
      document.getElementById('ping-output').textContent = d.output || d.error || '(empty)';
    } catch (err) {
      document.getElementById('ping-output').textContent = String(err);
    }
  });

  document.getElementById('backup-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = new URLSearchParams(new FormData(e.target));
    try {
      const r = await fetch('/admin/backup', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body,
      });
      const d = await r.json();
      document.getElementById('backup-msg').textContent = d.file ? `Backup written: ${d.file}` : (d.error || 'Failed');
    } catch (err) {
      document.getElementById('backup-msg').textContent = String(err);
    }
  });
}

async function viewAdminReports() {
  if (!currentUser || !currentUser.is_admin) {
    view.innerHTML = `<div class="card alert-error">Forbidden — admin only.</div>`;
    return;
  }
  view.innerHTML = `
    <h2 style="margin-bottom:.2rem;">Moderation Queue</h2>
    <p style="color:#888;font-size:.85rem;font-style:italic;margin-bottom:1.5rem;">
      User-submitted abuse reports. Descriptions support rich-text markup for moderator readability.
    </p>
    <p style="margin-bottom:1rem;"><a href="/admin" data-link>← back to admin dashboard</a></p>
    <div id="reports-list"><p style="color:#999;">Loading reports…</p></div>`;

  try {
    const reports = await apiGet('/api/v1/admin/reports');
    const list = document.getElementById('reports-list');
    if (!reports.length) {
      list.innerHTML = `<div class="card"><p style="color:#666;">No reports in the queue.</p></div>`;
      return;
    }
    list.innerHTML = reports.map(r => `
      <div class="card">
        <p class="post-meta">
          Report #${r.id} &middot; reporter: <strong>${escape(r.reporter_username || 'unknown')}</strong>
          &middot; post: ${r.target_post_id ? `<a href="/post/${r.target_post_id}" data-link>#${r.target_post_id}</a>` : 'n/a'}
          &middot; ${escape(r.created_at)} &middot; status: ${escape(r.status)}
        </p>
        <h3 style="margin-bottom:.4rem;">${escape(r.reason)}</h3>
        <div class="report-description">${r.description || '<em style="color:#999;">(no description)</em>'}</div>
      </div>`).join('');
  } catch (err) {
    document.getElementById('reports-list').innerHTML =
      `<div class="card alert-error">${escape(err.error || 'Failed to load reports')}</div>`;
  }
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

(async function boot() {
  await refreshAuth();
  router();
})();
