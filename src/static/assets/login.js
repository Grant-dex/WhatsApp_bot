(() => {
  const $ = (id) => document.getElementById(id);
  const err = $('err'), form = $('form'), submit = $('submit');
  const tabLogin = $('tab-login'), tabReg = $('tab-register');
  const confirmWrap = $('confirm-wrap'), hint = $('mode-hint');

  let mode = 'login';          // login | register | bootstrap
  let codeRequired = false;
  // 邀请链接：/login?invite=XXXX 自动切到注册并填好邀请码
  const inviteCode = new URLSearchParams(location.search).get('invite') || '';
  function safeNextPath(raw) {
    if (!raw || typeof raw !== 'string') return '/';
    const trimmed = raw.trim();
    // Only allow same-origin relative paths starting with a single '/'.
    if (!trimmed.startsWith('/') || trimmed.startsWith('//') || trimmed.startsWith('/\\')) {
      return '/';
    }
    try {
      const parsed = new URL(trimmed, location.origin);
      if (parsed.origin !== location.origin) return '/';
      return parsed.pathname + parsed.search + parsed.hash;
    } catch (_) {
      return '/';
    }
  }
  const next = safeNextPath(new URLSearchParams(location.search).get('next'));

  function showError(msg) {
    err.textContent = msg;
    err.classList.add('show');
  }
  function clearError() { err.classList.remove('show'); }

  function render() {
    const isLogin = mode === 'login';
    tabLogin.classList.toggle('on', isLogin);
    tabReg.classList.toggle('on', !isLogin);
    confirmWrap.style.display = isLogin ? 'none' : 'block';
    document.getElementById('code-wrap').style.display =
      (!isLogin && codeRequired) ? 'block' : 'none';
    submit.textContent = isLogin ? '登录'
      : (mode === 'bootstrap' ? '创建管理员账号' : '创建账号');
    $('password').setAttribute('autocomplete', isLogin ? 'current-password' : 'new-password');
    hint.style.display = mode === 'bootstrap' ? 'block' : 'none';
    if (mode === 'bootstrap') {
      hint.textContent = '首次使用：这个账号将接管当前 data/ 目录里已有的数据。';
      tabReg.style.display = 'none';
      tabLogin.style.display = 'none';
    }
    clearError();
  }

  async function boot() {
    try {
      const r = await fetch('/api/auth/status', { credentials: 'same-origin' });
      const s = await r.json();
      codeRequired = !!s.signup_code_required;
      if (!s.has_users) { mode = 'bootstrap'; }
      else if (!s.allow_signup) { tabReg.style.display = 'none'; }
      else if (inviteCode) { mode = 'register'; }
      if (s.authed) { location.replace(next); return; }
    } catch (e) { /* 离线时按登录处理 */ }
    render();
    if (inviteCode) {
      const el = $('code');
      if (el) { el.value = inviteCode; }
      $('email').focus();
    }
  }

  tabLogin.addEventListener('click', () => { mode = 'login'; render(); });
  tabReg.addEventListener('click', () => { mode = 'register'; render(); });

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    clearError();
    const email = $('email').value.trim();
    const password = $('password').value;

    if (mode !== 'login') {
      if (password.length < 8) return showError('密码至少 8 位');
      if (password !== $('confirm').value) return showError('两次输入的密码不一致');
    }

    if (mode === 'register' && codeRequired && !$('code').value.trim()) {
      return showError('请输入邀请码');
    }

    const url = mode === 'login' ? '/api/auth/login'
              : mode === 'bootstrap' ? '/api/auth/bootstrap'
              : '/api/auth/register';

    submit.disabled = true;
    const old = submit.textContent;
    submit.textContent = '处理中…';
    try {
      const r = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ email, password, code: $('code').value.trim() })
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error || `请求失败 (${r.status})`);
      location.replace(next);
    } catch (e) {
      showError(e.message || '网络错误，请重试');
      submit.disabled = false;
      submit.textContent = old;
    }
  });

  boot();
})();
