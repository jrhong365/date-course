/* ============================================================
   데이트 내비게이션 (Date Navigation) — Frontend SPA Controller
   ============================================================ */

const state = {
  bootstrap: null,
  selected: {
    sido: "서울",
    sigungu: "종로구",
    time_slot: "종일",
    concept: "힐링",
    companion: "커플",
    enable_public_api: true,
  },
  currentCourse: null,
  mapMode: "svg", // 'svg' | 'leaflet'
  leafletMap: null,
  swapContext: {
    slotIndex: -1,
    alternatives: [],
    selectedPlace: null,
  },
  feedback: {
    rating: 0,
    tags: new Set(),
    submittedForCourse: null,
  },
};

const CAT_ICONS = {
  "식당": "🍽️",
  "카페": "☕",
  "여행·명소": "🏛️",
  "공방·체험": "🎨",
  "놀거리": "🎤",
  "숙박": "🏨",
};

const STAR_LABELS = [
  "별점을 눌러주세요",
  "아쉬웠어요 (1점)",
  "조금 부족해요 (2점)",
  "괜찮았어요 (3점)",
  "만족스러워요 (4점)",
  "완벽한 데이트 코스! (5점)",
];

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 2800);
}

function buildMapUrls(stop) {
  let cleanName = "";
  if (stop.map_query && String(stop.map_query).trim()) {
    cleanName = String(stop.map_query).trim();
  } else {
    let raw = String(stop.name || "").trim();
    if (raw.includes(" · ")) {
      raw = raw.split(" · ")[0].trim();
    }
    cleanName = raw
      .replace(/\[[^\]]*\]/g, " ")
      .replace(/\([^)]*\)/g, " ")
      .replace(/[/\\?#&%]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 36);
  }
  // Search ONLY the venue name so Naver Map / Kakao Map jumps directly to the place card
  // without breaking on "시도 시군구" prefixes! (Only add dong for ultra-short 1~2 char generic CSV names)
  const isVeryShortGeneric = cleanName.length <= 2 && stop.source === "public_master_clean" && stop.dong;
  const query = isVeryShortGeneric ? `${cleanName} ${stop.dong}` : cleanName;
  const enc = encodeURIComponent(query);
  return {
    query,
    naverUrl: `https://map.naver.com/p/search/${enc}`,
    kakaoUrl: `https://map.kakao.com/?q=${enc}`,
    naverBookingUrl: `https://search.naver.com/search.naver?query=${encodeURIComponent(query + " 예약")}`,
  };
}

function openExternalLink(url) {
  // Preserve current course in URL so browser Back always restores it cleanly
  if (state.currentCourse?.course_id) {
    try {
      window.history.replaceState({}, "", `/?share=${encodeURIComponent(state.currentCourse.course_id)}`);
    } catch {}
  }
  const win = window.open(url, "_blank", "noopener,noreferrer");
  if (!win || win.closed) {
    // Embedded webview / popup blocker blocked target="_blank": navigate in current tab
    window.location.href = url;
  }
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `요청 오류 (${res.status})`);
  }
  return data;
}

/* ==================== Navigation & Modals ==================== */
function switchView(viewName) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  const target = document.getElementById(`view-${viewName}`);
  if (target) target.classList.add("active");

  document.querySelectorAll(".nav-tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.view === viewName);
  });

  if (viewName === "planner" && !state.bootstrap) {
    loadBootstrap();
  }
  if (viewName === "saved") loadSavedCourses();
  if (viewName === "metrics") loadMetrics();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function openModal(id) {
  document.getElementById(id)?.classList.remove("hidden");
  document.body.style.overflow = "hidden";
}

function closeModal(id) {
  document.getElementById(id)?.classList.add("hidden");
  document.body.style.overflow = "";
}

/* ==================== Bootstrap & Home ==================== */
async function loadBootstrap() {
  try {
    const data = await apiFetch("/api/bootstrap");
    state.bootstrap = data;
    renderHomeData(data);
    renderRegionSelectors();
    updateSummaryBar();
    updateSavedBadge(data.metrics?.courses_saved || 0);
    return data;
  } catch (err) {
    showToast("초기 데이터를 불러오지 못했습니다: " + err.message);
    return null;
  }
}

async function initApp() {
  bindStaticEvents();
  const data = await loadBootstrap();
  if (data) {
    // Check if opened via non-login share link: /?share=<course_id>
    const params = new URLSearchParams(window.location.search);
    const shareId = params.get("share");
    if (shareId) {
      await openSharedCourse(shareId);
    }
  }
}

function renderHomeData(data) {
  const totalStr = Number(data.total_places || 0).toLocaleString();
  document.getElementById("hero-total-places").textContent = totalStr;
  document.getElementById("trust-master-count").textContent = `${totalStr}건`;

  if (data.db_status) {
    const dbProv = document.getElementById("trust-db-provider");
    const dbSub = document.getElementById("trust-db-sub");
    if (dbProv) {
      dbProv.textContent = data.db_status.mode === "cloud" ? "Supabase 연결됨" : data.db_status.provider;
    }
    if (dbSub) {
      dbSub.textContent = data.db_status.mode === "cloud"
        ? "PostgreSQL 클라우드 영구 저장"
        : "Supabase 연동 준비 완료";
    }
  }

  // Presets
  const presetGrid = document.getElementById("preset-grid");
  presetGrid.innerHTML = (data.presets || [])
    .map(
      (p, idx) => `
      <button type="button" class="preset-card" data-preset="${idx}">
        <div class="preset-tags">
          <span class="preset-tag">${escapeHtml(p.time_slot)}</span>
          <span class="preset-tag">${escapeHtml(p.concept)}</span>
          <span class="preset-tag">${escapeHtml(p.companion)}</span>
        </div>
        <strong>${escapeHtml(p.label)}</strong>
        <p>${escapeHtml(p.desc)}</p>
        <span class="preset-cta">1클릭 코스 생성 →</span>
      </button>
    `
    )
    .join("");

  presetGrid.querySelectorAll(".preset-card").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = data.presets[Number(btn.dataset.preset)];
      state.selected.sido = p.sido;
      state.selected.sigungu = p.sigungu;
      state.selected.time_slot = p.time_slot;
      state.selected.concept = p.concept;
      state.selected.companion = p.companion;
      syncPlannerSelectionsUI();
      runCourseGeneration();
    });
  });

  // Category stats
  const catGrid = document.getElementById("category-stat-grid");
  catGrid.innerHTML = (data.categories || [])
    .map(
      (c) => `
      <div class="cat-stat-card">
        <span>${CAT_ICONS[c.category] || "📍"} ${escapeHtml(c.category)}</span>
        <strong>${Number(c.count).toLocaleString()}건</strong>
      </div>
    `
    )
    .join("");
}

function updateSavedBadge(count) {
  document.getElementById("saved-count-badge").textContent = String(count);
}

