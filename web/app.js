"use strict";

// ====== 场所与市场元数据 =================================================
const VENUE_META = {
  binance:     { label: "Binance",     short: "BN", order: 0 },
  hyperliquid: { label: "Hyperliquid", short: "HL", order: 1 },
  sodex:       { label: "SoDEX",       short: "SX", order: 2 },
};
const VENUE_ORDER = ["binance", "hyperliquid", "sodex"];
const vLabel = (v) => (VENUE_META[v] || {}).label || v;
const vShort = (v) => (VENUE_META[v] || {}).short || v;
const vOrder = (v) => (VENUE_META[v] || { order: 99 }).order;

const STALE_MS = 12000;
const WARN_BPS = 30;

const MARKETS = {
  US:     { label: "美股", tz: "America/New_York", rth: [[570, 960]], pre: [240, 570], after: [960, 1200] },
  JP:     { label: "日股", tz: "Asia/Tokyo",       rth: [[540, 690], [750, 900]] },
  KR:     { label: "韩股", tz: "Asia/Seoul",       rth: [[540, 930]] },
  CN:     { label: "A股",  tz: "Asia/Shanghai",    rth: [[570, 690], [780, 900]] },
  HK:     { label: "港股", tz: "Asia/Hong_Kong",   rth: [[570, 720], [780, 960]] },
  CRYPTO: { label: "加密", always: true },
};
const PHASE_LABEL = { rth: "盘中", pre: "盘前", after: "盘后", closed: "休市" };
const PHASE_RANK = { rth: 0, pre: 1, after: 2, closed: 3 };

function marketClock(tz) {
  const p = new Intl.DateTimeFormat("en-US", {
    timeZone: tz, hour12: false, weekday: "short", hour: "2-digit", minute: "2-digit",
  }).formatToParts(new Date());
  const get = (t) => (p.find((x) => x.type === t) || {}).value;
  const dow = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 }[get("weekday")];
  let hh = parseInt(get("hour"), 10); if (hh === 24) hh = 0;
  return { dow, min: hh * 60 + parseInt(get("minute"), 10) };
}
function phaseOf(marketKey) {
  const m = MARKETS[marketKey] || MARKETS.US;
  if (m.always) return "rth";
  const { dow, min } = marketClock(m.tz);
  if (dow === 0 || dow === 6) return "closed";
  for (const [o, c] of m.rth) if (min >= o && min < c) return "rth";
  if (m.pre && min >= m.pre[0] && min < m.pre[1]) return "pre";
  if (m.after && min >= m.after[0] && min < m.after[1]) return "after";
  return "closed";
}

const round2 = (x) => Math.round(x * 100) / 100;
const fmtAmt = (x) => (x >= 0 ? "+" : "") + x.toFixed(Math.abs(x) < 1 ? 4 : 2);
const fmtPct = (p) => (p >= 0 ? "+" : "") + p.toFixed(2) + "%";
const fmtPrice = (x) => Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const changeClass = (amt, stale) => stale ? "muted" : (amt >= 0 ? "up" : "down");
const fmtFunding = (x) => (x >= 0 ? "+" : "") + (x * 100).toFixed(4) + "%";

// ====== 原始数据 (非响应式, 高频写入; 定时聚合成响应式行) ================
const boardStore = new Map();   // canonical -> { marks: Map(venue->{mark,t}), prevDay, prevVenue }
const venuesSet = new Set();
const indexStore = new Map();   // symbol -> {coin,label,market,mark_px,prev_day_px,t}
let marketMap = {};
const marketOf = (name) => marketMap[name] || "US";
const isStale = (d) => Date.now() - d.t > STALE_MS;

function maxSpread(marks) {
  const legs = [...marks.entries()].filter(([, d]) => d.mark != null);
  let best = null;
  for (let i = 0; i < legs.length; i++) {
    for (let j = i + 1; j < legs.length; j++) {
      let [va, da] = legs[i], [vb, db] = legs[j];
      if (vOrder(vb) < vOrder(va)) { [va, da, vb, db] = [vb, db, va, da]; }
      const pa = round2(da.mark), pb = round2(db.mark);
      const diff = round2(pa - pb), mid = (pa + pb) / 2;
      const bps = mid === 0 ? 0 : (pa - pb) / mid * 1e4;
      const stale = isStale(da) || isStale(db);
      if (best === null || Math.abs(diff) > Math.abs(best.diff)) best = { diff, bps, a: va, b: vb, stale };
    }
  }
  return best;
}

