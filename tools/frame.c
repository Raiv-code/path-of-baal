/* Draws the window frame: bronze statues and carved edges, as solid shapes lit from the top left.
   Used by build_frame.py: frame.exe <piece> <pixels per unit> writes raw RGBA to stdout, drawn FINE times larger and shrunk.
   One unit is one pixel at 100% display scaling. x goes right, y down, z towards you. */
#include <fcntl.h>
#include <io.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { SIDE = 36, HEAD = 30, FOOT = 8, EDGE = 14, TILE = 28 };     /* room for the statues around the edge; same numbers as in app/frame.py */
enum { BRONZE, GOLD, IRON, CLOTH };
typedef struct { double x, y, z; } V;
typedef struct { double d; int m; } Hit;

static V v(double x, double y, double z) { V r = {x, y, z}; return r; }
static V add(V a, V b) { return v(a.x + b.x, a.y + b.y, a.z + b.z); }
static V sub(V a, V b) { return v(a.x - b.x, a.y - b.y, a.z - b.z); }
static V mul(V a, double s) { return v(a.x * s, a.y * s, a.z * s); }
static double dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static double len(V a) { return sqrt(dot(a, a)); }
static V unit(V a) { return mul(a, 1 / (len(a) + 1e-9)); }
static double clamp(double x, double a, double b) { return x < a ? a : x > b ? b : x; }
static double smin(double a, double b, double k) { double h = clamp(.5 + .5 * (b - a) / k, 0, 1); return b + (a - b) * h - k * h * (1 - h); }
static double smax(double a, double b, double k) { return -smin(-a, -b, k); }

/* a limb from a to b that gets thicker or thinner */
static double limb(V p, V a, V b, double r1, double r2) {
    V ab = sub(b, a), ap = sub(p, a);
    double t = clamp(dot(ap, ab) / dot(ab, ab), 0, 1);
    return len(sub(ap, mul(ab, t))) - (r1 + (r2 - r1) * t);
}
/* an egg at c with radii r, turned by angle a in the picture */
static double egg(V p, V c, V r, double a) {
    V q = sub(p, c);
    double s = sin(a), o = cos(a), k0, k1;
    V t = v(q.x * o + q.y * s, -q.x * s + q.y * o, q.z), u, w;
    u = v(t.x / r.x, t.y / r.y, t.z / r.z); w = v(u.x / r.x, u.y / r.y, u.z / r.z);
    k0 = len(u); k1 = len(w);
    return k1 < 1e-9 ? -fmin(r.x, fmin(r.y, r.z)) : k0 * (k0 - 1) / k1;
}
static double box(V p, V c, V h, double r) {
    V q = sub(p, c);
    V d = v(fabs(q.x) - h.x + r, fabs(q.y) - h.y + r, fabs(q.z) - h.z + r);
    return len(v(fmax(d.x, 0), fmax(d.y, 0), fmax(d.z, 0))) + fmin(fmax(d.x, fmax(d.y, d.z)), 0) - r;
}
/* a flat band through points, like a ribbon */
static double band(V p, const V *k, int m, double wide, double thick, double ends) {
    double best = 1e9, out = 1e9;
    for (int i = 0; i + 1 < m; i++) out = fmin(out, limb(p, k[i], k[i + 1], 0, 0));
    if (out > 1) return out - .5;
    V q[40];
    int n = (m - 1) * 4 + 1;
    for (int i = 0; i < n; i++) {                                                          /* a smooth line through the points */
        int a = i / 4 < m - 1 ? i / 4 : m - 2;
        double t = i / 4. - a;
        V p0 = k[a ? a - 1 : 0], p1 = k[a], p2 = k[a + 1], p3 = k[a + 2 < m ? a + 2 : m - 1];
        q[i] = mul(add(add(mul(p1, 2), mul(sub(p2, p0), t)), add(mul(add(sub(mul(p0, 2), mul(p1, 5)), sub(mul(p2, 4), p3)), t * t),
                   mul(add(sub(mul(p1, 3), p0), sub(p3, mul(p2, 3))), t * t * t))), .5);
    }
    for (int i = 0; i + 1 < n; i++) {
        V ab = sub(q[i + 1], q[i]), ap = sub(p, q[i]);
        double t = clamp(dot(ap, ab) / dot(ab, ab), 0, 1), along = (i + t) / (n - 1);
        V d = sub(ap, mul(ab, t));
        double w = wide * (along < .15 ? ends + (1 - ends) * along / .15 : along > .7 ? 1 - (1 - ends) * (along - .7) / .3 : 1);
        double r = len(v(d.x / w, d.y / w, d.z / (w * thick)));
        best = fmin(best, (r - 1) * w * thick);
    }
    return best;
}
static double noise1(int i, int j, int k) { unsigned h = i * 374761393u + j * 668265263u + k * 2147483647u; h = (h ^ (h >> 13)) * 1274126177u; return ((h ^ (h >> 16)) & 0xffff) / 65535.; }
static double noise(V p) {
    int i = (int)floor(p.x), j = (int)floor(p.y), k = (int)floor(p.z);
    double u = p.x - i, w = p.y - j, t = p.z - k, r = 0;
    u = u * u * (3 - 2 * u); w = w * w * (3 - 2 * w); t = t * t * (3 - 2 * t);
    for (int a = 0; a < 8; a++) r += noise1(i + (a & 1), j + (a >> 1 & 1), k + (a >> 2)) * ((a & 1) ? u : 1 - u) * ((a >> 1 & 1) ? w : 1 - w) * ((a >> 2) ? t : 1 - t);
    return r;
}
static Hit near(Hit a, double d, int m) { if (d < a.d) { a.d = d; a.m = m; } return a; }

