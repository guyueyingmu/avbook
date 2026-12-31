/* AvBook 前端公共基础：toast / 复制文本 / JSON API 封装（window.AVBook 命名空间） */
(function () {
  "use strict";

  // ---------- Toast ----------
  var toastEl = null;
  var toastTimer = null;
  function toast(msg) {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "toast";
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove("show"); }, 1800);
  }

  // ---------- 复制文本（剪贴板 API + 兜底） ----------
  function copyText(text, okMsg) {
    if (!text) return;
    function done() { toast(okMsg || "已复制到剪贴板"); }
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); done(); } catch (err) { toast("复制失败，请手动复制"); }
      document.body.removeChild(ta);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, fallback);
    } else {
      fallback();
    }
  }

  // ---------- 复制磁链 / ED2K ----------
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-copy]");
    if (!btn) return;
    e.preventDefault();
    copyText(btn.getAttribute("data-copy") || "");
  });

  // ---------- ED2K 文件名右键：直接复制原始 ed2k 链接 ----------
  // ed2k://|file|... 含未编码的 |，不是合法 URL，浏览器右键菜单的「复制链接地址」复制不到；
  // 这里拦截右键，直接复制 a 的原始 href（磁链是合法 URL，右键菜单可正常复制）。
  document.addEventListener("contextmenu", function (e) {
    var a = e.target.closest ? e.target.closest('a[href^="ed2k://"]') : null;
    if (!a) return;
    e.preventDefault();
    copyText(a.getAttribute("href") || "", "已复制 ED2K 链接");
  });

  // ---------- ED2K 文件名点击：同磁链一样唤起本机客户端，不跳空白页 ----------
  // 浏览器直接导航到 ed2k:// 时，未注册协议会停在空白页；这里阻止默认跳转，
  // 改用隐藏 iframe 尝试唤起 ed2k 客户端（未注册时页面保持不动）。
  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest('a[href^="ed2k://"]') : null;
    if (!a) return;
    e.preventDefault();
    var url = a.getAttribute("href") || "";
    if (!url) return;
    var fr = document.createElement("iframe");
    fr.style.display = "none";
    fr.src = url;
    document.body.appendChild(fr);
    window.setTimeout(function () {
      if (fr.parentNode) fr.parentNode.removeChild(fr);
    }, 2000);
  });

  // ---------- JSON API 封装 ----------
  function apiRequest(url, opts) {
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () {
        return { ok: false, error: "服务器回应异常（" + r.status + "）" };
      });
    }).then(function (j) {
      if (!j || !j.ok) throw new Error((j && j.error) || "操作失败");
      return j.data;
    });
  }
  function apiGet(url) {
    return apiRequest(url, { method: "GET" });
  }
  function apiPost(url, payload) {
    return apiRequest(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {})
    });
  }

  window.AVBook = {
    toast: toast,
    copyText: copyText,
    apiRequest: apiRequest,
    apiGet: apiGet,
    apiPost: apiPost
  };
})();
