/* AvBook 列表页交互：筛选面板分类展开/收起、标签面板收起、排除模式开关 */
(function () {
  "use strict";

  // ---------- 筛选面板分类展开 / 收起（#tags dt.tag-category） ----------
  document.querySelectorAll("#tags .tag-expand").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.preventDefault();
      var dt = btn.closest("dt");
      if (!dt) return;
      var collapsed = dt.classList.toggle("collapse");
      var active = !collapsed;
      btn.setAttribute("data-active", active ? "true" : "false");
      var txt = btn.querySelector(".text");
      if (txt) txt.textContent = active ? "收起" : "更多";
    });
  });

  // ---------- 演员页分类筛选展开 / 收起（.actor-tags .content） ----------
  document.querySelectorAll(".actor-tags .tag-expand").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.preventDefault();
      var box = btn.closest(".content");
      if (!box) return;
      var collapsed = box.classList.toggle("collapse");
      var active = !collapsed;
      btn.setAttribute("data-active", active ? "true" : "false");
      var txt = btn.querySelector(".text");
      if (txt) txt.textContent = active ? "收起" : "更多";
    });
  });

  // ---------- 筛选面板 #tags 收起/展开（记忆在 localStorage） ----------
  var TAGS_PANEL_HIDDEN_KEY = "javdb_tags_panel_hidden";
  var tagsToggle = document.querySelector("[data-tags-toggle]");
  var tagsPanel = document.getElementById("tags");
  if (tagsToggle && tagsPanel) {
    var setTagsPanel = function (shown) {
      tagsPanel.hidden = !shown;
      tagsToggle.textContent = shown ? "收起标签" : "展开标签";
      tagsToggle.setAttribute("aria-expanded", shown ? "true" : "false");
    };
    var savedTagsHidden = false;
    try { savedTagsHidden = window.localStorage.getItem(TAGS_PANEL_HIDDEN_KEY) === "1"; } catch (err) { savedTagsHidden = false; }
    setTagsPanel(!savedTagsHidden);
    tagsToggle.addEventListener("click", function () {
      var nextShown = tagsPanel.hidden;
      setTagsPanel(nextShown);
      try { window.localStorage.setItem(TAGS_PANEL_HIDDEN_KEY, nextShown ? "0" : "1"); } catch (err) {}
    });
  }

  // ---------- 排除模式开关（控制筛选面板中排除按钮的显示，记忆在 localStorage） ----------
  var EXCLUDE_MODE_KEY = "javdb_exclude_mode";
  var excludeToggle = document.querySelector("[data-exclude-toggle]");
  if (excludeToggle) {
    excludeToggle.hidden = false;
    var setExcludeMode = function (on) {
      document.body.classList.toggle("show-exclude", on);
      excludeToggle.classList.toggle("is-info", on);
      excludeToggle.classList.toggle("is-selected", on);
      excludeToggle.setAttribute("aria-pressed", on ? "true" : "false");
    };
    var savedExcludeMode = false;
    try { savedExcludeMode = window.localStorage.getItem(EXCLUDE_MODE_KEY) === "1"; } catch (err) { savedExcludeMode = false; }
    setExcludeMode(savedExcludeMode);
    excludeToggle.addEventListener("click", function () {
      var next = !document.body.classList.contains("show-exclude");
      setExcludeMode(next);
      try { window.localStorage.setItem(EXCLUDE_MODE_KEY, next ? "1" : "0"); } catch (err) {}
    });
  }
})();
