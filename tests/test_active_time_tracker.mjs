import assert from "node:assert/strict";
import test from "node:test";
import {ActiveTimeTracker} from "../frontend/js/components/active_time_tracker.js";

test("active time excludes pauses and has a strict 600-second threshold boundary", () => {
  const tracker = new ActiveTimeTracker(() => 0);

  tracker.startOrResume(0);
  tracker.pause(300_000);
  tracker.startOrResume(420_000);
  tracker.pause(720_000);

  assert.equal(tracker.getActiveSeconds(720_000), 600);
  tracker.startOrResume(720_000);
  tracker.pause(721_000);
  assert.equal(tracker.getActiveSeconds(721_000), 601);
});
