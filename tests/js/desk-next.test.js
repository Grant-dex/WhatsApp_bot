'use strict';

// “看下一位”要顺着列表走，不能在前两位之间来回跳。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'static', 'assets', 'app-desk.js'), 'utf8');
const nextAfter = new Function(source.match(/function nextAfter[\s\S]*?\n}/)[0] + '\nreturn nextAfter;')();

test('skipping visits every customer once before starting over', () => {
    const ids = [1, 3, 2, 12, 11];
    const seen = [];
    for (let cid = 1, n = 0; n < ids.length; n++) { seen.push(cid); cid = nextAfter(ids, cid, 0); }
    assert.deepEqual(seen, ids);
    assert.equal(nextAfter(ids, 11, 4), 1);
});

test('after a reply the list closes up and we continue from the same place', () => {
    assert.equal(nextAfter([1, 3, 12, 11], 2, 2), 12);
    assert.equal(nextAfter([1, 3], 11, 2), 1);
});

test('nobody else left', () => {
    assert.equal(nextAfter([7], 7, 0), undefined);
    assert.equal(nextAfter([], 7, 0), undefined);
});
