const {chromium} = require('playwright');
const {spawn, spawnSync} = require('node:child_process');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
const data = path.join(root, '.test-data', 'tg-official-ui-' + Date.now());
fs.mkdirSync(data, {recursive: true});
const token = 'synthetic-official-exports-' + 'b'.repeat(40);
const packaged = process.env.TG_OFFICIAL_TEST_EXE;
if (packaged) {
  const prepare = `import sys\nfrom pathlib import Path\nsys.path.insert(0,'modules/telegram-forensics/tests')\nfrom test_official_exports import OfficialExportTests\nsample=OfficialExportTests()\nsample.root=Path(sys.argv[1]).resolve()\nsample.json_export()\nsample.html_export()\n`;
  const prepared = spawnSync(path.join(root, '.tools/runtime/Scripts/python.exe'), ['-X', 'utf8', '-c', prepare, data], {cwd: root, windowsHide: true, encoding: 'utf8'});
  assert.equal(prepared.status, 0, prepared.stderr);
}
const worker = spawn(packaged || path.join(root, '.tools/runtime/Scripts/python.exe'), packaged ? [] : ['-X', 'utf8', path.join(root, 'tests/fixtures/tg_official_exports_host.py')], {cwd: root, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe']});
let stderr = '';
worker.stderr.on('data', b => stderr += b);
const ready = new Promise((resolve, reject) => {
  let text = ''; const timer = setTimeout(() => reject(Error('Worker timeout: ' + stderr)), 20000);
  worker.stdout.on('data', b => {text += b; if (text.includes('\n')) {clearTimeout(timer); resolve(JSON.parse(text.split('\n')[0]));}});
  worker.once('exit', code => {clearTimeout(timer); reject(Error(code + ': ' + stderr));});
});
worker.stdin.write(JSON.stringify({token, dataRoot: data}) + '\n');
(async () => {
  let browser;
  try {
    const {origin} = await ready, headers = {'X-PackageTrace-Token': token};
    async function request(p, payload) {
      const r = await fetch(origin + p, {headers: {...headers, ...(payload ? {'Content-Type': 'application/json'} : {})}, ...(payload ? {method: 'POST', body: JSON.stringify(payload)} : {})});
      const body = await r.json(); assert.equal(r.status, 200, JSON.stringify(body)); return body;
    }
    const dirs = packaged ? {json: path.join(data, 'export-json'), html: path.join(data, 'export-html')} : await request('/fixture/directories');
    if (packaged) {
      const form = new FormData(); form.set('case_id', 'OFFICIAL-TEST'); form.set('title', '官方导出功能测试');
      const created = await fetch(origin + '/api/tg/cases', {method: 'POST', headers, body: form});
      assert.equal(created.status, 200, await created.text());
    }
    browser = await chromium.launch({headless: true});
    const page = await browser.newPage({viewport: {width: 1400, height: 1000}, extraHTTPHeaders: headers});
    const errors = []; page.on('pageerror', e => errors.push(e.message));
    await page.goto(origin + '/index.html#/telegram/data');
    await page.getByLabel('官方导出目录', {exact: true}).fill(dirs.json);
    await page.getByRole('button', {name: '检查目录', exact: true}).click();
    await page.getByText('已识别 JSON', {exact: true}).waitFor();
    await page.getByLabel('官方导出资料名称').fill('测试 JSON 导出');
    await page.getByLabel('官方导出所属案件').selectOption('OFFICIAL-TEST');
    await page.screenshot({path: path.join(data, 'preview-json.png')});
    await page.getByRole('button', {name: '导入并建立检索', exact: true}).click();
    await page.getByRole('button', {name: '进入分析与检索', exact: false}).click({timeout: 20000});
    await page.getByLabel('官方导出离线资料').waitFor();
    assert.equal(await page.locator('.tg-sync-panel').count(), 0);
    const aid = new URLSearchParams(page.url().split('?')[1]).get('name');
    const imported = await request('/api/tg/data/' + aid);
    assert.equal(imported.stats.messages, 2);
    assert.equal(imported.account.offline_only, true);
    await page.getByRole('button', {name: '全局搜索', exact: true}).first().click();
    await page.getByPlaceholder('跨所有会话搜索消息关键词…').fill('13800138000');
    await page.getByRole('button', {name: '搜索', exact: true}).click();
    await page.getByText('请联系 13800138000 转账给收款人', {exact: false}).first().waitFor();
    await page.screenshot({path: path.join(data, 'json-search.png')});
    await page.getByRole('button', {name: '敏感标识发现', exact: true}).first().click();
    await page.getByText('13800138000', {exact: true}).first().waitFor();
    await request('/api/tg/cases/OFFICIAL-TEST/victim-anchors', {text: 'V001|mobile|13800138000|合成样例'});
    const match = await request('/api/tg/accounts/' + aid + '/victim-matches', {});
    assert(match.total > 0);
    assert.equal((await request('/api/tg/index/' + aid)).messages, 2);
    const media = imported.dialogs[0].messages[0].media_file;
    assert.equal((await fetch(origin + '/api/tg/media?name=' + aid + '&p=' + encodeURIComponent(media), {headers})).status, 200);
    const other = await request('/api/tg/official-exports/preview', {directory: dirs.html});
    assert.equal(other.documents, 2);
    await page.goto(origin + '/index.html#/telegram/data');
    await page.getByLabel('官方导出目录', {exact: true}).fill(dirs.html);
    await page.getByRole('button', {name: '检查目录', exact: true}).click();
    await page.getByText('已识别 HTML', {exact: true}).waitFor();
    await page.getByLabel('官方导出资料名称').fill('测试 HTML 导出');
    await page.getByRole('button', {name: '导入并建立检索', exact: true}).click();
    await page.getByRole('button', {name: '进入分析与检索', exact: false}).click({timeout: 20000});
    await page.getByLabel('官方导出离线资料').waitFor();
    const htmlAid = new URLSearchParams(page.url().split('?')[1]).get('name');
    const htmlData = await request('/api/tg/data/' + htmlAid);
    assert.equal(htmlData.stats.messages, 2);
    assert(htmlData.dialogs[0].messages.every(m => m.direction_unknown));
    const denied = await fetch(origin + '/api/tg/media?name=' + htmlAid + '&p=' + encodeURIComponent(media), {headers});
    assert.equal(denied.status, 422);
    await page.getByRole('button', {name: '时间线展示', exact: true}).first().click();
    await page.getByText('后续聊天内容', {exact: false}).first().waitFor();
    await page.screenshot({path: path.join(data, 'html-timeline.png')});
    for (const width of [1024, 640]) {
      await page.setViewportSize({width, height: 900});
      await page.goto(origin + '/index.html#/telegram/data');
      await page.getByLabel('官方导出目录', {exact: true}).waitFor();
      assert(await page.getByLabel('导入 Telegram 官方导出', {exact: true}).evaluate(el => el.getBoundingClientRect().right <= innerWidth + 1));
    }
    assert.equal((await fetch(origin + '/api/tg/official-exports/preview', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({directory: dirs.json})})).status, 403);
    assert.deepEqual(errors, []);
    console.log('PASS JSON and paginated HTML intake; browsing/search/sensitive identifiers/victim matches; SQLite index; referenced media ownership; responsive form; token enforcement.');
    console.log('Screenshots: ' + data);
  } finally {
    if (browser) await browser.close();
    worker.stdin.end();
    await new Promise(resolve => {const timer = setTimeout(() => {worker.kill(); resolve();}, 18000); worker.once('exit', () => {clearTimeout(timer); resolve();});});
  }
})().catch(e => {console.error(e); console.error(stderr); process.exitCode = 1;});
