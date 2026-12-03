const el = s => document.querySelector(s);
let team = [null, null, null];
let steps = [];                 // {char, slot, type, action, label, motion, icon, ...}
let pickSlot = 0;
let loopFrom = 0;               // 从第几步开始循环（0 起）
let initChar = null;            // 初始在场槽位（1..3，null 时按第一步推导）
let curName = '';
let aliases = {};               // 槽位简称 {"1":"赞"} —— 丢了悬浮窗就显示槽位号
let sel = -1;
let zoom = 120;                 // 1 秒 = 多少像素。以前压成一屏，每步 11px
//: 缩放条范围。1× = 120px/秒，所以 0.1×=12px、2×=240px
const ZOOM_MIN = 0.1, ZOOM_MAX = 2, ZOOM_STEP = 0.05, ZOOM_BASE = 120;
let zoomMult = 1;               // 当前倍数（zoom 由它派生）
let SIM = null;
//: 轴级配置（跟着这条轴存进 sandbox 块）
let CFG = {
  loop_target_ms: 25000,
  swap_cd_ms: 1000,
  start_full_ult: true,        // 鸣潮开局默认角色大招充能满
  team: {},
  resources: [],
  rules: [],
  buff_off: {},                // {charEn + ':' + buffId: true} 关闭的自动 Buff
  forte_off: {},               // {charEn + ':' + forteId: true} 关闭的共鸣回路槽
};

const FLAGS = ['parallel', 'hold', 'uncancellable', 'force_general'];
const COLORS = ['#E8C88C', '#6B8CB0', '#5F8A79'];
const FORTE_COLORS = ['#B18CFF', '#5BC8FF', '#58E0B0', '#E8A33C', '#FF6B3D', '#C0479E'];
const RES_COLORS = ['#C0479E', '#58E0B0', '#FF6B3D', '#B18CFF', '#5BC8FF', '#E8A33C'];
const LAB = 118;
const DUR = P.durations || {basic:290, heavy:700, skill:520, ult:1100, echo:520,
                            execution:600, jump:280, dodge:320, intro:500, swap:500};
const CHAR_DUR = P.char_durations || {};
const ICONS = P.icons || [];
const ICON_URL_TO_IDX = {};
ICONS.forEach((u, i) => { ICON_URL_TO_IDX[u] = i; });
function addIconUrl(u){
  if (!u) return -1;
  if (u in ICON_URL_TO_IDX) return ICON_URL_TO_IDX[u];
  const idx = ICONS.length;
  ICONS.push(u);
  ICON_URL_TO_IDX[u] = idx;
  return idx;
}
const pic = i => ICONS[i] || '';
const initials = cn => cn.replace(/·.*$/, '').slice(0, 1);

// 动作索引与图标索引（懒加载角色详情后动态补齐）
const ACTION_INDEX = {};
const ICON_INDEX = {};
function indexCharacter(c){
  if (!c || !c.cats) return;
  c.cats.forEach(cat => (cat.items || []).forEach(it => {
    const akey = c.en + '|' + (it.slot || '') + '|' + (it.action || it.label);
    ACTION_INDEX[akey] = it;
    if (it.orig && it.orig !== it.label) {
      ACTION_INDEX[c.en + '|' + (it.slot || '') + '|' + it.orig] = it;
    }
    const ikey = c.en + '|' + (it.action || it.label);
    ICON_INDEX[ikey] = it.icon;
    if (it.type === 'echo') {
      ICON_INDEX[c.en + '|声骸技能'] = it.icon;
      ICON_INDEX[c.en + '|__echo__'] = it.icon;
    }
  }));
}
P.characters.forEach(indexCharacter);
const iconOf = (en, action, type) => {
  if (type === 'echo' && ((en + '|__echo__') in ICON_INDEX)) return ICON_INDEX[en + '|__echo__'];
  const k = en + '|' + (action || '');
  return (k in ICON_INDEX) ? ICON_INDEX[k] : -1;
};
// 配表里这个动作现在算哪一类键。查不到（老轴里的黑话名 / 数据未加载）就返回空串，调用方保留原值
const actionTypeOf = (en, slot, action) => {
  const it = ACTION_INDEX[en + '|' + (slot || '') + '|' + (action || '')];
  return (it && it.type) || '';
};

// 按需懒加载角色完整数据（服务模式下首屏只需 250KB，选中角色时 ~15ms 拉取）
const _charLoading = {};
async function ensureChar(en, force){
  if (!SERVER || !en) return null;
  const idx = P.characters.findIndex(x => x.en === en);
  if (idx < 0) return null;
  const cur = P.characters[idx];
  if (cur.loaded && !force) return cur;
  if (_charLoading[en] && !force) return _charLoading[en];
  _charLoading[en] = api('/api/char?en=' + encodeURIComponent(en))
    .then(data => {
      const remapped = (data.icons || []).map(u => addIconUrl(u));
      const ch = data.character;
      if (ch.avatar >= 0 && remapped[ch.avatar] != null) ch.avatar = remapped[ch.avatar];
      (ch.cats || []).forEach(cat => (cat.items || []).forEach(it => {
        if (it.icon >= 0 && remapped[it.icon] != null) it.icon = remapped[it.icon];
      }));
      ch.loaded = true;
      P.characters[idx] = ch;
      indexCharacter(ch);
      // 回填已有步骤中缺失的图标与该角色穿戴的主声骸名
      steps.forEach(s => {
        const sc = P.characters[team[s.char]];
        if (!sc || sc.en !== en) return;
        if (s.type === 'echo') {
          const echoIt = findEchoItem(sc);
          if (echoIt) {
            s.icon = echoIt.icon;
            if (!s.label || s.label === '声骸技能') s.label = echoIt.label;
          }
        } else if (s.icon < 0) {
          s.icon = iconOf(en, s.action || s.label, s.type);
        }
        // 懒加载到位后同样重判一次：这条角色数据来得晚，打开轴时可能还没进 ACTION_INDEX
        const tp = actionTypeOf(en, s.slot, s.action);
        if (tp && tp !== s.type) s.type = tp;
      });
      return ch;
    })
    .catch(err => { console.error('加载角色失败', en, err); return cur; })
    .finally(() => { delete _charLoading[en]; });
  return _charLoading[en];
}
async function ensureTeamLoaded(force){
  if (!SERVER) return;
  const ens = team.filter(i => i !== null).map(i => P.characters[i].en);
  if (!ens.length) return;
  await Promise.all(ens.map(en => ensureChar(en, force)));
  renderSide();
  render();
}
function findEchoItem(c){
  if (!c || !c.cats) return null;
  for (const cat of c.cats) {
    for (const it of (cat.items || [])) {
      if (it.type === 'echo') return it;
    }
  }
  return null;
}
const SLOT_OF_TYPE = {basic:'basic', heavy:'basic', skill:'skill', ult:'ult',
                      execution:'forte', intro:'intro', swap:'swap',
                      echo:'echo', jump:'jump', dodge:'dodge'};
function actParams(s){
  const c = P.characters[team[s.char]];
  if (!c) return {};
  const key = c.en + '|' + (s.slot || SLOT_OF_TYPE[s.type] || '') + '|'
            + (s.action || s.label || '');
  return ACTION_INDEX[key] || {};
}
function defaultDur(step){
  const c = P.characters[team[step.char]];
  const per = c && CHAR_DUR[c.en];
  if (per && per[step.type] != null) return per[step.type];
  return DUR[step.type] || 300;
}
// 占场：按下去多久能切人。步骤自己的 duration_ms 最优先（它同时是运行时的闸门），
// 其次是动作库里的实测值，最后才是类型默认。
function castOf(s){
  if (s.duration_ms != null && s.duration_ms !== '' && +s.duration_ms >= 0) return +s.duration_ms;
  const ap = actParams(s);
  if (ap.cast_ms != null) return +ap.cast_ms;
  return defaultDur(s);
}
// 动画总长：角色站在场上把这一招完整打完要多久。没填 = 等于占场（不合轴）。
function animOf(s){
  const c = castOf(s), ap = actParams(s);
  return ap.anim_ms != null ? Math.max(c, +ap.anim_ms) : c;
}
// 全部走官方解包真值（skill.damage 的 energy / element_power + skill_param 的 concert）或玩家实测值，不瞎编估算
function energyOf(s){
  const ap = actParams(s);
  return ap.energy != null ? +ap.energy : 0;
}
function energyIsEst(s){
  const ap = actParams(s);
  return ap.energy_src === 'est';
}
function concertOf(s){
  const ap = actParams(s);
  if (ap.concert != null) return +ap.concert;
  // 未绑定具体动作的老剧本：只兜官方固定规则（变奏 10 / 大招 20 / 极限闪避 10）
  if (s.type === 'intro' || s.type === 'dodge') return 10;
  if (s.type === 'ult') return 20;
  return 0;
}
function concertIsEst(s){
  const ap = actParams(s);
  return ap.concert_src === 'est';
}
function removeStep(idx){
  if (idx < 0 || idx >= steps.length) return;
  steps.splice(idx, 1);
  if (idx < loopFrom) loopFrom = Math.max(0, loopFrom - 1);
  if (loopFrom > steps.length) loopFrom = steps.length;
  if (sel === idx) sel = Math.min(idx, steps.length - 1);
  else if (sel > idx) sel -= 1;
  render();
}
function moveStep(from, to){
  if (from === to || from < 0 || to < 0 || from >= steps.length || to >= steps.length) return;
  const [moved] = steps.splice(from, 1);
  steps.splice(to, 0, moved);
  if (from < loopFrom && to >= loopFrom) loopFrom = Math.max(0, loopFrom - 1);
  else if (from >= loopFrom && to < loopFrom) loopFrom = Math.min(steps.length, loopFrom + 1);
  sel = to;
  render();
}
function insertParallelEcho(afterIdx){
  const base = steps[afterIdx];
  if (!base) return;
  base.flags = base.flags || [];
  if (!base.flags.includes('hold')) base.flags.push('hold');
  const c = P.characters[team[base.char]];
  const echoIt = findEchoItem(c);
  const st = {
    char: base.char, slot: 'echo', type: 'echo', action: '',
    label: (echoIt && echoIt.label) || '声骸技能',
    motion: 0, icon: echoIt ? echoIt.icon : -1, variant: '', custom_icon: '',
    bound: true, duration_ms: null, expected_events: [],
    flags: ['parallel'], resources: [],
  };
  steps.splice(afterIdx + 1, 0, st);
  if (afterIdx + 1 <= loopFrom) loopFrom += 1;
  sel = afterIdx + 1;
  render();
  flash(`已插入并行「${st.label}」（蓄力期间同时按）`);
}
function charCfg(slot){
  const c = P.characters[team[slot]];
  if (!c) return {};
  if (!CFG.team[c.en]) CFG.team[c.en] = {};
  const t = CFG.team[c.en];
  if (t.er == null) t.er = (c.energy_regen == null ? 1 : c.energy_regen);
  if (t.ult_cost == null) t.ult_cost = c.ult_cost || 125;
  return t;
}
const teamHas = en => team.some(i => i !== null && P.characters[i].en === en);
const resDef = name => (CFG.resources || []).find(r => r.name === name);

const TYPE_TAG = {basic: 'A', heavy: '重', skill: 'E', ult: 'R', echo: '声',
                  execution: 'F', intro: '变', swap: '切', jump: '跳', dodge: '闪'};
const CN_NUM = '一二三四五六七';
function tagOf(it){
  const lb = it.label || '';
  if (/闪避反击/.test(lb)) return '反';
  if (/空中攻击/.test(lb)) return '空';
  if (it.type === 'heavy' && /(\d)级/.test(lb)) {
    return '蓄' + lb.match(/(\d)级/)[1];
  }
  if (/重击/.test(lb)) {
    const m = lb.match(/[一二三四]段/);
    return '重' + (m ? CN_NUM.indexOf(m[0][0]) + 1 : '');
  }
  if (it.type === 'basic' || it.type === 'heavy') {
    const m = lb.match(/第([一二三四五六七\d])段/);
    if (m) return 'A' + (/\d/.test(m[1]) ? m[1] : (CN_NUM.indexOf(m[1]) + 1));
  }
  const t = TYPE_TAG[it.type] || '?';
  if (it.variant) return t + it.variant;
  return t;
}
function face(c, size){
  if (c.avatar >= 0) return `<img class="av" style="width:${size}px;height:${size}px" src="${pic(c.avatar)}">`;
  return `<div class="fb" style="width:${size}px;height:${size}px;font-size:${Math.round(size*0.42)}px;`
       + `background:${c.color}22;color:${c.color}">${initials(c.cn)}</div>`;
}
function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"]/g,
    c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
}
function fmt(n){ return (Math.round(n * 10) / 10).toString(); }

// ============================================================ 左栏：动作库
let sideQuery = '';

