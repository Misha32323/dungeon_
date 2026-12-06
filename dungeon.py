#!/usr/bin/env python3
"""ПОДЗЕМЕЛЬЕ - графический рогалик на pygame.

Установка:  pip install pygame
Запуск:     python dungeon.py

Управление:
  WASD / стрелки / цифровой блок - ход (атака - идти на врага)
  Q E Z C        - ход по диагонали
  Пробел         - пропустить ход
  H (или F, 1)   - выпить зелье
  R              - начать заново (после конца игры)
  Esc            - выход
Все картинки рисуются кодом, внешние файлы не нужны.
"""
import math
import random
import sys
from collections import deque

import pygame

# ----------------------------------------------------------------- настройки
TILE = 32
VIEW_W, VIEW_H = 25, 18            # размер видимой области в клетках
MAP_W, MAP_H = 50, 34              # размер карты в клетках
PANEL_W = 224
LOG_H = 64
SCREEN_W = VIEW_W * TILE + PANEL_W
SCREEN_H = VIEW_H * TILE + LOG_H
FOV_R = 8
MAX_DEPTH = 6
MOVE_COOLDOWN = 0.11

WALL, FLOOR, STAIRS = 0, 1, 2
DIRS8 = [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)]

WHITE = (235, 235, 240)
RED = (235, 80, 80)
GREEN = (110, 220, 120)
YELLOW = (250, 215, 80)
BLUE = (110, 160, 255)
GRAY = (150, 150, 165)

MONSTER_TYPES = {
    #            название            hp  atk  xp  дальний  от  до  вес
    "rat":      ("крыса",             3,  1,   3, False,   1,  3,  5),
    "goblin":   ("гоблин",            7,  2,   6, False,   1,  5,  5),
    "skeleton": ("скелет-лучник",     8,  2,   9, True,    2,  6,  3),
    "orc":      ("орк",              14,  3,  14, False,   3,  6,  4),
    "demon":    ("Повелитель тьмы",  45,  5, 100, False,   99, 99, 0),
}


# ======================================================================
#                              ИГРОВАЯ ЛОГИКА
#                (здесь нет ничего, связанного с pygame)
# ======================================================================
def bresenham(x0, y0, x1, y1):
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    while True:
        yield x0, y0
        if (x0, y0) == (x1, y1):
            return
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


class Actor:
    """Объект на карте + данные для плавной анимации."""

    def __init__(self, x, y):
        self.x, self.y = x, y
        self.vx, self.vy = float(x), float(y)   # где он нарисован сейчас
        self.ox = self.oy = 0.0                 # смещение при ударе
        self.flash = 0.0
        self.face = 1
        self.phase = random.random() * 6.28

    def step_visual(self, dt):
        k = min(1.0, dt * 16)
        self.vx += (self.x - self.vx) * k
        self.vy += (self.y - self.vy) * k
        d = min(1.0, dt * 12)
        self.ox -= self.ox * d
        self.oy -= self.oy * d
        self.flash = max(0.0, self.flash - dt)

    def snap(self):
        self.vx, self.vy = float(self.x), float(self.y)
        self.ox = self.oy = 0.0


class Mob(Actor):
    def __init__(self, x, y, kind):
        super().__init__(x, y)
        name, hp, atk, xp, ranged = MONSTER_TYPES[kind][:5]
        self.kind, self.name = kind, name
        self.hp = self.maxhp = hp
        self.atk, self.xp, self.ranged = atk, xp, ranged
        self.awake = False