/* ------------------------------------------------------------ the man with one arm along the top edge. One head is one unit; y up from the hips */

static Hit man(V p) {
    Hit h = {1e9, BRONZE};
    double b, far = egg(p, v(.9, .3, 0), v(4.1, 4.8, 1.8), 0);
    if (far > .8) { h.d = far; return h; }
    /* trunk */
    b = egg(p, v(.04, 1.62, 0), v(.80, .92, .50), .06);
    b = smin(b, egg(p, v(0, .55, 0), v(.56, .62, .40), 0), .30);
    b = smin(b, egg(p, v(0, -.05, 0), v(.66, .48, .44), -.08), .22);
    b = smin(b, limb(p, v(-.72, 2.12, -.05), v(.84, 2.34, -.05), .28, .28), .22);
    b = smin(b, egg(p, v(-.34, 1.88, .36), v(.46, .33, .22), .12), .07);                   /* chest */
    b = smin(b, egg(p, v(.44, 1.96, .36), v(.46, .33, .22), -.05), .07);
    for (int i = 0; i < 3; i++) for (int s = -1; s < 2; s += 2)                              /* belly */
        b = smin(b, egg(p, v(.03 + s * .17, 1.34 - i * .34, .40 - i * .015), v(.17, .15, .07), 0), .09);
    for (int s = -1; s < 2; s += 2) {
        b = smin(b, egg(p, v(.03 + s * .60, 1.15, .16), v(.20, .62, .26), s * -.18), .10);    /* flanks */
        b = smax(b, -limb(p, v(.03 + s * .40, 1.48, .55), v(.03 + s * .22, .25, .52), .05, .05), .10);
    }
    /* neck and head, turned towards the window */
    b = smin(b, limb(p, v(.03, 2.35, 0), v(.10, 2.85, .08), .25, .21), .16);
    b = smin(b, limb(p, v(.10, 2.60, -.02), v(.62, 2.42, -.05), .14, .16), .14);
    b = smin(b, limb(p, v(.02, 2.60, -.02), v(-.52, 2.24, -.05), .14, .16), .14);
    b = smin(b, egg(p, v(.13, 3.24, .08), v(.33, .43, .39), -.12), .07);
    b = smin(b, egg(p, v(.20, 3.00, .22), v(.21, .24, .24), -.12), .07);                     /* jaw and beard */
    b = smin(b, limb(p, v(.25, 3.28, .44), v(.28, 3.12, .53), .035, .065), .05);             /* nose */
    b = smin(b, limb(p, v(.04, 3.33, .44), v(.42, 3.33, .40), .045, .04), .05);
    for (int s = -1; s < 2; s += 2) b = smax(b, -egg(p, v(.25 + s * .13, 3.24, .49 - .02 * s), v(.07, .035, .07), 0), .05);
    /* the arm along the edge */
    b = smin(b, egg(p, v(.98, 2.40, .02), v(.36, .31, .33), .2), .12);
    b = smin(b, limb(p, v(1.05, 2.42, .03), v(2.28, 2.66, .12), .235, .185), .10);
    b = smin(b, egg(p, v(1.60, 2.64, .12), v(.46, .17, .20), .2), .07);
    b = smin(b, limb(p, v(2.28, 2.66, .12), v(3.50, 2.50, .30), .20, .105), .07);
    b = smin(b, egg(p, v(2.66, 2.66, .18), v(.44, .19, .18), -.1), .07);
    b = smin(b, egg(p, v(3.76, 2.46, .32), v(.24, .13, .10), -.15), .06);
    for (int i = 0; i < 4; i++) b = smin(b, limb(p, v(3.90, 2.53 - i * .065, .36), v(4.28 - i * .03, 2.38 - i * .09, .44), .045, .035), .025);
    /* the arm on the hip */
    b = smin(b, egg(p, v(-.86, 2.10, .02), v(.33, .35, .33), .2), .12);
    b = smin(b, limb(p, v(-.90, 2.02, .0), v(-1.32, .98, -.10), .22, .175), .10);
    b = smin(b, egg(p, v(-1.10, 1.56, .08), v(.17, .42, .19), .36), .07);
    b = smin(b, limb(p, v(-1.32, .98, -.10), v(-.84, .10, .34), .185, .10), .06);
    b = smin(b, egg(p, v(-1.20, .76, .02), v(.165, .36, .17), -.45), .06);
    b = smin(b, egg(p, v(-.70, -.06, .42), v(.13, .20, .10), -.6), .06);
    /* legs: he stands on one and rests the other */
    b = smin(b, limb(p, v(-.38, -.25, .02), v(-.46, -1.92, .12), .37, .225), .14);
    b = smin(b, egg(p, v(-.50, -1.02, .20), v(.24, .74, .24), -.03), .09);
    b = smin(b, egg(p, v(-.46, -1.98, .24), v(.17, .20, .14), 0), .06);
    b = smin(b, limb(p, v(-.46, -1.98, .10), v(-.48, -3.68, -.05), .205, .105), .07);
    b = smin(b, egg(p, v(-.52, -2.60, -.02), v(.21, .48, .22), 0), .08);
    b = smin(b, limb(p, v(-.48, -3.72, .0), v(-.62, -3.90, .48), .125, .10), .06);
    b = smin(b, limb(p, v(.40, -.25, .05), v(.74, -1.82, .52), .36, .22), .14);
    b = smin(b, egg(p, v(.56, -.96, .44), v(.24, .70, .23), .2), .09);
    b = smin(b, egg(p, v(.75, -1.86, .64), v(.17, .20, .14), 0), .06);
    b = smin(b, limb(p, v(.74, -1.88, .48), v(.66, -3.46, -.02), .20, .10), .07);
    b = smin(b, egg(p, v(.74, -2.46, .24), v(.20, .46, .21), -.05), .08);
    b = smin(b, limb(p, v(.66, -3.50, .02), v(.84, -3.84, .42), .12, .09), .06);
    h = near(h, b, BRONZE);
    /* gilded hair and wreath */
    double g = egg(p, v(.08, 3.46, -.02), v(.37, .30, .42), -.12) + .03 * sin(p.x * 26 + 3 * sin(p.y * 9)) ;
    for (int i = 0; i < 9; i++) {
        double a = -.35 + i * .48;
        g = smin(g, egg(p, v(.11 - .40 * cos(a), 3.36 + .36 * sin(a) + .02 * (i & 1), .22 * fabs(sin(a)) + .12), v(.15, .07, .07), .9 - a), .03);
    }
    h = near(h, g, GOLD);
    /* sash over the chest, cloth round the hips and its falling end */
    {
        V sash[] = {{-.86, 2.30, .18}, {-.56, 2.00, .52}, {-.16, 1.48, .58}, {.22, .88, .52}, {.50, .36, .42}};
        V belt[] = {{-.72, .18, .12}, {-.40, .02, .46}, {.06, -.06, .56}, {.46, .08, .46}, {.72, .26, .12}};
        V tail[] = {{.58, .16, .44}, {.84, -.34, .50}, {1.04, -.96, .46}, {.94, -1.62, .60}, {1.16, -2.20, .42}, {.98, -2.84, .36}, {1.12, -3.30, .30}};
        V curl[] = {{-.96, -3.10, .46}, {-.80, -2.84, .54}, {-.58, -3.02, .58}, {-.52, -3.42, .62}, {-.10, -3.72, .66}, {.40, -3.90, .66}, {.80, -3.98, .56}, {1.06, -3.74, .46}, {1.10, -3.42, .40}};
        V over[] = {{.44, 2.62, .10}, {1.00, 2.76, .14}, {1.60, 2.90, .10}, {2.30, 2.90, .12}, {2.90, 2.74, .2}, {3.40, 2.60, .3}};
        double c;
        h = near(h, band(p, sash, 5, .10, .55, .7), GOLD);
        c = egg(p, v(0, -.30, .03), v(.74, .50, .52), -.06) + .035 * sin(p.x * 17 + p.y * 9);
        c = smin(c, egg(p, v(.10, -.72, .36), v(.30, .50, .20), .1) + .03 * sin(p.x * 22 + p.y * 4), .10);
        h = near(h, c, CLOTH);
        h = near(h, band(p, belt, 5, .13, .5, .8), GOLD);
        h = near(h, egg(p, v(.50, .10, .50), v(.15, .13, .10), .4), GOLD);
        h = near(h, band(p, tail, 7, .17, .45, .5), GOLD);
        h = near(h, band(p, curl, 9, .13, .6, .3), GOLD);
        h = near(h, band(p, over, 6, .10, .6, .3), GOLD);
    }
    return h;
}

