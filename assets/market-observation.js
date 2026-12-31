/* Keep raw snapshots intact; only defined observations enter price displays. */
(function (root) {
  const futures = new Set(['gold', 'silver', 'copper', 'wti', 'brent']);
  function futuresDefined(row) {
    const i = row?.instrument || {};
    return i.verification_status === 'verified' &&
      /^20\d{2}-(0[1-9]|1[0-2])$/.test(i.contract_month || '') &&
      typeof i.exchange === 'string' && i.exchange.trim() &&
      ['daily_close', 'settlement', 'current'].includes(i.value_kind) &&
      typeof i.basis_time === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/.test(i.basis_time) && !Number.isNaN(Date.parse(i.basis_time)) &&
      /^https:\/\//.test(i.source_url || '') && i.market_date === row.market_date;
  }
  function displaySnapshot(data) {
    const markets = Object.fromEntries(Object.entries(data.markets || {}).map(([key, row]) => {
      if (!futures.has(key) || futuresDefined(row)) return [key, {...row}];
      return [key, {...row, price: null, change: null, change_pct: null,
        status: '確認できず', display_note: '限月・値種別・基準時刻の確認不足：数値表示を控えています'}];
    }));
    return {...data, markets};
  }
  const core = ['sp500','nasdaq','dow','us2y','us10y','usdjpy','dxy','vix','nikkei225','topix'];
  const optional = ['nasdaq100','russell2000','sox','eurusd',...futures,'btc','eth',
    ...'xlc xly xlp xle xlf xlv xli xlb xlre xlk xlu'.split(' ').map(k => 'sector_' + k)];
  const localDay = (time, zone) => new Intl.DateTimeFormat('sv-SE', {
    timeZone:zone, year:'numeric',month:'2-digit',day:'2-digit'
  }).format(time);
  const today = () => localDay(new Date(), 'Asia/Tokyo');
  function session(cal, venue, instant) {
    const zone = venue === 'JPX' ? 'Asia/Tokyo' : 'America/New_York';
    const day = localDay(instant, zone);
    if (!cal?.years?.includes(+day.slice(0,4))) return null;
    const hm = new Intl.DateTimeFormat('en-GB', {
      timeZone:zone, hour:'2-digit', minute:'2-digit', hourCycle:'h23'
    }).format(instant);
    const closed = d => [0,6].includes(new Date(d).getUTCDay()) || cal[venue].includes(d);
    const close = venue === 'JPX' ? '15:30' : cal.NYSE_half.includes(day) ? '13:00' : '16:00';
    let expected = day;
    while (closed(expected) || (expected === day && hm < close)) {
      expected = new Date(Date.parse(expected) - 86400000).toISOString().slice(0,10);
      if (!cal.years.includes(+expected.slice(0,4))) { expected = null; break; }
    }
    return {day, closed:closed(day), expected, close};
  }
  function coverage(data, cal, instant = new Date()) {
    const raw = data?.markets || {};
    const safe = displaySnapshot(data || {}).markets;
    const jp = session(cal,'JPX',instant), us = session(cal,'NYSE',instant);
    function summarize(keys) {
      const rows = keys.map(key => {
        const row = raw[key] || {};
        const expected = ['nikkei225','topix'].includes(key) ? jp?.expected :
          (key.startsWith('sector_') || ['sp500','nasdaq','dow','nasdaq100','russell2000','sox'].includes(key)) ? us?.expected : null;
        const date = row.market_date;
        const received = Number.isFinite(row.price) && row.status === '取得成功' && !!date;
        const visible = received && Number.isFinite(safe[key]?.price);
        const label = !received ? (Number.isFinite(row.price) ? '前回値・状態要確認' : '取得不能') :
          !visible ? '先物定義未確認・非表示' : !expected ? '日付参照' :
          date === expected ? '直近終値日と一致' : date < expected ? '更新待ち' : '確定日より先・要確認';
        return {name:row.name || key, date, received, visible, expected, label};
      });
      return {rows,total:keys.length,received:rows.filter(x=>x.received).length,
        visible:rows.filter(x=>x.visible).length, comparable:rows.filter(x=>x.expected).length,
        fresh:rows.filter(x=>x.expected && x.visible && x.date === x.expected).length};
    }
    return {core:summarize(core), optional:summarize(optional), jp, us};
  }
  function researchState(status) {
    return ({'未調査':'調査未実施','調査未実施':'調査未実施','該当材料なし':'調査済み・該当なし',
      '調査済み・該当なし':'調査済み・該当なし','十分調査したが取得不能':'取得不能',
      '取得不能':'取得不能','取得済':'取得済み','取得済み':'取得済み'})[status] || '調査記録を確認できず';
  }
  const api = {futuresDefined, displaySnapshot, coverage, session, today, researchState};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.MarketObservation = api;
})(typeof window === 'undefined' ? {} : window);