function renderSide(){
  el('#pick').style.display = team.every(v => v === null) ? 'block' : 'none';
  const box = el('#cards'); box.innerHTML = '';
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    const card = document.createElement('div');
    card.className = 'card';
    const accTip = c.account
      ? `账号同步：Lv${c.account.level} C${c.account.chain} · ${c.account.weapon || '无武器'} R${c.account.weapon_refine}`
        + ` · 充能 ${c.account.er_pct}%`
        + (Object.keys(c.account.sets || {}).length
           ? ' · ' + Object.entries(c.account.sets).map(([k, v]) => `${k}×${v}`).join('/') : '')
      : '未在账号库找到该角色（使用默认面板）';
    card.innerHTML = `<div class="card-h" title="${esc(accTip)}">${face(c, 34)}
        <div class="nm"><b>${esc(c.cn)}${c.synced ? '<i class="syncdot" title="已同步账号面板"></i>' : ''}</b>
        <span>${esc(c.element)} · 槽位 ${slot + 1}${c.synced ? ` · ${Math.round((c.energy_regen || 1) * 100)}%充能` : ''}</span></div>
        <button class="rm" title="移出配队">✕</button></div>`;
    card.querySelector('.rm').onclick = () => {
      team[slot] = null;
      const beforeLoop = steps.slice(0, loopFrom).filter(s => s.char !== slot).length;
      steps = steps.filter(s => s.char !== slot);
      loopFrom = Math.min(beforeLoop, steps.length);
      sel = -1;
      renderSide(); render();
    };
    const cats = document.createElement('div');
    if (SERVER && !c.loaded) {
      cats.innerHTML = '<div class="loading-card">正在加载动作与共鸣回路…</div>';
      ensureChar(c.en).then(() => { renderSide(); render(); });
    }
    (c.cats || []).forEach((cat, ci) => {
      const d = document.createElement('details');
      const parts = [];
      if (cat.grants && cat.grants.length) parts.push("给 " + cat.grants.join("/"));
      if (cat.lasting && cat.lasting.length) parts.push(cat.lasting.join("/"));
      const badge = parts.length ? ` <span class="give">${parts.join(" · ")}</span>` : "";
      // 搜索时按 label/action/desc 全文过滤，但**保留原始下标**
      const q = (sideQuery || "").trim().toLowerCase();
      const rows = cat.items.map((it, i) => [it, i]).filter(([it]) =>
        !q || `${it.label || ""} ${it.action || ""} ${it.desc || ""}`.toLowerCase().includes(q));
      if (!rows.length) return;
      const head = q ? `${esc(cat.label)}（${rows.length}/${cat.items.length}）`
                     : `${esc(cat.label)}（${cat.items.length}）`;
      // 分类名后面带上技能真名：赞妮的"共鸣回路"其实叫"黯夜将明"，
      // 只写分类会让人以为那一组是空的/放错了。
      const skn = cat.skill ? `<span class="skn">· ${esc(cat.skill)}</span>` : "";
      // 若该分类存在多个形态子分组（如琳奈普攻：常态 / 蓄力·灵感碰撞 / 绮彩巡游），按子分组隔开显示
      const subs = new Set(rows.map(([it]) => it.sub || '').filter(Boolean));
      const useSub = subs.size > 1;
      let lastSub = null;
      const itemsHtml = rows.map(([it, i]) => {
          const curSub = it.sub || '';
          const subHdr = (useSub && (curSub || '其他') !== lastSub)
            ? `<div class="subhead">${esc(lastSub = (curSub || '其他'))}</div>`
            : '';
          const tag = tagOf(it);
          const icon = it.icon >= 0
            ? `<span class="icw"><img class="ic" src="${pic(it.icon)}"><i class="tg">${esc(tag)}</i></span>`
            : `<div class="fb" style="width:26px;height:26px;font-size:10px;
                 background:${c.color}22;color:${c.color}">${esc(tag)}</div>`;
          const filled = it.cast_ms != null || it.anim_ms != null;
          const tm = it.cast_ms != null
            ? `<span class="tm">${Math.round(it.cast_ms)}${it.anim_ms != null ? '/' + Math.round(it.anim_ms) : ''}</span>`
            : '';
          const cLabel = it.concert ? `${it.concert_src === 'est' ? '~' : ''}${it.concert}` : '0';
          const eLabel = it.energy ? `${it.energy_src === 'est' ? '~' : ''}${it.energy}` : '0';
          const tip = `${it.action || it.label}${it.motion ? " · " + it.motion + "%" : ""}`
                    + (cat.skill ? `\n【${cat.skill}】` : "")
                    + (it.desc ? `\n${it.desc}` : "")
                    + `\n\n协奏 +${cLabel} · 基础回能 +${eLabel}`
                    + (filled ? `\n占场 ${it.cast_ms != null ? Math.round(it.cast_ms) + 'ms' : '未填'}`
                              + ` / 动画 ${it.anim_ms != null ? Math.round(it.anim_ms) + 'ms' : '未填'}` : "");
          const autoTip = it.auto
            ? "\n\n【自动触发】这招不需要按键，前置条件满足时自己发生，排轴时不用放它"
            : "";
          let showName = it.label;
          if (useSub && curSub && curSub !== '常态') {
            const cleanSub = curSub.replace(/^蓄力\s*·\s*/, '');
            for (const pref of [cleanSub + '·', '普攻·' + cleanSub + '·', '重击·' + cleanSub + '·']) {
              if (showName.startsWith(pref) && showName.length > pref.length + 1) {
                showName = showName.slice(pref.length);
                break;
              }
            }
          }
          return subHdr + `<div class="it${it.auto ? ' auto' : ''}" draggable="${!it.auto}"
                       data-slot="${slot}" data-cat="${ci}" data-i="${i}"
                       title="${esc(tip + autoTip)}">
                    ${icon}<span class="nm2">${esc(showName)}</span>
                    ${it.default_hold ? '<span class="holdtag" title="长按/蓄力动作（拖入后自动带长按标记，可蓄力中并行放声骸）">蓄</span>' : ''}
                    ${it.auto ? '<span class="au">自动</span>' : ''}
                    ${tm}
                    <button class="pen${filled ? ' has' : ''}" data-slot="${slot}"
                            data-cat="${ci}" data-i="${i}"
                            title="填这一招的占场 / 脱手时长 / 协奏 / 回能">✎</button>
                    ${it.motion ? `<span class="mo">${it.motion}%</span>` : ''}</div>`;
        }).join('');
      d.innerHTML = `<summary>${head}${skn}${badge}</summary><div class="items">${itemsHtml}</div>`;
      cats.appendChild(d);
    });
    card.appendChild(cats);
    box.appendChild(card);
  });
  box.querySelectorAll('.it').forEach(node => {
    node.addEventListener('dragstart', e => {
      const c = P.characters[team[+node.dataset.slot]];
      const item = c.cats[+node.dataset.cat].items[+node.dataset.i];
      e.dataTransfer.setData('text/plain',
        JSON.stringify({kind: 'new', slot: +node.dataset.slot, item}));
      e.dataTransfer.effectAllowed = 'copy';
    });
  });
  box.querySelectorAll('.pen').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      const c = P.characters[team[+btn.dataset.slot]];
      const item = c.cats[+btn.dataset.cat].items[+btn.dataset.i];
      openActionEditor(item, +btn.dataset.slot);
    };
  });
}

// ============================================================ 沙盘核心
/**
 * 把一条轴铺成两条时钟：
 *   - cast：按下去多久能切人，推进"操作指针"
 *   - anim：角色在场上打完要多久，决定"这一招什么时候真的结束"
 * 只有拆成两个数，才能回答"我切菲比打完一轮再切回来，赞妮那刀砍完了吗"。
 *
 * 结果同时是资源账本：协奏（变奏要扣 100）、大招能量（乘充能效率）、
 * 自定义资源（焰光/光噪）以及规则（光噪 → 焰光 ×5）。
 */
function buffEnabled(charEn, buffId){
  return !(CFG.buff_off && CFG.buff_off[charEn + ':' + buffId]);
}
function forteEnabled(charEn, forteId){
  return !(CFG.forte_off && CFG.forte_off[charEn + ':' + forteId]);
}
function charBuffs(slot){
  const c = P.characters[team[slot]];
  if (!c) return [];
  return (c.buffs || []).filter(b => buffEnabled(c.en, b.id));
}
function teamForteDefs(){
  const out = [];
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    (c.forte || []).forEach(g => {
      if (!forteEnabled(c.en, g.id)) return;
      out.push({key: slot + ':' + g.name, slot, charEn: c.en, charCn: c.cn, g});
    });
  });
  return out;
}

function simulate(){
  const rows = [];
  const conc = {}, energy = {};
  const startFull = CFG.start_full_ult !== false;
  team.forEach((idx, slot) => {
    if (idx !== null) {
      conc[slot] = 0;
      const cost = charCfg(slot).ult_cost || 125;
      energy[slot] = startFull ? cost : 0;
    }
  });
  const forteDefs = teamForteDefs();
  const forte = {};
  forteDefs.forEach(fd => { forte[fd.key] = +fd.g.init || 0; });
  const res = {};
  (CFG.resources || []).forEach(r => { res[r.name] = +r.initial || 0; });
  let cursor = 0, lastSwap = -1e9, prevStart = 0;
  const busy = {};
  let cur = steps.length ? steps[0].char : -1;
  const cd = +CFG.swap_cd_ms || 1000;
  let bad = 0, warn = 0;

  // ---- Buff 生命周期状态 & 协奏/回能触发器冷却表 ----
  let activeBuffs = [];
  const buffSpans = [];
  let buffSeq = 0;
  const trigCooldown = {};     // {slot + ':' + trig.id: nextAvailableMs}

  function applyEnergyTriggers(slot, atMs, actType, actFull, nextSlot){
    const c = P.characters[team[slot]];
    if (!c) return [];
    const fired = [];
    (c.triggers || []).forEach(tr => {
      let hit = false;
      if (tr.trigger_type === 'action' && tr.trigger_match) {
        hit = actFull.includes(tr.trigger_match);
      } else {
        hit = (tr.trigger_type === actType);
      }
      if (!hit) return;
      const ck = `${slot}:${tr.id}`;
      if (tr.cooldown_ms > 0 && (trigCooldown[ck] || -1e9) > atMs + 1) return;
      if (tr.cooldown_ms > 0) trigCooldown[ck] = atMs + tr.cooldown_ms;
      const tgt = (tr.target === 'next' && nextSlot >= 0) ? nextSlot : slot;
      if (tr.resource === 'concerto') {
        conc[tgt] = Math.min(100, (conc[tgt] || 0) + (+tr.amount || 0));
      } else if (tr.resource === 'energy') {
        // 武器/固有/共鸣链回复的共鸣能量同样受目标角色共鸣效率或直接加算（按实测固定能量不二次分摊给后台）
        const cf = charCfg(tgt);
        const cap = cf.ult_cost || 125;
        energy[tgt] = Math.min(cap, (energy[tgt] || 0) + (+tr.amount || 0));
      }
      fired.push(tr);
    });
    return fired;
  }

  function triggerBuff(b, ownerSlot, targetSlot, atMs){
    if (!b.duration_ms || b.duration_ms <= 0) return null;
    const key = `${ownerSlot}:${b.id}:${targetSlot}`;
    // 同源 Buff 重复触发视为刷新持续时间（先收口旧段）
    const existingIdx = activeBuffs.findIndex(x => x.key === key && x.end > atMs);
    if (existingIdx >= 0) {
      activeBuffs[existingIdx].end = atMs;
      activeBuffs[existingIdx].cutReason = 'refresh';
      activeBuffs.splice(existingIdx, 1);
    }
    const oc = P.characters[team[ownerSlot]];
    const tc = targetSlot >= 0 ? P.characters[team[targetSlot]] : null;
    const span = {
      uid: ++buffSeq,
      key,
      ownerSlot,
      ownerCn: oc ? oc.cn : '',
      targetSlot,
      targetCn: targetSlot === -1 ? '全队' : (tc ? tc.cn : ''),
      name: b.name,
      summary: b.summary,
      scope: b.scope,
      source: b.source,
      start: atMs,
      end: atMs + b.duration_ms,
      origEnd: atMs + b.duration_ms,
      clearOnSwap: !!b.clear_on_swap,
      cutReason: '',
    };
    activeBuffs.push(span);
    buffSpans.push(span);
    return span;
  }

  steps.forEach((s, i) => {
    const cast = castOf(s), anim = animOf(s);
    const isParallel = (s.flags || []).includes('parallel') && i > 0;
    const start = isParallel ? rows[i - 1].start : cursor;
    const isSwitch = (s.type === 'intro' || s.type === 'swap');
    const issues = [];
    const prev = cur;
    const buffsGained = [];
    const buffsLost = [];
    const triggersFired = [];
    const actName = (s.action || s.label || '').replace(/伤害$/, '');
    const stepActFull = ((s.action || '') + ' ' + (s.label || '')).replace(/伤害/g, '');

    // ---- 1) 先清理本步开始前已自然到期的 Buff ----
    const stillActive = [];
    activeBuffs.forEach(bf => {
      if (bf.end <= start + 1) {
        if (!bf.cutReason) bf.cutReason = 'expire';
        buffsLost.push({name: bf.name, ownerCn: bf.ownerCn, summary: bf.summary, reason: '到期消失'});
      } else {
        stillActive.push(bf);
      }
    });
    activeBuffs = stillActive;

    // ---- 2) 切人检查 + 切人截断「切换角色即消失」的 Buff ----
    if (s.char !== prev) {
      if (!isSwitch) {
        issues.push({level: 'bad', text: '换了角色却没有切人步 —— 运行时不会切过去'});
      }
      // 切走 prev 时，挂在 prev 身上且 clearOnSwap=true 的 Buff 提前结束
      const kept = [];
      activeBuffs.forEach(bf => {
        if (bf.clearOnSwap && bf.targetSlot === prev && bf.end > start + 1) {
          bf.end = start;
          bf.cutReason = 'swap';
          buffsLost.push({name: bf.name, ownerCn: bf.ownerCn, summary: bf.summary, reason: '切人消失'});
        } else {
          kept.push(bf);
        }
      });
      activeBuffs = kept;

      // 前一位角色若当前招式勾选了「不允许切人脱手」且仍在播动画，提前切人会打断该招式
      const prevRow = rows.length ? rows[rows.length - 1] : null;
      if (prevRow && prevRow.char === prev) {
        const prevMeta = actParams(prevRow.s);
        if (prevMeta.can_quickswap === 0 && (prevRow.start + prevRow.anim) > start + 1) {
          prevRow.tail = Math.max(0, start - prevRow.start - prevRow.cast);
          prevRow.cut = true;
          busy[prev] = start;
          issues.push({level: 'warn',
            text: `提前切人会打断「${prevRow.s.label}」（不允许脱手，还剩 ${fmt((prevRow.start + prevRow.anim - start) / 1000)}s）`});
        }
      }
      cur = s.char;
    }
    if (isSwitch) {
      const gap = start - lastSwap;
      if (lastSwap > -1e8 && gap < cd - 1) {
        issues.push({level: 'bad', text: `切人CD 还差 ${fmt((cd - gap) / 1000)}s`});
      }
      let introOk = false;
      if (s.type === 'intro') {
        const have = conc[prev] || 0;
        if (have < 99.5) {
          issues.push({level: 'bad', text: `协奏只有 ${Math.round(have)}/100，变奏打不出来`});
        } else {
          conc[prev] = have - 100;
          introOk = true;
        }
        // 仅当协奏够 100 真正打出变奏时，才触发离场角色 prev 的延奏 Buff 与延奏回能（如折枝固有）
        if (introOk && prev >= 0 && prev !== s.char) {
          charBuffs(prev).forEach(b => {
            if (b.trigger !== 'outro') return;
            const tgt = (b.scope === 'team' || b.scope === 'team_except_self') ? -1 : s.char;
            const sp = triggerBuff(b, prev, tgt, start);
            if (sp) buffsGained.push(sp);
          });
          triggersFired.push(...applyEnergyTriggers(prev, start, 'outro', '', s.char));
        }
      }
      if ((busy[s.char] || 0) > start + 1) {
        issues.push({level: 'warn',
          text: `切回时上一招还剩 ${fmt((busy[s.char] - start) / 1000)}s 没打完`});
      }
      lastSwap = start;
    } else if (!isParallel && s.char === prev && (busy[s.char] || 0) > start + 1) {
      for (let k = rows.length - 1; k >= 0; k--) {
        if (rows[k].char === s.char) {
          rows[k].tail = Math.max(0, Math.min(rows[k].tail,
                                             start - rows[k].start - rows[k].cast));
          rows[k].cut = true;
          break;
        }
      }
    }

    // ---- 3) 触发当前动作的自身/全队 Buff（含全队响应型，如队友打处决触发莫宁干涉标记） ----
    team.forEach((idx, ownerSlot) => {
      if (idx === null) return;
      charBuffs(ownerSlot).forEach(b => {
        if (b.trigger === 'outro') return;
        // 处决(execution)可由任意队友触发后台角色的谐度破坏团队增伤（如莫宁·干涉标记）
        if (ownerSlot !== s.char && !(b.trigger === 'execution' && s.type === 'execution')) return;
        let hit = false;
        if (b.trigger === 'action' && b.trigger_action) {
          hit = actName.includes(b.trigger_action) || (s.label || '').includes(b.trigger_action);
        } else {
          hit = (b.trigger === s.type);
        }
        if (!hit) return;
        const tgt = (b.scope === 'team' || b.scope === 'team_except_self') ? -1 : ownerSlot;
        const sp = triggerBuff(b, ownerSlot, tgt, start);
        if (sp) buffsGained.push(sp);
      });
    });

    // ---- 4) 协奏（动作本身 + 固有/武器/已解锁共鸣链触发） ----
    const cAdd = concertOf(s);
    if (cAdd) conc[s.char] = Math.min(100, (conc[s.char] || 0) + cAdd);

    // ---- 5) 大招能量（前台 100% × 自身共鸣效率，后台 50% × 队友共鸣效率） ----
    if (s.type === 'ult') {
      const cost = charCfg(s.char).ult_cost || 125;
      const have = energy[s.char] || 0;
      if (have + 0.5 < cost) {
        issues.push({level: 'warn',
          text: `大招能量 ${Math.round(have / cost * 100)}%，还差 ${Math.round(cost - have)}`});
      }
      energy[s.char] = Math.max(0, have - cost);
    }
    const baseEn = energyOf(s);
    if (baseEn > 0) {
      team.forEach((idx, slot) => {
        if (idx === null) return;
        const cf = charCfg(slot);
        const cap = cf.ult_cost || 125;
        const share = (slot === s.char) ? 1.0 : 0.5;
        energy[slot] = Math.min(cap, (energy[slot] || 0) + baseEn * share * (cf.er || 1));
      });
    }
    // 固有技能 / 已装备武器 / 已解锁共鸣链的协奏与回能特效（带独立 CD）
    if (s.type !== 'swap') {
      triggersFired.push(...applyEnergyTriggers(s.char, start, s.type, stepActFull, -1));
    }

    // ---- 5.5) 共鸣回路（Forte Circuit）：自动时间回复 + 规则匹配 + 手工资源事件覆盖 ----
    const dtMs = Math.max(0, start - prevStart);
    prevStart = start;
    const forteDelta = {};
    forteDefs.forEach(fd => {
      const g = fd.g;
      let curVal = forte[fd.key] || 0;
      let dVal = 0;
      if (g.rate_per_sec > 0 && dtMs > 0) {
        dVal += g.rate_per_sec * dtMs / 1000;
      }
      const canAct = (g.scope === 'team') || (fd.slot === s.char);
      if (canAct) {
        (g.rules || []).forEach(r => {
          let hit = false;
          if (r.match_type === 'type') hit = (s.type === r.match);
          else if (r.match_type === 'action' && r.match) hit = stepActFull.includes(r.match);
          if (!hit) return;
          if (r.delta === 'all') {
            dVal -= (curVal + dVal);
          } else {
            dVal += (+r.delta || 0);
          }
        });
      }
      // 允许玩家在单步「资源事件」中手工补充/修正该共鸣回路数值
      (s.resources || []).forEach(([rn, rv]) => {
        if (rn === g.name && (fd.slot === s.char || g.scope === 'team')) {
          dVal += (+rv || 0);
        }
      });
      if (Math.abs(dVal) > 1e-4) {
        let nextVal = curVal + dVal;
        if (nextVal < -0.01) {
          issues.push({level: 'warn', text: `${fd.charCn}·${g.name} 不足（差 ${fmt(-nextVal)}）`});
          nextVal = 0;
        }
        if (g.max > 0 && nextVal > g.max) nextVal = g.max;
        forteDelta[fd.key] = Math.round((nextVal - curVal) * 100) / 100;
        forte[fd.key] = Math.round(nextVal * 100) / 100;
      }
    });

    // ---- 6) 自定义资源 + 规则 ----
    const delta = {};
    (s.resources || []).forEach(([name, v]) => {
      if (!name) return;
      delta[name] = (delta[name] || 0) + (+v || 0);
    });
    const names = Object.keys(delta);
    names.forEach(name => {
      if (delta[name] <= 0) return;
      (CFG.rules || []).forEach(r => {
        if (r.when !== name || !r.then) return;
        if (r.owner && !teamHas(r.owner)) return;
        delta[r.then] = (delta[r.then] || 0) + delta[name] * (+r.factor || 1);
      });
    });
    Object.keys(delta).forEach(name => {
      const d = resDef(name);
      let v = (res[name] || 0) + delta[name];
      if (d && d.max != null && d.max !== '' && v > +d.max) {
        issues.push({level: 'warn', text: `${name} 溢出 ${Math.round(v - (+d.max))}`});
        v = +d.max;
      }
      if (v < 0) {
        issues.push({level: 'warn', text: `${name} 不够（差 ${Math.round(-v)}）`});
        v = 0;
      }
      res[name] = v;
    });

    issues.forEach(x => { if (x.level === 'bad') bad++; else warn++; });
    rows.push({
      i, s, start, cast, anim, tail: Math.max(0, anim - cast),
      char: s.char, isSwitch, isParallel, issues,
      conc: Object.assign({}, conc), energy: Object.assign({}, energy),
      forte: Object.assign({}, forte), forteDelta,
      res: Object.assign({}, res), delta,
      buffsActive: activeBuffs.map(x => ({
        name: x.name, ownerCn: x.ownerCn, targetCn: x.targetCn,
        summary: x.summary, leftMs: Math.max(0, x.end - start), scope: x.scope,
      })),
      buffsGained: buffsGained.map(x => ({
        name: x.name, ownerCn: x.ownerCn, summary: x.summary, durMs: x.origEnd - x.start,
      })),
      buffsLost,
      triggersFired,
    });
    if (!isParallel) {
      cursor = start + cast;
    }
    busy[s.char] = Math.max(busy[s.char] || 0, start + anim);
  });

  const busyEnd = Object.keys(busy).reduce((a, k) => Math.max(a, busy[k]), 0);
  return {
    rows, cursor, total: Math.max(cursor, busyEnd, 1), bad, warn,
    conc, energy, forte, forteDefs, res, buffSpans,
  };
}