/* ==================== Planner (Condition Input) ==================== */
function renderRegionSelectors(searchQuery = "") {
  if (!state.bootstrap) return;
  const regions = state.bootstrap.regions || [];
  const q = searchQuery.trim();

  // If user typed a search term matching a sigungu, auto-select that sido/sigungu view
  const sidoWrap = document.getElementById("sido-chips");
  sidoWrap.innerHTML = regions
    .map(
      (r) => `
      <button type="button" class="chip-btn ${r.sido === state.selected.sido ? "selected" : ""}" data-sido="${escapeHtml(r.sido)}">
        ${escapeHtml(r.sido)}
      </button>
    `
    )
    .join("");

  sidoWrap.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selected.sido = btn.dataset.sido;
      const reg = regions.find((r) => r.sido === state.selected.sido);
      state.selected.sigungu = reg?.sigungus?.[0]?.name || "";
      document.getElementById("region-search-input").value = "";
      renderRegionSelectors();
      updateSummaryBar();
    });
  });

  // Render sigungus
  const sigWrap = document.getElementById("sigungu-chips");
  let list = [];
  if (q) {
    // Global search across all sidos + sigungus!
    regions.forEach((r) => {
      r.sigungus.forEach((sg) => {
        if (sg.name.includes(q) || r.sido.includes(q) || `${r.sido} ${sg.name}`.includes(q)) {
          list.push({ sido: r.sido, name: sg.name, count: sg.count });
        }
      });
    });
    document.getElementById("sigungu-label").textContent = `'${q}' 검색 결과`;
    document.getElementById("sigungu-count-hint").textContent = `${list.length}개 지역`;
  } else {
    const reg = regions.find((r) => r.sido === state.selected.sido);
    list = (reg?.sigungus || []).map((sg) => ({ sido: reg.sido, name: sg.name, count: sg.count }));
    document.getElementById("sigungu-label").textContent = `${state.selected.sido} 세부 지역 (시/군/구)`;
    document.getElementById("sigungu-count-hint").textContent = `${list.length}개 지역`;
  }

  if (!list.length) {
    sigWrap.innerHTML = `<span style="font-size:13px;color:var(--muted);">일치하는 지역이 없습니다.</span>`;
    return;
  }

  sigWrap.innerHTML = list
    .map((sg) => {
      const isSel = sg.sido === state.selected.sido && sg.name === state.selected.sigungu;
      const label = q ? `${sg.sido} ${sg.name}` : sg.name;
      return `
        <button type="button" class="sig-chip ${isSel ? "selected" : ""}" data-sido="${escapeHtml(sg.sido)}" data-sig="${escapeHtml(sg.name)}">
          ${escapeHtml(label)} <small style="opacity:.7">(${sg.count.toLocaleString()})</small>
        </button>
      `;
    })
    .join("");

  sigWrap.querySelectorAll(".sig-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selected.sido = btn.dataset.sido;
      state.selected.sigungu = btn.dataset.sig;
      renderRegionSelectors(q);
      updateSummaryBar();
    });
  });
}

function syncPlannerSelectionsUI() {
  renderRegionSelectors();
  ["time", "concept", "companion"].forEach((key) => {
    const field = key === "time" ? "time_slot" : key;
    const container = document.getElementById(`${key}-options`);
    container.querySelectorAll(".option-card").forEach((c) => {
      c.classList.toggle("selected", c.dataset.value === state.selected[field]);
    });
  });
  document.getElementById("toggle-public-api").checked = state.selected.enable_public_api;
  updateSummaryBar();
}

function updateSummaryBar() {
  const s = state.selected;
  const reg = `${s.sido} ${s.sigungu}`.trim();
  document.getElementById("selected-summary-text").textContent =
    `${reg} · ${s.time_slot} · ${s.concept} · ${s.companion}`;
}

/* ==================== Course Generation (IA #3) ==================== */
let recentGeneratedStopIds = [];
let recentRegionKey = "";

