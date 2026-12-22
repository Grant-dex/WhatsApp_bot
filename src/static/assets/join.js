'use strict';
(async () => {
  const token = location.hash.slice(1), who = document.getElementById('who'), f = document.getElementById('f'), err = document.getElementById('err');
  const r = await fetch('/api/auth/invite', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }) }), d = await r.json();
  if (!r.ok) { who.textContent = d.error; return; }
  who.textContent = `${d.inviter} 邀请你以“${d.role}”身份加入。`;
  f.hidden = false; f.email.focus();
  f.onsubmit = async e => {
    e.preventDefault(); err.textContent = ''; const b = f.querySelector('button'); b.disabled = true;
    const x = await fetch('/api/auth/join', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, email: f.email.value, password: f.password.value }) });
    if (x.ok) { location.href = '/'; return; }
    err.textContent = (await x.json()).error; b.disabled = false;
  };
})();
