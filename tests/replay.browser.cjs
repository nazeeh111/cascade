// Exercise the exact production export, with no external data requests.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright-core');
const axe = require('axe-core');
const url = 'http://127.0.0.1:8768/?day=2023-10-19&cutoff=16%3A00&airport=DEN#review';

const later = '?day=2023-11-17&cutoff=16%3A00&airport=BWI&view=outcome#review';

async function audit(page, width) {
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
  await page.evaluate(axe.source);
  const issues = await page.evaluate(async () => {
    const result = await window.axe.run({
      runOnly: {type:'tag', values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']},
    });
    return result.violations.map(v => [v.id, v.nodes.map(n => [n.target, n.failureSummary])]);
  });
  assert.deepEqual(issues, []);
}
async function download(page) {
  const [file] = await Promise.all([page.waitForEvent('download'),page.locator('#saveReview').press('Enter')]);
  return JSON.parse(fs.readFileSync(await file.path(),'utf8'));
}
async function portable(browser, width, forecast, outcome) {
  const page = await browser.newPage({offline:true,viewport:{width,height:900},reducedMotion:'reduce'});
  const entry = pathToFileURL('build/Cascade.html').href;
  const faults = [];
  page.on('request', request => {
    if (!request.url().startsWith(entry) && /^https?:|^file:/.test(request.url())) {
      faults.push(request.url().split(':')[0]);
    }
  });
  page.on('pageerror', error => faults.push(error.message));
  try {
    await page.goto(entry+'#review');
    await page.locator('#review').waitFor();
    await page.evaluate(() => document.fonts.ready);
    assert.ok(await page.evaluate(() => document.fonts.check('18px Manrope')));
    assert.match(await page.locator('#networkMap image').first().getAttribute('href'), /^data:image\/svg\+xml/);
    await audit(page,width);
    assert.deepEqual(await download(page),forecast);
    await page.locator('#reviewToggle').press('Enter');
    assert.deepEqual(await download(page),outcome);
    await page.getByRole('link',{name:'Cascade home'}).press('Enter');
    await page.waitForURL(/#workspace$/);
    assert.equal(await page.locator('#finalRate').textContent(),'53.6%');
    await page.locator('details summary').filter({hasText:'Offline edition'}).press('Enter');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth),width);
    await page.reload();
    await page.locator('#review').waitFor();
    assert.deepEqual(await download(page),forecast);
    await page.goto(entry+later);
    async function expectDefault() {
      await page.locator('#review').waitFor();
      assert.equal(await page.locator('#announcement').textContent(),
        'DEN, 19 Oct 2023 · 16:00 UTC. Forecast disruption 30.4%.');
      assert.equal(await page.locator('#finalRate').textContent(),'');
      assert(await page.locator('#recordFinal').isHidden());
      assert.deepEqual(await download(page), forecast);
    }
    await expectDefault();
    await page.locator('#reviewToggle').press('Enter');
    assert.deepEqual(await download(page),outcome);
    await page.locator('#reviewToggle').press('Enter');
    await expectDefault();
    await page.reload();
    await expectDefault();
    assert.deepEqual(faults,[]);
    console.log('Offline forecast, outcome, section anchors, notices, query reset and reload passed at',width);
  } finally {await page.close();}
}

