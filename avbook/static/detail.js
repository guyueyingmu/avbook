/* AvBook 详情页交互：磁链筛选/排序、预览图灯箱、预告片播放、详情 tabs、标签编辑弹窗 */
(function () {
  "use strict";

  var AV = window.AVBook;
  var toast = AV.toast;
  var apiPost = AV.apiPost;

  // ---------- 磁链类型筛选（全部 / 磁链 / ED2K）与排序（行内按钮，仿目标站 magnet-sort） ----------
  var filterBar = document.querySelector("[data-magnet-toolbar]");
  if (filterBar) {
    var magList = document.getElementById("magnets-content");
    var magSort = "default";
    var magFilter = "all";
    var MAG_SORTS = {
      default: { attr: "rank", dir: 1 },
      date: { attr: "date", dir: -1 },
      size: { attr: "size", dir: -1 },
      size_asc: { attr: "size", dir: 1 },
      files: { attr: "files", dir: 1 }
    };
    var magValue = function (el, attr) {
      var n = parseInt(el.getAttribute("data-" + attr), 10);
      if (attr === "rank") return isNaN(n) ? 0 : n;
      return n || null;
    };
    var renderMagnets = function () {
      if (!magList) return;
      var cfg = MAG_SORTS[magSort] || MAG_SORTS.default;
      var odd = 0;
      var rows = Array.prototype.slice.call(magList.querySelectorAll(".magnet-item")).map(function (el) {
        return { el: el, rank: parseInt(el.getAttribute("data-rank"), 10) || 0, value: magValue(el, cfg.attr) };
      });
      rows.sort(function (a, b) {
        if (a.value === null && b.value === null) return a.rank - b.rank;
        if (a.value === null) return 1;
        if (b.value === null) return -1;
        if (a.value !== b.value) return (a.value - b.value) * cfg.dir;
        return a.rank - b.rank;
      }).forEach(function (t) {
        magList.appendChild(t.el);
        var show = magFilter === "all" || (t.el.getAttribute("data-type") || "magnet") === magFilter;
        t.el.style.display = show ? "" : "none";
        t.el.classList.toggle("odd", show && (odd++ % 2 === 0));
      });
    };
    var markSort = function (val) {
      filterBar.querySelectorAll("[data-magnet-sort]").forEach(function (b) {
        var on = b.getAttribute("data-magnet-sort") === val;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    };
    try {
      var savedSort = window.localStorage.getItem("magnet_sort");
      if (savedSort && savedSort !== "default" && MAG_SORTS[savedSort]) {
        magSort = savedSort;
        markSort(magSort);
        renderMagnets();
      }
    } catch (e) {}
    filterBar.addEventListener("click", function (e) {
      var fbtn = e.target.closest("[data-magnet-filter]");
      if (fbtn) {
        magFilter = fbtn.getAttribute("data-magnet-filter") || "all";
        filterBar.querySelectorAll("[data-magnet-filter]").forEach(function (b) {
          b.classList.toggle("active", b === fbtn);
        });
        renderMagnets();
        return;
      }
      var opt = e.target.closest("[data-magnet-sort]");
      if (opt) {
        e.preventDefault();
        var val = opt.getAttribute("data-magnet-sort") || "default";
        if (val !== magSort) {
          magSort = val;
          try {
            if (val === "default") window.localStorage.removeItem("magnet_sort");
            else window.localStorage.setItem("magnet_sort", val);
          } catch (err) {}
          markSort(val);
          renderMagnets();
        }
      }
    });
  }

  // ---------- 预览图灯箱 ----------
  var tiles = Array.prototype.slice.call(document.querySelectorAll(".preview-tile"));
  var lb = document.getElementById("lightbox");
  var lbImg = lb ? lb.querySelector("img") : null;
  var lbCount = lb ? lb.querySelector(".lb-count") : null;
  var lbIndex = 0;

  var showLightbox = function (i) {
    if (!lb || !tiles.length) return;
    lbIndex = (i + tiles.length) % tiles.length;
    var tile = tiles[lbIndex];
    lbImg.src = tile.getAttribute("data-full") || "";
    lbImg.alt = tile.getAttribute("data-alt") || "";
    if (lbCount) lbCount.textContent = (lbIndex + 1) + " / " + tiles.length;
    lb.classList.add("open");
  };
  var closeLightbox = function () { if (lb) lb.classList.remove("open"); };

  tiles.forEach(function (tile, i) {
    tile.addEventListener("click", function (e) {
      e.preventDefault();
      showLightbox(i);
    });
  });
  if (lb) {
    lb.addEventListener("click", function (e) {
      if (e.target === lb) closeLightbox();
    });
    var c = lb.querySelector(".lb-close"); if (c) c.addEventListener("click", closeLightbox);
    var p = lb.querySelector(".lb-prev"); if (p) p.addEventListener("click", function () { showLightbox(lbIndex - 1); });
    var n = lb.querySelector(".lb-next"); if (n) n.addEventListener("click", function () { showLightbox(lbIndex + 1); });
  }

  // ---------- 预告片弹窗（hls.js 播放 m3u8） ----------
  var vm = document.getElementById("video-modal");
  var videoEl = vm ? vm.querySelector("video") : null;
  var vmMsg = vm ? vm.querySelector(".vm-msg") : null;
  var hlsInst = null;

  var videoErrorHtml = function (url) {
    return "预告片加载失败（链接可能已过期或不可用）。" +
      '<a href="' + (url || "").replace(/"/g, "&quot;") + '" target="_blank" rel="noopener">在新窗口打开链接</a>';
  };

  var closeVideo = function () {
    if (!vm) return;
    vm.classList.remove("open");
    if (hlsInst) { try { hlsInst.destroy(); } catch (e) {} hlsInst = null; }
    if (videoEl) { try { videoEl.pause(); videoEl.removeAttribute("src"); videoEl.load(); } catch (e) {} }
  };

  var openVideo = function (url, poster) {
    if (!vm || !videoEl) return;
    if (vmMsg) vmMsg.innerHTML = "";
    vm.classList.add("open");
    if (poster) videoEl.setAttribute("poster", poster);
    var ok = false;
    if (url && /\.m3u8(\?|$)/i.test(url) && window.Hls && window.Hls.isSupported()) {
      try {
        hlsInst = new window.Hls({ maxBufferLength: 30 });
        hlsInst.on(window.Hls.Events.ERROR, function (_evt, data) {
          if (data && data.fatal && vmMsg) vmMsg.innerHTML = videoErrorHtml(url);
        });
        hlsInst.loadSource(url);
        hlsInst.attachMedia(videoEl);
        hlsInst.on(window.Hls.Events.MANIFEST_PARSED, function () {
          videoEl.play().catch(function () {});
        });
        ok = true;
      } catch (e) { ok = false; }
    }
    if (!ok) {
      videoEl.src = url || "";
      videoEl.play().catch(function () {});
    }
    videoEl.onerror = function () {
      if (vmMsg) vmMsg.innerHTML = videoErrorHtml(url);
    };
  };

  document.querySelectorAll("[data-play-video]").forEach(function (el) {
    el.addEventListener("click", function (e) {
      e.preventDefault();
      openVideo(el.getAttribute("data-play-video"), el.getAttribute("data-poster") || "");
    });
  });
  if (vm) {
    vm.addEventListener("click", function (e) {
      if (e.target === vm) closeVideo();
    });
    var vc = vm.querySelector(".vm-close");
    if (vc) vc.addEventListener("click", closeVideo);
  }

  // ---------- 键盘 ----------
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { closeLightbox(); closeVideo(); }
    if (lb && lb.classList.contains("open")) {
      if (e.key === "ArrowLeft") showLightbox(lbIndex - 1);
      if (e.key === "ArrowRight") showLightbox(lbIndex + 1);
    }
  });

  // ---------- 详情页 tabs（磁链 / 短评 / 相关清单） ----------
  document.querySelectorAll("[data-video-tab]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      e.preventDefault();
      var key = a.getAttribute("data-video-tab");
      var box = a.closest(".video-detail") || document;
      box.querySelectorAll("[data-video-tab]").forEach(function (x) {
        var li = x.closest("li");
        if (li) li.classList.toggle("is-active", x === a);
      });
      ["magnets", "reviews", "lists"].forEach(function (k) {
        var pane = document.getElementById("tab-" + k);
        if (pane) pane.style.display = (k === key) ? "" : "none";
      });
    });
  });

  // ---------- 详情页：类别标签编辑弹窗（勾选即自动保存） ----------
  var tagModal = document.querySelector("#tag-edit-modal");
  if (tagModal) {
    var tagMid = tagModal.getAttribute("data-movie-id") || "";
    var tagSearch = tagModal.querySelector("[data-tag-search]");
    var tagEmpty = tagModal.querySelector(".tag-modal-empty");
    var resetBtn = tagModal.querySelector("[data-tag-reset]");
    var statusEl = tagModal.querySelector("[data-tag-save-status]");

    // 自动保存队列（纯逻辑在 static/tag_queue.js）：串行提交避免并发写冲突
    var closedByUser = false;

    var setSaveStatus = function (txt) {
      if (statusEl) statusEl.textContent = txt;
    };
    var cbsForTag = function (tid) {
      var out = [];
      tagModal.querySelectorAll("[data-tag-cb]").forEach(function (other) {
        if (other.getAttribute("data-tag-id") === tid) out.push(other);
      });
      return out;
    };
    var initialOf = function (tid) {
      var cbs = cbsForTag(tid);
      return !!(cbs.length && cbs[0].getAttribute("data-initial") === "1");
    };
    var applyCbVisual = function (tid, checked) {
      cbsForTag(tid).forEach(function (other) {
        other.checked = checked;
        var lab = other.closest("[data-tag-label]");
        if (lab) {
          var isBase = other.getAttribute("data-base") === "1";
          lab.classList.toggle("is-removed", isBase && !checked);
          lab.classList.toggle("is-user", !isBase && checked);
        }
      });
    };
    var maybeReloadOnClose = function () {
      if (closedByUser && tagQueue.pendingCount() === 0 && tagQueue.hasDirty()) location.reload();
    };
    var tagQueue = AV.TagQueue.createTagSaveQueue({
      getInitial: initialOf,
      send: function (tid, desired) {
        return apiPost("/api/movie_tags/save", {
          id: tagMid,
          add: desired ? [tid] : [],
          remove: desired ? [] : [tid]
        });
      },
      onSaved: function (tid, desired) {
        cbsForTag(tid).forEach(function (c) {
          c.setAttribute("data-initial", desired ? "1" : "0");
        });
      },
      onRollback: function (tid, initial) {
        applyCbVisual(tid, initial);
      },
      onError: function (err) {
        toast((err && err.message) ? err.message : "标签保存失败");
      },
      onStatus: function (pending) {
        setSaveStatus(pending > 0 ? "正在自动保存…" : "已自动保存");
        maybeReloadOnClose();
      }
    });
    var enqueueTagSave = function (tid, checked) {
      tagQueue.enqueue(tid, checked);
    };

    var filterTagModal = function () {
      var q = (tagSearch ? tagSearch.value : "").trim().toLowerCase();
      var anyVisible = false;
      tagModal.querySelectorAll("[data-tag-cat]").forEach(function (cat) {
        var catVisible = false;
        cat.querySelectorAll("[data-tag-label]").forEach(function (lab) {
          var txt = (lab.textContent || "").toLowerCase();
          var show = !q || txt.indexOf(q) !== -1;
          lab.style.display = show ? "" : "none";
          if (show) catVisible = true;
        });
        cat.style.display = catVisible ? "" : "none";
        if (catVisible) anyVisible = true;
      });
      if (tagEmpty) tagEmpty.hidden = anyVisible;
    };
    var openTagModal = function () {
      tagModal.classList.add("open");
      tagModal.setAttribute("aria-hidden", "false");
      closedByUser = false;
      tagQueue.resetIfIdle();
      if (tagSearch) { tagSearch.value = ""; }
      filterTagModal();
    };
    var closeTagModal = function () {
      tagModal.classList.remove("open");
      tagModal.setAttribute("aria-hidden", "true");
      closedByUser = true;
      maybeReloadOnClose();
    };

    document.querySelectorAll("[data-tag-edit]").forEach(function (btn) {
      btn.addEventListener("click", openTagModal);
    });
    tagModal.querySelectorAll("[data-tag-modal-close]").forEach(function (btn) {
      btn.addEventListener("click", closeTagModal);
    });
    tagModal.addEventListener("click", function (e) {
      if (e.target === tagModal) closeTagModal();
    });
    if (tagSearch) tagSearch.addEventListener("input", filterTagModal);
    // 勾选变化：同步「我喜欢的标签」与分类中的同名勾选框，并自动保存
    tagModal.addEventListener("change", function (e) {
      var cb = e.target;
      if (!cb || !cb.hasAttribute("data-tag-cb")) return;
      var tid = cb.getAttribute("data-tag-id");
      var checked = cb.checked;
      applyCbVisual(tid, checked);
      enqueueTagSave(tid, checked);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && tagModal.classList.contains("open")) closeTagModal();
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        if (resetBtn.disabled) return;
        resetBtn.disabled = true;
        setSaveStatus("正在重置…");
        // 排在前面未完成的自动保存之后执行，避免重置结果被覆盖
        tagQueue.enqueueTask(function () {
          return apiPost("/api/movie_tags/reset", { id: tagMid }).then(function () {
            toast("已重置为原始标签");
            location.reload();
          }, function (err) {
            toast(err.message || "操作失败");
            resetBtn.disabled = false;
            setSaveStatus("重置失败，请重试");
          });
        });
      });
    }
    document.querySelectorAll("[data-tag-remove]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (btn.disabled) return;
        var tid = btn.getAttribute("data-tag-remove");
        if (!tid) return;
        btn.disabled = true;
        apiPost("/api/movie_tags/save", { id: tagMid, add: [], remove: [tid] }).then(function (data) {
          toast((data && data.warning) ? data.warning : "已移除标签");
          location.reload();
        }).catch(function (err) {
          toast(err.message || "操作失败");
          btn.disabled = false;
        });
      });
    });
  }
})();
