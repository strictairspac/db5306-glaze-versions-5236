import {heading, panel} from '../components/common/heading.js';
import {entries, records} from '../components/common/records.js';
import {restoreStatusLabels, restoreStatusState, sectionLabels} from '../constants/restore.js';
import {topic} from '../constants/project.js';
import {date, esc} from '../utils/dom.js';
import {submit} from '../hooks/submit.js';

function restoreBadge(status) {
  const state = restoreStatusState[status] || status;
  return `<span class="status" data-state="${esc(state)}">${esc(restoreStatusLabels[status] || status)}</span>`;
}

function scopeText(scope) {
  return ['archives', 'prechecks', 'evidence', 'signatures']
    .map(key => `${sectionLabels[key]} ${scope?.[key] ?? 0}`).join(' · ');
}

export function restorePage(state, identity) {
  const batches = state.restoreBatches || [];
  const catalog = state.restoreCatalog || [];
  const detail = state.restoreDetail;
  const selectedId = identity || batches[0]?.id;
  const selected = detail && detail.batch.id === selectedId ? detail : null;
  const isOperator = state.session.role === 'operator';

  const rows = batches.map(row => [
    `<a href="#restore/${row.id}" ${row.id === selectedId ? 'aria-current="true"' : ''}>${esc(row.backup_no)}</a>`,
    restoreBadge(row.status),
    esc(row.source_name),
    esc(scopeText(row.scope)),
    esc(date(row.received_at)),
  ]);

  const receive = isOperator
    ? `<details class="brief" ${batches.length ? '' : 'open'}><summary>接收旧库备份</summary>
      <form id="restore-receive-form">
        <label>备份包 JSON<textarea name="bundle" rows="10" spellcheck="false" required placeholder='{"backup_no": "..."}'></textarea></label>
        <p class="note">同一份备份重复提交不会重复入库；接收后再发起核对，中断可续跑。</p>
        <div class="actions"><button>接收备份</button>
        <button type="button" class="secondary" id="restore-fill-sample">填入演示备份</button></div>
      </form></details>`
    : '';

  const catalogRows = catalog.map(row => [
    esc(row.backup_no), esc(sectionLabels[row.kind] || row.kind),
    `<button type="button" class="secondary lookup-link" data-lookup="${esc(row.legacy_no)}">${esc(row.legacy_no)}</button>`,
    esc(row.title), esc(date(row.opened_at)),
  ]);

  const lookup = state.restoreLookup || null;
  const lookupPanel = panel('按旧库编号追溯', `
    <form id="restore-lookup-form" class="actions">
      <label style="flex:1">旧库编号<input name="legacy_no" required maxlength="64" placeholder="如 GL-Q01" value="${esc(lookup?.legacy_no || '')}"></label>
      <button>追溯</button>
    </form>
    ${lookup ? lookupResult(lookup) : '<p class="note">输入旧库编号，同时核对新库在用档案与已开放的恢复件。撞号时两边并列，各按原号查。</p>'}`);

  return `${heading(topic.modules[4], '从旧库备份恢复误删釉料档案；关系齐全且校验码复算相符后整批开放，缺件留待补齐。',
    isOperator ? '<button class="secondary" type="button" id="restore-refresh">刷新</button>' : '')}
  <div class="spread">
    <section aria-label="恢复批次">
      ${records(['备份号', '状态', '来源', '备份范围', '接收时间'], rows, '尚未收到任何旧库备份。经办员可在右侧接收。')}
      ${selected ? batchDetail(selected) : '<p class="note">选择左侧批次查看逐记录核对结果。</p>'}
    </section>
    <aside class="brief">
      ${receive}
      <h2>批次说明</h2>
      <p class="note">恢复件只进恢复库，不写入在用档案与执行队列；新库可照常收单。旧库未完成的预检仅作历史留存，不会被新库接续执行。</p>
      ${selected && isOperator && ['received', 'verifying', 'blocked'].includes(selected.batch.status)
        ? `<form id="restore-verify-form" data-batch="${selected.batch.id}"><button>发起/续跑核对</button></form>` : ''}
    </aside>
  </div>
  ${panel('已开放查阅目录', records(['备份号', '类别', '旧库编号', '标题', '开放时间'], catalogRows, '尚无已开放的恢复档案。'))}
  ${lookupPanel}`;
}