async function runCourseGeneration(isRegenerate = false) {
  const overlay = document.getElementById("loading-overlay");
  const steps = Array.from(document.querySelectorAll("#loading-steps li"));
  steps.forEach((li, i) => {
    li.classList.remove("active", "done");
    if (i === 0) li.classList.add("active");
  });
  overlay.classList.remove("hidden");

  const regionKey = `${state.selected.sido}|${state.selected.sigungu}|${state.selected.concept}`;
  if (!isRegenerate || regionKey !== recentRegionKey) {
    recentGeneratedStopIds = [];
    recentRegionKey = regionKey;
  } else if (state.currentCourse?.stops?.length) {
    state.currentCourse.stops.forEach((s) => {
      if (s.id && !recentGeneratedStopIds.includes(s.id)) {
        recentGeneratedStopIds.push(s.id);
      }
    });
    if (recentGeneratedStopIds.length > 16) {
      recentGeneratedStopIds = recentGeneratedStopIds.slice(-12);
    }
  }

  // Smooth step progression so the backend pipeline feels transparent & crisp
  const t1 = setTimeout(() => {
    steps[0].classList.remove("active");
    steps[0].classList.add("done");
    steps[1].classList.add("active");
  }, 340);
  const t2 = setTimeout(() => {
    steps[1].classList.remove("active");
    steps[1].classList.add("done");
    steps[2].classList.add("active");
  }, 700);

  try {
    const payload = {
      ...state.selected,
      exclude_ids: isRegenerate ? recentGeneratedStopIds : [],
    };
    const [res] = await Promise.all([
      apiFetch("/api/courses/generate", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
      new Promise((r) => setTimeout(r, 950)),
    ]);

    clearTimeout(t1);
    clearTimeout(t2);
    overlay.classList.add("hidden");

    // Clear ?share= param if user generated a fresh course
    if (window.location.search.includes("share=")) {
      window.history.replaceState({}, "", "/");
    }
    document.getElementById("shared-banner").classList.add("hidden");

    state.currentCourse = res.course;
    resetFeedbackUI();
    renderCourseResult(res.course);
    switchView("result");
  } catch (err) {
    clearTimeout(t1);
    clearTimeout(t2);
    overlay.classList.add("hidden");
    showToast("코스 생성 중 오류가 발생했어요: " + err.message);
  }
}

async function openSharedCourse(courseId) {
  try {
    const res = await apiFetch(`/api/courses/${encodeURIComponent(courseId)}`);
    state.currentCourse = res.course;
    document.getElementById("shared-banner").classList.remove("hidden");
    resetFeedbackUI();
    renderCourseResult(res.course);
    switchView("result");
  } catch (err) {
    showToast("공유된 코스를 찾을 수 없습니다.");
  }
}

/* ==================== Course Result View (IA #4) ==================== */
function renderCourseResult(course) {
  document.getElementById("result-title").textContent = course.title;
  document.getElementById("result-companion-tip").textContent = course.companion_tip || "";

  document.getElementById("result-meta-pills").innerHTML = `
    <span class="meta-pill accent">${escapeHtml(course.region_display)}</span>
    <span class="meta-pill">${escapeHtml(course.time_slot)}</span>
    <span class="meta-pill">${escapeHtml(course.concept)}</span>
    <span class="meta-pill">${escapeHtml(course.companion)}</span>
  `;

  // Weather card
  const w = course.weather || {};
  const tempText = w.temperature !== null && w.temperature !== undefined ? `${w.temperature}°C ` : "";
  document.getElementById("result-weather-card").innerHTML = `
    <strong>${escapeHtml(w.icon || "🌤️")} ${tempText}${escapeHtml(w.label || "실시간 기상")}</strong>
    <span>${escapeHtml(w.tip || "")}</span>
  `;

  // Data provenance badges
  const providers = course.active_api_providers || [];
  let provHtml = `<span class="prov-badge master">검증 공공데이터 조합</span>`;
  if (providers.length > 0) {
    provHtml += providers.map((p) => `<span class="prov-badge">✓ ${escapeHtml(p)}</span>`).join("");
  }
  if (course.weather?.available) {
    provHtml += `<span class="prov-badge">✓ Open-Meteo 실시간 기상 API</span>`;
  } else if (course.public_api_used && !providers.length) {
    provHtml += `<span class="prov-badge">✓ 공공 API 백엔드 자동 연동</span>`;
  }
  document.getElementById("result-provenance").innerHTML = provHtml;

  // Save button state
  const saveBtn = document.getElementById("btn-save-course");
  saveBtn.textContent = course.is_saved ? "★ 일정함에 저장됨" : "☆ 일정함 저장";
  saveBtn.classList.toggle("btn-dark", Boolean(course.is_saved));
  saveBtn.classList.toggle("btn-outline", !course.is_saved);

  // Route summary
  const rs = course.route_summary || {};
  document.getElementById("route-summary-text").textContent =
    `총 ${rs.stop_count || 0}곳 · 이동 거리 ${rs.total_distance_km || 0}km · 예상 이동 ${rs.total_travel_minutes || 0}분`;

  renderTimeline(course);
  renderRouteMap(course);
}

function renderTimeline(course) {
  const list = document.getElementById("timeline-list");
  const stops = course.stops || [];

  list.innerHTML = stops
    .map((stop, idx) => {
      const isLiveApi = String(stop.source || "").startsWith("public_api");
      const displayCat = stop.is_cafe === 1 ? "카페" : stop.category;
      const displaySub = stop.is_cafe === 1 && stop.category === "식당" ? "카페 · 디저트" : (stop.sub_category || "");
      const icon = CAT_ICONS[displayCat] || "📍";
      const thumbHtml = stop.image
        ? `<img class="stop-thumb" src="${escapeHtml(stop.image)}" alt="${escapeHtml(stop.name)}" onerror="this.outerHTML='<div class=\\'stop-thumb-placeholder\\'>${icon}<span>${escapeHtml(displayCat)}</span></div>'" />`
        : `<div class="stop-thumb-placeholder">${icon}<span>${escapeHtml(displayCat)}</span></div>`;

      const { naverUrl } = buildMapUrls(stop);

      const connectorHtml = stop.next_segment
        ? `
          <div class="connector-row">
            <div class="connector-line"></div>
            <span class="connector-pill">↓ ${escapeHtml(stop.next_segment.label)}</span>
          </div>
        `
        : "";

      return `
        <article class="stop-card" id="stop-card-${idx}" data-index="${idx}">
          <div class="stop-top">
            <div class="stop-time-group">
              <span class="stop-num ${isLiveApi ? "api" : ""}">${idx + 1}</span>
              <span class="stop-time">${escapeHtml(stop.time)}</span>
              <span class="stop-role">${escapeHtml(stop.role_title)}</span>
            </div>
            <span class="source-tag ${isLiveApi ? "live" : ""}">
              ${isLiveApi ? "● " : ""}${escapeHtml(stop.source_label || "공공데이터 마스터")}
            </span>
          </div>

          <div class="stop-body">
            ${thumbHtml}
            <div class="stop-info">
              <h3 class="stop-name">${escapeHtml(stop.name)}</h3>
              <div class="stop-subcat">${escapeHtml(displayCat)} · ${escapeHtml(displaySub)}</div>
              <p class="stop-address">📍 ${escapeHtml(stop.address)}</p>
              ${stop.detail ? `<p class="stop-detail">${escapeHtml(stop.detail)}</p>` : ""}
              <div class="stop-reason">✓ ${escapeHtml(stop.recommend_reason || "")}</div>
            </div>
          </div>

          <div class="stop-footer">
            <div class="like-box">
              <span class="like-label">마음에 드나요?</span>
              <button type="button" class="like-btn yes ${stop.liked === true ? "active" : ""}" data-action="like-yes" data-index="${idx}">예</button>
              <button type="button" class="like-btn no" data-action="like-no" data-index="${idx}">아니오 · 교체</button>
            </div>
            <div class="stop-actions">
              <button type="button" class="btn btn-outline btn-sm" data-action="reserve" data-index="${idx}">예약 · 상세</button>
              <a class="btn btn-ghost btn-sm" href="${naverUrl}" data-ext-url="${naverUrl}">길찾기 ↗</a>
            </div>
          </div>
        </article>
        ${connectorHtml}
      `;
    })
    .join("");

  // Bind card actions
  list.querySelectorAll("[data-ext-url]").forEach((a) => {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      openExternalLink(a.dataset.extUrl);
    });
  });

  list.querySelectorAll("[data-action='like-yes']").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.index);
      state.currentCourse.stops[idx].liked = true;
      btn.classList.add("active");
      showToast(`'${state.currentCourse.stops[idx].name}' 일정을 확정했어요!`);
    });
  });

  list.querySelectorAll("[data-action='like-no']").forEach((btn) => {
    btn.addEventListener("click", () => {
      openSwapModal(Number(btn.dataset.index));
    });
  });

  list.querySelectorAll("[data-action='reserve']").forEach((btn) => {
    btn.addEventListener("click", () => {
      openReserveModal(Number(btn.dataset.index));
    });
  });
}

/* ==================== Interactive Route Map (SVG + Leaflet) ==================== */
function renderRouteMap(course) {
  renderSvgRouteMap(course);
  if (state.mapMode === "leaflet") {
    renderLeafletMap(course);
  }
}