// 把一个标的的原始数据整理成一行 (含展示字段与排序键)
function boardRow(name) {
  const e = boardStore.get(name);
  const ms = maxSpread(e.marks);
  const venues = {};
  for (const v of VENUE_ORDER) {
    const d = e.marks.get(v);
    if (d) venues[v] = { v: d.mark, stale: isStale(d) };
  }
  let spread;
  if (ms) {
    const cls = ms.stale ? "muted" : (Math.abs(ms.bps) >= WARN_BPS ? "warn" : (ms.diff >= 0 ? "up" : "down"));
    spread = { has: true, cls,
      main: (ms.diff >= 0 ? "+" : "") + ms.diff.toFixed(2),
      sub: `${vShort(ms.a)}/${vShort(ms.b)} · ${ms.bps >= 0 ? "+" : ""}${ms.bps.toFixed(1)}bps` };
  } else { spread = { has: false }; }

  const cd = e.prevVenue ? e.marks.get(e.prevVenue) : null;
  let chg = null;
  if (cd && cd.mark != null && e.prevDay) {
    const amt = cd.mark - e.prevDay, pct = amt / e.prevDay * 100, st = isStale(cd);
    chg = { text: `${fmtAmt(amt)} / ${fmtPct(pct)}`, cls: changeClass(amt, st), pct };
  }
  const funding = VENUE_ORDER
    .map((v) => {
      const d = e.marks.get(v);
      if (!d || d.funding == null) return null;
      return {
        venue: v,
        raw: d.funding,
        text: `${vShort(v)} ${fmtFunding(d.funding)}`,
        cls: changeClass(d.funding, isStale(d)),
      };
    })
    .filter(Boolean);
  const fundingAbs = funding.length ? Math.max(...funding.map((f) => Math.abs(f.raw))) : -Infinity;
  const mk = marketOf(name), ph = phaseOf(mk), m = MARKETS[mk] || MARKETS.US, open = ph === "rth";
  return {
    canonical: name, venues, spread, chg, funding,
    session: { label: PHASE_LABEL[ph], open }, sessionRank: PHASE_RANK[ph],
    market: { open, text: m.label + (open ? "交易中" : "休市") },
    maxAbs: ms ? Math.abs(ms.diff) : -1, chgSort: chg ? chg.pct : -Infinity, fundingAbs,
  };
}

function idxRow(it) {
  const stale = Date.now() - it.t > STALE_MS;
  let chg = null;
  if (it.mark_px != null && it.prev_day_px) {
    const amt = it.mark_px - it.prev_day_px, pct = amt / it.prev_day_px * 100;
    chg = { text: `${fmtAmt(amt)} / ${fmtPct(pct)}`, cls: changeClass(amt, stale) };
  }
  const ph = phaseOf(it.market), m = MARKETS[it.market] || MARKETS.US, open = ph === "rth";
  return {
    symbol: it.coin, label: it.label,
    priceText: it.mark_px != null ? fmtPrice(it.mark_px) : "-", stale,
    chg, session: { label: PHASE_LABEL[ph], open },
    market: { open, text: m.label + (open ? "交易中" : "休市") },
  };
}

// ====== Vue 应用 =========================================================
const { createApp, ref, onMounted } = Vue;