// ============================================================ 画时间轴
function px(ms){ return ms / 1000 * zoom; }
function tickStep(){
  // 连续缩放后不能再按固定档位判：挑一个「刻度间距 ≥70px」的最小步长，
  // 否则拉到 0.1× 时 2s 一格也就 24px，秒数标签会糊成一团
  for (const t of [500, 1000, 2000, 5000, 10000, 20000, 30000, 60000]) {
    if (px(t) >= 70) return t;
  }
  return 60000;
}
function rulerHTML(W){
  const t = tickStep();
  let h = '';
  for (let ms = 0; ms <= SIM.total + t; ms += t) {
    const lab = `${ms % 1000 ? fmt(ms / 1000) : ms / 1000}s`;
    h += ms === 0
      ? `<span style="left:0;transform:none">${lab}</span>`
      : `<span style="left:${px(ms)}px">${lab}</span>`;
  }
  return h;
}
function gridStyle(){
  return `width:${CANVAS_W}px;background-size:${px(tickStep())}px 100%`;
}
let CANVAS_W = 520;

function statusHTML(){
  const target = +CFG.loop_target_ms || 25000;
  const cur = SIM.cursor;
  const diff = cur - target;
  const okLen = Math.abs(diff) <= 500;
  const cls = okLen ? 'ok' : (Math.abs(diff) <= 1500 ? 'warn' : 'bad');
  const tail = SIM.total - cur;
  let h = `<span>轴长 <b class="${cls}">${fmt(cur / 1000)}s</b>`
        + ` / 目标 <b>${fmt(target / 1000)}s</b>`
        + (okLen ? ' <span class="ok">✓</span>'
                 : ` <span class="${cls}">${diff > 0 ? '+' : ''}${fmt(diff / 1000)}s</span>`)
        + `</span>`;
  if (tail > 20) h += `<span>收尾 <b>+${fmt(tail / 1000)}s</b>（最后一招还在场上）</span>`;
  h += `<span class="${SIM.bad ? 'bad' : 'ok'}">切人/协奏冲突 <b>${SIM.bad}</b></span>`;
  h += `<span class="${SIM.warn ? 'warn' : 'ok'}">资源/撞车提示 <b>${SIM.warn}</b></span>`;
  h += `<span>共 ${steps.length} 步</span>`;
  return h;
}

function render(){
  SIM = simulate();
  CANVAS_W = Math.max(520, px(SIM.total) + 80);
  el('#canvas').style.width = (LAB + CANVAS_W) + 'px';
  el('#stat').textContent = steps.length ? `${steps.length} 步 · ${fmt(SIM.cursor / 1000)}s` : '';
  el('#status').innerHTML = steps.length ? statusHTML() : '';
  el('#ruler').innerHTML = rulerHTML();
  el('#ruler').style.width = CANVAS_W + 'px';
  el('#legend').innerHTML = legendHTML();

  // ---- 启动/循环带 ----
  const st = el('#stage');
  st.style.width = CANVAS_W + 'px';
  const cut = cutMs();
  if (!steps.length) {
    st.innerHTML = '';
  } else if (loopFrom >= steps.length) {
    st.innerHTML = `<div class="seg op" style="left:0;right:0"></div>
      <span style="left:0">全程启动轴 · 不循环</span>`;
  } else if (loopFrom <= 0) {
    st.innerHTML = `<div class="seg lp" style="left:0;right:0"></div>
      <span style="left:0">整条都循环</span>`;
  } else {
    st.innerHTML = `<div class="seg op" style="left:0;width:${px(cut)}px"></div>
      <div class="seg lp" style="left:${px(cut)}px;right:0"></div>
      <span style="left:0">启动 ${loopFrom} 步</span>
      <span style="left:${px(cut) + 4}px">循环 ${steps.length - loopFrom} 步</span>`;
  }
  const ll = el('#loopline');
  if (steps.length && loopFrom > 0 && loopFrom < steps.length) {
    ll.style.display = 'block';
    ll.style.left = (LAB + px(cut)) + 'px';
  } else {
    ll.style.display = 'none';
  }

  // ---- 泳道 ----
  const lanes = el('#lanes');
  lanes.innerHTML = '';
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    const cf = charCfg(slot);
    const row = document.createElement('div');
    row.className = 'lrow';
    row.innerHTML = `<div class="lab">${face(c, 22)}<span>${esc(c.cn)}</span>
        <span class="cq">${Math.round((cf.er || 1) * 100)}%</span></div>
      <div class="area" data-slot="${slot}" style="${gridStyle()}"></div>`;
    lanes.appendChild(row);
  });

  SIM.rows.forEach((r, i) => {
    const area = lanes.querySelector(`.area[data-slot="${r.char}"]`);
    if (!area) return;
    const color = COLORS[r.char % 3];
    if (r.tail > 0) {
      const tl = document.createElement('div');
      tl.className = 'tail' + (r.char % 3 === 1 ? ' blue' : (r.char % 3 === 2 ? ' green' : ''));
      tl.style.left = px(r.start + r.cast) + 'px';
      tl.style.width = Math.max(2, px(r.tail)) + 'px';
      tl.title = `脱手尾巴 ${Math.round(r.tail)}ms（切走之后还在场上）`;
      area.appendChild(tl);
    }
    const w = Math.max(4, px(r.cast));
    const b = document.createElement('div');
    const lv = r.issues.some(x => x.level === 'bad') ? ' bad'
             : (r.issues.length ? ' warn' : '');
    b.className = 'blk' + (r.isSwitch ? ' sw' : '') + (r.isParallel ? ' par' : '') + lv + (i === sel ? ' on' : '');
    b.dataset.i = i;
    b.draggable = true;
    b.style.left = px(r.start) + 'px';
    b.style.width = w + 'px';
    if (!r.isSwitch) b.style.background = color;
    const tag = tagOf(r.s);
    const showIcon = !r.isParallel && w >= 112 && r.s.icon >= 0;
    const room = w - (r.isParallel ? 42 : 34) - (showIcon ? 24 : 0);
    if (r.isSwitch) {
      const to = P.characters[team[r.char]];
      b.innerHTML = `<span class="tg">切</span>`
        + (w >= 74 ? `<span class="nm">${esc(to ? to.cn : '')}</span>` : '');
    } else {
      b.innerHTML = (showIcon ? `<img src="${pic(r.s.icon)}">` : '')
        + `<span class="tg">${esc(tag)}</span>`
        + (room >= 34 ? `<span class="nm">${esc(r.s.label || '')}</span>` : '');
    }
    const cEst = concertIsEst(r.s) ? '~' : '';
    const eEst = energyIsEst(r.s) ? '~' : '';
    const tip = [`${i + 1}. ${r.s.label || r.s.action || ''}${r.isParallel ? '（与上步并行）' : ''}`,
                 `${fmt(r.start / 1000)}s 起 · 占场 ${Math.round(r.cast)}ms`
                 + (r.tail ? ` · 脱手 ${Math.round(r.tail)}ms` : ''),
                 `协奏 +${cEst}${concertOf(r.s)} · 基础回能 +${eEst}${energyOf(r.s)}`]
                .concat(r.buffsGained.map(x => `▲ 触发 ${x.ownerCn}·${x.name}（${fmt(x.durMs / 1000)}s）：${x.summary}`))
                .concat(r.buffsLost.map(x => `▼ ${x.reason} ${x.ownerCn}·${x.name}`))
                .concat(r.issues.map(x => (x.level === 'bad' ? '✕ ' : '! ') + x.text));
    b.title = tip.join('\n');
    b.addEventListener('click', e => { e.stopPropagation(); select(i, true); });
    b.addEventListener('dragstart', e => {
      e.dataTransfer.setData('text/plain', JSON.stringify({kind: 'move', from: i}));
      b.classList.add('drag');
    });
    b.addEventListener('dragend', () => b.classList.remove('drag'));
    b.addEventListener('dblclick', () => removeStep(i));
    b.addEventListener('contextmenu', e => {
      e.preventDefault();
      openLoopMenu(e.clientX, e.clientY, i);
    });
    area.appendChild(b);
  });

  renderResources();
  renderForte();
  renderBuffs();
  renderInsp();
  renderTable();
  syncCutInputs();
  el('#emptyHint').style.display = steps.length ? 'none' : 'block';
  el('#table').style.display = steps.length ? 'flex' : 'none';
  el('#snap').innerHTML = '';
}

