/* TwinDrive web demo: static pages over data/summary.js (numbers) and data/scenes/*.js (images, LiDAR, boxes). */
(function () {
  "use strict";
  const S = TD.summary;
  const $ = (sel, el = document) => el.querySelector(sel);
  const app = $("#app");

  // ---------- formatting ----------
  const f = (x, d = 3) =>
    x == null || Number.isNaN(x) ? "–" : Number(x).toFixed(d);
  const n = (x) =>
    x == null
      ? "–"
      : Math.round(x)
          .toString()
          .replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const pct = (x, d = 1) => (x == null ? "–" : Number(x).toFixed(d) + "%");
  const esc = (s) =>
    String(s).replace(
      /[&<>"]/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c],
    );
  const short = (s) => s.replace("scene-", "");
  // secondary explanations stay hidden behind an (i) button; native <details> keeps it keyboard-accessible
  const info = (t) =>
    `<details class="info"><summary aria-label="Xem giải thích" title="Xem giải thích">i</summary><div class="pop">${t}</div></details>`;
  const head = (tag, t, more) =>
    `<div class="sec-h"><${tag}>${t}</${tag}>${more ? info(more) : ""}</div>`;
  const pageHead = (t, lead, more) =>
    `<div class="page-head">${head("h1", t, more)}${lead ? `<p>${lead}</p>` : ""}</div>`;
  const closeInfo = (keep) =>
    document.querySelectorAll("details.info[open]").forEach((d) => {
      if (!d.contains(keep)) d.open = false;
    });
  document.addEventListener("click", (e) => closeInfo(e.target));
  document.addEventListener("scroll", () => closeInfo(null), true);
  // popup is position:fixed so tables (overflow-x) and image panels don't clip it; place it under the (i), flip up near the bottom
  document.addEventListener(
    "toggle",
    (e) => {
      const d = e.target;
      if (!d.matches || !d.matches("details.info") || !d.open) return;
      const r = d.firstElementChild.getBoundingClientRect(),
        p = d.lastElementChild;
      p.style.left = `${Math.max(8, Math.min(r.left - 8, innerWidth - p.offsetWidth - 8))}px`;
      const below = r.bottom + 6;
      p.style.top = `${below + p.offsetHeight > innerHeight ? Math.max(8, r.top - 6 - p.offsetHeight) : below}px`;
    },
    true,
  );
  const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;

  const CLS = {
    car: "Ô tô",
    truck: "Xe tải",
    bus: "Xe buýt",
    pedestrian: "Người đi bộ",
    motorcycle: "Xe máy",
    bicycle: "Xe đạp",
    traffic_cone: "Cọc tiêu",
    barrier: "Rào chắn",
  };
  const HIDDEN = ["bicycle"]; // chỉ 15 vật, AP quá nhiễu để đọc; mAP vẫn tính cả lớp này
  const GROUP = [
    ["Xe", "#16a34a"],
    ["Người", "#ea8a00"],
    ["Vật nguy hiểm chèn thêm", "#db2777"],
    ["Vật khác", "#0891b2"],
  ];
  const LOC = {
    "singapore-onenorth": "Singapore, One North",
    "singapore-queenstown": "Singapore, Queenstown",
    "singapore-hollandvillage": "Singapore, Holland Village",
    "boston-seaport": "Boston, Seaport",
  };
  const DIMS = {
    weather: {
      label: "Thời tiết",
      def: "clear",
      opts: {
        clear: "Trời quang",
        rain: "Mưa",
        fog: "Sương mù",
        night: "Ban đêm",
        glare: "Chói nắng",
      },
    },
    hazard: {
      label: "Tình huống",
      def: "none",
      opts: {
        none: "Không chèn",
        static_car: "Xe hỏng trong làn",
        debris: "Thùng carton rơi",
        ped_dart: "Người lao ra đường",
      },
    },
    rig: {
      label: "Góc camera",
      def: "nuscenes",
      opts: {
        nuscenes: "Rig gốc nuScenes",
        yaw10_up30: "Lệch 10°, cao thêm 30 cm",
      },
    },
    map: {
      label: "Bản đồ CARLA",
      def: "town10",
      opts: { town10: "Town10", town12: "Town12" },
    },
  };
  const ICON = {
    clear: "☀️",
    rain: "🌧️",
    fog: "🌫️",
    night: "🌙",
    glare: "🔆",
    none: "🛣️",
    static_car: "🚗",
    debris: "📦",
    ped_dart: "🚶",
    nuscenes: "📷",
    yaw10_up30: "↗️",
    town10: "🏙️",
    town12: "⛰️",
  };
  const CORR = {
    motion_blur: "Mờ chuyển động",
    beam_missing: "Mất tia LiDAR",
    fog: "Sương mù (LiDAR)",
    cross_sensor: "Đổi sang LiDAR ít tia",
  };
  const SEV = { light: "nhẹ", moderate: "vừa", heavy: "nặng" };
  const HZ = {
    static_car: "Xe hỏng",
    debris: "Thùng carton",
    ped_dart: "Người lao ra",
  };

  const sceneNames = Object.keys(S.scenes).sort();
  const nightScenes = new Set(
    sceneNames.filter((s) => S.scenes[s].variants === 9),
  ); // night scenes have no night/glare variants
  const det = S.detector;

  function spearman(a, b) {
    const rank = (v) => {
      const o = v.map((x, i) => [x, i]).sort((p, q) => p[0] - q[0]);
      const r = [];
      o.forEach(([, i], k) => (r[i] = k + 1));
      return r;
    };
    const ra = rank(a),
      rb = rank(b),
      m = a.length;
    return (
      1 -
      (6 * ra.reduce((s, r, i) => s + (r - rb[i]) ** 2, 0)) / (m * (m * m - 1))
    );
  }
  const roboCells = [];
  for (const c in S.robo3d)
    for (const s in S.robo3d[c]) roboCells.push({ c, s, ...S.robo3d[c][s] });
  const rho = spearman(
    roboCells.map((x) => x.mAP_real),
    roboCells.map((x) => x.mAP_sim),
  );
  const totals = { variants: 0, frames: 0 };
  for (const s of sceneNames) {
    totals.variants += S.scenes[s].variants;
    totals.frames += S.scenes[s].frames;
  }

  // ---------- routing ----------
  const pages = {
    "tong-quan": overview,
    "kham-pha": explore,
    "danh-gia": scorecard,
    "vi-sao": gap,
    "phuong-phap": method,
    qa: qaPage,
  };
  let cleanup = null;
  function route() {
    const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
    const page = pages[path] ? path : "tong-quan";
    document
      .querySelectorAll("#nav a")
      .forEach((a) => a.classList.toggle("active", a.dataset.page === page));
    if (cleanup) {
      cleanup();
      cleanup = null;
    }
    app.innerHTML = "";
    pages[page](new URLSearchParams(query || ""));
    if (!query) window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);

  const html = (s) => {
    app.insertAdjacentHTML("beforeend", s);
    return app.lastElementChild;
  };

  // ---------- 1. overview ----------
  function overview() {
    const a = det.all;
    html(`<section class="hero">
      <div>
        <h1>Dựng lại cảnh lái xe thật trong mô phỏng, rồi đo xem bản sao giống thật đến đâu</h1>
        <div class="lead">10 đoạn lái xe thật của nuScenes, dựng lại trong CARLA, thêm biến thể và tự gán nhãn.
        ${info("Mỗi đoạn dài 20 giây, có camera, LiDAR, radar và nhãn 3D. Bản sao được sinh thêm biến thể thời tiết, góc camera và tình huống nguy hiểm; mọi khung hình được tự gán nhãn.")}</div>
        <div class="actions"><a class="btn primary" href="#/kham-pha">Xem cảnh thật cạnh bản sao</a><a class="btn" href="#/danh-gia">Xem kết quả đánh giá</a></div>
      </div>
      <div class="card">
        ${head("h4", "Dự án trả lời ba câu hỏi", "<ul><li><b>Dựng lại:</b> xe, người và cảm biến có đặt đúng chỗ như cảnh thật không.</li><li><b>Nhãn:</b> nhãn nào máy thấy được thì giữ, nhãn bị che hoàn toàn thì bỏ.</li><li><b>Model AI:</b> chạy cùng một detector trên cả hai rồi so điểm.</li></ul>")}
        <ol style="margin:0;padding-left:20px;color:var(--ink)">
          <li style="margin-bottom:8px"><b>Dựng lại được không?</b></li>
          <li style="margin-bottom:8px"><b>Nhãn tự động có dùng được không?</b></li>
          <li><b>Model AI thấy bản sao như thấy cảnh thật không?</b></li>
        </ol>
      </div>
    </section>`);
    html(`<section class="grid g3">
      ${kpi(sceneNames.length, "cảnh lái xe thật được dựng lại", "nuScenes mini, Boston và Singapore, ngày và đêm")}
      ${kpi(totals.variants, "biến thể mô phỏng", "thời tiết, góc camera, tình huống nguy hiểm")}
      ${kpi(n(totals.frames), "khung hình có nhãn ở lượt trời quang", "mỗi cảnh 20 giây, 10 khung mỗi giây")}
      ${kpi(n(S.total.after.all), "nhãn 3D giữ lại sau khi lọc", `từ ${n(S.total.before.all)} nhãn; bỏ nhãn không có pixel và không có điểm LiDAR`)}
      <div class="card kpi"><div class="v"><span class="real-t">${f(a.mAP_real)}</span><span class="vs">thật</span> <span class="sim-t">${f(a.mAP_sim)}</span><span class="vs">sim</span></div>
        <div class="l">mAP của detector PointPillars ${info(`Cùng một model, ${a.frames} khung có nhãn gốc, chênh ${f(a.gap)}.`)}</div></div>
      ${kpi(f(rho, 2), "tương quan thứ hạng khi làm hỏng dữ liệu", "Spearman giữa mAP thật và sim trên 12 kiểu nhiễu; 1.00 là cùng thứ tự")}
    </section>`);
    html(`<section>${head("h2", "Quy trình", "Mỗi bước là một script trong repo; trang này chỉ đọc kết quả các bước đó.")}
      <div class="pipeline">
        ${step(1, "Dữ liệu thật", "nuScenes mini: 6 camera, 1 LiDAR, 5 radar, nhãn 3D có sẵn.")}
        ${step(2, "Chọn chỗ trên bản đồ", "Tìm đoạn đường CARLA khớp quỹ đạo xe thật nhất.")}
        ${step(3, "Phát lại", "Xe ego và mọi xe, người khác chạy lại đúng quỹ đạo; cảm biến gắn như xe thật.", true)}
        ${step(4, "Sinh biến thể", "Mưa, sương, đêm, chói nắng; lệch camera; chèn xe hỏng, thùng rơi, người lao ra.", true)}
        ${step(5, "Gán nhãn tự động", "Giữ nhãn có pixel hoặc điểm LiDAR, bỏ nhãn bị che hoàn toàn.", true)}
        ${step(6, "Đánh giá", "So vị trí, cảm biến, điểm detector và độ bền giữa thật và sim.")}
      </div>
      <div class="legend" style="margin-top:10px"><span><span class="sw" style="background:var(--sim-soft);border:1px solid var(--sim)"></span>Bước chạy trong CARLA</span></div>
    </section>`);
    const iouOk = sceneNames.filter(
      (s) => S.scenes[s].bev_iou_car >= 0.9,
    ).length;
    const bar = S.assets.barrier;
    const t10 = S.towns.town10.all,
      t12 = S.towns.town12.all;
    html(`<section><h2>Ba điều rút ra</h2><div class="grid g3">
      <div class="card finding"><div class="h">Vị trí vật khớp tốt</div>
        <div class="big">${iouOk}/${sceneNames.length}</div>
        <div class="t">cảnh có BEV IoU ô tô ≥ 0.9 ${info("BEV IoU là độ trùng khung xe sim và thật khi nhìn từ trên xuống. Cảm biến đếm điểm trên vật cùng cỡ với xe thật.")}</div></div>
      <div class="card finding"><div class="h">Detector thấy sim khó hơn thật</div>
        <div class="big"><span class="real-t">${f(det.all.mAP_real)}</span> → <span class="sim-t">${f(det.all.mAP_sim)}</span></div>
        <div class="t">mAP thật → sim, chủ yếu do mô hình 3D ${info(`Lớp rào chắn rơi từ ${f(bar.AP_real)} xuống ${f(bar.AP_sim)} vì mô hình 3D của CARLA ngắn hơn thật ${f(bar.abs_err_lwh[0], 2)} m. Đổi sang Town12 trên 3 cảnh thì chênh lệch còn ${f(t12.gap)} (Town10: ${f(t10.gap)}).`)}</div></div>
      <div class="card finding"><div class="h">Bản sao giữ đúng thứ tự độ bền</div>
        <div class="big">ρ = ${f(rho, 2)}</div>
        <div class="t">tương quan thứ hạng thật–sim trên 12 kiểu nhiễu ${info("Khi làm hỏng LiDAR theo 12 kiểu (Robo3D), mAP thật và sim giảm theo cùng thứ tự (Spearman, 1.00 là giống hệt). Bản sao dùng được để so sánh độ bền của model.")}</div></div>
    </div><p style="margin-top:14px"><a href="#/vi-sao">Xem phân tích vì sao sim khác thật →</a></p></section>`);
  }
  const kpi = (v, l, s) =>
    `<div class="card kpi"><div class="v">${v}</div><div class="l">${l} ${s ? info(s) : ""}</div></div>`;
  const step = (i, t, d, accent) =>
    `<div class="step${accent ? " accent" : ""}"><div class="n">Bước ${i}</div><div class="t">${t}</div><div class="d">${d}</div></div>`;

  // ---------- 2. explorer ----------
  function parseVariant(v) {
    if (v.startsWith("town12-")) {
      const [, hazard, weather] = v.split("-");
      return { map: "town12", rig: "nuscenes", hazard, weather };
    }
    const [rig, hazard, weather] = v.split("-");
    return { map: "town10", rig, hazard, weather };
  }
  const variantName = (st) =>
    `${st.map === "town12" ? "town12" : st.rig}-${st.hazard}-${st.weather}`;
  const describe = (st) =>
    ["weather", "hazard", "rig", "map"]
      .map((d) => DIMS[d].opts[st[d]])
      .join(" · ");

  function loadScene(name) {
    if (TD.scenes[name]) return Promise.resolve(TD.scenes[name]);
    return new Promise((res) => {
      const s = document.createElement("script");
      s.src = `data/scenes/${name}.js`;
      s.onload = () => res(TD.scenes[name] || null);
      s.onerror = () => res(null);
      document.body.appendChild(s);
    });
  }

  function explore(q) {
    const index = TD.index || [];
    const byName = Object.fromEntries(index.map((m) => [m.name, m]));
    const st = {
      scene: sceneNames.includes(q.get("scene"))
        ? q.get("scene")
        : sceneNames[0],
      weather: "clear",
      hazard: "none",
      rig: "nuscenes",
      map: "town10",
      i: 0,
      gt: true,
      det: true,
      timer: null,
      note: "",
    };
    if (q.get("v")) Object.assign(st, parseVariant(q.get("v")));
    html(pageHead("Khám phá scene", "Cột trái: dữ liệu thật · cột phải: bản sao CARLA, cùng thời điểm.",
      "Chọn một cảnh ở danh sách bên trái, rồi chọn biến thể. Kéo thanh thời gian hoặc bấm ▶ để xem cả đoạn 20 giây."));
    const root = html(
      `<div class="explorer"><aside class="card scenes" id="scene-list"></aside><div id="scene-main"></div></div>`,
    );
    const list = $("#scene-list", root),
      main = $("#scene-main", root);
    list.innerHTML = sceneNames
      .map((s) => {
        const m = byName[s],
          d = S.detector[s];
        return `<button class="scene-item" data-s="${s}">
        ${m ? `<img src="${m.thumb}" alt="Ảnh camera trước của ${s}" loading="lazy">` : `<div class="noimg">chưa xuất ảnh</div>`}
        <div class="nm">${short(s)} ${nightScenes.has(s) ? '<span class="chip">đêm</span>' : ""}</div>
        <div class="ds">${m ? esc(m.description) : ""}</div>
        <div class="ds muted">mAP thật ${f(d.mAP_real)} · sim ${f(d.mAP_sim)}</div></button>`;
      })
      .join("");
    list.addEventListener("click", (e) => {
      const b = e.target.closest(".scene-item");
      if (b) {
        st.scene = b.dataset.s;
        st.i = 0;
        st.note = "";
        open();
        history.replaceState(null, "", `#/kham-pha?scene=${st.scene}`);
      }
    });

    let data = null,
      tick = null; // timer always calls the latest render's tick, so variant/scene changes apply while playing
    const stop = () => {
      if (st.timer) {
        clearInterval(st.timer);
        st.timer = null;
      }
    };
    const play = () => {
      st.timer = setInterval(() => tick && tick(), 700);
    };
    cleanup = stop;

    async function open() {
      tick = null; // pause frames while the new scene loads
      list
        .querySelectorAll(".scene-item")
        .forEach((b) => b.classList.toggle("active", b.dataset.s === st.scene));
      main.innerHTML = `<div class="card muted">Đang tải ${st.scene}…</div>`;
      data = await loadScene(st.scene);
      if (data) fixState();
      render();
    }

    function variants() {
      return data ? Object.keys(data.variants) : [];
    }
    function fixState() {
      const vs = variants();
      if (vs.includes(variantName(st))) return;
      const want = variantName(st);
      const cur = {
        weather: st.weather,
        hazard: st.hazard,
        rig: st.rig,
        map: st.map,
      };
      Object.assign(st, {
        weather: "clear",
        hazard: "none",
        rig: "nuscenes",
        map: "town10",
      });
      if (want !== "nuscenes-none-clear")
        st.note = `Cảnh này không có biến thể ${describe(cur)}; đang hiện trời quang, rig gốc.`;
    }
    function pick(dim, val) {
      const vs = variants()
        .map((v) => ({ v, p: parseVariant(v) }))
        .filter((x) => x.p[dim] === val);
      const exact = vs.find((x) => x.v === variantName({ ...st, [dim]: val }));
      const score = (p) =>
        ["weather", "hazard", "rig", "map"].filter((d) => p[d] === st[d])
          .length;
      const best = exact || vs.sort((a, b) => score(b.p) - score(a.p))[0];
      if (!best) return;
      const changed = ["weather", "hazard", "rig", "map"].filter(
        (d) => d !== dim && best.p[d] !== st[d],
      );
      st.note = changed.length
        ? `Không có tổ hợp này, nên đã đổi ${changed.map((d) => `${DIMS[d].label.toLowerCase()} thành “${DIMS[d].opts[best.p[d]]}”`).join(", ")}.`
        : "";
      Object.assign(st, best.p);
      render();
    }

    function render() {
      const sm = S.scenes[st.scene],
        d = S.detector[st.scene];
      const meta = byName[st.scene];
      if (!data) {
        main.innerHTML = `<div class="card"><h2>${st.scene}</h2>
          <div class="note warn">Chưa có ảnh và LiDAR của cảnh này trong thư mục <code>web/data/scenes</code>. Chạy <code>web_export.py</code> trên máy có dữ liệu rồi tải lại trang. Số liệu bên dưới vẫn đọc từ kết quả đánh giá.</div></div>
          ${statsCard(sm, d, null)}`;
        return;
      }
      const v = variantName(st),
        V = data.variants[v],
        P = data.passes[V.pass];
      const T = data.t.length;
      st.i = Math.min(st.i, T - 1);
      const vs = variants().map(parseVariant);
      const has = (dim, val) => vs.some((p) => p[dim] === val);
      const seg = (dim) => {
        const D = DIMS[dim];
        return `<div class="control"><div class="lb">${D.label}</div><div class="seg" data-dim="${dim}">${Object.entries(
          D.opts,
        )
          .map(
            ([k, lab]) =>
              `<button data-v="${k}" class="${st[dim] === k ? "on" : ""}" ${has(dim, k) ? "" : `disabled title="Cảnh này không có lựa chọn này"`}><span class="ic" aria-hidden="true">${ICON[k]}</span>${lab}</button>`,
          )
          .join("")}</div></div>`;
      };
      const hz =
        st.hazard !== "none"
          ? sm.hazards.find((h) => h.variant === `nuscenes-${st.hazard}-clear`)
          : null;
      main.innerHTML = `
        <div class="card">
          <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:baseline">
            <h2 style="margin:0">${st.scene} <span class="muted" style="font-weight:400;font-size:15px">${esc(LOC[data.location] || data.location)}${data.night ? " · ban đêm" : ""}</span></h2>
            <span class="muted" style="font-size:13px">Mô tả gốc: ${esc(data.description)}</span>
          </div>
          <div class="controls" style="margin-top:14px">
            ${seg("weather")}${seg("hazard")}${seg("rig")}${has("map", "town12") ? seg("map") : ""}
          </div>
          ${st.note ? `<div class="note info" style="margin-top:12px">${esc(st.note)}</div>` : ""}
          ${hz && !hz.placed ? `<div class="note warn" style="margin-top:12px">Không đặt được ${DIMS.hazard.opts[st.hazard].toLowerCase()} ở cảnh này: xe ego gần như đứng yên nên không có hướng va chạm. Ảnh sim là cảnh không chèn.</div>` : ""}
        </div>
        <div class="card" style="margin-top:16px">
          <div class="timebar">
            <button class="iconbtn" id="play" aria-label="${st.timer ? "Dừng" : "Phát"}">${st.timer ? "❚❚" : "▶"}</button>
            <input type="range" id="slider" min="0" max="${T - 1}" value="${st.i}" aria-label="Thời điểm">
            <span class="t" id="tlabel"></span>
          </div>
          <div class="toggles" style="margin-top:10px">
            <label><input type="checkbox" id="tg-gt" ${st.gt ? "checked" : ""}> Nhãn (khung liền)</label>
            <label><input type="checkbox" id="tg-det" ${st.det ? "checked" : ""}> Detector PointPillars (khung đứt, điểm ≥ 0.3)</label>
            <span class="legend">${GROUP.map(([g, c]) => `<span><span class="sw" style="background:${c}"></span>${g}</span>`).join("")}</span>
          </div>
        </div>
        <div class="views" style="margin-top:16px">
          ${view("real-cam", "real-t", "Thật: camera trước", "nuScenes", "Khung: hộp 3D gốc chiếu lên ảnh")}
          ${view("sim-cam", "sim-t", "Sim: camera trước", describe(st), "Khung: nhãn tự động sau lọc")}
          ${view("real-bev", "real-t", "Thật: LiDAR nhìn từ trên", "bán kính 50 m", "Xe ego ở giữa, đầu xe hướng lên. Màu điểm theo độ cao.", true)}
          ${view("sim-bev", "sim-t", "Sim: LiDAR nhìn từ trên", V.pass === v ? "bán kính 50 m" : "dùng chung với lượt nhãn gốc", V.pass === v ? "Cùng cách vẽ với bên trái." : `Biến thể thời tiết dùng lại LiDAR và nhãn của ${V.pass}; chỉ ảnh camera thay đổi.`, true)}
        </div>
        ${statsCard(sm, d, hz)}`;
      main.querySelectorAll(".seg").forEach((el) =>
        el.addEventListener("click", (e) => {
          const b = e.target.closest("button");
          if (b && !b.disabled) pick(el.dataset.dim, b.dataset.v);
        }),
      );
      $("#slider", main).addEventListener("input", (e) => {
        st.i = +e.target.value;
        frame();
      });
      tick = () => {
        st.i = (st.i + 1) % T;
        $("#slider", main).value = st.i;
        frame();
      };
      $("#play", main).addEventListener("click", () => {
        if (st.timer) stop();
        else play();
        $("#play", main).textContent = st.timer ? "❚❚" : "▶";
        $("#play", main).setAttribute("aria-label", st.timer ? "Dừng" : "Phát");
      });
      $("#tg-gt", main).addEventListener("change", (e) => {
        st.gt = e.target.checked;
        frame();
      });
      $("#tg-det", main).addEventListener("change", (e) => {
        st.det = e.target.checked;
        frame();
      });
      frame();

      function frame() {
        const i = st.i;
        $("#tlabel", main).textContent =
          `t = ${f(data.t[i], 1)} s · khung ${i + 1}/${T}`;
        camera(
          $("#real-cam", main),
          data.real.img[i],
          st.gt ? data.real.box2d[i] : [],
        );
        camera($("#sim-cam", main), V.img[i], st.gt && P ? P.box2d[i] : []);
        bev(
          $("#real-bev", main),
          data.real.bev[i],
          st.gt ? data.real.gt[i] : [],
          st.det ? data.real.det[i] : [],
        );
        bev(
          $("#sim-bev", main),
          P && P.bev[i],
          st.gt && P ? P.gt[i] : [],
          st.det && P ? P.det[i] : [],
        );
      }
    }
    open();
  }

  const view = (
    id,
    cls,
    title,
    tag,
    foot,
    sq,
  ) => `<div class="view"><div class="vh"><b class="${cls}">${title} ${info(foot)}</b><span class="muted" title="${esc(tag)}">${esc(tag)}</span></div>
    <div class="frame${sq ? " sq" : ""}" id="${id}"></div></div>`;

  function camera(el, src, boxes) {
    if (!el.firstChild)
      el.innerHTML = `<img alt=""><svg preserveAspectRatio="none"></svg><div class="empty" hidden>Không có ảnh cho khung này</div>`;
    const img = el.querySelector("img"),
      svg = el.querySelector("svg"),
      empty = el.querySelector(".empty");
    const draw = () => {
      const w = img.naturalWidth || 640,
        h = img.naturalHeight || 360;
      svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
      svg.innerHTML = boxes
        .map(
          ([x1, y1, x2, y2, g]) =>
            `<rect x="${x1}" y="${y1}" width="${x2 - x1}" height="${y2 - y1}" fill="none" stroke="${GROUP[g][1]}" stroke-width="2" vector-effect="non-scaling-stroke"/>`,
        )
        .join("");
    };
    img.onerror = () => {
      img.hidden = true;
      svg.innerHTML = "";
      empty.hidden = false;
    };
    img.onload = () => {
      img.hidden = false;
      empty.hidden = true;
      draw();
    };
    if (img.getAttribute("src") !== src) img.src = src;
    else draw();
    img.alt = `Ảnh camera trước, ${src}`;
  }

  function decode(p) {
    if (p._xy) return p;
    const bytes = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    p._xy = new Int16Array(bytes(p.xy).buffer);
    p._z = new Int8Array(bytes(p.z).buffer);
    return p;
  }

  function bev(el, pts, gt, dt) {
    let cv = el.querySelector("canvas");
    if (!cv) {
      el.innerHTML = `<canvas role="img" aria-label="LiDAR nhìn từ trên xuống"></canvas><div class="empty" hidden>Không có LiDAR cho khung này</div>`;
      cv = el.querySelector("canvas");
    }
    const W = 600,
      dpr = window.devicePixelRatio || 1;
    cv.width = cv.height = W * dpr;
    const c = cv.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const s = W / 100,
      cx = W / 2,
      cy = W / 2; // 6 px per metre, 50 m each way
    const X = (x, y) => [cx - y * s, cy - x * s]; // ego frame: x forward (up), y left
    c.fillStyle = "#fbfbfc";
    c.fillRect(0, 0, W, W);
    c.strokeStyle = "#e2e5eb";
    c.lineWidth = 1;
    c.font = "11px sans-serif";
    c.fillStyle = "#5f6878";
    for (const r of [10, 20, 30, 40]) {
      c.beginPath();
      c.arc(cx, cy, r * s, 0, Math.PI * 2);
      c.stroke();
      c.fillText(`${r} m`, cx + 3, cy - r * s - 3);
    }
    el.querySelector(".empty").hidden = !!pts;
    if (pts) {
      const p = decode(pts);
      for (let k = 0; k < p._z.length; k++) {
        const t = Math.max(0, Math.min(1, (p._z[k] / 10 + 1) / 3.5)); // -1 m .. 2.5 m
        c.fillStyle = `rgb(${Math.round(203 - 173 * t)},${Math.round(213 - 155 * t)},${Math.round(225 - 87 * t)})`;
        const [u, v] = X(p._xy[2 * k] / 10, p._xy[2 * k + 1] / 10);
        c.fillRect(u - 1, v - 1, 2, 2);
      }
    }
    const box = ([x, y, w, l, yaw, g], dash) => {
      const co = Math.cos(yaw),
        si = Math.sin(yaw);
      const pts = [
        [l / 2, w / 2],
        [l / 2, -w / 2],
        [-l / 2, -w / 2],
        [-l / 2, w / 2],
      ].map(([a, b]) => X(x + co * a - si * b, y + si * a + co * b));
      c.strokeStyle = GROUP[g][1];
      c.lineWidth = dash ? 1.5 : 2;
      c.setLineDash(dash ? [5, 4] : []);
      c.beginPath();
      pts.forEach(([u, v], k) => (k ? c.lineTo(u, v) : c.moveTo(u, v)));
      c.closePath();
      c.stroke();
      if (!dash) {
        const [u, v] = X(x, y),
          [a, b] = X(x + (co * l) / 2, y + (si * l) / 2);
        c.beginPath();
        c.moveTo(u, v);
        c.lineTo(a, b);
        c.stroke();
      }
    };
    (gt || []).forEach((b) => box(b, false));
    (dt || []).forEach((b) => box(b, true));
    c.setLineDash([]);
    c.fillStyle = "#18202f";
    c.fillRect(cx - 0.95 * s, cy - 2.3 * s, 1.9 * s, 4.6 * s); // ego car
    c.fillStyle = "#fff";
    c.fillRect(cx - 0.6 * s, cy - 2.1 * s, 1.2 * s, 0.9 * s);
  }

  function statsCard(sm, d, hz) {
    const hzHtml = hz
      ? hz.placed
        ? `<div class="stat"><div class="v">${f(hz.first_seen_camera_ttc_s, 1)} s</div><div class="l">camera thấy vật chèn trước va chạm (TTC)</div></div>
         <div class="stat"><div class="v">${n(hz.max_lidar_pts)}</div><div class="l">điểm LiDAR nhiều nhất trên vật chèn</div></div>`
        : `<div class="stat"><div class="v">–</div><div class="l">không đặt được vật chèn ở cảnh này</div></div>`
      : "";
    return `<div class="card" style="margin-top:16px">${head("h3", "Số đo của cảnh này", 'Đo trên lượt trời quang, rig gốc, Town10. Xem định nghĩa ở trang <a href="#/phuong-phap">Phương pháp</a>.')}
      <div class="stats">
        <div class="stat"><div class="v">${n(sm.before)} → ${n(sm.after)}</div><div class="l">nhãn trước → sau khi lọc (bỏ ${pct(sm.ghost * 100)})</div></div>
        <div class="stat"><div class="v">${pct(sm.veh_on_lane)}</div><div class="l">xe nằm trên làn xe chạy của CARLA</div></div>
        <div class="stat"><div class="v">${f(sm.bev_iou_car, 2)}</div><div class="l">BEV IoU ô tô (trung vị, càng gần 1 càng khớp)</div></div>
        <div class="stat"><div class="v"><span class="real-t">${f(d.mAP_real)}</span> / <span class="sim-t">${f(d.mAP_sim)}</span></div><div class="l">mAP thật / sim của detector</div></div>
        <div class="stat"><div class="v">${f(sm.iou2d, 2)}</div><div class="l">2D IoU mask camera (trung vị)</div></div>
        <div class="stat"><div class="v">${f(sm.lidar_ratio, 2)}×</div><div class="l">điểm LiDAR sim / thật trên cùng vật</div></div>
        ${hzHtml}
      </div></div>`;
  }

  // ---------- 3. scorecard ----------
  const chip = (ok, text) =>
    `<span class="chip ${ok ? "good" : "bad"}">${text}</span>`;
  function scorecard() {
    const cnt = (fn) => sceneNames.filter((s) => fn(S.scenes[s])).length;
    const N = sceneNames.length;
    const crit = [
      [
        "A",
        "Xe đặt đúng chỗ",
        "BEV IoU ô tô ≥ 0.9",
        cnt((m) => m.bev_iou_car >= 0.9),
        "Hộp xe sim trùng hộp xe thật khi nhìn từ trên xuống.",
      ],
      [
        "B",
        "Camera nhìn đúng",
        "2D IoU mask ≥ 0.65",
        cnt((m) => m.iou2d >= 0.65),
        "Vùng pixel của vật trong ảnh sim trùng khung chiếu từ nhãn.",
      ],
      [
        "C",
        "LiDAR đủ điểm",
        "tỉ số điểm sim/thật 0.5–2",
        cnt((m) => m.lidar_ratio >= 0.5 && m.lidar_ratio <= 2),
        "Số điểm LiDAR trên mỗi vật cùng cỡ với dữ liệu thật.",
      ],
      [
        "D",
        "Radar đúng",
        "tỉ số điểm 0.5–2 và sai số vận tốc ≤ 0.3 m/s",
        cnt(
          (m) =>
            m.radar_ratio >= 0.5 && m.radar_ratio <= 2 && m.radar_v_err <= 0.3,
        ),
        "Số điểm radar và vận tốc đo được giống thật.",
      ],
    ];
    html(pageHead("Đánh giá", `Bao nhiêu trong ${N} cảnh đạt từng tiêu chí.`,
      "Bản sao được chấm theo hai lớp: số đo trực tiếp (vị trí, camera, LiDAR, radar, nhãn) và điểm của một detector AI chạy trên cả dữ liệu thật lẫn sim."));
    html(
      `<section class="grid g4">${crit
        .map(
          ([
            g,
            q,
            th,
            k,
            d,
          ]) => `<div class="card score-card"><div class="g">TIÊU CHÍ ${g}</div><div class="q">${q} ${info(d)}</div>
      <div class="v">${k}/${N} ${chip(k === N, k === N ? "đạt" : "chưa đủ")}</div>${meter(k / N, k === N ? "good" : "warn")}<div class="muted" style="font-size:12.5px;margin-top:6px">Ngưỡng: ${th}</div></div>`,
        )
        .join("")}</section>`,
    );

    const cls = det.all.classes.filter((k) => !HIDDEN.includes(k));
    html(`<section class="card">${head("h3", "Điểm detector theo lớp vật", `AP (độ chính xác trung bình, 0 đến 1) của PointPillars trên ${det.all.frames} khung có nhãn gốc của 10 cảnh. Cùng model, cùng khung, chỉ khác nguồn dữ liệu. Lớp xe đạp không hiển thị vì chỉ có 15 vật, AP dao động quá mạnh; mAP trong trang vẫn tính cả lớp này.`)}
      <div class="legend" style="margin-bottom:8px"><span><span class="sw" style="background:var(--real)"></span>Thật (nuScenes)</span><span><span class="sw" style="background:var(--sim)"></span>Sim (CARLA)</span></div>
      ${barsChart(cls.map((k) => ({ label: CLS[k] || k, a: det.all.AP_real[k], b: det.all.AP_sim[k], note: `${n(S.assets[k] ? S.assets[k].instances : 0)} vật` })))}
    </section>`);

    const bad = (ok) => (ok ? "" : ' style="color:var(--bad);font-weight:700"');
    html(`<section class="card">${head("h3", "Chi tiết từng cảnh", "Ô đỏ là chưa đạt ngưỡng. Bấm tên cảnh để mở trong trang Khám phá.")}<div class="table-wrap"><table>
      <thead><tr><th>Cảnh</th><th class="num">Khung</th><th class="num">Nhãn trước → sau</th><th class="num">Bỏ</th><th class="num">Xe trên làn</th><th class="num">BEV IoU</th><th class="num">2D IoU</th>
      <th class="num">LiDAR sim/thật</th><th class="num">Radar sim/thật</th><th class="num">Sai số v radar</th><th class="num">mAP thật</th><th class="num">mAP sim</th></tr></thead><tbody>
      ${sceneNames
        .map((s) => {
          const m = S.scenes[s],
            d = det[s];
          return `<tr><td><a href="#/kham-pha?scene=${s}">${short(s)}</a>${nightScenes.has(s) ? ' <span class="chip">đêm</span>' : ""}</td>
        <td class="num">${m.frames}</td><td class="num">${n(m.before)} → ${n(m.after)}</td><td class="num">${pct(m.ghost * 100)}</td>
        <td class="num">${pct(m.veh_on_lane)}</td><td class="num"${bad(m.bev_iou_car >= 0.9)}>${f(m.bev_iou_car)}</td><td class="num"${bad(m.iou2d >= 0.65)}>${f(m.iou2d)}</td>
        <td class="num"${bad(m.lidar_ratio >= 0.5 && m.lidar_ratio <= 2)}>${f(m.lidar_ratio, 2)}</td><td class="num"${bad(m.radar_ratio >= 0.5 && m.radar_ratio <= 2)}>${f(m.radar_ratio, 2)}</td>
        <td class="num"${bad(m.radar_v_err <= 0.3)}>${f(m.radar_v_err, 2)} m/s</td><td class="num real-t">${f(d.mAP_real)}</td><td class="num sim-t">${f(d.mAP_sim)}</td></tr>`;
        })
        .join("")}
      <tr class="total"><td>Tất cả</td><td class="num">${n(totals.frames)}</td><td colspan="8"></td><td class="num real-t">${f(det.all.mAP_real)}</td><td class="num sim-t">${f(det.all.mAP_sim)}</td></tr>
      </tbody></table></div></section>`);

    html(`<section class="card">${head("h3", "Biến thể và tình huống nguy hiểm chèn thêm", 'Mỗi cảnh có tới 11 biến thể. Vật nguy hiểm được đặt ngay trên đường đi của xe ego; ô ghi thời điểm camera thấy vật lần đầu, tính bằng số giây trước va chạm (TTC). Cảnh ban đêm không có biến thể "ban đêm" và "chói nắng". Ba cảnh không đặt được gì vì xe ego gần như đứng yên (chờ ở ngã tư, chờ người qua đường).')}<div class="table-wrap"><table class="matrix">
      <thead><tr><th>Cảnh</th><th>Số biến thể</th><th>Thời tiết</th>${Object.values(
        HZ,
      )
        .map((h) => `<th>${h}</th>`)
        .join("")}</tr></thead><tbody>
      ${sceneNames
        .map((s) => {
          const m = S.scenes[s];
          const w = nightScenes.has(s)
            ? "quang, mưa, sương"
            : "quang, mưa, sương, đêm, chói";
          return `<tr><td><a href="#/kham-pha?scene=${s}">${short(s)}</a></td><td>${m.variants}</td><td style="font-size:13px">${w}</td>${Object.keys(
            HZ,
          )
            .map((k) => {
              const h = m.hazards.find(
                (x) => x.variant === `nuscenes-${k}-clear`,
              );
              return `<td>${h && h.placed ? `<a href="#/kham-pha?scene=${s}&v=nuscenes-${k}-clear"><span class="chip good">${f(h.first_seen_camera_ttc_s, 1)} s</span></a>` : '<span class="chip">không đặt được</span>'}</td>`;
            })
            .join("")}</tr>`;
        })
        .join("")}
      </tbody></table></div>
      <p class="muted" style="font-size:13px;margin-top:10px">Đặt được: ${Object.keys(
        HZ,
      )
        .map(
          (k) =>
            `${HZ[k].toLowerCase()} ${sceneNames.filter((s) => S.scenes[s].hazards.some((h) => h.variant === `nuscenes-${k}-clear` && h.placed)).length}/${N}`,
        )
        .join(", ")}.</p></section>`);

    html(`<section class="card">${head("h3", `Độ bền khi dữ liệu LiDAR bị làm hỏng (Robo3D) <span class="chip good">Spearman ${f(rho, 2)}</span>`, "Làm hỏng LiDAR của cả thật và sim theo 4 kiểu × 3 mức, chạy lại detector. Nếu bản sao tốt, mAP của hai bên phải giảm theo cùng thứ tự. Spearman 1.00 là thứ tự giống hệt.")}
      <div class="legend" style="margin-bottom:8px"><span><span class="dot" style="background:var(--real)"></span> Thật</span><span><span class="dot" style="background:var(--sim)"></span> Sim</span><span class="muted">Đường nối là khoảng chênh</span></div>
      ${dumbbell([{ label: "Không làm hỏng", a: det.all.mAP_real, b: det.all.mAP_sim, bold: true }, ...roboCells.map((x) => ({ label: `${CORR[x.c]}, ${SEV[x.s]}`, a: x.mAP_real, b: x.mAP_sim }))])}
    </section>`);

    html(
      S.qa
        ? `<section class="card">${head("h3", "Kiểm tra nhãn bằng mắt", `${S.qa.frames} khung do 4 người chấm theo 9 mục lỗi.`)}<div class="stats">
          ${[[S.qa.groups.labels.pass_rate, "đạt chất lượng nhãn"], [S.qa.groups.scene.pass_rate, "đạt độ hợp lý của cảnh"], [S.qa.pass_rate, "đạt cả 9 mục"]]
            .map(([p, l]) => `<div class="stat"><div class="v">${pct(p * 100, 0)}</div>${meter(p, p >= 0.8 ? "good" : "warn")}<div class="l">${l}</div></div>`).join("")}
          </div><p style="margin:12px 0 0"><a href="#/qa">Xem chi tiết QA thủ công →</a></p></section>`
        : "",
    );
  }

  // horizontal grouped bars, two series a (real) and b (sim), values 0..1
  function barsChart(rows) {
    const W = 760,
      L = 120,
      R = 70,
      rowH = 34,
      H = rows.length * rowH + 24,
      x = (v) => L + v * (W - L - R);
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Biểu đồ cột ngang so sánh AP thật và sim theo lớp">`;
    for (const t of [0, 0.25, 0.5, 0.75, 1])
      s += `<line x1="${x(t)}" x2="${x(t)}" y1="0" y2="${H - 20}" stroke="#eef0f4"/><text x="${x(t)}" y="${H - 6}" font-size="11" fill="#5f6878" text-anchor="middle">${t}</text>`;
    rows.forEach((r, i) => {
      const y = i * rowH + 4;
      s += `<text x="${L - 8}" y="${y + 13}" font-size="13" fill="#18202f" text-anchor="end">${r.label}</text>`;
      if (r.note)
        s += `<text x="${L - 8}" y="${y + 26}" font-size="10.5" fill="#5f6878" text-anchor="end">${r.note}</text>`;
      s += `<rect x="${L}" y="${y + 2}" width="${Math.max(1, x(r.a) - L)}" height="11" fill="#6b7280" rx="2"/><text x="${x(r.a) + 4}" y="${y + 12}" font-size="11" fill="#4b5567">${f(r.a)}</text>`;
      s += `<rect x="${L}" y="${y + 15}" width="${Math.max(1, x(r.b) - L)}" height="11" fill="#2563eb" rx="2"/><text x="${x(r.b) + 4}" y="${y + 25}" font-size="11" fill="#2563eb">${f(r.b)}</text>`;
    });
    return s + "</svg>";
  }

  function dumbbell(rows) {
    const W = 760,
      L = 200,
      R = 30,
      rowH = 26,
      H = rows.length * rowH + 26,
      x = (v) => L + (v / 0.5) * (W - L - R);
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Biểu đồ mAP thật và sim theo kiểu làm hỏng dữ liệu">`;
    for (const t of [0, 0.1, 0.2, 0.3, 0.4, 0.5])
      s += `<line x1="${x(t)}" x2="${x(t)}" y1="0" y2="${H - 20}" stroke="#eef0f4"/><text x="${x(t)}" y="${H - 6}" font-size="11" fill="#5f6878" text-anchor="middle">${t.toFixed(1)}</text>`;
    rows.forEach((r, i) => {
      const y = i * rowH + 14;
      s += `<text x="${L - 10}" y="${y + 4}" font-size="12.5" fill="#18202f" text-anchor="end" ${r.bold ? 'font-weight="700"' : ""}>${r.label}</text>`;
      s += `<line x1="${x(r.a)}" x2="${x(r.b)}" y1="${y}" y2="${y}" stroke="#c9ced8" stroke-width="2"/>`;
      s += `<circle cx="${x(r.a)}" cy="${y}" r="5" fill="#6b7280"><title>Thật ${f(r.a)}</title></circle><circle cx="${x(r.b)}" cy="${y}" r="5" fill="#2563eb"><title>Sim ${f(r.b)}</title></circle>`;
    });
    return s + "</svg>";
  }

  // ---------- 4. why sim differs ----------
  function gap() {
    html(pageHead("Vì sao sim khác thật", `Khoảng chênh mAP <b>${f(det.all.gap)}</b> (thật ${f(det.all.mAP_real)} → sim ${f(det.all.mAP_sim)}) đến từ ba nguyên nhân đo được.`,
      "Ba nguyên nhân: mô hình 3D có sẵn của CARLA sai kích thước, bản đồ CARLA không khớp đường thật, và việc chọn bản đồ nào để đặt cảnh."));

    const A = S.assets,
      ks = Object.keys(A).filter((k) => !HIDDEN.includes(k));
    const pts = ks.map((k) => ({
      k,
      err: Math.max(...A[k].abs_err_lwh),
      drop: A[k].AP_real - A[k].AP_sim,
      n: A[k].instances,
    }));
    html(`<section class="card">${head("h3", "1. Mô hình 3D sai kích thước thì detector bỏ sót", "CARLA chỉ có một số ít mô hình xe, rào, cọc. Mỗi chấm là một lớp vật: trục ngang là sai số kích thước lớn nhất (dài, rộng hoặc cao) giữa mô hình CARLA và vật thật, trục dọc là AP giảm bao nhiêu khi chuyển từ thật sang sim. Chấm càng to càng nhiều vật. Trong bảng, chữ đỏ là lệch từ 0.4 m trở lên ở ít nhất một chiều.")}
      ${scatter(pts)}
      <div class="table-wrap" style="margin-top:10px"><table><thead><tr><th>Lớp</th><th class="num">Số vật</th><th class="num">Số mô hình CARLA</th><th class="num">Thật D×R×C (m)</th><th class="num">CARLA D×R×C (m)</th><th class="num">AP thật</th><th class="num">AP sim</th></tr></thead><tbody>
      ${ks
        .map((k) => {
          const a = A[k];
          const big = Math.max(...a.abs_err_lwh) >= 0.4;
          return `<tr><td>${CLS[k] || k}</td><td class="num">${a.instances}</td><td class="num">${a.blueprints_used}</td><td class="num">${a.nuscenes_lwh.map((v) => f(v, 2)).join(" × ")}</td>
        <td class="num"${big ? ' style="color:var(--bad);font-weight:700"' : ""}>${a.blueprint_lwh.map((v) => f(v, 2)).join(" × ")}</td><td class="num real-t">${f(a.AP_real)}</td><td class="num sim-t">${f(a.AP_sim)}</td></tr>`;
        })
        .join("")}
      </tbody></table></div></section>`);

    const L = S.lanes,
      tot = Object.values(L).reduce((a, b) => a + b, 0);
    const LN = {
      Driving: ["Làn xe chạy", "#16a34a"],
      Shoulder: ["Lề đường", "#ea8a00"],
      Sidewalk: ["Vỉa hè", "#db2777"],
      Median: ["Dải phân cách", "#7c3aed"],
      None: ["Ngoài đường", "#6b7280"],
    };
    const order = ["Driving", "Shoulder", "Sidewalk", "Median", "None"].filter(
      (k) => L[k],
    );
    let acc = 0;
    const filt = S.filters,
      fk = Object.keys(filt);
    const FN = {
      "all frames": "Mọi khung",
      "<= 50 % of vehicles off road": "≤ 50% xe ngoài đường",
      "<= 25 % of vehicles off road": "≤ 25% xe ngoài đường",
      "every vehicle on road": "Mọi xe trên đường",
    };
    html(`<section class="card">${head("h3", "2. Đường của CARLA không trùng đường thật", "Bản đồ CARLA không phải Boston hay Singapore. Khi đặt các xe thật vào CARLA theo đúng tọa độ, nhiều xe rơi ra ngoài làn xe chạy. Xe nằm trên vỉa hè hay ngoài đường trông khác thường, nên detector chấm thấp hơn.")}
      <p style="margin:0 0 8px">Chỉ <b>${pct((L.Driving / tot) * 100, 0)}</b> vị trí xe rơi vào làn xe chạy:</p>
      <svg class="chart" viewBox="0 0 760 40" role="img" aria-label="Tỉ lệ vị trí xe theo loại làn CARLA">${order
        .map((k) => {
          const w = (L[k] / tot) * 760,
            x = acc;
          acc += w;
          return `<rect x="${x}" y="0" width="${w}" height="28" fill="${LN[k][1]}"><title>${LN[k][0]}: ${n(L[k])}</title></rect>${w > 50 ? `<text x="${x + 6}" y="19" font-size="12" fill="#fff">${pct((L[k] / tot) * 100, 0)}</text>` : ""}`;
        })
        .join("")}</svg>
      <div class="legend">${order.map((k) => `<span><span class="sw" style="background:${LN[k][1]}"></span>${LN[k][0]} (${n(L[k])})</span>`).join("")}</div>
      <p style="margin-top:14px">Bỏ các khung có nhiều xe ngoài đường thì khoảng chênh nhỏ lại:</p>
      <div class="table-wrap"><table><thead><tr><th>Giữ lại</th><th class="num">Số khung</th><th class="num">Số cảnh</th><th class="num">mAP thật</th><th class="num">mAP sim</th><th class="num">Chênh</th></tr></thead><tbody>
      ${fk
        .map((k) => {
          const r = filt[k];
          return `<tr><td>${FN[k] || k}</td><td class="num">${r.frames}</td><td class="num">${r.scenes}</td><td class="num real-t">${f(r.mAP_real)}</td><td class="num sim-t">${f(r.mAP_sim)}</td><td class="num"><b>${f(r.gap)}</b></td></tr>`;
        })
        .join("")}
      </tbody></table></div><p class="muted" style="font-size:13px;margin-top:8px">Dòng cuối chỉ có ${filt[fk[fk.length - 1]].frames} khung, quá ít để kết luận.</p></section>`);

    const T10 = S.towns.town10,
      T12 = S.towns.town12;
    const three = Object.keys(T12).filter((k) => k !== "all");
    const noCone = (r, key) => {
      const c = r.classes.filter((k) => k !== "traffic_cone");
      return mean(c.map((k) => r[key][k]));
    };
    const anchorScenes = Object.keys(S.anchor).sort();
    const towns = ["Town10HD_Opt", "Town12", "Town15"];
    html(`<section class="card">${head("h3", "3. Chọn bản đồ khớp hơn thì bản sao tốt hơn", `Batch chính chạy trên Town10. Thử lại 3 cảnh trên Town12 (bản đồ lớn, nhiều kiểu đường hơn), giữ nguyên mọi thứ khác. Cọc tiêu chỉ có ở cảnh 0103 với vài chục vật, nên AP của lớp này dao động mạnh; bỏ lớp đó đi, Town12 vẫn tốt hơn Town10 (chênh ${f(noCone(T12.all, "AP_real") - noCone(T12.all, "AP_sim"))} so với ${f(noCone(T10.all, "AP_real") - noCone(T10.all, "AP_sim"))}).`)}
      <div class="table-wrap"><table><thead><tr><th>Cảnh</th><th class="num">mAP thật</th><th class="num">mAP sim Town10</th><th class="num">mAP sim Town12</th><th class="num">Chênh Town10</th><th class="num">Chênh Town12</th></tr></thead><tbody>
      ${three.map((s) => `<tr><td><a href="#/kham-pha?scene=${s}&v=town12-none-clear">${short(s)}</a></td><td class="num real-t">${f(T12[s].mAP_real)}</td><td class="num sim-t">${f(T10[s].mAP_sim)}</td><td class="num sim-t">${f(T12[s].mAP_sim)}</td><td class="num">${f(T10[s].gap)}</td><td class="num">${f(T12[s].gap)}</td></tr>`).join("")}
      <tr class="total"><td>3 cảnh</td><td class="num real-t">${f(T12.all.mAP_real)}</td><td class="num sim-t">${f(T10.all.mAP_sim)}</td><td class="num sim-t">${f(T12.all.mAP_sim)}</td><td class="num">${f(T10.all.gap)}</td><td class="num">${f(T12.all.gap)}</td></tr>
      <tr><td>3 cảnh, bỏ lớp cọc tiêu</td><td class="num real-t">${f(noCone(T12.all, "AP_real"))}</td><td class="num sim-t">${f(noCone(T10.all, "AP_sim"))}</td><td class="num sim-t">${f(noCone(T12.all, "AP_sim"))}</td>
        <td class="num">${f(noCone(T10.all, "AP_real") - noCone(T10.all, "AP_sim"))}</td><td class="num">${f(noCone(T12.all, "AP_real") - noCone(T12.all, "AP_sim"))}</td></tr>
      </tbody></table></div>
      <div class="compare" style="margin-top:14px">
        ${["nuscenes-none-clear", "town12-none-clear"].map((v, i) => `<figure><img src="img/scene-0796/${v}/10.jpg" alt="Cảnh 0796 trên ${i ? "Town12" : "Town10"}" loading="lazy" onerror="this.parentNode.hidden=true"><figcaption>Cảnh 0796 trên ${i ? "Town12: đường dốc, xe bám mặt đường" : "Town10"}</figcaption></figure>`).join("")}
      </div>
      <h4 style="margin-top:18px">Tỉ lệ xe nằm trên đường khi đặt cảnh vào từng bản đồ</h4>
      <div class="table-wrap"><table><thead><tr><th>Cảnh</th>${towns.map((t) => `<th class="num">${t.replace("HD_Opt", "")}</th>`).join("")}</tr></thead><tbody>
      ${anchorScenes
        .map((s) => {
          const r = S.anchor[s],
            best = Math.max(...towns.map((t) => (r[t] ? r[t].veh_on_road : 0)));
          return `<tr><td>${short(s)}</td>${towns.map((t) => `<td class="num"${r[t] && r[t].veh_on_road === best ? ' style="font-weight:700;color:var(--good)"' : ""}>${r[t] ? pct(r[t].veh_on_road) : "–"}</td>`).join("")}</tr>`;
        })
        .join("")}
      </tbody></table></div><div class="muted" style="font-size:13px;margin-top:8px">Xanh: bản đồ tốt nhất cho cảnh đó. ${info("Chọn bản đồ theo tỉ lệ này là bước tiếp theo của dự án.")}</div></section>`);
  }

  function scatter(pts) {
    const W = 760,
      H = 300,
      L = 56,
      B = 40,
      T = 14,
      R = 20;
    const maxE = Math.ceil(Math.max(1, ...pts.map((p) => p.err)) * 2) / 2 + 0.5,
      minD = Math.min(-0.2, ...pts.map((p) => p.drop)),
      maxD = Math.max(0.6, ...pts.map((p) => p.drop));
    const x = (v) => L + (v / maxE) * (W - L - R),
      y = (v) => T + ((maxD - v) / (maxD - minD)) * (H - T - B);
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Biểu đồ phân tán sai số kích thước và mức giảm AP">`;
    for (let t = 0; t <= maxE + 1e-9; t += 0.5)
      s += `<line x1="${x(t)}" x2="${x(t)}" y1="${T}" y2="${H - B}" stroke="#eef0f4"/><text x="${x(t)}" y="${H - B + 16}" font-size="11" fill="#5f6878" text-anchor="middle">${t.toFixed(1)}</text>`;
    for (let t = -0.2; t <= maxD + 1e-9; t += 0.2)
      s += `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="${Math.abs(t) < 1e-9 ? "#b8bfcc" : "#eef0f4"}"/><text x="${L - 6}" y="${y(t) + 4}" font-size="11" fill="#5f6878" text-anchor="end">${t.toFixed(1)}</text>`;
    s += `<text x="${(L + W - R) / 2}" y="${H - 4}" font-size="12" fill="#4b5567" text-anchor="middle">Sai số kích thước lớn nhất (m)</text>`;
    s += `<text transform="translate(14 ${(T + H - B) / 2}) rotate(-90)" font-size="12" fill="#4b5567" text-anchor="middle">AP thật − AP sim</text>`;
    for (const p of pts) {
      const r = 4 + Math.sqrt(p.n) * 0.7;
      s += `<circle cx="${x(p.err)}" cy="${y(p.drop)}" r="${r}" fill="#2563eb" fill-opacity=".25" stroke="#2563eb"><title>${CLS[p.k]}: lệch ${f(p.err, 2)} m, AP giảm ${f(p.drop)}</title></circle>`;
      s += `<text x="${x(p.err) + r + 4}" y="${y(p.drop) + 4}" font-size="12" fill="#18202f">${CLS[p.k] || p.k}</text>`;
    }
    return s + "</svg>";
  }

  // ---------- 5. method ----------
  function method() {
    html(
      `<div class="page-head"><h1>Phương pháp</h1><p>Cách bản sao được dựng, các số đo nghĩa là gì, và những gì dự án chưa làm được.</p></div>`,
    );
    html(`<section class="grid g2">
      <div class="card"><h3>Dựng một cảnh</h3><ol style="padding-left:20px;margin:0;color:var(--ink-2)">
        <li><b>Chọn chỗ:</b> thử nhiều vị trí và hướng trên bản đồ CARLA, giữ chỗ mà quỹ đạo xe ego nằm trên làn và nhiều xe khác nằm trên đường nhất.</li>
        <li><b>Phát lại:</b> mỗi bước mô phỏng, đặt xe ego và mọi xe, người có nhãn vào đúng vị trí, hướng; nâng theo độ cao mặt đường của bản đồ. Chọn mô hình 3D gần kích thước thật nhất.</li>
        <li><b>Cảm biến:</b> 6 camera, 1 LiDAR và 5 radar gắn đúng vị trí và góc như xe nuScenes.</li>
        <li><b>Biến thể:</b> đổi thời tiết và ánh sáng, xoay camera 10° và nâng 30 cm, hoặc chèn vật nguy hiểm trên đường đi của xe ego ở thời điểm chọn sẵn.</li>
        <li><b>Nhãn:</b> mỗi vật được giữ nếu có pixel trong ảnh phân đoạn của camera hoặc có điểm LiDAR trong hộp; ngược lại bị bỏ (ghost).</li>
      </ol></div>
      <div class="card"><h3>Đánh giá</h3><ol style="padding-left:20px;margin:0;color:var(--ink-2)">
        <li><b>So trực tiếp:</b> vị trí hộp xe, vùng pixel trong ảnh, số điểm LiDAR và radar trên cùng một vật ở thật và sim.</li>
        <li><b>So bằng detector:</b> chạy PointPillars (huấn luyện trên nuScenes) trên LiDAR thật và LiDAR sim của cùng khung, chấm theo chuẩn nuScenes.</li>
        <li><b>So độ bền:</b> làm hỏng LiDAR theo Robo3D (4 kiểu × 3 mức) trên cả hai rồi so thứ tự mAP.</li>
        <li><b>Kiểm tra bằng mắt:</b> 4 người chấm 220 phiếu nhãn theo 9 mục lỗi. Xem trang <a href="#/qa">QA thủ công</a>.</li>
      </ol></div></section>`);
    const G = [
      [
        "mAP, AP",
        "Điểm của detector, từ 0 đến 1. AP tính cho từng lớp vật, mAP là trung bình các lớp. Cao hơn là phát hiện đúng nhiều hơn.",
      ],
      [
        "BEV IoU",
        "Độ trùng giữa hộp xe sim và hộp xe thật khi nhìn từ trên xuống. 1 là trùng hoàn toàn.",
      ],
      [
        "2D IoU mask",
        "Độ trùng giữa vùng pixel của vật trong ảnh sim và khung chiếu từ nhãn 3D, tính trên vật lớn hơn 2000 pixel.",
      ],
      [
        "Ghost (nhãn bị bỏ)",
        "Nhãn không có pixel nào trong ảnh và không có điểm LiDAR nào, tức là cảm biến không thể thấy vật đó.",
      ],
      ["TTC", "Thời gian còn lại trước va chạm nếu xe giữ nguyên tốc độ."],
      [
        "Spearman",
        "Hệ số tương quan thứ hạng: 1 là hai dãy số xếp theo cùng thứ tự.",
      ],
      ["Robo3D", "Bộ kiểu làm hỏng dữ liệu LiDAR dùng để đo độ bền của model."],
      [
        "Lượt nhãn",
        "Một lần phát lại có ghi nhãn. Biến thể thời tiết dùng lại nhãn của lượt trời quang cùng tình huống.",
      ],
    ];
    html(
      `<section class="card"><h3>Thuật ngữ</h3><dl class="gloss grid g2" style="margin:0">${G.map(([t, d]) => `<div><dt>${t}</dt><dd>${d}</dd></div>`).join("")}</dl></section>`,
    );
    html(`<section class="card"><h3>Giới hạn hiện tại</h3><ul style="padding-left:20px;margin:0;color:var(--ink-2)">
      <li>Chỉ 10 cảnh của nuScenes mini; một số lớp vật (xe đạp, cọc tiêu) có quá ít mẫu để AP ổn định.</li>
      <li>CARLA không có bản đồ Boston, Singapore. Đường của bản sao chỉ gần giống đường thật, nên nhiều xe nằm ngoài làn.</li>
      <li>Mô hình 3D của CARLA ít và lệch kích thước, rõ nhất ở rào chắn và xe buýt.</li>
      <li>Xe được nâng theo độ cao mặt đường nhưng chưa nghiêng theo dốc.</li>
      <li>Ba cảnh không đặt được vật nguy hiểm vì xe ego đứng yên.</li>
      <li>Hai người chấm cùng phiếu đồng thuận thấp, nên tỉ lệ đạt của QA thủ công chỉ mang tính định hướng.</li></ul></section>`);
    html(`<section class="card"><h3>Chạy lại</h3><p class="muted" style="font-size:13.5px">Cần máy có GPU chạy CARLA 1.0 và dữ liệu nuScenes mini. Các bước chính:</p>
      <pre style="background:var(--line-2);padding:12px;border-radius:8px;overflow-x:auto;font-size:13px;margin:0"><code style="background:none;padding:0">python anchor_search.py ...        # chọn chỗ trên bản đồ
python export.py ...               # phát lại mọi cảnh × mọi biến thể, ghi cảm biến và nhãn
python detect.py ... &amp;&amp; python evaluate.py ...   # detector và mAP
python web_export.py --dataroot /workspace/data/nuscenes --out out/p5v2 --web web --extra town12=out/p5town12</code></pre>
      <p class="muted" style="font-size:13px;margin-top:10px">Dữ liệu nuScenes thuộc Motional, chỉ dùng cho mục đích phi thương mại theo giấy phép CC BY-NC-SA 4.0.</p></section>`);
  }

  // ---------- 6. manual QA ----------
  const QA_CHECK = {
    box_off: ["Box lệch", "lệch quá 1/4 kích thước, sai cỡ hoặc sai hướng", "labels"],
    missing: ["Thiếu nhãn", "xe, người nhìn rõ mà không có nhãn", "labels"],
    wrong_class: ["Sai lớp", "ví dụ xe tải ghi là ô tô", "labels"],
    floating: ["Lơ lửng / lún", "vật không chạm mặt đường", "labels"],
    implausible: ["Vật vô lý", "chủ yếu xe nằm trên vỉa hè", "scene"],
    penetration: ["Xuyên nhau", "vật cắm vào xe khác, tường, cây", "scene"],
    not_visible: ["Nhãn vật không nhìn thấy", "vật bị che hết hoặc chìm trong sương, bóng tối mà vẫn giữ nhãn", ""],
    weather: ["Sai thời tiết", "ví dụ fog mà không thấy sương", ""],
    hazard: ["Tình huống vô lý", "vật cản không nằm trong làn xe mình", ""],
  };
  const QA_GROUP = { labels: "Chất lượng nhãn", scene: "Độ hợp lý của cảnh", "": "Khác" };
  const meter = (p, cls = "") => `<span class="meter ${cls}"><i style="width:${Math.max(1, p * 100)}%"></i></span>`;

  function qaPage() {
    const Q = S.qa;
    html(pageHead("QA thủ công", "Nhóm xem tận mắt một mẫu khung đã gán nhãn và đánh dấu 9 loại lỗi.", Q ? `<ul>
      <li>Số đo tự động không bắt được mọi lỗi, nên cần người xem. Mỗi phiếu là 6 ảnh camera của một khung, vẽ sẵn nhãn 3D.</li>
      <li>${Q.frames} khung, chia đều ${Object.keys(Q.by_variant).length} loại biến thể (mỗi loại ${Object.values(Q.by_variant)[0].frames} khung), trộn các cảnh.</li>
      <li>4 người chấm, mỗi khung một người chấm chính.${Q.agreement ? ` ${Q.agreement.frames} khung (20%) có thêm người thứ hai chấm lại để đo độ đồng thuận.` : ""}</li>
      <li>Nhãn được giữ vẽ bằng mặt nạ màu và hộp 3D; nhãn bị lọc vẽ bằng khung đỏ mảnh (không tính là lỗi).</li></ul>` : ""));
    if (!Q) {
      html(`<div class="note warn">Chưa có kết quả QA trong <code>data/summary.js</code>. Chạy <code>qa.py merge</code> rồi <code>web_export.py --summary</code>.</div>`);
      return;
    }
    const ci = ([a, b]) => `khoảng tin cậy 95%: ${Math.round(a * 100)}–${Math.round(b * 100)}%`;
    const kpi = (v, l, s) => `<div class="card kpi"><div class="v">${pct(v * 100, 0)}</div>${meter(v, v >= 0.8 ? "good" : "warn")}<div class="l" style="margin-top:6px">${l} ${info(s)}</div></div>`;
    html(`<section class="grid g3">
      ${kpi(Q.groups.labels.pass_rate, "khung đạt về <b>chất lượng nhãn</b>", `Không lệch, không thiếu, không sai lớp, không lơ lửng. ${ci(Q.groups.labels.ci95)}`)}
      ${kpi(Q.groups.scene.pass_rate, "khung đạt về <b>độ hợp lý của cảnh</b>", `Không có vật vô lý, không xuyên nhau. ${ci(Q.groups.scene.ci95)}`)}
      ${kpi(Q.pass_rate, "khung đạt <b>cả 9 mục</b>", `Thêm: thời tiết, nhãn vật bị che, tình huống. ${ci(Q.pass_ci95)}`)}
    </section>`);

    const A = Q.agreement;
    html(`<section class="card">${head("h3", "Lỗi theo từng mục", `Tỉ lệ khung có lỗi đó trong ${Q.frames} khung. Một khung có thể có nhiều lỗi.${A ? " Cột cuối: tỉ lệ khung mà hai người chấm ghi giống nhau cho mục đó." : ""}`)}
      <div class="table-wrap"><table><thead><tr><th>Mục</th><th>Nhóm</th><th class="num">Khung lỗi</th><th style="width:30%">Tỉ lệ</th>${A ? '<th class="num">Hai người ghi giống</th>' : ""}</tr></thead><tbody>
      ${Object.entries(QA_CHECK).map(([k, [name, what, g]]) => {
        const e = Q.errors[k] / Q.frames;
        return `<tr><td><b>${name}</b> ${info(what)}</td><td style="font-size:13px">${QA_GROUP[g]}</td>
          <td class="num">${Q.errors[k]}</td><td>${meter(e, e >= 0.15 ? "bad" : e >= 0.05 ? "warn" : "")} ${pct(e * 100, 1)}</td>
          ${A ? `<td class="num">${pct(A.per_check_agree[k] * 100, 0)}</td>` : ""}</tr>`;
      }).join("")}
      </tbody></table></div></section>`);

    const vs = Object.entries(Q.by_variant).sort((a, b) => b[1].pass_rate - a[1].pass_rate);
    const vlabel = (v) => {
      const p = parseVariant(v);
      const parts = ["weather", "hazard", "rig", "map"].filter((d) => p[d] !== DIMS[d].def).map((d) => `${ICON[p[d]]} ${DIMS[d].opts[p[d]]}`);
      return parts.length ? parts.join(" + ") : `${ICON.clear} Trời quang, bản gốc`;
    };
    html(`<section class="card">${head("h3", "Tỉ lệ đạt cả 9 mục theo biến thể", `Mỗi biến thể ${vs[0][1].frames} khung, nên mỗi khung là 5 điểm phần trăm: chênh lệch nhỏ giữa các hàng chưa có ý nghĩa. Bấm tên để xem biến thể trong trang Khám phá.`)}
      <div class="table-wrap"><table><thead><tr><th>Biến thể</th><th class="num">Khung</th><th style="width:40%">Đạt cả 9 mục</th></tr></thead><tbody>
      ${vs.map(([v, r]) => `<tr><td><a href="#/kham-pha?v=${v}">${vlabel(v)}</a></td><td class="num">${r.frames}</td><td>${meter(r.pass_rate, "good")} ${pct(r.pass_rate * 100, 0)}</td></tr>`).join("")}
      </tbody></table></div>
      <div class="note warn" style="margin-top:12px">${ICON.fog} Sương mù gần như không hiện trong ảnh. ${info('Thông số <code>fog</code> trong <code>variants.yaml</code> còn quá nhẹ, nên biến thể này trượt mục "sai thời tiết" ở phần lớn khung.')}</div></section>`);

    html(`<section class="grid g2">
      <div class="card"><h3>Khớp với số đo tự động</h3><ul style="padding-left:20px;margin:0;color:var(--ink-2)">
        <li><b>Xe trên vỉa hè</b> ↔ bản đồ không khớp ${info('Đường CARLA chỉ gần giống đường thật, nhiều hộp xe rơi ra ngoài làn. Xem <a href="#/vi-sao">Vì sao sim khác thật</a>.')}</li>
        <li><b>Box lệch</b> ↔ mô hình 3D sai cỡ ${info("Phần lớn là cọc tiêu, đúng lớp có mô hình 3D lệch kích thước nhiều.")}</li>
        <li><b>Thiếu nhãn ≈ 0</b> ↔ không có vật thiếu nhãn ${info("Số đo tự động cũng cho thấy gần như không có vùng pixel của vật nào mà thiếu nhãn.")}</li></ul></div>
      ${A ? `<div class="card">${head("h3", "Độ tin cậy của chính QA", `Đo trên ${A.frames} khung được hai người chấm. Cohen's kappa: 1 là đồng ý hoàn toàn, 0 là chỉ ngang mức ngẫu nhiên. Người chấm hiểu khác nhau về "vô lý" và "nhìn thấy" (hai mục này có tỉ lệ ghi giống thấp nhất).`)}
        <div class="stats" style="grid-template-columns:repeat(2,minmax(0,1fr))">
          <div class="stat"><div class="v">${f(A.group_kappa.labels, 2)}</div><div class="l">kappa nhóm nhãn</div></div>
          <div class="stat"><div class="v">${f(A.group_kappa.scene, 2)}</div><div class="l">kappa nhóm cảnh</div></div></div>
        <div class="note warn" style="margin-top:12px">Đồng thuận thấp: các tỉ lệ trên chỉ mang tính định hướng.</div></div>` : ""}
    </section>`);
  }

  route();
})();
