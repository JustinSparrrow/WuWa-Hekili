const el = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g,
  c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
let CHARS = [], P = null, CUR = null, ICONS = null, ICON_TARGET = null;
let SHOW_HIDDEN = false;

async function api(path, body){
  const opt = body === undefined ? {} :
    {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}
let flashTimer = null;
function flash(msg){
  el('#stat').textContent = msg;
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => { el('#stat').textContent = ''; }, 1800);
}
const pic = i => (P && P.icons[i]) || '';

function drawList(q){
  const kw = (q || '').trim().toLowerCase();
  el('#chars').innerHTML = CHARS.filter(c =>
      !kw || c.cn.includes(kw) || c.en.toLowerCase().includes(kw))
    .map(c => `<div class="citem ${c.en === CUR ? 'on' : ''}" data-en="${esc(c.en)}">
        <div class="dot" style="background:${c.color}22;color:${c.color}">${esc(c.cn.slice(0,1))}</div>
        <span>${esc(c.cn)}</span><i>${esc(c.element || '')}</i></div>`).join('');
  el('#chars').querySelectorAll('.citem').forEach(n => {
    n.onclick = () => openChar(n.dataset.en);
  });
}

async function openChar(en){
  CUR = en;
  localStorage.setItem('admin.char', en);
  try {
    P = await api('/api/admin/char?en=' + encodeURIComponent(en)
                  + (SHOW_HIDDEN ? '&all=1' : ''));
  } catch (e) { alert('读不到：' + e.message); return; }
  drawList(el('#q').value);
  drawTable();
}

function options(list, cur){
  return list.map(o => `<option value="${esc(o.value)}"
    ${o.value === cur ? 'selected' : ''}>${esc(o.label)}</option>`).join('');
}
function groupOptions(cur){
  return P.groups.map(g => `<option value="${esc(g.slot)}"
    ${g.slot === cur ? 'selected' : ''}>${esc(g.label)}</option>`).join('');
}
function typeOptions(cur){
  return `<option value="" ${cur ? '' : 'selected'}>（按名字自动判）</option>`
       + options(P.types, cur);
}

function drawTable(){
  const c = P.char;
  el('#title').textContent = c.cn;
  el('#sub').textContent = (c.element || '') + ' · ' + c.en
    + ' · ' + c.cats.reduce((a, x) => a + x.items.length, 0) + ' 条动作';
  const parts = c.cats.map(cat => `
    <section class="cat" data-slot="${esc(cat.slot)}">
      <header>
        <input class="catlab" value="${esc(cat.label)}" title="分类显示名（回车保存）">
        <span class="sk">${esc(cat.skill || '')}</span>
        <span class="cnt">${cat.items.length} 条</span>
      </header>
      ${cat.items.map(it => rowHTML(cat, it)).join('')}
    </section>`);
  el('#body').innerHTML = parts.join('') || '<div class="empty">这个角色没有可编辑的动作</div>';
  bindTable();
}

function rowHTML(cat, it){
  const changed = it.edited ? ' · <span class="ed">改过</span>' : '';
  return `<div class="row ${it.hidden ? 'hid' : ''}" data-key="${esc(it.key)}"
       data-slot="${esc(cat.slot)}">
    <button class="icbtn" title="换图标"><img src="${pic(it.icon)}"></button>
    <div class="id"><b>${esc(it.label)}</b>
      <span>${esc(it.orig)}${it.motion ? ' · ' + it.motion + '%' : ''}${changed}</span></div>
    <input class="alias" value="${esc(it.label === it.orig ? '' : it.label)}"
           placeholder="（默认）" title="${esc(it.orig)}">
    <select class="group">${groupOptions(it.group || cat.slot)}</select>
    <select class="type">${typeOptions(it.type_override || '')}</select>
    <input class="order" type="number" min="-999" max="999"
           value="${it.order == null ? '' : it.order}" placeholder="默认">
    <label class="hidbox"><input type="checkbox"
      ${it.hidden ? 'checked' : ''}>隐藏</label>
    <button class="reset" title="恢复这一条的所有改动">重置</button>
  </div>`;
}

