/* AvBook 个人库交互：想看/看过标记、存入清单弹窗、清单增删改、演员/实体收藏 */
(function () {
  "use strict";

  var AV = window.AVBook;
  var toast = AV.toast;
  var apiGet = AV.apiGet;
  var apiPost = AV.apiPost;

  // 想看 / 看过 切换
  document.querySelectorAll("[data-mark-action]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      var mid = btn.getAttribute("data-movie-id");
      var action = btn.getAttribute("data-mark-action");
      btn.disabled = true;
      apiPost("/api/mark", { id: mid, action: action }).then(function (data) {
        var on = action === "want" ? !!data.want : !!data.watched;
        btn.classList.toggle("is-info", on);
        btn.classList.toggle("is-selected", on);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        if (action === "want") {
          btn.textContent = on ? "已想看" : "想看";
          toast(on ? "已加入想看" : "已取消想看");
        } else {
          btn.textContent = on ? "已看过" : "看过";
          toast(on ? "已标记看过" : "已取消看过");
        }
      }).catch(function (err) {
        toast(err.message || "操作失败");
      }).then(function () { btn.disabled = false; });
    });
  });

  // 存入清单弹窗（详情页）
  var listModal = document.getElementById("list-modal");
  var listOpenBtn = document.querySelector("[data-open-list-modal]");
  if (listModal && listOpenBtn) {
    var lmMid = listModal.getAttribute("data-movie-id") || listOpenBtn.getAttribute("data-movie-id");
    var lmItems = listModal.querySelector(".list-modal-items");
    var lmEmpty = listModal.querySelector(".list-modal-empty");
    var lmInput = listModal.querySelector(".list-modal-input");
    var lmNewBtn = listModal.querySelector(".list-modal-new");

    var updateListBtn = function (count) {
      listOpenBtn.classList.toggle("is-info", count > 0);
      listOpenBtn.classList.toggle("is-selected", count > 0);
      listOpenBtn.textContent = count > 0 ? "已存入清单 (" + count + ")" : "存入清单";
    };

    var renderModalLists = function (allLists, myLists) {
      var mineIds = {};
      (myLists || []).forEach(function (l) { mineIds[l.id] = true; });
      lmItems.innerHTML = "";
      if (!allLists.length) {
        lmEmpty.hidden = false;
        return;
      }
      lmEmpty.hidden = true;
      allLists.forEach(function (lst) {
        var label = document.createElement("label");
        label.className = "list-modal-item";
        var cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = !!mineIds[lst.id];
        cb.setAttribute("data-list-id", lst.id);
        var name = document.createElement("span");
        name.className = "list-modal-name";
        name.textContent = lst.name;
        var cnt = document.createElement("span");
        cnt.className = "list-modal-count";
        cnt.textContent = lst.count + " 部";
        cb.addEventListener("change", function () {
          cb.disabled = true;
          apiPost("/api/lists/toggle", { id: lmMid, list_id: lst.id, add: cb.checked }).then(function (data) {
            updateListBtn((data.lists || []).length);
            lst.count = data.count;
            cnt.textContent = data.count + " 部";
            toast(cb.checked ? "已加入「" + lst.name + "」" : "已从「" + lst.name + "」移出");
          }).catch(function (err) {
            cb.checked = !cb.checked;
            toast(err.message || "操作失败");
          }).then(function () { cb.disabled = false; });
        });
        label.appendChild(cb);
        label.appendChild(name);
        label.appendChild(cnt);
        lmItems.appendChild(label);
      });
    };

    var loadModal = function () {
      lmItems.innerHTML = '<div class="list-modal-loading">载入中…</div>';
      lmEmpty.hidden = true;
      Promise.all([
        apiGet("/api/lists"),
        apiGet("/api/mark?id=" + encodeURIComponent(lmMid))
      ]).then(function (res) {
        var allLists = (res[0] && res[0].lists) || [];
        var myLists = (res[1] && res[1].lists) || [];
        renderModalLists(allLists, myLists);
        updateListBtn(myLists.length);
      }).catch(function (err) {
        lmItems.innerHTML = "";
        toast(err.message || "载入清单失败");
      });
    };

    var openModal = function () {
      listModal.classList.add("open");
      listModal.setAttribute("aria-hidden", "false");
      loadModal();
      setTimeout(function () { if (lmInput) lmInput.focus(); }, 30);
    };
    var closeModal = function () {
      listModal.classList.remove("open");
      listModal.setAttribute("aria-hidden", "true");
    };

    listOpenBtn.addEventListener("click", openModal);
    listModal.addEventListener("click", function (e) {
      if (e.target === listModal) closeModal();
    });
    var lmClose = listModal.querySelector(".list-modal-close");
    if (lmClose) lmClose.addEventListener("click", closeModal);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && listModal.classList.contains("open")) closeModal();
    });

    var createAndAdd = function () {
      var name = (lmInput && lmInput.value || "").trim();
      if (!name) {
        toast("请输入清单名称");
        if (lmInput) lmInput.focus();
        return;
      }
      if (lmNewBtn) lmNewBtn.disabled = true;
      apiPost("/api/lists/create", { name: name }).then(function (lst) {
        return apiPost("/api/lists/toggle", { id: lmMid, list_id: lst.id, add: true }).then(function (data) {
          if (lmInput) lmInput.value = "";
          updateListBtn((data.lists || []).length);
          toast("已新建「" + lst.name + "」并加入");
          loadModal();
        });
      }).catch(function (err) {
        toast(err.message || "新建失败");
      }).then(function () { if (lmNewBtn) lmNewBtn.disabled = false; });
    };
    if (lmNewBtn) lmNewBtn.addEventListener("click", createAndAdd);
    if (lmInput) lmInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        createAndAdd();
      }
    });
  }

  // 清单总览：新建清单
  document.querySelectorAll("[data-list-create]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var bar = btn.closest(".list-create-bar") || document;
      var input = bar.querySelector(".list-create-input");
      var name = input ? input.value.trim() : "";
      if (!name) {
        toast("请输入清单名称");
        if (input) input.focus();
        return;
      }
      btn.disabled = true;
      apiPost("/api/lists/create", { name: name }).then(function () {
        toast("已新建清单");
        location.reload();
      }).catch(function (err) {
        toast(err.message || "新建失败");
        btn.disabled = false;
      });
    });
  });

  // 删除清单
  document.querySelectorAll("[data-list-delete]").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      var lid = btn.getAttribute("data-list-delete");
      var name = btn.getAttribute("data-list-name") || "";
      if (!window.confirm("确定删除清单「" + name + "」吗？清单内的影片不会被删除。")) return;
      btn.disabled = true;
      apiPost("/api/lists/delete", { list_id: lid }).then(function () {
        if (/^\/lists\/\d+$/.test(location.pathname)) {
          location.href = "/lists";
        } else {
          location.reload();
        }
      }).catch(function (err) {
        toast(err.message || "删除失败");
        btn.disabled = false;
      });
    });
  });

  // 重命名清单
  document.querySelectorAll("[data-list-rename]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var lid = btn.getAttribute("data-list-rename");
      var input = document.querySelector(".collection-rename-input");
      var name = input ? input.value.trim() : "";
      if (!name) {
        toast("请输入清单名称");
        if (input) input.focus();
        return;
      }
      btn.disabled = true;
      apiPost("/api/lists/rename", { list_id: lid, name: name }).then(function (lst) {
        var h = document.querySelector(".collection-title");
        if (h) h.textContent = lst.name;
        var delBtn = document.querySelector("[data-list-delete]");
        if (delBtn) delBtn.setAttribute("data-list-name", lst.name);
        toast("已重命名为「" + lst.name + "」");
      }).catch(function (err) {
        toast(err.message || "重命名失败");
      }).then(function () { btn.disabled = false; });
    });
  });

  // 从清单移出影片
  document.querySelectorAll("[data-list-remove]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      var mid = btn.getAttribute("data-list-remove");
      var lid = btn.getAttribute("data-list-id");
      btn.disabled = true;
      apiPost("/api/lists/toggle", { id: mid, list_id: lid, add: false }).then(function () {
        var item = btn.closest(".item");
        if (item && item.parentNode) item.parentNode.removeChild(item);
        toast("已从清单移出");
        if (!document.querySelector(".movie-list .item")) location.reload();
      }).catch(function (err) {
        toast(err.message || "操作失败");
        btn.disabled = false;
      });
    });
  });

  // 从 想看 / 看过 移出影片
  document.querySelectorAll("[data-unmark]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      var mid = btn.getAttribute("data-movie-id");
      var action = btn.getAttribute("data-unmark");
      btn.disabled = true;
      apiPost("/api/mark", { id: mid, action: action, value: false }).then(function () {
        var item = btn.closest(".item");
        if (item && item.parentNode) item.parentNode.removeChild(item);
        toast(action === "want" ? "已取消想看" : "已取消看过");
        if (!document.querySelector(".movie-list .item")) location.reload();
      }).catch(function (err) {
        toast(err.message || "操作失败");
        btn.disabled = false;
      });
    });
  });

  // 演员收藏 / 取消收藏（演员页）
  document.querySelectorAll("[data-actor-favorite]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      var aid = btn.getAttribute("data-actor-favorite");
      btn.disabled = true;
      apiPost("/api/actor_favorite", { actor_id: aid }).then(function (data) {
        var on = !!data.favorited;
        btn.setAttribute("data-favorited", on ? "true" : "false");
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        btn.classList.toggle("is-info", !on);
        btn.classList.toggle("is-danger", on);
        btn.setAttribute("title", on ? "取消收藏" : "加入收藏");
        var lbl = btn.querySelector(".actor-fav-label");
        if (lbl) lbl.textContent = on ? "取消收藏" : "收藏";
        toast(on ? "已收藏演员" : "已取消收藏");
      }).catch(function (err) {
        toast(err.message || "操作失败");
      }).then(function () { btn.disabled = false; });
    });
  });

  // 收藏演员列表：取消收藏
  document.querySelectorAll("[data-actor-unfavorite]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      var aid = btn.getAttribute("data-actor-unfavorite");
      btn.disabled = true;
      apiPost("/api/actor_favorite", { actor_id: aid, value: false }).then(function () {
        var card = btn.closest(".actor-fav-card");
        if (card && card.parentNode) card.parentNode.removeChild(card);
        toast("已取消收藏");
        if (!document.querySelector(".actor-fav-list .actor-fav-card")) location.reload();
      }).catch(function (err) {
        toast(err.message || "操作失败");
        btn.disabled = false;
      });
    });
  });

  // 实体收藏 / 取消收藏（导演 / 片商 / 系列 页面）
  document.querySelectorAll("[data-entity-favorite]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      var kind = btn.getAttribute("data-entity-kind");
      var eid = btn.getAttribute("data-entity-favorite");
      btn.disabled = true;
      apiPost("/api/entity_favorite", { kind: kind, entity_id: eid }).then(function (data) {
        var on = !!data.favorited;
        btn.setAttribute("data-favorited", on ? "true" : "false");
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        btn.classList.toggle("is-info", !on);
        btn.classList.toggle("is-danger", on);
        btn.setAttribute("title", on ? "取消收藏" : "加入收藏");
        var lbl = btn.querySelector(".entity-fav-label");
        if (lbl) lbl.textContent = on ? "取消收藏" : "收藏";
        var label = btn.getAttribute("data-entity-label") || "";
        toast(on ? "已收藏" + label : "已取消收藏");
      }).catch(function (err) {
        toast(err.message || "操作失败");
      }).then(function () { btn.disabled = false; });
    });
  });

  // 收藏实体列表：取消收藏
  document.querySelectorAll("[data-entity-unfavorite]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      var kind = btn.getAttribute("data-entity-kind");
      var eid = btn.getAttribute("data-entity-unfavorite");
      btn.disabled = true;
      apiPost("/api/entity_favorite", { kind: kind, entity_id: eid, value: false }).then(function () {
        var card = btn.closest(".entity-fav-card");
        if (card && card.parentNode) card.parentNode.removeChild(card);
        toast("已取消收藏");
        if (!document.querySelector(".entity-fav-card")) location.reload();
      }).catch(function (err) {
        toast(err.message || "操作失败");
        btn.disabled = false;
      });
    });
  });
})();