/* ------------------------------------------------------------ the robed woman with a spear */

static Hit woman(V p) {
    Hit h = {1e9, BRONZE};
    double b, c, far = egg(p, v(0, -.4, 0), v(2.2, 5.2, 1.8), 0);
    if (far > .8) { h.d = far; return h; }
    double turn = atan2(p.x - .05, p.z + .12), low = clamp((.9 - p.y) / 4.6, 0, 1);
    /* robe: folds get deeper towards the floor */
    double fold = (.035 + .10 * low) * sin(turn * 13 + .7 * sin(p.y * 1.3)) + .02 * low * sin(turn * 29 + 1);
    double wide = .47 + .50 * low * low + .12 * low;
    V q = v((p.x - .05 - .10 * sin(p.y * .9)) / 1.12, 0, (p.z + .02) * 1.25);
    c = (len(q) - wide - fold) * .55;
    c = smax(c, p.y - 1.0, .25); c = smax(c, -3.86 - p.y, .1);
    b = egg(p, v(.02, 1.62, 0), v(.62, .84, .42), 0);
    b = smin(b, egg(p, v(-.26, 1.66, .30), v(.27, .27, .24), 0), .10);
    b = smin(b, egg(p, v(.30, 1.66, .30), v(.27, .27, .24), 0), .10);
    b = smin(b, limb(p, v(-.58, 2.14, -.02), v(.62, 2.14, -.02), .22, .22), .2);
    c = smin(c, b + .018 * sin(p.x * 24 + p.y * 11), .30);
    h = near(h, c, CLOTH);
    /* veil over head and shoulders */
    b = egg(p, v(.0, 3.20, -.06), v(.43, .52, .44), 0);
    b = smin(b, egg(p, v(.0, 2.35, -.16), v(.74, .74, .36), 0), .35) + .016 * sin(p.x * 21 + 2 * p.y);
    b = smax(b, -egg(p, v(.03, 3.08, .46), v(.27, .40, .34), 0), .08);
    h = near(h, b, CLOTH);
    /* face */
    b = egg(p, v(.03, 3.10, .14), v(.25, .36, .27), 0);
    b = smin(b, limb(p, v(.04, 3.16, .38), v(.05, 3.02, .44), .028, .05), .04);
    b = smax(b, -egg(p, v(-.07, 3.14, .42), v(.06, .03, .06), 0), .04);
    b = smax(b, -egg(p, v(.15, 3.14, .42), v(.06, .03, .06), 0), .04);
    b = smin(b, limb(p, v(.02, 2.3, .04), v(.03, 2.85, .08), .17, .15), .08);
    /* arms: one holds the spear, one rests on the chest */
    b = smin(b, limb(p, v(.74, 2.02, .0), v(1.12, 1.18, .16), .19, .15), .08);
    b = smin(b, limb(p, v(1.12, 1.18, .16), v(1.02, 2.04, .58), .15, .09), .05);
    b = smin(b, egg(p, v(1.02, 2.14, .60), v(.12, .15, .13), 0), .05);
    b = smin(b, limb(p, v(-.70, 2.02, .0), v(-1.00, 1.14, .16), .19, .15), .08);
    b = smin(b, limb(p, v(-1.00, 1.14, .16), v(-.14, 1.36, .62), .15, .085), .05);
    b = smin(b, egg(p, v(.02, 1.42, .64), v(.16, .11, .09), .3), .05);
    h = near(h, b, BRONZE);
    /* spear, circlet, girdle and hem in gold */
    h = near(h, limb(p, v(1.06, -3.90, .62), v(1.02, 3.95, .62), .055, .055), GOLD);
    b = egg(p, v(1.02, 4.28, .62), v(.15, .46, .07), 0);
    b = smin(b, egg(p, v(1.02, 3.90, .62), v(.21, .07, .08), 0), .05);
    h = near(h, b, GOLD);
    {
        V ring[] = {{-.38, 3.34, .12}, {-.22, 3.42, .34}, {.03, 3.45, .42}, {.28, 3.42, .34}, {.42, 3.34, .12}};
        V belt[] = {{-.56, 1.02, .10}, {-.30, .90, .42}, {.05, .84, .52}, {.40, .90, .42}, {.62, 1.02, .10}};
        V cord[] = {{.06, .84, .56}, {.14, .20, .66}, {.04, -.60, .78}, {.18, -1.40, .88}, {.10, -2.20, 1.0}};
        V wrap[] = {{-.72, 2.20, .24}, {-.42, 1.90, .52}, {-.02, 1.96, .60}, {.40, 2.14, .48}, {.70, 2.26, .2}};
        h = near(h, band(p, ring, 5, .065, .8, .8), GOLD);
        h = near(h, band(p, belt, 5, .10, .6, .8), GOLD);
        h = near(h, band(p, cord, 5, .07, .8, .8), GOLD);
        h = near(h, band(p, wrap, 5, .07, .7, .8), GOLD);
    }
    return h;
}

