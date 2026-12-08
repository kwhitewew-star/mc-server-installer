"""Signature animations played when a server type is picked (GLSL snippet), spliced into shaders.SCENE_FS."""

# server type -> animation id, duration (s), particle burst time and position (relative to the animation center)
ANIM_ID = {"vanilla": 1, "paper": 2, "purpur": 3, "folia": 4, "spigot": 5, "bukkit": 6, "fabric": 7,
           "quilt": 8, "babric": 9, "forge": 10, "neoforge": 11, "mohist": 12, "youer": 13, "arclight": 14,
           "banner": 15, "legacyfabric": 7,
           # Bedrock Edition servers
           "bds": 16, "levilamina": 17, "endstone": 18, "pocketmine": 19, "powernukkitx": 20, "nukkitmot": 21,
           "dragonfly": 22, "pufferfish": 23,
           # Paper / Folia forks and two more Bedrock loaders (2.1.0)
           "gale": 40, "leaves": 41, "luminol": 42, "canvas": 43, "tessera": 44, "etheriummc": 45, "kindling": 46,
           "foliaforall": 47, "universalfolia": 48, "liteloaderbds": 49, "bdsx": 50,
           # limited-time event loaders (core/events.py)
           "ev_halloween": 30, "ev_christmas": 31, "ev_newyear": 32, "ev_valentine": 33, "ev_aprilfools": 34}
ANIM_DUR = {"paper": 2.1, "ev_halloween": 4.6, "ev_christmas": 5.0, "ev_newyear": 5.0, "ev_valentine": 4.4,
            "ev_aprilfools": 4.6}
DEFAULT_DUR = 2.7
ANIM_BURST = {
    "vanilla": (0.42, (0.0, -0.55, 0.0)),
    "forge": (0.42, (0.15, -0.2, 0.0)),
    "neoforge": (0.42, (0.15, -0.2, 0.0)),
    "mohist": (0.84, (0.0, 0.0, 0.0)),
    "youer": (0.84, (0.0, 0.0, 0.0)),
    "arclight": (0.82, (0.0, 0.0, 0.0)),
    "quilt": (0.52, (0.0, 0.0, 0.0)),
    "babric": (0.56, (0.0, 0.0, 0.0)),
    "purpur": (0.75, (0.0, 0.3, 0.0)),
    "bds": (0.2, (0.0, -1.05, 0.0)),
    "levilamina": (0.62, (0.0, 0.0, 0.0)),
    "endstone": (0.38, (0.0, 0.0, 0.0)),
    "pocketmine": (0.5, (0.35, -0.15, 0.0)),
    "powernukkitx": (0.6, (0.0, 0.0, 0.0)),
    "nukkitmot": (0.55, (0.0, 0.85, 0.0)),
    "pufferfish": (0.42, (0.0, 0.0, 0.0)),
    "leaves": (0.24, (0.0, -0.9, 0.0)),
    "luminol": (0.42, (0.0, 0.0, 0.0)),
    "tessera": (0.72, (0.0, 0.0, 0.0)),
    "etheriummc": (0.5, (0.0, 0.0, 0.0)),
    "kindling": (0.45, (0.0, -0.5, 0.0)),
    "foliaforall": (0.62, (0.0, 0.0, 0.0)),
    "liteloaderbds": (0.7, (0.0, -0.25, 0.0)),
    "bdsx": (0.7, (0.0, -0.2, 0.0)),
    # several bursts: a list of (time, offset)
    "ev_halloween": (0.62, (0.0, 0.0, 0.0)),
    "ev_christmas": (0.8, (0.0, 1.05, 0.0)),
    "ev_newyear": [(0.16, (-1.3, 0.9, 0.0)), (0.29, (0.9, 1.25, 0.0)), (0.42, (-0.2, 1.55, 0.0)),
                   (0.55, (1.5, 0.55, 0.0)), (0.68, (-0.9, 1.35, 0.0))],
    "ev_valentine": (0.45, (0.55, 0.45, 0.0)),
    "ev_aprilfools": (0.5, (-0.9, -0.35, 0.0)),
}
# screen flash (time, rgb) for big moments
ANIM_FLASH = {"ev_aprilfools": (0.5, (1.0, 0.75, 0.4))}
ANIM_CENTER = (0.95, 0.0, 0.0)
ANIM_SCALE = 0.82
ANIM_BURST = {k: [(t, tuple(c * ANIM_SCALE for c in off)) for t, off in (v if isinstance(v, list) else [v])]
              for k, v in ANIM_BURST.items()}

UNIFORMS = """
uniform int   uAnim;       // 0 = none
uniform float uAT;         // 0..1 progress
uniform float uGlassVis;   // visibility of the default glass object 0..1
uniform vec3  uAC;         // animation center
"""

HELPERS = """
vec3 gL = vec3(0.0);   // local coords of the closest part (for materials)
float gK = 0.0;
float gCloth = 0.0;    // 1 for cloth (soft sheen instead of gloss)

float sdBox(vec3 p, vec3 b) { vec3 q = abs(p) - b; return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0); }
float sdCapsule(vec3 p, vec3 a, vec3 b, float r) {
    vec3 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0); return length(pa - ba * h) - r; }
float sdEllipsoid(vec3 p, vec3 r) { float k0 = length(p / r); float k1 = length(p / (r * r)); return k0 * (k0 - 1.0) / max(k1, 1e-4); }
float dot2(vec3 v) { return dot(v, v); }
float udTri(vec3 p, vec3 a, vec3 b, vec3 c) {
    vec3 ba = b - a, pa = p - a, cb = c - b, pb = p - b, ac = a - c, pc = p - c;
    vec3 nor = cross(ba, ac);
    return sqrt((sign(dot(cross(ba, nor), pa)) + sign(dot(cross(cb, nor), pb)) + sign(dot(cross(ac, nor), pc)) < 2.0)
        ? min(min(dot2(ba * clamp(dot(ba, pa) / dot2(ba), 0.0, 1.0) - pa),
                  dot2(cb * clamp(dot(cb, pb) / dot2(cb), 0.0, 1.0) - pb)),
                  dot2(ac * clamp(dot(ac, pc) / dot2(ac), 0.0, 1.0) - pc))
        : dot(nor, pa) * dot(nor, pa) / dot2(nor));
}
float seg(float t, float a, float b) { return clamp((t - a) / (b - a), 0.0, 1.0); }
float easeOut(float x) { x = clamp(x, 0.0, 1.0); return 1.0 - (1.0 - x) * (1.0 - x) * (1.0 - x); }
float easeOutBack(float x) { x = clamp(x, 0.0, 1.0); float c1 = 1.70158, c3 = c1 + 1.0;
    return 1.0 + c3 * pow(x - 1.0, 3.0) + c1 * pow(x - 1.0, 2.0); }
float h1(float a, float b) { return fract(sin(a * 127.1 + b * 311.7) * 43758.5453); }

float dot2v(vec2 v) { return dot(v, v); }
float sdBox2(vec2 p, vec2 b) { vec2 d = abs(p) - b; return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0); }
float sdEqTri(vec2 p, float r) {
    const float k = 1.7320508;
    p.x = abs(p.x) - r; p.y = p.y + r / k;
    if (p.x + k * p.y > 0.0) p = vec2(p.x - k * p.y, -k * p.x - p.y) / 2.0;
    p.x -= clamp(p.x, -2.0 * r, 0.0);
    return -length(p) * sign(p.y);
}
float sdCappedCone(vec3 p, float h, float r1, float r2) {   // y in [-h, h], radius r1 at the bottom, r2 at the top
    vec2 q = vec2(length(p.xz), p.y);
    vec2 k1 = vec2(r2, h), k2 = vec2(r2 - r1, 2.0 * h);
    vec2 ca = vec2(q.x - min(q.x, (q.y < 0.0) ? r1 : r2), abs(q.y) - h);
    vec2 cb = q - k1 + k2 * clamp(dot(k1 - q, k2) / dot2v(k2), 0.0, 1.0);
    float s = (cb.x < 0.0 && ca.y < 0.0) ? -1.0 : 1.0;
    return s * sqrt(min(dot2v(ca), dot2v(cb)));
}
float sdHeart(vec2 p) {                                     // tip at (0,0), top at y ~ 1.1
    p.x = abs(p.x);
    if (p.y + p.x > 1.0) return sqrt(dot2v(p - vec2(0.25, 0.75))) - 0.35355339;
    return sqrt(min(dot2v(p - vec2(0.0, 1.0)), dot2v(p - 0.5 * max(p.x + p.y, 0.0)))) * sign(p.x - p.y);
}
float sdStar5(vec2 p, float r, float rf) {
    const vec2 k1 = vec2(0.809016994375, -0.587785252292);
    const vec2 k2 = vec2(-k1.x, k1.y);
    p.x = abs(p.x);
    p -= 2.0 * max(dot(k1, p), 0.0) * k1;
    p -= 2.0 * max(dot(k2, p), 0.0) * k2;
    p.x = abs(p.x);
    p.y -= r;
    vec2 ba = rf * vec2(-k1.y, k1.x) - vec2(0.0, 1.0);
    float h = clamp(dot(p, ba) / dot(ba, ba), 0.0, r);
    return length(p - ba * h) * sign(p.y * ba.x - p.x * ba.y);
}
float extrude(float d2, float z, float hz) { vec2 w = vec2(d2, abs(z) - hz); return min(max(w.x, w.y), 0.0) + length(max(w, 0.0)); }
// height of a dropped object bouncing on the ground (gravity + restitution); tau in seconds
float bounceH(float tau, float h0) {
    const float g = 24.0;
    float tf = sqrt(2.0 * h0 / g);
    if (tau < tf) return h0 - 0.5 * g * tau * tau;
    tau -= tf;
    float v = g * tf * 0.42;
    for (int i = 0; i < 4; i++) {
        float tb = 2.0 * v / g;
        if (tau < tb) return v * tau - 0.5 * g * tau * tau;
        tau -= tb;
        v *= 0.42;
    }
    return 0.0;
}

vec3 bez(float t) {   // paper plane flight path
    vec3 a = vec3(-4.4, -2.2, 1.2), b = vec3(-1.4, -1.8, -0.6), c = vec3(1.4, 1.0, 0.0), d = vec3(4.8, 2.8, 1.6);
    float u = 1.0 - t;
    return u * u * u * a + 3.0 * u * u * t * b + 3.0 * u * t * t * c + t * t * t * d;
}
"""

