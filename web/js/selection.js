// Shared track selection (Library -> Schedule).
const ids = new Set();
const subs = [];
export const selection = {
  ids,
  toggle(id) { ids.has(id) ? ids.delete(id) : ids.add(id); subs.forEach(f => f()); },
  clear() { ids.clear(); subs.forEach(f => f()); },
  list() { return [...ids]; },
  onChange(f) { subs.push(f); },
};
