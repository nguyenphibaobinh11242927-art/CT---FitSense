export class ActiveTimeTracker {
  constructor(clock = () => performance.now()) {
    this.clock = clock;
    this.accumulatedMs = 0;
    this.runningSinceMs = null;
  }

  startOrResume(nowMs = this.clock()) {
    if (this.runningSinceMs === null) this.runningSinceMs = nowMs;
  }

  pause(nowMs = this.clock()) {
    if (this.runningSinceMs === null) return;
    this.accumulatedMs += Math.max(0, nowMs - this.runningSinceMs);
    this.runningSinceMs = null;
  }

  setRunning(running, nowMs = this.clock()) {
    if (running) this.startOrResume(nowMs);
    else this.pause(nowMs);
  }

  reset() {
    this.accumulatedMs = 0;
    this.runningSinceMs = null;
  }

  getActiveMs(nowMs = this.clock()) {
    if (this.runningSinceMs === null) return this.accumulatedMs;
    return this.accumulatedMs + Math.max(0, nowMs - this.runningSinceMs);
  }

  getActiveSeconds(nowMs = this.clock()) {
    return this.getActiveMs(nowMs) / 1000;
  }
}
