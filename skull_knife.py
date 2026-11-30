#!/usr/bin/env python3
"""Skull Knife - a small first-person shooter prototype built with Ursina (Panda3D)."""
# The game has no sound: skipping audio device setup speeds up startup on weak PCs.
from panda3d.core import loadPrcFileData
loadPrcFileData("", "audio-library-name null")

import math
import os
import random
import time as _clock

from ursina import (Entity, Text, Ursina, Vec2, Vec3, application, camera, color,
                    destroy, held_keys, raycast, time, window)
from ursina.prefabs.first_person_controller import FirstPersonController

TITLE = "Skull Knife"
ARENA = 50          # half-size of the square arena
MAG = 30
RESERVE = 90
EYE = 1.65

app = Ursina(title=TITLE)
window.color = color.rgb(11, 13, 18)
window.fps_counter.enabled = False
window.exit_button.visible = False

RED = color.rgb(155, 44, 44)
RED_HIT = color.rgb(255, 176, 176)
SKIN = color.rgb(232, 220, 196)
GUN_COL = color.rgb(29, 31, 36)
STEEL = color.rgb(201, 209, 217)
WOOD = color.rgb(58, 42, 26)
WALL_COL = color.rgb(58, 63, 74)
COVER_COLS = [color.rgb(90, 74, 58), color.rgb(74, 90, 74), color.rgb(74, 74, 94), color.rgb(106, 82, 64)]

# ---------- map ----------
COVER = []          # footprints (x0, x1, z0, z1) used to find free spawn spots
ENEMY_PARTS = []    # enemy colliders, ignored by enemy line-of-sight checks


def block(x, z, w, d, h, col):
    return Entity(model='cube', position=(x, h / 2, z), scale=(w, h, d), color=col, collider='box')


# 1 m thick floor (top at y=0): a thin collider lets a player fall through on a slow frame
Entity(model='cube', position=(0, -0.5, 0), scale=(ARENA * 2, 1, ARENA * 2),
       color=color.rgb(43, 47, 56), collider='box')
block(0, -ARENA, ARENA * 2, 1, 4, WALL_COL)
block(0, ARENA, ARENA * 2, 1, 4, WALL_COL)
block(-ARENA, 0, 1, ARENA * 2, 4, WALL_COL)
block(ARENA, 0, 1, ARENA * 2, 4, WALL_COL)

map_rng = random.Random(1337)   # fixed seed: the same cover layout every run
for i in range(34):
    x = (map_rng.random() - 0.5) * (ARENA * 2 - 10)
    z = (map_rng.random() - 0.5) * (ARENA * 2 - 10)
    w = 1.2 + map_rng.random() * 2.2
    d = 1.2 + map_rng.random() * 2.2
    h = 0.8 + map_rng.random() * 2.4
    if math.hypot(x, z) < 8:
        continue                 # keep the spawn area clear
    block(x, z, w, d, h, COVER_COLS[i % len(COVER_COLS)])
    COVER.append((x - w / 2, x + w / 2, z - d / 2, z + d / 2))


def free_spot(min_dist=0.0, from_pos=None, margin=1.0):
    for _ in range(200):
        x = (random.random() * 2 - 1) * (ARENA - 4)
        z = (random.random() * 2 - 1) * (ARENA - 4)
        if from_pos is not None and math.hypot(x - from_pos.x, z - from_pos.z) < min_dist:
            continue
        if any(x0 - margin < x < x1 + margin and z0 - margin < z < z1 + margin for x0, x1, z0, z1 in COVER):
            continue
        return Vec3(x, 0, z)
    return Vec3(0, 0, 0)


# ---------- frame-time clamp ----------
class DtClamp(Entity):
    """Created before the player, so it runs first each frame. Caps the frame time so
    physics cannot tunnel through the floor after a slow frame (common on weak PCs)."""
    def update(self):
        time.dt = min(time.dt, 0.05)


DtClamp()


# ---------- player ----------
player = FirstPersonController(position=(0, 1, ARENA - 6), speed=5, jump_height=1.4, height=EYE)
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

P = dict(hp=100, ammo=MAG, reserve=RESERVE, reload=0.0, dead=False, respawn=0.0, kills=0,
         weapon='gun', fire_cd=0.0, knife_cd=0.0, swing=0.0, kick=0.0, hit_t=0.0, msg_t=0.0, flash=0.0)

# ---------- HUD ----------
hud_hp = Text(parent=camera.ui, text='', origin=(-.5, -.5), position=window.bottom_left + Vec2(0.03, 0.03), scale=2)
hud_ammo = Text(parent=camera.ui, text='', origin=(.5, -.5), position=window.bottom_right + Vec2(-0.03, 0.03), scale=2)
hud_kills = Text(parent=camera.ui, text='', origin=(-.5, .5), position=window.top_left + Vec2(0.03, -0.03), scale=1.5)
crosshair = Text(parent=camera.ui, text='+', origin=(0, 0), scale=2, color=color.white)
msg = Text(parent=camera.ui, text='', origin=(0, 0), position=Vec2(0, 0.18), scale=2.2)
flash = Entity(parent=camera.ui, model='quad', scale=(3, 3), color=color.rgba(200, 0, 0, 0))
help_text = Text(parent=camera.ui, origin=(0, 0), position=Vec2(0, -0.3), scale=1.1,
                 text='WASD move  |  Mouse look  |  Shift sprint  |  Space jump\n'
                      'Left click fire (hold for auto)  |  Right click knife  |  1 gun  2 knife  |  R reload  |  Esc quit')