function legendHTML(){
  if (!steps.length) return '';
  let h = '';
  team.forEach((idx, slot) => {
    if (idx === null) return;
    h += `<span><i style="background:${COLORS[slot % 3]}"></i>${esc(P.characters[idx].cn)}</span>`;
  });
  h += `<span><i style="background:repeating-linear-gradient(45deg,rgba(232,200,140,.5) 0 4px,rgba(232,200,140,.15) 4px 8px)"></i>斜线 = 脱手尾巴</span>`;
  h += `<span><i style="background:transparent;border:1px solid var(--gold)"></i>下挂「并」 = 并行动作（如蓄力插声骸）</span>`;
  h += `<span><i style="background:transparent;border:1px dashed var(--gold)"></i>虚线 = 切人步</span>`;
  h += `<span><i style="background:var(--bad)"></i>红框/红虚线 = 打不出/Buff切人切断</span>`;
  h += `<span><i style="background:var(--warn)"></i>橙框 = 撞车/溢出</span>`;
  return h;
}

// ---- 资源泳道：把"这一刻账上有多少"画成时间轴上的方块 ----
function resourceDefs(){
  const out = [];
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    out.push({label: c.cn + ' 协奏', color: COLORS[slot % 3], max: 100, suf: '',
              get: st => st.conc[slot] || 0});
  });
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx], cf = charCfg(slot);
    out.push({label: `${c.cn} 能量`,
              color: '#8FA6C8', max: 100, suf: '%',
              get: st => Math.min(100, (st.energy[slot] || 0) / (cf.ult_cost || 125) * 100)});
  });
  (CFG.resources || []).forEach((r, i) => {
    if (!r.name) return;
    let peak = 0;
    if (r.max == null || r.max === '') {
      SIM.rows.forEach(x => { peak = Math.max(peak, x.res[r.name] || 0); });
    }
    out.push({label: r.name, color: RES_COLORS[i % RES_COLORS.length], suf: '',
              max: (r.max == null || r.max === '') ? Math.max(1, peak) : +r.max,
              get: st => st.res[r.name] || 0});
  });
  return out;
}
function renderResources(){
  const host = el('#resLanes');
  host.innerHTML = '';
  // 空轴连表头一起收起来，否则界面上留着一条孤零零的"资源 / 状态"
  const head = document.querySelector('.reshead');
  if (head) head.style.display = steps.length ? 'flex' : 'none';
  if (!steps.length) return;
  resourceDefs().forEach(d => {
    const row = document.createElement('div');
    row.className = 'lrow res';
    row.innerHTML = `<div class="lab">${esc(d.label)}</div>
      <div class="area" style="width:${CANVAS_W}px"></div>`;
    const area = row.querySelector('.area');
    SIM.rows.forEach(r => {
      const v = d.get(r);
      if (!v) return;
      const h = Math.max(2, Math.min(24, v / d.max * 24));
      const seg = document.createElement('div');
      seg.className = 'seg' + (v >= d.max * 0.999 ? ' full' : '');
      seg.style.left = px(r.start) + 'px';
      seg.style.width = Math.max(2, px(r.cast) - 1) + 'px';
      seg.style.height = h + 'px';
      seg.style.background = d.color;
      const w = px(r.cast);
      if (w >= 26) seg.innerHTML = `<i>${Math.round(v)}${d.suf || ''}</i>`;
      seg.title = `${fmt(r.start / 1000)}s · ${d.label} ${Math.round(v)}${d.suf || ''}`
                + (r.delta && r.delta[d.label] ? `（${r.delta[d.label] > 0 ? '+' : ''}${r.delta[d.label]}）` : '');
      area.appendChild(seg);
    });
    host.appendChild(row);
  });
}

// ---- 共鸣回路泳道：全角色自动提取的专属回路槽位 ----
function renderForte(){
  const host = el('#forteLanes');
  const head = el('#forteHead');
  if (!host) return;
  host.innerHTML = '';
  const defs = (SIM && SIM.forteDefs) || [];
  if (head) head.style.display = (steps.length && defs.length) ? 'flex' : 'none';
  if (!steps.length || !defs.length) return;
  defs.forEach((fd, idx) => {
    const g = fd.g;
    const maxV = +g.max || 100;
    const color = FORTE_COLORS[idx % FORTE_COLORS.length];
    const row = document.createElement('div');
    row.className = 'lrow res';
    const hasAuto = (g.rules && g.rules.length) || g.rate_per_sec > 0;
    const labText = `${fd.charCn}·${g.name}`;
    const hintTxt = (g.hints && g.hints.length) ? ('\n获取说明：' + g.hints.join('；')) : '';
    row.innerHTML = `<div class="lab" title="${esc(labText)}（上限 ${maxV}${esc(g.unit || '')}${hasAuto ? '' : '；官方未标具体数值，可在单步资源事件中手填'}）${esc(hintTxt)}">${esc(labText)}</div>
      <div class="area" style="width:${CANVAS_W}px"></div>`;
    const area = row.querySelector('.area');
    SIM.rows.forEach(r => {
      const v = (r.forte && r.forte[fd.key]) || 0;
      if (!v) return;
      const h = Math.max(2, Math.min(24, v / maxV * 24));
      const seg = document.createElement('div');
      seg.className = 'seg' + (v >= maxV * 0.999 ? ' full' : '');
      seg.style.left = px(r.start) + 'px';
      seg.style.width = Math.max(2, px(r.cast) - 1) + 'px';
      seg.style.height = h + 'px';
      seg.style.background = color;
      const w = px(r.cast);
      if (w >= 26) seg.innerHTML = `<i>${fmt(v)}/${maxV}</i>`;
      const dv = r.forteDelta && r.forteDelta[fd.key];
      seg.title = `${fmt(r.start / 1000)}s · ${labText} ${fmt(v)}/${maxV}${g.unit || ''}`
                + (dv ? `（${dv > 0 ? '+' : ''}${fmt(dv)}）` : '') + hintTxt;
      area.appendChild(seg);
    });
    host.appendChild(row);
  });
}

// ---- Buff 覆盖泳道：列出当前配队全部已启用的 Buff（已触发显示色条，未触发灰显并标触发条件） ----
const TRIG_CN = {
  outro: '延奏切出', intro: '变奏入场', ult: '共鸣解放', skill: '共鸣技能',
  heavy: '重击/蓄力', basic: '普攻', echo: '声骸技能', execution: '处决/谐度破坏', action: '特定招式',
};
function renderBuffs(){
  const host = el('#buffLanes');
  const head = el('#buffHead');
  if (!host) return;
  host.innerHTML = '';
  const spans = (SIM && SIM.buffSpans) || [];
  // 先收集当前队伍 3 个角色全部已启用的 Buff，确保没触发的也一眼可见
  const groups = [];
  const byKey = {};
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    charBuffs(slot).forEach(b => {
      const gk = `${slot}:${b.name}`;
      if (!byKey[gk]) {
        byKey[gk] = {
          label: `${c.cn}·${b.name}`,
          def: b,
          ownerCn: c.cn,
          list: [],
        };
        groups.push(byKey[gk]);
      }
    });
  });
  spans.forEach(sp => {
    const gk = `${sp.ownerSlot}:${sp.name}`;
    if (!byKey[gk]) {
      byKey[gk] = {label: `${sp.ownerCn}·${sp.name}`, def: null, ownerCn: sp.ownerCn, list: []};
      groups.push(byKey[gk]);
    }
    byKey[gk].list.push(sp);
  });

  if (head) head.style.display = (steps.length && groups.length) ? 'flex' : 'none';
  if (!steps.length || !groups.length) return;

  // 按角色分组：已触发的排前，未触发的排后，并在左侧标签上标出触发时刻，方便一眼定位
  groups.sort((a, b) => {
    const as = a.list.length ? a.list[0].start : 1e9;
    const bs = b.list.length ? b.list[0].start : 1e9;
    return as - bs;
  });

  const maxEnd = Math.max(SIM.total, 1);
  groups.forEach(g => {
    const row = document.createElement('div');
    const untriggered = g.list.length === 0;
    row.className = 'lrow buff' + (untriggered ? ' idle' : '');
    const atTxt = untriggered ? '' : ` @${fmt(g.list[0].start / 1000)}s`;
    const defTip = g.def
      ? `${g.label}${atTxt}\n${g.def.summary} · ${fmt(g.def.duration_ms / 1000)}s\n触发条件：${g.def.trigger === 'action' && g.def.trigger_action ? g.def.trigger_action : (TRIG_CN[g.def.trigger] || g.def.trigger)}`
      : g.label;
    row.innerHTML = `<div class="lab" title="${esc(defTip)}">${esc(g.label)}</div>
      <div class="area" style="width:${CANVAS_W}px"></div>`;
    const area = row.querySelector('.area');
    if (untriggered && g.def) {
      const cond = g.def.trigger === 'action' && g.def.trigger_action
        ? g.def.trigger_action : (TRIG_CN[g.def.trigger] || g.def.trigger);
      const pill = document.createElement('div');
      pill.className = 'bbar untrig';
      pill.textContent = `未触发（需 ${cond}）· ${g.def.summary}`;
      pill.title = defTip;
      area.appendChild(pill);
    }
    g.list.forEach(sp => {
      const clampedEnd = Math.min(sp.end, maxEnd);
      const dur = Math.max(0, clampedEnd - sp.start);
      const w = Math.max(4, px(dur));
      const scopeCls = (sp.scope === 'next') ? 'next'
                     : ((sp.scope === 'team' || sp.scope === 'team_except_self') ? 'team' : 'self');
      const bar = document.createElement('div');
      bar.className = `bbar ${scopeCls}` + (sp.cutReason === 'swap' ? ' cut' : '');
      bar.style.left = px(sp.start) + 'px';
      bar.style.width = w + 'px';
      const cutTxt = sp.cutReason === 'swap'
        ? `✕ 切人消失（原剩余 ${fmt((sp.origEnd - sp.end) / 1000)}s）`
        : (sp.cutReason === 'refresh' ? '↻ 刷新续杯' : `持续至 ${fmt(sp.origEnd / 1000)}s`);
      const text = (w >= 95 ? `${sp.summary} (${fmt((sp.end - sp.start) / 1000)}s)` : sp.summary)
                 + (sp.cutReason === 'swap' ? ' ✕切断' : '');
      bar.innerHTML = `<span class="btxt">${esc(text)}</span>`;
      bar.title = `${sp.ownerCn} · ${sp.name} → ${sp.targetCn}\n`
                + `${sp.summary}\n`
                + `触发：${fmt(sp.start / 1000)}s · ${cutTxt}`
                + (sp.clearOnSwap ? '\n（切走后提前消失）' : '\n（切人保留）');
      area.appendChild(bar);

      // 若被切人提前截断，把原本剩余时长画成红色半透明虚线尾段，一眼看出浪费了多久
      if (sp.cutReason === 'swap' && sp.origEnd > sp.end) {
        const lostEnd = Math.min(sp.origEnd, maxEnd);
        if (lostEnd > sp.end) {
          const cutEl = document.createElement('div');
          cutEl.className = 'bcut';
          cutEl.style.left = px(sp.end) + 'px';
          cutEl.style.width = Math.max(3, px(lostEnd - sp.end)) + 'px';
          cutEl.title = `因切人提前损失的剩余覆盖：${fmt((sp.origEnd - sp.end) / 1000)}s`;
          area.appendChild(cutEl);
        }
      }
    });
    host.appendChild(row);
  });
}

// ---- 悬停：任意时间点的快照 ----
function stateAt(t){
  let hit = null;
  SIM.rows.forEach(r => { if (r.start <= t + 1) hit = r; });
  return hit;
}
function snapHTML(t, r){
  if (!r) return `<span class="k">${fmt(t / 1000)}s · 还没有动作</span>`;
  const bits = [];
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx], cf = charCfg(slot);
    const e = r.energy[slot] || 0;
    bits.push(`${esc(c.cn)} 协奏 <b>${Math.round(r.conc[slot] || 0)}</b>`
            + ` 能量 <b>${Math.round(e / (cf.ult_cost || 125) * 100)}%</b>`);
  });
  ((SIM && SIM.forteDefs) || []).forEach(fd => {
    const v = (r.forte && r.forte[fd.key]) || 0;
    if (v > 0) bits.push(`${esc(fd.g.name)} <b>${fmt(v)}/${fd.g.max}</b>`);
  });
  (CFG.resources || []).forEach(x => {
    if (!x.name) return;
    bits.push(`${esc(x.name)} <b>${Math.round(r.res[x.name] || 0)}</b>`);
  });
  const actBuffs = (SIM.buffSpans || []).filter(sp => sp.start <= t + 1 && sp.end > t);
  if (actBuffs.length) {
    const bTxt = actBuffs.slice(0, 4).map(sp =>
      `${esc(sp.ownerCn)}·${esc(sp.name)}(${fmt((sp.end - t) / 1000)}s)`
    ).join('、') + (actBuffs.length > 4 ? ` 等${actBuffs.length}条` : '');
    bits.push(`Buff <b>${bTxt}</b>`);
  }
  return `<span class="k">${fmt(t / 1000)}s</span> · ${bits.join(' · ')}`;
}