function renderSvgRouteMap(course) {
  const wrap = document.getElementById("svg-route-map");
  const stops = course.stops || [];
  if (!stops.length) {
    wrap.innerHTML = "";
    return;
  }

  const W = 360;
  const H = 240;
  const padX = 54;
  const padY = 52;

  // Clean navigation flow layout: horizontal progression with real geographic Y-variation
  // Guarantees zero pin/label collisions even when consecutive stops are <200m apart!
  const lats = stops.map((s) => s.lat);
  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const spanLat = Math.max(maxLat - minLat, 0.002);

  const pts = stops.map((s, i) => {
    const t = stops.length === 1 ? 0.5 : i / (stops.length - 1);
    const x = Math.round(padX + t * (W - padX * 2));
    const normLat = (s.lat - minLat) / spanLat;
    // Blend geographic vertical position with gentle S-curve wave for clarity
    const wave = i % 2 === 0 ? -18 : 22;
    const rawY = H - padY - normLat * (H - padY * 2) * 0.55 + wave - 12;
    const y = Math.round(Math.max(46, Math.min(H - 50, rawY)));
    return { x, y, stop: s, idx: i };
  });

  // Build smooth curved path and non-overlapping segment distance badges
  let pathD = "";
  const segLabels = [];
  for (let i = 0; i < pts.length; i++) {
    if (i === 0) {
      pathD += `M ${pts[i].x} ${pts[i].y}`;
    } else {
      const p0 = pts[i - 1];
      const p1 = pts[i];
      const mx = Math.round((p0.x + p1.x) / 2);
      const my = Math.round((p0.y + p1.y) / 2) + (i % 2 === 0 ? 18 : -18);
      pathD += ` Q ${mx} ${my} ${p1.x} ${p1.y}`;
      if (p0.stop.next_segment) {
        const bx = Math.round(0.25 * p0.x + 0.5 * mx + 0.25 * p1.x);
        const by = Math.round(0.25 * p0.y + 0.5 * my + 0.25 * p1.y) + (i % 2 === 0 ? 12 : -12);
        segLabels.push({ x: bx, y: Math.max(18, Math.min(H - 14, by)), text: p0.stop.next_segment.distance_text });
      }
    }
  }

  const pinsHtml = pts
    .map((p) => {
      const isApi = String(p.stop.source || "").startsWith("public_api");
      const fill = isApi ? "#0E8A74" : "#B93C2B";
      const shortName = p.stop.name.length > 8 ? p.stop.name.slice(0, 8) + "…" : p.stop.name;
      const placeAbove = p.idx % 2 === 0 ? p.y > 70 : p.y > H - 68;
      const labelY = placeAbove ? p.y - 24 : p.y + 26;
      const boxW = 84;
      const boxX = Math.max(6, Math.min(W - boxW - 6, p.x - boxW / 2));
      const textX = boxX + boxW / 2;
      return `
        <g class="svg-pin" data-idx="${p.idx}" style="cursor:pointer">
          <circle cx="${p.x}" cy="${p.y}" r="18" fill="${fill}" opacity="0.14" />
          <circle cx="${p.x}" cy="${p.y}" r="12" fill="${fill}" stroke="#FFFFFF" stroke-width="2.5" />
          <text x="${p.x}" y="${p.y + 4}" text-anchor="middle" fill="#FFFFFF" font-size="11" font-weight="800">${p.idx + 1}</text>
          <rect x="${boxX}" y="${labelY - 11}" width="${boxW}" height="18" rx="6" fill="#FFFFFF" stroke="#E2DCD3" stroke-width="1" />
          <text x="${textX}" y="${labelY + 2}" text-anchor="middle" fill="#1B2230" font-size="10" font-weight="700">${escapeHtml(shortName)}</text>
        </g>
      `;
    })
    .join("");

  const segHtml = segLabels
    .map(
      (s) => `
      <rect x="${s.x - 22}" y="${s.y - 9}" width="44" height="15" rx="7" fill="#1B2230" opacity="0.82" />
      <text x="${s.x}" y="${s.y + 2}" text-anchor="middle" fill="#FFFFFF" font-size="9" font-weight="700">${escapeHtml(s.text)}</text>
    `
    )
    .join("");

  wrap.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="250" xmlns="http://www.w3.org/2000/svg">
      <rect width="${W}" height="${H}" fill="#EAF0F6" />
      <!-- Subtle map street grid -->
      <path d="M 0 65 L ${W} 45 M 0 185 L ${W} 160 M 115 0 L 145 ${H} M 265 0 L 235 ${H}" stroke="#FFFFFF" stroke-width="9" opacity="0.85" />
      <path d="M 0 120 L ${W} 135 M 55 0 L 40 ${H} M 310 0 L 325 ${H}" stroke="#FFFFFF" stroke-width="4" opacity="0.65" />
      <!-- Optimized route path -->
      <path d="${pathD}" fill="none" stroke="#294D77" stroke-width="3.6" stroke-dasharray="3 7" stroke-linecap="round" />
      ${segHtml}
      ${pinsHtml}
    </svg>
  `;

  wrap.querySelectorAll(".svg-pin").forEach((g) => {
    g.addEventListener("click", () => focusStopCard(Number(g.dataset.idx)));
  });
}

function renderLeafletMap(course) {
  const el = document.getElementById("leaflet-map");
  if (typeof window.L === "undefined") {
    el.innerHTML = `<div style="padding:36px 20px;text-align:center;color:var(--muted);font-size:13px;">오프라인 상태에서는 ‘동선 뷰’를 이용해 주세요.</div>`;
    return;
  }
  if (state.leafletMap) {
    state.leafletMap.remove();
    state.leafletMap = null;
  }
  const stops = course.stops || [];
  if (!stops.length) return;

  const map = L.map(el, { zoomControl: true });
  state.leafletMap = map;
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap contributors",
  }).addTo(map);

  const latlngs = [];
  stops.forEach((s, idx) => {
    const ll = [s.lat, s.lng];
    latlngs.push(ll);
    const isApi = String(s.source || "").startsWith("public_api");
    const icon = L.divIcon({
      className: "custom-pin",
      html: `<div style="width:28px;height:28px;border-radius:50%;background:${isApi ? "#0E8A74" : "#B93C2B"};color:#fff;font-weight:800;font-size:13px;display:grid;place-items:center;border:2.5px solid #fff;box-shadow:0 3px 10px rgba(0,0,0,0.28);">${idx + 1}</div>`,
      iconSize: [28, 28],
      iconAnchor: [14, 14],
    });
    const marker = L.marker(ll, { icon }).addTo(map);
    marker.bindPopup(`<strong>${idx + 1}. ${escapeHtml(s.name)}</strong><br/><small>${escapeHtml(s.time)} · ${escapeHtml(s.role_title)}</small>`);
    marker.on("click", () => focusStopCard(idx));
  });

  L.polyline(latlngs, {
    color: "#294D77",
    weight: 4,
    dashArray: "5, 9",
    opacity: 0.9,
  }).addTo(map);

  map.fitBounds(L.latLngBounds(latlngs).pad(0.25));
  setTimeout(() => map.invalidateSize(), 120);
}

function focusStopCard(idx) {
  document.querySelectorAll(".stop-card").forEach((c) => c.classList.remove("highlighted"));
  const card = document.getElementById(`stop-card-${idx}`);
  if (card) {
    card.classList.add("highlighted");
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => card.classList.remove("highlighted"), 2200);
  }
}