createApp({
  setup() {
    const boardRows = ref([]);
    const indexRows = ref([]);
    const venueCols = ref([]);
    const connected = ref(false);
    const syncText = ref("同步信息加载中…");
    const sortState = ref([{ key: "maxAbs", dir: -1 }, { key: "session", dir: 1 }]);

    function cmp(a, b) {
      for (const { key, dir } of sortState.value) {
        let r = 0;
        if (key === "maxAbs") r = (a.maxAbs - b.maxAbs) * dir;
        else if (key === "chgSort") r = (a.chgSort - b.chgSort) * dir;
        else if (key === "fundingAbs") r = (a.fundingAbs - b.fundingAbs) * dir;
        else if (key === "session") r = (a.sessionRank - b.sessionRank) * dir;
        else if (key === "symbol") r = a.canonical < b.canonical ? -dir : a.canonical > b.canonical ? dir : 0;
        if (r !== 0) return r;
      }
      return a.canonical < b.canonical ? -1 : 1;
    }
    function toggleSort(key) {
      const ks = sortState.value;
      if (ks[0] && ks[0].key === key) ks[0].dir *= -1;
      else sortState.value = [{ key, dir: key === "session" ? 1 : -1 }, ...ks.filter((s) => s.key !== key)];
      rebuild();
    }
    function clearSort() {
      sortState.value = [];
      rebuild();
    }
    function arrow(key) {
      const i = sortState.value.findIndex((s) => s.key === key);
      if (i < 0) return '<span class="arw">⇅</span>';
      const d = sortState.value[i].dir > 0 ? "▲" : "▼";
      const ord = sortState.value.length > 1 ? `<sub>${i + 1}</sub>` : "";
      return `<span class="arw on">${d}${ord}</span>`;
    }

    function rebuild() {
      venueCols.value = VENUE_ORDER.filter((v) => venuesSet.has(v)).map((v) => ({ key: v, label: vLabel(v) }));
      const rows = [...boardStore.keys()].map(boardRow);
      rows.sort(cmp);
      boardRows.value = rows;
      indexRows.value = [...indexStore.values()].map(idxRow);
    }

    // ---- WebSocket ----
    function connect() {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws`);
      ws.onopen = () => { connected.value = true; };
      ws.onclose = () => { connected.value = false; setTimeout(connect, 2000); };
      ws.onerror = () => ws.close();
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === "quoteSnapshot") msg.data.forEach(onQuote);
        else if (msg.type === "quote") onQuote(msg.data);
        else if (msg.type === "indexSnapshot") msg.data.forEach(onIndex);
        else if (msg.type === "index") onIndex(msg.data);
        else if (msg.type === "sync") onSync(msg.data);
      };
    }
    function onQuote(d) {
      venuesSet.add(d.venue);
      let e = boardStore.get(d.canonical);
      if (!e) { e = { marks: new Map(), prevDay: null, prevVenue: null }; boardStore.set(d.canonical, e);
                if (!(d.canonical in marketMap)) loadMarkets(); }
      e.marks.set(d.venue, { mark: d.mark_px, funding: d.funding, t: Date.now() });
      if (d.prev_day_px != null) { e.prevDay = d.prev_day_px; e.prevVenue = d.venue; }
    }
    function onIndex(d) { indexStore.set(d.coin, { ...d, t: Date.now() }); }
    async function loadMarkets() {
      try {
        const j = await (await fetch("/api/symbols")).json();
        marketMap = j.markets || {};
        if (j.sync) onSync(j.sync);
      } catch (e) { /* 默认 US */ }
    }
    function onSync(s) {
      if (s.markets) marketMap = s.markets;
      const keep = new Set(s.symbols || []);
      if (keep.size) for (const n of [...boardStore.keys()]) if (!keep.has(n)) boardStore.delete(n);
      const SRC = { discovery: "自动发现", config: "配置清单", "config-fallback": "配置兜底(发现失败)" };
      const when = s.last_sync ? new Date(s.last_sync).toLocaleString() : "—";
      const vs = (s.venues || []).map(vLabel).join(" ∩ ");
      syncText.value = `共 ${s.count ?? boardStore.size} 个共同标的 · 来源 ${SRC[s.source] || s.source || ""}${vs ? " (" + vs + ")" : ""} · 最近同步 ${when}`;
    }

    onMounted(() => {
      setInterval(rebuild, 700);
      loadMarkets();
      connect();
    });

    return { boardRows, indexRows, venueCols, connected, syncText, toggleSort, clearSort, arrow };
  },
}).use(ElementPlus).mount("#app");