function lookupResult(lookup) {
  const active = records(['在用档案', '经办', '建立时间'],
    (lookup.active_cases || []).map(row => [
      `<a href="#cases">${esc(row.title)}</a>`, esc(row.author), esc(date(row.created_at))]),
    '新库无同号在用档案。');
  const restored = records(['类别', '旧库编号', '标题'],
    (lookup.restored_entries || []).map(row => [
      esc(sectionLabels[row.kind] || row.kind), esc(row.legacy_no), esc(row.title)]),
    '没有已开放的同号恢复件。');
  return `<div data-testid="lookup-result">
    <p class="${lookup.collision ? 'error' : 'note'}">${lookup.collision
      ? '检测到撞号：在用档案与恢复件并存，已按各自原号分别列出。' : '未发现撞号。'}</p>
    <h3>新库在用</h3>${active}<h3>已开放恢复件</h3>${restored}</div>`;
}

function batchDetail(detail) {
  const {batch} = detail;
  const report = batch.report;
  const metricPanels = report ? panel('范围与校验码核对', entries(Object.entries(report.metrics).map(([key, value]) => ({
    '分区': sectionLabels[key] || key, ...value,
  })))) : '';
  const checks = report?.checks?.length
    ? panel('逐记录核对结果', entries(report.checks)) : '';
  const issues = report?.issues?.length
    ? panel('待补齐问题', records(['问题'], report.issues.map(x => [esc(x)]))) : '';
  const prechecks = detail.detail.prechecks.length
    ? panel('旧库预检（仅历史，不接续执行）', entries(detail.detail.prechecks.map(row => ({
        '预检编号': row.legacy_precheck_no, '关联档案': row.legacy_archive_no,
        '旧库状态': row.status, '是否完成': row.finished === 'yes' ? '已完成' : '未完成（留作历史）',
        '校验相符': row.digest_match === 'yes' ? '是' : '否',
      })))) : '';
  return `<div data-testid="batch-detail">
    <h2>${esc(batch.backup_no)} ${restoreBadge(batch.status)}</h2>
    <p class="note">来源：${esc(batch.source_name)} · 导出时间：${esc(date(batch.exported_at))}
      ${batch.blocked_reason ? `<br>待补齐原因：${esc(batch.blocked_reason)}` : ''}</p>
    ${metricPanels}${checks}${issues}${prechecks}
    <details><summary>整包校验码</summary><code class="digest">${esc(batch.bundle_digest)}</code></details>
  </div>`;
}

export function bindRestore(state, api, fail, update) {
  document.getElementById('restore-refresh')?.addEventListener('click', update);

  document.getElementById('restore-fill-sample')?.addEventListener('click', async () => {
    try {
      const sample = await api('/restore/sample');
      const area = document.querySelector('#restore-receive-form textarea');
      if (area) area.value = JSON.stringify(sample, null, 2);
    } catch (error) { fail(error); }
  });

  submit('restore-receive-form', async data => {
    let bundle;
    try {
      bundle = JSON.parse(data.get('bundle'));
    } catch {
      fail(new Error('备份包不是合法 JSON，请检查后重试。'));
      return;
    }
    const batch = await api('/restore/batches', {method: 'POST', data: {bundle}});
    state.restoreDetail = null;
    await update();
    location.hash = `restore/${batch.id}`;
  }, fail);

  submit('restore-verify-form', async () => {
    const form = document.getElementById('restore-verify-form');
    const batchId = form.dataset.batch;
    await api(`/restore/batches/${batchId}/verify`, {method: 'POST'});
    state.restoreDetail = await api(`/restore/batches/${batchId}`);
    await update();
  }, fail);

  document.querySelectorAll('.lookup-link').forEach(button => {
    button.addEventListener('click', async () => {
      try {
        state.restoreLookup = await api('/restore/lookup', {
          method: 'POST', data: {legacy_no: button.dataset.lookup}});
        await update();
      } catch (error) { fail(error); }
    });
  });

  submit('restore-lookup-form', async data => {
    state.restoreLookup = await api('/restore/lookup', {
      method: 'POST', data: {legacy_no: data.get('legacy_no')}});
    await update();
  }, fail);
}
