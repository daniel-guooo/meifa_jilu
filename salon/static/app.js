/* 美丽世界 · 美发业绩系统 前端（无依赖，纯 JS） */
'use strict';

// ============================================================ 工具
const $ = (s, el = document) => el.querySelector(s);
const CATS = ['cut', 'perm', 'dye', 'wash'];
const CAT = { cut: '剪发', perm: '烫发', dye: '染发', wash: '洗吹' };
const CARD = { new: '售卡', renew: '续卡' };
const PAYMODE = { commission: '提成', fixed: '固定工资', guarantee: '保底' };

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const cents = (v) => { const n = parseFloat(String(v ?? '').replace(/,/g, '')); return isNaN(n) ? 0 : Math.round(n * 100); };
const yuanStr = (c) => (c ? String(Math.round(c) / 100) : '');
const money = (c, dash = true) => {
  if (!c && dash) return '<span class="muted">-</span>';
  return (Math.round(c) / 100).toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
};
const pct = (r) => +(r * 100).toFixed(4);
const today = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };

async function api(path, opts = {}) {
  const res = await fetch('/api' + path, {
    method: opts.method || 'GET',
    headers: opts.body ? { 'Content-Type': 'application/json' } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
    credentials: 'same-origin',
  });
  if (res.status === 401 && path !== '/login') { showLogin(); throw new Error('请先登录'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const err = new Error(data.error || '出错了'); err.status = res.status; err.data = data; throw err; }
  return data;
}

let toastTimer;
function toast(msg, kind = '') {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast ' + kind;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.add('hidden'), kind === 'bad' ? 5000 : 2600);
}
function modal(html) { $('#modal-body').innerHTML = html; $('#modal').classList.remove('hidden'); return $('#modal-body'); }
function closeModal() { $('#modal').classList.add('hidden'); }
$('#modal-x').onclick = closeModal;
$('#modal').onclick = (e) => { if (e.target.id === 'modal') closeModal(); };

// ============================================================ 登录
let needsSetup = false;
function showLogin() {
  $('#shell').classList.add('hidden'); $('#login').classList.remove('hidden');
  $('#login-sub').textContent = needsSetup ? '第一次使用：请设置一个账号和密码' : '美发业绩系统 · 请登录';
  $('#login-btn').textContent = needsSetup ? '创建账号并进入' : '登录';
}
$('#login-form').onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    await api(needsSetup ? '/setup' : '/login', { method: 'POST', body: { username: f.get('username'), password: f.get('password') } });
    $('#login-err').textContent = '';
    boot();
  } catch (err) { $('#login-err').textContent = err.message; }
};
$('#logout').onclick = async () => { await api('/logout', { method: 'POST' }); needsSetup = false; showLogin(); };

// ============================================================ 共享数据
let EMPS = [], PRODS = [];
async function loadRefs() {
  [EMPS, PRODS] = await Promise.all([api('/employees'), api('/products')]);
}
const empById = (id) => EMPS.find((e) => e.id === +id);
const empName = (id) => (empById(id) || {}).name || '?';
const activeEmps = (role) => EMPS.filter((e) => e.active && (!role || e.role === role));
function empOptions(role, selected, allowEmpty = '请选择') {
  // 已停用但被选中的员工也要显示（编辑旧单子时）
  const list = EMPS.filter((e) => (!role || e.role === role) && (e.active || e.id === +selected));
  return (allowEmpty !== null ? `<option value="">${allowEmpty}</option>` : '') +
    list.map((e) => `<option value="${e.id}" ${e.id === +selected ? 'selected' : ''}>${esc(e.name)}${e.active ? '' : '（已停用）'}</option>`).join('');
}
function empKind(e) {
  if (e.role === 'stylist') return `<span class="tag">理发师·${e.client_type === 'own' ? '自己客人' : '店里客人'}</span>`;
  return '<span class="tag grey">助理</span>';
}

// ============================================================ 路由
const routes = {};
async function router() {
  closeModal();
  const [, page = 'new', arg] = location.hash.split('/');
  document.querySelectorAll('#nav a').forEach((a) => a.classList.toggle('on', a.getAttribute('href') === '#/' + page || (page === 'edit' && a.getAttribute('href') === '#/new')));
  const view = $('#view');
  try { await (routes[page] || routes.new)(view, arg); } catch (err) { if (err.message !== '请先登录') view.innerHTML = `<div class="card error">${esc(err.message)}</div>`; }
}
window.addEventListener('hashchange', router);

async function boot() {
  const me = await api('/me');
  needsSetup = me.needs_setup;
  if (!me.user) return showLogin();
  $('#who').textContent = me.user;
  $('#login').classList.add('hidden'); $('#shell').classList.remove('hidden');
  await loadRefs();
  router();
}

// ============================================================ 开单 / 改单
function blankPerson() { return { employee_id: '', amounts: {}, touched: {} }; }
function newTicketState() {
  return {
    id: null, ticket_no: '', biz_date: today(), is_regular: null, gender: '', note: '',
    items: [{ category: 'cut', amount: '' }],
    stylists: [blankPerson()], assistants: [blankPerson()],
    head_employee_id: '', head_category: '',
    products: [], cards: [], pay_card: '', pay_cash: '', cashTouched: false, errors: [],
  };
}
function stateFromTicket(t) {
  const s = newTicketState();
  Object.assign(s, { id: t.id, ticket_no: t.ticket_no, biz_date: t.biz_date, is_regular: t.is_regular, gender: t.gender || '', note: t.note || '' });
  s.items = t.items.map((i) => ({ category: i.category, amount: yuanStr(i.amount) }));
  const group = {};
  t.credits.forEach((c) => {
    group[c.employee_id] = group[c.employee_id] || { employee_id: c.employee_id, amounts: {}, touched: {} };
    group[c.employee_id].amounts[c.category] = yuanStr(c.amount + cents(group[c.employee_id].amounts[c.category]));
    group[c.employee_id].touched[c.category] = true;
  });
  const people = Object.values(group);
  s.stylists = people.filter((p) => (empById(p.employee_id) || {}).role === 'stylist');
  s.assistants = people.filter((p) => (empById(p.employee_id) || {}).role === 'assistant');
  if (!s.stylists.length) s.stylists = [];
  s.head_employee_id = t.head_employee_id || ''; s.head_category = t.head_category || '';
  s.products = t.products.map((p) => ({ product_id: p.product_id, qty: p.qty, amount: yuanStr(p.amount), main: p.main_employee_id, sub: p.sub_employee_id || '' }));
  s.cards = t.cards.map((c) => ({ kind: c.kind, amount: yuanStr(c.amount), staff: new Set(c.staff) }));
  s.pay_card = yuanStr(t.pay_card); s.pay_cash = yuanStr(t.pay_cash); s.cashTouched = true;
  return s;
}