function bindTable(){
  el('#body').querySelectorAll('.cat').forEach(sec => {
    const slot = sec.dataset.slot;
    const lab = sec.querySelector('.catlab');
    lab.onchange = async () => {
      await patch('category', slot, 'label', lab.value.trim());
      flash('分类名已保存');
    };
    lab.onkeydown = e => { if (e.key === 'Enter') lab.blur(); };
  });

  el('#body').querySelectorAll('.row').forEach(row => {
    const key = row.dataset.key;
    const slot = row.dataset.slot;
    const kind = 'action';
    const alias = row.querySelector('.alias');
    const group = row.querySelector('.group');
    const type = row.querySelector('.type');
    const order = row.querySelector('.order');
    const hide = row.querySelector('.hidbox input');
    const img = row.querySelector('.icbtn img');

    alias.onchange = async () => {
      const v = alias.value.trim();
      await patch(kind, key, 'alias', v);
      const name = v || alias.title;
      row.querySelector('.id b').textContent = name;
      flash('名字已保存');
    };
    alias.onkeydown = e => { if (e.key === 'Enter') alias.blur(); };

    group.onchange = async () => {
      await patch(kind, key, 'group', group.value);
      openChar(CUR);                     // 换组 = 换位置，直接重排
    };
    type.onchange = async () => {
      await patch(kind, key, 'type', type.value);
      flash('按键类型已保存');
    };
    order.onchange = async () => {
      await patch(kind, key, 'order', order.value);
      openChar(CUR);                     // 排序变了，重排才看得出来
    };
    hide.onchange = async () => {
      await patch(kind, key, 'hidden', hide.checked ? '1' : '');
      if (hide.checked && !SHOW_HIDDEN) row.remove();
      else row.classList.toggle('hid', hide.checked);
      flash(hide.checked ? '已隐藏（勾上面的框可以找回来）' : '已恢复显示');
    };
    row.querySelector('.reset').onclick = async () => {
      if (!confirm('把这一条的名字/分组/图标/排序全部恢复默认？')) return;
      await api('/api/admin/reset', {char: CUR, kind, key});
      openChar(CUR);
      flash('已恢复默认');
    };
    row.querySelector('.icbtn').onclick = () => openIcons(key, img);
  });
}

async function patch(kind, key, field, value){
  try {
    await api('/api/admin/override', {char: CUR, kind, key, field, value});
    el('#stat').textContent = '已保存';
    clearTimeout(flashTimer);
    flashTimer = setTimeout(() => { el('#stat').textContent = ''; }, 1500);
  } catch (e) { alert('保存失败：' + e.message); }
}

async function openIcons(key, img){
  ICON_TARGET = {key, img};
  if (!ICONS) {
    try { ICONS = (await api('/api/admin/icons')).icons; }
    catch (e) { alert('读不到图标清单：' + e.message); return; }
  }
  el('#mask').classList.add('on');
  el('#iq').value = '';
  drawIcons('');
  el('#iconCount').textContent = ICONS.length + ' 张';
}
function drawIcons(q){
  const kw = (q || '').trim().toLowerCase();
  const list = ICONS.filter(p => !kw || p.toLowerCase().includes(kw));
  el('#grid').innerHTML = list.slice(0, 400).map(p => `
    <div class="gcell" data-p="${esc(p)}">
      <img loading="lazy" src="/api/icon?p=${encodeURIComponent(p)}">
      <span title="${esc(p)}">${esc(p.replace('skills/', '').replace('.png', ''))}</span>
    </div>`).join('') || '<div class="empty">没有匹配的图</div>';
  el('#grid').querySelectorAll('.gcell').forEach(n => {
    n.onclick = async () => {
      const p = n.dataset.p;
      el('#mask').classList.remove('on');
      await patch('action', ICON_TARGET.key, 'icon', p);
      openChar(CUR);                     // 图标是内联的，重新取一遍
      flash('图标已换');
    };
  });
}

el('#q').oninput = e => drawList(e.target.value);
el('#iq').oninput = e => drawIcons(e.target.value);
el('#mx').onclick = () => el('#mask').classList.remove('on');
el('#mask').onclick = e => { if (e.target.id === 'mask') el('#mask').classList.remove('on'); };
el('#showHidden').onchange = e => {
  SHOW_HIDDEN = e.target.checked;
  if (CUR) openChar(CUR);
};
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') el('#mask').classList.remove('on');
});

(async function boot(){
  try {
    CHARS = (await api('/api/admin/characters')).characters;
  } catch (e) {
    document.body.innerHTML = '<p style="padding:40px;color:#E4574C">连不上本地服务：'
      + esc(e.message) + '</p>';
    return;
  }
  drawList('');
  // 支持 ?en=Zani 直达：编辑器以后可以从"这一招"跳过来
  const want = new URLSearchParams(location.search).get('en');
  const last = want || localStorage.getItem('admin.char');
  const hit = CHARS.find(c => c.en === last)
    || CHARS.find(c => c.cn === last);
  if (hit) openChar(hit.en);
  else el('#body').innerHTML = '<div class="empty">左边选一个角色开始校准</div>';
})();
