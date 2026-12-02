/* 水智绿算 · 前端交互 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const messagesEl = $("#messages");
  const inputEl = $("#input");
  const formEl = $("#composer");
  const sendBtn = $("#send");

  const state = {
    history: [],
    sessionId: "s-" + Math.random().toString(36).slice(2, 10),
    busy: false,
    catalog: null,
  };

  /* ------------------------------------------------------------ 工具函数 */
  const fmt = (v, d = 0) =>
    v === null || v === undefined || Number.isNaN(Number(v))
      ? "–"
      : Number(v).toLocaleString("zh-CN", { minimumFractionDigits: d, maximumFractionDigits: d });

  function fmtHours(h) {
    h = Number(h) || 0;
    if (h >= 1e6) return (h / 1e6).toFixed(2) + " M";
    if (h >= 1e4) return (h / 1e4).toFixed(1) + " 万";
    return fmt(h);
  }

  function fmtEnergy(kwh) {
    kwh = Number(kwh) || 0;
    if (kwh >= 1e8) return (kwh / 1e8).toFixed(2) + " 亿 kWh";
    if (kwh >= 1e4) return (kwh / 1e4).toFixed(1) + " 万 kWh";
    return fmt(kwh) + " kWh";
  }

  function fmtCarbon(t) {
    t = Number(t) || 0;
    if (t >= 1e4) return (t / 1e4).toFixed(2) + " 万 t";
    return fmt(t, t < 10 ? 2 : 1) + " t";
  }

  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function inline(s) {
    let out = esc(s);
    out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    return out;
  }

  /* 轻量 Markdown 渲染：标题 / 表格 / 列表 / 引用 / 代码 / 粗体 */
  function md(src) {
    const lines = String(src || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let para = [];
    let i = 0;

    const flush = () => {
      if (para.length) {
        out.push("<p>" + inline(para.join(" ")) + "</p>");
        para = [];
      }
    };

    while (i < lines.length) {
      const line = lines[i];

      if (/^```/.test(line)) {
        flush();
        const buf = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
        i++;
        out.push("<pre><code>" + esc(buf.join("\n")) + "</code></pre>");
        continue;
      }

      if (!line.trim()) { flush(); i++; continue; }

      let m = line.match(/^(#{1,6})\s+(.*)$/);
      if (m) {
        flush();
        const lvl = Math.min(6, m[1].length + 2);
        out.push(`<h${lvl}>${inline(m[2])}</h${lvl}>`);
        i++;
        continue;
      }

      if (/^\|/.test(line) && /^\|?[\s:|-]+\|/.test(lines[i + 1] || "")) {
        flush();
        const cells = (row) => row.split("|").slice(1, -1).map((c) => c.trim());
        const head = cells(line);
        i += 2;
        const rows = [];
        while (i < lines.length && /^\|/.test(lines[i])) rows.push(cells(lines[i++]));
        const th = head.map((c) => `<th>${inline(c)}</th>`).join("");
        const tb = rows
          .map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>")
          .join("");
        out.push(`<table><thead><tr>${th}</tr></thead><tbody>${tb}</tbody></table>`);
        continue;
      }

      if (/^[-*]\s+/.test(line)) {
        flush();
        const items = [];
        while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
          items.push(lines[i++].replace(/^[-*]\s+/, ""));
        }
        out.push("<ul>" + items.map((x) => `<li>${inline(x)}</li>`).join("") + "</ul>");
        continue;
      }

      if (/^\d+\.\s+/.test(line)) {
        flush();
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
          items.push(lines[i++].replace(/^\d+\.\s+/, ""));
        }
        out.push("<ol>" + items.map((x) => `<li>${inline(x)}</li>`).join("") + "</ol>");
        continue;
      }

      if (/^>\s?/.test(line)) {
        flush();
        const buf = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) {
          buf.push(lines[i++].replace(/^>\s?/, ""));
        }
        out.push("<blockquote>" + buf.map((x) => inline(x)).join("<br>") + "</blockquote>");
        continue;
      }

      if (/^-{3,}$/.test(line.trim())) { flush(); i++; continue; }

      para.push(line.trim());
      i++;
    }
    flush();
    return out.join("\n");
  }

  /* ------------------------------------------------------------ 消息渲染 */
  const TOOL_LABEL = {
    estimate_training: "算力测算",
    estimate_inference: "推理测算",
    compare_models: "模型比选",
    plan_green_offset: "水电中和",
    search_knowledge: "知识检索",
  };

  function addMessage(role, html, meta) {
    const wrap = document.createElement("div");
    wrap.className = "msg " + role;
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = role === "user" ? "我" : "智";
    const bubble = document.createElement("div");
    bubble.className = "bubble md";
    bubble.innerHTML = html;
    if (meta) {
      const m = document.createElement("div");
      m.className = "msg-meta";
      m.innerHTML = meta;
      bubble.appendChild(m);
    }
    wrap.appendChild(avatar);
    wrap.appendChild(bubble);
    messagesEl.appendChild(wrap);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return bubble;
  }

  function traceHtml(steps) {
    if (!steps || !steps.length) return "";
    const chips = steps
      .map((s) => {
        if (s.type === "llm") return `<span class="chip">LLM 规划<span class="t">${s.elapsed_ms || 0}ms</span></span>`;
        const label = TOOL_LABEL[s.name] || s.name;
        const cls = s.ok ? "ok" : "fail";
        const t = s.elapsed_ms !== undefined ? `<span class="t">${s.elapsed_ms}ms</span>` : "";
        return `<span class="chip ${cls}" title="${esc(s.name)}">${esc(label)} ${s.ok ? "✓" : "✗"}${t}</span>`;
      })
      .join("");
    return `<div class="trace">${chips}</div>`;
  }

  function typingBubble() {
    const wrap = document.createElement("div");
    wrap.className = "msg assistant";
    wrap.id = "typing";
    wrap.innerHTML =
      '<div class="avatar">智</div><div class="bubble"><span class="typing"><i></i><i></i><i></i> 正在编排工具与测算…</span></div>';
    messagesEl.appendChild(wrap);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function removeTyping() {
    const el = $("#typing");
    if (el) el.remove();
  }

  /* ------------------------------------------------------------ 右侧面板 */
  function updatePanel(data) {
    if (!data) return;
    let est = data.estimate || null;
    let plan = data.offset || null;

    if (!est && Array.isArray(data.items) && data.items.length) {
      est = data.items.reduce((a, b) =>
        (b.carbon?.emissions_t || 0) > (a.carbon?.emissions_t || 0) ? b : a
      );
    }
    if (!est && data.required_kwh) {
      $("#kpi-gpu").textContent = "–";
      $("#kpi-hours").textContent = "–";
      $("#kpi-energy").textContent = fmtEnergy(data.required_kwh);
      $("#kpi-carbon").textContent = fmtCarbon(data.emissions_t);
      return;
    }
    if (!est) return;

    $("#kpi-gpu").textContent = fmt(est.compute?.gpu_count);
    $("#kpi-hours").textContent = fmtHours(est.compute?.gpu_hours);
    $("#kpi-energy").textContent = fmtEnergy(est.energy?.facility_kwh);
    $("#kpi-carbon").textContent = fmtCarbon(est.carbon?.emissions_t);

    const now = Number(est.carbon?.emissions_t) || 0;
    const factor = Number(est.carbon?.grid_factor) || 0.5568;
    const yunnan = now * (0.1974 / factor);
    const max = Math.max(now, yunnan, 1);
    const setBar = (id, value, text) => {
      const bar = $("#" + id);
      const label = $("#" + id + "-v");
      if (!bar) return;
      bar.style.width = Math.min(100, (value / max) * 100) + "%";
      if (label) label.textContent = text;
    };
    $("#chart").hidden = false;
    setBar("bar-now", now, fmtCarbon(now));
    setBar("bar-yunnan", yunnan, fmtCarbon(yunnan));
    setBar("bar-green", 0, "≈ 0");

    const list = (est.assumptions || []).slice(0, 5);
    $("#assumptions").innerHTML = list.length
      ? "<b>测算假设</b><ul>" + list.map((a) => `<li>${esc(a)}</li>`).join("") + "</ul>"
      : "";
  }

  /* ------------------------------------------------------------ 发送 */
  async function send(text) {
    if (state.busy) return;
    text = (text || "").trim();
    if (!text) return;

    state.busy = true;
    sendBtn.disabled = true;
    addMessage("user", md(text));
    typingBubble();
    inputEl.value = "";
    autoGrow();

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          history: state.history.slice(-8),
          session_id: state.sessionId,
        }),
      });
      const payload = await resp.json();
      removeTyping();

      if (!payload.ok) {
        addMessage("assistant", md("**请求失败**：" + (payload.error || "未知错误")));
        return;
      }

      const modeLabel =
        payload.mode === "llm"
          ? `大模型 · ${payload.elapsed_ms} ms`
          : payload.mode === "offline-fallback"
          ? `离线兜底 · ${payload.elapsed_ms} ms`
          : `内置规划器 · ${payload.elapsed_ms} ms`;

      const meta = `<span>${esc(modeLabel)}</span>` + (payload.error ? `<span>接口：${esc(payload.error)}</span>` : "");
      const bubble = addMessage("assistant", md(payload.answer) + traceHtml(payload.steps));
      const m = document.createElement("div");
      m.className = "msg-meta";
      m.innerHTML = meta;
      bubble.appendChild(m);

      updatePanel(payload.data);
      state.history.push({ role: "user", content: text });
      state.history.push({ role: "assistant", content: payload.answer });
    } catch (err) {
      removeTyping();
      addMessage("assistant", md("**网络异常**：" + err.message + "\n\n请确认服务仍在运行。"));
    } finally {
      state.busy = false;
      sendBtn.disabled = false;
      inputEl.focus();
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }
  }

  /* ------------------------------------------------------------ 初始化 */
  function autoGrow() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(132, inputEl.scrollHeight) + "px";
  }

  async function boot() {
    try {
      const health = await (await fetch("/api/health")).json();
      const status = $("#status");
      const text = $("#status-text");
      if (health.mode === "llm") {
        status.classList.add("online");
        text.textContent = `大模型已接入 · ${health.model}`;
      } else {
        status.classList.add("offline");
        text.textContent = "内置规划器模式 · 无需密钥";
      }
      $("#kb-badge").textContent = `${health.kb.documents} 篇`;
      $("#model-count").textContent = health.catalog.models;
    } catch (e) {
      $("#status-text").textContent = "服务未连接";
    }

    try {
      const kb = await (await fetch("/api/knowledge")).json();
      $("#kb-list").innerHTML = (kb.documents || [])
        .slice(0, 7)
        .map((d) => `<li><i>◆</i><b>${esc(d.title)}</b></li>`)
        .join("");
    } catch (e) {
      /* 知识库目录失败不影响主流程 */
    }

    addMessage(
      "assistant",
      md(
        "你好，我是**水智绿算**——水利工程大模型算力与碳中和评估助手。\n\n" +
          "我可以完成三类任务：\n\n" +
          "1. **算力测算**：给定模型规模与训练天数，算出 GPU 数量、卡时、耗电与费用；\n" +
          "2. **碳排与中和**：把耗电折算为碳排放，再折算为需要多少水电、多少过流水量；\n" +
          "3. **方案比选**：对比 7B / 32B / 70B 等规模，给出更绿色的替代路径。\n\n" +
          "试试左侧的快捷提问，或直接输入你的场景。"
      ) +
        '<div class="trace"><span class="chip ok">知识库已加载</span><span class="chip ok">5 个工具待命</span><span class="chip">离线可用</span></div>'
    );

    // 支持 #q=... 深链，便于演示与分享
    if (location.hash.startsWith("#q=")) {
      const q = decodeURIComponent(location.hash.slice(3));
      if (q) send(q);
    }
  }

  formEl.addEventListener("submit", (e) => {
    e.preventDefault();
    send(inputEl.value);
  });

  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send(inputEl.value);
    }
  });
  inputEl.addEventListener("input", autoGrow);

  document.querySelectorAll("#presets button").forEach((btn) => {
    btn.addEventListener("click", () => send(btn.dataset.q));
  });

  boot();
})();
