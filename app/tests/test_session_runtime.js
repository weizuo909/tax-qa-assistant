const assert = require("assert");
const fs = require("fs");
const path = require("path");
const runtime = require(path.join(__dirname, "..", "web", "session-runtime.js"));

function testMergeKeepsUserQuestion() {
  const view = runtime.mergeLiveView(
    [{ role: "user", content: "研发费用怎么加计扣除？", time: "t1" }, { role: "bot", content: "", pending: true }],
    "研发费用怎么加计扣除？",
    "先核对适用年度。",
    "t1",
    "running"
  );
  assert.strictEqual(view[0].role, "user");
  assert.strictEqual(view[0].content, "研发费用怎么加计扣除？");
  assert.strictEqual(view[1].role, "bot");
  assert.strictEqual(view[1].content, "先核对适用年度。");
  assert.strictEqual(view[1].pending, true);
}

function testMergeInsertsMissingUserBeforePendingBot() {
  const view = runtime.mergeLiveView(
    [{ role: "bot", content: "请补充企业类型。", pending: true }],
    "取暖费个人所得税政策",
    "请补充企业类型。",
    "t2",
    "running"
  );
  assert.strictEqual(view.length, 2);
  assert.strictEqual(view[0].role, "user");
  assert.strictEqual(view[0].content, "取暖费个人所得税政策");
  assert.strictEqual(view[1].role, "bot");
}

function testStaleOpenIsIgnored() {
  assert.strictEqual(runtime.shouldApplyOpen(1, 2, "b", "a", "idle", false), false);
  assert.strictEqual(runtime.shouldApplyOpen(2, 2, "b", "a", "idle", false), false);
  assert.strictEqual(runtime.shouldApplyOpen(2, 2, "b", "b", "idle", false), true);
}

function testRunningLocalViewBlocksServerOverwrite() {
  assert.strictEqual(runtime.shouldApplyOpen(3, 3, "a", "a", "running", true), false);
  assert.strictEqual(runtime.shouldApplyOpen(3, 3, "a", "a", "queued", true), false);
  assert.strictEqual(runtime.shouldApplyOpen(3, 3, "a", "a", "done", true), true);
}

function testMarkKind() {
  assert.strictEqual(runtime.sessionMarkKind("queued"), "queue");
  assert.strictEqual(runtime.sessionMarkKind("running"), "run");
  assert.strictEqual(runtime.sessionMarkKind("done"), "done");
  assert.strictEqual(runtime.sessionMarkKind("error"), "err");
  assert.strictEqual(runtime.sessionMarkKind("idle"), "");
}

function testMergeDoesNotDuplicateOnRepeatedTicks() {
  let view = [
    { role: "user", content: "在吗，你干嘛呢", time: "t0" },
    { role: "bot", content: "您好。", time: "t0" },
    { role: "user", content: "企业纳税信用等级什么情况下会被降为D级", time: "t1" },
    { role: "bot", content: "正在作答…", pending: true },
  ];
  for (let i = 0; i < 12; i += 1) {
    view = runtime.mergeLiveView(view, "企业纳税信用等级什么情况下会被降为D级", "理由" + i, "t1", "running");
  }
  const users = view.filter((item) => item.role === "user");
  const bots = view.filter((item) => item.role === "bot");
  assert.strictEqual(users.length, 2);
  assert.strictEqual(users[1].content, "企业纳税信用等级什么情况下会被降为D级");
  assert.strictEqual(bots.length, 2);
  assert.ok(!bots.some((item) => item.content === "正在作答…"));
}

function testMergePutsNewQuestionBeforePendingBot() {
  const view = runtime.mergeLiveView(
    [
      { role: "user", content: "在吗，你干嘛呢" },
      { role: "bot", content: "您好。" },
      { role: "bot", content: "", pending: true },
    ],
    "企业纳税信用等级什么情况下会被降为D级",
    "",
    "t1",
    "running"
  );
  const roles = view.map((item) => item.role + ":" + (item.content || "").slice(0, 4));
  assert.deepStrictEqual(view.map((item) => item.role), ["user", "bot", "user", "bot"]);
  assert.strictEqual(view[2].content, "企业纳税信用等级什么情况下会被降为D级");
  assert.ok(roles);
}

function testSpinnerCss() {
  const css = fs.readFileSync(path.join(__dirname, "..", "web", "styles.css"), "utf8");
  assert.ok(css.includes("animation: session-spin 0.75s linear infinite"));
  assert.ok(css.includes("@keyframes session-spin"));
}

testMergeKeepsUserQuestion();
testMergeInsertsMissingUserBeforePendingBot();
testStaleOpenIsIgnored();
testRunningLocalViewBlocksServerOverwrite();
testMarkKind();
testMergeDoesNotDuplicateOnRepeatedTicks();
testMergePutsNewQuestionBeforePendingBot();
testSpinnerCss();
console.log("test_session_runtime.js ok");
