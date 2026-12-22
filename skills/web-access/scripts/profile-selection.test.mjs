import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  createProfileRouter,
  extractProfilePath,
  makeProfileSelectionConfig,
  profilePathMatches,
  profileSelectionKey,
  rankProfileContexts,
} from './profile-selection.mjs';

test('Profile Path 支持中英文页面标签', () => {
  assert.equal(
    extractProfilePath('Profile Path\t/Users/test/Chrome/Profile 8\n'),
    '/Users/test/Chrome/Profile 8'
  );
  assert.equal(
    extractProfilePath('个人资料路径\t/Users/test/Chrome/Profile 8\n'),
    '/Users/test/Chrome/Profile 8'
  );
});

test('Profile 目录匹配允许空格差异但不误匹配相邻编号', () => {
  assert.equal(profilePathMatches('/Users/test/Profile 8', 'Profile8'), true);
  assert.equal(profilePathMatches('/Users/test/Profile 8', 'Profile 8'), true);
  assert.equal(profilePathMatches('/Users/test/Profile 80', 'Profile8'), false);
});

test('配置包含正向与排除标签页锚点，并可感知配置变化', () => {
  const values = {
    WEB_ACCESS_BROWSER_PROFILE: 'Profile 8',
    WEB_ACCESS_CHROME_ANCHOR_URL: '',
    WEB_ACCESS_CHROME_ANCHOR_URLS: 'x.com, v2ex.com',
    WEB_ACCESS_CHROME_EXCLUDE_URLS: 'amazon.com, sellersprite.com',
  };
  const config = makeProfileSelectionConfig(key => values[key] || null);
  assert.deepEqual(config.anchorUrls, ['x.com', 'v2ex.com']);
  assert.deepEqual(config.excludeUrls, ['amazon.com', 'sellersprite.com']);
  assert.equal(profileSelectionKey(config), profileSelectionKey({ ...config }));
  values.WEB_ACCESS_BROWSER_PROFILE = 'Profile 6';
  assert.notEqual(profileSelectionKey(config), profileSelectionKey(makeProfileSelectionConfig(key => values[key] || null)));
});

test('按正向锚点、排除锚点和页面数排序候选上下文', () => {
  const stats = new Map([
    ['work', { positive: 0, negative: 2, pages: 5 }],
    ['target', { positive: 1, negative: 0, pages: 1 }],
    ['other', { positive: 0, negative: 0, pages: 2 }],
  ]);
  assert.deepEqual(rankProfileContexts(['work', 'other', 'target'], stats), ['target', 'other', 'work']);
});

test('CDP 断开时重置桥接页引用并将桥接页降级为可回收的 profile-probe', async () => {
  const managedTabs = new Map();
  let seq = 0;
  let persisted = 0;
  const infoChecks = [];
  const sendCDP = async (method, params = {}) => {
    if (method === 'Target.getTargets') {
      return {
        result: {
          targetInfos: [
            { targetId: 'existing-1', type: 'page', url: 'https://target.example/', browserContextId: 'ctx-target' },
          ],
        },
      };
    }
    if (method === 'Target.createTarget') {
      const targetId = `t-${++seq}`;
      return { result: { targetId } };
    }
    if (method === 'Target.getTargetInfo') {
      infoChecks.push(params.targetId);
      return { result: { targetInfo: { targetId: params.targetId, type: 'page', browserContextId: 'ctx-target' } } };
    }
    if (method === 'Runtime.evaluate') {
      return { result: { result: { value: 'Profile Path\t/fake/Chrome/Profile 8\n' } } };
    }
    return { result: {} };
  };

  const router = createProfileRouter({
    sendCDP,
    ensureSession: async id => `sid-${id}`,
    managedTabs,
    registerManagedTarget: (id, owner, kind = 'page') => managedTabs.set(id, { owner, kind, lastAccessed: Date.now() }),
    closeManagedTargets: async ids => { for (const id of ids) managedTabs.delete(id); },
    forgetSession: () => {},
    touchTab: () => {},
    persistManagedTabs: () => { persisted += 1; },
    readConfigPreference: key => (key === 'WEB_ACCESS_BROWSER_PROFILE' ? 'Profile 8' : null),
    getBrowserId: () => 'chrome',
    internalOwner: '__probe__',
  });

  await router.createTarget({ url: 'about:blank', background: true });
  const bridgeEntry = [...managedTabs.entries()].find(([, v]) => v.kind === 'profile-bridge');
  assert.ok(bridgeEntry, '应保留 profile-bridge');
  const [bridgeId] = bridgeEntry;

  router.reset('CDP 已断开');
  assert.equal(managedTabs.get(bridgeId)?.kind, 'profile-probe');
  assert.ok(persisted >= 1);

  // 重连后的下一次 createTarget 不应再检查旧桥接页，而是重新探测创建新桥接页
  infoChecks.length = 0;
  await router.createTarget({ url: 'about:blank', background: true });
  assert.ok(!infoChecks.includes(bridgeId));
});