/* ==================== Place Swap Modal (IA #5 + Exception #1) ==================== */
async function openSwapModal(slotIndex) {
  const course = state.currentCourse;
  if (!course) return;
  const stop = course.stops[slotIndex];

  state.swapContext = { slotIndex, alternatives: [], selectedPlace: null };
  document.getElementById("swap-slot-kicker").textContent = `${stop.time} ${stop.role_title}`;
  document.getElementById("swap-current-name").textContent = `현재: ${stop.name}`;
  document.getElementById("swap-list").innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);">같은 권역의 대안 장소를 찾고 있어요...</div>`;
  document.getElementById("swap-fallback-alert").classList.add("hidden");
  document.getElementById("btn-confirm-swap").disabled = true;

  openModal("modal-swap");

  try {
    const res = await apiFetch(`/api/courses/${encodeURIComponent(course.course_id)}/alternatives`, {
      method: "POST",
      body: JSON.stringify({ slot_index: slotIndex }),
    });

    const badge = document.getElementById("swap-radius-badge");
    badge.textContent = res.radius_label || "1km 동일 권역";
    badge.classList.toggle("expanded", Boolean(res.expanded));

    if (res.expanded && res.notice) {
      const alertBox = document.getElementById("swap-fallback-alert");
      alertBox.textContent = "💡 " + res.notice;
      alertBox.classList.remove("hidden");
    }

    const alts = res.alternatives || [];
    state.swapContext.alternatives = alts;

    if (!alts.length) {
      document.getElementById("swap-list").innerHTML = `<div style="padding:20px;text-align:center;color:var(--muted);">대체 가능한 장소가 없습니다.</div>`;
      return;
    }

    document.getElementById("swap-list").innerHTML = alts
      .map((p, idx) => {
        const isApi = String(p.source || "").startsWith("public_api");
        return `
          <button type="button" class="swap-option" data-alt="${idx}">
            <div class="swap-opt-top">
              <span class="swap-match ${isApi ? "api" : ""}">${escapeHtml(p.match_badge || p.category)}</span>
              <span class="swap-dist">이전 장소에서 ${p.distance_km}km</span>
            </div>
            <strong>${escapeHtml(p.name)}</strong>
            <p>${escapeHtml(p.category)} · ${escapeHtml(p.sub_category || "")} | ${escapeHtml(p.address)}</p>
            ${p.detail ? `<p style="margin-top:3px;color:var(--ink-2);">${escapeHtml(p.detail.slice(0, 80))}</p>` : ""}
          </button>
        `;
      })
      .join("");

    document.querySelectorAll(".swap-option").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".swap-option").forEach((b) => b.classList.remove("selected"));
        btn.classList.add("selected");
        state.swapContext.selectedPlace = alts[Number(btn.dataset.alt)];
        document.getElementById("btn-confirm-swap").disabled = false;
      });
    });
  } catch (err) {
    document.getElementById("swap-list").innerHTML = `<div style="padding:20px;color:var(--accent);">대체 장소 조회 오류: ${escapeHtml(err.message)}</div>`;
  }
}

async function confirmPlaceSwap() {
  const { slotIndex, selectedPlace } = state.swapContext;
  if (!selectedPlace || !state.currentCourse) return;

  try {
    const res = await apiFetch(`/api/courses/${encodeURIComponent(state.currentCourse.course_id)}/swap`, {
      method: "POST",
      body: JSON.stringify({ slot_index: slotIndex, place: selectedPlace }),
    });
    state.currentCourse = res.course;
    closeModal("modal-swap");
    renderCourseResult(res.course);
    focusStopCard(slotIndex);
    showToast(`'${selectedPlace.name}'(으)로 일정을 교체하고 동선을 재계산했어요!`);
  } catch (err) {
    showToast("장소 교체 실패: " + err.message);
  }
}

/* ==================== Reservation Modal (IA #6 + Exception #2) ==================== */
function openReserveModal(slotIndex) {
  const stop = state.currentCourse?.stops?.[slotIndex];
  if (!stop) return;

  document.getElementById("reserve-place-name").textContent = stop.name;
  const body = document.getElementById("reserve-body");

  const { query, naverUrl, kakaoUrl, naverBookingUrl } = buildMapUrls(stop);

  const hasDirectLink = Boolean(stop.url) || Boolean(stop.phone);

  if (hasDirectLink) {
    body.innerHTML = `
      <p style="margin:0 0 10px;font-size:13.5px;color:var(--ink-2);">
        📍 ${escapeHtml(stop.address)}<br/>
        ${stop.detail ? `<span style="color:var(--muted);">${escapeHtml(stop.detail)}</span>` : ""}
      </p>
      <div class="reserve-actions">
        ${stop.url ? `<a class="btn btn-primary btn-full" href="${escapeHtml(stop.url)}" data-ext-url="${escapeHtml(stop.url)}">공식 홈페이지 · 예매 열기 ↗</a>` : ""}
        ${stop.phone ? `<a class="btn btn-dark btn-full" href="tel:${escapeHtml(stop.phone)}">📞 전화 연결 (${escapeHtml(stop.phone)})</a>` : ""}
        <a class="btn btn-outline btn-full" href="${naverUrl}" data-ext-url="${naverUrl}">네이버 지도에서 영업시간·리뷰 확인 ↗</a>
        <a class="btn btn-outline btn-full" href="${naverBookingUrl}" data-ext-url="${naverBookingUrl}">네이버 예약 · 상세 검색 ↗</a>
        <a class="btn btn-outline btn-full" href="${kakaoUrl}" data-ext-url="${kakaoUrl}">카카오맵에서 위치 확인 ↗</a>
        <button type="button" class="btn btn-ghost btn-full" id="btn-copy-place-query">📋 장소명 · 주소 복사 (${escapeHtml(query)})</button>
      </div>
    `;
  } else {
    // Exact IA Exception #2: "정보 업데이트 중" + 공공데이터 최신 정보 재확인 유도
    body.innerHTML = `
      <div class="update-alert-box">
        <strong>ℹ️ 제휴 예약 링크 정보 업데이트 중</strong>
        <p>
          현재 공공데이터에 직접 예약 URL이 등록되지 않았거나 업데이트 중인 장소입니다.
          공공데이터 최신 상태를 다시 확인하거나 네이버 예약·지도에서 실시간 영업 및 예약을 진행해 주세요.
        </p>
      </div>
      <p style="margin:0 0 10px;font-size:13px;color:var(--ink-2);">📍 ${escapeHtml(stop.address)}</p>
      <div id="refresh-status-msg" class="hidden" style="margin-bottom:10px;font-size:12.5px;color:var(--teal);font-weight:700;"></div>
      <div class="reserve-actions">
        <button type="button" class="btn btn-primary btn-full" id="btn-refresh-public-place">🔄 공공데이터 최신 정보 다시 확인</button>
        <a class="btn btn-dark btn-full" href="${naverBookingUrl}" data-ext-url="${naverBookingUrl}">네이버 예약 · 영업정보 바로가기 ↗</a>
        <a class="btn btn-outline btn-full" href="${naverUrl}" data-ext-url="${naverUrl}">네이버 지도에서 위치·리뷰 보기 ↗</a>
        <a class="btn btn-outline btn-full" href="${kakaoUrl}" data-ext-url="${kakaoUrl}">카카오맵에서 바로 보기 ↗</a>
        <button type="button" class="btn btn-ghost btn-full" id="btn-copy-place-query">📋 장소명 · 주소 복사 (${escapeHtml(query)})</button>
      </div>
    `;

    document.getElementById("btn-refresh-public-place").addEventListener("click", async () => {
      const msgEl = document.getElementById("refresh-status-msg");
      msgEl.textContent = "공공데이터 API 최신 상태를 조회 중입니다...";
      msgEl.classList.remove("hidden");
      try {
        const res = await apiFetch("/api/places/refresh", {
          method: "POST",
          body: JSON.stringify({ sido: stop.sido, sigungu: stop.sigungu, name: stop.name }),
        });
        msgEl.textContent = `✓ [${res.checked_at}] ${res.message}`;
      } catch (e) {
        msgEl.textContent = "최신 정보 조회에 실패했습니다. 아래 지도 앱 링크를 이용해 주세요.";
      }
    });
  }

  body.querySelectorAll("[data-ext-url]").forEach((a) => {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      openExternalLink(a.dataset.extUrl);
    });
  });

  document.getElementById("btn-copy-place-query")?.addEventListener("click", () => {
    copyText(`${stop.name} (${stop.address})`, "장소명과 주소를 클립보드에 복사했어요!");
  });

  openModal("modal-reserve");
}