/* ------------------------------------------------------------ the carved edge. a: along it, o: from the outside in */

static Hit edge(double a, double o, double z) {
    Hit h = {1e9, IRON};
    V p = v(0, o, z);
    double t = a - TILE * floor(a / TILE) - TILE / 2., s = fabs(t);
    h.d = box(v(0, o, z), v(0, 7, -3), v(5, 7, 3), .5) ;
    h = near(h, len(v(0, o - 1.7, z - .4)) - 1.75, IRON);
    h = near(h, len(v(0, o - 12.7, z - .2)) - 1.15, GOLD);
    (void)p;
    /* pointed arches with a leaf inside, like the carving round the flasks */
    double r = len(v(s + 4.2, o - 11.2, 0)) - 11.6;
    h = near(h, smax(len(v(0, r, z - .15)) * .8 - .75, o - 12, .2), IRON);
    h = near(h, egg(v(t, o, z), v(0, 7.6, .3), v(1.25, 3.0, 1.2), 0), IRON);
    h = near(h, egg(v(s, o, z), v(2.3, 9.0, .2), v(.95, 2.1, 1.0), .6), IRON);
    h = near(h, len(v(s - 14, o - 6.0, z - .3)) - 1.45, GOLD);
    h = near(h, len(v(s - 14, o - 9.6, z - .2)) - .8, IRON);
    return h;
}

