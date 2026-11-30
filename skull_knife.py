#!/usr/bin/env python3
"""Skull Knife - a first-person shooter built with Ursina (Python + Panda3D).

Screens: main menu (pick a map), playing (waves of enemies), pause, game over.
The best score is saved to SkullKnife_highscore.json in the player's home folder.
"""
import json
import math
import os
import random
import sys

from ursina import (Audio, Button, Entity, Text, Ursina, Vec2, Vec3, application, camera, color,
                    destroy, held_keys, mouse, raycast, time, window)
from ursina.prefabs.first_person_controller import FirstPersonController

TITLE = "Skull Knife"
EYE = 1.65          # eye height in metres
MAG = 30
RESERVE = 90
WAVE_BREAK = 4.0    # seconds between waves

MAPS = {
    "Warehouse": dict(arena=50, cover=34, seed=1337),
    "Open Yard": dict(arena=70, cover=20, seed=4242),
}

RED = color.rgb32(155, 44, 44)
RED_HIT = color.rgb32(255, 176, 176)
SKIN = color.rgb32(232, 220, 196)
GUN_COL = color.rgb32(29, 31, 36)
STEEL = color.rgb32(201, 209, 217)
WOOD = color.rgb32(58, 42, 26)
WALL_COL = color.rgb32(58, 63, 74)
COVER_COLS = [color.rgb32(90, 74, 58), color.rgb32(74, 90, 74), color.rgb32(74, 74, 94), color.rgb32(106, 82, 64)]


def base_dir():
    # when packaged with PyInstaller, bundled files live in sys._MEIPASS
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def asset(name):
    return os.path.join(base_dir(), "assets", name + ".wav")


def highscore_file():
    return os.path.join(os.path.expanduser("~"), "SkullKnife_highscore.json")


