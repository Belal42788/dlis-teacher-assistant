// Saves of the same thing go to the program one after another, in the order they were asked for.
// Two quick clicks send two saves; without this they travel at the same time and the program may meet the older one last,
// so the screen shows the newer choice and the disk keeps the older. Different things never wait for each other.
// A save that fails does not stop the ones after it.
export function makeLane() {
  const tails = new Map();
  return function inLane(key, run) {
    const before = tails.get(key) || Promise.resolve();
    const mine = before.then(run, run);
    const tail = mine.then(() => {}, () => {});
    tails.set(key, tail);
    tail.then(() => { if (tails.get(key) === tail) tails.delete(key); });
    return mine;
  };
}

// Which saves share a lane: every PUT to one address, and the changes of one item (/api/tasks/5/update, /done, /delete, /hide share the lane of /api/tasks/5).
// Anything else (making something new, a long job, reading) has no lane and goes at once.
const ITEM = /^(\/api\/[a-z-]+\/[^/]+)\/(update|done|delete|hide)$/;
export function laneKey(method, path) {
  const p = String(path).split("?")[0];
  if (method === "PUT") return p;
  if (method === "POST") { const m = ITEM.exec(p); if (m) return m[1]; }
  return null;
}