// ============================================================ 选中步骤微调
function renderInsp(){
  const box = el('#insp');
  if (sel < 0 || !steps[sel]) {
    box.innerHTML = `<div class="ih"><b>选中步骤</b>
      <span class="hint">点时间轴上的方块（或下面表格的一行）来微调占场/脱手/协奏/资源事件</span></div>`;
    return;
  }
  const s = steps[sel], ap = actParams(s), c = P.characters[team[s.char]];
  if (!c) { box.innerHTML = ''; return; }
  const cast = castOf(s), anim = animOf(s);
  const own = s.resources || [];
  const evHtml = own.map((p, k) => `<span class="ev">
      <input class="evn" data-k="${k}" value="${esc(p[0])}" list="resNames" placeholder="资源">
      <input class="evv" data-k="${k}" type="number" step="1" value="${p[1]}">
      <button class="evx" data-k="${k}" title="删掉这条">✕</button></span>`).join('');
  const forteNames = [];
  ((SIM && SIM.forteDefs) || []).forEach(fd => {
    if (!forteNames.includes(fd.g.name)) forteNames.push(fd.g.name);
  });
  const names = Array.from(new Set(
    (CFG.resources || []).map(r => r.name).filter(Boolean).concat(forteNames)
  ));
  const simRow = (SIM && SIM.rows[sel]) || null;
  const isHold = (s.flags || []).includes('hold') || s.type === 'heavy';
  const isPar = (s.flags || []).includes('parallel');
  const canPar = sel > 0 && s.type !== 'intro' && s.type !== 'swap';
  const buffBadges = [];
  const forteBadges = [];
  if (simRow) {
    ((SIM && SIM.forteDefs) || []).forEach(fd => {
      const v = (simRow.forte && simRow.forte[fd.key]) || 0;
      const dv = simRow.forteDelta && simRow.forteDelta[fd.key];
      if (v > 0 || dv) {
        const dTxt = dv ? ` (${dv > 0 ? '+' : ''}${fmt(dv)})` : '';
        forteBadges.push(`<span class="btag ft">${esc(fd.charCn)}·${esc(fd.g.name)} ${fmt(v)}/${fd.g.max}${dTxt}</span>`);
      }
    });
    (simRow.triggersFired || []).forEach(tr => {
      const rcn = tr.resource === 'concerto' ? '协奏' : '能量';
      buffBadges.push(`<span class="btag trig" title="${esc(tr.summary)}">⚡ ${esc(tr.name)} ${rcn}+${tr.amount}</span>`);
    });
    (simRow.buffsGained || []).forEach(b => {
      buffBadges.push(`<span class="btag gain" title="${esc(b.summary)}">▲ 触发 ${esc(b.ownerCn)}·${esc(b.name)} (${fmt(b.durMs / 1000)}s)</span>`);
    });
    (simRow.buffsLost || []).forEach(b => {
      buffBadges.push(`<span class="btag lost" title="${esc(b.summary)}">▼ ${esc(b.reason)} ${esc(b.ownerCn)}·${esc(b.name)}</span>`);
    });
    (simRow.buffsActive || []).forEach(b => {
      buffBadges.push(`<span class="btag act" title="${esc(b.summary)}">● ${esc(b.ownerCn)}·${esc(b.name)} 剩${fmt(b.leftMs / 1000)}s</span>`);
    });
  }
  box.innerHTML = `<div class="ih">
      <b>${esc(s.label || s.action || '未命名')}</b>
      <span class="hint">第 ${sel + 1} 步 · ${esc(c.cn)} ·
        占场 ${Math.round(cast)}ms${anim > cast ? ` · 脱手 ${Math.round(anim - cast)}ms` : ''}</span>
      <span class="grow"></span>
      ${isHold ? '<button class="ib" data-act="parecho" title="在当前蓄力/重击期间并行插入声骸技能（实战自动启用第二并行轨）">＋ 蓄力插声骸</button>' : ''}
      <button class="ib" data-act="dup">复制</button>
      <button class="ib" data-act="swap">在此切人</button>
      <button class="ib danger" data-act="del">删除此步骤</button>
    </div>
    <div class="ibody">
      <label class="f">占场（何时可切）
        <input type="number" step="10" min="0" data-f="cast" value="${Math.round(cast)}"><span class="u">ms</span></label>
      <label class="f">动画总长
        <input type="number" step="10" min="0" data-f="anim" value="${Math.round(anim)}"><span class="u">ms</span></label>
      <label class="f ck"><input type="checkbox" data-f="qs"
        ${ap.can_quickswap === 0 ? '' : 'checked'}> 允许切人脱手</label>
      <label class="f ck"><input type="checkbox" data-f="hold"
        ${(s.flags || []).includes('hold') ? 'checked' : ''}> 长按/蓄力</label>
      ${canPar ? `<label class="f ck"><input type="checkbox" data-f="parallel"
        ${isPar ? 'checked' : ''}> 与上步并行</label>` : ''}
      <label class="f">协奏
        <input type="number" step="1" data-f="concert"
               value="${ap.concert != null ? ap.concert : ''}" placeholder="${concertOf(s)}"><span class="u">+</span></label>
      <label class="f">回能
        <input type="number" step="0.5" data-f="energy"
               value="${ap.energy != null ? ap.energy : ''}" placeholder="${energyOf(s)}"><span class="u">基础</span></label>
    </div>
    ${forteBadges.length ? `<div class="ibody"><span class="fl">共鸣回路</span>${forteBadges.join('')}</div>` : ''}
    ${buffBadges.length ? `<div class="ibody"><span class="fl">本步 Buff</span>${buffBadges.join('')}</div>` : ''}
    <div class="ibody">
      <span class="fl">资源事件</span>${evHtml}
      <button class="ib" data-act="addev">＋ 加一条</button>
      <span class="hint" style="margin:0">（正数=获得，负数=消耗；名字随便起，规则在「沙盘设置」里）</span>
    </div>
    <datalist id="resNames">${names.map(n => `<option value="${esc(n)}">`).join('')}</datalist>`;
  bindInsp(s);
}

function bindInsp(s){
  const box = el('#insp');
  const q = k => box.querySelector(`[data-f="${k}"]`);
  q('cast').onchange = e => {
    const v = parseInt(e.target.value, 10);
    s.duration_ms = Number.isFinite(v) ? Math.max(0, v) : null;
    render();
  };
  q('anim').onchange = e => patchAction({anim_ms: numOrNull(e.target.value)});
  q('qs').onchange = e => patchAction({can_quickswap: e.target.checked ? 1 : 0});
  q('hold').onchange = e => {
    s.flags = s.flags || [];
    const idx = s.flags.indexOf('hold');
    if (e.target.checked && idx < 0) s.flags.push('hold');
    else if (!e.target.checked && idx >= 0) s.flags.splice(idx, 1);
    render();
  };
  const parEl = q('parallel');
  if (parEl) {
    parEl.onchange = e => {
      s.flags = s.flags || [];
      const idx = s.flags.indexOf('parallel');
      if (e.target.checked && idx < 0) s.flags.push('parallel');
      else if (!e.target.checked && idx >= 0) s.flags.splice(idx, 1);
      render();
    };
  }
  q('concert').onchange = e => patchAction({concert: numOrNull(e.target.value)});
  q('energy').onchange = e => patchAction({energy: numOrNull(e.target.value)});

  box.querySelectorAll('.evn,.evv').forEach(inp => {
    inp.onchange = () => {
      const k = +inp.dataset.k;
      const row = box.querySelectorAll('.ev')[k];
      const name = row.querySelector('.evn').value.trim();
      const v = parseFloat(row.querySelector('.evv').value) || 0;
      s.resources = s.resources || [];
      s.resources[k] = [name, v];
      render();
    };
  });
  box.querySelectorAll('.evx').forEach(btn => {
    btn.onclick = () => {
      s.resources.splice(+btn.dataset.k, 1);
      render();
    };
  });
  box.querySelector('[data-act="addev"]').onclick = () => {
    s.resources = s.resources || [];
    const n = (CFG.resources[0] || {}).name || '';
    s.resources.push([n, 1]);
    render();
  };
  const pe = box.querySelector('[data-act="parecho"]');
  if (pe) pe.onclick = () => insertParallelEcho(sel);
  box.querySelector('[data-act="dup"]').onclick = () => {
    const copy = JSON.parse(JSON.stringify(s));
    copy.resources = (s.resources || []).map(p => [p[0], p[1]]);
    steps.splice(sel + 1, 0, copy);
    if (sel + 1 <= loopFrom) loopFrom += 1;
    sel = sel + 1;
    render();
  };
  box.querySelector('[data-act="del"]').onclick = () => removeStep(sel);
  box.querySelector('[data-act="swap"]').onclick = e => openSwitchMenu(e.clientX, e.clientY, sel);
}
function numOrNull(v){
  if (v === '' || v == null) return null;
  const n = parseFloat(v);
  return Number.isFinite(n) ? n : null;
}

// 动作级参数写回库。改的是"这一招"，所有用到它的步都会跟着变 ——
// 这是对的：占场/脱手是动作的物理属性，不是某条轴的选择。
async function patchAction(patch){
  const s = steps[sel];
  if (!s) return;
  if (!SERVER) {
    alert('这个页面是直接打开的文件，连不上项目 —— 填的动作参数存不进库。');
    return;
  }
  const c = P.characters[team[s.char]];
  const item = actParams(s);
  const body = {char: c.en, key: item.key || '', slot: s.slot || SLOT_OF_TYPE[s.type] || '',
                action: s.action || '', orig: item.orig || '', label: s.label || ''};
  Object.assign(body, patch);
  try {
    const r = await api('/api/action_meta', body);
    Object.keys(patch).forEach(k => {
      if (r.params[k] == null) delete item[k]; else item[k] = r.params[k];
    });
    render(); renderSide();
  } catch (e) { alert('写回动作库失败：' + e.message); }
}

// ============================================================ 动作参数弹窗
function openActionEditor(item, slot){
  const body = document.createElement('div');
  body.className = 'mask';
  body.id = 'maskAct';
  body.innerHTML = `<div class="modal narrow">
    <div class="modal-h"><b>${esc(item.label)}</b>
      <span class="hint">${esc(P.characters[team[slot]].cn)} ·
        填一次，所有轴共用</span>
      <button class="x" data-x="1">✕</button></div>
    <div class="cfg" style="padding:14px 18px">
      <div class="crow"><b>占场</b>
        <input type="number" step="10" min="0" id="afCast"
               value="${item.cast_ms != null ? Math.round(item.cast_ms) : ''}"
               placeholder="默认"> ms
        <span class="hint" style="margin:0">按下去之后多久能切人</span></div>
      <div class="crow"><b>动画总长</b>
        <input type="number" step="10" min="0" id="afAnim"
               value="${item.anim_ms != null ? Math.round(item.anim_ms) : ''}"
               placeholder="同上"> ms
        <span class="hint" style="margin:0">站场上打完要多久；比占场长的部分就是脱手尾巴</span></div>
      <div class="crow"><b>协奏</b>
        <input type="number" step="1" id="afConcert"
               value="${item.concert != null ? item.concert : ''}"> +
        <span class="hint" style="margin:0">这一招回多少协奏（会覆盖配表里的值）</span></div>
      <div class="crow"><b>回能</b>
        <input type="number" step="0.5" id="afEnergy"
               value="${item.energy != null ? item.energy : ''}">
        <span class="hint" style="margin:0">基础回能，沙盘会自动乘上你的共鸣效率</span></div>
      <div class="crow"><b>脱手</b>
        <label class="f ck"><input type="checkbox" id="afQs"
          ${item.can_quickswap === 0 ? '' : 'checked'}> 允许切人脱手</label>
        <span class="hint" style="margin:0">技能描述里写着「切换角色则提前退出」的，取消勾选</span></div>
      <div class="timer-box">
        <label class="f">60fps 帧数换算：占场
          <input type="number" min="0" step="1" id="afCastF" placeholder="帧" style="width:52px"></label>
        <label class="f">动画
          <input type="number" min="0" step="1" id="afAnimF" placeholder="帧" style="width:52px"></label>
        <button class="ib" id="afTapBtn" title="对着游戏/录像：第1次按=动作开始，第2次按=可切人(占场)，第3次按=动画结束">⏱ 秒表实测</button>
        <span class="tstat" id="afTapStat"></span>
      </div>
    </div>
    <div class="modal-f">
      <button class="ib" data-x="1">取消</button>
      <button class="primary" id="afSave">保存</button></div>
  </div>`;
  document.body.appendChild(body);
  requestAnimationFrame(() => body.classList.add('on'));
  const close = () => body.remove();
  body.querySelectorAll('[data-x]').forEach(b => b.onclick = close);
  const castF = body.querySelector('#afCastF'), animF = body.querySelector('#afAnimF');
  castF.oninput = () => {
    const f = parseFloat(castF.value);
    if (Number.isFinite(f) && f >= 0) el('#afCast').value = Math.round(f * 1000 / 60);
  };
  animF.oninput = () => {
    const f = parseFloat(animF.value);
    if (Number.isFinite(f) && f >= 0) el('#afAnim').value = Math.round(f * 1000 / 60);
  };
  let tapStage = 0, tapT0 = 0;
  const tapBtn = body.querySelector('#afTapBtn'), tapStat = body.querySelector('#afTapStat');
  tapBtn.onclick = () => {
    const now = performance.now();
    if (tapStage === 0) {
      tapT0 = now; tapStage = 1;
      tapBtn.textContent = '⏱ 标可切人 (占场)';
      tapStat.textContent = '计时中…';
    } else if (tapStage === 1) {
      const ms = Math.round(now - tapT0);
      el('#afCast').value = ms;
      tapStage = 2;
      tapBtn.textContent = '⏱ 标动画结束';
      tapStat.textContent = `占场 ${ms}ms，继续等动画结束…`;
    } else {
      const ms = Math.round(now - tapT0);
      el('#afAnim').value = ms;
      tapStage = 0;
      tapBtn.textContent = '⏱ 重新秒表实测';
      tapStat.textContent = `已填：占场 ${el('#afCast').value}ms / 动画 ${ms}ms`;
    }
  };
  body.querySelector('#afSave').onclick = async () => {
    const patch = {
      cast_ms: numOrNull(el('#afCast').value),
      anim_ms: numOrNull(el('#afAnim').value),
      concert: numOrNull(el('#afConcert').value),
      energy: numOrNull(el('#afEnergy').value),
      can_quickswap: el('#afQs').checked ? 1 : 0,
    };
    close();
    if (!SERVER) { alert('这个页面是直接打开的文件，连不上项目，存不进库'); return; }
    const c = P.characters[team[slot]];
    try {
      const r = await api('/api/action_meta',
        Object.assign({char: c.en, key: item.key || '', slot: item.slot,
                       action: item.action || '', orig: item.orig || '',
                       label: item.label || ''}, patch));
      ['cast_ms', 'anim_ms', 'concert', 'energy', 'can_quickswap'].forEach(k => {
        if (r.params[k] == null) delete item[k]; else item[k] = r.params[k];
      });
      render(); renderSide();
      flash('已写回动作库');
    } catch (e) { alert('保存失败：' + e.message); }
  };
}