class Game:
    def __init__(self):
        self.depth = 0
        self.lvl = 1
        self.xp = 0
        self.max_hp = 30
        self.hp = 30
        self.weapon = 0
        self.armor = 0
        self.potions = 1
        self.gold = 0
        self.kills = 0
        self.turns = 0
        self.alive = True
        self.won = False
        self.msgs = []
        self.ftexts = []
        self.shots = []
        self.particles = []
        self.shake = 0.0
        self.banner = 0.0
        self.mm_dirty = True
        self.p = Actor(0, 0)
        self.new_level()
        self.log("Вы входите в подземелье. Найдите лестницу вниз!", GRAY)

    # ---- характеристики
    @property
    def atk(self):
        return 2 + (self.lvl - 1) // 2 + self.weapon

    @property
    def defense(self):
        return self.armor

    # ---- служебное
    def log(self, text, color=WHITE):
        self.msgs.append((text, color))
        self.msgs = self.msgs[-6:]

    def ftext(self, x, y, text, color=WHITE):
        self.ftexts.append({"x": x, "y": y, "text": text, "color": color, "t": 0.0})

    def burst(self, x, y, color, n=8):
        for _ in range(n):
            a = random.random() * 6.28
            s = random.uniform(1.0, 3.0)
            self.particles.append({"x": x + 0.5, "y": y + 0.5,
                                   "vx": math.cos(a) * s, "vy": math.sin(a) * s,
                                   "t": 0.0, "color": color})

    def mob_at(self, x, y):
        for m in self.mobs:
            if m.x == x and m.y == y:
                return m
        return None

    # ---- генерация уровня
    def new_level(self):
        self.depth += 1
        while not self.generate():
            pass
        self.p.x, self.p.y = self.start
        self.p.snap()
        self.explored = [[False] * MAP_W for _ in range(MAP_H)]
        self.compute_fov()
        self.banner = 2.5
        self.mm_dirty = True
        self.ftexts, self.shots = [], []

    @staticmethod
    def center(r):
        return r[0] + r[2] // 2, r[1] + r[3] // 2

    @staticmethod
    def tunnel(g, a, b):
        (x1, y1), (x2, y2) = a, b
        if random.random() < 0.5:
            for x in range(min(x1, x2), max(x1, x2) + 1):
                g[y1][x] = FLOOR
            for y in range(min(y1, y2), max(y1, y2) + 1):
                g[y][x2] = FLOOR
        else:
            for y in range(min(y1, y2), max(y1, y2) + 1):
                g[y][x1] = FLOOR
            for x in range(min(x1, x2), max(x1, x2) + 1):
                g[y2][x] = FLOOR

    def generate(self):
        g = [[WALL] * MAP_W for _ in range(MAP_H)]
        rooms = []
        for _ in range(250):
            w, h = random.randint(5, 11), random.randint(4, 7)
            x = random.randint(1, MAP_W - w - 2)
            y = random.randint(1, MAP_H - h - 2)
            if any(x <= r[0] + r[2] + 1 and r[0] <= x + w + 1 and
                   y <= r[1] + r[3] + 1 and r[1] <= y + h + 1 for r in rooms):
                continue
            for j in range(y, y + h):
                for i in range(x, x + w):
                    g[j][i] = FLOOR
            if rooms:
                self.tunnel(g, self.center(rooms[-1]), self.center((x, y, w, h)))
            rooms.append((x, y, w, h))
            if len(rooms) >= 11:
                break
        if len(rooms) < 6:
            return False
        for _ in range(3):                       # лишние коридоры - петли
            a, b = random.sample(rooms, 2)
            self.tunnel(g, self.center(a), self.center(b))

        self.grid, self.rooms = g, rooms
        self.start = self.center(rooms[0])
        sx0, sy0 = self.start
        far = max(rooms[1:], key=lambda r: abs(self.center(r)[0] - sx0) + abs(self.center(r)[1] - sy0))
        self.stairs_room = far
        taken = {self.start}

        def free_cell(room, min_dist=0):
            for _ in range(60):
                x = random.randint(room[0], room[0] + room[2] - 1)
                y = random.randint(room[1], room[1] + room[3] - 1)
                if (x, y) in taken or g[y][x] != FLOOR:
                    continue
                if max(abs(x - sx0), abs(y - sy0)) < min_dist:
                    continue
                taken.add((x, y))
                return x, y
            return None

        self.mobs = []
        self.items = {}

        cx, cy = self.center(far)
        if self.depth < MAX_DEPTH:
            g[cy][cx] = STAIRS
            taken.add((cx, cy))
        else:
            self.mobs.append(Mob(cx, cy, "demon"))
            taken.add((cx, cy))

        pool = [(k, t[7]) for k, t in MONSTER_TYPES.items() if t[5] <= self.depth <= t[6]]
        for room in rooms[1:]:
            n = random.choice([0, 1, 1, 2]) + (1 if self.depth >= 4 and random.random() < 0.4 else 0)
            for _ in range(n):
                cell = free_cell(room, min_dist=5)
                if cell and pool:
                    kind = random.choices([k for k, _ in pool], [w for _, w in pool])[0]
                    self.mobs.append(Mob(cell[0], cell[1], kind))

        def scatter(kind, count):
            for _ in range(count):
                cell = free_cell(random.choice(rooms))
                if cell:
                    self.items[cell] = kind

        scatter("potion", 2 if self.depth == 1 else random.randint(2, 3))
        scatter("gold", random.randint(4, 7))
        if self.depth in (2, 4, 6):
            scatter("sword", 1)
        if self.depth in (3, 5):
            scatter("armor", 1)
        if random.random() < 0.25:
            scatter(random.choice(["sword", "armor"]), 1)
        return True

    # ---- видимость
    def compute_fov(self):
        vis = set()
        px, py = self.p.x, self.p.y
        r = FOV_R
        for y in range(max(0, py - r), min(MAP_H, py + r + 1)):
            for x in range(max(0, px - r), min(MAP_W, px + r + 1)):
                if (x - px) ** 2 + (y - py) ** 2 > r * r:
                    continue
                ok = True
                for cx, cy in bresenham(px, py, x, y):
                    if (cx, cy) == (x, y):
                        break
                    if self.grid[cy][cx] == WALL:
                        ok = False
                        break
                if ok:
                    vis.add((x, y))
                    self.explored[y][x] = True
        self.visible = vis

    def bfs(self, limit=22):
        start = (self.p.x, self.p.y)
        dist = {start: 0}
        q = deque([start])
        while q:
            c = q.popleft()
            d = dist[c]
            if d >= limit:
                continue
            for dx, dy in DIRS8:
                n = (c[0] + dx, c[1] + dy)
                if n in dist or not (0 <= n[0] < MAP_W and 0 <= n[1] < MAP_H):
                    continue
                if self.grid[n[1]][n[0]] == WALL:
                    continue
                dist[n] = d + 1
                q.append(n)
        return dist

    # ---- действия игрока
    def try_move(self, dx, dy):
        if not self.alive or self.won:
            return False
        p = self.p
        nx, ny = p.x + dx, p.y + dy
        if not (0 <= nx < MAP_W and 0 <= ny < MAP_H) or self.grid[ny][nx] == WALL:
            return False
        if dx:
            p.face = 1 if dx > 0 else -1
        m = self.mob_at(nx, ny)
        if m:
            self.attack(m, dx, dy)
        else:
            p.x, p.y = nx, ny
            self.pickup()
            if self.grid[ny][nx] == STAIRS:
                self.log(f"Вы спускаетесь на этаж {self.depth + 1}.", BLUE)
                self.new_level()
                return True
        self.end_turn()
        return True

    def wait(self):
        if self.alive and not self.won:
            self.end_turn()

    def drink(self):
        if not self.alive or self.won:
            return False
        if self.potions <= 0:
            self.log("У вас нет зелий.", GRAY)
            return False
        if self.hp >= self.max_hp:
            self.log("Здоровье и так полное.", GRAY)
            return False
        self.potions -= 1
        heal = min(14, self.max_hp - self.hp)
        self.hp += heal
        self.ftext(self.p.x, self.p.y, f"+{heal}", GREEN)
        self.burst(self.p.x, self.p.y, GREEN, 10)
        self.log(f"Вы выпили зелье: +{heal} HP.", GREEN)
        self.end_turn()
        return True

    def pickup(self):
        p = self.p
        k = self.items.pop((p.x, p.y), None)
        if not k:
            return
        if k == "potion":
            if self.potions < 9:
                self.potions += 1
            self.log("Вы нашли зелье лечения. (H - выпить)", GREEN)
        elif k == "sword":
            self.weapon += 1
            self.ftext(p.x, p.y, "АТАКА +1", YELLOW)
            self.log("Вы нашли лучший меч! Атака +1.", YELLOW)
        elif k == "armor":
            self.armor += 1
            self.ftext(p.x, p.y, "ЗАЩИТА +1", BLUE)
            self.log("Вы нашли доспех! Защита +1.", BLUE)
        elif k == "gold":
            amt = random.randint(5, 15) * self.depth
            self.gold += amt
            self.ftext(p.x, p.y, f"+{amt}", YELLOW)
            self.log(f"Вы подобрали золото: {amt}.", YELLOW)

    def attack(self, m, dx, dy):
        p = self.p
        p.ox, p.oy = dx * 0.5, dy * 0.5
        dmg = random.randint(self.atk, self.atk + 2)
        crit = random.random() < 0.12
        if crit:
            dmg *= 2
        m.hp -= dmg
        m.flash = 0.15
        m.awake = True
        self.ftext(m.x, m.y, str(dmg), YELLOW if crit else WHITE)
        self.burst(m.x, m.y, RED, 4)
        if m.hp <= 0:
            self.mobs.remove(m)
            self.kills += 1
            self.burst(m.x, m.y, (200, 200, 210), 14)
            self.log(("Критический удар! " if crit else "") + f"Вы убили: {m.name}.", YELLOW if crit else WHITE)
            self.gain_xp(m.xp)
            if m.kind == "demon":
                self.won = True
                self.log("Повелитель тьмы повержен! Вы победили!", YELLOW)
        else:
            self.log(("Критический удар! " if crit else "") + f"Вы бьёте: {m.name} (-{dmg}).",
                     YELLOW if crit else WHITE)

    def gain_xp(self, amount):
        self.xp += amount
        self.ftext(self.p.x, self.p.y - 0.6, f"+{amount} оп.", BLUE)
        while self.xp >= self.lvl * 10:
            self.xp -= self.lvl * 10
            self.lvl += 1
            self.max_hp += 5
            self.hp = min(self.max_hp, self.hp + 10)
            self.ftext(self.p.x, self.p.y - 1.2, "НОВЫЙ УРОВЕНЬ!", YELLOW)
            self.log(f"Новый уровень героя: {self.lvl}! Макс. HP +5.", YELLOW)

    # ---- ход мира
    def end_turn(self):
        self.turns += 1
        self.compute_fov()
        self.monsters_turn()
        if self.hp <= 0 and self.alive:
            self.alive = False
            self.log("Вы погибли...", RED)
        elif self.turns % 8 == 0 and self.hp < self.max_hp:
            if not any(m.awake and (m.x, m.y) in self.visible for m in self.mobs):
                self.hp += 1
        self.mm_dirty = True

    def hurt_player(self, base_atk, who):
        dmg = max(0, random.randint(max(1, base_atk - 1), base_atk + 1) - self.defense)
        p = self.p
        if dmg == 0:
            self.ftext(p.x, p.y, "блок", GRAY)
            self.log(f"Доспех выдержал удар: {who}.", GRAY)
            return
        self.hp -= dmg
        p.flash = 0.2
        self.shake = 0.3
        self.ftext(p.x, p.y, f"-{dmg}", RED)
        self.burst(p.x, p.y, RED, 6)
        self.log(f"{who.capitalize()} ранит вас на {dmg}.", RED)

    def monsters_turn(self):
        p = self.p
        dist = self.bfs()
        occupied = {(m.x, m.y) for m in self.mobs}
        for m in list(self.mobs):
            if not self.alive:
                return
            cheb = max(abs(m.x - p.x), abs(m.y - p.y))
            if not m.awake:
                if (m.x, m.y) in self.visible:
                    m.awake = True
                    self.ftext(m.x, m.y, "!", RED)
                continue
            if m.x != p.x:
                m.face = 1 if p.x > m.x else -1
            if cheb == 1:
                m.ox, m.oy = (p.x - m.x) * 0.5, (p.y - m.y) * 0.5
                self.hurt_player(m.atk, m.name)
                continue
            if m.ranged and (m.x, m.y) in self.visible and cheb <= 6 and random.random() < 0.75:
                self.shots.append({"x0": m.x, "y0": m.y, "x1": p.x, "y1": p.y, "t": 0.0})
                if random.random() < 0.8:
                    self.hurt_player(m.atk, m.name)
                else:
                    self.log("Стрела пролетела мимо.", GRAY)
                continue
            d0 = dist.get((m.x, m.y))
            if d0 is None:
                continue
            best, bd = None, d0
            for dx, dy in DIRS8:
                n = (m.x + dx, m.y + dy)
                if n in dist and n not in occupied and n != (p.x, p.y) and dist[n] < bd:
                    best, bd = n, dist[n]
            if best:
                occupied.discard((m.x, m.y))
                occupied.add(best)
                m.x, m.y = best

    # ---- анимации
    def update(self, dt):
        self.p.step_visual(dt)
        for m in self.mobs:
            m.step_visual(dt)
        for f in self.ftexts:
            f["t"] += dt
        self.ftexts = [f for f in self.ftexts if f["t"] < 1.0]
        for s in self.shots:
            s["t"] += dt / 0.18
        self.shots = [s for s in self.shots if s["t"] < 1.0]
        for q in self.particles:
            q["t"] += dt
            q["x"] += q["vx"] * dt
            q["y"] += q["vy"] * dt
        self.particles = [q for q in self.particles if q["t"] < 0.5]
        self.shake = max(0.0, self.shake - dt)
        self.banner = max(0.0, self.banner - dt)


