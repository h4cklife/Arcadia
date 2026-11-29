"""Lucky Sevens — a 3-reel, single-payline slot (Arcadia reference game).

The payout math (``spin`` / ``payout_multiplier``) is pure and unit-tested; the
``main(ctx)`` loop handles rendering and input via the Arcadia SDK context.
"""

from __future__ import annotations

import random

from arcadia.hw.controls import Action

# Reel symbols, rarest first. Weights make "7" scarce and "LEMON" common.
SYMBOLS = ["7", "BAR", "STAR", "BELL", "CHERRY", "LEMON"]
WEIGHTS = [1, 2, 3, 4, 5, 6]

MIN_BET = 5
MAX_BET = 100
BET_STEP = 5


def spin(rng: random.Random) -> list[str]:
    """Return three weighted-random reel symbols."""
    return [rng.choices(SYMBOLS, weights=WEIGHTS, k=1)[0] for _ in range(3)]


def payout_multiplier(symbols: list[str]) -> int:
    """Bet multiplier for a result line. 0 means no win."""
    a, b, c = symbols
    if a == b == c:
        return {"7": 50, "BAR": 20}.get(a, 10)   # triple
    if symbols.count("7") == 2:
        return 5
    if symbols.count("CHERRY") == 2:
        return 3
    if symbols.count("CHERRY") == 1:
        return 1                                   # single cherry returns the bet
    return 0


# --------------------------------------------------------------------------
# pygame front-end (not imported during tests of the math above)
# --------------------------------------------------------------------------
def main(ctx) -> None:
    pygame = ctx.pygame
    screen = ctx.screen
    clock = ctx.clock
    W, H = screen.get_size()
    big = ctx.fonts["big"]
    font = ctx.fonts["font"]
    small = ctx.fonts["small"]

    rng = random.Random()
    bet = MIN_BET
    reels = ["7", "7", "7"]
    message = "ENTER: spin   UP/DOWN: bet   ESC: cash out"
    last_win = 0
    spinning = False
    spin_frames = 0
    SPIN_LEN = 42  # ~0.7s at 60fps

    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                action = ctx.controls.action_for_key(pygame.key.name(event.key))
                if action in (Action.BACK, Action.QUIT):
                    running = False
                elif action == Action.INSERT_COIN:
                    ctx.insert_coin()
                elif action == Action.UP and not spinning:
                    bet = min(MAX_BET, bet + BET_STEP)
                elif action == Action.DOWN and not spinning:
                    bet = max(MIN_BET, bet - BET_STEP)
                elif action == Action.SELECT and not spinning:
                    if ctx.bet(bet):
                        spinning = True
                        spin_frames = SPIN_LEN
                        last_win = 0
                        message = "Spinning..."
                    else:
                        message = "Not enough credits — press C to insert a coin"

        if spinning:
            spin_frames -= 1
            reels = spin(rng)  # flicker each frame
            if spin_frames <= 0:
                spinning = False
                mult = payout_multiplier(reels)
                last_win = bet * mult
                if last_win > 0:
                    ctx.award(last_win)
                    message = f"WIN {ctx.fmt.format(last_win)}!  ENTER to spin again"
                else:
                    message = "No win — ENTER to spin   ESC: cash out"

        _draw(ctx, pygame, screen, big, font, small, reels, bet, last_win,
              message, W, H)
        pygame.display.flip()
        clock.tick(60)


def _draw(ctx, pygame, screen, big, font, small, reels, bet, last_win,
          message, W, H) -> None:
    screen.fill((8, 6, 20))
    title = big.render("LUCKY SEVENS", True, (255, 205, 60))
    screen.blit(title, (W // 2 - title.get_width() // 2, 40))

    bal = big.render(ctx.fmt.format(ctx.balance()), True, (120, 230, 120))
    screen.blit(bal, (W - bal.get_width() - 40, 40))
    betlbl = font.render(f"BET {ctx.fmt.format(bet)}", True, (235, 235, 245))
    screen.blit(betlbl, (40, 48))

    # Three reel boxes.
    box_w, box_h, gap = 180, 180, 40
    total = box_w * 3 + gap * 2
    x0 = W // 2 - total // 2
    y0 = H // 2 - box_h // 2
    for i, sym in enumerate(reels):
        x = x0 + i * (box_w + gap)
        pygame.draw.rect(screen, (22, 22, 40), (x, y0, box_w, box_h), border_radius=12)
        pygame.draw.rect(screen, (0, 220, 180), (x, y0, box_w, box_h), width=3,
                         border_radius=12)
        s = big.render(sym, True, (235, 235, 245))
        screen.blit(s, (x + box_w // 2 - s.get_width() // 2,
                        y0 + box_h // 2 - s.get_height() // 2))

    color = (255, 205, 60) if last_win > 0 else (140, 140, 160)
    msg = font.render(message, True, color)
    screen.blit(msg, (W // 2 - msg.get_width() // 2, y0 + box_h + 40))

    pay = small.render("7-7-7 x50   BAR-BAR-BAR x20   any triple x10   "
                       "two 7s x5   cherries pay", True, (140, 140, 160))
    screen.blit(pay, (W // 2 - pay.get_width() // 2, H - 50))