/* ------------------------------------------------------------ pieces */

static int top, corner_piece, mirrored, W, H;
static const char *piece;

static double rock(V p, V c, V r) { return egg(p, c, r, 0) + 1.3 * (noise(mul(p, .32)) - .5) + .7 * (noise(mul(p, .8)) - .5); }

static Hit scene(V p) {
    Hit h;
    if (!corner_piece) {
        if (!strcmp(piece, "top")) return edge(p.x, p.y, p.z);
        if (!strcmp(piece, "bottom")) return edge(p.x, EDGE - p.y, p.z);
        return edge(p.y, mirrored ? EDGE - p.x : p.x, p.z);
    }
    if (mirrored) p.x = W - p.x;
    double x = p.x - SIDE, y = top ? p.y - HEAD : H - FOOT - p.y;      /* from the outer corner of the edge inwards */
    Hit a = edge(y, x, p.z), b = edge(x, y, p.z);
    double cut = y - x;
    a.d = fmax(a.d, -fmin(cut, y)); b.d = fmax(b.d, fmax(cut, -x));
    h = a.d < b.d ? a : b;
    if (top) {
        double s = 18.6;
        V q = mul(v(p.x - 26.5, 76.5 - p.y, p.z - 9), 1 / s);
        Hit m = man(q);
        h = near(h, m.d * s, m.m);
        double r = rock(p, v(26, 158, 4), v(23, 11, 12));
        r = smin(r, rock(p, v(35, 169, 2), v(13, 9, 9)), 3);
        h = near(h, r, IRON);
        h = near(h, box(p, v(W - 2.2, HEAD + 7, .5), v(2.0, 7, 4.2), 1.2), GOLD);
        h = near(h, box(p, v(SIDE + 7, H - 2.2, .5), v(7, 2.0, 4.2), 1.2), GOLD);
    } else {
        double s = 14.6;
        V q = mul(v(p.x - 26.5, H - 14.5 - 3.86 * s - p.y, p.z - 9), 1 / s);
        Hit m = woman(q);
        h = near(h, m.d * s, m.m);
        h = near(h, box(p, v(26, H - 11.5, 5), v(20.5, 3.4, 13), 1.2), IRON);
        h = near(h, box(p, v(25.5, H - 4.2, 5), v(24.5, 4.2, 15), 1.5), IRON);
        h = near(h, box(p, v(25.8, H - 8.3, 5), v(22.5, .8, 14.4), .7), GOLD);
        h = near(h, box(p, v(W - 2.2, H - FOOT - 7, .5), v(2.0, 7, 4.2), 1.2), GOLD);
        h = near(h, box(p, v(SIDE + 7, 2.2, .5), v(7, 2.0, 4.2), 1.2), GOLD);
    }
    return h;
}

