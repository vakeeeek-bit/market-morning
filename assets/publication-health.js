/* Quality evidence stays available without competing with the morning brief. */
(() => {
  const el = (tag, text, className = '') => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const read = async path => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(path, {cache: 'no-store', signal: controller.signal});
      if (!response.ok) return null;
      return await response.json();
    } catch { return null; }
    finally { clearTimeout(timer); }
  };

  const obs = window.MarketObservation;
  const calendar = read('/data/trading-calendar.json');
  let sequence = 0;
  let lastDate = new URLSearchParams(location.search).get('date');
  const qualitySection = document.getElementById('quality-section');
  const host = el('details', '', 'disclosure publication-health');
  host.id = 'publication-health';
  host.append(el('summary', '更新日・取得状況・品質ゲート'));
  const body = el('div', '', 'disclosure-body publication-health-body');
  host.append(body);
  qualitySection?.append(host);

  async function render() {
    const request = ++sequence;
    const date = new URLSearchParams(location.search).get('date');
    const prefix = /^20\d{2}-\d{2}-\d{2}$/.test(date || '') ? `/data/history/${date}` : '/data';
    const [report, news, market, japan, attempt, audit, unresolved, sessions, status, evidence] = await Promise.all([
      read(`${prefix}/report.json`), read(`${prefix}/news.json`), read(`${prefix}/market.json`),
      read(`${prefix}/japan-market.json`), date ? Promise.resolve(null) : read('/data/collection-status.json'),
      date ? Promise.resolve(null) : read('/data/site-audit.json'),
      date ? Promise.resolve(null) : read('/data/unresolved-items.json'), calendar,
      date ? null : read('/data/status.json'), read(`${prefix}/research-evidence.json`)
    ]);
    if (request !== sequence) return;
    body.replaceChildren();

    const dates = [...new Set(Object.values(market?.markets || {}).map(row => row.market_date).filter(Boolean))].sort();
    const decision = report?.publication_policy?.status || report?.data_quality?.overall || '確認できず';
    const summary = document.getElementById('edition-summary');
    const instant = date ? new Date(date + 'T23:59:59+09:00') : new Date();
    const stats = obs?.coverage(market, sessions, instant);
    const day = date || obs?.today();
    const edition = (item, name) => {
      if (!item) return name + (date ? ' 未保存・読込不可' : ' 取得不能');
      if (item.edition === 'retrospective') return name + ' 後日調査 ' + item.report_date;
      return name + ' ' + item.report_date + (item.report_date === day ? ' 公開済み' :
        date ? ' 別日版' : '（' + day + '版は未公開）');
    };
    if (summary) {
      summary.replaceChildren();
      const collected = status?.component === 'market_data' && status.component_updated_at === market?.updated_at;
      const jp = stats?.jp;
      const calendarNote = v => !v ? '日程未確認' : `${v.day} ${v.closed ? '休場' : v.close === '13:00' ? '短縮取引' : '通常日'}`;
      const lines = [
        edition(report, 'AIレポート') + (report ? ' ｜' + decision : ''),
        edition(news, '確認済みニュース') + (news ? ` ｜${news.articles.length}件・部分収集` : ''),
        market ? `世界市場 ｜${market.updated_at} 取得　${collected ? status.publication_status : market.data_quality?.publication_status || '判定記録なし'}` : '世界市場 ｜記録を確認できず',
        `日本株実績 ｜${japan?.market_date || '確認できず'}${jp?.expected && japan?.market_date && japan.market_date < jp.expected ? ' 更新待ち' : ''}`
      ];
      for (const line of lines) summary.append(el('div', line));
      summary.append(el('div', `東証現物 ${calendarNote(jp)} ／ 米国株 ${calendarNote(stats?.us)}（現地日付）`, 'calendar-note'));
      if (stats && market) {
        const {core:c,optional:o} = stats;
        const fresh = c.fresh+o.fresh, count = c.comparable+o.comparable;
        const label = count ? `直近終値日と一致 ${fresh}/${count}（日米株・業種ETF）` : '鮮度未判定';
        const delayed = [...c.rows,...o.rows].filter(x=>x.expected && x.label === '更新待ち');
        if (delayed.length) summary.append(el('div', '更新待ち ｜ ' + delayed.slice(0,3)
          .map(x=>x.name + '（' + x.date + '）').join('・') +
          (delayed.length > 3 ? ' ほか' + (delayed.length-3) + '系列' : ''),'calendar-note'));
        summary.append(el('div',`取得　基本 ${c.received}/${c.total} ・ 条件付き／任意 ${o.received}/${o.total} ｜ ${label}`,'calendar-note'));
      }
    }
    body.append(el('p', date ? `${date} の保存・確認状況` : `AIレポート ${report?.report_date || ''}版の判定：${decision}`, 'publication-health-lead'));
    const list = el('ul', '', 'publication-health-list');
    [
      ['総合分析', report ? `${report.report_date}版｜対象市場 ${report.target_market_date}｜更新 ${report.updated_at}` : '未作成・未保存'],
      ['確認済みニュース', news ? `${news.report_date}版｜${news.articles.length}件｜確認 ${news.updated_at}` : '未保存'],
      ['世界市場', market ? `基準日 ${dates.join(' / ')}｜取得 ${market.updated_at}｜${market.data_quality?.publication_status || '旧形式'}` : '未保存'],
      ['日本株実績', japan ? `${japan.market_date}｜更新 ${japan.updated_at}｜${japan.data_state?.label || japan.data_phase || '状態不明'}` : '未保存']
    ].forEach(([name, value]) => list.append(el('li', `${name}：${value}`)));
    body.append(list);
    body.append(el('p', 'ニュース・市場実績・総合分析は独立して更新されます。異なる基準日の数値を同一時点として扱わないでください。'));

    if (market && stats) {
      const metrics = el('details');
      metrics.append(el('summary', '取得率の内訳と各市場の基準日'));
      for (const [name, group] of [['基本',stats.core],['条件付き・任意',stats.optional]]) {
        metrics.append(el('p', `${name}　取得済み ${group.received}/${group.total}（${(100*group.received/group.total).toFixed(1)}%）｜うち表示可能 ${group.visible}件`));
        const series = el('ul');
        for (const row of group.rows) series.append(el('li', `${row.name}　${row.date || '日付不明'} ｜ ${row.label}${row.expected ? '（直近 ' + row.expected + '）' : ''}`));
        metrics.append(series);
      }
      metrics.append(el('p','分母は設定済みの日足系列。取得成功・日付あり・数値ありを集計し、前回値の維持は除外。株価指数・業種ETFは日米の現物終値日と比較。金利・為替・VIX・商品・暗号資産は公表時刻や休場日が異なるため日付のみ表示。'));
      body.append(metrics);
    }
    if (evidence?.report_date && evidence.report_date === report?.report_date && obs) {
      const company = document.getElementById('company-coverage');
      const disclosure = evidence.research_coverage?.items?.find(x=>x.id === 'company_disclosures');
      if (company && disclosure) company.textContent = `${report.report_date}版 ｜ ${obs.researchState(disclosure.status)} ｜ 掲載 ${report.japan_equities_preview?.total_story_count ?? '不明'}件`;
      const group = el('ul');
      for (const row of evidence.research_coverage?.items || []) {
        group.append(el('li', `${row.label || row.id} ｜ ${obs.researchState(row.status)}`));
      }
      body.append(el('p', `${evidence.report_date}版の調査記録`),group);
    }
    if (attempt) {
      const attemptDay = String(attempt.checked_at || '').slice(0, 10);
      body.append(el('p', `収集記録（${attemptDay}）：${attempt.market_attempt_status}｜${attempt.market_attempt_note}`));

    }
    const reportUpdatedAt = Date.parse(report?.updated_at || '');
    const auditCheckedAt = Date.parse(audit?.checked_at || '');
    const auditIsCurrent = audit && (
      !report || !Number.isFinite(reportUpdatedAt) || !Number.isFinite(auditCheckedAt) || auditCheckedAt > reportUpdatedAt
    );
    if (auditIsCurrent) {
      body.append(el('p', `全体点検：${audit.checked_at}｜${audit.report_publication_status}`));
      for (const row of audit.blockers || []) body.append(el('p', `未解決：${row.title || row.item}｜${row.next_action}`));
    }
    if (unresolved?.items?.length) body.append(el('p', `翌日へ引継ぎ：${unresolved.items.length}件。確認時刻・影響・次の調査を元データに記録済み。`));
    if (report?.publication_policy?.mode === 'provisional') {
      body.append(el('p', '注釈付き暫定版（MANUAL_REVIEW）。完全版の品質基準は未達です。'));
      for (const item of unresolved?.items || []) {
        const attempts = (item.attempts || []).map(a => `${a.method}：${a.result}（${a.checked_at}）`).join(' / ');
        body.append(el('p', `不足：${item.missing}｜分析への影響：${item.impact}｜実際の確認：${attempts}｜次の対応：${item.next_action}`));
      }
    }

    if (report) {
      const day = report.report_date;
      const context = document.getElementById('report-date');
      if (context) context.textContent = `公開日 ${day}｜市場基準 ${report.target_market_date}`;
      if (!date && report.publication_policy?.mode === 'provisional') {
        const historyState = document.getElementById('history-mode');
        if (historyState) historyState.textContent = `AIレポート：${day}公開済み（注釈付き暫定版）｜市場基準 ${report.target_market_date}`;
      }
    }
    const quality = document.getElementById('data-quality-status');
    if (quality) quality.textContent = '日本株の取得状態（総合レポート・調査品質とは別）';
  }

  const mode = document.getElementById('history-mode');
  if (mode) new MutationObserver(() => {
    const date = new URLSearchParams(location.search).get('date');
    if (date !== lastDate) { lastDate = date; render(); }
  }).observe(mode, {childList: true});
  window.addEventListener('popstate', render);
  window.addEventListener('publication-data-loaded', render);
  render();
})();
