const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {displaySnapshot, futuresDefined} = require('../assets/market-observation');
test('unknown continuous futures cannot enter prices or rankings; raw data remains intact', () => {
  const raw = {markets: {brent: {price: 104.28, change_pct: 4.07, market_date: '2026-10-08'}, sp500: {price: 7811.54}}};
  const safe = displaySnapshot(raw);
  assert.equal(raw.markets.brent.price, 104.28);
  assert.equal(safe.markets.brent.price, null);
  assert.equal(safe.markets.brent.change_pct, null);
  assert.equal(safe.markets.sp500.price, 7811.54);
});
test('current contract metadata cannot certify a different historical date', () => {
  const row = {market_date:'2026-10-08', instrument: {verification_status:'verified',exchange:'NYMEX',contract_month:'2026-11',value_kind:'daily_close',basis_time:'2026-10-08T17:00:00-04:00',source_url:'https://example.org/report',market_date:'2026-10-09'}};
  assert.equal(futuresDefined(row), false);
  row.instrument.market_date='2026-10-08'; assert.ok(futuresDefined(row));
});
test('market card updates whether the glossary or price loads first, and clears missing historical data', () => {
  const source = fs.readFileSync('index.html', 'utf8');
  const fn = name => {
    const start = source.indexOf('function ' + name + '(');
    return source.slice(start, source.indexOf('\nfunction ', start + 1));
  };
  const field = (textContent = '') => ({textContent, dataset: {}, style: {}});
  const label = {...field('TOPIX参考（1306 ETF）'), matches: selector => selector === '.market-name'};
  const fields = {'.market-name': label, '.market-price': field('確認中'), '.market-change': field()};
  const card = {
    querySelector: selector => fields[selector],
    appendChild: node => {fields['.' + node.className] = node;},
  };
  const glossaryByLabel = new Map([['TOPIX', {}]]);
  const context = {
    glossaryByLabel, NodeFilter: {SHOW_TEXT: 4},
    document: {
      querySelectorAll: () => [card], createElement: () => field(),
      createTreeWalker: () => ({nextNode: () => false}),
    },
    formatPrice: (_name, value) => String(value),
    validChange: market => market.change_pct ?? null,
  };
  vm.runInNewContext(fn('annotateGlossary') + fn('updateMarketCard'), context);
  const name = 'TOPIX参考（1306 ETF）';
  const quote = {price: 409.5, change_pct: -0.68, market_date: '2026-12-23'};
  context.updateMarketCard(name, quote);
  assert.equal(fields['.market-price'].textContent, '409.5');
  context.annotateGlossary(label);
  label.textContent = 'TOPIXⓘ参考（1306 ETF）';
  context.updateMarketCard(name, {...quote, price: 410});
  assert.equal(fields['.market-price'].textContent, '410');
  assert.equal(label.textContent, 'TOPIXⓘ参考（1306 ETF）');
  assert.equal(fields['.market-basis'].textContent.includes('2026-12-23'), true);
  context.updateMarketCard(name, undefined);
  assert.equal(fields['.market-price'].textContent, '確認できず');
  assert.match(fields['.market-basis'].textContent, /選択した日/);
});
class Element {
  constructor(tag) {this.tag=tag;this.children=[];this.textContent='';}
  append(...nodes) {this.children.push(...nodes);}
  appendChild(node) {this.children.push(node);return node;}
  prepend(node) {this.children=this.children.filter(x=>x!==node);this.children.unshift(node);}
  before() {}
  replaceChildren(...nodes) {this.children=nodes;}
  querySelector(selector) {return this.children.find(x=>selector==='.publication-asof' && x.className==='publication-asof') || null;}
}
test('price ranking labels the TOPIX reference as a 1306 ETF', () => {
  const source = fs.readFileSync('index.html', 'utf8');
  const start = source.indexOf('function getPriceCandidates(');
  const end = source.indexOf('\nfunction updatePriceRanking(', start);
  const context = {validChange: market => market?.change_pct ?? null};
  vm.runInNewContext(source.slice(start, end), context);
  const ranked = context.getPriceCandidates({topix: {change_pct: 0.83}});
  assert.equal(ranked.length, 1);
  assert.equal(ranked[0].name, 'TOPIX参考（1306 ETF）');
  assert.equal(ranked[0].change, 0.83);
});
test('formal report quality fields display limitations instead of false none', () => {
  const source=fs.readFileSync('index.html','utf8');
  const start=source.indexOf('function renderQuality(');
  const end=source.indexOf('\nfunction ',start+1);
  const ids=new Map(['quality-grade','quality-detail'].map(id=>[id,new Element('div')]));
  const context={document:{getElementById:id=>ids.get(id),createElement:t=>new Element(t)},clearElement:e=>e.replaceChildren(),safeText:(x,f)=>x||f};
  vm.runInNewContext(source.slice(start,end),context);
  context.renderQuality({overall:'MANUAL_REVIEW',missing:['当日市場値未取得'],differences:['基準日が異なる'],cautions:['部分収集'],excluded:['限月不明の先物']});
  assert.equal(ids.get('quality-grade').textContent,'MANUAL_REVIEW');
  const strings=[];const visit=e=>{strings.push(e.textContent);e.children.forEach(visit);};visit(ids.get('quality-detail'));
  for(const text of ['当日市場値未取得','基準日が異なる','部分収集','限月不明の先物']) assert.ok(strings.includes(text));
  assert.ok(!strings.includes('なし'));
});
async function fixture(options={}) {
  let day='2026-10-05';
  const ids=new Map(['quick-view','executive-section','report-date','quality-section'].map(x=>[x,new Element('div')]));
  const handlers={};
  const created=[];
  const context={document:{createElement:t=>{const e=new Element(t);created.push(e);return e;},getElementById:id=>ids.get(id)}, location:{search:''},window:{addEventListener:(name,fn)=>handlers[name]=fn},URLSearchParams,AbortController,setTimeout,clearTimeout,MutationObserver:class {observe(){}},fetch:async path=>{
    if(path.endsWith('market.json')) throw new Error('one network failure');
    const value=path.endsWith('/report.json')?{report_date:day,target_market_date:'2026-10-02',updated_at:options.reportUpdatedAt,data_quality:{overall:'MANUAL_REVIEW'}}:path.endsWith('/news.json')?{report_date:'2026-10-10',articles:[{}]}:path.endsWith('/site-audit.json')?options.audit:null;
    return {ok:!!value,json:async()=>value};
  }};
  vm.runInNewContext(fs.readFileSync(require.resolve('../assets/publication-health.js'),'utf8'),context);
  await new Promise(resolve=>setImmediate(resolve));
  return {ids,handlers,created,setDay:x=>day=x};
}
test('one failed fetch cannot erase successful report and news state',async()=>{
  const f=await fixture();
  const host=f.created.find(x=>x.id==='publication-health');
  const body=host.children.find(x=>x.className==='disclosure-body publication-health-body');
  assert.ok(body.children.some(x=>x.children?.some?.(item=>item.textContent.includes('2026-10-10版｜1件'))));
  assert.match(f.ids.get('report-date').textContent,/2026-10-05/);
});
test('date switch updates one concise header without repeating as-of notes',async()=>{
  const f=await fixture();
  assert.match(f.ids.get('report-date').textContent,/2026-10-05/);
  f.setDay('2026-10-09');await f.handlers['publication-data-loaded']();
  assert.match(f.ids.get('report-date').textContent,/2026-10-09/);
  assert.equal(f.ids.get('executive-section').children.length,0);
});