static void shade(V p, int m, double *rgb) {
    static const double colours[4][3] = {{84, 75, 65}, {172, 130, 70}, {72, 64, 54}, {76, 66, 54}};
    double e = .12, open = 0, k = .75;
    V n = unit(v(scene(add(p, v(e, 0, 0))).d - scene(add(p, v(-e, 0, 0))).d, scene(add(p, v(0, e, 0))).d - scene(add(p, v(0, -e, 0))).d,
                 scene(add(p, v(0, 0, e))).d - scene(add(p, v(0, 0, -e))).d));
    V sun = unit(v(-.50, -.62, .60)), half = unit(add(sun, v(0, 0, 1)));
    for (int i = 1; i < 6; i++) { double far = i * .9; open += (far - scene(add(p, mul(n, far))).d) * k; k *= .62; }
    open = clamp(1 - .42 * open, .06, 1);
    double light = fmax(0, dot(n, sun)), sky = .5 - .5 * n.y, back = pow(1 - clamp(n.z, 0, 1), 3) * clamp(.3 + n.x, 0, 1);
    double shadow = 1;
    for (double t = .8; t < 14;) { double d = scene(add(p, mul(sun, t))).d; if (d < .02) { shadow = .25; break; } shadow = fmin(shadow, .25 + 5 * d / t); t += fmax(d, .25); }
    shadow = clamp(shadow, .25, 1);
    double shine = pow(fmax(0, dot(n, half)), m == GOLD ? 22 : 16) * shadow, worn = (.72 + .5 * noise(mul(p, .9))) * (.62 + .7 * noise(mul(p, .21)));
    double base = (.10 + .30 * sky) * open + 1.05 * light * shadow * (.55 + .45 * open);
    for (int c = 0; c < 3; c++) {
        static const double gleam[2][3] = {{150, 142, 130}, {235, 205, 150}}, rim[3] = {46, 52, 62};
        rgb[c] = colours[m][c] * base * worn + gleam[m == GOLD][c] * shine * (m == IRON ? .35 : m == CLOTH ? .45 : .8) + rim[c] * back * open;
    }
}

