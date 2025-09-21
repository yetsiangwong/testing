import pygame, random, math
from pygame.math import Vector2
from dataclasses import dataclass
from typing import List, Dict

# ---------- window ----------
pygame.init()
W, H = 960, 540
screen = pygame.display.set_mode((W, H))
pygame.display.set_caption("Parry+Combo+Charge + Mushroom Enemies (Fixed Damage)")
clock = pygame.time.Clock()
FONT = pygame.font.SysFont("consolas", 20)

# =========================================================
#                 TUNABLES / GAME CONSTANTS
# =========================================================
PLAYER_SPEED = 260
PLAYER_MAX_HP = 1000
PLAYER_MAX_STAM = 100
BLOCK_STAM_COST = 12
PARRY_STAM_COST = 6
BLOCK_DMG_REDUCE = 0.6

PARRY_WINDOW = 160
PARRY_COOLDOWN = 240
PARRY_SUCCESS_STUN = 1500
IFRAME_ON_PARRY = 180
PARRY_EARLY_GRACE = 80
PARRY_LATE_GRACE  = 60
PARRY_INPUT_BUFFER = 120

STAM_RECOVER_PER_SEC = 26

COMBO_COUNT = 3
LIGHT_DMG = [14, 16, 20]
LIGHT_ACTIVE_MS = [100, 110, 120]
LIGHT_ENDLAG_MS = [120, 130, 160]
LIGHT_HITSTOP = [28, 32, 40]
LIGHT_KB_SPEED = [280, 300, 360]
LIGHT_KB_TIME  = [120, 130, 160]
LIGHT_STUN     = [180, 220, 260]
LIGHT_DASH     = [140, 165, 190]

CHARGE_THRESHOLD_MS = 300
HEAVY_DMG = 46
HEAVY_ACTIVE_MS = 160
HEAVY_ENDLAG_MS = 260
HEAVY_HITSTOP = 90
HEAVY_KB_SPEED = 520
HEAVY_KB_TIME = 280
HEAVY_STUN = 480
HEAVY_DASH = 360

# enemy
ENEMY_MAX_HP = 70
ENEMY_ATTACK_PERIOD = 1800
ENEMY_WINDUP = 520
ENEMY_ATTACK_ACTIVE = 220
ENEMY_DAMAGE = 14
ENEMY_ATTACK_RANGE = 85
ENEMY_CHASE_SPEED = 90
ENEMY_AGGRO_DIST = 520
ENEMY_PARRY_KB_SPEED = 520
ENEMY_PARRY_KB_TIME = 220

# hit feel
HITSTOP_MS = 60
SLOWMO_MS = 420
SLOWMO_SCALE = 0.30
SLOWMO_EASE_OUT_PORTION = 0.40

# platforming
GRAVITY = 2200.0
JUMP_SPEED = -820.0
COYOTE_MS = 110
JUMP_BUFFER_MS = 120

# 新增：受伤后通用无敌时间
HURT_IFRAMES_MS = 220

# spritesheet path (your image)
SPRITESHEET_PATH = "mushroom.png"  # 4x4 or 4x5

