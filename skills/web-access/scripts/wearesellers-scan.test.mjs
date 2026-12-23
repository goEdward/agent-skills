import test from 'node:test';
import assert from 'node:assert/strict';

import {
  parseCliArgs,
  parseSearchResultHtml,
  parseQuestionStaticHtml,
  scorePostQuality,
  selectL2Targets,
  buildBalancedSelection,
  probeQueries
} from './wearesellers-scan.mjs';

test('parseSearchResultHtml extracts url, metadata, and cleans entities', () => {
  const sampleHtml = `
  <div id="search_ajax">
    <div class="aw-item active aw-user-detail-box">
      <p class="aw-title">
        <a href="https://www.wearesellers.com/question/124313" target="_blank">2026年小批量测试&amp;精铺复盘</a>
      </p>
      <p class="aw-text-color-666">
        <i class="icon icon-reply"></i> 12 个回复 • 88 人关注 • 4200 次浏览 • 发布于 2026-09-08 12:00
      </p>
    </div>
  </div>`;

  const rows = parseSearchResultHtml(sampleHtml, '精铺');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].id, '124313');
  assert.equal(rows[0].title, '2026年小批量测试&精铺复盘');
  assert.equal(rows[0].replies, 12);
  assert.equal(rows[0].followers, 88);
  assert.equal(rows[0].views, 4200);
  assert.equal(rows[0].date, '2026-09-08');
  assert.deepEqual(rows[0].keywords, ['精铺']);
});

test('parseQuestionStaticHtml handles nested divs inside markitup-box and detects login walls', () => {
  const detailHtml = `
  <html><body>
    <div class="aw-question-detail">
      <h1>2026小卖家精铺实盘复盘</h1>
      <div class="content markitup-box">
        <p>第一批发货50pcs，成本20元，ACoS控制在15%。</p>
        <div class="nested-quote"><p>嵌套内容不能提前截断，毛利率22%。</p></div>
        <p>总结：必须严控退货率。</p>
      </div>
      <span>12 个回复</span>
    </div>
  </body></html>`;

  const parsed = parseQuestionStaticHtml(detailHtml);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.repliesOnPage, 12);
  assert.equal(parsed.hasStaticAnswers, false);
  assert.match(parsed.opBody, /嵌套内容不能提前截断/);
  assert.match(parsed.opBody, /严控退货率/);

  const wall = parseQuestionStaticHtml('<html><body><form action="/account/login">请先登录</form></body></html>');
  assert.equal(wall.ok, false);
  assert.equal(wall.reason, 'login_wall');
});

test('scorePostQuality rewards low-reply high-substance posts as hidden gems and penalizes ad/low-effort posts', () => {
  const nowMs = Date.parse('2026-12-08T00:00:00Z');
  const gemPost = {
    id: '20001',
    title: '2026年精铺小卖家真实复盘：10个SKU测款成本与利润表拆解',
    opBody:
      '过去6个月我们小团队实操精铺测款，累计上了10款产品，每款首批备货80pcs，单品采购成本25元，头程美森18元/kg。' +
      '测试周期定死30天，ACoS超过18%或CVR低于6%就果断清货止损。最终跑出来3款稳定盈利SKU，月回款9w元，净利率17%，退货率控制在4%以内。' +
      '详细避坑总结如下：第一，不要在红海标品里死磕大词；第二，前期控制总预算在5000元以内，确保亏光也不影响现金流周转；' +
      '第三，利用Vine和基础A+稳住转化率，不要盲目追求爆单导致蜜月期断货。以下是每个月的费用拆解和复盘数据，供同行参考。',
    replies: 4,
    followers: 65,
    views: 3100,
    date: '2026-11-10'
  };

  const lowEffortPost = {
    id: '20002',
    title: '小白求助，精铺怎么做？加微信交流',
    opBody: '刚入行，求大佬带带，有代运营合作或清货渠道的加微。',
    replies: 3,
    followers: 1,
    views: 500,
    date: '2026-11-10'
  };

  const gemScore = scorePostQuality(gemPost, { nowMs, lowReplyThreshold: 15 });
  const lowScore = scorePostQuality(lowEffortPost, { nowMs, lowReplyThreshold: 15 });

  assert.equal(gemScore.isHiddenGem, true);
  assert.ok(gemScore.qualityScore >= 60, `Expected gemScore >= 60, got ${gemScore.qualityScore}`);
  assert.equal(lowScore.isHiddenGem, false);
  assert.ok(gemScore.qualityScore > lowScore.qualityScore + 40);
});

