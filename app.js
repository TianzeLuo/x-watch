/* x-watch 前端：无依赖、无构建，直接读 data/*.json。 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const state = { meta: null, items: [], priority: "all", account: "all", q: "" };

  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ESC[c]);

  function rel(iso) {
    if (!iso) return "未知时间";
    const mins = Math.max(0, (Date.now() - Date.parse(iso)) / 60000);
    if (mins < 1) return "刚刚";
    if (mins < 60) return `${Math.round(mins)} 分钟前`;
    const hours = mins / 60;
    if (hours < 24) return `${Math.round(hours)} 小时前`;
    const days = hours / 24;
    if (days < 30) return `${Math.round(days)} 天前`;
    return new Date(iso).toLocaleDateString("zh-CN");
  }

  function stamp(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const now = new Date();
    const sameYear = d.getFullYear() === now.getFullYear();
    return d.toLocaleString("zh-CN", {
      ...(sameYear ? {} : { year: "numeric" }),
      month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit",
    });
  }

  function hoursUntil(iso) {
    const ms = Date.parse(iso) - Date.now();
    if (Number.isNaN(ms)) return null;
    return ms / 3600000;
  }

  function humanHours(h) {
    if (h === null) return "";
    if (h <= 0) return "已到点";
    if (h < 1) return "不到 1 小时";
    if (h < 24) return `约 ${Math.round(h)} 小时`;
    return `约 ${Math.round(h / 24)} 天`;
  }

  /* ---------- 顶部状态 ---------- */

  function renderStatus() {
    const el = $("#status");
    const m = state.meta;
    if (!m) {
      el.className = "status status--err";
      el.textContent = "数据读取失败";
      return;
    }
    const ageMin = (Date.now() - Date.parse(m.last_run || m.generated_at || 0)) / 60000;
    let cls = "status--ok";
    let text = `${rel(m.last_run)}检查`;

    if (m.status === "auth") {
      cls = "status--err";
      text = "cookie 失效 · 需重新导出";
    } else if (m.status === "error") {
      cls = "status--err";
      text = "上次运行失败";
    } else if (m.status === "ratelimit" || m.status === "network") {
      cls = "status--warn";
      text = `上次抓取异常 · ${rel(m.last_run)}`;
    } else if (m.status === "partial") {
      cls = "status--warn";
      text = `部分账号失败 · ${rel(m.last_run)}`;
    } else {
      // 心跳间隔由服务端给出，超过 2 倍还没发布就说明真的卡住了
      const hb = Number(m.heartbeat_minutes) || 180;
      if (ageMin > hb * 2 + 30) {
        cls = "status--warn";
        text = `已 ${Math.round(ageMin / 60)} 小时没有检查`;
      }
    }
    el.className = `status ${cls}`;
    el.textContent = text;
    el.title = m.error || `上次采集：${stamp(m.last_run)}`;
  }

  /* ---------- 重置面板 ---------- */

  const PRODUCT_NAME = { codex: "Codex", antigravity: "Antigravity" };

  // 服务端每 ≥1 小时才刷新一次 meta，这里按当前时间现场修正，
  // 让"预告到点"和"完成满 24 小时"这两种边界不用等下一次采集。
  function livePhase(st) {
    if (!st) return "idle";
    const age = (Date.now() - Date.parse(st.event_at || 0)) / 3600000;
    if (st.phase === "done") return age > 24 ? "idle" : "done";
    if (st.at) return Date.parse(st.at) <= Date.now() ? "due" : "announce";
    return age > 24 ? "idle" : "announce";
  }

  function resetCard(product, st, last) {
    const name = PRODUCT_NAME[product] || product;
    if (!st || livePhase(st) === "idle") {
      const hist = last && last.event_at
        ? `上次重置：${stamp(last.event_at)}${last.confirmed === false ? "（按预告，未确认）" : " 完成"}`
        : "最近没有重置动态";
      return `
        <div class="reset reset--idle">
          <div class="reset__head"><span class="reset__name">${name}</span>
            <span class="reset__chip">无预告</span></div>
          <div class="reset__main">${hist}</div>
        </div>`;
    }

    const view = livePhase(st);
    const quote = (st.zh || st.text || "").slice(0, 80);
    const link = st.url
      ? `<a class="reset__link" href="${esc(st.url)}" target="_blank" rel="noopener noreferrer">原文 →</a>`
      : "";

    if (view === "done") {
      const left = 24 - (Date.now() - Date.parse(st.event_at)) / 3600000;
      return `
        <div class="reset reset--done">
          <div class="reset__head"><span class="reset__name">${name}</span>
            <span class="reset__chip reset__chip--done">已完成</span></div>
          <div class="reset__main">${stamp(st.event_at)} 重置完成</div>
          <div class="reset__sub">${left > 0 ? `再过约 ${Math.round(left)} 小时收起` : "即将收起"}</div>
          <div class="reset__quote">“${esc(quote)}”</div>
          ${link}
        </div>`;
    }

    if (view === "due") {
      return `
        <div class="reset reset--due">
          <div class="reset__head"><span class="reset__name">${name}</span>
            <span class="reset__chip reset__chip--due">已到点</span></div>
          <div class="reset__main">预告时间已到，等待确认</div>
          <div class="reset__sub">预告：${stamp(st.at)}</div>
          <div class="reset__quote">“${esc(quote)}”</div>
          ${link}
        </div>`;
    }

    const left = st.at ? hoursUntil(st.at) : null;
    const when = st.at
      ? `${stamp(st.at)} · ${humanHours(left)}`
      : "时间未定";
    return `
      <div class="reset reset--announce">
        <div class="reset__head"><span class="reset__name">${name}</span>
          <span class="reset__chip reset__chip--announce">预告中</span></div>
        <div class="reset__main">${when}</div>
        <div class="reset__quote">“${esc(quote)}”</div>
        ${link}
      </div>`;
  }

  function renderResets() {
    const box = $("#resets");
    if (!box) return;
    const resets = (state.meta && state.meta.resets) || {};
    const last = (state.meta && state.meta.resets_last) || {};
    box.innerHTML = ["codex", "antigravity"]
      .map((p) => resetCard(p, resets[p] || null, last[p] || null))
      .join("");
  }

  /* ---------- 列表 ---------- */

  function renderAccounts() {
    const box = $("#accounts");
    const accounts = (state.meta && state.meta.accounts) || [];
    box.innerHTML = "";
    const mk = (label, value) => {
      const b = document.createElement("button");
      b.className = `chip${state.account === value ? " is-active" : ""}`;
      b.textContent = label;
      b.dataset.account = value;
      b.addEventListener("click", () => {
        state.account = value;
        renderAccounts();
        renderList();
      });
      box.appendChild(b);
    };
    mk("全部账号", "all");
    accounts.forEach((a) => mk(a.name || a.handle, a.handle));
  }

  function visible() {
    const q = state.q.trim().toLowerCase();
    return state.items.filter((it) => {
      if (state.priority !== "all" && String(it.priority) !== state.priority) return false;
      if (state.account !== "all" && it.handle !== state.account) return false;
      if (!q) return true;
      return [it.text, it.zh, it.context, it.handle, (it.tags || []).join(" ")]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }

  function card(it) {
    const prioClass = it.priority === 0 ? "card--p0" : "card--p1";
    const badgeClass = it.priority === 0 ? "badge--p0" : "badge--p1";
    const label = it.priority === 0 ? "P0" : "P1";
    const name = it.name || it.handle;
    const isReply = it.kind === "reply";
    const tags = (it.tags || []).slice(0, 4)
      .map((t) => `<span class="tag">#${esc(String(t).trim().replace(/\s+/g, "-"))}</span>`)
      .join(" ");

    const mediaList = Array.isArray(it.media) ? it.media.slice(0, 4) : [];
    const media = mediaList.length
      ? `<div class="media">${mediaList
          .map(
            (m) => `<a class="media__item" href="${esc(m.url)}" target="_blank" rel="noopener noreferrer">
              <img src="${esc(m.url)}" loading="lazy" alt="" onerror="this.closest('.media__item').remove()"></a>`
          )
          .join("")}</div>`
      : "";

    const textId = `t-${esc(it.id)}`;

    return `
      <article class="card ${prioClass}">
        <div class="card__head">
          <span class="who">${esc(name)}</span>
          <span class="handle">@${esc(it.handle)}</span>
          <span class="badge ${badgeClass}">${label}</span>
          ${isReply ? '<span class="badge">回复</span>' : ""}
          ${it.backfill ? '<span class="badge">初始导入</span>' : ""}
          <span class="time" title="${esc(stamp(it.created_at))}">${rel(it.created_at)}</span>
        </div>
        ${it.zh ? `<p class="zh">${esc(it.zh)}</p>` : ""}
        <p class="text clamped" id="${textId}">${esc(it.text)}</p>
        <button class="more" data-target="${textId}" hidden>展开全文</button>
        ${it.context ? `<blockquote class="quote">↳ ${esc(it.context)}</blockquote>` : ""}
        ${media}
        <div class="card__foot">
          ${tags}
          <a class="link" href="${esc(it.url)}" target="_blank" rel="noopener noreferrer">在 X 上看 →</a>
        </div>
      </article>`;
  }

  const expanded = new Set();

  // 按实际布局测量：只有真的超过 5 行才保留"展开全文"，
  // 否则按钮点了没反应，属于骗人。
  function applyClamp() {
    document.querySelectorAll("#list article").forEach((article) => {
      const p = article.querySelector(".text");
      const btn = article.querySelector(".more");
      if (!p || !btn) return;
      p.classList.remove("clamped");
      const natural = p.scrollHeight;
      const cs = getComputedStyle(p);
      const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.6 || 24;
      const limit = lh * 5 + 2;
      const need = natural > limit;
      btn.hidden = !need;
      if (!need) return;
      if (expanded.has(p.id)) {
        btn.textContent = "收起";
      } else {
        p.classList.add("clamped");
        btn.textContent = "展开全文";
      }
    });
  }

  function renderList() {
    const list = $("#list");
    const rows = visible();
    if (!rows.length) {
      list.innerHTML = `<div class="empty">${
        state.items.length ? "没有符合筛选条件的动态。" : "还没有数据。等下一轮采集，或者检查采集是否报错。"
      }</div>`;
      return;
    }
    list.innerHTML = rows.map(card).join("");
    applyClamp();
  }

  function renderStats() {
    const m = state.meta;
    const c = (m && m.counts) || {};
    $("#stats").textContent = state.items.length
      ? `共 ${state.items.length} 条 · 最近一轮抓取 ${c.fetched ?? "?"} 条，新增 ${c.new ?? "?"}，保留 ${c.kept ?? "?"}，丢弃 ${c.dropped ?? "?"}（含转推 ${c.retweets ?? 0}）`
      : "";
  }

  function failure(err) {
    $("#list").innerHTML = `
      <div class="empty">
        <p>读不到 <code>data/items.json</code>。</p>
        <p class="muted">用 <code>file://</code> 直接打开时浏览器会拦截本地读取。起一个静态服务器：
        <code>python -m http.server</code>，或者直接看 GitHub Pages。</p>
        <p class="muted">${esc(err && err.message ? err.message : err)}</p>
      </div>`;
    const el = $("#status");
    el.className = "status status--err";
    el.textContent = "数据读取失败";
  }

  async function boot() {
    try {
      const bust = `?t=${Date.now()}`;
      const [meta, items] = await Promise.all([
        fetch(`data/meta.json${bust}`, { cache: "no-store" }).then((r) => {
          if (!r.ok) throw new Error(`meta.json ${r.status}`);
          return r.json();
        }),
        fetch(`data/items.json${bust}`, { cache: "no-store" }).then((r) => {
          if (!r.ok) throw new Error(`items.json ${r.status}`);
          return r.json();
        }),
      ]);
      state.meta = meta;
      state.items = Array.isArray(items) ? items : [];
      document.title = meta.title || "x-watch";
      renderStatus();
      renderResets();
      renderAccounts();
      renderList();
      renderStats();
    } catch (err) {
      failure(err);
    }
  }

  document.querySelectorAll("#prio .chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#prio .chip").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      state.priority = btn.dataset.priority;
      renderList();
    });
  });

  $("#list").addEventListener("click", (ev) => {
    const btn = ev.target.closest(".more");
    if (!btn) return;
    const p = document.getElementById(btn.dataset.target);
    if (!p) return;
    const clamped = p.classList.toggle("clamped");
    if (clamped) expanded.delete(p.id);
    else expanded.add(p.id);
    btn.textContent = clamped ? "展开全文" : "收起";
  });

  const q = $("#q");
  let timer;
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      state.q = q.value;
      renderList();
    }, 120);
  });

  let resizeTimer;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(applyClamp, 150);
  });

  setInterval(() => {
    renderStatus();
    renderResets();
    if (state.items.length) renderList();
  }, 60000);

  boot();
})();