async function run(browser, width) {
  const page = await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce'});
  const byId = id => page.locator('#'+id);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  try {
    const response = await page.goto(url);
    assert.equal(await response.text(), fs.readFileSync('dist/index.html','utf8'));
    await byId('review').waitFor();
    assert.equal(await byId('recordForecast').textContent(), '30.4%');
    assert.equal(await byId('dayKind').textContent(), 'HISTORICAL');
    assert.equal(await byId('finalRate').textContent(), '');
    assert(await byId('recordFinal').isHidden());
    const frozen = await download(page);
    assert.equal(frozen.mode,'forecast');
    assert(!JSON.stringify(frozen).includes('final_rate'));
    await page.screenshot({path:`build/screens/${width}-cutoff.png`});
    await audit(page,width);
    await byId('reviewToggle').press('Enter');
    assert.equal(await byId('dayKind').textContent(), 'HIGH DISRUPTION');
    assert.equal(await byId('finalRate').textContent(), '53.6%');
    assert.equal(await byId('finalCount').textContent(), '15 of 28 disrupted');
    assert.match(await byId('labelClock').textContent(), /20 Oct 2023 .*06:00 UTC/);
    assert.equal(await byId('networkError').textContent(), '+24.12 pp');
    const exposed = await download(page);
    assert.equal(exposed.mode,'outcome');
    assert.equal(exposed.network.disrupted,102);
    assert.equal(exposed.network.scheduled,202);
    assert.equal(exposed.model_run,frozen.model_run);
    await portable(browser,width,frozen,exposed);
    const chart = page.locator('.contribution[data-airport=BWI]');
    await chart.press('Enter');
    assert.equal(await page.locator('.contribution:focus').getAttribute('data-airport'),'BWI');
    assert.match(await byId('airportDifference').textContent(),/BWI .*\+5\.20 pp/);
    assert.match(await byId('reviewHeading').textContent(),/BWI/);
    assert.equal(new URL(page.url()).searchParams.get('airport'),'BWI');
    await page.screenshot({path:`build/screens/${width}-outcomes.png`, fullPage:true});
    await audit(page,width);
    const summary = (date, time, reading) => byId('announcement').textContent()
      .then(text=>assert.equal(text, `BWI, ${date} · ${time} UTC. ${reading}.`));
    await summary('19 Oct 2023','16:00','Final disruption 64.3%');
    await byId('reviewToggle').press('Enter');
    await summary('19 Oct 2023','16:00','Forecast disruption 26.8%');
    await byId('outcomeMode').press('Enter');
    await chart.press('Enter');
    await byId('forecastMode').press('Enter');
    await summary('19 Oct 2023','16:00','Forecast disruption 26.8%');
    await byId('reviewToggle').press('Enter');
    await page.reload();
    await byId('errorReview').waitFor();
    assert.match(await byId('reviewHeading').textContent(),/BWI/);
    await byId('reviewToggle').press('Enter');
    assert.equal(await byId('contributions').textContent(),'');
    assert.equal(await byId('dayKind').textContent(),'HISTORICAL');
    await byId('cutoffSlider').press('ArrowRight');
    assert.equal(await byId('cutoffTime').textContent(),'17:00');
    assert.match(await byId('scenarioContext').textContent(), /16:00/);
    await summary('19 Oct 2023','17:00','Forecast disruption 39.5%');
    await byId('stepBack').press('Enter');
    await summary('19 Oct 2023','16:00','Forecast disruption 26.8%');
    await byId('stepNext').press('Enter');
    await byId('daySelect').selectOption({label:'17 Nov 2023'});
    await summary('17 Nov 2023','17:00','Forecast disruption 18.4%');
    await page.goto(new URL(later,url).href);
    await byId('errorReview').waitFor();
    await summary('17 Nov 2023','16:00','Final disruption 8.7%');
    assert.equal((await download(page)).mode,'outcome');
    await page.goto(url.replace('16%3A00','08%3A00').replace('2023-10-19','2023-11-17'));
    await byId('intervalEmpty').waitFor();
    await byId('nextScheduled').press('Enter');
    assert(await byId('intervalEmpty').isHidden());
    assert.equal(await page.locator('#cutoffSlider:focus').count(),1);
    if (width===320) {
      await page.route('**/data/replay.json', route => route.fulfill({status:503, body:'offline'}), {times:1});
      await page.reload();
      await byId('retrySnapshot').press('Enter');
      await byId('review').waitFor();
    }
    assert.deepEqual(errors,[]);
    console.log('Verified replay, disclosure, recovery and keyboard controls at',width);
  } catch(error) {
    await page.screenshot({path:`build/screens/${width}-failure.png`,fullPage:true});
    console.error(errors);
    throw error;
  } finally {await page.close();}
}
(async()=>{
  fs.mkdirSync('build/screens',{recursive:true});
  const browser=await chromium.launch({channel:'chrome'});
  try {for (const width of [320,390,768,1440]) await run(browser,width);}
  finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