int main(int argc, char **argv) {
    piece = argv[1];
    double scale = atof(argv[2]);
    const int fine = argc > 3 ? atoi(argv[3]) : 3;
    corner_piece = strlen(piece) == 2; top = piece[0] == 'n'; mirrored = piece[1] == 'e' || !strcmp(piece, "right");
    W = corner_piece ? (top ? 124 : 76) : strcmp(piece, "left") && strcmp(piece, "right") ? TILE : EDGE;
    H = corner_piece ? (top ? 180 : 138) : W == TILE ? EDGE : TILE;
    int w = (int)floor(W * scale + .5), h = (int)floor(H * scale + .5);
    unsigned char *out = malloc(w * h * 4);
    for (int py = 0; py < h; py++) for (int px = 0; px < w; px++) {
        double sum[3] = {0}, seen = 0;
        for (int a = 0; a < fine * fine; a++) {
            V p = v((px + (a % fine + .5) / fine) * W / w, (py + (a / fine + .5) / fine) * H / h, 34);
            Hit hit = {1, 0};
            int i;
            for (i = 0; i < 160 && p.z > -7; i++) { hit = scene(p); if (hit.d < .025) break; p.z -= fmax(hit.d * .75, .02); }
            if (hit.d < .025) { double rgb[3]; shade(p, hit.m, rgb); for (int c = 0; c < 3; c++) sum[c] += clamp(rgb[c], 0, 255); seen++; }
        }
        unsigned char *o = out + (py * w + px) * 4;
        for (int c = 0; c < 3; c++) o[c] = (unsigned char)(sum[c] / (fine * fine) + .5);      /* mixed with black where the edge is half seen */
        o[3] = seen * 2 >= fine * fine ? 255 : 0;
    }
    _setmode(_fileno(stdout), _O_BINARY);
    fwrite(&w, 4, 1, stdout); fwrite(&h, 4, 1, stdout); fwrite(out, 1, w * h * 4, stdout);
    return 0;
}
