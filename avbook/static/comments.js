/* AvBook 详情页评论区：giscus（评论实体在 GitHub Discussions，本站只嵌 iframe）。
   · 配置由服务端渲染在 #comment-box 的 data-* 属性（config.toml [giscus]，缺省用内置默认）；
     关闭评论区时服务端不渲染 #comment-box，本脚本直接退出
   · term = <prefix>:<影片 id>（movie:<mid>），每部影片一条讨论
   · GitHub 登录回跳 ?giscus=<session> 是整页跳转：脚本加载即消费并洗干净地址栏
   · 加载超过 8 秒给「去 GitHub 讨论区」直链兜底（国内网络不稳）
   本文件是普通全局脚本（非 module），放在详情页底部、#comment-box 之后。 */
(function () {
  "use strict";

  var GISCUS_SRC = "https://giscus.app/client.js";
  var SESSION_KEY = "giscus-session";           // giscus client.js 写死的键
  var TIMEOUT_MS = 8000;
  var box = document.getElementById("comment-box");
  if (!box) return;

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;" }[c];
    });
  }

  /* 收下 ?giscus=<session>，返回是否消费过登录回跳 */
  function consumeLoginReturn() {
    var url;
    try { url = new URL(location.href); } catch (_) { return false; }
    var session = url.searchParams.get("giscus");
    if (!session) return false;
    try {
      // 与 client.js 写法一致：存 JSON 字符串，否则它 JSON.parse 失败会清空
      localStorage.setItem(SESSION_KEY, JSON.stringify(session));
    } catch (_) { /* 存不了也继续把地址洗干净 */ }
    url.searchParams.delete("giscus");
    history.replaceState(null, document.title, url.pathname + url.search + url.hash);
    return true;
  }

  function discussionUrl(g, term) {
    return "https://github.com/" + g.repo + "/discussions?q=" + encodeURIComponent(term);
  }

  function showHint(html) {
    if (box.isConnected) box.innerHTML = '<div class="hint">' + html + "</div>";
  }

  function readConfig() {
    var d = box.dataset || {};
    return {
      term: d.term || "",
      repo: d.repo || "",
      repo_id: d.repoId || "",
      category: d.category || "",
      category_id: d.categoryId || "",
      mapping: d.mapping || "specific",
      theme: d.theme || "light",
      lang: d.lang || "zh-CN"
    };
  }

  function mount() {
    var g = readConfig();
    var term = g.term;
    var link = (g.repo && term)
      ? '<a href="' + esc(discussionUrl(g, term)) + '" target="_blank" rel="noreferrer">去 GitHub 讨论区</a>'
      : "";
    if (!g.repo || !g.repo_id || !g.category_id || !term) {
      showHint("评论区未配置（缺少 repo / repo_id / category_id）或已关闭。想打开：在 " +
        "<code>config.toml</code> 里配置 <code>[giscus]</code> 并删掉 <code>enabled = false</code>，" +
        "刷新页面即可，各项含义见 <code>config.example.toml</code>。");
      return;
    }
    // 同一部影片重复调用时别把已加载的 iframe 冲掉
    if (box.dataset.term === term && box.querySelector("iframe.giscus-frame")) return;

    box.dataset.term = term;
    box.innerHTML = "";

    // 8 秒还没挂上 iframe：给直链兜底，不阻塞用户看评论
    setTimeout(function () {
      if (!box.isConnected) return;
      if (!box.querySelector("iframe.giscus-frame")) {
        showHint("评论加载较慢（giscus.app 在国内可能不通）。" + link + " 查看或发言。");
      }
    }, TIMEOUT_MS);

    var script = document.createElement("script");
    script.src = GISCUS_SRC;
    script.async = true;
    script.crossOrigin = "anonymous";
    var attrs = {
      "data-repo": g.repo,
      "data-repo-id": g.repo_id,
      "data-category": g.category,
      "data-category-id": g.category_id,
      "data-mapping": g.mapping,
      "data-strict": "0",
      "data-reactions-enabled": "1",
      "data-emit-metadata": "0",
      "data-input-position": "top",
      "data-theme": g.theme,
      "data-lang": g.lang,
      "data-loading": "lazy",
      "data-term": term
    };
    Object.keys(attrs).forEach(function (k) { script.setAttribute(k, attrs[k]); });
    script.addEventListener("error", function () {
      showHint("giscus 脚本加载失败（网络不通？）。" + link + " 查看或发言。");
    });
    box.appendChild(script);
  }

  consumeLoginReturn();
  mount();
})();
