const POLL_MS = 4000;
const POLL_MAX_MS = 60000;

/**
 * Run `task` now and then every few seconds while the tab is visible. A task
 * that throws is retried with a growing delay, except on a 401, which ends the
 * polling. onSettled runs after every round that was not a 401 and is told
 * how many rounds in a row have failed.
 */
export function startPolling(task, { onSettled, onUnauthorized }) {
  let failures = 0;
  let timer = null;
  let running = false;
  let stopped = false;

  async function run() {
    if (running || stopped) return;
    running = true;
    try {
      await task();
      failures = 0;
    } catch (error) {
      if (error.status === 401) {
        stopped = true;
        onUnauthorized();
        return;
      }
      failures += 1;
    } finally {
      running = false;
    }
    onSettled(failures);
    clearTimeout(timer);
    if (!document.hidden) {
      timer = setTimeout(run, Math.min(POLL_MS * 2 ** failures, POLL_MAX_MS));
    }
  }

  // Coming back from the site that sent the code is the moment it matters
  // most, so check at once rather than waiting out the interval.
  document.addEventListener("visibilitychange", () => {
    clearTimeout(timer);
    if (!document.hidden) run();
  });

  run();
}
