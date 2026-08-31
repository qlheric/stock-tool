// 批次3 内联清理（增强版）：部分映射——能提取的转工具类，无法映射的属性保留内联
import fs from 'fs';
import path from 'path';

const ROOT = 'G:/workagent1/stock-tool/frontend/src';
const DRY = process.argv.includes('--dry');

function mapProp(key, raw) {
  const V = raw.trim().replace(/^['"]|['"]$/g, '');
  switch (key) {
    case 'fontSize': return { 10: 'text-xs', 11: 'text-sm', 12: 'text-base', 13: 'text-md', 14: 'text-lg', 16: 'text-xl' }[V] || null;
    case 'marginTop': return { 0: 'mt-0', 4: 'mt-1', 6: 'mt-2', 8: 'mt-2', 10: 'mt-3', 12: 'mt-3', 16: 'mt-4' }[V] || null;
    case 'marginBottom': return { 0: 'mb-0', 6: 'mb-2', 8: 'mb-2', 10: 'mb-2', 12: 'mb-3', 14: 'mb-3', 16: 'mb-4' }[V] || null;
    case 'margin': return V === '0' ? 'm-0' : null;
    case 'marginLeft': return { 8: 'ml-2', auto: 'ml-auto' }[V] || null;
    // padding：含空格走特征类 pad-X-Y，单值走 token p-N
    case 'padding': return /\s/.test(V) ? 'pad-' + V.replace(/px/g, '').replace(/\s+/g, '-') : ({ 8: 'p-2', 10: 'p-3', 12: 'p-3', 16: 'p-4' }[V] || null);
    case 'paddingTop': return { 12: 'pt-3', 120: 'pt-120' }[V] || null;
    case 'maxWidth': return { 420: 'maxw-420' }[V] || null;
    case 'minWidth': return V === '0' ? 'minw-0' : null;
    case 'width': return V === '100%' ? 'w-full' : null;
    case 'letterSpacing': return V === '0' ? '__DROP__' : null;
    case 'gap': return { 8: 'gap-2' }[V] || null;
    case 'display': return V === 'flex' ? 'flex' : V === 'block' ? 'block' : null;
    case 'whiteSpace': return { normal: 'ws-normal', nowrap: 'ws-nowrap' }[V] || null;
    case 'alignItems': return { start: 'items-start', center: 'items-center' }[V] || null;
    case 'justifyContent': return { 'space-between': 'justify-between' }[V] || null;
    // 表格列宽：动态类名 gcol-XXX
    case 'gridTemplateColumns': return 'gcol-' + V.replace(/px/g, '').replace(/\s+/g, '-');
    case 'cursor': return V === 'pointer' ? 'clickable' : V === 'default' ? '__DROP__' : null;
    case 'fontWeight': return { 400: 'fw-400', 600: 'fw-600', 700: 'fw-700' }[V] || null;
    case 'flexWrap': return V === 'wrap' ? 'flex-wrap' : null;
    case 'textAlign': return V === 'center' ? 'text-center' : null;
    default: return null;
  }
}

// 处理 style 内部：返回 { classes, leftover, changed }
function processInner(inner) {
  const parts = inner.split(',').map((s) => s.trim()).filter(Boolean);
  const classes = [];
  const leftover = [];
  let changed = false;
  for (const p of parts) {
    const m = p.match(/^([a-zA-Z]+):\s*(.+)$/);
    if (!m) { leftover.push(p); continue; }
    const res = mapProp(m[1], m[2]);
    if (res === '__DROP__') { changed = true; continue; } // 默认值属性直接删
    if (res) { classes.push(res); changed = true; }
    else leftover.push(p);
  }
  return { classes, leftover, changed };
}

const names = process.argv.filter((a) => a !== '--dry' && !a.includes('\\') && !a.includes('/'));
const targets = names.map((a) => {
  const base = a.endsWith('.tsx') ? a : a + '.tsx';
  return base === 'App.tsx' ? `${ROOT}/${base}` : `${ROOT}/components/${base}`;
});

if (targets.length === 0) {
  console.log('用法: node _design_batch2_clean.mjs [--dry] MarketStructPage RiskPage ...');
  process.exit(0);
}

let total = 0;
const report = [];
for (const fp of targets) {
  if (!fs.existsSync(fp)) { console.log('跳过(不存在):', fp); continue; }
  let s = fs.readFileSync(fp, 'utf8');
  const before = s;
  let cnt = 0;

  // 模式1：静态 className="X" [key等中间属性] style={{...}}
  s = s.replace(/className="([^"]*)"([^>]*?)\s+style=\{\{([^}]*)\}\}/g, (m, clsName, mid, inner) => {
    const { classes, leftover, changed } = processInner(inner);
    if (!changed) return m;
    cnt++;
    const cls = [clsName, ...classes].filter(Boolean).join(' ');
    return leftover.length ? `className="${cls}"${mid} style={{ ${leftover.join(', ')} }}` : `className="${cls}"${mid}`;
  });

  // 模式2：无 className 的 <tag style={{...}}
  s = s.replace(/(<[a-zA-Z][^>]*?)\s+style=\{\{([^}]*)\}\}([^>]*>)/g, (m, pre, inner, post) => {
    if (pre.includes('className=')) return m;
    const { classes, leftover, changed } = processInner(inner);
    if (!changed) return m;
    cnt++;
    if (classes.length === 0) {
      // 仅删除默认值属性、无新类：不加 className，保留剩余 style
      return leftover.length ? `${pre} style={{ ${leftover.join(', ')} }}${post}` : `${pre}${post}`;
    }
    return leftover.length
      ? `${pre} className="${classes.join(' ')}" style={{ ${leftover.join(', ')} }}${post}`
      : `${pre} className="${classes.join(' ')}"${post}`;
  });

  // 模式3：动态 className={`...`} 模板字符串 + style={{...}}（把工具类加进模板末尾）
  s = s.replace(/className=\{`([^`]*)`\}([^>]*?)\s+style=\{\{([^}]*)\}\}/g, (m, tmpl, mid, inner) => {
    const { classes, leftover, changed } = processInner(inner);
    if (!changed) return m;
    cnt++;
    if (classes.length === 0) {
      return leftover.length
        ? `className={\`${tmpl}\`}${mid} style={{ ${leftover.join(', ')} }}`
        : `className={\`${tmpl}\`}${mid}`;
    }
    const sep = tmpl.length && !tmpl.endsWith(' ') ? ' ' : '';
    const newTmpl = tmpl + sep + classes.join(' ');
    return leftover.length
      ? `className={\`${newTmpl}\`}${mid} style={{ ${leftover.join(', ')} }}`
      : `className={\`${newTmpl}\`}${mid}`;
  });

  if (s !== before) {
    total += cnt;
    report.push(`${path.basename(fp)}: ${cnt} 处`);
    if (!DRY) fs.writeFileSync(fp, s, 'utf8');
  }
}

console.log(DRY ? '=== DRY RUN（未写文件） ===' : '=== 已写入 ===');
report.forEach((r) => console.log(r));
console.log(`合计清理: ${total} 处`);