test('a candidate audit older than the published report is not displayed',async()=>{
  const f=await fixture({
    reportUpdatedAt:'2026-10-12T16:41:41+09:00',
    audit:{checked_at:'2026-10-12T13:50:45+09:00',report_publication_status:'午後候補：未公開',blockers:[]}
  });
  const host=f.created.find(x=>x.id==='publication-health');
  const body=host.children.find(x=>x.className==='disclosure-body publication-health-body');
  assert.ok(!body.children.some(x=>x.textContent.includes('午後候補：未公開')));
});

test('an audit newer than the published report remains visible',async()=>{
  const f=await fixture({
    reportUpdatedAt:'2026-10-12T16:41:41+09:00',
    audit:{checked_at:'2026-10-12T17:00:00+09:00',report_publication_status:'再点検中',blockers:[]}
  });
  const host=f.created.find(x=>x.id==='publication-health');
  const body=host.children.find(x=>x.className==='disclosure-body publication-health-body');
  assert.ok(body.children.some(x=>x.textContent.includes('再点検中')));
});

 test('a missing percentage is never converted to a flat zero move', () => {
 const fs = require('node:fs'); const vm = require('node:vm');
 const source = fs.readFileSync('index.html','utf8');
 const fn = source.slice(source.indexOf('function validChange('), source.indexOf('function average('));
 const context = {}; vm.runInNewContext(fn,context);
 assert.equal(context.validChange({change_pct:null}),null);
 assert.equal(context.validChange({change_pct:0}),0);
 });