MAP_ANIM = """
vec2 mapAnimLocal(vec3 q);
vec2 mapAnim(vec3 p) {
    float t = uAT;
    vec3 q = p - uAC;
    vec2 r = vec2(1e3, 0.0);
    if (uAnim == 2) {                                   // Paper: paper plane
        vec3 pos = bez(t);
        vec3 fwd = normalize(bez(min(t + 0.01, 1.0)) - bez(max(t - 0.01, 0.0)));
        vec3 rgt = normalize(cross(vec3(0.0, 1.0, 0.0), fwd));
        vec3 up = cross(fwd, rgt);
        float roll = sin(t * 7.0) * 0.55;
        vec3 rg2 = rgt * cos(roll) + up * sin(roll);
        vec3 up2 = up * cos(roll) - rgt * sin(roll);
        vec3 w = p - pos;
        float bnd = length(w) - 1.2;
        if (bnd > 0.4) return vec2(bnd, 0.0);
        vec3 l = vec3(dot(w, fwd), dot(w, up2), dot(w, rg2)) * 1.1;
        vec3 N = vec3(0.95, 0.0, 0.0), C = vec3(-0.6, 0.0, 0.0);
        vec3 L = vec3(-0.6, 0.12, -0.62), R = vec3(-0.6, 0.12, 0.62), K = vec3(-0.6, -0.24, 0.0);
        float d = min(min(udTri(l, N, C, L), udTri(l, N, C, R)), udTri(l, N, C, K)) - 0.012;
        gL = l;
        return vec2(d / 1.1, 2.0);
    }
    const float AS = 0.82;                             // animation scale
    vec2 rr = mapAnimLocal(q / AS);
    return vec2(rr.x * AS, rr.y);
}

vec2 mapAnimLocal(vec3 q) {
    float t = uAT;
    vec2 r = vec2(1e3, 0.0);
    float bnd = length(q) - 3.2;
    if (bnd > 0.6) return vec2(bnd, 0.0);

    if (uAnim == 1) {                                   // Vanilla: grass block drops and bounces
        float drop = seg(t, 0.0, 0.42);
        float y = 3.4 * (1.0 - drop * drop);
        float bt = seg(t, 0.42, 0.9);
        y += abs(sin(bt * 9.42)) * 0.45 * (1.0 - bt);
        float s = 1.0 - seg(t, 0.88, 1.0);
        if (s < 0.01) return r;
        vec3 l = q - vec3(0.0, y - 0.15, 0.0);
        l.xz *= rot(t * 5.0 + 0.6);
        l.yz *= rot(0.3);
        l /= s;
        gL = l;
        r = vec2((sdBox(l, vec3(0.52)) - 0.03) * s, 1.0);
    } else if (uAnim == 3) {                            // Purpur: three blocks rise and stack
        float sh = 1.0 - seg(t, 0.9, 1.0);
        if (sh < 0.01) return r;
        for (int i = 0; i < 3; i++) {
            float fi = float(i);
            float k = easeOutBack(seg(t, 0.04 + fi * 0.16, 0.42 + fi * 0.16));
            vec3 l = q - vec3(0.0, mix(-3.8, -0.95 + fi * 0.64, k), 0.0);
            l.xz *= rot((1.0 - k) * 4.0 + 0.6);
            l.yz *= rot(0.22);
            float d = (sdBox(l / sh, vec3(0.3)) - 0.015) * sh;
            if (d < r.x) { r = vec2(d, 3.0); gL = l / sh; gK = fi; }
        }
    } else if (uAnim == 4) {                            // Folia: leaves swirl in a whirlwind
        for (int i = 0; i < 7; i++) {
            float fi = float(i);
            float k = seg(t, fi * 0.04, 0.78 + fi * 0.03);
            float sh = smoothstep(0.0, 0.1, k) * (1.0 - seg(t, 0.9, 1.0));
            if (sh < 0.01) continue;
            float a = fi * 0.9 + k * 5.0;
            float rr = 0.25 + k * 1.7;
            vec3 c = vec3(cos(a) * rr, 1.3 - k * 2.6 + sin(k * 9.0 + fi) * 0.18, sin(a) * rr * 0.6);
            vec3 l = q - c;
            l.xz *= rot(a + k * 3.0);
            l.xy *= rot(0.6 * sin(k * 8.0 + fi));
            float d = sdEllipsoid(l / sh, vec3(0.34, 0.025, 0.17)) * sh;
            if (d < r.x) { r = vec2(d, 4.0); gL = l / sh; }
        }
    } else if (uAnim == 5) {                            // Spigot: water stream from a tap
        float pop = easeOutBack(seg(t, 0.0, 0.18)) * (1.0 - seg(t, 0.9, 1.0));
        if (pop < 0.01) return r;
        vec3 l = (q - vec3(0.0, -0.05, 0.0)) / pop;
        float pipe = sdCapsule(l, vec3(-1.3, 1.0, 0.0), vec3(0.0, 1.0, 0.0), 0.13);
        float spout = sdCapsule(l, vec3(0.0, 1.0, 0.0), vec3(0.0, 0.72, 0.0), 0.11);
        vec3 hl = l - vec3(-0.35, 1.25, 0.0);
        hl.xz *= rot(seg(t, 0.08, 0.24) * 1.57);
        float handle = min(sdBox(hl, vec3(0.26, 0.03, 0.04)) - 0.02,
                           sdCapsule(l, vec3(-0.35, 1.0, 0.0), vec3(-0.35, 1.25, 0.0), 0.04));
        r = vec2(min(min(pipe, spout), handle) * pop, 5.0);
        float w0 = seg(t, 0.2, 0.4), w1 = seg(t, 0.75, 0.9);
        if (w0 > 0.0 && w1 < 1.0) {
            float wob = 0.012 * sin(l.y * 18.0 - uTime * 25.0);
            float ws = sdCapsule(l, vec3(0.0, mix(0.7, -1.3, w1), 0.0), vec3(0.0, mix(0.7, -1.3, w0), 0.0), 0.055 + wob);
            if (ws * pop < r.x) r = vec2(ws * pop, 6.0);
        }
        float sp = seg(t, 0.4, 0.92);
        if (sp > 0.0 && sp < 1.0) {
            vec3 sl = l - vec3(0.0, -1.3, 0.0);
            float ring = length(vec2(length(sl.xz) - sp * 1.0, sl.y)) - 0.035 * (1.0 - sp);
            if (ring * pop < r.x) r = vec2(ring * pop, 6.0);
        }
        gL = l;
    } else if (uAnim == 6) {                            // CraftBukkit: lava poured into a bucket
        float pop = easeOutBack(seg(t, 0.0, 0.15)) * (1.0 - seg(t, 0.92, 1.0));
        if (pop < 0.01) return r;
        vec3 l = (q - vec3(0.0, -0.2, 0.0)) / pop;
        vec3 bq = l - vec3(0.0, -0.85, 0.0);
        bq.yz *= rot(0.5);
        float rad = 0.47 + 0.08 * clamp((bq.y + 0.42) / 0.84, 0.0, 1.0);
        float outer = max(length(bq.xz) - rad, abs(bq.y) - 0.42);
        float inner = max(length(bq.xz) - (rad - 0.05), -(bq.y + 0.36));
        float shell = max(outer, -inner) * 0.9;
        vec3 hq = bq - vec3(0.0, 0.42, 0.0);
        float handle = max(length(vec2(length(hq.xy) - 0.56, hq.z)) - 0.025, -hq.y);
        r = vec2(min(shell, handle) * pop, 9.0);
        float fill = seg(t, 0.28, 0.85);
        float level = mix(-0.36, 0.30, fill);
        if (fill > 0.0) {
            float lava = max(length(bq.xz) - (rad - 0.06), max(bq.y - level, -bq.y - 0.36));
            if (lava * pop < r.x) r = vec2(lava * pop, 7.0);
        }
        float bsz = 0.34 * (1.0 - seg(t, 0.2, 0.85) * 0.85);
        vec3 sb = l - vec3(0.0, 1.45, 0.0);
        sb.xz *= rot(uTime * 0.6);
        float src = sdBox(sb, vec3(bsz)) - 0.03;
        if (src * pop < r.x) r = vec2(src * pop, 7.0);
        float s0 = seg(t, 0.12, 0.3), s1 = seg(t, 0.78, 0.92);
        float topY = 1.45 - bsz, botY = -0.85 + level * 0.9;
        if (s0 > 0.0 && s1 < 1.0) {
            float wob = 0.015 * sin(l.y * 14.0 - uTime * 18.0);
            float st = sdCapsule(l, vec3(0.0, mix(topY, botY, s1), 0.0), vec3(0.0, mix(topY, botY, s0), 0.0), 0.075 + wob);
            if (st * pop < r.x) r = vec2(st * pop, 7.0);
        }
        gL = l;
    } else if (uAnim == 7) {                            // Fabric: cloth flutters in
        float inx = easeOut(seg(t, 0.0, 0.4)), outx = seg(t, 0.8, 1.0);
        vec3 l = q - vec3(mix(-4.2, 0.0, inx) + outx * outx * 5.0, 0.1 + outx * 1.5, 0.0);
        l.xy *= rot(0.15 - outx * 0.6);
        float b2 = length(l) - 1.6;
        if (b2 > 0.6) return vec2(b2, 0.0);
        vec3 w = l;
        w.z -= 0.2 * sin(l.x * 3.2 - uTime * 7.0) * (l.x + 1.1) * 0.5 + 0.08 * sin(l.y * 4.5 + uTime * 5.0);
        gL = w;
        r = vec2((sdBox(w, vec3(1.05, 0.68, 0.012)) - 0.004) * 0.55, 8.0);
    } else if (uAnim == 8) {                            // Quilt: patches gather into a quilt
        float o = seg(t, 0.86, 1.0);
        for (int i = 0; i < 9; i++) {
            float fi = float(i);
            vec3 tgt = vec3(mod(fi, 3.0) - 1.0, floor(fi / 3.0) - 1.0, 0.0) * 0.47;
            vec3 dir = normalize(vec3(h1(fi, 1.0) - 0.5, h1(fi, 2.0) - 0.5, h1(fi, 3.0) * 0.5) + 1e-3);
            float k = easeOutBack(seg(t, fi * 0.035, 0.42 + fi * 0.035));
            vec3 c = mix(dir * 4.5, tgt, k) + vec3(0.0, -o * o * 4.0, 0.0);
            vec3 l = q - c;
            l.xy *= rot((1.0 - k) * 5.0 + fi);
            l.yz *= rot(0.25 * (1.0 - k) + 0.2);
            float d = sdBox(l, vec3(0.215, 0.215, 0.03)) - 0.012;
            if (d < r.x) { r = vec2(d, 20.0 + fi); gL = l; }
        }
    } else if (uAnim == 9) {                            // Babric: small cubes assemble into a block
        float o = 1.0 - seg(t, 0.88, 1.0);
        if (o < 0.01) return r;
        vec3 qq = q;
        qq.xz *= rot(t * 1.6);
        qq.yz *= rot(0.3);
        for (int i = 0; i < 8; i++) {
            float fi = float(i);
            vec3 tgt = (vec3(mod(fi, 2.0), mod(floor(fi / 2.0), 2.0), floor(fi / 4.0)) - 0.5) * 0.54;
            vec3 dir = normalize(vec3(h1(fi, 7.0) - 0.5, h1(fi, 8.0) - 0.5, h1(fi, 9.0) - 0.5) + 1e-3);
            float k = easeOutBack(seg(t, fi * 0.05, 0.45 + fi * 0.05));
            vec3 l = qq - mix(dir * 3.5, tgt, k);
            l.xz *= rot((1.0 - k) * 6.0);
            l.xy *= rot((1.0 - k) * 4.0);
            float d = (sdBox(l / o, vec3(0.26)) - 0.01) * o;
            if (d < r.x) { r = vec2(d, 10.0); gL = l / o + tgt; }
        }
        // once assembled, a Fabric cloth band wraps the block
        float band = seg(t, 0.55, 0.72) * o;
        if (band > 0.01) {
            vec3 bl = qq;
            float strip = sdBox(bl, vec3(0.565, 0.075, 0.565)) - 0.006;
            strip = max(strip, -sdBox(bl, vec3(0.545, 0.3, 0.545)));
            strip = max(strip, max(abs(bl.x), abs(bl.z)) - 0.565 * mix(0.2, 1.0, band));
            if (strip < r.x) { r = vec2(strip, 16.0); gL = bl; }
        }
    } else if (uAnim == 10 || uAnim == 11) {            // Forge / NeoForge: hammer strikes the anvil
        float pop = easeOutBack(seg(t, 0.0, 0.15)) * (1.0 - seg(t, 0.92, 1.0));
        if (pop < 0.01) return r;
        vec3 l = q / pop - vec3(0.0, -0.55, 0.0);
        l.xz *= rot(0.5);
        float anv = sdBox(l - vec3(0.0, -0.45, 0.0), vec3(0.5, 0.11, 0.32)) - 0.02;
        anv = min(anv, sdBox(l - vec3(0.0, -0.16, 0.0), vec3(0.2, 0.2, 0.16)) - 0.02);
        anv = min(anv, sdBox(l - vec3(-0.05, 0.17, 0.0), vec3(0.62, 0.13, 0.28)) - 0.03);
        anv = min(anv, sdCapsule(l, vec3(0.55, 0.2, 0.0), vec3(1.0, 0.24, 0.0), 0.09));
        r = vec2(anv * pop, 11.0);
        float a;
        if (t < 0.3) a = mix(0.2, 1.35, easeOut(t / 0.3));
        else if (t < 0.42) { float u = (t - 0.3) / 0.12; a = mix(1.35, 0.0, u * u); }
        else a = 0.28 * sin(seg(t, 0.42, 0.6) * 3.14159) * (1.0 - seg(t, 0.42, 0.6));
        vec3 hp = l - vec3(-0.95, 0.53, 0.0);
        hp.xy = rot(a) * hp.xy;
        float handle = sdCapsule(hp, vec3(0.0), vec3(1.0, 0.0, 0.0), 0.04);
        float head = sdBox(hp - vec3(1.0, 0.0, 0.0), vec3(0.13, 0.22, 0.15)) - 0.02;
        float hm = min(handle, head);
        if (hm * pop < r.x) r = vec2(hm * pop, (uAnim == 11 && head < handle) ? 12.0 : 11.0);
        if (uAnim == 11) {
            float sw = seg(t, 0.42, 0.85);
            if (sw > 0.0 && sw < 1.0) {
                vec3 sq = l - vec3(0.0, 0.31, 0.0);
                float ring = length(vec2(length(sq.xz) - sw * 2.4, sq.y)) - 0.04 * (1.0 - sw);
                if (ring * pop < r.x) r = vec2(ring * pop, 12.0);
            }
        }
        gL = l;
    } else if (uAnim == 12 || uAnim == 13) {            // Mohist / Youer: two orbs merge
        float pop = easeOutBack(seg(t, 0.0, 0.15));
        float boom = seg(t, 0.82, 1.0);
        float sep = mix(1.8, 0.0, easeOut(seg(t, 0.1, 0.62)));
        float ang = t * 9.0;
        vec3 pa = vec3(cos(ang), 0.25 * sin(ang * 0.5), sin(ang)) * sep * 0.5;
        float ra = 0.42 * pop * (1.0 + boom * 0.8) * (1.0 - boom);
        if (ra < 0.005) return r;
        float d = smin(length(q - pa) - ra, length(q + pa) - ra, 0.45 * max(pop, 0.1));
        r = vec2(d, 13.0);
        gL = q;
        gK = dot(q, normalize(pa + vec3(1e-4)));
    } else if (uAnim == 14) {                           // Arclight: lightning between two orbs
        float pop = easeOutBack(seg(t, 0.0, 0.15)) * (1.0 - seg(t, 0.9, 1.0));
        if (pop < 0.01) return r;
        vec3 A = vec3(-1.15, 0.0, 0.0), B = vec3(1.15, 0.0, 0.0);
        r = vec2(min(length(q - A), length(q - B)) - 0.24 * pop, 5.0);
        if (t > 0.15 && t < 0.85) {
            float seed = floor(uTime * 22.0);
            vec3 prev = A;
            float bolt = 1e3;
            for (int i = 1; i <= 7; i++) {
                float fi = float(i);
                vec3 nx = mix(A, B, fi / 7.0);
                if (i < 7) nx += vec3(0.0, h1(fi, seed) - 0.5, h1(fi, seed + 3.0) - 0.5) * 0.55;
                bolt = min(bolt, sdCapsule(q, prev, nx, 0.024));
                prev = nx;
            }
            if (bolt < r.x) r = vec2(bolt, 14.0);
        }
        gL = q;
    } else if (uAnim == 15) {                           // Banner: a flag rises and waves
        float rise = easeOutBack(seg(t, 0.0, 0.35));
        float o = seg(t, 0.88, 1.0);
        vec3 l = q - vec3(0.0, mix(-3.6, -0.4, rise) - o * o * 4.0, 0.0);
        float pole = sdCapsule(l, vec3(-0.75, -1.5, 0.0), vec3(-0.75, 1.35, 0.0), 0.045);
        pole = min(pole, sdCapsule(l, vec3(-0.75, 1.3, 0.0), vec3(0.45, 1.3, 0.0), 0.035));
        r = vec2(pole, 5.0);
        vec3 w = l - vec3(-0.15, 0.5, 0.0);
        float sway = (1.3 - l.y) * 0.5;
        w.z -= 0.16 * sin(w.x * 3.0 - uTime * 5.0) * sway + 0.05 * sin(w.y * 5.0 + uTime * 3.0);
        float cl = (sdBox(w, vec3(0.55, 0.78, 0.012)) - 0.004) * 0.6;
        if (cl < r.x) { r = vec2(cl, 15.0); gL = w; }
    } else if (uAnim == 30) {                           // Halloween: a pumpkin block grows while spinning
        float s = (0.12 + 0.88 * easeOutBack(seg(t, 0.0, 0.62))) * (1.0 - seg(t, 0.9, 1.0));
        if (s < 0.01) return r;
        vec3 l = (q - vec3(0.0, -0.15, 0.0)) / s;
        l.xz *= rot((1.0 - easeOut(seg(t, 0.0, 0.82))) * 12.566 - 0.45);
        l.yz *= rot(-0.18);
        float body = sdBox(l, vec3(0.85));
        float stem = sdBox(l - vec3(0.0, 0.85 + 0.16, 0.0), vec3(0.106, 0.16, 0.106));
        r = vec2(body * s, 40.0); gL = l;
        if (stem * s < r.x) r = vec2(stem * s, 41.0);
    } else if (uAnim == 31) {                           // Christmas: a tree builds itself, ornaments drop in
        float o = 1.0 - seg(t, 0.93, 1.0);
        if (o < 0.01) return r;
        vec3 l = (q - vec3(0.0, -0.15, 0.0)) / o;
        l.xz *= rot(t * 2.6);
        float tr = easeOut(seg(t, 0.0, 0.14));
        if (tr > 0.0) {
            float h = 0.3 * tr;
            float d = sdBox(l - vec3(0.0, -1.5 + h, 0.0), vec3(0.15, h, 0.15)) - 0.02;
            r = vec2(d * o, 44.0); gL = l;
        }
        for (int i = 0; i < 3; i++) {
            float fi = float(i);
            float k = easeOutBack(seg(t, 0.14 + fi * 0.1, 0.32 + fi * 0.1));
            if (k <= 0.0) continue;
            float base = -1.0 + fi * 0.62;
            float hh = 0.42 - fi * 0.04;
            vec3 c = l - vec3(0.0, base + hh + (1.0 - k) * 3.5, 0.0);
            c.xz *= rot((1.0 - k) * 4.0);
            float rad = 1.0 - fi * 0.25;
            float ang = atan(c.z, c.x);
            float d = sdCappedCone(c, hh, rad, 0.08) * 0.8 + 0.035 * sin(ang * 11.0) * smoothstep(0.3, -hh, c.y);
            if (d * o < r.x) { r = vec2(d * o, 43.0); gL = c; }
        }
        for (int i = 0; i < 8; i++) {                     // ornaments: dropped, they bounce onto the branches
            float fi = float(i);
            float start = 0.48 + fi * 0.035;
            if (t < start) continue;
            float layer = mod(fi, 3.0);
            float a = fi * 2.4;
            float yb = -1.0 + layer * 0.62 + 0.12;
            float rr = (1.0 - layer * 0.25) * 0.88 + 0.07;
            vec3 tgt = vec3(cos(a) * rr, yb, sin(a) * rr);
            float h = bounceH((t - start) * 5.0, 2.6);
            float d = length(l - tgt - vec3(0.0, h, 0.0)) - 0.1;
            if (d * o < r.x) { r = vec2(d * o, 45.0); gK = fi; gL = l; }
        }
        float st = easeOutBack(seg(t, 0.78, 0.88));
        if (st > 0.0) {
            vec3 sp = l - vec3(0.0, 0.92, 0.0);
            sp.xz *= rot(-t * 2.6 + uTime * 2.0);
            float d = (extrude(sdStar5(sp.xy / st, 0.3, 0.42) * st, sp.z, 0.05 * st) - 0.012);
            if (d * o < r.x) { r = vec2(d * o, 46.0); gL = sp; }
        }
    } else if (uAnim == 32) {                           // New year: rockets fly up into the sky and burst
        vec3 l = q;
        float xs[5] = float[5](-1.3, 0.9, -0.2, 1.5, -0.9);
        float ys[5] = float[5](0.9, 1.25, 1.55, 0.55, 1.35);
        for (int i = 0; i < 5; i++) {
            float fi = float(i);
            float t0 = 0.02 + fi * 0.13;
            float up = seg(t, t0, t0 + 0.14);
            vec3 start = vec3(xs[i] * 0.6, -2.7, 0.0);
            vec3 apex = vec3(xs[i], ys[i], 0.3 * sin(fi * 2.0));
            if (up > 0.0 && up < 1.0) {
                vec3 pos = mix(start, apex, easeOut(up)) + vec3(0.05 * sin(up * 30.0 + fi), 0.0, 0.0);
                vec3 dir = normalize(apex - start);
                float d = sdCapsule(l, pos - dir * 0.3, pos, 0.055);
                if (d < r.x) { r = vec2(d, 48.0); gL = l - pos; }
                float sp = length(l - (pos - dir * 0.4)) - 0.065;          // exhaust flame
                if (sp < r.x) r = vec2(sp, 53.0);
            } else if (up <= 0.0) {
                r.x = min(r.x, length(l - start) - 0.4);
            }
            float ex = seg(t, t0 + 0.14, t0 + 0.36);
            if (ex > 0.0 && ex < 1.0) {
                vec3 c = apex - vec3(0.0, ex * ex * 0.7, 0.0);
                float rad = 1.0 * easeOut(ex);
                float bd = length(l - c) - rad;
                if (bd < 0.3) {
                    for (int k = 0; k < 16; k++) {
                        float fk = float(k);
                        vec3 dir = normalize(vec3(h1(fk, fi + 1.0) - 0.5, h1(fk, fi + 7.0) - 0.5, h1(fk, fi + 13.0) - 0.5));
                        float d = length(l - c - dir * rad) - 0.085 * (1.0 - ex * 0.85);
                        if (d < r.x) { r = vec2(d, 49.0); gK = fi * 3.0 + fk * 0.13; }
                    }
                } else {
                    r.x = min(r.x, bd - 0.2);                             // keep the ray march step bounded
                }
            }
        }
    } else if (uAnim == 33) {                           // Valentine: a heart chocolate gets bitten and vanishes
        float pop = easeOutBack(seg(t, 0.0, 0.22));
        float out_ = seg(t, 0.82, 1.0);
        float s = pop * (1.0 - out_ * out_);
        if (s < 0.01) return r;
        vec3 l = (q - vec3(0.0, -out_ * 1.2, 0.0)) / s;
        l.xz *= rot((1.0 - easeOut(seg(t, 0.0, 0.4))) * 9.42 + 0.25 * sin(uTime * 1.3));
        float squash = 1.0 + 0.12 * sin(seg(t, 0.44, 0.6) * 18.0) * (1.0 - seg(t, 0.44, 0.6));
        l.y *= squash;
        float d2 = sdHeart(l.xy / 1.25 + vec2(0.0, 0.55)) * 1.25;
        float d = extrude(d2, l.z, 0.16) - 0.04;
        float bite = easeOut(seg(t, 0.43, 0.47));
        float inside = 0.0;
        if (bite > 0.0) {
            float b = 1e3;
            for (int k = 0; k < 3; k++) {
                float fk = float(k) - 1.0;
                b = min(b, length(l - vec3(0.72 + 0.1 * fk, 0.42 - 0.2 * fk, 0.0)) - 0.24 * bite);
            }
            inside = step(-0.02, -b);
            d = max(d, -b);
        }
        r = vec2(d * s * 0.85, 50.0); gL = l; gK = step(-0.012, -abs(d)) * inside;
        for (int k = 0; k < 6; k++) {                     // crumbs fall from the bite
            float fk = float(k);
            float tau = (t - 0.45 - fk * 0.01) * 4.4;
            if (tau <= 0.0 || tau > 1.6) continue;
            vec3 v0 = vec3(0.6 + h1(fk, 2.0) * 0.9, 0.8 + h1(fk, 3.0) * 0.8, (h1(fk, 4.0) - 0.5) * 1.2);
            vec3 c = vec3(0.75, 0.45, 0.0) + v0 * tau - vec3(0.0, 2.6 * tau * tau, 0.0);
            vec3 cl = l - c;
            cl.xy *= rot(tau * 6.0 + fk);
            float cd = sdBox(cl, vec3(0.05 + 0.02 * h1(fk, 9.0)));
            if (cd * s < r.x) { r = vec2(cd * s, 50.0); gL = cl; gK = 1.0; }
        }
    } else if (uAnim == 34) {                           // April fools: TNT blows the little blocky guy away
        float pop = easeOutBack(seg(t, 0.0, 0.12)) * (1.0 - seg(t, 0.93, 1.0));
        if (pop < 0.01) return r;
        vec3 tl = (q - vec3(-0.9, -0.35, 0.0));
        float boom = step(0.5, t);
        if (boom < 0.5) {
            float swell = 1.0 + 0.12 * seg(t, 0.3, 0.5) * (0.5 + 0.5 * sin(t * t * 260.0));
            vec3 b = tl / (pop * swell);
            b.xz *= rot(0.55);
            b.yz *= rot(0.18);
            float d = (sdBox(b, vec3(0.42)) - 0.02) * pop * swell;
            float flash = step(0.2, t) * step(0.0, sin(t * t * 300.0));
            r = vec2(d, 52.0); gL = b; gK = flash;
            vec3 fu = tl - vec3(0.0, 0.45 * pop, 0.0);
            float fuse = sdCapsule(fu, vec3(0.0), vec3(0.04, 0.16, 0.0), 0.025);
            if (fuse < r.x) { r = vec2(fuse, 44.0); gL = fu; }
            float spark = length(fu - vec3(0.04, 0.2, 0.0)) - 0.05 * (0.8 + 0.4 * sin(uTime * 40.0));
            if (spark < r.x) r = vec2(spark, 53.0);
        }
        // the little blocky guy (an original mascot): stands, then is launched up and away, tumbling
        // ...then drops back from the sky onto its spot and bounces (it is fine)
        float fly = (t < 0.76) ? max(0.0, (t - 0.5) * 4.6) : 0.0;
        vec3 home = vec3(0.9, -0.35, 0.0);
        vec3 gp = home + vec3(0.6, 4.4, 2.0) * fly - vec3(0.0, 1.6 * fly * fly, 0.0);
        if (t >= 0.76) gp = home + vec3(0.0, bounceH((t - 0.76) * 4.6, 3.2), 0.0);
        vec3 g = (q - gp) / pop;
        g.xy *= rot(-fly * 9.0);
        g.xz *= rot(-0.5 + fly * 4.0 + (t >= 0.76 ? sin(uTime * 3.0) * 0.3 : 0.0));
        if (length(g) < 1.4) {
            float head = sdBox(g - vec3(0.0, 0.42, 0.0), vec3(0.2)) - 0.03;
            float visor = sdBox(g - vec3(0.0, 0.44, -0.2), vec3(0.15, 0.06, 0.03));
            float body = sdBox(g - vec3(0.0, 0.02, 0.0), vec3(0.17, 0.2, 0.11)) - 0.02;
            float wave = (t < 0.5) ? sin(uTime * 10.0) * 0.4 : 1.2;
            vec3 al = g - vec3(0.28, 0.16, 0.0); al.xy *= rot(-wave);
            vec3 ar = g - vec3(-0.28, 0.16, 0.0); ar.xy *= rot(fly > 0.0 ? 1.2 : 0.1);
            float arms = min(sdBox(al - vec3(0.0, -0.14, 0.0), vec3(0.07, 0.17, 0.07)),
                             sdBox(ar - vec3(0.0, -0.14, 0.0), vec3(0.07, 0.17, 0.07)));
            float legs = min(sdBox(g - vec3(0.09, -0.36, 0.0), vec3(0.075, 0.17, 0.08)),
                             sdBox(g - vec3(-0.09, -0.36, 0.0), vec3(0.075, 0.17, 0.08)));
            float best = head; float part = 0.0;
            if (visor < best) { best = visor; part = 1.0; }
            if (body < best) { best = body; part = 2.0; }
            if (min(arms, legs) < best) { best = min(arms, legs); part = 3.0; }
            if (best * pop < r.x) { r = vec2(best * pop, 54.0); gK = part; gL = g; }
        } else {
            r.x = min(r.x, (length(g) - 1.0) * pop);      // keep the ray march step bounded when nothing else is near
        }
    } else if (uAnim == 16) {                           // BDS: a bedrock block slams down, a shockwave rolls out
        float s = 1.0 - seg(t, 0.9, 1.0);
        if (s < 0.01) return r;
        float y = bounceH(t * 2.7, 3.6) - 0.55;
        vec3 l = q - vec3(0.0, y, 0.0);
        l.xz *= rot(0.6 + (1.0 - seg(t, 0.0, 0.25)) * 2.2);
        l.yz *= rot(0.22);
        l /= s;
        r = vec2((sdBox(l, vec3(0.5)) - 0.02) * s, 60.0); gL = l;
        float w = seg(t, 0.2, 0.62);
        if (w > 0.0 && w < 1.0) {
            vec3 rl = q - vec3(0.0, -1.05, 0.0);
            float ring = length(vec2(length(rl.xz) - w * 2.3, rl.y)) - 0.06 * (1.0 - w);
            if (ring < r.x) { r = vec2(ring, 61.0); gK = w; }
        }
    } else if (uAnim == 17) {                           // LeviLamina: mod cubes spiral in and plug into the server
        float sh = easeOutBack(seg(t, 0.0, 0.2)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        vec3 l = q / sh;
        vec3 b = l;
        b.xz *= rot(t * 2.0 + 0.5);
        b.yz *= rot(0.25);
        r = vec2((sdBox(b, vec3(0.42)) - 0.02) * sh, 62.0); gL = b; gK = seg(t, 0.6, 0.78);
        for (int i = 0; i < 3; i++) {
            float fi = float(i);
            float k = easeOut(seg(t, 0.08 + fi * 0.1, 0.5 + fi * 0.06));
            float a = fi * 2.094 + (1.0 - k) * 6.0;
            float rr = mix(2.0, 0.66, k);
            vec3 m = l - vec3(cos(a) * rr, (1.0 - k) * (fi - 1.0) * 0.9, sin(a) * rr);
            m.xz *= rot(a * 1.3);
            m.xy *= rot((1.0 - k) * 3.0);
            float dm = (sdBox(m, vec3(0.15)) - 0.02) * sh;
            if (dm < r.x) { r = vec2(dm, 63.0); gL = m; gK = k; }
        }
    } else if (uAnim == 18) {                           // Endstone: an end stone block rises inside spinning crystal frames
        float sh = easeOutBack(seg(t, 0.0, 0.3)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        float y = mix(-2.4, 0.0, easeOut(seg(t, 0.0, 0.38))) + 0.1 * sin(uTime * 2.5);
        vec3 l = (q - vec3(0.0, y, 0.0)) / sh;
        vec3 b = l;
        b.xz *= rot(t * 2.5 + 0.4);
        b.yz *= rot(0.2);
        r = vec2((sdBox(b, vec3(0.36)) - 0.015) * sh, 64.0); gL = b;
        for (int i = 0; i < 2; i++) {
            float fi = float(i);
            vec3 f = l;
            f.xz *= rot(uTime * (1.6 - fi * 2.7) + t * 6.0);
            f.xy *= rot(0.785 + fi * 0.6);
            f.yz *= rot(0.615);
            float s2 = 0.64 + fi * 0.17;
            vec3 pp = abs(f) - s2;
            vec3 qq = abs(pp + 0.03) - 0.03;
            float fr = min(min(length(max(vec3(pp.x, qq.y, qq.z), 0.0)) + min(max(pp.x, max(qq.y, qq.z)), 0.0),
                               length(max(vec3(qq.x, pp.y, qq.z), 0.0)) + min(max(qq.x, max(pp.y, qq.z)), 0.0)),
                               length(max(vec3(qq.x, qq.y, pp.z), 0.0)) + min(max(qq.x, max(qq.y, pp.z)), 0.0));
            if (fr * sh < r.x) { r = vec2(fr * sh, 65.0); gL = f; }
        }
    } else if (uAnim == 19) {                           // PocketMine-MP: a pickaxe swings and strikes a stone block
        float sh = easeOutBack(seg(t, 0.0, 0.18)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        float hit = seg(t, 0.47, 0.5) * (1.0 - seg(t, 0.5, 0.66));
        float sq = 1.0 - 0.14 * hit;
        vec3 bl = (q - vec3(0.35, -0.6, 0.0)) / sh;
        bl.xz *= rot(0.55);
        bl.yz *= rot(0.15);
        bl.y /= sq;
        r = vec2((sdBox(bl, vec3(0.45)) - 0.02) * sh * sq, 66.0); gL = bl; gK = seg(t, 0.5, 0.85);
        float up = easeOut(seg(t, 0.1, 0.4));
        float down = seg(t, 0.4, 0.5);
        float ang = mix(-0.15, 1.45, up) - 1.6 * down * down + 0.35 * seg(t, 0.52, 0.85);
        vec3 p2 = (q - vec3(-1.15, 0.38, 0.0)) / sh;
        p2.xy *= rot(-ang);
        float handle = sdCapsule(p2, vec3(-0.2, 0.0, 0.0), vec3(1.3, 0.0, 0.0), 0.055);
        if (handle * sh < r.x) { r = vec2(handle * sh, 44.0); gL = p2; }
        vec3 hp = p2 - vec3(1.3, 0.0, 0.0);
        float head = min(sdCapsule(hp, vec3(-0.16, -0.48, 0.0), vec3(0.05, 0.0, 0.0), 0.075),
                         sdCapsule(hp, vec3(0.05, 0.0, 0.0), vec3(-0.16, 0.48, 0.0), 0.075));
        if (head * sh < r.x) { r = vec2(head * sh, 5.0); gL = hp; }
    } else if (uAnim == 20) {                           // PowerNukkitX: a power core charges up, energy rings pulse out
        float sh = easeOutBack(seg(t, 0.0, 0.2)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        vec3 l = q / sh;
        vec3 b = l;
        b.xz *= rot(uTime * 1.2 + t * 4.0);
        b.xy *= rot(0.62);
        b.yz *= rot(0.62);
        r = vec2((sdBox(b, vec3(0.38)) - 0.03) * sh, 67.0); gL = b; gK = seg(t, 0.05, 0.6);
        for (int i = 0; i < 3; i++) {
            float fi = float(i);
            if (t < 0.15 + fi * 0.12) continue;
            float w = fract(t * 2.2 - fi * 0.33);
            vec3 rl = l;
            rl.yz *= rot(1.2 + fi * 0.55);
            rl.xy *= rot(fi * 0.9);
            float ring = (length(vec2(length(rl.xz) - (0.62 + w * 1.5), rl.y)) - 0.04 * (1.0 - w)) * sh;
            if (ring < r.x) { r = vec2(ring, 68.0); gK = w; }
        }
    } else if (uAnim == 21) {                           // Nukkit-MOT: phones of many versions fan out from one server
        float sh = easeOutBack(seg(t, 0.0, 0.2)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        vec3 l = (q - vec3(0.0, -0.75, 0.0)) / sh;
        vec3 b = l;
        b.xz *= rot(0.6 + t * 1.5);
        b.yz *= rot(0.18);
        r = vec2((sdBox(b, vec3(0.36)) - 0.02) * sh, 69.0); gL = b;
        for (int i = 0; i < 5; i++) {
            float fi = float(i);
            float k = easeOutBack(seg(t, 0.12 + fi * 0.06, 0.5 + fi * 0.06));
            vec3 pl = l;
            pl.xy *= rot((fi - 2.0) * 0.5 * k);
            pl -= vec3(0.0, 0.25 + 1.3 * k, 0.04 * fi);
            pl.yz *= rot(-0.25);
            float ph = (sdBox(pl, vec3(0.19, 0.35, 0.025)) - 0.03) * sh;
            if (ph < r.x) { r = vec2(ph, 70.0); gL = pl; gK = fi; }
        }
    } else if (uAnim == 22) {                           // Dragonfly: a dragonfly darts in and hovers
        float sh = smoothstep(0.0, 0.06, t) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        float k = easeOut(seg(t, 0.0, 0.45));
        vec3 c = mix(vec3(-3.4, 1.7, 1.0), vec3(0.0, 0.1, 0.0), k)
               + vec3(sin(uTime * 2.1) * 0.15, sin(uTime * 3.3) * 0.12, 0.0) * k;
        sh *= 1.4;                                      // drawn 1.4 times bigger
        vec3 l = (q - c) / sh;
        if (length(l) > 1.6) return vec2((length(l) - 1.4) * sh, 0.0);
        l.xz *= rot(mix(0.5, -0.35 + 0.3 * sin(t * 9.0), k));
        l.xy *= rot(-0.12);
        float body = sdCapsule(l, vec3(-1.05, 0.0, 0.0), vec3(0.25, 0.0, 0.0), 0.055);
        float thorax = sdEllipsoid(l - vec3(0.33, 0.0, 0.0), vec3(0.17, 0.11, 0.11));
        float head = length(l - vec3(0.52, 0.02, 0.0)) - 0.1;
        r = vec2(min(min(body, thorax), head) * sh, 71.0); gL = l;
        float flap = sin(uTime * 38.0) * 0.45;
        for (int i = 0; i < 4; i++) {
            float side = (i < 2) ? 1.0 : -1.0;
            float fore = (i == 0 || i == 2) ? 1.0 : 0.0;
            vec3 w = l - vec3(0.36 - 0.18 * (1.0 - fore), 0.08, 0.0);
            w.z *= side;
            w.yz *= rot(flap * (fore > 0.5 ? 1.0 : -0.8));
            w.xz *= rot(fore > 0.5 ? 0.12 : -0.15);
            float wd = sdEllipsoid(w - vec3(0.0, 0.0, 0.55), vec3(0.16, 0.014, 0.5)) * sh;
            if (wd < r.x) { r = vec2(wd, 72.0); gL = w; }
        }
    } else if (uAnim == 23) {                           // Pufferfish: swims in, puffs up into a spiky ball, deflates
        float sh = smoothstep(0.0, 0.08, t) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        float k = easeOut(seg(t, 0.0, 0.35));
        vec3 c = mix(vec3(-3.2, 0.5, 0.6), vec3(0.0), k) + vec3(0.0, sin(uTime * 2.0) * 0.08, 0.0);
        vec3 l = (q - c) / sh;
        if (length(l) > 2.0) return vec2((length(l) - 1.8) * sh, 0.0);
        float puff = easeOutBack(seg(t, 0.36, 0.48)) * (1.0 - easeOut(seg(t, 0.72, 0.86)));
        l.xz *= rot(mix(0.7, -0.45, k) + puff * 0.4);
        vec3 rad = mix(vec3(0.58, 0.38, 0.4), vec3(0.78), puff);
        float body = sdEllipsoid(l, rad);
        vec3 n = normalize(l + vec3(1e-4));
        float th = atan(n.z, n.x), ph = acos(clamp(n.y, -1.0, 1.0));
        float sp = pow(abs(sin(th * 5.0) * sin(ph * 6.0)), 8.0) * smoothstep(0.2, 0.6, sin(ph));
        body = (body - puff * 0.3 * sp) * 0.6;
        r = vec2(body * sh, 73.0); gL = l; gK = puff;
        float fs = 1.0 - puff * 0.6;                    // fins fold in while puffed
        vec3 tl = l - vec3(-rad.x - 0.12 * fs, 0.0, 0.0);
        tl.xy *= rot(sin(uTime * 9.0) * 0.25);
        float tail = sdBox(tl, vec3(0.13 * fs, 0.22 * fs, 0.02)) - 0.02;
        vec3 fl = l - vec3(0.1, -0.05, 0.0);
        fl.z = abs(fl.z) - rad.z;
        fl.xz *= rot(0.5 + sin(uTime * 12.0) * 0.3);
        float fins = sdBox(fl, vec3(0.1 * fs, 0.08 * fs, 0.015)) - 0.01;
        float fd = min(tail, fins);
        if (fd * sh < r.x) { r = vec2(fd * sh, 75.0); gL = l; }
        vec3 el = l - vec3(rad.x * 0.62, rad.y * 0.35, 0.0);
        el.z = abs(el.z) - rad.z * 0.62;
        float eye = length(el) - 0.075;
        if (eye * sh < r.x) { r = vec2(eye * sh, 74.0); gL = el; }
    } else if (uAnim == 40) {                           // Gale: gusts of wind sweep past and spin a pinwheel
        float sh = easeOutBack(seg(t, 0.0, 0.2)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        vec3 l = q / sh;
        float spin = t * 3.0 + 18.0 * seg(t, 0.25, 0.9) * seg(t, 0.25, 0.9);
        float stick = sdCapsule(l, vec3(0.0, -1.5, -0.05), vec3(0.0, 0.0, -0.05), 0.045);
        r = vec2(stick * sh, 44.0); gL = l;
        vec3 w = l;
        w.xy *= rot(spin);
        for (int i = 0; i < 4; i++) {
            float fi = float(i);
            vec3 b = w;
            b.xy *= rot(fi * 1.5708);
            b -= vec3(0.32, 0.18, 0.0);
            b.xz *= rot(0.35);
            float d = (sdBox(b, vec3(0.32, 0.17, 0.012)) - 0.01) * sh;
            if (d < r.x) { r = vec2(d, 81.0); gL = b; gK = fi; }
        }
        float hub = (length(l - vec3(0.0, 0.0, 0.04)) - 0.08) * sh;
        if (hub < r.x) { r = vec2(hub, 5.0); gL = l; }
        for (int i = 0; i < 4; i++) {
            float fi = float(i);
            float k = seg(t, 0.12 + fi * 0.09, 0.55 + fi * 0.09);
            if (k <= 0.0 || k >= 1.0) continue;
            float x = mix(-3.8, 3.8, k);
            vec3 c = vec3(x, -0.9 + fi * 0.62 + sin(k * 7.0 + fi) * 0.2, 0.35 - fi * 0.25);
            vec3 a = c - vec3(1.1, sin(k * 7.0 + fi - 0.6) * 0.2, 0.0);
            float d = sdCapsule(q, a, c, 0.035 * sin(k * 3.1416));
            if (d < r.x) { r = vec2(d, 80.0); gK = k; }
        }
    } else if (uAnim == 41) {                           // Leaves: a leaves block drops, leaves flutter off it
        float s = 1.0 - seg(t, 0.9, 1.0);
        if (s < 0.01) return r;
        float y = bounceH(t * 2.6, 3.4) - 0.45;
        vec3 l = q - vec3(0.0, y, 0.0);
        l.xz *= rot(0.65 + (1.0 - seg(t, 0.0, 0.3)) * 2.0);
        l.yz *= rot(0.2);
        l /= s;
        r = vec2((sdBox(l, vec3(0.5)) - 0.02) * s, 82.0); gL = l;
        for (int i = 0; i < 6; i++) {
            float fi = float(i);
            float k = seg(t, 0.22 + fi * 0.02, 0.85);
            if (k <= 0.0) continue;
            float a = fi * 1.047 + k * 2.0;
            vec3 c = vec3(cos(a) * (0.6 + k * 1.6), -0.2 + k * 1.2 - k * k * 2.2 + sin(k * 10.0 + fi) * 0.1,
                          sin(a) * (0.6 + k * 1.2));
            vec3 f = q - c;
            f.xz *= rot(a + k * 6.0);
            f.xy *= rot(sin(k * 12.0 + fi) * 0.7);
            float d = sdEllipsoid(f, vec3(0.2, 0.02, 0.11)) * s;
            if (d < r.x) { r = vec2(d, 4.0); gL = f; }
        }
    } else if (uAnim == 42) {                           // Luminol: a lantern swings down and lights up
        float sh = smoothstep(0.0, 0.1, t) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        float drop = easeOut(seg(t, 0.0, 0.35));
        float sw = sin(t * 14.0) * 0.5 * (1.0 - seg(t, 0.1, 0.8));
        vec3 piv = vec3(0.0, mix(4.2, 1.6, drop), 0.0);
        vec3 l = q - piv;
        l.xy *= rot(sw);
        l += vec3(0.0, 1.55, 0.0);
        l.xz *= rot(t * 2.0 + 0.5);
        l /= sh;
        float chain = sdCapsule(l, vec3(0.0, 0.55, 0.0), vec3(0.0, 1.55, 0.0), 0.025);
        float cap = sdBox(l - vec3(0.0, 0.47, 0.0), vec3(0.3, 0.07, 0.3)) - 0.02;
        float base = sdBox(l + vec3(0.0, 0.45, 0.0), vec3(0.32, 0.06, 0.32)) - 0.02;
        vec3 a = abs(l);
        float bars = min(length(a.xz - vec2(0.28)) - 0.035, 1e3);
        bars = max(bars, a.y - 0.45);
        float frame = min(min(chain, cap), min(base, bars));
        r = vec2(frame * sh, 83.0); gL = l;
        float core = (sdBox(l, vec3(0.22, 0.36, 0.22)) - 0.03) * sh;
        if (core < r.x) { r = vec2(core, 84.0); gL = l; gK = seg(t, 0.3, 0.5); }
    } else if (uAnim == 43) {                           // Canvas: a canvas turns around and gets painted
        float sh = easeOutBack(seg(t, 0.0, 0.22)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        vec3 l = q / sh;
        l.xz *= rot(mix(3.1, 0.35, easeOut(seg(t, 0.0, 0.3))));
        l.yz *= rot(-0.12);
        float board = sdBox(l, vec3(1.15, 0.8, 0.03)) - 0.01;
        float frame = max(sdBox(l, vec3(1.2, 0.85, 0.05)), -sdBox(l, vec3(1.12, 0.77, 0.2))) - 0.005;
        float legs = min(sdCapsule(l, vec3(-0.6, -0.85, 0.08), vec3(-0.85, -1.7, 0.25), 0.035),
                         sdCapsule(l, vec3(0.6, -0.85, 0.08), vec3(0.85, -1.7, 0.25), 0.035));
        float p = seg(t, 0.3, 0.82);
        r = vec2(board * sh, 85.0); gL = l; gK = p;
        if (min(frame, legs) * sh < r.x) { r = vec2(min(frame, legs) * sh, 44.0); gL = l; }
        float bx = mix(-1.0, 1.0, fract(p * 3.0)), by = 0.55 - floor(min(p * 3.0, 2.999)) * 0.5;
        vec3 tip = vec3(bx, by, -0.08);
        float brush = sdCapsule(l, tip + vec3(0.25, 0.3, -0.35), tip + vec3(0.04, 0.04, -0.06), 0.035);
        float bristle = sdCapsule(l, tip + vec3(0.04, 0.04, -0.06), tip, 0.03);
        float bs = step(0.001, p) * step(p, 0.999);
        if (bs > 0.5) {
            if (brush * sh < r.x) { r = vec2(brush * sh, 44.0); gL = l; }
            if (bristle * sh < r.x) { r = vec2(bristle * sh, 86.0); gL = l; gK = p; }
        }
    } else if (uAnim == 44) {                           // Tessera: mosaic tiles fly in and set into a panel
        float sh = 1.0 - seg(t, 0.9, 1.0);
        if (sh < 0.01) return r;
        vec3 l = q;
        l.xz *= rot(0.45 + 0.3 * sin(t * 2.0));
        l.yz *= rot(-0.15);
        for (int i = 0; i < 9; i++) {
            float fi = float(i);
            float gx = mod(fi, 3.0) - 1.0, gy = floor(fi / 3.0) - 1.0;
            float k = easeOutBack(seg(t, 0.04 + h1(fi, 2.0) * 0.3, 0.42 + h1(fi, 2.0) * 0.3));
            vec3 from = vec3((h1(fi, 5.0) - 0.5) * 7.0, (h1(fi, 7.0) - 0.5) * 5.0, -2.5 - h1(fi, 9.0) * 2.0);
            vec3 c = mix(from, vec3(gx * 0.62, gy * 0.62, 0.0), k);
            vec3 b = l - c;
            b.xy *= rot((1.0 - k) * 6.0 * (h1(fi, 3.0) - 0.5));
            b.yz *= rot((1.0 - k) * 4.0);
            float d = (sdBox(b / sh, vec3(0.28, 0.28, 0.06)) - 0.02) * sh;
            if (d < r.x) { r = vec2(d, 87.0); gL = b; gK = fi; }
        }
    } else if (uAnim == 45) {                           // EtheriumMC: an ether crystal rises inside two rings
        float sh = easeOutBack(seg(t, 0.0, 0.25)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        float y = mix(-2.2, 0.0, easeOut(seg(t, 0.0, 0.35))) + 0.08 * sin(uTime * 2.4);
        vec3 l = (q - vec3(0.0, y, 0.0)) / sh;
        vec3 c = l;
        c.xz *= rot(t * 6.0);
        vec3 a = abs(c);
        float oct = (a.x + a.y * 0.62 + a.z - 0.62) * 0.55;
        r = vec2(oct * sh, 88.0); gL = c;
        for (int i = 0; i < 2; i++) {
            float fi = float(i);
            vec3 g = l;
            g.xy *= rot(0.5 + fi * 1.2 + t * (2.0 + fi));
            g.yz *= rot(0.9 - fi * 0.5);
            float k = easeOutBack(seg(t, 0.15 + fi * 0.1, 0.5 + fi * 0.1));
            float ring = length(vec2(length(g.xz) - 1.0 * k, g.y)) - 0.035;
            if (k > 0.01 && ring * sh < r.x) { r = vec2(ring * sh, 89.0); gL = g; }
        }
    } else if (uAnim == 46) {                           // Kindling: sticks stack up and catch fire
        float sh = 1.0 - seg(t, 0.9, 1.0);
        if (sh < 0.01) return r;
        vec3 l = (q - vec3(0.0, -0.6, 0.0)) / sh;
        l.xz *= rot(0.5 + t * 0.6);
        for (int i = 0; i < 4; i++) {
            float fi = float(i);
            float k = easeOut(seg(t, fi * 0.08, 0.25 + fi * 0.08));
            float a = fi * 1.5708 + 0.4;
            vec3 top = vec3(0.0, 0.75, 0.0);
            vec3 foot = vec3(cos(a) * 0.75, -0.55, sin(a) * 0.75) + vec3(0.0, (1.0 - k) * 3.5, 0.0);
            float d = sdCapsule(l, foot, mix(foot, top, k), 0.08) * sh;
            if (k > 0.01 && d < r.x) { r = vec2(d, 44.0); gL = l * 3.0; }
        }
        float f = easeOutBack(seg(t, 0.38, 0.6)) * (1.0 - seg(t, 0.85, 0.95));
        if (f > 0.01) {
            vec3 fl = l - vec3(0.0, -0.1, 0.0);
            float wob = sin(uTime * 13.0 + fl.y * 6.0) * 0.06;
            fl.x += wob;
            float fy = fl.y / max(f, 0.05);
            float rad = 0.42 * f * (1.0 - smoothstep(-0.2, 1.4, fy)) * smoothstep(-0.65, -0.1, fy);
            float d = (length(vec2(length(fl.xz) - 0.0, 0.0)) - rad) * 0.6;
            d = max(d, abs(fl.y - 0.55 * f) - 0.95 * f);
            if (d * sh < r.x) { r = vec2(d * sh, 90.0); gL = fl; gK = clamp(fy, 0.0, 1.0); }
        }
    } else if (uAnim == 47 || uAnim == 48) {            // FoliaForAll: plugin cubes join a leaf / UniversalFolia: a globe with a leaf
        float sh = easeOutBack(seg(t, 0.0, 0.22)) * (1.0 - seg(t, 0.9, 1.0));
        if (sh < 0.01) return r;
        vec3 l = q / sh;
        if (uAnim == 48) {
            vec3 g = l;
            g.xz *= rot(t * 3.0);
            g.xy *= rot(0.4);
            r = vec2((length(g) - 0.75) * sh, 92.0); gL = g;
            float k = seg(t, 0.15, 0.85);
            float a = k * 9.0;
            vec3 lf = l - vec3(cos(a) * 1.25, sin(a * 0.5) * 0.4, sin(a) * 1.25);
            lf.xz *= rot(-a);
            lf.xy *= rot(0.5 * sin(a * 2.0));
            float d = sdEllipsoid(lf, vec3(0.3, 0.025, 0.15)) * sh;
            if (d < r.x) { r = vec2(d, 4.0); gL = lf; }
        } else {
            vec3 lf = l;
            lf.xz *= rot(t * 2.5);
            lf.xy *= rot(0.35);
            r = vec2(sdEllipsoid(lf, vec3(0.62, 0.035, 0.32)) * sh, 4.0); gL = lf;
            for (int i = 0; i < 4; i++) {
                float fi = float(i);
                float k = easeOut(seg(t, 0.1 + fi * 0.08, 0.5 + fi * 0.08));
                float a = fi * 1.5708 + (1.0 - k) * 5.0 + t * 2.5;
                float rr = mix(2.6, 0.95, k);
                vec3 c = l - vec3(cos(a) * rr, (1.0 - k) * (fi - 1.5) * 0.9 + sin(a) * 0.45, sin(a) * rr);
                c.xz *= rot(a);
                c.xy *= rot((1.0 - k) * 4.0);
                float d = (sdBox(c, vec3(0.22)) - 0.02) * sh;
                if (d < r.x) { r = vec2(d, 91.0); gL = c; gK = fi; }
            }
        }
    } else if (uAnim == 49 || uAnim == 50) {            // LiteLoaderBDS: a feather lands on bedrock / BDSX: a node hexagon docks on it
        float s = 1.0 - seg(t, 0.9, 1.0);
        if (s < 0.01) return r;
        float bp = easeOutBack(seg(t, 0.0, 0.2));
        vec3 b = (q - vec3(0.0, -0.75, 0.0));
        b.xz *= rot(0.6);
        b.yz *= rot(0.2);
        b /= max(bp * s, 0.01);
        r = vec2((sdBox(b, vec3(0.45)) - 0.02) * bp * s, 60.0); gL = b;
        float k = seg(t, 0.12, 0.7);
        if (uAnim == 49) {
            vec3 c = vec3(sin(k * 9.0) * 1.2 * (1.0 - k), mix(3.2, -0.12, easeOut(k)), cos(k * 7.0) * 0.4 * (1.0 - k));
            vec3 f = q - c;
            f.xy *= rot(-0.5 + sin(k * 9.0) * 0.6 * (1.0 - k));
            f.xz *= rot(0.35 * sin(k * 6.0));
            f /= s;
            float vane = sdEllipsoid(f - vec3(0.12, 0.0, 0.0), vec3(0.62, 0.17, 0.025));
            float spine = sdCapsule(f, vec3(-0.65, 0.0, 0.0), vec3(0.72, 0.0, 0.0), 0.022);
            r.x = min(r.x, 1e3);
            if (vane * s < r.x) { r = vec2(vane * s, 93.0); gL = f; }
            if (spine * s < r.x) { r = vec2(spine * s, 5.0); gL = f; }
        } else {
            float ke = easeOut(k);
            float a = (1.0 - ke) * 7.0;
            vec3 c = vec3(cos(a) * 2.0 * (1.0 - ke), mix(2.6, 0.12, ke) + 0.04 * sin(uTime * 3.0), sin(a) * 2.0 * (1.0 - ke));
            vec3 h = q - c;
            h.xz *= rot(t * 4.0);
            h.yz *= rot(1.5708 * ke);
            h /= s;
            vec3 ha = abs(h);
            float hex = max(max(ha.x * 0.866 + ha.z * 0.5, ha.z) - 0.34, ha.y - 0.1) - 0.02;
            if (hex * s < r.x) { r = vec2(hex * s, 94.0); gL = h; }
        }
    }
    return r;
}

vec2 mapAll(vec3 p) {
    vec2 g = vec2(mapGlass(p), 0.0);
    if (uAnim > 0) {
        vec2 a = mapAnim(p);
        if (a.x < g.x) g = a;
    }
    return g;
}
"""

