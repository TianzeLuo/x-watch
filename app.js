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
    return d.toLocaleString("zh-CN", {
      month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit",
    });
  }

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
    let text = `${rel(m.last_run)}更新`;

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
    } else if (ageMin > 180) {
      cls = "status--warn";
      text = `已 ${Math.round(ageMin / 60)} 小时未更新`;
    }
    el.className = `status ${cls}`;
    el.textContent = text;
    el.title = m.error || `上次采集：${stamp(m.last_run)}`;
  }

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
    const tags = (it.tags || []).slice(0, 4).map((t) => `<span class="tag">#${esc(t)}</span>`).join(" ");
    const long = (it.text || "").length > 240;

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
        <p class="text${long ? " clamped" : ""}">${esc(it.text)}</p>
        ${it.context ? `<blockquote class="quote">↳ ${esc(it.context)}</blockquote>` : ""}
        <div class="card__foot">
          ${tags}
          <a class="link" href="${esc(it.url)}" target="_blank" rel="noopener noreferrer">在 X 上看 →</a>
        </div>
      </article>`;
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
      document.title = (meta.title || "x-watch");
      renderStatus();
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

  const q = $("#q");
  let timer;
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      state.q = q.value;
      renderList();
    }, 120);
  });

  setInterval(() => {
    renderStatus();
    if (state.items.length) renderList();
  }, 60000);

  boot();
})();
