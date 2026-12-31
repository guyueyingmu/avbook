"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createTagSaveQueue } = require("../../avbook/static/tag_queue.js");

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

test("不同标签按入队顺序串行保存，pending 计数正确", async () => {
  const events = [];
  const saved = [];
  const queue = createTagSaveQueue({
    getInitial: () => false,
    send: (tid, desired) => {
      events.push(`send:${tid}:${desired}`);
      return Promise.resolve();
    },
    onSaved: (tid, desired) => saved.push([tid, desired]),
    onStatus: (n) => events.push(`status:${n}`)
  });
  queue.enqueue("a", true);
  queue.enqueue("b", true);
  assert.equal(queue.pendingCount(), 2);
  await queue.wait();
  assert.deepEqual(events, [
    "status:1", "status:2",
    "send:a:true", "status:1",
    "send:b:true", "status:0"
  ]);
  assert.deepEqual(saved, [["a", true], ["b", true]]);
  assert.equal(queue.hasDirty(), true);
});

test("同一标签快速来回勾选只按最终状态保存一次", async () => {
  const sent = [];
  const queue = createTagSaveQueue({
    getInitial: () => false,
    send: (tid, desired) => { sent.push([tid, desired]); return Promise.resolve(); }
  });
  queue.enqueue("a", true);
  queue.enqueue("a", false);
  queue.enqueue("a", true);
  await queue.wait();
  assert.deepEqual(sent, [["a", true]]);
  assert.equal(queue.pendingCount(), 0);
});

test("回到初始状态时不发请求", async () => {
  const sent = [];
  const queue = createTagSaveQueue({
    getInitial: () => true,
    send: (tid, desired) => { sent.push([tid, desired]); return Promise.resolve(); }
  });
  queue.enqueue("a", true);
  await queue.wait();
  // 先取消再勾回：最终状态等于已保存状态，合并后同样不发请求
  queue.enqueue("a", false);
  queue.enqueue("a", true);
  await queue.wait();
  assert.deepEqual(sent, []);
  assert.equal(queue.hasDirty(), false);
});

test("保存失败时回滚并继续执行后续任务", async () => {
  const rollbacks = [];
  const errors = [];
  const sent = [];
  const queue = createTagSaveQueue({
    getInitial: () => false,
    send: (tid) => {
      sent.push(tid);
      if (tid === "a") return Promise.reject(new Error("boom"));
      return Promise.resolve();
    },
    onRollback: (tid, initial) => rollbacks.push([tid, initial]),
    onError: (err) => errors.push(err.message)
  });
  queue.enqueue("a", true);
  queue.enqueue("b", true);
  await queue.wait();
  assert.deepEqual(sent, ["a", "b"]);
  assert.deepEqual(rollbacks, [["a", false]]);
  assert.deepEqual(errors, ["boom"]);
  assert.equal(queue.pendingCount(), 0);
});

test("失败期间用户又改了同一标签则不回滚视觉", async () => {
  const gate = deferred();
  const rollbacks = [];
  const queue = createTagSaveQueue({
    getInitial: () => false,
    send: () => gate.promise,
    onRollback: (tid, initial) => rollbacks.push([tid, initial])
  });
  queue.enqueue("a", true);
  await flush();
  queue.enqueue("a", false);
  gate.reject(new Error("boom"));
  await queue.wait();
  assert.deepEqual(rollbacks, []);
});

test("send 同步抛错不会中断队列", async () => {
  const sent = [];
  const errors = [];
  const queue = createTagSaveQueue({
    getInitial: () => false,
    send: (tid) => {
      sent.push(tid);
      if (tid === "a") throw new Error("sync");
      return Promise.resolve();
    },
    onError: (err) => errors.push(err.message)
  });
  queue.enqueue("a", true);
  queue.enqueue("b", true);
  await queue.wait();
  assert.deepEqual(sent, ["a", "b"]);
  assert.deepEqual(errors, ["sync"]);
  assert.equal(queue.pendingCount(), 0);
});

test("enqueueTask 排在前面的保存之后执行", async () => {
  const order = [];
  const gate = deferred();
  const queue = createTagSaveQueue({
    getInitial: () => false,
    send: (tid) => { order.push(`send:${tid}`); return gate.promise; }
  });
  queue.enqueue("a", true);
  queue.enqueueTask(() => { order.push("task"); });
  await flush();
  assert.deepEqual(order, ["send:a"]);
  gate.resolve();
  await queue.wait();
  assert.deepEqual(order, ["send:a", "task"]);
});

test("resetIfIdle 仅在空闲时清空脏标记", async () => {
  const gate = deferred();
  const queue = createTagSaveQueue({
    getInitial: () => false,
    send: () => gate.promise
  });
  queue.enqueue("a", true);
  assert.equal(queue.resetIfIdle(), false);
  assert.equal(queue.pendingCount(), 1);
  gate.resolve();
  await queue.wait();
  assert.equal(queue.hasDirty(), true);
  assert.equal(queue.resetIfIdle(), true);
  assert.equal(queue.hasDirty(), false);
});
