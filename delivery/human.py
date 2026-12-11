import random
import time


def pause(low=900, high=2600):
    time.sleep(random.randint(low, high) / 1000)


def jiggle(page, moves=3):
    for _ in range(moves):
        page.mouse.move(random.randint(80, 900), random.randint(120, 700), steps=random.randint(4, 14))
        time.sleep(random.randint(120, 420) / 1000)


def scroll(page, rounds=2):
    for _ in range(rounds):
        page.mouse.wheel(0, random.randint(240, 780))
        time.sleep(random.randint(600, 1500) / 1000)


def type_text(locator, value):
    for character in value:
        locator.type(character, delay=random.randint(35, 110))