const itemCats = (S) => [...new Set(S.items.map((i) => i.category))];
const itemSum = (S, cat) => S.items.filter((i) => i.category === cat).reduce((a, i) => a + cents(i.amount), 0);
function totals(S) {
  const items = S.items.reduce((a, i) => a + cents(i.amount), 0);
  const prods = S.products.reduce((a, p) => a + cents(p.amount), 0);
  const cards = S.cards.reduce((a, c) => a + cents(c.amount), 0);
  return { items, prods, cards, total: items + prods + cards };
}
// 账单变化时，自动把金额填给「还没手动改过」的第一个理发师
function autofill(S) {
  const p = S.stylists[0];
  if (!p) return;
  CATS.forEach((c) => {
    if (!p.touched[c]) p.amounts[c] = itemSum(S, c) ? yuanStr(itemSum(S, c)) : '';
  });
  if (!S.cashTouched) {
    const t = totals(S).total;
    S.pay_cash = yuanStr(Math.max(0, t - cents(S.pay_card)));
  }
  const cats = itemCats(S);
  if (cats.length === 1 && !S.head_category) S.head_category = cats[0];
  if (S.head_category && !cats.includes(S.head_category)) S.head_category = cats.length === 1 ? cats[0] : '';
  const sids = S.stylists.map((x) => +x.employee_id).filter(Boolean);
  if (!sids.includes(+S.head_employee_id)) S.head_employee_id = sids[0] || '';
}

function personBlock(S, role, idx) {
  const p = (role === 'stylist' ? S.stylists : S.assistants)[idx];
  const cats = itemCats(S);
  const inputs = cats.map((c) => `
    <span class="cat">${CAT[c]}</span>
    <input class="money" data-f="credit" data-role="${role}" data-i="${idx}" data-cat="${c}" value="${esc(p.amounts[c] || '')}" placeholder="0">`).join('');
  return `<div class="person">
    <div class="line">
      <select data-f="person" data-role="${role}" data-i="${idx}">${empOptions(role, p.employee_id, role === 'stylist' ? '选择理发师' : '选择助理')}</select>
      <span class="spacer"></span>
      <button class="btn ghost sm" data-act="fill" data-role="${role}" data-i="${idx}" title="把账单金额全部填给这个人">按账单填</button>
      <button class="btn ghost sm danger" data-act="del-person" data-role="${role}" data-i="${idx}">移除</button>
    </div>
    <div class="line">${inputs || '<span class="hint">先在左边填项目</span>'}</div>
  </div>`;
}

