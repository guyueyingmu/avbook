/* AvBook 详情页标签自动保存队列（纯逻辑，无 DOM 依赖；浏览器挂到 window.AVBook.TagQueue，Node 下可 require 做单测） */
(function (root, factory) {
  "use strict";
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.AVBook = root.AVBook || {};
    root.AVBook.TagQueue = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /**
   * 串行自动保存队列：同一标签快速来回勾选只按最终状态提交一次。
   *
   * opts 回调（全部可选，除 getInitial/send）：
   *   getInitial(tid) -> bool     该标签最近一次已保存的状态
   *   send(tid, desired) -> Promise  实际提交一次保存
   *   onSaved(tid, desired)       保存成功后通知（调用方更新 data-initial）
   *   onRollback(tid, initial)    保存失败且期间无新改动时回滚视觉
   *   onError(err)                任何保存失败/同步异常
   *   onStatus(pending)           待处理任务数变化（0 表示已全部保存）
   */
  function createTagSaveQueue(opts) {
    opts = opts || {};
    var desired = {};
    var seq = 0;
    var pending = 0;
    var dirty = false;
    var chain = Promise.resolve();

    function enqueue(tid, checked) {
      var want = !!checked;
      var mySeq = ++seq;
      desired[tid] = { want: want, seq: mySeq };
      pending++;
      if (opts.onStatus) opts.onStatus(pending);
      chain = chain.then(function () {
        // 同一标签已有更新的勾选排队：本任务直接跳过，由最新任务按最终状态保存
        if (desired[tid].seq !== mySeq) return null;
        if (want === !!opts.getInitial(tid)) return null;
        return Promise.resolve()
          .then(function () { return opts.send(tid, want); })
          .then(function () {
            dirty = true;
            if (opts.onSaved) opts.onSaved(tid, want);
          }, function (err) {
            // 保存失败：若用户没有再次改动过该标签，则回滚到已保存状态
            if (desired[tid].seq === mySeq) {
              var initial = !!opts.getInitial(tid);
              desired[tid] = { want: initial, seq: mySeq };
              if (opts.onRollback) opts.onRollback(tid, initial);
            }
            if (opts.onError) opts.onError(err);
          });
      }).catch(function (err) {
        // 任何同步异常都不能中断队列：保证后续保存继续执行、pending 最终归零
        if (opts.onError) opts.onError(err);
      }).then(function () {
        pending--;
        if (opts.onStatus) opts.onStatus(pending);
      });
      return chain;
    }

    /** 在队列末尾追加一个自定义任务（如重置），保证排在前面的自动保存之后执行。 */
    function enqueueTask(fn) {
      chain = chain.then(fn).catch(function (err) {
        if (opts.onError) opts.onError(err);
      });
      return chain;
    }

    function pendingCount() { return pending; }
    function hasDirty() { return dirty; }
    /** 队列空闲时清空期望状态与脏标记（重开弹窗时调用）；有任务在跑时返回 false。 */
    function resetIfIdle() {
      if (pending !== 0) return false;
      desired = {};
      dirty = false;
      return true;
    }
    function wait() { return chain; }

    return {
      enqueue: enqueue,
      enqueueTask: enqueueTask,
      pendingCount: pendingCount,
      hasDirty: hasDirty,
      resetIfIdle: resetIfIdle,
      wait: wait
    };
  }

  return { createTagSaveQueue: createTagSaveQueue };
});
