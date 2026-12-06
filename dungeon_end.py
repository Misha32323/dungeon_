#!/usr/bin/env python3
import curses
import locale
import random

W, H = 64, 22
MAX_DEPTH = 5

# символ, название, hp, сила, опыт
MONSTERS = [
    ("r", "крыса", 3, 1, 2),
    ("g", "гоблин", 6, 2, 4),
    ("o", "орк", 10, 3, 7),
    ("T", "тролль", 16, 4, 12),
]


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


class Game:
    def __init__(self):
        self.depth = 1
        self.hp = self.max_hp = 20
        self.lvl = 1
        self.xp = 0
        self.log = ["Вы спускаетесь в подземелье..."]
        self.alive = True
        self.won = False
        self.new_level()

    # ---------- генерация ----------
    def new_level(self):
        self.grid = [["#"] * W for _ in range(H)]
        rooms = []
        for _ in range(80):
            w, h = random.randint(4, 10), random.randint(3, 6)
            x, y = random.randint(1, W - w - 2), random.randint(1, H - h - 2)
            if any(x <= r[0] + r[2] + 1 and r[0] <= x + w + 1 and
                   y <= r[1] + r[3] + 1 and r[1] <= y + h + 1 for r in rooms):
                continue
            for j in range(y, y + h):
                for i in range(x, x + w):
                    self.grid[j][i] = "."
            if rooms:
                self.corridor(self.center(rooms[-1]), self.center((x, y, w, h)))
            rooms.append((x, y, w, h))
            if len(rooms) >= 8:
                break

        self.px, self.py = self.center(rooms[0])
        sx, sy = self.center(rooms[-1])
        self.grid[sy][sx] = ">"

        self.monsters = {}
        self.items = {}
        for r in rooms[1:]:
            for _ in range(random.randint(0, 2)):
                pos = self.random_in(r)
                if pos not in self.monsters and self.grid[pos[1]][pos[0]] == ".":
                    top = min(self.depth, len(MONSTERS))
                    ch, name, hp, atk, xp = random.choice(MONSTERS[:top])
                    self.monsters[pos] = {"ch": ch, "name": name, "hp": hp,
                                          "atk": atk, "xp": xp}
        for r in rooms:
            if random.random() < 0.5:
                pos = self.random_in(r)
                if pos != (self.px, self.py) and self.grid[pos[1]][pos[0]] == "." \
                        and pos not in self.monsters:
                    self.items[pos] = "!"

        self.explored = [[False] * W for _ in range(H)]
        self.visible = set()
        self.update_fov()

    @staticmethod
    def center(r):
        return r[0] + r[2] // 2, r[1] + r[3] // 2

    @staticmethod
    def random_in(r):
        return random.randint(r[0], r[0] + r[2] - 1), random.randint(r[1], r[1] + r[3] - 1)

    def corridor(self, a, b):
        (x1, y1), (x2, y2) = a, b
        for x in range(min(x1, x2), max(x1, x2) + 1):
            self.grid[y1][x] = "." if self.grid[y1][x] == "#" else self.grid[y1][x]
        for y in range(min(y1, y2), max(y1, y2) + 1):
            self.grid[y][x2] = "." if self.grid[y][x2] == "#" else self.grid[y][x2]

    # ---------- поле зрения ----------
    def update_fov(self, radius=8):
        self.visible = set()
        for y in range(max(0, self.py - radius), min(H, self.py + radius + 1)):
            for x in range(max(0, self.px - radius), min(W, self.px + radius + 1)):
                if (x - self.px) ** 2 + (y - self.py) ** 2 > radius * radius:
                    continue
                for cx, cy in bresenham(self.px, self.py, x, y):
                    if (cx, cy) == (x, y):
                        self.visible.add((x, y))
                        self.explored[y][x] = True
                        break
                    if self.grid[cy][cx] == "#":
                        # стену саму видно, но за ней - нет
                        break
                else:
                    pass
        # стены, в которые упёрся луч, тоже видны
        for y in range(max(0, self.py - radius), min(H, self.py + radius + 1)):
            for x in range(max(0, self.px - radius), min(W, self.px + radius + 1)):
                if self.grid[y][x] != "#":
                    continue
                if (x - self.px) ** 2 + (y - self.py) ** 2 > radius * radius:
                    continue
                for cx, cy in bresenham(self.px, self.py, x, y):
                    if (cx, cy) == (x, y):
                        self.visible.add((x, y))
                        self.explored[y][x] = True
                        break
                    if self.grid[cy][cx] == "#":
                        break

    # ---------- ход игрока ----------
    def say(self, text):
        self.log.append(text)
        self.log = self.log[-4:]

    def player_atk(self):
        return 1 + self.lvl

    def move(self, dx, dy):
        nx, ny = self.px + dx, self.py + dy
        if not (0 <= nx < W and 0 <= ny < H) or self.grid[ny][nx] == "#":
            return False
        if (nx, ny) in self.monsters:
            m = self.monsters[(nx, ny)]
            dmg = random.randint(max(1, self.player_atk() - 1), self.player_atk() + 1)
            m["hp"] -= dmg
            if m["hp"] <= 0:
                del self.monsters[(nx, ny)]
                self.say(f"Вы убили: {m['name']} (+{m['xp']} опыта).")
                self.gain_xp(m["xp"])
            else:
                self.say(f"Вы бьёте: {m['name']} на {dmg}.")
        else:
            self.px, self.py = nx, ny
            if (nx, ny) in self.items:
                del self.items[(nx, ny)]
                heal = random.randint(6, 10)
                self.hp = min(self.max_hp, self.hp + heal)
                self.say(f"Вы выпили зелье: +{heal} HP.")
            if self.grid[ny][nx] == ">":
                if self.depth >= MAX_DEPTH:
                    self.won = True
                    return True
                self.depth += 1
                self.say(f"Вы спустились на уровень {self.depth}.")
                self.new_level()
                return True
        self.monsters_turn()
        self.update_fov()
        return True

    def gain_xp(self, amount):
        self.xp += amount
        while self.xp >= self.lvl * 8:
            self.xp -= self.lvl * 8
            self.lvl += 1
            self.max_hp += 5
            self.hp = min(self.max_hp, self.hp + 5)
            self.say(f"Новый уровень героя: {self.lvl}!")

    # ---------- ход монстров ----------
    def monsters_turn(self):
        for (x, y), m in list(self.monsters.items()):
            dx, dy = self.px - x, self.py - y
            dist = abs(dx) + abs(dy)
            if dist == 1:
                dmg = random.randint(1, m["atk"])
                self.hp -= dmg
                self.say(f"{m['name'].capitalize()} бьёт вас на {dmg}.")
                if self.hp <= 0:
                    self.alive = False
                    return
            elif dist <= 8 and (x, y) in self.visible:
                steps = []
                sx = (dx > 0) - (dx < 0)
                sy = (dy > 0) - (dy < 0)
                if abs(dx) >= abs(dy):
                    steps = [(sx, 0), (0, sy)]
                else:
                    steps = [(0, sy), (sx, 0)]
                for sx_, sy_ in steps:
                    if (sx_, sy_) == (0, 0):
                        continue
                    nx, ny = x + sx_, y + sy_
                    if self.grid[ny][nx] != "#" and (nx, ny) not in self.monsters \
                            and (nx, ny) != (self.px, self.py):
                        del self.monsters[(x, y)]
                        self.monsters[(nx, ny)] = m
                        break


