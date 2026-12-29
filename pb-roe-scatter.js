/* PB-ROE valuation percentile scatter for all SW2021 level-1 industries. */
(() => {
  const el = id => document.getElementById(id);
  const canvas = el('pbRoeChart');
  if (!canvas) return;
  const tip = el('pbRoeTooltip');
  const empty = el('pbRoeEmpty');
  const state = { rows: [], meta: null, chart: null, hover: -1 };

  const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
  const num = value => {
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  };
  const fmt = (value, digits = 2) => {
    const n = num(value);
    return n === null ? '—' : n.toFixed(digits);
  };
  const rgb = value => {
    const m = /^#([0-9a-f]{6})$/i.exec(String(value).trim());
    if (!m) return null;
    const n = parseInt(m[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };
  const mix = (a, b, t) => {
    const x = rgb(a), y = rgb(b);
    if (!x || !y) return a;
    const k = Math.max(0, Math.min(1, t));
    return `rgb(${Math.round(x[0] + (y[0] - x[0]) * k)},${Math.round(x[1] + (y[1] - x[1]) * k)},${Math.round(x[2] + (y[2] - x[2]) * k)})`;
  };
  const percentileColor = p => {
    const low = css('--accent', '#46d6b2');
    const mid = css('--amber', '#f5bd5c');
    const high = css('--red', '#ff6b78');
    const v = Math.max(0, Math.min(100, num(p) ?? 0));
    return v <= 50 ? mix(low, mid, v / 50) : mix(mid, high, (v - 50) / 50);
  };
  const median = values => {
    const sorted = [...values].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  };

  function niceStep(range, count) {
    const raw = range / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
    const norm = raw / mag;
    const step = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10;
    return step * mag;
  }

  function draw() {
    const wrap = canvas.parentElement;
    const width = wrap.clientWidth || 900;
    const height = wrap.clientHeight || 390;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const rows = state.rows;
    empty.hidden = rows.length > 0;
    if (!rows.length) { state.chart = null; return; }

    const palette = {
      text: css('--chart-text', '#e9f0f7'),
      axis: css('--chart-axis', '#8ea3b7'),
      dim: css('--chart-axis-dim', '#71849a'),
      grid: css('--chart-grid', '#20354e'),
      zero: css('--chart-zero', 'rgba(233,240,247,.38)'),
      tooltip: css('--tooltip-bg', '#0d1a2b')
    };
    const pad = { l: width < 620 ? 48 : 62, r: width < 620 ? 18 : 28, t: 24, b: 46 };
    const pw = Math.max(120, width - pad.l - pad.r);
    const ph = Math.max(120, height - pad.t - pad.b);
    const roes = rows.map(r => r.roe);
    const pbs = rows.map(r => r.pb);
    const xMinRaw = Math.min(0, ...roes);
    const xMaxRaw = Math.max(...roes);
    const xStep = niceStep(Math.max(1, xMaxRaw - xMinRaw), 8);
    const xMin = Math.floor((xMinRaw - 0.3) / xStep) * xStep;
    const xMax = Math.ceil((xMaxRaw + 0.3) / xStep) * xStep;
    const yStep = niceStep(Math.max(0.5, Math.max(...pbs) - Math.min(0, ...pbs)), 5);
    const yMin = Math.max(0, Math.floor(Math.min(0, ...pbs) / yStep) * yStep);
    const yMax = Math.ceil((Math.max(...pbs) + 0.1) / yStep) * yStep;
    const x = v => pad.l + (v - xMin) / (xMax - xMin) * pw;
    const y = v => pad.t + (1 - (v - yMin) / (yMax - yMin)) * ph;
    const radius = r => 5 + 4.5 * (Math.max(0, Math.min(100, num(r.roePercentile) ?? 50)) / 100);

    ctx.font = '10px "Segoe UI","Microsoft YaHei",sans-serif';
    ctx.textBaseline = 'middle';

    // Grid + ticks
    for (let v = Math.ceil(xMin / xStep) * xStep; v <= xMax; v += xStep) {
      const px = x(v);
      ctx.strokeStyle = palette.grid;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(px, pad.t); ctx.lineTo(px, pad.t + ph); ctx.stroke();
      ctx.fillStyle = palette.axis;
      ctx.textAlign = 'center';
      ctx.fillText(fmt(v, xStep < 1 ? 1 : 0), px, pad.t + ph + 14);
    }
    for (let v = Math.ceil(yMin / yStep) * yStep; v <= yMax; v += yStep) {
      const py = y(v);
      ctx.strokeStyle = palette.grid;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(pad.l, py); ctx.lineTo(pad.l + pw, py); ctx.stroke();
      ctx.fillStyle = palette.axis;
      ctx.textAlign = 'right';
      ctx.fillText(fmt(v, yStep < 1 ? 1 : 0), pad.l - 8, py);
    }

    // Axis titles
    ctx.fillStyle = palette.axis;
    ctx.textAlign = 'center';
    ctx.fillText('ROE（%，账面净资产加权 TTM）', pad.l + pw / 2, height - 10);
    ctx.save();
    ctx.translate(14, pad.t + ph / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText('PB（倍，总市值 / 总账面净资产）', 0, 0);
    ctx.restore();

    // Reference lines: ROE zero + medians
    const roeMed = median(roes), pbMed = median(pbs);
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1;
    if (xMin < 0 && xMax > 0) {
      ctx.strokeStyle = palette.zero;
      ctx.beginPath(); ctx.moveTo(x(0), pad.t); ctx.lineTo(x(0), pad.t + ph); ctx.stroke();
    }
    ctx.strokeStyle = palette.grid;
    ctx.beginPath(); ctx.moveTo(x(roeMed), pad.t); ctx.lineTo(x(roeMed), pad.t + ph); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(pad.l, y(pbMed)); ctx.lineTo(pad.l + pw, y(pbMed)); ctx.stroke();
    ctx.restore();
    ctx.fillStyle = palette.dim;
    ctx.textAlign = 'left';
    ctx.fillText(`中位 ROE ${fmt(roeMed, 1)}%`, x(roeMed) + 5, pad.t + 10);
    ctx.textAlign = 'right';
    ctx.fillText(`中位 PB ${fmt(pbMed, 2)}`, pad.l + pw - 5, y(pbMed) - 9);

    // Place dots and labels with simple collision avoidance
    const points = rows.map(r => ({
      row: r,
      px: x(r.roe), py: y(r.pb),
      rad: radius(r),
      color: percentileColor(r.pbPercentile)
    }));
    const placed = points.map(p => ({ x: p.px, y: p.py, w: p.rad * 1.2, h: p.rad * 1.2 }));
    const overlaps = (box, padBox = 0) => placed.some(other =>
      Math.abs(box.x - other.x) < (box.w + other.w) / 2 + padBox &&
      Math.abs(box.y - other.y) < (box.h + other.h) / 2 + padBox);
    const offsets = [
      [10, 0, 'left'], [-10, 0, 'right'], [0, -12, 'center'], [0, 12, 'center'],
      [10, -11, 'left'], [10, 11, 'left'], [-10, -11, 'right'], [-10, 11, 'right'],
      [14, -16, 'left'], [14, 16, 'left'], [-14, -16, 'right'], [-14, 16, 'right']
    ];
    const labels = [];
    for (const p of points) {
      const text = p.row.name;
      const tw = ctx.measureText(text).width;
      let chosen = null;
      for (const [dx, dy, align] of offsets) {
        const cx = p.px + dx + (align === 'left' ? tw / 2 : align === 'right' ? -tw / 2 : 0);
        const cy = p.py + dy;
        const box = { x: cx, y: cy, w: tw + 4, h: 12 };
        if (box.x - box.w / 2 < pad.l || box.x + box.w / 2 > pad.l + pw ||
            box.y - box.h / 2 < pad.t || box.y + box.h / 2 > pad.t + ph ||
            overlaps(box, 2)) continue;
        chosen = { cx, cy, align, box };
        break;
      }
      if (chosen) { labels.push({ text, ...chosen }); placed.push(chosen.box); }
    }

    for (const p of points) {
      const active = points.indexOf(p) === state.hover;
      ctx.beginPath();
      ctx.arc(p.px, p.py, p.rad + (active ? 3 : 0), 0, Math.PI * 2);
      ctx.fillStyle = p.color;
      ctx.globalAlpha = active ? 1 : 0.88;
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.lineWidth = active ? 2 : 1;
      ctx.strokeStyle = active ? palette.text : palette.tooltip;
      ctx.stroke();
    }
    ctx.font = '10px "Segoe UI","Microsoft YaHei",sans-serif';
    ctx.fillStyle = palette.text;
    for (const l of labels) {
      ctx.textAlign = l.align;
      ctx.lineWidth = 3;
      ctx.strokeStyle = palette.tooltip;
      ctx.strokeText(l.text, l.cx, l.cy);
      ctx.fillText(l.text, l.cx, l.cy);
    }
    state.chart = { pad, pw, ph, points };
  }

  function showTooltip(index, event) {
    const chart = state.chart;
    if (!chart || index < 0) { tip.hidden = true; state.hover = -1; draw(); return; }
    if (state.hover !== index) { state.hover = index; draw(); }
    const p = chart.points[index].row;
    tip.innerHTML = `<strong>${String(p.name)} <em>${String(p.code || '')}</em></strong>` +
      `<span>ROE（TTM）：${fmt(p.roe, 2)}% · 分位 ${fmt(p.roePercentile, 1)}%</span>` +
      `<span>PB：${fmt(p.pb, 2)} 倍 · 分位 ${fmt(p.pbPercentile, 1)}%</span>` +
      `<span>估值日期：${String(p.valuationAsOf || state.meta?.asOf || '—')} · 样本 ${p.valuationSamples ?? '—'} 期</span>`;
    tip.hidden = false;
    const box = canvas.parentElement.getBoundingClientRect();
    const left = Math.min(box.width - tip.offsetWidth - 8, Math.max(8, event.clientX - box.left + 14));
    const top = Math.min(box.height - tip.offsetHeight - 8, Math.max(8, event.clientY - box.top - 10));
    tip.style.left = left + 'px';
    tip.style.top = top + 'px';
  }

  canvas.addEventListener('mousemove', event => {
    if (!state.chart) return;
    const box = canvas.getBoundingClientRect();
    const mx = event.clientX - box.left, my = event.clientY - box.top;
    let best = -1, bestDist = 20 * 20;
    state.chart.points.forEach((p, i) => {
      const d = (p.px - mx) ** 2 + (p.py - my) ** 2;
      if (d < bestDist) { bestDist = d; best = i; }
    });
    showTooltip(best, event);
  });
  canvas.addEventListener('mouseleave', () => showTooltip(-1));

  async function load() {
    try {
      const response = await fetch('/sw-industry-valuation.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('valuation cache unavailable');
      const payload = await response.json();
      if (payload.available === false) throw new Error(payload.note || 'valuation unavailable');
      const industries = (payload.industries || []).filter(r =>
        num(r.roe) !== null && num(r.pb) !== null &&
        num(r.pbPercentile) !== null && num(r.roePercentile) !== null);
      if (industries.length < 20) throw new Error('insufficient industries');
      state.rows = industries;
      state.meta = payload;
      el('pbRoeAsOf').textContent = `${payload.asOf || '—'} · ${industries.length}个申万一级行业`;
      const samples = [...new Set(industries.map(r => r.valuationSamples).filter(Boolean))].sort((a, b) => a - b);
      el('pbRoeStats').innerHTML =
        `<span>估值日期：${String(payload.asOf || '—')}</span>` +
        `<span>PB分位中位数：${fmt(median(industries.map(r => r.pbPercentile)), 1)}%</span>` +
        `<span>ROE分位中位数：${fmt(median(industries.map(r => r.roePercentile)), 1)}%</span>` +
        `<span>月度历史样本：${samples.join(' / ')} 期</span>`;
      empty.hidden = true;
    } catch (error) {
      state.rows = [];
      state.meta = null;
      el('pbRoeAsOf').textContent = '暂无快照';
      el('pbRoeStats').textContent = '';
      empty.textContent = '暂无可用的申万一级行业估值分位数据';
      empty.hidden = false;
    }
    draw();
  }

  window.addEventListener('resize', draw);
  document.addEventListener('themechange', draw);
  el('refreshButton')?.addEventListener('click', load);
  load();
})();
