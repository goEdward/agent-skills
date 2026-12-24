import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { chooseMcp, profileChoices, save } from './browser-preference.mjs';
import { readConfigPreference, userDataPaths } from './user-data.mjs';

function setup(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-preferences-'));
  t.after(() => fs.rmSync(home, { recursive: true, force: true }));
  return home;
}

test('MCP single, first choice, default, ask, pinned, disconnected and duplicate labels', () => {
  const names = ['Personal', 'Second'];
  assert.equal(chooseMcp(['Single']).action, 'default');
  assert.equal(chooseMcp(names).action, 'ask');
  assert.equal(chooseMcp(names, 'default').action, 'default');
  assert.equal(chooseMcp(['Single'], 'ask').action, 'ask');
  assert.deepEqual(chooseMcp(names, 'name:Second'), { action: 'target', name: 'Second' });
  assert.equal(chooseMcp(['Personal'], 'name:Second').action, 'stop');
  assert.equal(chooseMcp(['Second', 'Second'], 'name:Second').action, 'stop');
  assert.equal(chooseMcp([], 'default').action, 'stop');
  assert.throws(() => chooseMcp(['A\ntab list']));
});

test('save and clear only selected keys preserving legacy settings and CRLF', t => {
  const home = setup(t);
  const { dir, config } = userDataPaths(home);
  fs.mkdirSync(dir);
  const initial = '# note\r\nCUSTOM=keep\r\nWEB_ACCESS_CHROME_PROFILE=Profile 7\r\n';
  fs.writeFileSync(config, initial);
  save('mcp', 'name:Office $1', home);
  assert.equal(fs.readFileSync(config, 'utf8'), initial + 'WEB_ACCESS_MCP_BROWSER=name:Office $1\r\n');
  save('cdp', 'Profile 6', home);
  assert.equal(readConfigPreference('WEB_ACCESS_BROWSER_PROFILE', home), 'Profile 6');
  assert.equal(readConfigPreference('WEB_ACCESS_MCP_BROWSER', home), 'name:Office $1');
  save('cdp', 'clear', home);
  save('mcp', 'clear', home);
  for (const key of ['WEB_ACCESS_CHROME_PROFILE', 'WEB_ACCESS_BROWSER_PROFILE', 'WEB_ACCESS_MCP_BROWSER'])
    assert.equal(readConfigPreference(key, home), null);
  assert.equal(readConfigPreference('CUSTOM', home), 'keep');
  assert.throws(() => save('mcp', 'name:a\nKEY=value', home));
  assert.throws(() => save('cdp', '../unknown', home));
  fs.writeFileSync(config, 'WEB_ACCESS_MCP_BROWSER=ask\nWEB_ACCESS_MCP_BROWSER=default');
  assert.throws(() => save('mcp', 'default', home), /Duplicate/);
});

test('first save and profile list only return browser labels and directories', t => {
  const home = setup(t);
  save('mcp', 'ask', home);
  assert.equal(readConfigPreference('WEB_ACCESS_MCP_BROWSER', home), 'ask');
  fs.writeFileSync(path.join(home, 'Local State'), JSON.stringify({ profile: { info_cache: {
    Default: { name: 'One', user_name: 'private' }, 'Profile 3': { name: 'Other' }, '../unknown': {},
  } } }));
  assert.deepEqual(profileChoices('chrome', [{ id: 'chrome', devToolsPath: path.join(home, 'port') }]),
    [{ dir: 'Default', name: 'One' }, { dir: 'Profile 3', name: 'Other' }]);
});

test('save refuses to steal a lock even after a long pause', t => {
  const home = setup(t);
  const { dir, config } = userDataPaths(home);
  fs.mkdirSync(dir, { recursive: true });
  const lock = config + '.lock';

  // Fresh lock must fail with EEXIST
  fs.writeFileSync(lock, 'active');
  assert.throws(() => save('mcp', 'ask', home), { code: 'EEXIST' });

  // Age alone is not evidence of a dead owner
  const staleTime = new Date(Date.now() - 60000);
  fs.utimesSync(lock, staleTime, staleTime);
  assert.throws(() => save('mcp', 'ask', home), { code: 'EEXIST' });
  assert.equal(fs.readFileSync(lock, 'utf8'), 'active');
  fs.unlinkSync(lock);
  const res = save('mcp', 'ask', home);
  assert.equal(res.changed, true);
  assert.equal(readConfigPreference('WEB_ACCESS_MCP_BROWSER', home), 'ask');
  assert.equal(fs.existsSync(lock), false);
});