/* ==================== Save & Share (IA #7 + Exception #3) ==================== */
async function toggleSaveCurrentCourse() {
  const course = state.currentCourse;
  if (!course) return;
  const nextSave = !course.is_saved;
  try {
    await apiFetch(`/api/courses/${encodeURIComponent(course.course_id)}/save`, {
      method: "POST",
      body: JSON.stringify({ save: nextSave }),
    });
    course.is_saved = nextSave;
    renderCourseResult(course);
    showToast(nextSave ? "내 일정함에 코스를 저장했어요!" : "일정함에서 저장을 해제했어요.");
    const m = await apiFetch("/api/metrics");
    updateSavedBadge(m.courses_saved || 0);
  } catch (err) {
    showToast("저장 실패: " + err.message);
  }
}

async function openShareModal() {
  const course = state.currentCourse;
  if (!course) return;

  const shareUrl = `${window.location.origin}/?share=${course.course_id}`;
  document.getElementById("share-url-input").value = shareUrl;

  const lines = [
    `🧭 [데이트 내비게이션] ${course.title}`,
    `📌 ${course.region_display} · ${course.time_slot} · ${course.concept} · ${course.companion}`,
    `🚶 총 ${course.route_summary?.stop_count || 0}곳 · 이동 ${course.route_summary?.total_distance_km || 0}km`,
    "",
    ...(course.stops || []).map(
      (s, i) => `${i + 1}. [${s.time}] ${s.name} (${s.category})\n   📍 ${s.address}`
    ),
    "",
    `👉 웹에서 바로 보기 (비로그인 가능): ${shareUrl}`,
  ];
  document.getElementById("share-text-preview").value = lines.join("\n");
  openModal("modal-share");

  // Log share intent
  apiFetch(`/api/courses/${encodeURIComponent(course.course_id)}/share`, { method: "POST" }).catch(() => {});
}

async function copyText(text, successMsg) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(successMsg);
  } catch {
    showToast("복사 권한이 없어 텍스트를 직접 선택해 복사해 주세요.");
  }
}

/* ==================== Feedback (IA #8) ==================== */
function resetFeedbackUI() {
  state.feedback = { rating: 0, tags: new Set(), submittedForCourse: null };
  document.querySelectorAll(".star-btn").forEach((b) => b.classList.remove("active"));
  document.getElementById("star-label").textContent = STAR_LABELS[0];
  document.querySelectorAll(".fb-tag").forEach((b) => b.classList.remove("selected"));
  document.getElementById("fb-comment").value = "";
  document.getElementById("fb-done-msg").classList.add("hidden");
  document.getElementById("btn-submit-feedback").disabled = false;
}

async function submitFeedback() {
  if (!state.currentCourse) return;
  if (state.feedback.rating === 0) {
    showToast("별점을 먼저 선택해 주세요!");
    return;
  }
  const c = state.currentCourse;
  try {
    await apiFetch("/api/feedback", {
      method: "POST",
      body: JSON.stringify({
        course_id: c.course_id,
        rating: state.feedback.rating,
        tags: Array.from(state.feedback.tags),
        comment: document.getElementById("fb-comment").value,
        sido: c.sido,
        sigungu: c.sigungu,
        concept: c.concept,
      }),
    });
    document.getElementById("fb-done-msg").classList.remove("hidden");
    document.getElementById("btn-submit-feedback").disabled = true;
    showToast("소중한 만족도 평가가 핵심 지표에 반영되었습니다!");
  } catch (err) {
    showToast("평가 저장 실패: " + err.message);
  }
}

/* ==================== Saved Courses View ==================== */
async function loadSavedCourses() {
  const wrap = document.getElementById("saved-list");
  wrap.innerHTML = `<div class="empty-state">일정함을 불러오는 중...</div>`;
  try {
    const res = await apiFetch("/api/courses/saved");
    const items = res.courses || [];
    updateSavedBadge(items.length);

    if (!items.length) {
      wrap.innerHTML = `
        <div class="empty-state">
          <strong>아직 저장한 데이트 코스가 없어요</strong>
          <p style="margin:6px 0 16px;">마음에 드는 코스를 만들고 ‘일정함 저장’을 눌러 보관해 보세요.</p>
          <button type="button" class="btn btn-primary" id="btn-empty-make">코스 만들기 시작</button>
        </div>
      `;
      document.getElementById("btn-empty-make")?.addEventListener("click", () => switchView("planner"));
      return;
    }

    wrap.innerHTML = items
      .map(
        (c) => `
        <article class="saved-card">
          <div class="preset-tags">
            <span class="preset-tag">${escapeHtml(c.region_display)}</span>
            <span class="preset-tag">${escapeHtml(c.time_slot)}</span>
            <span class="preset-tag">${escapeHtml(c.concept)}</span>
            <span class="preset-tag">${escapeHtml(c.companion)}</span>
          </div>
          <h3>${escapeHtml(c.title)}</h3>
          <div class="saved-stops-preview">
            ${(c.stop_names || []).map((n, i) => `${i + 1}. ${escapeHtml(n)}`).join("<br/>")}
          </div>
          <div class="saved-card-foot">
            <small style="color:var(--muted);">총 ${c.total_distance_km}km · ${escapeHtml(c.created_at.slice(0, 16))}</small>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn btn-outline btn-sm" data-del-course="${escapeHtml(c.course_id)}">삭제</button>
              <button type="button" class="btn btn-primary btn-sm" data-open-course="${escapeHtml(c.course_id)}">열기</button>
            </div>
          </div>
        </article>
      `
      )
      .join("");

    wrap.querySelectorAll("[data-open-course]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const resC = await apiFetch(`/api/courses/${encodeURIComponent(btn.dataset.openCourse)}`);
        state.currentCourse = resC.course;
        document.getElementById("shared-banner").classList.add("hidden");
        resetFeedbackUI();
        renderCourseResult(resC.course);
        switchView("result");
      });
    });

    wrap.querySelectorAll("[data-del-course]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiFetch(`/api/courses/${encodeURIComponent(btn.dataset.delCourse)}`, { method: "DELETE" });
        showToast("일정함에서 삭제했습니다.");
        loadSavedCourses();
      });
    });
  } catch (err) {
    wrap.innerHTML = `<div class="empty-state">불러오기 실패: ${escapeHtml(err.message)}</div>`;
  }
}