# ======================================================================
#                              ГРАФИКА
# ======================================================================
PAL = {
    "k": (22, 18, 28), "w": (240, 240, 240), "G": (170, 172, 185), "g": (110, 112, 125),
    "s": (240, 200, 160), "S": (195, 145, 105), "r": (225, 70, 70), "R": (150, 35, 45),
    "b": (70, 110, 210), "B": (35, 65, 150), "y": (245, 215, 70), "Y": (190, 150, 35),
    "n": (130, 85, 50), "N": (85, 55, 32), "l": (110, 200, 90), "L": (55, 135, 65),
    "p": (175, 95, 205), "O": (165, 105, 75),
}

HERO = [
    "................",
    ".....kkkkkk.....",
    "....kGGGGGGk....",
    "...kGGGGGGGGk...",
    "...kGssssssGk...",
    "...kGskssksGk...",
    "....kssssssk....",
    ".....kssssk.....",
    "...kbbbbbbbbk...",
    "..kGbbbbbbbbGk..",
    "..kssbbyybbssk..",
    "...kbbbbbbbbk...",
    "...kBBBBBBBBk...",
    "...kBBkkkkBBk...",
    "...knnk..knnk...",
    "...kkkk..kkkk...",
]
GOBLIN = [
    "................",
    "................",
    "..kk........kk..",
    ".kllk.kkkk.kllk.",
    "..kllkllllkllk..",
    "...kllllllllk...",
    "...klykllklyk...",
    "...kllkkkkllk...",
    "....kLLLLLLk....",
    "...knnnnnnnnk...",
    "..klknnNNnnklk..",
    "..kllknnnnkllk..",
    "...kkknnnnkkk...",
    "....kLLkkLLk....",
    "....kLLk.kLLk...",
    "....kkk..kkk....",
]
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
ORC = [
    "................",
    "....kkkkkkkk....",
    "...kOOOOOOOOk...",
    "..kOOOOOOOOOOk..",
    "..kOrkOOOOkrOk..",
    "..kOOOOOOOOOOk..",
    "..kOwOOOOOOwOk..",
    "...kOwkkkkwOk...",
    "...kkgggggkkk...",
    "..kOkggYYggkOk..",
    "..kOOkggggkOOk..",
    "..kOOkggggkOOk..",
    "...kkkggggkkk...",
    "...kOOOkkOOOk...",
    "...kOOOk.kOOOk..",
    "...kkkk..kkkk...",
]
DEMON = [
    "..kk........kk..",
    "..kRk......kRk..",
    "..kRRkkkkkkRRk..",
    "...kRRRRRRRRk...",
    "..kRRRRRRRRRRk..",
    "..kRyyRRRRyyRk..",
    "..kRykRRRRkyRk..",
    "..kRRRRRRRRRRk..",
    "...kRwRwwRwRk...",
    "..kRRkkkkkkRRk..",
    ".kRRRpppppRRRRk.",
    ".kRRkpppppkRRRk.",
    "..kk.kpppk.kk...",
    "....kRRkkRRk....",
    "....kRRk.kRRk...",
    "....kkk..kkk....",
]
POTION = [
    "................",
    "................",
    "......kkkk......",
    ".....kGGGGk.....",
    "......kGGk......",
    ".....kkGGkk.....",
    "....kRRRRRRk....",
    "...kRrrrrrrRk...",
    "...kRrwrrrrRk...",
    "...kRrrrrrrRk...",
    "...kRrrrrrrRk...",
    "....kRrrrrRk....",
    ".....kRRRRk.....",
    "......kkkk......",
    "................",
    "................",
]
ALL_ROWS = {"hero": HERO, "goblin": GOBLIN, "skeleton": SKELETON, "orc": ORC,
            "demon": DEMON, "potion": POTION}


