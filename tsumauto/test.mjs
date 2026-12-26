// node test.mjs  … 盤面のルールと、おすすめの動きの成績を確かめる
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { play } from "./tune.mjs";
const { Board, best, FAN, LOOP } = createRequire(import.meta.url)("./engine.js");

const put = (b, list) => { b.balls = list.map(([x, y, kind]) => ({ x, y, px: x, py: y, r: 6.8, a: 0, kind })); };
const trace = (list, link = 1.3) => {
  const b = new Board({ link });
  put(b, list);
  b.down(list[0][0], list[0][1]);
  for (const [x, y] of list.slice(1)) b.move(x, y);
  return [b.up(), b.cleared];
};
assert.deepEqual(trace([[20, 50, 1], [33, 50, 1], [46, 50, 1]]), [3, 3], "同じ種類3つは消える");
assert.deepEqual(trace([[20, 50, 1], [33, 50, 1]]), [2, 0], "2つでは消えない");
assert.deepEqual(trace([[20, 50, 1], [33, 50, 2], [46, 50, 1]]), [1, 0], "違う種類をはさんで離れているとつながらない");

const strokes = best();
assert.equal(strokes.filter((s) => !s.fan).length, 8);
assert.equal(strokes.filter((s) => s.fan).length, 4);
assert.ok(strokes.at(-1).t1 <= LOOP);
for (const s of strokes) if (!s.fan) for (let q = 0; q <= 1; q += 0.02) {
  const p = s.at(q);
  assert.ok(p.y < FAN.y - FAN.r, "渦がファンに触れない");
}

const avg = (ss, f) => { let n = 0, t = 0; for (const link of [1.2, 1.3, 1.4]) for (let seed = 21; seed < 41; seed++) { t += f(ss, { seed, kinds: 5, radius: 6.7, link }).cleared; n++; } return t / n; };
const withFan = avg(strokes, play), noFan = avg(strokes.filter((s) => !s.fan), play);
console.log(`60秒で消す数の平均: ファンあり ${withFan.toFixed(1)} / ファンなし ${noFan.toFixed(1)}`);
assert.ok(withFan > noFan * 1.5, "ファンを入れると明らかに増える");
console.log("OK");
