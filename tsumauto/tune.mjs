// なぞり方を比べる。10秒ぶんの動きを1回だけ「記録」し、60秒間くり返し再生したときの成績を出す。
// 使い方: node tune.mjs
import { createRequire } from "node:module";
import { Worker, isMainThread, parentPort, workerData } from "node:worker_threads";
import { cpus } from "node:os";
const { Board, rng, spiral, polyline } = createRequire(import.meta.url)("./engine.js");

const LOOP = 10, GAP = 0.15, FAN_WAIT = 0.4, FANS = [0, 2, 3, 6];
const MAX_SPEED = 200; // 指で無理なく描ける速さ(1秒に画面2枚ぶんの幅)まで
const grid = (cols, rows) => rows.flatMap((y, j) => (j % 2 ? [...cols].reverse() : cols).map((x) => [x, y]));
const PLACES = {
  "6か所": grid([22, 50, 78], [72, 42]),
  "9か所": grid([22, 50, 78], [78, 54, 30]),
  "下段3か所": grid([22, 50, 78], [70]),
  "中段3か所": grid([22, 50, 78], [55]),
};

// fanEvery 本なぞるごとにファンをタップする。0 ならファンなし。
export function sequence(make, dur, fanEvery) {
  const out = [];
  for (let i = 0, t = 0; t + dur <= LOOP; i++) {
    out.push(make(i, t));
    t += dur + GAP;
    if (fanEvery && i % fanEvery === fanEvery - 1 && t + 0.1 <= LOOP) {
      out.push({ t0: t, t1: t + 0.08, fan: true });
      t += 0.08 + FAN_WAIT;
    }
  }
  return out;
}

export function candidates() {
  const out = [];
  for (const [place, pts] of Object.entries(PLACES)) {
    for (const size of [12, 16, 20]) for (const turns of [1, 1.5, 2, 2.5]) for (const dur of [0.4, 0.6, 0.9]) for (const fan of FANS) {
      const speed = (Math.PI * size * turns) / dur;
      if (speed > MAX_SPEED) continue;
      out.push({ name: `渦 ${place} 大きさ${size} ${turns}周 ${dur}秒 ファン${fan}`, kind: "渦", fan, strokes: sequence((i, t) => spiral(...pts[i % pts.length], size, turns, t, dur), dur, fan) });
    }
  }
  for (const gap of [9, 12, 15]) for (const dur of [2.4, 4.8]) {
    const h = [], v = [];
    for (let k = 0, y = 88; y > 15; y -= gap, k++) h.push(...(k % 2 ? [[92, y], [8, y]] : [[8, y], [92, y]]));
    for (let k = 0, x = 8; x < 93; x += gap, k++) v.push(...(k % 2 ? [[x, 20], [x, 85]] : [[x, 85], [x, 20]]));
    for (const [n, p] of [["横ジグザグ", h], ["縦ジグザグ", v]]) {
      if (polyline(p, 0, dur).length / dur > MAX_SPEED) continue;
      out.push({ name: `${n} 間隔${gap} ${dur}秒 ファン1`, kind: n, fan: 1, strokes: sequence((i, t) => polyline(p, t, dur), dur, 1) });
    }
  }
  for (const dur of [0.3, 0.5]) for (const fan of [3, 6]) {
    const r = rng(5);
    out.push({ name: `短い直線 ${dur}秒 ファン${fan}`, kind: "短い直線", fan, strokes: sequence((i, t) => {
      const x = 15 + r() * 70, y = 25 + r() * 55, a = r() * 6.28;
      return polyline([[x, y], [x + 30 * Math.cos(a), y + 30 * Math.sin(a)]], t, dur);
    }, dur, fan) });
  }
  return out;
}

export function play(strokes, { seed, kinds, radius, link, wobble = 2.5 }) {
  const board = new Board({ seed, kinds: 5, radius, link });
  // 手で描いたときのずれ。記録は1回なので、くり返しても同じずれになる。
  const r = rng(seed * 7 + 1);
  const off = strokes.map(() => ({ x: (r() - 0.5) * 4 * wobble, y: (r() - 0.5) * 4 * wobble, p: r() * 6.28 }));
  let on = -1, fanned = -1;
  for (let f = 0; f < 60 * 60; f++) {
    const t = (f / 60) % LOOP;
    const i = strokes.findIndex((s) => t >= s.t0 && t < s.t1);
    if (on >= 0 && i !== on) { board.up(); on = -1; }
    if (i >= 0 && strokes[i].fan) {
      if (fanned !== i) board.fan();
      fanned = i;
    } else if (i >= 0) {
      fanned = -1;
      const s = strokes[i], q = (t - s.t0) / (s.t1 - s.t0), p = s.at(q), o = off[i];
      const x = p.x + o.x + wobble * 0.5 * Math.sin(q * 9 + o.p), y = p.y + o.y + wobble * 0.5 * Math.cos(q * 7 + o.p);
      if (on < 0) { board.down(x, y); on = i; } else board.move(x, y);
    }
    board.tick();
  }
  return board;
}

export function score(strokes, seeds, links = [1.2, 1.4]) {
  let n = 0, total = 0, sum7 = 0;
  const chains = {};
  for (const link of links) for (const radius of [6.2, 7.2]) for (const seed of seeds) {
    const b = play(strokes, { seed, kinds: 5, radius, link });
    total += b.cleared;
    n++;
    for (const [k, v] of Object.entries(b.chains)) {
      chains[k] = (chains[k] || 0) + v;
      if (k >= 7) sum7 += v;
    }
  }
  const count = Object.values(chains).reduce((a, b) => a + b, 0);
  return { cleared: total / n, count: count / n, long: sum7 / n, mean: total / Math.max(1, count) };
}

if (!isMainThread) {
  const all = candidates();
  for (const i of workerData.jobs) parentPort.postMessage([i, score(all[i].strokes, workerData.seeds, workerData.links)]);
} else if (process.argv[1].endsWith("tune.mjs")) {
  const all = candidates();
  const run = (jobs, seeds, links) => new Promise((done, fail) => {
    const res = [], n = cpus().length;
    let left = n;
    for (let w = 0; w < n; w++) {
      const k = new Worker(new URL(import.meta.url), { workerData: { jobs: jobs.filter((_, i) => i % n === w), seeds, links } });
      k.on("message", (m) => res.push(m)).on("error", fail).on("exit", () => --left || done(res));
    }
  });
  const show = (r) => r.forEach(([i, s]) => console.log(`${s.cleared.toFixed(0).padStart(4)}個 ${s.count.toFixed(1).padStart(5)}本 平均${s.mean.toFixed(1)} 7個以上${s.long.toFixed(1)}  ${all[i].name}`));
  const first = (await run(all.map((_, i) => i), [1], [1.3])).sort((a, b) => b[1].cleared - a[1].cleared);
  console.log(`候補 ${all.length} 通り(1次)。種類ごとの最高:`);
  const label = (c) => (c.kind === "渦" ? `渦${c.fan}` : c.kind);
  const kinds = [...new Set(all.map(label))].map((k) => first.find(([i]) => label(all[i]) === k));
  show(kinds);
  // 1次と別の盤面で上位だけ測り直す(偶然よかっただけのものを落とす)。
  const again = [...new Set([...first.slice(0, 10), ...kinds].map(([i]) => i))];
  const second = (await run(again, [11, 12, 13, 14], [1.2, 1.4])).sort((a, b) => b[1].cleared - a[1].cleared);
  console.log("別の盤面で測り直し(60秒・スキルやボムなし):");
  show(second);
}
