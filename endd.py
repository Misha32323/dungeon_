#!/usr/bin/env python3
import array
import math
import random
import sys
from collections import deque

import pygame

# ============================================================== настройки
T = 16                      # размер тайла в «родных» пикселях
SCALE = 3                   # во сколько раз увеличиваем картинку
VW, VH = 320, 192           # видимая часть мира (родные пиксели)
HUD_H = 64
SW, SH = VW * SCALE, VH * SCALE + HUD_H     # 960 x 640
MAP_W, MAP_H = 64, 44
MAX_DEPTH = 6

FLOOR, WALL, STAIRS, CRATE = 0, 1, 2, 3
DIRS8 = [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)]

PL_SPEED = 78.0
DASH_SPEED = 240.0

WHITE = (250, 246, 236)
RED = (235, 80, 70)
GREEN = (120, 220, 110)
YELLOW = (255, 214, 80)
BLUE = (110, 170, 255)
GRAY = (190, 180, 170)

THEMES = [
    {"name": "Лесная опушка", "bg": (36, 70, 38)},
    {"name": "Старая шахта", "bg": (28, 20, 20)},
    {"name": "Кристальные глубины", "bg": (16, 10, 28)},
]


def theme_of(depth):
    return 0 if depth <= 2 else 1 if depth <= 4 else 2


WEAPONS = {
    "sword": dict(name="Меч", kind="melee", dmg=15, cd=0.36, reach=24, arc=2.0,
                  kb=150, ammo=None, shake=0.12),
    "revolver": dict(name="Револьвер", kind="gun", dmg=17, cd=0.40, speed=320, life=0.8,
                     pellets=1, spread=0.04, ammo="bullet", kb=70, recoil=40, shake=0.12),
    "shotgun": dict(name="Дробовик", kind="gun", dmg=7, cd=0.80, speed=280, life=0.34,
                    pellets=7, spread=0.55, ammo="shell", kb=110, recoil=130, shake=0.3),
    "smg": dict(name="Автомат", kind="gun", dmg=6, cd=0.085, speed=340, life=0.6,
                pellets=1, spread=0.14, ammo="bullet", kb=25, recoil=14, shake=0.05),
}
WEAPON_ORDER = ["sword", "revolver", "shotgun", "smg"]
AMMO_CAP = {"bullet": 150, "shell": 48}

HELM_DEF = [0, 2, 4, 6]
CHEST_DEF = [0, 3, 6, 9]
HELM_NAMES = ["", "Кожаная шляпа", "Железный шлем", "Золотой шлем"]
CHEST_NAMES = ["", "Кожаный жилет", "Железная кираса", "Золотая кираса"]

ENEMIES = {
    "slime": dict(name="Слайм", hp=28, r=6, speed=44, dmg=9, kbres=1.0,
                  coin=(1, 2), ammo=0.22, minD=1, maxD=6, w=6),
    "bat": dict(name="Летучая мышь", hp=15, r=4, speed=78, dmg=7, kbres=1.3,
                coin=(0, 2), ammo=0.18, minD=1, maxD=6, w=4),
    "skeleton": dict(name="Скелет-лучник", hp=34, r=5, speed=42, dmg=10, kbres=0.9,
                     coin=(1, 3), ammo=0.30, minD=2, maxD=6, w=3),
    "golem": dict(name="Каменный голем", hp=90, r=7, speed=32, dmg=18, kbres=0.35,
                  coin=(3, 5), ammo=0.50, minD=3, maxD=6, w=2),
    "boss": dict(name="Король слаймов", hp=650, r=13, speed=46, dmg=22, kbres=0.1,
                 coin=(20, 25), ammo=1.0, minD=99, maxD=99, w=0),
}

# Гарантированная добыча из сундуков по этажам
GUARANTEED = {
    1: [("weapon", "shotgun"), ("ammo", "shell", 14)],
    2: [("chest", 1)],
    3: [("weapon", "smg"), ("helm", 1), ("ammo", "bullet", 60)],
    4: [("chest", 2)],
    5: [("helm", 2)],
    6: [("chest", 3), ("helm", 3)],
}


def norm(dx, dy):
    d = math.hypot(dx, dy)
    return (dx / d, dy / d) if d > 1e-6 else (0.0, 0.0)


# ====================================================================
#                       ИГРОВАЯ ЛОГИКА (без pygame)
# ====================================================================
class Player:
    def __init__(self):
        self.x = self.y = 0.0
        self.kx = self.ky = 0.0
        self.r = 5
        self.hp = self.max_hp = 100
        self.aim = 0.0
        self.inv = self.flash = 0.0
        self.dash_t = self.dash_cd = 0.0
        self.dash_dx, self.dash_dy = 1.0, 0.0
        self.cd = 0.0
        self.walk = 0.0
        self.moving = False
        self.weapons = ["sword", "revolver"]
        self.cur = "revolver"
        self.ammo = {"bullet": 36, "shell": 0}
        self.helm = 0
        self.chest = 0
        self.gun_mult = 1.0
        self.coins = 0

    @property
    def defense(self):
        return HELM_DEF[self.helm] + CHEST_DEF[self.chest]

    @property
    def reduction(self):
        return min(0.65, 0.04 * self.defense)


class Enemy:
    def __init__(self, kind, x, y, depth, variant=0):
        d = ENEMIES[kind]
        sc = 1.0 if kind == "boss" else 1 + 0.18 * (depth - 1)
        self.kind, self.name = kind, d["name"]
        self.hp = self.maxhp = d["hp"] * sc
        self.dmg = d["dmg"] * (1 + 0.1 * (depth - 1))
        self.speed, self.r, self.kbres = d["speed"], d["r"], d["kbres"]
        self.x, self.y = x, y
        self.kx = self.ky = 0.0
        self.awake = False
        self.state = "idle"
        self.timer = random.uniform(0.2, 0.8)
        self.cd = random.uniform(0.5, 1.5)
        self.cc = 0.0
        self.flash = 0.0
        self.t = random.random() * 10
        self.phase = random.random() * 6.28
        self.hx = self.hy = 0.0
        self.face = 1
        self.sd = random.choice((-1, 1))
        self.sp_cd = 6.0
        self.var = variant