# =========================================================
#                    MAP / CAMERA
# =========================================================
def gen_bg():
    surf = pygame.Surface((2600, H))
    surf.fill((30, 55, 35))
    for i in range(0, 2600, 64):
        c = 50 + (i//64)%2*10
        pygame.draw.rect(surf, (40, c, 50), (i, H-120, 64, 120))
    return surf, 2600, H
BG_SURF, MAP_W, MAP_H = gen_bg()
GROUND_Y = 440

class Camera:
    def __init__(self, world_w, view_w, view_h):
        self.world_w = world_w
        self.view_w = view_w
        self.view_h = view_h
        self.x = 0
    def update_follow(self, px):
        left = self.view_w/3; right = self.view_w*2/3
        sx = px - self.x
        if sx > right:  self.x = min(px - right, self.world_w - self.view_w)
        if sx < left:   self.x = max(px - left, 0)
    @property
    def offset(self): return (-int(self.x), 0)
    def draw_bg(self, surf):
        area = pygame.Rect(int(self.x), 0, self.view_w, self.view_h)
        surf.blit(BG_SURF, (0,0), area)
camera = Camera(MAP_W, W, H)

# =========================================================
#              TIME FX (hitstop + slow-mo)
# =========================================================
class TimeFX:
    def __init__(self):
        self.hitstop_until = -1
        self.slowmo_until = -1
        self.slowmo_start = -1
    def trigger_parry(self):
        now = pygame.time.get_ticks()
        self.hitstop_until = max(self.hitstop_until, now + HITSTOP_MS)
        self.slowmo_start = self.hitstop_until
        self.slowmo_until = self.slowmo_start + SLOWMO_MS
    def trigger_hitstop(self, ms):
        now = pygame.time.get_ticks()
        self.hitstop_until = max(self.hitstop_until, now + ms)
    def in_hitstop(self): return pygame.time.get_ticks() < self.hitstop_until
    def scale(self):
        now = pygame.time.get_ticks()
        if self.in_hitstop(): return 0.0
        if now < self.slowmo_until:
            total = max(1, self.slowmo_until - self.slowmo_start)
            t = (now - self.slowmo_start)/total
            if t < (1 - SLOWMO_EASE_OUT_PORTION): return SLOWMO_SCALE
            t2 = (t - (1 - SLOWMO_EASE_OUT_PORTION)) / SLOWMO_EASE_OUT_PORTION
            return SLOWMO_SCALE + (1.0 - SLOWMO_SCALE) * max(0.0, min(1.0, t2))
        return 1.0
timefx = TimeFX()

# =========================================================
#                      PLAYER
# =========================================================
class Player:
    def __init__(self, x, y):
        self.pos = Vector2(x,y)
        self.size = Vector2(46, 68)
        self.hp, self.stam = PLAYER_MAX_HP, PLAYER_MAX_STAM
        self.alive = True
        self.facing = 1
        self.vy = 0.0
        self.on_ground = True
        self.coyote_until = 0
        self.jump_buffer_until = 0
        self.blocking = False
        self.parry_pressed_at = -9999
        self.parry_cd_at = -9999
        self.iframe_until = 0
        self.attacking = False
        self.attack_started = -1
        self.attack_active_ms = 0
        self.attack_endlag_ms = 0
        self.attack_can_hit = True
        self.attack_dash_speed = 0
        self.combo_index = 0
        self.queue_light = False
        self.queue_heavy = False
        self.lmb_down_at = -1

    @property
    def rect(self):
        r = pygame.Rect(0,0,self.size.x,self.size.y)
        r.midbottom = (self.pos.x, self.pos.y)
        return r

    def handle_input(self, dt):
        k = pygame.key.get_pressed()
        move = (k[pygame.K_d] - k[pygame.K_a])
        self.pos.x += move * PLAYER_SPEED * dt
        self.pos.x = max(40, min(MAP_W-40, self.pos.x))
        mx,_ = pygame.mouse.get_pos()
        wx = camera.x + mx
        self.facing = 1 if wx >= self.pos.x else -1
        self._consume_jump()

    def _consume_jump(self):
        now = pygame.time.get_ticks()
        if now <= self.jump_buffer_until and (self.on_ground or now <= self.coyote_until):
            self.vy = JUMP_SPEED
            self.on_ground = False
            self.jump_buffer_until = 0

    def update_physics(self, dt):
        self.vy += GRAVITY * dt
        self.pos.y += self.vy * dt
        if self.pos.y >= GROUND_Y:
            self.pos.y = GROUND_Y
            self.vy = 0
            if not self.on_ground:
                self.on_ground = True
            self.coyote_until = pygame.time.get_ticks() + COYOTE_MS
        else:
            if self.on_ground:
                self.on_ground = False
                self.coyote_until = pygame.time.get_ticks() + COYOTE_MS

    def on_lmb_down(self): self.lmb_down_at = pygame.time.get_ticks()
    def on_lmb_up(self):
        if self.lmb_down_at < 0: return
        held = pygame.time.get_ticks() - self.lmb_down_at
        self.lmb_down_at = -1
        if held >= CHARGE_THRESHOLD_MS:
            if not self.attacking: self._start_heavy()
            else: self.queue_heavy = True
        else:
            self._light_press()

    def _light_press(self):
        if not self.attacking:
            self._start_light(0)
        else:
            if 0 < self.combo_index < COMBO_COUNT:
                self.queue_light = True

    def _start_light(self, seg):
        self.attacking = True
        self.attack_started = pygame.time.get_ticks()
        self.attack_can_hit = True
        self.attack_active_ms = LIGHT_ACTIVE_MS[seg]
        self.attack_endlag_ms = LIGHT_ENDLAG_MS[seg]
        self.attack_dash_speed = LIGHT_DASH[seg]
        self.combo_index = seg + 1

    def _start_heavy(self):
        self.attacking = True
        self.attack_started = pygame.time.get_ticks()
        self.attack_can_hit = True
        self.attack_active_ms = HEAVY_ACTIVE_MS
        self.attack_endlag_ms = HEAVY_ENDLAG_MS
        self.attack_dash_speed = HEAVY_DASH
        self.combo_index = 0
        self.queue_heavy = False

    def attack_active(self):
        return self.attacking and (pygame.time.get_ticks() - self.attack_started) <= self.attack_active_ms

    def _maybe_chain_or_end(self):
        if not self.attacking: return
        elapsed = pygame.time.get_ticks() - self.attack_started
        if elapsed > (self.attack_active_ms + self.attack_endlag_ms):
            self.attacking = False
            if self.queue_heavy:
                self._start_heavy(); return
            if self.queue_light and 0 < self.combo_index < COMBO_COUNT:
                self._start_light(self.combo_index)
                self.queue_light = False
            else:
                self.combo_index = 0
                self.queue_light = False

    def attack_hitbox(self):
        w = 64 if self.combo_index else 78
        h = 46 if self.combo_index else 52
        box = pygame.Rect(0,0,w,h)
        cy = self.rect.centery
        if self.facing > 0: box.midleft  = (self.rect.midright[0], cy)
        else:               box.midright = (self.rect.midleft[0], cy)
        return box

    def update_attacks(self, dt):
        self.stam = min(PLAYER_MAX_STAM, self.stam + STAM_RECOVER_PER_SEC * dt)
        if self.attacking and self.attack_active():
            self.pos.x += self.facing * self.attack_dash_speed * dt
            self.pos.x = max(40, min(MAP_W-40, self.pos.x))
        self._maybe_chain_or_end()

    def request_jump(self): self.jump_buffer_until = pygame.time.get_ticks() + JUMP_BUFFER_MS
    def try_block_or_parry(self):
        now = pygame.time.get_ticks()
        if now - self.parry_cd_at < PARRY_COOLDOWN: return
        self.blocking = True
        self.parry_pressed_at = now
        self.parry_cd_at = now
    def end_block(self): self.blocking = False

    # 修改：增加通用受伤无敌
    def apply_damage(self, dmg):
        now = pygame.time.get_ticks()
        if now < self.iframe_until: return
        self.hp = max(0, self.hp - int(dmg))
        self.alive = self.hp > 0
        self.iframe_until = now + HURT_IFRAMES_MS

    def on_perfect_parry(self):
        self.iframe_until = pygame.time.get_ticks() + IFRAME_ON_PARRY
        timefx.trigger_parry()

    def draw(self, surf, off=(0,0)):
        r = self.rect.move(int(off[0]), int(off[1]))
        pygame.draw.rect(surf, (60,180,255), r, border_radius=6)

# =========================================================
#               SPRITESHEET (auto-detect) + ENEMY
# =========================================================
class SpriteSheet:
    def __init__(self, surf, cols, rows):
        self.surf = surf.convert_alpha()
        self.cols, self.rows = cols, rows
        self.cell_w = surf.get_width() // cols
        self.cell_h = surf.get_height() // rows
    def cell(self, col, row):
        r = pygame.Rect(col*self.cell_w, row*self.cell_h, self.cell_w, self.cell_h)
        return self.surf.subsurface(r).copy()

@dataclass
class Anim:
    idle:   List[pygame.Surface]
    walk:   List[pygame.Surface]
    attack: List[pygame.Surface]
    hit:    List[pygame.Surface]

def _scale_to_height(frame: pygame.Surface, target_h: int) -> pygame.Surface:
    w, h = frame.get_size()
    if h == target_h: return frame
    new_w = max(1, int(w * (target_h / h)))
    return pygame.transform.smoothscale(frame, (new_w, target_h))

def load_mushrooms() -> Dict[str, Anim]:
    img = pygame.image.load(SPRITESHEET_PATH).convert_alpha()
    cols = 4
    rows = 5 if (img.get_height() % 5 == 0) else 4
    sheet = SpriteSheet(img, cols, rows)
    TARGET_H = 64
    types = ["basic","poison","water","fire"] if rows == 4 else ["basic","poison","water","fire","wood"]
    data: Dict[str, Anim] = {}
    for r, name in enumerate(types):
        row = [sheet.cell(c, r) for c in range(cols)]
        row = [_scale_to_height(f, TARGET_H) for f in row]
        data[name] = Anim(
            idle   = [row[0]],
            walk   = [row[1]],
            attack = [row[2]],
            hit    = [row[3]],
        )
    return data
MUSH = load_mushrooms()

class Enemy:
    def __init__(self, x, y, kind="basic"):
        self.kind = kind
        self.anim = MUSH[kind]
        self.pos = Vector2(x,y)
        self.hp = ENEMY_MAX_HP
        self.alive = True
        self.facing = 1
        self.windup_at = -1
        self.attack_at = -1
        self.active_until = -1
        self.next_attack_at = pygame.time.get_ticks() + 900
        self.stunned_until = -1
        self.state = "idle"
        self.frame = 0
        self.hit_committed_until = -1  # 新增：一招只命中一次

    @property
    def rect(self):
        base = self.anim.idle[0]
        r = base.get_rect()
        r.midbottom = (self.pos.x, self.pos.y)
        return r

    def is_stunned(self): return pygame.time.get_ticks() < self.stunned_until

    def attack_hitbox(self):
        hb = pygame.Rect(0,0, ENEMY_ATTACK_RANGE*2, 38)
        if self.facing > 0: hb.midleft  = (self.rect.centerx, self.rect.centery)
        else:               hb.midright = (self.rect.centerx, self.rect.centery)
        return hb

    def update_ai(self, player, dt):
        if not self.alive: return
        now = pygame.time.get_ticks()
        dx = player.pos.x - self.pos.x
        self.facing = 1 if dx >= 0 else -1
        if not self.is_stunned():
            if abs(dx) > ENEMY_ATTACK_RANGE and abs(dx) < ENEMY_AGGRO_DIST:
                self.pos.x += (1 if dx > 0 else -1) * ENEMY_CHASE_SPEED * dt
                self.state = "walk"
            else:
                self.state = "idle"
        if not self.is_stunned():
            if now >= self.next_attack_at and self.windup_at < 0:
                self.windup_at = now
                self.attack_at = now + ENEMY_WINDUP
                self.active_until = self.attack_at + ENEMY_ATTACK_ACTIVE
                self.state = "attack"
                self.hit_committed_until = -1  # 重置命中标记
            if self.active_until > 0 and now >= self.active_until:
                self.windup_at = self.attack_at = self.active_until = -1
                self.next_attack_at = now + ENEMY_ATTACK_PERIOD
                self.state = "idle"
        if self.hp <= 0: self.alive = False

    def draw(self, surf, off=(0,0)):
        if not self.alive: return
        frames = getattr(self.anim, self.state, self.anim.idle)
        self.frame = (self.frame + 1) % len(frames)
        img = frames[self.frame]
        if self.facing < 0: img = pygame.transform.flip(img, True, False)
        r = img.get_rect()
        r.midbottom = (int(self.pos.x + off[0]), int(self.pos.y + off[1]))
        surf.blit(img, r)

# =========================================================
#               COMBAT (player <-> enemies)
# =========================================================
def handle_combat(player: Player, enemies: List[Enemy]):
    now = pygame.time.get_ticks()
    for en in enemies:
        if not en.alive: continue
        active = (en.active_until > 0 and now >= en.attack_at and now < en.active_until)
        if not active: continue
        # 新增：已命中过的招式不再伤害
        if en.hit_committed_until != -1 and now < en.hit_committed_until:
            continue
        hb = en.attack_hitbox()
        if not player.rect.colliderect(hb): continue

        is_perfect = False
        if player.blocking:
            start = max(0, en.attack_at - PARRY_WINDOW) - PARRY_EARLY_GRACE
            end = en.attack_at + PARRY_LATE_GRACE
            if (player.parry_pressed_at >= start - PARRY_INPUT_BUFFER) and (player.parry_pressed_at <= end):
                is_perfect = True
        if player.blocking:
            if is_perfect and player.stam >= PARRY_STAM_COST:
                player.stam -= PARRY_STAM_COST
                player.on_perfect_parry()
                en.stunned_until = now + PARRY_SUCCESS_STUN
                en.windup_at = en.attack_at = en.active_until = -1
                en.next_attack_at = en.stunned_until + 600
                continue
            else:
                dmg = ENEMY_DAMAGE * (1 - BLOCK_DMG_REDUCE) if player.stam >= BLOCK_STAM_COST else ENEMY_DAMAGE
                if player.stam >= BLOCK_STAM_COST: player.stam -= BLOCK_STAM_COST
                player.apply_damage(dmg)
        else:
            player.apply_damage(ENEMY_DAMAGE)

        en.hit_committed_until = en.active_until  # 标记已命中

    if player.attacking and player.attack_active() and player.attack_can_hit:
        atk = player.attack_hitbox()
        hit_any = False
        for en in enemies:
            if not en.alive: continue
            if atk.colliderect(en.rect):
                hit_any = True
                if player.combo_index != 0:
                    seg = player.combo_index - 1
                    en.hp -= LIGHT_DMG[seg]
                    timefx.trigger_hitstop(LIGHT_HITSTOP[seg])
                else:
                    en.hp -= HEAVY_DMG
                    timefx.trigger_hitstop(HEAVY_HITSTOP)
        if hit_any:
            player.attack_can_hit = False

# =========================================================
#                       UI
# =========================================================
def draw_ui(player: Player):
    def bar(x,y,w,h,ratio,c):
        pygame.draw.rect(screen,(40,40,40),(x,y,w,h),border_radius=6)
        pygame.draw.rect(screen,c,(x,y,int(w*ratio),h),border_radius=6)
    bar(20,20,260,16,player.hp/PLAYER_MAX_HP,(200,80,80))
    bar(20,42,260,16,player.stam/PLAYER_MAX_STAM,(80,180,220))
    screen.blit(FONT.render(f"HP: {player.hp}/{PLAYER_MAX_HP}", True, (230,230,230)), (20, 62))

# =========================================================
#                   SETUP / LOOP
# =========================================================
def reset_game():
    p = Player(280, GROUND_Y)
    kinds = list(MUSH.keys())
    x0 = 720
    es = []
    for i,k in enumerate(kinds):
        es.append(Enemy(x0 + i*300, GROUND_Y, k))
    camera.x = max(0, min(MAP_W - W, p.pos.x - W/2))
    return p, es

player, enemies = reset_game()

def main():
    global player, enemies
    running = True
    while running:
        real_dt = clock.tick(60) / 1000.0
        for e in pygame.event.get():
            if e.type == pygame.QUIT: running = False
            elif e.type == pygame.MOUSEBUTTONDOWN:
                if e.button == 1 and player.alive: player.on_lmb_down()
                if e.button == 3 and player.alive: player.try_block_or_parry()
            elif e.type == pygame.MOUSEBUTTONUP:
                if e.button == 1 and player.alive: player.on_lmb_up()
                if e.button == 3: player.end_block()
            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_r: player, enemies = reset_game()
                if e.key == pygame.K_SPACE and player.alive: player.request_jump()

        if timefx.in_hitstop():
            camera.draw_bg(screen)
            off = camera.offset
            player.draw(screen, off)
            for en in enemies: en.draw(screen, off)
            draw_ui(player)
            pygame.display.flip()
            continue

        dt = real_dt * timefx.scale()

        if player.alive:
            player.handle_input(dt)
            player.update_physics(dt)
            player.update_attacks(dt)
            for en in enemies:
                en.update_ai(player, dt)
            handle_combat(player, enemies)

        camera.update_follow(player.pos.x)
        camera.draw_bg(screen)
        off = camera.offset
        player.draw(screen, off)
        for en in enemies: en.draw(screen, off)
        draw_ui(player)
        pygame.display.flip()

    pygame.quit()

if __name__ == "__main__":
    main()