const obs = require('../assets/market-observation');
const sessions = require('../data/trading-calendar.json');
test('independent closures and shortened sessions in local time', () => {
  const check=(venue, time)=>obs.session(sessions,venue,new Date(time));
  const day='2026-12-31T09:10:00+09:00';
  assert.equal(check('JPX',day).closed,true);
  assert.equal(check('JPX',day).expected,'2026-12-30');
  assert.equal(check('NYSE',day).closed,false);
  assert.equal(check('NYSE',day).expected,'2026-12-30');
  assert.equal(check('NYSE','2026-12-24T18:01:00Z').expected,'2026-12-24');
  assert.equal(check('JPX','2027-01-04T06:29:00Z').expected,'2026-12-30');
  assert.equal(check('JPX','2027-01-04T06:30:00Z').expected,'2027-01-04');
  assert.equal(check('NYSE','2027-01-04T00:00:00Z').expected,'2026-12-31');
  assert.equal(check('NYSE','2027-07-05T22:00:00Z').expected,'2027-07-02');
  assert.equal(check('JPX','2028-01-04T00:00:00Z'),null);
});
test('fixed denominators separate received, usable, fresh and retained observations',()=>{
  const row={status:'取得成功',price:100,market_date:'2026-12-30'};
  const data={markets:{sp500:row,nasdaq:{...row,market_date:'2026-12-29'},
    dow:{...row,status:'取得不能・前回値維持'},gold:row,btc:row}};
  const c=obs.coverage(data,sessions,new Date('2026-12-31T09:10:00+09:00'));
  assert.deepEqual([c.core.total,c.core.received,c.core.fresh],[10,2,1]);
  assert.deepEqual([c.optional.total,c.optional.received,c.optional.visible],[22,2,1]);
  assert.equal(c.optional.rows.find(r=>r.name==='btc').expected,null);
});
test('research results preserve the distinction between no evidence and a negative finding',()=>{
  assert.deepEqual(['未調査','該当材料なし','十分調査したが取得不能','取得済',undefined].map(obs.researchState),
    ['調査未実施','調査済み・該当なし','取得不能','取得済み','調査記録を確認できず']);
});
test('both page scripts parse and expose independent publication state',()=>{
  for(const name of ['index.html','japan-stocks.html']){
    const page=fs.readFileSync(name,'utf8');
    assert.equal(page.match(/id="edition-summary"/g).length,1);
    for(const match of page.matchAll(/<script>([\s\S]+?)<\/script>/g))new vm.Script(match[1]);
  }
});