def surf_from_rows(rows):
    assert len(rows) == 16 and all(len(r) == 16 for r in rows), "спрайт должен быть 16x16"
    s = pygame.Surface((16, 16), pygame.SRCALPHA)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            c = PAL.get(ch)
            if c:
                s.set_at((x, y), c)
    return s


def new16():
    return pygame.Surface((16, 16), pygame.SRCALPHA)


def make_rat():
    s, d, K = new16(), pygame.draw, PAL["k"]
    d.line(s, (220, 150, 160), (0, 12), (4, 10))
    d.ellipse(s, K, (3, 7, 9, 7))
    d.ellipse(s, (150, 118, 90), (4, 8, 7, 5))
    d.ellipse(s, K, (10, 7, 6, 6))
    d.ellipse(s, (165, 132, 100), (11, 8, 4, 4))
    d.circle(s, K, (11, 6), 2)
    d.circle(s, K, (14, 6), 2)
    s.set_at((11, 6), (240, 150, 160))
    s.set_at((14, 6), (240, 150, 160))
    s.set_at((14, 9), (230, 60, 60))
    s.set_at((15, 10), (240, 150, 160))
    s.set_at((5, 13), K)
    s.set_at((9, 13), K)
    return s


def make_sword():
    s, d, K = new16(), pygame.draw, PAL["k"]
    d.line(s, K, (4, 11), (13, 2), 4)
    d.line(s, K, (3, 8), (7, 12), 4)
    d.line(s, (215, 222, 238), (5, 10), (13, 2), 2)
    d.line(s, (245, 205, 60), (3, 8), (7, 12), 2)
    d.line(s, (130, 85, 50), (4, 11), (2, 13), 2)
    return s