SHADE = """
// box surface point -> 16x16 pixel coords on the face and face id (0 = side, 1 = top/bottom)
vec2 boxPixel(vec3 l, float hs, out float topFace) {
    vec3 a = abs(l);
    vec2 uv;
    topFace = 0.0;
    if (a.y >= a.x && a.y >= a.z) { uv = l.xz; topFace = 1.0; }
    else if (a.x >= a.z) uv = l.zy;
    else uv = l.xy;
    return floor(clamp((uv / (2.0 * hs) + 0.5), 0.0, 0.9999) * 16.0);
}

vec3 purpurTex(vec3 l, float idx) {
    float top;
    vec2 px = boxPixel(l, 0.3, top);
    float n = h1(px.x + px.y * 17.0, idx + top * 3.0);
    vec3 base = vec3(0.663, 0.490, 0.663), light = vec3(0.780, 0.608, 0.780), dark = vec3(0.494, 0.333, 0.494);
    vec3 c;
    if (idx > 1.5) {                                    // top: purpur pillar
        if (top > 0.5) {                                // top face: concentric squares
            vec2 d = abs(px - 7.5);
            float ring = max(d.x, d.y);
            c = (mod(floor(ring), 3.0) < 1.0) ? dark : ((mod(floor(ring), 3.0) < 2.0) ? base : light);
        } else {                                        // sides: vertical grooves
            float col = mod(px.x, 4.0);
            c = col < 0.5 ? dark : (col < 1.5 ? light : base);
            if (px.y < 0.5 || px.y > 14.5) c = dark;
        }
    } else {                                            // purpur block: 4x4 tiles, lit top-left / dark bottom-right
        vec2 t = mod(px, 4.0);
        c = base;
        if (t.x < 0.5 || t.y > 2.5) c = light;
        if (t.x > 2.5 || t.y < 0.5) c = dark;
    }
    return c * 1.1 * (0.92 + 0.16 * n);
}

vec3 weave(vec2 uv, vec3 warpCol, vec3 weftCol, float freq) {
    vec2 g = uv * freq;
    vec2 c = floor(g), f = fract(g);
    float over = step(mod(c.x + c.y, 4.0), 1.5);       // 2/2 twill (diagonal weave)
    float warp = sin(f.x * 3.14159), weft = sin(f.y * 3.14159);
    float th = mix(weft, warp, over);
    vec3 col = mix(weftCol * (0.9 + 0.2 * h1(c.y, 5.0)), warpCol * (0.9 + 0.2 * h1(c.x, 9.0)), over);
    float fiber = h1(floor(g.x * 6.0) + floor(g.y * 6.0) * 31.0, 2.0);
    float mott = 0.5 + 0.25 * sin(uv.x * 3.1 + uv.y * 1.7) + 0.25 * sin(uv.x * 7.3 - uv.y * 5.9);   // dye mottling
    float slub = 0.5 + 0.5 * sin(c.x * 0.37 + sin(c.y * 0.11) * 3.0);                         // uneven yarn thickness
    return col * (0.80 + 0.20 * th) * (0.95 + 0.07 * fiber) * (0.92 + 0.10 * mott) * (0.97 + 0.05 * slub);
}

vec3 clothEdge(vec3 col, vec2 uv, vec2 halfSize) {
    float d = min(halfSize.x - abs(uv.x), halfSize.y - abs(uv.y));
    col *= mix(0.80, 1.0, smoothstep(0.03, 0.06, d));           // folded, stitched hem
    float along = abs(uv.x) > abs(uv.y) * (halfSize.x / halfSize.y) ? uv.y : uv.x;
    float dash = step(0.4, fract(along * 11.0));
    col = mix(col, col * 0.45, smoothstep(0.013, 0.004, abs(d - 0.075)) * dash);   // stitch line
    return col;
}

// ---- 16x16 pixel textures for the event blocks (original designs) ----
ivec2 cubePix(vec3 l, float h, out int face) {     // face: 0 front (-z), 1 sides/back, 2 top, 3 bottom
    vec3 a = abs(l);
    vec2 uv;
    if (a.y >= a.x && a.y >= a.z) { face = l.y > 0.0 ? 2 : 3; uv = l.xz; }
    else if (a.z >= a.x) { face = l.z < 0.0 ? 0 : 1; uv = vec2(l.z < 0.0 ? l.x : -l.x, -l.y); }
    else { face = 1; uv = vec2(l.x > 0.0 ? l.z : -l.z, -l.y); }
    return ivec2(clamp(floor((uv / h * 0.5 + 0.5) * 16.0), 0.0, 15.0));
}
float pixNoise(ivec2 p, float s) { return h1(float(p.x) + s * 31.0, float(p.y) * 1.7 + s); }

vec3 pumpkinTex(vec3 l, out float emis) {
    int face;
    ivec2 p = cubePix(l, 0.85, face);
    float n = pixNoise(p, float(face));
    emis = 0.0;
    vec3 base = vec3(0.93, 0.47, 0.08), dark = vec3(0.66, 0.26, 0.04);
    vec3 c;
    if (face >= 2) {                                    // top / bottom: darker ring, stem spot
        float rr = length(vec2(p) - 7.5);
        c = mix(base, dark, step(rr, 3.0) * 0.6 + step(6.8, rr) * 0.35);
        if (face == 2 && rr < 1.6) c = vec3(0.32, 0.45, 0.12);
        if (face == 3) c *= 0.7;
    } else {                                            // sides: vertical ribs every 5 pixels
        c = (p.x % 5 == 0) ? dark : base;
        if (p.y == 0 || p.y == 15) c *= 0.82;
    }
    c *= 0.88 + 0.24 * n;
    if (face == 0) {                                    // carved face: triangle eyes, nose, toothy grin
        int x = p.x, y = p.y;
        int ex = (x < 8) ? x - 4 : x - 11;
        bool eye = y >= 3 && y <= 5 && abs(ex) <= (y - 3);
        bool nose = y == 8 && (x == 7 || x == 8);
        bool mouth = (y == 10 && x >= 2 && x <= 13 && x != 5 && x != 10)
                  || (y == 11 && x >= 3 && x <= 12)
                  || (y == 12 && x >= 5 && x <= 10 && x != 7 && x != 8);
        if (eye || nose || mouth) {
            emis = 1.3 * (0.8 + 0.2 * sin(uTime * 13.0) * sin(uTime * 7.3));
            c = mix(vec3(1.0, 0.6, 0.1), vec3(1.0, 0.88, 0.42), step(0.55, n));
        }
    }
    return c;
}

vec3 tntTex(vec3 l, float flash, out float emis) {
    int face;
    ivec2 p = cubePix(l, 0.42, face);
    float n = pixNoise(p, float(face) + 5.0);
    vec3 c;
    if (face >= 2) {                                    // top / bottom: round ends of the sticks
        ivec2 q = p % 4;
        c = (q.x == 0 || q.y == 0) ? vec3(0.42, 0.06, 0.05) : vec3(0.85, 0.15, 0.12);
        if (q.x == 2 && q.y == 2) c = vec3(0.95, 0.86, 0.7);
        if (face == 3) c *= 0.6;
    } else {                                            // sides: sticks, straps and a hazard band
        c = ((p.x / 4) % 2 == 0) ? vec3(0.86, 0.14, 0.11) : vec3(0.72, 0.09, 0.08);
        if (p.x % 4 == 3) c *= 0.75;
        if (p.y == 1 || p.y == 14) c = vec3(0.42, 0.29, 0.16);
        if (p.y == 5 || p.y == 10) c = vec3(0.12);
        if (p.y >= 6 && p.y <= 9) c = ((p.x + p.y) % 4 < 2) ? vec3(0.98, 0.8, 0.1) : vec3(0.07);
    }
    c *= 0.9 + 0.2 * n;
    emis = flash * 1.4;
    return mix(c, vec3(1.0), flash * 0.7);
}

vec3 eventMat(float m, vec3 l, out float metal, out float emis) {
    metal = 0.0; emis = 0.0; gCloth = 0.0;
    if (m < 40.5) return pumpkinTex(l, emis);           // pumpkin block (16x16 texture)
    if (m < 41.5) return mix(vec3(0.32, 0.46, 0.13), vec3(0.22, 0.33, 0.1), mod(floor(l.y * 9.4), 2.0));  // stem
    if (m < 42.5) { emis = 3.0; return vec3(1.0, 0.72, 0.28); }
    if (m < 43.5) {                                     // pine needles
        float n = h1(floor(l.x * 22.0) + floor(l.z * 22.0) * 7.0, floor(l.y * 22.0));
        return mix(vec3(0.04, 0.30, 0.12), vec3(0.12, 0.52, 0.22), n);
    }
    if (m < 44.5) return vec3(0.36, 0.22, 0.12);                          // wood (trunk, fuse)
    if (m < 45.5) {                                     // glossy ornaments
        metal = 0.75;
        vec3 pal[4] = vec3[4](vec3(0.95, 0.15, 0.15), vec3(1.0, 0.8, 0.2), vec3(0.25, 0.55, 1.0), vec3(0.85, 0.3, 0.9));
        return pal[int(mod(gK, 4.0))];
    }
    if (m < 46.5) { emis = 0.9; metal = 0.6; return vec3(1.0, 0.78, 0.2); }   // star
    if (m < 47.5) {                                     // firework box: red with gold bands
        float band = step(0.82, fract(l.y * 3.2 + 0.1)) + step(0.9, fract(l.x * 2.0 + l.z * 2.0)) * 0.6;
        return mix(vec3(0.78, 0.08, 0.10), vec3(0.98, 0.76, 0.22), clamp(band, 0.0, 1.0));
    }
    if (m < 48.5) { return mix(vec3(0.92), vec3(0.9, 0.2, 0.2), step(0.5, fract(l.y * 8.0))); }   // rocket
    if (m < 49.5) { emis = 0.7; return clamp(0.3 + 0.9 * cos(6.2831 * (gK * 0.37 + vec3(0.0, 0.33, 0.67))), 0.05, 1.0); }  // sparks
    if (m < 50.5) {                                     // chocolate (grid of squares; lighter where bitten)
        if (gK > 0.5) return vec3(0.42, 0.24, 0.12);
        vec2 g = abs(fract(l.xy * 2.4) - 0.5);
        float groove = smoothstep(0.44, 0.5, max(g.x, g.y)) * step(0.12, abs(l.z));
        metal = 0.15;
        return vec3(0.31, 0.16, 0.08) * (1.0 - groove * 0.5);
    }
    if (m < 52.5) return tntTex(l, gK, emis);           // TNT block (16x16 texture, gK = flash)
    if (m < 53.5) { emis = 4.0; return vec3(1.0, 0.8, 0.3); }             // fuse spark
    // little blocky guy: gK = part (0 head, 1 visor, 2 body, 3 limbs)
    if (gK < 0.5) return vec3(0.18, 0.78, 0.70);
    if (gK < 1.5) { emis = 0.9; return vec3(0.25, 0.9, 1.0); }
    if (gK < 2.5) return vec3(0.16, 0.22, 0.40);
    return vec3(0.12, 0.62, 0.56);
}

// ---- Bedrock server animations (materials 60..72, original 16x16 designs) ----
vec3 bedrockTex(vec3 l, float h) {
    int face;
    ivec2 p = cubePix(l, h, face);
    float n = pixNoise(p, 7.0 + float(face)), n2 = pixNoise(p / 3, 3.0);
    vec3 c = mix(vec3(0.07), vec3(0.46), n * n);
    return mix(c, vec3(0.24), 0.35 * n2) * (face == 3 ? 0.7 : 1.0);
}

vec3 pufferMat(float m, vec3 l, out float metal, out float emis) {
    metal = 0.0; emis = 0.0;
    if (m < 73.5) {                                     // body: yellow, spotted back, pale belly
        vec3 c = vec3(0.98, 0.78, 0.22);
        float spot = step(0.78, h1(floor(l.x * 9.0) + floor(l.z * 9.0) * 13.0, floor(l.y * 9.0)));
        c = mix(c, vec3(0.62, 0.45, 0.16), spot * step(0.0, l.y));
        c = mix(c, vec3(0.97, 0.93, 0.8), smoothstep(0.0, -0.2, l.y));
        return c;
    }
    if (m < 74.5) { metal = 0.9; return vec3(0.02); }  // eyes
    return vec3(1.0, 0.55, 0.2);                        // fins
}

vec3 bedrockMat(float m, vec3 l, out float metal, out float emis) {
    metal = 0.0; emis = 0.0; gCloth = 0.0;
    if (m < 60.5) return bedrockTex(l, 0.52);
    if (m < 61.5) { emis = 2.2 * (1.0 - gK); return vec3(0.55, 0.85, 1.0); }               // shockwave
    if (m < 62.5) {                                     // LeviLamina's block: lights up when the mods are in
        vec3 c = bedrockTex(l, 0.44);
        float vein = smoothstep(0.43, 0.48, abs(fract(l.x * 3.0 + l.y * 2.0 + l.z * 3.0) - 0.5));
        emis = gK * vein * 1.6;
        return mix(c, vec3(0.7, 0.45, 1.0), gK * vein);
    }
    if (m < 63.5) { emis = 0.3 + 0.35 * gK; return mix(vec3(0.95, 0.4, 0.9), vec3(0.6, 0.45, 1.0), step(0.0, l.y)); }
    if (m < 64.5) {                                     // end stone: pale with darker dots
        int face;
        ivec2 p = cubePix(l, 0.38, face);
        float n = pixNoise(p, 11.0 + float(face));
        vec3 c = vec3(0.86, 0.85, 0.62) * (0.9 + 0.15 * n);
        if (n > 0.86) c = vec3(0.68, 0.66, 0.45);
        return c;
    }
    if (m < 65.5) { metal = 0.8; emis = 0.5; return vec3(0.72, 0.5, 1.0); }               // crystal frame
    if (m < 66.5) {                                     // stone: cracks spread after the hit
        int face;
        ivec2 p = cubePix(l, 0.47, face);
        float n = pixNoise(p, 21.0 + float(face));
        vec3 c = vec3(0.5) * (0.85 + 0.25 * n);
        float crack = step(abs(float(p.x - p.y) + sin(float(p.y) * 0.9) * 1.5), 0.6) * step(abs(float(p.x) - 7.5), gK * 8.0);
        crack = max(crack, step(abs(float(p.x + p.y - 15)), 0.6) * step(abs(float(p.y) - 7.5), gK * 6.0));
        return mix(c, vec3(0.12), crack);
    }
    if (m < 67.5) {                                     // power core
        float pulse = 0.5 + 0.5 * sin(uTime * 6.0);
        emis = 0.4 + gK * (1.2 + pulse);
        vec2 g = abs(fract(l.xy * 3.0 + 0.5) - 0.5);
        return mix(vec3(0.35, 0.2, 0.1), vec3(1.0, 0.62, 0.15), max(gK, step(0.42, max(g.x, g.y))));
    }
    if (m < 68.5) { emis = 2.5 * (1.0 - gK); return vec3(1.0, 0.75, 0.25); }              // energy ring
    if (m < 69.5) return bedrockTex(l, 0.4);
    if (m < 70.5) {                                     // phone: dark body, coloured screen on the front
        bool screen = l.z < -0.02 && abs(l.x) < 0.16 && abs(l.y) < 0.29;
        if (!screen) { metal = 0.4; return vec3(0.1, 0.11, 0.13); }
        emis = 1.1;
        return clamp(0.35 + 0.65 * cos(6.2831 * (gK * 0.21 + vec3(0.55, 0.75, 0.95)) + l.y * 2.0), 0.0, 1.0);
    }
    if (m < 71.5) {                                     // dragonfly body: teal with segments
        metal = 0.7;
        return mix(vec3(0.08, 0.55, 0.6), vec3(0.04, 0.25, 0.3), step(0.6, fract(l.x * 7.0)));
    }
    if (m > 72.5) return pufferMat(m, l, metal, emis);
    emis = 0.35; metal = 0.5;                           // wings: pale, iridescent
    return mix(vec3(0.75, 0.9, 1.0), vec3(0.9, 0.75, 1.0), 0.5 + 0.5 * sin(l.z * 9.0 + l.x * 7.0));
}

vec3 forkMat(float m, vec3 l, out float metal, out float emis) {
    metal = 0.0; emis = 0.0;
    if (m < 80.5) { emis = 1.6 * sin(gK * 3.1416); return vec3(0.75, 0.92, 1.0); }          // Gale: wind streaks
    if (m < 81.5) {                                     // pinwheel blades
        vec3 c = gK < 0.5 ? vec3(0.38, 0.62, 1.0) : gK < 1.5 ? vec3(0.98, 0.98, 1.0) : gK < 2.5 ? vec3(0.4, 0.82, 0.98)
                 : vec3(0.85, 0.92, 1.0);
        return c;
    }
    if (m < 82.5) {                                     // leaves block: 16x16 leaf texture with dark gaps
        float top;
        vec2 px = boxPixel(l, 0.5, top);
        float n = h1(px.x + 3.0, px.y * 1.3 + 7.0);
        vec3 c = mix(vec3(0.18, 0.5, 0.16), vec3(0.32, 0.68, 0.22), n);
        return mix(c, vec3(0.05, 0.16, 0.05), step(0.82, h1(px.x * 1.7, px.y + 11.0)));
    }
    if (m < 83.5) { metal = 0.8; return vec3(0.2, 0.21, 0.24); }                                // lantern frame
    if (m < 84.5) { emis = 0.25 + 0.9 * gK; return mix(vec3(0.75, 0.55, 0.25), vec3(1.0, 0.72, 0.3), gK); }  // lantern light
    if (m < 85.5) {                                     // canvas: painted stripes appear behind the brush
        float row = floor(clamp((0.8 - l.y) / 0.533, 0.0, 2.999));
        float done = gK * 3.0 - row;
        float painted = step(l.x, mix(-1.15, 1.15, clamp(done, 0.0, 1.0))) * step(0.0, done);
        vec3 paint = 0.55 + 0.45 * cos(6.2831 * (row * 0.29 + l.x * 0.08 + vec3(0.0, 0.33, 0.67)));
        gCloth = 1.0;
        return mix(vec3(0.95, 0.93, 0.88), paint, painted * (0.85 + 0.15 * sin(l.x * 40.0 + l.y * 9.0)));
    }
    if (m < 86.5) return 0.55 + 0.45 * cos(6.2831 * (floor(gK * 3.0) * 0.29 + vec3(0.0, 0.33, 0.67)));  // brush tip
    if (m < 87.5) {                                     // mosaic tiles, grout lines
        vec3 c = 0.5 + 0.42 * cos(6.2831 * (gK * 0.137 + vec3(0.1, 0.42, 0.75)));
        metal = 0.25;
        return c * (1.0 - 0.3 * step(0.24, max(abs(l.x), abs(l.y))));
    }
    if (m < 88.5) { metal = 0.7; emis = 0.35; return mix(vec3(0.55, 0.45, 1.0), vec3(0.35, 0.85, 1.0), 0.5 + 0.5 * l.y); }
    if (m < 89.5) { emis = 1.6; return vec3(0.7, 0.55, 1.0); }                                   // ether rings
    if (m < 90.5) { emis = 1.9; return mix(vec3(1.0, 0.55, 0.12), vec3(1.0, 0.9, 0.45), 1.0 - gK); }  // flame
    if (m < 91.5) {                                     // plugin cubes
        vec3 c = 0.55 + 0.4 * cos(6.2831 * (gK * 0.25 + vec3(0.0, 0.33, 0.67)));
        return c * (1.0 - 0.25 * step(0.14, max(max(abs(l.x), abs(l.y)), abs(l.z)) - 0.01) * 0.0);
    }
    if (m < 92.5) {                                     // globe: oceans, land, a grid of lines
        vec3 n = normalize(l);
        float land = step(0.55, h1(floor(atan(n.z, n.x) * 3.0), floor(n.y * 4.0)));
        vec3 c = mix(vec3(0.15, 0.4, 0.85), vec3(0.3, 0.7, 0.32), land);
        float grid = smoothstep(0.03, 0.0, abs(fract(atan(n.z, n.x) * 1.9099) - 0.5) - 0.47)
                   + smoothstep(0.03, 0.0, abs(fract(n.y * 3.0) - 0.5) - 0.47);
        return mix(c, vec3(0.9), clamp(grid, 0.0, 1.0) * 0.5);
    }
    if (m < 93.5) {                                     // feather: white, violet tip, barbs
        gCloth = 1.0;
        vec3 c = mix(vec3(0.97, 0.96, 1.0), vec3(0.7, 0.55, 1.0), smoothstep(0.2, 0.7, l.x));
        return c * (0.9 + 0.1 * sin((l.x + abs(l.y) * 2.0) * 60.0));
    }
    metal = 0.3;                                        // node.js hexagon
    return mix(vec3(0.33, 0.62, 0.25), vec3(0.2, 0.42, 0.17), step(0.25, max(abs(l.x) * 0.866 + abs(l.z) * 0.5, abs(l.z))));
}

vec3 matCol(float m, vec3 l, out float metal, out float emis) {
    metal = 0.0; emis = 0.0; gCloth = 0.0;
    if (m < 1.5) {                                      // grass/dirt (pixel pattern)
        vec3 px = floor(l * 8.0); float h = h1(px.x + px.z * 7.0, px.y);
        float top = step(0.36 - h * 0.12, l.y);
        return mix(vec3(0.52, 0.36, 0.22) * (0.8 + 0.35 * h), vec3(0.33, 0.66, 0.22) * (0.85 + 0.3 * h), top);
    }
    if (m < 2.5) return vec3(0.97, 0.98, 1.0) * (0.9 + 0.1 * step(0.0, l.y));
    if (m < 3.5) return purpurTex(l, gK);
    if (m < 4.5) { float vein = smoothstep(0.02, 0.0, abs(l.z)) * 0.4; return vec3(0.22, 0.72, 0.38) * (1.0 + vein); }
    if (m < 5.5) { metal = 1.0; return vec3(0.86, 0.88, 0.92); }
    if (m < 6.5) { metal = 0.6; emis = 0.3; return vec3(0.35, 0.65, 1.0); }
    if (m < 7.5) { emis = 2.2;
        float n = 0.5 + 0.5 * sin(l.x * 6.0 + uTime * 2.0) * sin(l.y * 7.0 - uTime * 3.0) * sin(l.z * 5.0 + uTime);
        return mix(vec3(1.0, 0.22, 0.02), vec3(1.0, 0.8, 0.2), n); }
    if (m < 8.5) {                                      // Fabric: linen twill cloth
        gCloth = 1.0;
        vec3 warp = mix(vec3(0.87, 0.81, 0.68), uC1, 0.08), weft = vec3(0.72, 0.64, 0.50);
        return clothEdge(weave(l.xy, warp, weft, 24.0), l.xy, vec2(1.05, 0.68)); }
    if (m < 9.5) { metal = 0.55; return vec3(0.62, 0.64, 0.68); }
    if (m < 10.5) {                                     // beta-era grass block (old bright green + dirt)
        vec3 px = floor(l * 8.0); float h = h1(px.x + px.z * 5.0, px.y);
        float top = step(0.42 - h * 0.08, l.y);
        return mix(vec3(0.55, 0.40, 0.26) * (0.75 + 0.4 * h), vec3(0.42, 0.78, 0.25) * (0.8 + 0.35 * h), top); }
    if (m < 11.5) { metal = 0.7; return vec3(0.3, 0.31, 0.35); }
    if (m < 12.5) { emis = 2.0; return mix(uC1, uC2, 0.5 + 0.5 * sin(uTime * 4.0)); }
    if (m < 13.5) {
        vec3 a = (uAnim == 13) ? vec3(0.65, 0.4, 1.0) : vec3(1.0, 0.5, 0.15);
        vec3 b = (uAnim == 13) ? vec3(0.2, 0.95, 0.8) : vec3(0.2, 0.75, 1.0);
        emis = 0.4; return mix(a, b, smoothstep(-0.3, 0.3, gK)); }
    if (m < 14.5) { emis = 4.0; return vec3(1.0, 0.95, 0.65); }
    if (m < 15.5) {                                     // flag cloth
        gCloth = 1.0;
        float st = smoothstep(0.06, 0.03, abs(abs(l.x) + abs(l.y - 0.05) - 0.35));
        vec3 c = weave(l.xy, mix(uC1 * 0.85, vec3(0.97), st), mix(uC1 * 0.7, vec3(0.9), st), 20.0);
        return clothEdge(c, l.xy, vec2(0.55, 0.78)); }
    if (m < 16.5) {                                     // Fabric cloth band (cream + stitching)
        float stitch = smoothstep(0.012, 0.0, abs(abs(l.y) - 0.045)) * step(0.5, fract((l.x + l.z) * 14.0));
        gCloth = 1.0;
        return mix(weave(l.xz + l.y, vec3(0.87, 0.81, 0.68), vec3(0.74, 0.66, 0.52), 26.0), vec3(0.45, 0.38, 0.28), stitch); }
    if (m > 79.5) return forkMat(m, l, metal, emis);
    if (m > 59.5) return bedrockMat(m, l, metal, emis);
    if (m > 39.5) return eventMat(m, l, metal, emis);
    float id = m - 20.0;                                // quilt patch
    vec3 pal = 0.55 + 0.45 * cos(6.2831 * (id * 0.137 + vec3(0.0, 0.33, 0.67)));
    return pal * (1.0 - step(0.19, max(abs(l.x), abs(l.y))) * 0.25);
}

vec3 shadeAnim(vec3 p, vec3 n, vec3 rd, float m) {
    float metal, emis;
    vec3 base = matCol(m, gL, metal, emis);
    vec3 L = normalize(vec3(0.5, 0.8, -0.6));
    float dif = max(dot(n, L), 0.0);
    vec3 col = base * (dif * 0.9 + 0.22) + base * env(n) * 0.45;
    vec3 rr = reflect(rd, n);
    float fre = pow(1.0 - max(dot(-rd, n), 0.0), 4.0);
    if (gCloth > 0.5) {
        float wrap = max(dot(n, L) * 0.5 + 0.5, 0.0);                 // cloth: soft wrap lighting
        col = base * (wrap * 0.85 + 0.18) + base * env(n) * 0.35;
        col += base * fre * 0.45;                                    // subtle sheen at cloth edges
        col += base * abs(dot(n, rd)) * 0.05;
    } else {
        col = mix(col, env(rr) * mix(vec3(1.0), base, metal), clamp(metal * 0.8 + fre * 0.3, 0.0, 1.0));
        col += vec3(1.0) * pow(max(dot(n, normalize(L - rd)), 0.0), 48.0) * (0.3 + metal * 0.8) * (m > 2.5 && m < 3.5 ? 0.35 : 1.0);
    }
    col += base * emis;
    return col;
}

vec3 emissiveGlow(float m) {
    if (m > 6.5 && m < 7.5) return vec3(1.0, 0.35, 0.05);
    if (m > 11.5 && m < 12.5) return uC1;
    if (m > 13.5 && m < 14.5) return vec3(1.0, 0.9, 0.6);
    if (m > 41.5 && m < 42.5) return vec3(1.0, 0.55, 0.12);           // pumpkin candle
    if (m > 45.5 && m < 46.5) return vec3(1.0, 0.8, 0.3) * 0.25;      // star
    if (m > 48.5 && m < 49.5) return 0.18 * clamp(0.3 + 0.9 * cos(6.2831 * (gK * 0.37 + vec3(0.0, 0.33, 0.67))), 0.05, 1.0);
    if (m > 52.5 && m < 53.5) return vec3(1.0, 0.6, 0.2);             // fuse
    if (m > 60.5 && m < 61.5) return vec3(0.4, 0.75, 1.0) * (1.0 - gK);  // shockwave
    if (m > 62.5 && m < 63.5) return vec3(0.7, 0.35, 1.0) * 0.25;     // mod cubes
    if (m > 66.5 && m < 68.5) return vec3(1.0, 0.6, 0.15) * 0.6;      // power core, rings
    if (m > 83.5 && m < 84.5) return vec3(1.0, 0.75, 0.3) * 0.5 * gK;  // lantern
    if (m > 88.5 && m < 89.5) return vec3(0.6, 0.45, 1.0) * 0.3;      // ether rings
    if (m > 89.5 && m < 90.5) return vec3(1.0, 0.5, 0.1) * 0.7;       // flame
    return vec3(0.0);
}
"""