function renderTicketForm(view, S) {
  const t = totals(S);
  const diff = cents(S.pay_card) + cents(S.pay_cash) - t.total;
  const cats = itemCats(S);
  const sOpts = S.stylists.filter((x) => x.employee_id);
  view.innerHTML = `
  <h1>${S.id ? '修改单子 ' + esc(S.ticket_no) : '开单'} ${S.id ? '<a class="btn sm" href="#/new">新开一张</a>' : ''}</h1>
  <div class="card"><div class="row">
    <label><span class="req">单号</span><input data-f="ticket_no" value="${esc(S.ticket_no)}" placeholder="例 0019026" style="width:140px"></label>
    <label><span class="req">日期</span><input type="date" data-f="biz_date" value="${esc(S.biz_date)}" max="${today()}"></label>
    <label><span class="${S.items.length ? 'req' : ''}">新 / 熟（指定）</span><div class="seg">
      <button data-set="is_regular" data-v="0" class="${S.is_regular === false ? 'on' : ''}">新客</button>
      <button data-set="is_regular" data-v="1" class="${S.is_regular === true ? 'on' : ''}">熟客·指定</button></div></label>
    <label><span class="${S.items.length ? 'req' : ''}">男 / 女</span><div class="seg">
      <button data-set="gender" data-v="M" class="${S.gender === 'M' ? 'on' : ''}">男</button>
      <button data-set="gender" data-v="F" class="${S.gender === 'F' ? 'on' : ''}">女</button></div></label>
    <label style="flex:1">备注<input data-f="note" value="${esc(S.note)}"></label>
  </div></div>

  <div class="grid2">
    <div>
      <div class="card">
        <h2>项目（实收）</h2>
        ${S.items.map((it, i) => `<div class="line">
          <select data-f="item-cat" data-i="${i}">${CATS.map((c) => `<option value="${c}" ${it.category === c ? 'selected' : ''}>${CAT[c]}</option>`).join('')}</select>
          <input class="money" data-f="item-amt" data-i="${i}" value="${esc(it.amount)}" placeholder="金额">
          <button class="btn ghost sm danger" data-act="del-item" data-i="${i}">删</button></div>`).join('')}
        <button class="btn sm" data-act="add-item">+ 加项目</button>
        <div class="hint" style="margin-top:6px">洗剪吹算「剪发」；只洗吹算「洗吹」。填实际收的钱。</div>
      </div>
      <div class="card">
        <h2><span class="${S.items.length ? 'req' : ''}">人数记给</span></h2>
        <div class="line">
          <select data-f="head_employee_id">${sOpts.length ? sOpts.map((p) => `<option value="${p.employee_id}" ${+p.employee_id === +S.head_employee_id ? 'selected' : ''}>${esc(empName(p.employee_id))}</option>`).join('') : '<option value="">（先选理发师）</option>'}</select>
          <span>记在</span>
          <select data-f="head_category"><option value="">请选择项目</option>${cats.map((c) => `<option value="${c}" ${S.head_category === c ? 'selected' : ''}>${CAT[c]}</option>`).join('')}</select>
        </div>
        <div class="hint">一张单子只记 1 个人数，有多个项目时请自己选记在哪一项。新/熟、男/女也记在这个理发师身上。</div>
      </div>
      <div class="card">
        <h2>产品</h2>
        ${S.products.map((p, i) => `<div class="line">
          <select data-f="prod-id" data-i="${i}" style="max-width:170px"><option value="">选择产品</option>${PRODS.filter((x) => x.active || x.id === +p.product_id).map((x) => `<option value="${x.id}" ${x.id === +p.product_id ? 'selected' : ''}>${esc(x.name)}（库存 ${x.stock}）</option>`).join('')}</select>
          <input class="small" type="number" min="1" data-f="prod-qty" data-i="${i}" value="${esc(p.qty)}" title="数量">
          <input class="money" data-f="prod-amt" data-i="${i}" value="${esc(p.amount)}" placeholder="实收">
          <span class="hint">主</span><select data-f="prod-main" data-i="${i}">${empOptions(null, p.main, '选择')}</select>
          <span class="hint">副</span><select data-f="prod-sub" data-i="${i}">${empOptions(null, p.sub, '无')}</select>
          <button class="btn ghost sm danger" data-act="del-prod" data-i="${i}">删</button></div>`).join('')}
        <button class="btn sm" data-act="add-prod">+ 加产品</button>
      </div>
      <div class="card">
        <h2>售卡 / 续卡</h2>
        ${S.cards.map((c, i) => `<div class="person">
          <div class="line">
            <select data-f="card-kind" data-i="${i}">${Object.entries(CARD).map(([k, v]) => `<option value="${k}" ${c.kind === k ? 'selected' : ''}>${v}</option>`).join('')}</select>
            <input class="money" data-f="card-amt" data-i="${i}" value="${esc(c.amount)}" placeholder="金额">
            <span class="spacer"></span><button class="btn ghost sm danger" data-act="del-card" data-i="${i}">删</button></div>
          <div class="checks">${EMPS.filter((e) => e.active || c.staff.has(e.id)).map((e) => `<label><input type="checkbox" data-f="card-staff" data-i="${i}" value="${e.id}" ${c.staff.has(e.id) ? 'checked' : ''}>${esc(e.name)}</label>`).join('')}</div>
        </div>`).join('')}
        <button class="btn sm" data-act="add-card">+ 加售卡/续卡</button>
        <div class="hint" style="margin-top:6px">勾选卖卡的人（可以不是做头发的人）。理发师之间平分，助理之间平分。</div>
      </div>
    </div>
    <div>
      <div class="card">
        <h2><span class="${S.items.length ? 'req' : ''}">理发师</span> <span class="muted">（${S.stylists.length} 人）</span></h2>
        ${S.stylists.map((_, i) => personBlock(S, 'stylist', i)).join('')}
        <button class="btn sm" data-act="add-person" data-role="stylist">+ 加理发师</button>
      </div>
      <div class="card">
        <h2>助理 <span class="muted">（${S.assistants.length} 人）</span></h2>
        ${S.assistants.map((_, i) => personBlock(S, 'assistant', i)).join('')}
        <button class="btn sm" data-act="add-person" data-role="assistant">+ 加助理</button>
        <div class="hint" style="margin-top:6px">可以没有助理（保存时会提醒一下）。每个人只填他自己做的项目和金额，不做的空着。</div>
      </div>
    </div>
  </div>

  ${S.errors.length ? `<div class="card errbox"><b>还不能保存：</b><ul>${S.errors.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
  ${S.id ? '<div class="card"><h2>操作记录</h2><div id="tlogs" class="muted">加载中…</div></div>' : ''}
  <div class="sum-bar">
    <div>合计 <span class="big" id="sum-total">${money(t.total, false)}</span> 元
      <div class="hint" id="sum-parts">项目 ${money(t.items, false)} · 产品 ${money(t.prods, false)} · 卡 ${money(t.cards, false)}</div></div>
    <label>划卡 <input class="money" data-f="pay_card" value="${esc(S.pay_card)}"></label>
    <label>现金 <input class="money" data-f="pay_cash" value="${esc(S.pay_cash)}"></label>
    <span class="hint">微信/支付宝/团购都算现金</span>
    <span id="sum-diff" class="${diff ? 'diff-bad' : 'diff-ok'}">${diff ? (diff > 0 ? '多了 ' : '还差 ') + money(Math.abs(diff), false) + ' 元' : '✓ 金额对上了'}</span>
    <span class="spacer"></span>
    ${S.id ? '<button class="btn danger" data-act="delete">删除</button>' : ''}
    <button class="btn primary" data-act="save">${S.id ? '保存修改' : '保存单子'}</button>
  </div>`;
}

function updateSumBar(S) {
  const t = totals(S);
  const diff = cents(S.pay_card) + cents(S.pay_cash) - t.total;
  $('#sum-total').textContent = money(t.total, false);
  $('#sum-parts').textContent = `项目 ${money(t.items, false)} · 产品 ${money(t.prods, false)} · 卡 ${money(t.cards, false)}`;
  const d = $('#sum-diff');
  d.className = diff ? 'diff-bad' : 'diff-ok';
  d.textContent = diff ? (diff > 0 ? '多了 ' : '还差 ') + money(Math.abs(diff), false) + ' 元' : '✓ 金额对上了';
}

function payloadFromState(S) {
  const credits = [];
  [...S.stylists, ...S.assistants].forEach((p) => {
    if (!p.employee_id) return;
    itemCats(S).forEach((c) => { const a = cents(p.amounts[c]); if (a) credits.push({ employee_id: +p.employee_id, category: c, amount: a }); });
  });
  const ids = (list) => list.map((p) => +p.employee_id).filter(Boolean);
  return {
    ticket_no: S.ticket_no.trim(), biz_date: S.biz_date, is_regular: S.is_regular, gender: S.gender || null, note: S.note,
    stylist_ids: ids(S.stylists), assistant_ids: ids(S.assistants),
    items: S.items.filter((i) => cents(i.amount)).map((i) => ({ category: i.category, amount: cents(i.amount) })),
    credits,
    head_employee_id: S.items.length ? +S.head_employee_id || null : null,
    head_category: S.items.length ? S.head_category || null : null,
    products: S.products.map((p) => ({ product_id: +p.product_id, qty: +p.qty || 1, amount: cents(p.amount), main_employee_id: +p.main, sub_employee_id: +p.sub || null })),
    cards: S.cards.map((c) => ({ kind: c.kind, amount: cents(c.amount), staff: [...c.staff] })),
    pay_card: cents(S.pay_card), pay_cash: cents(S.pay_cash),
  };
}

function bindTicketForm(view, S) {
  const rerender = () => { renderTicketForm(view, S); if (S.id) loadTicketLogs(S.id); };
  const list = (role) => (role === 'stylist' ? S.stylists : S.assistants);

  view.oninput = (e) => {
    const el = e.target, f = el.dataset.f, i = +el.dataset.i;
    if (!f) return;
    if (['ticket_no', 'biz_date', 'note'].includes(f)) S[f] = el.value;
    else if (f === 'item-amt') { S.items[i].amount = el.value; autofill(S); syncPeopleInputs(view, S); }
    else if (f === 'credit') { const p = list(el.dataset.role)[i]; p.amounts[el.dataset.cat] = el.value; p.touched[el.dataset.cat] = true; }
    else if (f === 'prod-amt') { S.products[i].amount = el.value; autofill(S); }
    else if (f === 'card-amt') { S.cards[i].amount = el.value; autofill(S); }
    else if (f === 'pay_card') { S.pay_card = el.value; if (!S.cashTouched) { S.pay_cash = yuanStr(Math.max(0, totals(S).total - cents(S.pay_card))); $('[data-f=pay_cash]').value = S.pay_cash; } }
    else if (f === 'pay_cash') { S.pay_cash = el.value; S.cashTouched = el.value !== ''; }
    else return;
    if (!['ticket_no', 'biz_date', 'note'].includes(f)) {
      if (f !== 'pay_cash' && f !== 'pay_card' && !S.cashTouched) { const pc = $('[data-f=pay_cash]'); if (pc) pc.value = S.pay_cash; }
      updateSumBar(S);
    }
  };

  view.onchange = (e) => {
    const el = e.target, f = el.dataset.f, i = +el.dataset.i;
    if (!f) return;
    if (f === 'item-cat') { S.items[i].category = el.value; autofill(S); rerender(); }
    else if (f === 'person') { list(el.dataset.role)[i].employee_id = el.value; autofill(S); rerender(); }
    else if (f === 'head_employee_id' || f === 'head_category') { S[f] = el.value; }
    else if (f === 'prod-id') {
      const p = S.products[i]; p.product_id = el.value;
      const pr = PRODS.find((x) => x.id === +el.value);
      if (pr) p.amount = yuanStr(pr.sale_price * (+p.qty || 1));
      autofill(S); rerender();
    }
    else if (f === 'prod-qty') {
      const p = S.products[i]; p.qty = el.value;
      const pr = PRODS.find((x) => x.id === +p.product_id);
      if (pr) p.amount = yuanStr(pr.sale_price * (+p.qty || 1));
      autofill(S); rerender();
    }
    else if (f === 'prod-main') S.products[i].main = el.value;
    else if (f === 'prod-sub') S.products[i].sub = el.value;
    else if (f === 'card-kind') S.cards[i].kind = el.value;
    else if (f === 'card-staff') { el.checked ? S.cards[i].staff.add(+el.value) : S.cards[i].staff.delete(+el.value); }
  };

  view.onclick = async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.set) {
      e.preventDefault();
      if (b.dataset.set === 'is_regular') S.is_regular = b.dataset.v === '1';
      else S.gender = S.gender === b.dataset.v ? '' : b.dataset.v;
      return rerender();
    }
    const act = b.dataset.act, i = +b.dataset.i; if (!act) return;
    if (act === 'add-item') { S.items.push({ category: 'perm', amount: '' }); }
    else if (act === 'del-item') { S.items.splice(i, 1); autofill(S); }
    else if (act === 'add-person') { list(b.dataset.role).push(blankPerson()); }
    else if (act === 'del-person') { list(b.dataset.role).splice(i, 1); autofill(S); }
    else if (act === 'fill') {
      const p = list(b.dataset.role)[i];
      itemCats(S).forEach((c) => { p.amounts[c] = yuanStr(itemSum(S, c)); p.touched[c] = true; });
    }
    else if (act === 'add-prod') { S.products.push({ product_id: '', qty: 1, amount: '', main: S.stylists[0]?.employee_id || '', sub: S.assistants[0]?.employee_id || '' }); }
    else if (act === 'del-prod') { S.products.splice(i, 1); autofill(S); }
    else if (act === 'add-card') {
      const staff = new Set([...S.stylists, ...S.assistants].map((p) => +p.employee_id).filter(Boolean));
      S.cards.push({ kind: 'new', amount: '', staff });
    }
    else if (act === 'del-card') { S.cards.splice(i, 1); autofill(S); }
    else if (act === 'save') return saveTicket(S);
    else if (act === 'delete') {
      const reason = prompt(`删除单子 ${S.ticket_no}？\n删除后不算业绩，卖出的产品退回库存；以后可以在「单子」页的「已删除」里恢复。\n\n删除原因（可以不填）：`, '');
      if (reason === null) return;
      try { await api('/tickets/' + S.id, { method: 'DELETE', body: { reason } }); toast('已删除'); await loadRefs(); location.hash = '#/tickets'; }
      catch (err) { toast(err.message, 'bad'); }
      return;
    }
    rerender();
  };
}

function syncPeopleInputs(view, S) {
  // 只更新第一个理发师里没手动改过的输入框，不整页重画（避免打字时光标跳）
  const p = S.stylists[0]; if (!p) return;
  view.querySelectorAll('input[data-f=credit][data-role=stylist][data-i="0"]').forEach((inp) => {
    const c = inp.dataset.cat; if (!p.touched[c]) inp.value = p.amounts[c] || '';
  });
  // 项目类型集合没变时不需要重画；变了的情况由 change 事件处理
}

async function saveTicket(S, confirmed = false) {
  try {
    const body = { ...payloadFromState(S), confirmed };
    const r = S.id ? await api('/tickets/' + S.id, { method: 'PUT', body }) : await api('/tickets', { method: 'POST', body });
    S.errors = [];
    await loadRefs();
    if (r.warnings && r.warnings.length) toast('已保存。' + r.warnings.join('；'), 'warn');
    else toast(S.id ? '已保存修改' : `单子 ${body.ticket_no} 已保存`);
    if (S.id) location.hash = '#/tickets';
    else { const next = newTicketState(); next.biz_date = S.biz_date; const n = body.ticket_no.match(/^(.*?)(\d+)$/); if (n) next.ticket_no = n[1] + String(+n[2] + 1).padStart(n[2].length, '0'); renderTicketForm($('#view'), next); bindTicketForm($('#view'), next); window.scrollTo(0, 0); }
  } catch (err) {
    if (err.status === 409 && err.data.need_confirm) {
      // 提醒：确认后再保存一次
      if (confirm('请确认：\n\n· ' + err.data.need_confirm.join('\n· ') + '\n\n确定要保存吗？')) return saveTicket(S, true);
      return;
    }
    if (err.status === 400 && err.data.errors) {
      S.errors = err.data.errors;
      renderTicketForm($('#view'), S);
      if (S.id) loadTicketLogs(S.id);
      $('.errbox').scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    toast(err.message, 'bad');
  }
}

const LOG_ACTION = { create: '新建', update: '修改', delete: '删除', restore: '恢复' };
function logsHtml(logs) {
  if (!logs.length) return '<span class="muted">没有记录</span>';
  return `<table><thead><tr><th style="width:150px">时间</th><th style="width:60px">操作</th><th style="width:90px">账号</th><th>内容</th></tr></thead><tbody>
    ${logs.map((l) => `<tr><td>${l.created_at.slice(0, 16).replace('T', ' ')}</td><td><span class="tag ${l.action === 'delete' ? '' : 'grey'}">${LOG_ACTION[l.action]}</span></td>
      <td>${esc(l.username || '')}</td><td style="white-space:pre-line">${esc(l.detail || (l.action === 'delete' ? '（没有填原因）' : ''))}</td></tr>`).join('')}</tbody></table>`;
}
async function loadTicketLogs(id) {
  const el = $('#tlogs'); if (!el) return;
  el.innerHTML = logsHtml(await api(`/tickets/${id}/logs`));
}

routes.new = async (view) => {
  if (!activeEmps('stylist').length) {
    view.innerHTML = `<div class="card"><h2>还没有员工</h2><p>请先到 <a href="#/employees">员工</a> 页面添加理发师和助理。</p></div>`;
    return;
  }
  const S = newTicketState();
  renderTicketForm(view, S); bindTicketForm(view, S);
};
routes.edit = async (view, id) => {
  const t = await api('/tickets/' + id);
  if (t.deleted_at) {
    view.innerHTML = `<h1>单子 ${esc(t.ticket_no)} <span class="tag">已删除</span></h1>
      <div class="card">这张单子已经删除了，不算业绩。要修改请先恢复。 <button class="btn primary sm" id="rst">恢复这张单子</button></div>
      <div class="card"><h2>操作记录</h2><div id="tlogs"></div></div>`;
    $('#rst').onclick = () => restoreTicket(t.id, t.ticket_no, () => router());
    return loadTicketLogs(t.id);
  }
  const S = stateFromTicket(t);
  renderTicketForm(view, S); bindTicketForm(view, S); loadTicketLogs(S.id);
};

async function restoreTicket(id, no, done) {
  if (!confirm(`恢复单子 ${no}？恢复后重新算业绩，产品会再从库存里扣掉。`)) return;
  try {
    const r = await api(`/tickets/${id}/restore`, { method: 'POST' });
    await loadRefs();
    toast(r.warnings && r.warnings.length ? '已恢复。' + r.warnings.join('；') : '已恢复', r.warnings && r.warnings.length ? 'warn' : '');
    done();
  } catch (err) { toast(err.message, 'bad'); }
}

// ============================================================ 单子列表
routes.tickets = async (view) => {
  const st = routes.tickets.st || (routes.tickets.st = { from: today(), to: today(), q: '', deleted: false });
  view.innerHTML = `<h1>单子</h1>
  <div class="card"><div class="row">
    <label>从<input type="date" id="tf" value="${st.from}"></label>
    <label>到<input type="date" id="tt" value="${st.to}"></label>
    <label>单号<input id="tq" value="${esc(st.q)}" placeholder="搜索单号"></label>
    <button class="btn primary" id="tgo">查询</button>
    <div class="seg"><button id="tnorm" class="${!st.deleted ? 'on' : ''}">正常</button><button id="tdel" class="${st.deleted ? 'on' : ''}">已删除</button></div>
    <span class="spacer"></span><a class="btn" href="#/new">+ 开单</a>
  </div></div><div class="card scroll" id="tlist">加载中…</div>`;
  const load = async () => {
    st.from = $('#tf').value; st.to = $('#tt').value || st.from; st.q = $('#tq').value;
    const ts = await api(`/tickets?from=${st.from}&to=${st.to}&q=${encodeURIComponent(st.q)}${st.deleted ? '&deleted=1' : ''}`);
    const sum = ts.reduce((a, t) => ({ total: a.total + t.total, card: a.card + t.pay_card, cash: a.cash + t.pay_cash }), { total: 0, card: 0, cash: 0 });
    $('#tlist').innerHTML = ts.length ? `<table><thead><tr><th>日期</th><th>单号</th><th>项目</th><th>理发师 / 助理</th><th>人数记给</th><th>产品 / 卡</th><th class="num">合计</th><th class="num">划卡</th><th class="num">现金</th><th></th></tr></thead><tbody>
      ${ts.map((t) => {
        const people = [...new Set(t.credits.map((c) => c.employee_id))].map((id) => `${esc(empName(id))}<span class="muted">(${t.credits.filter((c) => c.employee_id === id).map((c) => CAT[c.category] + money(c.amount, false)).join('、')})</span>`).join('<br>');
        const extra = [...t.products.map((p) => `${esc((PRODS.find((x) => x.id === p.product_id) || {}).name || '产品')}×${p.qty}`), ...t.cards.map((c) => CARD[c.kind] + money(c.amount, false))].join('<br>');
        return `<tr><td>${t.biz_date}</td><td><b>${esc(t.ticket_no)}</b></td>
          <td>${t.items.map((i) => CAT[i.category] + ' ' + money(i.amount, false)).join('<br>') || '<span class="muted">-</span>'}</td>
          <td>${people || '<span class="muted">-</span>'}</td>
          <td>${t.head_category ? `${esc(empName(t.head_employee_id))}·${CAT[t.head_category]} ${t.is_regular ? '<span class="tag green">熟</span>' : '<span class="tag grey">新</span>'} ${t.gender === 'M' ? '男' : t.gender === 'F' ? '女' : ''}` : '<span class="muted">-</span>'}</td>
          <td>${extra || '<span class="muted">-</span>'}</td>
          <td class="num"><b>${money(t.total)}</b></td><td class="num">${money(t.pay_card)}</td><td class="num">${money(t.pay_cash)}</td>
          <td style="white-space:nowrap">${st.deleted ? `<button class="btn sm" data-restore="${t.id}" data-no="${esc(t.ticket_no)}">恢复</button>` : `<a class="btn sm" href="#/edit/${t.id}">修改</a>`} <button class="btn ghost sm" data-logs="${t.id}" data-no="${esc(t.ticket_no)}">记录</button></td></tr>`;
      }).join('')}</tbody>
      <tfoot><tr><td colspan="6">共 ${ts.length} 张</td><td class="num">${money(sum.total)}</td><td class="num">${money(sum.card)}</td><td class="num">${money(sum.cash)}</td><td></td></tr></tfoot></table>`
      : `<div class="muted">这段时间没有${st.deleted ? '删除的' : ''}单子</div>`;
    $('#tlist').querySelectorAll('[data-restore]').forEach((b) => (b.onclick = () => restoreTicket(+b.dataset.restore, b.dataset.no, load)));
    $('#tlist').querySelectorAll('[data-logs]').forEach((b) => (b.onclick = async () => {
      modal(`<h2>单子 ${esc(b.dataset.no)} · 操作记录</h2>${logsHtml(await api(`/tickets/${b.dataset.logs}/logs`))}`);
    }));
  };
  $('#tnorm').onclick = () => { st.deleted = false; routes.tickets(view); };
  $('#tdel').onclick = () => { st.deleted = true; routes.tickets(view); };
  $('#tgo').onclick = load;
  $('#tq').onkeydown = (e) => { if (e.key === 'Enter') load(); };
  await load();
};

// ============================================================ 看板
function peopleTable(rows, { pay = false, clickable = false } = {}) {
  const sum = (k) => rows.reduce((a, r) => a + (typeof k === 'function' ? k(r) : r[k]), 0);
  return `<table><thead><tr>
    <th>员工</th><th class="num">客数</th><th class="num">指定</th><th class="num">男/女</th>
    ${CATS.map((c) => `<th class="num">${CAT[c]}</th>`).join('')}
    <th class="num">劳动业绩</th><th class="num">产品(主)</th><th class="num">售卡</th><th class="num">续卡</th>
    <th class="num">总业绩</th><th class="num">烫染率</th>
    <th class="num">手工提成</th><th class="num">产品提成</th><th class="num">卡提成</th><th class="num">阶梯</th><th class="num">提成合计</th>
    ${pay ? '<th class="num">应发工资</th>' : ''}</tr></thead><tbody>
    ${rows.map((r) => {
      const e = r.employee;
      return `<tr class="${e.active ? '' : 'inactive'}">
      <td>${clickable ? `<a href="#" data-emp="${e.id}">${esc(e.name)}</a>` : esc(e.name)} ${e.role === 'stylist' ? '' : '<span class="tag grey">助理</span>'} ${e.pay_mode !== 'commission' ? `<span class="tag">${PAYMODE[e.pay_mode]}</span>` : ''}</td>
      <td class="num">${r.head_total || '<span class="muted">-</span>'}</td><td class="num">${r.regular || '<span class="muted">-</span>'}</td>
      <td class="num">${r.male || r.female ? r.male + '/' + r.female : '<span class="muted">-</span>'}</td>
      ${CATS.map((c) => `<td class="num" title="${r.heads[c]} 人">${money(r.labor[c])}${r.heads[c] ? `<div class="hint">${r.heads[c]}人</div>` : ''}</td>`).join('')}
      <td class="num"><b>${money(r.labor_total)}</b></td><td class="num">${money(r.product_main)}</td>
      <td class="num">${money(r.card_new)}</td><td class="num">${money(r.card_renew)}</td>
      <td class="num"><b>${money(r.performance)}</b></td>
      <td class="num">${r.head_total ? Math.round(r.perm_dye_rate * 100) + '%' : '<span class="muted">-</span>'}</td>
      <td class="num">${money(r.labor_comm)}</td><td class="num">${money(r.product_comm)}</td><td class="num">${money(r.card_comm)}</td>
      <td class="num">${money(r.tier_comm)}</td><td class="num"><b>${money(r.commission_total)}</b></td>
      ${pay ? `<td class="num"><b>${money(r.pay, false)}</b></td>` : ''}</tr>`;
    }).join('')}</tbody>
    <tfoot><tr><td>合计</td><td class="num">${sum('head_total')}</td><td class="num">${sum('regular')}</td><td class="num">${sum('male')}/${sum('female')}</td>
    ${CATS.map((c) => `<td class="num">${money(sum((r) => r.labor[c]))}</td>`).join('')}
    <td class="num">${money(sum('labor_total'))}</td><td class="num">${money(sum('product_main'))}</td><td class="num">${money(sum('card_new'))}</td><td class="num">${money(sum('card_renew'))}</td>
    <td class="num">${money(sum('performance'))}</td><td></td>
    <td class="num">${money(sum('labor_comm'))}</td><td class="num">${money(sum('product_comm'))}</td><td class="num">${money(sum('card_comm'))}</td><td class="num">${money(sum('tier_comm'))}</td><td class="num">${money(sum('commission_total'))}</td>
    ${pay ? `<td class="num">${money(sum('pay'))}</td>` : ''}</tr></tfoot></table>
    <div class="hint" style="margin-top:8px">个人业绩里理发师和助理都记全额，所以「合计」那一行会比全店业绩大；全店业绩看上面的卡片。</div>`;
}

function storeKpis(s) {
  const permDye = s.head_total ? Math.round((s.heads.perm + s.heads.dye) / s.head_total * 100) : 0;
  return `<div class="kpis">
    <div class="kpi main"><div class="k">总业绩（劳动+产品）</div><div class="v">${money(s.performance, false)}</div><div class="s">实收 ${money(s.income, false)}</div></div>
    <div class="kpi"><div class="k">劳动业绩</div><div class="v">${money(s.labor_total, false)}</div><div class="s">${CATS.map((c) => CAT[c] + ' ' + money(s.labor[c], false)).join(' · ')}</div></div>
    <div class="kpi"><div class="k">产品</div><div class="v">${money(s.product, false)}</div></div>
    <div class="kpi"><div class="k">售卡 / 续卡</div><div class="v">${money(s.card_new + s.card_renew, false)}</div><div class="s">售 ${money(s.card_new, false)} · 续 ${money(s.card_renew, false)}</div></div>
    <div class="kpi"><div class="k">划卡 / 现金</div><div class="v">${money(s.pay_card, false)}</div><div class="s">现金 ${money(s.pay_cash, false)}</div></div>
    <div class="kpi"><div class="k">客数 / 单数</div><div class="v">${s.head_total} <span style="font-size:14px" class="muted">/ ${s.tickets}</span></div><div class="s">指定 ${s.regular} · 男 ${s.male} 女 ${s.female} · 烫染率 ${permDye}%</div></div>
  </div>`;
}

routes.dashboard = async (view) => {
  const st = routes.dashboard.st || (routes.dashboard.st = { period: 'day', date: today() });
  const d = await api(`/dashboard?period=${st.period}&date=${st.date}`);
  const label = { day: '今天', week: '本周', month: '本月' };
  view.innerHTML = `<h1>看板 <span class="muted" style="font-size:14px;font-weight:400">${d.date_from}${d.date_to !== d.date_from ? ' ~ ' + d.date_to : ''}</span></h1>
    <div class="row" style="margin-bottom:16px">
      <div class="seg">${Object.entries(label).map(([k, v]) => `<button data-p="${k}" class="${st.period === k ? 'on' : ''}">${st.date === today() ? v : { day: '当天', week: '那一周', month: '那个月' }[k]}</button>`).join('')}</div>
      <input type="date" id="dd" value="${st.date}">
      ${st.date !== today() ? '<button class="btn sm" id="dtoday">回到今天</button>' : ''}
    </div>
    ${storeKpis(d.store)}
    <div class="card scroll"><h2>每个人</h2>${peopleTable(d.people)}</div>`;
  view.querySelectorAll('[data-p]').forEach((b) => (b.onclick = () => { st.period = b.dataset.p; router(); }));
  $('#dd').onchange = (e) => { st.date = e.target.value || today(); router(); };
  if ($('#dtoday')) $('#dtoday').onclick = () => { st.date = today(); router(); };
};

// ============================================================ 工资
routes.payroll = async (view) => {
  const st = routes.payroll.st || (routes.payroll.st = { month: today().slice(0, 7) });
  const d = await api(`/payroll?month=${st.month}`);
  view.innerHTML = `<h1>月度工资</h1>
    <div class="row" style="margin-bottom:16px">
      <input type="month" id="pm" value="${st.month}">
      <span class="spacer"></span>
      <a class="btn primary" href="/api/export?month=${st.month}">导出 Excel</a>
    </div>
    ${storeKpis(d.store)}
    <div class="card scroll"><h2>工资（${st.month}） · 应发合计 ${money(d.pay_total, false)} 元</h2>${peopleTable(d.people, { pay: true, clickable: true })}
    <div class="hint">点名字可以看这个人每一笔的明细和阶梯奖励是怎么算的。</div></div>`;
  $('#pm').onchange = (e) => { st.month = e.target.value; router(); };
  view.querySelectorAll('[data-emp]').forEach((a) => (a.onclick = (e) => { e.preventDefault(); showEntries(+a.dataset.emp, st.month); }));
};

async function showEntries(eid, month) {
  const rows = await api(`/employees/${eid}/entries?month=${month}`);
  modal(`<h2>${esc(empName(eid))} · ${month} 每一笔明细</h2>
    <div class="scroll"><table><thead><tr><th>日期</th><th>单号</th><th class="num">劳动</th><th class="num">产品主/副</th><th class="num">卡(份额)</th>
    <th class="num">这笔之前累计</th><th class="num">手工</th><th class="num">产品</th><th class="num">卡</th><th class="num">阶梯</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${r.biz_date}</td><td><a href="#/edit/${r.ticket_id}" onclick="document.getElementById('modal').classList.add('hidden')">${esc(r.ticket_no)}</a></td>
      <td class="num">${money(r.labor_total)}</td><td class="num">${money(r.product_main)} / ${money(r.product_sub)}</td><td class="num">${money(r.card_new + r.card_renew)}</td>
      <td class="num">${money(r.cumulative_before, false)}</td>
      <td class="num">${money(r.labor_comm)}</td><td class="num">${money(r.product_comm)}</td><td class="num">${money(r.card_comm)}</td>
      <td class="num">${r.tier_rate ? money(r.tier_comm) + ` <span class="hint">(${pct(r.tier_rate)}%)</span>` : '<span class="muted">-</span>'}</td></tr>`).join('') || '<tr><td colspan="10" class="muted">这个月没有记录</td></tr>'}
    </tbody></table></div>`);
}