def say(text, secs=1.2):
    msg.text = text
    P['msg_t'] = secs


def set_weapon(w):
    P['weapon'] = w
    for p in gun_parts:
        p.enabled = (w == 'gun')
    for p in knife_parts:
        p.enabled = (w == 'knife')


set_weapon('gun')


# ---------- combat ----------
def tracer(a, b, col=color.rgb(255, 210, 122)):
    d = b - a
    length = d.length()
    if length < 0.01:
        return
    line = Entity(model='cube', color=col, scale=(0.02, 0.02, length), position=(a + b) / 2)
    line.look_at(b)
    destroy(line, delay=0.05)


def start_reload():
    if P['dead'] or P['reload'] > 0 or P['ammo'] >= MAG or P['reserve'] <= 0:
        return
    P['reload'] = 1.6


def finish_reload():
    take = min(MAG - P['ammo'], P['reserve'])
    P['ammo'] += take
    P['reserve'] -= take


def fire():
    if P['dead'] or P['fire_cd'] > 0 or P['reload'] > 0:
        return
    if P['ammo'] <= 0:
        start_reload()
        return
    P['fire_cd'] = 0.11          # about 540 rounds per minute
    P['ammo'] -= 1
    P['kick'] = 0.07

    origin = camera.world_position
    moving = any(held_keys[k] for k in ('w', 'a', 's', 'd'))
    spread = 0.03 if moving else 0.01      # moving makes shots less accurate
    direction = (camera.forward + Vec3((random.random() - .5) * spread, (random.random() - .5) * spread, 0)).normalized()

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
    if P['dead'] or P['knife_cd'] > 0:
        return
    P['knife_cd'] = 0.55
    P['swing'] = 0.3
    fwd = Vec3(camera.forward.x, 0, camera.forward.z).normalized()
    landed = False
    for en in enemies:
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


def hurt_player(n):
    if P['dead']:
        return
    P['hp'] = max(0, P['hp'] - n)
    P['flash'] = 0.35
    if P['hp'] <= 0:
        P['dead'] = True
        P['respawn'] = 3.0
        say('YOU DIED', 2.5)


# ---------- enemies ----------
class Enemy:
    def __init__(self, spot):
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
        self.respawn = 0.0
        self.flash_t = 0.0
        self.timer = 0.0
        self.target = spot
        self.shoot_cd = 1 + random.random()

    def set_alive(self, alive):
        self.root.enabled = alive
        self.body.collider = 'box' if alive else None
        self.head.collider = 'box' if alive else None

    def damage(self, dmg, head):
        if self.dead:
            return
        self.hp -= dmg
        self.flash_t = 0.1
        if self.hp <= 0:
            self.dead = True
            self.set_alive(False)
            self.respawn = 5.0
            P['kills'] += 1
            say('HEADSHOT' if head else 'ELIMINATED')
        elif head:
            say('HEADSHOT', 0.7)

    def revive(self):
        self.dead = False
        self.hp = 100
        self.set_alive(True)
        self.root.position = free_spot(25, player.position)
        self.target = free_spot(0)
        self.timer = 0.0

    def update(self, dt):
        if self.dead:
            self.respawn -= dt
            if self.respawn <= 0:
                self.revive()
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
        step = to / d * 2.2 * dt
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
        sees = (not P['dead']) and not raycast(head_pos, to_player.normalized(), distance=dist,
                                               ignore=ENEMY_PARTS + [player]).hit

        # face the player when visible, otherwise the direction of travel
        look = to_player if sees else to
        self.root.rotation_y = math.degrees(math.atan2(look.x, look.z))

        self.shoot_cd -= dt
        if sees and dist < 35 and self.shoot_cd <= 0:
            self.shoot_cd = 1.1 + random.random() * 0.8
            tracer(head_pos, eye, color.rgb(255, 107, 107))
            if random.random() < 0.55:
                hurt_player(8)


enemies = [Enemy(free_spot(15, player.position)) for _ in range(8)]


# ---------- input ----------
def input(key):
    if key == 'escape':
        application.quit()
    if P['dead']:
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
_bench_path = os.environ.get("SKULL_KNIFE_BENCH")   # optional: record time of first frame
_bench_done = False


def update():
    global _bench_done
    if _bench_path and not _bench_done:
        _bench_done = True
        with open(_bench_path, "w") as f:
            f.write(repr(_clock.time()))
    dt = min(time.dt, 0.05)

    for key in ('fire_cd', 'knife_cd'):
        P[key] = max(0.0, P[key] - dt)

    sprinting = held_keys['left shift'] and held_keys['w']
    player.speed = 7.5 if sprinting else 5

    if P['dead']:
        P['respawn'] -= dt
        if P['respawn'] <= 0:
            P['dead'] = False
            P['hp'] = 100
            P['ammo'] = MAG
            P['reserve'] = RESERVE
            P['reload'] = 0.0
            P['kills'] = 0
            player.position = free_spot(0)
            say('RESPAWNED', 1.0)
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
    flash.color = color.rgba(200, 0, 0, int(160 * P['flash'] / 0.35))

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
    hud_kills.text = f"KILLS {P['kills']}"


if __name__ == "__main__":
    app.run()
