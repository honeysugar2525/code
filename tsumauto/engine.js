// ツムツムに似せた盤面。なぞり方の比較 (tune.mjs) と練習盤 (index.html) の両方で使う。
// 長さの単位は「画面の幅 = 100」。本物のゲームのデータは使っていない。
(function (root) {
  const L = 2, R = 98, B = 95; // 盤面は x: 2..98, y: 0..95(下向き)

  function rng(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  class Board {
    constructor({ seed = 1, kinds = 5, radius = 6.8, link = 1.3, touch = 0.8 } = {}) {
      Object.assign(this, { kinds, radius, link, touch });
      this.rand = rng(seed);
      this.balls = [];
      this.chain = [];
      this.pops = [];
      this.time = 0;
      this.cleared = 0;
      this.chains = {};
      const n = Math.round((0.8 * (R - L) * B) / (Math.PI * radius * radius));
      for (let i = 0; i < n; i++) this.add(B - radius - this.rand() * 1.4 * B);
      for (let i = 0; i < 180; i++) this.physics();
    }

    add(y) {
      const r = this.radius * (0.97 + 0.06 * this.rand());
      const x = L + r + this.rand() * (R - L - 2 * r);
      this.balls.push({ x, y, px: x, py: y, r, a: this.rand() * 6.28, kind: Math.floor(this.rand() * this.kinds) });
    }

    physics() {
      const bs = this.balls;
      for (const b of bs) {
        const vx = (b.x - b.px) * 0.9, vy = Math.min(3, (b.y - b.py) * 0.96 + 0.09);
        b.px = b.x;
        b.py = b.y;
        b.x += vx;
        b.y += vy;
      }
      for (let it = 0; it < 5; it++) {
        for (let i = 0; i < bs.length; i++) {
          const a = bs[i];
          for (let j = 0; j < i; j++) {
            const b = bs[j], dx = a.x - b.x, dy = a.y - b.y, min = (a.r + b.r) * 0.98;
            const d2 = dx * dx + dy * dy;
            if (d2 >= min * min) continue;
            const d = Math.sqrt(d2) + 1e-6, o = (min - d) / d / 2;
            a.x += dx * o;
            a.y += dy * o;
            b.x -= dx * o;
            b.y -= dy * o;
          }
        }
        for (const b of bs) {
          b.x = Math.max(L + b.r, Math.min(R - b.r, b.x));
          const k = Math.abs(b.x - 50) / 48;
          b.y = Math.min(b.y, B - b.r - 8 * k * k * k);
        }
      }
    }

    // 1/60 秒進める
    tick() {
      this.time += 1 / 60;
      const due = this.pops.filter((p) => p.at <= this.time);
      if (due.length) {
        this.pops = this.pops.filter((p) => p.at > this.time);
        const gone = new Set(due.map((p) => p.ball));
        this.balls = this.balls.filter((b) => !gone.has(b));
        due.forEach((_, i) => this.add(-this.radius * (1 + (i % 4) * 2)));
      }
      this.physics();
    }

    // ファン: ツムを吹き上げて混ぜる
    fan() {
      for (const b of this.balls) {
        b.px = b.x - (this.rand() - 0.5) * 5;
        b.py = b.y + this.rand() * 4.5;
      }
    }

    down(x, y) {
      this.chain = [];
      this.last = null;
      this.move(x, y);
    }

    move(x, y) {
      const from = this.last || { x, y };
      const steps = Math.max(1, Math.ceil(Math.hypot(x - from.x, y - from.y) / 2));
      for (let s = 1; s <= steps; s++) {
        this.touchAt(from.x + ((x - from.x) * s) / steps, from.y + ((y - from.y) * s) / steps);
      }
      this.last = { x, y };
    }

    touchAt(x, y) {
      for (const b of this.balls) {
        if (b.popping || this.chain.includes(b) || Math.hypot(b.x - x, b.y - y) > b.r * this.touch) continue;
        const end = this.chain[this.chain.length - 1];
        if (!end || (end.kind === b.kind && Math.hypot(end.x - b.x, end.y - b.y) < this.link * 2 * this.radius)) this.chain.push(b);
      }
    }

    up() {
      const n = this.chain.length;
      if (n >= 3) {
        this.chain.forEach((b, i) => {
          b.popping = true;
          this.pops.push({ ball: b, at: this.time + 0.15 + 0.04 * i });
        });
        this.cleared += n;
        this.chains[n] = (this.chains[n] || 0) + 1;
      }
      this.chain = [];
      return n;
    }
  }

  // なぞり方 = ストロークの配列。各ストロークは {t0, t1, at(q)} (q は 0..1)。
  function spiral(cx, cy, size, turns, t0, dur) {
    return {
      t0, t1: t0 + dur,
      at: (q) => {
        const s = Math.sqrt(q), a = s * turns * 2 * Math.PI; // 速さがほぼ一定になる渦
        return { x: cx + size * s * Math.cos(a), y: cy + size * s * Math.sin(a) };
      },
    };
  }

  function polyline(pts, t0, dur) {
    const len = [0];
    for (let i = 1; i < pts.length; i++) len.push(len[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    return {
      t0, t1: t0 + dur, length: len[len.length - 1],
      at: (q) => {
        const want = q * len[len.length - 1];
        let i = 1;
        while (i < pts.length - 1 && len[i] < want) i++;
        const f = (want - len[i - 1]) / (len[i] - len[i - 1] || 1);
        return { x: pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * f, y: pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * f };
      },
    };
  }

  // tune.mjs で1位になった動き: 渦を2つ描いてファンを1回、を4回(約10秒)。
  const SPOTS = [[22, 78], [50, 78], [78, 78], [78, 54], [50, 54], [22, 54], [22, 30], [50, 30]];
  const FAN = { x: 88, y: 106, r: 8 }, LOOP = 10;
  function best() {
    const out = [];
    let t = 0;
    SPOTS.forEach(([x, y], i) => {
      out.push(spiral(x, y, 20, 2.5, t, 0.9));
      t += 1.05;
      if (i % 2) {
        out.push({ t0: t, t1: t + 0.08, fan: true });
        t += 0.48;
      }
    });
    return out;
  }

  const api = { Board, rng, spiral, polyline, best, SPOTS, FAN, LOOP, L, R, B };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Tsum = api;
})(typeof window !== "undefined" ? window : globalThis);
