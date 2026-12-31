/* AvBook 设置页交互：导航栏/工具栏链接编辑器、我喜欢的标签编辑弹窗与移除 */
(function () {
  "use strict";

  var AV = window.AVBook;
  var toast = AV.toast;
  var apiPost = AV.apiPost;

  // ---------- 站点设置：链接按钮编辑（导航栏 navbar / 列表工具栏快捷按钮 toolbar） ----------
  var initLinkEditor = function (cfg) {
    var editor = document.querySelector(cfg.editor);
    if (!editor) return;
    var list = editor.querySelector(cfg.list);
    var tpl = editor.querySelector(cfg.tpl);
    var empty = editor.querySelector(cfg.empty);
    var note = editor.querySelector(cfg.note);
    var syncEmpty = function () {
      if (!list || !empty) return;
      empty.hidden = list.querySelectorAll(cfg.row).length > 0;
    };
    var addRow = function (item) {
      if (!list || !tpl) return;
      var row = tpl.content.firstElementChild.cloneNode(true);
      if (item) {
        row.querySelector(".nav-edit-label").value = item.label || "";
        row.querySelector(".nav-edit-href").value = item.href || "";
      }
      list.appendChild(row);
      syncEmpty();
      if (!item) {
        var input = row.querySelector(".nav-edit-label");
        if (input) input.focus();
      }
    };
    if (list && tpl) {
      list.addEventListener("click", function (e) {
        var del = e.target.closest(cfg.del);
        if (!del) return;
        var row = del.closest(cfg.row);
        if (row && row.parentNode) row.parentNode.removeChild(row);
        syncEmpty();
      });
      var addBtn = editor.querySelector(cfg.add);
      if (addBtn) addBtn.addEventListener("click", function () { addRow(null); });
      var saveBtn = editor.querySelector(cfg.save);
      if (saveBtn) saveBtn.addEventListener("click", function () {
        if (saveBtn.disabled) return;
        var items = [];
        list.querySelectorAll(cfg.row).forEach(function (row) {
          var label = (row.querySelector(".nav-edit-label").value || "").trim();
          var href = (row.querySelector(".nav-edit-href").value || "").trim();
          if (!label && !href) return;  // 整行留空视为忽略
          items.push({ label: label, href: href });
        });
        if (note) note.textContent = "";
        saveBtn.disabled = true;
        apiPost(cfg.api, { items: items }).then(function () {
          toast("已保存，正在刷新…");
          setTimeout(function () { location.reload(); }, 400);
        }).catch(function (err) {
          if (note) note.textContent = err.message || "保存失败";
          toast(err.message || "保存失败");
          saveBtn.disabled = false;
        });
      });
    }
    syncEmpty();
  };
  initLinkEditor({
    editor: "[data-navbar-editor]", list: "[data-navbar-list]", tpl: "[data-navbar-tpl]",
    empty: "[data-navbar-empty]", note: "[data-navbar-note]", row: "[data-navbar-row]",
    del: "[data-navbar-delete]", add: "[data-navbar-add]", save: "[data-navbar-save]",
    api: "/api/settings/navbar/save"
  });
  initLinkEditor({
    editor: "[data-toolbar-editor]", list: "[data-toolbar-list]", tpl: "[data-toolbar-tpl]",
    empty: "[data-toolbar-empty]", note: "[data-toolbar-note]", row: "[data-toolbar-row]",
    del: "[data-toolbar-delete]", add: "[data-toolbar-add]", save: "[data-toolbar-save]",
    api: "/api/settings/toolbar/save"
  });

  // ---------- 设置页：我喜欢的标签（编辑弹窗 + 已选标签移除） ----------
  var favModal = document.querySelector("#fav-tag-modal");
  var favList = document.querySelector("[data-fav-tag-list]");
  if (favModal) {
    var favSearch = favModal.querySelector("[data-tag-search]");
    var favModalEmpty = favModal.querySelector(".tag-modal-empty");
    var favSaveBtn = favModal.querySelector("[data-fav-tag-save]");

    var filterFavModal = function () {
      var q = (favSearch ? favSearch.value : "").trim().toLowerCase();
      var anyVisible = false;
      favModal.querySelectorAll("[data-tag-cat]").forEach(function (cat) {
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
      if (favModalEmpty) favModalEmpty.hidden = anyVisible;
    };
    var openFavModal = function () {
      favModal.classList.add("open");
      favModal.setAttribute("aria-hidden", "false");
      if (favSearch) favSearch.value = "";
      filterFavModal();
    };
    var closeFavModal = function () {
      favModal.classList.remove("open");
      favModal.setAttribute("aria-hidden", "true");
    };
    document.querySelectorAll("[data-fav-tag-open]").forEach(function (btn) {
      btn.addEventListener("click", openFavModal);
    });
    favModal.querySelectorAll("[data-fav-tag-modal-close]").forEach(function (btn) {
      btn.addEventListener("click", closeFavModal);
    });
    favModal.addEventListener("click", function (e) {
      if (e.target === favModal) closeFavModal();
    });
    if (favSearch) favSearch.addEventListener("input", filterFavModal);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && favModal.classList.contains("open")) closeFavModal();
    });
    if (favSaveBtn) {
      favSaveBtn.addEventListener("click", function () {
        if (favSaveBtn.disabled) return;
        var ids = [];
        favModal.querySelectorAll("[data-tag-cb]").forEach(function (cb) {
          if (cb.checked) ids.push(cb.getAttribute("data-tag-id"));
        });
        favSaveBtn.disabled = true;
        apiPost("/api/settings/favorite_tags/save", { tag_ids: ids }).then(function () {
          toast("已保存喜欢的标签，正在刷新…");
          setTimeout(function () { location.reload(); }, 400);
        }).catch(function (err) {
          toast(err.message || "保存失败");
          favSaveBtn.disabled = false;
        });
      });
    }
  }
  if (favList) {
    favList.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-fav-tag-remove]");
      if (!btn) return;
      var chip = btn.closest("[data-fav-tag-id]");
      if (!chip || btn.disabled) return;
      btn.disabled = true;
      var ids = [];
      favList.querySelectorAll("[data-fav-tag-id]").forEach(function (el) {
        var id = el.getAttribute("data-fav-tag-id");
        if (id && el !== chip) ids.push(id);
      });
      apiPost("/api/settings/favorite_tags/save", { tag_ids: ids }).then(function () {
        toast("已移除喜欢的标签");
        location.reload();
      }).catch(function (err) {
        toast(err.message || "操作失败");
        btn.disabled = false;
      });
    });
  }

  // ---------- 设置页：主题外观（预设 + 主色/背景/卡片 3 个常用色） ----------
  var themeEditor = document.querySelector("[data-theme-editor]");
  if (themeEditor) {
    var themeNote = themeEditor.querySelector("[data-theme-note]");
    var themeSaveBtn = themeEditor.querySelector("[data-theme-save]");
    var themeResetBtn = themeEditor.querySelector("[data-theme-reset]");
    themeEditor.querySelectorAll("[data-theme-color-row]").forEach(function (row) {
      var picker = row.querySelector("[data-theme-color-picker]");
      var text = row.querySelector("[data-theme-color-text]");
      if (!picker || !text) return;
      picker.addEventListener("input", function () {
        text.value = picker.value;
      });
      text.addEventListener("input", function () {
        var val = (text.value || "").trim();
        if (/^#[0-9a-fA-F]{6}$/.test(val)) picker.value = val.toLowerCase();
      });
    });
    if (themeSaveBtn) {
      themeSaveBtn.addEventListener("click", function () {
        if (themeSaveBtn.disabled) return;
        var checked = themeEditor.querySelector('input[name="theme-preset"]:checked');
        var preset = checked ? checked.value : "default";
        var overrides = {};
        themeEditor.querySelectorAll("[data-theme-color-row]").forEach(function (row) {
          var key = row.getAttribute("data-theme-color-row");
          var text = row.querySelector("[data-theme-color-text]");
          var val = (text && text.value || "").trim();
          if (key && val) overrides[key] = val;
        });
        if (themeNote) themeNote.textContent = "";
        themeSaveBtn.disabled = true;
        apiPost("/api/settings/theme/save", { preset: preset, overrides: overrides }).then(function () {
          toast("已保存主题，正在刷新…");
          setTimeout(function () { location.reload(); }, 400);
        }).catch(function (err) {
          if (themeNote) themeNote.textContent = err.message || "保存失败";
          toast(err.message || "保存失败");
          themeSaveBtn.disabled = false;
        });
      });
    }
    if (themeResetBtn) {
      themeResetBtn.addEventListener("click", function () {
        if (themeResetBtn.disabled) return;
        if (themeNote) themeNote.textContent = "";
        themeResetBtn.disabled = true;
        apiPost("/api/settings/theme/reset", {}).then(function () {
          toast("已恢复跟随 config.toml，正在刷新…");
          setTimeout(function () { location.reload(); }, 400);
        }).catch(function (err) {
          if (themeNote) themeNote.textContent = err.message || "操作失败";
          toast(err.message || "操作失败");
          themeResetBtn.disabled = false;
        });
      });
    }
  }
})();