// ============================================================ 纵表
function renderTable(){
  const box = el('#rows');
  box.innerHTML = steps.map((s, i) => {
    const c = P.characters[team[s.char]];
    if (!c) return '';
    const tag = tagOf(s);
    const icon = s.icon >= 0
      ? `<span class="icw"><img src="${pic(s.icon)}"><i class="tg">${esc(tag)}</i></span>`
      : `<span class="noimg" style="background:${c.color}22;color:${c.color}">${esc(tag)}</span>`;
    const vtag = s.variant ? `<span class="vtag">${esc(s.variant)}</span>` : '';
    const loose = (s.bound === false && s.type !== 'intro' && s.type !== 'swap') ? ' unbound' : '';
    const loopMark = i === loopFrom && loopFrom > 0 && loopFrom < steps.length;
    const cls = 'tr' + (i === sel ? ' on' : '') + (loopMark ? ' start' : '');
    const short = aliases[s.char + 1] || initials(c.cn);
    const con = concertOf(s), conEst = concertIsEst(s);
    const en = energyOf(s), enEst = energyIsEst(s);
    return `<div class="${cls}" data-i="${i}" draggable="true">
      <span class="n">${i + 1}${loopMark ? ' ⟲' : ''}</span>
      <span class="who"><i style="background:${COLORS[s.char % 3]}"></i>${esc(short)}</span>
      <span class="act">${icon}<b class="nm2${loose}">${esc(s.label || s.action || '（未绑定动作）')}</b>${vtag}</span>
      <span class="flags">${FLAG_BTNS.map(([f, cn, why]) => {
        const no = f === 'parallel' && (s.type === 'intro' || s.type === 'swap');
        const on = (s.flags || []).includes(f);
        return `<button class="flg${on ? ' on' : ''}${no ? ' off' : ''}"
                        data-flag="${f}" ${no ? 'disabled' : ''}
                        title="${no ? '切人不能并行' : why}">${cn}</button>`;
      }).join('')}</span>
      <span class="m">${s.motion ? s.motion + '%' : '—'}</span>
      <span class="c${con ? (conEst ? ' est' : '') : ' zero'}" title="${conEst ? '按动作类型估算（点 ✎ 可填实测值）' : '配表/实测值'}">${con ? (conEst ? '~' : '+') + con : '—'}</span>
      <span class="en${en ? (enEst ? ' est' : '') : ' zero'}" title="${enEst ? '基础回能估算（前台100%/后台50% × 共鸣效率）' : '实测基础回能'}">${en ? (enEst ? '~' : '+') + en : '—'}</span>
      <span class="t">${Math.round(castOf(s))}ms</span>
      <button class="delbtn" data-del="${i}" title="删除此步骤">✕</button>
    </div>`;
  }).join('');
  box.querySelectorAll('.delbtn').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      removeStep(+btn.dataset.del);
    };
  });
  box.querySelectorAll('.flg').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      const i = +btn.closest('.tr').dataset.i;
      const f = btn.dataset.flag;
      if (btn.disabled) return;
      const list = steps[i].flags || (steps[i].flags = []);
      const at = list.indexOf(f);
      if (at >= 0) list.splice(at, 1); else list.push(f);
      render();
    };
  });
  box.querySelectorAll('.tr').forEach(tr => {
    tr.onclick = () => select(+tr.dataset.i, false);
    tr.addEventListener('contextmenu', e => {
      e.preventDefault();
      openLoopMenu(e.clientX, e.clientY, +tr.dataset.i);
    });
    tr.addEventListener('dragstart', e => {
      e.dataTransfer.setData('text/plain', JSON.stringify({kind: 'move', from: +tr.dataset.i}));
      e.dataTransfer.effectAllowed = 'move';
      tr.classList.add('drag');
    });
    tr.addEventListener('dragend', () => {
      tr.classList.remove('drag');
      box.querySelectorAll('.drop-before,.drop-after').forEach(n =>
        n.classList.remove('drop-before', 'drop-after'));
    });
    tr.addEventListener('dragover', e => {
      e.preventDefault();
      const r = tr.getBoundingClientRect();
      const after = e.clientY > r.top + r.height / 2;
      tr.classList.toggle('drop-after', after);
      tr.classList.toggle('drop-before', !after);
    });
    tr.addEventListener('dragleave', () =>
      tr.classList.remove('drop-before', 'drop-after'));
    tr.addEventListener('drop', e => {
      e.preventDefault();
      e.stopPropagation();
      let p; try { p = JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return; }
      if (p.kind !== 'move') return;
      const r = tr.getBoundingClientRect();
      let to = +tr.dataset.i + (e.clientY > r.top + r.height / 2 ? 1 : 0);
      if (p.from < to) to -= 1;
      moveStep(p.from, to);
    });
  });
}

const FLAG_BTNS = [
  ['parallel', '并', '和上一步同时按（前一步要是重击/长按，并行才真的触发）'],
  ['hold', '长', '长按才算，短按不推进'],
  ['uncancellable', '锁', '这一步没打完不能被打断'],
];

function select(i, scrollTable){
  sel = i;
  document.querySelectorAll('.tr.on').forEach(x => x.classList.remove('on'));
  document.querySelectorAll('.blk.on').forEach(x => x.classList.remove('on'));
  const tr = document.querySelector(`.tr[data-i="${i}"]`);
  if (tr) {
    tr.classList.add('on');
    if (scrollTable) tr.scrollIntoView({block: 'nearest'});
  }
  const blk = document.querySelector(`.blk[data-i="${i}"]`);
  if (blk) blk.classList.add('on');
  renderInsp();
}

// ============================================================ 循环起点 / 菜单
function cutMs(){
  return steps.slice(0, Math.max(0, Math.min(loopFrom, steps.length)))
              .reduce((a, s) => a + castOf(s), 0);
}
function syncCutInputs(){
  const box = el('#cutIn'), out = el('#cutOut');
  if (!box) return;
  box.max = steps.length;
  box.value = loopFrom;
  if (!steps.length) out.textContent = '循环 —';
  else if (loopFrom >= steps.length) out.textContent = '不循环';
  else if (loopFrom <= 0) out.textContent = `循环 ${steps.length}`;
  else out.textContent = `循环 ${steps.length - loopFrom}`;
  const lt = el('#loopTarget'), sc = el('#swapCd');
  if (document.activeElement !== lt) lt.value = fmt((+CFG.loop_target_ms || 25000) / 1000);
  if (document.activeElement !== sc) sc.value = +CFG.swap_cd_ms || 1000;
}
function openLoopMenu(x, y, i){
  const s = steps[i];
  const isHold = (s.flags || []).includes('hold') || s.type === 'heavy';
  const items = [
    [`从这一步开始循环（第 ${i + 1} 步起）`, () => { loopFrom = i; render(); }],
    ['不循环（全程启动轴）', () => { loopFrom = steps.length; render(); }],
    ['取消分界（整条都循环）', () => { loopFrom = 0; render(); }],
    ['在此步后插入切人…', () => openSwitchMenu(x, y, i)],
  ];
  if (isHold) {
    items.push(['＋ 蓄力中并行插入声骸', () => insertParallelEcho(i)]);
  }
  if (i > 0) items.push(['上移一步', () => moveStep(i, i - 1)]);
  if (i < steps.length - 1) items.push(['下移一步', () => moveStep(i, i + 1)]);
  items.push(['复制此步骤', () => {
    const copy = JSON.parse(JSON.stringify(s));
    copy.resources = (s.resources || []).map(p => [p[0], p[1]]);
    steps.splice(i + 1, 0, copy);
    if (i + 1 <= loopFrom) loopFrom += 1;
    sel = i + 1;
    render();
  }]);
  items.push(['✕ 删除此步骤', () => removeStep(i), 'danger']);
  showMenu(x, y, `${i + 1}. ${s.label || s.action || ''}`, items);
}
function openSwitchMenu(x, y, after){
  const here = steps[after];
  const items = [];
  team.forEach((idx, slot) => {
    if (idx === null || slot === here.char) return;
    const c = P.characters[idx];
    items.push([`变奏切到 ${c.cn}（消耗 100 协奏）`, () => insertSwitch(after, slot, 'intro')]);
    items.push([`裸切到 ${c.cn}（协奏不够时用）`, () => insertSwitch(after, slot, 'swap')]);
  });
  if (!items.length) return;
  showMenu(x, y, '在这一步之后插入切人', items);
}
function insertSwitch(after, slot, type){
  const st = {char: slot, slot: type === 'intro' ? 'intro' : 'swap',
              type, action: '', label: type === 'intro' ? '变奏入场' : '裸切（不接变奏）',
              motion: 0, icon: -1, variant: '', custom_icon: '',
              bound: false, duration_ms: null, expected_events: [], flags: [], resources: []};
  steps.splice(after + 1, 0, st);
  sel = after + 1;
  render();
}
function showMenu(x, y, title, items){
  const d = el('#menu');
  d.innerHTML = `<div class="mh">${esc(title)}</div>`
    + items.map((it, k) => `<button class="${it[2] || ''}" data-k="${k}">${esc(it[0])}</button>`).join('');
  d.classList.add('on');
  const w = 240, h = 40 + items.length * 30;
  d.style.left = Math.min(x, innerWidth - w - 8) + 'px';
  d.style.top = Math.min(y, innerHeight - h - 8) + 'px';
  d.querySelectorAll('button').forEach(btn => {
    btn.onclick = () => { d.classList.remove('on'); items[+btn.dataset.k][1](); };
  });
}
document.addEventListener('mousedown', e => {
  const d = el('#menu');
  if (d.classList.contains('on') && !d.contains(e.target)) d.classList.remove('on');
});

// ============================================================ 拖入泳道
function bindDrop(){
  const host = el('#lanes');
  host.addEventListener('dragover', e => e.preventDefault());
  host.addEventListener('drop', e => {
    e.preventDefault();
    let p; try { p = JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return; }
    if (!e.target.closest('.lane,.area')) return;
    // **从左侧拖进来 = 追加到末尾**，不看鼠标落在哪个 x。
    // 泳道里的方块连续铺满，按落点算插入位置实际是"看运气"；
    // 想精确调顺序请用**下面的表格拖行**。
    if (p.kind === 'new') {
      const it = p.item;
      steps.push({char: p.slot, slot: it.slot || SLOT_OF_TYPE[it.type] || '',
                  type: it.type, action: it.action || '', label: it.label,
                  motion: it.motion, icon: it.icon, variant: '', custom_icon: '',
                  bound: !!it.action || it.motion > 0, duration_ms: null,
                  expected_events: [], flags: it.default_hold ? ['hold'] : [], resources: []});
    } else {
      moveStep(p.from, steps.length - 1);
      return;
    }
    render();
  });
}

// ============================================================ 配队弹窗
function openPicker(){
  pickSlot = team.findIndex(v => v === null);
  if (pickSlot < 0) pickSlot = 0;
  el('#mask').classList.add('on');
  el('#q').value = ''; drawSlots(); drawGrid('');
}
function drawSlots(){
  el('#slots').innerHTML = team.map((idx, i) => {
    const c = idx === null ? null : P.characters[idx];
    return `<div class="slot ${i === pickSlot ? 'on' : ''}" data-i="${i}">
      ${c ? face(c, 34) : ''}<span class="ph">${c ? esc(c.cn) : '空槽位'}</span></div>`;
  }).join('');
  el('#slots').querySelectorAll('.slot').forEach(s => {
    s.onclick = () => { pickSlot = +s.dataset.i; drawSlots(); };
  });
}
function drawGrid(q){
  const kw = q.trim().toLowerCase();
  el('#grid').innerHTML = P.characters.map((c, i) => {
    if (kw && !(c.cn.includes(kw) || c.en.toLowerCase().includes(kw))) return '';
    const tile = c.avatar >= 0 ? `<img src="${pic(c.avatar)}">`
      : `<div class="fb2" style="background:${c.color}22;color:${c.color}">${initials(c.cn)}</div>`;
    return `<div class="cell ${team.includes(i) ? 'sel' : ''}" data-i="${i}">
      ${tile}<span>${esc(c.cn)}</span></div>`;
  }).join('');
  el('#grid').querySelectorAll('.cell').forEach(cell => {
    cell.onclick = () => {
      const i = +cell.dataset.i;
      team = team.map(v => v === i ? null : v);
      team[pickSlot] = i;
      const next = team.findIndex(v => v === null);
      if (next >= 0) pickSlot = next;
      drawSlots(); drawGrid(el('#q').value);
      ensureChar(P.characters[i].en).then(() => { renderSide(); render(); });
      renderSide(); render();
    };
  });
}