def make_armor():
    s, d, K = new16(), pygame.draw, PAL["k"]
    pts = [(3, 2), (13, 2), (13, 8), (8, 14), (3, 8)]
    d.polygon(s, (70, 110, 210), pts)
    d.polygon(s, K, pts, 1)
    d.line(s, (245, 215, 70), (8, 4), (8, 11))
    d.line(s, (245, 215, 70), (5, 6), (11, 6))
    s.set_at((4, 3), (170, 200, 255))
    return s


def make_gold():
    s, d, K = new16(), pygame.draw, PAL["k"]
    d.circle(s, K, (6, 10), 4)
    d.circle(s, (245, 205, 50), (6, 10), 3)
    d.circle(s, K, (10, 7), 4)
    d.circle(s, (250, 220, 80), (10, 7), 3)
    s.set_at((9, 6), (255, 245, 170))
    s.set_at((5, 9), (255, 245, 170))
    return s


def make_stairs():
    s, d = pygame.Surface((16, 16)), pygame.draw
    s.fill((26, 22, 34))
    for i, c in enumerate([(165, 165, 180), (125, 125, 140), (85, 85, 100), (50, 50, 62)]):
        d.rect(s, c, (1 + i, 1 + i * 4, 14 - i * 2, 3))
        d.line(s, (25, 20, 32), (1 + i, 3 + i * 4), (14 - i, 3 + i * 4))
    return s


def make_floor(rnd):
    s, d = pygame.Surface((16, 16)), pygame.draw
    base = (54, 49, 64)
    s.fill(base)
    for _ in range(16):
        v = rnd.randint(-8, 10)
        s.set_at((rnd.randrange(16), rnd.randrange(16)), (base[0] + v, base[1] + v, base[2] + v))
    d.line(s, (45, 41, 55), (0, 15), (15, 15))
    d.line(s, (45, 41, 55), (15, 0), (15, 15))
    return s


def make_wall_face():
    s, d = pygame.Surface((16, 16)), pygame.draw
    s.fill((108, 90, 116))
    mortar = (66, 56, 78)
    for row in range(3):
        y = row * 5 + 4
        d.line(s, mortar, (0, y), (15, y))
        for x in range((row % 2) * 4, 16, 8):
            d.line(s, mortar, (x, row * 5), (x, row * 5 + 4))
    d.line(s, (140, 120, 148), (0, 0), (15, 0))
    return s


def make_wall_top(rnd):
    s = pygame.Surface((16, 16))
    s.fill((34, 30, 42))
    for _ in range(8):
        v = rnd.randint(-5, 6)
        s.set_at((rnd.randrange(16), rnd.randrange(16)), (34 + v, 30 + v, 42 + v))
    return s


def prep(s16, size, add):
    big = pygame.transform.scale(s16, (size, size))
    flash = big.copy()
    flash.fill(add + (0,), special_flags=pygame.BLEND_RGB_ADD)
    flip = lambda a: pygame.transform.flip(a, True, False)
    return {"n": (big, flip(big)), "f": (flash, flip(flash))}