# ---------- отрисовка ----------
def put(win, y, x, text, attr=0):
    try:
        win.addstr(y, x, text, attr)
    except curses.error:
        pass


def draw(win, g):
    win.erase()
    put(win, 0, 0, (g.log[-1] if g.log else "")[:W + 20])
    for y in range(H):
        for x in range(W):
            if not g.explored[y][x]:
                continue
            vis = (x, y) in g.visible
            ch = g.grid[y][x]
            attr = curses.color_pair(1) if vis else curses.A_DIM
            if ch == ">":
                attr = curses.color_pair(2) | curses.A_BOLD
            if vis and (x, y) in g.items:
                ch, attr = "!", curses.color_pair(3) | curses.A_BOLD
            if vis and (x, y) in g.monsters:
                ch, attr = g.monsters[(x, y)]["ch"], curses.color_pair(4) | curses.A_BOLD
            put(win, y + 1, x, ch, attr)
    put(win, g.py + 1, g.px, "@", curses.color_pair(5) | curses.A_BOLD)
    status = (f"Этаж {g.depth}/{MAX_DEPTH}   HP {g.hp}/{g.max_hp}   "
              f"Ур. {g.lvl}   Опыт {g.xp}/{g.lvl * 8}")
    put(win, H + 1, 0, status, curses.A_BOLD)
    for i, line in enumerate(g.log[-4:]):
        put(win, H + 2 + i, 0, line)
    win.refresh()


def end_screen(win, text):
    win.erase()
    put(win, 2, 2, text, curses.A_BOLD)
    put(win, 4, 2, "Нажмите любую клавишу...")
    win.refresh()
    win.getch()


KEYS = {
    curses.KEY_UP: (0, -1), ord("w"): (0, -1), ord("k"): (0, -1),
    curses.KEY_DOWN: (0, 1), ord("s"): (0, 1), ord("j"): (0, 1),
    curses.KEY_LEFT: (-1, 0), ord("a"): (-1, 0), ord("h"): (-1, 0),
    curses.KEY_RIGHT: (1, 0), ord("d"): (1, 0), ord("l"): (1, 0),
}


def main(win):
    curses.curs_set(0)
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_WHITE, -1)
    curses.init_pair(2, curses.COLOR_CYAN, -1)
    curses.init_pair(3, curses.COLOR_MAGENTA, -1)
    curses.init_pair(4, curses.COLOR_RED, -1)
    curses.init_pair(5, curses.COLOR_YELLOW, -1)
    g = Game()
    while True:
        draw(win, g)
        key = win.getch()
        if key in (ord("q"), 27):
            return
        if key in KEYS:
            g.move(*KEYS[key])
        if not g.alive:
            draw(win, g)
            end_screen(win, f"Вы погибли на этаже {g.depth}. Игра окончена.")
            return
        if g.won:
            end_screen(win, "Вы выбрались из подземелья. Победа!")
            return


if __name__ == "__main__":
    locale.setlocale(locale.LC_ALL, "")
    curses.wrapper(main)