// ============================================================ 员工
let DEFAULTS = null;
routes.employees = async (view) => {
  DEFAULTS = DEFAULTS || await api('/employees/defaults');
  await loadRefs();
  view.innerHTML = `<h1>员工 <button class="btn primary sm" id="enew">+ 新建员工</button></h1>
  <div class="card scroll"><table><thead><tr><th>名字</th><th>类型</th><th>工资方式</th><th class="num">手工提成</th><th class="num">售卡/续卡</th><th class="num">产品主/副</th><th>阶梯</th><th>状态</th><th></th></tr></thead><tbody>
  ${EMPS.map((e) => { const r = e.rates; return `<tr class="${e.active ? '' : 'inactive'}"><td><b>${esc(e.name)}</b></td><td>${empKind(e)}</td>
    <td>${PAYMODE[e.pay_mode]}${e.pay_mode === 'fixed' ? ' ' + money(e.fixed_salary, false) : e.pay_mode === 'guarantee' ? ' ' + money(e.guarantee_amount, false) : ''}</td>
    <td class="num">${r.labor_cost_rate ? `扣${pct(r.labor_cost_rate)}%后 ` : ''}${pct(r.labor_rate)}%</td>
    <td class="num">${pct(r.card_new_rate)}% / ${pct(r.card_renew_rate)}%</td>
    <td class="num">扣${pct(r.product_cost_rate)}%后 ${pct(r.product_main_rate)}% / ${pct(r.product_sub_rate)}%</td>
    <td>${r.tiers.length ? r.tiers.map(([t, p]) => `${t / 1000000}万+${pct(p)}%`).join(' ') : '<span class="muted">-</span>'}</td>
    <td>${e.active ? '<span class="tag green">在职</span>' : '<span class="tag grey">停用</span>'}</td>
    <td><button class="btn sm" data-edit="${e.id}">修改</button></td></tr>`; }).join('') || '<tr><td colspan="9" class="muted">还没有员工</td></tr>'}
  </tbody></table></div>`;
  $('#enew').onclick = () => employeeForm(null);
  view.querySelectorAll('[data-edit]').forEach((b) => (b.onclick = () => employeeForm(empById(b.dataset.edit))));
};

