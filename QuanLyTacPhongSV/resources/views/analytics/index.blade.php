@extends('layouts.app')

@section('content')
<div class="flex flex-col gap-space-md py-space-md pb-space-xl">
  <div class="flex flex-col gap-space-sm md:flex-row md:items-end md:justify-between">
    <div>
      <h1 class="font-headline-xl text-headline-xl">Phân tích điểm nóng & Điều phối Đội Cờ Đỏ</h1>
      <p class="text-on-surface-variant">
        Ma trận không gian – thời gian (Z-score), mô hình tối ưu nhân sự trực chốt và đánh giá rủi ro theo Khoa/Lớp.
        <span id="analytics-range-label" class="font-semibold text-on-surface"></span>
      </p>
    </div>
    <div class="flex gap-space-sm">
      <button class="flex items-center gap-1 rounded-lg bg-error px-space-md py-2 font-label-md text-on-error shadow-sm hover:opacity-95" id="analytics-export-pdf" type="button">
        <span class="material-symbols-outlined text-[18px]">picture_as_pdf</span>Xuất Báo cáo PDF AI
      </button>
    </div>
  </div>

  @include('partials.report_filters')

  <div class="hidden rounded-xl bg-error-container p-space-md text-on-error-container" id="analytics-error" role="alert"></div>

  <!-- 4 KPI Cards -->
  <section class="grid grid-cols-1 gap-space-sm sm:grid-cols-2 xl:grid-cols-4" aria-label="Chỉ số phân tích và điều phối">
    <article class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container">
      <div class="flex items-center justify-between text-on-surface-variant">
        <span class="font-label-md text-label-md">Tổng lượt phân tích</span>
        <span class="material-symbols-outlined text-[20px] text-primary">analytics</span>
      </div>
      <p class="mt-2 font-headline-xl text-headline-xl" id="kpi-total-events">…</p>
      <p class="font-label-sm text-label-sm text-on-surface-variant" id="kpi-total-sub">Hợp nhất Camera AI & Đội Cờ Đỏ</p>
    </article>

    <article class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container">
      <div class="flex items-center justify-between text-on-surface-variant">
        <span class="font-label-md text-label-md">Điểm nóng & Bất thường</span>
        <span class="material-symbols-outlined text-[20px] text-error">local_fire_department</span>
      </div>
      <p class="mt-2 font-headline-lg text-headline-lg truncate" id="kpi-hotspot">…</p>
      <p class="font-label-sm text-label-sm text-on-surface-variant" id="kpi-hotspot-sub">Đang tính Z-score…</p>
    </article>

    <article class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container">
      <div class="flex items-center justify-between text-on-surface-variant">
        <span class="font-label-md text-label-md">Độ phủ điều phối tối ưu</span>
        <span class="material-symbols-outlined text-[20px] text-emerald-600">hub</span>
      </div>
      <div class="mt-2 flex items-baseline gap-2">
        <p class="font-headline-xl text-headline-xl text-emerald-700" id="kpi-coverage">…</p>
        <span class="hidden rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-800" id="kpi-coverage-lift"></span>
      </div>
      <p class="font-label-sm text-label-sm text-on-surface-variant" id="kpi-coverage-sub">So với phân bổ đều thủ công</p>
    </article>

    <article class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container">
      <div class="flex items-center justify-between text-on-surface-variant">
        <span class="font-label-md text-label-md">Tái phạm & Khoa trọng điểm</span>
        <span class="material-symbols-outlined text-[20px] text-amber-600">school</span>
      </div>
      <p class="mt-2 font-headline-lg text-headline-lg truncate" id="kpi-recidivism">…</p>
      <p class="font-label-sm text-label-sm text-on-surface-variant" id="kpi-recidivism-sub">Từ hồ sơ biên bản CT_VIPHAM</p>
    </article>
  </section>

  <!-- Section 1: 2D Spatio-Temporal Heatmap -->
  <section class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container">
    <div class="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h2 class="font-headline-md text-headline-md">Ma trận Điểm nóng Không gian – Thời gian (2D Heatmap)</h2>
        <p class="font-body-sm text-body-sm text-on-surface-variant">
          Màu đậm thể hiện mật độ vi phạm cao; chấm đỏ đánh dấu ô bất thường thống kê (Z-score &ge; 1.5).
        </p>
      </div>
      <div class="flex items-center gap-1 rounded-lg bg-surface-container-low p-1 self-start">
        <button type="button" id="hm-tab-area" class="rounded-md bg-primary-container px-3 py-1.5 text-xs font-semibold text-on-primary">Khu vực &times; Giờ</button>
        <button type="button" id="hm-tab-weekday" class="rounded-md px-3 py-1.5 text-xs font-semibold text-on-surface-variant hover:text-on-surface">Thứ &times; Giờ</button>
      </div>
    </div>

    <div class="mt-space-sm overflow-x-auto" id="heatmap-container">
      <p class="py-6 text-center text-sm text-on-surface-variant">Đang tải ma trận điểm nóng…</p>
    </div>

    <div class="mt-space-sm flex flex-wrap items-center justify-between gap-2 text-xs text-on-surface-variant border-t border-surface-container pt-3">
      <div class="flex items-center gap-2">
        <span>Cường độ:</span>
        <span class="inline-flex items-center gap-1"><span class="inline-block h-3 w-4 rounded bg-slate-100 border border-slate-200"></span>0</span>
        <span class="inline-block h-3 w-4 rounded bg-blue-100"></span>
        <span class="inline-block h-3 w-4 rounded bg-amber-200"></span>
        <span class="inline-block h-3 w-4 rounded bg-orange-400"></span>
        <span class="inline-block h-3 w-4 rounded bg-rose-600"></span>
        <span class="ml-2 inline-flex items-center gap-1"><span class="inline-block h-2 w-2 rounded-full bg-red-600 ring-2 ring-red-200"></span>Điểm bất thường (Z &ge; 1.5)</span>
      </div>
      <div id="heatmap-anomalies-list" class="font-medium text-on-surface"></div>
    </div>
  </section>

  <!-- Section 2: Prescriptive Red-Flag Dispatch Optimizer -->
  <section class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container">
    <div class="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
      <div>
        <h2 class="font-headline-md text-headline-md">Tối ưu Phân bổ Nhân sự Đội Cờ Đỏ (Marginal-Gain Submodular)</h2>
        <p class="font-body-sm text-body-sm text-on-surface-variant">
          Tối đa hóa số lượt vi phạm được kiểm soát theo quy luật hiệu suất biên giảm dần p(n) = 1 &minus; (1 &minus; &alpha;)<sup>n</sup>.
        </p>
      </div>
      <div class="flex flex-wrap items-end gap-space-sm">
        <label class="flex flex-col gap-1 text-xs font-semibold text-on-surface-variant">
          <span>Nhân sự Đội Cờ Đỏ (K): <strong id="dispatch-staff-val" class="text-primary text-sm">5</strong></span>
          <input id="dispatch-staff" type="range" min="1" max="15" value="5" class="w-36 accent-blue-600 cursor-pointer">
        </label>
        <label class="flex flex-col gap-1 text-xs font-semibold text-on-surface-variant">
          <span>Ca trực</span>
          <select id="dispatch-shift" class="rounded-lg border border-surface-container bg-surface px-2.5 py-1.5 text-sm text-on-surface">
            <option value="all" selected>Cả ngày</option>
            <option value="morning">Ca sáng (06h–11h)</option>
            <option value="afternoon">Ca chiều (12h–17h)</option>
            <option value="evening">Ca tối (18h–22h)</option>
          </select>
        </label>
        <label class="flex flex-col gap-1 text-xs font-semibold text-on-surface-variant">
          <span>Hiệu suất 1 chốt (&alpha;)</span>
          <select id="dispatch-alpha" class="rounded-lg border border-surface-container bg-surface px-2.5 py-1.5 text-sm text-on-surface">
            <option value="0.5">50%</option>
            <option value="0.65" selected>65% (Chuẩn)</option>
            <option value="0.8">80%</option>
          </select>
        </label>
      </div>
    </div>

    <div class="mt-space-sm rounded-xl bg-emerald-50 border border-emerald-200 p-3 text-sm text-emerald-950 flex items-start gap-2" id="dispatch-recommendation-box">
      <span class="material-symbols-outlined text-[20px] text-emerald-700 shrink-0 mt-0.5">tips_and_updates</span>
      <p id="dispatch-recommendation-text">Đang tính toán phương án điều phối…</p>
    </div>

    <div class="mt-space-md grid grid-cols-1 gap-space-md xl:grid-cols-5">
      <div class="xl:col-span-2 rounded-xl bg-surface-container-low p-space-sm">
        <h3 class="font-label-lg text-label-lg mb-2">So sánh phân bổ: Tối ưu vs Chia đều</h3>
        <div class="relative h-64"><canvas id="chart-dispatch-compare" aria-label="Biểu đồ so sánh phân bổ nhân sự"></canvas></div>
      </div>
      <div class="xl:col-span-3 overflow-x-auto">
        <table class="w-full text-left text-sm">
          <thead class="bg-surface-container-low font-label-sm text-label-sm uppercase text-outline">
            <tr>
              <th class="px-3 py-2">Khu vực</th>
              <th class="px-3 py-2 text-right">Vi phạm</th>
              <th class="px-3 py-2">Khung giờ đỉnh</th>
              <th class="px-3 py-2 text-center">Ưu tiên</th>
              <th class="px-3 py-2 text-right">Đề xuất (người)</th>
              <th class="px-3 py-2 text-right">Chia đều</th>
              <th class="px-3 py-2 text-right">Độ phủ chốt</th>
            </tr>
          </thead>
          <tbody id="dispatch-table-body"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- Section 3: Faculty Risk & Recidivism -->
  <section class="grid grid-cols-1 gap-space-md xl:grid-cols-2">
    <article class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container flex flex-col gap-space-sm">
      <div>
        <h2 class="font-headline-md text-headline-md">Rủi ro Vi phạm theo Khoa (Chuẩn hóa / 100 SV)</h2>
        <p class="font-body-sm text-body-sm text-on-surface-variant">
          Chuẩn hóa theo sĩ số từng Khoa giúp đánh giá công bằng hơn so với đếm tổng tuyệt đối.
        </p>
      </div>
      <div class="relative h-64"><canvas id="chart-faculty-risk" aria-label="Biểu đồ tỷ lệ vi phạm theo Khoa"></canvas></div>
      <div class="overflow-x-auto max-h-72 overflow-y-auto">
        <table class="w-full text-left text-sm">
          <thead class="bg-surface-container-low font-label-sm text-label-sm uppercase text-outline sticky top-0">
            <tr>
              <th class="px-3 py-2">Khoa</th>
              <th class="px-3 py-2 text-right">Sĩ số</th>
              <th class="px-3 py-2 text-right">Lượt VP</th>
              <th class="px-3 py-2 text-right">/ 100 SV</th>
              <th class="px-3 py-2 text-center">Mức độ</th>
            </tr>
          </thead>
          <tbody id="faculty-risk-body"></tbody>
        </table>
      </div>
    </article>

    <article class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container flex flex-col gap-space-sm">
      <div class="flex items-start justify-between gap-2">
        <div>
          <h2 class="font-headline-md text-headline-md">Phân tích Tái phạm & Lớp trọng điểm (Pareto)</h2>
          <p class="font-body-sm text-body-sm text-on-surface-variant">
            Nhóm sinh viên vi phạm &ge; 2 lần trong kỳ cần Cố vấn học tập nhắc nhở trực tiếp.
          </p>
        </div>
        <span id="pareto-badge" class="rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-900 shrink-0">…</span>
      </div>

      <h3 class="font-label-lg text-label-lg mt-1">Sinh viên tái phạm nhiều lần</h3>
      <div class="overflow-x-auto max-h-56 overflow-y-auto">
        <table class="w-full text-left text-sm">
          <thead class="bg-surface-container-low font-label-sm text-label-sm uppercase text-outline sticky top-0">
            <tr>
              <th class="px-3 py-2">MSSV</th>
              <th class="px-3 py-2">Họ tên</th>
              <th class="px-3 py-2">Lớp</th>
              <th class="px-3 py-2 text-right">Số lần</th>
            </tr>
          </thead>
          <tbody id="repeat-students-body"></tbody>
        </table>
      </div>

      <h3 class="font-label-lg text-label-lg mt-2">Top Lớp có nhiều lượt vi phạm</h3>
      <div class="overflow-x-auto max-h-48 overflow-y-auto">
        <table class="w-full text-left text-sm">
          <thead class="bg-surface-container-low font-label-sm text-label-sm uppercase text-outline sticky top-0">
            <tr>
              <th class="px-3 py-2">Lớp</th>
              <th class="px-3 py-2">Khoa</th>
              <th class="px-3 py-2 text-right">Lượt VP</th>
              <th class="px-3 py-2 text-right">SV tái phạm</th>
            </tr>
          </thead>
          <tbody id="top-classes-body"></tbody>
        </table>
      </div>
    </article>
  </section>

  <!-- Section 4: Data-Centric AI & Evaluation Scorecard -->
  <section class="rounded-xl bg-surface-container-lowest p-space-md shadow-sm border border-surface-container">
    <div class="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h2 class="font-headline-md text-headline-md">Hồ sơ Kiểm toán Dữ liệu & Hiệu năng Mô hình AI (Data-Centric AI)</h2>
        <p class="font-body-sm text-body-sm text-on-surface-variant">
          Tổng hợp kết quả quy trình làm sạch dữ liệu và đánh giá thực nghiệm trên tập video thực địa độc lập (held-out field test).
        </p>
      </div>
      <span class="rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-800 border border-blue-200 self-start" id="bm-model-name">kd_student_ver3.pt</span>
    </div>
    <div class="mt-space-sm grid grid-cols-2 gap-space-sm md:grid-cols-3 xl:grid-cols-6" id="benchmark-cards"></div>
  </section>
</div>
@endsection

@push('scripts')
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js" defer></script>
<script src="{{ asset('assets/js/filters.js') }}" defer></script>
<script src="{{ asset('assets/js/analytics.js') }}" defer></script>
@endpush
