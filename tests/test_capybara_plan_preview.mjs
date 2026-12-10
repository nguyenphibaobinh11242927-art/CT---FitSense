import assert from "node:assert/strict";
import test from "node:test";

globalThis.localStorage = {getItem() { return null; }};
globalThis.window = {location: {origin: "https://fitsense.test"}};
const {CapybaraChat} = await import("../frontend/js/components/capybara_chat.js");
const {API} = await import("../frontend/js/api.js?v=3.0.2");

test("confirming a plan uses its exact draft ID and refreshes the Planner", async (t) => {
  const events = [];
  globalThis.document = {dispatchEvent: (event) => events.push(event.type)};
  API.auth.setSessionToken("token");
  const source = {id: "draft-in-api", changes: ["Thứ 4 → Thứ 5"]};
  const dialog = {
    ...CapybaraChat, messages: [], activeUserKey: "test@example.test", activeSessionToken: "token",
    pendingPlan: source, renderMessages() {}, scrollToBottom() {}, saveMessages() {}, playSuccessChime() {},
  };
  t.mock.method(API.capybara, "confirmPlan", async (id, apply, options) => {
    assert.equal(id, "draft-in-api");
    assert.equal(apply, true);
    assert.deepEqual(options, {sessionToken: "token", expectedUser: "test@example.test"});
    return {applied: true, persisted: true, reply: "Đã lưu"};
  });
  assert.notEqual(dialog.pendingPlan, null);
  await dialog.decidePlan(true);
  assert.equal(dialog.pendingPlan, null);
  assert.equal(dialog.messages.at(-1).content, "Đã lưu");
  assert.deepEqual(events, ["capy:plan-updated"]);
  API.auth.setSessionToken(null);
});

test("a stale draft response is ignored when the account changes", async (t) => {
  API.auth.setSessionToken("token");
  const dialog = {
    ...CapybaraChat, messages: [], activeUserKey: "test@example.test", activeSessionToken: "token",
    pendingPlan: {id: "draft-in-api", changes: []}, renderMessages() {},
  };
  t.mock.method(API.capybara, "confirmPlan", async () => {
    API.auth.setSessionToken("other-token");
    return {applied: true, persisted: true, reply: "Đã lưu"};
  });
  await dialog.decidePlan(true);
  assert.deepEqual(dialog.messages, []);
  API.auth.setSessionToken(null);
});
