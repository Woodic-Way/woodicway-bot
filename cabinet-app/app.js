(() => {
  const SHEET_AREA_M2 = (1.83 * 3.66) * 0.85; // Effective area after ~15% kerf/waste
  const STORAGE_KEY = 'woodicway_cabinet_project_v1';

  const PRESETS = {
    base:   { label: 'زمینی',     name: 'یونیت زمینی', w: 600, h: 720,  d: 550, doors: 2, shelves: 1, drawers: 0 },
    wall:   { label: 'دیواری',    name: 'یونیت دیواری', w: 800, h: 700,  d: 300, doors: 2, shelves: 1, drawers: 0 },
    tall:   { label: 'قدی / کمد', name: 'کمد قدی',     w: 600, h: 2100, d: 580, doors: 2, shelves: 4, drawers: 0 },
    drawer: { label: 'یونیت کشو', name: 'یونیت کشو',   w: 600, h: 720,  d: 550, doors: 0, shelves: 0, drawers: 3 }
  };

  let state = {
    unit: 'cm', // 'cm' or 'mm'
    type: 'base',
    project: loadProject()
  };

  const els = {
    unitCm: document.getElementById('unitCm'),
    unitMm: document.getElementById('unitMm'),
    unitLabels: document.querySelectorAll('.unit-label'),
    typeBtns: document.querySelectorAll('.type-btn'),
    previewTypeLabel: document.getElementById('previewTypeLabel'),
    previewMeta: document.getElementById('previewMeta'),
    cabinetSvg: document.getElementById('cabinetSvg'),
    inpName: document.getElementById('inpName'),
    inpWidth: document.getElementById('inpWidth'),
    inpHeight: document.getElementById('inpHeight'),
    inpDepth: document.getElementById('inpDepth'),
    inpThickness: document.getElementById('inpThickness'),
    inpBand: document.getElementById('inpBand'),
    inpDoors: document.getElementById('inpDoors'),
    inpShelves: document.getElementById('inpShelves'),
    inpDrawers: document.getElementById('inpDrawers'),
    inpGap: document.getElementById('inpGap'),
    inpBack: document.getElementById('inpBack'),
    doorsField: document.getElementById('doorsField'),
    shelvesField: document.getElementById('shelvesField'),
    drawersField: document.getElementById('drawersField'),
    btnCalc: document.getElementById('btnCalc'),
    btnAddProject: document.getElementById('btnAddProject'),
    btnAddFromCut: document.getElementById('btnAddFromCut'),
    btnCopyCut: document.getElementById('btnCopyCut'),
    btnCopyProject: document.getElementById('btnCopyProject'),
    btnClearProject: document.getElementById('btnClearProject'),
    cutListContainer: document.getElementById('cutListContainer'),
    cutListUnitBadge: document.getElementById('cutListUnitBadge'),
    statParts: document.getElementById('statParts'),
    statArea: document.getElementById('statArea'),
    statSheets: document.getElementById('statSheets'),
    statBand: document.getElementById('statBand'),
    projUnits: document.getElementById('projUnits'),
    projArea: document.getElementById('projArea'),
    projSheets: document.getElementById('projSheets'),
    projBand: document.getElementById('projBand'),
    projectList: document.getElementById('projectList'),
    navItems: document.querySelectorAll('.nav-item'),
    views: document.querySelectorAll('.view'),
    toast: document.getElementById('toast')
  };

  function loadProject() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    } catch {
      return [];
    }
  }

  function saveProject() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state.project));
  }

  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.add('show');
    setTimeout(() => els.toast.classList.remove('show'), 2200);
  }

  function toMm(val) {
    const n = parseFloat(val) || 0;
    return state.unit === 'cm' ? n * 10 : n;
  }

  function fromMm(mm) {
    if (state.unit === 'cm') {
      return Number((mm / 10).toFixed(1));
    }
    return Math.round(mm);
  }

  function fmt(mm) {
    return `${fromMm(mm)}`;
  }

  function getConfig() {
    return {
      name: (els.inpName.value || PRESETS[state.type].name).trim(),
      type: state.type,
      W: Math.max(150, toMm(els.inpWidth.value)),
      H: Math.max(150, toMm(els.inpHeight.value)),
      D: Math.max(150, toMm(els.inpDepth.value)),
      T: parseFloat(els.inpThickness.value) || 16,
      band: Math.max(0, parseFloat(els.inpBand.value) || 1),
      doors: state.type === 'drawer' ? 0 : (parseInt(els.inpDoors.value, 10) || 0),
      shelves: state.type === 'drawer' ? 0 : Math.max(0, parseInt(els.inpShelves.value, 10) || 0),
      drawers: state.type === 'drawer' ? Math.max(1, parseInt(els.inpDrawers.value, 10) || 3) : 0,
      gap: Math.max(0, parseFloat(els.inpGap.value) || 0),
      back: parseInt(els.inpBack.value, 10) || 0
    };
  }

  function calculateParts(cfg) {
    const { type, W, H, D, T, doors, shelves, drawers, gap, back, band } = cfg;
    const innerW = Math.max(0, W - 2 * T);
    const parts = [];

    // Sides (بدنه چپ و راست)
    // در کابینت زمینی/کشو، کف کامل زیر بدنه است و بدنه‌ها روی آن می‌نشینند → ارتفاع = H − T
    const sideH = (type === 'base' || type === 'drawer') ? Math.max(100, H - T) : H;
    parts.push({
      name: 'بدنه چپ و راست',
      note: 'نوار PVC: ۱ طول + ۲ عرض (جلو و پایین/بالا)',
      edge: 'PVC جلو',
      len: sideH,
      wid: D,
      qty: 2,
      mat: `MDF ${T}mm`,
      bandMm: sideH + 2 * D
    });

    if (type === 'base' || type === 'drawer') {
      // Bottom panel (کف کامل زیر بدنه)
      parts.push({
        name: 'کف یونیت',
        note: 'کف کامل روی کف؛ بدنه‌ها روی آن می‌نشینند؛ عمق = عمق کابینت − ۱ سانت',
        edge: 'PVC ۱ طول',
        len: W,
        wid: D - 10,
        qty: 1,
        mat: `MDF ${T}mm`,
        bandMm: W
      });
      // Top stretchers (کلاف بالا)
      parts.push({
        name: 'کلاف بالا (قید)',
        note: '۲ عدد جلو و عقب برای پیچ صفحه',
        edge: 'PVC ۱ طول',
        len: innerW,
        wid: 100,
        qty: 2,
        mat: `MDF ${T}mm`,
        bandMm: innerW
      });
    } else {
      // Wall / Tall: Full bottom and top
      parts.push({
        name: 'کف و سقف یونیت',
        note: type === 'wall' ? 'بین دو بدنه؛ عمق = عمق کابینت − ۲ سانت' : 'بین دو بدنه',
        edge: 'PVC ۱ طول',
        len: innerW,
        wid: type === 'wall' ? D - 20 : D,
        qty: 2,
        mat: `MDF ${T}mm`,
        bandMm: innerW
      });
    }

    // فیتینگ نصب دیواری (فقط کابینت هوایی): ۲ قطعه به طول عرض داخلی و عرض ۸ سانت
    if (type === 'wall') {
      parts.push({
        name: 'فیتینگ (نصب به دیوار)',
        note: 'ابعاد ' + fmt(innerW) + ' × ۸ سانت، ۲ عدد',
        edge: 'بدون نوار',
        len: innerW,
        wid: 80,
        qty: 2,
        mat: `MDF ${T}mm`,
        bandMm: 0
      });
    }

    // Shelves
    if (shelves > 0) {
      parts.push({
        name: 'طبقه داخلی',
        note: 'با ۲ سانت عقب‌نشینی از جلو',
        edge: 'PVC ۱ طول',
        len: innerW,
        wid: Math.max(80, D - 20),
        qty: shelves,
        mat: `MDF ${T}mm`,
        bandMm: innerW
      });
    }

    // Doors
    if (doors > 0) {
      // نوار PVC روی هر لبه، ابعاد برش را به اندازه ضخامت نوار کمتر می‌کند
      const doorH = Math.max(100, H - 2 * (gap + band));
      const doorW = doors === 1
        ? Math.max(100, W - 2 * (gap + band))
        : Math.max(100, (W - 3 * gap - 4 * band) / 2);
      parts.push({
        name: doors === 1 ? 'درب کابینت' : 'درب کابینت (جفت)',
        note: `نوار PVC دور تا دور (۴ طرف) • ابعاد نهایی پس از نوار: ${fmt(doorH + 2 * band)} × ${fmt(doorW + 2 * band)}`,
        edge: 'PVC ۴ طرف',
        len: doorH,
        wid: doorW,
        qty: doors,
        mat: `MDF ${T}mm`,
        bandMm: 2 * (doorH + doorW)
      });
    }

    // Drawers
    if (type === 'drawer' && drawers > 0) {
      const frontH = Math.max(80, (H - (drawers + 1) * gap) / drawers - 2 * band);
      const frontW = Math.max(100, W - 2 * (gap + band));
      parts.push({
        name: 'نمای کشو',
        note: `نوار PVC دور تا دور (۴ طرف) • ابعاد نهایی پس از نوار: ${fmt(frontH + 2 * band)} × ${fmt(frontW + 2 * band)}`,
        edge: 'PVC ۴ طرف',
        len: frontH,
        wid: frontW,
        qty: drawers,
        mat: `MDF ${T}mm`,
        bandMm: 2 * (frontH + frontW)
      });

      const boxSideH = Math.max(60, Math.min(frontH - 45, 160));
      const boxD = Math.max(250, Math.floor((D - 50) / 50) * 50); // Standard rail length
      const railClearance = 26; // 13mm each side for ball-bearing slides
      const boxInnerW = Math.max(100, innerW - railClearance - 2 * T);

      parts.push({
        name: 'پهلوی جعبه کشو',
        note: `مناسب ریل ساچمه‌ای ${boxD / 10} سانتی`,
        edge: 'PVC ۱ طول',
        len: boxD,
        wid: boxSideH,
        qty: drawers * 2,
        mat: `MDF ${T}mm`,
        bandMm: boxD
      });
      parts.push({
        name: 'جلو و پشت جعبه کشو',
        note: 'بین دو پهلوی کشو',
        edge: 'PVC ۱ طول',
        len: boxInnerW,
        wid: boxSideH,
        qty: drawers * 2,
        mat: `MDF ${T}mm`,
        bandMm: boxInnerW
      });
      parts.push({
        name: 'کف جعبه کشو',
        note: 'فیبر ۳ میل',
        edge: 'بدون نوار',
        len: boxInnerW + 2 * T - 2,
        wid: boxD - 2,
        qty: drawers,
        mat: 'فیبر 3mm',
        bandMm: 0
      });
    }

    // Back panel
    if (back === 3) {
      parts.push({
        name: 'پشت‌کابینتی (میخ‌خور)',
        note: 'فیبر ۳ میل؛ ارتفاع −۸ و عرض −۱۶ میلی‌متر',
        edge: 'بدون نوار',
        len: Math.max(100, H - 8),
        wid: Math.max(100, W - 16),
        qty: 1,
        mat: 'فیبر 3mm',
        bandMm: 0
      });
    } else if (back === 8) {
      parts.push({
        name: 'پشت‌کابینتی (تودلی)',
        note: 'MDF ۸ میل داخل شیار/بین بدنه',
        edge: 'بدون نوار',
        len: Math.max(100, H - 2 * T),
        wid: Math.max(100, innerW),
        qty: 1,
        mat: 'MDF 8mm',
        bandMm: 0
      });
    }

    let totalParts = 0;
    let totalAreaM2 = 0;
    let totalBandMm = 0;
    for (const p of parts) {
      totalParts += p.qty;
      totalBandMm += (p.bandMm || 0) * p.qty;
      if (!p.mat.includes('3mm')) {
        totalAreaM2 += ((p.len / 1000) * (p.wid / 1000)) * p.qty;
      }
    }

    return {
      parts,
      totalParts,
      areaM2: Number(totalAreaM2.toFixed(2)),
      sheets: Number((totalAreaM2 / SHEET_AREA_M2).toFixed(2)),
      bandM: Number((totalBandMm / 1000).toFixed(2))
    };
  }

  function renderPreview(cfg) {
    els.previewTypeLabel.textContent = PRESETS[cfg.type].label;
    els.previewMeta.textContent = `${fmt(cfg.W)} × ${fmt(cfg.H)} × ${fmt(cfg.D)} ${state.unit}`;

    const maxW = 120;
    const maxH = 120;
    const scale = Math.min(maxW / cfg.W, maxH / cfg.H);
    const rw = Math.max(40, cfg.W * scale);
    const rh = Math.max(40, cfg.H * scale);
    const x = (240 - rw) / 2;
    const y = (160 - rh) / 2;

    let inner = `<rect x="${x}" y="${y}" width="${rw}" height="${rh}" rx="3" fill="#1e293b" stroke="#f59e0b" stroke-width="2.5"/>`;

    if (cfg.type === 'drawer' && cfg.drawers > 0) {
      const dh = rh / cfg.drawers;
      for (let i = 0; i < cfg.drawers; i++) {
        const dy = y + i * dh;
        if (i > 0) {
          inner += `<line x1="${x}" y1="${dy}" x2="${x + rw}" y2="${dy}" stroke="#f59e0b" stroke-width="1.8"/>`;
        }
        inner += `<line x1="${x + rw * 0.35}" y1="${dy + dh / 2}" x2="${x + rw * 0.65}" y2="${dy + dh / 2}" stroke="#fbbf24" stroke-width="2.5" stroke-linecap="round"/>`;
      }
    } else {
      // Shelves (dashed)
      for (let i = 1; i <= cfg.shelves; i++) {
        const sy = y + (rh / (cfg.shelves + 1)) * i;
        inner += `<line x1="${x + 4}" y1="${sy}" x2="${x + rw - 4}" y2="${sy}" stroke="#64748b" stroke-width="1.2" stroke-dasharray="4 3"/>`;
      }
      // Doors
      if (cfg.doors === 2) {
        inner += `<line x1="${x + rw / 2}" y1="${y}" x2="${x + rw / 2}" y2="${y + rh}" stroke="#f59e0b" stroke-width="2"/>`;
        inner += `<line x1="${x + rw / 2 - 8}" y1="${y + rh * 0.35}" x2="${x + rw / 2 - 8}" y2="${y + rh * 0.55}" stroke="#fbbf24" stroke-width="2.5" stroke-linecap="round"/>`;
        inner += `<line x1="${x + rw / 2 + 8}" y1="${y + rh * 0.35}" x2="${x + rw / 2 + 8}" y2="${y + rh * 0.55}" stroke="#fbbf24" stroke-width="2.5" stroke-linecap="round"/>`;
      } else if (cfg.doors === 1) {
        inner += `<line x1="${x + 10}" y1="${y + rh * 0.35}" x2="${x + 10}" y2="${y + rh * 0.55}" stroke="#fbbf24" stroke-width="2.5" stroke-linecap="round"/>`;
      }
    }

    // Dimension labels
    inner += `<text x="120" y="${y - 6}" fill="#94a3b8" font-size="10" text-anchor="middle">${fmt(cfg.W)}</text>`;
    inner += `<text x="${x - 8}" y="${y + rh / 2 + 3}" fill="#94a3b8" font-size="10" text-anchor="end">${fmt(cfg.H)}</text>`;

    els.cabinetSvg.innerHTML = inner;
  }

  function renderCutList() {
    const cfg = getConfig();
    const res = calculateParts(cfg);

    renderPreview(cfg);
    els.statParts.textContent = res.totalParts;
    els.statArea.textContent = res.areaM2;
    els.statSheets.textContent = res.sheets;
    els.statBand.textContent = res.bandM;
    els.cutListUnitBadge.textContent = `واحد: ${state.unit}`;

    els.cutListContainer.innerHTML = res.parts.map((p) => `
      <div class="cut-item">
        <div class="cut-info">
          <strong>${p.name}</strong>
          <small>${p.note}</small><br/>
          <span class="badge">${p.mat} • ${p.edge}</span>
        </div>
        <div class="cut-dims">
          <div class="size">${fmt(p.len)} × ${fmt(p.wid)}</div>
          <div class="qty">${p.qty} عدد</div>
        </div>
      </div>
    `).join('');
  }

  function renderProject() {
    let totalArea = 0;
    let totalSheets = 0;
    let totalBand = 0;
    state.project.forEach((item) => {
      const res = calculateParts(item);
      totalArea += res.areaM2;
      totalSheets += res.sheets;
      totalBand += res.bandM;
    });

    els.projUnits.textContent = state.project.length;
    els.projArea.textContent = totalArea.toFixed(2);
    els.projSheets.textContent = Math.ceil(totalSheets);
    els.projBand.textContent = totalBand.toFixed(2);

    if (state.project.length === 0) {
      els.projectList.innerHTML = `<div class="empty-state">هنوز یونیتی به پروژه اضافه نشده است.<br/>از بخش محاسبه‌گر یک کابینت اضافه کنید.</div>`;
      return;
    }

    els.projectList.innerHTML = state.project.map((item, idx) => {
      const res = calculateParts(item);
      return `
        <div class="project-item">
          <div>
            <strong>${item.name}</strong>
            <small>${PRESETS[item.type].label} • ${fmt(item.W)}×${fmt(item.H)}×${fmt(item.D)} ${state.unit} • ${res.areaM2} متر²</small>
          </div>
          <button class="icon-btn" data-del="${idx}">حذف</button>
        </div>
      `;
    }).join('');

    els.projectList.querySelectorAll('[data-del]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.project.splice(parseInt(btn.dataset.del, 10), 1);
        saveProject();
        renderProject();
        showToast('یونیت حذف شد');
      });
    });
  }

  function switchTab(targetId) {
    els.views.forEach((v) => v.classList.toggle('active', v.id === targetId));
    els.navItems.forEach((n) => n.classList.toggle('active', n.dataset.target === targetId));
    if (targetId === 'view-cutlist') renderCutList();
    if (targetId === 'view-project') renderProject();
  }

  function formatPartsText(cfg) {
    const res = calculateParts(cfg);
    const lines = [
      `=== ${cfg.name} (${PRESETS[cfg.type].label}) ===`,
      `ابعاد: ${fmt(cfg.W)} × ${fmt(cfg.H)} × ${fmt(cfg.D)} ${state.unit} | ضخامت: ${cfg.T}mm | نوار: ${cfg.band}mm`,
      `مساحت MDF: ${res.areaM2} مترمربع | متر نوار PVC: ${res.bandM}`,
      '----------------------------'
    ];
    res.parts.forEach((p) => {
      const b = p.bandMm ? ` | نوار: ${((p.bandMm * p.qty) / 1000).toFixed(2)} متر` : '';
      lines.push(`• ${p.name}: ${fmt(p.len)} × ${fmt(p.wid)} (${p.qty} عدد) - ${p.mat} [${p.edge}]${b}`);
    });
    return lines.join('\n');
  }

  function setUnit(newUnit) {
    if (state.unit === newUnit) return;
    const factor = newUnit === 'mm' ? 10 : 0.1;
    [els.inpWidth, els.inpHeight, els.inpDepth].forEach((inp) => {
      const v = parseFloat(inp.value) || 0;
      inp.value = newUnit === 'mm' ? Math.round(v * factor) : Number((v * factor).toFixed(1));
    });
    state.unit = newUnit;
    els.unitCm.classList.toggle('active', newUnit === 'cm');
    els.unitMm.classList.toggle('active', newUnit === 'mm');
    els.unitLabels.forEach((l) => l.textContent = newUnit === 'cm' ? 'سانتی‌متر' : 'میلی‌متر');
    renderCutList();
    renderProject();
  }

  function applyPreset(type) {
    state.type = type;
    const p = PRESETS[type];
    els.typeBtns.forEach((b) => b.classList.toggle('active', b.dataset.type === type));
    els.inpName.value = p.name;
    els.inpWidth.value = fromMm(p.w);
    els.inpHeight.value = fromMm(p.h);
    els.inpDepth.value = fromMm(p.d);
    els.inpDoors.value = String(p.doors);
    els.inpShelves.value = String(p.shelves);
    els.inpDrawers.value = String(p.drawers || 3);

    const isDrawer = type === 'drawer';
    els.doorsField.style.display = isDrawer ? 'none' : '';
    els.shelvesField.style.display = isDrawer ? 'none' : '';
    els.drawersField.style.display = isDrawer ? '' : 'none';
    renderCutList();
  }

  // Events
  els.unitCm.addEventListener('click', () => setUnit('cm'));
  els.unitMm.addEventListener('click', () => setUnit('mm'));

  els.typeBtns.forEach((btn) => {
    btn.addEventListener('click', () => applyPreset(btn.dataset.type));
  });

  [els.inpWidth, els.inpHeight, els.inpDepth, els.inpThickness, els.inpBand, els.inpDoors, els.inpShelves, els.inpDrawers, els.inpGap, els.inpBack].forEach((el) => {
    el.addEventListener('input', renderCutList);
    el.addEventListener('change', renderCutList);
  });

  els.navItems.forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.target));
  });

  els.btnCalc.addEventListener('click', () => switchTab('view-cutlist'));

  function addCurrentToProject() {
    const cfg = getConfig();
    state.project.push(cfg);
    saveProject();
    renderProject();
    showToast(`«${cfg.name}» به پروژه اضافه شد`);
  }

  els.btnAddProject.addEventListener('click', addCurrentToProject);
  els.btnAddFromCut.addEventListener('click', addCurrentToProject);

  els.btnCopyCut.addEventListener('click', async () => {
    const txt = formatPartsText(getConfig());
    try {
      await navigator.clipboard.writeText(txt);
      showToast('لیست برش کپی شد');
    } catch {
      showToast('خطا در کپی کردن');
    }
  });

  els.btnCopyProject.addEventListener('click', async () => {
    if (state.project.length === 0) return showToast('پروژه خالی است');
    const txt = state.project.map(formatPartsText).join('\n\n');
    try {
      await navigator.clipboard.writeText(txt);
      showToast('کل لیست پروژه کپی شد');
    } catch {
      showToast('خطا در کپی کردن');
    }
  });

  els.btnClearProject.addEventListener('click', () => {
    if (state.project.length === 0) return;
    state.project = [];
    saveProject();
    renderProject();
    showToast('پروژه پاک شد');
  });

  // Register Service Worker for PWA install/offline
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('./sw.js').catch(() => {});
    });
  }

  // Init
  renderCutList();
  renderProject();
})();