test('buildBalancedSelection combines hot threads (~60%) and hidden gems (~40%) without duplicates', () => {
  const items = [];
  for (let i = 1; i <= 10; i += 1) {
    items.push({
      id: `hot_${i}`,
      replies: 30 + i * 5,
      followers: 40 + i,
      views: 5000,
      bodyLength: 500,
      qualityScore: 50 + i,
      isHiddenGem: false
    });
  }
  for (let i = 1; i <= 8; i += 1) {
    items.push({
      id: `gem_${i}`,
      replies: 2 + i,
      followers: 50 + i * 3,
      views: 2000,
      bodyLength: 600,
      qualityScore: 65 + i,
      isHiddenGem: true
    });
  }

  const sel = buildBalancedSelection(items, { total: 10, hiddenGemRatio: 0.4, lowReplyThreshold: 15 });
  assert.equal(sel.recommendedL3.length, 10);
  const hotPicked = sel.recommendedL3.filter((x) => x.bucket === 'hot').length;
  const gemPicked = sel.recommendedL3.filter((x) => x.bucket === 'hidden_gem').length;
  assert.equal(hotPicked, 6);
  assert.equal(gemPicked, 4);
  assert.equal(new Set(sel.recommendedL3.map((x) => x.id)).size, 10);
});

test('selectL2Targets reserves budget for low-reply high-follow-rate posts even under small maxFetch', () => {
  const pool = [];
  for (let i = 1; i <= 20; i += 1) {
    pool.push({ id: `h_${i}`, replies: 50 + i, followers: 100 + i, views: 10000, date: '2026-06-01' });
  }
  for (let i = 1; i <= 20; i += 1) {
    pool.push({ id: `l_${i}`, replies: 3, followers: 20 + i, views: 1200, date: '2026-09-01' });
  }
  const picked = selectL2Targets(pool, { maxFetch: 10, lowReplyThreshold: 15, lowReplyShare: 0.5 });
  assert.equal(picked.length, 10);
  const lowCount = picked.filter((x) => x.replies <= 15).length;
  assert.equal(lowCount, 5);
});

test('short-question posts with high followers (>=30) are rescued into hidden gems while low-follower ones stay excluded', () => {
  const nowMs = Date.parse('2026-12-08T00:00:00Z');
  const shortHighFollow = {
    id: '30001',
    title: '新人10万做精铺还是精品？',
    opBody: '预算10w，纠结走精铺还是精品，求真实过来人建议。',
    replies: 4,
    followers: 38,
    views: 1500,
    date: '2026-11-20'
  };
  const shortLowFollow = {
    id: '30002',
    title: '新人10万做精铺还是精品？',
    opBody: '预算10w，纠结走精铺还是精品，求真实过来人建议。',
    replies: 4,
    followers: 2,
    views: 1500,
    date: '2026-11-20'
  };

  const highRes = scorePostQuality(shortHighFollow, { nowMs, lowReplyThreshold: 15 });
  const lowRes = scorePostQuality(shortLowFollow, { nowMs, lowReplyThreshold: 15 });
  assert.equal(highRes.isHiddenGem, true);
  assert.equal(lowRes.isHiddenGem, false);

  const sel = buildBalancedSelection(
    [
      { ...shortHighFollow, ...highRes, bodyLength: shortHighFollow.opBody.length },
      { ...shortLowFollow, ...lowRes, bodyLength: shortLowFollow.opBody.length }
    ],
    { total: 2, lowReplyThreshold: 15 }
  );
  assert.equal(sel.hiddenGemTop.length, 1);
  assert.equal(sel.hiddenGemTop[0].id, '30001');
});

test('parseQuestionStaticHtml supports single-quoted class attributes and parseCliArgs supports --flag=value', () => {
  const singleQuoted = `
    <div class='aw-question-detail'>
      <h1>单引号属性测试</h1>
      <div class='content markitup-box'><p>正文内容正常提取</p></div>
    </div>`;
  const parsed = parseQuestionStaticHtml(singleQuoted);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.opBody, '正文内容正常提取');

  const cli = parseCliArgs(['survey', '--queries=精铺,测款', '--mode=quick', '--no-cache', '--pages', '3']);
  assert.equal(cli.command, 'survey');
  assert.deepEqual(cli.opts, { queries: '精铺,测款', mode: 'quick', 'no-cache': true, pages: '3' });
});

test('probeQueries distinguishes ok, empty_after_exact, empty, and stops cleanly on rate limit', async () => {
  const responses = [
    { status: 200, ok: true, text: async () => '<div class="aw-item"><a href="/question/1">真空压缩袋红海复盘</a> 3 个回复 • 5 人关注 • 100 次浏览 • 发布于 2025-05-01</div>' },
    { status: 200, ok: true, text: async () => '<div class="aw-item"><a href="/question/2">怎么刷高质量review</a> 8 个回复 • 2 人关注 • 50 次浏览 • 发布于 2024-01-01</div>' },
    { status: 429, ok: false, text: async () => 'Too Many Requests' }
  ];
  let idx = 0;
  const out = await probeQueries(
    { queries: '真空压缩袋,缝隙刷,电钻刷,烘干机', exact: true, limit: 3, delay: 250 },
    async () => responses[idx++]
  );
  assert.equal(out.stoppedReason, 'rate_limited_429');
  assert.equal(out.results[0].status, 'ok');
  assert.equal(out.results[0].matchedHits, 1);
  assert.equal(out.results[1].status, 'empty_after_exact');
  assert.equal(out.results[1].rawHits, 1);
  assert.equal(out.results[1].matchedHits, 0);
  assert.equal(out.results[2].status, 'rate_limited');
  assert.equal(out.results[3].status, 'skipped');
});
