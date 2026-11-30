from decimal import Decimal, ROUND_HALF_UP

CRITERIA = {
    "plot": "Сюжет",
    "characters": "Персонажи",
    "visuals": "Визуальная составляющая",
    "sound": "Звуковое сопровождение",
    "atmosphere": "Атмосфера",
    "engagement": "Вовлечённость",
    "aftertaste": "Послевкусие",
}

EMOTIONS = {
    "joy": "Радость",
    "sadness": "Грусть",
    "delight": "Восторг",
    "tension": "Напряжение",
    "surprise": "Удивление",
    "fear": "Страх",
    "comfort": "Уют",
    "nostalgia": "Ностальгия",
    "inspiration": "Вдохновение",
    "empathy": "Сопереживание",
    "disappointment": "Разочарование",
    "boredom": "Скука",
    "anger": "Злость",
    "reflection": "Задумчивость",
}


def total_score(impression, criteria):
    scores = [value for value in criteria if value is not None]
    total = (impression + sum(scores) / len(scores)) / 2 if scores else impression
    return total.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