// ============================================================ 沙盘设置
function openCfg(){
  el('#maskCfg').classList.add('on');
  renderCfg();
}
function renderCfg(){
  const chars = team.filter(i => i !== null).map(i => P.characters[i]);
  CFG.resources = CFG.resources || [];
  CFG.rules = CFG.rules || [];
  el('#cfgBody').innerHTML = `
    <div class="cfg-s">
      <div class="cfg-t">队伍 · 充能面板（已自动读取账号同步数据）
        <button class="ib" id="btnSyncReset" title="把本轴所有角色的共鸣效率重置为账号库同步值">重置为账号同步值</button>
      </div>
      <div class="crow">
        <label class="f ck"><input type="checkbox" id="cfgFullUlt"
          ${CFG.start_full_ult === false ? '' : 'checked'}> 开局角色大招充能满（默认开启）</label>
        <span class="hint" style="margin:0">实战回能按前台 100% / 后台 50% × 各自共鸣效率计算</span>
      </div>
      ${chars.map(c => {
        const cf = CFG.team[c.en] || (CFG.team[c.en] = {});
        if (cf.er == null) cf.er = (c.energy_regen == null ? 1 : c.energy_regen);
        if (cf.ult_cost == null) cf.ult_cost = c.ult_cost || 125;
        const acc = c.account
          ? `同步：Lv${c.account.level} C${c.account.chain} · ${c.account.weapon || '无武器'} R${c.account.weapon_refine}`
          : '未同步（默认 100%）';
        return `<div class="crow">${face(c, 26)}<b>${esc(c.cn)}</b>
          <label class="f">共鸣效率<input type="number" step="0.1" min="100"
             data-er="${esc(c.en)}" value="${Math.round(cf.er * 1000) / 10}"><span class="u">%</span></label>
          <label class="f">大招消耗<input type="number" step="5" min="1"
             data-cost="${esc(c.en)}" value="${cf.ult_cost}"><span class="u">能量</span></label>
          <span class="hint" style="margin:0">${esc(acc)}</span>
        </div>`;
      }).join('')}
      <p class="hint">共鸣效率优先取你在账号页同步的真实面板，也可在此临时覆盖试算。</p>
    </div>
    <div class="cfg-s">
      <div class="cfg-t">共鸣回路追踪开关（自动从配表提取，原文未标点数可在单步资源事件中手填）</div>
      ${chars.map(c => {
        const list = c.forte || [];
        if (!list.length) return '';
        return list.map(g => {
          const fk = c.en + ':' + g.id;
          const on = forteEnabled(c.en, g.id);
          const rTxt = (g.rules && g.rules.length)
            ? g.rules.slice(0, 4).map(r => `${r.match} ${r.delta === 'all' ? '清零' : (r.delta > 0 ? '+' + r.delta : r.delta)}`).join(' · ')
            : (g.rate_per_sec > 0 ? `自然回复 ${g.rate_per_sec}/s` : '仅显示槽位，支持单步手填');
          return `<div class="crow">
            <label class="f ck"><input type="checkbox" data-forte="${esc(fk)}" ${on ? 'checked' : ''}>
              <b>${esc(c.cn)}</b> · ${esc(g.name)}（上限 ${g.max}${esc(g.unit || '')}）</label>
            <span class="hint" style="margin:0">${esc(rTxt)}</span>
          </div>`;
        }).join('');
      }).join('') || '<p class="hint">当前配队暂无共鸣回路槽位。</p>'}
    </div>
    <div class="cfg-s">
      <div class="cfg-t">Buff 追踪开关（自动提取延奏 / 大招 / 固有 / 已解锁链 / 武器 / 套装 / 主声骸）</div>
      ${chars.map(c => {
        const list = c.buffs || [];
        if (!list.length) return '';
        return list.map(b => {
          const bk = c.en + ':' + b.id;
          const on = buffEnabled(c.en, b.id);
          return `<div class="crow">
            <label class="f ck"><input type="checkbox" data-buff="${esc(bk)}" ${on ? 'checked' : ''}>
              <b>${esc(c.cn)}</b> · ${esc(b.name)}</label>
            <span class="hint" style="margin:0">${esc(b.summary)} · ${fmt(b.duration_ms / 1000)}s${b.clear_on_swap ? ' · 切人消失' : ''}</span>
          </div>`;
        }).join('');
      }).join('') || '<p class="hint">当前配队暂无可追踪的持续 Buff。</p>'}
    </div>
    <div class="cfg-s">
      <div class="cfg-t">自定义资源 <button class="ib" id="btnPreset">光噪队预设</button></div>
      ${CFG.resources.map((r, i) => `<div class="crow">
        <input class="rname" data-ri="${i}" data-k="name" value="${esc(r.name)}" placeholder="名称，如 焰光">
        <label class="f">初始<input type="number" data-ri="${i}" data-k="initial"
          value="${r.initial == null ? 0 : r.initial}"></label>
        <label class="f">上限<input type="number" data-ri="${i}" data-k="max"
          value="${r.max == null ? '' : r.max}" placeholder="不限"></label>
        <button class="ib danger" data-delres="${i}">✕</button></div>`).join('')}
      <button class="ib" id="btnAddRes">＋ 加一个资源</button>
    </div>
    <div class="cfg-s">
      <div class="cfg-t">规则（别人给怪上的光噪，照样给赞妮涨焰光）</div>
      ${CFG.rules.map((r, i) => `<div class="crow">
        <input data-rl="${i}" data-k="when" value="${esc(r.when)}" placeholder="当…增加">
        <span>→</span>
        <input data-rl="${i}" data-k="then" value="${esc(r.then)}" placeholder="加到…">
        <span>×</span>
        <input type="number" step="1" data-rl="${i}" data-k="factor"
          value="${r.factor == null ? 1 : r.factor}">
        <select data-rl="${i}" data-k="owner">
          <option value="">全队</option>
          ${chars.map(c => `<option value="${esc(c.en)}"
             ${r.owner === c.en ? 'selected' : ''}>${esc(c.cn)}</option>`).join('')}
        </select>
        <button class="ib danger" data-delrule="${i}">✕</button></div>`).join('')}
      <button class="ib" id="btnAddRule">＋ 加一条规则</button>
      <p class="hint">规则只在"这条资源本步是净增"时触发，不会来回套娃。选角色 = 那个角色在队里才生效。</p>
    </div>`;
  bindCfg();
}
function bindCfg(){
  const box = el('#cfgBody');
  const fu = el('#cfgFullUlt');
  if (fu) fu.onchange = () => { CFG.start_full_ult = fu.checked; render(); };
  const rs = el('#btnSyncReset');
  if (rs) rs.onclick = () => {
    team.filter(i => i !== null).forEach(i => {
      const c = P.characters[i];
      CFG.team[c.en] = {er: c.energy_regen == null ? 1 : c.energy_regen, ult_cost: c.ult_cost || 125};
    });
    renderCfg(); render();
    flash('已同步为账号库最新共鸣效率');
  };
  box.querySelectorAll('[data-forte]').forEach(inp => {
    inp.onchange = () => {
      CFG.forte_off = CFG.forte_off || {};
      if (inp.checked) delete CFG.forte_off[inp.dataset.forte];
      else CFG.forte_off[inp.dataset.forte] = true;
      render();
    };
  });
  box.querySelectorAll('[data-buff]').forEach(inp => {
    inp.onchange = () => {
      CFG.buff_off = CFG.buff_off || {};
      if (inp.checked) delete CFG.buff_off[inp.dataset.buff];
      else CFG.buff_off[inp.dataset.buff] = true;
      render();
    };
  });
  box.querySelectorAll('[data-er]').forEach(inp => {
    inp.onchange = () => {
      CFG.team[inp.dataset.er].er = (parseFloat(inp.value) || 100) / 100;
      render();
    };
  });
  box.querySelectorAll('[data-cost]').forEach(inp => {
    inp.onchange = () => {
      CFG.team[inp.dataset.cost].ult_cost = parseFloat(inp.value) || 125;
      render();
    };
  });
  box.querySelectorAll('[data-ri]').forEach(inp => {
    inp.onchange = () => {
      const r = CFG.resources[+inp.dataset.ri];
      const k = inp.dataset.k;
      if (k === 'name') r.name = inp.value.trim();
      else if (k === 'max') r.max = inp.value === '' ? null : (parseFloat(inp.value) || 0);
      else r.initial = parseFloat(inp.value) || 0;
      renderCfg(); render();
    };
  });
  box.querySelectorAll('[data-delres]').forEach(b => {
    b.onclick = () => { CFG.resources.splice(+b.dataset.delres, 1); renderCfg(); render(); };
  });
  box.querySelectorAll('[data-rl]').forEach(inp => {
    inp.onchange = () => {
      const r = CFG.rules[+inp.dataset.rl], k = inp.dataset.k;
      r[k] = k === 'factor' ? (parseFloat(inp.value) || 1) : inp.value;
      render();
    };
  });
  box.querySelectorAll('[data-delrule]').forEach(b => {
    b.onclick = () => { CFG.rules.splice(+b.dataset.delrule, 1); renderCfg(); render(); };
  });
  el('#btnAddRes').onclick = () => {
    CFG.resources.push({name: '新资源', initial: 0, max: null});
    renderCfg(); render();
  };
  el('#btnAddRule').onclick = () => {
    CFG.rules.push({when: '', then: '', factor: 1, owner: ''});
    renderCfg(); render();
  };
  el('#btnPreset').onclick = () => {
    const add = (n, mx) => {
      if (!CFG.resources.some(r => r.name === n)) CFG.resources.push({name: n, initial: 0, max: mx});
    };
    add('焰光', 100);
    add('光噪', 999);
    const zanni = team.map(i => i === null ? null : P.characters[i]).find(c => c && c.cn === '赞妮');
    if (!CFG.rules.some(r => r.when === '光噪' && r.then === '焰光')) {
      CFG.rules.push({when: '光噪', then: '焰光', factor: 5, owner: zanni ? zanni.en : ''});
    }
    renderCfg(); render();
  };
}

// ============================================================ 导入导出
function payloadOf(name){
  const team_config = {};
  const al = {};
  team.forEach((idx, i) => {
    if (idx === null) return;
    const c = P.characters[idx];
    team_config[i + 1] = c.en;
    al[i + 1] = aliases[i + 1] || c.cn.replace(/·.*$/, '').slice(0, 1);
  });
  return {
    editor: 1, name,
    loop_from: loopFrom,
    initial_char: initChar != null ? initChar : (steps.length ? steps[0].char + 1 : 1),
    team_config, aliases: al,
    // 轴级配置：充能效率 / 自定义资源 / 规则。跟着剧本走 ——
    // 换个号就是另一套数，它不属于"动作物理参数"那一层。
    sandbox: {
      loop_target_ms: +CFG.loop_target_ms || 25000,
      swap_cd_ms: +CFG.swap_cd_ms || 1000,
      start_full_ult: CFG.start_full_ult !== false,
      team: CFG.team,
      resources: (CFG.resources || []).filter(r => r.name),
      rules: (CFG.rules || []).filter(r => r.when && r.then),
      buff_off: CFG.buff_off || {},
      forte_off: CFG.forte_off || {},
    },
    steps: steps.map(s => {
      const out = {
        char: P.characters[team[s.char]].en, slot: s.slot || SLOT_OF_TYPE[s.type] || '',
        type: s.type, action: s.action, motion: s.motion, label: s.label,
        custom_icon: s.custom_icon || '',
      };
      if (s.variant) out.variant = s.variant;
      if (s.duration_ms != null) out.duration_ms = s.duration_ms;
      if (s.expected_events && s.expected_events.length) out.expected_events = s.expected_events;
      if (s.resources && s.resources.length) {
        const m = {};
        s.resources.forEach(p => { if (p[0]) m[p[0]] = +p[1] || 0; });
        if (Object.keys(m).length) out.resources = m;
      }
      (s.flags || []).forEach(f => { out[f] = true; });
      return out;
    }),
  };
}
function download(filename, obj){
  const blob = new Blob([JSON.stringify(obj, null, 2)], {type: 'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click(); URL.revokeObjectURL(a.href);
}
function exportJson(){
  download((curName || 'axis_editor') + '.editor.json', payloadOf(curName || '新轴'));
}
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
  const s = el('#stat');
  s.textContent = msg;
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => render(), 4000);
}
async function saveToProject(){
  if (!SERVER) return;
  if (!steps.length) { alert('轴是空的，先从左边拖几个动作进来'); return; }
  const name = (prompt('保存到项目，叫什么名字？', curName || '新轴') || '').trim();
  if (!name) return;
  try {
    const r = await api('/api/save', payloadOf(name));
    curName = name;
    flash(`已保存「${r.name}」· 启动 ${r.opener} 步 / 循环 ${r.loop} 步`);
  } catch (e) { alert('保存失败：' + e.message); }
}
async function exportRuntime(){
  if (!steps.length) { alert('轴是空的'); return; }
  const name = (prompt('运行时剧本的名字', curName || '新轴') || '').trim();
  if (!name) return;
  curName = name;
  try {
    const r = await api('/api/runtime', payloadOf(name));
    download(name + '.json', r.runtime);
    flash(`已导出运行时剧本 · 启动 ${r.opener} 步 / 循环 ${r.loop} 步`);
  } catch (e) { alert('导出失败：' + e.message); }
}
function applyEditor(d){
  team = [null, null, null];
  Object.keys(d.team_config || {}).forEach(k => {
    const i = P.characters.findIndex(c => c.en === d.team_config[k]);
    if (i >= 0) team[+k - 1] = i;
  });
  steps = (d.steps || []).map(s => {
    let slot = team.findIndex(v => v !== null && P.characters[v].en === s.char);
    if (slot < 0) slot = 0;
    const res = [];
    Object.keys(s.resources || {}).forEach(k => res.push([k, +s.resources[k] || 0]));
    // type 只能由配表派生（编辑器里手改不了），旧轴存的可能是当年判错的类型
    // （珂莱塔末路见行曾按 skill 存成 E）→ 打开时按当前配表重判，否则改好配表老轴照样错
    const tp = actionTypeOf(s.char, s.slot, s.action) || s.type;
    return {
      char: slot, slot: s.slot || SLOT_OF_TYPE[tp] || '',
      type: tp, action: s.action || '', label: s.label || s.action,
      motion: s.motion || 0,
      icon: iconOf(s.char, s.action || s.label, s.type),
      bound: s.bound !== false,
      variant: s.variant || '',
      custom_icon: s.custom_icon || '',
      duration_ms: s.duration_ms,
      expected_events: s.expected_events || [],
      flags: FLAGS.filter(f => s[f]),
      resources: res,
    };
  });
  const sb = d.sandbox || {};
  CFG = {
    loop_target_ms: +sb.loop_target_ms || 25000,
    swap_cd_ms: sb.swap_cd_ms == null ? 1000 : +sb.swap_cd_ms,
    start_full_ult: sb.start_full_ult !== false,
    team: sb.team || {},
    resources: sb.resources || [],
    rules: sb.rules || [],
    buff_off: sb.buff_off || {},
    forte_off: sb.forte_off || {},
  };
  loopFrom = Math.max(0, Math.min(+d.loop_from || 0, steps.length));
  initChar = d.initial_char != null ? +d.initial_char : null;
  aliases = d.aliases || {};
  curName = d.name || '';
  sel = -1;
  renderSide(); render();
  ensureTeamLoaded(false);
}
function importJson(file){
  const fr = new FileReader();
  fr.onload = () => {
    try { applyEditor(JSON.parse(fr.result)); }
    catch (err) { alert('这个文件读不出来：' + err.message); }
  };
  fr.readAsText(file);
}
async function openProject(){
  if (!SERVER) return;
  try {
    const r = await api('/api/routines');
    const box = el('#routineList');
    el('#openHint').textContent = r.routines.length ? `${r.routines.length} 条` : '';
    box.innerHTML = r.routines.length ? r.routines.map(x =>
      `<div class="ritem" data-n="${encodeURIComponent(x.name)}">
         <div class="grow"><b>${esc(x.name)}</b><br>
           <span>${esc(x.team || '未配置队伍')} · 启动 ${x.opener} / 循环 ${x.loop} 步</span></div>
       </div>`).join('')
      : `<div class="ritem"><span>项目里还没有轴。左边选角色，拖出动作后点「保存到项目」。</span></div>`;
    box.querySelectorAll('.ritem[data-n]').forEach(node => {
      node.onclick = async () => {
        const name = decodeURIComponent(node.dataset.n);
        try {
          const d = await api('/api/routine?name=' + encodeURIComponent(name));
          applyEditor(d.editor);
          el('#maskOpen').classList.remove('on');
          flash('已打开「' + name + '」');
        } catch (e) { alert('打不开：' + e.message); }
      };
    });
    el('#maskOpen').classList.add('on');
  } catch (e) { alert('读不到项目里的轴：' + e.message); }
}

