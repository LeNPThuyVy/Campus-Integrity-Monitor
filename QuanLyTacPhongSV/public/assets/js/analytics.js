(() => {
  'use strict';

  const errorBox = document.getElementById('analytics-error');
  const staffSlider = document.getElementById('dispatch-staff');
  const staffVal = document.getElementById('dispatch-staff-val');
  const shiftSelect = document.getElementById('dispatch-shift');
  const alphaSelect = document.getElementById('dispatch-alpha');
  const hmTabArea = document.getElementById('hm-tab-area');
  const hmTabWeekday = document.getElementById('hm-tab-weekday');

  let baseParams = null;
  let lastData = null;
  let heatmapMode = 'area';
  let dispatchChart = null;
  let facultyChart = null;
  let reloadTimer = null;

  function currentQueryParams() {
    return {
      ...(baseParams || { period: 'month' }),
      staff_count: Number(staffSlider?.value || 5),
      shift: shiftSelect?.value || 'all',
      alpha: alphaSelect?.value || '0.65',
    };
  }

  function heatColor(count, maxVal) {
    if (!count || count <= 0 || !maxVal || maxVal <= 0) {
      return 'bg-slate-100 text-slate-400';
    }
    const ratio = count / maxVal;
    if (ratio >= 0.75) return 'bg-rose-600 text-white font-bold';
    if (ratio >= 0.5) return 'bg-orange-400 text-white font-semibold';
    if (ratio >= 0.25) return 'bg-amber-200 text-amber-950 font-semibold';
    return 'bg-blue-100 text-blue-900 font-medium';
  }

  function renderHeatmap(heatmap) {
    const container = document.getElementById('heatmap-container');
    const anomList = document.getElementById('heatmap-anomalies-list');
    if (!container || !heatmap) return;

    const isArea = heatmapMode === 'area';
    const rows = isArea ? (heatmap.area_x_hour || []) : (heatmap.weekday_x_hour || []);
    const maxVal = isArea ? (heatmap.max_cell || 0) : (heatmap.max_weekday_cell || 0);
    const hourLabels = heatmap.hour_labels || [];

    if (!rows.length) {
      container.innerHTML = '<p class="py-6 text-center text-sm text-on-surface-variant">Chưa có dữ liệu trong khoảng thời gian đã chọn.</p>';
      if (anomList) anomList.textContent = '';
      return;
    }

    const table = document.createElement('table');
    table.className = 'w-full border-collapse text-xs';

    const thead = document.createElement('thead');
    const headTr = document.createElement('tr');
    const firstTh = document.createElement('th');
    firstTh.className = 'sticky left-0 z-10 bg-surface-container-low px-3 py-2 text-left font-semibold text-on-surface border-b border-surface-container min-w-[140px]';
    firstTh.textContent = isArea ? 'Khu vực' : 'Thứ';
    headTr.appendChild(firstTh);

    for (const lbl of hourLabels) {
      const th = document.createElement('th');
      th.className = 'px-1.5 py-2 text-center font-semibold text-on-surface-variant border-b border-surface-container min-w-[44px]';
      th.textContent = lbl;
      headTr.appendChild(th);
    }
    const totalTh = document.createElement('th');
    totalTh.className = 'px-2.5 py-2 text-right font-semibold text-on-surface border-b border-surface-container';
    totalTh.textContent = 'Tổng';
    headTr.appendChild(totalTh);
    thead.appendChild(headTr);
    table.appendChild(thead);

    const tbody = document.createElement('tbody');
    for (const row of rows) {
      const tr = document.createElement('tr');
      tr.className = 'border-b border-surface-container/60';
      const labelTd = document.createElement('td');
      labelTd.className = 'sticky left-0 z-10 bg-surface-container-lowest px-3 py-2 font-medium text-on-surface whitespace-nowrap';
      labelTd.textContent = isArea ? row.area_name : row.weekday_name;
      tr.appendChild(labelTd);

      for (const cell of (row.cells || [])) {
        const td = document.createElement('td');
        td.className = 'p-1 text-center';
        const box = document.createElement('div');
        box.className = `relative rounded-md py-1.5 px-1 transition-transform hover:scale-105 ${heatColor(cell.count, maxVal)}`;
        box.title = `${isArea ? row.area_name : row.weekday_name} • ${cell.label}: ${cell.count} lượt (${cell.pct_of_total}% | Z=${cell.z_score})`;
        box.textContent = cell.count > 0 ? String(cell.count) : '0';
        if (cell.is_anomaly) {
          const dot = document.createElement('span');
          dot.className = 'absolute -top-1 -right-1 h-2.5 w-2.5 rounded-full bg-red-600 ring-2 ring-white';
          dot.title = `Bất thường thống kê (Z = ${cell.z_score})`;
          box.appendChild(dot);
        }
        td.appendChild(box);
        tr.appendChild(td);
      }

      const sumTd = document.createElement('td');
      sumTd.className = 'px-2.5 py-2 text-right font-bold text-on-surface';
      sumTd.textContent = String(row.total ?? 0);
      tr.appendChild(sumTd);
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    container.replaceChildren(table);

    if (anomList) {
      const anoms = heatmap.anomalies || [];
      if (anoms.length) {
        const topStr = anoms.slice(0, 3).map((a) => `${a.area_name} (${a.hour_label}: ${a.count}, Z=${a.z_score})`).join(' · ');
        anomList.textContent = `Điểm bất thường nổi bật: ${topStr}`;
      } else {
        anomList.textContent = 'Không có điểm bất thường vượt ngưỡng Z ≥ 1.5.';
      }
    }
  }

  function priorityBadge(priority) {
    const map = {
      CAO: ['bg-rose-100 text-rose-800', 'Cao'],
      TRUNG_BINH: ['bg-amber-100 text-amber-800', 'Trung bình'],
      THAP: ['bg-slate-100 text-slate-700', 'Thấp'],
      BINH_THUONG: ['bg-blue-50 text-blue-700', 'Mặc định'],
    };
    const [cls, text] = map[priority] || map.BINH_THUONG;
    const span = document.createElement('span');
    span.className = `inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${cls}`;
    span.textContent = text;
    return span;
  }

  function renderDispatch(dispatch) {
    if (!dispatch) return;
    const recText = document.getElementById('dispatch-recommendation-text');
    if (recText) recText.textContent = dispatch.recommendation_text || '';

    const items = dispatch.items || [];
    const tbody = document.getElementById('dispatch-table-body');
    if (tbody) {
      if (!items.length) {
        CIM.stateRow(tbody, 7, 'Chưa có khu vực hoạt động để phân bổ.');
      } else {
        tbody.replaceChildren(...items.map((item) => {
          const tr = CIM.el('tr', 'border-t border-surface-container');
          tr.append(
            CIM.el('td', 'px-3 py-2 font-medium text-on-surface', item.area_name),
            CIM.el('td', 'px-3 py-2 text-right font-semibold', `${item.violation_count} (${item.share_pct}%)`),
            CIM.el('td', 'px-3 py-2 text-xs text-on-surface-variant', (item.peak_hours || []).join(', ') || '—'),
          );
          const priTd = document.createElement('td');
          priTd.className = 'px-3 py-2 text-center';
          priTd.appendChild(priorityBadge(item.priority));
          tr.append(
            priTd,
            CIM.el('td', 'px-3 py-2 text-right font-bold text-primary', `${item.recommended_staff}`),
            CIM.el('td', 'px-3 py-2 text-right text-on-surface-variant', `${item.uniform_staff}`),
            CIM.el('td', 'px-3 py-2 text-right font-medium text-emerald-700', `${item.area_coverage_pct}%`),
          );
          return tr;
        }));
      }
    }

    const canvas = document.getElementById('chart-dispatch-compare');
    if (canvas && typeof Chart !== 'undefined') {
      dispatchChart?.destroy();
      dispatchChart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels: items.map((it) => it.area_name),
          datasets: [
            {
              label: 'Đề xuất tối ưu',
              data: items.map((it) => it.recommended_staff),
              backgroundColor: '#0f766e',
              borderRadius: 4,
            },
            {
              label: 'Chia đều thủ công',
              data: items.map((it) => it.uniform_staff),
              backgroundColor: '#94a3b8',
              borderRadius: 4,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: 'bottom' } },
          scales: { y: { beginAtZero: true, ticks: { stepSize: 1, precision: 0 } } },
        },
      });
    }
  }

  function renderRecidivism(recidivism) {
    if (!recidivism) return;
    const paretoBadge = document.getElementById('pareto-badge');
    if (paretoBadge) {
      paretoBadge.textContent = `${recidivism.repeat_students || 0} SV tái phạm · ${recidivism.repeat_violation_share_pct || 0}% tổng lượt`;
    }

    const facRows = recidivism.by_faculty || [];
    const facBody = document.getElementById('faculty-risk-body');
    if (facBody) {
      const nonEmptyOrAll = facRows.slice(0, 15);
      if (!nonEmptyOrAll.length) {
        CIM.stateRow(facBody, 5, 'Chưa có dữ liệu Khoa/Sinh viên.');
      } else {
        facBody.replaceChildren(...nonEmptyOrAll.map((f) => {
          const tr = CIM.el('tr', 'border-t border-surface-container');
          tr.append(
            CIM.el('td', 'px-3 py-2 font-medium', f.faculty_name),
            CIM.el('td', 'px-3 py-2 text-right text-on-surface-variant', String(f.student_total)),
            CIM.el('td', 'px-3 py-2 text-right font-semibold', String(f.violation_count)),
            CIM.el('td', 'px-3 py-2 text-right font-bold text-primary', `${f.rate_per_100}`),
          );
          const tdBadge = document.createElement('td');
          tdBadge.className = 'px-3 py-2 text-center';
          tdBadge.appendChild(priorityBadge(f.risk_level));
          tr.appendChild(tdBadge);
          return tr;
        }));
      }
    }

    const chartFac = facRows.filter((f) => f.violation_count > 0).slice(0, 8);
    const canvas = document.getElementById('chart-faculty-risk');
    if (canvas && typeof Chart !== 'undefined') {
      facultyChart?.destroy();
      const labels = chartFac.length ? chartFac.map((f) => f.faculty_name) : facRows.slice(0, 5).map((f) => f.faculty_name);
      const values = chartFac.length ? chartFac.map((f) => f.rate_per_100) : facRows.slice(0, 5).map(() => 0);
      facultyChart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels,
          datasets: [{
            label: 'Vi phạm / 100 SV',
            data: values,
            backgroundColor: '#2563eb',
            borderRadius: 4,
          }],
        },
        options: {
          indexAxis: 'y',
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { x: { beginAtZero: true } },
        },
      });
    }

    const repBody = document.getElementById('repeat-students-body');
    const repRows = recidivism.repeat_offenders || [];
    if (repBody) {
      if (!repRows.length) {
        CIM.stateRow(repBody, 4, 'Không có sinh viên nào vi phạm >= 2 lần trong kỳ này.');
      } else {
        repBody.replaceChildren(...repRows.map((s) => {
          const tr = CIM.el('tr', 'border-t border-surface-container');
          tr.append(
            CIM.el('td', 'px-3 py-2 font-mono text-xs font-semibold', s.student_code),
            CIM.el('td', 'px-3 py-2', s.student_name),
            CIM.el('td', 'px-3 py-2 text-xs text-on-surface-variant', s.class_code),
            CIM.el('td', 'px-3 py-2 text-right font-bold text-error', String(s.violation_count)),
          );
          return tr;
        }));
      }
    }

    const clsBody = document.getElementById('top-classes-body');
    const clsRows = recidivism.top_classes || [];
    if (clsBody) {
      if (!clsRows.length) {
        CIM.stateRow(clsBody, 4, 'Chưa có dữ liệu vi phạm theo lớp.');
      } else {
        clsBody.replaceChildren(...clsRows.map((c) => {
          const tr = CIM.el('tr', 'border-t border-surface-container');
          tr.append(
            CIM.el('td', 'px-3 py-2 font-mono text-xs font-semibold', c.class_code),
            CIM.el('td', 'px-3 py-2 text-xs text-on-surface-variant', c.faculty_name),
            CIM.el('td', 'px-3 py-2 text-right font-semibold', String(c.violation_count)),
            CIM.el('td', 'px-3 py-2 text-right', String(c.repeat_offenders)),
          );
          return tr;
        }));
      }
    }
  }

  function renderBenchmark(bm) {
    const container = document.getElementById('benchmark-cards');
    const modelTag = document.getElementById('bm-model-name');
    if (!container || !bm) return;
    if (modelTag) modelTag.textContent = bm.uniform_model || 'kd_student_ver3.pt';

    const items = [
      ['Tập ảnh chuẩn hóa', `${Number(bm.dataset_size || 2913).toLocaleString('vi-VN')} ảnh`, 'Loại rò rỉ 148 → 0%'],
      ['Acc thực địa (Field)', `${bm.field_acc_after ?? 86.24}%`, `Baseline cũ: ${bm.field_acc_before ?? 64.77}%`],
      ['Macro-F1 thực địa', `${bm.field_macro_f1_after ?? 0.838}`, `Baseline cũ: ${bm.field_macro_f1_before ?? 0.629}`],
      ['Độ chính xác mức người', `${bm.person_level_acc ?? 93.75}%`, 'Held-out campus test'],
      ['Calibration (ECE) & Tốc độ', `${bm.ece ?? 0.0803} · ${bm.latency_ms ?? 8.83} ms`, 'Suy luận CPU/crop'],
      ['ROC-AUC (Áo / Thẻ)', `${bm.uniform_roc_auc ?? 0.967} / ${bm.card_roc_auc ?? 0.905}`, 'Đánh giá trên video thực'],
    ];

    container.replaceChildren(...items.map(([title, val, sub]) => {
      const card = CIM.el('div', 'rounded-xl bg-surface-container-low p-3 border border-surface-container');
      card.append(
        CIM.el('p', 'text-xs font-medium text-on-surface-variant', title),
        CIM.el('p', 'mt-1 text-lg font-bold text-on-surface', val),
        CIM.el('p', 'text-[11px] text-on-surface-variant', sub),
      );
      return card;
    }));
  }

  function renderKpis(data) {
    const hm = data.heatmap || {};
    const dp = data.dispatch || {};
    const rc = data.recidivism || {};

    document.getElementById('analytics-range-label').textContent = data.range?.label ? `(${data.range.label})` : '';
    document.getElementById('kpi-total-events').textContent = Number(hm.total || 0).toLocaleString('vi-VN');
    document.getElementById('kpi-total-sub').textContent = `Biên bản SV: ${rc.total_records || 0} · Bất thường: ${hm.anomaly_count || 0} ô`;

    const topAnom = (hm.anomalies && hm.anomalies[0]) || null;
    if (topAnom) {
      document.getElementById('kpi-hotspot').textContent = `${topAnom.area_name} · ${topAnom.hour_label}`;
      document.getElementById('kpi-hotspot-sub').textContent = `${topAnom.count} lượt (Z-score = ${topAnom.z_score})`;
    } else if (dp.items && dp.items[0] && dp.items[0].violation_count > 0) {
      const topArea = dp.items[0];
      document.getElementById('kpi-hotspot').textContent = topArea.area_name;
      document.getElementById('kpi-hotspot-sub').textContent = `${topArea.violation_count} lượt (${topArea.share_pct}%)`;
    } else {
      document.getElementById('kpi-hotspot').textContent = 'Chưa có điểm nóng';
      document.getElementById('kpi-hotspot-sub').textContent = 'Không có vi phạm trong kỳ lọc';
    }

    document.getElementById('kpi-coverage').textContent = dp.has_data ? `${dp.coverage_pct_opt}%` : '—';
    const liftBadge = document.getElementById('kpi-coverage-lift');
    if (dp.has_data && dp.coverage_lift_pp >= 0) {
      liftBadge.textContent = `+${dp.coverage_lift_pp} điểm %`;
      liftBadge.classList.remove('hidden');
      document.getElementById('kpi-coverage-sub').textContent = `Chia đều đạt ${dp.coverage_pct_uniform}% (K=${dp.total_staff})`;
    } else {
      liftBadge.classList.add('hidden');
      document.getElementById('kpi-coverage-sub').textContent = 'Cần dữ liệu vi phạm để tính độ phủ';
    }

    const topFac = rc.top_faculty;
    if (topFac) {
      document.getElementById('kpi-recidivism').textContent = topFac.faculty_name;
      document.getElementById('kpi-recidivism-sub').textContent = `${topFac.rate_per_100} lượt/100 SV · Tái phạm ${rc.recidivism_rate_pct}%`;
    } else {
      document.getElementById('kpi-recidivism').textContent = `${rc.recidivism_rate_pct || 0}% tái phạm`;
      document.getElementById('kpi-recidivism-sub').textContent = 'Chưa có dữ liệu biên bản theo Khoa';
    }
  }

  async function load(params) {
    if (params) baseParams = params;
    errorBox?.classList.add('hidden');
    try {
      const res = await CIM.api('analytics-decision-support', { params: currentQueryParams() });
      const data = res.data || {};
      lastData = data;
      renderKpis(data);
      renderHeatmap(data.heatmap);
      renderDispatch(data.dispatch);
      renderRecidivism(data.recidivism);
      renderBenchmark(data.model_benchmark);
    } catch (error) {
      if (errorBox) {
        errorBox.textContent = error.message;
        errorBox.classList.remove('hidden');
      }
    }
  }

  function scheduleReload() {
    clearTimeout(reloadTimer);
    reloadTimer = setTimeout(() => load(), 150);
  }

  staffSlider?.addEventListener('input', () => {
    if (staffVal) staffVal.textContent = staffSlider.value;
    scheduleReload();
  });
  shiftSelect?.addEventListener('change', () => load());
  alphaSelect?.addEventListener('change', () => load());

  hmTabArea?.addEventListener('click', () => {
    heatmapMode = 'area';
    hmTabArea.className = 'rounded-md bg-primary-container px-3 py-1.5 text-xs font-semibold text-on-primary';
    hmTabWeekday.className = 'rounded-md px-3 py-1.5 text-xs font-semibold text-on-surface-variant hover:text-on-surface';
    if (lastData?.heatmap) renderHeatmap(lastData.heatmap);
  });
  hmTabWeekday?.addEventListener('click', () => {
    heatmapMode = 'weekday';
    hmTabWeekday.className = 'rounded-md bg-primary-container px-3 py-1.5 text-xs font-semibold text-on-primary';
    hmTabArea.className = 'rounded-md px-3 py-1.5 text-xs font-semibold text-on-surface-variant hover:text-on-surface';
    if (lastData?.heatmap) renderHeatmap(lastData.heatmap);
  });

  document.getElementById('analytics-export-pdf')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    CIM.setBusy(btn, true, 'Đang tạo PDF AI…');
    try {
      await CIM.download('report-export', { ...(baseParams || { period: 'month' }), format: 'pdf' }, 'bao-cao-phan-tich-dieu-phoi.pdf');
      CIM.toast('Đã xuất báo cáo PDF tích hợp phân tích & đề xuất điều phối.');
    } catch (error) {
      CIM.toast(error.message, 'error');
    } finally {
      CIM.setBusy(btn, false);
    }
  });

  CIMFilters.init((p) => load(p), { defaultPeriod: 'month' }).then((getParams) => load(getParams()));
})();