/* ==================== Key Metrics Dashboard ==================== */
async function loadMetrics() {
  try {
    const m = await apiFetch("/api/metrics");
    updateSavedBadge(m.courses_saved || 0);

    document.getElementById("kpi-grid").innerHTML = `
      <div class="kpi-card highlight">
        <span>평균 코스 만족도</span>
        <strong>${m.feedback_count ? `${m.avg_rating} / 5.0` : "집계 대기"}</strong>
      </div>
      <div class="kpi-card">
        <span>누적 코스 생성 수</span>
        <strong>${m.courses_generated}건</strong>
      </div>
      <div class="kpi-card">
        <span>일정함 저장 수</span>
        <strong>${m.courses_saved}건</strong>
      </div>
      <div class="kpi-card">
        <span>링크 · 카톡 공유 수</span>
        <strong>${m.courses_shared}회</strong>
      </div>
      <div class="kpi-card">
        <span>장소 교체 인터랙션</span>
        <strong>${m.places_swapped}회</strong>
      </div>
      <div class="kpi-card">
        <span>공공 API 정상 응답</span>
        <strong>${m.public_api_calls_ok}회</strong>
      </div>
    `;

    const tagsEl = document.getElementById("metrics-tags-list");
    const tags = m.top_tags || [];
    if (!tags.length) {
      tagsEl.innerHTML = `<p style="color:var(--muted);font-size:13px;">아직 수집된 피드백 태그가 없습니다. 코스 결과 하단에서 별점과 태그를 남겨보세요!</p>`;
    } else {
      const maxCnt = Math.max(...tags.map((t) => t.count), 1);
      tagsEl.innerHTML = tags
        .map(
          (t) => `
          <div class="tag-bar-row">
            <div class="tag-bar-label">
              <span>${escapeHtml(t.tag)}</span>
              <span>${t.count}회</span>
            </div>
            <div class="tag-bar-track">
              <div class="tag-bar-fill" style="width:${Math.round((t.count / maxCnt) * 100)}%"></div>
            </div>
          </div>
        `
        )
        .join("");
    }

    const revEl = document.getElementById("metrics-reviews-list");
    const reviews = m.recent_reviews || [];
    if (!reviews.length) {
      revEl.innerHTML = `<p style="color:var(--muted);font-size:13px;">아직 등록된 테스트 후기가 없습니다.</p>`;
    } else {
      revEl.innerHTML = reviews
        .map(
          (r) => `
          <div class="review-item">
            <div class="review-top">
              <span class="review-stars">${"★".repeat(r.rating)}${"☆".repeat(5 - r.rating)}</span>
              <small style="color:var(--muted);">${escapeHtml(r.region)} · ${escapeHtml(r.concept)} · ${escapeHtml(r.created_at.slice(0, 16))}</small>
            </div>
            ${r.tags.length ? `<div style="margin-bottom:4px;font-size:11.5px;color:var(--accent);font-weight:700;">#${r.tags.map(escapeHtml).join("  #")}</div>` : ""}
            <div>${escapeHtml(r.comment || "(코멘트 없음)")}</div>
          </div>
        `
        )
        .join("");
    }
  } catch (err) {
    showToast("핵심 지표 조회 실패: " + err.message);
  }
}

/* ==================== Public API Center Modal ==================== */
async function openPublicApiModal() {
  openModal("modal-api");
  document.getElementById("api-test-output").classList.add("hidden");
  await refreshApiStatusUI();
}

async function refreshApiStatusUI() {
  try {
    const status = await apiFetch("/api/public-api/status");
    const db = status.db_status || {};
    const cards = [
      {
        title: `클라우드 DB · ${db.provider || "Supabase PostgreSQL"}`,
        ready: db.mode === "cloud" && db.connected,
        badge: db.mode === "cloud" && db.connected
          ? "Supabase 실시간 연결됨"
          : (db.mode === "cloud_error" ? "Supabase 테이블/키 확인 필요" : "로컬 폴백 (환경변수 설정 시 자동 전환)"),
        desc: db.message || "코스 저장, 비로그인 공유 링크, 만족도 평가 및 핵심 지표가 Supabase PostgreSQL에 영구 저장됩니다.",
      },
      {
        title: status.seoul_api.name,
        ready: true,
        badge: status.seoul_api.using_sample_key ? "기본 sample 키 활성화" : "사용자 키 활성화",
        desc: status.seoul_api.description,
      },
      {
        title: status.weather_api.name,
        ready: true,
        badge: "키 불필요 · 즉시 사용 가능",
        desc: status.weather_api.description,
      },
      {
        title: status.tour_api.name,
        ready: status.tour_api.configured,
        badge: status.tour_api.configured ? `인증키 연결됨 (${status.tour_api.key_preview})` : "선택 입력 (미설정 시 검증 공공DB 사용)",
        desc: status.tour_api.description,
      },
    ];

    document.getElementById("api-provider-cards").innerHTML = cards
      .map(
        (c) => `
        <div class="api-card">
          <span class="api-card-status ${c.ready ? "ready" : "wait"}">${escapeHtml(c.badge)}</span>
          <strong>${escapeHtml(c.title)}</strong>
          <p>${escapeHtml(c.desc)}</p>
        </div>
      `
      )
      .join("");

    const logs = status.recent_logs || [];
    const logsEl = document.getElementById("api-logs-table");
    if (!logs.length) {
      logsEl.innerHTML = `<p style="font-size:12.5px;color:var(--muted);">아직 공공 API 호출 기록이 없습니다. 아래 ‘실시간 연결 테스트’를 눌러보세요.</p>`;
    } else {
      logsEl.innerHTML = logs
        .map(
          (l) => `
          <div class="api-log-row">
            <div>
              <span class="${l.status === "OK" ? "log-ok" : "log-err"}">[${escapeHtml(l.status)}]</span>
              <strong>${escapeHtml(l.provider)}</strong> · <code>${escapeHtml(l.endpoint)}</code>
            </div>
            <div style="color:var(--muted);">
              ${l.item_count}건 · ${l.elapsed_ms}ms · ${escapeHtml(l.created_at.slice(11))}
            </div>
          </div>
        `
        )
        .join("");
    }
  } catch (err) {
    showToast("공공 API 상태를 불러오지 못했습니다.");
  }
}

async function savePublicApiKeys() {
  const tourKey = document.getElementById("input-tour-key").value.trim();
  const seoulKey = document.getElementById("input-seoul-key").value.trim();
  const payload = {};
  if (tourKey) payload.tour_api_key = tourKey;
  if (seoulKey) payload.seoul_api_key = seoulKey;
  try {
    await apiFetch("/api/public-api/config", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showToast("공공 API 인증키를 저장했습니다!");
    await refreshApiStatusUI();
  } catch (err) {
    showToast("저장 실패: " + err.message);
  }
}

async function testPublicApiLive() {
  const out = document.getElementById("api-test-output");
  out.classList.remove("hidden");
  out.textContent = "실시간 공공 API(기상 · 서울 문화행사 · TourAPI)를 호출하고 있습니다...";

  try {
    const res = await apiFetch("/api/public-api/test", {
      method: "POST",
      body: JSON.stringify({
        sido: state.selected.sido || "서울",
        sigungu: state.selected.sigungu || "종로구",
      }),
    });

    const lines = [
      `📍 테스트 지역: ${res.region}`,
      `🌤️ 실시간 기상 API: ${res.weather.available ? `${res.weather.icon} ${res.weather.temperature}°C ${res.weather.label}` : "오프라인/연결 대기 (마스터 DB 폴백)"}`,
      `🎭 서울 열린데이터 광장 API: ${res.seoul_events_count}건 수신`,
      ...(res.seoul_events_sample || []).map((e) => `   - ${e.name} (${e.sigungu})`),
      `🏛️ 공공데이터포털 TourAPI: ${res.tour_places_count}건 수신`,
      ...(res.tour_places_sample || []).map((t) => `   - ${t.name} (${t.sub_category})`),
    ];
    out.textContent = lines.join("\n");
    await refreshApiStatusUI();
  } catch (err) {
    out.textContent = "테스트 오류: " + err.message;
  }
}

/* ==================== Bind Static Events ==================== */
function bindStaticEvents() {
  document.getElementById("btn-brand-home").addEventListener("click", () => switchView("home"));
  document.querySelectorAll(".nav-tab").forEach((tab) => {
    tab.addEventListener("click", () => switchView(tab.dataset.view));
  });

  document.getElementById("btn-start-planner").addEventListener("click", () => switchView("planner"));
  document.getElementById("btn-hero-api").addEventListener("click", openPublicApiModal);
  document.getElementById("btn-open-api").addEventListener("click", openPublicApiModal);
  document.getElementById("btn-saved-new").addEventListener("click", () => switchView("planner"));
  document.getElementById("btn-shared-make-mine").addEventListener("click", () => switchView("planner"));
  document.getElementById("btn-back-planner").addEventListener("click", () => switchView("planner"));
  document.getElementById("btn-regenerate").addEventListener("click", () => runCourseGeneration(true));
  document.getElementById("btn-save-course").addEventListener("click", toggleSaveCurrentCourse);
  document.getElementById("btn-share-course").addEventListener("click", openShareModal);
  document.getElementById("btn-refresh-metrics").addEventListener("click", loadMetrics);

  // Region quick search
  document.getElementById("region-search-input").addEventListener("input", (e) => {
    renderRegionSelectors(e.target.value);
  });

  // Planner option cards
  ["time", "concept", "companion"].forEach((key) => {
    const field = key === "time" ? "time_slot" : key;
    const container = document.getElementById(`${key}-options`);
    container.querySelectorAll(".option-card").forEach((card) => {
      card.addEventListener("click", () => {
        container.querySelectorAll(".option-card").forEach((c) => c.classList.remove("selected"));
        card.classList.add("selected");
        state.selected[field] = card.dataset.value;
        updateSummaryBar();
      });
    });
  });

  document.getElementById("toggle-public-api").addEventListener("change", (e) => {
    state.selected.enable_public_api = e.target.checked;
  });

  document.getElementById("btn-generate-course").addEventListener("click", () => runCourseGeneration(false));

  // Map mode toggle
  document.getElementById("btn-map-svg").addEventListener("click", () => {
    state.mapMode = "svg";
    document.getElementById("btn-map-svg").classList.add("active");
    document.getElementById("btn-map-leaflet").classList.remove("active");
    document.getElementById("svg-route-map").classList.remove("hidden");
    document.getElementById("leaflet-map").classList.add("hidden");
  });

  document.getElementById("btn-map-leaflet").addEventListener("click", () => {
    state.mapMode = "leaflet";
    document.getElementById("btn-map-leaflet").classList.add("active");
    document.getElementById("btn-map-svg").classList.remove("active");
    document.getElementById("svg-route-map").classList.add("hidden");
    document.getElementById("leaflet-map").classList.remove("hidden");
    if (state.currentCourse) renderLeafletMap(state.currentCourse);
  });

  // Swap confirm
  document.getElementById("btn-confirm-swap").addEventListener("click", confirmPlaceSwap);

  // Share copies
  document.getElementById("btn-copy-share-url").addEventListener("click", () => {
    copyText(document.getElementById("share-url-input").value, "공유 링크를 클립보드에 복사했어요!");
  });
  document.getElementById("btn-copy-kakao-text").addEventListener("click", () => {
    copyText(document.getElementById("share-text-preview").value, "카카오톡 공유용 일정 텍스트를 복사했어요!");
  });

  // Feedback stars & tags
  document.querySelectorAll(".star-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const val = Number(btn.dataset.star);
      state.feedback.rating = val;
      document.querySelectorAll(".star-btn").forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.star) <= val);
      });
      document.getElementById("star-label").textContent = STAR_LABELS[val];
    });
  });

  document.querySelectorAll(".fb-tag").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tag = btn.dataset.tag;
      if (state.feedback.tags.has(tag)) {
        state.feedback.tags.delete(tag);
        btn.classList.remove("selected");
      } else {
        state.feedback.tags.add(tag);
        btn.classList.add("selected");
      }
    });
  });

  document.getElementById("btn-submit-feedback").addEventListener("click", submitFeedback);

  // Public API config & test
  document.getElementById("btn-save-api-keys")?.addEventListener("click", savePublicApiKeys);
  document.getElementById("btn-test-api")?.addEventListener("click", testPublicApiLive);

  // Modal close buttons & backdrop click
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });
  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeModal(backdrop.id);
    });
  });
}

document.addEventListener("DOMContentLoaded", initApp);