// ============================================================ 账号练度同步与定制
let ACCT_SUMMARY = P.account_summary || {characters: 0, echoes: 0, last_sync: '', nickname: '', uid: ''};
function updateAccountBtn(){
  const b = el('#btnAccount');
  if (!b) return;
  const n = ACCT_SUMMARY.characters || 0;
  b.classList.toggle('synced', n > 0);
  b.textContent = n > 0 ? `账号练度（${n}角色）` : '同步账号练度';
}
function applyAccountList(res){
  if (res.summary) ACCT_SUMMARY = res.summary;
  const byEn = {};
  (res.characters || []).forEach(x => { byEn[x.en] = x; });
  P.characters.forEach(c => {
    const u = byEn[c.en];
    if (!u) return;
    c.energy_regen = u.energy_regen;
    c.ult_cost = u.ult_cost;
    c.synced = u.synced;
    c.account = u.account;
    c.loaded = false;
  });
  updateAccountBtn();
}
function renderAccountModal(logText){
  const s = ACCT_SUMMARY || {};
  const when = s.last_sync ? s.last_sync.replace('T', ' ').slice(0, 16) : '尚未同步';
  el('#acctHint').textContent = s.characters
    ? `${s.nickname ? s.nickname + ' · ' : ''}已同步 ${s.characters} 个角色 / ${s.echoes || 0} 件声骸 · 最近同步 ${when}`
    : '本地尚未同步账号数据，可点右下角「从库街区立即同步」';
  const chars = team.filter(i => i !== null).map(i => P.characters[i]);
  const cardsHtml = chars.length
    ? `<div class="acct-grid">${chars.map(c => {
        const a = c.account;
        if (!a) {
          return `<div class="acct-card"><div class="ah">${face(c, 30)}<div><b>${esc(c.cn)}</b><br><span>未在账号库找到</span></div></div>
            <div class="ar">使用默认 100% 共鸣效率与通用声骸图标。</div></div>`;
        }
        const setsTxt = Object.entries(a.sets || {}).map(([k, v]) => `${k}×${v}`).join(' / ') || '无套装';
        const statsBits = [];
        if (a.atk != null) statsBits.push(`攻 ${Math.round(a.atk)}`);
        if (a.crit_rate != null) statsBits.push(`暴击 ${a.crit_rate}%`);
        if (a.crit_dmg != null) statsBits.push(`暴伤 ${a.crit_dmg}%`);
        return `<div class="acct-card">
          <div class="ah">${face(c, 30)}<div><b>${esc(c.cn)}</b> <span style="color:var(--gold)">Lv.${a.level} · ${a.chain}链</span><br>
            <span>共鸣效率 <b>${a.er_pct}%</b></span></div></div>
          <div class="ar">武器：<b>${esc(a.weapon || '未装备')}</b>${a.weapon ? ` R${a.weapon_refine}` : ''}</div>
          <div class="ar">主声骸：<b>${esc(a.main_echo || '未装备')}</b></div>
          <div class="ar">套装：<b>${esc(setsTxt)}</b></div>
          ${statsBits.length ? `<div class="ar">面板：${esc(statsBits.join(' · '))}</div>` : ''}
        </div>`;
      }).join('')}</div>`
    : '<p class="hint">先在左侧选择配队，即可在此查看当前队伍 3 名角色的实装面板、主声骸与套装。</p>';
  el('#acctBody').innerHTML = `
    <div class="cfg-s">
      <div class="cfg-t">当前配队账号练度（影响共鸣效率、主声骸图标与技能、套装/链 Buff 及账号账本伤害）</div>
      ${cardsHtml}
      ${logText ? `<pre class="acct-log">${esc(logText)}</pre>` : ''}
    </div>`;
}
function openAccountModal(){
  el('#maskAccount').classList.add('on');
  renderAccountModal();
  if (SERVER) {
    api('/api/account/status').then(r => {
      if (r.summary) ACCT_SUMMARY = r.summary;
      updateAccountBtn();
      renderAccountModal();
    }).catch(() => {});
  }
}

// ============================================================ 事件绑定
el('#btnAccount').onclick = openAccountModal;
el('#btnAcctClose').onclick = () => el('#maskAccount').classList.remove('on');
el('#btnAcctReload').onclick = async () => {
  if (!SERVER) return;
  const btn = el('#btnAcctReload'); btn.disabled = true; btn.textContent = '读取中…';
  try {
    const r = await api('/api/account/reload', {});
    applyAccountList(r);
    await ensureTeamLoaded(true);
    renderAccountModal('已重新读取本地 data/user.db，当前队伍充能、主声骸与 Buff 已更新。');
    flash('已刷新账号练度数据');
  } catch (e) { alert('读取失败：' + e.message); }
  finally { btn.disabled = false; btn.textContent = '重新读取本地库'; }
};
el('#btnAcctApplyEr').onclick = () => {
  team.filter(i => i !== null).forEach(i => {
    const c = P.characters[i];
    CFG.team[c.en] = {er: c.energy_regen == null ? 1 : c.energy_regen, ult_cost: c.ult_cost || 125};
  });
  render(); renderAccountModal('已将本轴队伍共鸣效率更新为账号最新同步值。');
  flash('已套用同步充能到本轴');
};
el('#btnAcctSync').onclick = async () => {
  if (!SERVER) return;
  const btn = el('#btnAcctSync'); btn.disabled = true; btn.textContent = '同步中（约 5~15 秒）…';
  renderAccountModal('正在连接库街区拉取最新角色练度、武器与声骸，请稍候…');
  try {
    const r = await api('/api/account/sync', {});
    applyAccountList(r);
    // 同步成功后顺便刷新本轴充能
    team.filter(i => i !== null).forEach(i => {
      const c = P.characters[i];
      if (c.synced) CFG.team[c.en] = {er: c.energy_regen, ult_cost: c.ult_cost || 125};
    });
    await ensureTeamLoaded(true);
    renderAccountModal(r.log || '同步完成！');
    flash(`同步完成：${(r.summary && r.summary.characters) || 0} 个角色已更新`);
  } catch (e) {
    renderAccountModal('同步未完成：' + e.message);
  } finally {
    btn.disabled = false; btn.textContent = '从库街区立即同步';
  }
};
el('#btnPick').onclick = openPicker;
el('#btnClose').onclick = () => el('#mask').classList.remove('on');
el('#btnDone').onclick = () => { el('#mask').classList.remove('on'); renderSide(); render(); };
el('#q').oninput = e => drawGrid(e.target.value);
el('#btnExport').onclick = exportJson;
el('#sideQ').addEventListener('input', e => {
  sideQuery = e.target.value;
  renderSide();
});
el('#btnSave').onclick = saveToProject;
el('#btnRuntime').onclick = exportRuntime;
el('#btnOpen').onclick = openProject;
el('#btnOpenClose').onclick = () => el('#maskOpen').classList.remove('on');
el('#btnCfg').onclick = openCfg;
el('#btnAdmin').onclick = () => {
  if (!SERVER) { alert('校正台要用本地服务打开（从主程序的「编辑轴」进入）。'); return; }
  window.open('/admin', '_blank');
};
el('#btnCfgClose').onclick = () => el('#maskCfg').classList.remove('on');
el('#btnCfgDone').onclick = () => { el('#maskCfg').classList.remove('on'); render(); };
el('#btnClear').onclick = () => {
  if (!steps.length || confirm('清空这条轴？')) {
    steps = []; loopFrom = 0; aliases = {}; sel = -1; render();
  }
};
el('#btnImport').onclick = () => el('#fileIn').click();
el('#fileIn').onchange = e => { if (e.target.files[0]) importJson(e.target.files[0]); e.target.value = ''; };
el('#cutIn').addEventListener('input', e => {
  const v = parseInt(e.target.value, 10);
  loopFrom = Number.isFinite(v) ? Math.max(0, Math.min(v, steps.length)) : 0;
  render();
});
el('#loopTarget').addEventListener('change', e => {
  const v = parseFloat(e.target.value);
  CFG.loop_target_ms = Number.isFinite(v) && v > 0 ? v * 1000 : 25000;
  render();
});
el('#swapCd').addEventListener('change', e => {
  const v = parseInt(e.target.value, 10);
  CFG.swap_cd_ms = Number.isFinite(v) ? Math.max(0, v) : 1000;
  render();
});
// 缩放：0.1× ~ 2× 连续可调。拖的时候以「视口中心那一刻」为锚重新定位，
// 否则每改一次 zoom 内容宽度就变，视野会被拽回轴头
function setZoomMult(m){
  m = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(m / ZOOM_STEP) * ZOOM_STEP));
  m = Math.round(m * 100) / 100;
  const sc = el('#tlScroll');
  const centerMs = sc ? Math.max(0, (sc.scrollLeft + sc.clientWidth / 2 - LAB) / zoom * 1000) : 0;
  zoomMult = m;
  zoom = ZOOM_BASE * m;
  el('#zoomRange').value = m.toFixed(2);
  el('#zoomVal').textContent = m.toFixed(2) + '×';
  render();
  if (sc) sc.scrollLeft = Math.max(0, LAB + px(centerMs) - sc.clientWidth / 2);
}
el('#zoomRange').addEventListener('input', e => setZoomMult(+e.target.value));
el('#zoomRange').addEventListener('wheel', e => {   // 悬停滑杆滚轮也能微调
  e.preventDefault();
  setZoomMult(zoomMult + (e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP));
}, { passive: false });
el('#zoomVal').onclick = () => setZoomMult(1);      // 点倍数复位
// 悬停任意时间点看快照 + 竖线
el('#canvas').addEventListener('mousemove', e => {
  if (!steps.length) return;
  const rect = el('#canvas').getBoundingClientRect();
  const x = e.clientX - rect.left - LAB;
  if (x < 0) return;
  const t = x / zoom * 1000;
  el('#ph').style.display = 'block';
  el('#ph').style.left = (LAB + x) + 'px';
  el('#snap').innerHTML = snapHTML(t, stateAt(t));
});
el('#canvas').addEventListener('mouseleave', () => {
  el('#ph').style.display = 'none';
  el('#snap').innerHTML = '';
});
document.addEventListener('keydown', e => {
  if ((e.key === 'Delete' || e.key === 'Backspace') && sel >= 0
      && !/input|textarea/i.test(document.activeElement.tagName)) {
    removeStep(sel);
    e.preventDefault();
    return;
  }
  if (e.key !== 'Escape') return;
  el('#mask').classList.remove('on');
  el('#maskOpen').classList.remove('on');
  el('#maskCfg').classList.remove('on');
  el('#maskAccount').classList.remove('on');
  el('#menu').classList.remove('on');
  const a = el('#maskAct');
  if (a) a.remove();
  const l = el('#maskLedger');
  if (l) l.remove();
});
async function openLedger(useAccount){
  if (!SERVER) return;
  if (!steps.length) { alert('轴是空的，先拖几个动作进来'); return; }
  const hasSynced = team.some(i => i !== null && P.characters[i] && P.characters[i].synced);
  const acctMode = useAccount === undefined ? hasSynced : !!useAccount;
  try {
    const reqBody = payloadOf(curName || '当前轴');
    reqBody.use_account = acctMode;
    const r = await api('/api/ledger', reqBody);
    const old = el('#maskLedger'); if (old) old.remove();
    const sum = r.summary || {};
    const tot = sum.total_damage || 0;
    const byChar = Object.entries(sum.by_char || {}).sort((a, b) => b[1].damage - a[1].damage);
    const mask = document.createElement('div');
    mask.className = 'mask';
    mask.id = 'maskLedger';
    mask.innerHTML = `<div class="modal wide">
      <div class="modal-h"><b>伤害账本</b>
        <span class="ld-tabs">
          <button class="ld-tab${acctMode ? ' on' : ''}" data-m="acct" title="按你同步的共鸣链、武器与声骸套装计算">我的实装练度</button>
          <button class="ld-tab${!acctMode ? ' on' : ''}" data-m="bare" title="全员裸装对比动作选择与倍率">裸装对比</button>
        </span>
        <span class="hint">总伤 ${Math.round(tot).toLocaleString()} · 未绑定/待核 ${r.unmapped || 0} 步</span>
        <button class="x" data-x="1">✕</button></div>
      <div class="cfg" style="padding:14px 18px">
        <div class="crow"><b>按角色贡献</b>
          <span class="hint" style="margin:0">${acctMode ? '已套用账号同步的共鸣链、武器与声骸套装（不含队友延奏）' : '不含装备、声骸与队友延奏，仅对比动作选择与倍率'}</span></div>
        ${byChar.map(([ch, c]) => {
          const pct = tot > 0 ? (c.damage / tot * 100).toFixed(1) : '0.0';
          return `<div class="crow"><b>${esc(ch)}</b>
            <span>${c.steps} 步 · 倍率 ${Math.round(c.motion)}% · 伤害 <b>${Math.round(c.damage).toLocaleString()}</b>（${pct}%）</span></div>`;
        }).join('')}
      </div>
      <div class="modal-f"><button class="primary" data-x="1">关闭</button></div>
    </div>`;
    document.body.appendChild(mask);
    requestAnimationFrame(() => mask.classList.add('on'));
    mask.querySelectorAll('[data-x]').forEach(b => b.onclick = () => mask.remove());
    mask.querySelectorAll('.ld-tab').forEach(b => {
      b.onclick = () => openLedger(b.dataset.m === 'acct');
    });
    mask.onclick = e => { if (e.target === mask) mask.remove(); };
  } catch (e) { alert('计算账本失败：' + e.message); }
}
el('#btnLedger').onclick = () => openLedger();
// 直接双击 HTML 打开（file://）时没有后端，「保存到项目」「导出运行时剧本」「伤害账本」「同步账号练度」
// 都做不了 —— 禁用并说清原因，比点了没反应好。
if (!SERVER) {
  ['#btnSave', '#btnRuntime', '#btnOpen', '#btnLedger', '#btnAccount'].forEach(s => {
    const b = el(s); if (!b) return; b.disabled = true;
    b.title = '这个页面是直接打开的文件，连不上项目。请从主程序的「编辑轴」进入。';
  });
}
updateAccountBtn();
bindDrop(); renderSide(); render();
const openName = new URLSearchParams(location.search).get('open');
if (SERVER && openName) {
  api('/api/routine?name=' + encodeURIComponent(openName))
    .then(d => { applyEditor(d.editor); flash('已打开「' + openName + '」'); })
    .catch(e => alert('打不开「' + openName + '」：' + e.message));
}