class Game:
    def __init__(self):
        self.depth = 0
        self.pl = Player()
        self.kills = 0
        self.time = 0.0
        self.alive = True
        self.won = False
        self.ev = []
        self.toasts = []
        self.ftexts = []
        self.particles = []
        self.swings = []
        self.shake = 0.0
        self.banner = 0.0
        self.new_level()
        self.toast("Найдите лестницу вниз. Сундуки скрывают оружие и броню!", GRAY)

    # ---------------------------------------------------------- утилиты
    def toast(self, text, color=WHITE):
        self.toasts.append({"text": text, "color": color, "t": 0.0})
        self.toasts = self.toasts[-4:]

    def ftext(self, x, y, text, color=WHITE, big=False):
        self.ftexts.append({"x": x, "y": y, "text": text, "color": color, "t": 0.0, "big": big})

    def burst(self, x, y, color, n=8, speed=60, life=0.45):
        for _ in range(n):
            a = random.random() * 6.28
            s = random.uniform(0.3, 1.0) * speed
            self.particles.append({"x": x, "y": y, "vx": math.cos(a) * s, "vy": math.sin(a) * s,
                                   "t": 0.0, "life": life * random.uniform(0.6, 1.0), "color": color})

    def solid_px(self, x, y):
        tx, ty = int(x // T), int(y // T)
        if tx < 0 or ty < 0 or tx >= MAP_W or ty >= MAP_H:
            return True
        return self.grid[ty][tx] in (WALL, CRATE)

    def blocked(self, x, y, r):
        return (self.solid_px(x - r, y - r) or self.solid_px(x + r, y - r) or
                self.solid_px(x - r, y + r) or self.solid_px(x + r, y + r))

    def move(self, e, dx, dy, r):
        nx = e.x + dx
        if not self.blocked(nx, e.y, r):
            e.x = nx
        ny = e.y + dy
        if not self.blocked(e.x, ny, r):
            e.y = ny

    def los(self, x0, y0, x1, y1):
        dx, dy = x1 - x0, y1 - y0
        n = int(math.hypot(dx, dy) / 5) + 1
        for i in range(1, n):
            t = i / n
            if self.solid_px(x0 + dx * t, y0 + dy * t):
                return False
        return True

    def walkable(self, tx, ty):
        return 0 <= tx < MAP_W and 0 <= ty < MAP_H and self.grid[ty][tx] in (FLOOR, STAIRS)

    def nbrs(self, tx, ty):
        for dx, dy in DIRS8:
            nx, ny = tx + dx, ty + dy
            if not self.walkable(nx, ny):
                continue
            if dx and dy and not (self.walkable(tx + dx, ty) and self.walkable(tx, ty + dy)):
                continue
            yield nx, ny

    def compute_flow(self):
        p = self.pl
        start = (int(p.x // T), int(p.y // T))
        dist = {start: 0}
        q = deque([start])
        while q:
            c = q.popleft()
            d = dist[c]
            if d >= 45:
                continue
            for n in self.nbrs(*c):
                if n not in dist:
                    dist[n] = d + 1
                    q.append(n)
        return dist

    def chase_dir(self, e):
        p = self.pl
        if self.los(e.x, e.y, p.x, p.y):
            return norm(p.x - e.x, p.y - e.y)
        tx, ty = int(e.x // T), int(e.y // T)
        bd = self.flow.get((tx, ty))
        if bd is None:
            return norm(p.x - e.x, p.y - e.y)
        best = None
        for n in self.nbrs(tx, ty):
            d = self.flow.get(n)
            if d is not None and d < bd:
                bd, best = d, n
        if best:
            return norm((best[0] + 0.5) * T - e.x, (best[1] + 0.5) * T - e.y)
        return norm(p.x - e.x, p.y - e.y)

    # --------------------------------------------------- генерация уровня
    def new_level(self):
        self.depth += 1
        while not self.generate():
            pass
        p = self.pl
        p.x, p.y = self.start
        p.kx = p.ky = 0.0
        self.explored = [[False] * MAP_W for _ in range(MAP_H)]
        self.mm_dirty = True
        self.last_tile = None
        self.projs, self.pickups = [], []
        self.ftexts, self.swings = [], []
        self.flow, self.flow_t = {}, 0.0
        self.theme = theme_of(self.depth)
        self.banner = 3.0
        self.reveal()

    @staticmethod
    def center(r):
        return r[0] + r[2] // 2, r[1] + r[3] // 2

    @staticmethod
    def tunnel(g, path, a, b):
        (x1, y1), (x2, y2) = a, b

        def carve(x, y):
            if g[y][x] == WALL:
                g[y][x] = FLOOR
                path.add((x, y))

        if random.random() < 0.5:
            for x in range(min(x1, x2), max(x1, x2) + 1):
                carve(x, y1)
                carve(x, y1 + 1)
            for y in range(min(y1, y2), max(y1, y2) + 1):
                carve(x2, y)
                carve(x2 + 1, y)
        else:
            for y in range(min(y1, y2), max(y1, y2) + 1):
                carve(x1, y)
                carve(x1 + 1, y)
            for x in range(min(x1, x2), max(x1, x2) + 1):
                carve(x, y2)
                carve(x, y2 + 1)

    def generate(self):
        g = [[WALL] * MAP_W for _ in range(MAP_H)]
        path = set()
        rooms = []
        for _ in range(400):
            w, h = random.randint(7, 14), random.randint(6, 10)
            x = random.randint(2, MAP_W - w - 3)
            y = random.randint(2, MAP_H - h - 3)
            if any(x <= r[0] + r[2] + 2 and r[0] <= x + w + 2 and
                   y <= r[1] + r[3] + 2 and r[1] <= y + h + 2 for r in rooms):
                continue
            for j in range(y, y + h):
                for i in range(x, x + w):
                    g[j][i] = FLOOR
            if rooms:
                self.tunnel(g, path, self.center(rooms[-1]), self.center((x, y, w, h)))
            rooms.append((x, y, w, h))
            if len(rooms) >= 12:
                break
        if len(rooms) < 7:
            return False
        for _ in range(3):
            a, b = random.sample(rooms, 2)
            self.tunnel(g, path, self.center(a), self.center(b))

        self.grid, self.path, self.rooms = g, path, rooms
        sx, sy = self.center(rooms[0])
        self.start = ((sx + 0.5) * T, (sy + 0.5) * T)
        far = max(rooms[1:], key=lambda r: abs(self.center(r)[0] - sx) + abs(self.center(r)[1] - sy))
        taken = {(sx, sy)}

        def free_tile(room, margin=1):
            for _ in range(80):
                x = random.randint(room[0] + margin, room[0] + room[2] - 1 - margin)
                y = random.randint(room[1] + margin, room[1] + room[3] - 1 - margin)
                if (x, y) not in taken and g[y][x] == FLOOR:
                    taken.add((x, y))
                    return x, y
            return None

        self.enemies, self.chests, self.decor = [], [], {}
        self.stairs_tile = None
        fx, fy = self.center(far)
        taken.add((fx, fy))
        th = theme_of(self.depth)
        if self.depth < MAX_DEPTH:
            g[fy][fx] = STAIRS
            self.stairs_tile = (fx, fy)
        else:
            self.enemies.append(Enemy("boss", (fx + 0.5) * T, (fy + 0.5) * T, self.depth, 2))

        for room in rooms[1:]:                       # бочки
            for _ in range(random.randint(0, 3)):
                c = free_tile(room)
                if c:
                    g[c[1]][c[0]] = CRATE

        pool = [(k, d["w"]) for k, d in ENEMIES.items() if d["minD"] <= self.depth <= d["maxD"]]
        for room in rooms[1:]:                       # враги
            n = random.choice([1, 2, 2, 3]) + (1 if self.depth >= 4 else 0)
            for _ in range(n):
                c = free_tile(room)
                if c and pool:
                    kind = random.choices([k for k, _ in pool], [w for _, w in pool])[0]
                    self.enemies.append(Enemy(kind, (c[0] + 0.5) * T, (c[1] + 0.5) * T,
                                              self.depth, th))

        loot = list(GUARANTEED.get(self.depth, []))
        first_room = rooms[1] if self.depth == 1 else random.choice(rooms[1:])
        c = free_tile(first_room, 2) or free_tile(first_room)
        if c:
            self.chests.append({"x": (c[0] + 0.5) * T, "y": (c[1] + 0.5) * T, "open": False,
                                "loot": loot, "t": 0.0})
        if random.random() < 0.7:
            extra = random.choice([[("ammo", "bullet", 30)], [("ammo", "shell", 10)], [("heal",)],
                                   [("powder",)], [("coins", 25 * self.depth)]])
            c = free_tile(random.choice(rooms[1:]), 2)
            if c:
                self.chests.append({"x": (c[0] + 0.5) * T, "y": (c[1] + 0.5) * T, "open": False,
                                    "loot": extra, "t": 0.0})
        kinds = [["flower_a", "flower_b", "tuft", "mushroom"],
                 ["pebbles", "ore_blue", "ore_copper", "pebbles"],
                 ["crystal_c", "crystal_p", "glowshroom", "crystal_c"]][th]
        for y in range(MAP_H):
            for x in range(MAP_W):
                if g[y][x] == FLOOR and (x, y) not in taken and random.random() < 0.07:
                    self.decor[(x, y)] = random.choice(kinds)
        return True

    def reveal(self):
        p = self.pl
        tx, ty = int(p.x // T), int(p.y // T)
        if (tx, ty) == self.last_tile:
            return
        self.last_tile = (tx, ty)
        R = 9
        for y in range(max(0, ty - R), min(MAP_H, ty + R + 1)):
            for x in range(max(0, tx - R), min(MAP_W, tx + R + 1)):
                if (x - tx) ** 2 + (y - ty) ** 2 <= R * R and not self.explored[y][x]:
                    self.explored[y][x] = True
                    self.mm_dirty = True

    # ------------------------------------------------------ действия игрока
    def select(self, i):
        if 0 <= i < len(WEAPON_ORDER) and WEAPON_ORDER[i] in self.pl.weapons:
            self.pl.cur = WEAPON_ORDER[i]
            self.ev.append("switch")

    def cycle(self, d):
        owned = [w for w in WEAPON_ORDER if w in self.pl.weapons]
        i = owned.index(self.pl.cur)
        self.pl.cur = owned[(i + d) % len(owned)]
        self.ev.append("switch")

    def dash(self, mv):
        p = self.pl
        if not self.alive or self.won or p.dash_cd > 0 or p.dash_t > 0:
            return
        mx, my = mv
        if math.hypot(mx, my) < 0.1:
            mx, my = math.cos(p.aim), math.sin(p.aim)
        p.dash_dx, p.dash_dy = norm(mx, my)
        p.dash_t, p.dash_cd = 0.17, 0.85
        self.ev.append("dash")

    def attack(self):
        p = self.pl
        w = WEAPONS[p.cur]
        if p.cd > 0 or not self.alive or self.won:
            return
        if w["kind"] == "melee":
            self.swing(w)
        else:
            a = w["ammo"]
            if p.ammo[a] <= 0:
                p.cd = 0.3
                self.ev.append("empty")
                self.ftext(p.x, p.y - 12, "нет патронов", GRAY)
                return
            p.ammo[a] -= 1
            ca, sa = math.cos(p.aim), math.sin(p.aim)
            sx, sy = p.x + ca * 7, p.y - 2 + sa * 7
            if self.solid_px(sx, sy):
                sx, sy = p.x, p.y - 2
            for _ in range(w["pellets"]):
                ang = p.aim + random.uniform(-w["spread"] / 2, w["spread"] / 2)
                sp = w["speed"] * random.uniform(0.92, 1.08)
                self.projs.append({"x": sx, "y": sy, "vx": math.cos(ang) * sp, "vy": math.sin(ang) * sp,
                                   "dmg": w["dmg"] * p.gun_mult, "life": w["life"], "own": "p",
                                   "kind": "pellet" if w["pellets"] > 1 else "bullet",
                                   "kb": w["kb"], "r": 2})
            p.kx -= ca * w["recoil"]
            p.ky -= sa * w["recoil"]
            self.burst(sx, sy, (255, 230, 140), 4, 70, 0.15)
            self.shake = max(self.shake, w["shake"])
            self.ev.append(p.cur)
        p.cd = w["cd"]

    def swing(self, w):
        p = self.pl
        ca, sa = math.cos(p.aim), math.sin(p.aim)
        self.swings.append({"a": p.aim, "t": 0.0})
        self.ev.append("sword")
        for e in list(self.enemies):
            dx, dy = e.x - p.x, e.y - p.y
            d = math.hypot(dx, dy)
            if d <= w["reach"] + e.r:
                ang = math.atan2(dy, dx)
                diff = abs((ang - p.aim + math.pi) % (2 * math.pi) - math.pi)
                if diff <= w["arc"] / 2 or d < e.r + 6:
                    ux, uy = norm(dx, dy)
                    self.damage_enemy(e, w["dmg"], ux, uy, w["kb"])
        for off in (-0.7, 0.0, 0.7):
            for dist in (10, w["reach"] - 2):
                x = p.x + math.cos(p.aim + off) * dist
                y = p.y + math.sin(p.aim + off) * dist
                tx, ty = int(x // T), int(y // T)
                if 0 <= tx < MAP_W and 0 <= ty < MAP_H and self.grid[ty][tx] == CRATE:
                    self.break_crate(tx, ty)
        p.kx += ca * 60
        p.ky += sa * 60
        self.shake = max(self.shake, w["shake"])

    def hurt(self, raw, fx, fy):
        p = self.pl
        if p.inv > 0 or p.dash_t > 0 or not self.alive or self.won:
            return False
        dmg = max(1, int(round(raw * (1 - p.reduction))))
        p.hp -= dmg
        p.inv, p.flash, self.shake = 0.8, 0.25, 0.3
        ux, uy = norm(p.x - fx, p.y - fy)
        p.kx, p.ky = ux * 150, uy * 150
        self.ftext(p.x, p.y - 12, f"-{dmg}", RED, True)
        self.burst(p.x, p.y, RED, 6, 60)
        self.ev.append("hurt")
        if p.hp <= 0:
            p.hp = 0
            self.alive = False
            self.toast("Вы потеряли сознание в подземелье...", RED)
        return True

    # ---------------------------------------------------------- враги/урон
    def damage_enemy(self, e, dmg, ux, uy, kb):
        e.hp -= dmg
        e.flash = 0.12
        e.awake = True
        k = kb * e.kbres
        e.kx += ux * k
        e.ky += uy * k
        self.ftext(e.x, e.y - e.r - 4, str(int(round(dmg))), WHITE)
        self.burst(e.x, e.y, (255, 240, 200), 3, 50, 0.25)
        self.ev.append("hit")
        if e.hp <= 0:
            self.kill(e)

    def kill(self, e):
        if e in self.enemies:
            self.enemies.remove(e)
        self.kills += 1
        self.ev.append("kill")
        col = [(120, 205, 100), (110, 170, 235), (225, 100, 140)][e.var] if e.kind in ("slime", "boss") \
            else (210, 200, 210)
        self.burst(e.x, e.y, col, 16 if e.kind != "boss" else 50, 80, 0.6)
        self.loot(e)
        if e.kind == "boss":
            self.won = True
            self.shake = 0.8
            self.toast("Король слаймов повержен! Долина спасена!", YELLOW)

    def drop(self, x, y, kind, amt=1):
        a, s = random.random() * 6.28, random.uniform(30, 80)
        self.pickups.append({"x": x, "y": y, "kind": kind, "amt": amt,
                             "vx": math.cos(a) * s, "vy": math.sin(a) * s, "t": 0.0})

    def loot(self, e):
        d = ENEMIES[e.kind]
        for _ in range(random.randint(*d["coin"])):
            self.drop(e.x, e.y, "coin", self.depth)
        if random.random() < d["ammo"]:
            shell = "shotgun" in self.pl.weapons and random.random() < 0.5
            self.drop(e.x, e.y, "shell" if shell else "bullet",
                      random.randint(3, 5) if shell else random.randint(6, 12))
        if e.kind == "boss":
            for _ in range(3):
                self.drop(e.x, e.y, "apple", 1)
        elif random.random() < 0.12:
            self.drop(e.x, e.y, "apple", 1)

    def break_crate(self, tx, ty):
        self.grid[ty][tx] = FLOOR
        x, y = (tx + 0.5) * T, (ty + 0.5) * T
        self.burst(x, y, (170, 115, 60), 10, 70)
        self.ev.append("crate")
        r = random.random()
        if r < 0.5:
            self.drop(x, y, "coin", self.depth)
        elif r < 0.75:
            shell = "shotgun" in self.pl.weapons and random.random() < 0.5
            self.drop(x, y, "shell" if shell else "bullet", 4 if shell else 8)
        elif r < 0.9:
            self.drop(x, y, "apple", 1)

    def open_chest(self, c):
        p = self.pl
        c["open"] = True
        self.ev.append("chest")
        self.burst(c["x"], c["y"], YELLOW, 18, 80, 0.7)
        for item in c["loot"]:
            k = item[0]
            if k == "weapon":
                if item[1] not in p.weapons:
                    p.weapons.append(item[1])
                p.cur = item[1]
                self.toast(f"Найдено: {WEAPONS[item[1]]['name']}!", YELLOW)
            elif k == "ammo":
                p.ammo[item[1]] = min(AMMO_CAP[item[1]], p.ammo[item[1]] + item[2])
                self.toast(f"+{item[2]} " + ("дроби" if item[1] == "shell" else "патронов"), BLUE)
            elif k == "helm":
                if item[1] > p.helm:
                    p.helm = item[1]
                    self.toast(f"Надето: {HELM_NAMES[item[1]]}!", YELLOW)
                else:
                    p.coins += 20
            elif k == "chest":
                if item[1] > p.chest:
                    p.chest = item[1]
                    self.toast(f"Надето: {CHEST_NAMES[item[1]]}!", YELLOW)
                else:
                    p.coins += 20
            elif k == "heal":
                p.hp = min(p.max_hp, p.hp + 40)
                self.toast("Пирог бабушки: +40 HP", GREEN)
            elif k == "powder":
                p.gun_mult += 0.12
                self.toast("Порох: урон огнестрела +12%", YELLOW)
            elif k == "coins":
                p.coins += item[1]
                self.toast(f"Золото: +{item[1]}", YELLOW)

    # ----------------------------------------------------------- ИИ врагов
    def update_enemy(self, e, dt):
        p = self.pl
        e.t += dt
        e.flash = max(0.0, e.flash - dt)
        e.cc = max(0.0, e.cc - dt)
        if abs(e.kx) + abs(e.ky) > 2:
            self.move(e, e.kx * dt, e.ky * dt, e.r)
            k = max(0.0, 1 - dt * 7)
            e.kx *= k
            e.ky *= k
        dx, dy = p.x - e.x, p.y - e.y
        d = math.hypot(dx, dy) or 0.001
        if abs(dx) > 0.5:
            e.face = 1 if dx > 0 else -1
        if not e.awake:
            if d < 150 and (d < 56 or self.los(e.x, e.y, p.x, p.y)):
                e.awake = True
                self.ftext(e.x, e.y - e.r - 6, "!", RED, True)
                if e.kind == "boss":
                    self.toast("Король слаймов проснулся!", RED)
                    self.ev.append("boss")
            return
        getattr(self, "ai_" + ("slime" if e.kind == "boss" else e.kind))(e, dt, dx, dy, d)
        if d < e.r + p.r + 1 and e.cc <= 0:
            if self.hurt(e.dmg, e.x, e.y):
                e.cc = 0.9
                if e.kind == "bat":
                    e.state, e.timer = "retreat", 0.7

    def ai_slime(self, e, dt, dx, dy, d):
        boss = e.kind == "boss"
        if e.state == "hop":
            sp = e.speed * (2.8 if boss else 2.4)
            self.move(e, e.hx * sp * dt, e.hy * sp * dt, e.r)
            e.timer -= dt
            if e.timer <= 0:
                e.state = "idle"
                e.timer = random.uniform(0.5, 0.9) if boss else random.uniform(0.35, 0.7)
                if boss:
                    self.boss_slam(e)
        else:
            e.timer -= dt
            if e.timer <= 0:
                e.hx, e.hy = self.chase_dir(e)
                e.state = "hop"
                e.timer = 0.55 if boss else 0.42
        if boss:
            e.sp_cd -= dt
            if e.sp_cd <= 0:
                e.sp_cd = 5.5 if e.hp < e.maxhp / 2 else 8.0
                if len(self.enemies) < 18:
                    for _ in range(2):
                        a = random.random() * 6.28
                        sx, sy = e.x + math.cos(a) * 22, e.y + math.sin(a) * 22
                        if not self.blocked(sx, sy, 6):
                            m = Enemy("slime", sx, sy, self.depth, 2)
                            m.awake = True
                            self.enemies.append(m)

    def boss_slam(self, e):
        n = 16 if e.hp < e.maxhp / 2 else 10
        off = random.random() * 6.28
        for i in range(n):
            a = off + i / n * 6.28
            self.projs.append({"x": e.x, "y": e.y, "vx": math.cos(a) * 85, "vy": math.sin(a) * 85,
                               "dmg": 12, "life": 1.7, "own": "e", "kind": "goo", "kb": 0, "r": 3})
        self.shake = max(self.shake, 0.35)
        self.burst(e.x, e.y, (225, 100, 140), 14, 80, 0.5)
        self.ev.append("slam")

    def ai_bat(self, e, dt, dx, dy, d):
        if e.state == "retreat":
            e.timer -= dt
            vx, vy = -dx / d * e.speed * 1.1, -dy / d * e.speed * 1.1
            if e.timer <= 0:
                e.state = "idle"
        else:
            ux, uy = self.chase_dir(e)
            w = math.sin(e.t * 6 + e.phase)
            vx = ux * e.speed - uy * w * e.speed * 0.8
            vy = uy * e.speed + ux * w * e.speed * 0.8
        self.move(e, vx * dt, vy * dt, e.r)

    def ai_skeleton(self, e, dt, dx, dy, d):
        p = self.pl
        los = self.los(e.x, e.y, p.x, p.y)
        ux, uy = dx / d, dy / d
        if e.state == "aim":
            e.timer -= dt
            if e.timer <= 0:
                a = math.atan2(p.y - e.y, p.x - e.x)
                self.projs.append({"x": e.x, "y": e.y, "vx": math.cos(a) * 125, "vy": math.sin(a) * 125,
                                   "dmg": e.dmg, "life": 1.6, "own": "e", "kind": "arrow",
                                   "kb": 0, "r": 2})
                self.ev.append("arrow")
                e.state, e.cd = "idle", random.uniform(1.4, 2.2)
            return
        e.cd -= dt
        if d > 115 or not los:
            cx, cy = self.chase_dir(e)
            vx, vy = cx * e.speed, cy * e.speed
        elif d < 58:
            vx, vy = -ux * e.speed * 1.2, -uy * e.speed * 1.2
        else:
            vx, vy = -uy * e.sd * e.speed * 0.7, ux * e.sd * e.speed * 0.7
            if random.random() < 0.01:
                e.sd = -e.sd
        self.move(e, vx * dt, vy * dt, e.r)
        if los and d < 170 and e.cd <= 0:
            e.state, e.timer = "aim", 0.45

    def ai_golem(self, e, dt, dx, dy, d):
        if e.state == "wind":
            e.timer -= dt
            if e.timer <= 0:
                e.state, e.timer = "charge", 0.55
        elif e.state == "charge":
            self.move(e, e.hx * 200 * dt, e.hy * 200 * dt, e.r)
            e.timer -= dt
            if e.timer <= 0:
                e.state, e.cd = "idle", random.uniform(2.0, 3.0)
        else:
            e.cd -= dt
            cx, cy = self.chase_dir(e)
            self.move(e, cx * e.speed * dt, cy * e.speed * dt, e.r)
            if e.cd <= 0 and d < 110 and self.los(e.x, e.y, self.pl.x, self.pl.y):
                e.state, e.timer = "wind", 0.6
                e.hx, e.hy = dx / d, dy / d

    def separate(self):
        es = [e for e in self.enemies if e.awake]
        for i in range(len(es)):
            a = es[i]
            for j in range(i + 1, len(es)):
                b = es[j]
                dx, dy = b.x - a.x, b.y - a.y
                d = math.hypot(dx, dy)
                m = a.r + b.r
                if 0 < d < m:
                    push = (m - d) * 0.5
                    ux, uy = dx / d, dy / d
                    self.move(a, -ux * push, -uy * push, a.r)
                    self.move(b, ux * push, uy * push, b.r)

    # --------------------------------------------------- снаряды / предметы
    def update_projs(self, dt):
        p = self.pl
        for pr in self.projs:
            for _ in range(2):
                pr["x"] += pr["vx"] * dt / 2
                pr["y"] += pr["vy"] * dt / 2
                tx, ty = int(pr["x"] // T), int(pr["y"] // T)
                if not (0 <= tx < MAP_W and 0 <= ty < MAP_H) or self.grid[ty][tx] in (WALL, CRATE):
                    if 0 <= tx < MAP_W and 0 <= ty < MAP_H and self.grid[ty][tx] == CRATE and pr["own"] == "p":
                        self.break_crate(tx, ty)
                    self.burst(pr["x"], pr["y"], (230, 220, 190), 3, 40, 0.2)
                    pr["life"] = -1
                    break
                if pr["own"] == "p":
                    for e in self.enemies:
                        if math.hypot(e.x - pr["x"], e.y - pr["y"]) < e.r + pr["r"]:
                            ux, uy = norm(pr["vx"], pr["vy"])
                            self.damage_enemy(e, pr["dmg"], ux, uy, pr["kb"])
                            pr["life"] = -1
                            break
                    if pr["life"] < 0:
                        break
                elif p.dash_t <= 0 and math.hypot(p.x - pr["x"], p.y - pr["y"]) < p.r + pr["r"]:
                    if self.hurt(pr["dmg"], pr["x"], pr["y"]):
                        pr["life"] = -1
                        break
            pr["life"] -= dt
        self.projs = [pr for pr in self.projs if pr["life"] > 0]

    def update_pickups(self, dt):
        p = self.pl
        keep = []
        for pk in self.pickups:
            pk["t"] += dt
            nx, ny = pk["x"] + pk["vx"] * dt, pk["y"] + pk["vy"] * dt
            if not self.blocked(nx, ny, 2):
                pk["x"], pk["y"] = nx, ny
            f = max(0.0, 1 - dt * 4)
            pk["vx"] *= f
            pk["vy"] *= f
            d = math.hypot(p.x - pk["x"], p.y - pk["y"])
            if pk["t"] > 0.3 and d < 44:
                ux, uy = norm(p.x - pk["x"], p.y - pk["y"])
                pk["x"] += ux * 140 * dt
                pk["y"] += uy * 140 * dt
            if d < 8 and pk["t"] > 0.2:
                self.collect(pk)
            else:
                keep.append(pk)
        self.pickups = keep

    def collect(self, pk):
        p = self.pl
        k = pk["kind"]
        self.ev.append("pickup")
        if k == "coin":
            p.coins += pk["amt"]
            self.ftext(p.x, p.y - 12, f"+{pk['amt']}", YELLOW)
        elif k in ("bullet", "shell"):
            p.ammo[k] = min(AMMO_CAP[k], p.ammo[k] + pk["amt"])
            self.ftext(p.x, p.y - 12, f"+{pk['amt']}", BLUE)
        elif k == "apple":
            heal = min(25, p.max_hp - p.hp)
            p.hp += heal
            self.ftext(p.x, p.y - 12, f"+{heal}", GREEN)

    # -------------------------------------------------------- главный шаг
    def update_fx(self, dt):
        for q in self.particles:
            q["t"] += dt
            q["x"] += q["vx"] * dt
            q["y"] += q["vy"] * dt
        self.particles = [q for q in self.particles if q["t"] < q["life"]]
        for f in self.ftexts:
            f["t"] += dt
        self.ftexts = [f for f in self.ftexts if f["t"] < 0.9]
        for s in self.swings:
            s["t"] += dt
        self.swings = [s for s in self.swings if s["t"] < 0.18]
        for t in self.toasts:
            t["t"] += dt
        self.toasts = [t for t in self.toasts if t["t"] < 5.0]
        self.shake = max(0.0, self.shake - dt)
        self.banner = max(0.0, self.banner - dt)
        for c in self.chests:
            if c["open"]:
                c["t"] += dt

    def update(self, dt, mv, aim, fire):
        dt = min(dt, 0.033)
        self.time += dt
        self.update_fx(dt)
        if not self.alive or self.won:
            return
        p = self.pl
        p.aim = aim
        p.cd = max(0.0, p.cd - dt)
        p.inv = max(0.0, p.inv - dt)
        p.flash = max(0.0, p.flash - dt)
        p.dash_cd = max(0.0, p.dash_cd - dt)
        mx, my = mv
        ln = math.hypot(mx, my)
        if ln > 1:
            mx, my = mx / ln, my / ln
        p.moving = ln > 0.1
        if p.dash_t > 0:
            p.dash_t -= dt
            vx, vy = p.dash_dx * DASH_SPEED, p.dash_dy * DASH_SPEED
            if random.random() < 0.6:
                self.burst(p.x, p.y + 3, (220, 210, 180), 1, 25, 0.3)
        else:
            vx, vy = mx * PL_SPEED, my * PL_SPEED
        self.move(p, (vx + p.kx) * dt, (vy + p.ky) * dt, p.r)
        k = max(0.0, 1 - dt * 9)
        p.kx *= k
        p.ky *= k
        if p.moving:
            p.walk += dt * (2 if p.dash_t > 0 else 1)
        if fire:
            self.attack()
        self.reveal()

        self.flow_t -= dt
        if self.flow_t <= 0:
            self.flow = self.compute_flow()
            self.flow_t = 0.2
        for e in list(self.enemies):
            self.update_enemy(e, dt)
        self.separate()
        self.update_projs(dt)
        self.update_pickups(dt)
        for c in self.chests:
            if not c["open"] and math.hypot(c["x"] - p.x, c["y"] - p.y) < 13:
                self.open_chest(c)
        tx, ty = int(p.x // T), int(p.y // T)
        if self.grid[ty][tx] == STAIRS and self.alive:
            self.ev.append("stairs")
            p.max_hp += 10
            p.hp = min(p.max_hp, p.hp + int(p.max_hp * 0.4))
            self.new_level()
            self.toast(f"Этаж {self.depth}: максимум HP +10", GREEN)


# ====================================================================
#                              ГРАФИКА
# ====================================================================
OUT = (52, 34, 38)
PAL = {
    "k": OUT, "w": (240, 240, 240), "G": (170, 172, 185), "g": (110, 112, 125),
    "s": (240, 200, 160), "r": (225, 70, 70), "R": (150, 35, 45),
    "y": (245, 215, 70), "n": (130, 85, 50), "N": (85, 55, 32),
}
SKELETON = [
    "................",
    ".....kkkkkk.....",
    "....kwwwwwwk....",
    "...kwwwwwwwwk...",
    "...kwkkwwkkwk...",
    "...kwkkwwkkwk...",
    "...kwwwwwwwwk...",
    "....kwkwwkwk....",
    ".....kkkkkk.....",
    "....kwwkkwwk....",
    "..kwkwwkkwwkwk..",
    "..kwkkwwwwkkwk..",
    "..kwk.kwwk.kwk..",
    "...k..kwwk..k...",
    ".....kwkkwk.....",
    ".....kkk..kkk...",
]


def new16():
    return pygame.Surface((16, 16), pygame.SRCALPHA)


def surf_from_rows(rows):
    assert len(rows) == 16 and all(len(r) == 16 for r in rows), "спрайт должен быть 16x16"
    s = new16()
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            c = PAL.get(ch)
            if c:
                s.set_at((x, y), c)
    return s


def outlined(s, col=OUT):
    w, h = s.get_size()
    o = pygame.Surface((w, h), pygame.SRCALPHA)
    o.blit(s, (0, 0))
    for y in range(h):
        for x in range(w):
            if s.get_at((x, y))[3] == 0:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and s.get_at((nx, ny))[3] > 0:
                        o.set_at((x, y), col)
                        break
    return o


SKIN = (240, 198, 158)
HAIR = (112, 72, 42)
SHIRT = (204, 72, 64)
PANTS = (66, 98, 168)
BOOT = (92, 62, 42)
HAT = (236, 206, 110)
HAT_D = (204, 166, 70)
TIER = [None, (150, 100, 60), (176, 182, 198), (244, 204, 72)]


def make_player(dirn, frame, helm, chest):
    s, d = new16(), pygame.draw
    ly = 13 if frame == 0 else 12 if frame == 1 else 13
    ry = 12 if frame == 0 else 13 if frame == 1 else 13
    d.rect(s, BOOT, (5, ly, 2, 2))
    d.rect(s, BOOT, (9, ry, 2, 2))
    d.rect(s, PANTS, (4, 10, 8, 3))
    d.rect(s, SHIRT, (4, 8, 8, 3))
    if chest:
        d.rect(s, TIER[chest], (5, 8, 6, 4))
        d.line(s, tuple(min(255, c + 40) for c in TIER[chest]), (5, 8), (10, 8))
    if dirn == "side":
        d.rect(s, SHIRT, (6, 8, 4, 3))
        d.rect(s, SKIN, (8, 10, 2, 1))
    else:
        d.rect(s, SHIRT, (3, 8, 1, 3))
        d.rect(s, SHIRT, (12, 8, 1, 3))
        d.rect(s, SKIN, (3, 11, 1, 1))
        d.rect(s, SKIN, (12, 11, 1, 1))
    d.rect(s, SKIN, (4, 3, 8, 5))
    if dirn == "up":
        d.rect(s, HAIR, (4, 3, 8, 5))
    elif dirn == "side":
        d.rect(s, HAIR, (4, 3, 4, 5))
    else:
        d.rect(s, HAIR, (4, 4, 1, 3))
        d.rect(s, HAIR, (11, 4, 1, 3))
    if helm:
        c = TIER[helm]
        d.rect(s, c, (4, 1, 8, 5 if dirn != "up" else 7))
        d.line(s, tuple(min(255, v + 45) for v in c), (5, 1), (10, 1))
        d.line(s, tuple(max(0, v - 50) for v in c), (4, 5), (11, 5))
    else:
        d.rect(s, HAT, (5, 1, 6, 3))
        d.ellipse(s, HAT_D, (2, 2, 12, 4))
        d.rect(s, HAT, (5, 1, 6, 2))
    if dirn == "down":
        d.rect(s, (40, 28, 30), (6, 6, 1, 2))
        d.rect(s, (40, 28, 30), (9, 6, 1, 2))
    elif dirn == "side":
        d.rect(s, (40, 28, 30), (9, 6, 1, 2))
    return outlined(s)


def make_slime(base, light, dark, crown=False):
    s, d = new16(), pygame.draw
    d.ellipse(s, dark, (2, 6, 12, 9))
    d.ellipse(s, base, (2, 5, 12, 9))
    d.ellipse(s, light, (4, 6, 4, 2))
    for ex in (5, 9):
        d.rect(s, (255, 255, 255), (ex, 8, 3, 3))
        d.rect(s, (30, 30, 40), (ex + 1, 9, 2, 2))
    d.line(s, dark, (6, 12), (9, 12))
    if crown:
        d.polygon(s, (250, 210, 60), [(4, 5), (4, 1), (6, 3), (8, 0), (10, 3), (12, 1), (12, 5)])
    return outlined(s)


def make_bat(frame):
    s, d = new16(), pygame.draw
    wing = (110, 70, 140)
    if frame == 0:
        d.polygon(s, wing, [(7, 7), (1, 3), (2, 8), (5, 9)])
        d.polygon(s, wing, [(8, 7), (14, 3), (13, 8), (10, 9)])
    else:
        d.polygon(s, wing, [(7, 8), (1, 12), (2, 6), (5, 7)])
        d.polygon(s, wing, [(8, 8), (14, 12), (13, 6), (10, 7)])
    d.ellipse(s, (70, 46, 96), (5, 5, 6, 7))
    s.set_at((6, 8), (255, 90, 90))
    s.set_at((9, 8), (255, 90, 90))
    s.set_at((6, 5), (70, 46, 96))
    s.set_at((9, 5), (70, 46, 96))
    return outlined(s)


def make_golem():
    s, d = new16(), pygame.draw
    stone, dark, light = (146, 142, 150), (104, 100, 112), (184, 180, 190)
    d.rect(s, dark, (2, 6, 3, 7))
    d.rect(s, dark, (11, 6, 3, 7))
    d.rect(s, stone, (4, 5, 8, 8))
    d.rect(s, light, (4, 5, 8, 2))
    d.rect(s, stone, (5, 1, 6, 5))
    d.rect(s, light, (5, 1, 6, 1))
    d.rect(s, (255, 210, 60), (6, 3, 2, 1))
    d.rect(s, (255, 210, 60), (9, 3, 2, 1))
    d.rect(s, dark, (4, 13, 3, 2))
    d.rect(s, dark, (9, 13, 3, 2))
    d.line(s, dark, (7, 8), (9, 11))
    return outlined(s)


def make_chest(opened):
    s, d = new16(), pygame.draw
    wood, lid, dark, gold = (150, 100, 55), (178, 124, 70), (100, 64, 36), (250, 208, 70)
    if not opened:
        d.rect(s, wood, (2, 7, 12, 7))
        d.rect(s, lid, (2, 4, 12, 4))
        d.line(s, dark, (2, 8), (13, 8))
        d.rect(s, gold, (7, 7, 2, 3))
    else:
        d.rect(s, dark, (2, 2, 12, 4))
        d.rect(s, wood, (2, 8, 12, 6))
        d.rect(s, (60, 36, 24), (3, 8, 10, 2))
        for x, y in ((4, 7), (7, 6), (10, 7), (8, 8)):
            s.set_at((x, y), gold)
    return outlined(s)


def make_barrel():
    s, d = new16(), pygame.draw
    d.ellipse(s, (156, 104, 56), (2, 1, 12, 14))
    d.line(s, (84, 84, 96), (2, 5), (13, 5))
    d.line(s, (84, 84, 96), (2, 10), (13, 10))
    d.line(s, (196, 140, 80), (5, 3), (5, 12))
    return outlined(s)


def make_coin():
    s, d = new16(), pygame.draw
    d.circle(s, (248, 204, 52), (8, 8), 4)
    d.circle(s, (255, 240, 140), (7, 7), 1)
    return outlined(s)


def make_apple():
    s, d = new16(), pygame.draw
    d.circle(s, (214, 56, 52), (8, 9), 4)
    d.rect(s, (96, 150, 60), (9, 4, 2, 2))
    d.line(s, (110, 70, 40), (8, 5), (8, 6))
    s.set_at((6, 8), (255, 170, 150))
    return outlined(s)


def make_ammo(kind):
    s, d = new16(), pygame.draw
    if kind == "bullet":
        d.rect(s, (190, 160, 80), (3, 6, 10, 7))
        for x in (4, 7, 10):
            d.rect(s, (210, 210, 220), (x, 4, 2, 3))
    else:
        d.rect(s, (200, 60, 50), (3, 5, 10, 8))
        d.rect(s, (230, 190, 70), (3, 11, 10, 2))
        d.line(s, (255, 130, 110), (5, 6), (5, 10))
    return outlined(s)


def make_weapon(name):
    s, d = new16(), pygame.draw
    if name == "sword":
        d.rect(s, (130, 85, 50), (2, 7, 4, 2))
        d.rect(s, (245, 205, 60), (5, 5, 2, 6))
        d.rect(s, (222, 228, 242), (7, 7, 8, 2))
        d.line(s, (255, 255, 255), (8, 7), (14, 7))
    elif name == "revolver":
        d.rect(s, (120, 124, 136), (4, 6, 5, 4))
        d.rect(s, (90, 94, 106), (8, 6, 7, 2))
        d.rect(s, (130, 85, 50), (4, 9, 3, 5))
        d.rect(s, (60, 60, 70), (6, 9, 2, 1))
    elif name == "shotgun":
        d.rect(s, (96, 100, 112), (4, 6, 12, 2))
        d.rect(s, (96, 100, 112), (4, 8, 10, 1))
        d.rect(s, (140, 92, 54), (0, 7, 5, 4))
        d.rect(s, (160, 108, 62), (8, 9, 4, 2))
    else:
        d.rect(s, (80, 84, 96), (3, 6, 9, 4))
        d.rect(s, (60, 62, 72), (12, 7, 4, 2))
        d.rect(s, (70, 72, 82), (6, 10, 2, 4))
        d.rect(s, (110, 74, 44), (3, 10, 2, 4))
    return outlined(s)


def noise_tile(base, dk, lt, rnd, n=18):
    s = pygame.Surface((16, 16))
    s.fill(base)
    for _ in range(n):
        s.set_at((rnd.randrange(16), rnd.randrange(16)), rnd.choice((dk, lt)))
    return s


def build_theme(th, rnd):
    d = pygame.draw
    out = {"floor": [], "path": [], "top": [], "front": []}
    if th == 0:                                              # лес
        for _ in range(4):
            s = noise_tile((112, 178, 68), (96, 158, 58), (138, 200, 84), rnd, 20)
            for _ in range(2):
                x, y = rnd.randrange(2, 14), rnd.randrange(3, 14)
                d.line(s, (84, 142, 52), (x, y), (x, y - 2))
                d.line(s, (84, 142, 52), (x - 1, y - 1), (x - 1, y - 2))
            out["floor"].append(s)
        for _ in range(2):
            s = noise_tile((184, 142, 96), (164, 124, 82), (200, 160, 112), rnd, 22)
            s.set_at((rnd.randrange(16), rnd.randrange(16)), (140, 130, 120))
            out["path"].append(s)
        for variant in range(5):
            front = variant >= 2
            s = noise_tile((84, 140, 54), (74, 126, 48), (96, 154, 62), rnd, 10)
            canopy, mid, hi, dk = (48, 108, 60), (66, 134, 74), (100, 172, 96), (34, 82, 50)
            if front:
                d.ellipse(s, dk, (0, 0, 16, 13))
                d.ellipse(s, canopy, (0, 0, 16, 11))
                d.rect(s, (112, 72, 44), (6, 11, 4, 5))
                d.rect(s, (84, 52, 34), (8, 11, 2, 5))
            else:
                d.rect(s, canopy, (0, 0, 16, 16))
            for _ in range(4):
                d.circle(s, mid, (rnd.randrange(2, 14), rnd.randrange(2, 9 if front else 14)), 3)
            for _ in range(3):
                d.circle(s, hi, (rnd.randrange(3, 13), rnd.randrange(2, 8 if front else 13)), 1)
            (out["front"] if front else out["top"]).append(s)
    elif th == 1:                                            # шахта
        for _ in range(4):
            s = noise_tile((124, 98, 80), (108, 84, 68), (140, 112, 92), rnd, 20)
            if rnd.random() < 0.4:
                x, y = rnd.randrange(2, 12), rnd.randrange(2, 12)
                d.line(s, (96, 74, 60), (x, y), (x + 3, y + 2))
            out["floor"].append(s)
        for _ in range(2):
            out["path"].append(noise_tile((134, 108, 88), (118, 94, 76), (150, 122, 100), rnd, 20))
        for _ in range(2):
            out["top"].append(noise_tile((74, 60, 58), (62, 50, 50), (88, 72, 68), rnd, 24))
        for _ in range(3):
            s = noise_tile((104, 82, 72), (90, 70, 62), (118, 94, 82), rnd, 16)
            d.rect(s, (136, 110, 94), (0, 0, 16, 3))
            d.rect(s, (74, 58, 52), (0, 12, 16, 4))
            x = rnd.randrange(3, 13)
            d.line(s, (70, 54, 48), (x, 4), (x + 1, 11))
            out["front"].append(s)
    else:                                                    # глубины
        for _ in range(4):
            out["floor"].append(noise_tile((76, 64, 100), (66, 54, 90), (90, 76, 116), rnd, 20))
        for _ in range(2):
            out["path"].append(noise_tile((84, 70, 108), (72, 60, 96), (98, 84, 124), rnd, 20))
        for _ in range(2):
            out["top"].append(noise_tile((42, 34, 62), (34, 28, 52), (54, 44, 76), rnd, 24))
        for i in range(3):
            s = noise_tile((62, 50, 88), (52, 42, 76), (74, 62, 102), rnd, 16)
            d.rect(s, (96, 82, 128), (0, 0, 16, 3))
            d.rect(s, (40, 32, 62), (0, 12, 16, 4))
            if i > 0:
                cx = rnd.randrange(4, 12)
                col = (100, 230, 240) if i == 1 else (240, 130, 200)
                d.polygon(s, col, [(cx, 3), (cx - 2, 10), (cx + 2, 10)])
                d.line(s, (255, 255, 255), (cx, 4), (cx, 8))
            out["front"].append(s)
    # лестница вниз
    st = new16()
    d.rect(st, (22, 16, 26), (2, 2, 12, 12))
    d.rect(st, (66, 48, 38), (2, 2, 12, 12), 1)
    d.line(st, (150, 105, 62), (5, 2), (5, 13))
    d.line(st, (150, 105, 62), (10, 2), (10, 13))
    for y in (4, 7, 10):
        d.line(st, (190, 140, 84), (5, y), (10, y))
    out["stairs"] = st
    return out


def make_decor(name):
    s, d = new16(), pygame.draw
    if name in ("flower_a", "flower_b"):
        col = (240, 120, 170) if name == "flower_a" else (250, 230, 90)
        d.line(s, (70, 130, 50), (8, 12), (8, 9))
        for x, y in ((7, 8), (9, 8), (8, 7), (8, 9)):
            s.set_at((x, y), col)
        s.set_at((8, 8), (255, 255, 255))
    elif name == "tuft":
        for x in (6, 8, 10):
            d.line(s, (70, 130, 50), (x, 12), (x - 1, 8))
    elif name == "mushroom":
        d.rect(s, (240, 230, 210), (7, 10, 2, 3))
        d.ellipse(s, (220, 70, 60), (5, 7, 6, 4))
        s.set_at((7, 8), (255, 255, 255))
    elif name == "pebbles":
        d.ellipse(s, (150, 146, 154), (4, 9, 4, 3))
        d.ellipse(s, (130, 126, 134), (9, 8, 3, 3))
    elif name in ("ore_blue", "ore_copper"):
        col = (110, 210, 240) if name == "ore_blue" else (240, 150, 70)
        d.ellipse(s, (120, 116, 124), (4, 8, 8, 5))
        for x, y in ((6, 9), (9, 10), (8, 8)):
            s.set_at((x, y), col)
    elif name in ("crystal_c", "crystal_p"):
        col = (110, 230, 245) if name == "crystal_c" else (240, 130, 210)
        d.polygon(s, col, [(8, 6), (6, 12), (10, 12)])
        d.line(s, (255, 255, 255), (8, 7), (8, 10))
    else:
        d.rect(s, (210, 220, 240), (7, 10, 2, 3))
        d.ellipse(s, (120, 210, 230), (5, 7, 6, 4))
        s.set_at((7, 8), (255, 255, 255))
    return s


def tone(f0, f1, dur, vol=0.5, noise=0.0, rate=22050):
    n = max(1, int(rate * dur))
    out, ph = [], 0.0
    for i in range(n):
        t = i / n
        ph += 2 * math.pi * (f0 + (f1 - f0) * t) / rate
        env = (1 - t) ** 1.6
        v = math.sin(ph) * (1 - noise) + random.uniform(-1, 1) * noise
        out.append(v * env * vol)
    return out


class Sfx:
    def __init__(self):
        self.snd = {}
        try:
            fmt = pygame.mixer.get_init()
            if not fmt or fmt[1] != -16:
                return
            self.rate, _, self.ch = fmt
            specs = {
                "sword": tone(500, 140, 0.13, 0.35, 0.5), "revolver": tone(220, 60, 0.18, 0.55, 0.6),
                "shotgun": tone(150, 40, 0.34, 0.7, 0.8), "smg": tone(300, 90, 0.07, 0.35, 0.6),
                "hit": tone(260, 120, 0.07, 0.4, 0.5), "kill": tone(400, 120, 0.2, 0.4, 0.3),
                "hurt": tone(200, 70, 0.25, 0.5, 0.3), "pickup": tone(700, 1100, 0.09, 0.3),
                "chest": tone(500, 1300, 0.35, 0.35), "dash": tone(300, 700, 0.12, 0.2, 0.7),
                "empty": tone(120, 100, 0.06, 0.25), "stairs": tone(500, 200, 0.4, 0.35),
                "crate": tone(180, 80, 0.12, 0.4, 0.7), "arrow": tone(800, 400, 0.08, 0.2, 0.3),
                "boss": tone(90, 50, 0.7, 0.6, 0.2), "slam": tone(100, 40, 0.3, 0.6, 0.5),
                "switch": tone(600, 800, 0.04, 0.2),
            }
            for k, samples in specs.items():
                data = array.array("h")
                for v in samples:
                    iv = int(max(-1.0, min(1.0, v)) * 26000)
                    data.append(iv)
                    if self.ch == 2:
                        data.append(iv)
                self.snd[k] = pygame.mixer.Sound(buffer=data.tobytes())
                self.snd[k].set_volume(0.5)
        except Exception:
            self.snd = {}

    def play(self, name):
        s = self.snd.get(name)
        if s:
            try:
                s.play()
            except Exception:
                pass


# ---------------------------------------------------------------- рендер
PARCH = (240, 210, 154)
PARCH_D = (218, 176, 116)
BROWN = (138, 82, 42)
BROWN_D = (88, 50, 28)
INK = (92, 50, 26)


class Renderer:
    def __init__(self, screen):
        self.screen = screen
        names = "segoeui,arial,dejavusans,liberationsans,freesans"
        self.f_s = pygame.font.SysFont(names, 15, bold=True)
        self.f_m = pygame.font.SysFont(names, 19, bold=True)
        self.f_b = pygame.font.SysFont(names, 24, bold=True)
        self.f_l = pygame.font.SysFont(names, 54, bold=True)
        rnd = random.Random(11)
        self.tiles = [build_theme(i, rnd) for i in range(3)]
        decor_names = ["flower_a", "flower_b", "tuft", "mushroom", "pebbles", "ore_blue", "ore_copper",
                       "crystal_c", "crystal_p", "glowshroom"]
        self.decor = {n: make_decor(n) for n in decor_names}
        self.barrel = make_barrel()
        self.chest_img = {False: make_chest(False), True: make_chest(True)}
        self.pk_img = {"coin": make_coin(), "apple": make_apple(),
                       "bullet": make_ammo("bullet"), "shell": make_ammo("shell")}
        self.weap = {n: make_weapon(n) for n in WEAPON_ORDER}
        self.weap_flip = {n: pygame.transform.flip(self.weap[n], False, True) for n in WEAPON_ORDER}
        self.slimes = [make_slime((112, 205, 92), (176, 238, 146), (62, 142, 62)),
                       make_slime((96, 164, 236), (166, 210, 250), (52, 102, 182)),
                       make_slime((226, 96, 136), (250, 164, 192), (152, 52, 92))]
        self.boss_img = pygame.transform.scale(
            make_slime((226, 96, 136), (250, 164, 192), (152, 52, 92), True), (32, 32))
        self.bats = [make_bat(0), make_bat(1)]
        self.skel = outlined(surf_from_rows(SKELETON))
        self.golem = make_golem()
        self.pl_cache = {}
        self.shadow = pygame.Surface((12, 5), pygame.SRCALPHA)
        pygame.draw.ellipse(self.shadow, (0, 0, 0, 80), (0, 0, 12, 5))
        self.world = pygame.Surface((VW, VH))
        self.up = pygame.Surface((VW * SCALE, VH * SCALE))
        self.vig = [self.make_vignette(a) for a in (120, 150, 185)]
        self.mm = pygame.Surface((MAP_W * 2, MAP_H * 2), pygame.SRCALPHA)
        self.cx = self.cy = 0.0
        self.last_depth = -1
        self.t = 0.0

    def make_vignette(self, amax):
        s = pygame.Surface((VW, VH), pygame.SRCALPHA)
        s.fill((0, 0, 0, amax))
        steps = 24
        for i in range(steps):
            f = i / (steps - 1)
            a = int(amax * (1 - f) ** 1.6)
            w, h = int(VW * (1.25 - f * 0.95)), int(VH * (1.25 - f * 0.95))
            pygame.draw.ellipse(s, (0, 0, 0, a), (VW // 2 - w // 2, VH // 2 - h // 2, w, h))
        return s

    def player_sprite(self, g):
        p = g.pl
        a = p.aim
        if abs(math.sin(a)) > abs(math.cos(a)):
            dirn, flip = ("down" if math.sin(a) > 0 else "up"), False
        else:
            dirn, flip = "side", math.cos(a) < 0
        frame = (int(p.walk * 8) % 2) if p.moving else 2
        key = (dirn, frame, p.helm, p.chest, flip)
        if key not in self.pl_cache:
            img = make_player(dirn, frame, p.helm, p.chest)
            if flip:
                img = pygame.transform.flip(img, True, False)
            self.pl_cache[key] = img
        return self.pl_cache[key]

    def text(self, s, font, color, x, y, center=False, outline=None):
        img = font.render(s, True, color)
        if center:
            x -= img.get_width() // 2
        if outline:
            sh = font.render(s, True, outline)
            for ox, oy in ((-2, 0), (2, 0), (0, -2), (0, 2), (2, 2)):
                self.screen.blit(sh, (x + ox, y + oy))
        self.screen.blit(img, (x, y))

    def frame(self, rect, fill=PARCH):
        r = pygame.Rect(rect)
        pygame.draw.rect(self.screen, BROWN_D, r, border_radius=7)
        pygame.draw.rect(self.screen, BROWN, r.inflate(-4, -4), border_radius=6)
        pygame.draw.rect(self.screen, fill, r.inflate(-10, -10), border_radius=4)

    @staticmethod
    def flashed(img, color=(170, 170, 170)):
        f = img.copy()
        f.fill(color + (0,), special_flags=pygame.BLEND_RGB_ADD)
        return f

    # ------------------------------------------------------------- мир
    def draw_world(self, g, dt):
        self.t += dt
        w = self.world
        p = g.pl
        th = g.theme
        tl = self.tiles[th]
        tx0 = p.x - VW / 2 + math.cos(p.aim) * 16
        ty0 = p.y - VH / 2 + math.sin(p.aim) * 16
        if self.last_depth != g.depth:
            self.cx, self.cy, self.last_depth = tx0, ty0, g.depth
        k = min(1.0, dt * 7)
        self.cx += (tx0 - self.cx) * k
        self.cy += (ty0 - self.cy) * k
        self.cx = max(0, min(self.cx, MAP_W * T - VW))
        self.cy = max(0, min(self.cy, MAP_H * T - VH))
        sx_, sy_ = 0.0, 0.0
        if g.shake > 0:
            m = min(1.0, g.shake * 3) * 2.5
            sx_, sy_ = random.uniform(-m, m), random.uniform(-m, m)
        cx, cy = int(self.cx + sx_), int(self.cy + sy_)
        self.cam = (cx, cy)
        w.fill(THEMES[th]["bg"])

        for ty in range(max(0, cy // T), min(MAP_H, cy // T + VH // T + 2)):
            for tx in range(max(0, cx // T), min(MAP_W, cx // T + VW // T + 2)):
                c = g.grid[ty][tx]
                px, py = tx * T - cx, ty * T - cy
                if c == WALL:
                    below = ty + 1 < MAP_H and g.grid[ty + 1][tx] != WALL
                    if below:
                        img = tl["front"][(tx * 7 + ty * 3) % len(tl["front"])]
                    else:
                        img = tl["top"][(tx + ty) % len(tl["top"])]
                    w.blit(img, (px, py))
                    continue
                if (tx, ty) in g.path:
                    w.blit(tl["path"][(tx + ty) % len(tl["path"])], (px, py))
                else:
                    w.blit(tl["floor"][(tx * 5 + ty * 11) % len(tl["floor"])], (px, py))
                dec = g.decor.get((tx, ty))
                if dec:
                    w.blit(self.decor[dec], (px, py))
                if c == STAIRS:
                    w.blit(tl["stairs"], (px, py))
                elif c == CRATE:
                    w.blit(self.shadow, (px + 2, py + 11))
                    w.blit(self.barrel, (px, py - 1))

        for pk in g.pickups:
            bob = int(math.sin(self.t * 5 + pk["x"]) * 1.5)
            px, py = int(pk["x"]) - cx, int(pk["y"]) - cy
            w.blit(self.shadow, (px - 6, py + 1))
            w.blit(self.pk_img[pk["kind"]], (px - 8, py - 11 + bob))

        for c in g.chests:
            px, py = int(c["x"]) - cx, int(c["y"]) - cy
            w.blit(self.shadow, (px - 6, py + 3))
            w.blit(self.chest_img[c["open"]], (px - 8, py - 10))
            if not c["open"] and int(self.t * 3) % 2 == 0:
                w.set_at((px + 5, py - 8), (255, 255, 200))

        # существа, сортировка по y
        ents = [(e.y, "e", e) for e in g.enemies] + [(p.y, "p", p)]
        ents.sort(key=lambda t: t[0])
        for _, kind, o in ents:
            if kind == "e":
                self.draw_enemy(w, o, cx, cy)
            else:
                self.draw_player(w, g, cx, cy)

        # снаряды
        for pr in g.projs:
            x, y = int(pr["x"]) - cx, int(pr["y"]) - cy
            if pr["kind"] == "arrow":
                ux, uy = norm(pr["vx"], pr["vy"])
                pygame.draw.line(w, (230, 220, 190), (x - ux * 4, y - uy * 4), (x + ux * 3, y + uy * 3), 1)
                w.set_at((int(x + ux * 3), int(y + uy * 3)), (255, 255, 255))
            elif pr["kind"] == "goo":
                pygame.draw.circle(w, (226, 100, 140), (x, y), 3)
                pygame.draw.circle(w, (255, 190, 210), (x - 1, y - 1), 1)
            else:
                ux, uy = norm(pr["vx"], pr["vy"])
                col = (255, 236, 150) if pr["kind"] == "bullet" else (255, 190, 90)
                pygame.draw.line(w, col, (x - ux * 3, y - uy * 3), (x, y), 2)

        for q in g.particles:
            sz = 2 if q["t"] < q["life"] * 0.6 else 1
            w.fill(q["color"], (int(q["x"]) - cx, int(q["y"]) - cy, sz, sz))

        w.blit(self.vig[th], (0, 0))
        pygame.transform.scale(w, (VW * SCALE, VH * SCALE), self.up)
        self.screen.blit(self.up, (0, 0))
        self.draw_overlay(g, cx, cy)
        self.draw_hud(g)

    def draw_enemy(self, w, e, cx, cy):
        sx, sy = int(e.x + e.ox_() if False else e.x) - cx, int(e.y) - cy
        warn = e.state in ("wind", "aim") and int(self.t * 14) % 2 == 0
        if e.kind in ("slime", "boss"):
            base = self.boss_img if e.kind == "boss" else self.slimes[e.var]
            size = 32 if e.kind == "boss" else 16
            if e.state == "hop":
                k = 1 - e.timer / (0.55 if e.kind == "boss" else 0.42)
                wf, hf = 1 - 0.18 * math.sin(k * math.pi), 1 + 0.28 * math.sin(k * math.pi)
            else:
                b = math.sin(e.t * 4 + e.phase) * 0.06
                wf, hf = 1 + b, 1 - b
            img = pygame.transform.scale(base, (max(1, int(size * wf)), max(1, int(size * hf))))
            if e.face < 0:
                img = pygame.transform.flip(img, True, False)
            lift = int(math.sin(min(1.0, max(0.0, 1 - e.timer / 0.42)) * math.pi) * 6) if e.state == "hop" else 0
            bottom = sy + (12 if e.kind == "boss" else 4)
            sw = 22 if e.kind == "boss" else 12
            w.blit(pygame.transform.scale(self.shadow, (sw, 5)), (sx - sw // 2, bottom - 3))
            if e.flash > 0:
                img = self.flashed(img)
            w.blit(img, (sx - img.get_width() // 2, bottom - img.get_height() - lift))
            top = bottom - img.get_height() - lift
        else:
            if e.kind == "bat":
                img = self.bats[int(self.t * 12 + e.phase) % 2]
                hover = int(math.sin(e.t * 5) * 2) - 3
            elif e.kind == "skeleton":
                img, hover = self.skel, 0
            else:
                img, hover = self.golem, 0
            if e.face < 0:
                img = pygame.transform.flip(img, True, False)
            if e.flash > 0:
                img = self.flashed(img)
            elif warn:
                img = self.flashed(img, (150, 20, 20))
            w.blit(self.shadow, (sx - 6, sy + 1))
            w.blit(img, (sx - 8, sy - 11 + hover))
            top = sy - 11 + hover
        if e.hp < e.maxhp and e.kind != "boss":
            bw = 12
            w.fill((50, 20, 24), (sx - bw // 2, top - 3, bw, 2))
            w.fill((235, 80, 70), (sx - bw // 2, top - 3, max(0, int(bw * e.hp / e.maxhp)), 2))

    def draw_player(self, w, g, cx, cy):
        p = g.pl
        sx, sy = int(p.x) - cx, int(p.y) - cy
        img = self.player_sprite(g)
        if p.flash > 0:
            img = self.flashed(img, (150, 20, 20))
        blink = p.inv > 0 and int(self.t * 16) % 2 == 0
        w.blit(self.shadow, (sx - 6, sy + 1))
        behind = math.sin(p.aim) < -0.3
        if behind:
            self.draw_weapon(w, g, sx, sy)
        if not blink:
            w.blit(img, (sx - 8, sy - 11))
        if not behind:
            self.draw_weapon(w, g, sx, sy)

    def draw_weapon(self, w, g, sx, sy):
        p = g.pl
        name = p.cur
        wp = WEAPONS[name]
        ang = p.aim
        off = 8.0
        if wp["kind"] == "melee":
            if g.swings:
                s = g.swings[-1]
                k = min(1.0, s["t"] / 0.18)
                ang = s["a"] + (-wp["arc"] / 2 + wp["arc"] * k)
                off = 11.0
                pts = []
                for i in range(8):
                    a = s["a"] - wp["arc"] / 2 + wp["arc"] * k * i / 7
                    pts.append((sx + math.cos(a) * 21, sy - 3 + math.sin(a) * 21))
                if len(pts) > 1:
                    pygame.draw.lines(w, (255, 255, 255), False, pts, 2)
            else:
                ang = p.aim + 0.6
                off = 7.0
        else:
            off = 8.0 - min(3.0, p.cd / wp["cd"] * 3.0)
        img = self.weap_flip[name] if math.cos(ang) < 0 else self.weap[name]
        img = pygame.transform.rotate(img, -math.degrees(ang))
        x = sx + math.cos(ang) * off
        y = sy - 3 + math.sin(ang) * off
        w.blit(img, (int(x - img.get_width() / 2), int(y - img.get_height() / 2)))

    # ----------------------------------------------- надписи и интерфейс
    def draw_overlay(self, g, cx, cy):
        for f in g.ftexts:
            font = self.f_b if f["big"] else self.f_m
            img = font.render(f["text"], True, f["color"])
            sh = font.render(f["text"], True, (40, 24, 20))
            a = 255 if f["t"] < 0.6 else int(255 * (1 - (f["t"] - 0.6) / 0.3))
            img.set_alpha(a)
            sh.set_alpha(a)
            x = int((f["x"] - cx) * SCALE) - img.get_width() // 2
            y = int((f["y"] - cy) * SCALE - f["t"] * 40)
            self.screen.blit(sh, (x + 2, y + 2))
            self.screen.blit(img, (x, y))
        for e in g.enemies:
            if e.kind == "boss" and e.awake:
                bw = 460
                x = (SW - bw) // 2
                self.frame((x - 8, 8, bw + 16, 34), PARCH_D)
                pygame.draw.rect(self.screen, (60, 30, 40), (x, 16, bw, 18))
                pygame.draw.rect(self.screen, (226, 96, 136), (x, 16, int(bw * max(0, e.hp) / e.maxhp), 18))
                self.text("Король слаймов", self.f_s, WHITE, SW // 2, 16, center=True, outline=(60, 30, 40))
        if g.banner > 0:
            a = min(1.0, g.banner)
            title = THEMES[g.theme]["name"]
            for txt, font, y, col in ((f"Этаж {g.depth}", self.f_l, 90, YELLOW),
                                      (title, self.f_b, 160, WHITE)):
                img = font.render(txt, True, col)
                sh = font.render(txt, True, BROWN_D)
                img.set_alpha(int(255 * a))
                sh.set_alpha(int(255 * a))
                x = SW // 2 - img.get_width() // 2
                for ox, oy in ((-3, 0), (3, 0), (0, -3), (0, 3), (3, 3)):
                    self.screen.blit(sh, (x + ox, y + oy))
                self.screen.blit(img, (x, y))
        for i, t in enumerate(reversed(g.toasts)):
            a = 1.0 if t["t"] < 4 else max(0.0, 5 - t["t"])
            img = self.f_m.render(t["text"], True, t["color"])
            sh = self.f_m.render(t["text"], True, (40, 24, 20))
            img.set_alpha(int(255 * a))
            sh.set_alpha(int(255 * a))
            y = VH * SCALE - 30 - i * 26
            self.screen.blit(sh, (14, y + 2))
            self.screen.blit(img, (12, y))
        self.draw_minimap(g)

    def draw_minimap(self, g):
        if g.mm_dirty:
            mm = self.mm
            mm.fill((0, 0, 0, 0))
            for y in range(MAP_H):
                row = g.explored[y]
                for x in range(MAP_W):
                    if row[x]:
                        c = g.grid[y][x]
                        col = (40, 30, 30, 170) if c == WALL else (90, 230, 240, 255) if c == STAIRS \
                            else (236, 214, 160, 200)
                        mm.fill(col, (x * 2, y * 2, 2, 2))
            g.mm_dirty = False
        x0, y0 = SW - MAP_W * 2 - 12, 10
        pygame.draw.rect(self.screen, (30, 20, 20), (x0 - 3, y0 - 3, MAP_W * 2 + 6, MAP_H * 2 + 6))
        self.screen.blit(self.mm, (x0, y0))
        pygame.draw.rect(self.screen, BROWN, (x0 - 3, y0 - 3, MAP_W * 2 + 6, MAP_H * 2 + 6), 2)
        for c in g.chests:
            tx, ty = int(c["x"] // T), int(c["y"] // T)
            if g.explored[ty][tx] and not c["open"]:
                self.screen.fill((255, 210, 60), (x0 + tx * 2 - 1, y0 + ty * 2 - 1, 4, 4))
        for e in g.enemies:
            tx, ty = int(e.x // T), int(e.y // T)
            if e.awake and g.explored[ty][tx]:
                self.screen.fill((235, 70, 70), (x0 + tx * 2, y0 + ty * 2, 3, 3))
        if int(self.t * 3) % 2 == 0:
            tx, ty = int(g.pl.x // T), int(g.pl.y // T)
            self.screen.fill((255, 255, 255), (x0 + tx * 2 - 1, y0 + ty * 2 - 1, 4, 4))

    def draw_hud(self, g):
        scr = self.screen
        p = g.pl
        y0 = VH * SCALE
        pygame.draw.rect(scr, BROWN_D, (0, y0, SW, HUD_H))
        pygame.draw.line(scr, BROWN, (0, y0), (SW, y0), 3)
        # здоровье
        self.frame((8, y0 + 5, 300, 54))
        pygame.draw.rect(scr, (110, 40, 40), (22, y0 + 14, 272, 18))
        pygame.draw.rect(scr, (214, 66, 60), (22, y0 + 14, int(272 * p.hp / p.max_hp), 18))
        pygame.draw.rect(scr, BROWN_D, (22, y0 + 14, 272, 18), 2)
        self.text(f"HP {p.hp}/{p.max_hp}", self.f_s, WHITE, 158, y0 + 15, center=True, outline=(70, 20, 20))
        self.text(f"Защита: {p.defense}  (-{int(p.reduction * 100)}% урона)", self.f_s, INK, 22, y0 + 36)
        # хотбар
        sw_ = 52
        x_start = SW // 2 - (sw_ * 4 + 12) // 2
        for i, name in enumerate(WEAPON_ORDER):
            x = x_start + i * (sw_ + 4)
            owned = name in p.weapons
            self.frame((x, y0 + 6, sw_, sw_), PARCH if owned else PARCH_D)
            if owned:
                img = pygame.transform.scale(self.weap[name], (32, 32))
                scr.blit(img, (x + 10, y0 + 14))
                a = WEAPONS[name]["ammo"]
                lab = "-" if a is None else str(p.ammo[a])
                col = INK if a is None or p.ammo[a] > 0 else RED
                self.text(lab, self.f_s, col, x + sw_ - 8 - len(lab) * 8, y0 + 44)
            self.text(str(i + 1), self.f_s, INK, x + 9, y0 + 9)
            if name == p.cur and owned:
                pygame.draw.rect(scr, (220, 64, 40), (x, y0 + 6, sw_, sw_), 3, border_radius=7)
        # правый блок
        self.frame((SW - 300, y0 + 5, 292, 54))
        scr.blit(pygame.transform.scale(self.pk_img["coin"], (32, 32)), (SW - 292, y0 + 12))
        self.text(str(p.coins), self.f_m, INK, SW - 256, y0 + 14)
        self.text(f"Этаж {g.depth}/{MAX_DEPTH}", self.f_m, INK, SW - 170, y0 + 14)
        ready = 1 - p.dash_cd / 0.85
        pygame.draw.rect(scr, PARCH_D, (SW - 282, y0 + 44, 264, 8))
        pygame.draw.rect(scr, (90, 190, 120) if ready >= 1 else (200, 160, 80),
                         (SW - 282, y0 + 44, int(264 * min(1, ready)), 8))
        pygame.draw.rect(scr, BROWN_D, (SW - 282, y0 + 44, 264, 8), 1)
        self.text("рывок", self.f_s, INK, SW - 282, y0 + 30)
        self.text(f"Убито: {g.kills}", self.f_s, INK, SW - 170, y0 + 32)
        if p.helm or p.chest:
            names = ", ".join(n for n in (HELM_NAMES[p.helm], CHEST_NAMES[p.chest]) if n)
            self.text(names, self.f_s, INK, 22, y0 - 20) if False else None

    def draw_cursor(self):
        x, y = pygame.mouse.get_pos()
        for col, wd in (((30, 20, 20), 4), ((255, 255, 255), 2)):
            pygame.draw.line(self.screen, col, (x - 11, y), (x - 4, y), wd)
            pygame.draw.line(self.screen, col, (x + 4, y), (x + 11, y), wd)
            pygame.draw.line(self.screen, col, (x, y - 11), (x, y - 4), wd)
            pygame.draw.line(self.screen, col, (x, y + 4), (x, y + 11), wd)

    # --------------------------------------------------------------- экраны
    def draw_title(self):
        scr = self.screen
        for y in range(0, 400, 4):
            c = 150 + int(y / 400 * 70)
            pygame.draw.rect(scr, (c - 40, c + 10, 245), (0, y, SW, 4))
        pygame.draw.ellipse(scr, (96, 168, 72), (-200, 380, SW + 400, 500))
        pygame.draw.ellipse(scr, (120, 190, 84), (300, 400, 900, 400))
        for tx, ty in ((80, 330), (180, 360), (800, 340), (880, 380)):
            pygame.draw.rect(scr, (110, 72, 44), (tx - 6, ty + 30, 12, 34))
            pygame.draw.circle(scr, (52, 112, 62), (tx, ty), 38)
            pygame.draw.circle(scr, (80, 150, 84), (tx - 10, ty - 10), 16)
        hero = pygame.transform.scale(make_player("down", 2, 0, 0), (96, 96))
        scr.blit(hero, (SW // 2 - 48, 360 + int(math.sin(self.t * 3) * 4)))
        self.t += 1 / 60
        self.text("Подземелья Долины", self.f_l, YELLOW, SW // 2, 60, center=True, outline=BROWN_D)
        self.text("экшен-рогалик", self.f_b, WHITE, SW // 2, 130, center=True, outline=BROWN_D)
        self.frame((SW // 2 - 330, 180, 660, 150))
        lines = ["WASD / стрелки - ходить          Мышь - прицел",
                 "Левая кнопка - удар мечом / выстрел",
                 "Пробел или Shift - рывок (неуязвимость)",
                 "1-4 / колесо мыши / Q - сменить оружие",
                 "Открывайте сундуки: дробовик, автомат, броня!"]
        for i, s in enumerate(lines):
            self.text(s, self.f_s, INK, SW // 2, 196 + i * 25, center=True)
        if int(self.t * 2) % 2 == 0:
            self.text("Нажмите Enter, чтобы начать", self.f_b, WHITE, SW // 2, 500, center=True, outline=BROWN_D)

    def draw_end(self, g, won):
        ov = pygame.Surface((SW, SH), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 150))
        self.screen.blit(ov, (0, 0))
        self.frame((SW // 2 - 240, 150, 480, 320))
        if won:
            self.text("ПОБЕДА!", self.f_l, (200, 130, 20), SW // 2, 165, center=True)
        else:
            self.text("Вы пали в бою", self.f_l, (180, 50, 40), SW // 2, 165, center=True)
        score = g.pl.coins + g.kills * 5 + (g.depth - 1) * 50 + (500 if won else 0)
        rows = [f"Этаж: {g.depth}", f"Убито врагов: {g.kills}", f"Золото: {g.pl.coins}", f"Счёт: {score}"]
        for i, s in enumerate(rows):
            self.text(s, self.f_b, INK, SW // 2, 250 + i * 34, center=True)
        self.text("R - заново      Esc - выход", self.f_m, INK, SW // 2, 410, center=True)


# ====================================================================
#                              ГЛАВНЫЙ ЦИКЛ
# ====================================================================
def main():
    try:
        pygame.mixer.pre_init(22050, -16, 1, 512)
    except Exception:
        pass
    pygame.init()
    try:
        screen = pygame.display.set_mode((SW, SH), pygame.SCALED | pygame.RESIZABLE)
    except Exception:
        screen = pygame.display.set_mode((SW, SH))
    pygame.display.set_caption("Подземелья Долины")
    pygame.mouse.set_visible(False)
    clock = pygame.time.Clock()
    r = Renderer(screen)
    sfx = Sfx()

    g, state = None, "title"
    while True:
        dt = clock.tick(60) / 1000.0
        mv = (0, 0)
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                pygame.quit()
                return
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pygame.quit()
                    return
                if state == "title" and e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    g, state = Game(), "play"
                elif state in ("dead", "win") and e.key == pygame.K_r:
                    g, state = Game(), "play"
                elif state == "play":
                    if e.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4):
                        g.select(e.key - pygame.K_1)
                    elif e.key == pygame.K_q:
                        g.cycle(1)
            if e.type == pygame.MOUSEWHEEL and state == "play":
                g.cycle(-1 if e.y > 0 else 1)

        if state == "play":
            k = pygame.key.get_pressed()
            mx = int(bool(k[pygame.K_d] or k[pygame.K_RIGHT])) - int(bool(k[pygame.K_a] or k[pygame.K_LEFT]))
            my = int(bool(k[pygame.K_s] or k[pygame.K_DOWN])) - int(bool(k[pygame.K_w] or k[pygame.K_UP]))
            mv = (mx, my)
            if k[pygame.K_SPACE] or k[pygame.K_LSHIFT]:
                g.dash(mv)
        if g is not None:
            mxs, mys = pygame.mouse.get_pos()
            cam = getattr(r, "cam", (0, 0))
            wx, wy = mxs / SCALE + cam[0], mys / SCALE + cam[1]
            aim = math.atan2(wy - (g.pl.y - 2), wx - g.pl.x)
            fire = state == "play" and pygame.mouse.get_pressed()[0]
            g.update(dt, mv, aim, fire)
            for name in set(g.ev):
                sfx.play(name)
            g.ev.clear()
            if state == "play":
                if not g.alive:
                    state = "dead"
                elif g.won:
                    state = "win"

        if state == "title":
            r.draw_title()
        else:
            r.draw_world(g, dt)
            if state == "dead":
                r.draw_end(g, False)
            elif state == "win":
                r.draw_end(g, True)
        r.draw_cursor()
        pygame.display.flip()


if __name__ == "__main__":
    main()