class Renderer:
    def __init__(self, screen):
        self.screen = screen
        names = "segoeui,arial,dejavusans,liberationsans,freesans"
        self.f_s = pygame.font.SysFont(names, 16)
        self.f_m = pygame.font.SysFont(names, 19)
        self.f_b = pygame.font.SysFont(names, 22, bold=True)
        self.f_l = pygame.font.SysFont(names, 44, bold=True)
        rnd = random.Random(7)
        self.floors = [pygame.transform.scale(make_floor(rnd), (TILE, TILE)) for _ in range(4)]
        self.wall_face = pygame.transform.scale(make_wall_face(), (TILE, TILE))
        self.wall_tops = [pygame.transform.scale(make_wall_top(rnd), (TILE, TILE)) for _ in range(2)]
        self.stairs = pygame.transform.scale(make_stairs(), (TILE, TILE))

        white, red = (170, 170, 170), (150, 20, 20)
        self.spr = {
            "hero": prep(surf_from_rows(HERO), TILE, red),
            "goblin": prep(surf_from_rows(GOBLIN), TILE, white),
            "skeleton": prep(surf_from_rows(SKELETON), TILE, white),
            "orc": prep(surf_from_rows(ORC), TILE, white),
            "demon": prep(surf_from_rows(DEMON), 48, white),
            "rat": prep(make_rat(), TILE, white),
        }
        self.items = {
            "potion": pygame.transform.scale(surf_from_rows(POTION), (TILE, TILE)),
            "sword": pygame.transform.scale(make_sword(), (TILE, TILE)),
            "armor": pygame.transform.scale(make_armor(), (TILE, TILE)),
            "gold": pygame.transform.scale(make_gold(), (TILE, TILE)),
        }
        self.shadow = pygame.Surface((24, 8), pygame.SRCALPHA)
        pygame.draw.ellipse(self.shadow, (0, 0, 0, 90), (0, 0, 24, 8))
        self.dark = {}
        self.minimap = pygame.Surface((MAP_W * 4, MAP_H * 4))
        self.t = 0.0

    # ---- вспомогательное
    def darkness(self, a):
        a = min(190, int(a // 12) * 12)
        if a not in self.dark:
            s = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
            s.fill((0, 0, 0, a))
            self.dark[a] = s
        return self.dark[a]

    def text(self, s, font, color, x, y, center=False, shadow=True):
        img = font.render(s, True, color)
        if center:
            x -= img.get_width() // 2
        if shadow:
            sh = font.render(s, True, (0, 0, 0))
            self.screen.blit(sh, (x + 1, y + 1))
        self.screen.blit(img, (x, y))
        return img

    def bar(self, x, y, w, h, frac, color, label):
        pygame.draw.rect(self.screen, (45, 36, 52), (x, y, w, h))
        pygame.draw.rect(self.screen, color, (x, y, int(w * max(0.0, min(1.0, frac))), h))
        pygame.draw.rect(self.screen, (10, 8, 14), (x, y, w, h), 2)
        self.text(label, self.f_s, WHITE, x + w // 2, y + 1, center=True)

    def camera(self, g):
        cx = g.p.vx * TILE + TILE / 2 - VIEW_W * TILE / 2
        cy = g.p.vy * TILE + TILE / 2 - VIEW_H * TILE / 2
        cx = max(0, min(cx, MAP_W * TILE - VIEW_W * TILE))
        cy = max(0, min(cy, MAP_H * TILE - VIEW_H * TILE))
        if g.shake > 0:
            m = min(1.0, g.shake * 4) * 5
            cx += random.uniform(-m, m)
            cy += random.uniform(-m, m)
        return int(round(cx)), int(round(cy))

    # ---- основная отрисовка
    def draw_game(self, g, dt):
        self.t += dt
        scr = self.screen
        scr.fill((0, 0, 0))
        cam_x, cam_y = self.camera(g)
        view = pygame.Rect(0, 0, VIEW_W * TILE, VIEW_H * TILE)
        scr.set_clip(view)

        px, py = g.p.x, g.p.y
        x0, y0 = cam_x // TILE, cam_y // TILE
        for ty in range(max(0, y0), min(MAP_H, y0 + VIEW_H + 2)):
            for tx in range(max(0, x0), min(MAP_W, x0 + VIEW_W + 2)):
                if not g.explored[ty][tx]:
                    continue
                sx, sy = tx * TILE - cam_x, ty * TILE - cam_y
                c = g.grid[ty][tx]
                if c == WALL:
                    below = ty + 1 < MAP_H and g.grid[ty + 1][tx] != WALL
                    img = self.wall_face if below else self.wall_tops[(tx + ty) % 2]
                elif c == STAIRS:
                    img = self.stairs
                else:
                    img = self.floors[(tx * 31 + ty * 17) % 4]
                scr.blit(img, (sx, sy))
                if (tx, ty) in g.visible:
                    d = math.hypot(tx - px, ty - py)
                    a = (d - 1.5) * 24
                else:
                    a = 190
                if a > 6:
                    scr.blit(self.darkness(a), (sx, sy))

        # предметы
        for (ix, iy), kind in g.items.items():
            if (ix, iy) in g.visible:
                bob = int(math.sin(self.t * 3 + ix * 1.7 + iy) * 2)
                scr.blit(self.items[kind], (ix * TILE - cam_x, iy * TILE - cam_y + bob))

        # существа (по порядку сверху вниз)
        actors = [m for m in g.mobs if (m.x, m.y) in g.visible]
        actors.append(g.p)
        actors.sort(key=lambda a: a.vy)
        for a in actors:
            kind = "hero" if a is g.p else a.kind
            sprite = self.spr[kind]["f" if a.flash > 0 else "n"][0 if a.face >= 0 else 1]
            w, h = sprite.get_size()
            sx = int(round((a.vx + a.ox) * TILE)) - cam_x - (w - TILE) // 2
            sy = int(round((a.vy + a.oy) * TILE)) - cam_y - (h - TILE)
            hop = int(abs(math.sin(self.t * 3 + a.phase)) * 2)
            scr.blit(self.shadow, (sx + (w - 24) // 2, sy + h - 8))
            scr.blit(sprite, (sx, sy - hop))
            if a is not g.p and a.hp < a.maxhp:
                bw = w - 6
                pygame.draw.rect(scr, (30, 10, 14), (sx + 3, sy - hop - 5, bw, 4))
                pygame.draw.rect(scr, RED, (sx + 3, sy - hop - 5, int(bw * a.hp / a.maxhp), 4))

        # стрелы
        for s in g.shots:
            t = s["t"]
            x = (s["x0"] + (s["x1"] - s["x0"]) * t) * TILE + TILE / 2 - cam_x
            y = (s["y0"] + (s["y1"] - s["y0"]) * t) * TILE + TILE / 2 - cam_y
            ddx, ddy = s["x1"] - s["x0"], s["y1"] - s["y0"]
            ln = math.hypot(ddx, ddy) or 1
            pygame.draw.line(scr, (235, 225, 180), (x - ddx / ln * 8, y - ddy / ln * 8), (x, y), 2)

        # частицы
        for q in g.particles:
            size = max(1, int(4 * (1 - q["t"] / 0.5)))
            pygame.draw.rect(scr, q["color"], (int(q["x"] * TILE - cam_x), int(q["y"] * TILE - cam_y), size, size))

        # всплывающие числа
        for f in g.ftexts:
            img = self.f_m.render(f["text"], True, f["color"])
            sh = self.f_m.render(f["text"], True, (0, 0, 0))
            alpha = 255 if f["t"] < 0.7 else int(255 * (1 - (f["t"] - 0.7) / 0.3))
            img.set_alpha(alpha)
            sh.set_alpha(alpha)
            x = f["x"] * TILE - cam_x + TILE // 2 - img.get_width() // 2
            y = f["y"] * TILE - cam_y - f["t"] * 30
            scr.blit(sh, (x + 1, y + 1))
            scr.blit(img, (x, y))

        # красная вспышка по краям при уроне
        if g.p.flash > 0:
            ov = pygame.Surface(view.size, pygame.SRCALPHA)
            ov.fill((200, 0, 0, int(90 * g.p.flash / 0.2)))
            scr.blit(ov, (0, 0))

        # заголовок этажа
        if g.banner > 0:
            title = f"Этаж {g.depth}" + (" - логово демона" if g.depth == MAX_DEPTH else "")
            img = self.f_l.render(title, True, WHITE)
            img.set_alpha(int(255 * min(1.0, g.banner)))
            scr.blit(img, (view.centerx - img.get_width() // 2, 70))
        scr.set_clip(None)

        self.draw_log(g)
        self.draw_panel(g)

    def draw_log(self, g):
        y0 = VIEW_H * TILE
        pygame.draw.rect(self.screen, (16, 13, 22), (0, y0, VIEW_W * TILE, LOG_H))
        pygame.draw.line(self.screen, (70, 60, 85), (0, y0), (VIEW_W * TILE, y0), 2)
        last = g.msgs[-3:]
        for i, (txt, col) in enumerate(last):
            fade = 0.45 + 0.55 * (i + 1) / len(last)
            c = tuple(int(v * fade) for v in col)
            self.text(txt, self.f_s, c, 10, y0 + 6 + i * 19, shadow=False)

    def draw_panel(self, g):
        scr = self.screen
        x = VIEW_W * TILE
        pygame.draw.rect(scr, (24, 20, 32), (x, 0, PANEL_W, SCREEN_H))
        pygame.draw.line(scr, (70, 60, 85), (x, 0), (x, SCREEN_H), 2)
        x += 12
        w = PANEL_W - 24
        self.text(f"Этаж {g.depth} / {MAX_DEPTH}", self.f_b, YELLOW, x, 8)
        self.bar(x, 40, w, 20, g.hp / g.max_hp, (190, 40, 50), f"HP {max(0, g.hp)}/{g.max_hp}")
        self.bar(x, 68, w, 16, g.xp / (g.lvl * 10), (70, 110, 220), f"Ур. {g.lvl}   опыт {g.xp}/{g.lvl * 10}")
        self.text(f"Атака:  {g.atk}-{g.atk + 2}", self.f_m, WHITE, x, 96)
        self.text(f"Защита: {g.defense}", self.f_m, WHITE, x, 120)
        self.text(f"Золото: {g.gold}", self.f_m, YELLOW, x, 144)
        scr.blit(self.items["potion"], (x - 4, 164))
        self.text(f"x {g.potions}   [H]", self.f_m, GREEN if g.potions else GRAY, x + 32, 170)
        self.draw_minimap(g, x, 208)
        help_lines = ["WASD/стрелки - ход", "Q E Z C - по диагонали",
                      "Пробел - ждать", "H - выпить зелье",
                      "Идите на врага,", "чтобы атаковать", "Esc - выход"]
        for i, line in enumerate(help_lines):
            self.text(line, self.f_s, GRAY, x, 360 + i * 20, shadow=False)
        for i, (c, label) in enumerate([((90, 220, 230), "лестница вниз"),
                                         ((235, 70, 70), "враг"),
                                         ((255, 255, 255), "вы")]):
            pygame.draw.rect(scr, c, (x, 515 + i * 20, 8, 8))
            self.text(label, self.f_s, GRAY, x + 16, 511 + i * 20, shadow=False)

    def draw_minimap(self, g, x, y):
        mm = self.minimap
        if g.mm_dirty:
            mm.fill((10, 8, 14))
            for ty in range(MAP_H):
                row = g.explored[ty]
                for tx in range(MAP_W):
                    if row[tx]:
                        c = g.grid[ty][tx]
                        col = (45, 40, 58) if c == WALL else (95, 90, 120) if c == FLOOR else (90, 220, 230)
                        mm.fill(col, (tx * 4, ty * 4, 4, 4))
            g.mm_dirty = False
        self.screen.blit(mm, (x, y))
        pygame.draw.rect(self.screen, (70, 60, 85), (x - 1, y - 1, MAP_W * 4 + 2, MAP_H * 4 + 2), 1)
        for m in g.mobs:
            if (m.x, m.y) in g.visible:
                pygame.draw.rect(self.screen, (235, 70, 70), (x + m.x * 4, y + m.y * 4, 4, 4))
        if int(self.t * 3) % 2 == 0:
            pygame.draw.rect(self.screen, (255, 255, 255), (x + g.p.x * 4, y + g.p.y * 4, 4, 4))

    # ---- экраны
    def draw_title(self):
        scr = self.screen
        scr.fill((14, 11, 20))
        hero = pygame.transform.scale(surf_from_rows(HERO), (112, 112))
        scr.blit(hero, (SCREEN_W // 2 - 56, 70))
        self.text("ПОДЗЕМЕЛЬЕ", self.f_l, YELLOW, SCREEN_W // 2, 200, center=True)
        self.text("Спуститесь на 6 этажей и победите Повелителя тьмы", self.f_m, WHITE,
                  SCREEN_W // 2, 262, center=True)
        lines = ["WASD / стрелки - ходить, идти на врага - атаковать",
                 "Q E Z C - ходить по диагонали,  Пробел - пропустить ход",
                 "H - выпить зелье,  Esc - выход",
                 "Подбирайте мечи, доспехи, зелья и золото. Враги просыпаются, когда видят вас."]
        for i, s in enumerate(lines):
            self.text(s, self.f_s, GRAY, SCREEN_W // 2, 320 + i * 26, center=True)
        if int(pygame.time.get_ticks() / 500) % 2 == 0:
            self.text("Нажмите Enter, чтобы начать", self.f_b, GREEN, SCREEN_W // 2, 470, center=True)

    def draw_end(self, g, won):
        ov = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 170))
        self.screen.blit(ov, (0, 0))
        cx = VIEW_W * TILE // 2
        if won:
            self.text("ПОБЕДА!", self.f_l, YELLOW, cx, 150, center=True)
        else:
            self.text("ВЫ ПОГИБЛИ", self.f_l, RED, cx, 150, center=True)
        score = g.gold + g.kills * 5 + (g.depth - 1) * 50 + (500 if won else 0)
        rows = [f"Этаж: {g.depth}", f"Убито врагов: {g.kills}", f"Золото: {g.gold}",
                f"Ходов: {g.turns}", f"Счёт: {score}"]
        for i, s in enumerate(rows):
            self.text(s, self.f_m, WHITE, cx, 240 + i * 30, center=True)
        self.text("R - играть заново     Esc - выход", self.f_b, GREEN, cx, 440, center=True)


# ======================================================================
#                              ГЛАВНЫЙ ЦИКЛ
# ======================================================================
def main():
    pygame.init()
    try:
        screen = pygame.display.set_mode((SCREEN_W, SCREEN_H), pygame.SCALED | pygame.RESIZABLE)
    except Exception:
        screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
    pygame.display.set_caption("Подземелье")
    clock = pygame.time.Clock()
    r = Renderer(screen)

    K = pygame
    keymap = {
        K.K_UP: (0, -1), K.K_w: (0, -1), K.K_KP8: (0, -1),
        K.K_DOWN: (0, 1), K.K_s: (0, 1), K.K_KP2: (0, 1),
        K.K_LEFT: (-1, 0), K.K_a: (-1, 0), K.K_KP4: (-1, 0),
        K.K_RIGHT: (1, 0), K.K_d: (1, 0), K.K_KP6: (1, 0),
        K.K_q: (-1, -1), K.K_KP7: (-1, -1),
        K.K_e: (1, -1), K.K_KP9: (1, -1),
        K.K_z: (-1, 1), K.K_KP1: (-1, 1),
        K.K_c: (1, 1), K.K_KP3: (1, 1),
    }

    g, state = None, "title"
    last_move, clock_t = 0.0, 0.0
    while True:
        dt = min(clock.tick(60) / 1000.0, 0.05)
        clock_t += dt
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                pygame.quit()
                return
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pygame.quit()
                    return
                if state == "title":
                    if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        g, state = Game(), "play"
                elif state == "play":
                    if e.key == pygame.K_SPACE:
                        g.wait()
                    elif e.key in (pygame.K_h, pygame.K_f, pygame.K_1):
                        g.drink()
                elif e.key == pygame.K_r:
                    g, state = Game(), "play"

        if state == "play":
            pressed = pygame.key.get_pressed()
            sx = sy = 0
            for key, (dx, dy) in keymap.items():
                if pressed[key]:
                    sx += dx
                    sy += dy
            sx = (sx > 0) - (sx < 0)
            sy = (sy > 0) - (sy < 0)
            if (sx or sy) and clock_t - last_move >= MOVE_COOLDOWN:
                if g.try_move(sx, sy):
                    last_move = clock_t

        if g is not None:
            g.update(dt)
            if state == "play":
                if not g.alive:
                    state = "dead"
                elif g.won:
                    state = "win"

        if state == "title":
            r.draw_title()
        else:
            r.draw_game(g, dt)
            if state == "dead":
                r.draw_end(g, False)
            elif state == "win":
                r.draw_end(g, True)
        pygame.display.flip()


if __name__ == "__main__":
    main()