function employeeForm(e) {
  const isNew = !e;
  const st = e ? { role: e.role, client_type: e.client_type || 'shop', name: e.name, pay_mode: e.pay_mode, fixed: yuanStr(e.fixed_salary), guarantee: yuanStr(e.guarantee_amount), active: e.active, rates: JSON.parse(JSON.stringify(e.rates)) }
    : { role: '', client_type: 'shop', name: '', pay_mode: 'commission', fixed: '', guarantee: '', active: true, rates: null };
  const defaultsFor = () => JSON.parse(JSON.stringify(st.role === 'assistant' ? DEFAULTS.assistant : st.client_type === 'own' ? DEFAULTS.stylist_own : DEFAULTS.stylist_shop));
  const rateFields = [['labor_rate', '手工提成 %'], ['labor_cost_rate', '手工先扣成本 %'], ['card_new_rate', '售卡 %'], ['card_renew_rate', '续卡 %'], ['product_main_rate', '产品 主 %'], ['product_sub_rate', '产品 副 %'], ['product_cost_rate', '产品先扣成本 %']];
  const draw = () => {
    if (st.role && !st.rates) st.rates = defaultsFor();
    const body = modal(`<h2>${isNew ? '新建员工' : '修改 ' + esc(e.name)}</h2>
      ${isNew ? `<div class="row" style="margin-bottom:14px"><label>先选类型<div class="seg">
        <button data-role="stylist" class="${st.role === 'stylist' ? 'on' : ''}">理发师</button>
        <button data-role="assistant" class="${st.role === 'assistant' ? 'on' : ''}">助理</button></div></label></div>` : ''}
      ${!st.role ? '<div class="muted">请先选择：理发师 还是 助理</div>' : `
      <div class="form-grid">
        <label>名字<input id="f-name" value="${esc(st.name)}" placeholder="${st.role === 'stylist' ? '例：钱老师-店里客人' : '例：莉莉'}"></label>
        ${st.role === 'stylist' ? `<label>客人类型<select id="f-ct" ${isNew ? '' : 'disabled'}><option value="shop" ${st.client_type === 'shop' ? 'selected' : ''}>店里的客人（扣10%后40%）</option><option value="own" ${st.client_type === 'own' ? 'selected' : ''}>自己的客人（直接50%）</option></select></label>` : ''}
        <label>工资方式<select id="f-pm">${Object.entries(PAYMODE).map(([k, v]) => `<option value="${k}" ${st.pay_mode === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        ${st.pay_mode === 'fixed' ? `<label>固定工资（元/月）<input id="f-fixed" class="money" value="${esc(st.fixed)}"></label>` : ''}
        ${st.pay_mode === 'guarantee' ? `<label>保底（元/月）<input id="f-g" class="money" value="${esc(st.guarantee)}"></label>` : ''}
        ${!isNew ? `<label>状态<select id="f-act"><option value="1" ${st.active ? 'selected' : ''}>在职</option><option value="0" ${!st.active ? 'selected' : ''}>停用</option></select></label>` : ''}
      </div>
      <div class="hint" style="margin:8px 0 14px">${st.pay_mode === 'fixed' ? '固定工资：照常记业绩，但没有任何提成。' : st.pay_mode === 'guarantee' ? '保底：(手工+产品+售卡续卡提成+阶梯) 不够保底就发保底，超过按实际发。' : '按提成发工资。'}</div>
      <h2>提成比例 <span class="hint">${isNew ? '已按类型填好默认值，可以改' : '改了以后，只对之后录入的单子生效'}</span></h2>
      <div class="form-grid">${rateFields.map(([k, l]) => `<label>${l}<input class="small" data-rate="${k}" value="${pct(st.rates[k])}"></label>`).join('')}</div>
      ${st.role === 'stylist' ? `<h2 style="margin-top:14px">阶梯奖励 <span class="hint">当月累计超过门槛后，之后每一笔多拿的比例</span></h2>
        <div id="tiers">${st.rates.tiers.length ? '' : '<div class="hint" style="margin-bottom:6px">没有阶梯：这个理发师不参加阶梯奖励。</div>'}${st.rates.tiers.map(([t, p], i) => `<div class="line">超过 <input class="money" data-tt="${i}" value="${t / 100}"> 元，之后每笔加 <input class="small" data-tp="${i}" value="${pct(p)}"> % <button class="btn ghost sm danger" data-tdel="${i}">删</button></div>`).join('')}</div>
        <button class="btn sm" id="tadd">+ 加一档</button>` : ''}
      <div class="row" style="margin-top:18px"><span class="spacer"></span><button class="btn primary" id="f-save">${isNew ? '创建' : '保存'}</button></div>
      <div class="error" id="f-err"></div>`}`);
    const collect = () => {
      if (!st.role) return;
      st.name = $('#f-name').value;
      if ($('#f-ct')) st.client_type = $('#f-ct').value;
      st.pay_mode = $('#f-pm').value;
      if ($('#f-fixed')) st.fixed = $('#f-fixed').value;
      if ($('#f-g')) st.guarantee = $('#f-g').value;
      if ($('#f-act')) st.active = $('#f-act').value === '1';
      body.querySelectorAll('[data-rate]').forEach((inp) => { st.rates[inp.dataset.rate] = (parseFloat(inp.value) || 0) / 100; });
      if (st.role === 'stylist') st.rates.tiers = st.rates.tiers.map((_, i) => [cents(body.querySelector(`[data-tt="${i}"]`).value), (parseFloat(body.querySelector(`[data-tp="${i}"]`).value) || 0) / 100]);
    };
    body.querySelectorAll('[data-role]').forEach((b) => (b.onclick = () => { collect(); st.role = b.dataset.role; st.rates = defaultsFor(); draw(); }));
    if (!st.role) return;
    $('#f-pm').onchange = () => { collect(); draw(); };
    if ($('#f-ct')) $('#f-ct').onchange = () => { collect(); st.rates = defaultsFor(); draw(); };
    if ($('#tadd')) $('#tadd').onclick = () => { collect(); const last = st.rates.tiers[st.rates.tiers.length - 1]; st.rates.tiers.push([last ? last[0] + 1000000 : 4000000, 0.03]); draw(); };
    body.querySelectorAll('[data-tdel]').forEach((b) => (b.onclick = () => { collect(); st.rates.tiers.splice(+b.dataset.tdel, 1); draw(); }));
    $('#f-save').onclick = async () => {
      collect();
      const payload = { role: st.role, client_type: st.role === 'stylist' ? st.client_type : null, name: st.name, pay_mode: st.pay_mode,
        fixed_salary: cents(st.fixed), guarantee_amount: cents(st.guarantee), active: st.active, rates: st.rates };
      try {
        if (isNew) await api('/employees', { method: 'POST', body: payload });
        else await api('/employees/' + e.id, { method: 'PUT', body: payload });
        closeModal(); toast('已保存'); router();
      } catch (err) { $('#f-err').textContent = err.message; }
    };
  };
  draw();
}

// ============================================================ 产品
routes.products = async (view) => {
  await loadRefs();
  view.innerHTML = `<h1>产品 <button class="btn primary sm" id="pnew">+ 新建产品</button></h1>
  <div class="card scroll"><table><thead><tr><th>产品</th><th class="num">进价</th><th class="num">售价</th><th class="num">库存</th><th>状态</th><th></th></tr></thead><tbody>
  ${PRODS.map((p) => `<tr class="${p.active ? '' : 'inactive'}"><td><b>${esc(p.name)}</b></td><td class="num">${money(p.cost_price)}</td><td class="num">${money(p.sale_price)}</td>
    <td class="num ${p.stock < 0 ? 'diff-bad' : ''}">${p.stock}</td><td>${p.active ? '<span class="tag green">在售</span>' : '<span class="tag grey">停用</span>'}</td>
    <td><button class="btn sm" data-in="${p.id}">进货</button> <button class="btn sm" data-ed="${p.id}">修改</button> <button class="btn sm" data-log="${p.id}">库存记录</button></td></tr>`).join('') || '<tr><td colspan="6" class="muted">还没有产品</td></tr>'}
  </tbody></table><div class="hint" style="margin-top:8px">产品提成统一按「售价扣 17%」算；进价只用来看利润和库存。</div></div>`;
  $('#pnew').onclick = () => productForm(null);
  view.querySelectorAll('[data-ed]').forEach((b) => (b.onclick = () => productForm(PRODS.find((p) => p.id === +b.dataset.ed))));
  view.querySelectorAll('[data-in]').forEach((b) => (b.onclick = () => stockForm(PRODS.find((p) => p.id === +b.dataset.in))));
  view.querySelectorAll('[data-log]').forEach((b) => (b.onclick = () => stockLog(PRODS.find((p) => p.id === +b.dataset.log))));
};

function productForm(p) {
  const body = modal(`<h2>${p ? '修改 ' + esc(p.name) : '新建产品'}</h2>
    <div class="form-grid">
      <label>名字<input id="p-name" value="${esc(p ? p.name : '')}"></label>
      <label>进价（元）<input id="p-cost" class="money" value="${p ? yuanStr(p.cost_price) : ''}"></label>
      <label>售价（元）<input id="p-price" class="money" value="${p ? yuanStr(p.sale_price) : ''}"></label>
      ${p ? `<label>状态<select id="p-act"><option value="1" ${p.active ? 'selected' : ''}>在售</option><option value="0" ${!p.active ? 'selected' : ''}>停用</option></select></label>` : '<label>初始库存<input id="p-stock" class="small" type="number" value="0"></label>'}
    </div>
    <div class="row" style="margin-top:16px"><span class="spacer"></span><button class="btn primary" id="p-save">保存</button></div><div class="error" id="p-err"></div>`);
  $('#p-save').onclick = async () => {
    const d = { name: $('#p-name').value, cost_price: cents($('#p-cost').value), sale_price: cents($('#p-price').value) };
    try {
      if (p) await api('/products/' + p.id, { method: 'PUT', body: { ...d, active: $('#p-act').value === '1' } });
      else await api('/products', { method: 'POST', body: { ...d, stock: +$('#p-stock').value || 0 } });
      closeModal(); toast('已保存'); router();
    } catch (err) { $('#p-err').textContent = err.message; }
  };
}

function stockForm(p) {
  modal(`<h2>${esc(p.name)} · 进货 / 调整库存</h2><div class="muted" style="margin-bottom:10px">当前库存 ${p.stock}</div>
    <div class="form-grid">
      <label>类型<select id="s-r"><option value="purchase">进货（加库存）</option><option value="adjust">盘点调整（可填负数）</option></select></label>
      <label>数量<input id="s-q" class="small" type="number" value="1"></label>
      <label>这次进价（元，可不填）<input id="s-c" class="money" value="${yuanStr(p.cost_price)}"></label>
      <label>备注<input id="s-n"></label>
    </div>
    <div class="row" style="margin-top:16px"><span class="spacer"></span><button class="btn primary" id="s-save">确定</button></div><div class="error" id="s-err"></div>`);
  $('#s-save').onclick = async () => {
    try {
      await api(`/products/${p.id}/stock`, { method: 'POST', body: { reason: $('#s-r').value, qty: +$('#s-q').value, unit_cost: $('#s-c').value === '' ? null : cents($('#s-c').value), note: $('#s-n').value } });
      closeModal(); toast('库存已更新'); router();
    } catch (err) { $('#s-err').textContent = err.message; }
  };
}

async function stockLog(p) {
  const logs = await api(`/products/${p.id}/logs`);
  const R = { purchase: '进货', sale: '卖出', sale_revert: '改单/删单退回', adjust: '盘点调整' };
  modal(`<h2>${esc(p.name)} · 库存记录</h2><table><thead><tr><th>时间</th><th>类型</th><th class="num">变动</th><th>单号</th><th class="num">进价</th><th>备注</th></tr></thead><tbody>
    ${logs.map((l) => `<tr><td>${l.created_at.slice(0, 16).replace('T', ' ')}</td><td>${R[l.reason]}</td><td class="num">${l.change > 0 ? '+' : ''}${l.change}</td><td>${esc(l.ticket_no || '')}</td><td class="num">${l.unit_cost != null ? money(l.unit_cost) : ''}</td><td>${esc(l.note || '')}</td></tr>`).join('') || '<tr><td colspan="6" class="muted">没有记录</td></tr>'}
  </tbody></table>`);
}

boot();