def load_best():
    try:
        with open(highscore_file(), encoding="utf-8") as f:
            return int(json.load(f).get("best", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        return 0


def save_best(score):
    if score <= load_best():
        return
    try:
        with open(highscore_file(), "w", encoding="utf-8") as f:
            json.dump({"best": score}, f)
    except OSError:
        pass   # saving is optional; never crash the game over it


app = Ursina(title=TITLE)
window.color = color.rgb32(11, 13, 18)
window.fps_counter.enabled = False
window.entity_counter.enabled = False
window.collider_counter.enabled = False
window.exit_button.visible = False

# ---------- sound ----------
SOUNDS = {}


def load_sounds():
    for name in ("shot", "knife", "reload", "hurt", "enemy_shot", "death", "wave"):
        try:
            SOUNDS[name] = Audio(asset(name), autoplay=False, auto_destroy=False)
        except Exception as ex:      # no audio device or missing file: the game still runs silently
            print("sound unavailable:", name, ex)


def play(name, volume=1.0):
    snd = SOUNDS.get(name)
    if snd is None:
        return
    try:
        snd.volume = volume
        snd.play()
    except Exception:
        pass


load_sounds()

# ---------- map ----------
ARENA = 50
COVER = []      # footprints (x0, x1, z0, z1) of cover blocks, used to find free spawn spots
world = []      # entities of the current map; destroyed when the map is unloaded
enemies = []    # live Enemy objects of the current wave
ENEMY_PARTS = []


def add(e):
    world.append(e)
    return e


def block(x, z, w, d, h, col):
    return add(Entity(model='cube', position=(x, h / 2, z), scale=(w, h, d), color=col, collider='box'))


def build_map(name):
    global ARENA
    cfg = MAPS[name]
    ARENA = cfg["arena"]
    COVER.clear()
    # 1 m thick floor (top at y=0): a thin collider lets a player fall through on a slow frame
    add(Entity(model='cube', position=(0, -0.5, 0), scale=(ARENA * 2, 1, ARENA * 2),
               color=color.rgb32(43, 47, 56), collider='box'))
    block(0, -ARENA, ARENA * 2, 1, 4, WALL_COL)
    block(0, ARENA, ARENA * 2, 1, 4, WALL_COL)
    block(-ARENA, 0, 1, ARENA * 2, 4, WALL_COL)
    block(ARENA, 0, 1, ARENA * 2, 4, WALL_COL)

    rng = random.Random(cfg["seed"])    # fixed seed: the same layout every time the map loads
    placed = tries = 0
    while placed < cfg["cover"] and tries < 1000:
        tries += 1
        x = (rng.random() - 0.5) * (ARENA * 2 - 10)
        z = (rng.random() - 0.5) * (ARENA * 2 - 10)
        w = 1.2 + rng.random() * 2.2
        d = 1.2 + rng.random() * 2.2
        h = 0.8 + rng.random() * 2.4
        if math.hypot(x, z) < 8:
            continue                    # keep the spawn area clear
        block(x, z, w, d, h, COVER_COLS[placed % len(COVER_COLS)])
        COVER.append((x - w / 2, x + w / 2, z - d / 2, z + d / 2))
        placed += 1


def clear_world():
    for en in enemies:
        en.destroy()
    enemies.clear()
    ENEMY_PARTS.clear()
    for e in world:
        destroy(e)
    world.clear()
    COVER.clear()


def free_spot(min_dist=0.0, from_pos=None, margin=1.0):
    for _ in range(300):
        x = (random.random() * 2 - 1) * (ARENA - 4)
        z = (random.random() * 2 - 1) * (ARENA - 4)
        if from_pos is not None and math.hypot(x - from_pos.x, z - from_pos.z) < min_dist:
            continue
        if any(x0 - margin < x < x1 + margin and z0 - margin < z < z1 + margin for x0, x1, z0, z1 in COVER):
            continue
        return Vec3(x, 0, z)
    return Vec3(0, 0, 0)


# ---------- player ----------
# One first-person controller lives for the whole program. In menus it is frozen
# (no speed, no jump, no mouse look) so the map stays visible behind the screens.
class DtClamp(Entity):
    """Created before the player, so it runs first each frame. Caps the frame time so
    physics cannot tunnel through the floor after a slow frame (common on weak PCs)."""
    def update(self):
        time.dt = min(time.dt, 0.05)


DtClamp()
player = FirstPersonController(position=(0, 1, 0), speed=0, jump_height=0, height=EYE)
player.mouse_sensitivity = Vec2(0, 0)
camera.fov = 75

gun_parts = [
    Entity(parent=camera, model='cube', color=GUN_COL, scale=(0.11, 0.14, 0.42), position=(0.24, -0.22, 0.45)),
    Entity(parent=camera, model='cube', color=GUN_COL, scale=(0.05, 0.05, 0.22), position=(0.24, -0.19, 0.62)),
    Entity(parent=camera, model='cube', color=GUN_COL, scale=(0.08, 0.16, 0.08), position=(0.24, -0.36, 0.33)),
]
knife_parts = [
    Entity(parent=camera, model='cube', color=STEEL, scale=(0.03, 0.09, 0.28), position=(0.26, -0.24, 0.52)),
    Entity(parent=camera, model='cube', color=WOOD, scale=(0.05, 0.08, 0.14), position=(0.26, -0.24, 0.35)),
]
for p in knife_parts:
    p.enabled = False

P = dict(hp=100, ammo=MAG, reserve=RESERVE, reload=0.0, kills=0, score=0, wave=0, break_t=0.0,
         weapon='gun', fire_cd=0.0, knife_cd=0.0, swing=0.0, kick=0.0, hit_t=0.0, msg_t=0.0,
         flash=0.0, map=None, best=load_best())

state = 'menu'     # menu | playing | break | paused | dead

# ---------- HUD (shown during play) ----------
hud = Entity(parent=camera.ui, enabled=False)
hud_hp = Text(parent=hud, text='', origin=(-.5, -.5), position=window.bottom_left + Vec2(0.03, 0.03), scale=2)
hud_ammo = Text(parent=hud, text='', origin=(.5, -.5), position=window.bottom_right + Vec2(-0.03, 0.03), scale=2)
hud_score = Text(parent=hud, text='', origin=(-.5, .5), position=window.top_left + Vec2(0.03, -0.03), scale=1.5)
hud_wave = Text(parent=hud, text='', origin=(.5, .5), position=window.top_right + Vec2(-0.03, -0.03), scale=1.5)
crosshair = Text(parent=hud, text='+', origin=(0, 0), scale=2, color=color.white)
msg = Text(parent=hud, text='', origin=(0, 0), position=Vec2(0, 0.18), scale=2.2)
flash = Entity(parent=hud, model='quad', scale=(4, 2), color=color.rgba32(200, 0, 0, 0))


def say(text, secs=1.2):
    msg.text = text
    P['msg_t'] = secs


# ---------- screens ----------
def make_screen():
    return Entity(parent=camera.ui, model='quad', color=color.rgba32(0, 0, 0, 200), scale=(4, 2),
                  enabled=False)


menu_screen = make_screen()
pause_screen = make_screen()
over_screen = make_screen()

Text(parent=menu_screen, text=TITLE.upper(), origin=(0, 0), y=0.22, scale=1.6)
menu_best = Text(parent=menu_screen, text='', origin=(0, 0), y=0.12, scale=1.0)
for i, map_name in enumerate(MAPS):
    Button(parent=menu_screen, text=map_name, scale=(0.5, 0.08), y=0.02 - i * 0.1,
           on_click=lambda n=map_name: start_game(n))
Button(parent=menu_screen, text='Quit', scale=(0.5, 0.08), y=0.02 - len(MAPS) * 0.1,
       color=color.rgb32(90, 40, 40), on_click=application.quit)
Text(parent=menu_screen, origin=(0, 0), y=-0.30, scale=0.8,
     text='WASD move  |  Mouse look  |  Shift sprint  |  Space jump\n'
          'Left click fire (hold)  |  Right click knife  |  1 gun  2 knife  |  R reload  |  Esc pause')

Text(parent=pause_screen, text='PAUSED', origin=(0, 0), y=0.3, scale=3)
Button(parent=pause_screen, text='Resume', scale=(0.5, 0.09), y=0.05, on_click=lambda: set_state('playing'))
Button(parent=pause_screen, text='Main menu', scale=(0.5, 0.09), y=-0.07, on_click=lambda: to_menu())

Text(parent=over_screen, text='GAME OVER', origin=(0, 0), y=0.32, scale=3)
over_info = Text(parent=over_screen, text='', origin=(0, 0), y=0.14, scale=1.5)
Button(parent=over_screen, text='Play again', scale=(0.5, 0.09), y=-0.03,
       on_click=lambda: start_game(P['map']))
Button(parent=over_screen, text='Main menu', scale=(0.5, 0.09), y=-0.15, on_click=lambda: to_menu())


def set_state(s):
    global state
    state = s
    playing = s in ('playing', 'break')
    menu_screen.enabled = s == 'menu'
    pause_screen.enabled = s == 'paused'
    over_screen.enabled = s == 'dead'
    hud.enabled = s in ('playing', 'break', 'paused', 'dead')
    mouse.locked = playing
    mouse.visible = not playing
    player.speed = 5 if playing else 0
    player.jump_height = 1.4 if playing else 0
    player.mouse_sensitivity = Vec2(40, 40) if playing else Vec2(0, 0)


def to_menu():
    clear_world()
    P['best'] = load_best()
    menu_best.text = f"Best score: {P['best']}"
    set_state('menu')


# ---------- game flow ----------
def start_game(map_name):
    clear_world()
    build_map(map_name)
    P.update(map=map_name, hp=100, ammo=MAG, reserve=RESERVE, reload=0.0, kills=0, score=0,
             wave=0, weapon='gun', hit_t=0.0, flash=0.0, fire_cd=0.0, knife_cd=0.0, swing=0.0)
    P['best'] = load_best()
    player.position = Vec3(0, 1, -(ARENA - 6))   # facing +z, into the arena
    player.rotation_y = 0
    camera.rotation_x = 0
    set_weapon('gun')
    P['break_t'] = 2.0
    set_state('break')
    say(map_name.upper(), 2.0)


def begin_wave():
    P['wave'] += 1
    count = 3 + 2 * P['wave']
    speed = 2.0 + 0.12 * P['wave']
    cooldown = max(0.6, 1.4 - 0.05 * P['wave'])
    for _ in range(count):
        enemies.append(Enemy(free_spot(15, player.position), speed, cooldown))
    set_state('playing')
    play('wave', 0.6)
    say(f"WAVE {P['wave']}", 2.0)


def wave_cleared():
    bonus = 500 * P['wave']
    P['score'] += bonus
    for en in enemies:
        en.destroy()
    enemies.clear()
    ENEMY_PARTS.clear()
    P['break_t'] = WAVE_BREAK
    set_state('break')
    say(f"WAVE {P['wave']} CLEARED  +{bonus}", WAVE_BREAK)


def end_game():
    save_best(P['score'])
    P['best'] = load_best()
    over_info.text = (f"Score: {P['score']}     Wave: {P['wave']}     Kills: {P['kills']}\n"
                      f"Best: {P['best']}")
    set_state('dead')


def add_score(points):
    P['score'] += points


def hurt_player(n):
    if state not in ('playing', 'break'):
        return
    P['hp'] = max(0, P['hp'] - n)
    P['flash'] = 0.35
    if P['hp'] <= 0:
        play('death')
        end_game()
    else:
        play('hurt', 0.8)


# ---------- combat ----------
def set_weapon(w):
    P['weapon'] = w
    for p in gun_parts:
        p.enabled = (w == 'gun')
    for p in knife_parts:
        p.enabled = (w == 'knife')


def tracer(a, b, col=color.rgb32(255, 210, 122)):
    d = b - a
    length = d.length()
    if length < 0.01:
        return
    line = Entity(model='cube', color=col, scale=(0.02, 0.02, length), position=(a + b) / 2)
    line.look_at(b)
    destroy(line, delay=0.05)


def start_reload():
    if state != 'playing' or P['reload'] > 0 or P['ammo'] >= MAG or P['reserve'] <= 0:
        return
    P['reload'] = 1.6
    play('reload', 0.7)


def finish_reload():
    take = min(MAG - P['ammo'], P['reserve'])
    P['ammo'] += take
    P['reserve'] -= take


def fire():
    if state != 'playing' or P['fire_cd'] > 0 or P['reload'] > 0:
        return
    if P['ammo'] <= 0:
        start_reload()
        return
    P['fire_cd'] = 0.11          # about 540 rounds per minute
    P['ammo'] -= 1
    P['kick'] = 0.07
    play('shot', 0.7)

    origin = camera.world_position
    moving = any(held_keys[k] for k in ('w', 'a', 's', 'd'))
    spread = 0.03 if moving else 0.01      # moving makes shots less accurate
    direction = (camera.forward + Vec3((random.random() - .5) * spread,
                                       (random.random() - .5) * spread, 0)).normalized()

    hit = raycast(origin, direction, distance=300, ignore=[player])
    end = hit.world_point if hit.hit else origin + direction * 300
    tracer(origin + direction * 0.6, end)

    if hit.hit:
        enemy = getattr(hit.entity, 'enemy', None)
        if enemy is not None:
            head = getattr(hit.entity, 'is_head', False)
            enemy.damage(100 if head else 34, head)
            P['hit_t'] = 0.15


def knife_attack():
    if state != 'playing' or P['knife_cd'] > 0:
        return
    P['knife_cd'] = 0.55
    P['swing'] = 0.3
    play('knife', 0.8)
    fwd = Vec3(camera.forward.x, 0, camera.forward.z).normalized()
    landed = False
    for en in list(enemies):
        if en.dead:
            continue
        to = Vec3(en.root.x - player.x, 0, en.root.z - player.z)
        d = to.length()
        if d > 2.2 or d == 0:
            continue
        if fwd.dot(to / d) < 0.5:          # must be in front of the player
            continue
        en.damage(100, False)
        landed = True
    if landed:
        P['hit_t'] = 0.15


# ---------- enemies ----------
class Enemy:
    def __init__(self, spot, speed, shoot_cooldown):
        self.speed = speed
        self.shoot_cooldown = shoot_cooldown
        self.root = Entity(position=spot)
        # body spans 0.3-1.5 m, head 1.53-1.87 m: a shot at eye height (1.65 m) hits the head
        self.body = Entity(parent=self.root, model='cube', color=RED, scale=(0.6, 1.2, 0.4),
                           position=(0, 0.9, 0), collider='box')
        self.head = Entity(parent=self.root, model='cube', color=SKIN, scale=(0.34, 0.34, 0.34),
                           position=(0, 1.7, 0), collider='box')
        self.body.enemy = self.head.enemy = self
        self.head.is_head = True
        ENEMY_PARTS.extend([self.body, self.head])
        self.hp = 100
        self.dead = False
        self.flash_t = 0.0
        self.timer = 0.0
        self.target = spot
        self.shoot_cd = 1 + random.random()

    def destroy(self):
        if self.root is None:
            return
        for part in (self.body, self.head):
            if part in ENEMY_PARTS:
                ENEMY_PARTS.remove(part)
        destroy(self.root)
        self.root = None

    def damage(self, dmg, head):
        if self.dead:
            return
        self.hp -= dmg
        self.flash_t = 0.1
        if self.hp <= 0:
            self.dead = True
            self.body.collider = None          # dead enemies no longer block shots
            self.head.collider = None
            self.root.enabled = False
            P['kills'] += 1
            add_score(150 if head else 100)
            say('HEADSHOT' if head else 'ELIMINATED')
        elif head:
            say('HEADSHOT', 0.7)

    def update(self, dt):
        if self.dead:
            return
        self.flash_t = max(0.0, self.flash_t - dt)
        self.body.color = RED_HIT if self.flash_t > 0 else RED

        # wander between random points
        self.timer -= dt
        to = self.target - self.root.position
        to.y = 0
        if self.timer <= 0 or to.length() < 0.5:
            self.target = free_spot(0)
            self.timer = 3 + random.random() * 3
            to = self.target - self.root.position
            to.y = 0
        d = to.length() or 1
        step = to / d * self.speed * dt
        if step.length() > 0:
            wall = raycast(self.root.position + Vec3(0, 0.5, 0), step.normalized(),
                           distance=step.length() + 0.4, ignore=ENEMY_PARTS + [player])
            if wall.hit:
                self.timer = 0          # path blocked, pick a new target next frame
            else:
                self.root.position += step

        head_pos = self.root.position + Vec3(0, 1.7, 0)
        eye = camera.world_position
        to_player = eye - head_pos
        dist = to_player.length()
        sees = not raycast(head_pos, to_player.normalized(), distance=dist,
                           ignore=ENEMY_PARTS + [player]).hit

        # face the player when visible, otherwise the direction of travel
        look = to_player if sees else to
        self.root.rotation_y = math.degrees(math.atan2(look.x, look.z))

        self.shoot_cd -= dt
        if sees and dist < 35 and self.shoot_cd <= 0:
            self.shoot_cd = self.shoot_cooldown + random.random() * 0.8
            tracer(head_pos, eye, color.rgb32(255, 107, 107))
            play('enemy_shot', 0.5)
            if random.random() < 0.55:
                hurt_player(8)


# ---------- input ----------
def input(key):
    if key == 'escape':
        if state in ('playing', 'break'):
            set_state('paused')
        elif state == 'paused':
            set_state('playing')
        elif state == 'dead':
            to_menu()
        elif state == 'menu':
            application.quit()
        return
    if state != 'playing':
        return
    if key == 'r':
        start_reload()
    elif key == '1':
        set_weapon('gun')
    elif key == '2':
        set_weapon('knife')
    elif key == 'right mouse down':
        knife_attack()


# ---------- frame loop ----------
def update():
    dt = min(time.dt, 0.05)

    if state in ('playing', 'break'):
        for key in ('fire_cd', 'knife_cd'):
            P[key] = max(0.0, P[key] - dt)
        player.speed = 7.5 if (held_keys['left shift'] and held_keys['w']) else 5

        if state == 'break':
            P['break_t'] -= dt
            if P['break_t'] <= 0:
                begin_wave()
        else:
            if held_keys['left mouse']:
                if P['weapon'] == 'gun':
                    fire()
                else:
                    knife_attack()
            if P['reload'] > 0:
                P['reload'] = max(0.0, P['reload'] - dt)
                if P['reload'] == 0:
                    finish_reload()
            for en in enemies:
                en.update(dt)
            if enemies and all(en.dead for en in enemies):
                wave_cleared()

        # view model
        P['swing'] = max(0.0, P['swing'] - dt)
        for p in knife_parts:
            p.rotation_y = -math.sin((P['swing'] / 0.3) * math.pi) * 60 if P['swing'] > 0 else 0
        P['kick'] = max(0.0, P['kick'] - dt * 0.5)
        gun_parts[0].z = 0.45 + P['kick']
        gun_parts[1].z = 0.62 + P['kick']
        gun_parts[2].z = 0.33 + P['kick']
        P['hit_t'] = max(0.0, P['hit_t'] - dt)
        crosshair.color = color.red if P['hit_t'] > 0 else color.white

        P['flash'] = max(0.0, P['flash'] - dt)
        flash.color = color.rgba32(200, 0, 0, int(160 * P['flash'] / 0.35))

        P['msg_t'] = max(0.0, P['msg_t'] - dt)
        if P['msg_t'] == 0:
            msg.text = ''

        hud_hp.text = f"HP {math.ceil(P['hp'])}"
        if P['weapon'] == 'knife':
            hud_ammo.text = 'KNIFE'
        elif P['reload'] > 0:
            hud_ammo.text = 'RELOADING...'
        else:
            hud_ammo.text = f"{P['ammo']} / {P['reserve']}"
        hud_score.text = f"SCORE {P['score']}   BEST {max(P['best'], P['score'])}"
        hud_wave.text = f"WAVE {P['wave']}   KILLS {P['kills']}"


if __name__ == "__main__":
    to_menu()
    app.run()
