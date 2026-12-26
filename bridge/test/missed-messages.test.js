'use strict';
// Runs the real bridge against a fake Baileys and a fake backend.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const BRIDGE = path.join(__dirname, '..');
const installed = fs.existsSync(path.join(BRIDGE, 'node_modules', 'express'));

const FAKE = `
import { EventEmitter } from 'events';
export const DisconnectReason = { loggedOut: 401 };
export const useMultiFileAuthState = async () => ({ state: {}, saveCreds() {} });
export const downloadMediaMessage = async m => { if (m.key.id === 'BROKEN') throw new Error('gone'); return Buffer.from('%PDF-1.7 demo'); };
export function makeWASocket() {
  const ev = new EventEmitter();
  setTimeout(() => {
    ev.emit('connection.update', { connection: 'open' });
    const now = Math.floor(Date.now() / 1000);
    const m = (id, text, ago, key = {}) => ({
      key: { id, remoteJid: '158392047712345@lid', remoteJidAlt: '971501234567@s.whatsapp.net', ...key },
      pushName: 'Omar', messageTimestamp: now - ago, message: { conversation: text },
    });
    ev.emit('messages.upsert', { type: 'append', messages: [
      m('NIGHT', 'Need 500 kW', 8 * 3600), m('MINE', 'Will check', 7 * 3600, { fromMe: true }),
      m('OLD', 'last year', 300 * 86400), m('GROUP', 'x', 5, { remoteJid: '1@g.us' })] });
    ev.emit('messages.upsert', { type: 'notify', messages: [m('LIVE', 'Any news?', 1)] });
    const file = id => ({ ...m(id, '', 0), message: { documentMessage: { mimetype: 'application/pdf', fileName: 'site plan.pdf', fileLength: 13 } } });
    ev.emit('messages.upsert', { type: 'notify', messages: [file('PDF'), file('BROKEN')] });
  }, 50);
  return { ev, user: { id: '1:1@s.whatsapp.net' } };
}
`;

/** A copy of the bridge whose Baileys is the fake above and whose other packages are the real ones. */
function sandbox() {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bridge-'));
    for (const f of ['index.js', 'package.json']) fs.copyFileSync(path.join(BRIDGE, f), path.join(dir, f));
    fs.cpSync(path.join(BRIDGE, 'lib'), path.join(dir, 'lib'), { recursive: true });
    fs.mkdirSync(path.join(dir, 'node_modules', '@whiskeysockets', 'baileys'), { recursive: true });
    for (const n of fs.readdirSync(path.join(BRIDGE, 'node_modules'))) {
        if (n !== '@whiskeysockets' && !n.startsWith('.')) fs.symlinkSync(path.join(BRIDGE, 'node_modules', n), path.join(dir, 'node_modules', n));
    }
    const fake = path.join(dir, 'node_modules', '@whiskeysockets', 'baileys');
    fs.writeFileSync(path.join(fake, 'package.json'), '{"name":"@whiskeysockets/baileys","type":"module","main":"index.js"}');
    fs.writeFileSync(path.join(fake, 'index.js'), FAKE);
    return dir;
}

test('messages sent while the computer was off are stored, in order, under the real number', { timeout: 30000, skip: installed ? false : 'run npm ci in bridge first' }, async () => {
    const dir = sandbox();
    const got = [];
    let refuse = 1; // the first attempt fails, as when the backend is restarting
    const api = http.createServer((req, res) => {
        let body = ''; req.on('data', c => { body += c; }); req.on('end', () => {
            if (!req.url.startsWith('/webhook/message') && !req.url.startsWith('/webhook/outgoing')) return res.end('{}');
            if (refuse-- > 0) return req.socket.destroy();
            got.push({ url: req.url, ...JSON.parse(body) }); res.end(JSON.stringify({ action: 'ignore' }));
        });
    });
    await new Promise(r => api.listen(0, '127.0.0.1', r));
    const child = spawn(process.execPath, [path.join(dir, 'index.js')], {
        env: { ...process.env, BRIDGE_PORT: '0', PYTHON_API: `http://127.0.0.1:${api.address().port}`, WHATSAPP_BOT_DATA_DIR: dir, MESSAGE_BATCH_MS: '200', WA_WEB_VERSION: '2.3000.1', HTTPS_PROXY: '', https_proxy: '' },
    });
    let log = ''; child.stdout.on('data', c => { log += c; }); child.stderr.on('data', c => { log += c; });
    try {
        for (let i = 0; i < 200 && got.length < 5; i++) await new Promise(r => setTimeout(r, 100));
        assert.deepEqual(got.map(m => m.msg_id), ['NIGHT', 'MINE', 'LIVE', 'PDF', 'BROKEN'], log);
        assert.deepEqual(got.map(m => m.from || m.to), Array(5).fill('971501234567'));
        assert.equal(got[0].name, 'Omar');
        assert.equal(got[0].lid, '158392047712345@lid');
        assert.equal(got[0].media, null);
        assert.equal(got[3].media.name, 'site plan.pdf');
        assert.match(got[3].media.file, /^[0-9a-f]{32}\.pdf$/);
        assert.equal(fs.readFileSync(path.join(dir, 'data', 'media', got[3].media.file), 'utf8'), '%PDF-1.7 demo');
        assert.deepEqual([got[4].media.error, got[4].media.file], ['failed', undefined]);
        assert.ok(Date.now() / 1000 - Number(got[0].timestamp) > 7 * 3600);
    } finally { child.kill('SIGKILL'); api.close(); fs.rmSync(dir, { recursive: true, force: true }); }
});
